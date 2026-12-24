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
        bool IsActive,
        DateTimeOffset UpdatedAt = default,
        string? Summary = null,
        string? Detail = null);

    private const double RailRowSpacing = 8;

    private void ApplyRailSelection(ContentControl item, bool active)
    {
        var brushes = Application.Current.Resources;
        if (item is ListViewItem)
        {
            item.Background = (Brush)brushes["TransparentBrush"];
            item.FontWeight = active ? Microsoft.UI.Text.FontWeights.SemiBold : Microsoft.UI.Text.FontWeights.Normal;
            item.Foreground = (Brush)brushes[active ? "TextPrimaryBrush" : "RailTextBrush"];
            return;
        }
        item.Background = (Brush)brushes[active ? "RailSelectedBrush" : "TransparentBrush"];
        item.BorderBrush = active ? (Brush)Resources["RailRelief"] : (Brush)brushes["TransparentBrush"];
        item.FontWeight = active ? Microsoft.UI.Text.FontWeights.SemiBold : Microsoft.UI.Text.FontWeights.Normal;
        item.Foreground = (Brush)brushes[active ? "RailTextBrush" : "RailSecondaryTextBrush"];
    }

    private bool Across => _reading.NavigationDock is "top" or "bottom";
    private bool CompactRail => Across || ActualWidth < 760;
    private bool PinnedDock => Across && _reading.PinHistory && ActualWidth >= 900 && SelectedWorkspace is not null;

    private void UpdateRailLayout()
    {
        RefreshModelSignal();
        var railWidth = ArrangeDock();
        UpdateHistoryVisibility();
        double inset = _reading.CompactDensity ? 16 : ActualWidth >= 1120 ? 44 : ActualWidth >= 900 ? 44 : ActualWidth >= 820 ? 30 : 18;
        bool docked = _clipTrayRequested && SelectedWorkspace == ChatModeItem && ActualWidth - railWidth >= 860;
        ActivityDrawer.ArrangeForChat(docked);
        Grid.SetColumn(ActivityDrawer, docked ? Grid.GetColumn(WorkspaceLayoutHost) : 0);
        Grid.SetColumnSpan(ActivityDrawer, docked ? 1 : 2);
        Grid.SetRow(ActivityDrawer, docked ? Grid.GetRow(WorkspaceLayoutHost) : 0);
        Grid.SetRowSpan(ActivityDrawer, docked ? Grid.GetRowSpan(WorkspaceLayoutHost) : 4);
        WorkspaceLayoutHost.Margin = new Thickness(inset, _reading.NavigationDock == "top" ? 7 : 36, inset + (docked ? 268 : 0),
            _reading.NavigationDock == "bottom" ? 6 : 16);
        var width = ActualWidth - railWidth - WorkspaceLayoutHost.Margin.Left - WorkspaceLayoutHost.Margin.Right;
        ArrangeSessionHeader(Math.Min(width, WorkspaceSessionBar.MaxWidth));
    }

    private void ArrangeSessionHeader(double width)
    {
        if (width <= 0) return;
        // The reading column, a pinned drawer or a side rail can each be the
        // limiting width, even when the outer window is maximized.
        var extra = Math.Max(0, _reading.UiFontSize - 14);
        // The icon, localized name/status and the current action have a
        // measurable width in both layouts. Reserve no invisible maximum
        // after the first layout. This also responds to changing the model.
        var modelWidth = WorkspaceModelsHost.ActualWidth;
        if (modelWidth <= 0)
            modelWidth = (UiLanguage.IsEnglish ? 374 + 10 * extra : 334 + 6 * extra)
                + (WorkspaceSignal.Visibility == Visibility.Visible ? 48 : 0);
        var newWidth = Across && !double.IsNaN(NewSessionButton.Width) ? NewSessionButton.Width : 0;
        var available = width - newWidth - 2 * 18 - SessionNewSlot.Margin.Left;
        var chat = SelectedWorkspace == ChatModeItem;
        var compactWidth = (chat ? 232 : 240) + 3 * extra;
        SeparateModelRow.IsActive = available - modelWidth < compactWidth;
        var sessionWidth = available - (SeparateModelRow.IsActive ? 0 : modelWidth);
        OpenClipsText.Visibility = sessionWidth >= 276 + 5 * extra ? Visibility.Visible : Visibility.Collapsed;
        WorkspaceCrumb.Visibility = Visibility.Collapsed;
        SessionGlyph.Glyph = SelectedWorkspace == VideoModeItem ? "\uE714"
            : SelectedWorkspace == HanhuaModeItem ? "\uE8C1" : "\uE8BD";
        SessionGlyph.Visibility = sessionWidth >= 254 ? Visibility.Visible : Visibility.Collapsed;
    }

    private string? CurrentWorkspaceKey => SelectedWorkspace == ChatModeItem ? "chat"
        : SelectedWorkspace == VideoModeItem ? "video" : SelectedWorkspace == HanhuaModeItem ? "hanhua" : null;

    private void ApplyWorkspaceVisibility(string? preferred)
    {
        var workspaces = _reading.Workspaces;
        // Hiding Chat changes the studio navigation. Keep already-open chat
        // windows usable until their drafts have been saved and closed.
        var target = workspaces.Resolve(preferred);
        ChatModeItem.Visibility = workspaces.ChatVisible ? Visibility.Visible : Visibility.Collapsed;
        VideoModeItem.Visibility = workspaces.VideoVisible ? Visibility.Visible : Visibility.Collapsed;
        foreach (var entry in TranscriptItems) entry.SetVideoAvailable(workspaces.VideoVisible);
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
        DockHistoryHost.Visibility = PinnedDock && _workspaceRecovery is null ? Visibility.Visible : Visibility.Collapsed;
        RailHistory.Visibility = (!CompactRail && available) || PinnedDock ? Visibility.Visible : Visibility.Collapsed;
        UpdateRailLandscape();
        CompactHistoryButton.Visibility = CompactRail && (available || (Across && SelectedWorkspace is not null)) ? Visibility.Visible : Visibility.Collapsed;
    }

    private void RefreshRailHistory()
    {
        var workspace = CurrentWorkspaceKey;
        var preferences = _reading.Workspaces;
        var eligible = SelectedWorkspace == VideoModeItem
            ? WorkspaceHistoryPolicy.MostRecent(VideoPanel.Sessions,
                WorkspaceHistoryPolicy.HasVideoWork, session => session.UpdatedAt, maximum: int.MaxValue)
                .Select(session => new RailHistoryItem(
                    RailHistoryWorkspace.Video, session.Id, DisplayVideoTitle(session), "\uE714",
                    session.Id == VideoPanel.ActiveSession.Id, session.UpdatedAt,
                    session.LastPrompt ?? session.DraftPrompt))
                .ToArray()
            : SelectedWorkspace == HanhuaModeItem
                ? WorkspaceHistoryPolicy.MostRecent(HanhuaPanel.Sessions,
                    WorkspaceHistoryPolicy.HasHanhuaWork, session => session.UpdatedAt, maximum: int.MaxValue)
                    .Select(session => new RailHistoryItem(
                        RailHistoryWorkspace.Hanhua, session.Id, DisplayHanhuaTitle(session), "\uE8C1",
                            session.Id == HanhuaPanel.ActiveSession.Id, session.UpdatedAt,
                            session.SourcePath))
                    .ToArray()
                : WorkspaceHistoryPolicy.MostRecent(_sessions.Sessions,
                    WorkspaceHistoryPolicy.HasConversationContent, session => session.UpdatedAt, maximum: int.MaxValue)
                    .Select(session => new RailHistoryItem(
                        RailHistoryWorkspace.Chat, session.Id, DisplayConversationTitle(session), "\uE8BD",
                        session.Id == _sessions.Active.Id, session.UpdatedAt,
                        session.Transcript.LastOrDefault()?.Text ?? session.DraftInput))
                    .ToArray();

        eligible = AddHistoryDistinguishers(eligible);

        RailHistoryTitle.Text = SelectedWorkspace == VideoModeItem
            ? UiLanguage.Pick("最近视频", "Recent videos")
            : SelectedWorkspace == HanhuaModeItem
                ? UiLanguage.Pick("最近汉化", "Recent translations")
                : UiLanguage.Pick("最近对话", "Recent chats");
        ToolTipService.SetToolTip(RailHistoryTitle, UiLanguage.Pick(
            "在置顶或最近项目中拖动排序，也可右键或长按移动。", "Drag within pinned or recent items, or right-click or press and hold to move."));
        _currentHistoryItem = workspace is null ? null : eligible.FirstOrDefault(item => item.IsActive);
        _recentItems = workspace is null ? [] : preferences.History(workspace, eligible, item => item.SessionId).ToArray();
        PinCurrentWorkspaceItem.IsEnabled = _currentHistoryItem is not null;
        bool currentIsPinned = _currentHistoryItem is not null && preferences.IsPinned(workspace!, _currentHistoryItem.SessionId);
        string pinLabel = currentIsPinned
            ? UiLanguage.Pick("取消置顶当前项目", "Unpin current item")
            : UiLanguage.Pick("置顶当前项目", "Pin current item");
        PinCurrentGlyph.Glyph = currentIsPinned ? "\uE77A" : "\uE718";
        ToolTipService.SetToolTip(PinCurrentWorkspaceItem, pinLabel);
        AutomationProperties.SetName(PinCurrentWorkspaceItem, pinLabel);
        RailHistoryEntries.Children.Clear();
        bool separateGroups = _recentItems.Any(item => preferences.IsPinned(workspace!, item.SessionId))
            && _recentItems.Any(item => !preferences.IsPinned(workspace!, item.SessionId));
        bool? lastPinned = null;
        foreach (var item in _recentItems)
        {
            bool pinned = preferences.IsPinned(workspace!, item.SessionId);
            if (separateGroups && lastPinned != pinned)
            {
                var groupTitle = new TextBlock
                {
                    Text = pinned ? UiLanguage.Pick("置顶", "Pinned") : UiLanguage.Pick("最近", "Recent"),
                    Margin = new Thickness(10, lastPinned is null ? 0 : 10, 0, 3),
                    Opacity = 0.72
                };
                ReadingTypography.SetInterfaceSize(groupTitle, 12);
                AutomationProperties.SetAutomationId(groupTitle, $"RailHistoryGroup_{workspace}_{(pinned ? "Pinned" : "Recent")}");
                RailHistoryEntries.Children.Add(groupTitle);
                lastPinned = pinned;
            }
            var row = new Grid { ColumnSpacing = RailRowSpacing };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.Children.Add(new FontIcon { Glyph = pinned ? "\uE718" : item.Glyph, Style = (Style)Resources["RailRowIcon"], Opacity = item.IsActive ? 1 : 0.82 });
            var title = new TextBlock
            {
                Text = item.Title, TextTrimming = TextTrimming.CharacterEllipsis,
                FontWeight = item.IsActive ? Microsoft.UI.Text.FontWeights.SemiBold : Microsoft.UI.Text.FontWeights.Normal
            };
            ReadingTypography.SetInterfaceSize(title, 13);
            FrameworkElement content = title;
            if (!string.IsNullOrWhiteSpace(item.Detail))
            {
                var detail = new TextBlock { Text = item.Detail, Opacity = 0.72, TextTrimming = TextTrimming.CharacterEllipsis };
                ReadingTypography.SetInterfaceSize(detail, 11);
                var stack = new StackPanel { Spacing = 1 };
                stack.Children.Add(title);
                stack.Children.Add(detail);
                content = stack;
            }
            Grid.SetColumn(content, 1);
            row.Children.Add(content);
            var button = new Button
            {
                Content = row, Tag = item,
                Style = (Style)Resources["RailHistoryStyle"]
            };
            ApplyRailSelection(button, item.IsActive);
            var kind = item.Workspace switch
            {
                RailHistoryWorkspace.Video => UiLanguage.Pick("视频", "video"),
                RailHistoryWorkspace.Hanhua => UiLanguage.Pick("汉化任务", "translation task"),
                _ => UiLanguage.Pick("对话", "conversation")
            };
            AutomationProperties.SetName(button, UiLanguage.IsEnglish
                ? $"Open {kind} {item.Title}{(item.Detail is null ? "" : $"  {item.Detail}")}"
                : $"打开{kind} {item.Title}{(item.Detail is null ? "" : $"  {item.Detail}")}");
            AutomationProperties.SetAutomationId(button, $"RailHistory_{item.Workspace}_{item.SessionId}");
            title.IsTextTrimmedChanged += (_, _) =>
                ToolTipService.SetToolTip(button, item.Detail is null
                    ? title.IsTextTrimmed ? title.Text : null
                    : $"{title.Text}  {item.Detail}");
            button.ContextFlyout = CreateHistoryContextMenu(item);
            ItemReorder.Attach(button, $"{workspace}/{(pinned ? "pinned" : "recent")}", item.SessionId, horizontal: false,
                (sourceId, targetId) => MoveHistoryItem(item.Workspace, pinned, sourceId, targetId));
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

    private MenuFlyout CreateHistoryContextMenu(RailHistoryItem item)
    {
        var workspace = item.Workspace.ToString().ToLowerInvariant();
        bool pinned = _reading.Workspaces.IsPinned(workspace, item.SessionId);
        var menu = new MenuFlyout();
        var toggle = new MenuFlyoutItem
        {
            Text = pinned ? UiLanguage.Pick("取消置顶", "Unpin") : UiLanguage.Pick("置顶", "Pin")
        };
        AutomationProperties.SetAutomationId(toggle, $"HistoryPin_{item.Workspace}_{item.SessionId}");
        toggle.Click += (_, _) => ToggleHistoryPin(item);
        menu.Items.Add(toggle);

        var group = HistoryGroupItems(item.Workspace, pinned);
        int index = Array.FindIndex(group, candidate => candidate.SessionId == item.SessionId);
        var up = new MenuFlyoutItem { Text = UiLanguage.Pick("上移", "Move up"), IsEnabled = index > 0 };
        AutomationProperties.SetAutomationId(up, $"HistoryMoveUp_{item.Workspace}_{item.SessionId}");
        if (up.IsEnabled) up.Click += (_, _) => MoveHistoryItem(item.Workspace, pinned, item.SessionId, group[index - 1].SessionId);
        menu.Items.Add(up);
        var down = new MenuFlyoutItem { Text = UiLanguage.Pick("下移", "Move down"), IsEnabled = index >= 0 && index < group.Length - 1 };
        AutomationProperties.SetAutomationId(down, $"HistoryMoveDown_{item.Workspace}_{item.SessionId}");
        if (down.IsEnabled) down.Click += (_, _) => MoveHistoryItem(item.Workspace, pinned, item.SessionId, group[index + 1].SessionId);
        menu.Items.Add(down);
        if (!pinned && _reading.Workspaces.HasHistoryOrder(workspace))
        {
            var reset = new MenuFlyoutItem { Text = UiLanguage.Pick("恢复按更新时间排序", "Sort by recent activity") };
            AutomationProperties.SetAutomationId(reset, $"HistoryResetOrder_{item.Workspace}");
            reset.Click += (_, _) => ReadingLayoutChanged(_reading with
                { Workspaces = _reading.Workspaces.ResetHistoryOrder(workspace) });
            menu.Items.Add(reset);
        }
        return menu;
    }

    private RailHistoryItem[] HistoryGroupItems(RailHistoryWorkspace workspace, bool pinned)
    {
        var key = workspace.ToString().ToLowerInvariant();
        return _recentItems.Where(item => item.Workspace == workspace
            && _reading.Workspaces.IsPinned(key, item.SessionId) == pinned).ToArray();
    }

    private void MoveHistoryItem(RailHistoryWorkspace workspace, bool pinned, string sourceId, string targetId)
    {
        var group = HistoryGroupItems(workspace, pinned);
        if (!group.Any(item => item.SessionId == sourceId) || !group.Any(item => item.SessionId == targetId)) return;
        var key = workspace.ToString().ToLowerInvariant();
        var preferences = _reading.Workspaces.MoveHistoryItem(key, pinned, sourceId, targetId,
            group.Select(item => item.SessionId));
        if (preferences.Equals(_reading.Workspaces)) return;
        ReadingLayoutChanged(_reading with { Workspaces = preferences });
        if (!CompactRail)
        {
            var moved = RailHistoryEntries.Children.OfType<Button>()
                .FirstOrDefault(button => button.Tag is RailHistoryItem row && row.SessionId == sourceId);
            if (moved is not null) DispatcherQueue.TryEnqueue(() => moved.Focus(FocusState.Programmatic));
        }
    }

    private void CompactHistory_Click(object sender, RoutedEventArgs e)
    {
        var menu = new MenuFlyout();
        var itemWidth = Math.Clamp(ActualWidth - 48, 180, 360);
        if (Across)
        {
            var pin = new MenuFlyoutItem
            {
                Text = _reading.PinHistory ? UiLanguage.Pick("取消固定历史栏", "Unpin history")
                    : UiLanguage.Pick("固定历史栏（宽窗口）", "Pin history in wide windows"),
                Icon = new FontIcon { Glyph = _reading.PinHistory ? "\uE77A" : "\uE718" }
            };
            AutomationProperties.SetAutomationId(pin, "DockPinHistory");
            pin.Click += (_, _) => ReadingLayoutChanged(_reading with { PinHistory = !_reading.PinHistory });
            menu.Items.Add(pin);
            if (_recentItems.Length > 0) menu.Items.Add(new MenuFlyoutSeparator());
        }
        foreach (var item in _recentItems)
        {
            bool pinned = _reading.Workspaces.IsPinned(CurrentWorkspaceKey!, item.SessionId);
            var display = item.Detail is null ? item.Title : $"{item.Title}  {item.Detail}";
            var action = new MenuFlyoutItem { Text = display, MaxWidth = itemWidth, Icon = new FontIcon { Glyph = pinned ? "\uE718" : item.Glyph } };
            ToolTipService.SetToolTip(action, display);
            AutomationProperties.SetAutomationId(action, $"CompactHistory_{item.Workspace}_{item.SessionId}");
            action.ContextFlyout = CreateHistoryContextMenu(item);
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
                _writingOnHome = null;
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
                if (chat is not null)
                    SessionPicker.SelectedItem = SessionPicker.Items.OfType<SessionPickerItem<ConversationSession>>()
                        .FirstOrDefault(candidate => candidate.Session.Id == chat.Id);
                InputBox.Focus(FocusState.Keyboard);
                break;
        }
    }

    private static RailHistoryItem[] AddHistoryDistinguishers(RailHistoryItem[] items)
    {
        var details = DuplicateChoiceDetails(items, item => item.SessionId, item => item.Title,
            item => item.UpdatedAt, item => item.Summary);
        return details.Count == 0 ? items : items.Select(item => details.TryGetValue(item.SessionId, out var detail)
            ? item with { Detail = detail } : item).ToArray();
    }

    private void UpdateRailWorkspaceAction()
    {
        var (label, name, tooltip) = SelectedWorkspace == VideoModeItem
            ? (UiLanguage.Pick("新建视频", "New video"), UiLanguage.Pick("新建视频窗口", "New video window"),
                UiLanguage.Pick("新建视频窗口。正在生成的任务会留在原窗口。", "Create a new video window. Generating jobs remain in their current window."))
            : SelectedWorkspace == HanhuaModeItem
                ? (UiLanguage.Pick("新建汉化", "New translation"), UiLanguage.Pick("新建汉化任务", "New translation task"),
                    UiLanguage.Pick("新建汉化任务。若已有任务运行，新任务会排队。", "Create a new translation task. If another task is running, it will queue."))
                : (UiLanguage.Pick("新建对话", "New chat"), UiLanguage.Pick("新建对话", "New chat"), UiLanguage.Pick("新建对话", "New chat"));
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

    private async void StarterPrompt_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { Tag: StarterModule item }) return;
        switch (item.Action)
        {
            case "video-prompt" when SelectedWorkspace == VideoModeItem:
                if (!VideoPanel.TrySelectTextMode()) return;
                if (string.IsNullOrWhiteSpace(StudioPrompt.Text) && !string.IsNullOrWhiteSpace(item.Prompt))
                    StudioPrompt.Text = item.Prompt.ReplaceLineEndings(Environment.NewLine);
                EnterVideo_Click(sender, e);
                break;
            case "video-image" or "video-frames" when SelectedWorkspace == VideoModeItem:
                var chosen = item.Action == "video-image" ? await PickStudioSourceAsync(true) : await PickStudioFramesAsync();
                if (chosen && string.IsNullOrWhiteSpace(VideoPanel.HomePrompt) && !string.IsNullOrWhiteSpace(item.Prompt))
                    VideoPanel.BeginStudioDraft(item.Prompt.ReplaceLineEndings(Environment.NewLine));
                break;
            case "hanhua-game" or "hanhua-image" when SelectedWorkspace == HanhuaModeItem:
                await PickStudioSourceAsync(false, kind: item.Action == "hanhua-game" ? HanhuaKind.Game : HanhuaKind.Image);
                break;
            case "hanhua-single-image" when SelectedWorkspace == HanhuaModeItem:
                await PickStudioSourceAsync(false, single: true);
                break;
            case "prompt" when SelectedWorkspace == ChatModeItem && InputBox.Text.Length == 0:
                InputBox.Text = item.Prompt.ReplaceLineEndings(Environment.NewLine) + Environment.NewLine;
                InputBox.Focus(FocusState.Keyboard);
                InputBox.SelectionStart = InputBox.Text.Length;
                break;
        }
    }
}
