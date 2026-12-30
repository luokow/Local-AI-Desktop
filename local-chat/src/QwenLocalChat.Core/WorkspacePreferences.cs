namespace QwenLocalChat.Core;

public enum WorkspaceKind { Chat, Video, Hanhua, Image }

/// <summary>Stable workspace identities used by persisted navigation and history data.</summary>
public static class WorkspaceIdentity
{
    public const string DefaultOrder = "chat,video,hanhua,image";
    private static readonly Dictionary<string, WorkspaceKind> ByKey =
        Enum.GetValues<WorkspaceKind>().ToDictionary(Key, StringComparer.Ordinal);
    public static IReadOnlyList<WorkspaceKind> DefaultKinds { get; } =
        Array.AsReadOnly(DefaultOrder.Split(',').Select(key => ByKey[key]).ToArray());

    public static string Key(WorkspaceKind workspace) => workspace switch
    {
        WorkspaceKind.Chat => "chat", WorkspaceKind.Video => "video",
        WorkspaceKind.Hanhua => "hanhua", WorkspaceKind.Image => "image",
        _ => throw new ArgumentOutOfRangeException(nameof(workspace))
    };

    public static bool TryParse(string? key, out WorkspaceKind workspace)
    {
        return ByKey.TryGetValue(key ?? string.Empty, out workspace);
    }
}

public sealed record WorkspaceNavigation(
    string? Chat = null,
    string? Video = null,
    string? Hanhua = null,
    string? Order = WorkspaceIdentity.DefaultOrder,
    string? Image = null)
{
    public const string DefaultOrder = WorkspaceIdentity.DefaultOrder;

    private static bool IsKnown(string? key) => WorkspaceIdentity.TryParse(key, out _);
    private static string? Clean(string? value) => string.IsNullOrWhiteSpace(value) ? null : value.Trim();

    public WorkspaceNavigation Normalize()
    {
        var order = new List<WorkspaceKind>();
        foreach (var key in (Order ?? string.Empty).Split(','))
            if (WorkspaceIdentity.TryParse(key, out var workspace) && !order.Contains(workspace)) order.Add(workspace);
        foreach (var workspace in WorkspaceIdentity.DefaultKinds)
            if (!order.Contains(workspace)) order.Add(workspace);
        return this with
        {
            Chat = Clean(Chat), Video = Clean(Video), Hanhua = Clean(Hanhua), Image = Clean(Image),
            Order = string.Join(',', order.Select(WorkspaceIdentity.Key))
        };
    }

    public string[] Keys() => Normalize().Order!.Split(',');

    public string? Alias(string key)
    {
        return WorkspaceIdentity.TryParse(key, out var workspace) ? workspace switch
        {
            WorkspaceKind.Chat => Clean(Chat), WorkspaceKind.Video => Clean(Video),
            WorkspaceKind.Hanhua => Clean(Hanhua), WorkspaceKind.Image => Clean(Image), _ => null
        } : null;
    }

    public WorkspaceNavigation Rename(string key, string? name)
    {
        var normalized = Normalize();
        if (!WorkspaceIdentity.TryParse(key, out var workspace)) return normalized;
        var alias = Clean(name);
        return workspace switch
        {
            WorkspaceKind.Chat => normalized with { Chat = alias },
            WorkspaceKind.Video => normalized with { Video = alias },
            WorkspaceKind.Hanhua => normalized with { Hanhua = alias },
            WorkspaceKind.Image => normalized with { Image = alias }, _ => normalized
        };
    }

    public WorkspaceNavigation Move(string key, string target)
    {
        var normalized = Normalize();
        if (!IsKnown(key) || !IsKnown(target) || key == target) return normalized;
        var order = normalized.Keys().ToList();
        var targetIndex = order.IndexOf(target);
        order.Remove(key);
        order.Insert(targetIndex, key);
        return normalized with { Order = string.Join(',', order) };
    }

    public WorkspaceNavigation ResetOrder() => Normalize() with { Order = DefaultOrder };
}

public sealed record WorkspacePreferences
{
    public bool ChatVisible { get; init; } = true;
    public bool VideoVisible { get; init; } = true;
    public bool HanhuaVisible { get; init; } = true;
    // Image navigation became optional after it had already shipped as an
    // always-visible entry. Keep older reading-layout files usable by default.
    public bool ImageVisible { get; init; } = true;
    public bool ChatCtrlEnter { get; init; }
    public bool VideoCtrlEnter { get; init; }
    // Image generation has always used Ctrl+Enter, so an absent legacy value
    // must retain that behavior instead of changing a submitted prompt's key.
    public bool ImageCtrlEnter { get; init; } = true;
    public int RecentCount { get; init; } = 7;
    public string[] Pins { get; init; } = [];
    /// <summary>Order of recent rows within each workspace. Pinned rows use Pins itself.</summary>
    public string[] HistoryOrder { get; init; } = [];
    public WorkspaceNavigation Navigation { get; init; } = new();

    public bool Equals(WorkspacePreferences? other) => other is not null
        && (ChatVisible, VideoVisible, HanhuaVisible, ImageVisible, ChatCtrlEnter, VideoCtrlEnter, ImageCtrlEnter, RecentCount)
            == (other.ChatVisible, other.VideoVisible, other.HanhuaVisible, other.ImageVisible, other.ChatCtrlEnter, other.VideoCtrlEnter, other.ImageCtrlEnter, other.RecentCount)
        && Pins.SequenceEqual(other.Pins, StringComparer.Ordinal)
        && HistoryOrder.SequenceEqual(other.HistoryOrder, StringComparer.Ordinal)
        && (Navigation ?? new WorkspaceNavigation()).Equals(other.Navigation ?? new WorkspaceNavigation());

    public override int GetHashCode()
    {
        var hash = new HashCode();
        hash.Add((ChatVisible, VideoVisible, HanhuaVisible, ImageVisible, ChatCtrlEnter, VideoCtrlEnter, ImageCtrlEnter, RecentCount));
        foreach (string pin in Pins) hash.Add(pin, StringComparer.Ordinal);
        foreach (string rank in HistoryOrder) hash.Add(rank, StringComparer.Ordinal);
        hash.Add(Navigation ?? new WorkspaceNavigation());
        return hash.ToHashCode();
    }

    public bool IsVisible(string? key) =>
        WorkspaceIdentity.TryParse(key, out var workspace) && IsVisible(workspace);

    private bool IsVisible(WorkspaceKind workspace) => workspace switch
    {
        WorkspaceKind.Chat => ChatVisible, WorkspaceKind.Video => VideoVisible,
        WorkspaceKind.Hanhua => HanhuaVisible, WorkspaceKind.Image => ImageVisible,
        _ => false
    };

    public string? Resolve(string? preferred)
    {
        if (IsVisible(preferred)) return preferred;
        return WorkspaceIdentity.DefaultKinds.Select(WorkspaceIdentity.Key).FirstOrDefault(IsVisible);
    }

    public WorkspacePreferences Normalize() => this with
    {
        RecentCount = Math.Clamp(RecentCount, 0, 30),
        Pins = Pins ?? [],
        HistoryOrder = (HistoryOrder ?? []).Where(rank => !string.IsNullOrWhiteSpace(rank))
            .Distinct(StringComparer.Ordinal).ToArray(),
        Navigation = (Navigation ?? new WorkspaceNavigation()).Normalize()
    };

    private static string PinKey(string workspace, string id) => workspace + "/" + id;
    public bool IsPinned(string workspace, string id) => Array.IndexOf(Pins, PinKey(workspace, id)) >= 0;

    public WorkspacePreferences TogglePin(string workspace, string id)
    {
        var key = PinKey(workspace, id);
        return this with
        {
            Pins = Pins.Contains(key) ? Pins.Where(pin => pin != key).ToArray() : [.. Pins, key],
            HistoryOrder = HistoryOrder.Where(rank => rank != key).ToArray()
        };
    }

    public bool HasHistoryOrder(string workspace) =>
        HistoryOrder.Any(key => key.StartsWith(workspace + "/", StringComparison.Ordinal));

    public WorkspacePreferences ResetHistoryOrder(string workspace) => this with
    {
        HistoryOrder = HistoryOrder.Where(key => !key.StartsWith(workspace + "/", StringComparison.Ordinal)).ToArray()
    };

    public IEnumerable<T> History<T>(string workspace, IEnumerable<T> recent, Func<T, string> id)
    {
        var sessions = recent.ToArray();
        var pinned = sessions.Where(item => IsPinned(workspace, id(item)))
            .OrderBy(item => Array.IndexOf(Pins, PinKey(workspace, id(item))));
        // Limit membership by actual recency first. A previously unseen older session
        // must not be promoted simply because it has no saved position. New rows
        // within the limit sort first (-1), preserving their chronological order.
        var visible = sessions.Where(item => !IsPinned(workspace, id(item))).Take(RecentCount);
        return pinned.Concat(HasHistoryOrder(workspace)
            ? visible.OrderBy(item => Array.IndexOf(HistoryOrder, PinKey(workspace, id(item))))
            : visible);
    }

    public WorkspacePreferences MoveHistoryItem(string workspace, bool pinned, string sourceId, string targetId,
        IEnumerable<string> currentGroupIds)
    {
        if (string.IsNullOrWhiteSpace(sourceId) || string.IsNullOrWhiteSpace(targetId) || sourceId == targetId)
            return this;
        var group = currentGroupIds.Where(id => IsPinned(workspace, id) == pinned)
            .Select(id => PinKey(workspace, id)).Distinct(StringComparer.Ordinal).ToList();
        string source = PinKey(workspace, sourceId), target = PinKey(workspace, targetId);
        if (!group.Contains(source) || !group.Contains(target)) return this;
        var order = pinned ? Pins.ToList() : group;
        int position = order.IndexOf(target);
        order.Remove(source);
        order.Insert(position, source);
        if (pinned) return this with { Pins = order.ToArray() };

        // History() shows unranked newcomers first. Give them slots there,
        // then replace only the slots visible under the current recent count.
        var ranks = order.Except(HistoryOrder, StringComparer.Ordinal).Concat(HistoryOrder)
            .Distinct(StringComparer.Ordinal).ToArray();
        int next = 0;
        for (int i = 0; i < ranks.Length; i++)
            if (order.Contains(ranks[i])) ranks[i] = order[next++];
        return this with { HistoryOrder = ranks };
    }
}
