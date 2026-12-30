namespace QwenLocalChat.Core;

/// <summary>Hold each illustration for its shot length. The timeline can go through normal
/// editing and subtitle passes without attributing any of its clips to a generation job.</summary>
public static class VideoBoardPreview
{
    public static VideoFilmPlan FromDraft(VideoStoryboardDraft draft)
    {
        if (draft.Shots is not { Length: > 1 and <= 1000 } ||
            draft.Shots.Any(s => s is null || s.OpeningFrame is not { Valid: true } ||
                s.Seconds is < 1 or > 300 || string.IsNullOrWhiteSpace(s.Action)))
            throw new InvalidDataException("bad-timeline");
        var panels = draft.Shots.Select(s =>
            new VideoScene(s.Action, s.Action, s.Seconds, OpeningFrame: s.OpeningFrame)).ToArray();
        return new(Guid.NewGuid().ToString("N"), draft.ToPrompt(), panels, new VideoFinish(), 24)
            { BoardPreview = true };
    }

    public static VideoFilmPlan Replace(VideoSessionWorkspace sessions, CreativeShotAnchor anchor,
        VideoOpeningFrame replacement)
    {
        if (!CreativeShotLocator.TryResolve(sessions, anchor, out var at, out _) || at is null ||
            sessions.Active != at.Session || at.Session.SelectedVersion != at.Version ||
            at.Version.Edit?.Film is not { BoardPreview: true } original || !replacement.Valid)
            throw new InvalidDataException("source-changed");
        var plan = original.Retake(anchor.ShotNumber, null) with { ParentId = at.Version.Id };
        plan.Scenes[anchor.ShotNumber - 1] = at.Scene with
        {
            ClipId = null, Sha256 = null, Replaces = at.Scene.ClipId, OpeningFrame = replacement
        };
        return plan;
    }

    // Keep the new cuts private while the existing timeline renderer is awaiting media or voices.
    // Publishing them one by one would let a cancel, a tab switch or autosave expose half a film.
    public static async Task<VideoClipVersion> RenderAsync(VideoStudio studio, VideoSessionWorkspace sessions,
        VideoSessionStore store, VideoFilmPlan plan, string directory,
        Func<VideoSession, VideoFilmPlan, string, CancellationToken, Task<VideoClipInfo>> assemble,
        Func<bool> stillCurrent, CancellationToken token)
    {
        var owner = sessions.Active;
        var prior = owner.SelectedVersion;
        var old = owner.Versions.ToArray();
        if (!plan.BoardPreview || plan.Next < 0 || plan.ParentId != prior?.Id ||
            prior is null && old.Length != 0 || prior != null && prior.Edit?.Film?.BoardPreview != true)
            throw new InvalidDataException("source-changed");
        var todo = plan.Scenes.Where(s => s.ClipId is null).ToArray();
        var sources = todo.Select(s => s.OpeningFrame is { Valid: true } image
            ? new VideoInput(image.Path, image.Sha256, s.Seconds)
            : throw new InvalidDataException("missing-source")).ToArray();
        var key = Guid.NewGuid().ToString("N");
        var clips = todo.Select((_, i) => Path.Combine(directory, $"panel-{key}-{i+1}.mp4")).ToArray();
        var filmPath = Path.Combine(directory, $"boards-{key}.mp4");
        void CheckActive()
        {
            token.ThrowIfCancellationRequested();
            if (sessions.Active != owner || owner.SelectedVersion != prior ||
                !owner.Versions.SequenceEqual(old) || !stillCurrent())
                throw new InvalidDataException("source-changed");
        }
        CheckActive();
        async Task CheckSource(VideoClipVersion source)
        {
            var before = await VideoVersionFiles.DigestAsync(source.OutputPath, token);
            if (!string.Equals(before, source.OutputSha256, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("source-changed");
        }
        VideoInput? framing = null;
        if (prior?.Edit?.Film is { } previous)
        {
            if (todo.Length != 1 || previous.Scenes.Length != plan.Scenes.Length ||
                previous.Scenes[plan.Next].ClipId != todo[0].Replaces ||
                previous.Finish!=plan.Finish || !(previous.Subsequent ?? []).SequenceEqual(plan.Subsequent ?? []) ||
                !previous.Scenes.Select(s=>s.Seconds).SequenceEqual(plan.Scenes.Select(s=>s.Seconds)) ||
                previous.Scenes.Where((s,i)=>i!=plan.Next && s!=plan.Scenes[i]).Any() ||
                old.FirstOrDefault(v => v.Id == todo[0].Replaces) is not { } replaced ||
                previous.Scenes[plan.Next].Sha256 != replaced.OutputSha256)
                throw new InvalidDataException("source-changed");
            await CheckSource(prior);
            await CheckSource(replaced);
            // The assembler takes its canvas from the first source, before any
            // finishing pass. Changing that canvas would reframe every other shot.
            if (plan.Next == 0) framing = new(replaced.OutputPath, replaced.OutputSha256);
        }
        var staged = new List<VideoClipVersion>(old);
        try
        {
            var metadata = await studio.RenderBoardsAsync(sources, clips, plan.Fps, token, framing);
            if (metadata.Length != clips.Length) throw new InvalidDataException("bad-timeline");
            for (int i = 0; i < clips.Length; i++)
            {
                if (metadata[i].Frames != todo[i].Seconds * plan.Fps)
                    throw new InvalidDataException("bad-timeline");
                var hash = await VideoVersionFiles.DigestAsync(clips[i], token);
                var id = Guid.NewGuid().ToString("N");
                staged.Add(new(id, clips[i], DateTimeOffset.Now, hash));
                plan = plan.Complete(plan.Next, id, hash);
            }
            CheckActive();
            var work = new VideoSession { Id = owner.Id };
            work.LoadVersions(staged, prior?.Id);
            var parent = work.SelectedVersion!;
            var info = await assemble(work, plan, filmPath, token);
            plan = plan with { Rendered = info.Rendered };
            if (prior?.Edit is { } original && (original.Width != info.Width || original.Height != info.Height))
                throw new InvalidDataException("bad-timeline");
            // Replaying post-production must not publish a silent replacement for a
            // version with a soundtrack, even if a worker completed normally.
            if (prior?.Edit is { } edit && edit.HasAudio!=info.HasAudio)
                throw new InvalidDataException("board-audio-changed");
            var digest = await VideoVersionFiles.DigestAsync(filmPath, token);
            var version = work.RecordEdit(parent, filmPath, digest, new(parent.Id, new(Mute: !info.HasAudio),
                info.Width, info.Height, info.DurationSeconds, info.HasAudio, plan))
                ?? throw new InvalidDataException("bad-timeline");
            CheckActive();
            var stamp = owner.UpdatedAt;
            owner.LoadVersions(work.Versions, version.Id);
            owner.UpdatedAt = version.CreatedAt;
            try { store.Save(sessions); }
            catch
            {
                owner.LastOutputPath = prior?.OutputPath;
                owner.LoadVersions(old, prior?.Id);
                owner.UpdatedAt = stamp;
                throw;
            }
            return version;
        }
        catch
        {
            foreach (var path in clips.Append(filmPath))
                try { File.Delete(path); }
                catch (Exception error) when (error is IOException or UnauthorizedAccessException) { }
            throw;
        }
    }
}
