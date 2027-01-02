using UglyToad.PdfPig;
using UglyToad.PdfPig.Content;

namespace QwenLocalChat.Core;

/// <summary>Turns a PDF attachment into plain text for the text-only chat model.</summary>
public static class PdfAttachmentText
{
    public static bool IsPdf(string? pathOrExtension)
        => string.Equals(ChatAttachmentPolicy.NormalizeExtension(pathOrExtension), ".pdf", StringComparison.Ordinal);

    public static string ExtractPage(string path, int pageNumber, int maxChars, out bool truncated)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(path);
        if (maxChars < 1) throw new ArgumentOutOfRangeException(nameof(maxChars));
        using var document = PdfDocument.Open(path);
        if (pageNumber < 1 || pageNumber > document.NumberOfPages)
            throw new ArgumentOutOfRangeException(nameof(pageNumber));
        var text = ExtractWithColumnBoundaries(document.GetPage(pageNumber)).Trim();
        truncated = text.Length > maxChars;
        if (truncated) text = text[..ChatAttachmentComposer.PrefixLength(text, maxChars)];
        return text;
    }

    public static string Extract(string path, int maxChars, out bool truncated)
    {
        truncated = false;
        ArgumentException.ThrowIfNullOrWhiteSpace(path);
        if (maxChars < 1)
            throw new ArgumentOutOfRangeException(nameof(maxChars));

        using var document = PdfDocument.Open(path);
        var builder = new System.Text.StringBuilder();
        foreach (var page in document.GetPages())
        {
            var pageText = ExtractWithColumnBoundaries(page);
            if (string.IsNullOrWhiteSpace(pageText)) continue;
            // At an exact page boundary, only a later nonblank page means text was omitted.
            if (builder.Length == maxChars)
            {
                truncated = true;
                break;
            }
            if (builder.Length > 0) builder.AppendLine().AppendLine();
            builder.Append("第 ").Append(page.Number).AppendLine(" 页");
            builder.Append(pageText.Trim());
            if (builder.Length > maxChars) break;
        }

        var text = builder.ToString().Trim();
        if (text.Length > maxChars)
        {
            text = text[..ChatAttachmentComposer.PrefixLength(text, maxChars)];
            truncated = true;
        }
        return text;
    }

    // A PDF can draw cells by column. Only replace runs of table rows, leaving
    // the author's reading order intact for prose, including two-column pages.
    internal static string ExtractWithColumnBoundaries(Page page)
    {
        var letters = page.Letters;
        var rows = new List<List<int>>();
        foreach (var index in Enumerable.Range(0, letters.Count).OrderByDescending(i => letters[i].StartBaseLine.Y))
        {
            var letter = letters[index];
            if (string.IsNullOrEmpty(letter.Value)) continue;
            // Labels and values can sit on slightly offset baselines.
            var tolerance = Math.Max(1.5, letter.FontSize * 0.25);
            if (rows.Count == 0 || letters[rows[^1][0]].StartBaseLine.Y - letter.StartBaseLine.Y > tolerance)
                rows.Add([]);
            rows[^1].Add(index);
        }

        double Left(int i) => letters[i].StartBaseLine.X;
        double Gap(int a, int b) => Left(b) - letters[a].EndBaseLine.X;
        var columns = new List<double[]>(rows.Count);
        foreach (var row in rows)
        {
            row.Sort((a,b) => Left(a).CompareTo(Left(b)));
            // Wide gutters in PDF points identify the start of value columns.
            columns.Add(row.Skip(1).Where((next,i) => Gap(row[i], next) >= 16).Select(Left).ToArray());
        }

        // Require two neighboring rows with at least three cells. An isolated
        // header or footer must not change how the rest of a page is read.
        var tables = new Dictionary<int,string>();
        var inTable = new bool[letters.Count];
        for (int start = 0; start + 1 < rows.Count; start++)
        {
            var anchors = columns[start];
            if (anchors.Length < 2 || columns[start + 1].Length < 2) continue;
            var table = new System.Text.StringBuilder();
            var first = int.MaxValue;
            var end = start;
            for (; end < rows.Count; end++)
            {
                var row = rows[end];
                // A continuation may have blank cells, or a value may nearly
                // fill its column. Use alignment to recover those boundaries.
                int Aligned(int i) => Array.FindIndex(anchors, x => Math.Abs(x - Left(i)) <= 1.5);
                var leading = Aligned(row[0]) + 1;
                if (columns[end].Length < 2 && leading == 0 &&
                    !row.Skip(1).Where((next,i) => Gap(row[i],next) > 2).Any(i => Aligned(i) >= 0))
                    break;

                table.AppendLine().Append('\t', leading);
                for (int j = 0; j < row.Count; j++)
                {
                    var i = row[j];
                    if (j > 0)
                    {
                        var gap = Gap(row[j-1], i);
                        if (gap >= 16 || gap > 2 && Aligned(i) >= 0) table.Append('\t');
                    }
                    table.Append(letters[i].Value);
                    first = Math.Min(first, i);
                    inTable[i] = true;
                }
                if (columns[end].Length >= 2) anchors = columns[end];
            }
            tables[first] = table.AppendLine().ToString();
            start = end - 1;
        }
        if (tables.Count == 0) return page.Text;

        var text = new System.Text.StringBuilder();
        for (int i = 0; i < letters.Count; i++)
        {
            if (tables.TryGetValue(i, out var table)) text.Append(table);
            if (!inTable[i]) text.Append(letters[i].Value);
        }
        return text.ToString();
    }
}
