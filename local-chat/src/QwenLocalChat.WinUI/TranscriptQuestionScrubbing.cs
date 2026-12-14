using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    // Allow small pointer movements during a click inside the 14-DIP hit target.
    private const double TranscriptQuestionScrubStartThreshold = 6;

    private uint? _transcriptQuestionScrubPointerId;
    private Windows.Foundation.Point _transcriptQuestionScrubStart;
    private TranscriptQuestionButton? _transcriptQuestionScrubCaptureOwner;
    private TranscriptQuestionButton? _transcriptQuestionScrubTarget;
    private bool _transcriptQuestionScrubActive;

    private void AttachTranscriptQuestionScrubbing(TranscriptQuestionButton button)
    {
        button.ScrubPointerPressed += TranscriptQuestionButton_PointerPressed;
        button.ScrubPointerMoved += TranscriptQuestionButton_PointerMoved;
        button.ScrubPointerReleased += TranscriptQuestionButton_PointerReleased;
        button.ScrubPointerCanceled += TranscriptQuestionButton_PointerCanceled;
        button.ScrubPointerCaptureLost += TranscriptQuestionButton_PointerCaptureLost;
        button.ScrubMouseClick += TranscriptQuestionButton_MouseClick;
        button.Unloaded += TranscriptQuestionButton_Unloaded;
    }

    private void TranscriptQuestionButton_MouseClick(object? sender, EventArgs e)
    {
        if (sender is TranscriptQuestionButton { Tag: TranscriptEntry question })
            ScrollTranscriptToQuestionFromNavigator(question);
    }

    private void TranscriptQuestionButton_PointerPressed(object sender, PointerRoutedEventArgs e)
    {
        if (sender is not TranscriptQuestionButton button
            || !IsTranscriptQuestionNavigatorButton(button)
            || TranscriptQuestionNavigator is null)
            return;

        EndTranscriptQuestionScrub();
        _transcriptQuestionScrubPointerId = e.Pointer.PointerId;
        _transcriptQuestionScrubStart = e.GetCurrentPoint(TranscriptQuestionNavigator).Position;
        _transcriptQuestionScrubCaptureOwner = button;
    }

    private void TranscriptQuestionButton_PointerMoved(object sender, PointerRoutedEventArgs e)
    {
        if (!IsTranscriptQuestionScrubPointer(e) || TranscriptQuestionNavigator is null)
            return;

        UpdateTranscriptQuestionScrub(e.GetCurrentPoint(TranscriptQuestionNavigator).Position);
    }

    private bool TranscriptQuestionButton_PointerReleased(TranscriptQuestionButton sender, PointerRoutedEventArgs e)
    {
        if (!IsTranscriptQuestionScrubPointer(e) || TranscriptQuestionNavigator is null) return false;
        UpdateTranscriptQuestionScrub(e.GetCurrentPoint(TranscriptQuestionNavigator).Position);
        var wasScrubbing = _transcriptQuestionScrubActive;
        if (wasScrubbing && _transcriptQuestionScrubTarget?.Tag is TranscriptEntry question)
            ScrollTranscriptToQuestionFromNavigator(question);
        EndTranscriptQuestionScrub();
        return wasScrubbing;
    }

    private void TranscriptQuestionButton_PointerCanceled(object sender, PointerRoutedEventArgs e)
    {
        if (IsTranscriptQuestionScrubPointer(e)) EndTranscriptQuestionScrub();
    }

    private void TranscriptQuestionButton_PointerCaptureLost(object sender, PointerRoutedEventArgs e)
    {
        if (IsTranscriptQuestionScrubPointer(e)) EndTranscriptQuestionScrub();
    }

    private void TranscriptQuestionButton_Unloaded(object sender, RoutedEventArgs e)
    {
        if (ReferenceEquals(sender, _transcriptQuestionScrubCaptureOwner)
            || ReferenceEquals(sender, _transcriptQuestionScrubTarget))
            EndTranscriptQuestionScrub();
    }

    private bool IsTranscriptQuestionScrubPointer(PointerRoutedEventArgs e)
        => _transcriptQuestionScrubPointerId == e.Pointer.PointerId
           && _transcriptQuestionScrubCaptureOwner is not null;

    private void UpdateTranscriptQuestionScrub(Windows.Foundation.Point point)
    {
        if (!_transcriptQuestionScrubActive)
        {
            if (Math.Abs(point.Y - _transcriptQuestionScrubStart.Y) < TranscriptQuestionScrubStartThreshold) return;
            _transcriptQuestionScrubActive = true;
        }
        var target = FindTranscriptQuestionNavigatorButton(point);
        if (target is null || ReferenceEquals(target, _transcriptQuestionScrubTarget)) return;
        var previous = _transcriptQuestionScrubTarget ?? _transcriptQuestionScrubCaptureOwner;
        _transcriptQuestionScrubTarget = target;
        previous?.RefreshScrubFeedback();
        target.RefreshScrubFeedback();
        if (target.Tag is TranscriptEntry question)
            ScrollTranscriptToQuestionFromNavigator(question, highlight: false);
    }

    private void EndTranscriptQuestionScrub()
    {
        var captureOwner = _transcriptQuestionScrubCaptureOwner;
        _transcriptQuestionScrubPointerId = null;
        _transcriptQuestionScrubCaptureOwner = null;
        var previous = _transcriptQuestionScrubTarget;
        _transcriptQuestionScrubTarget = null;
        previous?.RefreshScrubFeedback();
        _transcriptQuestionScrubActive = false;
        captureOwner?.ReleasePointerCaptures();
    }

    private TranscriptQuestionButton? FindTranscriptQuestionNavigatorButton(Windows.Foundation.Point point)
    {
        if (TranscriptQuestionNavigator is null || TranscriptQuestionScroller is null) return null;
        var clippedPoint = TranscriptQuestionNavigator.TransformToVisual(TranscriptQuestionScroller).TransformPoint(point);
        if (clippedPoint.Y < 0 || clippedPoint.Y >= TranscriptQuestionScroller.ViewportHeight) return null;
        var children = TranscriptQuestionNavigator.Children;
        var low = 0;
        var high = children.Count - 1;
        while (low <= high)
        {
            var mid = low + (high - low) / 2;
            var button = (TranscriptQuestionButton)children[mid];
            var bounds = button.TransformToVisual(TranscriptQuestionNavigator).TransformBounds(
                new Windows.Foundation.Rect(0, 0, button.ActualWidth, button.ActualHeight));
            if (point.Y < bounds.Top) high = mid - 1;
            else if (point.Y >= bounds.Bottom) low = mid + 1;
            else return bounds.Contains(point) && IsTranscriptQuestionNavigatorButton(button) ? button : null;
        }
        return null;
    }

    private static bool IsTranscriptQuestionNavigatorButton(TranscriptQuestionButton button)
        => button.IsEnabled
           && button.Visibility == Visibility.Visible
           && button.ActualWidth > 0
           && button.ActualHeight > 0
           && button.Tag is TranscriptEntry;
}
