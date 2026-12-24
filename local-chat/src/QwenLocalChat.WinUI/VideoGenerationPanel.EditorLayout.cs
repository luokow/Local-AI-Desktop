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

    private void InitializeEditorialVideoLayout()
    {
        Loaded += (_, _) =>
        {
            // Parameters open only on request. Resizing must never split an idle canvas.
            _previewTimelineTicker ??= DispatcherQueue.CreateTimer();
            _previewTimelineTicker.Interval = TimeSpan.FromMilliseconds(250);
            _previewTimelineTicker.IsRepeating = true;
            _previewTimelineTicker.Tick -= PreviewTimelineTicker_Tick;
            _previewTimelineTicker.Tick += PreviewTimelineTicker_Tick;
            if (VideoPreviewTimelineSurface.Visibility == Visibility.Visible) _previewTimelineTicker.Start();
            UpdatePreviewTimeline();
        };

        Unloaded += (_, _) => _previewTimelineTicker?.Stop();
    }

    private void PreviewTimelineTicker_Tick(DispatcherQueueTimer sender, object args)
        => UpdatePreviewTimeline();

    private void SetPreviewTimelineVisible(bool visible)
    {
        var showTimeline = visible || IsVideoStudioSplitLayout;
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
                VideoPreviewTimelineText.Text = UiLanguage.Pick("题图预演  ", "Artwork preview  ")
                    + $"{FormatPreviewTime(VideoPreviewTimeline.Value)} / {FormatPreviewTime(planned)}";
            }
            finally { _updatingPreviewTimeline = false; }
            UpdatePreviewMetric();
            return;
        }

        var duration = Math.Max(_clipSeconds, session.NaturalDuration.TotalSeconds);
        var position = Math.Clamp(session.Position.TotalSeconds, 0, duration);
        _updatingPreviewTimeline = true;
        try
        {
            VideoPreviewTimeline.Maximum = Math.Max(1, duration);
            VideoPreviewTimeline.Value = position;
            VideoPreviewTimelineText.Text = $"{FormatPreviewTime(position)} / {FormatPreviewTime(duration)}";
        }
        finally
        {
            _updatingPreviewTimeline = false;
        }
        UpdatePreviewMetric();
    }

    private void VideoPreviewTimeline_ValueChanged(object sender, RangeBaseValueChangedEventArgs e)
    {
        if (_updatingPreviewTimeline) return;
        if (_clipSeconds <= 0 || VideoPreview.MediaPlayer?.PlaybackSession is not { } session)
        {
            VideoPreviewTimelineText.Text = UiLanguage.Pick("题图预演  ", "Artwork preview  ")
                + $"{FormatPreviewTime(e.NewValue)} / {FormatPreviewTime(VideoPreviewTimeline.Maximum)}";
            return;
        }
        session.Position = TimeSpan.FromSeconds(Math.Max(0, e.NewValue));
        VideoPreviewTimelineText.Text = $"{FormatPreviewTime(e.NewValue)} / {FormatPreviewTime(VideoPreviewTimeline.Maximum)}";
    }

    private void UpdatePreviewMetric(int? plannedSeconds = null)
    {
        var seconds = plannedSeconds ?? CurrentDurationSeconds();
        var metric = _mediaWidth > 0 && _mediaHeight > 0
            ? $"{_mediaWidth} × {_mediaHeight}　{FormatPreviewTime(_clipSeconds)}"
            : RelocateVideoOutputButton?.Visibility == Visibility.Visible
                ? UiLanguage.Pick("找不到成片", "Clip missing")
            : seconds > 0
                ? UiLanguage.Pick("待生成", "Planned") + "  " + FormatPreviewTime(seconds)
                : UiLanguage.Pick("等待成片", "Awaiting video");
        VideoPreviewMetricText.Text = _mediaWidth == 0 && IsVideoStudioSplitLayout && VideoJobWidthBox?.Value is > 0
            ? $"{VideoJobWidthBox.Value:0} × {VideoJobHeightBox.Value:0}　{FormatPreviewTime(seconds)}" : metric;
        if (VideoStudioPreviewStatus is not null) VideoStudioPreviewStatus.Text = metric;
        UpdateStudioPreviewPresentation();
    }

    private static string FormatPreviewTime(double seconds)
    {
        var time = TimeSpan.FromSeconds(Math.Max(0, seconds));
        return time.TotalHours >= 1
            ? $"{(int)time.TotalHours}:{time.Minutes:00}:{time.Seconds:00}"
            : $"{time.Minutes}:{time.Seconds:00}";
    }
}
