namespace QwenLocalChat.Core;

/// <summary>Stable hand-off address for one shot in one saved video version.</summary>
public sealed record CreativeShotAnchor(
    string SessionId,
    string VersionId,
    string ShotClipId,
    int ShotNumber,
    double PositionSeconds,
    string SourceOutputPath,
    string? SourceOutputSha256,
    VideoCue? SubtitleCue = null)
{
    // Persisted transfer keys use the authored start. Only the seek position follows the output clock.
    public static string ItemKey(string versionId, VideoFilmPlan film, int number) =>
        $"{versionId}/{number}/{film.Scenes.Take(number-1).Sum(s=>s.Seconds):R}";

    public double PlaybackPosition(VideoClipVersion version)
    {
        if (version.Id != VersionId || version.Edit?.Film is not { } film ||
            ShotNumber < 1 || ShotNumber > film.Scenes.Length) return PositionSeconds;
        var clock = film.ShotClock();
        var first = clock.Seconds[ShotNumber-1];
        if (SubtitleCue is { } cue && clock.FirstVisible(ShotNumber-1,cue) is { } visible)
            first = visible;
        return PositionSeconds < first || PositionSeconds >= clock.Seconds[ShotNumber]
            ? first : PositionSeconds;
    }

    public static bool TryCreate(VideoSession session, VideoClipVersion version, int shotNumber,
        VideoCue? cue, out CreativeShotAnchor? anchor, out string? reason)
    {
        anchor = null;
        reason = null;
        var film = version.Edit?.Film;
        if (string.IsNullOrWhiteSpace(session.Id) || film is null || shotNumber < 1 || shotNumber > film.Scenes.Length)
        {
            reason = "shot-not-found";
            return false;
        }
        var scene = film.Scenes[shotNumber - 1];
        if (string.IsNullOrWhiteSpace(scene.ClipId))
        {
            reason = "shot-not-rendered";
            return false;
        }
        var clock = film.ShotClock();
        var at = clock.Seconds[shotNumber-1];
        if (cue != null && clock.FirstVisible(shotNumber-1,cue) is { } visible) at = visible;
        anchor = new(session.Id, version.Id, scene.ClipId, shotNumber, at, version.OutputPath,
            version.OutputSha256, cue);
        return true;
    }
}

/// <summary>Resolution deliberately rejects a changed session/version/shot instead of guessing.</summary>
public sealed record CreativeShotResolved(VideoSession Session, VideoClipVersion Version, VideoScene Scene);
public sealed record CreativeShotFrame(CreativeShotAnchor Anchor, string FramePath, string FrameSha256);

public static class CreativeShotLocator
{
    public static bool TryResolve(VideoSessionWorkspace workspace, CreativeShotAnchor anchor,
        out CreativeShotResolved? resolved, out string? reason)
    {
        resolved = null;
        reason = null;
        var session = workspace.Find(anchor.SessionId);
        if (session is null) { reason = "session-not-found"; return false; }
        var version = session.Versions.FirstOrDefault(item => item.Id == anchor.VersionId);
        if (version is null || !string.Equals(version.OutputPath, anchor.SourceOutputPath, StringComparison.OrdinalIgnoreCase))
        {
            reason = "version-replaced";
            return false;
        }
        if (anchor.SourceOutputSha256 is { Length: > 0 } expected && version.OutputSha256 is { Length: > 0 } actual
            && !string.Equals(expected, actual, StringComparison.OrdinalIgnoreCase))
        {
            reason = "version-replaced";
            return false;
        }
        var film = version.Edit?.Film;
        if (film == null && anchor.ShotNumber == 0 && anchor.ShotClipId == version.Id && anchor.PositionSeconds >= 0)
        {
            resolved = new(session,version,new VideoScene("","",version.Edit?.DurationSeconds ?? 0,version.Id,version.OutputSha256));
            return true;
        }
        if (film is null || anchor.ShotNumber < 1 || anchor.ShotNumber > film.Scenes.Length)
        {
            reason = "shot-not-found";
            return false;
        }
        var scene = film.Scenes[anchor.ShotNumber - 1];
        if (!string.Equals(scene.ClipId, anchor.ShotClipId, StringComparison.Ordinal))
        {
            reason = "shot-replaced";
            return false;
        }
        resolved = new(session, version, scene);
        return true;
    }
}
