using QwenLocalChat.Core;

namespace QwenLocalChat.Tests;

public static class FormulaPreservationTests
{
    public static void FormulaTextSurvivesReadingAndCopy()
    {
        foreach (var raw in new[]
        {
            @"$$\gcd(24,\, 36) = 12$$", "$$9 + 3 = 12$$", "结果为 $9 + 3 = 12$。",
            "$$ x + y $$", "前文\n$$9 + 3 = 12$$\n后文", "$$\nx=1\n+y\n$$", "$$\na\n\n  b\n$$", "$$\n$$", "$$  \r\n  a+b\r\n$$",
            "原价 $10，现价 $8。", "gcd(24, 36) = 12", "结果为 $9 +", "$$", "$$\nx=1",
        })
        {
            var block = MarkdownPresentation.Parse(raw).Single();
            Equal(MarkdownBlockKind.Paragraph, block.Kind);
            Equal(raw, Text(block.Inlines));
            Equal(raw, MarkdownPresentation.ToPlainText(raw));
        }

        const string partial = "前文\n\n$$\nx=1";
        const string complete = partial + "\n$$";
        var before = MarkdownPresentation.Parse(partial);
        var after = MarkdownPresentation.Parse(complete);
        Equal(1, MarkdownPresentation.StablePrefixBlockCount(before, after));
        Equal(complete, MarkdownPresentation.ToPlainText(complete));
    }

    public static void FormulaContextsKeepStructure()
    {
        const string table = "| 名称 | 值 |\n| --- | --- |\n| 甲 | $a$ |";
        var row = MarkdownPresentation.Parse(table).Last();
        Equal(MarkdownBlockKind.TableRow, row.Kind);
        Equal("$a$", Text(row.Cells![1]));
        Equal("名称\t值\n甲\t$a$", MarkdownPresentation.ToPlainText(table));

        const string list = "- **$x$**\n- $$\n  y\n  $$";
        var items = MarkdownPresentation.Parse(list);
        Equal(MarkdownInlineStyle.Strong, items[0].Inlines.Single().Style);
        Equal(MarkdownBlockKind.ListItem, items[1].Kind);
        Equal("• $x$\n• $$\ny\n$$", MarkdownPresentation.ToPlainText(list));

        var links = MarkdownPresentation.Parse("[$x$](https://example.com/) 和 [$y$](file:///C:/test)").Single();
        Equal("https://example.com/", links.Inlines.First().Link);
        Equal("$x$ 和 $y$", Text(links.Inlines));
        Equal<string?>(null, links.Inlines.Last().Link);

        const string code = "`$a$`\n\n```tex\n$$b$$\n```";
        var blocks = MarkdownPresentation.Parse(code);
        Equal(MarkdownInlineStyle.Code, blocks[0].Inlines.Single().Style);
        Equal(MarkdownBlockKind.Code, blocks[1].Kind);
        Equal("$a$\n\n$$b$$", MarkdownPresentation.ToPlainText(code));
    }

    private static string Text(IEnumerable<MarkdownInline> runs) => string.Concat(runs.Select(run => run.Text));

    private static void Equal<T>(T expected, T actual)
    {
        if (!EqualityComparer<T>.Default.Equals(expected, actual))
            throw new InvalidOperationException($"Expected <{expected}>, got <{actual}>.");
    }
}
