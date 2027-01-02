using System.Text.Json;
using System.Text.Json.Nodes;

namespace QwenLocalChat.Core;

public sealed partial class PortableArchive
{
    // Chat / translation wrappers are PascalCase, image / video wrappers camelCase.
    // The wrapper is the unit of removal. Never promote a hidden record to fill an editor.
    private readonly record struct Entry(JsonObject Row, JsonObject? Shelf = null)
    {
        public string Id => Value(Row,"id") ?? Value(Row,"Id") ?? throw new InvalidDataException();
        public ArchiveLocation Location => Shelf == null ? ArchiveLocation.Active :
            (Shelf["deleted"] ?? Shelf["Deleted"])!.GetValue<bool>() ? ArchiveLocation.RecycleBin : ArchiveLocation.Archived;
        public bool Temporary => IsTemporary(Row) || Shelf != null && IsTemporary(Shelf);

        private static bool IsTemporary(JsonObject item) => item.Any(p =>
            (p.Key.Equals("isTemporary",StringComparison.OrdinalIgnoreCase) ||
             p.Key.Equals("temporary",StringComparison.OrdinalIgnoreCase)) && p.Value?.GetValue<bool>() == true);
    }

    private static IEnumerable<Entry> Entries(JsonObject doc, string document)
    {
        var key = document switch { Works => "works", Jobs => "jobs", _ => "sessions" };
        var active = doc[key]?.AsArray() ?? (document == Pictures && !doc.ContainsKey(key)
            ? new JsonArray() : throw new InvalidDataException());
        foreach (var item in active)
            yield return new Entry(item?.AsObject() ?? throw new InvalidDataException());
        if (document is Works or Jobs || doc["shelved"] == null) yield break;
        var positions = new HashSet<int>();
        var hidden = doc["shelved"]!.AsArray();
        foreach (var cell in hidden)
        {
            var shelf = cell?.AsObject() ?? throw new InvalidDataException();
            var session = (shelf["session"] ?? shelf["Session"])?.AsObject() ?? throw new InvalidDataException();
            Require((shelf["deleted"] ?? shelf["Deleted"])?.GetValueKind() is JsonValueKind.True or JsonValueKind.False
                && (shelf["movedAt"] ?? shelf["MovedAt"])?.Deserialize<DateTimeOffset>() is { } moved && moved != default);
            if ((shelf["olderImages"] ?? shelf["OlderImages"]) is { } value)
            {
                var n = value.GetValue<int>();
                Require(document == Pictures && n >= 0 && n < active.Count + hidden.Count && positions.Add(n));
            }
            yield return new Entry(session, shelf);
        }
        Require(positions.Count == 0 || positions.Max() < active.Count + positions.Count);
    }

    private static JsonObject? FilterSessions(JsonObject doc, HashSet<string>? keep, string document = Chats,
        HashSet<string>? sharedJobs = null)
    {
        var key = document == Translations ? "active_id" : "activeId";
        var rows = doc["sessions"]?.AsArray() ?? throw new InvalidDataException();
        var all = Entries(doc, document).ToArray();
        HistoryIdentity.RequireUnique(all.Select(item => item.Id), "Session");
        if (document == Translations)
        {
            ResolveQueueOwners(doc,all);
            if (sharedJobs != null)
            {
                var claimed = new HashSet<string>(StringComparer.Ordinal);
                foreach (var entry in all)
                    if (Value(entry.Row,"JobId") is { Length: > 0 } job && !claimed.Add(job)) sharedJobs.Add(job);
            }
        }
        var prior = Value(doc, key);
        if (!string.IsNullOrWhiteSpace(prior))
            Require(all.Any(item => item.Shelf == null && item.Id.Trim() == prior.Trim()));
        foreach (var item in all)
        {
            if (!item.Temporary && (keep == null || keep.Contains(item.Id))) continue;
            if (item.Shelf != null) doc["shelved"]!.AsArray().Remove(item.Shelf);
            else rows.Remove(item.Row);
        }
        if (rows.Count == 0 && doc["shelved"]?.AsArray().Count is null or 0) return null;
        var active = rows.FirstOrDefault(r => Value(r,"id")?.Trim() == prior?.Trim()) ?? rows.FirstOrDefault();
        doc[key] = Value(active, "id") ?? Value(active, "Id") ?? "";
        if (keep != null && document == Chats) RemoveLibraryPreferences(doc);
        if (document == Translations && doc["queue"] is JsonArray { Count: > 0 })
            return SnapshotWaitingForms(doc, includeDrafts: keep == null);
        return doc;
    }

    // A waiting form can already contain a second source or glossary. Its
    // studio link still belongs to the submitted record until dequeue.
    private static JsonObject SnapshotWaitingForms(JsonObject doc, bool includeDrafts)
    {
        var file = doc.Deserialize<TranslationFile>(TextOptions) ?? throw new InvalidDataException();
        var pending = file.Queue!.ToDictionary(q => q.SessionId, StringComparer.Ordinal);
        List<HanhuaSession> saved = [];
        foreach (var form in file.Sessions)
        {
            if (!pending.TryGetValue(form.Id, out var submitted)) { saved.Add(form); continue; }
            saved.Add(submitted.SubmittedForm(form));
            if (includeDrafts && HanhuaSessionWorkspace.UnsubmittedEdit(form, submitted) is { } draft)
                saved.Add(draft with { UpdatedAt = form.UpdatedAt });
        }
        return Encode(file with { Sessions = saved.ToArray(), Queue = [] }, TextOptions);
    }

    private static void RemoveLibraryPreferences(JsonObject doc)
    {
        doc.Remove("chatRules");
        doc.Remove("suppressedMemoryIds");
        foreach (var entry in Entries(doc,Chats))
        {
            entry.Row.Remove("skippedRuleIds");
            if (entry.Row["revisions"] is JsonArray revisions)
                foreach (var revision in revisions) revision?.AsObject().Remove("ruleId");
        }
    }

    private static void ResolveQueueOwners(JsonObject doc, Entry[] entries)
    {
        // Resolve while the complete editor list and queue are still present.
        // JobIdFor would no longer know who owns the receipt after filtering.
        if (doc["queue"] is not JsonArray { Count: > 0 } queue) return;
        var editors = entries.Where(e => e.Shelf == null).ToDictionary(e => e.Id);
        var submitted = new HashSet<string>(StringComparer.Ordinal);
        var owners = new Dictionary<string,string>(StringComparer.Ordinal);
        foreach (var row in queue)
        {
            var id = Value(row,"SessionId");
            if (id == null || !submitted.Add(id) || !editors.TryGetValue(id,out var editor))
                throw new HistoryIdentityException("Translation queue");
            if (Value(editor.Row,"JobId") is { Length: > 0 } job && !owners.TryAdd(job,id))
                throw new HistoryIdentityException("Translation job");
        }
        foreach (var entry in entries)
            if (Value(entry.Row,"JobId") is { } job && owners.TryGetValue(job,out var owner) && entry.Id != owner)
                entry.Row["JobId"] = null;
    }

    private static HashSet<string> JobIds(JsonObject doc) => doc.Deserialize<TranslationFile>(TextOptions)!.All()
        .Select(s => s.JobId).OfType<string>().Where(id => !string.IsNullOrWhiteSpace(id)).ToHashSet(StringComparer.Ordinal);

    private static bool HasConnection(JsonNode? node) => node switch
    {
        JsonObject obj => obj.Any(p => p.Value != null &&
            (p.Key.Replace("_","").ToLowerInvariant() is "apiscopeid" or "resultapiscopeid" or "apipending"
                or "apipolicy" or "apireceipt" or "scopeid" || HasConnection(p.Value))),
        JsonArray list => list.Any(HasConnection),
        _ => false
    };

    private static IEnumerable<ImageSession> AllImages(ImageWorkspace workspace) =>
        workspace.Sessions.Concat(workspace.Shelved.Select(e => e.Session));
}
