using System.Text.Json;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using Windows.Foundation;
using Windows.Storage.Streams;
using Windows.UI;
using Microsoft.UI;

namespace QwenLocalChat_WinUI;

/// <summary>
/// Native rendering surface for a Python review tool Canvas. Python owns the
/// image and overlay model. This class owns Windows input and turns it back
/// into the original Tk event names and canvas-relative coordinates.
/// </summary>
internal sealed class ReviewCanvas : Grid
{
    private readonly Action<object> _send;
    private readonly ScrollViewer _scroll;
    private readonly Canvas _surface;
    private readonly Image _image = new() { Stretch = Stretch.None, IsHitTestVisible = false };
    private string _id = "";
    private HashSet<string> _bindings = [];
    private string? _source;
    private readonly Dictionary<Image, long> _imageVersions = [];
    private uint? _panPointer;
    private Point _panAnchor;
    private double _panHorizontal;
    private double _panVertical;

    internal ReviewCanvas(Action<object> send)
    {
        _send = send;
        _surface = new Canvas { MinWidth = 1, MinHeight = 1, Background = new SolidColorBrush(Colors.Transparent) };
        _surface.Children.Add(_image);
        _scroll = new ScrollViewer
        {
            Content = _surface,
            HorizontalScrollBarVisibility = ScrollBarVisibility.Auto,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            HorizontalScrollMode = ScrollMode.Enabled,
            VerticalScrollMode = ScrollMode.Enabled,
            ZoomMode = ZoomMode.Disabled,
        };
        Children.Add(_scroll);
        PointerPressed += OnPointerPressed;
        PointerMoved += OnPointerMoved;
        PointerReleased += OnPointerReleased;
        PointerCaptureLost += (_, _) => EndPan();
        _surface.PointerWheelChanged += OnPointerWheelChanged;
        SizeChanged += (_, _) => Send("<Configure>");
    }

    internal void Update(JsonElement node)
    {
        _id = Text(node, "id") ?? _id;
        _bindings = node.Strings("events").ToHashSet();
        if (node.TryGetProperty("moveView", out var move))
        {
            double x = NumberAt(move, 0, 0), y = NumberAt(move, 1, 0);
            DispatcherQueue.TryEnqueue(() =>
            {
                _scroll.UpdateLayout();
                _scroll.ChangeView(x, y, null, true);
            });
        }
        if (!node.TryGetProperty("items", out var items) || items.ValueKind != JsonValueKind.Array) return;
        var width = Number(node, "canvas_width", ActualWidth);
        var height = Number(node, "canvas_height", ActualHeight);
        if (node.TryGetProperty("scrollregion", out var region) && region.ValueKind == JsonValueKind.Array && region.GetArrayLength() == 4)
        {
            width = Math.Max(width, NumberAt(region, 2, width) - NumberAt(region, 0, 0));
            height = Math.Max(height, NumberAt(region, 3, height) - NumberAt(region, 1, 0));
        }
        _surface.Width = Math.Max(1, width);
        _surface.Height = Math.Max(1, height);
        _surface.Children.Clear();
        _surface.Children.Add(_image);

        if (!items.EnumerateArray().Any(item => item.Str("kind") == "image"))
        {
            NextImageVersion(_image);
            _image.Source = null;
            _source = null;
        }
        foreach (var item in items.EnumerateArray())
        {
            var kind = Text(item, "kind");
            if (!item.TryGetProperty("coordinates", out var coordinates) || coordinates.ValueKind != JsonValueKind.Array) continue;
            if (kind == "image") AddImage(item, coordinates);
            else if (kind == "rectangle") AddRectangle(item, coordinates);
            else if (kind == "text")
            {
                var font = item.Items("font");
                var sample = new TextBlock { Text = item.Str("text"), IsHitTestVisible = false,
                    Foreground = new SolidColorBrush(ColorFrom(item.Str("fill"), Colors.Black)) };
                if (font.Length >= 2)
                {
                    sample.FontFamily = new FontFamily(font[0].ToString());
                    sample.FontSize = Math.Abs(font[1].GetDouble());
                }
                sample.Measure(new Size(double.PositiveInfinity, double.PositiveInfinity));
                Canvas.SetLeft(sample, NumberAt(coordinates, 0, 0) - sample.DesiredSize.Width / 2);
                Canvas.SetTop(sample, NumberAt(coordinates, 1, 0) - sample.DesiredSize.Height / 2);
                _surface.Children.Add(sample);
            }
        }
    }

    private void AddImage(JsonElement item, JsonElement coordinates)
    {
        if (coordinates.GetArrayLength() < 2) return;
        var target = _surface.Children.Count == 1 ? _image : new Image { Stretch = Stretch.None, IsHitTestVisible = false };
        var data = Text(item, "image");
        var x = NumberAt(coordinates, 0, 0);
        var y = NumberAt(coordinates, 1, 0);
        var anchor = Text(item, "anchor") ?? "center";
        if (!string.IsNullOrEmpty(data) && (target != _image || data != _source))
        {
            if (target == _image) _source = data;
            _ = SetImageAndPositionAsync(target, data, NextImageVersion(target), x, y, anchor);
        }
        else PositionImage(target, x, y, anchor);
        if (!ReferenceEquals(target, _image)) _surface.Children.Add(target);
    }

    private void AddRectangle(JsonElement item, JsonElement coordinates)
    {
        if (coordinates.GetArrayLength() < 4) return;
        var left = NumberAt(coordinates, 0, 0);
        var top = NumberAt(coordinates, 1, 0);
        var right = NumberAt(coordinates, 2, left);
        var bottom = NumberAt(coordinates, 3, top);
        var outline = ColorFrom(Text(item, "outline"), Colors.Transparent);
        var rectangle = new Microsoft.UI.Xaml.Shapes.Rectangle
        {
            Width = Math.Max(0, right - left), Height = Math.Max(0, bottom - top),
            Stroke = new SolidColorBrush(outline), StrokeThickness = Number(item, "width", 1),
            Fill = new SolidColorBrush(ColorFrom(Text(item, "fill"), Colors.Transparent)),
            IsHitTestVisible = false,
        };
        if (item.TryGetProperty("dash", out var dash) && dash.ValueKind == JsonValueKind.Array)
        {
            var pattern = new DoubleCollection();
            foreach (var value in dash.EnumerateArray()) if (value.TryGetDouble(out var part)) pattern.Add(part);
            rectangle.StrokeDashArray = pattern;
        }
        Canvas.SetLeft(rectangle, left);
        Canvas.SetTop(rectangle, top);
        _surface.Children.Add(rectangle);
    }

    internal static async Task SetImage(Image target, string data)
        => await SetImageCore(target, data, 0);

    private async Task SetImageAndPositionAsync(Image target, string data, long version, double x, double y, string anchor)
    {
        var bitmap = await DecodeImageAsync(data);
        if (bitmap is null || !_imageVersions.TryGetValue(target, out var current) || version != current) return;
        target.Source = bitmap;
        PositionImage(target, x, y, anchor);
    }

    private long NextImageVersion(Image target)
    {
        _imageVersions.TryGetValue(target, out var current);
        current++;
        _imageVersions[target] = current;
        return current;
    }

    private static void PositionImage(Image target, double x, double y, string anchor)
    {
        var bitmap = target.Source as BitmapImage;
        var width = bitmap?.PixelWidth ?? target.ActualWidth;
        var height = bitmap?.PixelHeight ?? target.ActualHeight;
        switch ((anchor ?? "center").ToLowerInvariant())
        {
            case "nw": Canvas.SetLeft(target, x); Canvas.SetTop(target, y); break;
            case "n": Canvas.SetLeft(target, x - width / 2); Canvas.SetTop(target, y); break;
            case "ne": Canvas.SetLeft(target, x - width); Canvas.SetTop(target, y); break;
            case "w": Canvas.SetLeft(target, x); Canvas.SetTop(target, y - height / 2); break;
            case "e": Canvas.SetLeft(target, x - width); Canvas.SetTop(target, y - height / 2); break;
            case "sw": Canvas.SetLeft(target, x); Canvas.SetTop(target, y - height); break;
            case "s": Canvas.SetLeft(target, x - width / 2); Canvas.SetTop(target, y - height); break;
            case "se": Canvas.SetLeft(target, x - width); Canvas.SetTop(target, y - height); break;
            default: Canvas.SetLeft(target, x - width / 2); Canvas.SetTop(target, y - height / 2); break;
        }
    }

    private static async Task SetImageCore(Image target, string data, long _)
    {
        target.Source = await DecodeImageAsync(data);
    }

    private static async Task<BitmapImage?> DecodeImageAsync(string data)
    {
        try
        {
            var bytes = Convert.FromBase64String(data);
            using var stream = new InMemoryRandomAccessStream();
            using (var writer = new DataWriter(stream))
            {
                writer.WriteBytes(bytes);
                await writer.StoreAsync();
                writer.DetachStream();
            }
            stream.Seek(0);
            var bitmap = new BitmapImage();
            await bitmap.SetSourceAsync(stream);
            return bitmap;
        }
        catch (FormatException) { return null; }
        catch (ArgumentException) { return null; }
    }

    private void OnPointerPressed(object sender, PointerRoutedEventArgs e)
    {
        var point = e.GetCurrentPoint(_surface);
        if (point.Properties.IsMiddleButtonPressed && CapturePointer(e.Pointer))
        {
            _panPointer = e.Pointer.PointerId;
            _panHorizontal = _scroll.HorizontalOffset;
            _panVertical = _scroll.VerticalOffset;
            _panAnchor = e.GetCurrentPoint(_scroll).Position;
            e.Handled = true;
            return;
        }
        if (point.Properties.IsLeftButtonPressed && CapturePointer(e.Pointer))
        {
            Send(_bindings.Contains("<Button-1>") ? "<Button-1>" : "<ButtonPress-1>", point.Position);
            e.Handled = true;
        }
    }

    private void OnPointerMoved(object sender, PointerRoutedEventArgs e)
    {
        var point = e.GetCurrentPoint(_surface);
        if (_panPointer == e.Pointer.PointerId)
        {
            var cursor = e.GetCurrentPoint(_scroll).Position;
            _scroll.ChangeView(Math.Max(0, _panHorizontal + _panAnchor.X - cursor.X), Math.Max(0, _panVertical + _panAnchor.Y - cursor.Y), null, true);
        }
        else if (point.Properties.IsLeftButtonPressed) Send("<B1-Motion>", point.Position);
    }

    private void OnPointerReleased(object sender, PointerRoutedEventArgs e)
    {
        var point = e.GetCurrentPoint(_surface);
        if (_panPointer == e.Pointer.PointerId)
        {
            Send("<ButtonRelease-2>", point.Position);
            EndPan();
        }
        else Send("<ButtonRelease-1>", point.Position);
        ReleasePointerCapture(e.Pointer);
    }

    private void OnPointerWheelChanged(object sender, PointerRoutedEventArgs e)
    {
        var point = e.GetCurrentPoint(_surface);
        if (!_bindings.Contains("<MouseWheel>")) return;
        Send("<MouseWheel>", point.Position, point.Properties.MouseWheelDelta);
        e.Handled = true;
    }

    private void EndPan() { _panPointer = null; }

    private void Send(string eventName, Point? point = null, int delta = 0)
    {
        if (string.IsNullOrEmpty(_id) || !_bindings.Contains(eventName)) return;
        _send(new { id = _id, op = "event", @event = eventName, x = point?.X ?? 0, y = point?.Y ?? 0,
            width = ActualWidth, height = ActualHeight, delta });
    }

    private static string? Text(JsonElement element, string property)
        => element.TryGetProperty(property, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() : null;

    private static double Number(JsonElement element, string property, double fallback)
        => element.TryGetProperty(property, out var value) && value.TryGetDouble(out var result) ? result : fallback;

    private static double NumberAt(JsonElement element, int index, double fallback)
        => index < element.GetArrayLength() && element[index].TryGetDouble(out var result) ? result : fallback;

    private static Color ColorFrom(string? value, Color fallback)
    {
        if (string.IsNullOrWhiteSpace(value) || !value.StartsWith('#')) return fallback;
        try
        {
            var hex = value[1..];
            if (hex.Length == 6) return Color.FromArgb(255, Convert.ToByte(hex[..2], 16), Convert.ToByte(hex[2..4], 16), Convert.ToByte(hex[4..], 16));
            if (hex.Length == 8) return Color.FromArgb(Convert.ToByte(hex[..2], 16), Convert.ToByte(hex[2..4], 16), Convert.ToByte(hex[4..6], 16), Convert.ToByte(hex[6..], 16));
        }
        catch (FormatException) { }
        return fallback;
    }
}
