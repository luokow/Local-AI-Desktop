using Windows.Media.Playback;
using Windows.Media.Editing;
using Microsoft.UI.Xaml.Media.Imaging;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    internal bool IsRunning(string id) => _runningSessionId == id;
    internal bool IsQueued(string id) => _queue.Position(id) is not null;

    private DispatcherQueueTimer? _previewTimelineTicker;
    private bool _updatingPreviewTimeline;

    private bool _previewEnded;
    private bool _syncingVolume;
    private bool? _lastPlaying;
    private MediaPlayer? _observedPreview;
    private Windows.Foundation.TypedEventHandler<MediaPlayer, object>? _endedHandler;
    private Windows.Foundation.TypedEventHandler<MediaPlaybackSession, object>? _seekCompletedHandler;
    private bool _previewAtStart;
    private TimeSpan? _pausedPosition;

    // A paused player may report a nonzero first timestamp even after seeking to
    // zero. Use the same position as the pending or displayed frame until playback.
    private TimeSpan PreviewPosition()
    {
        var playback = VideoPreview.MediaPlayer?.PlaybackSession;
        if (playback is null) return TimeSpan.Zero;
        if (playback.PlaybackState == MediaPlaybackState.Playing) return playback.Position;
        return _pausedPosition ?? (_previewAtStart ? TimeSpan.Zero : playback.Position);
    }

    private void InitializeEditorialVideoLayout()
    {
        InitReviewLabels();
        Loaded += (_, _) =>
        {
            _previewTimelineTicker ??= DispatcherQueue.CreateTimer();
            _previewTimelineTicker.Interval = TimeSpan.FromMilliseconds(100);
            _previewTimelineTicker.IsRepeating = true;
            _previewTimelineTicker.Tick -= PreviewTimelineTicker_Tick;
            _previewTimelineTicker.Tick += PreviewTimelineTicker_Tick;
            if (_clipSeconds > 0) _previewTimelineTicker.Start();
            UpdatePreviewTimeline();
        };
        Unloaded += (_, _) =>
        {
            _previewTimelineTicker?.Stop();
            _observedPreview?.Pause();
            _seekFrame?.Cancel();
        };
    }

    private void AttachPreviewPlayer()
    {
        if (VideoPreview.MediaPlayer is not { } player || _observedPreview == player) return;
        _observedPreview = player;
        _pausedPosition = null;
        _previewAtStart = true;
        _previewEnded = false;
        _lastPlaying = null;
        var version = _previewLoadVersion;
        _seekCompletedHandler = (_, _) => DispatcherQueue.TryEnqueue(() =>
        {
            if (version == _previewLoadVersion && _observedPreview == player) _previewAtStart = false;
        });
        player.PlaybackSession.SeekCompleted += _seekCompletedHandler;
        _endedHandler = (_, _) => DispatcherQueue.TryEnqueue(() =>
        {
            if (version != _previewLoadVersion || _observedPreview != player) return;
            ShowPausedShot(null);
            _previewAtStart = false;
            _previewEnded = true;
            UpdatePreviewTimeline();
        });
        player.MediaEnded += _endedHandler;
        RefreshSound();
        SetPlaying(false);
    }

    private void DetachPreviewPlayer()
    {
        ShowPausedShot(null);
        if (_observedPreview is { } player)
        {
            if (_endedHandler is not null) player.MediaEnded -= _endedHandler;
            if (_seekCompletedHandler is not null) player.PlaybackSession.SeekCompleted -= _seekCompletedHandler;
            player.Pause();
        }
        _observedPreview = null;
        _endedHandler = null;
        _seekCompletedHandler = null;
        _previewAtStart = false;
        _previewEnded = false;
    }

    private void SetPlaying(bool playing)
    {
        if (playing) _previewAtStart = false;
        if (playing && (_pausedPosition != null || _pausedShot != null || _seekFrame != null || ShotPauseFrame.Source != null))
            ShowPausedShot(null);
        if (playing == _lastPlaying) return;
        _lastPlaying = playing;
        VideoPlayPauseIcon.Glyph = playing ? "\uE769" : "\uE768";
        var label = playing ? L("暂停", "Pause") : _previewEnded ? L("重播", "Replay") : L("播放", "Play");
        AutomationProperties.SetName(VideoPlayPauseButton, label);
        ToolTipService.SetToolTip(VideoPlayPauseButton, label);
        if (!playing) RefreshPausedContinuation();
    }

    private void VideoPreview_Tapped(object sender, TappedRoutedEventArgs e)
    {
        e.Handled = true;
        TogglePlayback();
    }

    private void VideoPlayPauseButton_Click(object sender, RoutedEventArgs e) => TogglePlayback();

    private void TogglePlayback()
    {
        AttachPreviewPlayer();
        if (_clipSeconds <= 0 || _observedPreview is not { } player) return;
        var session = player.PlaybackSession;
        if (session.PlaybackState == MediaPlaybackState.Playing)
        {
            player.Pause();
            SetPlaying(false);
            return;
        }
        var duration = session.NaturalDuration.TotalSeconds;
        if (VideoPreviewInteraction.ShouldRestart(_previewEnded, PreviewPosition().TotalSeconds, duration > 0 ? duration : _clipSeconds))
            session.Position = TimeSpan.Zero;
        _previewEnded = false;
        player.Play();
        SetPlaying(true);
    }

    private void RefreshSound()
    {
        if (_observedPreview is not { } player) return;
        var muted = player.IsMuted || player.Volume <= 0;
        _syncingVolume = true;
        try { PlaybackVolume.Value = player.Volume * 100; }
        finally { _syncingVolume = false; }
        VideoVolumeIcon.Glyph = muted ? "\uE74F" : "\uE995";
        TogglePlaybackMute.Content = muted ? L("取消静音", "Unmute") : L("静音", "Mute");
        var label = L("预览音量", "Playback volume");
        AutomationProperties.SetName(PlaybackVolume, label);
        AutomationProperties.SetName(VideoSoundButton, label);
        ToolTipService.SetToolTip(VideoSoundButton, label);
    }

    private void TogglePlaybackMute_Click(object sender, RoutedEventArgs e)
    {
        if (_observedPreview is not { } player) return;
        if (player.Volume <= 0) { player.Volume = .5; player.IsMuted = false; }
        else player.IsMuted = !player.IsMuted;
        RefreshSound();
    }

    private void PlaybackVolume_ValueChanged(object sender, RangeBaseValueChangedEventArgs args)
    {
        if (_syncingVolume || _observedPreview is not { } player) return;
        player.Volume = args.NewValue / 100;
        player.IsMuted = args.NewValue == 0;
        RefreshSound();
    }

    private void PreviewTimelineTicker_Tick(DispatcherQueueTimer sender, object args)
        => UpdatePreviewTimeline();

    private void SetPreviewTimelineVisible(bool visible)
    {
        var showTimeline = visible || StudioControls;
        StudioPlanCaption.Visibility = visible ? Visibility.Collapsed : Visibility.Visible;
        VideoPlayPauseButton.Visibility = VideoSoundButton.Visibility = visible ? Visibility.Visible : Visibility.Collapsed;
        AutomationProperties.SetName(VideoPreviewTimeline, visible ? L("成片播放进度", "Clip position") : L("预演计划时长", "Planned duration"));
        if (visible) UpdatePreviewTimeline();
        VideoPreviewTimelineSurface.Visibility = showTimeline ? Visibility.Visible : Visibility.Collapsed;
        RefreshShotStrip();
        if (visible && IsLoaded) _previewTimelineTicker?.Start();
        else _previewTimelineTicker?.Stop();
        if (!showTimeline)
        {
            _updatingPreviewTimeline = true;
            try
            {
                VideoPreviewTimeline.Value = 0;
                VideoPreviewTimelineText.Text = "0:00 / 0:00";
            }
            finally
            {
                _updatingPreviewTimeline = false;
            }
        }
        UpdatePreviewMetric();
    }

    private void UpdatePreviewTimeline()
    {
        if (_clipSeconds <= 0 || VideoPreview.MediaPlayer?.PlaybackSession is not { } session)
        {
            var planned = Math.Max(1, CurrentDurationSeconds());
            _updatingPreviewTimeline = true;
            try
            {
                VideoPreviewTimeline.Maximum = planned;
                VideoPreviewTimeline.Value = Math.Clamp(VideoPreviewTimeline.Value, 0, planned);
                VideoPreviewTimelineText.Text = $"{FormatPreviewTime(VideoPreviewTimeline.Value)} / {FormatPreviewTime(planned)}";
            }
            finally { _updatingPreviewTimeline = false; }
            UpdatePreviewMetric();
            return;
        }

        AttachPreviewPlayer();
        var duration = session.NaturalDuration.TotalSeconds > 0 ? session.NaturalDuration.TotalSeconds : _clipSeconds;
        var position = _previewEnded ? duration : Math.Clamp(PreviewPosition().TotalSeconds, 0, duration);
        SetPlaying(!_previewEnded && session.PlaybackState == MediaPlaybackState.Playing);
        _updatingPreviewTimeline = true;
        try
        {
            VideoPreviewTimeline.Maximum = duration;
            VideoPreviewTimeline.Value = position;
            VideoPreviewTimelineText.Text = $"{FormatPreviewTime(position)} / {FormatPreviewTime(duration)}";
        }
        finally
        {
            _updatingPreviewTimeline = false;
        }
    }

    private void VideoPreviewTimeline_ValueChanged(object sender, RangeBaseValueChangedEventArgs e)
    {
        if (_updatingPreviewTimeline) return;
        if (_clipSeconds <= 0 || VideoPreview.MediaPlayer?.PlaybackSession is not { } session)
        {
            VideoPreviewTimelineText.Text = $"{FormatPreviewTime(e.NewValue)} / {FormatPreviewTime(VideoPreviewTimeline.Maximum)}";
            return;
        }
        SeekPreview(session, e.NewValue, playing: session.PlaybackState == MediaPlaybackState.Playing);
        VideoPreviewTimelineText.Text = $"{FormatPreviewTime(e.NewValue)} / {FormatPreviewTime(VideoPreviewTimeline.Maximum)}";
    }

    // The native playhead can move before its paused surface repaints. Coalesce
    // slider changes and present only the frame for the final, still-current seek.
    private CancellationTokenSource? _seekFrame;
    private readonly SemaphoreSlim _seekFrameGate = new(1, 1);

    private void SeekPreview(MediaPlaybackSession session, double seconds, bool playing = false, int? shot = null)
    {
        ShowPausedShot(shot);
        _previewAtStart = false;
        _previewEnded = false;
        _lastPlaying = null;
        // Keep the requested time, since a read-back can still reflect the prior frame.
        var position = session.Position = VideoClipProcessor.FrameTime(Math.Max(0, seconds));
        if (playing || _detaching || _sessions.Sessions.Count == 0 || _sessionStore is null
            || ActiveSession.SelectedVersion is not { } clip || _previewOutputPath != clip.OutputPath)
            return;

        _pausedPosition = position;
        if (shot is not null) return; // The strip supplies its own decoded first frame.
        var request = _seekFrame = new CancellationTokenSource();
        _ = PresentSeekFrameAsync(ActiveSession, clip, position, _previewLoadVersion, request);
    }

    private async Task PresentSeekFrameAsync(VideoSession owner, VideoClipVersion clip, TimeSpan position,
        long loadVersion, CancellationTokenSource request)
    {
        var token = request.Token;
        bool Current() => ReferenceEquals(_seekFrame, request) && !token.IsCancellationRequested
            && !_detaching && IsLoaded && loadVersion == _previewLoadVersion
            && _previewOutputPath == clip.OutputPath && StillSelected(owner, clip)
            && VideoPreview.MediaPlayer?.PlaybackSession.PlaybackState != MediaPlaybackState.Playing;
        try
        {
            await Task.Delay(55, token);
            await _seekFrameGate.WaitAsync(token);
            try
            {
                if (!Current() || _sessionStore is null) return;
                var root = CurrentProfileOrNull()?.Service.ComfyUiRoot;
                BitmapImage image;
                if (!string.IsNullOrWhiteSpace(root) && File.Exists(Path.Combine(root, ".venv", "Scripts", "python.exe")))
                {
                    var folder = Path.Combine(Path.GetDirectoryName(_sessionStore.Path)!, "video-clips");
                    Directory.CreateDirectory(folder);
                    var file = Path.Combine(folder, $"seek-{Guid.NewGuid():N}.png");
                    try
                    {
                        await new VideoClipProcessor(root).FrameAsync(clip, file, position, token);
                        if (!Current()) return;
                        image = await VideoClipEditDialog.ReadImageAsync(file);
                    }
                    finally
                    {
                        try { File.Delete(file); }
                        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
                        { System.Diagnostics.Trace.WriteLine(error); }
                    }
                }
                else
                {
                    // Existing movies can be played on a machine with no generation runtime.
                    var file = await Windows.Storage.StorageFile.GetFileFromPathAsync(clip.OutputPath).AsTask(token);
                    var media = new MediaComposition();
                    media.Clips.Add(await MediaClip.CreateFromFileAsync(file).AsTask(token));
                    using var stream = await media.GetThumbnailAsync(position, 0, 0,
                        VideoFramePrecision.NearestFrame).AsTask(token);
                    if (!Current()) return;
                    image = new BitmapImage();
                    await image.SetSourceAsync(stream);
                }
                if (!Current()) return;
                ShotPauseFrame.Source = image;
                ShotPauseFrame.Visibility = Visibility.Visible;
            }
            finally { _seekFrameGate.Release(); }
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception error) when (error is not OutOfMemoryException)
        {
            // The native seek already succeeded. An unavailable decoder must not block playback.
            System.Diagnostics.Trace.WriteLine(error);
        }
        finally
        {
            if (ReferenceEquals(_seekFrame, request))
            {
                _seekFrame = null;
                if (ShotPauseFrame.Source is null)
                {
                    _pausedPosition = null;
                    _lastPlaying = null;
                }
            }
            request.Dispose();
        }
    }

    private void UpdatePreviewMetric(int? plannedSeconds = null)
    {
        var seconds = plannedSeconds ?? CurrentDurationSeconds();
        // The canvas heading is the direct control for the next draft. Keep a
        // finished take's measured size separate so it can never edit the draft.
        var metric = _mediaWidth > 0 && _mediaHeight > 0
            ? $"{_mediaWidth} × {_mediaHeight}"
            : RelocateVideoOutputButton?.Visibility == Visibility.Visible
                ? UiLanguage.Pick("找不到成片", "Clip missing")
            : seconds > 0
                ? UiLanguage.Pick("待生成", "Planned")
                : UiLanguage.Pick("等待成片", "Awaiting video");
        var width = VideoJobWidthBox?.Value ?? 0;
        var height = VideoJobHeightBox?.Value ?? 0;
        var nextDraft = !HasClip && _mediaWidth == 0 && StudioControls && width > 0 && height > 0;
        VideoPreviewMetricText.Text = nextDraft
            ? DraftFrameLabel((int)Math.Round(width), (int)Math.Round(height))
            : metric;
        if (_clipSeconds > 0)
            VideoPreviewMetricText.Text = L($"本版 {_clipSeconds:0.##} 秒  {metric}", $"Clip {_clipSeconds:0.##} s  {metric}");
        VideoPreviewDurationText.Text = nextDraft ? L($"{seconds:0} 秒", $"{seconds:0} s") : "";
        VideoPreviewDurationText.Visibility = nextDraft ? Visibility.Visible : Visibility.Collapsed;
        VideoPreviewMetricButton.IsHitTestVisible = VideoPreviewMetricButton.IsTabStop = nextDraft;
        if (!nextDraft) VideoDraftQuickSettingsFlyout.Hide();
        var action = nextDraft
            ? L("调整下一版画幅和时长", "Adjust next draft aspect and duration")
            : L("当前成片尺寸和时长", "Current clip dimensions and duration");
        AutomationProperties.SetName(VideoPreviewMetricButton, action);
        ToolTipService.SetToolTip(VideoPreviewMetricButton, action);
        UpdateStudioPreviewPresentation();
    }

    private string FormatPreviewTime(double seconds)
    {
        if (_clipSeconds is > 0 and < 1) return $"0:00.{Math.Clamp((int)Math.Round(seconds * 100), 0, 99):00}";
        var time = TimeSpan.FromSeconds(Math.Max(0, seconds));
        return time.TotalHours >= 1
            ? $"{(int)time.TotalHours}:{time.Minutes:00}:{time.Seconds:00}"
            : $"{time.Minutes}:{time.Seconds:00}";
    }
}
