using System.Text;
using Markdig;
using Markdig.Extensions.Mathematics;
using Markdig.Extensions.Tables;
using Markdig.Syntax;
using Markdig.Syntax.Inlines;

namespace QwenLocalChat.Core;

[Flags]
public enum MarkdownInlineStyle
{
    None = 0,
    Strong = 1,
    Emphasis = 2,
    Code = 4,
}

public enum MarkdownBlockKind
{
    Paragraph,
    Heading,
    Quote,
    Code,
    ListItem,
    Rule,
    TableRow,
}

public sealed record MarkdownInline(string Text, MarkdownInlineStyle Style = MarkdownInlineStyle.None, string? Link = null);

public sealed record MarkdownBlock(
    MarkdownBlockKind Kind,
    IReadOnlyList<MarkdownInline> Inlines,
    int Level = 0,
    string? Prefix = null,
    string? Language = null,
    IReadOnlyList<IReadOnlyList<MarkdownInline>>? Cells = null,
    int ListDepth = 0);

public static class MarkdownPresentation
{
    private static readonly MarkdownPipeline Pipeline = new MarkdownPipelineBuilder()
        .UseAdvancedExtensions()
        .Build();

    public static IReadOnlyList<MarkdownBlock> Parse(string markdown)
        => string.IsNullOrEmpty(markdown) ? [] : Present(Markdown.Parse(markdown, Pipeline), markdown);

    private static List<MarkdownBlock> Present(MarkdownDocument document, string markdown)
    {
        var result = new List<MarkdownBlock>();
        AppendBlocks(document, result, markdown);
        return result;
    }

    // Selection includes these runs. Copy and export intentionally use other markers.
    public static string DisplayPrefix(MarkdownBlock block) => block.Kind switch
    {
        MarkdownBlockKind.ListItem => $"{block.Prefix} ",
        MarkdownBlockKind.Quote => "│ ",
        MarkdownBlockKind.Rule => "────────────────",
        _ => "",
    };

    /// <summary>Returns the unambiguous source offset, or -1 to edit the whole reply.</summary>
    public static int EditableSelectionStart(string markdown, string? selected)
    {
        if (string.IsNullOrWhiteSpace(selected) || selected.Length >= markdown.Length) return -1;
        var at = markdown.IndexOf(selected, StringComparison.Ordinal);
        if (at < 0 || at != markdown.LastIndexOf(selected, StringComparison.Ordinal)) return -1;

        var document = Markdown.Parse(markdown, Pipeline);
        var visible = string.Join("\n\n", Present(document, markdown).Select(block =>
            block.Cells is { } cells
                ? string.Join('\t', cells.Select(cell => string.Concat(cell.Select(run => run.Text))))
                : DisplayPrefix(block) + string.Concat(block.Inlines.Select(run => run.Text))));
        var displayAt = visible.IndexOf(selected, StringComparison.Ordinal);
        if (displayAt < 0 || displayAt != visible.LastIndexOf(selected, StringComparison.Ordinal)) return -1;
        if (visible == markdown) return at;

        // Even one match in each string can point to different places. A styled
        // phrase might only occur verbatim in a link destination. Require a text
        // node covering the original characters, never the surrounding markup.
        foreach (var node in document.Descendants())
        {
            if (node.Span.Start > at || node.Span.End < at + selected.Length - 1) continue;
            var text = node switch
            {
                LiteralInline literal => literal.Content.ToString(),
                CodeInline code => code.Content,
                CodeBlock code => code.Lines.ToString(),
                MathInline => markdown[node.Span.Start..(node.Span.End + 1)],
                HtmlInline html when !IsLineBreakTag(html.Tag) => html.Tag,
                HtmlBlock html => html.Lines.ToString(),
                _ => null,
            };
            if (text?.Contains(selected, StringComparison.Ordinal) == true) return at;
        }
        return -1;
    }

    /// <summary>
    /// Finds the rendered prefix whose structure and safe-link semantics are unchanged.
    /// A changed table is always returned from its first row so a renderer never retains
    /// a partial table while rebuilding the rest of that table.
    /// </summary>
    public static int StablePrefixBlockCount(
        IReadOnlyList<MarkdownBlock> previous,
        IReadOnlyList<MarkdownBlock> current)
    {
        var count = 0;
        while (count < previous.Count && count < current.Count && SameBlock(previous[count], current[count]))
            count++;

        var tableChanged = (count < previous.Count && previous[count].Kind == MarkdownBlockKind.TableRow)
            || (count < current.Count && current[count].Kind == MarkdownBlockKind.TableRow);
        if (!tableChanged) return count;

        while (count > 0 && (previous[count - 1].Kind == MarkdownBlockKind.TableRow
            || current[count - 1].Kind == MarkdownBlockKind.TableRow))
            count--;
        return count;
    }

    public static string ToPlainText(string markdown)
    {
        var blocks = Parse(markdown);
        var result = new StringBuilder();
        MarkdownBlockKind? previousKind = null;
        var previousListDepth = 0;

        foreach (var block in blocks)
        {
            if (result.Length > 0)
            {
                var adjacentRows = previousKind == block.Kind
                    && block.Kind is MarkdownBlockKind.ListItem or MarkdownBlockKind.TableRow;
                var adjacentListContent = block.ListDepth > 0
                    || previousListDepth > 0 && block.Kind is MarkdownBlockKind.ListItem or MarkdownBlockKind.Code;
                result.Append(adjacentRows || adjacentListContent ? '\n' : "\n\n");
            }

            var text = block.Kind == MarkdownBlockKind.TableRow && block.Cells is not null
                ? string.Join('\t', block.Cells.Select(cell => string.Concat(cell.Select(run => run.Text)).TrimEnd('\r', '\n')))
                : string.Concat(block.Inlines.Select(run => run.Text)).TrimEnd('\r', '\n');
            if (block.Kind == MarkdownBlockKind.Code && block.ListDepth > 0)
                text = IndentLines(text, block.ListDepth * 2);
            switch (block.Kind)
            {
                case MarkdownBlockKind.ListItem:
                    result.Append(new string(' ', block.ListDepth * 2));
                    result.Append(block.Prefix);
                    if (!string.IsNullOrEmpty(block.Prefix)) result.Append(' ');
                    result.Append(text);
                    break;
                case MarkdownBlockKind.Quote:
                    if (block.ListDepth > 0) result.Append(new string(' ', block.ListDepth * 2));
                    result.Append("> ");
                    result.Append(text);
                    break;
                case MarkdownBlockKind.Paragraph when block.ListDepth > 0:
                    result.Append(new string(' ', block.ListDepth * 2));
                    result.Append(text);
                    break;
                case MarkdownBlockKind.Rule:
                    result.Append("────────");
                    break;
                default:
                    result.Append(text);
                    break;
            }
            previousKind = block.Kind;
            previousListDepth = block.ListDepth;
        }

        return result.ToString();
    }

    private static string IndentLines(string text, int spaces)
    {
        if (text.Length == 0 || spaces <= 0) return text;
        var indent = new string(' ', spaces);
        return indent + text.Replace("\n", "\n" + indent, StringComparison.Ordinal);
    }

    private static void AppendBlocks(
        ContainerBlock container,
        List<MarkdownBlock> result,
        string source,
        MarkdownBlockKind? forcedKind = null,
        int listDepth = 0)
    {
        foreach (var block in container)
        {
            switch (block)
            {
                case ParagraphBlock paragraph:
                    result.Add(new MarkdownBlock(
                        forcedKind ?? MarkdownBlockKind.Paragraph,
                        ParseInlines(paragraph.Inline, source)));
                    break;
                case HeadingBlock heading:
                    result.Add(new MarkdownBlock(MarkdownBlockKind.Heading, ParseInlines(heading.Inline, source), heading.Level));
                    break;
                case QuoteBlock quote:
                    AppendBlocks(quote, result, source, MarkdownBlockKind.Quote);
                    break;
                case ListBlock list:
                    AppendList(list, result, source, listDepth);
                    break;
                case Table table:
                    AppendTable(table, result, source);
                    break;
                case MathBlock math:
                    result.Add(new MarkdownBlock(
                        forcedKind ?? MarkdownBlockKind.Paragraph,
                        [new MarkdownInline(BlockFormulaText(math, source))]));
                    break;
                case FencedCodeBlock fenced:
                    result.Add(new MarkdownBlock(
                        MarkdownBlockKind.Code,
                        [new MarkdownInline(fenced.Lines.ToString(), MarkdownInlineStyle.Code)],
                        Language: fenced.Info?.ToString()));
                    break;
                case CodeBlock code:
                    result.Add(new MarkdownBlock(
                        MarkdownBlockKind.Code,
                        [new MarkdownInline(code.Lines.ToString(), MarkdownInlineStyle.Code)]));
                    break;
                case HtmlBlock html:
                    result.Add(new MarkdownBlock(
                        forcedKind ?? MarkdownBlockKind.Paragraph,
                        [new MarkdownInline(html.Lines.ToString())]));
                    break;
                case ThematicBreakBlock:
                    result.Add(new MarkdownBlock(MarkdownBlockKind.Rule, []));
                    break;
                case ContainerBlock nested:
                    AppendBlocks(nested, result, source, forcedKind);
                    break;
                case LeafBlock leaf when leaf.Inline is not null:
                    result.Add(new MarkdownBlock(forcedKind ?? MarkdownBlockKind.Paragraph, ParseInlines(leaf.Inline, source)));
                    break;
            }
        }
    }

    private static string BlockFormulaText(MathBlock math, string source)
    {
        // An unfinished block's span may end at the opening fence. Inside lists
        // and quotes, the raw span also includes the container's line prefixes.
        if (math.Parent is MarkdownDocument)
        {
            if (math.ClosingFencedCharCount > 0)
                return source[math.Span.Start..(math.Span.End + 1)];
            if (math.IsOpen) return source[math.Span.Start..];
        }

        var opening = new string(math.FencedChar, math.OpeningFencedCharCount);
        var body = math.Lines.Count == 0 ? "" : "\n" + math.Lines.ToString();
        return math.ClosingFencedCharCount == 0
            ? opening + body
            : opening + body + "\n" + new string(math.FencedChar, math.ClosingFencedCharCount);
    }

    private static void AppendTable(Table table, List<MarkdownBlock> result, string source)
    {
        var rows = table.OfType<TableRow>().Select(row => (
            row.IsHeader,
            Cells: row.OfType<TableCell>().Select(cell => cell
                .SelectMany(block => CellInlines(block, source))
                .ToArray()).ToArray())).ToArray();

        foreach (var row in rows)
        {
            var cells = row.Cells.Cast<IReadOnlyList<MarkdownInline>>().ToArray();
            result.Add(new MarkdownBlock(
                MarkdownBlockKind.TableRow,
                cells.SelectMany(cell => cell).ToArray(),
                Level: row.IsHeader ? 1 : 0,
                Cells: cells));
        }
    }

    private static IReadOnlyList<MarkdownInline> CellInlines(Block block, string source) => block switch
    {
        ParagraphBlock paragraph => ParseInlines(paragraph.Inline, source),
        MathBlock math => [new MarkdownInline(BlockFormulaText(math, source))],
        _ => [],
    };

    private static void AppendList(ListBlock list, List<MarkdownBlock> result, string source, int listDepth)
    {
        var number = list.IsOrdered && int.TryParse(list.OrderedStart, out var orderedStart)
            ? orderedStart
            : 1;
        foreach (var item in list.OfType<ListItemBlock>())
        {
            var itemBlocks = new List<MarkdownBlock>();
            var emittedItemText = false;
            // The list item's own paragraphs are at this depth. Nested ListBlocks are
            // discovered while descending through the item and add one level there.
            AppendBlocks(item, itemBlocks, source, listDepth: listDepth + 1);
            var prefix = list.IsOrdered ? $"{number}{list.OrderedDelimiter}" : "•";
            foreach (var itemBlock in itemBlocks)
            {
                if (itemBlock.Kind == MarkdownBlockKind.Code)
                {
                    result.Add(itemBlock with
                    {
                        ListDepth = itemBlock.ListDepth > listDepth
                            ? itemBlock.ListDepth
                            : listDepth + 1,
                    });
                    continue;
                }

                // Nested lists already carry their own marker and depth.
                // Relabeling them here would flatten their hierarchy.
                if (itemBlock.ListDepth > listDepth)
                {
                    result.Add(itemBlock);
                    continue;
                }

                if (itemBlock.Kind != MarkdownBlockKind.Paragraph || emittedItemText)
                {
                    result.Add(itemBlock with { ListDepth = listDepth + 1 });
                    continue;
                }

                result.Add(itemBlock with
                {
                    Kind = MarkdownBlockKind.ListItem,
                    Prefix = prefix,
                    ListDepth = itemBlock.ListDepth == 0 ? listDepth : itemBlock.ListDepth,
                });
                prefix = string.Empty;
                emittedItemText = true;
            }
            number++;
        }
    }

    private static IReadOnlyList<MarkdownInline> ParseInlines(ContainerInline? container, string source)
    {
        if (container is null) return [];
        var result = new List<MarkdownInline>();
        AppendInlines(container.FirstChild, result, source, MarkdownInlineStyle.None, null);
        return result;
    }

    private static void AppendInlines(Inline? current, List<MarkdownInline> result, string source, MarkdownInlineStyle style, string? link)
    {
        while (current is not null)
        {
            switch (current)
            {
                case MathInline math:
                    // Content alone omits the delimiters and can trim spaces inside them.
                    AddRun(result, source[math.Span.Start..(math.Span.End + 1)], style, link);
                    break;
                case LiteralInline literal:
                    AddRun(result, literal.Content.ToString(), style, link);
                    break;
                case CodeInline code:
                    AddRun(result, code.Content, style | MarkdownInlineStyle.Code, link);
                    break;
                case LineBreakInline:
                    AddRun(result, "\n", style, link);
                    break;
                case EmphasisInline emphasis:
                    var emphasisStyle = emphasis.DelimiterCount >= 2
                        ? MarkdownInlineStyle.Strong
                        : MarkdownInlineStyle.Emphasis;
                    AppendInlines(emphasis.FirstChild, result, source, style | emphasisStyle, link);
                    break;
                case LinkInline markdownLink:
                    AppendInlines(markdownLink.FirstChild, result, source, style, SafeLink(markdownLink.Url));
                    break;
                case HtmlInline html:
                    AddRun(result, IsLineBreakTag(html.Tag) ? "\n" : html.Tag, style, link);
                    break;
                case ContainerInline nested:
                    AppendInlines(nested.FirstChild, result, source, style, link);
                    break;
            }
            current = current.NextSibling;
        }
    }

    private static bool IsLineBreakTag(string tag)
        => tag.Equals("<br>", StringComparison.OrdinalIgnoreCase)
            || tag.Equals("<br/>", StringComparison.OrdinalIgnoreCase)
            || tag.Equals("<br />", StringComparison.OrdinalIgnoreCase);

    private static string? SafeLink(string? candidate)
    {
        if (!Uri.TryCreate(candidate, UriKind.Absolute, out var uri)) return null;
        return uri.Scheme is "http" or "https" ? uri.AbsoluteUri : null;
    }

    private static void AddRun(List<MarkdownInline> result, string text, MarkdownInlineStyle style, string? link)
    {
        if (text.Length == 0) return;
        // A real line break must remain its own inline so UI renderers can create a LineBreak.
        if (text == "\n")
        {
            result.Add(new MarkdownInline(text, style, link));
            return;
        }
        if (result.Count > 0 && result[^1].Style == style && result[^1].Link == link)
        {
            result[^1] = result[^1] with { Text = result[^1].Text + text };
            return;
        }
        result.Add(new MarkdownInline(text, style, link));
    }

    private static bool SameBlock(MarkdownBlock left, MarkdownBlock right)
    {
        if (left.Kind != right.Kind || left.Level != right.Level || left.Prefix != right.Prefix
            || left.Language != right.Language || left.ListDepth != right.ListDepth
            || !SameInlines(left.Inlines, right.Inlines)) return false;
        if (left.Cells is null || right.Cells is null) return left.Cells is null && right.Cells is null;
        return left.Cells.Count == right.Cells.Count
            && left.Cells.Zip(right.Cells).All(pair => SameInlines(pair.First, pair.Second));
    }

    private static bool SameInlines(IReadOnlyList<MarkdownInline> left, IReadOnlyList<MarkdownInline> right)
        => left.Count == right.Count && left.Zip(right).All(pair => pair.First == pair.Second);
}
