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

    public static bool IsWriting(string prompt) => prompt.Length<=16000 && Regex.IsMatch(prompt,
        "通知|文案|拟写|起草|改写|润色|成稿|誊写|草拟|转述|请写|写[个一封份条]|回信|回函|发给|原话|保留原文|会议纪要|写邮件|邀请函|报价单|送货单")
        && !Regex.IsMatch(prompt,"计算|提前多少|换算|推算|编程|代码|翻译|怎么写|举例|编造|假设|虚构|比如说");
}

