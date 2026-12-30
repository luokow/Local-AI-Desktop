using Microsoft.UI.Xaml;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private string StudioFolder()
    {
        var folder = Path.Combine(Path.GetDirectoryName(_sessionStore!.Path)!, "video-clips");
        Directory.CreateDirectory(folder);
        return folder;
    }

    private string FilmProgressText(string text)
    {
        if (_runningRequest?.Film is not { Next: >= 0 } film) return text;
        return Pick($"第 {film.Next+1}/{film.Scenes.Length} 镜  ", $"Shot {film.Next+1}/{film.Scenes.Length}  ") + text;
    }

    private static int ShootSeconds(VideoScene scene, VideoGenerationCapabilities caps)
        => Math.Clamp((int)Math.Ceiling(scene.Seconds), caps.MinimumDurationSeconds, caps.MaximumDurationSeconds);

    private static void CheckOpeningReferences(VideoScene scene, int index, string prompt, VideoMediaInputs media)
    {
        if (scene.OpeningFrame != null && media is { Mode: VideoConditioningMode.FirstFrame, FirstFramePath: { } path } &&
            VideoShotRequirements.FindOpeningConflict(prompt, path) is { } conflict)
            throw new InvalidOperationException(OpeningReferenceIssue(index + 1, conflict));
    }

    private async Task<VideoContinuation> EndFrameAsync(VideoClipVersion clip, double seconds, int fps,
        CancellationToken token, bool opening = false)
    {
        var path = Path.Combine(StudioFolder(), $"link-{Guid.NewGuid():N}.png");
        try
        {
            var at = opening ? 0 : Math.Max(0, (Math.Round(seconds*fps)-1)/fps);
            var info = await new VideoClipProcessor(CurrentProfile.Service.ComfyUiRoot)
                .FrameAsync(clip, path, VideoClipProcessor.FrameTime(at), token);
            if (info.FrameSeconds + 2d/fps < at) throw new InvalidDataException("short-source");
            var hash = await VideoVersionFiles.DigestAsync(path, token);
            return new(path, hash, info.FrameSeconds, info.FrameIndex);
        }
        catch
        {
            DiscardStudioTemp(path);
            throw;
        }
    }

    private async Task<VideoQueuedJob> NextShotAsync(VideoSession owner, VideoQueuedJob previous, CancellationToken token)
    {
        var film = previous.Film!;
        var index = film.Next;
        if (index <= 0) throw new InvalidDataException("bad-timeline");
        var scene = film.Scenes[index];
        var parent = Source(owner, film.Scenes[index-1]);
        var settings = previous.Settings with { DurationSeconds = ShootSeconds(scene, CurrentProfile.Capabilities) };
        // A chosen storyboard opening is an explicit image-to-video request; do not
        // silently turn its final shot into first-and-last-frame conditioning.
        var closing = scene.OpeningFrame is null && index == film.Scenes.Length - 1 ? film.ClosingFrame : null;
        var references = await VideoFilmReferences.ReadAsync(film, index, token);
        var media = references?.Media ?? previous.Media.ActiveInputs();
        var wasAutoReference = previous.FilmIndex >= 0 && previous.FilmIndex < film.Scenes.Length
            && film.Scenes[previous.FilmIndex].SubjectReference;
        VideoContinuation? frame = null, reused = null;
        var ownsFrame = false;
        try
        {
            // A confirmed card for this shot has priority over both continuation and
            // automatic appearance references.  It is a user artifact, not a frame we own.
            if (scene.OpeningFrame is not null)
            {
                frame = await ResolveOpeningFrameAsync(scene, token);
                media = OpeningFrameMedia(frame!);
            }
            else if (scene.FreshLocation)
                media = VideoMediaInputs.TextOnly;
            else if (scene.SubjectReference)
            {
                var first = film.Scenes[0];
                var source = Source(owner,first);
                var saved = film.Scenes.Take(index).FirstOrDefault(s=>s.SubjectReference);
                if (saved != null && Source(owner,saved).Request?.Origin?.Continuation is { } known && File.Exists(known.FramePath))
                {
                    if (!string.Equals(known.Sha256,await VideoVersionFiles.DigestAsync(known.FramePath,token),StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException("source-changed");
                    reused = known;
                    media = new(VideoConditioningMode.SingleReferenceImage,ReferenceImagePath:known.FramePath);
                }
                else
                {
                    var path = Path.Combine(StudioFolder(), $"subject-{Guid.NewGuid():N}.png");
                    try
                    {
                        frame = await new VideoStudio(CurrentProfile.Service.ComfyUiRoot)
                            .ReferenceAsync(new(source.OutputPath,first.Sha256,first.Seconds),path,
                                VideoReviewRequest.ForText(first.Prompt),token);
                    }
                    catch
                    {
                        DiscardStudioTemp(path);
                        throw;
                    }
                    ownsFrame = true;
                    media = new(VideoConditioningMode.SingleReferenceImage,ReferenceImagePath:frame.FramePath);
                }
            }
            else if (references == null && (wasAutoReference || !VideoMediaCapabilities.IsReferenceFamily(media.Mode)))
            {
                frame = await EndFrameAsync(parent with { OutputSha256 = film.Scenes[index-1].Sha256 },
                    film.Scenes[index-1].Seconds, film.Fps, token);
                ownsFrame = true;
                media = new(closing == null ? VideoConditioningMode.FirstFrame : VideoConditioningMode.FirstLastFrame,
                    frame.FramePath, closing);
            }
            var hashes = references?.Hashes ?? await VideoVersionFiles.InputsAsync(media, token);
            if (previous.Origin != null && VideoVersionFiles.ChangedInput(previous.Origin.MediaHashes, hashes) is not null)
                throw new InvalidDataException("source-changed");
            if (closing != null && hashes.GetValueOrDefault(closing) != film.ClosingHash)
                throw new InvalidDataException("source-changed");
            if (frame != null && !string.Equals(frame.Sha256,hashes.GetValueOrDefault(frame.FramePath),StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("source-changed");
            var prompt = scene.Submitted ?? SceneSubmission(scene, settings, media.Mode);
            return new VideoQueuedJob(owner.Id, prompt, settings, media)
            {
                Film = film, FilmIndex = index,
                Origin = new(new(scene.Prompt), scene.OpeningFrame is not null || scene.FreshLocation ? null : scene.SubjectReference ? film.Scenes[0].ClipId : parent.Id,
                    CurrentProfile.Id, previous.Origin?.WorkflowSha256, hashes, Continuation: frame ?? reused)
            };
        }
        catch
        {
            if (frame != null && ownsFrame) DiscardStudioTemp(frame.FramePath);
            throw;
        }
    }

    private void SaveFilmProgress(VideoSession owner, VideoQueuedJob job)
    {
        // Save the shot receipt before replacing the runtime record. A crash between these writes
        // is recovered by film ID and per-shot version ID, never by the current draft.
        owner.RememberFilm(job);
        _runningRequest = job;
        _lastSettings = job.Settings;
        _job = null;
        _submitting = false;
        _lastProgressObservation = null;
        PersistSessions();
        PersistRuntime();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
    }

    private async Task RunFilmAsync(VideoQueuedJob initial, string? promptId, CancellationToken token)
    {
        var owner = _sessions.Find(initial.SessionId) ?? throw new InvalidDataException("missing-source");
        var job = initial;
        var film = job.Film!;
        if (film.Fps <= 0 || film.Scenes.Length == 0) throw new InvalidDataException("bad-timeline");
        if (film.Finish.MusicPath != null) await BindFinishAsync(film.Finish,token);
        while (film.Next >= 0)
        {
            token.ThrowIfCancellationRequested();
            var index = film.Next;
            if (index != job.FilmIndex)
            {
                if (promptId != null) throw new InvalidDataException("bad-timeline");
                SetRunningVideoStatus(FilmProgressText(Pick("正在准备衔接画面…", "Preparing the opening frame…")));
                job = await NextShotAsync(owner, job, token);
                SaveFilmProgress(owner,job);
            }
            if (_detaching || _sessions.Find(owner.Id) != owner) throw new OperationCanceledException();
            var checkpoint = job.ResumeRequested ? _checkpointStore?.Load() : null;
            if (checkpoint?.SessionId != owner.Id || checkpoint?.Prompt != job.Prompt) checkpoint = null;
            if (!string.IsNullOrWhiteSpace(promptId)) ObserveTake(job,promptId);
            if (string.IsNullOrWhiteSpace(promptId) || !await TryAttachRunningJobAsync(promptId,job,token))
            {
                token.ThrowIfCancellationRequested();
                var restored = await VideoFilmReferences.RestoreAsync(job, token);
                if (!ReferenceEquals(restored, job))
                {
                    token.ThrowIfCancellationRequested();
                    if (_detaching || _sessions.Find(owner.Id) != owner) throw new OperationCanceledException();
                    job = restored;
                    SaveFilmProgress(owner, job);
                }
                // Old pending films can predate the per-shot preview check. Inspect
                // the frozen submission only after restoring any non-card references.
                CheckOpeningReferences(film.Scenes[index], index, job.Prompt, job.Media);
                if (string.IsNullOrWhiteSpace(promptId)) ObserveTake(job, null);
                await RunSegmentedGenerationAsync(job.Prompt,job.Settings,job.Media,checkpoint,token);
            }
            promptId = null;
            token.ThrowIfCancellationRequested();
            if (_job?.Status == "cancelled") throw new OperationCanceledException();
            if (_job is not { Status: "completed", OutputPath: { } output } finished || !File.Exists(output))
                throw new InvalidOperationException(_job?.Error ?? Pick("没有收到这一镜的文件。", "No file returned for this shot."));
            SetRunningVideoStatus(FilmProgressText(Pick("正在核对这一镜…","Checking the shot…")));
            var digest = await CheckOutputAsync(output);
            token.ThrowIfCancellationRequested();
            if (_detaching || _sessions.Find(owner.Id) != owner) throw new OperationCanceledException();
            var actual = _runningRequest ?? job;
            var shot = owner.RecordOutput(actual, finished.PromptId, output, digest);
            if (!string.Equals(shot.OutputSha256,digest,StringComparison.OrdinalIgnoreCase)
                || film.Scenes.Any(s => s.ClipId == shot.Id)) throw new InvalidDataException("source-changed");
            var info = (await new VideoStudio(CurrentProfile.Service.ComfyUiRoot)
                .ProbeAsync([new(output,digest)],token)).Single();
            if (info.DurationSeconds + .5/film.Fps < film.Scenes[index].Seconds)
                throw new InvalidDataException("short-source");
            film = film.Complete(index,shot.Id,digest);
            FinishObservation(shot);
            BeginReview(owner,shot);
            if (film.Scenes[index].Replaces is { } prior) _filmHistory?.Mark(prior,"revised");
            job = actual with { Film = film, ResumeRequested = false };
            SaveFilmProgress(owner,job);
            if (VideoGenerationCheckpoint.CanClearAfterVerifiedOutput(_checkpointStore?.Load(),owner.Id))
                _checkpointStore?.Clear();
            if (IsViewingSession(owner.Id)) UpdateVideoResultPresentation();
            if (VideoStoryboardDraft.AwaitingShotReview(job))
            {
                if (IsViewingSession(owner.Id)) await TryOpenVersionAsync(output,owner.Id);
                return;
            }
        }
        await AssembleFilmAsync(owner,film,token);
    }

    private async Task AssembleFilmAsync(VideoSession owner, VideoFilmPlan film, CancellationToken token)
    {
        var version = owner.Versions.FirstOrDefault(v => v.Edit?.Film?.Id == film.Id);
        var fresh = version==null;
        var studio = new VideoStudio(CurrentProfile.Service.ComfyUiRoot);
        var stage = new List<string>();
        try
        {
            token.ThrowIfCancellationRequested();
            _lastProgressObservation = null;
            SetRunningVideoStatus(Pick("正在合成全片，核对音画时间…","Joining shots and checking timing…"));
            if (version == null)
            {
                var parent = owner.SelectedVersion ?? throw new InvalidDataException("missing-source");
                var output = Path.Combine(StudioFolder(), $"film-{Guid.NewGuid():N}.mp4");
                stage.Add(output);
                var info = await RenderTimelineAsync(studio,owner,film,output,token);
                film = film with { Rendered = info.Rendered };
                var digest = await CheckOutputAsync(output);
                token.ThrowIfCancellationRequested();
                if (_detaching || _sessions.Find(owner.Id) != owner) throw new OperationCanceledException();
                if (owner.SelectedVersion != parent)
                    throw new InvalidOperationException(Pick("预览版本已切换，请点继续合成。", "Selection changed. Resume assembly when ready."));
                version = owner.RecordEdit(parent,output,digest,new(parent.Id,new(Mute: !info.HasAudio),
                    info.Width,info.Height,info.DurationSeconds,info.HasAudio,film)) ?? throw new InvalidDataException("bad-timeline");
                stage.Remove(output);
            }
            owner.ForgetFilm(film.Id);
            PersistSessions();
            if (fresh) await ReleaseOwnedVideoModelBeforeReviewAsync(token);
            if (_detaching || _sessions.Find(owner.Id)!=owner) return;
            BeginReview(owner,version,fresh);
            var title = FilmTitle(film);
            var status = Pick($"生成完成  {title}  {film.Duration:0.###} 秒，已保留各镜。",
                $"Generation complete  {title}  {film.Duration:0.###} s. Original shots kept.");
            BindJobResult(owner.Id,owner.LastOutputPath,status,null,film.Original);
            if (IsViewingSession(owner.Id) && owner.SelectedVersionId == version.Id)
            {
                ClearVideoPreview();
                UpdateVideoResultPresentation();
                ShowVersionMessage(status);
                await TryOpenVersionAsync(version.OutputPath,owner.Id);
            }
        }
        finally
        {
            foreach (var path in stage) DiscardStudioTemp(path);
        }
    }

    private async Task ResumeFilmAsync()
    {
        if (IsGenerating || _restoreQueued || _detaching || _clipOperation is not null ||
            ActiveSession.PendingFilm is not { Film: { } film } job || job.SessionId != ActiveSession.Id) return;
        var next = film.Next;
        if (next >= 0 && film.Scenes[next] is { OpeningFrame: { } opening } scene)
        {
            var prompt = next == job.FilmIndex ? job.Prompt : scene.Submitted ?? scene.Prompt;
            if (VideoShotRequirements.FindOpeningConflict(prompt, opening.Path) is { } conflict)
            {
                ShowVersionMessage(OpeningReferenceIssue(next + 1, conflict));
                return;
            }
        }
        if (VideoStoryboardDraft.AwaitingShotReview(job))
        {
            var owner = ActiveSession;
            var backing = film.Scenes[job.FilmIndex];
            var clip = owner.Versions.SingleOrDefault(v => v.Id == backing.ClipId);
            try
            {
                if (clip == null || !File.Exists(clip.OutputPath) ||
                    !string.Equals(await VideoVersionFiles.DigestAsync(clip.OutputPath,CancellationToken.None),
                        backing.Sha256,StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("source-changed");
            }
            catch (Exception ex) when (ex is IOException or InvalidDataException or UnauthorizedAccessException)
            {
                if (owner == ActiveSession) ShowVersionMessage(Pick("上一镜已变动，恢复原文件后再继续。","The previous shot changed. Restore its file before continuing."));
                return;
            }
            if (_detaching || owner != ActiveSession || owner.PendingFilm != job ||
                IsGenerating || _restoreQueued || _clipOperation is not null) return;
        }
        FlushActiveDraft();
        var resume = film.Next == job.FilmIndex && film.Next >= 0 && GetResumableCheckpointForActiveSession() is { } checkpoint
            && checkpoint.Prompt == job.Prompt && checkpoint.SessionId == job.SessionId;
        await SubmitVideoAsync(job with { ResumeRequested = resume });
    }
}
