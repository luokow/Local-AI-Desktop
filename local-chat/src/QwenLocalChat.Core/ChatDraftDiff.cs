using System.Globalization;
using System.Text;
using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

public sealed record ChatTextChange(int Start,string Before,string After)
{
    public string Context(string original)
    {
        var left=original.LastIndexOfAny(['\r','\n'],Math.Max(0,Start-1))+1;
        var end=original.IndexOfAny(['\r','\n'],Start+Before.Length);
        var line=original[left..(end<0 ? original.Length : end)];
        return ConversationSession.ShortTitle(line,96);
    }
}

/// <summary>Keep clocks, quantities, grapheme clusters and CRLF indivisible.
/// Each selected hunk addresses the unchanged original, never a rendered view.</summary>
public static class ChatDraftDiff
{
    private static readonly Regex Blocks=new(@"\G(?:\d+(?:[.,:：/-]\d+)*|[A-Za-z]+(?:'[A-Za-z]+)*)",
        RegexOptions.CultureInvariant,TimeSpan.FromMilliseconds(200));

    private static List<int> Tokens(string text)
    {
        var boundaries=new List<int>();
        for (var i=0;i<text.Length;)
        {
            boundaries.Add(i);
            if (char.IsAsciiLetterOrDigit(text[i]) && Blocks.Match(text,i) is {Success:true} m
                && (i+m.Length==text.Length || char.GetUnicodeCategory(text[i+m.Length]) is not (UnicodeCategory.NonSpacingMark or UnicodeCategory.EnclosingMark or UnicodeCategory.SpacingCombiningMark)))
                i+=m.Length;
            else i+=StringInfo.GetNextTextElementLength(text.AsSpan(i));
        }
        boundaries.Add(text.Length);
        return boundaries;
    }

    public static IReadOnlyList<ChatTextChange> Between(string before,string after)
    {
        if (before==after) return [];
        var a=Tokens(before);
        var b=Tokens(after);
        bool Same(int i,int j)=>before.AsSpan(a[i],a[i+1]-a[i]).SequenceEqual(after.AsSpan(b[j],b[j+1]-b[j]));
        int first=0,na=a.Count-1,nb=b.Count-1;
        while (first<na && first<nb && Same(first,first)) first++;
        while (na>first && nb>first && Same(na-1,nb-1)) { na--; nb--; }
        ChatTextChange Make(int i,int j,int u,int v)=>new(a[i],before[a[i]..a[u]],after[b[j]..b[v]]);
        // Bound memory for long rewrites. A single contiguous change still
        // preserves the exact unedited prefix and suffix and can be declined.
        if (na==first || nb==first || (long)(na-first)*(nb-first)>1_500_000)
            return [Make(first,first,na,nb)];
        var matrix=new int[na-first+1,nb-first+1];
        for (var i=na-1;i>=first;i--)
            for (var j=nb-1;j>=first;j--)
                matrix[i-first,j-first]=Same(i,j) ? 1+matrix[i-first+1,j-first+1]
                    : Math.Max(matrix[i-first+1,j-first],matrix[i-first,j-first+1]);
        var result=new List<ChatTextChange>();
        int x=first,y=first;
        while (x<na || y<nb)
        {
            if (x<na && y<nb && Same(x,y)) { x++;y++;continue; }
            int left=x,right=y;
            do
            {
                if (x==na || y<nb && matrix[x-first,y-first+1]>matrix[x-first+1,y-first]) y++;
                else x++;
            } while ((x<na || y<nb) && !(x<na && y<nb && Same(x,y)));
            result.Add(Make(left,right,x,y));
        }
        return result.Count>100 ? [Make(first,first,na,nb)] : result;
    }

    public static string Apply(string original,IEnumerable<ChatTextChange> chosen)
    {
        var output=new StringBuilder();
        int offset=0,last=-1;
        foreach (var h in chosen.OrderBy(c=>c.Start))
        {
            if (h.Start<offset || h.Start==last || h.Start>original.Length-h.Before.Length
                || !original.AsSpan(h.Start,h.Before.Length).SequenceEqual(h.Before))
                throw new InvalidOperationException("正在修改的段落已有变化，请重新预览。");
            output.Append(original,offset,h.Start-offset).Append(h.After);
            offset=h.Start+h.Before.Length;
            last=h.Start;
        }
        return output.Append(original,offset,original.Length-offset).ToString();
    }
}

