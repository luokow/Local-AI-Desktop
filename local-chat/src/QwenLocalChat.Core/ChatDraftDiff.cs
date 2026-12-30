using System.Globalization;
using System.Text;
using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

public sealed record ChatTextChange(int Start,string Before,string After)
{
    public string Context(string original)
    {
        var left=Start==0 ? 0 : original.LastIndexOfAny(['\r','\n'],Start-1)+1;
        var end=original.IndexOfAny(['\r','\n'],Start+Before.Length);
        var line=original[left..(end<0 ? original.Length : end)];
        return line.Length<=96 ? ConversationSession.ShortTitle(line,96) : Preview(line,Start-left);
    }

    // Keep the same amount of leading context as the related-edit view,
    // moving the cut back if it falls inside a displayed character.
    internal static string Preview(string line,int position)
    {
        var left=Math.Max(0,position-36);
        if (left>0)
        {
            var boundaries=StringInfo.ParseCombiningCharacters(line);
            int index=Array.BinarySearch(boundaries,left);
            if (index<0) left=boundaries[~index-1];
        }
        return ConversationSession.ShortTitle(line[left..],96);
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
        const int minRun=16,maxChanges=100;
        var remaining=1_500_000;
        var result=new List<ChatTextChange>();

        // Consider replacing, inserting and removing the same number of tokens
        // together. A short match on repeated text can otherwise split one edit.
        // At each distance keep the longest run, preferring equal offsets on ties.
        (int,int,int) NextRun(int left,int right)
        {
            int da=na-left-minRun,db=nb-right-minRun;
            if (da<0 || db<0) return (na,nb,0);
            int bestA=na,bestB=nb,longest=minRun-1;
            void Probe(int i,int j)
            {
                if (na-i<=longest || nb-j<=longest || remaining==0) return;
                // A better alignment must match beyond the entire previous run.
                if (longest>=minRun)
                {
                    remaining--;
                    if (!Same(i+longest,j+longest)) return;
                }
                int length=0;
                while (i+length<na && j+length<nb && remaining>0)
                {
                    remaining--;
                    if (!Same(i+length,j+length)) break;
                    length++;
                }
                if (length>longest) (bestA,bestB,longest)=(i,j,length);
            }
            // Probes and all gap matrices share one budget for the whole draft.
            for (int d=1;d<=Math.Max(da,db) && remaining>0;d++)
            {
                if (d<=db)
                    for (int i=Math.Min(d,da);i>=0 && remaining>0;i--) Probe(left+i,right+d);
                if (d<=da)
                    for (int j=Math.Min(d-1,db);j>=0 && remaining>0;j--) Probe(left+d,right+j);
                if (longest<minRun) continue;
                // If the edit ends in the same repeated word as the next
                // passage, also consider overlapping occurrences on either
                // side. Shift only when all matched text survives and extends.
                int x=bestA,y=bestB,span=longest;
                for (int k=1;k<span && remaining>0 && k<na-x-longest;k++) Probe(x+k,y);
                for (int k=1;k<span && remaining>0 && k<nb-y-longest;k++) Probe(x,y+k);
                if (remaining>0) return (bestA,bestB,longest);
            }
            return (na,nb,0);
        }

        bool AppendGap(int left,int right,int endA,int endB)
        {
            if (left==endA || right==endB)
            {
                result.Add(Make(left,right,endA,endB));
                return result.Count<=maxChanges;
            }
            var cells=(long)(endA-left)*(endB-right);
            if (cells>remaining) return false;
            remaining-=(int)cells;
            var matrix=new int[endA-left+1,endB-right+1];
            for (var i=endA-1;i>=left;i--)
                for (var j=endB-1;j>=right;j--)
                    matrix[i-left,j-right]=Same(i,j) ? 1+matrix[i-left+1,j-right+1]
                        : Math.Max(matrix[i-left+1,j-right],matrix[i-left,j-right+1]);
            int x=left,y=right;
            while (x<endA || y<endB)
            {
                if (x<endA && y<endB && Same(x,y)) { x++;y++;continue; }
                int startA=x,startB=y;
                do
                {
                    if (x==endA || y<endB && matrix[x-left,y-right+1]>matrix[x-left+1,y-right]) y++;
                    else x++;
                } while ((x<endA || y<endB) && !(x<endA && y<endB && Same(x,y)));
                result.Add(Make(startA,startB,x,y));
                if (result.Count>maxChanges) return false;
            }
            return true;
        }

        int fromA=first,fromB=first;
        while (fromA<na || fromB<nb)
        {
            var (endA,endB,length)=(long)(na-fromA)*(nb-fromB)<=remaining ? (na,nb,0) : NextRun(fromA,fromB);
            if (!AppendGap(fromA,fromB,endA,endB))
                return [Make(first,first,na,nb)];
            if (endA==na) break;
            fromA=endA+length;
            fromB=endB+length;
        }
        return result;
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
