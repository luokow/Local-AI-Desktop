using QwenLocalChat.Core;

internal static class VideoProductionTests
{
    private static void Require(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }

    public static void FilmRetake()
    {
        FerryRegressionTests.SavedFilmBesideRetake();
        VideoFilmReferenceTests.AfterOpeningCard();
        var context = new VideoEditContext(30, true);
        Require(VideoEditPlanner.Plan("下一幕，小船靠岸",context) is { Kind: VideoEditIntentKind.Continue, FromEnd:true, RegenerationPrompt:"小船靠岸" },
            "Next scene uses the last frame, not the paused time.");
        Require(VideoEditPlanner.Plan("保持刚才的风格，换成一艘游艇",context) is { Kind: VideoEditIntentKind.Continue, FromEnd:true, RegenerationPrompt:"换成一艘游艇" },
            "Carry forward this film only.");
        Require(VideoEditPlanner.Plan("接着拍",context) is { Kind: VideoEditIntentKind.Continue, FromEnd:true },
            "Continue the complete story.");
        Require(VideoEditPlanner.Plan("从这里接着拍",context with {PositionSeconds=3}) is { Kind: VideoEditIntentKind.Continue,
            FromEnd:false, ContinuationSeconds:3 },"Explicit playback position wins.");
        Require(VideoEditPlanner.Plan("拍个10秒的视频，先看向镜头，下一幕坐下",context).Kind==VideoEditIntentKind.None,
            "A new story starts fresh.");
        Require(VideoStory.NextDirection("水彩风格，纸船漂流，固定机位，无配乐。","向右转弯").Contains("水彩"),"Keep style.");
        Require(!VideoStory.NextDirection("水彩风格，纸船漂流，固定机位，无配乐。","换成油画风格，镜头推进").Contains("水彩"),
            "Specific style changes win.");
        Require(VideoStory.NextDirection("纸船漂流","").Length==0,"No invented text.");
        Require(VideoEditPlanner.Plan("只重拍第二镜，让猫慢慢穿过街道", context) is
            { Kind: VideoEditIntentKind.Reshoot, ShotNumber: 2, RegenerationPrompt: "让猫慢慢穿过街道" }, "Only one shot.");
        Require(VideoEditPlanner.Plan("重拍第3个镜头", context) is
            { Kind: VideoEditIntentKind.Reshoot, ShotNumber: 3 }, "Keep the original scene.");
        Require(VideoEditPlanner.Plan("Reshoot shot 1, use soft light", context) is
            { Kind: VideoEditIntentKind.Reshoot, ShotNumber: 1 }, "English retake.");
        Require(VideoEditPlanner.Plan("前三秒很好，保留不动，从第四秒开始让人物转身，背景和衣服保持一致", context) is
            { Kind: VideoEditIntentKind.Extend, PreserveBeforeSeconds: 3, RegenerationPrompt: "让人物转身，背景和衣服保持一致" }, "Preserve the selected prefix.");
        Require(VideoEditPlanner.Plan("保留前3秒，从第6秒开始让人转身", context).Kind == VideoEditIntentKind.Ambiguous, "No guessing the missing time.");
        Require(VideoEditPlanner.Plan("保留前3秒，从这里接着拍", context).Kind == VideoEditIntentKind.Continue, "Draft continuation stays a draft.");
        Require(VideoEditPlanner.Plan("制作5秒的视频，第二秒开始下雨", context).Kind == VideoEditIntentKind.None, "Time is not a retake.");
    }

    public static void FilmHistory()
    {
        var workspace = new VideoSessionWorkspace();
        var session = workspace.EnsureBootstrap();
        session.DraftPrompt = "未发出的独立草稿";
        var caps = new VideoGenerationCapabilities(24,17,5,64,2048,32,1048576,5,15,1,40);
        var story = VideoStory.Plan("做一个10秒的视频，第一镜小船转弯，第二镜穿过石桥。",caps)!;
        var recipe = new VideoFilmRecipe(new(story.Original),new(VideoConditioningMode.FirstLastFrame,"begin.png","end.png"),
            new Dictionary<string,string>{{"begin.png","b"},{"end.png","e"}},"profile","workflow",true);
        var film = story.Bind(24) with { Recipe=recipe };
        VideoQueuedJob Job(VideoFilmPlan plan) => new(session.Id,"shot prompt",
            new() { Seed=87, RandomSeed=false, DurationSeconds=5, Width=512, Height=288, Steps=10 },VideoMediaInputs.TextOnly)
            { Film=plan,FilmIndex=0,Origin=new(new("single"), null,"profile","workflow",new Dictionary<string,string>()) };
        var job=Job(film);
        var shot=session.RecordOutput(job,"one","first.mp4","hash1");
        var b=session.RecordOutput(job with {FilmIndex=1},"two","second.mp4","hash2");
        film=film.Complete(0,shot.Id,"hash1").Complete(1,b.Id,"hash2");
        var movie=session.RecordEdit(b,"film.mp4","m",new(b.Id,new(),512,288,10,true,film))!;
        var revised=film.Retake(2,"船头向右") with { ParentId=movie.Id };
        var replacement=session.RecordOutput(Job(revised),"three","retake.mp4","hash3");
        var newer=session.RecordEdit(replacement,"new.mp4","n",new(replacement.Id,new(),512,288,10,true,
            revised.Complete(1,replacement.Id,"hash3")))!;
        Require(session.PreviousVersion(newer)==movie && session.PreviousVersion(b)==shot,"Prior movie, not the replacement footage.");
        var first = Job(story.Bind(24));
        var second = Job(story.Bind(24));
        session.RememberFilm(first);
        session.RememberFilm(second);
        session.RememberFilm(second with {FilmIndex=1});
        Require(session.DeferredFilms.Count==1 && session.PendingFilm?.FilmIndex==1,"No loss, no duplicates.");
        var path=Path.Combine(Path.GetTempPath(), $"film-{Guid.NewGuid():N}.json");
        try
        {
            var disk=new VideoSessionStore(path);
            disk.Save(workspace);
            using (var snapshot = System.Text.Json.JsonDocument.Parse(File.ReadAllText(path)))
            {
                var state=snapshot.RootElement.GetProperty("sessions")[0];
                Require(!state.GetProperty("versions")[0].GetProperty("request").TryGetProperty("filmIndex",out _)
                    && state.GetProperty("pendingFilm").GetProperty("filmIndex").GetInt32()==1 &&
                    state.GetProperty("deferredFilms")[0].GetProperty("filmIndex").GetInt32()==0,
                    "Keep shot indices on pending films and off saved single-take requests.");
            }
            var reopened=new VideoSessionWorkspace();
            disk.LoadInto(reopened);
            var loaded=reopened.Active;
            loaded.ForgetFilm(second.Film!.Id);
            Require(loaded.PendingFilm?.Film?.Id==first.Film!.Id,"The earlier pending film survives reopen.");
            loaded.ForgetFilm(first.Film.Id);
            Require(loaded.PendingFilm==null && loaded.DeferredFilms.Count==0,"Clear only the completed job.");
            Require(loaded.ReuseFilm(movie.Id) && loaded.DraftPrompt==story.Original &&
                loaded.FirstFramePath=="begin.png" && loaded.LastFramePath=="end.png" &&
                loaded.JobOverrides is {AutomaticDuration:true,RandomSeed:false,Seed:87} &&
                loaded.SelectedVersionId==newer.Id,"Reuse the whole film, keeping the previous draft and selection.");
            Require(loaded.ReuseFilm(movie.Id) && loaded.RestoreDraft() && loaded.DraftPrompt=="未发出的独立草稿",
                "Repeat reuse of a legacy film with automatic timing must keep the independent draft.");
            Require(!loaded.ReuseFilm(b.Id) && !VideoSession.Create().ReuseFilm(movie.Id),"Do not borrow another clip or session.");
            ReuseFilmDraft(disk);
        }
        finally { if(File.Exists(path))File.Delete(path); }
    }

    private static void ReuseFilmDraft(VideoSessionStore disk)
    {
        var workspace = new VideoSessionWorkspace();
        var owner = VideoSession.Create("渡口");
        var neighbor = VideoSession.Create(owner.Title);
        workspace.ReplaceAll([owner, neighbor], owner.Id);
        owner.DraftPrompt = "甲的手写稿";
        owner.ConditioningMode = VideoMediaCapabilities.ToId(VideoConditioningMode.FirstFrame);
        owner.FirstFramePath = "spare.png";
        neighbor.DraftPrompt = "乙的手写稿";
        var original = new VideoStoryboardDraft([new("小船靠岸", 6), new("旅客下船", 6)]);
        var text = original.ToPrompt();
        var media = new VideoMediaInputs(VideoConditioningMode.SingleReferenceImage, ReferenceImagePaths: ["old/pier.png"]);
        var recipe = new VideoFilmRecipe(new(text, Storyboard: original), media,
            new Dictionary<string, string> { ["old/pier.png"] = "original" }, "profile", "workflow", false);
        var job = new VideoQueuedJob(owner.Id, "小船靠岸", new() { Seed = 87, RandomSeed = false, DurationSeconds = 6 }, media);
        var first = owner.RecordOutput(job, "a", "first.mp4", "hash1");
        var second = owner.RecordOutput(job with { Prompt = "旅客下船" }, "b", "second.mp4", "hash2");
        var film = new VideoFilmPlan("film", text, [new("小船靠岸", job.Prompt, 6, first.Id, "hash1"),
            new("旅客下船", "旅客下船", 6, second.Id, "hash2")], new(), 24, Recipe: recipe);
        var movie = owner.RecordEdit(second, "film.mp4", "hash3", new(second.Id, new(), 512, 288, 12, true, film))!;
        Require(owner.ReuseFilm(movie.Id) && owner.ReuseFilm(movie.Id, null, out var same) && same
            && owner.RestoreDraft() && owner.DraftPrompt == "甲的手写稿" && owner.FirstFramePath == "spare.png"
            && owner.RestoreDraft(), "Repeat reuse must leave the independent draft and its media available.");

        var retimed = original with { Shots = [original.Shots[0] with { Seconds = 7 }, original.Shots[1] with { Seconds = 5 }] };
        Require(retimed.ToPrompt() == text, "Changing the cut must leave the visible prompt unchanged.");
        owner.StoryboardDraft = retimed;
        Require(workspace.TryActivate(neighbor.Id, _ => { }, out _), "Switch to the other film.");
        disk.Save(workspace);
        var reopened = new VideoSessionWorkspace();
        Require(disk.LoadInto(reopened).Restored && reopened.Active.Id == neighbor.Id
            && reopened.Active.DraftPrompt == "乙的手写稿" && !reopened.Active.ReuseFilm(movie.Id), "Keep the other film independent.");
        Require(reopened.TryActivate(owner.Id, _ => { }, out var draft), "Return to the film by ID.");
        Require(draft.DraftPrompt == text && draft.StoryboardDraft?.Shots.SequenceEqual(retimed.Shots) == true
            && draft.ReuseFilm(movie.Id, null, out same) && !same && draft.StoryboardDraft?.Shots.SequenceEqual(original.Shots) == true
            && draft.JobOverrides is { DurationSeconds: 6, Seed: 87, AutomaticDuration: false }
            && draft.SelectedVersionId == movie.Id && draft.Versions.Count == 3, "Restore both original cuts and keep the selected version.");
        disk.Save(reopened);
        Require(disk.LoadInto(workspace).Restored, "Reopen the restored film.");
        draft = workspace.Active;
        draft.JobOverrides = draft.JobOverrides! with { QualityMode = null, AutomaticDuration = null, AutomaticMedia = false };
        Require(draft.ReuseFilm(movie.Id, null, out same) && same && draft.RestoreDraft()
            && draft.StoryboardDraft?.Shots.SequenceEqual(retimed.Shots) == true && draft.RestoreDraft(),
            "Equivalent saved defaults and deserialized shot arrays must not displace a manual cut.");
        draft.StoryboardDraft = original with { ReviewEachShot = true };
        Require(draft.ReuseFilm(movie.Id, null, out same) && !same && draft.StoryboardDraft?.ReviewEachShot == false
            && draft.PreviousDraft?.Editor.Storyboard?.ReviewEachShot == true, "Restore and preserve the review preference.");
        draft.ReferenceImagePath = "new/pier.png";
        draft.ReferenceImagePaths = ["new/pier.png"];
        Require(draft.ReuseFilm(movie.Id, null, out same) && !same && draft.ReferenceImagePath == "old/pier.png"
            && draft.RestoreDraft() && draft.ReferenceImagePath == "new/pier.png" && draft.RestoreDraft(),
            "References with the same leaf name belong to distinct paths.");
        draft.JobOverrides = draft.JobOverrides! with { Seed = 88 };
        Require(!draft.ReuseFilm(first.Id, null, out same) && !same && draft.JobOverrides?.Seed == 88
            && draft.ReuseFilm(movie.Id, null, out same) && !same && draft.JobOverrides?.Seed == 87
            && draft.PreviousDraft?.Parameters?.Seed == 88, "Reject a single shot and preserve an edited parameter on reuse.");
        Require(draft.ReuseFilm(movie.Id, "把小船改成木筏", out same) && !same && draft.DraftPrompt.Contains("木筏")
            && draft.RestoreDraft() && draft.DraftPrompt == text, "Explicit revisions still run on an unchanged film.");
    }

    public static void ReviewRules()
    {
        var subject = VideoReviewRequest.ForText("书店里有两位成年人，蓝衬衫女士正在翻开一本书，两人的手都要入画。固定机位，无配乐。");
        Require(subject.Faces == 2 && subject.Hands && subject.Motion && subject.StillCamera && subject.Audio != false, "Two faces and hands are review cues. No music does not mute.");
        Require(VideoReviewRequest.ForText("一只小猫在屋里，它穿过门口，其他东西没有动。") is {Faces:0, Subject:"cat"},"An animal and other items do not imply a person.");
        Require(VideoReviewRequest.ForText("小猫走出画面，最后只剩夕阳。") is { Subject: null },"An intentional exit is allowed.");
        Require(VideoReviewRequest.ForText("小狗在草地上奔跑，背景里没有其他人。") is { Subject:"dog",Faces:0 },"No other humans.");
        var dog = VideoReviewRequest.ForText("一只小狗从左向右跑过树干后面，只有自然环境声");
        Require(dog is { Motion: true, Occlusion: true, Audio: true, Faces: 0, Direction: 1 }, "Motion and occlusion.");
        Require(VideoReviewRequest.ForText("全片静音，一幅静止的夜景，没有人物，不要移动。") is { Audio: false, Motion: false, Faces: 0 }, "Respect explicit negatives.");
        Require(VideoReviewRequest.ForText("Two women walk to the left, hands visible, no music") is { Faces: 2, Motion: true, Hands: true, Direction: -1 }, "English review.");
        Require(VideoReviewRequest.ForText("一只猫坐着，背景无人，字幕「女士向左走」") is { Faces: 0, Motion: false }, "Titles aren't picture evidence.");
    }

    public static void Observations()
    {
        var path = Path.Combine(Path.GetTempPath(), $"run-{Guid.NewGuid():N}.json");
        try
        {
            var store = new VideoRunHistory(path);
            var cfg = new VideoGenerationSettings { Width=512, Height=512, DurationSeconds=5, Steps=10 };
            var key = VideoRunKey.From("test-profile","两位成年人在书店看书",cfg,VideoConditioningMode.Text);
            store.Record("take-A",key,12,"ok");
            Require(store.Estimate(key) == null && !store.Avoid(key), "One sample must not change the recommendation.");
            store.Record("take-A",key,16,"ok");
            store.Record("take-B",key,10,"ok");
            store.Record("take-C",key,600,"ok");
            var loaded = new VideoRunHistory(path);
            Require(loaded.Estimate(key) is { Count: 3, Median: 12 }, "Duplicate completion ignored. Median resists an outlier.");
            Require(loaded.Estimate(VideoRunKey.From("test-profile","两人翻书",cfg,VideoConditioningMode.Text, new string('F',64)))==null,
                "A changed workflow inside the same profile starts a new estimate.");
            var animal = VideoRunKey.From("test-profile","小猫向左走",cfg,VideoConditioningMode.Text);
            Require(loaded.Estimate(animal)==null && loaded.Estimate(key with { Steps=20 })==null, "No borrowing unrelated outcomes.");
            Require(loaded.SeriesSeconds([key,key,key])==36 && loaded.SeriesSeconds([key,animal])==null &&
                loaded.SeriesSeconds([key,key with { Mode=(int)VideoConditioningMode.FirstFrame }])==null &&
                loaded.SeriesSeconds([])==null, "Only estimate a whole story if every shot has matching data.");
            loaded.Record("bad-1",key,1,"oom");
            loaded.Record("bad-2",key,2,"oom");
            Require(loaded.Avoid(key) && !loaded.Avoid(animal), "Repeated memory failures only apply to matching inputs.");
            Require(VideoRunHistory.FailureType("torch.OutOfMemoryError: CUDA out of memory") == "oom"
                && VideoRunHistory.FailureType("显存不足") == "oom" && VideoRunHistory.FailureType("File not found") == "failed",
                "Only explicit memory errors drive automatic backoff.");
            var caps = new VideoGenerationCapabilities(24,17,5,64,2048,32,1048576,5,15,1,40);
            var adjusted = loaded.Advise("test-profile","两位成年人在书店看书",cfg,VideoConditioningMode.Text,caps,"auto",false);
            Require(adjusted.Backoff && adjusted.Settings is { Width:384, Height:384, Steps:10 },
                "Avoid the repeatedly failing shape on automatic only.");
            foreach (var mode in new[] { "manual", "detail" })
                Require(loaded.Advise("test-profile","两位成年人在书店看书",cfg,VideoConditioningMode.Text,caps,mode,false).Settings == cfg,
                    "No automatic downgrade of explicit settings.");
            Require(loaded.Advise("test-profile","两位成年人在书店看书，高清",cfg,VideoConditioningMode.Text,caps,"auto",false).Settings == cfg,
                "Honor the expressed priority.");
            var big = cfg with { Width = 864, Height = 480, Steps = 20, DurationSeconds=10 };
            Require(loaded.Advise("test-profile","小狗穿过街道",big,VideoConditioningMode.Text,caps,"auto",true).Settings
                is { Width:512, Height:288, Steps:10, DurationSeconds:10 }, "Budget per shot on automatic multiple shots.");
            Require(loaded.Advise("test-profile","小狗穿过街道",big,VideoConditioningMode.Text,caps,"auto",false).Settings==big,
                "Keep configured single-take settings.");
            var longKey=VideoRunKey.From("test-profile","小狗穿过街道",
                big with {Width=512,Height=288,Steps=10},VideoConditioningMode.Text);
            loaded.Record("large-1",longKey,9,"oom");
            loaded.Record("large-2",longKey,9,"oom");
            var next=loaded.Advise("test-profile","小狗穿过街道",big,VideoConditioningMode.Text,caps,"auto",true);
            Require(next.Backoff && next.Settings.Width*next.Settings.Height < longKey.Width*longKey.Height &&
                next.Settings.Width > next.Settings.Height && next.Settings.DurationSeconds==10 &&
                caps.Validate(next.Settings).Count==0,
                "An automatic long take needs a smaller fallback even if its ordinary draft uses the same pixel area.");
            var laptop = caps with { MinimumDimension=256,MaximumDimension=1024,MaximumPixels=414720 };
            foreach (var vertical in new[] { false,true })
            {
                var input=vertical ? big with { Width=480,Height=864 } : big;
                var auto=VideoQuality.Resolve(laptop,input,"auto","小狗穿过街道",input.Width,input.Height);
                var sample=VideoRunKey.From("low-memory","小狗穿过街道",auto,VideoConditioningMode.Text);
                loaded.Record("one-"+vertical,sample,11,"oom");
                loaded.Record("two-"+vertical,sample,12,"oom");
                var reduced=loaded.Advise("low-memory","小狗穿过街道",input,VideoConditioningMode.Text,laptop,"auto",true);
                var small=reduced.Settings;
                Require(reduced.Backoff && small.Width*small.Height < auto.Width*auto.Height &&
                    Math.Abs(Math.Log((double)small.Width*auto.Height/(small.Height*auto.Width)))<.05 &&
                    small.DurationSeconds==auto.DurationSeconds && small.Seed==auto.Seed && laptop.Validate(small).Count==0,
                    "The minimum dimension must not turn a widescreen story into a 3:2 crop, including portrait orientation.");
            }
            Require(!loaded.Advise("test-profile","小狗穿过街道",big,VideoConditioningMode.Text,caps,"manual",true).Backoff,
                "Leave a manual long take alone.");
            loaded.Record("ok-1",key,3,"ok");
            Require(!loaded.Avoid(key), "A subsequent success clears the immediate backoff.");
            loaded.Mark("take-B","used");
            loaded.Mark("take-A","revised");
            var raw = File.ReadAllText(path);
            Require(!raw.Contains("书店") && !raw.Contains("take-A") && raw.Contains("used") && raw.Contains("revised"), "No prompt, source ID or file path recorded.");
        }
        finally { if (File.Exists(path)) File.Delete(path); }
    }

    public static void FilmPlan()
    {
        var cap = new VideoGenerationCapabilities(24, 17, 5, 64, 2048, 32, 1048576, 5, 15, 1, 40);
        var story = VideoStory.Plan("做一个30秒的视频，小猫从家里出发，穿过街道，最后来到海边看日落。", cap);
        Require(story?.Scenes is [{ Seconds: 10 }, { Seconds: 10 }, { Seconds: 10 }], "Three ten-second shots.");
        Require(story!.Scenes[0].Action.Contains("家里") && !story.Scenes[0].Prompt.Contains("街道") &&
            story.Scenes[1].Prompt.Contains("小猫") && !story.Scenes[1].Prompt.Contains("日落") &&
            story.Scenes[2].Action.Contains("日落"), "Separate actions, shared subject.");
        Require(VideoStory.Plan("做个30秒的视频，小船驶向对岸", cap)?.Scenes is [{ Seconds: 15 }, { Seconds: 15 }], "Two continuous shots.");
        Require(VideoStory.Plan("做个16秒的视频，先推开门，然后看向街道，最后转身", cap)?.Scenes is
            [{ Seconds: 6 }, { Seconds: 5 }, { Seconds: 5 }], "No rounding drift.");
        var shortFilm = VideoStory.Plan("做一个10秒的视频，第一镜小鸟飞过屋顶，第二镜落在枝头，配音和字幕「清晨，鸟儿醒了。」", cap);
        Require(shortFilm is { Scenes.Length: 2, Finish: { AutoCaptions: true, Narration: "清晨，鸟儿醒了。" } }
            && shortFilm.Scenes.All(s => !s.Prompt.Contains("配音")), "Post-processing must not become picture content.");
        Require(VideoStory.Plan("Make a 20-second video, a dog runs, then stops, finally returns home", cap)?.Scenes.Length == 3, "English storyboard.");
        Require(VideoStory.Plan("做个30秒的视频，红衣女孩走进花园，转身，水彩画风，固定机位，无配乐", cap)?.Scenes
            .All(s => s.Prompt.Contains("水彩") && s.Prompt.Contains("无配乐")) == true, "Keep common directions on all shots.");
        Require(VideoStory.Plan("做个10秒的视频，小猫慢慢走，第二秒下雨", cap) is null, "One ordinary take.");
        Require(VideoStory.Plan("做个30秒的视频，一镜到底，小船驶向对岸", cap) is null, "No silent split.");
        Require(VideoStory.Plan("做个30秒的视频，小船驶向对岸", cap, durationManual: true) is null, "Manual duration wins.");
        Require(VideoStory.Plan("做个10秒的视频，第一镜进门，第二镜开灯，第三镜坐下", cap)?.Error == VideoEditReason.InvalidTimeline, "Do not drop numbered shots.");
        Require(story.Scenes is [{ChangePlace:false},{ChangePlace:true},{ChangePlace:true}], "Do not pin the indoor background to the street or beach.");
        Require(VideoStory.Plan("做个15秒的视频，女孩走进书店，然后拿起一本书，最后翻开书",cap)?.Scenes
            .All(s => !s.ChangePlace)==true, "In-place motion keeps frame continuity.");
        Require(VideoStory.Plan("快速试拍，做个15秒的视频，小狗从房间出发，接着跑到公园，最后来到湖边",cap)?.Scenes is
            [{ChangePlace:false},{ChangePlace:true},{ChangePlace:true}], "A mode phrase must not consume a shot.");
        Require(VideoStory.Plan("拍一个15秒的视频，纸船沿河漂流，然后转弯，最后来到桥下，背景保持一致",cap)?.Scenes
            .All(s => !s.ChangePlace)==true, "Explicit continuity wins.");
        Require(VideoStory.Plan("Make a 15-second video, a puppy leaves home, then crosses the road, finally arrives at the beach",cap)?.Scenes
            is [{ChangePlace:false},{ChangePlace:true},{ChangePlace:true}], "English scene changes.");
        Require(story.Scenes[1].Prompt.Contains("小猫") && !story.Scenes[1].Prompt.Contains("从首帧") &&
            story.Scenes[0].Prompt.Contains("室外"),"Describe the target action. Do not ask the model to copy the old location.");
        Require(story.Scenes[0].Prompt.Contains("近处") && !story.Scenes[0].Prompt.Contains("朝远处走"),
            "Keep an unspecified departure legible as the subject crosses the threshold.");
        var departure = VideoStory.Plan("Make a 15-second video, a puppy leaves home, then crosses the road, finally arrives at the beach",cap)!;
        Require(departure.Scenes[0].Prompt.Contains("medium shot") && !departure.Scenes[0].Prompt.Contains("away from the camera"),
            "Use the same framing for an unspecified departure by a different subject.");
        Require(VideoStory.Plan("做个15秒的视频，女孩从屋里出发渐行渐远，接着跑到公园，最后来到湖边",cap)?.Scenes[0].Prompt.Contains("近处")==false,
            "Distance chosen by the author takes precedence.");
        Require(VideoStory.Plan("做个30秒的视频，小猫从家里出发，穿过街道，最后来到海边看日落。全程俯拍，镜头缓慢拉远",cap)?.Scenes is [{Prompt: var start}, {Action: "穿过街道"}, {Action:"来到海边看日落"}] &&
            start.Contains("俯拍") && start.Contains("拉远") && !start.Contains("跟在主体身后") && !start.Contains("近处"),
            "Do not add a tracking camera when the user chose overhead or pull back.");
        Require(VideoStory.Plan("做个30秒的视频，小猫从家里出发，穿过街道，最后来到海边看日落。最后让小猫走出画面",cap)?.Scenes
            .All(s=>!s.Prompt.Contains("保持到结束"))==true,"An explicit exit wins over a sustained sunset shot.");
        var fl2va = """{"prompt":{"1":{"class_type":"UNETLoader","inputs":{"unet_name":"minimax_h3_fl2va_pruned_w4a8_mixed.safetensors"}},"5":{"class_type":"MiniMaxH3ReferenceToVideo","inputs":{}}}}""";
        Require(VideoStory.UsesFrameModel(fl2va) && !VideoStory.UsesFrameModel(fl2va.Replace("fl2va","ref2va"))
            && !VideoStory.UsesFrameModel("{broken"),"Judge the loaded weights, not the conditioning node.");
        var routed = story.ForLocationChanges(true, VideoConditioningMode.Text);
        Require(routed.Scenes is [{FreshLocation:false},{FreshLocation:true},{FreshLocation:true}]
            && routed.Scenes.All(s=>s.Prompt.Contains("虎斑")),"Text-only location change keeps the visual description, not an unrelated opening frame.");
        Require(story.ForLocationChanges(false, VideoConditioningMode.Text).Scenes.All(s=>!s.FreshLocation)
            && story.ForLocationChanges(true, VideoConditioningMode.SingleReferenceImage).Scenes.All(s=>!s.FreshLocation)
            && !story.Scenes[0].Prompt.Contains("虎斑"),"Keep true references and the source proposal intact.");
        var chosen = VideoStory.Plan("做个15秒的视频，白色小猫从屋里出发，穿过街道，最后来到公园",cap)!.ForLocationChanges(true,VideoConditioningMode.Text);
        Require(chosen.Scenes.All(s=>s.Prompt.Contains("白色小猫") && !s.Prompt.Contains("虎斑")),"An explicit look wins.");
        var sameSite=VideoStory.Plan("做个15秒的视频，小狗从家里出发，接着跑到公园，最后捡起球",cap)!.ForLocationChanges(true,VideoConditioningMode.Text);
        Require(sameSite.Scenes is [{FreshLocation:false},{FreshLocation:true},{FreshLocation:false}] &&
            sameSite.Scenes.All(s=>s.Prompt.Contains("垂耳")),"A new location followed by a continuous action.");
        var film = story.Bind(24);
        Require(film.Next == 0, "Initial state.");
        var saved = film.Complete(0, "cat1", "abc").Complete(1, "cat2", "def").Complete(2, "cat3", "ghi");
        Require(saved.Next == -1 && film.Next == 0 && saved.Cuts.SequenceEqual(new double[]{10,20}), "Immutability and cut points.");
        var nearby = saved.Retake(1,"侧面固定机位，开门，跨过门槛后停下。");
        Require(!nearby.Scenes[0].Prompt.Contains("近处") && nearby.Scenes[0].Prompt.Contains("侧面固定机位") &&
            saved.Retake(1,"改成暖色调").Scenes[0].Prompt.Contains("近处"),
            "Replace the generic framing only for a conflicting retake.");
        const string oldHint="门已经敞开。开场主体在屋内，背对镜头，前方是门外的小路。摄影机从室内跟在主体身后，拍它朝远处走出家门，最后停在室外的小路上。";
        var legacy = saved with { Scenes = [saved.Scenes[0] with {Prompt="人物从家里出发\n"+oldHint+"\n穿蓝色上衣。"}, ..saved.Scenes[1..]] };
        var fixedShot=legacy.Retake(1,"保持近景，门缓缓打开");
        Require(!fixedShot.Scenes[0].Prompt.Contains("朝远处") && fixedShot.Scenes[0].Prompt.Contains("穿蓝色上衣") &&
            legacy.Retake(1,"").Scenes[0].Prompt==legacy.Scenes[0].Prompt &&
            (legacy with { Original=oldHint }).Retake(1,"侧拍").Scenes[0].Prompt.Contains(oldHint),
            "Remove the obsolete generated line from a conflicting edit, never an authored line or an unchanged retry.");
        var unpinned = saved with { Recipe = new(new(story.Original),VideoMediaInputs.TextOnly,
            new Dictionary<string,string>(),"example",null,true) };
        var pinned = unpinned with { Recipe=unpinned.Recipe! with { Media=new(VideoConditioningMode.FirstFrame,"start.png") } };
        Require(unpinned.Retake(1,"改成正面机位").Scenes[0].FreshLocation &&
            !unpinned.Retake(1,"光线柔和").Scenes[0].FreshLocation &&
            !pinned.Retake(1,"改成正面机位").Scenes[0].FreshLocation &&
            !(unpinned with { Scenes=[saved.Scenes[0],saved.Scenes[1] with { ChangePlace=false }] })
                .Retake(1,"改成正面机位").Scenes[0].FreshLocation,
            "Do not anchor a new camera angle to an automatic old opening. Preserve explicit media and matching edits.");
        var retake = saved.Retake(2, "等红灯");
        Require(retake.Next == 1 && retake.Scenes[2].ClipId == "cat3" && retake.Scenes[0].ClipId == "cat1"
            && retake.Scenes[1].Prompt.Contains("等红灯") && saved.Scenes[1].ClipId == "cat2", "Unchanged shots survive.");
        var textCues = saved.Cues("门开了。等车都开走了再过马路。看，夕阳。");
        var title = textCues[0] with { Start=0, End=10 };
        Require(title.TimedToSpeech(2.05).End is >2.25 and <3 && title.End==10 &&
            title.TimedToSpeech(.15).End>=1.4 && (title with { End=1 }).TimedToSpeech(.8).End==1,
            "Keep captions readable during speech and clear space before the next shot.");
        var captionOnly=saved with { Finish=new(Captions:"The water is calm.") };
        var spoken=captionOnly.AddPass("spoken","v1",new(Narration:"Listen to the water.", AutoCaptions:true),out var rebuild);
        Require(rebuild && spoken.Finish.Narration=="Listen to the water." && spoken.Finish.AutoCaptions
            && spoken.Finish.Captions==null && captionOnly.Finish.Captions=="The water is calm." &&
            spoken.Scenes==captionOnly.Scenes && spoken.ParentId=="v1" && spoken.Id=="spoken",
            "Rebuild from editable sources rather than overlapping burned subtitles.");
        var corrected=spoken.AddPass("new","v2",new(Narration:"Look at the waves."),out rebuild);
        Require(rebuild && corrected.Finish.Narration=="Look at the waves." && corrected.Finish.AutoCaptions,
            "Auto-generated captions stay with their voice.");
        var layered=saved with { Finish=new(Narration:"Old",Captions:"独立标题",Denoise:true),
            Subsequent=[new(Upscale:true),new(MusicPath:"mix.wav",MusicGain:.17,MusicSha256:"hash")] };
        var voiceEdit=layered.AddPass("third","v3",new(Narration:"New"),out rebuild);
        Require(rebuild && voiceEdit.Finish is { Narration:null, Captions:"独立标题", Denoise:true } &&
            voiceEdit.Subsequent is [{Upscale:true},{MusicPath:"mix.wav",MusicGain:.17},{Narration:"New"}],
            "Keep independent captions, post-production order and the selected score.");
        var clean=layered.AddPass("score","v4",new(MusicPath:"next.wav"),out rebuild);
        Require(rebuild && clean.Subsequent is [{Upscale:true},{MusicPath:"next.wav"}] && clean.Finish==layered.Finish,
            "Replace only the previous music. Do not mix two scores.");
        var added=spoken.AddPass("denoise","v5",new(Denoise:true),out rebuild);
        Require(!rebuild && added.Finish==spoken.Finish && added.Subsequent is [{Denoise:true}],
            "No extra rebuild when simply adding a new effect.");

        Require(textCues.Length==3 && textCues[0].End==10 && textCues[2].Start==20,"One authored sentence per shot follows actual cuts.");
        var eng = saved.Cues("Go. Wait until the road is clear. We're here!");
        Require(eng.Length==3 && eng[1].Start==10 && eng[2].Start==20,"English sentence boundaries.");
        var free = (saved with { Original = "" }).Cues("门开了。等车都开走了再过马路。看，夕阳。");
        Require(free.Length==3 && free[0].End<10 && free[^1].End==30,"Freeform captions on a manual join use text length.");
        var mismatch = saved.Cues("一场旅行。");
        Require(mismatch.Length==1 && mismatch[0].End==30,"Unmatched line counts use all available time.");
        var cues = saved.Cues(null);
        Require(cues.Length == 3 && cues[1].Start == 10 && cues[1].End == 20 && cues[1].Text.Contains("穿过"), "Narrate only the current shot.");
    }

    public static void FinishRequest()
    {
        JoinVoiceSources();
        CaptionVoiceReplacement();
        IndependentNarrationLevels();
        var context = new VideoEditContext(5.17, true);
        var edit = VideoEditPlanner.Plan("加字幕「雨后散步」，配音「雨后散步」，保留原声", context);
        Require(edit.IsLocalExport, "Narration and subtitles must not start a new generation.");
        foreach (var separator in new[] { " ", "\r", "\n", "\r\n" })
        {
            var script=string.Join(separator,"Leave the lamp on.","We missed it!","Wait!");
            foreach (var command in new[] { "加字幕", "加旁白", "加配音和字幕", "Add captions " })
            {
                var plan=VideoEditPlanner.Plan(command+"「"+script+"」",new(15,false));
                Require(plan.Kind==VideoEditIntentKind.Finish &&
                    (command is "加字幕" or "Add captions " ? plan.Finish?.Captions : plan.Finish?.Narration)==script,
                    "Quoted line breaks must survive local editing: "+command);
            }
        }
        Require(VideoEditPlanner.Plan("制作5秒的视频，船长说「加字幕\n让她上船」",context).Kind==VideoEditIntentKind.None,
            "Spoken instructions are not an editing request.");
        Require(VideoEditPlanner.Plan("加字幕「船来了」\n加旁白「等等」",context).Finish is
            { Captions:"船来了",Narration:"等等" }, "Line breaks between commands must still split them.");
        Require(edit.Finish is { Captions: "雨后散步", Narration: "雨后散步", SourceGain: 1, KeepLevel: true },
            "Both scripts survive and the explicit original sound level is kept under narration.");
        Require(VideoEditPlanner.Plan("保留原声不变，旁白「等一等。」", context).Finish is { KeepLevel:true, SourceGain:1 } &&
            VideoEditPlanner.Plan("加旁白「等等」，不动原声", context).Finish is { KeepLevel:true, SourceGain:1 } &&
            VideoEditPlanner.Plan("Add voiceover \"Wait\", keep original audio", context).Finish is { KeepLevel:true, SourceGain:1 } &&
            VideoEditPlanner.Plan("加旁白「等等」", context).Finish is { KeepLevel:false, VoiceGain:1 } &&
            VideoEditPlanner.Plan("加旁白「保留原声」", context).Finish is { KeepLevel:false, Narration:"保留原声" } &&
            VideoEditPlanner.Plan("加旁白「保留原声」，原声50%", context).Finish is { KeepLevel:true, SourceGain:.5 } &&
            VideoEditPlanner.Plan("加旁白「等等」，配音音量0%", context).Finish is { VoiceGain:0 } &&
            VideoEditPlanner.Plan("加字幕「等等」，保留原声", context).Finish is { HasVoice:false, KeepLevel:false },
            "An explicit keep applies to narration without changing ordinary caption-only edits or default ducking.");
        var timeline = new VideoFilmPlan("base","", [new("门外","开门",5,"clip","hash")],
            new(Captions:"标题请保留",Narration:"一只猫。",MusicPath:"song.wav",MusicGain:.18,VoiceGain:.8),24,
            Subsequent:[new(Upscale:true)]);
        foreach (var words in new[] { "配音太机械了，换自然一点", "把旁白换成自然配音", "换自然配音", "声音自然一点", "视频的声音听着太机械了", "旁白听起来有点生硬，换个自然的声音" })
        {
            var useVoice = VideoEditPlanner.Plan(words, context with { CurrentVoice=timeline.LastVoice });
            Require(useVoice is { IsLocalExport:true, VoiceOnly:true, Finish: { VoiceEngine:VideoFinish.Neural, Narration:"一只猫。" } },
                "A voice change must use the existing text and local timeline: " + words);
            Require(VideoEditPlanner.Plan(words, context).Reason==VideoEditReason.MissingScript,"No dubbing over an unknown voice.");
        }
        Require(!VideoEditPlanner.Plan("把画面改得自然一点",context with { CurrentVoice=timeline.LastVoice }).VoiceOnly,
            "Changing an image must not alter its narrator.");
        Require(VideoCue.IsMandarinScript("雨落下来了。你听。") && !VideoCue.IsMandarinScript("雨落下来了。Listen!") &&
            !VideoCue.IsMandarinScript("Hello.") && !VideoCue.IsMandarinScript(" "), "A separate English cue must not be sent to a Mandarin-only engine.");
        var swap = timeline.WithVoice("voice2","previous",VideoFinish.Neural);
        Require(swap.Finish == (timeline.Finish with { VoiceEngine=VideoFinish.Neural }) && swap.Scenes == timeline.Scenes &&
            swap.Subsequent!.SequenceEqual(timeline.Subsequent!) && swap.ParentId=="previous" &&
            timeline.LastVoice!.VoiceEngine == null, "Changing delivery must preserve the original layer, caption, levels, and shot order.");
        var revert = VideoEditPlanner.Plan("换回系统配音", context with { CurrentVoice=swap.LastVoice });
        Require(revert is { VoiceOnly:true, Finish.VoiceEngine:VideoFinish.SystemVoice }, "Explicit system voice wins.");
        var recorded = timeline with { H3Recordings = [new("一只猫。","voice.wav",new string('a',64))] };
        var recordedEdit=VideoEditPlanner.Plan("换回 MiniMax-H3 配音",context with { CurrentVoice=timeline.LastVoice });
        Require(recordedEdit is { VoiceOnly:true,Finish.VoiceEngine:VideoFinish.RecordedH3 } &&
            recorded.HasRecordingFor(recordedEdit.Finish) && !timeline.HasRecordingFor(recordedEdit.Finish) &&
            !recorded.HasRecordingFor(recordedEdit.Finish with { Narration="不同的台词。" }),
            "Use existing recorded audio only for an exact match with all the lines.");
        Require(VideoEditPlanner.Plan("加 H3 配音和字幕「一只猫。」",context).Finish is
            { VoiceEngine:VideoFinish.RecordedH3, Narration:"一只猫。", AutoCaptions:true },
            "An explicit H3 recording must not be read by the local voice.");
        var recordedVersion=recorded.WithVoice("voice-h3","previous",VideoFinish.RecordedH3);
        Require(recordedVersion.LastVoice?.VoiceEngine==VideoFinish.RecordedH3 &&
            recordedVersion.WithVoice("system","voice-h3",VideoFinish.SystemVoice).H3Recordings==recorded.H3Recordings,
            "Switch back without losing recorded takes.");
        var later = swap.AddPass("v3","voice2",new(Narration:"换个故事。",VoiceEngine:VideoFinish.Neural), out var changed);
        Require(changed && later.LastVoice?.Narration=="换个故事。" && later.Finish.VoiceEngine==null &&
            later.WithVoice("v4","v3",VideoFinish.SystemVoice).Subsequent!.Last().VoiceEngine==VideoFinish.SystemVoice,
            "Keep only the current voice and preserve independent titles when re-dubbing.");
        Require(VideoEditPlanner.Plan("加自然配音和字幕「小猫，回家啦。」",context).Finish is
            { VoiceEngine:VideoFinish.Neural,Narration:"小猫，回家啦。",AutoCaptions:true }, "Opt in while adding narration.");
        Require(VideoEditPlanner.Plan("加系统旁白「先听这一版。」",context).Finish is
            { VoiceEngine:VideoFinish.SystemVoice,Narration:"先听这一版。" }, "System speech stays available.");
        Require(VideoEditPlanner.Plan("加旁白「这配音太机械了，换自然一点」",context).Finish is
            { VoiceEngine:null,Narration:"这配音太机械了，换自然一点" }, "A quoted sentence is never an edit command.");
        Require(VideoEditPlanner.Plan("做一个5秒的动画，机器人说「配音太机械了，换自然一点」",context).Kind==VideoEditIntentKind.None,
            "Do not convert an independent new story to an edit.");
        var quote = VideoEditPlanner.Plan("请给这版加旁白“走吧，风停了！”，并加字幕", context);
        Require(quote.Finish is { Narration: "走吧，风停了！", AutoCaptions: true }, "Preserve punctuation inside dialogue.");
        var music = VideoEditPlanner.Plan("把第2版和第1版拼接，加入背景音乐，配乐音量20%，原声音量50%，补帧到48帧，超分两倍", context with { ReplacementAudioPath = "music.wav" });
        Require(music.JoinVersions is [2, 1] && music.Finish is { MusicPath: "music.wav", MusicGain: .2, SourceGain: .5, FrameRate: 48, Upscale: true }, "Respect order, gains and explicitly requested picture processing.");
        Require(VideoEditPlanner.Plan("把第1版到第3版和第5版拼接", context).JoinVersions is [1,2,3,5] &&
            VideoEditPlanner.Plan("按顺序拼接第1版至第3版再接第2版", context).JoinVersions is [1,2,3,2] &&
            VideoEditPlanner.Plan("把第五版和第一版至第三版再接第三版到第五版拼接", context).JoinVersions is [5,1,2,3,3,4,5] &&
            VideoEditPlanner.Plan("把第1版和第3版和第5版拼接", context).JoinVersions is [1,3,5] &&
            VideoEditPlanner.Plan("把第3版和第3版拼接", context).JoinVersions is [3,3] &&
            VideoEditPlanner.Plan("把第1版到第3版拼接", context).JoinVersions is [1,2,3],
            "Expand each inclusive range in order, preserving every explicitly repeated take.");
        Require(VideoEditPlanner.Plan("把第1版至第999版和第2版拼接",context).JoinVersions is { Length:1000 } full &&
            full[998] == 999 && full[999] == 2, "Keep the final request at the existing 1,000-take boundary.");
        foreach (var request in new[] { "把第3版至第1版和第2版拼接", "把第3版和第2版至第2版拼接",
                     "把第1版和第0版至第2版拼接", "把第1版至第1001版和第2版拼接", "把第1版至第1000版和第2版拼接" })
            Require(VideoEditPlanner.Plan(request,context).Reason == VideoEditReason.InvalidTimeline,
                "An invalid range must not turn into a list of just its endpoints: " + request);
        foreach (var request in new[] { "不要拼接第1版至第3版和第5版", "把第1版到第3版和第5版拼接？",
                     "加旁白「等等」，保留原声不变？", "不要加旁白「等等」，保留原声" })
            Require(VideoEditPlanner.Plan(request,context).Kind == VideoEditIntentKind.Ambiguous,
                "Do not execute a declined edit or a question: " + request);
        Require(VideoEditPlanner.Plan("加旁白「不要拼接第1版至第3版和第5版」", context) is
            { JoinVersions:null, Finish.Narration:"不要拼接第1版至第3版和第5版" }, "A quoted list is dialogue.");
        var english = VideoEditPlanner.Plan("Join versions 2 and 1, add subtitles \"After rain\", interpolate to 48 fps", context);
        Require(english.JoinVersions is [2, 1] && english.Finish is { Captions: "After rain", FrameRate: 48 }, "English local edit.");
        Require(VideoEditPlanner.Plan("添加背景音乐", context).Reason == VideoEditReason.MusicRequired, "Ask for the chosen file.");
        foreach (var request in new[] { "加配音「静音」，全片静音", "这版不要加字幕", "加字幕「还没说完", "补帧到0帧", "这版加旁白，保留原声，去掉配乐" })
            Require(VideoEditPlanner.Plan(request, context).Kind == VideoEditIntentKind.Ambiguous, "Don't shoot or partially apply: " + request);
        foreach (var request in new[] { "这版加字幕「等我」?", "Add captions \"Wait\"?", "这版静音，原声音量50%", "去掉原声，原声音量80%" })
            Require(VideoEditPlanner.Plan(request, context) is { Kind: VideoEditIntentKind.Ambiguous, Finish: null },
                "Do not silently discard the question or the requested source level: " + request);
        Require(VideoEditPlanner.Plan("这版加字幕「等我？」", context).Finish is { Captions: "等我？" } &&
            VideoEditPlanner.Plan("Add captions \"Wait?\"", context).Finish is { Captions: "Wait?" },
            "Question marks in a script are part of the caption.");
        Require(VideoEditPlanner.Plan("这版静音，原声音量0%", context).Finish is { Silent: true, SourceGain: 0 },
            "An explicit zero level agrees with muting the clip.");
        foreach (var request in new[]
        {
            "这版配乐音量22%", "这版旁白音量100%", "这版静音，原声音量50%", "这版原声音量50%，去掉原声",
            "这版保留原声，原声音量0%", "这版原声音量50%，原音音量20%",
            "加入背景音乐，音乐音量22%，配乐音量40%", "旁白「走吧」，旁白音量100%，配音音量20%"
        })
            Require(VideoEditPlanner.Plan(request, context with { ReplacementAudioPath = "chosen.wav" }) is
                { Kind: VideoEditIntentKind.Ambiguous, Reason: VideoEditReason.CannotDetermine, Finish: null },
                "A missing layer or conflicting levels must not produce an export or a track separation warning: " + request);
        var levels = VideoEditPlanner.Plan("配乐音量22%，加入背景音乐，音乐音量22%，旁白「走吧」，配音音量100%，原声50%，原音50%",
            context with { ReplacementAudioPath = "chosen.wav" });
        Require(levels.Finish is { MusicPath: "chosen.wav", MusicGain: .22, Narration: "走吧", VoiceGain: 1,
            SourceGain: .5, KeepLevel: true }, "Allow explicit defaults and agreeing levels on the requested tracks.");
        Require(VideoEditPlanner.Plan("这版保留原声，不要配乐", context).Reason == VideoEditReason.MixedAudio,
            "Separating a mixed soundtrack still needs the track separation explanation.");
        Require(VideoEditPlanner.Plan("把第一版和第二版拼在一起", context).IsLocalExport, "Join the saved takes locally.");
        foreach (var request in new[] { "做一个5秒的视频，小猫在走，字幕「雨后」", "黑板上写着“加字幕”，镜头固定", "拍一段海浪，保留原声" })
            Require(VideoEditPlanner.Plan(request, context).Kind == VideoEditIntentKind.None, "New shot mistaken for edit: " + request);
    }

    private static void JoinVoiceSources()
    {
        var owner = VideoSession.Create("同名短片");
        var other = VideoSession.Create("同名短片");
        owner.DraftPrompt = "未提交的改稿";
        owner.ReferenceAudioPaths.Add("draft.wav");
        other.DraftPrompt = "另一版";
        VideoClipVersion Take(string id, string words) => owner.RecordOutput(
            new VideoQueuedJob(owner.Id, words, new(), VideoMediaInputs.TextOnly)
                { Origin = new(new(words), null, "profile", null, new Dictionary<string,string>()) },
            id, id + ".mp4", CreativePiece.Digest(id));
        var a = Take("a","Open the gate");
        var b = Take("b","Wait here");
        var third = Take("c","灯亮了");
        VideoFinishInputs Read(VideoSession session, string request, bool mandarin = true) =>
            VideoFinishInputs.Resolve(session, session.SelectedVersion!,
                VideoEditPlanner.Plan(request, new(5,true)), mandarin);
        const string join = "把第1版和第2版拼接，加配音";
        var english = Read(owner,join);
        Require(english.Finish.VoiceEngine == VideoFinish.SystemVoice &&
            english.Sources.Select(s=>s.Clip.Id).SequenceEqual(new[] { a.Id,b.Id }) &&
            english.Sources.Select(s=>s.Text).SequenceEqual(new[] { "Open the gate","Wait here" }) &&
            owner.SelectedVersionId == third.Id, "An unrelated Chinese preview must not choose the join's voice.");
        Require(Read(owner,"加配音").Finish.VoiceEngine == VideoFinish.Neural &&
            Read(owner,"把第1版和第2版拼接，加旁白「请进」").Finish.VoiceEngine == VideoFinish.Neural &&
            Read(owner,"把第1版和第2版拼接，加字幕「靠岸」，加配音").Finish.VoiceEngine == VideoFinish.Neural &&
            Read(owner,"把第1版和第2版拼接，加自然配音").Finish.VoiceEngine == VideoFinish.Neural,
            "Keep the single take, supplied text, and explicit voice independent of scene language.");
        Require(owner.SelectVersion(a.Id) && Read(owner,join).Finish == english.Finish,
            "Switching the preview changed the same join.");
        var fourth = Take("d","落雨了");
        var cut = owner.RecordEdit(fourth,"trim.mp4",CreativePiece.Digest("trim"),
            new(fourth.Id,new(StartSeconds:1),512,288,4,true))!;
        Require(owner.SelectVersion(a.Id), "Restore the unrelated English preview.");
        var workspace = new VideoSessionWorkspace();
        workspace.ReplaceAll([owner, other],owner.Id);
        var directory = Directory.CreateTempSubdirectory("join-voice-");
        try
        {
            var disk = new VideoSessionStore(Path.Combine(directory.FullName,"sessions.json"));
            disk.Save(workspace);
            var copy = new VideoSessionWorkspace();
            Require(disk.LoadInto(copy).Restored, "Could not reopen the join inputs.");
            var current = copy.Active;
            const string chinese = "把第5版和第3版拼接，加配音";
            var resolved = Read(current,chinese);
            Require(resolved.Finish.VoiceEngine == VideoFinish.Neural &&
                resolved.Sources.Select(s=>s.Clip.Id).SequenceEqual(new[] { cut.Id,third.Id }) &&
                resolved.Sources.Select(s=>s.Text).SequenceEqual(new[] { "落雨了","灯亮了" }) &&
                Read(current,chinese,false).Finish.VoiceEngine == VideoFinish.SystemVoice &&
                Read(current,"把第5版和第3版拼接，加系统配音").Finish.VoiceEngine == VideoFinish.SystemVoice &&
                Read(current,"把第5版和第3版拼接，加旁白「Hold on」").Finish.VoiceEngine == VideoFinish.SystemVoice,
                "Use the trimmed clip's original words, in join order, without replacing an explicit voice or script.");
            foreach (var mixed in new[] { "把第3版和第2版拼接，加配音", "把第2版和第3版拼接，加配音" })
                Require(Read(current,mixed).Finish.VoiceEngine == VideoFinish.SystemVoice,
                    "Every joined line must be suitable for the Mandarin-only engine.");
            try
            {
                Read(current,"把第6版和第1版拼接，加配音");
                throw new Exception("A missing join input silently used the preview.");
            }
            catch (InvalidDataException error) when (error.Message == "bad-timeline") { }
            Require(current.SelectedVersionId == a.Id && current.DraftPrompt == "未提交的改稿" &&
                current.ReferenceAudioPaths is ["draft.wav"] && copy.Find(other.Id)?.DraftPrompt == "另一版" &&
                current.Versions.Count == 5, "Resolving the join changed the original inputs or the same-titled session.");
        }
        finally { directory.Delete(true); }
    }

    private static void IndependentNarrationLevels()
    {
        var context = new VideoEditContext(5,true,ReplacementAudioPath:"score.wav");
        VideoFinish Request(string text, VideoFilmPlan? film=null) =>
            VideoEditPlanner.Plan(text,context with { CurrentVoice=film?.LastVoice }).Finish ??
            throw new InvalidOperationException("Expected local finishing: " + text);
        var first = Request("加字幕「甲」，加旁白「独立」，原声50%，配音音量40%") with
            { VoiceEngine=VideoFinish.RecordedH3 };
        var source = new VideoFilmPlan("b","",[new("原镜","原镜",5,"clip-b","hash")],first,24,
            H3Recordings:[new("独立","voice.wav",new string('a',64))]);
        var score = Request("加入背景音乐，配乐音量20%",source) with { MusicSha256="score" };
        var scored = source.AddPass("scored","b",score,out var rebuild);
        Require(!rebuild && scored.Finish==first && scored.Subsequent is [var music] && music==score,
            "Adding music alone must preserve the separate voice and source settings.");
        var newScore = score with { MusicPath="second.wav",MusicGain=.3,MusicSha256="second" };
        var rescored = scored.AddPass("music","scored",newScore,out rebuild);
        Require(rebuild && rescored.Finish==first && rescored.Subsequent is [var replacement] && replacement==newScore,
            "Changing only the score still replaces just the score.");
        var edit = Request("加字幕「乙」，原声80%",scored);
        var changed = scored.AddPass("edited","scored",edit,out rebuild);
        var reopened = System.Text.Json.JsonSerializer.Deserialize<VideoFilmPlan>(
            System.Text.Json.JsonSerializer.Serialize(changed))!;
        Require(rebuild && reopened.ParentId=="scored" && reopened.Scenes[0].ClipId=="clip-b" &&
            reopened.Finish==(first with { Captions=null,SourceGain=.8 }) &&
            reopened.Subsequent is [var kept,var title] && kept==score && title==new VideoFinish(Captions:"乙") &&
            scored.Finish==first && source.Finish.Captions=="甲" && source.Subsequent==null,
            "Apply 80% before adding the 40% spoken script and 20% score. Keep the old version intact.");
        var preview = scored.PreviewPass(edit,out var replaces);
        Require(replaces && preview is { Captions:"乙",Narration:"独立",VoiceGain:.4,SourceGain:.8,
                VoiceEngine:VideoFinish.RecordedH3 } && scored.HasRecordingFor(preview) &&
            !(scored with { H3Recordings=null }).HasRecordingFor(preview),
            "Preflight a rebuild against the actual spoken lines, independently of the new title.");
        var titleAndScore = scored.AddPass("music-title","scored",
            newScore with { Captions="乙",SourceGain=.8,KeepLevel=true },out rebuild);
        Require(rebuild && titleAndScore.Finish==changed.Finish && titleAndScore.Subsequent is [var combined] &&
            combined==(newScore with { Captions="乙" }), "A new score should not apply the original level again.");
        foreach (var (command,level) in new[] { ("保留原声不变",.8),("原声80%",.8),("原声100%",1d),
                     ("原声0%",0d),("去掉原声",0d) })
        {
            var next = reopened.AddPass("again","edited",Request("加字幕「丙」，"+command,reopened),out rebuild);
            Require(rebuild && next.Finish is { Narration:"独立",VoiceGain:.4,Captions:null } &&
                next.Finish.SourceGain==level && (level!=1 || next.Finish.KeepLevel) &&
                next.Subsequent is [var soundtrack,var caption] && soundtrack==score && caption==new VideoFinish(Captions:"丙") &&
                reopened.Finish.SourceGain==.8 && next.HasRecordingFor(next.Finish),
                "An independent title must not scale or remove the narration or music: "+command);
        }
        var voiceOnly = source with { Finish=first with { Captions=null } };
        var firstTitle = voiceOnly.AddPass("t","b",edit,out rebuild);
        Require(rebuild && firstTitle.Finish.SourceGain==.8 && firstTitle.Subsequent is [{Captions:"乙",SourceGain:1}] &&
            firstTitle.Finish.VoiceGain==.4, "Adding the first caption with an original level also requires the unmixed input.");
        var musicFirst = source with { Finish=score,Subsequent=[first] };
        var early = musicFirst.AddPass("early","b",edit,out rebuild);
        Require(rebuild && early.Finish==(score with { SourceGain=.8,KeepLevel=true }) &&
            early.Subsequent is [{ Narration:"独立",VoiceGain:.4,SourceGain:1,KeepLevel:true },{ Captions:"乙",SourceGain:1 }],
            "Adjust the original before music even when the score was added first.");
        // An older AddPass stored the whole caption-and-level request after the mixed movie.
        var legacy = scored with { Finish=first with { Captions=null }, Subsequent=[score,edit] };
        var restore = Request("加字幕「丙」，原声100%",legacy);
        var fixedTitle = legacy.AddPass("fixed","scored",restore,out rebuild);
        Require(rebuild && fixedTitle.Finish is { SourceGain:1,KeepLevel:true,VoiceGain:.4 } &&
            fixedTitle.Subsequent is [var oldMusic,var newText] && oldMusic==score && newText==new VideoFinish(Captions:"丙") &&
            legacy.Subsequent![1].SourceGain==.8,
            "Replacing both the title and its original level must not leave the old 80% on the complete mix.");
        var levelOnly = new VideoFinish(SourceGain:.8,KeepLevel:true);
        var independent = legacy with { Subsequent=[score,levelOnly,edit with { Denoise=true }] };
        var separate = independent.AddPass("separate","scored",restore,out _);
        Require(separate.Subsequent is [var retainedMusic,var adjustment,var filter,{ Captions:"丙" }] &&
            retainedMusic==score && adjustment==levelOnly && filter==(levelOnly with { Denoise=true }),
            "Do not infer that a separate level or a picture effect is an old caption-only level from its percentage.");
        var earlier = source with { Finish=levelOnly with { Denoise=true },Subsequent=[first,score] };
        var unchanged = earlier.AddPass("separate","b",edit,out _);
        Require(unchanged.Finish==earlier.Finish && unchanged.LastVoice is { SourceGain:.8,VoiceGain:.4 },
            "Leave an independently authored effect before the voice alone.");
        var join = VideoEditPlanner.Plan("把第2版和第1版拼接，加字幕「乙」，原声80%",context with { CurrentVoice=scored.LastVoice });
        Require(join is { JoinVersions:[2,1], Finish:{ HasVoice:false,Captions:"乙",SourceGain:.8 } },
            "Joining selected movies never borrows the current preview's independently written voice.");
    }

    private static void CaptionVoiceReplacement()
    {
        var context = new VideoEditContext(5, true, ReplacementAudioPath:"new.wav");
        VideoFinish Request(string text, VideoFilmPlan? current = null) =>
            VideoEditPlanner.Plan(text,context with { CurrentVoice=current?.LastVoice }).Finish ??
            throw new InvalidOperationException("Expected a finishing request: " + text);
        VideoFilmPlan Film(string text) => new("b","",[new("场景","场景",5,"clip-b","hash")],
            Request(text) with { VoiceEngine=VideoFinish.SystemVoice },24);
        VideoFilmPlan Replace(VideoFilmPlan film, string request)
        {
            var copy = film.AddPass("c",film.Id,Request(request,film),out var rebuild);
            Require(rebuild && copy.Id=="c" && copy.ParentId==film.Id && copy.Scenes==film.Scenes,
                "Replace from this take's original shots and retain its identity.");
            return copy;
        }

        var original = Film("加字幕「甲」，加配音，保留原声不变") with
            { Rendered=new(24,[120],[new("甲",0,2)]) };
        var revised = Replace(original,"加字幕「乙」，保留原声不变");
        Require(revised.Finish==(original.Finish with { Captions="乙" }) && revised.Subsequent==null &&
            original.Finish is { Captions:"甲", AutoVoice:true, KeepLevel:true } &&
            original.Rendered?.Captions is [{ Text:"甲",End:2 }] && revised.Rendered is { Captions:null,Boundaries:[120] },
            "Do not leave level control on a different pass from its derived voice.");
        var quiet = Film("加字幕「甲」，加配音，配音音量0%，原声50%");
        foreach (var (change, level) in new[] { ("",.5), ("，保留原声不变",.5), ("，原声50%",.5),
                     ("，原声80%",.8), ("，原声100%",1d), ("，原声0%",0d) })
        {
            var next = Replace(quiet,"加字幕「乙」" + change);
            Require(next.Finish==(quiet.Finish with { Captions="乙",SourceGain=level }) && next.Subsequent==null,
                "Apply the new original level exactly once, without unmuting the voice: " + change);
        }
        var ducked = Film("加字幕「甲」，加配音");
        Require(Replace(ducked,"加字幕「保留原声」").Finish is { AutoVoice:true, KeepLevel:false } &&
            Replace(ducked,"加字幕「乙」，保留原声不变").Finish is { AutoVoice:true, KeepLevel:true,SourceGain:1 } &&
            Replace(quiet,"加字幕「乙」，不要原声").Finish is { AutoVoice:true,VoiceGain:0,SourceGain:0 },
            "Distinguish authored text, default ducking, an explicit keep and a muted source.");
        var explicitVoice = Replace(quiet,"加字幕「丙」，加自然配音，配音音量100%，原声80%");
        Require(explicitVoice.Finish is { Captions:"丙",AutoVoice:true,VoiceEngine:VideoFinish.Neural,
                VoiceGain:1,SourceGain:.8,KeepLevel:true } && explicitVoice.Subsequent==null &&
            Replace(quiet,"加字幕「乙」，加系统配音").Finish is { VoiceGain:0,SourceGain:.5,VoiceEngine:VideoFinish.SystemVoice },
            "An explicit new level, including 100%, wins. Other settings stay on the same track.");

        var score = new VideoFinish(MusicPath:"score.wav",MusicGain:.18,MusicSha256:"score");
        var effects = new VideoFinish(Denoise:true,SourceGain:.7,KeepLevel:true);
        var together = quiet with { Finish=quiet.Finish with { MusicPath="score.wav", MusicGain=.18,
            MusicSha256="score",Denoise=true } };
        var kept = Replace(together,"加字幕「乙」");
        Require(kept.Finish==(together.Finish with { Captions="乙" }) && kept.Subsequent==null,
            "Keep the original score and picture effects even when they share the voice layer.");
        var layered = quiet with { Finish=new(Upscale:true),Subsequent=[quiet.Finish,score,effects] };
        var changed = Replace(layered,"加字幕「丙」，原声80%，补帧到48帧");
        var preview = layered.PreviewPass(Request("加字幕「丙」，原声80%，补帧到48帧",layered),out var replaces);
        Require(replaces && preview==(changed.LastVoice! with { FrameRate=48 }),
            "Preview the changed voice and new effects even when a later pass is last.");
        var reopened = System.Text.Json.JsonSerializer.Deserialize<VideoFilmPlan>(
            System.Text.Json.JsonSerializer.Serialize(changed))!;
        Require(reopened.Finish==layered.Finish && reopened.Subsequent is [var voice,var music,var picture,{FrameRate:48}] &&
            voice==(quiet.Finish with { Captions="丙",SourceGain=.8 }) && music==score && picture==effects &&
            layered.Subsequent![0]==quiet.Finish && reopened.WithVoice("d","c",VideoFinish.Neural).Subsequent is
                [{ Captions:"丙",VoiceGain:0,SourceGain:.8,VoiceEngine:VideoFinish.Neural },_,_,_],
            "Keep the voice before the score and later effects after save, reopen and a voice switch.");
        var muted = Replace(layered,"加字幕「乙」，全片静音");
        Require(muted.LastVoice==null && muted.Subsequent is [..,{Silent:true,HasVoice:false,MusicPath:null}] &&
            muted.Subsequent.Any(p=>p.Captions=="乙") && layered.LastVoice==quiet.Finish &&
            layered.PreviewPass(Request("加字幕「乙」，全片静音",layered),out _) is { Silent:true,HasVoice:false,Captions:"乙" },
            "Make the final movie silent without generating a conflicting automatic narration.");
        var scoreEdit = Replace(layered,"加字幕「乙」，加入背景音乐，配乐音量30%");
        Require(scoreEdit.Subsequent is [{ Captions:"乙",VoiceGain:0 },var preserved,{ MusicPath:"new.wav",MusicGain:.3 }]
            && preserved==effects, "Replace a requested score once and keep unrelated effects.");

        var scene = Film("加配音和字幕");
        var manual = Film("加字幕「甲」，加旁白「独立」，配音音量40%");
        var legacy = quiet with { Finish=quiet.Finish with { Narration=" ",VoiceEngine=null } };
        Require(Replace(scene,"加字幕「乙」").LastVoice is { Captions:"乙",AutoVoice:true } &&
            Replace(legacy,"加字幕「乙」").LastVoice is { Captions:"乙",AutoVoice:true,Narration:null,VoiceEngine:null } &&
            Replace(manual,"加字幕「乙」").LastVoice is { Narration:"独立",VoiceGain:.4,Captions:null } &&
            Replace(quiet with { Finish=new(Captions:"甲") },"加字幕「乙」，保留原声").Finish is
                { Captions:"乙",HasVoice:false,KeepLevel:false },
            "Follow a common automatic script but keep separate narration and ordinary captions independent.");
        var join = VideoEditPlanner.Plan("把第2版和第1版拼接，加字幕「乙」，保留原声",context with { CurrentVoice=quiet.LastVoice });
        Require(join is { JoinVersions:[2,1],Finish:{ Captions:"乙",HasVoice:false,KeepLevel:false,SourceGain:1 } },
            "An explicit join must not inherit the preview's voice or source level.");
        var dubbedJoin = VideoEditPlanner.Plan("把第2版和第1版拼接，加字幕「乙」，加配音",context with { CurrentVoice=quiet.LastVoice });
        Require(dubbedJoin is { JoinVersions:[2,1],Finish:{ Captions:"乙",AutoVoice:true,VoiceGain:1,SourceGain:1 } },
            "A new voice on a join must not inherit the preview's muted voice.");
        var recorded = original with { H3Recordings=[new("甲","old.wav",new string('a',64))] };
        var h3 = recorded.WithVoice("h3","b",VideoFinish.RecordedH3);
        var other = Replace(h3,"加字幕「乙」");
        Require(h3.HasRecordingFor(h3.LastVoice!) && !other.HasRecordingFor(other.LastVoice!) &&
            other.LastVoice is { VoiceEngine:VideoFinish.RecordedH3,Captions:"乙" } &&
            h3.PreviewPass(Request("加字幕「乙」",h3),out _)==other.LastVoice,
            "Keep the chosen engine but never bind an old recording to changed words.");
    }
}
