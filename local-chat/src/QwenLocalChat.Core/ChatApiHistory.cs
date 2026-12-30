namespace QwenLocalChat.Core;

/// <summary>Only adjacent, complete text exchanges with this connection belong in its next request.</summary>
public static class ChatApiHistory
{
    // A local revision keeps the generating connection as provenance. It was
    // never submitted to that connection. Snapshot IDs only, including edits
    // saved by the single-connection client, so a later undo cannot alter a queue item.
    public static IReadOnlySet<string>? CaptureEdits(ConversationSession session) =>
        session.Revisions.Count == 0 ? null : session.Revisions.Select(edit => edit.TurnId).ToHashSet(StringComparer.Ordinal);

    public static IReadOnlyList<ChatMessage> Build(IReadOnlyList<ChatMessage> history, string scopeId,
        string question, int maxRounds, IReadOnlySet<string>? editedTurnIds = null)
    {
        var start = history.Count;
        while (start >= 2 && maxRounds-- > 0 && !string.IsNullOrWhiteSpace(scopeId))
        {
            var user = history[start - 2];
            var answer = history[start - 1];
            if (user.Role != "user" || answer.Role != "assistant"
                || user.ApiScopeId != scopeId || answer.ApiScopeId != scopeId
                || string.IsNullOrWhiteSpace(user.TurnId) || user.TurnId != answer.TurnId
                || editedTurnIds?.Contains(user.TurnId) == true
                || user.Sources is not null || answer.Sources is not null
                || string.IsNullOrWhiteSpace(user.Content) || string.IsNullOrWhiteSpace(answer.Content))
                break;
            start -= 2;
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
    public IReadOnlySet<string>? EditedTurnIds { get; init; }
}
