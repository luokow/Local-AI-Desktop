namespace QwenLocalChat.Core;

public static class ImageApiSizeRules
{
    // Images may echo a dated snapshot instead of the requested alias. Only
    // map published pairs, and never loosen an explicitly pinned request.
    internal static string AliasFor(string model) => model switch
    {
        "gpt-image-2-2026-04-21" => "gpt-image-2",
        "gpt-image-2.5-sunburst-2026-09-08" => "gpt-image-2.5-sunburst",
        "gpt-image-2.5-flare-2026-09-08" => "gpt-image-2.5-flare",
        _ => model
    };

    // These checks are limited to the official host and named models. A
    // compatible gateway's model identifiers do not establish its limits.
    public static string? Validate(ChatApiProfile profile, ImageGenerationSettings settings, string? quality)
    {
        if (!string.Equals(profile.Endpoint.IdnHost, "api.openai.com", StringComparison.OrdinalIgnoreCase)) return null;
        string model = AliasFor(profile.Model);
        bool extended = model is "gpt-image-2.5-sunburst" or "gpt-image-2.5-flare" or
            "gpt-image-2.6-sunburst" or "gpt-image-2.6-flare";
        bool flexible = extended || model == "gpt-image-2";
        if ((flexible || model == "gpt-image-1.5") && (quality is "xhigh" or "max") && !extended)
            return "quality";
        if (model == "gpt-image-1.5" && (settings.Width, settings.Height) is not
            ((1024,1024) or (1024,1536) or (1536,1024))) return "size";
        if (flexible && ((long)settings.Width * settings.Height < 655_360 ||
            (long)settings.Width * settings.Height > 8_294_400 || settings.Width > 3840 || settings.Height > 3840 ||
            (long)settings.Width > 3L * settings.Height || (long)settings.Height > 3L * settings.Width ||
            settings.Width % 16 != 0 || settings.Height % 16 != 0)) return "size";
        return null;
    }
}
