using System.Globalization;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

public sealed record VideoScene(string Action, string Prompt, double Seconds,
    string? ClipId = null, string? Sha256 = null, string? Replaces = null, string? Submitted = null,
    bool ChangePlace = false, bool SubjectReference = false, bool FreshLocation = false,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] VideoOpeningFrame? OpeningFrame = null);

public sealed record VideoFilmRecipe(VideoDraftText Editor, VideoMediaInputs Media,
    IReadOnlyDictionary<string,string> MediaHashes, string ProfileId, string? WorkflowSha256, bool AutomaticDuration);

/// <summary>One preserved, separately recorded H3 line. The recording is tied to its exact original text.</summary>
public sealed record VideoVoiceLine(string Text, string Path, string Sha256);

/// <summary>Immutable timeline. A source is always resolved by ID inside the owning session.</summary>
public sealed partial record VideoFilmPlan(string Id, string Original, VideoScene[] Scenes, VideoFinish Finish,
    int Fps, string? ParentId = null, string? ClosingFrame = null, string? ClosingHash = null,
    VideoFinish[]? Subsequent = null, VideoFilmRecipe? Recipe = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] VideoVoiceLine[]? H3Recordings = null)
{
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)] public bool BoardPreview { get; init; }
    // A separate recording can be mixed onto one already assembled movie. Keep the
    // authored shot durations for that script without adding duplicate movie inputs.
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public double[]? VoiceShotSeconds { get; init; }
    // The recording follows authored seconds, but its picture may have been
    // interpolated after the original join. Keep the actual cut frames separately.
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    [JsonConverter(typeof(TimingReader))]
    public VideoRenderTiming? VoiceTiming { get; init; }
    [JsonIgnore] public int Next => Array.FindIndex(Scenes, s => s.ClipId is null);
    [JsonIgnore] public double Duration => Scenes.Sum(s => s.Seconds);
    public int ShotAt(double seconds) => Cuts.Count(cut => cut <= seconds + .001) + 1;
    [JsonIgnore] public double[] Cuts => Scenes.Length < 2 ? [] : ShotClock().Seconds[1..^1];

    [JsonIgnore] public VideoFinish? LastVoice => Subsequent?.LastOrDefault(p=>p.HasVoice)
        ?? (Finish.HasVoice ? Finish : null);

    public bool HasRecordingFor(VideoFinish finish)
    {
        if (H3Recordings is not { Length:>0 } takes || !finish.HasVoice ||
            string.IsNullOrWhiteSpace(finish.Narration ?? finish.Captions) ||
            Scenes is not { Length: > 0 } || Scenes.Any(s => s == null || !(s.Seconds > 0) || !double.IsFinite(s.Seconds)))
            return false;
        if (VoiceShotSeconds is { } shots && (Scenes.Length != 1 || shots.Length < 2 ||
            shots.Any(s => !(s > 0) || !double.IsFinite(s)) || Math.Abs(shots.Sum()-Duration) > .05 ||
            shots[..^1].Sum() >= Duration))
            return false;
        var cues = Cues(finish.Narration ?? finish.Captions);
        return takes.Length == cues.Length && takes.Zip(cues).All(x => x.First is
            { Sha256.Length:64, Path.Length:>0 } && x.First.Text==x.Second.Text);
    }

    public VideoFilmPlan WithVoice(string id, string parent, string engine)
    {
        if (LastVoice is not { } prior || engine is not (VideoFinish.Neural or VideoFinish.SystemVoice or VideoFinish.RecordedH3))
            throw new InvalidDataException("missing-script");
        if (engine==VideoFinish.RecordedH3 && !HasRecordingFor(prior))
            throw new InvalidDataException("missing-recording");
        // Keep the exact position of the track relative to titles, gain changes and effects.
        var edited = this with { Id=id, ParentId=parent };
        var rest = Subsequent?.ToArray();
        var index = rest == null ? -1 : Array.FindLastIndex(rest,p=>p.HasVoice);
        if (rest != null && index>=0)
        {
            rest[index] = rest[index] with { VoiceEngine=engine };
            return edited with { Subsequent=rest };
        }
        return edited with { Finish=Finish with { VoiceEngine=engine } };
    }

    public VideoFilmPlan Complete(int index, string id, string hash)
    {
        if (index < 0 || Next != index || string.IsNullOrWhiteSpace(id) || string.IsNullOrWhiteSpace(hash))
            throw new InvalidOperationException("bad-timeline");
        var scenes = Scenes.ToArray();
        scenes[index] = scenes[index] with { ClipId = id, Sha256 = hash };
        return this with { Scenes = scenes };
    }

    /// <summary>Replace an editable track at its source. Keep unrelated passes and the old version.</summary>
    public VideoFilmPlan AddPass(string id, string parentId, VideoFinish incoming, out bool rebuild)
        => AddPass(id,parentId,incoming,out rebuild,out _);

    // The edited track can precede later effects. The last layer alone is not a preview.
    public VideoFinish PreviewPass(VideoFinish incoming, out bool rebuild)
    {
        AddPass(Id,Id,incoming,out rebuild,out var applied);
        return applied;
    }

    private VideoFilmPlan AddPass(string id, string parentId, VideoFinish incoming, out bool rebuild, out VideoFinish applied)
    {
        VideoFinish[] layers = [Finish, .. Subsequent ?? []];
        var previousText = layers.LastOrDefault(p => p.HasText);
        var previousVoice = layers.LastOrDefault(p => p.HasVoice);
        // Explicitly authoring captions again starts a new track, even when
        // the words happen to match. A voice-only change keeps the old track.
        var timing = incoming.HasText && Rendered is { } old ? old with { Captions = null } : Rendered;
        // Explicit captions and a separate spoken script are independent. Only a derived
        // track follows the source text when a later instruction changes that source.
        var updateCaptionVoice = incoming.UpdatesCaptionVoice;
        if (incoming.HasVoice && !incoming.HasText && previousText is { AutoCaptions:true, HasVoice:true }
            && string.IsNullOrWhiteSpace(previousText.Captions))
            incoming = incoming with { AutoCaptions = true };
        applied = incoming;
        var setSource = incoming.KeepLevel || incoming.SourceGain != 1;
        if (updateCaptionVoice && previousVoice is { VoiceFromCaptions:true } voice)
        {
            // Keep the mix on the same layer. Applying a second gain after the
            // original one multiplies the levels and also changes later music.
            rebuild = true;
            if (!incoming.Silent)
                applied = incoming with { AutoVoice=true, Narration=null,
                    VoiceEngine=incoming.HasVoice ? incoming.VoiceEngine : voice.VoiceEngine,
                    VoiceGain=incoming.HasVoice ? incoming.VoiceGain : voice.VoiceGain,
                    SourceGain=setSource ? incoming.SourceGain : voice.SourceGain,
                    KeepLevel=setSource ? incoming.KeepLevel : voice.KeepLevel };
            layers[Array.LastIndexOf(layers,voice)] = voice with
            {
                Captions=applied.Captions, AutoCaptions=applied.AutoCaptions, AutoVoice=applied.AutoVoice, Narration=null,
                VoiceGain=applied.VoiceGain, VoiceEngine=applied.VoiceEngine,
                SourceGain=applied.SourceGain, KeepLevel=applied.KeepLevel
            };
            var edited = this with { Id=id, ParentId=parentId, Finish=layers[0], Rendered=timing,
                Subsequent=layers.Length>1 ? layers[1..] : null };
            // Only new effects (including final silence) belong after the existing passes.
            var extra = incoming with { Captions=null, AutoCaptions=false, Narration=null, AutoVoice=false, VoiceEngine=null,
                VoiceGain=1, SourceGain=1, KeepLevel=false };
            return extra.HasEffects ? edited.AddPass(id,parentId,extra,out _) : edited;
        }
        rebuild = (incoming.HasText && previousText != null) || (incoming.HasVoice && previousVoice != null) ||
            (incoming.MusicPath != null && layers.Any(p=>p.MusicPath != null));
        if (setSource && incoming.HasText && !incoming.HasVoice && !incoming.Silent &&
            previousVoice is { } written && !string.IsNullOrWhiteSpace(written.Narration))
        {
            // A later caption pass receives the whole mix. Set the original level
            // before adding music or speech, and keep the new title independent.
            rebuild = true;
            var original = Array.FindIndex(layers,p=>p.HasVoice || p.MusicPath!=null);
            var spoken = Array.LastIndexOf(layers,written);
            layers[original] = layers[original] with { SourceGain=incoming.SourceGain, KeepLevel=incoming.KeepLevel };
            if (spoken != original)
                layers[spoken] = written with { SourceGain=1, KeepLevel=true };
            // Old exports could append just the title and its requested original
            // level after speech. Both are being replaced. Leave other passes alone.
            if (previousText is { Captions.Length:>0 } title && (title.KeepLevel || title.SourceGain==0) &&
                title==new VideoFinish(Captions:title.Captions,SourceGain:title.SourceGain,KeepLevel:title.KeepLevel))
            {
                var index = Array.LastIndexOf(layers,title);
                if (index>spoken) layers[index] = title with { SourceGain=1, KeepLevel=false };
            }
            applied = incoming with { Narration=written.Narration, VoiceEngine=written.VoiceEngine, VoiceGain=written.VoiceGain };
            incoming = incoming with { SourceGain=1, KeepLevel=false };
        }
        if (!rebuild)
            return this with { Id=id, ParentId=parentId, Subsequent=[.. Subsequent ?? [],incoming], Rendered=timing };

        VideoFinish Keep(VideoFinish prior)
        {
            var keep = prior;
            if (incoming.HasText && prior.HasText) keep = keep with { AutoCaptions=false, Captions=null };
            if (incoming.HasVoice && prior.HasVoice) keep = keep with { AutoVoice=false, Narration=null, VoiceGain=1, VoiceEngine=null };
            if (incoming.MusicPath != null && prior.MusicPath != null)
                keep = keep with { MusicPath=null, MusicSha256=null, MusicGain=.22 };
            return keep;
        }

        var remaining = layers.Select(Keep).Where(p=>p.HasEffects || p.KeepLevel).Append(incoming).ToArray();
        // Even an effect-free first join fixes the cuts at its own rate.
        // Promoting a later interpolation to that join can move a cut by a frame.
        if (Scenes.Length > 1 && Finish.FrameRate == null && remaining[0].FrameRate != null)
            remaining = [new(), .. remaining];
        return this with { Id=id, ParentId=parentId, Finish=remaining[0], Rendered=timing,
            Subsequent=remaining.Length>1 ? remaining[1..] : null };
    }

    public VideoFilmPlan Retake(int number, string? request)
    {
        if (Next != -1 || number < 1 || number > Scenes.Length) throw new InvalidOperationException("bad-timeline");
        var scenes = Scenes.ToArray();
        var shot = scenes[number-1];
        var change = request?.Trim().TrimStart('，', ',', '。', ' ') ?? "";
        var prompt = shot.Prompt;
        if (change.Length > 0)
        {
            if (number==1) prompt = VideoStory.ForDepartureRetake(prompt, Original, change);
            var label = Regex.IsMatch(change, @"[\u3400-\u9fff]") ? "本镜修改，冲突时以此为准" : "Change for this shot, takes precedence";
            prompt += "\n" + label + " — " + change;
        }
        // A frame from the former camera position conflicts with a deliberate change of angle.
        // Only release an automatic opening when the next shot already cuts to another place.
        var reframe = number==1 && Recipe?.Media.Mode==VideoConditioningMode.Text &&
            Scenes.Length>1 && Scenes[1].ChangePlace && VideoStory.ReframesOpening(change);
        scenes[number-1] = shot with { FreshLocation = shot.FreshLocation || reframe, ClipId = null, Sha256 = null, Replaces = shot.ClipId,
            Prompt = prompt, Submitted = null, Action = change.Length > 0 ? change : shot.Action };
        return this with { Id = Guid.NewGuid().ToString("N"), Scenes = scenes };
    }

    public VideoCue[] Cues(string? text)
    {
        if (!string.IsNullOrWhiteSpace(text))
        {
            // Written dialogue with one sentence per authored shot belongs on its own shot.
            // A free join has no such structure unless the writer supplies explicit lines.
            var lines = Regex.Split(text.Trim(), @"[\r\n]+").Where(s=>s.Trim().Length>0).ToArray();
            if (lines.Length == 1 && !string.IsNullOrWhiteSpace(Original)) lines = VideoCue.Sentences(text);
            var recorded = VoiceShotSeconds != null && Scenes.Length == 1 && LastVoice is { } voice &&
                text == (voice.Narration ?? voice.Captions) ? VoiceShotSeconds : null;
            if (lines.Length <= 1 || lines.Length != (recorded?.Length ?? Scenes.Length))
                return VideoCue.Arrange(text, 0, Duration);
            var sequence = new List<VideoCue>();
            double at = 0;
            for (int i = 0; i < lines.Length; i++)
            {
                var end = at + (recorded?[i] ?? Scenes[i].Seconds);
                if (recorded != null && i == lines.Length - 1) end = Math.Min(Duration, end);
                sequence.AddRange(VideoCue.Arrange(lines[i], at, end));
                at = end;
            }
            return sequence.ToArray();
        }
        var cues = new List<VideoCue>();
        double start = 0;
        foreach (var scene in Scenes)
        {
            if (string.IsNullOrWhiteSpace(scene.Action)) throw new InvalidDataException("missing-script");
            cues.AddRange(VideoCue.Arrange(scene.Action, start, start+scene.Seconds));
            start += scene.Seconds;
        }
        return cues.ToArray();
    }
}

public sealed record VideoCue(string Text, double Start, double End, string? Path = null)
{
    public VideoCue TimedToSpeech(double seconds)
    {
        if (!double.IsFinite(seconds) || seconds <= 0) throw new InvalidDataException("audio-duration");
        // Give the reader a moment after speech; never spill over a cut or the next cue.
        return this with { End=Math.Min(End,Start+Math.Max(1.6,seconds+.35)) };
    }

    public static bool IsMandarinScript(string? text) =>
        !string.IsNullOrWhiteSpace(text) && Arrange(text,0,1).All(c => Regex.IsMatch(c.Text, @"[\u3400-\u9fff]"));

    internal static string[] Sentences(string text)
        => Regex.Split(text.Trim(), @"(?<=[。？！!?])\s*|(?<=\.)\s+(?=[A-Z])|[\r\n]+")
            .Where(s => s.Trim().Length > 0).ToArray();

    public static VideoCue[] Arrange(string text, double start, double end)
    {
        if (string.IsNullOrWhiteSpace(text) || !(end > start)) throw new InvalidDataException("missing-script");
        // Preserve quoted text and grapheme clusters. Prefer sentence boundaries and balance time by length.
        var parts = new List<string>();
        foreach (var phrase in Sentences(text))
        {
            var rest = phrase.Trim();
            var chinese = Regex.IsMatch(rest, @"[\u3400-\u9fff]");
            var cap = chinese ? 24 : 50;
            while (StringInfo.ParseCombiningCharacters(rest) is { } indices && indices.Length > cap)
            {
                var cut = indices[cap];
                var i = rest.LastIndexOfAny(['，', '、', ',', '；', ';', ' '], cut-1);
                if (i >= cut/3) cut = i+1;
                parts.Add(rest[..cut].Trim());
                rest = rest[cut..].Trim();
            }
            if (rest.Length > 0) parts.Add(rest);
        }
        if (parts.Count == 0) throw new InvalidDataException("missing-script");
        var sum = parts.Sum(s => Math.Max(s.Length, 3));
        var position = 0;
        var last = start;
        return parts.Select(part =>
        {
            position += Math.Max(part.Length, 3);
            var begin = last;
            last = start + (end-start)*position/sum;
            return new VideoCue(part, begin, last);
        }).ToArray();
    }
}

/// <summary>Cheap, inspectable proposal. Only exceed one model call for a requested long or multi-shot film.</summary>
public sealed record VideoStory(string Original, VideoScene[] Scenes, VideoFinish Finish,
    VideoEditReason Error = VideoEditReason.None)
{
    // Preserve the planner's original shared and finishing directions through a card edit.
    public string? SharedDirections { get; init; }
    public string? FinishingDirections { get; init; }

    private static Regex Rule(string value) => new(value, RegexOptions.IgnoreCase | RegexOptions.CultureInvariant,
        TimeSpan.FromMilliseconds(100));
    private static readonly Regex Single = Rule(@"一镜到底|不(?:用|要|许)?(?:自动)?(?:分镜|拆分|切镜头|分段)|单镜头|只有一镜|\b(?:one continuous (?:take|shot)|single (?:take|shot)|do not split|no cuts)\b");
    // An empty label can consume the comma or newline before the next one.
    // Check that boundary without consuming it so the empty action is still rejected.
    private static readonly Regex Label = Rule(@"(?<=^|[，。,；;\s])(?:第\s*(?<id>[一二三四五六七八九十两\d]+)\s*个?(?:镜(?:头)?|幕)|镜头\s*(?<id>[\d一二三四五六七八九十两]+)|(?:shot|scene)\s*(?<id>\d+))\s*[:：、.，,]?\s*");
    private static readonly Regex Count = Rule(@"(?:分为|分成|拆成|拍|做|用|共)\s*(?<id>[一二三四五六七八九十两\d]+)\s*个?(?:镜头|幕|镜)(?![头前])");
    private static readonly Regex Header = Rule(@"^(?:(?:请帮我|请|帮我|我想|麻烦|可以|please\s+)\s*)?(?:(?:(?:做|拍摄?|制作|生成|总?时长|片长)(?:一?[个段条部])?)?\s*(?:[\d一二三四五六七八九十两]+\s*秒(?:钟)?的?)?\s*(?:短片|片子|视频|影片|电影)|(?:make|create|generate|film)\s+(?:a\s+)?(?:\w+[- ]second\s+)?(?:video|film|clip|short)(?:\s+(?:of|about))?)\s*[：:,，。]?\s*");
    private static readonly Regex Style = Rule(@"^(?:全程|整体|全片|统一|要求|用)?(?:横屏|竖屏|方形|宽屏|画幅|[0-9]+[:：][0-9]+|无配乐|只[有要].{0,15}声|不要配乐|不要字幕|无字幕|静音|无声|保持.{0,15}一致|电影感|电影实拍|水彩|动画风|写实|卡通|油画|固定机位|固定镜头|镜头固定|稳定跟拍|俯拍|仰拍|航拍|镜头(?:缓慢|慢慢|快速)?(?:拉远|推近|拉近|推进|摇摄)|不要晃|画风|风格|光线|no music|silent|fixed camera|cinematic|watercolou?r|landscape|portrait)");
    private static readonly Regex Sequence = Rule(@"^(?:先是|首先|起初|先|随后|接着|然后|最后|再|之后|接下来|最终|\b(?:first|then|next|finally|afterwards)\b)\s*");
    private static readonly Regex Actor = Rule(@"^(?<actor>.{1,35}?)(?=从|正(?:在)?|在|沿着|缓慢|慢慢|快速|轻轻|走|跑|推开|转身|开门|飞|漂|驶|穿过|\s+(?:walks?|runs?|flies|leaves?|starts?|moves?|sits?|is|goes)\b)");
    private static readonly Regex SwitchSubject = Rule(@"^(?:另一|换成|新的|一[只位名个条辆]|一个|另一位|另一个|a |another |different )");
    private static readonly Regex Route = Rule(@"^(?:快速试拍|快速预览|快速出片|先试拍|先看小样|画质优先|高画质|高清|精细渲染|quick preview|test render|high quality|high detail)$");
    private static readonly Regex Location = Rule(@"(?:换到|切到|转场到|切换至|转到|抵达|来到|到达|回到|走进|走出|跑到|进入|离开|驶入|飞到|跨入|穿过(?:街|马路|公路|斑马线|广场|隧道|大桥|人群)|过马路|到(?:了)?(?:海边|公园|湖边|山上|城里|街上))|\b(?:cut to|moves? to|arrives? (?:at|in)|(?:steps?|walks?|goes?|runs?|returns?) (?:inside|outside|to|into|home)|cross(?:es)? (?:a |the )?(?:road|street|bridge)|enters?)\b");
    private static readonly Regex NoLocationChange = Rule(@"(?:背景|地点|场景|环境).{0,5}(?:不变|固定|一致|不换)|同一(?:个)?(?:地点|场景)|连续接拍|从末帧|无转场|\b(?:same (?:location|scene|background)|continue from the last frame|continuous sequence)\b");
    private static readonly Regex CameraChosen = Rule(@"正面|侧面|机位|镜头|运镜|跟拍|特写|俯拍|仰拍|航拍|视角|摇摄|拉远|推近|逆向|倒退|\b(?:camera|static shot|close-up|overhead|aerial|pan|zoom|dolly|side view|front view)\b");
    private const string DepartureZh = "门已经敞开。开场主体在屋内，从侧后方平稳跟拍，近处中景。拍清主体跨过门槛来到室外的动作，保持身体完整入镜，门框和地面纹理稳定。";
    private const string DepartureEn = "The door is open. Start indoors, just behind and to one side. Keep a steady medium shot as the subject crosses the threshold outdoors. Keep the whole subject in view and the doorway and ground stable.";
    // Previous projects already include the old suggestion in the text. Match it as a complete line only.
    private const string LegacyDepartureZh = "门已经敞开。开场主体在屋内，背对镜头，前方是门外的小路。摄影机从室内跟在主体身后，拍它朝远处走出家门，最后停在室外的小路上。";
    private const string LegacyDepartureEn = "The door is already open. Begin inside, looking out past the subject's back. Follow the subject away from the camera through the open front door and onto the path outdoors.";
    private static readonly Regex ExplicitDeparture = Rule(@"渐行渐远|走远|跑远|远去|远处走|背对|正对|远景|全景|近景|侧拍|侧后方|走出画面|离开画面|消失|不出门|不离开|不出屋|室内全程|开门|关门|门.{0,6}(?:打开|关闭|关上|合上)|\b(?:stay indoors|walks? away|recedes?|in the distance|out of (?:the )?frame|wide shot|open(?:s|ing)? the door|door (?:opens|closes))\b");

    private static readonly Regex Reframe = Rule(@"侧面|侧后方|侧拍|正面|换机位|换个角度|俯视|俯拍|仰拍|航拍|鸟瞰|从上方|从下方|\b(?:side view|in profile|from (?:the )?(?:side|front|above|behind)|overhead|aerial|new angle)\b");
    internal static bool ReframesOpening(string change) => Reframe.IsMatch(change);

    internal static string ForDepartureRetake(string prompt,string original,string change)
    {
        if (!ReframesOpening(change) && !CameraChosen.IsMatch(change) && !ExplicitDeparture.IsMatch(change) && !VideoReviewRequest.AllowsExit(change))
            return prompt;
        var lines=prompt.Split('\n');
        if (lines.Length<2 || !Departure.IsMatch(lines[0])) return prompt;
        var hint=lines[1].TrimEnd('\r');
        if (hint is not (DepartureZh or DepartureEn or LegacyDepartureZh or LegacyDepartureEn) ||
            original.Contains(hint,StringComparison.Ordinal)) return prompt;
        return string.Join("\n",lines.Where((_,index)=>index!=1));
    }

    private static readonly Regex Departure = Rule(@"从(?:家(?:里|中)?|屋里|房间|室内)(?:出发|出门|走出)|\bleaves? (?:the house|home|the room)\b");
    private static readonly Regex Transition = Rule(@"(?:然后|接着|随后|最后|最终|下一幕|接下来|之后|\bthen\b|\bfinally\b|\bnext\b)");

    public static bool UsesFrameModel(string workflowJson)
    {
        try
        {
            using var doc = System.Text.Json.JsonDocument.Parse(workflowJson);
            var graph = doc.RootElement;
            if (graph.TryGetProperty("prompt", out var wrapped)) graph = wrapped;
            // H3 can use the same conditioning node for different diffusion weights.
            // Only act on the workflow's known loader. Keep other profiles untouched.
            if (!graph.TryGetProperty("1", out var loader) || loader.GetProperty("class_type").GetString() != "UNETLoader")
                return false;
            var name = loader.GetProperty("inputs").GetProperty("unet_name").GetString() ?? "";
            return Regex.IsMatch(Path.GetFileName(name), @"(?:^|[_\-.])fl2va(?:[_\-.]|$)",RegexOptions.IgnoreCase);
        }
        catch (Exception ex) when (ex is System.Text.Json.JsonException or InvalidOperationException or KeyNotFoundException)
        {
            return false;
        }
    }

    public VideoStory ForLocationChanges(bool frameModel, VideoConditioningMode source)
    {
        if (!frameModel || source != VideoConditioningMode.Text || !Scenes.Any(s => s.ChangePlace)) return this;
        var look = AppearanceSuggestion();
        var revised = Scenes.Select((s,i) => s with
        {
            FreshLocation = i > 0 && s.ChangePlace,
            Prompt = look == null || SwitchSubject.IsMatch(s.Action) && i > 0 ? s.Prompt : s.Prompt + "\n" + look
        }).ToArray();
        return this with { Scenes = revised };
    }

    // These defaults only apply to an otherwise undescribed animal in a text-only story.
    // Use the same description on every shot and include it in the preview. Never infer
    // attributes of a real person or choose an outfit for a user-supplied character.
    private string? AppearanceSuggestion()
    {
        var actor = Actor.Match(Scenes[0].Action).Groups["actor"].Value.Trim().ToLowerInvariant();
        if (actor.Length == 0 || Scenes.Skip(1).Any(s => SwitchSubject.IsMatch(s.Action)) ||
            Regex.IsMatch(Original, @"颜色|毛色|毛发|花纹|条纹|斑点|长毛|短毛|花猫|品种|外观|项圈|衣服|换装|变成|黑|白|灰|棕|黄|红|橘|橙|蓝|绿|紫|粉|金色|银色|[一二三两\d]只.+[一二三两\d]只|(?:black|white|gray|grey|brown|orange|fur|colour|color|wear|collar|striped|tabby|spotted|coat|change|transform)", RegexOptions.IgnoreCase))
            return null;
        return actor switch
        {
            "小猫" or "一只小猫" or "猫咪" or "一只猫" => "小猫是灰棕色短毛虎斑，尾巴有深色环纹。",
            "小狗" or "一只小狗" or "狗狗" or "一只狗" => "小狗是浅棕色短毛幼犬，垂耳，胸前一小块白毛。",
            "小鸟" or "一只小鸟" => "小鸟有浅棕色翅膀、白色腹部和短喙。",
            "a kitten" or "the kitten" or "a cat" or "the cat" => "The cat has a short brown tabby coat and a dark ringed tail.",
            "a puppy" or "the puppy" or "a dog" or "the dog" => "The puppy has a short tan coat, floppy ears and a small white patch on its chest.",
            "a bird" or "the bird" => "The bird has light brown wings, a white belly and a short beak.",
            _ => null
        };
    }

    public VideoFilmPlan Bind(int fps) => Error == VideoEditReason.None && Scenes.Length > 0
        ? new(Guid.NewGuid().ToString("N"), Original, Scenes, Finish, fps)
        : throw new InvalidOperationException("bad-timeline");

    // Carry only clearly separate style directions from this take, never its old action, dialogue or technical request.
    public static string NextDirection(string original, string next)
    {
        if (string.IsNullOrWhiteSpace(next)) return "";
        try
        {
            var baseText = VideoFinishParser.Parse(original, null, false).Scene;
            var english = !Regex.IsMatch(next,@"[\u3400-\u9fff]");
            var retained = new List<string>();
            var categories = new[]
            {
                @"水彩(?:画风|风格|画)?|电影感|电影实拍|卡通(?:风格)?|动画风(?:格)?|油画(?:风格)?|写实(?:风格)?|cinematic|live[- ]action|watercolou?r|cartoon|animated",
                @"固定机位|机位固定|固定镜头|镜头固定|稳定跟拍|fixed camera|static shot",
                @"静音|全片静音|无声|无配乐|不要配乐|no music|silent"
            };
            var overrides = new[] { @"风格|画风|换成|改成|style|switch to", @"镜头|机位|推进|跟拍|运镜|摇摄|camera|pan |zoom", @"声|音|配乐|旁白|music|voice|audio|sound" };
            var parts = Regex.Split(baseText,@"[，,。；;！!\r\n]+").Select(s=>s.Trim()).Where(s=>s.Length>0).ToArray();
            for (var i=0; i<categories.Length; i++)
            {
                if (Rule(categories[i]+"|"+overrides[i]).IsMatch(next)) continue;
                var matches = Rule("^(?:"+categories[i]+")$");
                var value = parts.FirstOrDefault(s=>matches.IsMatch(s));
                if (value != null) retained.Add(value);
            }
            return string.Join(english ? ", " : "，", new[]{next}.Concat(retained));
        }
        catch (RegexMatchTimeoutException) { return next; }
    }

    public static string Description(string text)
    {
        var body = Header.Replace(VideoFinishParser.Parse(text, null, false).Scene.Trim(), "");
        return string.Join("，", Regex.Split(body, @"[，,。；;\r\n]+")
            .Select(p => p.Trim()).Where(p => p.Length > 0 && !Style.IsMatch(p)));
    }

    public static VideoStory? Plan(string request, VideoGenerationCapabilities caps, bool durationManual = false,
        int? duration = null, string? audioPath = null)
    {
        if (string.IsNullOrWhiteSpace(request)) return null;
        try { return Parse(request.Trim(), caps, durationManual, duration, audioPath); }
        catch (RegexMatchTimeoutException) { return new(request, [], new(), VideoEditReason.CannotDetermine); }
    }

    private static VideoStory? Parse(string request, VideoGenerationCapabilities caps, bool durationManual,
        int? duration, string? audioPath)
    {
        var parsed = VideoFinishParser.Parse(request, audioPath, editing: false);
        var scene = parsed.Scene.Trim();
        var finish = parsed.Finish;
        VideoStory Reject(VideoEditReason why = VideoEditReason.InvalidTimeline) => new(request, [], finish, why);
        if (parsed.Error != VideoEditReason.None && parsed.Recognized) return Reject(parsed.Error);
        int min = caps.MinimumDurationSeconds, max = caps.MaximumDurationSeconds;
        var requested = VideoCreationIntent.FindRequestedDuration(scene);
        var labels = Label.Matches(scene);
        var count = Count.Match(scene);
        var specified = count.Success ? VideoCreationIntent.ParseNumber(count.Groups["id"].Value) : null;
        if (labels.Count > 1)
        {
            if (labels.Where((l, i) => VideoCreationIntent.ParseNumber(l.Groups["id"].Value) != i+1).Any()
                || specified != null && specified != labels.Count) return Reject();
            specified = labels.Count;
        }
        var multiple = specified > 1 || Regex.IsMatch(scene, @"自动分镜|分镜拍摄|分镜头|多镜头|multi[- ]shot", RegexOptions.IgnoreCase);
        var longFilm = !durationManual && requested > max;
        var sequence = !durationManual && requested >= 2*min && Transition.IsMatch(scene);
        var single = Single.IsMatch(scene);
        if (multiple && (durationManual || single)) return Reject();
        if (!multiple && (!longFilm && !sequence || single) && !parsed.Recognized) return null;
        if (single && longFilm || string.IsNullOrWhiteSpace(scene)) return Reject();
        var text = Header.Replace(Count.Replace(scene, ""), "").Trim(' ', '，', ',', '。', '：', ':', '.');
        var shared = new List<string>();
        var actions = new List<string>();
        if (labels.Count >= 2)
        {
            var lead = Header.Replace(Count.Replace(scene[..labels[0].Index], ""), "").TrimEnd().Trim(' ', '，', ',', '。', '：', ':', '；', ';');
            if (lead.Length > 0) shared.Add(lead);
            for (var i=0; i<labels.Count; i++)
            {
                var part = scene[(labels[i].Index + labels[i].Length)..(i+1<labels.Count ? labels[i+1].Index : scene.Length)].TrimEnd()
                    .Trim(' ', '，', ',', '。', '；', ';', '.');
                if (part.Length == 0) return Reject();
                actions.Add(part);
            }
        }
        else
        {
            var clauses = Regex.Split(text, @"[，。,；;！!？?\n]+|(?<![，,。；;\s])(?=然后|接着|随后|最后|最终|接下来)|\s+(?=(?:then|finally|next)\s)", RegexOptions.IgnoreCase);
            foreach (var clause in clauses.Select(c => c.Trim()).Where(c => c.Length > 0))
            {
                var part = Sequence.Replace(Header.Replace(clause,""),"").Trim();
                if (part.Length == 0 || Route.IsMatch(part)) continue;
                if (Style.IsMatch(part)) shared.Add(part);
                else actions.Add(part);
            }
        }
        if (actions.Count == 0 && text.Length > 0) { actions.Add(text); shared.Clear(); }
        if (actions.Count == 0) return Reject(VideoEditReason.MissingScript);
        var total = durationManual ? duration ?? min : requested ?? (multiple ? (specified ?? Math.Max(2,actions.Count))*min : duration ?? min);
        if (min <= 0 || max < min || total < min) return Reject();
        var least = (total+max-1)/max;
        var most = total/min;
        var length = single || (!multiple && !longFilm && !sequence) ? 1 :
            specified ?? Math.Max(least, Math.Min(most, Math.Max(multiple ? 2 : 1, actions.Count)));
        if (length < least || length > most || length <= 0 || specified > 1000) return Reject();
        if (length == 1 && !parsed.Recognized) return null;
        var english = !Regex.IsMatch(text, @"[\u3400-\u9fff]");
        var actor = Actor.Match(actions[0]).Groups["actor"].Value.Trim();
        var change = Regex.IsMatch(text, @"变身|变成|换装|换衣|换人|换成|不保留|不同的|different|change outfit|transform", RegexOptions.IgnoreCase);
        var shots = new VideoScene[length];
        for (var i=0; i<length; i++)
        {
            int begin = i*actions.Count/length, end = Math.Max(begin+1,(i+1)*actions.Count/length);
            var action = string.Join(english ? ", " : "，", actions.GetRange(begin, end-begin));
            var move = i > 0 && !NoLocationChange.IsMatch(text) && Location.IsMatch(action);
            var lines = new List<string> { action };
            if (i == 0 && Departure.IsMatch(action) && length > 1 && Location.IsMatch(actions[^1]) &&
                !NoLocationChange.IsMatch(text) && !CameraChosen.IsMatch(text) &&
                !ExplicitDeparture.IsMatch(text) && !VideoReviewRequest.AllowsExit(action))
                lines.Add(english ? DepartureEn : DepartureZh);
            if (i>0 && !change && !SwitchSubject.IsMatch(action))
            {
                var subject = actor.Length > 0 ? actor : english ? "the subject" : "主体";
                if (move)
                {
                    lines.Add(english ? $"Show {subject} in this new location from the beginning. Keep the new setting visible. Keep the same subject and visual style."
                        : $"画面从新地点开始，主体仍是{subject}，外观特征和风格保持一致。让新环境清楚可见。");
                }
                else lines.Add(english ? $"Continue with {subject} from the opening frame. Keep its appearance and style consistent."
                    : $"从首帧自然延续，保持{subject}的外观特征和画面风格一致。");
            }
            if (move && !change && !SwitchSubject.IsMatch(action))
            {
                if (Regex.IsMatch(action,@"穿过(?:街道|马路|斑马线)|过马路|\bcross(?:es)? (?:the |a )?(?:street|road)\b",RegexOptions.IgnoreCase))
                    lines.Add(english ? "The whole shot is outdoors on the street. Show the subject crossing from one curb to the other."
                        : "全镜在室外街道上拍摄，路面和两侧路沿清晰入镜。拍清主体从一侧穿过路面到达对面。");
                if (!VideoReviewRequest.AllowsExit(text) && !CameraChosen.IsMatch(text) &&
                    Regex.IsMatch(action,@"看(?:日落|夕阳)|watch(?:es|ing)? (?:the )?sunset",RegexOptions.IgnoreCase))
                    lines.Add(english ? "Keep the subject in the foreground facing the setting sun. The warm sun is visible on the horizon behind it."
                        : "主体在前景面朝落日，远处的暖色太阳清楚可见，主体和太阳同时入镜，保持到结束。");
            }
            lines.AddRange(shared);
            shots[i] = new(action, string.Join("\n", lines), total/length+(i<total%length ? 1 : 0), ChangePlace:move && !change && !SwitchSubject.IsMatch(action));
        }
        return new(request, shots, finish)
        {
            SharedDirections = shared.Count > 0 ? string.Join("，", shared) : null,
            FinishingDirections = parsed.Instructions
        };
    }
}
