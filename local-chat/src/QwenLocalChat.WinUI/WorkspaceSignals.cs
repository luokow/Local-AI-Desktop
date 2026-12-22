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
    private readonly ProgressRing _activity = new() { IsActive = false, Width = 36, Height = 36 };
    private bool _busy;

    public ModelSignal()
    {
        Width = Height = 36;
        IsHitTestVisible = false;
        AutomationProperties.SetAccessibilityView(this, Microsoft.UI.Xaml.Automation.Peers.AccessibilityView.Raw);
        Children.Add(_track);
        Children.Add(_activity);
        Children.Add(_mark);
        Children.Add(_motif);
        Children.Add(_error);
        Loaded += (_, _) => UpdateMotion();
        Unloaded += (_, _) => _activity.IsActive = false;
    }

    internal void Display(ModelLifecycleState state, ImageSource? mark, bool show)
    {
        var failed = state == ModelLifecycleState.Failed;
        var online = state is ModelLifecycleState.Ready or ModelLifecycleState.Reused;
        _busy = state == ModelLifecycleState.Starting && show;
        Visibility = show ? Visibility.Visible : Visibility.Collapsed;
        if (!show) { _activity.IsActive = false; return; }
        var ink = (Brush)Application.Current.Resources[failed ? "DangerBrush" : online || _busy ? "AccentBrush" : "TextMutedBrush"];
        _track.Stroke = _activity.Foreground = _error.Foreground = ink;
        _track.Opacity = _busy ? 0.25 : online || failed ? 1 : 0.62;
        _track.StrokeDashArray = failed || online || _busy ? new DoubleCollection() : new DoubleCollection { 1.2, 2 };
        _mark.Source = mark;
        _mark.Opacity = online || _busy ? 1 : 0.75;
        var icon = AppearanceController.Current.IconId;
        if (icon != _icon) DrawMotif(icon);
        _mark.Visibility = failed || _motif.Children.Count > 0 ? Visibility.Collapsed : Visibility.Visible;
        _motif.Visibility = failed ? Visibility.Collapsed : Visibility.Visible;
        _motif.Opacity = online || _busy ? 1 : 0.8;
        _error.Visibility = failed ? Visibility.Visible : Visibility.Collapsed;
        UpdateMotion();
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

    private void UpdateMotion()
    {
        _activity.IsActive = IsLoaded && _busy && new UISettings().AnimationsEnabled;
        _activity.Visibility = _activity.IsActive ? Visibility.Visible : Visibility.Collapsed;
    }
}

public sealed partial class MainPage
{
    private void RefreshModelSignal()
    {
        if (WorkspaceSignal is null || BrandIconImage is null) return;
        var state = SelectedWorkspace == VideoModeItem ? _shared.VideoModelState :
            SelectedWorkspace == HanhuaModeItem ? IsCloudGameHanhua() ? default : _shared.HanhuaFillModelState : _shared.ChatModelState;
        WorkspaceSignal.Display(state, BrandIconImage.Source, _reading.ShowStatusBadges && ActualWidth >= 940);
    }
}
