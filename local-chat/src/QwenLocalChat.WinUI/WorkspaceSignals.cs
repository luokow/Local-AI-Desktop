using Microsoft.UI.Composition;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Hosting;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;
using QwenLocalChat.Core;
using Windows.UI.ViewManagement;

namespace QwenLocalChat_WinUI;

// Built only for a live assistant row (x:Load). The row owns the animations; no timers
// or static collection of replies is retained when a virtualized item is recycled.
public sealed class AnimatedReplySignal : StackPanel
{
    public AnimatedReplySignal()
    {
        Orientation = Orientation.Horizontal;
        IsHitTestVisible = false;
        Height = 18;
        Spacing = 2;
        foreach (var height in new[] { 6, 12, 16, 10, 7 })
            Children.Add(new Border { Width = 2.5, Height = height, CornerRadius = new(1.25),
                VerticalAlignment = VerticalAlignment.Center, Background = (Brush)Application.Current.Resources["AccentBrush"] });
        Loaded += (_, _) => Animate();
        Unloaded += (_, _) => Stop();
    }

    private void Animate()
    {
        if (!new UISettings().AnimationsEnabled) return;
        int i = 0;
        foreach (Border bar in Children)
        {
            var visual = ElementCompositionPreview.GetElementVisual(bar);
            visual.CenterPoint = new(1.25f, (float)bar.Height / 2, 0);
            var pulse = visual.Compositor.CreateScalarKeyFrameAnimation();
            pulse.InsertKeyFrame(0, 1);
            pulse.InsertKeyFrame(0.47f, 0.33f);
            pulse.InsertKeyFrame(1, 1);
            pulse.Duration = TimeSpan.FromMilliseconds(860);
            pulse.DelayTime = TimeSpan.FromMilliseconds(105 * i++);
            pulse.IterationBehavior = AnimationIterationBehavior.Forever;
            visual.StartAnimation("Scale.Y", pulse);
        }
    }

    private void Stop()
    {
        foreach (var bar in Children)
            ElementCompositionPreview.GetElementVisual(bar).StopAnimation("Scale.Y");
    }
}

// The ring represents service state, independent of the task running below it.
// The user's selected mark remains independent of palette and page artwork.
public sealed class ModelSignal : Grid
{
    private readonly Ellipse _track = new() { StrokeThickness = 1.8 };
    private readonly Image _mark = new() { Width = 20, Height = 20, Stretch = Stretch.Uniform };
    private readonly Canvas _motif = new() { Width = 24, Height = 24 };
    private string? _icon;
    private readonly FontIcon _error = new() { Glyph = "\uE783", FontSize = 16 };

    public ModelSignal()
    {
        Width = Height = 36;
        IsHitTestVisible = false;
        AutomationProperties.SetAccessibilityView(this, Microsoft.UI.Xaml.Automation.Peers.AccessibilityView.Raw);
        Children.Add(_track);
        Children.Add(_mark);
        Children.Add(_motif);
        Children.Add(_error);
    }

    internal void Display(ModelLifecycleState state, ImageSource? mark, bool show)
    {
        var failed = state == ModelLifecycleState.Failed;
        var online = state is ModelLifecycleState.Ready or ModelLifecycleState.Reused;
        var busy = state == ModelLifecycleState.Starting;
        Visibility = show ? Visibility.Visible : Visibility.Collapsed;
        if (!show) return;
        var ink = (Brush)Application.Current.Resources[failed ? "DangerBrush" : online || busy ? "AccentBrush" : "TextMutedBrush"];
        _track.Stroke = _error.Foreground = ink;
        _track.Opacity = busy ? 0.25 : online || failed ? 1 : 0.62;
        _track.StrokeDashArray = failed || online || busy ? new DoubleCollection() : new DoubleCollection { 1.2, 2 };
        _mark.Source = mark;
        _mark.Opacity = online || busy ? 1 : 0.75;
        var icon = AppearanceController.Current.IconId;
        if (icon != _icon) DrawMotif(icon);
        _mark.Visibility = failed || _motif.Children.Count > 0 ? Visibility.Collapsed : Visibility.Visible;
        _motif.Visibility = failed ? Visibility.Collapsed : Visibility.Visible;
        _motif.Opacity = online || busy ? 1 : 0.8;
        _error.Visibility = failed ? Visibility.Visible : Visibility.Collapsed;
    }

    private void DrawMotif(string icon)
    {
        _icon = icon;
        _motif.Children.Clear();
        var ink = (Brush)Application.Current.Resources["ChapterKickerBrush"];
        if (icon == "orbit")
        {
            var moon = new Ellipse { Width = 12, Height = 12, Stroke = ink, StrokeThickness = 1.3 };
            Canvas.SetLeft(moon, 6); Canvas.SetTop(moon, 6);
            _motif.Children.Add(moon);
            var orbit = new Ellipse { Width = 22, Height = 7, StrokeThickness = 1.3, Stroke = ink,
                RenderTransform = new RotateTransform { CenterX = 11, CenterY = 3.5, Angle = -26 } };
            Canvas.SetLeft(orbit, 1); Canvas.SetTop(orbit, 8.5);
            _motif.Children.Add(orbit);
        }
        else if (icon == "pine")
        {
            var mountains = new Polygon { Stroke = ink, StrokeThickness = 1.35, StrokeLineJoin = PenLineJoin.Round };
            mountains.Points.Add(new(2, 17)); mountains.Points.Add(new(10, 7)); mountains.Points.Add(new(14, 13));
            mountains.Points.Add(new(17, 10)); mountains.Points.Add(new(22, 17));
            _motif.Children.Add(mountains);
            var dot = new Ellipse { Width = 4, Height = 4, Fill = ink };
            Canvas.SetLeft(dot, 14); Canvas.SetTop(dot, 3);
            _motif.Children.Add(dot);
        }
    }

}

public sealed partial class MainPage
{
    private bool _videoClosing, _textModelMissing;

    private QuickModelKind CurrentModelKind => SelectedWorkspace == VideoModeItem ? QuickModelKind.Video
        : SelectedWorkspace == HanhuaModeItem ? QuickModelKind.HanhuaFill : QuickModelKind.Text;

    // The tooltip, status mark and menu must agree, including a failed stop.
    private readonly record struct ModelCommand(QuickModelKind Kind, string? ProfileId, ModelLifecycleState State,
        string Status, string Label, bool Busy, bool Ready);

    private ModelCommand CurrentModelCommand(QuickModelKind kind)
    {
        var video = kind == QuickModelKind.Video;
        var chat = kind == QuickModelKind.Text;
        var (state, id, closing, stopFailed) = kind switch
        {
            QuickModelKind.Video => (_shared.VideoModelState, _shared.Settings.SelectedVideoProfileId, _videoClosing, _shared.VideoCloseFailed),
            QuickModelKind.HanhuaFill => (_shared.HanhuaFillModelState, _shared.Settings.HanhuaFillProfileId, _fillClosing, _shared.HanhuaCloseFailed),
            _ => (_shared.ChatModelState, _shared.Settings.SelectedTextProfileId, _chatClosing, _shared.ChatCloseFailed)
        };
        if (chat && _textModelMissing && state is ModelLifecycleState.NotStarted or ModelLifecycleState.Released or ModelLifecycleState.Failed && !stopFailed)
            return new(kind, id, state, UiLanguage.Pick("尚未选择文本模型", "No text model selected"), UiLanguage.Pick("选择模型", "Choose model"), false, false);
        if (chat && state == ModelLifecycleState.NotStarted && _shared.Generations.Count > 0)
            return new(kind, id, state, UiLanguage.Pick("正在准备聊天模型", "Preparing chat model"), UiLanguage.Pick("模型准备中", "Preparing model"), true, false);

        var name = video ? UiLanguage.Pick("视频模型", "video model")
            : chat ? UiLanguage.Pick("聊天模型", "chat model") : UiLanguage.Pick("填字模型", "fill model");
        var failed = state == ModelLifecycleState.Failed;
        var busy = state == ModelLifecycleState.Starting;
        var ready = state is ModelLifecycleState.Ready or ModelLifecycleState.Reused || (failed && stopFailed);
        var status = state switch
        {
            ModelLifecycleState.Starting when closing => UiLanguage.Pick($"{name}正在关闭", $"Closing {name}"),
            ModelLifecycleState.Starting => UiLanguage.Pick($"{name}正在启动", $"Starting {name}"),
            ModelLifecycleState.Ready => UiLanguage.Pick($"{name}已启动", $"{name} started"),
            ModelLifecycleState.Reused => UiLanguage.Pick($"{name}已复用", $"{name} reused"),
            ModelLifecycleState.Failed when stopFailed => UiLanguage.Pick($"{name}关闭失败", $"Could not close {name}"),
            ModelLifecycleState.Failed => UiLanguage.Pick($"{name}启动失败", $"Could not start {name}"),
            ModelLifecycleState.Released => UiLanguage.Pick($"{name}已释放", $"{name} released"),
            _ when chat => UiLanguage.Pick("未启动，发送时自动启动", "Starts when you send"),
            _ => UiLanguage.Pick($"{name}未启动", $"{name} not started"),
        };
        var label = (video, ready, failed) switch
        {
            _ when busy => status,
            (true, true, true) => UiLanguage.Pick("重试停止视频服务", "Retry stopping video service"),
            (true, false, true) => UiLanguage.Pick("重试启动视频服务", "Retry starting video service"),
            (true, true, false) => UiLanguage.Pick("停止视频服务", "Stop video service"),
            (true, false, false) => UiLanguage.Pick("启动视频服务", "Start video service"),
            (false, true, true) => UiLanguage.Pick("重试释放模型", "Retry releasing model"),
            (false, false, true) => UiLanguage.Pick("重试加载模型", "Retry loading model"),
            (false, true, false) => UiLanguage.Pick("释放当前模型", "Release current model"),
            _ => UiLanguage.Pick("提前加载模型", "Preload model"),
        };
        return new(kind, id, state, status, label, busy, ready);
    }

    private void RefreshModelSignal()
    {
        if (WorkspaceSignal is null || BrandIconImage is null || ComposerModelProgress is null || _shared is null) return;
        var api = ShowingChatApi;
        var managed = CurrentApiArea is { } area && CurrentApiScope(area) != null;
        var cloud = managed || api || IsCloudGameHanhua();
        // Image generation owns its progress. Never display a text service's state on an image draft.
        var image = CurrentApiArea == WorkspaceKind.Image;
        RefreshModelLock();
        ModelCommand? command = image ? null : CurrentModelCommand(CurrentModelKind);
        var busy = !cloud && command is { Busy: true };
        var failed = !cloud && command is { State: ModelLifecycleState.Failed };
        var mark = !cloud && !busy && !failed && command is { Ready: true } && _reading.ShowStatusBadges;
        var animate = busy && MotionEnabled;
        WorkspaceSignal.Visibility = mark ? Visibility.Visible : Visibility.Collapsed;
        ModelStatusMark.Display(command?.State ?? ModelLifecycleState.NotStarted, BrandIconImage.Source, mark);
        ComposerModelProgress.IsActive = animate;
        ComposerModelProgress.Visibility = animate ? Visibility.Visible : Visibility.Collapsed;
        ComposerModelIcon.Visibility = mark || animate ? Visibility.Collapsed : Visibility.Visible;
        ComposerModelIcon.Glyph = cloud ? "\uE753" : busy ? "\uE917" : failed ? "\uE72C" : "\uE950";
        ComposerModelIcon.Foreground = (Brush)Application.Current.Resources[failed ? "DangerBrush" : "TextSecondaryBrush"];

        var summary = image ? ImageModel : command?.Kind == QuickModelKind.Video ? VideoModelSummaryText : TextModelSummaryText;
        if (summary is null) return;
        var status = cloud ? "" : command?.Status ?? "";
        var hint = managed ? summary.Text + "\n" + UiLanguage.Pick("点击管理 API 连接", "Click to manage API connections")
            : image ? $"{AutomationProperties.GetHelpText(ImageModel)}\n{ModelPickerHelp}"
            : api ? ChatApiHelp : cloud ? CloudModelHelp : $"{summary.Text}\n{status}\n{ModelPickerHelp}";
        if (failed && command is { } failure) hint = $"{summary.Text}\n{status}\n" + UiLanguage.Pick($"右键{failure.Label}", $"Right-click to {failure.Label.ToLowerInvariant()}");
        var picker = command?.Kind switch
        {
            null => UiLanguage.Pick("切换生图模型", "Switch image model"),
            QuickModelKind.Video => UiLanguage.Pick("切换视频模型", "Switch video model"),
            QuickModelKind.HanhuaFill => UiLanguage.Pick("切换填字模型", "Switch fill model"),
            _ => UiLanguage.Pick("切换文本模型", "Switch text model")
        };
        WorkspaceModelMenu.Visibility = Visibility.Visible;
        if (cloud) picker = UiLanguage.Pick("切换连接或模型","Switch connection or model");
        AutomationProperties.SetName(WorkspaceModelMenu, picker);
        ToolTipService.SetToolTip(WorkspaceModelMenu, picker);
        AutomationProperties.SetName(ComposerModelButton, summary.Text);
        AutomationProperties.SetItemStatus(ComposerModelButton, status);
        AutomationProperties.SetHelpText(ComposerModelButton, hint);
        if (ToolTipService.GetToolTip(ComposerModelButton) is not ToolTip tip)
        {
            tip = new ToolTip { Placement = Microsoft.UI.Xaml.Controls.Primitives.PlacementMode.Top };
            ToolTipService.SetToolTip(ComposerModelButton, tip);
        }
        tip.Content = hint;
    }
}
