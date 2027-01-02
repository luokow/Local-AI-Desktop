using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private sealed record HistoryTarget(WorkspaceKind Area, string Id, string Title, string Summary,
        DateTimeOffset Time, bool? Deleted = null)
    {
        public string Status => Deleted switch
        {
            true => UiLanguage.Pick("回收站", "Trash"),
            false => UiLanguage.Pick("已归档", "Archived"),
            _ => UiLanguage.Pick("当前", "Current")
        };
    }

    private IEnumerable<HistoryTarget> HistoryTargets()
    {
        IEnumerable<HistoryTarget> Rows<T>(WorkspaceKind area, T current, IEnumerable<HistoryEntry<T>> entries,
            Func<T,string> key, Func<T,string> title, Func<T,string?> preview, Func<T,DateTimeOffset> date)
        {
            HistoryTarget Describe(T item, DateTimeOffset time, bool? deleted = null) =>
                new(area, key(item), title(item), ConversationSession.ShortTitle(preview(item) ?? "", 60), time, deleted);
            if (current is not ConversationSession { IsTemporary: true }) yield return Describe(current, date(current));
            foreach (var row in entries.OrderByDescending(e => e.MovedAt))
                yield return Describe(row.Session,row.MovedAt,row.Deleted);
        }

        return CurrentWorkspaceKey switch
        {
            "chat" => Rows(WorkspaceKind.Chat,_sessions.Active,_sessions.Shelved,
                s => s.Id,DisplayConversationTitle,ChatSearchSummary,s => s.UpdatedAt),
            "video" => Rows(WorkspaceKind.Video,VideoPanel.ActiveSession,VideoPanel.Shelved,
                s => s.Id,DisplayVideoTitle,WorkspaceHistoryPolicy.VideoRecoveryContent,s => s.UpdatedAt),
            "hanhua" => Rows(WorkspaceKind.Hanhua,HanhuaPanel.ActiveSession,HanhuaPanel.Shelved,
                s => s.Id,DisplayHanhuaTitle,s => s.SourcePath,s => s.UpdatedAt),
            "image" when _images != null => Rows(WorkspaceKind.Image,_images.Active,_images.Shelved,
                s => s.Id,DisplayImageTitle,s => s.Draft.Length > 0 ? s.Draft : s.Prompt,s => s.UpdatedAt),
            _ => []
        };
    }

    private async void ShowHistoryManager(object? sender, EventArgs args)
    {
        if (_restoreSessions is { IsCompleted: false }) await _restoreSessions;
        if (_disposed || !ActivityDrawer.IsOpen || _workspaceRecovery != null) return;
        var workspace = CurrentWorkspaceKey;
        var active = MenuSessionId;
        var rows = HistoryTargets().ToArray();
        var body = new StackPanel { Spacing = 12 };
        var dialog = Identify(ChatDialog(UiLanguage.Pick("归档与找回", "Archive and restore"), body, ""), "HistoryManagerDialog");
        dialog.CloseButtonText = UiLanguage.Pick("关闭", "Close");
        body.Children.Add(ChatNote(UiLanguage.Pick(
            "归档或删除后，记录从最近列表和搜索中移出。这里可按编号找回本页记录。文件仍占用原来的空间，恢复不会重新提交任务。",
            "Archived and deleted items leave search and recents. Restore them here by ID in the current workspace. Files stay on disk. Restoring does not resubmit jobs.")));
        if (rows.Length == 0)
        {
            body.Children.Add(ChatNote(UiLanguage.Pick("暂无可管理的记录。临时对话不进入历史。", "No eligible records. Temporary chats stay out of history.")));
            await dialog.ShowAsync();
            return;
        }
        var choices = ChatChoice(UiLanguage.Pick("当前记录和已移出的记录", "Current and removed items"), "HistoryManagerSelection",
            rows.Select(r => (r.Id, r.Status + "  " + r.Title + "  " + r.Id)),rows[0].Id);
        var detail = Identify(ChatNote(""),"HistoryManagerDetail");
        var usage = Identify(ChatNote(""),"HistoryStorageReport");
        detail.TextWrapping = usage.TextWrapping = TextWrapping.Wrap;
        var space = MaterialAction(UiLanguage.Pick("查看文件与占用", "Files and storage"),"HistoryStorage");
        body.Children.Add(choices);
        body.Children.Add(detail);
        body.Children.Add(space);
        body.Children.Add(usage);
        bool IsCurrent() => !_disposed && workspace == CurrentWorkspaceKey && active == MenuSessionId;
        HistoryTarget? Selected() => rows.FirstOrDefault(x => x.Id == ChoiceKey(choices));
        void ShowChoice()
        {
            if (Selected() is not { } item) { dialog.IsPrimaryButtonEnabled = false; return; }
            detail.Text = $"{item.Title}\n{item.Status}  {item.Time.LocalDateTime:g}  {item.Id}\n{item.Summary}";
            usage.Text = "";
            dialog.PrimaryButtonText = item.Deleted == null ? UiLanguage.Pick("归档当前记录", "Archive current")
                : UiLanguage.Pick("找回并打开", "Restore and open");
            dialog.IsPrimaryButtonEnabled = true;
        }
        ShowChoice();
        choices.SelectionChanged += (_,_) => ShowChoice();
        space.Click += async (_,_) =>
        {
            if (!IsCurrent() || Selected() is not { } item) return;
            space.IsEnabled = false;
            try
            {
                var references = HistoryLocations().ToArray();
                var report = await Task.Run(() => HistoryFootprint.Measure(item.Area,item.Id,references));
                if (IsCurrent() && Selected() == item) usage.Text = DescribeFootprint(report);
            }
            catch (Exception)
            {
                if (IsCurrent() && Selected() == item)
                    usage.Text = UiLanguage.Pick("无法核对文件，未改动记录。", "Could not inspect files. History is unchanged.");
            }
            finally { if (!_disposed) space.IsEnabled = true; }
        };
        if (await dialog.ShowAsync() != ContentDialogResult.Primary || !IsCurrent() || Selected() is not { } selected) return;
        var restore = selected.Deleted != null;
        var id = selected.Id;
        if (restore && !HistoryTargets().Any(s => s.Id == id && s.Deleted == selected.Deleted && s.Time == selected.Time)) return;
        var ok = selected.Area switch
        {
            WorkspaceKind.Chat => restore ? _sessions.RestoreShelved(id,PersistSessions) : MoveActiveChat(id,deleted:false),
            WorkspaceKind.Video => await VideoPanel.ChangeHistoryAsync(id,restore),
            WorkspaceKind.Hanhua => HanhuaPanel.ChangeHistory(id,restore),
            WorkspaceKind.Image when _images != null => restore
                ? _images.RestoreShelved(id, () => SaveImages(allowUnopened:true)) : MoveActiveImage(id,deleted:false),
            _ => false
        };
        if (_disposed) return;
        if (!ok)
        {
            var warning = new StackPanel { Children = { ChatNote(UiLanguage.Pick(
                "未更改记录。请先结束当前任务、处理待取回的结果，并检查保存权限。", "History unchanged. Finish or cancel pending work, check outstanding results and verify write access.")) } };
            var result = ChatDialog(UiLanguage.Pick("无法更改历史", "Could not change history"), warning, "");
            result.CloseButtonText = UiLanguage.Pick("关闭", "Close");
            await result.ShowAsync();
            return;
        }
        CloseActivityDrawer();
        if (workspace != CurrentWorkspaceKey) return;
        if (restore)
        {
            if (selected.Area == WorkspaceKind.Chat) RefreshSessionPicker();
            if (active == MenuSessionId) OpenHistoryItem(new(selected.Area,id,selected.Title,"",false));
        }
        RefreshRailHistory();
    }
}
