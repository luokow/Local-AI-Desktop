using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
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
    private bool IsVideoStudioSplitLayout => !WatchingClip && VideoLayoutRoot.ActualWidth >= 860
        && VideoLayoutRoot.ActualHeight >= 420;

    // On a narrow window keep the live preview above the same real controls.
    // Short windows, advanced parameter popovers and resumed jobs retain the
    // compact transport rather than letting a card cover the results.
    private bool StackedStudio => !WatchingClip && !IsVideoStudioSplitLayout && VideoLayoutRoot.ActualHeight >= 470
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
        // A history conflict needs the editor's recovery notice even before the
        // first keystroke. An empty library or a temporary read lock does not.
        _sessionStore?.HasIdentityConflict == true
        || _studioEntrySessions.Contains(ActiveSession.Id)
        || !string.IsNullOrWhiteSpace(ComposerText)
        || HasAppliedTemplate
        || !string.IsNullOrWhiteSpace(_firstFramePath)
        || !string.IsNullOrWhiteSpace(_lastFramePath)
        || _referenceImagePaths.Any(path => !string.IsNullOrWhiteSpace(path))
        || _referenceVideoPaths.Any(path => !string.IsNullOrWhiteSpace(path))
        || _referenceAudioPaths.Any(path => !string.IsNullOrWhiteSpace(path))
        || IsActiveSessionGenerating || IsActiveSessionQueued || !string.IsNullOrWhiteSpace(ActiveSession.LastOutputPath)
        || !string.IsNullOrWhiteSpace(_previewOutputPath)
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
    internal bool TrySelectTextMode()
    {
        if (!VideoConditioningModeBox.Items.OfType<ComboBoxItem>().Any(item => item.Tag is VideoMode.Text))
        {
            ShowWorkspaceNotice(UiLanguage.Pick("当前视频模型不支持文生视频。", "This model does not support text to video."));
            return false;
        }
        SelectStudioMode(VideoMode.Text);
        return true;
    }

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

    /// <summary>Collects real first and last frame inputs without starting a generation.</summary>
    internal async Task<bool> BeginStudioFirstLastFramesAsync()
    {
        if (_profileProvider is null || !VideoConditioningModeBox.Items.OfType<ComboBoxItem>()
                .Any(item => item.Tag is VideoMode.FirstLastFrame))
        {
            ShowWorkspaceNotice(UiLanguage.Pick("当前视频模型不支持首尾帧图片。", "The current video model does not support first and last frames."));
            return false;
        }
        var sessionId = ActiveSession.Id;
        var first = await PickImagePathAsync();
        if (string.IsNullOrWhiteSpace(first) || !IsLoaded || ActiveSession.Id != sessionId) return false;
        var last = await PickImagePathAsync();
        if (string.IsNullOrWhiteSpace(last) || !IsLoaded || ActiveSession.Id != sessionId) return false;
        SelectStudioMode(VideoMode.FirstLastFrame);
        _firstFramePath = first; _lastFramePath = last;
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
        // Artwork is an idle cue, never a substitute for the selected output
        // frame. Keep it small in the real output-ratio frame, while a user
        // supplied opening frame keeps its useful native area.
        StudioArtwork.MaxWidth = _openingFrame is null ? 346 : double.PositiveInfinity;
        StudioArtwork.MaxHeight = _openingFrame is null ? 173 : double.PositiveInfinity;
        StudioArtwork.Margin = _openingFrame is not null ? new Thickness(2)
            : StackedStudio ? new Thickness(8) : new Thickness(36,24,36,42);
        StudioPlanCaption.Text = _openingFrame is not null ? L("首帧预演", "First frame") : L("题图预演", "Preview");
        StudioHint.Text = _openingFrame is not null
            ? L("首帧示意，尚未生成成片", "Opening frame  No clip yet")
            : _themePreview is null ? L("尚未生成成片", "No clip yet")
            : L("题图示意，尚未生成成片", "Artwork only  No clip yet");
        StudioArtwork.Opacity = _openingFrame is null ? .9 : 1;
    }

    private void ApplyVideoStudioLayout()
    {
        var split = IsVideoStudioSplitLayout;
        // Give native pickers and labels their full working width in a wide
        // editor. The shared metric shrinks only at the common inspector break.
        var inspectorWidth = WorkspaceLayoutMetrics.InspectorWidth(VideoLayoutRoot.ActualWidth);
        VideoStudioPreviewColumn.Width = new GridLength(1, GridUnitType.Star);
        VideoStudioControlsColumn.Width = split ? new GridLength(inspectorWidth) : new GridLength(0);

        Grid.SetColumn(VideoContentHost, 0);
        Grid.SetColumnSpan(VideoContentHost, split ? 1 : 2);
        // Reserve the inter-pane air from the preview column. This keeps the
        // editor's actual inspector width at 386 instead of subtracting its
        // left margin from the native controls.
        VideoContentHost.Margin = new Thickness(0, 0,
            split ? WorkspaceLayoutMetrics.InspectorGap(VideoLayoutRoot.ActualWidth) : 0, 0);
        Grid.SetRow(VideoComposerSurface, split ? 0 : 2);
        Grid.SetColumn(VideoComposerSurface, split ? 1 : 0);
        Grid.SetColumnSpan(VideoComposerSurface, split ? 1 : 2);
        VideoInputResizeBar.Visibility = StudioControls ? Visibility.Collapsed : Visibility.Visible;
        VideoComposerSurface.Margin = new Thickness(0, StackedStudio ? 12 : 0, 0, 0);
        VideoStudioHeader.Visibility = split ? Visibility.Visible : Visibility.Collapsed;
        ApplyStudioSpacing();
        StudioSettingsLabel.Text = HasClip ? L("下一版草稿", "Next draft") : L("镜头草稿", "Shot draft");
        StudioDescriptionLabel.Text = UiLanguage.Pick("画面描述", "Description");
        ToolTipService.SetToolTip(StudioExpandPrompt, UiLanguage.Pick("展开视频提示词", "Expand prompt"));
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(StudioExpandPrompt, UiLanguage.Pick("展开视频提示词", "Expand prompt"));
        StudioAspectLabel.Text = L("画幅", "Aspect");
        StudioDurationLabel.Text = UiLanguage.Pick("时长", "Duration");

        VideoPromptInput.BorderThickness = new Thickness(StudioControls ? 1 : 0);
        VideoPromptInput.CornerRadius = new CornerRadius(StudioControls ? 12 : 0);
        VideoPromptInput.BorderBrush = (Brush)Application.Current.Resources[StudioControls ? "BorderBrush" : "TransparentBrush"];
        VideoPromptInput.Background = (Brush)Application.Current.Resources[StudioControls ? "WindowBackgroundBrush" : "TransparentBrush"];
        VideoPromptInput.VerticalAlignment = split ? VerticalAlignment.Stretch : VerticalAlignment.Center;
        VideoPromptInput.VerticalContentAlignment = VerticalAlignment.Top;
        ArrangeVideoComposerActions();
        ApplyVideoInputRatio();

        // Re-entering an editor does not resize the window. Apply the same
        // landing-only spacing as a resize, including the saved input height.
        UpdateLandingTail();
        UpdatePreviewMetric();
        ArrangeVideoJobParameters();
        UpdateVideoResultLayout();
    }

    private void UpdateTemplateCommands()
    {
        // A template can be applied via the header while the row is hidden.
        // Set both captions before measuring or moving commands between hosts.
        bool picking = VideoTemplatePicker?.Visibility == Visibility.Visible;
        var label = picking ? L("收起模板", "Hide templates")
            : HasAppliedTemplate ? L("更换模板", "Change template") : L("插入模板", "Insert template");
        var name = picking ? label : HasAppliedTemplate
            ? L("更换提示词模板", "Change prompt template") : L("插入提示词模板", "Insert prompt template");
        InsertVideoPromptTemplateButton.Content = label;
        AutomationProperties.SetName(InsertVideoPromptTemplateButton, name);
        StudioTemplate.Content = picking ? label : HasAppliedTemplate
            ? L("更换模板", "Change") : L("插入模板", _readingLayout.UiFontSize >= 18 ? "Template" : "Insert template");
        AutomationProperties.SetName(StudioTemplate, name);
        ToolTipService.SetToolTip(StudioTemplate, name);
    }

    private void ApplyStudioSpacing()
    {
        // Distribute spare height across groups. Keep the editor flexible on
        // short windows and when media, advanced settings or large type need room.
        var split = IsVideoStudioSplitLayout;
        var stacked = StackedStudio;
        var space = split ? Math.Clamp((VideoLayoutRoot.ActualHeight - 744) / 96, 0, 1) : 0;
        UpdateTemplateCommands();
        var compact = stacked && WorkspaceLayoutMetrics.CompactStudioCaptions(VideoLayoutRoot.ActualHeight);
        StudioAspectLabel.Visibility = StudioDurationLabel.Visibility = compact ? Visibility.Collapsed : Visibility.Visible;
        VideoStudioHeader.Spacing = stacked ? 3 : 9 + 5 * space;
        VideoComposerGrid.RowSpacing = stacked ? 4 : split ? 9 + 7 * space : 0;
        VideoStudioQuickSettings.RowSpacing = stacked ? 2 : 6 + 4 * space;
    }

    private bool CompactTemplateLanding => HasAppliedTemplate && !StudioControls
        && WorkspaceLayoutMetrics.StackComposerActions(VideoComposerSurface.ActualWidth);

    private void UpdateStudioPreviewPresentation()
    {
        var split = StudioControls;
        bool stacked = StackedStudio;
        VideoStudioHeader.Visibility = split ? Visibility.Visible : Visibility.Collapsed;
        ApplyStudioSpacing();
        StudioHint.Visibility = stacked ? Visibility.Collapsed : Visibility.Visible;
        VideoStudioCompositionHost.Margin = stacked ? new Thickness(8,4,8,4) : new Thickness(28,42,28,18);
        var compactTemplate = CompactTemplateLanding;
        var small = stacked || compactTemplate || VideoLayoutRoot.ActualHeight < 460;
        // A multi-line placeholder must not displace the heading or the editor.
        var shortIdentity = compactTemplate && UiLanguage.IsEnglish;
        var hint = shortIdentity ? "Face, outfit" : _identityPlaceholder;
        if (ExtraIdentityBox.PlaceholderText != hint)
        {
            ExtraIdentityBox.PlaceholderText = hint;
            ToolTipService.SetToolTip(ExtraIdentityBox, shortIdentity ? _identityPlaceholder : null);
        }
        // The right column starts inside a 1 DIP border and a 16 DIP inset.
        // Match that baseline on an open canvas, independent of font size.
        var top = IsVideoStudioSplitLayout ? 17 : small ? 5 : 10;
        VideoPreviewRegion.Padding = HasClip ? new Thickness(0, IsVideoStudioSplitLayout ? top : 0, 0, 0)
            : compactTemplate ? new Thickness(8,0,8,0)
            : small ? new Thickness(8,top,8,3) : new Thickness(10,top,10,7);
        VideoPreviewCaption.Padding = small ? new Thickness(0,0,0,4) : new Thickness(0,0,0,10);
        // Both headings share the 32 DIP tools row, including when the left row has no clip buttons.
        VideoPreviewCaption.MinHeight = IsVideoStudioSplitLayout ? 32 + VideoPreviewCaption.Padding.Bottom : 0;
        VideoPreviewTimelineSurface.Margin = new Thickness(0,stacked ? 2 : 8,0,0);
        VideoComposerSurface.Padding = VideoLayoutRoot.ActualHeight is > 0 and < 260
            ? new Thickness(12,4,12,4)
            : stacked || compactTemplate ? new Thickness(12,8,12,10) : new Thickness(20,16,20,16);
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
        var commands = RetryVideoButton.Visibility == Visibility.Visible || ResumeVideoButton.Visibility == Visibility.Visible
            || CancelVideoButton.Visibility == Visibility.Visible || OpenVideoOutputButton.Visibility == Visibility.Visible;
        VideoLayoutRoot.RowDefinitions[4].Height = new GridLength(commands ? WorkspaceLayoutMetrics.CommandAreaHeight : 0);
        VideoCommandSurface.Visibility = commands ? Visibility.Visible : Visibility.Collapsed;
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
        // Clamping the axes independently turned narrow portraits into squares.
        VideoStudioAspectFrame.Width = width;
        VideoStudioAspectFrame.Height = height;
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

    // A finished clip describes the previous take. Never use its dimensions
    // to suppress the settings for the next draft.
    private void UpdateParameterLabels()
    {
        var width = VideoActionRow.ActualWidth;
        var big = _readingLayout.UiFontSize >= 18;
        var showDetails = IsVideoStudioSplitLayout && width >= (UiLanguage.IsEnglish ? 286 : 270) + (big ? 42 : 0);
        bool onPreview = !HasClip && VideoPreviewCaption.Visibility == Visibility.Visible
            && VideoPreviewMetricText.Text == VideoPresetText.Text;
        VideoPresetText.Visibility = showDetails && !onPreview ? Visibility.Visible : Visibility.Collapsed;
        // The canvas also shows non-preset durations, e.g. an eight-second draft.
        bool onSelector = onPreview && VideoPreviewDurationText.Visibility == Visibility.Visible
            || StudioCompactChoices.Visibility == Visibility.Visible
            || VideoStudioQuickSettings.Visibility == Visibility.Visible && StudioDurationGroup.Children
                .OfType<Button>().Any(b => b.Tag is string tag && int.TryParse(tag, out var n) && n == VideoJobDurationBox.Value);
        VideoDurationSummaryText.Visibility = showDetails && !onSelector && width >= 298 + (big ? 50 : 0)
            ? Visibility.Visible : Visibility.Collapsed;
        ToolTipService.SetToolTip(VideoJobParametersToggle, $"{VideoParameterLabel.Text}  {VideoPresetText.Text}  {VideoDurationSummaryText.Text}");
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
        VideoStudioQuickSettings.Visibility = StudioControls && !HasClip && !image && !HasAppliedTemplate
            && VideoTemplatePicker?.Visibility != Visibility.Visible && (StackedStudio || VideoLayoutRoot.ActualHeight >= 488)
            ? Visibility.Visible : Visibility.Collapsed;
        StudioCompactChoices.Visibility = HasClip && IsVideoStudioSplitLayout && !HasAppliedTemplate
            && VideoTemplatePicker?.Visibility != Visibility.Visible && VideoLayoutRoot.ActualHeight >= 450
            ? Visibility.Visible : Visibility.Collapsed;
        StudioTemplate.Visibility = StudioControls && CanInsertPromptTemplate ? Visibility.Visible : Visibility.Collapsed;
        if (InsertVideoPromptTemplateButton is not null)
            InsertVideoPromptTemplateButton.Visibility = !StudioControls && CanInsertPromptTemplate ? Visibility.Visible : Visibility.Collapsed;
        ApplyStudioSpacing();
        if (VideoActionRow.ActualWidth > 0) ArrangeVideoComposerActions();
        SyncDraftChoices();
        if (_profileProvider is null || VideoJobWidthBox is null || VideoJobDurationBox is null) return;
        var caps = CurrentProfile.Capabilities;
        var aspect = VideoJobWidthBox.Value / Math.Max(1, VideoJobHeightBox.Value);
        VideoDraftAspectLabel.Text = L("下一版画幅", "Next draft aspect");
        VideoDraftDurationLabel.Text = L("下一版时长", "Next draft duration");
        foreach (var button in VideoDraftAspectGroup.Children.OfType<Button>())
        {
            var name = (button.Tag as string) switch
            {
                "square" => L("方形画幅 1 比 1", "Square aspect 1 by 1"),
                "portrait" => L("竖屏画幅 9 比 16", "Portrait aspect 9 by 16"),
                _ => L("横屏画幅 16 比 9", "Landscape aspect 16 by 9")
            };
            AutomationProperties.SetName(button, name);
            ToolTipService.SetToolTip(button, name);
        }
        foreach (var button in StudioAspectGroup.Children.OfType<Button>().Concat(VideoDraftAspectGroup.Children.OfType<Button>()))
        {
            var ratio = (button.Tag as string) switch { "square" => 1d, "portrait" => 9d/16, _ => 16d/9 };
            MarkChoice(button, Math.Abs(aspect - ratio) < .045);
        }
        foreach (var button in StudioDurationGroup.Children.OfType<Button>().Concat(VideoDraftDurationGroup.Children.OfType<Button>()))
        {
            var seconds = int.Parse((string)button.Tag);
            button.IsEnabled = seconds >= caps.MinimumDurationSeconds && seconds <= caps.MaximumDurationSeconds;
            button.Content = UiLanguage.IsEnglish ? $"{seconds} s" : $"{seconds} 秒";
            if (VideoDraftDurationGroup.Children.Contains(button))
            {
                var name = L($"视频时长 {seconds} 秒", $"Video duration {seconds} seconds");
                AutomationProperties.SetName(button, name);
                ToolTipService.SetToolTip(button, name);
            }
            MarkChoice(button, Math.Abs(VideoJobDurationBox.Value - seconds) < .1);
        }
    }

    private static void MarkChoice(Button button, bool selected)
    {
        var brushes = Application.Current.Resources;
        button.Background = (Brush)brushes[selected ? "ChoiceSelectedBrush" : "TransparentBrush"];
        // Mode, ratio and duration selections are quiet editor state. Reserve
        // the warm accent for the generation command and the timeline position.
        button.Foreground = (Brush)brushes[selected ? "TextPrimaryBrush" : "TextSecondaryBrush"];
        button.BorderThickness = new Thickness(0);
        button.BorderBrush = (Brush)brushes["TransparentBrush"];
        button.FontWeight = selected ? FontWeights.SemiBold : FontWeights.Normal;
        button.CornerRadius = new CornerRadius(9);
    }
}
