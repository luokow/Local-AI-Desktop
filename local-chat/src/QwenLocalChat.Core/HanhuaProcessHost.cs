using System.Diagnostics;
using System.Text;
using System.Text.Json;

namespace QwenLocalChat.Core;

public static class HanhuaProgress
{
    public static HanhuaProgressEvent ParseLine(string line)
    {
        var raw = line ?? "";
        var trimmed = raw.Trim();
        if (string.IsNullOrEmpty(trimmed))
            return new("log", null, 0, 0, null, null, 0, null, 0, raw, false);
        try
        {
            using var doc = JsonDocument.Parse(trimmed);
            var root = doc.RootElement;
            if (root.ValueKind != JsonValueKind.Object)
                return new("log", null, 0, 0, trimmed, null, 0, null, 0, raw, false);
            var type = ReadString(root, "type") ?? ReadString(root, "event");
            if (type is not "progress" and not "phase" and not "done" and not "error")
                return new("log", null, 0, 0, trimmed, null, 0, null, 0, raw, false);
            return new(
                type,
                ReadString(root, "phase"),
                ReadInt(root, "done"),
                ReadInt(root, "total"),
                ReadString(root, "message"),
                ReadString(root, "output"),
                ReadInt(root, "empty"),
                ReadString(root, "outcome"),
                ReadInt(root, "image_pages"),
                raw,
                true,
                ReadString(root, "review_state"));
        }
        catch (JsonException)
        {
            return new("log", null, 0, 0, trimmed, null, 0, null, 0, raw, false);
        }
    }

    public static HanhuaPhase? TryPhase(string? value)
        => value?.Trim().ToLowerInvariant() switch
        {
            "copy" => HanhuaPhase.Copy,
            "extract" => HanhuaPhase.Extract,
            "translate" => HanhuaPhase.Translate,
            "inject" => HanhuaPhase.Inject,
            "ocr" => HanhuaPhase.Ocr,
            "fill" => HanhuaPhase.Fill,
            "typeset" => HanhuaPhase.Typeset,
            _ => null,
        };

    private static string? ReadString(JsonElement root, string name)
        => root.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String
            ? value.GetString()
            : null;

    private static int ReadInt(JsonElement root, string name)
    {
        if (!root.TryGetProperty(name, out var value)) return 0;
        if (value.ValueKind == JsonValueKind.Number && value.TryGetInt32(out var n)) return n;
        if (value.ValueKind == JsonValueKind.String && int.TryParse(value.GetString(), out n)) return n;
        return 0;
    }
}

public sealed class HanhuaProcessHost
{
    public async Task<int> RunAsync(
        HanhuaLaunch launch,
        Action<HanhuaProgressEvent> onEvent,
        Action<string> onLog,
        CancellationToken cancellationToken)
    {
        var start = CreateStartInfo(launch, redirect: true);
        return await RunProcessAsync(start, onEvent, onLog, cancellationToken);
    }

    public static ProcessStartInfo CreateStartInfo(HanhuaLaunch launch, bool redirect = false)
    {
        var start = new ProcessStartInfo
        {
            FileName = launch.FileName,
            WorkingDirectory = launch.WorkingDirectory,
            UseShellExecute = false,
            RedirectStandardOutput = redirect,
            RedirectStandardError = redirect,
            CreateNoWindow = true,
        };
        if (redirect)
        {
            start.StandardOutputEncoding = new UTF8Encoding(false);
            start.StandardErrorEncoding = new UTF8Encoding(false);
        }
        // A blank project glossary must override any inherited process setting.
        start.Environment.Remove(HanhuaCommand.PackRootEnv);
        start.Environment.Remove(HanhuaCommand.GlossaryEnv);
        start.Environment.Remove(HanhuaCommand.ApiScopeEnv);
        start.Environment.Remove(HanhuaCommand.CloudConfigEnv);
        start.Environment.Remove(HanhuaCommand.UnityEngineEnv);
        start.Environment.Remove("HANHUA_API_BATCH");
        start.Environment.Remove("HANHUA_ENGINE");
        foreach (var argument in launch.Arguments)
            start.ArgumentList.Add(argument);
        foreach (var pair in launch.Environment)
            start.Environment[pair.Key] = pair.Value;

        return start;
    }

    private static async Task<int> RunProcessAsync(ProcessStartInfo start, Action<HanhuaProgressEvent> onEvent,
        Action<string> onLog, CancellationToken cancellationToken)
    {
        using var process = new Process { StartInfo = start, EnableRaisingEvents = true };
        var stdoutDone = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var stderrDone = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        process.OutputDataReceived += (_, e) =>
        {
            if (e.Data is null) { stdoutDone.TrySetResult(); return; }
            // Exceptions escaping a Process callback terminate the application.
            // Drain the pipe and report a failed consumer to the awaiting task.
            if (stdoutDone.Task.IsCompleted) return;
            try
            {
                var parsed = HanhuaProgress.ParseLine(e.Data);
                onEvent(parsed);
                if (!parsed.IsJson && !string.IsNullOrWhiteSpace(parsed.RawLine))
                    onLog(parsed.RawLine);
            }
            catch (Exception error) { stdoutDone.TrySetException(error); }
        };
        process.ErrorDataReceived += (_, e) =>
        {
            if (e.Data is null) { stderrDone.TrySetResult(); return; }
            if (stderrDone.Task.IsCompleted) return;
            try { onLog(e.Data); }
            catch (Exception error) { stderrDone.TrySetException(error); }
        };

        if (!process.Start())
            throw new InvalidOperationException("无法启动汉化进程。");
        process.BeginOutputReadLine();
        process.BeginErrorReadLine();

        try
        {
            await using var cancelReg = cancellationToken.Register(() =>
            {
                try { if (!process.HasExited) process.Kill(entireProcessTree: true); }
                catch { /* already gone */ }
            });
            await process.WaitForExitAsync(cancellationToken).ConfigureAwait(false);
            await Task.WhenAll(stdoutDone.Task, stderrDone.Task).ConfigureAwait(false);
            return process.ExitCode;
        }
        catch (OperationCanceledException)
        {
            try { if (!process.HasExited) process.Kill(entireProcessTree: true); }
            catch { }
            try { await process.WaitForExitAsync(CancellationToken.None).ConfigureAwait(false); }
            catch { }
            return -1;
        }
    }
}
