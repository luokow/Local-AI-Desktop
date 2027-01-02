using System.IO.Compression;
using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using QwenLocalChat.Core;

// Reuse the document editor's real loopback reader and Word fixture.
internal static partial class DocumentTranslationTests
{
    public static void PortableDocuments()
    {
        var root = Directory.CreateDirectory(Path.GetFullPath(Path.Combine(Environment.CurrentDirectory, "..", "evidence",
            "portable-documents-" + Guid.NewGuid().ToString("N"))));
        try { PortableRoundTrip(root.FullName).GetAwaiter().GetResult(); }
        finally { root.Delete(true); }
    }

    private static async Task PortableRoundTrip(string root)
    {
        string PathOf(params string[] relative) => Path.Combine(root, Path.Combine(relative));
        var local = Directory.CreateDirectory(PathOf("original","local-chat")).FullName;
        var data = Directory.CreateDirectory(Path.Combine(local,"data")).FullName;
        var folder = Directory.CreateDirectory(PathOf("outside-private-folder")).FullName;
        string FileAt(string sub, string value)
        {
            var path = Path.Combine(Directory.CreateDirectory(Path.Combine(folder,sub)).FullName,"ending.txt");
            File.WriteAllText(path,value);
            return path;
        }
        var a = FileAt("a","same\nsame\nLINE-3\nLINE-4\nLINE-5\nLINE-6\nLINE-7\nLINE-8\nLINE-9\nLINE-10");
        var b = FileAt("b","Second ending\nsame\nsame");
        FileAt("not-opened","NEVER_INCLUDE_UNSELECTED");
        File.WriteAllText(Path.Combine(data,"chat-api.bin"),"NEVER_INCLUDE_CREDENTIAL");
        File.WriteAllText(Path.Combine(data,"sessions.json"),"""{"version":1,"activeId":"A","sessions":[{"id":"A","title":"ending.txt","draftInput":"private chat","apiScopeId":"NEVER_INCLUDE_SCOPE"}]}""");
        var book = new CreativeStudio();
        var work = book.NewWork("ending.txt");
        book.NewWork("ending.txt");
        new CreativeStudioStore(local).Save(book);
        var store = new DocumentTranslationStore(local);
        var library = new DocumentLibrary(local);
        var group = library.Scan(folder);
        var itemA = library.Edit(group.Items.Single(x=>x.Path==a),1,"甲校正的第二处");
        var itemB = library.Edit(group.Items.Single(x=>x.Path==b),0,"乙结局");
        library.Scan(FileAt("also-not-opened","NEVER_INCLUDE_OTHER")); // not the most recent folder
        var contentA = File.ReadAllBytes(a);
        var contentB = File.ReadAllBytes(b);
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(30));
        using var listener = new TcpListener(IPAddress.Loopback,0);
        listener.Start();
        var model = new ModelServiceConfig { BindHost="127.0.0.1", Port=((IPEndPoint)listener.LocalEndpoint).Port, ModelAlias="sakura-fixture" };
        var wire = new List<string>();
        async Task Reply(int n, CancellationTokenSource? cancel = null)
        {
            using var client = await listener.AcceptTcpClientAsync(timeout.Token);
            using var socket = client.GetStream();
            var line = await ReadBody(socket,timeout.Token);
            wire.Add(line);
            Check(line == (n <= 2 ? "same" : "LINE-"+n),"unexpected submission " + line);
            if (cancel != null) { cancel.Cancel(); return; }
            var body = JsonSerializer.SerializeToUtf8Bytes(new { choices=new[] { new { finish_reason="stop",
                message = new { content=n == 5 ? "bad\nline" : "初译"+n } } } });
            await socket.WriteAsync(Encoding.ASCII.GetBytes($"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {body.Length}\r\nConnection: close\r\n\r\n"),timeout.Token);
            await socket.WriteAsync(body,timeout.Token);
        }
        string first, second;
        using (var job = store.Import(a))
        {
            first = job.Info.Id;
            using var cancel = CancellationTokenSource.CreateLinkedTokenSource(timeout.Token);
            var run = job.TranslateAsync(model,null,null,cancel.Token);
            for (int i=1; i<=6; ++i) await Reply(i);
            await Reply(7,cancel);
            try { await run; } catch (OperationCanceledException) when (cancel.IsCancellationRequested) { }
            job.Save(1,"只采纳甲第二处",true);
            job.Save(2,"不采用这句",true,true);
            job.Save(8,"未发手改",false);
            Check(job.Counts is { Received:6, Saved:6, Unknown:1, Invalid:1, Unsent:3, Eligible:2, Accepted:2 } &&
                job[6].Delivery == DocumentDelivery.Unknown, "interruption fixture");
        }
        using (var job = store.Import(b))
        {
            second = job.Info.Id;
            job.Save(2,"乙第二处",true);
        }
        Check(first != second && store.List().Count() == 2 && itemA.Current(1).Text=="甲校正的第二处" &&
            itemB.Current(0).Text=="乙结局","fixture identities");
        Console.WriteLine("Before export: two translations, two corrections. Request 7 cancelled at receiver. Received 6 (invalid 1), saved 6 (manual unsent 1), unknown 1, unsent 3, eligible 2.");
        var single = PortableArchive.ForWork(local,work.Id);
        var singlePath = PathOf("single.laipack");
        single.Write(singlePath);
        var workRoot = PortableArchive.Read(singlePath).Restore(root);
        Check(new CreativeStudioStore(workRoot).Load().Works.Single().Id==work.Id && single.Assets.Count==0 &&
            !Directory.Exists(Path.Combine(workRoot,"data","document-translations")) &&
            !Directory.Exists(Path.Combine(workRoot,"data","document-library")), "standalone documents followed work title");
        Console.WriteLine("Control: one of two same-name works restored. No independent document assets or state.");
        var archive = PortableArchive.ForLibrary(local);
        var target = PathOf("library.laibackup");
        archive.Write(target);
        var read = PortableArchive.Read(target);
        var chats = read.OnlyChats(["A"]);
        Check(chats.Rows().Single().Id=="A" && chats.Assets.Count==0 &&
            !Directory.Exists(Path.Combine(chats.Restore(root),"data","document-library")), "chat selection pulled documents");
        var relocated = PathOf("removed");
        Directory.Move(folder,relocated);
        var copy = read.Restore(root);
        var restored = new DocumentTranslationStore(copy);
        var copies = restored.List().ToArray();
        var docs = new DocumentLibrary(copy);
        var scan = docs.LastSource == null ? null : docs.Scan(docs.LastSource);
        Console.WriteLine($"After restore: {copies.Length} translations, {scan?.Items.Count ?? 0} corrected documents. Preview showed {read.Assets.Count} assets.");
        Check(copies.Length == 2 && scan?.Items.Count == 2, "full backup omitted independent translations or saved corrections");
        Check(PortableArchive.CopyParent(copy)==Directory.GetParent(copy)!.FullName,"not a usable copy");
        Check(copies.All(x=>x.Original.StartsWith(copy) && Path.GetFileName(x.Original)=="ending.txt") &&
            copies.Select(x=>x.Id).ToHashSet().SetEquals([first,second]),"lost identities or absolute source");
        using (var zip = ZipFile.OpenRead(target))
        {
            foreach (var entry in zip.Entries)
            {
                using var reader = new StreamReader(entry.Open());
                var content = reader.ReadToEnd();
                Check(!content.Contains("NEVER_INCLUDE") && !content.Contains("outside-private-folder") &&
                    !content.Contains(Path.GetFileName(root)) && !content.Contains("sakura-fixture") &&
                    !content.Contains("edit.lock"), "private lineage or unrelated file exported");
            }
        }
        var copyA = scan!.Search("甲校正").Single();
        var copyB = scan.Search("乙结局").Single();
        Check(copyA.Index==1 && copyA.Item.Parts[0].Text=="same" && copyA.Item.Current(0).Text=="same" &&
            copyA.Item.Parts[1].Text=="same" && copyA.Item.Id!=copyB.Item.Id && copyB.Index==0 &&
            copyA.Item.Path.StartsWith(copy) && copyB.Item.Path.StartsWith(copy) &&
            DocumentLibrary.Verify(copyA.Item).SequenceEqual(contentA) && DocumentLibrary.Verify(copyB.Item).SequenceEqual(contentB),
            "same-name correction or original misbound");
        var excerpt = docs.Attach(copyA.Item,1,ChatAttachmentPolicy.SafeDefaults,"甲校正");
        Check(File.ReadAllText(excerpt)=="甲校正","excerpt expanded on reopen");
        var selected = ChatAttachmentComposer.Load([excerpt],ChatAttachmentPolicy.SafeDefaults).Readable.Single();
        var message = new ChatTurnInput("问",[selected]).Build(out var map);
        var turn = new ChatMessage("user",message) { ApiScopeId="A", Sources=map, TurnId="x" };
        Check(message.Contains("甲校正") && !message.Contains("第二处") && !message.Contains("LINE-") && !message.Contains("乙结局") &&
            ChatApiHistory.Build([turn],"B","新问",4).Single().Content=="新问" &&
            new ChatTurnInput("2+3？",[]).Build(out var empty)=="2+3？" && empty==null,"unselected passage or ordinary question");
        Check(!listener.Pending() && wire.Count==7,"restore made a submission");
        using (var job = restored.Open(first))
        {
            Check(job.Counts is { Received:6, Saved:6, Invalid:1, Unknown:1, Unsent:3, Eligible:2, Accepted:2 } &&
                job[1] is { Draft:"只采纳甲第二处", Edited:true, Accepted:true } && job[2] is { KeepOriginal:true,Draft:"不采用这句" } &&
                job[4].Delivery==DocumentDelivery.Invalid && job[6].Delivery==DocumentDelivery.Unknown &&
                job[8] is { Draft:"未发手改",Eligible:false }, "lost approval, manual edit or delivery");
            job.Export(PathOf("first.txt"));
            Check(File.ReadAllText(PathOf("first.txt"))=="same\n只采纳甲第二处\nLINE-3\nLINE-4\nLINE-5\nLINE-6\nLINE-7\nLINE-8\nLINE-9\nLINE-10",
                "wrong repeated sentence, unconfirmed edit or original");
            var run = job.TranslateAsync(model,null,null,timeout.Token);
            await Reply(8);
            await Reply(10);
            await run;
            Check(!listener.Pending() && wire.Count==9 && job.Counts is {Received:8,Saved:8,Invalid:1,Unknown:1,Unsent:1,Eligible:0},
                "resume re-sent a protected part");
        }
        using (var job = restored.Open(second))
        {
            job.Export(PathOf("second.txt"));
            Check(File.ReadAllText(PathOf("second.txt"))=="Second ending\nsame\n乙第二处","second document collision");
            job.Save(0,"再改乙结局",true);
        }
        docs.Edit(copyB.Item,0,"再校正乙");
        // The selected text is a real draft attachment. OnlyChats may keep that file,
        // but not the independent correction, its original or the other chat's draft.
        File.WriteAllText(Path.Combine(copy,"data","sessions.json"),JsonSerializer.Serialize(new {
            version=1,activeId="A",sessions=new object[] {
                new {id="A",title="ending.txt",draftInput="A",apiScopeId="NEVER_INCLUDE_A",draftAttachmentPaths=new[]{excerpt}},
                new {id="B",title="ending.txt",draftInput="B",apiScopeId="NEVER_INCLUDE_B"}
            }
        }));
        var backup2 = PathOf("again.laibackup");
        PortableArchive.ForLibrary(copy).Write(backup2);
        var secondRead = PortableArchive.Read(backup2);
        foreach (var key in new[]{"A","B"})
        {
            var one = secondRead.OnlyChats([key]);
            var subset = one.Restore(root);
            var workspace = new ConversationSessionWorkspace();
            Check(new ConversationSessionStore(Path.Combine(subset,"data","sessions.json")).LoadInto(workspace).Restored &&
                workspace.Sessions.Single().Id==key && workspace.Active.ApiScopeId==null && workspace.Active.DraftInput==key &&
                one.Assets.Count==(key=="A"?1:0) && one.Rows().Single().Area=="chat" &&
                !Directory.Exists(Path.Combine(subset,"data","document-library")) &&
                !Directory.Exists(Path.Combine(subset,"data","document-translations")), "subset included another owner or credentials");
            if (key=="A")
            {
                var path = workspace.Active.DraftAttachmentPaths.Single();
                Check(path.StartsWith(subset) && File.ReadAllText(path)=="甲校正" &&
                    !File.ReadAllText(Path.Combine(subset,"data","sessions.json")).Contains("第二处"),"selection expanded");
            }
            else Check(!workspace.Active.DraftAttachmentPaths.Any(),"B inherited A's selection");
        }
        Console.WriteLine("Saved selection: chat A reopened with its exact 3 characters, chat B with no attachment. Both disconnected. No independent records in either copy.");
        var again = secondRead.Restore(root);
        var nextStore = new DocumentTranslationStore(again);
        using var newer = nextStore.Open(second);
        newer.Export(PathOf("again.txt"));
        Check(File.ReadAllText(PathOf("again.txt"))=="再改乙结局\nsame\n乙第二处","new edit disappeared on second restore");
        using var earlier = nextStore.Open(first);
        Check(earlier[6].Delivery==DocumentDelivery.Unknown && earlier[4].Delivery==DocumentDelivery.Invalid && earlier[8].Draft=="未发手改" &&
            earlier.Counts.Eligible==0 && earlier[9].Draft=="初译10", "second restore requeued rows");
        var nextLibrary = new DocumentLibrary(again);
        var next = nextLibrary.Scan(nextLibrary.LastSource!);
        Check(next.Items.Count==2 && next.Search("再校正乙").Single().Item.Parts[0].Text=="Second ending" &&
            next.Search("甲校正").Single().Index==1 && File.ReadAllBytes(Path.Combine(relocated,"a","ending.txt")).SequenceEqual(contentA) &&
            File.ReadAllBytes(Path.Combine(relocated,"b","ending.txt")).SequenceEqual(contentB), "library rekey, second restore or original bytes");
        Console.WriteLine("Restored twice. Both exports and both original byte streams verified. Receiver: " + string.Join(", ",wire) +
            ". No credentials. Explicit resume 8 and 10 only. Final received 8 (invalid 1), saved 8, unknown 1, unsent 1 (manual).");
    }
}
