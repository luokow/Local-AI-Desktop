using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private WorkspaceKind? CurrentApiArea =>
        SelectedWorkspace == VideoModeItem && VideoModeItem != null ? WorkspaceKind.Video :
        SelectedWorkspace == HanhuaModeItem && HanhuaModeItem != null ? WorkspaceKind.Hanhua :
        SelectedWorkspace == ImageDockButton && ImageDockButton != null ? WorkspaceKind.Image : null;

    private string? CurrentApiScope(WorkspaceKind area) => area switch
    {
        WorkspaceKind.Image => _images?.Active.ApiScopeId,
        WorkspaceKind.Video => VideoPanel?.Sessions.Count > 0 ? VideoPanel.ActiveSession.ApiScopeId : null,
        WorkspaceKind.Hanhua => HanhuaPanel?.SelectedApiScope,
        _ => null,
    };

    private ChatApiStore ApiStore(WorkspaceKind area) => new(_shared.Paths!.LocalChatRoot, area);

    private string? ChoiceScope(WorkspaceKind area) => area == WorkspaceKind.Hanhua
        ? HanhuaPanel?.DraftApiScope : CurrentApiScope(area);

    private string? ApiBlocked(WorkspaceKind area, string? service = null, bool choosingExisting = false)
    {
        if (_disposed || _shared.ApplyingSettings || _shared.Paths == null) return Pick("请稍后重试。","Try again shortly.");
        if (area == WorkspaceKind.Video && VideoPanel != null && (service is not null
            ? VideoPanel.Sessions.Any(s => s.ApiPending?.Target.ServiceId == service)
            : CurrentApiArea == area && VideoPanel.ActiveSession.ApiPending != null))
            return Pick("有视频任务待查询。请在原稿查询或结束跟踪后再修改这项服务。",
                "A video is awaiting lookup. Check it or end tracking before changing its service.");
        bool busy = area switch
        {
            WorkspaceKind.Image => _runningImage != null || _reviewingImage,
            WorkspaceKind.Video => VideoPanel?.HasPendingWork == true || VideoPanel?.IsGenerating == true,
            WorkspaceKind.Hanhua when choosingExisting => HanhuaPanel?.CanChooseDraftConnection != true,
            WorkspaceKind.Hanhua => HanhuaPanel?.IsBusy == true || HanhuaPanel?.HasQueuedWork == true,
            _ => true,
        };
        return busy ? Pick("此模块有任务在运行或排队，结束后可更改连接。", "Wait for running or queued tasks in this workspace.") : null;
    }

    private readonly Dictionary<WorkspaceKind, (string Id, string Label)> _workspaceApiLabels = new();

    private string WorkspaceApiLabel(WorkspaceKind area, string scope)
    {
        if (_workspaceApiLabels.TryGetValue(area, out var saved) && saved.Id == scope) return saved.Label;
        try
        {
            var all = ApiStore(area).LoadAll();
            if (all.FirstOrDefault(p => p.ScopeId == scope) is { } selected)
            {
                var label = $"API  {ApiNumber(all,selected)}. {ApiLabel(selected)}";
                _workspaceApiLabels[area] = (scope, label);
                return label;
            }
        }
        catch (Exception error) when (error is IOException or InvalidOperationException) { }
        return Pick("API  请重新选择", "API  Select connection");
    }

    private static int ApiNumber(IEnumerable<ChatApiProfile> all, ChatApiProfile selected) =>
        1 + all.Select(p => p.ServiceId).Distinct().TakeWhile(id => id != selected.ServiceId).Count();

    private void SelectWorkspaceApi(WorkspaceKind area, string owner, ChatApiProfile? profile)
    {
        if (area != CurrentApiArea || owner != MenuSessionId) throw new InvalidOperationException(
            Pick("稿件已切换，请重新选择。", "The draft changed. Select the connection again."));
        if (ApiBlocked(area, choosingExisting: true) is { } reason) throw new InvalidOperationException(reason);
        if (profile != null) _ = ApiStore(area).Open(profile);
        var scope = profile?.ScopeId;
        switch (area)
        {
            case WorkspaceKind.Image:
                var task = _images!.Active;
                CaptureImageDraft(task);
                var old = (task.ApiScopeId, task.DraftSettings, task.LocalSettings, task.DraftCount, task.InactiveParameters);
                task.SelectTarget(scope);
                if (!SaveImages(true))
                {
                    (task.ApiScopeId, task.DraftSettings, task.LocalSettings, task.DraftCount, task.InactiveParameters) = old;
                    throw new IOException(Pick("未能保存生图选择。","Could not save the image selection."));
                }
                break;
            case WorkspaceKind.Video: VideoPanel.SetApiScope(scope); break;
            case WorkspaceKind.Hanhua: HanhuaPanel.SetApiScope(scope); break;
        }
        RefreshWorkspaceApi(area);
    }

    private void RefreshWorkspaceApi(WorkspaceKind area)
    {
        if (CurrentApiArea != area || _disposed) return;
        if (area == WorkspaceKind.Image)
        {
            if (ShowingImages) UpdateImageAction();
            if (SettingsPanel.ShowingImageSettings) RefreshImageSettings();
            return;
        }
        ShowWorkspaceModel();
        RefreshModelSignal();
    }

    private bool AppendWorkspaceApiChoices(MenuFlyout menu)
    {
        if (CurrentApiArea is not { } area || _shared.Paths is null || MenuSessionId is not string owner) return false;
        _workspaceApiLabels.Remove(area);
        var scope = ChoiceScope(area);
        IReadOnlyList<ChatApiProfile> all;
        try { all = ApiStore(area).LoadAll(); }
        catch (Exception error) when (error is InvalidOperationException or IOException)
        {
            all = [];
            AddQuickModelNotice(menu,error.Message,"QuickWorkspaceApi_Error");
        }
        void Choice(string id, string title, ChatApiProfile? profile)
        {
            bool selected = profile != null && scope == profile.ScopeId;
            var blocked = ApiBlocked(area, choosingExisting: true);
            var entry = new MenuFlyoutItem { Text = title, IsEnabled = !selected && blocked == null, MaxWidth = 420 };
            AutomationProperties.SetAutomationId(entry, "QuickWorkspaceApi_" + id);
            if (selected) entry.Icon = new FontIcon { Glyph = "\uE73E" };
            AutomationProperties.SetName(entry, selected ? Pick("当前连接 ", "Current connection ") + title : title);
            var hint = blocked ?? (profile is null ? title : title + "\n" + profile.Endpoint.AbsoluteUri);
            AutomationProperties.SetHelpText(entry, hint);
            ToolTipService.SetToolTip(entry, hint);
            entry.Click += (_, _) =>
            {
                if (_disposed || CurrentApiArea != area || owner != MenuSessionId || scope != ChoiceScope(area)) return;
                try { SelectWorkspaceApi(area, owner, profile); }
                catch (Exception error) { ShowQuickModelError(error.Message); }
            };
            menu.Items.Add(entry);
        }
        for (var i = 0; i < all.Count; i++)
            Choice(i.ToString(), $"API  {ApiNumber(all,all[i])}. {ApiLabel(all[i])}", all[i]);
        if (scope != null) Choice("Local", Pick("此稿切回本机","Use local for this draft"),null);
        var manage = new MenuFlyoutItem { Text = area == WorkspaceKind.Video && VideoPanel?.ActiveSession.ApiPending != null
            ? Pick("查看跟踪信息…","View tracked task…") : Pick("管理 API 连接…","Manage API connections…") };
        AutomationProperties.SetAutomationId(manage, "QuickWorkspaceApi_Settings");
        manage.Click += (_, _) => DispatcherQueue.TryEnqueue(() =>
        {
            if (!_disposed && CurrentApiArea == area && owner == MenuSessionId) OpenWorkspaceApi(area);
        });
        menu.Items.Add(manage);
        AppendApiUsage(menu, area, owner);
        if (scope != null) return true;
        if (area == WorkspaceKind.Image)
        {
            var settings = new MenuFlyoutItem { Text = Pick("生图设置", "Image settings"), Icon = new FontIcon { Glyph = "\uE713" } };
            AutomationProperties.SetAutomationId(settings, "QuickModel_Settings");
            settings.Click += ComposerModel_Click;
            menu.Items.Add(settings);
            return true;
        }
        menu.Items.Add(new MenuFlyoutSeparator());
        return false;
    }
}
