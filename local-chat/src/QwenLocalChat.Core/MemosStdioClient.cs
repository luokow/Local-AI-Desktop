using System.Collections.Concurrent;
using System.Diagnostics;
using System.Text;
using System.Text.Json;

namespace QwenLocalChat.Core;

public sealed class MemosStdioClient(
    string nodeExecutable,
    string serverScript,
    string workingDirectory,
    string? configFile = null) : IAsyncDisposable
{
    private readonly ConcurrentDictionary<long, TaskCompletionSource<JsonElement>> _pending = new();
    private readonly SemaphoreSlim _startGate = new(1, 1);
    private readonly SemaphoreSlim _writeGate = new(1, 1);
    private readonly StringBuilder _stderr = new();
    private Process? _process;
    private Task? _readerTask;
    private Task? _stderrTask;
    private long _nextId;

    public bool IsStarted => _process is { HasExited: false };
    public string LastDiagnostic
    {
        get { lock (_stderr) return _stderr.ToString(); }
    }

    public async Task StartAsync(CancellationToken cancellationToken = default)
    {
        if (IsStarted) return;
        await _startGate.WaitAsync(cancellationToken);
        try
        {
            if (IsStarted) return;
            var start = new ProcessStartInfo(nodeExecutable)
            {
                WorkingDirectory = workingDirectory,
                UseShellExecute = false,
                CreateNoWindow = true,
                WindowStyle = ProcessWindowStyle.Hidden,
                RedirectStandardInput = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardInputEncoding = new UTF8Encoding(false),
                StandardOutputEncoding = new UTF8Encoding(false),
                StandardErrorEncoding = new UTF8Encoding(false),
            };
            start.ArgumentList.Add(serverScript);
            start.Environment["NO_PROXY"] = "127.0.0.1,localhost";
            start.Environment["LOCAL_AI_APPLICATION_ROOT"] = workingDirectory;
            if (!string.IsNullOrWhiteSpace(configFile))
            {
                start.Environment["MEMOS_CONFIG_FILE"] = configFile;
                start.Environment["MEMOS_HOME"] = Path.GetDirectoryName(configFile)!;
            }
            foreach (var key in new[] { "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "MEMOS_API_KEY" })
                start.Environment.Remove(key);
            _process = Process.Start(start) ?? throw new InvalidOperationException("无法启动 MemOS MCP 子进程");
            _readerTask = ReadResponsesAsync(_process);
            _stderrTask = ReadDiagnosticsAsync(_process);

            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
            timeout.CancelAfter(TimeSpan.FromMinutes(2));
            _ = await RequestAsync("initialize", new
            {
                protocolVersion = "2025-06-18",
                capabilities = new { },
                clientInfo = new { name = "qwen-local-chat", version = "1.0.0" },
            }, timeout.Token);
            await NotifyAsync("notifications/initialized", new { }, timeout.Token);
        }
        catch
        {
            await StopProcessAsync();
            throw;
        }
        finally
        {
            _startGate.Release();
        }
    }

    public async Task<string> RecallAsync(string query, int topK = 5, CancellationToken cancellationToken = default)
        => (await RecallForChatAsync(query, topK, cancellationToken)).Context;

    public async Task<(string Context, string? Literal)> RecallForChatAsync(
        string query, int topK = 5, CancellationToken cancellationToken = default)
    {
        var result = await RecallWithEvidenceAsync(query, topK, cancellationToken);
        return (result.Context, result.Literal);
    }

    public async Task<RecallEvidence> RecallWithEvidenceAsync(
        string query, int topK = 5, CancellationToken cancellationToken = default)
        => await RecallWithEvidenceAsync(query, topK, cancellationToken, null);

    public async Task<RecallEvidence> RecallWithEvidenceAsync(string query, int topK, CancellationToken cancellationToken,
        MemoryPreferences? preferences)
    {
        var result = await CallToolAsync("memos_recall", new { query, top_k = topK }, cancellationToken);
        return ReadEvidence(result, query, preferences);
    }

    public static RecallEvidence ReadEvidence(JsonElement result, string query, MemoryPreferences? preferences = null)
    {
        var (context, literal) = ReadChatRecall(result, query);
        // The server supplies one rendered context, not independently removable
        // spans. Never splice it or keep a direct answer from a suppressed hit.
        if (preferences?.Suppressed is { Count: > 0 } blocked && (context.Length != 0 || literal != null))
        {
            bool Blocked(string? id) => string.IsNullOrWhiteSpace(id) || blocked.Contains(id);
            if (!result.TryGetProperty("hits", out var matches) || matches.ValueKind != JsonValueKind.Array
                || context.Length != 0 && matches.GetArrayLength() == 0
                || matches.EnumerateArray().Any(h => Field(h, "refKind") != "trace" || Blocked(Field(h, "refId")))
                || result.TryGetProperty("evidence", out var proof) && proof.ValueKind == JsonValueKind.Array
                    && proof.EnumerateArray().Any(r => Blocked(Field(r, "id")))
                || result.TryGetProperty("literal", out var direct) && direct.ValueKind == JsonValueKind.Object
                    && Blocked(Field(direct, "source")))
                return new("", null, [], Filtered: true);
        }
        var selected = new List<AnswerSource>();
        static string? Field(JsonElement row, string property) =>
            row.ValueKind == JsonValueKind.Object && row.TryGetProperty(property, out var value)
                && value.ValueKind == JsonValueKind.String ? value.GetString() : null;
        if (result.TryGetProperty("evidence", out var rows) && rows.ValueKind == JsonValueKind.Array
            && result.TryGetProperty("hits", out var hits) && hits.ValueKind == JsonValueKind.Array)
        {
            foreach (var row in rows.EnumerateArray().Take(12))
            {
                if (Field(row,"id") is not { Length: >0 and <=160 } id
                    || Field(row,"text") is not { Length: >0 and <=8192 } text
                    || !hits.EnumerateArray().Any(h => Field(h, "refKind") == "trace" && Field(h, "refId") == id
                        && (Field(h,"snippet") == text || Field(row,"reason") == "history"
                            && context.Contains("\n   [user] " + text + "\n   [assistant] ", StringComparison.Ordinal)))
                    || !(context.Contains(text, StringComparison.Ordinal)
                        || context.Contains(JsonSerializer.Serialize(text, QuotedText), StringComparison.Ordinal))) continue;
                var reason = Field(row,"reason");
                var ts = row.TryGetProperty("ts", out var time) && time.ValueKind == JsonValueKind.Number
                    && time.TryGetInt64(out var ms) && ms is >0 and <253402300800000L ? ms : (long?)null;
                selected.Add(new("memory",id,AnswerSource.Excerpt(text),
                    reason is "original" or "current" or "temporary" or "history" or "uncertain" ? reason : null, ts));
            }
        }
        var filtered = result.TryGetProperty("filtered", out var skipped) && skipped.ValueKind == JsonValueKind.True;
        // A recall packet may contain arbitrary text. Only the application owns a local response.
        var clarify = selected.Any(s => s.Reason == "uncertain") && Field(result,"clarification") is { Length: >0 }
            ? selected.Any(s => s.Text.Contains("临时", StringComparison.Ordinal))
                ? "这次临时安排适用于周报、月报，还是其他报表？" : "之前的安排已撤回或尚未确定。这次按什么安排？"
            : null;
        return new(context, clarify is null ? literal : null, selected, filtered, clarify);
    }

    private static readonly JsonSerializerOptions QuotedText = new()
        { Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping };

    // The model's prompt is never parsed as a command or an answer. An optional
    // typed value is usable only when it occurs verbatim in its single trace.
    public static (string Context, string? Literal) ReadChatRecall(JsonElement result, string? query = null)
    {
        static string? Text(JsonElement obj, string key) =>
            obj.ValueKind == JsonValueKind.Object && obj.TryGetProperty(key, out var field)
                && field.ValueKind == JsonValueKind.String ? field.GetString() : null;
        var context = Text(result, "context") ?? "";
        // The requester can specify how to report a verified miss. Never take
        // that phrase from historical text, or treat retrieval failure as a miss.
        if (context.Length == 0 && query is { Length: > 0 and <= 120 }
            && result.TryGetProperty("no_subject_evidence", out var missing) && missing.ValueKind == JsonValueKind.True
            && result.TryGetProperty("hits", out var empty) && empty.ValueKind == JsonValueKind.Array && empty.GetArrayLength() == 0
            && !System.Text.RegularExpressions.Regex.IsMatch(query, "翻译|改写|转述|举例|假如|如果|推荐|对比|分别|是否|还是|引用|总结"))
        {
            var fallback = System.Text.RegularExpressions.Regex.Match(query,
                @"^[\p{L}\d，, _-]{1,60}项目[\p{L}\d，, _-]{1,40}[？?]\s*(?:没有|没|缺少)(?:依据|记录|约定|信息|资料)(?:就|请)?只(?:写|答|回答|回复)[“「]?(不清楚|不知道|没有记录|未约定|未指定|未说明)[”」]?[。!]?\s*$");
            if (fallback.Success) return (context, fallback.Groups[1].Value);
        }
        if (context.Length > 0 && result.TryGetProperty("literal", out var literal)
            && Text(literal, "value") is { Length: > 0 and <= 24 } value
            && value.All(c => char.IsLetterOrDigit(c) || c is '.' or '-')
            && Text(literal, "source") is { Length: > 0 } source
            && result.TryGetProperty("hits", out var hits) && hits.ValueKind == JsonValueKind.Array
            && hits.GetArrayLength() == 1 && Text(hits[0], "refKind") == "trace"
            && Text(hits[0], "refId") == source && Text(hits[0], "snippet")?.Contains(value, StringComparison.Ordinal) == true)
            return (context, value);
        return (context, null);
    }

    public Task<JsonElement> RememberAsync(string userMessage, string assistantResponse, string sessionId, CancellationToken cancellationToken = default)
        => CallToolAsync("memos_remember", new { user_message = userMessage, assistant_response = assistantResponse, session_id = sessionId }, cancellationToken);

    public Task<JsonElement> HealthAsync(CancellationToken cancellationToken = default)
        => CallToolAsync("memos_health", new { }, cancellationToken);

    public Task<JsonElement> ListRecentAsync(int limit = 10, CancellationToken cancellationToken = default)
        => CallToolAsync("memos_list_recent", new { limit }, cancellationToken);

    private async Task<JsonElement> CallToolAsync(string name, object arguments, CancellationToken cancellationToken)
    {
        await StartAsync(cancellationToken);
        var result = await RequestAsync("tools/call", new Dictionary<string, object?>
        {
            ["name"] = name,
            ["arguments"] = arguments,
        }, cancellationToken);
        if (result.TryGetProperty("isError", out var isError) && isError.ValueKind == JsonValueKind.True)
            throw new InvalidOperationException(ReadToolText(result));
        var text = ReadToolText(result);
        using var document = JsonDocument.Parse(text);
        return document.RootElement.Clone();
    }

    private static string ReadToolText(JsonElement result)
    {
        if (!result.TryGetProperty("content", out var content) || content.GetArrayLength() == 0)
            throw new InvalidOperationException("MemOS MCP 返回内容为空");
        return content[0].GetProperty("text").GetString() ?? "{}";
    }

    private async Task<JsonElement> RequestAsync(string method, object parameters, CancellationToken cancellationToken)
    {
        if (_process is null || _process.HasExited) throw new InvalidOperationException($"MemOS MCP 未运行。{LastDiagnostic}");
        var id = Interlocked.Increment(ref _nextId);
        var completion = new TaskCompletionSource<JsonElement>(TaskCreationOptions.RunContinuationsAsynchronously);
        if (!_pending.TryAdd(id, completion)) throw new InvalidOperationException("重复的 MCP 请求编号");
        try
        {
            await WriteMessageAsync(new { jsonrpc = "2.0", id, method, @params = parameters }, cancellationToken);
            using var registration = cancellationToken.Register(() => completion.TrySetCanceled(cancellationToken));
            return await completion.Task;
        }
        finally
        {
            _pending.TryRemove(id, out _);
        }
    }

    private Task NotifyAsync(string method, object parameters, CancellationToken cancellationToken)
        => WriteMessageAsync(new { jsonrpc = "2.0", method, @params = parameters }, cancellationToken);

    private async Task WriteMessageAsync(object message, CancellationToken cancellationToken)
    {
        if (_process is null) throw new InvalidOperationException("MemOS MCP 未启动");
        await _writeGate.WaitAsync(cancellationToken);
        try
        {
            await _process.StandardInput.WriteLineAsync(JsonSerializer.Serialize(message).AsMemory(), cancellationToken);
            await _process.StandardInput.FlushAsync(cancellationToken);
        }
        finally
        {
            _writeGate.Release();
        }
    }

    private async Task ReadResponsesAsync(Process process)
    {
        try
        {
            while (await process.StandardOutput.ReadLineAsync() is { } line)
            {
                using var document = JsonDocument.Parse(line);
                var root = document.RootElement;
                if (!root.TryGetProperty("id", out var idElement) || !idElement.TryGetInt64(out var id)) continue;
                if (!_pending.TryGetValue(id, out var completion)) continue;
                if (root.TryGetProperty("error", out var error))
                    completion.TrySetException(new InvalidOperationException(error.ToString()));
                else if (root.TryGetProperty("result", out var result))
                    completion.TrySetResult(result.Clone());
            }
            FailPending(new EndOfStreamException($"MemOS MCP 已关闭。{LastDiagnostic}"));
        }
        catch (Exception error)
        {
            FailPending(error);
        }
    }

    private async Task ReadDiagnosticsAsync(Process process)
    {
        while (await process.StandardError.ReadLineAsync() is { } line)
        {
            lock (_stderr)
            {
                _stderr.AppendLine(line);
                if (_stderr.Length > 8_000) _stderr.Remove(0, _stderr.Length - 8_000);
            }
        }
    }

    private void FailPending(Exception error)
    {
        foreach (var completion in _pending.Values) completion.TrySetException(error);
    }

    private async Task StopProcessAsync()
    {
        var process = _process;
        _process = null;
        if (process is null) return;
        try { process.StandardInput.Close(); } catch { }
        if (!process.HasExited)
        {
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(5));
            try { await process.WaitForExitAsync(timeout.Token); }
            catch (OperationCanceledException)
            {
                if (!process.HasExited) process.Kill(entireProcessTree: false);
            }
        }
        process.Dispose();
    }

    public async ValueTask DisposeAsync()
    {
        await StopProcessAsync();
        if (_readerTask is not null) try { await _readerTask; } catch { }
        if (_stderrTask is not null) try { await _stderrTask; } catch { }
        _startGate.Dispose();
        _writeGate.Dispose();
    }
}
