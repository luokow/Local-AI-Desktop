using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

internal static class UiStyleNames
{
    private sealed record Labels(string Name, string Description, string Artwork);

    private static readonly Dictionary<string, Labels> English = new(StringComparer.Ordinal)
    {
        ["pine"] = new("Pine Ridge", "Pine green and warm paper", "Mountain woodcut"),
        ["coast"] = new("Sea Breeze", "Ocean blue and ice white", "Coastal papercut"),
        ["apricot"] = new("Wisteria Court (legacy)", "Legacy wisteria artwork and icon", "Wisteria window (legacy)"),
        ["lemon"] = new("Lemon Summer", "Sunny yellow, vanilla and dark brown", "Lemon woodcut"),
        ["orbit"] = new("Starry Night", "Indigo and moonlit violet", "Orbital screenprint"),
        ["folio"] = new("Paper and Ink", "Graphite, ivory and terracotta", "Folio print"),
        ["cinema"] = new("Cinema", "Charcoal, silver and coral", "Projector beam"),
        ["tempo"] = new("Tempo (legacy)", "Legacy indigo vinyl artwork and icon", "Indigo vinyl (legacy)"),
        ["gilt"] = new("Gilded Pavilion", "Ink black, warm black and gilt", "Gold-line pavilion"),
        ["monotype"] = new("Monotype", "Charcoal, mist grey and white", "Monochrome arcade"),
        [AppearanceCatalog.Signature] = new("Bookleaf", "Parchment, warm white and indigo", "Local AI signature"),
        [AppearanceCatalog.Ripple] = new("Jade Pond", "Deep teal, pale mint and jade", "Koi and lily pads")
    };

    public static string Name(AppearanceOption style)
    {
        if (!UiLanguage.IsEnglish || !style.IsBuiltIn || style.IsOverridden || !English.TryGetValue(style.Id, out var labels))
            return style.Name;
        return style.Name == style.EditableName ? labels.Name : $"{labels.Name} (built-in)";
    }

    public static string Description(AppearanceOption style)
    {
        if (!UiLanguage.IsEnglish) return style.Description;
        if (!style.IsBuiltIn) return "Custom style";
        if (style.IsOverridden) return "Customized built-in style";
        return English.TryGetValue(style.Id, out var labels) ? labels.Description : style.Description;
    }

    public static string Artwork(string id, string original) =>
        UiLanguage.IsEnglish && English.TryGetValue(id, out var labels) ? labels.Artwork : original;

    public static string Icon(string id, string original) =>
        UiLanguage.IsEnglish && English.TryGetValue(id, out var labels) ? labels.Name + " icon" : original;

    public static string Palette(AppearancePreferences preferences) =>
        !UiLanguage.IsEnglish || preferences.Saved.Any(item => item.Id == preferences.PaletteId) ? preferences.PaletteName :
        English.TryGetValue(preferences.PaletteId, out var labels) ? labels.Name : "Custom";
}
