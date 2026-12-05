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

    internal static double CaptionHeight => Double("WindowCaptionHeight");
    internal static double LandingColumnWidth => Double("WorkspaceLandingColumnWidth");
    internal static Thickness ComposerPadding(bool compact) =>
        (Thickness)Application.Current.Resources[compact ? "WorkspaceCompactComposerPadding" : "WorkspaceComposerPadding"];

    internal static double ComposerNaturalCardHeight(WorkspaceSurface surface, Grid composerGrid) =>
        Math.Ceiling(surface.Padding.Top + surface.Padding.Bottom
            + surface.BorderThickness.Top + surface.BorderThickness.Bottom
            + 2 * Double("WorkspaceComposerBodyMinHeight") + composerGrid.RowSpacing);
    internal static double CommandAreaHeight =>
        Application.Current.Resources["WorkspaceCommandAreaHeight"] is GridLength height
            ? height.Value
            : throw new InvalidOperationException("WorkspaceCommandAreaHeight must be a GridLength resource.");

    private static double Double(string key) =>
        Application.Current.Resources[key] is double value && value > 0
            ? value
            : throw new InvalidOperationException($"{key} must be a positive Double resource.");
}
