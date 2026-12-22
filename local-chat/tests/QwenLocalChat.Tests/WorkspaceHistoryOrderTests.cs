using QwenLocalChat.Core;

internal static class WorkspaceHistoryOrderTests
{
    public static void Run()
    {
        static void Check(bool value, string message)
        {
            if (!value) throw new InvalidOperationException(message);
        }

        var preferences = new WorkspacePreferences
        {
            RecentCount = 3,
            Pins = ["chat/pinned-first", "chat/pinned-second"]
        };

        string[] Initial() => preferences.History("chat",
            ["fresh", "second", "third", "pinned-first", "pinned-second"], item => item).ToArray();
        Check(Initial().SequenceEqual(["pinned-first", "pinned-second", "fresh", "second", "third"]),
            "pins must stay ahead of the recent quota");

        preferences = preferences.MoveHistoryItem("chat", pinned: false, "third", "fresh",
            ["fresh", "second", "third"]);
        var reordered = preferences.History("chat",
            ["fresh", "second", "third", "pinned-first", "pinned-second"], item => item).ToArray();
        Check(reordered.SequenceEqual(["pinned-first", "pinned-second", "third", "fresh", "second"]),
            "moving a recent item must affect only its own group");

        var down = preferences.MoveHistoryItem("chat", false, "third", "fresh", ["third", "fresh", "second"]);
        Check(down.History("chat", ["fresh", "second", "third"], id => id).SequenceEqual(["fresh", "third", "second"]),
            "moving down must land at the target index");
        Check(preferences.History("chat", ["fresh", "second", "third", "old"], id => id)
            .SequenceEqual(["third", "fresh", "second"]), "old work outside the quota cannot jump to the front");
        var withNewerWork = preferences.History("chat",
            ["newest", "fresh", "second", "third", "pinned-first", "pinned-second"], item => item).ToArray();
        Check(withNewerWork.SequenceEqual(["pinned-first", "pinned-second", "newest", "fresh", "second"]),
            "new recent work must appear before remembered recent positions");

        preferences = preferences.MoveHistoryItem("chat", pinned: true, "pinned-second", "pinned-first",
            ["pinned-first", "pinned-second"]);
        var pinsReordered = preferences.History("chat",
            ["newest", "fresh", "second", "third", "pinned-first", "pinned-second"], item => item).ToArray();
        Check(pinsReordered.Take(2).SequenceEqual(["pinned-second", "pinned-first"]),
            "moving a pin must preserve its pin state and change only pin order");

        var unchanged = preferences.MoveHistoryItem("chat", pinned: false, "pinned-first", "fresh",
            ["newest", "third", "fresh"]);
        Check(unchanged.Equals(preferences), "a stale or cross-group move must be ignored");

        var other = preferences.MoveHistoryItem("video", false, "b", "a", ["a", "b"]);
        var reset = other.ResetHistoryOrder("chat");
        Check(reset.History("chat", ["fresh", "second", "third"], id => id).SequenceEqual(["fresh", "second", "third"])
            && reset.History("video", ["a", "b"], id => id).SequenceEqual(["b", "a"])
            && reset.Pins.SequenceEqual(["chat/pinned-second", "chat/pinned-first"]), "reset only the current recent group");
        var normalized = new WorkspacePreferences { HistoryOrder = ["chat/first", "", "chat/first", "chat/second"] }.Normalize();
        Check(normalized.HistoryOrder.SequenceEqual(["chat/first", "chat/second"]),
            "normalization must preserve first valid rank and remove empty or duplicate ranks");
    }
}
