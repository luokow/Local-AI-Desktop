using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.Windows.Storage.Pickers;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class WorkspaceRecoveryView : UserControl
{
    private readonly SavedWorkspaceLocation _missing;
    internal string PreviousPath => _missing.RecordedPath;
    public event EventHandler? RetryRequested;

    internal WorkspaceRecoveryView(SavedWorkspaceLocation missing)
    {
        InitializeComponent();
        _missing = missing;
        ShowChoices();
        Loaded += (_, _) => PickButton.Focus(FocusState.Programmatic);
    }

    private void ShowChoices()
    {
        Description.Text = UiLanguage.Pick(
            $"上次使用的位置是 {_missing.RecordedPath}。移动过文件夹可选择新位置，外接盘重新连接后可重试。",
            $"Your last workspace was at {_missing.RecordedPath}. Choose its new location, or reconnect the drive and retry.");
        Choices.Visibility = Visibility.Visible;
        Confirmation.Visibility = Visibility.Collapsed;
        Feedback.Text = "";
    }

    private async void Pick_Click(object sender, RoutedEventArgs args)
    {
        try
        {
            var folder = await new FolderPicker(XamlRoot.ContentIslandEnvironment.AppWindowId).PickSingleFolderAsync();
            if (folder is null) return;
            if (_missing.TryRelocate(folder.Path))
                RetryRequested?.Invoke(this, EventArgs.Empty);
            else
                Feedback.Text = UiLanguage.Pick("所选位置没有可识别的工作区。请选择搬迁后的项目目录或其中的 local-chat 文件夹。",
                    "No workspace was found there. Choose the moved project folder or its local-chat folder.");
        }
        catch (Exception error)
        {
            ShowError(error);
        }
    }

    private void Retry_Click(object sender, RoutedEventArgs args) => RetryRequested?.Invoke(this, EventArgs.Empty);

    internal void NotifyAlreadyOpen() => Feedback.Text = UiLanguage.Pick(
        "此工作区已在另一窗口打开。请在那里继续，或选择其他目录。",
        "This workspace is open in another window. Continue there or choose a different folder.");

    internal void NotifyStillUnavailable() => Feedback.Text = UiLanguage.Pick(
        "仍然无法打开原位置。请检查磁盘是否连接，或选择搬迁后的文件夹。",
        "The original location is still unavailable. Check the drive connection or choose the moved folder.");

    private void Local_Click(object sender, RoutedEventArgs args)
    {
        Description.Text = UiLanguage.Pick(
            $"今后将打开 {_missing.InstalledWorkspace} 中的数据。原工作区的文件留在原位置，若要找回其中的对话，请取消并重新定位。",
            $"Local AI will open data at {_missing.InstalledWorkspace} on this and future launches. Files in the previous workspace stay where they are. To recover those chats, cancel and locate that workspace.");
        Feedback.Text = "";
        Choices.Visibility = Visibility.Collapsed;
        Confirmation.Visibility = Visibility.Visible;
        ConfirmButton.Focus(FocusState.Programmatic);
    }

    private void Confirm_Click(object sender, RoutedEventArgs args)
    {
        try
        {
            _missing.SwitchToInstalledWorkspace();
            RetryRequested?.Invoke(this, EventArgs.Empty);
        }
        catch (Exception error)
        {
            ShowError(error);
        }
    }

    private void Cancel_Click(object sender, RoutedEventArgs args)
    {
        ShowChoices();
        PickButton.Focus(FocusState.Programmatic);
    }

    private void ShowError(Exception error) => Feedback.Text =
        UiLanguage.Pick($"无法切换工作区。请重试原位置或重新选择文件夹。{error.Message}",
            $"Could not switch workspaces. Retry the original location or pick the folder again. {error.Message}");
}
