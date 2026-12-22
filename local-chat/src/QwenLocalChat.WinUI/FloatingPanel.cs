using Microsoft.UI.Input;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;
using System.Text.Json;
using Windows.System;

namespace QwenLocalChat_WinUI;

// Overlay only a panel's title. The body, text selection, sliders and commands
// keep their native pointer handling. Never move the modal smoke layer.
public sealed class FloatingPanel : Grid
{
    public string PositionKey { get; set; } = "";
    internal sealed record Purpose(string Id);
    private readonly Thumb _grip;
    private readonly Button _center;
    private FrameworkElement? _surface, _root;
    private Popup? _popup;
    private TranslateTransform? _move;
    private Transform? _original;
    private string _key = "";
    private Distance _saved, _visible;
    private bool _queued, _dragged;
    private readonly record struct Distance(double X, double Y);

    public FloatingPanel()
    {
        ProtectedCursor = InputSystemCursor.Create(InputSystemCursorShape.SizeAll);
        ColumnDefinitions.Add(new ColumnDefinition());
        ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var label = UiLanguage.Pick("移动弹窗", "Move panel");
        var help = UiLanguage.Pick("拖动标题移动，双击居中。也可使用方向键和 Home 键",
            "Drag the title or use the arrow keys. Double-click or press Home to center.");
        _grip = new Thumb
        {
            Template = (ControlTemplate)Application.Current.Resources["FloatingGripTemplate"],
            HorizontalAlignment = HorizontalAlignment.Stretch, VerticalAlignment = VerticalAlignment.Stretch,
            IsTabStop = false, UseSystemFocusVisuals = true, MinHeight = 28, MinWidth = 22
        };
        AutomationProperties.SetName(_grip, label);
        AutomationProperties.SetAutomationId(_grip, "FloatingPanelGrip");
        AutomationProperties.SetHelpText(_grip, help);
        ToolTipService.SetToolTip(_grip, help);
        _grip.DragDelta += Grip_DragDelta;
        _grip.DragCompleted += Grip_DragCompleted;
        _grip.KeyDown += Grip_KeyDown;
        _grip.AddHandler(DoubleTappedEvent, new DoubleTappedEventHandler((_, e) =>
        {
            Center();
            e.Handled = true;
        }), true);
        Children.Add(_grip);
        _center = new Button
        {
            Style = (Style)Application.Current.Resources["QuietToolbarButtonStyle"],
            Content = new FontIcon { Glyph = "\uE777", FontSize = 13 },
            Padding = new Thickness(4), Width = 28, Height = 28, MinWidth = 0, MinHeight = 0,
            IsTabStop = false, VerticalAlignment = VerticalAlignment.Center
        };
        SetColumn(_center, 1);
        var restore = UiLanguage.Pick("恢复居中", "Center panel");
        AutomationProperties.SetName(_center, restore);
        AutomationProperties.SetAutomationId(_center, "CenterFloatingPanel");
        ToolTipService.SetToolTip(_center, restore);
        _center.Click += (_, _) => Center();
        Children.Add(_center);
        Loaded += (_, _) => Attach();
        // WinUI can send Unloaded for the old parent after the same title
        // is already loaded in the dialog popup. Only detach a closed panel.
        Unloaded += (_, _) => DispatcherQueue.TryEnqueue(() =>
        {
            if (!IsLoaded) Detach();
        });
    }

    internal static Grid WithHeader(FrameworkElement content, string title, string key)
    {
        var view = new Grid { RowSpacing = 10 };
        view.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        view.RowDefinitions.Add(new RowDefinition());
        var header = new Grid();
        header.Children.Add(new TextBlock
        {
            Style = (Style)Application.Current.Resources["ComposerTitleTextStyle"],
            Text = title, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 0, 60, 0),
            VerticalAlignment = VerticalAlignment.Center
        });
        header.Children.Add(new FloatingPanel { PositionKey = key });
        view.Children.Add(header);
        SetRow(content, 1);
        view.Children.Add(content);
        return view;
    }

    private void Attach()
    {
        if (_root is not null || XamlRoot?.Content is not FrameworkElement root) return;
        _key = PositionKey;
        FrameworkElement? card = null;
        for (var parent = VisualTreeHelper.GetParent(this); parent is not null; parent = VisualTreeHelper.GetParent(parent))
        {
            if (parent is FlyoutPresenter host)
            {
                card = host;
                _popup = VisualTreeHelper.GetOpenPopupsForXamlRoot(XamlRoot)
                    .FirstOrDefault(p => ReferenceEquals(p.Child, host));
                if (_popup is null) return;
                break;
            }
            if (parent is Border { Name: "ExpandedEditorContent" or "ExitPromptCard" or "WorkflowCard" or "HanhuaGlossaryEditor" } overlay)
            {
                card = overlay;
                break;
            }
            if (parent is Border { Name: "BackgroundElement" } background) card = background;
            if (parent is ContentDialog dialog)
            {
                var id = AutomationProperties.GetAutomationId(dialog);
                _key = dialog.Tag is Purpose purpose ? purpose.Id :
                    string.IsNullOrEmpty(id) ? dialog.GetType().Name : id;
                break;
            }
        }
        if (card is null || string.IsNullOrEmpty(_key)) return;
        _surface = card;
        _root = root;
        if (_popup is null)
        {
            // BackgroundElement has a native ScaleTransform for opening/closing.
            _original = card.RenderTransform;
            _move = new TranslateTransform();
            var group = new TransformGroup();
            if (_original is not null) group.Children.Add(_original);
            group.Children.Add(_move);
            card.RenderTransform = group;
        }
        _saved = ReadPositions().GetValueOrDefault(_key);
        _surface.SizeChanged += OnSizeChanged;
        _root.SizeChanged += OnSizeChanged;
        Place(_saved);
        QueueLayout();
    }

    private void Detach()
    {
        if (_root is not null) _root.SizeChanged -= OnSizeChanged;
        if (_surface is not null)
        {
            _surface.SizeChanged -= OnSizeChanged;
            if (_move is not null) _surface.RenderTransform = _original;
        }
        _grip.IsTabStop = false;
        _dragged = false;
        _root = _surface = null;
        _move = null;
        _original = null;
        _popup = null;
    }

    private void OnSizeChanged(object sender, SizeChangedEventArgs args) => QueueLayout();

    private void QueueLayout()
    {
        if (_queued) return;
        _queued = DispatcherQueue.TryEnqueue(() =>
        {
            _queued = false;
            if (_root is null) return;
            // Let the native presenter choose its initial focus and finish placement first.
            _grip.IsTabStop = true;
            Place(_grip.IsDragging ? _visible : _saved);
        });
    }

    private void Place(Distance wanted)
    {
        if (_root is null || _surface is null || _surface.ActualWidth <= 0 || _surface.ActualHeight <= 0) return;
        var halfX = Math.Max(0, (_root.ActualWidth - _surface.ActualWidth) / 2);
        var halfY = Math.Max(0, (_root.ActualHeight - _surface.ActualHeight) / 2);
        // Keep the title clear of native caption buttons even on a short window.
        double x = Math.Clamp(wanted.X, -Math.Max(0, halfX - 6), Math.Max(0, halfX - 6));
        double y = Math.Clamp(wanted.Y, -Math.Max(0, halfY - 36), Math.Max(0, halfY - 6));
        // In-workspace sheets are not necessarily centered in XamlRoot. In
        // particular the glossary starts in the inspector, to the right of the source.
        if (_surface.Name is "WorkflowCard" or "HanhuaGlossaryEditor"
            && _surface.Parent is FrameworkElement host && _move is not null)
        {
            var at = _surface.TransformToVisual(host).TransformPoint(default);
            double left = at.X - _move.X, top = at.Y - _move.Y;
            double roomX = Math.Max(0, host.ActualWidth - _surface.ActualWidth);
            double roomY = Math.Max(0, host.ActualHeight - _surface.ActualHeight);
            x = Math.Clamp(wanted.X + left, 0, roomX) - left;
            y = Math.Clamp(wanted.Y + top, 0, roomY) - top;
        }
        _visible = new(x, y);
        if (_popup is not null)
        {
            _popup.HorizontalOffset = halfX + x;
            _popup.VerticalOffset = halfY + y;
        }
        else if (_move is not null)
        {
            _move.X = x;
            _move.Y = y;
        }
        _center.Opacity = _visible == default && _saved == default ? .55 : 1;
    }

    private void Grip_DragDelta(object sender, DragDeltaEventArgs args)
    {
        var start = _visible;
        Place(new(start.X + args.HorizontalChange, start.Y + args.VerticalChange));
        _dragged |= _visible != start;
    }

    private void Grip_DragCompleted(object sender, DragCompletedEventArgs args)
    {
        if (args.Canceled) Place(_saved);
        else if (_dragged) Remember();
        _dragged = false;
    }

    private void Grip_KeyDown(object sender, KeyRoutedEventArgs e)
    {
        const double step = 16;
        switch (e.Key)
        {
            case VirtualKey.Left: Place(_visible with { X = _visible.X - step }); break;
            case VirtualKey.Right: Place(_visible with { X = _visible.X + step }); break;
            case VirtualKey.Up: Place(_visible with { Y = _visible.Y - step }); break;
            case VirtualKey.Down: Place(_visible with { Y = _visible.Y + step }); break;
            case VirtualKey.Home: Center(); e.Handled = true; return;
            default: return;
        }
        Remember();
        e.Handled = true;
    }

    private void Center()
    {
        Place(default);
        Remember();
    }

    private static string? PositionsFile => AppearanceController.CurrentRoot is { } root
        ? Path.Combine(root, "data", "popup-positions.json") : null;

    private static Dictionary<string, Distance> ReadPositions()
    {
        if (PositionsFile is not { } file || !File.Exists(file)) return new();
        try
        {
            return JsonSerializer.Deserialize<Dictionary<string, Distance>>(File.ReadAllText(file)) ?? new();
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or JsonException)
        {
            return new();
        }
    }

    private void Remember()
    {
        if (_root is null || _visible == _saved) return;
        _saved = _visible;
        if (PositionsFile is not { } file) return;
        var positions = ReadPositions();
        if (_saved == default) positions.Remove(_key);
        else positions[_key] = _saved;
        string temp = file + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(file)!);
            File.WriteAllText(temp, JsonSerializer.Serialize(positions));
            File.Move(temp, file, true);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            ToolTipService.SetToolTip(_grip, UiLanguage.Pick("位置未保存，仍可移动", "Position not saved. You can still move the panel."));
            try { File.Delete(temp); }
            catch (Exception cleanup) when (cleanup is IOException or UnauthorizedAccessException) { }
        }
    }
}
