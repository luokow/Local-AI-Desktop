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
        var stableKeys = new[] { "chat", "video", "hanhua", "image" };
        Check(WorkspaceIdentity.DefaultKinds.Select(WorkspaceIdentity.Key).SequenceEqual(stableKeys),
            "The four stable workspace IDs must retain their default order");
        foreach (var key in stableKeys)
            Check(WorkspaceIdentity.TryParse(key, out var workspace) && WorkspaceIdentity.Key(workspace) == key,
                $"Persisted workspace ID {key} must round-trip through its identity");
        Check(!WorkspaceIdentity.TryParse("unknown", out _), "Unknown workspace IDs must not become a workspace identity");
        Check(HanhuaGlossary.Import("""{"North":"北方"}""", ".json") == "North = 北方", "JSON glossary import");
        foreach (int mask in Enumerable.Range(0, 16))
        {
            var prefs = new WorkspacePreferences { ChatVisible = (mask & 1) != 0,
                VideoVisible = (mask & 2) != 0, HanhuaVisible = (mask & 4) != 0,
                ImageVisible = (mask & 8) != 0 };
            foreach (var page in new[] { "chat", "video", "hanhua", "image" })
            {
                var result = prefs.Resolve(page);
                Check(mask == 0 ? result is null : prefs.IsVisible(result), "Cannot route to a hidden workspace");
                if (prefs.IsVisible(page)) Check(result == page, "Visible selected page must remain selected");
            }
        }
        var legacyNavigation = new WorkspaceNavigation(" chat ", "video", "hanhua", "hanhua,chat,video").Normalize();
        Check(legacyNavigation.Order == "hanhua,chat,video,image" && legacyNavigation.Alias("image") is null,
            "legacy three-workspace navigation must append image after its saved order");
        var imageNavigation = new WorkspaceNavigation("chat", "video", "hanhua", "image,video,image,unknown", " image studio ").Normalize();
        Check(imageNavigation.Order == "image,video,chat,hanhua" && imageNavigation.Alias("image") == "image studio",
            "image navigation must clean aliases, discard unknown keys, and append missing workspaces");
        Check(imageNavigation.Rename("image", " 画面 ").Alias("image") == "画面"
            && imageNavigation.Rename("image", " ").Alias("image") is null,
            "image aliases must save and clear like the three existing workspaces");
        Check(imageNavigation.Move("image", "chat").Order == "video,chat,image,hanhua"
            && imageNavigation.Move("hanhua", "image").Order == "hanhua,image,video,chat",
            "image navigation must support moving in both directions");
        Check(imageNavigation.ResetOrder().Order == "chat,video,hanhua,image",
            "reset must restore all four navigation entries");
        var sameNameNavigation = new WorkspaceNavigation()
            .Rename("chat", "同名").Rename("video", "同名")
            .Rename("hanhua", "同名").Rename("image", "同名");
        Check(stableKeys.All(key => sameNameNavigation.Alias(key) == "同名"),
            "Each workspace must retain its own same-name alias");
        var root = Directory.CreateTempSubdirectory("workspace-options-");
        try
        {
            var store = new ReadingLayoutStore(Path.Combine(root.FullName, "reading-layout.json"));
            File.WriteAllText(store.Path, """{"BodyFontSize":16,"Workspaces":{"Navigation":{"Chat":"聊天","Order":"video,chat,hanhua"}}}""");
            var reading = store.Load().Preferences;
            Check(reading.Workspaces.ChatVisible && reading.Workspaces.VideoVisible && reading.Workspaces.HanhuaVisible
                && reading.Workspaces.ImageVisible && reading.Workspaces.ImageCtrlEnter,
                "Old layout must expose all workspaces and keep the established image Ctrl+Enter behavior");
            Check(reading.Workspaces.Navigation.Order == "video,chat,hanhua,image"
                && reading.Workspaces.Navigation.Alias("chat") == "聊天" && reading.Workspaces.Navigation.Alias("image") is null,
                "old serialized navigation must retain aliases and append image after the former three entries");
            var prefs = new WorkspacePreferences { RecentCount = 1, ChatCtrlEnter = true, ImageCtrlEnter = false,
                VideoVisible = false, ImageVisible = false, Navigation = imageNavigation }.TogglePin("chat", "older");
            store.Save(reading with { Workspaces = prefs });
            var saved = store.Load().Preferences.Workspaces;
            Check(saved.History("chat", new[] { "newest", "second", "older" }, x => x).SequenceEqual(new[] { "older", "newest" }), "Pins precede unpinned quota");
            Check(!saved.IsPinned("video", "older") && !saved.TogglePin("chat", "older").IsPinned("chat", "older"), "Pins belong to workspace and can be removed");
            var sameIdPins = new WorkspacePreferences();
            foreach (var key in stableKeys) sameIdPins = sameIdPins.TogglePin(key, "same-id");
            Check(stableKeys.All(key => sameIdPins.IsPinned(key, "same-id"))
                && !sameIdPins.TogglePin("chat", "same-id").IsPinned("chat", "same-id")
                && stableKeys.Skip(1).All(key => sameIdPins.TogglePin("chat", "same-id").IsPinned(key, "same-id")),
                "Same session IDs must remain independently owned by all four workspace histories");
            Check(saved.Resolve("video") == "chat" && saved.ChatCtrlEnter && !saved.VideoCtrlEnter
                && !saved.ImageVisible && !saved.ImageCtrlEnter, "Independent shortcuts and visibility persist");
            Check(saved.Navigation.Order == "image,video,chat,hanhua" && saved.Navigation.Alias("image") == "image studio",
                "fourth navigation entry must round-trip through workspace preferences");
            Check(ChatInteractionPolicy.ResolveEnter(true, false, false, saved.ChatCtrlEnter) == ComposerKeyAction.InsertLineBreak, "Enter appends a line in Ctrl+Enter mode");
            Check(ChatInteractionPolicy.ResolveEnter(true, false, true, saved.ChatCtrlEnter) == ComposerKeyAction.Send, "Ctrl+Enter submits in Ctrl+Enter mode");
            Check(ChatInteractionPolicy.ResolveEnter(true, true, true, saved.ChatCtrlEnter) == ComposerKeyAction.InsertLineBreak, "Shift+Enter remains a line break");
            Check(ChatInteractionPolicy.ResolveEnter(true, false, false, saved.VideoCtrlEnter) == ComposerKeyAction.Send, "Other page keeps its original submit behavior");
            Check(ChatInteractionPolicy.ResolveEnter(true, false, true, saved.ImageCtrlEnter) == ComposerKeyAction.Send,
                "Image submit key preference persists independently");
        }
        finally { root.Delete(recursive: true); }
    }
}
