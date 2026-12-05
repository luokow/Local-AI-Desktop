using QwenLocalChat.Core;

internal static class WorkspacePreferenceTests
{
    public static void Run()
    {
        static void Check(bool ok, string message)
        {
            if (!ok) throw new InvalidOperationException(message);
        }

        Check(HanhuaGlossary.Import("\"Sea, Wolf\",海狼", ".csv") == "Sea, Wolf = 海狼", "CSV import must preserve quoted commas");
        Check(HanhuaGlossary.Import("""{"North":"北方"}""", ".json") == "North = 北方", "JSON glossary import");
        foreach (int mask in Enumerable.Range(0, 8))
        {
            var prefs = new WorkspacePreferences { ChatVisible = (mask & 1) != 0,
                VideoVisible = (mask & 2) != 0, HanhuaVisible = (mask & 4) != 0 };
            foreach (var page in new[] { "chat", "video", "hanhua" })
            {
                var result = prefs.Resolve(page);
                Check(mask == 0 ? result is null : prefs.IsVisible(result), "Cannot route to a hidden workspace");
                if (prefs.IsVisible(page)) Check(result == page, "Visible selected page must remain selected");
            }
        }
        var root = Directory.CreateTempSubdirectory("workspace-options-");
        try
        {
            var store = new ReadingLayoutStore(Path.Combine(root.FullName, "reading-layout.json"));
            File.WriteAllText(store.Path, """{"BodyFontSize":16}""");
            var reading = store.Load().Preferences;
            Check(reading.Workspaces.ChatVisible && reading.Workspaces.VideoVisible && reading.Workspaces.HanhuaVisible, "Old layout must expose all workspaces");
            var prefs = new WorkspacePreferences { RecentCount = 1, ChatCtrlEnter = true,
                VideoVisible = false }.TogglePin("chat", "older");
            store.Save(reading with { Workspaces = prefs });
            var saved = store.Load().Preferences.Workspaces;
            Check(saved.History("chat", new[] { "newest", "second", "older" }, x => x).SequenceEqual(new[] { "older", "newest" }), "Pins precede unpinned quota");
            Check(!saved.IsPinned("video", "older") && !saved.TogglePin("chat", "older").IsPinned("chat", "older"), "Pins belong to workspace and can be removed");
            Check(saved.Resolve("video") == "chat" && saved.ChatCtrlEnter && !saved.VideoCtrlEnter, "Independent shortcuts and visibility persist");
            Check(ChatInteractionPolicy.ResolveEnter(true, false, false, saved.ChatCtrlEnter) == ComposerKeyAction.InsertLineBreak, "Enter appends a line in Ctrl+Enter mode");
            Check(ChatInteractionPolicy.ResolveEnter(true, false, true, saved.ChatCtrlEnter) == ComposerKeyAction.Send, "Ctrl+Enter submits in Ctrl+Enter mode");
            Check(ChatInteractionPolicy.ResolveEnter(true, true, true, saved.ChatCtrlEnter) == ComposerKeyAction.InsertLineBreak, "Shift+Enter remains a line break");
            Check(ChatInteractionPolicy.ResolveEnter(true, false, false, saved.VideoCtrlEnter) == ComposerKeyAction.Send, "Other page keeps its original submit behavior");
        }
        finally { root.Delete(recursive: true); }
    }
}
