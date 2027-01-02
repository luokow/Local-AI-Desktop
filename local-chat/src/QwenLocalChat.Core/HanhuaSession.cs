namespace QwenLocalChat.Core;

public sealed record HanhuaResultProgress(
    HanhuaPhase Phase, string? WorkPath, int Done, int Total, DateTimeOffset StartedUtc, DateTimeOffset UpdatedUtc);

public sealed record HanhuaSession(
    [property: System.Text.Json.Serialization.JsonConverter(typeof(HistoryIdConverter))] string Id,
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
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public string? ApiScopeId { get; init; }

    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingDefault)]
    public bool? ResultGameReady { get; init; }

    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public string? ResultCoverageRunId { get; init; }

    // The next editable form can diverge from the job that produced this receipt.
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public string? ResultApiScopeId { get; init; }
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingDefault)]
    public HanhuaEngine? ResultEngine { get; init; }
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingDefault)]
    public HanhuaKind? ResultKind { get; init; }
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingDefault)]
    public string? ResultSourcePath { get; init; }

    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public HanhuaResultProgress? ResultProgress { get; init; }
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingDefault)]
    public bool ResultHistoryOnly { get; init; }

    // Preserve the worker's own timestamps. Selecting or editing a session also
    // changes UpdatedAt, without advancing the job or moving its working files.
    public HanhuaSession WithJobReceipt(HanhuaJob job) => this with
    {
        JobId = job.Id,
        ResultHistoryOnly = job.HistoryOnly,
        ResultApiScopeId = job.IsActive ? null : job.ApiScopeId,
        ResultEngine = job.IsActive ? null : job.Engine,
        ResultKind = job.IsActive ? null : job.Kind,
        ResultSourcePath = job.IsActive ? null : job.SourcePath,
        ResultOutputPath = job.IsActive ? null : job.OutputPath,
        ResultGameReady = job.IsActive ? null : job.GameReady,
        ResultCoverageRunId = job.IsActive || job.HistoryOnly || job.Kind != HanhuaKind.Game ? null : job.CoverageRunId,
        ResultStatus = job.IsActive ? null : job.Status,
        ResultMessage = job.IsActive ? null : job.Message,
        ResultProgress = job.IsActive ? null : new(job.Phase, job.WorkPath, job.Done, job.Total, job.StartedUtc, job.UpdatedUtc)
    };

    public static string TitleFor(string? sourcePath)
    {
        if (string.IsNullOrWhiteSpace(sourcePath)) return DraftTitle;
        var name = Path.GetFileName(sourcePath.Trim().TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar));
        return string.IsNullOrWhiteSpace(name) ? DraftTitle : name;
    }
}

public sealed record HanhuaQueuedStart(
    [property: System.Text.Json.Serialization.JsonConverter(typeof(HistoryIdConverter))] string SessionId,
    string SourcePath,
    HanhuaKind Kind,
    HanhuaEngine Engine,
    bool CatchUp,
    string? Glossary = null,
    string? CatchUpJobId = null)
{
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public string? CatchUpWorkPath { get; init; }

    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public string? ResumeJobId { get; init; }

    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public string? ApiScopeId { get; init; }

    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public HanhuaApiPolicy? ApiPolicy { get; init; }

    public bool IsImageCatchUpFor(HanhuaKind kind, string source) =>
        CatchUp && Kind == HanhuaKind.Image && kind == Kind && !string.IsNullOrWhiteSpace(CatchUpJobId)
        && HanhuaCatchUp.SameSource(SourcePath, source);

    public bool ResumesImage(HanhuaJob? job) =>
        !CatchUp && Kind == HanhuaKind.Image && job is { Kind: HanhuaKind.Image, Status: HanhuaJobStatus.Queued }
        && ResumeJobId == job.Id && !string.IsNullOrWhiteSpace(job.WorkPath)
        && job.ApiScopeId == ApiScopeId
        && HanhuaCatchUp.SameSource(SourcePath, job.SourcePath);

    public bool MatchesApiCatchUp(HanhuaJob? job) =>
        CatchUp && ApiScopeId is not null && job is not null && job.ApiScopeId == ApiScopeId
        && job.Kind == Kind && job.Id == CatchUpJobId && HanhuaCatchUp.SameSource(SourcePath, job.SourcePath)
        && (Kind != HanhuaKind.Image || HanhuaCatchUp.SameSource(CatchUpWorkPath, job.WorkPath));

    public bool ResumesApiJob(HanhuaJob? job) =>
        !CatchUp && ApiScopeId is not null && job is { Status: HanhuaJobStatus.Queued }
        && job.ApiScopeId == ApiScopeId && ResumeJobId == job.Id && job.Kind == Kind
        && HanhuaCatchUp.SameSource(SourcePath, job.SourcePath);

    public (HanhuaQueuedStart Request, HanhuaJob Job) PrepareQueue(
        HanhuaJob? current, HanhuaQueuedStart? previous = null, bool startFresh = false)
    {
        var now = DateTimeOffset.UtcNow;
        if (current?.HistoryOnly == true) current = null;
        // The attempt counter and the position file are both keyed by job ID.
        // Waiting for another draft must not turn catch-up into a new billed job.
        if (!startFresh && current is not null && MatchesApiCatchUp(current)
            && (!current.IsActive || current.Status == HanhuaJobStatus.Queued
                && previous?.SessionId == SessionId && previous.MatchesApiCatchUp(current)))
            return (this, current with
            {
                Status = HanhuaJobStatus.Queued, Engine = Engine, ApiPolicy = ApiPolicy, UpdatedUtc = now, Error = null
            });
        if (!startFresh && !CatchUp && ApiScopeId is not null && current is not null
            && current.ApiScopeId == ApiScopeId && current.Kind == Kind
            && HanhuaCatchUp.SameSource(SourcePath, current.SourcePath)
            && (current.CanRestartInPlace(ApiScopeId)
                || previous is not null && previous.SessionId == SessionId && previous.ResumesApiJob(current)))
            return (this with { ResumeJobId = current.Id }, current with
            {
                Status = HanhuaJobStatus.Queued, Engine = Engine, UpdatedUtc = now, Error = null
            });
        // Waiting for the running slot must not turn a resume into fresh OCR.
        if (!startFresh && !CatchUp && ApiScopeId is null && Kind == HanhuaKind.Image
            && current is { Kind: HanhuaKind.Image } && !string.IsNullOrWhiteSpace(current.WorkPath)
            && HanhuaCatchUp.SameSource(SourcePath, current.SourcePath)
            && (current.Status == HanhuaJobStatus.Interrupted
                || previous is not null && previous.SessionId == SessionId && previous.ResumesImage(current)))
            return (this with { ResumeJobId = current.Id }, current with
            {
                Status = HanhuaJobStatus.Queued, Engine = Engine, UpdatedUtc = now, Error = null
            });

        var queued = current is { Status: HanhuaJobStatus.Queued }
            && previous?.MatchesApiCatchUp(current) != true && previous?.ResumesApiJob(current) != true ? current : null;
        return (this with { ResumeJobId = null }, new HanhuaJob(
            queued?.Id ?? Guid.NewGuid().ToString("N")[..12], Kind, Engine,
            Kind == HanhuaKind.Game ? HanhuaPhase.Copy : HanhuaPhase.Ocr,
            HanhuaJobStatus.Queued, SourcePath, null, null, 0, 0, null, null, queued?.StartedUtc ?? now, now));
    }

    public bool HasEdits(HanhuaSession form) =>
        !string.Equals(SourcePath, form.SourcePath, StringComparison.OrdinalIgnoreCase)
        || Kind != form.Kind || Engine != form.Engine || ApiScopeId != form.ApiScopeId
        || (Glossary is not null && Glossary != form.Glossary);

    public HanhuaSession SubmittedForm(HanhuaSession form) => form with
    {
        SourcePath = SourcePath, Title = HanhuaSession.TitleFor(SourcePath),
        Kind = Kind, Engine = Engine, Glossary = Glossary ?? form.Glossary, ApiScopeId = ApiScopeId,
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

public sealed partial class HanhuaSessionWorkspace
{
    private readonly List<HanhuaSession> _sessions = [];
    private string _activeId = "";

    public IReadOnlyList<HanhuaSession> Sessions => _sessions;

    public HanhuaSession Active
        => _sessions.First(session => session.Id == _activeId);

    // An older editor can still reference a receipt now queued by another editor.
    // It must not display, reuse or remove that editor's waiting job.
    public string? JobIdFor(HanhuaSession form, IReadOnlyList<HanhuaQueuedStart> queue)
    {
        if (form.JobId is not { } id) return null;
        return queue.Count > 0 && _sessions.Any(other => other.Id != form.Id && other.JobId == id
            && queue.Any(entry => entry.SessionId == other.Id)) ? null : id;
    }

    public static HanhuaSessionWorkspace FromJobs(
        IReadOnlyList<HanhuaJob> jobs,
        HanhuaEngine defaultEngine = HanhuaEngine.LocalQwen, HanhuaKind defaultKind = HanhuaKind.Game)
    {
        var workspace = new HanhuaSessionWorkspace();
        foreach (var job in jobs)
            workspace._sessions.Add(FromJob(job));
        if (workspace._sessions.Count == 0)
            workspace._sessions.Add(Draft(defaultEngine, defaultKind));
        var preferred = jobs.FirstOrDefault(job => job.IsActive)
            ?? jobs.FirstOrDefault(job => job.CanResume)
            ?? jobs.FirstOrDefault();
        workspace._activeId = preferred is null
            ? workspace._sessions[0].Id
            : workspace._sessions.First(session => session.JobId == preferred.Id).Id;
        return workspace;
    }

    public HanhuaSession NewSession(HanhuaEngine defaultEngine = HanhuaEngine.LocalQwen, HanhuaKind defaultKind = HanhuaKind.Game)
    {
        var session = Draft(defaultEngine, defaultKind);
        _sessions.Insert(0, session);
        _activeId = session.Id;
        return session;
    }

    public HanhuaSession CreateContinuation(string sourceId)
    {
        var source = _sessions.Single(s => s.Id == sourceId);
        var draft = NewSession(HanhuaEngine.LocalQwen, source.Kind) with
        {
            SourcePath = source.SourcePath,
            Title = HanhuaSession.TitleFor(source.SourcePath),
            Glossary = source.Glossary,
            IsUnsubmittedDraft = true,
        };
        Restore(draft);
        return draft;
    }

    /// <summary>Keep unsent edits separate from the queue's durable job and its eventual result.</summary>
    public void SeparateQueuedDraft(HanhuaQueuedStart submitted)
    {
        var form = _sessions.Single(item => item.Id == submitted.SessionId);
        if (UnsubmittedEdit(form, submitted) is { } draft) _sessions.Insert(0, draft);
        Remember(submitted.SubmittedForm(form));
    }

    internal static HanhuaSession? UnsubmittedEdit(HanhuaSession form, HanhuaQueuedStart submitted)
        => submitted.HasEdits(form) && !string.IsNullOrWhiteSpace(form.SourcePath)
            ? Draft(form.Engine) with
            {
                Kind = form.Kind, SourcePath = form.SourcePath, Title = HanhuaSession.TitleFor(form.SourcePath),
                Glossary = form.Glossary, ApiScopeId = form.ApiScopeId, IsUnsubmittedDraft = true
            } : null;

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
        => new HanhuaSession(job.Id, HanhuaSession.TitleFor(job.SourcePath), job.SourcePath,
            job.Kind, job.Engine, job.Id, job.UpdatedUtc) { ApiScopeId = job.ApiScopeId }.WithJobReceipt(job);

    // A failed final job write can leave an older active checkpoint behind.
    // An existing terminal job or another run is always authoritative.
    public static HanhuaJob? NewerResult(HanhuaSession session, HanhuaJob job)
    {
        if ((!job.IsActive && job.Status != HanhuaJobStatus.Interrupted)
            || session.ResultStatus is not (HanhuaJobStatus.Succeeded or HanhuaJobStatus.Cancelled or HanhuaJobStatus.Failed)
            || session.ResultProgress is not { } progress || progress.UpdatedUtc <= job.UpdatedUtc
            || job.StartedUtc == default || progress.StartedUtc != job.StartedUtc || session.JobId != job.Id
            || session.ResultKind != job.Kind || session.ResultEngine != job.Engine || session.ResultApiScopeId != job.ApiScopeId
            || (!string.IsNullOrWhiteSpace(job.WorkPath) && !HanhuaCatchUp.SameSource(progress.WorkPath, job.WorkPath))
            || !HanhuaCatchUp.SameSource(session.ResultSourcePath, job.SourcePath))
            return null;
        if (session.ResultCoverageRunId is { } run && job.CoverageRunId is { } original && run != original) return null;
        return RestoredResult(session);
    }

    /// <summary>
    /// Reconstructs the small terminal receipt kept with a session after the
    /// bounded job store has pruned its original job record.
    /// </summary>
    public static HanhuaJob? RestoredResult(HanhuaSession session)
    {
        if (string.IsNullOrWhiteSpace(session.JobId) || session.ResultStatus is null)
            return null;
        var progress = session.ResultProgress;
        return new HanhuaJob(
            session.JobId,
            session.ResultKind ?? session.Kind,
            session.ResultEngine ?? session.Engine,
            progress?.Phase ?? HanhuaPhase.Copy,
            session.ResultStatus.Value,
            session.ResultSourcePath ?? session.SourcePath,
            progress?.WorkPath,
            session.ResultOutputPath,
            progress?.Done ?? 0,
            progress?.Total ?? 0,
            session.ResultMessage,
            null,
            progress?.StartedUtc ?? session.UpdatedAt,
            progress?.UpdatedUtc ?? session.UpdatedAt) { GameReady = session.ResultGameReady, ApiScopeId = session.ResultApiScopeId,
                CoverageRunId = session.ResultHistoryOnly ? null : session.ResultCoverageRunId, HistoryOnly = session.ResultHistoryOnly };
    }

    private static HanhuaSession Draft(HanhuaEngine defaultEngine = HanhuaEngine.LocalQwen, HanhuaKind defaultKind = HanhuaKind.Game)
        => new(Guid.NewGuid().ToString("N")[..12], HanhuaSession.DraftTitle, "", defaultKind, defaultEngine, null, DateTimeOffset.UtcNow);
}
