using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;
using Microsoft.UI.Xaml.Input;
using Windows.System;

namespace QwenLocalChat_WinUI;

public sealed partial class WorkspaceResizeBar : UserControl
{
    private const double Step = 24;
    public event Action<double>? ResizeBy;
    public event Action? RestoreAutomatic;

    public WorkspaceResizeBar()
    {
        InitializeComponent();
        Loaded += (_, _) =>
        {
            var id = AutomationProperties.GetAutomationId(this);
            var name = AutomationProperties.GetName(this);
            var prefix = id.EndsWith("Bar", StringComparison.Ordinal) ? id[..^3] : id;
            AutomationProperties.SetAutomationId(GripHandle, prefix + "Handle");
            AutomationProperties.SetName(GripHandle, name);
            AutomationProperties.SetHelpText(GripHandle, UiLanguage.Pick(
                "上下键调整三页卡片高度，Home 让三页恢复自动布局",
                "Use Up and Down to resize the three workspace cards; Home restores automatic layout."));
            AutomationProperties.SetAutomationId(ResetButton, prefix + "Reset");
        };
    }

    internal void ShowReset(bool show)
        => ResetButton.Visibility = show ? Visibility.Visible : Visibility.Collapsed;

    private void Handle_DragDelta(object sender, DragDeltaEventArgs args) => ResizeBy?.Invoke(-args.VerticalChange);

    private void Handle_KeyDown(object sender, KeyRoutedEventArgs args)
    {
        switch (args.Key)
        {
            case VirtualKey.Up: ResizeBy?.Invoke(Step); break;
            case VirtualKey.Down: ResizeBy?.Invoke(-Step); break;
            case VirtualKey.Home: RestoreAutomatic?.Invoke(); break;
            default: return;
        }
        args.Handled = true;
    }

    private void Restore_Click(object sender, RoutedEventArgs args) => RestoreAutomatic?.Invoke();
}
