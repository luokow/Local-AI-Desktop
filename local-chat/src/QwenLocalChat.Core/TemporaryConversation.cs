namespace QwenLocalChat.Core;

public sealed partial class ConversationSessionWorkspace
{
    // One private editor per window. It never joins the shared collection used by
    // search, recents, reference suggestions, branching or persistence.
    public ConversationSession? Temporary { get; private set; }
    private string? _returnId;
    private ConversationSession DurableActive =>
        Find(_activeId) ?? Find(_returnId ?? "") ?? _sessions[0];

    public ConversationSession OpenTemporary(Action<ConversationSession> capture)
    {
        EnsureBootstrap();
        if (Active.IsTemporary) return Active;
        capture(Active);
        _returnId = _activeId;
        Temporary ??= ConversationSession.Create();
        Temporary.IsTemporary = true;
        _activeId = Temporary.Id;
        return Temporary;
    }

    // A queue can be drained by a different window. Only that path needs to find
    // a private editor outside its window, including after switching away.
    public ConversationSession? FindSubmission(string id) => Find(id)
        ?? _windows.Select(w => w.Temporary).FirstOrDefault(t => t?.Id == id);

    // Only an explicit pick from this editor may resolve its private turns.
    public IReadOnlyList<ConversationSession> ReferenceSources(string? sourceId) =>
        Temporary is { } editor && editor.Id == sourceId && Active == editor ? [editor] : Sessions;

    public bool SaveTemporary(ConversationSession expected, bool confirmed, Func<bool> save)
    {
        if (!confirmed || Temporary != expected || Active != expected) return false;
        var committed = false;
        try
        {
            expected.IsTemporary = false;
            _sessions.Add(expected);
            ApplySort();
            committed = save();
            return committed;
        }
        finally
        {
            if (committed)
            {
                Temporary = null;
                _returnId = null;
            }
            else
            {
                _sessions.Remove(expected);
                expected.IsTemporary = true;
            }
        }
    }

    public bool DiscardTemporary(ConversationSession expected)
    {
        if (Temporary != expected || Active != expected) return false;
        var next = _sessions.FirstOrDefault(s => s.Id == _returnId && !OpenInAnotherWindow(s.Id))
            ?? _sessions.FirstOrDefault(s => !OpenInAnotherWindow(s.Id));
        if (next is null)
        {
            next = ConversationSession.Create();
            _sessions.Insert(0, next);
            ApplySort();
        }
        _activeId = next.Id;
        _returnId = null;
        Temporary = null;
        return true;
    }
}
