using QwenLocalChat.Core;

namespace QwenLocalChat.Tests;

public static class VideoSessionOutputRelocationRegressionTests
{
    public static void OnlyMissingBoundOutputCanBeRelocatedInItsOriginalSession()
    {
        var missingPath = Path.Combine(Path.GetTempPath(), $"local-ai-missing-{Guid.NewGuid():N}.mp4");
        var session = VideoSession.Create();
        session.LastOutputPath = missingPath;

        Require(VideoSessionOutputRelocation.NeedsRelocation(missingPath),
            "a saved output path that no longer exists must offer relocation");
        Require(VideoSessionOutputRelocation.CanBindReplacement(session, session.Id, missingPath, isStillActive: true),
            "the active session may bind its originally missing output");
        Require(!VideoSessionOutputRelocation.CanBindReplacement(session, "another-session", missingPath, isStillActive: true),
            "a picker result must not bind to another session");
        Require(!VideoSessionOutputRelocation.CanBindReplacement(session, session.Id, missingPath, isStillActive: false),
            "a picker result must be ignored after switching sessions");
        Require(!VideoSessionOutputRelocation.NeedsRelocation(null),
            "sessions with no prior output must not offer relocation");

        var root = Directory.CreateTempSubdirectory("video-relocation-");
        try { CheckRelocation(root.FullName); }
        finally { root.Delete(recursive: true); }
    }

    private static void CheckRelocation(string root)
    {
        var missing = Path.Combine(root, "original.mp4");
        var moved = Path.Combine(root, "renamed.mp4");
        var other = Path.Combine(root, "other", "renamed.mp4");
        var attachment = Path.Combine(root, "reference.mp4");
        Directory.CreateDirectory(Path.GetDirectoryName(other)!);
        File.WriteAllText(moved, "film A");
        File.WriteAllText(other, "film B");
        File.WriteAllText(attachment, "draft reference");
        var digest = Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData("film A"u8));
        var otherDigest = Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData("film B"u8));
        var store = new VideoSessionStore(Path.Combine(root, "sessions.json"));
        var workspace = new VideoSessionWorkspace();
        var a = workspace.EnsureBootstrap();
        a.Title = "同名";
        a.DraftPrompt = "甲的手改稿";
        a.ReferenceVideoPaths = [attachment];
        a.LastOutputPath = missing; // pre-version history, no digest
        var b = workspace.CreateAndActivate(_ => { });
        b.Title = a.Title;
        b.DraftPrompt = "乙的独立稿";
        b.LastOutputPath = other;
        store.Save(workspace);
        workspace = new();
        Require(store.LoadInto(workspace).Restored && workspace.Active.Id == b.Id, "reopen legacy history");
        Require(workspace.TryActivate(a.Id, _ => { }, out var owner), "switch back by id");
        var legacy = owner.SelectedVersion!;
        var stamp = owner.UpdatedAt;
        using (var readable = VideoSessionOutputRelocation.OpenOriginalAsync(legacy with { OutputPath = moved })
            .GetAwaiter().GetResult())
            Require(readable.CanRead, "a readable legacy file needs no invented digest");
        Require(!VideoSessionOutputRelocation.TrySaveReplacement(owner, legacy, moved, digest, () => false)
            && owner.SelectedVersion == legacy && owner.LastOutputPath == missing && owner.UpdatedAt == stamp
            && owner.SelectedVersion?.OutputSha256 is null, "failed save must undo path, digest and timestamp");

        bool Save() { store.Save(workspace); return true; }
        Require(VideoSessionOutputRelocation.TrySaveReplacement(owner, legacy, moved, digest, Save),
            "a user-selected legacy clip can move and gain its first digest");
        var restored = new VideoSessionWorkspace();
        Require(store.LoadInto(restored).Restored && restored.Active.Id == owner.Id, "reopen relocated take");
        var current = restored.Active.SelectedVersion!;
        Require(current.Id == legacy.Id && current.OutputPath == moved && current.OutputSha256 == digest
            && restored.Active.DraftPrompt == "甲的手改稿" && restored.Active.ReferenceVideoPaths.SequenceEqual([attachment])
            && restored.Find(b.Id) is { DraftPrompt: "乙的独立稿" } peer && peer.LastOutputPath == other,
            "only the selected clip should change on disk");
        var selected = restored.Active;
        // Distinct version IDs may share a path. The path alone cannot identify a stale picker.
        var next = selected.RecordOutput(new(selected.Id, "第二版", new(), new(VideoConditioningMode.Text)),
            "take-2", moved, digest);
        stamp = selected.UpdatedAt;
        Require(!VideoSessionOutputRelocation.TrySavePrevious(selected, next, current, () => false)
            && selected.SelectedVersion == next && selected.LastOutputPath == moved && selected.UpdatedAt == stamp,
            "failure to save the previous take must leave playback on the current take");
        Require(VideoSessionOutputRelocation.TrySavePrevious(selected, next, current, () => { store.Save(restored); return true; })
            && selected.SelectedVersion == current && selected.Versions[1] == next, "recover only the previous take");
        File.Move(moved, missing);
        Require(selected.SelectVersion(next.Id)
            && !VideoSessionOutputRelocation.TrySaveReplacement(selected, current, missing, digest,
                () => throw new InvalidOperationException("stale picker reached save"))
            && selected.SelectedVersion == next && selected.SelectVersion(current.Id), "ignore an obsolete picker result");
        try
        {
            using var gone = VideoSessionOutputRelocation.OpenOriginalAsync(current).GetAwaiter().GetResult();
            throw new InvalidOperationException("missing clip opened");
        }
        catch (FileNotFoundException) { }
        Require(!VideoSessionOutputRelocation.TrySaveReplacement(restored.Active, current, other, otherDigest,
            () => throw new InvalidOperationException("wrong movie reached save"))
            && restored.Active.SelectedVersion == current, "a known digest must reject different content");
        try
        {
            using var wrong = VideoSessionOutputRelocation.OpenOriginalAsync(current with { OutputPath = other })
                .GetAwaiter().GetResult();
            throw new InvalidOperationException("comparison opened the wrong film under the original name");
        }
        catch (InvalidDataException) { }
        using var correct = VideoSessionOutputRelocation.OpenOriginalAsync(
            current with { OutputPath = missing, OutputSha256 = digest.ToUpperInvariant() }).GetAwaiter().GetResult();
        Require(correct.CanRead, "a renamed original with a differently cased digest must still open");
    }

    private static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }
}
