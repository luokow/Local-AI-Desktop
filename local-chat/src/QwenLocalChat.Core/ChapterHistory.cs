namespace QwenLocalChat.Core;

/// <summary>A reviewed chapter request stays visible in the transcript, outside automatic history.</summary>
public static class ChapterHistory
{
    // Old files can carry only the evidence. Local writing also records book evidence,
    // so do not infer an API approval from a local chapter alone.
    public static bool IsSelection(ChatMessage message) => message.ChapterSelection
        || message.ApiScopeId is not null && message.Evidence?.Items.Any(source => source.Kind == "book") == true;

    public static bool RequiresReview(IReadOnlyList<ChatMessage> history, int user)
        => user >= 0 && user < history.Count && (IsSelection(history[user])
            || user + 1 < history.Count && history[user + 1].Role == "assistant" && IsSelection(history[user + 1]));

    // An old derived reply may explicitly refer to the selected exchange. Do not move
    // that content to another request just because the direct receipt is farther back.
    public static int Start(IReadOnlyList<ChatMessage> history)
    {
        HashSet<string>? excluded = null;
        var start = 0;
        for (var index = 0; index < history.Count; index++)
        {
            var message = history[index];
            if (!IsSelection(message) && !(excluded != null &&
                message.Evidence?.PriorTurns?.Any(excluded.Contains) == true)) continue;
            if (!string.IsNullOrWhiteSpace(message.TurnId))
                (excluded ??= new(StringComparer.Ordinal)).Add(message.TurnId);
            start = index + 1;
            if (message.Role == "user" && start < history.Count && history[start].Role == "assistant") start++;
        }
        return start;
    }

    public static IReadOnlyList<ChatMessage> Recent(IReadOnlyList<ChatMessage> history)
        => Start(history) is > 0 and var offset ? history.Skip(offset).ToArray() : history;
}
