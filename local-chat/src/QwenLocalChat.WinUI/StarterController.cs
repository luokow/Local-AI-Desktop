using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

internal static class StarterController
{
    private static StarterModuleStore? _store;
    private static StarterModuleStore Store => _store ?? throw new InvalidOperationException("快捷模块还未加载。");
    public static IReadOnlyList<StarterModule> Items { get; private set; } = StarterCatalog.Defaults;
    public static string? Warning { get; private set; }
    public static event Action? Changed;

    public static void Initialize(string root)
    {
        _store = new StarterModuleStore(Path.Combine(root, "data"));
        Reload();
    }

    private static void Reload()
    {
        Items = Store.Load(out var warning);
        Warning = warning;
        Changed?.Invoke();
    }

    public static StarterModule Save(string? id, string name, string prompt)
    {
        var result = Store.Save(id, name, prompt);
        Reload();
        return result;
    }

    public static void Remove(string id) { Store.Remove(id); Reload(); }
    public static void Restore(string builtinId) { Store.Restore(builtinId); Reload(); }
    public static void SetPinned(string id, bool pinned) { Store.SetPinned(id, pinned); Reload(); }
    public static void Move(string id, int delta) { Store.Move(id, delta); Reload(); }
    public static void Reorder(IEnumerable<string> ids) { Store.Reorder(ids); Reload(); }
}
