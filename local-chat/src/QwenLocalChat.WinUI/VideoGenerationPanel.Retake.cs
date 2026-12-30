using Microsoft.UI.Xaml;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private double ContinuationLength(VideoClipVersion selected, VideoEditPlan edit)
    {
        var duration = selected.Edit?.DurationSeconds ?? _clipSeconds;
        var rate = CurrentProfile.Capabilities.FramesPerSecond;
        return Math.Round((duration-edit.PreserveBeforeSeconds!.Value)*rate)/rate;
    }

    private async Task ShootEditAsync(VideoSession owner, VideoClipVersion selected, VideoEditPlan edit)
    {
        if (_preparingTake || _clipOperation != null || _detaching || IsActiveSessionGenerating || IsActiveSessionQueued) return;
        var profile = CurrentProfile;
        var cap = profile.Capabilities;
        var changes = edit.RegenerationPrompt?.Trim() ?? "";
        var scratch = new List<string>();
        var requestedSettings = ReadJobOverrides().ApplyTo(CurrentSettings);
        VideoQueuedJob? prepared = null;
        using var operation = new CancellationTokenSource();
        var token = operation.Token;
        _clipOperation = operation;
        RefreshVersionActions();
        StartVideoButton.IsEnabled = false;
        try
        {
            VideoPreview.MediaPlayer?.Pause();
            ShowVersionMessage(Pick("正在核对原片和衔接画面…","Checking original shots and transitions…"));
            VideoFilmPlan plan;
            VideoClipVersion before;
            VideoQueuedJob? basis;
            VideoContinuation? first = null;
            VideoFilmReferences? references = null;
            string? last = null;
            if (edit.Kind == VideoEditIntentKind.Reshoot)
            {
                var old = selected.Edit!.Film!;
                if (old.BoardPreview)
                {
                    ShowVersionMessage(Pick("这是静帧预演。请从「作品」换这一镜的图，或新建拍摄稿。",
                        "This is a still preview. Replace a panel in Works or start a separate shooting draft."));
                    return;
                }
                var index = edit.ShotNumber!.Value-1;
                before = Source(owner, old.Scenes[index]);
                basis = owner.GenerationFor(before)?.Request;
                plan = old.Retake(index+1, changes) with { ParentId = selected.Id };
                if (plan.Fps == 0) plan = plan with { Fps = cap.FramesPerSecond };
                var seconds = old.Scenes[index].Seconds;
                if (seconds > (double)cap.AlignFrames(cap.MaximumDurationSeconds)/cap.FramesPerSecond+.001)
                    throw new InvalidDataException("bad-timeline");
                foreach (var shot in old.Scenes)
                {
                    var source = Source(owner,shot);
                    if (shot.Sha256 is { } hash && !string.Equals(hash, await VideoVersionFiles.DigestAsync(source.OutputPath,token),
                        StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException("source-changed");
                }
                var changedSetting = plan.Scenes[index].FreshLocation ||
                    old.Scenes[index].SubjectReference && old.Recipe?.Media.Mode == VideoConditioningMode.Text && UsesFrameModel();
                if (!owner.TryResolveCreativeRetake(selected, index + 1, out var adopted, out var conflict, changes))
                {
                    if (conflict != null) throw new InvalidOperationException(OpeningReferenceIssue(index + 1, conflict));
                    throw new InvalidDataException("source-changed");
                }
                if (adopted == null) references = await VideoFilmReferences.ReadAsync(plan, index, token, basis?.Media);
                // An explicitly adopted visual correction is newer than the original
                // board card.  Verify it first; a stale old card must not block its use.
                if (adopted is not null)
                {
                    if (!profile.EffectiveMedia.FirstFrame || !StillAdopted(adopted) ||
                        !CreativeShotLocator.TryResolve(_sessions,adopted.Anchor,out _,out _) ||
                        !File.Exists(adopted.ImagePath) || !string.Equals(adopted.ImageSha256,
                        await VideoVersionFiles.DigestAsync(adopted.ImagePath, token), StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException("source-changed");
                    first = new VideoContinuation(adopted.ImagePath, adopted.ImageSha256, adopted.Anchor.PositionSeconds, 0);
                    if (AdoptedImage(adopted) is not { } replacement) throw new InvalidDataException("source-changed");
                    plan.Scenes[index] = plan.Scenes[index] with
                    {
                        OpeningFrame = VideoOpeningFrame.FromReturn(adopted.ImagePath,replacement),
                        FreshLocation=false,SubjectReference=false
                    };
                    last = null;
                }
                else if (plan.Scenes[index].OpeningFrame is not null)
                {
                    // A storyboard card is a durable selected opening.  Do not replace it
                    // with an extracted predecessor frame, and do not add it to scratch.
                    first = await ResolveOpeningFrameAsync(plan.Scenes[index], token);
                    last = null;
                }
                else if (changedSetting && basis != null)
                {
                    // A reference created by the application for an old location can bind this
                    // model to that place. Never discard a reference selected by the user.
                    var shot = plan.Scenes[index];
                    plan.Scenes[index] = shot with { FreshLocation = true, SubjectReference = false };
                    basis = basis with { Media = VideoMediaInputs.TextOnly };
                }
                else if (references == null && (basis?.Media is not { } original || !VideoMediaCapabilities.IsReferenceFamily(original.Mode)))
                {
                    if (index > 0)
                        first = await EndFrameAsync(Source(owner, old.Scenes[index-1]), old.Scenes[index-1].Seconds, plan.Fps,token);
                    else
                        first = await EndFrameAsync(before, seconds,plan.Fps,token,opening:true);
                    scratch.Add(first.FramePath);
                    if (index+1 < old.Scenes.Length && !old.Scenes[index+1].ChangePlace && profile.EffectiveMedia.FirstLastFrame)
                    {
                        var end = await EndFrameAsync(Source(owner, old.Scenes[index+1]), seconds,plan.Fps,token,opening:true);
                        scratch.Add(end.FramePath);
                        last = end.FramePath;
                    }
                    else if (index+1 == old.Scenes.Length && profile.EffectiveMedia.FirstLastFrame)
                        last = old.ClosingFrame ?? basis?.Media.LastFramePath;
                }
            }
            else
            {
                before = selected;
                basis = owner.GenerationFor(before)?.Request;
                var preserve = edit.PreserveBeforeSeconds!.Value;
                var remaining = ContinuationLength(selected,edit);
                if (remaining <= 0 || changes.Length == 0) throw new InvalidDataException("bad-timeline");
                var frames = (int)Math.Round(remaining*cap.FramesPerSecond);
                var count = (int)Math.Ceiling(remaining/cap.MaximumDurationSeconds);
                var scenes = new List<VideoScene>
                {
                    new(VideoFinishInputs.SceneText(selected), "", preserve, selected.Id, selected.OutputSha256 ?? await VideoVersionFiles.DigestAsync(selected.OutputPath,token))
                };
                for (int i=0; i<count; i++)
                {
                    var seconds = (frames/count+(i<frames%count?1:0))/(double)cap.FramesPerSecond;
                    scenes.Add(new(changes,changes,seconds));
                }
                var silent = selected.Edit is { HasAudio: false };
                plan = new(Guid.NewGuid().ToString("N"),changes,scenes.ToArray(),new(Silent:silent),cap.FramesPerSecond,selected.Id);
                first = await EndFrameAsync(selected,preserve,cap.FramesPerSecond,token);
                scratch.Add(first.FramePath);
            }
            if (basis?.Origin is { } recipe && (recipe.ProfileId != profile.Id || recipe.WorkflowSha256 is { } prior &&
                !string.Equals(prior,VideoGenerationCheckpointStore.ComputeWorkflowSha256(WorkflowFile(profile)),StringComparison.OrdinalIgnoreCase)))
                throw new InvalidOperationException(Pick("请先切回这镜原有的模型和工作流。","Switch to the original model and workflow."));
            var scene = plan.Scenes[plan.Next];
            if (string.IsNullOrWhiteSpace(scene.Prompt)) throw new InvalidDataException("missing-script");
            var settings = (basis?.Settings ?? requestedSettings) with { DurationSeconds = ShootSeconds(scene,cap) };
            var media = first != null
                ? new VideoMediaInputs(last == null ? VideoConditioningMode.FirstFrame : VideoConditioningMode.FirstLastFrame, first.FramePath,last)
                : references?.Media ?? basis!.Media.ActiveInputs();
            var errors = cap.Validate(settings).Concat(media.ValidateIssues(profile.EffectiveMedia).Select(m=>m.Message)).ToArray();
            if (errors.Length > 0) throw new InvalidOperationException(string.Join(" ",errors));
            var hashes = references?.Hashes ?? await VideoVersionFiles.InputsAsync(media,token);
            if (basis?.Origin is { } sourceRecipe && VideoVersionFiles.ChangedInput(sourceRecipe.MediaHashes, hashes) is not null
                || (last != null && last == plan.ClosingFrame && hashes.GetValueOrDefault(last) != plan.ClosingHash))
                throw new InvalidDataException("source-changed");
            var prompt = SceneSubmission(scene,settings,media.Mode);
            CheckOpeningReferences(scene, plan.Next, prompt, media);
            plan.Scenes[plan.Next] = scene with { Submitted = prompt };
            if (!StillSelected(owner,selected) || CurrentProfile.Id != profile.Id || _detaching || token.IsCancellationRequested) return;
            prepared = new(owner.Id,prompt,settings,media)
            {
                Origin = new(new(scene.Prompt),before.Id,profile.Id, VideoGenerationCheckpointStore.ComputeWorkflowSha256(WorkflowFile(profile)),
                    hashes, Continuation:first), Film=plan, FilmIndex=plan.Next
            };
            scratch.Clear();
        }
        catch (OperationCanceledException) { }
        catch (Exception error) when (error is not OutOfMemoryException)
        {
            if (StillSelected(owner,selected)) ShowVersionMessage(StudioError(error));
        }
        finally
        {
            foreach (var path in scratch) DiscardStudioTemp(path);
            _clipOperation = null;
            if (!_detaching)
            {
                StartVideoButton.IsEnabled = true;
                RefreshVersionActions();
            }
        }
        if (prepared != null) await SubmitVideoAsync(prepared);
    }
}
