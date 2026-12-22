using System.Globalization;
using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

public sealed record ChatFactDifference(string Kind,string Expected,string Found)
{
    public string Heading => Kind switch
    {
        "day" or "date"=>"日期","time"=>"时间","room" or "place"=>"地点","money"=>"金额",
        "amount"=>"数量或计量单位","person"=>"人名","organization"=>"单位","quote"=>"原话",_=>"内容"
    };
    public string Notice => $"{Heading}需核对，依据为「{Expected}」，正文为「{Found}」";
}

/// <summary>Local comparison of explicit fields. Never silently overwrite a
/// quotation or guess which person or assignment the author meant.</summary>
public static class ChatFactReview
{
    private static readonly Regex Person = new(
        @"(?:联系人|收件人|负责人|经办人|主讲人|对接人|签字人|姓名|发言人|主持人|报告人|收货人)\s*[：:为是]?\s*(?<v>[\p{IsCJKUnifiedIdeographs}·]{2,5}|[a-zA-Z][a-zA-Z. -]{1,40})",
        RegexOptions.NonBacktracking);
    private static readonly Regex Honorific = new(
        @"(?:^|[\s，,。；;：:、]|请|找|由|向|给|与|致|和|问|让|约|见|叫|交给|通知|联系)(?<v>[\u4e00-\u9fff]{1,3}?(?:老师|先生|教授|女士|主任|经理|博士|医生|总监|工长))",
        RegexOptions.NonBacktracking);
    private static readonly Regex Organization = new(
        @"(?:收件单位|发票抬头|单位|部门|客户名称|机构|公司名称|所属机构|甲方|乙方|收货单位)\s*[：:为是]\s*(?<v>[\u4e00-\u9fff\w（）()·.\-]{2,64})",
        RegexOptions.NonBacktracking);
    private static readonly Regex Quotes = new(
        """[“「『"](?<v>[^”」』"\n\r]{1,600})[”」』"]""",RegexOptions.CultureInvariant,TimeSpan.FromMilliseconds(500));
    private static readonly Regex ClockText = new(
        @"(?<p>上午|下午|晚上|中午|早上)?(?<h>[零〇一二三四五六七八九十两\d]{1,3})点(?:(?<half>半)|(?<m>[零〇一二三四五六七八九十\d]{1,3})分)?",
        RegexOptions.NonBacktracking);
    private static readonly Regex Change = new(@"改为|改到|改成|调整[为到至]|更正[为是]|现为|现定|最后定在|换成",
        RegexOptions.NonBacktracking);

    private static int Number(string s)
    {
        if (int.TryParse(s,out var number)) return number;
        if (s.Length==0) return 0;
        int Digit(char d)=>d is '〇' or '零' ? 0 : d=='两' ? 2 : "零一二三四五六七八九".IndexOf(d);
        var ten=s.IndexOf('十');
        if (ten<0) return Digit(s[^1]);
        return (ten==0 ? 10 : Digit(s[0])*10) + (ten==s.Length-1 ? 0 : Digit(s[^1]));
    }

    private static string Normal(string key,string s)
    {
        if (key is "person" or "organization" or "quote") return s;
        s=ChatFacts.Comparable(key,s);
        if (key=="time" && ClockText.Match(s) is {Success:true} m)
        {
            int h=Number(m.Groups["h"].Value);
            if (m.Groups["p"].Value is "下午" or "晚上" or "中午" && h<12) h+=12;
            var minute=m.Groups["half"].Success ? 30 : Number(m.Groups["m"].Value);
            if (h<24 && minute<60) return $"{h}:{minute:00}";
        }
        if (key=="money")
        {
            var currency=s.StartsWith('$') || s.EndsWith("美元") ? "美元" : "元";
            if (decimal.TryParse(s.TrimStart('$').TrimEnd('美','万','元'),NumberStyles.Number,CultureInfo.InvariantCulture,out var v)
                && v is >=0 and <1_000_000_000_000_000m)
                return (v*(s.EndsWith("万元") ? 10000 : 1)).ToString("G29",CultureInfo.InvariantCulture)+currency;
        }
        if (key=="amount") return s.Replace("千克","kg").Replace("公斤","kg").Replace("毫米","mm")
            .Replace("厘米","cm").Replace("毫升","mL").Replace("％","%");
        return s;
    }

    private static Dictionary<string,HashSet<string>> Fields(string text,bool basis)
    {
        var result=ChatFacts.Read(text,true);
        void Add(string key,Regex pattern)
        {
            foreach (Match m in pattern.Matches(text))
            {
                var v=m.Groups["v"].Value.Trim();
                if (v.Length==0) continue;
                if (!result.TryGetValue(key,out var values)) result[key]=values=[];
                values.Add(v);
            }
        }
        Add("person",Person); Add("person",Honorific); Add("organization",Organization); Add("quote",Quotes);
        // A replacement of one literal in a single clause retires only its own predecessor.
        if (basis)
        {
            foreach (var clause in text.Split(['。','；',';','\r','\n']))
            {
                var m=Change.Match(clause);
                if (!m.Success) continue;
                var previous=ChatFacts.Read(clause[..m.Index],true);
                var current=ChatFacts.Read(clause[(m.Index+m.Length)..],true);
                foreach (var (key,old) in previous)
                    if (old.Count==1 && current.TryGetValue(key,out var now) && now.Count==1 && !old.Overlaps(now)
                        && result.TryGetValue(key,out var all) && all.Count>1) all.ExceptWith(old);
            }
        }
        return result;
    }

    internal static Dictionary<string,HashSet<string>> EffectiveFields(ChatReference quote)
    {
        var fields=quote.Retained is null ? new Dictionary<string,HashSet<string>>() : Fields(quote.Retained.Excerpt,true);
        foreach (var (key,values) in Fields(quote.Excerpt,true)) fields[key]=values;
        return fields.ToDictionary(pair=>pair.Key,pair=>pair.Value.Select(v=>Normal(pair.Key,v)).ToHashSet());
    }

    public static IReadOnlyList<ChatFactDifference> Compare(string? source,string? draft,bool flagMissing=false)
    {
        if (string.IsNullOrWhiteSpace(source) || string.IsNullOrWhiteSpace(draft) || source==draft) return [];
        var expected=Fields(source,true);
        var written=Fields(draft,false);
        var issues=new List<ChatFactDifference>();
        foreach (var (key,values) in expected)
        {
            if (values.Count==0) continue;
            var actual=written.GetValueOrDefault(key) ?? [];
            var left=values.Where(v=>!actual.Any(a=>Normal(key,a)==Normal(key,v))
                && !(key is "person" or "organization" or "quote" && draft.Contains(v,StringComparison.Ordinal))).ToList();
            if (left.Count==0) continue;
            var right=actual.Where(v=>!values.Any(a=>Normal(key,a)==Normal(key,v))).ToList();
            if (right.Count==0 && !flagMissing) continue;
            issues.Add(new(key,string.Join("、",left.Take(4)),right.Count==0 ? "未找到" : string.Join("、",right.Take(4))));
        }
        return issues;
    }

    // Qualify only drafting/relaying requests. An ordinary question about a time,
    // a price, or the wording of a notice is not an instruction to reproduce it.
    internal static bool NeedsPrecision(string text)
    {
        if (text.Length > 16000 ||
            !Regex.IsMatch(text, @"代写|拟写|起草|改写|润色|草拟|转述|转告|告诉(?!我)|(?:请|帮我|麻烦|替我)(?:通知|回复|回信|发给)|写(?:个|份|条|一|封|通知|微信|短信|邮件)|(?:向|跟|给|对)[^。！？\r\n]{1,12}(?:说明|通知|说一下|说一声)") ||
            Regex.IsMatch(text, @"计算|提前多少|换算|推算|怎么写|如何写|举例|编造|假设|虚构|比如说|什么意思|不要写|不用写|不要回复|不用回复|改成约数|模糊处理|不写时间|去掉时间"))
            return false;
        var facts = ChatFacts.Read(text, true);
        return facts.ContainsKey("time") || facts.ContainsKey("money") ||
            (facts.ContainsKey("day") || facts.ContainsKey("date")) && Regex.IsMatch(text, "预计|已确认|确定|暂定|待定|约在|左右");
    }

    private static readonly Regex EstimateBefore = new(
        @"(?:大约|大概|约|预计|差不多|估计|暂定|大致|预估)(?:在|为|是|于|将于|到|到达|要|为期|\s)*(?:(?:本|这|下|上)?(?:周|星期|礼拜)[一二三四五六日天]|(?:今天|明天|后天)|(?:\d+月)?\d+[日号])?\s*$",
        RegexOptions.NonBacktracking);
    private static readonly Regex EstimateAfter = new(@"^\s*(?:左右|前后|上下|附近|许|多钟)", RegexOptions.NonBacktracking);

    private static bool? Approximate(string text, string value)
    {
        var at = text.IndexOf(value, StringComparison.Ordinal);
        if (at < 0 || at != text.LastIndexOf(value, StringComparison.Ordinal)) return null;
        return EstimateBefore.IsMatch(text.AsSpan(Math.Max(0, at - 26), Math.Min(26, at)))
            || EstimateAfter.IsMatch(text.AsSpan(at + value.Length));
    }

    // Only compare a single unambiguous value of the same kind. A different
    // value still goes through Compare and is never silently replaced.
    internal static string? PrecisionIssue(string source, string draft)
    {
        var basis = ChatFacts.Read(source, true);
        var actual = ChatFacts.Read(draft, true);
        foreach (var key in new[] { "time", "money", "date", "day" })
        {
            if (basis.GetValueOrDefault(key) is not { Count: 1 } before ||
                actual.GetValueOrDefault(key) is not { Count: 1 } after) continue;
            var from = before.Single();
            var to = after.Single();
            if (Normal(key, from) != Normal(key, to) ||
                Approximate(source, from) is not bool wasEstimate ||
                Approximate(draft, to) is not bool nowEstimate || wasEstimate == nowEstimate) continue;
            return wasEstimate ? $"请保留「{from}」原来的估计语气" : $"请按原文准确表述「{from}」，不要改为估计";
        }
        return null;
    }

    // null leaves the ordinary fact check alone. An empty result means the
    // translation kept every variable, even if Chinese word order differs.
    private static readonly Regex GameVariable = new(@"\\[A-Za-z]+\[\d+\]", RegexOptions.NonBacktracking);

    public static string[]? MissingGameVariables(string prompt, string answer)
    {
        if (!prompt.Contains('\\') || prompt.Contains("```")) return null;
        var start = Regex.Match(prompt, @"原文[：:]|[\r\n]|[：:]");
        if (!start.Success) return null;
        var request = prompt[..start.Index];
        var instruction = Quotes.Replace(request, "");
        if (!Regex.IsMatch(instruction, @"译成|译为|日译中|(?:^|请|帮我|[，。；\s])(?:翻译|汉化)(?!工具|软件|问题)") ||
            Regex.IsMatch(instruction, @"(?:不需要|无需|不要|别|不必|不用|不)(?:翻译|译成|译为|汉化)|如何|怎么|请解释|代码|示例|举例|[？?]") ||
            Regex.IsMatch(instruction, @"(?:去掉|删掉|删除|移除|忽略|不保留|替换).{0,6}(?:变量|控制符|控制码)"))
            return null;
        var source = prompt[(start.Index + start.Length)..];
        if (!GameVariable.IsMatch(source)) return null;
        var counts = GameVariable.Matches(answer).CountBy(m => m.Value).ToDictionary();
        var missing = new List<string>();
        foreach (Match token in GameVariable.Matches(source))
        {
            if (counts.GetValueOrDefault(token.Value) > 0) counts[token.Value]--;
            else missing.Add(token.Value);
        }
        return missing.ToArray();
    }

    public static bool IsWriting(string prompt) => prompt.Length<=16000 && Regex.IsMatch(prompt,
        "通知|文案|拟写|起草|改写|润色|成稿|誊写|草拟|转述|请写|写[个一封份条]|回信|回函|发给|原话|保留原文|会议纪要|写邮件|邀请函|报价单|送货单")
        && !Regex.IsMatch(prompt,"计算|提前多少|换算|推算|编程|代码|翻译|怎么写|举例|编造|假设|虚构|比如说");
}
