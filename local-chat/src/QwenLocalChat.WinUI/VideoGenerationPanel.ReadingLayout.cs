using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private const double MinimumVideoPreviewHeight = 88;
    private const double NarrowAutomaticPromptMaximumHeight = 64;
    private ReadingLayoutPreferences _readingLayout = ReadingLayoutPreferences.SafeDefaults;
    private bool _previewActualSize;
    private double? _sharedComposerHeight;

    /// <summary>Raised with the requested shared card height; null restores automatic height.</summary>
    public event Action<double?>? ComposerHeightChanged;

    /// <summary>Raised when the preview temporarily switches between fit and native-pixel size.</summary>
    public event Action<bool>? PreviewActualSizeChanged;

    public void ApplyReadingLayout(ReadingLayoutPreferences preferences)
    {
        _readingLayout = preferences.Normalize();
        VideoJobParametersDetails.Transitions = new Microsoft.UI.Xaml.Media.Animation.TransitionCollection();
        if (_readingLayout.InterfaceMotion && new Windows.UI.ViewManagement.UISettings().AnimationsEnabled)
            VideoJobParametersDetails.Transitions.Add(new Microsoft.UI.Xaml.Media.Animation.EntranceThemeTransition { FromHorizontalOffset = 18 });
        _previewActualSize = _readingLayout.VideoPreviewActualSize;
        VideoMoreSendKeyHint.Text = ChatInteractionPolicy.EnterHint(
            _readingLayout.Workspaces.VideoCtrlEnter,
            UiLanguage.Pick("生成", "generate"),
            UiLanguage.Pick("换行", "new line"));
        VideoComposerSurface.Padding = WorkspaceLayoutMetrics.ComposerPadding(_readingLayout.CompactDensity);
        // A reading-scale change does not resize the composer. Reapply the
        // width-based action layout and its primary-action label explicitly.
        ArrangeVideoComposerActions();
        FitPromptPlaceholder();
        ShowShotPreview();
        UpdatePreviewSizeAction();
        UpdatePromptLayout();
        ApplyVideoInputRatio();
        UpdateVideoPreviewLayout();
    }

    private void VideoInputResizeBar_ResizeBy(double delta)
    {
        if (delta == 0) return;
        var current = _sharedComposerHeight ?? VideoComposerSurface.ActualHeight;
        ComposerHeightChanged?.Invoke(current + delta);
    }

    private void VideoInputResizeBar_RestoreAutomatic()
    {
        ComposerHeightChanged?.Invoke(null);
    }

    public void SetSharedComposerHeight(double? height)
    {
        _sharedComposerHeight = height;
        ApplyVideoInputRatio();
    }

    private void ApplyVideoInputRatio()
    {
        if (StudioControls || _sharedComposerHeight is not { } composerHeight)
        {
            VideoComposerSurface.ClearValue(FrameworkElement.MinHeightProperty);
            VideoPromptInput.ClearValue(FrameworkElement.HeightProperty);
            VideoPromptInput.MaxHeight = 188;
            UpdatePromptLayout();
            return;
        }

        // A saved chat height can be shorter than a prompt, shot plan and actions.
        // Let the Auto row grow to fit those controls without changing the ratio.
        VideoComposerSurface.MinHeight = composerHeight;
        var minimum = Math.Max(VideoPromptInput.MinHeight, Math.Ceiling(_readingLayout.InputFontSize * 1.6) + 18);
        VideoPromptInput.MaxHeight = double.PositiveInfinity;
        var chrome = Math.Max(0, VideoComposerSurface.ActualHeight - VideoPromptInput.ActualHeight);
        VideoPromptInput.Height = chrome > 0 ? Math.Max(minimum, composerHeight - chrome) : minimum;
    }

    private bool UseNarrowVideoComposer()
        // At 150% scale a 680x860 window leaves the page roughly 360 DIP after
        // its persistent header. Preserve an 88-DIP preview below the task state
        // before allowing either automatic or persisted input sizing to consume
        // extra vertical space. This never changes the persisted ratio itself.
        => !IsVideoStudioSplitLayout
            && ActualHeight > 0 && ActualHeight < MinimumVideoPreviewHeight + VideoCommandSurface.ActualHeight + 268;

    private double MaximumPromptHeightForPreview()
    {
        if (!UseNarrowVideoComposer()) return VideoPromptInput.MaxHeight;
        var commandHeight = Math.Max(WorkspaceLayoutMetrics.CommandAreaHeight, VideoCommandSurface.ActualHeight);
        var resizeHeight = Math.Max(18, VideoInputResizeBar.ActualHeight);
        var statusHeight = Math.Max(48, VideoTaskStatusSurface.ActualHeight);
        var composerChrome = Math.Max(60, VideoComposerSurface.ActualHeight - VideoPromptInput.ActualHeight);
        var available = ActualHeight - commandHeight - resizeHeight - statusHeight - MinimumVideoPreviewHeight - composerChrome;
        return Math.Max(VideoPromptInput.MinHeight, Math.Min(NarrowAutomaticPromptMaximumHeight, available));
    }

    private void VideoPreviewSizeButton_Click(object sender, RoutedEventArgs e)
    {
        _previewActualSize = !_previewActualSize;
        UpdatePreviewSizeAction();
        UpdateVideoPreviewLayout();
        PreviewActualSizeChanged?.Invoke(_previewActualSize);
    }

    private void UpdatePreviewSizeAction()
    {
        var label = _previewActualSize
            ? UiLanguage.Pick("适应预览大小", "Fit preview to available size")
            : UiLanguage.Pick("原始大小预览", "Preview at original size");
        VideoPreviewSizeGlyph.Glyph = _previewActualSize ? "\uE73F" : "\uE740";
        AutomationProperties.SetName(VideoPreviewSizeButton, label);
        ToolTipService.SetToolTip(VideoPreviewSizeButton, label);
    }
}
