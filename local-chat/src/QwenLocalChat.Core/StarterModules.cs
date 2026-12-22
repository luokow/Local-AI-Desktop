using System.Text.Json;

namespace QwenLocalChat.Core;

public sealed record StarterModule(string Id, string Name, string Prompt, bool Pinned = false);

public static class StarterCatalog
{
    public static IReadOnlyList<StarterModule> Defaults { get; } = Array.AsReadOnly<StarterModule>(
    [
        new("organize", "续写小说", "请根据下面的前文续写小说。延续已有的人称、时态、叙述视角、人物关系和语气；只写紧接着的下一段，不改写前文，不提前总结或跳到结局。"),
        new("polish", "润色文稿", "请在保留原意和语气的前提下润色下面的文稿，只做必要的措辞和语序调整。保留人称和动作对象，尤其是谁向谁提出请求、谁给谁回复。时间、数字、条件和确定程度都按原文保留。不要补写负责人、期限、原因或承诺，不把计划或请求写成已定或已完成的事。只输出润色后的正文。"),
        new("compare", "写视频提示词", "请把下面的内容写成可直接用于生成视频的提示词。先写一个连贯镜头描述，明确主体、动作、场景、光线、镜头运动和时长；没有给出的信息标为可选，不虚构具体人物或品牌。"),
    ]);

    // Pre-existing libraries persisted only fields that differed from their defaults.
    // The same IDs meant note organization and comparison in those libraries.
    internal static IReadOnlyList<StarterModule> PreviousDefaults { get; } = Array.AsReadOnly<StarterModule>(
    [
        new("organize", "整理笔记", "请只按原文整理下面的笔记。先分清两类，每条只放一处。“要点”记录讨论内容、提议和进展。即使写了人名或团队，讨论了什么、提到什么、正在做什么也归要点。“待办事项”只列原文明确的分工、要求或后续安排，拿不准就放在要点。每条沿用原文的动作和对象。时间和负责人只跟随原文明说的那件事，没写的直接省略，不从相邻条目借用，不推算、不补全。"),
        new("polish", "润色文稿", "请在保留原意和语气的前提下润色下面的文稿，只做必要的措辞和语序调整。保留人称和动作对象，尤其是谁向谁提出请求、谁给谁回复。时间、数字、条件和确定程度都按原文保留。不要补写负责人、期限、原因或承诺，不把计划或请求写成已定或已完成的事。只输出润色后的正文。"),
        new("compare", "比较方案", "请简明比较下面的方案。先列事实表，用原文的方案名称作表头，保留已给的时间和形式。每格只写该方案明确给出的信息，缺失就写“未提及”。不要用常识或另一方案的信息填空，也不要把局部成本当成总成本。表后单列适用条件，每个方案用一句“如果重视……，可考虑……”说明，依据限于该方案已知的特点。资料不足的维度不判断优劣。"),
    ]);

    public static StarterModule? Find(string? id) => Defaults.FirstOrDefault(m => m.Id == id);
}

/// <summary>
/// Unmodified built-in fields follow the shipped catalog, even across upgrades.
/// Saved edits and explicit removals apply only to the referenced module.
/// </summary>
public sealed class StarterModuleStore(string dataDirectory)
{
    private sealed record Edit(string? Name, string? Prompt, bool Removed, bool Pinned = false);
    private sealed record State(int Version, Dictionary<string, Edit> BuiltIns, List<StarterModule> Custom, List<string>? Order = null, bool CreativeDefaults = false);
    private static readonly JsonSerializerOptions Json = new() { WriteIndented = true };
    private string Config => Path.Combine(dataDirectory, "starter-modules.json");

    public IReadOnlyList<StarterModule> Defaults { get; private set; } = StarterCatalog.Defaults;

    private static IReadOnlyList<StarterModule> Catalog(State state)
        => state.CreativeDefaults ? StarterCatalog.Defaults : StarterCatalog.PreviousDefaults;

    public IReadOnlyList<StarterModule> Load(out string? warning)
    {
        warning = null;
        try
        {
            var state = Read();
            Defaults = Catalog(state);
            return Items(state);
        }
        catch (Exception ex) when (ex is JsonException or IOException or UnauthorizedAccessException or ArgumentException)
        {
            warning = $"快捷模块读取失败，暂时显示内置项。原文件已保留。{ex.Message}";
            return Defaults = StarterCatalog.Defaults;
        }
    }

    private State Read()
    {
        string source;
        try { source = File.ReadAllText(Config); }
        catch (Exception ex) when (ex is DirectoryNotFoundException or FileNotFoundException)
        {
            return new(1, [], [], null, CreativeDefaults: true);
        }
        var state = JsonSerializer.Deserialize<State>(source, Json);
        if (state is not { Version: 1, BuiltIns: not null, Custom: not null } ||
            state.BuiltIns.Any(p => p.Value is null) ||
            state.Custom.Any(c => c == null || c.Id?.StartsWith("custom-", StringComparison.Ordinal) != true ||
                !Guid.TryParseExact(c.Id.AsSpan(7), "N", out _)))
            throw new JsonException("快捷模块文件格式无效或版本不兼容。");
        Validate(state);
        return state;
    }

    private static IReadOnlyList<StarterModule> Items(State state)
    {
        var result = new List<StarterModule>();
        foreach (var item in Catalog(state))
        {
            state.BuiltIns.TryGetValue(item.Id, out var edit);
            if (edit?.Removed != true)
                result.Add(new(item.Id, edit?.Name ?? item.Name, edit?.Prompt ?? item.Prompt, edit?.Pinned ?? false));
        }
        result.AddRange(state.Custom);
        var order = state.Order ?? [];
        // A populated order is an explicit manual arrangement.  Without one,
        // user-created shortcuts are the useful starting point, while their
        // creation order and the shipped built-in order remain intact.
        bool hasManualOrder = order.Count > 0;
        return result.OrderByDescending(item => item.Pinned)
            .ThenBy(item =>
            {
                if (hasManualOrder || !state.CreativeDefaults)
                {
                    int index = order.IndexOf(item.Id);
                    return index < 0 ? int.MaxValue : index;
                }
                return item.Id.StartsWith("custom-", StringComparison.Ordinal) ? 0 : 1;
            })
            .ToArray();
    }

    private static void Validate(State state)
    {
        var ids = new HashSet<string>(StringComparer.Ordinal);
        var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var item in Items(state))
        {
            if (!ids.Add(item.Id)) throw new ArgumentException("快捷模块编号重复。");
            if (string.IsNullOrWhiteSpace(item.Name)) throw new ArgumentException("请填写模块名称。");
            if (item.Name.Any(char.IsControl)) throw new ArgumentException("模块名称需要写在同一行。");
            if (!names.Add(item.Name.Trim())) throw new ArgumentException($"已有名为「{item.Name}」的模块，请先换个名称。");
            if (string.IsNullOrWhiteSpace(item.Prompt)) throw new ArgumentException("请填写提示词。");
        }
    }

    public StarterModule Save(string? id, string name, string prompt)
    {
        var state = Read();
        if (id is not null && !Items(state).Any(i => i.Id == id))
            throw new ArgumentException("该模块已移除，请重新选择。");
        var existing = id is null ? null : Items(state).FirstOrDefault(item => item.Id == id);
        var saved = new StarterModule(id ?? "custom-" + Guid.NewGuid().ToString("N"),
            name?.Trim() ?? "", NormalizeLines(prompt ?? ""), existing?.Pinned ?? false);
        if (id is null) state.Custom.Add(saved);
        else if (Catalog(state).FirstOrDefault(i => i.Id == id) is { } original)
        {
            if (original == saved) state.BuiltIns.Remove(id);
            else state.BuiltIns[id] = new(saved.Name == original.Name ? null : saved.Name,
                saved.Prompt == original.Prompt ? null : saved.Prompt, false, saved.Pinned);
        }
        else state.Custom[state.Custom.FindIndex(i => i.Id == id)] = saved;
        Write(state);
        return saved;
    }

    public void SetPinned(string id, bool pinned)
    {
        var state = Read();
        var item = Items(state).FirstOrDefault(candidate => candidate.Id == id)
            ?? throw new ArgumentException("该模块已移除，请重新选择。");
        SaveInState(state, item with { Pinned = pinned });
        Write(state);
    }

    public void Move(string id, int delta)
    {
        var state = Read();
        var items = Items(state).ToList();
        var index = items.FindIndex(item => item.Id == id);
        if (index < 0) throw new ArgumentException("该模块已移除，请重新选择。");
        var destination = Math.Clamp(index + delta, 0, items.Count - 1);
        if (destination == index) return;
        (items[index], items[destination]) = (items[destination], items[index]);
        state = state with { Order = items.Select(item => item.Id).ToList() };
        Write(state);
    }

    public void Reorder(IEnumerable<string> ids)
    {
        var state = Read();
        var items = Items(state);
        var requested = (ids ?? []).Distinct(StringComparer.Ordinal).ToList();
        if (requested.Count != items.Count || requested.Except(items.Select(item => item.Id), StringComparer.Ordinal).Any())
            throw new ArgumentException("快捷模块排序不完整。");
        // Pinning defines the two display groups even if a drag crossed their boundary.
        var byId = items.ToDictionary(item => item.Id, StringComparer.Ordinal);
        state = state with { Order = requested.Where(id => byId[id].Pinned).Concat(requested.Where(id => !byId[id].Pinned)).ToList() };
        Write(state);
    }

    private static void SaveInState(State state, StarterModule saved)
    {
        if (Catalog(state).FirstOrDefault(i => i.Id == saved.Id) is { } original)
            state.BuiltIns[saved.Id] = new(saved.Name == original.Name ? null : saved.Name,
                saved.Prompt == original.Prompt ? null : saved.Prompt, false, saved.Pinned);
        else state.Custom[state.Custom.FindIndex(item => item.Id == saved.Id)] = saved;
    }

    private static string NormalizeLines(string prompt) => prompt.Replace("\r\n", "\n").Replace('\r', '\n');

    public void Remove(string id)
    {
        var state = Read();
        if (StarterCatalog.Find(id) is not null) state.BuiltIns[id] = new(null, null, true);
        else if (state.Custom.RemoveAll(i => i.Id == id) == 0)
            throw new ArgumentException("该模块已移除，请重新选择。");
        Write(state);
    }

    public void Restore(string builtinId)
    {
        if (StarterCatalog.Find(builtinId) is null) throw new ArgumentException("只能恢复内置模块。");
        var state = Read();
        state.BuiltIns.Remove(builtinId);
        Write(state);
    }

    private void Write(State state)
    {
        Validate(state);
        Directory.CreateDirectory(dataDirectory);
        var temp = Config + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            File.WriteAllText(temp, JsonSerializer.Serialize(state, Json));
            File.Move(temp, Config, overwrite: true);
        }
        finally { if (File.Exists(temp)) File.Delete(temp); }
    }
}
