using System.Text.Json.Nodes;

namespace QwenLocalChat.Core;

public sealed partial class PortableArchive
{
    // A selected source directory can acquire unrelated pages after translation. Intersect
    // the ordinary image whitelist with the recorded page set before opening those files.
    // No manifest value is ever used to construct a source path.
    private sealed class ComicSelection
    {
        private static readonly StringComparer Paths = StringComparer.OrdinalIgnoreCase;
        private readonly Dictionary<string, Dictionary<string,string?>> _inputs = new(Paths);
        private readonly Dictionary<string, Dictionary<string,string?>> _outputs = new(Paths);
        private readonly Dictionary<string,string?> _singles = new(Paths);
        private readonly HashSet<string> _resultFolders = new(Paths);

        private static string? LocalPath(string path)
        {
            try { return Plain(path); }
            catch (Exception e) when (ComicUnavailable(e)) { return null; }
        }

        private static JsonObject? Index(string work, string file)
        {
            try
            {
                var path = Plain(Path.Combine(work, file));
                return File.Exists(path) ? ComicObject(path) : null;
            }
            catch (Exception e) when (ComicUnavailable(e)) { return null; }
        }

        public ComicSelection(string root, string? pack, IEnumerable<HanhuaJob> receipts, CancellationToken stop)
        {
            foreach (var job in receipts.DistinctBy(j => (j.Id, j.SourcePath, j.OutputPath, j.WorkPath)))
            {
                stop.ThrowIfCancellationRequested();
                if (string.IsNullOrWhiteSpace(job.OutputPath)) continue;
                try
                {
                    // An unusable path on one side cannot unbind the other folder.
                    var source = LocalPath(job.SourcePath);
                    var output = LocalPath(job.OutputPath);
                    var single = source != null && HanhuaImageFiles.IsSingleImage(source);
                    if (source != null && !single && !string.IsNullOrEmpty(job.WorkPath))
                        _inputs.TryAdd(source, new(Paths));
                    if (output == null) continue;
                    _resultFolders.Add(output);
                    var names = new Dictionary<string,string?>(Paths);
                    if (!string.IsNullOrEmpty(job.WorkPath))
                    {
                        // An unreadable index must never turn a previously bounded
                        // working folder into permission to copy all its neighbors.
                        _outputs.TryAdd(output, new(Paths));
                        var work = LocalComicWork(root, pack, job);
                        var manifest = Index(work, ManifestName);
                        var review = Index(work, ReviewName);
                        var baseline = HanhuaCatchUp.SameSource(Value(review, "work"), work)
                            ? review?["baseline"] as JsonObject : null;
                        var files = manifest ?? baseline;
                        if (files != null)
                        {
                            foreach (var (name, entry) in files)
                            {
                                if (!SafeName(name) || !HanhuaCatchUp.ImageSuffixes.Contains(Path.GetExtension(name))
                                    || single && !Paths.Equals(Path.GetFileName(source), name)) continue;
                                var digest = Value(entry, "input");
                                if (!IsDigest(digest)) continue;
                                names.TryAdd(name, digest);
                                var rendered = Value(entry, "output");
                                // A published hand edit replaces the automatic image.
                                // It is bound to the same source and backed-up output.
                                if (Value(baseline?[name], "input") == digest
                                    && review?["published"]?[digest!] is JsonObject { Count: > 0 }
                                    && Value(review["backup_hashes"], digest!) == rendered)
                                    rendered = Value(baseline![name], "output");
                                if (IsDigest(rendered))
                                    _outputs[output][Path.GetFileNameWithoutExtension(name)] = rendered;
                            }
                        }
                    }
                    if (source == null) continue;
                    if (single)
                    {
                        var name = Path.GetFileName(source);
                        if (names.TryGetValue(name, out var digest)) _singles[source] = digest;
                        else _singles.TryAdd(source, null);
                        if (string.IsNullOrEmpty(job.WorkPath))
                        {
                            if (!_outputs.TryGetValue(output, out var legacy)) _outputs.Add(output, legacy = new(Paths));
                            legacy.TryAdd(Path.GetFileNameWithoutExtension(name), null);
                        }
                    }
                    else if (names.Count == 0) continue;
                    else
                    {
                        if (!_inputs.TryGetValue(source, out var pageSet)) _inputs.Add(source, pageSet = new(Paths));
                        foreach (var (page, hash) in names) pageSet[page] = hash;
                    }
                }
                catch (Exception e) when (ComicUnavailable(e)) { /* no extra rights from an invalid receipt */ }
            }
        }

        public AssetState? EmptyFolder(string path)
        {
            if (_inputs.TryGetValue(path, out var files) || _outputs.TryGetValue(path, out files))
                return files.Count == 0 ? AssetState.Excluded : AssetState.Missing;
            return _resultFolders.Contains(path) ? AssetState.Missing : null;
        }

        public bool Include(string path, bool single, out string? expected)
        {
            expected = null;
            if (single)
            {
                if (!_singles.TryGetValue(path, out expected)) return true;
            }
            else
            {
                var parent = Path.GetDirectoryName(path)!;
                var input = _inputs.TryGetValue(parent, out var names);
                var output = _outputs.TryGetValue(parent, out var stems);
                if (!input && !output) return true;
                if (names?.TryGetValue(Path.GetFileName(path), out expected) != true
                    && stems?.TryGetValue(Path.GetFileNameWithoutExtension(path), out expected) != true) return false;
            }
            if (!File.Exists(path)) return true;
            try
            {
                var size = ComicSize(path, Path.GetFileName(path));
                return size.Width > 0 && size.Height > 0;
            }
            catch (Exception e) when (ComicUnavailable(e)) { return false; }
        }
    }
}
