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
    }

    private static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }
}
