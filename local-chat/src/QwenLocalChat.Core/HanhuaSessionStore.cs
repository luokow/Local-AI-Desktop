using System.Text.Json;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

public sealed record HanhuaSessionState(
    HanhuaSessionWorkspace Workspace,
    IReadOnlyList<HanhuaQueuedStart> Queue)
{
    public bool HasSavedSessions { get; init; }
    public IReadOnlyList<HanhuaJob> UnconfirmedJobs { get; init; } = [];
    public IReadOnlyList<HanhuaJob> RecoveredResults { get; init; } = [];
}

public sealed class HanhuaSessionStore
{
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = true,
        PropertyNameCaseInsensitive = true,
        Converters = { new JsonStringEnumConverter(JsonNamingPolicy.CamelCase) },
    };

    private readonly string _path;
    // Keep the original partial view immutable. Changing selection alone touches UpdatedAt.
    private sealed record Fallback(HanhuaSession[] Sessions, HanhuaQueuedStart[] Queue, HanhuaJob[] Jobs,
        bool InvalidIds, bool JobsUnreadable = false);
    private Fallback? _fallback;
    public bool HasIdentityConflict => _fallback is { InvalidIds: true };
    private (string? ActiveId, HanhuaSession[] Sessions)? _pendingLegacy;
    public bool JobsReadPending => _pendingLegacy is not null || _fallback is { JobsUnreadable: true };

    public HanhuaSessionStore(string path) => _path = path;

    private static void CheckOwners(IReadOnlyList<HanhuaSession> sessions, IReadOnlyList<HanhuaQueuedStart> queue)
    {
        HistoryIdentity.RequireUnique(sessions.Select(s => s?.Id), "汉化会话");
        if (queue.Count == 0) return;
        // A submitted entry references its editor. Enqueuing a second payload under
        // the same key replaces the first one, so never publish that ambiguity.
        HistoryIdentity.RequireUnique(queue.Select(q => q?.SessionId), "汉化队列");
        var submitted = new HashSet<string>(StringComparer.Ordinal);
        foreach (var entry in queue)
        {
            var owner = sessions.FirstOrDefault(s => s.Id == entry.SessionId);
            if (owner is null || (!string.IsNullOrWhiteSpace(owner.JobId) && !submitted.Add(owner.JobId)))
                throw new HistoryIdentityException("汉化队列");
        }
    }

    public void Save(HanhuaSessionWorkspace workspace, IReadOnlyList<HanhuaQueuedStart> queue)
    {
        if (workspace.Sessions.Count == 0) return;
        if (HasIdentityConflict) throw new HistoryIdentityException("汉化记录");
        if (_fallback is not null) throw new IOException("Reload the existing translation sessions before saving.");
        if (JobsReadPending) throw new IOException("Reload the original translation jobs before saving the queue.");
        CheckOwners(workspace.Sessions, queue);
        HistoryIdentity.RequireUnique(workspace.Sessions.Select(s => s.Id).Concat(workspace.Shelved.Select(e => e.Session.Id)), "汉化会话");
        var document = new Document(1, workspace.Active.Id, workspace.Sessions.ToArray(), queue.ToArray())
        {
            Shelved = workspace.Shelved.Count == 0 ? null : workspace.Shelved.ToArray()
        };
        HanhuaStateFile.Write(_path, JsonSerializer.Serialize(document, JsonOptions));
    }

    // Only a deliberate close may retry the initial read. Ordinary saves, including
    // workspace transfers, must never publish a jobs-only view as a complete history.
    public HanhuaSessionState? SaveWindowDraft(HanhuaSessionWorkspace workspace, IReadOnlyList<HanhuaQueuedStart> queue,
        HanhuaJobStore? jobs = null)
    {
        if (_fallback is not { } before)
        {
            if (JobsReadPending && jobs is not null) return SaveAfterJobRead(workspace, jobs);
            Save(workspace, queue);
            return null;
        }

        HistoryIdentity.RequireUnique(workspace.Sessions.Select(s => s?.Id), "汉化会话");
        if (!queue.SequenceEqual(before.Queue)
            || before.Sessions.Any(old => old.JobId is not null && !workspace.Sessions.Any(s => s.Id == old.Id)))
            throw new IOException("Cannot reconcile changes to submitted translation jobs from a partial history.");
        var drafts = new List<HanhuaSession>();
        string? selected = null;
        foreach (var form in workspace.Sessions)
        {
            var original = before.Sessions.FirstOrDefault(s => s.Id == form.Id);
            if (original is not null && original.JobId == form.JobId && original.SourcePath == form.SourcePath
                && original.Kind == form.Kind && original.Engine == form.Engine && original.Glossary == form.Glossary
                && original.ApiScopeId == form.ApiScopeId)
                continue;

            var draft = form;
            if (form.JobId is not null || original?.JobId is not null)
            {
                if (form.JobId is null || original?.JobId != form.JobId
                    || !before.Jobs.Any(job => job.Id == form.JobId && (!job.IsActive || job.Status == HanhuaJobStatus.Queued)))
                    throw new IOException("Cannot merge a changed submission from a partial history.");
                // A queued form remains editable. Its job ID need not be the saved
                // editor ID. Append a draft without a receipt or a queue entry.
                draft = new HanhuaSessionWorkspace().NewSession(form.Engine, form.Kind) with
                {
                    SourcePath = form.SourcePath, Title = HanhuaSession.TitleFor(form.SourcePath),
                    Glossary = form.Glossary, ApiScopeId = form.ApiScopeId, IsUnsubmittedDraft = true
                };
            }
            if (form.Id == workspace.Active.Id) selected = draft.Id;
            drafts.Add(draft);
        }
        if (drafts.Count == 0) return null;

        // A failed read, conflict or failed replacement leaves the same retry available.
        // Both files may have been locked. The empty fallback cannot reconstruct
        // a legacy queue, even when the session file is now readable.
        IReadOnlyList<HanhuaJob> receipts = before.Jobs;
        var jobsReadable = !before.JobsUnreadable;
        if (!jobsReadable && jobs is not null && jobs.TryLoad(out var snapshot, requireExisting: true))
        {
            receipts = snapshot.Jobs;
            jobsReadable = true;
        }
        var retry = new HanhuaSessionStore(_path);
        var recovered = retry.Read(receipts, out var source, recovering: true);
        if (!recovered.HasSavedSessions || source is null)
            throw new IOException("The existing translation history is still unreadable.");
        if (!jobsReadable && source.Queue is null)
            throw new IOException("The original translation jobs are still unavailable.");
        var saved = recovered.Workspace;
        HistoryIdentity.RequireUnique(drafts.Concat(saved.Sessions).Select(s => s.Id), "汉化会话");
        if (drafts.Any(draft => saved.Sessions.Any(s => s.JobId == draft.Id)))
            throw new IOException("A new translation draft conflicts with an existing session.");
        var active = selected ?? saved.Active.Id;
        saved.ReplaceAll([.. drafts, .. saved.Sessions], active);
        // The runtime may refresh receipts or detect an unconfirmed job. Append
        // only the new drafts to the on-disk document, leaving the stored queue alone.
        var merged = source with { Version = 1, ActiveId = active, Sessions = [.. drafts, .. source.Sessions] };
        HanhuaStateFile.Write(_path, JsonSerializer.Serialize(merged, JsonOptions));
        _fallback = null;
        return recovered;
    }

    public HanhuaSessionState Load(
        IReadOnlyList<HanhuaJob> jobs,
        HanhuaEngine defaultEngine = HanhuaEngine.LocalQwen, HanhuaKind defaultKind = HanhuaKind.Game,
        bool jobsReadable = true)
    {
        var state = Read(jobs, out var source, defaultEngine, defaultKind);
        // An explicit queue (including []) stands on its own. Older documents
        // need the task library to distinguish a waiting submission from a draft.
        if (!jobsReadable && _fallback is { } partial)
            _fallback = partial with { JobsUnreadable = true };
        _pendingLegacy = !jobsReadable && _fallback is null && source?.Queue is null
            ? (source?.ActiveId, source?.Sessions ?? []) : null;
        return state;
    }

    public HanhuaSessionState SaveAfterJobRead(HanhuaSessionWorkspace workspace, HanhuaJobStore jobs)
    {
        if (_pendingLegacy is not { } original || !jobs.TryLoad(out var snapshot, requireExisting:true))
            throw new IOException("The original translation jobs are still unavailable.");

        // Reconstruct submissions from the saved glossary, never a form edited
        // during the lock. Do not overwrite a concurrent change to that history.
        var retry = new HanhuaSessionStore(_path);
        var restored = retry.Read(snapshot.Jobs, out var source);
        if (retry.HasIdentityConflict) throw new HistoryIdentityException("汉化记录");
        if (retry._fallback is not null || source?.Queue is not null || original.ActiveId != source?.ActiveId ||
            !original.Sessions.SequenceEqual(source?.Sessions ?? []))
            throw new IOException("The original translation sessions changed or are still unavailable.");
        var forms = workspace.Sessions.ToList();
        foreach (var saved in restored.Workspace.Sessions.Where(s => s.JobId is not null))
        {
            var index = forms.FindIndex(form => form.Id == saved.Id);
            if (index < 0)
            {
                forms.Add(saved);
                continue;
            }
            var edited = forms[index];
            if (edited.JobId != saved.JobId) throw new HistoryIdentityException("汉化任务");
            forms[index] = saved with
            {
                SourcePath = edited.SourcePath, Kind = edited.Kind, Engine = edited.Engine,
                Glossary = edited.Glossary, ApiScopeId = edited.ApiScopeId, IsUnsubmittedDraft = edited.IsUnsubmittedDraft,
                Title = restored.Queue.Any(entry => entry.SessionId == edited.Id) ? saved.Title : edited.Title,
                UpdatedAt = edited.UpdatedAt > saved.UpdatedAt ? edited.UpdatedAt : saved.UpdatedAt
            };
        }
        restored.Workspace.ReplaceAll(forms, workspace.Active.Id);
        retry.Save(restored.Workspace, restored.Queue);
        _pendingLegacy = null;
        return restored;
    }

    private HanhuaSessionState Read(IReadOnlyList<HanhuaJob> jobs, out Document? source,
        HanhuaEngine defaultEngine = HanhuaEngine.LocalQwen, HanhuaKind defaultKind = HanhuaKind.Game,
        bool recovering = false)
    {
        source = null;
        var workspace = new HanhuaSessionWorkspace();
        var queue = new List<HanhuaQueuedStart>();
        var unconfirmed = new List<HanhuaJob>();
        var recoveredResults = new List<HanhuaJob>();
        var hasQueueRecord = false;
        var hasSavedSessions = false;
        var unreadable = false;
        var invalidIds = false;
        try
        {
            // Read distinguishes an absent file from denied access. File.Exists cannot.
            var json = HanhuaStateFile.Read(_path);
            var document = json is null ? null : JsonSerializer.Deserialize<Document>(json, JsonOptions);
            // An absent file permits jobs-only migration. A present but unrecognized
            // file must survive the initial save just as it would a close retry.
            if ((json is not null || recovering) && document is not { Version: 0 or 1, Sessions.Length: > 0 })
                throw new JsonException("Unrecognized translation sessions.");
            if (document?.Sessions is { Length: > 0 })
            {
                CheckOwners(document.Sessions, document.Queue ?? []);
                HistoryIdentity.RequireUnique(document.Sessions.Select(s => s.Id)
                    .Concat((document.Shelved ?? []).Select(e => e?.Session?.Id)), "汉化会话");
                if (document.Queue is null)
                {
                    // Only a legacy waiting job needs an inferred owner. Finished
                    // receipts can be shared by catch-ups, and drafts have no job.
                    var pending = jobs.Where(job => job.Status == HanhuaJobStatus.Queued)
                        .Select(job => job.Id).ToHashSet(StringComparer.Ordinal);
                    HistoryIdentity.RequireUnique(document.Sessions.Select(s => s.JobId)
                        .Where(id => id is not null && pending.Contains(id)), "汉化排队任务");
                }
                source = document;
                var activeId = HistoryIdentity.ActiveId(document.Sessions.Select(s => s.Id), document.ActiveId, "汉化会话");
                workspace.ReplaceAll(document.Sessions, activeId);
                workspace.Shelf.AddRange(document.Shelved ?? []);
                hasSavedSessions = true;
                hasQueueRecord = document.Queue is not null;
                foreach (var entry in document.Queue ?? [])
                {
                    var session = workspace.Sessions.Single(s => s.Id == entry.SessionId);
                    var job = jobs.FirstOrDefault(j => j.Id == session.JobId);
                    if (job is not null && job.Status != HanhuaJobStatus.Queued)
                    {
                        // The job can advance before the queue removal reaches disk.
                        // Complete the same draft split as dequeue/cancel, only for
                        // the submitted source that actually produced the receipt.
                        if (!string.IsNullOrWhiteSpace(session.SourcePath) && job.Kind == entry.Kind && job.Engine == entry.Engine
                            && HanhuaCatchUp.SameSource(job.SourcePath, entry.SourcePath) && entry.HasEdits(session))
                            workspace.SeparateQueuedDraft(entry);
                        continue;
                    }
                    // Old entries had no glossary. Freeze their saved value before editing resumes.
                    queue.Add(entry with { Glossary = entry.Glossary ?? session.Glossary });
                }
            }
        }
        catch (Exception error) when (error is JsonException or IOException or UnauthorizedAccessException)
        {
            // The jobs-only fallback has no private drafts or submitted glossary.
            // Do not treat it as an older document without a queue.
            invalidIds = error is HistoryIdentityException;
            if (recovering && invalidIds) throw;
            unreadable = true;
        }

        if (workspace.Sessions.Count == 0)
            workspace = HanhuaSessionWorkspace.FromJobs(jobs, defaultEngine, defaultKind);

        // A job may already have finished and dropped out of the live queue.
        // Its persisted submission still identifies the editor that gets the receipt.
        var submissions = source?.Queue ?? [];
        foreach (var saved in jobs)
        {
            var job = saved;
            // Imported editors initially share the job ID, but keep their own ID on a
            // fresh run. Only JobId links the receipt and the submitted queue entry.
            var existing = workspace.Sessions.FirstOrDefault(s => s.JobId == saved.Id
                && workspace.JobIdFor(s, submissions) is not null);
            var submitted = existing is null ? null : queue.FirstOrDefault(q => q.SessionId == existing.Id);
            if (submitted is null && existing is not null && HanhuaSessionWorkspace.NewerResult(existing, saved) is { } completed)
            {
                job = completed;
                recoveredResults.Add(completed);
            }
            if (job.Status == HanhuaJobStatus.Queued && (hasQueueRecord && submitted is null
                || job.ApiScopeId != submitted?.ApiScopeId))
            {
                if (submitted is not null) queue.Remove(submitted);
                // The older client could leave an orphan after launching an unsubmitted directory.
                // Never infer consent to run it from the obsolete "queued" status alone.
                const string reason = "未找到已确认的排队内容。请核对目录和引擎后重新开始。";
                job = job with { Status = HanhuaJobStatus.Failed, Message = reason, Error = reason };
                unconfirmed.Add(job);
                // The cancellation stands, but it supplies no owner for a shared receipt.
                if (existing is not null && workspace.Sessions.Any(s => s.Id != existing.Id && s.JobId == job.Id))
                    continue;
            }
            if (existing is null)
            {
                if (!job.IsActive && workspace.Shelved.Any(e => e.Session.JobId == job.Id)) continue;
                var restored = HanhuaSessionWorkspace.FromJob(job);
                // An older result still needs its own editor when its original ID
                // belongs to a rerun or an independent draft with no JobId.
                var suffix = 1;
                while (workspace.Sessions.Any(s => s.Id == restored.Id) || workspace.Shelved.Any(e => e.Session.Id == restored.Id))
                    restored = restored with { Id = $"{job.Id}-restored-{suffix++}" };
                workspace.Append(restored);
                continue;
            }

            // The queue owns the submitted arguments. The session holds the editable form.
            if (job.Status == HanhuaJobStatus.Queued)
            {
                // For a legacy document the queue is reconstructed below. Its job
                // supplies the submission, not the user's next editable form.
                workspace.Restore(existing.WithJobReceipt(job) with
                {
                    Title = HanhuaSession.TitleFor(submitted?.SourcePath ?? job.SourcePath)
                });
                continue;
            }
            workspace.Restore(existing.WithJobReceipt(job) with
            {
                // A completed or interrupted job refreshes the receipt, not the next submission.
                // Restore the job arguments only for a running job with no editable form.
                Title = job.IsActive ? HanhuaSession.TitleFor(job.SourcePath) : existing.Title,
                SourcePath = job.IsActive ? job.SourcePath : existing.SourcePath,
                Kind = job.IsActive ? job.Kind : existing.Kind,
                Engine = job.IsActive ? job.Engine : existing.Engine,
                ApiScopeId = job.IsActive ? job.ApiScopeId : existing.ApiScopeId,
                UpdatedAt = job.UpdatedUtc > existing.UpdatedAt ? job.UpdatedUtc : existing.UpdatedAt,
            });
        }

        foreach (var job in jobs.Where(job => !unreadable && !hasQueueRecord && job.Status == HanhuaJobStatus.Queued))
        {
            var session = workspace.Sessions.FirstOrDefault(item => item.JobId == job.Id);
            if (session is null || recoveredResults.Any(result => result.Id == job.Id)
                || queue.Any(item => item.SessionId == session.Id)) continue;
            queue.Add(new HanhuaQueuedStart(session.Id, job.SourcePath, job.Kind, job.Engine, false, session.Glossary));
        }

        _fallback = unreadable ? new(workspace.Sessions.ToArray(), queue.ToArray(), jobs.ToArray(), invalidIds) : null;
        return new HanhuaSessionState(workspace, queue)
        {
            HasSavedSessions = hasSavedSessions,
            UnconfirmedJobs = unconfirmed,
            RecoveredResults = recoveredResults,
        };
    }

    private sealed record Document(
        [property: JsonPropertyName("version")] int Version,
        [property: JsonPropertyName("active_id"), JsonConverter(typeof(HistoryIdConverter))] string ActiveId,
        [property: JsonPropertyName("sessions")] HanhuaSession[] Sessions,
        [property: JsonPropertyName("queue")] HanhuaQueuedStart[] Queue)
    {
        [JsonPropertyName("shelved"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
        public HistoryEntry<HanhuaSession>[]? Shelved { get; init; }
    }
}
