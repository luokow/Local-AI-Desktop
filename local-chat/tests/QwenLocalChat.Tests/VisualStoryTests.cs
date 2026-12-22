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
