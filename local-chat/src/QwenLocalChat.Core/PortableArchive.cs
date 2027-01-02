using System.IO.Compression;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

public enum ArchiveKind { Work, Library, Picture, History }
public enum AssetState { Included, Missing, Changed, Excluded, Reconnected }
public sealed record ArchiveAsset(string Name, string? Sha256, long Bytes, AssetState State, string? ImageId = null, bool Material = false, bool Folder = false, int? Parent = null)
{
    [JsonIgnore] public bool Available => !Folder && State is AssetState.Included or AssetState.Reconnected;
}

public enum ArchiveLocation { Active, Archived, RecycleBin }
public sealed record ArchiveRow(string Area, string Id, string Title, DateTimeOffset? Updated, bool NeedsConnection = false)
{
    public ArchiveLocation Location { get; init; }
    public int? DocumentAsset { get; init; }
}

// Nothing from an archive is ever extracted under its ZIP entry name. All destinations
// are derived from the validated model and the new, private workspace root.
public sealed partial class PortableArchive
{
    private const int MaxIndex = 64 * 1024 * 1024;
    private const long MaxContent = 64L * 1024 * 1024 * 1024;
    private const int MaxFiles = 32000;
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web)
    {
        AllowDuplicateProperties = false,
        UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow,
        Converters = { new JsonStringEnumConverter<ArchiveKind>(), new JsonStringEnumConverter<AssetState>() }
    };
    private sealed record Link(string Document, string Id);
    private sealed record Catalog(int Version, ArchiveKind Kind, DateTimeOffset Created, string? Model,
        Dictionary<string, JsonObject> Documents, List<ArchiveAsset> Assets, List<Link> Connections)
    {
        [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
        public List<ComicAlbum>? Comics { get; set; }
        [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
        public DocumentSet? SavedDocuments { get; set; }
        [JsonIgnore] public bool HasRecords => Documents != null && (Documents.Count > 0 || SavedDocuments != null);
    }
    private readonly Catalog _catalog;
    private readonly Dictionary<int, string> _local = [];
    private readonly string? _package;
    private readonly string? _indexName;
    private PortableArchive(Catalog catalog, string? package = null, string? indexName = null)
        => (_catalog, _package, _indexName) = (catalog, package, indexName);

    public ArchiveKind Kind => _catalog.Kind;
    public string? Model => _catalog.Model;
    public DateTimeOffset Created => _catalog.Created;
    public int Disconnected => _catalog.Connections.Count;
    public IReadOnlyList<ArchiveAsset> Assets => _catalog.Assets.AsReadOnly();
    public long TotalBytes => Assets.Where(a => a.Available).Sum(a => a.Bytes);

    private static string Digest(byte[] data) => Convert.ToHexStringLower(SHA256.HashData(data));
    private static bool IsDigest(string? value) => value is { Length: 64 } && value.All(char.IsAsciiHexDigit);
    private static void Require([System.Diagnostics.CodeAnalysis.DoesNotReturnIf(false)] bool ok)
    {
        if (!ok) throw new InvalidDataException("Invalid or incomplete Local AI archive.");
    }

    private static string Plain(string path)
    {
        Require(Path.IsPathFullyQualified(path) && !path.StartsWith(@"\\") && !path.StartsWith("//")
            && !path[2..].Contains(':') && !path.Split('\\', '/').Any(p => p is "." or ".."));
        var full = Path.GetFullPath(path);
        for (string? current = full; current != null; current = Path.GetDirectoryName(current))
        {
            try { Require((File.GetAttributes(current) & FileAttributes.ReparsePoint) == 0); }
            catch (FileNotFoundException) { }
            catch (DirectoryNotFoundException) { }
        }
        return full;
    }

    private static bool Reserved(string name)
    {
        var stem = name.Split('.')[0].TrimEnd().ToUpperInvariant();
        return stem is "CON" or "PRN" or "AUX" or "NUL" or "CONIN$" or "CONOUT$" ||
            stem.Length == 4 && (stem.StartsWith("COM") || stem.StartsWith("LPT")) && "0123456789¹²³".Contains(stem[3]);
    }

    private static bool SafeName(string name) => !string.IsNullOrWhiteSpace(name) && name.Length <= 240 && !Reserved(name) &&
        name.IndexOfAny(Path.GetInvalidFileNameChars()) == -1 && !name.Contains('/') && !name.Contains('\\') &&
        !name.Contains(':') && !name.EndsWith(' ') && !name.EndsWith('.') && name.All(c => !char.IsControl(c));

    private static bool Allowed(string name) => SafeName(name) && Path.GetExtension(name).ToLowerInvariant() is
        ".png" or ".jpg" or ".jpeg" or ".webp" or ".bmp" or ".gif" or ".mp4" or ".mov" or ".mkv" or ".webm"
        or ".avi" or ".wav" or ".mp3" or ".m4a" or ".flac" or ".ogg" or ".aac" or ".srt" or ".vtt"
        or ".txt" or ".md" or ".pdf" or ".csv";

    private static string Transfer(Stream source, Stream? dest, long length, CancellationToken stop)
    {
        Require(length is >= 0 and <= MaxContent);
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        var block = new byte[81920];
        var remaining = length;
        while (remaining > 0)
        {
            stop.ThrowIfCancellationRequested();
            var count = (int)Math.Min(block.Length, remaining);
            source.ReadExactly(block.AsSpan(0, count));
            if (remaining == length && count >= 2) Require(block[0] != 77 || block[1] != 90);
            hash.AppendData(block, 0, count);
            dest?.Write(block, 0, count);
            remaining -= count;
        }
        Require(source.ReadByte() == -1);
        return Convert.ToHexStringLower(hash.GetHashAndReset());
    }

    private static string Blob(ArchiveAsset item) => "assets/" + item.Sha256;
    private static byte[] Bytes(Stream input, long length)
    {
        Require(length is > 0 and <= MaxIndex);
        var bytes = new byte[(int)length];
        input.ReadExactly(bytes);
        Require(input.ReadByte() == -1);
        return bytes;
    }

    private static ZipArchive Open(string file)
    {
        using (var check = File.OpenRead(Plain(file))) Require(check.Length <= MaxContent + MaxIndex * 2L);
        return ZipFile.OpenRead(file);
    }

    private static (string Name, Catalog Data) VerifyIndex(ZipArchive zip)
    {
        Require(zip.Entries.Count is > 0 and <= MaxFiles + 1);
        var index = zip.Entries[0];
        using var stream = index.Open();
        var bytes = Bytes(stream, index.Length);
        var key = "index/" + Digest(bytes) + ".json";
        Require(index.FullName == key);
        var data = JsonSerializer.Deserialize<Catalog>(bytes, Json) ?? throw new InvalidDataException();
        Require(data.Version == 1 && Enum.IsDefined(data.Kind) && data.Assets is { Count: <= MaxFiles }
            && data.HasRecords && data.Created != default && data.Connections != null);
        var expected = new HashSet<string>(StringComparer.Ordinal) { key };
        long total = 0;
        var documentSlots = DocumentSlots(data);
        for (int i = 0; i < data.Assets.Count; ++i)
        {
            var a = data.Assets[i];
            Require(a != null && SafeName(a.Name) && Enum.IsDefined(a.State) && a.Bytes is >= 0 and <= MaxContent
                && (a.Sha256 == null || IsDigest(a.Sha256)) && (a.ImageId == null || Guid.TryParseExact(a.ImageId, "N", out _))
                && (!a.Material || a.ImageId == null && IsDigest(a.Sha256) && a.Name == a.Sha256 + ".png"));
            Require((!a.Folder || a.ImageId == null && !a.Material && a.Sha256 == null && a.Parent == null && a.State == AssetState.Included)
                && (a.Parent == null || a.Parent >= 0 && a.Parent < data.Assets.Count && data.Assets[a.Parent.Value] is { Folder: true }
                    && a.ImageId == null && !a.Material && !a.Folder && HanhuaCatchUp.ImageSuffixes.Contains(Path.GetExtension(a.Name))));
            if (!a.Available) { Require(a.Bytes == 0); continue; }
            Require((Allowed(a.Name) || documentSlots.Contains(i) && LocalDocumentReader.Supports(a.Name)) && IsDigest(a.Sha256));
            Require(zip.GetEntry(Blob(a))?.Length == a.Bytes);
            Require((total += a.Bytes) <= MaxContent);
            expected.Add(Blob(a));
        }
        foreach (var entry in zip.Entries)
            Require(expected.Remove(entry.FullName) && (entry.ExternalAttributes & (int)FileAttributes.ReparsePoint) == 0
                && ((entry.ExternalAttributes >> 16) & 0xf000) is 0 or 0x8000);
        Require(expected.Count == 0);
        return (key, data);
    }

    public static PortableArchive Read(string path, CancellationToken stop = default)
    {
        stop.ThrowIfCancellationRequested();
        using var zip = Open(path);
        PortableArchive result;
        try
        {
            var (key, data) = VerifyIndex(zip);
            result = new PortableArchive(data, path, key);
            result.CheckKind(path);
            result.ValidateRecords();
            Require(result.Rows().Count(r => r.NeedsConnection) == data.Connections.Count);
        }
        catch (Exception e) when (e is ArgumentException or FormatException or InvalidOperationException or OverflowException)
        {
            throw new InvalidDataException("Invalid archive record.",e);
        }
        foreach (var a in result.Assets.Where(a => a.Available).DistinctBy(Blob))
        {
            var entry = zip.GetEntry(Blob(a))!;
            using var input = entry.Open();
            Require(Transfer(input, null, a.Bytes, stop) == a.Sha256);
        }
        result.VerifyDocumentSources(zip, stop);
        stop.ThrowIfCancellationRequested();
        return result;
    }

    private void CopyAsset(int index, ZipArchive? zip, Stream output, CancellationToken stop)
    {
        var item = Assets[index];
        using var input = _local.TryGetValue(index, out var local) ? File.OpenRead(Plain(local))
            : zip?.GetEntry(Blob(item))?.Open() ?? throw new InvalidDataException();
        Require(Transfer(input, output, item.Bytes, stop) == item.Sha256);
    }

    public void Write(string path, CancellationToken stop = default, DateTime? pickerOpenedUtc = null)
    {
        stop.ThrowIfCancellationRequested();
        var file = Plain(path);
        CheckKind(file);
        Require(_package == null && _catalog.HasRecords && Assets.Count <= MaxFiles && TotalBytes <= MaxContent);
        var bytes = JsonSerializer.SerializeToUtf8Bytes(_catalog, Json);
        Require(bytes.Length <= MaxIndex);
        var part = file + "." + Guid.NewGuid().ToString("N") + ".partial";
        using var handle = new FileStream(part, FileMode.CreateNew, FileAccess.Write, FileShare.None);
        try
        {
            using (var zip = new ZipArchive(handle, ZipArchiveMode.Create))
            {
                using (var index = zip.CreateEntry("index/" + Digest(bytes) + ".json").Open()) index.Write(bytes);
                var seen = new HashSet<string>();
                for (int i = 0; i < Assets.Count; i++)
                {
                    if (!Assets[i].Available || !seen.Add(Blob(Assets[i]))) continue;
                    using var dest = zip.CreateEntry(Blob(Assets[i]), CompressionLevel.NoCompression).Open();
                    CopyAsset(i, null, dest, stop);
                }
            }
            Read(part, stop);
            CheckComicRevisions(stop);
            stop.ThrowIfCancellationRequested();
            // Some picker versions reserve a new empty target. Use the same
            // exclusive handle and creation-time checks as board export.
            if (pickerOpenedUtc is { } opened && File.Exists(file))
            {
                ImageBoardExporter.PublishAsync(part,file,opened).GetAwaiter().GetResult();
                Read(file);
            }
            else File.Move(part, file);
        }
        finally { handle.Dispose(); File.Delete(part); }
    }

    public string Restore(string parent, CancellationToken stop = default)
    {
        stop.ThrowIfCancellationRequested();
        using var zip = _package == null ? null : Open(_package);
        if (zip != null) Require(VerifyIndex(zip).Name == _indexName);
        var folder = Plain(parent);
        Require(Directory.Exists(folder));
        var key = Guid.NewGuid().ToString("N");
        var target = Path.Combine(folder, "LocalAI-" + DateTime.Now.ToString("yyyyMMdd-HHmmss") + "-" + key[..8]);
        var stage = Path.Combine(folder, ".restoring-" + key);
        var root = Path.Combine(target, "local-chat");
        var data = Path.Combine(stage, "local-chat", "data");
        Require(!Directory.Exists(stage) && !Directory.Exists(target));
        Directory.CreateDirectory(data);
        try
        {
            var records = PrepareRecords(Path.Combine(root, "data"));
            var documentTargets = DocumentTargets(data);
            for (var i = 0; i < Assets.Count; i++)
            {
                stop.ThrowIfCancellationRequested();
                if (Assets[i].Folder) Directory.CreateDirectory(Plain(Destination(data, i)));
                if (!Assets[i].Available) continue;
                var dest = Plain(documentTargets.GetValueOrDefault(i) ?? Destination(data, i));
                Directory.CreateDirectory(Path.GetDirectoryName(dest)!);
                using var output = new FileStream(dest, FileMode.CreateNew, FileAccess.Write, FileShare.None);
                CopyAsset(i, zip, output, stop);
                output.Flush(true);
            }
            RestoreDocuments(data, Path.Combine(root, "data"), stop);
            RestoreComics(data, Path.Combine(root, "data"), stop);
            RefreshImageStamps(records, data);
            foreach (var (file, document) in records)
            {
                using var output = new FileStream(Path.Combine(data, file), FileMode.CreateNew, FileAccess.Write, FileShare.None);
                JsonSerializer.Serialize(output, document);
                output.Flush(true);
            }
            File.WriteAllText(Path.Combine(stage, "LocalAI-copy.json"), JsonSerializer.Serialize(new { version = 1, created = Created }));
            CheckComicRevisions(stop);
            stop.ThrowIfCancellationRequested();
            Directory.Move(stage, target);
            return root;
        }
        catch
        {
            if (Directory.Exists(stage)) Directory.Delete(stage, true);
            throw;
        }
    }
}
