using System.Text.Json;
using System.Text.Json.Nodes;

namespace QwenLocalChat.Core;

public sealed partial class PortableArchive
{
    // Import an earlier Local AI sessions.json in isolation. An untrusted JSON file
    // must never be allowed to ask this computer to read arbitrary paths.
    public static PortableArchive History(string file)
    {
        using var input = File.OpenRead(Plain(file));
        var raw = Parse(Bytes(input, input.Length));
        var chats = FilterSessions(raw, null) ?? throw new InvalidDataException();
        RemoveLibraryPreferences(chats);
        var disconnected = Connections(Chats,chats).ToList();
        var clean = Normalize(Chats, chats);
        var result = new PortableArchive(new(1, ArchiveKind.History, DateTimeOffset.UtcNow, null,
            new() { [Chats] = clean }, [], disconnected));
        Walk(clean, (path, _, _) =>
        {
            var index = result._catalog.Assets.Count;
            var name = Path.GetFileName(path);
            result._catalog.Assets.Add(new(SafeName(name) ? name : "external", null, 0, AssetState.Excluded));
            return "ref:" + index;
        });
        result.ValidateRecords();
        return result;
    }

    // A subset of a backup is an independent history library. Never carry global
    // rules or other attachments across a selection boundary.
    public PortableArchive OnlyChats(IEnumerable<string> ids)
    {
        var keep = ids.ToHashSet(StringComparer.Ordinal);
        Require(keep.Count > 0);
        var source = Parse(JsonSerializer.SerializeToUtf8Bytes(_catalog.Documents[Chats]));
        var selected = FilterSessions(source, keep) ?? throw new InvalidDataException();
        Require(Entries(selected, Chats).Count() == keep.Count);
        var result = new PortableArchive(new(1, ArchiveKind.History, Created, null,
            new() { [Chats] = selected }, [], _catalog.Connections.Where(link => link.Document == Chats && keep.Contains(link.Id)).ToList()),
            _package, _indexName);
        var positions = new Dictionary<int,int>();
        Walk(selected, (path, _, _) =>
        {
            if (!path.StartsWith("ref:", StringComparison.Ordinal) || !int.TryParse(path.AsSpan(4), out var i)
                || i < 0 || i >= Assets.Count) throw new InvalidDataException();
            if (!positions.TryGetValue(i, out var index))
            {
                index = positions.Count;
                positions.Add(i, index);
                result._catalog.Assets.Add(Assets[i] with { ImageId = null, Material = false });
                if (_local.TryGetValue(i, out var sourceFile)) result._local.Add(index, sourceFile);
            }
            return "ref:" + index;
        });
        result.ValidateRecords();
        return result;
    }

    public string? ReconnectedSource(int index) => _catalog.Assets[index].State == AssetState.Reconnected
        ? _local.GetValueOrDefault(index) : null;

    public PortableArchive Reconnect(string directory, CancellationToken stop = default)
    {
        stop.ThrowIfCancellationRequested();
        var root = Plain(directory);
        var wanted = _catalog.Assets.Select((a,i) => (a,i))
            .Where(p => p.a.State is AssetState.Missing or AssetState.Changed && p.a.Sha256 != null)
            .ToLookup(p => p.a.Sha256!);
        var result = new PortableArchive(_catalog with { Assets = [.. Assets] }, _package, _indexName);
        foreach (var pair in _local) result._local.Add(pair.Key,pair.Value);
        var remaining = wanted.Select(g => g.Key).ToHashSet();
        if (remaining.Count == 0) return result;
        var opt = new EnumerationOptions { RecurseSubdirectories = true, IgnoreInaccessible = true,
            AttributesToSkip = FileAttributes.ReparsePoint | FileAttributes.System };
        var documentSlots = DocumentSlots(_catalog);
        var missingDocuments = wanted.Where(g=>g.Any(p=>documentSlots.Contains(p.i))).Select(g=>g.Key).ToHashSet();
        var documentChanged = false;
        foreach (var path in Directory.EnumerateFiles(root, "*", opt))
        {
            stop.ThrowIfCancellationRequested();
            var standard = Allowed(Path.GetFileName(path));
            if (!standard && !(missingDocuments.Count > 0 && LocalDocumentReader.Supports(path)
                && SafeName(Path.GetFileName(path)))) continue;
            try
            {
                using var stream = File.OpenRead(Plain(path));
                if (stream.Length > MaxContent || (!standard || remaining.Count == missingDocuments.Count) &&
                    stream.Length > DocumentTranslationStore.SourceLimit) continue;
                var sha = Transfer(stream, null, stream.Length, stop);
                if (!remaining.Contains(sha) || !standard && wanted[sha].Any(p=>!documentSlots.Contains(p.i))) continue;
                remaining.Remove(sha);
                missingDocuments.Remove(sha);
                foreach (var (asset,i) in wanted[sha])
                {
                    result._catalog.Assets[i] = asset with { State = AssetState.Reconnected, Bytes = stream.Length };
                    result._local.Add(i, path);
                    documentChanged |= documentSlots.Contains(i);
                }
                if (remaining.Count == 0) break;
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException or InvalidDataException) { }
        }
        Require(result.TotalBytes <= MaxContent);
        if (documentChanged) result.VerifyRelinkedDocuments(stop);
        return result;
    }

    public static IReadOnlyList<ArchiveRow> CurrentRows(string root) => CurrentRows(root,true);

    public static IReadOnlyList<ArchiveRow> CurrentRows(string root, bool includeDocuments)
    {
        var docs = new Dictionary<string, JsonObject>();
        foreach (var file in new[] { Chats, Films, Works, Pictures, Translations, Jobs })
        {
            try
            {
                using var input = File.OpenRead(Plain(Path.Combine(root, "data", file)));
                var doc = Parse(Bytes(input, input.Length));
                if (file == Chats && FilterSessions(doc, null) == null) continue;
                docs.Add(file, doc);
            }
            catch (FileNotFoundException) { }
            catch (DirectoryNotFoundException) { }
        }
        return new PortableArchive(new(1, ArchiveKind.Library, DateTimeOffset.UtcNow, null, docs, [], [])).Rows()
            .Concat(includeDocuments ? CurrentDocumentRows(root) : []).ToArray();
    }

    public static string CopyParent(string localChatRoot)
    {
        var root = Plain(localChatRoot);
        var parent = Directory.GetParent(root)?.FullName ?? throw new InvalidDataException();
        var data = Plain(Path.Combine(root, "data"));
        Require(Path.GetFileName(root) == "local-chat" && Directory.Exists(data)
            && !File.Exists(Plain(Path.Combine(parent, "workspace.txt"))));
        using var input = File.OpenRead(Plain(Path.Combine(parent, "LocalAI-copy.json")));
        Require(input.Length < 2048);
        var marker = Parse(Bytes(input,input.Length));
        Require(marker["version"]?.GetValue<int>() == 1 && marker["created"]?.Deserialize<DateTimeOffset>() is { } created
            && created != default);
        var present = false;
        foreach (var file in new[] { Chats, Films, Works, Pictures, Translations, Jobs })
            present |= File.Exists(Plain(Path.Combine(data,file)));
        Require(present || HasDocumentStore(data));
        return parent;
    }

    // Use this installation's resources and executable. Never follow a workspace
    // pointer, runtime instruction or executable supplied by an archive.
    public static System.Diagnostics.ProcessStartInfo OpenCopy(string localChatRoot, string executable)
    {
        var parent = CopyParent(localChatRoot);
        var app = Path.GetDirectoryName(executable)!;
        Require(File.Exists(executable) && Path.GetFileName(executable).Equals("QwenLocalChat.WinUI.exe", StringComparison.OrdinalIgnoreCase)
            && Directory.Exists(Path.Combine(app, "Resources", "runtime")) && File.Exists(Path.Combine(app, "release-manifest.json")));
        var start = new System.Diagnostics.ProcessStartInfo(executable) { UseShellExecute = false, WorkingDirectory = app };
        foreach (var key in new[] { "QWEN_LOCAL_CHAT_ROOT", "MODEL_SERVICE_CONFIG_PATH", HanhuaCommand.WorkRootEnv,
                     HanhuaCommand.CloudConfigEnv, "LOCAL_AI_FRAME_TEST", "DOTNET_STARTUP_HOOKS" })
            start.Environment.Remove(key);
        start.Environment["LOCAL_AI_USER_ROOT"] = parent;
        return start;
    }
}
