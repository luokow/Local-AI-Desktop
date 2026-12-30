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

    private static string KindLabel(HanhuaKind kind) => kind == HanhuaKind.Game
        ? UiLanguage.Pick("游戏", "Game") : UiLanguage.Pick("图片", "Images");

    private static string GlossaryLabel(string? glossary)
    {
        var entries = (glossary ?? "").Split('\n', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        var count = entries.Length;
        if (count == 0) return UiLanguage.Pick("术语 0 项", "0 glossary entries");
        var preview = string.Join("；", entries.Take(2));
        if (preview.Length > 36) preview = preview[..(char.IsHighSurrogate(preview[35]) ? 35 : 36)] + "…";
        else if (count > 2) preview += UiLanguage.Pick("；…", "; …");
        return UiLanguage.Pick($"术语 {count} 项：{preview}", $"{count} glossary entr{(count == 1 ? "y" : "ies")}: {preview}");
    }

    private static string FormLabel(string heading, HanhuaKind kind, HanhuaEngine engine, string sourcePath, string? glossary)
        => $"{heading}　{KindLabel(kind)} / {EngineLabel(engine)} / {HanhuaSession.TitleFor(sourcePath)} / {GlossaryLabel(glossary)}";

    private string QueueSummary(HanhuaQueuedStart queued, int position)
    {
        var kind = queued.CatchUp ? UiLanguage.Pick("补翻译", "Catch up") : KindLabel(queued.Kind);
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
        // The normal two-line activity summary would hide the draft and the cloud handoff.
        HanhuaStatusDetails.MaxLines = edited ? 0 : 2;
        Microsoft.UI.Xaml.Controls.ToolTipService.SetToolTip(HanhuaStatusDetails, edited
            ? UiLanguage.Pick($"已提交　{queued!.SourcePath}\n草稿　{_sessions.Active.SourcePath}",
                $"Submitted  {queued!.SourcePath}\nDraft  {_sessions.Active.SourcePath}") : null);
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
            var handoff = (queued.Engine, _sessions.Active.Engine) switch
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
            details = FormLabel(UiLanguage.Pick("已提交", "Submitted"), queued.Kind, queued.Engine, queued.SourcePath, queued.Glossary)
                + "\n" + FormLabel(UiLanguage.Pick("草稿", "Draft"), _sessions.Active.Kind, _sessions.Active.Engine,
                    _sessions.Active.SourcePath, _sessions.Active.Glossary)
                + "\n" + handoff;
        }
        HanhuaStatusDetails.Text = details;
        HanhuaStatusDetails.Visibility = edited ? Visibility.Visible : Visibility.Collapsed;
        AutomationProperties.SetName(HanhuaStatusBox, HanhuaStatusBox.Text + " " + queued.SourcePath + " " + details + (edited ? " " + _sessions.Active.SourcePath : ""));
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
