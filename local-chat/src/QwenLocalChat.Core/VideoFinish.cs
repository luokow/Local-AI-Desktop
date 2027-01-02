using System.Globalization;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

/// <summary>Post-production belongs to a saved timeline, never to the model's prompt.</summary>
public sealed record VideoFinish(
    string? Captions = null, string? Narration = null, bool AutoCaptions = false, bool AutoVoice = false,
    bool Upscale = false, int? FrameRate = null, bool Denoise = false, bool Silent = false,
    string? MusicPath = null, double SourceGain = 1, double MusicGain = .22, double VoiceGain = 1,
    string? MusicSha256 = null, bool KeepLevel = false,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? VoiceEngine = null)
{
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)]
    public bool StrictSourceLevel { get; init; }
    // No engine field means an older system-voice take, or a new request awaiting binding.
    public const string SystemVoice = "system";
    public const string Neural = "kokoro-zh-19";
    public const string RecordedH3 = "minimax-h3-recording";
    [JsonIgnore] public bool HasVoice => AutoVoice || !string.IsNullOrWhiteSpace(Narration);
    [JsonIgnore] public bool HasText => AutoCaptions || !string.IsNullOrWhiteSpace(Captions);
    internal bool VoiceFromCaptions => AutoVoice && HasText && string.IsNullOrWhiteSpace(Narration);
    internal bool UpdatesCaptionVoice => HasText && (!HasVoice || VoiceFromCaptions);
    [JsonIgnore] public bool HasEffects => HasText || HasVoice || Upscale || FrameRate != null || Denoise || Silent
        || MusicPath != null || SourceGain != 1 || VoiceGain != 1 || MusicGain != .22;
}

public static class VideoFinishParser
{
    private const RegexOptions Options = RegexOptions.IgnoreCase | RegexOptions.CultureInvariant;
    private static Regex Pattern(string value) => new(value, Options, TimeSpan.FromMilliseconds(100));
    private static readonly Regex Parts = Pattern(@"(?:[^，,。；;！!?\n“「『""]|“[^”]*”|「[^」]*」|『[^』]*』|""[^""]*"")+");
    private static readonly Regex Prefix = Pattern(@"^(?:(?:请帮我|帮我|请|给|把|将|为|麻烦|这(?:一)?(?:版|条|段)(?:成片|片子|视频)?|当前(?:版本|成片|视频)|please\b|this (?:clip|version)\b)\s*)+");
    private static readonly Regex Text = Pattern(@"^(?:并|再|同时|然后)?(?:自动|加上|加个|加入|添加|配上|加|带上|带|生成|烧录|add\s+|with\s+)?(?<kind>字幕|旁白|配音|解说|captions?|subtitles?|voice[ -]?over|narration)(?:内容)?(?:为|是|说)?\s*[：:]?\s*(?:[“「『""](?<text>(?s:.*))[”」』""])?$");
    private static readonly Regex Both = Pattern(@"^(?:并|再|同时)?(?:自动|加上|加|配上|添加|生成|带)?(?:配音|旁白)(?:加|和|并加|并|与|及|并配|带|、)(?:同步)?字幕\s*[：:]?\s*(?:[“「『""](?<text>(?s:.*))[”」』""])?$");
    private static readonly Regex FrameRate = Pattern(@"^(?:(?:运动|智能)?补帧|插帧|interpolate)(?:到|至|为|成|\s+to)?\s*(?<fps>\d{1,4})?\s*(?:fps|帧(?:每秒|/秒)?)?$");
    private static readonly Regex DoubleSize = Pattern(@"^(?:(?:AI|智能|视频)?\s*(?:2\s*[x倍×]\s*)?(?:超分(?:辨率)?|放大(?:到)?两倍|upscale)(?:放大|到)?\s*(?:两倍|二倍|2\s*[x倍×])?)$");
    private static readonly Regex Music = Pattern(@"^(?:(?:用|把)(?:这段|所选|选中的)?(?:音频|音乐|录音)(?:当作|作为|作|做)|加上|加入|添加|配上|加|混入|add )(?:(?:所选|这段|选中的|the selected )?)(?:背景音乐|配乐|音乐|BGM|background music)$");
    private static readonly Regex Gain = Pattern(@"^(?<track>原声|原音|配乐|背景音乐|音乐|旁白|配音)(?:音量)?(?:调低到|调到|降到|设为|改成|调为|降低到|为|降低|减弱|放低|小一点|轻一点)?\s*(?<value>\d{1,3})\s*[%％]$");
    private static readonly Regex Join = Pattern(@"^(?:(?:按顺序)?(?:拼接|拼合|合并|串联|连接|join|combine)\s*)?(?<list>(?:(?:第\s*)?[0-9一二三四五六七八九十两]+\s*版?\s*(?:和|与|、|再接|接上|接|及|\+|→|到|至|\s+and\s+)\s*)+(?:第\s*)?[0-9一二三四五六七八九十两]+\s*版)(?:依次|按顺序)?(?:拼在一起|拼起来|连起来|接起来|拼接(?:起来)?|合成(?:一条|一段|一个视频)?|合并(?:成一条)?)?$");
    private static readonly Regex Numbers = Pattern(@"[0-9一二三四五六七八九十两]+");
    private static readonly Regex EnglishJoin = Pattern(@"^(?:join|combine|merge)\s+(?:versions?|takes?)\s+(?<list>\d+(?:(?:\s+(?:and|then)\s+|\s*\+\s*)\d+)+)$");
    private static readonly Regex NewScene = Pattern(@"^(?:新建|制作|做(?:一?个)?\s*[\d一二三四五六七八九十两]|拍个|生成(?:一|新|视频)|拍一|新视频|新镜头|create\b|generate\b|film\b|make a\b)");
    private const string MechanicalVoice =
        @"(?:(?:视频|成片|片子)(?:里|中)?的?)?(?:声音|人声|配音|旁白|解说)(?:听起来|听着|听上去|还是)?(?:太|很|有点|像|过于)?(?:机械|机器音|机器人|生硬|僵硬)(?:了|感)?";
    private static readonly Regex Complaint = Pattern("^" + MechanicalVoice + @"[！!。.]?$");
    private static readonly Regex ChangeVoice = Pattern(
        "^(?:" + MechanicalVoice + @"[，,。 ]*)?(?:只)?(?:把|让)?(?:声音|人声|配音|旁白|解说)?(?:换成|换回|换个|换|改成|改用|用|再|更)?\s*(?<voice>自然|系统|(?:mini\s*max[- ]*)?h3)\s*(?:一点|一些|点|些)?的?(?:声音|人声|配音|旁白|语音)?(?:一点|一些)?[！!。.]?$");
    private static readonly Regex SetVoice = Pattern(
        @"^(?<action>自动|加上|加个|加入|添加|配上|加|带上|带|生成|用)?\s*(?<voice>自然|系统|(?:mini\s*max[- ]*)?h3)\s*(?:的)?(?=旁白|配音|解说)");
    private static string VoiceEngine(Match match) => match.Groups["voice"].Value switch
    {
        "系统" => VideoFinish.SystemVoice,
        "" or "自然" => VideoFinish.Neural,
        _ => VideoFinish.RecordedH3
    };

    private static readonly Regex AudioKept = Pattern(@"^(?:保留|留住|保持|不动|keep )(?:全部|所有|视频|原本的|the )?(?:原声|原音|环境声|现场声|声音|original audio)(?:不变)?$");

    // Join has already validated the list. Expand only adjacent numbers joined
    // by a range marker. An explicit repeat after a range is another take.
    private static int[] JoinOrder(string list)
    {
        const int maxTakes = 1000;
        var order = new List<int>();
        int previousEnd = 0;
        foreach (Match token in Numbers.Matches(list))
        {
            if (VideoCreationIntent.ParseNumber(token.Value) is not int number || number <= 0 || order.Count >= maxTakes)
                return [];
            if (order.Count > 0 && list.AsSpan(previousEnd, token.Index - previousEnd).IndexOfAny('到','至') >= 0)
            {
                var previous = order[^1];
                var count = number - previous;
                if (count <= 0 || count > maxTakes - order.Count) return [];
                order.AddRange(Enumerable.Range(previous + 1, count));
            }
            else order.Add(number);
            previousEnd = token.Index + token.Length;
        }
        return order.ToArray();
    }

    public static VideoEditPlan? Edit(string request, VideoEditContext context)
    {
        var input = Prefix.Replace(request.Trim(), "").Trim();
        if (NewScene.IsMatch(input)) return null;
        var change = ChangeVoice.Match(input);
        if (Complaint.IsMatch(input) || change.Success &&
            Regex.IsMatch(input, @"声音|人声|配音|旁白|解说|换|改成|改用", Options))
        {
            if (context.CurrentVoice is not { HasVoice:true } prior)
                return new(VideoEditIntentKind.Ambiguous, Reason:VideoEditReason.MissingScript);
            string engine = VoiceEngine(change);
            return new(VideoEditIntentKind.Finish) { Finish = prior with { VoiceEngine=engine }, VoiceOnly=true };
        }
        if (Regex.IsMatch(input, @"^(?:加|添|配|旁白|字幕|解说|add\b|caption|narrat|voice)", Options)
            && (input.Count(c => c is '「' or '“' or '『') != input.Count(c => c is '」' or '”' or '』')
                || input.Count(c => c == '"') % 2 != 0))
            return new(VideoEditIntentKind.Ambiguous, Reason: VideoEditReason.MissingScript);
        var parsed = Parse(input, context.ReplacementAudioPath, editing: true, currentVoice:context.CurrentVoice);
        if (!parsed.Recognized) return null;
        if (parsed.Error != VideoEditReason.None || parsed.Scene.Length > 0)
            return new(VideoEditIntentKind.Ambiguous, Reason: parsed.Error == VideoEditReason.None
                ? VideoEditReason.CannotDetermine : parsed.Error);
        return new(VideoEditIntentKind.Finish) { Finish = parsed.Finish, JoinVersions = parsed.Versions };
    }

    public sealed record Parsed(string Scene, VideoFinish Finish, int[]? Versions, bool Recognized, VideoEditReason Error)
    {
        public string? Instructions { get; init; }
    }

    public static Parsed Parse(string request, string? audioPath, bool editing)
        => Parse(request,audioPath,editing,null);

    private static Parsed Parse(string request, string? audioPath, bool editing, VideoFinish? currentVoice)
    {
        var result = new VideoFinish();
        var remaining = new List<string>();
        var instructions = new List<string>();
        int[]? versions = null;
        var error = VideoEditReason.None;
        bool seen = false, keep = false, mute = false, silent = false, addMusic = false;
        // An explicit default still names a track. Resolve the levels after
        // parsing all layers, since the request can name a level first.
        double? sourceLevel = null, musicLevel = null, voiceLevel = null;
        bool conflictingLevels = false;
        void SetLevel(ref double? level, double value)
        {
            if (level.HasValue && level != value) conflictingLevels = true;
            level = value;
        }
        var tokens = Parts.Matches(request).Select(m => m.Value.Trim()).Where(s => s.Length > 0).ToArray();
        foreach (var original in tokens)
        {
            var part = Regex.Replace(original, @"^(?:并且|同时|再|然后|并|and\s+)(?=加|补帧|超分|配音|旁白|降噪|字幕|添|用|保留|配上|插帧|add |upscale|interpolate)", "", Options);
            var voice = SetVoice.Match(part);
            var engine = voice.Success ? VoiceEngine(voice) : null;
            if (voice.Success) part=part[voice.Length..];
            if (editing && EnglishJoin.Match(part) is { Success: true } en)
            {
                if (versions != null) error = VideoEditReason.InvalidTimeline;
                versions = Numbers.Matches(en.Groups["list"].Value).Select(m => VideoCreationIntent.ParseNumber(m.Value) ?? 0).ToArray();
                if (versions.Any(v => v <= 0)) error = VideoEditReason.InvalidTimeline;
            }
            else if (editing && Join.Match(part) is { Success: true } join && Regex.IsMatch(part, @"拼|合并|合成|连|接|串", Options))
            {
                if (versions != null) error = VideoEditReason.InvalidTimeline;
                versions = JoinOrder(join.Groups["list"].Value);
                if (versions.Length < 2) error = VideoEditReason.InvalidTimeline;
            }
            else if (Both.Match(part) is { Success: true } both)
            {
                var script = both.Groups["text"].Value.Trim();
                if (result.HasText || result.HasVoice) error = VideoEditReason.CannotDetermine;
                result = result with { AutoCaptions = true, Narration = script.Length > 0 ? script : null, AutoVoice = script.Length == 0, VoiceEngine=engine };
            }
            else if (Text.Match(part) is { Success: true } text)
            {
                var script = text.Groups["text"].Value.Trim();
                if (text.Groups["text"].Success && script.Length == 0) error = VideoEditReason.MissingScript;
                if (Regex.IsMatch(text.Groups["kind"].Value, @"字幕|caption|subtitle", Options))
                {
                    if (result.HasText) error = VideoEditReason.CannotDetermine;
                    result = result with { AutoCaptions = script.Length == 0, Captions = script.Length == 0 ? null : script };
                }
                else
                {
                    if (result.HasVoice) error = VideoEditReason.CannotDetermine;
                    result = result with { AutoVoice = script.Length == 0, Narration = script.Length == 0 ? null : script, VoiceEngine=engine };
                }
            }
            else if (DoubleSize.IsMatch(part)) result = result with { Upscale = true };
            else if (FrameRate.Match(part) is { Success: true } frame)
            {
                int fps = frame.Groups["fps"].Success ? int.Parse(frame.Groups["fps"].Value, CultureInfo.InvariantCulture) : 0;
                if (frame.Groups["fps"].Success && fps == 0 || result.FrameRate is { } prior && prior != fps)
                    error = VideoEditReason.InvalidTimeline;
                result = result with { FrameRate = fps };
            }
            else if (Regex.IsMatch(part, @"^(?:画面|视频|轻度|轻微)?(?:降噪|去噪|denoise)$", Options))
                result = result with { Denoise = true };
            else if (Music.IsMatch(part))
            {
                addMusic = true;
                if (string.IsNullOrWhiteSpace(audioPath)) error = VideoEditReason.MusicRequired;
                result = result with { MusicPath = audioPath };
            }
            else if (Gain.Match(part) is { Success: true } gain)
            {
                var amount = int.Parse(gain.Groups["value"].Value, CultureInfo.InvariantCulture) / 100d;
                if (amount > 1) error = VideoEditReason.CannotDetermine;
                switch (gain.Groups["track"].Value)
                {
                    case "原声" or "原音": SetLevel(ref sourceLevel, amount); break;
                    case "旁白" or "配音": SetLevel(ref voiceLevel, amount); break;
                    default: SetLevel(ref musicLevel, amount); break;
                }
            }
            else if (AudioKept.IsMatch(part)) { keep = true; instructions.Add(original); continue; }
            else if (part is "全片静音" or "静音" or "全部静音" or "无声" or "mute" or "silent")
            {
                silent = true;
                if (!editing) remaining.Add(original);
                continue;
            }
            else if (part is "去掉原声" or "去除原声" or "不要原声" or "关闭原声" or "原声静音") { mute = true; instructions.Add(original); continue; }
            else { remaining.Add(original); continue; }
            instructions.Add(original);
            seen = true;
        }
        if (editing && remaining.Count > 0 && remaining[0] == tokens.FirstOrDefault() && !inputTargetsEdit(request))
            return new(request, new(), null, false, VideoEditReason.None);
        var keepLevel = sourceLevel.HasValue || (keep && result.HasVoice);
        if (keepLevel || musicLevel.HasValue || voiceLevel.HasValue)
            result = result with { SourceGain = sourceLevel ?? result.SourceGain, KeepLevel = keepLevel,
                MusicGain = musicLevel ?? result.MusicGain, VoiceGain = voiceLevel ?? result.VoiceGain };
        if (editing && (conflictingLevels || musicLevel.HasValue && !addMusic || voiceLevel.HasValue && !result.HasVoice
            || (silent || mute) && sourceLevel > 0 || keep && sourceLevel == 0))
            error = VideoEditReason.CannotDetermine;
        else if (silent && (result.HasVoice || addMusic || keep) || mute && keep || result.SourceGain == 0 && keep
            || result.MusicGain != .22 && !addMusic || result.VoiceGain != 1 && !result.HasVoice)
            error = VideoEditReason.MixedAudio;
        if (mute) result = result with { SourceGain = 0 };
        // A bare "keep" preserves the existing source level. An explicit 100%
        // must still override a quieter voice, before default levels lose that distinction.
        if (versions == null && result.UpdatesCaptionVoice && currentVoice is { VoiceFromCaptions:true })
        {
            if (keep && !sourceLevel.HasValue)
                result = result with { KeepLevel=true, SourceGain=currentVoice.SourceGain };
            if (result.AutoVoice && !voiceLevel.HasValue)
                result = result with { VoiceGain=currentVoice.VoiceGain };
        }
        return new(seen ? string.Join("，", remaining) : request, result with { Silent = silent }, versions, seen, error)
        {
            Instructions = seen && instructions.Count > 0 ? string.Join("，", instructions) : null
        };

        static bool inputTargetsEdit(string input) => Regex.IsMatch(input, @"^(?:把|给)?(?:这版|当前成片|this clip|加字幕|加旁白|补帧|超分)", Options);
    }
}
