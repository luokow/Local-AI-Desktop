using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Xml;

namespace QwenLocalChat.Core;

public sealed record DocumentTaskInfo(string Id, string Original, string Digest, string Layout, int Count, DateTimeOffset Created, int Version)
{
    [JsonIgnore] public bool MissingSnapshot { get; init; }
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)] public bool SourceExcluded { get; init; }
}
public sealed record DocumentPart(string Source, string Context, int Paragraph, int Table = 0, int Row = 0, int Cell = 0);
public enum DocumentDelivery { Unsent, Unknown, Received, Invalid }
public sealed record DocumentEdit([property: JsonRequired] int Position,
    [property: JsonRequired] DocumentDelivery Delivery = DocumentDelivery.Unsent,
    [property: JsonRequired] string Draft = "", [property: JsonRequired] bool Edited = false,
    [property: JsonRequired] bool Accepted = false, [property: JsonRequired] string Model = "",
    [property: JsonRequired] bool KeepOriginal = false)
{
    [JsonIgnore] public bool Eligible => Delivery == DocumentDelivery.Unsent && !Edited && !Accepted;
}

public sealed class DocumentTranslationStore(string localChatRoot)
{
    private readonly string _root = Path.GetFullPath(Path.Combine(localChatRoot, "data", "document-translations"));
    internal const int SourceLimit = 16 * 1024 * 1024;

    internal static string LocalPath(string value)
    {
        var path = Path.GetFullPath(value);
        if (OperatingSystem.IsWindows() && (path.StartsWith(@"\\") || path.AsSpan(2).Contains(':') ||
            new DriveInfo(Path.GetPathRoot(path)!).DriveType == DriveType.Network))
            throw new InvalidDataException();
        for (var current = path; current != null; current = Path.GetDirectoryName(current))
            if ((Directory.Exists(current) || File.Exists(current)) &&
                (File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException();
        return path;
    }

    internal static byte[] Read(string path, long limit)
    {
        using var file = File.Open(LocalPath(path), FileMode.Open, FileAccess.Read, FileShare.Read);
        if (file.Length < 1 || file.Length > limit) throw new InvalidDataException();
        var data = new byte[file.Length];
        file.ReadExactly(data);
        return data;
    }

    private string Folder(string id)
    {
        if (!Guid.TryParseExact(id, "N", out var key) || key.ToString("N") != id) throw new InvalidDataException();
        return LocalPath(Path.Combine(_root, id));
    }

    private DocumentTaskInfo Info(string id, Action<int>? account = null)
    {
        var bytes = Read(Path.Combine(Folder(id), "task.json"), 256 * 1024);
        account?.Invoke(bytes.Length);
        var info = JsonSerializer.Deserialize<DocumentTaskInfo>(bytes, DocumentTranslation.StateJson);
        if (info is not { Version: 1, Count: > 0 and <= DocumentFile.PartLimit } || info.Id != id ||
            string.IsNullOrWhiteSpace(info.Original) || !Path.IsPathFullyQualified(info.Original)) throw new InvalidDataException();
        return info;
    }

    public IEnumerable<DocumentTaskInfo> List() => List(int.MaxValue,null,default);

    internal IEnumerable<DocumentTaskInfo> List(int limit, Action<int>? account, CancellationToken stop)
    {
        if (!Directory.Exists(LocalPath(_root))) return [];
        var items = new List<DocumentTaskInfo>();
        foreach (var dir in Directory.EnumerateDirectories(_root))
        {
            stop.ThrowIfCancellationRequested();
            var id = Path.GetFileName(dir);
            if (!Guid.TryParseExact(id, "N", out _)) continue;
            if (items.Count >= limit) throw new InvalidDataException();
            try
            {
                var info = Info(id,account);
                items.Add(info with { MissingSnapshot = !File.Exists(Path.Combine(dir,"source.bin")) });
            }
            catch (Exception e) when (account == null && e is (IOException or InvalidDataException or JsonException or UnauthorizedAccessException))
            {
                items.Add(new(id, "", "", "", 0, DateTimeOffset.MinValue, 0));
            }
        }
        return items.OrderByDescending(i => i.Created);
    }

    public DocumentTranslation Import(string source)
    {
        source = LocalPath(source);
        var bytes = Read(source, SourceLimit);
        var file = DocumentFile.Parse(source, bytes);
        var info = new DocumentTaskInfo(Guid.NewGuid().ToString("N"), source, Convert.ToHexString(SHA256.HashData(bytes)),
            file.Layout, file.Parts.Count, DateTimeOffset.UtcNow, 1);
        var path = Folder(info.Id);
        Directory.CreateDirectory(path);
        using (var snapshot = File.Open(Path.Combine(path, "source.bin"), FileMode.CreateNew, FileAccess.Write, FileShare.None))
        {
            snapshot.Write(bytes);
            snapshot.Flush(true);
        }
        DocumentTranslation.Initialize(path, info);
        HanhuaStateFile.Write(Path.Combine(path, "task.json"), JsonSerializer.Serialize(info));
        return Open(info.Id);
    }

    public DocumentTranslation Open(string id)
    {
        var dir = Folder(id);
        var lease = File.Open(LocalPath(Path.Combine(dir, "edit.lock")), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
        try
        {
            var info = Info(id);
            if (info.SourceExcluded) throw new InvalidDataException();
            var snapshot = Read(Path.Combine(dir, "source.bin"), SourceLimit);
            if (Convert.ToHexString(SHA256.HashData(snapshot)) != info.Digest) throw new InvalidDataException();
            var file = DocumentFile.Parse(info.Original, snapshot, info.Layout);
            if (file.Layout != info.Layout || file.Parts.Count != info.Count) throw new InvalidDataException();
            return new DocumentTranslation(dir, lease, info, file);
        }
        catch { lease.Dispose(); throw; }
    }
}

public sealed partial class DocumentTranslation : IDisposable
{
    // A missing record must never look like permission to re-send. All blocks exist from import.
    private const int BlockSize = 64;
    private sealed record Block(string Id, string Layout, [property: JsonRequired] int First, DocumentEdit[] Rows);
    private readonly string _folder;
    private readonly FileStream _lease;
    private readonly DocumentFile _file;
    private readonly DocumentEdit[] _edits;
    public DocumentTaskInfo Info { get; }
    public IReadOnlyList<DocumentPart> Parts => _file.Parts;
    public DocumentEdit this[int index] => _unsaved?.Position == index ? _unsaved : _edits[index];
    private DocumentEdit? _unsaved;
    public int? UnsavedIndex => _unsaved?.Position;

    // A complete response can arrive while the state file is locked. Keep the text
    // available for review and retry only persistence, never the local model call.
    public void FlushReceipt()
    {
        if (_unsaved is not { } pending) return;
        Commit(pending.Position, pending);
        _unsaved = null;
    }
    private bool _disposed;
    private bool _running;

    private static string StatePath(string folder, int first) =>
        DocumentTranslationStore.LocalPath(Path.Combine(folder, $"state-{first}.json"));

    private static void Write(string folder, DocumentTaskInfo info, int first, DocumentEdit[] rows)
        => HanhuaStateFile.Write(StatePath(folder, first), JsonSerializer.Serialize(new Block(info.Id, info.Layout, first, rows)));

    internal static void Initialize(string dir, DocumentTaskInfo info)
    {
        for (int first = 0; first < info.Count; first += BlockSize)
            Write(dir, info, first, Enumerable.Range(first, Math.Min(BlockSize, info.Count - first)).Select(i => new DocumentEdit(i)).ToArray());
    }

    internal DocumentTranslation(string dir, FileStream lease, DocumentTaskInfo info, DocumentFile file)
    {
        (_folder, _lease, Info, _file) = (dir, lease, info, file);
        _edits = ReadEdits(dir, info);
        ValidateEdits(_edits, file);
    }

    internal static DocumentEdit[] ReadEdits(string dir, DocumentTaskInfo info, Action<int>? account = null)
    {
        var edits = new DocumentEdit[info.Count];
        for (int first = 0; first < info.Count; first += BlockSize)
        {
            var bytes = DocumentTranslationStore.Read(StatePath(dir, first), 8 * 1024 * 1024);
            account?.Invoke(bytes.Length);
            var block = JsonSerializer.Deserialize<Block>(bytes, StateJson);
            if (block?.Id != info.Id || block.Layout != info.Layout || block.First != first ||
                block.Rows?.Length != Math.Min(BlockSize, info.Count - first)) throw new InvalidDataException();
            block.Rows.CopyTo(edits, first);
        }
        return edits;
    }

    internal static readonly JsonSerializerOptions StateJson = new() { AllowDuplicateProperties = false };

    internal static void RestoreEdits(string dir, DocumentTaskInfo info, DocumentEdit[] edits)
    {
        for (int first = 0; first < info.Count; first += BlockSize)
            Write(dir, info, first, edits[first..Math.Min(first + BlockSize, info.Count)]);
    }

    internal static void ValidateEdits(DocumentEdit[] edits, DocumentFile? file)
    {
        for (int i = 0; i < edits.Length; i++)
        {
            var row = edits[i];
            if (row == null || row.Position != i || !Enum.IsDefined(row.Delivery) || row.Draft == null || row.Model == null ||
                row.Draft.Length > 16000 || (row.KeepOriginal && !row.Accepted) ||
                (row.Delivery == DocumentDelivery.Unsent) != (row.Model.Length == 0) ||
                (row.Accepted && !row.KeepOriginal && (row.Draft.Length == 0 ||
                    // Previously accepted omissions remain readable, including in backups.
                    file != null && !DocumentFile.Valid(row.Draft) && !file.Accepts(i, row.Draft)))) throw new InvalidDataException();
        }
    }

    private void Commit(int index, DocumentEdit next)
    {
        ObjectDisposedException.ThrowIf(_disposed, this);
        var first = index / BlockSize * BlockSize;
        var rows = _edits[first..Math.Min(first + BlockSize, _edits.Length)];
        rows[index - first] = next;
        Write(_folder, Info, first, rows);
        _edits[index] = next;
    }

    private bool Valid(int index, string text) => _file.Accepts(index, text);

    public bool NeedsControlReview(int index) =>
        this[index] is { Accepted: true, KeepOriginal: false } saved && !Valid(index, saved.Draft);

    public void Save(int index, string text, bool accept, bool keepOriginal = false)
    {
        if (_running) throw new InvalidOperationException();
        FlushReceipt();
        if (text.Length > 16000 || (keepOriginal && !accept) || (accept && !keepOriginal && !Valid(index, text))) throw new InvalidDataException();
        XmlConvert.VerifyXmlChars(text);
        Commit(index, this[index] with { Draft = text, Accepted = accept, KeepOriginal = keepOriginal, Edited = text.Length != 0 });
    }

    public void Export(string target)
    {
        ObjectDisposedException.ThrowIf(_disposed, this);
        if (_running) throw new InvalidOperationException();
        FlushReceipt();
        target = DocumentTranslationStore.LocalPath(target);
        if (string.Equals(target, Info.Original, StringComparison.OrdinalIgnoreCase) ||
            !string.Equals(Path.GetExtension(target), Path.GetExtension(Info.Original), StringComparison.OrdinalIgnoreCase) ||
            File.Exists(target)) throw new IOException();
        var temp = Path.Combine(Path.GetDirectoryName(target)!, Guid.NewGuid().ToString("N") + ".tmp");
        var owned = false;
        try
        {
            using (var stream = File.Open(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                owned = true;
                _file.Render(stream, i => this[i].Accepted && !this[i].KeepOriginal ? this[i].Draft : Parts[i].Source);
                stream.Flush(true);
            }
            File.Move(temp, target, overwrite: false);
            owned = false;
        }
        finally { if (owned) File.Delete(temp); }
    }

    public void Dispose()
    {
        if (_running) throw new InvalidOperationException();
        _disposed = true;
        _lease.Dispose();
    }
}
