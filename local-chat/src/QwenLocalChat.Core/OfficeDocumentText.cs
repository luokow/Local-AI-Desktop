using System.IO.Compression;
using System.Text;
using System.Xml;
using System.Xml.Linq;

namespace QwenLocalChat.Core;

// A location is in the source, never the index of a search result. Identical
// passages on different pages and sheets must remain independently addressable.
public sealed record DocumentPassage(string Location, string Text, int? Page = null, bool IsOcr = false)
{
    // UTF-16 offsets for lossless whole-document assembly of plain text.
    internal int? Offset { get; init; }
    // Only search and correction split a single line, paragraph, row or page.
    internal int? ChunkOffset { get; init; }
    internal bool IsHeading { get; init; }
    internal int? HeadingIndex { get; init; }
    internal int? SlideCount { get; init; }

    public string Render() => $"[{Location}{(IsOcr ? " OCR" : "")}] {Text}";
}

internal sealed class OfficeDocumentText : IDisposable
{
    private const string Word = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
    private const string Sheets = "http://schemas.openxmlformats.org/spreadsheetml/2006/main";
    private const string Slides = "http://schemas.openxmlformats.org/presentationml/2006/main";
    private const string Drawing = "http://schemas.openxmlformats.org/drawingml/2006/main";
    private const string Relationships = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
    private const string Package = "http://schemas.openxmlformats.org/package/2006/relationships";
    private readonly ZipArchive _zip;
    private long _remaining = 32 * 1024 * 1024;

    private OfficeDocumentText(Stream stream) => _zip = new(stream, ZipArchiveMode.Read, leaveOpen: true);
    public void Dispose() => _zip.Dispose();

    public static bool Supports(string path) => Path.GetExtension(path).ToLowerInvariant() is ".docx" or ".xlsx" or ".pptx";

    public static IEnumerable<DocumentPassage> Read(Stream stream, string extension)
    {
        using var source = new OfficeDocumentText(stream);
        if (source._zip.Entries.Count > 4096) throw new InvalidDataException();
        var parts = extension switch
        {
            ".docx" => source.Paragraphs(),
            ".xlsx" => source.Rows(),
            ".pptx" => source.SlideText(),
            _ => throw new InvalidDataException()
        };
        foreach (var part in parts) yield return part;
    }

    // Only named package parts enter the parser. No disk extraction, URI
    // resolution, drawing/embedding activation, macros or formula evaluation.
    private XElement Part(string name)
    {
        var entry = _zip.GetEntry(name) ?? throw new InvalidDataException();
        if (entry.Length is <= 0 or > 12 * 1024 * 1024 || (_remaining -= entry.Length) < 0)
            throw new InvalidDataException();
        using var input = entry.Open();
        using var reader = XmlReader.Create(input, new XmlReaderSettings
        {
            DtdProcessing = DtdProcessing.Prohibit, XmlResolver = null,
            MaxCharactersInDocument = entry.Length, IgnoreComments = true
        });
        return XElement.Load(reader, LoadOptions.PreserveWhitespace);
    }

    internal static string ChapterLabel(string value)
        => AnswerSource.Excerpt(value.Trim().ReplaceLineEndings(" "), 64) + " · ";

    private IEnumerable<DocumentPassage> Paragraphs()
    {
        XNamespace w = Word;
        var body = Part("word/document.xml").Element(w + "body") ?? throw new InvalidDataException();
        var i = 0;
        string chapter = "";
        foreach (var para in body.Descendants(w + "p"))
        {
            ++i;
            var text = new StringBuilder();
            foreach (var node in para.Descendants().Where(e => e.Name.Namespace == w &&
                e.Name.LocalName is "t" or "tab" or "br" or "cr"))
            {
                if (node.Ancestors(w + "p").First() != para || node.Ancestors(w + "del").Any()
                    || node.Ancestors(w + "moveFrom").Any()) continue;
                text.Append(node.Name.LocalName switch { "tab" => "\t", "br" or "cr" => "\n", _ => node.Value });
            }
            var value = text.ToString();
            if (string.IsNullOrWhiteSpace(value)) continue;
            var props = para.Element(w + "pPr");
            var style = props?.Element(w + "pStyle")?.Attribute(w + "val")?.Value ?? "";
            var heading = style.StartsWith("Heading",StringComparison.OrdinalIgnoreCase) || style.StartsWith("标题",StringComparison.Ordinal)
                || props?.Element(w + "outlineLvl") != null;
            if (heading) chapter = ChapterLabel(value);
            yield return new($"{chapter}¶{i}",value) { IsHeading = heading };
        }
    }

    private Dictionary<string,XElement> Links(string name)
        => Part(name).Elements(XName.Get("Relationship", Package))
            .Where(x => (string?)x.Attribute("TargetMode") is null or "Internal")
            .ToDictionary(x => (string?)x.Attribute("Id") ?? throw new InvalidDataException());

    private static string Target(XElement link, string kind, string prefix)
    {
        if ((string?)link.Attribute("Type") != Relationships + "/" + kind) throw new InvalidDataException();
        var target = (string?)link.Attribute("Target") ?? throw new InvalidDataException();
        string name = target.StartsWith('/') ? target[1..] : prefix.Split('/')[0] + "/" + target;
        if (!name.StartsWith(prefix,StringComparison.Ordinal) || name.Contains("..") || name.Contains('\\')
            || name.Contains(':') || !name.EndsWith(".xml",StringComparison.Ordinal)
            || name[prefix.Length..].Contains('/')) throw new InvalidDataException();
        return name;
    }

    private static XElement LinkFor(Dictionary<string,XElement> links, XElement item)
        => links.TryGetValue((string?)item.Attribute(XName.Get("id",Relationships)) ?? "", out var link)
            ? link : throw new InvalidDataException();

    private IEnumerable<DocumentPassage> Rows()
    {
        XNamespace s = Sheets;
        var book = Part("xl/workbook.xml").Element(s + "sheets") ?? throw new InvalidDataException();
        var links = Links("xl/_rels/workbook.xml.rels");
        string StringValue(XElement? root) => root == null ? "" :
            string.Concat(root.Descendants(s+"t").Where(t => t.Parent?.Name != s+"rPh").Select(t=>t.Value));
        var table = links.Values.SingleOrDefault(e => (string?)e.Attribute("Type") == Relationships + "/sharedStrings");
        string[] shared = table == null ? [] : Part(Target(table,"sharedStrings","xl/"))
            .Elements(s+"si").Select(StringValue).ToArray();
        foreach (var sheet in book.Elements(s + "sheet"))
        {
            var title = (string?)sheet.Attribute("name") ?? throw new InvalidDataException();
            if (title.Length > 64) throw new InvalidDataException();
            var data = Part(Target(LinkFor(links,sheet),"worksheet","xl/worksheets/"))
                .Element(s+"sheetData") ?? throw new InvalidDataException();
            int rowNumber = 0;
            foreach (var row in data.Elements(s+"row"))
            {
                rowNumber = (int?)row.Attribute("r") ?? rowNumber + 1;
                var cells = new StringBuilder();
                int column = 0;
                foreach (var cell in row.Elements(s+"c"))
                {
                    var reference = (string?)cell.Attribute("r") ?? $"#{column+1}";
                    ++column;
                    var value = cell.Element(s+"v")?.Value ?? "";
                    value = (string?)cell.Attribute("t") switch
                    {
                        "s" => int.TryParse(value, out var n) && n >= 0 && n < shared.Length
                            ? shared[n] : throw new InvalidDataException(),
                        "inlineStr" => StringValue(cell.Element(s+"is")),
                        "b" => value == "1" ? "TRUE" : "FALSE",
                        _ => value
                    };
                    if (string.IsNullOrWhiteSpace(value)) continue;
                    if (cells.Length > 0) cells.Append('\t');
                    if (cells.Length + reference.Length + value.Length > 1_200_000) throw new InvalidDataException();
                    cells.Append(reference).Append('=').Append(value);
                }
                if (cells.Length > 0) yield return new($"{title} · R{rowNumber}",cells.ToString());
            }
        }
    }

    private IEnumerable<DocumentPassage> SlideText()
    {
        XNamespace p = Slides, a = Drawing;
        var list = Part("ppt/presentation.xml").Element(p+"sldIdLst") ?? throw new InvalidDataException();
        var links = Links("ppt/_rels/presentation.xml.rels");
        var slideCount = list.Elements(p+"sldId").Count();
        var page = 0;
        foreach (var item in list.Elements(p+"sldId"))
        {
            ++page;
            var slide = Part(Target(LinkFor(links,item),"slide","ppt/slides/"));
            var index = 0;
            foreach (var para in slide.Descendants(a+"p"))
            {
                ++index;
                var text = string.Concat(para.Descendants().Where(e => e.Name == a+"t" || e.Name == a+"br")
                    .Select(e => e.Name == a+"br" ? "\n" : e.Value));
                if (!string.IsNullOrWhiteSpace(text)) yield return new($"P{page} · ¶{index}",text,page) { SlideCount = slideCount };
            }
        }
    }
}
