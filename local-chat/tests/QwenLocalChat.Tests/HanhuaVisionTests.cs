using System.Text.Json;
using QwenLocalChat.Core;

internal static class HanhuaVisionTests
{
    public static void ReviewUsesSelectedLocalVisionOnly()
    {
        if (HanhuaVision.StoryEnvironmentKey != "HANHUA_REVIEW_STORY"
            || !HanhuaVision.NeedsReviewLease(HanhuaGpuNeed.Story, false)
            || !HanhuaVision.NeedsReviewLease(HanhuaGpuNeed.Qwen, false)
            || HanhuaVision.NeedsReviewLease(HanhuaGpuNeed.GalTransl, false)
            || !HanhuaVision.NeedsReviewLease(HanhuaGpuNeed.Mit, true))
            throw new InvalidOperationException("Local text review requires its own GPU lease even for an imported translation.");
        var settings = new LocalChatSettings
        {
            HanhuaMitRoot = Path.Combine(Path.GetTempPath(), "本机 OCR"),
            HanhuaPackRoot = Path.Combine(Path.GetTempPath(), "翻译工具"),
            HanhuaPythonExe = Path.Combine(Path.GetTempPath(), "python.exe"),
            ChatAttachments = new ChatAttachmentPolicy { AllowImage = true },
            SelectedTextProfileId = "vision",
        };
        var service = new ModelServiceConfig
        {
            ModelAlias = "local-vision", BindHost = "127.0.0.1", Port = 18838,
            ModelPath = "sensitive-model-path", RuntimeFlags = ["--mmproj", "private-component.gguf"],
        };
        var value = HanhuaVision.Describe(settings, service);
        using var json = JsonDocument.Parse(value);
        var root = json.RootElement;
        if (root.GetProperty("port").GetInt32() != service.Port
            || root.GetProperty("model").GetString() != service.ModelAlias
            || root.GetProperty("profile").GetString() != service.ConfigSha256()
            || value.Contains(service.ModelPath) || value.Contains("private-component"))
            throw new InvalidOperationException("Send only the selected local service identity to the review process.");
        foreach (var bad in new ModelServiceConfig?[] { null, service with { BindHost = "0.0.0.0" },
            service with { RuntimeFlags = [] }, service with { RuntimeFlags = ["--mmproj"] },
            service with { Port = 70000 }, service with { ModelAlias = "" } })
            if (HanhuaVision.Describe(settings, bad) != "off")
                throw new InvalidOperationException("A missing or non-local vision service cannot receive an image.");
        if (HanhuaVision.Describe(settings with { ChatAttachments = new ChatAttachmentPolicy() }, service) != "off"
            || value == HanhuaVision.Describe(settings, service with { ModelPath = "another-model" }))
            throw new InvalidOperationException("Vision opt-out and model changes must invalidate the lease.");
        var launch = HanhuaCommand.ReviewScreenshot(settings, "民宿=旅馆");
        if (Path.GetFileName(launch.Arguments[1]) != "vision_window.py"
            || !launch.Arguments.Contains("--game")
            || launch.Environment[HanhuaCommand.MitRootEnv] != settings.HanhuaMitRoot
            || !launch.Environment.ContainsKey(HanhuaCommand.GlossaryEnv)
            || launch.Environment.ContainsKey(HanhuaCommand.CloudConfigEnv))
            throw new InvalidOperationException("An unassociated screenshot is a local read-only task.");
        var game = HanhuaCommand.ReviewGame(settings, HanhuaEngine.LocalQwen, Path.GetTempPath(), "fill", 18240, "");
        if (game.Environment[HanhuaCommand.MitRootEnv] != settings.HanhuaMitRoot
            || game.Environment[HanhuaCommand.LocalPortEnv] != "18240")
            throw new InvalidOperationException("Adding visual review must preserve ordinary translation port settings.");
        ReviewGameTranslations(settings);
    }

    private static void ReviewGameTranslations(LocalChatSettings settings)
    {
        var temp = Directory.CreateTempSubdirectory("review-text-");
        try
        {
            var source = Path.Combine(temp.FullName, "原作 RenPy");
            var target = source + "-简中";
            Directory.CreateDirectory(Path.Combine(source, "game"));
            File.WriteAllText(Path.Combine(source, "game", "story.rpy"), "label start:\n    \"ここです。\"");
            Directory.CreateDirectory(Path.Combine(target, "game"));
            if (HanhuaCommand.ResolveStory(source, null) is not null)
                throw new InvalidOperationException("A directory name alone must not enable story review.");
            File.WriteAllText(Path.Combine(target, "LocalAI-翻译结果.json"), "{}");
            var pair = HanhuaCommand.ResolveStory(source, null)
                ?? throw new InvalidOperationException("A Ren'Py sibling with a report should be discoverable.");
            var launch = HanhuaCommand.ReviewStory(settings, pair, "家=家里");
            if (pair.Engine != "renpy" || pair.Destination != target ||
                !launch.Arguments.Skip(2).SequenceEqual(new[] { "--engine", "renpy", "--source", source, "--review", target }) ||
                !launch.Environment.ContainsKey(HanhuaCommand.GlossaryEnv) ||
                launch.Environment.ContainsKey(HanhuaCommand.CloudConfigEnv) ||
                launch.Environment.ContainsKey(HanhuaCommand.LocalPortEnv) ||
                HanhuaCommand.ResolveStory(source, source) is not null)
                throw new InvalidOperationException("Review needs one explicit source/copy pair without remote translation.");
            var unity = Path.Combine(temp.FullName, "原作 Unity");
            var dict = Path.Combine(unity, "BepInEx", "Translation", "zh-CN", "Text");
            Directory.CreateDirectory(dict);
            Directory.CreateDirectory(Path.Combine(unity, "Sample_Data"));
            File.WriteAllText(Path.Combine(dict, "00_terms.txt"), "鍵=钥匙");
            if (HanhuaCommand.ResolveStory(unity, null) is not null)
                throw new InvalidOperationException("A glossary alone is not dialogue.");
            File.WriteAllText(Path.Combine(dict, "01_filled.txt"), "さようなら=再见");
            var table = HanhuaCommand.ResolveStory(unity, null)
                ?? throw new InvalidOperationException("Unity filled text should be discoverable.");
            var review = HanhuaCommand.ReviewStory(settings, table, "");
            if (table.Engine != "unity" || table.Destination != unity || Path.GetFileName(review.Arguments[1]) != "story_external.py" ||
                !review.Arguments.Skip(2).SequenceEqual(new[] { "--engine", "unity", "--source", unity }))
                throw new InvalidOperationException("Unity story review must not install or start a game.");
        }
        finally { temp.Delete(recursive: true); }
    }
}
