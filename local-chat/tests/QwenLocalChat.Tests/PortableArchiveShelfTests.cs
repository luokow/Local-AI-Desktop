using System.IO.Compression;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;
using QwenLocalChat.Core;

internal static class PortableArchiveShelfTests
{
    private static void Check(bool ok, string error)
    {
        if (!ok) throw new InvalidDataException(error);
    }

    private static string Hash(byte[] bytes) => Convert.ToHexStringLower(SHA256.HashData(bytes));
    private static string Data(string root, string file) => Path.Combine(root, "data", file);
    private static readonly DateTimeOffset When = DateTimeOffset.Parse("2026-12-28T11:00:00+08:00");
    private static readonly byte[] Png = Convert.FromBase64String(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=");

    // Deliberately give the two editors and the job *different* IDs, and all
    // editors the same title. Never derive the expected set from the preview.
    private sealed class Sample
    {
        public readonly string Root = Path.GetFullPath(Path.Combine(Directory.GetCurrentDirectory(),
            "..", "evidence", "portable-shelf-"+Guid.NewGuid().ToString("N")));
        public readonly string Work, Neighbor;
        public readonly string[] Pictures;
        public readonly string[] Videos;
        public readonly string HiddenMaterial;
        public readonly Dictionary<string, string> Original;
        public string PathOf(string name) => Path.Combine(Root, name);

        public Sample()
        {
            Directory.CreateDirectory(Data(Root, ""));
            var chats = Data(Root, "sessions.json");
            var ids = new[] { "live", "stored", "removed" };
            object Chat(string id, string draft)
            {
                var path = PathOf(id + ".txt");
                File.WriteAllText(path, draft);
                return new { id, title = "同名", draftInput = draft, draftAttachmentPaths = new[] { path },
                    apiScopeId = "PRIVATE_CHAT_" + id, memosSessionId = "PRIVATE_MEMORY_" + id,
                    history = new[] { new { role="user", content = draft, apiScopeId="PRIVATE_TURN_" + id } } };
            }
            File.WriteAllText(chats, JsonSerializer.Serialize(new
            {
                version=1, activeId="live", suppressedMemoryIds=new[] { "GLOBAL_BLOCK" },
                sessions=new[] { Chat("live", "KEPT_EDIT") },
                shelved=new[] { new HistoryEntry<object>(Chat("stored","OTHER_CHAT_B"),false,When),
                    new HistoryEntry<object>(Chat("removed","OTHER_CHAT_C"),true,When) }
            }));
            File.WriteAllText(Data(Root,"chat-api.bin"), "PRIVATE_KEY");
            var video = new VideoSessionWorkspace();
            var films = ids.Select(_ => VideoSession.Create("同名")).ToArray();
            Videos = films.Select(s => s.Id).ToArray();
            for (var i = 0; i < films.Length; ++i)
            {
                var s = films[i];
                s.DraftPrompt = i == 0 ? "KEPT_VIDEO" : "OTHER_VIDEO_" + ids[i];
                s.ApiScopeId = "PRIVATE_VIDEO_" + ids[i];
                s.LastError = "PRIVATE_DIAGNOSTIC";
                var file = PathOf(ids[i] + ".mp4");
                File.WriteAllText(file, s.DraftPrompt);
                var take = new VideoQueuedJob(s.Id, s.DraftPrompt, new(), VideoMediaInputs.TextOnly)
                {
                    ApiOrigin = new(new(s.DraftPrompt), new Dictionary<string,string>()) { ScopeId = "PRIVATE_ORIGIN" },
                    ApiReceipt = "API  PRIVATE_HOST"
                };
                s.RecordOutput(take, "api-PRIVATE_TASK_" + i, file, Hash(File.ReadAllBytes(file)));
                if (i==2) s.ApiPending=new(new(new Uri("https://example.invalid/PRIVATE_PROVIDER"),"model","PRIVATE_PROFILE"),
                    take,new("720p","16:9",10,false,0),"PRIVATE_PENDING_ID");
            }
            video.ReplaceAll(films, films[1].Id);
            Check(video.ShelveActive(Videos[1],false,()=>true) && video.TryActivate(Videos[2],_=>{},out _)
                && !video.ShelveActive(Videos[2],true,()=>true),"live pending operation moved");
            var stale=films[2].ApiPending;
            films[2].ApiPending=null;
            Check(video.ShelveActive(Videos[2],true,()=>true),"video fixture did not shelve both peers");
            // Simulate a stale on-disk flag independently of the UI's live guard.
            films[2].ApiPending=stale;
            new VideoSessionStore(Data(Root,"video-sessions.json")).Save(video);

            var pictures = new ImageSessionStore(Root);
            var images = new ImageWorkspace();
            var originals = ids.Select((id,i) => pictures.Import(images,[..Png,(byte)i],320,256,"同名",ImageOrigin.Disk)).ToArray();
            Pictures = originals.Select(i=>i.Id).ToArray();
            HiddenMaterial = pictures.KeepAsset([..Png,42]);
            var reference = new ImageMaterial(Guid.NewGuid().ToString("N"),"OTHER_REFERENCE",MaterialKind.Person,HiddenMaterial);
            originals[1].DraftPlan = new() { Materials = [reference] };
            foreach (var image in originals)
            {
                image.Draft = image == originals[0] ? "KEPT_PICTURE" : "OTHER_PICTURE_" + image.Id;
                image.ApiScopeId = "PRIVATE_IMAGE";
                image.Error = "PRIVATE_IMAGE_ERROR";
            }
            Check(images.Select(Pictures[1]) && images.ShelveActive(Pictures[1],false,()=>true)
                && images.Select(Pictures[2]) && images.ShelveActive(Pictures[2],true,()=>true), "image fixture");
            pictures.Save(images);

            var receipts = new HanhuaJobStore(HanhuaJobStore.DefaultPath(Root));
            var forms = new HanhuaSessionWorkspace();
            var rows = ids.Select((id,i) =>
            {
                var input = Directory.CreateDirectory(PathOf(id + "-in")).FullName;
                var output = Directory.CreateDirectory(PathOf(id + "-out")).FullName;
                File.WriteAllBytes(Path.Combine(input,"1.png"), [..Png,(byte)(10+i)]);
                File.WriteAllBytes(Path.Combine(output,"1.png"), [..Png,(byte)(20+i)]);
                File.WriteAllText(Path.Combine(output,"outside.exe"), "MZ_PRIVATE_EXEC");
                var job = new HanhuaJob("job-" + id,HanhuaKind.Image,HanhuaEngine.Aliyun,HanhuaPhase.Translate,
                    HanhuaJobStatus.Interrupted,input,null,output,7,10,"PRIVATE_LOG","PRIVATE_ERROR",When,When)
                {
                    ApiScopeId="PRIVATE_JOB", ApiPolicy=new(10,"PRIVATE_DOMAIN",[new("PRIVATE_EXAMPLE","private")])
                };
                receipts.Upsert(job);
                return HanhuaSessionWorkspace.FromJob(job) with { Id="form-" + id, Title="同名",
                    Glossary=i==0 ? "KEPT_TERM" : "OTHER_TERM_" + id };
            }).ToArray();
            forms.ReplaceAll(rows,rows[1].Id);
            Check(forms.ShelveActive(rows[1].Id,false,()=>true) && forms.ShelveActive(rows[2].Id,true,()=>true), "form fixture");
            new HanhuaSessionStore(Data(Root,"hanhua-sessions.json")).Save(forms,[]);

            var book = new CreativeStudio();
            Work = book.NewWork("同名").Id;
            Neighbor = book.NewWork("同名").Id;
            var initial = book.WriteNote(Work,StudioKind.Passage,"结局","KEPT_INITIAL");
            book.WriteNote(Work,StudioKind.Passage,"结局","KEPT_SECOND");
            var note = book.Keep(Work,StudioKind.Passage,"结局",initial.Source with {
                Text="KEPT_MANUSCRIPT", Version=CreativePiece.Digest("KEPT_MANUSCRIPT") },itemId:initial.Id);
            var excerpt = new CreativePiece(StudioArea.Chat,"removed","excerpt","v1","选段","KEPT_EXCERPT");
            book.Send(note.Source,StudioArea.Chat,"live",Work);
            book.Send(excerpt,StudioArea.Video,Videos[0],Work);
            book.Send(excerpt,StudioArea.Image,Pictures[0],Work);
            book.Send(excerpt,StudioArea.Translation,rows[0].Id,Work);
            book.Send(excerpt,StudioArea.Translation,"text-a",Work);
            book.Translations.Add(new("text-a",excerpt,"en","KEPT_TRANSLATION",When));
            book.Translations.Add(new("text-b",excerpt,"en","OTHER_TEXT_B",When));
            var other = book.WriteNote(Neighbor,StudioKind.Passage,"结局","OTHER_MANUSCRIPT");
            book.Send(other.Source,StudioArea.Chat,"stored",Neighbor);
            book.Send(other.Source,StudioArea.Video,Videos[1],Neighbor);
            book.Send(other.Source,StudioArea.Image,Pictures[1],Neighbor);
            book.Send(other.Source,StudioArea.Translation,rows[1].Id,Neighbor);
            book.Send(other.Source,StudioArea.Translation,"text-b",Neighbor);
            new CreativeStudioStore(Root).Save(book);
            Original = Directory.EnumerateFiles(Root,"*",SearchOption.AllDirectories)
                .ToDictionary(p=>p,p=>Hash(File.ReadAllBytes(p)));
        }

        public void Unchanged() => Check(Original.All(pair=>File.Exists(pair.Key)
            && Hash(File.ReadAllBytes(pair.Key))==pair.Value), "original file changed");
    }

    private static string Index(string file)
    {
        using var zip = ZipFile.OpenRead(file);
        using var reader = new StreamReader(zip.Entries.First().Open());
        return reader.ReadToEnd();
    }

    private static string Save(Sample sample, PortableArchive source, string name)
    {
        var file=sample.PathOf(name);
        source.Write(file);
        sample.Unchanged();
        return file;
    }

    private static void Preview(Sample s)
    {
        var library = PortableArchive.ForLibrary(s.Root);
        string[] expected = ["live","stored","removed",..s.Videos,..s.Pictures,"form-live","form-stored","form-removed",
            "job-live","job-stored","job-removed"];
        var shown = library.Rows().Where(r=>r.Area!="work").Select(r=>r.Id).ToArray();
        Console.WriteLine($"preview={shown.Length} reconnect={library.Disconnected} assets={library.Assets.Count(a=>!a.Folder)}");
        Check(shown.Order().SequenceEqual(expected.Order()) && library.Disconnected==15 &&
            library.Rows().Count(r=>r.NeedsConnection)==15 && library.Rows().Count(r=>r.Location==ArchiveLocation.Archived)==4
            && library.Rows().Count(r=>r.Location==ArchiveLocation.RecycleBin)==4, "shelf rows or reconnect owners missing");
        Check(PortableArchive.CurrentRows(s.Root).Where(r=>r.Area!="work").Select(r=>r.Id).Order().SequenceEqual(expected.Order()),
            "current library comparison skipped shelf");
    }

    private static void Library(Sample s)
    {
        var path = Save(s, PortableArchive.ForLibrary(s.Root),"all.laibackup");
        var archive = PortableArchive.Read(path);
        var copy = archive.Restore(s.Root);
        Check(!Index(path).Contains("PRIVATE_"), "connection, diagnostic, policy or job credential in full package");
        var chats = new ConversationSessionWorkspace();
        var chatStore = new ConversationSessionStore(Data(copy,"sessions.json"));
        Check(chatStore.LoadInto(chats).Restored && chats.Sessions.Single().Id=="live"
            && chats.Memory.Suppressed.Contains("GLOBAL_BLOCK"),"active chat or memory suppression lost");
        var films = new VideoSessionWorkspace();
        var video = new VideoSessionStore(Data(copy,"video-sessions.json"));
        Check(video.LoadInto(films).Restored && films.Sessions.Single().Id==s.Videos[0], "wrong live film");
        var pictures = new ImageSessionStore(copy);
        var images = pictures.Load();
        var jobs = new HanhuaJobStore(HanhuaJobStore.DefaultPath(copy)).Load().Jobs;
        var forms = new HanhuaSessionStore(Data(copy,"hanhua-sessions.json")).Load(jobs);
        Check(jobs.Count==3 && jobs.All(j=>!j.IsActive && j.ApiPolicy==null && j.ApiScopeId==null)
            && forms.Queue.Count==0 && forms.Workspace.Sessions.Single().Id=="form-live", "old job resurfaced");
        for (int i=1; i<=2; ++i)
        {
            var deleted=i==2;
            var id=deleted ? "removed" : "stored";
            var chat=chats.Shelved.Single(x=>x.Session.Id==id);
            var film=films.Shelved.Single(x=>x.Session.Id==s.Videos[i]);
            var image=images.Shelved.Single(x=>x.Session.Id==s.Pictures[i]);
            var form=forms.Workspace.Shelved.Single(x=>x.Session.Id=="form-"+id);
            Check(chat.Deleted==deleted && film.Deleted==deleted && image.Deleted==deleted && form.Deleted==deleted
                && chat.MovedAt==When && image.OlderImages==i, "shelf metadata changed");
            Check(chat.Session.ApiScopeId==null && chat.Session.History.Single().ApiScopeId==null
                && File.ReadAllText(chat.Session.DraftAttachmentPaths.Single())==chat.Session.DraftInput
                && chat.Session.DraftInput==(deleted?"OTHER_CHAT_C":"OTHER_CHAT_B"),"chat draft or source lost");
            Check(film.Session.SelectedVersion is {PromptId:null, Request.ApiOrigin.ScopeId:null} v
                && File.ReadAllText(v.OutputPath)=="OTHER_VIDEO_"+id && v.OutputPath.StartsWith(copy)
                && film.Session.ApiPending==null && film.Session.LastError==null,"remote video ID or stale media");
            Check(image.Session.Error==null && image.Session.ApiScopeId==null &&
                pictures.ReadOriginalAsync(image.Session).GetAwaiter().GetResult()!.SequenceEqual([..Png,(byte)i])
                && image.Session.Local!.ModifiedTicks==File.GetLastWriteTimeUtc(pictures.Output(image.Session.Id)).Ticks,
                "image receipt does not match the restored original");
            var translated=form.Session;
            Check(translated.JobId=="job-"+id && translated.Glossary=="OTHER_TERM_"+id
                && translated.ResultProgress is {Done:7,Total:10} && translated.Engine==HanhuaEngine.LocalQwen
                && translated.SourcePath.StartsWith(copy) && File.ReadAllBytes(Path.Combine(translated.SourcePath,"1.png"))[^1]==10+i
                && File.ReadAllBytes(Path.Combine(translated.ResultOutputPath!,"1.png"))[^1]==20+i,"shelved translation lost");
        }
        Check(File.Exists(pictures.AssetPath(s.HiddenMaterial))
            && !Directory.EnumerateFiles(copy,"*.exe",SearchOption.AllDirectories).Any(), "shelf material or executable scope");
        Check(chats.RestoreShelved("removed",()=>{chatStore.Save(chats);return true;})
            && films.RestoreShelved(s.Videos[2],()=>{video.Save(films);return true;})
            && images.RestoreShelved(s.Pictures[2],()=>{pictures.Save(images);return true;})
            && forms.Workspace.RestoreShelved("form-removed",()=>{
                new HanhuaSessionStore(Data(copy,"hanhua-sessions.json")).Save(forms.Workspace,[]); return true;
            }),"unable to recover from recycle bin");
        Check(chatStore.LoadInto(chats).Restored && chats.Find("removed")?.DraftInput=="OTHER_CHAT_C"
            && video.LoadInto(films).Restored && films.Find(s.Videos[2])?.DraftPrompt=="OTHER_VIDEO_removed"
            && pictures.Load().Sessions[0].Id==s.Pictures[2]
            && new HanhuaSessionStore(Data(copy,"hanhua-sessions.json")).Load(jobs).Workspace.Sessions
                .Single(f=>f.Id=="form-removed").Glossary=="OTHER_TERM_removed", "recovered edits lost on second open");
        s.Unchanged();
    }

    private static void Selection(Sample s)
    {
        var file = Save(s,PortableArchive.ForWork(s.Root,s.Work),"one.laipack");
        var index=Index(file);
        Check(!index.Contains("OTHER_") && !index.Contains("GLOBAL_BLOCK") && !index.Contains(s.Neighbor)
            && !index.Contains(s.Pictures[1]) && !index.Contains(s.Videos[2]),"work carried unrelated hidden records");
        var package=PortableArchive.Read(file);
        var copy=package.Restore(s.Root);
        var book=new CreativeStudioStore(copy).Load();
        var versions=book.Works.Single().Items;
        Check(versions.Count==2 && versions.Single(i=>i.Versions.Count==2).Versions.Select(v=>v.Source.Text)
                .SequenceEqual(["KEPT_INITIAL","KEPT_MANUSCRIPT"]) && versions.Any(i=>i.Latest.Source.Text=="KEPT_SECOND")
            && book.Translations.Single().Text=="KEPT_TRANSLATION" && book.Trips.Any(t=>t.Source.Text=="KEPT_EXCERPT")
            && !index.Contains("PRIVATE_") && package.Rows().Count()==6 && package.Disconnected==5, "work scope or manuscript lost");
        Check(new HanhuaJobStore(HanhuaJobStore.DefaultPath(copy)).Load().Jobs.Single().Id=="job-live","unselected job in work");
    }

    private static void Recipe(Sample s)
    {
        var file=Save(s,PortableArchive.ForImage(s.Root,s.Pictures[0],"local"),"one.lairecipe");
        var package=PortableArchive.Read(file);
        var copy=new ImageSessionStore(package.Restore(s.Root));
        Check(!Index(file).Contains("OTHER_") && !Index(file).Contains("PRIVATE_") && package.Assets.Count==1
            && copy.Load().Shelved.Count==0 && copy.Load().Sessions.Single().Draft=="KEPT_PICTURE",
            "recipe carried hidden records or lost the selected draft");
    }

    private static void Import(Sample s)
    {
        var selection=Save(s,PortableArchive.ForLibrary(s.Root).OnlyChats(["removed"]),"selected.laibackup");
        var selected=PortableArchive.Read(selection);
        Check(selected.Kind==ArchiveKind.History && selected.Rows().Single().Location==ArchiveLocation.RecycleBin &&
            selected.Assets.Single().Name=="removed.txt" && !Index(selection).Contains("GLOBAL_BLOCK"),"history wire projection");
        foreach (var source in new[]{ PortableArchive.History(Data(s.Root,"sessions.json")), PortableArchive.ForLibrary(s.Root) })
        {
            var package=source.OnlyChats(["live"]);
            var copy=package.Restore(s.Root);
            Check(package.Rows().Single().Id=="live" && package.Assets.Count==1 && package.Disconnected==1
                && !File.ReadAllText(Data(copy,"sessions.json")).Contains("OTHER_")
                && !File.ReadAllText(Data(copy,"sessions.json")).Contains("GLOBAL_BLOCK"),"history included an unselected chat or preference");
        }
    }

    private static void HiddenOnly(Sample s)
    {
        var file = Save(s, PortableArchive.ForWork(s.Root,s.Neighbor),"linked.laipack");
        var archive = PortableArchive.Read(file);
        var view = archive.Rows().ToArray();
        string[] linked = ["stored", s.Videos[1],s.Pictures[1],"form-stored"];
        Check(view.Where(r=>r.Location==ArchiveLocation.Archived).Select(r=>r.Id).Order().SequenceEqual(linked.Order())
            && view.Length==6 && archive.Disconnected==5 && !Index(file).Contains("OTHER_TERM_removed")
            && Index(file).Contains("KEPT_EXCERPT") && !Index(file).Contains("KEPT_MANUSCRIPT")
            && !Index(file).Contains("PRIVATE_"),"linked shelf selection or selected translation source lost");
        var copy=archive.Restore(s.Root);
        var chats=new ConversationSessionWorkspace();
        var films=new VideoSessionWorkspace();
        var images=new ImageSessionStore(copy).Load();
        var jobs=new HanhuaJobStore(HanhuaJobStore.DefaultPath(copy)).Load().Jobs;
        var forms=new HanhuaSessionStore(Data(copy,"hanhua-sessions.json")).Load(jobs);
        Check(new ConversationSessionStore(Data(copy,"sessions.json")).LoadInto(chats).Restored &&
            new VideoSessionStore(Data(copy,"video-sessions.json")).LoadInto(films).Restored &&
            chats.Sessions.Single().DraftInput=="" && films.Sessions.Single().DraftPrompt=="" &&
            images.Sessions.Single().State==ImageState.Draft && forms.Workspace.Sessions.Single().JobId==null &&
            jobs.Single().Id=="job-stored" && images.Shelved.Single().OlderImages==0 &&
            chats.RestoreShelved("stored",()=>true) && films.RestoreShelved(s.Videos[1],()=>true) &&
            images.RestoreShelved(s.Pictures[1],()=>true) && forms.Workspace.RestoreShelved("form-stored",()=>true),
            "linked shelf lost, misordered, promoted or reused as editor");
        foreach (var input in new[]{PortableArchive.History(Data(s.Root,"sessions.json")),PortableArchive.Read(s.PathOf("all.laibackup"))})
        {
            var one=input.OnlyChats(["removed"]);
            var target=one.Restore(s.Root);
            var store=new ConversationSessionStore(Data(target,"sessions.json"));
            Check(one.Rows().Single() is {Id:"removed",Location:ArchiveLocation.RecycleBin} && one.Disconnected==1 &&
                one.Assets.Single().Available==(input.Kind==ArchiveKind.Library) && store.LoadInto(chats).Restored &&
                chats.Shelved.Single().Session.DraftInput=="OTHER_CHAT_C" && chats.Sessions.Single().DraftInput=="" &&
                !File.ReadAllText(store.Path).Contains("OTHER_CHAT_B"), "history-only shelf lost or reactivated");
        }
    }

    private static void LegacyAndTemporary(Sample s)
    {
        var root=s.PathOf("legacy");
        Directory.CreateDirectory(Data(root,""));
        var path=Data(root,"sessions.json");
        File.WriteAllText(path,"""{"version":1,"activeId":"a","sessions":[{"id":"a","draftInput":"old"}]}""");
        File.WriteAllText(Data(root,"hanhua-sessions.json"),
            """{"version":0,"active_id":"draft","sessions":[{"Id":"draft","Title":"old","Kind":"image","SourcePath":"","Glossary":"manual"}],"shelved":[]}""");
        File.WriteAllText(Data(root,"image-sessions.json"),"{}");
        var legacy=Save(s,PortableArchive.ForLibrary(root),"legacy.laibackup");
        var copy=PortableArchive.Read(legacy).Restore(s.Root);
        Check(new HanhuaSessionStore(Data(copy,"hanhua-sessions.json")).Load([]).Workspace.Active.Glossary=="manual"
            && new ImageSessionStore(copy).Load().Active.State==ImageState.Draft
            && PortableArchive.History(path).Rows().Single().Id=="a","legacy or empty editor not supported");
        File.WriteAllText(path,"""
            {"version":1,"activeId":"tmp","sessions":[{"id":"a","draftInput":"old"},{"id":"tmp","temporary":true,"draftInput":"PRIVATE_TEMP"}],
             "shelved":[{"Session":{"id":"b","IsTemporary":true,"draftInput":"PRIVATE_ARCHIVED"},"Deleted":false,"MovedAt":"2026-12-30T00:00:00Z"},
                        {"Session":{"id":"c","draftInput":"PRIVATE_REMOVED"},"Deleted":true,"MovedAt":"2026-12-30T00:00:00Z","Temporary":true},
                        {"Session":{"id":"d","draftInput":"saved"},"Deleted":true,"MovedAt":"2026-12-30T00:00:00Z"}]}
            """);
        var saved=Save(s,PortableArchive.ForLibrary(root),"hidden.laibackup");
        Check(!Index(saved).Contains("PRIVATE_") && PortableArchive.History(path).Rows().Select(r=>r.Id).SequenceEqual(["a","d"]) &&
            PortableArchive.CurrentRows(root).Where(r=>r.Area=="chat").Select(r=>r.Id).SequenceEqual(["a","d"]),
            "temporary material persisted or saved copy vanished");
    }

    // Rewrite the manifest and its digest together. Corrupting the checksum alone
    // would never exercise the checks on ownership, shelf state or references.
    internal static string Rewrite(string source, string tag, Action<JsonObject> change)
    {
        using var original = ZipFile.OpenRead(source);
        var manifest=JsonNode.Parse(Index(source))!.AsObject();
        change(manifest);
        var bytes=JsonSerializer.SerializeToUtf8Bytes(manifest);
        var name=Path.Combine(Path.GetDirectoryName(source)!,"test-"+tag+Path.GetExtension(source));
        using var target=ZipFile.Open(name,ZipArchiveMode.Create);
        using (var entry=target.CreateEntry("index/"+Hash(bytes)+".json").Open()) entry.Write(bytes);
        foreach (var item in original.Entries.Skip(1))
        {
            using var output=target.CreateEntry(item.FullName).Open();
            using var input=item.Open();
            input.CopyTo(output);
        }
        return name;
    }

    private static void Markers(Sample s)
    {
        static JsonNode FileOf(JsonObject m,string name) => m["documents"]![name+".json"]!;
        static JsonNode Chat(JsonObject m) => FileOf(m,"sessions")["shelved"]![0]!;
        static JsonNode Pic(JsonObject m) => FileOf(m,"image-sessions")["shelved"]![0]!;
        var all=s.PathOf("all.laibackup");
        var work=s.PathOf("one.laipack");
        var recipe=s.PathOf("one.lairecipe");
        var ok=Rewrite(all,"rename",m=>Chat(m)["Session"]!["title"]="safe edit");
        Check(PortableArchive.Read(ok).Rows().Any(r=>r.Title=="safe edit"),"ordinary revised title rejected");
        var accepted = new List<string>();
        var guards=0;
        void Reject(string name,Action<JsonObject> edit,string? input=null)
        {
            var corrupted=Rewrite(input??all,name,edit);
            ++guards;
            try { PortableArchive.Read(corrupted); accepted.Add(name); }
            catch (Exception e) when (e is InvalidDataException or IOException or JsonException) { }
            catch (Exception e) { accepted.Add(name+"-unexpected-"+e.GetType().Name); }
        }
        Reject("temp",m=>Chat(m)["Session"]!["isTemporary"]=true);
        Reject("temp-wrapper",m=>Chat(m)["temporary"]=true);
        Reject("temp-live",m=>FileOf(m,"sessions")["sessions"]![0]!["Temporary"]=true);
        Reject("wrong-shelf",m=>FileOf(m,"hanhua-jobs")["shelved"]=new JsonArray(Chat(m).DeepClone()));
        Reject("flat-delete",m=>FileOf(m,"sessions")["sessions"]![0]!["deleted"]=true);
        Reject("duplicate",m=>Chat(m)["Session"]!["id"]="live");
        Reject("spoofed-hidden",m=>Chat(m)["session"]=new JsonObject { ["id"]="other" });
        Reject("untyped-delete",m=>Chat(m)["Deleted"]="false");
        Reject("no-move",m=>Chat(m).AsObject().Remove("MovedAt"));
        Reject("position",m=>Pic(m)["olderImages"]=-1);
        Reject("same-position",m=>Pic(m)["olderImages"]=2);
        Reject("active-hidden",m=>FileOf(m,"image-sessions")["activeId"]=s.Pictures[1]);
        Reject("scope",m=>Chat(m)["Session"]!["apiScopeId"]="PRIVATE_SCOPE");
        Reject("pending",m=>FileOf(m,"video-sessions")["shelved"]![0]!["session"]!["apiPending"]=new JsonObject());
        Reject("policy",m=>FileOf(m,"hanhua-jobs")["jobs"]![0]!["api_policy"]=new JsonObject());
        Reject("memory",m=>Chat(m)["Session"]!["memosSessionId"]="PRIVATE_MEMORY");
        Reject("resume",m=>FileOf(m,"video-sessions")["shelved"]![0]!["session"]!["versions"]![0]!["request"]!["resumeRequested"]=true);
        Reject("provider-id",m=>FileOf(m,"video-sessions")["shelved"]![0]!["session"]!["versions"]![0]!["promptId"]="api-PRIVATE_TASK");
        Reject("wrong-video-owner",m=>FileOf(m,"video-sessions")["shelved"]![0]!["session"]!["versions"]![0]!["request"]!["sessionId"]=s.Videos[2]);
        Reject("dead-task",m=>FileOf(m,"hanhua-jobs")["jobs"]![0]!["work_path"]="ref:0");
        Reject("runnable",m=>FileOf(m,"hanhua-jobs")["jobs"]![0]!["status"]="queued");
        Reject("new-claim",m=>FileOf(m,"hanhua-sessions")["shelved"]![0]!["Session"]!["IsUnsubmittedDraft"]=true);
        Reject("queue",m=>FileOf(m,"hanhua-sessions")["queue"]=new JsonArray(new JsonObject { ["SessionId"]="form-live" }));
        Reject("unsolicited",m=>FileOf(m,"sessions")["shelved"]=new JsonArray(new JsonObject
            { ["Session"]=new JsonObject {["id"]="other",["draftInput"]="unrelated"},["Deleted"]=true,["MovedAt"]=When }),work);
        Reject("unowned-job",m=>FileOf(m,"hanhua-jobs")["jobs"]![0]!["id"]="alien",work);
        Reject("wrong-work",m=>FileOf(m,"creative-studio")["trips"]![0]!["workId"]=s.Neighbor,work);
        Reject("wrong-kind",m=>m["kind"]="Library",recipe);
        Reject("extra-picture",m=>FileOf(m,"image-sessions")["shelved"]=new JsonArray(new JsonObject
            { ["session"]=new JsonObject {["id"]=Guid.NewGuid().ToString("N")},["deleted"]=true,["movedAt"]=When }),recipe);
        Reject("material",m=>{
            var asset=m["assets"]!.AsArray().Single(a=>a!["name"]!.GetValue<string>()=="stored.txt")!;
            asset["name"]="unowned.png"; asset["material"]=true;
        });
        Reject("folder",m=>{
            var asset=m["assets"]!.AsArray().Single(a=>a!["name"]!.GetValue<string>()=="stored.txt")!;
            var path=Chat(m)["Session"]!["draftAttachmentPaths"]![0]!.GetValue<string>();
            var form=FileOf(m,"hanhua-sessions")["shelved"]![0]!["Session"]!;
            var swap=form["SourcePath"]!.GetValue<string>();
            Chat(m)["Session"]!["draftAttachmentPaths"]![0]=swap;
            form["SourcePath"]=path;
            Check(asset["folder"]!.GetValue<bool>()==false,"invalid tamper fixture");
        });
        Reject("changed-hidden-image",m=>Pic(m)["session"]!["local"]!["sha256"]=new string('0',64));
        Reject("renamed-asset",m=>m["assets"]!.AsArray().Single(a=>a!["material"]!.GetValue<bool>())!["name"]="unrelated.png");
        Reject("second-length",m=>{
            var assets=m["assets"]!.AsArray();
            var alias=assets.Single(a=>a!["name"]!.GetValue<string>()=="stored.txt")!.DeepClone();
            alias["bytes"]=alias["bytes"]!.GetValue<long>()+1;
            Chat(m)["Session"]!["draftAttachmentPaths"]!.AsArray().Add("ref:"+assets.Count);
            assets.Add(alias);
        });
        Reject("orphan-connection",m=>m["connections"]![0]!["id"]="outside");
        Reject("duplicate-connection",m=>m["connections"]!.AsArray().Add(m["connections"]![0]!.DeepClone()));
        Console.WriteLine($"read guards={guards} accepted=[{string.Join(",",accepted)}]");
        Check(accepted.Count==0,"forged scope or marker accepted");
    }

    private static void MissingAndProof(Sample s)
    {
        var root=s.PathOf("proof");
        var originals=Directory.CreateDirectory(s.PathOf("originals")).FullName;
        var store=new ImageSessionStore(root);
        var images=new ImageWorkspace();
        var canvas=store.Import(images,Png,320,256,"canvas",ImageOrigin.Disk);
        byte[] finished=[..Png,7], mask=[..Png,8], raw=[..Png,9], reference=[..Png,10];
        var picture=store.Import(images,finished,320,256,"proof",ImageOrigin.Disk);
        picture.Local=null;
        picture.ApiReceipt="API PRIVATE_RECEIPT";
        picture.Plan=picture.DraftPlan=new() { Canvas=new(canvas.Id,Hash(Png)),Area=new([]),
            Materials=[new(Guid.NewGuid().ToString("N"),"reference",MaterialKind.Person,Hash(reference))] };
        picture.Result=new(5,2,Hash(finished),finished.Length) { ApiEditProof=new(Hash(mask),Hash(raw),1024,50,0) };
        File.WriteAllBytes(Path.ChangeExtension(store.Output(picture.Id),".mask.png"),mask);
        File.WriteAllBytes(Path.ChangeExtension(store.Output(picture.Id),".raw.png"),Png);
        File.WriteAllBytes(Path.Combine(originals,"new-name.png"),raw);
        File.WriteAllBytes(Path.Combine(originals,"ref.png"),reference);
        Check(images.ShelveActive(picture.Id,true,()=>true),"hide proof fixture");
        store.Save(images);
        var file=Save(s,PortableArchive.ForLibrary(root),"proof.laibackup");
        var archive=PortableArchive.Read(file);
        Check(archive.Assets.Count==5 && archive.Assets.Single(a=>a.State==AssetState.Missing).Sha256==Hash(reference)
            && archive.Assets.Single(a=>a.State==AssetState.Changed).Sha256==Hash(raw)
            && archive.Assets.Any(a=>a.Available && a.Sha256==Hash(mask))
            && !Index(file).Contains("PRIVATE_"),"shelved proof or missing counts wrong");
        var found=archive.Reconnect(originals);
        var target=new ImageSessionStore(found.Restore(s.Root));
        var hidden=target.Load().Shelved.Single();
        Check(found.Assets.Count(a=>a.State==AssetState.Reconnected)==2 && hidden.Deleted &&
            File.ReadAllBytes(Path.ChangeExtension(target.Output(picture.Id),".raw.png")).SequenceEqual(raw) &&
            File.ReadAllBytes(target.AssetPath(Hash(reference))).SequenceEqual(reference) &&
            File.ReadAllBytes(Path.ChangeExtension(store.Output(picture.Id),".raw.png")).SequenceEqual(Png),
            "relink wrote the wrong image or modified the source");
    }

    private static void Interrupted(Sample s)
    {
        var root=s.PathOf("interrupted");
        var store=new ImageSessionStore(root);
        var images=new ImageWorkspace();
        var batch=Guid.NewGuid().ToString("N");
        var tasks=Enumerable.Range(1,3).Select(i=>{
            var task=store.Import(images,[..Png,(byte)i],320,256,"page",ImageOrigin.Disk);
            task.BatchId=batch; task.BatchIndex=i; task.BatchSize=4;
            task.ApiSubmissionStartedAt=When;
            if(i<3) task.ApiResponseReceivedAt=When;
            task.ApiScopeId="PRIVATE_API";
            task.ApiReceipt="API PRIVATE_PROVIDER";
            return task;
        }).ToArray();
        var third=tasks[2];
        third.PreviewSha256=third.PictureHash;
        third.Local=null;
        third.State=ImageState.Interrupted;
        third.Draft="manual";
        third.UnsentContinuationId=Guid.NewGuid().ToString("N");
        Check(images.ShelveActive(third.Id,false,()=>true),"hide unknown batch");
        store.Save(images);
        var source=Directory.CreateDirectory(Path.Combine(root,"input")).FullName;
        File.WriteAllBytes(Path.Combine(source,"7.png"),Png);
        var runtime=Path.Combine(root,"trace.txt");
        File.WriteAllText(runtime,"PRIVATE_TRACE");
        var job=new HanhuaJob("old",HanhuaKind.Image,HanhuaEngine.Aliyun,HanhuaPhase.Translate,HanhuaJobStatus.Interrupted,
            source,runtime,null,7,10,"PRIVATE_LOG",null,When,When) { ApiScopeId="PRIVATE_SCOPE", CoverageRunId="PRIVATE_TRACE" };
        new HanhuaJobStore(HanhuaJobStore.DefaultPath(root)).Upsert(job);
        var forms=HanhuaSessionWorkspace.FromJobs([job]);
        Check(forms.ShelveActive(job.Id,true,()=>true),"hide translation fixture");
        new HanhuaSessionStore(Data(root,"hanhua-sessions.json")).Save(forms,[]);
        var file=Save(s,PortableArchive.ForLibrary(root),"interrupted.laibackup");
        var archived=PortableArchive.Read(file);
        var copy=archived.Restore(s.Root);
        var restoredImages=new ImageSessionStore(copy);
        var workspace=restoredImages.Load();
        var last=workspace.Shelved.Single().Session;
        var steps=workspace.Sessions.Concat(workspace.Shelved.Select(r=>r.Session)).Where(r=>r.BatchId==batch).ToArray();
        var saved=steps.Count(t=>t.State==ImageState.Completed &&
            restoredImages.ReadOriginalAsync(t).GetAwaiter().GetResult()?.SequenceEqual([..Png,(byte)t.BatchIndex])==true);
        var received=steps.Count(t=>t.ApiResponseReceivedAt!=null);
        var unknown=steps.Count(t=>t.ApiSubmissionStartedAt!=null && t.ApiResponseReceivedAt==null);
        var unsent=last.BatchSize-steps.Max(t=>t.BatchIndex);
        Check(last is {State:ImageState.Interrupted,BatchIndex:3,BatchSize:4,ApiScopeId:null,UnsentContinuationId:null,
            ApiSubmissionStartedAt:not null,ApiResponseReceivedAt:null,Draft:"manual"} &&
            steps.Length==3 && saved==2 && received==2 && unknown==1 && unsent==1 &&
            workspace.BeginNext(workspace.Sessions.Single(i=>i.BatchIndex==2))==null &&
            workspace.RestoreShelved(last.Id,()=>true) && workspace.ContinueUnsent(last)==null, "ambiguous third request retried");
        var old=new HanhuaJobStore(HanhuaJobStore.DefaultPath(copy)).Load().Jobs.Single();
        var restored=new HanhuaSessionStore(Data(copy,"hanhua-sessions.json")).Load([old]);
        var held=restored.Workspace.Shelved.Single().Session;
        var next=new HanhuaQueuedStart(held.Id,held.SourcePath,held.Kind,held.Engine,false).PrepareQueue(old);
        Check(restored.Workspace.RestoreShelved(held.Id,()=>true),"restore interrupted editor");
        var draft=restored.Workspace.CreateContinuation(held.Id);
        Check(draft.JobId==null && draft.Id!=held.Id && draft.SourcePath==held.SourcePath && draft.ApiScopeId==null &&
            draft.ResultStatus==null && draft.ResultProgress==null && HanhuaSessionWorkspace.RestoredResult(draft)==null,
            "new editor inherited an old request");
        Console.WriteLine($"image saved={saved} received={received} unknown={unknown} unsent={unsent} translation={old.Done}/{old.Total} pending={restored.Queue.Count} old-id-reused={old.Id==next.Job.Id}");
        Console.WriteLine($"manual restart handoff: same-source={HanhuaCatchUp.SameSource(old.SourcePath,held.SourcePath)} CanResume={old.CanResume} WorkPath={old.WorkPath!=null}");
        Check(job.CanResume && HanhuaCatchUp.SameSource(old.SourcePath,held.SourcePath) && !old.CanResume
            && HanhuaSessionWorkspace.RestoredResult(held) is { CanResume: false, Done: 7, Total: 10 }
            && !HanhuaCatchUp.CanCatchUp(old) && old.CoverageRunId == null
            && !old.CanRestartInPlace(null) && HanhuaCatchUp.ExecutionId(old,null,old.Id,null) == null
            && job.CanRestartInPlace(job.ApiScopeId) && !job.CanRestartInPlace("other")
            && !held.WithJobReceipt(job).ResultHistoryOnly,
            "copied history resumed a foreign operation or retained a reference to its coverage");
        Check(old is {Status:HanhuaJobStatus.Interrupted,Done:7,Total:10,ApiScopeId:null,WorkPath:null} &&
            held.ResultProgress is {Done:7,Total:10,WorkPath:null} && restored.Queue.Count==0 &&
            next.Request.ResumeJobId==null && next.Job.Id!=old.Id && next.Job.Done==0 &&
            !archived.Assets.Any(a=>a.Name=="trace.txt"), "stale job path or new queue claimed an old receipt");
    }

    private static void Exclusions(Sample s)
    {
        var root=s.PathOf("private");
        Directory.CreateDirectory(Data(root,""));
        var logs=Directory.CreateDirectory(Path.Combine(root,"logs")).FullName;
        var models=Directory.CreateDirectory(Path.Combine(root,"models")).FullName;
        var privateFiles=new[]{Path.Combine(logs,"trace.txt"),Path.Combine(models,"weights.csv"),
            Data(root,"chat-api.bin"), Path.Combine(root,"game.exe")};
        foreach (var p in privateFiles) File.WriteAllText(p,"PRIVATE_LOCAL");
        var game=Path.Combine(root,"readme.txt");
        File.WriteAllText(game,"PRIVATE_GAME");
        File.WriteAllText(Data(root,"sessions.json"),JsonSerializer.Serialize(new {
            version=1, activeId="a", sessions=new[]{new{id="a"}}, shelved=new[] {
                new HistoryEntry<object>(new{id="b",draftAttachmentPaths=privateFiles},true,When)
            }
        }));
        var forms=new HanhuaSessionWorkspace();
        forms.ReplaceAll([new("game","draft",game,HanhuaKind.Game,HanhuaEngine.LocalQwen,null),
            new("pic","draft",Path.Combine(root,"lost-pages"),HanhuaKind.Image,HanhuaEngine.LocalQwen,null)],"game");
        Check(forms.ShelveActive("game",true,()=>true) && forms.ShelveActive("pic",false,()=>true),"hide private fixture");
        new HanhuaSessionStore(Data(root,"hanhua-sessions.json")).Save(forms,[]);
        var saved=Save(s,PortableArchive.ForLibrary(root),"excluded.laibackup");
        var archive=PortableArchive.Read(saved);
        Console.WriteLine($"excluded={archive.Assets.Count(a=>a.State==AssetState.Excluded)} missing={archive.Assets.Count(a=>a.State==AssetState.Missing)} carried={archive.TotalBytes}");
        Check(archive.TotalBytes==0 && archive.Assets.Count(a=>a.State==AssetState.Excluded)==5 &&
            archive.Assets.Single(a=>a.State==AssetState.Missing).Name=="lost-pages","unexpected game, model, log or lost folder");
    }

    private static void Ownership(Sample s)
    {
        var root=s.PathOf("owners");
        Directory.CreateDirectory(Data(root,""));
        var other=Path.Combine(root,"other.png");
        var waiting=Path.Combine(root,"queued.png");
        File.WriteAllBytes(other,[..Png,55]);
        File.WriteAllBytes(waiting,[..Png,66]);
        var jobs=new HanhuaJobStore(HanhuaJobStore.DefaultPath(root));
        var job=new HanhuaJob("ticket",HanhuaKind.Image,HanhuaEngine.Aliyun,HanhuaPhase.Ocr,
            HanhuaJobStatus.Queued,waiting,null,null,0,10,"PRIVATE_MESSAGE",null,When,When)
            { ApiScopeId="PRIVATE_SCOPE", ApiPolicy=new(8,"PRIVATE_DOMAIN",[]) };
        jobs.Upsert(job);
        jobs.Upsert(job with {Id="new", SourcePath=other, Status=HanhuaJobStatus.Succeeded, Done=10});
        var ws=new HanhuaSessionWorkspace();
        var owner=HanhuaSessionWorkspace.FromJob(job) with {Id="owner", Glossary="OTHER_OWNER_EDIT"};
        var peer=new HanhuaSession("peer","同名","",HanhuaKind.Image,HanhuaEngine.LocalQwen,job.Id,When,"KEPT_PEER");
        var fresh=peer with { Id="new", JobId=null, Glossary="KEPT_NEW", IsUnsubmittedDraft=true };
        var alien=peer with { Id="text", SourcePath=other, JobId="new", Glossary="OTHER_FORM" };
        ws.ReplaceAll([peer,fresh,owner,alien],alien.Id);
        Check(ws.ShelveActive(alien.Id,true,()=>true),"hide equal-name form");
        var queue=new HanhuaQueuedStart(owner.Id,waiting,job.Kind,job.Engine,false,"OTHER_SUBMITTED")
            {ApiScopeId=job.ApiScopeId, ApiPolicy=job.ApiPolicy};
        Check(ws.JobIdFor(peer,[queue])==null && ws.JobIdFor(owner,[queue])==job.Id,"wrong baseline owner");
        new HanhuaSessionStore(Data(root,"hanhua-sessions.json")).Save(ws,[queue]);
        var book=new CreativeStudio();
        var work=book.NewWork("同名");
        var note=book.WriteNote(work.Id,StudioKind.Passage,"原稿","KEPT_TEXT");
        book.Translations.Add(new("text",note.Source,"en","KEPT_TEXT_TRANSLATION",When));
        book.Translations.Add(new("peer",note.Source,"en","OTHER_TRANSLATION",When));
        book.Send(note.Source,StudioArea.Translation,"text",work.Id);
        foreach (var id in new[]{"new","peer"})
            book.Keep(work.Id,StudioKind.Line,id,new(StudioArea.Translation,id,"art","v1",id));
        new CreativeStudioStore(root).Save(book);
        var workFile=Save(s,PortableArchive.ForWork(root,work.Id),"owners.laipack");
        var library=Save(s,PortableArchive.ForLibrary(root),"owners.laibackup");
        var package=PortableArchive.Read(workFile);
        var copy=PortableArchive.Read(library).Restore(s.Root);
        var receipts=new HanhuaJobStore(HanhuaJobStore.DefaultPath(copy)).Load().Jobs;
        var forms=new HanhuaSessionStore(Data(copy,"hanhua-sessions.json")).Load(receipts);
        var received=forms.Workspace.Sessions.Single(f=>f.Id==owner.Id);
        var attached=forms.Workspace.Sessions.Single(f=>f.Id==peer.Id).JobId;
        var wrong=package.Rows().Where(r=>r.Area=="job").Count();
        Console.WriteLine($"work receipts={wrong} unrelated payloads={package.Assets.Count} old claim={attached??"none"}");
        Check(!Index(workFile).Contains("OTHER_") && !Index(workFile).Contains("PRIVATE_") &&
            Index(workFile).Contains("KEPT_TEXT_TRANSLATION") && Index(workFile).Contains("KEPT_PEER")
            && package.Assets.Count==0 && wrong==0 && package.Rows().Count()==3 && attached==null &&
            received.Glossary=="OTHER_SUBMITTED" && received.JobId=="ticket" && !receipts.Any(j=>j.IsActive)
            && forms.Workspace.Sessions.Any(f=>f.IsUnsubmittedDraft && f.Id!=owner.Id && f.JobId==null && f.Glossary=="OTHER_OWNER_EDIT")
            && forms.Queue.Count==0 && forms.Workspace.Sessions.Single(f=>f.Id=="new").JobId==null &&
            forms.Workspace.Shelved.Single().Session.JobId=="new" && !Index(library).Contains("PRIVATE_"),
            "text vs image ID collision, stale peer or queued ownership leak");
    }

    private static void WaitingDraft(Sample s)
    {
        var root=s.PathOf("queue-edit");
        Directory.CreateDirectory(Data(root,""));
        var a=Path.Combine(Directory.CreateDirectory(Path.Combine(root,"one")).FullName,"page.png");
        var b=Path.Combine(Directory.CreateDirectory(Path.Combine(root,"two")).FullName,"page.png");
        byte[] first=[..Png,1], second=[..Png,2];
        File.WriteAllBytes(a,first);
        File.WriteAllBytes(b,second);
        var job=new HanhuaJob("a1b2c3d4e5f6",HanhuaKind.Image,HanhuaEngine.LocalQwen,HanhuaPhase.Ocr,
            HanhuaJobStatus.Queued,a,null,null,0,1,null,null,When,When);
        new HanhuaJobStore(HanhuaJobStore.DefaultPath(root)).Upsert(job);
        var tasks=HanhuaSessionWorkspace.FromJobs([job]);
        var row=tasks.Active;
        var request=new HanhuaQueuedStart(row.Id,a,job.Kind,job.Engine,false,"ONLY_FIRST");
        tasks.Remember(row with {SourcePath=b,Glossary="PRIVATE_SECOND"});
        var forms=Data(root,"hanhua-sessions.json");
        var store=new HanhuaSessionStore(forms);
        store.Save(tasks,[request]);
        var baseline=File.ReadAllBytes(forms);
        var studio=new CreativeStudio();
        var work=studio.NewWork("cover");
        var source=studio.WriteNote(work.Id,StudioKind.Passage,"reference","first");
        studio.Send(source.Source,StudioArea.Translation,row.Id,work.Id);
        new CreativeStudioStore(root).Save(studio);
        void Single(string file)
        {
            var selected=Save(s,PortableArchive.ForWork(root,work.Id),file);
            var package=PortableArchive.Read(selected);
            Console.WriteLine($"single {file} first={Index(selected).Contains("ONLY_FIRST")} other={Index(selected).Contains("PRIVATE_SECOND")} assets={package.Assets.Count}");
            Check(Index(selected).Contains("ONLY_FIRST") && !Index(selected).Contains("PRIVATE_SECOND")
                && package.Assets.Any(x=>x.Sha256==Hash(first)) && !package.Assets.Any(x=>x.Sha256==Hash(second)),
                "an unsubmitted editor was exported in place of the linked queue record");
        }
        Single("before.laipack");
        var copy=PortableArchive.ForLibrary(root).Restore(s.Root);
        var old=new HanhuaJobStore(HanhuaJobStore.DefaultPath(copy)).Load().Jobs;
        var imported=new HanhuaSessionStore(Data(copy,"hanhua-sessions.json")).Load(old);
        var main=imported.Workspace.Sessions.Single(t=>t.Id==row.Id);
        var edit=imported.Workspace.Sessions.Single(t=>t.Id!=row.Id);
        Check(main.Glossary=="ONLY_FIRST" && edit.Glossary=="PRIVATE_SECOND" && edit.IsUnsubmittedDraft &&
            edit.JobId==null && File.ReadAllBytes(main.SourcePath).SequenceEqual(first)
            && File.ReadAllBytes(edit.SourcePath).SequenceEqual(second) && imported.Queue.Count==0
            && old.All(j=>!j.IsActive) && baseline.SequenceEqual(File.ReadAllBytes(forms)),
            "library backup discarded one side of a waiting draft, replayed, or changed the original");
        tasks.SeparateQueuedDraft(request);
        store.Save(tasks,[]);
        Single("after.laipack");
    }

    private static void SelectedRecipe(Sample s)
    {
        var root=s.PathOf("recipe-links");
        var store=new ImageSessionStore(root);
        var photos=new ImageWorkspace();
        var other=store.Import(photos,Png,320,256,"other",ImageOrigin.Disk);
        var kept=store.Import(photos,[..Png,2],320,256,"chosen",ImageOrigin.Disk);
        kept.ChatSource=new("other-chat","other",0,null,"user","OTHER_CHAT_REFERENCE","digest","purpose");
        kept.ParentId=other.Id;
        kept.Draft="KEPT_MANUAL";
        var prior=store.KeepAsset([..Png,3]);
        var m=new ImageMaterial(Guid.NewGuid().ToString("N"),"OTHER_UNDO",MaterialKind.Scene,prior);
        photos.StudioRepairs=new() { [kept.Id]=new("OTHER_TRIP",kept.Id,"OTHER_REPAIR",new(){Materials=[m]},"","manual",new(),true) };
        photos.InspirationId=other.Id;
        photos.Choice[other.Frame]=other.Id;
        Check(photos.Select(other.Id) && photos.ShelveActive(other.Id,true,()=>true),"linked image fixture");
        store.Save(photos);
        var file=Save(s,PortableArchive.ForImage(root,kept.Id,"local"),"standalone.lairecipe");
        var selected=PortableArchive.Read(file);
        var restored=new ImageSessionStore(selected.Restore(s.Root)).Load();
        Check(selected.Assets.Count==1 && !Index(file).Contains(other.Id) && !Index(file).Contains("OTHER_")
            && restored.Active.Draft=="KEPT_MANUAL" && restored.InspirationId==null &&
            restored.Active.ChatSource==null && restored.Active.ParentId==null, "standalone image kept stale links");
        var library=PortableArchive.ForLibrary(root);
        Check(library.Assets.Count==3 && new ImageSessionStore(library.Restore(s.Root)).Load()
            .StudioRepairs![kept.Id].Before=="OTHER_REPAIR","full-library undo erased");
    }

    private static void Targets(Sample s)
    {
        var root=s.PathOf("targets");
        var pictures=new ImageSessionStore(root);
        var images=new ImageWorkspace();
        var remote=new ImageGenerationSettings(3072,2048);
        var draft=images.NewDraft();
        draft.ApiScopeId="PRIVATE_PARKED";
        draft.DraftSettings=draft.Settings=remote;
        draft.Draft="unsent";
        draft.DraftCount=3;
        Check(images.ShelveActive(draft.Id,true,()=>true),"target switch fixture");
        pictures.Save(images);
        var movie=VideoSession.Create();
        movie.ApiScopeId="PRIVATE_PARKED";
        movie.JobOverrides=new() { Width=1920,Height=1088 };
        movie.InactiveParameters=new(new(){ Width=640,Height=480 });
        var films=new VideoSessionWorkspace();
        films.ReplaceAll([movie],movie.Id);
        Check(films.ShelveActive(movie.Id,false,()=>true),"video target fixture");
        new VideoSessionStore(Data(root,"video-sessions.json")).Save(films);
        var exported=Save(s,PortableArchive.ForLibrary(root),"parked.laibackup");
        var copy=PortableArchive.Read(exported).Restore(s.Root);
        var image=new ImageSessionStore(copy).Load().Shelved.Single().Session;
        Check(!Index(exported).Contains("PRIVATE_") && image.ApiScopeId==null && image.InactiveParameters?.Settings==remote
            && image.InactiveParameters.Count==3 && image.DraftSettings.IsValid && image.Draft=="unsent"
            && image.ApiSubmissionStartedAt==null && image.ApiResponseReceivedAt==null && image.ApiReceipt==null,
            "changed parameters or false receipt for unsent image");
        Check(new VideoSessionStore(Data(copy,"video-sessions.json")).LoadInto(films).Restored &&
            films.Shelved.Single().Session is {ApiScopeId:null,JobOverrides.Width:640,InactiveParameters.Values.Width:1920},
            "parked video parameters lost or activated on wrong target");
    }

    private static void OlderDetached(Sample s)
    {
        // v1 stored an excluded placeholder for an external work folder. It
        // counts as omitted, never a resumable local checkpoint in the copy.
        var old=Rewrite(s.PathOf("all.laibackup"),"old-folder",m=>{
            var i=m["assets"]!.AsArray().Count;
            m["assets"]!.AsArray().Add(new JsonObject {
                ["name"]="workspace", ["bytes"]=0, ["state"]="Excluded"
            });
            var forms=m["documents"]!["hanhua-sessions.json"]!;
            forms["sessions"]![0]!["ResultProgress"]!["WorkPath"]="ref:"+i;
            foreach (var job in m["documents"]!["hanhua-jobs.json"]!["jobs"]!.AsArray())
                job!["work_path"]="ref:"+i;
        });
        var copy=PortableArchive.Read(old).Restore(s.Root);
        var jobs=new HanhuaJobStore(HanhuaJobStore.DefaultPath(copy)).Load().Jobs;
        var forms=new HanhuaSessionStore(Data(copy,"hanhua-sessions.json")).Load(jobs);
        Check(jobs.Count==3 && jobs.All(j=>j.WorkPath==null) &&
            forms.Workspace.Active.ResultProgress is {Done:7,Total:10,WorkPath:null},"legacy placeholder became a checkpoint");
    }

    private static void Cancel(Sample s)
    {
        var noMedia=s.PathOf("no-media");
        Directory.CreateDirectory(Data(noMedia,""));
        File.WriteAllText(Data(noMedia,"sessions.json"),"""{"sessions":[{"id":"only","draftInput":"saved"}]}""");
        var package=Save(s,PortableArchive.ForLibrary(noMedia),"tiny.laibackup");
        var regular=PortableArchive.ForLibrary(s.Root);
        var target=s.PathOf("cancel.laibackup");
        var directory=Directory.CreateDirectory(s.PathOf("cancelled")).FullName;
        var token=new CancellationToken(true);
        static void Cancelled(Action attempt)
        {
            try { attempt(); }
            catch (OperationCanceledException) { return; }
            throw new InvalidDataException("cancel silently ignored");
        }
        Cancelled(()=>regular.Write(target,token));
        Cancelled(()=>regular.Restore(directory,token));
        Check(!File.Exists(target) && !Directory.EnumerateFiles(s.Root,"*.partial").Any() &&
            !Directory.EnumerateFileSystemEntries(directory).Any(),"cancel published a partial copy");
        Cancelled(()=>PortableArchive.Read(package,token));
        Cancelled(()=>PortableArchive.ForLibrary(noMedia,token));
    }

    private static void BoardLinks(Sample s)
    {
        var root=s.PathOf("board");
        var store=new ImageSessionStore(root);
        var images=new ImageWorkspace();
        var first=store.Import(images,Png,320,256,"active",ImageOrigin.Disk);
        var original=store.Import(images,[..Png,1],320,256,"reference",ImageOrigin.Disk);
        var sibling=store.Import(images,[..Png,2],320,256,"foreign",ImageOrigin.Disk);
        foreach (var i in new[]{original,sibling}) i.SeriesId=i.FrameId=first.Id;
        first.DraftPlan=new() {Canvas=new(original.Id,original.PictureHash!)};
        original.Draft="OTHER_BOARD_ORIGINAL";
        sibling.Draft="OTHER_BOARD_SIBLING";
        images.Choice[first.Frame]=sibling.Id;
        Check(images.ShelveActive(sibling.Id,true,()=>true) && images.Select(original.Id) &&
            images.ShelveActive(original.Id,false,()=>true),"shared board setup");
        var book=new CreativeStudio();
        var work=book.NewWork("同名");
        var note=book.WriteNote(work.Id,StudioKind.Passage,"原稿","manual");
        var trip=book.Send(note.Source,StudioArea.Image,first.Frame,work.Id);
        images.StudioRepairs=new() {
            [first.Id]=new(trip.Id,first.Id,"KEPT_BEFORE",first.Plan,"","manual",first.DraftPlan,true),
            [sibling.Id]=new(trip.Id,sibling.Id,"OTHER_REPAIR",first.Plan,"","",first.Plan,true) };
        store.Save(images);
        new CreativeStudioStore(root).Save(book);
        var file=Save(s,PortableArchive.ForWork(root,work.Id),"board.laipack");
        var package=PortableArchive.Read(file);
        var target=new ImageSessionStore(package.Restore(s.Root));
        var view=target.Load();
        Check(package.Assets.Count==2 && !Index(file).Contains("OTHER_") && !Index(file).Contains(sibling.Id)
            && view.Shelved.Count==0 && view.StudioRepairs!.Single().Value.Before=="KEPT_BEFORE"
            && File.ReadAllBytes(target.Output(original.Id)).SequenceEqual([..Png,(byte)1]),"canvas dragged in another edit or lost bytes");
        book.Keep(work.Id,StudioKind.Picture,"选定版本",new(StudioArea.Image,first.Frame,"draft/"+original.Id,"v","chosen"));
        new CreativeStudioStore(root).Save(book);
        var direct=Save(s,PortableArchive.ForWork(root,work.Id),"version.laipack");
        var picked=PortableArchive.Read(direct);
        Check(picked.Assets.Count==2 && picked.Rows().Count(r=>r.Area=="image")==2 &&
            picked.Rows().Single(r=>r.Location==ArchiveLocation.Archived).Id==original.Id &&
            Index(direct).Contains("OTHER_BOARD_ORIGINAL") && !Index(direct).Contains("OTHER_BOARD_SIBLING"),
            "explicit historical version not distinguished from canvas reference");
    }

    private static void PrivateEditor(Sample s)
    {
        var root=s.PathOf("native");
        var sessions=new ConversationSessionWorkspace();
        var store=new ConversationSessionStore(Data(root,"sessions.json"));
        var saved=sessions.EnsureBootstrap();
        saved.Title="同名";
        saved.DraftInput="ordinary";
        store.Save(sessions);
        var draft=sessions.OpenTemporary(_=>{});
        draft.Title=saved.Title;
        draft.DraftInput="confirmed text";
        var file=Path.Combine(root,"only-after-save.txt");
        File.WriteAllText(file,"confirmed attachment");
        draft.DraftAttachmentPaths=[file];
        draft.ApiScopeId="PRIVATE_B";
        draft.History=[new("user","selected excerpt") { TurnId="v",ApiScopeId="PRIVATE_A" }];
        store.Save(sessions);
        bool Write() { store.Save(sessions); return true; }
        Check(!sessions.SaveTemporary(draft,false,Write) && !sessions.SaveTemporary(draft,true,()=>false),
            "cancellation or failed save committed a temporary draft");
        var before=Save(s,PortableArchive.ForLibrary(root),"before-save.laibackup");
        Check(PortableArchive.Read(before).Rows().Single().Id==saved.Id && !Index(before).Contains("confirmed")
            && !Index(before).Contains(draft.Id) && !Index(before).Contains("only-after-save"),"unconfirmed temporary escaped");
        Check(sessions.SaveTemporary(draft,true,Write) && sessions.ShelveActive(draft.Id,true,Write),"confirm then recycle");
        var after=Save(s,PortableArchive.ForLibrary(root),"after-save.laibackup");
        var package=PortableArchive.Read(after);
        var memories=new HashSet<string>();
        for (var i=0; i<2; ++i)
        {
            var copy=package.Restore(s.Root);
            var reopen=new ConversationSessionWorkspace();
            var reader=new ConversationSessionStore(Data(copy,"sessions.json"));
            Check(reader.LoadInto(reopen).Restored && reopen.Shelved.Single().Deleted &&
                reopen.RestoreShelved(draft.Id,()=>{reader.Save(reopen);return true;}) && reader.LoadInto(reopen).Restored,
                "cannot restore explicit save");
            var held=reopen.Find(draft.Id)!;
            Check(held.DraftInput=="confirmed text" && !held.IsTemporary && held.ApiScopeId==null &&
                held.History.Single() is { ApiScopeId:null, Content:"selected excerpt" } &&
                File.ReadAllText(held.DraftAttachmentPaths.Single())=="confirmed attachment" &&
                held.MemosSessionId!=draft.MemosSessionId && memories.Add(held.MemosSessionId) &&
                !File.ReadAllText(reader.Path).Contains("PRIVATE_"), "unsaved data, wrong key, old memory or lost body");
        }
        Check(!Index(after).Contains("PRIVATE_") && package.Disconnected==1 && package.Rows().Count()==2 &&
            sessions.Shelved.Single().Session.ApiScopeId=="PRIVATE_B", "changed source or lost reconnection hint");
    }

    private static void LegacyQueue(Sample s)
    {
        var root=s.PathOf("legacy-queue");
        Directory.CreateDirectory(Data(root,""));
        var old=new HanhuaJob("old",HanhuaKind.Image,HanhuaEngine.LocalQwen,HanhuaPhase.Ocr,HanhuaJobStatus.Queued,
            "",null,null,0,0,null,null,When,When);
        var store=new HanhuaJobStore(HanhuaJobStore.DefaultPath(root));
        store.Upsert(old);
        var form=HanhuaSessionWorkspace.FromJob(old);
        var first=form with {Id="a",Glossary="first"};
        var second=form with {Id="b",Glossary="second"};
        var json=Data(root,"hanhua-sessions.json");
        File.WriteAllText(json,JsonSerializer.Serialize(new { version=1,active_id="a",sessions=new[]{first,second} }));
        var saved=File.ReadAllBytes(json);
        bool blocked=false;
        try { PortableArchive.ForLibrary(root); }
        catch (HistoryIdentityException) { blocked=true; }
        Check(blocked && File.ReadAllBytes(json).SequenceEqual(saved),"legacy queued owner guessed from file order");
        store.Upsert(old with {Status=HanhuaJobStatus.Succeeded});
        var copy=PortableArchive.ForLibrary(root).Restore(s.Root);
        var jobs=new HanhuaJobStore(HanhuaJobStore.DefaultPath(copy)).Load().Jobs;
        var reopened=new HanhuaSessionStore(Data(copy,"hanhua-sessions.json")).Load(jobs);
        Check(reopened.Queue.Count==0 && reopened.Workspace.Sessions.Select(f=>f.Glossary).Order().SequenceEqual(["first","second"]),
            "legitimate completed shared receipt rejected");
    }

    public static void Run()
    {
        var sample=new Sample();
        Console.WriteLine("fixture="+sample.Root);
        var errors=new List<string>();
        void Case(string label, Action test)
        {
            try { test(); Console.WriteLine("verified " + label); }
            catch (Exception e) { errors.Add(label+": "+e.Message); Console.WriteLine($"repro {label} {e}"); }
        }
        Case("preview",()=>Preview(sample));
        Case("library",()=>Library(sample));
        Case("work",()=>Selection(sample));
        Case("recipe",()=>Recipe(sample));
        Case("history",()=>Import(sample));
        Case("linked-shelf-only",()=>HiddenOnly(sample));
        Case("legacy-empty-temporary",()=>LegacyAndTemporary(sample));
        Case("untrusted",()=>Markers(sample));
        Case("proof-relink",()=>MissingAndProof(sample));
        Case("interrupted",()=>Interrupted(sample));
        Case("exclusions",()=>Exclusions(sample));
        Case("ownership",()=>Ownership(sample));
        Case("queue-edit",()=>WaitingDraft(sample));
        Case("standalone-links",()=>SelectedRecipe(sample));
        Case("target-defaults",()=>Targets(sample));
        Case("old-checkpoint",()=>OlderDetached(sample));
        Case("cancellation",()=>Cancel(sample));
        Case("board-links",()=>BoardLinks(sample));
        Case("native-temporary",()=>PrivateEditor(sample));
        Case("legacy-queue",()=>LegacyQueue(sample));
        sample.Unchanged();
        Check(errors.Count==0,string.Join(" | ",errors));
    }
}
