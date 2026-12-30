using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

public sealed record ChatReferenceIntent(string Query, string Purpose)
{
    // Request-local constraints only. Persist the selected excerpt and its own ID, never the search results.
    public IReadOnlyList<string>? CandidateIds { get; init; }
    internal IReadOnlySet<(string Chat, int Row)>? RelevantRows { get; init; }
}
public sealed record ChatReferenceHit(ConversationSession Session, int Row, ConversationTurn Turn, int Rank, string Cue)
{
    public string Id => $"{Session.Id}:{Row}";
}

/// <summary>Search only displayed messages. Ranked search results alone never select a source.</summary>
public static partial class ChatReferenceSearch
{
    // Keep the title, verb and the local clause together. A later "口吻"
    // must never turn an earlier decision into an example of style.
    private static readonly Regex Title = new(
        """(?<key>@|参考|引用|借用|借鉴|借|采用|用|取|照着?|沿用|按照|按|根据|参照|套用|模仿|沿袭|取自|出自|refer to|quote|use|和|以及|与|、|及)\s*(?:(?:上次|以前|之前|上回|刚才|前面|昨天|那次)(?:聊过|聊|说过|提到)?的?)?(?:那[个段次])?(?:旧对话|对话|会话|聊天记录|聊天)?\s*[《“「『"](?<title>[^》”」』"\r\n]{1,160})[》”」』"]""",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.NonBacktracking);
    private static readonly Regex Mention = new(@"(?:^|[\s，,、；;])@(?<title>[\p{L}\p{N}_-]{1,100})(?=$|[\s，。，,:：；;、])",
        RegexOptions.CultureInvariant, TimeSpan.FromMilliseconds(300));
    private static readonly Regex OutputStatus = new(
        @"^(?:待|未|已)(?:确认|核实|复核|处理|完成|回复|签收|付款|发货|审批)$",
        RegexOptions.CultureInvariant | RegexOptions.NonBacktracking);
    // A supplied form of address or UI label is an output value, even if a
    // different sentence asks for a tone or a chat happens to have that name.
    private const string ValueQuote = """(?:“[^”\r\n]+”|「[^」\r\n]+」|『[^』\r\n]+』|"[^"\r\n]+")""";
    private const string ValueJoin = @"[^\S\r\n]*(?:或|或者|和|与|、|及|以及)[^\S\r\n]*";
    private const string ValueField = @"(?:称呼|称谓|译名|叫法|标题|标签|按钮|文案|落款)[^，,。.!！?？；;\r\n]*";
    private static readonly Regex AssignedText = Phrase(
        "(?:" + ValueField + @"|统一|一律)用[^\S\r\n]*(?:"
        + ValueQuote + ValueJoin + ")*$");
    private static readonly Regex AssignedEnd = Phrase(
        "^(?:" + ValueJoin + ValueQuote + @")*[^\S\r\n]*(?:(?:就(?:好|行|可以|够)|即可)(?:了|啦|吧)?[^\S\r\n]*)?"
        + @"(?:[，,。.!！?？；;\r\n]|、[^\S\r\n]*" + ValueField + "用|$)");

    private static bool IsAssignedText(string text, int open, int end)
    {
        if (text[open] is not ('“' or '「' or '『' or '"')) return false;
        var prefix = text.AsSpan(0, open);
        return AssignedEnd.IsMatch(text.AsSpan(end)) &&
            AssignedText.IsMatch(prefix[(prefix.LastIndexOfAny("，,。.!！?？；;\r\n") + 1)..]);
    }

    private static readonly Regex SourceTail = new(
        @"^\s*(?:的)?(?:记录|对话|聊天|会话|资料|材料|内容|原文|设定|那(?:段|条|份)|里(?:那)?(?:段|条|份)?|里面)",
        RegexOptions.CultureInvariant | RegexOptions.NonBacktracking);

    public static ChatReferenceIntent? Parse(string text) => ParseAll(text).FirstOrDefault();

    private static bool MatchesSelection(ChatReferenceIntent intent, ChatReference item)
    {
        if (string.Equals(intent.Query, item.MatchedQuery ?? item.Title, StringComparison.OrdinalIgnoreCase)) return true;
        // A manual excerpt has no remembered query. A short title or words inside
        // that excerpt can name it again. Never fetch the rest of the message.
        return item.MatchedQuery is null && intent.CandidateIds?.Contains(item.SessionId) == true
            && (item.Title?.Contains(intent.Query, StringComparison.OrdinalIgnoreCase) == true
                || intent.RelevantRows is not null && item.Excerpt?.Contains(intent.Query, StringComparison.OrdinalIgnoreCase) == true);
    }

    public static ChatReferenceIntent[] Missing(IReadOnlyList<ChatReferenceIntent> intents, ChatReference? saved)
    {
        var available = saved?.Parts().ToList() ?? [];
        var missing = new List<ChatReferenceIntent>();
        foreach (var intent in intents)
        {
            bool Match(ChatReference item) => MatchesSelection(intent, item);
            var match = available.FirstOrDefault(item => Match(item) && item.Purpose == intent.Purpose)
                ?? available.FirstOrDefault(Match);
            if (match is null) missing.Add(intent);
            else available.Remove(match);
        }
        return [.. missing];
    }

    public static IReadOnlyList<ChatReferenceIntent> ParseAll(string text)
        => ParseNamed(text,out _).Select(m=>m.Intent).Distinct().ToArray();

    // Resolve polarity and purpose at the actual occurrence, before merging
    // repeated names. Blank title contents without changing any text offsets.
    private static List<(int Index, ChatReferenceIntent Intent)> ParseNamed(string text,out string command)
    {
        command=text;
        if (string.IsNullOrWhiteSpace(text)) return [];
        var matches = new List<Match>();
        char[]? masked=null;
        foreach (var m in Title.Matches(text).Cast<Match>().Concat(Mention.Matches(text)).OrderBy(m=>m.Index))
        {
            var title=m.Groups["title"];
            masked ??= text.ToCharArray();
            masked.AsSpan(title.Index,title.Length).Fill(' ');
            if (m.Groups["key"].Value is "用" or "和" or "与" or "、" or "及" or "以及" &&
                IsAssignedText(text, title.Index - 1, m.Index + m.Length)) continue;
            matches.Add(m);
        }
        if (masked is null) return [];
        command=new string(masked);
        List<(int,ChatReferenceIntent)> result = [];
        var end = 0;
        for (int i = 0; i < matches.Count; i++)
        {
            var m = matches[i];
            if (m.Index < end) continue;
            // A task about a quoted sentence (e.g. translating it) is not a
            // request to retrieve the sources mentioned inside that sentence.
            var prefix=text.AsSpan(0,m.Index);
            if (prefix.LastIndexOf('“')>prefix.LastIndexOf('”') ||
                prefix.LastIndexOf('「')>prefix.LastIndexOf('」') ||
                prefix.LastIndexOf('『')>prefix.LastIndexOf('』') ||
                prefix.LastIndexOf('‘')>prefix.LastIndexOf('’') ||
                prefix.Count('"')%2!=0 || prefix.Count('`')%2!=0) continue;
            var key = m.Groups["key"].Value;
            var leading = YesNoQuestion.Replace(command[end..m.Index]," ").TrimEnd();
            end = m.Index + m.Length;
            var query = m.Groups["title"].Value.Trim();
            if (query.Length == 0 || new[] { "不", "别", "无需", "不用", "不要", "禁止", "无须", "请勿",
                "不再", "并非", "不要再", "无需再", "不用再", "别再", "不必", "不必再", "不能", "不需要", "不应", "不准", "不许", "我没让你", "没让你", "don't", "do not" }.Any(s => leading.EndsWith(s, StringComparison.OrdinalIgnoreCase))) continue;
            var sourceTail = SourceTail.IsMatch(text[end..]);
            if (key == "用" && OutputStatus.IsMatch(query) && !sourceTail) continue;
            var joint = key is "和" or "与" or "、" or "及" or "以及";
            if (joint && (result.Count == 0 || (leading.Length != 0 && Purpose(leading) is null)
                || leading.IndexOfAny(['。','！','？','\n'])>=0)) continue;
            var stop = i + 1;
            while (stop < matches.Count && matches[stop].Index == matches[stop-1].Index + matches[stop-1].Length
                && matches[stop].Groups["key"].Value is "和" or "与" or "、" or "及" or "以及") stop++;
            var suffixStart = matches[stop - 1].Index + matches[stop - 1].Length;
            var suffixEnd = stop < matches.Count ? matches[stop].Index : text.Length;
            if (suffixEnd < suffixStart) continue;
            // A possessive qualifier belongs to this named source. With another
            // separately named source following it, do not let the later source's
            // style cue erase the first source merely because its qualifier is new.
            var separateFollowingSource = stop < matches.Count && ExplicitReferenceVerb(matches[stop].Groups["key"].Value);
            var namesSource = sourceTail || separateFollowingSource && text[suffixStart..suffixEnd].TrimStart().StartsWith("的", StringComparison.Ordinal);
            string[] pieces = [.. command[suffixStart..suffixEnd].Split(['，',',','。','；',';','\r','\n'])];
            var before = leading.Split(['，',',','。','；',';','、','\n']).Last().Trim();
            var purpose = Purpose(pieces[0]) ?? Purpose(before)
                ?? (matches.Count == 1 ? Purpose(command[end..]) : null)
                ?? (key is "模仿" ? "style" : key is "采用" ? "decision" : "raw");
            if (key is "按" or "按照" or "根据" or "照" or "照着" or "参照" or "采用" or "用" or "取"
                && purpose == "raw" && !namesSource && !Has(text,"对话","聊天","会话","上次")) continue;
            result.Add((m.Groups["title"].Index,new ChatReferenceIntent(query,purpose)));
        }
        return result;
    }

    private static string? Purpose(string s)
    {
        s = s.ToLowerInvariant();
        return Has(s,"口吻","语气","口气","语感","调调","风格","文风","写法","句式","措辞","语调","那样写","那么写","style","tone") ? "style"
            : Has(s,"思路","方法","做法","办法","流程","步骤","经验","套路","处理方式","怎么做的","怎么弄的","method","approach") ? "method"
            : Has(s,"结论","决定","确认","确定","规则","定的","定下","约定","安排","定好","定稿","时间","地点","金额","价格","数量","事实","原计划","约在","什么地方","碰头","集合","位置","数据","结果","敲定","说好","拍板","谈好","哪天","几点","几号","日期","在哪","哪儿","多少","地址","名额","单价","报价","约好","decision"," time ","price","location","agreed") ? "decision"
            : Has(s,"原文","原话","逐字") ? "raw" : null;
    }

    // Do not treat a later “用……” output value as another source. The
    // possessive-material rule is only for a separately and explicitly named
    // source that the user asks to reuse.
    private static bool ExplicitReferenceVerb(string key) => key is
        "参考" or "引用" or "借用" or "借鉴" or "借" or "采用" or "取" or "照" or "照着" or "沿用" or
        "按照" or "按" or "根据" or "参照" or "套用" or "模仿" or "沿袭" or "取自" or "出自" or "refer to" or "quote" or "use";

    private static bool Has(string text, params string[] words)
        => words.Any(w => text.Contains(w, StringComparison.OrdinalIgnoreCase));

    private static bool Pointer(string text)
        => Has(text,"就这样","按这个来","按上面定的","按我上面定的","照上面","按刚才","用这版","按上一版","同意上面","就按这个","就这么定");

    private static bool Decision(string s)
        => Has(s,"最终定","最后定","定在","决定","确认","更正","改到","改为","改成","就定","确定","定于","为准","采用","说错了","不再","取消","作废","一律");

    // Keep transcript offsets intact. A different question or an unknown row
    // is a boundary, even if a later message carries the expected turn ID.
    private static int Neighbor(IReadOnlyList<ConversationTurn> rows, int from, int step)
    {
        for (var i = from + step; i >= 0 && i < rows.Count; i += step)
            if (!string.Equals(rows[i].Label, "SYSTEM", StringComparison.OrdinalIgnoreCase)) return i;
        return -1;
    }

    private static bool SameExchange(IReadOnlyList<ConversationTurn> rows, int question, int answer)
    {
        var asked = rows[question].TurnId;
        var replied = rows[answer].TurnId;
        // Legacy messages can rely on direct adjacency. Across a gap, require
        // positive identification and no intervening notice from a different turn.
        if (answer == question + 1) return asked is null || replied is null || asked == replied;
        if (string.IsNullOrWhiteSpace(asked) || asked != replied) return false;
        for (int i = question + 1; i < answer; ++i)
            if (rows[i].TurnId is { } id && id != asked) return false;
        return true;
    }

    public static IReadOnlyList<ChatReferenceHit> Find(IEnumerable<ConversationSession> sessions, string query,
        string purpose, int limit = 100)
    {
        query = query.Trim();
        var matches = new List<ChatReferenceHit>();
        foreach (var session in sessions)
        {
            var exactTitle = query.Length > 0 && session.Title.Equals(query, StringComparison.OrdinalIgnoreCase);
            var titleHit = exactTitle || session.Title.Contains(query, StringComparison.OrdinalIgnoreCase);
            var rows = session.Transcript;
            var confirmed = -1;
            var cue = "";
            if (purpose == "decision" && titleHit)
            {
                for (var i = rows.Count - 1; i >= 0; --i)
                {
                    if (!TranscriptPresentationPolicy.CanEdit(rows[i].Label)) continue;
                    var response = rows[i].Text.TrimStart();
                    var declined = (response.StartsWith("不用。") || response.StartsWith("不改。")
                        || response.StartsWith("不要。") || response.StartsWith("不采用。")) && !Decision(response);
                    if (!declined && !Pointer(response))
                    {
                        if (Decision(response)) { confirmed = i; break; }
                        continue;
                    }
                    var previous = Neighbor(rows, i, -1);
                    if (previous < 0) break;
                    if (TranscriptPresentationPolicy.IsAssistant(rows[previous].Label))
                    {
                        var author = Neighbor(rows, previous, -1);
                        if (author >= 0 && TranscriptPresentationPolicy.CanEdit(rows[author].Label))
                        {
                            if (!SameExchange(rows, author, previous)) break;
                            if (Decision(rows[author].Text)) confirmed = author;
                        }
                        // A rejection can preserve an earlier explicit decision,
                        // but can never endorse the rejected assistant proposal.
                        if (confirmed < 0 && !declined) confirmed = previous;
                    }
                    else if (TranscriptPresentationPolicy.CanEdit(rows[previous].Label) && Decision(rows[previous].Text))
                        confirmed = previous;
                    if (confirmed >= 0) cue = ConversationSession.ShortTitle(response, 68);
                    break;
                }
            }
            for (int i = rows.Count - 1; i >= 0; --i)
            {
                var t = rows[i];
                if (!TranscriptPresentationPolicy.CanCopy(t.Label) || string.IsNullOrWhiteSpace(t.Text)) continue;
                if (!titleHit && !t.Text.Contains(query, StringComparison.OrdinalIgnoreCase)) continue;
                var user = TranscriptPresentationPolicy.CanEdit(t.Label);
                var rank = (exactTitle ? 500 : titleHit ? 250 : 0) + (purpose switch
                {
                    "decision" when confirmed == i => 150,
                    "decision" when user && Decision(t.Text) => 75,
                    "decision" when user => 20,
                    "method" => (Has(t.Text,"先","关联","方法","步骤","保留","例外","同时","思路","为什么","不要") ? 55 : 0)
                        + (user ? 0 : 10) + Math.Min(18,t.Text.Length / 4),
                    "style" => (user ? 60 : 0) + Math.Min(18,t.Text.Length / 3),
                    _ => 0,
                });
                matches.Add(new(session,i,t,rank,i == confirmed ? cue : ""));
            }
        }
        // Keep at least the first hit from each conversation ahead of deep
        // history so a single long transcript cannot hide its namesakes.
        var groups = matches.GroupBy(m => m.Session.Id)
            .Select(g => g.OrderByDescending(m => m.Rank).ThenByDescending(m => m.Row).ToList())
            .OrderByDescending(g => g[0].Rank).ThenByDescending(g => g[0].Session.UpdatedAt).ToArray();
        return groups.Select(g => g[0]).Concat(groups.SelectMany(g => g.Skip(1))).Take(limit).ToArray();
    }

    public static string Suggest(string original, string purpose)
    {
        if (purpose == "raw" || original.Length <= 200) return original;
        var paragraphs = original.ReplaceLineEndings("\n").Split('\n', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries);
        var likely = paragraphs.Where(p => p.Length > 10 && p.Length <= 600);
        return purpose switch
        {
            "decision" => likely.LastOrDefault(p => Decision(p) && !Pointer(p)) ?? original,
            "method" => likely.OrderByDescending(p => new[] { "关联", "同时", "保留", "例外", "原样", "同样", "用途", "方法", "步骤" }
                .Count(p.Contains)).FirstOrDefault(p => Has(p, "关联","保留","例外","原样","方法","步骤")) ?? original,
            _ => original,
        };
    }

    private static readonly Regex Fact = new(
        @"[0-9]{1,4}[:：][0-9]{2}|[0-9]+(?:\.[0-9]+)?(?:年|月|日|号|元|室|点|%|％|台|件|周)?|(?:周|星期)[一二三四五六日天]|[A-Za-z][A-Za-z0-9_.-]{2,}|[\p{IsCJKUnifiedIdeographs}]{1,10}(?:公司|大学|研究院|老师|教授|总监|经理|先生|女士)",
        RegexOptions.NonBacktracking);

    // A copied commitment can also surface with a new date or amount. Show a
    // review cue, never rewrite the answer or claim the new fact is false.
    private static readonly Regex SpecificDetail = new(
        @"[0-9]{1,2}[:：][0-9]{2}|[0-9]+(?:\.[0-9]+)?(?:年|月|日|号|元|室|点|%|％|台|件|周|天|分钟|小时)|(?:周|星期)[一二三四五六日天]|今天|明天|后天|明早|明晚|下周|下星期|下月|今晚",
        RegexOptions.NonBacktracking);

    public static string[] StyleWarnings(ChatReference? quote, string prompt, string answer, IReadOnlyList<ChatAttachment> files)
    {
        if (quote is null) return [];
        var parts = quote.Parts();
        var examples = parts.Where(q => q.Purpose == "style").ToArray();
        if (examples.Length == 0) return [];
        var current = prompt + "\n" + string.Join("\n", files.Select(f => f.TextContent))
            + "\n" + string.Join("\n", parts.Where(q => q.Purpose is "raw" or "decision").Select(q => q.Evidence));
        var alerts = new List<string>();
        foreach (Match match in Fact.Matches(string.Join("\n",examples.Select(q => q.Excerpt))))
        {
            var token = match.Value;
            if (token[0] >= '\u4e00' && token[0] <= '\u9fff' && !token.StartsWith("周") && !token.StartsWith("星期"))
            {
                var minimum = Has(token,"老师","教授","经理","先生","女士") ? 3 : 4;
                while (token.Length > minimum && !answer.Contains(token, StringComparison.Ordinal)) token = token[1..];
            }
            if (answer.Contains(token, StringComparison.OrdinalIgnoreCase)
                && !current.Contains(token, StringComparison.OrdinalIgnoreCase) && !alerts.Contains(token)) alerts.Add(token);
            if (alerts.Count >= 6) break;
        }
        foreach (Match match in SpecificDetail.Matches(answer))
        {
            if (alerts.Count >= 6) break;
            if (!current.Contains(match.Value, StringComparison.Ordinal) && !alerts.Contains(match.Value))
                alerts.Add(match.Value);
        }
        return alerts.ToArray();
    }
}
