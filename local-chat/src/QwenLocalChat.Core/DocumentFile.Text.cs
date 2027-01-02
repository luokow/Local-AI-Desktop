using Markdig;
using Markdig.Syntax;
using Markdig.Syntax.Inlines;
using System.Text;
using System.Xml;

namespace QwenLocalChat.Core;

internal sealed partial class DocumentFile
{
    private static readonly MarkdownPipeline MarkdownSpans = new MarkdownPipelineBuilder()
        .UsePreciseSourceLocation().UsePipeTables().UseYamlFrontMatter().UseMathematics().UseAutoLinks().Build();

    private void Plain(byte[] data, bool markdown, bool legacyMarkdown)
    {
        if (data.Length > 2 * 1024 * 1024) throw new InvalidDataException();
        Encoding[] marked = [new UTF32Encoding(false,true,true), new UTF32Encoding(true,true,true),
            new UnicodeEncoding(false,true,true), new UnicodeEncoding(true,true,true), new UTF8Encoding(true,true)];
        var encoding = marked.FirstOrDefault(e => data.AsSpan().StartsWith(e.Preamble)) ?? new UTF8Encoding(false,true);
        var text = encoding.GetString(data, encoding.Preamble.Length, data.Length-encoding.Preamble.Length);
        try { XmlConvert.VerifyXmlChars(text); }
        catch (XmlException) { throw new InvalidDataException(); }
        // Literal spans include pipe-table padding and a leading escape in the source.
        // Intersect their raw offsets with the locks for the entire line: a single \V[7]
        // can be split into several literal nodes. Link destinations are not part of the editable text.
        var slots = new List<(int Start, int End)>();
        var references = new List<(int Start, int Insert, string Key)>();
        char[]? controlScan = null;
        if (markdown)
        {
            var tree = Markdown.Parse(text, MarkdownSpans);
            // In [name][] and [name], editing the caption also changes the lookup key.
            // Keep the original key explicit only when that caption is actually changed.
            foreach (var link in tree.Descendants<LinkInline>().OrderBy(l => l.Span.Start))
            {
                // Ignore only the opening bracket of an actual caption during the
                // control scan. Its variables and escapes still occupy their original offsets.
                int opening = link.Span.Start + (link.IsImage ? 1 : 0);
                if (!legacyMarkdown && !link.IsAutoLink && (uint)opening < text.Length && text[opening] == '[')
                    (controlScan ??= text.ToCharArray())[opening] = ' ';
                if (link.Reference == null || link.Label == null) continue;
                if (!link.IsShortcut && !text.AsSpan(link.Span.Start, link.Span.Length).EndsWith("][]")) continue;
                // Markdig removes escapes from the lookup key, including literal brackets.
                var key = link.Label.Replace(@"\", @"\\").Replace("[", @"\[").Replace("]", @"\]");
                references.Add(link.IsShortcut ? (link.Span.Start, link.Span.End + 1, $"[{key}]")
                                               : (link.Span.Start, link.Span.End, key));
            }
            foreach (var literal in tree.Descendants<LiteralInline>().OrderBy(l => l.Span.Start))
            {
                if (literal.Parent is LinkInline { IsAutoLink: true }) continue;
                var span = literal.Span;
                if (span.Start < 0 || span.End >= text.Length || span.End < span.Start ||
                    slots.Count > 0 && slots[^1].End > span.Start) throw new InvalidDataException();
                var raw = text.AsSpan(span.Start, span.Length).Trim();
                if (literal.IsFirstCharacterEscaped && raw.StartsWith("\\")) raw = raw[1..];
                if (!raw.SequenceEqual(literal.Content.ToString().AsSpan().Trim())) throw new InvalidDataException();
                slots.Add((span.Start, span.End+1));
            }
        }
        int i = 0, line = 0, cursor = 0;
        while (i < text.Length)
        {
            var end = text.IndexOfAny(['\r','\n'], i);
            if (end < 0) end = text.Length;
            line++;
            if (!markdown) Add(text[i..end], [(0, end-i)], line, i);
            else
            {
                var runs = new List<(int, int)>();
                while (cursor < slots.Count && slots[cursor].Start < end)
                {
                    var slot = slots[cursor++];
                    if (slot.Start < i || slot.End > end) throw new InvalidDataException();
                    runs.Add((slot.Start-i, slot.End-i));
                }
                if (runs.Count > 0) Add(text[i..end], runs, line, i, legacyMarkdown: legacyMarkdown,
                    controlScan: controlScan == null ? null : new string(controlScan, i, end - i));
            }
            i = end + 1;
            if (i < text.Length && text[end] == '\r' && text[i] == '\n') i++;
        }
        if (cursor != slots.Count) throw new InvalidDataException();
        _render = (stream, replacement) =>
        {
            string Format(int i)
            {
                var result = replacement(i);
                if (!markdown || result == _parts[i].Source) return result;
                var safe = new StringBuilder();
                int cursor = 0;
                void EscapeTo(int end)
                {
                    while (cursor < end)
                    {
                        char ch = result[cursor++];
                        if (@"\*_~^$`[]()<>|#!&".Contains(ch)) safe.Append('\\');
                        safe.Append(ch);
                    }
                }
                // Accepted legacy controls were checked against the source.
                // Escaping them would change the raw spelling of %1$d or @@hero_name@@.
                foreach (var token in Protected.EnumerateMatches(result))
                {
                    EscapeTo(token.Index);
                    safe.Append(result, token.Index, token.Length);
                    cursor += token.Length;
                }
                EscapeTo(result.Length);
                return safe.ToString();
            }
            // Insertions belong to this export only, never to the saved fragment layout.
            var edits = _edits;
            if (references.Count != 0)
            {
                edits = [.. _edits];
                int next = 0;
                foreach (var edit in _edits)
                {
                    while (next < references.Count && references[next].Insert <= edit.Offset) next++;
                    if (next == references.Count) break;
                    var reference = references[next];
                    if (edit.Offset < reference.Start || replacement(edit.Index) == _parts[edit.Index].Source) continue;
                    edits.Add(new(reference.Insert, 0, _parts.Count + next));
                    next++;
                }
                edits.Sort((a, b) => a.Offset != b.Offset ? a.Offset.CompareTo(b.Offset) : a.Length.CompareTo(b.Length));
            }
            using var writer = new StreamWriter(stream, encoding, leaveOpen: true);
            writer.Write(Apply(text, 0, edits, i => i < _parts.Count ? Format(i) : references[i - _parts.Count].Key));
        };
    }
}
