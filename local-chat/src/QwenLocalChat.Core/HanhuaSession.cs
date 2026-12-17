namespace QwenLocalChat.Core;

public sealed record HanhuaSession(
    string Id,
    string Title,
    string SourcePath,
    HanhuaKind Kind,
    HanhuaEngine Engine,
    string? JobId,
    DateTimeOffset UpdatedAt = default,
    string Glossary = "",
    string? ResultOutputPath = null,
    HanhuaJobStatus? ResultStatus = null,
    string? ResultMessage = null,
    bool IsUnsubmittedDraft = false)
{
    public const string DraftTitle = "新任务";

    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingDefault)]
    public bool? ResultGameReady { get; init; }

    // The next editable form can diverge from the job that produced this receipt.
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingDefault)]
    public HanhuaEngine? ResultEngine { get; init; }
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingDefault)]
    public HanhuaKind? ResultKind { get; init; }
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingDefault)]
    public string? ResultSourcePath { get; init; }

    public static string TitleFor(string? sourcePath)
    {
        if (string.IsNullOrWhiteSpace(sourcePath)) return DraftTitle;
        var name = Path.GetFileName(sourcePath.Trim().TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar));
        return string.IsNullOrWhiteSpace(name) ? DraftTitle : name;
    }
}

public sealed record HanhuaQueuedStart(
    string SessionId,
    string SourcePath,
    HanhuaKind Kind,
    HanhuaEngine Engine,
    bool CatchUp,
    string? Glossary = null,
    string? CatchUpJobId = null)
{
    public bool HasEdits(HanhuaSession form) =>
        !string.Equals(SourcePath, form.SourcePath, StringComparison.OrdinalIgnoreCase)
        || Kind != form.Kind || Engine != form.Engine
        || (Glossary is not null && Glossary != form.Glossary);

    public HanhuaSession SubmittedForm(HanhuaSession form) => form with
    {
        SourcePath = SourcePath, Title = HanhuaSession.TitleFor(SourcePath),
        Kind = Kind, Engine = Engine, Glossary = Glossary ?? form.Glossary,
        IsUnsubmittedDraft = false
    };
}

/// <summary>
/// How many hanhua jobs may run at once. The default matches this machine.
/// A larger configured cap starts the next job instead of queueing it.
/// </summary>
public static class HanhuaSlotPolicy
{
    public const int DefaultMaxParallelJobs = 1;

    public static bool CanStart(int runningCount, int maxParallel = DefaultMaxParallelJobs)
        => runningCount >= 0 && runningCount < Math.Max(1, maxParallel);
}

public sealed class HanhuaSessionWorkspace
{
    private readonly List<HanhuaSession> _sessions = [];
    private string _activeId = "";

    public IReadOnlyList<HanhuaSession> Sessions => _sessions;

    public HanhuaSession Active
        => _sessions.First(session => session.Id == _activeId);

    public static HanhuaSessionWorkspace FromJobs(
        IReadOnlyList<HanhuaJob> jobs,
        HanhuaEngine defaultEngine = HanhuaEngine.LocalQwen)
    {
        var workspace = new HanhuaSessionWorkspace();
        foreach (var job in jobs)
            workspace._sessions.Add(FromJob(job));
        if (workspace._sessions.Count == 0)
            workspace._sessions.Add(Draft(defaultEngine));
        var preferred = jobs.FirstOrDefault(job => job.IsActive)
            ?? jobs.FirstOrDefault(job => job.CanResume)
            ?? jobs.FirstOrDefault();
        workspace._activeId = preferred is null
            ? workspace._sessions[0].Id
            : workspace._sessions.First(session => session.JobId == preferred.Id).Id;
        return workspace;
    }

    public HanhuaSession NewSession(HanhuaEngine defaultEngine = HanhuaEngine.LocalQwen)
    {
        var session = Draft(defaultEngine);
        _sessions.Insert(0, session);
        _activeId = session.Id;
        return session;
    }

    /// <summary>Keep unsent edits separate from the queue's durable job and its eventual result.</summary>
    public void SeparateQueuedDraft(HanhuaQueuedStart submitted)
    {
        var form = _sessions.Single(item => item.Id == submitted.SessionId);
        if (submitted.HasEdits(form) && !string.IsNullOrWhiteSpace(form.SourcePath))
        {
            _sessions.Insert(0, Draft(form.Engine) with
            {
                Kind = form.Kind, SourcePath = form.SourcePath, Title = HanhuaSession.TitleFor(form.SourcePath),
                Glossary = form.Glossary, IsUnsubmittedDraft = true
            });
        }
        Remember(submitted.SubmittedForm(form));
    }

    public bool Delete(string id)
    {
        if (_sessions.Count <= 1) return false;
        var index = _sessions.FindIndex(session => session.Id == id);
        if (index < 0) return false;
        _sessions.RemoveAt(index);
        if (_activeId == id)
            _activeId = _sessions[0].Id;
        return true;
    }

    public void Select(string id)
    {
        var selected = _sessions.FirstOrDefault(session => session.Id == id);
        if (selected is null) return;
        _activeId = id;
        Remember(selected);
    }

    public void Remember(HanhuaSession session)
    {
        var index = _sessions.FindIndex(existing => existing.Id == session.Id);
        if (index >= 0)
            _sessions[index] = session with { UpdatedAt = DateTimeOffset.UtcNow };
    }

    /// <summary>Restores persisted state without making it look newly edited.</summary>
    public void Restore(HanhuaSession session)
    {
        var index = _sessions.FindIndex(existing => existing.Id == session.Id);
        if (index >= 0)
            _sessions[index] = session;
    }

    public void ReplaceAll(IReadOnlyList<HanhuaSession> sessions, string activeId)
    {
        _sessions.Clear();
        _sessions.AddRange(sessions);
        if (_sessions.Count == 0)
            _sessions.Add(Draft());
        _activeId = _sessions.Any(session => session.Id == activeId) ? activeId : _sessions[0].Id;
    }

    public void Append(HanhuaSession session)
    {
        if (_sessions.Any(existing => existing.Id == session.Id
            || (session.JobId is not null && existing.JobId == session.JobId)))
            return;
        _sessions.Add(session);
    }

    public static HanhuaSession FromJob(HanhuaJob job)
        => new(
            job.Id,
            HanhuaSession.TitleFor(job.SourcePath),
            job.SourcePath,
            job.Kind,
            job.Engine,
            job.Id,
            job.UpdatedUtc,
            ResultOutputPath: job.IsActive ? null : job.OutputPath,
            ResultStatus: job.IsActive ? null : job.Status,
            ResultMessage: job.IsActive ? null : job.Message)
        {
            ResultGameReady = job.IsActive ? null : job.GameReady,
            ResultEngine = job.IsActive ? null : job.Engine,
            ResultKind = job.IsActive ? null : job.Kind,
            ResultSourcePath = job.IsActive ? null : job.SourcePath
        };

    /// <summary>
    /// Reconstructs the small terminal receipt kept with a session after the
    /// bounded job store has pruned its original job record.
    /// </summary>
    public static HanhuaJob? RestoredResult(HanhuaSession session)
    {
        if (string.IsNullOrWhiteSpace(session.JobId) || session.ResultStatus is null)
            return null;
        return new HanhuaJob(
            session.JobId,
            session.ResultKind ?? session.Kind,
            session.ResultEngine ?? session.Engine,
            HanhuaPhase.Copy,
            session.ResultStatus.Value,
            session.ResultSourcePath ?? session.SourcePath,
            null,
            session.ResultOutputPath,
            0,
            0,
            session.ResultMessage,
            null,
            session.UpdatedAt,
            session.UpdatedAt) { GameReady = session.ResultGameReady };
    }

    private static HanhuaSession Draft(HanhuaEngine defaultEngine = HanhuaEngine.LocalQwen)
        => new(Guid.NewGuid().ToString("N")[..12], HanhuaSession.DraftTitle, "", HanhuaKind.Game, defaultEngine, null, DateTimeOffset.UtcNow);
}
