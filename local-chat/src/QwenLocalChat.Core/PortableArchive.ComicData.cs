using System.Buffers.Binary;
using System.Globalization;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

public sealed partial class PortableArchive
{
    // Pillow's default decompression warning threshold in the local review tool.
    private const long MaxComicPixels = 89_478_485;
    private static readonly string[] ReviewFields = ["version", "overrides", "baseline", "reading_order", "published",
        "published_areas", "backup_hashes", "manual_regions", "initial_context", "initial_matches", "last_proof", "characters",
        "automatic_text", "published_ink"];
    private static readonly Regex PrivateComicText = new(
        @"(?:[a-z]:[\\/]|\\\\[^\\\s]+\\|file:/|/(?:home|Users|mnt|private|var|tmp|root|Volumes)/|(?<![a-z0-9])(?:bearer\s+|(?:api[_-]?key|token|password|secret|authorization)\s*['""]?\s*[:=]|(?:sk-|gh[pousr]_|github_pat_|AKIA)[\w\-]{6,}))",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant, TimeSpan.FromMilliseconds(150));

    private static bool ComicLiteral(string? value, bool blank = false) => value is { Length: <= 16384 }
        && (blank || !string.IsNullOrWhiteSpace(value)) && value.All(c => !char.IsControl(c) || c is '\n' or '\t' or '\r')
        && !PrivateComicText.IsMatch(value);
    private static bool ComicId(string? id) => id is { Length: 32 } && id.All(char.IsAsciiHexDigitLower);
    private static bool ExactFields(JsonObject obj, params string[] fields) => obj.All(p => fields.Contains(p.Key));
    private static JsonObject ObjectOf(JsonNode? node) => node as JsonObject ?? throw new InvalidDataException();

    // Match image_text_review.read_blocks. Only the last OCR pass and its numbered
    // text/rectangles cross the boundary. Never store OCR headers, paths or commands.
    private static ComicBlock[] ComicBlocks(string work, ArchiveAsset page, Dictionary<string, string?> checks, CancellationToken stop)
    {
        var stem = Path.GetFileNameWithoutExtension(page.Name);
        var emptyPass = false;
        foreach (var dir in new[] { "ocr_sidecars", "ocr_dump", "typeset_in", "ocr_retry_in" })
        {
            var path = Plain(Path.Combine(work, dir, stem + "_translations.txt"));
            checks[path] = null;
            if (!File.Exists(path)) continue;
            if (dir == "ocr_retry_in")
            {
                var retry = Plain(Path.Combine(work, dir, page.Name));
                checks[retry] = File.Exists(retry) ? VerifyComicFile(retry, stop) : null;
                if (checks[retry] != null && checks[retry] != page.Sha256) continue;
            }
            var lines = ComicText(path, checks).ReplaceLineEndings("\n").Split('\n');
            var start = Array.FindLastIndex(lines, l => l.StartsWith('[') && l.TrimEnd().EndsWith(']')) + 1;
            var blocks = new List<ComicBlock>();
            int? number = null;
            var content = new List<string>();
            var coords = new List<(int X, int Y)>();
            bool text = false, trans = false;
            void Finish()
            {
                if (number == null) return;
                Require(text && trans && coords.Count >= 2);
                Require(blocks.Count < 30000);
                blocks.Add(new(number.Value, string.Join('\n', content).Trim(),
                    [coords.Min(p => p.X), coords.Min(p => p.Y), coords.Max(p => p.X), coords.Max(p => p.Y)]));
                content.Clear();
                coords.Clear();
                text = trans = false;
            }
            foreach (var line in lines.Skip(start))
            {
                if (line.StartsWith("--", StringComparison.Ordinal) && line.TrimEnd().EndsWith("--", StringComparison.Ordinal))
                {
                    Finish();
                    Require(line.TrimEnd().Length > 4);
                    number = int.Parse(line.TrimEnd()[2..^2].Trim(), NumberStyles.None, CultureInfo.InvariantCulture);
                }
                else if (line.StartsWith("trans:", StringComparison.Ordinal)) trans = true;
                else if (text && !trans) content.Add(line);
                else if (line.StartsWith("text:", StringComparison.Ordinal))
                {
                    Require(!text && !trans && number != null);
                    text = true;
                    content.Add(line[5..]);
                }
                else if (line.StartsWith("coords:", StringComparison.Ordinal))
                {
                    var raw = line[7..].Trim();
                    Require(raw.StartsWith('[') && raw.EndsWith(']') && raw.Length <= 16384);
                    var values = Regex.Replace(raw[1..^1], @"np\.(?:int|float)\d+\(([^)]+)\)", "$1",
                        RegexOptions.NonBacktracking).Split(',', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries)
                        .Select(v => checked((int)double.Parse(v, NumberStyles.Float, CultureInfo.InvariantCulture))).ToArray();
                    Require(values.Length == 4 || values.Length >= 8 && values.Length % 2 == 0);
                    for (var i = 0; i < values.Length; i += 2) coords.Add((values[i], values[i + 1]));
                }
            }
            Finish();
            if (blocks.Count > 0) return blocks.ToArray();
            Require(start > 0 && lines[start - 1].TrimEnd() == "[" + page.Name + "]"
                && lines.Skip(start).All(string.IsNullOrWhiteSpace));
            emptyPass = true;
        }
        // An actual empty pass and an empty saved reading order can identify a page
        // without bubbles. A missing sidecar, or unlocated OCR text, cannot.
        foreach (var dir in new[] { "ocr_sidecars", "ocr_dump", "typeset_in" })
        {
            var ocr = Plain(Path.Combine(work, dir, stem + "_ocr.json"));
            checks[ocr] = null;
            if (!File.Exists(ocr)) continue;
            var marker = JsonNode.Parse(ComicText(ocr, checks), documentOptions: new() { AllowDuplicateProperties = false }) as JsonArray;
            if (marker is { Count: 0 }) continue;
            Require(marker is { Count: 1 } && marker[0] is JsonObject row && row["skip"]?.GetValue<bool>() == true
                && ExactFields(row, "skip", "state", "sha256") && Value(row, "state") == "skip-no-regions"
                && Value(row, "sha256") == page.Sha256);
            emptyPass = true;
        }
        Require(emptyPass);
        return [];
    }

    private static string Sidecar(IEnumerable<ComicBlock> blocks)
    {
        var text = new StringBuilder();
        foreach (var b in blocks)
            text.Append("-- ").Append(b.Number).Append(" --\ntext: ").Append(b.Source)
                .Append("\ntrans: \ncoords: [").AppendJoin(',', b.Box).Append("]\n");
        return text.ToString();
    }

    // The review tool uses translation_memory.fingerprint (UTF-8, sorted keys,
    // spaces after separators). Keep the original IDs, including non-ASCII dialogue.
    private static string PositionId(JsonNode position)
    {
        static string EncodeValue(JsonNode? node) => node switch
        {
            JsonObject obj => "{" + string.Join(", ", obj.OrderBy(p => p.Key, StringComparer.Ordinal)
                .Select(p => "\"" + p.Key + "\": " + EncodeValue(p.Value))) + "}",
            JsonArray array => "[" + string.Join(", ", array.Select(EncodeValue)) + "]",
            JsonValue v when v.GetValueKind() == JsonValueKind.String => "\"" + v.GetValue<string>()
                .Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\n", "\\n").Replace("\r", "\\r").Replace("\t", "\\t") + "\"",
            JsonValue v => v.ToJsonString(),
            _ => throw new InvalidDataException()
        };
        return Digest(ComicUtf8.GetBytes(EncodeValue(position)));
    }

    private static bool Box(int[]? b, ComicPage p) => b is { Length: 4 } && b[0] >= 0 && b[1] >= 0
        && b[0] < b[2] && b[1] < b[3] && b[2] <= p.Width && b[3] <= p.Height;
    private static int[] Coordinates(JsonNode? node, ComicPage page)
    {
        Require(node is JsonArray { Count: 4 });
        var box = node.Deserialize<int[]>()!;
        Require(Box(box, page));
        return box;
    }

    private static void CheckLayout(JsonNode? layout)
    {
        if (layout == null) return;
        var obj = ObjectOf(layout);
        Require(ExactFields(obj, "font", "size", "ink", "outline", "direction", "align", "mask")
            && Value(obj, "font") is "yahei" or "song" or "hei" or "kai"
            && Value(obj, "direction") is "auto" or "horizontal" or "vertical"
            && Value(obj, "align") is "left" or "center" or "right"
            && Value(obj, "mask") is "auto" or "light" or "dark" or "box"
            && obj["size"]?.GetValue<int>() is 0 or >= 8 and <= 256);
        foreach (var c in new[] { Value(obj, "ink"), Value(obj, "outline") })
            Require(c == "auto" || c is { Length: 7 } && c[0] == '#' && c.Skip(1).All(char.IsAsciiHexDigit));
        Require(Value(obj, "ink") == "auto" || Value(obj, "ink") != Value(obj, "outline"));
    }

    private static void CheckEdit(JsonObject edit, JsonObject location)
    {
        Require(ExactFields(edit, "source", "translation", "locked", "evidence", "note", "previous", "keep",
                "remember", "edited", "decision", "style", "style_only", "pinned", "inherited_from", "character_id", "example_origin")
            && JsonNode.DeepEquals(edit["evidence"], location) && Value(edit,"source") == Value(location,"source")
            && ComicLiteral(Value(edit, "translation")) && ComicLiteral(Value(edit, "note"), true)
            && ComicLiteral(Value(edit, "previous"), true) && ComicId(Value(edit, "decision"))
            && DateTime.TryParseExact(Value(edit, "edited"), "yyyy-MM-dd'T'HH:mm:ss", CultureInfo.InvariantCulture,
                DateTimeStyles.None, out _)
            && (edit["inherited_from"] == null || IsDigest(Value(edit, "inherited_from")))
            && (edit["character_id"] == null || ComicId(Value(edit, "character_id"))));
        foreach (var key in new[] { "locked", "keep", "remember", "style_only", "pinned" })
            if (edit.ContainsKey(key) || key is "locked" or "keep" or "remember")
                Require(edit[key]?.GetValueKind() is JsonValueKind.True or JsonValueKind.False);
        CheckLayout(edit["style"]);
        if (edit["example_origin"] is { } origin) CheckExampleOrigin(ObjectOf(origin));
    }

    // record_outputs snapshots just the OCR locations on the pages rendered in that pass.
    // A later dictionary rewrite does not relabel the automatic image or its backup.
    private void CheckAutomaticText(ComicAlbum book, Dictionary<string, ComicPage> pages,
        Dictionary<string, JsonObject> bubbles)
    {
        var state = book.Review;
        if (!state.TryGetPropertyValue("automatic_text", out var automatic)) return;
        var matches = state["initial_matches"]?.AsObject();
        foreach (var (digest, node) in ObjectOf(automatic))
        {
            Require(pages.TryGetValue(digest, out var page));
            var snapshot = ObjectOf(node);
            var words = ObjectOf(snapshot["words"]);
            Require(ExactFields(snapshot, "output", "words") && words.Count == page.Blocks.Length
                && Value(snapshot, "output") == Assets[page.Backup ?? page.Result].Sha256);
            var defaults = new Dictionary<string, string?>();
            var confirmed = new HashSet<string>();
            foreach (var (key, value) in words)
            {
                var word = value?.GetValue<string>();
                Require(bubbles.TryGetValue(key, out var loc) && Value(loc, "page") == digest
                    && (word == null || ComicLiteral(word, true) && !Path.IsPathRooted(word)));
                var source = Value(loc, "source")!;
                Require(defaults.TryAdd(source, word) || defaults[source] == word);
                // A snapshot can select only text already in scope for this source. The
                // contextual request records the default of that pass, even for a null match.
                var basis = Value(state["initial_context"]?[key], "base");
                if (matches?.ContainsKey(key) == true)
                    Require(word != null && basis == word);
                // An initially empty box can now have a translation in the dictionary.
                // Null carries no text and means the original word cannot be confirmed.
                if (word is null or "" || book.Translations[source] == word || basis == word
                    || Value(state["overrides"]?[key], "previous") == word)
                    confirmed.Add(source);
            }
            if (confirmed.Count == defaults.Count) continue;
            // An extra draft may displace the only evidence for the old word.
            // Redact just that word on our export clone. Reject an unverified
            // literal in a received archive without modifying the archive.
            Require(book.LocalChecks != null);
            foreach (var key in words.Select(pair => pair.Key).ToArray())
                if (!confirmed.Contains(Value(bubbles[key], "source")!)) words[key] = null;
        }
    }

    private void ValidateAlbum(ComicAlbum book, ILookup<int?, int> children, HashSet<int> seen)
    {
        Require(book.Version == 1 && book.Pages is { Length: > 0 and <= MaxFiles } && book.Review != null
            && book.Translations != null && book.Source != book.Output && Assets[book.Output] is { Folder: true, Name: "out" }
            && Assets[book.Source].Parent == null && (book.ProofId == null || ComicId(book.ProofId)));
        var state = book.Review;
        Require(ExactFields(state, ReviewFields) && state["version"]?.GetValue<int>() == 1);
        if (state["characters"] is { } cast) CheckComicCharacters(ObjectOf(cast));
        var baseline = ObjectOf(state["baseline"]);
        var order = ObjectOf(state["reading_order"]);
        var edits = ObjectOf(state["overrides"]);
        var published = ObjectOf(state["published"]);
        var areas = state["published_areas"] == null ? new JsonObject() : ObjectOf(state["published_areas"]);
        var backups = state["backup_hashes"] == null ? new JsonObject() : ObjectOf(state["backup_hashes"]);
        var sources = Assets[book.Source].Folder ? children[book.Source].ToHashSet() : [book.Source];
        var results = children[book.Output].ToHashSet();
        var pages = new Dictionary<string, ComicPage>();
        var locations = new Dictionary<string, JsonObject>();
        var regionRefs = new Dictionary<string, string>();
        var occupied = new Dictionary<string, List<int[]>>();
        var words = new HashSet<string>(StringComparer.Ordinal);
        var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        Require(book.Pages.Length == sources.Count && baseline.Count == sources.Count && order.Count == sources.Count
            && results.Count == sources.Count);
        foreach (var p in book.Pages)
        {
            Require(p != null && sources.Remove(p.Source) && results.Remove(p.Result) && p.Blocks is { Length: <= 30000 }
                && p.Width is > 0 and <= 65535 && p.Height is > 0 and <= 65535 && (long)p.Width * p.Height <= MaxComicPixels);
            var input = Assets[p.Source];
            var result = Assets[p.Result];
            var digest = input.Sha256!;
            var stem = Path.GetFileNameWithoutExtension(input.Name);
            Require(input.Available && result.Available && HanhuaCatchUp.ImageSuffixes.Contains(Path.GetExtension(input.Name))
                && !string.IsNullOrWhiteSpace(stem) && !stem.StartsWith('-') && !result.Name.StartsWith('-')
                && SafeName(stem + "_translations.txt") && names.Add(stem) && pages.TryAdd(digest, p)
                && stem.Equals(Path.GetFileNameWithoutExtension(result.Name), StringComparison.OrdinalIgnoreCase));
            var expected = ObjectOf(baseline[input.Name]);
            Require(ExactFields(expected, "input", "output") && Value(expected, "input") == digest
                && Value(expected, "output") == result.Sha256);
            if (p.Backup is { } slot)
            {
                Require(slot >= 0 && slot < Assets.Count && seen.Add(slot) && published[digest] is JsonObject { Count: > 0 });
                var backup = Assets[slot];
                Require(backup is { Available: true, Parent: null, ImageId: null, Material: false }
                    && backup.Name == backup.Sha256 + Path.GetExtension(result.Name) && Value(backups, digest) == backup.Sha256);
            }
            else Require(!published.ContainsKey(digest));
            occupied.Add(digest, []);
            var indexed = new Dictionary<string, ComicBlock>();
            var labels = new HashSet<int>();
            foreach (var block in p.Blocks)
            {
                Require(block != null && block.Number >= 0 && labels.Add(block.Number) && Box(block.Box, p)
                    && ComicLiteral(block.Source) && block.Source.Trim() == block.Source && !block.Source.Contains('\r')
                    && !Regex.IsMatch(block.Source, @"(?m)^(?:trans:|coords:|\[.+\]\s*$|--\s*\d+\s*--\s*$)", RegexOptions.NonBacktracking));
                occupied[digest].Add(block.Box);
                words.Add(block.Source);
                var xy = new JsonObject { ["source"] = block.Source, ["box"] = JsonSerializer.SerializeToNode(block.Box) };
                Require(indexed.TryAdd(PositionId(xy), block));
            }
            var prior = order[digest]?.Deserialize<string[]>() ?? throw new InvalidDataException();
            Require(prior.Length == p.Blocks.Length);
            var sorted = new List<ComicBlock>();
            foreach (var key in prior)
            {
                Require(IsDigest(key) && indexed.ContainsKey(key));
                sorted.Add(indexed[key]);
                indexed.Remove(key);
            }
            for (var i = 0; i < sorted.Count; i++)
            {
                var loc = new JsonObject { ["source"] = sorted[i].Source, ["page"] = digest,
                    ["box"] = JsonSerializer.SerializeToNode(sorted[i].Box),
                    ["before"] = i > 0 ? new JsonArray(sorted[i - 1].Source) : new JsonArray(),
                    ["after"] = i + 1 < sorted.Count ? new JsonArray(sorted[i + 1].Source) : new JsonArray() };
                Require(locations.TryAdd(PositionId(loc), loc));
            }
            var extraCounts = new Dictionary<string, int>();
            foreach (var node in p.Extra ?? [])
            {
                var r = ObjectOf(node);
                Require(ExactFields(r, "text", "xyxy", "score", "covered", "manga_reading", "local_reading", "recheck", "reading", "confidence")
                    && ComicLiteral(Value(r, "text")) && r["covered"]?.GetValue<bool>() != true);
                Coordinates(r["xyxy"], p);
                // Match image_regions._options, including repeated readings on the same page.
                var identity = PositionId(new JsonArray("extra", r.DeepClone()));
                var occurrence = extraCounts[identity] = extraCounts.GetValueOrDefault(identity) + 1;
                Require(regionRefs.TryAdd(PositionId(new JsonArray(digest, identity, occurrence)), digest));
                foreach (var key in new[] { "manga_reading", "local_reading", "recheck", "reading" })
                    if (r[key] != null) Require(ComicLiteral(Value(r, key), key == "local_reading"));
                foreach (var key in new[] { "score", "confidence" })
                    if (r[key] != null) Require(r[key]!.GetValue<double>() is >= 0 and <= 1);
            }
        }
        Require(words.SetEquals(book.Translations.Keys) && book.Translations.Values.All(t => ComicLiteral(t, true)));
        CheckAutomaticText(book, pages, locations);
        var serials = new HashSet<int>();
        foreach (var (key, value) in state["manual_regions"]?.AsObject() ?? [])
        {
            var manual = ObjectOf(value);
            var loc = ObjectOf(manual["location"]);
            var digest = Value(loc, "page");
            Require(ExactFields(manual, "location", "serial", "ref", "style") && manual["serial"]?.GetValue<int>() is > 0
                && (manual["ref"] == null || IsDigest(Value(manual,"ref"))) && ExactFields(loc,"page","source","box","action","manual")
                && loc["manual"]?.GetValue<bool>() == true && loc["action"]?.GetValue<string>() is "translate" or "clean" or "restore"
                && ComicLiteral(Value(loc, "source")) && digest != null && pages.ContainsKey(digest));
            if (Value(manual, "ref") is { } reference)
                Require(regionRefs.Remove(reference, out var owner) && owner == digest);
            Require(serials.Add(manual["serial"]!.GetValue<int>()));
            var box = Coordinates(loc["box"], pages[digest]);
            CheckLayout(manual["style"]);
            foreach (var b in occupied[digest])
                Require(b[0] >= box[2] || box[0] >= b[2] || b[1] >= box[3] || box[1] >= b[3]);
            occupied[digest].Add(box);
            Require(key == PositionId(loc) && locations.TryAdd(key, loc));
        }
        Require(locations.Count > 0);
        foreach (var (key, value) in edits)
        {
            Require(locations.ContainsKey(key));
            CheckEdit(ObjectOf(value), locations[key]);
        }
        foreach (var (digest, value) in published)
        {
            Require(pages.ContainsKey(digest) && pages[digest].Backup != null);
            var decisions = ObjectOf(value);
            foreach (var (key, stamp) in decisions)
                Require(locations.ContainsKey(key) && Value(locations[key], "page") == digest && ComicId(stamp?.GetValue<string>()));
            foreach (var (key, rect) in areas[digest]?.AsObject() ?? [])
            {
                Require(decisions.ContainsKey(key));
                if (rect != null) Coordinates(rect, pages[digest]);
            }
        }
        Require(areas.All(a => published.ContainsKey(a.Key)) && backups.All(a => pages.ContainsKey(a.Key)
            && IsDigest(a.Value?.GetValue<string>())));
        if (state.TryGetPropertyValue("published_ink", out var ink))
        {
            var stamps = ObjectOf(ink);
            foreach (var (key, stamp) in stamps.ToArray())
            {
                Require(locations.TryGetValue(key, out var loc) && loc["manual"] == null);
                var digest = Value(loc, "page")!;
                var page = pages[digest];
                var saved = Value(published[digest], key);
                var previous = Value(edits[key], "previous");
                if (saved != null && page.Backup != null && saved != Value(edits[key], "decision") && ComicLiteral(previous)
                    && stamp?.GetValue<string>() == PositionId(new JsonArray(saved, Assets[page.Result].Sha256, previous)))
                {
                    var area = Coordinates(areas[digest]?[key], page);
                    var box = Coordinates(loc["box"], page);
                    Require(area[0] < box[2] && box[0] < area[2] && area[1] < box[3] && box[1] < area[3]);
                    continue;
                }
                // A further draft or undo in an older editor can leave a stale hint.
                // Drop only that optional hint from the export clone. Reject it on import.
                Require(book.LocalChecks != null);
                stamps.Remove(key);
            }
        }
        foreach (var (key, context) in state["initial_context"]?.AsObject() ?? [])
        {
            var initial = ObjectOf(context);
            Require(locations.ContainsKey(key) && ExactFields(initial,"base","translation","warning","origin")
                && initial.All(p => ComicLiteral(p.Value?.GetValue<string>(), true)));
        }
        foreach (var (key, match) in state["initial_matches"]?.AsObject() ?? [])
        {
            // render_initial leaves a null receipt when a requested bubble wasn't matched.
            Require(locations.TryGetValue(key, out var loc) && (match != null ? ComicLiteral(match.GetValue<string>())
                : loc["manual"] == null && state["initial_context"]?[key] is JsonObject initial
                    && ComicLiteral(Value(initial, "base")) && ComicLiteral(Value(initial, "translation"))));
        }
        foreach (var (key, stamp) in state["last_proof"]?.AsObject() ?? [])
            Require(book.ProofId != null && locations.ContainsKey(key) && IsDigest(stamp?.GetValue<string>()));
    }

    private static (int Width, int Height) ComicSize(string path, string name)
    {
        using var file = File.OpenRead(Plain(path));
        Span<byte> head = stackalloc byte[32];
        file.ReadExactly(head);
        switch (Path.GetExtension(name).ToLowerInvariant())
        {
            case ".png":
                Require(head[..8].SequenceEqual(new byte[] {137,80,78,71,13,10,26,10}) && head[12..16].SequenceEqual("IHDR"u8));
                file.Seek(-12, SeekOrigin.End);
                file.ReadExactly(head[..12]);
                Require(head[..8].SequenceEqual("\0\0\0\0IEND"u8));
                break;
            case ".jpg" or ".jpeg": Require(head[0] == 255 && head[1] == 216 && head[2] == 255); break;
            case ".bmp": Require(head[..2].SequenceEqual("BM"u8)); break;
            case ".webp":
                Require(head[..4].SequenceEqual("RIFF"u8) && head[8..12].SequenceEqual("WEBP"u8));
                if (head[12..16].SequenceEqual("VP8L"u8) && head[20] == 0x2f)
                {
                    var bits = BinaryPrimitives.ReadInt32LittleEndian(head[21..]);
                    return (1 + (bits & 0x3fff), 1 + ((bits >> 14) & 0x3fff));
                }
                if (head[12..16].SequenceEqual("VP8 "u8))
                    return (BinaryPrimitives.ReadUInt16LittleEndian(head[26..]) & 0x3fff,
                        BinaryPrimitives.ReadUInt16LittleEndian(head[28..]) & 0x3fff);
                break;
            default: throw new InvalidDataException();
        }
        // This overload reads headers only. It never invokes a media worker.
        var size = VideoMediaInspection.InspectAsync(path).GetAwaiter().GetResult();
        return (size.Width, size.Height);
    }
}
