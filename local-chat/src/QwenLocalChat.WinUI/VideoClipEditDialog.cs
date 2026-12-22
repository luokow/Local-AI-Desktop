using System.Globalization;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using QwenLocalChat.Core;
using Windows.Foundation;
using Windows.Storage;
using Windows.UI;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

/// <summary>One edit, one new version. The image is the decoded frame at the paused time.</summary>
internal sealed class VideoClipEditDialog : ContentDialog
{
    private readonly VideoClipInfo _info;
    private readonly TextBox _start, _end;
    private readonly TextBox[] _edges;
    private readonly CheckBox _mute;
    private readonly Border _shade, _outline;
    private readonly TextBlock _summary = new() { TextWrapping = TextWrapping.Wrap };
    private readonly Image _image = new() { Stretch = Stretch.Fill };
    private Point? _dragStart;
    private bool _updating;
    public VideoClipChanges? Changes { get; private set; }

    public VideoClipEditDialog(VideoClipInfo info)
    {
        _info = info;
        ReadingTypography.SetInterfaceSize(_summary, 13);
        Style = (Style)Application.Current.Resources["ProductDialogStyle"];
        Title = Pick("剪辑成片", "Edit clip");
        PrimaryButtonText = Pick("另存为新版本", "Save new version");
        CloseButtonText = Pick("取消", "Cancel");
        IsPrimaryButtonEnabled = false;
        var body = new StackPanel { Spacing = 10, MaxWidth = 380 };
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
        body.Children.Add(new TextBlock { Text = IsEnglish
            ? $"Paused at {at} / {length} s   ·   Drag to crop"
            : $"当前帧 {at} / {length} 秒   ·   在图上拖选保留区域", Style = (Style)Application.Current.Resources["ComposerMetaTextStyle"],
            TextAlignment = TextAlignment.Center, TextWrapping = TextWrapping.Wrap });
        _start = Field("ClipStart", Pick("起点（秒）", "Start (s)"), "0");
        _end = Field("ClipEnd", Pick("终点（秒）", "End (s)"), length);
        body.Children.Add(Row(_start, _end));
        body.Children.Add(Row(ActionButton("ClipMarkIn", Pick("从此帧开始", "Start here"), () => _start.Text = at),
            ActionButton("ClipMarkOut", Pick("到此帧之前", "End before frame"), () => _end.Text = at)));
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
        foreach (var field in _edges.Append(_start).Append(_end)) field.TextChanged += (_, _) => ValidateEdit();
        _mute.Checked += (_, _) => ValidateEdit();
        _mute.Unchecked += (_, _) => ValidateEdit();
        ValidateEdit();
    }

    public async Task LoadFrameAsync(string path)
    {
        var file = await StorageFile.GetFileFromPathAsync(path);
        using var stream = await file.OpenReadAsync();
        var image = new BitmapImage();
        await image.SetSourceAsync(stream);
        _image.Source = image;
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

    private void SetMargins(int left, int top, int right, int bottom)
    {
        _updating = true;
        int[] values = [left, top, right, bottom];
        for (var i = 0; i < _edges.Length; i++) _edges[i].Text = values[i].ToString(CultureInfo.InvariantCulture);
        _updating = false;
        ValidateEdit();
    }

    private bool ReadTime(string value, out double seconds)
    {
        if (!double.TryParse(value.Trim().Replace(',', '.'), NumberStyles.AllowDecimalPoint,
            CultureInfo.InvariantCulture, out seconds) || !double.IsFinite(seconds)) return false;
        // A marker rounded for display must still select the original presentation timestamp.
        if (value == Seconds(_info.FrameSeconds)) seconds = _info.FrameSeconds;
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
        if (!ReadTime(_start.Text, out var start) || !ReadTime(_end.Text, out var end)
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
        Changes = change;
        IsPrimaryButtonEnabled = true;
    }
}
