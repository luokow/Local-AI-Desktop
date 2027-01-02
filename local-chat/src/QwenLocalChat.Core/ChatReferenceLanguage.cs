using System.Text;
using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

public static partial class ChatReferenceSearch
{
    // Explicitly quoted names still use ParseAll. For free text, start from the
    // actual conversations rather than requiring a verb immediately before a name.
    // The temporal cue, subject and requested use may occur in any order.
    // Tokenize complete speech verbs in all three places. Splitting 聊过 as
    // 聊 + 过 would make the tense marker part of an otherwise exact topic.
    private const string PriorSpeech =
        @"(?:聊|说|讲|谈|写|发|提|议论|讨论|商量|确认|探讨|研究|整理|沟通|定)(?:到|起|及)?过";

    private static readonly Regex RecallCue = Phrase(
        "上(?:一次|次|回|个对话|一条对话|一个对话|周|个月)|之前|以前|先前|前面聊|前几天|那(?:次|回|天|个对话|段聊天|份|篇|封|条|场|套)|" +
        "当时|老时间|老地方|原先|原来|昨天|前天|旧对话|老对话|历史记录|聊天记录|" + PriorSpeech + "|照旧|老样子|还记得|忘了|记不清|来着|(?:之前|当初|我们|咱们|上回)(?:约|定)的|\\b(?:previous|earlier|last time)\\b");
    private static readonly Regex ReuseCue = Phrase(
        "参考|引用|借鉴|借用|沿用|参照|援引|仿照|套用|模仿|照搬|沿袭|按原|照旧|复用|沿着|接着用|照着|对照|回顾|翻(?:翻|一下|出|下)|" +
        "找(?:找|到|一下|出|回|下)|查(?:查|一下|出|下)|还记得|调出|提取|再(?:给我)?(?:发给我|发我|说一遍|讲一遍|看一下)|\\b(?:refer to|reuse|quote)\\b");
    private static readonly Regex NegativeUse = Phrase(
        @"(?:不要|不想|不必|不用|不许|无需|无须|不准|不能|不需要|别|禁止|请勿|不再|不打算|不考虑|没有让你|没让你|别再|不)[再去拿给我也还]*" +
        @"(?:借|照|依|参|引|按|沿|取|套|学|用|模仿|带|看|查|翻|找|管|提|调|回顾|拿|顾及|考虑|理会)|(?:不用了|不作数|作废|无关|不合适|别管了|不算了|不要了|忘掉|忘了它|忽略|撇开|排除)|\b(?:do not|don't|without)\b");
    // Polarity belongs to the phrase. In a question like 能不能也用,
    // the embedded 不能 is not a prohibition. A following 别 still is.
    private static readonly Regex YesNoQuestion = Phrase("能不能|可不可以|行不行|要不要|用不用|需不需要|会不会|是不是|该不该");
    private static bool RejectsSource(string text) => NegativeUse.IsMatch(YesNoQuestion.Replace(text," "));
    private static readonly Regex WeakUse = Phrase("按照?|照|采用|根据|用|借|拿|依照|还是|照搬|从.+里|为准|那样|一样|如前|延续|\\b(?:use|follow|agreed)\\b");
    // A lexical overlap such as 学校, 使用 or 照片 is not an instruction.
    private static readonly Regex OrdinaryWord = Phrase(
        "费用|用途|作用|使用|用于|用了|用时|用完|有用|常用|照片|照相|照明|拍照|照顾|按钮|按时|按键|按下|借书|借口|拿到");
    private static bool WantsReuse(string text)
        => WeakUse.IsMatch(OrdinaryWord.Replace(text, " ")) ||
           (text.Contains('学') && Purpose(text) is "method" or "style");
    private static readonly Regex PastQuestion = Phrase("什么|怎么|哪[里天儿个家种时]|几[点号个人]|多少|能否|记得|来着|[吗呢？?]|后来|最后|说好|谈好|敲定|定下|约在|当时|再[告诉说给发]|复述|回忆|继续|忘了|记不清|告诉我|给我$|发我$|发给我$|聊的|讨论的|\\b(?:where|when|what)\\b");
    private static readonly Regex TextTask = Phrase(
        @"(?:翻译|翻成|译成|译为|英译|中译|逐字|原样|重复|照抄|(?:这句|这段|下文|以下|原文).{0,8}(?:改|润色|复述|翻)|改写(?:下面|以下)|解释(?:这句|这段)|例句|举例|示例).{0,30}[:：]|(?:翻译|转述|解释)(?:[“‘「『""\x60])");
    private static readonly Regex ShortQuestion = Phrase("时间|日期|地点|位置|价格|金额|数量|地址|名额|安排|结果|方案|说的|几点|多少|几号|哪[儿里天]|原话");
    private static readonly Regex AsksForHistory = Phrase("记得|之前聊|上次聊|上回聊|次对话|对话里|对话中|聊天记录|聊天里|聊过|说好|谈好|约好|商量|敲定|定的|定下|定在|定了|决定|来着|照旧|按原|翻[一下翻出]|查[一查下]");
    // The same old procedure can be the actual content of a reminder or a
    // pattern for a different job. Resolve the verb as well as the noun.
    private static readonly Regex Transfer = Phrase(
        "套用|套到|应用到|用到|用在|借鉴|借用|沿用|移植|举一反三|借.{0,6}(?:思路|方法)|(?:拿|按|照|学).{0,6}(?:这套|同样的|一样的|那套)(?:思路|方法|办法|做法)");
    private static readonly Regex Agreed = Phrase("定下|敲定|约定|说好|商定|谈妥|已确认|约好|决定|定好|拍板|定的");
    private static readonly Regex Recount = Phrase(
        "复述|转述|原文|原话|回忆|回顾|列出来?|列一下|再(?:给我)?(?:说|讲|发|看)|怎么(?:做|弄|处理)的|怎么做来着|具体是什么|哪些步骤|什么流程|写成.{0,5}(?:通知|提醒)");
    private static string? RequestedUse(string? purpose,string clause,string? continuation)
    {
        if (purpose!="method") return purpose;
        // A second source or a different style request does not govern
        // what we do with this procedure. Quotes can contain verbs too.
        var action=continuation is null || QuotedText.IsMatch(continuation) || Purpose(continuation)=="style"
            ? clause : clause+"，"+continuation;
        if (Transfer.IsMatch(action)) return "method";
        if (Agreed.IsMatch(action)) return "decision";
        return Recount.IsMatch(action) ? "raw" : purpose;
    }

    private static readonly Regex PriorSource = Phrase(
        "上次|上回|旧对话|上个对话|对话里|聊天记录|之前|原先|先前|那份|那篇|那封|那段聊天|前面聊|" + PriorSpeech);
    private static readonly Regex WorkOnSource = Phrase(
        "列(?:出|一下|下|成|给)|整理|归纳|总结|概括|复述|转述|提炼|说说|再说|再讲|介绍|发给|找回|回忆|回顾|重写|改一|优化|梳理|汇总|接着|继续|套[到用]|应用|用[在到]|能不能再|[中里]的(?:要求|内容|要点|意见|做法|数据|原文)");
    private static readonly Regex Boundaries = Phrase(@"[，,。！？!?；;\r\n]+");
    private static readonly Regex QuotedText = Phrase(
        "[“][^”]*[”]|[「][^」]*[」]|[『][^』]*[』]|[‘][^’]*[’]|[《][^》]*[》]|\"[^\"]*\"|\\x60[^\\x60]*\\x60");
    // Remove structural language for topic comparison only. Never rewrite the
    // question or the quoted text. Unknown content words need no dictionary.
    private static readonly Regex Glue = Phrase(PriorSpeech + "|" +
        @"[\s\p{P}\p{S}]+|关于|我们|咱们|咱俩|你们|帮我|给我|一下|麻烦|前面|之前|上一次|上次|上回|上个|以前|先前|(?:这|那)(?:场活动|个活动|份资料|个|份|封|次|篇|场|条|段|套|样)|同样|这里|里面|中的|里头|当时|后来|最终|最后|确认|敲定|说好|谈好|定下|定好|商量|拍板|讨论|记得|想起|那时|聊天记录|记录里|对话|聊天|旧记录|提到|安排|方案|决定|结论|最新|具体|集合|是什么|什么|多少|是几|时间|地点|地址|位置|地方|日期|写一[句条封份段个]|写[句条封份段个]|拟一[句条封份段个]|价格|报价|数量|单价|金额|名额|那家|说好的|口气|语气|口吻|风格|原话|写法|写的|说的|做法|办法|思路|经验|步骤|通知|方法|提醒|怎么|在哪|哪里|哪儿|几点|多少|来着|还是|照旧|参考|采用|根据|借用|借鉴|模仿|按照|一样|原来|用到|不是|定的|约的|约好|确认的|聊到|介绍|说过的|翻翻|能不能|可不可以|[的从在和与把给是聊按照着用里那也就再对个吗呢还请]");
    private static readonly Regex SubjectEdge = Phrase(
        @"^(?:(?:我|你|先|想|要|去|说|讲|看|忘了|约好|找找|查查|查下|查找|记不清|前往|参加|提及|讨论过|当初|提过|处理|翻下|关于|当年))+" +
        @"|(?:时|约|定|敲定|确定|说|说过|提过|当中|约好|里面|那边|曾经|到底|那里|最后|里的|之前|约定|还记得)+$");
    private static readonly Regex ImmediateUse = Phrase(
        @"(?:按|照|用|学|借|拿|根据|参照|模仿|沿用|采用|取自|按照|依照|参考)(?:一下|那份|这个|那篇|一份)?$");
    private static readonly Regex OrderingCue = Phrase(
        @"(?:按照?|依照|照)(?:原先|原来|之前)的?(?:顺序|次序|先后)");

    private static Regex Phrase(string pattern) => new(pattern,RegexOptions.CultureInvariant|RegexOptions.IgnoreCase|RegexOptions.NonBacktracking);

    private static bool RejectsPrevious(string? next)
        => next is not null && RejectsSource(next) &&
            Has(next,"不要用了","不用了","先别用","不合适","别再用","不作数","作废","不要再用","不要引用","不用参考");

    // An ordering instruction can describe material supplied in this request,
    // either before or after it. Do not turn it into an old-chat lookup unless
    // this or an adjacent clause names an earlier source.
    private static bool OrdersSuppliedMaterial(string line,string previous,string next,string text,int index)
    {
        if (!OrderingCue.IsMatch(line)) return false;
        var withoutOrdering=OrderingCue.Replace(line," ");
        if (Has(withoutOrdering,"对话","聊天") || RecallCue.IsMatch(withoutOrdering) || AsksForHistory.IsMatch(withoutOrdering)
            || PriorSource.IsMatch(previous) || PriorSource.IsMatch(next)) return false;
        return HasSuppliedMaterial(text[..index]) || HasSuppliedMaterial(text[(index+line.Length)..]);
    }

    private static bool HasSuppliedMaterial(string text)
    {
        var supplied=Boundaries.Split(text).Where(part=>!string.IsNullOrWhiteSpace(part)).ToArray();
        var length=supplied.Sum(part=>part.Trim().Length);
        return length>=60 || supplied.Length>=2 && length>=24;
    }

    private static IEnumerable<ConversationSession> Eligible(ConversationSession owner,IEnumerable<ConversationSession> chats)
        => chats.Where(s=>s.Id!=owner.Id && !s.IsDefaultTitle && s.Title.Trim().Length>0
            && string.Equals(s.Project,owner.Project,StringComparison.OrdinalIgnoreCase));

    private static string Key(string value)
    {
        var clean=new StringBuilder(value.Length);
        foreach(var ch in value) if (char.IsLetterOrDigit(ch)) clean.Append(char.ToLowerInvariant(ch));
        return clean.ToString();
    }

    private sealed record TopicHit(ConversationSession Chat,string Fragment,int Coverage,bool Full,int[]? BodyRows=null);

    // Preserve qualifiers. A request naming a different venue must never
    // match only because two events end in the same word.
    private static (string Longest,int Coverage) Overlap(string value,IReadOnlyList<string> terms, bool title=false)
    {
        int score=0;
        string best="";
        foreach(var term in terms)
        {
            var hit=term;
            if (!value.Contains(term,StringComparison.OrdinalIgnoreCase))
            {
                // An action + object can name an "object 的 …" title. Only
                // allow the full head noun at its start, never a shared suffix.
                if (!title || term.Length<3 || !value.StartsWith(term[1..]+"的",StringComparison.OrdinalIgnoreCase))
                    continue;
                hit=term[1..];
            }
            if (hit.Length>best.Length) best=hit;
            score+=hit.Length;
        }
        return (best,score);
    }

    private static bool IsGeneric(string term) => term is
        "上次" or "上回" or "对话" or "之前" or "昨天" or "今天" or "明天" or "上午" or "下午" or "现在" or "时间" or
        "地点" or "提醒" or "安排" or "写一句" or "一句" or "一条" or "简单" or "处理" or "资料" or "写一条" or "帮忙" or "几点" or "之前的" or "最后" or "什么" or "那边" or "开会" or "发送" or
        "短信" or "回复" or "内容" or "怎么写" or "写个" or "一下" or "一份" or "这次" or "一句话" or "消息" or "发个";

    private static string[] Subjects(string line)
        => Glue.Split(line).Where(s=>s.Length>=2).Select(s=>SubjectEdge.Replace(Key(s),"")).Where(s=>s.Length is >=2 and <=80 && !IsGeneric(s)
            && !s.All(char.IsDigit)).Distinct(StringComparer.Ordinal).Take(24).ToArray();

    private static ChatReferenceIntent ResolveNamed(ChatReferenceIntent request, ConversationSession[] chats,
        string[] subjects)
    {
        var name = request.Query;
        var matches = chats.Where(c=>c.Title.Trim().Equals(name,StringComparison.OrdinalIgnoreCase)).ToArray();
        if (matches.Length==1) return Focus(request,matches[0],subjects);
        if (matches.Length==0 && name.Length>=3 && !IsGeneric(name))
        {
            matches = chats.Where(c=>c.Title.Contains(name,StringComparison.OrdinalIgnoreCase)).ToArray();
            if (matches.Length==0)
            {
                matches = chats.Where(c=>c.Transcript.Any(t=>TranscriptPresentationPolicy.CanCopy(t.Label)
                    && t.Text.Contains(name,StringComparison.OrdinalIgnoreCase))).ToArray();
                request = request with { RelevantRows = RelatedRows(matches.SelectMany(c=>c.Transcript
                    .Select((t,i)=>(Turn:t,Row:i)).Where(x=>TranscriptPresentationPolicy.CanCopy(x.Turn.Label) &&
                        x.Turn.Text.Contains(name,StringComparison.OrdinalIgnoreCase)).Select(x=>(c,x.Row)))) };
            }
        }
        if (matches.Length==0) return request;
        var unique = matches.Length==1 ? matches[0] : Distinguish(matches,subjects,name);
        return unique is null
            ? request with { CandidateIds=matches.Select(c=>c.Id).ToArray() }
            : Focus(request with { CandidateIds=[unique.Id] },unique,subjects);
    }

    public static bool RequiresApiSelection(string text, ConversationSession owner,
        IEnumerable<ConversationSession> sessions, string? scopeId = null, int maxRounds = 0,
        IReadOnlyList<ChatMessage>? requestHistory = null, bool selectingText = false)
    {
        // Resolve "previous" only against exchanges from this connection. Even when the
        // next send omits history, the immediately preceding exchange can name a topic.
        // Never let text from a different provider suppress a request to select a source.
        var context = scopeId is null ? Array.Empty<ChatMessage>() :
            ChatApiHistory.Build(requestHistory ?? owner.History, scopeId, text, Math.Max(1, maxRounds), ChatApiHistory.CaptureEdits(owner));
        var requests = ParseFor(text, owner, sessions, context.Take(context.Count - 1).Select(m => m.Content));
        if (requests.Count == 0) return false;
        // An unqualified follow-up can use this branch's existing context or
        // enter explicit text selection. Neither path may add another source.
        if (scopeId is null || requests is not [{ CandidateIds.Count: 0 }]
            || !WorkOnSource.IsMatch(text) || !PriorSource.IsMatch(text)
            || RecallCue.Matches(text).Any(m => m.Value is not ("之前" or "原先" or "先前"))
            || AsksForHistory.IsMatch(text) || ReuseCue.IsMatch(text) || QuotedText.IsMatch(text)
            || Has(text, "对话", "聊天", "会话", "记录", "记忆", "另", "其他", "其它", "别的", "旧稿", "文件", "文档", "笔记", "资料", "@"))
            return true;
        return !selectingText && (maxRounds <= 0 || context.Count <= 1);
    }

    public static IReadOnlyList<ChatReferenceIntent> ParseFor(string text,ConversationSession owner,
        IEnumerable<ConversationSession> sessions) => ParseFor(text, owner, sessions, owner.Transcript.Select(t => t.Text));

    private static IReadOnlyList<ChatReferenceIntent> ParseFor(string text, ConversationSession owner,
        IEnumerable<ConversationSession> sessions, IEnumerable<string> context)
    {
        if (string.IsNullOrWhiteSpace(text) || TextTask.IsMatch(text)) return [];
        var direct=ParseNamed(text,out var command);
        if (direct.Count==0 && !RecallCue.IsMatch(text) && !ReuseCue.IsMatch(text) && !WantsReuse(text)) return [];
        var names=Eligible(owner,sessions).ToArray();
        var unquoted=QuotedText.Replace(text,m=>
        {
            var inner=m.Value[1..^1];
            if (inner.Length is >1 and <=160 && !m.Value.StartsWith((char)96)
                && !IsAssignedText(text,m.Index,m.Index+m.Length)
                && !direct.Any(d=>d.Intent.Query.Equals(inner.Trim(),StringComparison.OrdinalIgnoreCase))
                && !ReuseCue.IsMatch(inner) && !RejectsSource(inner)
                && names.Any(s=>s.Title.Contains(inner,StringComparison.OrdinalIgnoreCase)))
                return " "+inner+" ";
            return new string(' ',m.Length);
        });
        var found=new List<(int Index,ChatReferenceIntent Intent)>();
        foreach(var (offset,intent) in direct)
        {
            var begin = command.LastIndexOfAny(['，',',','。','.','！','？','!','?','；',';','\r','\n'],offset) + 1;
            var clause = Boundaries.Split(command[begin..], 3);
            if (RejectsSource(clause[0]) || RejectsPrevious(clause.ElementAtOrDefault(1))) continue;
            var purpose=RequestedUse(intent.Purpose,clause[0],clause.ElementAtOrDefault(1)) ?? intent.Purpose;
            found.Add((offset,ResolveNamed(intent with { Purpose=purpose },names,Subjects(unquoted))));
        }
        var clauses=Boundaries.Split(unquoted);
        int at=0;
        for (var i=0;i<clauses.Length;i++)
        {
            var line=clauses[i];
            if (string.IsNullOrWhiteSpace(line)) continue;
            at=unquoted.IndexOf(line,at,StringComparison.Ordinal);
            int index=at;
            at+=line.Length;
            if (RejectsSource(line) || RejectsPrevious(clauses.ElementAtOrDefault(i+1))) continue;
            var previous=i>0 && !RejectsSource(clauses[i-1]) ? clauses[i-1] : "";
            var next=i+1<clauses.Length && !RejectsSource(clauses[i+1]) ? clauses[i+1] : "";
            var purpose=Purpose(line);
            var history=RecallCue.IsMatch(line) || (PriorSource.IsMatch(next) && (PastQuestion.IsMatch(line)
                || Purpose(line)!=null) && !ReuseCue.IsMatch(next));
            var reuse=ReuseCue.IsMatch(line);
            var weak=WantsReuse(line);
            var reuseNext=ReuseCue.IsMatch(next);
            var related=reuseNext || WantsReuse(next) || PastQuestion.IsMatch(next);
            var previousTopic=RecallCue.IsMatch(previous);
            var material = history && PriorSource.IsMatch(line)
                && (WorkOnSource.IsMatch(line) || WorkOnSource.IsMatch(next));
            purpose=RequestedUse(purpose ?? Purpose(next) ?? Purpose(previous),line,next);
            if (!history && !reuse && !reuseNext && !(purpose!=null && (weak || previousTopic))) continue;
            var priorTask=history && (material || reuse || weak || AsksForHistory.IsMatch(line) || PastQuestion.IsMatch(line)
                || reuseNext || related && (purpose!=null || PastQuestion.IsMatch(next) &&
                   Has(line,"那次","那回","那份","那段","上次","上回","之前聊"))
                || ShortQuestion.Matches(line).LastOrDefault() is { } m && m.Index+m.Length==line.TrimEnd().Length);
            if (history && !priorTask) continue;
            if (OrdersSuppliedMaterial(line,previous,next,text,index)) continue;
            var parts=Subjects(line);
            // “当时” can refer to an event described in this very message. Require
            // the same subject in the supplied material, not just a long preamble.
            // Never suppress a separate old-chat request or a named source.
            if (index > 0 && line.Contains("当时") && !reuse && !reuseNext && !PriorSource.IsMatch(line)
                && !PriorSource.IsMatch(previous) && !PriorSource.IsMatch(next)
                && !AsksForHistory.IsMatch(line) && !Recount.IsMatch(line)
                && Overlap(text[..index], parts).Longest.Length >= 2)
                continue;
            var title=Key(line);
            var hits=new List<TopicHit>();
            foreach(var chat in names)
            {
                var key=Key(chat.Title);
                if (key.Length<2 || IsGeneric(key)) continue;
                int pos=title.IndexOf(key,StringComparison.Ordinal);
                if (pos>=0)
                {
                    if (!history && !reuse && !reuseNext && !previousTopic &&
                        !ImmediateUse.IsMatch(title[..pos])) continue;
                    if (!history && pos+key.Length<title.Length && !SourceSuffix(title[(pos+key.Length)..])) continue;
                    if (purpose is null && !reuse && !history && !reuseNext) continue;
                    hits.Add(new(chat,key,key.Length,true));
                }
                else if ((history || reuse || reuseNext || previousTopic) && parts.Length!=0)
                {
                    var (phrase,coverage)=Overlap(key,parts,title:true);
                    if (phrase.Length>=3 || phrase.Length==2 && (history || coverage>=4))
                        hits.Add(new(chat,phrase,coverage,false));
                }
            }
            // A title match is a stronger identity than a mention in somebody
            // else's message. Search the visible body only on an explicit look back.
            var minBody = reuse && PastQuestion.IsMatch(line) ? 2 : 3;
            if (hits.Count==0 && history && parts.Any(t=>t.Length>=minBody) &&
                (reuse || purpose!=null || material || PastQuestion.IsMatch(line) || related))
            {
                foreach(var chat in names)
                {
                    var matches=new List<(string Term,int Score,int Row)>();
                    for(var row=0;row<chat.Transcript.Count;row++)
                    {
                        var turn=chat.Transcript[row];
                        if (!TranscriptPresentationPolicy.CanCopy(turn.Label) || turn.Text.Length==0) continue;
                        var (term,count)=Overlap(turn.Text,parts);
                        if(term.Length>=minBody) matches.Add((term,count,row));
                    }
                    if(matches.Count>0)
                    {
                        var top=matches.MaxBy(m=>m.Score);
                        hits.Add(new(chat,top.Term,top.Score,false,
                            matches.Where(m=>m.Term==top.Term).Select(m=>m.Row).ToArray()));
                    }
                }
            }
            if (hits.Count==0)
            {
                if (direct.Count==0 && priorTask && (found.Count==0 || !previousTopic && parts.Length>0)
                    && (material || weak || AsksForHistory.IsMatch(line) || reuse ||
                        purpose!=null && PriorSource.IsMatch(line) && PastQuestion.IsMatch(line))
                    && !Has(line,"刚才","本次对话","上面","这次对话","当前对话")
                    && (!context.Any() || Has(line,"对话","聊天记录") ||
                        (material || Has(line,"上次","上回")) &&
                        !context.Any(t=>parts.Any(s=>t.Contains(s,StringComparison.OrdinalIgnoreCase)))))
                {
                    var recall=Unmatched(line,parts,purpose,names,material);
                    if (recall is not null) found.Add((index,recall));
                }
                continue;
            }
            var chosenPurpose=purpose ?? (history && Has(line+next,"原计划","照旧","计划","定了","约在","说定","定在","具体") ? "decision" : "raw");
            // Only join explicit, separate names. An overlapping short title is
            // a candidate for the same source, never a second reference.
            var separate=hits.Where(h=>h.Full && !hits.Any(other=>other.Full &&
                    other.Fragment.Length>h.Fragment.Length && other.Fragment.Contains(h.Fragment)))
                .GroupBy(h=>h.Fragment).OrderBy(g=>title.IndexOf(g.Key,StringComparison.Ordinal)).ToArray();
            if (separate.Length>1 && Has(line,"以及","分别","比较","对比","和","与","、"))
            {
                foreach(var part in separate)
                {
                    var group=part.ToArray();
                    var item=new ChatReferenceIntent(group[0].Chat.Title,chosenPurpose);
                    if(group.Length>1) item=item with { CandidateIds=group.Select(h=>h.Chat.Id).ToArray() };
                    found.Add((index+title.IndexOf(part.Key,StringComparison.Ordinal),item));
                }
                continue;
            }
            var best=hits.OrderByDescending(h=>h.Full).ThenByDescending(h=>h.Coverage).First();
            var tied=hits.Where(h=>h.Full==best.Full && h.Coverage==best.Coverage).ToArray();
            if (tied.Length>1 && Distinguish(tied.Select(t=>t.Chat).ToArray(),parts,best.Fragment) is { } only)
            {
                best=tied.Single(t=>t.Chat.Id==only.Id);
                tied=[best];
            }
            if (!reuse && !Has(line,"对话","聊天","上回","上次","之前聊")
                && context.Any(t=>t.Contains(best.Fragment,StringComparison.OrdinalIgnoreCase))) continue;
            ChatReferenceIntent match;
            if (tied.Length>1)
            {
                var common=tied.All(h=>h.Chat.Title==best.Chat.Title) ? best.Chat.Title : best.Fragment;
                match=new(common,chosenPurpose) { CandidateIds=tied.Select(h=>h.Chat.Id).ToArray() };
            }
            else
            {
                match=Focus(new(best.Chat.Title,chosenPurpose),best.Chat,parts);
                if (names.Count(t=>string.Equals(t.Title,best.Chat.Title,StringComparison.OrdinalIgnoreCase))>1)
                    match=match with { CandidateIds=[best.Chat.Id] };
            }
            if (best.BodyRows is not null)
                match=match with { RelevantRows=RelatedRows(tied.SelectMany(h=>h.BodyRows!.Select(row=>(h.Chat,row)))) };
            found.Add((index+Math.Max(0,title.IndexOf(best.Fragment,StringComparison.Ordinal)),match));
        }
        return found.OrderBy(f=>f.Index).Select(f=>f.Intent).DistinctBy(i=>(i.Query,i.Purpose)).ToArray();
    }

    // A noun appended to an unmarked title can name a different document.
    private static bool SourceSuffix(string suffix) => "的里中上所提和与".Contains(suffix[0]) ||
        suffix.StartsWith("那") || suffix.StartsWith("这") || suffix.StartsWith("定") ||
        suffix.StartsWith("当时") || suffix.StartsWith("说") || suffix.StartsWith("之前") ||
        Purpose(suffix[..Math.Min(3,suffix.Length)]) is not null;

    private static ConversationSession? Distinguish(ConversationSession[] chats,string[] terms,string topic)
    {
        if (chats.Length<2) return null;
        var markers=terms.Where(t=>!topic.Contains(t,StringComparison.OrdinalIgnoreCase)).ToArray();
        if (markers.Length==0) return null;
        var matching=chats.Where(s=>s.Transcript.Any(t=>TranscriptPresentationPolicy.CanCopy(t.Label)
            && markers.Any(q=>t.Text.Contains(q,StringComparison.OrdinalIgnoreCase)))).Take(2).ToArray();
        return matching.Length==1 ? matching[0] : null;
    }

    private static ChatReferenceIntent? Unmatched(string line,string[] terms,string? purpose,ConversationSession[] names,bool material)
    {
        // With no subject, never silently borrow the most recent message. Ask
        // about real competing values, not every conversation on the machine.
        string? key=Has(line,"时间","几点") ? "time" : Has(line,"价格","单价","金额","多少钱") ? "money" : null;
        if (key!=null && terms.Length==0)
        {
            var label=key=="time" ? "时间" : "金额";
            var choices=names.Where(s=>s.Transcript.Any(t=>TranscriptPresentationPolicy.CanEdit(t.Label)
                && t.Text.Length<=2400 && ChatFacts.Read(t.Text).ContainsKey(key))).ToArray();
            if (choices.Length==1) return new(choices[0].Title,"decision");
            return new(label,"decision") {CandidateIds=choices.Select(s=>s.Id).ToArray()};
        }
        if (terms.Length>0 && (material || PriorSource.IsMatch(line) &&
            (purpose!=null || Has(line,"对话","聊天"))))
            return new(terms.MaxBy(s=>s.Length)!,purpose ?? "raw") { CandidateIds=[] };
        return null;
    }

    // An older prompt can name the subject while only its answer contains
    // the information. Limit automatic use to those turns before ranking.
    private static HashSet<(string,int)> RelatedRows(IEnumerable<(ConversationSession Chat,int Row)> hits)
    {
        var result=new HashSet<(string,int)>();
        foreach(var (chat,row) in hits)
        {
            result.Add((chat.Id,row));
            var question=chat.Transcript[row];
            if (!TranscriptPresentationPolicy.CanEdit(question.Label) || !IsRequest(question.Text.Trim())) continue;
            var next=Neighbor(chat.Transcript,row,1);
            if (next>=0 && TranscriptPresentationPolicy.IsAssistant(chat.Transcript[next].Label)
                && SameExchange(chat.Transcript,row,next))
                result.Add((chat.Id,next));
        }
        return result;
    }

    private static ChatReferenceIntent Focus(ChatReferenceIntent intent,ConversationSession chat,string[] terms)
    {
        var termsForRow=terms.Where(t=>t.Length>=3 && !Key(chat.Title).Contains(t)).ToArray();
        if(termsForRow.Length==0 || chat.Transcript.Count<3 || intent.RelevantRows is not null) return intent;
        var matches=chat.Transcript.Select((r,i)=>(Turn:r,Row:i))
            .Where(x=>TranscriptPresentationPolicy.CanCopy(x.Turn.Label) &&
                termsForRow.Any(t=>x.Turn.Text.Contains(t,StringComparison.OrdinalIgnoreCase))).Take(2).ToArray();
        return matches.Length==1 ? intent with { RelevantRows=RelatedRows([(chat,matches[0].Row)]) } : intent;
    }
}
