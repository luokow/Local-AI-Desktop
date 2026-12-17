using System.Globalization;
using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

/// <summary>Maps a short, local editing request to an operation without inventing media or a new take.</summary>
public enum VideoEditIntentKind { None, Mute, Trim, Speed, Stabilize, ReplaceAudio, Continue, Regenerate, RestorePrevious, Ambiguous, Finish, Reshoot, Extend }
public enum VideoEditReason { None, NoRequest, NoAudio, NoPreviousVersion, MixedAudio, ReplacementAudioRequired, InvalidKeepDuration, ContinuationUnavailable, LocalStabilization, CannotDetermine, MusicRequired, InvalidTimeline, MissingScript, TooLong }

public sealed record VideoEditContext(double DurationSeconds, bool HasAudio, double PositionSeconds = 0,
    bool CanContinue = true, bool HasPreviousVersion = false, string? ReplacementAudioPath = null,
    VideoFinish? CurrentVoice = null);

public sealed record VideoEditPlan(VideoEditIntentKind Kind, VideoClipChanges? Changes = null,
    double? ContinuationSeconds = null, string? RegenerationPrompt = null, bool RequiresExplicitMedia = false,
    VideoEditReason Reason = VideoEditReason.None, double? PreserveBeforeSeconds = null)
{
    public VideoFinish? Finish { get; init; }
    public int[]? JoinVersions { get; init; }
    public int? ShotNumber { get; init; }
    public bool FromEnd { get; init; }
    public bool VoiceOnly { get; init; }
    public bool IsLocalExport => Kind is VideoEditIntentKind.Finish or VideoEditIntentKind.Mute or VideoEditIntentKind.Trim
        or VideoEditIntentKind.Speed or VideoEditIntentKind.Stabilize or VideoEditIntentKind.ReplaceAudio;
}

public static class VideoEditPlanner
{
    private static Regex Pattern(string value) => new(value, RegexOptions.IgnoreCase | RegexOptions.CultureInvariant
        | RegexOptions.Compiled, TimeSpan.FromMilliseconds(100));
    private static readonly Regex Quoted = Pattern(@"“[^”]*”|「[^」]*」|『[^』]*』|""[^""]*""");
    private static readonly Regex Prefix = Pattern(@"^(?:请|麻烦|请帮我|帮我|我想|把|给|就是|就|这(?:一)?(?:版|条|段)(?:视频|片子)?|当前(?:成片|视频|这版)|刚才(?:那版|的片子)|这个(?:视频|片子)|please\b|this (?:clip|take|video)\b|[ ，,])+");
    private static readonly Regex Creation = Pattern(@"^(?:新建|制作|做个|拍个|生成|拍一|新视频|新镜头|create\b|generate\b|film\b)");
    private static readonly Regex Silence = Pattern(@"^(?:全片|整段|全部|完全|直接|改成|设为|变成|只要)?(?:静音|无声|别出声|不要(?:任何)?声音|去掉(?:全部|所有)?(?:声音|原声|音轨)|消音|mute(?: (?:it|this|the clip|this clip|the video))?|silent|remove (?:all )?audio)(?:一下|版|处理|另存|吧|就好|即可)?$");
    private static readonly Regex Music = Pattern(@"^(?:(?:去掉|关掉|不要|删除|移除|去除|关闭|换个?|换一首|更换|remove |without |replace )(?:一下|这段|the )?(?:配乐|背景音乐|音乐|BGM|music|soundtrack|background music)|(?:配乐|背景音乐|音乐|BGM|music|soundtrack)(?:去掉|不要|删除|关掉|移除|换掉))");
    private static readonly Regex Continue = Pattern(@"(?:从(?:这里|那里|当前(?:帧|画面)?|此处|这帧|这一帧|第?\s*(?<at>[\d.一二三四五六七八九十两]+)\s*秒)(?:开始|起)?[，,\s]*)?(?:接着拍|继续拍|接拍|往下拍|续拍|继续生成|再接一段|continue (?:from here|here)|extend (?:from here|this clip))");
    private static readonly Regex Regen = Pattern(@"^(?:重新(?:拍|生成)|重拍|再生成|改成|换成|改为|让.{1,24}(?:改成|换成)|.{1,32}?(?:改成|换成|改为)|make it |change (?:it|the scene|the background)|regenerate|reshoot)");
    private static readonly Regex Restore = Pattern(@"^(?:回到|恢复到?|还是|切回|用回|换回|选回|返回|撤回到?)?(?:上一版|上一个版本|上个版本|前一版|之前那版)(?:更好|好|吧|就好|比较好|更好看)?$|^(?:go back to |restore |use )?(?:the )?previous (?:take|version)$");
    private static readonly Regex Stabilize = Pattern(@"^(?:(?:画面|镜头|相机|机位|视频)(?:也|能不能|有点|别再|不要再)?)?(?:别晃|不要晃|别抖|不要抖|太抖|抖得厉害|稳一点|稳住|防抖|稳定一下|做一下防抖|stabili[sz]e(?: it| the video)?|less shak(?:y|ing))(?:了|一下|处理|吧)?$");
    private static readonly Regex Faster = Pattern(@"^(?:(?:走|跑|动|漂|节奏|人物|速度|人物走|人走|镜头移动|播放|动作|船漂)(?:得|的|有点)?)?(?:快一点|快点|快些|加快|加速|太慢|faster|speed up|too slow)(?:了|吧|一点|一些)?$");
    private static readonly Regex Slower = Pattern(@"^(?:(?:走|跑|动|漂|节奏|人物|速度|人物走|人走|镜头移动|播放|动作|船漂)(?:得|的|有点)?)?(?:慢一点|慢点|慢些|放慢|慢放|太快|slower|slow down|too fast)(?:了|吧|一点|一些)?$");
    private static readonly Regex KeepFirst = Pattern(@"(?:只|仅)?(?:保留|留下|截取|留|要|keep)\s*(?:前|(?:the\s+)?first)\s*(?<seconds>\d+(?:\.\d+)?|[一二三四五六七八九十两]+)\s*(?:秒|seconds?|s)");
    private static readonly Regex ReverseKeep = Pattern(@"^前\s*(?<seconds>\d+(?:\.\d+)?|[一二三四五六七八九十两]+)\s*秒(?:保留|不动|留下|留着|不要动)");
    private static readonly Regex ExplicitAudio = Pattern(@"^(?:(?:用(?:这段|新|所选|这份)?(?:音频|音乐|声音|录音))?(?:替换|更换|换掉|换成|替换掉)(?:全部|整个|所有|这版的|原来的)?(?:原声|音轨|声音|音频)|(?:原声|音轨|声音|音频)(?:替换成|换成)|replace (?:all |the )?(?:soundtrack|audio))");
    private static readonly Regex TrimRange = Pattern(@"(?:截取|剪辑|裁出|保留|trim|cut)\s*(?:从|from)?\s*(?<start>\d+(?:\.\d+)?)\s*(?:秒|seconds?|s)?\s*(?:到|至|to|[-~])\s*(?<end>\d+(?:\.\d+)?)\s*(?:秒|seconds?|s)");
    private static readonly Regex Negation = Pattern(@"^(?:不要|不用|别|不想|不需要|not |don't )(?:把)?(?:这版)?(?:静音|无声|加快|加速|快一点|慢一点|放慢|慢放|防抖|稳定|接着拍|继续拍|重新拍|重拍|重新生成)");
    private static readonly Regex Separate = Pattern(@"[，,。；;！!?？\n]+|\s+and\s+|然后|并且|并(?=静音|剪辑|截取|保留|慢放|加速|防抖)");
    private static readonly Regex SoundToKeep = Pattern(@"^(?:只)?(?:保留|留着|留下|只要|留住|keep ).*(?:声|音|sound|voice|water|audio)");
    private static readonly Regex RequestTarget = Pattern(@"^(?:请|帮我|把|给|就|麻烦|\s)*(?:这版|这段|这个视频|当前(?:视频|成片)|刚才那版|this (?:take|clip|video))");
    private static readonly Regex Feedback = Pattern(@"^(?:人物|画面|镜头|动作|效果|节奏)?(?:挺好|很好|不错|没问题)(?:的|了)?$");
    private static readonly Regex NextScene = Pattern(@"^(?:接着拍|继续拍|往下拍|续拍|下一幕|下一镜(?:头)?|再接一段|从(?:结尾|片尾|最后一帧)接(?:着)?拍|保持刚才的(?:风格|画风)|(?:the )?next (?:shot|scene)|keep the (?:same|previous) style)(?:[，,。；;、：:\s]+(?<next>.*)|$)");
    private static readonly Regex OneShot = Pattern(@"^(?:只|仅|单独|只要)?(?:(?:重拍|重新拍摄?|重新生成|重做|只改|修改?|换掉)\s*第?\s*(?<id>[\d一二三四五六七八九十两]+)\s*个?镜(?:头)?|第\s*(?<id>[\d一二三四五六七八九十两]+)\s*个?镜(?:头)?(?:重拍|改成|改为|换成)|(?:only )?(?:reshoot|redo|change) (?:shot|scene) (?<id>[0-9]+))\s*(?:[，,：:、]\s*)?(?<next>.*)$");
    private static readonly Regex ProtectedPrefix = Pattern(@"^(?:(?:保留|留下|不动|留住)\s*前\s*(?<n>[\d一二三四五六七八九十两]+)\s*秒|前\s*(?<n>[\d一二三四五六七八九十两]+)\s*秒(?:很好|不错|很满意)?[，,\s]*(?:保留不动|保留|不动|不变|别动|保持不变))[，,。；;、\s]*(?:从(?<ordinal>第)?\s*(?<at>[\d一二三四五六七八九十两]+)\s*秒(?:钟)?(?:开始|起|后)|之后|后面)[，,：:\s]*(?<next>.+)$");

    public static bool NamesExistingTake(string request)
        => RequestTarget.IsMatch(request.Trim())
            && Regex.IsMatch(request, @"这版|刚才那版|当前成片|this (?:take|clip)", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)
            || Restore.IsMatch(request.Trim().TrimEnd('。', '.', '！', '!'));

    public static VideoEditPlan Plan(string? request, VideoEditContext context)
    {
        if (string.IsNullOrWhiteSpace(request) || request.Length > 1500) return new(VideoEditIntentKind.None);
        try
        {
            var input = Prefix.Replace(request.Trim(), "").TrimEnd('。', '.', '！', '!');
            if (NextScene.Match(input) is { Success:true } nextScene)
            {
                if (!context.CanContinue || context.DurationSeconds<=0)
                    return new(VideoEditIntentKind.Ambiguous, Reason: VideoEditReason.ContinuationUnavailable);
                return new(VideoEditIntentKind.Continue,ContinuationSeconds:context.DurationSeconds,
                    RegenerationPrompt:nextScene.Groups["next"].Value.Trim()) { FromEnd=true };
            }
            if (OneShot.Match(input) is { Success: true } shot)
            {
                var number = VideoCreationIntent.ParseNumber(shot.Groups["id"].Value);
                var next = shot.Groups["next"].Value.Trim();
                if (number is not > 0 || Regex.IsMatch(next, @"(?:第\s*)?[\d一二三四五六七八九十两]+\s*个?镜"))
                    return new(VideoEditIntentKind.Ambiguous, Reason: VideoEditReason.InvalidTimeline);
                return new(VideoEditIntentKind.Reshoot, RegenerationPrompt: next) { ShotNumber = number };
            }
            if (ProtectedPrefix.Match(input) is { Success: true } prefix)
            {
                var count = VideoCreationIntent.ParseNumber(prefix.Groups["n"].Value);
                var at = prefix.Groups["at"].Success ? VideoCreationIntent.ParseNumber(prefix.Groups["at"].Value)
                    - (prefix.Groups["ordinal"].Success ? 1 : 0) : count;
                if (count is not > 0 || count >= context.DurationSeconds || count != at)
                    return new(VideoEditIntentKind.Ambiguous, Reason: VideoEditReason.InvalidKeepDuration);
                if (!context.CanContinue)
                    return new(VideoEditIntentKind.Ambiguous, Reason: VideoEditReason.ContinuationUnavailable);
                var next = prefix.Groups["next"].Value.Trim();
                if (!Continue.IsMatch(next))
                    return new(VideoEditIntentKind.Extend, ContinuationSeconds: count, PreserveBeforeSeconds: count, RegenerationPrompt: next);
            }
            return VideoFinishParser.Edit(request, context) ?? Parse(request, context);
        }
        catch (RegexMatchTimeoutException) { return new(VideoEditIntentKind.Ambiguous, Reason: VideoEditReason.CannotDetermine); }
    }

    private static VideoEditPlan Parse(string request, VideoEditContext context)
    {
        var text = Quoted.Replace(request, "…").Trim().TrimEnd('。','.', '！','!','？','?');
        var target = RequestTarget.IsMatch(text);
        var cmd = Prefix.Replace(text, "").Trim();
        VideoEditPlan Block(VideoEditReason why = VideoEditReason.CannotDetermine) => new(VideoEditIntentKind.Ambiguous, Reason: why);
        var ignore = new VideoEditPlan(VideoEditIntentKind.None);
        if (cmd.Length == 0 || Creation.IsMatch(cmd) || cmd.Contains("…") && !target) return ignore;
        if (Negation.IsMatch(cmd)) return target || !cmd.Contains('，') && !cmd.Contains(',') ? Block() : ignore;
        if (Restore.IsMatch(cmd))
            return context.HasPreviousVersion ? new(VideoEditIntentKind.RestorePrevious) : Block(VideoEditReason.NoPreviousVersion);

        var range = TrimRange.Match(cmd);
        var keep = KeepFirst.Match(cmd);
        if (!keep.Success) keep = ReverseKeep.Match(cmd);
        var continuation = Continue.Match(cmd);
        // Time words can be about one feature of a new scene ("keep the first three
        // seconds of rain"), not an instruction to throw away the rest of a take.
        if (!target && !continuation.Success && keep.Success && keep.Index + keep.Length < cmd.Length
            && (cmd[keep.Index + keep.Length] is '的' or '内' or '里'
                || Regex.IsMatch(cmd[(keep.Index + keep.Length)..], @"^\s+of\b", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant))) return ignore;
        double start = 0;
        double? end = null;
        if (range.Success)
        {
            if (!TryRange(range, context.DurationSeconds, out start, out var until)) return Block(VideoEditReason.InvalidKeepDuration);
            end = until;
        }
        else if (keep.Success)
        {
            if (!TryParseSeconds(keep.Groups["seconds"].Value, out var seconds) || seconds <= 0 || seconds >= context.DurationSeconds)
                return Block(VideoEditReason.InvalidKeepDuration);
            end = seconds;
        }
        if (continuation.Success)
        {
            if (!context.CanContinue) return Block(VideoEditReason.ContinuationUnavailable);
            var at = end ?? context.PositionSeconds;
            if (continuation.Groups["at"].Success &&
                (!TryParseSeconds(continuation.Groups["at"].Value, out at) || at < 0 || at >= context.DurationSeconds))
                return Block(VideoEditReason.InvalidKeepDuration);
            var next = cmd[(continuation.Index + continuation.Length)..].Trim(' ', '，', ',', '。', '.', '：', ':');
            return new(VideoEditIntentKind.Continue, ContinuationSeconds: at, RegenerationPrompt: next, PreserveBeforeSeconds: at > 0 ? at : null);
        }

        var parts = Separate.Split(cmd).Select(s => Prefix.Replace(s.Trim(), "").Trim())
            .Where(s => s.Length > 0 && !Feedback.IsMatch(s)).Select(s => s.StartsWith("就是") ? s[2..] : s).ToList();
        if (parts.Any(s => Negation.IsMatch(s))) return target ? Block() : ignore;
        var mute = parts.Any(s => Silence.IsMatch(s));
        var music = parts.Any(s => Music.IsMatch(s));
        var retain = parts.Any(s => SoundToKeep.IsMatch(s));
        var replace = parts.Any(s => ExplicitAudio.IsMatch(s));
        var speedUp = parts.Any(s => Faster.IsMatch(s));
        var slow = parts.Any(s => Slower.IsMatch(s));
        var steady = parts.Any(s => Stabilize.IsMatch(s));
        var unknown = parts.Where(s => !(Silence.IsMatch(s) || Music.IsMatch(s) || SoundToKeep.IsMatch(s) || ExplicitAudio.IsMatch(s)
            || Faster.IsMatch(s) || Slower.IsMatch(s) || Stabilize.IsMatch(s) || KeepFirst.IsMatch(s) || ReverseKeep.IsMatch(s)
            || TrimRange.IsMatch(s))).ToList();

        if (music && (target || unknown.Count == 0 || parts.Count == 1))
            return new(VideoEditIntentKind.Ambiguous, RequiresExplicitMedia: true, Reason: VideoEditReason.MixedAudio);
        if (replace && (retain || mute)) return Block(VideoEditReason.MixedAudio);
        if (replace && string.IsNullOrWhiteSpace(context.ReplacementAudioPath))
            return new(VideoEditIntentKind.Ambiguous, RequiresExplicitMedia: true, Reason: VideoEditReason.ReplacementAudioRequired);
        if (unknown.Count != 0)
        {
            if (Regen.IsMatch(cmd) && (target || parts.Count == 1))
                return new(VideoEditIntentKind.Regenerate, RegenerationPrompt: text);
            if (target || end.HasValue || replace) return Block();
            return ignore;
        }
        if (slow && speedUp || mute && retain || replace && (slow || speedUp)) return Block();
        if (mute && !context.HasAudio) return Block(VideoEditReason.NoAudio);
        var kind = replace ? VideoEditIntentKind.ReplaceAudio : mute ? VideoEditIntentKind.Mute : end.HasValue ? VideoEditIntentKind.Trim
            : slow || speedUp ? VideoEditIntentKind.Speed : steady ? VideoEditIntentKind.Stabilize : VideoEditIntentKind.None;
        if (kind == VideoEditIntentKind.None) return target ? Block() : ignore;
        return new(kind, new(Mute: mute, StartSeconds: start, EndSeconds: end, Speed: slow ? 0.8 : speedUp ? 1.25 : 1,
            Stabilize: steady, ReplacementAudioPath: replace ? context.ReplacementAudioPath : null));
    }

    private static bool TryRange(Match range, double duration, out double start, out double end)
    {
        start = end = 0;
        return range.Success
            && double.TryParse(range.Groups["start"].Value, CultureInfo.InvariantCulture, out start)
            && double.TryParse(range.Groups["end"].Value, CultureInfo.InvariantCulture, out end)
            && start >= 0 && end > start && end <= duration + 0.001;
    }

    private static bool TryParseSeconds(string value, out double seconds)
    {
        if (double.TryParse(value, CultureInfo.InvariantCulture, out seconds)) return true;
        var units = new Dictionary<char, int> { ['一'] = 1, ['二'] = 2, ['两'] = 2, ['三'] = 3, ['四'] = 4, ['五'] = 5, ['六'] = 6, ['七'] = 7, ['八'] = 8, ['九'] = 9 };
        if (value == "十") { seconds = 10; return true; }
        if (value.Length == 2 && value[0] == '十' && units.TryGetValue(value[1], out var after)) { seconds = 10 + after; return true; }
        if (value.Length == 2 && units.TryGetValue(value[0], out var before) && value[1] == '十') { seconds = before * 10; return true; }
        if (value.Length == 3 && units.TryGetValue(value[0], out before) && value[1] == '十' && units.TryGetValue(value[2], out after)) { seconds = before * 10 + after; return true; }
        if (value.Length == 1 && units.TryGetValue(value[0], out var one)) { seconds = one; return true; }
        seconds = 0;
        return false;
    }
}
