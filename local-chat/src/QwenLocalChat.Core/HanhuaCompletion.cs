namespace QwenLocalChat.Core;

/// <summary>
/// Converts a script's terminal JSONL event into the user-visible result.
/// A process exit code only proves the runner exited. The script receipt is
/// the authority for claims about writing a game, filling a dictionary, or
/// producing image pages.
/// </summary>
public static class HanhuaCompletion
{
    public static string RestoredMessage(HanhuaJob? job, string fallback)
        => !string.IsNullOrWhiteSpace(job?.Message)
            ? OneLine(job.Message)!
            : fallback;

    public static string DescribeSuccess(
        HanhuaKind kind,
        bool catchUp,
        IReadOnlyDictionary<HanhuaPhase, HanhuaProgressEvent> receipts)
    {
        ArgumentNullException.ThrowIfNull(receipts);
        if (kind == HanhuaKind.Game)
        {
            if (receipts.TryGetValue(HanhuaPhase.Inject, out var inject))
                return DescribeSuccess(kind, catchUp, inject);
            if (receipts.TryGetValue(HanhuaPhase.Translate, out var translate))
            {
                if (!catchUp && receipts.TryGetValue(HanhuaPhase.Copy, out var preparation)
                    && preparation.Outcome == "installed" && OneLine(preparation.Message) is { Length: > 0 } scan)
                    return scan + " " + DescribeSuccess(kind, catchUp, translate);
                return DescribeSuccess(kind, catchUp, translate);
            }
            if (receipts.TryGetValue(HanhuaPhase.Copy, out var copy))
                return DescribeSuccess(kind, catchUp, copy);
            return DescribeSuccess(kind, catchUp, (HanhuaProgressEvent?)null);
        }

        var parts = new List<string>();
        AddReceiptMessage(parts, receipts, HanhuaPhase.Fill, "填字阶段未报告结果。请打开输出核对。");
        AddReceiptMessage(parts, receipts, HanhuaPhase.Typeset, "嵌字阶段未报告结果。请打开输出核对。");
        // The status area can fit only two lines. Keep the review result visible
        // even when coverage details alone would fill both lines.
        if (parts.Count == 2 && receipts.TryGetValue(HanhuaPhase.Typeset, out var output)
            && (output.Outcome == "needs_attention"
                || output.ReviewState is "needs_attention" or "not_retried"
                || (output.ReviewState == "completed"
                    && receipts.TryGetValue(HanhuaPhase.Fill, out var fill)
                    && fill.ReviewState != "needs_attention")))
            return parts[1] + " " + parts[0];
        return string.Join("；", parts);
    }

    public static string DescribeSuccess(HanhuaKind kind, bool catchUp, HanhuaProgressEvent? receipt)
    {
        if (receipt is not { Type: "done" })
            return "流程结束，但未收到结果回执。请打开输出核对，页面未将其标记为已写回。";

        var message = OneLine(receipt.Value.Message);
        if (!string.IsNullOrWhiteSpace(message))
            return message;

        return kind switch
        {
            HanhuaKind.Image => "图片流程结束，但脚本未报告本次填字或嵌字结果。请打开输出核对。",
            HanhuaKind.Game when catchUp => "补翻译流程结束，但脚本未报告新增译文数量。请打开词库核对。",
            HanhuaKind.Game => "游戏流程结束，但脚本未报告实际写回结果。请打开输出核对。",
            _ => "流程结束，请打开输出核对。",
        };
    }

    private static string? OneLine(string? value)
    {
        if (string.IsNullOrWhiteSpace(value)) return null;
        return value.Replace('\r', ' ').Replace('\n', ' ').Trim();
    }

    private static void AddReceiptMessage(
        ICollection<string> parts,
        IReadOnlyDictionary<HanhuaPhase, HanhuaProgressEvent> receipts,
        HanhuaPhase phase,
        string missingMessage)
    {
        if (!receipts.TryGetValue(phase, out var receipt))
        {
            parts.Add(missingMessage);
            return;
        }
        var message = OneLine(receipt.Message);
        if (string.IsNullOrWhiteSpace(message)) return;
        if (!parts.Contains(message, StringComparer.Ordinal))
            parts.Add(message);
    }
}
