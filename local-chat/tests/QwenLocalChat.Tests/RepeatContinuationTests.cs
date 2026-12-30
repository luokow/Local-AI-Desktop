using System.Text.Json;
using System.Text.Json.Nodes;
using QwenLocalChat.Core;

internal static class RepeatContinuationTests
{
    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }

    // Imported clips inherit draft settings. A generated take has its own fixed recipe.
    private static VideoSessionWorkspace Start(string file, bool generated)
    {
        var request = generated ? new VideoQueuedJob("left", "成片", new() { Seed = 37, RandomSeed = false },
            VideoMediaInputs.TextOnly) : null;
        File.WriteAllText(file, JsonSerializer.Serialize(new
        {
            version = 1, activeId = "left",
            sessions = new object[]
            {
                new { id = "left", title = "同名稿", draftPrompt = "手写甲", extraSound = "甲的声音",
                    firstFramePath = "original.png", conditioningMode = "first_frame", seed = 797, steps = 9,
                    randomSeed = false, selectedVersionId = "b", lastOutputPath = "b.mp4",
                    versions = new[] { new { id = "a", outputPath = "a.mp4", request },
                                       new { id = "b", outputPath = "b.mp4", request } } },
                new { id = "right", title = "同名稿", draftPrompt = "手写乙", extraSound = "乙的声音",
                    firstFramePath = "other.png", conditioningMode = "first_frame", seed = 798,
                    referenceImagePaths = new[] { "one.png", "two.png" } }
            }
        }));
        return Open(file);
    }

    private static VideoSessionWorkspace Open(string file, VideoSessionWorkspace? save = null)
    {
        if (save != null) new VideoSessionStore(file).Save(save);
        var workspace = new VideoSessionWorkspace();
        var loaded = new VideoSessionStore(file).LoadInto(workspace);
        Check(loaded is { Restored: true, Warning: null, SessionCount: 2 } && workspace.Active.Id == "left" &&
              workspace.Find("right") is { DraftPrompt: "手写乙", ExtraSound: "乙的声音", FirstFramePath: "other.png",
                  JobOverrides.Seed: 798, ReferenceImagePaths: ["one.png", "two.png"] }, "Sibling draft changed");
        Check(workspace.Active.Versions is [{ Id: "a", OutputPath: "a.mp4" }, { Id: "b", OutputPath: "b.mp4" }],
            "Continuation changed the clip list");
        return workspace;
    }

    private static VideoContinuation Frame(string file, string name, string contents = "identical synthetic frame")
    {
        var path = Path.ChangeExtension(file, name + ".png");
        File.WriteAllText(path, contents);
        return new(path, VideoVersionFiles.DigestAsync(path).GetAwaiter().GetResult(), 0, 0);
    }

    private static void Continue(VideoSession session, VideoContinuation frame)
    {
        Check(session.ContinueFrom(session.SelectedVersion!, frame), "Continuation refused");
        Check(session.DraftPrompt == "" && session.ExtraSound == "" && session.FirstFramePath == frame.FramePath &&
              session.DraftSourceId == session.SelectedVersionId && session.DraftContinuation?.FramePath == frame.FramePath,
            "The successful extraction was not adopted");
    }

    public static void Unchanged(string file)
    {
        foreach (var generated in new[] { false, true })
        {
            var workspace = Start(file, generated);
            var first = Frame(file, "first");
            var next = Frame(file, "second");
            Continue(workspace.Active, first);
            new VideoSessionStore(file).Save(workspace);
            Check(workspace.Active.PreviousDraft?.Editor.Text == "手写甲", "First continuation lost the draft");
            // Re-enter only after the first successful save. No swap, edit, seek or change of take.
            workspace.Active.PromptTagSources = []; // The UI flushes an empty map.
            Continue(workspace.Active, next);
            workspace = Open(file, workspace);
            var session = workspace.Active;
            Check(session is { SelectedVersionId: "b", LastOutputPath: "b.mp4", DraftSourceId: "b" } &&
                  session.FirstFramePath == next.FramePath && session.JobOverrides?.Seed == (generated ? 37 : 797),
                "Reopen lost the new frame or source");
            Check(session.RestoreDraft() && session is { DraftPrompt: "手写甲", ExtraSound: "甲的声音",
                FirstFramePath: "original.png", DraftSourceId: null, DraftContinuation: null,
                JobOverrides: { Seed: 797, Steps: 9, RandomSeed: false } }, "Repeat displaced the independent draft");
            workspace = Open(file, workspace);
            Check(workspace.Active.RestoreDraft() && workspace.Active.DraftSourceId == "b" &&
                  workspace.Active.FirstFramePath == next.FramePath, "Second swap lost the latest continuation");
            workspace = Open(file, workspace);
            Continue(workspace.Active, Frame(file, "third"));
            workspace = Open(file, workspace);
            Check(workspace.Active.RestoreDraft() && workspace.Active.DraftPrompt == "手写甲" &&
                  workspace.Active.FirstFramePath == "original.png" && workspace.Active.ExtraSound == "甲的声音",
                "Repeat after two swaps displaced the independent draft");

            // Editing the other side of a swap must not make this continuation look edited.
            workspace.Active.JobOverrides = workspace.Active.JobOverrides! with { Seed = 815 };
            workspace = Open(file, workspace);
            Check(workspace.Active.RestoreDraft(), "Return to the paused shot");
            workspace = Open(file, workspace);
            Continue(workspace.Active, Frame(file, "fourth"));
            workspace = Open(file, workspace);
            Check(workspace.Active.RestoreDraft() && workspace.Active.DraftPrompt == "手写甲" &&
                  workspace.Active.JobOverrides?.Seed == 815, "The other draft's own parameter edit disappeared");
        }

        var legacy = Start(file, generated: false);
        Continue(legacy.Active, Frame(file, "legacy"));
        new VideoSessionStore(file).Save(legacy);
        // Older .105 saves contain both drafts but no baseline for the inherited settings.
        var doc = JsonNode.Parse(File.ReadAllText(file))!;
        var owner = doc["sessions"]!.AsArray().Single(s => s!["id"]!.GetValue<string>() == "left")!.AsObject();
        owner.Remove("inheritedContinuationParameters");
        File.WriteAllText(file, doc.ToJsonString());
        legacy = Open(file);
        Continue(legacy.Active, Frame(file, "refreshed-plain"));
        legacy = Open(file, legacy);
        Check(legacy.Active.SwitchableDraftCount == 2 && legacy.Active.RestoreDraft() && legacy.Active.DraftPrompt == "手写甲" &&
              legacy.Active.JobOverrides?.Seed == 797, "An old single-continuation save lost its draft");
        File.WriteAllText(file, doc.ToJsonString());
        legacy = Open(file);
        Check(legacy.Active.RestoreDraft(), "Edit the independent draft in a legacy file");
        legacy.Active.JobOverrides = legacy.Active.JobOverrides! with { Seed = 815 };
        legacy = Open(file, legacy);
        Check(legacy.Active.RestoreDraft(), "Switch back to the legacy continuation");
        legacy = Open(file, legacy);
        Continue(legacy.Active, Frame(file, "refreshed"));
        legacy = Open(file, legacy);
        Check(legacy.Active.SwitchableDraftCount == 2 && legacy.Active.RestoreDraft() && legacy.Active.DraftPrompt == "手写甲" &&
              legacy.Active.JobOverrides?.Seed == 815, "A legacy continuation displaced an edited independent draft");
        Check(legacy.Active.RestoreDraft(), "Reopen the old continuation");
        legacy.Active.ClearWindow();
        new VideoSessionStore(file).Save(legacy);
        var cleared = JsonNode.Parse(File.ReadAllText(file))!["sessions"]!.AsArray().Single(s => s!["id"]!.GetValue<string>() == "left")!;
        Check(cleared["draftContinuation"] == null && cleared["inheritedContinuationParameters"] == null &&
              cleared["previousDraft"] == null, "Clearing the window left continuation data in history");
    }

    public static void Changed(string file)
    {
        var first = Frame(file, "first");
        var next = Frame(file, "second");
        var manual = Frame(file, "manual");
        Check(manual.Sha256 == first.Sha256 && manual.FramePath != first.FramePath, "Invalid manual pick fixture");

        void Case(string label, Action<VideoSession> edit, Func<VideoSession, bool> restored,
            VideoContinuation? second = null, bool generated = false)
        {
            var workspace = Start(file, generated);
            Continue(workspace.Active, first);
            edit(workspace.Active);
            workspace = Open(file, workspace);
            var selected = workspace.Active.SelectedVersionId;
            Continue(workspace.Active, second ?? next);
            workspace = Open(file, workspace);
            var session = workspace.Active;
            Check(session.SwitchableDraftCount == 2 && session.SelectedVersionId == selected &&
                  session.RestoreDraft() && session.DraftSourceId == "b" &&
                  session.DraftContinuation?.FramePath == first.FramePath && restored(session),
                $"Continuation lost the latest choice: {label}");
        }

        Case("text", s => s.DraftPrompt = "改写下一镜", s => s.DraftPrompt == "改写下一镜");
        Case("sound only", s => s.ExtraSound = "水声", s => s.DraftPrompt == "" && s.ExtraSound == "水声");
        Case("identical manual file", s => s.FirstFramePath = manual.FramePath, s => s.FirstFramePath == manual.FramePath);
        Case("changed mode", s => s.ConditioningMode = "text", s => s.ConditioningMode == "text" && s.FirstFramePath == first.FramePath);
        Case("hidden media", s => s.ReferenceAudioPaths.Add("wind.wav"), s => s.ReferenceAudioPaths is ["wind.wav"]);
        Case("tag binding", s => s.PromptTagSources = new() { ["<Picture 1>"] = manual.FramePath },
            s => s.PromptTagSources?["<Picture 1>"] == manual.FramePath);
        Case("full prompt", s => s.AssembledOverride = "只听到笛声", s => s.AssembledOverride == "只听到笛声");
        Case("inherited seed", s => s.JobOverrides = s.JobOverrides! with { Seed = 83 }, s => s.JobOverrides?.Seed == 83);
        Case("take settings", s => s.JobOverrides = s.JobOverrides! with { AutomaticDuration = true },
            s => s.JobOverrides?.AutomaticDuration == true, generated: true);
        Case("other parent", s => Check(s.SelectVersion("a"), "Select A"), s => s.SelectedVersionId == "a");
        Case("frame index", _ => { }, s => s.DraftContinuation?.FrameIndex == 0, next with { FrameIndex = 1 });
        Case("time", _ => { }, s => s.DraftContinuation?.FrameSeconds == 0, next with { FrameSeconds = 1 });
        Case("different frame bytes", _ => { }, s => s.DraftContinuation?.Sha256 == first.Sha256,
            Frame(file, "other", "different synthetic frame"));

        // A returned shot also has a continuation, but still owns an independent edit
        // if the author clears the command and then extracts that very same frame.
        var pending = Start(file, generated: false);
        var anchor = new CreativeShotAnchor("left", "b", "a", 1, 0, "b.mp4", null);
        Check(pending.Active.PrepareCreativeShotRetake(new(anchor, first.FramePath, first.Sha256, "重拍第一镜"), out _),
            "Prepare the returned shot");
        pending.Active.DraftPrompt = "";
        Continue(pending.Active, next);
        pending = Open(file, pending);
        Check(pending.Active.RestoreDraft() && pending.Active.DraftSourceId == "b" &&
              pending.Active.FirstFramePath == first.FramePath, "A returned shot was mistaken for a repeated extraction");
        OverlappingRetake(file, first, next);
        RotateAcrossRetake(file, first, next);
        LegacyRetakeParameters(file, first);
        LegacyContinuationParameters(file, first, next);
    }

    private static void LegacyContinuationParameters(string file, VideoContinuation first, VideoContinuation next)
    {
        // Either side could have been edited before the first load by the new client.
        foreach (var (shotSeed, originalSeed) in new[] { (797, 815), (815, 797) })
        {
            var ws = Start(file, generated: false);
            ws.Active.ReferenceAudioPaths.Add("handwritten.wav");
            Continue(ws.Active, first);
            var store = new VideoSessionStore(file);
            store.Save(ws);
            var doc = JsonNode.Parse(File.ReadAllText(file))!;
            var owner = doc["sessions"]!.AsArray().Single(row => row!["id"]!.GetValue<string>() == "left")!.AsObject();
            Check(owner.Remove("inheritedContinuationParameters"), "Missing continuation baseline");
            owner["seed"] = shotSeed;
            owner["previousDraft"]!["parameters"]!["seed"] = originalSeed;
            File.WriteAllText(file, doc.ToJsonString());
            ws = Open(file);
            Continue(ws.Active, next);
            if (OperatingSystem.IsWindows())
            {
                var before = File.ReadAllBytes(file);
                using (File.Open(file, FileMode.Open, FileAccess.Read, FileShare.Read))
                {
                    try
                    {
                        store.Save(ws);
                        throw new InvalidOperationException("Reported a successful save through a locked history");
                    }
                    catch (Exception error) when (error is IOException or UnauthorizedAccessException) { }
                }
                Check(before.SequenceEqual(File.ReadAllBytes(file)), "A rejected save changed the old drafts");
            }
            ws = Open(file, ws);
            Check(ws.Active.SwitchableDraftCount == 3 && ws.Active.DraftContinuation == next &&
                  ws.Active.JobOverrides?.Seed == shotSeed, "A legacy parameter conflict displaced one of the drafts");
            var refreshed = Frame(file, "latest");
            Continue(ws.Active, refreshed);
            foreach (var frame in new VideoContinuation?[] { first, null, refreshed })
            {
                Check(ws.Active.RestoreDraft(), "Could not switch drafts after retry");
                ws = Open(file, ws);
                var active = ws.Active;
                Check(active.SwitchableDraftCount == 3 && active.SelectedVersionId == "b" && active.LastOutputPath == "b.mp4",
                    "Repeated extraction added a draft or changed the selected take");
                if (frame == null)
                    Check(active is { DraftPrompt: "手写甲", FirstFramePath: "original.png", ExtraSound: "甲的声音",
                        ReferenceAudioPaths: ["handwritten.wav"], DraftSourceId: null, DraftContinuation: null }
                        && active.JobOverrides?.Seed == originalSeed, "Lost the old independent draft or its seed");
                else
                    Check(active is { DraftPrompt: "", DraftSourceId: "b", ReferenceAudioPaths: [] } &&
                          active.FirstFramePath == frame.FramePath && active.DraftContinuation == frame &&
                          active.JobOverrides?.Seed == shotSeed, "Lost a continuation or borrowed the other draft's seed");
            }
            Check(ws.Active.RestoreDraft() && ws.Active.DraftContinuation == first, "Return to the older continuation");
            Continue(ws.Active, Frame(file, "repeat-after-rotation"));
            ws = Open(file, ws);
            Check(ws.Active.SwitchableDraftCount == 3 && ws.Active.RestoreDraft() &&
                  ws.Active.DraftPrompt == "手写甲" && ws.Active.JobOverrides?.Seed == originalSeed,
                "An unchanged older continuation added a fourth copy or displaced the handwritten draft");
        }
    }

    private static void LegacyRetakeParameters(string file, VideoContinuation next)
    {
        var anchor = new CreativeShotAnchor("left", "b", "a", 2, 1, "b.mp4", null);
        var retake = new CreativeShotRetakeDraft(anchor, "returned.png", next.Sha256, "再拍", "legacy");
        foreach (bool front in new[] { false, true })
        foreach (bool edited in new[] { false, true })
        {
            var ws = Start(file, generated: false);
            Check(ws.Active.PrepareCreativeShotRetake(retake, out _), "Prepare legacy return");
            if (edited) ws.Active.JobOverrides = ws.Active.JobOverrides! with { Seed = 815 };
            new VideoSessionStore(file).Save(ws);
            var doc = JsonNode.Parse(File.ReadAllText(file))!;
            var owner = doc["sessions"]!.AsArray().Single(row => row!["id"]!.GetValue<string>() == "left")!;
            Check(owner["creativeShotRetake"]!.AsObject().Remove("initialParameters"), "Missing baseline");
            File.WriteAllText(file, doc.ToJsonString());
            ws = Open(file);
            Continue(ws.Active, next);
            if (front) Check(ws.Active.RestoreDraft(), "Bring the retake forward");
            ws = Open(file, ws);
            ws.Active.WithdrawCreativeRetake("legacy");
            ws = Open(file, ws);
            var drafts = new Dictionary<string, long?>();
            int total = ws.Active.SwitchableDraftCount;
            for (var i = 0; i < total; i++)
            {
                Check(ws.Active.FirstFramePath != retake.ImagePath, "A withdrawn frame is still present");
                drafts.Add(ws.Active.DraftPrompt, ws.Active.JobOverrides?.Seed);
                Check(ws.Active.RestoreDraft(), "Legacy draft is not reachable");
            }
            Check(drafts.Count == (edited ? 3 : 2) && drafts["手写甲"] == 797 &&
                  drafts[""] == (edited ? 815 : 797) && (!edited || drafts["再拍"] == 815),
                "A legacy retake lost the parameter edit or changed the independent draft");
        }
    }

    private static void RotateAcrossRetake(string file, VideoContinuation first, VideoContinuation next)
    {
        var anchor = new CreativeShotAnchor("left", "b", "a", 2, 1, "b.mp4", null);
        var retake = new CreativeShotRetakeDraft(anchor, "return.png", first.Sha256, "重拍第2镜", "retake");
        foreach (bool legacy in new[] { false, true })
        {
            var ws = Start(file, generated: false);
            Continue(ws.Active, first);
            ws.Active.DraftPrompt = "接拍的开头";
            Check(ws.Active.PrepareCreativeShotRetake(retake, out _), "Prepare after continuation");
            ws = Open(file, ws);
            if (legacy)
            {
                // The older save placed the independent draft inside the return.
                var root = JsonNode.Parse(File.ReadAllText(file))!;
                var owner = root["sessions"]!.AsArray().Single(row => row!["id"]!.GetValue<string>() == "left")!.AsObject();
                if (owner["otherDrafts"] is JsonArray drafts)
                {
                    owner["creativeShotRetake"]!["earlier"] = drafts.Single()!.DeepClone();
                    owner.Remove("otherDrafts");
                }
                File.WriteAllText(file, root.ToJsonString());
                ws = Open(file);
            }
            Continue(ws.Active, next);
            ws = Open(file, ws);
            foreach (var prompt in new[] { "重拍第2镜", "接拍的开头", "手写甲", "" })
            {
                Check(ws.Active.SwitchableDraftCount == 4 && ws.Active.RestoreDraft(),
                    "An earlier draft cannot be reached without cancelling the retake");
                ws = Open(file, ws);
                Check(ws.Active.DraftPrompt == prompt && ws.Active.CreativeShotRetake?.ReturnId == "retake",
                    "Changed the prepared return while finding an earlier draft");
                if (prompt == "手写甲")
                {
                    Check(ws.Active is { FirstFramePath: "original.png", ExtraSound: "甲的声音", JobOverrides.Seed: 797 },
                        "Earlier draft content was mixed with a later one");
                    ws.Active.ExtraSound = "后来改的声音";
                }
            }
            ws.Active.WithdrawCreativeRetake("retake");
            ws = Open(file, ws);
            Check(ws.Active.SwitchableDraftCount == 3 && ws.Active.RestoreDraft() && ws.Active.RestoreDraft() &&
                  ws.Active is { DraftPrompt: "手写甲", ExtraSound: "后来改的声音" },
                "Withdrawal duplicated or reinstated a stale earlier draft");
        }

        var mixed = Start(file, generated: false);
        Check(mixed.Active.PrepareCreativeShotRetake(retake, out _), "Prepare a returned shot");
        mixed.Active.DraftPrompt = "手改重拍";
        Continue(mixed.Active, first);
        mixed.Active.WithdrawCreativeRetake("retake");
        mixed.Active.DraftPrompt = "灯塔转向";
        Check(mixed.Active.RestoreDraft() && mixed.Active.DraftPrompt == "手改重拍", "Find the edited retake");
        mixed = Open(file, mixed);
        Check(mixed.Active.SelectVersion("a"), "Select the other clip");
        Continue(mixed.Active, next);
        mixed = Open(file, mixed);
        foreach (var prompt in new[] { "手改重拍", "手写甲", "灯塔转向", "" })
        {
            Check(mixed.Active.RestoreDraft(), "Missing a held draft");
            mixed = Open(file, mixed);
            Check(mixed.Active.DraftPrompt == prompt, "A rotation discarded the most recent independent edit");
            if (prompt == "灯塔转向")
                Check(mixed.Active.DraftSourceId == "b" && mixed.Active.DraftContinuation == first,
                    "Edited continuation was attached to the wrong source");
        }
        Check(mixed.Active.DraftSourceId == "a" && mixed.Active.DraftContinuation == next, "New continuation changed");
        mixed.Active.ClearWindow();
        var store = new VideoSessionStore(file);
        store.Save(mixed);
        var cleared = new VideoSessionWorkspace();
        Check(store.LoadInto(cleared).Restored && cleared.Active.Id == "left" &&
              cleared.Active.CreativeShotRetake == null && !cleared.Active.RestoreDraft(),
            "Clear left a hidden earlier draft");
    }

    private static void OverlappingRetake(string file, VideoContinuation first, VideoContinuation next)
    {
        const string command = "只重拍第2镜。", revised = "保留刚改过的重拍。";
        var anchor = new CreativeShotAnchor("left", "b", "a", 2, 1, "b.mp4", null);
        var retake = new CreativeShotRetakeDraft(anchor, "returned.png", first.Sha256, command, "return-id");
        foreach (bool swap in new[] { false, true })
        foreach (bool edit in new[] { false, true })
        {
            var ws = Start(file, generated: false);
            ws.Active.ReferenceAudioPaths.Add("my-wind.wav");
            Check(ws.Active.PrepareCreativeShotRetake(retake, out _), "Cannot prepare returned shot");
            if (edit) ws.Active.DraftPrompt = revised;
            if (swap)
            {
                Check(ws.Active.RestoreDraft(), "Cannot edit the original");
                ws.Active.DraftPrompt += "补充";
            }
            ws = Open(file, ws);
            var original = swap ? "手写甲补充" : "手写甲";
            Continue(ws.Active, first);
            ws = Open(file, ws);
            Continue(ws.Active, next);
            ws = Open(file, ws);
            Check(ws.Active.PreviousDraft?.Editor.Text == (swap ? original : edit ? revised : command),
                "The immediately preceding draft changed");
            var before = File.ReadAllBytes(file);
            try
            {
                ws.Active.WithdrawCreativeRetake("return-id", () => throw new IOException("blocked"));
                throw new Exception("Failed save was accepted");
            }
            catch (IOException error) when (error.Message == "blocked") { }
            ws = Open(file, ws);
            Check(File.ReadAllBytes(file).SequenceEqual(before), "An autosave leaked a failed withdrawal");
            ws.Active.WithdrawCreativeRetake("return-id");
            ws = Open(file, ws);
            Check(ws.Active.DraftContinuation == next && ws.Active.CreativeShotRetake == null,
                "Withdrawal moved the new continuation or kept the binding");
            string[] expected = !edit ? [original] : swap ? [original, revised] : [revised, original];
            foreach (string prompt in expected)
            {
                Check(ws.Active.RestoreDraft(), "Missing a displaced draft");
                ws = Open(file, ws);
                var session = ws.Active;
                Check(session.DraftPrompt == prompt && session.SelectedVersionId == "b" &&
                      session.DraftSourceId == null && session.DraftContinuation == null, "Draft order or ownership changed");
                if (prompt == original)
                    Check(session is { ExtraSound: "甲的声音", FirstFramePath: "original.png", JobOverrides.Seed: 797,
                        ReferenceAudioPaths: ["my-wind.wav"] }, "Lost handwritten draft inputs");
                else
                    Check(session.FirstFramePath == null, "Withdrawing an edited return kept the supplied opening");
            }
            Check(ws.Active.RestoreDraft() && ws.Active.DraftContinuation == next, "The same frame occupied two slots");
            ws.Active.ClearWindow();
            Check(!ws.Active.RestoreDraft(), "A cleared draft was resurrected");
        }
    }
}
