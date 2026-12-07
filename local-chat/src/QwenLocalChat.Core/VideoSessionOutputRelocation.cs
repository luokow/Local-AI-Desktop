namespace QwenLocalChat.Core;

/// <summary>Guards rebinding a saved video session after its output was moved.</summary>
public static class VideoSessionOutputRelocation
{
    public static bool NeedsRelocation(string? outputPath)
        => !string.IsNullOrWhiteSpace(outputPath) && !File.Exists(outputPath);

    public static bool CanBindReplacement(
        VideoSession? session,
        string expectedSessionId,
        string expectedMissingPath,
        bool isStillActive)
        => isStillActive
           && session is not null
           && string.Equals(session.Id, expectedSessionId, StringComparison.Ordinal)
           && string.Equals(session.LastOutputPath, expectedMissingPath, StringComparison.Ordinal)
           && NeedsRelocation(session.LastOutputPath);
}
