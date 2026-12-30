using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    // A user opening a finished session is watching. Completion of a job in an
    // open editor is not a request to close the editor, even on a narrow screen.
    private string? _watchRequestedFor;
    // Keep the destination layout during the file check. Only HasClip enables playback.
    private bool _openingPreview;
    private bool WatchingClip => _watchRequestedFor is not null && IsViewingSession(_watchRequestedFor)
        && (_openingPreview || HasClip);
    private bool HasPendingVideoWork(string id) => IsRunning(id) || IsQueued(id) || _pendingRestore?.Job.SessionId == id
        || _sessions.Find(id)?.ApiPending != null;
    private bool HasClip => _clipSeconds > 0 && VideoPreviewFrame.Visibility == Visibility.Visible;
    private bool _syncingChoices;
    private bool _layoutPending;
    private bool EditingParameters => VideoJobParametersDetails.Visibility == Visibility.Visible;

    private void InitReviewLabels()
    {
        VideoOpeningHint.Text = L("正在打开成片…", "Opening video…");
        NextDraftTitle.Text = L("下次生成", "Next draft");
        EditDraftLabel.Text = L("编辑草稿", "Edit draft");
        WatchClipLabel.Text = L("专注看片", "Watch");
        ClipMenuLabel.Text = L("成片操作", "Clip options");
        ClipFolderLabel.Text = L("文件位置", "Show file");
        CompactAspectLabel.Text = L("画幅", "Aspect");
        CompactDurationLabel.Text = L("时长", "Length");
        StudioPlanCaption.Text = L("题图预演", "Preview");
        AutomationProperties.SetName(NextAspect, CompactAspectLabel.Text);
        AutomationProperties.SetName(NextDuration, CompactDurationLabel.Text);
        AutomationProperties.SetName(ClipMenuButton, ClipMenuLabel.Text);
        AutomationProperties.SetName(VideoEditDraft, EditDraftLabel.Text);
        AutomationProperties.SetName(VideoWatchClip, WatchClipLabel.Text);
        ToolTipService.SetToolTip(VideoWatchClip, WatchClipLabel.Text);
        AutomationProperties.SetName(VideoComposerMoreButton, L("创作工具", "Creation tools"));
        ToolTipService.SetToolTip(VideoComposerMoreButton, L("创作工具、素材模式和快捷键", "Creation tools, media modes and shortcuts"));
        foreach (var button in VideoClipActions.Children.OfType<Button>())
            button.Click += (_, _) => ClipMenuButton.Flyout?.Hide();
        VideoJobParametersDetails.TabFocusNavigation = KeyboardNavigationMode.Cycle;
        VideoWorkflowOverlay.TabFocusNavigation = KeyboardNavigationMode.Cycle;
        VideoLayoutRoot.AddHandler(PointerPressedEvent, new PointerEventHandler(StudioPointerPressed), true);
    }

    private void StudioPointerPressed(object sender, PointerRoutedEventArgs e)
        => DismissStudioLayer(e.OriginalSource as DependencyObject);

    private void DismissStudioLayer(DependencyObject? source)
    {
        if (VideoWorkflowOverlay.Visibility == Visibility.Visible ||
            (!IsMentionListOpen() && !EditingParameters && VideoTemplatePicker?.Visibility != Visibility.Visible)) return;

        // Keep the originating click. Native popup trees and the control that
        // toggles a layer must never count as a second click on its backdrop.
        bool Inside(DependencyObject? element)
        {
            for (var node = source; node is not null && element is not null; node = VisualTreeHelper.GetParent(node))
                if (node == element) return true;
            return false;
        }

        if (!Inside(VideoLayoutRoot)) return;
        if (IsMentionListOpen())
        {
            if (!Inside(VideoMentionList) && !Inside(ActivePromptBox())) HideMentionPopup();
            return;
        }
        if (VideoLoraEditor.Visibility == Visibility.Visible)
        {
            if (!Inside(VideoLoraEditor) && !Inside(VideoLoraEdit) && !VideoLoraFiles.IsDropDownOpen)
                CloseLoraEditor(focus: false);
            return;
        }
        if (Inside(VideoTemplatePicker) || Inside(StudioTemplate) || Inside(InsertVideoPromptTemplateButton)
            || Inside(VideoJobParametersToggle) || Inside(VideoJobParametersDetails)) return;
        if (VideoTemplatePicker?.Visibility == Visibility.Visible) CloseTemplatePicker();
        else if (EditingParameters) SetJobParametersExpanded(false, focus: false);
    }

    private void VideoWatchClip_Click(object sender, RoutedEventArgs e)
    {
        if (!HasClip) return;
        FlushActiveDraft();
        _watchRequestedFor = ActiveSession.Id;
        SetJobParametersExpanded(false, focus: false);
        ApplyVideoStudioLayout();
        VideoPlayPauseButton.Focus(FocusState.Programmatic);
    }

    private void VideoEditDraft_Click(object sender, RoutedEventArgs e)
        => ShowClipEditor();

    private void ShowClipEditor(bool focus = true)
    {
        _watchRequestedFor = null;
        UpdateVideoIntroductionVisibility();
        ApplyVideoStudioLayout();
        if (focus) DispatcherQueue.TryEnqueue(() =>
        {
            if (!WatchingClip && !EditingParameters) (HasAppliedTemplate ? ExtraActionBox : VideoPromptInput).Focus(FocusState.Programmatic);
        });
    }

    private void MoveToPanel(FrameworkElement child, Panel target, int index = -1)
    {
        if (target.Children.Contains(child)) return;
        // Children of a closed Flyout have no visual Parent but still belong to
        // the XAML collection. Remove from the owning collection explicitly.
        Panel[] hosts = [VideoClipActions, ClipDirect, ClipHeaderActions, ClipVersionHeader, VideoVersionActions, VideoResultSummary,
            VideoInlineActions, StudioHeaderTools, StudioInlineMode, StudioModeMenu, StudioModeRow, VideoOverflowActions];
        foreach (var host in hosts)
        {
            if (!host.Children.Contains(child)) continue;
            host.Children.Remove(child);
            break;
        }
        if (index < 0) target.Children.Add(child);
        else target.Children.Insert(Math.Min(index, target.Children.Count), child);
    }

    private string DraftAspect()
    {
        var ratio = VideoJobWidthBox.Value / Math.Max(1, VideoJobHeightBox.Value);
        if (Math.Abs(ratio - 16d / 9) < .045) return "16:9";
        if (Math.Abs(ratio - 1) < .045) return "1:1";
        if (Math.Abs(ratio - 9d / 16) < .045) return "9:16";
        return $"{VideoJobWidthBox.Value:0}×{VideoJobHeightBox.Value:0}";
    }

    private void SyncDraftChoices()
    {
        if (_profileProvider is null || _syncingChoices || NextAspect is null) return;
        var caps = CurrentProfile.Capabilities;
        var duration = CurrentDurationSeconds();
        var aspect = DraftAspect();
        string Seconds(int seconds) => L($"{seconds} 秒", $"{seconds} s");
        var secondsText = Seconds(duration);
        if (WatchingClip)
        {
            var prompt = ComposerText.Trim().ReplaceLineEndings(" ");
            NextDraftText.Text = prompt.Length == 0 ? L("还没填写画面描述", "No description yet") : prompt;
            ToolTipService.SetToolTip(NextDraftText, NextDraftText.Text);
            var frame = IsApiVideoDraft
                ? DraftFrameLabel((int)Math.Round(VideoJobWidthBox.Value), (int)Math.Round(VideoJobHeightBox.Value))
                : aspect;
            NextDraftSettings.Text = $"{frame}  {secondsText}";
            if (VideoLayoutRoot.ActualWidth < 580) NextDraftText.Text = NextDraftSettings.Text;
        }
        if (StudioCompactChoices.Visibility != Visibility.Visible) return;
        _syncingChoices = true;
        try
        {
            var aspects = new[] { "16:9", "1:1", "9:16", aspect }.Distinct().ToArray();
            var durations = new[] { 5, 10, 15, duration }.Distinct().Where(value =>
                value == duration || value >= caps.MinimumDurationSeconds && value <= caps.MaximumDurationSeconds)
                .Order().Select(Seconds).ToArray();
            if (!NextAspect.Items.Cast<string>().SequenceEqual(aspects)) NextAspect.ItemsSource = aspects;
            if (!NextDuration.Items.Cast<string>().SequenceEqual(durations)) NextDuration.ItemsSource = durations;
            NextAspect.SelectedItem = aspect;
            NextDuration.SelectedItem = secondsText;
        }
        finally { _syncingChoices = false; }
    }

    private void NextAspect_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_syncingChoices || NextAspect.SelectedIndex is < 0 or > 2) return;
        VideoAspectButton_Click(StudioAspectGroup.Children[NextAspect.SelectedIndex], e);
    }

    private void NextDuration_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_syncingChoices || NextDuration.SelectedItem is not string text || !int.TryParse(text.Split(' ')[0], out var seconds)) return;
        if (VideoJobDurationBox.Value != seconds) VideoJobDurationBox.Value = seconds;
    }

    private void UpdateVideoResultLayout()
    {
        if (VideoVersionActions is null) return;
        var watching = WatchingClip;
        var loaded = HasClip;
        var versioned = _sessions.Sessions.Count > 0 && ActiveSession.SelectedVersion is not null;
        var width = VideoLayoutRoot.ActualWidth;
        var narrow = width < 580;
        var column = IsVideoStudioSplitLayout
            ? width - WorkspaceLayoutMetrics.InspectorWidth(width) - WorkspaceLayoutMetrics.InspectorGap(width)
            : watching ? Math.Min(840, width) : width;
        var scale = Math.Max(1, _readingLayout.UiFontSize / 14d);
        var compact = IsShortPlayer(VideoPreviewRegion.ActualHeight);
        var headerActions = watching && !compact && column >= (UiLanguage.IsEnglish ? 770 : 695) * scale
            && CancelVideoClipButton.Visibility != Visibility.Visible;
        var showActions = loaded || versioned;
        var onlyVersion = versioned && ActiveSession.Versions.Count == 1;
        VideoVersionPicker.Visibility = versioned && !onlyVersion ? Visibility.Visible : Visibility.Collapsed;
        VersionCaption.Visibility = onlyVersion ? Visibility.Visible : Visibility.Collapsed;
        VersionCaption.Text = TakeLabel(1);
        VideoVersionPicker.Width = (UiLanguage.IsEnglish ? 115 : 94) * scale;
        VideoWatchClip.Visibility = loaded && !watching ? Visibility.Visible : Visibility.Collapsed;
        // A short preview omits the whole caption. Keep Watch directly
        // accessible and put the existing selector in the clip menu.
        MoveToPanel(VideoWatchClip, compact ? VideoVersionActions : ClipHeaderActions, 0);
        MoveToPanel(VideoVersionPicker, compact ? VideoClipActions : ClipVersionHeader, compact ? 1 : -1);
        WatchClipLabel.Visibility = !compact && column >= 490 * scale ? Visibility.Visible : Visibility.Collapsed;
        if (compact && loaded && !watching) column -= Math.Max(32, VideoWatchClip.MinWidth) + VideoVersionActions.Spacing;
        StudioCanvasLabel.Text = loaded ? L("成片", "Clip") : L("构图预览", "Composition");
        StudioSettingsLabel.Text = loaded ? L("下一版草稿", "Next draft") : L("镜头草稿", "Shot draft");
        VideoContentHost.MaxWidth = watching ? 840 : double.PositiveInfinity;
        VideoVersionActions.Visibility = showActions ? Visibility.Visible : Visibility.Collapsed;
        VideoResultSummary.Visibility = showActions && !headerActions ? Visibility.Visible : Visibility.Collapsed;
        VideoResultSummary.Margin = new Thickness(0, showActions ? 7 : 0, 0, 0);
        MoveToPanel(VideoVersionActions, headerActions ? ClipHeaderActions : VideoResultSummary);
        VideoPreviewMetricText.HorizontalAlignment = headerActions ? HorizontalAlignment.Left : HorizontalAlignment.Right;
        ClipFolderLabel.Visibility = column >= (UiLanguage.IsEnglish ? 470 : 415) * scale ? Visibility.Visible : Visibility.Collapsed;
        ClipMenuLabel.Visibility = column >= (UiLanguage.IsEnglish ? 395 : 330) * scale ? Visibility.Visible : Visibility.Collapsed;
        bool directContinue = loaded && !headerActions && column >= (UiLanguage.IsEnglish ? 480 : 430) * scale;
        bool directCut = loaded && !headerActions && column >= (UiLanguage.IsEnglish ? 645 : 585) * scale;
        MoveToPanel(ContinueVideoClipButton, directContinue ? ClipDirect : VideoClipActions, directContinue ? 0 : 1);
        MoveToPanel(EditVideoClipButton, directCut ? ClipDirect : VideoClipActions, 1);
        VideoOpeningHint.Visibility = watching && !loaded ? Visibility.Visible : Visibility.Collapsed;
        StudioDraftStrip.Visibility = watching ? Visibility.Visible : Visibility.Collapsed;
        NextDraftSettings.Visibility = narrow ? Visibility.Collapsed : Visibility.Visible;
        StudioDraftStrip.ColumnSpacing = narrow ? 6 : 14;
        VideoPlayPauseButton.Visibility = VideoSoundButton.Visibility = loaded ? Visibility.Visible : Visibility.Collapsed;
        StudioPlanCaption.Visibility = loaded ? Visibility.Collapsed : Visibility.Visible;
        if (watching) SyncDraftChoices();
    }

    private void ScheduleStudioLayout()
    {
        if (_layoutPending) return;
        _layoutPending = DispatcherQueue.TryEnqueue(() =>
        {
            _layoutPending = false;
            if (_detaching) return;
            ApplyVideoStudioLayout();
            UpdateVideoPreviewLayout();
        });
    }
}
