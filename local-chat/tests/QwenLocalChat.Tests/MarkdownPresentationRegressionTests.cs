using QwenLocalChat.Core;

namespace QwenLocalChat.Tests;

public static class MarkdownPresentationRegressionTests
{
    public static void CodeBlockPreservesExactCopyText()
    {
        const string markdown = "解释文字\n\n```csharp\n    var 标识 = \"值\";  \n\tConsole.WriteLine(标识);  \n```\n\n后续说明";

        var code = MarkdownPresentation.Parse(markdown).Single(block => block.Kind == MarkdownBlockKind.Code);
        var copyText = string.Concat(code.Inlines.Select(inline => inline.Text));

        Require("    var 标识 = \"值\";  \n\tConsole.WriteLine(标识);  ", copyText,
            "code-block copy text must retain indentation and trailing whitespace without its language, fences, or surrounding prose");
        Require("csharp", code.Language, "the language stays metadata rather than code copy text");
    }

    public static void NestedListsKeepHierarchyAndCopyText()
    {
        const string markdown = "3. 准备\n    - 子步骤\n        1. 例外条件\n\n            ~~~text\n            保留代码缩进\n            ~~~\n4. 完成";

        var parsed = MarkdownPresentation.Parse(markdown);
        var blocks = parsed
            .Where(block => block.Kind == MarkdownBlockKind.ListItem)
            .ToArray();
        var codeBlock = parsed.SingleOrDefault(block => block.Kind == MarkdownBlockKind.Code);
        if (codeBlock is null)
            throw new InvalidOperationException($"the nested fenced code block was not parsed as code: {string.Join(" | ", parsed.Select(block => $"{block.Kind}/{block.ListDepth}/{block.Prefix}"))}");

        Require(4, blocks.Length, "nested list items and the fenced code block must remain visible");
        Require("3.", blocks[0].Prefix, "ordered lists must retain their authored start number");
        Require(0, blocks[0].ListDepth, "the first list item must be at the root depth");
        Require("•", blocks[1].Prefix, "the nested unordered item must retain its bullet");
        Require(1, blocks[1].ListDepth, "the nested unordered item must expose its depth");
        Require("1.", blocks[2].Prefix, "the nested ordered item must retain its number");
        Require(2, blocks[2].ListDepth, "the nested ordered item must expose its depth");
        Require("4.", blocks[3].Prefix, "the following root item must stay at the original numbering level");
        Require(0, blocks[3].ListDepth, "the following root item must return to root depth");
        Require(3, codeBlock.ListDepth, "a fenced block in a nested list must keep its code kind and nested depth");

        Require(
            "3. 准备\n  • 子步骤\n    1. 例外条件\n      保留代码缩进\n4. 完成",
            MarkdownPresentation.ToPlainText(markdown),
            "copying must preserve nested list hierarchy and include a code block without Markdown fences");

        const string mixedBlocks = "- 首段\n\n  第二段\n\n  > 列表内引用\n\n  | 列 | 值 |\n  | - | - |\n  | A | B |";
        var mixed = MarkdownPresentation.Parse(mixedBlocks);
        Require(MarkdownBlockKind.Paragraph,
            mixed.Single(block => string.Concat(block.Inlines.Select(run => run.Text)) == "第二段").Kind,
            "a second paragraph in a list must not become another list marker");
        Require(1,
            mixed.Single(block => string.Concat(block.Inlines.Select(run => run.Text)) == "第二段").ListDepth,
            "a second paragraph in a list must keep its content indentation");
        Require(MarkdownBlockKind.Quote,
            mixed.Single(block => string.Concat(block.Inlines.Select(run => run.Text)) == "列表内引用").Kind,
            "a quote in a list must retain quote presentation");
        Require(1, mixed.First(block => block.Kind == MarkdownBlockKind.TableRow).ListDepth,
            "table rows in a list must retain their content indentation");
    }

    public static void IncrementalBlocksReuseOnlyStablePrefix()
    {
        var before = MarkdownPresentation.Parse("# 标题\n\n保留 **重点** 和 [网站](https://example.com)。\n\n后文");
        var after = MarkdownPresentation.Parse("# 标题\n\n保留 **重点** 和 [网站](https://example.com)。\n\n后文补全。");
        Require(2, MarkdownPresentation.StablePrefixBlockCount(before, after),
            "an unchanged heading and styled safe-link paragraph can remain rendered");

        var previousTable = MarkdownPresentation.Parse("前文\n\n| 名称 | 值 |\n| --- | --- |\n| A | 1 |\n\n后文");
        var changedTable = MarkdownPresentation.Parse("前文\n\n| 名称 | 值 |\n| --- | --- |\n| A | 2 |\n\n后文");
        Require(1, MarkdownPresentation.StablePrefixBlockCount(previousTable, changedTable),
            "changing one table row must rebuild the complete table rather than retain its header");

        var unsafeLink = MarkdownPresentation.Parse("# 标题\n\n保留 [本地](file:///C:/secret.txt)。");
        var safeLink = MarkdownPresentation.Parse("# 标题\n\n保留 [本地](https://example.com)。");
        Require(1, MarkdownPresentation.StablePrefixBlockCount(unsafeLink, safeLink),
            "a link target change must not reuse an inline whose actionable semantics changed");

        var longPrefix = string.Join("\n\n", Enumerable.Range(1, 80).Select(index => $"第{index}段内容。"));
        var longBefore = MarkdownPresentation.Parse(longPrefix);
        var longAfter = MarkdownPresentation.Parse(longPrefix + "\n\n新增的第81段。");
        Require(80, longBefore.Count, "the long-answer baseline has one rendered paragraph per completed paragraph");
        Require(81, longAfter.Count, "appending one paragraph creates one additional rendered paragraph");
        Require(80, MarkdownPresentation.StablePrefixBlockCount(longBefore, longAfter),
            "a completed long-answer prefix must leave only the appended paragraph to render");
    }

    private static void Require<T>(T expected, T actual, string message)
    {
        if (!EqualityComparer<T>.Default.Equals(expected, actual))
            throw new InvalidOperationException($"{message}. Expected: {expected}. Actual: {actual}.");
    }
}
