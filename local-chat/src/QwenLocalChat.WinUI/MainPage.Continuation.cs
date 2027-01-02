using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private bool _continuingWorkspace;

    private static string ContinuationLabel(WorkspaceKind area) => area switch
    {
        WorkspaceKind.Video => UiLanguage.Pick("另起视频稿", "New shot draft"),
        WorkspaceKind.Hanhua => UiLanguage.Pick("另起译稿", "New translation"),
        _ => UiLanguage.Pick("复制后续聊", "Branch chat"),
    };

    private static string ContinuationHelp(WorkspaceKind area) => area switch
    {
        WorkspaceKind.Chat => UiLanguage.Pick("把原对话复制到新会话继续聊。保留原记录，不自动发送。",
            "Branch into a new chat. The original stays intact. Nothing is sent."),
        WorkspaceKind.Video => UiLanguage.Pick("沿用上一稿，另开视频草稿。有可用成片时从片尾接拍，不自动生成。",
            "Create a separate video draft. Continue from the last frame when available. Nothing is submitted."),
        _ => UiLanguage.Pick("沿用原来的素材和术语，另开译稿。保留原任务，不自动翻译。",
            "Reuse the source and glossary in a new draft. The original stays intact. Nothing is submitted.")
    };

    private bool CanContinue(RailHistoryItem item) => item.Workspace switch
    {
        WorkspaceKind.Chat => _sessions.Find(item.SessionId) is not null && !ChatHasPendingTurn(item.SessionId),
        WorkspaceKind.Video => VideoPanel.CanContinueDraft(item.SessionId),
        WorkspaceKind.Hanhua => HanhuaPanel.CanContinueDraft(item.SessionId),
        _ => false,
    };

    private RailHistoryItem? LandingSource()
    {
        if (_reading.Workspaces.RecentCount == 0) return null;
        var item = ResumeRecentChat.Tag switch
        {
            ConversationSession chat when SelectedWorkspace == ChatModeItem =>
                new RailHistoryItem(WorkspaceKind.Chat, chat.Id, DisplayConversationTitle(chat), "\uE8BD", false,
                    chat.UpdatedAt, ChatSearchSummary(chat), ToolTipService.GetToolTip(ResumeRecentChat) as string),
            RailHistoryItem row => row,
            _ => null,
        };
        return item is not null && WorkspaceIdentity.Key(item.Workspace) == CurrentWorkspaceKey &&
            item.SessionId != MenuSessionId && CanContinue(item) ? item : null;
    }

    private void UpdateContinuationShortcut(bool visible, double width, double scale)
    {
        var source = visible ? LandingSource() : null;
        var button = WorkspaceContinueShortcut;
        button.Tag = source;
        button.Visibility = source is null ? Visibility.Collapsed : Visibility.Visible;
        button.IsEnabled = !_continuingWorkspace;
        if (source is null)
        {
            WorkspaceContinueSource.Text = "";
            ToolTipService.SetToolTip(button, null);
            AutomationProperties.SetName(button, "");
            return;
        }
        string title = ContinuationLabel(source.Workspace);
        WorkspaceContinueLabel.Text = title;
        var duplicate = _recentItems.Any(x => x.SessionId != source.SessionId && x.Title == source.Title);
        var cue = source.Detail ?? source.Summary ?? source.Title;
        if (source.Workspace == WorkspaceKind.Chat && source.Detail?.StartsWith(source.Title + "  ", StringComparison.Ordinal) == true)
            cue = source.Detail[(source.Title.Length + 2)..];
        WorkspaceContinueSource.Text = duplicate && !string.IsNullOrWhiteSpace(cue) ? cue : source.Title;
        WorkspaceContinueSource.Visibility = width >= (UiLanguage.IsEnglish ? 560 : 445) + scale * 4
            ? Visibility.Visible : Visibility.Collapsed;
        string label = title + "  " + source.Title;
        if (!string.IsNullOrWhiteSpace(cue) && !source.Title.Contains(cue))
            label += "  " + ConversationSession.ShortTitle(cue, 54);
        AutomationProperties.SetName(button, label);
        AutomationProperties.SetHelpText(button, ContinuationHelp(source.Workspace));
        ToolTipService.SetToolTip(button, HistoryToolTip(source, label) + "\n" + ContinuationHelp(source.Workspace));
    }

    private MenuFlyoutItem ContinuationCommand(RailHistoryItem source, string text, string id)
    {
        var entry = new MenuFlyoutItem { Text = text, MaxWidth = 360 };
        AutomationProperties.SetAutomationId(entry, id);
        ToolTipService.SetToolTip(entry, HistoryToolTip(source, text) + "\n" + ContinuationHelp(source.Workspace));
        AutomationProperties.SetHelpText(entry, ContinuationHelp(source.Workspace));
        entry.Click += (_, _) =>
        {
            var owner = MenuSessionId;
            DispatcherQueue.TryEnqueue(() =>
            {
                if (!_disposed && MenuSessionId == owner) ContinueWorkspace(source);
            });
        };
        return entry;
    }

    private bool FillContinuationMenu(MenuFlyoutSubItem group, bool home)
    {
        group.Items.Clear();
        if (home && _reading.Workspaces.RecentCount > 0)
        {
            foreach (var source in _recentItems.Where(x => !x.IsActive && CanContinue(x)))
            {
                var title = source.Title;
                if (source.Detail is { Length: > 0 } detail) title += "  " + detail;
                group.Text = ContinuationLabel(source.Workspace) + "…";
                group.Items.Add(ContinuationCommand(source, title, $"ContinueFrom_{source.Workspace}_{source.SessionId}"));
            }
        }
        group.Visibility = group.Items.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
        return group.Items.Count > 0;
    }

    private void WorkspaceContinue_Click(object sender, RoutedEventArgs args)
    {
        if (WorkspaceContinueShortcut.Tag is RailHistoryItem selected && LandingSource() is { } current
            && selected.Workspace == current.Workspace && selected.SessionId == current.SessionId)
            ContinueWorkspace(selected);
    }

    private async void ContinueWorkspace(RailHistoryItem source)
    {
        if (_disposed || _continuingWorkspace || CurrentWorkspaceKey != WorkspaceIdentity.Key(source.Workspace)) return;
        string? owner = MenuSessionId;
        bool Current() => !_disposed && owner == MenuSessionId && CurrentWorkspaceKey == WorkspaceIdentity.Key(source.Workspace);
        _continuingWorkspace = true;
        WorkspaceContinueShortcut.IsEnabled = false;
        try
        {
            if (!CanContinue(source)) throw new InvalidOperationException();
            switch (source.Workspace)
            {
                case WorkspaceKind.Chat:
                    var session = _sessions.CreateContinuation(source.SessionId,
                        UiLanguage.Pick("续聊  ", "Branch  ") + source.Title, CaptureIntoSession,
                        () => (_shared.SessionStore ?? throw new InvalidOperationException()).Save(_sessions));
                    SetNotice("", MutedText);
                    ApplySessionToUi(session);
                    RefreshSessionPicker();
                    RefreshComposerBusyState();
                    InputBox.Focus(FocusState.Keyboard);
                    break;
                case WorkspaceKind.Video:
                    await VideoPanel.ContinueDraftAsync(source.SessionId, Current);
                    break;
                case WorkspaceKind.Hanhua:
                    HanhuaPanel.ContinueDraft(source.SessionId);
                    break;
            }
        }
        catch (Exception error)
        {
            if (!Current()) return;
            var message = error is InvalidDataException or FileNotFoundException && source.Workspace == WorkspaceKind.Video
                ? UiLanguage.Pick("无法读取原片或文件已变。请打开原稿核对成片。", "Open the original to check the missing, changed or unreadable clip.")
                : error is IOException or UnauthorizedAccessException
                ? UiLanguage.Pick("无法读写草稿。请检查文件占用、保存位置和权限，再核对最近记录。",
                    "Could not read or save the draft. Check file locks, location and permissions, then review recent work.")
                : UiLanguage.Pick("未能另开草稿。请先核对原稿、正在使用的窗口和保存位置。", "Could not create a draft. Check the source, other windows and save location.");
            if (StudioHomeSessionId is string home) ShowLandingWarning(home, message);
            else SetNotice(message, WarningText);
        }
        finally
        {
            _continuingWorkspace = false;
            if (!_disposed) UpdateChatLandingLayout();
        }
    }
}
