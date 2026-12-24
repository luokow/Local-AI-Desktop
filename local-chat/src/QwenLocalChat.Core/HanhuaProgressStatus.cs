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
        var overall = running ? OverallFraction(job, phases) : null;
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
        if (job is { Kind: HanhuaKind.Game, Phase: HanhuaPhase.Translate, Message: { } message }
            && message.StartsWith("已处理 ", StringComparison.Ordinal)
            && message.Contains("，有效 ", StringComparison.Ordinal) && message.Contains("，待复核 ", StringComparison.Ordinal))
        {
            // Keep the measured batch estimate separate from an estimate for the entire job.
            return $"{message.Replace("预计剩余", "翻译预计剩余")}  已用时 {elapsed.ToString(@"hh\:mm\:ss")}";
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
