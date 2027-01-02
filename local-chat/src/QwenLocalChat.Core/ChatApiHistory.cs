namespace QwenLocalChat.Core;

/// <summary>Only adjacent, complete text exchanges with this connection belong in its next request.</summary>
public static class ChatApiHistory
{
    // Resending a full context cannot resume this partial reply like a shorter output cap can.
    public const string ContextLimitReason = "model_context_window_exceeded";

    // A local revision keeps the generating connection as provenance. It was
    // never submitted to that connection. Snapshot IDs only, including edits
    // saved by the single-connection client, so a later undo cannot alter a queue item.
    public static IReadOnlySet<string>? CaptureEdits(ConversationSession session) =>
        session.Revisions.Count == 0 ? null : session.Revisions.Select(edit => edit.TurnId).ToHashSet(StringComparer.Ordinal);

    // Apply the outcome to the same turn for both a new answer and a continuation.
    // A completed continuation replaces the old interrupted state.
    public static ChatMessage RecordReply(ChatMessage reply, string? scopeId, string? finishReason) =>
        reply with { ApiScopeId = scopeId, ApiInterrupted = scopeId is not null && IsInterrupted(finishReason) };

    // A continuation can exhaust the context without adding any publishable text.
    // Keep the existing turn and its evidence. Never stamp a different or edited reply.
    public static bool TryRecordContinuationLimit(ConversationSession session, ChatMessage previous, bool contextFull)
    {
        if (!contextFull || previous is not { Role: "assistant", ApiScopeId: not null }
            || session.History.LastOrDefault() != previous) return false;
        session.History[^1] = RecordReply(previous, previous.ApiScopeId, ContextLimitReason);
        session.LastFinishReason = ContextLimitReason;
        return true;
    }

    internal static bool IsInterrupted(string? finishReason) =>
        string.Equals(finishReason, "cancelled", StringComparison.OrdinalIgnoreCase)
        || string.Equals(finishReason, "interrupted", StringComparison.OrdinalIgnoreCase)
        || string.Equals(finishReason, "length", StringComparison.OrdinalIgnoreCase)
        || string.Equals(finishReason, ContextLimitReason, StringComparison.OrdinalIgnoreCase);

    public static IReadOnlyList<ChatMessage> Build(IReadOnlyList<ChatMessage> history, string scopeId,
        string question, int maxRounds, IReadOnlySet<string>? editedTurnIds = null) =>
        Build(history, scopeId, question, maxRounds, editedTurnIds, continuing: false);

    // Only the Continue action may include the unfinished last answer. Typing the
    // same prompt, previewing history or approving a parameter change cannot.
    public static IReadOnlyList<ChatMessage> BuildContinuation(IReadOnlyList<ChatMessage> history,
        string scopeId, int maxRounds, IReadOnlySet<string>? editedTurnIds = null) =>
        Build(history, scopeId, ConversationExport.ContinuePrompt, maxRounds, editedTurnIds, continuing: true);

    private static IReadOnlyList<ChatMessage> Build(IReadOnlyList<ChatMessage> history, string scopeId,
        string question, int maxRounds, IReadOnlySet<string>? editedTurnIds, bool continuing)
    {
        var start = history.Count;
        var first = ChapterHistory.Start(history);
        while (start >= first + 2 && maxRounds-- > 0 && !string.IsNullOrWhiteSpace(scopeId))
        {
            var user = history[start - 2];
            var answer = history[start - 1];
            if (user.Role != "user" || answer.Role != "assistant"
                || user.ApiScopeId != scopeId || answer.ApiScopeId != scopeId
                || string.IsNullOrWhiteSpace(user.TurnId) || user.TurnId != answer.TurnId
                || (answer.ApiInterrupted && !(continuing && start == history.Count))
                || editedTurnIds?.Contains(user.TurnId) == true
                || user.Sources is not null || answer.Sources is not null
                || string.IsNullOrWhiteSpace(user.Content) || string.IsNullOrWhiteSpace(answer.Content))
                break;
            start -= 2;
            // Resuming a one-question request must not reintroduce older text.
            if (answer.ApiInterrupted && answer.Evidence?.Mode is "ignored" or "apiSingle") break;
        }

        var messages = new List<ChatMessage>(history.Count - start + 1);
        for (var i = start; i < history.Count; i++)
            messages.Add(new ChatMessage(history[i].Role, history[i].Content));
        messages.Add(new ChatMessage("user", question));
        return messages;
    }
}

/// <summary>Snapshot public connection identity and options, never a saved secret.</summary>
public sealed record ChatApiSubmission(ChatApiProfile Profile, bool Stream, TimeSpan Timeout, int HistoryRounds)
{
    // Only material already on the composer can return to it. A missing reference
    // is intentional even when the user selected manuscript text for this send.
    public ChatReference? DraftReference { get; init; }
    public ChapterApiSelection? Chapter { get; init; }
    public IReadOnlySet<string>? EditedTurnIds { get; init; }
    // Only set by a one-shot, user-reviewed parameter-change continuation.
    public string? AuthorizedHistoryScopeId { get; init; }
}
