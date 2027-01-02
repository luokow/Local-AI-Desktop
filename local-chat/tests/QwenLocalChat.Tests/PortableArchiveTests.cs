using QwenLocalChat.Core;
using System.IO.Compression;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Security.Cryptography;

internal static class PortableArchiveTests
{
    private static void Check(bool ok, string why)
    {
        if (!ok) throw new Exception(why);
    }

    private static string Sample()
    {
        var root = Path.Combine(Directory.GetCurrentDirectory(), "..", "evidence", "sample-" + Guid.NewGuid().ToString("N"));
        root = Path.GetFullPath(root);
        Directory.CreateDirectory(Path.Combine(root, "data"));
        return root;
    }

    private static readonly byte[] Picture = Convert.FromBase64String(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=");
    private static string Hash(byte[] b) => Convert.ToHexStringLower(SHA256.HashData(b));

    // Treat even a deliberately linked recovery copy as private when moving work.
    private static string PendingReply(string root)
    {
        var path = Path.Combine(root, "data", "hanhua-api-batches", "112233445566.pending");
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        File.WriteAllText(path, "PRIVATE_RECOVERY_COPY_4B9D");
        return path;
    }

    private static void CheckRecoveryStaysLocal(string archive, string source, string restored)
    {
        Check(File.ReadAllText(source) == "PRIVATE_RECOVERY_COPY_4B9D", "export changed a pending reply");
        Check(!Directory.EnumerateFiles(restored, "*.pending", SearchOption.AllDirectories).Any(), "restored recovery blob");
        using var zip = ZipFile.OpenRead(archive);
        foreach (var item in zip.Entries)
        {
            using var reader = new StreamReader(item.Open());
            Check(!item.FullName.EndsWith(".pending", StringComparison.OrdinalIgnoreCase) &&
                !reader.ReadToEnd().Contains("PRIVATE_RECOVERY_COPY_4B9D"), "recovery bytes in " + item.FullName);
        }
    }

    public static void Work()
    {
        var root = Sample();
        var book = new CreativeStudio();
        var pending = PendingReply(root);
        var selected = book.NewWork("河岸");
        var neighbor = book.NewWork("河岸");
        var films = new VideoSessionWorkspace();
        var video = VideoSession.Create("河岸");
        var other = VideoSession.Create("河岸");
        other.DraftPrompt = "NOT_SELECTED";
        var photo = Path.Combine(root, "frame.png");
        File.WriteAllBytes(photo, Picture);
        var frame = new VideoOpeningFrame(photo, Hash(Picture), Guid.NewGuid().ToString("N"), Guid.NewGuid().ToString("N"), "第三张");
        video.StoryboardDraft = new([new("第一镜下雨", 4), new("第二镜停船", 5, OpeningFrame:frame)]);
        video.DraftPrompt = video.StoryboardDraft.ToPrompt();
        video.SetTransferredImages([(photo, frame.Sha256)], true);
        films.ReplaceAll([other, video], other.Id);
        new VideoSessionStore(Path.Combine(root, "data", "video-sessions.json")).Save(films);
        var part = new CreativePiece(StudioArea.Chat, "chat", "excerpt", "v1", "河岸", "手改完的一段");
        book.Send(part, StudioArea.Video, video.Id, selected.Id);
        book.Send(part with { Text = "OTHER_WORK" }, StudioArea.Video, other.Id, neighbor.Id);
        var translation = book.Send(part, StudioArea.Translation, "tr", selected.Id);
        book.Translations.Add(new("tr", part, "en", "my final edit", DateTimeOffset.UtcNow));
        book.Keep(selected.Id, StudioKind.Term, "词条", part);
        new CreativeStudioStore(root).Save(book);
        File.WriteAllText(Path.Combine(root, "data", "video-api.bin"), "PRIVATE_TOKEN");
        File.WriteAllText(Path.Combine(root, "data", "settings.json"), "PRIVATE_SETTINGS");
        var before = File.ReadAllBytes(Path.Combine(root, "data", "video-sessions.json"));
        Check(new CreativeStudioStore(root).Load().Works.Count == 2, "baseline: same-name works unavailable");
        var preview = PortableArchive.ForWork(root, selected.Id);
        Check(preview.Assets.Count == 1 && preview.Assets[0].Sha256 == Hash(Picture), "frame identity");
        var target = Path.Combine(root, "work.laipack");
        preview.Write(target);
        using (var zip = ZipFile.OpenRead(target))
        {
            foreach (var item in zip.Entries)
            {
                using var reader = new StreamReader(item.Open());
                var text = reader.ReadToEnd();
                foreach (var secret in new[] { "NOT_SELECTED", "PRIVATE_", "OTHER_WORK", Path.GetFileName(root) })
                    Check(!text.Contains(secret), "scope spill: " + secret);
            }
        }
        File.Move(photo, photo + ".away");
        var copy = PortableArchive.Read(target).Restore(root);
        CheckRecoveryStaysLocal(target, pending, copy);
        var reopened = new CreativeStudioStore(copy).Load();
        Check(reopened.Works.Single().Id == selected.Id && reopened.Translations.Single().Text == "my final edit"
            && reopened.Works.Single().Items.Single().Latest.Name == "词条" && reopened.Trips.Count == 2, "lost edit, term or link");
        var restored = new VideoSessionWorkspace();
        var store = new VideoSessionStore(Path.Combine(copy, "data", "video-sessions.json"));
        Check(store.LoadInto(restored).Restored && restored.Sessions.Single().Id == video.Id, "wrong work");
        var second = restored.Active.StoryboardDraft!.Shots[1];
        var path = second.OpeningFrame!.Path;
        Check(second.Action == "第二镜停船" && path.StartsWith(copy) && File.ReadAllBytes(path).SequenceEqual(Picture)
            && restored.Active.FirstFramePath == path && restored.Active.TransferredImages!.FirstFrame == Hash(Picture), "linked frame lost");
        restored.Active.StoryboardDraft.Shots[1] = second with { Action = "第二镜靠岸" };
        restored.Active.DraftPrompt = restored.Active.StoryboardDraft.ToPrompt();
        store.Save(restored);
        Check(store.LoadInto(restored).Restored && restored.Active.StoryboardDraft!.Shots[1].Action == "第二镜靠岸"
            && restored.Active.StoryboardDraft.Shots[0].Action == "第一镜下雨", "edit lost on reopen");
        Check(File.ReadAllBytes(Path.Combine(root,"data","video-sessions.json")).SequenceEqual(before), "original changed");
        var parent = Directory.GetParent(copy)!.FullName;
        Check(PortableArchive.CopyParent(copy)==parent, "restored copy not recognized");
        File.WriteAllText(Path.Combine(parent,"workspace.txt"),root);
        Reject(()=>PortableArchive.CopyParent(copy),"workspace redirect");
        Reject(()=>PortableArchive.CopyParent(root),"original mistaken for restored copy");
    }
    private static void Reject(Action action, string why)
    {
        try { action(); }
        catch (Exception e) when (e is InvalidDataException or IOException or JsonException or OperationCanceledException) { return; }
        throw new Exception("Accepted " + why);
    }

    public static void Library()
    {
        var root = Sample();
        var data = Path.Combine(root, "data");
        var chat = Path.Combine(data, "sessions.json");
        var pending = PendingReply(root);
        var file = Path.Combine(root, "poem.md");
        File.WriteAllText(file, "a saved source");
        var exe = Path.Combine(root, "unsafe.exe");
        File.WriteAllText(exe, "MZfake");
        var payload = new
        {
            version = 1, activeId = "private",
            sessions = new object[] {
                new { id = "ordinary", title = "同名", draftInput = "手改", apiScopeId = "test-scope",
                    draftAttachmentPaths = new[] {file, exe, pending}, history = new[] { new { role="user", content="原稿" } },
                    transcript = new[] { new { label="你", text="原稿" } }, updatedAt="2026-01-03T08:00:00Z" },
                new { id = "private", title = "同名", isTemporary = true, draftInput = "PRIVATE_TEXT" },
                new { id = "neighbor", title = "同名", draftInput = "另一份", updatedAt="2026-02-05T08:00:00Z" }
            }
        };
        var source = JsonSerializer.Serialize(payload);
        File.WriteAllText(chat,source);
        File.WriteAllText(Path.Combine(data,"chat-api.bin"), "TEST_SECRET");
        var folder = Directory.CreateDirectory(Path.Combine(root,"out")).FullName;
        File.WriteAllBytes(Path.Combine(folder, "frame.png"), Picture);
        File.WriteAllText(Path.Combine(folder, "do-not-copy.exe"), "MZsecret");
        var original = Path.Combine(root,"frame.png");
        File.WriteAllBytes(original, Picture);
        var doc = new { version = 1, active_id="t", sessions = new[] {
            new { id="t", title="同名", sourcePath=original, kind="image", engine="localQwen", jobId="j",
                glossary="fox=小狐", resultOutputPath=folder, resultStatus="succeeded" } } };
        File.WriteAllText(Path.Combine(data,"hanhua-sessions.json"), JsonSerializer.Serialize(doc));
        var backup = PortableArchive.ForLibrary(root);
        Check(backup.Rows().Count(r => r.Area=="chat") == 2 && !backup.Rows().Any(r => r.Id=="private"), "temporary chat");
        var path = Path.Combine(root,"library.laibackup");
        backup.Write(path);
        File.Move(file, file+".away");
        File.Move(original, original+".away");
        File.Move(Path.Combine(folder,"frame.png"),Path.Combine(folder,"away.bin"));
        var saved = PortableArchive.Read(path);
        Check(saved.OnlyChats(["ordinary"]).Disconnected==1 && saved.OnlyChats(["neighbor"]).Disconnected==0,
            "wrong selected connection hint");
        var other = saved.Restore(root);
        CheckRecoveryStaysLocal(path, pending, other);
        var store = new ConversationSessionStore(Path.Combine(other,"data","sessions.json"));
        var chats = new ConversationSessionWorkspace();
        Check(store.LoadInto(chats).Restored && chats.Sessions.Count==2 && chats.Active.Id=="ordinary"
            && chats.Active.ApiScopeId==null && chats.Active.DraftInput=="手改" && chats.Active.Transcript.Single().Text=="原稿"
            && File.ReadAllText(chats.Active.DraftAttachmentPaths.First())=="a saved source","old chat or attachment lost");
        var translation = new HanhuaSessionStore(Path.Combine(other,"data","hanhua-sessions.json")).Load([]).Workspace.Active;
        Check(translation.Glossary == "fox=小狐" && HanhuaImageFiles.FindResult(translation.SourcePath,translation.ResultOutputPath)
            is { } result && File.ReadAllBytes(result).SequenceEqual(Picture), "translated image folder not portable");
        Check(!Directory.EnumerateFiles(other,"*.exe",SearchOption.AllDirectories).Any()
            && !File.Exists(Path.Combine(other,"data","chat-api.bin")) && File.ReadAllText(chat)==source, "privacy or overwrite");
        Reject(()=>saved.Restore(root,new CancellationToken(true)), "cancelled restore");
        Check(!Directory.EnumerateDirectories(root, ".restoring-*").Any(), "staging remained");
        Reject(()=>backup.Write(path), "overwrite");
        Check(PortableArchive.Read(path).Rows().Count()==saved.Rows().Count(),"existing export lost");
    }

    public static void Safety()
    {
        var root = Sample();
        var p = Path.Combine(root,"data","sessions.json");
        var attachment = Path.Combine(root,"file.txt");
        File.WriteAllText(attachment,"unchanged");
        File.WriteAllText(p, JsonSerializer.Serialize(new { sessions = new[] { new { id="A", title="ok", draftAttachmentPaths = new[] { attachment } } } }));
        var source = PortableArchive.ForLibrary(root);
        var file = Path.Combine(root,"safety.laibackup");
        source.Write(file);
        var reserved = Path.Combine(root,"picker.laibackup");
        File.WriteAllBytes(reserved,[]);
        var created = File.GetCreationTimeUtc(reserved);
        Reject(()=>source.Write(reserved,pickerOpenedUtc:created.AddSeconds(2)),"pre-existing empty target");
        Check(new FileInfo(reserved).Length == 0,"pre-existing empty file was touched");
        source.Write(reserved,pickerOpenedUtc:created.AddSeconds(-2));
        Check(PortableArchive.Read(reserved).Rows().Single().Id=="A","picker reservation not published");
        File.WriteAllText(attachment,"replacement");
        var stale = Path.Combine(root,"stale.laibackup");
        Reject(()=>source.Write(stale), "changed file after preview");
        Check(!File.Exists(stale), "bad package published");
        var preview = PortableArchive.Read(file);
        string Mutate(string id, Action<ZipArchive> change)
        {
            var copy = Path.Combine(root,id+".laibackup");
            File.Copy(file,copy);
            using var zip = ZipFile.Open(copy,ZipArchiveMode.Update);
            change(zip);
            return copy;
        }
        foreach (var name in new[] { "../escape", "C:/bad", @"data\evil.exe", "other.json", "file:bad", "\\\\host\\share" })
        {
            var copy = Mutate(Guid.NewGuid().ToString("N"), z => z.CreateEntry(name));
            Reject(()=>PortableArchive.Read(copy),name);
        }
        var corrupt = Mutate("bad",z => { using var s=z.Entries[1].Open();s.WriteByte(77); });
        Reject(()=>PortableArchive.Read(corrupt),"bad payload");
        var duplicate = Mutate("duplicate",z=>z.CreateEntry(z.Entries[1].FullName));
        Reject(()=>PortableArchive.Read(duplicate),"duplicate name");
        var link = Mutate("link",z=>z.Entries[1].ExternalAttributes=unchecked((int)0xa1ff0000));
        Reject(()=>PortableArchive.Read(link),"link");
        var missing = Mutate("missing",z=>z.Entries[1].Delete());
        Reject(()=>PortableArchive.Read(missing),"missing included file");
        void Rewrite(string test,Action<JsonObject> edit)
        {
            var target = Path.Combine(root,test+".laibackup");
            using (var old = ZipFile.OpenRead(file))
            using (var replacement = ZipFile.Open(target,ZipArchiveMode.Create))
            {
                using var first = old.Entries[0].Open();
                var meta = JsonNode.Parse(first)!.AsObject();
                edit(meta);
                var bytes = JsonSerializer.SerializeToUtf8Bytes(meta);
                using (var idx = replacement.CreateEntry("index/"+Hash(bytes)+".json").Open()) idx.Write(bytes);
                foreach (var entry in old.Entries.Skip(1))
                {
                    using var s = entry.Open();
                    using var d = replacement.CreateEntry(entry.FullName).Open();
                    s.CopyTo(d);
                }
            }
            Reject(()=>PortableArchive.Read(target),test);
        }
        Rewrite("future",m=>m["version"]=900);
        Rewrite("device",m=>m["assets"]![0]!["name"]="CON.txt");
        Rewrite("path",m=>m["assets"]![0]!["name"]="../evil.txt");
        Rewrite("embedded",m=>m["documents"]!["sessions.json"]!["sessions"]![0]!["draftAttachmentPaths"]![0]=@"D:\secret.txt");
        Rewrite("settings",m=>m["documents"]!["settings.json"]=new JsonObject());
        File.Copy(corrupt,file,true);
        Reject(()=>preview.Restore(root),"changed package after preview");
        Check(!Directory.EnumerateDirectories(root, "LocalAI-*").Any() && File.Exists(p), "partial library on failure");
    }

    public static void Recipe()
    {
        var root = Sample();
        var store = new ImageSessionStore(root);
        var images = new ImageWorkspace();
        var original = store.Import(images,Picture,320,256,"本机原画",ImageOrigin.Disk);
        var image = store.Import(images,Picture,320,256,"第三张",ImageOrigin.Composite,original);
        var material = new ImageMaterial(Guid.NewGuid().ToString("N"),"角色",MaterialKind.Person,store.KeepAsset(Picture));
        image.Local = null;
        image.Result = new(73,2,Hash(Picture),Picture.Length,0,
            new([material.Sha256],Hash(Picture),Hash(Picture),Hash(Picture),Hash(Picture),1,1,0,0));
        foreach (var ext in new[] { ".mask.png", ".raw.png" })
            File.WriteAllBytes(Path.ChangeExtension(store.Output(image.Id), ext), Picture);
        image.Settings = new(320,256,4,1,73);
        image.Draft = "手改背景";
        image.Plan = new() { Materials = [material], Canvas = new(original.Id,Hash(Picture)),
            Area = new([[new(.1,.1),new(.6,.1),new(.6,.7)]],true) };
        var unwanted = store.Import(images,Picture,256,256,"UNRELATED",ImageOrigin.Disk);
        store.Save(images);
        var recipe = PortableArchive.ForImage(root,image.Id,"test-local-model");
        var path = Path.Combine(root,"recipe.lairecipe");
        recipe.Write(path);
        var restore = PortableArchive.Read(path);
        var copy = new ImageSessionStore(restore.Restore(root));
        var reopen = copy.Load();
        var item = reopen.Sessions.Single();
        var picture = new FileInfo(copy.Output(item.Id));
        Check(item.Result?.Length==picture.Length && item.Result.ModifiedTicks==picture.LastWriteTimeUtc.Ticks &&
            item.Plan.Area is { Protect:true } area && area.Polygons.Single()[1]==new ImagePoint(.6,.1) &&
            new[] { ".mask.png", ".raw.png" }.All(ext => File.Exists(Path.ChangeExtension(picture.FullName,ext))),
            "recipe lost mask, raw file, protected area or new file stamp");
        Check(restore.Model=="test-local-model" && item.Id==image.Id && item.Result?.Seed==73 && item.Draft=="手改背景"
            && item.Plan.Materials.Single().Name=="角色" && File.Exists(copy.AssetPath(material.Sha256))
            && File.Exists(copy.Output(original.Id)) && !File.Exists(copy.Output(unwanted.Id))
            && copy.ReadOriginalAsync(item).GetAwaiter().GetResult()!.SequenceEqual(Picture), "lost recipe or scope");
    }
    public static void History()
    {
        var root = Sample();
        var input = Path.Combine(root, "data", "sessions.json");
        var privateFile = Path.Combine(root,"untrusted.txt");
        File.WriteAllText(privateFile,"never read by JSON import");
        File.WriteAllText(input, JsonSerializer.Serialize(new { version=1, activeId="A", sessions=new[] {
            new { id="A",title="重复",draftInput="other",draftAttachmentPaths=new[] {privateFile}},
            new { id="B",title="重复",draftInput="selected",draftAttachmentPaths=Array.Empty<string>()}
        }}));
        var selected = PortableArchive.History(input);
        Check(selected.Assets.Single().State == AssetState.Excluded, "read external files during import");
        var existing = PortableArchive.ForLibrary(root);
        var archive = Path.Combine(root,"all.laibackup");
        existing.Write(archive);
        foreach (var subset in new[] { selected.OnlyChats(["B"]), PortableArchive.Read(archive).OnlyChats(["B"]) })
        {
            Check(subset.Assets.Count==0 && subset.Rows().Single().Id=="B", "selection leaked another draft");
            var copy = subset.Restore(root);
            var workspace = new ConversationSessionWorkspace();
            Check(new ConversationSessionStore(Path.Combine(copy, "data","sessions.json")).LoadInto(workspace).Restored &&
                workspace.Sessions.Single().DraftInput=="selected","wrong restored chat");
        }
        Check(PortableArchive.History(input).Rows().Count()==2,"history overwritten");
        File.WriteAllText(input,"{\"version\":3,\"sessions\":[{\"id\":\"x\"}]}");
        Reject(()=>PortableArchive.History(input), "unknown chat version");
        File.WriteAllText(input,"{\"sessions\":[{\"id\":\"x\"},{\"id\":\" x\"}]}");
        Reject(()=>PortableArchive.History(input), "ambiguous legacy id");
    }

    public static void Reconnect()
    {
        var root = Sample();
        var original = Path.Combine(root,"same.png");
        var workspace = new VideoSessionWorkspace();
        var video = workspace.EnsureBootstrap();
        video.SetTransferredImages([(original,Hash(Picture))],true);
        video.DraftPrompt = "保住手改";
        new VideoSessionStore(Path.Combine(root, "data", "video-sessions.json")).Save(workspace);
        var library = PortableArchive.ForLibrary(root);
        Check(library.Assets.Single().State==AssetState.Missing,"unknown missing file");
        File.WriteAllText(original,"wrong file");
        var moved = PortableArchive.ForLibrary(root);
        Check(moved.Assets.Single().State==AssetState.Changed,"wrong same-name accepted");
        var folder = Directory.CreateDirectory(Path.Combine(root,"new")).FullName;
        File.WriteAllText(Path.Combine(folder,"same.png"),"wrong");
        Check(moved.Reconnect(folder).Assets.Single().State==AssetState.Changed,"matched by name");
        var renamed = Path.Combine(Directory.CreateDirectory(Path.Combine(folder,"child")).FullName,"other.png");
        File.WriteAllBytes(renamed,Picture);
        var found = moved.Reconnect(folder);
        Check(found.Assets.Single().State==AssetState.Reconnected && moved.Assets.Single().State==AssetState.Changed && found.ReconnectedSource(0)==renamed,
            "missing immutable relink preview");
        var result = found.Restore(root);
        var read = new VideoSessionWorkspace();
        Check(new VideoSessionStore(Path.Combine(result,"data","video-sessions.json")).LoadInto(read).Restored &&
            read.Active.DraftPrompt=="保住手改" && File.ReadAllBytes(read.Active.FirstFramePath!).SequenceEqual(Picture)
            && File.ReadAllText(original)=="wrong file","failed to bind new bytes");
        File.WriteAllText(renamed,"swap");
        Reject(()=>found.Restore(root),"file changed between reconnect preview and commit");
    }
    public static void CompletedFilm()
    {
        var root = Sample();
        var videos = new VideoSessionWorkspace();
        var session = videos.EnsureBootstrap();
        var work = new CreativeStudio();
        var owner = work.NewWork("同名");
        var frame = Path.Combine(root,"third.png");
        File.WriteAllBytes(frame, Picture);
        var media = new VideoMediaInputs(VideoConditioningMode.FirstFrame, frame);
        var job = new VideoQueuedJob(session.Id,"two shots",new(),media)
            { Origin = new(new("two shots",TagSources:new Dictionary<string,string>{{"<1>",frame}}),null,"local",null,
                new Dictionary<string,string>{{frame,Hash(Picture)}}) };
        string Clip(string name)
        {
            var path = Path.Combine(root,name+".mp4");
            File.WriteAllText(path,"synthetic-"+name);
            return path;
        }
        var a = Clip("one"); var b = Clip("two"); var o = Clip("joined");
        var take = session.RecordOutput(job,"one",a, Hash(File.ReadAllBytes(a)));
        var other = session.RecordOutput(job,"two",b, Hash(File.ReadAllBytes(b)));
        var film = new VideoFilmPlan("version", "two shots",
            [new("first","1",4,take.Id,take.OutputSha256),new("second","2",6,other.Id,other.OutputSha256)],new(),24);
        var finished = session.RecordEdit(other,o,Hash(File.ReadAllBytes(o)),new(other.Id,new(),640,360,10,true,film))!;
        Check(CreativeShotAnchor.TryCreate(session,finished,2,null,out var shot,out _),"second shot fixture");
        work.Keep(owner.Id,StudioKind.Shot,"第2镜",new(StudioArea.Video,session.Id,
            CreativeShotAnchor.ItemKey(finished.Id,film,2),finished.OutputSha256!,"河岸","second",Locator:JsonSerializer.Serialize(shot)));
        session.ApiPending = new(new(new Uri("https://example.invalid/PRIVATE_SERVICE"),"model","PRIVATE_SCOPE"),
            job,new("720p","16:9",10,false,0),"PRIVATE_TASK");
        session.ApiScopeId = "PRIVATE_SCOPE";
        var originals = Path.Combine(root,"data","video-sessions.json");
        new VideoSessionStore(originals).Save(videos);
        new CreativeStudioStore(root).Save(work);
        var file = Path.Combine(root,"finished.laipack");
        PortableArchive.ForWork(root,owner.Id).Write(file);
        foreach (var path in new[] { a, b, o, frame }) File.Move(path,path+".gone");
        var copy = PortableArchive.Read(file).Restore(root);
        var catalog = new CreativeStudioStore(copy).Load();
        var anchor = JsonSerializer.Deserialize<CreativeShotAnchor>(catalog.Works.Single().Items.Single().Latest.Source.Locator!)!;
        var reader = new VideoSessionWorkspace();
        var saved = Path.Combine(copy, "data", "video-sessions.json");
        Check(new VideoSessionStore(saved).LoadInto(reader).Restored && reader.Active.SelectedVersionId==finished.Id &&
            CreativeShotLocator.TryResolve(reader,anchor,out var located,out _) && located!.Scene.ClipId==other.Id &&
            File.ReadAllText(anchor.SourceOutputPath)=="synthetic-joined", "stale shot locator");
        var request = reader.Active.Versions[0].Request!;
        var moved = request.Media.FirstFramePath!;
        Check(moved.StartsWith(copy) && request.Origin!.MediaHashes[moved]==Hash(Picture)
            && request.Origin.Editor.TagSources!["<1>"]==moved, "stale path-keyed media");
        Check(!File.ReadAllText(saved).Contains("PRIVATE_") && reader.Active.ApiPending==null &&
            File.ReadAllText(originals).Contains("PRIVATE_TASK"), "pending service migrated or lost original");
        Check(PortableArchive.CurrentRows(copy).Any(r=>r.Id==session.Id) && AppPaths.InstanceKeyForRoot(root)!=AppPaths.InstanceKeyForRoot(copy),
            "same library instance or no restored record");
    }

    public static void Interrupted()
    {
        var root = Sample();
        var store = new ImageSessionStore(root);
        var images = new ImageWorkspace();
        var batch = Guid.NewGuid().ToString("N");
        for (int i = 1; i <= 3; i++)
        {
            var picture = store.Import(images,Picture,320,256,"第" + i + "张",ImageOrigin.Disk);
            picture.BatchId = batch;
            picture.BatchSize = 4;
            picture.BatchIndex = i;
            if (i == 3)
            {
                picture.Local = null;
                picture.State = ImageState.Running;
                picture.PreviewSha256 = Hash(Picture);
                picture.ApiScopeId = "NOT_TRANSFERRED";
                picture.Error = "NOT_TRANSFERRED";
            }
        }
        store.Save(images);
        var source = Path.Combine(root, "page.png");
        File.WriteAllBytes(source, Picture);
        var jobs = new HanhuaJobStore(HanhuaJobStore.DefaultPath(root));
        var now = DateTimeOffset.UtcNow;
        jobs.Upsert(new HanhuaJob("job",HanhuaKind.Image,HanhuaEngine.Aliyun,HanhuaPhase.Translate,
            HanhuaJobStatus.Running,source,null,null,7,10,"NOT_TRANSFERRED","NOT_TRANSFERRED",now,now)
            { ApiScopeId = "NOT_TRANSFERRED" });
        var target = Path.Combine(root,"sample.laibackup");
        var archive = PortableArchive.ForLibrary(root);
        archive.Write(target);
        var saved = PortableArchive.Read(target);
        using (var zip = ZipFile.OpenRead(target))
        {
            using var reader = new StreamReader(zip.Entries[0].Open());
            Check(!reader.ReadToEnd().Contains("NOT_TRANSFERRED"), "secret or diagnostic in package");
        }
        var copy = saved.Restore(root);
        var restored = new ImageSessionStore(copy);
        var rows = restored.Load().Sessions.Where(s => s.BatchId == batch).OrderBy(s=>s.BatchIndex).ToArray();
        Check(rows.Length==3 && rows.Take(2).All(s=>s.State==ImageState.Completed) &&
            rows[2].State==ImageState.Interrupted && rows[2].ApiScopeId==null && rows[2].Result==null &&
            rows[2].BatchIndex==3 && rows[2].BatchSize==4 && rows[2].PreviewSha256==Hash(Picture) &&
            File.ReadAllBytes(restored.Output(rows[2].Id)).SequenceEqual(Picture), "interrupted image lost or treated as complete");
        var moved = new HanhuaJobStore(HanhuaJobStore.DefaultPath(copy)).Load().Jobs.Single();
        Check(moved.Status==HanhuaJobStatus.Interrupted && moved.ApiScopeId==null && moved.Done==7 && moved.Total==10 &&
            moved.SourcePath.StartsWith(copy) && jobs.Load().Jobs.Single().Status==HanhuaJobStatus.Running,
            "translation progress or source changed");
        Check(saved.Disconnected==2 && saved.Rows().Count(r=>r.NeedsConnection)==2,"reconnect review is incomplete");
    }
}
