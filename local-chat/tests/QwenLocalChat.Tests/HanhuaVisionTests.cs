using System.Text.Json;
using QwenLocalChat.Core;

internal static class HanhuaVisionTests
{
    public static void ReviewUsesSelectedLocalVisionOnly()
    {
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
    }
}
