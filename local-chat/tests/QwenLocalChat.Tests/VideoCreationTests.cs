using QwenLocalChat.Core;

internal static class VideoCreationTests
{
    private static void Check(bool value, string message)
    {
        if (!value) throw new InvalidOperationException(message);
    }

    public static void Run()
    {
        var capabilities = new VideoGenerationCapabilities(24, 4, 0, 64, 1024, 32, 1024 * 1024, 5, 15, 1, 30);
        var baseSettings = new VideoGenerationSettings { Width = 256, Height = 256, DurationSeconds = 5, Steps = 10 };
        var vertical = new VideoMediaFact("a.png", "image", 720, 1280);
        var plan = VideoCreationPlan.Build("雨中路灯，竖屏，时长 8 秒", [vertical], baseSettings, capabilities, VideoQuality.Auto, false);
        Check(plan.SuggestedMode == VideoConditioningMode.FirstFrame, "one image should be the opening frame");
        Check(plan.SuggestedSettings.DurationSeconds == 8, "explicit duration should apply to auto parameters");
        Check(plan.SuggestedSettings.Height > plan.SuggestedSettings.Width, "source geometry should drive auto framing");
        Check(plan.SummaryZh.Contains("文字指定 8 秒"), "summary should disclose duration source");
        var wide = VideoCreationPlan.Build("做成横屏短片", [vertical], baseSettings, capabilities, VideoQuality.Auto, false);
        Check(wide.SuggestedSettings.Width > wide.SuggestedSettings.Height, "an explicit framing should win over a source photo");
        var locked = VideoCreationPlan.Build("做成横屏短片", [vertical], baseSettings, capabilities, VideoQuality.Manual, true);
        Check(locked.SuggestedSettings == baseSettings, "a typed framing must not override manual dimensions");
        var implied = VideoCreationPlan.Build("a mountain landscape", [vertical], baseSettings, capabilities, VideoQuality.Auto, false);
        Check(implied.SuggestedSettings.Width < implied.SuggestedSettings.Height, "scene nouns must not override a portrait reference");
        var person = vertical with { FaceCandidateCount = 1 };
        var lake = new VideoMediaFact("lake.jpg", "image", 1920, 1080);
        foreach (var order in new[] { new[] { person, lake }, new[] { lake, person } })
        {
            var guide = VideoCreationPlan.Build("两张都作为参考图，让她在海边散步", order, baseSettings, capabilities, VideoQuality.Auto, false);
            Check(guide.FramingMedia == person && guide.SuggestedSettings.Height > guide.SuggestedSettings.Width
                && guide.Media[0] == order[0], "person cue must guide the framing without renumbering references");
            var prompt = VideoCreationPrompt.EnhanceDetails("让她在海边散步", guide);
            Check(prompt.Submission.Contains("面部特征") && prompt.Submission.Contains("服装") && prompt.Submission.Contains("取景平稳"),
                "a likely face and an explicit person cue should guide consistency and framing");
            Check(!VideoCreationPrompt.Enhance("让她换装，镜头快速推进", guide).Contains("沿用照片"), "do not lock a requested costume change");
        }
        var scene = VideoCreationPlan.Build("图1作为主体，图2作为背景", [lake,person], baseSettings, capabilities, VideoQuality.Auto, false);
        Check(scene.SuggestedMode == VideoConditioningMode.SingleReferenceImage && scene.FramingMedia == lake, "numbered roles");
        var ordered = VideoCreationPlan.Build("第一张做首帧，第二张做尾帧，让她入画", [lake,person], baseSettings, capabilities, VideoQuality.Auto, false);
        Check(ordered.SuggestedMode == VideoConditioningMode.FirstLastFrame && ordered.FramingMedia == lake, "explicit frame order");
        Check(!VideoCreationPrompt.Enhance("让她在海边散步", ordered).Contains("沿用照片"), "do not invent a face in the opening image");
        Check(VideoCreationPrompt.Enhance("", ordered).Length == 0, "media alone must not invent a generation request");

        var manual = VideoCreationPlan.Build("第 2 秒出现水花", [vertical], baseSettings with { DurationSeconds = 5 }, capabilities, VideoQuality.Auto, true);
        Check(manual.SuggestedSettings.DurationSeconds == 5 && !manual.HasExplicitDuration, "an event timestamp must not become video duration");

        var refs = VideoCreationPlan.Build("两张都是参考图，水彩风格，全片静音", [
            new VideoMediaFact("a.png", "image", 800, 600),
            new VideoMediaFact("b.png", "image", 800, 600)], baseSettings, capabilities, VideoQuality.Auto, false);
        Check(refs.SuggestedMode == VideoConditioningMode.SingleReferenceImage, "explicit reference pair should remain reference media");
        Check(VideoPromptComposer.ForSubmission("水彩风格，全片静音", 5, refs.SuggestedMode).Contains("全片静音"), "creation planning must not erase explicit sound or style");
        var finalPrompt = VideoCreationPrompt.Enhance("水彩风格，全片静音", refs);
        Check(finalPrompt.Contains("水彩风格") && finalPrompt.Contains("全片静音"), "submission enhancement must preserve explicit authored constraints");

        var mixed = VideoCreationPlan.Build("跟着参考视频的节奏", [
            new VideoMediaFact("take.mp4", "video", DurationSeconds: 5, HasAudio: true),
            new VideoMediaFact("voice.wav", "audio", DurationSeconds: 2, HasAudio: true)], baseSettings, capabilities, VideoQuality.Auto, false);
        Check(mixed.Warnings.Count == 1 && mixed.Warnings[0].Contains("分开提交"), "mixed sound sources need a review warning");

        var limited = VideoCreationPlan.Build("时长 30 秒", [], baseSettings, capabilities, VideoQuality.Auto, false);
        Check(limited.SuggestedSettings.DurationSeconds == 15 && limited.DurationWasClamped && limited.RequestedDurationSeconds == 30,
            "unsupported requested duration needs an explicit warning");
        var durationLocked = VideoCreationPlan.Build("时长 8 秒", [], baseSettings, capabilities, VideoQuality.Auto, false, durationManual: true);
        Check(durationLocked.SuggestedSettings.DurationSeconds == 5 && durationLocked.Warnings.Any(item => item.Contains("手动时长")),
            "manual duration must remain independent from natural language");
        var manualQualityAutoDuration = VideoCreationPlan.Build("时长 8 秒", [], baseSettings, capabilities, VideoQuality.Manual, true, durationManual: false);
        Check(manualQualityAutoDuration.SuggestedSettings.DurationSeconds == 8,
            "manual quality must not implicitly lock duration");

        foreach (var (words, expected) in new[]
        {
            ("做个五秒的短片，画里的小船向右漂，第二秒开始下雨，镜头固定。", 5),
            ("拍个5秒的片子", 5),
            ("生成5秒短片", 5),
            ("做一个30秒的视频", 30),
            ("片长8秒，第2秒出现水花", 8),
            ("时长十秒", 10),
            ("a five-second clip", 5),
        })
        {
            var durationPlan = VideoCreationPlan.Build(words, [], baseSettings, capabilities, VideoQuality.Auto, false);
            Check(durationPlan.RequestedDurationSeconds == expected, $"failed to recognize total duration: {words}");
        }
        foreach (var words in new[] { "第2秒开始下雨", "前3秒看不见", "持续发光3秒后停住" })
        {
            var eventPlan = VideoCreationPlan.Build(words, [], baseSettings, capabilities, VideoQuality.Auto, false);
            Check(eventPlan.RequestedDurationSeconds is null, $"event duration must not be total duration: {words}");
        }

        var coastal = VideoCreationPlan.Build("让她在海边散步，风吹动头发，有点电影感。", [vertical],
            baseSettings, capabilities, VideoQuality.Auto, true, durationManual: false);
        var enhanced = VideoCreationPrompt.EnhanceDetails("让她在海边散步，风吹动头发，有点电影感。", coastal);
        Check(enhanced.Original == "让她在海边散步，风吹动头发，有点电影感。", "original authored request changed");
        Check(enhanced.AddedNotes.Any(item => item.Contains("步态")) && enhanced.AddedNotes.Any(item => item.Contains("海浪")),
            "simple coastal walking request needs concrete continuity and scene sound");
        Check(enhanced.Submission.Contains("让她在海边散步") && enhanced.Submission.Contains("风吹动头发"),
            "enhancement lost the user's action or detail");
        var doorway = VideoCreationPrompt.EnhanceDetails("水彩风格，固定机位。女孩推开门，跨过门槛走到屋外。", coastal);
        Check(doorway.AddedNotes.Any(item => item.Contains("门槛") && item.Contains("脚"))
            && doorway.AddedNotes.Any(item => item.Contains("遮挡")),
            "a direct doorway action needs contact, silhouette, and occlusion continuity without replacing the chosen style or camera");
        Check(doorway.Submission.Contains("水彩风格") && doorway.Submission.Contains("固定机位"),
            "motion guidance must preserve an authored style and fixed camera");
        var objectAction = VideoCreationPrompt.EnhanceDetails("男孩拿起桌上的玻璃杯，再轻轻放下。", coastal);
        Check(objectAction.AddedNotes.Any(item => item.Contains("手") && item.Contains("玻璃杯"))
            && !objectAction.AddedNotes.Any(item => item.Contains("遮挡")),
            "object interaction needs its stated hand contact but must not invent an occluder");
        var noExit = VideoCreationPrompt.EnhanceDetails("女孩在室内散步，不要走出门。", coastal);
        Check(!noExit.AddedNotes.Any(item => item.Contains("门槛")),
            "a negated exit must not receive a threshold-crossing instruction");
        var running = VideoCreationPrompt.EnhanceDetails("一只金色小狗从草坪左侧快速跑向右侧，中间短暂经过一根细树干后面，镜头固定。", coastal);
        Check(running.AddedNotes.Any(item => item.Contains("脚掌") && item.Contains("重心"))
            && running.AddedNotes.Any(item => item.Contains("树干在前景") && item.Contains("行进方向")),
            "a real run with a named occluder needs foot contact, weight shift, and directional reappearance");
        var stopMotion = VideoCreationPrompt.EnhanceDetails("定格动画风格，小狗跑过草坪。", coastal);
        Check(!stopMotion.AddedNotes.Any(item => item.Contains("脚掌") || item.Contains("步态")),
            "an explicitly discontinuous style must not receive realistic motion continuity");
        var frameReview = VideoCreationPrompt.EnhanceDetails("逐帧检查小狗跑过草坪。", coastal);
        Check(frameReview.AddedNotes.Any(item => item.Contains("脚掌")),
            "a frame-by-frame review is not an intentional stop-motion style");
        var quotedRun = VideoCreationPrompt.EnhanceDetails("女孩说“我要跑出去”，镜头固定。", coastal);
        Check(!quotedRun.AddedNotes.Any(item => item.Contains("脚掌") || item.Contains("重心")),
            "quoted dialogue is not a requested physical action");
        var explicitSound = VideoCreationPrompt.EnhanceDetails("让她在海边散步，静音，水彩风格", coastal);
        foreach (var text in new[] { "纸船向右漂浮", "猫向上跳", "女孩转身" })
            Check(VideoCreationPrompt.EnhanceDetails(text, coastal).AddedNotes.Any(n => n.Contains("连续") || n.Contains("连贯")),
                "Keep existing non-walking motion guidance: " + text);
        foreach (var text in new[] { "小猫不跑", "无人机从树干前飞过", "小狗在草坪上走，脚掌接地，重心平稳转移", "画面里没有遮挡，猫静止不动" })
            Check(!VideoCreationPrompt.EnhanceDetails(text, coastal).AddedNotes.Any(n => n.Contains("脚掌") || n.Contains("遮挡物在前")),
                "Do not repeat or invent motion: " + text);
        Check(!explicitSound.AddedNotes.Any(item => item.StartsWith("声音", StringComparison.Ordinal)),
            "explicit silence must not receive an ambient sound default");
        Check(VideoPromptComposer.Inspect(explicitSound.Submission).RequiresSilentOutput,
            "explicit silence must survive prompt assembly");
        foreach (var note in new[] { "山湖倒影，无配乐", "女孩说“全片静音”，随后响起鸟鸣", "保留水声，去掉配乐" })
            Check(!VideoPromptComposer.Inspect(VideoCreationPrompt.Enhance(note, coastal)).RequiresSilentOutput,
                "only an explicit request for complete silence should remove the whole soundtrack: " + note);
        var custom = VideoCreationPrompt.EnhanceDetails("画面", coastal, template: "integrated_multimodal_description: [Shot 1] custom");
        Check(custom.AddedNotes.Count == 0 && custom.AuthoredNotes == "画面", "custom template must remain untouched");
        var landscape = VideoPromptComposer.ForSubmission(
            "横屏 16:9，自然纪录片风格。清晨的高山湖面映出雪峰，几缕薄雾缓慢掠过水面，镜头固定，无人物，无配乐。",
            5, VideoConditioningMode.Text);
        Check(!landscape.Contains("Quiet room tone", StringComparison.OrdinalIgnoreCase)
            && !landscape.Contains("fabric movement", StringComparison.OrdinalIgnoreCase),
            "landscape must not receive indoor room/fabric default sound");
    }
}
