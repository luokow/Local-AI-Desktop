namespace QwenLocalChat.Core;

public static class TranscriptPresentationPolicy
{
    public const string AssistantLabel = "AI";

    public static bool IsAssistant(string label)
        => string.Equals(label, AssistantLabel, StringComparison.OrdinalIgnoreCase)
           || string.Equals(label, "Qwen", StringComparison.OrdinalIgnoreCase);

    public static bool CanCopy(string label)
        => IsAssistant(label) || CanEdit(label);

    public static bool CanEdit(string? label)
        => string.Equals(label, "你", StringComparison.Ordinal);

    public static bool IsVisible(ConversationTurn turn)
        => SystemNoticePolicy.ShouldPersist(turn.Label, turn.Text)
            && !SystemNoticePolicy.IsEmptySessionPlaceholder(turn.Label, turn.Text);

    // Older transcripts can contain two value-equal, unnumbered messages. Only
    // the resolved object identifies one of them. A rebuilt row needs a stable ID.
    public static int VisibleIndexOf(IEnumerable<ConversationTurn> transcript, ConversationTurn target)
    {
        var index = 0;
        var match = -1;
        var ambiguous = false;
        foreach (var turn in transcript)
        {
            if (!IsVisible(turn)) continue;
            if (ReferenceEquals(turn, target)) return index;
            if (!string.IsNullOrEmpty(target.TurnId) && turn == target)
            {
                ambiguous = match >= 0;
                match = index;
            }
            index++;
        }
        return ambiguous ? -1 : match;
    }
}
