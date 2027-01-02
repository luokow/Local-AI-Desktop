using Markdig;
using Markdig.Syntax;
using System.Text;
using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

// These are offsets into the original decoded document. Markdown formatting is
// used only to locate headings, never to reconstruct or reflow the manuscript.
public sealed record ChapterImport(string Name,string Text)
{
    private static readonly Regex ChapterTitle = new(
        @"^第\s*(?<n>[0-9０-９]+|[零〇一二两三四五六七八九十百千]+)\s*[章回节卷](?:$|[\s：:、.．—\-（(]|[^。？！?!；;，,]+$)",
        RegexOptions.CultureInvariant | RegexOptions.NonBacktracking);
    private static readonly Regex EnglishTitle = new(@"^Chapter\s+(?<n>[0-9]+)\b",
        RegexOptions.CultureInvariant | RegexOptions.IgnoreCase);

    public static ChapterImport Read(string path)
    {
        if (Path.GetExtension(path).ToLowerInvariant() is not (".txt" or ".md" or ".markdown"))
            throw new InvalidDataException("请选择 TXT 或 Markdown。 / Choose TXT or Markdown.");
        using var file=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read);
        if (file.Length>ChatAttachmentPolicy.MaximumMaxBytesPerFile)
            throw new InvalidDataException("超过 16 MiB，请分卷导入。 / Over 16 MiB. Import in parts.");
        var bytes=new byte[(int)file.Length];
        file.ReadExactly(bytes);
        string text;
        try { text=ChatAttachmentComposer.DecodeText(bytes); }
        catch (DecoderFallbackException)
        {
            throw new InvalidDataException("请另存为 UTF-8 或带 BOM 的 UTF-16。 / Save as UTF-8 or UTF-16 with BOM.");
        }
        if (string.IsNullOrWhiteSpace(text) || text.Contains('\0'))
            throw new InvalidDataException("没有可读正文。 / No readable text.");
        return new(Path.GetFileName(path),text);
    }

    public static Task ExportAsync(string path,string text,DateTime? pickerOpenedUtc = null)
    {
        if (pickerOpenedUtc == null && File.Exists(path))
            throw new InvalidOperationException("文件已存在，请另取文件名。 / File exists. Choose a new name.");
        return ConversationExport.SaveMarkdownAsync(path,text,allowOverwrite:false,pickerOpenedUtc:pickerOpenedUtc);
    }

    public IReadOnlyList<BookChapter> Split(bool byTitle=true)
    {
        var headings=new List<(int Offset,string Label,int? Number)>();
        if (byTitle)
        {
            var markdown=Path.GetExtension(Name).ToLowerInvariant() is ".md" or ".markdown";
            var document=markdown ? Markdown.Parse(Text) : null;
            var starts=document?.OfType<HeadingBlock>().Select(h=>h.Line).ToHashSet();
            var code=document?.OfType<CodeBlock>().ToArray() ?? [];
            int block=0, line=0;
            for (int offset=0;offset<Text.Length;line++)
            {
                var length=Text.AsSpan(offset).IndexOfAny('\r','\n');
                if (length<0) length=Text.Length-offset;
                var span=Text.AsSpan(offset,length).Trim();
                while (block<code.Length && code[block].Span.End<offset) block++;
                if (span.Length>0 && (block>=code.Length || code[block].Span.Start>=offset+length))
                {
                    var heading=starts?.Contains(line)==true;
                    var title=(heading ? span.TrimStart('#').Trim() : span).ToString();
                    var match=ChapterTitle.Match(title);
                    if (!match.Success) match=EnglishTitle.Match(title);
                    if (match.Success || heading)
                        headings.Add((offset,AnswerSource.Excerpt(title,100),Number(match.Groups["n"].Value)));
                }
                offset+=length;
                if (offset<Text.Length && Text[offset]=='\r') offset++;
                if (offset<Text.Length && Text[offset]=='\n') offset++;
            }
        }
        if (headings.Count==0) headings.Add((0,Name,1));
        else if (headings[0].Offset>0)
        {
            var first=headings[0];
            if (Text.AsSpan(0,first.Offset).IsWhiteSpace()) headings[0]=(0,first.Label,first.Number);
            else headings.Insert(0,(0,Name,0));
        }
        var result=new List<BookChapter>();
        var next=1;
        for (int i=0;i<headings.Count;i++)
        {
            var (start,title,number)=headings[i];
            var end=i+1<headings.Count ? headings[i+1].Offset : Text.Length;
            var chapter=number ?? next;
            result.Add(new(Guid.NewGuid().ToString("N"),chapter,title,Text[start..end],Name,start));
            next=chapter+1;
        }
        return result;
    }

    private static int? Number(string raw)
    {
        if (raw.Length==0 || raw.Length>9) return null;
        if (int.TryParse(raw.Normalize(NormalizationForm.FormKC),out var number)) return number;
        int total=0,pending=0;
        foreach (var c in raw.Replace('〇','零').Replace('两','二'))
        {
            var digit="零一二三四五六七八九".IndexOf(c);
            if (digit>=0) pending=pending*10+digit;
            else
            {
                total+=Math.Max(1,pending)*(c=='十' ? 10 : c=='百' ? 100 : 1000);
                pending=0;
            }
        }
        return total+pending;
    }
}

public sealed partial record BookChapter(string Id,int Number,string Title,string Text,string SourceName,int SourceStart)
{
    public bool Include { get; init; }
}

public sealed partial record CreativeWork
{
    public List<BookChapter> Chapters { get; init; }=[];

    public void Arrange(IReadOnlyList<string> order,IReadOnlyList<string> selected)
    {
        var byId=Chapters.ToDictionary(c=>c.Id);
        var chosen=selected.ToHashSet();
        if (order.Count!=Chapters.Count || order.Distinct().Count()!=Chapters.Count ||
            order.Any(id=>!byId.ContainsKey(id)) || chosen.Count!=selected.Count || chosen.Any(id=>!byId.ContainsKey(id)))
            throw new InvalidOperationException("章节已变化，请重新选择。 / Chapters changed. Select again.");
        var arranged=order.Select(id=>byId[id] with { Include=chosen.Contains(id) }).ToArray();
        Chapters.Clear();
        Chapters.AddRange(arranged);
    }

    public string Assemble(IEnumerable<string> selected)
    {
        var byId=Chapters.ToDictionary(c=>c.Id);
        var seen=new HashSet<string>();
        var output=new StringBuilder();
        foreach (var id in selected)
        {
            if (!seen.Add(id) || !byId.TryGetValue(id,out var chapter))
                throw new InvalidOperationException("章节已变化。 / Chapters changed.");
            // A last chapter without a trailing line break must not run into
            // another heading when it is moved into the middle of the book.
            if (output.Length>0 && output[^1] is not ('\r' or '\n') && chapter.Text[0] is not ('\r' or '\n'))
                output.AppendLine();
            output.Append(chapter.Text);
        }
        if (output.Length==0) throw new InvalidOperationException("请选择章节。 / Select chapters.");
        return output.ToString();
    }
}
