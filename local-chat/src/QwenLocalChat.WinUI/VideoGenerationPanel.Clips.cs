using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private enum ClipAction { Mute, Edit, Continue }
    private CancellationTokenSource? _clipOperation;

    private async void MuteVideoClipButton_Click(object sender, RoutedEventArgs e)
        => await OperateOnClipAsync(ClipAction.Mute);

    private async void EditVideoClipButton_Click(object sender, RoutedEventArgs e)
        => await OperateOnClipAsync(ClipAction.Edit);

    private async void ContinueVideoClipButton_Click(object sender, RoutedEventArgs e)
        => await OperateOnClipAsync(ClipAction.Continue);

    private void CancelVideoClipButton_Click(object sender, RoutedEventArgs e)
        => _clipOperation?.Cancel();

    private void RefreshClipActions(VideoClipVersion? clip, bool busy)
    {
        var editing = _clipOperation is not null;
        var ready = !busy && !editing && clip is not null && clip.OutputPath == _previewOutputPath;
        MuteVideoClipButton.IsEnabled = ready && clip?.Edit?.HasAudio != false;
        EditVideoClipButton.IsEnabled = ready;
        ContinueVideoClipButton.IsEnabled = ready && CurrentProfileOrNull()?.EffectiveMedia.FirstFrame == true;
        MuteVideoClipButton.Visibility = EditVideoClipButton.Visibility = ContinueVideoClipButton.Visibility =
            editing ? Visibility.Collapsed : Visibility.Visible;
        CancelVideoClipButton.Visibility = editing ? Visibility.Visible : Visibility.Collapsed;
    }

    private string FirstFrameLabel()
    {
        if (string.IsNullOrWhiteSpace(_firstFramePath)) return Pick("未选择", "Not selected");
        if (_sessions.Sessions.Count > 0 && _sessions.Active is { DraftContinuation: { } frame } session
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
        if (change.Trimmed) parts.Add(Pick("截取片段", "Trimmed"));
        if (change.Cropped) parts.Add(Pick("裁剪画面", "Cropped"));
        if (change.Mute) parts.Add(Pick("静音", "Muted"));
        return string.Join(" · ", parts);
    }

    private async Task OperateOnClipAsync(ClipAction action)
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
            var position = player?.PlaybackSession.Position ?? TimeSpan.Zero;
            FlushActiveDraft();
            RefreshVersionActions();
            StartVideoButton.IsEnabled = false;
            ShowVersionMessage(action == ClipAction.Mute
                ? Pick("正在另存静音版…", "Saving silent copy…")
                : Pick("正在提取当前画面…", "Reading the current frame…"));
            var processor = new VideoClipProcessor(profile.Service.ComfyUiRoot);
            var folder = Path.Combine(Path.GetDirectoryName(_sessionStore.Path)!, "video-clips");
            Directory.CreateDirectory(folder);
            var key = Guid.NewGuid().ToString("N");
            var change = new VideoClipChanges(Mute: true);
            if (action != ClipAction.Mute)
            {
                pendingImage = Path.Combine(folder, $"frame-{key}.png");
                var info = await processor.FrameAsync(version, pendingImage, position, operation.Token);
                operation.Token.ThrowIfCancellationRequested();
                if (!Current()) return;
                if (action == ClipAction.Continue)
                {
                    var sha = await VideoVersionFiles.DigestAsync(pendingImage, operation.Token);
                    if (!Current()) return;
                    FlushActiveDraft();
                    var frame = new VideoContinuation(pendingImage, sha, info.FrameSeconds, info.FrameIndex);
                    if (!session.ContinueFrom(version, frame)) return;
                    pendingImage = null;
                    PersistSessions();
                    await ApplySessionToUiAsync(session, preservePreview: true);
                    if (!Current()) return;
                    var take = TakeLabel(session.Versions.ToList().IndexOf(version) + 1);
                    ShowVersionMessage(IsEnglish
                        ? $"Next shot starts at {info.FrameSeconds:0.###} s of {take}. Describe what happens next."
                        : $"已取{take} {info.FrameSeconds:0.###} 秒的画面作首帧。写下接下来要拍什么。");
                    VideoPromptInput.Focus(FocusState.Programmatic);
                    return;
                }
                var dialog = new VideoClipEditDialog(info) { XamlRoot = XamlRoot, RequestedTheme = ActualTheme };
                await dialog.LoadFrameAsync(pendingImage);
                if (!Current()) return;
                if (await dialog.ShowAsync() != ContentDialogResult.Primary || dialog.Changes is null)
                {
                    if (Current()) ShowVersionMessage(Pick("已取消剪辑，原片和草稿已保留。", "Edit cancelled. Clip and draft kept."));
                    return;
                }
                if (!Current()) return;
                change = dialog.Changes;
                ShowVersionMessage(Pick("正在另存剪辑版…", "Saving edited copy…"));
            }

            pendingClip = Path.Combine(folder, $"{(change.Trimmed || change.Cropped ? "edit" : "silent")}-{key}.mp4");
            var result = await processor.ExportAsync(version, pendingClip, change, operation.Token);
            var hash = await CheckOutputAsync(pendingClip);
            operation.Token.ThrowIfCancellationRequested();
            if (!Current()) return;
            FlushActiveDraft();
            var saved = session.RecordEdit(version, pendingClip, hash,
                new(version.Id, change, result.Width, result.Height, result.DurationSeconds, result.HasAudio));
            if (saved is null) return;
            pendingClip = null;
            var title = TakeLabel(session.Versions.Count);
            var name = EditName(change);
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
                "no-audio" => Pick("这版已经没有声音，无需另存。", "This clip has no audio track. No copy needed."),
                "bad-range" => Pick("所选时段没有完整画面，请扩大范围。", "No frame in this interval. Extend the selection."),
                "no-runtime" => Pick("请检查视频模型目录中的 Python 和 PyAV。原片已保留。", "Check Python and PyAV in the video model folder. Original kept."),
                _ => Pick("未完成处理，原片已保留。", "Could not finish. Original kept. ") + error.Message,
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
