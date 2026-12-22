using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

internal static class StarterController
{
    private static StarterModuleStore? _store;
    private static StarterModuleStore Store => _store ?? throw new InvalidOperationException(UiLanguage.Pick("快捷模块还未加载。", "Shortcuts have not loaded."));
    private static IReadOnlyList<StarterModule> Originals => _store?.Defaults ?? StarterCatalog.Defaults;
    private static StarterModule? OriginalFor(string? id) => Originals.FirstOrDefault(item => item.Id == id);
    public static IReadOnlyList<StarterModule> Defaults => Originals.Select(Display).ToArray();
    public static StarterModule? DefaultFor(string id) => OriginalFor(id) is { } item ? Display(item) : null;
    private static IReadOnlyList<StarterModule> _stored = StarterCatalog.Defaults;
    public static IReadOnlyList<StarterModule> Items { get; private set; } = Defaults;
    public static string? Warning { get; private set; }
    public static event Action? Changed;

    public static void Initialize(string root)
    {
        _store = new StarterModuleStore(Path.Combine(root, "data"));
        Reload();
    }

    private static void Reload()
    {
        _stored = Store.Load(out var warning);
        Items = _stored.Select(Display).ToArray();
        Warning = warning;
        Changed?.Invoke();
    }

    public static StarterModule Save(string? id, string name, string prompt)
    {
        if (UiLanguage.IsEnglish && OriginalFor(id) is { } original
            && _stored.FirstOrDefault(item => item.Id == id) is { } stored)
        {
            var displayed = Display(stored);
            if (name == displayed.Name && stored.Name == original.Name) name = original.Name;
            if (prompt == displayed.Prompt && stored.Prompt == original.Prompt) prompt = original.Prompt;
        }
        var result = Store.Save(id, name, prompt);
        Reload();
        return Display(result);
    }

    // Apply translations only to the untouched fields of shipped shortcuts.
    // User prompts, including prompts with the same name on a custom ID, are data.
    private static StarterModule Display(StarterModule item)
    {
        if (!UiLanguage.IsEnglish || OriginalFor(item.Id) is not { } original) return item;
        var (name, prompt) = item.Id switch
        {
            "organize" when original.Name == "整理笔记" => ("Organize notes", "Organize these notes using only the source. Put each point under either Key points or Action items. Use Key points for discussions, proposals and progress, even when a person or team is mentioned. Use Action items only for explicit assignments, requests or next steps. Preserve the original action and its object. Include a date or owner only when explicitly linked to that action. Omit missing details."),
            "organize" => ("Continue a novel", "Continue the novel from the passage below. Preserve its existing person, tense, narrative viewpoint, character relationships and voice. Write only the immediately following passage; do not rewrite the source, summarize ahead, or jump to the ending."),
            "polish" => ("Polish draft", "Polish the draft while preserving its meaning and tone. Make only necessary changes to wording and sentence order. Keep who asked or replied to whom, along with all dates, numbers, conditions and degrees of certainty. Do not invent owners, deadlines, reasons or promises, or present plans and requests as decisions or completed actions. Return only the revised text."),
            "compare" when original.Name == "比较方案" => ("Compare options", "Compare these options concisely. Start with a table using their original names as headings. Preserve stated dates and formats. Enter only facts given for that option and mark missing details as ‘Not stated’. Do not fill gaps with assumptions or figures from another option, or treat a partial cost as a total. Then give one sentence per option explaining when to consider it, using only its stated features. Avoid rankings where evidence is missing."),
            "compare" => ("Write a video prompt", "Turn the material below into a ready-to-use video-generation prompt. Start with one coherent shot description covering the subject, action, setting, light, camera movement and duration. Mark unspecified details as optional; do not invent people or brands."),
            _ => (original.Name, original.Prompt)
        };
        return item with { Name = item.Name == original.Name ? name : item.Name,
                           Prompt = item.Prompt == original.Prompt ? prompt : item.Prompt };
    }

    public static void Remove(string id) { Store.Remove(id); Reload(); }
    public static void Restore(string builtinId) { Store.Restore(builtinId); Reload(); }
    public static void SetPinned(string id, bool pinned) { Store.SetPinned(id, pinned); Reload(); }
    public static void Move(string id, int delta) { Store.Move(id, delta); Reload(); }
    public static void Reorder(IEnumerable<string> ids) { Store.Reorder(ids); Reload(); }
}
