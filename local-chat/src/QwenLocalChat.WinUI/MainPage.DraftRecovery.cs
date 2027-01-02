using System.IO;
using System.Linq;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private DispatcherQueueTimer? _chatDraftTimer;
    private long? _chatSaveWarningVersion;

    private void ScheduleChatDraftSave(bool retry = false)
    {
        if (_disposed || _shared.SessionStore is null) return;
        if (_chatDraftTimer is null)
        {
            _chatDraftTimer = DispatcherQueue.CreateTimer();
            _chatDraftTimer.IsRepeating = false;
            _chatDraftTimer.Interval = TimeSpan.FromSeconds(1);
            _chatDraftTimer.Tick += SaveChatDraftOnTick;
        }

        // Continuous input must not postpone the first checkpoint indefinitely.
        if (retry) _chatDraftTimer.Stop();
        if (!_chatDraftTimer.IsRunning) _chatDraftTimer.Start();
    }

    private void SaveChatDraftOnTick(DispatcherQueueTimer sender, object args)
    {
        if (_disposed || _shared.SessionStore is null || _sessions.Sessions.Count == 0) return;
        // Switching already captured the old owner. Never carry text across a switch.
        var owner = _sessions.Active;
        var text = ChatDraftText(owner);
        // Applying a saved multiline draft can itself raise TextChanged with CR line breaks.
        var changed = owner.DraftInput != text && owner.DraftInput.ReplaceLineEndings("\r") != text;
        if (changed) CaptureComposerDraft(owner, text);
        else if (_chatSaveWarningVersion is null) return;

        // A failed write already updated the in-memory draft. Retry once even
        // if it still matches the editor, then wait for a new edit or save.
        if (!PersistSessions() && changed) ScheduleChatDraftSave(retry: true);
    }

    private void RefreshDraftRecoverySurface()
    {
        // This can be reached while workspace restore is still rebuilding the
        // page. The workspace itself is created and bootstrapped before XAML,
        // but the named controls are not available until then.
        if (ChatDraftRecoverySurface is null
            || ChatDraftRecoveryPreview is null
            || ChatDraftRecoveryDetails is null
            || ChatDraftRecoveryButton is null) return;
        var recovery = _sessions.Active.PendingRecoveries.LastOrDefault(item => item.HasContent);
        if (recovery is null)
        {
            ChatDraftRecoverySurface.Visibility = Visibility.Collapsed;
            return;
        }

        var action = recovery.ChapterSource != null ? UiLanguage.Pick("取回选段要求", "Recover request") : recovery.IsFailedSubmission
            ? UiLanguage.Pick("取回原提问", "Restore original prompt")
            : UiLanguage.Pick("切回草稿", "Switch back to draft");
        var preview = ConversationSession.ShortTitle(recovery.Input);
        ChatDraftRecoveryPreview.Text = string.IsNullOrWhiteSpace(preview) ? action : preview;
        var files = recovery.AttachmentPaths.Where(path => !string.IsNullOrWhiteSpace(path))
            .Select(Path.GetFileName).Where(name => !string.IsNullOrWhiteSpace(name)).ToList();
        ChatDraftRecoveryDetails.Text = recovery.ChapterSource != null
            ? UiLanguage.Pick("请重新选段并核对，当前草稿不变", "Select the text again. Your draft stays intact.") : files.Count == 0
            ? UiLanguage.Pick("取回后仍可切回当前草稿", "The current draft can be restored again")
            : string.Join(" · ", files);
        AutomationProperties.SetName(ChatDraftRecoverySurface,
            UiLanguage.Pick("可取回的聊天草稿", "Saved chat draft"));
        ChatDraftRecoveryButton.Content = action;
        AutomationProperties.SetName(ChatDraftRecoveryButton, action + "：" + ChatDraftRecoveryPreview.Text);
        ChatDraftRecoverySurface.Visibility = Visibility.Visible;
    }

    private async void ChatDraftRecoveryButton_Click(object sender, RoutedEventArgs e)
    {
        var recovery = _sessions.Active.PendingRecoveries.LastOrDefault(item => item.HasContent);
        if (recovery is not null) await RestorePendingSubmissionAsync(recovery);
    }

    private async Task RestorePendingSubmissionAsync(ConversationDraftRecovery recovery)
    {
        CaptureActiveSession();
        var session = _sessions.Active;
        if (recovery.ChapterSource != null)
        {
            await RecoverChapterRequestAsync(session, recovery);
            return;
        }
        if (!session.TryRestorePendingSubmission(recovery, out var exchangedDraft, out var restoredFailedSubmission))
        {
            RefreshDraftRecoverySurface();
            return;
        }

        // Restoring a saved submission can keep the same visible text but change its attachments.
        _chatBrowse = null;
        InputBox.Text = session.DraftInput;
        _attachmentPaths.Clear();
        _attachmentPaths.AddRange(session.DraftAttachmentPaths);
        ClearAttachmentNotice();
        RebuildChatAttachmentChips();
        var saved = PersistSessions();
        RefreshSessionPicker();
        RefreshDraftRecoverySurface();
        InputBox.Focus(FocusState.Programmatic);
        InputBox.SelectionStart = InputBox.Text.Length;
        if (!saved)
        {
            ScheduleChatDraftSave(retry: true);
            return;
        }
        SetNotice(restoredFailedSubmission
            ? exchangedDraft
                ? UiLanguage.Pick("已取回失败的提交；原来的草稿已保留，可再次切回。", "The failed submission was restored; the previous draft was kept and can be switched back to.")
                : UiLanguage.Pick("已取回失败的提交。", "The failed submission was restored.")
            : UiLanguage.Pick("已切回上一份草稿。", "Switched back to the previous draft."), MutedText);
    }
}
