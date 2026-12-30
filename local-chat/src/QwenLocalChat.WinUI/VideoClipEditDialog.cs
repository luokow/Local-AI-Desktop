using System.Globalization;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using QwenLocalChat.Core;
using Windows.Foundation;
using Windows.Storage;
using Windows.UI;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

/// <summary>Show the paused frame initially, then the retained frame at the edited boundary.</summary>
internal sealed class VideoClipEditDialog : ContentDialog
{
    private readonly VideoClipInfo _info;
    private readonly TextBox _start, _end;
    private readonly TextBox[] _edges;
    private readonly CheckBox _mute;
    private readonly Border _shade, _outline;
    private readonly TextBlock _summary = new() { TextWrapping = TextWrapping.Wrap };
    private readonly TextBlock _previewTime;
    private readonly Slider _from, _to;
    private readonly Func<double, double, bool, CancellationToken, Task<(double Seconds, BitmapImage Image)>> _readCut;
    private readonly CancellationToken _operation;
    private CancellationTokenSource? _pending;
    private Task _refresh = Task.CompletedTask;
    private readonly DispatcherQueueTimer _previewTimer;
    private bool _previewTimerScheduled;
    private bool _scrubbingSlider;
    private double _requestedStart, _requestedEnd;
    private bool _requestedLast;
    private int _previewVersion, _pendingVersion;
    private PreviewState _previewState;
    private readonly List<PreviewFrame> _previewCache = [];
    private bool _syncTime;
    private bool _startMarked, _endMarked;
    private readonly Image _image = new() { Stretch = Stretch.Fill };
    private Point? _dragStart;
    private bool _updating;
    public VideoClipChanges? Changes { get; private set; }

    private enum PreviewState { Unchecked, Checking, Ready, Unavailable }
    private sealed record PreviewFrame(double Start, double End, bool Last, double Seconds, BitmapImage Image);

    public VideoClipEditDialog(VideoClipInfo info,
        Func<double, double, bool, CancellationToken, Task<(double Seconds, BitmapImage Image)>> readCut,
        CancellationToken operation)
    {
        _info = info;
        _readCut = readCut;
        _operation = operation;
        _previewTimer = DispatcherQueue.CreateTimer();
        _previewTimer.Interval = TimeSpan.FromMilliseconds(55);
        _previewTimer.IsRepeating = false;
        _previewTimer.Tick += (_, _) =>
        {
            _previewTimerScheduled = false;
            StartPreviewRequest();
        };
        ReadingTypography.SetInterfaceSize(_summary, 13);
        Style = (Style)Application.Current.Resources["ProductDialogStyle"];
        Title = Pick("剪辑成片", "Edit clip");
        PrimaryButtonText = Pick("另存为新版本", "Save new version");
        CloseButtonText = Pick("取消", "Cancel");
        IsPrimaryButtonEnabled = false;
        var body = new StackPanel { Spacing = 6, MaxWidth = 380 };
        // Larger UI text can make the crop controls taller than a short window.
        // Keep the action buttons reachable without shrinking the frame preview or
        // hiding the validation summary below the dialog edge.
        Content = new ScrollViewer
        {
            Style = (Style)Application.Current.Resources["FormScrollViewerStyle"],
            Content = body,
            MaxHeight = 420,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
        };
        var picture = new Grid { HorizontalAlignment = HorizontalAlignment.Center };
        var scale = Math.Min(310d / info.Width, 154d / info.Height);
        picture.Width = info.Width * scale;
        picture.Height = info.Height * scale;
        _shade = new Border { IsHitTestVisible = false, BorderBrush = new SolidColorBrush(Color.FromArgb(158, 0, 0, 0)) };
        _outline = new Border { IsHitTestVisible = false, BorderThickness = new Thickness(1.5),
            BorderBrush = new SolidColorBrush(Color.FromArgb(255, 255, 255, 255)) };
        picture.Children.Add(_image);
        picture.Children.Add(_shade);
        picture.Children.Add(_outline);
        picture.PointerPressed += (_, e) =>
        {
            var p = e.GetCurrentPoint(picture);
            if (!p.Properties.IsLeftButtonPressed || !picture.CapturePointer(e.Pointer)) return;
            _dragStart = p.Position;
            e.Handled = true;
        };
        picture.PointerMoved += (_, e) =>
        {
            if (_dragStart is not { } anchor) return;
            var here = e.GetCurrentPoint(picture).Position;
            if (Math.Abs(here.X - anchor.X) < 3 || Math.Abs(here.Y - anchor.Y) < 3) return;
            int ToEven(double position, int max) => Math.Clamp((int)Math.Round(position / scale / 2) * 2, 0, max);
            SetMargins(ToEven(Math.Min(anchor.X, here.X), info.Width), ToEven(Math.Min(anchor.Y, here.Y), info.Height),
                info.Width - ToEven(Math.Max(anchor.X, here.X), info.Width),
                info.Height - ToEven(Math.Max(anchor.Y, here.Y), info.Height));
        };
        picture.PointerReleased += (_, e) => { _dragStart = null; picture.ReleasePointerCapture(e.Pointer); };
        picture.PointerCaptureLost += (_, _) => _dragStart = null;
        picture.SizeChanged += (_, _) => ValidateEdit();
        body.Children.Add(picture);
        var at = Seconds(info.FrameSeconds);
        var length = Seconds(info.DurationSeconds);
        _previewTime = new TextBlock { Text = IsEnglish
            ? $"Paused at {at} / {length} s   ·   Drag to crop"
            : $"当前帧 {at} / {length} 秒   ·   在图上拖选保留区域", Style = (Style)Application.Current.Resources["ComposerMetaTextStyle"],
            TextAlignment = TextAlignment.Center, TextWrapping = TextWrapping.Wrap };
        AutomationProperties.SetAutomationId(_previewTime, "ClipPreviewTime");
        AutomationProperties.SetAutomationId(_image, "ClipPreviewImage");
        body.Children.Add(_previewTime);
        _start = Field("ClipStart", Pick("起点（秒）", "Start (s)"), "0");
        _end = Field("ClipEnd", Pick("终点（秒）", "End (s)"), length);
        body.Children.Add(Row(_start, _end));
        _from = CutSlider("ClipStartSlider", Pick("起点（秒）", "Start (s)"), 0, _start);
        _to = CutSlider("ClipEndSlider", Pick("终点（秒）", "End (s)"), info.DurationSeconds, _end);
        body.Children.Add(Row(_from, _to));
        body.Children.Add(Row(ActionButton("ClipMarkIn", Pick("从暂停帧开始", "From paused frame"), () => SetBoundary(_start, info.FrameSeconds, marked: true)),
            ActionButton("ClipMarkOut", Pick("到暂停帧之前", "Before paused frame"), () => SetBoundary(_end, info.FrameSeconds, marked: true))));
        _edges = [Field("ClipLeft", Pick("左", "Left"), "0"), Field("ClipTop", Pick("上", "Top"), "0"),
            Field("ClipRight", Pick("右", "Right"), "0"), Field("ClipBottom", Pick("下", "Bottom"), "0")];
        body.Children.Add(new TextBlock { Style = (Style)Application.Current.Resources["DialogBodyTextStyle"], Text = Pick("裁去边缘（像素）", "Remove from edges (px)"), FontWeight = Microsoft.UI.Text.FontWeights.SemiBold });
        body.Children.Add(Row(_edges));
        _mute = new CheckBox { Content = info.HasAudio ? Pick("去掉声音", "Mute") : Pick("原片无音轨", "No audio track"),
            IsEnabled = info.HasAudio, MinWidth = 0 };
        ReadingTypography.SetInterfaceSize(_mute, 14);
        AutomationProperties.SetAutomationId(_mute, "ClipMute");
        body.Children.Add(Row(_mute, ActionButton("ClipReset", Pick("恢复原画幅", "Reset crop"), () => SetMargins(0, 0, 0, 0))));
        AutomationProperties.SetAutomationId(_summary, "ClipSummary");
        AutomationProperties.SetLiveSetting(_summary, Microsoft.UI.Xaml.Automation.Peers.AutomationLiveSetting.Polite);
        body.Children.Add(_summary);
        foreach (var field in _edges) field.TextChanged += (_, _) => ValidateEdit();
        // TextChanging runs during the assignment. TextChanged can arrive after a later marker click.
        _start.TextChanging += (_, _) => { if (!_syncTime) _startMarked = false; };
        _end.TextChanging += (_, _) => { if (!_syncTime) _endMarked = false; };
        _start.TextChanged += (_, _) => BoundaryChanged(false);
        _end.TextChanged += (_, _) => BoundaryChanged(true);
        _mute.Checked += (_, _) => ValidateEdit();
        _mute.Unchecked += (_, _) => ValidateEdit();
        ValidateEdit();
    }

    public static async Task<BitmapImage> ReadImageAsync(string path)
    {
        var file = await StorageFile.GetFileFromPathAsync(path);
        using var stream = await file.OpenReadAsync();
        var image = new BitmapImage();
        await image.SetSourceAsync(stream);
        return image;
    }

    public async Task<ContentDialogResult> ShowEditAsync(string path)
    {
        _image.Source = await ReadImageAsync(path);
        _operation.ThrowIfCancellationRequested();
        try { return await ShowAsync(); }
        finally
        {
            _scrubbingSlider = false;
            _previewTimer.Stop();
            _previewTimerScheduled = false;
            _pending?.Cancel();
            await _refresh;
        }
    }

    private Slider CutSlider(string id, string name, double value, TextBox field)
    {
        var slider = new Slider { Minimum = 0, Maximum = _info.DurationSeconds, Value = value,
            StepFrequency = 0.001, SmallChange = 0.01, LargeChange = 0.1, MinWidth = 0 };
        AutomationProperties.SetAutomationId(slider, id);
        AutomationProperties.SetName(slider, name);
        slider.ValueChanged += (_, e) =>
        {
            if (!_syncTime) SetBoundary(field, e.NewValue);
        };
        slider.AddHandler(UIElement.PointerPressedEvent, new PointerEventHandler((_, _) => _scrubbingSlider = true), true);
        slider.AddHandler(UIElement.PointerReleasedEvent, new PointerEventHandler((_, _) => FinishSliderScrub()), true);
        slider.AddHandler(UIElement.PointerCaptureLostEvent, new PointerEventHandler((_, _) => FinishSliderScrub()), true);
        return slider;
    }

    private void SetBoundary(TextBox field, double seconds, bool marked = false)
    {
        var last = field == _end;
        var wasMarked = last ? _endMarked : _startMarked;
        if (last) _endMarked = marked;
        else _startMarked = marked;
        var text = Seconds(seconds);
        if (field.Text == text)
        {
            // A typed 0.542 and a marker at 13/24 display alike but may retain different frames.
            if (wasMarked != marked) BoundaryChanged(last);
            return;
        }
        _syncTime = true;
        try { field.Text = text; }
        finally { _syncTime = false; }
    }

    private void BoundaryChanged(bool last)
    {
        if (!ReadTime(_start, out var start) || !ReadTime(_end, out var end)
            || start >= end || end > _info.DurationSeconds + 0.000001)
        {
            ++_previewVersion;
            _previewTimer.Stop();
            _previewTimerScheduled = false;
            _pending?.Cancel();
            _previewState = PreviewState.Unavailable;
            ValidateEdit();
            _previewTime.Text = Pick("时间范围无效", "Invalid time range");
            return;
        }
        _syncTime = true;
        try { _from.Value = start; _to.Value = end; }
        finally { _syncTime = false; }
        _requestedStart = start;
        _requestedEnd = end;
        _requestedLast = last;
        _previewState = PreviewState.Checking;
        ++_previewVersion;
        ValidateEdit();
        _previewTime.Text = FindingPreviewText(start, end);
        if (_scrubbingSlider)
        {
            if (!_previewTimerScheduled)
            {
                _previewTimerScheduled = true;
                _previewTimer.Start();
            }
            return;
        }
        StartPreviewRequest();
    }

    private void FinishSliderScrub()
    {
        if (!_scrubbingSlider) return;
        _scrubbingSlider = false;
        _previewTimer.Stop();
        _previewTimerScheduled = false;
        if (_pending == null || _pendingVersion != _previewVersion) StartPreviewRequest();
    }

    private void StartPreviewRequest()
    {
        if (_previewState != PreviewState.Checking || _operation.IsCancellationRequested) return;
        // Let one decoder finish while the thumb is moving. Its frame gives
        // useful progress feedback, then this method starts the latest edge.
        if (_scrubbingSlider && _pending is not null) return;
        _pending?.Cancel();
        if (TryUseCachedPreview(_requestedStart, _requestedEnd, _requestedLast)) return;
        var request = CancellationTokenSource.CreateLinkedTokenSource(_operation);
        _pending = request;
        _pendingVersion = _previewVersion;
        _refresh = RefreshCutAsync(_refresh, request, _requestedStart, _requestedEnd, _requestedLast, _previewVersion, _scrubbingSlider);
    }

    private async Task RefreshCutAsync(Task previous, CancellationTokenSource request, double start, double end, bool last, int version, bool allowIntermediate)
    {
        try
        {
            // Retire the old decoder before starting another one during a drag.
            await previous;
            request.Token.ThrowIfCancellationRequested();
            var frame = await _readCut(start, end, last, request.Token);
            if (!IsCurrentRequest(request, start, end, version))
            {
                // During a physical drag this is intentionally an older edge.
                // It may update the picture, but never the validated save state.
                if (!allowIntermediate || !_scrubbingSlider || request.IsCancellationRequested) return;
                _image.Source = frame.Image;
                RememberPreview(start, end, last, frame);
                var intermediate = Seconds(frame.Seconds);
                _previewTime.Text = PreviewFrameText(last, intermediate, _requestedStart, _requestedEnd, preview: true);
                return;
            }
            _image.Source = frame.Image;
            RememberPreview(start, end, last, frame);
            _previewState = PreviewState.Ready;
            ValidateEdit();
            _previewTime.Text = PreviewFrameText(last, Seconds(frame.Seconds), start, end);
        }
        catch (OperationCanceledException) when (request.IsCancellationRequested) { }
        catch (Exception error) when (error is not OutOfMemoryException)
        {
            if (!IsCurrentRequest(request, start, end, version)) return;
            _previewState = PreviewState.Unavailable;
            ValidateEdit();
            _previewTime.Text = error.Message == "bad-range"
                ? Pick("区间内没有画面，请扩大范围。", "No frame in this interval. Extend the selection.")
                : Pick("无法预览此切点。", "Cannot preview this cut.");
        }
        finally
        {
            var retiredCurrent = ReferenceEquals(_pending, request);
            if (retiredCurrent) _pending = null;
            request.Dispose();
            if (retiredCurrent && _scrubbingSlider
                && _previewState == PreviewState.Checking)
                StartPreviewRequest();
        }
    }

    private bool IsCurrentRequest(CancellationTokenSource request, double start, double end, int version)
        => !request.IsCancellationRequested && ReferenceEquals(_pending, request) && version == _previewVersion
            && start == _requestedStart && end == _requestedEnd;

    private bool TryUseCachedPreview(double start, double end, bool last)
    {
        var index = _previewCache.FindIndex(item => item.Start == start && item.End == end && item.Last == last);
        if (index < 0) return false;
        var frame = _previewCache[index];
        _previewCache.RemoveAt(index);
        _previewCache.Add(frame);
        _image.Source = frame.Image;
        _previewState = PreviewState.Ready;
        ValidateEdit();
        _previewTime.Text = PreviewFrameText(last, Seconds(frame.Seconds), start, end);
        return true;
    }

    private void RememberPreview(double start, double end, bool last, (double Seconds, BitmapImage Image) frame)
    {
        _previewCache.RemoveAll(item => item.Start == start && item.End == end && item.Last == last);
        _previewCache.Add(new PreviewFrame(start, end, last, frame.Seconds, frame.Image));
        if (_previewCache.Count > 4) _previewCache.RemoveAt(0);
    }

    private static TextBox Field(string id, string name, string initial)
    {
        var box = new TextBox { MinWidth = 0, Header = name, Text = initial, MaxLength = 12 };
        AutomationProperties.SetAutomationId(box, id);
        AutomationProperties.SetName(box, name);
        return box;
    }

    private static Button ActionButton(string id, string name, Action action)
    {
        var button = new Button { Content = new TextBlock { Text = name, TextWrapping = TextWrapping.Wrap, TextAlignment = TextAlignment.Center }, Style = (Style)Application.Current.Resources["ToolbarButtonStyle"], HorizontalAlignment = HorizontalAlignment.Stretch, MinWidth = 0 };
        AutomationProperties.SetName(button, name);
        AutomationProperties.SetAutomationId(button, id);
        button.Click += (_, _) => action();
        return button;
    }

    private static Grid Row(params FrameworkElement[] items)
    {
        var row = new Grid { ColumnSpacing = 8 };
        foreach (var item in items)
        {
            Grid.SetColumn(item, row.ColumnDefinitions.Count);
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.Children.Add(item);
        }
        return row;
    }

    private static string Seconds(double value) => value.ToString("0.###", CultureInfo.InvariantCulture);

    private static string FindingPreviewText(double start, double end)
    {
        var duration = Seconds(end - start);
        return Pick($"正在定位画面… · 保留 {duration} 秒", $"Finding frame… · keeping {duration} s");
    }

    private static string PreviewFrameText(bool last, string frame, double start, double end, bool preview = false)
    {
        var duration = Seconds(end - start);
        return last
            ? Pick($"{(preview ? "预览" : "保留")}末帧 {frame} 秒 · 时长 {duration} 秒",
                preview ? $"Preview last frame {frame} s · {duration} s kept" : $"Last kept frame {frame} s · {duration} s kept")
            : Pick($"{(preview ? "预览" : "保留")}首帧 {frame} 秒 · 时长 {duration} 秒",
                preview ? $"Preview first frame {frame} s · {duration} s kept" : $"First kept frame {frame} s · {duration} s kept");
    }

    private void SetMargins(int left, int top, int right, int bottom)
    {
        _updating = true;
        int[] values = [left, top, right, bottom];
        for (var i = 0; i < _edges.Length; i++) _edges[i].Text = values[i].ToString(CultureInfo.InvariantCulture);
        _updating = false;
        ValidateEdit();
    }

    private bool ReadTime(TextBox field, out double seconds)
    {
        var value = field.Text;
        if (!double.TryParse(value.Trim().Replace(',', '.'), NumberStyles.AllowDecimalPoint,
            CultureInfo.InvariantCulture, out seconds) || !double.IsFinite(seconds)) return false;
        if (field == _end ? _endMarked : _startMarked) seconds = _info.FrameSeconds;
        else if (value == Seconds(_info.DurationSeconds)) seconds = _info.DurationSeconds;
        return true;
    }

    private void ValidateEdit()
    {
        if (_updating) return;
        Changes = null;
        IsPrimaryButtonEnabled = false;
        int[] edges = new int[4];
        for (var i = 0; i < 4; i++)
        {
            if (!int.TryParse(_edges[i].Text.Trim(), NumberStyles.None, CultureInfo.InvariantCulture, out edges[i])
                || edges[i] > (i % 2 == 0 ? _info.Width : _info.Height))
            {
                _summary.Text = Pick("裁去的像素须为范围内的非负整数。", "Enter a valid pixel count for each edge.");
                return;
            }
        }
        var w = _info.Width - edges[0] - edges[2];
        var h = _info.Height - edges[1] - edges[3];
        if (w < 2 || h < 2 || w % 2 != 0 || h % 2 != 0)
        {
            _summary.Text = Pick("保留画面的宽和高都须为正偶数。", "Keep a positive, even width and height.");
            return;
        }
        var scale = _image.ActualWidth / _info.Width;
        _outline.Margin = _shade.BorderThickness = new Thickness(edges[0] * scale, edges[1] * scale, edges[2] * scale, edges[3] * scale);
        if (!ReadTime(_start, out var start) || !ReadTime(_end, out var end)
            || start >= end || end > _info.DurationSeconds + 0.000001)
        {
            _summary.Text = Pick("起点须早于终点，终点不能超过原片时长。", "Start must be before the end and within the clip.");
            return;
        }
        var mute = _mute.IsChecked == true;
        var change = new VideoClipChanges(mute, start, end >= _info.DurationSeconds ? null : end,
            edges[0], edges[1], edges[2], edges[3]);
        if (!change.Cropped && !change.Trimmed && !mute)
        {
            _summary.Text = Pick("调整时间或画面，原片会保留。", "Adjust the cut or crop. Your original is kept.");
            return;
        }
        _summary.Text = $"{w} × {h}   ·   {Seconds(end - start)} " + Pick("秒", "s")
            + (mute || !_info.HasAudio ? Pick("   ·   无声", "   ·   Silent") : Pick("   ·   保留原声", "   ·   With audio"));
        if (change.Trimmed && (_previewState != PreviewState.Ready || start != _requestedStart || end != _requestedEnd))
            return;
        Changes = change;
        IsPrimaryButtonEnabled = true;
    }
}
