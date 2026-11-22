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

    /// <summary>Raised for immediate parent-side persistence; null restores adaptive video input height.</summary>
    public event Action<double?>? InputRatioChanged;

    /// <summary>Raised when the preview temporarily switches between fit and native-pixel size.</summary>
    public event Action<bool>? PreviewActualSizeChanged;

    public void ApplyReadingLayout(ReadingLayoutPreferences preferences)
    {
        _readingLayout = preferences.Normalize();
        _previewActualSize = _readingLayout.VideoPreviewActualSize;
        VideoComposerSurface.Padding = _readingLayout.CompactDensity
            ? new Thickness(8, 6, 8, 6)
            : new Thickness(12, 8, 12, 8);
        VideoComposerGrid.RowSpacing = _readingLayout.CompactDensity ? 4 : 8;
        UpdatePreviewSizeAction();
        UpdatePromptLayout();
        ApplyVideoInputRatio();
        UpdateVideoPreviewLayout();
    }

    private void VideoInputResizeBar_ResizeBy(double delta)
    {
        var budget = InputHeightBudget();
        var current = _readingLayout.VideoInputRatio ?? VideoPromptInput.ActualHeight / budget;
        var ratio = Math.Clamp(current + delta / budget,
            ReadingLayoutPreferences.MinimumManualInputRatio,
            ReadingLayoutPreferences.MaximumManualInputRatio);
        _readingLayout = _readingLayout with { VideoInputRatio = ratio };
        ApplyVideoInputRatio();
        InputRatioChanged?.Invoke(ratio);
    }

    private void VideoInputResizeBar_RestoreAutomatic()
    {
        _readingLayout = _readingLayout with { VideoInputRatio = null };
        ApplyVideoInputRatio();
        InputRatioChanged?.Invoke(null);
    }

    private void ApplyVideoInputRatio()
    {
        if (_readingLayout.VideoInputRatio is not { } ratio || ActualHeight <= 0)
        {
            VideoPromptInput.ClearValue(FrameworkElement.HeightProperty);
            VideoPromptInput.MaxHeight = 188;
            UpdatePromptLayout();
            return;
        }

        var budget = InputHeightBudget();
        var minimum = Math.Max(VideoPromptInput.MinHeight, Math.Ceiling(_readingLayout.InputFontSize * 1.6) + 18);
        VideoPromptInput.MaxHeight = double.PositiveInfinity;
        var maximum = Math.Min(budget * .72, MaximumPromptHeightForPreview());
        VideoPromptInput.Height = Math.Clamp(budget * ratio, minimum, Math.Max(minimum, maximum));
    }

    private double InputHeightBudget()
    {
        var shell = Math.Max(1, ActualHeight - VideoCommandSurface.ActualHeight - VideoInputResizeBar.ActualHeight);
        // The prompt box shares the automatic composer row with its title, hints,
        // media controls, and optional per-job parameters. Only its remaining
        // height can be assigned to a persisted ratio.
        var composerChrome = Math.Max(0, VideoComposerSurface.ActualHeight - VideoPromptInput.ActualHeight);
        return Math.Max(1, shell - composerChrome);
    }

    private bool UseNarrowVideoComposer()
        // At 150% scale a 680x860 window leaves the page roughly 360 DIP after
        // its persistent header. Preserve an 88-DIP preview below the task state
        // before allowing either automatic or persisted input sizing to consume
        // extra vertical space. This never changes the persisted ratio itself.
        => ActualHeight > 0 && ActualHeight < MinimumVideoPreviewHeight + VideoCommandSurface.ActualHeight + 268;

    private double MaximumPromptHeightForPreview()
    {
        if (!UseNarrowVideoComposer()) return VideoPromptInput.MaxHeight;
        var commandHeight = Math.Max(64, VideoCommandSurface.ActualHeight);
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
        var label = _previewActualSize ? "适应预览大小" : "原始大小预览";
        VideoPreviewSizeGlyph.Glyph = _previewActualSize ? "\uE73F" : "\uE740";
        AutomationProperties.SetName(VideoPreviewSizeButton, label);
        ToolTipService.SetToolTip(VideoPreviewSizeButton, label);
    }
}
