using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

public sealed record VideoReviewRequest(bool Motion, bool StillCamera, int Faces, bool Hands, bool Occlusion,
    bool? Audio, int Direction, string Topic, string? Subject = null)
{
    public bool SkipMotionBreak { get; init; }
    public bool MidpointOcclusion { get; init; }
    public int[] SkipMotionShots { get; init; } = [];
    public bool SkipSlide { get; init; }
    public int[] SkipSlideShots { get; init; } = [];

    public static VideoReviewRequest ForFilm(VideoFilmPlan film)
    {
        if (film.BoardPreview)
            return new(false, true, 0, false, false, null, 0, "storyboard")
                { SkipMotionBreak = true, SkipSlide = true };
        var review = ForText(string.Join("\n", film.Scenes.Select(s => s.Prompt)));
        if (film.Scenes.Length < 2) return review;
        var shots = film.Scenes.Select(s => ForText(s.Prompt)).ToArray();
        // Keep an intentional jump in one shot from masking defects in its neighbours.
        return review with
        {
            Subject = shots.All(s => s.Subject == shots[0].Subject) ? shots[0].Subject : null,
            SkipMotionBreak = false,
            SkipSlide = false,
            SkipSlideShots = [.. Enumerable.Range(0, shots.Length).Where(i => shots[i].SkipSlide)],
            MidpointOcclusion = false,
            SkipMotionShots = [.. Enumerable.Range(0, shots.Length).Where(i => shots[i].SkipMotionBreak)]
        };
    }

    public static bool AllowsExit(string text)
        => VideoWorkflowRoute.Wants(text, @"不入镜|离开画面|走出画面|跑出画面|退出画面|空镜|出画|消失|leaves? (?:the )?frame|out of frame|disappears?");

    public static VideoReviewRequest ForText(string text)
    {
        text = Regex.Replace(text, "“[^”]*”|「[^」]*」|『[^』]*』|\"[^\"]*\"", "");
        text = Regex.Replace(text, @"(?:没有|无|不含|不出现)(?:任何)?(?:人像|人物|人脸|正脸|人|配乐|音乐|动作)", "");
        bool Wants(string phrase) => VideoWorkflowRoute.Wants(text, phrase);
        bool multiple = Wants(@"(?:两|二|2)[个位名]?(?:成年)?(?:人|女士|男士|女生|男人|女人)|双人|\btwo (?:people|adults|women|men|faces)\b");
        bool people = multiple || Wants(@"人像|人物|女生|男生|女士|男士|女人|男人|人脸|正脸|成年人|女孩|男孩|她|(?<!其)他|青年|行人|舞者|运动员|男子|女子|一[个名位]人|\b(?:person|woman|man|face|girl|boy|pedestrian|dancer|runner|athlete)\b");
        bool animal = Wants(@"猫|小狗|狗狗|犬|鸟|兔|动物|\b(?:cat|kitten|puppy|dog|bird|animal)\b");
        bool landscape = Wants(@"风景|景色|山峰|湖面|云层|海浪|山林|landscape|mountain|ocean");
        bool hands = Wants(@"双手|手部|手指|左手|右手|握住|拿起|翻[开页]|端起|接过|\b(?:hands?|fingers?)\b");
        bool motion = Wants(@"跑|跳|走|散步|穿过|翻开|翻页|转身|抬起|变化|移动|漂|驶|滚动|飞过|行进|行走|推进|旋转|摇摄|运动|\b(?:runs?|walks?|jumps?|moving|moves?|turns?|swims?|drives?|flying)\b")
            && !Wants(@"全程静止|静止(?:画面|的)|静态照片|still (?:life|image)|motionless");
        bool silent = Wants(@"全片静音|静音|无声|silent|muted") || Regex.IsMatch(text, @"不要(?:任何)?声音|no audio", RegexOptions.IgnoreCase);
        bool audio = Wants(@"环境声|风声|原声|配音|旁白|音乐|配乐|水声|音效|脚步声|\b(?:audio|music|voice|sound|ambience)\b");
        var animalKind = Wants(@"小?猫(?!头鹰)|\b(?:kitten|cat)\b") ? "cat"
            : Wants(@"小?狗|犬|\b(?:puppy|dog)\b") ? "dog"
            : Wants(@"鸟|\bbird\b") ? "bird" : null;
        var subject = people && animalKind == null ? "person" : people ? null : animalKind;
        if (AllowsExit(text)) subject = null;
        return new(motion, Wants(@"固定机位|机位固定|固定镜头|镜头固定|fixed camera|static shot"),multiple ? 2 : people ? 1 : 0,
            hands, Wants(@"遮挡|挡住|后面|树后|消失|再次出现|behind|occlud|obscur"),
            silent ? false : audio ? true : null,
            Wants(@"从左(?:侧)?.{0,8}右|向右|往右|to the right|rightward") ? 1 : Wants(@"从右(?:侧)?.{0,8}左|向左|往左|to the left|leftward") ? -1 : 0,
            people ? "people" : animal ? "animal" : landscape ? "landscape" : "other", subject)
        {
            SkipMotionBreak = VideoMotionGuide.IntentionalBreak(text),
            SkipSlide = Wants(@"滑冰|溜冰|滑雪|轮滑|滑板|滑步|太空步|滑行|传送带|跑步机|\b(?:moonwalk\w*|skat(?:e|ing)\w*|skiing|gliding|sliding|treadmill|conveyor)\b"),
            MidpointOcclusion = Wants(@"(?:中间|中途|中段)[^，。\n]{0,22}(?:挡|后面|后方|树后)|(?:midway|halfway|in the middle).{0,40}(?:behind|occlud)")
        };
    }
}

public sealed record VideoRunKey(string Workflow, string Topic, int Mode, int Width, int Height, int Seconds, int Steps)
{
    internal static string Hash(string input) => Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(input)));

    public static VideoRunKey From(string profile, string prompt, VideoGenerationSettings settings, VideoConditioningMode mode,
        string? workflowSha256 = null)
    {
        var workflow = Hash(settings.LoraFileName is null
            ? JsonSerializer.Serialize(new { profile, workflowSha256, settings.Workflow, settings.LoraEnabled,
                settings.LoraStrength, settings.OutputFormat, settings.VideoCodec })
            : JsonSerializer.Serialize(new { profile, workflowSha256, settings.Workflow, settings.LoraEnabled,
                settings.LoraStrength, settings.LoraFileName, settings.OutputFormat, settings.VideoCodec }));
        return new(workflow,VideoReviewRequest.ForText(prompt).Topic,(int)mode,settings.Width,settings.Height,
            settings.DurationSeconds,settings.Steps);
    }
}

public sealed record VideoRunSample(string Id, VideoRunKey Key, double Elapsed, string Result,
    int? FreeRamMiB = null, int? FreeGpuMiB = null, string? Selection = null, int? ReviewHints = null);
public sealed record VideoWaitEstimate(int Count, double Median);
public sealed record VideoRunAdvice(VideoGenerationSettings Settings, VideoWaitEstimate? Wait, bool Backoff);

/// <summary>One local observation per completed take. No prompts, model paths or media names are persisted here.</summary>
public sealed class VideoRunHistory
{
    private readonly string _path;
    private readonly List<VideoRunSample> _rows = [];
    private readonly bool _readOnly;
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);
    private readonly object _gate = new();

    public VideoRunHistory(string path)
    {
        _path = path;
        try
        {
            if (File.Exists(path))
                _rows.AddRange((JsonSerializer.Deserialize<VideoRunSample[]>(File.ReadAllText(path),Json) ?? [])
                    .Where(r => r is { Id.Length: 64, Key: not null, Elapsed: >= 0 }));
        }
        catch (Exception ex) when (ex is JsonException or IOException or UnauthorizedAccessException) { _readOnly = true; }
    }

    public VideoWaitEstimate? Estimate(VideoRunKey key)
    {
        lock (_gate)
        {
            var times = _rows.Where(s => s.Key == key && s.Result == "ok" && s.Elapsed > 0).TakeLast(15)
                .Select(r=>r.Elapsed).Order().ToArray();
            return times.Length < 3 ? null : new(times.Length, (times[times.Length/2]+times[(times.Length-1)/2])/2);
        }
    }

    public double? SeriesSeconds(IReadOnlyList<VideoRunKey> shots)
    {
        if (shots.Count < 2) return null;
        double sum = 0;
        foreach (var group in shots.GroupBy(key => key))
        {
            if (Estimate(group.Key) is not { } observed) return null;
            sum += observed.Median * group.Count();
        }
        return double.IsFinite(sum) && sum < int.MaxValue ? sum : null;
    }

    public bool Avoid(VideoRunKey key)
    {
        lock (_gate) return _rows.Where(r => r.Key == key && r.Result is "ok" or "oom")
            .TakeLast(2).Select(r=>r.Result).SequenceEqual(["oom","oom"]);
    }

    public static string FailureType(string? message)
        => message?.Contains("可能",StringComparison.Ordinal)!=true && Regex.IsMatch(message ?? "", @"\bout\s+of\s+(?:video\s+)?memory\b|\b(?:cuda_)?oom\b|OutOfMemoryError|显存不足|内存不足|显存已用尽",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant) ? "oom" : "failed";

    public VideoRunAdvice Advise(string profile, string text, VideoGenerationSettings settings,
        VideoConditioningMode mode, VideoGenerationCapabilities caps, string quality, bool multiple, string? workflowSha256 = null)
    {
        var canAdjust = VideoQuality.Intent(quality,text) == VideoQuality.Auto && settings.Workflow is null;
        var proposed = canAdjust && multiple
            ? VideoQuality.Resolve(caps,settings,VideoQuality.Auto,text,settings.Width,settings.Height)
            : settings;
        var key = VideoRunKey.From(profile,text,proposed,mode,workflowSha256);
        if (canAdjust && Avoid(key))
        {
            var smaller = VideoQuality.Resolve(caps,proposed,VideoQuality.Draft,text,proposed.Width,proposed.Height);
            var pixels = (long)proposed.Width * proposed.Height;
            if ((long)smaller.Width * smaller.Height >= pixels && pixels > (long)caps.MinimumDimension*caps.MinimumDimension
                && caps.ValidateDefinition().Count == 0)
            {
                // Long shots may already be at the normal draft area. Leave some memory
                // headroom without changing framing, steps, duration, model or seed.
                // Allow the short edge to reach the supported minimum without forcing
                // the long edge all the way down to a different aspect ratio.
                var aspect = (double)Math.Max(proposed.Width,proposed.Height) / Math.Max(1,Math.Min(proposed.Width,proposed.Height));
                var longEdge = (long)Math.Ceiling(caps.MinimumDimension * aspect / caps.DimensionStep)*caps.DimensionStep;
                var budget = (int)Math.Min(pixels-1,Math.Max(longEdge*caps.MinimumDimension,pixels*2/3));
                smaller = VideoQuality.Resolve(caps with { MaximumPixels=Math.Min(caps.MaximumPixels,budget) },
                    proposed,VideoQuality.Draft,text,proposed.Width,proposed.Height);
            }
            if ((long)smaller.Width * smaller.Height < pixels
                && smaller.Steps <= proposed.Steps && caps.Validate(smaller).Count == 0)
                return new(smaller,Estimate(VideoRunKey.From(profile,text,smaller,mode,workflowSha256)),true);
        }
        return new(proposed,Estimate(key),false);
    }

    public void Record(string id, VideoRunKey key, double elapsed, string result, int? freeRam = null, int? freeGpu = null)
    {
        var hashed = VideoRunKey.Hash(id);
        lock (_gate)
        {
            if (_rows.Any(row=>row.Id == hashed) || !double.IsFinite(elapsed) || elapsed < 0 ||
                result is not ("ok" or "oom" or "failed" or "resumed" or "cancelled")) return;
            _rows.Add(new(hashed,key,Math.Round(elapsed,3),result,freeRam,freeGpu));
            Save();
        }
    }

    public void Mark(string id, string? selection = null, int? hints = null)
    {
        if (selection is not (null or "used" or "revised")) return;
        lock (_gate)
        {
            var key = VideoRunKey.Hash(id);
            int index = _rows.FindIndex(row=>row.Id == key);
            if (index < 0) return;
            var row = _rows[index];
            _rows[index] = row with { Selection = selection ?? row.Selection, ReviewHints = hints ?? row.ReviewHints };
            if (row != _rows[index]) Save();
        }
    }

    private void Save()
    {
        if (_readOnly) return;
        var temp = _path+"."+Guid.NewGuid().ToString("N")+".tmp";
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(_path)!);
            File.WriteAllText(temp,JsonSerializer.Serialize(_rows,Json));
            File.Move(temp,_path,true);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException) { }
        finally
        {
            try { File.Delete(temp); } catch (Exception error) when (error is IOException or UnauthorizedAccessException) { }
        }
    }
}
