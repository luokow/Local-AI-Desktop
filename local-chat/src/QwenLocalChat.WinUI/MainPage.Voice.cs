using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private ContentDialog? _voiceDialog;
    private PassageReader? _voiceReader;
    private ChatVoiceDraft? _voiceUndo;
    private (int Start, int Length) _voiceCaret;

    private bool VoiceTarget(ConversationSession owner) =>
        !_disposed && IsLoaded && CurrentWorkspaceKey == "chat" && _sessions.Sessions.Count > 0 &&
        ReferenceEquals(_sessions.Active, owner) && !ExpandedEditorOverlay.IsHitTestVisible &&
        !ClosePromptOverlay.IsHitTestVisible && !SettingsPanel.IsHitTestVisible;

    private void LeaveVoiceEditor()
    {
        _voiceUndo = null;
        _voiceReader?.Stop();
        if (!_disposed) _voiceDialog?.Hide();
    }

    private void ConnectVoiceCommands(MenuFlyout menu)
    {
        var dictate = Identify(new MenuFlyoutItem(), "VoiceDictate");
        var undo = Identify(new MenuFlyoutItem { Text = UiLanguage.Pick("撤回上次口述", "Undo last dictation") }, "VoiceUndo");
        var listen = Identify(new MenuFlyoutItem(), "VoiceReadInput");
        ChatVoiceGroup.Items.Add(dictate);
        ChatVoiceGroup.Items.Add(undo);
        ChatVoiceGroup.Items.Add(listen);
        // An up-arrow preview has its own, hidden unsent draft. Appending to the
        // displayed history item would implicitly discard the unsent text.
        bool Previewing() => _chatBrowse?.IsPreview(_sessions.Active.Id, InputBox.Text) == true;
        menu.Opening += (_, _) =>
        {
            var owner = _sessions.Active;
            dictate.IsEnabled = VoiceTarget(owner) && !Previewing();
            dictate.Text = Previewing()
                ? UiLanguage.Pick("返回未发稿后可口述", "Return to your draft to dictate")
                : UiLanguage.Pick("口述草稿…", "Dictate a draft…");
            undo.Visibility = _voiceUndo?.CanUndo(owner, InputBox.Text) == true ? Visibility.Visible : Visibility.Collapsed;
            listen.IsEnabled = VoiceTarget(owner) && !string.IsNullOrWhiteSpace(InputBox.SelectedText);
            listen.Text = listen.IsEnabled ? UiLanguage.Pick("朗读输入选段…", "Read input selection…")
                : UiLanguage.Pick("选中输入文字后可朗读", "Select input text to read aloud");
        };
        InputBox.TextChanging += (box, _) =>
        {
            if (_voiceUndo != null && !_voiceUndo.CanUndo(_sessions.Active, box.Text)) _voiceUndo = null;
        };
        dictate.Click += async (_, _) =>
        {
            if (!Previewing()) await DictateDraftAsync(_sessions.Active);
        };
        undo.Click += (_, _) =>
        {
            var owner = _sessions.Active;
            if (!VoiceTarget(owner) || Previewing() || _voiceUndo?.Undo(owner, InputBox.Text) is not { } previous) return;
            _voiceUndo = null;
            InputBox.Text = previous;
            RestoreVoiceCaret(_voiceCaret);
            ShowBriefNotice(UiLanguage.Pick("已撤回口述。", "Dictation undone."));
        };
        listen.Click += async (_, _) =>
        {
            var owner = _sessions.Active;
            var text = InputBox.Text;
            var caret = (InputBox.SelectionStart, InputBox.SelectionLength);
            await PreviewVoiceAsync(owner, InputBox.SelectedText, () => InputBox.Text == text);
            if (VoiceTarget(owner) && InputBox.Text == text) RestoreVoiceCaret(caret);
        };
    }

    private void RestoreVoiceCaret((int Start, int Length) caret)
    {
        InputBox.Focus(FocusState.Programmatic);
        var start = Math.Min(caret.Start, InputBox.Text.Length);
        InputBox.Select(start, Math.Min(caret.Length, InputBox.Text.Length - start));
    }

    private async Task DictateDraftAsync(ConversationSession owner)
    {
        if (_voiceDialog != null || !VoiceTarget(owner)) return;
        var before = InputBox.Text;
        var caret = (InputBox.SelectionStart, InputBox.SelectionLength);
        var draft = new ChatVoiceDraft(owner, before);
        var panel = new StackPanel { Spacing = 8 };
        panel.Children.Add(ChatNote(UiLanguage.Pick(
            "可直接打字。Windows 听写会把语音发给微软在线识别，需要联网和麦克风权限。敏感内容请手输。",
            "You can type here. Windows voice typing sends speech to Microsoft for online recognition and needs internet and microphone access. Type sensitive text manually.")));
        panel.Children.Add(ChatNote(UiLanguage.Pick(
            "选用听写时，点下方草稿框，按 Win + H 即开始收音。说完先点系统听写栏的麦克风停止，再校对。语言或设备不可用时可继续打字。",
            "For voice typing, click the draft box and press Win + H to start listening. Stop with the microphone on the Windows toolbar before reviewing. If the language or device is unavailable, keep typing.")));
        var buffer = ChatField("VoiceBuffer", UiLanguage.Pick("口述草稿", "Dictated draft"), "", multiline: true);
        buffer.FontSize = InputBox.FontSize;
        buffer.MinHeight = 96;
        buffer.PlaceholderText = UiLanguage.Pick("可修改，回车换行", "Edit here. Enter adds a line.");
        buffer.IsSpellCheckEnabled = false;
        buffer.IsTextPredictionEnabled = false;
        panel.Children.Add(buffer);
        panel.Children.Add(ChatNote(UiLanguage.Pick(
            "确认后追加到本对话输入框末尾，不发送。改动输入或切稿前，可在“更多”撤回上次口述。取消会舍弃本框内容。",
            "Append to the end of this chat’s input without sending. Undo in More before editing or switching drafts. Cancel discards this box.")));
        var conflict = Identify(ChatNote(""), "VoiceDraftConflict");
        conflict.Visibility = Visibility.Collapsed;
        panel.Children.Add(conflict);
        var dialog = ChatDialog(UiLanguage.Pick("口述草稿", "Dictate a draft"), panel, UiLanguage.Pick("追加到输入框", "Append"));
        _voiceDialog = dialog;
        dialog.IsPrimaryButtonEnabled = false;
        dialog.Opened += (_, _) => buffer.Focus(FocusState.Programmatic);
        buffer.TextChanged += (_, _) => dialog.IsPrimaryButtonEnabled = !string.IsNullOrWhiteSpace(buffer.Text);
        bool Current() => VoiceTarget(owner) && InputBox.Text == before &&
            _chatBrowse?.IsPreview(owner.Id, before) != true;
        string confirmed = "";
        dialog.PrimaryButtonClick += (_, args) =>
        {
            if (!Current())
            {
                args.Cancel = true;
                conflict.Text = UiLanguage.Pick("原输入已变化，未追加。请先保留这段文字，再返回核对。",
                    "The original input changed. Nothing was appended. Keep this text before going back.");
                conflict.Visibility = Visibility.Visible;
                conflict.StartBringIntoView();
                return;
            }
            confirmed = buffer.Text;
        };
        try
        {
            var result = await dialog.ShowAsync();
            if (!Current()) return;
            if (result != ContentDialogResult.Primary || draft.Append(_sessions.Active, InputBox.Text, confirmed) is not { } next)
            {
                RestoreVoiceCaret(caret);
                return;
            }
            // Use the same edit and draft-save route as typing, including temporary sessions.
            InputBox.Text = next;
            _voiceCaret = caret;
            _voiceUndo = draft;
            RestoreVoiceCaret((next.Length, 0));
            ShowBriefNotice(UiLanguage.Pick("已追加，未发送。可从“更多”撤回。", "Appended, not sent. Undo in More."));
        }
        catch (Exception)
        {
            if (VoiceTarget(owner)) ShowBriefNotice(UiLanguage.Pick("口述框不可用，请直接在输入框编辑。", "Draft box unavailable. Edit in the chat input."));
        }
        finally { _voiceDialog = null; }
    }

    private async void ReadVoiceSelection_Click(object sender, RoutedEventArgs args)
    {
        if (_passage is not { } p || !PassageIsCurrent(p) || p.Block.SelectedText != p.Excerpt) return;
        HidePassageAction();
        await PreviewVoiceAsync(p.Owner, p.Excerpt, () => PassageIsCurrent(p));
    }
}
