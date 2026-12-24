using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Text;
using VideoMode = QwenLocalChat.Core.VideoConditioningMode;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    // The production video editor needs a usable picture plane before more
    // parameters become visible. Keep the split only where both sides have a
    // real working width; below this threshold the existing vertical editor is
    // retained rather than squeezing either the player or the prompt controls.
    private bool IsVideoStudioSplitLayout => VideoLayoutRoot.ActualWidth >= 860
        && VideoLayoutRoot.ActualHeight >= 420;

    private bool _studioCustomIntroduction;

    internal void SetStudioArtwork(ImageSource? image, bool customCopy)
    {
        _studioCustomIntroduction = customCopy;
        StudioArtwork.Source = image;
        UpdateStudioPreviewPresentation();
    }

    private void ApplyVideoStudioLayout()
    {
        var split = IsVideoStudioSplitLayout;
        VideoStudioPreviewColumn.Width = new GridLength(1, GridUnitType.Star);
        VideoStudioControlsColumn.Width = split ? new GridLength(360) : new GridLength(0);

        Grid.SetColumn(VideoContentHost, 0);
        Grid.SetColumnSpan(VideoContentHost, split ? 1 : 2);
        Grid.SetRow(VideoComposerSurface, split ? 0 : 2);
        Grid.SetColumn(VideoComposerSurface, split ? 1 : 0);
        Grid.SetColumnSpan(VideoComposerSurface, split ? 1 : 2);
        VideoInputResizeBar.Visibility = split ? Visibility.Collapsed : Visibility.Visible;
        VideoComposerSurface.Margin = new Thickness(split ? 16 : 0, 0, 0, 0);
        VideoStudioHeader.Visibility = StudioClearAction.Visibility = split ? Visibility.Visible : Visibility.Collapsed;
        VideoComposerGrid.RowSpacing = split ? 11 : 0;
        StudioSettingsLabel.Text = UiLanguage.Pick("镜头设置", "Shot settings");
        StudioDescriptionLabel.Text = UiLanguage.Pick("画面描述", "Description");
        StudioOverflowExpand.Visibility = split ? Visibility.Collapsed : Visibility.Visible;
        ToolTipService.SetToolTip(StudioExpandPrompt, UiLanguage.Pick("展开视频提示词", "Expand prompt"));
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(StudioExpandPrompt, UiLanguage.Pick("展开视频提示词", "Expand prompt"));
        StudioTemplate.Content = UiLanguage.Pick("＋  插入模板", "+ Insert template");
        StudioClearAction.Content = UiLanguage.Pick("清空当前会话", "Clear this session");
        StudioAspectLabel.Text = UiLanguage.Pick("画面比例", "Aspect ratio");
        StudioDurationLabel.Text = UiLanguage.Pick("时长", "Duration");
        StudioHint.Text = UiLanguage.Pick("题图预览 · 拖动时间轴可预演时长", "Artwork only · Scrub to check the duration");
        VideoPromptInput.BorderThickness = new Thickness(split ? 1 : 0);
        VideoPromptInput.CornerRadius = new CornerRadius(split ? 12 : 0);
        VideoPromptInput.BorderBrush = (Brush)Application.Current.Resources[split ? "BorderBrush" : "TransparentBrush"];
        VideoPromptInput.Background = (Brush)Application.Current.Resources[split ? "WindowBackgroundBrush" : "TransparentBrush"];
        VideoPromptInput.VerticalAlignment = split ? VerticalAlignment.Stretch : VerticalAlignment.Center;
        VideoPromptInput.VerticalContentAlignment = VerticalAlignment.Top;
        ArrangeVideoComposerActions();
        ApplyVideoInputRatio();

        // In the editor layout the preview and controls share the available
        // work area. In the compact layout restore the former landing tail,
        // including its persisted input-height behavior.
        VideoLandingTailRow.Height = split
            ? new GridLength(0)
            : new GridLength(0.65, GridUnitType.Star);
        UpdateStudioPreviewPresentation();
    }

    private void UpdateStudioPreviewPresentation()
    {
        var split = IsVideoStudioSplitLayout;
        // Use the actual workspace artwork and placement. A custom text or
        // disabled header must survive a theme switch and a resize.
        bool defaults = split && !_studioCustomIntroduction;
        VideoIntroduction.UseExternalPreview(defaults);
        var idle = VideoIntroduction.Visibility == Visibility.Visible;
        var hasPlayableClip = VideoPreviewFrame.Visibility == Visibility.Visible;
        VideoStudioEmptyPreview.Visibility = defaults && idle && !hasPlayableClip
            ? Visibility.Visible : Visibility.Collapsed;
        if (idle && !hasPlayableClip)
        {
            VideoPreviewCaption.Visibility = VideoPreviewTimelineSurface.Visibility =
                split ? Visibility.Visible : Visibility.Collapsed;
            var seconds = Math.Max(1, CurrentDurationSeconds());
            if (split)
            {
                _updatingPreviewTimeline = true;
                try
                {
                    VideoPreviewTimeline.Maximum = seconds;
                    VideoPreviewTimeline.Value = Math.Min(seconds, VideoPreviewTimeline.Value);
                    VideoPreviewTimelineText.Text = $"{FormatPreviewTime(VideoPreviewTimeline.Value)} / {FormatPreviewTime(seconds)}";
                }
                finally { _updatingPreviewTimeline = false; }
            }
        }
        var inlineActions = split && idle && !hasPlayableClip
            && RetryVideoButton.Visibility != Visibility.Visible && ResumeVideoButton.Visibility != Visibility.Visible
            && CancelVideoButton.Visibility != Visibility.Visible && OpenVideoOutputButton.Visibility != Visibility.Visible;
        VideoLayoutRoot.RowDefinitions[4].Height = new GridLength(inlineActions ? 0 : WorkspaceLayoutMetrics.CommandAreaHeight);
        VideoCommandSurface.Visibility = inlineActions ? Visibility.Collapsed : Visibility.Visible;
        StudioClearAction.Visibility = inlineActions ? Visibility.Visible : Visibility.Collapsed;
        UpdateStudioModeButtons();
    }

    private void VideoStudioTextModeButton_Click(object sender, RoutedEventArgs e)
        => SelectStudioMode(VideoMode.Text);

    private void VideoStudioImageModeButton_Click(object sender, RoutedEventArgs e)
    {
        var mode = VideoConditioningModeBox.Items.OfType<ComboBoxItem>()
            .Select(item => item.Tag).OfType<VideoMode>()
            .FirstOrDefault(value => value == VideoMode.FirstFrame
                || value == VideoMode.SingleReferenceImage);
        if (mode != VideoMode.Text) SelectStudioMode(mode);
    }

    private void SelectStudioMode(VideoMode mode)
    {
        for (var index = 0; index < VideoConditioningModeBox.Items.Count; index++)
        {
            if (VideoConditioningModeBox.Items[index] is ComboBoxItem { Tag: VideoMode value }
                && value == mode)
            {
                VideoConditioningModeBox.SelectedIndex = index;
                UpdateStudioModeButtons();
                return;
            }
        }
    }

    private void UpdateStudioModeButtons()
    {
        if (VideoStudioTextModeButton is null || VideoStudioImageModeButton is null) return;
        var image = _conditioningMode != VideoMode.Text;
        VideoStudioTextModeButton.Content = UiLanguage.Pick("文生视频", "Text to video");
        VideoStudioImageModeButton.Content = UiLanguage.Pick("图生视频", "Image to video");
        VideoStudioImageModeButton.IsEnabled = VideoConditioningModeBox.Items.OfType<ComboBoxItem>()
            .Any(item => item.Tag is VideoMode.FirstFrame or VideoMode.SingleReferenceImage);
        VideoStudioTextModeButton.IsEnabled = VideoConditioningModeBox.Items.OfType<ComboBoxItem>()
            .Any(item => item.Tag is VideoMode.Text);
        MarkChoice(VideoStudioTextModeButton, !image);
        MarkChoice(VideoStudioImageModeButton, image);
        VideoStudioQuickSettings.Visibility = IsVideoStudioSplitLayout && !image && !HasAppliedTemplate
            && VideoTemplatePicker?.Visibility != Visibility.Visible && VideoLayoutRoot.ActualHeight >= 488
            ? Visibility.Visible : Visibility.Collapsed;
        StudioTemplate.Visibility = CanInsertPromptTemplate ? Visibility.Visible : Visibility.Collapsed;
        if (_profileProvider is null || VideoJobWidthBox is null || VideoJobDurationBox is null) return;
        var caps = CurrentProfile.Capabilities;
        var aspect = VideoJobWidthBox.Value / Math.Max(1, VideoJobHeightBox.Value);
        foreach (var button in StudioAspectGroup.Children.OfType<Button>())
        {
            var ratio = (button.Tag as string) switch { "square" => 1d, "portrait" => 9d/16, _ => 16d/9 };
            MarkChoice(button, Math.Abs(aspect - ratio) < .045);
        }
        foreach (var button in StudioDurationGroup.Children.OfType<Button>())
        {
            var seconds = int.Parse((string)button.Tag);
            button.IsEnabled = seconds >= caps.MinimumDurationSeconds && seconds <= caps.MaximumDurationSeconds;
            button.Content = UiLanguage.IsEnglish ? $"{seconds} s" : $"{seconds} 秒";
            MarkChoice(button, Math.Abs(VideoJobDurationBox.Value - seconds) < .1);
        }
    }

    private static void MarkChoice(Button button, bool selected)
    {
        var brushes = Application.Current.Resources;
        button.Background = (Brush)brushes[selected ? "RaisedBrush" : "TransparentBrush"];
        button.Foreground = (Brush)brushes[selected ? "ChapterInkBrush" : "TextSecondaryBrush"];
        button.BorderThickness = new Thickness(1);
        button.BorderBrush = (Brush)brushes[selected ? "ReadingEdgeBrush" : "TransparentBrush"];
        button.FontWeight = selected ? FontWeights.SemiBold : FontWeights.Normal;
        button.CornerRadius = new CornerRadius(9);
    }
}
