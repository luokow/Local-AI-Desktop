using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

// Bounded local receipts. A comparison keeps the bare question on the user
// turn, so the answer records the reviewed web selection separately.
public sealed record AnswerSource(string Kind, string Id, string Text, string? Reason = null,
    long? Timestamp = null, string? Origin = null)
{
    public static AnswerSource WebSelection(ChatReference part)
        => new(part.WebPastedAt is null ? "webRead" : "webPasted", "", Excerpt(part.Evidence),
            part.WebOriginalExcerpt is null ? null : "edited",
            (part.WebPastedAt ?? part.WebRetrievedAt)?.ToUnixTimeMilliseconds(),
            part.WebModelAddress is { } address ? Excerpt(address, 619) : null);

    public static string Excerpt(string value, int length = 420)
        => value.Length <= length ? value : value[..(char.IsHighSurrogate(value[length - 1]) ? length - 1 : length)] + "…";
}

public sealed record RecallEvidence(string Context, string? Literal, IReadOnlyList<AnswerSource> Sources,
    bool Filtered = false, string? Clarification = null);

public sealed record AnswerEvidence(string Mode, IReadOnlyList<AnswerSource> Items,
    IReadOnlyList<string>? PriorTurns = null)
{
    public static bool IsQuestion(string prompt)
    {
        if (prompt.Length is 0 or > 96) return false;
        if (!prompt.Contains("依据") && !prompt.Contains("为什么") && !prompt.Contains("为何")
            && !prompt.Contains("根据") && !prompt.StartsWith('w') && !prompt.StartsWith('W')) return false;
        return Regex.IsMatch(prompt.Trim(),
            @"^(?:查看(?:这次|本次|上次|刚才的)?(?:回答|回复)?依据|(?:你)?(?:刚才|刚刚|上次|这次)?(?:的)?(?:回答|回复|说法)(?:的)?依据是什么|(?:你)?(?:刚才|刚刚)?(?:为什么|为何)(?:要)?(?:这样|这么)(?:写|说|回答|记|判断)|你(?:刚才)?为什么把[\p{L}\d]{1,12}写成[\p{L}\d]{1,20}|你(?:刚才)?(?:是)?根据什么(?:这么|这样)?(?:说|写|回答|判断)的?|why did you (?:write|say|answer) (?:that|this)|what was your source)[？?。！!]*$",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.NonBacktracking);
    }

    public static AnswerEvidence Capture(IReadOnlyList<ChatMessage> sent, IReadOnlyList<AnswerSource> supplied,
        RecallEvidence? recall, string mode, IReadOnlyList<ChatMessage>? committed = null)
    {
        if (mode is "literal" or "clarify")
            return new(mode, recall?.Sources ?? []);
        var used = new List<AnswerSource>();
        bool InSystem(string text) => text.Length > 0 && sent.Any(m => m.Role == "system"
            && m.Content.Contains(text, StringComparison.Ordinal));
        if (recall is { Context.Length: > 0 } && InSystem(recall.Context.Trim()))
            used.AddRange(recall.Sources);
        foreach (var item in supplied)
        {
            if (used.Count >= 16) break;
            if (InSystem(item.Text)) used.Add(item with
            {
                Text = AnswerSource.Excerpt(item.Text),
                Origin = item.Origin is null ? null : AnswerSource.Excerpt(item.Origin)
            });
        }

        // Pointers only to unchanged, actually transmitted user messages.
        // Never reconstruct the prompt from the current branch on reopen.
        var turns = sent.SkipLast(1).Where(m => m is { Role:"user", TurnId.Length:>0, Sources:null })
            .TakeLast(4).Where(m => committed?.TakeLast(80).Any(c => ReferenceEquals(m, c)) == true)
            .Select(m => m.TurnId!).ToArray();
        return new(mode, used, turns.Length == 0 ? null : turns);
    }

    public static AnswerEvidence ForApi(IReadOnlyList<ChatMessage> history, IReadOnlyList<ChatMessage> sent,
        string scope, bool ignored)
    {
        // ChatApiHistory strips every local field. Keep pointers only to the
        // matching transmitted suffix, never copy a local source to the wire.
        if (sent.Count == 1) return new(ignored ? "ignored" : "apiSingle", []);
        var start = history.Count - (sent.Count - 1);
        if (start < 0 || sent.Count % 2 == 0) return new("api", []);
        for (int i = start; i < history.Count; ++i)
        {
            var original = history[i];
            var actual = sent[i - start];
            if (original.ApiScopeId != scope || original.Role != actual.Role || original.Content != actual.Content
                || string.IsNullOrEmpty(original.TurnId) || original.Sources != null)
                return new("api", []);
        }
        return new("api", [], history.Skip(start).Where(m => m.Role == "user").TakeLast(4)
            .Select(m => m.TurnId!).ToArray());
    }

    public static AnswerEvidence? Restore(AnswerEvidence? value)
    {
        if (value is not { Mode.Length: > 0 and < 32, Items.Count: <= 16 } || value.PriorTurns?.Count > 4
            || value.Items.Any(s => s is not { Kind.Length: > 0 and <= 30, Id.Length: <= 300, Text.Length: > 0 and <= 620 }
                || s.Origin?.Length > 620 || s.Reason?.Length > 300)
            || value.PriorTurns?.Any(id => id is not {Length: >0 and <=128}) == true) return null;
        return value;
    }
}
