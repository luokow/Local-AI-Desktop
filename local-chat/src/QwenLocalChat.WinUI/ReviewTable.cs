using System.Collections.ObjectModel;
using System.Text.Json;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;

namespace QwenLocalChat_WinUI;

// Kept separate from the visual container so probes and review code can read a
// row's stable Python item id without reverse-engineering its cells.
internal sealed record ReviewRow(string Id, string[] Values, IReadOnlyList<double> Widths)
{
    public override string ToString() => string.Join("  ", Values);
}

/// <summary>Virtualized, keyboard-accessible counterpart of ttk.Treeview.</summary>
internal sealed class ReviewTable : Grid
{
    private readonly Action<object> _send;
    private readonly string _id;
    private readonly Grid _headers = new() { ColumnSpacing = 0 };
    private readonly ObservableCollection<ReviewRow> _rows = [];
    private readonly List<double> _widths = [];
    private HashSet<string> _events = [];
    private bool _presenting;
    private int _ack = -1;

    public ListView List { get; }

    internal ReviewTable(Action<object> send, string id)
    {
        _send = send;
        _id = id;
        RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
        _headers.Background = (Brush)Application.Current.Resources["RaisedBrush"];
        Children.Add(_headers);
        List = new ListView
        {
            ItemsSource = _rows,
            ItemTemplate = (DataTemplate)Application.Current.Resources["ReviewRowTemplate"],
            SelectionMode = ListViewSelectionMode.Single,
            IsItemClickEnabled = false,
            HorizontalContentAlignment = HorizontalAlignment.Stretch,
            VerticalContentAlignment = VerticalAlignment.Stretch,
        };
        AutomationProperties.SetAutomationId(List, "ReviewTreeview" + id);
        AutomationProperties.SetName(List, UiLanguage.Pick("复核列表", "Review list"));
        Grid.SetRow(List, 1);
        Children.Add(List);
        List.SelectionChanged += SelectionChanged;
        List.ContainerContentChanging += ContainerContentChanging;
        List.AddHandler(UIElement.PointerReleasedEvent, new PointerEventHandler(OnPointerReleased), true);
        List.DoubleTapped += OnDoubleTapped;
        List.AddHandler(UIElement.KeyDownEvent, new KeyEventHandler(OnKeyDown), true);
    }

    internal void Update(JsonElement node, int ack)
    {
        if (ack < _ack) return;
        _ack = ack;
        _presenting = true;
        try
        {
            _events = node.Strings("events").ToHashSet(StringComparer.Ordinal);
            var mode = node.Flag("multi") ? ListViewSelectionMode.Extended : ListViewSelectionMode.Single;
            if (List.SelectionMode != mode) List.SelectionMode = mode;
            if (node.TryGetProperty("headings", out _) && (_widths.Count == 0 || node.TryGetProperty("rows", out _))) BuildHeaders(node.Strings("headings"), node.Items("widths"));
            if (node.TryGetProperty("rows", out var rows) && rows.ValueKind == JsonValueKind.Array)
            {
                var selected = node.Strings("selected");
                _rows.Clear();
                foreach (var row in rows.EnumerateArray())
                    _rows.Add(new ReviewRow(row.Str("id"), row.Strings("values"), _widths));
                Select(selected);
            }
            else if (node.TryGetProperty("selected", out _)) Select(node.Strings("selected"));
            if (node.Str("reveal") is { Length: > 0 } reveal && _rows.FirstOrDefault(row => row.Id == reveal) is { } target)
                List.ScrollIntoView(target);
        }
        finally { _presenting = false; }
    }

    private void BuildHeaders(string[] headings, JsonElement[] widths)
    {
        _headers.Children.Clear();
        _headers.ColumnDefinitions.Clear();
        _widths.Clear();
        for (var column = 0; column < headings.Length; column++)
        {
            var width = column < widths.Length && widths[column].ValueKind == JsonValueKind.Number && widths[column].TryGetDouble(out var value) && value > 0 ? value : 120;
            _widths.Add(width);
            _headers.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(width, GridUnitType.Star) });
            var label = new TextBlock
            {
                Text = headings[column], TextWrapping = TextWrapping.Wrap, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
                Padding = new Thickness(8, 6, 8, 6), VerticalAlignment = VerticalAlignment.Center,
                Foreground = (Brush)Application.Current.Resources["TextSecondaryBrush"],
            };
            ReadingTypography.SetInterfaceSize(label, 12);
            Grid.SetColumn(label, column);
            _headers.Children.Add(label);
        }
    }

    private void ContainerContentChanging(ListViewBase sender, ContainerContentChangingEventArgs args)
    {
        if (args.ItemContainer is not ListViewItem item) return;
        if (args.InRecycleQueue)
        {
            AutomationProperties.SetAutomationId(item, "");
            item.Tag = null;
            return;
        }
        if (args.Item is not ReviewRow row) return;
        item.HorizontalContentAlignment = HorizontalAlignment.Stretch;
        item.Padding = new Thickness(0);
        item.Tag = row;
        AutomationProperties.SetAutomationId(item, "ReviewRow_" + _id + "_" + row.Id);
        AutomationProperties.SetName(item, string.Join("  ", row.Values));
    }

    private void Select(IEnumerable<string> ids)
    {
        var requested = ids.ToHashSet(StringComparer.Ordinal);
        if (requested.SetEquals(List.SelectedItems.OfType<ReviewRow>().Select(row => row.Id))) return;
        if (List.SelectionMode == ListViewSelectionMode.Single)
        {
            List.SelectedItem = _rows.FirstOrDefault(row => requested.Contains(row.Id));
            return;
        }
        List.SelectedItems.Clear();
        foreach (var row in _rows.Where(row => requested.Contains(row.Id))) List.SelectedItems.Add(row);
        if (List.SelectedItems.Count == 0) List.SelectedItem = null;
    }

    private void SelectionChanged(object sender, SelectionChangedEventArgs args)
    {
        if (_presenting) return;
        var selected = List.SelectedItems.OfType<ReviewRow>().Select(row => row.Id).ToArray();
        _send(new { id = _id, op = "select", selected });
    }

    private void OnPointerReleased(object sender, PointerRoutedEventArgs args)
    {
        if (args.GetCurrentPoint(List).Properties.PointerUpdateKind != Microsoft.UI.Input.PointerUpdateKind.LeftButtonReleased) return;
        var row = FindRow(args.OriginalSource as DependencyObject);
        if (row != null) SendEvent("<ButtonRelease-1>", row, ColumnAt(args.GetCurrentPoint(List).Position.X));
    }

    private void OnDoubleTapped(object sender, DoubleTappedRoutedEventArgs args)
    {
        var row = FindRow(args.OriginalSource as DependencyObject) ?? List.SelectedItem as ReviewRow;
        SendEvent(_events.Contains("<Double-1>") ? "<Double-1>" : "<Double-Button-1>", row, 0);
    }

    private void OnKeyDown(object sender, KeyRoutedEventArgs args)
    {
        var eventName = args.Key switch
        {
            Windows.System.VirtualKey.Space => "<space>",
            Windows.System.VirtualKey.Enter => "<Return>",
            _ => "",
        };
        if (eventName.Length == 0) return;
        SendEvent(eventName, List.SelectedItem as ReviewRow, 0);
    }

    private void SendEvent(string eventName, ReviewRow? row, int column)
    {
        if (!_events.Contains(eventName)) return;
        _send(new { id = _id, op = "event", @event = eventName, column, item = row?.Id ?? "" });
    }

    private int ColumnAt(double x)
    {
        if (List.ActualWidth > 0) x *= _widths.Sum() / List.ActualWidth;
        var total = 0d;
        for (var index = 0; index < _widths.Count; index++)
        {
            total += _widths[index];
            if (x < total) return index + 1;
        }
        return _widths.Count == 0 ? 0 : _widths.Count;
    }

    private static ReviewRow? FindRow(DependencyObject? element)
    {
        for (var current = element; current is not null; current = VisualTreeHelper.GetParent(current))
            if (current is FrameworkElement { Tag: ReviewRow row }) return row;
        return null;
    }
}

// Native ListView recycles the presenter and its row data independently.
public sealed class ReviewRowPresenter : Grid
{
    public ReviewRowPresenter()
    {
        MinHeight = 32;
        DataContextChanged += (_, args) => Show(args.NewValue as ReviewRow);
    }

    private void Show(ReviewRow? row)
    {
        Children.Clear();
        ColumnDefinitions.Clear();
        if (row is null) return;
        var widths = row.Widths;
        var count = Math.Max(widths.Count, row.Values.Length);
        for (var column = 0; column < count; column++)
        {
            var width = column < widths.Count ? widths[column] : 120;
            ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(width, GridUnitType.Star) });
            var text = new TextBlock
            {
                Text = column < row.Values.Length ? row.Values[column] : "", TextWrapping = TextWrapping.Wrap,
                MaxLines = 3, Foreground = (Brush)Application.Current.Resources["TextPrimaryBrush"], TextTrimming = TextTrimming.CharacterEllipsis, Padding = new Thickness(8, 6, 8, 6),
                VerticalAlignment = VerticalAlignment.Center,
            };
            ReadingTypography.SetInterfaceSize(text, 14);
            ToolTipService.SetToolTip(text, text.Text);
            Grid.SetColumn(text, column);
            Children.Add(text);
        }

    }

}
