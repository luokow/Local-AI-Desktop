using System.Diagnostics;
using System.IO;
using System.Net.Sockets;
using System.Text.Json;

namespace QwenLocalChat.Core;

public sealed record LocalModelOptions(
    Uri HealthUri,
    Uri ChatCompletionsUri,
    string ServerExecutable,
    string ModelFile,
    string LogFile,
    int Port,
    string ModelAlias,
    int ContextSize,
    int GpuLayers,
    bool ReasoningEnabled,
    bool UseJinja,
    int ParallelSlots,
    int StartupTimeoutSeconds,
    string BindHost = "127.0.0.1",
    string StartLockFile = "",
    string LifecycleLogFile = "",
    string ConfigSha256 = "",
    bool VerifyServiceIdentity = false,
    IReadOnlyList<string>? RuntimeFlags = null);

public sealed record ModelAvailability(bool Reused, int? OwnedProcessId);

public interface IModelProcessLauncher
{
    IOwnedModelProcess Start(LocalModelOptions options);
}

public interface IOwnedModelProcess : IAsyncDisposable
{
    int Id { get; }
    bool HasExited { get; }
    Task StopAsync(CancellationToken cancellationToken = default);
}

public sealed class QwenServiceManager(
    LocalModelOptions options,
    IModelProcessLauncher launcher,
    HttpClient? httpClient = null) : ILocalModelService
{
    private readonly HttpClient _http = httpClient ?? new HttpClient(new SocketsHttpHandler { UseProxy = false });
    private readonly bool _checkLocalListener = httpClient is null && options.HealthUri.IsLoopback
        && options.HealthUri.Port == options.Port;
    private readonly SemaphoreSlim _startGate = new(1, 1);
    private IOwnedModelProcess? _ownedProcess;
    private bool _lastIdentityPartial;

    public bool OwnsModel => _ownedProcess is { HasExited: false };
    public int? OwnedProcessId => OwnsModel ? _ownedProcess!.Id : null;

    /// <summary>
    /// Live per-request context window from the server (after start/reuse). Falls back to the
    /// configured <see cref="LocalModelOptions.ContextSize"/> when /props is unavailable.
    /// With --kv-unified this is typically the shared pool size; without it, often ctx/parallel.
    /// </summary>
    public int EffectiveContextSize { get; private set; } = options.ContextSize;
    public bool SupportsVision { get; private set; }
    public bool? AutoReasoningSupport { get; private set; }

    public async Task<bool> IsHealthyAsync(CancellationToken cancellationToken = default)
    {
        try
        {
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
            timeout.CancelAfter(TimeSpan.FromSeconds(2));
            using var response = await _http.GetAsync(options.HealthUri, timeout.Token);
            return response.IsSuccessStatusCode;
        }
        catch (Exception error) when (error is HttpRequestException or TaskCanceledException)
        {
            return false;
        }
    }

    public async Task<ModelAvailability> EnsureAvailableAsync(CancellationToken cancellationToken = default)
    {
        await _startGate.WaitAsync(cancellationToken);
        try
        {
            if (_ownedProcess is { HasExited: true })
            {
                await _ownedProcess.DisposeAsync();
                _ownedProcess = null;
            }
            if (await IsHealthyTargetAsync(cancellationToken))
            {
                await ConfirmAvailabilityAsync(cancellationToken);
                await ModelServiceLifecycleLog.AppendAsync(options, "reuse", "qwen_local_start", IdentityAuditResult(), OwnedProcessId, cancellationToken: cancellationToken);
                return new ModelAvailability(_ownedProcess is null, OwnedProcessId);
            }

            if (_ownedProcess is null && string.IsNullOrWhiteSpace(options.StartLockFile) && await IsPortOccupiedAsync(cancellationToken))
                throw new InvalidOperationException($"端口 {options.BindHost}:{options.Port} 已被占用，但没有返回健康且身份匹配的文本模型服务；已停止自动启动，未终止占用端口的进程");

            ModelServiceStartLock? crossProcessLock = null;
            if (_ownedProcess is null && !string.IsNullOrWhiteSpace(options.StartLockFile))
            {
                crossProcessLock = await ModelServiceStartLock.AcquireAsync(
                    options.StartLockFile,
                    "qwen-local",
                    options.ConfigSha256,
                    TimeSpan.FromSeconds(options.StartupTimeoutSeconds),
                    IsHealthyTargetAsync,
                    cancellationToken);
                if (crossProcessLock is null)
                {
                    await ConfirmAvailabilityAsync(cancellationToken);
                    await ModelServiceLifecycleLog.AppendAsync(options, "reuse", "qwen_local_start", IdentityAuditResult(), cancellationToken: cancellationToken);
                    return new ModelAvailability(true, null);
                }
            }

            await using (crossProcessLock)
            {
                if (await IsHealthyTargetAsync(cancellationToken))
                {
                    await ConfirmAvailabilityAsync(cancellationToken);
                    await ModelServiceLifecycleLog.AppendAsync(options, "reuse", "qwen_local_start", IdentityAuditResult(), cancellationToken: cancellationToken);
                    return new ModelAvailability(true, null);
                }
                if (_ownedProcess is null && await IsPortOccupiedAsync(cancellationToken))
                    throw new InvalidOperationException($"端口 {options.BindHost}:{options.Port} 在取得启动锁后被未知进程占用；已拒绝启动");
                _ownedProcess ??= launcher.Start(options);

                var deadline = DateTimeOffset.UtcNow.AddSeconds(options.StartupTimeoutSeconds);
                while (DateTimeOffset.UtcNow < deadline)
                {
                    cancellationToken.ThrowIfCancellationRequested();
                    if (_ownedProcess.HasExited)
                        throw new InvalidOperationException($"文本模型服务进程已退出，请查看日志：{options.LogFile}");
                    if (await IsHealthyTargetAsync(cancellationToken))
                    {
                        await ConfirmAvailabilityAsync(cancellationToken);
                        await ModelServiceLifecycleLog.AppendAsync(options, "start", "qwen_local_start", IdentityAuditResult(), _ownedProcess.Id, cancellationToken: cancellationToken);
                        return new ModelAvailability(false, _ownedProcess.Id);
                    }
                    await Task.Delay(250, cancellationToken);
                }
                throw new TimeoutException($"文本模型服务在 {options.StartupTimeoutSeconds} 秒内未就绪，请查看日志：{options.LogFile}");
            }
        }
        catch
        {
            await ModelServiceLifecycleLog.AppendAsync(options, "ensure", "qwen_local_start", "failed", OwnedProcessId, "ensure_failed", cancellationToken: CancellationToken.None);
            throw;
        }
        finally
        {
            _startGate.Release();
        }
    }

    /// <summary>
    /// Drop idle llama-server slot KV so a new Local AI thread does not inherit
    /// the previous conversation's cached prompt. Best-effort: older servers
    /// without /slots are ignored.
    /// </summary>
    public async Task<int> EraseIdleSlotsAsync(CancellationToken cancellationToken = default)
    {
        try
        {
            var slotsUri = new Uri(options.HealthUri, "/slots");
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
            timeout.CancelAfter(TimeSpan.FromSeconds(2));
            using var response = await _http.GetAsync(slotsUri, timeout.Token);
            if (!response.IsSuccessStatusCode) return 0;
            await using var stream = await response.Content.ReadAsStreamAsync(timeout.Token);
            using var document = await JsonDocument.ParseAsync(stream, cancellationToken: timeout.Token);
            var ids = ModelSessionCache.IdleSlotIds(document.RootElement);
            var erased = 0;
            foreach (var id in ids)
            {
                var eraseUri = new Uri(options.HealthUri, $"/slots/{id}?action=erase");
                using var eraseTimeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
                eraseTimeout.CancelAfter(TimeSpan.FromSeconds(2));
                using var erase = await _http.PostAsync(eraseUri, content: null, eraseTimeout.Token);
                if (erase.IsSuccessStatusCode) erased++;
            }
            return erased;
        }
        catch (Exception error) when (error is HttpRequestException or TaskCanceledException or JsonException or IOException)
        {
            return 0;
        }
    }

    public bool HasLocalListener => !LocalServicePort.HasNoListener(options.Port);

    /// <summary>Unknown and unreadable slot states are treated as busy.</summary>
    public async Task<bool> HasBusySlotsAsync(CancellationToken cancellationToken = default)
    {
        if (LocalServicePort.HasNoListener(options.Port)) return false;
        try
        {
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
            timeout.CancelAfter(TimeSpan.FromSeconds(2));
            using var response = await _http.GetAsync(new Uri(options.HealthUri, "/slots"), timeout.Token);
            if (!response.IsSuccessStatusCode) return true;
            await using var stream = await response.Content.ReadAsStreamAsync(timeout.Token);
            using var document = await JsonDocument.ParseAsync(stream, cancellationToken: timeout.Token);
            var slots = document.RootElement.ValueKind == JsonValueKind.Array
                ? document.RootElement.EnumerateArray().ToArray()
                : document.RootElement.TryGetProperty("slots", out var list) && list.ValueKind == JsonValueKind.Array
                    ? list.EnumerateArray().ToArray() : null;
            if (slots is null) return true;
            foreach (var slot in slots)
            {
                if (slot.ValueKind != JsonValueKind.Object) return true;
                var hasProcessing = slot.TryGetProperty("is_processing", out var processing)
                    && processing.ValueKind is JsonValueKind.True or JsonValueKind.False;
                var hasAlternate = slot.TryGetProperty("processing", out var alternate)
                    && alternate.ValueKind is JsonValueKind.True or JsonValueKind.False;
                if (hasProcessing || hasAlternate)
                {
                    if (processing.ValueKind == JsonValueKind.True || alternate.ValueKind == JsonValueKind.True)
                        return true;
                    continue; // idle slots retain the previous id_task on some server versions
                }
                if (slot.TryGetProperty("id_task", out var task) && task.TryGetInt32(out var id) && id >= 0)
                    return true;
                return true; // an unrecognised slot shape is not safe to stop
            }
            return false;
        }
        catch (Exception error) when (error is HttpRequestException or TaskCanceledException or JsonException or IOException)
        {
            return true;
        }
    }

    private async Task ConfirmAvailabilityAsync(CancellationToken cancellationToken)
    {
        // Metadata is optional. A child exiting while metadata was being read
        // is not a successful launch, even when the first health check passed.
        await RefreshEffectiveContextSizeAsync(cancellationToken);
        cancellationToken.ThrowIfCancellationRequested();
        if (_ownedProcess is { HasExited: true })
            throw new InvalidOperationException($"文本模型服务进程已退出，请查看日志：{options.LogFile}");
    }

    /// <summary>Read live n_ctx from llama-server /props (best-effort).</summary>
    public async Task RefreshEffectiveContextSizeAsync(CancellationToken cancellationToken = default)
    {
        SupportsVision = false;
        AutoReasoningSupport = null;
        try
        {
            var propsUri = new Uri(options.HealthUri, "/props");
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
            timeout.CancelAfter(TimeSpan.FromSeconds(2));
            using var response = await _http.GetAsync(propsUri, timeout.Token);
            if (!response.IsSuccessStatusCode) return;
            await using var stream = await response.Content.ReadAsStreamAsync(timeout.Token);
            using var document = await JsonDocument.ParseAsync(stream, cancellationToken: timeout.Token);
            AutoReasoningSupport = ChatThinkingPolicy.ReadAutoReasoning(document.RootElement);
            SupportsVision = document.RootElement.TryGetProperty("modalities", out var modalities)
                && modalities.ValueKind == JsonValueKind.Object && modalities.TryGetProperty("vision", out var vision)
                && vision.ValueKind == JsonValueKind.True;
            if (document.RootElement.TryGetProperty("default_generation_settings", out var settings)
                && settings.TryGetProperty("n_ctx", out var nCtx)
                && nCtx.TryGetInt32(out var value)
                && value >= 512)
            {
                EffectiveContextSize = value;
            }
        }
        catch (Exception error) when (error is HttpRequestException or TaskCanceledException or JsonException or IOException)
        {
            // Keep last known / configured value.
        }
    }

    private async Task<bool> IsPortOccupiedAsync(CancellationToken cancellationToken)
    {
        using var client = new TcpClient();
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeout.CancelAfter(TimeSpan.FromMilliseconds(500));
        try
        {
            await client.ConnectAsync(options.BindHost, options.Port, timeout.Token);
            return true;
        }
        catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
        {
            return false;
        }
        catch (SocketException)
        {
            return false;
        }
    }

    // Profile selection and cross-workspace handoff must never stop an
    // externally started server, or a replacement that arrived during a probe.
    public async Task<bool> TryStopOwnedIdleAsync(int expectedPid, string reason, CancellationToken cancellationToken = default)
    {
        await _startGate.WaitAsync(cancellationToken);
        try
        {
            if (OwnedProcessId != expectedPid || !await IsHealthyAsync(cancellationToken)
                || await HasBusySlotsAsync(cancellationToken) || OwnedProcessId != expectedPid) return false;
            cancellationToken.ThrowIfCancellationRequested();
            await StopOwnedCoreAsync(reason, CancellationToken.None);
            return !OwnsModel && await LocalServicePort.WaitForReleaseAsync(options.Port, CancellationToken.None);
        }
        finally { _startGate.Release(); }
    }

    public async Task StopOwnedAsync(string reason = "qwen_local_stop", CancellationToken cancellationToken = default)
    {
        await _startGate.WaitAsync(cancellationToken);
        try { await StopOwnedCoreAsync(reason, cancellationToken); }
        finally { _startGate.Release(); }
    }

    private async Task StopOwnedCoreAsync(string reason, CancellationToken cancellationToken)
    {
        if (_ownedProcess is null) return;
        var stoppedPid = _ownedProcess.Id;
        await _ownedProcess.StopAsync(cancellationToken);
        await _ownedProcess.DisposeAsync();
        _ownedProcess = null;
        await ModelServiceLifecycleLog.AppendAsync(options, "stop", reason, "success", stoppedPid, cancellationToken: cancellationToken);
    }

    /// <summary>
    /// Stop the local model service: owned process first; if the port is still healthy
    /// (reused from a previous session), stop the listener only when it is our server exe.
    /// </summary>
    public async Task StopServiceAsync(CancellationToken cancellationToken = default)
    {
        await StopOwnedAsync("user_exit_stop", cancellationToken);
        if (LocalServicePort.HasNoListener(options.Port) || !await IsHealthyAsync(cancellationToken))
            return;

        var pid = await TryFindListeningPidAsync(options.Port, cancellationToken);
        if (pid is null) return;

        try
        {
            using var process = Process.GetProcessById(pid.Value);
            string? path = null;
            try { path = process.MainModule?.FileName; } catch { /* access denied / exited */ }
            if (string.IsNullOrWhiteSpace(path)) return;

            var expected = Path.GetFullPath(options.ServerExecutable);
            var actual = Path.GetFullPath(path);
            if (!string.Equals(expected, actual, StringComparison.OrdinalIgnoreCase))
                return;

            // Reuse validation may intentionally allow a partially identified
            // endpoint, but stopping is destructive. Always require an exact
            // alias match here so another profile hosted by the same binary and
            // port can never be terminated by this page.
            await EnsureExpectedAliasForCloseAsync(cancellationToken);

            try
            {
                process.Kill(entireProcessTree: false);
                await process.WaitForExitAsync(cancellationToken);
            }
            catch (InvalidOperationException)
            {
                // The inspected listener exited between identity validation and kill.
                return;
            }
            await ModelServiceLifecycleLog.AppendAsync(options, "stop", "user_exit_stop", "success", pid, cancellationToken: cancellationToken);
        }
        catch (ArgumentException)
        {
            // process already gone
        }
    }

    private async Task<bool> IsHealthyTargetAsync(CancellationToken cancellationToken)
    {
        _lastIdentityPartial = false;
        // On Windows a cold loopback connect can consume the full health timeout
        // before and again inside the start lock. Only skip a known absent listener.
        // Keep the final port-conflict check, startup lock and identity checks.
        cancellationToken.ThrowIfCancellationRequested();
        if (_checkLocalListener && LocalServicePort.HasNoListener(options.Port)) return false;
        if (!await IsHealthyAsync(cancellationToken)) return false;
        if (!options.VerifyServiceIdentity) return true;

        var pid = await TryFindListeningPidAsync(options.Port, cancellationToken);
        if (pid is null)
        {
            _lastIdentityPartial = true;
            return true; // health is real, but listener identity is partial
        }
        string? actualPath = null;
        try
        {
            using var process = Process.GetProcessById(pid.Value);
            actualPath = process.MainModule?.FileName;
        }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException or System.ComponentModel.Win32Exception)
        {
            _lastIdentityPartial = true;
            return true; // access denied or race: reportable partial, never a reason to kill
        }
        if (string.IsNullOrWhiteSpace(actualPath))
        {
            _lastIdentityPartial = true;
            return true;
        }
        if (!string.Equals(Path.GetFullPath(actualPath), Path.GetFullPath(options.ServerExecutable), StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException($"端口 {options.BindHost}:{options.Port} 的健康服务进程路径与共享配置不一致，拒绝复用");

        try
        {
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
            timeout.CancelAfter(TimeSpan.FromSeconds(2));
            using var response = await _http.GetAsync(new Uri(options.HealthUri, "/v1/models"), timeout.Token);
            if (!response.IsSuccessStatusCode)
            {
                _lastIdentityPartial = true;
                return true;
            }
            await using var stream = await response.Content.ReadAsStreamAsync(timeout.Token);
            using var document = await JsonDocument.ParseAsync(stream, cancellationToken: timeout.Token);
            if (!document.RootElement.TryGetProperty("data", out var data) || data.ValueKind != JsonValueKind.Array)
            {
                _lastIdentityPartial = true;
                return true;
            }
            var aliases = data.EnumerateArray()
                .Where(item => item.TryGetProperty("id", out var id) && id.ValueKind == JsonValueKind.String)
                .Select(item => item.GetProperty("id").GetString())
                .Where(alias => !string.IsNullOrWhiteSpace(alias))
                .ToArray();
            if (aliases.Length == 0)
            {
                _lastIdentityPartial = true;
                return true;
            }
            if (aliases.Length > 0 && !aliases.Contains(options.ModelAlias, StringComparer.Ordinal))
                throw new InvalidOperationException($"端口 {options.BindHost}:{options.Port} 的模型别名与共享配置不一致，拒绝复用");
        }
        catch (Exception error) when (error is HttpRequestException or TaskCanceledException or JsonException or IOException)
        {
            _lastIdentityPartial = true;
            return true; // alias unavailable is partial after executable path matched
        }
        return true;
    }

    private async Task EnsureExpectedAliasForCloseAsync(CancellationToken cancellationToken)
    {
        try
        {
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
            timeout.CancelAfter(TimeSpan.FromSeconds(2));
            using var response = await _http.GetAsync(new Uri(options.HealthUri, "/v1/models"), timeout.Token);
            if (!response.IsSuccessStatusCode)
                throw new InvalidOperationException($"无法验证端口 {options.BindHost}:{options.Port} 的模型别名，已拒绝关闭服务");

            await using var stream = await response.Content.ReadAsStreamAsync(timeout.Token);
            using var document = await JsonDocument.ParseAsync(stream, cancellationToken: timeout.Token);
            if (!document.RootElement.TryGetProperty("data", out var data) || data.ValueKind != JsonValueKind.Array)
                throw new InvalidOperationException($"端口 {options.BindHost}:{options.Port} 未返回模型别名，已拒绝关闭服务");

            var aliases = data.EnumerateArray()
                .Where(item => item.TryGetProperty("id", out var id) && id.ValueKind == JsonValueKind.String)
                .Select(item => item.GetProperty("id").GetString())
                .Where(alias => !string.IsNullOrWhiteSpace(alias))
                .ToArray();
            if (!aliases.Contains(options.ModelAlias, StringComparer.Ordinal))
                throw new InvalidOperationException($"端口 {options.BindHost}:{options.Port} 的模型别名与当前档案不一致，拒绝关闭服务");
        }
        catch (Exception error) when (error is HttpRequestException or TaskCanceledException or JsonException or IOException)
        {
            throw new InvalidOperationException($"无法验证端口 {options.BindHost}:{options.Port} 的模型别名，已拒绝关闭服务", error);
        }
    }

    private string IdentityAuditResult() => _lastIdentityPartial ? "partial" : "success";

    /// <summary>Best-effort PID lookup for a TCP listener on 127.0.0.1:port via netstat.</summary>
    internal static async Task<int?> TryFindListeningPidAsync(int port, CancellationToken cancellationToken = default)
    {
        try
        {
            var start = new ProcessStartInfo
            {
                FileName = "netstat",
                Arguments = "-ano -p tcp",
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
            };
            using var process = Process.Start(start);
            if (process is null) return null;
            var output = await process.StandardOutput.ReadToEndAsync(cancellationToken);
            await process.WaitForExitAsync(cancellationToken);

            // Example:  TCP    127.0.0.1:18135    0.0.0.0:0    LISTENING    12345
            var needle = $":{port}";
            foreach (var raw in output.Split(['\r', '\n'], StringSplitOptions.RemoveEmptyEntries))
            {
                var line = raw.Trim();
                if (line.Length == 0) continue;
                if (line.IndexOf("LISTENING", StringComparison.OrdinalIgnoreCase) < 0) continue;
                if (line.IndexOf(needle, StringComparison.Ordinal) < 0) continue;
                // Prefer loopback listeners for this app's fixed security boundary.
                if (line.IndexOf("127.0.0.1", StringComparison.Ordinal) < 0
                    && line.IndexOf("[::1]", StringComparison.Ordinal) < 0)
                    continue;

                var parts = line.Split(' ', StringSplitOptions.RemoveEmptyEntries);
                if (parts.Length < 5) continue;
                if (int.TryParse(parts[^1], out var pid) && pid > 0)
                    return pid;
            }
        }
        catch
        {
            return null;
        }

        return null;
    }

    public ValueTask DisposeAsync()
    {
        _http.Dispose();
        _startGate.Dispose();
        if (_ownedProcess is not null) return _ownedProcess.DisposeAsync();
        return ValueTask.CompletedTask;
    }
}
