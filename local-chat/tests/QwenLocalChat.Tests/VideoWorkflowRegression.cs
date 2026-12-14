using System.Text.Json;
using System.Text.Json.Nodes;
using QwenLocalChat.Core;

internal static class VideoWorkflowRegression
{
    private static void Check(bool pass, string expectation)
    {
        if (!pass) throw new InvalidOperationException(expectation);
    }

    public static void Plan()
    {
        var caps = new VideoGenerationCapabilities(24, 17, 5, 256, 1024, 32, 414720, 5, 15, 10, 30);
        var basis = new VideoGenerationSettings { Width = 256, Height = 256, Steps = 10, DurationSeconds = 5,
            RandomSeed = false, Seed = 219740967 };
        var balanced = VideoQuality.Resolve(caps, basis, "auto", "水彩风格，清澈的蓝色水面，固定机位", 256, 256);
        Check(balanced.Width == 512 && balanced.Height == 512 && balanced.Steps == 10,
            "A square opening picture must stay square with a larger working canvas");
        Check(balanced.DurationSeconds == 5 && balanced.Seed == basis.Seed && !balanced.RandomSeed && !balanced.LoraEnabled,
            "Quality does not re-roll a seed, alter duration or add a style model");
        var vertical = VideoQuality.Resolve(caps, basis, "auto", "雨中的路灯", 960, 1600);
        Check(vertical.Height > vertical.Width && caps.Validate(vertical).Count == 0, "Portrait photo must remain portrait");
        Check(VideoQuality.Resolve(caps, basis, "manual", "高清，竖屏", 960, 1600) == basis,
            "Manual and old takes must stay reproducible");
        var quick = VideoQuality.Resolve(caps, basis, "auto", "先快速试拍", 1080, 1080);
        Check(quick.Width == 384 && quick.Steps == 10, "Quick draft avoids the tiny render canvas");
        Check(VideoQuality.Resolve(caps, basis with { DurationSeconds = 15 }, "auto", "", 256, 256).Width >= 384,
            "Longer takes must not silently revert to the artifact-prone small square");
        Check(VideoQuality.Resolve(caps, VideoGenerationSettings.SafeDefaults, "auto", "山间日出") == VideoGenerationSettings.SafeDefaults,
            "No input or explicit framing means configured text defaults");
        var portrait = VideoQuality.Resolve(caps, VideoGenerationSettings.SafeDefaults, "auto", "山间日出，竖屏");
        Check(portrait.Width < portrait.Height, "Text-only explicit vertical framing");
        var detail = VideoQuality.Resolve(caps, basis, "auto", "高清细节，固定镜头", 256, 256);
        Check(detail.Steps >= balanced.Steps && detail.Width >= balanced.Width && caps.Validate(detail).Count == 0, "Detail option");
        Check(VideoQuality.Resolve(caps, basis, "auto", "不要快速试拍，高清", 256, 256) == detail, "Negated draft");
        foreach (var (w, h) in new[] { (200, 2000), (2048, 70), (1380, 779), (0, 0) })
        foreach (string mode in new[] { "auto", "draft", "detail" })
        {
            var result = VideoQuality.Resolve(caps, basis, mode, "", w, h);
            Check(caps.Validate(result).Count == 0, "All automatic plans must respect the active profile");
        }
        Check(VideoWorkflowRoute.Select(["a.png"], "作为人物参考，换到街头") == VideoConditioningMode.SingleReferenceImage, "Reference cue");
        Check(VideoWorkflowRoute.Select(["a.jpg"], "从这一帧继续") == VideoConditioningMode.FirstFrame, "Opening");
        Check(VideoWorkflowRoute.Select(["a.jpg", "b.png"], "从晴天变成雨天") == VideoConditioningMode.FirstLastFrame, "Pair");
        Check(VideoWorkflowRoute.Select(["a.jpg", "b.png"], "两张都是参考图") == VideoConditioningMode.SingleReferenceImage, "Reference pair");
        Check(VideoWorkflowRoute.Select(["a.png", "b.wav"], "") == VideoConditioningMode.ReferenceAudio, "Mixed audio");
        Check(VideoWorkflowRoute.Select(["a.mov"], "") == VideoConditioningMode.ReferenceVideo, "Reference video");
        Check(VideoWorkflowRoute.Select([], "晴天") == VideoConditioningMode.Text, "Text");
    }

    public static void Import()
    {
        var root = new DirectoryInfo(AppContext.BaseDirectory);
        while (root != null && !File.Exists(Path.Combine(root.FullName, "runtime", "workflows", "minimax-h3-api.json")))
            root = root.Parent;
        if (root is null) throw new InvalidOperationException("Missing runtime/workflows/minimax-h3-api.json");
        var folder = Directory.CreateTempSubdirectory("workflow-import-");
        try
        {
            var home = folder.FullName;
            var path = Path.Combine(root.FullName, "runtime", "workflows", "minimax-h3-api.json");
            var catalog = new VideoModelProfileCatalogStore(root.FullName,
                Path.Combine(root.FullName, "runtime", "video-model-profiles.example.json")).Load();
            var profile = catalog.Resolve("minimax-h3") with { Service = new("127.0.0.1", 8188, home, Path.Combine(home, "output")) };
            var graph = JsonNode.Parse(File.ReadAllText(path))!["prompt"]!.AsObject();
            foreach (var (id, group, key) in new[] { ("1","diffusion_models","unet_name"), ("2","text_encoders","clip_name"),
                ("3","vae","vae_name"), ("4","vae","vae_name") })
            {
                var dir = Directory.CreateDirectory(Path.Combine(home, "models", group));
                File.WriteAllText(Path.Combine(dir.FullName, graph[id]!["inputs"]![key]!.ToString()), "");
            }
            var inspection = VideoWorkflowImport.Inspect(File.ReadAllText(path), "原始", profile, path);
            Check(inspection.Template != null && !inspection.Live && inspection.Nodes == 12,
                "Import canonical H3: " + string.Join(",", inspection.Incompatible));
            graph["6"]!["inputs"]!["shift_video"] = 7.5;
            graph["7"]!["inputs"]!["steps"] = 17;
            graph["13"]!["inputs"]!["filename_prefix"] = "../../not-an-output";
            graph["5"]!["inputs"]!["prompt"] = "Not the user's prompt";
            graph["sh"] = JsonNode.Parse("""{"class_type":"ImageSharpen","inputs":{"image":["10",0],"sharpen_radius":1,"sigma":0.8,"alpha":0.25}}""");
            graph["12"]!["inputs"]!["images"] = new JsonArray("sh", 0);
            var reordered = VideoWorkflowImport.ForEditor(graph);
            var otherTake = reordered.DeepClone().AsObject();
            var scene = otherTake.First(x => x.Value!["class_type"]!.ToString() == "MiniMaxH3ReferenceToVideo").Value!;
            scene["inputs"]!["width"] = 256;
            Check(VideoWorkflowImport.ChangedEditorInput(reordered, otherTake) == "MiniMaxH3ReferenceToVideo.width", "Same nodes but stale clip dimensions");
            Check(VideoWorkflowImport.ChangedEditorInput(reordered, reordered.DeepClone().AsObject()) == null, "Same take");
            var changed = VideoWorkflowImport.Inspect(reordered.ToJsonString(), "连线", profile, path);
            Check(changed.Template is { Steps: 17, Tuning.Parameters.ShiftVideo: 7.5, Tuning.Sharpen.Radius: 1 }, "Follow links, not IDs");
            var library = new VideoWorkflowLibrary(home);
            library.Put(changed.Template!);
            var saved = library.Load().Single();
            Check(saved == changed.Template, "Template storage must roundtrip");
            var applied = saved.Apply(new() { Seed = 818, RandomSeed = false, DurationSeconds = 5 }).ApplyTo(VideoGenerationSettings.SafeDefaults);
            var queued = JsonSerializer.Deserialize<VideoQueuedJob>(JsonSerializer.Serialize(
                new VideoQueuedJob("draft", "蓝色的海", applied, VideoMediaInputs.TextOnly)))!;
            library.Delete(saved.Id);
            var binding = H3CheckpointBinding.Create(H3CheckpointBinding.NewRunId(), "draft", profile.Id,
                new string('a', 64), queued.Prompt, queued.Settings, new string('b', 64));
            var state = VideoGenerationCheckpoint.CreateH3(binding, 5, 5, "ready_to_resume");
            var restored = JsonSerializer.Deserialize<VideoGenerationCheckpoint>(JsonSerializer.Serialize(state))!;
            Check(restored.Workflow == saved.Tuning && restored.CanResumeH3(binding), "Persist original workflow after library removal");
            Check(!restored.CanResumeH3(binding with { WorkflowSha256 = new string('c', 64) }), "Keep graph identity protection");
            Check(queued.Settings == applied && library.Load().Count == 0, "Removing a template cannot change a queued job");
            using var client = new ComfyUiWorkflowVideoClient(root.FullName, profile);
            var sent = client.BuildGraphObject(new("蓝色的海", queued.Settings));
            Check(sent["6"]!["inputs"]!["shift_video"]!.GetValue<double>() == 7.5 &&
                sent["7"]!["inputs"]!["steps"]!.ToString() == "17" && sent["7"]!["inputs"]!["seed"]!.ToString() == "818" &&
                sent["12"]!["inputs"]!["images"]![0]!.ToString() == "local_ai_sharpen" &&
                sent["5"]!["inputs"]!["length"]!.ToString() == "124" &&
                !sent.ToJsonString().Contains("not-an-output") && !sent.ToJsonString().Contains("Not the user"),
                "Submitted graph must include only permitted changes");
            var damage = graph.DeepClone().AsObject();
            damage["12"]!["inputs"]!["images"] = new JsonArray("11", 0);
            Check(VideoWorkflowImport.Inspect(damage.ToJsonString(), "broken", profile, path).Template == null, "Reject cross-wired AV");
            var live = new JsonObject();
            foreach (var (_, n) in graph) live[n!["class_type"]!.ToString()] = new JsonObject();
            graph["3"]!["inputs"]!["vae_name"] = "gone.safetensors";
            graph["999"] = JsonNode.Parse("""{"class_type":"UntrustedScript","inputs":{}}""");
            var unsafeGraph = VideoWorkflowImport.Inspect(graph.ToJsonString(), "wrong", profile, path, live);
            Check(unsafeGraph.Live && unsafeGraph.MissingNodes.SequenceEqual(["UntrustedScript"]) &&
                unsafeGraph.MissingModels.SequenceEqual(["gone.safetensors"]) && unsafeGraph.Template == null, "No external execution");
            var nested = VideoWorkflowImport.Inspect("""
                {"nodes":[{"id":1,"type":"sub"}],"links":[],"definitions":{"subgraphs":[{"id":"sub",
                "nodes":[{"id":3,"type":"VAELoader","widgets_values":["bad-vae.safetensors"]},{"id":4,"type":"NoSuchNode"},
                {"id":6,"type":"Note"},{"id":7,"mode":2,"type":"Skipped"}],"links":[]}]}}
                """, "group", profile, path, live);
            Check(nested.Nested && nested.MissingNodes.SequenceEqual(["NoSuchNode"]) &&
                nested.MissingModels.SequenceEqual(["bad-vae.safetensors"]) && nested.Template == null, "Inspect nested graph");
            Check(!VideoWorkflowTuning.CanResume(VideoWorkflowParameters.MiniMaxH3Local8Gb with { SamplerName = "res_multistep" }),
                "Never send another sampler to the Euler-only checkpoint node");
        }
        finally { folder.Delete(true); }
    }
}
