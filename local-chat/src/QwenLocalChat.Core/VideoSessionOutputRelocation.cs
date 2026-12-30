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

    // Keep the file from being exchanged between checking its digest and opening the player.
    public static async Task<FileStream> OpenOriginalAsync(VideoClipVersion version)
    {
        var held = File.OpenRead(version.OutputPath);
        try
        {
            if (version.OutputSha256 is { } expected && !string.Equals(expected,
                await VideoVersionFiles.DigestAsync(version.OutputPath).ConfigureAwait(false), StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("source-changed");
            return held;
        }
        catch
        {
            held.Dispose();
            throw;
        }
    }

    public static bool TrySavePrevious(VideoSession session, VideoClipVersion current,
        VideoClipVersion previous, Func<bool> save)
        => session.SelectedVersion == current && session.PreviousVersion(current) == previous
           && TrySaveSelection(session, current, () => session.SelectVersion(previous.Id), save);

    public static bool TrySaveReplacement(VideoSession session, VideoClipVersion original,
        string replacement, string digest, Func<bool> save)
        => session.SelectedVersion == original && NeedsRelocation(original.OutputPath)
           && File.Exists(replacement) && !string.IsNullOrWhiteSpace(digest)
           && TrySaveSelection(session, original,
               () => session.RebindSelected(original.Id, original.OutputPath, replacement, digest), save);

    private static bool TrySaveSelection(VideoSession session, VideoClipVersion original,
        Func<bool> select, Func<bool> save)
    {
        var versions = session.Versions.ToArray();
        var stamp = session.UpdatedAt;
        if (!select()) return false;

        // Save is synchronous. A queued history retry must see the old binding on failure,
        // including a legacy clip's absent digest, without rolling back unrelated drafts.
        var saved = false;
        try { return saved = save(); }
        finally
        {
            if (!saved)
            {
                session.LoadVersions(versions, original.Id);
                session.UpdatedAt = stamp;
            }
        }
    }
}
