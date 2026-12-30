using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace QwenLocalChat_WinUI;

/// <summary>
/// Resolves the layout dimensions that are shared by the window chrome and all
/// three workspaces.  The XAML resources are the source of truth, so a page
/// cannot quietly keep an older numeric copy in its code-behind.
/// </summary>
internal static class WorkspaceLayoutMetrics
{
    // The empty-state canvas above a composer keeps room for its status and resize
    // affordance.  It is shared so a large synchronized card never covers a page's
    // heading, drag handle, or command strip.
    internal const double MinimumLandingContentHeight = 80;
    internal const double MinimumLandingTailHeight = 52;

    // At this card width, the English labels plus the native mode/overflow
    // controls no longer fit beside the primary button. Use the actual card,
    // since the navigation rail and the landing column vary independently.
    private static double ExtraLabelWidth =>
        Math.Max(0, ((ReadingTypography)Application.Current.Resources["ReadingTypeScale"]).UiFontSize - 14);

    // A short stacked workbench must leave a frame or a line of source above
    // the inspector. Extra UI size grows the two title and four label rows.
    internal static bool CompactStudioCaptions(double height) =>
        height < 510 + 12 * ExtraLabelWidth;

    internal static bool NeedsShortComposerLabels(double cardWidth) =>
        UiLanguage.IsEnglish && cardWidth > 0 && cardWidth < 440 + 14 * ExtraLabelWidth;

    // 168 for the two compact selectors, 12 between columns, 32 for More,
    // 6 between actions, 96 for the primary button, 34 for padding and borders.
    // Reserve room for the compact action labels as the UI type grows. Height
    // budgeting and the actual rows must always use the same breakpoint.
    internal static bool StackComposerActions(double width) =>
        width > 0 && width < 348 + 9 * ExtraLabelWidth;

    internal static void ArrangeComposerActions(double width, Grid row, FrameworkElement tools, FrameworkElement submit, bool separateSubmit = false)
    {
        bool stack = separateSubmit || StackComposerActions(width);
        int toolsRow = Grid.GetRow(tools);
        int targetRow = stack ? toolsRow + 1 : toolsRow;
        if (Grid.GetRow(submit) == targetRow) return;
        if (stack) row.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        Grid.SetRow(submit, targetRow);
        Grid.SetColumnSpan(tools, stack ? 2 : 1);
        tools.MinHeight = stack ? Double("WorkspaceComposerBodyMinHeight") : 0;
        if (!stack) row.RowDefinitions.RemoveAt(toolsRow + 1);
    }

    // The native combo may cache a selected string when sizing down. Give it
    // a live label while retaining the original accessible option name.
    internal static TextBlock OptionText(ComboBoxItem item, string name)
    {
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(item, name);
        ToolTipService.SetToolTip(item, name);
        var label = new TextBlock { Text = name, TextTrimming = TextTrimming.CharacterEllipsis };
        item.Content = label;
        return label;
    }

    internal static double CaptionHeight => Double("WindowCaptionHeight");
    internal static double SessionCommandGap => Double("SessionCommandGap");
    internal static double LandingColumnPreferredWidth => Double("WorkspaceLandingColumnPreferredWidth");
    internal static double LandingColumnMaximumWidth => Double("WorkspaceLandingColumnMaximumWidth");

    // Keep a broad preview at intermediate widths, and give long controls
    // more room once there is space for both panels.
    internal static double InspectorWidth(double availableWidth) =>
        Double(availableWidth >= 1180 ? "WorkspaceWideInspectorWidth" : "WorkspaceInspectorWidth");
    internal static double InspectorGap(double availableWidth) => availableWidth >= 1180 ? 20 : 14;

    internal static double LandingColumnWidth(double availableWidth)
    {
        if (availableWidth <= 0) return LandingColumnMaximumWidth;
        if (availableWidth <= LandingColumnPreferredWidth) return availableWidth;

        // Preserve the familiar compact column through ordinary window sizes.  Extra
        // width is shared evenly with the surroundings before reaching the wide cap.
        var expanded = Math.Max(LandingColumnPreferredWidth,
            availableWidth - 2 * Double("WorkspaceLandingWideInset"));
        return Math.Min(LandingColumnMaximumWidth, expanded);
    }
    internal static Thickness ComposerPadding(bool compact) =>
        (Thickness)Application.Current.Resources[compact ? "WorkspaceCompactComposerPadding" : "WorkspaceComposerPadding"];

    internal static double ComposerNaturalCardHeight(
        WorkspaceSurface surface, Grid composerGrid, double? columnWidth = null) =>
        Math.Ceiling(surface.Padding.Top + surface.Padding.Bottom
            + surface.BorderThickness.Top + surface.BorderThickness.Bottom
            + 2 * Double("WorkspaceComposerBodyMinHeight") + composerGrid.RowSpacing
            + (StackComposerActions(columnWidth ?? surface.ActualWidth) ? Double("WorkspaceComposerBodyMinHeight") + composerGrid.RowSpacing : 0));
    internal static double CommandAreaHeight =>
        Application.Current.Resources["WorkspaceCommandAreaHeight"] is GridLength height
            ? height.Value
            : throw new InvalidOperationException("WorkspaceCommandAreaHeight must be a GridLength resource.");

    private static double Double(string key) =>
        Application.Current.Resources[key] is double value && value > 0
            ? value
            : throw new InvalidOperationException($"{key} must be a positive Double resource.");
}
