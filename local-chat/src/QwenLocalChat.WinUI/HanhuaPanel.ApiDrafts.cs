using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class HanhuaPanel
{
    // Only the open review owns these drafts. Do not expose raw location keys,
    // log the entered text or put it on the clipboard without a user action.
    private static string ReviewDraftText(Dictionary<ApiReviewRow, string> drafts)
        => string.Join("\n\n", drafts.Select(pair => string.Join("\n",
            pair.Key.File, pair.Key.Location, pair.Key.Source,
            UiLanguage.Pick("补译草稿", "Draft translation"), pair.Value)));

    private Task<bool> DiscardReviewDraftsAsync(Dictionary<ApiReviewRow, string> drafts)
        => WorkspaceConfirmation.AskAsync(this, "HanhuaApiDiscardDrafts",
            UiLanguage.Pick("放弃未保存的补译？", "Discard unsaved translations?"),
            UiLanguage.Pick("取消可返回编辑。放弃后将关闭本次核对。", "Cancel to keep editing. Discard closes this review.")
                + "\n\n" + ReviewDraftText(drafts), UiLanguage.Pick("放弃草稿", "Discard drafts"));

    private async Task<bool> RecoverReviewDraftsAsync(Dictionary<ApiReviewRow, string> drafts,
        string service, string? error, int? savedCount = null)
    {
        if (XamlRoot == null) return false;
        var canCheck = error is not null;
        var hint = canCheck
            ? error + "\n" + UiLanguage.Pick(
                "文件可能只写入了一部分。重新核对会检查原任务和位置，不会重发或自动保存。关闭前可复制下方草稿。",
                "Some changes may have been saved. Review checks the original job and locations without resending or saving again. You can copy the drafts below before closing.")
            : UiLanguage.Pick(
                "任务、文件或位置已有变化，草稿没有填回。请复制仍需要的文字，关闭后再核对已保存的内容。",
                "The job, files or locations changed. No drafts were reapplied. Copy any text you need, then reopen the review to check what was saved.");
        if (savedCount is int count)
            hint = UiLanguage.Pick($"本次已确认保存 {count} 条。下列 {drafts.Count} 条未确认，最后一次可能已写入，请核对。\n",
                $"Confirmed saved: {count}. The following {drafts.Count} drafts are unconfirmed; the last one may have been written. Review it.\n") + hint;
        var dialog = new ContentDialog
        {
            XamlRoot = XamlRoot, RequestedTheme = ActualTheme,
            Tag = new FloatingPanel.Purpose("HanhuaApiDraftRecovery"),
            Title = canCheck
                ? UiLanguage.Pick("未能确认保存", "Save not confirmed")
                : UiLanguage.Pick("请核对原来的草稿", "Check your original drafts"),
            Content = WorkspaceConfirmation.ReviewText(XamlRoot, hint + "\n\n" + service + "\n\n" + ReviewDraftText(drafts)),
            PrimaryButtonText = canCheck ? UiLanguage.Pick("重新核对", "Review again") : "",
            CloseButtonText = UiLanguage.Pick("关闭并放弃草稿", "Close and discard drafts"),
            DefaultButton = ContentDialogButton.None,
        };
        AutomationProperties.SetAutomationId(dialog, "HanhuaApiDraftRecovery");
        var closedExplicitly = false;
        dialog.CloseButtonClick += (_, _) => closedExplicitly = true;
        while (XamlRoot != null)
        {
            if (await dialog.ShowAsync() == ContentDialogResult.Primary) return canCheck;
            if (closedExplicitly || XamlRoot == null || await DiscardReviewDraftsAsync(drafts)) return false;
        }
        return false;
    }
}
