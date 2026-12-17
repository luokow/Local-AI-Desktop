using QwenLocalChat.Core;
using Windows.Graphics.Imaging;
using Windows.Media.FaceAnalysis;
using Windows.Storage;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private string? _creationSignature;
    private CancellationTokenSource? _inspection;
    private Task<VideoMediaFact[]>? _inspecting;
    private VideoMediaFact[] _creationFacts = [];

    private void StopCreationInspection()
    {
        _inspection?.Cancel();
        _inspection?.Dispose();
        _inspection = null;
        _creationSignature = null;
        _inspecting = null;
        _creationFacts = [];
    }

    private string[] CreationPaths()
    {
        var active = ReadMediaInputs().ActiveInputs();
        return new[] { active.FirstFramePath, active.LastFramePath }.OfType<string>()
            .Concat(active.ResolvedReferenceImages()).Concat(active.ResolvedReferenceVideos())
            .Concat(active.ResolvedReferenceAudios()).Where(p => !string.IsNullOrWhiteSpace(p)).ToArray();
    }

    private string InspectionKey(string[] paths) => string.Join("\n",
        new[] { ActiveSession.Id, CurrentProfile.Id, CurrentProfile.Service.ComfyUiRoot, _conditioningMode.ToString() }
            .Concat(paths.Select(TrackStamp)));

    // Share one bounded inspection across keystrokes, preview, and the actual submit.
    private async Task<string> InspectCreationMediaAsync()
    {
        var paths = CreationPaths();
        var key = InspectionKey(paths);
        if (_creationSignature != key || _inspecting is null)
        {
            StopCreationInspection();
            _creationSignature = key;
            var token = (_inspection = new CancellationTokenSource()).Token;
            var root = CurrentProfile.Service.ComfyUiRoot;
            _inspecting = paths.Length == 0 ? Task.FromResult(Array.Empty<VideoMediaFact>())
                : Task.Run(() => ReadMediaFactsAsync(paths, root, token), token);
        }
        var reading = _inspecting;
        try
        {
            var facts = await reading;
            if (reading == _inspecting && !_detaching && _sessions.Sessions.Count > 0 && key == InspectionKey(CreationPaths()))
                _creationFacts = facts;
        }
        catch (OperationCanceledException) { }
        return key;
    }

    private static async Task<VideoMediaFact[]> ReadMediaFactsAsync(string[] paths, string root, CancellationToken token)
    {
        using var budget = CancellationTokenSource.CreateLinkedTokenSource(token);
        budget.CancelAfter(TimeSpan.FromSeconds(6));
        var facts = new List<VideoMediaFact>();
        foreach (var path in paths)
        {
            token.ThrowIfCancellationRequested();
            try
            {
                var item = await VideoMediaInspection.InspectAsync(path, root, budget.Token);
                if (Path.GetExtension(path).ToLowerInvariant() is ".png" or ".jpeg" or ".jpg" or ".bmp" or ".webp")
                    item = await InspectPictureAsync(item, budget.Token);
                facts.Add(item);
            }
            catch (Exception ex) when (ex is not OutOfMemoryException && !token.IsCancellationRequested)
            {
                // A missing codec must not prevent choosing the file or applying the normal input validation.
                facts.Add(new(path, "unknown"));
            }
        }
        return facts.ToArray();
    }

    private static async Task<VideoMediaFact> InspectPictureAsync(VideoMediaFact fact, CancellationToken token)
    {
        try
        {
            var item = await StorageFile.GetFileFromPathAsync(fact.Path).AsTask(token);
            using var stream = await item.OpenReadAsync().AsTask(token);
            var decoder = await BitmapDecoder.CreateAsync(stream).AsTask(token);
            fact = fact with { Width = (int)decoder.OrientedPixelWidth, Height = (int)decoder.OrientedPixelHeight };
            // Gray8 is accepted by the detector, but the Windows PNG decoder
            // rejects it as a transformed output. BGRA is shared by both APIs.
            if (!FaceDetector.IsSupported || !FaceDetector.IsBitmapPixelFormatSupported(BitmapPixelFormat.Bgra8)) return fact;
            var scale = Math.Min(1d, 640d / Math.Max(decoder.PixelWidth, decoder.PixelHeight));
            var transform = new BitmapTransform
            {
                ScaledWidth = Math.Max(1u, (uint)(decoder.PixelWidth * scale)),
                ScaledHeight = Math.Max(1u, (uint)(decoder.PixelHeight * scale))
            };
            using var bitmap = await decoder.GetSoftwareBitmapAsync(BitmapPixelFormat.Bgra8, BitmapAlphaMode.Ignore,
                transform, ExifOrientationMode.RespectExifOrientation, ColorManagementMode.DoNotColorManage).AsTask(token);
            var detector = await FaceDetector.CreateAsync().AsTask(token);
            var faces = await detector.DetectFacesAsync(bitmap).AsTask(token);
            return fact with { FaceCandidateCount = faces.Count };
        }
        catch (Exception e) when (e is not OutOfMemoryException) { return fact; }
    }

    private VideoCreationPlan? CreationFor(string text)
    {
        if (_sessions.Sessions.Count == 0 || !SupportsH3Lora || HasAppliedTemplate
            || !string.IsNullOrEmpty(_assembledOverride) || text.Contains("integrated_multimodal_description:", StringComparison.OrdinalIgnoreCase)
            || text.Contains("detailed_description:", StringComparison.OrdinalIgnoreCase)) return null;
        var current = ReadJobOverrides().ApplyTo(CurrentSettings);
        var auto = _qualityMode != VideoQuality.Manual;
        var basis = current with
        {
            Width = auto ? CurrentSettings.Width : current.Width, Height = auto ? CurrentSettings.Height : current.Height,
            Steps = auto ? CurrentSettings.Steps : current.Steps,
            DurationSeconds = _automaticDuration ? CurrentSettings.DurationSeconds : current.DurationSeconds
        };
        var facts = _creationFacts;
        if (facts.Length > 0 && !CreationPaths().SequenceEqual(facts.Select(i => i.Path), StringComparer.OrdinalIgnoreCase)) facts = [];
        var creation = VideoCreationPlan.Build(text, facts, basis, CurrentProfile.Capabilities, _qualityMode, !auto,
            !_automaticDuration, _conditioningMode);
        var story = StoryFor(text);
        var first = story is { Scenes.Length: > 0, Error: VideoEditReason.None } ? story.Scenes[0] : null;
        if (first != null)
            creation = creation with { SuggestedSettings = creation.SuggestedSettings with { DurationSeconds = (int)first.Seconds } };
        var mode = first != null ? SceneMode(PictureInputs(ReadMediaInputs(),story!.Finish).Mode,0,story.Scenes.Length) : _conditioningMode;
        var advice = _filmHistory?.Advise(CurrentProfile.Id, first?.Prompt ?? text,creation.SuggestedSettings,mode,
            CurrentProfile.Capabilities,VideoQuality.Intent(_qualityMode,text),story is { Scenes.Length: > 1 },WorkflowIdentity().Hash);
        if (advice != null)
            creation = creation with { SuggestedSettings = advice.Settings, WaitEstimate = advice.Wait, ReducedForMemory = advice.Backoff };
        return creation;
    }

    private string CreationWarning(VideoCreationPlan plan)
    {
        var caps = CurrentProfile.Capabilities;
        if (_automaticDuration && plan.RequestedDurationSeconds is int n &&
            (n < caps.MinimumDurationSeconds || n > caps.MaximumDurationSeconds))
            return Pick($"要求 {n} 秒，当前单镜头支持 {caps.MinimumDurationSeconds}–{caps.MaximumDurationSeconds} 秒。请调整片长。",
                $"Requested {n} s. Choose {caps.MinimumDurationSeconds}–{caps.MaximumDurationSeconds} s for one shot.");
        return "";
    }

    private string CreationDetails(string files, VideoCreationPlan plan)
    {
        var lines = new List<string>();
        if (files.Length != 0) lines.Add(files);
        if (plan.ReducedForMemory)
            lines.Add(Pick("同规格连续两次内存不足，已自动减小画幅。手动设置可保留原尺寸。",
                "Two memory failures at this size. Reduced automatically. Set a manual size to override."));
        if (plan.WaitEstimate != null)
            lines.Add(Pick("用时来自本机相同题材和参数的成功记录中位数，排队、载入模型和后期另计。",
                "Median of matching completed takes on this computer. Excludes the queue, service startup and post-production."));
        if (!_automaticDuration && plan.RequestedDurationSeconds is int n && n != plan.SuggestedSettings.DurationSeconds)
            lines.Add(Pick($"已保留手动设置的 {plan.SuggestedSettings.DurationSeconds} 秒，文字提到 {n} 秒。",
                $"Kept the manual {plan.SuggestedSettings.DurationSeconds} s duration. The text mentions {n} s."));
        foreach (var m in plan.Media)
        {
            var parts = new List<string>();
            if (m.HasPictureGeometry) parts.Add($"{m.Width}×{m.Height}");
            if (m == plan.FramingMedia && !plan.HasExplicitFraming && _qualityMode != VideoQuality.Manual
                && plan.Media.Count(item => item.HasPictureGeometry) > 1)
                parts.Add(Pick("按此画幅取景", "Framing reference"));
            if (m.DurationSeconds is > 0) parts.Add($"{m.DurationSeconds:0.##} s");
            if (m.HasAudio) parts.Add(Pick("有音轨", "Has audio"));
            if (m.AverageLuma is double luma) parts.Add(Pick($"平均亮度 {luma:0.##}", $"Mean luminance {luma:0.##}"));
            if (m.FaceCandidateCount > 0) parts.Add(Pick($"可能有 {m.FaceCandidateCount} 张脸", $"Possible faces: {m.FaceCandidateCount}"));
            if (parts.Count != 0) lines.Add(Path.GetFileName(m.Path) + " · " + string.Join(" · ", parts));
        }
        return string.Join("\n", lines);
    }
}
