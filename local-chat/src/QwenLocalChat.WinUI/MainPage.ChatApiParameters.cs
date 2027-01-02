using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private sealed record ApiHistoryApproval(string OldScope, string NewScope,
        IReadOnlyList<ChatMessage> History, IReadOnlySet<string>? Edits, int Rounds);

    private void AddApiParameterCandidateChip()
    {
        var owner = _sessions.Active;
        if (SelectedChatApi is not { } profile || !_parameterHistoryCandidates.TryGetValue(owner.Id, out var candidate)
            || candidate.NewScope != profile.ScopeId || ValidApiHistoryApproval(owner, profile, out _)
            || ChatApiHistory.Build(owner.History, candidate.OldScope, "", _shared.Settings.MaxHistoryRounds,
                ChatApiHistory.CaptureEdits(owner)).Count <= 1) return;
        var chip = MaterialAction(UiLanguage.Pick("可接续参数变更前问答  核对", "Review previous-parameter exchanges"), "ApiParameterCandidateChip");
        chip.Click += ApiReviewPreviousParameters_Click;
        ChatAttachmentsHost.Items.Add(chip);
    }

    private bool ValidApiHistoryApproval(ConversationSession owner, ChatApiProfile profile, out ApiHistoryApproval approval)
    {
        if (_parameterHistoryApprovals.TryGetValue(owner.Id, out var current))
        {
            var edits = ChatApiHistory.CaptureEdits(owner);
            if (current.NewScope == profile.ScopeId && owner.History.SequenceEqual(current.History)
                && (edits is null) == (current.Edits is null)
                && (edits is null || edits.SetEquals(current.Edits!)))
            {
                approval = current;
                return true;
            }
            _parameterHistoryApprovals.Remove(owner.Id);
        }
        approval = null!;
        return false;
    }

    private async void ApiReviewPreviousParameters_Click(object sender, RoutedEventArgs args)
    {
        var owner = _sessions.Active;
        if (SelectedChatApi is not { } profile || !_parameterHistoryCandidates.TryGetValue(owner.Id, out var candidate)
            || candidate.NewScope != profile.ScopeId) return;
        var history = owner.History.ToArray();
        var edits = ChatApiHistory.CaptureEdits(owner);
        var rounds = _shared.Settings.MaxHistoryRounds;
        var rows = ChatApiHistory.Build(history, candidate.OldScope, "", rounds, edits);
        if (rows.Count <= 1)
        {
            SetNotice(UiLanguage.Pick("旧参数下没有可安全接续的完整问答。", "No eligible complete exchanges are available under the previous parameters."), WarningText);
            return;
        }
        var panel = new StackPanel { Spacing = 8 };
        panel.Children.Add(ChatNote(UiLanguage.Pick($"仅下一次纯文字提问接续到 {CurrentApiLabel(profile)}；以下为将发送的旧问答。", $"Only the next plain-text question will continue on {CurrentApiLabel(profile)} using the exchanges below.")));
        for (var i = 0; i < rows.Count - 1; i++)
        {
            var field = ChatField("ApiPreviousParameterRow" + i, rows[i].Role == "user" ? UiLanguage.Pick("提问", "Question") : UiLanguage.Pick("回答", "Answer"), rows[i].Content, multiline: true);
            field.IsReadOnly = true;
            field.MaxHeight = 150;
            panel.Children.Add(field);
        }
        var dialog = ChatDialog(UiLanguage.Pick("核对旧参数下的问答", "Review previous-parameter exchanges"), panel,
            UiLanguage.Pick("下次接续", "Continue next time"));
        if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
        var latestEdits = ChatApiHistory.CaptureEdits(owner);
        if (_disposed || !ReferenceEquals(owner, _sessions.Active) || SelectedChatApi != profile
            || !_parameterHistoryCandidates.TryGetValue(owner.Id, out var still) || still != candidate
            || !owner.History.SequenceEqual(history) || (latestEdits is null) != (edits is null)
            || latestEdits is not null && !latestEdits.SetEquals(edits!))
        {
            SetNotice(UiLanguage.Pick("上文或连接已变化，请重新核对。", "The history or connection changed. Review it again."), WarningText);
            return;
        }
        _skipMemoryOnce.Remove(owner.Id);
        _parameterHistoryApprovals[owner.Id] = new(candidate.OldScope, candidate.NewScope, history, edits, rounds);
        RebuildChatAttachmentChips();
    }
}
