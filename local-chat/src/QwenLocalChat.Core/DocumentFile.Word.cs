using System.IO.Compression;
using System.Text;
using System.Xml;
using System.Xml.Linq;

namespace QwenLocalChat.Core;

internal sealed partial class DocumentFile
{
    private static readonly XNamespace W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
    private const string Main = "word/document.xml";
    private static readonly string[] UnsafeNames = ["macroenabled", "vbaproject", "vbadata", "activex",
        "oleobject", "embeddings/", "afchunk", "altchunk", "attachedtemplate", "digitalsignature", "_xmlsignatures"];

    private static void CheckName(string value)
    {
        if (UnsafeNames.Any(n => value.Contains(n, StringComparison.OrdinalIgnoreCase))) throw new InvalidDataException();
    }

    private static XDocument ReadXml(ZipArchiveEntry entry)
    {
        using var input = entry.Open();
        using var reader = XmlReader.Create(input, new XmlReaderSettings
        {
            DtdProcessing = DtdProcessing.Prohibit, XmlResolver = null, MaxCharactersInDocument = 8 * 1024 * 1024
        });
        var doc = XDocument.Load(reader, LoadOptions.PreserveWhitespace);
        if (doc.Root == null || doc.Descendants().Take(200001).Count() > 200000) throw new InvalidDataException();
        foreach (var element in doc.Descendants())
        {
            if (element.Ancestors().Take(100).Count() >= 100) throw new InvalidDataException();
            if (element.Name.LocalName is "altChunk" or "object" or "OLEObject" or "control" or "subDoc"
                or "attachedTemplate" or "instrText" or "fldSimple" or "fldChar" or "documentProtection" or "writeProtection")
                throw new InvalidDataException();
        }
        return doc;
    }

    internal static void CheckOfficeSnapshot(byte[] bytes)
    {
        using var zip = new ZipArchive(new MemoryStream(bytes,writable:false),ZipArchiveMode.Read);
        _ = Inspect(zip,requireWord:false);
    }

    private static XDocument? Inspect(ZipArchive zip, bool requireWord)
    {
        var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        long total = 0;
        bool type = false, root = false;
        XDocument? document = null;
        if (zip.Entries.Count > 1024) throw new InvalidDataException();
        foreach (var entry in zip.Entries)
        {
            var name = entry.FullName;
            if (entry.IsEncrypted || !names.Add(name) || name.Length > 512 || name.IndexOfAny(['\\',':','%','\0']) >= 0 ||
                name.TrimEnd('/').Split('/').Any(s => s is "" or "." or ".." || s.EndsWith('.') || s.EndsWith(' ')) ||
                entry.Length > 16 * 1024 * 1024 || (total += entry.Length) > 48 * 1024 * 1024)
                throw new InvalidDataException();
            CheckName(name);
            if (name.EndsWith('/') && entry.Length == 0) continue;
            var ext = Path.GetExtension(name).ToLowerInvariant();
            if (ext is not (".xml" or ".rels"))
            {
                if (ext is not (".png" or ".jpg" or ".jpeg" or ".gif" or ".bmp" or ".tif" or ".tiff" or ".emf" or ".wmf"))
                    throw new InvalidDataException();
                continue;
            }
            var xml = ReadXml(entry);
            if (name == Main) document = xml;
            if (name == "[Content_Types].xml")
            {
                foreach (var item in xml.Root!.Elements())
                {
                    var content = (string?)item.Attribute("ContentType") ?? throw new InvalidDataException();
                    CheckName(content);
                    if ((string?)item.Attribute("PartName") == "/" + Main)
                    {
                        if (type || content != "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml")
                            throw new InvalidDataException();
                        type = true;
                    }
                }
            }
            if (ext != ".rels") continue;
            XNamespace rel = "http://schemas.openxmlformats.org/package/2006/relationships";
            if (xml.Root!.Name != rel + "Relationships") throw new InvalidDataException();
            foreach (var item in xml.Root.Elements())
            {
                var target = (string?)item.Attribute("Target") ?? throw new InvalidDataException();
                var kind = (string?)item.Attribute("Type") ?? throw new InvalidDataException();
                if (item.Name != rel + "Relationship" || (string?)item.Attribute("TargetMode") is not (null or "Internal")
                    || target.Trim() != target || target.Length == 0 || target.StartsWith("//")
                    || target.IndexOfAny(['\\',':','%']) >= 0) throw new InvalidDataException();
                CheckName(kind);
                CheckName(target);
                if (requireWord && name == "_rels/.rels" && kind.EndsWith("/officeDocument", StringComparison.Ordinal))
                {
                    if (root || target.TrimStart('/') != Main) throw new InvalidDataException();
                    root = true;
                }
            }
        }
        if (!requireWord) return null;
        if (!root || !type || document?.Root?.Name != W + "document" || document.Root.Elements(W+"body").Count() != 1)
            throw new InvalidDataException();
        return document;
    }

    private void Word(byte[] data)
    {
        using var original = new ZipArchive(new MemoryStream(data), ZipArchiveMode.Read);
        var doc = Inspect(original,requireWord:true)!;
        var body = doc.Root!.Element(W + "body")!;
        var tables = body.Descendants(W+"tbl").Select((t,i) => (t,i)).ToDictionary(x => x.t,x => x.i+1);
        var patches = new List<(XElement Element, string Original, int Start, List<SpanEdit> Edits)>();
        int paragraph = 0, seen = 0;
        foreach (var p in body.Descendants(W+"p"))
        {
            paragraph++;
            if (p.Ancestors(W+"p").Any() || p.Ancestors(W+"sdt").Any() || p.Descendants(W+"sdt").Any() ||
                p.Descendants(W+"delText").Any() || p.Descendants(W+"ins").Any()) throw new InvalidDataException();
            var table = p.Ancestors(W+"tbl").FirstOrDefault();
            var row = p.Ancestors(W+"tr").FirstOrDefault();
            var cell = p.Ancestors(W+"tc").FirstOrDefault();
            var buffer = new StringBuilder();
            var slots = new List<(XElement Element, int Start, int End)>();
            foreach (var element in p.Descendants())
            {
                if (element.Name == W+"t")
                {
                    if (element.HasElements || element.Parent?.Name != W+"r") throw new InvalidDataException();
                    seen++;
                    var start = buffer.Length;
                    buffer.Append(element.Value);
                    slots.Add((element, start, buffer.Length));
                }
                else if (element.Name == W+"tab") buffer.Append('\t');
                else if (element.Name == W+"br" || element.Name == W+"cr") buffer.Append('\n');
            }
            int cursor = _edits.Count;
            Add(buffer.ToString(), slots.Select(x => (x.Start, x.End)), paragraph, table: table == null ? 0 : tables[table],
                row: row?.ElementsBeforeSelf(W+"tr").Count()+1 ?? 0, cell: cell?.ElementsBeforeSelf(W+"tc").Count()+1 ?? 0);
            foreach (var slot in slots)
            {
                int first = cursor;
                while (cursor < _edits.Count && _edits[cursor].Offset < slot.End) cursor++;
                if (cursor > first) patches.Add((slot.Element, slot.Element.Value, slot.Start, _edits.GetRange(first, cursor-first)));
            }
        }
        if (seen != body.Descendants(W+"t").Count()) throw new InvalidDataException();

        _render = (stream, text) =>
        {
            foreach (var patch in patches)
                patch.Element.Value = Apply(patch.Original, patch.Start, patch.Edits, text);
            using var source = new ZipArchive(new MemoryStream(data), ZipArchiveMode.Read);
            using var output = new ZipArchive(stream, ZipArchiveMode.Create, leaveOpen: true);
            foreach (var entry in source.Entries)
            {
                using var part = output.CreateEntry(entry.FullName).Open();
                if (entry.FullName == Main) doc.Save(part, SaveOptions.DisableFormatting);
                else
                {
                    using var input = entry.Open();
                    input.CopyTo(part);
                }
            }
        };
    }
}
