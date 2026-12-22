namespace QwenLocalChat.Core;

public sealed record WorkspaceNavigation(
    string? Chat = null,
    string? Video = null,
    string? Hanhua = null,
    string? Order = "chat,video,hanhua")
{
    public const string DefaultOrder = "chat,video,hanhua";
    private static readonly string[] DefaultKeys = ["chat", "video", "hanhua"];

    private static bool IsKnown(string? key) => DefaultKeys.Contains(key, StringComparer.Ordinal);
    private static string? Clean(string? value) => string.IsNullOrWhiteSpace(value) ? null : value.Trim();

    public WorkspaceNavigation Normalize()
    {
        var order = new List<string>();
        foreach (var key in (Order ?? string.Empty).Split(','))
            if (IsKnown(key) && !order.Contains(key, StringComparer.Ordinal)) order.Add(key);
        foreach (var key in DefaultKeys)
            if (!order.Contains(key, StringComparer.Ordinal)) order.Add(key);
        return this with { Chat = Clean(Chat), Video = Clean(Video), Hanhua = Clean(Hanhua), Order = string.Join(',', order) };
    }

    public string[] Keys() => Normalize().Order!.Split(',');

    public string? Alias(string key)
    {
        return key switch { "chat" => Clean(Chat), "video" => Clean(Video), "hanhua" => Clean(Hanhua), _ => null };
    }

    public WorkspaceNavigation Rename(string key, string? name)
    {
        var normalized = Normalize();
        if (!IsKnown(key)) return normalized;
        var alias = Clean(name);
        return key switch { "chat" => normalized with { Chat = alias }, "video" => normalized with { Video = alias }, _ => normalized with { Hanhua = alias } };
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
    public bool ChatCtrlEnter { get; init; }
    public bool VideoCtrlEnter { get; init; }
    public int RecentCount { get; init; } = 7;
    public string[] Pins { get; init; } = [];
    /// <summary>Order of recent rows within each workspace. Pinned rows use Pins itself.</summary>
    public string[] HistoryOrder { get; init; } = [];
    public WorkspaceNavigation Navigation { get; init; } = new();

    public bool Equals(WorkspacePreferences? other) => other is not null
        && (ChatVisible, VideoVisible, HanhuaVisible, ChatCtrlEnter, VideoCtrlEnter, RecentCount)
            == (other.ChatVisible, other.VideoVisible, other.HanhuaVisible, other.ChatCtrlEnter, other.VideoCtrlEnter, other.RecentCount)
        && Pins.SequenceEqual(other.Pins, StringComparer.Ordinal)
        && HistoryOrder.SequenceEqual(other.HistoryOrder, StringComparer.Ordinal)
        && (Navigation ?? new WorkspaceNavigation()).Equals(other.Navigation ?? new WorkspaceNavigation());

    public override int GetHashCode()
    {
        var hash = new HashCode();
        hash.Add((ChatVisible, VideoVisible, HanhuaVisible, ChatCtrlEnter, VideoCtrlEnter, RecentCount));
        foreach (string pin in Pins) hash.Add(pin, StringComparer.Ordinal);
        foreach (string rank in HistoryOrder) hash.Add(rank, StringComparer.Ordinal);
        hash.Add(Navigation ?? new WorkspaceNavigation());
        return hash.ToHashCode();
    }

    public bool IsVisible(string? key) => key switch
    {
        "chat" => ChatVisible, "video" => VideoVisible, "hanhua" => HanhuaVisible, _ => false
    };

    public string? Resolve(string? preferred)
    {
        if (IsVisible(preferred)) return preferred;
        if (ChatVisible) return "chat";
        if (VideoVisible) return "video";
        return HanhuaVisible ? "hanhua" : null;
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
        return pinned ? this with { Pins = order.ToArray() }
            : this with { HistoryOrder = [.. ResetHistoryOrder(workspace).HistoryOrder, .. order] };
    }
}
