using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

public sealed record VideoInput(string Path, [property: JsonIgnore] string? Sha256, double? Seconds = null);
public sealed record VideoMetadata(int Width, int Height, double DurationSeconds, bool HasAudio, double Fps,
    int Frames = 0, int[]? Boundaries = null, string? Interpolation = null, string? Upscaler = null, string? Device = null)
{
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public int? FpsDenominator { get; init; }
}
public sealed record VideoFlag(string Code, double Seconds, double Value = 0);
public sealed record VideoFaceSample(double Seconds, string Jpeg);
public sealed record VideoReview(int Width, int Height, double DurationSeconds, bool HasAudio, double Fps, int Frames,
    double Peak, double? AudioStart, double? AudioEnd, VideoFlag[] Issues, VideoFaceSample[]? Samples = null,
    int FaceFrames = 0, int? MaximumFaces = null, double MotionAt = 0, double MotionPeak = 0,
    int SubjectChecks = 0, int SubjectVisible = 0, int SubjectPeak = 0, string? Subject = null,
    int PoseSamples = 0, int FootSamples = 0, string? PoseStatus = null, double PoseSeconds = 0,
    int RepairedFrames = 0, double RepairSeconds = 0, VideoReview? VerifiedRepair = null)
{
    [JsonIgnore] public bool AudioCheckPending { get; init; }
    public double? AudioPeakSeconds { get; init; }
}

/// <summary>Same local Python as clip editing. Arguments are fixed. User text, paths and cues are JSON data.</summary>
public sealed class VideoStudio(string root)
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web)
        { DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull };

    private static IEnumerable<string> ExtrasFolders => new[]
    {
        Environment.GetEnvironmentVariable("LOCAL_AI_VIDEO_TOOLS"),
        Path.Combine(AppContext.BaseDirectory, "video-tools"),
        Path.Combine(AppContext.BaseDirectory, "..", "video-tools"),
    }.Where(x => !string.IsNullOrWhiteSpace(x) && Path.IsPathFullyQualified(x))
        .Select(x => Path.GetFullPath(x!)).Distinct(StringComparer.OrdinalIgnoreCase);

    public string WeightsPath => ExtrasFolders.Append(Path.Combine(root,"models","upscale_models"))
        .Select(x=>Path.Combine(x,"realesr-general-x4v3.pth")).FirstOrDefault(File.Exists) ?? "";
    public string? DetectorRoot => ExtrasFolders.FirstOrDefault(x=>File.Exists(Path.Combine(x,"object_detection_nanodet_2022nov.onnx")));

    public static string? MandarinRoot => ExtrasFolders.Select(x=>Path.Combine(x,"mandarin"))
        .FirstOrDefault(p=>File.Exists(Path.Combine(p,"files.json")) && File.Exists(Path.Combine(p,"kokoro","model.int8.onnx")));

    public async Task<byte[][]> MandarinAsync(VideoCue[] cues, CancellationToken token)
    {
        var voiceRoot = MandarinRoot ?? throw new InvalidDataException("no-natural-voice");
        var result = await InvokeAsync<byte[][]>(new { operation="mandarin", engine=VideoFinish.Neural, voiceRoot, cues },[],token)
            .ConfigureAwait(false);
        if (result.Length!=cues.Length || result.Any(x=>x is not { Length:>44 }))
            throw new InvalidDataException("audio-duration");
        return result;
    }

    public Task<VideoMetadata[]> ProbeAsync(VideoInput[] sources, CancellationToken token)
        => InvokeAsync<VideoMetadata[]>(new { operation = "info", sources }, sources, token);

    internal Task<VideoMetadata[]> RenderBoardsAsync(VideoInput[] sources, string[] destinations,
        int fps, CancellationToken token, VideoInput? framing = null)
        => InvokeAsync<VideoMetadata[]>(new { operation = "boards", sources, destinations, fps, framing },
            framing is null ? sources : sources.Append(framing), token);

    public Task<VideoContinuation> ReferenceAsync(VideoInput source, string destination, VideoReviewRequest check, CancellationToken token)
        => InvokeAsync<VideoContinuation>(new { operation = "reference", source, destination,
            subject = check.Subject, expected = Math.Max(1,check.Faces), detectorRoot = DetectorRoot }, [source], token);

    public Task<VideoReview> ReviewAsync(VideoClipVersion version, VideoReviewRequest check, CancellationToken token,
        string? repairDestination = null)
        => InvokeAsync<VideoReview>(new { operation = "review", path = version.OutputPath, expectAudio = check.Audio,
            expectMotion = check.Motion, cuts = version.Edit?.Film?.Cuts, faceSamples = check.Faces > 0,
            skipMotionBreak = check.SkipMotionBreak, skipMotionShots = check.SkipMotionShots,
            skipSlide = check.SkipSlide, skipSlideShots = check.SkipSlideShots, occlusion = check.Occlusion, repairDestination,
            subject = check.Subject, expected = Math.Max(1,check.Faces), detectorRoot = DetectorRoot,
            stillCamera = check.StillCamera, direction = check.Direction }, [new(version.OutputPath, version.OutputSha256)], token);

    public Task<VideoMetadata> RenderAsync(VideoInput[] sources, VideoFilmPlan film, string destination,
        VideoCue[] subtitles, VideoCue[] voices, bool allowGpu, CancellationToken token,
        VideoInput? captionMaster = null, VideoCue[]? priorCaptions = null, VideoFilmPlan? priorMovie = null)
    {
        if (File.Exists(destination)) throw new IOException("Output already exists.");
        if (sources.Length == 0 || sources.Length != film.Scenes.Length || film.Next >= 0 ||
            sources.Where((s, i) => s.Seconds is not > 0 || s.Seconds != film.Scenes[i].Seconds
                || !string.Equals(s.Sha256, film.Scenes[i].Sha256, StringComparison.OrdinalIgnoreCase)).Any())
            throw new InvalidDataException("bad-timeline");
        var finish = film.Finish;
        // A later temporal filter sees one movie. Only use cuts actually recorded
        // for this input, never the editor's estimates for an old project.
        var clock = sources.Length == 1 && (finish.FrameRate != null || finish.Denoise)
            ? priorMovie?.ShotClock() : null;
        var sourceTiming = clock?.HasRecordedCuts(film.Duration) == true
            ? new { clock.Fps, Boundaries=clock.RecordedEnds } : null;
        var inputs = new List<VideoInput>(sources);
        if (captionMaster != null)
        {
            if (captionMaster.Sha256 is not { Length:64 } || priorCaptions == null || voices.Length != 0 ||
                (finish with { Captions=null,AutoCaptions=false }).HasEffects) throw new InvalidDataException("bad-timeline");
            inputs.Add(captionMaster);
        }
        if (finish.MusicPath is { } music) inputs.Add(new(music, finish.MusicSha256));
        VideoVoiceLine[]? takes = null;
        if (priorMovie == null && finish is { StrictSourceLevel: true, HasVoice: true, VoiceEngine: VideoFinish.RecordedH3 })
        {
            if (!film.HasRecordingFor(finish)) throw new InvalidDataException("missing-recording");
            var expected = film.Cues(finish.Narration ?? finish.Captions);
            if (!voices.Select(c => c with { Path = null }).SequenceEqual(expected))
                throw new InvalidDataException("audio-sync");
            // The UI passes private WAV copies. Bind each one to the selected recording, not its temporary name.
            takes = film.H3Recordings;
        }
        inputs.AddRange(voices.Select((c,i) => new VideoInput(c.Path ?? throw new InvalidDataException("missing-script"), takes?[i].Sha256)));
        return InvokeAsync<VideoMetadata>(new { operation = "export", destination, sources, finish, fps = film.Fps,
            subtitles, voices, allowGpu, captionMaster, priorCaptions, sourceTiming,
            weights = finish.Upscale ? WeightsPath : null }, inputs, token);
    }

    private async Task<T> InvokeAsync<T>(object request, IEnumerable<VideoInput> inputs, CancellationToken token)
    {
        var python = Path.Combine(root, ".venv", "Scripts", "python.exe");
        if (!Path.IsPathFullyQualified(python) || !File.Exists(python)) throw new InvalidOperationException("no-runtime");
        var held = new Dictionary<string, (FileStream stream, string? digest)>(StringComparer.OrdinalIgnoreCase);
        try
        {
            foreach (var input in inputs)
            {
                token.ThrowIfCancellationRequested();
                if (!Path.IsPathFullyQualified(input.Path)) throw new InvalidDataException("missing-source");
                if (!held.TryGetValue(input.Path, out var item))
                {
                    item = (File.OpenRead(input.Path), null);
                    held.Add(input.Path, item);
                }
                if (input.Sha256 is { Length: > 0 } expected)
                {
                    if (item.digest is null)
                    {
                        item.digest = await VideoVersionFiles.DigestAsync(input.Path, token).ConfigureAwait(false);
                        held[input.Path] = item;
                    }
                    if (!string.Equals(expected, item.digest, StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException("source-changed");
                }
            }
            using var script = new MemoryStream();
            // Isolate private names. Never search the media directory for Python modules.
            foreach (var name in new[] { "VideoPose", "VideoGait", "VideoLightRepair" })
            {
                using var part = typeof(VideoStudio).Assembly.GetManifestResourceStream(name + ".py")
                    ?? throw new InvalidOperationException("no-worker");
                using var reader = new StreamReader(part);
                var source = JsonSerializer.Serialize(await reader.ReadToEndAsync(token).ConfigureAwait(false));
                script.Write(Encoding.UTF8.GetBytes($"{name} = {{'__name__':'{name}'}}\nexec(compile({source}, '{name}.py', 'exec'), {name})\n"));
            }
            using var worker = typeof(VideoStudio).Assembly.GetManifestResourceStream("VideoStudioWorker.py")
                ?? throw new InvalidOperationException("no-worker");
            await worker.CopyToAsync(script,token).ConfigureAwait(false);
            script.Position = 0;
            // Consume exactly the embedded resource length before letting the worker read the JSON.
            var start = new ProcessStartInfo(python)
            {
                UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true,
                RedirectStandardOutput = true, RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8, WorkingDirectory = root,
                ArgumentList = { "-I", "-B", "-X", "utf8", "-c",
                    "import sys;exec(compile(sys.stdin.buffer.read(int(sys.argv[1])), 'VideoStudioWorker.py', 'exec'))",
                    script.Length.ToString(System.Globalization.CultureInfo.InvariantCulture) },
            };
            token.ThrowIfCancellationRequested();
            using var process = Process.Start(start) ?? throw new InvalidOperationException("no-runtime");
            var output = process.StandardOutput.ReadToEndAsync();
            var error = process.StandardError.ReadToEndAsync();
            try
            {
                var input = process.StandardInput.BaseStream;
                await script.CopyToAsync(input, token).ConfigureAwait(false);
                await JsonSerializer.SerializeAsync(input, request, Json, token).ConfigureAwait(false);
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
            var result = await output.ConfigureAwait(false);
            token.ThrowIfCancellationRequested();
            if (process.ExitCode != 0)
                throw new InvalidDataException(stderr.Contains("ModuleNotFoundError", StringComparison.Ordinal)
                    ? "no-runtime" : stderr.Split('\n').Last().Trim());
            return JsonSerializer.Deserialize<T>(result, Json) ?? throw new InvalidDataException("invalid-video");
        }
        finally
        {
            foreach (var entry in held.Values) entry.stream.Dispose();
        }
    }
}
