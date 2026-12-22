using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

public sealed record ChatSourceDifference(int Left, int Right, string[] Fields);

/// <summary>Suggest review only. An unchanged historical snapshot remains valid
/// even when the speaker later corrects a decision. Never substitute on read.</summary>
public static class ChatReferenceReview
{
    private static readonly Regex Updates = new(
        @"最终|最后|确认|改[到为成在期]|现[在定]|另定|更正|更新|调整|变更|推迟|提前到|延期|改一下|纠正|应为|说错|写错|以.+?为准|换[成到为]|取消|作废|撤回|不用了|不再|不是.{0,80}是|actually|revis(?:e|ed)|reschedul|changed? to|correct(?:ion|ed)|cancelled|instead|final(?:ly)?",
        RegexOptions.IgnoreCase | RegexOptions.NonBacktracking);
    private static readonly Regex Other = new(@"另[一有外]|无关|另一|顺便|题外|separate|unrelated",RegexOptions.IgnoreCase | RegexOptions.NonBacktracking);

    public static IReadOnlyList<ChatReference> Later(ChatReference quote, IEnumerable<ConversationSession> sessions)
    {
        if (quote.Purpose!="decision") return [];
        var source=sessions.FirstOrDefault(s=>s.Id==quote.SessionId);
        if (source is null || quote.Resolve([source]) is not { } resolved) return [];
        var index=source.Transcript.FindIndex(t=>ReferenceEquals(t,resolved));
        if (index<0) return [];
        var output=new List<ChatReference>();
        var original=ChatFacts.Read(quote.Excerpt);
        for(var i=source.Transcript.Count-1;i>index;i--)
        {
            var t=source.Transcript[i];
            if(!TranscriptPresentationPolicy.CanEdit(t.Label) || string.IsNullOrWhiteSpace(t.Text)
                || t.Text.Trim()==quote.Excerpt.Trim() || !Updates.IsMatch(t.Text)) continue;
            // A different activity explicitly introduced alongside the old one
            // should not create work. A reschedule can change the weekday itself.
            var facts=ChatFacts.Read(t.Text);
            if(Other.IsMatch(t.Text) && !t.Text.Contains("更正") && !t.Text.Contains("改到")
                && (ChatFacts.Disagree(original,facts,"day") || t.Text.StartsWith("另一个") || t.Text.StartsWith("另一场"))) continue;
            var keeps=Regex.IsMatch(t.Text,"不变|照旧|保持原样|按原|仍按|原样保留|照原|其余不动|其他不改|只改|只调整|同前|unchanged|as before",
                RegexOptions.IgnoreCase) && !Regex.IsMatch(t.Text,"全部作废|前案作废|全盘撤销|取消全部|推倒重来");
            output.Add(ChatReference.From(source,i,t.Text,"decision") with
            {
                MatchedQuery=quote.MatchedQuery,
                Retained=keeps ? (quote.Retained ?? quote) with {Additional=null,Retained=null} : null
            });
        }
        return output;
    }

    public static IReadOnlyList<ChatSourceDifference> Conflicts(IReadOnlyList<ChatReference> selected)
    {
        var sets=selected.Select(x=>x.Purpose is "decision" or "raw" ? ChatFactReview.EffectiveFields(x) : null).ToArray();
        var differences=new List<ChatSourceDifference>();
        for(int i=0;i<sets.Length;i++)
        {
            if(sets[i] is not { } a) continue;
            for(int j=i+1;j<sets.Length;j++)
            {
                if(sets[j] is not { } b) continue;
                var fields=a.Keys.Where(key=>ChatFacts.Disagree(a,b,key)).ToArray();
                if(fields.Length>0) differences.Add(new(i,j,fields));
            }
        }
        return differences;
    }
}

/// <summary>Comparable literals, not a claim that two events are the same.
/// Keep the original text available to the user for all decisions.</summary>
public static class ChatFacts
{
    private static readonly Regex Markers = new(
        @"(?<date>(?:\d{4}年)?\d{1,2}月\d{1,2}[日号]|\d{4}-\d{1,2}-\d{1,2})"
        + @"|(?<day>(?:周|星期|礼拜)[一二三四五六日天])"
        + @"|(?<time>(?:[01]?\d|2[0-3])[:：][0-5]\d|(?:(?:上午|下午|晚上|中午|早上)[ \t]*)?[零一二三四五六七八九十两\d]{1,3}[ \t]*点(?:半|[零一二三四五六七八九十\d]{1,3}分)?)"
        + @"|(?<room>[A-Za-z]?\d{2,5}\s*(?:号?会议室|室|房间|教室)|[A-Z]\d{2,4})"
        + @"|(?<money>[¥￥$]\s*[\d,]+(?:\.\d+)?\s*元?|[\d,]+(?:\.\d+)?\s*(?:万元|元|美元))"
        + @"|(?<amount>\d+(?:\.\d+)?\s*(?:台|件|只|个|组|盒|套|份|吨|箱|瓶|袋|支|张|册|包|毫米|厘米|千米|平方米|米|千克|公斤|毫克|克|毫升|升|小时|分钟|kg|mg|mm|cm|mL|ml|kW|W|%|％))"
        + @"|(?<place>(?:北|东|西|南|主)楼|[\u4e00-\u9fff]{2,5}校区)",
        RegexOptions.NonBacktracking);
    public static Dictionary<string,HashSet<string>> Read(string text) => Read(text,false);

    private static readonly Regex RecordPrefix = new(
        @"(?:编号|序号|单号|票号|工单|记录|档案|批次|订单|卡片|卡|单据|条目|版本|第)\s*[#：:]?\s*$",
        RegexOptions.NonBacktracking);
    private static readonly Regex OnlyAction = new(
        @"^\s*(?:改了|改动|修改|更改|调整|换了|替换|变更|更新|补了|增加|删了|删除|保留|涉及|需要|允许|用于|包含|显示|标记|改[为成到]|换[为成到])",
        RegexOptions.NonBacktracking);

    internal static string Comparable(string key,string literal)
    {
        var value=literal.Replace(" ","").Replace("：",":").Replace(",","").Replace("￥","").Replace("¥","")
            .Replace("星期","周").Replace("礼拜","周").Replace("周天","周日").Replace("会议室","室").Replace("号室","室");
        return key=="time" && value.StartsWith('0') && value.Contains(':') ? value[1..] : value;
    }

    internal static Dictionary<string,HashSet<string>> Read(string text,bool preserveSpelling)
    {
        var result=new Dictionary<string,HashSet<string>>();
        foreach (Match m in Markers.Matches(text))
        {
            var key=Markers.GetGroupNames().First(k=>k!="0" && m.Groups[k].Success);
            // A bare record number before 只改了 is not a count. Match both
            // sides without consuming a following noun, unit or numeric field.
            if (key=="amount" && m.Value.EndsWith('只') && OnlyAction.IsMatch(text.AsSpan(m.Index + m.Length))
                && RecordPrefix.IsMatch(text.AsSpan(Math.Max(0,m.Index - 16), Math.Min(16,m.Index)))) continue;
            var value=preserveSpelling ? m.Value : Comparable(key,m.Value);
            if (!result.TryGetValue(key,out var values)) result[key]=values=new(StringComparer.Ordinal);
            values.Add(value);
        }
        return result;
    }

    internal static bool Disagree(Dictionary<string,HashSet<string>> a,Dictionary<string,HashSet<string>> b,string key)
        => a.TryGetValue(key,out var x) && b.TryGetValue(key,out var y) && !x.SetEquals(y);
}
