using System.Text.Json;
using System.Text.Json.Serialization.Metadata;

namespace QwenLocalChat.Core;

public enum StarterWorkspace { Chat, Video, Hanhua, Image }

/// <summary>Existing chat shortcuts without an action insert a prompt.</summary>
public sealed record StarterModule(string Id, string Name, string Prompt, bool Pinned = false, string Action = "prompt");

public static class StarterCatalog
{
    public static IReadOnlyList<StarterModule> Defaults => ChatDefaults;
    public static IReadOnlyList<StarterModule> ChatDefaults { get; } = Array.AsReadOnly<StarterModule>(
    [
        new("organize", "续写小说", "请根据下面的前文续写小说。延续已有的人称、时态、叙述视角、人物关系和语气；只写紧接着的下一段，不改写前文，不提前总结或跳到结局。"),
        new("polish", "润色文稿", "请在保留原意和语气的前提下润色下面的文稿，只做必要的措辞和语序调整。保留人称和动作对象，尤其是谁向谁提出请求、谁给谁回复。时间、数字、条件和确定程度都按原文保留。不要补写负责人、期限、原因或承诺，不把计划或请求写成已定或已完成的事。只输出润色后的正文。"),
        new("compare", "写视频提示词", "请把下面的内容写成可直接用于生成视频的提示词。先写一个连贯镜头描述，明确主体、动作、场景、光线、镜头运动和时长；没有给出的信息标为可选，不虚构具体人物或品牌。"),
    ]);
    public static IReadOnlyList<StarterModule> VideoDefaults { get; } = Array.AsReadOnly<StarterModule>(
    [ new("video-prompt", "文生视频", "", Action: "video-prompt"), new("video-image", "图生视频", "", Action: "video-image"), new("video-frames", "首尾帧", "", Action: "video-frames") ]);
    public static IReadOnlyList<StarterModule> HanhuaDefaults { get; } = Array.AsReadOnly<StarterModule>(
    [ new("hanhua-game", "游戏目录", "", Action: "hanhua-game"), new("hanhua-image", "图片目录", "", Action: "hanhua-image"), new("hanhua-single-image", "单张图片", "", Action: "hanhua-single-image") ]);
    public static IReadOnlyList<StarterModule> ImageDefaults { get; } = Array.AsReadOnly<StarterModule>(
    [
        new("image-portrait", "写实肖像", "写实人像摄影，一位人物自然站立，柔和窗光，皮肤纹理真实，85mm 镜头，浅景深，高细节。"),
        new("image-anime", "动漫角色", "日系动漫插画，一位角色在有层次的城市街景中，干净线稿，丰富光影，清晰五官和手部，细节背景。"),
        new("image-product", "商品主图", "专业商品主图，主体居中，干净背景，柔和棚拍光线，清晰材质细节，留出适量留白。"),
    ]);

    // Existing chat libraries lack CreativeDefaults; retain their former meanings forever.
    internal static IReadOnlyList<StarterModule> PreviousChatDefaults { get; } = Array.AsReadOnly<StarterModule>(
    [
        new("organize", "整理笔记", "请只按原文整理下面的笔记。先分清两类，每条只放一处。“要点”记录讨论内容、提议和进展。即使写了人名或团队，讨论了什么、提到什么、正在做什么也归要点。“待办事项”只列原文明确的分工、要求或后续安排，拿不准就放在要点。每条沿用原文的动作和对象。时间和负责人只跟随原文明说的那件事，没写的直接省略，不从相邻条目借用，不推算、不补全。"),
        new("polish", "润色文稿", "请在保留原意和语气的前提下润色下面的文稿，只做必要的措辞和语序调整。保留人称和动作对象，尤其是谁向谁提出请求、谁给谁回复。时间、数字、条件和确定程度都按原文保留。不要补写负责人、期限、原因或承诺，不把计划或请求写成已定或已完成的事。只输出润色后的正文。"),
        new("compare", "比较方案", "请简明比较下面的方案。先列事实表，用原文的方案名称作表头，保留已给的时间和形式。每格只写该方案明确给出的信息，缺失就写“未提及”。不要用常识或另一方案的信息填空，也不要把局部成本当成总成本。表后单列适用条件，每个方案用一句“如果重视……，可考虑……”说明，依据限于该方案已知的特点。资料不足的维度不判断优劣。"),
    ]);
    public static IReadOnlyList<StarterModule> For(StarterWorkspace workspace) => workspace switch
    {
        StarterWorkspace.Video => VideoDefaults,
        StarterWorkspace.Hanhua => HanhuaDefaults,
        StarterWorkspace.Image => ImageDefaults,
        _ => ChatDefaults
    };
    public static StarterModule? Find(string? id) => ChatDefaults.FirstOrDefault(m => m.Id == id);
}

public sealed class StarterModuleChangedException()
    : IOException("快捷模块已变化，请重新选择。 / This shortcut changed. Select it again.") { }

public sealed class StarterModuleStore(string dataDirectory, StarterWorkspace workspace = StarterWorkspace.Chat)
{
    private sealed record Edit(string? Name, string? Prompt, bool Removed, bool Pinned = false, string? Action = null);
    private sealed record State(int Version, Dictionary<string, Edit> BuiltIns, List<StarterModule> Custom, List<string>? Order = null, bool CreativeDefaults = false);
    private static readonly JsonSerializerOptions Json = CreateOptions();

    private static JsonSerializerOptions CreateOptions()
    {
        // Existing chat libraries have no action field. Keep their wire format
        // both for custom entries and for overrides of built-in entries.
        var resolver = new DefaultJsonTypeInfoResolver();
        resolver.Modifiers.Add(type =>
        {
            if (type.Type != typeof(StarterModule) && type.Type != typeof(Edit)) return;
            type.Properties.Single(p => p.Name == nameof(StarterModule.Action)).ShouldSerialize =
                (_, action) => action is string value && value != "prompt";
        });
        return new JsonSerializerOptions { WriteIndented = true, TypeInfoResolver = resolver };
    }
    private string Config => Path.Combine(dataDirectory, workspace switch
    {
        StarterWorkspace.Video => "video-starter-modules.json",
        StarterWorkspace.Hanhua => "hanhua-starter-modules.json",
        StarterWorkspace.Image => "image-starter-modules.json",
        _ => "starter-modules.json"
    });
    public IReadOnlyList<StarterModule> Defaults { get; private set; } = StarterCatalog.For(workspace);
    public bool ShowingFallback { get; private set; }
    private IReadOnlyList<StarterModule> Catalog(State state) => workspace == StarterWorkspace.Chat && !state.CreativeDefaults ? StarterCatalog.PreviousChatDefaults : StarterCatalog.For(workspace);

    public IReadOnlyList<StarterModule> Load(out string? warning)
    {
        warning = null;
        try
        {
            var state = Read();
            Defaults = Catalog(state);
            ShowingFallback = false;
            return Items(state);
        }
        catch (Exception ex) when (ex is JsonException or IOException or UnauthorizedAccessException or ArgumentException)
        {
            warning = $"快捷模块读取失败，暂时显示内置项。原文件已保留。{ex.Message}";
            ShowingFallback = true;
            return Defaults = StarterCatalog.For(workspace);
        }
    }
    private State Read()
    {
        var data = PresetFile.ReadBytes(Config);
        if (data is null) return new(1, [], [], null, true);
        string source;
        try { source = PresetFile.Decode(data); }
        catch (System.Text.DecoderFallbackException error)
        {
            throw new IOException("快捷模块文件编码无效。", error);
        }
        var state = JsonSerializer.Deserialize<State>(source, Json);
        if (state is not { Version: 1, BuiltIns: not null, Custom: not null }
            || state.BuiltIns.Any(pair => pair.Value is null)
            || state.Custom.Any(item => item == null
                || item.Id?.StartsWith("custom-", StringComparison.Ordinal) != true
                || !Guid.TryParseExact(item.Id.AsSpan(7), "N", out _)))
            throw new JsonException("快捷模块文件格式无效或版本不兼容。");

        Validate(state);
        return state;
    }
    private IReadOnlyList<StarterModule> Items(State state)
    {
        var result = new List<StarterModule>();
        foreach (var item in Catalog(state))
        {
            state.BuiltIns.TryGetValue(item.Id, out var edit);
            if (edit?.Removed == true) continue;
            result.Add(item with
            {
                Name = edit?.Name ?? item.Name,
                Prompt = edit?.Prompt ?? item.Prompt,
                Pinned = edit?.Pinned ?? false,
                Action = edit?.Action ?? item.Action,
            });
        }

        result.AddRange(state.Custom);
        var order = state.Order ?? [];
        bool hasManualOrder = order.Count > 0;
        return result.OrderByDescending(item => item.Pinned)
            .ThenBy(item =>
            {
                if (hasManualOrder || workspace == StarterWorkspace.Chat && !state.CreativeDefaults)
                {
                    var index = order.IndexOf(item.Id);
                    return index < 0 ? int.MaxValue : index;
                }
                return item.Id.StartsWith("custom-", StringComparison.Ordinal) ? 0 : 1;
            })
            .ToArray();
    }
    private void Validate(State state)
    {
        var ids = new HashSet<string>(StringComparer.Ordinal);
        var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var item in Items(state))
        {
            if (!ids.Add(item.Id)) throw new ArgumentException("快捷模块编号重复。");
            if (string.IsNullOrWhiteSpace(item.Name)) throw new ArgumentException("请填写模块名称。");
            if (item.Name.Any(char.IsControl)) throw new ArgumentException("模块名称需要写在同一行。");
            if (!names.Add(item.Name.Trim())) throw new ArgumentException($"已有名为「{item.Name}」的模块，请先换个名称。");
            if (!AllowedActions().Contains(item.Action, StringComparer.Ordinal)) throw new ArgumentException("该快捷动作不属于当前工作区。");
            if (workspace is (StarterWorkspace.Chat or StarterWorkspace.Image) && string.IsNullOrWhiteSpace(item.Prompt)) throw new ArgumentException("请填写提示词。");
        }
    }
    private IReadOnlyList<string> AllowedActions() => workspace switch
    {
        StarterWorkspace.Video => ["video-prompt", "video-image", "video-frames"],
        StarterWorkspace.Hanhua => ["hanhua-game", "hanhua-image", "hanhua-single-image"],
        _ => ["prompt"]
    };
    private State ReadForChange(string? id, bool restoring = false)
    {
        var state = Read();
        // A temporary default can share its ID with a different legacy entry.
        // Compare the target on the very state we will write, until the caller
        // actually reloads the library. Other shortcuts may have changed safely.
        if (ShowingFallback && id is not null)
        {
            var shown = Defaults.FirstOrDefault(item => item.Id == id);
            if (shown is null || !Items(state).Contains(shown) || (restoring && !Catalog(state).Contains(shown)))
                throw new StarterModuleChangedException();
        }
        return state;
    }

    public StarterModule Save(string? id, string name, string prompt, string? action = null)
    {
        var state = ReadForChange(id);
        var existing = id is null ? null : Items(state).FirstOrDefault(item => item.Id == id);
        if (id is not null && existing is null)
            throw new ArgumentException("该模块已移除，请重新选择。");
        var savedAction = action ?? existing?.Action ?? AllowedActions()[0];
        if (!AllowedActions().Contains(savedAction, StringComparer.Ordinal)) throw new ArgumentException("该快捷动作不属于当前工作区。");
        var saved = new StarterModule(id ?? "custom-" + Guid.NewGuid().ToString("N"), name?.Trim() ?? "", NormalizeLines(prompt ?? ""), existing?.Pinned ?? false, savedAction);
        if (id is null) state.Custom.Add(saved);
        else SaveInState(state, saved);
        Write(state);
        return saved;
    }

    public void SetPinned(string id, bool pinned)
    {
        var state = ReadForChange(id);
        var item = Items(state).FirstOrDefault(item => item.Id == id)
            ?? throw new ArgumentException("该模块已移除，请重新选择。");
        SaveInState(state, item with { Pinned = pinned });
        Write(state);
    }

    public void Move(string id, int delta)
    {
        var state = ReadForChange(id);
        var items = Items(state).ToList();
        var index = items.FindIndex(item => item.Id == id);
        if (index < 0) throw new ArgumentException("该模块已移除，请重新选择。");
        // The home page always renders pinned and unpinned shortcuts as two
        // groups. Reordering must use those same neighbours; otherwise a
        // seemingly blocked move can change the hidden order revealed later
        // when a shortcut is unpinned.
        var group = items.Where(item => item.Pinned == items[index].Pinned).ToList();
        var groupIndex = group.FindIndex(item => item.Id == id);
        var destinationInGroup = Math.Clamp(groupIndex + delta, 0, group.Count - 1);
        if (ShowingFallback)
        {
            // ReadForChange matched the selected item. Compare its neighbours
            // relative to it, since unrelated items can shift the whole range.
            static List<StarterModule> Affected(List<StarterModule> list, int from, int to) =>
                list.GetRange(Math.Min(from, to), Math.Abs(to - from) + 1);

            var shown = Defaults.Where(item => item.Pinned == items[index].Pinned).ToList();
            var shownIndex = shown.IndexOf(items[index]);
            var shownDestination = Math.Clamp(shownIndex + delta, 0, shown.Count - 1);
            if (!Affected(shown, shownIndex, shownDestination)
                .SequenceEqual(Affected(group, groupIndex, destinationInGroup)))
                throw new StarterModuleChangedException();
        }
        if (destinationInGroup == groupIndex) return;
        var destination = items.FindIndex(item => item.Id == group[destinationInGroup].Id);
        var moved = items[index];
        items.RemoveAt(index);
        items.Insert(destination, moved);
        Write(state with { Order = items.Select(item => item.Id).ToList() });
    }

    public void Reorder(IEnumerable<string> ids)
    {
        var state = Read();
        var items = Items(state);
        var requested = (ids ?? []).Distinct(StringComparer.Ordinal).ToList();
        // A drag replaces the complete order. Require the same starting slots
        // and check the contents only of shortcuts that would change slots.
        if (ShowingFallback && (!items.Select(item => item.Id).SequenceEqual(Defaults.Select(item => item.Id))
            || items.Where((item, index) => item.Id != requested.ElementAtOrDefault(index) && item != Defaults[index]).Any()))
            throw new StarterModuleChangedException();
        if (requested.Count != items.Count || requested.Except(items.Select(item => item.Id), StringComparer.Ordinal).Any())
            throw new ArgumentException("快捷模块排序不完整。");

        // Regrouping a drag across the boundary can still move the dragged
        // item to the far end of its original group. Reject the entire move.
        var byId = items.ToDictionary(item => item.Id, StringComparer.Ordinal);
        var effectiveOrder = requested.Where(id => byId[id].Pinned)
            .Concat(requested.Where(id => !byId[id].Pinned)).ToList();
        if (!requested.SequenceEqual(effectiveOrder) || items.Select(item => item.Id).SequenceEqual(effectiveOrder)) return;
        Write(state with { Order = effectiveOrder });
    }
    private void SaveInState(State state, StarterModule saved)
    {
        if (Catalog(state).FirstOrDefault(i => i.Id == saved.Id) is { } original)
        {
            if (original == saved)
            {
                state.BuiltIns.Remove(saved.Id);
            }
            else
            {
                state.BuiltIns[saved.Id] = new(
                    saved.Name == original.Name ? null : saved.Name,
                    saved.Prompt == original.Prompt ? null : saved.Prompt,
                    Removed: false,
                    Pinned: saved.Pinned,
                    Action: saved.Action == original.Action ? null : saved.Action);
            }
        }
        else state.Custom[state.Custom.FindIndex(i => i.Id == saved.Id)] = saved;
    }

    public void Remove(string id)
    {
        var state = ReadForChange(id);
        if (Catalog(state).Any(item => item.Id == id))
        {
            state.BuiltIns[id] = new(null, null, Removed: true);
        }
        else if (state.Custom.RemoveAll(item => item.Id == id) == 0)
        {
            throw new ArgumentException("该模块已移除，请重新选择。");
        }
        Write(state);
    }

    public void Restore(string builtinId)
    {
        var state = ReadForChange(builtinId, restoring: true);
        if (!Catalog(state).Any(item => item.Id == builtinId))
            throw new ArgumentException("只能恢复内置模块。");
        state.BuiltIns.Remove(builtinId);
        Write(state);
    }

    private static string NormalizeLines(string prompt) => prompt.Replace("\r\n", "\n").Replace('\r', '\n');

    private void Write(State state)
    {
        Validate(state);
        Directory.CreateDirectory(dataDirectory);
        AtomicTextFile.Write(Config, JsonSerializer.Serialize(state, Json));
    }
}
