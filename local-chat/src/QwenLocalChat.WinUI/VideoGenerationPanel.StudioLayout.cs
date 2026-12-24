using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Text;
using QwenLocalChat.Core;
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

    // On a narrow window keep the live preview above the same real controls.
    // Short windows, advanced parameter popovers and resumed jobs retain the
    // compact transport rather than letting a card cover the results.
    private bool StackedStudio => !IsVideoStudioSplitLayout && VideoLayoutRoot.ActualHeight >= 470
        && VideoLayoutRoot.ActualWidth >= 320 && VideoIntroduction.Visibility == Visibility.Visible
        && VideoJobParametersDetails.Visibility != Visibility.Visible
        && VideoPreviewFrame.Visibility != Visibility.Visible && !HasAppliedTemplate;
    private bool StudioControls => IsVideoStudioSplitLayout || StackedStudio;

    private bool _studioCustomIntroduction;
    private ImageSource? _themePreview;
    private ImageSource? _openingFrame;
    private string? _openingPath;
    private readonly HashSet<string> _studioEntrySessions = new(StringComparer.Ordinal);

    /// <summary>
    /// True when this panel represents a real draft, selected material, task, or an
    /// explicit entry into the studio. A bootstrap session alone remains a shared
    /// welcome-state concern and must not force the editor open.
    /// </summary>
    internal bool HasStudioWork => _sessions.Sessions.Count > 0 && (
        _studioEntrySessions.Contains(ActiveSession.Id)
        || !string.IsNullOrWhiteSpace(ComposerText)
        || HasAppliedTemplate
        || !string.IsNullOrWhiteSpace(_firstFramePath)
        || !string.IsNullOrWhiteSpace(_lastFramePath)
        || _referenceImagePaths.Any(path => !string.IsNullOrWhiteSpace(path))
        || _referenceVideoPaths.Any(path => !string.IsNullOrWhiteSpace(path))
        || _referenceAudioPaths.Any(path => !string.IsNullOrWhiteSpace(path))
        || IsActiveSessionGenerating || IsActiveSessionQueued || !string.IsNullOrWhiteSpace(_previewOutputPath)
        || _sessions.Sessions.Count > 0 && (ActiveSession.Versions.Count > 0 || ActiveSession.PendingFilm is not null
            || !string.IsNullOrWhiteSpace(ActiveSession.LastError)
            || !string.IsNullOrWhiteSpace(ActiveSession.LastStatus)));

    internal string HomePrompt
    {
        get => VideoPromptInput.Text;
        set
        {
            if (!string.Equals(VideoPromptInput.Text, value, StringComparison.Ordinal))
                VideoPromptInput.Text = value;
        }
    }

    /// <summary>Enters the real editor without queuing or submitting a generation.</summary>
    internal void BeginStudioDraft(string? prompt)
    {
        var session = ActiveSession;
        _studioEntrySessions.Add(session.Id);
        if (!string.IsNullOrWhiteSpace(prompt) && !string.Equals(VideoPromptInput.Text, prompt, StringComparison.Ordinal))
            VideoPromptInput.Text = prompt;
        // The landing editor already writes through to VideoPromptInput.
        // Opening a blank studio must not rewrite history or rebuild the picker.
        if (!string.IsNullOrWhiteSpace(prompt)) FlushActiveDraft();
        DispatcherQueue.TryEnqueue(() => VideoPromptInput.Focus(FocusState.Programmatic));
    }

    /// <summary>
    /// Opens the production image picker. Cancellation leaves the shared landing
    /// page and draft unchanged. A chosen file becomes the actual first-frame input.
    /// </summary>
    internal async Task<bool> BeginStudioImageAsync()
    {
        if (_profileProvider is null
            || !VideoConditioningModeBox.Items.OfType<ComboBoxItem>()
                .Any(item => item.Tag is VideoMode.FirstFrame))
        {
            ShowWorkspaceNotice(UiLanguage.Pick("当前视频模型不支持首帧图片。", "The current video model does not support an opening image."));
            return false;
        }

        var sessionId = ActiveSession.Id;
        var path = await PickImagePathAsync();
        if (string.IsNullOrWhiteSpace(path) || !IsLoaded || ActiveSession.Id != sessionId) return false;

        SelectStudioMode(VideoMode.FirstFrame);
        _firstFramePath = path;
        _studioEntrySessions.Add(ActiveSession.Id);
        UpdateMediaPathLabels();
        DispatcherQueue.TryEnqueue(() => VideoPromptInput.Focus(FocusState.Programmatic));
        return true;
    }

    internal void SetStudioArtwork(ImageSource? image, bool customCopy)
    {
        _studioCustomIntroduction = customCopy;
        _themePreview = image;
        RefreshOpeningFrame();
        UpdateStudioPreviewPresentation();
    }

    private void RefreshOpeningFrame()
    {
        if (StudioArtwork is null) return;
        string? path = _conditioningMode is VideoMode.FirstFrame or VideoMode.FirstLastFrame
            && FirstFrameThumb?.Source is not null ? _firstFramePath : null;
        if (_openingPath != path)
        {
            _openingPath = path;
            _openingFrame = path is null ? null : new Microsoft.UI.Xaml.Media.Imaging.BitmapImage
            {
                DecodePixelWidth = 960, UriSource = new Uri(path)
            };
        }
        StudioArtwork.Source = _openingFrame ?? _themePreview;
        StudioArtwork.Margin = _openingFrame is not null ? new Thickness(2)
            : StackedStudio ? new Thickness(8) : new Thickness(36,24,36,42);
        StudioHint.Text = _openingFrame is not null
            ? UiLanguage.Pick("首帧预览 · 拖动时间轴可预演时长", "Opening frame · Scrub to check the duration")
            : _themePreview is null
            ? UiLanguage.Pick("拖动时间轴可预演时长", "Scrub to check the duration")
            : UiLanguage.Pick("题图预览 · 拖动时间轴可预演时长", "Artwork only · Scrub to check the duration");
        StudioArtwork.Opacity = _openingFrame is null ? .9 : 1;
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
        VideoInputResizeBar.Visibility = StudioControls ? Visibility.Collapsed : Visibility.Visible;
        VideoComposerSurface.Margin = new Thickness(split ? 16 : 0, StackedStudio ? 12 : 0, 0, 0);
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

        VideoPromptInput.BorderThickness = new Thickness(StudioControls ? 1 : 0);
        VideoPromptInput.CornerRadius = new CornerRadius(StudioControls ? 12 : 0);
        VideoPromptInput.BorderBrush = (Brush)Application.Current.Resources[StudioControls ? "BorderBrush" : "TransparentBrush"];
        VideoPromptInput.Background = (Brush)Application.Current.Resources[StudioControls ? "WindowBackgroundBrush" : "TransparentBrush"];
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
        UpdatePreviewMetric();
    }

    private void UpdateStudioPreviewPresentation()
    {
        var split = StudioControls;
        bool stacked = StackedStudio;
        VideoStudioHeader.Visibility = split ? Visibility.Visible : Visibility.Collapsed;
        VideoStudioHeader.Spacing = stacked ? 3 : 10;
        VideoStudioQuickSettings.Spacing = stacked ? 2 : 7;
        StudioHint.Visibility = stacked ? Visibility.Collapsed : Visibility.Visible;
        VideoStudioCompositionHost.Margin = stacked ? new Thickness(8,4,8,4) : new Thickness(38,58,38,46);
        VideoPreviewRegion.Padding = stacked ? new Thickness(10,7,10,3) : new Thickness(16);
        VideoPreviewCaption.Padding = new Thickness(0,0,0,stacked ? 4 : 12);
        VideoPreviewTimelineSurface.Margin = new Thickness(0,stacked ? 2 : 8,0,0);
        VideoComposerSurface.Padding = stacked ? new Thickness(12,8,12,10) : new Thickness(16);
        VideoComposerGrid.RowSpacing = stacked ? 4 : IsVideoStudioSplitLayout ? 11 : 0;
        StudioOverflowExpand.Visibility = split ? Visibility.Collapsed : Visibility.Visible;
        if (stacked) VideoLandingTailRow.Height = new GridLength(0);
        // Use the actual workspace artwork and placement. A custom text or
        // disabled header must survive a theme switch and a resize.
        bool defaults = split && !_studioCustomIntroduction;
        VideoIntroduction.UseExternalPreview(defaults);
        var idle = VideoIntroduction.Visibility == Visibility.Visible;
        var hasPlayableClip = VideoPreviewFrame.Visibility == Visibility.Visible;
        VideoStudioEmptyPreview.Visibility = defaults && idle && !hasPlayableClip
            ? Visibility.Visible : Visibility.Collapsed;
        UpdateStudioAspectFrame(defaults && idle && !hasPlayableClip);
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

    private void UpdateStudioAspectFrame(bool visible)
    {
        VideoCanvasFrame.Visibility = visible ? Visibility.Visible : Visibility.Collapsed;
        VideoStudioAspectFrame.Visibility = visible ? Visibility.Visible : Visibility.Collapsed;
        if (!visible || VideoJobWidthBox is null || VideoJobHeightBox is null) return;

        // The host owns only the canvas well. It deliberately excludes the
        // caption and the surrounding paper gutter, so Width / Height below
        // remains the exact selected output ratio at every scale.
        var frameWidth = VideoStudioCompositionHost.ActualWidth;
        var frameHeight = VideoStudioCompositionHost.ActualHeight;
        var sourceWidth = VideoJobWidthBox.Value;
        var sourceHeight = VideoJobHeightBox.Value;
        if (frameWidth <= 0 || frameHeight <= 0 || sourceWidth <= 0 || sourceHeight <= 0) return;

        var ratio = sourceWidth / sourceHeight;
        var width = Math.Min(frameWidth, frameHeight * ratio);
        var height = width / ratio;
        if (height > frameHeight)
        {
            height = frameHeight;
            width = height * ratio;
        }

        var oldWidth = VideoStudioAspectFrame.Width;
        var oldHeight = VideoStudioAspectFrame.Height;
        VideoStudioAspectFrame.Width = Math.Max(48, width);
        VideoStudioAspectFrame.Height = Math.Max(48, height);
        if (!_readingLayout.InterfaceMotion || !new Windows.UI.ViewManagement.UISettings().AnimationsEnabled
            || double.IsNaN(oldWidth) || double.IsNaN(oldHeight) || oldWidth <= 0 || oldHeight <= 0)
        {
            VideoStudioAspectScale.ScaleX = VideoStudioAspectScale.ScaleY = 1;
            return;
        }

        var visual = Microsoft.UI.Xaml.Hosting.ElementCompositionPreview.GetElementVisual(VideoStudioAspectFrame);
        var settle = visual.Compositor.CreateVector3KeyFrameAnimation();
        settle.InsertKeyFrame(0, new((float)(oldWidth / width), (float)(oldHeight / height), 1));
        settle.InsertKeyFrame(1, System.Numerics.Vector3.One,
            visual.Compositor.CreateCubicBezierEasingFunction(new(0.2f, 0.75f), new(0.2f, 1)));
        settle.Duration = TimeSpan.FromMilliseconds(220);
        visual.StartAnimation("Scale", settle);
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
        RefreshOpeningFrame();
        var image = _conditioningMode != VideoMode.Text;
        VideoStudioTextModeButton.Content = UiLanguage.Pick("文生视频", "Text to video");
        VideoStudioImageModeButton.Content = UiLanguage.Pick("图生视频", "Image to video");
        VideoStudioImageModeButton.IsEnabled = VideoConditioningModeBox.Items.OfType<ComboBoxItem>()
            .Any(item => item.Tag is VideoMode.FirstFrame or VideoMode.SingleReferenceImage);
        VideoStudioTextModeButton.IsEnabled = VideoConditioningModeBox.Items.OfType<ComboBoxItem>()
            .Any(item => item.Tag is VideoMode.Text);
        MarkChoice(VideoStudioTextModeButton, !image);
        MarkChoice(VideoStudioImageModeButton, image);
        VideoStudioQuickSettings.Visibility = StudioControls && !image && !HasAppliedTemplate
            && VideoTemplatePicker?.Visibility != Visibility.Visible && (StackedStudio || VideoLayoutRoot.ActualHeight >= 488)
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
        // Keep the selected state readable at a glance in both themes; this is
        // cosmetic only and does not replace the button's semantic state.
        button.Foreground = (Brush)brushes[selected ? "ChapterRuleBrush" : "TextSecondaryBrush"];
        button.BorderThickness = new Thickness(1);
        button.BorderBrush = (Brush)brushes[selected ? "ChapterRuleBrush" : "TransparentBrush"];
        button.FontWeight = selected ? FontWeights.SemiBold : FontWeights.Normal;
        button.CornerRadius = new CornerRadius(9);
    }
}
