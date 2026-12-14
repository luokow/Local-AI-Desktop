using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private double _clipSeconds;
    private bool _resolvingShot;
    private string? _composerSession, _previousText, _beforeRequest, _commandTarget;

    private void ResetComposerHistory(VideoSession session)
    {
        _composerSession = session.Id;
        _previousText = session.DraftPrompt;
        _beforeRequest = _commandTarget = null;
    }

    // Preserve a stable draft when Select All, paste or IME composition replaces it.
    // A partially typed edit may have crossed the autosave threshold already.
    private void RememberComposerChange()
    {
        if (_sessions.Sessions.Count == 0 || HasAppliedTemplate) return;
        var session = ActiveSession;
        if (_composerSession != session.Id) ResetComposerHistory(session);
        var prior = _previousText ?? "";
        var input = VideoPromptInput.Text;
        if (input == prior) return;
        var edit = DescribeEdit(input);
        if (_commandTarget == null && !string.IsNullOrWhiteSpace(prior) &&
            (input.Length == 0 || edit != null || (!input.StartsWith(prior) && !prior.StartsWith(input))))
        {
            if (_beforeRequest is null || input.Length == 0 || !input.StartsWith(prior, StringComparison.Ordinal)
                && !prior.StartsWith(input, StringComparison.Ordinal))
                _beforeRequest = prior;
        }
        _previousText = input;
        _commandTarget = edit is null ? null : _commandTarget ?? session.SelectedVersionId;
    }

    private string TextBeforeEdit(VideoSession session)
        => _composerSession == session.Id ? _beforeRequest ?? session.DraftPrompt : session.DraftPrompt;

    private void RestoreComposerText(VideoSession session)
    {
        var original = TextBeforeEdit(session);
        session.DraftPrompt = original;
        ResetComposerHistory(session);
        VideoPromptInput.Text = original;
        VideoPromptInput.SelectionStart = original.Length;
        RefreshShotPreview();
    }

    private VideoEditPlan? DescribeEdit(string? input)
    {
        if (_sessions.Sessions.Count == 0 || HasAppliedTemplate || string.IsNullOrWhiteSpace(input)
            || input.Length > 1500
            || input.Contains("integrated_multimodal_description:", StringComparison.OrdinalIgnoreCase)
            || input.Contains("detailed_description:", StringComparison.OrdinalIgnoreCase)) return null;
        if (ActiveSession.SelectedVersion is not { } clip)
            return VideoEditPlanner.NamesExistingTake(input)
                && VideoEditPlanner.Plan(input, new(0, false)).Kind != VideoEditIntentKind.None
                ? new(VideoEditIntentKind.Ambiguous) : null;
        if (input.Trim() == clip.Request?.Origin?.Editor.Text.Trim()) return null;
        var prior = ActiveSession.Versions.ToList().IndexOf(clip) > 0;
        var position = _previewOutputPath == clip.OutputPath
            ? VideoPreview.MediaPlayer?.PlaybackSession.Position.TotalSeconds ?? 0 : 0;
        var audio = VideoMediaCapabilities.IsReferenceFamily(_conditioningMode) && _referenceAudioPaths.Count == 1
            ? _referenceAudioPaths[0] : null;
        var edit = VideoEditPlanner.Plan(input, new VideoEditContext(
            clip.Edit?.DurationSeconds ?? _clipSeconds, clip.Edit?.HasAudio ?? true, position,
            CurrentProfileOrNull()?.EffectiveMedia.FirstFrame == true, prior, audio));
        return edit.Kind == VideoEditIntentKind.None ? null : edit;
    }

    private string EditIssue(VideoEditPlan plan)
    {
        if (ActiveSession.SelectedVersion is null)
            return Pick("请先选择要修改的成片。", "Select a take to edit first.");
        if (_commandTarget != null && _commandTarget != ActiveSession.SelectedVersionId)
            return Pick("成片已经切换。请重新输入这版的修改要求。", "The selected take changed. Re-enter the edit for this take.");
        if (plan.Kind != VideoEditIntentKind.RestorePrevious &&
            (_previewOutputPath is null || ActiveSession.SelectedVersion?.OutputPath != _previewOutputPath))
            return Pick("请先打开当前成片。", "Open the selected take first.");
        if (IsActiveSessionQueued || IsActiveSessionGenerating)
            return Pick("当前任务结束后再修改这版。", "Finish this job before editing the take.");
        if (plan.Kind != VideoEditIntentKind.Ambiguous) return "";
        return plan.Reason switch
        {
            VideoEditReason.NoAudio => Pick("这版已经没有声音，无需另存。", "This take is already silent."),
            VideoEditReason.NoPreviousVersion => Pick("还没有上一版。", "No earlier take."),
            VideoEditReason.MixedAudio => Pick("配乐和环境声可能混在一起，不能单独去除。已保留原声。", "Music may be mixed with ambient sound. Original audio kept."),
            VideoEditReason.ReplacementAudioRequired => Pick("请拖入一段音频，并明确是否替换全部原声。", "Drop one audio file and specify whether to replace all audio."),
            VideoEditReason.InvalidKeepDuration => Pick("请指定成片范围内的起止时间。", "Choose times within this take."),
            VideoEditReason.ContinuationUnavailable => Pick("当前模型不支持从这一帧接拍。", "This model cannot continue from a frame."),
            _ => Pick("请说明要保留的部分，或分开描述这次修改。", "Specify what to keep, or separate these edits.")
        };
    }

    private VideoShotView EditView(VideoEditPlan plan)
    {
        if (ActiveSession.SelectedVersion is not { } clip)
        {
            var missing = EditIssue(plan);
            return new(missing, missing, "", missing, false, false, Pick("查看说明", "Review"));
        }
        var label = TakeLabel(ActiveSession.Versions.ToList().IndexOf(clip) + 1);
        var problem = EditIssue(plan);
        var action = plan.Kind switch
        {
            VideoEditIntentKind.Continue => Pick("准备接拍", "Continue"),
            VideoEditIntentKind.Regenerate => Pick("准备重拍", "Revise shot"),
            VideoEditIntentKind.RestorePrevious => Pick("回到上版", "Go back"),
            VideoEditIntentKind.Ambiguous => Pick("查看说明", "Review"),
            _ => Pick("另存新版", "Save copy")
        };
        var detail = plan.Kind switch
        {
            VideoEditIntentKind.Continue => Pick($"从 {plan.ContinuationSeconds:0.###} 秒取帧，原片保留，暂不生成",
                $"Use frame at {plan.ContinuationSeconds:0.###} s. Keep original. No generation yet."),
            VideoEditIntentKind.Regenerate => Pick("沿用素材和参数并准备新草稿，确认后再生成", "Reuse original inputs and settings. Review before generating."),
            VideoEditIntentKind.RestorePrevious => Pick("切回上一版并取回可核对的拍摄参数", "Open the previous take and recover its verified settings."),
            _ when plan.Changes is { } changes => EditName(changes)
                + (changes.Trimmed ? $" {changes.StartSeconds:0.###}–{changes.EndSeconds ?? _clipSeconds:0.###} s" : "")
                + (changes.ReplacesAudio ? " · " + Path.GetFileName(changes.ReplacementAudioPath) : "")
                + Pick(" · 本地处理，不重新生成", " · Local edit, no generation"),
            _ => problem
        };
        var summary = $"{label} · {detail}";
        return new(summary, summary, Path.GetFileName(clip.OutputPath), problem, false, false, action);
    }

    private async Task ExecuteEditAsync(VideoEditPlan plan)
    {
        var session = ActiveSession;
        var issue = EditIssue(plan);
        if (issue.Length > 0) { ShowVersionMessage(issue); RefreshShotPreview(); return; }
        if (session.SelectedVersion is not { } version) return;
        RestoreComposerText(session);
        FlushActiveDraft();
        if (plan.IsLocalExport || plan.Kind == VideoEditIntentKind.Continue)
        {
            await OperateOnClipAsync(plan.Kind == VideoEditIntentKind.Continue ? ClipAction.Continue : ClipAction.Edit, plan);
            return;
        }
        if (plan.Kind == VideoEditIntentKind.RestorePrevious)
        {
            var index = session.Versions.ToList().IndexOf(version) - 1;
            if (index < 0) return;
            var previous = session.Versions[index];
            if (!session.SelectVersion(previous.Id)) return;
            ClearVideoPreview();
            UpdateVideoResultPresentation();
            PersistSessions();
            await TryOpenVersionAsync(previous.OutputPath, session.Id);
            if (!StillSelected(session, previous) || _previewOutputPath != previous.OutputPath) return;
            await ReuseSelectedVersionAsync();
        }
        else if (plan.Kind == VideoEditIntentKind.Regenerate)
        {
            await ReuseSelectedVersionAsync(plan.RegenerationPrompt);
        }
    }
}
