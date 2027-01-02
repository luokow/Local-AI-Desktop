using QwenLocalChat.Core;

internal static class VideoSignVoiceTests
{
    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }

    private static void Reject(Action action, string reason)
    {
        try { action(); }
        catch (InvalidDataException error) when (error.Message == reason) { return; }
        throw new InvalidOperationException($"Expected {reason}.");
    }

    private static VideoClipVersion Take(VideoSession owner, string name) =>
        owner.RecordOutput(new(owner.Id, "local", new(), VideoMediaInputs.TextOnly),
            name, name + ".mp4", CreativePiece.Digest(name));

    private static VideoClipVersion Save(VideoSession owner, VideoClipVersion parent, string name,
        VideoClipChanges changes, VideoFilmPlan? film = null, double seconds = 8) =>
        owner.RecordEdit(parent, name + ".mp4", CreativePiece.Digest(name),
            new(parent.Id, changes, 320, 192, seconds, true, film), select: false)
        ?? throw new InvalidOperationException(name);

    private static VideoFilmPlan TwoShots(VideoClipVersion a, VideoClipVersion b, double cut, bool voiced)
    {
        const string lines = "出发。\n靠岸。";
        return new VideoFilmPlan("timeline", "private directions", [
            new("a", "", cut, a.Id, a.OutputSha256), new("b", "", 8 - cut, b.Id, b.OutputSha256)
        ], voiced ? new(Narration: lines, VoiceEngine: VideoFinish.RecordedH3) : new(), 24,
            H3Recordings: voiced ? [
                new("出发。", "one.wav", CreativePiece.Digest("one")),
                new("靠岸。", "two.wav", CreativePiece.Digest("two"))
            ] : null)
        { Rendered = new(24, [(int)Math.Round(cut * 24), 192]) };
    }

    public static void EditOrder()
    {
        var work = new VideoSessionWorkspace();
        var owner = work.EnsureBootstrap();
        owner.DraftPrompt = "手改";
        var a = Take(owner, "picture");
        var film = new VideoFilmPlan("voice", "", [new("", "", 8, a.Id, a.OutputSha256)],
            new(Narration: "出发。", VoiceEngine: VideoFinish.RecordedH3), 0,
            H3Recordings: [new("出发。", "line.wav", CreativePiece.Digest("line"))]);
        var b = Save(owner, a, "voice", new(), film);
        VideoClipVersion Mix(VideoClipVersion picture, string name) =>
            Save(owner, picture, name, new() { VoiceSourceVersionId = b.Id },
                VideoVoiceMix.Prepare(owner, picture, b, 8, true));

        VideoClipVersion Mark(VideoClipVersion current, string name, double x)
        {
            var src = VideoSignSource.Resolve(owner, current);
            var sign = new VideoSignEdit("路", null, null, 0, 2, false,
                [new(0, new(x,.1,.2,.2), new(.35,.1,.1,.6))]) { SourceVersionId = src.Picture.Id };
            return Save(owner, current, name, new() { Sign = sign });
        }

        var left = Mark(a, "left", .1);
        var mixed = Mix(left, "left-voice");
        var reverse = Mix(a, "voice-first");
        var alternate = Mark(reverse, "voice-left", .1);
        Check(owner.SelectVersion(mixed.Id), "select the mixed sign");
        var folder = Directory.CreateTempSubdirectory("sign-voice-");
        try
        {
            var store = new VideoSessionStore(Path.Combine(folder.FullName, "video-sessions.json"));
            store.Save(work);
            work = new();
            Check(store.LoadInto(work).Restored, "reopen");
            owner = work.Active;
            var chosen = owner.SelectedVersion!;
            var src = VideoSignSource.Resolve(owner, chosen);
            Check(src.Picture.Id == a.Id && src.Soundtrack?.Id == mixed.Id &&
                src.Previous?.Keys[0] is { Box.X: .1, Occlusion.X: .35 }, "clean picture plus exact mixed audio");
            var right = Mark(chosen, "right", .65);
            var again = VideoSignSource.Resolve(owner, right);
            Check(again.Picture.Id == a.Id && again.Soundtrack?.Id == right.Id &&
                again.Previous?.Keys[0].Box.X == .65 && src.Previous!.Keys[0].Box.X == .1,
                "repeated edits cannot bake in either mark");
            var inverse = owner.Versions.Single(v => v.Id == alternate.Id);
            var before = VideoSignSource.Resolve(owner, inverse);
            Check(before.Picture.Id == reverse.Id && before.Soundtrack == null &&
                before.Previous?.Keys[0].Box.X == .1, "reverse order keeps the mixed base");
            Check(VideoVoiceMix.SourceVersionId(owner,right) == b.Id &&
                VideoVoiceMix.SourceVersionId(owner,inverse) == b.Id && owner.DraftPrompt == "手改",
                "independent voice attribution and draft");
            var originalVoice = owner.Versions.Single(v => v.Id == b.Id);
            Reject(() => VideoVoiceMix.Prepare(owner, right, originalVoice, 8, true), "voice-mix-embedded");
            var crop = Save(owner, right, "cropped", new(Left: 2));
            Reject(() => VideoSignSource.Resolve(owner, crop), "sign-history");
            var bad = Save(owner, chosen, "bad", new() { Sign = src.Previous! with { SourceVersionId = b.Id } });
            Reject(() => VideoSignSource.Resolve(owner, bad), "sign-history");
            var clean = owner.Versions.Single(v => v.Id == a.Id);
            var oldMark = owner.Versions.Single(v => v.Id == left.Id);
            var legacy = Save(owner, clean, "before-source-ids",
                new() { Sign = src.Previous! with { SourceVersionId = null } });
            var updated = Mark(legacy, "new-keys", .6);
            Check(VideoSignSource.Resolve(owner, updated).Picture.Id == clean.Id,
                "a legacy sign without a source ID stays editable after saving explicit provenance");
            var incorrect = Save(owner, oldMark, "wrong-parent", chosen.Edit!.Changes,
                chosen.Edit.Film! with { Scenes = [new("", "", 8, clean.Id, clean.OutputSha256)] });
            Reject(() => VideoSignSource.Resolve(owner, incorrect), "sign-history");
            var altered = Save(owner, oldMark, "wrong-digest", chosen.Edit.Changes,
                chosen.Edit.Film! with { Scenes = [new("", "", 8, oldMark.Id, clean.OutputSha256)] });
            Reject(() => VideoSignSource.Resolve(owner, altered), "source-changed");
            var joined = Save(owner, clean, "joined", new(), TwoShots(clean,right,3,false));
            Reject(() => VideoSignSource.Resolve(owner, joined), "sign-history");
            Reject(() => VideoVoiceMix.Prepare(owner, joined, originalVoice, 8, true), "voice-mix-embedded");
            var basic = Save(owner, clean, "plain-crop", new(Left: 2));
            Check(VideoSignSource.Resolve(owner, basic).Picture == basic, "first sign keeps an earlier crop");
            Check(owner.SelectedVersionId == chosen.Id, "failed edits did not change the selection");
        }
        finally { folder.Delete(recursive: true); }
    }

    public static void OldBranch()
    {
        var work = new VideoSessionWorkspace();
        var owner = work.EnsureBootstrap();
        owner.Title = "渡口";
        owner.DraftPrompt = "甲手改";
        owner.ConditioningMode = "first_frame";
        owner.FirstFramePath = "third.png";
        var other = VideoSession.Create(owner.Title);
        other.DraftPrompt = "乙手改";
        other.FirstFramePath = "similar.png";
        work.ReplaceAll([owner,other],owner.Id);
        var third = CreativePiece.Digest("third image");
        var first = owner.RecordOutput(new(owner.Id, "靠岸", new() { RandomSeed = false, Seed = 19 },
            new(VideoConditioningMode.FirstFrame, "third.png"))
        {
            Origin = new(new("靠岸"), null, "local", null, new Dictionary<string,string> { ["third.png"] = third })
        }, "first", "first.mp4", CreativePiece.Digest("first"));
        var original = Take(owner, "original-second");
        var second = Take(owner, "second");
        var cut = TwoShots(first, original, 3, false).Retake(2, "朝北望")
            .Complete(1,second.Id,second.OutputSha256!) with { Finish = new(Captions: "等我。\n在北岸等我。") };
        var clean = Save(owner, second, "clean", new(), cut);
        var sign = new VideoSignEdit("渡口", null, null, 3, 7, true,
            [new(3, new(.1,.1,.2,.2), new(.2,.1,.1,.2))]) { SourceVersionId = clean.Id };
        var marked = Save(owner, clean, "marked", new() { Sign = sign });
        var spoken = Save(owner, second, "spoken", new(), TwoShots(first, second, 3, true));
        var mixed = Save(owner, marked, "b", new() { VoiceSourceVersionId = spoken.Id },
            VideoVoiceMix.Prepare(owner, marked, spoken, 8, true));
        var later = Take(owner, "other-branch");
        Check(owner.SelectVersion(mixed.Id), "select b before reopening");
        var folder = Directory.CreateTempSubdirectory("video-branch-");
        try
        {
            var store = new VideoSessionStore(Path.Combine(folder.FullName,"video-sessions.json"));
            void Reopen()
            {
                store.Save(work);
                work = new();
                Check(store.LoadInto(work).Restored, "reopen the same work");
                owner = work.Active;
            }
            Reopen();
            var chosen = owner.SelectedVersion!;
            var source = VideoSignSource.Resolve(owner, chosen);
            Check(chosen.Id == mixed.Id && source.Picture.Id == clean.Id && source.Soundtrack == chosen &&
                source.Picture.Edit?.Film?.Finish.Captions == "等我。\n在北岸等我。", "keep b's picture and sound");
            var shots = source.Picture.Edit!.Film!.Scenes;
            var opening = owner.Versions.Single(v => v.Id == shots[0].ClipId);
            Check(opening.Id == first.Id && opening.Request?.Media.FirstFramePath == "third.png" &&
                opening.Request.Origin?.MediaHashes["third.png"] == third && shots[1].Replaces == original.Id &&
                shots[1].ClipId == second.Id && chosen.Edit?.Film?.H3Recordings is [{ Path: "one.wav" }, { Path: "two.wav" }],
                "reopening lost the chosen opening, second-shot replacement or independent recordings");
            var key = source.Previous!.Keys.Single();
            var move = source.Previous with { Keys = [key with { Box = key.Box with { X = .6 } }] };
            var moved = owner.RecordEdit(chosen, "moved.mp4", CreativePiece.Digest("moved"),
                new(chosen.Id, new() { Sign = move }, 320, 192, 8, true))!;
            Reopen();
            var saved = owner.SelectedVersion!;
            var prior = owner.PreviousVersion(saved);
            Check(saved.Id == moved.Id && prior?.Id == mixed.Id,
                $"Moving b's sign must compare with b.mp4, got {prior?.OutputPath}.");
            Check(owner.PreviousVersion(prior!)?.Id == marked.Id && VideoVoiceMix.SourceVersionId(owner,saved) == spoken.Id &&
                VideoSignSource.Resolve(owner,saved).Previous?.Keys[0] is { Box.X: .6, Occlusion.X: .2 } &&
                VideoSignSource.Resolve(owner,prior!).Previous?.Keys[0].Box.X == .1, "changed b or lost the voice source");
            Check(!VideoSessionOutputRelocation.TrySavePrevious(owner, saved, prior!, () => false) &&
                owner.SelectedVersionId == moved.Id, "failed save must keep the moved version");
            Check(VideoSessionOutputRelocation.TrySavePrevious(owner, saved, prior!, () => true) &&
                owner.SelectedVersionId == mixed.Id, "return to the chosen branch");
            var cropped = Save(owner, prior!, "cropped", new(Left: 4));
            Check(owner.PreviousVersion(cropped) == prior &&
                owner.PreviousVersion(owner.Versions.Single(v => v.Id == later.Id)) == prior,
                "use the edited take for a crop and chronological order for an independent take");
            var frame = new VideoContinuation("pause.png", CreativePiece.Digest("pause"), 3.5, 84);
            Check(owner.ContinueFrom(owner.SelectedVersion!, frame), "continue from b");
            Reopen();
            Check(owner.DraftSourceId == mixed.Id && owner.DraftContinuation == frame, "reopen the paused frame");
            var job = new VideoQueuedJob(owner.Id, "开船", new() { Seed = 37, RandomSeed = false },
                new(VideoConditioningMode.FirstFrame, owner.FirstFramePath))
            {
                Origin = new(new("开船"), owner.DraftSourceId, "local", null,
                    new Dictionary<string,string> { [frame.FramePath] = frame.Sha256 }, Continuation: owner.DraftContinuation)
            };
            var next = owner.RecordOutput(job, "next", "next.mp4", CreativePiece.Digest("next"));
            Reopen();
            var shot = owner.SelectedVersion!;
            var before = owner.PreviousVersion(shot);
            Check(shot.Id == next.Id && shot.Request?.Origin?.ParentId == mixed.Id &&
                shot.Request.Origin.Continuation == frame && shot.Request.Media.FirstFramePath == "pause.png" &&
                before?.Id == mixed.Id && owner.GenerationFor(shot) == shot,
                $"The next shot used b's frame but goes back to {before?.OutputPath}.");
            Check(owner.DraftSourceId == mixed.Id && owner.DraftContinuation == frame &&
                owner.FirstFramePath == "pause.png" && owner.RestoreDraft() && owner.DraftPrompt == "甲手改" &&
                owner.FirstFramePath == "third.png" && work.Find(other.Id) is { DraftPrompt: "乙手改", FirstFramePath: "similar.png" } &&
                owner.Versions.Single(v => v.Id == later.Id).OutputPath == "other-branch.mp4",
                "continuation or restore changed either draft or the sibling take");
            var branch = owner.RecordOutput(job with { Origin = job.Origin with { Continuation = null } },
                "retake", "retake.mp4", CreativePiece.Digest("retake"));
            Check(owner.PreviousVersion(branch) == before && owner.GenerationFor(branch) == branch,
                "a take with its own settings must still compare against its explicit parent");
        }
        finally { folder.Delete(recursive: true); }
    }

    public static void ReplacedSign()
    {
        var folder = Directory.CreateTempSubdirectory("video-sign-files-");
        try
        {
            // Stop at the existing destination check, before any worker can start.
            var bin = folder.CreateSubdirectory(Path.Combine(".venv","Scripts"));
            File.WriteAllBytes(Path.Combine(bin.FullName,"python.exe"), []);
            var processor = new VideoClipProcessor(folder.FullName);
            var target = Path.Combine(folder.FullName, "existing.mp4");
            File.WriteAllText(target, "keep");
            var owner = new VideoSessionWorkspace().EnsureBootstrap();
            string Asset(string name)
            {
                var path = Path.Combine(folder.FullName, name + ".mp4");
                File.WriteAllText(path, name);
                return path;
            }
            var clean = owner.RecordOutput(new(owner.Id, "local", new(), VideoMediaInputs.TextOnly),
                "clean", Asset("clean"), CreativePiece.Digest("clean"));
            var sign = new VideoSignEdit("渡口", null, null, 0, 2, true, [new(0,new(.1,.1,.3,.2))])
                { SourceVersionId = clean.Id };
            var marked = owner.RecordEdit(clean, Asset("marked"), CreativePiece.Digest("marked"),
                new(clean.Id, new() { Sign = sign }, 320,192,8,true))!;
            var source = VideoSignSource.Resolve(owner, marked);
            var move = sign with { Keys = [new(0,new(.5,.1,.3,.2))] };
            void Export() => processor.ExportSignAsync(source, target, move, default).GetAwaiter().GetResult();
            void ValidSource()
            {
                try { Export(); }
                catch (IOException e) when (e.Message == "Output already exists.") { return; }
                throw new InvalidOperationException("Expected the existing output to be protected");
            }
            ValidSource();
            File.WriteAllText(marked.OutputPath, "switch");
            Reject(() => VideoSessionOutputRelocation.OpenOriginalAsync(marked).GetAwaiter().GetResult().Dispose(),
                "source-changed");
            Reject(() => processor.FrameAsync(marked,target,TimeSpan.Zero,default).GetAwaiter().GetResult(),
                "source-changed");
            try { Reject(Export, "source-changed"); }
            catch (IOException)
            {
                throw new InvalidOperationException("Moving a sign accepted a same-length replacement of marked.mp4.");
            }
            Asset("marked");
            ValidSource();
            File.WriteAllText(clean.OutputPath, "other");
            Reject(Export, "source-changed");
            Check(owner.SelectedVersion == marked && owner.Versions.Count == 2 && File.ReadAllText(target) == "keep",
                "rejected edit changed the selection, history or destination");
            Asset("clean");
            var voice = Save(owner, clean, "spoken", new(), new("voice","",
                [new("","",8,clean.Id,clean.OutputSha256)],new(Narration:"靠岸。",VoiceEngine:VideoFinish.RecordedH3),
                0,H3Recordings:[new("靠岸。","line.wav",CreativePiece.Digest("line"))]));
            var mixed = owner.RecordEdit(marked, Asset("mixed"), CreativePiece.Digest("mixed"),
                new(marked.Id,new() { VoiceSourceVersionId = voice.Id },320,192,8,true,
                    VideoVoiceMix.Prepare(owner,marked,voice,8,true)))!;
            source = VideoSignSource.Resolve(owner,mixed);
            Check(source.Picture == clean && source.Soundtrack == mixed, "the mix must still supply the audio");
            File.WriteAllText(marked.OutputPath, "switch");
            ValidSource(); // This intermediate file supplies neither the selection, picture nor sound.
            File.WriteAllText(mixed.OutputPath, "other");
            Reject(Export, "source-changed");
        }
        finally { folder.Delete(recursive: true); }
    }

    public static void PictureCuts()
    {
        var owner = new VideoSessionWorkspace().EnsureBootstrap();
        var a = Take(owner,"a");
        var b = Take(owner,"b");
        var picture = Save(owner, b, "picture", new(), TwoShots(a,b,3,false));
        var sign = new VideoSignEdit("出口",null,null,3,7,true,[new(3,new(.4,.2,.2,.1))])
            { SourceVersionId = picture.Id };
        var marked = Save(owner,picture,"marked",new() { Sign = sign });
        // Finishing a sign edit opens one assembled input for the full duration.
        var captions = new VideoFilmPlan("captions","",[new("","",8,marked.Id,marked.OutputSha256)],
            new(Captions:"等我。\n在北岸等我。"),0,marked.Id) { Rendered = new(24,[192]) };
        var titled = Save(owner,marked,"titled",new(),captions);
        var recording = TwoShots(a,b,3,true);
        var good = Save(owner,b,"matching",new(),recording);
        var different = Save(owner,b,"different",new(),TwoShots(a,b,4,true));
        var single = Save(owner,a,"single",new(), recording with
        {
            Scenes = [new("","",8,a.Id,a.OutputSha256)], Rendered = new(24,[192])
        });
        var mixOnly = Save(owner,b,"no-lines",new(), recording with { H3Recordings = null });
        var changed = Save(owner,b,"new-line",new(), recording with
            { Finish = recording.Finish with { Narration = "出发。\n返航。" } });
        Reject(() => VideoVoiceMix.Prepare(owner,marked,mixOnly,8,true), "missing-recording");
        Reject(() => VideoVoiceMix.Prepare(owner,marked,changed,8,true), "missing-recording");
        Reject(() => VideoVoiceMix.Prepare(owner,marked,single,8,true), "audio-sync");
        Reject(() => VideoVoiceMix.Prepare(owner,titled,different,8,true), "audio-sync");
        VideoFilmPlan? TryMix(VideoClipVersion voice)
        {
            try { return VideoVoiceMix.Prepare(owner,titled,voice,8,true); }
            catch (InvalidDataException e) when (e.Message == "audio-sync") { return null; }
        }
        var uncut = TryMix(single);
        var compatible = TryMix(good);
        Check(uncut == null && compatible != null,
            $"After adding captions to a signed 3+5 picture: uncut accepted={uncut != null}, 3+5 accepted={compatible != null}.");
        Check(compatible!.Scenes is [var input] && input.ClipId == titled.Id && input.Sha256 == titled.OutputSha256 &&
            compatible.Cues(compatible.Finish.Narration) is [{ Text: "出发。", End: 3 }, { Text: "靠岸。", Start: 3 }] &&
            titled.Edit!.Film!.Finish.Captions == "等我。\n在北岸等我。", "keep the chosen movie, independent text and cue positions");
        var cropped = Save(owner,titled,"crop",new(Left: 2));
        var gain = Save(owner,cropped,"gain",new(),new("gain","",[new("","",8,cropped.Id,cropped.OutputSha256)],
            new(SourceGain:.8),0,cropped.Id));
        Check(VideoVoiceMix.Prepare(owner,gain,good,8,true).Scenes.Single().ClipId == gain.Id,
            "two picture-preserving passes lost the cuts or selected a prior file");
        Reject(() => VideoVoiceMix.Prepare(owner,gain,single,8,true), "audio-sync");
        var stop = Save(owner,titled,"rejoined",new(),TwoShots(a,titled,4,false));
        Check(VideoVoiceMix.Prepare(owner,stop,different,8,true).Scenes.Single().ClipId == stop.Id,
            "a new join must supply its own cuts");
        Reject(() => VideoVoiceMix.Prepare(owner,stop,good,8,true), "audio-sync");
    }

    private static void InterpolatedCuts()
    {
        var owner = new VideoSessionWorkspace().EnsureBootstrap();
        var a = Take(owner, "near-first");
        var b = Take(owner, "near-second");
        var failures = new List<string>();
        foreach (var rate in new[] { 50, 60 })
        {
            // A second pass converts the original 72/24 cut, not the 3.01 s voice cue.
            VideoFilmPlan Converted(bool voice) => TwoShots(a,b,3.01,voice) with
            {
                Subsequent = [new(FrameRate:rate)], Rendered = new(rate,[rate*3,rate*8])
            };
            var picture = Save(owner,b,$"picture-{rate}",new(),Converted(false));
            var voice = Save(owner,b,$"voice-{rate}",new(),Converted(true));
            var other = Save(owner,b,$"later-{rate}",new(),TwoShots(a,b,3+1d/rate,false) with
                { Fps=rate, Rendered=new(rate,[rate*3+1,rate*8]) });
            try
            {
                Reject(() => VideoVoiceMix.Prepare(owner,other,voice,8,true), "audio-sync");
                var mix = VideoVoiceMix.Prepare(owner,picture,voice,8,true);
                var stored = Save(owner,picture,$"mixed-{rate}",new() { VoiceSourceVersionId=voice.Id },mix);
                var again = VideoVoiceMix.Prepare(owner,picture,stored,8,true);
                Check(again.Cues(again.Finish.Narration)[1].Start == 3.01, "recording retimed");
                Reject(() => VideoVoiceMix.Prepare(owner,other,stored,8,true), "audio-sync");
                var bytes = System.Text.Json.JsonSerializer.SerializeToUtf8Bytes(again);
                var reopened = System.Text.Json.JsonSerializer.Deserialize<VideoFilmPlan>(bytes)!;
                Check(reopened.VoiceTiming?.Boundaries[0]==rate*3, "retained frame receipt");
                var detached = Save(owner,picture,$"detached-{rate}",new(),reopened);
                var old = Save(owner,picture,$"legacy-{rate}",new() { VoiceSourceVersionId=voice.Id },
                    mix with { VoiceTiming=null });
                var caption = old.Edit!.Film!.AddPass($"words-{rate}", old.Id, new(Captions: "靠岸。"), out _);
                var subtitled = Save(owner, old, $"words-{rate}", new(), caption);
                foreach (var version in new[] { detached, old, subtitled })
                {
                    var kept = VideoVoiceMix.Prepare(owner,picture,version,8,true);
                    Check(kept.Cues(kept.Finish.Narration)[1].Start == 3.01, "lost authored offset");
                    Reject(() => VideoVoiceMix.Prepare(owner,other,version,8,true), "audio-sync");
                }
                var stale = Save(owner,picture,$"broken-{rate}",new(),
                    mix with { VoiceTiming = new(rate,[3*rate-10,8*rate]) });
                Reject(() => VideoVoiceMix.Prepare(owner,picture,stale,8,true), "audio-sync");
            }
            catch (Exception error) { failures.Add($"{rate} fps: {error.Message}"); }
        }
        Check(failures.Count==0, string.Join(", ",failures));
    }

    public static void Timeline()
    {
        InterpolatedCuts();
        var owner = new VideoSessionWorkspace().EnsureBootstrap();
        var a = Take(owner, "a");
        var b = Take(owner, "b");
        var picture = Save(owner, b, "picture", new(), TwoShots(a,b,3,false));
        var other = Save(owner, b, "other", new(), TwoShots(a,b,3,true));
        var before = other.Edit!.Film!;
        var expected = new VideoCue[] { new("出发。", 0, 3), new("靠岸。", 3, 8) };
        Check(before.Cues(before.Finish.Narration).SequenceEqual(expected), "authored 3 + 5 control");
        var plan = VideoVoiceMix.Prepare(owner, picture, other, 8, true);
        Check(plan.Scenes is [var input] && input.ClipId == picture.Id && input.Seconds == 8,
            "render the selected picture exactly once");
        Check(plan.Cues(plan.Finish.Narration).SequenceEqual(expected), "3 + 5 must not become 4 + 4");
        Check(!plan.Original.Contains("private directions") && plan.H3Recordings!.SequenceEqual(before.H3Recordings!) &&
            plan.VoiceShotSeconds is [3,5], "keep just the recording and its schedule");
        var mixed = Save(owner, picture, "recorded-mix", new() { VoiceSourceVersionId = other.Id }, plan);
        var replay = VideoVoiceMix.Prepare(owner, picture, mixed, 8, true);
        Check(replay.Cues(replay.Finish.Narration).SequenceEqual(expected), "reuse the retained recording and cuts");
        var laterCut = Save(owner,b,"cut-73",new(),TwoShots(a,b,73d/24,false));
        var titled = Save(owner,laterCut,"captioned-take",new(),
            new VideoFilmPlan("captions","",[new("","",8,laterCut.Id,laterCut.OutputSha256)],
                new(Captions:"北岸。"),0,laterCut.Id) { Rendered = new(24,[192]) });
        foreach (var target in new[] { laterCut, titled })
        {
            Reject(() => VideoVoiceMix.Prepare(owner,target,other,8,true), "audio-sync");
            Reject(() => VideoVoiceMix.Prepare(owner,target,mixed,8,true), "audio-sync");
        }
        var roundTrip = Save(owner,picture,"recorded-again",new() { VoiceSourceVersionId = mixed.Id }, replay);
        Reject(() => VideoVoiceMix.Prepare(owner,titled,roundTrip,8,true), "audio-sync");
        var edge = Save(owner,b,"near-cut",new(),TwoShots(a,b,3.01,true));
        var timed = VideoVoiceMix.Prepare(owner,picture,edge,8,true);
        var kept = Save(owner,picture,"unlinked",new(),timed);
        Check(VideoVoiceMix.Prepare(owner,picture,kept,8,true).Cues(timed.Finish.Narration)[1].Start==3.01,
            "do not quantize a valid independent recording or require the source movie");
        var anotherRate = Save(owner,b,"25fps",new(),TwoShots(a,b,3,false) with { Fps=25, Rendered=new(25,[75,200]) });
        Check(VideoVoiceMix.Prepare(owner,anotherRate,mixed,8,true).Cues(before.Finish.Narration).SequenceEqual(expected),
            "the same 3s boundary at 25 FPS must accept reused recordings");
        var stale = Save(owner, b, "broken", new(), before with { Rendered = new(24,[90,192]) });
        Reject(() => VideoVoiceMix.Prepare(owner, picture, stale, 8, true), "audio-sync");
        var noReceipt = Save(owner, b, "authored", new(), before with { Rendered = null });
        Check(VideoVoiceMix.Prepare(owner, picture, noReceipt, 8, true).Cues(before.Finish.Narration)
            .SequenceEqual(expected), "explicit legacy shot lengths remain usable");
        Reject(() => VideoVoiceMix.Prepare(owner, a, other, 8, true), "audio-sync");
        var invalid = plan with { VoiceShotSeconds = [3, double.NaN] };
        Check(!invalid.HasRecordingFor(invalid.Finish), "invalid stored timing cannot be selected");
        var shortMovie = VideoVoiceMix.Prepare(owner, picture, other, 7.99, true);
        Check(shortMovie.Cues(shortMovie.Finish.Narration) is [{ End: 3 }, { Start: 3, End: 7.99 }],
            "clamp only the last endpoint to a slightly shorter movie");
        // Exercise the hand-off to the renderer before it can open an input or start the worker.
        var wrong = new VideoCue[] { new("出发。", 0, 4, "one.wav"), new("靠岸。", 4, 8, "two.wav") };
        Reject(() => new VideoStudio("").RenderAsync([new(picture.OutputPath,picture.OutputSha256,8)],
            plan, "never-written.mp4", [], wrong, false, default).GetAwaiter().GetResult(), "audio-sync");
        var moved = Save(owner, b, "other-cut", new(), TwoShots(a,b,4,true));
        Reject(() => VideoVoiceMix.Prepare(owner, picture, moved, 8, true), "audio-sync");
        // Both movies end on frame 192. The second line must not move from frame 72 to 73.
        var oneFrame = Save(owner,b,"one-frame",new(),TwoShots(a,b,73d/24,true));
        try
        {
            var late = VideoVoiceMix.Prepare(owner,picture,oneFrame,8,true);
            throw new InvalidOperationException($"Picture cuts at 3s, but accepted cue 2 at {late.Cues(late.Finish.Narration)[1].Start:R}s.");
        }
        catch (InvalidDataException e) when (e.Message == "audio-sync") { }
        var shorter = TwoShots(a,b,3,false) with
        {
            Scenes = [new("a","",3,a.Id,a.OutputSha256),new("b","",119d/24,b.Id,b.OutputSha256)],
            Rendered = new(24,[72,191])
        };
        var endOnly = Save(owner,b,"end-only",new(),shorter,191d/24);
        var aligned = VideoVoiceMix.Prepare(owner,endOnly,other,191d/24,true);
        Check(aligned.Cues(aligned.Finish.Narration) is [{ End: 3 }, { Start: 3 } last] && last.End == 191d/24,
            "a short final frame is not an internal cut change");
        var fast = Save(owner,b,"fast",new(),TwoShots(a,b,3,false) with { Fps=60, Rendered=new(60,[180,480]) });
        var later = Save(owner,b,"fast-late",new(),TwoShots(a,b,182d/60,true) with { Fps=60, Rendered=new(60,[182,480]) });
        Reject(() => VideoVoiceMix.Prepare(owner,fast,later,8,true), "audio-sync");
        Check(VideoVoiceMix.Prepare(owner,fast,other,8,true).Cues(before.Finish.Narration).SequenceEqual(expected),
            "frame 180 at 60 FPS and frame 72 at 24 FPS are the same cut");
    }
}
