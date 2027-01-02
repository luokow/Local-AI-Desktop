using Microsoft.UI.Text;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;
using Microsoft.UI.Xaml.Documents;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed class MarkdownPresenter : Grid
{
    private readonly RichTextBlock _content;
    private (int Start, int End)? _restoredRange;
    private readonly List<TableLayout> _tableLayouts = [];
    private IReadOnlyList<MarkdownBlock> _renderedBlocks = [];
    private string _markdown = string.Empty;

    private static readonly DependencyProperty CodeCopyTextProperty = DependencyProperty.RegisterAttached(
        "CodeCopyText", typeof(string), typeof(MarkdownPresenter), new PropertyMetadata(null));

    internal static bool TryFindCodeHost(DependencyObject? source, out FrameworkElement? host, out string codeText)
    {
        for (var current = source; current is not null; current = VisualTreeHelper.GetParent(current))
        {
            if (current is FrameworkElement element && GetCodeCopyText(element) is { Length: > 0 } text)
            {
                host = element;
                codeText = text;
                return true;
            }
        }
        host = null;
        codeText = string.Empty;
        return false;
    }

    private static string? GetCodeCopyText(DependencyObject target)
        => target.GetValue(CodeCopyTextProperty) as string;

    private static void SetCodeCopyText(DependencyObject target, string text)
        => target.SetValue(CodeCopyTextProperty, text);

    // Only normal transcript prose follows the display type ramp. Tables,
    // quoted code, headings, manual reading settings and other hosts keep
    // their own typography.
    public static readonly DependencyProperty RoleProperty = DependencyProperty.Register(
        nameof(Role), typeof(string), typeof(MarkdownPresenter), new PropertyMetadata("", OnBodyFontSizeChanged));
    public string Role { get => (string)GetValue(RoleProperty); set => SetValue(RoleProperty, value); }
    private bool _smallReadingColumn;

    public static readonly DependencyProperty TextProperty = DependencyProperty.Register(
        nameof(Text), typeof(string), typeof(MarkdownPresenter), new PropertyMetadata(string.Empty, OnTextChanged));

    public static readonly DependencyProperty BodyFontSizeProperty = DependencyProperty.Register(
        nameof(BodyFontSize), typeof(double), typeof(MarkdownPresenter), new PropertyMetadata(17d, OnBodyFontSizeChanged));

    public static readonly DependencyProperty BodyLineHeightProperty = DependencyProperty.Register(
        nameof(BodyLineHeight), typeof(double), typeof(MarkdownPresenter), new PropertyMetadata(33d, OnBodyFontSizeChanged));

    public static readonly DependencyProperty ParagraphLineHeightProperty = DependencyProperty.Register(
        nameof(ParagraphLineHeight), typeof(double), typeof(MarkdownPresenter), new PropertyMetadata(33d, OnBodyFontSizeChanged));

    public static readonly DependencyProperty WrapCodeProperty = DependencyProperty.Register(
        nameof(WrapCode), typeof(bool), typeof(MarkdownPresenter), new PropertyMetadata(false, OnBodyFontSizeChanged));

    public MarkdownPresenter()
    {
        _content = new RichTextBlock
        {
            Style = (Style)Application.Current.Resources["MarkdownBodyTextStyle"],
            IsTextSelectionEnabled = true,
            TextWrapping = TextWrapping.Wrap,
        };
        WatchSelection(_content);
        Children.Add(_content);
        SizeChanged += (_, _) =>
        {
            FitTableViewports();
            // Use the window's reading area, not the width of a short question.
            if (XamlRoot is null || string.IsNullOrEmpty(Role)) return;
            bool small = XamlRoot.Size.Width <= 650;
            if (small == _smallReadingColumn) return;
            _smallReadingColumn = small;
            // Clearing Blocks loses native text selection. Only the default
            // prose size changes at this breakpoint, so keep each text owner.
            // WinUI can reset both endpoints on a font change while keeping
            // SelectedText. Offsets still identify the exact repeated passage.
            var selected = _content.SelectedText;
            var start = string.IsNullOrEmpty(selected) ? null : _content.SelectionStart;
            var end = start is null ? null : _content.SelectionEnd;
            var paragraph = 0;
            for (var i = 0; i < _renderedBlocks.Count; i++)
            {
                if (ContinuesTable(_renderedBlocks, i)) continue;
                if (AdaptsToColumn(_renderedBlocks[i]) && _content.Blocks[paragraph] is Paragraph prose)
                    SizeProse(prose);
                paragraph++;
            }
            if (start != null && end != null && start.Offset < end.Offset &&
                _content.SelectionStart.Offset == _content.SelectionEnd.Offset)
            {
                // Selecting during measure can expand a partial range to the whole
                // document. Wait for layout, without overriding a subsequent edit.
                var blocks = _renderedBlocks;
                var owner = DataContext;
                DispatcherQueue.TryEnqueue(() =>
                {
                    if (!_content.IsLoaded || !ReferenceEquals(_renderedBlocks, blocks) ||
                        !ReferenceEquals(owner, DataContext) || _content.SelectedText != selected ||
                        _content.SelectionStart.Offset != _content.SelectionEnd.Offset) return;
                    _restoredRange = (start.Offset, end.Offset);
                    _content.Select(start, end);
                    PassageChanged?.Invoke(this, _content, true);
                });
            }
        };
    }

    internal event Action<MarkdownPresenter, RichTextBlock, bool>? PassageChanged;

    private void WatchSelection(RichTextBlock block)
    {
        block.SelectionChanged += (_, _) =>
        {
            if (block == _content && _restoredRange is { } restored)
            {
                _restoredRange = null;
                if (restored == (block.SelectionStart.Offset, block.SelectionEnd.Offset)) return;
            }
            if (DataContext is not TranscriptEntry entry || entry.Text != Text) return;
            entry.SelectedExcerpt = string.IsNullOrWhiteSpace(block.SelectedText) ? null : block.SelectedText;
            PassageChanged?.Invoke(this, block, false);
        };
    }

    public string Text
    {
        get => (string)GetValue(TextProperty);
        set => SetValue(TextProperty, value);
    }

    public double BodyFontSize
    {
        get => (double)GetValue(BodyFontSizeProperty);
        set => SetValue(BodyFontSizeProperty, value);
    }

    public double BodyLineHeight
    {
        get => (double)GetValue(BodyLineHeightProperty);
        set => SetValue(BodyLineHeightProperty, value);
    }

    public double ParagraphLineHeight
    {
        get => (double)GetValue(ParagraphLineHeightProperty);
        set => SetValue(ParagraphLineHeightProperty, value);
    }

    public bool WrapCode
    {
        get => (bool)GetValue(WrapCodeProperty);
        set => SetValue(WrapCodeProperty, value);
    }

    private static void OnTextChanged(DependencyObject sender, DependencyPropertyChangedEventArgs args)
    {
        var presenter = (MarkdownPresenter)sender;
        presenter._markdown = args.NewValue as string ?? string.Empty;
        presenter.Render();
    }

    private static void OnBodyFontSizeChanged(DependencyObject sender, DependencyPropertyChangedEventArgs args)
        => ((MarkdownPresenter)sender).Render(forceFullRebuild: true);

    private static bool ContinuesTable(IReadOnlyList<MarkdownBlock> blocks, int index) =>
        index > 0 && blocks[index].Kind == MarkdownBlockKind.TableRow && blocks[index - 1].Kind == MarkdownBlockKind.TableRow;

    private void Render(bool forceFullRebuild = false)
    {
        _restoredRange = null;
        var blocks = MarkdownPresentation.Parse(_markdown);
        var reusableBlocks = forceFullRebuild
            ? 0
            : MarkdownPresentation.StablePrefixBlockCount(_renderedBlocks, blocks);
        // Consecutive table rows occupy a single paragraph and a single viewport.
        var paragraphs = 0;
        var tables = 0;
        for (var i = 0; i < reusableBlocks; i++)
        {
            if (blocks[i].Kind == MarkdownBlockKind.TableRow)
            {
                if (ContinuesTable(blocks, i)) continue;
                tables++;
            }
            paragraphs++;
        }
        if (paragraphs == 0) _content.Blocks.Clear();
        else while (_content.Blocks.Count > paragraphs) _content.Blocks.RemoveAt(_content.Blocks.Count - 1);
        if (_tableLayouts.Count > tables) _tableLayouts.RemoveRange(tables, _tableLayouts.Count - tables);

        for (var index = reusableBlocks; index < blocks.Count; index++)
        {
            if (blocks[index].Kind != MarkdownBlockKind.TableRow)
            {
                _content.Blocks.Add(CreateParagraph(blocks[index]));
                continue;
            }

            var rows = new List<MarkdownBlock>();
            while (index < blocks.Count && blocks[index].Kind == MarkdownBlockKind.TableRow)
            {
                rows.Add(blocks[index]);
                index++;
            }
            index--;
            var table = CreateTableParagraph(rows);
            _tableLayouts.Add(table.Layout);
            _content.Blocks.Add(table.Paragraph);
        }
        _renderedBlocks = blocks;
        FitTableViewports();
    }

    private (Paragraph Paragraph, TableLayout Layout) CreateTableParagraph(IReadOnlyList<MarkdownBlock> rows)
    {
        var table = new Grid { HorizontalAlignment = HorizontalAlignment.Left };
        var columnCount = rows.Max(row => row.Cells?.Count ?? 0);
        for (var column = 0; column < columnCount; column++)
            table.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

        for (var rowIndex = 0; rowIndex < rows.Count; rowIndex++)
        {
            var row = rows[rowIndex];
            table.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            var cells = row.Cells ?? [];
            for (var column = 0; column < cells.Count; column++)
            {
                var cell = new Border
                {
                    BorderBrush = (Brush)Application.Current.Resources["BorderBrush"],
                    BorderThickness = new Thickness(column == 0 ? 1 : 0, rowIndex == 0 ? 1 : 0, 1, 1),
                    Background = row.Level == 1 ? (Brush)Application.Current.Resources["RaisedBrush"] : null,
                    Padding = new Thickness(10, row.Level == 1 ? 5 : 4, 10, row.Level == 1 ? 5 : 4),
                    Child = CreateCell(cells[column], row.Level == 1),
                };
                Grid.SetRow(cell, rowIndex);
                Grid.SetColumn(cell, column);
                table.Children.Add(cell);
            }
        }

        var naturalWidths = table.ColumnDefinitions.Select((_, column) => MeasureColumnWidth(table, column) + 26).ToArray();
        var codeColumns = Enumerable.Range(0, columnCount).Select(column => IsCodeColumn(rows, column)).ToArray();
        var scroller = new ScrollViewer
        {
            Content = table,
            HorizontalScrollBarVisibility = ScrollBarVisibility.Auto,
            VerticalScrollBarVisibility = ScrollBarVisibility.Disabled,
            HorizontalScrollMode = ScrollMode.Enabled,
            VerticalScrollMode = ScrollMode.Disabled,
            HorizontalAlignment = HorizontalAlignment.Left,
        };
        var topScrollbar = new ScrollBar
        {
            Orientation = Orientation.Horizontal,
            // This standalone bar has no ScrollViewer to enable pointer hit testing.
            IndicatorMode = ScrollingIndicatorMode.MouseIndicator,
            Height = 12,
            Margin = new Thickness(0, 0, 0, 2),
            Visibility = Visibility.Collapsed,
            SmallChange = 24,
            LargeChange = 160,
        };
        AutomationProperties.SetName(topScrollbar, UiLanguage.Pick("表格横向滚动", "Scroll table horizontally"));

        var host = new Grid { HorizontalAlignment = HorizontalAlignment.Left };
        host.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        host.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        Grid.SetRow(topScrollbar, 0);
        Grid.SetRow(scroller, 1);
        host.Children.Add(topScrollbar);
        host.Children.Add(scroller);

        var layout = new TableLayout(table, scroller, topScrollbar, host, naturalWidths, codeColumns);
        ConfigureHorizontalReading(scroller, topScrollbar);
        topScrollbar.ValueChanged += (_, args) =>
        {
            if (!layout.Syncing) scroller.ChangeView(args.NewValue, null, null, disableAnimation: true);
        };
        scroller.ViewChanged += (_, _) => UpdateTopScrollbar(layout);
        scroller.SizeChanged += (_, _) => UpdateTopScrollbar(layout);
        scroller.Loaded += (_, _) => UpdateTopScrollbar(layout);
        ApplyTableViewport(layout, ActualWidth);

        var paragraph = new Paragraph { Margin = new Thickness(20 * rows[0].ListDepth, 2, 0, 10) };
        paragraph.Inlines.Add(new InlineUIContainer { Child = host });
        return (paragraph, layout);
    }

    internal static ScrollViewer? FindHorizontalReadingArea(DependencyObject? source)
    {
        ScrollViewer? area = null;
        for (var node = source; node is not null; node = VisualTreeHelper.GetParent(node))
        {
            if (node is ScrollBar or ButtonBase) return null;
            if (node is MarkdownPresenter) return area;
            if (node is not ScrollViewer viewer) continue;
            if (viewer.HorizontalScrollMode != ScrollMode.Enabled || viewer.ScrollableWidth <= 0.5) return null;
            area = viewer;
        }
        return null;
    }

    private static void ConfigureHorizontalReading(ScrollViewer view, ScrollBar? topBar = null)
    {
        PointerRoutedEventArgs? passing = null;
        UIElement? surface = null;
        ScrollBar? bottomBar = null;

        static void SetHint(ScrollBar? bar, string? hint)
        {
            if (bar is null) return;
            var current = ToolTipService.GetToolTip(bar) as ToolTip;
            if (Equals(current?.Content, hint)) return;
            if (current is not null) current.IsOpen = false;
            ToolTipService.SetToolTip(bar, hint is null ? null : new ToolTip { Content = hint, PlacementTarget = bar });
        }

        void UpdateHint()
        {
            var hint = view.ScrollableWidth > 0.5
                ? UiLanguage.Pick("按住 Shift，用滚轮左右查看", "Hold Shift and use the mouse wheel to scroll horizontally")
                : null;
            SetHint(topBar, hint);
            SetHint(bottomBar, hint);
            AutomationProperties.SetHelpText(view, hint ?? string.Empty);
        }

        // WinUI maps a vertical wheel to the only enabled axis. Bypass just this
        // viewer, then let the transcript handle the original event and inertia.
        void BeforeViewer(object sender, PointerRoutedEventArgs e)
        {
            if (e.KeyModifiers != Windows.System.VirtualKeyModifiers.None ||
                e.GetCurrentPoint(view).Properties.IsHorizontalMouseWheel) return;
            passing = e;
            e.Handled = true;
        }

        view.AddHandler(UIElement.PointerWheelChangedEvent, new PointerEventHandler((_, e) =>
        {
            if (!ReferenceEquals(passing, e)) return;
            passing = null;
            e.Handled = false;
        }), handledEventsToo: true);

        view.Loaded += (_, _) =>
        {
            if (surface is not null) surface.PointerWheelChanged -= BeforeViewer;
            surface = VisualTreeHelper.GetChildrenCount(view) > 0 ? VisualTreeHelper.GetChild(view, 0) as UIElement : null;
            if (surface is not null) surface.PointerWheelChanged += BeforeViewer;
            bottomBar = FindHorizontalBar(view);
            UpdateHint();
        };
        view.RegisterPropertyChangedCallback(ScrollViewer.ScrollableWidthProperty, (_, _) => UpdateHint());
    }

    private static ScrollBar? FindHorizontalBar(DependencyObject element)
    {
        if (element is ScrollBar { Orientation: Orientation.Horizontal } bar) return bar;
        // Look only in the template, never walk the rows of a large table.
        if (element is ScrollContentPresenter) return null;
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(element); i++)
            if (FindHorizontalBar(VisualTreeHelper.GetChild(element, i)) is { } child) return child;
        return null;
    }

    private RichTextBlock CreateCell(IReadOnlyList<MarkdownInline> inlines, bool isHeader)
    {
        var text = new RichTextBlock
        {
            Style = (Style)Application.Current.Resources["MarkdownBodyTextStyle"],
            IsTextSelectionEnabled = true,
            TextWrapping = TextWrapping.Wrap,
            FontSize = BodyFontSize,
            LineHeight = EffectiveParagraphLineHeight,
        };
        WatchSelection(text);
        var paragraph = new Paragraph
        {
            FontSize = BodyFontSize,
            LineHeight = EffectiveParagraphLineHeight,
        };
        if (isHeader) paragraph.FontWeight = FontWeights.SemiBold;
        AppendInlines(paragraph.Inlines, inlines, trimContinuationIndent: true);
        text.Blocks.Add(paragraph);
        return text;
    }

    private static double MeasureColumnWidth(Grid table, int column)
    {
        return table.Children.OfType<Border>()
            .Where(cell => Grid.GetColumn(cell) == column)
            .Select(cell =>
            {
                cell.Child!.Measure(new Windows.Foundation.Size(double.PositiveInfinity, double.PositiveInfinity));
                return cell.Child.DesiredSize.Width;
            })
            .DefaultIfEmpty(0)
            .Max();
    }

    private void ApplyTableViewport(TableLayout layout, double viewportWidth)
    {
        if (viewportWidth > 0) layout.Host.Width = viewportWidth;
        var widths = layout.NaturalWidths.Select(width => Math.Clamp(width, 104, 420)).ToArray();
        if (viewportWidth <= 0)
        {
            SetColumnWidths(layout.Table, widths);
            return;
        }

        var minimums = widths.Select((width, column) =>
        {
            var isFieldColumn = layout.CodeColumns[column];
            var preferredFloor = isFieldColumn ? 300d : column == 0 ? 148d : 164d;
            return Math.Min(width, preferredFloor);
        }).ToArray();
        if (minimums.Sum() > viewportWidth)
        {
            SetColumnWidths(layout.Table, widths);
            return;
        }

        var excess = widths.Sum() - viewportWidth;
        if (excess <= 0)
        {
            SetColumnWidths(layout.Table, widths);
            return;
        }

        // Long narrative columns yield before the code-field column so common H3 fields stay whole.
        foreach (var column in Enumerable.Range(0, widths.Length)
                     .Where(column => !layout.CodeColumns[column])
                     .OrderByDescending(column => widths[column] - minimums[column]))
        {
            var reducible = widths[column] - minimums[column];
            var reduction = Math.Min(excess, reducible);
            widths[column] -= reduction;
            excess -= reduction;
            if (excess <= 0) break;
        }
        // Round shared column edges, not each width independently. At 150% a
        // fitted table otherwise acquires a one-pixel horizontal scroll range.
        if (excess <= 0 && XamlRoot is { } root)
        {
            var scale = root.RasterizationScale;
            double edge = 0, previous = 0;
            for (var i = 0; i < widths.Length; i++)
            {
                edge += widths[i];
                var rounded = Math.Round(edge * scale) / scale;
                widths[i] = rounded - previous;
                previous = rounded;
            }
        }
        SetColumnWidths(layout.Table, widths);
    }

    private static bool IsCodeColumn(IReadOnlyList<MarkdownBlock> rows, int column)
        => rows.Any(row => row.Cells is not null
            && column < row.Cells.Count
            && row.Cells[column].Any(inline => inline.Style.HasFlag(MarkdownInlineStyle.Code)));

    private static void SetColumnWidths(Grid table, IReadOnlyList<double> widths)
    {
        for (var column = 0; column < widths.Count; column++)
            table.ColumnDefinitions[column].Width = new GridLength(widths[column]);
    }

    private void FitTableViewports()
    {
        if (ActualWidth <= 0) return;
        foreach (var layout in _tableLayouts) ApplyTableViewport(layout, ActualWidth);
    }

    private static void UpdateTopScrollbar(TableLayout layout)
    {
        var maximum = Math.Max(0, layout.Scroller.ExtentWidth - layout.Scroller.ViewportWidth);
        layout.Syncing = true;
        layout.TopScrollbar.Maximum = maximum;
        layout.TopScrollbar.ViewportSize = layout.Scroller.ViewportWidth;
        layout.TopScrollbar.Value = Math.Min(maximum, layout.Scroller.HorizontalOffset);
        layout.TopScrollbar.Visibility = maximum > 0.5 ? Visibility.Visible : Visibility.Collapsed;
        layout.Syncing = false;
    }

    private bool AdaptsToColumn(MarkdownBlock block) =>
        block.Kind == MarkdownBlockKind.Paragraph && block.ListDepth == 0 && Role is "reply" or "question"
        && BodyFontSize == ReadingLayoutPreferences.SafeDefaults.BodyFontSize
        && Math.Abs(EffectiveParagraphLineHeight - ReadingTypography.ParagraphHeight(ReadingLayoutPreferences.SafeDefaults)) < .01;

    private void SizeProse(Paragraph paragraph)
    {
        bool answer = Role == "reply";
        paragraph.FontSize = _smallReadingColumn ? 15 : answer ? 19 : 17;
        paragraph.LineHeight = paragraph.FontSize * (answer ? 1.95 : 1.8);
    }

    private Paragraph CreateParagraph(MarkdownBlock block)
    {
        if (block.Kind == MarkdownBlockKind.Code) return CreateCodeParagraph(block);

        var paragraph = new Paragraph
        {
            Margin = new Thickness(0, 0, 0, 8),
            FontSize = BodyFontSize,
            LineHeight = EffectiveParagraphLineHeight,
        };

        if (AdaptsToColumn(block))
        {
            SizeProse(paragraph);
            if (Role == "reply") paragraph.FontFamily = new FontFamily("SimSun, Microsoft YaHei UI");
            else paragraph.Margin = new Thickness(0);
        }

        switch (block.Kind)
        {
            case MarkdownBlockKind.Heading:
                paragraph.FontSize = BodyFontSize + (block.Level <= 1 ? 7 : block.Level == 2 ? 5 : 2);
                paragraph.LineHeight = Math.Max(22, paragraph.FontSize * 1.35);
                paragraph.FontWeight = FontWeights.SemiBold;
                paragraph.Margin = new Thickness(0, 4, 0, 8);
                break;
            case MarkdownBlockKind.ListItem:
                paragraph.Margin = new Thickness(12 + 20 * block.ListDepth, 0, 0, 4);
                paragraph.Inlines.Add(new Run { Text = MarkdownPresentation.DisplayPrefix(block) });
                break;
            case MarkdownBlockKind.Quote:
                paragraph.Margin = new Thickness(12 + 20 * block.ListDepth, 2, 0, 8);
                paragraph.Inlines.Add(new Run { Text = MarkdownPresentation.DisplayPrefix(block), Foreground = (Brush)Application.Current.Resources["TextMutedBrush"] });
                break;
            case MarkdownBlockKind.Paragraph when block.ListDepth > 0:
                paragraph.Margin = new Thickness(12 + 20 * block.ListDepth, 0, 0, 8);
                break;
            case MarkdownBlockKind.Rule:
                paragraph.Foreground = (Brush)Application.Current.Resources["TextMutedBrush"];
                paragraph.Margin = new Thickness(0, 2, 0, 8);
                paragraph.Inlines.Add(new Run { Text = MarkdownPresentation.DisplayPrefix(block) });
                return paragraph;
        }

        AppendInlines(paragraph.Inlines, block.Inlines);
        return paragraph;
    }

    private Paragraph CreateCodeParagraph(MarkdownBlock block)
    {
        // MarkdownPresentation keeps the code block's original Lines text in its inlines.
        // Keep that text separate from the action label so copying excludes the fence,
        // optional language marker, and any surrounding explanation.
        var codeText = string.Concat(block.Inlines.Select(inline => inline.Text));
        var code = new RichTextBlock
        {
            Style = (Style)Application.Current.Resources["MarkdownBodyTextStyle"],
            IsTextSelectionEnabled = true,
            TextWrapping = WrapCode ? TextWrapping.Wrap : TextWrapping.NoWrap,
            FontFamily = new FontFamily("Cascadia Mono"),
            FontSize = Math.Max(12, BodyFontSize - 1),
            LineHeight = Math.Max(18, BodyFontSize * 1.45),
            Foreground = (Brush)Application.Current.Resources["TextSecondaryBrush"],
        };
        WatchSelection(code);
        var inner = new Paragraph
        {
            FontFamily = code.FontFamily,
            FontSize = code.FontSize,
            LineHeight = code.LineHeight,
        };
        AppendInlines(inner.Inlines, block.Inlines);
        code.Blocks.Add(inner);

        var viewport = new ScrollViewer
        {
            Content = code,
            HorizontalScrollMode = WrapCode ? ScrollMode.Disabled : ScrollMode.Enabled,
            HorizontalScrollBarVisibility = WrapCode ? ScrollBarVisibility.Disabled : ScrollBarVisibility.Auto,
            VerticalScrollMode = ScrollMode.Disabled,
            VerticalScrollBarVisibility = ScrollBarVisibility.Disabled,
            HorizontalAlignment = HorizontalAlignment.Stretch,
        };
        AutomationProperties.SetName(viewport, WrapCode ? UiLanguage.Pick("可换行代码块", "Wrapped code block") : UiLanguage.Pick("可横向滚动代码块", "Horizontally scrollable code block"));
        if (!WrapCode) ConfigureHorizontalReading(viewport);

        var copyCodeButton = new MessageCopyButton
        {
            CopyText = codeText,
            Label = UiLanguage.Pick("复制代码", "Copy code"),
            AutomationLabel = UiLanguage.Pick("复制代码", "Copy code"),
            CopiedLabel = UiLanguage.Pick("已复制", "Copied"),
            Style = (Style)Application.Current.Resources["CopyMessageButtonStyle"],
            IconGlyph = "\uE943",
            IconOnly = true,
        };
        AutomationProperties.SetAutomationId(copyCodeButton, "CopyCodeButton");

        var codeHost = new Grid();
        codeHost.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        codeHost.Children.Add(viewport);
        SetCodeCopyText(codeHost, codeText);

        var host = new StackPanel { Spacing = 2 };
        host.Children.Add(codeHost);
        host.Children.Add(copyCodeButton);

        var paragraph = new Paragraph { Margin = new Thickness(12 + 20 * block.ListDepth, 4, 0, 8) };
        paragraph.Inlines.Add(new InlineUIContainer { Child = host });
        return paragraph;
    }

    private double EffectiveParagraphLineHeight => ParagraphLineHeight > 0 ? ParagraphLineHeight : BodyLineHeight;

    private static void AppendInlines(InlineCollection target, IReadOnlyList<MarkdownInline> source, bool trimContinuationIndent = false)
    {
        foreach (var item in source)
        {
            var lines = item.Text.Split('\n');
            for (var index = 0; index < lines.Length; index++)
            {
                if (index > 0) target.Add(new LineBreak());
                var line = index > 0 && trimContinuationIndent ? lines[index].TrimStart(' ', '\t') : lines[index];
                if (line.Length == 0) continue;

                var run = new Run { Text = line };
                if (item.Style.HasFlag(MarkdownInlineStyle.Strong)) run.FontWeight = FontWeights.SemiBold;
                if (item.Style.HasFlag(MarkdownInlineStyle.Emphasis)) run.FontStyle = Windows.UI.Text.FontStyle.Italic;
                if (item.Style.HasFlag(MarkdownInlineStyle.Code))
                {
                    run.FontFamily = new FontFamily("Cascadia Mono");
                    run.Foreground = (Brush)Application.Current.Resources["TextSecondaryBrush"];
                }

                if (item.Link is not null)
                {
                    var hyperlink = new Hyperlink { NavigateUri = new Uri(item.Link) };
                    hyperlink.Inlines.Add(run);
                    target.Add(hyperlink);
                }
                else target.Add(run);
            }
        }
    }

    private sealed class TableLayout(
        Grid table,
        ScrollViewer scroller,
        ScrollBar topScrollbar,
        Grid host,
        double[] naturalWidths,
        bool[] codeColumns)
    {
        public Grid Table { get; } = table;
        public ScrollViewer Scroller { get; } = scroller;
        public ScrollBar TopScrollbar { get; } = topScrollbar;
        public Grid Host { get; } = host;
        public double[] NaturalWidths { get; } = naturalWidths;
        public bool[] CodeColumns { get; } = codeColumns;
        public bool Syncing { get; set; }
    }
}
