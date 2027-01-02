using QwenLocalChat.Core;
using UglyToad.PdfPig;
using UglyToad.PdfPig.Content;
using UglyToad.PdfPig.Core;
using UglyToad.PdfPig.Fonts.Standard14Fonts;
using UglyToad.PdfPig.Writer;

namespace QwenLocalChat.Tests;

public static class PdfAttachmentTextRegressionTests
{
    public static void SelectedPageOnly()
    {
        var directory = Directory.CreateTempSubdirectory("chat-pdf-selected-");
        var path = Path.Combine(directory.FullName, "chapters.pdf");
        try
        {
            var pdf = new PdfDocumentBuilder();
            var font = pdf.AddStandard14Font(Standard14Font.Helvetica);
            pdf.AddPage(PageSize.A4).AddText("OTHER PAGE", 12, new PdfPoint(50, 770), font);
            pdf.AddPage(PageSize.A4).AddText("CHOSEN PAGE", 12, new PdfPoint(50, 770), font);
            File.WriteAllBytes(path, pdf.Build());
            var selected = PdfAttachmentText.ExtractPage(path, 2, 1000, out var truncated);
            if (truncated || !selected.Contains("CHOSEN PAGE", StringComparison.Ordinal)
                || selected.Contains("OTHER PAGE", StringComparison.Ordinal))
                throw new InvalidOperationException("Selected PDF text included another page or lost its page.");
            var shortened = PdfAttachmentText.ExtractPage(path, 2, 6, out var clipped);
            if (!clipped || shortened != "CHOSEN") throw new InvalidOperationException("Selected page limit was not reported.");
            foreach (var invalid in new[] { 0, 3 })
            {
                try { PdfAttachmentText.ExtractPage(path, invalid, 1000, out _); }
                catch (ArgumentOutOfRangeException) { continue; }
                throw new InvalidOperationException("A nonexistent page was accepted.");
            }
        }
        finally { File.Delete(path); directory.Delete(); }
    }

    public static void ExactPageLimitReportsOnlyOmittedText()
    {
        var directory = Directory.CreateTempSubdirectory("chat-pdf-boundary-");
        var path = Path.Combine(directory.FullName, "chapters.pdf");
        try
        {
            const int limit = 1000;
            var header = "第 1 页" + Environment.NewLine;
            var first = new string('A', limit - header.Length);
            foreach (var (blank, more) in new[] { (false, false), (true, false), (true, true), (false, true) })
            {
                var pdf = new PdfDocumentBuilder();
                var font = pdf.AddStandard14Font(Standard14Font.Helvetica);
                var page = pdf.AddPage(PageSize.A4);
                for (var start = 0; start < first.Length; start += 60)
                    page.AddText(first.Substring(start, Math.Min(60, first.Length - start)), 10,
                        new PdfPoint(45, 775 - 20 * (start / 60)), font);
                if (blank) pdf.AddPage(PageSize.A4);
                if (more) pdf.AddPage(PageSize.A4).AddText("Appendix", 12, new PdfPoint(50, 770), font);
                File.WriteAllBytes(path, pdf.Build());

                var policy = ChatAttachmentPolicy.SafeDefaults with { MaxCharsPerFile = limit };
                var item = ChatAttachmentComposer.Load([path], policy).Readable.Single();
                if (item.TextContent != header + first)
                    throw new InvalidOperationException("The full first page should fit exactly.");
                if (item.Truncated != more)
                    throw new InvalidOperationException($"Expected Truncated={more} at {limit}, blank={blank}, got {item.Truncated}.");
                var full = PdfAttachmentText.Extract(path, 2000, out var clipped);
                if (clipped || full.Contains("Appendix", StringComparison.Ordinal) != more)
                    throw new InvalidOperationException("An available appendix must be readable with a larger limit.");
            }
        }
        finally
        {
            File.Delete(path);
            directory.Delete();
        }
    }

    public static void PreservesWideVisualColumnBreaks()
    {
        var directory = Directory.CreateTempSubdirectory("chat-pdf-");
        var path = Path.Combine(directory.FullName, "layout.pdf");
        try
        {
            var document = new PdfDocumentBuilder();
            var page = document.AddPage(PageSize.A4);
            var font = document.AddStandard14Font(Standard14Font.Helvetica);
            // The producer wrote each column separately. The first heading sits a
            // little lower than the models, leaving a gap of about 20 points.
            page.AddText("Specification", 9, new PdfPoint(50, 758), font);
            page.AddText("Diameter", 9, new PdfPoint(50, 742), font);
            page.AddText("ALPHA-20", 9, new PdfPoint(122, 760), font);
            page.AddText("12 +/- 2 mm", 9, new PdfPoint(122, 742), font);
            page.AddText("BETA-20", 9, new PdfPoint(222, 760), font);
            page.AddText("N/A", 9, new PdfPoint(222, 742), font);
            page.AddText("Ordinary prose remains together.", 12, new PdfPoint(50, 720), font);
            File.WriteAllBytes(path, document.Build());

            var text = PdfAttachmentText.Extract(path, 4096, out var truncated);
            var expected = "Specification\tALPHA-20\tBETA-20" + Environment.NewLine + "Diameter\t12 +/- 2 mm\tN/A";
            if (truncated || !text.Contains(expected, StringComparison.Ordinal)
                || !text.Contains("Ordinary prose remains together.", StringComparison.Ordinal))
                throw new InvalidOperationException($"Unexpected table layout: {text}");
            var clipped = PdfAttachmentText.Extract(path, 20, out var wasTruncated);
            if (!wasTruncated || clipped != text[..20])
                throw new InvalidOperationException("Column boundaries must respect the character limit.");

            // Preserve the author's column-major reading order for prose.
            document = new PdfDocumentBuilder();
            page = document.AddPage(PageSize.A4);
            font = document.AddStandard14Font(Standard14Font.Helvetica);
            page.AddText("Quarterly report", 11, new PdfPoint(50, 800), font);
            page.AddText("Field notes", 11, new PdfPoint(310, 800), font);
            page.AddText("Page 1", 11, new PdfPoint(490, 800), font);
            page.AddText("The opening paragraph continues", 11, new PdfPoint(50, 760), font);
            page.AddText("on the left before the right column.", 11, new PdfPoint(50, 744), font);
            page.AddText("Here is a separate paragraph", 11, new PdfPoint(310, 760), font);
            page.AddText("in the second column.", 11, new PdfPoint(310, 744), font);
            File.WriteAllBytes(path, document.Build());
            using var original = PdfDocument.Open(path);
            var prose = PdfAttachmentText.Extract(path, 4096, out _);
            if (prose != "第 1 页" + Environment.NewLine + original.GetPage(1).Text.Trim())
                throw new InvalidOperationException($"Two-column prose was reordered: {prose}");
        }
        finally
        {
            File.Delete(path);
            directory.Delete();
        }
    }
}
