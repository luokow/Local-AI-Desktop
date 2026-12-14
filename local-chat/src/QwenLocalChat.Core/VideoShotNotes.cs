using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

/// <summary>Conservative hints for free text. Never use dialogue as camera or sound instructions.</summary>
internal static class VideoShotNotes
{
    private const RegexOptions Options = RegexOptions.CultureInvariant | RegexOptions.IgnoreCase | RegexOptions.Compiled;
    private static readonly Regex Speech = new(
        """<d>[\s\S]*?(?:</d>|\z)|[“「『"][^”」』"\r\n]*(?:[”」』"]|$)|(?:说|喊|叫|问|答|台词|对白|旁白|says?)\s*[:：][^\r\n]*""",
        Options | RegexOptions.Multiline);
    private static readonly Regex Separator = new(@"[，,。？！!?；;、\r\n]+|(?<!\d)\.(?!\d)", Options);
    private static readonly Regex Fixed = new(
        @"固定(?:的)?(?:镜头|机位|摄影机|相机)|(?:镜头|机位|摄影机|相机)(?:始终|全程|保持|完全|一直|都)*(?:固定|静止|不动|不移动|不要动|别动)|\b(?:static|locked(?:[- ]off)?|fixed)\s+(?:camera|shot)\b|\bcamera (?:stays |remains )?(?:fixed|static|locked)\b", Options);
    private static readonly Regex Negative = new(
        @"不|别|勿|禁止|避免|切忌|无需|取消|拒绝|没有|防止|\b(?:no|never|not|without|avoid|don['’]?t|doesn['’]?t)\b", Options);
    private static readonly Regex Sequence = new(
        @"先.{0,60}(?:再|后|接着)|随后|之后|接着|然后|继而|接下来|转为|改为|再(?:缓慢|慢慢|快速)?(?:推|拉|向|升|降|横移|摇|转)|\b(?:then|next|afterwards?)\b", Options);
    private static readonly Regex CameraStart = new(
        @"^(?:(?:请|用|让|把|保持|采用|使用|全程|画面|正面|开场|此时|以|缓慢|慢慢|快速|轻微|小幅度|大幅度|\s)*(?:镜头|机位|运镜|摄影机|摄像机|相机)|(?:the\s+)?camera\b)", Options);
    // The verb must refer to the camera itself. "镜头里太阳升起" describes the sun.
    // Stop at the verb so "镜头快速跟随缓慢行驶的车" cannot borrow the car's speed.
    private static readonly Regex DirectedMotion = new(
        @"^(?:从|由)?(?:面部特写|脸部特写|特写|全身|全景|近景|中景|远景)?" +
        @"(?:缓慢|慢慢|匀速|快速|迅速|逐渐|轻微|轻轻|向前|向后|小幅度|大幅度|小范围|大范围|轻微幅度|大幅|地|\s)*" +
        @"(?:变焦拉远|变焦拉近|变焦推进|向后拉远|往后拉|拉远|推进|推近|拉近|跟随|环绕|横移左|左横移|横移右|右横移|横移|剧烈晃动|大晃|轻晃|晃动|逆时针滚转|顺时针滚转|滚转|降下|降镜头|左摇|摇左|右摇|摇右|俯视|俯拍|仰视|仰拍|升起|升镜头|特写|全景|中景|静止)", Options);
    private static readonly Regex BareDirection = new(
        @"^(?:从)?(?:面部特写|脸部特写|全景|中景|特写)?(?:缓慢|慢慢|快速|迅速|轻微|小幅度|大幅度|向后|往后|向前|稍微|慢速|匀速)*(?:推近|推进|拉远|拉近|变焦拉远|变焦拉近|向后拉远|横移左|横移右|左摇|右摇|仰拍|俯拍|升镜头|降镜头|静止|面部特写|特写|中景|全景)$|^(?:(?:slowly|quickly)\s+)?(?:push in|pull out|dolly (?:in|out)|zoom (?:in|out)|pan (?:left|right)|truck (?:left|right)|tilt (?:up|down)|static shot|close[- ]up|medium shot|wide shot)$", Options);
    private static readonly Regex Illustrated = new(
        @"水彩|动画|动漫|卡通|漫画|二次元|油画|插画|水墨|黏土|粘土|像素画|剪纸|版画|手绘|非实拍|不要实拍|不要真人|\b(?:watercolou?r|animated|animation|anime|illustration|cartoon|claymation|oil painting|pixel art|stop[- ]motion)\b", Options);
    private static readonly Regex Mute = new(
        @"^(?:(?:请|全片|全程|全段|整个视频|视频|保持|完全|全部|始终|一律|\s)*(?:静音|无声|不要(?:任何)?声音|没有任何声音|去掉(?:全部)?声音)|(?:silent(?: video)?|mute(?:d)?|no (?:sound|audio)))$", Options);
    private static readonly Regex OnlySound = new(
        @"^(?:只有|只保留|仅保留|只要|只留|仅有|只听到|只能听到|仅听到|仅留|唯有)(?=.{0,60}(?:声|音))", Options);
    private static readonly Regex NoMusic = new(@"^(?:无|不加|不要|不用|不需要|禁止|去掉|没有)(?:背景)?(?:配乐|音乐)$|^no (?:background )?music$", Options);

    public static string WithoutDialogue(string text) => Speech.Replace(text, " ");

    // A template may still contain a previously selected camera move. Check the
    // composed picture, including the English H3 sentence, without altering it.
    private static readonly Regex TimedShot = new(
        @"\[shot\s+(?!1\])\d+\]|(?:前|后|第|最后|开头|结尾)\s*[一二三四五六七八九十两\d.]+\s*秒|\b(?:first|last|at)\s+[\d.]+\s*(?:s|seconds?)\b", Options);
    private static readonly Regex EnglishMove = new(
        @"^(?:the\s+)?camera\s+(?:(?:slowly|quickly)\s+)?(?:push(?:es)? in|pulls? out|zooms? (?:in|out)|pans? (?:left|right)|trucks? (?:left|right)|pedestals? (?:up|down)|tilts? (?:up|down)|tracks? the subject|arcs? around|rolls? (?:counter)?clockwise|shakes?)\b", Options);
    private static readonly Regex MovingVerb = new(
        @"推进|推近|拉近|拉远|跟随|环绕|横移|晃动|轻晃|滚转|降下|降镜头|左摇|摇左|右摇|摇右|升起|升镜头|\b(?:push in|pull out|dolly|zoom|pan|truck|tilt)\b", Options);

    public static bool HasCameraConflict(string picture)
    {
        var text = WithoutDialogue(picture).Replace("[Shot 1]", "", StringComparison.OrdinalIgnoreCase);
        if (Sequence.IsMatch(text) || TimedShot.IsMatch(text)) return false;
        var still = false;
        var moving = false;
        foreach (var raw in Separator.Split(text))
        {
            var clause = raw.Trim();
            if (clause.Length == 0) continue;
            var direction = CameraClause(clause);
            if (direction is "固定机位" or "静止" || clause.StartsWith("The camera holds a static shot", StringComparison.OrdinalIgnoreCase))
                still = true;
            if (EnglishMove.IsMatch(clause) || (direction is not null && MovingVerb.IsMatch(direction)))
                moving = true;
            if (still && moving) return true;
        }
        return false;
    }

    public static string? CameraClause(string notes)
    {
        var clean = WithoutDialogue(notes);
        if (Sequence.IsMatch(clean)) return null;
        string? direction = null;
        foreach (var part in Separator.Split(clean))
        {
            var clause = part.Trim();
            if (clause.Length == 0) continue;
            var locked = Fixed.Match(clause);
            if (locked.Success && !Negative.IsMatch(clause[..locked.Index]))
            {
                if (direction is not null && direction != "固定机位") return null;
                direction = "固定机位";
                continue;
            }
            if (Negative.IsMatch(clause)) continue;
            var subject = CameraStart.Match(clause);
            if (subject.Success)
            {
                var motion = DirectedMotion.Match(clause[subject.Length..]);
                if (!motion.Success) continue;
                if (direction is not null) return null;
                direction = subject.Value + motion.Value;
                continue;
            }
            if (!BareDirection.IsMatch(clause)) continue;
            // An explicit sequence or multiple competing directions stays in the author's own words.
            if (direction is not null) return null;
            direction = clause;
        }
        return direction;
    }

    public static bool HasNonLiveStyle(string text) => Illustrated.IsMatch(WithoutDialogue(text));

    public static bool RequestsSilence(string sound) => Mute.IsMatch(sound.Trim().TrimEnd('。', '.', '！', '!'));

    public static void FillSoundSlots(Dictionary<string, string> slots, string text)
    {
        // Empty template controls serialize as named fields, even before the
        // user enters anything. Only a populated sound or music field wins.
        void FillEmpty(string key, string value)
        {
            if (string.IsNullOrWhiteSpace(slots.GetValueOrDefault(key))) slots[key] = value;
        }
        foreach (var raw in Separator.Split(WithoutDialogue(text)))
        {
            var part = raw.Trim();
            if (Mute.IsMatch(part) || OnlySound.IsMatch(part))
            {
                FillEmpty("overall_soundscape", part);
                FillEmpty("non_diegetic_music", "N/A");
            }
            else if (NoMusic.IsMatch(part))
                FillEmpty("non_diegetic_music", "N/A");
        }
    }
}
