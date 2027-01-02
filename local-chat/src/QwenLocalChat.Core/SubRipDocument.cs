using System.Globalization;
using System.Text;
using System.Text.RegularExpressions;

namespace QwenLocalChat.Captions;

public sealed record SubRipCue(int Position, string Number, string Timing, long StartMs, long EndMs, string Original)
{
    internal int Offset { get; init; }
    public bool Overlaps { get; internal set; }

    // WinUI edits use CR. Replace just the characters on each line, keeping even mixed source EOLs.
    internal string Replacement(string text)
    {
        var lines = text.ReplaceLineEndings("\n").Split('\n');
        var i = 0;
        var result = SubRipDocument.BodyLine.Replace(Original, _ =>
        {
            if (i >= lines.Length || !SubRipDocument.IsBodyLine(lines[i])) throw Invalid();
            return lines[i++];
        });
        if (i != lines.Length) throw Invalid();
        return result;
    }

    private InvalidDataException Invalid() => new($"第 {Position} 条须保留原行数，每行有正文且不含时码。 / Cue {Position} needs the same number of nonempty lines and no timecodes.");
}

/// <summary>Only payload spans can change. Numeric labels and even timestamps can repeat.</summary>
public sealed class SubRipDocument
{
    private const string Stamp = @"([0-9]{2,}):([0-5][0-9]):([0-5][0-9]),([0-9]{3})";
    private static readonly Regex Timing = new(@"^\s*" + Stamp + @"[ \t]+-->[ \t]+" + Stamp + @"\s*$",
        RegexOptions.CultureInvariant | RegexOptions.NonBacktracking);
    internal static readonly Regex BodyLine = new(@"[^\r\n]+");
    private static readonly Regex EmbeddedTime = new(@"^\s*[0-9]+:[0-9]+:[0-9]+.*-->", RegexOptions.NonBacktracking);
    private readonly Encoding _encoding;
    private readonly string _source;
    public IReadOnlyList<SubRipCue> Cues { get; }

    private SubRipDocument(Encoding encoding, string source, List<SubRipCue> cues)
    {
        _encoding = encoding;
        _source = source;
        Cues = cues;
    }

    internal static bool IsBodyLine(string line) => !string.IsNullOrWhiteSpace(line) &&
        !line.Contains('\0') && !EmbeddedTime.IsMatch(line) && !line.Contains('\u2028') && !line.Contains('\u2029');

    public static SubRipDocument Parse(byte[] bytes)
    {
        Encoding encoding = bytes.AsSpan().StartsWith(Encoding.Unicode.Preamble) ? new UnicodeEncoding(false,true,true)
            : bytes.AsSpan().StartsWith(Encoding.BigEndianUnicode.Preamble) ? new UnicodeEncoding(true,true,true)
            : new UTF8Encoding(bytes.AsSpan().StartsWith(Encoding.UTF8.Preamble), true);
        string source;
        try { source = encoding.GetString(bytes.AsSpan(encoding.Preamble.Length)); }
        catch (DecoderFallbackException)
        {
            throw new InvalidDataException("请将字幕另存为 UTF-8 或带 BOM 的 UTF-16。 / Save subtitles as UTF-8 or UTF-16 with BOM.");
        }
        var cues = new List<SubRipCue>();
        int cursor = 0, line = 0;
        string Read()
        {
            line++;
            var start = cursor;
            var next = source.AsSpan(start).IndexOfAny('\r','\n');
            if (next < 0) { cursor = source.Length; return source[start..]; }
            cursor += next + 1;
            if (source[cursor-1] == '\r' && cursor < source.Length && source[cursor] == '\n') cursor++;
            return source.Substring(start,next);
        }
        InvalidDataException Bad() => new($"SRT 第 {line} 行附近无效，请检查编号、时码、正文及空行。 / Invalid SRT near line {line}. Check number, times, text and separators.");
        long Milliseconds(Match match, int first)
        {
            int Get(int index) => int.Parse(match.Groups[first + index].Value, CultureInfo.InvariantCulture);
            if (!int.TryParse(match.Groups[first].Value, NumberStyles.None, CultureInfo.InvariantCulture, out var hours))
                throw Bad();
            return hours * 3600000L + Get(1) * 60000 + Get(2) * 1000 + Get(3);
        }
        while (cursor < source.Length)
        {
            var number = Read().Trim();
            if (number.Length == 0) continue;
            if (!number.All(char.IsAsciiDigit) || cursor == source.Length) throw Bad();
            var timing = Read();
            var match = Timing.Match(timing);
            if (!match.Success) throw Bad();
            var start = Milliseconds(match,1);
            var end = Milliseconds(match,5);
            if (start >= end) throw Bad();
            int offset = cursor, last = offset;
            while (cursor < source.Length)
            {
                var index = cursor;
                var text = Read();
                if (string.IsNullOrWhiteSpace(text)) break;
                if (!IsBodyLine(text)) throw Bad();
                last = index + text.Length;
            }
            if (last == offset) throw Bad();
            cues.Add(new(cues.Count + 1, number, timing, start, end, source[offset..last]) { Offset = offset });
        }
        if (cues.Count == 0) throw Bad();

        // Detect nested overlaps even in an unordered file. Never sort the exported track.
        SubRipCue? furthest = null;
        foreach (var cue in cues.OrderBy(c => c.StartMs))
        {
            if (furthest != null && cue.StartMs < furthest.EndMs) cue.Overlaps = furthest.Overlaps = true;
            if (furthest == null || cue.EndMs > furthest.EndMs) furthest = cue;
        }
        return new(encoding,source,cues);
    }

    internal byte[] Export(Func<int,string?> chosen)
    {
        var output = new StringBuilder(_source.Length);
        var at = 0;
        foreach (var cue in Cues)
        {
            if (chosen(cue.Position) is not { } replacement) continue;
            output.Append(_source, at, cue.Offset-at);
            output.Append(cue.Replacement(replacement));
            at = cue.Offset + cue.Original.Length;
        }
        output.Append(_source, at, _source.Length-at);
        return [.._encoding.Preamble, .._encoding.GetBytes(output.ToString())];
    }
}
