using System.Buffers.Binary;
using System.Collections.Concurrent;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

/// <summary>
/// Facts that can be measured locally about an input file.  The client deliberately
/// does not infer a person's identity, clothes, mood, or the semantic subject.
/// </summary>
public sealed record VideoMediaFact(
    string Path,
    string Kind,
    int Width = 0,
    int Height = 0,
    double? DurationSeconds = null,
    bool HasAudio = false,
    double? AverageLuma = null,
    double? SubjectCoverage = null,
    double? MotionScore = null,
    int FaceCandidateCount = 0,
    int SampledFrames = 0,
    string? Evidence = null)
{
    public bool HasPictureGeometry => Width > 0 && Height > 0;
    public double? AspectRatio => HasPictureGeometry ? (double)Width / Height : null;
}

/// <summary>
/// Builds the exact H3-facing text from an authored request and a creation plan.
/// Measured file facts remain in the UI summary instead of being invented as
/// story facts in the prompt.
/// </summary>
public static class VideoCreationPrompt
{
    private static readonly Regex StructuredField = new(
        @"(?m)^(?:subject_definitions|summary|retention_analysis|detailed_description|integrated_multimodal_description|overall_soundscape|non_diegetic_music)\s*:",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Compiled);
    private static readonly Regex ExplicitSound = new(
        @"声音|音效|配乐|静音|无声|海浪|风声|\b(?:sound|audio|music|silent|mute)\b",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Compiled);
    private static readonly Regex ExplicitStyle = new(
        @"水彩|动画|卡通|插画|油画|电影感|实拍|写实|\b(?:watercolou?r|animated|cartoon|illustration|cinematic|live[- ]action)\b",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Compiled);

    public static string Enhance(
        string? authored,
        VideoCreationPlan plan,
        VideoPromptTemplatePhrases? phrases = null,
        string? template = null,
        string? assembledOverride = null)
        => EnhanceDetails(authored, plan, phrases, template, assembledOverride).Submission;

    public static VideoCreationPromptResult EnhanceDetails(
        string? authored,
        VideoCreationPlan plan,
        VideoPromptTemplatePhrases? phrases = null,
        string? template = null,
        string? assembledOverride = null)
    {
        var original = authored?.Trim() ?? "";
        var additions = template is not null || assembledOverride is not null || StructuredField.IsMatch(original)
            ? []
            : SuggestedNotes(original, plan);
        var notes = additions.Count == 0 ? original : string.Join("\n",
            // Untagged lines continue the author's last field, which may be sound or music.
            new[] { original }.Concat(additions.Select(note =>
                note.StartsWith("声音：", StringComparison.Ordinal) ? note : "画面：" + note)));
        var submission = VideoPromptComposer.Compose(notes, template, phrases, assembledOverride,
            plan.SuggestedSettings.DurationSeconds, plan.SuggestedMode);
        return new(original, notes, submission, additions);
    }

    private static List<string> SuggestedNotes(string authored, VideoCreationPlan plan)
    {
        var notes = new List<string>();
        if (authored.Length == 0) return notes;
        var english = !Regex.IsMatch(authored, @"[\u3400-\u9fff]");
        string Local(string zh, string en) => english ? en : zh;
        // A face candidate is a weak signal. Pair it with the user's own description.
        // Do not invent what the person looks like, or pin an explicitly changing detail.
        if (plan.FramingMedia is { FaceCandidateCount: > 0 }
            && VideoWorkflowRoute.Wants(authored, @"人物|人像|她|他|女孩|男孩|女士|男士|成年人|\b(?:person|woman|man|she|he|her|him)\b")
            && !Regex.IsMatch(authored, @"变身|变成|改成|换脸|换装|换衣|换一身|穿上|脱下|换人|不保留|无人物|不要人物|保持.{0,12}(?:人物|衣|外观|长相)|\b(?:change|different|transform|replace|no people|outfit|clothes)\b", RegexOptions.IgnoreCase))
        {
            notes.Add(Local("沿用照片中人物的面部特征和服装，动作中保持一致。", "Keep the person's facial features and clothing consistent with the photo throughout the movement."));
            if (!Regex.IsMatch(authored, @"镜头|机位|特写|推近|拉远|景别|构图|跟拍|摇摄|切换|运镜|\b(?:shot|camera|pan|zoom|framing|close-up)\b", RegexOptions.IgnoreCase))
                notes.Add(Local("取景平稳，人物动作保持在画面内。", "Frame the person's movement steadily and keep it in view."));
        }
        notes.AddRange(VideoMotionGuide.Describe(authored));
        if (!ExplicitSound.IsMatch(authored) && !plan.Media.Any(m => m.HasAudio || m.Kind == "audio"))
        {
            if (VideoWorkflowRoute.Wants(authored, @"海边|海滩|海岸|\b(?:beach|seaside|coast)\b"))
                notes.Add(Local("声音：轻微海浪和风声。", "声音：Gentle surf and wind."));
            else if (VideoWorkflowRoute.Wants(authored, @"雨中|下雨|雨天|\b(?:rain|rainy)\b"))
                notes.Add(Local("声音：轻微雨声。", "声音：Light rainfall."));
            else if (VideoWorkflowRoute.Wants(authored, @"森林|树林|林间|\b(?:forest|woods)\b"))
                notes.Add(Local("声音：轻微风声和远处鸟鸣。", "声音：Light wind and distant birds."));
        }
        if (!ExplicitStyle.IsMatch(authored) &&
            Regex.IsMatch(authored, @"电影|cinema|film", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant))
            notes.Add("画面保持自然的电影感光影层次。");
        return notes;
    }
}

public sealed record VideoCreationPromptResult(
    string Original,
    string AuthoredNotes,
    string Submission,
    IReadOnlyList<string> AddedNotes);

/// <summary>
/// Short, action-specific instructions shared by ordinary takes, story shots, and retakes.
/// They are deliberately additive: authored camera, style, and action remain the source of truth.
/// </summary>
internal static class VideoMotionGuide
{
    private static readonly Regex Quoted = new(
        @"「[^」]*」|『[^』]*』|“[^”]*”|""[^""]*""|'[^']*'",
        RegexOptions.Compiled | RegexOptions.CultureInvariant);
    private static readonly Regex BreakStyle = new(
        @"定格动画|逐帧(?:动画|定格)|抽帧(?:效果|风格|动画)|(?:故意|有意|夸张)[^，。,\n]{0,4}(?:抽帧|形变|变形|跳帧)|stop[ -]?motion|frame[ -]?(?:by[ -]?frame animation|skip(?:ping)? effect)|intentional(?:ly)? deform|squash and stretch",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Compiled);
    private static readonly Regex Exit = new(
        @"出门|走出(?:家门|房门|大门)|(?:走出|跨过|越过).{0,6}(?:门槛|门口)|\b(?:walks?|steps?) (?:out of|through) (?:the )?(?:door|doorway)\b",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Compiled);
    private static readonly Regex Take = new(
        @"(?:拿起|捡起|抓住|握住|抱起|递给|接住)\s*(?<object>[^，。；;\s]{1,12})|\b(?:pick(?:s)? up|grab(?:s)?|hold(?:s)?|hand(?:s)?|catch(?:es)?)\s+(?<object>[\w -]{1,30})",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Compiled);
    private static readonly Regex Put = new(
        @"放下\s*(?<object>[^，。；;\s]{0,12})|\b(?:put(?:s)? down|set(?:s)? down)\s+(?<object>[\w -]{1,30})",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Compiled);
    private static readonly Regex Door = new(
        @"(?:推开|拉开|打开|关上|合上).{0,5}(?:门|door)|\b(?:push(?:es)?|pull(?:s)?|open(?:s)?|close(?:s)?) (?:the )?door\b",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Compiled);
    private static readonly Regex Locomotion = new(
        @"(?:散步|行走|走路|跑步|快跑|慢跑|\b(?:walk(?:s|ing)?|run(?:s|ning)?|jog(?:s|ging)?)\b)|(?<!不)(?<!要)(?:走|跑)(?!出门|出去|进)",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Compiled);
    private static readonly Regex CameraMotion = new(
        @"跟拍|推进|推近|拉远|拉近|摇摄|运镜|\b(?:tracking|dolly|push(?:es)? in|pull(?:s)? back|pan(?:s|ning)?|zoom(?:s|ing)?)\b",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Compiled);
    private static readonly Regex ExistingContinuity = new(
        @"连续|连贯|自然步态|步伐|姿态平稳|脚掌接地|重心转移|突兀的姿态|smooth(?:ly)?|continuous|natural gait|sudden changes?|foot contacting the ground",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Compiled);
    private static readonly Regex Occlusion = new(
        @"遮挡|挡住|(?:树干|门框|柱子|墙|人群|前景)[^，。\n]{0,5}(?:后面|后方)|从.{0,8}(?:后面|遮挡).{0,8}(?:出现|出来)|\b(?:behind|occlud(?:e|ed|ing)|re-?appears? from behind)\b",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Compiled);
    private static readonly Regex ObjectMotion = new(
        @"(?:纸船|汽车|车辆|物体|球|\b(?:boat|car|vehicle|object|ball)\b).{0,42}(?:漂|移动|行驶|滚动|转动|move|drive|roll|turn)",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Compiled);
    private static readonly Regex BodyMotion = new(
        @"(?:她|他|人物|女性|男人|女孩|男孩|人像|猫|狗|鸟|动物|\b(?:woman|man|person|girl|boy|cat|dog|bird|animal)\b).{0,42}(?:跳|转身|转头|jump|turn)",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Compiled);

    internal static bool IntentionalBreak(string? text)
    {
        var meaningful = Quoted.Replace(text ?? "", "");
        foreach (Match match in BreakStyle.Matches(meaningful))
            if (!IsNegated(meaningful, match.Index)) return true;
        return false;
    }

    internal static IReadOnlyList<string> Describe(string? action)
    {
        var text = Quoted.Replace(action?.Trim() ?? "", "");
        if (text.Length == 0 || IntentionalBreak(text)) return [];
        var english = !Regex.IsMatch(text, @"[\u3400-\u9fff]");
        var notes = new List<string>();
        var exit = HasAffirmative(Exit, text);
        var walking = HasAffirmative(Locomotion, text);
        var continuous = ExistingContinuity.IsMatch(text);
        if (exit && !continuous)
            notes.Add(english
                ? "Show each foot crossing the threshold and landing outside. Keep the body outline continuous behind the door frame."
                : "脚步依次越过门槛，落在门外地面。门框遮挡前后，主体轮廓保持连贯。");
        var take = FirstAffirmative(Take, text);
        var put = FirstAffirmative(Put, text);
        if (take is not null && !text.Contains("手与", StringComparison.Ordinal) && !text.Contains("hand", StringComparison.OrdinalIgnoreCase))
        {
            var target = take.Groups["object"].Value.Trim();
            notes.Add(english
                ? $"Show the hand establishing and maintaining contact with {target}."
                : $"拍清手与{target}建立并保持接触的过程。");
        }
        if (put is not null && (take != null || put.Groups["object"].Length > 0)
            && !text.Contains("手与", StringComparison.Ordinal) && !text.Contains("hand", StringComparison.OrdinalIgnoreCase))
        {
            var target = put.Groups["object"].Length > 0 ? put.Groups["object"].Value.Trim() : "物品";
            notes.Add(english
                ? $"Show the hand lowering {target} onto its support and releasing it there."
                : $"拍清手将{target}放到承托面并松开的过程。");
        }
        if (HasAffirmative(Door, text) && !text.Contains("手与门", StringComparison.Ordinal) && !text.Contains("hand", StringComparison.OrdinalIgnoreCase))
            notes.Add(english ? "Show the hand in contact with the door as it moves." : "拍清手与门接触并带动门运动的过程。");
        if (walking && !continuous && !exit)
            notes.Add(english
                ? "Show each foot contacting the ground, bearing weight without sliding, then pushing off in a natural gait."
                : "脚掌接地承重时不打滑，重心前移后蹬地离开，步态连贯。");
        else if (!continuous && !exit && HasAffirmative(BodyMotion, text))
            notes.Add(english ? "Keep the movement fluid, without sudden changes of posture." : "主体动作保持连贯自然，避免突兀的姿态变化。");
        else if (!continuous && !exit && HasAffirmative(ObjectMotion, text))
            notes.Add(english ? "Keep motion continuous, without sudden jumps or pauses." : "主体运动保持连续，避免突然位移或停顿。");
        if (HasAffirmative(Occlusion, text) && !Regex.IsMatch(text, @"遮挡关系|遮挡物在前|foreground occluder", RegexOptions.IgnoreCase))
        {
            var crossing = Regex.IsMatch(text, @"经过|穿过|跑过|走过|短暂|重新出现|再次出现|\b(?:briefly|past|passes|reappears)\b", RegexOptions.IgnoreCase);
            if (crossing)
                notes.Add(english
                    ? "The foreground occluder briefly hides the crossing subject. Preserve the travel direction as it emerges on the other side."
                    : text.Contains("树干") ? "树干在前景，竖直挡住从后方经过的主体。主体从树干另一侧逐渐露出，行进方向不变。"
                    : "遮挡物在前，短暂挡住经过的主体。主体从另一侧露出，行进方向保持不变。");
            else notes.Add(english ? "Keep the visible edges consistent through the occlusion." : "遮挡处的前后层次和可见轮廓保持一致。");
        }
        if (HasAffirmative(CameraMotion, text) && (walking || take is not null || put is not null || HasAffirmative(Door, text))
            && !text.Contains("镜头运动与主体动作分别", StringComparison.Ordinal)
            && !text.Contains("camera movement and the subject action", StringComparison.OrdinalIgnoreCase))
            notes.Add(english
                ? "Keep camera movement and subject action separately continuous; camera travel does not replace the subject action."
                : "镜头运动与主体动作分别保持连续，不能用运镜替代主体动作。");
        return notes;
    }

    private static bool HasAffirmative(Regex expression, string text)
        => FirstAffirmative(expression, text) is not null;

    private static Match? FirstAffirmative(Regex expression, string text)
        => expression.Matches(text).Cast<Match>().FirstOrDefault(match => !IsNegated(text, match.Index));

    private static bool IsNegated(string text, int index)
    {
        var before = text[Math.Max(0, index - 10)..index];
        return Regex.IsMatch(before,
            @"(?:不要|没有|避免|别|不是|非|禁止)[^，。；,;\n]{0,6}$|(?:不|无)$|\b(?:no|not|without|avoid)\s*(?:a\s+)?(?:use\s+|make\s+|be\s+)?$",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    }
}

/// <summary>
/// A local, non-generative recommendation.  The UI owns whether it applies this
/// plan. A queued job still receives fully concrete settings.
/// </summary>
public sealed record VideoCreationPlan(
    VideoConditioningMode SuggestedMode,
    VideoGenerationSettings SuggestedSettings,
    IReadOnlyList<VideoMediaFact> Media,
    string SummaryZh,
    string SummaryEn,
    IReadOnlyList<string> Warnings,
    bool HasExplicitDuration,
    bool HasExplicitFraming)
{
    public int? RequestedDurationSeconds { get; init; }
    public bool DurationWasClamped { get; init; }
    public VideoMediaFact? FramingMedia { get; init; }
    public VideoWaitEstimate? WaitEstimate { get; init; }
    public bool ReducedForMemory { get; init; }

    public static VideoCreationPlan Build(
        string? request,
        IReadOnlyList<VideoMediaFact>? media,
        VideoGenerationSettings current,
        VideoGenerationCapabilities capabilities,
        string qualityMode,
        bool parametersWereSetManually,
        bool? durationManual = null,
        VideoConditioningMode? selectedMode = null)
    {
        var inputs = media ?? [];
        var names = inputs.Select(item => item.Path).ToArray();
        var mode = selectedMode ?? VideoWorkflowRoute.Select(names, request);
        var requestedDuration = VideoCreationIntent.FindRequestedDuration(request);
        int? duration = requestedDuration.HasValue
            ? Math.Clamp(requestedDuration.Value, capabilities.MinimumDurationSeconds, capabilities.MaximumDurationSeconds)
            : null;
        var lockDuration = durationManual ?? parametersWereSetManually;
        var framing = FramingSource(inputs, mode, request);
        var baseSettings = duration.HasValue && !lockDuration
            ? current with { DurationSeconds = duration.Value }
            : current;
        var explicitFrame = HasFramingRequest(request);
        var width = explicitFrame ? 0 : framing?.Width ?? 0;
        var height = explicitFrame ? 0 : framing?.Height ?? 0;
        var settings = parametersWereSetManually
            ? current with { DurationSeconds = baseSettings.DurationSeconds }
            : VideoQuality.Resolve(capabilities, baseSettings, qualityMode, request, width, height);
        var warning = new List<string>();
        if (duration.HasValue && lockDuration)
            warning.Add("已保留手动时长；文字中的时长没有覆盖参数。");
        if (requestedDuration is { } requested && requested != duration)
            warning.Add($"文字指定 {requested} 秒，当前模型仅支持 {capabilities.MinimumDurationSeconds} 到 {capabilities.MaximumDurationSeconds} 秒。");
        if (inputs.Any(item => item.Kind == "video") && inputs.Any(item => item.Kind == "audio"))
            warning.Add("参考视频原声和外加音频会分开提交，请在生成前核对声音来源。");
        if (inputs.Count > 2 && mode != VideoConditioningMode.SingleReferenceImage)
            warning.Add("多份素材按参考素材处理，未擅自指定首尾帧。");
        var zhParts = new List<string> { ModeZh(mode) };
        var enParts = new List<string> { ModeEn(mode) };
        if (framing is not null)
        {
            zhParts.Add($"画幅 {framing.Width}×{framing.Height}");
            enParts.Add($"frame {framing.Width}×{framing.Height}");
        }
        if (duration.HasValue)
        {
            zhParts.Add($"文字指定 {duration.Value} 秒");
            enParts.Add($"requested {duration.Value} s");
        }
        zhParts.Add($"本次 {settings.Width}×{settings.Height} · {settings.Steps} 步");
        enParts.Add($"this take {settings.Width}×{settings.Height} · {settings.Steps} steps");
        return new(mode, settings, inputs, string.Join(" · ", zhParts), string.Join(" · ", enParts),
            warning, duration.HasValue, explicitFrame)
        {
            RequestedDurationSeconds = requestedDuration,
            FramingMedia = framing,
            DurationWasClamped = requestedDuration.HasValue && requestedDuration != duration,
        };
    }

    private static VideoMediaFact? FramingSource(IReadOnlyList<VideoMediaFact> media, VideoConditioningMode mode, string? text)
    {
        var visuals = media.Where(m => m.HasPictureGeometry).ToArray();
        // Only opening/ending frames have intrinsic order. Reference numbers are
        // never reordered, even when another input is chosen to set the canvas.
        if (visuals.Length < 2 || mode is VideoConditioningMode.FirstLastFrame or VideoConditioningMode.FirstFrame
            or VideoConditioningMode.LastFrame) return visuals.FirstOrDefault();
        var pictures = media.Where(m => m.Kind == "image").ToArray();
        var words = text ?? "";
        for (var i = 0; i < pictures.Length; i++)
        {
            if (!pictures[i].HasPictureGeometry) continue;
            var ordinal = i switch { 0 => "[1一]", 1 => "[2二]", 2 => "[3三]", _ => (i + 1).ToString(CultureInfo.InvariantCulture) };
            var tag = $@"(?:图\s*{ordinal}|第\s*{ordinal}\s*张|<Picture {i+1}>)";
            if (VideoWorkflowRoute.Wants(words, tag + @"(?:中的|的|是|作|用作|当作|作为|为|以|\s){0,3}(?:主图|主体|主角|人物|人像|为主|基准|画幅)|(?:主图|主体|人物)(?:看|用|来自)" + tag))
                return pictures[i];
            if (pictures.Length == 2 && pictures[1-i].HasPictureGeometry
                && VideoWorkflowRoute.Wants(words, tag + @"(?:是|作|用作|当作|作为|做|\s){0,3}背景")) return pictures[1-i];
        }
        var faces = visuals.Where(m => m.FaceCandidateCount > 0).ToArray();
        if (faces.Length == 1 && VideoWorkflowRoute.Wants(words, @"她|他|人物|人像|女孩|男孩|女士|男士|成年人|\b(?:person|woman|man|she|he|her|him)\b"))
            return faces[0];
        if (visuals.Count(m => m.Kind == "video") == 1 && VideoWorkflowRoute.Wants(words, @"参考视频|沿用视频|跟着视频|视频的构图|reference video"))
            return visuals.First(m => m.Kind == "video");
        // Pick a representative existing aspect. Ties prefer the higher resolution.
        return visuals.OrderBy(m => visuals.Sum(n => Math.Abs(Math.Log(m.AspectRatio!.Value / n.AspectRatio!.Value))))
            .ThenByDescending(m => (long)m.Width * m.Height).ThenBy(m => m.Path, StringComparer.OrdinalIgnoreCase).First();
    }

    private static bool HasFramingRequest(string? text)
        => VideoWorkflowRoute.Wants(text, @"竖屏|竖版|横屏|横版|正方形画幅|方形视频|16\s*[:：]\s*9|9\s*[:：]\s*16|1\s*[:：]\s*1\b|\b(?:portrait|landscape|square) video\b");

    private static string ModeZh(VideoConditioningMode mode) => mode switch
    {
        VideoConditioningMode.FirstFrame => "首帧图生",
        VideoConditioningMode.LastFrame => "尾帧图生",
        VideoConditioningMode.FirstLastFrame => "首尾帧",
        VideoConditioningMode.ReferenceVideo => "参考视频",
        VideoConditioningMode.ReferenceAudio => "参考音频",
        VideoConditioningMode.SingleReferenceImage => "参考素材",
        _ => "文生视频",
    };

    private static string ModeEn(VideoConditioningMode mode) => mode switch
    {
        VideoConditioningMode.FirstFrame => "first-frame video",
        VideoConditioningMode.LastFrame => "last-frame video",
        VideoConditioningMode.FirstLastFrame => "first and last frames",
        VideoConditioningMode.ReferenceVideo => "reference video",
        VideoConditioningMode.ReferenceAudio => "reference audio",
        VideoConditioningMode.SingleReferenceImage => "reference media",
        _ => "text-to-video",
    };
}

/// <summary>
/// File inspection for the creation plan. It reads headers only, is cached by
/// path, size, and last-write time, and does not start a model or media player.
/// </summary>
public static class VideoMediaInspection
{
    private static readonly ConcurrentDictionary<string, Lazy<Task<VideoMediaFact>>> Cache =
        new(StringComparer.OrdinalIgnoreCase);

    public static Task<VideoMediaFact> InspectAsync(string path, CancellationToken token = default)
    {
        var full = Path.GetFullPath(path);
        var stamp = File.Exists(full) ? new FileInfo(full) : null;
        var key = stamp is null ? full + "|missing" : $"{full}|{stamp.Length}|{stamp.LastWriteTimeUtc.Ticks}";
        // A cancelled caller must not poison the reusable measurement for a later
        // draft refresh. Header reads are small and do not retain a media handle.
        if (Cache.Count >= 128) Cache.Clear();
        return Cache.GetOrAdd(key, _ => new(() => InspectCoreAsync(full, CancellationToken.None))).Value.WaitAsync(token);
    }

    /// <summary>
    /// Uses the already configured ComfyUI Python only when supplied. The worker
    /// decodes at most three small frames and falls back to header facts on any
    /// unsupported codec or missing optional dependency.
    /// </summary>
    public static async Task<VideoMediaFact> InspectAsync(string path, string? comfyRoot, CancellationToken token = default)
    {
        var header = await InspectAsync(path, token).ConfigureAwait(false);
        if (string.IsNullOrWhiteSpace(comfyRoot)) return header;
        var python = Path.Combine(comfyRoot, ".venv", "Scripts", "python.exe");
        if (!File.Exists(python)) return header;
        try { return await InspectWithWorkerAsync(header, python, token).ConfigureAwait(false); }
        catch (IOException) { return header; }
        catch (InvalidDataException) { return header; }
        catch (Win32Exception) { return header; }
    }

    public static async Task<IReadOnlyList<VideoMediaFact>> InspectAsync(IEnumerable<string> paths, CancellationToken token = default)
        => await Task.WhenAll(paths.Distinct(StringComparer.OrdinalIgnoreCase).Select(path => InspectAsync(path, token))).ConfigureAwait(false);

    private static async Task<VideoMediaFact> InspectCoreAsync(string path, CancellationToken token)
    {
        var ext = Path.GetExtension(path).ToLowerInvariant();
        var kind = ext switch
        {
            ".mp4" or ".mov" or ".mkv" or ".webm" or ".avi" or ".m4v" => "video",
            ".wav" or ".ogg" or ".mp3" or ".aac" or ".flac" or ".m4a" => "audio",
            _ => "image",
        };
        if (!File.Exists(path)) return new(path, kind);
        try
        {
            await using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read,
                bufferSize: 4096, FileOptions.Asynchronous | FileOptions.SequentialScan);
            if (kind == "image") return await ImageAsync(path, stream, token).ConfigureAwait(false);
            if (kind == "audio") return await WaveAsync(path, stream, token).ConfigureAwait(false);
            return await Mp4Async(path, stream, token).ConfigureAwait(false);
        }
        catch (IOException) { return new(path, kind); }
        catch (UnauthorizedAccessException) { return new(path, kind); }
        catch (InvalidDataException) { return new(path, kind); }
    }

    private static async Task<VideoMediaFact> ImageAsync(string path, Stream stream, CancellationToken token)
    {
        var data = new byte[64 * 1024];
        var count = await stream.ReadAsync(data, token).ConfigureAwait(false);
        if (count >= 24 && data.AsSpan(0, 8).SequenceEqual(new byte[] { 137, 80, 78, 71, 13, 10, 26, 10 }))
            return new(path, "image", (int)BinaryPrimitives.ReadUInt32BigEndian(data.AsSpan(16, 4)), (int)BinaryPrimitives.ReadUInt32BigEndian(data.AsSpan(20, 4)));
        if (count >= 10 && data[0] == (byte)'G' && data[1] == (byte)'I' && data[2] == (byte)'F')
            return new(path, "image", BinaryPrimitives.ReadUInt16LittleEndian(data.AsSpan(6, 2)), BinaryPrimitives.ReadUInt16LittleEndian(data.AsSpan(8, 2)));
        if (count >= 26 && data[0] == (byte)'B' && data[1] == (byte)'M')
            return new(path, "image", BinaryPrimitives.ReadInt32LittleEndian(data.AsSpan(18, 4)), Math.Abs(BinaryPrimitives.ReadInt32LittleEndian(data.AsSpan(22, 4))));
        if (count >= 30 && data.AsSpan(0, 4).SequenceEqual("RIFF"u8) && data.AsSpan(8, 4).SequenceEqual("WEBP"u8))
        {
            if (data.AsSpan(12, 4).SequenceEqual("VP8X"u8))
                return new(path, "image", 1 + Read24(data.AsSpan(24, 3)), 1 + Read24(data.AsSpan(27, 3)));
        }
        if (count >= 4 && data[0] == 0xff && data[1] == 0xd8)
            return ReadJpeg(path, data.AsSpan(0, count));
        return new(path, "image");
    }

    private static VideoMediaFact ReadJpeg(string path, ReadOnlySpan<byte> data)
    {
        for (var i = 2; i + 9 < data.Length;)
        {
            if (data[i] != 0xff) { i++; continue; }
            while (i < data.Length && data[i] == 0xff) i++;
            if (i >= data.Length || data[i] is 0xd8 or 0xd9) continue;
            if (i + 1 >= data.Length) break;
            var length = BinaryPrimitives.ReadUInt16BigEndian(data.Slice(i + 1, 2));
            if (length < 2 || i + length + 1 > data.Length) break;
            if (data[i] is >= 0xc0 and <= 0xc3 or >= 0xc5 and <= 0xc7 or >= 0xc9 and <= 0xcb or >= 0xcd and <= 0xcf)
                return new(path, "image", BinaryPrimitives.ReadUInt16BigEndian(data.Slice(i + 6, 2)), BinaryPrimitives.ReadUInt16BigEndian(data.Slice(i + 4, 2)));
            i += length + 1;
        }
        return new(path, "image");
    }

    private static async Task<VideoMediaFact> WaveAsync(string path, Stream stream, CancellationToken token)
    {
        var data = new byte[64];
        var count = await stream.ReadAsync(data, token).ConfigureAwait(false);
        if (count >= 44 && data.AsSpan(0, 4).SequenceEqual("RIFF"u8) && data.AsSpan(8, 4).SequenceEqual("WAVE"u8)
            && data.AsSpan(12, 4).SequenceEqual("fmt "u8) && data.AsSpan(36, 4).SequenceEqual("data"u8))
        {
            var bytesPerSecond = Math.Max(1u, BinaryPrimitives.ReadUInt32LittleEndian(data.AsSpan(28, 4)));
            var bytes = BinaryPrimitives.ReadUInt32LittleEndian(data.AsSpan(40, 4));
            return new(path, "audio", DurationSeconds: bytes / (double)bytesPerSecond, HasAudio: true);
        }
        return new(path, "audio", HasAudio: true);
    }

    private static async Task<VideoMediaFact> Mp4Async(string path, Stream stream, CancellationToken token)
    {
        var data = new byte[Math.Min(stream.Length, 1024 * 1024)];
        var count = await stream.ReadAsync(data, token).ConfigureAwait(false);
        var span = data.AsSpan(0, count);
        var hasAudio = false;
        double? duration = null;
        for (var i = 4; i + 20 < span.Length; i++)
        {
            if (span.Slice(i, 4).SequenceEqual("soun"u8)) hasAudio = true;
            if (!span.Slice(i, 4).SequenceEqual("mvhd"u8)) continue;
            var version = span[i + 4];
            if (version == 0 && i + 24 < span.Length)
            {
                var scale = BinaryPrimitives.ReadUInt32BigEndian(span.Slice(i + 16, 4));
                var ticks = BinaryPrimitives.ReadUInt32BigEndian(span.Slice(i + 20, 4));
                duration = scale == 0 ? null : ticks / (double)scale;
            }
        }
        return new(path, "video", DurationSeconds: duration, HasAudio: hasAudio);
    }

    private static int Read24(ReadOnlySpan<byte> data) => data[0] | data[1] << 8 | data[2] << 16;

    private static async Task<VideoMediaFact> InspectWithWorkerAsync(VideoMediaFact header, string python, CancellationToken token)
    {
        await using var source = typeof(VideoMediaInspection).Assembly.GetManifestResourceStream("VideoCreationInspectWorker.py")
            ?? throw new InvalidDataException("no-video-inspection-worker");
        var start = new ProcessStartInfo(python)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = System.Text.Encoding.UTF8,
            StandardErrorEncoding = System.Text.Encoding.UTF8,
            ArgumentList = { "-I", "-B", "-X", "utf8", "-", header.Path },
        };
        using var process = Process.Start(start) ?? throw new InvalidDataException("no-video-inspection-process");
        var output = process.StandardOutput.ReadToEndAsync(token);
        var error = process.StandardError.ReadToEndAsync(token);
        try
        {
            await source.CopyToAsync(process.StandardInput.BaseStream, token).ConfigureAwait(false);
            process.StandardInput.Close();
            await process.WaitForExitAsync(token).ConfigureAwait(false);
        }
        finally
        {
            if (!process.HasExited)
            {
                try { process.Kill(entireProcessTree: true); } catch (InvalidOperationException) { }
                await process.WaitForExitAsync().ConfigureAwait(false);
            }
        }
        if (process.ExitCode != 0)
            throw new InvalidDataException((await error.ConfigureAwait(false)).Trim());
        var probe = JsonSerializer.Deserialize<WorkerProbe>(await output.ConfigureAwait(false),
            new JsonSerializerOptions(JsonSerializerDefaults.Web)) ?? throw new InvalidDataException("invalid-video-inspection");
        return header with
        {
            Width = probe.Width > 0 ? probe.Width : header.Width,
            Height = probe.Height > 0 ? probe.Height : header.Height,
            DurationSeconds = probe.DurationSeconds ?? header.DurationSeconds,
            HasAudio = probe.HasAudio ?? header.HasAudio,
            AverageLuma = probe.AverageLuma,
            SubjectCoverage = probe.SubjectCoverage,
            MotionScore = probe.MotionScore,
            FaceCandidateCount = probe.FaceCandidateCount,
            SampledFrames = probe.SampledFrames,
            Evidence = probe.Evidence,
        };
    }

    private sealed record WorkerProbe(
        int Width,
        int Height,
        double? DurationSeconds,
        bool? HasAudio,
        double? AverageLuma,
        double? SubjectCoverage,
        double? MotionScore,
        int FaceCandidateCount,
        int SampledFrames,
        string? Evidence);
}

public static class VideoCreationIntent
{
    private static readonly Regex Duration = new(
        @"(?:(?:总?时长|片长|做|拍|生成|制作|拍摄)(?:一?[个段条部])?\s*|^\s*(?=[\d一二两三四五六七八九十]{1,3}\s*秒的?(?:短片|片子|视频)))(?<n>\d{1,3}|[一二两三四五六七八九十]{1,3})\s*秒(?:的)?(?:短片|片子|视频)?|(?:\b(?:a|an|make|create|generate)\s+)(?<en>one|two|three|four|five|six|seven|eight|nine|ten|\d{1,3})[- ]second\s+(?:clip|video|film|short)",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Compiled);

    public static int? FindRequestedDuration(string? text)
    {
        if (string.IsNullOrWhiteSpace(text)) return null;
        var found = Duration.Match(text);
        if (!found.Success) return null;
        return ParseNumber(found.Groups["n"].Success ? found.Groups["n"].Value : found.Groups["en"].Value);
    }

    internal static int? ParseNumber(string value)
    {
        if (int.TryParse(value, CultureInfo.InvariantCulture, out var number)) return number;
        var words = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase)
        {
            ["one"] = 1, ["two"] = 2, ["three"] = 3, ["four"] = 4, ["five"] = 5,
            ["six"] = 6, ["seven"] = 7, ["eight"] = 8, ["nine"] = 9, ["ten"] = 10,
        };
        if (words.TryGetValue(value, out number)) return number;
        var digits = new Dictionary<char, int> { ['一'] = 1, ['二'] = 2, ['两'] = 2, ['三'] = 3, ['四'] = 4, ['五'] = 5, ['六'] = 6, ['七'] = 7, ['八'] = 8, ['九'] = 9 };
        if (value == "十") return 10;
        if (value.Length == 1 && digits.TryGetValue(value[0], out number)) return number;
        var ten = value.IndexOf('十');
        if (ten < 0 || value.Length > 3 || value.Length == 3 && ten != 1 || value.LastIndexOf('十') != ten) return null;
        var tens = ten == 0 ? 1 : digits.GetValueOrDefault(value[0]);
        var ones = ten == value.Length - 1 ? 0 : digits.GetValueOrDefault(value[^1]);
        return tens == 0 ? null : tens * 10 + ones;
    }
}
