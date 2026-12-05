namespace QwenLocalChat.Core;

public sealed record WorkspacePreferences
{
    public bool ChatVisible { get; init; } = true;
    public bool VideoVisible { get; init; } = true;
    public bool HanhuaVisible { get; init; } = true;
    public bool ChatCtrlEnter { get; init; }
    public bool VideoCtrlEnter { get; init; }
    public int RecentCount { get; init; } = 7;
    public string[] Pins { get; init; } = [];

    public bool Equals(WorkspacePreferences? other) => other is not null
        && (ChatVisible, VideoVisible, HanhuaVisible, ChatCtrlEnter, VideoCtrlEnter, RecentCount)
            == (other.ChatVisible, other.VideoVisible, other.HanhuaVisible, other.ChatCtrlEnter, other.VideoCtrlEnter, other.RecentCount)
        && Pins.SequenceEqual(other.Pins, StringComparer.Ordinal);

    public override int GetHashCode()
    {
        var hash = new HashCode();
        hash.Add((ChatVisible, VideoVisible, HanhuaVisible, ChatCtrlEnter, VideoCtrlEnter, RecentCount));
        foreach (string pin in Pins) hash.Add(pin, StringComparer.Ordinal);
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
        Pins = Pins ?? []
    };

    private static string PinKey(string workspace, string id) => workspace + "/" + id;
    public bool IsPinned(string workspace, string id) => Array.IndexOf(Pins, PinKey(workspace, id)) >= 0;

    public WorkspacePreferences TogglePin(string workspace, string id)
    {
        var key = PinKey(workspace, id);
        return this with { Pins = Pins.Contains(key) ? Pins.Where(pin => pin != key).ToArray() : [.. Pins, key] };
    }

    public IEnumerable<T> History<T>(string workspace, IEnumerable<T> recent, Func<T, string> id)
    {
        var sessions = recent.ToArray();
        return sessions.Where(item => IsPinned(workspace, id(item)))
            .OrderBy(item => Array.IndexOf(Pins, PinKey(workspace, id(item))))
            .Concat(sessions.Where(item => !IsPinned(workspace, id(item))).Take(RecentCount));
    }
}
