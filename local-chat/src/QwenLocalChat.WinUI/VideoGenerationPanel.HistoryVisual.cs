using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Windows.Foundation;
using QwenLocalChat.Core;
using Windows.Media.Core;
using Windows.Media.Playback;
using Windows.Storage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private bool _comparingVersions;

    // Returning to a parent must be exact. A comparison can show another
    // earlier take on the left, without changing the selected take.
    private static IEnumerable<VideoClipVersion> ComparisonChoices(VideoSession owner, VideoClipVersion selected)
    {
        var parent = owner.PreviousVersion(selected);
        if (parent != null) yield return parent;
        foreach (var take in owner.Versions.TakeWhile(v => v.Id != selected.Id).Reverse())
            if (take.Id != parent?.Id) yield return take;
    }

    private async void CompareVideoVersionsButton_Click(object sender, RoutedEventArgs e)
    {
        if (_comparingVersions) return;
        var owner = ActiveSession;
        var selected = owner.SelectedVersion;
        if (selected is null || !File.Exists(selected.OutputPath))
        {
            ShowWorkspaceNotice(UiLanguage.Pick("至少保留两版可用成片后才能对比。", "Keep two available versions before comparing."));
            return;
        }
        _comparingVersions = true;
        FileStream? previousFile = null;
        bool StillComparing() => !_detaching && IsLoaded && StillSelected(owner, selected)
            && ReferenceEquals(owner, ActiveSession);
        try
        {
            using var currentFile = await VideoSessionOutputRelocation.OpenOriginalAsync(selected);
            if (!StillComparing()) return;
            VideoClipVersion? prior = null;
            bool skipped = false;
            foreach (var candidate in ComparisonChoices(owner,selected))
            {
                if (!StillComparing()) return;
                try
                {
                    previousFile = await VideoSessionOutputRelocation.OpenOriginalAsync(candidate);
                    prior = candidate;
                    break;
                }
                catch (Exception failure) when (failure is InvalidDataException or IOException or UnauthorizedAccessException)
                {
                    skipped = true;
                }
            }
            if (!StillComparing()) return;
            if (prior == null) throw new InvalidDataException("no-comparison");
            using var previousPlayer = new MediaPlayer { IsMuted = true, AutoPlay = false };
            using var currentPlayer = new MediaPlayer { IsMuted = true, AutoPlay = false };
            async Task<MediaPlayerElement> Player(MediaPlayer media, string path, string id)
            {
                var file = await StorageFile.GetFileFromPathAsync(path);
                var player = new MediaPlayerElement { AreTransportControlsEnabled = false, AutoPlay = false,
                    HorizontalAlignment = HorizontalAlignment.Stretch, MinHeight = 180 };
                player.SetMediaPlayer(media);
                player.Source = MediaSource.CreateFromStorageFile(file);
                AutomationProperties.SetAutomationId(player, id);
                return player;
            }
            var before = await Player(previousPlayer, prior.OutputPath, "VideoVersionComparePrevious");
            var current = await Player(currentPlayer, selected.OutputPath, "VideoVersionCompareCurrent");
            if (!StillComparing()) return;
            var picker = new ComboBox { Header = UiLanguage.Pick("左侧版本", "Left version"), HorizontalAlignment = HorizontalAlignment.Stretch };
            if (skipped)
                picker.Header = UiLanguage.Pick("左侧版本（上一版缺失或已变更）", "Left version (previous take missing or changed)");
            AutomationProperties.SetAutomationId(picker, "VideoVersionComparePicker");
            foreach (var clip in owner.Versions.Where(v => v.Id != selected.Id))
                picker.Items.Add(new ComboBoxItem { Tag = clip.Id, Content = TakeLabel(owner.Versions.ToList().IndexOf(clip) + 1) });
            picker.SelectedIndex = owner.Versions.Where(v => v.Id != selected.Id).ToList().FindIndex(v => v.Id == prior.Id);
            var grid = new Grid { ColumnSpacing = 10, MaxWidth = 920 };
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            var leftViewport = new Grid { Children = { before } };
            var rightViewport = new Grid { Children = { current } };
            var leftLabel = new TextBlock { Style = (Style)Application.Current.Resources["DialogBodyTextStyle"], Text = TakeLabel(owner.Versions.ToList().IndexOf(prior) + 1), FontWeight = Microsoft.UI.Text.FontWeights.SemiBold };
            var left = new StackPanel
            {
                Children = { leftLabel, leftViewport }
            };
            grid.Children.Add(left);
            var right = new StackPanel
            {
                Children = { new TextBlock { Style = (Style)Application.Current.Resources["DialogBodyTextStyle"], Text = TakeLabel(owner.Versions.ToList().IndexOf(selected) + 1), FontWeight = Microsoft.UI.Text.FontWeights.SemiBold }, rightViewport }
            };
            Grid.SetColumn(right, 1);
            grid.Children.Add(right);
            var sync = new Button { Content = UiLanguage.Pick("同步到右侧时间", "Match right time"),
                Style = (Style)Application.Current.Resources["ToolbarButtonStyle"] };
            AutomationProperties.SetAutomationId(sync, "VideoVersionCompareSync");
            sync.Click += (_, _) =>
            {
                var time = current.MediaPlayer?.PlaybackSession.Position ?? TimeSpan.Zero;
                if (before.MediaPlayer is { } oldPlayer) { oldPlayer.Pause(); oldPlayer.PlaybackSession.Position = time; }
                current.MediaPlayer?.Pause();
            };
            var timeline = new Slider { Minimum = 0, Maximum = 1, StepFrequency = .001, Header = UiLanguage.Pick("共同时间（秒）", "Shared time (s)") };
            var zoom = new Slider { Minimum = 1, Maximum = 4, Value = 1, StepFrequency = .1, Header = UiLanguage.Pick("共同放大", "Shared zoom") };
            var focusX = new Slider { Minimum = 0, Maximum = 1, Value = .5, StepFrequency = .01, Header = UiLanguage.Pick("放大位置  左右", "Zoom position  horizontal") };
            var focusY = new Slider { Minimum = 0, Maximum = 1, Value = .5, StepFrequency = .01, Header = UiLanguage.Pick("放大位置  上下", "Zoom position  vertical") };
            AutomationProperties.SetAutomationId(timeline, "VideoVersionCompareTime");
            AutomationProperties.SetAutomationId(zoom, "VideoVersionCompareZoom");
            AutomationProperties.SetAutomationId(focusX, "VideoVersionCompareFocusX");
            AutomationProperties.SetAutomationId(focusY, "VideoVersionCompareFocusY");
            var zoomNote = new TextBlock { TextWrapping = TextWrapping.Wrap };
            bool zoomUnavailable = false;
            void ApplyZoom()
            {
                if (zoomUnavailable) return;
                var size = 1 / zoom.Value;
                var rect = new Rect(Math.Clamp(focusX.Value-size/2,0,1-size), Math.Clamp(focusY.Value-size/2,0,1-size),size,size);
                try
                {
                    if (previousPlayer.PlaybackSession.NaturalVideoWidth > 0) previousPlayer.PlaybackSession.NormalizedSourceRect = rect;
                    if (currentPlayer.PlaybackSession.NaturalVideoWidth > 0) currentPlayer.PlaybackSession.NormalizedSourceRect = rect;
                }
                catch (Exception ex) when (ex is InvalidOperationException or System.Runtime.InteropServices.COMException)
                {
                    zoomUnavailable = true; zoom.IsEnabled = focusX.IsEnabled = focusY.IsEnabled = false;
                    try { previousPlayer.PlaybackSession.NormalizedSourceRect = new Rect(0,0,1,1); currentPlayer.PlaybackSession.NormalizedSourceRect = new Rect(0,0,1,1); }
                    catch (Exception reset) when (reset is InvalidOperationException or System.Runtime.InteropServices.COMException) { }
                    zoomNote.Text = UiLanguage.Pick("当前播放器无法同步放大，请关闭并重新打开对比。", "This player cannot synchronize zoom. Close and reopen the comparison.");
                }
            }
            zoom.ValueChanged += (_, _) => ApplyZoom(); focusX.ValueChanged += (_, _) => ApplyZoom();
            focusY.ValueChanged += (_, _) => ApplyZoom(); before.SizeChanged += (_, _) => ApplyZoom(); current.SizeChanged += (_, _) => ApplyZoom();
            bool updating = false;
            void SeekBoth(double seconds)
            {
                previousPlayer.Pause(); currentPlayer.Pause();
                previousPlayer.PlaybackSession.Position = currentPlayer.PlaybackSession.Position = TimeSpan.FromSeconds(seconds);
            }
            timeline.ValueChanged += (_, args) => { if (!updating) SeekBoth(args.NewValue); };
            var play = new Button { Content = UiLanguage.Pick("同时播放 / 暂停", "Play / pause both"), Style = (Style)Application.Current.Resources["ToolbarButtonStyle"] };
            AutomationProperties.SetAutomationId(play, "VideoVersionComparePlay");
            timeline.IsEnabled = play.IsEnabled = sync.IsEnabled = false;
            play.Click += (_, _) =>
            {
                if (currentPlayer.PlaybackSession.PlaybackState == MediaPlaybackState.Playing)
                { currentPlayer.Pause(); previousPlayer.Pause(); }
                else { previousPlayer.PlaybackSession.Position = currentPlayer.PlaybackSession.Position; previousPlayer.Play(); currentPlayer.Play(); }
            };
            var soundChoice = new ComboBox { Header = UiLanguage.Pick("回听音轨", "Listen to audio"), HorizontalAlignment = HorizontalAlignment.Stretch };
            soundChoice.Items.Add(UiLanguage.Pick("静音对比", "Muted comparison"));
            soundChoice.Items.Add(UiLanguage.Pick("听左侧整条音轨", "Listen to left soundtrack"));
            soundChoice.Items.Add(UiLanguage.Pick("听右侧整条音轨", "Listen to right soundtrack"));
            soundChoice.SelectedIndex = 0;
            AutomationProperties.SetAutomationId(soundChoice, "VideoVersionCompareSound");
            soundChoice.SelectionChanged += (_, _) =>
            {
                previousPlayer.IsMuted = soundChoice.SelectedIndex != 1;
                currentPlayer.IsMuted = soundChoice.SelectedIndex != 2;
            };
            bool switching = false;
            var timer = DispatcherQueue.CreateTimer(); timer.Interval = TimeSpan.FromMilliseconds(150); timer.IsRepeating = true;
            timer.Tick += (_, _) =>
            {
                var a = previousPlayer.PlaybackSession; var b = currentPlayer.PlaybackSession;
                ApplyZoom();
                var limit = Math.Min(a.NaturalDuration.TotalSeconds, b.NaturalDuration.TotalSeconds);
                timeline.IsEnabled = play.IsEnabled = sync.IsEnabled = !switching && a.CanSeek && b.CanSeek && limit > 0;
                if (limit > 0 && double.IsFinite(limit))
                {
                    updating = true; timeline.Maximum = limit;
                    if (b.PlaybackState == MediaPlaybackState.Playing) timeline.Value = Math.Clamp(b.Position.TotalSeconds,0,limit);
                    updating = false;
                    if (b.PlaybackState == MediaPlaybackState.Playing && Math.Abs((a.Position-b.Position).TotalSeconds) > .1)
                        a.Position = b.Position;
                    if (b.Position.TotalSeconds >= limit) { previousPlayer.Pause(); currentPlayer.Pause(); }
                }
            };
            int selectionRevision = 0;
            picker.SelectionChanged += async (_, _) =>
            {
                if (picker.SelectedItem is not ComboBoxItem { Tag: string id }) return;
                var candidate = owner.Versions.FirstOrDefault(v => v.Id == id);
                if (candidate == null || candidate == prior) return;
                var revision = ++selectionRevision;
                FileStream? held = null;
                switching = true; picker.IsEnabled = false; play.IsEnabled = false; timeline.IsEnabled = false; sync.IsEnabled = false;
                // A detached MediaSource cannot reliably be attached a second time. Keep
                // the verified player and file alive but hidden until its replacement is ready.
                previousPlayer.Pause(); currentPlayer.Pause(); before.Opacity = 0;
                leftLabel.Text = UiLanguage.Pick("正在读取所选版本…", "Loading selected version…");
                try
                {
                    held = await VideoSessionOutputRelocation.OpenOriginalAsync(candidate);
                    var file = await StorageFile.GetFileFromPathAsync(candidate.OutputPath);
                    if (!StillComparing() || revision != selectionRevision) return;
                    before.Source = MediaSource.CreateFromStorageFile(file);
                    previousFile?.Dispose(); previousFile = held; held = null; prior = candidate;
                    picker.Header = UiLanguage.Pick("左侧版本", "Left version");
                    zoomUnavailable = false; zoom.IsEnabled = focusX.IsEnabled = focusY.IsEnabled = true; zoomNote.Text = "";
                    leftLabel.Text = TakeLabel(owner.Versions.ToList().IndexOf(candidate) + 1);
                    updating = true; timeline.Value = 0; updating = false;
                    SeekBoth(0);
                }
                catch (Exception error) when (error is InvalidDataException or IOException or UnauthorizedAccessException or ArgumentException or InvalidOperationException or System.Runtime.InteropServices.COMException)
                {
                    if (StillComparing() && revision == selectionRevision)
                    {
                        leftLabel.Text = TakeLabel(owner.Versions.ToList().IndexOf(prior) + 1)
                            + UiLanguage.Pick("  所选文件缺失或已改变，仍显示上一版。", "  File missing or changed. Previous selection kept.");
                        leftLabel.TextWrapping = TextWrapping.Wrap;
                        picker.SelectedIndex = owner.Versions.Where(v => v.Id != selected.Id).ToList().FindIndex(v => v.Id == prior.Id);
                        ShowWorkspaceNotice(UiLanguage.Pick("无法读取所选版本，请恢复原文件。", "Restore the selected version to compare."));
                    }
                }
                finally
                {
                    held?.Dispose();
                    if (revision == selectionRevision)
                    {
                        before.Opacity = 1;
                        switching = false;
                        picker.IsEnabled = true;
                    }
                }
            };
            var body = new StackPanel { Spacing = 8 };
            body.Children.Add(picker); body.Children.Add(grid); body.Children.Add(timeline); body.Children.Add(play); body.Children.Add(sync);
            body.Children.Add(soundChoice);
            body.Children.Add(new TextBlock { TextWrapping = TextWrapping.Wrap, Text = UiLanguage.Pick("回听的是各版完整音轨；已混合的声音不会自动分离。", "Listening uses each version's full soundtrack; mixed sounds are not separated.") });
            body.Children.Add(zoom); body.Children.Add(focusX); body.Children.Add(focusY); body.Children.Add(zoomNote);
            var dialog = new ContentDialog
            {
                Tag = new FloatingPanel.Purpose("video-compare"),
                XamlRoot = XamlRoot, RequestedTheme = ActualTheme, Title = UiLanguage.Pick("关键帧与版本对比", "Keyframe and version comparison"),
                Content = new ScrollViewer { Content = body, MaxHeight = 500, VerticalScrollBarVisibility = ScrollBarVisibility.Auto }, CloseButtonText = UiLanguage.Pick("关闭", "Close")
            };
            VideoPreview.MediaPlayer?.Pause();
            timer.Start();
            try { await DialogAppearance.AllowPreviewDismiss(dialog).ShowAsync(); }
            finally
            {
                ++selectionRevision; timer.Stop(); previousFile?.Dispose(); previousFile = null;
                before.Source = null; current.Source = null;
                before.SetMediaPlayer(null); current.SetMediaPlayer(null);
            }
        }
        catch (InvalidDataException)
        {
            if (StillComparing())
                ShowVersionMessage(UiLanguage.Pick("成片与原记录不符，已停止对比。请找回原文件。",
                    "A file no longer matches its saved version. Restore the original to compare."));
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or ArgumentException or InvalidOperationException or System.Runtime.InteropServices.COMException)
        {
            if (StillComparing()) ShowWorkspaceNotice(UiLanguage.Pick("无法读取其中一版成片。", "One version could not be read."));
        }
        finally { previousFile?.Dispose(); _comparingVersions = false; }
    }
}
