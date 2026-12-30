using QwenLocalChat.Core;

internal static class ReuseSameTakeTests
{
    public static void Run()
    {
        var folder = Path.Combine(Path.GetTempPath(), "video-reuse-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(folder);
        try
        {
            var first = Path.Combine(folder, "first.png");
            var second = Path.Combine(folder, "second.png");
            var pixel = Convert.FromBase64String("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=");
            File.WriteAllBytes(first, pixel);
            File.WriteAllBytes(second, pixel);
            var media = new VideoMediaInputs(VideoConditioningMode.SingleReferenceImage, ReferenceImagePaths: [first, second]);
            if (media.Validate(VideoMediaCapabilities.MiniMaxH3Local8Gb).Count != 0)
                throw new InvalidOperationException("Reference image fixture is invalid.");
            var hashes = VideoVersionFiles.InputsAsync(media).GetAwaiter().GetResult();
            var workspace = new VideoSessionWorkspace();
            var session = workspace.EnsureBootstrap();
            var editor = new VideoDraftText("两人走过拱桥", "桥上相遇", "外景", new("两人走过拱桥"),
                "<Picture 1> 从左边入画，<Picture 2> 从右边入画",
                new Dictionary<string, string> { ["<Picture 1>"] = first, ["<Picture 2>"] = second });
            var job = new VideoQueuedJob(session.Id, editor.AssembledOverride!, new() { Seed = 11, RandomSeed = false }, media)
            {
                Origin = new(editor, null, "h3", null, hashes)
            };
            var a = session.RecordOutput(job, "a", "a.mp4", "digest-a");
            var b = session.RecordOutput(job with { Settings = job.Settings with { Seed = 22 } }, "b", "b.mp4", "digest-b");
            if (!session.SelectVersion(a.Id) || !session.ReuseVersion(a.Id))
                throw new InvalidOperationException("Could not reuse the earlier take.");

            // The same set of files in a different order changes the meaning of Picture 1.
            session.ReferenceImagePaths = [second, first];
            session.ReferenceImagePath = second;
            if (!session.ReuseVersion(a.Id) || !session.ReferenceImagePaths.SequenceEqual([first, second])
                || !session.RestoreDraft() || !session.ReferenceImagePaths.SequenceEqual([second, first])
                || !session.RestoreDraft())
                throw new InvalidOperationException("Reordered references were mistaken for an unchanged draft.");

            session.AssembledOverride = "手改整稿，镜头固定";
            if (!session.ReuseVersion(a.Id) || session.AssembledOverride != editor.AssembledOverride
                || !session.RestoreDraft() || session.AssembledOverride != "手改整稿，镜头固定" || !session.RestoreDraft())
                throw new InvalidOperationException("Reusing the same take discarded the manual full-prompt edit.");
            session.JobOverrides = session.JobOverrides! with { Seed = 47 };
            if (!session.ReuseVersion(a.Id) || session.JobOverrides?.Seed != 11
                || !session.RestoreDraft() || session.JobOverrides?.Seed != 47 || !session.RestoreDraft())
                throw new InvalidOperationException("Reusing the same take discarded the changed parameters.");

            if (!session.SelectVersion(b.Id) || !session.ReuseVersion(b.Id) || session.JobOverrides?.Seed != 22
                || !session.RestoreDraft() || session.DraftSourceId != a.Id || session.JobOverrides?.Seed != 11)
                throw new InvalidOperationException("Switching takes with identical media mixed their source or seed.");

            session.DraftPrompt = "独立未发稿";
            session.ExtraAction = "另一个动作";
            session.AssembledOverride = "未发的完整指令";
            session.JobOverrides = session.JobOverrides! with { Seed = 73 };
            if (!session.ReuseVersion(b.Id)) throw new InvalidOperationException("Could not restore take B.");
            // These are the defaults written back by the editor after rendering an older take.
            session.JobOverrides = session.JobOverrides! with { QualityMode = VideoQuality.Manual, AutomaticDuration = false };
            var store = new VideoSessionStore(Path.Combine(folder, "video-sessions.json"));
            store.Save(workspace);
            var reopened = new VideoSessionWorkspace();
            if (!store.LoadInto(reopened).Restored || !reopened.Active.ReuseVersion(b.Id))
                throw new InvalidOperationException("Could not repeat reuse after reopening.");
            var restored = reopened.Active;
            if (!restored.RestoreDraft() || restored.DraftPrompt != "独立未发稿" || restored.ExtraAction != "另一个动作"
                || restored.AssembledOverride != "未发的完整指令" || restored.JobOverrides?.Seed != 73
                || restored.DraftSourceId != a.Id || restored.SelectedVersionId != b.Id)
                throw new InvalidOperationException("Reusing the unchanged reference take twice replaced the independent draft.");
            if (!restored.RestoreDraft() || restored.DraftSourceId != b.Id || restored.JobOverrides?.Seed != 22
                || !restored.ReferenceImagePaths.SequenceEqual([first, second])
                || restored.PromptTagSources?.GetValueOrDefault("<Picture 2>") != second)
                throw new InvalidOperationException("The reused take did not survive the return swap.");

            if (!restored.ReuseVersion(b.Id, null, out var unchanged) || !unchanged)
                throw new InvalidOperationException("An unchanged take should allow the editor to return early.");
            restored.PromptTagSources!["<Picture 1>"] = second;
            if (!restored.ReuseVersion(b.Id, null, out unchanged) || unchanged
                || !restored.RestoreDraft() || restored.PromptTagSources?["<Picture 1>"] != second || !restored.RestoreDraft())
                throw new InvalidOperationException("A changed tag binding was discarded.");
            restored.FirstFramePath = "hidden.png";
            if (!restored.ReuseVersion(b.Id, null, out unchanged) || unchanged || restored.FirstFramePath != null
                || !restored.RestoreDraft() || restored.FirstFramePath != "hidden.png" || !restored.RestoreDraft())
                throw new InvalidOperationException("A hidden frame should remain in the previous draft only.");
            restored.JobOverrides = restored.JobOverrides! with { AutomaticDuration = true };
            if (!restored.ReuseVersion(b.Id, null, out unchanged) || unchanged
                || !restored.RestoreDraft() || restored.JobOverrides?.AutomaticDuration != true || !restored.RestoreDraft())
                throw new InvalidOperationException("An explicit automatic duration change was discarded.");
            if (!restored.ReuseVersion(b.Id, "把左边改成桥下", out unchanged) || unchanged
                || restored.AssembledOverride != "<Picture 1> 从桥下入画，<Picture 2> 从右边入画"
                || restored.DraftPrompt != "两人走过拱桥" || !restored.RestoreDraft()
                || restored.AssembledOverride != editor.AssembledOverride)
                throw new InvalidOperationException("A template revision must update only the full prompt and allow undo.");
            CheckPlainTake();
            CheckLegacyPlainTake();
            CheckRecoveredFrame(first, second);
            CheckTemplateRedisplay();
            CheckClearedTemplateUndo();
        }
        finally { Directory.Delete(folder, recursive: true); }
    }

    private static void CheckClearedTemplateUndo()
    {
        var session = VideoSession.Create();
        var extras = new VideoPromptExtras("小船靠岸");
        var editor = new VideoDraftText(VideoPromptComposer.WriteExtras(extras), "岸边", "夜景", extras);
        var job = new VideoQueuedJob(session.Id, "小船靠岸", new() { RandomSeed = false }, VideoMediaInputs.TextOnly)
            { Origin = new(editor, null, "h3", null, new Dictionary<string, string>()) };
        var take = session.RecordOutput(job, "a", "a.mp4", "digest-a");
        if (!session.ReuseVersion(take.Id))
            throw new InvalidOperationException("Template take unavailable.");
        session.AssembledOverride = "";
        if (!session.ReuseVersion(take.Id, null, out var unchanged) || unchanged || session.AssembledOverride != null
            || !session.RestoreDraft() || session.AssembledOverride != "" || session.ExtraAction != extras.Action)
            throw new InvalidOperationException("Reusing a take lost the explicitly cleared draft.");
    }

    private static void CheckTemplateRedisplay()
    {
        var defaults = VideoPromptTemplatePhrases.OfficialDefaults;
        var custom = defaults with { ExtraDescriptionPrefix = "画面" };
        foreach (var (title, phrases) in new[] { ("已套模板", defaults), ("Template applied", defaults),
                    (VideoDraftText.DefaultTemplateTitle, defaults), ("自定义", custom) })
        {
            var session = VideoSession.Create();
            session.DraftPrompt = "桥边独立稿";
            var slots = new VideoPromptExtras("小船停在岸边");
            var editor = new VideoDraftText(VideoPromptComposer.WriteExtras(slots), "桥边", title, slots);
            var job = new VideoQueuedJob(session.Id, "桥边的小船", new() { RandomSeed = false }, new(VideoConditioningMode.Text))
                { Origin = new(editor, null, "h3", null, new Dictionary<string, string>()) };
            var take = session.RecordOutput(job, "a", "a.mp4", "digest-a");
            if (!session.ReuseVersion(take.Id)) throw new InvalidOperationException("Template take unavailable.");
            session.DraftTemplateTitle = title == "自定义" ? title : "__local_ai_default_applied_template__";
            session.DraftPrompt = VideoPromptComposer.WriteExtras(slots, phrases);
            if (!session.ReuseVersion(take.Id, null, out var unchanged, phrases) || !unchanged
                || session.PreviousDraft?.Editor.Text != "桥边独立稿")
                throw new InvalidOperationException("Redisplaying a template displaced the independent draft: " + title);
            session.ExtraAction = "有意改成船离岸";
            session.DraftPrompt = VideoPromptComposer.WriteExtras(new(session.ExtraAction), phrases);
            if (!session.ReuseVersion(take.Id, null, out unchanged, phrases) || unchanged
                || !session.RestoreDraft() || session.ExtraAction != "有意改成船离岸")
                throw new InvalidOperationException("A real slot edit was mistaken for a label change.");
        }
    }

    private static void CheckLegacyPlainTake()
    {
        // Old clients copied the prompt into a hidden action when opening plain drafts.
        // Re-entering the same prompt after an edit must not consume the undo slot.
        const string prompt = "小船靠岸";
        var problems = new List<string>();
        foreach (var legacy in new[] { new VideoPromptExtras(prompt), new VideoPromptExtras(prompt, "保留潮声") })
        {
            var session = VideoSession.Create();
            session.DraftPrompt = "桥边独立稿";
            var job = new VideoQueuedJob(session.Id, prompt, new() { RandomSeed = false }, VideoMediaInputs.TextOnly)
            {
                Origin = new(new(prompt, Extras: legacy), null, "h3", null, new Dictionary<string, string>())
            };
            var take = session.RecordOutput(job, "old-plain", "plain.mp4", "digest");
            if (!session.ReuseVersion(take.Id)) throw new InvalidOperationException("Legacy take unavailable.");
            session.ExtraAction = "";
            session.ExtraSound = "";
            var derived = legacy.Sound.Length == 0;
            if (!session.ReuseVersion(take.Id, null, out var unchanged) || unchanged != derived
                || derived && session.PreviousDraft?.Editor.Text != "桥边独立稿"
                || !derived && session.PreviousDraft?.Editor.Extras != new VideoPromptExtras())
                problems.Add(derived ? "lost prior draft" : "ignored independent edit");
            if (!session.ReuseVersion(take.Id, "把小船改成木筏", out unchanged) || unchanged
                || session.DraftPrompt != "木筏靠岸"
                || session.EditorText().Extras != (derived ? new VideoPromptExtras() : legacy))
                problems.Add(derived ? "stale action" : "lost independent fields");
        }
        var multiline = new VideoPromptExtras("甲\r乙");
        if (multiline.ForPlainEdit("甲\r乙", "甲\n乙", null) != multiline
            || multiline.ForPlainEdit("甲\n乙", "丙", null) != new VideoPromptExtras()
            || multiline.ForPlainEdit("甲\n乙", "", null) != new VideoPromptExtras()
            || multiline.ForPlainEdit("甲乙", "", null) != multiline)
            problems.Add("line breaks changed the ownership of plain fields");
        if (problems.Count > 0) throw new InvalidOperationException(string.Join(", ", problems));
    }

    private static void CheckPlainTake()
    {
        var session = VideoSession.Create();
        session.DraftPrompt = "未发的另一稿";
        var job = new VideoQueuedJob(session.Id, "小船靠岸", new() { RandomSeed = false }, VideoMediaInputs.TextOnly)
        {
            Origin = new(new("小船靠岸"), null, "h3", null, new Dictionary<string, string>())
        };
        var take = session.RecordOutput(job, "plain", "plain.mp4", "digest");
        if (!session.ReuseVersion(take.Id)) throw new InvalidOperationException("Plain take unavailable.");
        session.ExtraAction = "小船靠岸";
        session.PromptTagSources = [];
        if (!session.ReuseVersion(take.Id, null, out var unchanged) || !unchanged
            || session.PreviousDraft?.Editor.Text != "未发的另一稿")
            throw new InvalidOperationException("Empty tags and automatically populated slots displaced the prior draft.");
        if (!session.ReuseVersion(take.Id, "把小船改成木筏", out unchanged) || unchanged || session.DraftPrompt != "木筏靠岸"
            || session.AssembledOverride != null || !session.RestoreDraft() || session.DraftPrompt != "小船靠岸")
            throw new InvalidOperationException("A plain revision must edit the prompt and allow undo.");
    }

    private static void CheckRecoveredFrame(string frame, string other)
    {
        var session = VideoSession.Create();
        session.DraftPrompt = "另一份独立稿";
        var media = new VideoMediaInputs(VideoConditioningMode.FirstFrame, FirstFramePath: frame);
        const string prompt = "<Picture 1> 雨停了\n远处亮起灯";
        var job = new VideoQueuedJob(session.Id, prompt, new() { RandomSeed = false }, media)
        {
            Origin = new(new(prompt), null, "h3", null,
                VideoVersionFiles.InputsAsync(media).GetAwaiter().GetResult(), Recovered: true)
        };
        var take = session.RecordOutput(job, "recovered", "frame.mp4", "digest");
        if (!session.ReuseVersion(take.Id)) throw new InvalidOperationException("Recovered take unavailable.");
        session.PromptTagSources = new() { ["<Picture 1>"] = frame };
        if (!session.ReuseVersion(take.Id, null, out var unchanged) || !unchanged)
            throw new InvalidOperationException("An automatically populated first-frame tag displaced the previous draft.");
        session.ExtraAction = "<Picture 1> 雨停了\r远处亮起灯";
        if (!session.ReuseVersion(take.Id, null, out unchanged) || !unchanged
            || session.PreviousDraft?.Editor.Text != "另一份独立稿")
            throw new InvalidOperationException("Editor line endings displaced the previous draft.");
        session.PromptTagSources!["<Picture 1>"] = other;
        if (!session.ReuseVersion(take.Id, null, out unchanged) || unchanged
            || !session.RestoreDraft() || session.PromptTagSources?["<Picture 1>"] != other)
            throw new InvalidOperationException("A manually rebound recovered frame was mistaken for an automatic tag.");
    }
}
