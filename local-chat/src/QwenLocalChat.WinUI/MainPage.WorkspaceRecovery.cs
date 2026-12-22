using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private WorkspaceRecoveryView? _workspaceRecovery;

    private void ShowWorkspaceRecovery(SavedWorkspaceLocation missing)
    {
        var grid = (Grid)Content;
        if (_workspaceRecovery?.PreviousPath == missing.RecordedPath)
        {
            _workspaceRecovery.NotifyStillUnavailable();
            return;
        }
        if (_workspaceRecovery is not null)
        {
            _workspaceRecovery.RetryRequested -= RetryWorkspace;
            grid.Children.Remove(_workspaceRecovery);
        }
        WorkspaceLayoutHost.Visibility = Visibility.Collapsed;
        WorkspaceRail.Visibility = Visibility.Collapsed;
        DockHistoryHost.Visibility = Visibility.Collapsed;
        _workspaceRecovery = new WorkspaceRecoveryView(missing);
        _workspaceRecovery.RetryRequested += RetryWorkspace;
        Grid.SetRowSpan(_workspaceRecovery, grid.RowDefinitions.Count);
        Grid.SetColumnSpan(_workspaceRecovery, grid.ColumnDefinitions.Count);
        grid.Children.Insert(grid.Children.IndexOf(ClosePromptOverlay), _workspaceRecovery);
    }

    private async void RetryWorkspace(object? sender, EventArgs args)
    {
        if (_disposed || !ReferenceEquals(sender, _workspaceRecovery)) return;
        if (!Program.ClaimRecoveredWorkspace())
        {
            _workspaceRecovery?.NotifyAlreadyOpen();
            return;
        }
        _initialized = false;
        await InitializeWorkspaceAsync();
    }

    private void CloseWorkspaceRecovery(AppPaths paths)
    {
        _workspaceRecovery!.RetryRequested -= RetryWorkspace;
        ((Grid)Content).Children.Remove(_workspaceRecovery);
        _workspaceRecovery = null;
        WorkspaceLayoutHost.Visibility = Visibility.Visible;
        WorkspaceRail.Visibility = Visibility.Visible;
        UpdateRailLayout();
        if (App.Window is MainWindow window) window.AttachRecoveredPlacementStore(paths);
    }
}
