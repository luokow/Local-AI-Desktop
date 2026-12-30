using System.Text.Json;
using QwenLocalChat.Core;

internal static class VideoChatTransferRegressionTests
{
    public static void PersistsSourceWithoutChangingExistingVideoAndClearsIt()
    {
        var folder = Directory.CreateTempSubdirectory("video-chat-transfer-");
        try
        {
            var path = Path.Combine(folder.FullName, "video-sessions.json");
            var store = new VideoSessionStore(path);
            var workspace = new VideoSessionWorkspace();
            var old = workspace.EnsureBootstrap();
            old.DraftPrompt = "原视频草稿";
            old.LastOutputPath = "old.mp4";
            old.ReferenceImagePaths = ["old-reference.png"];
            old.JobOverrides = new VideoGenerationOverrides { DurationSeconds = 8, AutomaticDuration = false };
            store.Save(workspace);
            var before = File.ReadAllBytes(path);
            var blocked = new IOException("destination refused");
            foreach (var failure in new[] { "prepare", "link", "save" })
            {
                try
                {
                    workspace.CreateTransferredDraft(
                        draft =>
                        {
                            draft.DraftPrompt = "未交付";
                            if (failure == "prepare") throw blocked;
                        },
                        () => throw blocked,
                        (id, save) =>
                        {
                            Check(id != old.Id && workspace.Active.Id == id, "link must refer to the new draft");
                            if (failure == "link") throw blocked;
                            save();
                        });
                    throw new Exception("A rejected transfer was reported as saved.");
                }
                catch (IOException e) when (ReferenceEquals(e, blocked)) { }
                Check(workspace.Sessions.Count == 1 && ReferenceEquals(workspace.Active, old)
                    && before.SequenceEqual(File.ReadAllBytes(path)), "a rejected transfer lost the original draft");
            }

            var source = new ChatReference("removed-chat", "已删除会话", 3, "turn-4", "AI", "纸船穿过晨雾。", "stale-digest", "raw");
            string? target = null;
            var fresh = workspace.CreateTransferredDraft(draft =>
            {
                draft.DraftPrompt = source.Excerpt;
                draft.DraftChatSource = source;
            }, () => store.Save(workspace), (id, save) => { save(); target = id; });
            Check(target == fresh.Id && workspace.Sessions.Count == 2, "retry created a duplicate or stale link");

            Check(old.DraftPrompt == "原视频草稿" && old.LastOutputPath == "old.mp4"
                && old.ReferenceImagePaths.SequenceEqual(["old-reference.png"])
                && old.JobOverrides?.DurationSeconds == 8,
                "creating a chat video draft changed the existing video draft");
            Check(fresh.DraftChatSource == source && source.Resolve([]) is null,
                "an unavailable original chat must remain a readable saved source, not block the new draft");

            using (var saved = JsonDocument.Parse(File.ReadAllText(path)))
            {
                var sessions = saved.RootElement.GetProperty("sessions");
                var oldJson = sessions.EnumerateArray().Single(item => item.GetProperty("id").GetString() == old.Id);
                var freshJson = sessions.EnumerateArray().Single(item => item.GetProperty("id").GetString() == fresh.Id);
                Check(!oldJson.TryGetProperty("draftChatSource", out _), "an unrelated legacy video acquired a chat source");
                Check(freshJson.GetProperty("draftChatSource").GetProperty("excerpt").GetString() == source.Excerpt,
                    "the exact handoff text was not persisted");
            }

            var reloaded = new VideoSessionWorkspace();
            Check(store.LoadInto(reloaded).Restored, "chat-source sessions did not reopen");
            var restoredOld = reloaded.Sessions.Single(item => item.Id == old.Id);
            var restoredFresh = reloaded.Sessions.Single(item => item.Id == fresh.Id);
            Check(restoredOld.DraftChatSource is null && restoredOld.LastOutputPath == "old.mp4"
                && restoredFresh.DraftChatSource == source,
                "source round-trip changed another video or lost its provenance");

            restoredFresh.ClearWindow();
            Check(restoredFresh.DraftChatSource is null, "clearing a video draft left a stale chat source");
        }
        finally
        {
            folder.Delete(true);
        }
    }

    public static void OpensLegacySessionsWithoutTheOptionalSource()
    {
        var folder = Directory.CreateTempSubdirectory("video-chat-transfer-legacy-");
        try
        {
            var path = Path.Combine(folder.FullName, "video-sessions.json");
            File.WriteAllText(path, """
                {"version":1,"activeId":"legacy","sessions":[{"id":"legacy","draftPrompt":"旧稿","durationSeconds":8}]}
                """);
            var workspace = new VideoSessionWorkspace();
            Check(new VideoSessionStore(path).LoadInto(workspace).Restored, "legacy video session no longer loads");
            Check(workspace.Active.DraftChatSource is null && workspace.Active.DraftPrompt == "旧稿"
                && workspace.Active.JobOverrides?.DurationSeconds == 8,
                "missing optional source altered a legacy video session");
        }
        finally
        {
            folder.Delete(true);
        }
    }

    private static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }
}
