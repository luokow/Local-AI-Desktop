using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private enum ClipAction { Mute, Edit, Continue, Sign }
    private CancellationTokenSource? _clipOperation;

    private async void MuteVideoClipButton_Click(object sender, RoutedEventArgs e)
        => await OperateOnClipAsync(ClipAction.Mute);

    private async void EditVideoClipButton_Click(object sender, RoutedEventArgs e)
        => await OperateOnClipAsync(ClipAction.Edit);

    private async void ContinueVideoClipButton_Click(object sender, RoutedEventArgs e)
        => await OperateOnClipAsync(ClipAction.Continue);

    private async void VideoSignEditButton_Click(object sender, RoutedEventArgs e)
        => await OperateOnClipAsync(ClipAction.Sign);

    private void CancelVideoClipButton_Click(object sender, RoutedEventArgs e)
        => _clipOperation?.Cancel();

    private void RefreshClipActions(VideoClipVersion? clip, bool busy)
    {
        var editing = _clipOperation is not null;
        var ready = !busy && !editing && clip is not null && clip.OutputPath == _previewOutputPath;
        ShowReviewAction(clip,ready,editing);
        MuteVideoClipButton.IsEnabled = ready && clip?.Edit?.HasAudio != false;
        EditVideoClipButton.IsEnabled = ready;
        VideoSignEditButton.Content = Pick("修正片中字牌或标志", "Edit a sign or logo");
        VideoSignEditButton.IsEnabled = ready;
        VideoVoiceMixButton.Content = Pick("选择另一版的独立朗读", "Use another take's separate voice");
        VideoVoiceMixButton.IsEnabled = ready;
        ContinueVideoClipButton.IsEnabled = ready && CurrentProfileOrNull()?.EffectiveMedia.FirstFrame == true;
        MuteVideoClipButton.Visibility = EditVideoClipButton.Visibility = ContinueVideoClipButton.Visibility =
            editing ? Visibility.Collapsed : Visibility.Visible;
        VideoSignEditButton.Visibility = editing ? Visibility.Collapsed : Visibility.Visible;
        VideoVoiceMixButton.Visibility = editing ? Visibility.Collapsed : Visibility.Visible;
        CancelVideoClipButton.Visibility = editing ? Visibility.Visible : Visibility.Collapsed;
    }

    private string FirstFrameLabel()
    {
        if (string.IsNullOrWhiteSpace(_firstFramePath)) return Pick("未选择", "Not selected");
        if (_sessions.Sessions.Count > 0 && _sessions.Active is { DraftContinuation: { } frame, TransferredImages.FirstFrame: not null } session
            && string.Equals(_firstFramePath, frame.FramePath, StringComparison.OrdinalIgnoreCase))
        {
            var index = session.Versions.ToList().FindIndex(item => item.Id == session.DraftSourceId);
            if (index >= 0)
                return IsEnglish ? $"{TakeLabel(index + 1)} · {frame.FrameSeconds:0.###} s"
                    : $"{TakeLabel(index + 1)} · {frame.FrameSeconds:0.###} 秒";
        }
        return Path.GetFileName(_firstFramePath);
    }

    private static string EditName(VideoClipChanges change)
    {
        var parts = new List<string>();
        if (change.MotionRepair) parts.Add(Pick("动作轻量修复","Light motion repair"));
        if (change.Sign != null) parts.Add(Pick("字牌修正", "Sign edit"));
        if (change.VoiceSourceVersionId != null) parts.Add(Pick("独立朗读与原声", "Separate voice and original audio"));
        if (change.Trimmed) parts.Add(Pick("截取片段", "Trimmed"));
        if (change.Cropped) parts.Add(Pick("裁剪画面", "Cropped"));
        if (change.Mute) parts.Add(Pick("静音", "Muted"));
        if (change.Retimed) parts.Add($"{change.Speed:0.##}×");
        if (change.Stabilize) parts.Add(Pick("画面防抖", "Stabilized"));
        if (change.ReplacesAudio) parts.Add(Pick("替换原声", "Replaced audio"));
        return string.Join(" · ", parts);
    }

    private async Task<(VideoClipVersion, string)> SaveSilentOutputAsync(
        VideoSession session, VideoClipVersion source, string root, CancellationToken token)
    {
        // H3 may include AAC even when prompted for silence. Keep the generated
        // file and its recipe intact, and verify a lossless video-only copy.
        var fallback = Pick(" · 未能静音，已保留原片", " · Could not mute. Original kept.");
        if (_sessionStore is null) return (source, fallback);
        string? pending = null;
        try
        {
            SetRunningVideoStatus(Pick("正在另存静音版…", "Saving a silent copy…"));
            var folder = Path.Combine(Path.GetDirectoryName(_sessionStore.Path)!, "video-clips");
            Directory.CreateDirectory(folder);
            pending = Path.Combine(folder, $"silent-{Guid.NewGuid():N}.mp4");
            var change = new VideoClipChanges(Mute: true);
            var result = await new VideoClipProcessor(root).ExportAsync(source, pending, change, token);
            if (result.HasAudio) return (source, fallback);
            var hash = await CheckOutputAsync(pending);
            if (_detaching || token.IsCancellationRequested || _sessions.Find(session.Id) != session) return (source, fallback);
            var child = session.RecordEdit(source, pending, hash,
                new(source.Id, change, result.Width, result.Height, result.DurationSeconds, false));
            if (child is null) return (source, fallback);
            pending = null;
            return (child, Pick(" · 已静音，原片已保留", " · Muted. Original kept."));
        }
        catch (InvalidDataException ex) when (ex.Message == "no-audio")
        {
            return (source, Pick(" · 原片无音轨", " · No audio track."));
        }
        catch (Exception ex) when (ex is not OutOfMemoryException) { return (source, fallback); }
        finally
        {
            if (pending is not null)
                try { File.Delete(pending); }
                catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { }
        }
    }

    private async Task OperateOnClipAsync(ClipAction action, VideoEditPlan? plan = null)
    {
        if (_checkingVersion || _clipOperation is not null || _detaching || _preparingTake || IsActiveSessionGenerating
            || IsActiveSessionQueued || _sessionStore is null || _sessions.Sessions.Count == 0) return;
        var session = _sessions.Active;
        if (session.SelectedVersion is not { } version || version.OutputPath != _previewOutputPath) return;
        var serial = _previewLoadVersion;
        var profile = CurrentProfileOrNull();
        if (profile is null) return;
        using var operation = new CancellationTokenSource();
        _clipOperation = operation;
        bool Current() => !_detaching && _previewLoadVersion == serial && StillSelected(session, version)
            && _sessions.Active == session && CurrentProfileOrNull()?.Id == profile.Id
            && !IsActiveSessionGenerating && !IsActiveSessionQueued;
        string? pendingImage = null, pendingClip = null;
        try
        {
            var player = VideoPreview.MediaPlayer;
            player?.Pause();
            var position = plan?.ContinuationSeconds is { } seconds
                ? VideoClipProcessor.FrameTime(seconds) : PreviewPosition();
            var draftAtStart = ComposerText;
            FlushActiveDraft();
            RefreshVersionActions();
            StartVideoButton.IsEnabled = false;
            ShowVersionMessage(plan?.IsLocalExport == true ? Pick("正在另存新版本…", "Saving a new version…") : action == ClipAction.Mute
                ? Pick("正在另存静音版…", "Saving silent copy…")
                : Pick("正在提取当前画面…", "Reading the current frame…"));
            var processor = new VideoClipProcessor(profile.Service.ComfyUiRoot);
            var signEdit = action == ClipAction.Sign ? VideoSignSource.Resolve(session, version) : null;
            var signSource = signEdit?.Picture ?? version;
            var folder = Path.Combine(Path.GetDirectoryName(_sessionStore.Path)!, "video-clips");
            Directory.CreateDirectory(folder);
            var key = Guid.NewGuid().ToString("N");
            var change = plan?.Changes ?? new VideoClipChanges(Mute: true);
            if (action != ClipAction.Mute && plan?.IsLocalExport != true)
            {
                pendingImage = Path.Combine(folder, $"frame-{key}.png");
                var info = await processor.FrameAsync(signSource, pendingImage, position, operation.Token);
                operation.Token.ThrowIfCancellationRequested();
                if (!Current()) return;
                if (action == ClipAction.Continue)
                {
                    var sha = await VideoVersionFiles.DigestAsync(pendingImage, operation.Token);
                    if (!Current() || ComposerText != draftAtStart) return;
                    FlushActiveDraft();
                    var frame = new VideoContinuation(pendingImage, sha, info.FrameSeconds, info.FrameIndex);
                    if (!session.ContinueFrom(version, frame)) return;
                    if (plan?.RegenerationPrompt is { Length: > 0 } next)
                    {
                        var prior = session.OriginalFilm(version)?.Original ?? session.GenerationFor(version)?.Request?.Origin?.Editor.Text ?? "";
                        session.DraftPrompt = plan.FromEnd ? VideoStory.NextDirection(prior,next) : next;
                    }
                    MarkChoice(session,version,"used");
                    pendingImage = null;
                    PersistSessions();
                    await ApplySessionToUiAsync(session, preservePreview: true);
                    if (!Current()) return;
                    var take = TakeLabel(session.Versions.ToList().IndexOf(version) + 1);
                    ShowVersionMessage(plan?.RegenerationPrompt is { Length: > 0 }
                        ? Pick($"已从{take} {info.FrameSeconds:0.###} 秒准备接拍，点生成即可。原片保留。", $"Ready to continue {take} from {info.FrameSeconds:0.###} s. Generate when ready. Original kept.")
                        : IsEnglish
                        ? $"Next shot starts at {info.FrameSeconds:0.###} s of {take}. Describe what happens next."
                        : $"已取{take} {info.FrameSeconds:0.###} 秒的画面作首帧。写下接下来要拍什么。");
                    VideoPromptInput.Focus(FocusState.Programmatic);
                    return;
                }
                if (action == ClipAction.Sign)
                {
                    async Task<(double, Microsoft.UI.Xaml.Media.Imaging.BitmapImage)> FrameAt(double seconds, CancellationToken token)
                    {
                        var file = Path.Combine(folder, $"sign-frame-{Guid.NewGuid():N}.png");
                        try
                        {
                            var frameInfo = await processor.FrameAsync(signSource, file, VideoClipProcessor.FrameTime(seconds), token);
                            token.ThrowIfCancellationRequested();
                            return (frameInfo.FrameSeconds, await VideoClipEditDialog.ReadImageAsync(file));
                        }
                        finally { try { File.Delete(file); } catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { } }
                    }
                    var dialog = new VideoSignDialog(info, FrameAt, PickImagePathAsync, operation.Token, signSource.Id, signEdit!.Previous)
                        { XamlRoot = XamlRoot, RequestedTheme = ActualTheme };
                    if (await dialog.ShowEditAsync(pendingImage) != ContentDialogResult.Primary || dialog.Sign == null)
                    {
                        if (Current()) ShowVersionMessage(Pick("已取消修正，原片和草稿已保留。", "Edit cancelled. Clip and draft kept."));
                        return;
                    }
                    if (!Current()) return;
                    change = new VideoClipChanges { Sign = dialog.Sign };
                    ShowVersionMessage(Pick("正在另存修正版…", "Saving edited copy…"));
                }
                else
                {
                async Task<(double, Microsoft.UI.Xaml.Media.Imaging.BitmapImage)> ReadCut(
                    double start, double end, bool last, CancellationToken token)
                {
                    var file = Path.Combine(folder, $"cut-{Guid.NewGuid():N}.png");
                    try
                    {
                        var cut = await processor.CutFrameAsync(version, file, start, end, last, token);
                        token.ThrowIfCancellationRequested();
                        return (cut.FrameSeconds, await VideoClipEditDialog.ReadImageAsync(file));
                    }
                    finally
                    {
                        try { File.Delete(file); }
                        catch (Exception error) when (error is IOException or UnauthorizedAccessException) { }
                    }
                }
                var dialog = new VideoClipEditDialog(info, ReadCut, operation.Token) { XamlRoot = XamlRoot, RequestedTheme = ActualTheme };
                if (await dialog.ShowEditAsync(pendingImage) != ContentDialogResult.Primary || dialog.Changes is null)
                {
                    if (Current()) ShowVersionMessage(Pick("已取消剪辑，原片和草稿已保留。", "Edit cancelled. Clip and draft kept."));
                    return;
                }
                if (!Current()) return;
                change = dialog.Changes;
                ShowVersionMessage(Pick("正在另存剪辑版…", "Saving edited copy…"));
                }
            }

            VideoFilmPlan? film = null;
            VideoClipInfo result;
            if (plan?.Kind == VideoEditIntentKind.Finish)
            {
                pendingClip = Path.Combine(folder, $"film-{key}.mp4");
                (film, result) = await FinishLocalAsync(session, version, plan, profile.Service.ComfyUiRoot, pendingClip, operation.Token);
                change = new VideoClipChanges(Mute: !result.HasAudio);
            }
            else
            {
                pendingClip = Path.Combine(folder, $"{(change.Mute && !change.Trimmed && !change.Cropped && !change.Retimed ? "silent" : "edit")}-{key}.mp4");
                result = signEdit != null
                    ? await processor.ExportSignAsync(signEdit, pendingClip, change.Sign!, operation.Token)
                    : await processor.ExportAsync(version, pendingClip, change, operation.Token);
            }
            var hash = await CheckOutputAsync(pendingClip);
            operation.Token.ThrowIfCancellationRequested();
            if (!Current()) return;
            FlushActiveDraft();
            var saved = session.RecordEdit(version, pendingClip, hash,
                new(version.Id, change, result.Width, result.Height, result.DurationSeconds, result.HasAudio, film));
            if (saved is null) return;
            pendingClip = null;
            if (plan?.JoinVersions is null || film?.Scenes.Any(scene => scene.ClipId == version.Id) == true)
                MarkChoice(session,version,"used");
            BeginReview(session,saved);
            var title = TakeLabel(session.Versions.Count);
            var name = film is null ? EditName(change) : FilmTitle(film);
            var message = IsEnglish ? $"{name} saved as {title}. Original kept." : $"{name}已另存为{title}，原片已保留。";
            ShowVersionMessage(message);
            session.LastStatus = message;
            session.LastError = null;
            PersistSessions();
            SessionsChanged?.Invoke(this, EventArgs.Empty);
            ClearVideoPreview();
            UpdateVideoResultPresentation();
            await TryOpenVersionAsync(saved.OutputPath, session.Id);
        }
        catch (OperationCanceledException)
        {
            if (Current()) ShowVersionMessage(Pick("已取消，原片和草稿已保留。", "Cancelled. Clip and draft kept."));
        }
        catch (Exception error)
        {
            if (Current()) ShowVersionMessage(error.Message switch
            {
                "source-changed" => Pick("成片与原记录不符。请先找回原片。", "The clip has changed. Restore the original first."),
                "sign-history" => Pick("无法确认字牌底片，或之后还有其他剪辑。请回到修字版再改，现版已保留。",
                    "The clean picture is uncertain or there were later edits. Return to the sign edit. This version is kept."),
                "sign-streams" => Pick("成片有多条画面或音轨，无法确定该保留哪一条。已保留原片。",
                    "This clip has multiple video or audio tracks. The track to keep is unclear. Original kept."),
                "sign-audio-sync" => Pick("当前音轨与字牌底片的画面时间不符，无法安全移标。已保留原片。",
                    "The current soundtrack and the clean picture have different timing. The original is kept."),
                "no-audio" => Pick("这版已经没有声音，无需另存。", "This clip has no audio track. No copy needed."),
                "bad-range" => Pick("所选时段没有完整画面，请扩大范围。", "No frame in this interval. Extend the selection."),
                "no-motion" or "no-stabilization" or "unstable-reference" => Pick("没找到可靠的背景参照，已保留原片。", "No reliable background reference. Original kept."),
                "no-runtime" => Pick("请检查视频模型目录中的 Python 和 PyAV。原片已保留。", "Check Python and PyAV in the video model folder. Original kept."),
                _ => StudioError(error),
            });
        }
        finally
        {
            // Only our unique unaccepted files are disposable. Retain accepted assets across restarts.
            foreach (var pending in new[] { pendingImage, pendingClip })
                if (pending is not null)
                    try { File.Delete(pending); }
                    catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { }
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
