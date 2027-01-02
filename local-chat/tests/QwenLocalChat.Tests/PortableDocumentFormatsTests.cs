using System.IO.Compression;
using System.Text;
using QwenLocalChat.Core;
using UglyToad.PdfPig.Content;
using UglyToad.PdfPig.Core;
using UglyToad.PdfPig.Fonts.Standard14Fonts;
using UglyToad.PdfPig.Writer;

namespace QwenLocalChat.Tests;

public static partial class ChatLibraryTests
{
    public static void PortableFormats() => WithFolder(root =>
    {
        var local = Directory.CreateDirectory(Path.Combine(root,"local-chat")).FullName;
        var folder = Directory.CreateDirectory(Path.Combine(root,"sources")).FullName;
        string FileAt(string name) => Path.Combine(folder,name);
        string Main(string path) =>
            $"<Relationships xmlns='{Rel}'><Relationship Id='main' Type='{R}/officeDocument' Target='{path}'/></Relationships>";
        Package(FileAt("data.xlsx"),
            ("_rels/.rels",Main("xl/workbook.xml")),
            ("xl/workbook.xml",$"<workbook xmlns='{S}' xmlns:r='{R}'><sheets><sheet name='港口' r:id='s'/></sheets></workbook>"),
            ("xl/_rels/workbook.xml.rels",$"<Relationships xmlns='{Rel}'><Relationship Id='s' Type='{R}/worksheet' Target='worksheets/s.xml'/></Relationships>"),
            ("xl/worksheets/s.xml",$"<worksheet xmlns='{S}'><sheetData><row r='7'><c r='A7'><v>42</v></c></row><row r='12'><c r='A12'><v>42</v></c></row></sheetData></worksheet>"));
        string Slide(string text) => $"<p:sld xmlns:p='{P}' xmlns:a='{A}'><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:sld>";
        Package(FileAt("data.pptx"),
            ("_rels/.rels",Main("ppt/presentation.xml")),
            ("ppt/presentation.xml",$"<p:presentation xmlns:p='{P}' xmlns:r='{R}'><p:sldIdLst><p:sldId r:id='b'/><p:sldId r:id='a'/></p:sldIdLst></p:presentation>"),
            ("ppt/_rels/presentation.xml.rels",$"<Relationships xmlns='{Rel}'><Relationship Id='a' Type='{R}/slide' Target='slides/a.xml'/><Relationship Id='b' Type='{R}/slide' Target='slides/b.xml'/></Relationships>"),
            ("ppt/slides/a.xml",Slide("second")),("ppt/slides/b.xml",Slide("first")));
        var pdf = new PdfDocumentBuilder();
        var font = pdf.AddStandard14Font(Standard14Font.Helvetica);
        pdf.AddPage(PageSize.A4).AddText("Repeated",12,new PdfPoint(30,720),font);
        pdf.AddPage(PageSize.A4);
        pdf.AddPage(PageSize.A4).AddText("Repeated",12,new PdfPoint(30,720),font);
        File.WriteAllBytes(FileAt("data.pdf"),pdf.Build());
        File.WriteAllText(FileAt("untouched.tsv"),"NEVER_INCLUDE_TABLE");
        var lib = new DocumentLibrary(local);
        var files = lib.Scan(folder).Items.ToDictionary(f=>Path.GetExtension(f.Path));
        var page = lib.Edit(files[".pdf"],1,"ocr text",ocr:true);
        lib.Edit(page,1,"手改扫描页");
        lib.Edit(files[".xlsx"],1,"A12=43");
        lib.Edit(files[".pptx"],1,"第二页");
        var pack = Path.Combine(root,"formats.laibackup");
        PortableArchive.ForLibrary(local).Write(pack);
        Directory.Move(folder,Path.Combine(root,"away"));
        var copy = PortableArchive.Read(pack).Restore(root);
        _ = PortableArchive.CopyParent(copy);
        var docs = new DocumentLibrary(copy);
        var items = docs.Scan(docs.RestoredSource!).Items.ToDictionary(f=>Path.GetExtension(f.Path));
        Require(items.Count==3 && items.All(kv=>kv.Value.Version==files[kv.Key].Version &&
            DocumentLibrary.Verify(kv.Value).SequenceEqual(File.ReadAllBytes(Path.Combine(root,"away","data"+kv.Key)))),
            "unexpected file or changed source");
        Require(items[".pdf"].Parts[1] is { Page:2, Text:"ocr text", IsOcr:true } && items[".pdf"].Current(1).Text=="手改扫描页"
            && items[".pdf"].Parts[0].Text==items[".pdf"].Parts[2].Text, "scan or repeated pages lost");
        Require(items[".xlsx"].Current(0).Text=="A7=42" && items[".xlsx"].Current(1) is { Location:"港口 · R12", Text:"A12=43" } &&
            items[".pptx"].Current(0).Text=="first" && items[".pptx"].Current(1) is { Page:2, Text:"第二页" }, "slide or sheet order changed");
        Console.WriteLine("Corrections-only archive retained PDF page 2 OCR and manual text, sheet row 12, reversed slide order and all three original digests. Scanned-only TSV omitted.");

        var logs = Directory.CreateDirectory(Path.Combine(local,"logs")).FullName;
        var trace = Path.Combine(logs,"trace.txt");
        File.WriteAllText(trace,"NEVER_INCLUDE_APP_TRACE");
        using (var job = new DocumentTranslationStore(local).Import(trace)) job.Save(0,"手改",true);
        lib.Edit(lib.Scan(trace).Items.Single(),0,"只保留手改");
        var privatePack=Path.Combine(root,"with-private-source.laibackup");
        PortableArchive.ForLibrary(local).Write(privatePack);
        using var zip=ZipFile.OpenRead(privatePack);
        foreach (var entry in zip.Entries)
        {
            using var stream=entry.Open();
            using var bytes=new MemoryStream();
            stream.CopyTo(bytes);
            Require(!Encoding.UTF8.GetString(bytes.ToArray()).Contains("NEVER_INCLUDE_APP_TRACE"),
                "snapshot copied a source from the application's private logs");
        }
        var protectedArchive = PortableArchive.Read(privatePack);
        Require(protectedArchive.Assets.Count(a=>a.Name=="trace.txt" && a.State==AssetState.Excluded)==2,
            "private source not identified");
        var safeCopy = protectedArchive.Restore(root);
        var safeLibrary = new DocumentLibrary(safeCopy);
        // Three normal sources were also moved above. Only the trace is excluded.
        var missing = safeLibrary.Scan(safeLibrary.RestoredSource!).Items.Where(x=>x.Status==LibraryStatus.Missing).ToArray();
        Require(missing.Length==4 && protectedArchive.Assets.Count(a=>a.State==AssetState.Missing)==3,
            "missing and excluded originals conflated");
        var manual = missing.Single(x=>Path.GetFileName(x.Path)=="trace.txt");
        Require(manual.Previous.Single().Text=="只保留手改" && manual.Edits.Single().Original=="" &&
            PortableArchive.ForLibrary(safeCopy).Assets.Count(a=>a.State==AssetState.Excluded)==2,
            "private correction was lost or re-enabled");
        Console.WriteLine("App trace excluded for both translation and correction, including the stored original sentence. Manual text kept for comparison. Exclusion survived another backup.");
    });
}
