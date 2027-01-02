using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

public sealed record CreativeFact(string Text, string Reason, string SessionId, string TurnId, string Subject);
public sealed record CreativeMemoryEvidence(CreativeFact Fact, string Original, string SourceLabel,
    int? EffectiveFrom, int? EffectiveUntil, string? WorkId, string Reason);
public sealed record CreativeMemoryClarification(string Question, string SessionId, string? WorkId, string Reason);
public sealed record CreativeMemoryResolution(IReadOnlyList<CreativeFact> Facts,
    IReadOnlyList<CreativeMemoryEvidence> Evidence, IReadOnlyList<CreativeMemoryClarification> Clarifications);

// Resolve facts within a single conversation. Titles disambiguate stories in that
// conversation but never grant permission to read another one. Only an explicit
// workspace selection can carry an asset/version across sessions.
public static class CreativeMemory
{
    private static readonly Regex Work = new(@"《(?<work>[^《》\r\n]{1,48})》");
    private static readonly Regex Chapter = new(@"第\s*(?<chapter>\d{1,5}|[零一二三四五六七八九十百]{1,7})\s*章");
    private static readonly Regex Trial = new(@"试稿|试一次|先试|试试|这次看看|这张|仅本次|这一次|临时试|备选|考虑|讨论|也许|不妨");
    private static readonly Regex Speculation = new(@"[？?]|假如|假设|如果|建议|能否|是否|不[要是]|尚未|未确认|别把|不必|没想好|转述|[引摘]用|例如|举例|示例|翻译|改写这句|他说|她说|[“「""].*(?:更正|设定|撤销|确认)");
    private static readonly Regex Confirm = new(@"设定|确认|正式|更正|改为|改成|以后|今后|从此|一直|默认|原定|定为|定稿|保持");
    private static readonly Regex Rollback = new(@"^(?:请)?(?:撤销|撤回|取消)(?:刚才|刚刚|上条|上一条|上次|上一个|这次)?的?(?<attr>称呼|头发|发型|服装|对白|名字)?(?:更正|修改|变更|改动|设定|临时安排)[。！!]*$");
    private const string Name = @"(?<person>[\p{IsCJKUnifiedIdeographs}·]{2,7}?)";
    private const string Look = @"(?<value>[\p{IsCJKUnifiedIdeographs}]{0,5}?(?:长发|短发|卷发|直发|色头发|黑发|白发|银发|金发|红发))";
    private static readonly Regex Property = new(@"^" + Name + @"的?(?<attr>头发|发型|发色|称呼|名字|姓名|对白|自称|说话方式|口头禅|服装|外套|武器|身份|代号|眼睛|瞳色|性格|年龄|身高|配饰|帽子)(?<verb>是|为|用|叫|穿|改成|改为|设为|定为|换成|：|:)\s*(?<value>[^，,；;。！？\r\n]{1,68})");
    private static readonly Regex Appearance = new(@"^(?:" + Name + @")?(?:的?头发|的?发型)?(?:默认|临时|暂时|平时)?(?:是|为|留着?|改成|改为|写成|保持|染成|换成|设为)\s*" + Look);
    private static readonly Regex Strip = new(@"^(?:人物设定|角色设定|正式确认|确认|更正|设定|正式|临时|默认|从|仅限|只限|为?试稿|现在|以后|请记住|为了[^，,]{1,14}[，,]|[：:，,\s])+");
    private static readonly Regex ChangeLength = new(@"(?:把)?(?<who>[\p{IsCJKUnifiedIdeographs}]{1,5}?)的?头发(?:改|剪|留)(?:成)?(?<len>短|长)");
    private static readonly Regex Speech = new(@"(?:写)?(?<who>[\p{IsCJKUnifiedIdeographs}]{1,5}?)的对白[，,]?尽量(?<value>[^，,。！？\r\n]{1,40})");
    private sealed record Entry(string Work, string Person, string Attribute, string Value, string Id,
        string Original, int? Chapter, bool Temporary, bool Current, int Order);

    public static IReadOnlyList<CreativeFact> Resolve(ConversationSession session, IReadOnlyList<ConversationSession> sessions, string prompt)
        => ResolveDetailed(session, sessions, prompt).Facts;

    public static CreativeMemoryResolution ResolveDetailed(ConversationSession session, IReadOnlyList<ConversationSession> sessions, string prompt)
    {
        var entries = new List<Entry>();
        // Both sides share a turn ID. Older one-time chapter requests may be
        // identifiable only from the answer's receipt, not the visible prompt.
        var excludedTurns = session.History
            .Where(m => m.TurnId != null && (m.Sources != null || ChapterHistory.IsSelection(m)))
            .Select(m => m.TurnId).ToHashSet();
        var works = new HashSet<string>(StringComparer.Ordinal);
        foreach (var turn in session.Transcript)
        {
            if (turn.Label is not ("你" or "用户" or "user") || turn.Text.Length > 1600 || excludedTurns.Contains(turn.TurnId)) continue;
            Read(turn.Text.Trim(), turn.TurnId ?? "", false);
        }

        var questions = new List<CreativeMemoryClarification>();
        var target = Title(prompt);
        var chapter = ChapterNumber(prompt);
        if (target.Length == 0 && works.Count > 1)
        {
            questions.Add(new("要沿用哪部作品的设定？", session.Id, null, "多部作品"));
            return new([], [], questions);
        }
        if (target.Length == 0 && works.Count == 1) target = works.Single();
        if (prompt.Length <= 1600 && (Trial.IsMatch(prompt) || Confirm.IsMatch(prompt))) Read(prompt, "", true);
        var chosen = entries.Where(e => e.Work == target &&
                (e.Current || (e.Temporary ? chapter.HasValue && chapter == e.Chapter : e.Chapter is null || chapter >= e.Chapter)))
            .GroupBy(e => (e.Person, e.Attribute))
            .Select(g => g.MaxBy(e => (e.Current, e.Temporary, e.Order))!).ToArray();
        var people = chosen.Select(e => e.Person).Distinct().ToArray();
        var named = people.Where(p => prompt.Contains(p, StringComparison.Ordinal)).ToArray();
        if (people.Length > 1 && named.Length == 0 && Regex.IsMatch(prompt, @"她(?!们)|他(?!们)"))
            questions.Add(new("这里指的是" + string.Join("还是",people.Take(3)) + "？请把“她”或“他”换成名字。", session.Id, target, "人物不唯一"));

        var evidence = new List<CreativeMemoryEvidence>();
        foreach (var e in chosen)
        {
            if (named.Length > 0 && !named.Contains(e.Person)) continue;
            var value = e.Value;
            if (e.Attribute == "头发" && named.Length == 1 && !Speculation.IsMatch(prompt)
                && Regex.Match(prompt, @"(?:改成|改为)(长发|短发)") is { Success:true } length)
                value = Regex.Replace(value, "(长发|短发)$", length.Groups[1].Value);
            var text = e.Person + (e.Attribute == "头发" ? "" : "的" + e.Attribute) + "：" + value;
            var reason = e.Current ? "本次要求" : e.Temporary ? "临时章节设定" : "本会话用户已确认设定";
            var fact = new CreativeFact(text, reason, session.Id, e.Id, e.Person);
            evidence.Add(new(fact, e.Original, e.Current ? "本次请求" : "你", e.Chapter, e.Temporary ? e.Chapter : null, target, reason));
        }
        return new(evidence.Select(e => e.Fact).ToArray(), evidence, questions);

        void Read(string text, string id, bool current)
        {
            if (text.Length == 0 || Speculation.IsMatch(text) || !current && Trial.IsMatch(text)) return;
            var title = Title(text);
            if (title.Length == 0 && works.Count > 1) return;
            if (title.Length == 0 && works.Count == 1) title = works.Single();
            var number = ChapterNumber(text);
            var once = Regex.IsMatch(text,"临时|只限|仅限|暂时|仅在");
            if (once && number is null && !current) return;
            var body = Work.Replace(text,"").TrimStart('的',' ');
            if (Rollback.Match(body) is { Success:true } undo)
            {
                var attr = Attribute(undo.Groups["attr"].Value);
                var previous = entries.LastOrDefault(e => e.Work == title && (attr.Length == 0 || e.Attribute == attr));
                if (previous != null && (body.Contains("设定") || entries.Any(e => e.Work == title &&
                    e.Person == previous.Person && e.Attribute == previous.Attribute && e.Order < previous.Order)))
                    entries.RemoveAll(e => e.Work == title && e.Id == previous.Id && e.Order == previous.Order);
                return;
            }
            var phrase = Strip.Replace(Chapter.Replace(body,""), "").TrimStart('起','的');
            var confirmed = current || once || Confirm.IsMatch(text);
            var property = Property.Match(phrase);
            var hair = Appearance.Match(phrase);
            var known = entries.Where(e=>e.Work==title).Select(e=>e.Person).Distinct().Take(2).ToArray();
            string? NameOf(string word) => word is "" or "她" or "他" or "把她" or "把他" or "给她" or "给他" or "临时" or "暂时"
                ? known.Length == 1 ? known[0] : null : word;
            string? person = null;
            string attribute = "", value = "";
            if (confirmed && property.Success)
            {
                person = NameOf(property.Groups["person"].Value);
                attribute = Attribute(property.Groups["attr"].Value);
                value = property.Groups["value"].Value.Trim();
                if (property.Groups["verb"].Value == "用" && attribute == "对白") value = "用" + value;
            }
            else if (hair.Success && (confirmed || phrase.Contains('留')))
            {
                person = NameOf(hair.Groups["person"].Value);
                attribute = "头发";
                value = hair.Groups["value"].Value;
            }
            else if (confirmed && ChangeLength.Match(phrase) is { Success:true } change)
            {
                person = NameOf(change.Groups["who"].Value);
                attribute = "头发";
                var basis = entries.LastOrDefault(e => e.Work == title && e.Person == person && e.Attribute == attribute && !e.Temporary
                    && (e.Chapter == null || number >= e.Chapter));
                if (basis == null) return;
                value = Regex.Replace(basis.Value, "(长发|短发)$", change.Groups["len"].Value + "发");
            }
            else if (confirmed && Speech.Match(phrase) is { Success:true } voice)
            {
                person = NameOf(voice.Groups["who"].Value);
                attribute = "对白";
                value = "尽量" + voice.Groups["value"].Value;
            }
            if (string.IsNullOrEmpty(person) || value.Length == 0 || person.StartsWith("第") || person.Contains("设定")) return;
            if (title.Length > 0) works.Add(title);
            entries.Add(new(title, person, attribute, value, id, text, number, once, current, entries.Count));
        }
    }

    internal static IEnumerable<string> ApplicableFacts(string source, IReadOnlyList<CreativeFact> facts,
        IReadOnlyList<CreativePick> picks, string instruction)
    {
        foreach (var fact in facts)
        {
            if (picks.Any(p => p.Kind is StudioKind.Person or StudioKind.Outfit or StudioKind.Setting or StudioKind.PersonView
                && (p.Name.Contains(fact.Subject) || p.Source.Text.Contains(fact.Subject) || p.Kind == StudioKind.Outfit))
                || instruction.Contains(fact.Subject) && Regex.IsMatch(instruction, "改为|改成|换成|设为|试试")
                || source.Contains(fact.Text)) continue;
            yield return "本作设定 / " + fact.Text;
        }
    }

    internal static string Title(string text) => Work.Match(text).Groups["work"].Value;
    internal static int? ChapterNumber(string text)
    {
        var raw = Chapter.Match(text).Groups["chapter"].Value;
        if (int.TryParse(raw, out var number)) return number;
        int total = 0, pending = 0;
        foreach (var c in raw)
        {
            var digit = "零一二三四五六七八九".IndexOf(c);
            if (digit >= 0) pending = digit;
            else { total += Math.Max(1,pending) * (c == '十' ? 10 : 100); pending = 0; }
        }
        return total + pending == 0 ? null : total + pending;
    }
    private static string Attribute(string value) => value switch { "发型" => "头发", "自称" => "对白", _ => value };
}
