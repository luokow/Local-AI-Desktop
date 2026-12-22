using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Controls;

namespace QwenLocalChat_WinUI;

/// <summary>
/// Exposes a named workspace region as a UI Automation group without changing
/// its layout or taking input. The regions let assistive tooling and the AppX
/// layout regression identify the actual outer surfaces rather than infer them
/// from padded child controls.
/// </summary>
public sealed class WorkspaceSurface : ContentControl
{
    private Border? _composerFocusEdge;

    public WorkspaceSurface()
    {
        DefaultStyleKey = typeof(WorkspaceSurface);
        IsTabStop = false;
    }

    protected override void OnApplyTemplate()
    {
        base.OnApplyTemplate();
        _composerFocusEdge = GetTemplateChild("ComposerFocusEdge") as Border;
    }

    protected override void OnGotFocus(RoutedEventArgs e)
    {
        base.OnGotFocus(e);
        if (_composerFocusEdge is not null) _composerFocusEdge.Opacity = 0.22;
    }

    protected override void OnLostFocus(RoutedEventArgs e)
    {
        base.OnLostFocus(e);
        if (_composerFocusEdge is not null) _composerFocusEdge.Opacity = 0;
    }

    protected override AutomationPeer OnCreateAutomationPeer()
        => new WorkspaceSurfaceAutomationPeer(this);
}

internal sealed class WorkspaceSurfaceAutomationPeer(FrameworkElement owner)
    : FrameworkElementAutomationPeer(owner)
{
    protected override string GetClassNameCore() => nameof(WorkspaceSurfaceAutomationPeer);

    protected override AutomationControlType GetAutomationControlTypeCore()
        => AutomationControlType.Group;
}
