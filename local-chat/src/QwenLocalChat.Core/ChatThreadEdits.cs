using System.Globalization;
using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

/// <summary>An opt-in change tied to the exact answer and character range reviewed.</summary>
public sealed record ChatThreadEdit(string TurnId,int Row,string Original,ChatRelatedChange Change)
{
    public string Context => new ChatRevisionPlan(Original,Original,"","","",[Change]).Context(Change);

    public static string Apply(string original,IReadOnlyList<ChatRelatedChange> changes)
    {
        if (changes.Count==0 || changes.Any(c=>!c.CanApply))
            throw new InvalidOperationException("请选择可替换的内容。");
        return new ChatRevisionPlan(original,original,"","","",changes).Apply(changes.Select(c=>c.Start));
    }
}

public sealed partial record ChatRevisionPlan
{
    private static readonly Regex Correction = new(
        @"改[成到为在]|调(?:整)?[到成至为]|更正[为成到]?|改期到?|推迟[至到]|提前[至到]|更新[成到为]|变更[为至]|换成|重新定在",
        RegexOptions.NonBacktracking);
    private static readonly Regex TimeAction = new(@"提醒|提前|闹钟|会前|通知大家出发|签到提醒|叫醒|集合提醒",RegexOptions.NonBacktracking);
    private static readonly Regex FixedContext = new(@"另一[个场项笔份]|其他[人场项]|例外|原样|原话|引述|摘录|历史|不改|不动|别动|不变|不要改|不调整|不联动|仅供参考|无关",
        RegexOptions.NonBacktracking);

    // Prefer what the user actually called the event or item. A small list
    // of generic activities alone cannot disambiguate two equal schedules.
    private static readonly Regex Filler = new(
        @"^(?:请帮我|请把|请将|麻烦|请|把|将|给|为|那场|这场|这次|这项|这批|那个|这个|关于|本次|今天的|我说的|再把|先把|现在把)+|(?:的?开始时间|的?时间|的?安排|的?数量|的?总量|的?采购量|的?场次|定在|定于|调整到|是在|在|于|从|由|原来|原定|原本|原先|是|提前|要备|需要|预计|共计|共|的)+$",
        RegexOptions.NonBacktracking);
    private static string Identity(string value)
    {
        var clean=Day.Replace(Clock.Replace(value,""),"").Trim(' ','，','。',',','：',':','的','“','”','「','」');
        clean=Filler.Replace(clean,"").Trim(' ','的','“','”');
        return clean.Length is >=2 and <=40 && !Has(clean,"。","？","；","，","\n") ? clean : "";
    }

    private static string EventName(string row)
    {
        var time=Clock.Match(row);
        var lead=time.Success ? row[..time.Index] : row;
        var text=lead.Split(['，',',','。','；',';','\n'],StringSplitOptions.TrimEntries|StringSplitOptions.RemoveEmptyEntries).FirstOrDefault() ?? "";
        return Identity(text).Replace("提醒","").Replace("提前","").TrimEnd('的','于','在');
    }

    private static bool MatchesName(string name,string text)
    {
        if (name.Length<2) return false;
        var parts=Regex.Split(name,@"的|[\s·]|要备|需要|订购|采购").Where(p=>p.Length>=2).ToArray();
        return parts.Length>0 && parts.All(p=>text.Contains(p,StringComparison.OrdinalIgnoreCase));
    }

    private static bool ReminderAt(string text,int position,string ask)
    {
        var (start,sentence)=Sentence(text,position);
        if (Clock.Count(sentence)<=1)
        {
            // A short reply often contains only "19:10 调好投影". Both the
            // start-time search and the follow-on search need the same clue
            // from the associated question. Never let it hide an actual start.
            if (Has(sentence,"开始","举行","开会","开场","开演")) return false;
            return TimeAction.IsMatch(sentence) || (Clock.Count(text)==1 && TimeAction.IsMatch(ask));
        }
        var local=sentence[..(position-start)].Split(['，',',','、'])[^1]
            +sentence[(position-start)..].Split(['，',',','、'])[0];
        return Has(local,"提醒","提前","签到","会前","集合","出发","闹钟") && !Has(local,"开始","举行","开会","开场");
    }

    private static string SubjectOf(string text)
        => Subjects.FirstOrDefault(text.Contains) ?? (text.Contains("开会") ? "会议" : "");
    private static string ProjectOf(string text)
        => ProjectName.Match(Day.Replace(text,"")).Value.TrimStart('按','写','把','将','给','为','的','请');
    private static bool SameSubject(string x,string y)
        => x.Length>0 && y.Length>0 && (x.Contains(y) || y.Contains(x)
            || (x is "会议" or "例会") && y.Contains('会') || (y is "会议" or "例会") && x.Contains('会'));
    private static string DayOf(string text)
        => Day.Match(text).Value.Replace("星期","周").Replace("周天","周日");
    private static bool Incompatible(string original,string other)
    {
        var project=ProjectOf(original);
        var otherProject=ProjectOf(other);
        if (project.Length>0 && otherProject.Length>0 && !project.EndsWith(otherProject) && !otherProject.EndsWith(project))
            return true;
        var day=DayOf(original);
        if (day.Length>0 && DayOf(other).Length>0 && DayOf(other)!=day) return true;
        var subject=SubjectOf(original);
        var theirs=SubjectOf(other);
        return subject!="" && theirs!="" && !SameSubject(subject,theirs);
    }

    // Never search rendered attachment payloads or the full conversation title.
    private static string Prompt(ConversationSession chat,string? id)
    {
        if (id is null) return "";
        var user=chat.History.FirstOrDefault(m=>m.TurnId==id && m.Role=="user");
        return user?.Sources?.Prompt ?? chat.Transcript.FirstOrDefault(t=>t.TurnId==id
            && TranscriptPresentationPolicy.CanEdit(t.Label))?.Text ?? "";
    }

    private static IEnumerable<(int Row,ConversationTurn Turn)> Replies(ConversationSession chat,string? except=null,int? until=null)
    {
        var ids=chat.History.Where(h=>h.Role=="assistant" && h.TurnId is not null).GroupBy(h=>h.TurnId!)
            .Where(g=>g.Count()==1).ToDictionary(g=>g.Key,g=>g.First().Content);
        var ambiguous=chat.Transcript.Where(t=>t.TurnId!=null && TranscriptPresentationPolicy.IsAssistant(t.Label))
            .GroupBy(t=>t.TurnId!).Where(g=>g.Count()>1).Select(g=>g.Key).ToHashSet();
        for (var i=0;i<(until??chat.Transcript.Count);i++)
        {
            var t=chat.Transcript[i];
            if (t.TurnId is not {Length:>0} id || id==except || !TranscriptPresentationPolicy.IsAssistant(t.Label)
                || !ids.TryGetValue(id,out var raw) || raw!=t.Text || ambiguous.Contains(id)) continue;
            yield return (i,t);
        }
    }

    // The original and edited literal must be the sole change. The normal
    // review remains available when a free rewrite cannot be aligned.
    private static bool Replaced(Regex pattern,string original,string draft,out Group before,out Group after)
    {
        var (prefix,tail)=UnchangedEdges(original,draft);
        Group Find(string s) => pattern.Matches(s).Select(m=>pattern==Clock ? (Group)m : m.Groups["amount"])
            .FirstOrDefault(m=>m.Index<=prefix && m.Index+m.Length>=s.Length-tail) ?? Match.Empty;
        before=Find(original);
        after=Find(draft);
        return before.Success && after.Success && before.Value!=after.Value && before.Index==after.Index
            && !Protected(original,before.Index) && !Protected(draft,after.Index);
    }

    public static IReadOnlyList<ChatThreadEdit> ForEdit(ConversationSession chat,string id,string original,
        string draft,string note="",int? until=null)
    {
        if (draft==original || Has(note,"只改这一处","只动这一处","只改这条","只改选段","不要联动","不要改其他","其他不动")) return [];
        var ask=Prompt(chat,id);
        if (Replaced(Clock,original,draft,out var before,out var after))
        {
            var source=Sentence(original,before.Index).Text;
            if (ReminderAt(original,before.Index,ask)) return [];
            return TimeChanges(chat,id,before.Value,after.Value,source+" "+ask,note,until);
        }
        if (Replaced(Quantity,original,draft,out before,out after))
            return PriceChanges(chat,id,before,after,Line(original,before.Index).Text,ask,until);
        return [];
    }

    private static string? MatchingPreparation(string ask,string row)
    {
        var interval=Lead.Match(ask);
        if (!interval.Success || interval.NextMatch().Success || Protected(ask,interval.Index)) return null;
        var (offset,phrase)=Sentence(ask,interval.Index);
        var action=LeadAction(phrase,interval.Index-offset+interval.Length);
        if (action is null || !row.Contains(action,StringComparison.Ordinal)
            || action==SubjectOf(action) || Has(action,"开始","开场","举行","另一个","另外")) return null;
        return action;
    }

    // A user can give two different offsets in the same conversation. Read
    // the part before "提前" as the subject. The action after it (e.g. checking
    // equipment) need not contain the event name. An explicit unrelated name
    // must not set or invalidate this event's lead time.
    private static bool TimingEvidence(string source,string identity,string clause)
    {
        if (Has(clause,"？","?","如果","比如","假如","假设","原话","旧稿","举例")) return false;
        var lead=Lead.Match(clause);
        var head=lead.Success ? clause[..lead.Index].TrimEnd(' ','，',',','：',':') : clause;
        if (Incompatible(source,head)) return false;
        if (!lead.Success || head.Length==0 || MatchesName(identity,head)) return true;
        var project=ProjectOf(source);
        if (project.Length>0 && project==ProjectOf(head)) return true;
        var other=EventName(head).TrimEnd('要','需','也','请','得','应','再');
        if (other.Length<2 || MatchesName(other,source)) return true;
        if (SameSubject(SubjectOf(source),SubjectOf(head))) return true;
        return !Clock.IsMatch(head) && Has(head,"这次","这场","本次","这件","上面","这个","会前","请大家");
    }

    private static IReadOnlyList<ChatThreadEdit> TimeChanges(ConversationSession chat,string id,string before,
        string after,string source,string note,int? until)
    {
        var output=new List<ChatThreadEdit>();
        var from=Minutes(before);
        var to=Minutes(after);
        var eventName=SubjectOf(source);
        var identity=EventName(source);
        var sourceFacts=ChatFacts.Read(source);
        var userRows=chat.Transcript.Take(until??chat.Transcript.Count)
            .Where(t=>TranscriptPresentationPolicy.CanEdit(t.Label)
                && (Lead.IsMatch(t.Text) || Cancelled(t.Text)))
            .Select(t=>Prompt(chat,t.TurnId)).Append(note)
            .SelectMany(v=>Regex.Split(v,@"[\n\r。；;]"))
            .Where(v=>v.Length>0 && (Lead.IsMatch(v)||Cancelled(v)) && TimingEvidence(source,identity,v)).ToList();
        var order=userRows.LastOrDefault();
        var disabled=order is not null && Cancelled(order);
        var explicitLead=order is null || disabled ? 0 : Interval(order);
        if (Has(note,"不动提醒","提醒不动","取消提醒","保留原提醒")) disabled=true;
        foreach (var (index,turn) in Replies(chat,id,until))
        {
            if (!Clock.IsMatch(turn.Text)) continue;
            var ask=Prompt(chat,turn.TurnId);
            if (FixedContext.IsMatch(ask) && !Has(ask,"地点不变","地址不变","会场不变")) continue;
            if (Has(ask,"？","?","如果","比如","假如","假设","原话","旧稿","举例","要不要","是否")) continue;
            foreach (Match clock in Clock.Matches(turn.Text))
            {
                if (Protected(turn.Text,clock.Index)) continue;
                var row=Sentence(turn.Text,clock.Index).Text;
                var context=row+" "+ask;
                if (sourceFacts.ContainsKey("room") && ChatFacts.Disagree(sourceFacts,ChatFacts.Read(context),"room")) continue;
                // Strip the exact preparation only for the identity check. Keep the
                // day, room, event and project from both messages as constraints.
                var action=MatchingPreparation(ask,row);
                var eventRow=action is null ? row : row.Replace(action,"",StringComparison.Ordinal);
                var eventAsk=action is null ? ask : ask.Replace(action,"",StringComparison.Ordinal);
                if (Incompatible(source,eventRow) || ((action is not null || SubjectOf(eventRow)=="") && Incompatible(source,eventAsk))
                    || (DayOf(row)=="" && DayOf(ask)!="" && DayOf(source)!="" && DayOf(ask)!=DayOf(source))) continue;
                var eventContext=eventRow+" "+eventAsk;
                var sameName=MatchesName(identity,eventContext);
                var theirs=EventName(eventRow);
                if (identity.Length>=2 && theirs.Length>=2 && !sameName
                    && !MatchesName(theirs,source) && !SameSubject(identity,theirs)
                    && SubjectOf(theirs)!="" && SubjectOf(identity)=="") continue;
                if (identity.Length>=2 && theirs.Length>=2 && SubjectOf(identity)=="" && SubjectOf(theirs)==""
                    && !sameName && !MatchesName(theirs,source) && !Has(theirs,"这次","这场","上面","本次")) continue;
                var named=sameName || SameSubject(eventName,SubjectOf(eventContext));
                var sameDay=DayOf(source)!="" && DayOf(source)==DayOf(context);
                var sameProject=ProjectOf(source)!="" && ProjectOf(source)==ProjectOf(context);
                var reminder=ReminderAt(turn.Text,clock.Index,ask);
                // The same day and the same offset are not proof of identity
                // when a different event is named only in the question.
                if (reminder && !sameName && !sameProject && Lead.IsMatch(ask)
                    && !TimingEvidence(source,identity,ask)) continue;
                if (!named && !sameProject && !(sameDay && reminder) && !(reminder && Lead.IsMatch(ask)
                    && Has(ask,"这次","上面","这场","这件","这个"))) continue;
                var value=Minutes(clock.Value);
                if (!reminder && value==from && (named || sameProject))
                {
                    output.Add(new(turn.TurnId!,index,turn.Text,new(clock.Index,clock.Value,after,
                        "同一事项再次写到了原时间，请核对。","suggestion")));
                    continue;
                }
                if (!reminder || disabled || Cancelled(context) || Clock.Count(row)>1 || value>=from) continue;
                var local=Interval(row+" "+ask);
                if (local<0 || explicitLead<0 || (local>0 && explicitLead>0 && local!=explicitLead)) continue;
                int lead=local>0 ? local : explicitLead;
                var inferred=lead==0;
                if (inferred)
                {
                    if (!named && !sameProject || from-value is <=0 or >120) continue;
                    lead=from-value;
                }
                if (from-lead!=value || to<lead) continue;
                var target=TimeOnly.FromTimeSpan(TimeSpan.FromMinutes(to-lead)).ToString("HH:mm",CultureInfo.InvariantCulture);
                var why=inferred ? $"按原来相差 {lead} 分钟推算，提前量未经确认。" : $"原提醒和提前 {lead} 分钟相符。";
                output.Add(new(turn.TurnId!,index,turn.Text,new(clock.Index,clock.Value,target,why,
                    inferred ? "suggestion" : "linked")));
            }
        }
        return output;
    }

    private static int Interval(string s)
    {
        var amounts=Lead.Matches(s).Select(m=>int.Parse(m.Groups["n"].Value)
            * (m.Groups["unit"].Value=="小时" ? 60 : 1)).Distinct().ToArray();
        return amounts.Length switch { 0=>0,1=>amounts[0],_=>-1 };
    }

    private static readonly Regex Expense = new(@"折扣|折后|另计|优惠|另加|附加费|另收|运费|税率|减免|赠送|已签|上次报价|历史|预估|另算|满减",
        RegexOptions.NonBacktracking);
    private static IReadOnlyList<ChatThreadEdit> PriceChanges(ConversationSession chat,string id,Group before,
        Group after,string line,string ask,int? until)
    {
        if (Quantity.Count(line)!=1 || Expense.IsMatch(line+" "+ask)) return [];
        var source=line+" "+ask;
        var item=Regex.Replace(line[..Quantity.Match(line).Index],@"(?:^.*?项目|数量|购买|采购|报价|订单|[：:\s，,])","").Trim();
        var project=ProjectOf(source);
        if (item.Length<2 && project.Length==0) return [];
        var found=new List<ChatThreadEdit>();
        foreach (var (index,turn) in Replies(chat,id,until))
        {
            if (!Total.IsMatch(turn.Text)) continue;
            var prompt=Prompt(chat,turn.TurnId);
            if (FixedContext.IsMatch(prompt) || Expense.IsMatch(prompt)) continue;
            foreach (Match total in Total.Matches(turn.Text))
            {
                var amount=total.Groups["amount"];
                var row=Line(turn.Text,total.Index).Text;
                if (Protected(turn.Text,amount.Index) || Expense.IsMatch(row) || Total.Count(row)!=1) continue;
                var target=row+" "+prompt;
                if (Incompatible(source,target) || (item.Length>=2 && !target.Contains(item))
                    || (project.Length>0 && !target.Contains(project))) continue;
                var units=Price.Matches(source+" "+target).Select(p=>p.Groups["amount"].Value).Distinct().ToList();
                if (units.Count!=1 || !decimal.TryParse(units[0],NumberStyles.Number,CultureInfo.InvariantCulture,out var price)
                    || price is <=0 or >1_000_000_000_000m || !decimal.TryParse(amount.Value,NumberStyles.Number,CultureInfo.InvariantCulture,out var value)
                    || price*decimal.Parse(before.Value)!=value) continue;
                var product=price*decimal.Parse(after.Value);
                var digits=amount.Value.Contains('.') ? amount.Value.Split('.')[1].Length : 0;
                if (decimal.Round(product,digits)!=product) digits=2;
                var next=product.ToString((amount.Value.Contains(',') ? "N" : "F")+digits,CultureInfo.InvariantCulture);
                found.Add(new(turn.TurnId!,index,turn.Text,new(amount.Index,amount.Value,next,
                    $"原小计相符。{after.Value} × {units[0]} = {next}，单价不变。","linked")));
                foreach (Match q in Quantity.Matches(row))
                {
                    var part=q.Groups["amount"];
                    var at=Line(turn.Text,total.Index).Start+part.Index;
                    if (part.Value==before.Value && !Protected(turn.Text,at))
                        found.Add(new(turn.TurnId!,index,turn.Text,new(at,part.Value,after.Value,"同一项的原数量。","suggestion")));
                }
            }
        }
        return found;
    }

    // A later correction typed in the composer may refer to an earlier draft.
    // Only propose an edit when its source is unambiguous. The chip never writes.
    public static IReadOnlyList<ChatThreadEdit> Latest(ConversationSession chat)
    {
        var end=chat.Transcript.FindLastIndex(m=>TranscriptPresentationPolicy.CanEdit(m.Label));
        if (end<1 || chat.Transcript[end].TurnId is not {Length:>0} userId || chat.ReviewedCorrection==userId) return [];
        var message=Prompt(chat,userId);
        if (message.Length>1600 || !Correction.IsMatch(message) || Has(message,"？","?","如果","假如","原话","举例","例如","是否","考虑","打算")) return [];
        var correction=Correction.Match(message);
        var prefix=message[..correction.Index].Split(['。','；',';','\n','，',','])[^1].Trim();
        if (Has(prefix,"不要","不用","不改","暂不","别","先不","没","请勿","不是要","不必","不再","不许","无需","不")) return [];
        var rest=message[(correction.Index+correction.Length)..].Split(['。','；',';','\n','，',','])[0];
        var time=Clock.Match(rest);
        var quantity=Quantity.Match(rest);
        if (time.Success==quantity.Success || (time.Success ? Clock.Count(rest)>1 : Quantity.Count(rest)>1)) return [];
        var next=time.Success ? time.Value : quantity.Groups["amount"].Value;
        var old=time.Success ? Clock.Match(prefix).Value : Quantity.Match(prefix).Groups["amount"].Value;
        var subject=SubjectOf(prefix);
        var matches=new List<ChatThreadEdit>();
        var targetItem=Identity(prefix);
        var hasConcreteName=targetItem.Length>=2 && targetItem!=subject && targetItem!="开会";
        var changedClause=prefix+rest;
        foreach (var (index,turn) in Replies(chat,null,end))
        {
            var prompt=Prompt(chat,turn.TurnId);
            if (Has(prompt,"原话","历史","旧稿","举例","假设","另一项","别动","不许改")) continue;
            foreach (Match m in (time.Success ? Clock : Quantity).Matches(turn.Text))
            {
                var value=time.Success ? (Group)m : m.Groups["amount"];
                var line=Sentence(turn.Text,value.Index).Text;
                if (Protected(turn.Text,value.Index) || FixedContext.IsMatch(line) || Incompatible(changedClause,line)
                    || (old!="" && value.Value!=old) || value.Value==next || (time.Success && ReminderAt(turn.Text,value.Index,prompt))) continue;
                if (hasConcreteName && !MatchesName(targetItem,line+" "+prompt)) continue;
                if (time.Success && subject!="" && !SameSubject(subject,SubjectOf(line+" "+prompt))) continue;
                if (quantity.Success && (targetItem.Length<2 || !MatchesName(targetItem,line+" "+prompt))) continue;
                matches.Add(new(turn.TurnId!,index,turn.Text,new(value.Index,value.Value,next,
                    "依据你后来的更正，核对当时的回答。","suggestion")));
            }
        }
        if (matches.Count==0 || matches.Select(m=>m.Change.Before).Distinct().Count()>1) return [];
        if (matches.Count>1)
        {
            // An old amount is not an identifier. Require a unique subject
            // when the same value occurs in more than one event or order.
            var names=matches.Select(candidate=>
            {
                var (start,line)=Sentence(candidate.Original,candidate.Change.Start);
                var head=line[..(candidate.Change.Start-start)];
                return (DayOf(head),Identity(head),ProjectOf(head));
            }).Distinct().ToArray();
            if (names.Length!=1 || names[0]==("","","")) return [];
        }
        if (targetItem.Length>0)
        {
            var last=matches.Max(m=>m.Row);
            for (int i=last+1;i<end;i++)
            {
                var row=chat.Transcript[i];
                if (!TranscriptPresentationPolicy.CanEdit(row.Label) && !TranscriptPresentationPolicy.IsAssistant(row.Label)) continue;
                if (MatchesName(targetItem,row.Text) && !Incompatible(changedClause,row.Text)
                    && Regex.IsMatch(row.Text,@"待定|未定|没定|没确定|未确定|不确定|待确认|尚未确认|没有单价|单价未知|已取消|等回复|另算|另报|另计|作废"))
                    return [];
            }
        }
        var anchor=matches[0];
        var changed=ChatThreadEdit.Apply(anchor.Original,[anchor.Change]);
        var local=Analyze(anchor.Original,changed,Prompt(chat,anchor.TurnId),message,
            EarlierQuestions(chat,anchor.TurnId));
        var sameReply=new List<ChatThreadEdit>();
        int shift=changed.Length-anchor.Original.Length;
        foreach (var item in local.Changes.Where(c=>c.CanApply))
        {
            // Analyze addresses the edited draft, the batch addresses the old reply.
            var offset=item.Start>anchor.Change.Start ? item.Start-shift : item.Start;
            if (offset<0 || offset+item.Before.Length>anchor.Original.Length
                || !anchor.Original.AsSpan(offset,item.Before.Length).SequenceEqual(item.Before)) continue;
            sameReply.Add(anchor with {Change=item with {Start=offset}});
        }
        var links=ForEdit(chat,anchor.TurnId,anchor.Original,changed,message,end);
        return [anchor,..sameReply,..links.OrderBy(c=>c.Row).ThenBy(c=>c.Change.Start)];
    }
}

public sealed partial class ConversationSessionWorkspace
{
    private List<(string Id,string Before,string After,string[] Reasons)> PrepareThreadEdits(ConversationSession session,
        IReadOnlyList<ChatThreadEdit> selected,string? except=null)
    {
        if (!_sessions.Contains(session)) throw new InvalidOperationException("该会话已不在列表中。");
        var result=new List<(string,string,string,string[])>();
        foreach (var group in selected.GroupBy(c=>c.TurnId))
        {
            var original=group.First().Original;
            if (group.Key==except || group.Any(c=>c.Original!=original) || Locate(session,group.Key,original).History<0)
                throw new InvalidOperationException("关联回答已变化，请重新核对。");
            var changes=group.Select(c=>c.Change).ToArray();
            var after=ChatThreadEdit.Apply(original,changes);
            if (after==original || string.IsNullOrWhiteSpace(after)) throw new InvalidOperationException("没有可应用的改动。");
            result.Add((group.Key,original,after,changes.Select(c=>$"{c.Before} → {c.After}  {c.Reason}").ToArray()));
        }
        return result;
    }

    public IReadOnlyList<ChatRevision> ApplyThreadEdits(ConversationSession session,IReadOnlyList<ChatThreadEdit> selected)
    {
        var prepared=PrepareThreadEdits(session,selected);
        return prepared.Select(edit=>Revise(session,edit.Id,edit.Before,edit.After,"按后文核对关联回答",
            "once","","","",edit.Reasons)).ToArray();
    }

    public ChatRevision ReviseWithLinks(ConversationSession session,string id,string before,string after,string reason,
        string scope,string project,string trigger,string instruction,IReadOnlyList<string> accepted,
        IReadOnlyList<ChatThreadEdit> related)
    {
        var prepared=PrepareThreadEdits(session,related,id);
        var main=Revise(session,id,before,after,reason,scope,project,trigger,instruction,accepted);
        foreach (var edit in prepared)
            Revise(session,edit.Id,edit.Before,edit.After,"核对关联回答","once","","","",edit.Reasons);
        return main;
    }
}

