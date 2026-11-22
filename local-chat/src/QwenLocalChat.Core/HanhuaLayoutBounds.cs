namespace QwenLocalChat.Core;

/// <summary>Pixel-height bounds for the translation composer without any WinUI dependencies.</summary>
public readonly record struct HanhuaComposerRowBounds(
    double Minimum,
    double Maximum);

public static class HanhuaLayoutBounds
{
    public const double MinimumComposerRowHeight = 168;
    public const double NormalMinimumLogViewportHeight = 120;
    // The log header contains the title or empty-state line and its wrapping control.
    public const double CompactMinimumLogViewportHeight = 32;
    public const double MinimumUsefulDragRange = 24;

    public static HanhuaComposerRowBounds Calculate(double rootHeight, double fixedOutsideComposerHeight)
    {
        rootHeight = Math.Max(0, rootHeight);
        fixedOutsideComposerHeight = Math.Max(0, fixedOutsideComposerHeight);

        var ratioMinimum = rootHeight * ReadingLayoutPreferences.MinimumManualInputRatio;
        var ratioMaximum = rootHeight * ReadingLayoutPreferences.MaximumManualInputRatio;
        var composerMinimum = Math.Max(MinimumComposerRowHeight, ratioMinimum);

        var normalMaximum = Math.Min(
            Math.Max(0, rootHeight - fixedOutsideComposerHeight - NormalMinimumLogViewportHeight),
            ratioMaximum);
        if (normalMaximum >= composerMinimum + MinimumUsefulDragRange)
            return new(composerMinimum, normalMaximum);

        var compactMaximum = Math.Min(
            Math.Max(0, rootHeight - fixedOutsideComposerHeight - CompactMinimumLogViewportHeight),
            ratioMaximum);
        if (compactMaximum >= composerMinimum)
            return new(composerMinimum, compactMaximum);

        // At an extremely small height, preserve every visible pixel for the task card.
        // Applying the persisted ratio at the same height resolves to this constrained row.
        var constrained = Math.Clamp(
            Math.Max(0, rootHeight - fixedOutsideComposerHeight),
            0,
            ratioMaximum);
        return new(constrained, constrained);
    }
}
