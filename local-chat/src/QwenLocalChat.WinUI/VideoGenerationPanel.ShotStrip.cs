using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private bool? _shotStripExpanded;
    private int _selectedStripShot;
    private string? _shotStripKey;
    private CancellationTokenSource? _shotStripFrames;
    private readonly List<Image> _shotImages = [];
    private int? _pausedShot;

    // A paused native player may update its clock before presenting the seek.
    // Use the decoded first frame of that shot until playback or another seek.
    private void ShowPausedShot(int? index)
    {
        _seekFrame?.Cancel();
        _seekFrame = null;
        _pausedShot = index;
        if (index is null) _pausedPosition = null;
        if (ShotPauseFrame is null) return;
        var source = index is int n && n >= 0 && n < _shotImages.Count ? _shotImages[n].Source : null;
        ShotPauseFrame.Source = source;
        ShotPauseFrame.Visibility = source is null ? Visibility.Collapsed : Visibility.Visible;
    }

    private void ResetShotStrip()
    {
        _shotStripFrames?.Cancel();
        _shotStripKey = null;
        ShowPausedShot(null);
        _shotImages.Clear();
        VideoShotStripCards.Children.Clear();
    }

    private void RefreshShotStrip()
    {
        if (VideoShotStrip is null) return;
        var session = _sessions.Sessions.Count == 0 ? null : _sessions.Active;
        var clip = session?.SelectedVersion;
        // A derived trim may inherit the script, but not its original cut points.
        if (_detaching || clip?.Edit?.Film is not { Scenes.Length: > 1 } film || clip.OutputPath != _previewOutputPath
            || _clipSeconds <= 0 || !File.Exists(clip.OutputPath))
        {
            if (_shotStripKey != null) ResetShotStrip();
            VideoShotStrip.Visibility = Visibility.Collapsed;
            return;
        }
        var key = $"{session!.Id}:{clip!.Id}:{clip.OutputSha256}:{_previewLoadVersion}";
        if (_shotStripKey != key)
        {
            ResetShotStrip();
            _shotStripKey = key;
            // A new selected version is a different timeline: never carry an
            // old take's active shot into it.
            _selectedStripShot = 0;
            _shotStripExpanded ??= true;
        }
        // Returning to a source can expand the same key after a collapsed reload.
        // A missing bitmap still has a card, so refresh never loops on decode failure.
        if (_shotStripExpanded == true && _shotImages.Count == 0) BuildShotStrip(session, clip, film, key);
        VideoShotStrip.Visibility = Visibility.Visible;
        UpdateShotStripPresentation(session, clip, film);
    }

    private void BuildShotStrip(VideoSession session, VideoClipVersion clip, VideoFilmPlan film, string key)
    {
        _shotStripFrames?.Cancel();
        for (var index = _shotImages.Count; index < film.Scenes.Length; index++)
        {
            var button = new Button { Tag = index, MinWidth = 118, Padding = new Thickness(4), Style = (Style)Application.Current.Resources["QuietToolbarButtonStyle"] };
            AutomationProperties.SetAutomationId(button, $"VideoShotStripShot_{index + 1}");
            AutomationProperties.SetName(button, Pick($"定位第 {index + 1} 镜", $"Go to shot {index + 1}"));
            button.Click += VideoShotStripShot_Click;
            var image = new Image { Width = 78, Height = 44, Stretch = Stretch.Uniform };
            _shotImages.Add(image);
            AutomationProperties.SetAutomationId(image, $"VideoShotStripThumb_{index + 1}");
            var caption = new TextBlock { Text = Pick($"第 {index + 1} 镜", $"Shot {index + 1}"), TextTrimming = TextTrimming.CharacterEllipsis,
                VerticalAlignment = VerticalAlignment.Center, Style = (Style)Application.Current.Resources["ComposerMetaTextStyle"] };
            button.Content = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 5, Children = { image, caption } };
            VideoShotStripCards.Children.Add(button);
        }
        if (_shotImages.All(img => img.Source != null)) return;
        _shotStripFrames = CancellationTokenSource.CreateLinkedTokenSource(_reviewStop.Token);
        _ = LoadShotStripFramesAsync(session, clip, film, key, _shotStripFrames);
    }

    private async Task LoadShotStripFramesAsync(VideoSession session, VideoClipVersion clip, VideoFilmPlan film, string key,
        CancellationTokenSource loading)
    {
        var token = loading.Token;
        try
        {
            var profile = CurrentProfileOrNull();
            if (_sessionStore is null || profile is null) return;
            var folder = Path.Combine(Path.GetDirectoryName(_sessionStore.Path)!, "video-clips");
            Directory.CreateDirectory(folder);
            var times = film.ShotClock().Seconds;
            for (var index = 0; index < film.Scenes.Length; index++)
            {
                var seconds = Math.Clamp(times[index], 0, Math.Max(0, _clipSeconds - .01));
                if (_shotImages[index].Source != null) continue;
                var frame = Path.Combine(folder, $"strip-{Guid.NewGuid():N}.png");
                try
                {
                    await new VideoClipProcessor(profile.Service.ComfyUiRoot).FrameAsync(clip, frame, VideoClipProcessor.FrameTime(seconds), token);
                    var image = await VideoClipEditDialog.ReadImageAsync(frame);
                    if (token.IsCancellationRequested || _detaching || _shotStripKey != key || !StillSelected(session, clip)) return;
                    _shotImages[index].Source = image;
                    if (_pausedShot == index) ShowPausedShot(index);
                }
                finally { try { File.Delete(frame); } catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { } }
            }
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception ex) when (ex is not OutOfMemoryException)
        {
            if (!token.IsCancellationRequested && _shotStripKey == key && StillSelected(session, clip)) VideoShotStripStatus.Text = Pick("缩略图暂不可用，仍可定位镜头。", "Thumbnails are unavailable; shots can still be selected.");
        }
        finally
        {
            if (ReferenceEquals(_shotStripFrames, loading)) _shotStripFrames = null;
            loading.Dispose();
        }
    }

    private void UpdateShotStripPresentation(VideoSession session, VideoClipVersion clip, VideoFilmPlan film)
    {
        var expanded = _shotStripExpanded == true;
        VideoShotStripItems.Visibility = expanded ? Visibility.Visible : Visibility.Collapsed;
        VideoShotStripToggleGlyph.Glyph = expanded ? "\uE70D" : "\uE70E";
        VideoShotStripLabel.Text = Pick($"镜头缩略条 · {film.Scenes.Length} 镜", $"Shot strip · {film.Scenes.Length}");
        AutomationProperties.SetName(VideoShotStripToggle, expanded ? Pick("收起镜头缩略条", "Collapse shot strip") : Pick("展开镜头缩略条", "Expand shot strip"));
        VideoShotStripStatus.Text = Pick($"已选第 {_selectedStripShot + 1} 镜 · 点缩略图定位", $"Shot {_selectedStripShot + 1} selected · Click a thumbnail to seek");
        var busy = _checkingVersion || _preparingTake || IsActiveSessionGenerating || IsActiveSessionQueued || _clipOperation is not null;
        StudioShot.Content = Pick("取帧与字幕","Frame & text");
        StudioShot.IsEnabled = !busy && StillSelected(session, clip) && clip.OutputPath == _previewOutputPath;
        VideoShotStripRetakeButton.Content = Pick($"只重拍第 {_selectedStripShot + 1} 镜", $"Retake shot {_selectedStripShot + 1}");
        VideoShotStripRetakeButton.IsEnabled = !busy && StillSelected(session, clip) && clip.OutputPath == _previewOutputPath;
        for (var index = 0; index < VideoShotStripCards.Children.Count; index++)
            if (VideoShotStripCards.Children[index] is Button button)
                button.Opacity = index == _selectedStripShot ? 1 : .72;
    }

    private void VideoShotStripToggle_Click(object sender, RoutedEventArgs e)
    {
        _shotStripExpanded = _shotStripExpanded != true;
        if (_shotStripExpanded != true)
            _shotStripFrames?.Cancel();
        else if (_sessions.Sessions.Count > 0 && _sessions.Active.SelectedVersion is { } clip
            && clip.Edit?.Film is { Scenes.Length: > 1 } film && _shotStripKey is { } key)
            BuildShotStrip(_sessions.Active, clip, film, key);
        RefreshShotStrip();
    }

    private void VideoShotStripShot_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: int index } || _sessions.Sessions.Count == 0 || _sessions.Active.SelectedVersion is not { } clip) return;
        var film = clip.Edit?.Film;
        if (film is null || index >= film.Scenes.Length || clip.OutputPath != _previewOutputPath) return;
        _selectedStripShot = index;
        var seconds = film.ShotClock().Seconds[index];
        if (VideoPreview.MediaPlayer?.PlaybackSession is { } playback)
        {
            VideoPreview.MediaPlayer.Pause();
            SeekPreview(playback, Math.Clamp(seconds, 0, Math.Max(0, _clipSeconds - .01)), shot: index);
            UpdatePreviewTimeline();
        }
        RefreshShotStrip();
    }

    private void VideoShotStripRetakeButton_Click(object sender, RoutedEventArgs e)
    {
        if (_sessions.Sessions.Count == 0 || _sessions.Active.SelectedVersion is not { } clip) return;
        PrepareSingleShotRetake(clip, _selectedStripShot + 1);
    }

    private bool PrepareSingleShotRetake(VideoClipVersion clip, int shot)
    {
        var owner = ActiveSession;
        // Keep this in the same grammar accepted by VideoEditPlanner; this is
        // a draft command, never an implicit submission.
        var command = Pick($"只重拍第{shot}镜，", $"Reshoot shot {shot}, ");
        if (_detaching || !StillSelected(owner, clip) || clip.OutputPath != _previewOutputPath
            || HasAppliedTemplate || DescribeEdit(ComposerText) is not null || DescribeEdit(command) is null)
        {
            ShowVersionMessage(Pick("已保留当前模板或修改要求。请先完成当前编辑，再选择要重拍的镜头。",
                "The current template or edit was kept. Finish the current edit before preparing a retake."));
            return false;
        }
        FlushActiveDraft();
        VideoPromptInput.Text = command;
        VideoPromptInput.SelectionStart = VideoPromptInput.Text.Length;
        // The editor tracks the retake separately from the independent creation draft.
        RememberComposerChange();
        var fromPlayback = WatchingClip;
        ShowClipEditor();
        // Make room for the player when the editor shares a short column.
        // The same toggle remains available without changing the chosen shot.
        if (fromPlayback && !IsVideoStudioSplitLayout && _shotStripExpanded == true)
        {
            _shotStripExpanded = false;
            _shotStripFrames?.Cancel();
            RefreshShotStrip();
        }
        ShowVersionMessage(Pick("已填入单镜重拍要求；补充动作后再点生成。原版会保留。",
            "Single-shot retake is prepared. Add the action, then choose Generate. The original remains."));
        return true;
    }
}
