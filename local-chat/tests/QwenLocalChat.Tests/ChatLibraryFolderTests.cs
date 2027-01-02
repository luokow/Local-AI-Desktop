using QwenLocalChat.Core;
using UglyToad.PdfPig.Content;
using UglyToad.PdfPig.Core;
using UglyToad.PdfPig.Fonts.Standard14Fonts;
using UglyToad.PdfPig.Writer;

namespace QwenLocalChat.Tests;

public static partial class ChatLibraryTests
{
    public static void Folder() => WithFolder(root =>
    {
        var folder = Directory.CreateDirectory(Path.Combine(root, "sources")).FullName;
        string Ending(string directory, string ending)
        {
            var path = Path.Combine(Directory.CreateDirectory(Path.Combine(folder,directory)).FullName,"结局.txt");
            File.WriteAllText(path, new string('x',13000)+"\n"+ending+"\n别带上这句");
            return path;
        }
        var path = Ending("甲","海上见面");
        var other = Ending("乙","山顶见面");
        File.WriteAllText(Path.Combine(folder,"跳过.ps1"), "不能带入");
        File.WriteAllText(Path.Combine(root,"外部.txt"),"外部见面");
        var library = new DocumentLibrary(root);
        var scan = library.Scan(folder);
        var hits = scan.Search("见面").ToArray();
        Require(hits.Length == 2 && scan.Items.Count == 2, "scope / lost tail");
        var a = hits.Single(m => m.Item.Path == path);
        var b = hits.Single(m => m.Item.Path == other);
        Require(a.Passage.Location == "L2" && a.Passage.Text == "海上见面" && b.Passage.Text == "山顶见面", "wrong occurrence");
        Require(a.Item.Id != b.Item.Id, "same-name identity");
        var saved = library.Edit(a.Item,a.Index,"码头见面");
        Require(saved.Current(a.Index).Text == "码头见面" && saved.Parts[a.Index].Text == "海上见面", "preserve extraction");
        var again = new DocumentLibrary(root);
        Require(again.LastSource == folder, "reopen");
        var current = again.Scan(folder);
        var hit = current.Search("码头").Single();
        Require(current.Search("山顶").Single().Item.Path == other && !current.Search("海上").Any(), "correction applied to wrong source");
        var clip = again.Attach(hit.Item,hit.Index,ChatAttachmentPolicy.SafeDefaults);
        var file = ChatAttachmentComposer.Load([clip],ChatAttachmentPolicy.SafeDefaults).Readable.Single();
        var input = new ChatTurnInput("结局？",[file]);
        var message = input.Build(out var map);
        Require(file.TextContent == "码头见面" && !message.Contains("别带上") && !message.Contains("山顶")
            && !message.Contains(folder) && !message.Contains("海上") && map!.Files.Single().Name.Contains("L2"), message);
        var sent = new ChatMessage("user",message){ TurnId="q", ApiScopeId="A", Sources=map };
        var answer = new ChatMessage("assistant","不能带走的回复"){ TurnId="q", ApiScopeId="A" };
        foreach (var scope in new[] {"A","B"})
        {
            var next = ChatApiHistory.Build([sent,answer],scope,"下一问",4);
            Require(next.Count == 1 && next[0].Content == "下一问","API inherited a local document");
        }
        var originalTime = File.GetLastWriteTimeUtc(path);
        File.WriteAllText(path,File.ReadAllText(path).Replace("海上","海边"));
        File.SetLastWriteTimeUtc(path,originalTime);
        ExpectBlocked(()=> again.Attach(hit.Item,hit.Index,ChatAttachmentPolicy.SafeDefaults));
        ExpectBlocked(()=> again.Edit(hit.Item,hit.Index,"不该保存"));
        var updated = again.Scan(folder);
        var fresh = updated.Search("海边").Single().Item;
        Require(fresh.Status == LibraryStatus.Updated && !updated.Search("码头").Any()
            && fresh.Previous.Any(edit => edit.Text == "码头见面"), "changed source must detach and retain edit");
        File.Move(path,Path.Combine(root,"moved.txt"));
        var missing = again.Scan(folder).Items.Single(x=>x.Path == path);
        Require(missing.Status == LibraryStatus.Missing && missing.Previous.Single().Text == "码头见面", "lost detached copy");
        Require(ChatTurnInput.Restore("",new ChatMessage("user",message){ Sources = map }).Files.Single().TextContent == "码头见面",
            "sent excerpt changed after source moved");
        Require(ChatAttachmentComposer.Load([clip],ChatAttachmentPolicy.SafeDefaults).Readable.Single().TextContent == "码头见面","draft must stay a snapshot");
        Require(new ChatTurnInput("2+3？",[]).Build(out var noFiles)=="2+3？" && noFiles is null,"ordinary short question");
        File.WriteAllText(clip,"被替换");
        Require(ChatAttachmentComposer.Load([clip],ChatAttachmentPolicy.SafeDefaults).Readable.Count==0,"tampered copy");
    });

    private static void ExpectBlocked(Action action)
    {
        try { action(); }
        catch (Exception ex) when (ex is IOException or InvalidDataException or InvalidOperationException) { return; }
        throw new InvalidOperationException("stale or invalid operation accepted");
    }

    public static void Guards() => WithFolder(root =>
    {
        var folder = Directory.CreateDirectory(Path.Combine(root,"allowed")).FullName;
        var library = new DocumentLibrary(root);
        var source = Path.Combine(folder,"text.md");
        const string original = "原稿\r\n\r\n  要带的句子 \r\n旁边的话\n";
        File.WriteAllText(source,original);
        var item = library.Scan(folder).Items.Single();
        var policy = ChatAttachmentPolicy.SafeDefaults;
        string Selected(string name) => ChatAttachmentComposer.Load([name], policy).Readable.Single().TextContent!;
        Require(Selected(library.Attach(item,null,policy)) == original, "full text changed blank lines or whitespace");
        Require(Selected(library.Attach(item,1,policy,"要带的句子")) == "要带的句子", "exact selection");
        ExpectBlocked(()=>library.Attach(item,1,policy,"旁边的话"));
        var marked = library.Edit(item,1,"换一个说法");
        Require(Selected(library.Attach(marked,null,policy))==original.Replace("  要带的句子 ","换一个说法"),"full text lost nearby content");
        ExpectBlocked(()=>library.Edit(item,1,"覆盖未读的手改"));
        ExpectBlocked(()=>library.Attach(item,1,policy));
        ExpectBlocked(()=>library.Scan("https://example.invalid/outside.md"));
        ExpectBlocked(()=>library.Scan(Path.Combine(root,"bad.ps1")));
        ExpectBlocked(()=>library.Scan(folder,expectedFolder:false));
        ExpectBlocked(()=>library.Scan(source,expectedFolder:true));
        var longText = Path.Combine(folder,"长稿.txt");
        var padded = new string('字',3000) + " \r\n\r\n尾声";
        File.WriteAllText(longText,padded);
        var longItem = library.Scan(longText).Items.Single();
        Console.WriteLine($"Padded line: {longItem.Status}, {padded.Length} chars, chunks {string.Join(", ",longItem.Parts.Select(p=>$"{p.Location} ({p.Text.Length})"))}");
        Require(Selected(library.Attach(longItem,null,policy))==padded,"a trailing space in a split line is not a blank page");
        ExpectBlocked(()=>library.Attach(longItem,null,policy with { MaxCharsPerFile=3000 }));
        var bad = Path.Combine(folder,"external.pptx");
        Package(bad,("ppt/presentation.xml",$"<p:presentation xmlns:p='{P}' xmlns:r='{R}'><p:sldIdLst><p:sldId r:id='x'/></p:sldIdLst></p:presentation>"),
            ("ppt/_rels/presentation.xml.rels",$"<Relationships xmlns='{Rel}'><Relationship Id='x' Type='{R}/slide' TargetMode='External' Target='https://example.invalid/fake.xml'/></Relationships>"));
        var entity = Path.Combine(folder,"entity.docx");
        Package(entity,("word/document.xml",$"<!DOCTYPE x [<!ENTITY a 'forbidden'>]><w:document xmlns:w='{W}'><w:body><w:p><w:r><w:t>&a;</w:t></w:r></w:p></w:body></w:document>"));
        var badLoad = ChatAttachmentComposer.Load([bad,entity],policy);
        Require(badLoad.Readable.Count==0 && badLoad.Errors.Count==2,"external or DTD interpreted");
        var scan = library.Scan(folder);
        Require(scan.Items.Count(f=>f.Status==LibraryStatus.Unreadable)==2 && scan.Search("换一个说法").Count()==1,"isolated failure");
        var external = Directory.CreateDirectory(Path.Combine(root,"not-selected")).FullName;
        File.WriteAllText(Path.Combine(external,"foreign.txt"),"never-import");
        var link = Path.Combine(folder,"redirect");
        try { Directory.CreateSymbolicLink(link,external); }
        catch (Exception e) when (e is UnauthorizedAccessException or IOException or PlatformNotSupportedException)
        {
            Console.WriteLine("SKIP unprivileged directory symlink unavailable");
            return;
        }
        try
        {
            Require(!library.Scan(folder).Search("never-import").Any(),"crossed link");
            ExpectBlocked(()=>library.Scan(link));
            ExpectBlocked(()=>LocalDocumentReader.Read(Path.Combine(link,"foreign.txt")));
        }
        finally { Directory.Delete(link); }
    });

    public static void Pages() => WithFolder(root =>
    {
        var path = Path.Combine(root,"pages.pdf");
        var pdf = new PdfDocumentBuilder();
        var font = pdf.AddStandard14Font(Standard14Font.Helvetica);
        pdf.AddPage(PageSize.A4).AddText("Repeated",12,new PdfPoint(30,720),font);
        pdf.AddPage(PageSize.A4);
        pdf.AddPage(PageSize.A4).AddText("Repeated",12,new PdfPoint(30,720),font);
        File.WriteAllBytes(path,pdf.Build());
        var library = new DocumentLibrary(root);
        var scan = library.Scan(path);
        Require(scan.Search("Repeated").Select(x=>x.Passage.Page).SequenceEqual(new int?[]{1,3}), "duplicates must not merge across pages");
        var item = scan.Items.Single();
        Require(item.Parts[1] is {Page:2,Text:""}, "missing scan placeholder");
        ExpectBlocked(()=> library.Attach(item,null,ChatAttachmentPolicy.SafeDefaults));
        var corrected = library.Edit(item,1,"test OCR",ocr:true);
        library.Edit(corrected,1,"手改页");
        var after = library.Scan(path).Items.Single();
        Require(after.Current(1).Text == "手改页" && after.Parts[1].Text=="test OCR", "lost correction on rebuild");
        var file = ChatAttachmentComposer.Load([library.Attach(after,null,ChatAttachmentPolicy.SafeDefaults)],ChatAttachmentPolicy.SafeDefaults)
            .Readable.Single();
        Require(file.TextContent!.Contains("P1") && file.TextContent.Contains("手改页") && file.TextContent.Contains("P3")
            && !file.TextContent.Contains("test OCR") && !file.Truncated,"full text");
        ExpectBlocked(()=>library.Attach(after,0,ChatAttachmentPolicy.SafeDefaults with { AllowText=false }));
        using var cancelled = new CancellationTokenSource();
        cancelled.Cancel();
        try { library.Scan(root,cancelled.Token); throw new InvalidOperationException("not cancelled"); }
        catch (OperationCanceledException) { }
        Require(library.LastSource==path, "cancel changed saved folder");
    });
}
