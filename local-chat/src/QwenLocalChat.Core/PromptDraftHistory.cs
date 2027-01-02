namespace QwenLocalChat.Core;

public sealed record PromptDraft(StarterWorkspace Workspace, string SessionId, string Target, string Text, string? Context = null);

public sealed record PromptFill(PromptDraft Before, PromptDraft After, string Template, string Prefix,
    IReadOnlyDictionary<PromptField, string> Values)
{
    public static PromptFill Preview(PromptDraft before, string template, IReadOnlyDictionary<PromptField, string> values, string prefix)
    {
        var parsed = new PromptTemplate(template);
        var filled = parsed.Fill(values);
        var bound = parsed.Fields.ToDictionary(field => field, field => values.GetValueOrDefault(field, ""));
        return new(before, before with { Text = prefix + filled }, template, prefix, bound);
    }
}

// The existing editors own persistence. Only keep an undo receipt for the
// current window, never share field values between drafts or library entries.
public sealed class PromptDraftHistory
{
    private readonly Dictionary<(StarterWorkspace, string), PromptFill> _last = [];

    public PromptFill? Last(PromptDraft current)
    {
        var last = _last.GetValueOrDefault((current.Workspace, current.SessionId));
        return last?.After == current ? last : null;
    }

    public bool Apply(PromptFill edit, PromptDraft? current, Func<string, bool> write)
    {
        if (current is null || current != edit.Before || edit.After == current || !write(edit.After.Text)) return false;
        _last[(current.Workspace, current.SessionId)] = edit;
        return true;
    }

    public bool Undo(PromptFill edit, PromptDraft? current, Func<string, bool> write)
    {
        if (current is null || !ReferenceEquals(Last(current), edit) || !write(edit.Before.Text)) return false;
        _last.Remove((current.Workspace, current.SessionId));
        return true;
    }
}
