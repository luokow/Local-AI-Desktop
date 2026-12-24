using System.Text.Json;

namespace QwenLocalChat.Core;

/// <summary>The review child can only ask the desktop to prepare the currently selected local model.</summary>
public static class HanhuaVision
{
    public const string EnvironmentKey = "HANHUA_REVIEW_VISION";
    public const string StoryEnvironmentKey = "HANHUA_REVIEW_STORY";

    // Only the desktop host can grant this lease. It starts no chat or image model.
    public static bool NeedsReviewLease(HanhuaGpuNeed need, bool album)
        => album || need is HanhuaGpuNeed.Qwen or HanhuaGpuNeed.Story;

    public static string Describe(LocalChatSettings settings, ModelServiceConfig? service)
    {
        if (settings.ChatAttachments?.AllowImage != true
            || service is not { BindHost: "127.0.0.1", Port: > 0 and <= 65535, RuntimeFlags: { } flags }
            || string.IsNullOrWhiteSpace(service.ModelAlias))
            return "off";
        var index = Array.IndexOf(flags, "--mmproj");
        if (index < 0 || index + 1 >= flags.Length || string.IsNullOrWhiteSpace(flags[index + 1])
            || flags[index + 1].StartsWith("--", StringComparison.Ordinal))
            return "off";

        return JsonSerializer.Serialize(new
        {
            port = service.Port,
            model = service.ModelAlias,
            profile = service.ConfigSha256(),
        });
    }
}
