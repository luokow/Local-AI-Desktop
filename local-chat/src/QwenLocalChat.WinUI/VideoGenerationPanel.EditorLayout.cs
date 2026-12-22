using Windows.Media.Playback;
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
        };
    }

    private void AttachPreviewPlayer()
    {
        if (VideoPreview.MediaPlayer is not { } player || _observedPreview == player) return;
        _observedPreview = player;
        _previewEnded = false;
        _lastPlaying = null;
        var version = _previewLoadVersion;
        _endedHandler = (_, _) => DispatcherQueue.TryEnqueue(() =>
        {
            if (version != _previewLoadVersion || _observedPreview != player) return;
            _previewEnded = true;
            UpdatePreviewTimeline();
        });
        player.MediaEnded += _endedHandler;
        RefreshSound();
        SetPlaying(false);
    }

    private void DetachPreviewPlayer()
    {
        if (_observedPreview is { } player)
        {
            if (_endedHandler is not null) player.MediaEnded -= _endedHandler;
            player.Pause();
        }
        _observedPreview = null;
        _endedHandler = null;
        _previewEnded = false;
    }

    private void SetPlaying(bool playing)
    {
        if (playing == _lastPlaying) return;
        _lastPlaying = playing;
        VideoPlayPauseIcon.Glyph = playing ? "\uE769" : "\uE768";
        var label = playing ? L("暂停", "Pause") : _previewEnded ? L("重播", "Replay") : L("播放", "Play");
        AutomationProperties.SetName(VideoPlayPauseButton, label);
        ToolTipService.SetToolTip(VideoPlayPauseButton, label);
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
        if (VideoPreviewInteraction.ShouldRestart(_previewEnded, session.Position.TotalSeconds, duration > 0 ? duration : _clipSeconds))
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
        var position = _previewEnded ? duration : Math.Clamp(session.Position.TotalSeconds, 0, duration);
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
        _previewEnded = false;
        _lastPlaying = null;
        session.Position = TimeSpan.FromSeconds(Math.Max(0, e.NewValue));
        VideoPreviewTimelineText.Text = $"{FormatPreviewTime(e.NewValue)} / {FormatPreviewTime(VideoPreviewTimeline.Maximum)}";
    }

    private void UpdatePreviewMetric(int? plannedSeconds = null)
    {
        var seconds = plannedSeconds ?? CurrentDurationSeconds();
        // Duration remains readable in the timeline. Repeating it in the canvas
        // and inspector heading made the quiet state look like a status warning.
        var metric = _mediaWidth > 0 && _mediaHeight > 0
            ? $"{_mediaWidth} × {_mediaHeight}"
            : RelocateVideoOutputButton?.Visibility == Visibility.Visible
                ? UiLanguage.Pick("找不到成片", "Clip missing")
            : seconds > 0
                ? UiLanguage.Pick("待生成", "Planned")
                : UiLanguage.Pick("等待成片", "Awaiting video");
        VideoPreviewMetricText.Text = _mediaWidth == 0 && StudioControls && VideoJobWidthBox?.Value is > 0
            ? $"{VideoJobWidthBox.Value:0} × {VideoJobHeightBox.Value:0}" : metric;
        if (_clipSeconds > 0)
            VideoPreviewMetricText.Text = L($"本版 {_clipSeconds:0.##} 秒  {metric}", $"Clip {_clipSeconds:0.##} s  {metric}");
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
