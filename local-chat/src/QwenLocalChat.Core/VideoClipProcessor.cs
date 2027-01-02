using System.Diagnostics;
using System.Text;
using System.Text.Json;

namespace QwenLocalChat.Core;

public sealed record VideoClipInfo(int Width, int Height, double DurationSeconds, bool HasAudio,
    int FrameIndex = -1, double FrameSeconds = 0)
{
    public VideoRenderTiming? Rendered { get; init; }
}

/// <summary>Run only the embedded local processor with the configured H3 runtime, without starting a server.</summary>
public sealed class VideoClipProcessor(string comfyUiRoot)
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);

    // TimeSpan.FromSeconds truncates fractional ticks. The decoder accepts a
    // half-tick tolerance, so use the closest tick when seeking to a frame.
    public static TimeSpan FrameTime(double seconds) =>
        TimeSpan.FromTicks(checked((long)Math.Round(seconds * TimeSpan.TicksPerSecond)));

    public Task<VideoClipInfo> FrameAsync(VideoClipVersion clip, string target, TimeSpan position, CancellationToken token)
        => RunAsync(clip, target, new { positionSeconds = position.TotalSeconds }, token);

    public Task<VideoClipInfo> CutFrameAsync(VideoClipVersion clip, string target, double startSeconds,
        double endSeconds, bool last, CancellationToken token)
        => RunAsync(clip, target, new { startSeconds, endSeconds, previewEdge = last ? "last" : "first" }, token);

    public Task<VideoClipInfo> ExportAsync(VideoClipVersion clip, string target, VideoClipChanges changes, CancellationToken token)
        => RunAsync(clip, target, changes, token);

    public Task<VideoClipInfo> ExportSignAsync(VideoSignSource source, string target, VideoSignEdit sign, CancellationToken token)
    {
        if (sign.SourceVersionId != source.Picture.Id ||
            source.Soundtrack != null && source.Soundtrack.OutputSha256 is not { Length: 64 })
            throw new InvalidDataException("sign-history");
        return RunAsync(source.Picture, target, new VideoClipChanges { Sign = sign }, token, source);
    }

    private async Task<VideoClipInfo> RunAsync(VideoClipVersion clip, string target, object options, CancellationToken token,
        VideoSignSource? repaint = null)
    {
        var python = Path.Combine(comfyUiRoot, ".venv", "Scripts", "python.exe");
        if (!Path.IsPathFullyQualified(python) || !File.Exists(python))
            throw new InvalidOperationException("no-runtime");
        using var original = File.OpenRead(clip.OutputPath);
        var sign = (options as VideoClipChanges)?.Sign;
        using var logo = sign?.LogoPath is { } logoPath ? File.OpenRead(logoPath) : null;
        if (logo != null && !string.Equals(sign!.LogoSha256, await VideoVersionFiles.DigestAsync(sign.LogoPath!, token).ConfigureAwait(false), StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("source-changed");
        if (clip.OutputSha256 is { } expected && !string.Equals(expected,
                await VideoVersionFiles.DigestAsync(clip.OutputPath, token).ConfigureAwait(false), StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("source-changed");
        // The selected take supplies the soundtrack only when a mix followed the sign.
        // In both orders keep it verified and open until the export finishes.
        var selected = repaint?.Soundtrack ?? repaint?.Selected;
        using var held = selected == null || selected == clip ? null : File.OpenRead(selected.OutputPath);
        if (held != null && selected!.OutputSha256 is { } digest && !string.Equals(digest,
                await VideoVersionFiles.DigestAsync(selected.OutputPath, token).ConfigureAwait(false), StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("source-changed");
        if (repaint?.Soundtrack is { } soundtrack)
        {
            // Runtime input only. The session records version IDs, never a second absolute movie path.
            options = new { sign, signAudioPath = soundtrack.OutputPath };
        }
        if (File.Exists(target)) throw new IOException("Output already exists.");
        using var script = typeof(VideoClipProcessor).Assembly.GetManifestResourceStream("VideoClipWorker.py")
            ?? throw new InvalidOperationException("no-worker");
        var start = new ProcessStartInfo(python)
        {
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true,
            RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8,
            WorkingDirectory = comfyUiRoot,
            ArgumentList = { "-I", "-B", "-X", "utf8", "-", clip.OutputPath, target, JsonSerializer.Serialize(options, Json) },
        };
        token.ThrowIfCancellationRequested();
        using var process = Process.Start(start) ?? throw new InvalidOperationException("no-runtime");
        var output = process.StandardOutput.ReadToEndAsync();
        var error = process.StandardError.ReadToEndAsync();
        try
        {
            await script.CopyToAsync(process.StandardInput.BaseStream, token).ConfigureAwait(false);
            process.StandardInput.Close();
            await process.WaitForExitAsync(token).ConfigureAwait(false);
        }
        finally
        {
            if (!process.HasExited)
            {
                try { process.Kill(entireProcessTree: true); }
                catch (InvalidOperationException) when (process.HasExited) { }
                await process.WaitForExitAsync().ConfigureAwait(false);
            }
        }
        var stderr = (await error.ConfigureAwait(false)).Trim();
        if (process.ExitCode != 0)
            throw new InvalidDataException(stderr.Contains("ModuleNotFoundError", StringComparison.Ordinal)
                ? "no-runtime" : stderr.Split('\n').Last());
        return JsonSerializer.Deserialize<VideoClipInfo>(await output.ConfigureAwait(false), Json)
            ?? throw new InvalidDataException("invalid-video");
    }
}
