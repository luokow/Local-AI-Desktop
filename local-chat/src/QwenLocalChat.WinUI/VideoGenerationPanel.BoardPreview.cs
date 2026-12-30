using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    internal Task RenderBoardPreviewAsync(VideoStoryboardDraft draft, CancellationToken token)
    {
        var plan = VideoBoardPreview.FromDraft(draft);
        var shots = draft.Shots.ToArray();
        return SaveBoardPreviewAsync(plan, () => ActiveSession.StoryboardDraft is { } current &&
            current.Shots.SequenceEqual(shots) && current.Matches(ActiveSession.DraftPrompt), token);
    }

    internal Task ReplaceBoardPreviewAsync(CreativeShotAnchor anchor, VideoOpeningFrame replacement,
        string returnId, CancellationToken token)
    {
        var original = ActiveSession.SelectedVersion ?? throw new InvalidDataException("source-changed");
        var plan = VideoBoardPreview.Replace(_sessions, anchor, replacement);
        var selected = new CreativeShotRetakeDraft(anchor, replacement.Path, replacement.Sha256, "", returnId);
        return SaveBoardPreviewAsync(plan, () => StillSelected(ActiveSession, original) &&
            StillAdopted(selected), token);
    }

    private async Task SaveBoardPreviewAsync(VideoFilmPlan plan, Func<bool> stillValid, CancellationToken token)
    {
        if (_clipOperation != null || _preparingTake || _checkingVersion || _detaching ||
            _sessionStore == null || IsActiveSessionGenerating || IsActiveSessionQueued ||
            CurrentProfileOrNull() is not { } profile)
            throw new InvalidOperationException(Pick("请稍后再试，当前视频正在处理。", "Wait for the current video operation to finish."));
        var owner = ActiveSession;
        var script = ComposerText;
        using var operation = CancellationTokenSource.CreateLinkedTokenSource(token);
        _clipOperation = operation;
        try
        {
            VideoPreview.MediaPlayer?.Pause();
            RefreshVersionActions();
            StartVideoButton.IsEnabled = false;
            ShowVersionMessage(plan.ParentId is null
                ? Pick("正在按每镜时长编排画面…", "Timing the storyboard…")
                : Pick($"正在替换预演的第 {plan.Next + 1} 镜…", $"Replacing shot {plan.Next + 1} in the preview…"));
            var studio = new VideoStudio(profile.Service.ComfyUiRoot);
            bool Current() => !_detaching && IsViewingSession(owner.Id) && !IsActiveSessionGenerating &&
                !IsActiveSessionQueued && CurrentProfileOrNull()?.Id == profile.Id &&
                (plan.ParentId != null || ComposerText == script) && stillValid();
            var saved = await VideoBoardPreview.RenderAsync(studio, _sessions, _sessionStore, plan, StudioFolder(),
                (work, timeline, path, ct) => RenderTimelineAsync(studio, work, timeline, path, ct),
                Current, operation.Token);
            SessionsChanged?.Invoke(this, EventArgs.Empty);
            if (_detaching || !StillSelected(owner, saved)) return;
            ClearVideoPreview();
            UpdateVideoResultPresentation();
            ShowVersionMessage(Pick($"分镜预演 · {plan.Scenes.Length} 镜 · {plan.Duration:0.##} 秒，按原画定格播放。",
                $"Storyboard preview · {plan.Scenes.Length} shots · {plan.Duration:0.##} s. Still panels."));
            await TryOpenVersionAsync(saved.OutputPath, owner.Id);
        }
        catch (Exception error) when (error is OperationCanceledException or IOException or
                                     InvalidDataException or UnauthorizedAccessException or InvalidOperationException)
        {
            if (!_detaching && IsViewingSession(owner.Id))
                ShowVersionMessage(error is OperationCanceledException
                    ? Pick("已取消，原稿保留。", "Cancelled. Draft kept.")
                    : Pick("未能制作预演。请核对画面及保存位置，原稿保留。", "Check the stills and save location. Draft kept."));
            throw;
        }
        finally
        {
            _clipOperation = null;
            if (!_detaching)
            {
                StartVideoButton.IsEnabled = !_preparingTake;
                RefreshVersionActions();
                UpdateVideoResultLayout();
            }
        }
    }
}
