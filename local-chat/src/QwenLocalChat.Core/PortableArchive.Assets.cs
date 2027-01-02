using System.Text.Json;
using System.Text.Json.Nodes;

namespace QwenLocalChat.Core;

public sealed partial class PortableArchive
{
    private static JsonObject? SelectImages(JsonObject raw, CreativeStudio? book, string? single, string? exportRoot = null)
    {
        foreach (var item in Entries(raw, Pictures)) Require(!item.Temporary);
        var images = raw.Deserialize<ImageWorkspace>(Native) ?? throw new InvalidDataException();
        ImageSessionStore.CheckPortable(images);
        if (exportRoot != null)
        {
            ImageSessionStore.CheckCopy(images, exportRoot);
            images.CapturePortableBatchLimits();
        }
        if (book == null && single == null) return Encode(images);
        var keep = new HashSet<string>();
        if (single != null)
        {
            Require(images.Sessions.SingleOrDefault(s => s.Id == single)?.State == ImageState.Completed);
            keep.Add(single);
            images.ActiveId = single;
        }
        else
        {
            var all = new ImageWorkspace { Sessions = [.. AllImages(images)], FrameOrder = images.FrameOrder,
                Choice = images.Choice, PreviousChoice = images.PreviousChoice };
            var series = new HashSet<string>();
            foreach (var p in Pieces(book!).Where(p => p.Area == StudioArea.Image))
            {
                var key = p.Item.StartsWith("draft/") ? p.Item[6..] : p.Item;
                var row = all.Sessions.FirstOrDefault(s => s.Id == key);
                if (row != null && row.Frame != p.Session) continue;
                if (row != null) keep.Add(row.Id);
                if ((row?.Series ?? all.UnambiguousLink(p.Session)) is { } group) series.Add(group);
            }
            foreach (var t in book!.Trips.Where(t => t.Destination == StudioArea.Image))
            {
                if (all.TargetSeries(t.TargetSession) is { } group) series.Add(group);
                if (all.Sessions.Any(s=>s.Id == t.TargetSession && s.Frame == t.TargetSession)) keep.Add(t.TargetSession);
            }
            // The work owns visible versions on the linked board. An item in the
            // recycle bin requires its own direct link, not just a shared series.
            keep.UnionWith(images.Sessions.Where(i => series.Contains(i.Series)).Select(i => i.Id));
        }
        if (keep.Count == 0) return null;
        var original = images.Sessions.ToArray();
        var shelf = images.Shelved.ToArray();
        images.Sessions.RemoveAll(s => !keep.Contains(s.Id));
        images.Shelved.RemoveAll(e => !keep.Contains(e.Session.Id));
        for (int i = 0; i < images.Shelved.Count; ++i)
        {
            var entry = images.Shelved[i];
            if (entry.OlderImages is not { } position) continue;
            var older = position - shelf.Count(e => e.OlderImages < position);
            Require(older >= 0 && older <= original.Length);
            images.Shelved[i] = entry with { OlderImages = original.TakeLast(older).Count(s => keep.Contains(s.Id))
                + shelf.Count(e => e.OlderImages < position && keep.Contains(e.Session.Id)) };
        }
        if (!images.Sessions.Any(s => s.Id == images.ActiveId)) images.ActiveId = images.Sessions.FirstOrDefault()?.Id ?? "";
        var selected = AllImages(images).ToDictionary(s => s.Id);
        foreach (var item in selected.Values)
        {
            if (item.ParentId is { } parent && !keep.Contains(parent)) item.ParentId = null;
            if (single != null)
            {
                item.ChatSource = null;
                item.PreviousMaterials = null;
            }
        }
        var frames = selected.Values.SelectMany(s => new[] { s.Frame, s.Series + "/" + s.Frame }).ToHashSet();
        images.FrameOrder.RemoveAll(f => !frames.Contains(f));
        foreach (var choices in new[] { images.Choice, images.PreviousChoice })
            foreach (var pair in choices.ToArray())
                if (!selected.TryGetValue(pair.Value, out var item) ||
                    pair.Key != item.Frame && pair.Key != item.Series + "/" + item.Frame) choices.Remove(pair.Key);
        if (images.StudioRepairs is { } edits)
            foreach (var (key,edit) in edits.ToArray())
                if (!selected.TryGetValue(key,out var item) || edit.TaskId != key ||
                    book?.Trips.Any(t=>t.Id == edit.TripId && t.Destination == StudioArea.Image &&
                        t.TargetSession == item.Frame) != true) edits.Remove(key);
        if (images.InspirationId != null && !keep.Contains(images.InspirationId)) images.InspirationId = null;
        var materials = Materials(images).ToHashSet();
        images.Library.RemoveAll(m => !materials.Contains(m));
        return Encode(images);
    }

    private static IEnumerable<ImagePlan> Plans(ImageWorkspace library) =>
        AllImages(library).SelectMany(s => new[] { s.Plan, s.DraftPlan, s.PreviousMaterials }).OfType<ImagePlan>()
            .Concat((library.StudioRepairs ?? []).Values.SelectMany(r => new[] { r.BeforePlan, r.AfterPlan }));

    private static IEnumerable<ImageMaterial> Materials(ImageWorkspace library) =>
        Plans(library).SelectMany(p => p.Materials.Concat(p.Following ?? []))
            .Concat(AllImages(library).SelectMany(i => i.Continuity ?? []));

    private IEnumerable<(string? Id, string? Hash, string Suffix)> InternalImages()
    {
        if (_catalog.Documents.TryGetValue(Pictures, out var img))
        {
            var library = img.Deserialize<ImageWorkspace>(Native)!;
            foreach (var row in AllImages(library))
            {
                if (row.State == ImageState.Completed) yield return (row.Id, row.PictureHash, ".png");
                else if (row.PreviewSha256 != null) yield return (row.Id, row.PreviewSha256, ".png");
                if ((row.Result?.ApiEditProof?.MaskSha256 ?? row.Result?.Conditioning?.MaskSha256) is { } mask)
                    yield return (row.Id, mask, ".mask.png");
                if ((row.Result?.ApiEditProof?.RawSha256 ?? row.Result?.Conditioning?.RawSha256) is { } raw)
                    yield return (row.Id, raw, ".raw.png");
            }
            foreach (var plan in Plans(library)) if (plan.Canvas is { } c) yield return (c.Id, c.Sha256, ".png");
            foreach (var m in Materials(library).Concat(library.Library).Where(m => !m.TextOnly)) yield return (null, m.Sha256, ".png");
        }
        if (_catalog.Documents.TryGetValue(Works, out var studio))
        {
            var book = Studio(studio);
            foreach (var p in Pieces(book).Concat(book.Translations.Select(t => t.Original)))
                if (p.Picture != null) yield return (null, p.Picture, ".png");
        }
    }

    // Preserve textual prompts verbatim. Only a typed path slot, a path-keyed map
    // or the JSON locator of a video shot is allowed to resolve an archive reference.
    private enum PathUse { File, ImagePages, External }
    private delegate string MapPath(string path, string? hash, PathUse use = PathUse.File);

    private static void Walk(JsonNode? node, MapPath map, bool translation = false)
    {
        if (node is JsonArray array)
        {
            foreach (var child in array) Walk(child, map, translation);
            return;
        }
        if (node is not JsonObject obj) return;
        foreach (var (key, value) in obj.ToArray())
        {
            if (value == null) continue;
            var field = key.Replace("_", "").ToLowerInvariant();
            switch (field)
            {
                case "apiscopeid": case "resultapiscopeid": case "apipending":
                    obj.Remove(key);
                    continue;
                case "locator":
                    if (Value(obj, "area") == "Video")
                    {
                        var anchor = JsonSerializer.Deserialize<CreativeShotAnchor>(value.GetValue<string>())
                            ?? throw new InvalidDataException();
                        var shot = JsonSerializer.SerializeToNode(anchor)!;
                        Walk(shot, map);
                        obj[key] = shot.ToJsonString();
                    }
                    else if (Value(obj,"area") == "Translation") obj[key] = null;
                    continue;
                case "mediahashes": case "references" when value is JsonObject:
                    var hashes = new JsonObject();
                    foreach (var (path, digest) in value.AsObject())
                        hashes.Add(map(path, digest!.GetValue<string>()), digest.DeepClone());
                    obj[key] = hashes;
                    continue;
                case "tagsources": case "prompttagsources":
                    foreach (var (tag,path) in value.AsObject().ToArray())
                        value[tag] = map(path!.GetValue<string>(), null);
                    continue;
                case "lorafilename":
                    Require(value.GetValue<string>() is "" || SafeName(value.GetValue<string>()));
                    continue;
                case "closingframe":
                    obj[key] = map(value.GetValue<string>(), Value(obj,"closingHash"));
                    continue;
            }
            if (field.EndsWith("paths", StringComparison.Ordinal))
            {
                var paths = value.AsArray();
                for (int i = 0; i < paths.Count; i++) paths[i] = map(paths[i]!.GetValue<string>(), null);
            }
            else if (field.EndsWith("path", StringComparison.Ordinal))
            {
                var path = value.GetValue<string>();
                if (string.IsNullOrWhiteSpace(path)) continue;
                if (translation)
                {
                    // A changed draft can target a different engine and type than
                    // its receipt. Only an image input or album may own a folder.
                    var kind = field.StartsWith("result",StringComparison.Ordinal)
                        ? obj["ResultKind"] ?? obj["Kind"] : obj["Kind"] ?? obj["kind"];
                    var pages = field is "sourcepath" or "outputpath" or "resultsourcepath" or "resultoutputpath"
                        && kind?.Deserialize<HanhuaKind>(TextOptions) == HanhuaKind.Image;
                    obj[key] = map(path, null, pages ? PathUse.ImagePages : PathUse.External);
                    continue;
                }
                var sha = field switch
                {
                    "firstframepath" => Value(obj["transferredImages"], "firstFrame"),
                    "lastframepath" => Value(obj["transferredImages"], "lastFrame"),
                    "outputpath" => Value(obj,"outputSha256"),
                    "sourceoutputpath" => Value(obj,"sourceOutputSha256") ?? Value(obj,"SourceOutputSha256"),
                    "musicpath" => Value(obj,"musicSha256"),
                    "logopath" => Value(obj,"logoSha256"),
                    "imagepath" => Value(obj,"imageSha256"),
                    "srtpath" => Value(obj,"srtSha256"),
                    "path" or "framepath" => Value(obj,"sha256") ?? Value(obj,"Sha256"),
                    _ => null
                };
                obj[key] = map(path, sha);
            }
            else Walk(value, map, translation);
        }
    }

    private static Func<string, bool> PrivateFolders(string root)
    {
        var project = Path.GetDirectoryName(Path.TrimEndingDirectorySeparator(Path.GetFullPath(root)))!;
        var privateRoots = new[] { root, Path.Combine(root,"data"), project }
            .SelectMany(baseDir => new[] { "logs","diagnostics","models","runtime" }
                .Select(folder => Path.GetFullPath(Path.Combine(baseDir,folder)))).ToArray();
        return path => privateRoots.Any(folder =>
            path.Equals(folder,StringComparison.OrdinalIgnoreCase) ||
            path.StartsWith(folder + Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase));
    }

    private void Gather(string root, CancellationToken stop, List<HanhuaJob> comicReceipts, string? comicPackRoot,
        Dictionary<string, string>? confirmed = null)
    {
        var expected = confirmed ?? new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
        var paths = new Dictionary<string,int>(StringComparer.OrdinalIgnoreCase);
        var comicPages = new ComicSelection(root, comicPackRoot, comicReceipts, stop);
        string Remember(string path, string? sha, PathUse use = PathUse.File)
        {
            if (!string.IsNullOrWhiteSpace(sha))
            {
                Require(IsDigest(sha));
                if (expected.TryGetValue(path, out var saved)) Require(saved == sha.ToLowerInvariant());
                expected[path] = sha.ToLowerInvariant();
            }
            return path;
        }
        foreach (var (name, doc) in _catalog.Documents) Walk(doc, Remember, name is Jobs or Translations);
        var isPrivate = PrivateFolders(root);
        var external = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
        string Exclude(string path)
        {
            if (!external.TryGetValue(path, out var index))
            {
                index = _catalog.Assets.Count;
                Require(index < MaxFiles);
                external.Add(path,index);
                _catalog.Assets.Add(new("external", expected.GetValueOrDefault(path), 0, AssetState.Excluded));
            }
            return "ref:" + index;
        }
        string Include(string path, string? sha, PathUse use = PathUse.File,
            string? imageId = null, bool material = false, int? parent = null)
        {
            stop.ThrowIfCancellationRequested();
            if (use == PathUse.External) return Exclude(path);
            var pages = use == PathUse.ImagePages;
            var local = Path.IsPathFullyQualified(path) && !path.StartsWith(@"\\") && !path.StartsWith("//");
            var name = Path.GetFileName(Path.TrimEndingDirectorySeparator(path));
            var full = local && (pages || Allowed(name)) ? Plain(path) : null;
            if (full != null && isPrivate(full)) return Exclude(path);
            var folder = pages && full != null && Directory.Exists(full);
            var pageFile = HanhuaCatchUp.ImageSuffixes.Contains(Path.GetExtension(name));
            if (pages && !folder && !pageFile && (full == null || File.Exists(full) || Allowed(name))) return Exclude(path);
            if (!pages && full != null && Directory.Exists(full)) return Exclude(path);
            if (pages && pageFile && !folder && full != null)
            {
                if (!comicPages.Include(full, true, out var original)) return Exclude(path);
                sha ??= original;
            }
            if (parent == null && paths.TryGetValue(path, out var index))
                return !pages && Assets[index].Folder ? Exclude(path) : "ref:" + index;
            index = _catalog.Assets.Count;
            Require(index < MaxFiles);
            if (parent == null) paths.Add(path, index);
            if (folder)
            {
                _catalog.Assets.Add(new(SafeName(name) ? name : "pages", null, 0, AssetState.Included, Folder:true));
                foreach (var page in Directory.EnumerateFiles(full!))
                {
                    stop.ThrowIfCancellationRequested();
                    if (HanhuaCatchUp.ImageSuffixes.Contains(Path.GetExtension(page)) && Allowed(Path.GetFileName(page))
                        && comicPages.Include(page, false, out var original))
                        Include(page, original, parent:index);
                }
                if (_catalog.Assets.Count == index + 1 && comicPages.EmptyFolder(full!) is { } empty)
                    _catalog.Assets[index] = new(Assets[index].Name, null, 0, empty);
                return "ref:" + index;
            }
            var hash = expected.GetValueOrDefault(path) ?? sha?.ToLowerInvariant();
            var status = pages && full != null ? AssetState.Missing : AssetState.Excluded;
            long length = 0;
            if (Allowed(name) && full != null)
            {
                status = AssetState.Missing;
                if (File.Exists(full))
                {
                    using var stream = File.OpenRead(full);
                    var actual = Transfer(stream, null, stream.Length, stop);
                    if (hash != null && hash != actual) status = AssetState.Changed;
                    else
                    {
                        hash = actual;
                        length = stream.Length;
                        _local.Add(index, full);
                        status = AssetState.Included;
                    }
                }
            }
            _catalog.Assets.Add(new(SafeName(name) ? name : "external", hash, length, status, imageId, material, Parent:parent));
            return "ref:" + index;
        }
        var store = new ImageSessionStore(root);
        foreach (var (id, sha, suffix) in InternalImages().Distinct())
        {
            var path = id != null ? Path.ChangeExtension(store.Output(id),suffix) : store.AssetPath(sha!);
            Remember(path, sha);
            Include(path, sha, imageId:id, material:id == null);
        }
        foreach (var (name, doc) in _catalog.Documents)
            Walk(doc, (path, sha, use) => Include(path, sha, use), name is Jobs or Translations);
        if (Kind == ArchiveKind.Library) GatherDocuments(root, isPrivate, stop);
        GatherComics(root, comicPackRoot, comicReceipts, paths, stop);
    }

    private string Destination(string data, int index)
    {
        var a = Assets[index];
        if (a.Parent is { } folder) return Path.Combine(Destination(data, folder), a.Name);
        if (a.Folder && _catalog.Comics?.Any(book => book.Output == index) == true)
            return Path.Combine(ComicWork(data, index), "out");
        if (a.Folder) return Path.Combine(data,"portable-pages",index.ToString("D6"));
        if (a.ImageId != null) return Path.Combine(data, "generated-images", a.Name);
        if (a.Material) return Path.Combine(data, "image-materials", a.Sha256 + ".png");
        return Path.Combine(data, "portable-media", index.ToString("D6"),
            a.Available || Allowed(a.Name) ? a.Name : "unavailable");
    }

    // The preview checks the physical stamp before showing an image. A verified
    // copy gets the time of its own file, never a timestamp from the other disk.
    private void RefreshImageStamps(Dictionary<string,JsonObject> records, string data)
    {
        if (!records.TryGetValue(Pictures, out var library)) return;
        var pictures = _catalog.Assets.Where(a => a.ImageId != null && a.Available && a.Name == a.ImageId + ".png")
            .ToDictionary(a => a.ImageId!);
        foreach (var entry in Entries(library, Pictures))
        {
            var image = entry.Row;
            if (!pictures.TryGetValue(Value(image,"id")!, out var asset)) continue;
            var receipt = image!["local"] ?? image["result"];
            if (receipt == null) continue;
            var file = new FileInfo(Path.Combine(data, "generated-images", asset.Name));
            Require(file.Exists && file.Length == asset.Bytes);
            receipt["sha256"] = asset.Sha256;
            receipt["length"] = file.Length;
            receipt["modifiedTicks"] = file.LastWriteTimeUtc.Ticks;
        }
    }

    private void ValidateRecords()
    {
        CheckScope();
        PrepareRecords(null);
    }

    private Dictionary<string,JsonObject> PrepareRecords(string? data)
    {
        var result = new Dictionary<string,JsonObject>();
        var seen = new HashSet<int>();
        int Resolve(string token)
        {
            if (!token.StartsWith("ref:", StringComparison.Ordinal) || !int.TryParse(token.AsSpan(4), out var i)
                || i < 0 || i >= Assets.Count || token != "ref:" + i) throw new InvalidDataException();
            seen.Add(i);
            return i;
        }
        var generated = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
        for (int i = 0; i < Assets.Count; i++)
        {
            var a = Assets[i];
            if (a.ImageId == null && !a.Material) continue;
            Require(a.Name.EndsWith(".png",StringComparison.OrdinalIgnoreCase));
            if (a.ImageId != null)
                Require(a.Name == a.ImageId + ".png" || a.Name == a.ImageId + ".mask.png" || a.Name == a.ImageId + ".raw.png");
            Require(generated.TryAdd(a.ImageId == null ? a.Sha256! : a.Name, i));
        }
        foreach (var (id, hash, suffix) in InternalImages())
        {
            Require(generated.TryGetValue(id == null ? hash!.ToLowerInvariant() : id + suffix, out var index));
            Require(hash == null || Assets[index].Sha256 == hash.ToLowerInvariant());
            seen.Add(index);
        }
        Require(generated.Values.All(seen.Contains));
        foreach (var (name, doc) in _catalog.Documents)
        {
            // Older v1 exports used a ref to an excluded work directory. Account
            // for the slot without making it a new checkpoint or reading files.
            if (name is Jobs or Translations)
                foreach (var item in Entries(doc,name))
                {
                    var prior = name == Jobs ? Value(item.Row,"work_path") : Value(item.Row["ResultProgress"],"WorkPath");
                    if (!string.IsNullOrWhiteSpace(prior))
                        Require(Assets[Resolve(prior)] is { State:AssetState.Excluded, Parent:null, ImageId:null, Material:false });
                }
            var safe = Normalize(name, doc, restoring: data != null);
            Walk(safe, (token, sha, use) =>
            {
                var i = Resolve(token);
                Require(string.IsNullOrEmpty(sha) || sha.ToLowerInvariant() == Assets[i].Sha256);
                var asset = Assets[i];
                Require(asset.Parent == null && (!asset.Folder || use == PathUse.ImagePages));
                if (use == PathUse.External) Require(asset.State == AssetState.Excluded);
                if (use == PathUse.ImagePages && asset.Available)
                    Require(HanhuaCatchUp.ImageSuffixes.Contains(Path.GetExtension(asset.Name)));
                return data == null ? token : Destination(data, i);
            }, name is Jobs or Translations);
            result.Add(name, safe);
        }
        var pageKeys = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        for (var i = 0; i < Assets.Count; i++)
            if (Assets[i].Parent is { } folder)
            {
                Require(seen.Contains(folder) && pageKeys.Add(folder + "/" + Assets[i].Name));
                seen.Add(i);
            }
        CheckDocumentRecords(seen);
        BindComics(result, data, seen);
        Require(seen.Count == Assets.Count);
        return result;
    }
}
