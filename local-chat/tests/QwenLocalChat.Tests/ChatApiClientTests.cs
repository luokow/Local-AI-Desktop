using System.Globalization;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using QwenLocalChat.Core;

internal static partial class ChatApiClientTests
{
    private const string Key = "fixture-chat-wire-key";
    private const string Hidden = "fixture-private-detail";
    private const string First = "data: {\"choices\":[{\"delta\":{\"content\":\"青\"},\"finish_reason\":null}]}\n\n";
    private const string Stop = "data: {\"choices\":[{\"delta\":{},\"finish_reason\":\"stop\"}]}\n\n";
    private const string Done = "data: [DONE]\n\n";

    public static void JsonRequest()
    {
        var result = Exchange(false, """
            {"choices":[{"index":0,"message":{"role":"assistant","reasoning_content":"fixture-private-detail","content":"北岸"},"finish_reason":"length"}],
             "usage":{"prompt_tokens":27,"completion_tokens":4,"total_tokens":31}}
            """);
        Check(result.Success() is { Content: "北岸", FinishReason: "length", PromptTokens: 27, CompletionTokens: 4 },
            "JSON reply lost visible text, finish reason or usage.");
    }

    public static void StreamResponse()
    {
        var result = Exchange(true,
            ": keep-alive\r\n\r\n" +
            "data: {\"choices\":[{\"delta\":{\"role\":\"assistant\",\"content\":null,\"reasoning_content\":\"\"}}]}\r\n\r\n" +
            "data: {\"choices\":[{\"delta\":{\"reasoning_content\":\"fixture-private-detail\"}}]}\n\n" + First,
            afterDelta: "data: {\"choices\":[{\"delta\":{\"content\":\"石桥\"},\"finish_reason\":null}]}\n\n" + Stop +
                        "data: {\"choices\":[],\"usage\":{\"prompt_tokens\":19,\"completion_tokens\":7,\"total_tokens\":26}}\n\n" + Done);
        Check(result.Success() is { Content: "青石桥", FinishReason: "stop", PromptTokens: 19, CompletionTokens: 7 },
            "SSE response lost content, finish reason or a separate usage event.");
        Check(result.Deltas is ["青", "石桥"], "SSE callback should emit visible increments only.");
    }

    public static void SecretEcho()
    {
        var echo = Exchange(true, First +
            "data: {\"choices\":[{\"delta\":{\"content\":\"fixture-chat-\"}}]}\n\n" +
            "data: {\"choices\":[{\"delta\":{\"content\":\"wire-key\"}}]}\n\n" + Stop + Done);
        echo.Failure();
        Check(echo.Deltas is ["青"], "A split echo of the key appeared in the live preview.");
        var error = Exchange(false, """{"error":{"message":"fixture-private-detail: fixture-chat-wire-key"}}""");
        error.Failure();
        var json = Exchange(false, """{"choices":[{"message":{"content":"fixture-chat-wire-key"}}]}""");
        json.Failure();
    }

    public static void ContinuationBoundary()
    {
        const string partial = "已写到 fixture-chat-";
        const string suffix = "data: {\"choices\":[{\"delta\":{\"content\":\"  wire-\"}}]}\n\n" +
            "data: {\"choices\":[{\"delta\":{\"content\":\"key\"}}]}\n\n";
        var echo = Exchange(true, suffix + Stop + Done, previous: partial);
        echo.Failure();
        Check(!AssistantContinuation.MergeResponse(partial, string.Concat(echo.Deltas)).Contains(Key),
            "A key split over two requests appeared before completion.");
        Exchange(false, """{"choices":[{"message":{"content":"wire-key"}}]}""", previous: partial).Failure();
        var normal = Exchange(true, suffix + Stop + Done, previous: "已写到 fixture-chats-");
        Check(normal.Success().Content.Trim() == "wire-key", "A similar but unrelated prefix blocked a normal continuation.");
    }

    public static void SingleAnswer()
    {
        const string end = "data: {\"choices\":[{\"index\":0,\"delta\":{\"content\":\"河\"},\"finish_reason\":\"stop\"}]}\n\n";
        const string other = "data: {\"choices\":[{\"index\":1,\"delta\":{\"content\":\"岔道\"}}]}\n\n";
        var same = Exchange(true, First + First + end + Done);
        Check(same.Success().Content == "青青河" && same.Deltas is ["青", "青", "河"],
            "Ordinary repeated tokens within one answer must be preserved.");
        foreach (var invalid in new[] { end + end, First + other, end + other })
        {
            var rejected = Exchange(true, invalid + Done);
            rejected.Failure();
            Check(rejected.Deltas.Count == 1 && rejected.Deltas[0] is "青" or "河",
                "A repeated terminal event or an unrelated choice changed the answer.");
        }
    }

    public static void HttpErrors()
    {
        foreach (var stream in new[] { false, true })
        {
            var result = Exchange(stream, """{"error":{"message":"fixture-private-detail: Bearer fixture-chat-wire-key"}}""",
                status: "401 Unauthorized");
            var error = result.Failure();
            Check(error.Message.Contains("401", StringComparison.Ordinal), "The authentication failure lost its HTTP status.");
            Check(result.Deltas.Count == 0, "A rejected request produced a visible answer.");
        }
    }

    public static void ProviderDiagnostics()
    {
        ChatApiRequestException Limited(string body, string? retry = null)
            => (ChatApiRequestException)Exchange(false, body, "429 Too Many Requests", retryAfter: retry).Failure();
        var spent = Limited("""{"error":{"type":"insufficient_quota","code":"project_spend_limit_exceeded","message":"fixture-private-detail"}}""","17");
        Check(spent.StatusCode == 429 && spent.Message.Contains("项目") && spent.EnglishMessage.Contains("project")
            && !spent.Message.Contains("17"), "A project spend limit was treated like an ordinary retryable 429.");
        var empty = Limited("""{"error":{"code":"credit_balance_exhausted","message":"fixture-chat-wire-key"}}""");
        Check(empty.Message.Contains("余额") && empty.Message != spent.Message, "A spent balance lost its own remedy.");
        var slow = Limited("""{"error":{"type":"rate_limit_error","message":"fixture-private-detail"}}""", "17");
        Check(slow.Message.Contains("17") && slow.EnglishMessage.Contains("17") && slow.Message.Contains("频"),
            "A known rate limit lost Retry-After.");
        var unknown = Limited("""{"error":{"code":"fixture-private-detail","message":"project_spend_limit_exceeded"}}""");
        Check(!unknown.Message.Contains("项目") && unknown.Message == Limited("not JSON").Message
            && unknown.Message == Limited(new string('x', 40000)).Message,
            "Untrusted or invalid details must leave the generic fallback intact.");
        var ambiguous = Limited("""{"error":{"type":"insufficient_quota"}}""");
        Check(ambiguous.Message.Contains("额度") && !ambiguous.Message.Contains("余额"),
            "Ambiguous quota must not be reported as a confirmed empty balance.");
    }

    public static void RedirectRejected()
    {
        using var other = Listen();
        var result = Exchange(false, "", status: "302 Found", location: Address(other) + "/elsewhere");
        Check(!other.Pending(), "The client followed the redirect to another listener.");
        result.Failure();
    }

    public static void InterruptedStream()
    {
        var result = Exchange(true, First);
        result.Failure();
        Check(result.Deltas is ["青"], "The test did not reach the visible partial reply before EOF.");
    }

    public static void CancelPending()
    {
        var result = Exchange(true, ": waiting\n\n", cancel: true);
        Check(result.Error is OperationCanceledException && result.Deltas.Count == 0,
            "Stopping while waiting for the first token did not cancel the active request.");
    }

    public static void ReasoningOnly()
    {
        var result = Exchange(true,
            "data: {\"choices\":[{\"delta\":{\"reasoning_content\":\"fixture-private-detail\",\"content\":\"\"}}]}\n\n" +
            Stop + Done);
        result.Failure();
        Check(result.Deltas.Count == 0, "Reasoning was displayed as an answer.");
    }

    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }

    private sealed record Outcome(ChatCompletionResult? Answer, Exception? Error, List<string> Deltas)
    {
        internal ChatCompletionResult Success() => Answer ?? throw new InvalidOperationException("Expected an API reply.", Error);

        internal Exception Failure()
        {
            var error = Error ?? throw new InvalidOperationException("Invalid API response was accepted.");
            if (error is not ChatApiRequestException api)
                throw new InvalidOperationException("The service error was not classified as an API failure.", error);
            Check(!api.EnglishMessage.Contains("timed out", StringComparison.OrdinalIgnoreCase)
                && !api.EnglishMessage.Contains(Hidden, StringComparison.Ordinal)
                && !api.EnglishMessage.Contains(Key, StringComparison.Ordinal),
                "Unexpected timeout or unsafe translated error.");
            Check(!error.ToString().Contains(Hidden, StringComparison.Ordinal) && !error.ToString().Contains(Key, StringComparison.Ordinal),
                "The service's raw body or the fake key leaked through the error.");
            return error;
        }
    }

    private static TcpListener Listen()
    {
        var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        return listener;
    }

    private static string Address(TcpListener listener) => $"http://127.0.0.1:{((IPEndPoint)listener.LocalEndpoint).Port}";

    private static Outcome Exchange(bool stream, string body, string status = "200 OK",
        string? afterDelta = null, string? location = null, bool cancel = false, string? previous = null, string? retryAfter = null,
        Action<string>? inspect = null)
        => ExchangeAsync(stream, body, status, afterDelta, location, cancel, previous, retryAfter, inspect).GetAwaiter().GetResult();

    private static async Task<Outcome> ExchangeAsync(bool stream, string body, string status,
        string? afterDelta, string? location, bool cancel, string? previous, string? retryAfter, Action<string>? inspect)
    {
        using var server = Listen();
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        using var stop = new CancellationTokenSource();
        var token = limit.Token;
        var root = Directory.CreateTempSubdirectory("local-ai-wire-");
        try
        {
            var store = new ChatApiStore(root.FullName);
            var profile = store.Save(Address(server) + "/route/v1/", "fixture-model-X", Key);
            var connection = store.Open(profile);
            ChatMessage[] messages =
            [
                new("user", "天色？") { TurnId = "private-id", Sources = new ChatSourceMap("private-source", []) },
                new("assistant", "晴。"), new("user", "去哪？")
            ];
            var deltas = new List<string>();
            var visible = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            var call = ChatApiClient.CompleteAsync(connection, messages, stream, TimeSpan.FromSeconds(10),
                text => { deltas.Add(text); if (text == "青") visible.TrySetResult(); }, stop.Token, previous);
            var incoming = server.AcceptTcpClientAsync(token).AsTask();
            if (await Task.WhenAny(incoming, call) == call)
            {
                await call;
                throw new InvalidOperationException("The API call completed without reaching the listener.");
            }
            using var peer = await incoming;
            using var socket = peer.GetStream();
            await CheckRequestAsync(socket, stream, token);

            var kind = stream && status == "200 OK" ? "text/event-stream" : "application/json";
            var length = Encoding.UTF8.GetByteCount(body + afterDelta) + (cancel ? 1 : 0);
            var redirect = location is null ? "" : $"Location: {location}\r\n";
            if (retryAfter is not null) redirect += $"Retry-After: {retryAfter}\r\n";
            var headers = $"HTTP/1.1 {status}\r\n{redirect}Content-Type: {kind}; charset=utf-8\r\nContent-Length: {length}\r\nConnection: close\r\n\r\n";
            await socket.WriteAsync(Encoding.ASCII.GetBytes(headers), token);
            if (body.Length > 0) await socket.WriteAsync(Encoding.UTF8.GetBytes(body), token);
            if (afterDelta is not null)
            {
                // A buffering client cannot see the second event before delivering the first.
                await visible.Task.WaitAsync(TimeSpan.FromSeconds(5), token);
                var tail = Encoding.UTF8.GetBytes(afterDelta);
                var split = Array.IndexOf(tail, (byte)0xe7) + 1; // Inside the UTF-8 bytes for 石.
                await socket.WriteAsync(tail.AsMemory(0, split), token);
                await socket.WriteAsync(tail.AsMemory(split), token);
            }
            if (cancel) stop.Cancel();
            else socket.Close();

            Outcome result;
            try
            {
                // A cancelled request must not sit until its normal 10-second request timeout.
                var answer = await call.WaitAsync(TimeSpan.FromSeconds(cancel ? 3 : 12), token);
                result = new(answer, null, deltas);
            }
            catch (Exception error) when (call.IsCompleted)
            {
                result = new(null, error, deltas);
            }
            Check(!server.Pending(), "An API request triggered an unexpected second connection.");
            inspect?.Invoke(root.FullName);
            return result;
        }
        finally
        {
            stop.Cancel();
            limit.Cancel();
            root.Delete(recursive: true);
        }
    }

    private static async Task CheckRequestAsync(NetworkStream socket, bool stream, CancellationToken token)
    {
        // Latin-1 has one character per byte, so both HTTP length and chunk boundaries are byte-accurate.
        using var reader = new StreamReader(socket, Encoding.Latin1, false, 1024, leaveOpen: true);
        async Task<string> Line() => await reader.ReadLineAsync(token) ?? throw new EndOfStreamException();
        Check((await Line()).StartsWith("POST /route/v1/chat/completions HTTP/", StringComparison.Ordinal),
            "Expected the selected path prefix and a single chat/completions suffix.");
        var headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        while (await Line() is { Length: > 0 } header)
        {
            var fields = header.Split(':', 2);
            headers.Add(fields[0], fields[1].Trim());
        }
        Check(headers.GetValueOrDefault("Authorization") == "Bearer " + Key, "Missing or incorrect Bearer authentication.");
        Check(headers["Content-Type"].Split(';')[0].Trim().Equals("application/json", StringComparison.OrdinalIgnoreCase),
            "The API body must be JSON.");
        var body = new StringBuilder();
        async Task Read(int length)
        {
            Check(length is >= 0 and <= 16384, "Unexpected fixture request length.");
            var chars = new char[length];
            Check(await reader.ReadBlockAsync(chars.AsMemory(), token) == length, "Incomplete API request.");
            body.Append(chars);
        }
        if (headers.TryGetValue("Content-Length", out var count))
            await Read(int.Parse(count, CultureInfo.InvariantCulture));
        else
        {
            Check(headers["Transfer-Encoding"].Equals("chunked", StringComparison.OrdinalIgnoreCase), "Unknown request framing.");
            while (true)
            {
                var size = int.Parse((await Line()).Split(';')[0], NumberStyles.HexNumber, CultureInfo.InvariantCulture);
                if (size == 0) break;
                await Read(size);
                Check(await Line() == "", "Invalid HTTP chunk delimiter.");
            }
            Check(await Line() == "", "Unexpected trailers.");
        }
        using var actual = JsonDocument.Parse(Encoding.Latin1.GetBytes(body.ToString()));
        using var expected = JsonDocument.Parse($$"""
            {"model":"fixture-model-X","stream":{{(stream ? "true" : "false")}},"messages":[
             {"role":"user","content":"天色？"},{"role":"assistant","content":"晴。"},{"role":"user","content":"去哪？"}]}
            """);
        Check(JsonElement.DeepEquals(expected.RootElement, actual.RootElement),
            "Unexpected model, message order, stream mode, local fields, metadata or credentials in API body.");
    }
}
