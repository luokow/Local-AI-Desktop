using System.ComponentModel;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    // One action belongs to one visible notice. Replacing it must release the
    // old entry as well as its handler, even on a switch to an identical chat.
    private sealed record MissingRequest(ConversationSession Owner, TranscriptEntry? Editing, string Text);
    private MissingRequest? _missingRequest;
    private Func<Task>? _noticeAction;

    private void ClearNoticeAction()
    {
        if (_missingRequest?.Editing is { } entry) entry.PropertyChanged -= MissingEditChanged;
        _missingRequest = null;
        _noticeAction = null;
        ChatNoticeAction.Visibility = Visibility.Collapsed;
    }

    private void OfferNoticeAction(string id, string label, Func<Task> action)
    {
        AutomationProperties.SetAutomationId(ChatNoticeAction, id);
        AutomationProperties.SetName(ChatNoticeAction, label);
        ChatNoticeAction.Content = label;
        _noticeAction = action;
        ChatNoticeAction.Visibility = Visibility.Visible;
    }

    private async void ChatNoticeAction_Click(object sender, RoutedEventArgs e)
    {
        if (_disposed || _noticeAction is not { } action) return;
        SetNotice("", MutedText);
        try { await action(); }
        catch (OperationCanceledException) { }
        catch (Exception error)
        {
            if (!_disposed) SetNotice(UiLanguage.Pick("操作未完成。", "Action failed. ") + error.Message, WarningText);
        }
    }

    private void MissingEditChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (e.PropertyName is nameof(TranscriptEntry.EditText) or nameof(TranscriptEntry.IsEditing)
            or nameof(TranscriptEntry.EditQuote)) SetNotice("", MutedText);
    }

    private void OfferSkipMissing(ConversationSession owner, TranscriptEntry? editing, string text,
        IReadOnlyList<string> missing, bool otherSources)
    {
        var title = ConversationSession.ShortTitle(string.Join("、", missing), 34);
        SetNotice(UiLanguage.Pick($"未找到「{title}」。可补充线索或粘贴原文。",
            $"Couldn’t find “{title}”. Add a detail or paste the text."), WarningText);
        _missingRequest = new(owner, editing, text);
        if (editing is not null) editing.PropertyChanged += MissingEditChanged;
        OfferNoticeAction("SendWithoutReference", otherSources
            ? UiLanguage.Pick("跳过缺失项并发送", "Skip missing and send")
            : UiLanguage.Pick("不引用，直接发", "Send without quote"), async () =>
        {
            if (!ReferenceEquals(owner, _sessions.Active)) return;
            if (editing is null)
            {
                if (InputBox.Text == text) await SendAsync(skipMissing:true);
            }
            else if (editing.IsEditing && editing.EditText == text && TranscriptItems.Contains(editing))
                await RegenerateEditedAsync(editing, skipMissing:true);
        });
        // The send stops here. Save the text typed since the last session
        // switch, without turning it into a message or replacing the editor.
        if (editing is null)
        {
            CaptureActiveSession();
            PersistSessions();
        }
    }
}
