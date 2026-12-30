using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using Windows.Media.Core;
using Windows.Media.Playback;
using Windows.Storage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private bool _comparingVersions;
    private async void CompareVideoVersionsButton_Click(object sender, RoutedEventArgs e)
    {
        if (_comparingVersions) return;
        var owner = ActiveSession;
        var selected = owner.SelectedVersion;
        var prior = selected is null ? null : ActiveSession.PreviousVersion(selected);
        if (selected is null || prior is null || !File.Exists(selected.OutputPath) || !File.Exists(prior.OutputPath))
        {
            ShowWorkspaceNotice(UiLanguage.Pick("至少保留两版可用成片后才能对比。", "Keep two available versions before comparing."));
            return;
        }
        _comparingVersions = true;
        bool StillComparing() => !_detaching && IsLoaded && StillSelected(owner, selected)
            && ReferenceEquals(owner, ActiveSession) && owner.PreviousVersion(selected) == prior;
        try
        {
            using var previousFile = await VideoSessionOutputRelocation.OpenOriginalAsync(prior);
            if (!StillComparing()) return;
            using var currentFile = await VideoSessionOutputRelocation.OpenOriginalAsync(selected);
            if (!StillComparing()) return;
            using var previousPlayer = new MediaPlayer { IsMuted = true, AutoPlay = false };
            using var currentPlayer = new MediaPlayer { IsMuted = true, AutoPlay = false };
            async Task<MediaPlayerElement> Player(MediaPlayer media, string path, string id)
            {
                var file = await StorageFile.GetFileFromPathAsync(path);
                var player = new MediaPlayerElement { AreTransportControlsEnabled = true, AutoPlay = false,
                    HorizontalAlignment = HorizontalAlignment.Stretch, MinHeight = 180 };
                player.SetMediaPlayer(media);
                player.Source = MediaSource.CreateFromStorageFile(file);
                AutomationProperties.SetAutomationId(player, id);
                return player;
            }
            var before = await Player(previousPlayer, prior.OutputPath, "VideoVersionComparePrevious");
            var current = await Player(currentPlayer, selected.OutputPath, "VideoVersionCompareCurrent");
            if (!StillComparing()) return;
            var grid = new Grid { ColumnSpacing = 10, MaxWidth = 920 };
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            grid.Children.Add(new StackPanel
            {
                Children = { new TextBlock { Style = (Style)Application.Current.Resources["DialogBodyTextStyle"], Text = UiLanguage.Pick("上一版", "Previous version"), FontWeight = Microsoft.UI.Text.FontWeights.SemiBold }, before }
            });
            var right = new StackPanel
            {
                Children = { new TextBlock { Style = (Style)Application.Current.Resources["DialogBodyTextStyle"], Text = UiLanguage.Pick("当前版", "Current version"), FontWeight = Microsoft.UI.Text.FontWeights.SemiBold }, current }
            };
            Grid.SetColumn(right, 1);
            grid.Children.Add(right);
            var sync = new Button { Content = UiLanguage.Pick("同步到当前画面时间", "Match current time"),
                Style = (Style)Application.Current.Resources["ToolbarButtonStyle"] };
            AutomationProperties.SetAutomationId(sync, "VideoVersionCompareSync");
            sync.Click += (_, _) =>
            {
                var time = current.MediaPlayer?.PlaybackSession.Position ?? TimeSpan.Zero;
                if (before.MediaPlayer is { } oldPlayer) { oldPlayer.Pause(); oldPlayer.PlaybackSession.Position = time; }
                current.MediaPlayer?.Pause();
            };
            var body = new StackPanel { Spacing = 8 };
            body.Children.Add(grid); body.Children.Add(sync);
            var dialog = new ContentDialog
            {
                Tag = new FloatingPanel.Purpose("video-compare"),
                XamlRoot = XamlRoot, RequestedTheme = ActualTheme, Title = UiLanguage.Pick("关键帧与版本对比", "Keyframe and version comparison"),
                Content = body, CloseButtonText = UiLanguage.Pick("关闭", "Close")
            };
            try { await DialogAppearance.AllowPreviewDismiss(dialog).ShowAsync(); }
            finally
            {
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
        finally { _comparingVersions = false; }
    }
}
