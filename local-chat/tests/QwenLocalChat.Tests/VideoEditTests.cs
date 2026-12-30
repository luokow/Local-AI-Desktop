using QwenLocalChat.Core;

internal static class VideoEditTests
{
    public static void Run()
    {
        var ready = new VideoEditContext(5.17, true, PositionSeconds: 2.5, HasPreviousVersion: true);
        Equal(VideoEditIntentKind.Mute, VideoEditPlanner.Plan("这版静音", ready).Kind);
        Equal(true, VideoEditPlanner.NamesExistingTake("请把这版静音"));
        Equal(false, VideoEditPlanner.NamesExistingTake("这段视频拍在海边，风吹动头发"));
        Equal(VideoEditIntentKind.Ambiguous, VideoEditPlanner.Plan("保留水声，把配乐去掉", ready).Kind);
        Equal(VideoEditReason.MixedAudio, VideoEditPlanner.Plan("保留水声，把配乐去掉", ready).Reason);
        Equal(VideoEditIntentKind.Trim, VideoEditPlanner.Plan("保留前 3 秒", ready).Kind);
        Equal(2d, VideoEditPlanner.Plan("Keep the first 2 seconds", ready).Changes!.EndSeconds!.Value);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("Keep the first 2 seconds of rain, then show the sun", ready).Kind);
        Equal(VideoEditIntentKind.Continue, VideoEditPlanner.Plan("前两秒很好，从这里接着拍，让船靠岸", ready).Kind);
        Equal(2.5, VideoEditPlanner.Plan("从这里接着拍", ready).PreserveBeforeSeconds!.Value);
        var threeSeconds = VideoEditPlanner.Plan("保留前三秒，从那里接着拍，小船靠岸", ready);
        Equal(VideoEditIntentKind.Continue, threeSeconds.Kind);
        Equal(3d, threeSeconds.ContinuationSeconds!.Value);
        Equal("小船靠岸", threeSeconds.RegenerationPrompt!);
        Equal(VideoEditIntentKind.Regenerate, VideoEditPlanner.Plan("把白天改成晚上", ready).Kind);
        Equal(VideoEditIntentKind.RestorePrevious, VideoEditPlanner.Plan("还是上一版好", ready).Kind);
        Equal(VideoEditIntentKind.Speed, VideoEditPlanner.Plan("这版人物走得太快了", ready).Kind);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("不要放慢镜头，风筝慢慢升起", ready).Kind);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("一只橙色纸船在水面缓缓向右漂，镜头固定，全片静音", ready).Kind);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("风筝慢慢升起", ready).Kind);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("镜头快速推进", ready).Kind);
        var range = VideoEditPlanner.Plan("剪辑从 1 秒到 3 秒", ready);
        Equal(VideoEditIntentKind.Trim, range.Kind);
        Equal(1d, range.Changes!.StartSeconds);
        Equal(3d, range.Changes.EndSeconds!.Value);
        var combined = VideoEditPlanner.Plan("这版静音并剪辑从 1 秒到 3 秒", ready);
        Equal(VideoEditIntentKind.Mute, combined.Kind);
        Equal(3d, combined.Changes!.EndSeconds!.Value);
        Equal(VideoEditIntentKind.Ambiguous, VideoEditPlanner.Plan("替换音轨", ready).Kind);
        var audio = VideoEditPlanner.Plan("替换音轨", ready with { ReplacementAudioPath = "D:\\audio.wav" });
        Equal(VideoEditIntentKind.ReplaceAudio, audio.Kind);
        Equal("D:\\audio.wav", audio.Changes!.ReplacementAudioPath!);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("高山湖水，人物保持稳定，镜头固定，无配乐。", ready).Kind);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("女孩说“这版静音”，接着向右看", ready).Kind);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("日落下的群峰，不要背景音乐，保留鸟鸣", ready).Kind);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("从这里可以看到远方，固定镜头。", ready).Kind);
        foreach (var fresh in new[] { "把白色猫咪改成橘猫，坐在窗边", "手持镜头防抖后跟拍跑者，夜景霓虹", "用回上一版的蓝紫配色，拍一只猫", "保留前 3 秒的雨声，随后城市亮起来" })
            Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan(fresh, ready).Kind);
        Equal(VideoEditIntentKind.Ambiguous, VideoEditPlanner.Plan("截取4秒到1秒", ready).Kind);
        Equal(VideoEditIntentKind.Ambiguous, VideoEditPlanner.Plan("不要把这版静音", ready).Kind);
        Equal(VideoEditIntentKind.Ambiguous, VideoEditPlanner.Plan("换个背景音乐", ready).Kind);
        Equal(VideoEditIntentKind.RestorePrevious, VideoEditPlanner.Plan("还是上一个版本好", ready).Kind);
        var gradual = VideoEditPlanner.Plan("人物挺好的，就是走得太快了，镜头也不要晃。", ready);
        Equal(true, gradual.Changes!.Stabilize);
        Equal(0.8, gradual.Changes.Speed);
        Equal(1.25, VideoEditPlanner.Plan("这版走得太慢了", ready).Changes!.Speed);
        Equal(3d, VideoEditPlanner.Plan("只保留前三秒并静音", ready).Changes!.EndSeconds!.Value);
        Equal(true, VideoEditPlanner.Plan("只保留前三秒并静音", ready).Changes!.Mute);
        var prompt = VideoPromptComposer.Compose("白天花园，风吹动树叶，只有鸟鸣，无配乐。");
        var revise = VideoShotRevision.Apply(prompt, "把白天改成晚上");
        Equal(false, revise.Contains("白天"));
        Equal(true, revise.Contains("晚上花园"));
        Equal(VideoPromptComposer.Inspect(prompt).Sound, VideoPromptComposer.Inspect(revise).Sound);
        Equal(VideoPromptComposer.Inspect(prompt).Music, VideoPromptComposer.Inspect(revise).Music);
        const string same = "summary: 白天花园\ndetailed_description: 白天花园\noverall_soundscape: 鸟鸣";
        Equal("summary: 白天花园\ndetailed_description: 晚上花园\noverall_soundscape: 鸟鸣",
            VideoShotRevision.Apply(same, "把白天改成晚上"));
        const string manual = "detailed_description: 白天花园\r\nintegrated_multimodal_description:\r\n  白天花园\r\n举伞  \r\noverall_soundscape: 鸟鸣";
        Equal("detailed_description: 白天花园\r\nintegrated_multimodal_description:\r\n  晚上花园\r\n举伞  \r\noverall_soundscape: 鸟鸣",
            VideoShotRevision.Apply(manual, "把白天改成晚上"));
        Equal("summary: 白天花园", VideoShotRevision.Apply("summary: 白天花园", "把白天改成晚上"));
        Equal("  晚上花园  ", VideoShotRevision.Apply("  白天花园  ", "把白天改成晚上"));
        Equal(VideoEditIntentKind.Ambiguous, VideoEditPlanner.Plan("这版静音", ready with { HasAudio = false }).Kind);
        CheckEditScope(ready with { ReplacementAudioPath = @"D:\audio.wav" });
        CheckAuthoredDirections(ready);
        CheckContinuationBoundary(ready);
        CheckOrdinalEnd(ready);
    }

    private static void CheckEditScope(VideoEditContext ready)
    {
        // None would submit a new shot. These are about the selected take, but
        // must neither export a partial interpretation nor swap to another draft.
        foreach (var words in new[]
        {
            "这版不要只保留前三秒", "这版保留前3秒的雨声", "能不能保留前三秒？", "这版‘保留前三秒’是什么意思？",
            "这版静音？", "这版不要从这里接着拍", "这版替换音轨的前2秒", "这版替换音轨吗？",
            "这版从这里接着拍吗", "这版不要改成静音", "这版从这里接着拍可以吗", "Can you mute this clip?",
            "这版从这里接着拍行不行", "这版从这里接着拍好不好", "这版改成夜景吗", "这版把白天改成晚上可以吗",
            "这版改为傍晚好吗", "这版换成夜景怎么样", "这版剪辑从1秒到3秒，从那里接着拍，小船靠岸",
            "这版不要剪辑从1秒到3秒", "这版截取1秒到3秒，保留前2秒",
            "这版不是要剪成只保留前三秒", "这版剪到只保留前3秒的雨声", "Keep the first 2 seconds please?",
            "这版换成我选的音乐", "这版把配乐换成刚选的音乐", "这版保留前三秒，再把白天改成晚上",
            "这版静音，再把画面改成傍晚", "这版把画面改成傍晚，再静音", "这版把画面改成傍晚，再慢一点",
            "Don't keep the first 2 seconds", "Can I trim from 1 to 3 seconds?", "Do not continue from here",
            "Do not keep only the first 3 seconds", "Can you keep only the first 2 seconds?",
            "This clip, keep only the first 3 seconds of the music",
            "This clip, replace audio for the first 2 seconds", "This clip, keep the first 2 seconds of rain", "Mute?"
        })
        {
            var edit = VideoEditPlanner.Plan(words, ready);
            if (edit is not { Kind: VideoEditIntentKind.Ambiguous, Changes: null, ContinuationSeconds: null, RegenerationPrompt: null })
                throw new InvalidOperationException($"Expected review for {words}, got {edit}.");
        }
        foreach (var (words, seconds) in new[]
        {
            ("把这版剪到只保留前三秒", 3), ("这版帮我剪到保留前3秒", 3), ("请把这版只保留前2秒吧", 2),
            ("这版只保留前3秒就好", 3), ("把这版剪成只保留前三秒", 3), ("Keep the first 2 seconds please", 2),
            ("Keep only the first 1 second", 1), ("Only keep the first 3 seconds", 3),
            ("Keep the first 3 seconds only", 3), ("This clip, keep only the first 3 seconds", 3)
        })
        {
            var trim = VideoEditPlanner.Plan(words, ready);
            if (trim.Kind != VideoEditIntentKind.Trim || trim.Changes != new VideoClipChanges(EndSeconds: seconds))
                throw new InvalidOperationException($"Expected only the first {seconds}s for {words}, got {trim}.");
        }
        Equal(new VideoClipChanges(Mute: true, EndSeconds: 2),
            VideoEditPlanner.Plan("这版剪成只保留前两秒就好，并静音", ready).Changes!);
        Equal(new VideoClipChanges(Mute: true, EndSeconds: 3),
            VideoEditPlanner.Plan("Keep the first 3 seconds please and mute", ready).Changes!);
        Equal(new VideoClipChanges(Mute: true, EndSeconds: 2),
            VideoEditPlanner.Plan("Please keep only the first 2 seconds and mute", ready).Changes!);
        foreach (var scene in new[]
        {
            "Keep only the first 3 seconds of rain, then show the sun",
            "Keep only the first 2 seconds of the original voice",
            "The director says “keep only the first 2 seconds”."
        })
            Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan(scene, ready).Kind);
        var visual = VideoEditPlanner.Plan("这版把白天改成晚上", ready);
        Equal(VideoEditIntentKind.Regenerate, visual.Kind);
        Equal("这版把白天改成晚上", visual.RegenerationPrompt!);
        Equal(new VideoClipChanges(ReplacementAudioPath: @"D:\audio.wav"),
            VideoEditPlanner.Plan("这版替换全部原声", ready).Changes!);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("女孩问‘保留前三秒吗？’，随后向右走", ready).Kind);
        Equal(VideoEditIntentKind.Mute, VideoEditPlanner.Plan("这版不要声音", ready).Kind);
        Equal(VideoEditIntentKind.Mute, VideoEditPlanner.Plan("这版改成静音", ready).Kind);
        Equal(VideoEditIntentKind.Stabilize, VideoEditPlanner.Plan("镜头也不要晃", ready).Kind);
        Equal(new VideoClipChanges(Mute: true, StartSeconds: 1, EndSeconds: 3),
            VideoEditPlanner.Plan("Mute and trim from 1 to 3 seconds", ready).Changes!);
        Equal(new VideoClipChanges(ReplacementAudioPath: @"D:\audio.wav"),
            VideoEditPlanner.Plan("Replace all audio", ready).Changes!);
        var next = VideoEditPlanner.Plan("从这里接着拍，小船靠岸", ready);
        Equal(VideoEditIntentKind.Continue, next.Kind);
        Equal(2.5, next.ContinuationSeconds!.Value);
        Equal("小船靠岸", next.RegenerationPrompt!);
        Equal("女孩问他回家吗", VideoEditPlanner.Plan("从这里接着拍，女孩问他回家吗", ready).RegenerationPrompt!);
    }

    private static void CheckAuthoredDirections(VideoEditContext ready)
    {
        foreach (var words in new[]
        {
            "这版把白天改成晚上，路人问“走吗？”",
            "这版把“白天”改成「晚上」，墙上写着『从这里接着拍』。",
            "This clip, change the background to \"dusk\" and show \"Mute this clip?\"",
            "这版把画面改成傍晚，再让女孩慢一点走过街角，路人说“再静音”",
            "这版把画面改成傍晚，不要改变服装",
            "这版把白天改成晚上，别改服装"
        })
        {
            var revision = VideoEditPlanner.Plan(words, ready);
            Equal(VideoEditIntentKind.Regenerate, revision.Kind);
            Equal(words, revision.RegenerationPrompt!);
        }
        foreach (var (lead, at, scene) in new[]
        {
            ("从这里接着拍，", 2.5, "路人问“走吗？”，同伴回答「好！」"),
            ("请把这版从第2秒接着拍，", 2d, "墙上写着“保留前三秒”，路人问「静音吗？」"),
            ("剪辑从0秒到3秒，从那里接着拍，", 3d, "牌子上写着“重拍第2镜”。"),
            ("This clip, continue from here, ", 2.5, "She asks \"Leave?\" and he says \"Don't mute it.\"")
        })
        {
            var next = VideoEditPlanner.Plan(lead + scene, ready);
            Equal(VideoEditIntentKind.Continue, next.Kind);
            Equal(at, next.ContinuationSeconds!.Value);
            Equal(at, next.PreserveBeforeSeconds!.Value);
            Equal(scene, next.RegenerationPrompt!);
        }
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("女孩轻声问：“从这里接着拍好吗？”", ready).Kind);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("A sign says \"Change the background and mute this clip.\"", ready).Kind);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("路人举着牌子，上面写着“保留前两秒”。", ready).Kind);
        Equal(new VideoClipChanges(Mute: true, StartSeconds: 1, EndSeconds: 3),
            VideoEditPlanner.Plan("剪辑从1秒到3秒并静音", ready).Changes!);
    }

    private static void CheckContinuationBoundary(VideoEditContext ready)
    {
        foreach (var request in new[]
        {
            "这版只保留前3秒，从2秒接着拍，小船靠岸",
            "这版剪辑从0秒到3秒，从2秒接着拍，小船靠岸",
            "这版仅留下前两秒，从3秒接着拍，小船靠岸",
            "这版保留前2.5秒，从2秒继续拍，小船靠岸",
            "这版保留前2.5秒，从第3.5秒开始接着拍，小船靠岸",
            "这版保留前三秒，之后从2秒接着拍，小船靠岸",
            "这版只保留前3秒，从第2秒开始接着拍，小船靠岸",
            "这版剪辑从1秒到3秒，从3秒接着拍，小船靠岸",
            "这版保留前三秒，从第4秒开始接着拍好吗？"
        })
        {
            var edit = VideoEditPlanner.Plan(request, ready);
            if (edit is not { Kind: VideoEditIntentKind.Ambiguous, Changes: null, ContinuationSeconds: null,
                PreserveBeforeSeconds: null, RegenerationPrompt: null })
                throw new InvalidOperationException($"Expected review before choosing a frame for {request}, got {edit}.");
        }
        foreach (var (lead, boundary) in new[]
        {
            ("这版保留前三秒，从第4秒开始接着拍", 3d),
            ("这版留下前三秒，从第四秒起继续拍", 3d),
            ("这版只保留前三秒，从第4秒开始接着拍", 3d),
            ("这版剪辑从0秒到3秒，从第4秒开始接着拍", 3d),
            ("这版只保留前三秒，从3秒接着拍", 3d),
            ("这版只保留前三秒，从第3秒接着拍", 3d),
            ("这版剪辑从0秒到3秒，从3秒接着拍", 3d),
            ("这版保留前2.5秒，从2.5秒接拍", 2.5),
            ("这版保留前2.5秒，从第2.5秒开始接着拍", 2.5),
            ("这版保留前三秒，从那里接着拍", 3d),
            ("这版保留前三秒，从这里接着拍", 3d),
            ("从第2秒接着拍", 2d),
            ("从第2秒开始接着拍", 2d),
            ("从这里接着拍", 2.5)
        })
        {
            const string scene = "小船靠岸，路人问“从2秒接着拍吗？”";
            var edit = VideoEditPlanner.Plan(lead + "，" + scene, ready);
            if (edit.Kind != VideoEditIntentKind.Continue || edit.ContinuationSeconds != boundary ||
                edit.PreserveBeforeSeconds != boundary || edit.RegenerationPrompt != scene || edit.FromEnd)
                throw new InvalidOperationException($"Expected a continuation at {boundary}s for {lead}, got {edit}.");
        }
    }

    private static void CheckOrdinalEnd(VideoEditContext ready)
    {
        var shortClip = ready with { DurationSeconds = 2, PositionSeconds = .5 };
        foreach (var keep in new[] { "这版保留前一秒", "这版只保留前一秒", "这版剪辑从0秒到1秒" })
        {
            var conflict = VideoEditPlanner.Plan(keep + "，从第2秒后接着拍，小船靠岸", shortClip);
            if (conflict is not { Kind: VideoEditIntentKind.Ambiguous, ContinuationSeconds: null,
                PreserveBeforeSeconds: null, RegenerationPrompt: null })
                throw new InvalidOperationException($"Expected review for a conflicting end after {keep}, got {conflict}.");
            foreach (var at in new[] { "第1秒后", "1秒后", "第2秒开始", "第2秒起" })
            {
                var plan = VideoEditPlanner.Plan($"{keep}，从{at}接着拍，小船靠岸", shortClip);
                if (plan is not { Kind: VideoEditIntentKind.Continue, ContinuationSeconds: 1,
                    PreserveBeforeSeconds: 1, RegenerationPrompt: "小船靠岸" })
                    throw new InvalidOperationException($"Expected 1 s for {keep} / {at}, got {plan}.");
            }
        }
        // Both candidate times are in bounds on the longer clip.
        foreach (var keep in new[] { "这版保留前三秒", "这版只保留前3秒", "这版剪辑从0秒到3秒" })
        {
            Equal(VideoEditIntentKind.Ambiguous, VideoEditPlanner.Plan(keep + "，从第4秒后接着拍，小船靠岸", ready).Kind);
            var next = VideoEditPlanner.Plan(keep + "，从第3秒后接着拍，小船靠岸", ready);
            Equal(VideoEditIntentKind.Continue, next.Kind);
            Equal(3d, next.ContinuationSeconds!.Value);
            Equal(3d, next.PreserveBeforeSeconds!.Value);
        }
        Equal(VideoEditIntentKind.Ambiguous, VideoEditPlanner.Plan("这版保留前三秒，从第4秒后让船靠岸", ready).Kind);
        var extend = VideoEditPlanner.Plan("这版保留前三秒，从第3秒后让船靠岸", ready);
        Equal(VideoEditIntentKind.Extend, extend.Kind);
        Equal(3d, extend.ContinuationSeconds!.Value);
        Equal(3d, extend.PreserveBeforeSeconds!.Value);
        Equal("让船靠岸", extend.RegenerationPrompt!);
        Equal(VideoEditIntentKind.Ambiguous, VideoEditPlanner.Plan("这版从第3秒后接着拍，小船靠岸", ready).Kind);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan("从第3秒后接着拍，小船靠岸", ready).Kind);
        const string scene = "后门的牌子上写着“从第4秒后接着拍”";
        Equal(scene, VideoEditPlanner.Plan("这版保留前三秒，从第4秒开始接着拍，" + scene, ready).RegenerationPrompt!);
        Equal(VideoEditIntentKind.None, VideoEditPlanner.Plan(scene, ready).Kind);
    }

    private static void Equal<T>(T expected, T actual) where T : notnull
    {
        if (!EqualityComparer<T>.Default.Equals(expected, actual))
            throw new InvalidOperationException($"Expected {expected}, got {actual}.");
    }
}
