namespace QwenLocalChat.Core;

/// <summary>One explicit append, scoped to this live editor. Nothing here persists or submits text.</summary>
public sealed class ChatVoiceDraft(ConversationSession owner, string original)
{
    private string? _appended;
    private bool _accepted;

    public string? Append(ConversationSession current, string input, string text)
    {
        if (_accepted || !ReferenceEquals(current, owner) || input != original ||
            string.IsNullOrWhiteSpace(text)) return null;
        // WinUI TextBox uses CR. Avoid an extra blank line if either edge has a break.
        var separator = original.Length == 0 || original[^1] is '\r' or '\n' || text[0] is '\r' or '\n' ? "" : "\r";
        _accepted = true;
        return _appended = original + separator + text;
    }

    public bool CanUndo(ConversationSession current, string input) =>
        _appended != null && ReferenceEquals(current, owner) && input == _appended;

    public string? Undo(ConversationSession current, string input)
    {
        if (!CanUndo(current, input)) return null;
        _appended = null;
        return original;
    }
}
