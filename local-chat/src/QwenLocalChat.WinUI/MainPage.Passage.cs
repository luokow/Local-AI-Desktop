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
        QuoteSelectedTextButton.Visibility = Visibility.Collapsed;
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
        var label = UiLanguage.Pick("引用到新对话", "Quote in new chat");
        QuoteSelectedTextButton.Content = label;
        AutomationProperties.SetName(QuoteSelectedTextButton, label);
        PositionPassageAction();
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
        var buttonWidth = Math.Max(128, QuoteSelectedTextButton.ActualWidth);
        var buttonHeight = Math.Max(32, QuoteSelectedTextButton.ActualHeight);
        if (width < buttonWidth + 16 || height < buttonHeight + 12) return;
        var transform = p.Block.TransformToVisual(TranscriptList);
        var start = p.Block.SelectionStart.GetCharacterRect(LogicalDirection.Forward);
        var end = p.Block.SelectionEnd.GetCharacterRect(LogicalDirection.Backward);
        var first = transform.TransformPoint(new Point(start.X, start.Y));
        var last = transform.TransformPoint(new Point(end.X, end.Y + end.Height));
        if (first.Y >= height || last.Y <= 0)
        {
            QuoteSelectedTextButton.Visibility = Visibility.Collapsed;
            return;
        }
        var above = first.Y >= buttonHeight + 10;
        var x = above ? first.X : last.X - buttonWidth;
        var y = above ? first.Y - buttonHeight - 6 : last.Y + 6;
        QuoteSelectionPosition.X = Math.Clamp(x, 6, Math.Max(6, width - buttonWidth - 54));
        QuoteSelectionPosition.Y = Math.Clamp(y, 6, height - buttonHeight - 6);
        QuoteSelectedTextButton.Visibility = Visibility.Visible;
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
}
