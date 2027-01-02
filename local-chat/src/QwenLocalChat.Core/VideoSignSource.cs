namespace QwenLocalChat.Core;

/// <summary>Repaint the clean picture, keeping the selected movie's audio if a mix came later.</summary>
public sealed record VideoSignSource(VideoClipVersion Picture, VideoSignEdit? Previous, VideoClipVersion? Soundtrack)
{
    // Repainting may read neither picture nor sound from the take being edited.
    internal VideoClipVersion? Selected { get; init; }

    public static VideoSignSource Resolve(VideoSession owner, VideoClipVersion selected)
    {
        VideoSignEdit? previous = null;
        string? expectedPicture = null;
        var picture = selected;
        VideoClipVersion? soundtrack = null;
        bool crossedMix = false, otherEdit = false;
        foreach (var version in owner.EditInputs(selected))
        {
            if (version.Edit is not { } edit) continue;
            var changes = edit.Changes;
            if (changes.Sign is { } sign)
            {
                if (otherEdit || edit.Film != null || changes != new VideoClipChanges { Sign = sign } ||
                    !sign.Valid(edit.DurationSeconds))
                    throw new InvalidDataException("sign-history");
                picture = owner.EarlierClip(version, edit.ParentId);
                previous ??= sign;
                // Early sign records only named their parent. Every explicit ID must
                // still agree with the clean picture reached through that chain.
                expectedPicture ??= sign.SourceVersionId;
                if (sign.SourceVersionId != null && sign.SourceVersionId != expectedPicture)
                    throw new InvalidDataException("sign-history");
                if (crossedMix) soundtrack = selected;
            }
            else if (changes.VoiceSourceVersionId is { } id)
            {
                if (crossedMix || changes != new VideoClipChanges { VoiceSourceVersionId = id } ||
                    edit.Film is not { Scenes: [{ Sha256.Length: 64 } input], Subsequent: null or { Length: 0 },
                        Finish: { VoiceEngine: VideoFinish.RecordedH3, HasVoice: true, StrictSourceLevel: true,
                            KeepLevel: true, HasText: false, Denoise: false, Upscale: false, FrameRate: null } } mix ||
                    !edit.HasAudio || input.ClipId != edit.ParentId || mix.ParentId != edit.ParentId ||
                    !double.IsFinite(input.Seconds) || Math.Abs(input.Seconds - edit.DurationSeconds) > .05)
                    throw new InvalidDataException("sign-history");
                crossedMix = true;
            }
            else
            {
                // A first sign can go onto any finished picture. Never step over
                // an intervening crop, title, join, etc. to replace a buried sign.
                otherEdit = true;
            }
        }
        if (expectedPicture != null && expectedPicture != picture.Id ||
            previous != null && picture.OutputSha256 is not { Length: 64 } ||
            soundtrack != null && (soundtrack.OutputSha256 is not { Length: 64 } || soundtrack.Edit?.HasAudio != true))
            throw new InvalidDataException("sign-history");
        return new(picture, previous, soundtrack) { Selected = selected };
    }
}

public sealed partial class VideoSession
{
    internal VideoClipVersion EarlierClip(VideoClipVersion child, string? id)
    {
        var index = _versions.IndexOf(child);
        var previous = index > 0 ? _versions.FindLastIndex(index-1, index, v => v.Id == id) : -1;
        return previous >= 0 ? _versions[previous] : throw new InvalidDataException("missing-source");
    }

    // A join's navigation parent is not necessarily one of the clips that supplied its audio or picture.
    internal IEnumerable<VideoClipVersion> EditInputs(VideoClipVersion selected)
    {
        if (!_versions.Contains(selected)) throw new InvalidDataException("missing-source");
        var seen = new HashSet<string>();
        var pending = new Stack<VideoClipVersion>();
        pending.Push(selected);
        while (pending.TryPop(out var version))
        {
            if (!seen.Add(version.Id)) continue;
            yield return version;
            if (version.Edit is not { } edit) continue;
            if (edit.Film is not { } film)
            {
                pending.Push(EarlierClip(version, edit.ParentId));
                continue;
            }
            if (film.Scenes is not { Length: > 0 }) throw new InvalidDataException("missing-source");
            foreach (var scene in film.Scenes)
            {
                var input = EarlierClip(version, scene?.ClipId);
                if (scene?.Sha256 is { Length: > 0 } expected && input.OutputSha256 is { } saved &&
                    !string.Equals(expected, saved, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("source-changed");
                pending.Push(input);
            }
        }
    }
}
