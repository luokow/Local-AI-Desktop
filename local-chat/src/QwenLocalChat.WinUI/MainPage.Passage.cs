using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Documents;
using Microsoft.UI.Xaml.Input;
using QwenLocalChat.Core;
using Windows.Foundation;
using Windows.System;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private sealed record ActivePassage(ConversationSession Owner, TranscriptEntry Entry,
        MarkdownPresenter Presenter, RichTextBlock Block, string Original, string Excerpt);
    private ActivePassage? _passage;
    private bool _passageCompact;

    private void TranscriptMarkdown_Loaded(object sender, RoutedEventArgs e)
    {
        var presenter = (MarkdownPresenter)sender;
        presenter.PassageChanged += PassageChanged;
        presenter.KeyDown += PassageKeyDown;
    }

    private void TranscriptMarkdown_Unloaded(object sender, RoutedEventArgs e)
    {
        var presenter = (MarkdownPresenter)sender;
        presenter.PassageChanged -= PassageChanged;
        presenter.KeyDown -= PassageKeyDown;
        if (_passage?.Presenter == presenter) HidePassageAction();
    }

    private void PassageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && ReferenceEquals(_passage?.Presenter, sender))
            HidePassageAction();
    }

    private void HidePassageAction()
    {
        _passage = null;
        PassageActions.Visibility = Visibility.Collapsed;
    }

    private void PassageChanged(MarkdownPresenter presenter, RichTextBlock block)
    {
        if (_disposed || presenter.DataContext is not TranscriptEntry entry) return;
        if (entry.SelectedExcerpt is not { } selection || entry.IsStreaming || entry.IsEditing ||
            !TranscriptPresentationPolicy.CanCopy(entry.Label))
        {
            if (_passage?.Block == block) HidePassageAction();
            return;
        }
        _passage = new(_sessions.Active,entry,presenter,block,entry.Text,selection);
        ReviseSelectedTextButton.Visibility = CanRevise(_sessions.Active, entry) ? Visibility.Visible : Visibility.Collapsed;
        SendSelectedTextToVideoButton.Visibility = VideoModeItem.Visibility == Visibility.Visible ? Visibility.Visible : Visibility.Collapsed;
        SendSelectedTextToImageButton.Visibility = ImageDockButton.Visibility;
        SetPassageActionLabels(compact: false);
        PositionPassageAction();
    }

    private void SetPassageActionLabels(bool compact)
    {
        _passageCompact = compact;
        void Set(Button button, string value)
        {
            button.Content = value;
            AutomationProperties.SetName(button, value);
        }
        var parts = (_sessions.Active.Manuscript?.Parts.Count ?? 0);
        Set(ReviseSelectedTextButton, compact ? UiLanguage.Pick("修改", "Edit") : UiLanguage.Pick("修改选段", "Edit selection"));
        Set(QuoteSelectedTextButton, compact ? UiLanguage.Pick("引用", "Quote") : UiLanguage.Pick("引用到新对话", "Quote in new chat"));
        Set(ConfirmSelectedTextButton, compact ? UiLanguage.Pick("设为要求", "Requirement") : UiLanguage.Pick("设为写作要求", "Set writing requirement"));
        Set(AddSelectedTextToManuscriptButton, compact
            ? parts == 0 ? UiLanguage.Pick("加稿", "Add draft") : UiLanguage.Pick($"加稿 {parts}", $"Add draft ({parts})")
            : parts == 0 ? UiLanguage.Pick("加入当前稿", "Add to draft") : UiLanguage.Pick($"加入当前稿（{parts} 段）", $"Add to draft ({parts})"));
        Set(StudioPassage, UiLanguage.Pick("作品与翻译","Works & translation"));
        Set(SendSelectedTextToVideoButton, compact ? UiLanguage.Pick("起视频稿", "Video draft") : UiLanguage.Pick("用这段起视频草稿", "Start video draft from this"));
        Set(SendSelectedTextToImageButton, compact ? UiLanguage.Pick("生图草稿", "Image draft") : UiLanguage.Pick("转为生图草稿", "Start image draft"));
    }

    private void QuoteSelectedText_SizeChanged(object sender, SizeChangedEventArgs e) => PositionPassageAction();

    // Project the two text positions into the *visible* transcript. The action
    // is a sibling of the list so it never changes wrapping or scroll offsets.
    private void PositionPassageAction()
    {
        if (_passage is not { } p || _disposed) return;
        if (!p.Block.IsLoaded || !ReferenceEquals(p.Entry,p.Presenter.DataContext)
            || p.Entry.Text != p.Original || !ReferenceEquals(p.Owner,_sessions.Active))
        {
            HidePassageAction();
            return;
        }
        var width = TranscriptList.ActualWidth;
        var height = TranscriptList.ActualHeight;
        var transform = p.Block.TransformToVisual(TranscriptList);
        var start = p.Block.SelectionStart.GetCharacterRect(LogicalDirection.Forward);
        var end = p.Block.SelectionEnd.GetCharacterRect(LogicalDirection.Backward);
        var first = transform.TransformPoint(new Point(start.X, start.Y));
        var last = transform.TransformPoint(new Point(end.X, end.Y + end.Height));
        if (first.Y >= height || last.Y <= 0)
        {
            PassageActions.Visibility = Visibility.Collapsed;
            return;
        }
        var compact = width < (UiLanguage.IsEnglish ? 500 : 390);
        if (compact != _passageCompact) SetPassageActionLabels(compact);
        // A collapsed grid measures zero. On the second selection its previous
        // arranged size can be reused without a SizeChanged event.
        PassageActions.Visibility = Visibility.Visible;
        PassageActions.MaxWidth = Math.Clamp(width - 60, 128, UiLanguage.IsEnglish ? 445 : 350);
        PassageActions.Measure(new Size(PassageActions.MaxWidth, double.PositiveInfinity));
        var buttonWidth = Math.Max(128, PassageActions.DesiredSize.Width);
        var buttonHeight = Math.Max(32, PassageActions.DesiredSize.Height);
        if (width < buttonWidth + 16 || height < buttonHeight + 12)
        {
            PassageActions.Visibility = Visibility.Collapsed;
            return;
        }
        var above = first.Y >= buttonHeight + 10;
        var x = above ? first.X : last.X - buttonWidth;
        var y = above ? first.Y - buttonHeight - 6 : last.Y + 6;
        QuoteSelectionPosition.X = Math.Clamp(x, 6, Math.Max(6, width - buttonWidth - 54));
        QuoteSelectionPosition.Y = Math.Clamp(y, 6, height - buttonHeight - 6);
    }

    private bool PassageIsCurrent(ActivePassage p) =>
        !_disposed && ReferenceEquals(p.Owner, _sessions.Active) && p.Entry.Text == p.Original &&
        !p.Entry.IsStreaming && !p.Entry.IsEditing && ReferenceEquals(p.Presenter.DataContext, p.Entry) &&
        PersistedRow(p.Entry) >= 0;

    private async void ReviseSelectedText_Click(object sender, RoutedEventArgs e)
    {
        if (_passage is not { } p) return;
        HidePassageAction();
        if (!PassageIsCurrent(p) || !CanRevise(p.Owner, p.Entry)) return;
        await ReviseReplyAsync(p.Owner, p.Entry, p.Excerpt);
    }

    private async void ConfirmSelectedText_Click(object sender, RoutedEventArgs e)
    {
        if (_passage is not { } p) return;
        HidePassageAction();
        if (!PassageIsCurrent(p)) return;

        var saved = p.Owner.TaskProgress;
        var previous = saved?.Value("confirmed") ?? "";
        var body = new StackPanel { Spacing = 8 };
        body.Children.Add(ChatNote(UiLanguage.Pick(
            "会作为本对话后续写作的要求，不会修改原消息。",
            "This will guide later writing in this chat. The original message stays as written.")));
        if (saved?.Mode is "pause" or "once")
            body.Children.Add(ChatNote(saved.Mode == "pause"
                ? UiLanguage.Pick("会话进度仍会停用。", "Progress will stay paused.")
                : UiLanguage.Pick("下一条消息仍不带进度。", "The next message will still skip progress.")));
        if (previous.Length > 0)
            body.Children.Add(Identify(ChatNote(UiLanguage.Pick("原有内容　", "Current  ") + previous), "PreviousConfirmed"));
        var draft = ChatField("SelectedConfirmedDraft", UiLanguage.Pick("将保存的内容", "New details"),
            p.Excerpt.Trim(), multiline: true);
        draft.MaxHeight = 180;
        body.Children.Add(draft);
        var dialog = ChatDialog(UiLanguage.Pick("设为本对话写作要求", "Set writing requirement for this chat"), body,
            previous.Length == 0 ? UiLanguage.Pick("设为要求", "Set requirement") : UiLanguage.Pick("替换原要求", "Replace requirement"));
        void Check() => dialog.IsPrimaryButtonEnabled = !string.IsNullOrWhiteSpace(draft.Text) &&
            draft.Text.Trim() != previous;
        draft.TextChanged += (_, _) => Check();
        Check();
        if (await dialog.ShowAsync() != ContentDialogResult.Primary || !PassageIsCurrent(p) ||
            !ReferenceEquals(saved, p.Owner.TaskProgress)) return;

        var updated = (saved ?? new ChatProgress()).With("confirmed", draft.Text.Trim());
        if (saved is null) updated = updated.Seal(p.Owner);
        else if (saved.Origins is not null)
        {
            // Other progress fields can still have unreviewed updates and source links.
            var origins = new Dictionary<string, ChatReference>(saved.Origins);
            origins.Remove("confirmed");
            updated = updated with { Origins = origins };
        }
        SaveProgress(p.Owner, updated);
    }

    private async void QuoteSelectedText_Click(object sender, RoutedEventArgs e)
    {
        if (_passage is not { } p) return;
        HidePassageAction();
        if (_disposed || !ReferenceEquals(p.Owner,_sessions.Active) || p.Entry.Text != p.Original ||
            p.Entry.IsEditing || !ReferenceEquals(p.Presenter.DataContext, p.Entry)) return;
        var row = PersistedRow(p.Entry);
        if (row >= 0) await UsePassageAsync(p.Entry, row, p.Excerpt);
    }

    private void AddSelectedTextToManuscript_Click(object sender, RoutedEventArgs e)
    {
        if (_passage is not { } p) return;
        HidePassageAction();
        if (!PassageIsCurrent(p)) return;
        var row = PersistedRow(p.Entry);
        if (row < 0) return;
        try
        {
            // The exact selected snapshot remains the draft's source.  This is
            // intentionally independent of the original assistant reply.
            var excerpt = ChatReference.From(p.Owner, row, p.Excerpt, "raw");
            SaveManuscript(p.Owner, (p.Owner.Manuscript ?? ChatManuscript.Empty).Append(excerpt, SelectedStudioRange(p)));
            ShowBriefNotice(UiLanguage.Pick("已加入当前稿。原消息和输入框保持不变。", "Added to the draft. The message and input stay unchanged."));
        }
        catch (Exception error)
        {
            SetNotice(UiLanguage.Pick("无法加入当前稿：", "Could not add to the draft: ") + error.Message, WarningText);
        }
    }

    private void SendSelectedTextToImage_Click(object sender, RoutedEventArgs e)
    {
        if (_passage is { } p && TakeStudioPassage(p) is { } point)
            CreateImageDraftFromChat(p.Owner, point);
    }

    private void SendReplyToImage_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { Tag: TranscriptEntry entry } || _disposed || entry.IsStreaming || entry.IsEditing
            || !entry.IsAssistant || !TranscriptPresentationPolicy.CanCopy(entry.Label)) return;
        var owner = _sessions.Active;
        var row = PersistedRow(entry);
        if (row >= 0) CreateImageDraftFromChat(owner, CreativePiece.FromPassage(ChatReference.From(owner, row, entry.Text, "raw")));
    }

    private void SendSelectedTextToVideo_Click(object sender, RoutedEventArgs e)
    {
        if (_passage is not { } p) return;
        try
        {
            if (TakeStudioPassage(p) is { } point) CreateVideoDraftFromChat(p.Owner, point);
        }
        catch (Exception error)
        {
            SetNotice(UiLanguage.Pick("无法创建视频草稿：", "Could not create the video draft: ") + error.Message, WarningText);
        }
    }

    private void SendReplyToVideo_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { Tag: TranscriptEntry entry }) return;
        var owner = _sessions.Active;
        if (_disposed || entry.IsStreaming || entry.IsEditing || !TranscriptPresentationPolicy.CanCopy(entry.Label)) return;
        var row = PersistedRow(entry);
        if (row < 0) return;
        try { CreateVideoDraftFromChat(owner, CreativePiece.FromPassage(ChatReference.From(owner, row, entry.Text, "raw"))); }
        catch (Exception error)
        {
            SetNotice(UiLanguage.Pick("无法创建视频草稿：", "Could not create the video draft: ") + error.Message, WarningText);
        }
    }
}
