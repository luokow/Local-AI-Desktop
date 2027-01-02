using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static string TemporaryTitle => UiLanguage.Pick("临时对话", "Temporary chat");

    private void AddTemporaryChip()
    {
        if (!_sessions.Active.IsTemporary) return;
        var chip = MaterialAction(UiLanguage.Pick("临时对话  未保存", "Temporary  Not saved"), "TemporaryChatChip");
        chip.Click += TemporaryChat_Click;
        ChatAttachmentsHost.Items.Add(chip);
    }

    private bool RequiresSavedChat(ConversationSession owner)
    {
        if (!owner.IsTemporary) return false;
        SetNotice(UiLanguage.Pick("请先点「临时对话」并确认转存，再把内容用于其他稿件。",
            "Select Temporary chat and confirm saving before using this material in another draft."), WarningText);
        return true;
    }

    private async void TemporaryChat_Click(object sender, RoutedEventArgs e)
    {
        if (_restoreSessions is { IsCompleted: false }) await _restoreSessions;
        if (_disposed || SelectedWorkspace != ChatModeItem) return;
        var owner = _sessions.Active;
        var active = owner.IsTemporary;
        var resume = !active && _sessions.Temporary != null;
        bool Current() => !_disposed && SelectedWorkspace == ChatModeItem && ReferenceEquals(owner, _sessions.Active);
        if (!resume)
        {
            var body = new StackPanel { Spacing = 12 };
            body.Children.Add(ChatNote(UiLanguage.Pick(
                "本窗口关闭后丢弃。问题、回复、未发草稿和附件路径不进入本应用的历史、最近输入或聊天日志。临时对话的发送不记本机 API 用量。不读写自动记忆，不套用项目或通用约定。切换会话后可从「更多」回来。",
                "Discarded when this window closes. Questions, replies, drafts and attachment paths stay out of app history, recent input and chat logs. Temporary chat messages leave no local API usage record. Automatic memory and shared rules are off. Return from More after switching chats.")));
            body.Children.Add(ChatNote(UiLanguage.Pick(
                "原附件、手动另存的文件和剪贴板不受影响。所选模型或 API 仍会处理请求，服务方可能留存内容。",
                "Originals, manual exports and clipboard copies remain. The selected model or API still processes requests and may retain content.")));
            if (active) body.Children.Add(ChatNote(UiLanguage.Pick(
                "转存会保存本次对话、草稿、附件引用和连接选择。之后按普通设置处理，不补写以前的日志、用量或记忆。",
                "Saving keeps this conversation, drafts, file references and connection choice. Normal settings apply from then on. Earlier logs, usage and memory are not backfilled.")));
            var dialog = Identify(ChatDialog(TemporaryTitle, body,
                active ? UiLanguage.Pick("转存为普通对话", "Save as regular chat") : UiLanguage.Pick("开始临时对话", "Start temporary chat"),
                active ? UiLanguage.Pick("丢弃", "Discard") : null), "TemporaryChatDecision");
            if (active && ChatHasPendingTurn(owner.Id))
            {
                body.Children.Add(ChatNote(UiLanguage.Pick("请先停止或等回复结束。", "Stop or wait for the reply first.")));
                dialog.IsPrimaryButtonEnabled = dialog.IsSecondaryButtonEnabled = false;
            }
            var result = await dialog.ShowAsync();
            if (!Current() || result == ContentDialogResult.None) return;
            if (active)
            {
                if (ChatHasPendingTurn(owner.Id)) return;
                if (result == ContentDialogResult.Primary)
                {
                    CaptureIntoSession(owner);
                    if (!_sessions.SaveTemporary(owner, true, PersistSessions))
                    {
                        SetNotice(UiLanguage.Pick("未能转存，仍是临时对话。", "Save failed. This chat is still temporary."), WarningText);
                        return;
                    }
                    RebuildChatAttachmentChips();
                    RefreshSessionPicker();
                    RefreshComposerBusyState();
                    ShowBriefNotice(UiLanguage.Pick("已转存为普通对话。", "Saved as a regular chat."));
                    return;
                }
                if (!await WorkspaceConfirmation.AskAsync(this, "ConfirmDiscardTemporary",
                    UiLanguage.Pick("丢弃临时对话？", "Discard temporary chat?"),
                    UiLanguage.Pick("本次内容和草稿无法找回。", "This conversation and draft cannot be recovered."),
                    UiLanguage.Pick("丢弃", "Discard")) || !Current() || ChatHasPendingTurn(owner.Id)
                    || !_sessions.DiscardTemporary(owner)) return;
                _activityClips.Remove(owner.Id);
                _failedChatGenerations.Remove(owner.Id);
                _parameterHistoryCandidates.Remove(owner.Id);
                _parameterHistoryApprovals.Remove(owner.Id);
                _skipMemoryOnce.Remove(owner.Id);
                _skipInstructionOnce.Remove(owner.Id);
            }
        }
        if (!active) _sessions.OpenTemporary(CaptureIntoSession);
        SetNotice("", MutedText);
        ApplySessionToUi(_sessions.Active, restoreDraft: true);
        PersistSessions();
        RefreshSessionPicker();
        RefreshComposerBusyState();
        InputBox.Focus(FocusState.Keyboard);
    }
}
