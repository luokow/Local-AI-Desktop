using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

public sealed partial class PortableArchive
{
    // A comic owns *references* to the ordinary source and result assets. It never owns a
    // launch, a path, a directory listing, or a filename supplied by the review sidecars.
    [JsonNumberHandling(JsonNumberHandling.Strict)]
    private sealed record ComicAlbum(int Version, string Job, [property: JsonRequired] int Source,
        [property: JsonRequired] int Output, ComicPage[] Pages, Dictionary<string, string> Translations,
        JsonObject Review, string? ProofId)
    {
        // Local only. System.Text.Json includes public properties by default. An archive
        // cannot supply these paths, and restored packages never revisit the source.
        internal Dictionary<string, string?>? LocalChecks { get; init; }
    }
    [JsonNumberHandling(JsonNumberHandling.Strict)]
    private sealed record ComicPage([property: JsonRequired] int Source, [property: JsonRequired] int Result,
        int Width, int Height, ComicBlock[] Blocks, JsonArray? Extra, int? Backup);
    [JsonNumberHandling(JsonNumberHandling.Strict)]
    private sealed record ComicBlock([property: JsonRequired] int Number, string Source, int[] Box);
    private const string ReviewName = "图片复核.json", ManifestName = "图片出图索引.json";
    private const int MaxComicText = 16 * 1024 * 1024;
    private static readonly UTF8Encoding ComicUtf8 = new(false, true);
    private static string ComicWork(string data, int index) => Path.Combine(data, "portable-comics", index.ToString("D6"));
    private static string OriginalName(string page, string hash) =>
        Digest(ComicUtf8.GetBytes($"[\"{page}\", \"{hash}\"]")) + ".original";

    private static IEnumerable<HanhuaJob> ComicReceipts(string name, JsonObject doc)
    {
        if (name is not (Translations or Jobs)) yield break;
        foreach (var entry in Entries(doc, name))
        {
            var job = name == Jobs ? entry.Row.Deserialize<HanhuaJob>(TextOptions)
                : HanhuaSessionWorkspace.RestoredResult(entry.Row.Deserialize<HanhuaSession>(TextOptions)!);
            // Catch-up reuses the original job ID and keeps its output. The status
            // describes the latest attempt. Eligibility still requires the whole album.
            // Retain incomplete companions here too so binding checks both paths.
            if (job is { Kind: HanhuaKind.Image }) yield return job;
        }
    }

    public int ComicReviews => _catalog.Comics?.Count ?? 0;
    public int ComicsWithoutReview
    {
        get
        {
            var rendered = _catalog.Assets.Select((asset, i) => (asset, i))
                .Where(p => p.asset.Available && HanhuaCatchUp.ImageSuffixes.Contains(Path.GetExtension(p.asset.Name)))
                .Select(p => "ref:" + (p.asset.Parent ?? p.i)).ToHashSet();
            return _catalog.Documents.SelectMany(d => ComicReceipts(d.Key, d.Value))
                .Where(j => j.OutputPath != null && rendered.Contains(j.OutputPath)).Select(j => j.Id)
                .Except((_catalog.Comics ?? []).Select(b => b.Job)).Count();
        }
    }

    private static bool ComicHistory(HanhuaJob job) => job is { Kind: HanhuaKind.Image, HistoryOnly: true,
        Status: HanhuaJobStatus.Succeeded or HanhuaJobStatus.Interrupted or HanhuaJobStatus.Cancelled or HanhuaJobStatus.Failed };

    private static string LocalComicWork(string root, string? pack, HanhuaJob job)
    {
        Require(Path.IsPathFullyQualified(job.WorkPath!) && Path.IsPathFullyQualified(job.OutputPath!));
        var work = Path.TrimEndingDirectorySeparator(Path.GetFullPath(job.WorkPath!));
        var parent = Path.GetDirectoryName(work);
        var folder = Path.GetFileName(work);
        var project = Path.GetDirectoryName(Path.TrimEndingDirectorySeparator(root))!;
        Require(SafeName(folder) && HanhuaCatchUp.SameSource(job.OutputPath, Path.Combine(work, "out")));
        if (job.HistoryOnly)
            Require(HanhuaCatchUp.SameSource(parent, Path.Combine(root, "data", "portable-comics"))
                && folder.Length == 6 && folder.All(char.IsAsciiDigit));
        else
        {
            var installed = Path.Combine(project, "hanhua-work", "_local_ai");
            var builtIn = Path.Combine(project, "hanhua", "work", "_local_ai");
            var configured = HanhuaCommand.ImageWorkPath(string.IsNullOrWhiteSpace(pack)
                ? Path.Combine(project, "hanhua") : pack, folder);
            Require(HanhuaCatchUp.SameSource(parent, installed) || HanhuaCatchUp.SameSource(parent, builtIn)
                || HanhuaCatchUp.SameSource(work, configured));
        }
        Plain(job.WorkPath!);
        Plain(job.OutputPath!);
        return work;
    }

    // History can only point at a workspace created under this library's own data directory.
    // Keep the copy's fixed OCR/translation evidence separate from edits and published decisions.
    private const string StampName = ".portable-comic";
    private static string ComicSource(string data, string source)
    {
        Require(Path.IsPathFullyQualified(source));
        var relative = Path.GetRelativePath(data, source);
        var parts = relative.Split(Path.DirectorySeparatorChar);
        static bool Slot(string part) => part.Length == 6 && part.All(char.IsAsciiDigit);
        Require(parts is ["portable-pages", var folder] && Slot(folder)
            || parts is ["portable-media", var item, _] && Slot(item)
            || parts is ["generated-images" or "image-materials", _]);
        return relative;
    }

    private static string ComicStamp(string work, string data, string source, string id, IEnumerable<string> pages,
        bool proof, CancellationToken stop)
    {
        var files = new List<string> { id, ComicSource(data, source), Path.GetFileName(work) };
        void Append(string leaf)
        {
            var path = Plain(Path.Combine(work, leaf));
            Require(new FileInfo(path).Length <= MaxComicText);
            files.Add(VerifyComicFile(path, stop));
        }
        Append(ManifestName);
        Append("translations.json");
        if (proof) Append(".image-proof-id");
        if (File.Exists(Plain(Path.Combine(work, "bubble_recall.json")))) Append("bubble_recall.json");
        foreach (var name in pages.Order(StringComparer.Ordinal))
        {
            files.Add(name);
            Append(Path.Combine("ocr_sidecars", Path.GetFileNameWithoutExtension(name) + "_translations.txt"));
        }
        return (proof ? "1" : "0") + Digest(JsonSerializer.SerializeToUtf8Bytes(files));
    }

    public static bool CanReviewComic(string root, HanhuaJob? job, CancellationToken stop = default)
        => job?.WorkPath?.Length > 0 && InspectComicCopy(root, job, stop).Reviewable;

    public static (string? Image, bool Reviewable) InspectComicCopy(string root, HanhuaJob? job,
        CancellationToken stop = default)
    {
        if (job is not { OutputPath.Length: > 0 } || !ComicHistory(job) || string.IsNullOrWhiteSpace(root))
            return default;
        try
        {
            stop.ThrowIfCancellationRequested();
            var data = Path.Combine(root, "data");
            ComicSource(data, Plain(job.SourcePath));
            if (string.IsNullOrWhiteSpace(job.WorkPath))
            {
                // v1 results-only imports have no editable work area or per-page index.
                ComicSource(data, Plain(job.OutputPath));
                var result = HanhuaImageFiles.FindResult(job.SourcePath, job.OutputPath);
                return (result == null ? null : Plain(result), false);
            }
            LocalComicWork(root, null, job);
            // Reuse the same source/result and page checks on the current files. Never load
            // another job, create a task, or trust a directory guessed from a legacy output.
            var row = new JsonObject { ["kind"] = JsonSerializer.SerializeToNode(job.Kind, TextOptions),
                ["source_path"] = job.SourcePath, ["output_path"] = job.OutputPath };
            var check = new PortableArchive(new(1, ArchiveKind.Library, default, null, new() { [Jobs] = row }, [], []));
            check.Gather(root, stop, [job], null);
            // Even when a damaged album is read-only, the newest file in
            // the directory might not be a page that belongs to this receipt.
            var image = check._local.Values.Where(path => HanhuaCatchUp.SameSource(Path.GetDirectoryName(path), job.OutputPath))
                .OrderByDescending(File.GetLastWriteTimeUtc).FirstOrDefault();
            return (image, image != null && check.ComicReviews == 1);
        }
        catch (Exception e) when (ComicUnavailable(e)) { return default; }
    }

    private static bool ComicUnavailable(Exception e) => e is InvalidDataException or IOException
        or UnauthorizedAccessException or JsonException or InvalidOperationException or ArgumentException
        or FormatException or OverflowException or NotSupportedException or System.Text.RegularExpressions.RegexMatchTimeoutException;

    public sealed class ComicChangedException : IOException { }

    private void CheckComicRevisions(CancellationToken stop)
    {
        if (_package != null || _catalog.Comics == null) return;
        try
        {
            foreach (var book in _catalog.Comics)
            foreach (var (path, expected) in book.LocalChecks!)
            {
                stop.ThrowIfCancellationRequested();
                Require(expected == null ? !File.Exists(Plain(path)) : VerifyComicFile(path, stop) == expected);
            }
        }
        catch (Exception error) when (ComicUnavailable(error)) { throw new ComicChangedException(); }
    }

    private static string ComicText(string path, Dictionary<string, string?>? checks = null)
    {
        using var input = File.OpenRead(Plain(path));
        Require(input.Length <= MaxComicText);
        var bytes = Bytes(input, input.Length);
        if (checks != null) checks[path] = Digest(bytes);
        return ComicUtf8.GetString(bytes).TrimStart('\ufeff');
    }

    private static JsonObject ComicObject(string path, Dictionary<string, string?>? checks = null)
    {
        var content = ComicText(path, checks);
        return JsonNode.Parse(content, documentOptions: new() { AllowDuplicateProperties = false })?.AsObject()
            ?? throw new InvalidDataException();
    }

    private static string VerifyComicFile(string path, CancellationToken stop, long? length = null)
    {
        using var input = File.OpenRead(Plain(path));
        Require(length == null || input.Length == length);
        return Transfer(input, null, input.Length, stop);
    }

    private void GatherComics(string root, string? pack, List<HanhuaJob> receipts,
        Dictionary<string, int> paths, CancellationToken stop)
    {
        if (receipts.Count == 0) return;
        var children = Enumerable.Range(0, Assets.Count).ToLookup(i => Assets[i].Parent);
        var candidates = receipts.GroupBy(j => j.Id).Select(g => g.FirstOrDefault(j => j.WorkPath?.Length > 0))
            .OfType<HanhuaJob>().Where(j => !string.IsNullOrWhiteSpace(j.OutputPath) && paths.ContainsKey(j.OutputPath)
                && !string.IsNullOrWhiteSpace(j.SourcePath) && paths.ContainsKey(j.SourcePath)).ToArray();
        var owners = receipts.Where(j => !string.IsNullOrEmpty(j.OutputPath) && paths.ContainsKey(j.OutputPath))
            .ToLookup(j => paths[j.OutputPath!], j => j.Id);
        var inputs = receipts.Where(j => !string.IsNullOrEmpty(j.SourcePath))
            .Select(j => paths.GetValueOrDefault(j.SourcePath, -1)).ToHashSet();
        var byId = receipts.ToLookup(j => j.Id);
        foreach (var job in candidates)
        {
            stop.ThrowIfCancellationRequested();
            var source = paths[job.SourcePath];
            var output = paths[job.OutputPath!];
            if (!ComicLiteral(job.Id) || !SafeName(job.Id) || owners[output].Any(id => id != job.Id)
                || inputs.Contains(output) || !Assets[output].Folder
                || byId[job.Id].Any(j => !HanhuaCatchUp.SameSource(job.SourcePath, j.SourcePath)
                    || !HanhuaCatchUp.SameSource(job.OutputPath, j.OutputPath)
                    || !string.IsNullOrEmpty(j.WorkPath) && !HanhuaCatchUp.SameSource(job.WorkPath, j.WorkPath))) continue;
            var start = Assets.Count;
            try
            {
                var work = LocalComicWork(root, pack, job);
                var book = CollectAlbum(job, source, output, work, children, stop);
                ValidateAlbum(book, children, []);
                if (job.HistoryOnly)
                {
                    var stamp = ComicText(Path.Combine(work, StampName), book.LocalChecks);
                    Require(stamp.Length == 65 && stamp == ComicStamp(work, Path.Combine(root, "data"), job.SourcePath,
                        job.Id, book.Pages.Select(p => Assets[p.Source].Name), stamp[0] == '1', stop));
                }
                (_catalog.Comics ??= []).Add(book);
            }
            catch (Exception e) when (ComicUnavailable(e))
            {
                // An old output or an incomplete album remains a result, never a new editable project.
                for (var i = start; i < Assets.Count; i++) _local.Remove(i);
                _catalog.Assets.RemoveRange(start, Assets.Count - start);
            }
        }
    }

    private ComicAlbum CollectAlbum(HanhuaJob job, int source, int output, string work,
        ILookup<int?, int> children, CancellationToken stop)
    {
        var checks = new Dictionary<string, string?>(StringComparer.OrdinalIgnoreCase);
        var raw = ComicObject(Path.Combine(work, ReviewName), checks);
        Require(HanhuaCatchUp.SameSource(Value(raw, "work"), work)
            && (!job.HistoryOnly || raw["portable"]?.GetValue<bool>() == true));
        var review = new JsonObject();
        foreach (var field in ReviewFields)
            if (raw[field] is { } value) review[field] = value.DeepClone();
        var manifest = ComicObject(Path.Combine(work, ManifestName), checks);
        var table = ComicObject(Path.Combine(work, "translations.json"), checks);
        var recall = Plain(Path.Combine(work, "bubble_recall.json"));
        checks[recall] = null;
        var extras = File.Exists(recall) ? ComicObject(recall, checks) : null;
        var proof = Plain(Path.Combine(work, ".image-proof-id"));
        checks[proof] = null;
        var identity = File.Exists(proof) ? ComicText(proof, checks) : null;
        var inputs = Assets[source].Folder ? children[source].ToArray() : [source];
        var rendered = children[output].ToDictionary(i => Path.GetFileNameWithoutExtension(Assets[i].Name),
            StringComparer.OrdinalIgnoreCase);
        var folder = Plain(Path.Combine(work, "typeset_in"));
        Require(inputs.Length > 0 && inputs.Length == manifest.Count && inputs.Length == rendered.Count
            && HanhuaCatchUp.ListImageFiles(folder).Count == inputs.Length
            && (!job.HistoryOnly || HanhuaCatchUp.ListImageFiles(job.OutputPath!).Count == inputs.Length));
        var translations = new Dictionary<string, string>(StringComparer.Ordinal);
        var pages = new List<ComicPage>();
        foreach (var index in inputs)
        {
            stop.ThrowIfCancellationRequested();
            var page = Assets[index];
            var stem = Path.GetFileNameWithoutExtension(page.Name);
            Require(page.Available && rendered.ContainsKey(stem));
            var result = rendered[stem];
            var actual = Assets[result];
            var original = Value(manifest[page.Name], "output");
            Require(actual.Available && IsDigest(original) && Value(manifest[page.Name], "input") == page.Sha256
                && VerifyComicFile(Path.Combine(folder, page.Name), stop, page.Bytes) == page.Sha256);
            var (width, height) = ComicSize(_local[index], page.Name);
            Require(ComicSize(_local[result], actual.Name) == (width, height));
            int? backup = null;
            if (review["published"]?[page.Sha256!] != null)
            {
                Require(Value(review["backup_hashes"], page.Sha256!) == original && Assets.Count < MaxFiles);
                var file = Plain(Path.Combine(work, "图片复核原版", OriginalName(page.Sha256!, original!)));
                var bytes = new FileInfo(file).Length;
                Require(VerifyComicFile(file, stop, bytes) == original && ComicSize(file, actual.Name) == (width, height));
                backup = Assets.Count;
                _local.Add(backup.Value, file);
                _catalog.Assets.Add(new(original + Path.GetExtension(actual.Name), original, bytes, AssetState.Included));
            }
            else Require(actual.Sha256 == original);
            checks[Path.Combine(folder, page.Name)] = page.Sha256;
            var blocks = ComicBlocks(work, page, checks, stop);
            foreach (var block in blocks)
            {
                var text = Value(table, block.Source);
                Require(text != null);
                translations[block.Source] = text;
            }
            var extra = extras?[stem]?["regions"]?.AsArray();
            var uncovered = extra?.Where(r => r?["covered"]?.GetValue<bool>() != true).Select(r => r?.DeepClone()).ToArray();
            pages.Add(new(index, result, width, height, blocks, uncovered is { Length: > 0 } ? new(uncovered) : null, backup));
        }
        return new(1, job.Id, source, output, pages.ToArray(), translations, review, identity) { LocalChecks = checks };
    }

    private void BindComics(Dictionary<string, JsonObject> records, string? data, HashSet<int> seen)
    {
        if (_catalog.Comics == null) return;
        Require(Kind is ArchiveKind.Work or ArchiveKind.Library && _catalog.Comics.Count is > 0 and <= MaxFiles);
        var children = Enumerable.Range(0, Assets.Count).ToLookup(i => Assets[i].Parent);
        var jobs = _catalog.Documents.SelectMany(d => ComicReceipts(d.Key, d.Value)).ToArray();
        var receipts = jobs.ToLookup(j => j.Id);
        var consumers = jobs.Select(j => j.SourcePath).ToHashSet(StringComparer.Ordinal);
        var targets = jobs.ToLookup(j => j.OutputPath);
        var owners = new Dictionary<string, ComicAlbum>(StringComparer.Ordinal);
        var outputs = new HashSet<int>();
        long bytes = TotalBytes;
        long files = Assets.Count;
        foreach (var book in _catalog.Comics)
        {
            Require(book != null && ComicLiteral(book.Job) && SafeName(book.Job) && owners.TryAdd(book.Job, book)
                && outputs.Add(book.Output) && seen.Contains(book.Source) && seen.Contains(book.Output));
            var output = "ref:" + book.Output;
            Require(receipts.Contains(book.Job) && !consumers.Contains(output) && targets[output].All(j => j.Id == book.Job)
                && receipts[book.Job].All(j => j.WorkPath == null && j.HistoryOnly
                    && j.SourcePath == "ref:" + book.Source && j.OutputPath == output));
            ValidateAlbum(book, children, seen);
            // Count staged working copies and generated sidecars as well as ZIP blobs.
            files += 6L + 2L * book.Pages.Length;
            bytes += book.Pages.Sum(p => Assets[p.Source].Bytes);
            Require(files <= MaxFiles && bytes <= MaxContent);
        }
        // Validate all companion records even for a preview. Only restoration binds local paths.
        foreach (var (name, doc) in records.Where(d => d.Key is Jobs or Translations))
        foreach (var entry in Entries(doc, name))
        {
            var row = entry.Row;
            var job = name == Jobs ? row.Deserialize<HanhuaJob>(TextOptions)
                : HanhuaSessionWorkspace.RestoredResult(row.Deserialize<HanhuaSession>(TextOptions)!);
            if (job == null || !owners.TryGetValue(job.Id, out var book)) continue;
            Require(ComicHistory(job));
            if (data == null) continue;
            Require(job.SourcePath == Destination(data, book.Source) && job.OutputPath == Destination(data, book.Output));
            if (name == Jobs) row["work_path"] = ComicWork(data, book.Output);
            else if (row["ResultProgress"] is JsonObject progress) progress["WorkPath"] = ComicWork(data, book.Output);
        }
    }

    private void RestoreComics(string stage, string data, CancellationToken stop)
    {
        foreach (var book in _catalog.Comics ?? [])
        {
            var work = ComicWork(stage, book.Output);
            var final = ComicWork(data, book.Output);
            foreach (var child in new[] { "typeset_in", "ocr_sidecars" })
                Directory.CreateDirectory(Plain(Path.Combine(work, child)));
            void Write(string name, string content)
            {
                using var stream = new FileStream(Plain(Path.Combine(work, name)), FileMode.CreateNew, FileAccess.Write, FileShare.None);
                var bytes = ComicUtf8.GetBytes(content);
                Require(bytes.Length <= MaxComicText);
                stream.Write(bytes);
                stream.Flush(true);
            }
            var manifest = new JsonObject();
            var recall = new JsonObject();
            foreach (var p in book.Pages)
            {
                stop.ThrowIfCancellationRequested();
                var source = Assets[p.Source];
                var output = Assets[p.Result];
                var path = Plain(Destination(stage, p.Source));
                Require(ComicSize(path, source.Name) == (p.Width, p.Height)
                    && ComicSize(Plain(Destination(stage, p.Result)), output.Name) == (p.Width, p.Height));
                // Separate files, never hardlinks. The editor must not be able to change the originals.
                using (var input = File.OpenRead(path))
                using (var clone = new FileStream(Plain(Path.Combine(work, "typeset_in", source.Name)),
                    FileMode.CreateNew, FileAccess.Write, FileShare.None))
                {
                    Require(Transfer(input, clone, source.Bytes, stop) == source.Sha256);
                    clone.Flush(true);
                }
                var stem = Path.GetFileNameWithoutExtension(source.Name);
                Write(Path.Combine("ocr_sidecars", stem + "_translations.txt"),
                    p.Blocks.Length == 0 ? "[" + source.Name + "]\n" : Sidecar(p.Blocks));
                if (p.Extra != null) recall[stem] = new JsonObject { ["regions"] = p.Extra.DeepClone() };
                var automatic = Assets[p.Backup ?? p.Result].Sha256!;
                manifest[source.Name] = new JsonObject { ["input"] = source.Sha256, ["output"] = automatic };
                if (p.Backup is { } backup)
                {
                    var original = Plain(Destination(stage, backup));
                    Require(ComicSize(original, output.Name) == (p.Width, p.Height));
                    var folder = Directory.CreateDirectory(Plain(Path.Combine(work, "图片复核原版"))).FullName;
                    File.Move(original, Plain(Path.Combine(folder, OriginalName(source.Sha256!, automatic))));
                }
            }
            var review = book.Review.DeepClone().AsObject();
            review["work"] = final;
            review["portable"] = true;
            Write(ReviewName, review.ToJsonString());
            Write(ManifestName, manifest.ToJsonString());
            Write("translations.json", JsonSerializer.Serialize(book.Translations));
            if (recall.Count != 0) Write("bubble_recall.json", recall.ToJsonString());
            if (book.ProofId != null) Write(".image-proof-id", book.ProofId);
            Write(StampName, ComicStamp(work, stage, Destination(stage, book.Source), book.Job,
                book.Pages.Select(p => Assets[p.Source].Name), book.ProofId != null, stop));
        }
    }
}
