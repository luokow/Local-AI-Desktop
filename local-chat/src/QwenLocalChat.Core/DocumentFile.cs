using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Xml;

namespace QwenLocalChat.Core;

// Offsets belong to the immutable snapshot, never to a phrase or to a previous translation.
internal sealed partial class DocumentFile
{
    internal const int PartLimit = 5000;
    private readonly List<DocumentPart> _parts = [];
    private readonly List<SpanEdit> _edits = [];
    private readonly Dictionary<int, string> _fixedPrefixes = [];
    private bool LegacyLayout { get; init; }
    private sealed record SpanEdit(int Offset, int Length, int Index);
    public IReadOnlyList<DocumentPart> Parts => _parts;
    public string Layout { get; private set; } = "";
    private Action<Stream, Func<int,string>> _render = null!;
    public void Render(Stream stream, Func<int,string> text) => _render(stream, text);

    internal static DocumentFile Parse(string name, byte[] data, string? savedLayout = null)
    {
        var result = new DocumentFile { LegacyLayout = savedLayout != null };
        var extension = Path.GetExtension(name).ToLowerInvariant();
        try
        {
            if (extension == ".docx") result.Word(data);
            else if (extension is ".txt" or ".md" or ".markdown")
                result.Plain(data, extension != ".txt", legacyMarkdown: result.LegacyLayout && extension != ".txt");
            else throw new InvalidDataException();
        }
        catch (InvalidDataException) when (result.LegacyLayout && result._parts.Count == PartLimit)
        {
            // A file with many indexed variables can fit only in the newer layout.
            return Parse(name, data);
        }
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        foreach (var span in result._edits)
        {
            var part = result._parts[span.Index];
            hash.AppendData(Encoding.UTF8.GetBytes(FormattableString.Invariant(
                $"{part.Paragraph}/{part.Table}/{part.Row}/{part.Cell}/{span.Offset}/{span.Length}/{part.Source}\n")));
        }
        result.Layout = Convert.ToHexString(hash.GetHashAndReset());
        // Saved edits address a fixed list of fragments. Check its old layout
        // first, even if adding link captions would exceed the import limit.
        if (result.LegacyLayout && result.Layout != savedLayout) return Parse(name, data);
        if (result._parts.Count == 0) throw new InvalidDataException();
        return result;
    }

    // Exclude formatting/control runs, even if a Word author split one across two styles.
    private static readonly Regex LegacyProtected = new(
        @"\\+(?:[A-Za-z]+(?:\[[^\]\r\n]*\])?|.)?|@@[A-Za-z0-9_]+@@|\$?\{\{?[^{}\r\n]*\}\}?|%(?:%|\d+\$?[A-Za-z]?|[-+.0-9]*[a-zA-Z])|<[^<>\r\n]+>|\[[^\]\r\n]+\]|https?://[^\s<>]+|[\p{Cc}\p{Zl}\p{Zp}]",
        RegexOptions.CultureInvariant | RegexOptions.NonBacktracking, TimeSpan.FromSeconds(1));

    // A positional format such as %1$02d must include its flags, width,
    // precision and type. Keep the shorter pattern for existing offsets only.
    private static readonly Regex Indexed = new(
        @"%\d+\$[-#+ 0,(<']*\d*(?:\.\d+)?(?:[tT][a-zA-Z]|(?:hh|ll|[hljz])[diouxXn]|L[aAeEfFgG]|[a-zA-Z])",
        LegacyProtected.Options, LegacyProtected.MatchTimeout);
    private static readonly Regex Protected = new(
        Indexed + "|" + LegacyProtected, LegacyProtected.Options, LegacyProtected.MatchTimeout);

    public bool Accepts(int index, string value) =>
        value == Parts[index].Source || ((!_fixedPrefixes.TryGetValue(index, out var prefix)
            || value.StartsWith(prefix, StringComparison.Ordinal)) && Valid(value, Parts[index].Source));

    public static bool Valid(string value, string source = "")
    {
        if (value.Length is 0 or > 16000 || value != value.Trim()) return false;
        // Earlier Markdown jobs kept variables inside editable captions.
        // Keep their exact spelling, multiplicity and order on reacceptance.
        if (!Protected.Matches(source).Select(m => m.Value)
                .SequenceEqual(Protected.Matches(value).Select(m => m.Value), StringComparer.Ordinal)) return false;
        try { XmlConvert.VerifyXmlChars(value); return true; }
        catch (XmlException) { return false; }
    }

    private void Add(string context, IEnumerable<(int Start, int End)> slots, int paragraph, int offset = 0,
        int table = 0, int row = 0, int cell = 0, string? controlScan = null, bool legacyMarkdown = false)
    {
        var blocks = (LegacyLayout ? LegacyProtected : Protected).Matches(controlScan ?? context);
        var formats = LegacyLayout && context.Contains('$') ? Indexed.Matches(context) : null;
        int b = 0, format = 0;
        foreach (var (start, end) in slots)
        {
            var at = start;
            while (b < blocks.Count && blocks[b].Index < end)
            {
                var block = blocks[b];
                var following = block.Index + block.Length;
                // Keep the original fragment boundaries when opening a saved Markdown job.
                if (legacyMarkdown && context[block.Index] == '['
                    && following < context.Length && context[following] is '(' or '[')
                {
                    b++;
                    continue;
                }
                if (block.Index > at) Piece(at, block.Index);
                at = Math.Max(at, block.Index + block.Length);
                if (at > end) break;
                b++;
            }
            if (at < end) Piece(at, end);
        }

        void Piece(int start, int end)
        {
            while (start < end && char.IsWhiteSpace(context[start])) start++;
            while (end > start && char.IsWhiteSpace(context[end-1])) end--;
            if (end <= start) return;
            var source = context[start..end];
            if (!source.EnumerateRunes().Any(Rune.IsLetter)) return;
            if (source.Length > 16000 || _parts.Count >= PartLimit) throw new InvalidDataException();
            // The prior writer sometimes left "02d" at the beginning of
            // the next editable piece, possibly across multiple Word runs.
            if (formats != null)
            {
                while (format < formats.Count && formats[format].Index + formats[format].Length <= start) format++;
                if (format < formats.Count && formats[format].Index < start)
                    _fixedPrefixes[_parts.Count] = context[start..Math.Min(end, formats[format].Index + formats[format].Length)];
            }
            _edits.Add(new(start + offset, source.Length, _parts.Count));
            _parts.Add(new(source, context, paragraph, table, row, cell));
        }
    }

    private static string Apply(string original, int offset, List<SpanEdit> edits, Func<int,string> text)
    {
        var output = new StringBuilder();
        int cursor = 0;
        foreach (var edit in edits)
        {
            int start = edit.Offset - offset;
            output.Append(original, cursor, start - cursor).Append(text(edit.Index));
            cursor = start + edit.Length;
        }
        return output.Append(original, cursor, original.Length - cursor).ToString();
    }
}
