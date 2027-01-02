using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private void VideoPanel_ChatSourceRequested(object? sender, ChatReference source)
    {
        if (!OpenChatSource(source, allowSessionOnly: true))
            VideoPanel?.ShowWorkspaceNotice(UiLanguage.Pick("原会话已不可用，视频草稿保留选取时的原文。",
                "The original chat is unavailable. This video draft keeps the saved text."));
    }

    private void OpenImageChatSource(ChatReference source)
    {
        if (!OpenChatSource(source, allowSessionOnly: true))
            SetImageStatus(UiLanguage.Pick("原对话已不可用。生图记录仍保留所选文字。", "Original chat unavailable. Saved text is retained here."));
    }

    private TranscriptEntry? ChatSourceEntry(ChatReference source)
    {
        if (_sessions.Active.Id != source.SessionId) return null;
        // Resolve rejects an ambiguous turn or changed text. A saved row also
        // counts system notices that the list does not display.
        if (source.Resolve([_sessions.Active]) is not { } turn) return null;
        return TranscriptEntryAt(TranscriptPresentationPolicy.VisibleIndexOf(_sessions.Active.Transcript, turn), turn);
    }

    private bool OpenChatSource(ChatReference source, bool allowSessionOnly = false)
    {
        var owner = _sessions.Find(source.SessionId);
        if (owner is null || !_reading.Workspaces.ChatVisible) return false;
        ModeSelector.SelectedItem = ChatModeItem;
        if (SelectedWorkspace != ChatModeItem) return false;
        var choice = SessionPicker.Items.OfType<SessionPickerItem<ConversationSession>>()
            .FirstOrDefault(item => item.Session.Id == owner.Id);
        if (choice is null) return false;
        SessionPicker.SelectedItem = choice;
        if (_sessions.Active.Id != owner.Id) return false;
        if (ChatSourceEntry(source) is not { } entry)
        {
            // A media draft can still return to the conversation. An excerpt
            // in Works needs the exact row before it can highlight a range.
            if (!allowSessionOnly) return false;
            ShowBriefNotice(UiLanguage.Pick("已回到原对话，未能定位原消息。草稿保留了选取时的文字。",
                "Opened the conversation. The original message could not be located. The draft keeps the selected text."));
            InputBox.Focus(FocusState.Keyboard);
            return true;
        }
        var revision = _transcriptRevision;
        DispatcherQueue.TryEnqueue(() =>
        {
            if (_disposed || revision != _transcriptRevision || _sessions.Active.Id != owner.Id ||
                SelectedWorkspace != ChatModeItem || !TranscriptItems.Contains(entry)) return;
            TranscriptList.ScrollIntoView(entry);
        });
        InputBox.Focus(FocusState.Keyboard);
        return true;
    }

    private bool CreateImageDraftFromChat(ConversationSession owner, CreativePiece source)
    {
        if (RequiresSavedChat(owner)) return false;
        if (_disposed || !ReferenceEquals(owner, _sessions.Active) || source.Passage is null || string.IsNullOrWhiteSpace(source.Text)
            || ImageDockButton.Visibility != Visibility.Visible || !_reading.Workspaces.ImageVisible || _workspaceRecovery != null) return false;
        if (!LoadImages(out var problem))
        {
            if (problem != null) SetNotice(problem, ErrorText);
            return false;
        }
        try
        {
            var previous = _images!.ActiveId;
            var commit = DirectTransfer(source,StudioArea.Image);
            var draft = _images.FromChat(source.Passage, CreativeInput.ToDraft(owner,source.Passage,source.Text));
            SaveNewImage(draft,previous,(image,save) => commit(image.Frame,save));
            OpenImages();
            if (!ShowingImages) ShowBriefNotice(UiLanguage.Pick("草稿已保存在生图记录中。", "Draft saved in image history."));
            return true;
        }
        catch (Exception error)
        {
            SetNotice(UiLanguage.Pick("无法打开生图草稿。", "Could not open image draft. ") + error.Message, WarningText);
            return false;
        }
    }

    private bool CreateVideoDraftFromChat(ConversationSession owner, CreativePiece source)
    {
        if (RequiresSavedChat(owner)) return false;
        if (_disposed || !ReferenceEquals(owner, _sessions.Active) || source.Passage is null || string.IsNullOrWhiteSpace(source.Text)) return false;
        if (VideoModeItem.Visibility != Visibility.Visible)
        {
            ShowBriefNotice(UiLanguage.Pick("视频工作区当前已隐藏。", "The video workspace is currently hidden."));
            return false;
        }
        return AcceptVideoDraft(source, CreativeInput.ToDraft(owner,source.Passage,source.Text));
    }

    private bool AcceptVideoDraft(CreativePiece source, string draft)
    {
        EnsureVideoPanel();
        VideoPanel.CreateChatDraft(source.Passage!, draft,DirectTransfer(source,StudioArea.Video));
        ModeSelector.SelectedItem = VideoModeItem;
        RefreshVideoSessionPicker();
        VideoPanel.ShowWorkspaceNotice(UiLanguage.Pick("已新建视频草稿。确认内容后再点「生成视频」。",
            "Video draft created. Review the text before you select Generate."));
        return true;
    }

    private void DraftActions_Loaded(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { Tag: TranscriptEntry item })
            item.SetDraftAvailability(_reading.Workspaces.VideoVisible, _reading.Workspaces.ImageVisible);
    }
}
