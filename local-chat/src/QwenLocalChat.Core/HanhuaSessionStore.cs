using System.Text.Json;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

public sealed record HanhuaSessionState(
    HanhuaSessionWorkspace Workspace,
    IReadOnlyList<HanhuaQueuedStart> Queue)
{
    public bool HasSavedSessions { get; init; }
    public IReadOnlyList<HanhuaJob> UnconfirmedJobs { get; init; } = [];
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
    private bool _unreadable;

    public HanhuaSessionStore(string path) => _path = path;

    public void Save(HanhuaSessionWorkspace workspace, IReadOnlyList<HanhuaQueuedStart> queue)
    {
        if (workspace.Sessions.Count == 0) return;
        if (_unreadable) throw new IOException("Reload the existing translation sessions before saving.");
        var document = new Document(
            1,
            workspace.Active.Id,
            workspace.Sessions.ToArray(),
            queue.Where(item => workspace.Sessions.Any(session => session.Id == item.SessionId)).ToArray());
        HanhuaStateFile.Write(_path, JsonSerializer.Serialize(document, JsonOptions));
    }

    public HanhuaSessionState Load(
        IReadOnlyList<HanhuaJob> jobs,
        HanhuaEngine defaultEngine = HanhuaEngine.LocalQwen)
    {
        var workspace = new HanhuaSessionWorkspace();
        var queue = new List<HanhuaQueuedStart>();
        var unconfirmed = new List<HanhuaJob>();
        var hasQueueRecord = false;
        var hasSavedSessions = false;
        _unreadable = false;
        if (File.Exists(_path))
        {
            try
            {
                var json = HanhuaStateFile.Read(_path);
                var document = json is null ? null : JsonSerializer.Deserialize<Document>(json, JsonOptions);
                if (document?.Sessions is { Length: > 0 })
                {
                    workspace.ReplaceAll(document.Sessions, document.ActiveId ?? "");
                    hasSavedSessions = true;
                    hasQueueRecord = document.Queue is not null;
                    foreach (var entry in document.Queue ?? [])
                    {
                        var session = workspace.Sessions.FirstOrDefault(s => s.Id == entry.SessionId);
                        if (session is null) continue;
                        var job = jobs.FirstOrDefault(j => j.Id == session.JobId);
                        // A terminal/running job can survive a crash between the two file saves.
                        if (job is not null && job.Status != HanhuaJobStatus.Queued) continue;
                        // Old entries had no glossary. Freeze their saved value before editing resumes.
                        queue.Add(entry with { Glossary = entry.Glossary ?? session.Glossary });
                    }
                }
            }
            catch (Exception error) when (error is JsonException or IOException or UnauthorizedAccessException)
            {
                // The jobs-only fallback has no private drafts or glossary. Never
                // replace an unreadable session file with that partial view.
                _unreadable = true;
                workspace = HanhuaSessionWorkspace.FromJobs(jobs, defaultEngine);
            }
        }

        if (workspace.Sessions.Count == 0)
            workspace = HanhuaSessionWorkspace.FromJobs(jobs, defaultEngine);

        foreach (var saved in jobs)
        {
            var job = saved;
            if (job.Status == HanhuaJobStatus.Queued && hasQueueRecord &&
                !workspace.Sessions.Any(s => (s.JobId == saved.Id || s.Id == saved.Id)
                    && queue.Any(q => q.SessionId == s.Id)))
            {
                // The older client could leave an orphan after launching an unsubmitted directory.
                // Never infer consent to run it from the obsolete "queued" status alone.
                const string reason = "未找到已确认的排队内容。请核对目录和引擎后重新开始。";
                job = job with { Status = HanhuaJobStatus.Failed, Message = reason, Error = reason };
                unconfirmed.Add(job);
            }
            var restored = HanhuaSessionWorkspace.FromJob(job);
            var existing = workspace.Sessions.FirstOrDefault(item => item.Id == restored.Id || item.JobId == restored.JobId);
            if (existing is null)
            {
                workspace.Append(restored);
                continue;
            }

            // The queue owns the submitted arguments. The session holds the editable form.
            if (job.Status == HanhuaJobStatus.Queued && queue.Any(q => q.SessionId == existing.Id))
            {
                workspace.Restore(existing with { JobId = job.Id, Title = restored.Title });
                continue;
            }
            workspace.Restore(existing with
            {
                // A completed or interrupted job refreshes the receipt, not the next submission.
                // Restore the job arguments only for a running job with no editable form.
                Title = job.IsActive ? restored.Title : existing.Title,
                SourcePath = job.IsActive ? restored.SourcePath : existing.SourcePath,
                Kind = job.IsActive ? restored.Kind : existing.Kind,
                Engine = job.IsActive ? restored.Engine : existing.Engine,
                JobId = restored.JobId,
                UpdatedAt = restored.UpdatedAt > existing.UpdatedAt ? restored.UpdatedAt : existing.UpdatedAt,
                ResultEngine = restored.ResultEngine,
                ResultKind = restored.ResultKind,
                ResultSourcePath = restored.ResultSourcePath,
                ResultOutputPath = restored.ResultOutputPath,
                ResultGameReady = restored.ResultGameReady,
                ResultStatus = restored.ResultStatus,
                ResultMessage = restored.ResultMessage,
            });
        }

        foreach (var job in jobs.Where(job => !hasQueueRecord && job.Status == HanhuaJobStatus.Queued))
        {
            var session = workspace.Sessions.FirstOrDefault(item => item.JobId == job.Id || item.Id == job.Id);
            if (session is null || queue.Any(item => item.SessionId == session.Id)) continue;
            queue.Add(new HanhuaQueuedStart(session.Id, job.SourcePath, job.Kind, job.Engine, false, session.Glossary));
        }

        return new HanhuaSessionState(workspace, queue)
        {
            HasSavedSessions = hasSavedSessions,
            UnconfirmedJobs = unconfirmed,
        };
    }

    private sealed record Document(
        [property: JsonPropertyName("version")] int Version,
        [property: JsonPropertyName("active_id")] string ActiveId,
        [property: JsonPropertyName("sessions")] HanhuaSession[] Sessions,
        [property: JsonPropertyName("queue")] HanhuaQueuedStart[] Queue);
}
