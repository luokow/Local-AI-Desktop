namespace QwenLocalChat.Core;

/// <summary>
/// FIFO waiting list keyed by session/window id. Re-submitting the same id
/// updates the payload and keeps its place.
/// </summary>
public sealed class SessionJobQueue<T>
{
    private readonly List<T> _items = [];
    private readonly Func<T, string> _sessionId;

    public SessionJobQueue(Func<T, string> sessionId)
        => _sessionId = sessionId ?? throw new ArgumentNullException(nameof(sessionId));

    public IReadOnlyList<T> Items => _items;
    public int Count => _items.Count;

    public int Enqueue(T job)
    {
        ArgumentNullException.ThrowIfNull(job);
        var id = _sessionId(job);
        if (string.IsNullOrWhiteSpace(id))
            throw new ArgumentException("Queued job must belong to a session.", nameof(job));

        var existing = _items.FindIndex(item => _sessionId(item) == id);
        if (existing >= 0)
        {
            _items[existing] = job;
            return existing + 1;
        }

        _items.Add(job);
        return _items.Count;
    }

    public T? Dequeue()
    {
        if (_items.Count == 0) return default;
        var next = _items[0];
        _items.RemoveAt(0);
        return next;
    }

    public bool Remove(string sessionId)
    {
        return TryRemove(sessionId, out _);
    }

    /// <summary>Removes a queued job and returns its payload for caller-owned recovery.</summary>
    public bool TryRemove(string sessionId, out T? removed)
    {
        var index = _items.FindIndex(item => _sessionId(item) == sessionId);
        if (index < 0)
        {
            removed = default;
            return false;
        }

        removed = _items[index];
        _items.RemoveAt(index);
        return true;
    }

    public void ReplaceAll(IEnumerable<T> items)
    {
        ArgumentNullException.ThrowIfNull(items);
        _items.Clear();
        foreach (var item in items)
            Enqueue(item);
    }

    public int? Position(string sessionId)
    {
        var index = _items.FindIndex(item => _sessionId(item) == sessionId);
        return index < 0 ? null : index + 1;
    }

    public static string FormatStatus(int position)
        => position <= 1
            ? "排队中，当前任务结束后开始。"
            : $"排队中，前面还有 {position - 1} 个任务。";
}

public sealed record ChatQueuedTurn(
    string SessionId,
    string UserMessage,
    string VisibleUserText,
    string SubmittedInput,
    bool IsContinuation,
    bool IsSegmentTurn,
    bool UseMemos,
    bool SaveLog,
    string MemosSessionId,
    IReadOnlyList<ChatMessage> RequestHistory,
    int RequestedMaxOutputTokens,
    bool RestoreInputOnCancel,
    string SystemInstruction = "",
    IReadOnlyList<ChatAttachment>? AttachmentSnapshot = null,
    string? UserPrompt = null,
    IReadOnlyList<string>? SubmittedAttachmentPaths = null,
    ConversationEdit.RegenerationRollback? RegenerationRollback = null,
    string? RegenerationDraftInput = null,
    IReadOnlyList<ConversationTurn>? RegenerationTranscriptBase = null,
    ChatReference? Reference = null,
    string? PlainPrompt = null,
    ChatProgress? SubmittedProgress = null)
{
    public string TurnId { get; } = Guid.NewGuid().ToString("N");
    public long ImageVersion { get; init; }
    public bool ReusesImage { get; init; }
    public ChatApiSubmission? Api { get; init; }

    public ConversationDraftRecovery? RecoverDraft() =>
        Api?.Chapter is { } selection ? selection.RequestDraft() :
        RestoreInputOnCancel && !IsContinuation && RegenerationRollback is null
            ? ConversationDraftRecovery.FromSubmission(SubmittedInput, SubmittedAttachmentPaths,
                reference: Api is null ? Reference : Api.DraftReference)
            : null;

    public ManuscriptRequest? RequestedManuscript { get; init; }
    public IReadOnlyList<AnswerSource> EvidenceSources { get; init; } = [];
    public bool IgnoreMemory { get; init; }
    public bool HasCreativeContext { get; init; }
    public bool IsBookRequest { get; init; }
    public string? LocalClarification { get; init; }
}
