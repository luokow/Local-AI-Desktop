using QwenLocalChat.Core;

internal static class VideoFilmReferenceTests
{
    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }

    private static void RejectChanged(Action check)
    {
        try { check(); }
        catch (InvalidDataException error) when (error.Message == "source-changed") { return; }
        throw new InvalidOperationException("A shot accepted changed or unverifiable reference inputs.");
    }

    public static void AfterOpeningCard()
    {
        var root = Directory.CreateTempSubdirectory("film-card-");
        try
        {
            string Input(string name, string content)
            {
                var path = Path.Combine(root.FullName, name);
                Directory.CreateDirectory(Path.GetDirectoryName(path)!);
                File.WriteAllText(path, content);
                return path;
            }
            var first = Input("z/boat.png", "red");
            var second = Input("a/boat.png", "blue");
            var card = Input("card.png", "pier");
            var music = Input("music.wav", "score");
            var opening = new VideoOpeningFrame(card, CreativePiece.Digest("pier"),
                Guid.NewGuid().ToString("N"), Guid.NewGuid().ToString("N"), "栈桥");
            var board = new VideoStoryboardDraft([new("驶离", 5), new("靠岸", 5, OpeningFrame: opening),
                new("跟随 <Picture 2> 里的船", 5)], PostProduction: "加入背景音乐") { ReviewEachShot = true };
            var picks = new List<string> { first, second };
            var choices = new VideoMediaInputs(VideoConditioningMode.SingleReferenceImage,
                RefImageSize: "max", ReferenceImagePaths: picks, ReferenceAudioPaths: [music]);
            var expected = new Dictionary<string, string>
            {
                [card] = opening.Sha256, [second] = CreativePiece.Digest("blue"),
                [first] = CreativePiece.Digest("red"), [music] = CreativePiece.Digest("score")
            };
            var recipe = new VideoFilmRecipe(new(board.ToPrompt(), Storyboard: board), choices, expected, "h3", "wf", true);
            var caps = new VideoGenerationCapabilities(24,17,5,64,2048,32,1048576,5,15,1,40);
            var story = board.ToStory(caps, audioPath: music) ?? throw new Exception("Missing storyboard.");
            var scenes = story.Scenes.Select(s => s with { Submitted = s.Prompt }).ToArray();
            var film = story.Bind(24) with { Scenes = scenes, Recipe = recipe };
            var owner = VideoSession.Create("船");
            var peer = VideoSession.Create("船");
            owner.DraftPrompt = "甲手改稿";
            owner.FirstFramePath = "manual.png";
            owner.ConditioningMode = "first_frame";
            peer.DraftPrompt = "乙独立稿";
            peer.ReferenceImagePaths = [second, first];
            var sessions = new VideoSessionWorkspace();
            sessions.ReplaceAll([owner, peer], owner.Id);
            var store = new VideoSessionStore(Path.Combine(root.FullName, "sessions.json"));
            var settings = new VideoGenerationSettings { RandomSeed = false, Seed = 82, DurationSeconds = 5 };
            VideoFilmReferences? Read(VideoFilmPlan plan, int index) =>
                VideoFilmReferences.ReadAsync(plan, index).GetAwaiter().GetResult();
            var start = Read(film, 0) ?? throw new Exception("No original references.");
            picks.Reverse();
            CheckReferences(start.Media, start.Hashes);
            picks.Reverse();
            var take = owner.RecordOutput(new(owner.Id, scenes[0].Prompt, settings, start.Media)
                { Origin = new(new(scenes[0].Prompt), null, "h3", "wf", start.Hashes) }, "one", "one.mp4", CreativePiece.Digest("one"));
            film = film.Complete(0, take.Id, take.OutputSha256!);
            Check(Read(film, 1) == null, "Explicit references displaced the selected opening.");
            var middle = new VideoQueuedJob(owner.Id, scenes[1].Prompt, settings, new(VideoConditioningMode.FirstFrame, card))
            {
                Film = film, FilmIndex = 1, Origin = new(new(scenes[1].Prompt), null, "h3", "wf",
                    new Dictionary<string, string> { [card] = opening.Sha256 }, Continuation: new(card, opening.Sha256, 0, 0))
            };
            var pier = owner.RecordOutput(middle, "two", "two.mp4", CreativePiece.Digest("two"));
            owner.RememberFilm(middle with { Film = film.Complete(1, pier.Id, pier.OutputSha256!) });
            Check(sessions.TryActivate(peer.Id, _ => { }, out _), "Cannot switch to the other draft.");
            store.Save(sessions);
            var reopened = new VideoSessionWorkspace();
            Check(store.LoadInto(reopened).Restored && reopened.Active.Id == peer.Id &&
                reopened.Active.DraftPrompt == "乙独立稿" && reopened.Active.ReferenceImagePaths.SequenceEqual([second, first]) &&
                reopened.Active.PendingFilm == null, "The namesake inherited the film or lost its independent inputs.");
            if (!reopened.TryActivate(owner.Id, _ => { }, out var active) || active.PendingFilm is not { Film: { } pending } saved)
                throw new InvalidOperationException("Missing interrupted storyboard.");
            Check(VideoStoryboardDraft.AwaitingShotReview(saved) && pending.Next == 2 &&
                saved.Media.FirstFramePath == card && saved.Origin!.MediaHashes.Count == 1 &&
                active.DraftPrompt == "甲手改稿" && active.FirstFramePath == "manual.png", "Wrong draft or card after reopen.");

            void CheckReferences(VideoMediaInputs media, IReadOnlyDictionary<string, string> hashes)
            {
                Check(media.Mode == VideoConditioningMode.SingleReferenceImage && media.FirstFramePath == null &&
                    media.RefImageSize == "max" && media.ResolvedReferenceImages().SequenceEqual([first, second]) &&
                    media.ResolvedReferenceAudios().Count == 0 &&
                    VideoPromptMentions.ForMedia(media).Single(m => m.Tag == "<Picture 2>").SourcePath == second &&
                    hashes.Count == 2 && hashes[first] == CreativePiece.Digest("red") && hashes[second] == CreativePiece.Digest("blue"),
                    "The third shot lost image order, picked the tail, or mixed in the card or post-production score.");
            }
            var third = Read(pending, 2) ?? throw new Exception("Lost references after the opening card.");
            CheckReferences(third.Media, third.Hashes);
            // A pre-fix interruption already stored the wrong opening for the current shot.
            var stale = new VideoQueuedJob(active.Id, pending.Scenes[2].Submitted!, settings, new(VideoConditioningMode.FirstFrame, "tail.png"))
            {
                Film = pending, FilmIndex = 2, Origin = new(new(scenes[2].Prompt), pier.Id, "h3", "wf",
                    new Dictionary<string, string> { ["tail.png"] = "tail" }, Continuation: new("tail.png", "tail", 4, 96))
            };
            var restored = VideoFilmReferences.RestoreAsync(stale).GetAwaiter().GetResult();
            var origin = restored.Origin ?? throw new Exception("Missing replay receipt.");
            CheckReferences(restored.Media, origin.MediaHashes);
            Check(origin.Continuation == null && origin.ParentId == pier.Id &&
                restored.Prompt == stale.Prompt && restored.Prompt.Contains("跟随 <Picture 2> 里的船") &&
                restored.FilmIndex == 2 && restored.Settings == settings && stale.Media.FirstFramePath == "tail.png",
                "Replay rewrote a frozen receipt, prompt, seed or parent.");
            RejectChanged(() => VideoFilmReferences.RestoreAsync(stale with { ResumeRequested = true }).GetAwaiter().GetResult());
            Check(VideoFilmReferences.RestoreAsync(restored).GetAwaiter().GetResult() == restored,
                "Replaying a correctly prepared request changed it.");
            var final = active.RecordOutput(restored, "three", "three.mp4", CreativePiece.Digest("three"));
            var frozen = final.Request ?? throw new Exception("Missing third shot receipt.");
            CheckReferences(frozen.Media, frozen.Origin!.MediaHashes);
            var completed = pending.Complete(2, final.Id, final.OutputSha256!);
            var movie = active.RecordEdit(final, "joined.mp4", "joined", new(final.Id, new(), 512, 288, 15, true, completed))!;
            Check(active.ReuseFilm(movie.Id) && active.ReferenceImagePaths.SequenceEqual([first, second]) &&
                active.StoryboardDraft?.Shots[1].OpeningFrame == opening && active.ReferenceAudioPaths is [var track] && track == music &&
                active.RestoreDraft() && active.DraftPrompt == "甲手改稿" && active.FirstFramePath == "manual.png",
                "The full draft needs the original picks, storyboard and score. Keep the handwritten draft independent.");
            var retake = completed.Retake(3, "往左转");
            var revised = VideoFilmReferences.ReadAsync(retake, 2, recorded: stale.Media).GetAwaiter().GetResult()
                ?? throw new Exception("Retake lost the selected references.");
            CheckReferences(revised.Media, revised.Hashes);
            Check(retake.Next == 2 && retake.Scenes[2].Replaces == final.Id && retake.Scenes[2].Prompt.Contains("<Picture 2>") &&
                retake.Scenes.Take(2).SequenceEqual(completed.Scenes.Take(2)) && completed.Next == -1,
                "Retake changed the old timeline or its neighbours.");
            Check(Read(pending with { Recipe = null }, 2) == null &&
                Read(pending with { Recipe = recipe with { Media = new(VideoConditioningMode.FirstFrame, first) } }, 2) == null &&
                Read(pending with { Recipe = recipe with { Media = new(VideoConditioningMode.ReferenceAudio, ReferenceAudioPaths: [music]) } }, 2) == null,
                "Do not override legacy continuation, ordinary opening frames or a soundtrack-only recipe.");
            var rescored = completed.AddPass("rescored", "parent", new(MusicPath: "new-score.wav"), out _).Retake(3, null);
            var repeat = VideoFilmReferences.ReadAsync(rescored, 2, recorded: frozen.Media).GetAwaiter().GetResult()!;
            CheckReferences(repeat.Media, repeat.Hashes);
            var automatic = stale with { Film = pending with { Recipe = recipe with { Media = new(VideoConditioningMode.FirstFrame, first) } } };
            Check(VideoFilmReferences.RestoreAsync(automatic).GetAwaiter().GetResult() == automatic,
                "The preceding tail is still correct for an ordinary first-frame film.");

            // The same finished shot can be retaken with its two original picks, but
            // adopting a correction supplies just one opening, even after a restart.
            Check(active.TryResolveCreativeRetake(movie, 3, out var ordinary) && ordinary == null,
                "An ordinary two-reference retake was blocked.");
            if (!CreativeShotAnchor.TryCreate(active, movie, 3, null, out var anchor, out _) || anchor == null)
                throw new InvalidOperationException("Missing third shot.");
            var corrected = Input("retouch/boat.png", "repainted");
            var direction = retake.Scenes[2].Prompt;
            var shotPlan = VideoCreationPlan.Build(direction, null, settings, caps, VideoQuality.Manual,
                parametersWereSetManually: true, durationManual: true, selectedMode: VideoConditioningMode.FirstFrame);
            var submitted = VideoPromptComposer.ForSubmission(VideoCreationPrompt.Enhance(direction, shotPlan),
                settings.DurationSeconds, VideoConditioningMode.FirstFrame);
            Check(VideoShotRequirements.FindOpeningConflict(submitted, corrected) is { Tag: "<Picture 2>", Current: null } &&
                VideoShotRequirements.FindOpeningConflict(scenes[1].Prompt, card) == null,
                "A generated opening alignment must not hide a missing authored tag or affect another card.");
            const string command = "只重拍第3镜，往左转";
            var correction = new CreativeShotRetakeDraft(anchor, corrected, CreativePiece.Digest("repainted"), "只重拍第3镜，", "returned");
            var originalPrompt = completed.Scenes[2].Prompt;
            Check(active.PrepareCreativeShotRetake(correction, out _), "Failed to prepare the corrected opening.");
            var edit = VideoEditPlanner.Plan(command, new VideoEditContext(15, true));
            active.CaptureClipCommand(command, correction.Command, edit);
            Check(!active.TryResolveCreativeRetake(movie, 3, out var rejected) && rejected == null,
                "A single adopted opening was allowed to stand in for <Picture 2>.");
            Check(reopened.TryActivate(peer.Id, _ => { }, out _), "Cannot leave the blocked retake.");
            store.Save(reopened);
            var again = new VideoSessionWorkspace();
            Check(store.LoadInto(again).Restored && again.Active.Id == peer.Id &&
                again.Active.DraftPrompt == "乙独立稿" && again.Active.ReferenceImagePaths.SequenceEqual([second, first]) &&
                again.Active.CreativeShotRetake == null && again.Active.PendingFilm == null,
                "The failed retake changed the namesake.");
            if (!again.TryActivate(owner.Id, _ => { }, out var back) ||
                back.SelectedVersion is not { Edit.Film: { } unchanged } original || original.Id != movie.Id)
                throw new InvalidOperationException("Lost the original film after a rejected retake.");
            Check(!back.TryResolveCreativeRetake(original, 3, out _, out var issue, edit.RegenerationPrompt) &&
                issue is { Tag: "<Picture 2>", Current: null } && back.DraftPrompt == command &&
                back.FirstFramePath == corrected && back.CreativeShotRetake?.ReturnId == "returned" &&
                back.PendingFilm?.Film?.Id == pending.Id && back.DeferredFilms.Count == 0 &&
                unchanged.Scenes.SequenceEqual(completed.Scenes) && unchanged.Scenes[2].Prompt == originalPrompt &&
                unchanged.Scenes[1].OpeningFrame == opening && unchanged.Next == -1,
                "Rejecting an unavailable tag changed a saved job, shot, correction or draft.");
            var originalTake = back.Versions.Single(v => v.Id == final.Id).Request!;
            CheckReferences(originalTake.Media, originalTake.Origin!.MediaHashes);
            Check(back.RestoreDraft() && back.DraftPrompt == "甲手改稿" && back.FirstFramePath == "manual.png" &&
                back.TryResolveCreativeRetake(original, 3, out ordinary) && ordinary == null &&
                back.RestoreDraft() && back.StoryboardDraft?.Shots[1].OpeningFrame == opening &&
                back.ReferenceImagePaths.SequenceEqual([first, second]) &&
                back.RestoreDraft() && back.DraftPrompt == command && !back.TryResolveCreativeRetake(original, 3, out _),
                "The correction must affect only its own draft.");
            Check(back.WithdrawCreativeRetake("returned") && back.DraftPrompt == command && back.FirstFramePath == null &&
                back.TryResolveCreativeRetake(original, 3, out ordinary) && ordinary == null,
                "Undo must release the opening without discarding the revised command.");
            Check(!back.TryResolveCreativeRetake(original, 2, out _, out var onCard, "跟随 <Picture 2>") &&
                onCard is { Tag: "<Picture 2>", Current: null } &&
                back.TryResolveCreativeRetake(original, 2, out ordinary, out _, "跟随 <Picture 1>") && ordinary == null,
                "An existing storyboard opening must use its own input slots on retake.");
            if (!CreativeShotAnchor.TryCreate(back, original, 2, null, out var middleAnchor, out _) || middleAnchor == null)
                throw new InvalidOperationException("Missing second shot.");
            Check(back.PrepareCreativeShotRetake(correction with { Anchor = middleAnchor, Command = "只重拍第2镜，", ReturnId = "middle" }, out _) &&
                back.TryResolveCreativeRetake(original, 2, out var untagged) && untagged?.ImagePath == corrected &&
                back.TryResolveCreativeRetake(original, 2, out _, out _, "沿用 <Picture 1> 的船") &&
                !back.TryResolveCreativeRetake(original, 2, out _, out var added, "沿用 <Picture 2> 的船") &&
                added is { Tag: "<Picture 2>", Current: null },
                "The new direction must resolve against this opening, not an adjacent shot's references.");
            var bindings = new Dictionary<string, string> { ["<Picture 1>"] = first };
            Check(VideoShotRequirements.FindOpeningConflict("跟随 <Picture 1>", first, bindings) == null &&
                VideoShotRequirements.FindOpeningConflict("靠岸", corrected, bindings, "跟随 <Picture 1>") == null &&
                VideoShotRequirements.FindOpeningConflict("跟随 <Picture 1>", corrected, bindings, "参考 <Video 1>") is
                    { Tag: "<Video 1>", Current: null } &&
                VideoShotRequirements.FindOpeningConflict("跟随 <Picture 1>", corrected, bindings) ==
                    new VideoTagConflict("<Picture 1>", first, corrected) && bindings["<Picture 1>"] == first,
                "A new tag can name the selected opening, but an old tag must not silently switch files.");
            Check(active.RestoreDraft(), "Cannot return to the independent source-change control.");
            var missing = new Dictionary<string, string>(expected);
            missing.Remove(second);
            RejectChanged(() => Read(pending with { Recipe = recipe with { MediaHashes = missing } }, 2));
            File.WriteAllText(second, "grey");
            RejectChanged(() => Read(pending, 2));
            RejectChanged(() => VideoFilmReferences.RestoreAsync(stale).GetAwaiter().GetResult());
            RejectChanged(() => Read(retake, 2));
            Check(Read(retake, 1) == null && active.PendingFilm == saved && active.FirstFramePath == "manual.png",
                "Rejecting a changed reference must leave the card, pending film and draft alone.");
        }
        finally { root.Delete(true); }
    }
}
