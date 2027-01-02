namespace QwenLocalChat.Core;

// Shared by every editor of the same local history. Keep IDs only, never another
// copy of the sensitive passage. Application suppression does not alter MemOS.
public sealed class MemoryPreferences
{
    private HashSet<string> _ids = new(StringComparer.Ordinal);
    public IReadOnlySet<string> Suppressed => _ids;

    internal void Load(IEnumerable<string> values)
    {
        var ids = values.ToHashSet(StringComparer.Ordinal);
        if (ids.Any(id => string.IsNullOrWhiteSpace(id) || id.Length > 160))
            throw new HistoryIdentityException("记忆来源");
        _ids = ids;
    }

    public bool SetSuppressed(string id, bool suppress, Func<bool> save)
    {
        if (string.IsNullOrWhiteSpace(id) || id.Length > 160) return false;
        var old = _ids;
        var next = new HashSet<string>(old, StringComparer.Ordinal);
        if (!(suppress ? next.Add(id) : next.Remove(id))) return true;
        var committed = false;
        try
        {
            _ids = next;
            committed = save();
            return committed;
        }
        finally { if (!committed) _ids = old; }
    }
}
