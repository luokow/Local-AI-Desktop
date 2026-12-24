using System.Text;
using Markdig;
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
    {
        if (string.IsNullOrEmpty(markdown)) return [];

        var result = new List<MarkdownBlock>();
        AppendBlocks(Markdown.Parse(markdown, Pipeline), result);
        return result;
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
                        ParseInlines(paragraph.Inline)));
                    break;
                case HeadingBlock heading:
                    result.Add(new MarkdownBlock(MarkdownBlockKind.Heading, ParseInlines(heading.Inline), heading.Level));
                    break;
                case QuoteBlock quote:
                    AppendBlocks(quote, result, MarkdownBlockKind.Quote);
                    break;
                case ListBlock list:
                    AppendList(list, result, listDepth);
                    break;
                case Table table:
                    AppendTable(table, result);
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
                    AppendBlocks(nested, result, forcedKind);
                    break;
                case LeafBlock leaf when leaf.Inline is not null:
                    result.Add(new MarkdownBlock(forcedKind ?? MarkdownBlockKind.Paragraph, ParseInlines(leaf.Inline)));
                    break;
            }
        }
    }

    private static void AppendTable(Table table, List<MarkdownBlock> result)
    {
        var rows = table.OfType<TableRow>().Select(row => (
            row.IsHeader,
            Cells: row.OfType<TableCell>().Select(cell => cell.OfType<ParagraphBlock>()
                .SelectMany(paragraph => ParseInlines(paragraph.Inline))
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

    private static void AppendList(ListBlock list, List<MarkdownBlock> result, int listDepth)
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
            AppendBlocks(item, itemBlocks, listDepth: listDepth + 1);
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

    private static IReadOnlyList<MarkdownInline> ParseInlines(ContainerInline? container)
    {
        if (container is null) return [];
        var result = new List<MarkdownInline>();
        AppendInlines(container.FirstChild, result, MarkdownInlineStyle.None, null);
        return result;
    }

    private static void AppendInlines(Inline? current, List<MarkdownInline> result, MarkdownInlineStyle style, string? link)
    {
        while (current is not null)
        {
            switch (current)
            {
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
                    AppendInlines(emphasis.FirstChild, result, style | emphasisStyle, link);
                    break;
                case LinkInline markdownLink:
                    AppendInlines(markdownLink.FirstChild, result, style, SafeLink(markdownLink.Url));
                    break;
                case HtmlInline html:
                    AddRun(result, IsLineBreakTag(html.Tag) ? "\n" : html.Tag, style, link);
                    break;
                case ContainerInline nested:
                    AppendInlines(nested.FirstChild, result, style, link);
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
