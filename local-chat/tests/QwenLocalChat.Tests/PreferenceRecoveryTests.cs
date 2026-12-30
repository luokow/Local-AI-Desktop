using System.Text.Json;
using QwenLocalChat.Core;

internal static class PreferenceRecoveryTests
{
    private static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }

    public static void BlockedReads()
    {
        if (!OperatingSystem.IsWindows()) return;
        var root = Directory.CreateTempSubdirectory("local-ai-preferences-");
        try
        {
            // A writer can refuse reads while still permitting a rename. Neither
            // a sharing violation nor a later unlock proves the defaults are safe.
            void Verify(string name, string source, Func<bool> blocked, Action saveFallback, Action reloadAndEdit,
                bool checkFailedBackup = false)
            {
                var path = Path.Combine(root.FullName, name);
                var cases = new List<(string Content, FileShare Share)> { (source, FileShare.Delete), (source, FileShare.None) };
                // Allow parsing a malformed document while denying the backup rename.
                if (checkFailedBackup) cases.Add(("{", FileShare.Read));
                foreach (var (content, share) in cases)
                {
                    File.WriteAllText(path, content);
                    using (File.Open(path, FileMode.Open, FileAccess.Read, share))
                        Check(blocked(), $"{name}: no valid backup was created while locked");
                    Check(File.ReadAllText(path) == content, $"{name}: original moved during read");
                    try
                    {
                        saveFallback();
                        throw new InvalidOperationException($"{name}: accepted a fallback write before reloading");
                    }
                    catch (IOException) { }
                    Check(File.ReadAllText(path) == content, $"{name}: fallback overwrote the original");
                    if (content != source) File.WriteAllText(path, source);
                    reloadAndEdit();
                }
            }

            var settings = new SettingsStore(Path.Combine(root.FullName, "settings.json"));
            Verify("settings.json", """{"startup_page":"video","save_chat_logs":true}""",
                () => settings.Load() is { Warning: not null, CorruptBackupPath: null },
                () => settings.Save(LocalChatSettings.SafeDefaults),
                () =>
                {
                    var loaded = settings.Load().Settings;
                    settings.Save(loaded with { UseMemos = true });
                    Check(new SettingsStore(settings.Path).Load().Settings is { StartupPage: "video", UseMemos: true, SaveChatLogs: true },
                        "settings reload must recover the user's choices before editing");
                }, checkFailedBackup: true);
            var reading = new ReadingLayoutStore(Path.Combine(root.FullName, "reading-layout.json"));
            Verify("reading-layout.json", """
                {"BodyFontSize":21,"VideoInputRatio":0.37,"Workspaces":{"Pins":["chat/a"],"VideoVisible":false}}
                """,
                () => reading.Load() is { Warning: not null, CorruptBackupPath: null },
                () => reading.Save(ReadingLayoutPreferences.SafeDefaults),
                () =>
                {
                    var loaded = reading.Load().Preferences;
                    reading.Save(loaded with { InputFontSize = 19 });
                    var saved = new ReadingLayoutStore(reading.Path).Load().Preferences;
                    Check(saved is { BodyFontSize: 21, InputFontSize: 19, ManualInputRatio: .37, Workspaces.VideoVisible: false }
                        && saved.Workspaces.IsPinned("chat", "a"), "recovered layout must retain legacy height, fonts, pins and visibility");
                }, checkFailedBackup: true);
            var appearance = new AppearanceStore(root.FullName);
            Verify("appearance.json", """{"PaletteId":"orbit","ArtworkId":"coast","ShowArtwork":false}""",
                () => { appearance.Load(out var warning); return warning is not null; },
                () => appearance.Save(new AppearancePreferences()),
                () =>
                {
                    var loaded = appearance.Load(out _);
                    appearance.Save(loaded.WithIcon("folio"));
                    Check(new AppearanceStore(root.FullName).Load(out _) is
                        { PaletteId: "orbit", ArtworkId: "coast", ShowArtwork: false, IconId: "folio" },
                        "recovered theme and hidden artwork must survive an icon change");
                });
            var window = new WindowPlacementStore(Path.Combine(root.FullName, "window-placement.json"));
            Verify("window-placement.json", """{"X":41,"Y":72,"Width":810,"Height":645,"Dpi":120,"IsMaximized":true}""",
                () => window.Load() is null,
                () => window.Save(new WindowPlacementPreferences()),
                () =>
                {
                    var loaded = window.Load() ?? throw new InvalidOperationException("missing normal bounds");
                    window.Save(loaded with { IsMaximized = false });
                    Check(new WindowPlacementStore(window.Path).Load() is
                        { X: 41, Y: 72, Width: 810, Height: 645, Dpi: 120, IsMaximized: false },
                        "recovered normal bounds must survive a presenter change");
                });
            Check(!Directory.EnumerateFiles(root.FullName, "*.corrupt-*").Any()
                && !Directory.EnumerateFiles(root.FullName, "*.tmp").Any(),
                "read locks must not produce corrupt backups or leave temporary files");

            File.WriteAllText(settings.Path, "{");
            var corrupt = settings.Load();
            Check(corrupt.CorruptBackupPath is { } backup && File.ReadAllText(backup) == "{",
                "a real parse failure must still preserve the corrupt document");
            settings.Save(LocalChatSettings.SafeDefaults with { StartupPage = "hanhua" });
            Check(settings.Load().Settings.StartupPage == "hanhua", "a backed-up corrupt file may be replaced");
        }
        finally { root.Delete(recursive: true); }
    }

    public static void LegacyToggles()
    {
        var root = Directory.CreateTempSubdirectory("local-ai-legacy-settings-");
        try
        {
            var path = Path.Combine(root.FullName, "settings.json");
            var store = new SettingsStore(path);
            store.SaveMemoryAndLogSettings(useMemos: true, saveChatLogs: null);
            Check(store.Load().Settings is { UseMemos: true, SaveChatLogs: false },
                "the first toggle must retain the other default");

            // The other client may have saved new preferences while this form was open.
            File.WriteAllText(path, """
                {"use_memos":true,"SAVE_CHAT_LOGS":true,"startup_page":"image","startup_model":"none",
                 "session_sort_mode":"updated","max_history_rounds":17,"future_option":{"keep":3}}
                """);
            store.SaveMemoryAndLogSettings(useMemos: false, saveChatLogs: null);
            Check(new SettingsStore(path).Load().Settings is { UseMemos: false, SaveChatLogs: true,
                StartupPage: "image", StartupModel: "none", SessionSortMode: "updated", MaxHistoryRounds: 17 },
                "turning off memory must not rewrite a newer log choice or reset unrelated settings");
            store.SaveMemoryAndLogSettings(useMemos: null, saveChatLogs: false);
            Check(new SettingsStore(path).Load().Settings is { UseMemos: false, SaveChatLogs: false, StartupPage: "image" },
                "a legacy log toggle must survive restart with the selected workspace");
            using var saved = JsonDocument.Parse(File.ReadAllText(path));
            Check(saved.RootElement.GetProperty("future_option").GetProperty("keep").GetInt32() == 3
                && saved.RootElement.EnumerateObject().Count(p => p.Name.Equals("save_chat_logs", StringComparison.OrdinalIgnoreCase)) == 1,
                "the partial update must keep unknown fields without duplicating differently cased keys");

            File.WriteAllText(path, "{");
            try
            {
                store.SaveMemoryAndLogSettings(useMemos: null, saveChatLogs: true);
                throw new InvalidOperationException("an unreadable document must not be replaced by a toggle");
            }
            catch (JsonException) { }
            Check(File.ReadAllText(path) == "{", "a rejected toggle must leave the existing file in place");
        }
        finally { root.Delete(recursive: true); }
    }
}
