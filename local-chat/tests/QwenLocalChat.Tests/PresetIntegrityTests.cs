using System.Text;
using QwenLocalChat.Core;

internal static class PresetIntegrityTests
{
    public static void Run()
    {
        var root = Directory.CreateTempSubdirectory("local-ai-preset-integrity-");
        var videoPath = Path.Combine(root.FullName, "video-generation-presets.json");
        var historyPath = Path.Combine(root.FullName, "video-sessions.json");
        var chatPath = Path.Combine(root.FullName, "chat-instruction-presets.json");
        var starterPath = Path.Combine(root.FullName, "starter-modules.json");
        var errors = new List<string>();
        var portrait = new VideoGenerationPreset("p", "model-a", "构图", new() { Width = 480, Height = 864 });
        var wide = new VideoGenerationPreset("p", "model-b", "构图", new() { Width = 864, Height = 480 });
        const string video = """{"id":"p","profileId":"model-a","name":"构图","overrides":{"width":480,"height":864}}""";
        const string chat = """{"Id":"instruction-a","Name":"小说","Instruction":"保留原文�"}""";

        void Check(string name, Action test)
        {
            try { test(); }
            catch (Exception error) { errors.Add($"{name}: {error.GetType().Name} {error.Message}"); }
        }

        static void Require(bool ok, string message)
        {
            if (!ok) throw new InvalidOperationException(message);
        }

        static void RejectWrite(string path, Action save)
        {
            var before = File.ReadAllBytes(path);
            var blocked = false;
            try { save(); }
            catch (IOException) { blocked = true; }
            Require(File.ReadAllBytes(path).SequenceEqual(before), "save overwrote the original preset library");
            Require(blocked, "caller did not receive a save failure");
        }

        static byte[] InvalidUtf8(string json)
        {
            var bytes = Encoding.UTF8.GetBytes(json);
            bytes[Array.IndexOf(bytes, (byte)'@')] = 0xff;
            return bytes;
        }

        void BadVideo(string name, byte[] source) => Check(name, () =>
        {
            File.WriteAllBytes(videoPath, source);
            var store = new VideoGenerationPresetStore(root.FullName);
            var loaded = store.Load();
            Require(loaded.All(item => item?.Overrides != null), "picker received an unusable preset");
            RejectWrite(videoPath, () => store.Save([.. loaded, wide]));
            Require(File.ReadAllBytes(videoPath).SequenceEqual(source), "load changed video file");
        });

        void BadChat(string name, byte[] source, bool deleteFirst = false) => Check(name, () =>
        {
            File.WriteAllBytes(chatPath, source);
            var store = new ChatInstructionPresetStore(root.FullName);
            var loaded = store.Load(out var warning);
            if (deleteFirst) RejectWrite(chatPath, () => store.Remove("instruction-a"));
            RejectWrite(chatPath, () => store.Save("新指令", "保留构图"));
            if (!deleteFirst) RejectWrite(chatPath, () => store.Remove("instruction-a"));
            Require(warning != null && loaded.Count == 0, "ambiguous chat library loaded without warning");
            Require(File.ReadAllBytes(chatPath).SequenceEqual(source), "load changed chat file");
        });

        try
        {
            Check("legacy video and independent profiles", () =>
            {
                File.WriteAllText(videoPath, $"[{video}]", Encoding.Unicode);
                var store = new VideoGenerationPresetStore(root.FullName);
                Require(store.Load().Single() == portrait, "legacy fields changed");
                store.Save([portrait, wide]);
                Require(new VideoGenerationPresetStore(root.FullName).Load().SequenceEqual([portrait, wide]),
                    "same ID or name in another profile was lost");
                store.Save([wide]);
                Require(new VideoGenerationPresetStore(root.FullName).Load().Single() == wide, "wrong profile deleted");
            });
            Check("partial video preset keeps draft choices and inherited fields", () =>
            {
                var draft = new VideoGenerationOverrides
                {
                    Width = 640, Height = 384, DurationSeconds = 8, AutomaticDuration = false,
                    Seed = 149, RandomSeed = false, LoraEnabled = false, AutomaticMedia = false
                };
                var applied = portrait.ApplyTo(draft);
                Require(applied == (draft with { Width = 480, Height = 864 }),
                    "a framing-only preset replaced the current choices or pinned the inherited step count");
                var defaults = new VideoGenerationSettings { Steps = 22, LoraEnabled = true };
                Require(applied.ApplyTo(defaults) is { DurationSeconds: 8, Steps: 22, Seed: 149, RandomSeed: false, LoraEnabled: false },
                    "changes to defaults should affect only fields still inherited by the draft");
                var manual = portrait with { Overrides = new() { DurationSeconds = 10, AutomaticDuration = false,
                    Seed = 0, RandomSeed = false, LoraEnabled = false, AutomaticMedia = false } };
                var active = draft with { AutomaticDuration = true, RandomSeed = true, LoraEnabled = true, AutomaticMedia = true };
                Require(manual.ApplyTo(active) == (draft with { DurationSeconds = 10, Seed = 0 }),
                    "an explicit off or zero in the selected preset was treated as missing");
                var oldTimed = portrait with { Overrides = new() { DurationSeconds = 6 } };
                Require(oldTimed.ApplyTo(active) is { DurationSeconds: 6, AutomaticDuration: null },
                    "a concrete legacy duration inherited an unrelated automatic mode");
            });
            var fixedEight = new VideoGenerationOverrides { QualityMode = VideoQuality.Auto, DurationSeconds = 8,
                AutomaticDuration = false, Seed = 149, RandomSeed = false };
            var oldAuto = fixedEight with { DurationSeconds = 10, AutomaticDuration = null };
            var ten = portrait with { Overrides = new() { DurationSeconds = 10 } };
            void CheckTiming(string name, VideoGenerationOverrides source, VideoGenerationPreset preset,
                VideoGenerationOverrides expected) => Check(name, () =>
            {
                var peer = new VideoGenerationOverrides { Seed = 791, DurationSeconds = 6, QualityMode = VideoQuality.Auto };
                var workspace = new VideoSessionWorkspace();
                workspace.ReplaceAll([
                    new VideoSession { Id = "A", Title = "同名", DraftPrompt = "甲手改稿", FirstFramePath = "a/帆.png", JobOverrides = source },
                    new VideoSession { Id = "B", Title = "同名", DraftPrompt = "乙的原稿", FirstFramePath = "b/帆.png", JobOverrides = peer }
                ], "A");
                var store = new VideoSessionStore(historyPath);
                store.Save(workspace);
                var original = File.ReadAllBytes(historyPath);
                Require(store.LoadInto(workspace).Restored && workspace.Active.JobOverrides == source, "legacy input changed");
                workspace.Active.JobOverrides = preset.ApplyTo(workspace.Active.JobOverrides!);
                Require(workspace.Active.JobOverrides == expected, $"wrong duration mode after selection: {workspace.Active.JobOverrides}");
                if (OperatingSystem.IsWindows())
                {
                    using var held = File.Open(historyPath, FileMode.Open, FileAccess.Read, FileShare.Read);
                    var rejected = false;
                    try { store.Save(workspace); }
                    catch (Exception error) when (error is IOException or UnauthorizedAccessException) { rejected = true; }
                    Require(rejected && File.ReadAllBytes(historyPath).SequenceEqual(original) && workspace.Active.JobOverrides == expected,
                        "a failed save lost the selected parameters or replaced the original history");
                }
                store.Save(workspace);
                Require(workspace.TryActivate("B", _ => { }, out _), "missing peer");
                store.Save(workspace);
                var reopened = new VideoSessionWorkspace();
                Require(new VideoSessionStore(historyPath).LoadInto(reopened).Restored && reopened.Sessions.Count == 2
                    && reopened.Active is { Id: "B", DraftPrompt: "乙的原稿", FirstFramePath: "b/帆.png" }
                    && reopened.Active.JobOverrides == peer, "preset changed the same-title peer");
                Require(reopened.TryActivate("A", _ => { }, out var restored) && restored.DraftPrompt == "甲手改稿"
                    && restored.FirstFramePath == "a/帆.png" && restored.JobOverrides == expected, "preset changed after reopening");
            });
            CheckTiming("duration-only preset on automatic quality", fixedEight, ten, fixedEight with { DurationSeconds = 10 });
            CheckTiming("framing-only preset on legacy automatic duration", oldAuto, portrait,
                oldAuto with { Width = 480, Height = 864, QualityMode = null, AutomaticDuration = true });
            Check("preset timing in a shot with a different requested duration", () =>
            {
                var limits = new VideoGenerationCapabilities(24, 4, 0, 64, 1024, 32, 1024 * 1024, 5, 15, 1, 30);
                int PlannedSeconds(VideoGenerationOverrides value)
                {
                    var quality = value.QualityMode ?? VideoQuality.Manual;
                    return VideoCreationPlan.Build("时长 7 秒", [], value.ApplyTo(VideoGenerationSettings.SafeDefaults),
                        limits, quality, quality == VideoQuality.Manual, durationManual: !value.UsesAutomaticDuration())
                        .SuggestedSettings.DurationSeconds;
                }
                var autoTen = ten with { Overrides = new() { QualityMode = VideoQuality.Auto, DurationSeconds = 10 } };
                var autoSix = ten with { Overrides = new() { QualityMode = VideoQuality.Auto, DurationSeconds = 6 } };
                var explicitSix = autoSix with { Overrides = autoSix.Overrides with { AutomaticDuration = true } };
                Require(PlannedSeconds(ten.ApplyTo(fixedEight)) == 10, "a new request replaced the preset's fixed ten seconds");
                Require(PlannedSeconds(portrait.ApplyTo(oldAuto)) == 7, "framing locked the old automatic duration");
                Require(PlannedSeconds(autoTen.ApplyTo(fixedEight)) == 7, "legacy Auto ten was not automatic");
                Require(PlannedSeconds(autoSix.ApplyTo(oldAuto)) == 6, "legacy Auto six was not fixed");
                Require(PlannedSeconds(explicitSix.ApplyTo(fixedEight)) == 7, "an explicit on lost to the legacy rule for six seconds");
            });
            Check("explicit duration flags and legacy quality-only changes", () =>
            {
                var quality = portrait with { Overrides = new() { QualityMode = VideoQuality.Auto } };
                Require(quality.ApplyTo(new() { DurationSeconds = 10 }) is { DurationSeconds: 10, AutomaticDuration: false },
                    "changing only quality unlocked a legacy fixed duration");
                var automatic = portrait with { Overrides = new() { AutomaticDuration = true } };
                Require(automatic.ApplyTo(fixedEight) == (fixedEight with { AutomaticDuration = true }),
                    "an explicit automatic choice should override a manual lock without replacing seconds");
                Require(portrait.ApplyTo(oldAuto with { AutomaticDuration = false }) is { AutomaticDuration: false },
                    "a framing preset unlocked an explicit 10-second choice");
                Require(ten.ApplyTo(fixedEight with { AutomaticDuration = true }) is { AutomaticDuration: false },
                    "a fixed legacy preset inherited the draft's automatic mode");
            });
            Check("complete preset clears the previous file selection", () =>
            {
                var draft = fixedEight with { LoraFileName = "previous.safetensors", AutomaticMedia = true,
                    Workflow = new("旧模板", "model-a", VideoWorkflowParameters.MiniMaxH3Local8Gb, new string('a', 64)) };
                var saved = new VideoGenerationOverrides { Width = 640, Height = 384, Steps = 14, DurationSeconds = 10,
                    QualityMode = VideoQuality.Auto, AutomaticDuration = false, AutomaticMedia = false, Seed = 0, RandomSeed = true,
                    LoraEnabled = true, LoraStrength = 0.65, LoraFileName = null };
                var store = new VideoGenerationPresetStore(root.FullName);
                store.Load();
                store.Save([portrait with { Overrides = saved }]);
                var full = new VideoGenerationPresetStore(root.FullName).Load().Single();
                Require(full.ApplyTo(draft) == saved, "a complete preset reused the previous file, workflow or mode");
                Require(portrait.ApplyTo(draft).LoraFileName == "previous.safetensors", "framing cleared a chosen file");
                Require(portrait.ApplyTo(draft).Workflow == draft.Workflow, "a framing-only preset removed a custom workflow");
                var other = draft.Workflow! with { Name = "另存模板" };
                var explicitFlow = portrait with { Overrides = portrait.Overrides with { Workflow = other } };
                Require(explicitFlow.ApplyTo(draft).Workflow == other, "the preset's own workflow was ignored");
            });
            Check("profile deletion still sees unavailable presets", () =>
            {
                File.WriteAllText(videoPath, """
                    [{"ProfileId":"a","Id":"x","Name":"失效","Overrides":null},
                     {"ProfileId":"d","Id":"x","Name":"失效副本","Overrides":null},
                     {"ProfileId":"d","Id":"x","Name":"同一标识","Overrides":{}},
                     {"ProfileId":"b","Id":"xx","Name":"重名一","Overrides":{}},
                     {"ProfileId":"b","Id":"xx","Name":"重名二","Overrides":{}},
                     {"ProfileId":"c","Id":"x","Name":"可用","Overrides":{}}, null]
                    """);
                var store = new VideoGenerationPresetStore(root.FullName);
                var usable = store.Load(out var referencedProfiles);
                Require(usable is [{ ProfileId: "c" }], "an ambiguous or damaged preset appeared in the picker");
                Require(referencedProfiles?.SetEquals(["a", "b", "c", "d"]) == true, "profile protection lost preset links");
                RejectWrite(videoPath, () => store.Save(usable));
            });
            Check("unreadable presets cannot certify an unused profile", () =>
            {
                var store = new VideoGenerationPresetStore(root.FullName);
                File.WriteAllBytes(videoPath, InvalidUtf8($"[{video.Replace("构图", "@")}]"));
                store.Load(out var unknown);
                Require(unknown is null, "decoding failure treated as an empty library");
                File.WriteAllText(videoPath, $"[{video.Replace("构图", "�")}]");
                store.Load(out var valid);
                Require(valid?.SetEquals(["model-a"]) == true, "literal replacement character lost the reference");
                File.WriteAllText(videoPath, "[]");
                store.Load(out var empty);
                Require(empty is { Count: 0 }, "valid empty library should permit removal");
            });
            Check("external video update", () =>
            {
                File.WriteAllText(videoPath, $"[{video}]");
                var first = new VideoGenerationPresetStore(root.FullName);
                var old = first.Load();
                var second = new VideoGenerationPresetStore(root.FullName);
                second.Save([.. second.Load(), wide]);
                RejectWrite(videoPath, () => first.Save(old.Where(item => item.Id != "p").ToList()));
                Require(first.Load().SequenceEqual([portrait, wide]), "external change lost after reload");
                first.Save([wide]);
                Require(new VideoGenerationPresetStore(root.FullName).Load().Single() == wide, "retry after reload failed");
            });
            BadVideo("truncated video", "["u8.ToArray());
            BadVideo("null video root", "null"u8.ToArray());
            BadVideo("partial video", Encoding.UTF8.GetBytes($"[{video},{{\"Id\":\"unreadable\"}}]"));
            BadVideo("null video entry", Encoding.UTF8.GetBytes($"[{video},null]"));
            BadVideo("null overrides", Encoding.UTF8.GetBytes("""[{"Id":"x","ProfileId":"model-a","Name":"X","Overrides":null}]"""));
            BadVideo("duplicate video target", Encoding.UTF8.GetBytes($"[{video},{video.Replace("构图", "新构图")}]"));
            BadVideo("bad video encoding", InvalidUtf8($"[{video.Replace("构图", "@")}]"));
            Check("legacy chat and fresh read on save", () =>
            {
                File.WriteAllText(chatPath, $"[{chat}]", Encoding.BigEndianUnicode);
                var store = new ChatInstructionPresetStore(root.FullName);
                Require(store.Load(out var warning).Single().Instruction == "保留原文�" && warning == null,
                    "literal replacement character was lost");
                var other = new ChatInstructionPresetStore(root.FullName).Save("B", "另一客户端");
                store.Remove("instruction-a");
                Require(new ChatInstructionPresetStore(root.FullName).Load(out _).Single() == other,
                    "chat delete lost the other client's instruction");
            });
            BadChat("duplicate chat target", Encoding.UTF8.GetBytes($"[{chat},{chat.Replace("小说", "提示词")}]"), deleteFirst: true);
            BadChat("null chat entry", Encoding.UTF8.GetBytes($"[{chat},null]"));
            BadChat("null chat root", "null"u8.ToArray());
            BadChat("bad chat encoding", InvalidUtf8($"[{chat.Replace("原文", "@")}]"));
            const string legacy = """
                {"Version":1,"BuiltIns":{"organize":{"Prompt":"旧稿@"}},"Custom":[{"Id":"custom-0123456789abcdef0123456789abcdef","Name":"续写小说","Prompt":"自选内容"}]}
                """;
            Check("editing a neighbour must not rewrite a damaged shortcut", () =>
            {
                var damaged = InvalidUtf8(legacy);
                File.WriteAllBytes(starterPath, damaged);
                var store = new StarterModuleStore(root.FullName);
                store.Load(out var warning);
                RejectWrite(starterPath, () => store.SetPinned("polish", true));
                Require(warning != null && File.ReadAllBytes(starterPath).SequenceEqual(damaged),
                    "bad encoding was silently replaced while loading the shortcut library");

                File.WriteAllText(starterPath, legacy.Replace("@", "�"), Encoding.Unicode);
                store.SetPinned("polish", true);
                var restored = new StarterModuleStore(root.FullName).Load(out var retryWarning);
                Require(retryWarning == null && restored[0].Id == "polish" && restored[0].Pinned
                    && restored.Single(item => item.Id == "organize") is { Name: "整理笔记", Prompt: "旧稿�" }
                    && restored.Single(item => item.Name == "续写小说").Prompt == "自选内容",
                    "a valid legacy library must keep literal text and custom entries after retry");
            });
            Check("a fallback shortcut cannot edit the recovered legacy item with its ID", () =>
            {
                File.WriteAllBytes(starterPath, InvalidUtf8(legacy));
                var store = new StarterModuleStore(root.FullName);
                var temporary = store.Load(out var warning).Single(item => item.Id == "organize");
                Require(warning != null && temporary.Name == "续写小说", "fallback fixture did not load");
                File.WriteAllText(starterPath, legacy.Replace("@", "�"), Encoding.Unicode);
                RejectWrite(starterPath, () => store.Remove(temporary.Id));
                RejectWrite(starterPath, () => store.Save(temporary.Id, "未保存的续写", "手改稿"));
                RejectWrite(starterPath, () => store.Restore(temporary.Id));
                RejectWrite(starterPath, () => store.SetPinned(temporary.Id, true));
                RejectWrite(starterPath, () => store.Move(temporary.Id, 1));
                RejectWrite(starterPath, () => store.Move("polish", -1));
                RejectWrite(starterPath, () => store.Reorder(["polish", "organize", "compare"]));

                var actual = store.Load(out var recovered);
                var custom = actual.Single(item => item.Name == "续写小说");
                Require(recovered == null && custom.Id == "custom-0123456789abcdef0123456789abcdef"
                    && custom.Prompt == "自选内容", "recovery lost the custom shortcut");
                store.Save(custom.Id, custom.Name, "手改稿");
                var reopened = new StarterModuleStore(root.FullName).Load(out var reopenedWarning);
                Require(reopenedWarning == null && reopened.Single(item => item.Id == custom.Id).Prompt == "手改稿"
                    && reopened.Single(item => item.Id == "organize") is { Name: "整理笔记", Prompt: "旧稿�" },
                    "reselecting the custom item changed the legacy shortcut");
            });
            Check("restore must also match the destination default", () =>
            {
                File.WriteAllBytes(starterPath, InvalidUtf8(legacy));
                var store = new StarterModuleStore(root.FullName);
                var shown = store.Load(out _).Single(item => item.Id == "organize");
                // Same visible values, but Restore in a legacy library means 整理笔记.
                File.WriteAllText(starterPath, System.Text.Json.JsonSerializer.Serialize(new
                {
                    Version = 1, BuiltIns = new { organize = new { shown.Name, shown.Prompt } },
                    Custom = Array.Empty<StarterModule>()
                }));
                RejectWrite(starterPath, () => store.Restore(shown.Id));
                Require(store.Load(out var warning).Single(item => item.Id == shown.Id) == shown && warning == null
                    && store.Defaults.Single(item => item.Id == shown.Id).Name == "整理笔记", "wrong legacy restore fixture");
                store.Restore(shown.Id);
                Require(new StarterModuleStore(root.FullName).Load(out _).Single(item => item.Id == shown.Id).Name == "整理笔记",
                    "reselecting the real default must still allow restore");
            });
            Check("a locked shortcut with unchanged name and ID still owns its prompt", () =>
            {
                File.WriteAllText(starterPath, """
                    {"Version":1,"CreativeDefaults":true,"BuiltIns":{"organize":{"Prompt":"我的续写"}},"Custom":[]}
                    """);
                var store = new StarterModuleStore(root.FullName);
                using (File.Open(starterPath, FileMode.Open, FileAccess.Read, FileShare.None))
                {
                    var shown = store.Load(out var warning);
                    Require(warning != null && shown[0].Name == "续写小说", "exclusive lock did not produce fallback");
                }
                RejectWrite(starterPath, () => store.Save("organize", "续写小说", "临时稿"));
                RejectWrite(starterPath, () => store.Move("polish", -1));
                RejectWrite(starterPath, () => store.Reorder(["polish", "organize", "compare"]));
                store.Reorder(["organize", "compare", "polish"]);
                var reopened = new StarterModuleStore(root.FullName).Load(out var retryWarning);
                Require(retryWarning == null && reopened.Select(item => item.Id).SequenceEqual(["organize", "compare", "polish"])
                    && reopened[0].Prompt == "我的续写", "unrelated shortcut edits must not prevent a safe reorder");
            });
            Check("a fallback step may only displace the neighbour shown", () =>
            {
                var edited = new StarterModule("organize", "整理笔记", "甲的手改稿");
                var custom = new StarterModule("custom-0123456789abcdef0123456789abcdef", "续写小说", "乙的自选内容");
                File.WriteAllText(starterPath, System.Text.Json.JsonSerializer.Serialize(new
                {
                    Version = 1, CreativeDefaults = true,
                    BuiltIns = new { organize = new { edited.Name, edited.Prompt } },
                    Custom = new[] { custom }, Order = new[] { edited.Id, custom.Id, "polish", "compare" }
                }));
                var store = new StarterModuleStore(root.FullName);
                IReadOnlyList<StarterModule> shown;
                using (File.Open(starterPath, FileMode.Open, FileAccess.Read, FileShare.None))
                {
                    shown = store.Load(out var warning);
                    Require(warning != null && shown.Select(item => item.Id).SequenceEqual(["organize", "polish", "compare"])
                        && shown[0].Name == custom.Name, "expected a different shortcut with the same visible name");
                }
                var before = File.ReadAllBytes(starterPath);
                try
                {
                    store.Move("polish", -1);
                    throw new InvalidOperationException("moving up displaced an unseen custom shortcut");
                }
                catch (StarterModuleChangedException) { }
                Require(File.ReadAllBytes(starterPath).SequenceEqual(before), "rejected step changed the library");

                store.Move("polish", 1);
                var recovered = new StarterModuleStore(root.FullName);
                Require(recovered.Load(out var retryWarning).SequenceEqual([edited, custom, shown[2], shown[1]]) && retryWarning == null,
                    "an extra prefix must not block a safe step or change either saved prompt");
                recovered.Move(custom.Id, 1);
                Require(new StarterModuleStore(root.FullName).Load(out _).SequenceEqual([edited, shown[2], custom, shown[1]]),
                    "the actual custom shortcut must remain movable after reload");
            });
            Check("a fallback step must match the neighbour in the requested direction", () =>
            {
                File.WriteAllText(starterPath, """
                    {"Version":1,"CreativeDefaults":true,"BuiltIns":{},"Custom":[],"Order":["compare","polish","organize"]}
                    """);
                var store = new StarterModuleStore(root.FullName);
                using (File.Open(starterPath, FileMode.Open, FileAccess.Read, FileShare.None))
                    Require(store.Load(out var warning)[2].Id == "compare" && warning != null, "expected compare below polish");
                RejectWrite(starterPath, () => store.Move("polish", 1));
                Require(store.Load(out var recovered)[2].Id == "organize" && recovered == null, "wrong recovered neighbour");
            });
            if (errors.Count > 0) throw new InvalidOperationException(string.Join(Environment.NewLine, errors));
        }
        finally
        {
            File.Delete(videoPath);
            File.Delete(historyPath);
            File.Delete(chatPath);
            File.Delete(starterPath);
            root.Delete();
        }
    }
}
