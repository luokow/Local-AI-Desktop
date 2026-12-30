using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;

namespace QwenLocalChat_WinUI;

internal static class WorkspaceConfirmation
{
    // No operation on Esc, dismissal, or the default Enter key. Callers check
    // that the same object is still selected after the asynchronous decision.
    internal static async Task<bool> AskAsync(FrameworkElement owner, string id, string title, string detail, string action)
    {
        if (owner.XamlRoot is null) return false;
        var dialog = new ContentDialog
        {
            XamlRoot = owner.XamlRoot,
            RequestedTheme = owner.ActualTheme,
            Tag = new FloatingPanel.Purpose(id),
            Title = title,
            Content = new ScrollViewer
            {
                Style = (Style)Application.Current.Resources["FormScrollViewerStyle"],
                MaxHeight = Math.Clamp(owner.XamlRoot.Size.Height - 230, 130, 490),
                HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
                Content = new TextBlock { Text = detail, TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true },
            },
            PrimaryButtonText = action,
            CloseButtonText = UiLanguage.Pick("取消", "Cancel"),
            DefaultButton = ContentDialogButton.Close,
        };
        AutomationProperties.SetAutomationId(dialog, id);
        return await dialog.ShowAsync() == ContentDialogResult.Primary;
    }
}
