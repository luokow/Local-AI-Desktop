using System.Text.Json;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Data;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Windows.Graphics;
using Windows.System;

namespace QwenLocalChat_WinUI;

// Native windows render a review session. Each window retains its controls
// across updates so selection, caret, IME and scroll positions survive.
internal sealed partial class ReviewWindow : Window
{
    internal static readonly Dictionary<string, ReviewWindow> Open = new();
    private readonly string _key = Guid.NewGuid().ToString("N");
    private readonly string _id;
    private readonly ReviewSession _session;
    private readonly ScrollViewer _viewport = new() { HorizontalContentAlignment = HorizontalAlignment.Stretch };
    private readonly Dictionary<string, FrameworkElement> _controls = [];
    private readonly Dictionary<string, int> _lastEdit = [];
    private readonly Dictionary<string, string> _layouts = [];
    private readonly Dictionary<string, string[]> _events = [];
    private bool _updating;
    private bool _finished;
    private bool _narrow;

    private static Brush Paint(string name) => (Brush)Application.Current.Resources[name];
    private static Style Shared(string name) => (Style)Application.Current.Resources[name];

    internal ReviewWindow(ReviewSession session, JsonElement view)
    {
        _session = session;
        _id = view.Str("id");
        _viewport.Background = Paint("WindowBackgroundBrush");
        _viewport.Padding = new Thickness(20, 16, 20, 20);
        _viewport.SetBinding(FrameworkElement.RequestedThemeProperty, new Binding
        {
            Source = App.Window.Content, Path = new PropertyPath(nameof(FrameworkElement.RequestedTheme))
        });
        Content = _viewport;
        AppWindow.SetIcon(Path.Combine(AppContext.BaseDirectory, "Assets", "AppIcon.ico"));
        var scale = App.Window.Content.XamlRoot.RasterizationScale;
        var area = DisplayArea.GetFromWindowId(App.Window.AppWindow.Id, DisplayAreaFallback.Primary).WorkArea;
        int width = Math.Min(area.Width, (int)(Math.Clamp(view.Num("width", 1080), 500, 1580) * scale));
        int height = Math.Min(area.Height, (int)(Math.Clamp(view.Num("height", 740) + 48, 380, 1080) * scale));
        AppWindow.MoveAndResize(new RectInt32(area.X + (area.Width - width) / 2, area.Y + (area.Height - height) / 2, width, height));
        _narrow = width / scale < 820;
        _viewport.SizeChanged += (_, e) =>
        {
            bool compact = e.NewSize.Width < 820;
            if (compact != _narrow)
            {
                _narrow = compact;
                _layouts.Clear();
                _session.Send(new { id = _id, op = "event", @event = "<Configure>",
                    width = e.NewSize.Width, height = e.NewSize.Height });
            }
            ResizeContent();
        };
        _viewport.KeyboardAcceleratorPlacementMode = KeyboardAcceleratorPlacementMode.Hidden;
        foreach (var key in new[] { VirtualKey.S, VirtualKey.F, VirtualKey.O, VirtualKey.R, VirtualKey.Escape })
        {
            var accelerator = new KeyboardAccelerator { Key = key,
                Modifiers = key == VirtualKey.Escape ? VirtualKeyModifiers.None : VirtualKeyModifiers.Control };
            var binding = key == VirtualKey.Escape ? "<Escape>" : $"<Control-{key.ToString().ToLowerInvariant()}>";
            accelerator.Invoked += (_, args) =>
            {
                if (!Listens(_id, binding) || !_viewport.IsEnabled) return;
                args.Handled = true;
                _session.Send(new { id = _id, op = "event", @event = binding });
            };
            _viewport.KeyboardAccelerators.Add(accelerator);
        }
        Closed += (_, e) =>
        {
            if (_finished) return;
            e.Handled = true;
            if (_viewport.IsEnabled)
                _session.Send(new { id = _id, op = "close" });
        };
        Open.Add(_key, this);
    }

    internal void Finish()
    {
        if (_finished) return;
        _finished = true;
        Open.Remove(_key);
        Close();
    }

    private bool Listens(string id, string name) => _events.TryGetValue(id, out var names) && names.Contains(name);

    private void ResizeContent()
    {
        double height = _viewport.ActualHeight > 0 ? _viewport.ActualHeight : 740;
        foreach (var element in _controls.Values)
        {
            if (element is ReviewTable) element.Height = Math.Max(172, height - (_controls.Values.Any(c => c is ReviewCanvas) ? 480 : 430));
            if (element is ReviewCanvas) element.Height = Math.Max(220, height - 288);
        }
    }

    internal void Present(JsonElement window, int ack, bool enabled)
    {
        _updating = true;
        try
        {
            var title = window.Str("title");
            if (Title != title) Title = title;
            _viewport.IsEnabled = enabled;
            var frame = Render(window, ack);
            if (!ReferenceEquals(_viewport.Content, frame)) _viewport.Content = frame;
            ResizeContent();
        }
        finally { _updating = false; }
    }

    private FrameworkElement Render(JsonElement node, int ack)
    {
        var id = node.Str("id");
        var kind = node.Str("kind");
        var text = node.Str("text");
        _events[id] = node.Strings("events");
        if (!_controls.TryGetValue(id, out var element))
        {
            element = CreateControl(id, kind, node);
            _controls.Add(id, element);
            if (element is not ReviewTable)
                AutomationProperties.SetAutomationId(element, "Review" + kind + id);
        }
        if (element is Control ctrl) ctrl.IsEnabled = !node.Flag("disabled") || kind == "Text";
        var canApply = _lastEdit.GetValueOrDefault(id) <= ack;
        switch (element)
        {
            case ReviewTable table: table.Update(node, ack); break;
            case ReviewCanvas canvas: canvas.Update(node); break;
            case StackPanel group when kind == "Label":
                var photo = (Image)group.Children[0];
                var content = node.Str("image");
                if (node.TryGetProperty("image", out _)) photo.Visibility = content.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
                if (content.Length != 0 && !Equals(photo.Tag, content))
                {
                    photo.Tag = content;
                    _ = ReviewCanvas.SetImage(photo, content);
                }
                var label = (TextBlock)group.Children[1];
                label.Text = text;
                label.Visibility = text.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
                label.Foreground = Paint(node.Flag("muted") ? "TextSecondaryBrush" : "TextPrimaryBrush");
                break;
            case StackPanel panel: Layout(panel, node, ack); break;
            case Button button:
                button.Content = text;
                button.Style = Shared(node.Flag("primary") ? "CompactPrimaryButtonStyle" : "ToolbarButtonStyle");
                break;
            case Microsoft.UI.Xaml.Controls.Primitives.ToggleButton toggle:
                toggle.Content = text;
                if (canApply) toggle.IsChecked = node.Flag("checked");
                break;
            case TextBox box:
                box.IsReadOnly = node.Flag("disabled") || node.Flag("readonly");
                if (canApply && box.Text.ReplaceLineEndings("\n") != text.ReplaceLineEndings("\n"))
                    box.Text = text;
                if (canApply && node.TryGetProperty("caret", out var caret))
                {
                    var offset = Math.Clamp(caret.GetInt32(), 0, box.Text.Length);
                    var end = node.TryGetProperty("selectionEnd", out var last) ? last.GetInt32() : offset;
                    box.Select(offset, Math.Clamp(end - offset, 0, box.Text.Length - offset));
                }
                break;
            case ComboBox combo:
                var values = node.Strings("values");
                if (combo.ItemsSource is not string[] previous || !previous.SequenceEqual(values))
                    combo.ItemsSource = values;
                if (canApply)
                {
                    combo.SelectedIndex = Array.IndexOf(values, text);
                    if (combo.IsEditable && combo.Text != text) combo.Text = text;
                    if (!combo.IsEditable) combo.PlaceholderText = text;
                }
                break;
            case ProgressBar progress:
                progress.IsIndeterminate = !node.TryGetProperty("value", out var amount) || amount.ValueKind != JsonValueKind.Number;
                if (!progress.IsIndeterminate) progress.Value = amount.GetDouble();
                break;
        }
        if (node.Flag("focus"))
        {
            var focus = element is ReviewTable grid ? grid.List : element as Control;
            if (focus is { IsEnabled: true, XamlRoot: not null }) focus.Focus(FocusState.Programmatic);
        }
        return element;
    }

    private FrameworkElement CreateControl(string id, string kind, JsonElement node)
    {
        void Edit(object payload)
        {
            if (!_updating) _lastEdit[id] = _session.Send(payload);
        }
        switch (kind)
        {
            case "Treeview": return new ReviewTable(action => _session.Send(action), id);
            case "Canvas": return new ReviewCanvas(action => _session.Send(action));
            case "Label":
                var label = new TextBlock { TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true };
                ReadingTypography.SetInterfaceSize(label, node.Flag("heading") ? 18 : 14);
                if (node.Flag("heading")) label.FontWeight = Microsoft.UI.Text.FontWeights.SemiBold;
                return new StackPanel { VerticalAlignment = VerticalAlignment.Center,
                    Children = { new Image { Visibility = Visibility.Collapsed, MaxHeight = 224, Stretch = Stretch.Uniform }, label } };
            case "Button":
                var button = new Button();
                button.Click += (_, _) => Edit(new { id, op = "click" });
                return button;
            case "Radiobutton":
            case "Checkbutton":
                Microsoft.UI.Xaml.Controls.Primitives.ToggleButton check =
                    kind == "Radiobutton" ? new RadioButton() : new CheckBox();
                check.Foreground = Paint("TextPrimaryBrush");
                ReadingTypography.SetInterfaceSize(check, 14);
                check.Click += (_, _) => Edit(new { id, op = "click" });
                return check;
            case "Spinbox":
            case "Combobox":
                var combo = new ComboBox { IsEditable = !node.Flag("readonly"),
                    MinWidth = 124, MaxWidth = 320, HorizontalAlignment = HorizontalAlignment.Stretch };
                ReadingTypography.SetInterfaceSize(combo, 14);
                combo.SelectionChanged += (_, _) =>
                {
                    if (combo.SelectedItem is string value) Edit(new { id, op = "set", value });
                };
                combo.TextSubmitted += (_, e) => Edit(new { id, op = "set", value = e.Text });
                combo.LostFocus += (_, _) =>
                {
                    if (combo.IsEditable && combo.Text != combo.SelectedItem as string)
                        Edit(new { id, op = "set", value = combo.Text });
                };
                return combo;
            case "Entry":
            case "Text":
                bool multi = kind == "Text";
                var box = new TextBox
                {
                    Style = Shared("GlossaryInputStyle"), AcceptsReturn = multi, MinWidth = multi ? 0 : 88,
                    TextWrapping = multi ? TextWrapping.Wrap : TextWrapping.NoWrap,
                    VerticalAlignment = VerticalAlignment.Center
                };
                if (multi) box.Height = Math.Clamp(node.Num("height", 4) * 22 + 24, 90, 250);
                else if (node.Str("side") is "left" or "right") box.Width = Math.Clamp(node.Num("width", 16) * 9 + 20, 105, 300);
                box.SetBinding(Control.FontSizeProperty, new Binding { Source = Application.Current.Resources["ReadingTypeScale"],
                    Path = new PropertyPath(nameof(ReadingTypography.InputFontSize)) });
                box.TextChanging += (_, _) => Edit(new { id, op = "set", value = box.Text.ReplaceLineEndings("\n") });
                box.KeyDown += (_, e) =>
                {
                    if (e.Key != VirtualKey.Enter || !Listens(id, "<Return>")) return;
                    e.Handled = true;
                    Edit(new { id, op = "event", @event = "<Return>" });
                };
                return box;
            case "Progressbar": return new ProgressBar { IsIndeterminate = true, MinWidth = 136 };
            default: return new StackPanel { Spacing = 8 };
        }
    }

    private void Layout(StackPanel panel, JsonElement frame, int ack)
    {
        var id = frame.Str("id");
        var nodes = frame.Items("children").Where(n => n.Str("kind") != "Scrollbar").ToArray();
        var children = nodes.Select(n => Render(n, ack)).ToArray();
        var signature = string.Join("|", nodes.Select(n => $"{n.Str("id")}:{n.Num("row")}:{n.Num("col")}:{n.Str("side")}"));
        if (_layouts.GetValueOrDefault(id) == signature) return;
        _layouts[id] = signature;
        foreach (var old in panel.Children.OfType<Panel>()) old.Children.Clear();
        panel.Children.Clear();
        bool toolbar = nodes.Any(n => n.Str("side") is "left" or "right");
        bool grid = nodes.Any(n => n.TryGetProperty("row", out _));
        var lines = Enumerable.Range(0, nodes.Length).GroupBy(i => grid ? nodes[i].Num("row") : toolbar ? 0 : i);
        foreach (var line in lines.OrderBy(g => g.Key))
        {
            var indices = line.OrderBy(i => nodes[i].Num("col")).ToArray();
            var commands = toolbar || (indices.Length > 1 && indices.All(i => nodes[i].Str("kind") is
                "Button" or "Label" or "Entry" or "Combobox" or "Radiobutton" or "Checkbutton" or "Spinbox")
                && indices.Any(i => nodes[i].Str("kind") == "Button"));
            if (commands)
            {
                var wrap = new ChipWrapPanel { HorizontalSpacing = 8, VerticalSpacing = 6 };
                foreach (var i in indices.Where(i => nodes[i].Str("side") != "right")
                    .Concat(indices.Where(i => nodes[i].Str("side") == "right").Reverse()))
                {
                    if (children[i] is StackPanel label) label.MaxWidth = _narrow ? 300 : 530;
                    wrap.Children.Add(children[i]);
                }
                panel.Children.Add(wrap);
            }
            else
            {
                bool stack = _narrow && indices.Length > 1 &&
                    indices.Any(i => nodes[i].Str("kind") is "Frame" or "Canvas" or "Treeview");
                var row = new Grid { ColumnSpacing = 14, RowSpacing = 8 };
                foreach (var i in indices)
                {
                    if (stack) row.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
                    else row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
                    Grid.SetRow(children[i], stack ? row.RowDefinitions.Count - 1 : 0);
                    Grid.SetColumn(children[i], stack ? 0 : row.ColumnDefinitions.Count - 1);
                    row.Children.Add(children[i]);
                }
                panel.Children.Add(row);
            }
        }
    }
}
