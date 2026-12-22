using Microsoft.UI.Xaml;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private VideoStory? StoryFor(string text)
    {
        if (!SupportsH3Lora || HasAppliedTemplate || !string.IsNullOrEmpty(_assembledOverride)) return null;
        var audio = VideoMediaCapabilities.IsReferenceFamily(_conditioningMode) && _referenceAudioPaths.Count == 1
            ? _referenceAudioPaths[0] : null;
        if (_automaticDuration && _storyboardDraft is { } draft && draft.Matches(text))
            return draft.ToStory(CurrentProfile.Capabilities, text == draft.ToPrompt(true), audio);
        return VideoStory.Plan(text, CurrentProfile.Capabilities, !_automaticDuration,
            _automaticDuration ? CurrentSettings.DurationSeconds : CurrentDurationSeconds(), audio);
    }

    private string StoryIssue(VideoStory story)
    {
        if (story.Error != VideoEditReason.None) return EditReasonMessage(story.Error);
        if (story.Scenes.Length > 1 && !CurrentProfile.EffectiveMedia.FirstFrame)
            return EditReasonMessage(VideoEditReason.ContinuationUnavailable);
        if (story.Scenes.Length > 1 && _conditioningMode is VideoConditioningMode.LastFrame or VideoConditioningMode.FirstLastFrame
            && !CurrentProfile.EffectiveMedia.FirstLastFrame)
            return Pick("当前模型不能同时使用接拍画面和尾帧。", "This model cannot combine a continuation and an ending frame.");
        return FinishIssue(story.Finish);
    }

    private static VideoMediaInputs PictureInputs(VideoMediaInputs media, VideoFinish finish)
    {
        media = media.ActiveInputs();
        if (finish.MusicPath == null || !VideoMediaCapabilities.IsReferenceFamily(media.Mode)) return media;
        var audio = media.ResolvedReferenceAudios().Where(p => !string.Equals(p, finish.MusicPath, StringComparison.OrdinalIgnoreCase)).ToArray();
        if (audio.Length == 0 && media.ResolvedReferenceImages().Count == 0 && media.ResolvedReferenceVideos().Count == 0)
            return VideoMediaInputs.TextOnly;
        return media with { ReferenceAudioPaths = audio };
    }

    private static VideoConditioningMode SceneMode(VideoConditioningMode original, int i, int length)
    {
        if (length == 1 || VideoMediaCapabilities.IsReferenceFamily(original)) return original;
        if (i == 0) return original switch
        {
            VideoConditioningMode.FirstLastFrame => VideoConditioningMode.FirstFrame,
            VideoConditioningMode.LastFrame => VideoConditioningMode.Text,
            _ => original,
        };
        return i == length-1 && original is VideoConditioningMode.LastFrame or VideoConditioningMode.FirstLastFrame
            ? VideoConditioningMode.FirstLastFrame : VideoConditioningMode.FirstFrame;
    }

    private string SceneSubmission(VideoScene scene, VideoGenerationSettings settings, VideoConditioningMode mode,
        IReadOnlyList<VideoMediaFact>? facts = null)
    {
        var description = scene.Prompt;
        if (scene.SubjectReference && VideoMediaCapabilities.IsReferenceFamily(mode))
        {
            var english = !System.Text.RegularExpressions.Regex.IsMatch(description,@"[\u3400-\u9fff]");
            var mayExit = VideoReviewRequest.AllowsExit(description);
            description += english ? "\nUse <Picture 1> for the subject's appearance only. " +
                (mayExit ? "Follow the requested action in the new location." : "Keep the subject visible throughout in the new setting.")
                : "\n<Picture 1> 只用于主体外观参考。" + (mayExit ? "" : "主体始终清晰留在画面中，") + "场景按本镜要求重新取景。";
        }
        var plan = VideoCreationPlan.Build(description, facts, settings, CurrentProfile.Capabilities, VideoQuality.Manual,
            parametersWereSetManually: true, durationManual: true, selectedMode: mode);
        var text = VideoCreationPrompt.Enhance(description, plan, CurrentPhrases());
        return VideoPromptComposer.ForSubmission(text, settings.DurationSeconds, mode).ReplaceLineEndings("\n");
    }

    private (string Path, DateTime Stamp, long Length, bool FrameOnly, string Hash)? _lastShotWorkflow;

    private bool UsesFrameModel() => WorkflowIdentity().FrameOnly;

    private (bool FrameOnly, string? Hash) WorkflowIdentity()
    {
        try
        {
            var file = new FileInfo(WorkflowFile(CurrentProfile));
            if (!file.Exists) return default;
            if (_lastShotWorkflow is { } previous && previous.Path == file.FullName &&
                previous.Stamp == file.LastWriteTimeUtc && previous.Length == file.Length)
                return (previous.FrameOnly, previous.Hash);
            var bytes = File.ReadAllBytes(file.FullName);
            var hash = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(bytes));
            var result = VideoStory.UsesFrameModel(System.Text.Encoding.UTF8.GetString(bytes).TrimStart('\ufeff'));
            _lastShotWorkflow = (file.FullName,file.LastWriteTimeUtc,file.Length,result,hash);
            return (result,hash);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or InvalidOperationException)
        {
            return default;
        }
    }

    private VideoShotView StoryView(VideoStory story, VideoCreationPlan creation, string files, string warning,
        bool rebind, bool conflict)
    {
        var settings = creation.SuggestedSettings;
        var mode = PictureInputs(ReadMediaInputs(), story.Finish).Mode;
        var originalFirst = story.Scenes[0].Prompt;
        var identity = WorkflowIdentity();
        story = story.ForLocationChanges(identity.FrameOnly,mode);
        List<VideoRunKey>? expected = story.Scenes.Length > 1 && creation.WaitEstimate != null ? [] : null;
        var shots = story.Scenes.Select((s,i) =>
        {
            var route = s.FreshLocation ? VideoConditioningMode.Text : SceneMode(mode, i, story.Scenes.Length);
            var anchor = s.ChangePlace && route == VideoConditioningMode.FirstFrame && i > 0
                && CurrentProfile.EffectiveMedia.MaxReferenceImages > 0;
            var planned = s with { SubjectReference = anchor };
            if (anchor) route = VideoConditioningMode.SingleReferenceImage;
            var shotSettings = settings with { DurationSeconds = (int)s.Seconds };
            expected?.Add(VideoRunKey.From(CurrentProfile.Id,planned.Prompt,shotSettings,route,identity.Hash));
            return planned with { Submitted = SceneSubmission(planned,shotSettings,
                route, i == 0 || VideoMediaCapabilities.IsReferenceFamily(mode) ? creation.Media : null) };
        }).ToArray();
        var total = (int)shots.Sum(s => s.Seconds);
        var lengths = shots.All(s => s.Seconds == shots[0].Seconds)
            ? $"{shots.Length} × {shots[0].Seconds:0} s" : string.Join(" + ", shots.Select(s => $"{s.Seconds:0}"))+" s";
        var title = shots.Length == 1 ? Pick($"{total} 秒", $"{total} s")
            : Pick($"{total} 秒 · {shots.Length} 镜（{lengths}）", $"{total} s · {shots.Length} shots ({lengths})");
        string Brief(string text) => new System.Globalization.StringInfo(text) is { LengthInTextElements: > 16 } info
            ? info.SubstringByTextElements(0, 16)+"…" : text;
        var sequence = string.Join(" → ", shots.Select(s => Brief(s.Action)));
        var post = FinishCaption(ChooseVoice(story.Finish,story.Original));
        var totalWait = expected == null ? null : _filmHistory?.SeriesSeconds(expected);
        var duration = totalWait is { } elapsed
            ? Pick($"生成约 {EstimateTime(elapsed)}",$"Generation ~{EstimateTime(elapsed)}") : "";
        var summary = string.Join("  /  ", new[] { title, duration, post, sequence, WorkflowCaption(settings),
            creation.ReducedForMemory ? Pick("已减小画幅","Reduced size") : "",
            EstimateLabel(creation.WaitEstimate, shots.Length > 1) }.Where(s => s.Length > 0));
        string Label(int index) => Pick($"第 {index+1} 镜", $"Shot {index+1}");
        var actual = string.Join("\n\n", shots.Select((s,i) => $"{Label(i)}   {s.Seconds:0} s\n{s.Submitted}"));
        var hints = new List<string>();
        if (shots.Length > 1)
            hints.Add(shots.Any(s=>s.FreshLocation)
                ? Pick("换地点时按主体描述重新取景，同一场景接上一镜末帧。完成后自动合成。",
                       "Use the character description in a new setting. Continue the last frame within a scene, then join.")
                : shots.Any(s=>s.SubjectReference)
                ? Pick("换地点时从第一镜提取主体参考图，同一场景接上前一镜末帧。完成后自动合成。",
                       "Use a frame from shot 1 as an appearance reference when locations change. Continue the last frame within a scene, then join.")
                : VideoMediaCapabilities.IsReferenceFamily(mode)
                ? Pick("每镜沿用所选参考素材，完成后合成。", "Keep all chosen references in every shot, then join.")
                : Pick("下一镜接上上一镜的末帧，拍完自动合成。", "Carry the last frame forward, then join the shots."));
        if (totalWait != null)
            hints.Add(Pick("用时根据本机各镜相似任务估算，排队和后期另计。",
                "Based on similar shots on this computer. Queueing and finishing time are extra."));
        if (shots[0].Prompt != originalFirst)
            hints.Add(Pick("默认外观可在描述里改写。","You can change the suggested appearance in your description.") +
                " " + shots[0].Prompt[(originalFirst.Length+1)..]);
        if (post.Length > 0) hints.Add(post);
        if (files.Length != 0) hints.Add(files);
        return new(actual, summary, string.Join("\n",hints), warning, rebind, conflict,
            DurationConflict: warning.Length > 0 && !conflict, Story: story with { Scenes = shots });
    }

    private async Task<VideoQueuedJob?> PrepareStoryAsync(VideoStory story, VideoGenerationSettings settings,
        VideoMediaInputs media)
    {
        var session = ActiveSession;
        var profile = CurrentProfile;
        var input = AuthoredTags;
        var signature = InspectionKey(CreationPaths());
        var picture = PictureInputs(media, story.Finish);
        var first = story.Scenes[0];
        var initial = picture with { Mode = SceneMode(picture.Mode, 0, story.Scenes.Length) };
        var job = await PrepareTakeAsync(first.Submitted!, settings with { DurationSeconds = (int)first.Seconds }, initial.ActiveInputs(), false);
        if (job == null) return null;
        _preparingTake = true;
        StartVideoButton.IsEnabled = false;
        try
        {
            var film = story.Bind(profile.Capabilities.FramesPerSecond);
            var recipeMedia = media.ActiveInputs();
            var allInputs = await VideoVersionFiles.InputsAsync(recipeMedia);
            var source = session.Versions.FirstOrDefault(v=>v.Id==session.DraftSourceId);
            if (source != null && session.OriginalFilm(source)?.Recipe is { } previous &&
                VideoVersionFiles.ChangedInput(previous.MediaHashes,allInputs)!=null)
                throw new InvalidDataException("source-changed");
            if (job.Origin == null || VideoVersionFiles.ChangedInput(job.Origin.MediaHashes,allInputs)!=null)
                throw new InvalidDataException("source-changed");
            var end = story.Scenes.Length > 1 ? picture.LastFramePath : null;
            film = film with
            {
                Recipe = new(job.Origin.Editor with { Text=story.Original, Storyboard = _storyboardDraft is { } draft && draft.Matches(story.Original) ? draft : null },recipeMedia,allInputs,profile.Id,
                    job.Origin.WorkflowSha256,_automaticDuration),
                Finish = await BindFinishAsync(ChooseVoice(story.Finish,story.Original), CancellationToken.None),
                ClosingFrame = end,
                ClosingHash = string.IsNullOrEmpty(end) ? null : await VideoVersionFiles.DigestAsync(end)
            };
            if (_detaching || !IsViewingSession(session.Id) || CurrentProfile.Id != profile.Id
                || input != AuthoredTags || signature != InspectionKey(CreationPaths())) return null;
            if (VideoPromptComposer.Inspect(first.Submitted!).RequiresSilentOutput)
            {
                if (film.Finish.HasVoice || film.Finish.MusicPath != null)
                    throw new InvalidDataException("audio-conflict");
                film = film with { Finish = film.Finish with { Silent = true } };
            }
            return job with { Film = film, FilmIndex = 0, Origin = job.Origin! with { Editor = new(first.Prompt) } };
        }
        catch (Exception error) when (error is not OutOfMemoryException)
        {
            if (IsViewingSession(session.Id)) ShowVersionMessage(StudioError(error));
            return null;
        }
        finally
        {
            _preparingTake = false;
            if (!_detaching) StartVideoButton.IsEnabled = _clipOperation == null;
        }
    }
}
