using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

/// <summary>Automatic choices live in the draft. A queued take always contains concrete values.</summary>
public static class VideoQuality
{
    public const string Auto = "auto", Draft = "draft", Detail = "detail", Manual = "manual";

    public static string Intent(string mode, string? text)
    {
        if (mode != Auto) return mode;
        if (VideoWorkflowRoute.Wants(text, @"快速试拍|快速预览|快速出片|先试拍|先看小样|\b(?:quick preview|test render)\b")) return Draft;
        if (VideoWorkflowRoute.Wants(text, @"画质优先|高画质|高清|精细渲染|\b(?:high quality|high detail)\b")) return Detail;
        return Auto;
    }

    public static VideoGenerationSettings Resolve(VideoGenerationCapabilities caps, VideoGenerationSettings basis,
        string mode, string? text, int pictureWidth = 0, int pictureHeight = 0)
    {
        var intent = Intent(mode, text);
        if (intent is not (Auto or Detail or Draft) || caps.ValidateDefinition().Count != 0) return basis;
        // A larger working canvas was more reliable than doubling the sampler cost at 256px.
        // Scale the short-clip budget down for longer runs, without shrinking an automatic
        // square draft back to 256px. Never adjust the seed, duration or style weights.
        var (side, steps) = intent switch { Draft => (384, 10), Detail => (512, 20), _ => (512, 10) };
        var ratio = pictureWidth > 0 && pictureHeight > 0
            ? (double)pictureWidth / pictureHeight : (double)basis.Width / Math.Max(1, basis.Height);
        if (pictureWidth == 0 || pictureHeight == 0)
        {
            if (VideoWorkflowRoute.Wants(text, @"竖屏|竖版|9\s*[:：]\s*16|\bportrait video\b")) ratio = 9d / 16;
            else if (VideoWorkflowRoute.Wants(text, @"横屏|横版|16\s*[:：]\s*9|\blandscape video\b")) ratio = 16d / 9;
            else if (VideoWorkflowRoute.Wants(text, @"正方形画幅|方形视频|1\s*[:：]\s*1\b|\bsquare video\b")) ratio = 1;
            else if (mode == Auto && intent == Auto && caps.Validate(basis).Count == 0)
                return basis; // No framing image or direction. Keep the configured text/reference workflow.
        }
        ratio = Math.Clamp(ratio, (double)caps.MinimumDimension / caps.MaximumDimension,
            (double)caps.MaximumDimension / caps.MinimumDimension);
        var area = Math.Max(384d * 384, (double)side * side * Math.Min(1, 5d / Math.Max(basis.DurationSeconds, 1)));
        var target = Math.Min(caps.MaximumPixels, Math.Max(area,
            (double)caps.MinimumDimension * caps.MinimumDimension * Math.Max(ratio, 1 / ratio)));
        double best = double.MaxValue;
        int width = basis.Width, height = basis.Height;
        for (var w = caps.MinimumDimension; w <= caps.MaximumDimension; w += caps.DimensionStep)
        {
            var hMax = Math.Min(caps.MaximumDimension, caps.MaximumPixels / w);
            // At fixed width the optimum height is at the aspect or area breakpoint, or a limit.
            var desiredHeight = Math.Clamp(w / ratio, caps.MinimumDimension, Math.Max(caps.MinimumDimension, hMax));
            var low = (int)(desiredHeight / caps.DimensionStep) * caps.DimensionStep;
            for (int h = low; h <= Math.Min(low + caps.DimensionStep, hMax); h += caps.DimensionStep)
            {
                if (h < caps.MinimumDimension) continue;
                var score = 4 * Math.Abs(Math.Log(w / (h * ratio))) + Math.Abs(Math.Log((double)w * h / target));
                if (score >= best) continue;
                (best, width, height) = (score, w, h);
            }
        }
        return basis with { Width = width, Height = height, Steps = Math.Clamp(steps, caps.MinimumSteps, caps.MaximumSteps) };
    }
}

public static class VideoWorkflowRoute
{
    internal static bool Wants(string? text, string phrase)
    {
        if (string.IsNullOrWhiteSpace(text)) return false;
        foreach (var clause in text.Split(['，', '。', '；', '、', ',', '.', ';', '\n', '!', '！'], StringSplitOptions.RemoveEmptyEntries))
        {
            var hit = Regex.Match(clause, phrase, RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
            if (hit.Success && !Regex.IsMatch(clause[..hit.Index], @"(?:不要|不需要|不用|别|并非|不做|不想要|\b(?:no|not|avoid|without)\b)\s*.{0,6}$",
                RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)) return true;
        }
        return false;
    }

    public static VideoConditioningMode Select(IReadOnlyList<string> files, string? request)
    {
        if (files.Count == 0) return VideoConditioningMode.Text;
        var kinds = files.Select(f => Path.GetExtension(f).ToLowerInvariant()).ToArray();
        if (kinds.Any(e => e is ".mp4" or ".mov" or ".mkv" or ".webm" or ".avi" or ".m4v")) return VideoConditioningMode.ReferenceVideo;
        if (kinds.Any(e => e is ".wav" or ".ogg" or ".mp3" or ".aac" or ".flac" or ".m4a")) return VideoConditioningMode.ReferenceAudio;
        if (files.Count > 2 || Wants(request, @"参考图|参考这些|(?:作为|仅作|用作|只作|当作).{0,6}参考|只参考|\breference (?:image|photo|only)"))
            return VideoConditioningMode.SingleReferenceImage;
        if (files.Count == 2 && !Wants(request, @"首帧|尾帧|首尾|开始画面|结束画面|\b(?:first|last|opening|end) frame\b")
            && Wants(request, @"(?:图\s*[一二12]|<Picture [12]>|另一张|第二张).{0,8}(?:背景|主体|人物|场景)|(?:用作|当作|作为|作|做)背景|(?:人物照|人像).{0,12}背景|\b(?:as the background|as a backdrop)\b"))
            return VideoConditioningMode.SingleReferenceImage;
        if (files.Count == 2) return VideoConditioningMode.FirstLastFrame;
        return Wants(request, @"尾帧|结束画面|最后一帧|\b(?:last|end|closing) frame\b")
            ? VideoConditioningMode.LastFrame : VideoConditioningMode.FirstFrame;
    }
}
