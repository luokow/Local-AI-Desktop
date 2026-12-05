using Microsoft.UI;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private enum RailHistoryWorkspace { Chat, Video, Hanhua }

    private sealed record RailHistoryItem(
        RailHistoryWorkspace Workspace,
        string SessionId,
        string Title,
        string Glyph,
        bool IsActive);

    private bool CompactRail => ActualWidth < 760;

    private void UpdateRailLayout()
    {
        bool compact = CompactRail;
        var labels = compact ? Visibility.Collapsed : Visibility.Visible;
        RailColumn.Width = new GridLength(compact ? 60 : ActualWidth >= 1120 ? 220 : 188);
        RailLayout.Margin = compact ? new Thickness(8, WorkspaceLayoutMetrics.CaptionHeight, 8, 12) : new Thickness(15, WorkspaceLayoutMetrics.CaptionHeight, 15, 16);
        RailWordmark.Visibility = NewChatRailLabel.Visibility = RailGroupLabel.Visibility = labels;
        ChatRailLabel.Visibility = VideoRailLabel.Visibility = HanhuaRailLabel.Visibility = labels;
        ChatRailKey.Visibility = VideoRailKey.Visibility = HanhuaRailKey.Visibility = labels;
        foreach (ListViewItem item in ModeSelector.Items)
            if (item.Content is Grid row) row.ColumnSpacing = compact ? 0 : 12;
        SettingsRailLabel.Visibility = labels;
        if (SelectedWorkspace is null) RailGroupLabel.Visibility = Visibility.Collapsed;
        UpdateHistoryVisibility();
        WorkspaceCrumb.Visibility = ActualWidth >= 820 || ActualWidth is >= 485 and < 600
            ? Visibility.Visible : Visibility.Collapsed;
        double inset = ActualWidth >= 1120 ? 44 : ActualWidth >= 820 ? 30 : 18;
        WorkspaceLayoutHost.Margin = _reading.CompactDensity
            ? new Thickness(16, 34, 16, 16)
            : new Thickness(inset, 36, inset, 16);
    }

    private string? CurrentWorkspaceKey => SelectedWorkspace == ChatModeItem ? "chat"
        : SelectedWorkspace == VideoModeItem ? "video" : SelectedWorkspace == HanhuaModeItem ? "hanhua" : null;

    private void ApplyWorkspaceVisibility(string? preferred)
    {
        var workspaces = _reading.Workspaces;
        var target = workspaces.Resolve(preferred);
        ChatModeItem.Visibility = workspaces.ChatVisible ? Visibility.Visible : Visibility.Collapsed;
        VideoModeItem.Visibility = workspaces.VideoVisible ? Visibility.Visible : Visibility.Collapsed;
        HanhuaModeItem.Visibility = workspaces.HanhuaVisible ? Visibility.Visible : Visibility.Collapsed;
        ModeSelector.SelectedItem = target switch { "chat" => ChatModeItem, "video" => VideoModeItem,
            "hanhua" => HanhuaModeItem, _ => null };
        var show = target is null ? Visibility.Collapsed : Visibility.Visible;
        WorkspaceLayoutHost.Visibility = NewSessionButton.Visibility = ModeSelector.Visibility = show;
        RailGroupLabel.Visibility = !CompactRail && target is not null ? Visibility.Visible : Visibility.Collapsed;
        RefreshRailHistory();
    }

    private RailHistoryItem[] _recentItems = [];
    private RailHistoryItem? _currentHistoryItem;

    private void UpdateHistoryVisibility()
    {
        bool available = SelectedWorkspace is not null && (_recentItems.Length > 0 || _currentHistoryItem is not null);
        RailHistory.Visibility = !CompactRail && available ? Visibility.Visible : Visibility.Collapsed;
        CompactHistoryButton.Visibility = CompactRail && available ? Visibility.Visible : Visibility.Collapsed;
    }

    private void RefreshRailHistory()
    {
        var workspace = CurrentWorkspaceKey;
        var preferences = _reading.Workspaces;
        var eligible = SelectedWorkspace == VideoModeItem
            ? WorkspaceHistoryPolicy.MostRecent(VideoPanel.Sessions,
                WorkspaceHistoryPolicy.HasVideoWork, session => session.UpdatedAt, maximum: int.MaxValue)
                .Select(session => new RailHistoryItem(
                    RailHistoryWorkspace.Video, session.Id, WorkspaceHistoryPolicy.VideoTitle(session), "\uE714",
                    session.Id == VideoPanel.ActiveSession.Id))
                .ToArray()
            : SelectedWorkspace == HanhuaModeItem
                ? WorkspaceHistoryPolicy.MostRecent(HanhuaPanel.Sessions,
                    WorkspaceHistoryPolicy.HasHanhuaWork, session => session.UpdatedAt, maximum: int.MaxValue)
                    .Select(session => new RailHistoryItem(
                        RailHistoryWorkspace.Hanhua, session.Id, session.Title, "\uE8C1",
                        session.Id == HanhuaPanel.ActiveSession.Id))
                    .ToArray()
                : WorkspaceHistoryPolicy.MostRecent(_sessions.Sessions,
                    WorkspaceHistoryPolicy.HasConversationContent, session => session.UpdatedAt, maximum: int.MaxValue)
                    .Select(session => new RailHistoryItem(
                        RailHistoryWorkspace.Chat, session.Id, session.Title, "\uE8BD",
                        session.Id == _sessions.Active.Id))
                    .ToArray();

        RailHistoryTitle.Text = SelectedWorkspace == VideoModeItem ? "最近视频"
            : SelectedWorkspace == HanhuaModeItem ? "最近汉化" : "最近对话";
        _currentHistoryItem = workspace is null ? null : eligible.FirstOrDefault(item => item.IsActive);
        _recentItems = workspace is null ? [] : preferences.History(workspace, eligible, item => item.SessionId).ToArray();
        PinCurrentWorkspaceItem.IsEnabled = _currentHistoryItem is not null;
        string pinLabel = _currentHistoryItem is not null && preferences.IsPinned(workspace!, _currentHistoryItem.SessionId)
            ? "取消置顶当前项目" : "置顶当前项目";
        PinCurrentGlyph.Glyph = pinLabel.StartsWith("取消") ? "\uE77A" : "\uE718";
        ToolTipService.SetToolTip(PinCurrentWorkspaceItem, pinLabel);
        AutomationProperties.SetName(PinCurrentWorkspaceItem, pinLabel);
        RailHistoryEntries.Children.Clear();
        foreach (var item in _recentItems)
        {
            var row = new Grid { ColumnSpacing = 10 };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.Children.Add(new FontIcon { Glyph = preferences.IsPinned(workspace!, item.SessionId) ? "\uE718" : item.Glyph, FontSize = 12, Opacity = 0.65 });
            var title = new TextBlock { Text = item.Title, TextTrimming = TextTrimming.CharacterEllipsis };
            ReadingTypography.SetInterfaceSize(title, 13);
            Grid.SetColumn(title, 1);
            row.Children.Add(title);
            var button = new Button
            {
                Content = row, Tag = item,
                HorizontalAlignment = HorizontalAlignment.Stretch,
                HorizontalContentAlignment = HorizontalAlignment.Stretch,
                Padding = new Thickness(10, 8, 8, 8), BorderThickness = new Thickness(0),
                Foreground = (Brush)Application.Current.Resources["RailSecondaryTextBrush"],
                Background = (Brush)Application.Current.Resources[item.IsActive ? "RailSelectedBrush" : "TransparentBrush"]
            };
            var kind = item.Workspace switch
            {
                RailHistoryWorkspace.Video => "视频",
                RailHistoryWorkspace.Hanhua => "汉化任务",
                _ => "对话"
            };
            AutomationProperties.SetName(button, $"打开{kind} {item.Title}");
            AutomationProperties.SetAutomationId(button, $"RailHistory_{item.Workspace}_{item.SessionId}");
            ToolTipService.SetToolTip(button, item.Title);
            var context = new MenuFlyout();
            var toggle = new MenuFlyoutItem { Text = preferences.IsPinned(workspace!, item.SessionId) ? "取消置顶" : "置顶" };
            toggle.Click += (_, _) => ToggleHistoryPin(item);
            context.Items.Add(toggle);
            button.ContextFlyout = context;
            button.Click += RailHistoryEntry_Click;
            RailHistoryEntries.Children.Add(button);
        }
        UpdateHistoryVisibility();
    }

    private void PinCurrent_Click(object sender, RoutedEventArgs e)
    {
        if (_currentHistoryItem is { } item) ToggleHistoryPin(item);
    }

    private void ToggleHistoryPin(RailHistoryItem item)
    {
        var workspace = item.Workspace.ToString().ToLowerInvariant();
        ReadingLayoutChanged(_reading with { Workspaces = _reading.Workspaces.TogglePin(workspace, item.SessionId) });
    }

    private void CompactHistory_Click(object sender, RoutedEventArgs e)
    {
        var menu = new MenuFlyout();
        foreach (var item in _recentItems)
        {
            bool pinned = _reading.Workspaces.IsPinned(CurrentWorkspaceKey!, item.SessionId);
            var action = new MenuFlyoutItem { Text = item.Title, Icon = new FontIcon { Glyph = pinned ? "\uE718" : item.Glyph } };
            AutomationProperties.SetAutomationId(action, $"CompactHistory_{item.Workspace}_{item.SessionId}");
            action.Click += (_, _) => OpenHistoryItem(item);
            menu.Items.Add(action);
        }
        if (_currentHistoryItem is not null)
        {
            if (menu.Items.Count > 0) menu.Items.Add(new MenuFlyoutSeparator());
            var toggle = new MenuFlyoutItem { Text = AutomationProperties.GetName(PinCurrentWorkspaceItem) };
            AutomationProperties.SetAutomationId(toggle, "CompactPinCurrent");
            toggle.Click += PinCurrent_Click;
            menu.Items.Add(toggle);
        }
        menu.ShowAt(CompactHistoryButton);
    }

    private void RailHistoryEntry_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: RailHistoryItem item }) OpenHistoryItem(item);
    }

    private void OpenHistoryItem(RailHistoryItem item)
    {
        if (!_reading.Workspaces.IsVisible(item.Workspace.ToString().ToLowerInvariant())) return;
        switch (item.Workspace)
        {
            case RailHistoryWorkspace.Video:
                ModeSelector.SelectedItem = VideoModeItem;
                if (VideoPanel.TryActivateSession(item.SessionId))
                    RefreshVideoSessionPicker();
                break;
            case RailHistoryWorkspace.Hanhua:
                ModeSelector.SelectedItem = HanhuaModeItem;
                if (HanhuaPanel.TryActivateSession(item.SessionId))
                    RefreshHanhuaSessionPicker();
                break;
            default:
                ModeSelector.SelectedItem = ChatModeItem;
                var chat = _sessions.Find(item.SessionId);
                if (chat is not null) SessionPicker.SelectedItem = chat;
                InputBox.Focus(FocusState.Keyboard);
                break;
        }
    }

    private void UpdateRailWorkspaceAction()
    {
        var (label, name, tooltip) = SelectedWorkspace == VideoModeItem
            ? ("新建视频", "新建视频窗口", "新建视频窗口。正在生成的任务会留在原窗口。")
            : SelectedWorkspace == HanhuaModeItem
                ? ("新建汉化", "新建汉化任务", "新建汉化任务。若已有任务运行，新任务会排队。")
                : ("新建对话", "新建对话", "新建对话");
        NewChatRailLabel.Text = label;
        AutomationProperties.SetName(NewSessionButton, name);
        ToolTipService.SetToolTip(NewSessionButton, tooltip);
    }

    private void NewWorkspaceSession()
    {
        if (SelectedWorkspace == VideoModeItem)
        {
            NewVideoSession();
            return;
        }
        if (SelectedWorkspace == HanhuaModeItem)
        {
            NewHanhuaSession();
            return;
        }
        NewChatSession();
    }

    private void StarterPrompt_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { Tag: StarterModule item } || InputBox.Text.Length > 0) return;
        InputBox.Text = item.Prompt.ReplaceLineEndings(Environment.NewLine) + Environment.NewLine;
        InputBox.Focus(FocusState.Keyboard);
        InputBox.SelectionStart = InputBox.Text.Length;
    }
}
