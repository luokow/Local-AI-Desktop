using System.Globalization;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using QwenLocalChat.Core;
using Windows.Foundation;
using Microsoft.UI;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

/// <summary>Manual keyframes; no tracking is inferred from a single frame.</summary>
internal sealed class VideoSignDialog : ContentDialog
{
    private readonly VideoClipInfo _info;
    private readonly Func<double,CancellationToken,Task<(double Seconds,BitmapImage Image)>> _readFrame;
    private readonly Func<Task<string?>> _pickImage;
    private readonly CancellationToken _operation;
    private readonly Image _image = new() { Stretch = Stretch.Fill };
    private readonly Border _box = new() { BorderBrush = new SolidColorBrush(Colors.LimeGreen), BorderThickness = new Thickness(2), IsHitTestVisible = false };
    private readonly Border _occluder = new() { BorderBrush = new SolidColorBrush(Colors.OrangeRed), BorderThickness = new Thickness(2), IsHitTestVisible = false };
    private readonly Grid _canvas = new();
    private readonly TextBox _start, _end, _time, _text;
    private readonly TextBox _position = Field("VideoSignPosition", Pick("字牌（左 上 宽 高，像素）", "Sign (left top width height in pixels)"), "");
    private readonly TextBox _foreground = Field("VideoSignForeground", Pick("遮挡（可选，同上）", "Occlusion (optional, same format)"), "");
    private bool _boxChanged, _showingPosition;
    private readonly ComboBox _mode;
    private readonly CheckBox _backplate;
    private readonly TextBlock _status = new() { TextWrapping = TextWrapping.Wrap };
    private readonly List<VideoSignKey> _keys = [];
    private readonly ListView _list = new() { MaxHeight = 120 };
    private VideoSignBox? _current, _currentOcclusion;
    private Point? _anchor;
    private string? _logo, _logoHash;
    private bool _reading;
    private Task? _pendingFrame;
    private double _loadedTime;
    private readonly string _sourceId;
    public VideoSignEdit? Sign { get; private set; }

    public VideoSignDialog(VideoClipInfo info, Func<double,CancellationToken,Task<(double Seconds,BitmapImage Image)>> readFrame,
        Func<Task<string?>> pickImage, CancellationToken operation, string sourceId, VideoSignEdit? existing = null)
    {
        _info = info; _readFrame = readFrame; _pickImage = pickImage; _operation = operation; _loadedTime = info.FrameSeconds; _sourceId = sourceId;
        if (existing != null) { _keys.AddRange(existing.Keys); _logo = existing.LogoPath; _logoHash = existing.LogoSha256; }
        Style = (Style)Application.Current.Resources["ProductDialogStyle"];
        Title = Pick("修正字牌或标志", "Edit a sign or logo");
        PrimaryButtonText = Pick("另存新版", "Save new version"); CloseButtonText = Pick("取消", "Cancel");
        DefaultButton = ContentDialogButton.Close;
        AutomationProperties.SetAutomationId(this, "VideoSignDialog");
        var body = new StackPanel { Spacing = 8, MaxWidth = 420 };
        Content = new ScrollViewer { Content = body, MaxHeight = 480, VerticalScrollBarVisibility = ScrollBarVisibility.Auto };
        var scale = Math.Min(360d / info.Width, 190d / info.Height);
        _canvas.Width = info.Width * scale; _canvas.Height = info.Height * scale;
        _canvas.HorizontalAlignment = HorizontalAlignment.Center;
        _canvas.Children.Add(_image); _canvas.Children.Add(_box); _canvas.Children.Add(_occluder);
        _position.MaxLength = _foreground.MaxLength = 80;
        _position.TextChanging += (_, _) => ReadPosition(false);
        _foreground.TextChanging += (_, _) => ReadPosition(true);
        RestoreBoxes();
        _mode = new ComboBox { Header = Pick("拖框用途", "Drag to select"), HorizontalAlignment = HorizontalAlignment.Stretch };
        _mode.Items.Add(Pick("字牌位置", "Sign position")); _mode.Items.Add(Pick("前景遮挡", "Foreground occlusion")); _mode.SelectedIndex = 0;
        _canvas.PointerPressed += (_, e) =>
        {
            if (_reading) return;
            var p = e.GetCurrentPoint(_canvas); if (!p.Properties.IsLeftButtonPressed || !_canvas.CapturePointer(e.Pointer)) return;
            _anchor = p.Position; e.Handled = true;
        };
        _canvas.PointerReleased += (_, e) =>
        {
            if (_anchor is not { } a) return;
            var b = e.GetCurrentPoint(_canvas).Position; _anchor = null; _canvas.ReleasePointerCapture(e.Pointer);
            double l = Math.Clamp(Math.Min(a.X,b.X)/_canvas.Width,0,1), t = Math.Clamp(Math.Min(a.Y,b.Y)/_canvas.Height,0,1);
            double r = Math.Clamp(Math.Max(a.X,b.X)/_canvas.Width,0,1), d = Math.Clamp(Math.Max(a.Y,b.Y)/_canvas.Height,0,1);
            if (r-l < .005 || d-t < .005) return;
            var rect = new VideoSignBox(l,t,r-l,d-t);
            if (_mode.SelectedIndex == 1) _currentOcclusion = rect; else _current = rect;
            _boxChanged = true;
            ShowPosition(_mode.SelectedIndex == 1);
            ShowBounds();
        };
        _canvas.PointerCaptureLost += (_, _) => _anchor = null;
        AutomationProperties.SetAutomationId(_canvas, "VideoSignCanvas"); body.Children.Add(_canvas);
        body.Children.Add(new TextBlock { Text = Pick("手动校准：读取时刻后拖框。绿色为字牌，橙色为前景遮挡；关键帧之间线性移动，不是自动跟踪。", "Manual placement: load a time and drag. Green is the sign, orange is a foreground occluder; positions interpolate between keys, not automatic tracking."), TextWrapping = TextWrapping.Wrap });
        _start = Field("VideoSignStart",Pick("开始（秒）", "Start (s)"),(existing?.Start ?? 0).ToString("0.###",CultureInfo.InvariantCulture));
        _end = Field("VideoSignEnd",Pick("结束（秒）", "End (s)"), (existing?.End ?? info.DurationSeconds).ToString("0.###",CultureInfo.InvariantCulture));
        _time = Field("VideoSignTime",Pick("当前时刻（秒）", "Current time (s)"),info.FrameSeconds.ToString("0.###",CultureInfo.InvariantCulture));
        _text = Field("VideoSignText",Pick("字牌文字（或选 PNG 标志）", "Sign text (or select PNG logo)"),existing?.Text ?? "");
        _text.MaxLength = 80;
        body.Children.Add(_start); body.Children.Add(_end); body.Children.Add(_time);
        var load = Button("VideoSignReadFrame",Pick("读取这一帧", "Load frame"));
        load.Click += async (_, _) =>
        {
            if (_reading || !Number(_time,out var t) || t < 0 || t >= _info.DurationSeconds) { _status.Text = Pick("请输入片内时刻。", "Enter a time within the clip."); return; }
            _reading = true; load.IsEnabled = false; _list.IsEnabled = false;
            try { var pending = _readFrame(t,_operation); _pendingFrame = pending; var frame = await pending; _loadedTime = frame.Seconds; _image.Source = frame.Image;
                _time.Text = frame.Seconds.ToString("0.###",CultureInfo.InvariantCulture);
                RestoreBoxes();
                _status.Text = Pick($"已读取 {frame.Seconds:0.###} 秒；请拖框。", $"Loaded {frame.Seconds:0.###} s; drag a box."); }
            catch (OperationCanceledException) { }
            catch (Exception) { _status.Text = Pick("无法读取该帧。", "Could not load that frame."); }
            finally { _reading = false; load.IsEnabled = true; _list.IsEnabled = true; }
        };
        body.Children.Add(load);
        AutomationProperties.SetAutomationId(_mode, "VideoSignDrawMode"); body.Children.Add(_mode);
        body.Children.Add(new TextBlock { TextWrapping = TextWrapping.Wrap, Text = Pick(
            $"也可按原画 {info.Width} × {info.Height} 输入坐标，用空格分隔。", $"Or enter space-separated coordinates for the {info.Width} × {info.Height} frame.") });
        body.Children.Add(_position); body.Children.Add(_foreground);
        var clearOcclusion = Button("VideoSignClearOcclusion",Pick("清除当前遮挡框", "Clear current occlusion"));
        clearOcclusion.Click += (_, _) => _foreground.Text = ""; body.Children.Add(clearOcclusion);
        body.Children.Add(_text);
        var pick = Button("VideoSignLogo",Pick("选择 PNG 标志", "Choose PNG logo"));
        pick.Click += async (_, _) =>
        {
            var path = await _pickImage(); if (path == null) return;
            try
            {
                if (!string.Equals(Path.GetExtension(path),".png",StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException();
                var hash = await VideoVersionFiles.DigestAsync(path,_operation); _logo = path; _logoHash = hash;
                _text.Text = ""; _status.Text = Pick("已选择标志：", "Logo selected: ") + Path.GetFileName(path);
            }
            catch (Exception) { _status.Text = Pick("无法读取 PNG 标志。", "Could not read the PNG logo."); }
        };
        body.Children.Add(pick);
        var clearLogo = Button("VideoSignClearLogo",Pick("改用文字", "Use text instead"));
        clearLogo.Click += (_, _) => { _logo = _logoHash = null; _status.Text = Pick("请输入文字。", "Enter text."); }; body.Children.Add(clearLogo);
        _backplate = new CheckBox { Content = Pick("用黑色底遮住旧字", "Cover old text with a black backing"), IsChecked = existing?.Backplate == true };
        AutomationProperties.SetAutomationId(_backplate, "VideoSignBackplate"); body.Children.Add(_backplate);
        var add = Button("VideoSignAddKey",Pick("保存当前时刻与框", "Save this time and boxes"));
        add.Click += (_, _) =>
        {
            if (!string.IsNullOrWhiteSpace(_foreground.Text) && _currentOcclusion == null || !string.IsNullOrWhiteSpace(_position.Text) && _current == null)
            { _status.Text = Pick("请检查框的四个整数，位置和大小须在原画内。", "Check the four integers. Each box must fit the picture."); return; }
            if (_reading || !Number(_time,out var t) || Math.Abs(t-_loadedTime) > .00051 || t < 0 || t > info.DurationSeconds || _current == null)
            { _status.Text = Pick("请先读取该时刻并拖出字牌框。", "Load this time and draw a sign box first."); return; }
            t = _loadedTime;
            _keys.RemoveAll(k => Math.Abs(k.Seconds-t) < .000001); _keys.Add(new(t,_current,_currentOcclusion));
            _keys.Sort((a,b) => a.Seconds.CompareTo(b.Seconds)); RefreshKeys(); _boxChanged = false;
            _status.Text = Pick($"已保存 {t:0.###} 秒的框，共 {_keys.Count} 个关键帧。", $"Saved boxes at {t:0.###} s. Keyframes: {_keys.Count}.");
        };
        body.Children.Add(add); AutomationProperties.SetAutomationId(_list, "VideoSignKeys"); body.Children.Add(_list); RefreshKeys();
        _list.SelectionChanged += async (_, _) =>
        {
            int index = _list.SelectedIndex;
            if (_reading || index < 0 || index >= _keys.Count) return;
            if (_boxChanged) { _list.SelectedIndex = -1; _status.Text = Pick("请先保存当前时刻与框。", "Save the current time and boxes first."); return; }
            var key = _keys[index]; _reading = true; load.IsEnabled = false; _list.IsEnabled = false;
            try
            {
                var pending = _readFrame(key.Seconds,_operation); _pendingFrame = pending; var frame = await pending;
                _loadedTime = frame.Seconds; _time.Text = frame.Seconds.ToString("0.###",CultureInfo.InvariantCulture);
                _image.Source = frame.Image;
                RestoreBoxes(key);
            }
            catch (OperationCanceledException) { }
            catch (Exception) { _status.Text = Pick("无法读取关键帧。", "Could not load the keyframe."); }
            finally { _reading = false; load.IsEnabled = true; _list.IsEnabled = true; }
        };
        var remove = Button("VideoSignRemoveKey",Pick("删除选中关键帧", "Remove selected key"));
        remove.Click += (_, _) => { if (!_reading && _list.SelectedIndex is var i && i >= 0 && i < _keys.Count) { _keys.RemoveAt(i); RefreshKeys(); } }; body.Children.Add(remove);
        AutomationProperties.SetAutomationId(_status, "VideoSignStatus"); body.Children.Add(_status);
        if (existing != null) _status.Text = Pick("已载入上一版关键帧；从未覆盖字牌的原画重新合成。", "Previous keys loaded; the edit will be recomposed from the original picture.") +
            (existing.LogoPath == null ? "" : "  " + Path.GetFileName(existing.LogoPath));
        PrimaryButtonClick += (_, args) =>
        {
            if (_reading || !Number(_start,out var start) || !Number(_end,out var end)) { args.Cancel = true; _status.Text = Pick("请核对时间。", "Check the times."); return; }
            if (_boxChanged) { args.Cancel = true; _status.Text = Pick("请先保存当前时刻与框。", "Save the current time and boxes first."); return; }
            var text = _text.Text.Trim();
            var sign = new VideoSignEdit(text.Length == 0 ? null : text,_logo,_logoHash,start,end,_backplate.IsChecked == true,_keys.ToArray()) { SourceVersionId = _sourceId };
            if (!sign.Valid(info.DurationSeconds)) { args.Cancel = true; _status.Text = Pick("请选择文字或标志，校准范围内的关键帧。", "Choose text or a logo and keys within the time range."); return; }
            Sign = sign;
        };
    }

    public async Task<ContentDialogResult> ShowEditAsync(string frame)
    {
        _image.Source = await VideoClipEditDialog.ReadImageAsync(frame);
        _operation.ThrowIfCancellationRequested();
        try { return await ShowAsync(); }
        finally
        {
            // Keep the owning operation alive until an in-flight frame read releases its temporary file.
            if (_pendingFrame is { } pending)
                try { await pending; } catch (Exception) { }
        }
    }

    private void RestoreBoxes(VideoSignKey? key = null)
    {
        // Loading a saved time by hand must preserve its occlusion just like selecting the key.
        if (_boxChanged) return;
        key ??= _keys.FirstOrDefault(k => Math.Abs(k.Seconds-_loadedTime) < .000001);
        if (key != null)
        {
            _current = key.Box;
            _currentOcclusion = key.Occlusion;
            ShowPosition(false);
            ShowPosition(true);
        }
        ShowBounds();
    }

    private void ReadPosition(bool foreground)
    {
        if (_showingPosition) return;
        var field = foreground ? _foreground : _position;
        var box = VideoSignBox.FromPixels(field.Text, _info.Width, _info.Height);
        if (foreground) _currentOcclusion = box; else _current = box;
        _boxChanged = true;
        // TextChanging must finish before the preview is rearranged.
        DispatcherQueue.TryEnqueue(ShowBounds);
    }

    private void ShowPosition(bool foreground)
    {
        var field = foreground ? _foreground : _position;
        var box = foreground ? _currentOcclusion : _current;
        _showingPosition = true;
        try
        {
            if (box == null) { field.Text = ""; return; }
            var x = Math.Clamp((int)Math.Round(box.X * _info.Width), 0, _info.Width - 1);
            var y = Math.Clamp((int)Math.Round(box.Y * _info.Height), 0, _info.Height - 1);
            var w = Math.Clamp((int)Math.Round(box.Width * _info.Width), 1, _info.Width - x);
            var h = Math.Clamp((int)Math.Round(box.Height * _info.Height), 1, _info.Height - y);
            field.Text = FormattableString.Invariant($"{x} {y} {w} {h}");
        }
        finally { _showingPosition = false; }
    }

    private void ShowBounds()
    {
        void Show(Border border, VideoSignBox? b)
        {
            border.Visibility = b == null ? Visibility.Collapsed : Visibility.Visible;
            if (b == null) return;
            border.HorizontalAlignment = HorizontalAlignment.Left; border.VerticalAlignment = VerticalAlignment.Top;
            border.Margin = new Thickness(b.X*_canvas.Width,b.Y*_canvas.Height,0,0);
            border.Width = b.Width*_canvas.Width; border.Height = b.Height*_canvas.Height;
        }
        Show(_box,_current); Show(_occluder,_currentOcclusion);
    }

    private void RefreshKeys()
    {
        _list.Items.Clear();
        foreach (var key in _keys) _list.Items.Add($"{key.Seconds:0.###} s  {(key.Occlusion == null ? Pick("无遮挡", "No occlusion") : Pick("有遮挡", "Occlusion"))}");
    }

    private static bool Number(TextBox box, out double value) => double.TryParse(box.Text.Trim().Replace(',', '.'), NumberStyles.AllowDecimalPoint,
        CultureInfo.InvariantCulture, out value) && double.IsFinite(value);
    private static TextBox Field(string id,string caption,string initial)
    {
        var field = new TextBox { Header = caption, Text = initial, MinWidth = 0 };
        AutomationProperties.SetAutomationId(field,id); return field;
    }
    private static Button Button(string id,string caption)
    {
        var button = new Button { Content = caption, Style = (Style)Application.Current.Resources["ToolbarButtonStyle"] };
        AutomationProperties.SetAutomationId(button,id); return button;
    }
}
