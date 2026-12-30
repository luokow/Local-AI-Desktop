using QwenLocalChat.Core;

internal static class VideoDraftRoundtripTests
{
    public static void Run()
    {
        var folder = Path.Combine(Path.GetTempPath(), "video-draft-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(folder);
        try
        {
            var store = new VideoSessionStore(Path.Combine(folder, "video-sessions.json"));
            CheckSwap(store, null);
            CheckSwap(store, new() { Width = 640, AutomaticMedia = true, AutomaticDuration = false });
            CheckSwap(store, new() { AutomaticMedia = true });
            CheckSwap(store, new() { AutomaticDuration = false });
            CheckUnreadHistory(folder);
            CheckVideoHistoryBackup(folder);
            CheckReferenceLimits(folder);
            CheckReferenceBindings(store);
            CheckContinuationSlots(folder);
            CheckTransferredImages(folder);
            CheckClearedTemplate(folder);
        }
        finally { Directory.Delete(folder, recursive: true); }
    }

    private static void CheckClearedTemplate(string folder)
    {
        var store = new VideoSessionStore(Path.Combine(folder, "template-edit.json"));
        const string action = "小船向岸边漂去";
        const string template = "夜景，固定镜头。";
        foreach (var edit in new string?[] { null, "", " \t\r\n　", "手写的正文" })
        {
            var workspace = new VideoSessionWorkspace();
            var session = workspace.EnsureBootstrap();
            var submitted = VideoPromptComposer.Compose(action, template, assembledOverride: edit);
            session.Capture(new(action, "text", null, null, null, null, null, null, null, null,
                DraftTemplate: template, ExtraAction: action, AssembledOverride: edit));
            store.Save(workspace);
            var fresh = new VideoSessionWorkspace();
            if (!store.LoadInto(fresh).Restored || fresh.Active.Id != session.Id)
                throw new InvalidOperationException("Could not reload the template draft.");
            var saved = fresh.Active;
            var restored = VideoPromptComposer.Compose(saved.ExtraAction, saved.DraftTemplate,
                assembledOverride: saved.AssembledOverride);
            if (saved.AssembledOverride != edit?.Trim() || saved.ExtraAction != action
                || saved.DraftTemplate != template || restored != submitted)
                throw new InvalidOperationException("Template edit or slots changed on reload.");
            if (edit is not null && string.IsNullOrWhiteSpace(edit))
            {
                if (restored != "" || VideoPromptComposer.ForSubmission(restored, 5, VideoConditioningMode.Text) != "")
                    throw new InvalidOperationException("An explicitly cleared full prompt restored old text.");
            }
            else if (!restored.Contains(edit ?? action, StringComparison.Ordinal))
                throw new InvalidOperationException("A populated template or manual edit was lost.");
        }

        if (VideoPromptComposer.Compose("", template).Length == 0
            || !VideoPromptComposer.Compose(action, null, assembledOverride: "").Contains(action, StringComparison.Ordinal))
            throw new InvalidOperationException("An unused override changed an ordinary draft.");
    }

    private static void CheckContinuationSlots(string folder)
    {
        var store = new VideoSessionStore(Path.Combine(folder, "continuation-slots.json"));
        var extracted = Path.Combine(folder, "extracted.png");
        var manual = Path.Combine(folder, "manual.png");
        var digest = CreativePiece.Digest("frame");
        File.WriteAllText(manual, "frame"); // Same bytes, independent choice.
        foreach (var scenario in new[] { "fresh", "legacy", "repicked" })
        {
            var legacy = scenario == "legacy";
            var workspace = new VideoSessionWorkspace();
            var session = workspace.EnsureBootstrap();
            session.DraftPrompt = "旧稿";
            session.SetTransferredImages([(manual, digest)], firstFrame: true);
            var take = session.RecordOutput(new(session.Id, "take", new(), VideoMediaInputs.TextOnly),
                "test", "movie.mp4", CreativePiece.Digest("movie"));
            File.WriteAllText(extracted, "frame");
            if (!session.ContinueFrom(take, new(extracted, digest, 1, 12)))
                throw new Exception("Missing continuation.");
            void Reopen(bool old = false)
            {
                store.Save(workspace);
                if (old)
                {
                    var document = System.Text.Json.Nodes.JsonNode.Parse(File.ReadAllText(store.Path))!;
                    var row = document["sessions"]![0]!;
                    (row["previousDraft"]?["continuation"] != null ? row["previousDraft"]! : row)
                        .AsObject().Remove("transferredImages");
                    File.WriteAllText(store.Path, document.ToJsonString());
                }
                workspace = new VideoSessionWorkspace();
                if (!store.LoadInto(workspace).Restored) throw new Exception("Lost the saved continuation.");
                session = workspace.Active;
            }
            void Check(VideoConditioningMode mode, string? changed)
            {
                var media = new VideoMediaInputs(mode, session.FirstFramePath, session.LastFramePath);
                if (session.DraftInputsAsync(media).GetAwaiter().GetResult().ChangedPath != changed)
                    throw new Exception("A continuation did not follow its slot or overrode a deliberate pick.");
            }

            Reopen(legacy);
            File.WriteAllText(extracted, "replacement");
            if (scenario == "repicked")
            {
                session.ReleaseTransferredFrame(first: true);
                session.FirstFramePath = extracted;
                Reopen();
                Check(VideoConditioningMode.FirstFrame, null);
                if (session.DraftContinuation != null || session.DraftSourceId != null)
                    throw new Exception("Picking the same path explicitly kept the old extraction.");
                continue;
            }
            session.ConditioningMode = "first_last_frame";
            session.ReleaseTransferredFrame(first: false);
            session.LastFramePath = manual;
            Check(VideoConditioningMode.FirstLastFrame, extracted);
            if (!session.RestoreDraft() || session.DraftPrompt != "旧稿" || session.FirstFramePath != manual)
                throw new Exception("The independent draft changed during continuation.");
            Reopen(legacy);
            if (!session.RestoreDraft()) throw new Exception("Lost the held continuation.");
            session.SwapTransferredFrames();
            (session.FirstFramePath, session.LastFramePath) = (session.LastFramePath, session.FirstFramePath);
            Reopen();
            Check(VideoConditioningMode.FirstLastFrame, extracted);
            Check(VideoConditioningMode.FirstFrame, null);
            session.ReleaseTransferredFrame(first: true);
            session.FirstFramePath = extracted;
            Check(VideoConditioningMode.FirstLastFrame, extracted);
            session.ReleaseTransferredFrame(first: false);
            session.LastFramePath = extracted;
            Reopen();
            Check(VideoConditioningMode.FirstLastFrame, null);
            if (session.DraftContinuation != null || session.DraftSourceId != null ||
                !session.RestoreDraft() || session.DraftPrompt != "旧稿" || session.TransferredImages?.FirstFrame != digest)
                throw new Exception("Manual picks kept the old parent or changed the independent transfer.");
        }
    }

    private static void CheckTransferredImages(string folder)
    {
        var store = new VideoSessionStore(Path.Combine(folder, "transferred.json"));
        var source = Path.Combine(folder, "picture.png");
        var other = Path.Combine(Directory.CreateDirectory(Path.Combine(folder, "other")).FullName, "picture.png");
        File.WriteAllText(source, "original");
        File.WriteAllText(other, "second");
        var expected = CreativePiece.Digest("original");
        var expectedOther = CreativePiece.Digest("second");
        var sessions = new VideoSessionWorkspace();
        var manual = sessions.EnsureBootstrap();
        manual.Title = "同名";
        manual.DraftPrompt = "手选";
        manual.FirstFramePath = source;
        manual.ConditioningMode = "first_frame";
        var imported = sessions.CreateTransferredDraft(draft =>
        {
            draft.Title = manual.Title;
            draft.DraftPrompt = "转入后手改";
            draft.SetTransferredImages([(source, expected)], firstFrame: true);
        }, () => store.Save(sessions), null);
        var input = new VideoMediaInputs(VideoConditioningMode.FirstFrame, source);
        static void Check(VideoSession draft, VideoMediaInputs media, string? changed)
        {
            var result = draft.DraftInputsAsync(media).GetAwaiter().GetResult();
            if (result.ChangedPath != changed)
                throw new InvalidOperationException("A transferred image was silently replaced or an independent pick was blocked.");
        }
        VideoSession Reopen(string id)
        {
            store.Save(sessions);
            sessions = new VideoSessionWorkspace();
            if (!store.LoadInto(sessions).Restored || !sessions.TryActivate(id, _ => { }, out var draft))
                throw new InvalidOperationException("Lost the transferred draft.");
            return draft;
        }

        Check(imported, input, null);
        File.Delete(source);
        var restored = Reopen(imported.Id);
        Check(restored, VideoMediaInputs.TextOnly, null);
        try
        {
            Check(restored, input, null);
            throw new InvalidOperationException("A missing draft image was accepted.");
        }
        catch (FileNotFoundException) { }
        File.WriteAllText(source, "replaced");
        Check(restored, input, source);
        Check(Reopen(manual.Id), input, null);
        restored = Reopen(imported.Id);
        Check(restored, input, source);
        if (restored.DraftPrompt != "转入后手改" || sessions.Find(manual.Id)?.DraftPrompt != "手选")
            throw new InvalidOperationException("Same-title drafts crossed.");

        // A temporary continuation must neither inherit nor erase the independent transfer.
        var take = restored.RecordOutput(new(restored.Id, "投影", new(), VideoMediaInputs.TextOnly),
            "test", "movie.mp4", CreativePiece.Digest("movie"));
        if (!restored.ContinueFrom(take, new(other, expectedOther, 0, 0)))
            throw new InvalidOperationException("Cannot prepare a continuation.");
        restored = Reopen(imported.Id);
        Check(restored, new(VideoConditioningMode.FirstFrame, other), null);
        if (!restored.RestoreDraft())
            throw new InvalidOperationException("The image proof followed the wrong draft.");
        Check(restored, input, source);
        File.WriteAllText(source, "original");
        Check(restored, input, null);
        File.WriteAllText(source, "replaced");

        // The same file is a verified opening and an independent manual ending.
        var pair = new VideoMediaInputs(VideoConditioningMode.FirstLastFrame, source, source);
        var ending = new VideoMediaInputs(VideoConditioningMode.LastFrame, LastFramePath: source);
        restored.ConditioningMode = "first_last_frame";
        restored.ReleaseTransferredFrame(first: false);
        restored.LastFramePath = source;
        Check(restored, pair, source);
        Check(restored, ending, null);
        restored.SwapTransferredFrames();
        Check(Reopen(manual.Id), input, null);
        restored = Reopen(imported.Id);
        Check(restored, pair, source);
        Check(restored, input, null);
        Check(restored, ending, source);
        var manualPair = pair with { FirstFramePath = other };
        restored.ReleaseTransferredFrame(first: true);
        restored.FirstFramePath = other;
        Check(restored, manualPair, source);
        restored.FirstFramePath = source;
        restored.SwapTransferredFrames();
        restored.ReleaseTransferredFrame(first: true);
        restored.FirstFramePath = other;
        Check(Reopen(imported.Id), manualPair, null);

        // Reversing the explicit picks must accept the same request.
        File.WriteAllText(source, "original");
        var reverse = sessions.CreateTransferredDraft(draft =>
            draft.SetTransferredImages([(source, expected)], firstFrame: true), () => store.Save(sessions), null);
        File.WriteAllText(source, "replaced");
        reverse.ReleaseTransferredFrame(first: true);
        reverse.FirstFramePath = other;
        reverse.ReleaseTransferredFrame(first: false);
        reverse.LastFramePath = source;
        reverse.ConditioningMode = "first_last_frame";
        Check(Reopen(reverse.Id), manualPair, null);

        File.WriteAllText(source, "original");
        var samePath = sessions.CreateTransferredDraft(draft =>
            draft.SetTransferredImages([(source, expected)], firstFrame: true), () => store.Save(sessions), null);
        File.WriteAllText(source, "replaced");
        samePath.ReleaseTransferredFrame(first: true);
        Check(Reopen(samePath.Id), input, null);

        File.WriteAllText(source, "original");
        var references = sessions.CreateTransferredDraft(draft =>
            draft.SetTransferredImages([(other, expectedOther), (source, expected), (other, expectedOther.ToUpperInvariant())],
                firstFrame: false),
            () => store.Save(sessions), null);
        var shots = Reopen(references.Id);
        if (!shots.ReferenceImagePaths.SequenceEqual([other, source]))
            throw new InvalidOperationException("Transfer reordered the reference images.");
        var selected = new VideoMediaInputs(VideoConditioningMode.SingleReferenceImage,
            ReferenceImagePaths: shots.ReferenceImagePaths);
        File.WriteAllText(source, "replaced");
        Check(shots, selected, source);
        Check(shots, input, null);
        shots.ReleaseTransferredReference(source);
        Check(Reopen(references.Id), selected, null);
        File.WriteAllText(other, "changed");
        Check(Reopen(references.Id), selected, other);
        sessions.Active.ClearWindow();
        if (sessions.Active.TransferredImages != null) throw new InvalidOperationException("Reset left an image binding.");
    }

    private static void CheckReferenceLimits(string folder)
    {
        // A draft written with a larger allowance can contain same-named files in different folders.
        var first = Directory.CreateDirectory(Path.Combine(folder, "ref-1")).FullName;
        var second = Directory.CreateDirectory(Path.Combine(folder, "ref-2")).FullName;
        var limits = VideoMediaCapabilities.MiniMaxH3Local8Gb with { MaxReferenceImages = 1 };
        foreach (var (extension, target) in new[] {
            (".png", VideoMediaValidationTarget.ReferenceImage),
            (".mp4", VideoMediaValidationTarget.ReferenceVideo),
            (".wav", VideoMediaValidationTarget.ReferenceAudio) })
        {
            var a = Path.Combine(first, "same" + extension);
            var b = Path.Combine(second, "same" + extension);
            var extra = Path.Combine(folder, "extra" + extension);
            File.WriteAllBytes(a, [1]);
            File.WriteAllBytes(b, [2]);
            VideoMediaInputs Draft(IReadOnlyList<string> paths) => new(VideoConditioningMode.SingleReferenceImage,
                ReferenceImagePaths: target == VideoMediaValidationTarget.ReferenceImage ? paths : null,
                ReferenceVideoPaths: target == VideoMediaValidationTarget.ReferenceVideo ? paths : null,
                ReferenceAudioPaths: target == VideoMediaValidationTarget.ReferenceAudio ? paths : null);

            var picked = VideoMediaInputs.MergeReferencePaths([a], [a.ToUpperInvariant(), b, extra], 2);
            if (!picked.SequenceEqual([a, b]))
                throw new InvalidOperationException($"A duplicate must not consume the last free {target} slot.");
            var restored = VideoMediaInputs.MergeReferencePaths(picked, null, 1);
            if (!restored.SequenceEqual([a, b]) ||
                !VideoMediaInputs.MergeReferencePaths(restored, [extra], 1).SequenceEqual([a, b]) ||
                Draft(restored).ValidateIssues(limits).Single().Target != target)
                throw new InvalidOperationException($"A lower {target} limit must block adding or sending, not truncate the draft.");

            File.Delete(a);
            var missing = VideoMediaInputs.MergeReferencePaths([a, " ", b, b.ToUpperInvariant()], null, 0);
            if (!missing.SequenceEqual([a, b]) ||
                !Draft(missing).ValidateIssues(limits).Any(issue => issue.Target == target && issue.ReferencePath == a))
                throw new InvalidOperationException($"A missing {target} must keep its position and be reported.");
            var remaining = VideoMediaInputs.MergeReferencePaths([b], null, 1);
            if (!remaining.SequenceEqual([b]) || Draft(remaining).ValidateIssues(limits).Count != 0 ||
                !VideoMediaInputs.MergeReferencePaths([], [b, extra], 1).SequenceEqual([b]))
                throw new InvalidOperationException($"Removing the missing {target} should leave one valid choice and enforce the picker limit.");
        }
    }

    private static void CheckReferenceBindings(VideoSessionStore store)
    {
        const string text = "手改稿，保留“海边”。按 <Picture 1> 的色调，动作看 <Video 1>，声音用 <Audio 1>。";
        var bindings = new Dictionary<string, string>();
        var first = new VideoSession { Id = "A", Title = "同名", DraftPrompt = text, ConditioningMode = "single_reference_image",
            ReferenceImagePaths = ["left/same.png", "right/same.png"], ReferenceVideoPaths = ["left/same.mp4", "right/same.mp4"],
            ReferenceAudioPaths = ["left/same.wav", "right/same.wav"], PromptTagSources = bindings };
        var other = new VideoSession { Id = "B", Title = "同名", DraftPrompt = "乙的手稿", ReferenceImagePath = "old/same.png" };
        var workspace = new VideoSessionWorkspace();
        workspace.ReplaceAll([first, other], first.Id);
        static IReadOnlyList<VideoPromptMention> Menu(VideoSession s) => VideoPromptMentions.ForMedia(
            new(VideoMediaCapabilities.ParseMode(s.ConditioningMode) ?? VideoConditioningMode.Text, ReferenceImagePaths: s.ReferenceImagePaths,
                ReferenceVideoPaths: s.ReferenceVideoPaths, ReferenceAudioPaths: s.ReferenceAudioPaths), new HashSet<string>());
        VideoShotRequirements.RememberSources(bindings, text, Menu(first));
        first.ReferenceImagePaths.RemoveAt(0);
        first.ReferenceVideoPaths.Reverse();
        first.ReferenceAudioPaths.Reverse();
        VideoShotRequirements.RememberSources(bindings, text, Menu(first));
        workspace.TryActivate("B", _ => { }, out _);
        store.Save(workspace);
        var reopened = new VideoSessionWorkspace();
        if (!store.LoadInto(reopened).Restored || reopened.Active is not { Id: "B", DraftPrompt: "乙的手稿", PromptTagSources: null }
            || !reopened.Active.ReferenceImagePaths.SequenceEqual(["old/same.png"])
            || !reopened.TryActivate("A", _ => { }, out var saved) || saved.DraftPrompt != text
            || saved.PromptTagSources is not { Count: 3 } sources)
            throw new InvalidOperationException("Switching same-title drafts mixed their text, legacy media or tag bindings.");
        var items = Menu(saved);
        foreach (var (tag, ext) in new[] { ("<Picture 1>", "png"), ("<Video 1>", "mp4"), ("<Audio 1>", "wav") })
        {
            var conflict = VideoPromptComposer.Inspect(tag).FindConflict(items, sources);
            if (conflict?.Original != $"left/same.{ext}" || conflict.Current != $"right/same.{ext}")
                throw new InvalidOperationException($"The saved {tag} changed sources without confirmation.");
        }
    }

    private static void CheckUnreadHistory(string folder)
    {
        const string original = """
            {"version":1,"activeId":"left","sessions":[
              {"id":"empty","title":"新会话"},
              {"id":"left","title":"同名","draftPrompt":"灯塔在左边","steps":14,"firstFramePath":"a/船.png"},
              {"id":"right","title":"同名","draftPrompt":"旧码头","steps":17,"firstFramePath":"b/船.png"}]}
            """;
        foreach (var edit in new[] { "blank", "text", "settings" })
        {
            var path = Path.Combine(folder, edit + ".json");
            File.WriteAllText(path, original);
            var store = new VideoSessionStore(path);
            var workspace = new VideoSessionWorkspace();
            using (File.Open(path, FileMode.Open, FileAccess.Read, FileShare.None))
            {
                var load = store.LoadInto(workspace);
                if (load.Restored || load.Warning == null || load.CorruptBackupPath != null)
                    throw new InvalidOperationException("An occupied video history was treated as readable or corrupt.");
                if (edit == "text") workspace.Active.DraftPrompt = "蓝帆越过石桥";
                if (edit == "settings") workspace.Active.JobOverrides = new() { Steps = 13, Seed = 819, RandomSeed = false };
                if (edit != "blank") ExpectBlockedSave(store, workspace);
            }

            var draft = workspace.Active;
            if (edit == "blank")
            {
                store.Save(workspace);
                if (File.ReadAllText(path) != original)
                    throw new InvalidOperationException("Closing an untouched fallback editor replaced the original video history.");
                continue;
            }
            if (OperatingSystem.IsWindows())
            {
                using (File.Open(path, FileMode.Open, FileAccess.Read, FileShare.Read))
                    ExpectBlockedSave(store, workspace);
                if (File.ReadAllText(path) != original || workspace.Active != draft)
                    throw new InvalidOperationException("A failed replacement changed the video history or detached the edited draft.");
            }
            store.Save(workspace);
            store.Save(workspace);
            var reopened = new VideoSessionWorkspace();
            if (!new VideoSessionStore(path).LoadInto(reopened).Restored ||
                workspace.Active != draft || workspace.Sessions.Count != 4 || reopened.Sessions.Count != 4 ||
                reopened.Active.Id != draft.Id || reopened.Find("empty") == null ||
                reopened.Find("left") is not { DraftPrompt: "灯塔在左边", FirstFramePath: "a/船.png", JobOverrides.Steps: 14 } ||
                reopened.Find("right") is not { DraftPrompt: "旧码头", FirstFramePath: "b/船.png", JobOverrides.Steps: 17 } ||
                (edit == "text" ? reopened.Active.DraftPrompt != "蓝帆越过石桥" :
                    reopened.Active.JobOverrides is not { Steps: 13, Seed: 819, RandomSeed: false }))
                throw new InvalidOperationException($"Video history recovery lost a prior draft or duplicated the new {edit} draft.");
        }
    }

    private static void ExpectBlockedSave(VideoSessionStore store, VideoSessionWorkspace workspace)
    {
        try { store.Save(workspace); }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException) { return; }
        throw new InvalidOperationException("An occupied video history was reported as saved.");
    }

    private static void CheckVideoHistoryBackup(string folder)
    {
        var path = Path.Combine(folder, "backup.json");
        if (OperatingSystem.IsWindows())
        {
            const string original = """{"sessions":[{"id":"left","draftPrompt":"原文"}]}""";
            File.WriteAllText(path, original);
            using (File.Open(path, FileMode.Open, FileAccess.Read, FileShare.Delete))
            {
                var blocked = new VideoSessionStore(path).LoadInto(new());
                if (blocked.Restored || blocked.Warning == null || blocked.CorruptBackupPath != null)
                    throw new InvalidOperationException("A read lock was mistaken for a corrupt video history.");
            }
            if (File.ReadAllText(path) != original)
                throw new InvalidOperationException("Opening an unreadable video history moved or changed the original.");
        }
        File.WriteAllText(path, "{");
        var corrupt = new VideoSessionStore(path).LoadInto(new());
        if (corrupt.Restored || corrupt.CorruptBackupPath is not { } backup ||
            File.Exists(path) || File.ReadAllText(backup) != "{")
            throw new InvalidOperationException("A genuinely malformed video history was not backed up.");
    }

    private static void CheckSwap(VideoSessionStore store, VideoGenerationOverrides? expected)
    {
        var workspace = new VideoSessionWorkspace();
        var draft = workspace.EnsureBootstrap();
        draft.DraftPrompt = "另写的草稿";
        draft.JobOverrides = expected;
        draft.FirstFramePath = "draft.png";
        var job = new VideoQueuedJob(draft.Id, "沿用旧版", new() { Seed = 37, RandomSeed = false },
            VideoMediaInputs.TextOnly)
        {
            Origin = new(new("沿用旧版"), null, "h3", null, new Dictionary<string, string>())
        };
        var take = draft.RecordOutput(job, "take", "take.mp4", "digest");
        if (!draft.ReuseVersion(take.Id) || draft.DraftPrompt != "沿用旧版" || draft.FirstFramePath != null
            || draft.JobOverrides?.Seed != 37)
            throw new InvalidOperationException("Reusing a take mixed its settings or media with the independent draft.");

        store.Save(workspace);
        var reopened = new VideoSessionWorkspace();
        if (!store.LoadInto(reopened).Restored || !reopened.Active.RestoreDraft()
            || reopened.Active.JobOverrides != expected || reopened.Active.FirstFramePath != "draft.png")
            throw new InvalidOperationException("The saved previous draft did not survive the first swap.");

        store.Save(reopened);
        var afterSwap = new VideoSessionWorkspace();
        if (!store.LoadInto(afterSwap).Restored || afterSwap.Active.DraftPrompt != "另写的草稿"
            || afterSwap.Active.FirstFramePath != "draft.png" || afterSwap.Active.SelectedVersionId != take.Id)
            throw new InvalidOperationException("Reopening the restored draft changed its text, media or selected take.");
        if (afterSwap.Active.JobOverrides != expected)
            throw new InvalidOperationException($"Reopening the restored draft lost its settings. Expected {expected}, got {afterSwap.Active.JobOverrides}.");
        if (!afterSwap.Active.RestoreDraft() || afterSwap.Active.DraftSourceId != take.Id
            || afterSwap.Active.JobOverrides?.Seed != 37 || afterSwap.Active.DraftPrompt != "沿用旧版")
            throw new InvalidOperationException("The second swap did not return to the reused take.");
    }
}
