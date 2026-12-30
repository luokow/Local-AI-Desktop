using QwenLocalChat.Core;

internal static class VisualStoryTests
{
    private static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }

    public static void Run()
    {
        var caps = new VideoGenerationCapabilities(24, 17, 5, 64, 2048, 32, 1048576, 5, 30, 1, 40);
        var draft = new VideoStoryboardDraft([
            new("猫看向窗外", 5, "慢推", null, "<Picture 1>"),
            new("猫穿过门槛", 7, "侧跟", "从上一镜自然接拍")
        ], "后期保留环境声").Normalize(caps)!;
        var prompt = draft.ToPrompt();
        Require(prompt.Contains("第 1 镜：猫看向窗外；慢推；<Picture 1>") && prompt.Contains("第 2 镜：猫穿过门槛；侧跟；从上一镜自然接拍"),
            "structured storyboard must serialize action, camera, transition and reference");
        Require(draft.ToStory(caps)?.Scenes is { Length: 2 } scenes && scenes[0].Seconds == 5 && scenes[1].Seconds == 7,
            "prepared story must receive the individual scene durations");
        Require(new VideoStoryboardDraft([new("a", 0), new("b", 999)]).Normalize(caps) is { Shots: var clamped }
                && clamped[0].Seconds == 5 && clamped[1].Seconds == 30,
            "out-of-range shot durations must clamp to the model bounds");

        var source = VideoStory.Plan("做一个12秒的视频，水彩画风，第一镜小鸟飞过屋顶，第二镜落在枝头，配音和字幕「清晨，鸟儿醒了。」", caps)!;
        var parsedDraft = VideoStoryboardDraft.FromStory(source);
        var edited = parsedDraft with { Shots = [parsedDraft.Shots[0] with { Seconds=7 }, parsedDraft.Shots[1] with { Seconds=5 }] };
        var plan = edited.ToStory(caps)!.Bind(24);
        Require(edited.ToPrompt() == parsedDraft.ToPrompt() && edited.Matches(edited.ToPrompt(true))
            && plan.Scenes[0].Seconds == 7 && plan.Scenes[1].Seconds == 5 && plan.Duration == 12,
            "same-total edits and language switches keep individual shot timings");
        Require(source.Finish.HasVoice && plan.Finish == source.Finish && plan.Scenes.All(s => s.Prompt.Contains("水彩画风")),
            "preserve style and the original voice and caption instructions through an edit");
        Require(draft.ToStory(caps)!.Scenes[0].Prompt.Contains("慢推") && draft.ToStory(caps)!.Scenes[0].Prompt.Contains("<Picture 1>"),
            "actual scene prompt must include its camera and reference");
        Require(new VideoStoryboardDraft([new("alpha",5), new("",5), new("omega",5)]).Normalize(caps) is null,
            "a blank card must never silently remove a shot");
        foreach (var blank in new[] {
            "第 1 镜：开门\r\n第 2 镜：\r\n第 3 镜：关门",
            "第一镜开门，第二镜，第三镜关门",
            "Shot 1: Open\nShot 2:\nShot 3: Close" })
            Require(VideoStory.Plan(blank, caps)?.Error == VideoEditReason.InvalidTimeline,
                "an empty shot must not take the following shot's number and action");
        var numbered = VideoStory.Plan("第 1 镜：开门\r\n第 2 镜：举伞\r\n第 3 镜：关门", caps);
        Require(numbered?.Scenes is [{ Action: "开门" }, { Action: "举伞" }, { Action: "关门" }],
            "a numbered multiline draft must keep all three actions separate");
        var path = Path.Combine(Path.GetTempPath(), "visual-story-" + Guid.NewGuid().ToString("N") + ".json");
        try
        {
            VideoSession Reload()
            {
                var sessions = new VideoSessionWorkspace();
                Require(new VideoSessionStore(path).LoadInto(sessions).Restored, "video session restore failed");
                return sessions.EnsureBootstrap();
            }
            var workspace = new VideoSessionWorkspace();
            var session = workspace.EnsureBootstrap();
            session.DraftPrompt = prompt;
            session.StoryboardDraft = draft;
            new VideoSessionStore(path).Save(workspace);
            var restored = Reload();
            Require(restored.StoryboardDraft is { Shots: { Length: 2 } saved }
                && saved[0] == draft.Shots[0] && saved[1] == draft.Shots[1] && restored.DraftPrompt == prompt,
                "storyboard must survive save and reload");

            var other = VideoSession.Create("同名");
            other.DraftPrompt = "乙的独立稿";
            other.FirstFramePath = "乙.png";
            restored.Title = other.Title;
            restored.ReferenceImagePaths = ["甲.png"];
            workspace.ReplaceAll([restored, other], restored.Id);
            var moved = draft with { Shots = [draft.Shots[1] with { Action = "猫举起前爪" }, draft.Shots[0]], ReviewEachShot = true };
            restored.StoryboardDraft = moved;
            restored.DraftPrompt = moved.ToPrompt();
            const string takeText = "summary: 白天花园\ndetailed_description: 白天花园";
            var job = new VideoQueuedJob(restored.Id, takeText, new() { RandomSeed = false }, VideoMediaInputs.TextOnly)
            {
                Origin = new(new(takeText), null, "h3", null, new Dictionary<string, string>())
            };
            var take = restored.RecordOutput(job, "saved", "saved.mp4", CreativePiece.Digest("saved"));
            Require(!restored.ReuseVersion("missing") && restored.PreviousDraft == null && restored.StoryboardDraft == moved,
                "an unavailable take must not displace the edited board");
            Require(restored.ReuseVersion(take.Id, "把白天改成晚上", out _) &&
                restored.DraftPrompt == "summary: 白天花园\ndetailed_description: 晚上花园" && restored.RestoreDraft(),
                "only the picture in the new draft should change before undo");
            Require(workspace.TryActivate(other.Id, _ => { }, out _), "switch to the other draft");
            var store = new VideoSessionStore(path);
            store.Save(workspace);
            var reopened = new VideoSessionWorkspace();
            Require(store.LoadInto(reopened).Restored && reopened.Active.Id == other.Id &&
                reopened.Active is { DraftPrompt: "乙的独立稿", FirstFramePath: "乙.png", StoryboardDraft: null },
                "the same-title neighbor should stay independent");
            Require(reopened.TryActivate(restored.Id, _ => { }, out var owner) && owner.DraftPrompt == moved.ToPrompt() &&
                owner.StoryboardDraft is { ReviewEachShot: true, Shots: [{ Action: "猫举起前爪", Seconds: 7, Camera: "侧跟" }, var adjacent] } &&
                adjacent == draft.Shots[0] && owner.ReferenceImagePaths is ["甲.png"] &&
                owner.SelectedVersion?.Request?.Prompt == takeText && owner.PreviousDraft?.Editor.Text == "summary: 白天花园\ndetailed_description: 晚上花园",
                "undo must retain the moved shot, its neighbor, the original take and the separate revision");

            var legacy = new VideoSessionWorkspace();
            var old = legacy.EnsureBootstrap();
            old.DraftPrompt = "旧稿不带结构化分镜。";
            new VideoSessionStore(path).Save(legacy);
            var reread = Reload();
            Require(reread.StoryboardDraft is null && reread.DraftPrompt == old.DraftPrompt, "legacy text draft must remain unchanged");
        }
        finally { try { File.Delete(path); } catch { } }
    }
}
