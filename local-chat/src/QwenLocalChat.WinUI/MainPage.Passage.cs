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
    private double _passageFullWidth;
    private bool _positioningPassage;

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
        if (e.Key == VirtualKey.Escape && _passage != null &&
            (ReferenceEquals(_passage.Presenter, sender) || ReferenceEquals(sender, PassageActions)))
        {
            HidePassageAction();
            e.Handled = true;
        }
    }

    private void HidePassageAction()
    {
        _passage = null;
        PassageActions.Visibility = Visibility.Collapsed;
    }

    private void PassageChanged(MarkdownPresenter presenter, RichTextBlock block, bool reflow)
    {
        if (_disposed || presenter.DataContext is not TranscriptEntry entry) return;
        if (reflow)
        {
            if (_passage?.Block == block) PositionPassageAction();
            return;
        }
        if (entry.SelectedExcerpt is not { } selection || entry.IsStreaming || entry.IsEditing ||
            !TranscriptPresentationPolicy.CanCopy(entry.Label))
        {
            if (_passage?.Block == block) HidePassageAction();
            return;
        }
        ClearReadingHint();
        _passage = new(_sessions.Active,entry,presenter,block,entry.Text,selection);
        ReviseSelectedTextButton.Visibility = CanRevise(_sessions.Active, entry) ? Visibility.Visible : Visibility.Collapsed;
        SendSelectedTextToVideoButton.Visibility = VideoModeItem.Visibility == Visibility.Visible ? Visibility.Visible : Visibility.Collapsed;
        SendSelectedTextToImageButton.Visibility = ImageDockButton.Visibility;
        _passageFullWidth = 0;
        PositionPassageAction();
    }

    private void SetPassageActionLabels(bool compact)
    {
        _passageCompact = compact;
        void Set(Button button, string title, string shortTitle)
        {
            button.MinWidth = 0;
            button.Padding = new Thickness(6, 2, 6, 2);
            button.Content = compact ? shortTitle : title;
            AutomationProperties.SetName(button, title);
            ToolTipService.SetToolTip(button, compact ? title : null);
        }
        var parts = _sessions.Active.Manuscript?.Parts.Count ?? 0;
        Set(ReviseSelectedTextButton, UiLanguage.Pick("修改选段", "Edit selection"), UiLanguage.Pick("修改", "Edit"));
        Set(QuoteSelectedTextButton, UiLanguage.Pick("引用到新对话", "Quote in new chat"), UiLanguage.Pick("引用", "Quote"));
        Set(ConfirmSelectedTextButton, UiLanguage.Pick("设为写作要求", "Set writing requirement"), UiLanguage.Pick("设要求", "Rule"));
        Set(AddSelectedTextToManuscriptButton, parts == 0 ? UiLanguage.Pick("加入当前稿", "Add to draft")
            : UiLanguage.Pick($"加入当前稿（{parts} 段）", $"Add to draft ({parts})"),
            parts == 0 ? UiLanguage.Pick("加稿", "Draft") : UiLanguage.Pick($"加稿 {parts}", $"Draft {parts}"));
        Set(VoiceReadSelection, UiLanguage.Pick("朗读选段…", "Read aloud…"), UiLanguage.Pick("朗读", "Listen"));
        Set(StudioPassage, UiLanguage.Pick("作品与翻译", "Works & translation"), UiLanguage.Pick("作品与翻译", "Works"));
        Set(SendSelectedTextToVideoButton, UiLanguage.Pick("用这段起视频草稿", "Start video draft from this"), UiLanguage.Pick("视频稿", "Video"));
        Set(SendSelectedTextToImageButton, UiLanguage.Pick("转为生图草稿", "Start image draft"), UiLanguage.Pick("生图稿", "Image"));
    }

    private void QuoteSelectedText_SizeChanged(object sender, SizeChangedEventArgs e) => PositionPassageAction();

    private void PositionPassageAction()
    {
        if (_passage is not { } p || _disposed || _positioningPassage) return;
        if (!p.Block.IsLoaded || !ReferenceEquals(p.Entry, p.Presenter.DataContext)
            || p.Entry.Text != p.Original || !ReferenceEquals(p.Owner, _sessions.Active)
            || p.Block.SelectedText != p.Excerpt)
        {
            HidePassageAction();
            return;
        }
        _positioningPassage = true;
        try { PlacePassageActions(p); }
        finally { _positioningPassage = false; }
    }

    private void PlacePassageActions(ActivePassage p)
    {
        var width = TranscriptList.ActualWidth;
        var height = TranscriptList.ActualHeight;
        var transform = p.Block.TransformToVisual(TranscriptList);
        var first = transform.TransformBounds(p.Block.SelectionStart.GetCharacterRect(LogicalDirection.Forward));
        var last = transform.TransformBounds(p.Block.SelectionEnd.GetCharacterRect(LogicalDirection.Backward));
        if (width < 1 || height < 1 || first.Top >= TranscriptActionHost.ActualHeight || last.Bottom <= 0)
        {
            PassageActions.Visibility = Visibility.Collapsed;
            return;
        }

        PassageActions.Visibility = Visibility.Visible;
        var available = Math.Max(1, width - 12);
        if (_passageFullWidth == 0)
        {
            // Include the actual font, language, visible commands and manuscript count.
            SetPassageActionLabels(false);
            PassageActions.MaxWidth = double.PositiveInfinity;
            PassageActions.Measure(new Size(double.PositiveInfinity, double.PositiveInfinity));
            _passageFullWidth = PassageActions.DesiredSize.Width;
        }
        var compact = _passageFullWidth > available;
        if (compact != _passageCompact) SetPassageActionLabels(compact);
        PassageActions.MaxWidth = available;
        PassageActions.Measure(new Size(available, double.PositiveInfinity));
        var size = PassageActions.DesiredSize;

        // The end of the selection can be outside the viewport. Never clamp the
        // toolbar back over it. A neighbouring message is not free space either.
        bool FloatAt(double x, double y)
        {
            if (y < 4 || y + size.Height + 4 > height || size.Width + 60 > width) return false;
            x = Math.Clamp(x, 6, width - size.Width - 54);
            var area = TranscriptList.TransformToVisual(null).TransformBounds(new Rect(x, y, size.Width, size.Height));
            if (Microsoft.UI.Xaml.Media.VisualTreeHelper.FindElementsInHostCoordinates(area, TranscriptList)
                .Any(element => element is TextBlock or RichTextBlock or Button or Image)) return false;
            Grid.SetRow(PassageActions, 0);
            QuoteSelectionPosition.X = x;
            QuoteSelectionPosition.Y = y;
            return true;
        }

        if (FloatAt(first.Left, first.Top - size.Height - 6) ||
            FloatAt(last.Right - size.Width, last.Bottom + 6)) return;

        // Reserve a separate row for dense text, tall selections and small
        // windows. The navigation rail stays in the reading row.
        var wasFloating = Grid.GetRow(PassageActions) == 0;
        Grid.SetRow(PassageActions, 1);
        QuoteSelectionPosition.X = Math.Clamp(first.Left, 6, Math.Max(6, width - size.Width - 6));
        QuoteSelectionPosition.Y = 0;
        if (wasFloating && last.Bottom > height - size.Height && first.Top > height - size.Height - first.Height
            && _transcriptViewport is { } view)
            view.ChangeView(null, view.VerticalOffset + size.Height, null, true);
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
