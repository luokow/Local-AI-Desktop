using QwenLocalChat.Core;

public static class CreativeShotTests
{
    private static void CheckCaptionTrack()
    {
        var root=Directory.CreateTempSubdirectory("caption-track-");
        try
        {
            var owner = VideoSession.Create("three shots");
            var scenes = new List<VideoScene>();
            for (int i=0;i<3;i++)
            {
                string path=Path.Combine(root.FullName,i+".mp4");
                File.WriteAllText(path,"source "+i);
                string hash=CreativePiece.Digest("source "+i);
                var shot=owner.RecordOutput(new(owner.Id,"story",new(),VideoMediaInputs.TextOnly),"source"+i,path,hash);
                scenes.Add(new("action","prompt",2,shot.Id,hash));
            }
            const string text = "同一句。\n同一句。\n下一句。";
            var film=new VideoFilmPlan("v","story",scenes.ToArray(),new(Captions:text),12);
            var source=owner.Versions[^1];
            var master=owner.RecordEdit(source,"master.mp4","master",new(source.Id,new(),160,96,6,true,film));
            var target=film.Cues(text)[1];
            var track=QwenLocalChat.Captions.EditableCaptionTrack.Replace(owner,master!,target,"新句。");
            if (track?.Cues[1] != (target with {Text="新句。"}) || track.Cues[0]!=film.Cues(text)[0] ||
                track.Film.Finish.Captions!="同一句。\n新句。\n下一句。" || film.Finish.Captions!=text)
                throw new Exception("Caption replacement escaped the selected timing.");
            if (QwenLocalChat.Captions.EditableCaptionTrack.Replace(owner,master!,target,"一。\n二。")!=null)
                throw new Exception("Changing neighbouring time intervals must require another workflow.");
            var clean = new VideoFilmPlan("clean","story",scenes.ToArray(),new(),12) { BoardPreview=true };
            var exported = clean.AddPass("exported",master!.Id,new(Captions:text),out var rebuild);
            if (rebuild || exported.Subsequent is not [{ Captions:text }]) throw new Exception("Unexpected subtitle insertion.");
            var exportedVersion = owner.RecordEdit(source,"localized.mp4","localized",
                new(source.Id,new(),160,96,6,true,exported),select:false)!;
            var history=new VideoSessionWorkspace();
            history.ReplaceAll([owner],owner.Id);
            var store=new VideoSessionStore(Path.Combine(root.FullName,"video-sessions.json"));
            store.Save(history);
            var reopened=new VideoSessionWorkspace();
            if (!store.LoadInto(reopened).Restored) throw new Exception("Missing reopened subtitle source");
            var recovered=reopened.Active.Versions.Single(v=>v.Id==exportedVersion.Id);
            var localized = QwenLocalChat.Captions.EditableCaptionTrack.Replace(reopened.Active,recovered,target,"译后的第二句。");
            if (localized?.Film.Finish.HasEffects != false || localized.Film.Subsequent is not [{ Captions:"同一句。\n译后的第二句。\n下一句。" }]
                || localized.Cues[0] != new VideoCue("同一句。",0,2) || localized.Cues[1] != (target with { Text="译后的第二句。" }))
                throw new Exception("A single explicit subtitle pass was not replaced in place.");
            var rebuilt = Path.Combine(root.FullName,"new.mp4");
            File.WriteAllText(rebuilt,"film");
            var carried = owner.RecordEdit(source,rebuilt,CreativePiece.Digest("film"),
                new(source.Id,new(),160,96,6,true,localized.Film),select:false)!;
            var book = new CreativeStudio();
            var work = book.NewWork("末班渡船");
            var words = book.WriteNote(work.Id,StudioKind.Term,"码头","pier");
            var name = book.WriteNote(work.Id,StudioKind.Address,"船长","captain");
            var prop = book.WriteNote(work.Id,StudioKind.Prop,"信笺","a letter");
            var original = new CreativePiece(StudioArea.Video,owner.Id,"original","localized","",
                Cue:new(2,4,target.Text));
            var trip = book.Send(original,StudioArea.Translation,"translator",work.Id,
                [name.Id,prop.Id,words.Id],"English","这句加重语气");
            book.Rename(words.Id,"新版本");
            var output = new CreativePiece(StudioArea.Translation,"translator","translation","edit","",
                Cue:new(2,4,localized.Cues[1].Text));
            if (!CreativeShotAnchor.TryCreate(owner,carried,2,localized.Cues[1],out var here,out _)) throw new Exception("no cue");
            var published = new CreativePiece(StudioArea.Video,owner.Id,"caption",carried.OutputSha256!,"",
                Locator:System.Text.Json.JsonSerializer.Serialize(here),Cue:output.Cue);
            var record = book.RememberCaptionExport(work.Id,original,output,published,"clip.srt",new string('e',64),DateTimeOffset.Now);
            var next = book.NextCaption(record,owner,localized);
            if (next == null || next.Source.Cue != new CreativeTiming(4,6,"下一句。") ||
                next.Source.Session!=owner.Id || !next.Source.Item.StartsWith(carried.Id+"/3/") ||
                next.Source.Version!=carried.OutputSha256 || next.Language!="English" || next.WorkId!=work.Id ||
                !next.Picks.SequenceEqual(new[]{name,words}) || next.Instruction!="" || book.Trips.Count!=1)
                throw new Exception("Next caption lost timing, version or terminology, or created a draft before confirmation");
            if (book.NextCaption(record with { Withdrawn=true },owner,localized)!=null ||
                book.NextCaption(record with { Version=published with { Version=new string('c',64) } },owner,localized)!=null ||
                book.NextCaption(record,owner,localized with { Film=exported })!=null ||
                book.NextCaption(record with { Version=next.Source },owner,localized)!=null)
                throw new Exception("Stale caption version accepted.");
            var later = QwenLocalChat.Captions.EditableCaptionTrack.Replace(owner,carried,localized.Cues[2],"译后的第三句。");
            if (later?.Film.Subsequent is not [{ Captions:"同一句。\n译后的第二句。\n译后的第三句。" }])
                throw new Exception("A later subtitle replacement lost the earlier translated cue.");
            var mixed = exported with { Subsequent=[new(Captions:text),new(Denoise:true)] };
            var mixedVersion = owner.RecordEdit(source,"mixed.mp4","mixed",
                new(source.Id,new(),160,96,6,true,mixed),select:false)!;
            if (QwenLocalChat.Captions.EditableCaptionTrack.Replace(owner,mixedVersion,target,"不应改") != null)
                throw new Exception("A subtitle layer mixed with another pass must not be rebuilt.");
            File.Delete(owner.Versions[0].OutputPath);
            if (book.NextCaption(record,owner,localized)!=null) throw new Exception("Next cue offered with a missing source.");
            if (QwenLocalChat.Captions.EditableCaptionTrack.Replace(owner,master!,target,"新句。")!=null)
                throw new Exception("Missing shot accepted for rebuilding.");
        }
        finally { root.Delete(true); }
    }

    private static VideoEditPlan ParseClipCommand(string command) =>
        VideoEditPlanner.Plan(command, new VideoEditContext(7, true));

    private static void CheckRetakeDraftOwnership(VideoSessionWorkspace workspace, VideoSessionStore store,
        CreativeShotRetakeDraft retake, string otherVersion)
    {
        const string revised = "只重拍第2镜，白帆向左飘。";
        const string independent = "unsubmitted independent draft";
        var prepared = workspace.Active;
        foreach (var text in new[] { "Reshoot shot 2, ", retake.Command, "只重拍第二镜，船靠岸。", revised })
        {
            var edit = ParseClipCommand(text);
            if (!prepared.IsPreparedRetakeCommand(edit)) throw new Exception("The prepared shot lost its own edit.");
            prepared.CaptureClipCommand(text, retake.Command, edit);
            if (prepared.DraftPrompt != text) throw new Exception("A new retake direction did not replace the previous one.");
        }
        foreach (var temporary in new[] { "这版静音", "只保留前一秒并静音", "重拍第1镜，白帆向右飘。",
            "Reshoot shot 1, keep the boat still", "只重拍第2镜吗？" })
        {
            var edit = ParseClipCommand(temporary);
            if (edit.Kind == VideoEditIntentKind.None || prepared.IsPreparedRetakeCommand(edit))
                throw new Exception("A temporary command was treated as the prepared shot.");
            prepared.CaptureClipCommand(temporary, revised, edit);
            if (prepared.DraftPrompt != revised || prepared.PreviousDraft?.Editor.Text != independent)
                throw new Exception("A temporary clip command replaced the edited retake.");
        }
        // A paste can arrive before the new direction reaches the autosave timer.
        const string next = "Reshoot shot 2, sail left";
        var beforePaste = prepared.IsPreparedRetakeCommand(ParseClipCommand(next)) ? next : prepared.DraftPrompt;
        prepared.CaptureClipCommand("mute", beforePaste, ParseClipCommand("mute"));
        if (prepared.DraftPrompt != next) throw new Exception("The most recent direction was lost before autosave.");
        prepared.CaptureClipCommand(revised, next, ParseClipCommand(revised));
        if (!prepared.SelectVersion(otherVersion)) throw new Exception("Missing preview version.");
        // The picker still holds the pre-edit command when it changes the selected version.
        prepared.CaptureClipCommand(revised, retake.Command, ParseClipCommand(revised));
        prepared.CaptureClipCommand("这版静音", revised, ParseClipCommand("这版静音"));
        if (prepared.DraftPrompt != revised || prepared.TryResolveCreativeRetake(prepared.SelectedVersion!, 2, out _) ||
            !prepared.SelectVersion(retake.Anchor.VersionId))
            throw new Exception("Switching playback changed the owner of the retake draft.");
        store.Save(workspace);
        workspace = new VideoSessionWorkspace();
        if (!store.LoadInto(workspace).Restored || workspace.Active.DraftPrompt != revised ||
            !workspace.Active.TryResolveCreativeRetake(workspace.Active.SelectedVersion!, 2, out var chosen) ||
            chosen?.ReturnId != retake.ReturnId || workspace.Active.PreviousDraft?.Editor.Text != independent)
            throw new Exception("Previewing another take lost the edited retake on reopen.");
        foreach (var (frame, text) in new (string?, string)[] { (null, revised), ("replacement.png", "只重拍第2镜，船掉头。") })
        {
            var active = workspace.Active;
            active.FirstFramePath = frame;
            active.CaptureClipCommand(text, retake.Command, ParseClipCommand(text));
            if (active.DraftPrompt != text || active.TryResolveCreativeRetake(active.SelectedVersion!, 2, out _))
                throw new Exception("A changed opening must keep the retake text but block shooting.");
            active.CaptureClipCommand("这版静音", text, ParseClipCommand("这版静音"));
            store.Save(workspace);
            workspace = new VideoSessionWorkspace();
            if (!store.LoadInto(workspace).Restored || workspace.Active.DraftPrompt != text ||
                workspace.Active.FirstFramePath != frame || workspace.Active.PreviousDraft?.Editor.Text != independent)
                throw new Exception("Changing the opening lost the retake or its independent draft on reopen.");
        }

        var session = workspace.Active;
        if (!session.RestoreDraft() || session.DraftPrompt != independent) throw new Exception("Missing independent draft.");
        session.ConditioningMode = "first_frame";
        session.FirstFramePath = retake.ImagePath;
        const string unsaved = "独立稿刚补上的灯塔。";
        session.CaptureClipCommand("这版静音", unsaved, ParseClipCommand("这版静音"));
        session.CaptureClipCommand(revised, unsaved, ParseClipCommand(revised));
        if (session.DraftPrompt != unsaved || session.PrepareCreativeShotRetake(retake, out var reason) ||
            reason != "pending-retake" || !session.TryResolveCreativeRetake(session.SelectedVersion!, 2, out var adopted) ||
            adopted != null)
            throw new Exception("Choosing the same file must not turn an independent draft into a retake.");
        if (session.WithdrawCreativeRetake(retake.ReturnId!) || session.CreativeShotRetake != null ||
            session.FirstFramePath != retake.ImagePath || session.ConditioningMode != "first_frame" || session.DraftPrompt != unsaved ||
            session.PreviousDraft is not { Media.FirstFramePath: "replacement.png", Editor.Text: "只重拍第2镜，船掉头。",
                SourceId: null, Continuation: null })
            throw new Exception("Withdrawing the retake cleared an independently selected opening.");

        // A continuation can refer to the same file while belonging to a different take.
        if (!session.SelectVersion(otherVersion) ||
            !session.ContinueFrom(session.SelectedVersion!, new(retake.ImagePath, retake.ImageSha256, 0, 0)) ||
            !session.SelectVersion(retake.Anchor.VersionId) || !session.PrepareCreativeShotRetake(retake, out _))
            throw new Exception("Could not set up the other take's continuation.");
        session.CaptureClipCommand(revised, retake.Command, ParseClipCommand(revised));
        if (!session.WithdrawCreativeRetake(retake.ReturnId!) || session.DraftPrompt != revised ||
            session.FirstFramePath != null || !session.RestoreDraft() ||
            session.DraftSourceId != otherVersion || session.DraftContinuation?.FramePath != retake.ImagePath)
            throw new Exception("Withdrawing a retake discarded another take's continuation.");
    }

    private static void CheckBlockedRetakeUndo(VideoSessionStore store, VideoSessionWorkspace workspace, string returnId)
    {
        store.Save(workspace);
        var before = File.ReadAllBytes(store.Path);
        var blocked = new IOException("Blocked video history write");
        try
        {
            workspace.Active.WithdrawCreativeRetake(returnId, () => throw blocked);
            throw new Exception("A failed retake withdrawal was reported as saved.");
        }
        catch (IOException error) when (error == blocked) { }

        // An unrelated autosave or shutdown must still write the exact pre-undo session.
        store.Save(workspace);
        if (!File.ReadAllBytes(store.Path).SequenceEqual(before))
            throw new Exception("A later save leaked the failed withdrawal into video history.");
    }

    private static void CheckSwappedRetakeOnUndo(VideoSessionStore store, CreativeShotRetakeDraft retake)
    {
        foreach (var held in new[] { false, true })
        foreach (var pick in new[] { "swapped", "manual-tail", "repicked", "same-path-swap", "manual-first" })
        {
            var session = new VideoSession { Id = retake.Anchor.SessionId, DraftPrompt = "独立原稿" };
            session.SetTransferredImages([(retake.ImagePath, retake.ImageSha256)], firstFrame: true);
            var workspace = new VideoSessionWorkspace();
            workspace.ReplaceAll([session], session.Id);
            if (!session.PrepareCreativeShotRetake(retake, out _)) throw new Exception("Missing prepared frame.");
            if (pick == "manual-first")
            {
                session.ReleaseTransferredFrame(first: true);
                session.FirstFramePath = retake.ImagePath;
            }
            else
            {
                session.ConditioningMode = "first_last_frame";
                session.ReleaseTransferredFrame(first: false);
                session.LastFramePath = pick is "manual-tail" or "same-path-swap" ? retake.ImagePath : "manual.png";
            }
            if (pick is "swapped" or "same-path-swap" or "repicked")
            {
                session.SwapTransferredFrames();
                (session.FirstFramePath, session.LastFramePath) = (session.LastFramePath, session.FirstFramePath);
            }
            if (pick == "repicked")
            {
                session.ReleaseTransferredFrame(first: false);
                session.LastFramePath = retake.ImagePath;
            }
            if (held && !session.RestoreDraft()) throw new Exception("Missing independent draft.");
            store.Save(workspace);
            if (!store.LoadInto(workspace).Restored) throw new Exception("Failed to reopen pending retake.");
            CheckBlockedRetakeUndo(store, workspace, retake.ReturnId!);
            if (workspace.Active.WithdrawCreativeRetake(retake.ReturnId!, () => store.Save(workspace)) == held)
                throw new Exception("Withdrawal changed the wrong draft.");
            if (!store.LoadInto(workspace).Restored) throw new Exception("Failed to reopen after undo.");
            session = workspace.Active;
            if (held && !session.RestoreDraft()) throw new Exception("Withdrawing an edited take removed it.");
            var opening = pick == "manual-tail" ? null : pick is "same-path-swap" or "manual-first" ? retake.ImagePath : "manual.png";
            var ending = pick is "manual-tail" or "repicked" ? retake.ImagePath : null;
            if (session.FirstFramePath != opening || session.LastFramePath != ending || session.DraftPrompt != retake.Command ||
                session.DraftSourceId != null || session.DraftContinuation != null || session.CreativeShotRetake != null ||
                session.TransferredImages != null || !session.RestoreDraft() || session.DraftPrompt != "独立原稿" ||
                session.FirstFramePath != retake.ImagePath || session.TransferredImages?.FirstFrame != retake.ImageSha256)
                throw new Exception($"Withdrawing {pick} removed a user pick or kept the adopted frame (held={held}).");
        }
    }

    private static void CheckPreviousRetakeOnUndo(VideoSessionStore store, CreativeShotRetakeDraft retake)
    {
        const string original = "未发稿，灯塔在左边。";
        const string revised = "只重拍第2镜，白帆向左飘。";
        string[] references = ["ref-1/same.png", "ref-2/same.png"];
        var settings = new VideoGenerationOverrides { Steps = 14, Seed = 149, RandomSeed = false };
        foreach (var change in new[] { "unchanged", "text", "parameters", "independent" })
        {
            var session = new VideoSession { Id = retake.Anchor.SessionId, DraftPrompt = original,
                JobOverrides = settings, ReferenceImagePaths = [.. references] };
            var workspace = new VideoSessionWorkspace();
            workspace.ReplaceAll([session], session.Id);
            if (!session.PrepareCreativeShotRetake(retake, out _)) throw new Exception("Missing prepared retake.");
            if (change == "text") session.CaptureClipCommand(revised, retake.Command, ParseClipCommand(revised));
            if (change == "parameters") session.JobOverrides = settings with { Seed = 4321, Steps = 17 };
            if (change == "unchanged")
            {
                // Older saves contain a fully populated panel beside a sparse independent draft.
                session.JobOverrides = settings with { Width = 640, Height = 384, DurationSeconds = 8,
                    QualityMode = VideoQuality.Manual, AutomaticMedia = false, AutomaticDuration = false };
                store.Save(workspace);
                var saved = System.Text.Json.Nodes.JsonNode.Parse(File.ReadAllText(store.Path))!;
                saved["sessions"]![0]!["creativeShotRetake"]!.AsObject().Remove("initialParameters");
                saved["sessions"]![0]!.AsObject().Remove("transferredImages");
                File.WriteAllText(store.Path, saved.ToJsonString());
                if (!store.LoadInto(workspace).Restored) throw new Exception("Missing legacy retake.");
                session = workspace.Active;
            }
            session.LastStatus = "Saved take";
            CheckBlockedRetakeUndo(store, workspace, retake.ReturnId!);
            if (!session.RestoreDraft() || session.DraftPrompt != original) throw new Exception("Missing original draft.");
            if (change == "independent") session.JobOverrides = settings with { Seed = 250 };
            var expected = session.JobOverrides;
            store.Save(workspace);
            if (!store.LoadInto(workspace).Restored) throw new Exception("Missing saved previous draft.");
            session = workspace.Active;
            CheckBlockedRetakeUndo(store, workspace, retake.ReturnId!);
            if (session.WithdrawCreativeRetake(retake.ReturnId!, () => store.Save(workspace)) || session.CreativeShotRetake != null ||
                session.DraftPrompt != original || session.JobOverrides != expected || !session.ReferenceImagePaths.SequenceEqual(references))
                throw new Exception("Undo changed the foreground independent draft or offered to restore it over itself.");
            if (change is "unchanged" or "independent")
            {
                if (session.RestoreDraft()) throw new Exception("An untouched retake survived undo.");
                continue;
            }
            if (!store.LoadInto(workspace).Restored || workspace.Active.CreativeShotRetake != null)
                throw new Exception("Missing saved undo.");
            session = workspace.Active;
            if (!session.RestoreDraft() || session.DraftSourceId != null || session.DraftContinuation != null ||
                session.FirstFramePath != null || session.ConditioningMode != "text" ||
                session.DraftPrompt != (change == "text" ? revised : retake.Command) ||
                session.JobOverrides != (change == "parameters" ? settings with { Seed = 4321, Steps = 17 } : settings) ||
                !session.RestoreDraft() || session.DraftPrompt != original || !session.ReferenceImagePaths.SequenceEqual(references))
                throw new Exception("Undo discarded the edited previous retake or restored a withdrawn frame.");
        }
    }

    public static void AnchorsRejectReplacedShotAndKeepPriorDraft()
    {
        VideoRenderTimingTests.ShotSelection();
        VideoRenderTimingTests.CaptionHistory();
        CheckCaptionTrack();
        var session = VideoSession.Create("fixture");
        var first = session.RecordOutput(new VideoQueuedJob(session.Id, "first", new VideoGenerationSettings(), VideoMediaInputs.TextOnly),
            "first", "first.mp4", "1111");
        var second = session.RecordOutput(new VideoQueuedJob(session.Id, "second", new VideoGenerationSettings(), VideoMediaInputs.TextOnly),
            "second", "second.mp4", "2222");
        var film = new VideoFilmPlan("film", "two shots", [
            new("walk", "walk", 3, first.Id, "1111"), new("wave", "wave", 4, second.Id, "2222")], new(), 24);
        var joined = session.RecordEdit(second, "joined.mp4", "3333", new VideoClipEdit(second.Id, new(), 864, 480, 7, false, film))!;
        if (!CreativeShotAnchor.TryCreate(session, joined, 2, new VideoCue("hello", 3, 7), out var anchor, out var createError) || anchor is null)
            throw new Exception("anchor was not created: " + createError);
        if (!CreativeShotAnchor.TryCreate(session,joined,2,new VideoCue("later",4,5),out var later,out _) ||
            later?.PositionSeconds!=4 || later.ShotClipId!=second.Id ||
            !CreativeShotAnchor.TryCreate(session,joined,2,new VideoCue("across",2,4),out var spanning,out _) ||
            spanning?.PositionSeconds!=3) throw new Exception("Cue seek must stay inside the selected shot.");
        var workspace = new VideoSessionWorkspace();
        workspace.ReplaceAll([session], session.Id);
        if (!CreativeShotLocator.TryResolve(workspace, anchor, out var resolved, out var resolveError) || resolved?.Scene.ClipId != second.Id)
            throw new Exception("anchor did not resolve: " + resolveError);
        session.DraftPrompt = "unsubmitted independent draft";
        var draft = new CreativeShotRetakeDraft(anchor, "edited.png", "abcd", "只重拍第2镜，","return-A");
        if (!session.PrepareCreativeShotRetake(draft, out var prepareError) || session.PreviousDraft?.Editor.Text != "unsubmitted independent draft")
            throw new Exception("prior draft was not retained: " + prepareError);
        if (!session.PrepareCreativeShotRetake(draft,out _) || session.PreviousDraft?.Editor.Text != "unsubmitted independent draft")
            throw new Exception("repeated retake replaced previous draft");
        if (!session.TryResolveCreativeRetake(joined,2,out var adopted) || adopted?.ReturnId!="return-A")
            throw new Exception("The original shot lost its approved opening.");
        var other=session.RecordEdit(joined,"another.mp4","5555",
            new(joined.Id,new(),864,480,7,false,film with { Id="another" }))!;
        if (session.SelectedVersion != other || session.TryResolveCreativeRetake(other,2,out _))
            throw new Exception("Switching versions silently used the same shot number on another film.");
        var folder = Directory.CreateTempSubdirectory("retake-anchor-");
        try
        {
            var store = new VideoSessionStore(Path.Combine(folder.FullName,"video-sessions.json"));
            store.Save(workspace);
            var reopened = new VideoSessionWorkspace();
            if (!store.LoadInto(reopened).Restored || reopened.Active.SelectedVersion is not { } shown ||
                shown.Id!=other.Id || reopened.Active.TryResolveCreativeRetake(shown,2,out _) ||
                !reopened.Active.SelectVersion(joined.Id) ||
                !reopened.Active.TryResolveCreativeRetake(reopened.Active.SelectedVersion!,2,out var restored) ||
                restored?.ReturnId!="return-A")
                throw new Exception("Retake no longer bound to the chosen film on reopen.");
            CheckRetakeDraftOwnership(reopened, store, draft, other.Id);
            CheckPreviousRetakeOnUndo(store, draft);
            CheckSwappedRetakeOnUndo(store, draft);
        }
        finally { folder.Delete(true); }
        if (!session.SelectVersion(joined.Id) || session.TryResolveCreativeRetake(joined,1,out _) ||
            !session.TryResolveCreativeRetake(joined,2,out adopted) || adopted?.ImagePath!="edited.png")
            throw new Exception("Switching back must restore only the original shot.");
        session.FirstFramePath = "another.png";
        if (session.TryResolveCreativeRetake(joined,2,out _))
            throw new Exception("An unrelated image silently replaced a prepared opening.");
        session.FirstFramePath = "edited.png";
        if (!session.RestoreDraft() || !session.SelectVersion(other.Id) ||
            !session.TryResolveCreativeRetake(other,2,out var unrelated) || unrelated!=null ||
            !session.RestoreDraft() || session.TryResolveCreativeRetake(other,2,out _) ||
            !session.SelectVersion(joined.Id))
            throw new Exception("The retake binding should follow the active draft only.");
        session.WithdrawCreativeRetake("return-B");
        if (session.CreativeShotRetake == null) throw new Exception("unrelated choice cleared retake");
        session.WithdrawCreativeRetake("return-A");
        if (!session.SelectVersion(other.Id) || !session.TryResolveCreativeRetake(other,2,out adopted) ||
            adopted!=null || !session.SelectVersion(joined.Id)) throw new Exception("An ordinary manual retake was blocked.");
        if (session.DraftPrompt != "unsubmitted independent draft" || session.FirstFramePath != null ||
            session.DraftContinuation != null || session.CreativeShotRetake != null) throw new Exception("retake survived undo");
        session.PrepareCreativeShotRetake(draft,out _);
        session.DraftPrompt = "edited by hand";
        if (!session.WithdrawCreativeRetake("return-A") || session.DraftPrompt != "edited by hand" || session.FirstFramePath != null ||
            !session.RestoreDraft() || session.DraftPrompt != "unsubmitted independent draft") throw new Exception("manual edit lost");
        session.PrepareCreativeShotRetake(draft,out _);
        var revised = film.Retake(2, "change") with { ParentId = joined.Id };
        var replacement = session.RecordEdit(joined, "replacement.mp4", "4444", new VideoClipEdit(joined.Id, new(), 864, 480, 7, false, revised))!;
        if (!CreativeShotLocator.TryResolve(workspace, anchor, out _, out _))
            throw new Exception("a separate replacement changed the original anchor");
        if (!session.SelectVersion(joined.Id) || !session.RebindSelected(joined.Id, "joined.mp4", "moved.mp4", "3333"))
            throw new Exception("fixture did not replace the selected version");
        if (CreativeShotLocator.TryResolve(workspace, anchor, out _, out var staleError) || staleError != "version-replaced")
            throw new Exception("replaced version was accepted: " + staleError);
        if (session.TryResolveCreativeRetake(session.SelectedVersion!,2,out _))
            throw new Exception("Moved version retained the old retake address.");
        if (!session.RestoreDraft() || session.DraftPrompt != "unsubmitted independent draft")
            throw new Exception("prior draft did not restore");
    }
}
