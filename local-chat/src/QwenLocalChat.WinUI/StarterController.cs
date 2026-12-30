using QwenLocalChat.Core;
using Microsoft.UI.Xaml.Controls;

namespace QwenLocalChat_WinUI;

[Flags]
internal enum ShortcutFields { None = 0, Name = 1, Prompt = 2, Action = 4 }

internal static class StarterController
{
    private static string? _dataDirectory;
    private static readonly Dictionary<StarterWorkspace, StarterModuleStore> Stores = [];
    private static readonly Dictionary<StarterWorkspace, IReadOnlyList<StarterModule>> Stored = [];
    private static readonly Dictionary<StarterWorkspace, IReadOnlyList<StarterModule>> Original = [];
    private static readonly Dictionary<StarterWorkspace, string?> Warnings = [];
    public static event Action? Changed;

    public static void Initialize(string root)
    {
        _dataDirectory = Path.Combine(root, "data"); Stores.Clear(); Stored.Clear(); Original.Clear(); Warnings.Clear();
        Reload(StarterWorkspace.Chat);
    }
    public static string? WarningFor(StarterWorkspace workspace) { Ensure(workspace); return Warnings.GetValueOrDefault(workspace); }
    public static bool ShowingFallback(StarterWorkspace workspace) =>
        !Stores.TryGetValue(workspace, out var store) || store.ShowingFallback;
    // A successful reload replaces only this workspace's failure, including saves from Settings.
    public static void ReportUpdateFailure(StarterWorkspace workspace, Exception error)
        => Warnings[workspace] = UiLanguage.Pick("快捷模块未更新。", "Shortcut update failed. ") + error.Message;
    public static IReadOnlyList<StarterModule> ItemsFor(StarterWorkspace workspace)
    {
        Ensure(workspace); return Stored[workspace].Select(item => Display(workspace, item)).ToArray();
    }
    public static IReadOnlyList<StarterModule> DefaultsFor(StarterWorkspace workspace)
    {
        Ensure(workspace); return Original[workspace].Select(item => Display(workspace, item)).ToArray();
    }
    public static StarterModule? DefaultFor(StarterWorkspace workspace, string id) => DefaultsFor(workspace).FirstOrDefault(item => item.Id == id);
    public static StarterModule? DefaultFor(string id) => DefaultFor(StarterWorkspace.Chat, id);

    public static void ConfigureActions(ComboBox picker, StarterWorkspace workspace, StarterModule? item)
    {
        picker.Items.Clear();
        if (workspace is StarterWorkspace.Chat or StarterWorkspace.Image) return;
        foreach (var action in DefaultsFor(workspace))
            picker.Items.Add(new ComboBoxItem { Tag = action.Action, Content = action.Name });
        picker.SelectedItem = picker.Items.OfType<ComboBoxItem>()
            .FirstOrDefault(choice => (string?)choice.Tag == item?.Action) ?? picker.Items[0];
    }

    private static StarterModuleStore Store(StarterWorkspace workspace)
    {
        if (_dataDirectory is null) throw new InvalidOperationException(UiLanguage.Pick("快捷模块还未加载。", "Shortcuts have not loaded."));
        if (!Stores.TryGetValue(workspace, out var store)) Stores[workspace] = store = new StarterModuleStore(_dataDirectory, workspace);
        return store;
    }
    private static void Ensure(StarterWorkspace workspace)
    {
        if (Stored.ContainsKey(workspace)) return;
        // Landing layout can query its items while startup is still connecting
        // services. Show catalog defaults until Initialize supplies a data root.
        if (_dataDirectory is null)
        {
            Stored[workspace] = StarterCatalog.For(workspace);
            Original[workspace] = StarterCatalog.For(workspace);
            Warnings[workspace] = null;
            return;
        }
        Reload(workspace, notify: false);
    }
    private static void Reload(StarterWorkspace workspace, bool notify = true)
    {
        if (_dataDirectory is null)
        {
            Stored[workspace] = Original[workspace] = StarterCatalog.For(workspace);
            Warnings[workspace] = null;
            return;
        }
        var store = Store(workspace); var values = store.Load(out var warning);
        Stored[workspace] = values; Original[workspace] = store.Defaults; Warnings[workspace] = warning;
        if (notify) Changed?.Invoke();
    }
    // All windows share the UI dispatcher and this catalog. Compare each field
    // with the version that opened the editor before committing either form.
    public static (StarterModule Draft, ShortcutFields Conflicts) Merge(
        StarterModule original, StarterModule edited, StarterModule latest)
    {
        if (original.Id != latest.Id || edited.Id != original.Id)
            throw new ArgumentException("Mismatched shortcut identities.");
        var conflicts = ShortcutFields.None;
        string Pick(ShortcutFields field, string before, string draft, string saved)
        {
            if (draft == before) return saved;
            if (before != saved && draft != saved) conflicts |= field;
            return draft;
        }

        var merged = latest with
        {
            Name = Pick(ShortcutFields.Name, original.Name, edited.Name, latest.Name),
            Prompt = Pick(ShortcutFields.Prompt, original.Prompt.ReplaceLineEndings("\n"),
                edited.Prompt.ReplaceLineEndings("\n"), latest.Prompt.ReplaceLineEndings("\n")),
            Action = Pick(ShortcutFields.Action, original.Action, edited.Action, latest.Action)
        };
        return (merged, conflicts);
    }

    public static string DescribeConflict(StarterWorkspace workspace, StarterModule saved, ShortcutFields conflicts)
    {
        var fields = new List<string>();
        if (conflicts.HasFlag(ShortcutFields.Name))
            fields.Add(UiLanguage.Pick("名称：", "Name: ") + saved.Name);
        if (conflicts.HasFlag(ShortcutFields.Prompt))
            fields.Add(UiLanguage.Pick("提示词：", "Prompt: ") + saved.Prompt);
        if (conflicts.HasFlag(ShortcutFields.Action))
        {
            var action = DefaultsFor(workspace).First(item => item.Action == saved.Action);
            fields.Add(UiLanguage.Pick("操作：", "Action: ") + action.Name);
        }
        return UiLanguage.Pick("两处都改了以下内容。当前已保存的版本为", "Both editors changed these fields. Currently saved:")
            + Environment.NewLine + string.Join(Environment.NewLine, fields);
    }

    public static StarterModule Save(StarterWorkspace workspace, string? id, string name, string prompt, string? action = null)
    {
        Ensure(workspace);
        var original = Original[workspace].FirstOrDefault(item => item.Id == id);
        var stored = Stored[workspace].FirstOrDefault(item => item.Id == id);
        if (UiLanguage.IsEnglish && original is not null && stored is not null)
        {
            var displayed = Display(workspace, stored);
            if (name == displayed.Name && stored.Name == original.Name) name = original.Name;
            if (prompt == displayed.Prompt && stored.Prompt == original.Prompt) prompt = original.Prompt;
        }
        StarterModule? result = null;
        Update(workspace, store => result = store.Save(id, name, prompt, action));
        return Display(workspace, result!);
    }
    // Apply translations only to untouched defaults. Saved/custom data stays literal.
    private static StarterModule Display(StarterWorkspace workspace, StarterModule item)
    {
        if (!UiLanguage.IsEnglish) return item;
        if (workspace == StarterWorkspace.Video && StarterCatalog.VideoDefaults.FirstOrDefault(i => i.Id == item.Id) is { } video)
            return item with { Name = item.Name == video.Name ? item.Id switch { "video-prompt" => "Text to video", "video-image" => "Image to video", _ => "First and last frames" } : item.Name };
        if (workspace == StarterWorkspace.Hanhua && StarterCatalog.HanhuaDefaults.FirstOrDefault(i => i.Id == item.Id) is { } hanhua)
            return item with { Name = item.Name == hanhua.Name ? item.Id switch { "hanhua-game" => "Game folder", "hanhua-image" => "Image folder", _ => "Single image" } : item.Name };
        if (workspace == StarterWorkspace.Image && StarterCatalog.ImageDefaults.FirstOrDefault(i => i.Id == item.Id) is { } image)
            return item with { Name = item.Name == image.Name ? item.Id switch
            {
                "image-portrait" => "Realistic portrait",
                "image-anime" => "Anime character",
                _ => "Product hero image"
            } : item.Name,
                Prompt = item.Prompt == image.Prompt ? item.Id switch
                {
                    "image-portrait" => "Realistic portrait photography of one person standing naturally, soft window light, authentic skin texture, 85mm lens, shallow depth of field, high detail.",
                    "image-anime" => "Japanese anime illustration of one character in a layered city street, clean linework, rich light and shadow, clear face and hands, detailed background.",
                    _ => "Professional product hero image, centered subject, clean background, soft studio lighting, clear material details, and balanced negative space."
                } : item.Prompt };
        if (Original.GetValueOrDefault(workspace)?.FirstOrDefault(i => i.Id == item.Id) is not { } original) return item;
        var (name, prompt) = item.Id switch
        {
            "organize" when original.Name == "整理笔记" => ("Organize notes", "Organize these notes using only the source. Put each point under either Key points or Action items. Use Key points for discussions, proposals and progress, even when a person or team is mentioned. Use Action items only for explicit assignments, requests or next steps. Preserve the original action and its object. Include a date or owner only when explicitly linked to that action. Omit missing details."),
            "organize" => ("Continue a novel", "Continue the novel from the passage below. Preserve its existing person, tense, narrative viewpoint, character relationships and voice. Write only the immediately following passage; do not rewrite the source, summarize ahead, or jump to the ending."),
            "polish" => ("Polish draft", "Polish the draft while preserving its meaning and tone. Make only necessary changes to wording and sentence order. Keep who asked or replied to whom, along with all dates, numbers, conditions and degrees of certainty. Do not invent owners, deadlines, reasons or promises, or present plans and requests as decisions or completed actions. Return only the revised text."),
            "compare" when original.Name == "比较方案" => ("Compare options", "Compare these options concisely. Start with a table using their original names as headings. Preserve stated dates and formats. Enter only facts given for that option and mark missing details as ‘Not stated’. Do not fill gaps with assumptions or figures from another option, or treat a partial cost as a total. Then give one sentence per option explaining when to consider it, using only its stated features. Avoid rankings where evidence is missing."),
            "compare" => ("Write a video prompt", "Turn the material below into a ready-to-use video-generation prompt. Start with one coherent shot description covering the subject, action, setting, light, camera movement and duration. Mark unspecified details as optional; do not invent people or brands."),
            _ => (original.Name, original.Prompt)
        };
        return item with { Name = item.Name == original.Name ? name : item.Name, Prompt = item.Prompt == original.Prompt ? prompt : item.Prompt };
    }
    private static void Update(StarterWorkspace workspace, Action<StarterModuleStore> change)
    {
        try { change(Store(workspace)); }
        catch (StarterModuleChangedException)
        {
            // Rebind both views, but never replay a command on the recovered item.
            Reload(workspace);
            throw;
        }
        Reload(workspace);
    }

    public static void Remove(StarterWorkspace workspace, string id) => Update(workspace, store => store.Remove(id));
    public static void Restore(StarterWorkspace workspace, string id) => Update(workspace, store => store.Restore(id));
    public static void SetPinned(StarterWorkspace workspace, string id, bool pinned) => Update(workspace, store => store.SetPinned(id, pinned));
    public static void Move(StarterWorkspace workspace, string id, int delta) => Update(workspace, store => store.Move(id, delta));
    public static void Reorder(StarterWorkspace workspace, IEnumerable<string> ids) => Update(workspace, store => store.Reorder(ids));
}
