using QwenLocalChat.Core;

public static class VideoBoardPreviewTests
{
    static void VerifyShotReview(VideoStoryboardDraft draft, VideoFilmPlan preview)
    {
        var path = draft.Shots[0].OpeningFrame!.Path;
        var text = draft with { Shots = [new("回头",3), new("落座",4)] };
        if (!text.TryUpdateOpening(draft,VideoConditioningMode.FirstFrame,path,out var stale) || stale != null)
            throw new Exception("Removed both picture cards but retained the first card as a hidden input.");
        if (text.TryUpdateOpening(text,VideoConditioningMode.FirstFrame,path,out _) ||
            text.TryUpdateOpening(draft,VideoConditioningMode.FirstFrame,"independent.png",out _) ||
            text.TryUpdateOpening(draft,VideoConditioningMode.FirstLastFrame,path,out _))
            throw new Exception("The storyboard editor cleared media chosen independently.");
        var mixed = draft with { Shots = [text.Shots[0],draft.Shots[1]] };
        var reverse = draft with { Shots = [draft.Shots[1],text.Shots[0]] };
        var edited = mixed with { Shots = [mixed.Shots[0], mixed.Shots[1] with { Action = "收起雨伞" }] };
        if (edited.TryUpdateOpening(mixed, VideoConditioningMode.FirstFrame, "manual.png", out _) ||
            edited.TryUpdateOpening(mixed, VideoConditioningMode.FirstLastFrame, "manual.png", out _) ||
            edited.TryUpdateOpening(draft, VideoConditioningMode.FirstFrame, "manual.png", out _))
            throw new Exception("A later picture card displaced the manually selected opening.");
        if (!mixed.TryUpdateOpening(draft,VideoConditioningMode.FirstFrame,path,out var first) || first != null ||
            !reverse.TryUpdateOpening(mixed,VideoConditioningMode.Text,null,out var next) || next!=draft.Shots[1].OpeningFrame!.Path)
            throw new Exception("An opening picture did not follow its own shot.");
        var json = System.Text.Json.JsonSerializer.Serialize(draft);
        if (json.Contains("ReviewEachShot")) throw new Exception("Unchanged boards should keep the legacy payload.");
        var selected = System.Text.Json.JsonSerializer.Deserialize<VideoStoryboardDraft>(
            json.Insert(1,"\"ReviewEachShot\":true,"))!;
        if (!System.Text.Json.JsonSerializer.Serialize(selected).Contains("\"ReviewEachShot\":true"))
            throw new Exception("The user's per-shot review choice was lost.");
        var root = Directory.CreateTempSubdirectory("board-review-");
        try
        {
            var media = VideoMediaInputs.TextOnly;
            var saved = selected with { Shots = selected.Shots.Reverse().ToArray() };
            var recipe = new VideoFilmRecipe(new(draft.ToPrompt(),Storyboard:selected),media,
                new Dictionary<string,string>(),"local",null,true);
            var film = preview with { BoardPreview=false,Recipe=recipe };
            var sessions = new VideoSessionWorkspace();
            var owner = sessions.EnsureBootstrap();
            var job = new VideoQueuedJob(owner.Id,draft.ToPrompt(),new(),media) { Film=film, FilmIndex=0 };
            if (VideoStoryboardDraft.AwaitingShotReview(job)) throw new Exception("Never skip an unfinished first shot.");
            var shot = owner.RecordOutput(job,"take1","shot1.mp4",CreativePiece.Digest("take1"));
            var done = film.Complete(0,shot.Id,shot.OutputSha256!);
            var waiting = job with { Film=done };
            owner.RememberFilm(waiting);
            owner.StoryboardDraft = saved;
            owner.DraftPrompt = saved.ToPrompt();
            var store = new VideoSessionStore(Path.Combine(root.FullName,"video-sessions.json"));
            store.Save(sessions);
            var restored = new VideoSessionWorkspace();
            if (!store.LoadInto(restored).Restored || !VideoStoryboardDraft.AwaitingShotReview(restored.Active.PendingFilm) ||
                restored.Active.PendingFilm!.Film!.Scenes[1].OpeningFrame != draft.Shots[1].OpeningFrame ||
                restored.Active.StoryboardDraft!.Shots[0].OpeningFrame != draft.Shots[1].OpeningFrame)
                throw new Exception("Review lost after changing a draft and reopening.");
            var ordinary = recipe with { Editor = recipe.Editor with { Storyboard=draft } };
            if (VideoStoryboardDraft.AwaitingShotReview(waiting with { Film=done with { Recipe=ordinary } }) ||
                VideoStoryboardDraft.AwaitingShotReview(waiting with { FilmIndex=1 }) ||
                VideoStoryboardDraft.AwaitingShotReview(waiting with { Film=done with { BoardPreview=true } }) ||
                VideoStoryboardDraft.AwaitingShotReview(waiting with { FilmIndex=1,Film=done.Complete(1,"take2",CreativePiece.Digest("take2")) }))
                throw new Exception("Review affected an ordinary job, in-progress shot, preview, or final cut.");
        }
        finally
        {
            File.Delete(Path.Combine(root.FullName,"video-sessions.json"));
            root.Delete();
        }
    }
    public static void KeepSourcesAndVersions()
    {
        static VideoOpeningFrame Picture(string name) => new(name + ".png", CreativePiece.Digest(name),
            Guid.NewGuid().ToString("N"), Guid.NewGuid().ToString("N"), name);
        var a = Picture("行李箱");
        var b = Picture("雨伞");
        var c = Picture("合起的伞");
        var draft = new VideoStoryboardDraft([new("提起行李箱", 3, OpeningFrame: a),
            new("拿伞跑向车站", 5, OpeningFrame: b)]);
        var plan = VideoBoardPreview.FromDraft(draft);
        VerifyShotReview(draft,plan);
        if (plan.Cuts.Single() != 3 || plan.Duration != 8 || plan.Scenes[0].OpeningFrame != a ||
            plan.Scenes[1].OpeningFrame != b || !plan.BoardPreview)
            throw new Exception("Lost the selected timing or pictures");
        var check = VideoReviewRequest.ForFilm(plan);
        if (check.Motion || !check.SkipMotionBreak || !check.SkipSlide ||
            VideoReviewRequest.ForFilm(plan with { BoardPreview = false }).SkipMotionBreak)
            throw new Exception("Only the still preview should skip action checks");
        var sessions = new VideoSessionWorkspace();
        var owner = sessions.EnsureBootstrap();
        var parent = owner.RecordOutput(new(owner.Id, "source", new(), VideoMediaInputs.TextOnly),
            "prior", "source.mp4", CreativePiece.Digest("source"));
        var finished = plan.Complete(0, "one", CreativePiece.Digest("one"))
            .Complete(1, "two", CreativePiece.Digest("two"));
        var film = owner.RecordEdit(parent, "boards.mp4", CreativePiece.Digest("board"),
            new(parent.Id, new(), 320, 256, 8, false, finished))!;
        if (!CreativeShotAnchor.TryCreate(owner, film, 2, null, out var address, out _))
            throw new Exception("Missing shot address");
        var changed = VideoBoardPreview.Replace(sessions, address!, c);
        if (changed.ParentId != film.Id || changed.Next != 1 || changed.Scenes[0] != finished.Scenes[0] ||
            changed.Scenes[1].Replaces != "two" || changed.Scenes[1].OpeningFrame != c ||
            finished.Scenes[1].OpeningFrame != b || finished.Scenes[1].ClipId != "two" ||
            draft.Shots[1].OpeningFrame != b)
            throw new Exception("Wrong shot replaced or original mutated");
        var processed=finished.AddPass("cc",film.Id,new(Captions:"行李箱。\n合伞。"),out _)
            .AddPass("audio","cc",new(MusicPath:"music.wav",MusicSha256:CreativePiece.Digest("music")),out _);
        var recorded=owner.RecordEdit(film,"subtitled.mp4",CreativePiece.Digest("subtitled"),
            new(film.Id,new(),320,256,8,true,processed))!;
        if (!CreativeShotAnchor.TryCreate(owner,recorded,2,null,out var second,out _))
            throw new Exception("Missing subtitled shot address");
        var reshot=VideoBoardPreview.Replace(sessions,second!,c);
        if (reshot.Subsequent is not [{Captions:"行李箱。\n合伞。"},{MusicPath:"music.wav"}] ||
            reshot.ParentId!=recorded.Id || reshot.Scenes[0]!=processed.Scenes[0])
            throw new Exception("Replacement lost captions or a soundtrack");
        owner.SelectVersion(parent.Id);
        try { VideoBoardPreview.Replace(sessions, address!, c); }
        catch (InvalidDataException) { return; }
        throw new Exception("Accepted a stale shot after switching versions");
    }
}
