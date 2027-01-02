using System.Text.Json;
using System.Text.Json.Nodes;

namespace QwenLocalChat.Core;

public sealed partial class PortableArchive
{
    private void CheckKind(string path)
    {
        switch (Path.GetExtension(path).ToLowerInvariant())
        {
            case ".laipack": Require(Kind == ArchiveKind.Work); break;
            case ".lairecipe": Require(Kind == ArchiveKind.Picture); break;
            case ".laibackup": Require(Kind is ArchiveKind.Library or ArchiveKind.History); break;
        }
    }

    // Validate the received manifest before DTO projection can discard a
    // temporary flag, queue, remote task or a second owner of a hidden row.
    private void CheckScope()
    {
        var docs = _catalog.Documents;
        Require(docs.All(p => p.Value != null && p.Key is Works or Chats or Pictures or Films or Translations or Jobs));
        Require(_catalog.Connections.All(c => c != null && c.Document != Works && docs.ContainsKey(c.Document))
            && _catalog.Connections.Distinct().Count() == _catalog.Connections.Count);
        CreativeStudio? selected = null;
        string? single = null;
        switch (Kind)
        {
            case ArchiveKind.Work:
                Require(docs.TryGetValue(Works, out var studio));
                selected = Studio(studio);
                Require(selected.Works.Count == 1);
                var saved = Encode(selected);
                LimitToWork(selected,selected.Works[0].Id);
                Require(JsonNode.DeepEquals(saved,Encode(selected)));
                break;
            case ArchiveKind.Picture:
                Require(docs.Count == 1 && docs.ContainsKey(Pictures));
                var rows = Entries(docs[Pictures], Pictures).ToArray();
                Require(rows.Length == 1 && rows[0].Shelf == null);
                single = rows[0].Id;
                break;
            case ArchiveKind.History: Require(docs.Count == 1 && docs.ContainsKey(Chats)); break;
        }
        foreach (var (name, doc) in docs)
        {
            if (name is Works or Jobs) Require(doc["shelved"] == null);
            if (name == Works)
            {
                Require(doc["appliedLines"] is null or JsonObject { Count: 0 });
                continue;
            }
            var entries = Entries(doc,name).ToArray();
            if (name != Jobs)
            {
                var active = Value(doc,name == Translations ? "active_id" : "activeId");
                Require(string.IsNullOrWhiteSpace(active) || entries.Any(e => e.Shelf == null && e.Id.Trim() == active.Trim()));
                Require(name == Pictures || entries.Length != 0);
            }
            if (name == Chats && Kind != ArchiveKind.Library)
                Require(doc["chatRules"] == null && doc["suppressedMemoryIds"] is null or JsonArray { Count: 0 });
            if (name == Translations) Require(doc["queue"] is null or JsonArray { Count: 0 });
            foreach (var entry in entries)
            {
                Require(!entry.Temporary && entry.Row["deleted"] == null && entry.Row["movedAt"] == null
                    && entry.Row["olderImages"] == null && entry.Row["shelved"] == null);
                if (name == Translations && entry.Row["IsUnsubmittedDraft"]?.GetValue<bool>() == true)
                    Require(entry.Row["JobId"] == null);
                if (name == Jobs)
                    Require(entry.Row["status"]?.Deserialize<HanhuaJobStatus>(TextOptions) is HanhuaJobStatus.Interrupted
                        or HanhuaJobStatus.Failed or HanhuaJobStatus.Succeeded or HanhuaJobStatus.Cancelled);
                CheckDetached(entry.Shelf ?? entry.Row);
            }
            if (name == Pictures && (selected != null || single != null))
            {
                // Recompute the image graph so that selection-specific material,
                // undo and board references cannot enlarge a work or recipe.
                var original = Normalize(name,doc);
                var expected = SelectImages(original,selected,single);
                Require(expected != null && JsonNode.DeepEquals(original,expected));
            }
            else if (selected != null)
            {
                var owners = name switch
                {
                    Chats => References(selected,StudioArea.Chat),
                    Films => References(selected,StudioArea.Video),
                    Translations => References(selected,StudioArea.Translation),
                    Jobs when docs.TryGetValue(Translations,out var forms) => JobIds(forms),
                    Jobs => [],
                    _ => throw new InvalidDataException()
                };
                Require(entries.All(e => owners.Contains(e.Id)));
            }
        }
    }

    private static void CheckDetached(JsonNode node)
    {
        if (node is JsonArray rows)
        {
            foreach (var row in rows) if (row != null) CheckDetached(row);
        }
        else if (node is JsonObject obj)
        {
            foreach (var (key,value) in obj)
            {
                if (value == null) continue;
                switch (key.Replace("_","").ToLowerInvariant())
                {
                    case "apiscopeid": case "resultapiscopeid": case "scopeid": case "apipending":
                    case "apipolicy": case "memossessionid": case "apikey":
                    case "unsentcontinuationid": case "resumejobid":
                        throw new InvalidDataException();
                    case "resumerequested":
                        Require(value.GetValueKind() == JsonValueKind.False);
                        break;
                    case "promptid":
                        Require(!value.GetValue<string>().StartsWith("api-",StringComparison.OrdinalIgnoreCase));
                        break;
                    default:
                        CheckDetached(value);
                        break;
                }
            }
        }
    }
}
