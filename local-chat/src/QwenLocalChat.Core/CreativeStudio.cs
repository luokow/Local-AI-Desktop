using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

[JsonConverter(typeof(JsonStringEnumConverter<StudioArea>))]
public enum StudioArea { Chat, Image, Video, Translation }

[JsonConverter(typeof(JsonStringEnumConverter<StudioKind>))]
public enum StudioKind { Person, Outfit, Setting, Place, Prop, Picture, Passage, Clip, Shot, Line, Address, Term, Style, PersonView }

public sealed record CreativeTiming(double Start, double End, string Text);
public sealed record StudioRange(int Block, int Start, int End);
public sealed record CreativePiece(StudioArea Area, string Session, string Item, string Version, string Caption,
    string Text = "", string? Picture = null, ChatReference? Passage = null, string? Locator = null,
    CreativeTiming? Cue = null, string? Context = null, string? VersionLabel = null)
{
    [JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] public int? OnlyChapter { get; init; }
    [JsonIgnore] public bool IsWorkNote => Area==StudioArea.Chat && Session.StartsWith("work/",StringComparison.Ordinal)
        && Item.StartsWith("note/",StringComparison.Ordinal);
    // Rich text offsets are local to a block. The picker already saves its block, start
    // and end together. Other editors have different locator semantics.
    internal string? PassageRange => Area == StudioArea.Chat && Passage != null && !string.IsNullOrEmpty(Locator)
        ? Locator : null;
    public static string Digest(string text) => Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(text)));
    public bool SamePlace(CreativePiece? candidate) => candidate != null && Area == candidate.Area &&
        Session == candidate.Session && Item == candidate.Item && PassageRange == candidate.PassageRange;
    public bool Matches(CreativePiece? candidate) => SamePlace(candidate) &&
        (IsPictureDigest(Version)
            ? MatchesPictureVersion(candidate!.Version) && candidate.MatchesPictureVersion(Version)
            : Version == candidate!.Version);

    // Drafts and captions can carry a separate picture. Older short version IDs are exact, too.
    private bool IsPictureDigest(string? digest)
    {
        var picture = Area switch
        {
            StudioArea.Image => !Item.StartsWith("draft/",StringComparison.Ordinal),
            StudioArea.Translation => Item == "art" || Item.StartsWith("manual/",StringComparison.Ordinal) ||
                Item.StartsWith("translated/",StringComparison.Ordinal),
            _ => false
        };
        return picture && digest is { Length:64 } && digest.All(char.IsAsciiHexDigit);
    }

    // Index rows omit the asset. A saved asset must agree even when the version strings are identical.
    public bool MatchesPictureVersion(string? digest) =>
        IsPictureDigest(digest) && string.Equals(Version,digest,StringComparison.OrdinalIgnoreCase) &&
        (Picture == null || string.Equals(Picture,digest,StringComparison.OrdinalIgnoreCase));

    private sealed record ManuscriptRanges(StudioRange?[] Parts);

    public static CreativePiece? FromManuscript(ChatManuscript draft)
    {
        if (draft.AsPassage() is not { } source) return null;
        if (draft.Parts.Count == 1) return FromPassage(source, draft.Parts[0].Range);
        var piece = FromPassage(source);
        if (draft.Parts.All(p => p.Range == null)) return piece;
        // A null slot belongs to that paragraph. Never shift a later location
        // onto the opening excerpt or use a new part ID as a source position.
        var ranges = new ManuscriptRanges(draft.Parts.Select(p => p.Range).ToArray());
        return piece with { Locator = JsonSerializer.Serialize(ranges) };
    }

    public StudioRange? FirstPassageRange()
    {
        if (PassageRange == null) return null;
        try
        {
            if (Passage!.Count == 1) return JsonSerializer.Deserialize<StudioRange>(PassageRange);
            var ranges = JsonSerializer.Deserialize<ManuscriptRanges>(PassageRange)?.Parts;
            return ranges?.Length == Passage.Count ? ranges[0] : null;
        }
        catch (JsonException) { return null; } // A broken optional locator must not block opening the text.
    }

    public static CreativePiece FromPassage(ChatReference source, StudioRange? range = null)
    {
        var parts = source.Parts();
        var item = "passage/" + (source.TurnId ?? source.Row.ToString()) + "/" + source.Speaker + "/" + Digest(source.Excerpt);
        // Digest on a reference authenticates the original message, not the edited
        // excerpt. Keep it intact and identify each ordered manuscript separately.
        var version = parts.Count == 1 ? Digest(source.Digest ?? string.Empty) : Digest(JsonSerializer.Serialize(parts.Select(p => new
        {
            p.SessionId, Turn = p.TurnId ?? p.Row.ToString(), p.Speaker, p.Digest, p.Excerpt
        })));
        if (range != null) item += "/" + range.Start;
        return new(StudioArea.Chat, source.SessionId, item, version, source.Title,
            string.Join("\r\n\r\n", parts.Select(p => p.Excerpt)), Passage: source,
            Locator: range == null ? null : JsonSerializer.Serialize(range));
    }
}

public sealed record CreativePick(string Id, int Revision, StudioKind Kind, string Name, CreativePiece Source,
    string? PersonId = null, [property: JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] CreativeCard? Card = null);
public sealed record CreativeItem(string Id, List<CreativePick> Versions)
{
    [JsonIgnore] public CreativePick Latest => Versions[^1];
}
public sealed partial record CreativeWork(string Id, string Name, List<CreativeItem> Items, int Number = 0);
public sealed record CreativeTrip(string Id, string? WorkId, CreativePiece Source, StudioArea Destination,
    string TargetSession, CreativePick[] Picks, string? PriorChoice, string Language = "", string Instruction = "",
    bool StructuredImage = false, CreativePiece[]? BoardSources = null);
public sealed record CreativeReturn(string Id, string TripId, CreativePiece Output, DateTimeOffset Time);
public sealed record TranslationDraft(string Id, CreativePiece Original, string Language, string Text, DateTimeOffset Changed);

// The four editors retain their own history. A return is a version attached to a
// specific source, not a command to edit the currently active document.
public sealed partial class CreativeStudio
{
    public List<CreativeWork> Works { get; init; } = [];
    public List<CreativeTrip> Trips { get; init; } = [];
    public List<CreativeReturn> Returns { get; init; } = [];
    public List<TranslationDraft> Translations { get; init; } = [];
    public Dictionary<string,CreativeDialogueUndoToken> AppliedLines { get; init; } = [];
    public Dictionary<string,string> Choices { get; init; } = [];
    [JsonIgnore] internal string? SavedVersion { get; set; }
    private static string Id() => Guid.NewGuid().ToString("N");

    public CreativeWork NewWork(string name)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(name);
        var work = new CreativeWork(Id(), name.Trim(), [],Works.Count + 1);
        Works.Insert(0, work);
        return work;
    }

    public CreativePick Keep(string workId, StudioKind kind, string name, CreativePiece source, string? personId = null, string? itemId = null)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(name);
        var work = Works.Single(w => w.Id == workId);
        if (personId != null && (kind is not (StudioKind.Outfit or StudioKind.PersonView) ||
            !work.Items.Any(x => x.Id == personId && x.Latest.Kind == StudioKind.Person)))
            throw new InvalidOperationException();
        var item = itemId == null ? new CreativeItem(Id(), []) : work.Items.Single(i => i.Id == itemId && i.Latest.Kind == kind);
        var pick = new CreativePick(item.Id, item.Versions.Count + 1, kind, name.Trim(), source, personId,
            item.Versions.LastOrDefault()?.Card);
        item.Versions.Add(pick);
        if (itemId == null) work.Items.Insert(0, item);
        return pick;
    }

    public IEnumerable<CreativeTrip> Uses(string id) => Trips.Where(x => x.Picks.Any(p => p.Id == id));

    public void Rename(string id, string name)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(name);
        var item = Works.SelectMany(w => w.Items).Single(i => i.Id == id);
        item.Versions.Add(item.Latest with { Name = name.Trim(), Revision = item.Versions.Count + 1 });
    }

    public CreativeTrip Send(CreativePiece source, StudioArea destination, string targetSession, string? workId = null,
        string[]? ids = null, string language = "", string instruction = "", IReadOnlyDictionary<string,int>? revisions = null,
        CreativePiece[]? boardSources = null)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(targetSession);
        if (source.IsWorkNote && FindNote(source)==null || source.Area == destination && !source.IsWorkNote ||
            Trips.Any(t => t.Destination == destination && t.TargetSession == targetSession))
            throw new InvalidOperationException();
        var work = workId == null ? null : Works.Single(w => w.Id == workId);
        var picks = (ids ?? []).Distinct().Select(id =>
        {
            var entry = work?.Items.Single(i => i.Id == id) ?? throw new InvalidOperationException();
            return revisions != null && revisions.TryGetValue(id, out var revision)
                ? entry.Versions.Single(v => v.Revision == revision) : entry.Latest;
        }).ToArray();
        if (boardSources != null && (destination != StudioArea.Video || boardSources.Length < 2 ||
            !source.Matches(boardSources[0]) || boardSources.Any(s => s.Area is not (StudioArea.Image or StudioArea.Translation) ||
                !s.MatchesPictureVersion(s.Picture)))) throw new InvalidOperationException("Invalid storyboard sources");
        var trip = new CreativeTrip(Id(), workId, source, destination, targetSession, picks, null, language, instruction,
            BoardSources:boardSources?.ToArray());
        trip = trip with { PriorChoice = Chosen(trip)?.Id, StructuredImage = destination == StudioArea.Image };
        Trips.Insert(0, trip);
        return trip;
    }

    public CreativeReturn Return(string tripId, CreativePiece output)
    {
        var trip = Trips.Single(t => t.Id == tripId);
        if (trip.Destination != output.Area || trip.TargetSession != output.Session)
            throw new InvalidOperationException();
        // A matching index row can omit the asset. A reusable picture return must show it.
        var includesPicture = output.MatchesPictureVersion(output.Picture);
        var previous = Returns.FirstOrDefault(r => r.TripId == tripId &&
            (!includesPicture || r.Output.Picture != null) && r.Output.Matches(output));
        if (previous != null) return previous;
        var result = new CreativeReturn(Id(), tripId, output, DateTimeOffset.UtcNow);
        Returns.Insert(0, result);
        return result;
    }

    private static string Slot(CreativeTrip trip, bool legacy = false) => CreativePiece.Digest(JsonSerializer.Serialize(new
    {
        trip.WorkId, trip.Source.Area, trip.Source.Session,
        Item = !legacy && trip.Source.PassageRange is { } range ? trip.Source.Item + "/" + range : trip.Source.Item,
        trip.Source.Version, trip.Destination, trip.Language
    }));

    internal void RestorePassageChoices()
    {
        var originalSlots = new Dictionary<string,string>();
        for (var i = 0; i < Trips.Count; i++)
        {
            var trip = Trips[i];
            var source = trip.Source;
            if (source.PassageRange != null)
            {
                originalSlots[trip.Id] = Slot(trip, true);
                continue;
            }
            // Older transfers stored only the first paragraph in Text but kept
            // all saved excerpts in Passage. Leave unrelated or partial records alone.
            if (source.Area != StudioArea.Chat || source.Passage is not { Count: > 1 } passage ||
                source.Text != passage.Excerpt || source.Session != passage.SessionId || !passage.ValidSnapshot()) continue;
            var parts = passage.Parts();
            if (parts.Any(p => p.SessionId != source.Session || string.IsNullOrEmpty(p.Digest)) ||
                source.Version != CreativePiece.Digest(string.Join('|', parts.Select(p => p.Digest)))) continue;
            var restored = CreativePiece.FromPassage(passage);
            if (source.Item != restored.Item) continue;
            originalSlots[trip.Id] = Slot(trip);
            Trips[i] = trip with { Source = source with { Text = restored.Text, Version = restored.Version } };
        }
        // Only the surviving selection stack records order. Return timestamps describe
        // previews, not when or how often a version was selected.
        var legacy = originalSlots.Values.Where(Choices.ContainsKey).Distinct()
            .ToDictionary(key => key, key => (History.GetValueOrDefault(key) ?? []).Append(Choices[key]).ToArray());
        if (legacy.Count == 0) return;
        var passages = Trips.Where(t => t.Source.Area == StudioArea.Chat && t.Source.Passage != null)
            .ToDictionary(t => t.Id);
        var owners = Returns.Where(r => passages.ContainsKey(r.TripId)).ToDictionary(r => r.Id, r => passages[r.TripId]);
        // Recover what this source had selected when the trip inherited another source's
        // choice. Keep the original guard if that event was undone or is ambiguous.
        for (var i = 0; i < Trips.Count; i++)
        {
            var trip = Trips[i];
            if (trip.PriorChoice is not { } prior || !owners.TryGetValue(prior, out var other) ||
                !originalSlots.TryGetValue(trip.Id, out var key) || originalSlots.GetValueOrDefault(other.Id) != key ||
                trip.Source.Matches(other.Source) || !legacy.TryGetValue(key, out var events)) continue;
            var at = Array.IndexOf(events, prior);
            if (at < 0 || at != Array.LastIndexOf(events, prior)) continue;
            var previous = events.Take(at).LastOrDefault(id => owners.TryGetValue(id, out var owner) &&
                trip.Source.Matches(owner.Source) && originalSlots.GetValueOrDefault(owner.Id) == key);
            if (previous != null && events.Skip(at + 1).Contains(previous)) continue;
            Trips[i] = trip with { PriorChoice = previous };
        }

        // Split only surviving selection events. Returns alone include previews and
        // undone choices. An unlocated event stays on the old key, never on a guessed cell.
        foreach (var (key, sequence) in legacy)
        {
            var groups = sequence.GroupBy(id => owners.TryGetValue(id, out var owner) && originalSlots.GetValueOrDefault(owner.Id) == key
                ? Slot(owner) : key).ToArray();
            if (groups.All(g => g.Key == key)) continue;
            Choices.Remove(key);
            History.Remove(key);
            foreach (var group in groups)
            {
                // A precise stack can coexist with its older shared key. Even an
                // empty stack records a full undo. There is no ordering between
                // keys, so keep those selections intact and retain all returns.
                if (Choices.ContainsKey(group.Key) || History.ContainsKey(group.Key)) continue;
                Choices[group.Key] = group.Last();
                History[group.Key] = group.SkipLast(1).ToList();
            }
        }
    }

    public CreativeReturn? Chosen(CreativeTrip trip) =>
        Choices.TryGetValue(Slot(trip), out var id) ? Returns.Single(x => x.Id == id) : null;

    private CreativeTrip Checked(string id, CreativePiece? current)
    {
        var trip = Trips.Single(t => t.Id == Returns.Single(r => r.Id == id).TripId);
        if (!trip.Source.Matches(current)) throw new InvalidOperationException("Source changed");
        return trip;
    }

    public void Adopt(string id, CreativePiece? current)
    {
        var trip = Checked(id, current);
        var selected = Chosen(trip);
        if (selected?.Id == id) return;
        var slot = Slot(trip);
        if (selected?.Id != trip.PriorChoice && selected?.TripId != trip.Id)
        {
            // A previous transfer can hold both a chosen reply and an unselected
            // edit. Only the exact return in this source's history can be reselected.
            var textReturn = trip.Source.IsWorkNote
                ? trip.Destination is StudioArea.Chat or StudioArea.Translation
                : trip.Destination == StudioArea.Chat && trip.Source is { Area: StudioArea.Translation, Item: "translation" };
            if (!textReturn || History.GetValueOrDefault(slot)?.Contains(id) != true)
                throw new InvalidOperationException("A different result was selected");
        }
        if (!History.TryGetValue(slot, out var history)) History[slot] = history = [];
        if (selected != null) history.Add(selected.Id);
        Choices[slot] = id;
    }

    // Re-selecting a prior result is a new action. The same result may
    // occur several times in the undo history of this exact source.
    public Dictionary<string,List<string>> History { get; init; } = [];
    public void Undo(string id, CreativePiece? current)
    {
        var trip = Checked(id, current);
        if (Chosen(trip)?.Id != id) throw new InvalidOperationException("Selection changed");
        var slot = Slot(trip);
        if (History.TryGetValue(slot, out var history) && history.Count > 0)
        {
            Choices[slot] = history[^1];
            history.RemoveAt(history.Count - 1);
        }
        else Choices.Remove(slot);
    }
}

public sealed class CreativeStudioStore(string root)
{
    private readonly string _file = Path.Combine(root, "data", "creative-studio.json");
    private static readonly JsonSerializerOptions Options = new(JsonSerializerDefaults.Web);
    private static string Hash(byte[] bytes) => Convert.ToHexStringLower(SHA256.HashData(bytes));
    private string? CurrentVersion() => File.Exists(_file) ? Hash(File.ReadAllBytes(_file)) : null;
    private FileStream Writer() => File.Open(_file + ".lock", FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);

    // A .previous file alone can also be left by a successful save. Only a
    // rejected editor whose rollback failed writes a receipt into the held lock.
    private sealed record RejectedLink(Guid Stage, string Rejected, [property: JsonRequired] string? Previous);

    private void RestoreRejectedLink(FileStream lease)
    {
        if (lease.Length == 0) return;
        const string message = "上次转入未完成，无法恢复原作品记录。请保留文件并检查占用。 / Could not restore the previous work record. Keep the recovery files.";
        try
        {
            var receipt = JsonSerializer.Deserialize<RejectedLink>(lease);
            if (receipt == null || receipt.Stage == Guid.Empty || receipt.Rejected is not { Length: 64 })
                throw new InvalidDataException();
            var current = CurrentVersion();
            // If the restore succeeded but clearing its receipt did not, it is
            // safe to finish it. Never roll back a later or unrelated edit.
            if (current != receipt.Previous)
            {
                if (current != receipt.Rejected) throw new InvalidDataException();
                if (receipt.Previous == null) File.Delete(_file);
                else
                {
                    var backup = _file + "." + receipt.Stage.ToString("N") + ".tmp.previous";
                    if (Hash(File.ReadAllBytes(backup)) != receipt.Previous) throw new InvalidDataException();
                    File.Move(backup, _file, true);
                }
            }
            lease.SetLength(0);
            lease.Flush(true);
        }
        catch (Exception error) when (error is IOException or InvalidDataException or JsonException or UnauthorizedAccessException)
        {
            throw new IOException(message, error);
        }
    }

    public CreativeStudio Load()
    {
        var path = _file + ".lock";
        using var reader = File.Exists(path) ? File.Open(path, FileMode.Open, FileAccess.Read, FileShare.Read) : null;
        if (reader is not { Length: > 0 }) return ReadBook();
        reader.Dispose();
        using var lease = Writer();
        RestoreRejectedLink(lease);
        return ReadBook();
    }

    private CreativeStudio ReadBook()
    {
        if (!File.Exists(_file)) return new();
        var bytes = File.ReadAllBytes(_file);
        var book = JsonSerializer.Deserialize<CreativeStudio>(bytes, Options) ?? throw new InvalidDataException();
        if (book.Trips == null || book.Works == null || book.Returns == null || book.Choices == null ||
            book.Translations == null || book.History == null) throw new InvalidDataException();
        book.RestorePassageChoices();
        book.SavedVersion = Hash(bytes);
        return book;
    }

    public void Save(CreativeStudio book) => Save(book, null);

    // A linked editor saves its target synchronously, with its atomic file move
    // as the last fallible operation. Keep the old ledger under the same writer
    // lease until that move succeeds. No UI changes or awaits in saveTarget.
    public void Save(CreativeStudio book, Action? saveTarget)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(_file)!);
        using var lease = Writer();
        RestoreRejectedLink(lease);
        if (book.SavedVersion != CurrentVersion())
            throw new InvalidOperationException("作品已更新，请重新打开。 / Reopen the updated work.");
        var bytes = JsonSerializer.SerializeToUtf8Bytes(book, Options);
        var stage = Guid.NewGuid();
        var tmp = _file + "." + stage.ToString("N") + ".tmp";
        var previous = saveTarget != null && book.SavedVersion != null ? tmp + ".previous" : null;
        var version = Hash(bytes);
        bool staged = false;
        try
        {
            using (var stream = new FileStream(tmp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                staged = true;
                stream.Write(bytes);
                stream.Flush(true);
            }
            if (previous != null) File.Replace(tmp, _file, previous);
            else File.Move(tmp, _file, book.SavedVersion != null);
            staged = false;
            try { saveTarget?.Invoke(); }
            catch (Exception failure)
            {
                try
                {
                    if (previous != null) File.Move(previous, _file, true);
                    else File.Delete(_file);
                }
                catch (Exception rollback)
                {
                    JsonSerializer.Serialize(lease, new RejectedLink(stage, version, book.SavedVersion));
                    lease.Flush(true);
                    throw new IOException("作品记录回退失败，请保留恢复文件。 / Could not restore the work record. " +
                        (previous ?? _file), new AggregateException(failure, rollback));
                }
                throw;
            }
            book.SavedVersion = version;
            if (previous != null)
            {
                // A cleanup failure cannot turn a committed pair into a rejected draft.
                try { File.Delete(previous); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
            }
        }
        finally { if (staged) File.Delete(tmp); }
    }
}
