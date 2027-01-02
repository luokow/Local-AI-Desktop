using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

// Project through the exact persistence DTOs. LoadInto can quarantine or repair
// a damaged live file, which must never happen while previewing a backup.
public sealed partial class ConversationSessionStore
{
    internal static JsonObject PortableChats(JsonObject doc, bool restoring)
    {
        var parsed = doc.Deserialize<SessionsDocument>(JsonOptions) ?? throw new InvalidDataException();
        if (parsed.Version != CurrentVersion || parsed.Sessions == null) throw new InvalidDataException();
        if (restoring && parsed.Sessions.Count == 0) parsed.Sessions.Add(ToDto(ConversationSession.Create()));
        var all = parsed.Sessions.Concat((parsed.Shelved ?? []).Select(e => e.Session));
        HistoryIdentity.RequireUnique(all.Select(x => x?.Id), "Chat");
        parsed.ActiveId = parsed.Sessions.Count == 0 ? "" :
            HistoryIdentity.ActiveId(parsed.Sessions.Select(x => x.Id!), parsed.ActiveId, "Chat");
        foreach (var dto in all)
        {
            if (AmbiguousEdits(dto) != (false, false)) throw new InvalidDataException();
            _ = ToSession(dto);
            // Missing IDs normally fall back to a deterministic key in the old library.
            dto.MemosSessionId = restoring ? $"qwen-local-chat-{Guid.NewGuid():N}" : null;
        }
        return JsonSerializer.SerializeToNode(parsed, JsonOptions)!.AsObject();
    }
}

public sealed partial class ImageSessionStore
{
    internal static void PreparePortable(ImageWorkspace images, string? sourceRoot)
    {
        CheckPortable(images);
        // Match the original library's read after a crash. Imported IDs must
        // never consult this computer's journal during validation or restore.
        if (sourceRoot != null) new ImageSessionStore(sourceRoot).RestoreImageReceipts(images);
    }
}

public sealed partial class VideoSessionStore
{
    internal static JsonObject PortableFilms(JsonObject doc, bool restoring)
    {
        var parsed = doc.Deserialize<SessionsDocument>(JsonOptions) ?? throw new InvalidDataException();
        if (parsed.Version != CurrentVersion || parsed.Sessions == null) throw new InvalidDataException();
        if (restoring && parsed.Sessions.Count == 0) parsed.Sessions.Add(ToDto(VideoSession.Create()));
        var all = parsed.Sessions.Concat((parsed.Shelved ?? []).Select(e=>e.Session));
        HistoryIdentity.RequireUnique(all.Select(x => x?.Id), "Video");
        parsed.ActiveId = parsed.Sessions.Count == 0 ? "" :
            HistoryIdentity.ActiveId(parsed.Sessions.Select(x => x.Id!), parsed.ActiveId, "Video");
        static VideoQueuedJob Unbind(VideoQueuedJob job) => job with
        {
            ResumeRequested = false,
            ApiOrigin = job.ApiOrigin is { } api ? api with { ScopeId = null } : null,
            ApiReceipt = job.ApiReceipt == null ? null : "API"
        };
        foreach (var dto in all)
        {
            var editor = ToSession(dto);
            // A frozen take and a deferred local film are owned by exactly one editor.
            if (dto.Versions?.Any(v => v.Request != null && v.Request.SessionId != dto.Id) == true ||
                dto.PendingFilm is { } current && current.SessionId != dto.Id ||
                dto.DeferredFilms?.Any(j => j == null || j.SessionId != dto.Id) == true)
                throw new HistoryIdentityException("Video request");
            if (dto.ApiScopeId != null)
            {
                // Switching to local must not turn parked API sizes into local
                // defaults, nor discard either parameter set or an edited draft.
                var local = dto.InactiveParameters?.Values;
                dto.InactiveParameters = new(editor.JobOverrides);
                dto.Width = local?.Width;
                dto.Height = local?.Height;
                dto.DurationSeconds = local?.DurationSeconds;
                dto.Steps = local?.Steps;
                dto.Seed = local?.Seed;
                dto.RandomSeed = local?.RandomSeed;
                dto.LoraEnabled = local?.LoraEnabled;
                dto.LoraStrength = local?.LoraStrength;
                dto.LoraFileName = local?.LoraFileName;
                dto.Workflow = local?.Workflow;
                dto.QualityMode = local?.QualityMode;
                dto.AutomaticMedia = local?.AutomaticMedia;
                dto.AutomaticDuration = local?.AutomaticDuration;
                dto.ApiScopeId = null;
            }
            dto.ApiPending = null;
            dto.LastError = null;
            if (dto.LastStatus is not ("__local_ai_video_completed__" or "__local_ai_video_completed_without_output__"
                or "__local_ai_video_cancelled__" or "__local_ai_video_queue_cancelled__" or "__local_ai_video_failed__"
                or "completed" or "failed" or "cancelled")) dto.LastStatus = null;
            // A finished take's prompt ID can encode both the provider scope and task ID.
            // Its editable recipe and local film checkpoints are independent of that key.
            dto.Versions = dto.Versions?.Select(v => v with
                { PromptId = null, Request = v.Request == null ? null : Unbind(v.Request) }).ToArray();
            if (dto.PendingFilm != null) dto.PendingFilm = Unbind(dto.PendingFilm);
            dto.DeferredFilms = dto.DeferredFilms?.Select(Unbind).ToList();
        }
        return JsonSerializer.SerializeToNode(parsed, JsonOptions)!.AsObject();
    }
}

public sealed partial class PortableArchive
{
    private const string Works = "creative-studio.json", Films = "video-sessions.json", Chats = "sessions.json",
        Pictures = "image-sessions.json", Translations = "hanhua-sessions.json", Jobs = "hanhua-jobs.json";
    private static readonly JsonSerializerOptions Native = new(JsonSerializerDefaults.Web) { AllowDuplicateProperties = false };
    private static readonly JsonSerializerOptions TextOptions = new()
    {
        PropertyNameCaseInsensitive = true, AllowDuplicateProperties = false, IgnoreReadOnlyProperties = true,
        Converters = { new JsonStringEnumConverter(JsonNamingPolicy.CamelCase) }
    };
    private sealed record TranslationFile(
        [property: JsonPropertyName("version")] int Version,
        [property: JsonPropertyName("active_id")] string? ActiveId,
        [property: JsonPropertyName("sessions")] HanhuaSession[] Sessions,
        [property: JsonPropertyName("queue")] HanhuaQueuedStart[]? Queue,
        [property: JsonPropertyName("shelved"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
            HistoryEntry<HanhuaSession>[]? Shelved)
    {
        public IEnumerable<HanhuaSession> All() => Sessions.Concat((Shelved ?? []).Select(e => e.Session));
    }

    private static string? Value(JsonNode? node, string key) => node?[key]?.GetValue<string>();
    private static JsonObject Encode<T>(T data, JsonSerializerOptions? options = null)
        => JsonSerializer.SerializeToNode(data, options ?? Native)!.AsObject();
    private static JsonObject Parse(byte[] bytes)
    {
        var input = bytes.AsSpan();
        if (input.StartsWith(new byte[] { 239, 187, 191 })) input = input[3..];
        using var doc = JsonDocument.Parse(input.ToArray(), new JsonDocumentOptions { AllowDuplicateProperties = false });
        return JsonNode.Parse(doc.RootElement.GetRawText(), new JsonNodeOptions { PropertyNameCaseInsensitive = true })!.AsObject();
    }

    private static CreativeStudio Studio(JsonObject doc)
    {
        var book = doc.Deserialize<CreativeStudio>(Native) ?? throw new InvalidDataException();
        HistoryIdentity.RequireUnique(book.Works.Select(w => w.Id), "Work");
        HistoryIdentity.RequireUnique(book.Trips.Select(t => t.Id), "Transfer");
        HistoryIdentity.RequireUnique(book.Returns.Select(r => r.Id), "Return");
        HistoryIdentity.RequireUnique(book.Translations.Select(t => t.Id), "Translation");
        var trips = book.Trips.ToDictionary(t => t.Id);
        foreach (var result in book.Returns)
            Require(trips.TryGetValue(result.TripId, out var trip) && result.Output != null &&
                result.Output.Area == trip.Destination && result.Output.Session == trip.TargetSession);
        foreach (var item in book.Works.SelectMany(w => w.Items))
            Require(item.Versions.Count != 0 && item.Versions.All(v => v.Id == item.Id && v.Source != null));
        book.AppliedLines.Clear(); // undo tokens grant write access to an external game
        book.RestorePassageChoices();
        return book;
    }

    private static void LimitToWork(CreativeStudio book, string id)
    {
        Require(book.Works.Any(w => w.Id == id));
        book.Works.RemoveAll(w => w.Id != id);
        // Standalone SRT reviews have no work binding. A shared title is not consent to include them.
        book.SubtitleTracks.Clear();
        book.Trips.RemoveAll(t => t.WorkId != id);
        var trips = book.Trips.Select(t => t.Id).ToHashSet();
        book.Returns.RemoveAll(r => !trips.Contains(r.TripId));
        book.CaptionExports.RemoveAll(e => e.WorkId != id);
        var translations = TranslationReferences(book, text:true);
        book.Translations.RemoveAll(t => !translations.Contains(t.Id));
        var kept = book.Returns.Select(r => r.Id).ToHashSet();
        for (var i = 0; i < book.Trips.Count; ++i)
            if (book.Trips[i].PriorChoice is { } prior && !kept.Contains(prior))
                book.Trips[i] = book.Trips[i] with { PriorChoice = null };
        foreach (var slot in book.Choices.Keys.ToArray())
            if (!kept.Contains(book.Choices[slot])) book.Choices.Remove(slot);
        foreach (var slot in book.History.Keys.ToArray())
        {
            if (!book.Choices.ContainsKey(slot)) book.History.Remove(slot);
            else book.History[slot].RemoveAll(r => !kept.Contains(r));
        }
    }

    private static IEnumerable<CreativePiece> Pieces(CreativeStudio b) =>
        b.Works.SelectMany(w => w.Items).SelectMany(i => i.Versions).Select(v => v.Source)
        .Concat(b.Trips.Select(t => t.Source)).Concat(b.Trips.SelectMany(t => t.BoardSources ?? []))
        .Concat(b.Trips.SelectMany(t => t.Picks).Select(p => p.Source))
        .Concat(b.Returns.Select(r => r.Output))
        .Concat(b.CaptionExports.SelectMany(e => new[] { e.Origin, e.Output, e.Version }).OfType<CreativePiece>());

    // The translation workspace holds both text translations inside the studio
    // and independent image/game editors. Their ID namespaces can overlap.
    private static HashSet<string> TranslationReferences(CreativeStudio book, bool text)
    {
        var drafts = book.Translations.Select(t => t.Id).ToHashSet(StringComparer.Ordinal);
        var targets = book.Trips.Where(t => t.Destination == StudioArea.Translation &&
            ((t.Source.Picture == null || t.Source.Cue != null) && drafts.Contains(t.TargetSession)) == text);
        var sources = Pieces(book).Where(p => p.Area == StudioArea.Translation &&
            (p.Item is "translation" or "source") == text);
        return targets.Select(t => t.TargetSession).Concat(sources.Select(p => p.Session)).ToHashSet(StringComparer.Ordinal);
    }

    private static HashSet<string> References(CreativeStudio b, StudioArea area) =>
        area == StudioArea.Translation ? TranslationReferences(b, text:false) :
        b.Trips.Where(t => t.Destination == area).Select(t => t.TargetSession)
            .Concat(area == StudioArea.Chat ? [] : Pieces(b).Where(p => p.Area == area).Select(p => p.Session))
            .ToHashSet(StringComparer.Ordinal);

    // The same unsubmitted editor can be pointed at another file. The work owns
    // the saved picture versions, not whichever draft happens to have that ID now.
    private static void SelectWorkDrafts(string root, CreativeStudio book, JsonObject forms, JsonObject? jobs,
        Dictionary<string, string> confirmed, CancellationToken stop)
    {
        var originals = Pieces(book).Where(p => p.Area == StudioArea.Translation && p.Item == "art")
            .Select(p => (Id: p.Session, Piece: p))
            .Concat(book.Trips.Where(t => t.Destination == StudioArea.Translation
                && t.Source is { Picture: not null, Cue: null }).Select(t => (Id: t.TargetSession, Piece: t.Source)))
            .ToLookup(p => p.Id, p => p.Piece, StringComparer.Ordinal);
        var results = Pieces(book).Where(p => p.Area == StudioArea.Translation
            && (p.Item.StartsWith("translated/", StringComparison.Ordinal) || p.Item.StartsWith("manual/", StringComparison.Ordinal)))
            .ToLookup(p => p.Session, StringComparer.Ordinal);
        if (originals.Count == 0 && results.Count == 0) return;
        var records = jobs?["jobs"]?.AsArray().ToLookup(j => Value(j, "id"));
        var store = new ImageSessionStore(root);
        var forbidden = PrivateFolders(root);
        foreach (var entry in Entries(forms, Translations).Where(e => originals.Contains(e.Id) || results.Contains(e.Id)).ToArray())
        {
            stop.ThrowIfCancellationRequested();
            var form = entry.Row.Deserialize<HanhuaSession>(TextOptions)!;
            // Preserve a metadata-only editor. An old short version or a manual
            // return by itself cannot authorize any input, output or task.
            if (string.IsNullOrWhiteSpace(form.SourcePath) && form.JobId == null && form.ResultSourcePath == null
                && form.ResultOutputPath == null && form.ResultStatus == null && originals[form.Id].All(p => p.Picture == null)) continue;
            var saved = originals[form.Id].Where(p => p.MatchesPictureVersion(p.Picture))
                .DistinctBy(p => p.Picture, StringComparer.OrdinalIgnoreCase).ToArray();
            bool Selected(string path)
            {
                try
                {
                    if (saved.Length == 0 || !HanhuaCatchUp.ImageSuffixes.Contains(Path.GetExtension(path))
                        || forbidden(Plain(path))) return false;
                    var hash = confirmed.TryGetValue(path, out var digest) ? digest : VerifyComicFile(path, stop);
                    if (!saved.Any(p => p.MatchesPictureVersion(hash))) return false;
                    confirmed[path] = hash; // Gather checks it again when reading the payload.
                    return true;
                }
                catch (Exception e) when (ComicUnavailable(e)) { return false; }
            }

            var receipt = HanhuaSessionWorkspace.RestoredResult(form);
            var job = form.JobId == null ? null : records?[form.JobId].SingleOrDefault()?.Deserialize<HanhuaJob>(TextOptions);
            var linked = job ?? receipt;
            var chosenOutput = linked?.Kind == HanhuaKind.Image && results[form.Id].Any(p =>
                p.Item == "translated/" + linked.Id && p.MatchesPictureVersion(p.Picture));
            var ownsResult = chosenOutput || linked?.Kind == HanhuaKind.Image && Selected(linked.SourcePath);
            if (form.Kind == HanhuaKind.Image && (Selected(form.SourcePath)
                || chosenOutput && HanhuaCatchUp.SameSource(form.SourcePath, linked!.SourcePath)))
            {
                // Queue ownership can remove JobId while old result paths remain
                // on the editable form. Only its selected input and terms belong.
                if (!ownsResult)
                {
                    var draft = new HanhuaSession(form.Id, form.Title, form.SourcePath, form.Kind, form.Engine, null,
                        form.UpdatedAt, form.Glossary, IsUnsubmittedDraft: form.IsUnsubmittedDraft) { ApiScopeId = form.ApiScopeId };
                    entry.Row.ReplaceWith(Encode(draft, TextOptions));
                    continue;
                }
                if (receipt == null || job == null || HanhuaCatchUp.SameSource(job.SourcePath, receipt.SourcePath)) continue;
            }

            // A re-encoded picture can differ from the file on disk. If there is
            // no positive match, reopen just the kept copy, without the new terms.
            var only = saved.Length == 1 ? saved[0] : null;
            var safe = ownsResult ? HanhuaSessionWorkspace.FromJob(linked!) with { Id = form.Id }
                : new HanhuaSession(form.Id, only?.Caption ?? HanhuaSession.DraftTitle,
                    only == null ? "" : store.AssetPath(only.Picture!), HanhuaKind.Image, HanhuaEngine.LocalQwen,
                    null, IsUnsubmittedDraft: true);
            entry.Row.ReplaceWith(Encode(safe, TextOptions));
        }
    }

    private static JsonObject Normalize(string name, JsonObject raw, bool restoring = false, string? sourceRoot = null)
    {
        if (raw["version"] != null)
            Require(raw["version"]!.GetValue<int>() == 1 || name == Translations && raw["version"]!.GetValue<int>() == 0);
        switch (name)
        {
            case Chats: return ConversationSessionStore.PortableChats(raw, restoring);
            case Films: return VideoSessionStore.PortableFilms(raw, restoring);
            case Works:
                var studio = Studio(raw);
                Require(studio.SubtitleTracks != null);
                HistoryIdentity.RequireUnique(studio.SubtitleTracks!.Select(t => t?.Id), "Subtitle");
                foreach (var track in studio.SubtitleTracks!) SubtitleReview.ValidateTrack(track);
                return Encode(studio);
            case Pictures:
                var images = raw.Deserialize<ImageWorkspace>(Native) ?? throw new InvalidDataException();
                ImageSessionStore.PreparePortable(images, sourceRoot);
                if (restoring) images.CheckRestoredBatchLimits();
                foreach (var item in AllImages(images))
                {
                    item.Error = null;
                    item.UnsentContinuationId = null;
                    if (item.ApiReceipt != null) item.ApiReceipt = "API";
                    if (item.ApiScopeId != null) item.SelectTarget(null);
                    // Preserve the submitted size of a parked API attempt.
                    // Only a draft has no original attempt to preserve.
                    if (item.State == ImageState.Draft && !item.Settings.IsValid)
                        item.Settings = item.DraftSettings;
                }
                if (restoring && images.Sessions.Count == 0) images.NewDraft();
                return Encode(images);
            case Translations:
                var forms = raw.Deserialize<TranslationFile>(TextOptions) ?? throw new InvalidDataException();
                Require(forms.Version is 0 or 1 && forms.Sessions != null);
                if (restoring && forms.Sessions.Length == 0)
                    forms = forms with { Sessions = [HanhuaSessionWorkspace.FromJobs([]).Active] };
                HistoryIdentity.RequireUnique(forms.All().Select(s => s?.Id), "Translation");
                var active = forms.Sessions.Length == 0 ? "" :
                    HistoryIdentity.ActiveId(forms.Sessions.Select(s => s.Id), forms.ActiveId, "Translation");
                static HanhuaSession Detached(HanhuaSession s) => s with
                {
                    ResultMessage = null, ResultGameReady = false, ResultCoverageRunId = null, ResultHistoryOnly = s.ResultStatus is not null,
                    ResultProgress = s.ResultProgress is { } progress ? progress with { WorkPath = null } : null,
                    ResultStatus = s.ResultStatus is HanhuaJobStatus.Queued or HanhuaJobStatus.Running or HanhuaJobStatus.Cancelling
                        ? HanhuaJobStatus.Interrupted : s.ResultStatus,
                    Engine = HanhuaEngine.LocalQwen, ApiScopeId = null, ResultApiScopeId = null
                };
                return Encode(forms with { Queue = [], ActiveId = active,
                    Sessions = forms.Sessions.Select(Detached).ToArray(),
                    Shelved = forms.Shelved?.Select(e => e.Map(Detached)).ToArray() }, TextOptions);
            case Jobs:
                var jobs = raw.Deserialize<HanhuaSnapshot>(TextOptions) ?? throw new InvalidDataException();
                Require(jobs.SchemaVersion == 1);
                HistoryIdentity.RequireUnique(jobs.Jobs.Select(s => s.Id), "Job");
                var safe = jobs.Jobs.Select(j => j with
                {
                    Status = j.IsActive ? HanhuaJobStatus.Interrupted : j.Status,
                    HistoryOnly = true, CoverageRunId = null,
                    Message = null, Error = null, GameReady = false, ApiScopeId = null, ApiPolicy = null, WorkPath = null
                }).ToArray();
                return new JsonObject { ["schema_version"] = 1, ["jobs"] = JsonSerializer.SerializeToNode(safe, TextOptions) };
            default: throw new InvalidDataException();
        }
    }

    public static PortableArchive ForWork(string root, string workId, CancellationToken stop = default, string? comicPackRoot = null)
        => Collect(root, ArchiveKind.Work, workId, null, stop, comicPackRoot);
    public static PortableArchive ForLibrary(string root, CancellationToken stop = default, string? comicPackRoot = null)
        => Collect(root, ArchiveKind.Library, null, null, stop, comicPackRoot);
    public static PortableArchive ForImage(string root, string imageId, string model, CancellationToken stop = default)
        => Collect(root, ArchiveKind.Picture, imageId, model, stop);

    private static IEnumerable<Link> Connections(string document, JsonObject doc)
    {
        if (document == Works) yield break;
        foreach (var item in Entries(doc, document))
            if (HasConnection(item.Row)) yield return new Link(document, item.Id);
    }

    private static PortableArchive Collect(string root, ArchiveKind kind, string? id, string? model, CancellationToken stop, string? comicPackRoot = null)
    {
        stop.ThrowIfCancellationRequested();
        var comicReceipts = new List<HanhuaJob>();
        var documents = new Dictionary<string, JsonObject>();
        var sources = new List<FileStream>();
        var disconnected = new List<Link>();
        var confirmed = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        JsonObject? Load(string file)
        {
            stop.ThrowIfCancellationRequested();
            var path = Plain(Path.Combine(root, "data", file));
            try
            {
                var source = File.OpenRead(path);
                sources.Add(source);
                var doc = Parse(Bytes(source, source.Length));
                if (doc["version"] != null) Require(doc["version"]!.GetValue<int>() == 1
                    || file == Translations && doc["version"]!.GetValue<int>() == 0);
                return doc;
            }
            catch (FileNotFoundException) { return null; }
            catch (DirectoryNotFoundException) { return null; }
        }
        void Add(string name, JsonObject? doc)
        {
            if (doc == null) return;
            comicReceipts.AddRange(ComicReceipts(name, doc));
            disconnected.AddRange(Connections(name,doc));
            documents[name] = Normalize(name, doc, sourceRoot: root);
        }
        try
        {
            CreativeStudio? selection = null;
            if (kind != ArchiveKind.Picture)
            {
                var lease = Plain(Path.Combine(root, "data", Works + ".lock"));
                if (File.Exists(lease))
                {
                    var file = File.OpenRead(lease);
                    sources.Add(file);
                    Require(file.Length == 0);
                }
                var studio = Load(Works);
                if (kind == ArchiveKind.Work)
                {
                    selection = Studio(studio ?? throw new InvalidDataException());
                    LimitToWork(selection, id!);
                    studio = Encode(selection);
                }
                Add(Works, studio);
                var sharedJobs = new HashSet<string>(StringComparer.Ordinal);
                var jobFile = new Lazy<JsonObject?>(() => Load(Jobs));
                void Include(string name, StudioArea area)
                {
                    var ids = selection == null ? null : References(selection, area);
                    if (ids?.Count == 0) return;
                    if (Load(name) is not { } doc) return;
                    var filtered = FilterSessions(doc, ids, name, sharedJobs);
                    if (selection != null && name == Translations && filtered != null)
                        SelectWorkDrafts(root, selection, filtered, jobFile.Value, confirmed, stop);
                    Add(name, filtered);
                }
                Include(Chats, StudioArea.Chat);
                Include(Films, StudioArea.Video);
                Include(Translations, StudioArea.Translation);
                if ((selection == null || documents.ContainsKey(Translations)) && jobFile.Value is { } jobs)
                {
                    if (selection != null)
                    {
                        var wanted = JobIds(documents[Translations]);
                        var list = jobs["jobs"]!.AsArray();
                        foreach (var j in list.ToArray())
                            if (Value(j,"id") is not { } owner || !wanted.Contains(owner)) list.Remove(j);
                    }
                    // A finished receipt may be shared. Never turn an unresolved
                    // waiting operation into a receipt for the first editor.
                    if (sharedJobs.Count > 0 && jobs["jobs"]!.AsArray().Any(j =>
                        Value(j,"id") is { } job && sharedJobs.Contains(job) &&
                        j!["status"]?.Deserialize<HanhuaJobStatus>(TextOptions) == HanhuaJobStatus.Queued))
                        throw new HistoryIdentityException("Translation queue");
                    if (selection == null || jobs["jobs"]!.AsArray().Count != 0) Add(Jobs, jobs);
                }
            }
            if (selection == null || References(selection, StudioArea.Image).Count != 0)
            {
                var images = Load(Pictures);
                if (kind == ArchiveKind.Picture) Require(images != null);
                if (images != null)
                {
                    var chosen = SelectImages(images, selection, kind == ArchiveKind.Picture ? id : null, exportRoot: root);
                    if (kind == ArchiveKind.Picture && chosen?["sessions"]?[0]?["apiReceipt"] != null) model = "API";
                    Add(Pictures, chosen);
                }
            }
        }
        finally { foreach (var source in sources) source.Dispose(); }
        var result = new PortableArchive(new(1, kind, DateTimeOffset.UtcNow, model, documents, [], disconnected));
        result.Gather(root, stop, comicReceipts, comicPackRoot, confirmed);
        Require(result._catalog.HasRecords);
        stop.ThrowIfCancellationRequested();
        return result;
    }

    public IEnumerable<ArchiveRow> Rows()
    {
        foreach (var document in DocumentRows()) yield return document;
        var disconnected = _catalog.Connections.ToHashSet();
        foreach (var (name, doc) in _catalog.Documents)
        {
            if (name == Works && doc["subtitleTracks"] is JsonArray tracks)
                foreach (var track in tracks)
                    yield return new("subtitle", Value(track, "id") ?? throw new InvalidDataException(),
                        Value(track, "name") ?? "", track?["changed"]?.Deserialize<DateTimeOffset>());
            var area = name switch { Chats => "chat", Works => "work", Films => "video", Pictures => "image",
                Translations => "translation", _ => "job" };
            foreach (var item in Entries(doc, name))
            {
                var row = item.Row;
                var date = row["updatedAt"] ?? row["UpdatedAt"] ?? row["updated_utc"];
                var title = Value(row, "title") ?? Value(row, "Title") ?? Value(row, "name") ?? Value(row, "prompt");
                var id = item.Id;
                var updated = date?.Deserialize<DateTimeOffset>();
                yield return new(area, id, string.IsNullOrWhiteSpace(title) ? Value(row, "draft") ?? "" : title,
                    updated == DateTimeOffset.MinValue ? null : updated, disconnected.Contains(new(name,id)))
                    { Location = item.Location };
            }
        }
    }
}
