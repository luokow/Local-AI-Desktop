using System.IO.Compression;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

public sealed partial class PortableArchive
{
    // Optional v1 extension. Only stable identity, source evidence and editable state
    // cross the boundary. The source slot is never a caller-supplied filename or path.
    private sealed record DocumentSet(int Version, List<PackedTask> Tasks, List<PackedCorrection> Corrections);
    private sealed record PackedTask(string Id, string Digest, string Layout, int Count, DateTimeOffset Created,
        [property: JsonRequired] int Asset, DocumentEdit[] Edits);
    private sealed record PackedCorrection(string Id, string Version, [property: JsonRequired] int Asset, LibraryEdit[] Edits);

    private static bool DocumentDigest(string? value) => IsDigest(value) && value == value!.ToUpperInvariant();

    private static HashSet<int> DocumentSlots(Catalog data)
    {
        var slots = new HashSet<int>();
        if (data.SavedDocuments is not { } set) return slots;
        Require(data.Kind == ArchiveKind.Library && data.Model == null && set.Version == 1 &&
            set.Tasks is {Count: <= MaxFiles} && set.Corrections is {Count: <= 256} &&
            set.Tasks.Count + set.Corrections.Count > 0);
        foreach (var task in set.Tasks) Require(task != null && slots.Add(task.Asset));
        foreach (var item in set.Corrections) Require(item != null && slots.Add(item.Asset));
        Require(slots.All(i => i >= 0 && i < data.Assets.Count));
        return slots;
    }

    private static bool HasDocumentStore(string data)
    {
        var library = Plain(Path.Combine(data,"document-library","last.json"));
        var tasks = Plain(Path.Combine(data,"document-translations"));
        return File.Exists(library) || Directory.Exists(tasks) && Directory.EnumerateDirectories(tasks).Any(dir =>
            Guid.TryParseExact(Path.GetFileName(dir),"N",out _) && File.Exists(Plain(Path.Combine(dir,"task.json"))));
    }

    private static IEnumerable<ArchiveRow> CurrentDocumentRows(string root)
    {
        long budget = MaxIndex;
        void Account(int count) => Require((budget -= count) >= 0);
        foreach (var task in new DocumentTranslationStore(root).List(MaxFiles,Account,default))
            yield return new("document",task.Id,Path.GetFileName(task.Original),task.Created);
        foreach (var item in DocumentLibrary.SavedCorrections(root,Account,default))
            yield return new("correction",item.Id,Path.GetFileName(item.Path),null);
    }

    private IEnumerable<ArchiveRow> DocumentRows()
    {
        if (_catalog.SavedDocuments is not { } set) yield break;
        foreach (var task in set.Tasks)
            yield return new ArchiveRow("document",task.Id,Assets[task.Asset].Name,task.Created) { DocumentAsset = task.Asset };
        foreach (var item in set.Corrections)
            yield return new ArchiveRow("correction",item.Id,Assets[item.Asset].Name,null) { DocumentAsset = item.Asset };
    }

    private void GatherDocuments(string root, Func<string,bool> isPrivate, CancellationToken stop)
    {
        var set = new DocumentSet(1,[],[]);
        long budget = MaxIndex;
        void Account(int count)
        {
            stop.ThrowIfCancellationRequested();
            Require((budget -= count) >= 0);
        }
        int Source(string path, string name, string digest, bool excluded, LibraryEdit[]? corrections = null)
        {
            stop.ThrowIfCancellationRequested();
            int index = _catalog.Assets.Count;
            Require(index < MaxFiles && SafeName(name) && DocumentDigest(digest));
            var state = AssetState.Missing;
            long length = 0;
            if (excluded || isPrivate(path)) state = AssetState.Excluded;
            else
            {
                try
                {
                    var local = LocalDocumentFiles.CheckPath(path);
                    using var stream = File.OpenRead(local);
                    Require(stream.Length <= DocumentTranslationStore.SourceLimit);
                    var actual = Transfer(stream,null,stream.Length,stop).ToUpperInvariant();
                    if (actual != digest && corrections?.Any(e=>e.Version==actual) != true) state = AssetState.Changed;
                    else
                    {
                        // The same path may have been edited through several different scans.
                        // Only a version with a saved correction may supply replacement bytes.
                        digest = actual;
                        state = AssetState.Included;
                        length = stream.Length;
                        _local.Add(index,local);
                    }
                }
                catch (FileNotFoundException) { }
                catch (DirectoryNotFoundException) { }
            }
            _catalog.Assets.Add(new(name,digest.ToLowerInvariant(),length,state));
            return index;
        }

        foreach (var task in new DocumentTranslationStore(root).List(MaxFiles-Assets.Count,Account,stop))
        {
            stop.ThrowIfCancellationRequested();
            Require(task.Version == 1);
            var dir = Plain(Path.Combine(root,"data","document-translations",task.Id));
            var lease = Plain(Path.Combine(dir,"edit.lock"));
            using var held = File.Exists(lease) ? File.Open(lease,FileMode.Open,FileAccess.Read,FileShare.None) : null;
            var rows = DocumentTranslation.ReadEdits(dir,task,Account);
            DocumentTranslation.ValidateEdits(rows,null);
            // A profile's user-defined alias can itself contain an address or a secret.
            // Keep evidence that a local request was attempted, never a reusable target.
            for (int i = 0; i < rows.Length; i++)
                if (rows[i].Delivery != DocumentDelivery.Unsent) rows[i] = rows[i] with { Model = "Local" };
            int asset = Source(Path.Combine(dir,"source.bin"),Path.GetFileName(task.Original),task.Digest,
                task.SourceExcluded || isPrivate(task.Original));
            set.Tasks.Add(new(task.Id,task.Digest,task.Layout,task.Count,task.Created,asset,rows));
        }
        foreach (var item in DocumentLibrary.SavedCorrections(root,Account,stop))
        {
            int asset = Source(item.Path,Path.GetFileName(item.Path),item.Version,item.SourceExcluded,item.Edits);
            // A correction contains the original sentence and sometimes a chapter heading.
            // For protected app directories keep only the user's own edits for comparison.
            var edits = Assets[asset].State == AssetState.Excluded
                ? item.Edits.Where(e=>!e.Ocr).Select(e=>e with { Original="", Location=$"#{e.Index+1}" }).ToArray()
                : item.Edits;
            set.Corrections.Add(new(item.Id,Assets[asset].Sha256!.ToUpperInvariant(),asset,edits));
        }
        if (set.Tasks.Count + set.Corrections.Count == 0) return;
        _catalog.SavedDocuments = set;
        CheckDocumentRecords([]);
        VerifyDocumentSources(null,stop);
    }

    private void CheckDocumentRecords(HashSet<int> seen)
    {
        if (_catalog.SavedDocuments is not { } set) return;
        var ids = new HashSet<string>(StringComparer.Ordinal);
        foreach (int index in DocumentSlots(_catalog))
        {
            var asset = Assets[index];
            Require(seen.Add(index) && asset is { Folder:false, Parent:null, ImageId:null, Material:false } &&
                SafeName(asset.Name) && (!asset.Available || asset.Bytes is > 0 and <= DocumentTranslationStore.SourceLimit));
        }
        foreach (var task in set.Tasks)
        {
            var asset = Assets[task.Asset];
            Require(Guid.TryParseExact(task.Id,"N",out var id) && id.ToString("N") == task.Id && ids.Add(task.Id)
                && task.Created != default && DocumentDigest(task.Digest) && DocumentDigest(task.Layout)
                && asset.Sha256 == task.Digest.ToLowerInvariant() && task.Count is > 0 and <= DocumentFile.PartLimit
                && task.Edits?.Length == task.Count && Path.GetExtension(asset.Name).ToLowerInvariant() is ".txt" or ".md" or ".markdown" or ".docx");
            DocumentTranslation.ValidateEdits(task.Edits,null);
            foreach (var row in task.Edits)
            {
                Require(row.Model is "" or "Local" && (row.Edited ? row.Draft.Length > 0 :
                    row.Draft.Length == 0 || row.Delivery == DocumentDelivery.Received));
                try { System.Xml.XmlConvert.VerifyXmlChars(row.Draft); }
                catch (System.Xml.XmlException ex) { throw new InvalidDataException("Invalid document draft.",ex); }
            }
        }
        long total = 0;
        foreach (var item in set.Corrections)
        {
            var asset = Assets[item.Asset];
            Require(DocumentDigest(item.Id) && ids.Add(item.Id) && DocumentDigest(item.Version) &&
                asset.Sha256 == item.Version.ToLowerInvariant() && (LocalDocumentReader.Supports(asset.Name) ||
                LocalDocumentReader.IsScan(asset.Name)) && item.Edits != null && (total += asset.Bytes) <= 128L*1024*1024);
            if (asset.State == AssetState.Excluded && item.Edits.Length == 0) continue;
            DocumentLibrary.ValidateCorrections(item.Edits);
            if (asset.State == AssetState.Excluded)
                Require(item.Edits.All(e=>!e.Ocr && e.Original.Length==0 && e.Location==$"#{e.Index+1}"));
            else Require(item.Edits.Any(e=>e.Version==item.Version));
            Require(JsonSerializer.SerializeToUtf8Bytes(item.Edits).Length <= 8*1024*1024);
        }
    }

    private void VerifyRelinkedDocuments(CancellationToken stop)
    {
        // A prior relink may already be embedded in a saved archive. Combine those
        // bytes with the new local matches when checking the complete restored set.
        CheckDocumentRecords([]);
        using var zip = _package == null ? null : Open(_package);
        if (zip != null) Require(VerifyIndex(zip).Name==_indexName);
        VerifyDocumentSources(zip,stop);
    }

    private void VerifyDocumentSources(ZipArchive? zip, CancellationToken stop)
    {
        if (_catalog.SavedDocuments is not { } set) return;
        byte[]? ReadSource(int index)
        {
            stop.ThrowIfCancellationRequested();
            var asset = Assets[index];
            if (!asset.Available) return null;
            using var input = _local.TryGetValue(index,out var path)
                ? File.OpenRead(LocalDocumentFiles.CheckPath(path))
                : zip?.GetEntry(Blob(asset))?.Open() ?? throw new InvalidDataException();
            var bytes = Bytes(input,asset.Bytes);
            Require(Digest(bytes)==asset.Sha256);
            return bytes;
        }
        foreach (var task in set.Tasks)
        {
            if (ReadSource(task.Asset) is not { } bytes) continue;
            var file = DocumentFile.Parse(Assets[task.Asset].Name,bytes,task.Layout);
            Require(file.Layout==task.Layout && file.Parts.Count==task.Count);
            DocumentTranslation.ValidateEdits(task.Edits,file);
        }
        long total = 0;
        foreach (var item in set.Corrections)
        {
            if (ReadSource(item.Asset) is not { } bytes) continue;
            total += DocumentLibrary.CheckCorrectionSource(Assets[item.Asset].Name,item.Version,item.Edits,bytes,stop);
            Require(total <= 8_000_000);
        }
    }

    private Dictionary<int,string> DocumentTargets(string data)
    {
        var paths = new Dictionary<int,string>();
        if (_catalog.SavedDocuments is not { } set) return paths;
        foreach (var item in set.Corrections)
            paths.Add(item.Asset,DocumentLibrary.RestoredFile(data,item.Id,Assets[item.Asset].Name));
        return paths;
    }

    private void RestoreDocuments(string stage, string target, CancellationToken stop)
    {
        if (_catalog.SavedDocuments is not { } set) return;
        foreach (var task in set.Tasks)
        {
            stop.ThrowIfCancellationRequested();
            var dir = Plain(Path.Combine(stage,"document-translations",task.Id));
            Directory.CreateDirectory(dir);
            var asset = Assets[task.Asset];
            var original = Path.Combine(Path.GetDirectoryName(Destination(target,task.Asset))!,asset.Name);
            var info = new DocumentTaskInfo(task.Id,original,task.Digest,task.Layout,task.Count,task.Created,1)
                { SourceExcluded = asset.State == AssetState.Excluded };
            if (asset.Available) File.Copy(Plain(Destination(stage,task.Asset)),Plain(Path.Combine(dir,"source.bin")));
            DocumentTranslation.RestoreEdits(dir,info,task.Edits);
            HanhuaStateFile.Write(Plain(Path.Combine(dir,"task.json")),JsonSerializer.Serialize(info));
            if (asset.Available)
            {
                using var reopened = new DocumentTranslationStore(Path.GetDirectoryName(stage)!).Open(task.Id);
                Require(reopened.Info == info && task.Edits.Select((row,i)=>row==reopened[i]).All(same=>same));
            }
        }
        if (set.Corrections.Count > 0)
            DocumentLibrary.RestoreCorrections(stage,target,set.Corrections.Select(item =>
                new DocumentLibrary.Correction(item.Id,Assets[item.Asset].Name,item.Version,item.Edits,
                    Assets[item.Asset].State==AssetState.Excluded)),stop);
    }
}
