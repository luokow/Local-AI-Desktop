using System.Diagnostics;

namespace QwenLocalChat.Core;

/// <summary>Use the same local PyAV installation and stream order as ComfyUI's VideoFromFile.</summary>
public static class VideoSoundtrackProbe
{
    private const string Probe = """
        import sys, av
        with open(sys.argv[1], "rb") as f, av.open(f, options={"protocol_whitelist": "file"}) as container:
            stream = next((s for s in reversed(container.streams.audio) if s.codec_context is not None), None)
            print(int(stream is not None and next(container.decode(stream), None) is not None))
        """;

    /// <returns>Null when the decoder or the source cannot be verified. This is distinct from a silent file.</returns>
    public static async Task<bool?> InspectAsync(string? comfyRoot, string path, CancellationToken token)
    {
        var value = await RunPyAvAsync(comfyRoot, path, Probe, token).ConfigureAwait(false);
        return value switch { "1" => true, "0" => false, _ => null };
    }

    internal static async Task<string?> RunPyAvAsync(string? comfyRoot, string path, string script, CancellationToken token)
    {
        if (string.IsNullOrWhiteSpace(comfyRoot) || !Path.IsPathFullyQualified(comfyRoot)) return null;
        var python = Path.Combine(comfyRoot, ".venv", "Scripts", "python.exe");
        if (!File.Exists(python) || !File.Exists(path)) return null;
        using var process = new Process
        {
            StartInfo = new ProcessStartInfo(python)
            {
                UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardOutput = true, RedirectStandardError = true,
                StandardOutputEncoding = System.Text.Encoding.UTF8,
                ArgumentList = { "-I", "-B", "-X", "utf8", "-c", script, path },
            }
        };
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(token);
        deadline.CancelAfter(TimeSpan.FromSeconds(12));
        try
        {
            token.ThrowIfCancellationRequested();
            if (!process.Start()) return null;
            var output = process.StandardOutput.ReadToEndAsync(deadline.Token);
            var errors = process.StandardError.ReadToEndAsync(deadline.Token);
            await process.WaitForExitAsync(deadline.Token).ConfigureAwait(false);
            await errors.ConfigureAwait(false);
            var value = (await output.ConfigureAwait(false)).Trim();
            return process.ExitCode == 0 ? value : null;
        }
        catch (OperationCanceledException)
        {
            try { if (!process.HasExited) process.Kill(entireProcessTree: true); }
            catch (Exception error) when (error is InvalidOperationException or System.ComponentModel.Win32Exception) { }
            return null;
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception)
        {
            return null;
        }
    }
}
