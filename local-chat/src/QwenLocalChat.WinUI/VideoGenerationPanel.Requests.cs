using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private double _clipSeconds;
    private bool _resolvingShot;
    private string? _composerSession, _previousText, _beforeRequest, _commandTarget, _clipAudioSession;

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
        if (!IsClipAudioChoice(edit)) RestoreClipAudioDraft(session);
        // A temporary edit may be pasted before autosave. Keep the latest complete
        // instruction for the prepared shot as the text to restore in that case.
        if (session.IsPreparedRetakeCommand(edit))
            _beforeRequest = input;
        else if (_commandTarget == null && !string.IsNullOrWhiteSpace(prior) &&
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

    private void ShowSavedComposerText(VideoSession session)
    {
        var original = session.DraftPrompt;
        RestoreClipAudioDraft(session);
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
        {
            var missing = VideoEditPlanner.Plan(input, new(0, false));
            return (VideoEditPlanner.NamesExistingTake(input) && missing.Kind != VideoEditIntentKind.None
                || missing.Kind is VideoEditIntentKind.Finish or VideoEditIntentKind.Reshoot or VideoEditIntentKind.Extend
                || missing.Reason is VideoEditReason.MusicRequired or VideoEditReason.MissingScript or VideoEditReason.InvalidTimeline or VideoEditReason.ContinuationUnavailable)
                ? new(VideoEditIntentKind.Ambiguous) : null;
        }
        if (input.Trim() == clip.Request?.Origin?.Editor.Text.Trim()) return null;
        if (input.Trim() == clip.Edit?.Film?.Recipe?.Editor.Text.Trim()) return null;
        var prior = ActiveSession.PreviousVersion(clip) != null;
        var position = _previewOutputPath == clip.OutputPath ? PreviewPosition().TotalSeconds : 0;
        var audio = VideoMediaCapabilities.IsReferenceFamily(_conditioningMode) && _referenceAudioPaths.Count == 1
            ? _referenceAudioPaths[0] : null;
        var edit = VideoEditPlanner.Plan(input, new VideoEditContext(
            clip.Edit?.DurationSeconds ?? _clipSeconds, clip.Edit?.HasAudio ?? true, position,
            CurrentProfileOrNull()?.EffectiveMedia.FirstFrame == true, prior, audio, clip.Edit?.Film?.LastVoice));
        return edit.Kind == VideoEditIntentKind.None ? null : edit;
    }

    private string EditIssue(VideoEditPlan plan)
    {
        if (ActiveSession.SelectedVersion is null)
            return Pick("请先选择要修改的成片。", "Select a take to edit first.");
        if (plan.Kind == VideoEditIntentKind.Reshoot && plan.ShotNumber is int shot &&
            !ActiveSession.TryResolveCreativeRetake(ActiveSession.SelectedVersion, shot, out _, out var conflict, plan.RegenerationPrompt))
        {
            if (conflict != null) return OpeningReferenceIssue(shot, conflict);
            var pending = ActiveSession.CreativeShotRetake!;
            if (ActiveSession.SelectedVersionId == pending.Anchor.VersionId && ActiveSession.IsPreparedRetakeCommand(plan) &&
                ActiveSession.FirstFramePath != pending.ImagePath)
                return ActiveSession.FirstFramePath == null
                    ? Pick($"第 {shot} 镜的首帧已移除。请选回原首帧，或在「作品」里撤销这次选用。",
                        $"Shot {shot}'s opening frame was removed. Select the original frame again or undo the selection in Works.")
                    : Pick($"第 {shot} 镜的首帧已更换。请选回原首帧，或在「作品」里撤销这次选用。",
                        $"Shot {shot}'s opening frame changed. Select the original frame again or undo the selection in Works.");
            return Pick($"修图用于原版本的第 {pending.Anchor.ShotNumber} 镜。请切回该版本并核对镜号，或先撤销首帧选用。",
                $"This opening belongs to shot {pending.Anchor.ShotNumber} of the original take. Return to that shot or undo the frame selection.");
        }
        if (_commandTarget != null && _commandTarget != ActiveSession.SelectedVersionId)
            return Pick("成片已经切换。请重新输入这版的修改要求。", "The selected take changed. Re-enter the edit for this take.");
        if (plan.Kind != VideoEditIntentKind.RestorePrevious &&
            (_previewOutputPath is null || ActiveSession.SelectedVersion?.OutputPath != _previewOutputPath))
            return Pick("请先打开当前成片。", "Open the selected take first.");
        if (IsActiveSessionQueued || IsActiveSessionGenerating)
            return Pick("当前任务结束后再修改这版。", "Finish this job before editing the take.");
        if (plan.Kind == VideoEditIntentKind.Reshoot &&
            (ActiveSession.SelectedVersion.Edit?.Film is not { } film || plan.ShotNumber is not int n ||
             n <= 0 || n > film.Scenes.Length || film.Scenes[n-1].ClipId is null))
            return Pick("请选中合成的全片，并指定其中一镜。", "Select the assembled film and specify one of its shots.");
        if (plan.JoinVersions?.Any(i => i < 1 || i > ActiveSession.Versions.Count) == true)
            return Pick("找不到指定的版本，请核对版本编号。", "Check the version numbers in this film.");
        if (plan.Kind == VideoEditIntentKind.Finish && plan.Finish is { } finish &&
            FinishIssue(finish,plan.JoinVersions==null ? ActiveSession.SelectedVersion.Edit?.Film : null) is { Length: > 0 } issue)
            return issue;
        if (plan.Kind != VideoEditIntentKind.Ambiguous) return "";
        return EditReasonMessage(plan.Reason);
    }

    private static string EditReasonMessage(VideoEditReason reason)
        => reason switch
        {
            VideoEditReason.MusicRequired => Pick("请先拖入一段音频作配乐，原声会保留。", "Drop one audio file for music. Original sound will be kept."),
            VideoEditReason.InvalidTimeline => Pick("请核对镜头编号、片长和帧率，每镜需在模型支持的时长内。", "Check shot numbers, length and frame rate. Each shot must fit the model's range."),
            VideoEditReason.MissingScript => Pick("没找到可用文稿。请用引号写出字幕或旁白内容。", "No editable script found. Enclose the caption or narration text in quotes."),
            VideoEditReason.NoAudio => Pick("这版已经没有声音，无需另存。", "This take is already silent."),
            VideoEditReason.NoPreviousVersion => Pick("还没有上一版。", "No earlier take."),
            VideoEditReason.MixedAudio => Pick("配乐和环境声可能混在一起，不能单独去除。已保留原声。", "Music may be mixed with ambient sound. Original audio kept."),
            VideoEditReason.ReplacementAudioRequired => Pick("请拖入一段音频，并明确是否替换全部原声。", "Drop one audio file and specify whether to replace all audio."),
            VideoEditReason.InvalidKeepDuration => Pick("请指定成片范围内的起止时间。", "Choose times within this take."),
            VideoEditReason.ContinuationUnavailable => Pick("当前模型不支持从这一帧接拍。", "This model cannot continue from a frame."),
            _ => Pick("请说明要保留的部分，或分开描述这次修改。", "Specify what to keep, or separate these edits.")
        };

    // ResumeFilmAsync submits the stored job. Only the editor submits this draft.
    private int? RetakeBesideSavedFilm(VideoEditPlan? plan) =>
        plan is { Kind: VideoEditIntentKind.Reshoot, ShotNumber: int shot } && shot > 0 && ResumableFilm != null
            ? shot : null;

    private VideoShotView EditView(VideoEditPlan plan)
    {
        if (ActiveSession.SelectedVersion is not { } clip)
        {
            var missing = EditIssue(plan);
            return new(missing, missing, "", missing, false, false, Pick("查看说明", "Review"));
        }
        var label = TakeLabel(ActiveSession.Versions.ToList().IndexOf(clip) + 1);
        var problem = EditIssue(plan);
        if (problem.Length>0 && plan.Finish is { HasVoice:true })
            return new($"{label} · {problem}",problem,Path.GetFileName(clip.OutputPath),problem,false,false,Pick("查看说明","Review"));
        var retake = RetakeBesideSavedFilm(plan);
        var action = plan.Kind switch
        {
            VideoEditIntentKind.Continue => Pick("准备接拍", "Continue"),
            VideoEditIntentKind.Reshoot when retake is int number => problem.Length == 0
                ? Pick($"重拍第 {number} 镜", $"Retake shot {number}") : Pick("查看说明", "Review"),
            VideoEditIntentKind.Reshoot => Pick("重拍一镜", "Reshoot"),
            VideoEditIntentKind.Extend => Pick("接拍合成", "Continue & join"),
            VideoEditIntentKind.Regenerate => Pick("准备重拍", "Revise shot"),
            VideoEditIntentKind.RestorePrevious => Pick("回到上版", "Go back"),
            VideoEditIntentKind.Ambiguous => Pick("查看说明", "Review"),
            _ => Pick("另存新版", "Save copy")
        };
        var detail = plan.Kind switch
        {
            VideoEditIntentKind.Finish => FinishPreview(plan,clip),
            VideoEditIntentKind.Reshoot => Pick($"仅重拍第 {plan.ShotNumber} 镜，再合成全片，保留旧版",
                $"Regenerate only shot {plan.ShotNumber}, reassemble and keep the old film"),
            VideoEditIntentKind.Extend => Pick($"保留前 {plan.PreserveBeforeSeconds:0.###} 秒，接拍 {ContinuationLength(clip, plan)} 秒后合成",
                $"Keep the first {plan.PreserveBeforeSeconds:0.###} s, generate {ContinuationLength(clip, plan)} s and join"),
            VideoEditIntentKind.Continue when plan.FromEnd => Pick("用最后一帧准备下一幕，保留原片，暂不生成",
                "Use the last frame for the next shot. Keep original. No generation yet."),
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
        return new(summary, summary, Path.GetFileName(clip.OutputPath), problem, false, false, action, RetakeShot: retake);
    }

    private string? _reportedRetakeIssue;

    private async Task ExecuteEditAsync(VideoEditPlan plan)
    {
        var session = ActiveSession;
        var issue = EditIssue(plan);
        if (issue.Length > 0)
        {
            _reportedRetakeIssue = RetakeBesideSavedFilm(plan) == null ? null : issue;
            ShowVersionMessage(issue);
            RefreshShotPreview();
            return;
        }
        if (session.SelectedVersion is not { } version) return;
        session.DraftPrompt = TextBeforeEdit(session);
        ShowSavedComposerText(session);
        FlushActiveDraft();
        if (plan.Kind is VideoEditIntentKind.Reshoot or VideoEditIntentKind.Extend)
        {
            await ShootEditAsync(session, version, plan);
            return;
        }
        if (plan.IsLocalExport || plan.Kind == VideoEditIntentKind.Continue)
        {
            await OperateOnClipAsync(plan.Kind == VideoEditIntentKind.Continue ? ClipAction.Continue : ClipAction.Edit, plan);
            return;
        }
        if (plan.Kind == VideoEditIntentKind.RestorePrevious)
        {
            if (session.PreviousVersion(version) is not { } previous) return;
            var serial = _previewLoadVersion;
            var draft = ComposerText;
            bool StillCurrent() => !_detaching && serial == _previewLoadVersion && StillSelected(session, version)
                && ReferenceEquals(session, ActiveSession)
                && session.PreviousVersion(version) == previous && ComposerText == draft
                && !IsActiveSessionGenerating && !IsActiveSessionQueued;
            try
            {
                using var held = await VideoSessionOutputRelocation.OpenOriginalAsync(previous);
                if (!StillCurrent()) return;
                bool Commit() => StillCurrent()
                    && VideoSessionOutputRelocation.TrySavePrevious(session, version, previous, SaveVideoSelection);
                if (!await LoadVideoPreviewAsync(previous.OutputPath, session.Id, serial, Commit)) return;
            }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException or InvalidDataException
                or ArgumentException or OperationCanceledException or InvalidOperationException or System.Runtime.InteropServices.COMException)
            {
                if (StillCurrent()) ShowVersionMessage(Pick("上一版成片无法读取或与原记录不符，已保留当前版。请检查上一版的原文件。",
                    "The previous file is unavailable or changed. Current version kept. Check the original file."));
                return;
            }
            SessionsChanged?.Invoke(this, EventArgs.Empty);
            if (!StillSelected(session, previous) || _previewOutputPath != previous.OutputPath) return;
            await ReuseSelectedVersionAsync();
        }
        else if (plan.Kind == VideoEditIntentKind.Regenerate)
        {
            await ReuseSelectedVersionAsync(plan.RegenerationPrompt);
        }
    }
}
