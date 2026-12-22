using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using System.Collections.Specialized;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private const double TranscriptLatestTolerance = 12;
    private ScrollViewer? _transcriptViewport;
    private ScrollBar? _transcriptVerticalScrollbar;
    private Thumb? _transcriptVerticalScrollThumb;
    private bool _keepTranscriptAtEnd;
    private double _lastTranscriptOffset;
    private int _transcriptRevision;
    private int? _pendingTranscriptLatestRevision;
    private long? _transcriptScrollableHeightChangedToken;
    private bool _latestButtonEnabled;
    private bool _transcriptActionPositionQueued;
    private bool _transcriptPointerResolveQueued;
    private Microsoft.UI.Dispatching.DispatcherQueueTimer? _transcriptHoverSwitchTimer;
    private PointerEventHandler? _transcriptPointerPressedHandler;
    private PointerEventHandler? _transcriptHostPointerMovedHandler;
    private PointerEventHandler? _transcriptHostPointerExitedHandler;
    private NotifyCollectionChangedEventHandler? _transcriptItemsChangedHandler;
    private uint? _transcriptScrollbarPointerId;
    private double _transcriptScrollbarProgress;
    private double _transcriptThumbGrabOffset;
    private double _transcriptTrackStart;
    private double _transcriptTrackTravel;
    private bool _transcriptScrollbarCorrectionQueued;
    private readonly List<TranscriptEntry> _transcriptQuestionNavigatorEntries = [];
    private readonly List<int> _transcriptQuestionNavigatorItemIndices = [];
    private readonly Dictionary<TranscriptEntry, TranscriptQuestionButton> _transcriptQuestionNavigatorButtons = [];
    private TranscriptEntry? _currentTranscriptQuestion;
    private bool _transcriptCurrentQuestionQueued;
    private bool _transcriptQuestionNavigatorRebuildQueued;
    private int _transcriptJumpHighlightRequestId;
    private FrameworkElement? _activeTranscriptJumpHighlight;
    private Microsoft.UI.Xaml.Media.Animation.Storyboard? _transcriptJumpHighlightStoryboard;
    private Microsoft.UI.Dispatching.DispatcherQueueTimer? _transcriptJumpHighlightTimer;
    private TranscriptEntry? _hoveredTranscriptEntry;
    private FrameworkElement? _hoveredTranscriptContainer;
    private FrameworkElement? _hoveredTranscriptCodeHost;
    private TranscriptEntry? _pendingTranscriptHoverEntry;
    private FrameworkElement? _pendingTranscriptHoverContainer;
    private Windows.Foundation.Point? _pendingTranscriptHoverPosition;
    private bool _pendingTranscriptHoverDwellElapsed;
    private Windows.Foundation.Point? _lastTranscriptPointerPosition;
    private static readonly TimeSpan TranscriptHoverSwitchDelay = TimeSpan.FromMilliseconds(260);

    private void TranscriptList_Loaded(object sender, RoutedEventArgs e)
    {
        TranscriptList.LayoutUpdated -= TranscriptList_LayoutUpdated;
        TranscriptList.LayoutUpdated += TranscriptList_LayoutUpdated;
        TranscriptList.Unloaded -= TranscriptList_Unloaded;
        TranscriptList.Unloaded += TranscriptList_Unloaded;
        _transcriptPointerPressedHandler ??= TranscriptViewport_PointerPressed;
        TranscriptList.RemoveHandler(UIElement.PointerPressedEvent, _transcriptPointerPressedHandler);
        TranscriptList.AddHandler(UIElement.PointerPressedEvent, _transcriptPointerPressedHandler, handledEventsToo: true);
        _transcriptHostPointerMovedHandler ??= TranscriptHost_PointerMoved;
        _transcriptHostPointerExitedHandler ??= TranscriptHost_PointerExited;
        ChatTranscriptHost.RemoveHandler(UIElement.PointerMovedEvent, _transcriptHostPointerMovedHandler);
        ChatTranscriptHost.AddHandler(UIElement.PointerMovedEvent, _transcriptHostPointerMovedHandler, handledEventsToo: true);
        ChatTranscriptHost.RemoveHandler(UIElement.PointerExitedEvent, _transcriptHostPointerExitedHandler);
        ChatTranscriptHost.AddHandler(UIElement.PointerExitedEvent, _transcriptHostPointerExitedHandler, handledEventsToo: true);
        _transcriptItemsChangedHandler ??= (_, _) => QueueTranscriptQuestionNavigatorRebuild();
        TranscriptItems.CollectionChanged -= _transcriptItemsChangedHandler;
        TranscriptItems.CollectionChanged += _transcriptItemsChangedHandler;
        AttachTranscriptViewportWhenReady();
    }

    private void TranscriptList_LayoutUpdated(object? sender, object e)
        => AttachTranscriptViewportWhenReady();

    private void TranscriptList_Unloaded(object sender, RoutedEventArgs e)
    {
        TranscriptList.LayoutUpdated -= TranscriptList_LayoutUpdated;
        TranscriptList.Unloaded -= TranscriptList_Unloaded;
        if (_transcriptPointerPressedHandler is not null)
            TranscriptList.RemoveHandler(UIElement.PointerPressedEvent, _transcriptPointerPressedHandler);
        if (_transcriptHostPointerMovedHandler is not null)
            ChatTranscriptHost.RemoveHandler(UIElement.PointerMovedEvent, _transcriptHostPointerMovedHandler);
        if (_transcriptHostPointerExitedHandler is not null)
            ChatTranscriptHost.RemoveHandler(UIElement.PointerExitedEvent, _transcriptHostPointerExitedHandler);
        if (_transcriptItemsChangedHandler is not null)
            TranscriptItems.CollectionChanged -= _transcriptItemsChangedHandler;
        if (_transcriptViewport is not null)
        {
            _transcriptViewport.ViewChanged -= TranscriptViewport_ViewChanged;
            if (_transcriptScrollableHeightChangedToken is long token)
                _transcriptViewport.UnregisterPropertyChangedCallback(ScrollViewer.ScrollableHeightProperty, token);
        }
        DetachTranscriptVerticalScrollbar();
        _transcriptViewport = null;
        _transcriptScrollableHeightChangedToken = null;
        _keepTranscriptAtEnd = false;
        _transcriptCurrentQuestionQueued = false;
        _transcriptQuestionNavigatorRebuildQueued = false;
        ClearTranscriptJumpHighlight();
        SetCurrentTranscriptQuestion(null);
        ClearHoveredTranscriptMessageAction();
    }

    private void AttachTranscriptViewportWhenReady()
    {
        if (_transcriptViewport is not null)
        {
            if (_transcriptVerticalScrollbar is null)
                AttachTranscriptVerticalScrollbar();
            return;
        }

        _transcriptViewport = FindTranscriptViewport(TranscriptList);
        if (_transcriptViewport is null) return;

        AttachTranscriptVerticalScrollbar();
        TranscriptList.LayoutUpdated -= TranscriptList_LayoutUpdated;
        _lastTranscriptOffset = _transcriptViewport.VerticalOffset;
        _transcriptViewport.ViewChanged += TranscriptViewport_ViewChanged;
        _transcriptScrollableHeightChangedToken = _transcriptViewport.RegisterPropertyChangedCallback(
            ScrollViewer.ScrollableHeightProperty, TranscriptViewport_ScrollableHeightChanged);
        AutomationProperties.SetName(GoToLatestTranscriptButton, UiLanguage.Pick("回到最新消息", "Go to latest message"));
        ToolTipService.SetToolTip(GoToLatestTranscriptButton, UiLanguage.Pick("回到最新消息", "Go to latest message"));
        AutomationProperties.SetName(GoToConversationStartButton, UiLanguage.Pick("回到当前对话开头", "Go to conversation start"));
        ToolTipService.SetToolTip(GoToConversationStartButton, UiLanguage.Pick("回到当前对话开头", "Go to conversation start"));
        RebuildTranscriptQuestionNavigator();
        QueueTranscriptHoveredMessageActionPosition();
    }

    private static ScrollViewer? FindTranscriptViewport(DependencyObject root)
    {
        if (root is ScrollViewer scrollViewer) return scrollViewer;
        for (var index = 0; index < VisualTreeHelper.GetChildrenCount(root); index++)
        {
            var viewport = FindTranscriptViewport(VisualTreeHelper.GetChild(root, index));
            if (viewport is not null) return viewport;
        }
        return null;
    }

    private void AttachTranscriptVerticalScrollbar()
    {
        DetachTranscriptVerticalScrollbar();
        if (_transcriptViewport is null) return;

        _transcriptVerticalScrollbar = _transcriptViewport.FindName("VerticalScrollBar") as ScrollBar
            ?? FindTranscriptVerticalScrollbar(_transcriptViewport, _transcriptViewport);
        if (_transcriptVerticalScrollbar is null) return;
        _transcriptVerticalScrollThumb = FindNamedDescendant<Thumb>(_transcriptVerticalScrollbar, "VerticalThumb");
        _transcriptVerticalScrollbar.AddHandler(UIElement.PointerPressedEvent,
            new PointerEventHandler(TranscriptScrollbar_PointerPressed), handledEventsToo: true);
        _transcriptVerticalScrollbar.AddHandler(UIElement.PointerMovedEvent,
            new PointerEventHandler(TranscriptScrollbar_PointerMoved), handledEventsToo: true);
        _transcriptVerticalScrollbar.AddHandler(UIElement.PointerReleasedEvent,
            new PointerEventHandler(TranscriptScrollbar_PointerReleased), handledEventsToo: true);
        _transcriptVerticalScrollbar.AddHandler(UIElement.PointerCaptureLostEvent,
            new PointerEventHandler(TranscriptScrollbar_PointerCaptureLost), handledEventsToo: true);
    }

    private void DetachTranscriptVerticalScrollbar()
    {
        if (_transcriptVerticalScrollbar is not null)
        {
            _transcriptVerticalScrollbar.RemoveHandler(UIElement.PointerPressedEvent,
                new PointerEventHandler(TranscriptScrollbar_PointerPressed));
            _transcriptVerticalScrollbar.RemoveHandler(UIElement.PointerMovedEvent,
                new PointerEventHandler(TranscriptScrollbar_PointerMoved));
            _transcriptVerticalScrollbar.RemoveHandler(UIElement.PointerReleasedEvent,
                new PointerEventHandler(TranscriptScrollbar_PointerReleased));
            _transcriptVerticalScrollbar.RemoveHandler(UIElement.PointerCaptureLostEvent,
                new PointerEventHandler(TranscriptScrollbar_PointerCaptureLost));
        }

        _transcriptVerticalScrollbar = null;
        _transcriptVerticalScrollThumb = null;
        _transcriptScrollbarPointerId = null;
        _transcriptThumbGrabOffset = 0;
        _transcriptTrackStart = 0;
        _transcriptTrackTravel = 0;
        _transcriptScrollbarCorrectionQueued = false;
    }

    private static ScrollBar? FindTranscriptVerticalScrollbar(DependencyObject root, ScrollViewer viewport)
    {
        if (root is ScrollBar { Orientation: Orientation.Vertical } scrollBar
            && scrollBar.ActualWidth > 0
            && scrollBar.ActualHeight > 0)
        {
            var bounds = scrollBar.TransformToVisual(viewport)
                .TransformBounds(new Windows.Foundation.Rect(0, 0, scrollBar.ActualWidth, scrollBar.ActualHeight));
            if (bounds.Right >= viewport.ActualWidth - 1
                && bounds.Height >= viewport.ActualHeight * 0.5)
                return scrollBar;
        }

        // Nested ScrollViewers belong to message content, such as a long code
        // block. Their scrollbar is unrelated to the transcript viewport.
        if (root is ScrollViewer && !ReferenceEquals(root, viewport)) return null;
        for (var index = 0; index < VisualTreeHelper.GetChildrenCount(root); index++)
        {
            var result = FindTranscriptVerticalScrollbar(VisualTreeHelper.GetChild(root, index), viewport);
            if (result is not null) return result;
        }

        return null;
    }

    private void TranscriptViewport_ViewChanged(object? sender, ScrollViewerViewChangedEventArgs e)
    {
        ClearReadingHint();
        PositionPassageAction();
        if (_transcriptViewport is null) return;
        // Wheel scrolling can move different rows under a stationary pointer.
        // Re-hit-test that recorded host coordinate after layout rather than
        // leaving an old message or code action bound to it.
        QueueTranscriptPointerReevaluation();
        var offset = _transcriptViewport.VerticalOffset;
        // A reply can grow while the offset stays still. Only moving back into
        // older text cancels the reader's explicit choice to follow the end.
        if (offset < _lastTranscriptOffset - 0.5 && !IsTranscriptAtLatest())
            _keepTranscriptAtEnd = false;
        _lastTranscriptOffset = offset;
        RefreshTranscriptScrollChrome();
        QueueCurrentTranscriptQuestionUpdate();
        QueueTranscriptHoveredMessageActionPosition();
    }

    private void TranscriptViewport_PointerPressed(object sender, PointerRoutedEventArgs e)
    {
        ClearReadingHint();
        // ScrollViewer keeps its "follow latest" request until it sees an older
        // offset. A scrollbar thumb can be pressed before that offset changes,
        // letting a streaming reply queue an end jump in the meantime. Stop
        // following at the beginning of a direct scrollbar gesture instead.
        if (!IsTranscriptScrollbarSource(e.OriginalSource as DependencyObject)) return;
        _keepTranscriptAtEnd = false;
        _pendingTranscriptLatestRevision = null;
        RefreshTranscriptScrollChrome();
    }

    private bool IsTranscriptScrollbarSource(DependencyObject? source)
    {
        for (var current = source; current is not null; current = VisualTreeHelper.GetParent(current))
        {
            if (ReferenceEquals(current, _transcriptVerticalScrollbar)) return true;
        }

        return false;
    }

    private void TranscriptScrollbar_PointerPressed(object sender, PointerRoutedEventArgs e)
    {
        if (sender is not ScrollBar scrollBar || !e.GetCurrentPoint(scrollBar).Properties.IsLeftButtonPressed)
            return;
        _transcriptVerticalScrollThumb ??= FindNamedDescendant<Thumb>(scrollBar, "VerticalThumb");
        if (!IsWithinTranscriptThumb(e.OriginalSource as DependencyObject)) return;
        _keepTranscriptAtEnd = false;
        _pendingTranscriptLatestRevision = null;
        _transcriptScrollbarPointerId = e.Pointer.PointerId;
        CaptureTranscriptThumbGeometry(scrollBar, e);
        _transcriptScrollbarProgress = TranscriptScrollbarProgress(scrollBar, e);
        RefreshTranscriptScrollChrome();
    }

    private void TranscriptScrollbar_PointerMoved(object sender, PointerRoutedEventArgs e)
    {
        if (sender is not ScrollBar scrollBar
            || _transcriptScrollbarPointerId != e.Pointer.PointerId
            || !e.GetCurrentPoint(scrollBar).Properties.IsLeftButtonPressed)
            return;

        _transcriptScrollbarProgress = TranscriptScrollbarProgress(scrollBar, e);
        QueueTranscriptScrollbarDragCorrection();
    }

    private void TranscriptScrollbar_PointerReleased(object sender, PointerRoutedEventArgs e)
    {
        if (_transcriptScrollbarPointerId != e.Pointer.PointerId) return;
        FinishTranscriptScrollbarDrag();
    }

    private void TranscriptScrollbar_PointerCaptureLost(object sender, PointerRoutedEventArgs e)
    {
        if (_transcriptScrollbarPointerId != e.Pointer.PointerId) return;
        FinishTranscriptScrollbarDrag();
    }

    private double TranscriptScrollbarProgress(ScrollBar scrollBar, PointerRoutedEventArgs e)
    {
        var point = e.GetCurrentPoint(scrollBar).Position;
        return Math.Clamp((point.Y - _transcriptThumbGrabOffset - _transcriptTrackStart)
            / Math.Max(1, _transcriptTrackTravel), 0, 1);
    }

    private bool IsWithinTranscriptThumb(DependencyObject? source)
    {
        for (var current = source; current is not null; current = VisualTreeHelper.GetParent(current))
        {
            if (ReferenceEquals(current, _transcriptVerticalScrollThumb)) return true;
        }

        return false;
    }

    private void CaptureTranscriptThumbGeometry(ScrollBar scrollBar, PointerRoutedEventArgs e)
    {
        if (_transcriptVerticalScrollThumb is null)
        {
            _transcriptThumbGrabOffset = 0;
            _transcriptTrackStart = 0;
            _transcriptTrackTravel = Math.Max(1, scrollBar.ActualHeight);
            return;
        }

        var thumbBounds = BoundsInScrollbar(scrollBar, _transcriptVerticalScrollThumb);
        var decrease = FindNamedDescendant<RepeatButton>(scrollBar, "VerticalSmallDecrease");
        var increase = FindNamedDescendant<RepeatButton>(scrollBar, "VerticalSmallIncrease");
        var trackStart = decrease is null ? 0 : BoundsInScrollbar(scrollBar, decrease).Bottom;
        var trackEnd = increase is null ? scrollBar.ActualHeight : BoundsInScrollbar(scrollBar, increase).Top;
        _transcriptThumbGrabOffset = e.GetCurrentPoint(scrollBar).Position.Y - thumbBounds.Top;
        _transcriptTrackStart = trackStart;
        _transcriptTrackTravel = Math.Max(1, trackEnd - trackStart - thumbBounds.Height);
    }

    private static Windows.Foundation.Rect BoundsInScrollbar(ScrollBar scrollbar, FrameworkElement element)
        => element.TransformToVisual(scrollbar)
            .TransformBounds(new Windows.Foundation.Rect(0, 0, element.ActualWidth, element.ActualHeight));

    private static T? FindNamedDescendant<T>(DependencyObject root, string name) where T : FrameworkElement
    {
        if (root is T { Name: var elementName } match && elementName == name) return match;
        for (var index = 0; index < VisualTreeHelper.GetChildrenCount(root); index++)
        {
            var result = FindNamedDescendant<T>(VisualTreeHelper.GetChild(root, index), name);
            if (result is not null) return result;
        }

        return null;
    }

    private void QueueTranscriptScrollbarDragCorrection()
    {
        if (_transcriptScrollbarCorrectionQueued || _transcriptScrollbarPointerId is null) return;
        _transcriptScrollbarCorrectionQueued = true;
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () =>
        {
            _transcriptScrollbarCorrectionQueued = false;
            if (_transcriptScrollbarPointerId is null) return;
            ApplyTranscriptScrollbarProgress(_transcriptScrollbarProgress);
        });
    }

    private void FinishTranscriptScrollbarDrag()
    {
        var progress = _transcriptScrollbarProgress;
        _transcriptScrollbarPointerId = null;
        ApplyTranscriptScrollbarProgress(progress);
        // A variable-height virtualized row may measure immediately after the
        // release. Reapply the physical thumb position through two layout turns
        // so a 100% thumb stays 100%, and the same holds at every intermediate
        // position while rows are realized.
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low,
            () => FinishTranscriptScrollbarProgress(progress, remainingPasses: 2));
    }

    private void FinishTranscriptScrollbarProgress(double progress, int remainingPasses)
    {
        ApplyTranscriptScrollbarProgress(progress);
        if (remainingPasses <= 1) return;
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low,
            () => FinishTranscriptScrollbarProgress(progress, remainingPasses - 1));
    }

    private void ApplyTranscriptScrollbarProgress(double progress)
    {
        if (_transcriptViewport is null) return;
        TranscriptList.UpdateLayout();
        var targetOffset = _transcriptViewport.ScrollableHeight * progress;
        if (Math.Abs(_transcriptViewport.VerticalOffset - targetOffset) > 0.5)
            _transcriptViewport.ChangeView(null, targetOffset, null, disableAnimation: true);
    }

    private void TranscriptViewport_ScrollableHeightChanged(DependencyObject sender, DependencyProperty e)
    {
        RefreshTranscriptScrollChrome();
        QueueCurrentTranscriptQuestionUpdate();
        QueueTranscriptScrollbarDragCorrection();
        QueueTranscriptEndIfRequested();
    }

    private bool IsTranscriptAtLatest()
        => _transcriptViewport is null
           || _transcriptViewport.ScrollableHeight - _transcriptViewport.VerticalOffset <= TranscriptLatestTolerance;

    private void RefreshTranscriptScrollChrome()
    {
        if (GoToLatestTranscriptButton is null) return;
        var canGoToLatest = _transcriptViewport is not null
            && !_keepTranscriptAtEnd && !IsTranscriptAtLatest();
        var latestChanged = _latestButtonEnabled != canGoToLatest;
        GoToLatestTranscriptButton.IsEnabled = canGoToLatest;
        GoToLatestTranscriptButton.Opacity = canGoToLatest ? 1 : 0.36;
        if (latestChanged)
        {
            _latestButtonEnabled = canGoToLatest;
        }
        RefreshTranscriptQuestionNavigatorChrome();
        if (latestChanged)
            QueueTranscriptHoveredMessageActionPosition();
    }

    private void RebuildTranscriptQuestionNavigator()
    {
        if (TranscriptNavigationRail is null || TranscriptQuestionNavigator is null || GoToConversationStartButton is null)
            return;

        var questions = new List<TranscriptEntry>();
        var questionItemIndices = new List<int>();
        for (var itemIndex = 0; itemIndex < TranscriptItems.Count; itemIndex++)
        {
            var entry = TranscriptItems[itemIndex];
            if (!entry.CanEdit) continue;
            questions.Add(entry);
            questionItemIndices.Add(itemIndex);
        }
        var entriesChanged = questions.Count != _transcriptQuestionNavigatorEntries.Count
            || questions.Where((entry, index) => !ReferenceEquals(entry, _transcriptQuestionNavigatorEntries[index])).Any();
        if (questions.Count < 2)
        {
            ClearTranscriptQuestionNavigator();
        }
        else if (entriesChanged)
        {
            SetCurrentTranscriptQuestion(null);
            TranscriptQuestionNavigator.Children.Clear();
            _transcriptQuestionNavigatorEntries.Clear();
            _transcriptQuestionNavigatorItemIndices.Clear();
            _transcriptQuestionNavigatorButtons.Clear();
            var navigatorStyle = Resources["TranscriptQuestionNavigatorButtonStyle"] as Style;
            if (navigatorStyle is not null)
            {
                for (var index = 0; index < questions.Count; index++)
                {
                    var question = questions[index];
                    var number = index + 1;
                    var description = BuildTranscriptQuestionDescription(question.Text, number);
                    var jump = new TranscriptQuestionButton
                    {
                        NavigatorIndex = index,
                        ReadScrubTarget = () => _transcriptQuestionScrubTarget,
                        Tag = question,
                        Style = navigatorStyle,
                        HorizontalAlignment = HorizontalAlignment.Center,
                    };
                    AutomationProperties.SetAutomationId(jump, $"TranscriptQuestionJump_{number}");
                    AutomationProperties.SetName(jump, description);
                    jump.SetPreview(number, question.Text);
                    AttachTranscriptQuestionScrubbing(jump);
                    jump.Click += TranscriptQuestionJumpButton_Click;
                    TranscriptQuestionNavigator.Children.Add(jump);
                    _transcriptQuestionNavigatorEntries.Add(question);
                    _transcriptQuestionNavigatorItemIndices.Add(questionItemIndices[index]);
                    _transcriptQuestionNavigatorButtons.Add(question, jump);
                }
            }
        }
        else
        {
            // Insertions and removals of system rows shift item indices without
            // changing the prompts themselves. Keep the prompt buttons intact.
            _transcriptQuestionNavigatorItemIndices.Clear();
            _transcriptQuestionNavigatorItemIndices.AddRange(questionItemIndices);
        }

        RefreshTranscriptQuestionNavigatorChrome();
        QueueCurrentTranscriptQuestionUpdate();
    }

    private void QueueTranscriptQuestionNavigatorRebuild()
    {
        if (_transcriptQuestionNavigatorRebuildQueued) return;
        _transcriptQuestionNavigatorRebuildQueued = true;
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () =>
        {
            _transcriptQuestionNavigatorRebuildQueued = false;
            RebuildTranscriptQuestionNavigator();
        });
    }

    private void ClearTranscriptQuestionNavigator()
    {
        SetCurrentTranscriptQuestion(null);
        TranscriptQuestionNavigator.Children.Clear();
        _transcriptQuestionNavigatorEntries.Clear();
        _transcriptQuestionNavigatorItemIndices.Clear();
        _transcriptQuestionNavigatorButtons.Clear();
    }

    private void RefreshTranscriptQuestionNavigatorChrome()
    {
        if (TranscriptNavigationRail is null || TranscriptQuestionNavigator is null || GoToConversationStartButton is null)
            return;

        // A collapsed ListView can retain the previous chat's scroll extent.
        var hasScrollableContent = TranscriptItems.Count > 0 && TranscriptList.Visibility == Visibility.Visible
            && _transcriptViewport is not null && _transcriptViewport.ScrollableHeight > TranscriptLatestTolerance;
        var canGoToStart = hasScrollableContent
            && _transcriptViewport!.VerticalOffset > TranscriptLatestTolerance;
        GoToConversationStartButton.IsEnabled = canGoToStart;
        GoToConversationStartButton.Opacity = canGoToStart ? 1 : 0.36;
        TranscriptQuestionNavigator.Visibility = hasScrollableContent && _transcriptQuestionNavigatorEntries.Count >= 2
            ? Visibility.Visible
            : Visibility.Collapsed;
        TranscriptNavigationRail.Visibility = hasScrollableContent ? Visibility.Visible : Visibility.Collapsed;
    }

    private void QueueCurrentTranscriptQuestionUpdate()
    {
        if (_transcriptCurrentQuestionQueued) return;
        _transcriptCurrentQuestionQueued = true;
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () =>
        {
            _transcriptCurrentQuestionQueued = false;
            UpdateCurrentTranscriptQuestion();
        });
    }

    private void UpdateCurrentTranscriptQuestion()
    {
        if (_transcriptViewport is null || _transcriptQuestionNavigatorEntries.Count < 2)
        {
            SetCurrentTranscriptQuestion(null);
            return;
        }

        // ItemsStackPanel exposes the realized range. This retains correct
        // behavior for variable-height replies without walking the full history.
        var firstVisibleIndex = GetFirstVisibleTranscriptItemIndex();

        if (firstVisibleIndex < 0) return;
        var questionIndex = IsTranscriptAtLatest()
            ? _transcriptQuestionNavigatorEntries.Count - 1
            : FindQuestionIndexAtOrBefore(firstVisibleIndex);
        if (questionIndex < 0)
            questionIndex = 0; // A leading system notice belongs to the first turn.
        SetCurrentTranscriptQuestion(questionIndex >= 0 ? _transcriptQuestionNavigatorEntries[questionIndex] : null);
    }

    private int GetFirstVisibleTranscriptItemIndex()
    {
        if (TranscriptList.ItemsPanelRoot is ItemsStackPanel panel && panel.FirstVisibleIndex >= 0)
            return panel.FirstVisibleIndex;
        return FindFirstVisibleTranscriptItemIndexFromRealizedContainers();
    }

    private int FindFirstVisibleTranscriptItemIndexFromRealizedContainers()
    {
        if (_transcriptViewport is null) return -1;
        var firstIndex = -1;
        var firstTop = double.PositiveInfinity;
        FindFirstVisibleTranscriptItemIndex(TranscriptList, ref firstIndex, ref firstTop);
        return firstIndex;
    }

    private void FindFirstVisibleTranscriptItemIndex(DependencyObject root, ref int firstIndex, ref double firstTop)
    {
        if (root is ListViewItem item)
        {
            var index = TranscriptList.IndexFromContainer(item);
            if (index >= 0 && item.ActualHeight > 0 && _transcriptViewport is not null)
            {
                var bounds = item.TransformToVisual(_transcriptViewport)
                    .TransformBounds(new Windows.Foundation.Rect(0, 0, item.ActualWidth, item.ActualHeight));
                if (bounds.Bottom > 0 && bounds.Top < _transcriptViewport.ViewportHeight && bounds.Top < firstTop)
                {
                    firstIndex = index;
                    firstTop = bounds.Top;
                }
            }
            return;
        }

        for (var childIndex = 0; childIndex < VisualTreeHelper.GetChildrenCount(root); childIndex++)
            FindFirstVisibleTranscriptItemIndex(VisualTreeHelper.GetChild(root, childIndex), ref firstIndex, ref firstTop);
    }

    private int FindQuestionIndexAtOrBefore(int itemIndex)
    {
        var result = _transcriptQuestionNavigatorItemIndices.BinarySearch(itemIndex);
        return result >= 0 ? result : ~result - 1;
    }

    private void SetCurrentTranscriptQuestion(TranscriptEntry? question)
    {
        if (ReferenceEquals(_currentTranscriptQuestion, question)) return;
        if (_currentTranscriptQuestion is not null
            && _transcriptQuestionNavigatorButtons.TryGetValue(_currentTranscriptQuestion, out var oldButton))
            oldButton.IsCurrent = false;
        _currentTranscriptQuestion = question;
        if (question is not null && _transcriptQuestionNavigatorButtons.TryGetValue(question, out var newButton))
        {
            newButton.IsCurrent = true;
            EnsureCurrentTranscriptQuestionVisible(newButton);
        }
    }

    private void EnsureCurrentTranscriptQuestionVisible(TranscriptQuestionButton button)
    {
        if (TranscriptQuestionScroller is null
            || button.ActualHeight <= 0
            || TranscriptQuestionScroller.ViewportHeight <= 0)
            return;
        var bounds = button.TransformToVisual(TranscriptQuestionScroller)
            .TransformBounds(new Windows.Foundation.Rect(0, 0, button.ActualWidth, button.ActualHeight));
        if (bounds.Top >= 0 && bounds.Bottom <= TranscriptQuestionScroller.ViewportHeight) return;
        var target = Math.Clamp(
            TranscriptQuestionScroller.VerticalOffset + bounds.Top - (TranscriptQuestionScroller.ViewportHeight - bounds.Height) / 2,
            0,
            TranscriptQuestionScroller.ScrollableHeight);
        TranscriptQuestionScroller.ChangeView(null, target, null, disableAnimation: true);
    }

    private static string BuildTranscriptQuestionDescription(string text, int number)
    {
        var singleLine = string.Join(" ", (text ?? string.Empty)
            .Split(['\r', '\n'], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries));
        const int maximumLength = 72;
        if (singleLine.Length > maximumLength)
            singleLine = singleLine[..maximumLength] + "…";
        return UiLanguage.IsEnglish
            ? $"Go to prompt {number}: {singleLine}"
            : $"跳到提问 {number}：{singleLine}";
    }

    private void TranscriptQuestionJumpButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: TranscriptEntry question })
            ScrollTranscriptToQuestionFromNavigator(question);
    }

    private void ScrollTranscriptToQuestionFromNavigator(TranscriptEntry question, bool highlight = true)
    {
        _keepTranscriptAtEnd = false;
        _pendingTranscriptLatestRevision = null;
        var revision = _transcriptRevision;
        var requestId = ++_transcriptJumpHighlightRequestId;
        ClearTranscriptJumpHighlight();
        var priority = highlight ? Microsoft.UI.Dispatching.DispatcherQueuePriority.Normal
            : Microsoft.UI.Dispatching.DispatcherQueuePriority.Low;
        DispatcherQueue.TryEnqueue(priority, () =>
        {
            if (revision != _transcriptRevision || requestId != _transcriptJumpHighlightRequestId)
                return;
            if (highlight)
                TranscriptList.UpdateLayout();
            TranscriptList.ScrollIntoView(question, ScrollIntoViewAlignment.Leading);
            TranscriptContentChanged();
            if (highlight)
                QueueTranscriptJumpHighlight(question, revision, requestId, remainingAttempts: 3);
        });
    }

    private void QueueTranscriptJumpHighlight(
        TranscriptEntry question,
        int revision,
        int requestId,
        int remainingAttempts)
    {
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () =>
        {
            if (revision != _transcriptRevision || requestId != _transcriptJumpHighlightRequestId)
                return;

            var container = TranscriptList.ContainerFromItem(question) as FrameworkElement;
            var index = container is null ? -1 : TranscriptList.IndexFromContainer(container);
            if (container is not null
                && index >= 0
                && index < TranscriptItems.Count
                && ReferenceEquals(TranscriptItems[index], question)
                && FindNamedDescendant<FrameworkElement>(container, "TranscriptJumpHighlight") is { } highlight)
            {
                PlayTranscriptJumpHighlight(highlight, revision, requestId);
                return;
            }

            if (remainingAttempts > 0)
                QueueTranscriptJumpHighlight(question, revision, requestId, remainingAttempts - 1);
        });
    }

    private void PlayTranscriptJumpHighlight(FrameworkElement highlight, int revision, int requestId)
    {
        ClearTranscriptJumpHighlight();
        _activeTranscriptJumpHighlight = highlight;
        highlight.Unloaded += Highlight_Unloaded;
        highlight.DataContextChanged += Highlight_DataContextChanged;
        highlight.Opacity = 0.24;
        if (!new Windows.UI.ViewManagement.UISettings().AnimationsEnabled)
        {
            _transcriptJumpHighlightTimer ??= DispatcherQueue.CreateTimer();
            _transcriptJumpHighlightTimer.Stop();
            _transcriptJumpHighlightTimer.Interval = TimeSpan.FromMilliseconds(900);
            _transcriptJumpHighlightTimer.IsRepeating = false;
            _transcriptJumpHighlightTimer.Tick -= TranscriptJumpHighlightTimer_Tick;
            _transcriptJumpHighlightTimer.Tick += TranscriptJumpHighlightTimer_Tick;
            _transcriptJumpHighlightTimer.Start();
            return;
        }

        var animation = new Microsoft.UI.Xaml.Media.Animation.DoubleAnimation
        {
            From = 0.24,
            To = 0,
            Duration = TimeSpan.FromMilliseconds(900),
        };
        Microsoft.UI.Xaml.Media.Animation.Storyboard.SetTarget(animation, highlight);
        Microsoft.UI.Xaml.Media.Animation.Storyboard.SetTargetProperty(animation, "Opacity");
        var storyboard = new Microsoft.UI.Xaml.Media.Animation.Storyboard();
        storyboard.Children.Add(animation);
        storyboard.Completed += (_, _) =>
        {
            if (revision != _transcriptRevision || requestId != _transcriptJumpHighlightRequestId
                || !ReferenceEquals(_activeTranscriptJumpHighlight, highlight))
                return;
            ClearTranscriptJumpHighlight();
        };
        _transcriptJumpHighlightStoryboard = storyboard;
        storyboard.Begin();
    }

    private void TranscriptJumpHighlightTimer_Tick(Microsoft.UI.Dispatching.DispatcherQueueTimer sender, object args)
        => ClearTranscriptJumpHighlight();

    private void Highlight_Unloaded(object sender, RoutedEventArgs args) => ClearTranscriptJumpHighlight();

    private void Highlight_DataContextChanged(FrameworkElement sender, DataContextChangedEventArgs args)
        => ClearTranscriptJumpHighlight();

    private void ClearTranscriptJumpHighlight()
    {
        _transcriptJumpHighlightStoryboard?.Stop();
        _transcriptJumpHighlightStoryboard = null;
        _transcriptJumpHighlightTimer?.Stop();
        if (_activeTranscriptJumpHighlight is { } highlight)
        {
            highlight.Unloaded -= Highlight_Unloaded;
            highlight.DataContextChanged -= Highlight_DataContextChanged;
            highlight.Opacity = 0;
        }
        _activeTranscriptJumpHighlight = null;
    }

    private void GoToConversationStartButton_Click(object sender, RoutedEventArgs e)
    {
        if (_transcriptViewport is null || TranscriptItems.Count == 0) return;
        _keepTranscriptAtEnd = false;
        _pendingTranscriptLatestRevision = null;
        // Realize the first turn before applying the exact offset. Measuring a
        // previously virtualized long reply can otherwise move the scroll anchor.
        TranscriptList.ScrollIntoView(TranscriptItems[0], ScrollIntoViewAlignment.Leading);
        TranscriptList.UpdateLayout();
        _transcriptViewport.ChangeView(null, 0, null, disableAnimation: true);
        RefreshTranscriptScrollChrome();
    }

    private void TranscriptActionGeometry_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        PositionPassageAction();
        QueueTranscriptHoveredMessageActionPosition();
    }

    private void TranscriptHost_PointerMoved(object sender, PointerRoutedEventArgs e)
    {
        var point = e.GetCurrentPoint(ChatTranscriptHost);
        var source = e.OriginalSource as DependencyObject;
        if (e.Pointer.PointerDeviceType == Microsoft.UI.Input.PointerDeviceType.Mouse && !point.IsInContact)
            RefreshTranscriptHoveredMessageAction(source, point.Position);
        else
        {
            ClearReadingHint();
            ResolveTranscriptMessageAction(source, point.Position);
        }
    }

    private void TranscriptHost_PointerExited(object sender, PointerRoutedEventArgs e)
    {
        var point = e.GetCurrentPoint(ChatTranscriptHost).Position;
        if (point.X >= 0 && point.Y >= 0
            && point.X <= ChatTranscriptHost.ActualWidth
            && point.Y <= ChatTranscriptHost.ActualHeight)
            return;
        _lastTranscriptPointerPosition = null;
        ClearHoveredTranscriptMessageAction();
    }

    private void QueueTranscriptPointerReevaluation()
    {
        if (_transcriptPointerResolveQueued || _lastTranscriptPointerPosition is null) return;
        _transcriptPointerResolveQueued = true;
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () =>
        {
            _transcriptPointerResolveQueued = false;
            if (_lastTranscriptPointerPosition is not Windows.Foundation.Point pointer
                || ChatTranscriptHost.XamlRoot?.Content is not UIElement windowRoot)
                return;

            var windowPoint = ChatTranscriptHost.TransformToVisual(windowRoot).TransformPoint(pointer);
            DependencyObject? reachabilityGap = null;
            foreach (var hit in VisualTreeHelper.FindElementsInHostCoordinates(windowPoint, windowRoot))
            {
                if (IsTranscriptActionSource(hit)
                    || TryFindTranscriptEntry(hit, out _, out _))
                {
                    ResolveTranscriptMessageAction(hit, pointer);
                    return;
                }
                if (reachabilityGap is null && IsTranscriptReachabilityGap(hit))
                    reachabilityGap = hit;
            }

            if (reachabilityGap is not null)
                ResolveTranscriptMessageAction(reachabilityGap, pointer);
            else
                ClearHoveredTranscriptMessageAction();
        });
    }

    private ScrollViewer? _readingHintArea;
    private Microsoft.UI.Dispatching.DispatcherQueueTimer? _readingHintTimer;
    private Popup? _readingHint;
    private Windows.Foundation.Point _readingHintAnchor;

    // Only an actual mouse move starts a dwell. Re-hit-testing after scrolling
    // must still update the copy target, without scheduling a shortcut hint.
    private void RefreshTranscriptHoveredMessageAction(DependencyObject? source, Windows.Foundation.Point hostPoint)
    {
        if (source is null || _lastTranscriptPointerPosition != hostPoint)
            TrackReadingHint(MarkdownPresenter.FindHorizontalReadingArea(source), hostPoint);
        ResolveTranscriptMessageAction(source, hostPoint);
    }

    private void TrackReadingHint(ScrollViewer? area, Windows.Foundation.Point point)
    {
        if (area is null || _passage is not null)
        {
            ClearReadingHint();
            return;
        }

        if (!ReferenceEquals(area, _readingHintArea))
        {
            ClearReadingHint();
            _readingHintArea = area;
            area.AddHandler(UIElement.PointerWheelChangedEvent, new PointerEventHandler(ReadingArea_Wheel), true);
            area.SizeChanged += ReadingArea_SizeChanged;
            area.Unloaded += ReadingArea_Unloaded;
        }
        else if (_readingHint is not null || Math.Abs(point.X - _readingHintAnchor.X) <= 3
            && Math.Abs(point.Y - _readingHintAnchor.Y) <= 3) return;

        _readingHintAnchor = point;
        if (_readingHintTimer is null)
        {
            _readingHintTimer = DispatcherQueue.CreateTimer();
            _readingHintTimer.IsRepeating = false;
            _readingHintTimer.Tick += ReadingHintTimer_Tick;
        }
        _readingHintTimer.Stop();
        _readingHintTimer.Interval = TimeSpan.FromMilliseconds(1200);
        _readingHintTimer.Start();
    }

    private void ReadingHintTimer_Tick(Microsoft.UI.Dispatching.DispatcherQueueTimer timer, object args)
    {
        if (_readingHint is not null)
        {
            // Keep the dismissed hint until the mouse leaves this block.
            _readingHint.IsOpen = false;
            return;
        }
        if (_readingHintArea is not { IsLoaded: true, ScrollableWidth: > 0.5 } area
            || _passage is not null || _disposed || AutomationProperties.GetHelpText(area) is not { Length: > 0 } text)
        {
            ClearReadingHint();
            return;
        }
        // A tall block can extend beyond both edges of the viewport. Anchor to
        // the visible pointer instead of either end of the block.
        var label = new Border
        {
            Background = (Brush)Application.Current.Resources["RaisedBrush"],
            BorderBrush = (Brush)Application.Current.Resources["BorderBrush"],
            BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(6),
            Padding = new Thickness(10, 6, 10, 6), IsHitTestVisible = false,
            Child = new TextBlock
            {
                Text = text, FontSize = 13, TextWrapping = TextWrapping.Wrap,
                Foreground = (Brush)Application.Current.Resources["TextPrimaryBrush"],
            },
        };
        var width = Math.Max(1, ChatTranscriptHost.ActualWidth - 16);
        label.MaxWidth = width;
        label.Measure(new Windows.Foundation.Size(width, double.PositiveInfinity));
        var size = label.DesiredSize;
        var x = Math.Clamp(_readingHintAnchor.X + 12, 8, 8 + Math.Max(0, width - size.Width));
        var y = _readingHintAnchor.Y + 22;
        if (y + size.Height > ChatTranscriptHost.ActualHeight)
            y = Math.Max(0, _readingHintAnchor.Y - 12 - size.Height);
        var offset = ChatTranscriptHost.TransformToVisual(null).TransformPoint(new Windows.Foundation.Point(x, y));
        _readingHint = new Popup
        {
            XamlRoot = area.XamlRoot, Child = label, IsHitTestVisible = false,
            HorizontalOffset = offset.X, VerticalOffset = offset.Y,
        };
        _readingHint.IsOpen = true;
        timer.Interval = TimeSpan.FromSeconds(3);
        timer.Start();
    }

    private void ReadingArea_Wheel(object sender, PointerRoutedEventArgs e) => ClearReadingHint();
    private void ReadingArea_SizeChanged(object sender, SizeChangedEventArgs e) => ClearReadingHint();
    private void ReadingArea_Unloaded(object sender, RoutedEventArgs e) => ClearReadingHint();

    private void ClearReadingHint()
    {
        _readingHintTimer?.Stop();
        if (_readingHint is not null) _readingHint.IsOpen = false;
        _readingHint = null;
        if (_readingHintArea is not { } area) return;
        area.RemoveHandler(UIElement.PointerWheelChangedEvent, new PointerEventHandler(ReadingArea_Wheel));
        area.SizeChanged -= ReadingArea_SizeChanged;
        area.Unloaded -= ReadingArea_Unloaded;
        _readingHintArea = null;
    }

    /// <summary>
    /// A pointer anywhere in a message body owns the same compact copy affordance.
    /// Resolves the routed source and real host coordinate into its owner. Scroll
    /// re-evaluation calls this same entry point after hit-testing that coordinate.
    /// </summary>
    private void ResolveTranscriptMessageAction(
        DependencyObject? source,
        Windows.Foundation.Point hostPoint)
    {
        _lastTranscriptPointerPosition = hostPoint;

        // The rail is deliberately outside a message.  Keep the selected action
        // live while the pointer crosses its whitespace or one of its controls.
        // The transparent transcript layer also routes the otherwise empty strip
        // between the reading column and the rail through this branch.
        if (IsTranscriptActionSource(source))
        {
            ClearPendingTranscriptHover();
            QueueTranscriptHoveredMessageActionPosition();
            return;
        }

        if (TryFindTranscriptEntry(source, out var entry, out var container)
            && entry.CopyVisibility == Visibility.Visible)
        {
            var isSameEntry = ReferenceEquals(_hoveredTranscriptEntry, entry);
            if (!isSameEntry && !CanSwitchTranscriptHover(entry, container, hostPoint))
            {
                QueueTranscriptHoveredMessageActionPosition();
                return;
            }

            ClearPendingTranscriptHover();
            _hoveredTranscriptEntry = entry;
            _hoveredTranscriptContainer = container;
            if (MarkdownPresenter.TryFindCodeHost(source, out var codeHost, out _)
                && codeHost is not null
                && IsDescendantOf(codeHost, container))
            {
                _hoveredTranscriptCodeHost = codeHost;
            }
            else if (!isSameEntry)
            {
                // Keep the code action alive while the pointer takes the diagonal
                // path from a code block through this message to the rail.
                _hoveredTranscriptCodeHost = null;
            }
            QueueTranscriptHoveredMessageActionPosition();
            return;
        }

        if (IsTranscriptReachabilityGap(source))
        {
            ClearPendingTranscriptHover();
            QueueTranscriptHoveredMessageActionPosition();
            return;
        }

        ClearHoveredTranscriptMessageAction();
    }

    private void ClearHoveredTranscriptMessageAction()
    {
        ClearReadingHint();
        ClearPendingTranscriptHover();
        _hoveredTranscriptEntry = null;
        _hoveredTranscriptContainer = null;
        _hoveredTranscriptCodeHost = null;
        SetTranscriptActionVisibility(TranscriptHoveredMessageCopyButton, Visibility.Collapsed);
        SetTranscriptActionVisibility(TranscriptVisibleCodeCopyButton, Visibility.Collapsed);
    }

    private bool IsTranscriptActionSource(DependencyObject? source)
        => IsDescendantOf(source, TranscriptNavigationRail);

    private bool IsTranscriptReachabilityGap(DependencyObject? source)
        => source is not null
            && IsDescendantOf(source, ChatTranscriptHost);

    private bool CanSwitchTranscriptHover(
        TranscriptEntry entry,
        FrameworkElement container,
        Windows.Foundation.Point pointer)
    {
        // Crossing another short row on the way to the rail must not replace the
        // copy target.  Only a stationary pointer on that row is an intentional
        // read.  Every real move through it restarts the dwell timer.
        if (_hoveredTranscriptEntry is null || _hoveredTranscriptContainer is null)
            return true;
        if (TranscriptHoveredMessageCopyButton.Visibility != Visibility.Visible
            && TranscriptVisibleCodeCopyButton.Visibility != Visibility.Visible)
            return true;
        if (!IsTranscriptEntryVisible(_hoveredTranscriptContainer))
            return true;

        if (!ReferenceEquals(_pendingTranscriptHoverEntry, entry)
            || !ReferenceEquals(_pendingTranscriptHoverContainer, container)
            || MovedFromPendingTranscriptHover(pointer))
        {
            _pendingTranscriptHoverEntry = entry;
            _pendingTranscriptHoverContainer = container;
            _pendingTranscriptHoverPosition = pointer;
            _pendingTranscriptHoverDwellElapsed = false;
            QueueTranscriptHoverSwitch();
            return false;
        }

        return _pendingTranscriptHoverDwellElapsed;
    }

    private void ClearPendingTranscriptHover()
    {
        _transcriptHoverSwitchTimer?.Stop();
        _pendingTranscriptHoverEntry = null;
        _pendingTranscriptHoverContainer = null;
        _pendingTranscriptHoverPosition = null;
        _pendingTranscriptHoverDwellElapsed = false;
    }

    private bool MovedFromPendingTranscriptHover(Windows.Foundation.Point pointer)
    {
        if (_pendingTranscriptHoverPosition is not Windows.Foundation.Point previous) return true;
        // XAML coordinates are in DIPs. At 150% one physical pixel is only
        // 2/3 DIP. Count a move to the next pixel, but ignore rounding noise
        // from hit-testing the same screen position after a layout update.
        var scale = ChatTranscriptHost.XamlRoot?.RasterizationScale ?? 1d;
        return Math.Abs(pointer.X - previous.X) * scale >= .5
            || Math.Abs(pointer.Y - previous.Y) * scale >= .5;
    }

    private bool IsTranscriptEntryVisible(FrameworkElement container)
    {
        if (_transcriptViewport is null || container.ActualWidth <= 0 || container.ActualHeight <= 0)
            return false;
        var viewport = TranscriptList.TransformToVisual(ChatTranscriptHost)
            .TransformBounds(new Windows.Foundation.Rect(0, 0, TranscriptList.ActualWidth, TranscriptList.ActualHeight));
        var bounds = container.TransformToVisual(ChatTranscriptHost)
            .TransformBounds(new Windows.Foundation.Rect(0, 0, container.ActualWidth, container.ActualHeight));
        return bounds.Bottom > viewport.Top && bounds.Top < viewport.Bottom;
    }

    private void QueueTranscriptHoverSwitch()
    {
        _transcriptHoverSwitchTimer ??= DispatcherQueue.CreateTimer();
        _transcriptHoverSwitchTimer.Tick -= TranscriptHoverSwitchTimer_Tick;
        _transcriptHoverSwitchTimer.Tick += TranscriptHoverSwitchTimer_Tick;
        _transcriptHoverSwitchTimer.Interval = TranscriptHoverSwitchDelay;
        _transcriptHoverSwitchTimer.IsRepeating = false;
        _transcriptHoverSwitchTimer.Start();
    }

    private void TranscriptHoverSwitchTimer_Tick(Microsoft.UI.Dispatching.DispatcherQueueTimer sender, object args)
    {
        sender.Stop();
        _pendingTranscriptHoverDwellElapsed = _pendingTranscriptHoverEntry is not null;
        QueueTranscriptPointerReevaluation();
    }

    private static bool IsDescendantOf(DependencyObject? source, DependencyObject ancestor)
    {
        for (var current = source; current is not null; current = VisualTreeHelper.GetParent(current))
        {
            if (ReferenceEquals(current, ancestor)) return true;
        }
        return false;
    }

    private bool TryFindTranscriptEntry(
        DependencyObject? source,
        out TranscriptEntry entry,
        out FrameworkElement container)
    {
        for (var current = source; current is not null; current = VisualTreeHelper.GetParent(current))
        {
            if (current is not ListViewItem item) continue;
            var index = TranscriptList.IndexFromContainer(item);
            if (index >= 0
                && index < TranscriptItems.Count
                && ReferenceEquals(TranscriptList.ContainerFromIndex(index), item))
            {
                entry = TranscriptItems[index];
                container = item;
                return true;
            }
        }

        entry = null!;
        container = null!;
        return false;
    }

    private void QueueTranscriptHoveredMessageActionPosition()
    {
        if (_transcriptActionPositionQueued) return;
        _transcriptActionPositionQueued = true;
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () =>
        {
            _transcriptActionPositionQueued = false;
            PositionTranscriptHoveredMessageActions();
        });
    }

    private void PositionTranscriptHoveredMessageActions()
    {
        if (_transcriptViewport is null
            || _hoveredTranscriptEntry is null
            || _hoveredTranscriptContainer is null
            || _hoveredTranscriptEntry.CopyVisibility != Visibility.Visible)
        {
            SetTranscriptActionVisibility(TranscriptHoveredMessageCopyButton, Visibility.Collapsed);
            SetTranscriptActionVisibility(TranscriptVisibleCodeCopyButton, Visibility.Collapsed);
            return;
        }

        var viewportInHost = TranscriptList.TransformToVisual(ChatTranscriptHost)
            .TransformBounds(new Windows.Foundation.Rect(0, 0, TranscriptList.ActualWidth, TranscriptList.ActualHeight));
        var selectedEntry = _hoveredTranscriptEntry;
        var selectedContainer = _hoveredTranscriptContainer;
        if (!IsDescendantOf(selectedContainer, TranscriptList))
        {
            ClearHoveredTranscriptMessageAction();
            return;
        }

        var entryBounds = selectedContainer.TransformToVisual(ChatTranscriptHost)
            .TransformBounds(new Windows.Foundation.Rect(0, 0, selectedContainer.ActualWidth, selectedContainer.ActualHeight));
        if (entryBounds.Bottom < viewportInHost.Top || entryBounds.Top > viewportInHost.Bottom)
        {
            ClearHoveredTranscriptMessageAction();
            return;
        }

        var footer = FindNamedDescendant<FrameworkElement>(selectedContainer, "TranscriptEntryFooterActions");
        var footerIsFullyVisible = false;
        if (footer is not null)
        {
            var footerBounds = footer.TransformToVisual(ChatTranscriptHost)
                .TransformBounds(new Windows.Foundation.Rect(0, 0, footer.ActualWidth, footer.ActualHeight));
            footerIsFullyVisible = footerBounds.Top >= viewportInHost.Top && footerBounds.Bottom <= viewportInHost.Bottom;
        }

        TranscriptHoveredMessageCopyButton.CopyTextProvider = () => selectedEntry.Text;
        if (!string.Equals(TranscriptHoveredMessageCopyButton.CopyText, selectedEntry.Text, StringComparison.Ordinal))
            TranscriptHoveredMessageCopyButton.CopyText = selectedEntry.Text;
        TranscriptHoveredMessageCopyButton.AsPlainText = selectedEntry.IsAssistant;
        TranscriptHoveredMessageCopyButton.Label = UiLanguage.IsEnglish
            ? selectedEntry.IsAssistant ? "Copy reply" : "Copy prompt"
            : selectedEntry.CopyLabel;
        TranscriptHoveredMessageCopyButton.AutomationLabel = selectedEntry.CopyLabel;
        SetTranscriptActionVisibility(
            TranscriptHoveredMessageCopyButton,
            footer is null || footer.Visibility != Visibility.Visible || !footerIsFullyVisible
                ? Visibility.Visible
                : Visibility.Collapsed);

        PositionTranscriptVisibleCodeAction(viewportInHost);
    }

    private void PositionTranscriptVisibleCodeAction(Windows.Foundation.Rect viewportInHost)
    {
        if (_hoveredTranscriptCodeHost is null
            || !MarkdownPresenter.TryFindCodeHost(_hoveredTranscriptCodeHost, out var codeHost, out var codeText)
            || codeHost is null
            || _hoveredTranscriptEntry is null
            || _hoveredTranscriptContainer is null
            || !IsDescendantOf(codeHost, _hoveredTranscriptContainer)
            || !TryFindTranscriptEntry(codeHost, out var codeEntry, out var codeContainer)
            || !ReferenceEquals(codeEntry, _hoveredTranscriptEntry)
            || !ReferenceEquals(codeContainer, _hoveredTranscriptContainer))
        {
            ClearHoveredTranscriptCodeAction();
            return;
        }

        var codeBounds = codeHost.TransformToVisual(ChatTranscriptHost)
            .TransformBounds(new Windows.Foundation.Rect(0, 0, codeHost.ActualWidth, codeHost.ActualHeight));
        if (codeBounds.Bottom <= viewportInHost.Top || codeBounds.Top >= viewportInHost.Bottom)
        {
            ClearHoveredTranscriptCodeAction();
            return;
        }

        if (IsCodeCopyFooterVisible(codeHost, viewportInHost))
        {
            SetTranscriptActionVisibility(TranscriptVisibleCodeCopyButton, Visibility.Collapsed);
            return;
        }

        TranscriptVisibleCodeCopyButton.CopyTextProvider = () => codeText;
        if (!string.Equals(TranscriptVisibleCodeCopyButton.CopyText, codeText, StringComparison.Ordinal))
            TranscriptVisibleCodeCopyButton.CopyText = codeText;
        TranscriptVisibleCodeCopyButton.AsPlainText = false;
        TranscriptVisibleCodeCopyButton.Label = UiLanguage.Pick("复制代码", "Copy code");
        TranscriptVisibleCodeCopyButton.AutomationLabel = UiLanguage.Pick("复制代码", "Copy code");

        SetTranscriptActionVisibility(TranscriptVisibleCodeCopyButton, Visibility.Visible);
    }

    private void ClearHoveredTranscriptCodeAction()
    {
        _hoveredTranscriptCodeHost = null;
        SetTranscriptActionVisibility(TranscriptVisibleCodeCopyButton, Visibility.Collapsed);
    }

    private static void SetTranscriptActionVisibility(UIElement element, Visibility visibility)
    {
        if (element.Visibility != visibility)
            element.Visibility = visibility;
    }

    private bool IsCodeCopyFooterVisible(FrameworkElement codeHost, Windows.Foundation.Rect viewportInHost)
    {
        if (VisualTreeHelper.GetParent(codeHost) is not Panel parent) return false;
        foreach (var child in parent.Children)
        {
            if (child is not MessageCopyButton button || AutomationProperties.GetAutomationId(button) != "CopyCodeButton") continue;
            var bounds = button.TransformToVisual(ChatTranscriptHost).TransformBounds(new Windows.Foundation.Rect(0, 0, button.ActualWidth, button.ActualHeight));
            return bounds.Top >= viewportInHost.Top && bounds.Bottom <= viewportInHost.Bottom;
        }
        return false;
    }

    private void TranscriptContentChanged()
    {
        AttachTranscriptViewportWhenReady();
        if (_transcriptViewport is null) return;
        var revision = _transcriptRevision;
        DispatcherQueue.TryEnqueue(() => RefreshTranscriptScrollState(revision));
    }

    private void RefreshTranscriptScrollState(int revision)
    {
        if (revision != _transcriptRevision || _transcriptViewport is null) return;
        RefreshTranscriptScrollChrome();
        QueueCurrentTranscriptQuestionUpdate();
        QueueTranscriptPointerReevaluation();
        QueueTranscriptHoveredMessageActionPosition();
        QueueTranscriptEndIfRequested();
    }

    private void GoToLatestTranscriptButton_Click(object sender, RoutedEventArgs e)
        => ScrollTranscriptToLatest();

    private void ScrollTranscriptToLatest()
    {
        if (_transcriptViewport is null || TranscriptItems.Count == 0) return;

        _keepTranscriptAtEnd = true;
        RefreshTranscriptScrollChrome();
        QueueTranscriptEndIfRequested();
    }

    private void QueueTranscriptEndIfRequested()
    {
        if (!_keepTranscriptAtEnd || _transcriptViewport is null) return;
        var revision = _transcriptRevision;
        if (_pendingTranscriptLatestRevision == revision) return;
        _pendingTranscriptLatestRevision = revision;
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low,
            () => FinishScrollTranscriptToLatest(revision));
    }

    private void FinishScrollTranscriptToLatest(int revision)
    {
        if (revision != _transcriptRevision
            || _pendingTranscriptLatestRevision != revision
            || _transcriptViewport is null) return;
        _pendingTranscriptLatestRevision = null;
        if (!_keepTranscriptAtEnd) return;
        TranscriptList.UpdateLayout();
        if (_transcriptViewport.ScrollableHeight - _transcriptViewport.VerticalOffset > 0.5)
            _transcriptViewport.ChangeView(null, _transcriptViewport.ScrollableHeight, null, disableAnimation: true);
    }

    private readonly record struct TranscriptReadingAnchor(int ItemIndex, double Top);

    private TranscriptReadingAnchor? CaptureTranscriptReadingAnchor()
    {
        if (_transcriptViewport is null) return null;
        if (!_keepTranscriptAtEnd && !IsTranscriptAtLatest())
        {
            for (var index = 0; index < TranscriptItems.Count; index++)
            {
                if (TranscriptList.ContainerFromIndex(index) is not FrameworkElement container) continue;
                var bounds = container.TransformToVisual(_transcriptViewport)
                    .TransformBounds(new Windows.Foundation.Rect(0, 0, container.ActualWidth, container.ActualHeight));
                if (bounds.Bottom <= 0 || bounds.Top >= _transcriptViewport.ViewportHeight) continue;
                return new TranscriptReadingAnchor(index, bounds.Top);
            }
        }

        return null;
    }

    private void BeginTranscriptRebuild()
    {
        _transcriptRevision++;
        _pendingTranscriptLatestRevision = null;
        _keepTranscriptAtEnd = false;
        _lastTranscriptPointerPosition = null;
        ClearHoveredTranscriptMessageAction();
    }

    private void RestoreTranscriptReadingPosition(TranscriptReadingAnchor? anchor)
    {
        if (anchor is null)
        {
            ScrollTranscriptToLatest();
            return;
        }

        var revision = _transcriptRevision;
        DispatcherQueue.TryEnqueue(() =>
        {
            if (revision != _transcriptRevision || _transcriptViewport is null) return;
            if (anchor.Value.ItemIndex < 0 || anchor.Value.ItemIndex >= TranscriptItems.Count) return;
            TranscriptList.ScrollIntoView(TranscriptItems[anchor.Value.ItemIndex], ScrollIntoViewAlignment.Leading);
            DispatcherQueue.TryEnqueue(() => FinishRestoreTranscriptReadingPosition(revision, anchor.Value));
        });
    }

    private void FinishRestoreTranscriptReadingPosition(int revision, TranscriptReadingAnchor anchor)
    {
        if (revision != _transcriptRevision || _transcriptViewport is null) return;
        if (TranscriptList.ContainerFromIndex(anchor.ItemIndex) is not FrameworkElement container) return;

        var bounds = container.TransformToVisual(_transcriptViewport)
            .TransformBounds(new Windows.Foundation.Rect(0, 0, container.ActualWidth, container.ActualHeight));
        var offset = Math.Max(0, _transcriptViewport.VerticalOffset + bounds.Top - anchor.Top);
        _transcriptViewport.ChangeView(null, offset, null, disableAnimation: true);
        RefreshTranscriptScrollChrome();
    }
}
