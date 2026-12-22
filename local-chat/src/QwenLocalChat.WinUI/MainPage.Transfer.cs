using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private void VideoPanel_ChatSourceRequested(object? sender, ChatReference source)
    {
        var owner = _sessions.Find(source.SessionId);
        if (owner is null || !_reading.Workspaces.ChatVisible)
        {
            VideoPanel?.ShowWorkspaceNotice(UiLanguage.Pick("原会话已不可用，视频草稿保留选取时的原文。",
                "The original chat is unavailable. This video draft keeps the saved text."));
            return;
        }
        ModeSelector.SelectedItem = ChatModeItem;
        SessionPicker.SelectedItem = SessionPicker.Items.OfType<SessionPickerItem<ConversationSession>>()
            .FirstOrDefault(item => item.Session.Id == owner.Id);
        DispatcherQueue.TryEnqueue(() =>
        {
            if (_disposed || _sessions.Active.Id != owner.Id || SelectedWorkspace != ChatModeItem) return;
            var entry = source.TurnId is { Length: > 0 } turnId
                ? TranscriptItems.FirstOrDefault(item => item.TurnId == turnId && item.Label == source.Speaker)
                : TranscriptItems.ElementAtOrDefault(source.Row);
            if (entry is not null) TranscriptList.ScrollIntoView(entry);
        });
        InputBox.Focus(FocusState.Keyboard);
    }

    private bool CreateVideoDraftFromChat(ConversationSession owner, ChatReference source, string exactPrompt)
    {
        if (_disposed || !ReferenceEquals(owner, _sessions.Active) || string.IsNullOrWhiteSpace(exactPrompt)) return false;
        if (VideoModeItem.Visibility != Visibility.Visible)
        {
            ShowBriefNotice(UiLanguage.Pick("视频工作区当前已隐藏。", "The video workspace is currently hidden."));
            return false;
        }
        if (!IsStudio)
        {
            BringStudioForward();
            if (_studio.SettingsPanel.IsHitTestVisible || _studio.ExpandedEditorOverlay.IsHitTestVisible) return false;
            _studio.AcceptVideoDraft(source, exactPrompt);
            return true;
        }
        return AcceptVideoDraft(source, exactPrompt);
    }

    private bool AcceptVideoDraft(ChatReference source, string exactPrompt)
    {
        EnsureVideoPanel();
        VideoPanel.CreateChatDraft(source, exactPrompt);
        ModeSelector.SelectedItem = VideoModeItem;
        RefreshVideoSessionPicker();
        VideoPanel.ShowWorkspaceNotice(UiLanguage.Pick("已新建视频草稿。确认内容后再点「生成视频」。",
            "Video draft created. Review the text before you select Generate."));
        return true;
    }

    private static ChatReference? ManuscriptSource(ChatManuscript book)
        => ChatReference.Combine(book.Parts.Select(part => part.Source with { Excerpt = part.Text, Purpose = "raw" }));

    private void SendReplyToVideo_Loaded(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { Tag: TranscriptEntry item })
            item.SetVideoAvailable(_reading.Workspaces.VideoVisible);
    }
}
