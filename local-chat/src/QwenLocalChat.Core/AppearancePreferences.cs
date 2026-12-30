using System.Text.Json;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

public sealed record AppearanceColors(string Rail, string Canvas, string Accent)
{
    public static bool IsHex(string? value) => value is { Length: 7 } && value[0] == '#'
        && value.Skip(1).All(Uri.IsHexDigit);

    [JsonIgnore] public bool IsValid => IsHex(Rail) && IsHex(Canvas) && IsHex(Accent);

    public AppearanceColors Normalize() => IsValid
        ? new(Rail.ToUpperInvariant(), Canvas.ToUpperInvariant(), Accent.ToUpperInvariant())
        : throw new ArgumentException("颜色需要使用六位十六进制值，例如 #24624F。");
}

// A built-in theme always declares its complete set of default assets. Users can
// still mix assets freely. Adding a preset also supplies both galleries and the UI.
public sealed record AppearancePreset(string Id, string Name, string Description, AppearanceColors Colors,
    string ArtworkName, string ArtworkFile, string IconFile)
{
    public string ArtworkId => Id;
    public string IconId => Id;
}
public sealed record AppearanceArtwork(string Id, string Name, string AssetFile);
public sealed record ImportedArtwork(string Id, string Name, string FileName);
public sealed record ImportedBrandIcon(string Id, string Name, string FileName);
public sealed record SavedAppearance(string Id, string Name, AppearanceColors Colors, string ArtworkId, string Placement, string? IconId = null);
public sealed record WorkspaceButtonText(string Action = "", string Entry = "")
{
    public WorkspaceButtonText Normalize() => new(Action?.Trim() ?? "", Entry?.Trim() ?? "");
}

public sealed record WorkspacePageText(string Section, string Heading, string Description, string Idle)
{
    public static WorkspacePageText DefaultFor(string workspace) => workspace switch
    {
        "chat" => new("CONVERSATION", "今天想聊些什么？", "从一个问题开始，也可以带上一份文件。", "就绪"),
        "video" => new("VIDEO", "想拍怎样的画面？", "描述画面、镜头与声音，成片会在这里播放。", "就绪"),
        "hanhua" => new("TRANSLATION", "从原文到译文", "选择游戏或图片目录，开始汉化。", "就绪"),
        "image" => new("IMAGE", "想画怎样的画面？", "描述主体、光线与构图，生成的图片会在这里出现。", "就绪"),
        _ => throw new ArgumentOutOfRangeException(nameof(workspace))
    };

    public WorkspacePageText Normalize() => new(Section?.Trim() ?? "", Heading?.Trim() ?? "",
        Description?.Trim() ?? "", Idle?.Trim() ?? "");
}

public sealed record WorkspaceArtwork(string ArtworkId, string Placement, double Opacity)
{
    public WorkspaceArtwork Normalize() => this with
    {
        Placement = Placement == "background" ? "background" : "header",
        Opacity = double.IsFinite(Opacity) ? Math.Clamp(Opacity, 0.02, 0.60) : 0.16,
    };
}
// This is the editable view of both catalog and user styles. Built-in IDs are
// stable so an edit can become an override without breaking an existing choice.
public sealed record AppearanceOption(string Id, string Name, string Description, AppearanceColors Colors,
    string ArtworkId, string Placement, string IconId, bool IsBuiltIn, bool IsOverridden, bool IsHidden)
{
    // Name can be disambiguated for a legacy custom style that predates a new
    // catalog entry. Editors should seed their text box with this original name.
    public string EditableName { get; init; } = Name;
}

public static class AppearanceCatalog
{
    // These exact palettes shipped before Apricot and Tempo were refreshed.
    // They are only used while opening pre-icon saved combinations; broad
    // similarity matching would risk taking over a user's custom palette.
    private static readonly (AppearanceColors Colors, string IconId)[] LegacyPaletteIcons =
    [
        (new("#603C36", "#FCF4E9", "#A54F3B"), "apricot"),
        (new("#191414", "#242424", "#1ED760"), "tempo"),
        (new("#4B284E", "#F6EFF7", "#A73E70"), "apricot"),
        (new("#17162C", "#211D38", "#F2B35D"), "tempo")
    ];

    // Apricot and Tempo remain artwork and mark IDs so an older independent
    // choice can keep rendering. They are no longer palette presets.
    private static readonly AppearanceArtwork[] LegacyArtworks =
    [
        new("apricot", "紫藤花窗（旧版）", "ConversationApricot.png"),
        new("tempo", "靛彩唱片（旧版）", "ConversationTempo.png")
    ];

    private static readonly AppearanceArtwork[] LegacyBrandIcons =
    [
        new("apricot", "杏庭标识（旧版）", "BrandApricot.png"),
        new("tempo", "律动标识（旧版）", "BrandTempo.png")
    ];

    // Keep the original gallery ID for custom styles saved before the preset existed.
    public const string Signature = "localai";
    public const string Ripple = "ripple";

    private static readonly IReadOnlyDictionary<string, string> LegacyPresetReplacements =
        new Dictionary<string, string>(StringComparer.Ordinal)
        {
            ["apricot"] = "lemon",
            ["tempo"] = "gilt"
        };

    public static IReadOnlyList<AppearancePreset> Presets { get; } =
    [
        new("pine", "松山", "松绿与暖纸", new("#183C35", "#F8F6EF", "#24624F"),
            "山岚版画", "ConversationLandscape.png", "BrandPine.png"),
        new("coast", "海风", "海蓝与冰白", new("#183954", "#F2F7FA", "#27648B"),
            "海湾剪纸", "ConversationCoast.png", "BrandCoast.png"),
        new("lemon", "柠夏", "明黄、香草白与深褐", new("#F3BD30", "#FFFBEC", "#694309"),
            "柠檬版画", "ConversationLemon.png", "BrandLemon.png"),
        new("orbit", "星夜", "靛蓝与月紫", new("#16192B", "#1D2136", "#BDACEB"),
            "星轨丝印", "ConversationOrbit.png", "BrandOrbit.png"),
        new("folio", "纸墨", "石墨、象牙纸与陶土橙", new("#36312E", "#F6F0E4", "#C96B45"),
            "页间版画", "ConversationFolio.png", "BrandFolio.png"),
        new("cinema", "放映", "炭黑、银灰与珊瑚红", new("#171717", "#252525", "#E45A4E"),
            "银幕光束", "ConversationCinema.png", "BrandCinema.png"),
        new("gilt", "鎏金", "墨黑、暖黑与鎏金", new("#151514", "#242321", "#F4CB75"),
            "金线楼阁", "ConversationGilt.png", "BrandGilt.png"),
        new("monotype", "墨版", "炭黑、雾灰与白", new("#151515", "#FAFAFA", "#202020"),
            "黑白曲廊", "ConversationMonotype.png", "BrandMonotype.png"),
        new(Signature, "书页", "书页米、暖白与靛蓝", new("#FCF0DF", "#FFF8ED", "#343565"),
            "Local AI 默认题图", "LocalAiSignature.png", "AppIconMark.png"),
        new(Ripple, "青漪", "青绿、浅水色与碧青", new("#183C35", "#EFF8F3", "#0B7068"),
            "荷塘游鲤", "ConversationRipple.png", "BrandRipple.png")
    ];

    public static IReadOnlyList<AppearanceArtwork> Artworks { get; } =
        [.. Presets.Select(p => new AppearanceArtwork(p.ArtworkId, p.ArtworkName, p.ArtworkFile)), .. LegacyArtworks];

    public static IReadOnlyList<AppearanceArtwork> BrandIcons { get; } =
        [.. Presets.Select(p => new AppearanceArtwork(p.IconId, p.Name + "标识", p.IconFile)), .. LegacyBrandIcons];

    public static bool IsLegacyPresetId(string? id) => id is not null && LegacyPresetReplacements.ContainsKey(id);

    public static string ReplaceLegacyPresetId(string id) =>
        LegacyPresetReplacements.TryGetValue(id, out var replacement) ? replacement : id;

    // Old named combinations only stored colors and artwork. Artwork can be
    // chosen independently, so prefer an explicit current preset ID, then its
    // exact current palette, and finally the two historical palette snapshots.
    public static string DefaultIcon(string? paletteId, AppearanceColors? colors = null)
    {
        if (Presets.FirstOrDefault(p => p.Id == paletteId) is { } preset) return preset.IconId;
        var normalized = colors is { IsValid: true } ? colors.Normalize() : null;
        if (Presets.FirstOrDefault(p => p.Colors == normalized) is { } current) return current.IconId;
        return LegacyPaletteIcons.FirstOrDefault(item => item.Colors == normalized).IconId ?? "pine";
    }
}

public sealed record AppearancePreferences
{
    public string PaletteId { get; init; } = "pine";
    public string ArtworkId { get; init; } = "pine";
    public string Placement { get; init; } = "header";
    // Visibility is independent from the selected image. Older files omit this
    // value, so the initializer deliberately preserves their visible artwork.
    public bool ShowArtwork { get; init; } = true;
    public AppearanceColors? CustomColors { get; init; }
    public string CustomArtworkId { get; init; } = "pine";
    public string CustomPlacement { get; init; } = "header";
    public IReadOnlyList<ImportedArtwork> Library { get; init; } = [];
    // Older appearance.json files do not have icon data. "auto" lets Normalize
    // derive the matching mark from PaletteId instead of silently reverting to pine.
    public string IconId { get; init; } = "auto";
    public string CustomIconId { get; init; } = "auto";
    public IReadOnlyList<ImportedBrandIcon> IconLibrary { get; init; } = [];
    public IReadOnlyList<SavedAppearance> Saved { get; init; } = [];
    // The gallery is a view. Never reorder the catalog, saved objects or artwork pickers.
    public string[] StyleOrder { get; init; } = [];
    // Saved entries whose IDs match the catalog are user overrides. Keeping them
    // separate from the catalog lets later app updates add or revise defaults.
    public IReadOnlyList<string> HiddenBuiltInPresetIds { get; init; } = [];
    // Button-only customization must not turn on the optional title/idle rows.
    public IReadOnlyDictionary<string, WorkspaceButtonText> ButtonTextOverrides { get; init; }
        = new Dictionary<string, WorkspaceButtonText>(StringComparer.Ordinal);

    public WorkspaceButtonText ButtonTextFor(string workspace)
        => ButtonTextOverrides.TryGetValue(workspace, out var text) ? text : new();

    public AppearancePreferences WithButtonText(string workspace, WorkspaceButtonText text)
    {
        var updated = ButtonTextOverrides.ToDictionary(pair => pair.Key, pair => pair.Value, StringComparer.Ordinal);
        var normalized = text.Normalize();
        if (normalized == new WorkspaceButtonText()) updated.Remove(workspace);
        else updated[workspace] = normalized;
        return this with { ButtonTextOverrides = updated };
    }

    public IReadOnlyDictionary<string, WorkspacePageText> PageTextOverrides { get; init; }
        = new Dictionary<string, WorkspacePageText>(StringComparer.Ordinal);
    public WorkspacePageText PageTextFor(string workspace)
        => PageTextOverrides.TryGetValue(workspace, out var text) ? text : WorkspacePageText.DefaultFor(workspace);

    public AppearancePreferences WithPageText(string workspace, WorkspacePageText? text)
    {
        var defaults = WorkspacePageText.DefaultFor(workspace);
        var updated = PageTextOverrides.ToDictionary(pair => pair.Key, pair => pair.Value, StringComparer.Ordinal);
        if (text is null || text.Normalize() == defaults) updated.Remove(workspace);
        else updated[workspace] = text.Normalize();
        return this with { PageTextOverrides = updated };
    }

    public IReadOnlyDictionary<string, WorkspaceArtwork> WorkspaceArtworkOverrides { get; init; }
        = new Dictionary<string, WorkspaceArtwork>(StringComparer.Ordinal);

    private SavedAppearance? Combination => Saved.FirstOrDefault(p => p.Id == PaletteId);
    private AppearancePreset? Preset => Combination is null && !HiddenBuiltInPresetIds.Contains(PaletteId)
        ? AppearanceCatalog.Presets.FirstOrDefault(p => p.Id == PaletteId) : null;
    [JsonIgnore] public IReadOnlyList<AppearanceOption> BuiltInAppearances => AppearanceCatalog.Presets.Select(p =>
    {
        var saved = Saved.FirstOrDefault(s => s.Id == p.Id);
        var hidden = HiddenBuiltInPresetIds.Contains(p.Id);
        var actual = saved ?? new SavedAppearance(p.Id, p.Name, p.Colors, p.ArtworkId, "header", p.IconId);
        var hasLegacyNameCollision = saved is null && Saved.Any(item =>
            !AppearanceCatalog.Presets.Any(preset => preset.Id == item.Id)
            && string.Equals(item.Name, p.Name, StringComparison.OrdinalIgnoreCase));
        var displayName = hasLegacyNameCollision ? p.Name + "（内置）" : actual.Name;
        return new AppearanceOption(p.Id, displayName, saved is null ? p.Description : "自定义覆盖", actual.Colors,
            actual.ArtworkId, actual.Placement, actual.IconId ?? AppearanceCatalog.DefaultIcon(actual.Id, actual.Colors),
            true, saved is not null, hidden) { EditableName = actual.Name };
    }).ToArray();
    [JsonIgnore] public IReadOnlyList<AppearanceOption> ManageableAppearances =>
        StyleOrder.Length == 0 ? VisibleStyles : VisibleStyles.OrderBy(item =>
        {
            int index = Array.IndexOf(StyleOrder, item.Id);
            return index < 0 ? int.MaxValue : index;
        }).ToArray();

    public AppearancePreferences MoveStyle(string source, string target)
    {
        var ids = ManageableAppearances.Select(style => style.Id).ToList();
        int from = ids.IndexOf(source), to = ids.IndexOf(target);
        if (from < 0 || to < 0 || from == to) return this;
        ids.RemoveAt(from);
        ids.Insert(to, source);
        // ManageableAppearances omits hidden presets. Keep their saved slots
        // so restoring a preset after another move does not send it to the end.
        for (int i = 0; i < StyleOrder.Length; i++)
            if (HiddenBuiltInPresetIds.Contains(StyleOrder[i])) ids.Insert(Math.Min(i, ids.Count), StyleOrder[i]);
        return this with { StyleOrder = ids.ToArray() };
    }

    private IReadOnlyList<AppearanceOption> VisibleStyles =>
        [.. BuiltInAppearances.Where(item => !item.IsHidden),
         .. Saved.Where(item => !AppearanceCatalog.Presets.Any(p => p.Id == item.Id)).Select(item =>
             new AppearanceOption(item.Id, item.Name, "自定义搭配", item.Colors, item.ArtworkId, item.Placement,
                 item.IconId ?? AppearanceCatalog.DefaultIcon(item.Id, item.Colors), false, false, false)
             { EditableName = item.Name })];
    [JsonIgnore] public AppearanceColors Colors =>
        Combination?.Colors ?? Preset?.Colors ?? CustomColors ?? AppearanceCatalog.Presets[0].Colors;
    [JsonIgnore] public string PaletteName => Combination?.Name ?? Preset?.Name ?? "自定义";
    [JsonIgnore] public string DefaultIconId => Combination?.IconId ?? Preset?.IconId
        ?? (PaletteId == "custom" && CustomIconId != "auto" ? CustomIconId : AppearanceCatalog.DefaultIcon(PaletteId, Colors));
    [JsonIgnore] public string? ImageFile => Library.FirstOrDefault(p => p.Id == ArtworkId)?.FileName;
    [JsonIgnore] public string? IconFile => IconLibrary.FirstOrDefault(p => p.Id == IconId)?.FileName;

    public AppearancePreferences SelectPreset(string id)
    {
        if (Saved.FirstOrDefault(p => p.Id == id) is { } saved)
            return this with { PaletteId = saved.Id, ArtworkId = saved.ArtworkId, Placement = saved.Placement,
                IconId = saved.IconId ?? AppearanceCatalog.DefaultIcon(saved.Id, saved.Colors) };
        if (!HiddenBuiltInPresetIds.Contains(id) && AppearanceCatalog.Presets.FirstOrDefault(p => p.Id == id) is { } preset)
            return this with { PaletteId = preset.Id, ArtworkId = preset.ArtworkId, Placement = "header", IconId = preset.IconId };
        if (id == "custom" && CustomColors != null)
            return this with { PaletteId = id, ArtworkId = CustomArtworkId, Placement = CustomPlacement, IconId = CustomIconId };
        throw new ArgumentException("找不到这套搭配，请重新选择。");
    }

    public AppearancePreferences WithColors(AppearanceColors colors)
    {
        // A preset may already have independent artwork, including "none",
        // or a separate mark. Replace only the defaults it still supplies.
        var basis = Combination is null ? Preset : null;
        var artworkId = basis is not null && ArtworkId == basis.ArtworkId ? AppearanceCatalog.Signature : ArtworkId;
        var iconId = basis is not null && (IconId == "auto" || IconId == basis.IconId) ? AppearanceCatalog.Signature : IconId;
        return this with
        {
            PaletteId = "custom", CustomColors = colors.Normalize(),
            ArtworkId = artworkId,
            IconId = iconId, CustomArtworkId = artworkId,
            CustomPlacement = Placement, CustomIconId = iconId
        };
    }

    private bool HasArtwork(string id) => id == "none"
        || AppearanceCatalog.Artworks.Any(a => a.Id == id) || Library.Any(a => a.Id == id);

    public WorkspaceArtwork ArtworkFor(string workspace)
    {
        // Hiding artwork is a presentation preference only: retain both the
        // global choice and every workspace override so they can reappear.
        return ShowArtwork ? ConfiguredArtworkFor(workspace) : new WorkspaceArtwork("none", Placement, 0.16);
    }

    public WorkspaceArtwork ConfiguredArtworkFor(string workspace)
    {
        if (WorkspaceArtworkOverrides.TryGetValue(workspace, out var overrideValue) && HasArtwork(overrideValue.ArtworkId))
            return overrideValue.Normalize();
        return new WorkspaceArtwork(ArtworkId, Placement, 0.16);
    }

    [System.Text.Json.Serialization.JsonIgnore]
    public bool HasConfiguredArtwork => ArtworkId != "none" || WorkspaceArtworkOverrides.Values.Any(
        image => image.ArtworkId != "none" && HasArtwork(image.ArtworkId));

    public AppearancePreferences SetArtworkVisible(bool visible)
    {
        if (!visible) return this with { ShowArtwork = false };
        if (HasConfiguredArtwork) return this with { ShowArtwork = true };

        // A legacy or deliberately blank selection has no image to reveal.
        // Prefer the selected style's own artwork, then an existing custom
        // choice, and finally a stable built-in default.
        var fallback = Combination?.ArtworkId ?? Preset?.ArtworkId;
        if (string.IsNullOrWhiteSpace(fallback) || fallback == "none" || !HasArtwork(fallback))
            fallback = CustomArtworkId != "none" && HasArtwork(CustomArtworkId)
                ? CustomArtworkId
                : AppearanceCatalog.Presets[0].ArtworkId;
        return WithImage(fallback, Placement) with { ShowArtwork = true };
    }

    public AppearancePreferences SetWorkspaceArtwork(string workspace, string artworkId, string placement, double opacity)
    {
        if (workspace is not ("chat" or "video" or "hanhua" or "image")) throw new ArgumentException("未知工作区。");
        if (!HasArtwork(artworkId)) throw new ArgumentException("图片已移除，请重新选择。");
        var updated = WorkspaceArtworkOverrides.ToDictionary(pair => pair.Key, pair => pair.Value, StringComparer.Ordinal);
        updated[workspace] = new WorkspaceArtwork(artworkId, placement, opacity).Normalize();
        return this with { WorkspaceArtworkOverrides = updated };
    }

    public AppearancePreferences ClearWorkspaceArtwork(string workspace)
    {
        var updated = WorkspaceArtworkOverrides.Where(pair => pair.Key != workspace)
            .ToDictionary(pair => pair.Key, pair => pair.Value, StringComparer.Ordinal);
        return this with { WorkspaceArtworkOverrides = updated };
    }
    private bool HasIcon(string id) => AppearanceCatalog.BrandIcons.Any(a => a.Id == id) || IconLibrary.Any(a => a.Id == id);

    public AppearancePreferences WithImage(string id, string placement)
    {
        if (!HasArtwork(id)) throw new ArgumentException("图片已移除，请重新选择。");
        if (placement is not ("header" or "background")) throw new ArgumentException("请选择图片显示位置。");
        if (id == ArtworkId && placement == Placement) return this;
        var updated = this with { ArtworkId = id, Placement = placement };
        return Combination is not null || Preset is not null ? updated : updated.WithColors(Colors);
    }

    public AppearancePreferences SaveCombination(string name)
        => UpsertCombination(null, name, Colors, ArtworkId, Placement, IconId);

    public AppearancePreferences UpsertCombination(string? id, string name, AppearanceColors colors,
        string artworkId, string placement, string? iconId)
    {
        name = name.Trim();
        if (string.IsNullOrWhiteSpace(name)) throw new ArgumentException("请给这套搭配起一个名字。");
        var isOwnBuiltInName = id is not null && AppearanceCatalog.Presets.Any(p =>
            p.Id == id && string.Equals(p.Name, name, StringComparison.OrdinalIgnoreCase));
        if (string.Equals(name, "自定义", StringComparison.Ordinal)
            || AppearanceCatalog.Presets.Any(p => p.Id != id && string.Equals(p.Name, name, StringComparison.OrdinalIgnoreCase))
            || (!isOwnBuiltInName && Saved.Any(p => p.Id != id && string.Equals(p.Name, name, StringComparison.OrdinalIgnoreCase))))
            throw new ArgumentException("这个名字已经在用，请换个名字。");
        if (id is not null && !Saved.Any(p => p.Id == id) && !AppearanceCatalog.Presets.Any(p => p.Id == id))
            throw new ArgumentException("找不到这套搭配，请重新选择。");
        if (!HasArtwork(artworkId)) throw new ArgumentException("图片已移除，请重新选择。");
        var requestedIcon = string.IsNullOrWhiteSpace(iconId) || iconId == "auto"
            ? AppearanceCatalog.DefaultIcon(id, colors) : iconId;
        if (!HasIcon(requestedIcon)) throw new ArgumentException("标识图片已移除，请重新选择。");
        if (placement is not ("header" or "background")) throw new ArgumentException("请选择图片显示位置。");

        var itemId = id ?? "saved-" + Guid.NewGuid().ToString("N");
        var normalized = colors.Normalize();
        var item = new SavedAppearance(itemId, name, normalized, artworkId, placement, requestedIcon);
        var updatedSaved = Saved.Where(p => p.Id != itemId).Append(item).ToArray();
        return this with { PaletteId = item.Id, ArtworkId = item.ArtworkId, Placement = item.Placement,
            IconId = item.IconId!, Saved = updatedSaved, HiddenBuiltInPresetIds = HiddenBuiltInPresetIds.Where(p => p != itemId).ToArray() };
    }

    public AppearancePreferences RemoveCombination(string id)
    {
        var isBuiltIn = AppearanceCatalog.Presets.Any(p => p.Id == id);
        if (!isBuiltIn && !Saved.Any(p => p.Id == id)) throw new ArgumentException("找不到这套搭配，请重新选择。");
        var updated = PaletteId == id ? WithColors(Colors) : this;
        return updated with
        {
            Saved = updated.Saved.Where(s => s.Id != id).ToArray(),
            StyleOrder = isBuiltIn ? StyleOrder : StyleOrder.Where(key => key != id).ToArray(),
            HiddenBuiltInPresetIds = isBuiltIn
                ? [.. updated.HiddenBuiltInPresetIds.Where(p => p != id), id]
                : updated.HiddenBuiltInPresetIds
        };
    }

    public AppearancePreferences RestoreBuiltIn(string id)
    {
        if (!AppearanceCatalog.Presets.Any(p => p.Id == id)) throw new ArgumentException("找不到内置风格，请重新选择。");
        var restored = this with
        {
            Saved = Saved.Where(item => item.Id != id).ToArray(),
            HiddenBuiltInPresetIds = HiddenBuiltInPresetIds.Where(item => item != id).ToArray()
        };
        return PaletteId == id ? restored.SelectPreset(id) : restored;
    }

    public AppearancePreferences AddImage(ImportedArtwork image)
    {
        var updated = Library.Any(a => a.Id == image.Id) ? this : this with { Library = [.. Library, image] };
        // The first upload fills the new named style's placeholder. Other
        // gallery selections and previously saved pictures stay independent.
        if (ArtworkId == AppearanceCatalog.Signature && Combination is { ArtworkId: AppearanceCatalog.Signature } style
            && style.Id.StartsWith("saved-", StringComparison.Ordinal))
            updated = updated with
            {
                Saved = Saved.Select(s => s.Id == style.Id ? s with { ArtworkId = image.Id } : s).ToArray()
            };
        return updated.WithImage(image.Id, Placement);
    }

    public AppearancePreferences WithIcon(string id)
    {
        if (!HasIcon(id)) throw new ArgumentException("标识图片已移除，请重新选择。");
        var updated = this with { IconId = id };
        return Combination is not null || Preset is not null ? updated : updated.WithColors(Colors);
    }

    public AppearancePreferences AddIcon(ImportedBrandIcon icon)
    {
        var updated = IconLibrary.Any(a => a.Id == icon.Id) ? this : this with { IconLibrary = [.. IconLibrary, icon] };
        return updated.WithIcon(icon.Id);
    }

    public AppearancePreferences RemoveIcon(string id)
    {
        if (Saved.FirstOrDefault(p => p.IconId == id) is { } saved)
            throw new InvalidOperationException($"「{saved.Name}」正在使用这个标识，请先移除该搭配。");
        return this with
        {
            IconLibrary = IconLibrary.Where(s => s.Id != id).ToArray(),
            IconId = IconId == id ? AppearanceCatalog.DefaultIcon(PaletteId, Colors) : IconId,
            CustomIconId = CustomIconId == id ? AppearanceCatalog.DefaultIcon(null, CustomColors) : CustomIconId
        };
    }

    public AppearancePreferences RemoveImage(string id)
    {
        if (Saved.FirstOrDefault(p => p.ArtworkId == id) is { } saved)
            throw new InvalidOperationException($"「{saved.Name}」正在使用这张图，请先移除该搭配。");
        return this with
        {
            Library = Library.Where(s => s.Id != id).ToArray(),
            ArtworkId = ArtworkId == id ? "none" : ArtworkId,
            CustomArtworkId = CustomArtworkId == id ? "none" : CustomArtworkId,
            // A later import of the same bytes reuses the same ID.
            WorkspaceArtworkOverrides = WorkspaceArtworkOverrides.Where(pair => pair.Value.ArtworkId != id)
                .ToDictionary(pair => pair.Key, pair => pair.Value, StringComparer.Ordinal)
        };
    }

    internal AppearancePreferences Normalize(Func<ImportedArtwork, bool> artworkExists, Func<ImportedBrandIcon, bool> iconExists)
    {
        var activeSaved = (Saved ?? []).FirstOrDefault(item => item != null && item.Id == PaletteId);
        var replacesLegacySlot = activeSaved is null && AppearanceCatalog.IsLegacyPresetId(PaletteId);
        var followsLegacyArtwork = replacesLegacySlot
            && string.Equals(ArtworkId, PaletteId, StringComparison.Ordinal)
            && Placement != "background";
        var followsLegacyIcon = replacesLegacySlot
            && (string.IsNullOrEmpty(IconId) || IconId == "auto" || string.Equals(IconId, PaletteId, StringComparison.Ordinal));
        var normalizedPaletteId = replacesLegacySlot ? AppearanceCatalog.ReplaceLegacyPresetId(PaletteId) : PaletteId;
        var normalizedArtworkId = followsLegacyArtwork ? normalizedPaletteId : ArtworkId;
        var normalizedIconId = followsLegacyIcon ? normalizedPaletteId : IconId;
        var prefs = this with
        {
            Library = (Library ?? []).Where(a => a != null && !string.IsNullOrWhiteSpace(a.Name) && artworkExists(a))
                .DistinctBy(a => a.Id).ToArray(),
            IconLibrary = (IconLibrary ?? []).Where(a => a != null && !string.IsNullOrWhiteSpace(a.Name) && iconExists(a))
                .DistinctBy(a => a.Id).ToArray(),
            CustomColors = CustomColors is { IsValid: true } ? CustomColors.Normalize() : null
        };
        string Image(string id) => prefs.HasArtwork(id) ? id : "none";
        string Icon(string? id, string? paletteId, AppearanceColors? colors)
            => id != null && prefs.HasIcon(id) ? id : AppearanceCatalog.DefaultIcon(paletteId, colors);
        var activeIcon = (string.IsNullOrEmpty(normalizedIconId) || normalizedIconId == "auto") && activeSaved != null
            ? activeSaved.IconId : normalizedIconId;
        static string Place(string id) => id == "background" ? "background" : "header";
        prefs = prefs with
        {
            PaletteId = normalizedPaletteId,
            ArtworkId = Image(normalizedArtworkId), Placement = Place(Placement), IconId = Icon(activeIcon, normalizedPaletteId, activeSaved?.Colors ?? prefs.CustomColors),
            CustomArtworkId = Image(CustomArtworkId), CustomPlacement = Place(CustomPlacement), CustomIconId = Icon(CustomIconId, "custom", prefs.CustomColors),
            Saved = (Saved ?? []).Where(s => s != null && (s.Id?.StartsWith("saved-", StringComparison.Ordinal) == true
                    || AppearanceCatalog.Presets.Any(p => p.Id == s.Id) || AppearanceCatalog.IsLegacyPresetId(s.Id))
                && !string.IsNullOrWhiteSpace(s.Name) && s.Colors is { IsValid: true }).DistinctBy(s => s.Id)
                .Select(s => s with { ArtworkId = Image(s.ArtworkId), Placement = Place(s.Placement), IconId = Icon(s.IconId, s.Id, s.Colors) }).ToArray(),
            HiddenBuiltInPresetIds = (HiddenBuiltInPresetIds ?? []).Where(id => id is not null).Select(AppearanceCatalog.ReplaceLegacyPresetId)
                .Where(id => AppearanceCatalog.Presets.Any(p => p.Id == id))
                .Distinct(StringComparer.Ordinal).ToArray(),
            ButtonTextOverrides = (ButtonTextOverrides ?? new Dictionary<string, WorkspaceButtonText>())
                .Where(pair => pair.Key is "chat" or "video" or "hanhua" or "image" && pair.Value is not null)
                .ToDictionary(pair => pair.Key, pair => pair.Value.Normalize(), StringComparer.Ordinal),
            PageTextOverrides = (PageTextOverrides ?? new Dictionary<string, WorkspacePageText>())
                .Where(pair => pair.Key is "chat" or "video" or "hanhua" or "image" && pair.Value is not null)
                .ToDictionary(pair => pair.Key, pair => pair.Value.Normalize(), StringComparer.Ordinal),
            WorkspaceArtworkOverrides = (WorkspaceArtworkOverrides ?? new Dictionary<string, WorkspaceArtwork>())
                .Where(pair => pair.Key is "chat" or "video" or "hanhua" or "image" && pair.Value is not null && prefs.HasArtwork(pair.Value.ArtworkId))
                .ToDictionary(pair => pair.Key, pair => pair.Value.Normalize(), StringComparer.Ordinal)
        };
        // A saved override can still own its old ID as a personal style.
        prefs = prefs with
        {
            StyleOrder = (StyleOrder ?? []).Where(id => !string.IsNullOrWhiteSpace(id))
                .Select(id => AppearanceCatalog.IsLegacyPresetId(id) && !prefs.Saved.Any(style => style.Id == id)
                    ? AppearanceCatalog.ReplaceLegacyPresetId(id) : id)
                .Distinct(StringComparer.Ordinal).ToArray()
        };
        if (prefs.Preset != null || prefs.Combination != null || (PaletteId == "custom" && prefs.CustomColors != null))
            return prefs;
        // A hand-edited legacy file can hide every catalog entry. Keep the
        // current usable colors as a custom state instead of selecting a hidden
        // fallback and failing to load settings.
        return prefs.WithColors(prefs.CustomColors ?? AppearanceCatalog.Presets[0].Colors);
    }
}

public sealed class AppearanceStore(string dataDirectory)
{
    private bool _readPending;
    private string ConfigPath => Path.Combine(dataDirectory, "appearance.json");
    private string GalleryPath => Path.Combine(dataDirectory, "appearance-artwork");
    private string IconGalleryPath => Path.Combine(dataDirectory, "appearance-icon");
    private static readonly JsonSerializerOptions Json = new() { WriteIndented = true, PropertyNameCaseInsensitive = true };

    // A stored filename is always derived from the import ID. Never resolve a path supplied by JSON.
    public string? ImagePath(ImportedArtwork image)
    {
        if (image.Id is not { Length: 70 } || !image.Id.StartsWith("image-", StringComparison.Ordinal)
            || !image.Id.Skip(6).All(Uri.IsHexDigit) || image.FileName != image.Id + ".png") return null;
        return Path.Combine(GalleryPath, image.FileName);
    }

    public string? IconPath(ImportedBrandIcon icon)
    {
        if (icon.Id is not { Length: 69 } || !icon.Id.StartsWith("icon-", StringComparison.Ordinal)
            || !icon.Id.Skip(5).All(Uri.IsHexDigit) || icon.FileName != icon.Id + ".png") return null;
        return Path.Combine(IconGalleryPath, icon.FileName);
    }

    public AppearancePreferences Load(out string? warning)
    {
        warning = null;
        try
        {
            var current = JsonSerializer.Deserialize<AppearancePreferences>(File.ReadAllText(ConfigPath), Json)
                ?? throw new JsonException("外观文件为空");
            var result = current.Normalize(image => File.Exists(ImagePath(image)), icon => File.Exists(IconPath(icon)));
            // Automatic icons and replacement built-ins are deliberate migrations.
            static bool LostAsset(string? before, string after) => before != after
                && (before is null || AppearanceCatalog.ReplaceLegacyPresetId(before) != after);
            if (LostAsset(current.ArtworkId, result.ArtworkId)
                || (!string.IsNullOrWhiteSpace(current.IconId) && current.IconId != "auto" && LostAsset(current.IconId, result.IconId))
                || current.Library?.Count != result.Library.Count || current.IconLibrary?.Count != result.IconLibrary.Count)
                warning = "有图片无法读取，可以在外观中重新上传。";
            _readPending = false;
            return result;
        }
        catch (Exception e) when (!_readPending && e is (FileNotFoundException or DirectoryNotFoundException))
        {
            return new() { IconId = "pine" };
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            _readPending = true;
            warning = $"外观文件暂时无法读取，已保留原文件。请重新打开应用后再保存。{e.Message}";
            return new() { IconId = "pine" };
        }
        catch (JsonException e)
        {
            warning = $"外观文件读取失败，已使用松山。{e.Message}";
            return new() { IconId = "pine" };
        }
    }

    public void Save(AppearancePreferences prefs)
    {
        if (_readPending) throw new IOException("外观文件未能读取，已保留原文件。请重新打开应用后再保存。");
        Directory.CreateDirectory(dataDirectory);
        AtomicTextFile.Write(ConfigPath, JsonSerializer.Serialize(prefs, Json));
    }

    public ImportedArtwork StoreImage(string name, byte[] png)
    {
        string hash = Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(png));
        string id = "image-" + hash;
        var item = new ImportedArtwork(id, name, id + ".png");
        var dest = ImagePath(item)!;
        Directory.CreateDirectory(GalleryPath);
        var temp = Path.Combine(GalleryPath, Guid.NewGuid().ToString("N") + ".tmp");
        try
        {
            File.WriteAllBytes(temp, png);
            File.Move(temp, dest, overwrite: true);
        }
        finally { if (File.Exists(temp)) File.Delete(temp); }
        return item;
    }

    public ImportedBrandIcon StoreIcon(string name, byte[] png)
    {
        string hash = Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(png));
        string id = "icon-" + hash;
        var item = new ImportedBrandIcon(id, name, id + ".png");
        var dest = IconPath(item)!;
        Directory.CreateDirectory(IconGalleryPath);
        var temp = Path.Combine(IconGalleryPath, Guid.NewGuid().ToString("N") + ".tmp");
        try
        {
            File.WriteAllBytes(temp, png);
            File.Move(temp, dest, overwrite: true);
        }
        finally { if (File.Exists(temp)) File.Delete(temp); }
        return item;
    }

    public void DeleteImage(ImportedArtwork item)
    {
        if (ImagePath(item) is { } path && File.Exists(path)) File.Delete(path);
    }

    public void DeleteIcon(ImportedBrandIcon item)
    {
        if (IconPath(item) is { } path && File.Exists(path)) File.Delete(path);
    }
}
