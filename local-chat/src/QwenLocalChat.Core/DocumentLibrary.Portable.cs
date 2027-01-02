using System.Text.Json;

namespace QwenLocalChat.Core;

public sealed partial class DocumentLibrary
{
    internal sealed record Correction(string Id, string Path, string Version, LibraryEdit[] Edits, bool SourceExcluded);
    private const string Restored = "restored";

    public string? RestoredSource => Directory.Exists(Path.Combine(_directory,Restored))
        ? Path.Combine(_directory,Restored) : null;

    private bool IsRestoredFolder(string path) => path.Equals(Path.Combine(_directory,Restored),StringComparison.OrdinalIgnoreCase);

    private static bool IsId(string? value) => value is { Length:64 } && value.All(char.IsAsciiHexDigit) &&
        value == value.ToUpperInvariant();

    private static string RequireRestoredPath(string source, string path)
    {
        var id = Path.GetFileName(Path.GetDirectoryName(path));
        if (!IsId(id) || path != Path.Combine(source,id!,Path.GetFileName(path)) ||
            !(LocalDocumentReader.Supports(path) || LocalDocumentReader.IsScan(path))) throw new InvalidDataException();
        return id!;
    }

    private static readonly JsonSerializerOptions PortableJson = new()
    {
        AllowDuplicateProperties = false, RespectRequiredConstructorParameters = true, RespectNullableAnnotations = true
    };

    // The manifests remember *scans*, not consent to archive the whole folder. Start at
    // nonempty edits, then look up only their owners, including earlier source manifests.
    internal static IEnumerable<Correction> SavedCorrections(string root, Action<int> account, CancellationToken stop)
    {
        var directory = Path.Combine(root,"data","document-library");
        if (!Directory.Exists(directory)) yield break;
        LocalDocumentFiles.CheckPath(directory,true);
        var pending = new Dictionary<string,LibraryEdit[]>();
        var manifests = new List<string>();
        foreach (var path in Directory.EnumerateFiles(directory,"*.json"))
        {
            stop.ThrowIfCancellationRequested();
            var stem = Path.GetFileNameWithoutExtension(path);
            if (stem == "last" || stem.StartsWith("source-",StringComparison.Ordinal) && IsId(stem[7..]))
            {
                if (manifests.Count >= 32000) throw new InvalidDataException();
                manifests.Add(path);
                continue;
            }
            if (!IsId(stem)) continue;
            var bytes = LocalDocumentFiles.Read(path,MaxRecordSize);
            account(bytes.Length);
            var edits = JsonSerializer.Deserialize<LibraryEdit[]>(bytes,PortableJson) ?? throw new InvalidDataException();
            if (edits.Length == 0) continue;
            ValidateCorrections(edits);
            if (pending.Count >= 256 || !pending.TryAdd(stem,edits)) throw new InvalidDataException();
        }

        manifests.Sort(StringComparer.Ordinal);
        // Picking one restored file updates last.json, but must not move it to the
        // front or replace its archive identity with a hash of the new machine's path.
        var restored = Path.Combine(directory,Restored);
        var list = Path.Combine(directory,"source-"+Id(restored)+".json");
        if (manifests.Remove(list)) manifests.Insert(0,list);
        foreach (var path in manifests)
        {
            if (pending.Count == 0) yield break;
            stop.ThrowIfCancellationRequested();
            var bytes = LocalDocumentFiles.Read(path,MaxRecordSize);
            account(bytes.Length);
            var source = JsonSerializer.Deserialize<Manifest>(bytes,PortableJson) ?? throw new InvalidDataException();
            if (!Path.IsPathFullyQualified(source.Source) || Path.GetFileName(path) != "last.json" &&
                Path.GetFileName(path) != "source-" + Id(source.Source) + ".json") throw new InvalidDataException();
            foreach (var file in source.Files)
            {
                if (file == null) throw new InvalidDataException();
                var key = Id(file.Path);
                if (!pending.Remove(key,out var edits)) continue;
                if (!Path.IsPathFullyQualified(file.Path) || file.Path != Path.GetFullPath(file.Path) ||
                    (source.Folder ? !file.Path.StartsWith(source.Source + Path.DirectorySeparatorChar,StringComparison.Ordinal)
                                   : file.Path != source.Source)) throw new InvalidDataException();
                // Never silently include a replacement that was scanned but not corrected.
                var version = edits.Any(e=>e.Version==file.Version) ? file.Version : edits[^1].Version;
                var identity = string.Equals(Path.GetDirectoryName(Path.GetDirectoryName(file.Path)),restored,
                    StringComparison.OrdinalIgnoreCase) ? RequireRestoredPath(restored,file.Path) : key;
                yield return new(identity,file.Path,version,edits,file.SourceExcluded);
            }
        }
        // An orphan edit has no safe filename or content binding. Do not report a full backup.
        if (pending.Count != 0) throw new InvalidDataException();
    }

    internal static void ValidateCorrections(LibraryEdit[] edits)
    {
        if (edits.Length == 0) throw new InvalidDataException();
        var seen = new HashSet<(string Version,int Index,bool Ocr,string Location,string Original)>();
        foreach (var e in edits)
        {
            if (e == null || !IsId(e.Version) || e.Index is < 0 or >= 20000 || string.IsNullOrWhiteSpace(e.Location)
                || e.Location.Length > 256 || e.Original == null || e.Original.Length > ChatAttachmentPolicy.MaximumMaxCharsPerFile
                || string.IsNullOrWhiteSpace(e.Text) || e.Text.Length > ChatAttachmentPolicy.MaximumMaxCharsPerFile
                || e.Text.Contains('\0') || e.Ocr && e.Original.Length > 0 ||
                !seen.Add((e.Version,e.Index,e.Ocr,e.Location,e.Original))) throw new InvalidDataException();
        }
    }

    internal static long CheckCorrectionSource(string name, string version, LibraryEdit[] edits, byte[] bytes, CancellationToken stop)
    {
        // The reader selects text parts. A portable copy also carries the other Office parts.
        if (OfficeDocumentText.Supports(name)) DocumentFile.CheckOfficeSnapshot(bytes);
        var parts = LocalDocumentReader.Extract(name,bytes,stop);
        var item = Apply(new(name,"",version,LibraryStatus.Unchanged,parts,edits));
        foreach (var e in edits.Where(e=>e.Version==version))
        {
            var part = item.Parts.ElementAtOrDefault(e.Index);
            if (part?.Location != e.Location || (e.Ocr ? !part.IsOcr || part.Text != e.Text : part.Text != e.Original))
                throw new InvalidDataException();
        }
        return parts.Sum(p => p.Location.Length+p.Text.Length+80L);
    }

    internal static string RestoredFile(string data, string identity, string name) =>
        Path.Combine(data,"document-library",Restored,identity,name);

    internal static void RestoreCorrections(string stage, string target, IEnumerable<Correction> corrections, CancellationToken stop)
    {
        var directory = Path.Combine(stage,"document-library");
        Directory.CreateDirectory(Path.Combine(directory,Restored));
        var entries = new List<Entry>();
        foreach (var item in corrections)
        {
            stop.ThrowIfCancellationRequested();
            // IDs in the editable store belong to the final path, never to the staging folder.
            var path = RestoredFile(target,item.Id,Path.GetFileName(item.Path));
            Save(Path.Combine(directory,Id(path)+".json"),JsonSerializer.SerializeToUtf8Bytes(item.Edits),false);
            entries.Add(new(path,item.Version) { SourceExcluded = item.SourceExcluded });
        }
        var source = Path.Combine(target,"document-library",Restored);
        var bytes = JsonSerializer.SerializeToUtf8Bytes(new Manifest(source,true,entries));
        Save(Path.Combine(directory,"source-"+Id(source)+".json"),bytes,false);
        Save(Path.Combine(directory,"last.json"),bytes,false);
    }
}
