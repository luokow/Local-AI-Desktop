using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using QwenLocalChat.Core;
using Windows.System;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private sealed record ActivitySelection(string SessionId, string Text);

    // An excerpt is deliberately an in-memory holding area. The actual draft remains
    // owned and persisted by ConversationSession through CaptureActiveSession.
    private readonly Dictionary<string, List<ActivityDrawerClip>> _activityClips = new(StringComparer.Ordinal);
    // A generation failure belongs to this run, unlike the restored draft
    // which can outlive it. Stopping or cancelling is not a failure.
    private readonly HashSet<string> _failedChatGenerations = new(StringComparer.Ordinal);
    private ActivitySelection? _activitySelection;
    private FrameworkElement? _activityDrawerReturnFocus;
    private bool _clipTrayRequested;
    private string _activitySearch = "";
    private ActivityDrawerView _activityDrawerView;
    private Microsoft.UI.Dispatching.DispatcherQueueTimer? _activityRefreshTimer;

    private void InitializeActivityDrawer()
    {
        ArgumentNullException.ThrowIfNull(ActivityDrawer);
        ActivityDrawer.CloseRequested += (_, _) => CloseActivityDrawer();
        ActivityDrawer.HistoryRequested += ShowHistoryManager;
        ActivityDrawer.SearchChanged += (_, text) =>
        {
            _activitySearch = text;
            RefreshActivityDrawer();
        };
        ActivityDrawer.ItemInvoked += (_, item) => OpenActivityItem(item);
        ActivityDrawer.ReplyClipRequested += (_, item) => CollectReplyExcerpt(item);
        ActivityDrawer.SelectionClipRequested += (_, _) => CollectSelectedExcerpt();
        ActivityDrawer.ClipRemoveRequested += (_, clip) =>
        {
            if (_activityClips.TryGetValue(clip.SessionId, out var clips))
            {
                clips.RemoveAll(item => item.Id == clip.Id);
                if (clips.Count == 0) _activityClips.Remove(clip.SessionId);
            }
            RefreshActivityDrawer();
        };
        ActivityDrawer.ClipRestoreRequested += (_, clip) => RestoreActivityClip(clip);

        var search = new KeyboardAccelerator { Key = VirtualKey.K, Modifiers = VirtualKeyModifiers.Control };
        search.Invoked += ActivitySearchShortcut_Invoked;
        KeyboardAccelerators.Add(search);
    }

    private void ActivitySearchShortcut_Invoked(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        if (_workspaceRecovery is not null || SettingsPanel.IsHitTestVisible || ExpandedEditorOverlay.IsHitTestVisible
            || ClosePromptOverlay.IsHitTestVisible)
            return;
        args.Handled = true;
        if (ActivityDrawer.IsOpen) CloseActivityDrawer();
        else OpenActivityDrawer(InputBox);
    }

    private void SearchDock_Click(object sender, RoutedEventArgs e)
        => OpenActivityDrawer(sender as FrameworkElement ?? InputBox, ActivityDrawerView.Search);

    // Stay in the current workspace: listing all activity here would create inactive panels.
    // Only one other in-flight job is unambiguous. Queued work remains in Tasks.
    private RailHistoryItem? RunningShortcutTarget()
    {
        IEnumerable<RailHistoryItem> Candidates()
        {
            if (SelectedWorkspace == ChatModeItem && _sessions.Sessions.Count > 0)
            {
                foreach (var job in OtherRunningGenerations(_sessions.Active.Id))
                    yield return new(WorkspaceKind.Chat, job.SessionId,
                        DisplayConversationTitle(job.Session), "\uE8BD", false);
            }
            else if (SelectedWorkspace == VideoModeItem && VideoPanel is { } video)
            {
                foreach (var item in video.Sessions)
                    if (item.Id != video.ActiveSession.Id && video.IsRunning(item.Id))
                        yield return new(WorkspaceKind.Video, item.Id, DisplayVideoTitle(item), "\uE714", false);
            }
            else if (SelectedWorkspace == HanhuaModeItem && HanhuaPanel is { } hanhua)
            {
                foreach (var item in hanhua.Sessions)
                    if (item.Id != hanhua.ActiveSession.Id && hanhua.IsRunning(item.Id))
                        yield return new(WorkspaceKind.Hanhua, item.Id, DisplayHanhuaTitle(item), "\uE8C1", false);
            }
            else if (SelectedWorkspace == ImageDockButton && _images is not null)
            {
                foreach (var item in _images.Sessions)
                    if (item.Id != _images.Active.Id && item.State == ImageState.Running)
                        yield return new(WorkspaceKind.Image, item.Id, item.Title, "\uEB9F", false);
            }
        }
        using var cursor = Candidates().GetEnumerator();
        if (!cursor.MoveNext()) return null;
        var only = cursor.Current;
        return cursor.MoveNext() ? null : only;
    }

    private void UpdateRunningShortcut()
    {
        var item = RunningShortcutTarget();
        ReturnRunningButton.Tag = item;
        ReturnRunningButton.Visibility = item is null ? Visibility.Collapsed : Visibility.Visible;
        if (item is null) return;
        var action = item.Workspace switch
        {
            WorkspaceKind.Image => UiLanguage.Pick("回到生成", "View generation"),
            WorkspaceKind.Video => UiLanguage.Pick("回到生成", "View render"),
            WorkspaceKind.Hanhua => UiLanguage.Pick("回到汉化", "View job"),
            _ => UiLanguage.Pick("回到回复", "View reply")
        };
        ReturnRunningLabel.Text = action;
        var detail = action + " · " + item.Title;
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(ReturnRunningButton, detail);
        ToolTipService.SetToolTip(ReturnRunningButton, detail);
    }

    private void ReturnRunning_Click(object sender, RoutedEventArgs e)
    {
        var current = RunningShortcutTarget();
        if (current is not null && ReturnRunningButton.Tag is RailHistoryItem shown
            && current.Workspace == shown.Workspace && current.SessionId == shown.SessionId)
            OpenHistoryItem(current);
        UpdateRunningShortcut();
    }

    private void TasksDock_Click(object sender, RoutedEventArgs e)
        => OpenActivityDrawer(sender as FrameworkElement ?? InputBox, ActivityDrawerView.Tasks);

    private void OpenClips_Click(object sender, RoutedEventArgs e)
    {
        if (_clipTrayRequested) CloseActivityDrawer();
        else OpenActivityDrawer(sender as FrameworkElement ?? InputBox, ActivityDrawerView.Clips);
    }

    private void ClipReply_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { Tag: TranscriptEntry { IsAssistant: true, IsStreaming: false } entry }
            || string.IsNullOrWhiteSpace(entry.Text))
            return;
        CollectActivityExcerpt(_sessions.Active.Id, entry.Text);
        OpenActivityDrawer(sender as FrameworkElement ?? InputBox, ActivityDrawerView.Clips);
    }

    private void OpenActivityDrawer(FrameworkElement returnFocus, ActivityDrawerView view = ActivityDrawerView.Search)
    {
        if (_workspaceRecovery is not null || SettingsPanel.IsHitTestVisible || ExpandedEditorOverlay.IsHitTestVisible
            || ClosePromptOverlay.IsHitTestVisible)
            return;

        _translationBatches.Clear();
        _activityDrawerReturnFocus = returnFocus;
        _activityDrawerView = view;
        _activitySearch = "";
        _activitySelection = _passage is { } passage && PassageIsCurrent(passage)
            ? new ActivitySelection(passage.Owner.Id, passage.Excerpt.Trim())
            : null;
        ActivityDrawer.SetView(view);
        _clipTrayRequested = view == ActivityDrawerView.Clips;
        UpdateRailLayout();
        RefreshActivityDrawer();
        ActivityDrawer.Open(_reading.InterfaceMotion && new Windows.UI.ViewManagement.UISettings().AnimationsEnabled);
        UpdateActivityRefreshTimer();
    }

    private void CloseActivityDrawer(bool focusReturn = true)
    {
        if (!ActivityDrawer.IsOpen) return;
        _activityRefreshTimer?.Stop();
        _translationBatches.Clear();
        var pinned = _clipTrayRequested && !double.IsNaN(ActivityDrawer.Width);
        _clipTrayRequested = false;
        ActivityDrawer.Close(MotionEnabled && !pinned);
        if (_activityDrawerView == ActivityDrawerView.Clips) UpdateClipButtonLabel();
        if (pinned) UpdateRailLayout();
        if (!focusReturn) return;
        var returnFocus = _activityDrawerReturnFocus;
        _activityDrawerReturnFocus = null;
        if (returnFocus is not null && returnFocus.IsLoaded)
            DispatcherQueue.TryEnqueue(() => returnFocus.Focus(FocusState.Programmatic));
    }

    private void RefreshActivityDrawer()
    {
        if (ActivityDrawer is null) return;
        var query = _activitySearch.Trim();
        var edited = _activityDrawerView == ActivityDrawerView.Search ? EditedSearchChat() : null;
        ActivityDrawerItem[] entries;
        if (_activityDrawerView == ActivityDrawerView.Clips) entries = [];
        else if (_activityDrawerView == ActivityDrawerView.Search && query.Length > 0)
            entries = AddActivityDistinguishers(SearchActivityItems(query, edited).ToArray(), edited);
        else
        {
            // Compute the labels against the whole task list before filtering.
            // A unique search hit can still be one of two identically named jobs.
            var tasks = _activityDrawerView == ActivityDrawerView.Tasks;
            var items = AllActivityItems(tasks, edited);
            if (tasks) items = items.OrderBy(item => item.Kind);
            entries = AddActivityDistinguishers(items.ToArray(), edited);
            if (query.Length > 0)
                entries = entries.Where(item => MatchesSearch(query, item.Title) || MatchesSearch(query, item.Detail)
                    || MatchesSearch(query, SearchChoiceSummary(item))).ToArray();
        }
        ActivityDrawer.SetEntries(entries);
        ActivityDrawer.SetSelectionAvailable(_activitySelection is { Text.Length: > 0 });
        UpdateChatClipState();
    }

    private void UpdateClipButtonLabel()
    {
        var label = UiLanguage.Pick("摘录夹", "Clips");
        if (!_clipTrayRequested && _sessions.Sessions.Count > 0
            && _activityClips.TryGetValue(_sessions.Active.Id, out var clips) && clips.Count > 0)
            label += $" · {clips.Count}";
        OpenClipsText.Text = label;
    }

    private void UpdateChatClipState()
    {
        if (_sessions.Sessions.Count == 0) return;
        _activityClips.TryGetValue(_sessions.Active.Id, out var clips);
        ActivityDrawer.SetClips(clips ?? []);
        UpdateClipButtonLabel();
        foreach (var entry in TranscriptItems)
            if (entry.IsAssistant)
                entry.SetClipped(clips?.Any(clip => string.Equals(clip.Text, entry.Text.Trim(), StringComparison.Ordinal)) == true);
    }

    private void UpdateActivityRefreshTimer()
    {
        if (_activityDrawerView != ActivityDrawerView.Tasks || !ActivityDrawer.IsOpen)
        {
            _activityRefreshTimer?.Stop();
            return;
        }
        _activityRefreshTimer ??= DispatcherQueue.CreateTimer();
        _activityRefreshTimer.Interval = TimeSpan.FromSeconds(1);
        _activityRefreshTimer.Tick -= ActivityRefreshTimer_Tick;
        _activityRefreshTimer.Tick += ActivityRefreshTimer_Tick;
        _activityRefreshTimer.Start();
    }

    private void ActivityRefreshTimer_Tick(Microsoft.UI.Dispatching.DispatcherQueueTimer sender, object args)
    {
        if (!ActivityDrawer.IsOpen || _activityDrawerView != ActivityDrawerView.Tasks)
        {
            sender.Stop();
            return;
        }
        RefreshActivityDrawer();
    }

    private IEnumerable<ActivityDrawerItem> AllActivityItems(bool tasksOnly, ConversationSession? edited)
    {
        if (_reading.Workspaces.ImageVisible && LoadImages(out _))
        {
            foreach (var session in WorkspaceHistoryPolicy.MostRecent(_images!.Sessions,
                HasImageWork, value => value.UpdatedAt, int.MaxValue))
            {
                var state = ImageActivity(session);
                if (tasksOnly && state.Kind == ActivityKind.History) continue;
                var detail = UiLanguage.Pick("生图", "Image") + "  " + state.Text;
                yield return new ActivityDrawerItem
                {
                    Workspace = "image", SessionId = session.Id, Title = DisplayImageTitle(session), Detail = detail, Kind = state.Kind,
                    AutomationId = $"ActivityItem_image_{session.Id}",
                    AutomationName = $"{DisplayImageTitle(session)}  {detail}", Glyph = "\uEB9F"
                };
            }
        }

        if (_reading.Workspaces.ChatVisible)
        {
            // The first request can be in flight before the chat has a saved turn.
            foreach (var session in ActivityChats(edited).OrderByDescending(value => value.UpdatedAt))
            {
                var position = _shared.ChatQueue.Position(session.Id);
                var generating = FindGeneration(session.Id) is not null;
                var kind = generating ? ActivityKind.Running
                    : position.HasValue ? ActivityKind.Queued
                    : _failedChatGenerations.Contains(session.Id) ? ActivityKind.Attention : ActivityKind.History;
                if (kind == ActivityKind.History && (tasksOnly || !WorkspaceHistoryPolicy.HasConversationContent(session)))
                    continue;
                var state = kind switch
                {
                    ActivityKind.Running => UiLanguage.Pick("正在生成", "Generating"),
                    ActivityKind.Queued when position is > 1 => UiLanguage.Pick($"排队中，前方 {position - 1} 项", $"Queued, {position - 1} ahead"),
                    ActivityKind.Queued => UiLanguage.Pick("排队中", "Queued"),
                    ActivityKind.Attention => UiLanguage.Pick("生成失败，返回对话重试", "Generation failed. Return to chat to retry."),
                    _ => string.IsNullOrWhiteSpace(session.DraftInput)
                        ? UiLanguage.Pick("对话记录", "Conversation")
                        : UiLanguage.Pick("有未发送草稿", "Unsent draft")
                };
                yield return new ActivityDrawerItem
                {
                    Workspace = "chat", SessionId = session.Id, Title = DisplayConversationTitle(session), Detail = state, Kind = kind,
                    AutomationId = $"ActivityItem_chat_{session.Id}",
                    AutomationName = $"{DisplayConversationTitle(session)}  {state}",
                    Glyph = "\uE8BD", ReplyText = !tasksOnly && session.Id == _sessions.Active.Id && !generating
                        ? session.Transcript.LastOrDefault(turn => TranscriptPresentationPolicy.IsAssistant(turn.Label))?.Text : null
                };
            }
        }

        // Panels are created only after settings are ready. Their session workspaces
        // are the authoritative source for activity, not a parallel drawer cache.
        if (_shared.Paths is not null && _shared.VideoProfiles is not null && _reading.Workspaces.VideoVisible)
            EnsureVideoPanel();
        if (VideoPanel is not null && _reading.Workspaces.VideoVisible)
        {
            foreach (var session in WorkspaceHistoryPolicy.MostRecent(VideoPanel.Sessions,
                value => tasksOnly || WorkspaceHistoryPolicy.HasVideoWork(value), value => value.UpdatedAt, int.MaxValue))
            {
                var running = VideoPanel.IsRunning(session.Id);
                var queued = VideoPanel.IsQueued(session.Id);
                var state = VideoActivityState(session, running, queued);
                if (tasksOnly && state.Kind == ActivityKind.History) continue;
                yield return new ActivityDrawerItem
                {
                    Workspace = "video", SessionId = session.Id, Title = DisplayVideoTitle(session), Detail = state.Text, Kind = state.Kind,
                    AutomationId = $"ActivityItem_video_{session.Id}",
                    AutomationName = $"{DisplayVideoTitle(session)}  {state.Text}", Glyph = "\uE714"
                };
            }
        }

        if (_shared.Paths is not null && _shared.ModelProfiles is not null && _reading.Workspaces.HanhuaVisible)
            EnsureHanhuaPanel();
        if (HanhuaPanel is not null && _reading.Workspaces.HanhuaVisible)
        {
            foreach (var session in WorkspaceHistoryPolicy.MostRecent(HanhuaPanel.Sessions,
                value => tasksOnly || WorkspaceHistoryPolicy.HasHanhuaWork(value), value => value.UpdatedAt, int.MaxValue))
            {
                var running = HanhuaPanel.IsRunning(session.Id);
                var queued = HanhuaPanel.IsQueued(session.Id);
                var state = TranslationActivityState(session, running, queued);
                if (tasksOnly && state.Kind == ActivityKind.History) continue;
                yield return new ActivityDrawerItem
                {
                    Workspace = "hanhua", SessionId = session.Id, Title = DisplayHanhuaTitle(session), Detail = state.Text, Kind = state.Kind,
                    AutomationId = $"ActivityItem_hanhua_{session.Id}",
                    AutomationName = $"{DisplayHanhuaTitle(session)}  {state.Text}", Glyph = "\uE8C1"
                };
            }
        }
    }

    private void OpenActivityItem(ActivityDrawerItem item)
    {
        if (!_reading.Workspaces.IsVisible(item.Workspace)) return;
        if (item.SearchDraft != null && (_activityDrawerView != ActivityDrawerView.Search || !ActivityDrawer.IsOpen)) return;
        if (item.Workspace == "chat" && _activityDrawerView == ActivityDrawerView.Search)
        {
            var owner = _sessions.Find(item.SessionId);
            if (owner == null) { RefreshActivityDrawer(); return; }
            if (item.SearchDraft is { } draft && (draft.ViewerId != _sessions.Active.Id ||
                draft.Query != _activitySearch.Trim() || DraftAtSource(owner) != draft.Text))
            {
                RefreshActivityDrawer();
                return;
            }
            if (item.SearchTurn is { } turn)
            {
                var index = TranscriptPresentationPolicy.VisibleIndexOf(owner.Transcript, turn);
                if (index < 0) { RefreshActivityDrawer(); return; }
                item = item with { TranscriptIndex = index };
            }
        }
        if (item.Workspace == "image") { OpenImages(item.SessionId); return; }
        if (!WorkspaceIdentity.TryParse(item.Workspace, out var workspace)) return;
        OpenHistoryItem(new RailHistoryItem(workspace, item.SessionId, item.Title, item.Glyph, false));
        if (item.SearchDraft is { } match)
        {
            if (!FocusDraftSearchResult(item.SessionId, match)) { RefreshActivityDrawer(); return; }
        }
        else FocusActivitySearchResult(item);
        CloseActivityDrawer(focusReturn: false);
    }

    private void CollectReplyExcerpt(ActivityDrawerItem item)
    {
        if (item.Workspace != "chat" || string.IsNullOrWhiteSpace(item.ReplyText)) return;
        CollectActivityExcerpt(item.SessionId, item.ReplyText);
        if (item.SessionId == _sessions.Active.Id)
        {
            _activityDrawerView = ActivityDrawerView.Clips;
            ActivityDrawer.SetView(_activityDrawerView);
            _clipTrayRequested = true;
            UpdateRailLayout();
            RefreshActivityDrawer();
        }
    }

    private void CollectSelectedExcerpt()
    {
        if (_activitySelection is not { Text.Length: > 0 } selection) return;
        CollectActivityExcerpt(selection.SessionId, selection.Text);
        _activitySelection = null;
        RefreshActivityDrawer();
    }

    private void CollectActivityExcerpt(string sessionId, string text)
    {
        var normalized = text.Trim();
        if (string.IsNullOrWhiteSpace(normalized) || _sessions.Find(sessionId) is null) return;
        if (!_activityClips.TryGetValue(sessionId, out var clips))
            _activityClips[sessionId] = clips = [];
        if (clips.Any(clip => string.Equals(clip.Text, normalized, StringComparison.Ordinal))) return;
        clips.Add(new ActivityDrawerClip
        {
            Id = Guid.NewGuid().ToString("N"), SessionId = sessionId, Text = normalized,
            Preview = ConversationSession.ShortTitle(normalized, 96)
        });
        RefreshActivityDrawer();
    }

    private void RestoreActivityClip(ActivityDrawerClip clip)
    {
        if (!_reading.Workspaces.ChatVisible || _sessions.Find(clip.SessionId) is null) return;
        ModeSelector.SelectedItem = ChatModeItem;
        SessionPicker.SelectedItem = SessionPicker.Items.OfType<SessionPickerItem<ConversationSession>>()
            .FirstOrDefault(candidate => candidate.Session.Id == clip.SessionId);
        if (_sessions.Active.Id != clip.SessionId) return;

        var existing = InputBox.Text ?? "";
        InputBox.Text = existing.Length == 0 ? clip.Text : existing + Environment.NewLine + clip.Text;
        InputBox.SelectionStart = InputBox.Text.Length;
        CaptureActiveSession();
        PersistSessions();
        RefreshSessionPicker();
        if (_activityClips.TryGetValue(clip.SessionId, out var clips))
        {
            clips.RemoveAll(candidate => candidate.Id == clip.Id);
            if (clips.Count == 0) _activityClips.Remove(clip.SessionId);
        }
        UpdateChatClipState();
        CloseActivityDrawer(focusReturn: false);
        DispatcherQueue.TryEnqueue(() => InputBox.Focus(FocusState.Keyboard));
    }
}
