using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

// Shelved records share the owner's atomic save, but ordinary history, search,
// automatic continuation, and schedulers can only enumerate live sessions.
public sealed record HistoryEntry<T>(T Session, bool Deleted, DateTimeOffset MovedAt)
{
    // Image sessions are newest first. A relative position counted from the
    // oldest entry survives new drafts and restores in any order.
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public int? OlderImages { get; init; }

    internal HistoryEntry<TResult> Map<TResult>(Func<T, TResult> convert)
        => new(convert(Session), Deleted, MovedAt);
}

internal static class HistoryShelf
{
    internal static bool Move<T>(List<T> live, List<HistoryEntry<T>> hidden, T item, string expected,
        Func<T,string> id, bool deleted, Func<bool> save, Func<T> fresh, Action<string> select,
        Func<string,bool>? unavailable = null) where T : class
    {
        var index = live.IndexOf(item);
        if (index < 0 || id(item) != expected || hidden.Any(row => id(row.Session) == expected)) return false;
        var next = live.Skip(index+1).Concat(live.Take(index))
            .FirstOrDefault(s => unavailable?.Invoke(id(s)) != true);
        var row = new HistoryEntry<T>(item, deleted, DateTimeOffset.UtcNow);
        var added = next == null ? fresh() : null;
        var saved = false;
        try
        {
            live.RemoveAt(index);
            hidden.Add(row);
            if (added != null) live.Insert(0, added);
            select(id(next ?? added!));
            return saved = save();
        }
        finally
        {
            if (!saved)
            {
                if (added != null) live.Remove(added);
                hidden.Remove(row);
                live.Insert(index,item);
                select(expected);
            }
        }
    }

    internal static bool Restore<T>(List<T> live, List<HistoryEntry<T>> hidden, string expected,
        Func<T,string> id, Func<bool> save, int? insertAt = null)
    {
        var index = hidden.FindIndex(e => id(e.Session) == expected);
        if (index < 0 || live.Any(s => id(s) == expected)) return false;
        var item = hidden[index];
        var saved = false;
        try
        {
            hidden.RemoveAt(index);
            live.Insert(insertAt ?? live.Count,item.Session);
            return saved = save();
        }
        finally
        {
            if (!saved)
            {
                live.Remove(item.Session);
                hidden.Insert(index,item);
            }
        }
    }
}

public sealed partial class ConversationSessionWorkspace
{
    internal readonly List<HistoryEntry<ConversationSession>> Shelf = [];
    public IReadOnlyList<HistoryEntry<ConversationSession>> Shelved => Shelf;
    public void AdoptShelf(ConversationSessionWorkspace source)
    {
        HistoryIdentity.RequireUnique(Sessions.Select(s => s.Id).Concat(source.Shelf.Select(e => e.Session.Id)), "对话");
        Shelf.Clear();
        Shelf.AddRange(source.Shelf);
    }

    public bool ShelveActive(string id, bool deleted, Func<bool> save) =>
        !Active.IsTemporary && HistoryShelf.Move(_sessions, Shelf, Active, id, s => s.Id, deleted, save,
            () => ConversationSession.Create(), key => _activeId = key, OpenInAnotherWindow);

    public bool RestoreShelved(string id, Func<bool> save)
    {
        if (!HistoryShelf.Restore(_sessions, Shelf, id, s => s.Id, save)) return false;
        ApplySort();
        return true;
    }
}

public sealed partial class VideoSessionWorkspace
{
    internal readonly List<HistoryEntry<VideoSession>> Shelf = [];
    public IReadOnlyList<HistoryEntry<VideoSession>> Shelved => Shelf;

    public bool ShelveActive(string id, bool deleted, Func<bool> save) =>
        Active.ApiPending == null && HistoryShelf.Move(_sessions, Shelf, Active, id, s => s.Id, deleted, save,
            () => VideoSession.Create(), key => _activeId = key);

    public bool RestoreShelved(string id, Func<bool> save)
    {
        if (!HistoryShelf.Restore(_sessions, Shelf, id, s => s.Id, save)) return false;
        ApplySort();
        return true;
    }
}

public sealed partial class HanhuaSessionWorkspace
{
    internal readonly List<HistoryEntry<HanhuaSession>> Shelf = [];
    public IReadOnlyList<HistoryEntry<HanhuaSession>> Shelved => Shelf;

    // A staged save replaces the whole document, including hidden drafts.
    public HanhuaSessionWorkspace CopyForEdit()
    {
        var copy = new HanhuaSessionWorkspace();
        copy.ReplaceAll(Sessions, Active.Id);
        copy.Shelf.AddRange(Shelf);
        return copy;
    }

    public bool ShelveActive(string id, bool deleted, Func<bool> save,
        HanhuaEngine engine = HanhuaEngine.LocalQwen, HanhuaKind kind = HanhuaKind.Game) =>
        HistoryShelf.Move(_sessions, Shelf, Active, id, s => s.Id, deleted, save,
            () => Draft(engine,kind), key => _activeId = key);

    public bool RestoreShelved(string id, Func<bool> save) =>
        HistoryShelf.Restore(_sessions, Shelf, id, s => s.Id, save);
}

public sealed partial class ImageWorkspace
{
    public List<HistoryEntry<ImageSession>> Shelved { get; init; } = [];

    public bool ShelveActive(string id, bool deleted, Func<bool> save)
    {
        var task = Active;
        if (id != task.Id || task.State == ImageState.Running || Shelved.Any(row => row.Session.Id == id)) return false;
        // The image editor also protects ambiguous legacy frame IDs. Use its
        // existing removal transaction and include the shelf in the same save.
        var added = Sessions.Count == 1 ? new ImageSession { Id = Guid.NewGuid().ToString("N"), DraftSettings = Preferences } : null;
        var older = Sessions.Count - 1 - Sessions.IndexOf(task);
        foreach (var position in Shelved.Select(e => e.OlderImages).OfType<int>().Order())
            if (position <= older) older++;
        var row = new HistoryEntry<ImageSession>(task, deleted, DateTimeOffset.UtcNow) { OlderImages = older };
        var saved = false;
        try
        {
            if (added != null) Sessions.Add(added);
            Shelved.Add(row);
            return saved = DeleteAndSave(task,save);
        }
        finally
        {
            if (!saved)
            {
                Shelved.Remove(row);
                if (added != null) Sessions.Remove(added);
            }
        }
    }

    public bool RestoreShelved(string id, Func<bool> save)
    {
        int? index = null;
        if (Shelved.FirstOrDefault(e => e.Session.Id == id)?.OlderImages is int position)
        {
            var older = position - Shelved.Count(e => e.OlderImages < position);
            if (older < 0 || older > Sessions.Count) return false;
            index = Sessions.Count - older;
        }
        return HistoryShelf.Restore(Sessions, Shelved, id, s => s.Id, save, index);
    }
}
