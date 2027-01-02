using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

/// <summary>Only the confirmed instruction goes to the model. The source, revisions,
/// matching terms and project label stay in the local workspace.</summary>
public sealed record ChatRule(
    [property: JsonPropertyName("id")] string Id,
    [property: JsonPropertyName("scope")] string Scope,
    [property: JsonPropertyName("project")] string Project,
    [property: JsonPropertyName("trigger")] string Trigger,
    [property: JsonPropertyName("instruction")] string Instruction,
    [property: JsonPropertyName("sourceSession")] string SourceSession,
    [property: JsonPropertyName("sourceTurn")] string SourceTurn,
    [property: JsonPropertyName("createdAt")] DateTimeOffset CreatedAt,
    [property: JsonPropertyName("updatedAt")] DateTimeOffset UpdatedAt,
    [property: JsonPropertyName("enabled")] bool Enabled = true,
    [property: JsonPropertyName("revision")] int Revision = 1)
{
    public static bool IsValid(ChatRule? r)
        => r is { Scope: "global" or "project", Id.Length: > 0, Trigger.Length: > 0 and <= 120, Instruction.Length: > 0 and <= 600 }
            && (r.Scope == "global" ? r.Project == "" : !string.IsNullOrWhiteSpace(r.Project))
            && !string.IsNullOrWhiteSpace(r.Instruction) && r.Terms().Length > 0;

    public string[] Terms() => Trigger.Split(['、',',','，',';','；','|','\r','\n'],
        StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);

    public bool InScope(string project)
        => Scope == "global" || (Scope == "project" && !string.IsNullOrWhiteSpace(project)
            && string.Equals(Project, project.Trim(), StringComparison.OrdinalIgnoreCase));

    public string? Match(string project, string prompt)
    {
        if (!Enabled || !InScope(project) || string.IsNullOrWhiteSpace(prompt)) return null;
        return Terms().FirstOrDefault(term => term == "*" || prompt.Contains(term, StringComparison.OrdinalIgnoreCase));
    }

    public static string Compose(string instruction, IReadOnlyList<ChatRule> rules)
    {
        if (rules.Count == 0) return instruction;
        var lines = rules.Select(r => "- " + r.Instruction.Trim().ReplaceLineEndings(" "));
        return (instruction + "\n以下是用户已确认的相关写作约定。只用于本题，若本次要求另有说明，以本次为准。不能凭约定添加旧事实。"
            + "整理或改写已有材料时只使用本题明确给出的事实。严禁推断结果、进度和承诺，也不要为了凑格式补充细节。\n"
            + string.Join('\n',lines)).Trim();
    }
}

public sealed record ChatRevision(
    [property: JsonPropertyName("id")] string Id,
    [property: JsonPropertyName("turnId")] string TurnId,
    [property: JsonPropertyName("before")] string Before,
    [property: JsonPropertyName("afterHash")] string AfterHash,
    [property: JsonPropertyName("reason")] string Reason,
    [property: JsonPropertyName("createdAt")] DateTimeOffset CreatedAt,
    [property: JsonPropertyName("ruleId")] string? RuleId,
    [property: JsonPropertyName("finish")] string? Finish,
    [property: JsonPropertyName("changes")] IReadOnlyList<string>? Changes)
{
    public static string Hash(string text) => Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(text)));
}

public sealed partial class ConversationSessionWorkspace
{
    private readonly List<ChatRule> _chatRules = [];
    public IReadOnlyList<ChatRule> ChatRules => _chatRules;

    public void LoadRules(IEnumerable<ChatRule> rules)
    {
        var valid = rules.Where(ChatRule.IsValid).DistinctBy(r => r.Id).ToArray();
        _chatRules.Clear();
        _chatRules.AddRange(valid);
    }

    public IReadOnlyList<ChatRule> RulesFor(string project, string prompt)
    {
        if (string.IsNullOrWhiteSpace(prompt) || new[] { "这次不用约定", "本次不用约定", "不使用约定", "不套用约定",
            "这次别套用", "忽略之前的约定", "不沿用约定", "skip preferences", "ignore my preferences" }
            .Any(s => prompt.Contains(s,StringComparison.OrdinalIgnoreCase))) return [];
        var hits = _chatRules.Where(r => r.Match(project,prompt) is not null).OrderByDescending(r => r.Scope == "project")
            .ThenByDescending(r => r.UpdatedAt).ToArray();
        return hits.Where(r => r.Scope == "project" || !hits.Any(p => p.Scope == "project"
                && string.Equals(p.Match(project,prompt), r.Match(project,prompt), StringComparison.OrdinalIgnoreCase)))
            .DistinctBy(r => r.Instruction, StringComparer.OrdinalIgnoreCase).ToArray();
    }

    public void UpdateRule(string id, string trigger, string instruction, bool enabled)
    {
        var index = _chatRules.FindIndex(p => p.Id == id);
        if (index < 0) throw new InvalidOperationException("此约定已移除。");
        var prior = _chatRules[index];
        if (trigger.Trim() == prior.Trigger && instruction.Trim() == prior.Instruction && enabled == prior.Enabled) return;
        var next = prior with { Trigger = trigger.Trim(), Instruction = instruction.Trim(), Enabled = enabled,
            Revision = prior.Revision + 1, UpdatedAt = DateTimeOffset.Now };
        if (!ChatRule.IsValid(next)) throw new InvalidOperationException("请填写有效的触发词和约定。");
        _chatRules[index] = next;
    }

    public void RemoveRule(string id) => _chatRules.RemoveAll(r => r.Id == id);

    private static (int History, int Transcript) Locate(ConversationSession session, string id, string? before = null)
    {
        if (string.IsNullOrWhiteSpace(id)) return (-1,-1);
        var history = session.History;
        var transcript = session.Transcript;
        int h = history.FindIndex(m => m.Role == "assistant" && m.TurnId == id);
        int t = transcript.FindIndex(m => TranscriptPresentationPolicy.IsAssistant(m.Label) && m.TurnId == id);
        if (h < 0 || t < 0 || history[h].Content != transcript[t].Text || (before is not null && before != history[h].Content)
            || history.FindLastIndex(m => m.Role == "assistant" && m.TurnId == id) != h
            || transcript.FindLastIndex(m => TranscriptPresentationPolicy.IsAssistant(m.Label) && m.TurnId == id) != t)
            return (-1,-1);
        return (h,t);
    }

    private bool OwnsRevision(ConversationSession session) => session == Temporary || _sessions.Contains(session);

    public ChatRevision Revise(ConversationSession session, string turnId, string before, string after, string reason,
        string scope, string project, string trigger, string instruction, IReadOnlyList<string>? changes = null)
    {
        var (h,t) = Locate(session,turnId,before);
        if (h < 0 || !OwnsRevision(session) || (session.IsTemporary && scope != "once")) throw new InvalidOperationException("这条回答已变化，无法安全替换。请回到原消息重新选择。");
        if (after == before || string.IsNullOrWhiteSpace(after)) throw new InvalidOperationException("请先修改回答。");
        if (scope is not ("global" or "project" or "once")) throw new InvalidOperationException("请选择适用范围。");
        var now = DateTimeOffset.Now;
        ChatRule? rule = null;
        if (scope != "once")
        {
            rule = new(Guid.NewGuid().ToString("N"), scope, scope == "project" ? project.Trim() : "",
                trigger.Trim(),instruction.Trim(),session.Id,turnId,now,now);
            if (!ChatRule.IsValid(rule)) throw new InvalidOperationException("请确认项目名、触发词和具体约定。");
        }
        var revision = new ChatRevision(Guid.NewGuid().ToString("N"),turnId,before,ChatRevision.Hash(after),reason,now,
            rule?.Id, h == session.History.Count - 1 ? session.LastFinishReason : null,changes);
        session.History[h] = session.History[h] with { Content = after };
        session.Transcript[t] = session.Transcript[t] with { Text = after };
        if (h == session.History.Count - 1) session.LastFinishReason = "stop";
        session.Revisions.Add(revision);
        if (rule is not null)
        {
            if (scope == "project") session.Project = rule.Project;
            _chatRules.Add(rule);
        }
        session.UpdatedAt = now;
        ApplySort();
        return revision;
    }

    public bool UndoRevision(ConversationSession session, string revisionId)
        => UndoRevisions(session, [revisionId]);

    // A save can update several replies. Validate the entire set before
    // touching the first row, including changes made in another editor.
    public bool UndoRevisions(ConversationSession session, IReadOnlyList<string> ids)
    {
        if (ids.Count == 0 || !OwnsRevision(session)) return false;
        var turns = new HashSet<string>();
        var ready = new List<(ChatRevision Edit, int History, int Transcript)>();
        foreach (var id in ids)
        {
            var edit = session.Revisions.LastOrDefault(r => r.Id == id);
            if (edit is null || !turns.Add(edit.TurnId) ||
                session.Revisions.Last(r => r.TurnId == edit.TurnId) != edit) return false;
            var (h,t) = Locate(session,edit.TurnId);
            if (h < 0 || ChatRevision.Hash(session.History[h].Content) != edit.AfterHash) return false;
            ready.Add((edit,h,t));
        }
        foreach (var (edit,h,t) in ready)
        {
            session.History[h] = session.History[h] with { Content = edit.Before };
            session.Transcript[t] = session.Transcript[t] with { Text = edit.Before };
            if (h == session.History.Count - 1) session.LastFinishReason = edit.Finish;
            session.Revisions.Remove(edit);
            // A separately corrected or re-enabled instruction has its own intent.
            if (edit.RuleId is not null) _chatRules.RemoveAll(r => r.Id == edit.RuleId && r.Revision == 1
                && r.SourceSession == session.Id && r.SourceTurn == edit.TurnId);
        }
        session.UpdatedAt = DateTimeOffset.Now;
        ApplySort();
        return true;
    }
}
