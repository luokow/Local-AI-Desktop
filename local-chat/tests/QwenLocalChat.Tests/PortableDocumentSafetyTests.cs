using System.IO.Compression;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Xml.Linq;
using QwenLocalChat.Core;

internal static partial class DocumentTranslationTests
{
    public static void PortableDocumentSafety()
    {
        var root = Directory.CreateDirectory(Path.GetFullPath(Path.Combine(Environment.CurrentDirectory, "..", "evidence",
            "document-safety-" + Guid.NewGuid().ToString("N"))));
        try
        {
            RelinkDocuments(root.FullName);
            CheckDocumentBoundary(root.FullName);
            CheckDocumentOrder(root.FullName);
        }
        finally { root.Delete(true); }
    }

    private static void RelinkDocuments(string root)
    {
        var local = Directory.CreateDirectory(Path.Combine(root,"docs-only")).FullName;
        var orig = Path.Combine(root,"story.docx");
        Word(orig);
        var source = File.ReadAllBytes(orig);
        var store = new DocumentTranslationStore(local);
        string id;
        using (var task = store.Import(orig))
        {
            id = task.Info.Id;
            task.Save(3,"不采纳",false);
            task.Save(4,"第二格",true);
            Reject(()=>PortableArchive.ForLibrary(local),"live document editor");
        }
        var snap = Path.Combine(local,"data","document-translations",id,"source.bin");
        var scanPath = Path.Combine(root,"story.markdown");
        File.WriteAllText(scanPath,"same\nsame\nthird");
        var library = new DocumentLibrary(local);
        library.Edit(library.Scan(scanPath).Items.Single(),1,"second only");
        var dest = Directory.CreateDirectory(Path.Combine(root,"found")).FullName;
        File.Move(snap,Path.Combine(root,"backup.bin"));
        File.Move(orig,Path.Combine(root,"moved.docx"));
        File.Move(scanPath,Path.Combine(root,"moved.markdown"));
        File.WriteAllText(scanPath,"NEW_UNEDITED_SOURCE");
        Check(library.Scan(scanPath).Items.Single().Previous.Single().Text=="second only","stale edit lost in source");
        var preview = PortableArchive.ForLibrary(local);
        Check(preview.Assets.Count==2 && preview.Assets.Single(a=>a.Name=="story.docx").State==AssetState.Missing &&
            preview.Assets.Single(a=>a.Name=="story.markdown").State==AssetState.Changed &&
            preview.TotalBytes==0, "missing or changed sources not separated");
        var pack = Path.Combine(root,"missing.laibackup");
        preview.Write(pack);
        var fromFile = PortableArchive.Read(pack);
        var incomplete = fromFile.Restore(root);
        Check(PortableArchive.CopyParent(incomplete)==Directory.GetParent(incomplete)!.FullName,"standalone-only copy rejected");
        var unavailable = new DocumentTranslationStore(incomplete);
        Check(unavailable.List().Single() is { MissingSnapshot:true, Version:1 }, "missing snapshot invisible on review shelf");
        Reject(()=>unavailable.Open(id),"unavailable snapshot");
        var pending = new DocumentLibrary(incomplete);
        var missing = pending.Scan(pending.LastSource!).Items.Single();
        Check(missing.Status==LibraryStatus.Missing && missing.Previous.Single().Text=="second only","missing correction disappeared");
        var retry = PortableArchive.ForLibrary(incomplete);
        Check(retry.Assets.Count==2 && retry.Assets.All(a=>!a.Available && a.Sha256!=null),"missing slots lost");
        File.WriteAllText(Path.Combine(dest,"story.docx"),"wrong same-name");
        File.WriteAllText(Path.Combine(dest,"story.markdown"),"wrong same-name");
        Check(fromFile.Reconnect(dest).TotalBytes==0,"accepted wrong same-name files");
        var renamed = Path.Combine(dest,"other.docx");
        File.Copy(Path.Combine(root,"moved.docx"),renamed);
        var first = retry.Reconnect(dest);
        Check(first.Assets.Count(a=>a.State==AssetState.Reconnected)==1 && fromFile.TotalBytes==0, "relinked wrong versions");
        var partial = Path.Combine(root,"partial.laibackup");
        first.Write(partial);
        File.Copy(Path.Combine(root,"moved.markdown"),Path.Combine(dest,"other.markdown"));
        var complete = PortableArchive.Read(partial).Reconnect(dest);
        Check(complete.Assets.All(a=>a.Available),"second relink lost existing source");
        var copy = complete.Restore(root);
        var docs = new DocumentLibrary(copy);
        var selected = docs.Scan(docs.LastSource!).Items.Single();
        Check(selected.Current(0).Text=="same" && selected.Current(1).Text=="second only" &&
            selected.Parts[1].Text=="same","reconnected correction misapplied");
        using (var reopened = new DocumentTranslationStore(copy).Open(id))
        {
            Check(reopened[3].Draft=="不采纳" && reopened[4].Accepted && reopened.Parts[4].Cell==2 &&
                File.ReadAllBytes(reopened.Info.Original).SequenceEqual(source),"lost Word source or occurrence");
            var translated = Path.Combine(root,"copy.docx");
            reopened.Export(translated);
            using var output = ZipFile.OpenRead(translated);
            using var input = output.GetEntry("word/document.xml")!.Open();
            Check(XDocument.Load(input).Descendants(W+"t").Select(n=>n.Value)
                .SequenceEqual([" First ","bold","last","same","第二格","extra"]),"wrong Word occurrence");
        }
        File.WriteAllText(Path.Combine(docs.LastSource!,"extra.txt"),"not in manifest");
        Check(docs.Scan(docs.LastSource!).Items.Count==1,"unsolicited file entered restored scope");
        Check(PortableArchive.CurrentRows(copy).Select(r=>r.Id).ToHashSet().SetEquals(preview.Rows().Select(r=>r.Id)),
            "rekey changed the stable archive IDs");
        var before = Directory.GetDirectories(root,"LocalAI-*").Length;
        File.WriteAllText(renamed,"swapped after preview");
        Reject(()=>first.Restore(root),"stale source at publication");
        Reject(()=>first.Write(Path.Combine(root,"stale.laibackup")),"stale source at export");
        Check(!File.Exists(Path.Combine(root,"stale.laibackup")) && !Directory.EnumerateFiles(root,"*.partial").Any() &&
            Directory.GetDirectories(root,"LocalAI-*").Length==before && !Directory.EnumerateDirectories(root,".restoring-*").Any(),
            "partial copy after failure");
        Check(File.ReadAllBytes(Path.Combine(root,"moved.docx")).SequenceEqual(source) &&
            File.ReadAllText(scanPath)=="NEW_UNEDITED_SOURCE","damaged original");
        Console.WriteLine("Missing DOCX and replaced Markdown omitted. Same-name impostors refused. Recovered from two renamed originals in separate passes. Word cell 2 and prior correction verified. Late swap published nothing.");
    }

    private static void CheckDocumentOrder(string root)
    {
        var local = Directory.CreateDirectory(Path.Combine(root,"ordered")).FullName;
        var folder = Directory.CreateDirectory(Path.Combine(root,"folder")).FullName;
        var first = Path.Combine(folder,"1.txt");
        var last = Path.Combine(folder,"2.txt");
        File.WriteAllText(first,"early");
        File.WriteAllLines(last,Enumerable.Repeat("same",66));
        var store = new DocumentTranslationStore(local);
        string id;
        using (var doc=store.Import(last))
        {
            id=doc.Info.Id;
            doc.Save(63,"kept",true,true);
            doc.Save(64,"second block",true);
            doc.Save(65,"draft",false);
        }
        var path = Path.Combine(local,"data","document-translations",id,"state-64.json");
        var block = File.ReadAllBytes(path);
        File.Move(path,path+".hidden");
        Reject(()=>PortableArchive.ForLibrary(local),"missing second block");
        File.Move(path+".hidden",path);
        var scan = Path.Combine(root,"page.png");
        var png = Convert.FromBase64String("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=");
        File.WriteAllBytes(scan,png);
        var library=new DocumentLibrary(local);
        var recognized=library.Edit(library.Scan(scan).Items.Single(),0,"ocr raw",ocr:true);
        library.Edit(recognized,0,"fixed scan");
        var rows=library.Scan(folder).Items;
        library.Edit(rows[0],0,"first correction");
        library.Edit(rows[1],64,"sixty-five");
        File.Move(first,Path.Combine(root,"old-name.txt"));
        var archive=PortableArchive.ForLibrary(local);
        var originalIds=archive.Rows().Where(r=>r.Area=="correction").Select(r=>r.Id).ToArray();
        var target=Path.Combine(root,"ordered.laibackup");
        archive.Write(target);
        var copy=PortableArchive.Read(target).Restore(root);
        var results=new DocumentLibrary(copy);
        var entries=results.Scan(results.RestoredSource!).Items;
        var ordered=entries.Select(x=>Path.GetFileName(Path.GetDirectoryName(x.Path))).SequenceEqual(originalIds);
        var image=entries.Single(x=>x.Path.EndsWith(".png"));
        Check(image.Parts.Single() is { IsOcr:true,Text:"ocr raw" } && image.Current(0).Text=="fixed scan"
            && DocumentLibrary.Verify(image).SequenceEqual(png),"OCR and hand edit conflated");
        Check(entries.Single(x=>x.Status==LibraryStatus.Missing).Previous.Single().Text=="first correction",
            "owned missing source lost");
        var available=entries.Single(x=>x.Parts.Count==66);
        Check(available.Current(64).Text=="sixty-five" && available.Current(63).Text=="same","library repeated row");
        using (var doc=new DocumentTranslationStore(copy).Open(id))
        {
            Check(doc.Info.Count==66 && doc[63].KeepOriginal && doc[64] is { Draft:"second block",Accepted:true }
                && doc[65] is { Accepted:false, Draft:"draft" },"lost edit at block boundary");
            var output=Path.Combine(root,"multi.txt");
            doc.Export(output);
            Check(File.ReadAllLines(output).SequenceEqual(Enumerable.Repeat("same",66).Select((s,i)=>i==64?"second block":s)),
                "cross-block export misaligned");
        }
        results.Scan(available.Path);
        var repeat=PortableArchive.ForLibrary(copy);
        var stable=repeat.Rows().Where(r=>r.Area=="correction").Select(r=>r.Id).SequenceEqual(originalIds);
        File.WriteAllText(available.Path,"manually replaced");
        results.Edit(results.Scan(available.Path).Items.Single(),0,"after replacement");
        var third = new DocumentLibrary(PortableArchive.ForLibrary(copy).Restore(root));
        var current = third.Scan(third.LastSource!).Search("after replacement").Single().Item;
        Check(current.Parts[0].Text=="manually replaced" && current.Previous.Single().Text=="sixty-five",
            "earlier folder manifest displaced latest confirmed correction");
        Console.WriteLine($"Block 64 and OCR correction intact. Mixed missing and existing source order: {ordered}. Stable IDs after opening one restored file: {stable}.");
        Check(ordered && stable && File.ReadAllBytes(path).SequenceEqual(block),"missing order or single-file identity changed");
    }

    private static void CheckDocumentBoundary(string root)
    {
        var local = Directory.CreateDirectory(Path.Combine(root,"safety")).FullName;
        var data = Directory.CreateDirectory(Path.Combine(local,"data")).FullName;
        File.WriteAllText(Path.Combine(data,"sessions.json"),"""{"version":1,"activeId":"a","sessions":[{"id":"a","title":"ok"}]}""");
        var old = Path.Combine(root,"legacy.laibackup");
        PortableArchive.ForLibrary(local).Write(old);
        using (var zip = ZipFile.OpenRead(old))
        using (var input = zip.Entries[0].Open())
            Check(!JsonNode.Parse(input)!.AsObject().ContainsKey("savedDocuments"),"mandatory extension on old data");
        var legacy = PortableArchive.Read(old);
        Check(legacy.Rows().Single().Id=="a" && File.Exists(Path.Combine(legacy.Restore(root),"data","sessions.json")),"old library");
        var safe = Path.Combine(root,"a.txt");
        File.WriteAllText(safe,"hello\nhello");
        var store = new DocumentTranslationStore(local);
        string id;
        using (var task = store.Import(safe))
        {
            id=task.Info.Id;
            task.Save(1,"only second",true);
        }
        var library = new DocumentLibrary(local);
        library.Edit(library.Scan(safe).Items.Single(),0,"manual");
        var imageStore = new ImageSessionStore(local);
        var images = new ImageWorkspace();
        var image = imageStore.Import(images,Convert.FromBase64String(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="),320,256,"a.txt",ImageOrigin.Disk);
        imageStore.Save(images);
        var recipe = PortableArchive.ForImage(local,image.Id,"sample");
        Check(recipe.Rows().Single().Id==image.Id && recipe.Assets.Single().Name.EndsWith(".png"),"image recipe collected independent documents");
        var target = Path.Combine(root,"good.laibackup");
        PortableArchive.ForLibrary(local).Write(target);
        var real = PortableArchive.Read(target);
        var good = real.Restore(root);
        Check(PortableArchive.CurrentRows(good).Count==4 && real.Assets.Count==3,"valid same-content independent owners");
        int bad=0;
        var missed = new List<string>();
        void Deny(string label,Action action)
        {
            try { action(); }
            catch (Exception e) when (e is InvalidDataException or IOException or JsonException)
            { bad++; return; }
            missed.Add(label);
        }
        void Change(string label,Action<JsonObject> change)
        {
            var path = Path.Combine(root,label+".laibackup");
            using (var src=ZipFile.OpenRead(target))
            using (var dst=ZipFile.Open(path,ZipArchiveMode.Create))
            {
                using var entry=src.Entries[0].Open();
                var index=JsonNode.Parse(entry)!.AsObject();
                change(index);
                var bytes=JsonSerializer.SerializeToUtf8Bytes(index);
                using (var stream=dst.CreateEntry("index/"+Convert.ToHexStringLower(SHA256.HashData(bytes))+".json").Open()) stream.Write(bytes);
                foreach (var part in src.Entries.Skip(1))
                {
                    using var from=part.Open();
                    using var to=dst.CreateEntry(part.FullName).Open();
                    from.CopyTo(to);
                }
            }
            Deny(label,()=>PortableArchive.Read(path));
        }
        static JsonNode TaskRow(JsonNode index) => index["savedDocuments"]!["tasks"]![0]!;
        static JsonNode CorrectionRow(JsonNode index) => index["savedDocuments"]!["corrections"]![0]!;
        Change("version",x=>x["savedDocuments"]!["version"]=2);
        Change("bad-kind",x=>x["kind"]="History");
        Change("out-of-bounds",x=>TaskRow(x)["asset"]=100000);
        Change("mixed",x=>CorrectionRow(x)["asset"]=TaskRow(x)["asset"]!.DeepClone());
        Change("duplicate",x=>x["savedDocuments"]!["tasks"]!.AsArray().Add(TaskRow(x).DeepClone()));
        Change("traversal",x=>TaskRow(x)["id"]="../unsafe");
        Change("model-path",x=>TaskRow(x)["edits"]![0]!["model"]=@"D:\private");
        Change("forged-order",x=>TaskRow(x)["edits"]![1]!["position"]=0);
        Change("removed-delivery",x=>TaskRow(x)["edits"]![1]!.AsObject().Remove("delivery"));
        Change("bad-layout",x=>TaskRow(x)["layout"]=new string('0',64));
        Change("unknown-edit",x=>TaskRow(x)["edits"]![0]!["delivery"]=99);
        Change("empty-edit",x=>TaskRow(x)["edits"]![0]!["edited"]=true);
        Change("invalid-draft",x=>
        {
            var row=TaskRow(x)["edits"]![0]!;
            row["edited"]=true;
            row["draft"]="a\0b";
        });
        Change("lost-index",x=>CorrectionRow(x)["edits"]![0]!.AsObject().Remove("index"));
        Change("lost-ocr",x=>CorrectionRow(x)["edits"]![0]!.AsObject().Remove("ocr"));
        Change("stale-extraction",x=>CorrectionRow(x)["edits"]![0]!["original"]="wrong");
        Change("extra-path",x=>CorrectionRow(x)["path"]=@"D:\outside");
        Change("huge-count",x=>TaskRow(x)["count"]=5001);
        Change("huge-text",x=>CorrectionRow(x)["edits"]![0]!["text"]=new string('x',120001));
        Change("view-target",x=>x["documents"]!["sessions.json"]!["sessions"]![0]!["draftAttachmentPaths"]=
            new JsonArray("ref:"+TaskRow(x)["asset"]!.GetValue<int>()));
        var snapshot = Path.Combine(data,"document-translations",id,"source.bin");
        var saved=File.ReadAllBytes(snapshot);
        using (var stream=File.OpenWrite(snapshot)) stream.SetLength(16*1024*1024+1);
        Deny("source over limit",()=>PortableArchive.ForLibrary(local));
        File.WriteAllBytes(snapshot,saved);
        var state=Path.Combine(Path.GetDirectoryName(snapshot)!,"state-0.json");
        var previous = File.ReadAllText(state);
        File.WriteAllText(state,previous.Replace("\"Position\":1","\"Position\":0"));
        Deny("bad state position",()=>PortableArchive.ForLibrary(local));
        var missingStart=JsonNode.Parse(previous)!.AsObject();
        missingStart.Remove("First");
        File.WriteAllText(state,missingStart.ToJsonString());
        Deny("implicit first block",()=>PortableArchive.ForLibrary(local));
        Check(PortableArchive.CurrentRows(local,includeDocuments:false).Select(x=>x.Id).ToHashSet().SetEquals(["a",image.Id]),
            "unrelated import read damaged document store");
        File.WriteAllText(state,previous);
        var normal=Path.Combine(root,"plain.docx");
        Word(normal);
        library.Edit(library.Scan(normal).Items.Single(),0,"manual");
        var docs = new DocumentLibrary(PortableArchive.ForLibrary(local).Restore(root));
        Check(docs.Scan(docs.RestoredSource!).Items.Single(x=>Path.GetFileName(x.Path)=="plain.docx").Current(0).Text=="manual",
            "safe library Office source");
        var active=Path.Combine(root,"unexpected.docx");
        Word(active,extra:"word/vbaProject.bin",content:"inert test marker");
        library.Edit(library.Scan(active).Items.Single(),0,"manual");
        Deny("nested executable",()=>PortableArchive.ForLibrary(local));
        Console.WriteLine($"Legacy chat-only and image-only controls passed. Blocked {bad} malformed or unsafe inputs. Missed: " + string.Join(", ",missed));
        Check(missed.Count==0,"bad archive admitted: "+string.Join(", ",missed));
    }
}
