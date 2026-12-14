using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

/// <summary>
/// Footer status for a hanhua job. The progress bar represents only a count the
/// current script has actually reported. Pipeline position remains descriptive
/// because different stages do not have comparable units or durations.
/// </summary>
public sealed record HanhuaLiveProgress(
    string StatusText,
    string PhaseText,
    string DetailText,
    string PercentText,
    double? Fraction,
    bool Determinate);

public static class HanhuaProgressStatus
{
    // Match only known counters. A warning after a number, a different worker's
    // summary, or a restarted batch is meaningful and must remain in the log.
    private static readonly Regex GameBatch = new(
        @"\A已处理 (?<done>[0-9]{1,9})/(?<total>[0-9]{1,9})，有效 (?<valid>[0-9]{1,9})，待复核 (?<review>[0-9]{1,9})(?:，同形短词 (?<same>[0-9]{1,9}))?(?:，预计剩余 [0-9]{1,9} 秒)?\z",
        RegexOptions.CultureInvariant);
    private static readonly Regex GameSummary = new(
        @"\Adone filled=(?<valid>[0-9]{1,9}) attention=(?<attention>[0-9]{1,9}) total=(?<scope>[0-9]{1,9})\z",
        RegexOptions.CultureInvariant);
    private static readonly Regex RpgConsoleOnly = new(
        @"\A(?:={60}|翻译走填字口 127\.0\.0\.1:[0-9]{1,5}。先开 Local AI，不要同时开 MiniMax H3。"
        + @"|开始翻译 [0-9]+ 句，可以去干别的，别关这个窗口。"
        + @"|translate [0-9]+/[0-9]+ empty keys engine=(?:local|mt) model=\S+"
        + @"|联接媒体目录: (?i:audio|img|movies?|videos?|bgm|bgs|me|se|pictures|graphics))\z",
        RegexOptions.CultureInvariant);

    public static bool UsesRpgProgress(HanhuaLaunch launch) =>
        launch.Arguments is ["-u", var script, ..]
        && string.Equals(Path.GetFileName(script), "one_click_rm.py", StringComparison.OrdinalIgnoreCase)
        && launch.Arguments.Contains("--progress-jsonl");

    // Only plain output of the paired RPG worker comes here. Keep unknown
    // messages, including any extra details appended to a standard line.
    public static string? RpgWorkerMessage(string line)
    {
        var text = line.Trim();
        if (text is "data: data" or @"data: www\data" or "文件多的话会等一会儿，不要关窗口。"
            or "复制完成。" or "正在抽文本…" or "正在写回游戏文件…" || RpgConsoleOnly.IsMatch(text))
            return null;
        if (text is "batch failed, trying one by one: GaltranslLineCountError: unexpected galtransl reply length")
            return "批量回复的句数不符，正在逐条重试。";
        if (text.StartsWith("原版: ", StringComparison.Ordinal)
            || text.StartsWith("中文副本: ", StringComparison.Ordinal)
            || text.StartsWith("正在复制游戏到: ", StringComparison.Ordinal))
        {
            var path = text[(text.IndexOf(':') + 2)..];
            if (Path.IsPathFullyQualified(path) && path.IndexOfAny(Path.GetInvalidPathChars()) < 0)
                return null;
        }
        return line;
    }

    private static long ReadCount(Match match, string name) =>
        long.TryParse(match.Groups[name].Value, out var count) ? count : 0;

    private static string GameBatchText(string line)
    {
        const string zero = "，预计剩余 0 秒";
        return line.EndsWith(zero, StringComparison.Ordinal) && GameBatch.IsMatch(line)
            ? line[..^zero.Length] : line;
    }

    // Only the on-screen list is compacted. The full worker output is retained
    // independently, including each batch and the original machine-readable line.
    public static bool AppendVisibleLog(List<string> lines, string line, HanhuaKind? kind)
    {
        var previous = lines.Count == 0 ? null : lines[^1];
        if (kind == HanhuaKind.Game)
        {
            line = GameBatchText(line);
            if (line == "正在写回游戏文件…") line = "正在写回游戏文件";
            // The human-readable scan report and the completion event can
            // arrive on different streams. Only retire a path once a working
            // alternative has been reported, and keep the final receipt last.
            if (line.Contains("可在中文副本中双击「复核游戏贴图」校对或撤销。", StringComparison.Ordinal))
                lines.RemoveAll(item => Regex.IsMatch(item,
                    @"\A贴图复核页：[A-Za-z]:\\[^\r\n]+\\ui-review\\[0-9a-f]{32}\\index\.html\z", RegexOptions.CultureInvariant));
            if (previous != line && line.StartsWith("已写入 ", StringComparison.Ordinal)
                && Regex.IsMatch(line, @"\A已写入 [0-9]+ 条译文，覆盖游戏中 [0-9]+ 处。\z", RegexOptions.CultureInvariant))
                lines.Remove(line);
            if (previous is not null && previous.StartsWith("已处理 ", StringComparison.Ordinal)
                && GameBatch.Match(previous) is { Success: true } before)
            {
                var total = ReadCount(before, "total");
                var done = ReadCount(before, "done");
                var valid = ReadCount(before, "valid");
                var review = ReadCount(before, "review");
                var same = ReadCount(before, "same");
                if (done == valid + review + same && done == total
                    && GameSummary.Match(line) is { Success: true } summary
                    && ReadCount(summary, "scope") >= total && ReadCount(summary, "valid") == valid
                    && ReadCount(summary, "attention") == review + same)
                    return false;
                if (GameBatch.Match(line) is { Success: true } next
                    && ReadCount(next, "total") == total && ReadCount(next, "done") > done
                    && ReadCount(next, "valid") >= valid && ReadCount(next, "review") >= review
                    && ReadCount(next, "same") >= same)
                {
                    lines[^1] = line;
                    return true;
                }
            }
        }
        if (previous == line) return false;
        if (previous is not null && IsTextureCounter(previous) && IsTextureCounter(line))
            lines[^1] = line;
        else
            lines.Add(line);
        return true;
    }

    public static bool IsTextureCounter(string text) =>
        Regex.IsMatch(text, @"\A正在本机识别第 [0-9]+ 张游戏贴图\z", RegexOptions.CultureInvariant);

    public static bool IsCounterOnlyLog(string line)
        => Regex.IsMatch(line, @"^\s*(?:progress\s+)?[0-9]+\s*/\s*[0-9]+\s*$",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

    public static string PhaseLabel(HanhuaPhase phase) => phase switch
    {
        HanhuaPhase.Copy => "复制",
        HanhuaPhase.Extract => "抽字",
        HanhuaPhase.Translate => "翻译",
        HanhuaPhase.Inject => "回写",
        HanhuaPhase.Ocr => "抽字",
        HanhuaPhase.Fill => "填字",
        HanhuaPhase.Typeset => "嵌字",
        _ => phase.ToString(),
    };

    public static string UnitLabel(HanhuaPhase phase) => phase switch
    {
        HanhuaPhase.Ocr or HanhuaPhase.Typeset => "页",
        HanhuaPhase.Copy => "项",
        _ => "句",
    };

    public static string RunningLabel(HanhuaJob job, IReadOnlyList<HanhuaPhase>? phases = null)
    {
        ArgumentNullException.ThrowIfNull(job);
        if (job.Status == HanhuaJobStatus.Cancelling) return "正在取消";
        if (job.GameReady == true) return "可以启动汉化版，正在检查贴图";
        phases ??= HanhuaCommand.Phases(job.Kind);
        var index = IndexOf(phases, job.Phase);
        var verb = $"正在{PhaseLabel(job.Phase)}";
        return index < 0 ? verb : $"第 {index + 1}/{phases.Count} 步 {verb}";
    }

    public static HanhuaJob BeginPhase(HanhuaJob job, HanhuaPhase phase)
    {
        ArgumentNullException.ThrowIfNull(job);
        if (job.Phase == phase)
            return job with
            {
                Status = HanhuaJobStatus.Running,
                Error = null,
                UpdatedUtc = DateTimeOffset.UtcNow,
            };
        return job with
        {
            Phase = phase,
            Done = 0,
            Total = 0,
            Status = HanhuaJobStatus.Running,
            Error = null,
            UpdatedUtc = DateTimeOffset.UtcNow,
        };
    }

    public static (int Done, int Total) MergePhaseCounters(
        int currentDone,
        int currentTotal,
        int incomingDone,
        int incomingTotal)
    {
        if (incomingTotal <= 0)
            return (Math.Max(0, currentDone), Math.Max(0, currentTotal));
        if (currentTotal > incomingTotal)
        {
            var done = currentTotal - incomingTotal + Math.Clamp(incomingDone, 0, incomingTotal);
            return (Math.Clamp(done, 0, currentTotal), currentTotal);
        }
        return (Math.Clamp(incomingDone, 0, incomingTotal), incomingTotal);
    }

    public static (int Done, int Total) TerminalCounters(int done, int total)
        => (Math.Max(0, done), Math.Max(0, total));

    public static double? OverallFraction(HanhuaJob job, IReadOnlyList<HanhuaPhase>? phases = null)
    {
        ArgumentNullException.ThrowIfNull(job);
        if (job.Status == HanhuaJobStatus.Succeeded) return 1;
        phases ??= HanhuaCommand.Phases(job.Kind);
        if (phases.Count == 0) return null;
        var index = IndexOf(phases, job.Phase);
        if (index < 0) return null;
        var part = job.Total > 0
            ? Math.Clamp(job.Done, 0, job.Total) / (double)job.Total
            : 0;
        return (index + part) / phases.Count;
    }

    public static string StartBanner(HanhuaKind kind, bool unity = false, HanhuaEngine engine = HanhuaEngine.LocalQwen)
        => kind == HanhuaKind.Image
            ? "漫画图片分三步，会自动连续跑完：抽字 → 填字 → 嵌字。不用点右上角启动。"
            : unity
                ? "正在准备 Unity 汉化。完成后点「启动汉化版」，游玩时自动收集并翻译新出现的文字。"
                : engine == HanhuaEngine.Aliyun
                    ? "游戏文本会自动：复制 → 抽字 → 云端翻译 → 回写。"
                    : "游戏文本会自动：复制 → 抽字 → 翻译 → 回写。本机模型会自动启动。";

    public static string EmptyHint(HanhuaKind kind)
        => kind == HanhuaKind.Image
            ? "选择一张图片或整个图片目录，自动完成抽字、填字和嵌字。"
            : "选择 RPG Maker、Unity 或受支持的 Electron 游戏目录，开始后自动处理。";

    public static string ComposerHint(HanhuaKind kind, HanhuaEngine engine = HanhuaEngine.LocalQwen)
        => kind == HanhuaKind.Image
            ? "自动三步：抽字 → 填字 → 嵌字。完成后可点补翻译，只补未译句子和缺页。"
            : engine == HanhuaEngine.Aliyun
                ? "Unity 先预译，启动汉化版后自动补译新句。使用云端翻译。RPG Maker 会生成汉化副本；Electron 游戏会先检查已有简中。"
                : "Unity 先预译，启动汉化版后自动补译新句。本机模型会自动启动。RPG Maker 会生成汉化副本；Electron 游戏会先检查已有简中。";

    public static string DuplicateStartPrompt
        => "这个目录已经汉化过。接着上次只补未译对白和缺页；全新会整本重抽。";

    public static HanhuaLiveProgress FromJob(
        HanhuaJob job,
        TimeSpan elapsed,
        IReadOnlyList<HanhuaPhase>? phases = null)
    {
        ArgumentNullException.ThrowIfNull(job);
        phases ??= HanhuaCommand.Phases(job.Kind);
        var observation = new VideoProgressObservation(
            elapsed,
            MapStatus(job.Status),
            CompletedUnits: job.Total > 0 ? Math.Max(0, job.Done) : null,
            TotalUnits: job.Total > 0 ? job.Total : null,
            PhaseLabel: PhaseLabel(job.Phase),
            UnitLabel: UnitLabel(job.Phase));
        var estimate = VideoProgressEstimator.Estimate(observation);
        var label = RunningLabel(job, phases);
        var running = job.Status is HanhuaJobStatus.Running or HanhuaJobStatus.Cancelling or HanhuaJobStatus.Queued;
        // A game can be playable before its optional scan. Neither the time
        // to first play nor the scan duration follows from the phase index.
        var overall = running && job.Kind != HanhuaKind.Game ? OverallFraction(job, phases) : null;
        var totalRemaining = overall is double fraction
            ? VideoProgressEstimator.EstimateRemaining(elapsed, fraction)
            : null;
        var determinate = estimate.HasDeterminateProgress
            && estimate.Source is not VideoProgressSource.Phase;
        var percent = determinate ? VideoProgressEstimator.FormatPercent(estimate) : "";
        var detail = FormatLiveDetail(job, elapsed, totalRemaining);
        return new HanhuaLiveProgress(
            string.IsNullOrWhiteSpace(detail) ? label : $"{label}  {detail}",
            label,
            detail,
            percent,
            estimate.Fraction,
            determinate);
    }

    private static string FormatLiveDetail(HanhuaJob job, TimeSpan elapsed, TimeSpan? totalRemaining)
    {
        if (elapsed < TimeSpan.Zero) elapsed = TimeSpan.Zero;
        if (job is { Kind: HanhuaKind.Game, GameReady: true })
            return $"已用时 {elapsed.ToString(@"hh\:mm\:ss")}";
        if (job is { Kind: HanhuaKind.Game, Phase: HanhuaPhase.Translate, Message: { } message }
            && message.StartsWith("已处理 ", StringComparison.Ordinal)
            && message.Contains("，有效 ", StringComparison.Ordinal) && message.Contains("，待复核 ", StringComparison.Ordinal))
        {
            // Keep the measured batch estimate separate from an estimate for the entire job.
            return $"{GameBatchText(message).Replace("预计剩余", "翻译预计剩余")}  已用时 {elapsed.ToString(@"hh\:mm\:ss")}";
        }
        var parts = new List<string>();
        if (job.Total > 0)
            parts.Add($"{Math.Clamp(job.Done, 0, job.Total)}/{job.Total} {UnitLabel(job.Phase)}");
        parts.Add($"已用时 {elapsed.ToString(@"hh\:mm\:ss")}");
        if (totalRemaining is { } remaining && remaining > TimeSpan.Zero)
            parts.Add($"预计总剩余 {remaining.ToString(@"hh\:mm\:ss")}");
        else if (totalRemaining == TimeSpan.Zero)
            parts.Add("预计总剩余 00:00:00");
        return string.Join("  ", parts);
    }

    public static string FormatFinished(string message, TimeSpan elapsed)
    {
        var text = string.IsNullOrWhiteSpace(message)
            ? "汉化结束"
            : message.Replace('\n', ' ').Replace('\r', ' ').Trim();
        if (elapsed < TimeSpan.Zero) elapsed = TimeSpan.Zero;
        return $"{text}  已用时 {elapsed.ToString(@"hh\:mm\:ss")}";
    }

    private static int IndexOf(IReadOnlyList<HanhuaPhase> phases, HanhuaPhase phase)
    {
        for (var i = 0; i < phases.Count; i++)
            if (phases[i] == phase) return i;
        return -1;
    }

    private static string MapStatus(HanhuaJobStatus status) => status switch
    {
        HanhuaJobStatus.Succeeded => "completed",
        HanhuaJobStatus.Failed => "failed",
        HanhuaJobStatus.Interrupted or HanhuaJobStatus.Cancelling or HanhuaJobStatus.Cancelled => "cancelled",
        HanhuaJobStatus.Queued => "queued",
        _ => "in_progress",
    };
}
