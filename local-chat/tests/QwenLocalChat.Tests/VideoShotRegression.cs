using QwenLocalChat.Core;

internal static class VideoShotRegression
{
    public static void ReviewSourceIdentity()
    {
        const string prompt = "镜头固定，按 <Picture 1> 的颜色，只有水声。";
        var before = VideoPromptMentions.ForMedia(new(VideoConditioningMode.SingleReferenceImage,
            ReferenceImagePaths: [@"C:\a\boat.png", @"D:\b\boat.png"]));
        var tags = new Dictionary<string, string>();
        VideoShotRequirements.RememberSources(tags, prompt, before);
        var final = VideoPromptComposer.ForSubmission(VideoPromptComposer.Compose(prompt), 5, VideoConditioningMode.SingleReferenceImage);
        var shot = VideoPromptComposer.Inspect(final);
        Require(shot.Prompt == final && shot.Sound == "只有水声" && shot.Music == "N/A", "review must report the submitted sound");
        Require(shot.FindConflict(before, tags) is null, "unchanged explicit source was rejected");
        Require(shot.FindConflict([], tags) is { Current: null }, "removed file must be reported as missing");
        var after = VideoPromptMentions.ForMedia(new(VideoConditioningMode.SingleReferenceImage,
            ReferenceImagePaths: [@"D:\b\boat.png"]));
        // Clearing the full body keeps the slots for editing. Restoring the slots
        // must not silently approve a replacement for a still-referenced file.
        var retained = VideoShotRequirements.BindingText(prompt, "岸边", "");
        Require(VideoPromptComposer.Compose(prompt, "岸边", assembledOverride: "") == "",
            "the retained reference must not become an implicit prompt");
        VideoShotRequirements.RememberSources(tags, retained, after);
        Require(shot.FindConflict(after, tags) != null, "cleared full prompt silently rebound a retained slot");
        VideoShotRequirements.RememberSources(tags, prompt, after);
        Require(shot.FindConflict(after, tags) is { Original: @"C:\a\boat.png", Current: @"D:\b\boat.png" },
            "same filename in another location cannot silently replace the chosen image");
        VideoShotRequirements.RememberSources(tags, prompt, after, confirmChanges:true);
        Require(shot.FindConflict(after,tags) is null, "explicit use of the new file was ignored");
        VideoShotRequirements.RememberSources(tags, "", after);
        Require(tags.Count == 0, "deleting a reference should release its binding");

        VideoShotRequirements.RememberSources(tags, prompt, before);
        VideoShotRequirements.RememberSources(tags, VideoShotRequirements.BindingText("", "海面", ""), after);
        Require(tags.Count == 0, "removing the last tag from the slots kept a stale binding");
        Require(VideoShotRequirements.BindingText(prompt, "岸边", "独立正文") == "独立正文",
            "a populated full edit must own its own references");
        SameNameReferences();
    }

    private static void SameNameReferences()
    {
        const string draft = "甲说：“保留原声。” 参照 <Picture 1>、<Video 1>，声音用 <Audio 1> 和 <Audio 3>。";
        var media = new VideoMediaInputs(VideoConditioningMode.SingleReferenceImage,
            ReferenceImagePaths: [@"C:\left\same.png", @"C:\right\same.png"],
            ReferenceVideoPaths: [@"C:\left\same.mp4", @"C:\right\same.mp4"],
            ReferenceAudioPaths: [@"C:\left\same.wav", @"C:\right\same.wav"]);
        var tracks = new HashSet<string> { @"C:\left\same.mp4", @"C:\right\same.mp4" };
        var initial = VideoPromptMentions.ForMedia(media, tracks);
        var sources = new Dictionary<string, string>();
        VideoShotRequirements.RememberSources(sources, draft, initial);
        var shot = VideoPromptComposer.Inspect(draft);
        const string input = "保留“海边”，声音用 @音。";
        var start = input.IndexOf('@');
        var selected = initial.Single(m => m.Tag == "<Audio 3>");
        Require(VideoPromptMentions.Insert(input, start, start + 2, selected.Tag, out _) == "保留“海边”，声音用 <Audio 3> 。",
            "A directory hint must not enter the prompt or move text outside the query.");
        foreach (var (tag, path) in new[] {
            ("<Picture 1>", @"C:\left\same.png"), ("<Video 1>", @"C:\left\same.mp4"),
            ("<Audio 1>", @"C:\left\same.mp4"), ("<Audio 3>", @"C:\left\same.wav") })
        {
            var item = initial.Single(m => m.Tag == tag);
            Require(item.Display.Contains("left") && !item.Display.Contains("right") && sources[tag] == path,
                $"The {tag} menu must identify the chosen folder and bind the full path.");
        }
        var reversed = VideoPromptMentions.ForMedia(media with {
            ReferenceImagePaths = [@"C:\right\same.png", @"C:\left\same.png"],
            ReferenceVideoPaths = [@"C:\right\same.mp4", @"C:\left\same.mp4"],
            ReferenceAudioPaths = [@"C:\right\same.wav", @"C:\left\same.wav"] }, tracks);
        VideoShotRequirements.RememberSources(sources, draft, reversed);
        Require(shot.FindConflict(reversed, sources) is { Original: @"C:\left\same.png", Current: @"C:\right\same.png" }
            && shot.FindConflict(initial, sources) is null, "Reordering and undo must not silently adopt a new source.");
        Require(reversed.Single(m => m.Tag == "<Audio 3>").Display.Contains("right")
            && sources["<Audio 3>"] == @"C:\left\same.wav", "Menu order and confirmed audio are independent.");
        var oneTrack = VideoPromptMentions.ForMedia(media, new HashSet<string> { @"C:\right\same.mp4" });
        Require(oneTrack.Single(m => m.IsSoundtrack) is { Tag: "<Audio 1>" } track && track.Display.Contains("right")
            && oneTrack.Single(m => m.Tag == "<Audio 2>").SourcePath == @"C:\left\same.wav",
            "The only soundtrack must still identify which same-named video it belongs to.");
        var alone = VideoPromptMentions.ForMedia(new(VideoConditioningMode.SingleReferenceImage,
            ReferenceImagePaths: [@"C:\right\same.png"])).Single();
        Require(alone.FileName == "same.png" && !alone.Display.Contains("right"), "Keep a unique name compact.");
    }

    public static void ExternalAudio()
    {
        var mixed = new VideoMediaInputs(VideoConditioningMode.SingleReferenceImage,
            ReferenceVideoPaths: ["boat.mp4"], ReferenceAudioPaths: ["studio.wav"]);
        var tags = VideoPromptMentions.ForMedia(mixed, new HashSet<string> { "boat.mp4" });
        Require(tags.Single(t => t.FileName == "studio.wav").Tag == "<Audio 2>", "the video's decodable soundtrack is audio 1");
        Require(tags.Single(t => t.IsSoundtrack).Tag == "<Audio 1>", "original soundtrack must remain addressable");
        var external = tags.Single(t => t.FileName == "studio.wav");
        var template = VideoPromptTemplates.Audios([external.Index]);
        Require(template.Contains("<Audio 2>") && !template.Contains("<Audio 1>"), "audio template selected the wrong source");
        var silent = VideoPromptMentions.ForMedia(mixed, new HashSet<string>());
        Require(silent.Single(t => t.Kind == "Audio").Tag == "<Audio 1>", "a video without audio must not shift standalone audio");
        Require(!VideoPromptMentions.ForMedia(mixed, audioKnown:false).Any(t => t.Kind == "Audio"), "unknown soundtrack must not be guessed");
        var only = VideoPromptMentions.ForMedia(mixed with { ReferenceVideoPaths = [] });
        Require(only.Single().Tag == "<Audio 1>", "standalone audio lost");
        var frames = mixed with { Mode = VideoConditioningMode.FirstLastFrame, FirstFramePath = "begin.png", LastFramePath = "end.png" };
        var selected = VideoPromptMentions.ForMedia(frames, new HashSet<string> { "boat.mp4" });
        Require(selected.Count == 2 && selected[1].FileName == "end.png" && selected[0].FileName == "begin.png", "inactive references leaked");
        Require(frames.ActiveInputs().ResolvedReferenceAudios().Count == 0 && frames.ResolvedReferenceAudios().Count == 1,
            "queue only active selections, keep inactive draft");
    }

    public static void CurrentMedia()
    {
        var tags = VideoPromptMentions.Candidates(VideoConditioningMode.FirstLastFrame,
            ["begin.png", "end.png"], ["old.mp4"], ["old.wav"]);
        Require(tags.Count == 2 && tags[0].FileName == "begin.png" && tags[1].FileName == "end.png", "keyframes leaked old reference media");
        Require(VideoPromptMentions.Candidates(VideoConditioningMode.FirstLastFrame, 0, 0, 0).Count == 0, "no placeholder before selection");
        var solo = VideoPromptMentions.Candidates(VideoConditioningMode.SingleReferenceImage, [], [], ["studio.wav"]);
        Require(solo.Count == 1 && solo[0].Tag == "<Audio 1>", "a sound alone must not invent a picture");
        var tail = VideoPromptMentions.Candidates(VideoConditioningMode.FirstLastFrame, ["", "end.png"], [], []);
        Require(tail.Count == 1 && tail[0].Tag == "<Picture 2>", "missing opening must not renumber the ending");
    }

    public static void CameraSubject()
    {
        foreach (var (text, forbidden) in new[]
        {
            ("镜头固定，不要推进。", "pushes in"),
            ("固定机位，树叶轻轻晃动。", "shakes"),
            ("太阳缓缓升起，镜头固定。", "pedestals"),
            ("镜头保持不动。男主说：“不要拉远。”", "pulls out"),
            ("镜头固定，火车跟随前面的车辆向前驶去。", "tracks"),
            ("镜头先推近再拉远。", "The camera pulls out."),
            ("Locked camera, do not zoom in.", "zooms in"),
            ("正面固定机位，幕布慢慢降下。", "pedestals"),
            ("导演说：“镜头快速推进！”", "pushes in"),
            ("镜头不动，汽车快速推进到路口。", "pushes in"),
            ("人物站在静止的火车前，镜头快速推进。", "holds a static shot"),
            ("镜头保持固定，树叶快速晃动。", "at fast speed"),
            ("他缓慢抬头，镜头快速推进。", "at slow speed"),
            ("镜头固定时树叶轻轻晃动。", "shakes"),
            ("镜头里太阳慢慢升起。", "pedestals up"),
            ("镜头对准一棵轻轻晃动的树。", "shakes"),
            ("镜头从窗外拍摄缓缓降下的幕布。", "pedestals down"),
            ("镜头不要跟随树影晃动。", "tracks"),
            ("人物用力把小船推进河里。", "pushes in"),
            ("镜头保持静止，纸船缓缓靠岸。", "at slow speed"),
            ("镜头先向左摇，再缓慢拉远。", "The camera pans left.")
        })
        foreach (var template in new string?[] { null, VideoPromptTemplates.FirstFrameLock(1) })
        {
            var plan = VideoPromptComposer.Compose(text, template, durationSeconds: 5, conditioningMode: VideoConditioningMode.FirstFrame);
            Require(!plan.Contains(forbidden, StringComparison.OrdinalIgnoreCase), text + " -> " + plan);
        }
        foreach (var (text, wanted) in new[]
        {
            ("镜头快速推进。", "The camera pushes in at fast speed."),
            ("固定机位，桌上放着一个陶杯。", "The camera holds a static shot."),
            ("镜头从面部特写缓慢向后拉远。", "The camera pulls out at slow speed from a close-up of the face."),
            ("镜头轻微晃动。", "The camera shakes slightly."),
            ("镜头缓慢升起。", "The camera pedestals up at slow speed."),
            ("镜头快速跟随缓慢行驶的车。", "The camera tracks the subject at fast speed."),
            ("树影慢慢晃动，镜头快速推进。", "The camera pushes in at fast speed.")
        })
            Require(VideoPromptComposer.Compose(text).Contains(wanted), text + " lost requested camera direction");
    }

    public static void PreviewConflicts()
    {
        static bool Conflict(string text) => VideoPromptComposer.Inspect(VideoPromptComposer.Compose(text)).HasCameraConflict;
        Require(Conflict("纸船向右。镜头固定，镜头快速推进。"), "fixed plus push must be visible");
        var old = VideoPromptComposer.Compose("纸船向右，镜头缓慢推进。");
        var updated = VideoPromptComposer.Compose("全程固定机位，不要推进。", old);
        Require(VideoPromptComposer.Inspect(updated).HasCameraConflict, "existing push in template vs new lock");
        Require(VideoPromptComposer.Inspect("integrated_multimodal_description:\n[Shot 1] The camera pushes in at slow speed.\n固定机位。").HasCameraConflict,
            "hand-edited template motion vs lock");
        foreach (var normal in new[]
        {
            "固定机位，纸船缓缓漂向右侧，不要推进。", "镜头先固定，随后镜头快速推进。",
            "镜头固定，演员说：“镜头推进。”", "固定机位，太阳缓缓升起。",
            "固定镜头，镜头对着正在晃动的树叶。", "固定机位，面部特写。", "镜头不要固定，镜头快速推进。",
            "镜头固定，镜头里的纸船在轻轻晃动。", "镜头缓慢推进，只有水声。", "前两秒固定机位，最后三秒镜头向后拉远。"
        })
            Require(!Conflict(normal), "false camera alarm: " + normal);
    }

    public static void StyleSound()
    {
        // The WinUI template editor serializes empty fields as "声音:" and "配乐:".
        // Empty placeholders must not suppress a restriction in the action field.
        var slots = new VideoPromptExtras("水彩风格，纸船向右，镜头固定，只有水声。", "", "", "");
        var template = VideoPromptTemplates.FirstLastFrame(1, 2);
        var serialized = VideoPromptComposer.WriteExtras(slots);
        var selected = VideoPromptComposer.Compose(serialized, template, durationSeconds: 8,
            conditioningMode: VideoConditioningMode.FirstLastFrame);
        Require(VideoPromptComposer.Inspect(selected).Sound == "只有水声" && !selected.Contains("fabric movement"),
            "empty template slot displaced the authored water sound");
        Require(!selected.Contains("The person", StringComparison.OrdinalIgnoreCase) &&
                !selected.Contains("live-action", StringComparison.OrdinalIgnoreCase),
            "a boat in a keyframe template should not introduce a person or live action");
        Require(!VideoPromptTemplates.FirstFrameLock(1).Contains("The camera then begins"),
            "an opening image alone is not a camera movement");
        var explicitSound = VideoPromptComposer.WriteExtras(slots with {Sound = "雨滴落在木板上", Music = "短笛"});
        var explicitPlan = VideoPromptComposer.Inspect(VideoPromptComposer.Compose(explicitSound, template));
        Require(explicitPlan.Sound == "雨滴落在木板上" && explicitPlan.Music == "短笛",
            "explicitly selected sound fields must still win");
        var noSound = VideoPromptComposer.WriteExtras(slots with {Action = "纸船靠岸。全片静音。"});
        var muted = VideoPromptComposer.Inspect(VideoPromptComposer.Compose(noSound, template));
        Require(muted.Sound == "全片静音" && muted.Music == "N/A", "mute lost on template insertion");
        foreach (var mode in new[] {VideoConditioningMode.Text, VideoConditioningMode.FirstFrame,
            VideoConditioningMode.LastFrame, VideoConditioningMode.FirstLastFrame, VideoConditioningMode.SingleReferenceImage})
        {
            var plan=VideoPromptComposer.Compose("水彩动画，橙色纸船向右漂，镜头固定，全片静音。", conditioningMode: mode);
            Require(!plan.Contains("live-action") && plan.Contains("水彩动画"), "conflicting visual styles " + mode);
            Require(plan.Contains("overall_soundscape: 全片静音") && !plan.Contains("ambient sound") &&
                !plan.Contains("fabric movement") && plan.Contains("non_diegetic_music: N/A"), "mute request " + mode);
        }
        var water=VideoPromptComposer.Compose("蓝色水面上的橙色纸船向右漂动，镜头固定，只有轻微水声。", VideoPromptTemplates.FirstFrameLock(1));
        Require(water.Contains("overall_soundscape: 只有轻微水声"), "only water should replace template room tone");
        var live=VideoPromptComposer.Compose("真人实拍，一位室内演员整理衣领，无配乐。\n声音：保留衣料声");
        Require(live.Contains("overall_soundscape: 保留衣料声") && live.Contains("live-action"), "keep user-requested sound");
        var voice=VideoPromptComposer.Compose("小孩说：“全片静音。”");
        Require(!voice.Contains("overall_soundscape: 全片静音"), "dialogue isn't a mute command");
        var prefs = VideoPromptTemplatePhrases.OfficialDefaults with { StyleLine="My custom gouache.", Soundscape="Quiet sea." };
        var custom=VideoPromptComposer.Compose("一只纸船。", phrases:prefs);
        Require(custom.Contains("My custom gouache.") && custom.Contains("Quiet sea."), "custom preferences lost");
    }

    private static void Require(bool value, string reason)
    {
        if (!value) throw new InvalidOperationException(reason);
    }

    public static void FrameTiming()
    {
        const string cue = "The splash aligns with the 2.00-second mark of the target video.";
        foreach (var template in new string?[] { null, VideoPromptTemplates.FirstLastFrame(1, 2) })
        {
            var first = VideoPromptComposer.Compose(cue, template, durationSeconds: 5,
                conditioningMode: VideoConditioningMode.FirstLastFrame);
            var submitted = VideoPromptComposer.Compose("", first, durationSeconds: 8,
                conditioningMode: VideoConditioningMode.FirstLastFrame);
            Require(submitted.Contains("Picture 1 (from Shot 1) aligns with the 0.00-second mark"),
                "retiming must preserve the opening at zero: " + submitted.Split('\n')[0]);
            Require(submitted.Contains("Picture 2 (from Shot 1) aligns with the 8.00-second mark"), "end must follow the selected duration");
            Require(submitted.Contains(cue), "body cue at two seconds must not move to the ending");
            Require(submitted == VideoPromptComposer.Compose("", submitted, durationSeconds: 8,
                conditioningMode: VideoConditioningMode.FirstLastFrame), "a second submission changed the plan");
        }
        var end = VideoPromptComposer.Compose("", VideoPromptTemplates.LastFrameLock(1), durationSeconds: 15);
        Require(end.Contains("<Picture 1> (from [Shot 1]) aligns with the 15.00-second mark"), "last-only picture must land at 15s");
    }
}
