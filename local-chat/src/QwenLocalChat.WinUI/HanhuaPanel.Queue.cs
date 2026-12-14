using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class HanhuaPanel
{
    private bool _shuttingDown;

    private HanhuaQueuedStart? WaitingSubmission => _sessions.Sessions.Count == 0 ? null
        : _queue.Items.FirstOrDefault(q => q.SessionId == _sessions.Active.Id);

    private static string EngineLabel(HanhuaEngine engine) => engine == HanhuaEngine.Aliyun
        ? UiLanguage.Pick("云端", "Cloud") : UiLanguage.Pick("本机", "Local");

    private string QueueSummary(HanhuaQueuedStart queued, int position)
    {
        var kind = queued.CatchUp ? UiLanguage.Pick("补翻译", "Catch up")
            : queued.Kind == HanhuaKind.Game ? UiLanguage.Pick("游戏", "Game") : UiLanguage.Pick("图片", "Images");
        var title = HanhuaSession.TitleFor(queued.SourcePath);
        var ahead = position > 1
            ? UiLanguage.Pick($"排队中，前方 {position - 1} 项", $"Queued, {position - 1} ahead")
            : UiLanguage.Pick("排队中", "Queued");
        return $"{ahead}  {kind} / {EngineLabel(queued.Engine)}  {title}";
    }

    private void RefreshQueueNotice(bool updateStatus = true)
    {
        if (RestoreQueuedButton is null || _suppressEngine) return;
        var queued = WaitingSubmission;
        var edited = queued is not null && queued.HasEdits(_sessions.Active);
        RestoreQueuedButton.Visibility = edited ? Visibility.Visible : Visibility.Collapsed;
        if (queued is null)
        {
            Microsoft.UI.Xaml.Controls.ToolTipService.SetToolTip(HanhuaStatusBox, null);
            return;
        }
        if (!updateStatus || ViewingRunning) return;
        HanhuaErrorDetailsButton.Visibility = Visibility.Collapsed;
        var title = QueueSummary(queued, _queue.Position(queued.SessionId) ?? 1);
        HanhuaStatusBox.Text = title;
        HanhuaStatusBox.Visibility = Visibility.Visible;
        var details = "";
        if (edited)
        {
            var label = UiLanguage.Pick("还原修改", "Revert edits");
            RestoreQueuedButton.Content = label;
            AutomationProperties.SetName(RestoreQueuedButton, UiLanguage.Pick("还原到已提交的排队内容", "Restore the submitted translation"));
            HanhuaStatusBox.Text = UiLanguage.Pick("修改未应用　", "Edits not applied  ") + title;
            details = (queued.Engine, _sessions.Active.Engine) switch
            {
                (HanhuaEngine.Aliyun, HanhuaEngine.LocalQwen) =>
                    UiLanguage.Pick("原任务仍会使用云端。要改用本机，请点“更新队列”或取消排队。",
                        "The queued task will still use the cloud. Update the queue to use local translation, or cancel the task."),
                (HanhuaEngine.LocalQwen, HanhuaEngine.Aliyun) =>
                    UiLanguage.Pick("更新队列后，待译文字将交给云端。未更新的修改会另存为草稿。",
                        "Updating the queue will send the text to the cloud. Unsubmitted edits stay in a draft."),
                _ => UiLanguage.Pick("更新队列才会替换原任务，否则另存为草稿。",
                        "Update the queue to replace the task, or keep these edits as a draft.")
            };
        }
        HanhuaStatusDetails.Text = details;
        HanhuaStatusDetails.Visibility = edited ? Visibility.Visible : Visibility.Collapsed;
        AutomationProperties.SetName(HanhuaStatusBox, HanhuaStatusBox.Text + " " + queued.SourcePath + " " + details);
        Microsoft.UI.Xaml.Controls.ToolTipService.SetToolTip(HanhuaStatusBox, queued.SourcePath);
    }

    private void RestoreQueued_Click(object sender, RoutedEventArgs args)
    {
        var queued = WaitingSubmission;
        if (queued is null || ViewingRunning) return;
        HideDuplicateConfirm();
        _sessions.Remember(queued.SubmittedForm(_sessions.Active));
        ApplyActiveSessionToForm();
        PersistSessions();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
    }
}
