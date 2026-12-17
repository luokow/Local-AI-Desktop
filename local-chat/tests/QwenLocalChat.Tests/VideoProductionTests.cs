using QwenLocalChat.Core;

internal static class VideoProductionTests
{
    private static void Require(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }

    public static void FilmRetake()
    {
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
            Require(loaded.RestoreDraft() && loaded.DraftPrompt=="未发出的独立草稿", "Draft swap.");
            Require(!loaded.ReuseFilm(b.Id) && !VideoSession.Create().ReuseFilm(movie.Id),"Do not borrow another clip or session.");
        }
        finally { if(File.Exists(path))File.Delete(path); }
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
        var context = new VideoEditContext(5.17, true);
        var edit = VideoEditPlanner.Plan("加字幕「雨后散步」，配音「雨后散步」，保留原声", context);
        Require(edit.IsLocalExport, "Narration and subtitles must not start a new generation.");
        Require(edit.Finish is { Captions: "雨后散步", Narration: "雨后散步", SourceGain: 1 }, "Both quoted scripts survive.");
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
        var english = VideoEditPlanner.Plan("Join versions 2 and 1, add subtitles \"After rain\", interpolate to 48 fps", context);
        Require(english.JoinVersions is [2, 1] && english.Finish is { Captions: "After rain", FrameRate: 48 }, "English local edit.");
        Require(VideoEditPlanner.Plan("添加背景音乐", context).Reason == VideoEditReason.MusicRequired, "Ask for the chosen file.");
        foreach (var request in new[] { "加配音「静音」，全片静音", "这版不要加字幕", "加字幕「还没说完", "补帧到0帧", "这版加旁白，保留原声，去掉配乐" })
            Require(VideoEditPlanner.Plan(request, context).Kind == VideoEditIntentKind.Ambiguous, "Don't shoot or partially apply: " + request);
        Require(VideoEditPlanner.Plan("把第一版和第二版拼在一起", context).IsLocalExport, "Join the saved takes locally.");
        foreach (var request in new[] { "做一个5秒的视频，小猫在走，字幕「雨后」", "黑板上写着“加字幕”，镜头固定", "拍一段海浪，保留原声" })
            Require(VideoEditPlanner.Plan(request, context).Kind == VideoEditIntentKind.None, "New shot mistaken for edit: " + request);
    }
}
