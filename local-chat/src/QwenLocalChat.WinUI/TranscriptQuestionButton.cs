using System.Numerics;
using Microsoft.UI.Input;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Windows.UI.ViewManagement;

namespace QwenLocalChat_WinUI;

/// <summary>A prompt marker with a fixed hit target while its ink changes size.</summary>
internal sealed class TranscriptQuestionButton : Button
{
    private const int NeighborCount = 3;
    private static readonly UISettings SystemSettings = new();
    private readonly Border _mark = new()
    {
        Width = 26, Height = 2, CornerRadius = new CornerRadius(1),
        CenterPoint = new Vector3(26, 1, 0),
        IsHitTestVisible = false,
    };
    private readonly Vector3Transition? _scaleTransition;
    private bool _isCurrent;
    private bool _pointerOver;
    internal int NavigatorIndex { get; init; }
    internal Func<TranscriptQuestionButton?>? ReadScrubTarget { get; init; }
    private uint? _scrubPointerId;
    private int _distance = NeighborCount + 1;
    private Microsoft.UI.Dispatching.DispatcherQueueTimer? _previewTimer;
    private ToolTip? _preview;

    internal event PointerEventHandler? ScrubPointerPressed;
    internal event PointerEventHandler? ScrubPointerMoved;
    internal event Func<TranscriptQuestionButton, PointerRoutedEventArgs, bool>? ScrubPointerReleased;
    internal event PointerEventHandler? ScrubPointerCanceled;
    internal event PointerEventHandler? ScrubPointerCaptureLost;
    internal event EventHandler? ScrubMouseClick;

    public TranscriptQuestionButton()
    {
        Content = _mark;
        _mark.Scale = new Vector3(6f / 26, 1, 1);
        if (SystemSettings.AnimationsEnabled)
        {
            _scaleTransition = new Vector3Transition { Duration = TimeSpan.FromMilliseconds(160) };
            _mark.ScaleTransition = _scaleTransition;
        }
        PointerEntered += (_, _) => { _pointerOver = true; UpdateInteraction(); };
        PointerExited += (_, _) => { _pointerOver = false; UpdateInteraction(); };
        GotFocus += (_, _) => UpdateInteraction();
        LostFocus += (_, _) => UpdateInteraction();
        Unloaded += (_, _) => { _pointerOver = false; ClosePreview(); };
        UpdateMark();
    }

    protected override void OnPointerPressed(PointerRoutedEventArgs e)
    {
        if (!IsLeftMouse(e)) { base.OnPointerPressed(e); return; }
        if (!CapturePointer(e.Pointer)) { base.OnPointerPressed(e); return; }
        _scrubPointerId = e.Pointer.PointerId;
        Focus(FocusState.Pointer);
        ClosePreview();
        ScrubPointerPressed?.Invoke(this, e);
        e.Handled = true;
    }

    protected override void OnPointerMoved(PointerRoutedEventArgs e)
    {
        if (_scrubPointerId != e.Pointer.PointerId) { base.OnPointerMoved(e); return; }
        ScrubPointerMoved?.Invoke(this, e);
        e.Handled = true;
    }

    protected override void OnPointerReleased(PointerRoutedEventArgs e)
    {
        if (_scrubPointerId != e.Pointer.PointerId) { base.OnPointerReleased(e); return; }
        _scrubPointerId = null;
        var scrubbed = ScrubPointerReleased?.Invoke(this, e) == true;
        var point = e.GetCurrentPoint(this).Position;
        if (!scrubbed && point.X >= 0 && point.X <= ActualWidth && point.Y >= 0 && point.Y <= ActualHeight)
            ScrubMouseClick?.Invoke(this, EventArgs.Empty);
        e.Handled = true;
    }

    protected override void OnPointerCanceled(PointerRoutedEventArgs e)
    {
        if (_scrubPointerId != e.Pointer.PointerId) { base.OnPointerCanceled(e); return; }
        _scrubPointerId = null;
        ScrubPointerCanceled?.Invoke(this, e);
        e.Handled = true;
    }

    protected override void OnPointerCaptureLost(PointerRoutedEventArgs e)
    {
        if (_scrubPointerId != e.Pointer.PointerId) { base.OnPointerCaptureLost(e); return; }
        _scrubPointerId = null;
        ScrubPointerCaptureLost?.Invoke(this, e);
        e.Handled = true;
    }

    private static bool IsLeftMouse(PointerRoutedEventArgs e)
        => e.Pointer.PointerDeviceType == PointerDeviceType.Mouse && e.GetCurrentPoint(null).Properties.IsLeftButtonPressed;

    public void SetPreview(int number, string text)
    {
        var title = UiLanguage.IsEnglish ? $"Prompt {number}" : $"提问 {number}";
        var preview = text.Trim();
        if (preview.Length > 240)
        {
            var end = char.IsHighSurrogate(preview[239]) ? 239 : 240;
            preview = preview[..end] + "…";
        }
        _preview = new ToolTip
        {
            Content = $"{title}\n{preview}",
            ContentTemplate = (DataTemplate)Application.Current.Resources["TranscriptPreviewTextTemplate"],
            MaxWidth = 320, Padding = new Thickness(12, 8, 12, 8),
            Placement = PlacementMode.Left, PlacementTarget = this,
            Background = (Brush)Application.Current.Resources["RaisedBrush"],
            Foreground = (Brush)Application.Current.Resources["TextPrimaryBrush"],
            BorderBrush = (Brush)Application.Current.Resources["BorderBrush"],
        };
        ToolTipService.SetPlacement(this, PlacementMode.Left);
        ToolTipService.SetToolTip(this, _preview);
    }

    private void UpdateInteraction()
    {
        UpdateNeighbors();
        if (_preview is null || _scrubPointerId.HasValue || ReadScrubTarget?.Invoke() is not null
            || !_pointerOver && FocusState != FocusState.Keyboard)
        {
            ClosePreview();
            return;
        }
        if (_preview.IsOpen) return;
        if (_previewTimer is null)
        {
            _previewTimer = DispatcherQueue.CreateTimer();
            _previewTimer.Interval = TimeSpan.FromMilliseconds(150);
            _previewTimer.IsRepeating = false;
            _previewTimer.Tick += (_, _) =>
            {
                if (IsLoaded && !_scrubPointerId.HasValue && ReadScrubTarget?.Invoke() is null
                    && (_pointerOver || FocusState == FocusState.Keyboard))
                    _preview.IsOpen = true;
            };
        }
        _previewTimer.Start();
    }

    private void ClosePreview()
    {
        _previewTimer?.Stop();
        if (_preview?.IsOpen == true) _preview.IsOpen = false;
    }

    public bool IsCurrent
    {
        get => _isCurrent;
        set
        {
            if (_isCurrent == value) return;
            _isCurrent = value;
            AutomationProperties.SetItemStatus(this,
                value ? UiLanguage.Pick("当前提问", "Current prompt") : string.Empty);
            UpdateMark(ReadScrubTarget?.Invoke() is not null);
        }
    }

    internal void RefreshScrubFeedback()
    {
        ClosePreview();
        UpdateNeighbors(immediate: true);
    }

    private void UpdateNeighbors(bool immediate = false)
    {
        if (Parent is not StackPanel panel) return;
        var children = panel.Children;
        var center = NavigatorIndex;
        var scrubCenter = ReadScrubTarget?.Invoke()?.NavigatorIndex;
        for (var i = Math.Max(0, center - NeighborCount); i <= Math.Min(children.Count - 1, center + NeighborCount); i++)
        {
            if (children[i] is not TranscriptQuestionButton mark) continue;
            var distance = NeighborCount + 1;
            if (scrubCenter is int activeIndex)
            {
                distance = Math.Min(Math.Abs(activeIndex - i), NeighborCount + 1);
            }
            else
            {
                for (var j = Math.Max(0, i - NeighborCount); j <= Math.Min(children.Count - 1, i + NeighborCount); j++)
                    if (children[j] is TranscriptQuestionButton near && (near._pointerOver || near.FocusState == FocusState.Keyboard))
                        distance = Math.Min(distance, Math.Abs(j - i));
            }
            if (mark._distance == distance) continue;
            mark._distance = distance;
            mark.UpdateMark(immediate);
        }
    }

    private void UpdateMark(bool immediate = false)
    {
        var length = _distance switch { 0 => 26, 1 => 20, 2 => 14, 3 => 10, _ => 6 };
        var scale = new Vector3(Math.Max(length, _isCurrent ? 14 : 6) / 26f, 1, 1);
        if (immediate && _scaleTransition is not null)
        {
            _mark.ScaleTransition = null;
            _mark.Scale = scale;
            _mark.ScaleTransition = _scaleTransition;
        }
        else _mark.Scale = scale;
        var brush = _isCurrent ? "ChapterKickerBrush" : _distance == 0 ? "TextPrimaryBrush" : "TextMutedBrush";
        _mark.Background = (Brush)Application.Current.Resources[brush];
    }
}
