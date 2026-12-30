namespace QwenLocalChat.Core;

public sealed class InputHistoryNavigator
{
    private readonly List<(string Text, string? TurnId)> _entries;
    private readonly string? _lineEnding;
    private int _index;
    private string _draft = string.Empty;
    private string? _owner;

    public InputHistoryNavigator() => _entries = [];

    private InputHistoryNavigator(InputHistoryNavigator source, string lineEnding)
    {
        // Copy just the references. Only normalize text the user actually views.
        _entries = new(source._entries);
        _index = _entries.Count;
        _lineEnding = lineEnding;
    }

    private string CurrentText => _lineEnding == null
        ? _entries[_index].Text : _entries[_index].Text.ReplaceLineEndings(_lineEnding);

    public string Previous(string currentInput)
    {
        if (_entries.Count == 0) return currentInput;
        if (_index == _entries.Count) _draft = currentInput;
        if (_index > 0) _index--;
        return CurrentText;
    }

    public string Next(string currentInput)
    {
        if (_index >= _entries.Count) return currentInput;
        _index++;
        return _index == _entries.Count ? _draft : CurrentText;
    }

    // Browsing submitted prompts is shared. An unsent draft is not shared.
    // Editing a recalled line starts a fresh browse from the edited text.
    public bool IsPreview(string owner, string text)
        => _owner == owner && _index < _entries.Count && text == CurrentText;

    public string? PreviewTurnId(string owner, string text)
        => IsPreview(owner, text) ? _entries[_index].TurnId : null;

    public string DraftForSave(string owner, string text)
        => IsPreview(owner, text) ? _draft : text;

    // Each editor browses a stable list until it leaves history. A reply can
    // complete meanwhile, and a video template has several independent boxes.
    public InputHistoryNavigator StartBrowse(string lineEnding) => new(this, lineEnding);

    public string Browse(string owner, string currentInput, bool previous)
    {
        if (!IsPreview(owner, currentInput)) ResetNavigation();
        _owner = owner;
        return previous ? Previous(currentInput) : Next(currentInput);
    }

    public void Record(string input) => Record(input, null);

    public void Record(string input, string? turnId)
    {
        if (string.IsNullOrWhiteSpace(input)) return;
        _entries.Add((input, turnId));
        ResetNavigation();
    }

    public void Clear()
    {
        _entries.Clear();
        ResetNavigation();
    }

    public void ResetNavigation()
    {
        _owner = null;
        _index = _entries.Count;
        _draft = string.Empty;
    }
}
