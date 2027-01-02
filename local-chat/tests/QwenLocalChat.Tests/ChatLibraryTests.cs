using System.IO.Compression;
using QwenLocalChat.Core;

namespace QwenLocalChat.Tests;

public static partial class ChatLibraryTests
{
    private static void Require(bool ok, string reason)
    {
        if (!ok) throw new InvalidOperationException(reason);
    }

    private static void WithFolder(Action<string> test)
    {
        var root = Directory.CreateTempSubdirectory("library-");
        try { test(root.FullName); }
        finally { root.Delete(true); }
    }

    private static void Package(string path, params (string Part, string Text)[] parts)
    {
        using var stream = File.Create(path);
        using var zip = new ZipArchive(stream, ZipArchiveMode.Create);
        foreach (var part in parts)
        {
            using var writer = new StreamWriter(zip.CreateEntry(part.Part).Open());
            writer.Write(part.Text);
        }
    }

    private const string W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
    private const string S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main";
    private const string P = "http://schemas.openxmlformats.org/presentationml/2006/main";
    private const string A = "http://schemas.openxmlformats.org/drawingml/2006/main";
    private const string R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
    private const string Rel = "http://schemas.openxmlformats.org/package/2006/relationships";

    public static void Office() => WithFolder(root =>
    {
        string Read(string file)
        {
            var load = ChatAttachmentComposer.Load([Path.Combine(root, file)], ChatAttachmentPolicy.SafeDefaults);
            Require(load.Readable.Count == 1, file + " missing: " + string.Join(", ", load.Errors));
            return load.Readable.Single().TextContent!;
        }
        Package(Path.Combine(root,"故事.docx"), ("word/document.xml",
            $"<w:document xmlns:w='{W}'><w:body><w:p><w:pPr><w:pStyle w:val='Heading1'/></w:pPr><w:r><w:t>尾声</w:t></w:r></w:p><w:p><w:r><w:t>海</w:t></w:r><w:r><w:t>风</w:t></w:r><w:del><w:r><w:delText>删掉</w:delText></w:r></w:del></w:p></w:body></w:document>"),
            ("word/embeddings/other.xml","<text>嵌入</text>"));
        var doc = Read("故事.docx");
        Require(doc.Contains("尾声") && doc.Contains("海风") && doc.Contains("¶2") && !doc.Contains("删掉") && !doc.Contains("嵌入"), doc);

        var library = new DocumentLibrary(root);
        var selected = library.Scan(Path.Combine(root,"故事.docx")).Search("海风").Single();
        var excerpt = library.Attach(selected.Item,selected.Index,ChatAttachmentPolicy.SafeDefaults);
        var wire = ChatAttachmentComposer.BuildModelMessage("问",ChatAttachmentComposer.Load([excerpt],ChatAttachmentPolicy.SafeDefaults).Readable);
        Require(wire.Contains("海风") && !wire.Contains("尾声"), "unselected chapter leaked through filename");
        Package(Path.Combine(root,"术语.xlsx"),
            ("xl/workbook.xml",$"<workbook xmlns='{S}' xmlns:r='{R}'><sheets><sheet name='海上' r:id='b'/><sheet name='岸上' r:id='a'/></sheets></workbook>"),
            ("xl/_rels/workbook.xml.rels",$"<Relationships xmlns='{Rel}'><Relationship Id='a' Type='{R}/worksheet' Target='/xl/worksheets/sheet1.xml'/><Relationship Id='b' Type='{R}/worksheet' Target='worksheets/sheet2.xml'/><Relationship Id='c' Type='{R}/sharedStrings' Target='sharedStrings.xml'/></Relationships>"),
            ("xl/sharedStrings.xml",$"<sst xmlns='{S}'><si><r><t>压</t></r><r><t>力</t></r></si></sst>"),
            ("xl/worksheets/sheet2.xml",$"<worksheet xmlns='{S}'><sheetData><row r='7'><c r='A7' t='s'><v>0</v></c><c r='D7'><f>EXTERNAL()</f><v>37</v></c></row></sheetData></worksheet>"),
            ("xl/worksheets/sheet1.xml",$"<worksheet xmlns='{S}'><sheetData><row r='3'><c r='B3' t='inlineStr'><is><t>压力</t></is></c><c r='C3'><v>82</v></c></row></sheetData></worksheet>"));
        var book = Read("术语.xlsx").ReplaceLineEndings("\n").Split('\n',StringSplitOptions.RemoveEmptyEntries);
        Require(book.Length == 2 && book[0].Contains("海上") && book[0].Contains("压力") && book[0].Contains("D7") && book[0].Contains("37")
            && book[1].Contains("岸上") && book[1].Contains("B3") && book[1].Contains("压力") && book[1].Contains("82")
            && !book[0].Contains("EXTERNAL"), string.Join("/", book));

        var matches = library.Scan(Path.Combine(root,"术语.xlsx")).Search("压力").ToArray();
        Require(matches.Length==2 && matches[0].Passage.Location=="海上 · R7" && matches[1].Passage.Location=="岸上 · R3",
            "loss of duplicate terms across worksheets");

        string Slide(string title) => $"<p:sld xmlns:p='{P}' xmlns:a='{A}'><p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>{title}</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>";
        Package(Path.Combine(root,"顺序.pptx"),
            ("ppt/presentation.xml",$"<p:presentation xmlns:p='{P}' xmlns:r='{R}'><p:sldIdLst><p:sldId r:id='b'/><p:sldId r:id='a'/></p:sldIdLst></p:presentation>"),
            ("ppt/_rels/presentation.xml.rels",$"<Relationships xmlns='{Rel}'><Relationship Id='a' Type='{R}/slide' Target='slides/slide1.xml'/><Relationship Id='b' Type='{R}/slide' Target='slides/slide2.xml'/></Relationships>"),
            ("ppt/slides/slide1.xml",Slide("第二张")),("ppt/slides/slide2.xml",Slide("第一张")));
        var deck = Read("顺序.pptx");
        Require(deck.Contains("第一张") && deck.IndexOf("第二张",StringComparison.Ordinal) > deck.IndexOf("第一张",StringComparison.Ordinal)
            && deck.Contains("P1") && deck.Contains("P2"),deck);
        CorrectedHeadings(root);
        SlideCoverage(root);
        WholeParagraph(root);
    });

    private static void CorrectedHeadings(string root)
    {
        var path = Path.Combine(root,"结局.docx");
        string Title(string text) => $"<w:p><w:pPr><w:pStyle w:val='Heading1'/></w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>";
        const string line = "<w:p><w:r><w:t>阿榆在渡口等。</w:t></w:r></w:p>";
        Package(path,("word/document.xml",
            $"<w:document xmlns:w='{W}'><w:body>{Title("试稿")}{line}{Title("木笛")}{line}</w:body></w:document>"));
        var original = File.ReadAllBytes(path);
        var library = new DocumentLibrary(root);
        var scan = library.Scan(path);
        var second = scan.Search("在渡口").Last();
        var changed = library.Edit(second.Item,second.Index,"阿榆在山谷等。");
        library.Edit(changed,2,"银笛");

        var reopened = new DocumentLibrary(root);
        var current = reopened.Scan(path);
        var item = current.Items.Single();
        var policy = ChatAttachmentPolicy.SafeDefaults;
        var all = ChatAttachmentComposer.Load([reopened.Attach(item,null,policy)],policy).Readable.Single();
        var message = new ChatTurnInput("核对结局",[all]).Build(out var map);
        var hits = current.Search("银笛").Select(h=>h.Index).ToArray();
        Console.WriteLine($"DOCX new hits [{string.Join(",",hits)}], old hits {current.Search("木笛").Count()}\n{message}");
        Require(!message.Contains("木笛") && message.Contains("银笛") && !all.Truncated
            && all.TextContent!.Contains("阿榆在山谷等。") && all.TextContent.Contains("阿榆在渡口等。")
            && map!.Files.Single().Length == all.TextContent.Length, "stale heading in corrected full text");
        Require(hits.SequenceEqual([2,3]) && !current.Search("木笛").Any() && current.Search("试稿").Count()==2,
            "title search lost the corrected chapter or affected a neighboring chapter");
        Require(item.Parts[2].Text=="木笛" && item.Parts[3].Text=="阿榆在渡口等。" && !item.Previous.Any()
            && File.ReadAllBytes(path).SequenceEqual(original), "changed extraction, source or correction identity");
        var clip = reopened.Attach(item,3,policy,"山谷");
        var excerpt = ChatAttachmentComposer.BuildModelMessage("只取地点",ChatAttachmentComposer.Load([clip],policy).Readable);
        Require(excerpt.Contains("山谷") && !excerpt.Contains("阿榆") && !excerpt.Contains("笛") && !excerpt.Contains("试稿"),
            "excerpt disclosed an unselected heading or passage");
    }

    private static void SlideCoverage(string root)
    {
        const string line = "<a:p><a:r><a:t>等我回来。</a:t></a:r></a:p>";
        const string empty = "<a:p><a:r><a:t>  </a:t></a:r></a:p>";
        string Slide(string body) => $"<p:sld xmlns:p='{P}' xmlns:a='{A}'><p:cSld><p:spTree><p:sp><p:txBody>{body}</p:txBody></p:sp></p:spTree></p:cSld></p:sld>";
        var path = Path.Combine(root,"对白.pptx");
        void WriteDeck(string middle, string last) => Package(path,
            ("ppt/presentation.xml",$"<p:presentation xmlns:p='{P}' xmlns:r='{R}'><p:sldIdLst><p:sldId r:id='a'/><p:sldId r:id='b'/><p:sldId r:id='c'/></p:sldIdLst></p:presentation>"),
            ("ppt/_rels/presentation.xml.rels",$"<Relationships xmlns='{Rel}'><Relationship Id='a' Type='{R}/slide' Target='slides/a.xml'/><Relationship Id='b' Type='{R}/slide' Target='slides/b.xml'/><Relationship Id='c' Type='{R}/slide' Target='slides/c.xml'/></Relationships>"),
            ("ppt/slides/a.xml",Slide("<a:p><a:r><a:t>甲</a:t></a:r></a:p>"+line)),
            ("ppt/slides/b.xml",Slide(middle)),("ppt/slides/c.xml",Slide(last)));
        var library = new DocumentLibrary(root);
        var policy = ChatAttachmentPolicy.SafeDefaults;
        void RejectPartial(LibraryItem item)
        {
            string path;
            try { path = library.Attach(item,null,policy); }
            catch (InvalidDataException) { return; }
            throw new InvalidOperationException("missing slide accepted as ALL: " + File.ReadAllText(path));
        }

        WriteDeck(empty,line);
        var again = library.Scan(path).Search("等我回来").Single(h=>h.Passage.Page==3);
        library.Edit(again.Item,again.Index,"乙说，等我回来。");
        var item = new DocumentLibrary(root).Scan(path).Items.Single();
        var excerpt = library.Attach(item,again.Index,policy);
        Require(File.ReadAllText(excerpt)=="乙说，等我回来。" && item.Current(1).Text=="等我回来。",
            "a missing slide displaced a correction or blocked a valid excerpt");
        RejectPartial(item);
        WriteDeck(line,"");
        RejectPartial(library.Scan(path).Items.Single());
        WriteDeck(empty+line,line);
        var complete = library.Scan(path).Items.Single();
        var text = File.ReadAllText(library.Attach(complete,null,policy));
        Require(text=="[P1 · ¶1] 甲\n[P1 · ¶2] 等我回来。\n[P2 · ¶2] 等我回来。\n[P3 · ¶1] 等我回来。"
            && complete.Previous.Single().Text=="乙说，等我回来。","blank paragraph or changed deck confused with missing slide");
        Console.WriteLine($"PPTX missing middle and last slides blocked. Corrected excerpt: {File.ReadAllText(excerpt)}\n{text}");
    }

    private static void WholeParagraph(string root)
    {
        var path = Path.Combine(root,"长段.docx");
        var lead = new string('甲',2999);
        const string title = "<w:p><w:pPr><w:pStyle w:val='Heading1'/></w:pPr><w:r><w:t>归来</w:t></w:r></w:p>";
        Package(path,("word/document.xml",
            $"<w:document xmlns:w='{W}'><w:body>{title}<w:p><w:r><w:t>{lead}银笛归还阿榆。</w:t></w:r></w:p>{title}<w:p><w:r><w:t>另一个结局。</w:t></w:r></w:p></w:body></w:document>"));
        var library = new DocumentLibrary(root);
        var policy = ChatAttachmentPolicy.SafeDefaults;
        var tail = library.Scan(path).Search("归还阿榆").Single();
        var edited = library.Edit(tail.Item,tail.Index,"笛交给阿榆。");
        var again = library.Edit(edited,tail.Index+1,"尾声");
        var full = ChatAttachmentComposer.Load([library.Attach(again,null,policy)],policy).Readable.Single().TextContent!;
        Console.WriteLine("Whole paragraph boundary: "+full[full.IndexOf('银')..]);
        Require(full.Contains(lead+"银笛交给阿榆。\n[尾声 · ¶3] 尾声\n[尾声 · ¶4] 另一个结局。")
            && full.StartsWith("[归来 · ¶1] 归来\n") && !full.Contains("归还阿榆"),"search chunks split a word in full text");
        Require(File.ReadAllText(library.Attach(again,tail.Index,policy))=="笛交给阿榆。","excerpt took the preceding chunk");
    }
}
