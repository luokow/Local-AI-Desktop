namespace QwenLocalChat.Core;

/// <summary>Only the selected inputs for one shot, in the order used by the prompt tags.</summary>
public sealed record VideoFilmReferences(VideoMediaInputs Media, IReadOnlyDictionary<string, string> Hashes)
{
    public static VideoMediaInputs PictureInputs(VideoMediaInputs media, VideoFinish finish)
    {
        media = media.ActiveInputs();
        if (finish.MusicPath == null || !VideoMediaCapabilities.IsReferenceFamily(media.Mode)) return media;
        var audio = media.ResolvedReferenceAudios().Where(p => !string.Equals(p, finish.MusicPath, StringComparison.OrdinalIgnoreCase)).ToArray();
        if (audio.Length == 0 && media.ResolvedReferenceImages().Count == 0 && media.ResolvedReferenceVideos().Count == 0)
            return VideoMediaInputs.TextOnly;
        return media with { ReferenceAudioPaths = audio };
    }

    public static async Task<VideoFilmReferences?> ReadAsync(VideoFilmPlan film, int index,
        CancellationToken token = default, VideoMediaInputs? recorded = null)
    {
        if (film.Recipe is not { } recipe || !VideoMediaCapabilities.IsReferenceFamily(recipe.Media.Mode) ||
            film.Scenes[index] is not
            { OpeningFrame: null, FreshLocation: false, SubjectReference: false }) return null;
        // A retake can follow a change of score. A recorded reference request
        // already separated the original music from the actual generation inputs.
        var selected = recorded != null && VideoMediaCapabilities.IsReferenceFamily(recorded.Mode)
            ? recorded.ActiveInputs() : PictureInputs(recipe.Media, film.Finish);
        if (!VideoMediaCapabilities.IsReferenceFamily(selected.Mode)) return null;

        // The previous take may own just its storyboard card. The film owns the
        // ordered picks and the original bytes, including files not used on that card.
        var media = selected with
        {
            ReferenceImagePaths = selected.ReferenceImagePaths?.ToArray(),
            ReferenceVideoPaths = selected.ReferenceVideoPaths?.ToArray(),
            ReferenceAudioPaths = selected.ReferenceAudioPaths?.ToArray()
        };
        var hashes = await VideoVersionFiles.InputsAsync(media, token).ConfigureAwait(false);
        if (recipe.MediaHashes == null) throw new InvalidDataException("source-changed");
        var expected = new Dictionary<string, string>(recipe.MediaHashes, StringComparer.OrdinalIgnoreCase);
        if (hashes.Any(pair => !string.Equals(expected.GetValueOrDefault(pair.Key), pair.Value, StringComparison.OrdinalIgnoreCase)))
            throw new InvalidDataException("source-changed");
        return new(media, hashes);
    }

    // Older builds could save an extracted tail for an unsubmitted shot after a card.
    // Never label a checkpoint or a previously submitted graph with different inputs.
    public static async Task<VideoQueuedJob> RestoreAsync(VideoQueuedJob job, CancellationToken token = default)
    {
        if (job.Media.Mode != VideoConditioningMode.FirstFrame || job.Origin is not { Continuation: { } frame } origin ||
            job.Film is not { Recipe: not null } film || job.FilmIndex <= 0 || job.FilmIndex != film.Next ||
            !string.Equals(frame.FramePath, job.Media.FirstFramePath, StringComparison.OrdinalIgnoreCase) ||
            !film.Scenes.Take(job.FilmIndex).Any(s => s.OpeningFrame != null)) return job;
        var references = await ReadAsync(film, job.FilmIndex, token).ConfigureAwait(false);
        if (references == null) return job;
        if (job.ResumeRequested) throw new InvalidDataException("source-changed");
        return job with
        {
            Media = references.Media,
            Origin = origin with { MediaHashes = references.Hashes, Continuation = null, GraphSha256 = null }
        };
    }
}
