using QwenLocalChat.Core;

internal static class PrivacyTests
{
    private static void Check(bool ok, string why)
    {
        if (!ok) throw new InvalidOperationException(why);
    }

    private static void Fixture(Action<string> test)
    {
        var root = Directory.CreateTempSubdirectory("local-ai-privacy-");
        try { test(root.FullName); }
        finally { root.Delete(recursive: true); }
    }

    public static void Space() => Fixture(root =>
    {
        SharedVideoInputs(root);
        var source = Path.Combine(root,"source.png");
        File.WriteAllBytes(source,[1,2,3]);
        var aliases = new[] {source, Path.Combine(root,".","source.png")};
        var usage = HistoryFootprint.Measure(WorkspaceKind.Image, "B",
        [
            new(WorkspaceKind.Image, "B", aliases[0], true),
            new(WorkspaceKind.Image, "B", aliases[1], false),
            new(WorkspaceKind.Video, "B", source, false),
            new(WorkspaceKind.Video, "B", Path.Combine(root,"unrelated.mp4"),true),
            new(WorkspaceKind.Image, "B", root, false),
            new(WorkspaceKind.Image, "B", Path.Combine(root,"missing.png"),false)
        ]);
        Check(usage.KnownBytes == 3, "Shared source counted once per reference");
        Check(usage.Files.Length == 3 && usage.Files.Single(x => x.Bytes == 3).References.Length == 3
            && usage.Files.Single(f => f.Folder).Bytes == null
            && usage.Files.Single(f => f.Path.EndsWith("missing.png")).Bytes == null,
            "Missing files treated as empty, cross-workspace key collision or reference links dropped");
    });

    private static void SharedVideoInputs(string root)
    {
        var store = new VideoSessionStore(Path.Combine(root,"shots.json"));
        var video = new VideoSessionWorkspace();
        var a = video.EnsureBootstrap();
        var shared = Path.Combine(root,"third.png");
        var left = Path.Combine(Directory.CreateDirectory(Path.Combine(root,"A")).FullName,"cover.png");
        var right = Path.Combine(Directory.CreateDirectory(Path.Combine(root,"B")).FullName,"cover.png");
        File.WriteAllBytes(shared,[1,2,3]);
        File.WriteAllBytes(left,[4]);
        File.WriteAllBytes(right,[5,6]);
        var job = new VideoQueuedJob(a.Id,"third picture",new() { Seed=37, RandomSeed=false },
            new(VideoConditioningMode.FirstFrame,shared))
        {
            Origin = new(new("third picture"),null,"h3",null,new Dictionary<string,string> { [shared]="original" })
        };
        var take = a.RecordOutput(job,"take",Path.Combine(root,"shot.mp4"),"digest");
        // Neither the opening on a later card nor the interrupted job need be
        // the first frame currently showing in the editor.
        VideoOpeningFrame Card(string name) => new(Path.Combine(root,name),CreativePiece.Digest(name),
            Guid.NewGuid().ToString("N"),Guid.NewGuid().ToString("N"),name);
        var later = Card("later.png");
        var queued = Card("queued.png");
        var earlier = Card("earlier.png");
        var board = new VideoStoryboardDraft([new("one",3),new("two",3,OpeningFrame:later)]);
        var film = new VideoFilmPlan("waiting","waiting",[new("one","one",3),new("two","two",3,OpeningFrame:queued)],new(),24);
        a.RememberFilm(job with { Film=film, FilmIndex=0, Media=new(VideoConditioningMode.FirstFrame,earlier.Path) });
        a.StoryboardDraft = board;
        a.DraftPrompt = "second shot by hand";
        a.FirstFramePath = left;
        var b = video.CreateAndActivate(_=>{});
        b.Title = a.Title = "Same title";
        b.FirstFramePath = shared;
        b.LastFramePath = right;
        bool Save() { store.Save(video); return true; }
        HistoryFootprint Report(string id) => HistoryFootprint.Measure(WorkspaceKind.Video,id,
            video.Sessions.Concat(video.Shelved.Select(e=>e.Session)).SelectMany(HistoryFootprint.VideoLocations));
        Check(video.ShelveActive(b.Id,true,Save),"Cannot move B to trash");
        video = new();
        Check(store.LoadInto(video).Restored && video.Shelved.Single().Deleted,"Missing B in trash");
        var trashed = Report(b.Id);
        var owners = trashed.Files.Single(f=>f.Path==shared).References;
        var recorded = Report(a.Id).Files.Select(f=>f.Path).ToHashSet();
        Check(video.Find(a.Id)?.StoryboardDraft?.Shots[1].OpeningFrame == later &&
            video.Find(a.Id)?.PendingFilm?.Film?.Scenes[1].OpeningFrame == queued &&
            video.Find(a.Id)?.PendingFilm?.Media.FirstFramePath == earlier.Path, "Wrong board fixture");
        Check(new[]{later,queued,earlier}.All(card=>recorded.Contains(card.Path)),
            "Loaded opening pictures missing: " + string.Join(",",new[]{later,queued,earlier}
                .Where(card=>!recorded.Contains(card.Path)).Select(card=>card.Caption)));
        Check(trashed.KnownBytes == 5 && trashed.Files.Single(f=>f.Path==right).References.Single().Id == b.Id,
            "Same-named files merged or shared input counted twice");
        Check(video.RestoreShelved(b.Id,Save) && video.Find(a.Id)!.ReuseVersion(take.Id) && Save(),
            "Old version could not be reused");
        video = new();
        Check(store.LoadInto(video).Restored && video.Find(a.Id)?.FirstFramePath == shared,"Lost reused source");
        var swapped = Report(a.Id);
        var held = swapped.Files.Any(f=>f.Path==left);
        Check(video.Find(a.Id)!.RestoreDraft() && video.Find(a.Id)?.FirstFramePath == left &&
            video.Find(a.Id)?.DraftPrompt == "second shot by hand", "Other draft could not be recovered");
        Check(owners.Length==2 && owners.Any(r=>r.Id==a.Id && !r.Output) && held && swapped.KnownBytes==4 &&
            swapped.Files.Single(f=>f.Path==shared).References.Length == 2,
            $"Shared source had {owners.Length} video owners, held input visible={held}, bytes={swapped.KnownBytes}");

        var pending = video.CreateAndActivate(_=>{});
        pending.ApiScopeId = "frozen";
        pending.ApiPending = new(new(new Uri("https://example.invalid/"),"model",pending.ApiScopeId),
            new(pending.Id,"selected shot",new(),new(VideoConditioningMode.FirstFrame,shared)),
            new("720p","16:9",10,false,0),"original-order");
        pending.FirstFramePath = right;
        Save();
        video = new();
        Check(store.LoadInto(video).Restored && video.Find(pending.Id)?.ApiPending?.Request.Media.FirstFramePath == shared,
            "Missing frozen request");
        var inUse = Report(pending.Id);
        Check(inUse.KnownBytes == 5 && inUse.Files.Any(f=>f.Path==shared) && inUse.Files.Any(f=>f.Path==right),
            $"Expected the frozen frame and the current selection, found {inUse.KnownBytes} bytes");
    }

    public static void History() => Fixture(root =>
    {
        var path = Path.Combine(root, "chats.json");
        var store = new ConversationSessionStore(path);
        var w = new ConversationSessionWorkspace();
        var normal = w.EnsureBootstrap();
        normal.Title = "Two endings";
        normal.DraftInput = "Keep A";
        var edit = w.CreateAndActivate(_ => { });
        edit.Title = normal.Title;
        edit.DraftInput = "Edited B";
        store.Save(w);
        bool Save() { store.Save(w); return true; }
        Check(!w.ShelveActive(normal.Id,false,Save), "Stale action accepted");
        Check(!w.ShelveActive(edit.Id,true,() => false) && w.Active == edit && w.Shelved.Count == 0,
            "Failed move changed the current editor");
        Check(w.ShelveActive(edit.Id,true,Save), "Move to trash failed");
        var restarted = new ConversationSessionWorkspace();
        Check(store.LoadInto(restarted).Restored && restarted.Sessions.Single().Id == normal.Id &&
            File.ReadAllText(path).Contains("Edited B"), "Deleted draft unavailable after reopening");
        Check(restarted.Shelved.Single() is { Deleted:true, Session.DraftInput:"Edited B" }
            && !restarted.RestoreShelved(edit.Id, () => false) && restarted.Shelved.Count == 1,
            "Failed restore lost the archived draft");
        bool SaveAgain() { store.Save(restarted); return true; }
        Check(restarted.RestoreShelved(edit.Id, SaveAgain) && restarted.Active.Id == normal.Id
            && restarted.Find(edit.Id)?.DraftInput == "Edited B" && !restarted.RestoreShelved(edit.Id,SaveAgain), "Restored wrong same-title chat");
        Check(restarted.ShelveActive(normal.Id,false,SaveAgain) && restarted.Shelved.Single().Deleted == false, "Archive treated as delete");
        var fork = restarted.CreateWindowView();
        store.Save(fork);
        fork.ReleaseWindowView();
        Check(store.LoadInto(w).Restored && w.Active.Id == edit.Id && w.Shelved.Single().Session.Id == normal.Id, "Window lost archive");

        var video = new VideoSessionWorkspace();
        var take = video.EnsureBootstrap();
        take.DraftPrompt = "shot 2 hand edits";
        var videoFile = new VideoSessionStore(Path.Combine(root,"video.json"));
        bool SaveVideo() { videoFile.Save(video); return true; }
        Check(video.ShelveActive(take.Id,false,SaveVideo), "Could not archive the sole video");
        video = new();
        Check(videoFile.LoadInto(video).Restored && video.Find(take.Id) == null
            && video.RestoreShelved(take.Id,SaveVideo) && video.Find(take.Id)?.DraftPrompt == "shot 2 hand edits",
            "Lost video on reopen");
        Check(video.TryActivate(take.Id,_ => {},out _) && video.ShelveActive(take.Id,true,SaveVideo)
            && video.Shelved.Single().Deleted, "Video removal left no receipt");

        var job = new HanhuaJob("job",HanhuaKind.Image,HanhuaEngine.LocalQwen,HanhuaPhase.Translate,
            HanhuaJobStatus.Interrupted,"source.png","work","result.png",7,10,"","",DateTimeOffset.Now,DateTimeOffset.Now);
        var translation = HanhuaSessionWorkspace.FromJobs([job]);
        var original = translation.Active with { Glossary = "term=manual" };
        translation.Restore(original);
        var forms = new HanhuaSessionStore(Path.Combine(root,"translation.json"));
        bool SaveForm() { forms.Save(translation,[]); return true; }
        Check(translation.ShelveActive(original.Id,true,SaveForm), "Translation not suspended");
        translation = forms.Load([job]).Workspace;
        Check(translation.Sessions.All(s => s.JobId != job.Id) && translation.Shelved.Single().Deleted
            && translation.RestoreShelved(original.Id,SaveForm), "Orphan job revived trashed translation");
        translation = forms.Load([job]).Workspace;
        Check(translation.Sessions.Single(s=>s.Id==original.Id) is { Glossary:"term=manual", ResultProgress.Done:7 },
            "Manual glossary or partial progress lost");
        translation.Select(original.Id);
        Check(translation.ShelveActive(original.Id,false, SaveForm) && !forms.Load([job]).Workspace.Shelved.Single().Deleted,
            "Translation archive changed state");

        var pictures = new ImageSessionStore(root);
        var image = pictures.Load();
        var picture = image.Active;
        picture.Draft = "third picture";
        var file = pictures.Output(picture.Id);
        Directory.CreateDirectory(Path.GetDirectoryName(file)!);
        File.WriteAllBytes(file,[7,8,9]);
        bool SavePicture() { pictures.Save(image); return true; }
        Check(image.ShelveActive(picture.Id,false,SavePicture), "Single image not archived");
        image = pictures.Load();
        Check(!image.Select(picture.Id) && image.RestoreShelved(picture.Id,SavePicture)
            && image.Select(picture.Id) && image.Active.Draft == "third picture", "Image recovery failed");
        Check(image.ShelveActive(picture.Id,true,SavePicture) && pictures.Load().Shelved.Single().Deleted
            && File.ReadAllBytes(file).SequenceEqual(new byte[] {7,8,9}), "Image source removed");

        // A restored revision must not become the first (default) version.
        image = pictures.Load();
        var frame = image.Active;
        frame.Draft = "first";
        var middle = new ImageSession {Id = Guid.NewGuid().ToString("N"), FrameId = frame.Id, Draft = "second"};
        var newest = new ImageSession {Id = Guid.NewGuid().ToString("N"), FrameId = frame.Id, Draft = "third"};
        image.Sessions.InsertRange(0,[newest,middle]);
        Check(image.Select(middle.Id) && image.ShelveActive(middle.Id,false,SavePicture)
            && image.Select(newest.Id) && image.ShelveActive(newest.Id,true,SavePicture), "Hide two image versions");
        image = pictures.Load();
        image.Sessions.Insert(0,new ImageSession { Id = Guid.NewGuid().ToString("N"), FrameId=frame.Id, Draft="fourth" });
        Check(image.RestoreShelved(newest.Id,SavePicture) && image.RestoreShelved(middle.Id,SavePicture),
            "Could not restore versions");
        image = pictures.Load();
        Check(image.Chosen(frame.Id)?.Id == frame.Id &&
            image.Versions(frame.Id).Select(s => s.Draft).SequenceEqual(["first","second","third","fourth"]),
            "Restoring image versions changed the board's default or order");
        var batch = Guid.NewGuid().ToString("N");
        var second = new ImageSession { Id = Guid.NewGuid().ToString("N"), BatchId = batch, BatchSize=4,
            BatchIndex=2, State=ImageState.Completed, Result = new(1,1) };
        var third = new ImageSession { Id = Guid.NewGuid().ToString("N"), BatchId = batch, BatchSize=4,
            BatchIndex=3, State=ImageState.Interrupted, Draft = "manual-third" };
        image.Sessions.InsertRange(0,[third,second]);
        Check(image.Select(third.Id) && image.ShelveActive(third.Id,false,SavePicture), "Could not archive interrupted image");
        image = pictures.Load();
        var prior = image.Sessions.Single(s => s.Id == second.Id);
        var saves = 0;
        Check(image.BeginNextAndSave(prior, () => { saves++; return true; }) == null && saves == 0,
            "Hidden interrupted step 3/4 was offered again");
        Check(image.RestoreShelved(third.Id, SavePicture) &&
            image.Sessions.Single(s => s.Id == third.Id) is { State:ImageState.Interrupted, Draft:"manual-third" },
            "Restoring step 3/4 lost its interruption or edits");
        var unrelated = new ImageSession { Id = Guid.NewGuid().ToString("N"), BatchId = Guid.NewGuid().ToString("N"),
            BatchSize=4, BatchIndex=2, State=ImageState.Completed, Result = new(1,1) };
        image.Sessions.Insert(0,unrelated);
        Check(image.BeginNextAndSave(unrelated, () => { saves++; return true; })?.BatchIndex == 3 && saves == 1,
            "Unrelated live batch was blocked");

        var old = File.ReadAllText(path);
        var corrupt = old.Replace(normal.Id,edit.Id);
        File.WriteAllText(path,corrupt);
        var bad = new ConversationSessionStore(path);
        var blocked = new ConversationSessionWorkspace();
        Check(!bad.LoadInto(blocked).Restored && bad.HasIdentityConflict && File.ReadAllText(path)==corrupt,
            "Live and archived IDs collided without a refusal");
    });

    public static void Memory() => Fixture(root =>
    {
        IgnoreOldProgress();
        const string wire = """
            {"context":"code K77","hits":[{"refKind":"trace","refId":"sA","snippet":"code K77"}],
             "evidence":[{"id":"sA","text":"code K77"}],"literal":{"value":"K77","source":"sA"}}
            """;
        var path = Path.Combine(root,"chats.json");
        File.WriteAllText(path, """{"activeId":"normal","sessions":[{"id":"normal"}],"suppressedMemoryIds":["sA"]}""");
        var store = new ConversationSessionStore(path);
        var w = new ConversationSessionWorkspace();
        Check(store.LoadInto(w).Restored, "History wasn't read");
        using var response = System.Text.Json.JsonDocument.Parse(wire);
        var recall = MemosStdioClient.ReadEvidence(response.RootElement, "code?", w.Memory);
        Check(recall.Context.Length == 0 && recall.Literal is null && recall.Sources.Count == 0 && recall.Filtered,
            "Suppressed memory reached the prompt or literal answer");
        using var clean = System.Text.Json.JsonDocument.Parse(wire.Replace("sA","sB"));
        using var mixed = System.Text.Json.JsonDocument.Parse("""
            {"context":"K77 and clean","hits":[{"refKind":"trace","refId":"sB"},{"refKind":"trace","refId":"sA"}]}
            """);
        Check(MemosStdioClient.ReadEvidence(clean.RootElement, "code?", w.Memory).Literal == "K77"
            && MemosStdioClient.ReadEvidence(mixed.RootElement, "code?", w.Memory).Context == "", "Wrong packet filtered");
        var other = w.CreateWindowView();
        bool Save() { store.Save(w); return true; }
        Check(!w.Memory.SetSuppressed("sA", false, () => false) && other.Memory.Suppressed.Contains("sA"), "Failed save changed preferences");
        Check(other.Memory.SetSuppressed("sA",false,Save)
            && MemosStdioClient.ReadEvidence(response.RootElement, "code?", w.Memory).Literal == "K77", "Undo failed");
        Check(w.Memory.SetSuppressed("sB",true,Save) && !File.ReadAllText(path).Contains("K77"), "Raw recall duplicated");
        var read = new ConversationSessionWorkspace();
        Check(store.LoadInto(read).Restored && read.Memory.Suppressed.SetEquals(["sB"]), "Wrong IDs after restart");
        using var unknown = System.Text.Json.JsonDocument.Parse("""
            {"context":"code K77","hits":[{"refKind":"trace","snippet":"code K77"}]}
            """);
        Check(MemosStdioClient.ReadEvidence(clean.RootElement,"code?",read.Memory).Filtered &&
            MemosStdioClient.ReadEvidence(unknown.RootElement,"code?",read.Memory).Context.Length == 0 &&
            MemosStdioClient.ReadEvidence(response.RootElement,"code?",read.Memory).Sources.Single().Id == "sA",
            "Restart confused same-text sources or accepted an unverified source");
        Check(read.Memory.SetSuppressed("sB",false,() => { store.Save(read); return true; }) &&
            store.LoadInto(w).Restored && MemosStdioClient.ReadEvidence(clean.RootElement,"code?",w.Memory).Literal == "K77",
            "Restoring the second source did not survive reopening");
    });

    private static void IgnoreOldProgress()
    {
        var story = ConversationSession.Create();
        story.SystemInstruction = "manual-rule";
        const string prior = "当前目标：写两种结局。\n下一步：照 END-A7 改写第二个结局。";
        story.Transcript = [new("你",prior) { TurnId="a" },new("AI","收到。") { TurnId="a" }];
        story.History = [new("user",prior),new("assistant","收到。")];
        string Request(string prompt, bool ignore)
        {
            var progress = ChatProgress.ResumeContext(story,prompt,ignore);
            var instruction = progress?.Apply(story.SystemInstruction,prompt) ?? story.SystemInstruction;
            var fitted = ConversationContext.BuildAsync(ignore ? [] : story.History,
                progress?.ResumeRequest(prompt) ?? prompt,new LiteralPromptTokens(t => t.Count*10),
                systemInstruction:instruction).GetAwaiter().GetResult();
            return string.Join("\n",fitted.Messages.Select(t=>t.Content));
        }
        var skipped = Request("继续",true);
        const string setting = "《潮线以下》定稿设定：守闸人的本名叶迢，左耳失聪。她只用一枚白瓷纽扣开闸。警报是三短一长，闸门一开城里所有钟会倒走一分钟。";
        var manual = new ChatProgress(Confirmed:setting,Next:"写开闸").Seal(story);
        Check(!Request("到哪了",true).Contains("END-A7") && skipped.Contains("manual-rule") &&
            !skipped.Contains("END-A7") && Request("继续",false).EndsWith("继续") &&
            ChatProgress.ResumeContext(story,"继续")?.Next.Contains("END-A7")==true,
            "Ignore once included inferred progress: " + skipped);
        story.TaskProgress = manual;
        story.Transcript.Add(new("你","改一下，守闸人现在用青铜顶针开闸，白瓷纽扣这个方案废弃。其他设定全部保留。"){TurnId="b"});
        story.Transcript.Add(new("你","下一步：找回渡口丢掉的信。"){TurnId="c"});
        Check(manual.Updates(story).Next.Contains("渡口") && manual.NeedsReview(story) && !manual.NeedsReview(story,ignoreHistory:true),
            "Ignore once offered a later message as progress");
        var pinned = Request("继续",true);
        Check(pinned.Contains("白瓷纽扣") && !pinned.Contains("青铜顶针") &&
            Request("改一下，守闸人现在改用银哨开闸，其他设定全部保留。",true).Contains("她只用银哨开闸") &&
            Request("继续",false).Contains("她只用青铜顶针开闸") && story.TaskProgress == manual,
            "Saved checkpoint included a previous edit or lost the current edit: " + pinned);
    }

    public static void Temporary() => Fixture(root =>
    {
        TemporaryExcerpt(root);
        var path = Path.Combine(root, "chats.json");
        var store = new ConversationSessionStore(path);
        var w = new ConversationSessionWorkspace();
        var normal = w.EnsureBootstrap();
        normal.Title = "Two endings";
        normal.DraftInput = "normal-edit";
        store.Save(w);
        var temporary = w.OpenTemporary(_ => { });
        temporary.Title = normal.Title;
        temporary.DraftInput = "private-composer";
        temporary.DraftAttachmentPaths = ["private-file"];
        temporary.History = [new("user","private-question") { TurnId="a" },new("assistant","private-answer") { TurnId="a" }];
        temporary.Transcript = [new("你","private-question") { TurnId="a" },new("AI","private-answer") { TurnId="a" }];
        var revision = w.ReviseWithLinks(temporary,"a","private-answer","private-edited","review","once","","","",[],[]);
        store.Save(w);
        Check(!File.ReadAllText(path).Contains("private-") && w.UndoRevision(temporary,revision.Id)
            && temporary.Transcript.Last().Text == "private-answer", "Private edit or undo escaped the temporary editor");
        store.Save(w);
        var data = File.ReadAllText(path);
        Check(data.Contains("normal-edit") && !data.Contains("private-") && !data.Contains(temporary.Id),
            "Checkpoint included private text, attachment or temporary ID");
        Check(temporary.IsTemporary && !temporary.AllowsAutomaticMemory(true) && !temporary.AllowsChatLog(true)
            && normal.AllowsChatLog(true) && normal.AllowsAutomaticMemory(true) && !normal.AllowsChatLog(false),
            "Memory/log settings did not respect the owning chat");
        var other = w.CreateWindowView();
        Check(other.Sessions.All(s => s.Id != temporary.Id) && other.Find(temporary.Id) == null
            && other.FindSubmission(temporary.Id) == temporary, "Private chat leaked into shared history or lost its queued turn");
        bool rejected = false;
        try { other.ReviseWithLinks(temporary,"a","private-answer","wrong-window","review","once","","","",[],[]); }
        catch (InvalidOperationException) { rejected = true; }
        Check(rejected && temporary.Transcript.Last().Text == "private-answer", "Second window edited the private chat");
        rejected = false;
        try { w.ReviseWithLinks(temporary,"a","private-answer","shared-rule","review","global","","trigger","instruction",[],[]); }
        catch (InvalidOperationException) { rejected = true; }
        Check(rejected && w.ChatRules.Count == 0, "Temporary revision created a shared rule");
        normal.History = [new("assistant","ordinary") { TurnId="b" }];
        normal.Transcript = [new("AI","ordinary") { TurnId="b" }];
        var ordinaryRevision = w.ReviseWithLinks(normal,"b","ordinary","edited","review","once","","","",[],[]);
        Check(normal.Transcript.Last().Text == "edited" && w.UndoRevision(normal,ordinaryRevision.Id), "Ordinary revision regressed");
        store.Save(other);
        Check(!File.ReadAllText(path).Contains("private-"), "Another window saved a private draft");
        other.ReleaseWindowView();
        Check(w.TryActivate(normal.Id, _ => { }, out _) && w.Active.DraftInput == "normal-edit", "Original draft changed");
        Check(w.OpenTemporary(_ => { }) == temporary && temporary.DraftInput == "private-composer","Private draft lost");
        Check(!w.SaveTemporary(temporary, false, () => throw new Exception("Cancelled save invoked")), "Unconfirmed conversion");
        Check(!w.SaveTemporary(temporary, true, () => false) && temporary.IsTemporary, "Failed conversion was not rolled back");
        store.Save(w);
        var reader = new ConversationSessionWorkspace();
        Check(store.LoadInto(reader).Restored && reader.Active.Id == normal.Id && reader.Sessions.Count == 1,
            "Temporary draft displaced ordinary history");
        Check(w.SaveTemporary(temporary,true, () => { store.Save(w); return true; }), "Active conversion failed");
        Check(store.LoadInto(reader).Restored && reader.Active.Id == temporary.Id && reader.Active.History.Last().Content == "private-answer"
            && reader.Active.DraftAttachmentPaths.Single() == "private-file" && reader.Find(normal.Id)?.DraftInput == "normal-edit",
            "Converted chat incomplete or same-title original overwritten");
        var second = w.OpenTemporary(_ => { });
        second.DraftInput = "discard-marker";
        Check(w.DiscardTemporary(second) && w.Active == temporary && w.FindSubmission(second.Id) == null, "Discard failed");
        store.Save(w);
        Check(!File.ReadAllText(path).Contains("discard-marker"), "Discarded draft saved");
    });

    private static void TemporaryExcerpt(string root)
    {
        var store = new ConversationSessionStore(Path.Combine(root,"excerpt.json"));
        var w = new ConversationSessionWorkspace();
        var original = w.EnsureBootstrap();
        original.DraftInput = "ordinary-draft";
        var trial = w.OpenTemporary(_ => { });
        const string question = "private-first-ending";
        const string answer = "private-alternate. Selected line.";
        trial.History = [new("user",question) { TurnId="t" },new("assistant",answer) { TurnId="t" }];
        trial.Transcript = [new("你",question) { TurnId="t" },new("AI",answer) { TurnId="t" }];
        trial.SuggestTitleWhenDefault();
        trial.DraftInput = "private-unsent";
        var own = w.ReferenceSources(trial.Id).Where(s => s.Id == trial.Id);
        var matches = ChatReferenceSearch.Find(own, "Selected line", "raw");
        Check(matches.Count == 1 && matches[0].Session == trial, $"Add excerpt saw {matches.Count} private replies");
        var inBook = ChatReference.From(matches[0],"raw");
        trial.Manuscript = ChatManuscript.Empty.Append(inBook);
        Check(inBook.WithExcerpt("Selected line.").Title is "Temporary chat" or "临时对话",
            "The manuscript source contains a private question: " + inBook.Title);
        Check(trial.Manuscript.Text == answer && !w.ReferenceSources(null).Contains(trial), "Trial left the local editor");
        var full = ChatReference.From(trial,1,answer,"raw");
        Check(full.Resolve(w.ReferenceSources(full.SessionId))?.Text == answer &&
            full.WithExcerpt("Selected line.").Title == inBook.Title, "Could not narrow the local source");
        var selection = ChatReference.From(trial,1,"Selected line.","raw");
        var copy = w.CreateAndActivate(_ => { });
        Check(selection.Resolve(w.ReferenceSources(trial.Id)) is null, "Could browse the private source after switching");
        copy.DraftReference = selection with { InferPurpose=true };
        store.Save(w);
        var beforeDiscard = File.ReadAllText(store.Path);
        Check(w.OpenTemporary(_ => { }) == trial && w.DiscardTemporary(trial), "Could not discard the trial");
        store.Save(w);
        var reopened = new ConversationSessionWorkspace();
        Check(store.LoadInto(reopened).Restored && reopened.Active.Id == copy.Id &&
            reopened.Active.DraftReference?.Excerpt == "Selected line." && reopened.Sessions.Count == 2 &&
            reopened.Find(original.Id)?.DraftInput == "ordinary-draft", "Selected excerpt or original draft lost");
        Check(!beforeDiscard.Contains("private-") && !File.ReadAllText(store.Path).Contains("private-"),
            "Unselected trial text reached the regular draft via its reference title: " + reopened.Active.DraftReference?.Title);
        Check(reopened.Active.DraftReference?.Title == inBook.Title, "Lost temporary source label");
        var regular = reopened.Active;
        regular.Title = "first chapter";
        regular.Transcript = [new("AI","ordinary. Selected line.") { TurnId="r" }];
        Check(ChatReference.From(regular,0,"Selected line.","raw").Title == "first chapter",
            "Ordinary quote lost its source title");
    }
}
