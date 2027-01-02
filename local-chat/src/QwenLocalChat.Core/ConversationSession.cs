namespace QwenLocalChat.Core;

/// <summary>How the multi-session picker orders threads.</summary>
public enum SessionSortMode
{
    /// <summary>Newest CreatedAt first — stable while chatting.</summary>
    CreatedDesc = 0,
    /// <summary>Newest UpdatedAt first — recently active threads rise to the top.</summary>
    UpdatedDesc = 1,
}

/// <summary>
/// One in-app chat thread: model history + display transcript + MemOS session key.
/// </summary>
public sealed class ConversationSession
{
    public bool IsTemporary { get; internal set; }
    public bool AllowsChatLog(bool enabled) => !IsTemporary && enabled;
    public bool AllowsAutomaticMemory(bool enabled) => !IsTemporary && enabled;
    public const string DefaultTitle = "新会话";
    public required string Id { get; init; }
    private string _title = DefaultTitle;
    public string Title
    {
        get => _title;
        set
        {
            _title = value;
            IsDefaultTitle = false;
        }
    }
    /// <summary>
    /// True only while <see cref="Title"/> is the product-owned empty-session title.
    /// This separates it from a person's deliberate title that happens to use the same text.
    /// </summary>
    public bool IsDefaultTitle { get; set; } = true;
    public DateTimeOffset CreatedAt { get; init; } = DateTimeOffset.Now;
    public DateTimeOffset UpdatedAt { get; set; } = DateTimeOffset.Now;
    public string MemosSessionId { get; init; } = $"qwen-local-chat-{Guid.NewGuid():N}";
    // An absent choice always means the original local route.
    public string? ApiScopeId { get; set; }
    public List<ChatMessage> History { get; set; } = [];
    public List<ConversationTurn> Transcript { get; set; } = [];
    public string? LastFinishReason { get; set; }
    /// <summary>Unsent composer text preserved when switching away from this session.</summary>
    public string DraftInput { get; set; } = string.Empty;
    public List<string> DraftAttachmentPaths { get; set; } = [];
    public ChatReference? DraftReference { get; set; }
    public string? ReviewedCorrection { get; set; }
    public bool ProgressDismissed { get; set; }
    public ChatManuscript? Manuscript { get; set; }
    public ChatProgress? TaskProgress { get; set; }
    public ChatEditRetry? RetryEdit { get; set; }
    public ChatQuestionDraft? QuestionDraft { get; set; }
    public string Project { get; set; } = "";
    public HashSet<string> SkippedRuleIds { get; set; } = [];
    public List<ChatRevision> Revisions { get; set; } = [];
    /// <summary>Failed submissions retained separately so none overwrites a newer draft.</summary>
    public List<ConversationDraftRecovery> PendingRecoveries { get; set; } = [];
    /// <summary>Instruction that applies to every normal turn in this conversation.</summary>
    public string SystemInstruction { get; set; } = string.Empty;
    /// <summary>
    /// In-progress segmented long-form job (约 N 字 → multi-turn). Not required for short chats.
    /// </summary>
    public LongFormPlan? LongFormPlan { get; set; }

    public static ConversationSession Create(string? title = null)
    {
        var id = Guid.NewGuid().ToString("N")[..12];
        return new ConversationSession
        {
            Id = id,
            Title = string.IsNullOrWhiteSpace(title) ? DefaultTitle : title.Trim(),
            IsDefaultTitle = string.IsNullOrWhiteSpace(title),
            MemosSessionId = $"qwen-local-chat-{id}",
        };
    }

    private static string? FirstPrompt(IReadOnlyList<ChatMessage> history)
    {
        var message = history.FirstOrDefault(m => m.Role == "user");
        return message?.Sources is { } sources
            ? string.IsNullOrWhiteSpace(sources.Prompt) && sources.Reference is { } quote
                ? $"引用《{quote.Title}》" : string.IsNullOrWhiteSpace(sources.Prompt)
                    ? "附件：" + string.Join("、", (sources.Files ?? []).Select(f => f.Name))
                    : sources.Prompt.Trim()
            : message?.Content?.Trim();
    }

    public static string SuggestTitle(IReadOnlyList<ChatMessage> history, int maxChars = 18)
    {
        var firstUser = FirstPrompt(history);
        return string.IsNullOrWhiteSpace(firstUser) ? DefaultTitle : ShortTitle(firstUser, maxChars);
    }

    public static string ShortTitle(string text, int maxChars = 18)
    {
        var oneLine = text.Replace("\r", " ", StringComparison.Ordinal)
            .Replace("\n", " ", StringComparison.Ordinal)
            .Trim();
        while (oneLine.Contains("  ", StringComparison.Ordinal))
            oneLine = oneLine.Replace("  ", " ", StringComparison.Ordinal);
        if (oneLine.Length <= maxChars) return oneLine;
        var characters = System.Globalization.StringInfo.ParseCombiningCharacters(oneLine);
        if (characters.Length <= maxChars) return oneLine;
        return oneLine[..characters[Math.Max(0, maxChars)]].TrimEnd() + "…";
    }

    public void PruneQuestionEdits()
    {
        if (RetryEdit is { } retry && !History.Any(m => m.Role == "user" && m.TurnId == retry.TurnId)) RetryEdit = null;
        if (QuestionDraft is { } draft && !History.Any(m => m.Role == "user" && m.TurnId == draft.TurnId)) QuestionDraft = null;
    }

    public void Capture(
        IReadOnlyList<ChatMessage> history,
        IEnumerable<(string Label, string Text)> transcript,
        string? lastFinishReason,
        string? draftInput = null,
        IReadOnlyList<string>? draftAttachmentPaths = null)
    {
        History = history.ToList();
        PruneRevisions();
        PruneQuestionEdits();
        Transcript = ConversationExport.FromTranscript(transcript).ToList();
        LastFinishReason = lastFinishReason;
        if (draftInput is not null)
            DraftInput = draftInput;
        if (draftAttachmentPaths is not null)
            DraftAttachmentPaths = draftAttachmentPaths.Where(path => !string.IsNullOrWhiteSpace(path)).ToList();
        UpdatedAt = DateTimeOffset.Now;
        SuggestTitleWhenDefault();
    }

    public void PruneRevisions()
    {
        if (Revisions.Count == 0) return;
        var ids = History.Where(m => m.Role == "assistant").Select(m => m.TurnId).ToHashSet();
        Revisions.RemoveAll(r => !ids.Contains(r.TurnId));
    }

    public void ResetToDefaultTitle()
    {
        Title = DefaultTitle;
        IsDefaultTitle = true;
    }

    /// <summary>Exchanges the visible draft with the retained failed submission.</summary>
    public bool TryRestorePendingSubmission(out bool exchangedDraft, out bool restoredFailedSubmission)
        => TryRestorePendingSubmission(null, out exchangedDraft, out restoredFailedSubmission);

    /// <summary>Exchanges the visible draft with a user-selected retained submission.</summary>
    public bool TryRestorePendingSubmission(
        ConversationDraftRecovery? selectedRecovery,
        out bool exchangedDraft,
        out bool restoredFailedSubmission)
    {
        var index = selectedRecovery is null
            ? PendingRecoveries.FindLastIndex(recovery => recovery.HasContent)
            : PendingRecoveries.IndexOf(selectedRecovery);
        if (index >= 0 && (!PendingRecoveries[index].HasContent || PendingRecoveries[index].ChapterSource != null)) index = -1;
        if (index < 0)
        {
            exchangedDraft = false;
            restoredFailedSubmission = false;
            return false;
        }

        var recovery = PendingRecoveries[index];
        PendingRecoveries.RemoveAt(index);

        var current = ConversationDraftRecovery.FromSubmission(
            DraftInput,
            DraftAttachmentPaths,
            isFailedSubmission: false, reference: DraftReference);
        DraftInput = recovery.Input;
        DraftReference = recovery.Reference;
        DraftAttachmentPaths = recovery.AttachmentPaths
            .Where(path => !string.IsNullOrWhiteSpace(path))
            .ToList();
        if (current is not null)
            PendingRecoveries.Add(current);
        UpdatedAt = DateTimeOffset.Now;
        exchangedDraft = current is not null;
        restoredFailedSubmission = recovery.IsFailedSubmission;
        return true;
    }

    public void SuggestTitleWhenDefault()
    {
        if (!IsDefaultTitle && !string.IsNullOrWhiteSpace(Title)) return;
        var firstUser = FirstPrompt(History);
        if (string.IsNullOrWhiteSpace(firstUser))
        {
            ResetToDefaultTitle();
            return;
        }

        // A user's first message may itself be "新会话". It is no longer the
        // product default once it has been derived from non-empty content.
        Title = ShortTitle(firstUser);
        IsDefaultTitle = false;
    }
}

/// <summary>
/// Multi-session workspace for the desktop chat window (in-memory; persisted via ConversationSessionStore).
/// </summary>
public sealed partial class ConversationSessionWorkspace
{
    private readonly List<ConversationSession> _sessions = [];
    private string _activeId = string.Empty;
    private SessionSortMode _sortMode = SessionSortMode.CreatedDesc;
    private readonly List<ConversationSessionWorkspace> _windows;
    private ConversationSession? _initialPlaceholder;

    public MemoryPreferences Memory { get; } = new();

    public void AdoptMemory(ConversationSessionWorkspace source) => Memory.Load(source.Memory.Suppressed);

    public ConversationSessionWorkspace() => _windows = [this];

    // All views are owned by one UI dispatcher. Keep one ordered set of sessions
    // and rules, but never make two editors responsible for the same draft.
    private ConversationSessionWorkspace(ConversationSessionWorkspace owner)
    {
        _windows = owner._windows;
        _sessions = owner._sessions;
        _chatRules = owner._chatRules;
        Memory = owner.Memory;
        Shelf = owner.Shelf;
        _sortMode = owner._sortMode;
        var fresh = _initialPlaceholder = ConversationSession.Create();
        _sessions.Insert(0, fresh);
        _activeId = fresh.Id;
        _windows.Add(this);
        ApplySort();
    }

    public ConversationSessionWorkspace CreateWindowView() => new(this);

    // Opening and closing a window without touching its initial empty input
    // must not displace a saved draft or add a blank entry to the user's history.
    private ConversationSession? UntouchedPlaceholder()
    {
        if (_initialPlaceholder is not { } item) return null;
        if (item.IsDefaultTitle && item.ApiScopeId is null && item.History.Count == 0 && item.Transcript.Count == 0
            && item.DraftInput.Length == 0 && item.DraftAttachmentPaths.Count == 0 && item.DraftReference is null
            && item.Manuscript == null && item.TaskProgress == null && item.RetryEdit == null && item.QuestionDraft == null && item.LongFormPlan == null
            && item.PendingRecoveries.Count == 0 && item.SkippedRuleIds.Count == 0 && item.Revisions.Count == 0
            && item.SystemInstruction.Length == 0 && item.Project.Length == 0 && item.ReviewedCorrection == null)
            return item;
        _initialPlaceholder = null;
        return null;
    }

    internal (string ActiveId, IReadOnlyList<ConversationSession> Sessions) ForPersistence()
    {
        if (_windows.Count < 2) return (DurableActive.Id, Sessions);
        var unused = _windows.Select(view => view.UntouchedPlaceholder()).OfType<ConversationSession>().ToHashSet();
        var saved = _sessions.Where(session => !unused.Contains(session)).ToArray();
        if (saved.Length == 0) return (DurableActive.Id, Sessions);
        var active = !unused.Contains(DurableActive) ? DurableActive : _windows.Select(view => view.DurableActive)
            .FirstOrDefault(session => !unused.Contains(session)) ?? saved[0];
        return (active.Id, saved);
    }

    public void ReleaseWindowView()
    {
        if (UntouchedPlaceholder() is { } unused && !OpenInAnotherWindow(unused.Id) && _sessions.Count > 1)
            _sessions.Remove(unused);
        _windows.Remove(this);
    }

    private bool OpenInAnotherWindow(string id)
        => _windows.Any(editor => editor != this && editor._activeId == id);

    public IReadOnlyList<ConversationSession> Sessions => _sessions;

    public SessionSortMode SortMode
    {
        get => _sortMode;
        set
        {
            if (_sortMode == value) return;
            foreach (var window in _windows) window._sortMode = value;
            ApplySort();
        }
    }

    public ConversationSession Active =>
        Temporary is { } editor && editor.Id == _activeId ? editor :
        _sessions.FirstOrDefault(s => s.Id == _activeId)
        ?? throw new InvalidOperationException("No active conversation session.");

    public ConversationSession EnsureBootstrap()
    {
        if (_sessions.Count == 0)
        {
            var first = ConversationSession.Create();
            _sessions.Add(first);
            _activeId = first.Id;
        }

        return Active;
    }

    /// <summary>
    /// Replace all sessions from a disk snapshot. Caller must pass at least one session.
    /// </summary>
    public void ReplaceAll(IReadOnlyList<ConversationSession> sessions, string activeId)
    {
        if (sessions.Count == 0)
            throw new ArgumentException("At least one session is required.", nameof(sessions));

        _sessions.Clear();
        _sessions.AddRange(sessions);
        ApplySort();
        _activeId = _sessions.Any(s => s.Id == activeId)
            ? activeId
            : _sessions[0].Id;
    }

    public ConversationSession CreateAndActivate(Action<ConversationSession> captureActive)
    {
        EnsureBootstrap();
        captureActive(Active);
        var session = ConversationSession.Create();
        _sessions.Insert(0, session);
        _activeId = session.Id;
        ApplySort();
        return session;
    }

    public ConversationSession? Find(string id)
        => _sessions.FirstOrDefault(s => s.Id == id);

    public ConversationSession CreateContinuation(string sourceId, string title,
        Action<ConversationSession> captureActive, Action save)
    {
        var previous = Active;
        var source = Find(sourceId) ?? throw new InvalidOperationException("会话已移除。");
        if (OpenInAnotherWindow(sourceId)) throw new InvalidOperationException("请先在原窗口保存会话。");
        captureActive(previous);
        var copy = ConversationSessionStore.Branch(source, title);
        _sessions.Insert(0, copy);
        _activeId = copy.Id;
        try
        {
            ApplySort();
            save();
            return copy;
        }
        catch
        {
            _sessions.Remove(copy);
            _activeId = previous.Id;
            throw;
        }
    }

    /// <summary>Keep the original path when a successful edit would discard later turns.
    /// Drafts, pending submissions and the MemOS key stay with their own session.</summary>
    public void KeepPreviousBranch(ConversationSession source, ConversationEdit.RegenerationRollback before, string title)
    {
        if (source.IsTemporary) return;
        var previous = new ConversationSession
        {
            Id = Guid.NewGuid().ToString("N")[..12],
            Title = title,
            CreatedAt = source.CreatedAt > DateTimeOffset.MinValue ? source.CreatedAt.AddTicks(-1) : source.CreatedAt,
            UpdatedAt = source.UpdatedAt,
            History = before.History.ToList(),
            Transcript = before.Transcript.ToList(),
            SystemInstruction = source.SystemInstruction,
            Project = source.Project,
            Revisions = source.Revisions.ToList(),
            LastFinishReason = before.LastFinishReason,
            LongFormPlan = before.LongFormPlan,
        };
        _sessions.Add(previous);
        ApplySort();
    }

    public bool TryActivate(string id, Action<ConversationSession> captureActive, out ConversationSession session)
    {
        session = _sessions.FirstOrDefault(s => s.Id == id)!;
        if (session is null) return false;
        if (session.Id == _activeId) return true;
        if (OpenInAnotherWindow(session.Id)) return false;
        captureActive(Active);
        _activeId = session.Id;
        return true;
    }

    public bool TryDeleteActive(Action<ConversationSession> captureActive, out ConversationSession nextActive)
    {
        nextActive = Active;
        if (Active.IsTemporary || _sessions.Count <= 1) return false;
        captureActive(Active);
        var index = _sessions.FindIndex(s => s.Id == _activeId);
        if (index < 0) return false;
        _sessions.RemoveAt(index);
        var nextIndex = Math.Min(index, _sessions.Count - 1);
        var candidate = _sessions.Skip(nextIndex).Concat(_sessions.Take(nextIndex))
            .FirstOrDefault(item => !OpenInAnotherWindow(item.Id));
        if (candidate is null)
        {
            candidate = ConversationSession.Create();
            _sessions.Insert(0, candidate);
            ApplySort();
        }
        _activeId = candidate.Id;
        nextActive = candidate;
        return true;
    }

    public void CaptureActive(
        IReadOnlyList<ChatMessage> history,
        IEnumerable<(string Label, string Text)> transcript,
        string? lastFinishReason)
    {
        if (_sessions.Count == 0) return;
        Active.Capture(history, transcript, lastFinishReason);
        ApplySort();
    }

    /// <summary>Re-order the list after a session's UpdatedAt/CreatedAt may have changed.</summary>
    public void ApplySort()
    {
        if (_sessions.Count <= 1) return;
        if (_sortMode == SessionSortMode.UpdatedDesc)
        {
            _sessions.Sort((a, b) =>
            {
                var byUpdated = b.UpdatedAt.CompareTo(a.UpdatedAt);
                if (byUpdated != 0) return byUpdated;
                var byCreated = b.CreatedAt.CompareTo(a.CreatedAt);
                return byCreated != 0 ? byCreated : string.CompareOrdinal(b.Id, a.Id);
            });
        }
        else
        {
            _sessions.Sort((a, b) =>
            {
                var byCreated = b.CreatedAt.CompareTo(a.CreatedAt);
                return byCreated != 0 ? byCreated : string.CompareOrdinal(b.Id, a.Id);
            });
        }
    }
}
