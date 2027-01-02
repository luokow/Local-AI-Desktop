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

    // Resolve names only when a divergence needs explaining. A running queue
    // locks catalog changes, so status refreshes need no repeated file reads.
    private readonly Dictionary<string,string> _queueConnectionNames = new();

    private string FormLabel(string heading, HanhuaKind kind, HanhuaEngine engine, string sourcePath,
        string? glossary, string? scope)
    {
        var provider = EngineLabel(engine);
        if (engine == HanhuaEngine.Aliyun && scope is not null)
        {
            if (!_queueConnectionNames.TryGetValue(scope, out var name))
            {
                try
                {
                    var profile = _apiCatalog?.Require(scope);
                    name = profile == null ? null : $"{profile.ServiceName}  {profile.Model}";
                }
                catch (Exception error) when (error is IOException or InvalidOperationException) { name = null; }
                _queueConnectionNames[scope] = name ??= UiLanguage.Pick("连接不可用", "Connection unavailable");
            }
            provider += " " + name;
        }
        return $"{heading}　{KindLabel(kind)} / {provider} / {HanhuaSession.TitleFor(sourcePath)} / {GlossaryLabel(glossary)}";
    }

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
        if (!HasQueuedWork) _queueConnectionNames.Clear();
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
            Microsoft.UI.Xaml.Controls.ToolTipService.SetToolTip(HanhuaStatusBox,
                DisplayedJob() is { Kind: HanhuaKind.Image, HistoryOnly: true } ? HanhuaStatusBox.Text : null);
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
                (HanhuaEngine.Aliyun, HanhuaEngine.Aliyun) when queued.ApiScopeId != _sessions.Active.ApiScopeId =>
                    UiLanguage.Pick("仍按已提交的连接发送。要更换连接，请点“更新队列”并重新确认。",
                        "The submitted connection is still in use. Update the queue and confirm to switch."),
                _ => UiLanguage.Pick("更新队列才会替换原任务，否则另存为草稿。",
                        "Update the queue to replace the task, or keep these edits as a draft.")
            };
            details = FormLabel(UiLanguage.Pick("已提交", "Submitted"), queued.Kind, queued.Engine, queued.SourcePath, queued.Glossary, queued.ApiScopeId)
                + "\n" + FormLabel(UiLanguage.Pick("草稿", "Draft"), _sessions.Active.Kind, _sessions.Active.Engine,
                    _sessions.Active.SourcePath, _sessions.Active.Glossary, _sessions.Active.ApiScopeId)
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
