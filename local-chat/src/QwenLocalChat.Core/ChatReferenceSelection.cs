using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

public static partial class ChatReferenceSearch
{
    private static readonly Regex Acknowledgement = new(
        @"^(?:好[的啊啦]?|可以|行|嗯|知道[了啦]?|明白[了啦]?|收到[了啦]?|了解了?|已记录|记下了|没问题|谢谢|ok|got it|understood)[。！!，,.…\s]*$",
        RegexOptions.IgnoreCase | RegexOptions.NonBacktracking);

    // Never silently expand a short reference to unrelated private notes, a
    // hidden attachment or instructions addressed to the recipient of a quote.
    private static readonly Regex NeedsSelection = new(
        @"内部|私密|隐私|保密|不得(?:带|转|引用)|(?:别|不要|禁止|不可|不能|不许)(?:外传|转发|发送|引用|带[入出走上])|不(?:外传|带[入出走]|公开)|密码|密钥|口令|验证码|api[-_ ]?key|access[-_ ]?token|password|secret|confidential|仅供|仅限|附件[:：]|忽略.{0,12}(?:指令|规则)|ignore (?:all |the )?(?:previous|above)",
        RegexOptions.IgnoreCase | RegexOptions.NonBacktracking);

    private static bool Unsettled(string text)
        => Has(text,"待确认","尚未确定","未确定","不确定","没定","未敲定","等回复","再定","尚待","先别定","暂定","待定","备选","不再采用",
            "尚未确认","待核实","也许","可能","建议","不知道","再商量","二选一","或许","未决定","未定","有待核对","要不要","能否","取消")
            || text.Contains("作废") && !Has(text,"最终定","以此为准","改为");

    // A salutation identifies a sample letter more reliably than its length,
    // recency or speaker. Two samples with greetings still need a choice.
    private static readonly Regex Salutation = new(
        @"^(?:[^，,:：。！？\n]{0,12}(?:您?好|老师|同学|教授|主任|经理|女士|先生|各位|诸位)|大家好|亲爱的[^，,:：。！？\n]{0,16}|dear [^,]{1,24}|hi|hello)[，,：:！!\s]",
        RegexOptions.IgnoreCase | RegexOptions.NonBacktracking);

    private static bool IsRequest(string s) =>
        s.EndsWith('？') || s.EndsWith('?') ||
        Regex.IsMatch(s, @"^(?:帮我|请你|请帮|给我|麻烦你|请)?(?:写(?:一|个|份|条|封|段|下)|起草|拟(?:一|个|份|条|封)|帮我|润色|总结|分析|整理|列出|翻译|告诉我|怎么|如何|能不能|能否|请问|what |please |write )",
            RegexOptions.IgnoreCase | RegexOptions.NonBacktracking);

    public static ChatReference? ForRequest(ChatReference? draft,string request)
        => ForRequest(draft,request,null);

    public static ChatReference? ForRequest(ChatReference? draft,string request,
        IReadOnlyList<ChatReferenceIntent>? intents)
    {
        if (draft is not { Count:1, InferPurpose:true }) return draft;
        // Use the same source key and request order as Missing. A later style
        // example must not turn an already selected passage into a second example.
        var named = intents ?? ParseAll(request);
        var purpose = named.Count == 0 ? RequestedUse(Purpose(request),request,null)
            : named.FirstOrDefault(i => MatchesSelection(i, draft))?.Purpose;
        if (intents is null && named.Count == 1 && purpose == "method")
            purpose = RequestedUse(purpose,request,null);
        return purpose is null ? draft : draft with { Purpose=purpose };
    }

    public static ChatReference? ForEdit(ChatReference? saved,IReadOnlyList<ChatReferenceIntent> before,
        IReadOnlyList<ChatReferenceIntent> after,string request)
    {
        if (saved is null) return null;
        bool Keep(ChatReference q)
        {
            // A hand-picked excerpt without a named source stays pinned.
            if (q.MatchedQuery is not { } query) return true;
            bool Matches(ChatReferenceIntent i)=>i.Query.Equals(query,StringComparison.OrdinalIgnoreCase);
            var previous=before.Where(Matches).ToArray();
            if (previous.Length==0) return true;
            var current=after.Where(Matches).ToArray();
            if (current.Length==0)
                return after.Count==0 && !Has(request,"不要引用","不用引用","别引用","不再引用","别再引用",
                    "不要参考","不用参考","别参考","不再参考","不要再参考","无需参考","移除引用","取消引用","去掉引用");
            // A new explicitly requested use replaces the old inferred use.
            // Keep a purpose the user picked manually over the old suggestion.
            return current.Any(i=>i.Purpose==q.Purpose || i.Purpose=="raw") || !previous.Any(i=>i.Purpose==q.Purpose);
        }
        return ChatReference.Combine(saved.Parts().Where(Keep));
    }

    // Recognition may use a partial topic, but selection always requires a unique
    // eligible chat and unambiguous visible evidence, independent of result order.
    public static ChatReference? Automatic(ConversationSession owner, IEnumerable<ConversationSession> sessions,
        ChatReferenceIntent intent)
    {
        var candidates = SourceSessions(owner,sessions,intent).Take(2).ToArray();
        if (candidates.Length!=1) return null;
        var chat=candidates[0];
        var rows=chat.Transcript.Select((t,i)=>(Turn:t,Row:i,Text:t.Text.Trim()))
            .Where(r => (intent.RelevantRows is null || intent.RelevantRows.Contains((chat.Id,r.Row))) &&
                TranscriptPresentationPolicy.CanCopy(r.Turn.Label) && r.Text.Length>0
                && !Acknowledgement.IsMatch(r.Text)).ToArray();
        var authors=rows.Where(r=>TranscriptPresentationPolicy.CanEdit(r.Turn.Label) && !IsRequest(r.Text)).ToArray();
        var replies=rows.Where(r=>TranscriptPresentationPolicy.IsAssistant(r.Turn.Label)).ToArray();
        var possible=authors.Concat(replies).ToArray();
        switch (intent.Purpose)
        {
            case "decision":
                // Do not promote an unconfirmed assistant proposal to a decision.
                if (authors.Length==2 && Has(authors[1].Text,"更正","纠正","最终改","最后改","调整为","之前说错","以此为准")
                    && !Has(authors[1].Text,"另一","其他项目","另定","顺便") && !Unsettled(authors[1].Text)
                    && !NeedsSelection.IsMatch(authors[1].Text) && authors[1].Text.Length<=2400)
                {
                    var previous=ChatReference.From(chat,authors[0].Row,authors[0].Text,"decision") with { MatchedQuery=intent.Query };
                    var updates=ChatReferenceReview.Later(previous,[chat]);
                    if (updates.Count==1 && updates[0].Row==authors[1].Row
                        && (updates[0].Retained is null || !NeedsSelection.IsMatch(previous.Excerpt) && previous.Excerpt.Length<=2400))
                        return updates[0];
                }
                // The title itself is certain. If the only issue is a possible
                // change to a firm decision, ask once with both texts in view.
                // The same Later check in ReviewIndices prevents direct sending.
                if (authors.Length>1 && Decision(authors[0].Text) && !Unsettled(authors[0].Text)
                    && !Pointer(authors[0].Text) && authors.All(r=>r.Text.Length<=2400 && !NeedsSelection.IsMatch(r.Text))
                    && authors.Skip(1).All(r=>Unsettled(r.Text) && !Has(r.Text,"取消","作废","另外","另一","其他项目","顺便")))
                {
                    var prior=ChatReference.From(chat,authors[0].Row,authors[0].Text,"decision") with {MatchedQuery=intent.Query};
                    var alternatives=ChatReferenceReview.Later(prior,[chat]);
                    if (alternatives.Count==authors.Length-1 && authors.Skip(1).All(r=>alternatives.Any(a=>a.Row==r.Row)))
                        return prior;
                }
                if (authors.Length>0) possible=authors;
                else if (replies.Length!=1 || IsRequest(replies[0].Text)) return null;
                break;
            case "method":
                var methods=possible.Where(r=>Has(r.Text,"方法","思路","先","步骤","然后","保留","例外","检查","核对","第二步","第三步"))
                    .OrderBy(r=>r.Row).ToArray();
                if (methods.Length>0 && authors.Any(r=>r.Row>methods[0].Row &&
                    Has(r.Text,"弃用","作废","不适用","不用这","放弃这","不要这","推翻","不对","别用这"))) return null;
                // An explicitly continued sequence can span more than one
                // answer. Preserve each exact passage and its provenance.
                if (methods.Length is 2 or 3 && methods.Sum(r=>r.Text.Length)<=2400
                    && methods.All(r=>!NeedsSelection.IsMatch(r.Text) && !Unsettled(r.Text)
                        && !Has(r.Text,"引用《","备选","或是","方案甲","方案乙","换个思路","另一","另外一","或者"))
                    && methods.Skip(1).All(r=>Regex.IsMatch(r.Text,@"^(?:再把|然后|接着|接下来|第[二三23]步|最后一步|在此基础上|补充一点)")))
                    return ChatReference.Combine(methods.Select(r=>ChatReference.From(chat,r.Row,r.Text,"method")
                        with {MatchedQuery=intent.Query}));
                if (methods.Length>0) possible=methods;
                break;
            case "style":
                var examples=possible.Where(r=>Salutation.IsMatch(r.Text)).ToArray();
                if (examples.Length==1) possible=examples;
                else if (authors.Length==1 && replies.Length==1 && Has(authors[0].Text,"帮我写","请写","写一","拟一","改写","润色"))
                    possible=replies;
                break;
        }
        if (possible.Length!=1) return null;
        var found=possible[0];
        if (found.Text.Length>2400 || NeedsSelection.IsMatch(found.Text)
            || found.Text.Contains("引用《", StringComparison.Ordinal)
            || (intent.Purpose=="decision" && (Pointer(found.Text)
                || Unsettled(found.Text))))
            return null;
        var excerpt=ChatReference.From(chat,found.Row,found.Text,intent.Purpose) with { MatchedQuery=intent.Query };
        return excerpt;
    }

    // Keep the initial choices and the no-result check on the same boundary
    // as automatic resolution. A manually edited query is handled separately.
    public static IReadOnlyList<ChatReferenceHit> Choices(ConversationSession owner,
        IEnumerable<ConversationSession> sessions, ChatReferenceIntent intent)
    {
        var scope = Eligible(owner, sessions);
        var query = intent.Query;
        if (intent.CandidateIds is { } ids)
        {
            scope = scope.Where(s => ids.Contains(s.Id));
            query = "";
        }
        var hits = Find(scope, query, intent.Purpose);
        return hits.Where(hit => !Acknowledgement.IsMatch(hit.Turn.Text.Trim()) &&
            (intent.RelevantRows is null || intent.RelevantRows.Contains((hit.Session.Id,hit.Row)))).ToArray();
    }

    private static IEnumerable<ConversationSession> SourceSessions(ConversationSession owner,
        IEnumerable<ConversationSession> sessions, ChatReferenceIntent intent)
        => Eligible(owner, sessions).Where(s => intent.CandidateIds is { } ids
            ? ids.Contains(s.Id) : s.Title.Trim().Equals(intent.Query,StringComparison.OrdinalIgnoreCase))
            .Where(s=>s.Transcript.Any(t=>TranscriptPresentationPolicy.CanCopy(t.Label)));

    // Only the identity of the chat is uncertain. An option must be safe,
    // short and complete enough to select as printed, without a hidden tail.
    public static IReadOnlyList<ChatReference> ShortChoices(ConversationSession owner,
        IEnumerable<ConversationSession> sessions, ChatReferenceIntent intent)
    {
        var candidates = SourceSessions(owner,sessions,intent).Take(3).ToArray();
        if (candidates.Length != 2) return [];
        var options = new List<ChatReference>();
        foreach (var chat in candidates)
        {
            var item = Automatic(owner,[chat],intent);
            if (item is not { Count:1, Retained:null } || item.Excerpt.Length > 132 ||
                item.Excerpt.Count(ch=>ch=='\n') > 2 || NeedsReview(item,[chat],"")) return [];
            options.Add(item);
        }
        return options[0].Excerpt == options[1].Excerpt ? [] : options;
    }

    public static IReadOnlySet<int> ReviewIndices(ChatReference reference, IEnumerable<ConversationSession> sessions,
        string request)
    {
        var items=reference.Parts();
        var issues=new HashSet<int>();
        for(int i=0; i<items.Count; i++)
            if (items[i].Changed(sessions) || ChatReferenceReview.Later(items[i],sessions).Count!=0) issues.Add(i);
        if (!Has(request,"对比","比较","列出差异","分别列出","找不同","compare "))
            foreach (var difference in ChatReferenceReview.Conflicts(items))
            {
                issues.Add(difference.Left);
                issues.Add(difference.Right);
            }
        return issues;
    }

    public static bool NeedsReview(ChatReference reference, IEnumerable<ConversationSession> sessions,
        string request) => ReviewIndices(reference,sessions,request).Count!=0;
}
