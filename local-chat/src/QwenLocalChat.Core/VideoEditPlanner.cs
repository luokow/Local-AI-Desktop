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
    private static readonly Regex Quoted = Pattern(@"“[^”]*”|‘[^’]*’|「[^」]*」|『[^』]*』|""[^""]*""|(?<![a-z])'(?:[^']|'(?=[a-z]))*'(?![a-z])");
    // Preserve UTF-16 offsets. Recognizers see only instructions outside quotes,
    // and every direction passed back to the editor comes from the authored text.
    private const char Hidden = '\uFFFC';
    private static string MaskQuotes(string text) => Quoted.Replace(text, static m => new string(Hidden, m.Length));
    private static readonly Regex Prefix = Pattern(@"^(?:请|麻烦|请帮我|帮我|我想|把|给|就是|就|这(?:一)?(?:版|条|段)(?:视频|片子)?|当前(?:成片|视频|这版)|刚才(?:那版|的片子)|这个(?:视频|片子)|please\b|this (?:clip|take|video)\b|[ ，,])+");
    private static readonly Regex Creation = Pattern(@"^(?:新建|制作|做个|拍个|生成|拍一|新视频|新镜头|create\b|generate\b|film\b)");
    private static readonly Regex Silence = Pattern(@"^(?:全片|整段|全部|完全|直接|改成|设为|变成|只要)?(?:静音|无声|别出声|不要(?:任何)?声音|去掉(?:全部|所有)?(?:声音|原声|音轨)|消音|mute(?: (?:it|this|the clip|this clip|the video))?|silent|remove (?:all )?audio)(?:一下|版|处理|另存|吧|就好|即可)?$");
    private static readonly Regex Music = Pattern(@"^(?:(?:去掉|关掉|不要|删除|移除|去除|关闭|换个?|换一首|更换|remove |without |replace )(?:一下|这段|the )?(?:配乐|背景音乐|音乐|BGM|music|soundtrack|background music)|(?:配乐|背景音乐|音乐|BGM|music|soundtrack)(?:去掉|不要|删除|关掉|移除|换掉))");
    private static readonly Regex Continue = Pattern(@"(?:从(?:(?:这里|那里|当前(?:帧|画面)?|此处|这帧|这一帧)(?:开始|起)?|(?<ordinal>第)?\s*(?<at>[\d.一二三四五六七八九十两]+)\s*秒(?<boundary>开始|起|后)?)[，,\s]*)?(?:接着拍|继续拍|接拍|往下拍|续拍|继续生成|再接一段|continue (?:from here|here)|extend (?:from here|this clip))");
    private static readonly Regex Regen = Pattern(@"^(?:重新(?:拍|生成)|重拍|再生成|改成|换成|改为|让.{1,24}(?:改成|换成)|.{1,32}?(?:改成|换成|改为)|make it |change (?:it|the scene|the background)|regenerate|reshoot)");
    private static readonly Regex Restore = Pattern(@"^(?:回到|恢复到?|还是|切回|用回|换回|选回|返回|撤回到?)?(?:上一版|上一个版本|上个版本|前一版|之前那版)(?:更好|好|吧|就好|比较好|更好看)?$|^(?:go back to |restore |use )?(?:the )?previous (?:take|version)$");
    private static readonly Regex Stabilize = Pattern(@"^(?:(?:画面|镜头|相机|机位|视频)(?:也|能不能|有点|别再|不要再)?)?(?:别晃|不要晃|别抖|不要抖|太抖|抖得厉害|稳一点|稳住|防抖|稳定一下|做一下防抖|stabili[sz]e(?: it| the video)?|less shak(?:y|ing))(?:了|一下|处理|吧)?$");
    private static readonly Regex Faster = Pattern(@"^(?:(?:走|跑|动|漂|节奏|人物|速度|人物走|人走|镜头移动|播放|动作|船漂)(?:得|的|有点)?)?(?:快一点|快点|快些|加快|加速|太慢|faster|speed up|too slow)(?:了|吧|一点|一些)?$");
    private static readonly Regex Slower = Pattern(@"^(?:(?:走|跑|动|漂|节奏|人物|速度|人物走|人走|镜头移动|播放|动作|船漂)(?:得|的|有点)?)?(?:慢一点|慢点|慢些|放慢|慢放|太快|slower|slow down|too fast)(?:了|吧|一点|一些)?$");
    private const string TrimEnding = @"(?:\s*(?:吧|就好|即可)|\s+please\b)?";
    private const string FirstSeconds = @"(?:the\s+)?first\s*(?<seconds>\d+(?:\.\d+)?)\s*(?:seconds?|s)\b";
    private static readonly Regex KeepFirst = Pattern(
        @"(?:(?:only\s+keep|keep\s+only)\s+" + FirstSeconds + @"|keep\s+" + FirstSeconds + @"\s+only\b" +
        @"|(?:剪[到成]\s*)?(?:只|仅)?(?:保留|留下|截取|留|要|keep)\s*(?:前|(?:the\s+)?first)\s*(?<seconds>\d+(?:\.\d+)?|[一二三四五六七八九十两]+)\s*(?:秒|seconds?|s))" + TrimEnding);
    private static readonly Regex ReverseKeep = Pattern(@"^前\s*(?<seconds>\d+(?:\.\d+)?|[一二三四五六七八九十两]+)\s*秒(?:保留|不动|留下|留着|不要动)" + TrimEnding);
    private static readonly Regex ExplicitAudio = Pattern(@"^(?:(?:用(?:这段|新|所选|这份)?(?:音频|音乐|声音|录音))?(?:替换|更换|换掉|换成|替换掉)(?:全部|整个|所有|这版的|原来的)?(?:原声|音轨|声音|音频)|(?:原声|音轨|声音|音频)(?:替换成|换成)|replace (?:all |the )?(?:soundtrack|audio))");
    private static readonly Regex TrimRange = Pattern(@"(?:截取|剪辑|裁出|保留|trim|cut)\s*(?:从|from)?\s*(?<start>\d+(?:\.\d+)?)\s*(?:秒|seconds?|s)?\s*(?:到|至|to|[-~])\s*(?<end>\d+(?:\.\d+)?)\s*(?:秒|seconds?|s)" + TrimEnding);
    private const string TrackName = @"(?:配乐|背景音乐|音乐|BGM|原声|音轨|音频|录音)";
    private static readonly Regex TrackRevision = Pattern(@"^(?:" + TrackName + @"(?:改成|改为|换成)|(?:改成|改为|换成)(?:我)?(?:所|刚刚?|刚才|已)?选(?:中|好|择)?的?" + TrackName + @"$)");
    private static readonly Regex Negation = Pattern(@"^(?:不要|不用|别|不想|不需要|not |don't )(?:把)?(?:这版)?(?:静音|无声|加快|加速|快一点|慢一点|放慢|慢放|防抖|稳定|接着拍|继续拍|重新拍|重拍|重新生成)");
    private static readonly Regex Separate = Pattern(@"[，,。；;！!?？\n]+|\s+and\s+|然后|并且|并(?=静音|剪辑|截取|保留|慢放|加速|防抖)");
    private static readonly Regex SoundToKeep = Pattern(@"^(?:只)?(?:保留|留着|留下|只要|留住|keep ).*(?:声|音|sound|voice|water|audio)");
    private static readonly Regex RequestTarget = Pattern(@"^(?:请|帮我|把|给|就|麻烦|\s)*(?:这版|这段|这个视频|当前(?:视频|成片)|刚才那版|this (?:take|clip|video))");
    private static readonly Regex Feedback = Pattern(@"^(?:人物|画面|镜头|动作|效果|节奏)?(?:挺好|很好|不错|没问题)(?:的|了)?$");
    private static readonly Regex TimeFeedback = Pattern(@"^前\s*[\d.一二三四五六七八九十两]+\s*秒(?:挺好|很好|不错|很满意|没问题)(?:的|了)?$");
    private static readonly Regex Qualified = Pattern(@"^(?:(?:先|暂时)?(?:不要|不用|别|不想|不需要|能不能|能否|是否|可不可以|怎么|如何)|(?:do not|don['’]t|not|(?:can|could|should|would|may) (?:i|we|you)|how (?:do|can) i)\b)\s*");
    private const string InquiryEnding = @"(?:(?:可以|行|好|对|合适)?[吗么呢]|(?<choice>行|好|对|可以|合适)不\k<choice>|可不可以|怎么样|如何)";
    private static readonly Regex Confirmation = Pattern("^" + InquiryEnding + @"(?:$|[，,。；;！!：:\s])");
    private static readonly Regex RevisionQuestion = Pattern(InquiryEnding + "$");
    private static readonly Regex NextScene = Pattern(@"^(?:接着拍|继续拍|往下拍|续拍|下一幕|下一镜(?:头)?|再接一段|从(?:结尾|片尾|最后一帧)接(?:着)?拍|保持刚才的(?:风格|画风)|(?:the )?next (?:shot|scene)|keep the (?:same|previous) style)(?:[，,。；;、：:\s]+(?<next>.*)|$)");
    private static readonly Regex OneShot = Pattern(@"^(?:只|仅|单独|只要)?(?:(?:重拍|重新拍摄?|重新生成|重做|只改|修改?|换掉)\s*第?\s*(?<id>[\d一二三四五六七八九十两]+)\s*个?镜(?:头)?|第\s*(?<id>[\d一二三四五六七八九十两]+)\s*个?镜(?:头)?(?:重拍|改成|改为|换成)|(?:only )?(?:reshoot|redo|change) (?:shot|scene) (?<id>[0-9]+))\s*(?:[，,：:、]\s*)?(?<next>.*)$");
    private static readonly Regex ProtectedPrefix = Pattern(@"^(?:(?:保留|留下|不动|留住)\s*前\s*(?<n>[\d一二三四五六七八九十两]+)\s*秒|前\s*(?<n>[\d一二三四五六七八九十两]+)\s*秒(?:很好|不错|很满意)?[，,\s]*(?:保留不动|保留|不动|不变|别动|保持不变))[，,。；;、\s]*(?:从(?<ordinal>第)?\s*(?<at>[\d一二三四五六七八九十两]+)\s*秒(?:钟)?(?<boundary>开始|起|后)|之后|后面)[，,：:\s]*(?<next>.+)$");

    public static bool NamesExistingTake(string request)
        => RequestTarget.IsMatch(request.Trim())
            && Regex.IsMatch(request, @"这版|刚才那版|当前成片|this (?:take|clip)", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)
            || Restore.IsMatch(request.Trim().TrimEnd('。', '.', '！', '!'));

    public static VideoEditPlan Plan(string? request, VideoEditContext context)
    {
        if (string.IsNullOrWhiteSpace(request) || request.Length > 1500) return new(VideoEditIntentKind.None);
        try
        {
            // A question outside the script qualifies the edit, even if a later
            // parser treats its punctuation as a separator. Never submit it as a new shot.
            var text = request.Trim();
            var question = text.IndexOfAny(['?', '？']) >= 0 && MaskQuotes(text).IndexOfAny(['?', '？']) >= 0;
            var command = question ? text.TrimEnd('?', '？').TrimEnd() : text;
            var plan = MatchCommand(command, context);
            // A question particle by itself is not a direction for the next shot.
            // Do not reject a complete scene just because it ends with that particle.
            if (plan.Kind is VideoEditIntentKind.Continue or VideoEditIntentKind.Reshoot &&
                plan.RegenerationPrompt is { } direction && Confirmation.IsMatch(direction))
                return Block();
            if (plan.Kind != VideoEditIntentKind.None)
                return question ? Block() : plan;

            // A recognized command inside a negation or inquiry is evidence for
            // review only. Check complete commands first ("不要声音", "镜头也不要晃").
            var subject = Prefix.Replace(command, "");
            var candidate = Qualified.Replace(subject, "").TrimEnd('吗', '么', '呢');
            return candidate != subject && MatchCommand(candidate, context).Kind != VideoEditIntentKind.None
                ? Block() : plan;
        }
        catch (RegexMatchTimeoutException) { return Block(); }
    }

    private static VideoEditPlan Block(VideoEditReason why = VideoEditReason.CannotDetermine)
        => new(VideoEditIntentKind.Ambiguous, Reason: why);

    private static VideoEditPlan MatchCommand(string request, VideoEditContext context)
    {
        var body = Prefix.Replace(request.Trim(), "").Trim();
        var input = MaskQuotes(body).TrimEnd('。', '.', '！', '!').TrimEnd();
        string Direction(Match match) => match.Groups["next"] is { Length: > 0 } next ? body[next.Index..].Trim() : "";
        if (NextScene.Match(input) is { Success:true } nextScene)
        {
            if (!context.CanContinue || context.DurationSeconds<=0)
                return Block(VideoEditReason.ContinuationUnavailable);
            return new(VideoEditIntentKind.Continue,ContinuationSeconds:context.DurationSeconds,
                RegenerationPrompt:Direction(nextScene)) { FromEnd=true };
        }
        if (OneShot.Match(input) is { Success: true } shot)
        {
            var number = VideoCreationIntent.ParseNumber(shot.Groups["id"].Value);
            var next = shot.Groups["next"].Value.Trim();
            if (number is not > 0 || Regex.IsMatch(next, @"(?:第\s*)?[\d一二三四五六七八九十两]+\s*个?镜"))
                return Block(VideoEditReason.InvalidTimeline);
            return new(VideoEditIntentKind.Reshoot, RegenerationPrompt: Direction(shot)) { ShotNumber = number };
        }
        if (ProtectedPrefix.Match(input) is { Success: true } prefix)
        {
            var count = VideoCreationIntent.ParseNumber(prefix.Groups["n"].Value);
            var at = prefix.Groups["at"].Success ? VideoCreationIntent.ParseNumber(prefix.Groups["at"].Value)
                - PrefixOffset(prefix) : count;
            if (count is not > 0 || count >= context.DurationSeconds || count != at)
                return Block(VideoEditReason.InvalidKeepDuration);
            if (!context.CanContinue)
                return Block(VideoEditReason.ContinuationUnavailable);
            var next = prefix.Groups["next"].Value.Trim();
            var continuation = Continue.Match(next);
            if (!continuation.Success)
                return new(VideoEditIntentKind.Extend, ContinuationSeconds: count, PreserveBeforeSeconds: count, RegenerationPrompt: Direction(prefix));
            // The prefix already resolved the ordinal ("第4秒开始" follows
            // three kept seconds). Only a time in the remaining direction is new.
            if (continuation.Index == 0)
                return PlanContinuation(Direction(prefix), continuation, count, context);
        }
        return VideoFinishParser.Edit(request, context) ?? Parse(request, body, input, context);
    }

    private static VideoEditPlan Parse(string request, string body, string cmd, VideoEditContext context)
    {
        var target = RequestTarget.IsMatch(request);
        var ignore = new VideoEditPlan(VideoEditIntentKind.None);
        if (cmd.Length == 0 || Creation.IsMatch(cmd)) return ignore;
        if (Negation.IsMatch(cmd)) return target || !cmd.Contains('，') && !cmd.Contains(',') ? Block() : ignore;
        if (Restore.IsMatch(cmd))
            return context.HasPreviousVersion ? new(VideoEditIntentKind.RestorePrevious) : Block(VideoEditReason.NoPreviousVersion);

        var continuation = Continue.Match(cmd);
        if (!target && cmd.Contains(Hidden) && !continuation.Success && !Regen.IsMatch(cmd)) return ignore;
        var instructions = continuation.Success ? cmd[..continuation.Index] : cmd;
        var parts = Separate.Split(instructions).Select(s => Prefix.Replace(s.Trim(), "").Trim())
            .Where(s => s.Length > 0 && !Feedback.IsMatch(s)).ToList();
        if (parts.Any(s => Negation.IsMatch(s))) return target || continuation.Success ? Block() : ignore;

        // Find a possible range even inside a longer phrase, but only apply one
        // complete range. A partial match can name a sound, a negation or a question.
        double start = 0;
        double? end = null;
        foreach (var part in parts)
        {
            var range = TrimRange.Match(part);
            var span = range.Success ? range : KeepFirst.Match(part);
            if (!span.Success) span = ReverseKeep.Match(part);
            if (!span.Success)
            {
                if (continuation.Success && !TimeFeedback.IsMatch(part))
                    return target || Qualified.IsMatch(part) ? Block() : ignore;
                if (ExplicitAudio.Match(part) is { Success: true } audio && audio.Length != part.Length)
                    return Block();
                continue;
            }
            if (span.Length != part.Length)
            {
                // "Keep the first 2 seconds of rain, then show the sun" can
                // describe a new shot. On a named take it still isn't a trim.
                if (!target && !continuation.Success && span.Index == 0 &&
                    Regex.IsMatch(part[span.Length..], @"^\s*(?:的|内|里|of\b)", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant))
                    return ignore;
                return Block();
            }
            if (end.HasValue) return Block(VideoEditReason.InvalidKeepDuration);
            if (range.Success)
            {
                if (!TryRange(range, context.DurationSeconds, out start, out var until)) return Block(VideoEditReason.InvalidKeepDuration);
                end = until;
            }
            else
            {
                if (!TryParseSeconds(span.Groups["seconds"].Value, out var seconds) || seconds <= 0 || seconds >= context.DurationSeconds)
                    return Block(VideoEditReason.InvalidKeepDuration);
                end = seconds;
            }
        }
        if (continuation.Success)
        {
            // A continuation can preserve a prefix, not an arbitrary range.
            if (start != 0) return Block();
            // "后" only reconciles the end of an explicit keep with a continuation.
            if (!end.HasValue && continuation.Groups["boundary"].Value == "后") return target ? Block() : ignore;
            return PlanContinuation(body, continuation, end, context);
        }

        // Only for detecting a conflict with a visual revision, recognize a
        // sequenced action ("再静音"). It cannot make a new standalone command.
        var revision = Regen.IsMatch(cmd) && (target || parts.Count == 1);
        var actions = revision && parts.Count > 1
            ? parts.Select(s => s.StartsWith('再') ? Prefix.Replace(s[1..].TrimStart(), "").Trim() : s).ToList()
            : parts;
        var mute = actions.Any(s => Silence.IsMatch(s));
        var music = parts.Any(s => Music.IsMatch(s));
        var retain = parts.Any(s => SoundToKeep.IsMatch(s));
        var replace = actions.Any(s => ExplicitAudio.IsMatch(s));
        var speedUp = actions.Any(s => Faster.IsMatch(s));
        var slow = actions.Any(s => Slower.IsMatch(s));
        var steady = actions.Any(s => Stabilize.IsMatch(s));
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
            if (revision)
            {
                // Reusing a visual prompt cannot apply local export settings.
                if (end.HasValue || replace || mute || speedUp || slow || steady || Qualified.IsMatch(cmd) ||
                    parts.Any(s => TrackRevision.IsMatch(s) || Confirmation.IsMatch(s) ||
                        Regen.IsMatch(s) && RevisionQuestion.IsMatch(s)))
                    return Block();
                return new(VideoEditIntentKind.Regenerate, RegenerationPrompt: request);
            }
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

    private static int PrefixOffset(Match timing)
        => timing.Groups["ordinal"].Success && (timing.Groups["boundary"].Value is "开始" or "起") &&
            !timing.Groups["at"].Value.Contains('.') ? 1 : 0;

    private static VideoEditPlan PlanContinuation(string body, Match continuation, double? keepUntil, VideoEditContext context)
    {
        if (!context.CanContinue) return Block(VideoEditReason.ContinuationUnavailable);
        var at = keepUntil ?? context.PositionSeconds;
        if (continuation.Groups["at"].Success)
        {
            if (!TryParseSeconds(continuation.Groups["at"].Value, out var specified))
                return Block(VideoEditReason.InvalidKeepDuration);
            if (keepUntil.HasValue) specified -= PrefixOffset(continuation);
            if (specified < 0 || specified >= context.DurationSeconds || keepUntil.HasValue && specified != keepUntil.Value)
                return Block(VideoEditReason.InvalidKeepDuration);
            at = specified;
        }
        var next = body[(continuation.Index + continuation.Length)..].TrimStart(' ', '，', ',', '。', '.', '：', ':').Trim();
        return new(VideoEditIntentKind.Continue, ContinuationSeconds: at, RegenerationPrompt: next, PreserveBeforeSeconds: at > 0 ? at : null);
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
