using System.Diagnostics;
using System.Collections.ObjectModel;
using System.Text;
using Microsoft.UI;
using Microsoft.UI.Input;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;
using Windows.Storage;
using Windows.System;
using Windows.UI;
using Windows.UI.Core;
using Windows.ApplicationModel.DataTransfer;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage : Page
{
    /// <summary>UI-only picker projection. Id and Title remain public for UIA probes and bindings.</summary>
    public sealed record SessionPickerItem<T>(T Session, string Id, string Title);

    // These titles are product defaults, not stored translations. Every other title
    // remains exactly as persisted because it may be a file name or user-provided text.
    private static string DisplayConversationTitle(ConversationSession session)
    {
        if (session.IsTemporary) return TemporaryTitle;
        if (!session.IsDefaultTitle) return session.Title;
        var title = WorkspaceHistoryPolicy.ConversationDraftPreview(session) ?? UiLanguage.Pick("新会话", "New chat");
        return session.DraftReference is not null && session.History.Count == 0
            ? UiLanguage.Pick("【草稿】", "[Draft] ") + title : title;
    }

    private static string DisplayVideoTitle(VideoSession session)
        => session.Title == VideoSession.EmptyTitle && !WorkspaceHistoryPolicy.HasVideoWork(session)
            ? UiLanguage.Pick("新会话", "New video")
            : session.Title;

    private static string DisplayHanhuaTitle(HanhuaSession session)
        => session.Title == HanhuaSession.DraftTitle && string.IsNullOrWhiteSpace(session.SourcePath)
            && string.IsNullOrWhiteSpace(session.JobId) && WorkspaceHistoryPolicy.HasHanhuaGlossary(session)
            ? UiLanguage.Pick("术语表草稿", "Glossary draft")
            : session.IsUnsubmittedDraft && session.JobId is null
            ? UiLanguage.Pick("草稿　", "Draft  ") + session.Title
            : session.Title == HanhuaSession.DraftTitle && !WorkspaceHistoryPolicy.HasHanhuaWork(session)
            ? UiLanguage.Pick("新任务", "New translation task")
            : session.Title;
    private static SolidColorBrush PrimaryText => (SolidColorBrush)Application.Current.Resources["TextPrimaryBrush"];
    private static SolidColorBrush MutedText => (SolidColorBrush)Application.Current.Resources["TextMutedBrush"];
    private static SolidColorBrush WarningText => (SolidColorBrush)Application.Current.Resources["WarningBrush"];
    private static SolidColorBrush ErrorText => (SolidColorBrush)Application.Current.Resources["DangerBrush"];

    private IReadOnlyList<ChatMessage> _history => _sessions.Active.History;
    private readonly List<string> _attachmentPaths = [];
    private ChatAttachmentLoadResult? _attachmentPreview;
    private string? _attachmentPreviewKey;
    private readonly InputHistoryNavigator _inputHistory = new();
    private InputHistoryNavigator? _chatBrowse;
    private readonly ConversationSessionWorkspace _sessions;
    private bool _suppressSessionPicker;
    private bool _suppressVideoSessionPicker;
    private bool _suppressHanhuaSessionPicker;
    private SettingsStore? _settingsStore;
    private ModelServiceConfigStore? _modelConfigStore;
    private ModelProfileCatalogStore? _modelProfileStore;
    private VideoModelProfileCatalogStore? _videoProfileStore;
    private Task? _restoreSessions;
    private bool _startupInputEdited;
    private ChatInstructionPresetStore? _instructionPresetStore;
    private IReadOnlyList<ChatInstructionPreset> _instructionPresets = [];
    private bool _syncingInstructionEditor;
    private MarkdownChatLog? _chatLog;
    private bool _busy;
    private bool _initialized;
    private bool _disposed;
    private ExpandedEditorMode _expandedEditorMode;
    private string? _lastFinishReason => _sessions.Active.LastFinishReason;
    private string _initializationStage = UiLanguage.Pick("页面加载", "Loading page");
    /// <summary>
    /// In-flight generations keyed by session id. Count is capped by the model
    /// <c>parallel_slots</c> setting so multi-session concurrent replies stay isolated.
    /// </summary>
    private Button? _restorePendingSubmissionButton;
    /// <summary>Last conversation that used llama-server. Switching threads must drop that slot KV.</summary>
    private SingleValuePrefix? _singleValuePrefix;
    private long _prefixVersion;
    private void ClearRequestPrefix()
    {
        _singleValuePrefix = null;
        _prefixVersion++;
    }
    private readonly RecentChatImage _recentImage = new();
    private bool _returnToChatAfterTextModelImport;
    private bool _focusChatDraftAfterSettingsClose;
    private FrameworkElement? _expandedEditorReturnFocus;

    private enum ExpandedEditorMode { Chat, VideoHome, Video, Image, ReadOnly }

    public ObservableCollection<TranscriptEntry> TranscriptItems { get; } = [];

    private ListViewItem? SelectedWorkspace => ModeSelector.SelectedItem as ListViewItem;

    private void WorkspaceShortcut_Invoked(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        if (_workspaceRecovery is not null || !ModeSelector.IsEnabled) { args.Handled = true; return; }
        if (ActivityDrawer.IsOpen || SettingsPanel.IsHitTestVisible || ExpandedEditorOverlay.IsHitTestVisible || ClosePromptOverlay.IsHitTestVisible)
            return;
        if (ShowingImages && (_imageParameterDialog || ImageHistory.IsDropDownOpen)) return;
        var target = sender.Key switch
        {
            VirtualKey.Number1 => ChatModeItem,
            VirtualKey.Number2 => VideoModeItem,
            _ => HanhuaModeItem
        };
        if (target.Visibility != Visibility.Visible) return;
        ModeSelector.SelectedItem = target;
        SelectedWorkspace?.Focus(FocusState.Keyboard);
        args.Handled = true;
    }

    private void ResumeRecentChat_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: RailHistoryItem work })
        {
            OpenHistoryItem(work);
            return;
        }
        if (sender is not Button { Tag: ConversationSession recent }) return;
        ModeSelector.SelectedItem = ChatModeItem;
        // The picker owns switching, including saving the outgoing draft and restoring history.
        SessionPicker.SelectedItem = SessionPicker.Items.OfType<SessionPickerItem<ConversationSession>>()
            .FirstOrDefault(item => item.Session.Id == recent.Id);
        InputBox.Focus(FocusState.Keyboard);
    }

    private void UpdateChatLandingLayout()
    {
        // A draft and its attachments use the same editor before and after the first turn.
        bool studioHome = IsStudioHome;
        bool imageHome = IsImageHome;
        if (HistoryOpenError is { Visibility: Visibility.Visible }
            && (StudioHomeSessionId is not string currentId || (HistoryOpenError.Tag as string) != currentId))
            HistoryOpenError.Visibility = Visibility.Collapsed;
        bool landing = imageHome || studioHome || IsChatHome;
        bool chat = SelectedWorkspace == ChatModeItem;
        WorkspaceSessionBar.Visibility = landing ? Visibility.Collapsed : Visibility.Visible;
        PlaceNewCommand();
        StudioActionLabel.Text = UiLanguage.Pick("作品","Works");
        StudioActionLabel.Visibility = WorkspaceLayoutHost.ActualWidth > 545 ? Visibility.Visible : Visibility.Collapsed;
        AutomationProperties.SetName(StudioAction, UiLanguage.Pick("作品与往返","Works and transfers"));
        ToolTipService.SetToolTip(StudioAction, UiLanguage.Pick("用这份内容继续创作，查看来稿和选用记录","Continue with this selection or review returned versions"));
        bool showKeys = chat && !landing && WorkspaceLayoutHost.ActualWidth > 520;
        ChatFooterHost.Visibility = showKeys ? Visibility.Visible : Visibility.Collapsed;
        WorkspaceFooterRow.Height = new GridLength(landing || ShowingImages ? 0 : chat ? (showKeys ? 28 : 0) : WorkspaceLayoutMetrics.CommandAreaHeight);
        bool spacious = WorkspaceLayoutHost.ActualHeight >= 545 && !_reading.CompactDensity;
        ChatComposerHost.MinHeight = spacious && !SharedComposerHeight.HasValue ? (landing ? 146 : 134) : 0;
        double readingWidth = _reading.ChatReadingWidth switch
        {
            0 => double.PositiveInfinity,
            1040 => Math.Clamp(WorkspaceLayoutHost.ActualWidth * .8, 780, 1040),
            _ => _reading.ChatReadingWidth
        };
        double columnWidth = landing
            ? WorkspaceLayoutMetrics.LandingColumnWidth(WorkspaceLayoutHost.ActualWidth)
            : readingWidth;
        DraftNewSlot.MaxWidth = columnWidth;
        WorkspaceSessionBar.MaxWidth = chat ? columnWidth : double.PositiveInfinity;
        ChatTaskStatusSurface.MaxWidth = columnWidth;
        ArrangeSessionHeader(Math.Min(WorkspaceLayoutHost.ActualWidth, WorkspaceSessionBar.MaxWidth));
        // On roomy windows let the navigation and scroll rail sit outside
        // the reading column. Reclaim that space inside narrower windows.
        const double navigationWidth = 52;
        double availableMargin = Math.Max(0, (WorkspaceLayoutHost.ActualWidth - columnWidth) / 2);
        double scrollOutset = landing || IsChatDraftDetails ? 0 : 12 + Math.Min(navigationWidth, availableMargin);
        ChatTranscriptHost.Margin = new Thickness(0, 0, -scrollOutset, 0);
        ChatTranscriptHost.MaxWidth = ChatTranscriptReadingColumn.MaxWidth = columnWidth + scrollOutset;
        TranscriptList.Padding = new Thickness(0, 6, navigationWidth + (landing ? 0 : 12), 0);
        ChatIntroduction.MaxWidth = columnWidth;
        ChatComposerHost.MaxWidth = ChatFooterHost.MaxWidth = columnWidth;
        ArrangeModelTools(chat, studioHome || imageHome, columnWidth);
        if (ShowingImages)
        {
            ImageStudioOverlay.MaxWidth = WorkspaceSessionBar.MaxWidth = imageHome
                ? WorkspaceLayoutMetrics.LandingColumnWidth(WorkspaceLayoutHost.ActualWidth)
                : Math.Min(1320, WorkspaceLayoutHost.ActualWidth);
            ArrangeImageComposer();
        }
        LandingTools.MaxWidth = columnWidth;
        ChatInputResizeHost.MaxWidth = columnWidth;
        ChatInputResizeHost.Opacity = landing && !SharedComposerHeight.HasValue ? .27 : 1;
        ChatInputResizeHost.ShowReset(!landing || SharedComposerHeight.HasValue);
        ChatInputResizeHost.Visibility = SelectedWorkspace == ChatModeItem
            ? Visibility.Visible : Visibility.Collapsed;
        // A taller draft first gives up recents, then shortcuts. All three
        // homes must use the same anchor even with different history counts.
        ArrangeWelcome(studioHome, SelectedWorkspace == VideoModeItem, columnWidth, spacious);
        var card = imageHome ? ImageComposer : studioHome ? StudioHomeCard : ChatComposerHost;
        // During a downward drag the chat card can still report the previous
        // (taller) frame. Use this drag's height for both halves of the layout.
        double cardHeight = SharedComposerHeight ?? Math.Max(card.ActualHeight,
            Math.Max(card.MinHeight, SharedComposerMinimumHeight));
        double room = WorkspaceLayoutHost.ActualHeight - cardHeight;
        var typeScale = 3 * Math.Max(0, _reading.UiFontSize - 14);
        // An expanded side rail and a pinned history panel already show recent items.
        bool hasRecent = CompactRail && !PinnedDock && ResumeRecentChat.Tag is not null;
        // Between the one-record and both-row thresholds, a real recent record
        // is more useful than shortcut cards. This applies to every landing page.
        bool reserveStarters = landing && _shortcuts.Count > 0
            && room >= 227 && (!hasRecent || room < 302 + typeScale || room >= 350 + typeScale)
            && WorkspaceLayoutHost.ActualWidth >= 170;
        bool showStarters = reserveStarters && (imageHome ? ImagePrompt.Text.Length == 0 : chat ? string.IsNullOrEmpty(InputBox.Text) : studioHome);
        // Keep the first recent conversation reachable with larger interface text.
        // Reserve the shortcut row while typing so the editor stays under the pointer.
        bool showRecent = landing && hasRecent
            && room >= (reserveStarters ? 350 : 302) + typeScale;
        bool showBoth = showRecent && SecondRecentChat.Tag is not null && columnWidth >= 515;
        double gap = Math.Clamp((room - 383) * .32, 10, 51);
        LandingTools.Spacing = gap;
        double starterInset = spacious ? Math.Clamp(6 + (room - 410) * .15, 6, 9) : 6;
        StarterPrompts.Margin = new Thickness(0, starterInset, 0, 0);
        StarterPrompts.Visibility = showStarters ? Visibility.Visible : Visibility.Collapsed;
        RefreshShortcutFeedback(showStarters);
        if (showStarters) ArrangeStarters(columnWidth);
        RecentChatStrip.Margin = new Thickness(0, !showStarters && reserveStarters ? StarterCardHeight + StarterPrompts.Margin.Top + gap : 0, 0, 0);
        RecentChatStrip.Visibility = showRecent ? Visibility.Visible : Visibility.Collapsed;
        SecondRecentChat.Visibility = showBoth ? Visibility.Visible : Visibility.Collapsed;
        Grid.SetColumnSpan(ResumeRecentChat, showBoth ? 1 : 2);
        var showMore = StudioHomeMoreHasActions() ? Visibility.Visible : Visibility.Collapsed;
        StudioHomeMore.Visibility = showMore;
        if (ShowingImages) ImageHomeMore.Visibility = showMore;
        // Budget by available space, not by the contents of this particular
        // page. Typing, empty recents and a different shortcut count stay put.
        // The rows switch visibility discretely, but their space must not jump
        // back above the grip. At the recents-only limit keep its 18 DIP inset.
        // Share further changes between the tail and the introduction (3:1).
        double fullTail = StarterCardHeight + starterInset + gap + 118 + typeScale;
        double compactTail = 18 + 118 + typeScale + (room - (302 + typeScale)) * .75;
        double tail = Math.Min(fullTail, compactTail);
        if (HomeShortcutStatus.Visibility == Visibility.Visible) tail += 26 + typeScale;
        tail = Math.Max(tail, Math.Clamp((room - 300) * .78, 0, 330));
        if (HistoryOpenError.Visibility == Visibility.Visible)
        {
            HistoryOpenError.Measure(new Windows.Foundation.Size(Math.Max(1, columnWidth), double.PositiveInfinity));
            tail += Math.Max(26 + typeScale, HistoryOpenError.DesiredSize.Height + 8);
        }
        ChatLandingTailRow.Height = new GridLength(landing ? Math.Min(tail, Math.Max(0, room - 96)) : 0);
        // History always owns the full row. Continue creates an editable
        // draft from an independent source, even when that source is pinned.
        bool ideas = imageHome && CanStartImageIdea && AppearanceController.Current.ArtworkFor("image") is
            { Placement: "header", ArtworkId: not "none" };
        bool quick = showRecent && ideas && HomeIdeaSource != null;
        ImageContinueShortcut.Visibility = quick ? Visibility.Visible : Visibility.Collapsed;
        ImageContinueSourceTitle.Visibility = columnWidth >= (UiLanguage.IsEnglish ? 505 : 445) + typeScale * 4
            ? Visibility.Visible : Visibility.Collapsed;
        UpdateContinuationShortcut(showRecent && !imageHome, columnWidth, typeScale);
        if (showRecent)
        {
            // Shorten the heading before taking space from any of the four continuation actions.
            var next = quick ? ImageContinueShortcut : WorkspaceContinueShortcut;
            var brief = next.Visibility == Visibility.Visible &&
                MeasuredWidth(next) + MeasuredWidth(BrowseRecentChats) + 2 * RecentActions.ColumnSpacing
                + MeasuredWidth(RecentClock) + FullRecentHeading.Spacing + MeasuredWidth(RecentChatCaption)
                + FullRecentHeading.Margin.Left + FullRecentHeading.Margin.Right > columnWidth;
            FullRecentHeading.Visibility = brief ? Visibility.Collapsed : Visibility.Visible;
            BriefRecentHeading.Visibility = brief ? Visibility.Visible : Visibility.Collapsed;
        }
        bool feature = !showRecent && ideas && columnWidth >= 345 && room >= (showStarters ? 370 : 320) + typeScale;
        ImageInspiration.Visibility = feature ? Visibility.Visible : Visibility.Collapsed;
        if (feature) LandingTools.Spacing = 10;
        double available = columnWidth;
        ImageIdeaFrame.Width = available >= 448 ? 144 : available >= 367 ? 116 : 94;
        ImageIdeaFrame.Height = available >= 448 ? 108 : 92;
        double actionSpace = available - ImageIdeaFrame.Width - 14;
        bool full = actionSpace >= (UiLanguage.IsEnglish ? 372 : 300) + typeScale * 4;
        ImageViewIdea.Visibility = full || actionSpace >= (UiLanguage.IsEnglish ? 250 : 187) + typeScale * 3 ? Visibility.Visible : Visibility.Collapsed;
        ImageWorldIdea.Visibility = ImageSceneIdea.Visibility = full ? Visibility.Visible : Visibility.Collapsed;
        ImageMoreIdeas.Visibility = full ? Visibility.Collapsed : Visibility.Visible;
        if (CurrentWorkspaceKey is { } key) AnimateScene(key + (landing ? "-home" : ""));
    }

    private void ModeSelector_SelectionChanged(object sender, SelectionChangedEventArgs args)
    {
        if (_reorderingModes) return;
        var image = ImageDockButton is not null && SelectedWorkspace == ImageDockButton;
        var previous = args.RemovedItems.OfType<ListViewItem>().FirstOrDefault();
        if (image && !PrepareImageWorkspace(previous) || !image && ShowingImages && !LeaveImageWorkspace())
        {
            _reorderingModes = true;
            try { ModeSelector.SelectedItem = previous; }
            finally { _reorderingModes = false; }
            QueueDockSelection();
            return;
        }
        DismissBriefNotice();
        DismissWorkspaceMenus();
        // View navigation deliberately does not cancel a running chat, video, or hanhua job.
        var chat = SelectedWorkspace == ChatModeItem;
        if (!chat) { LeaveVoiceEditor(); HidePassageAction(); }
        var video = SelectedWorkspace == VideoModeItem;
        var hanhua = SelectedWorkspace == HanhuaModeItem;
        if (video) EnsureVideoPanel();
        if (hanhua) EnsureHanhuaPanel();
        foreach (ListViewItem item in ModeSelector.Items)
            ApplyRailSelection(item, item == SelectedWorkspace);
        if (!chat && ActivityDrawer.IsOpen && _activityDrawerView == ActivityDrawerView.Clips) CloseActivityDrawer(false);
        UpdateWorkspaceTitle();
        UpdateRailLayout();
        VideoModeHost.Visibility = video ? Visibility.Visible : Visibility.Collapsed;
        HanhuaModeHost.Visibility = hanhua ? Visibility.Visible : Visibility.Collapsed;
        ChatContentHost.Visibility = chat ? Visibility.Visible : Visibility.Collapsed;
        ChatTranscriptHost.Visibility = chat ? Visibility.Visible : Visibility.Collapsed;
        ChatComposerHost.Visibility = chat ? Visibility.Visible : Visibility.Collapsed;
        ChatInputResizeHost.Visibility = chat ? Visibility.Visible : Visibility.Collapsed;
        ChatFooterHost.Visibility = chat ? Visibility.Visible : Visibility.Collapsed;
        ImageSessionToolsHost.Visibility = image ? Visibility.Visible : Visibility.Collapsed;
        ChatToolsHost.Visibility = chat ? Visibility.Visible : Visibility.Collapsed;
        VideoSessionToolsHost.Visibility = video ? Visibility.Visible : Visibility.Collapsed;
        HanhuaSessionToolsHost.Visibility = hanhua ? Visibility.Visible : Visibility.Collapsed;
        // The dock and current draft share one New command.
        TextModelSummaryText.Visibility = video || image ? Visibility.Collapsed : Visibility.Visible;
        ImageModel.Visibility = image ? Visibility.Visible : Visibility.Collapsed;
        VideoModelSummaryText.Visibility = video ? Visibility.Visible : Visibility.Collapsed;
        UpdateChatNoticeVisibility();
        if (hanhua)
        {
            RefreshHanhuaModelChrome();
        }
        else if (chat)
        {
            ShowWorkspaceModel();
            UpdateTextModelStatus(_shared.ChatModelState);
        }
        UpdateRailWorkspaceAction();
        if (image) BindImageTask();
        else if (video) RefreshVideoSessionPicker();
        else if (hanhua) RefreshHanhuaSessionPicker();
        else RefreshSessionPicker();
        RefreshStarters();
        UpdateChatLandingLayout();
        if (IsLoaded) ApplyArtwork();
        if (chat) UpdateChatComposerLayout();
        if (image && IsLoaded) FocusImageComposer();
    }

    private void UpdateWorkspaceTitle()
        => WorkspaceTitle.Text = WorkspaceName(CurrentWorkspaceKey ?? "chat");

    private sealed class SessionGeneration
    {
        public required string SessionId { get; init; }
        public required string TurnId { get; init; }
        public required ChatQueuedTurn Submission { get; init; }
        public long ProgressNoticeVersion { get; set; } = -1;
        public bool Settled { get; set; }
        public required ConversationSession Session { get; init; }
        public required string UserMessage { get; set; }
        public required string VisibleUserText { get; init; }
        public required bool IsContinuation { get; init; }
        /// <summary>True when this turn is a planned long-form segment (new user turn, not prefill).</summary>
        public bool IsSegmentTurn { get; init; }
        public required bool UseMemos { get; init; }
        public required bool SaveLog { get; init; }
        public required string MemosSessionId { get; init; }
        public StringBuilder Accumulated { get; } = new();
        public volatile bool ApiContextFull;
        public string ReceivedText
        {
            get { lock (Accumulated) return Accumulated.ToString(); }
        }
        public List<ChatMessage> RequestHistory { get; init; } = [];
        public AnswerEvidence? Evidence { get; set; }
        public CancellationTokenSource Cts { get; } = new();
        /// <summary>UI bubbles for this job only — never look up "last streaming" globally.</summary>
        public TranscriptEntry? SubmittedEntry { get; set; }
        public TranscriptEntry? ReplyEntry { get; set; }
        public int RequestedMaxOutputTokens { get; set; }
        public string SystemInstruction { get; init; } = string.Empty;
        public IReadOnlyList<ChatAttachment>? AttachmentSnapshot { get; init; }
        public string? AttachmentWarning { get; set; }
        public ChatSourceMap? Sources { get; set; }
        public string? UserPrompt { get; init; }
        public ConversationEdit.RegenerationRollback? RegenerationRollback { get; init; }
        public string? RegenerationDraftInput { get; init; }
        public IReadOnlyList<ConversationTurn>? RegenerationTranscriptBase { get; init; }
        /// <summary>Actual max_tokens after context budget clamp.</summary>
        public int AppliedMaxOutputTokens { get; set; }
        public long StartedTimestamp { get; set; }
        public string? ProgressBaseNote { get; set; }
    }

    private SessionGeneration? ActiveGeneration
        => _shared.Generations.TryGetValue(_sessions.Active.Id, out var gen) ? gen : null;

    private SessionGeneration? FindGeneration(string sessionId)
        => _shared.Generations.TryGetValue(sessionId, out var gen) ? gen : null;

    private int MaxParallelGenerations
        => Math.Clamp(_shared.ActiveModelSettings.ParallelSlots, 1, 8);

    private IEnumerable<SessionGeneration> OtherRunningGenerations(string sessionId)
        => _shared.Generations.Values.Where(g => g.SessionId != sessionId && !g.Session.IsTemporary);

    public MainPage()
    {
        _sessions = new ConversationSessionWorkspace();
        _sessions.EnsureBootstrap();
        InitializeComponent();
        InitializeActivityDrawer();
        var videoMenu = UiLanguage.Pick("视频会话操作", "Video session actions");
        AutomationProperties.SetName(VideoSessionMenuButton, videoMenu);
        ToolTipService.SetToolTip(VideoSessionMenuButton, videoMenu);
        ClearVideoSessionButton.Text = UiLanguage.Pick("清空当前会话", "Clear this session");
        DeleteVideoSessionButton.Text = UiLanguage.Pick("删除当前会话", "Delete this session");
        ConnectWelcome();
        BrowseChatsLabel.Text = UiLanguage.Pick("历史记录", "History");
        var historyHelp = UiLanguage.Pick("选择一条记录，回到原对话或原稿。", "Select a record to reopen the original chat or work.");
        AutomationProperties.SetName(BrowseRecentChats, BrowseChatsLabel.Text);
        AutomationProperties.SetHelpText(BrowseRecentChats, historyHelp);
        ToolTipService.SetToolTip(BrowseRecentChats, historyHelp);
        BriefRecentHeading.Text = UiLanguage.Pick("最近", "Recent");
        RecentChatCaption.Text = UiLanguage.Pick("最近对话", "Recent chats");
        OpenClipsText.Text = UiLanguage.Pick("摘录夹", "Clips");
        TranscriptItems.CollectionChanged += (_, _) => UpdateChatEmptyState();
        UpdateChatEmptyState();
        ModeSelector.IsEnabled = false;
        ModeSelector.SelectedItem = ChatModeItem;
        Loaded += MainPage_Loaded;
        Loaded += (_, _) =>
        {
            AppearanceController.Changed -= ApplyArtwork;
            AppearanceController.Changed += ApplyArtwork;
            StarterController.Changed -= RefreshStarters;
            StarterController.Changed += RefreshStarters;
            RefreshStarters();
            ApplyArtwork();
        };
        Unloaded += (_, _) => AppearanceController.Changed -= ApplyArtwork;
        Unloaded += (_, _) => StarterController.Changed -= RefreshStarters;
        SizeChanged += (_, _) =>
        {
            UpdateRailLayout();
            ApplySharedComposerHeight();
        };
        ChatComposerHost.SizeChanged += (_, _) =>
        {
            UpdateChatLandingLayout();
            UpdateChatComposerToolOverflow();
        };
        InputBox.TextChanging += (box, _) => EndChatPreviewOnEdit(box);
        InputBox.TextChanged += (_, _) =>
        {
            if (_missingRequest is { Editing: null }) SetNotice("", MutedText);
            if (_restoreSessions is { IsCompleted: false }) _startupInputEdited = true;
            ScheduleChatDraftSave();
            RefreshChatDraftDetails();
            UpdateChatComposerLayout();
            UpdateAttachmentBudgetPreview();
        };
        ConnectWorkspacePreferences();
        SettingsPanel.ReadingLayoutChanged += ReadingLayoutChanged;
        WorkspaceLayoutHost.SizeChanged += (_, _) =>
        {
            ApplySharedComposerHeight();
            UpdateChatLandingLayout();
        };
        ChatComposerTools.SizeChanged += (_, _) => UpdateChatComposerLayout();
        ChatAttachmentsHost.SizeChanged += (_, _) => UpdateChatComposerLayout();
        InputBox.SizeChanged += (_, args) =>
        {
            if (args.NewSize.Width != args.PreviousSize.Width) UpdateChatComposerLayout();
        };
        _shared.MemoryQueue.Completed += MemoryQueue_Completed;
        SettingsPanel.SaveRequested += SettingsPanel_SaveRequested;
        SettingsPanel.ImageParametersRequested += ShowImageSettings;
        SettingsPanel.WorkspaceApiRequested += OpenWorkspaceApi;
        SettingsPanel.CloseRequested += SettingsPanel_CloseRequested;
        SettingsPanel.TextImportRequested += async (_, _) => await ImportTextModelAsync();
        SettingsPanel.VideoImportRequested += async (_, _) => await ImportVideoModelAsync();
        SettingsPanel.ReleaseTextModelRequested += async (_, _) => await ReleaseTextModelAsync();
        SettingsPanel.ReleaseVideoModelRequested += async (_, _) => await ReleaseVideoModelAsync();
        SettingsPanel.OpenLogsRequested += SettingsPanel_OpenLogsRequested;
        SettingsPanel.MemoryAndLogSettingsChanged += SettingsPanel_MemoryAndLogSettingsChanged;
        SettingsPanel.HanhuaPathPickRequested += SettingsPanel_HanhuaPathPickRequested;
        SettingsPanel.TextModelPathPickRequested += SettingsPanel_TextModelPathPickRequested;
        SettingsPanel.Closed += (_, _) =>
        {
            _returnToChatAfterTextModelImport = false;
            if (_focusChatDraftAfterSettingsClose)
            {
                _focusChatDraftAfterSettingsClose = false;
                InputBox.Focus(FocusState.Programmatic);
            }
            else SettingsButton.Focus(FocusState.Programmatic);
        };
    }

    private void EnsureVideoPanel()
    {
        if (VideoPanel is not null) return;
        _ = FindName(nameof(HostedVideo));
        ArgumentNullException.ThrowIfNull(VideoPanel);
        VideoPanel.Introduction.ConnectHomeEditor(() => OpenHomeEditor(VideoPanel.Introduction, "video"));
        VideoPanel.ChatSourceRequested += VideoPanel_ChatSourceRequested;
        VideoPanel.StudioRequested += () => RunStudio(() => OpenStudioAsync());
        VideoPanel.ModelStatusChanged += UpdateVideoModelStatus;
        VideoPanel.VideoSetupRequested += (_, _) => OpenVideoModelImport();
        VideoPanel.ExpandedTextRequested += ShowVideoExpandedText;
        VideoPanel.VideoReferencesChanged += () =>
        {
            if (_expandedEditorMode != ExpandedEditorMode.Video || ExpandedEditorOverlay?.IsHitTestVisible != true) return;
            UpdateExpandedMentions();
            UpdateExpandedShot();
            ExpandedInsertTemplateButton.Visibility = VideoPanel.CanInsertPromptTemplate ? Visibility.Visible : Visibility.Collapsed;
            if (ExpandedTemplatePicker.Visibility == Visibility.Visible)
                ExpandedTemplatePicker.Refresh(VideoPanel.CurrentConditioningMode, VideoPanel.CurrentTemplateMedia(), VideoPanel.CurrentPhrases());
        };
        VideoPanel.SessionsChanged += (_, _) => RefreshVideoSessionPicker();
        VideoPanel.HomeParametersChanged += RefreshVideoHomeParameters;
        VideoPanel.ComposerHeightChanged += SetSharedComposerHeight;
        VideoPanel.PreviewActualSizeChanged += value => ReadingLayoutChanged(_reading with { VideoPreviewActualSize = value });
        VideoPanel.ApplyReadingLayout(_reading);
        VideoPanel.Configure(
            PrepareForVideoAsync,
            () => _shared.Settings.VideoGeneration,
            () => _shared.VideoProfiles!.Resolve(_shared.Settings.SelectedVideoProfileId),
            _shared.Paths!.ProjectRoot,
            () => _shared.Settings.VideoPromptPhrases);
        VideoPanel.AutoReleaseOwnedVideoModelEnabled = () => _shared.Settings.EnforceTextVideoModelExclusivity
            && !IsModelLocked(Resident.Video);
        VideoPanel.SetSharedComposerHeight(SharedComposerHeight);
        if (VideoPanel.InterruptedWorkSummary is { } summary)
            VideoPanel.ShowWorkspaceNotice(summary);
        if (_shared.Settings.StartupModel == StartupModelSelection.None && !VideoPanel.HasInterruptedWork)
            _ = VideoPanel.RefreshModelStatusAsync();
    }

    private void EnsureHanhuaPanel()
    {
        if (HanhuaPanel is not null) return;
        _ = FindName(nameof(HostedTranslation));
        ArgumentNullException.ThrowIfNull(HanhuaPanel);
        HanhuaPanel.Introduction.ConnectHomeEditor(() => OpenHomeEditor(HanhuaPanel.Introduction, "hanhua"));
        HanhuaPanel.ConnectPromptFields(PromptFieldCaption(StarterWorkspace.Hanhua), OpenPromptFields);
        HanhuaPanel.GpuNeedChanged += HanhuaPanel_GpuNeedChanged;
        HanhuaPanel.WorkspaceContextChanged += (_, _) =>
        {
            if (SelectedWorkspace == HanhuaModeItem)
                RefreshHanhuaModelChrome();
        };
        HanhuaPanel.SessionsChanged += (_, _) => RefreshHanhuaSessionPicker();
        HanhuaPanel.ComposerHeightChanged += SetSharedComposerHeight;
        HanhuaPanel.LogWrapChanged += value => ReadingLayoutChanged(_reading with { LogWrap = value });
        HanhuaPanel.LogFollowChanged += value => ReadingLayoutChanged(_reading with { LogFollow = value });
        HanhuaPanel.ApplyReadingLayout(_reading);
        HanhuaPanel.VisionConfig = () => _shared.ModelConfig;
        HanhuaPanel.ConfigureDocuments(OpenDocuments);
        HanhuaPanel.Configure(
            () => _shared.Settings,
            () => _shared.Generations.Count > 0,
            () => VideoPanel?.IsGenerating == true,
            PrepareForHanhuaGpuAsync,
            ReleaseCancelledHanhuaFillModelAsync,
            PickHanhuaFolderAsync,
            _shared.Paths!.LocalChatRoot,
            () => _shared.ModelProfiles?.FindHanhuaFillProfile(_shared.Settings.HanhuaFillProfileId)?.Service.ModelAlias,
            () => _shared.ModelProfiles?.FindHanhuaFillProfile(_shared.Settings.HanhuaFillProfileId)?.Service.Port);
        HanhuaPanel.SetSharedComposerHeight(SharedComposerHeight);
        if (HanhuaPanel.InterruptedWorkSummary is { } summary)
            HanhuaPanel.ShowWorkspaceNotice(summary);
    }

    private async void MainPage_Loaded(object sender, RoutedEventArgs e) => await InitializeWorkspaceAsync();

    private async Task InitializeWorkspaceAsync()
    {
        if (_initialized) return;
        _initialized = true;
        try
        {
            _initializationStage = UiLanguage.Pick("解析本地路径", "Resolving local paths");
            var startup = App.TakeStartup();
            _shared.Paths = startup?.Paths ?? AppPaths.Discover();
            if (_workspaceRecovery is not null) CloseWorkspaceRecovery(_shared.Paths);
            _instructionPresetStore = new ChatInstructionPresetStore(Path.Combine(_shared.Paths.LocalChatRoot, "data"));
            AppearanceController.Initialize(_shared.Paths.LocalChatRoot);
            StarterController.Initialize(_shared.Paths.LocalChatRoot);
            LoadReadingLayout(_shared.Paths, startup?.Reading);
            _initializationStage = UiLanguage.Pick("加载设置", "Loading settings");
            ApplySettings(startup?.Settings.GetAwaiter().GetResult() ?? StartupSettings.Load(_shared.Paths));
            _initializationStage = UiLanguage.Pick("创建模型客户端", "Creating model client");
            CreateModelClients(_shared.Settings);
            _initializationStage = UiLanguage.Pick("创建聊天日志", "Creating chat log");
            _chatLog = NewLog();
            _initializationStage = UiLanguage.Pick("加载会话", "Loading sessions");
            _sessions.SortMode = _shared.Settings.ResolveSessionSortMode();
            var startupNoticeVersion = _noticeVersion;
            var chatStore = new ConversationSessionStore(_shared.Paths.SessionsFile);
            _restoreSessions = RestoreSessionsAsync(chatStore);
            _initializationStage = UiLanguage.Pick("准备模型服务", "Preparing model service");
            UpdateTextModelStatus(ModelLifecycleState.NotStarted);
            UpdateVideoModelStatus(new(ModelLifecycleState.NotStarted));
            ModeSelector.IsEnabled = true;
            ApplyStartupPage();
            if (SelectedWorkspace == ChatModeItem)
                InputBox.Focus(FocusState.Keyboard);

            // Do not construct an inactive translation workspace just to record
            // the interrupted state. Its Configure will find the parked job.
            if (HanhuaPanel is null)
                new HanhuaJobStore(HanhuaJobStore.DefaultPath(_shared.Paths.LocalChatRoot))
                    .MarkInterruptedIfRunning(error => Trace.WriteLine(error));
            await _restoreSessions;
            if (_disposed) return;
            PrepareSettingsWhenIdle();
            if (VideoPanel is not null && StartupPageSelection.ResumeInterruptedVideo(_shared.Settings.StartupPage, VideoPanel.HasInterruptedWork))
            {
                // The queue starts its model only for actual inference. A saved film may only need local assembly.
                _ = RestoreInterruptedVideoWorkAsync();
            }
            else if (_shared.Generations.Count == 0 && VideoPanel?.IsGenerating != true && HanhuaPanel?.IsBusy != true)
            {
                await ApplyStartupModelSelectionAsync(startupNoticeVersion);
            }
            if (_shared.SessionStore is null)
                SetNotice(chatStore.HasIdentityConflict ? ChatIdentityWarning : ChatReadWarning, ErrorText);
            UpdateContinueButtonState();
        }
        catch (MissingWorkspaceException missing)
        {
            ShowWorkspaceRecovery(missing.Selection);
        }
        catch (Exception error)
        {
            SendButton.IsEnabled = false;
            ContinueButton.IsEnabled = false;
            SetNotice(UiLanguage.IsEnglish ? $"Initialization failed ({_initializationStage}): {error.Message}" : $"初始化失败（{_initializationStage}）：{error.Message}", ErrorText);
        }
    }

    private static string ChatReadWarning => UiLanguage.Pick("暂时无法读取会话历史。新稿还未保存，退出时会重试。",
        "Chat history is unavailable. New drafts are unsaved. Saving will be retried when you exit.");

    private static string ChatIdentityWarning => UiLanguage.Pick(
        "对话编号异常，原记录已保留。新稿尚未保存，请修复 sessions.json 后重试退出。",
        "Invalid chat IDs. History is unchanged. New drafts are unsaved. Repair sessions.json and try exiting again.");

    private async Task RestoreSessionsAsync(ConversationSessionStore store)
    {
        // The UI owns its own live conversation even before disk I/O completes.
        // Keep the store detached until both sets of sessions can be saved together.
        var initialId = _sessions.Active.Id;
        var snapshot = new ConversationSessionWorkspace();
        var load = Task.Run(() => store.LoadInto(snapshot));
        var ready = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        if (DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low,
                () => ready.TrySetResult()))
            await ready.Task;
        var result = await load;
        if (result.Restored) _sessions.AdoptMemory(snapshot);
        if (result.Restored) _sessions.LoadRules([.. _sessions.ChatRules, .. snapshot.ChatRules]);
        if (result.Warning is not null) SetNotice(store.HasIdentityConflict ? ChatIdentityWarning : result.Warning, WarningText);

        var keepLive = _startupInputEdited || _sessions.Active.Id != initialId || _sessions.Sessions.Count > 1
            || InputBox.Text.Length != 0 || _attachmentPaths.Count != 0
            || _shared.Generations.Count != 0 || _shared.ChatQueue.Items.Any()
            || ExpandedEditorOverlay.IsHitTestVisible
            || !string.IsNullOrEmpty(_sessions.Active.SystemInstruction)
            || WorkspaceHistoryPolicy.HasConversationContent(_sessions.Active);
        if (result.Restored && !keepLive)
        {
            _sessions.ReplaceAll(snapshot.Sessions, snapshot.Active.Id);
            if (_disposed) return; // No live edits to flush, leave the original data untouched.
            _chatLog = NewLog();
            ApplySessionToUi(_sessions.Active, restoreDraft: true);
        }
        else
        {
            CaptureActiveSession();
            if (result.Restored)
                _sessions.ReplaceAll([.. _sessions.Sessions, .. snapshot.Sessions], _sessions.Active.Id);
        }

        if (result.Restored) _sessions.AdoptShelf(snapshot);
        // If even backing up the unreadable file failed, never overwrite it.
        if (result.Warning is null || result.CorruptBackupPath is not null)
            _shared.SessionStore = store;
        if (_disposed) return; // Shutdown will capture the final expanded editor and save once.
        if (!result.Restored || keepLive) PersistSessions();
        if (keepLive && _composerRuleState != RulePreviewKey()) RebuildChatAttachmentChips();
        RefreshSessionPicker();
        if (result.PreservedEditsPath is not null && !ReferenceEquals(NoticeText.Foreground, ErrorText))
            SetNotice(UiLanguage.Pick("提问重号，无法确认归属的改稿未载入。原稿和附件已保留在 data 下的 sessions.json.ambiguous-* 文件中。",
                "Duplicate question IDs. Unassigned edits and attachments are preserved in data/sessions.json.ambiguous-*."), WarningText);
    }

    private TaskCompletionSource<AppCloseDecision>? _closeDecisionTcs;
    private Control? _focusBeforeClose;

    /// <summary>
    /// Ask whether to stop the local model when leaving. Shows for both owned and reused services
    /// (reused = previous session left the process running). Avoids ContentDialog (crash-prone here).
    /// </summary>
    public Task<AppCloseDecision> RequestCloseDecisionAsync()
    {
        if (_disposed) return Task.FromResult(AppCloseDecision.ExitKeepModel);
        if (!ClosePromptOverlay.IsHitTestVisible)
            _focusBeforeClose = FocusManager.GetFocusedElement(XamlRoot) as Control;
        _closeDecisionTcs?.TrySetResult(AppCloseDecision.Cancel);
        _closeDecisionTcs = new TaskCompletionSource<AppCloseDecision>(TaskCreationOptions.RunContinuationsAsynchronously);
        ClosePromptMessage.Text = _runningImage == null ? UiLanguage.Pick("确定要退出 Local AI 吗？", "Exit Local AI?")
            : UiLanguage.Pick("退出会取消正在生成的图片，保留提示词和已保存的原图。", "Exiting cancels image generation. Prompts and saved originals will be kept.");
        _voiceReader?.Stop();
        ClosePromptOverlay.Visibility = Visibility.Visible;
        ClosePromptOverlay.IsHitTestVisible = true;
        RefreshNativeCaptionOverlay();
        CloseStopModelButton.Focus(FocusState.Programmatic);
        return _closeDecisionTcs.Task;
    }

    private void ClosePrompt_Tapped(object sender, TappedRoutedEventArgs e)
    {
        if (e.Handled || !ReferenceEquals(e.OriginalSource, ClosePromptOverlay)) return;
        e.Handled = true;
        CompleteClosePrompt(AppCloseDecision.Cancel);
    }

    private void ClosePrompt_KeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Handled || e.Key != VirtualKey.Escape) return;
        e.Handled = true;
        CompleteClosePrompt(AppCloseDecision.Cancel);
    }

    private void CloseStopModelButton_Click(object sender, RoutedEventArgs e)
        => CompleteClosePrompt(AppCloseDecision.ExitStopModel);

    private void CloseKeepModelButton_Click(object sender, RoutedEventArgs e)
        => CompleteClosePrompt(AppCloseDecision.ExitKeepModel);

    private void CloseCancelButton_Click(object sender, RoutedEventArgs e)
        => CompleteClosePrompt(AppCloseDecision.Cancel);

    private void CompleteClosePrompt(AppCloseDecision decision)
    {
        ClosePromptOverlay.Visibility = Visibility.Collapsed;
        ClosePromptOverlay.IsHitTestVisible = false;
        RefreshNativeCaptionOverlay();
        var tcs = _closeDecisionTcs;
        _closeDecisionTcs = null;
        var previous = _focusBeforeClose;
        _focusBeforeClose = null;
        if (!_disposed && decision == AppCloseDecision.Cancel && previous is { IsLoaded: true, IsEnabled: true })
            previous.Focus(FocusState.Programmatic);
        tcs?.TrySetResult(decision);
    }

    private void RefreshNativeCaptionOverlay()
    {
        if (HostWindow is MainWindow window)
            window.SetNativeCaptionOverlayLayers(
                (ClosePromptOverlay.IsHitTestVisible ? 1 : 0) +
                (ExpandedEditorOverlay.IsHitTestVisible ? 1 : 0));
    }

    public async Task ShutdownAsync(bool stopOwnedModel = false)
    {
        if (_disposed) return;
        _disposed = true;
        LeaveVoiceEditor();
        DismissWorkspaceMenus();
        _chatDraftTimer?.Stop();
        _comparisonStop?.Cancel();
        _imageStop?.Cancel();
        // A composition batch can complete after XAML teardown. Revoke its
        // callback before the first await, once closing is final.
        _finishScene = null;
        _recentImage.Clear();
        _adviceCancellation?.Cancel();
        _subtitleCancellation?.Cancel();
        _shared.DrainChatQueue = false;
        try { if (_restoreSessions is not null) await _restoreSessions; }
        catch (Exception error) { Trace.WriteLine(error); }
        CompleteClosePrompt(AppCloseDecision.Cancel);
        _shared.MemoryQueue.Completed -= MemoryQueue_Completed;
        SettingsPanel.SaveRequested -= SettingsPanel_SaveRequested;
        SettingsPanel.ImageParametersRequested -= ShowImageSettings;
        SettingsPanel.CloseRequested -= SettingsPanel_CloseRequested;
        SettingsPanel.OpenLogsRequested -= SettingsPanel_OpenLogsRequested;
        SettingsPanel.MemoryAndLogSettingsChanged -= SettingsPanel_MemoryAndLogSettingsChanged;
        FlushLayoutSave();
        SettingsPanel.ReadingLayoutChanged -= ReadingLayoutChanged;
        SettingsPanel.HanhuaPathPickRequested -= SettingsPanel_HanhuaPathPickRequested;
        SettingsPanel.TextModelPathPickRequested -= SettingsPanel_TextModelPathPickRequested;
        // The dispatcher can stop before a cancelled request resumes. Settle each
        // job synchronously while the draft, its owning session and the UI still exist.
        try
        {
            if (_sessions.Sessions.Count > 0)
            {
                CommitExpandedEditorDraft();
                CaptureActiveSession();
                while (_shared.ChatQueue.Dequeue() is { } queued)
                {
                    if (_sessions.FindSubmission(queued.SessionId) is not { } owner) continue;
                    if (queued.RegenerationRollback is { } before)
                        RestoreRegenerationRollback(owner, before, queued.RegenerationDraftInput);
                    else
                        RestoreSubmittedDraft(owner, queued.RecoverDraft());
                }
                foreach (var gen in _shared.Generations.Values.ToList())
                {
                    if (gen.Settled) continue;
                    gen.Settled = true;
                    CommitGenerationCancelled(gen);
                }
                PersistSessions();
            }
        }
        catch (Exception error) { Trace.WriteLine(error); }

        foreach (var gen in _shared.Generations.Values.ToList())
        {
            try { gen.Cts.Cancel(); } catch { }
            try { gen.Cts.Dispose(); } catch { }
        }
        _shared.Generations.Clear();
        _shared.MemoryQueue.CancelPending();
        if (_imageRun != null) await _imageRun;
        try { await _shared.MemoryQueue.DrainAsync(); } catch { }
        await DisposeMemosAsync();
        if (HanhuaPanel is not null) await HanhuaPanel.ShutdownAsync();
        if (VideoPanel is not null) await VideoPanel.ShutdownAsync(stopOwnedModel, detachRunningWork: true);
        _shared.ChatClient?.Dispose();
        if (_shared.HanhuaFillManager is not null)
        {
            try
            {
                if (stopOwnedModel)
                    await _shared.HanhuaFillManager.StopServiceAsync();
            }
            catch { /* best-effort stop; still release handles */ }
            await _shared.HanhuaFillManager.DisposeAsync();
            _shared.HanhuaFillManager = null;
        }
        if (_shared.ModelManager is not null)
        {
            try
            {
                // Stop owned process, or the reused listener on our port when user chose "停止模型".
                if (stopOwnedModel)
                    await _shared.ModelManager.StopServiceAsync();
            }
            catch { /* best-effort stop; still release handles */ }
            await _shared.ModelManager.DisposeAsync();
        }
        _shared.MemoryQueue.Dispose();
        _shared.MemosGate.Dispose();
    }

    private void MemoryQueue_Completed(object? sender, MemoryWriteOutcome outcome)
    {
        if (_disposed) return;
        DispatcherQueue.TryEnqueue(() => RecordMemoryWriteOutcome(outcome));
    }

    private void ApplySettings(StartupSettings loaded)
    {
        _settingsStore = loaded.Store;
        _modelConfigStore = loaded.ModelStore;
        _modelProfileStore = loaded.TextStore;
        _videoProfileStore = loaded.VideoStore;
        _shared.ModelProfiles = loaded.Text;
        _shared.VideoProfiles = loaded.Video;
        _shared.ModelConfig = loaded.Service;
        _shared.Settings = loaded.Settings;
        if (_chatLog is not null) _chatLog.Enabled = loaded.Settings.SaveChatLogs;
        if (loaded.Warning is not null) SetNotice(loaded.Warning, WarningText);
    }

    private void CreateModelClients(LocalChatSettings settings)
    {
        if (_shared.Paths is null || _shared.ModelConfig is null || _shared.ModelProfiles is null || _shared.VideoProfiles is null)
            throw new InvalidOperationException(UiLanguage.Pick("模型档案尚未初始化", "Model profiles are not initialized."));
        var options = _shared.ModelConfig.ToLocalModelOptions(
            _shared.Paths.ProjectRoot,
            _shared.Paths.ModelLogFile,
            _shared.Paths.ModelStartLockFile,
            _shared.Paths.ModelLifecycleLogFile);
        _recentImage.Clear();
        _shared.ModelManager = new QwenServiceManager(options, new WindowsModelProcessLauncher());
        ClearRequestPrefix();
        _shared.ChatClient = new QwenChatClient(options.ChatCompletionsUri);
        _shared.ActiveModelSettings = settings;
        var videoProfile = _shared.VideoProfiles.Resolve(settings.SelectedVideoProfileId);
        SetModelSummary(VideoModelSummaryText, videoProfile.DisplayName, videoProfile.Service.BindHost, videoProfile.Service.Port);
        ShowWorkspaceModel();
        RefreshModelSignal();
    }

    private void SettingsButton_Click(object sender, RoutedEventArgs e)
    {
        OpenSettings(ShowingImages ? SettingsSectionKind.Image : SettingsSectionKind.ForWorkspace(
            SelectedWorkspace == VideoModeItem,
            SelectedWorkspace == HanhuaModeItem));
    }

    private async Task<string?> PickHanhuaFolderAsync(string commitButtonText)
    {
        var picker = CreateModelFolderPicker(commitButtonText);
        var folder = await picker.PickSingleFolderAsync();
        return folder?.Path;
    }

    private async void SettingsPanel_TextModelPathPickRequested(object? sender, EventArgs e)
    {
        try
        {
            var file = await CreateSettingsFilePicker(".gguf").PickSingleFileAsync();
            if (!string.IsNullOrWhiteSpace(file?.Path))
                SettingsPanel.SetTextModelPath(file.Path);
        }
        catch (Exception error)
        {
            SettingsPanel.ShowSaveFailure(UiLanguage.Pick($"选择模型文件失败：{error.Message}", $"Could not choose model file: {error.Message}"));
        }
    }

    private async void SettingsPanel_HanhuaPathPickRequested(object? sender, string kind)
        => await PickHanhuaSettingsPathAsync(kind);

    private async Task PickHanhuaSettingsPathAsync(string kind)
    {
        try
        {
            string? path = kind switch
            {
                HanhuaSettingsPathKind.PythonExe => await PickHanhuaFileAsync(".exe"),
                HanhuaSettingsPathKind.FillModel => await PickHanhuaFileAsync(".gguf"),
                HanhuaSettingsPathKind.CloudConfig => await PickHanhuaFileAsync(".json"),
                HanhuaSettingsPathKind.MitRoot => await PickHanhuaFolderAsync(UiLanguage.Pick("选择 manga-image-translator 目录", "Select manga-image-translator folder")),
                _ => await PickHanhuaFolderAsync(UiLanguage.Pick("选择汉化工具包目录", "Select translation toolkit folder")),
            };
            if (string.IsNullOrWhiteSpace(path)) return;
            SettingsPanel.SetHanhuaPath(kind, path);
        }
        catch (Exception error)
        {
            SettingsPanel.ShowSaveFailure(UiLanguage.IsEnglish ? $"Could not select translation path: {error.Message}" : $"选择汉化路径失败：{error.Message}");
        }
    }

    private async Task<string?> PickHanhuaFileAsync(string extension)
    {
        var file = await CreateSettingsFilePicker(extension).PickSingleFileAsync();
        return file?.Path;
    }

    private void HanhuaPanel_GpuNeedChanged(object? sender, HanhuaGpuNeedChangedEventArgs e)
    {
        // A background translation must not overwrite the active chat's model state.
        if (SelectedWorkspace == HanhuaModeItem) RefreshHanhuaModelChrome();
    }

    private async Task PrepareForHanhuaGpuAsync(HanhuaGpuNeed need, CancellationToken cancellationToken)
    {
        if (_shared.ApplyingSettings && need != HanhuaGpuNeed.None)
            throw new InvalidOperationException(UiLanguage.Pick("正在应用模型设置，请稍后重试。", "Applying model settings. Please try again shortly."));
        if (need == HanhuaGpuNeed.None)
        {
            if (!IsModelLocked(Resident.Fill) && _shared.HanhuaFillManager?.OwnsModel == true)
                await ReleaseIdleModelsAsync(Resident.Fill, cancellationToken);
            return;
        }
        if (need == HanhuaGpuNeed.Qwen)
        {
            await PrepareForLocalModelAsync(Resident.Chat, cancellationToken, forTranslation: true);
            if (_shared.ModelManager is null) throw new InvalidOperationException(UiLanguage.Pick("文本模型尚未初始化。", "Text model is not initialized."));
            await _shared.ModelManager.EnsureAvailableAsync(cancellationToken);
            if (!await _shared.ModelManager.IsHealthyAsync(cancellationToken))
                throw new InvalidOperationException(UiLanguage.Pick("本机填字模型没能自动启动，填字无法继续。", "The local fill model could not start automatically, so typesetting cannot continue."));
            var state = _shared.ModelManager.OwnsModel ? ModelLifecycleState.Ready : ModelLifecycleState.Reused;
            _shared.ChatModelState = state;
            UpdateTextModelStatus(state, role: "填字");
            return;
        }
        if (need == HanhuaGpuNeed.GalTransl)
        {
            await EnsureHanhuaFillModelAsync(cancellationToken);
            return;
        }

        // OCR, typesetting and story review require the local GPU exclusively.
        await PrepareForLocalModelAsync(Resident.None, cancellationToken, forTranslation: true);
    }

    private async Task EnsureHanhuaFillModelAsync(CancellationToken cancellationToken, bool reportManualStart = false)
    {
        var fillProfile = _shared.ModelProfiles?.FindHanhuaFillProfile(_shared.Settings.HanhuaFillProfileId);
        if (_shared.Paths is null) throw new InvalidOperationException(UiLanguage.Pick("文本模型尚未初始化。", "Text model is not initialized."));
        var errors = (fillProfile?.Service ?? _shared.ModelConfig)?.Validate(true, _shared.Paths.ProjectRoot);
        if (errors is { Count: > 0 }) throw new InvalidOperationException(string.Join("；", errors));
        await PrepareForLocalModelAsync(ServiceFor(QuickModelKind.HanhuaFill), cancellationToken, forTranslation: true);
        if (fillProfile is null)
        {
            if (_shared.ModelManager is null) throw new InvalidOperationException(UiLanguage.Pick("文本模型尚未初始化。", "Text model is not initialized."));
            await _shared.ModelManager.EnsureAvailableAsync(cancellationToken);
            if (!await _shared.ModelManager.IsHealthyAsync(cancellationToken))
                throw new InvalidOperationException(UiLanguage.Pick("本机填字模型没能自动启动，填字无法继续。", "The local fill model could not start automatically, so typesetting cannot continue."));
            var state = _shared.ModelManager.OwnsModel ? ModelLifecycleState.Ready : ModelLifecycleState.Reused;
            _shared.ChatModelState = state;
            UpdateTextModelStatus(state, role: "填字");
            return;
        }
        if (_shared.ModelConfig is not null
            && string.Equals(_shared.ModelConfig.ModelPath, fillProfile.Service.ModelPath, StringComparison.OrdinalIgnoreCase)
            && _shared.ModelManager is not null)
        {
            await _shared.ModelManager.EnsureAvailableAsync(cancellationToken);
            if (!await _shared.ModelManager.IsHealthyAsync(cancellationToken))
                throw new InvalidOperationException(UiLanguage.Pick("汉化填字模型没能自动启动。", "The translation fill model could not start automatically."));
            UpdateTextModelStatus(_shared.ModelManager.OwnsModel ? ModelLifecycleState.Ready : ModelLifecycleState.Reused, role: "填字");
            return;
        }
        if (_shared.HanhuaFillManager is not null && await _shared.HanhuaFillManager.IsHealthyAsync(cancellationToken))
        {
            UpdateTextModelStatus(_shared.HanhuaFillManager.OwnsModel ? ModelLifecycleState.Ready : ModelLifecycleState.Reused, role: "填字");
            return;
        }
        if (_shared.HanhuaFillManager is { } stale)
        {
            if (stale.OwnsModel || stale.HasLocalListener)
                throw new InvalidOperationException(UiLanguage.Pick("填字服务状态未确认，请稍后重试。", "Fill service state unknown. Try again later."));
            await stale.DisposeAsync();
            _shared.HanhuaFillManager = null;
        }
        if (reportManualStart) UpdateTextModelStatus(ModelLifecycleState.Starting, role: "填字");
        var options = fillProfile.Service.ToLocalModelOptions(
            _shared.Paths.ProjectRoot,
            Path.Combine(_shared.Paths.DiagnosticsRoot, "llama-hanhua-fill.log"),
            _shared.Paths.ModelStartLockFile,
            _shared.Paths.ModelLifecycleLogFile);
        _shared.HanhuaFillManager = new QwenServiceManager(options, new WindowsModelProcessLauncher());
        await _shared.HanhuaFillManager.EnsureAvailableAsync(cancellationToken);
        if (!await _shared.HanhuaFillManager.IsHealthyAsync(cancellationToken))
                throw new InvalidOperationException(UiLanguage.Pick("汉化填字模型没能自动启动。", "The translation fill model could not start automatically."));
        UpdateTextModelStatus(_shared.HanhuaFillManager.OwnsModel ? ModelLifecycleState.Ready : ModelLifecycleState.Reused, role: "填字");
    }

    private async Task ReleaseCancelledHanhuaFillModelAsync()
    {
        if (IsModelLocked(Resident.Fill) || _shared.HanhuaFillManager is not { } fill) return;
        if (!fill.OwnsModel && await fill.IsHealthyAsync()) return;

        // The job token is already cancelled. Wait for the model process to exit before showing completion.
        await fill.StopOwnedAsync("hanhua_cancel");
        await fill.DisposeAsync();
        _shared.HanhuaFillManager = null;

        var chatModel = _shared.ModelManager;
        _shared.ChatModelState = ModelLifecycleState.Released;
        if (chatModel is not null && await chatModel.IsHealthyAsync())
            _shared.ChatModelState = chatModel.OwnsModel ? ModelLifecycleState.Ready : ModelLifecycleState.Reused;

        if (SelectedWorkspace == HanhuaModeItem)
            UpdateTextModelStatus(ModelLifecycleState.Released, role: "填字");
        else
            UpdateTextModelStatus(_shared.ChatModelState);
    }

    private void OpenSettings(string section, string? textModelSetupMessage = null, bool showChatApi = false)
    {
        if (_shared.ApplyingSettings || _shared.ModelProfiles is null || _shared.VideoProfiles is null || _shared.Paths is null) return;
        var kind = SettingsSectionKind.Normalize(section);
        SettingsPanel.SetReadingLayout(_reading);
        SettingsPanel.SelectLayoutWorkspace(CurrentWorkspaceKey ?? "chat");
        SettingsPanel.LiveReasoning = (_shared.ModelProfiles.Profiles.FirstOrDefault(profile => profile.Id == _shared.ActiveModelSettings.SelectedTextProfileId)?.Id ?? "",
            _shared.ModelManager?.AutoReasoningSupport);
        SettingsPanel.VideoPresetStore = new VideoGenerationPresetStore(Path.Combine(_shared.Paths.LocalChatRoot, "data"));
        SettingsPanel.SetupPaths = _shared.Paths;
        SettingsPanel.Open(_shared.Settings, _shared.ModelProfiles, _shared.VideoProfiles, _shared.Paths.ProjectRoot, kind);
        SettingsPanel.SetTextServiceState(_shared.ChatModelState);
        SettingsPanel.BindChatApi(_sessions.Active.Id, () => _sessions.Active.ApiScopeId, ReadChatApi, ChangeChatApi,
            new ChatApiStore(_shared.Paths.LocalChatRoot), () => _sessions.Sessions.Select(s => s.ApiScopeId));
        if (showChatApi) SettingsPanel.ShowChatApi();
        else if (kind == SettingsSectionKind.Text && IsTextModelFileMissing())
        {
            SettingsPanel.ShowTextModelImport(textModelSetupMessage ?? UiLanguage.Pick(
                "还没有可用的文本模型。选择下载好的 GGUF 文件即可开始。",
                "No text model is available. Choose a downloaded GGUF file to get started."));
        }
    }

    private async void SettingsPanel_SaveRequested(object? sender, SettingsSaveRequestedEventArgs e)
    {
        if (_shared.ApplyingSettings) return;
        _shared.ApplyingSettings = true;
        SettingsPanel.SetSaving(true);
        var panelClosed = false;
        try
        {
            var failure = await ApplyRuntimeSettingsAsync(e.Settings, e.Texts, e.Videos);
            if (failure is not null)
            {
                SettingsPanel.ShowSaveFailure(failure);
                return;
            }
            SettingsPanel.ConfirmSaved(e.Settings, e.EditedVideoProfile, e.EditedHanhuaFillProfile);
            panelClosed = DismissSettingsPanel();
        }
        finally
        {
            if (!panelClosed) SettingsPanel.SetSaving(false);
            _shared.ApplyingSettings = false;
            RefreshModelLock();
        }
    }

    private void SettingsPanel_CloseRequested(object? sender, EventArgs e)
        => DismissSettingsPanel();

    private bool DismissSettingsPanel()
    {
        // Keep focus on the panel content until Closed; transferring focus early freezes the slide.
        if (_reading.Workspaces.Resolve(null) is null) return false;
        SettingsPanel.Close();
        return true;
    }

    private async Task<string?> ApplyRuntimeSettingsAsync(
        LocalChatSettings candidate,
        ModelProfileCatalog candidateProfiles,
        VideoModelProfileCatalog candidateVideoProfiles,
        bool quickSwitch = false)
    {
        if (_settingsStore is null) return UiLanguage.Pick("设置存储尚未初始化。", "Settings storage is not initialized.");
        if (_settingsStore.ReadPending)
            return UiLanguage.Pick("未能读取原设置，请重新打开应用后再保存。", "Could not read your settings. Reopen the app before saving.");
        if ((candidate.RequiresModelRestartComparedWith(_shared.Settings) || HanhuaPanel?.IsBusy == true)
            && (_shared.Generations.Count > 0 || _shared.ChatQueue.Items.Any() || HanhuaPanel?.IsBusy == true))
            return UiLanguage.Pick("仍有对话或汉化任务正在运行或排队，已保留本次修改。请在任务结束后保存。",
                "A chat or localization task is running or queued. Your edits are kept. Save when it finishes.");
        if (VideoPanel?.IsGenerating == true)
        {
            SetNotice(UiLanguage.Pick("视频仍在生成，暂不能重启聊天模型；请等待完成或先取消视频任务。", "Video is still generating, so the chat model cannot restart. Wait for it to finish or cancel the video task first."), WarningText);
            return UiLanguage.Pick("视频仍在生成，请等待完成或先取消任务后重试。", "Video is still generating. Wait for it to finish or cancel the task before retrying.");
        }

        var previous = _shared.Settings;
        var previousModelConfig = _shared.ModelConfig;
        var previousProfiles = _shared.ModelProfiles;
        var previousVideoProfiles = _shared.VideoProfiles;
        try
        {
            if (_modelConfigStore is null || previousModelConfig is null || _modelProfileStore is null
                || _shared.ModelProfiles is null || _shared.VideoProfiles is null)
                throw new InvalidOperationException(UiLanguage.Pick("模型档案尚未初始化", "Model profiles are not initialized."));
            var selectedText = candidateProfiles.Resolve(candidate.SelectedTextProfileId);
            var selectedVideo = candidateVideoProfiles.Resolve(candidate.SelectedVideoProfileId);
            var videoErrors = selectedVideo.Capabilities.Validate(candidate.VideoGeneration);
            if (videoErrors.Count > 0) throw new ArgumentException(string.Join("；", videoErrors), nameof(candidate));
            var candidateModelConfig = candidate.ApplyToModelService(selectedText.Service);
            if (selectedText.Service != candidateModelConfig)
                throw new InvalidOperationException(UiLanguage.Pick("所选档案和模型参数不一致。", "The selected profile and model settings do not match."));
            // A queued translation reads the fill profile when it starts. Do not
            // change the binding underneath it. Renaming a profile is harmless.
            var oldFill = _shared.ModelProfiles.FindHanhuaFillProfile(previous.HanhuaFillProfileId)
                ?? _shared.ModelProfiles.Resolve(previous.SelectedTextProfileId);
            var nextFill = candidateProfiles.FindHanhuaFillProfile(candidate.HanhuaFillProfileId) ?? selectedText;
            var fillChanged = oldFill.Id != nextFill.Id || oldFill.Service != nextFill.Service;
            if (fillChanged && HanhuaPanel?.HasQueuedWork == true)
                return UiLanguage.Pick("汉化任务正在排队，请在任务结束后切换填字模型。", "Wait until queued translations finish before changing their model.");
            var savedVideo = _shared.VideoProfiles.Resolve(previous.SelectedVideoProfileId);
            var switchingVideo = (savedVideo with { DisplayName = selectedVideo.DisplayName }) != selectedVideo;
            if (!quickSwitch && switchingVideo && IsModelLocked(Resident.Video)) return LockedMessage(Resident.Video);
            if (!quickSwitch && candidate.RequiresModelRestartComparedWith(previous))
            {
                if (ModelConflict(Resident.Chat) is { } blocked) return blocked;
                if (_shared.ModelManager is { OwnsModel: true } running && await running.HasBusySlotsAsync())
                    return UiLanguage.Pick("文本模型仍在处理请求，请稍后保存。", "The text model is still handling a request. Save again later.");
            }
            if (switchingVideo && VideoPanel?.HasPendingWork == true)
                return UiLanguage.Pick("视频任务正在恢复或排队，请在任务结束后切换档案。", "Wait until pending video tasks finish before changing profiles.");
            if (!quickSwitch && fillChanged && _shared.HanhuaFillManager != null)
            {
                // A dedicated warm service must not be reused under the new name.
                if (!_shared.HanhuaFillManager.OwnsModel && await _shared.HanhuaFillManager.IsHealthyAsync())
                    return UiLanguage.Pick("填字服务由其他程序启动，请先在原程序中停止后再切换。", "Stop the external fill service in its app before switching.");
                var failure = await ReleaseOwnedModelForQuickSwitchAsync(QuickModelKind.HanhuaFill);
                if (failure != null) return failure;
            }
            if (switchingVideo && !quickSwitch && VideoPanel?.HasInitializedRuntime == true)
            {
                var failure = await ReleaseOwnedModelForQuickSwitchAsync(QuickModelKind.Video);
                if (failure != null) return failure;
            }
            _modelProfileStore.Save(candidateProfiles);
            SaveTextModelConfig(candidateModelConfig);
            _videoProfileStore!.Save(candidateVideoProfiles);
            _settingsStore.Save(candidate);
            _shared.Settings = candidate;
            if (previous.SelectedTextProfileId != candidate.SelectedTextProfileId || !CurrentAttachmentPolicy().AllowImage)
                _recentImage.Clear();
            if (_chatLog is not null) _chatLog.Enabled = candidate.SaveChatLogs;
            if (previous.UseMemos && !candidate.UseMemos)
            {
                await _shared.MemoryQueue.DrainAsync();
                await DisposeMemosAsync();
            }
            _shared.ModelConfig = candidateModelConfig;
            _shared.ModelProfiles = candidateProfiles;
            _shared.VideoProfiles = candidateVideoProfiles;
            if (VideoPanel is not null && switchingVideo)
            {
                // Media limits can change without changing the model or its parameter ranges.
                // Refresh the slots, but keep both explicit and inherited draft settings.
                var mediaOnly = (savedVideo with
                {
                    DisplayName = selectedVideo.DisplayName,
                    Media = selectedVideo.Media,
                    Workflow = savedVideo.EffectiveWorkflow
                }) == (selectedVideo with { Workflow = selectedVideo.EffectiveWorkflow });
                await VideoPanel.ResetProfileAsync(stopModel: false,
                    preserveDraftParameters: mediaOnly);
            }
            else if (previous.VideoGeneration != candidate.VideoGeneration)
                VideoPanel?.RefreshPresetSummary();
            SetModelSummary(VideoModelSummaryText, selectedVideo.DisplayName, selectedVideo.Service.BindHost, selectedVideo.Service.Port);
            ShowWorkspaceModel();
            RefreshModelSignal();
            ApplySessionSortMode(candidate.ResolveSessionSortMode());
            // Long-form toggles affect the continue / next-segment button immediately.
            if (!candidate.SegmentedLongForm)
            {
                foreach (var session in _sessions.Sessions)
                    session.LongFormPlan = null;
            }
            UpdateContinueButtonState();
            var requiresRestart = candidate.RequiresModelRestartComparedWith(previous);
            if (!requiresRestart)
            {
                var notice = candidate.DescribeSaveResult(previous, modelOwnedByWindow: false);
                if (previous.ResolveSessionSortMode() != candidate.ResolveSessionSortMode())
                    notice = UiLanguage.IsEnglish ? $"{notice} Session list: {SessionSortModes.DisplayName(candidate.ResolveSessionSortMode())}." : $"{notice} 会话列表：{SessionSortModes.DisplayName(candidate.ResolveSessionSortMode())}。";
                ShowBriefNotice(notice);
                return null;
            }

            if (_shared.ModelManager is { OwnedProcessId: int restartPid } previousManager)
            {
                SetNotice(UiLanguage.Pick("正在按新启动参数重启本窗口拥有的模型…", "Restarting the model owned by this window with the new launch settings…"), WarningText);
                long restarting = _noticeVersion;
                await ModelRestartTransaction.RunAsync(
                    stopPrevious: async () =>
                    {
                        if (!await previousManager.TryStopOwnedIdleAsync(restartPid, "settings_restart"))
                            throw new InvalidOperationException(UiLanguage.Pick("无法确认旧模型空闲，已停止切换。", "Could not confirm the previous model was idle."));
                        await previousManager.DisposeAsync();
                        _shared.ChatClient?.Dispose();
                        _shared.ModelManager = null;
                        _shared.ChatClient = null;
                    },
                    startCandidate: async () =>
                    {
                        CreateModelClients(candidate);
                        await InitializeModelAsync(throwOnFailure: true);
                    },
                    restorePersistentState: () =>
                    {
                        _shared.Settings = previous;
                        _shared.ModelConfig = previousModelConfig;
                        _shared.ModelProfiles = previousProfiles;
                        if (previousProfiles is not null) _modelProfileStore.Save(previousProfiles);
                        SaveTextModelConfig(previousModelConfig);
                        _settingsStore.Save(previous);
                        return Task.CompletedTask;
                    },
                    stopCandidate: async () =>
                    {
                        // If the final idle check failed, this is still the original service.
                        if (ReferenceEquals(_shared.ModelManager, previousManager)) return;
                        var candidateManager = _shared.ModelManager;
                        var candidateChatClient = _shared.ChatClient;
                        _shared.ModelManager = null;
                        _shared.ChatClient = null;
                        try
                        {
                            if (candidateManager is { OwnsModel: true })
                                await candidateManager.StopOwnedAsync("settings_restart_rollback");
                        }
                        finally
                        {
                            if (candidateManager is not null)
                                await candidateManager.DisposeAsync();
                            candidateChatClient?.Dispose();
                        }
                    },
                    startPrevious: async () =>
                    {
                        _shared.Settings = previous;
                        _shared.ModelConfig = previousModelConfig;
                        if (ReferenceEquals(_shared.ModelManager, previousManager)) return;
                        CreateModelClients(previous);
                        await InitializeModelAsync(throwOnFailure: true);
                    });
                if (!_disposed && restarting == _noticeVersion)
                    ShowConfirmation(candidate.DescribeSaveResult(previous, modelOwnedByWindow: true));
            }
            else if (previous.SelectedTextProfileId != candidate.SelectedTextProfileId &&
                     _shared.ChatModelState is not (ModelLifecycleState.Starting or ModelLifecycleState.Ready or ModelLifecycleState.Reused))
            {
                // A stopped manager still holds the previous executable, weights and port.
                // Rebind both clients now without bringing up a service.
                var oldManager = _shared.ModelManager;
                var oldClient = _shared.ChatClient;
                CreateModelClients(candidate);
                _shared.LastModelSessionId = null;
                _shared.ChatCloseFailed = false;
                UpdateTextModelStatus(ModelLifecycleState.NotStarted);
                oldClient?.Dispose();
                if (oldManager is not null) await oldManager.DisposeAsync();
                ShowBriefNotice(UiLanguage.Pick("模型已切换。", "Model switched."));
            }
            else
            {
                SetNotice(candidate.DescribeSaveResult(previous, modelOwnedByWindow: false), WarningText);
            }
            return null;
        }
        catch (Exception error)
        {
            _shared.Settings = previous;
            if (_chatLog is not null) _chatLog.Enabled = previous.SaveChatLogs;
            _shared.ModelConfig = previousModelConfig;
            _shared.ModelProfiles = previousProfiles;
            _shared.VideoProfiles = previousVideoProfiles;
            if (previousProfiles is not null && _modelProfileStore is not null)
            {
                try { _modelProfileStore.Save(previousProfiles); } catch { }
            }
            if (previousModelConfig is not null && _modelConfigStore is not null)
            {
                try { SaveTextModelConfig(previousModelConfig); } catch { }
            }
            if (previousVideoProfiles is not null && _videoProfileStore is not null)
            {
                try { _videoProfileStore.Save(previousVideoProfiles); } catch { }
            }
            try { _settingsStore.Save(previous); } catch { }
            if (error is ModelRestartException restartError)
            {
                var rollbackStatus = restartError.PreviousRuntimeRestored
                    ? UiLanguage.Pick("已恢复原设置和原模型运行状态", "Original settings and model runtime state were restored")
                    : UiLanguage.Pick("已恢复磁盘设置，模型运行状态仍需处理", "Disk settings were restored; model runtime state still needs attention");
                var message = UiLanguage.IsEnglish ? $"Could not apply settings; {rollbackStatus}: {restartError.ApplyError.Message}" : $"设置应用失败；{rollbackStatus}：{restartError.ApplyError.Message}";
                SetNotice(message, ErrorText);
                return message;
            }
            var restoreMessage = UiLanguage.IsEnglish ? $"Could not apply settings; original parameters were restored: {error.Message}" : $"设置应用失败，已恢复原参数：{error.Message}";
            SetNotice(restoreMessage, ErrorText);
            return restoreMessage;
        }
    }

    private void SaveTextModelConfig(ModelServiceConfig config)
    {
        if (_modelConfigStore is null || _shared.Paths is null)
            throw new InvalidOperationException(UiLanguage.Pick("模型服务配置尚未初始化。", "The model-service configuration is not initialized."));
        if (File.Exists(config.ResolveModelPath(_shared.Paths.ProjectRoot)))
            _modelConfigStore.Save(config);
        else
            _modelConfigStore.SaveForFirstUse(config);
    }

    private async Task InitializeModelAsync(bool throwOnFailure = false)
    {
        if (_shared.ModelManager is null) return;
        try
        {
            UpdateTextModelStatus(ModelLifecycleState.Starting);
            var availability = await _shared.ModelManager.EnsureAvailableAsync();
            UpdateTextModelStatus(availability.Reused ? ModelLifecycleState.Reused : ModelLifecycleState.Ready);
            InputBox.Focus(FocusState.Programmatic);
        }
        catch (Exception error)
        {
            UpdateTextModelStatus(ModelLifecycleState.Failed, error.Message);
            ShowModelError(UiLanguage.IsEnglish ? $"Could not start model: {error.Message}" : $"模型启动失败：{error.Message}");
            if (throwOnFailure) throw;
        }
    }

    private async Task RestoreInterruptedVideoWorkAsync()
    {
        try
        {
            await VideoPanel.RestoreInterruptedWorkAsync();
        }
        catch (Exception error)
        {
            VideoPanel.ShowWorkspaceNotice(UiLanguage.IsEnglish ? $"Could not restore video work: {error.Message}" : $"恢复视频任务失败：{error.Message}");
        }
    }

    private void ApplyStartupPage()
    {
        var page = StartupPageSelection.Resolve(
            _shared.Settings.StartupPage,
            HanhuaPanel?.HasInterruptedWork == true,
            VideoPanel?.HasInterruptedWork == true);
        ApplyWorkspaceVisibility(page);
        if (SelectedWorkspace is null) OpenSettings(SettingsSectionKind.General);
    }

    private async Task ApplyStartupModelSelectionAsync(long startupNoticeVersion)
    {
        // A fallback value is not the user's permission to start a model.
        if (_settingsStore?.ReadPending == true) return;
        var plan = StartupModelPlan.Resolve(_shared.Settings.StartupModel);
        switch (plan.Mode)
        {
            case StartupModelSelection.Video:
                if (plan.StartVideoModel) await StartVideoModelAsync();
                break;
            case StartupModelSelection.None:
                if (ShowingChatApi) break;
                var textServiceAvailable = _shared.ModelManager is not null && await _shared.ModelManager.IsHealthyAsync();
                // The composer is usable before this health probe returns. Its late
                // idle status must not erase a newer missing-file or send notice.
                if (_disposed || startupNoticeVersion != _noticeVersion || _shared.Generations.Count > 0) break;
                if (textServiceAvailable)
                {
                    UpdateTextModelStatus(ModelLifecycleState.Reused);
                    SetNotice(StartupModelPlan.ChatNoticeForTextServiceAvailability(true), MutedText);
                }
                else
                    SetNotice(UiWorkspaceText.For(AppearanceController.Current, "chat").Idle, MutedText);
                break;
            default:
                if (plan.StartTextModel) await StartTextModelAsync();
                break;
        }
    }

    private async Task PrepareForVideoAsync(CancellationToken cancellationToken)
    {
        if (_shared.ApplyingSettings)
            throw new InvalidOperationException(UiLanguage.Pick("正在应用模型设置，请稍后生成。", "Applying model settings. Please try again shortly."));
        var hanhuaBusy = HanhuaArbitration.RefuseVideo(HanhuaPanel?.IsBusy == true);
        if (hanhuaBusy is not null)
            throw new InvalidOperationException(hanhuaBusy);
        if (_shared.Generations.Count > 0)
            throw new InvalidOperationException(UiLanguage.Pick("仍有聊天回复正在生成，请先在对应会话停止后再生成视频。", "A chat reply is still generating. Stop it in its session before generating video."));
        if (_shared.VideoProfiles is { } profiles)
            ValidateVideoLaunch(profiles.Resolve(_shared.Settings.SelectedVideoProfileId));
        await PrepareForLocalModelAsync(Resident.Video, cancellationToken);
    }

    private Microsoft.Windows.Storage.Pickers.FolderPicker CreateModelFolderPicker(string commitButtonText)
    {
        if (HostWindow is not MainWindow window)
            throw new InvalidOperationException(UiLanguage.Pick("无法取得 Local AI 主窗口，目录选择器未打开。", "Could not access the Local AI main window, so the folder picker did not open."));
        return new Microsoft.Windows.Storage.Pickers.FolderPicker(window.AppWindowId) { CommitButtonText = commitButtonText };
    }

    private Microsoft.Windows.Storage.Pickers.FileOpenPicker CreateSettingsFilePicker(string extension)
    {
        if (HostWindow is not MainWindow window)
            throw new InvalidOperationException(UiLanguage.Pick("无法取得 Local AI 主窗口，文件选择器未打开。", "Could not access the Local AI main window to open the file picker."));
        var picker = new Microsoft.Windows.Storage.Pickers.FileOpenPicker(window.AppWindowId)
        {
            SuggestedStartLocation = Microsoft.Windows.Storage.Pickers.PickerLocationId.ComputerFolder,
            ViewMode = Microsoft.Windows.Storage.Pickers.PickerViewMode.List,
        };
        picker.FileTypeFilter.Add(extension);
        return picker;
    }

    private async Task ImportTextModelAsync()
    {
        if (_shared.Paths is null || _modelProfileStore is null || _shared.ModelProfiles is null || SettingsPanel.CurrentTextProfile is null)
            return;
        // The picker belongs to Settings. Preserve any existing chat warning or recovery action.
        SettingsPanel.SetModelOperationStatus(video: false, UiLanguage.Pick("正在选择 GGUF 文件…", "Selecting GGUF file…"), busy: true);
        try
        {
            var file = await CreateSettingsFilePicker(".gguf").PickSingleFileAsync();
            if (file is null)
            {
                SettingsPanel.SetModelOperationStatus(false, UiLanguage.Pick("未选择模型文件；当前草稿已保留。", "No model file selected; your draft is kept."), false);
                return;
            }
            var returnToDraft = _returnToChatAfterTextModelImport && !SettingsPanel.IsDirty();
            SettingsPanel.StageTextImport(file.Path);
            SettingsPanel.SetModelOperationStatus(false, UiLanguage.Pick("已添加到草稿。保存后切换模型，运行中的模型可能重启。", "Added to the draft. Saving switches models and may restart the running model."), false);
            if (returnToDraft)
            {
                _focusChatDraftAfterSettingsClose = true;
                SettingsPanel.SaveFirstModel();
            }
        }
        catch (Exception error)
        {
            SettingsPanel.SetModelOperationStatus(false, UiLanguage.IsEnglish ? $"Not imported: {error.Message}" : $"未导入：{error.Message}", false);
        }
    }

    private void OpenVideoModelImport()
    {
        OpenSettings(SettingsSectionKind.Video);
        SettingsPanel.ShowVideoModelImport(UiLanguage.Pick(
            "先选择包含 main.py 和 .venv\\Scripts\\python.exe 的 ComfyUI 根目录。",
            "Choose the ComfyUI root containing main.py and .venv\\Scripts\\python.exe."));
    }

    private async Task ImportVideoModelAsync()
    {
        if (_videoProfileStore is null || _shared.VideoProfiles is null || _settingsStore is null || SettingsPanel.CurrentVideoProfile is null)
            return;
        EnsureVideoPanel();
        SettingsPanel.SetModelOperationStatus(video: true, UiLanguage.Pick("正在选择 ComfyUI 根目录…", "Selecting ComfyUI root folder…"), busy: true);
        try
        {
            var picker = CreateModelFolderPicker(UiLanguage.Pick("导入兼容视频模型", "Import compatible video model"));
            var folder = await picker.PickSingleFolderAsync();
            if (folder is null) { SettingsPanel.SetModelOperationStatus(true, UiLanguage.Pick("已取消目录选择。", "Folder selection cancelled."), false); return; }
            SettingsPanel.StageVideoImport(folder.Path);
            SettingsPanel.SetModelOperationStatus(true, UiLanguage.Pick("已添加到草稿。保存后切换模型。首次生成前会校验工作流节点。", "Added to the draft. Save to switch models. Workflow nodes are verified before generation."), false);
        }
        catch (Exception error) { SettingsPanel.SetModelOperationStatus(true, UiLanguage.IsEnglish ? $"Not imported: {error.Message}" : $"未导入：{error.Message}", false); }
    }

    private async Task StartTextModelAsync()
    {
        if (!EnsureTextModelCanStart()) return;
        if (HanhuaPanel?.IsBusy == true)
        {
            SetNotice(UiLanguage.Pick("汉化正在占用 GPU，请等它结束或取消后再启动文本模型。", "Translation is using the GPU. Wait for it to finish or cancel it before starting the text model."), WarningText);
            return;
        }
        _shared.ChatCloseFailed = false;
        UpdateTextModelStatus(ModelLifecycleState.Starting);
        try
        {
            await PrepareForLocalModelAsync(Resident.Chat);
            await InitializeModelAsync();
        }
        catch (Exception error)
        {
            // Releasing another service can fail before initialization starts.
            UpdateTextModelStatus(ModelLifecycleState.Failed, error.Message);
            ShowModelError(UiLanguage.IsEnglish ? $"Could not start model: {error.Message}" : $"模型启动失败：{error.Message}");
        }
    }

    private async Task ReleaseTextModelAsync()
    {
        if (_shared.Generations.Count > 0 || HanhuaPanel?.IsBusy == true || VideoPanel?.IsGenerating == true)
        {
            SetNotice(UiLanguage.Pick("当前有任务正在使用模型，请等任务结束或先取消后再关闭模型。", "A task is using the model. Wait for it to finish or cancel it before stopping the model."), WarningText);
            return;
        }
        _shared.ChatCloseFailed = false;
        UpdateTextModelStatus(ModelLifecycleState.Starting, UiLanguage.Pick("正在关闭", "Closing"));
        try
        {
            if (_shared.ModelManager is not null)
            {
                if (await _shared.ModelManager.HasBusySlotsAsync())
                    throw new InvalidOperationException(UiLanguage.Pick("聊天模型仍有请求或无法确认空闲，未执行关闭。", "The chat model still has active slots, or its idle state could not be confirmed, so it was not stopped."));
                await _shared.ModelManager.StopServiceAsync();
                if (await _shared.ModelManager.IsHealthyAsync())
                    throw new InvalidOperationException(UiLanguage.Pick("服务仍在运行。它不属于当前模型档案或拒绝关闭，请在对应程序中停止它。", "The service is still running. It does not belong to the current model profile or refused to stop; stop it in the owning program."));
            }
            _shared.LastModelSessionId = null;
            ClearRequestPrefix();
            _recentImage.Clear();
            if (IsHanhuaFillSharedWithChat())
                _shared.HanhuaFillModelState = ModelLifecycleState.Released;
            UpdateTextModelStatus(ModelLifecycleState.Released);
        }
        catch (Exception error)
        {
            _shared.ChatCloseFailed = true;
            UpdateTextModelStatus(ModelLifecycleState.Failed, UiLanguage.IsEnglish ? $"Close failed: {error.Message}" : $"关闭失败：{error.Message}");
        }
    }

    private bool OpenTextModelImportIfModelFileIsMissing()
    {
        if (!IsTextModelFileMissing())
            return false;

        var message = UiLanguage.Pick(
            "先选择下载好的 GGUF 文本模型文件，再启动或发送第一条消息。",
            "Choose a downloaded GGUF text model file before starting it or sending your first message.");
        _returnToChatAfterTextModelImport = SelectedWorkspace == ChatModeItem;
        OpenSettings(SettingsSectionKind.Text, message);
        SetNotice(message, WarningText);
        return true;
    }

    private bool EnsureTextModelCanStart()
    {
        if (OpenTextModelImportIfModelFileIsMissing()) return false;
        if (_shared.Paths is null || _shared.ModelConfig is null)
        {
            SetNotice(UiLanguage.Pick("文本模型配置尚未初始化。", "The text-model configuration is not initialized."), ErrorText);
            return false;
        }
        var errors = _shared.ModelConfig.Validate(checkFiles: true, projectRoot: _shared.Paths.ProjectRoot);
        if (errors.Count == 0) return true;
        var message = string.Join("；", errors);
        UpdateTextModelStatus(ModelLifecycleState.Failed, message);
        ShowModelError(UiLanguage.IsEnglish ? $"Text-model configuration is not usable: {message}" : $"文本模型配置不可用：{message}");
        return false;
    }

    private bool IsTextModelFileMissing()
        => _shared.Paths is not null
            && _shared.ModelConfig is not null
            && !File.Exists(_shared.ModelConfig.ResolveModelPath(_shared.Paths.ProjectRoot));

    private async Task ReleaseHanhuaFillModelAsync()
    {
        if (HanhuaPanel is null) return;
        if (HanhuaPanel.IsBusy || _shared.Generations.Count > 0 || VideoPanel?.IsGenerating == true)
        {
            HanhuaPanel.ShowWorkspaceNotice(UiLanguage.Pick("当前有任务正在使用模型，请等任务结束或先取消后再关闭模型。", "A task is using the model. Wait for it to finish or cancel it before stopping the model."));
            return;
        }

        _shared.HanhuaCloseFailed = false;
        UpdateTextModelStatus(ModelLifecycleState.Starting, UiLanguage.Pick("正在关闭", "Closing"), "填字");
        try
        {
            var sharedWithChat = IsHanhuaFillSharedWithChat();
            var manager = sharedWithChat ? _shared.ModelManager : _shared.HanhuaFillManager;
            if (manager is null)
                throw new InvalidOperationException(UiLanguage.Pick("独立填字模型尚未初始化，未回退关闭聊天模型。", "The dedicated fill model is not initialized, so the chat model was not stopped as a fallback."));
            if (await manager.HasBusySlotsAsync())
                throw new InvalidOperationException(UiLanguage.Pick("填字模型仍有请求或无法确认空闲，未执行关闭。", "The fill model still has active slots, or its idle state could not be confirmed, so it was not stopped."));
            await manager.StopServiceAsync();
            if (await manager.IsHealthyAsync())
                throw new InvalidOperationException(UiLanguage.Pick("服务仍在运行。它不属于当前填字模型档案或拒绝关闭，请在对应程序中停止它。", "The service is still running. It does not belong to the current fill-model profile or refused to stop; stop it in the owning program."));
            if (_shared.HanhuaFillManager is not null)
            {
                await _shared.HanhuaFillManager.DisposeAsync();
                _shared.HanhuaFillManager = null;
            }
            _shared.LastModelSessionId = null;
            ClearRequestPrefix();
            if (sharedWithChat)
            {
                _recentImage.Clear();
                _shared.ChatModelState = ModelLifecycleState.Released;
            }
            UpdateTextModelStatus(ModelLifecycleState.Released, role: "填字");
        }
        catch (Exception error)
        {
            _shared.HanhuaCloseFailed = true;
            UpdateTextModelStatus(ModelLifecycleState.Failed, UiLanguage.IsEnglish ? $"Close failed: {error.Message}" : $"关闭失败：{error.Message}", "填字");
            HanhuaPanel.ShowWorkspaceNotice(UiLanguage.IsEnglish ? $"Could not stop fill model: {error.Message}" : $"填字模型关闭失败：{error.Message}", modelError: true);
        }
    }

    private async Task StartVideoModelAsync()
    {
        EnsureVideoPanel();
        _shared.VideoCloseFailed = false;
        try { await VideoPanel.StartModelAsync(); }
        catch (Exception error) { VideoPanel.ShowWorkspaceNotice(UiLanguage.IsEnglish ? $"Could not start video model: {error.Message}" : $"视频模型启动失败：{error.Message}", modelError: true); }
    }

    private async Task ReleaseVideoModelAsync()
    {
        EnsureVideoPanel();
        if (VideoPanel.IsGenerating)
        {
            VideoPanel.ShowWorkspaceNotice(UiLanguage.Pick("视频正在生成，请等待完成或先取消后再关闭模型。", "Video is generating. Wait for it to finish or cancel it before stopping the model."));
            return;
        }
        _shared.VideoCloseFailed = false;
        UpdateVideoModelStatus(new(ModelLifecycleState.Starting, UiLanguage.Pick("正在关闭", "Closing")));
        try { await VideoPanel.StopModelServiceAsync(); }
        catch (Exception error)
        {
            _shared.VideoCloseFailed = true;
            UpdateVideoModelStatus(new(ModelLifecycleState.Failed, UiLanguage.IsEnglish ? $"Close failed: {error.Message}" : $"关闭失败：{error.Message}"));
        }
    }

    private void AppendModelCommands(MenuFlyout menu, QuickModelKind kind)
    {
        if (menu.Items.Count > 0) menu.Items.Add(new MenuFlyoutSeparator());
        if (!IsCloudGameHanhua())
        {
            var command = CurrentModelCommand(kind);
            var enabled = CanManageModel(command);
            var action = new MenuFlyoutItem { Text = command.Label, IsEnabled = enabled };
            AutomationProperties.SetAutomationId(action, "QuickModel_Action");
            action.Click += async (_, _) => await RunModelCommandAsync(command);
            menu.Items.Add(action);
            if (kind == QuickModelKind.Video && command.Ready && VideoPanel?.OwnsModel == true)
            {
                var unload = new MenuFlyoutItem { Text = UiLanguage.Pick("释放显存", "Free video memory"), IsEnabled = enabled };
                AutomationProperties.SetAutomationId(unload, "QuickModel_FreeVideo");
                unload.Click += async (_, _) => await RunModelCommandAsync(command, freeMemory: true);
                menu.Items.Add(unload);
            }
        }
        var settings = new MenuFlyoutItem { Text = UiLanguage.Pick("模型设置", "Model settings"), Icon = new FontIcon { Glyph = "\uE713" } };
        AutomationProperties.SetAutomationId(settings, "QuickModel_Settings");
        settings.Click += ComposerModel_Click;
        menu.Items.Add(settings);
    }

    private bool CanManageModel(ModelCommand command)
        => !command.Busy && !_shared.ApplyingSettings && !_handoffInProgress && !LocalImageRunning
           && !_shared.TextModelPageActionInFlight && !_shared.VideoModelPageActionInFlight
           && _shared.ChatModelState != ModelLifecycleState.Starting && _shared.VideoModelState != ModelLifecycleState.Starting
           && _shared.HanhuaFillModelState != ModelLifecycleState.Starting
           && _shared.Generations.Count == 0 && !_shared.ChatQueue.Items.Any()
           && HanhuaPanel?.IsBusy != true && VideoPanel?.HasPendingWork != true && VideoPanel?.IsGenerating != true;

    private async Task RunModelCommandAsync(ModelCommand command, bool freeMemory = false)
    {
        // A flyout can outlive a profile or service change. Never turn a
        // stale preload into a stop, or act on another workspace's service.
        if (IsCloudGameHanhua() || command.Kind != CurrentModelKind || command != CurrentModelCommand(command.Kind)
            || !CanManageModel(command)) return;
        if (!command.Ready && ModelConflict(ConflictsFor(ServiceFor(command.Kind))) is { } conflict)
        {
            ShowQuickModelError(conflict);
            return;
        }
        if (command.Kind == QuickModelKind.Video)
        {
            _shared.VideoModelPageActionInFlight = true;
            try
            {
                if (freeMemory) await VideoPanel!.FreeVideoMemoryAsync();
                else if (command.Ready) await ReleaseVideoModelAsync();
                else await StartVideoModelAsync();
            }
            catch (Exception error)
            {
                if (SelectedWorkspace == VideoModeItem) ShowQuickModelError(error.Message);
                else VideoPanel?.ShowWorkspaceNotice(error.Message);
            }
            finally { _shared.VideoModelPageActionInFlight = false; RefreshModelLock(); }
            return;
        }

        _shared.TextModelPageActionInFlight = true;
        try
        {
            if (command.Kind == QuickModelKind.Text)
            {
                if (command.Ready) await ReleaseTextModelAsync();
                else await StartTextModelAsync();
            }
            else if (command.Ready) await ReleaseHanhuaFillModelAsync();
            else
            {
                _shared.HanhuaCloseFailed = false;
                UpdateTextModelStatus(ModelLifecycleState.Starting, role: "填字");
                try
                {
                    await EnsureHanhuaFillModelAsync(CancellationToken.None, reportManualStart: true);
                }
                catch (Exception error)
                {
                    UpdateTextModelStatus(ModelLifecycleState.Failed, error.Message, "填字");
                    HanhuaPanel?.ShowWorkspaceNotice(UiLanguage.IsEnglish ? $"Could not start fill model: {error.Message}" : $"填字模型启动失败：{error.Message}", modelError: true);
                }
            }
        }
        finally { _shared.TextModelPageActionInFlight = false; RefreshModelLock(); }
    }

    private void ShowWorkspaceModel()
    {
        if (TextModelSummaryText is null || _shared.ModelProfiles is null || _shared.ModelConfig is null) return;
        if (CurrentApiArea is { } area && area is WorkspaceKind.Video or WorkspaceKind.Hanhua && _shared.Paths != null
            && CurrentApiScope(area) is { } scope)
        {
            var display = SelectedWorkspace == VideoModeItem ? VideoModelSummaryText : TextModelSummaryText;
            display.Text = WorkspaceApiLabel(area, scope);
            ToolTipService.SetToolTip(display,null);
            AutomationProperties.SetHelpText(display, display.Text);
            return;
        }
        if (SelectedWorkspace == VideoModeItem && _shared.VideoProfiles != null)
        {
            var videoProfile = _shared.VideoProfiles.Resolve(_shared.Settings.SelectedVideoProfileId);
            SetModelSummary(VideoModelSummaryText, videoProfile.DisplayName, videoProfile.Service.BindHost, videoProfile.Service.Port);
            return;
        }
        if (ShowingChatApi)
        {
            TextModelSummaryText.Text = SelectedChatApi is { } profile ? $"API  {CurrentApiLabel(profile)}"
                : UiLanguage.Pick("API  请重新选择", "API  Select connection");
            ToolTipService.SetToolTip(TextModelSummaryText, null);
            AutomationProperties.SetHelpText(TextModelSummaryText, ChatApiHelp);
            return;
        }
        if (SelectedWorkspace == HanhuaModeItem)
        {
            if (IsCloudGameHanhua())
            {
                TextModelSummaryText.Text = UiLanguage.Pick("云端翻译", "Cloud translation");
                ToolTipService.SetToolTip(TextModelSummaryText, null);
                AutomationProperties.SetHelpText(TextModelSummaryText, CloudModelHelp);
                return;
            }
            var fill = _shared.ModelProfiles.FindHanhuaFillProfile(_shared.Settings.HanhuaFillProfileId);
            // An absent fill override follows the active chat profile.
            fill ??= _shared.ModelProfiles.Resolve(_shared.Settings.SelectedTextProfileId);
            SetModelSummary(TextModelSummaryText, fill.DisplayName, fill.Service.BindHost, fill.Service.Port);
            return;
        }
        var textProfile = _shared.ModelProfiles.Resolve(_shared.Settings.SelectedTextProfileId);
        SetModelSummary(TextModelSummaryText, textProfile.DisplayName, _shared.ModelConfig.BindHost, _shared.ModelConfig.Port);
    }

    private static void SetModelSummary(TextBlock summary, string name, string host, int port)
    {
        summary.Text = name;
        var detail = UiLanguage.IsEnglish ? $"{name}\nService address {host}:{port}" : $"{name}\n服务地址 {host}:{port}";
        // One tooltip on the whole selector, including the text and the icon.
        ToolTipService.SetToolTip(summary, null);
        AutomationProperties.SetHelpText(summary, detail);
    }

    private long? _modelErrorVersion;
    private bool _chatClosing, _fillClosing;

    private void ShowModelError(string message)
    {
        SetNotice(message, ErrorText);
        _modelErrorVersion = _noticeVersion;
    }

    private void UpdateTextModelStatus(ModelLifecycleState state, string? detail = null, string role = "聊天")
    {
        bool shared = IsHanhuaFillSharedWithChat();
        // A retry clears only its own error. A later task, edit or warning wins.
        if (state is ModelLifecycleState.Ready or ModelLifecycleState.Reused or ModelLifecycleState.Released)
        {
            if ((shared || role == "聊天") && _modelErrorVersion == _noticeVersion)
                SetNotice(UiWorkspaceText.For(AppearanceController.Current, "chat").Idle, MutedText);
            if (shared || role == "填字") HanhuaPanel?.ClearModelError();
        }
        if (state != ModelLifecycleState.Starting || detail is not null)
        {
            var closing = state == ModelLifecycleState.Starting &&
                (detail == UiLanguage.Pick("正在释放", "Releasing") || detail == UiLanguage.Pick("正在关闭", "Closing"));
            if (shared || role == "聊天") _chatClosing = closing;
            if (shared || role == "填字") _fillClosing = closing;
        }
        if (shared)
        {
            _shared.ChatModelState = _shared.HanhuaFillModelState = state;
            if (role == "聊天") _shared.HanhuaCloseFailed = _shared.ChatCloseFailed;
            else _shared.ChatCloseFailed = _shared.HanhuaCloseFailed;
        }
        else if (role == "聊天")
        {
            _shared.ChatModelState = state;
        }
        else if (role == "填字") _shared.HanhuaFillModelState = state;
        if (shared) role = SelectedWorkspace == HanhuaModeItem ? "填字" : "聊天";
        RenderTextModelStatus(state, detail, role);
    }

    private void RenderTextModelStatus(ModelLifecycleState state, string? detail, string role)
    {
        if (ComposerModelButton is null) return;
        var kind = role == "填字" ? QuickModelKind.HanhuaFill : QuickModelKind.Text;
        if (kind == QuickModelKind.Text)
            _textModelMissing = IsTextModelFileMissing();
        var command = CurrentModelCommand(kind);
        SettingsPanel.SetTextServiceState(_shared.ChatModelState);
        if (kind == QuickModelKind.Text || IsHanhuaFillSharedWithChat())
            SettingsPanel.SetModelOperationStatus(false, ModelOperationDetail(command.Status, detail), command.Busy);
        if (kind != CurrentModelKind) { RefreshModelLock(); return; }
        ShowStudioModelStatus(command, detail);
        UpdateChatNoticeVisibility();
        RefreshModelSignal();
    }

    private static string ModelOperationDetail(string status, string? detail)
        => detail is null ? status : UiLanguage.IsEnglish ? $"{status}: {detail}" : $"{status}：{detail}";

    private bool IsCloudGameHanhua()
        => SelectedWorkspace == HanhuaModeItem
           && (IsStudioHome && _welcomeHanhuaSession == HanhuaPanel.ActiveSession.Id ? _welcomeKind : HanhuaPanel.CurrentKind) == HanhuaKind.Game
           && HanhuaPanel.CurrentEngine == HanhuaEngine.Aliyun;

    private bool IsHanhuaFillSharedWithChat()
    {
        var fillProfile = _shared.ModelProfiles?.FindHanhuaFillProfile(_shared.Settings.HanhuaFillProfileId);
        return fillProfile is null
            || (_shared.ModelConfig is not null
                && _shared.ModelManager is not null
                && string.Equals(_shared.ModelConfig.ModelPath, fillProfile.Service.ModelPath, StringComparison.OrdinalIgnoreCase));
    }

    private void RefreshHanhuaModelChrome()
    {
        if (TextModelSummaryText is null || ComposerModelButton is null) return;
        ShowWorkspaceModel();
        if (IsCloudGameHanhua())
        {
            RefreshModelSignal();
            return;
        }

        UpdateTextModelStatus(_shared.HanhuaFillModelState, role: "填字");
    }

    private void UpdateVideoModelStatus(ModelLifecycleUpdate update)
    {
        _shared.VideoModelState = update.State;
        if (update.State is ModelLifecycleState.Ready or ModelLifecycleState.Reused or ModelLifecycleState.Released)
            VideoPanel?.ClearModelError();
        _videoClosing = update.State == ModelLifecycleState.Starting && update.Detail == UiLanguage.Pick("正在关闭", "Closing");
        var command = CurrentModelCommand(QuickModelKind.Video);
        if (SelectedWorkspace == VideoModeItem) RefreshModelSignal();
        else RefreshModelLock();
        ShowStudioModelStatus(command, update.Detail);
        SettingsPanel.SetModelOperationStatus(true, ModelOperationDetail(command.Status, update.Detail), command.Busy);
    }

    private async void SendButton_Click(object sender, RoutedEventArgs e)
    {
        if (IsActiveSessionGenerating())
        {
            try { ActiveGeneration?.Cts.Cancel(); } catch { }
            SetNotice(UiLanguage.Pick("正在停止当前会话的生成…", "Stopping generation in the current session…"), WarningText);
            return;
        }

        if (CancelActiveChatQueue())
            return;

        await SendAsync();
    }

    private async void ContinueButton_Click(object sender, RoutedEventArgs e)
    {
        if (IsActiveSessionGenerating()) return;

        // Prefer planned long-form next segment over prefill continue when both apply.
        var plan = _sessions.Active.LongFormPlan;
        if (!ChatUsesApi && _shared.Settings.SegmentedLongForm
            && LongFormPlanner.CanContinueNextSegment(plan, _history))
        {
            await SendAsync(isSegmentContinue: true);
            return;
        }

        if (!ConversationExport.CanContinue(_history, _lastFinishReason))
        {
            SetNotice(UiLanguage.Pick("当前没有可继续的回复。", "There is no response to continue."), WarningText);
            UpdateContinueButtonState();
            return;
        }

        // Local models use prefill. A compatible API gets a follow-up within the same connection.
        await SendAsync(isContinuation: true);
    }

    private void PrepareSettingsWhenIdle()
    {
        // Work on the existing UI thread, yielding between sections. A delayed low
        // priority callback must recheck input, visibility and the foreground open.
        long resumeAt = 0;
        var timer = DispatcherQueue.CreateTimer();
        timer.IsRepeating = false;
        timer.Interval = TimeSpan.FromMilliseconds(48);
        timer.Tick += OnTick;
        PreviewKeyDown += Pause;
        InputBox.TextChanged += Pause;
        timer.Start();

        void Pause(object sender, RoutedEventArgs args) => resumeAt = Environment.TickCount64 + 250;

        void OnTick(Microsoft.UI.Dispatching.DispatcherQueueTimer sender, object args)
        {
            if (!DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, PrepareNext))
                Complete();
        }

        void Complete()
        {
            timer.Tick -= OnTick;
            PreviewKeyDown -= Pause;
            InputBox.TextChanged -= Pause;
        }

        void PrepareNext()
        {
            if (_disposed || !IsLoaded || SettingsPanel.ContentPrepared)
            {
                Complete();
                return;
            }
            var remainder = resumeAt - Environment.TickCount64;
            if (!App.IsPresented || remainder > 0)
            {
                timer.Interval = TimeSpan.FromMilliseconds(Math.Max(48, remainder));
                timer.Start();
                return;
            }
            SettingsPanel.PrepareNextPart();
            if (SettingsPanel.ContentPrepared)
            {
                Complete();
                return;
            }
            // A one-shot timer yields to layout and input before the next low-priority item.
            timer.Interval = TimeSpan.FromMilliseconds(1);
            timer.Start();
        }
    }

    private static bool ControlDown => InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Control).HasFlag(CoreVirtualKeyStates.Down);

    private void EndChatPreviewOnEdit(TextBox box)
    {
        // An edit can return to the recalled text before the next draft save.
        if (_chatBrowse is { } browse && !browse.IsPreview(_sessions.Active.Id, box.Text))
            _chatBrowse = null;
    }

    private async void InputBox_PreviewKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (sender is not TextBox input) return;
        var shift = InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Shift)
            .HasFlag(CoreVirtualKeyStates.Down);

        if (!shift && e.Key is VirtualKey.Up or VirtualKey.Down
            && !InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Control).HasFlag(CoreVirtualKeyStates.Down)
            && !InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Menu).HasFlag(CoreVirtualKeyStates.Down)
            && ComposerTextBoxLayout.CanRecall(input, e.Key == VirtualKey.Down
                && _chatBrowse?.IsPreview(_sessions.Active.Id, input.Text) == true))
        {
            e.Handled = true;
            if (_chatBrowse is null && e.Key == VirtualKey.Down) return;
            var browse = _chatBrowse ??= _inputHistory.StartBrowse("\r");
            input.Text = browse.Browse(_sessions.Active.Id, input.Text, e.Key == VirtualKey.Up);
            if (!browse.IsPreview(_sessions.Active.Id, input.Text)) _chatBrowse = null;
            input.SelectionStart = input.Text.Length;
            return;
        }

        var enterAction = ChatInteractionPolicy.ResolveEnter(e.Key == VirtualKey.Enter, shift, ControlDown, _reading.Workspaces.ChatCtrlEnter);
        if (enterAction == ComposerKeyAction.Send)
        {
            e.Handled = true;
            if (IsActiveSessionGenerating()) return;
            await SendAsync();
        }
    }

    private string? _chatDetailId;
    private bool IsChatDraftDetails => _chatDetailId is not null && _sessions.Sessions.Count > 0 && _sessions.Active.Id == _chatDetailId
        && TranscriptItems.Count == 0;
    private bool IsChatHome => SelectedWorkspace == ChatModeItem && TranscriptItems.Count == 0 && !IsChatDraftDetails;

    private void DraftDetails_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        // Keep the reading column still as the draft grows or shrinks.
        if (sender is ScrollViewer { Content: FrameworkElement body })
            body.Width = Math.Clamp(e.NewSize.Width - 32, 0, 840);
    }

    private void RefreshChatDraftDetails()
    {
        if (!IsChatDraftDetails) return;
        var session = _sessions.Active;
        ChatDraftHeading.Text = UiLanguage.Pick("对话草稿（未发送）", "Draft (not sent)");
        ChatDraftBodyText.Text = string.IsNullOrWhiteSpace(InputBox.Text)
            ? UiLanguage.Pick("可在下方继续写消息。", "Continue writing your message below.") : InputBox.Text;
        var context = _attachmentPaths.Select(path => AttachmentLabel(path, _attachmentPaths)).ToList();
        if (session.DraftReference is { } selection)
            context.Insert(0, UiLanguage.Pick("引用  ", "Quote  ") + (selection.Title ?? selection.Excerpt));
        if (session.Manuscript is { HasWork: true }) context.Add(UiLanguage.Pick("当前稿", "Manuscript"));
        if (session.TaskProgress is { IsEmpty: false } progress) context.Add(progress.Summary);
        ChatDraftSummary.Text = string.Join(Environment.NewLine, context);
        ChatDraftSummary.Visibility = context.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
    }

    private void OpenCurrentChatDraft()
    {
        if (TranscriptItems.Count != 0 || !HasLandingDraft()) return;
        _chatDetailId = _sessions.Active.Id;
        UpdateChatEmptyState();
    }

    private void UpdateChatEmptyState()
    {
        var empty = TranscriptItems.Count == 0;
        ChatIntroduction.Visibility = empty && !IsChatDraftDetails ? Visibility.Visible : Visibility.Collapsed;
        ChatDraftDetails.Visibility = IsChatDraftDetails ? Visibility.Visible : Visibility.Collapsed;
        RefreshChatDraftDetails();
        TranscriptList.Visibility = empty ? Visibility.Collapsed : Visibility.Visible;
        if (empty) ClearTranscriptQuestionNavigator();
        RefreshTranscriptQuestionNavigatorChrome();
        UpdateChatNoticeVisibility();
        UpdateChatLandingLayout();
    }

    private void ExpandChatInputButton_Click(object sender, RoutedEventArgs e)
        => ShowExpandedEditor(ExpandedEditorMode.Chat, UiLanguage.Pick("编辑消息", "Edit message"), InputBox.Text, ChatSendLabel);

    private void ShowVideoExpandedText(string title, string text, bool readOnly)
        => ShowExpandedEditor(readOnly ? ExpandedEditorMode.ReadOnly : ExpandedEditorMode.Video, title, text, readOnly ? UiLanguage.Pick("关闭", "Close") : UiWorkspaceText.ActionLabel("video"));

    private void ShowExpandedEditor(ExpandedEditorMode mode, string title, string text, string actionLabel, FrameworkElement? returnFocus = null)
    {
        if (ExpandedEditorContent is null)
        {
            _ = FindName(nameof(ExpandedEditorContent));
            ExpandedEditorText.TextChanging += (box, _) =>
            {
                if (IsChatEditorExpanded) EndChatPreviewOnEdit(box);
            };
            ExpandedEditorText.TextChanged += (_, _) =>
            {
                if (!_disposed && IsChatEditorExpanded) ScheduleChatDraftSave();
                UpdateExpandedMentions();
                UpdateExpandedShot();
                RefreshExpandedImageAction();
            };
            ExpandedEditorText.SelectionChanged += (_, _) =>
            {
                UpdateExpandedMentions();
                UpdateExpandedCopyLabel();
            };
            ExpandedEditorCopyButton.CopyTextProvider = () => ExpandedEditorText.SelectionLength > 0
                ? ExpandedEditorText.SelectedText : ExpandedEditorText.Text;
        }
        var source = mode == ExpandedEditorMode.Chat ? InputBox
            : mode == ExpandedEditorMode.VideoHome ? StudioPrompt
            : mode == ExpandedEditorMode.Video ? VideoPanel.EditablePrompt
            : mode == ExpandedEditorMode.Image ? ImagePrompt : null;
        var start = source?.SelectionStart ?? (mode == ExpandedEditorMode.ReadOnly ? 0 : text.Length);
        var length = source?.SelectionLength ?? 0;
        _expandedEditorReturnFocus = returnFocus;
        _expandedEditorMode = mode;
        ExpandedEditorTitle.Text = title;
        ExpandedEditorText.Text = text;
        ExpandedEditorText.IsReadOnly = mode == ExpandedEditorMode.ReadOnly;
        // The same text box also presents selectable replies, files and error details.
        var focusBrush = (SolidColorBrush)ExpandedEditorText.Resources["TextControlBorderBrushFocused"];
        var focusKey = ExpandedEditorText.IsReadOnly ? "StrongBorderBrush" : "AccentBrush";
        focusBrush.Color = ((SolidColorBrush)Application.Current.Resources[focusKey]).Color;
        ExpandedEditorHint.Text = mode == ExpandedEditorMode.ReadOnly
            ? UiLanguage.Pick("完整内容可选择，也可以复制到剪贴板", "The full content can be selected or copied to the clipboard.")
            : mode == ExpandedEditorMode.VideoHome ? UiLanguage.Pick("Ctrl+Enter 进入创作，Enter 换行", "Ctrl+Enter opens the studio, Enter adds a new line")
            : mode == ExpandedEditorMode.Image ? ImageKeyHint
            : mode == ExpandedEditorMode.Chat
                ? ChatInteractionPolicy.EnterHint(_reading.Workspaces.ChatCtrlEnter, UiLanguage.Pick("发送", "send"), UiLanguage.Pick("换行", "new line"))
                : ChatInteractionPolicy.EnterHint(_reading.Workspaces.VideoCtrlEnter, UiLanguage.Pick("生成", "generate"), UiLanguage.Pick("换行", "new line")) + (VideoPanel.MentionCandidates().Count > 0
                    ? UiLanguage.Pick("    输入 @ 插入参考标签", "    Type @ to insert a reference tag") : "");
        UpdateExpandedCopyLabel();
        ExpandedEditorCopyButton.Visibility = mode == ExpandedEditorMode.ReadOnly ? Visibility.Visible : Visibility.Collapsed;
        ExpandedQuoteButton.Visibility = mode == ExpandedEditorMode.ReadOnly
            && returnFocus is Button { Tag: TranscriptEntry { IsAssistant: true } }
            ? Visibility.Visible : Visibility.Collapsed;
        ExpandedQuoteButton.Content = UiLanguage.Pick("引用到新对话", "Quote in new chat");
        ExpandedEditorCloseButton.Content = mode == ExpandedEditorMode.ReadOnly ? UiLanguage.Pick("关闭", "Close") : UiLanguage.Pick("收起", "Collapse");
        ExpandedEditorActionButton.ContentTemplate = mode switch
        {
            ExpandedEditorMode.Chat => (DataTemplate)Resources["SendLabelTemplate"],
            ExpandedEditorMode.VideoHome => (DataTemplate)Resources["EntryLabelTemplate"],
            ExpandedEditorMode.Video => (DataTemplate)Application.Current.Resources["VideoActionLabelTemplate"],
            _ => null,
        };
        ExpandedEditorActionButton.IsEnabled = true;
        ExpandedEditorActionButton.Content = actionLabel;
        ExpandedEditorActionButton.Visibility = mode == ExpandedEditorMode.ReadOnly ? Visibility.Collapsed : Visibility.Visible;
        if (ExpandedInsertTemplateButton is not null)
            ExpandedInsertTemplateButton.Visibility =
                mode == ExpandedEditorMode.Video && VideoPanel.CanInsertPromptTemplate
                ? Visibility.Visible
                : Visibility.Collapsed;
        if (ExpandedTemplatePicker is not null)
            ExpandedTemplatePicker.Visibility = Visibility.Collapsed;
        HideExpandedMentions();
        ExpandedEditorOverlay.Visibility = Visibility.Visible;
        ExpandedEditorOverlay.IsHitTestVisible = true;
        RefreshExpandedImageAction();
        ExpandedShotActualScroll.Visibility = Visibility.Collapsed;
        UpdateExpandedShot();
        RefreshNativeCaptionOverlay();
        RestoreTextFocus(ExpandedEditorText, start, length);
        DispatcherQueue.TryEnqueue(() =>
        {
            if (!ExpandedEditorOverlay.IsHitTestVisible || _expandedEditorMode != mode) return;
            if (!ReferenceEquals(FocusManager.GetFocusedElement(XamlRoot), ExpandedEditorText))
                RestoreTextFocus(ExpandedEditorText, start, length);
        });
    }

    private void CloseExpandedEditorButton_Click(object sender, RoutedEventArgs e)
        => CloseExpandedEditor(commitText: true);

    private void UpdateExpandedShot()
    {
        if (ExpandedShotBar is null) return;
        var video = _expandedEditorMode == ExpandedEditorMode.Video && ExpandedEditorOverlay.IsHitTestVisible;
        ExpandedVideoDetails.Visibility = video ? Visibility.Visible : Visibility.Collapsed;
        if (!video) return;
        var plan = VideoPanel.DescribeShot(ExpandedEditorText.Text);
        ExpandedEditorActionButton.Content = plan.EditAction ?? (plan.Story is { Scenes.Length: > 1 } movie && !plan.CameraConflict
            ? UiLanguage.Pick($"生成 {movie.Scenes.Length} 镜", $"Make {movie.Scenes.Length} shots") : plan.CameraConflict
            ? UiLanguage.Pick("仍然生成", "Generate anyway")
            : UiWorkspaceText.ActionLabel("video"));
        ExpandedShotBar.Visibility = plan.Prompt.Length == 0 ? Visibility.Collapsed : Visibility.Visible;
        ExpandedShotSummary.Text = (plan.EditAction != null ? UiLanguage.Pick("修改成片　", "Edit take   ")
            : plan.Story != null ? UiLanguage.Pick("分镜与后期　", "Film plan   ")
            : UiLanguage.Pick("拍摄要求　", "Shot plan   ")) + plan.Summary;
        ExpandedShotFiles.Visibility = plan.Files.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        ExpandedShotFiles.Text = plan.Files;
        ToolTipService.SetToolTip(ExpandedShotFiles, plan.Files);
        ExpandedShotActual.Text = plan.Prompt;
        if (plan.Prompt.Length == 0) ExpandedShotActualScroll.Visibility = Visibility.Collapsed;
        ExpandedShotDetailButton.Content = ExpandedShotActualScroll.Visibility == Visibility.Visible
            ? UiLanguage.Pick("收起指令", "Hide prompt") : UiLanguage.Pick("实际指令", "Final prompt");
        ExpandedShotConflict.Visibility = plan.Warning.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        ExpandedShotWarning.Text = plan.Warning;
        ToolTipService.SetToolTip(ExpandedShotWarning, plan.Warning);
        ExpandedShotRebindButton.Visibility = plan.CanRebind ? Visibility.Visible : Visibility.Collapsed;
        ExpandedShotRebindButton.Content = UiLanguage.Pick("采用当前素材", "Use current files");
    }

    private void ExpandedShotDetailButton_Click(object sender, RoutedEventArgs e)
    {
        ExpandedShotActualScroll.Visibility = ExpandedShotActualScroll.Visibility == Visibility.Visible
            ? Visibility.Collapsed : Visibility.Visible;
        UpdateExpandedShot();
    }

    private void ExpandedShotRebindButton_Click(object sender, RoutedEventArgs e)
    {
        VideoPanel.AcceptShotSources(ExpandedEditorText.Text);
        UpdateExpandedShot();
    }

    private void CloseExpandedEditor(bool commitText)
    {
        var start = ExpandedEditorText.SelectionStart;
        var length = ExpandedEditorText.SelectionLength;
        var returnFocus = _expandedEditorReturnFocus;
        _expandedEditorReturnFocus = null;
        if (commitText) CommitExpandedEditorDraft();
        HideExpandedMentions();
        ExpandedEditorOverlay.Visibility = Visibility.Collapsed;
        ExpandedEditorOverlay.IsHitTestVisible = false;
        RefreshNativeCaptionOverlay();
        if (_expandedEditorMode == ExpandedEditorMode.Chat) RestoreTextFocus(InputBox, start, length);
        else if (_expandedEditorMode == ExpandedEditorMode.VideoHome) RestoreTextFocus(StudioPrompt, start, length);
        else if (_expandedEditorMode == ExpandedEditorMode.Image) RestoreTextFocus(ImagePrompt, start, length);
        else if (_expandedEditorMode == ExpandedEditorMode.Video)
        {
            if (VideoPanel.EditablePrompt is { } prompt) RestoreTextFocus(prompt, start, length);
            else VideoPanel.FocusPrompt();
        }
        else if (returnFocus is not null) returnFocus.Focus(FocusState.Programmatic);
    }

    private void CommitExpandedEditorDraft()
    {
        if (!ExpandedEditorOverlay.IsHitTestVisible || _expandedEditorMode == ExpandedEditorMode.ReadOnly) return;
        if (_expandedEditorMode == ExpandedEditorMode.Chat) InputBox.Text = ExpandedEditorText.Text;
        else if (_expandedEditorMode == ExpandedEditorMode.Image)
        {
            // SaveWindowDraft can run before the next TextChanged dispatch.
            ImagePrompt.Text = ExpandedEditorText.Text;
            if (_images != null) CaptureImageDraft(_images.Active);
        }
        else if (_expandedEditorMode == ExpandedEditorMode.VideoHome)
        {
            _writingOnHome = VideoPanel.ActiveSession.Id;
            StudioPrompt.Text = ExpandedEditorText.Text;
            VideoPanel.HomePrompt = StudioPrompt.Text;
        }
        else if (_expandedEditorMode == ExpandedEditorMode.Video) VideoPanel.ApplyExpandedPrompt(ExpandedEditorText.Text);
    }

    private async void ExpandedEditorActionButton_Click(object sender, RoutedEventArgs e)
    {
        if (_expandedEditorMode == ExpandedEditorMode.ReadOnly) { CloseExpandedEditor(commitText: false); return; }
        await SubmitExpandedDraftAsync();
    }

    private async void ExpandedEditorText_PreviewKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (_expandedEditorMode == ExpandedEditorMode.ReadOnly) return;
        if (_expandedEditorMode == ExpandedEditorMode.Video && IsExpandedMentionListOpen())
        {
            if (e.Key == VirtualKey.Escape)
            {
                e.Handled = true;
                HideExpandedMentions();
                return;
            }
            if (e.Key is VirtualKey.Down or VirtualKey.Up)
            {
                e.Handled = true;
                MoveExpandedMentionSelection(e.Key == VirtualKey.Down ? 1 : -1);
                return;
            }
            if (e.Key is VirtualKey.Enter or VirtualKey.Tab)
            {
                e.Handled = true;
                InsertSelectedExpandedMention();
                return;
            }
        }
        var shift = InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Shift).HasFlag(CoreVirtualKeyStates.Down);
        bool controlRequired = _expandedEditorMode switch
        {
            ExpandedEditorMode.VideoHome => true,
            ExpandedEditorMode.Video => _reading.Workspaces.VideoCtrlEnter,
            ExpandedEditorMode.Image => _reading.Workspaces.ImageCtrlEnter,
            _ => _reading.Workspaces.ChatCtrlEnter
        };
        if (ChatInteractionPolicy.ResolveEnter(e.Key == VirtualKey.Enter, shift, ControlDown, controlRequired) != ComposerKeyAction.Send) return;
        e.Handled = true;
        await SubmitExpandedDraftAsync();
    }

    private async Task SubmitExpandedDraftAsync()
    {
        var mode = _expandedEditorMode;
        if (mode == ExpandedEditorMode.Image && !ExpandedEditorActionButton.IsEnabled) return;
        var text = ExpandedEditorText.Text;
        CloseExpandedEditor(commitText: true);
        if (mode == ExpandedEditorMode.Chat) await SendAsync();
        else if (mode == ExpandedEditorMode.VideoHome) BeginVideoFromHome();
        else if (mode == ExpandedEditorMode.Image) SubmitOrCancelImage();
        else if (mode == ExpandedEditorMode.Video) await VideoPanel.GenerateFromExpandedPromptAsync(text);
    }

    private bool IsExpandedMentionListOpen()
        => ExpandedMentionList is not null && ExpandedMentionList.Visibility == Visibility.Visible;

    private void UpdateExpandedMentions()
    {
        if (ExpandedMentionList is null || ExpandedEditorText is null) return;
        if (_expandedEditorMode != ExpandedEditorMode.Video)
        {
            HideExpandedMentions();
            return;
        }

        var candidates = VideoPanel.MentionCandidates();
        var text = ExpandedEditorText.Text ?? "";
        var caret = ExpandedEditorText.SelectionStart;
        if (candidates.Count == 0
            || !VideoPromptMentions.TryGetActiveQuery(text, caret, out _, out var query))
        {
            HideExpandedMentions();
            return;
        }

        var filtered = VideoPromptMentions.Filter(candidates, query);
        if (filtered.Count == 0)
        {
            HideExpandedMentions();
            return;
        }

        ExpandedMentionList.ItemsSource = filtered.ToArray();
        if (ExpandedMentionList.SelectedIndex < 0)
            ExpandedMentionList.SelectedIndex = 0;
        ExpandedMentionList.Visibility = Visibility.Visible;
    }

    private void HideExpandedMentions()
    {
        if (ExpandedMentionList is null) return;
        ExpandedMentionList.Visibility = Visibility.Collapsed;
    }

    private void MoveExpandedMentionSelection(int delta)
    {
        if (ExpandedMentionList.Items.Count == 0) return;
        var next = ExpandedMentionList.SelectedIndex + delta;
        if (next < 0) next = ExpandedMentionList.Items.Count - 1;
        if (next >= ExpandedMentionList.Items.Count) next = 0;
        ExpandedMentionList.SelectedIndex = next;
        if (ExpandedMentionList.SelectedItem is not null)
            ExpandedMentionList.ScrollIntoView(ExpandedMentionList.SelectedItem);
    }

    private void ExpandedMentionList_ItemClick(object sender, ItemClickEventArgs e)
    {
        if (e.ClickedItem is VideoPromptMention item)
            InsertExpandedMention(item.Tag);
    }

    private void InsertSelectedExpandedMention()
    {
        var item = ExpandedMentionList.SelectedItem as VideoPromptMention
                   ?? ExpandedMentionList.Items.OfType<VideoPromptMention>().FirstOrDefault();
        if (item is not null)
            InsertExpandedMention(item.Tag);
    }

    private void InsertExpandedMention(string tag)
    {
        var text = ExpandedEditorText.Text ?? "";
        var caret = ExpandedEditorText.SelectionStart;
        if (!VideoPromptMentions.TryGetActiveQuery(text, caret, out var atIndex, out _))
        {
            HideExpandedMentions();
            return;
        }

        var next = VideoPromptMentions.Insert(text, atIndex, caret, tag, out var newCaret);
        ExpandedEditorText.Text = next;
        ExpandedEditorText.SelectionStart = newCaret;
        HideExpandedMentions();
        ExpandedEditorText.Focus(FocusState.Programmatic);
    }

    private void ExpandedInsertTemplateButton_Click(object sender, RoutedEventArgs e)
    {
        if (ExpandedTemplatePicker is null) return;
        if (ExpandedTemplatePicker.Visibility == Visibility.Visible)
        {
            ExpandedTemplatePicker.Visibility = Visibility.Collapsed;
            return;
        }
        ExpandedTemplatePicker.Refresh(
            VideoPanel.CurrentConditioningMode,
            VideoPanel.CurrentTemplateMedia(), VideoPanel.CurrentPhrases());
        ExpandedTemplatePicker.Visibility = Visibility.Visible;
    }

    private void ExpandedTemplatePicker_InsertRequested(object sender, VideoPromptTemplateInsert insert)
    {
        VideoPanel.ApplyPromptTemplate(insert.Title, insert.Text, ExpandedEditorText.Text);
        ExpandedEditorText.Text = VideoPanel.CurrentAssembledPrompt();
        if (ExpandedTemplatePicker is not null)
            ExpandedTemplatePicker.Visibility = Visibility.Collapsed;
        RestoreTextFocus(ExpandedEditorText, ExpandedEditorText.Text.Length, 0);
    }

    private void ExpandedTemplatePicker_Cancelled(object sender, EventArgs e)
    {
        if (ExpandedTemplatePicker is not null) ExpandedTemplatePicker.Visibility = Visibility.Collapsed;
        ExpandedEditorText.Focus(FocusState.Programmatic);
    }

    private void ExpandedWritingArea_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        if (ExpandedVideoDetails is null) return;
        // The requirements scroll independently. Leave room to read and edit
        // the original prompt even on a narrow window with large UI text.
        ExpandedVideoDetails.MaxHeight = Math.Clamp(e.NewSize.Height * .41, 68, 214);
    }

    private static void RestoreTextFocus(TextBox input, int start, int length)
    {
        input.Focus(FocusState.Programmatic);
        start = Math.Clamp(start, 0, input.Text.Length);
        input.Select(start, Math.Clamp(length, 0, input.Text.Length - start));
    }

    private void UpdateExpandedCopyLabel()
    {
        if (_expandedEditorMode != ExpandedEditorMode.ReadOnly || ExpandedEditorCopyButton is null) return;
        var label = ExpandedEditorText.SelectionLength > 0 ? UiLanguage.Pick("复制选中", "Copy selection") : UiLanguage.Pick("复制全文", "Copy all");
        ExpandedEditorCopyButton.AutomationLabel = ExpandedEditorCopyButton.Label = label;
    }

    private void ExpandedPane_KeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Handled || e.Key != VirtualKey.Escape) return;
        e.Handled = true;
        DismissExpandedLayer();
    }

    private void ExpandedPane_Tapped(object sender, TappedRoutedEventArgs e)
    {
        if (!ReferenceEquals(e.OriginalSource, ExpandedEditorOverlay)) return;
        e.Handled = true;
        DismissExpandedLayer();
    }

    private void DismissExpandedLayer()
    {
        if (IsExpandedMentionListOpen()) HideExpandedMentions();
        else if (ExpandedTemplatePicker?.Visibility == Visibility.Visible)
            ExpandedTemplatePicker_Cancelled(this, EventArgs.Empty);
        else CloseExpandedEditor(commitText: true);
    }

    private bool IsActiveSessionGenerating()
        => ActiveGeneration is not null;

    private bool IsViewingSession(string sessionId)
        => _sessions.Active.Id == sessionId;

    private async Task<bool> SendAsync(
        string? forcedUserMessage = null,
        string? displayUserLabel = null,
        bool isContinuation = false,
        bool isSegmentContinue = false,
        bool skipAttachments = false,
        ConversationEdit.RegenerationRollback? regenerationRollback = null,
        string? regenerationDraftInput = null,
        IReadOnlyList<ChatMessage>? requestHistoryOverride = null,
        IReadOnlyList<ConversationTurn>? regenerationTranscriptBase = null,
        ChatTurnInput? editedInput = null,
        bool skipMissing = false,
        ChapterRequest? chapter = null,
        ChapterApiSelection? chapterApi = null)
    {
        if (!ChatUsesApi && (_shared.ModelManager is null || _shared.ChatClient is null)) return false;
        if (_shared.ApplyingSettings)
        {
            SetNotice(UiLanguage.Pick("正在应用模型设置，请稍后发送。", "Applying model settings. Please send again shortly."), WarningText);
            return false;
        }
        var owner = _sessions.Active;
        if (_shared.ChatQueue.Position(owner.Id) is not null)
        {
            SetNotice(UiLanguage.Pick("上一条消息仍在排队，可先取消排队。", "This chat is queued. Cancel the queued request first."), WarningText);
            return false;
        }
        if (FindGeneration(owner.Id) is not null)
        {
            SetNotice(UiLanguage.Pick("当前会话仍在生成中，请先点「停止」或等完成后再发。", "This chat is still generating. Stop it or wait for it to finish before sending."), WarningText);
            return false;
        }

        if (_restoreSessions is { IsCompleted: false })
        {
            await _restoreSessions;
            if (_disposed || owner != _sessions.Active || FindGeneration(owner.Id) is not null
                || _shared.ChatQueue.Position(owner.Id) is not null) return false;
        }
        if (forcedUserMessage is null && editedInput is null && !skipAttachments && !isContinuation && !isSegmentContinue
            && _attachmentPaths.Count == 0 && owner.DraftReference is null && owner.History.LastOrDefault() is { Role:"assistant" } last
            && AnswerEvidence.IsQuestion(InputBox.Text))
        {
            InputBox.Text = owner.DraftInput = "";
            await ShowAnswerEvidenceAsync(owner, last.TurnId);
            return true;
        }
        if ((isContinuation || isSegmentContinue) && _skipMemoryOnce.Contains(owner.Id))
        {
            SetNotice(UiLanguage.Pick("续写需要上文。请先取消忽略旧问答，或另发新问题。",
                "Continuing needs the previous text. Clear the skip option first or send a new question."), WarningText);
            return false;
        }
        if (chapterApi is null && owner.ApiScopeId is null)
        {
            if (!EnsureTextModelCanStart()) return false;
            if (ModelConflict(ConflictsFor(Resident.Chat)) is { } conflict)
            {
                SetNotice(conflict, WarningText);
                return false;
            }
        }

        var hanhuaBusy = HanhuaArbitration.RefuseChat(HanhuaPanel?.IsBusy == true);
        if (hanhuaBusy is not null)
        {
            SetNotice(hanhuaBusy, WarningText);
            return false;
        }

        if (VideoPanel?.IsGenerating == true)
        {
            SetNotice(UiLanguage.Pick("视频仍在生成；请先等待完成或取消视频任务。", "Video is still generating. Wait for it to finish or cancel the video task first."), WarningText);
            return false;
        }


        if (chapterApi is not null) return await SubmitChapterApiAsync(owner, chapterApi);
        if (chapter!=null)
        {
            if (RequiresSavedChat(owner)) return false;
            var local=chapter.ForLocalChat(owner,forcedUserMessage ?? "",_shared.Settings.MaxOutputTokens);
            return await SubmitChatTurnAsync(local,owner);
        }
        if (owner.ApiScopeId is not null)
            return await SendChatApiAsync(owner, isContinuation, isSegmentContinue, editedInput, regenerationRollback,
                regenerationDraftInput, requestHistoryOverride, regenerationTranscriptBase);
        ChatProgress? temporaryProgress=null;
        var withoutSource = skipMissing || editedInput is { Reference: null } && ChatReferenceSearch.ParseFor(editedInput.Prompt,owner,_sessions.Sessions).Count>0;
        if (!isContinuation && !isSegmentContinue && !skipAttachments)
        {
            var checkpoint=await PrepareProgressAsync(owner,InputBox.Text);
            if (!checkpoint.Proceed) return false;
            temporaryProgress=checkpoint.Temporary;
            var preparedSources=await PrepareQuotesAsync(owner,InputBox.Text,skipMissing:skipMissing);
            if (preparedSources==ContentDialogResult.None) return false;
            withoutSource |= preparedSources==ContentDialogResult.Secondary;
        }
        if (_disposed || !ReferenceEquals(owner, _sessions.Active) || FindGeneration(owner.Id) is not null) return false;
        var reference = isContinuation || isSegmentContinue ? null
            : skipAttachments ? editedInput?.Reference : owner.DraftReference;
        var submittedInput = InputBox.Text;
        var plainPrompt = editedInput?.Prompt ?? submittedInput.Trim();
        ManuscriptRequest? manuscript = null;
        if (!isContinuation && !isSegmentContinue && ManuscriptRequest.Requested(editedInput?.Prompt ?? forcedUserMessage ?? plainPrompt))
        {
            manuscript = ManuscriptRequest.Capture(owner.Id,owner.Manuscript);
            if (manuscript is null)
            {
                SetNotice(UiLanguage.Pick("本会话的当前稿是空的。请先加入稿件，或直接粘贴正文再发送。", "This chat has no manuscript. Add a passage or paste the text before sending."), WarningText);
                return false;
            }
        }
        var submittedAttachmentPaths = skipAttachments ? Array.Empty<string>() : _attachmentPaths.ToArray();
        string userMessage;
        string visibleUserText;
        List<ChatMessage> requestHistory;
        var isSegmentTurn = false;
        var requestedMax = _shared.Settings.MaxOutputTokens;
        IReadOnlyList<ChatAttachment>? attachmentSnapshot = null;
        string? attachmentPrompt = null;

        if (isContinuation && !isSegmentContinue)
        {
            if (!ConversationExport.CanContinue(_history, _lastFinishReason))
            {
                SetNotice(UiLanguage.Pick("当前没有可继续的回复。", "There is no reply to continue."), WarningText);
                return false;
            }
            // Prefill uses history as-is (ends on incomplete assistant). UserMessage is only
            // a log label — it is not sent as a new chat turn.
            userMessage = ConversationExport.ContinuePrompt;
            visibleUserText = displayUserLabel ?? ConversationExport.ContinueUserLabel;
            requestHistory = (requestHistoryOverride ?? _history).ToList();
            // Prefill continue: keep settings max (already length-capped last turn).
            requestedMax = _shared.Settings.MaxOutputTokens;
        }
        else if (isSegmentContinue)
        {
            if (!_shared.Settings.SegmentedLongForm)
            {
                SetNotice(UiLanguage.Pick("长文分段写作已关闭，可在设置中开启。", "Segmented long-form writing is off. You can enable it in Settings."), WarningText);
                owner.LongFormPlan = null;
                UpdateContinueButtonState();
                return false;
            }

            var plan = owner.LongFormPlan;
            if (!LongFormPlanner.CanContinueNextSegment(plan, _history) || plan is null)
            {
                SetNotice(UiLanguage.Pick("当前没有待续写的长文分段。", "There is no long-form segment to continue."), WarningText);
                UpdateContinueButtonState();
                return false;
            }

            var segIndex = plan.NextSegmentIndex;
            userMessage = LongFormPlanner.BuildSegmentUserMessage(plan, segIndex);
            visibleUserText = displayUserLabel ?? LongFormPlanner.SegmentVisibleLabel(plan, segIndex);
            requestHistory = (requestHistoryOverride ?? _history).ToList();
            isSegmentTurn = true;
            requestedMax = LongFormPlanner.SuggestMaxOutputTokens(
                plan.SegmentChars, _shared.Settings.MaxOutputTokens, segmentTurn: true);
        }
        else
        {
            var prompt = forcedUserMessage ?? submittedInput.Trim();
            if (skipAttachments)
            {
                userMessage = prompt;
                visibleUserText = displayUserLabel ?? prompt;
                if (editedInput is { Files.Count: > 0 })
                {
                    attachmentSnapshot = editedInput.Files;
                    attachmentPrompt = editedInput.ModelPrompt;
                }
            }
            else
            {
                var loaded = LoadAttachments(refresh: true);
                attachmentSnapshot = loaded.Attachments;
                var input = new ChatTurnInput(prompt, loaded.Attachments, reference);
                attachmentPrompt = input.ModelPrompt;
                if (loaded.Errors.Count > 0 || loaded.Readable.Count != submittedAttachmentPaths.Length)
                {
                    RebuildChatAttachmentChips();
                    CaptureActiveSession();
                    PersistSessions();
                    ShowUnavailableAttachments(loaded, submittedAttachmentPaths);
                    return false;
                }
                userMessage = input.ModelText;
                var truncated = loaded.Attachments.Where(item => item.Truncated).ToArray();
                if (truncated.Length > 0)
                {
                    var limit = CurrentAttachmentPolicy().MaxCharsPerFile;
                    SetNotice(UiLanguage.IsEnglish
                        ? $"Read {loaded.Readable.Sum(item => item.TextContent?.Length ?? 0):N0} characters. {string.Join(", ", truncated.Select(item => item.FileName))} was truncated to {limit:N0} characters per file."
                        : $"已读入 {loaded.Readable.Sum(item => item.TextContent?.Length ?? 0):N0} 字。{string.Join("、", truncated.Select(item => item.FileName))} 已按每文件 {limit:N0} 字截断。", WarningText);
                }
                if (userMessage.Length == 0)
                {
                    if (loaded.Errors.Count == 0)
                        SetNotice(UiLanguage.Pick("请输入消息，或添加可读的附件。", "Enter a message or add a readable attachment."), WarningText);
                    return false;
                }
                visibleUserText = displayUserLabel ?? input.Visible;
                owner.DraftReference = null;
                _attachmentPaths.Clear();
                RebuildChatAttachmentChips();
            }
            if (userMessage.Length == 0)
            {
                SetNotice(UiLanguage.Pick("请输入消息，或添加可读的附件。", "Enter a message or add a readable attachment."), WarningText);
                return false;
            }
            // A regeneration sends the prepared prefix, while the persisted
            // session deliberately remains on its old branch until success.
            // Ordinary sends still snapshot the visible session history.
            requestHistory = (requestHistoryOverride ?? _history).ToList();

            // New user turn replaces any unfinished long-form plan.
            if (regenerationRollback is null)
                owner.LongFormPlan = null;
            if (regenerationRollback is null
                && reference is null && manuscript is null
                && _shared.Settings.SegmentedLongForm
                && LongFormPlanner.TryBeginSegmentedPlan(prompt) is { } newPlan)
            {
                owner.LongFormPlan = newPlan;
                userMessage = LongFormPlanner.BuildSegmentUserMessage(newPlan, 0);
                visibleUserText = displayUserLabel
                    ?? LongFormPlanner.SegmentVisibleLabel(newPlan, 0);
                isSegmentTurn = true;
                requestedMax = LongFormPlanner.SuggestMaxOutputTokens(
                    newPlan.SegmentChars, _shared.Settings.MaxOutputTokens, segmentTurn: true);
            }
            else if (_shared.Settings.AutoTightenOutputTokens)
            {
                requestedMax = LongFormPlanner.ResolveRequestMaxOutputTokens(
                    userMessage, _shared.Settings.MaxOutputTokens, activePlan: null, isSegmentTurn: false);
            }
            else
            {
                requestedMax = _shared.Settings.MaxOutputTokens;
            }
            // The first segment keeps the original attachment snapshot. Its segment
            // instruction becomes the protected prompt, and the real tokenizer still
            // decides how much file content can accompany that segment.
            if (isSegmentTurn && attachmentSnapshot is not null)
                attachmentPrompt = userMessage;
        }

        var eligibleRules = owner.IsTemporary || isContinuation || isSegmentContinue ? Array.Empty<ChatRule>()
            : _sessions.RulesFor(owner.Project, plainPrompt).Where(r => !owner.SkippedRuleIds.Contains(r.Id)).ToArray();
        var skipSystemInstruction = _skipInstructionOnce.Remove(owner.Id);
        var instruction = ChatRule.Compose(skipSystemInstruction ? "" : owner.SystemInstruction, eligibleRules);
        var ignoreMemory = !isContinuation && !isSegmentContinue && _skipMemoryOnce.Contains(owner.Id);
        var progress=owner.TaskProgress ?? temporaryProgress;
        if (owner.TaskProgress is {InUse:true} && !isContinuation && !isSegmentTurn && editedInput is null)
            progress=ChatProgress.ResumeContext(owner,plainPrompt,ignoreMemory);
        if (progress is not null) instruction=progress.Apply(instruction, plainPrompt);
        if (reference is not null) instruction = reference.ApplyToInstruction(instruction);
        var evidenceSources = new List<AnswerSource>();
        foreach (var rule in eligibleRules)
            evidenceSources.Add(new("rule", rule.Id, rule.Instruction.Trim().ReplaceLineEndings(" "),
                (rule.Scope == "project" ? rule.Project : "*") + " / v" + rule.Revision, Origin: rule.SourceSession + "/" + rule.SourceTurn));
        if (!skipSystemInstruction && !string.IsNullOrWhiteSpace(owner.SystemInstruction))
            evidenceSources.Add(new("instruction", owner.Id, owner.SystemInstruction.Trim()));
        if (progress is { InUse:true })
            foreach (var key in ChatProgress.Keys)
                if (progress.Value(key) is { Length: >0 } part)
                    evidenceSources.Add(new("progress", key, part.ReplaceLineEndings("\n│ ")));
        var creative = !owner.IsTemporary && !ignoreMemory && !isContinuation && !isSegmentTurn && reference is null && !withoutSource
            && progress is not { InUse:true } && attachmentSnapshot is not { Count: >0 }
            ? CreativeInput.ForChat(owner, plainPrompt, regenerationTranscriptBase) : null;
        if (creative is not null)
        {
            instruction = (instruction + "\n" + creative.Instruction).Trim();
            evidenceSources.AddRange(creative.Sources);
        }
        // If history is unreadable, the per-source suppression list is unavailable too.
        var sharedMemory = _shared.SessionStore != null && manuscript is null && progress is not {InUse:true} && reference is null && !withoutSource && owner.Project.Length == 0 && eligibleRules.Length == 0
            && !ignoreMemory && creative is null;
        // Resolve only at submission, against the immediately preceding completed turn.
        // A queued send owns its snapshot just like a file explicitly selected by the user.
        var previousImage = !ignoreMemory && manuscript is null && !isContinuation && !isSegmentTurn && !skipAttachments && forcedUserMessage is null
            && reference is null && !withoutSource && progress is not { InUse: true }
            && regenerationRollback is null && attachmentSnapshot is not { Count: > 0 }
            && CurrentAttachmentPolicy().AllowImage
            ? _recentImage.Find(owner.Id, requestHistory.LastOrDefault()?.TurnId, plainPrompt) : null;
        if (previousImage is not null)
        {
            attachmentSnapshot = [previousImage];
            attachmentPrompt = plainPrompt;
            var input = new ChatTurnInput(plainPrompt, attachmentSnapshot);
            userMessage = input.ModelText;
            visibleUserText = input.Visible;
        }
        _recentImage.Clear();
        var turn = new ChatQueuedTurn(
            owner.Id,
            userMessage,
            visibleUserText,
            submittedInput,
            isContinuation && !isSegmentContinue,
            isSegmentTurn,
            !(isContinuation && !isSegmentContinue) && sharedMemory && owner.AllowsAutomaticMemory(_shared.Settings.UseMemos),
            owner.AllowsChatLog(_shared.Settings.SaveChatLogs),
            owner.MemosSessionId,
            requestHistory,
            requestedMax,
            RestoreInputOnCancel: !isContinuation && !isSegmentContinue && forcedUserMessage is null,
            SystemInstruction: withoutSource
                ? (instruction + (reference is null
                    ? "\n本次未提供点名的旧对话。请明说没有看到原文，只依据本次信息作答，不得编造旧结论。"
                    : "\n有一部分点名的旧对话没有找到。仅使用实际给出的摘录及本次信息，说明缺失的依据，不要编造旧结论。")).Trim()
                : instruction,
            AttachmentSnapshot: attachmentSnapshot,
            UserPrompt: attachmentPrompt,
            SubmittedAttachmentPaths: submittedAttachmentPaths,
            RegenerationRollback: regenerationRollback,
            RegenerationDraftInput: regenerationDraftInput,
            RegenerationTranscriptBase: regenerationTranscriptBase,
            Reference: reference,
            PlainPrompt: plainPrompt,
            SubmittedProgress: progress)
        {
            ImageVersion = _recentImage.Version,
            ReusesImage = previousImage is not null,
            RequestedManuscript = manuscript,
            EvidenceSources = evidenceSources,
            IgnoreMemory = ignoreMemory,
            HasCreativeContext = creative is not null,
            LocalClarification = creative?.Question,
        };

        return await SubmitChatTurnAsync(turn, owner);
    }

    private async Task<bool> SubmitChatTurnAsync(ChatQueuedTurn turn, ConversationSession owner)
    {
        if (turn.RestoreInputOnCancel)
        {
            InputBox.Text = string.Empty;
            owner.DraftInput = string.Empty;
            owner.DraftAttachmentPaths.Clear();
        }
        if (_shared.Generations.Count >= MaxParallelGenerations)
            EnqueueActiveChatTurn(turn);
        else
            await RunChatTurnAsync(turn, owner);
        return true;
    }

    private async Task RunChatTurnAsync(ChatQueuedTurn turn, ConversationSession owner)
    {
        var previousPrefix = _singleValuePrefix;
        ClearRequestPrefix();
        var prefixVersion = _prefixVersion;
        // Snapshot history/session before any await so a later session switch cannot re-route this job.
        var gen = new SessionGeneration
        {
            SessionId = turn.SessionId,
            Submission = turn,
            Sources = turn.Reference is null ? null : new ChatSourceMap(turn.PlainPrompt ?? "", [], turn.Reference),
            TurnId = turn.IsContinuation ? turn.RequestHistory.LastOrDefault()?.TurnId ?? turn.TurnId : turn.TurnId,
            Session = owner,
            UserMessage = turn.UserMessage,
            VisibleUserText = turn.VisibleUserText,
            IsContinuation = turn.IsContinuation,
            IsSegmentTurn = turn.IsSegmentTurn,
            UseMemos = owner.AllowsAutomaticMemory(turn.UseMemos),
            SaveLog = owner.AllowsChatLog(turn.SaveLog),
            MemosSessionId = turn.MemosSessionId,
            RequestHistory = turn.RequestHistory.ToList(),
            RequestedMaxOutputTokens = turn.RequestedMaxOutputTokens,
            SystemInstruction = turn.SystemInstruction,
            AttachmentSnapshot = turn.AttachmentSnapshot,
            UserPrompt = turn.UserPrompt,
            RegenerationRollback = turn.RegenerationRollback,
            RegenerationDraftInput = turn.RegenerationDraftInput,
            RegenerationTranscriptBase = turn.RegenerationTranscriptBase,
        };

        var sendToken = gen.Cts.Token;
        gen.StartedTimestamp = Stopwatch.GetTimestamp();
        _failedChatGenerations.Remove(gen.SessionId);
        _shared.Generations[gen.SessionId] = gen;
        RefreshComposerBusyState();
        if (_shared.Generations.Count > 1)
        {
            SetNotice(UiLanguage.IsEnglish
                ? $"Concurrent generations {_shared.Generations.Count}/{MaxParallelGenerations}: this chat was sent; the others continue in the background."
                : $"并发生成 {_shared.Generations.Count}/{MaxParallelGenerations}：当前会话已发送，其它会话后台继续。", MutedText);
        }
        else if (turn.Api is null)
        {
            var goalNote = LongFormPlanner.GoalFeedback(
                userMessage: gen.Session.LongFormPlan?.OriginalUserPrompt ?? gen.VisibleUserText,
                settingsMax: _shared.Settings.MaxOutputTokens,
                effectiveMax: gen.RequestedMaxOutputTokens,
                autoTighten: _shared.Settings.AutoTightenOutputTokens,
                segmentedEnabled: _shared.Settings.SegmentedLongForm,
                plan: gen.Session.LongFormPlan,
                isSegmentTurn: gen.IsSegmentTurn);
            gen.ProgressBaseNote = goalNote ?? UiLanguage.Pick("正在准备回复…", "Preparing reply…");
            if (IsViewingSession(gen.SessionId))
                SetGenerationProgress(gen, TimedChatPhase(gen));
        }

        var clock = DispatcherQueue.CreateTimer();
        string latestVisible = "";
        void RefreshElapsed(Microsoft.UI.Dispatching.DispatcherQueueTimer sender, object args)
        {
            // The first visible token can be delayed by prompt processing or
            // reasoning. Only refresh a notice that still belongs to this job.
            if (_disposed || gen.Settled || sendToken.IsCancellationRequested
                || _shared.Generations.Count != 1 || !ReferenceEquals(ActiveGeneration, gen)
                || gen.ProgressNoticeVersion != _noticeVersion) return;
            SetGenerationProgress(gen, gen.ProgressBaseNote == null
                ? FormatLiveGenerationProgress(gen, CountCjkRough(latestVisible)) : TimedChatPhase(gen));
        }
        clock.Interval = TimeSpan.FromSeconds(1);
        clock.IsRepeating = true;
        clock.Tick += RefreshElapsed;
        clock.Start();
        try
        {
            // The accepted first turn owns the working view during service
            // startup too. These rows are transient until the turn commits.
            if (TranscriptItems.Count == 0 && !gen.IsContinuation && gen.RegenerationRollback is null)
                EnsureLiveGenerationBubbles(gen);
            if (turn.Api is { } api)
            {
                await RunChatApiAsync(gen, api, sendToken);
                return;
            }
            var modelManager = _shared.ModelManager ?? throw new InvalidOperationException(
                UiLanguage.Pick("文本模型尚未初始化。", "Text model is not initialized."));
            await PrepareForLocalModelAsync(Resident.Chat, sendToken);
            var topK = _shared.Settings.MemosTopK;
            var available = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            MemosStdioClient? memoryClient = null;
            RecallEvidence? packet = null;
            async Task<string> RecallAsync(CancellationToken token)
            {
                memoryClient = await EnsureMemosAsync(token);
                // MemOS recall can itself start llama-server. Open the store in parallel,
                // but let this client establish and validate model ownership first.
                await available.Task.WaitAsync(token);
                packet = await memoryClient.RecallWithEvidenceAsync(gen.UserMessage, topK, token, _sessions.Memory);
                return packet.Context;
            }

            IReadOnlyList<byte[]> images = [];
            var resetServerCache = false;
            async Task PrepareModelAsync(CancellationToken token)
            {
                // Service state is shared between sessions. A session switch
                // must not swallow the final state or leak a "starting" badge.
                var previous = _shared.ChatModelState;
                if (previous is not (ModelLifecycleState.Ready or ModelLifecycleState.Reused))
                    UpdateTextModelStatus(ModelLifecycleState.Starting);
                ModelAvailability service;
                try { service = await modelManager.EnsureAvailableAsync(token); }
                catch (OperationCanceledException) when (token.IsCancellationRequested)
                {
                    if (_shared.ChatModelState == ModelLifecycleState.Starting && _shared.Generations.Count <= 1)
                        UpdateTextModelStatus(previous == ModelLifecycleState.Starting ? ModelLifecycleState.NotStarted : previous);
                    throw;
                }
                catch (Exception error)
                {
                    UpdateTextModelStatus(ModelLifecycleState.Failed, error.Message);
                    throw;
                }
                UpdateTextModelStatus(service.Reused ? ModelLifecycleState.Reused : ModelLifecycleState.Ready);
                token.ThrowIfCancellationRequested();
                available.TrySetResult();

                if (gen.AttachmentSnapshot?.Any(file => file.HasImageForModel) == true)
                {
                    if (!modelManager.SupportsVision)
                        throw new InvalidOperationException(UiLanguage.Pick(
                            "本机模型未开启看图，图片没有发送。请切换到看图档案或重启模型后重试。",
                            "The local model did not report vision support. No image was sent. Select a vision profile or restart the model."));
                    gen.ProgressBaseNote = turn.ReusesImage
                        ? UiLanguage.Pick("正在查看上一张图…", "Checking the previous image…")
                        : UiLanguage.Pick("正在本机读取图片…", "Reading images locally…");
                    if (IsViewingSession(gen.SessionId)) SetGenerationProgress(gen, TimedChatPhase(gen));
                    images = turn.ReusesImage ? [gen.AttachmentSnapshot[0].ImageBytes!]
                        : await ChatImageEncoder.PrepareAsync(gen.AttachmentSnapshot, token);
                }
                resetServerCache = ModelSessionCache.ShouldReset(_shared.LastModelSessionId, gen.SessionId, _shared.Generations.Count);
                if (resetServerCache)
                {
                    try { await modelManager.EraseIdleSlotsAsync(token); }
                    catch (Exception) when (!token.IsCancellationRequested) { /* /slots can be unavailable */ }
                }
            }

            // Preserve validation-before-recall for attachments, and never start MemOS when it is off.
            var hasFiles = gen.AttachmentSnapshot is { Count: > 0 };
            if (hasFiles) await PrepareModelAsync(sendToken);
            if (gen.UseMemos && IsViewingSession(gen.SessionId))
                SetNotice(UiLanguage.Pick("记忆召回中", "Retrieving memory"), WarningText);
            var (memoryContext, recallError) = await ChatPreparation.RunAsync(
                hasFiles ? _ => Task.CompletedTask : PrepareModelAsync,
                gen.UseMemos ? RecallAsync : null, sendToken);
            if (recallError is not null && IsViewingSession(gen.SessionId))
                SetNotice(UiLanguage.IsEnglish
                    ? $"MemOS retrieval failed; continuing this turn without memory: {recallError.Message}"
                    : $"MemOS 召回失败，本轮按无记忆模式继续：{recallError.Message}", WarningText);

            // Prefer live server n_ctx (after kv-unified / slot split) over the settings label.
            var effectiveContext = _shared.ModelManager.EffectiveContextSize > 0
                ? _shared.ModelManager.EffectiveContextSize
                : _shared.ActiveModelSettings.ContextSize;
            var contextPolicy = new ContextWindowPolicy(
                effectiveContext,
                gen.RequestedMaxOutputTokens,
                _shared.Settings.MaxHistoryRounds);
            if (_shared.ChatClient is null) throw new InvalidOperationException(UiLanguage.Pick("文本模型尚未初始化。", "The text model is not initialized."));
            var client = _shared.ChatClient;
            var profile = _shared.ModelProfiles?.Resolve(_shared.Settings.SelectedTextProfileId);
            var userPrompt = turn.Reference is null ? gen.UserPrompt ?? gen.UserMessage : turn.PlainPrompt ?? "";
            var effort = !gen.IsContinuation && !gen.IsSegmentTurn && profile is not null
                && _shared.Settings.TextModelCards?.TryGetValue(profile.Id, out var card) == true
                ? ChatThinkingPolicy.Decide(profile, card, userPrompt, modelManager.AutoReasoningSupport) : null;
            // Only a fresh, unadorned question can use the exact value. Later
            // turns may override it and need the model to read the conversation.
            var literal = gen.UseMemos && recallError is null && !hasFiles && gen.RequestHistory.Count == 0
                && !gen.IsContinuation && !gen.IsSegmentTurn && turn.Reference is null
                && gen.RegenerationRollback is null && turn.SubmittedProgress is not { InUse: true }
                && string.IsNullOrWhiteSpace(gen.SystemInstruction) && userPrompt == gen.UserMessage
                ? packet?.Clarification ?? packet?.Literal : null;
            if (turn.LocalClarification is { Length: >0 } question && !hasFiles && turn.RequestedManuscript is null)
                literal = question;
            var contract = !turn.IsBookRequest && turn.RequestedManuscript is null && literal is null && !gen.IsContinuation && !gen.IsSegmentTurn && gen.AttachmentSnapshot is not { Count: > 0 }
                ? ChatOutputContract.ForRequest(userPrompt, profile is not null && ChatThinkingPolicy.SupportsOutputContract(profile))
                : null;
            bool? enableThinking = gen.IsContinuation ? false : effort is null ? null : effort == "low";
            var thinking = enableThinking ?? _shared.ActiveModelSettings.ReasoningEnabled;
            var template = ChatGenerationOptions.FromSettings(_shared.Settings, _shared.ActiveModelSettings.ModelAlias,
                gen.RequestedMaxOutputTokens, enableThinking) with { ReasoningEffort = effort, Images = images };
            var tokenCounter = client.ForTemplate(template);
            if (turn.RequestedManuscript is { } draft) tokenCounter=draft.Counter(tokenCounter);
            // Never put hidden formatting in open-ended conversation, recall, edits or files.
            bool PlainValueTurn() => !turn.IgnoreMemory && !turn.HasCreativeContext && contract is { IsSingleValue: true } && turn.Reference is null
                && string.IsNullOrWhiteSpace(memoryContext) && recallError is null && !hasFiles && gen.RegenerationRollback is null
                && string.IsNullOrWhiteSpace(gen.SystemInstruction) && turn.SubmittedProgress is not { InUse: true }
                && _shared.Generations.Count == 1 && prefixVersion == _prefixVersion && IsViewingSession(gen.SessionId)
                && ReferenceEquals(client, _shared.ChatClient);
            IReadOnlyList<ChatMessage> modelHistory = turn.IgnoreMemory || turn.IsBookRequest
                ? [] : ChapterHistory.Recent(gen.RequestHistory);
            if (turn.HasCreativeContext && modelHistory.Count > 0)
                modelHistory = CreativeInput.ProjectHistory(modelHistory, userPrompt);
            FittedPrompt fitted;
            if (turn.IsBookRequest)
                fitted=await turn.FitBookAsync(tokenCounter,contextPolicy,sendToken);
            else if (gen.IsContinuation)
            {
                fitted = await AssistantContinuation.BuildPrefillAsync(
                    gen.RequestHistory, tokenCounter, contextPolicy, sendToken, gen.SystemInstruction);
            }
            else
            {
                // The chip preview is an estimate. Before the actual request, count the
                // current system instruction, recalled memory and retained history with
                // the model tokenizer, then trim only the attachment suffix if needed.
                if (gen.AttachmentSnapshot is { Count: > 0 } && gen.UserPrompt is not null)
                {
                    var prefix = await ConversationContext.BuildAsync(
                        modelHistory, gen.UserMessage, tokenCounter,
                        recalledMemory: memoryContext,
                        systemInstruction: gen.SystemInstruction,
                        policy: contextPolicy,
                        cancellationToken: sendToken);
                    var prefixMessages = prefix.Messages.Take(prefix.Messages.Count - 1).ToArray();
                    var exact = await ChatAttachmentContextFitter.FitAttachmentsAsync(
                        prefixMessages, gen.UserPrompt, gen.AttachmentSnapshot,
                        ContextBudget.InputTokenBudget(contextPolicy), tokenCounter, sendToken);
                    if (exact.ContextOmittedFiles.Count > 0
                        || (gen.RegenerationRollback is not null && exact.ContextTruncatedFiles.Count > 0))
                    {
                        var names = string.Join("、", exact.ContextOmittedFiles.Concat(exact.ContextTruncatedFiles));
                        throw new InvalidOperationException(UiLanguage.IsEnglish
                            ? $"Not sent. The selected files no longer fit: {names}. Shorten your question, increase context or remove the file."
                            : $"未发送。上下文装不下所选附件：{names}。请缩短提问、增大上下文或移除附件。");
                    }
                    gen.UserMessage = exact.Message;
                    gen.Sources = turn.Reference is null ? exact.Sources
                        : new ChatSourceMap(turn.PlainPrompt ?? "", exact.Sources?.Files ?? [], turn.Reference)
                            { ImageNames = exact.Sources?.ImageNames };
                    if (exact.HasMissingAttachmentContent)
                    {
                        var separator = UiLanguage.IsEnglish ? "; " : "；";
                        var names = UiLanguage.IsEnglish ? ", " : "、";
                        var details = new List<string>();
                        if (exact.PerFileTruncatedFiles.Count > 0)
                            details.Add(UiLanguage.IsEnglish
                                ? $"per-file read limit truncated {string.Join(names, exact.PerFileTruncatedFiles)}"
                                : $"单文件读取上限截断：{string.Join(names, exact.PerFileTruncatedFiles)}");
                        if (exact.ContextTruncatedFiles.Count > 0)
                            details.Add(UiLanguage.IsEnglish
                                ? $"current context read only part of {string.Join(names, exact.ContextTruncatedFiles)}"
                                : $"当前上下文只读入部分：{string.Join(names, exact.ContextTruncatedFiles)}");
                        if (exact.ContextOmittedFiles.Count > 0)
                            details.Add(UiLanguage.IsEnglish
                                ? $"current context did not read {string.Join(names, exact.ContextOmittedFiles)}"
                                : $"当前上下文未读入：{string.Join(names, exact.ContextOmittedFiles)}");
                        gen.AttachmentWarning = UiLanguage.IsEnglish
                            ? $"This send did not read every attachment completely: {string.Join(separator, details)}."
                            : $"本次发送未完整读入附件：{string.Join(separator, details)}。";
                        if (IsViewingSession(gen.SessionId)) SetNotice(gen.AttachmentWarning, WarningText);
                    }
                }
                // Request-only guidance never enters the user's message, session, log or memory.
                var requestText = contract?.PrepareRequest(gen.UserMessage) ?? gen.UserMessage;
                if (turn.RequestedManuscript is null && !turn.IsSegmentTurn && turn.Reference is null && gen.AttachmentSnapshot is not { Count:>0 }
                    && turn.SubmittedProgress is {InUse:true} confirmed)
                    requestText=confirmed.ResumeRequest(requestText);
                string? formattedRequest = null;
                if (modelHistory.Count >= 2 && !gen.IsSegmentTurn && turn.Reference is null && turn.RequestedManuscript is null
                    && gen.AttachmentSnapshot is not { Count: > 0 } && turn.SubmittedProgress is not { InUse: true }
                    && LongFormPlanner.TryParseTargetChars(userPrompt) is null)
                {
                    // A formatting suffix is optional. Translation prefixes, transformed
                    // inputs and resumptions must retain their existing request semantics.
                    if (requestText != gen.UserMessage && contract is not null && userPrompt == gen.UserMessage
                        && requestText.StartsWith(gen.UserMessage, StringComparison.Ordinal))
                    {
                        formattedRequest = requestText;
                        requestText = gen.UserMessage;
                    }
                    if (requestText == gen.UserMessage)
                        contextPolicy = contextPolicy with { PreferRecentHistory = true };
                }
                fitted = previousPrefix is not null && !resetServerCache && PlainValueTurn()
                    ? await previousPrefix.FitAsync(gen.SessionId, modelHistory, requestText,
                        tokenCounter, contextPolicy, sendToken, formattedRequest)
                    : await ConversationContext.BuildAsync(modelHistory, requestText, tokenCounter,
                        memoryContext, gen.SystemInstruction, contextPolicy, sendToken, formattedRequest);
                if (requestText!=gen.UserMessage && fitted.PromptTokens > ContextBudget.InputTokenBudget(contextPolicy))
                    fitted = await ConversationContext.BuildAsync(modelHistory, gen.UserMessage, tokenCounter,
                        memoryContext, gen.SystemInstruction, contextPolicy, sendToken);
            }
            if (turn.RequestedManuscript is not null && fitted.PromptTokens > ContextBudget.InputTokenBudget(contextPolicy))
                throw new InvalidOperationException(UiLanguage.Pick("未发送。当前稿和本次要求合起来超出了上下文容量，请缩短正文、分段发送或增大上下文。",
                    "Not sent. The manuscript and request exceed the context budget. Shorten the draft, send it in sections, or increase context."));
            var requestMessages = turn.RequestedManuscript?.Project(fitted.Messages) ?? fitted.Messages;
            var budget = ContextBudget.Plan(
                fitted.PromptTokens,
                effectiveContext,
                contract?.AnswerBudget(gen.RequestedMaxOutputTokens) ?? gen.RequestedMaxOutputTokens,
                thinking);
            var maxOutputTokens = budget.AnswerTokens;
            gen.AppliedMaxOutputTokens = maxOutputTokens;
            gen.ProgressBaseNote = null;
            if (IsViewingSession(gen.SessionId) && _shared.Generations.Count == 1)
                SetGenerationProgress(gen, FormatLiveGenerationProgress(gen, outputChars: 0));

            // Prefill continuation turns thinking off. A normal turn keeps the server think cap
            // separate from the answer budget.
            var generation = ChatGenerationOptions.FromSettings(
                _shared.Settings,
                _shared.ActiveModelSettings.ModelAlias,
                budget.MaxTokens,
                enableThinking: enableThinking,
                reasoningEnabled: thinking,
                thinkingTokens: budget.ThinkingTokens).WithImagesFrom(template)
                with
                {
                    SlotId = 0,
                    CachePrompt = !resetServerCache,
                    ReasoningEffort = effort,
                };
            if (literal is null) _shared.LastModelSessionId = gen.SessionId;

            var previousAssistant = gen.IsContinuation ? gen.RequestHistory[^1].Content : string.Empty;
            if (IsViewingSession(gen.SessionId))
            {
                EnsureLiveGenerationBubbles(gen);
                if ((gen.SubmittedEntry ?? gen.ReplyEntry) is { } anchor)
                    ScrollTranscriptToQuestion(anchor);
            }

            ChatCompletionResult completion;
            if (literal is not null)
            {
                sendToken.ThrowIfCancellationRequested();
                completion = new(literal, "stop", null, null);
            }
            else if (_shared.Settings.StreamResponses)
            {
                long lastUpdate = 0;
                completion = await client.CompleteStreamingAsync(requestMessages, generation, delta =>
                {
                    gen.Accumulated.Append(delta);
                    // Show the first fragment immediately, then batch Markdown updates.
                    if (lastUpdate != 0 && Stopwatch.GetElapsedTime(lastUpdate) < TimeSpan.FromMilliseconds(120)) return;
                    lastUpdate = Stopwatch.GetTimestamp();
                    // Prefill streams re-emit prior text then new tokens; snapshot is the full body.
                    var snapshot = gen.IsContinuation
                        ? AssistantContinuation.MergeResponse(previousAssistant, gen.Accumulated.ToString())
                        : gen.Accumulated.ToString();
                    // Only paint tokens onto this job's bubble while its session is on screen.
                    if (!IsViewingSession(gen.SessionId)) return;
                    DispatcherQueue.TryEnqueue(() =>
                    {
                        if (!IsViewingSession(gen.SessionId) || !ReferenceEquals(ActiveGeneration, gen)) return;
                        // Prefer the bubble created for this gen — never "last streaming in the list".
                        var live = gen.ReplyEntry;
                        if (live is null || !TranscriptItems.Contains(live))
                        {
                            live = FindStreamingReplyForGeneration(gen);
                            gen.ReplyEntry = live;
                        }
                        if (live is not { IsStreaming: true }) return;
                        latestVisible = snapshot;
                        live.UpdateStreamingText(snapshot);
                        TranscriptContentChanged();
                    });
                }, sendToken);

            }
            else
            {
                completion = await client.CompleteWithDetailsAsync(requestMessages, generation, sendToken);
            }

            var firstAnswer = completion.Content;
            var revised = false;
            var review = await ChatOutputReview.CheckAsync(contract, completion, async (instruction, token) =>
            {
                revised = true;
                gen.ProgressBaseNote = UiLanguage.Pick("正在按字数和格式要求修订回复…", "Revising the response to match the requested length and format…");
                if (IsViewingSession(gen.SessionId)) SetGenerationProgress(gen, TimedChatPhase(gen));
                var revision = generation with
                {
                    Stream = false, EnableThinking = false, ReasoningEffort = null, ReasoningBudget = null,
                    CachePrompt = true,
                };
                ChatMessage[] messages = contract?.TranslationRetry is { } translation
                    ? [.. requestMessages.SkipLast(1), new("user", translation)]
                    : [.. requestMessages, new("assistant", completion.Content), new("user", instruction)];
                var count = await client.ForTemplate(revision).CountAsync(messages, token);
                var available = ContextBudget.CalculateMaxOutputTokens(count, effectiveContext, maxOutputTokens);
                return await client.CompleteWithDetailsAsync(messages, revision with { MaxOutputTokens = available }, token);
            }, sendToken);
            completion = review.Result;
            if (literal is null && contract is null && !gen.IsContinuation && !gen.IsSegmentTurn && turn.Reference is null
                && !hasFiles && completion.FinishReason is (null or "stop") && !sendToken.IsCancellationRequested)
                completion = completion with { Content = ChatOutputContract.NormalizeLiteral(userPrompt, completion.Content) };
            var finalBody = gen.IsContinuation
                ? AssistantContinuation.MergeResponse(previousAssistant, completion.Content)
                : completion.Content;
            completion = completion with { Content = finalBody };
            gen.Accumulated.Clear();
            gen.Accumulated.Append(finalBody);
            if (IsViewingSession(gen.SessionId))
            {
                var live = FindStreamingReplyForGeneration(gen);
                if (live is not null) live.Complete(finalBody);
                else live = AppendTurn(TranscriptPresentationPolicy.AssistantLabel, finalBody, PrimaryText, turnId: gen.TurnId);
                gen.ReplyEntry = live;
            }

            if (gen.Settled) return;
            if (!gen.IsContinuation)
            {
                var mode = literal is not null
                    ? (packet?.Clarification is not null || turn.LocalClarification is not null ? "clarify" :
                        packet?.Context.Length > 0 ? "literal" : "fallback")
                    : turn.IgnoreMemory ? "ignored" : turn.Reference is not null || hasFiles || turn.IsBookRequest ? "explicit"
                    : turn.RequestedManuscript is not null ? "manuscript" : !gen.UseMemos ? "off"
                    : recallError is not null ? "failed" : !string.IsNullOrWhiteSpace(memoryContext) ? "model"
                    : packet?.Filtered == true ? "filtered" : "empty";
                gen.Evidence = AnswerEvidence.Capture(requestMessages, turn.EvidenceSources, packet, mode, gen.RequestHistory);
            }
            CommitGenerationReply(gen, completion, maxOutputTokens, memoryClient);
            gen.Settled = true;
            if (!_disposed && !sendToken.IsCancellationRequested && PlainValueTurn()
                && !revised && review.Warning is null && completion.FinishReason == "stop" && firstAnswer == finalBody
                && requestMessages.Count == gen.RequestHistory.Count + 1 && requestMessages[^1].Content != gen.UserMessage)
                _singleValuePrefix = new(gen.SessionId, gen.Session.History.ToArray(), requestMessages);
            if (!_disposed && !sendToken.IsCancellationRequested && images.Count == 1
                && turn.AttachmentSnapshot is [{ HasImageForModel: true } picture]
                && turn.Reference is null && !turn.IsSegmentTurn && turn.RegenerationRollback is null
                && IsViewingSession(gen.SessionId) && ReferenceEquals(modelManager, _shared.ModelManager)
                && CurrentAttachmentPolicy().AllowImage && !string.IsNullOrWhiteSpace(completion.Content))
                _recentImage.Remember(turn.ImageVersion, gen.SessionId, gen.TurnId, picture.FileName, images[0]);
            var styleChecks = ChatReferenceSearch.StyleWarnings(turn.Reference, turn.PlainPrompt ?? "",
                completion.Content, turn.AttachmentSnapshot ?? []);
            var factChecks=ReplyFacts(turn,completion.Content);
            if (styleChecks.Length > 0 && IsViewingSession(gen.SessionId))
                SetNotice(UiLanguage.Pick("只借写法时，请核对本次材料里没找到的信息：", "Style only. Check details absent from the new material: ")
                    + string.Join(UiLanguage.Pick("、", ", "), styleChecks), WarningText);
            else if (factChecks.Length>0 && IsViewingSession(gen.SessionId))
                SetNotice(string.Join("  ",factChecks),WarningText);
            else if (review.Warning is { } warning && IsViewingSession(gen.SessionId))
                SetNotice(UiLanguage.IsEnglish
                    ? "Length or format checks failed. The original response was kept."
                    : $"已保留原回复，仍需核对：{warning}。", WarningText);
        }
        catch (OperationCanceledException) when (sendToken.IsCancellationRequested)
        {
            if (gen.Settled) return;
            gen.Settled = true;
            CommitGenerationCancelled(gen);
        }
        catch (Exception error)
        {
            if (gen.Settled) return;
            gen.Settled = true;
            _failedChatGenerations.Add(gen.SessionId);
            if (gen.Submission.Api is not null && error is ChatApiRequestException { IsTransportInterruption: true }
                && gen.RegenerationRollback is null && TryCommitPartial(gen, "interrupted")) return;
            CommitGenerationFailed(gen, error is ChatApiRequestException rejection && UiLanguage.IsEnglish
                ? new InvalidOperationException(rejection.EnglishMessage) : error);
        }
        finally
        {
            clock.Stop();
            clock.Tick -= RefreshElapsed;
            if (_shared.Generations.TryGetValue(gen.SessionId, out var current) && ReferenceEquals(current, gen))
                _shared.Generations.Remove(gen.SessionId);
            try { gen.Cts.Dispose(); } catch { }
            RefreshComposerBusyState();
            UpdateContinueButtonState();
            RefreshSessionPicker();
            await StartNextChatQueuedAsync();
        }
    }

    private void EnqueueActiveChatTurn(ChatQueuedTurn turn)
    {
        _failedChatGenerations.Remove(turn.SessionId);
        var position = _shared.ChatQueue.Enqueue(turn);
        // A queue position belongs to the live status area, not the transcript.
        // Its lifetime ends as soon as this turn starts or is withdrawn.
        if (IsViewingSession(turn.SessionId))
            SetNotice(SessionJobQueue<ChatQueuedTurn>.FormatStatus(position), MutedText);
        // A queued edit owns its question, never the independent composer.
        CaptureActiveSession();
        PersistSessions();
        RefreshComposerBusyState();
        RefreshSessionPicker();
    }

    private bool CancelActiveChatQueue(bool restoreDraft = true)
    {
        if (!_shared.ChatQueue.TryRemove(_sessions.Active.Id, out var turn) || turn is null) return false;
        if (turn.RegenerationRollback is not null)
        {
            RestoreRegenerationRollback(_sessions.Active, turn.RegenerationRollback, turn.RegenerationDraftInput);
            RefreshComposerBusyState();
            SetNotice(UiLanguage.Pick("已取消排队并还原原对话。", "Queue cancelled and the original conversation was restored."), MutedText);
            return true;
        }
        var (restored, savedForLater) = RestoreSubmittedDraft(_sessions.Active, restoreDraft ? turn.RecoverDraft() : null);
        SetNotice(restored
            ? UiLanguage.Pick("已取消排队，原输入和附件已恢复。", "Queue cancelled; the original input and attachments were restored.")
            : savedForLater
                ? UiLanguage.Pick("已取消排队，当前新草稿已保留；可从输入参数菜单取回原提交。", "Queue cancelled; the newer draft was kept. Restore the original submission from input details.")
            : UiLanguage.Pick("已取消排队。", "Queue cancelled."), MutedText);
        RefreshQueuedChatNotices();
        RefreshComposerBusyState();
        return true;
    }

    private bool RefreshQueuedChatNotices()
    {
        if (_shared.ChatQueue.Position(_sessions.Active.Id) is not int place) return false;
        SetNotice(SessionJobQueue<ChatQueuedTurn>.FormatStatus(place), MutedText);
        return true;
    }

    private async Task StartNextChatQueuedAsync()
    {
        if (!_shared.DrainChatQueue || _shared.Generations.Count >= MaxParallelGenerations) return;
        if (VideoPanel?.IsGenerating == true) return;
        var next = _shared.ChatQueue.Dequeue();
        if (next is null) return;
        var session = _sessions.FindSubmission(next.SessionId);
        if (session is null)
        {
            await StartNextChatQueuedAsync();
            return;
        }
        RefreshQueuedChatNotices();
        await RunChatTurnAsync(next, session);
    }

    private TranscriptEntry? FindStreamingReplyForGeneration(SessionGeneration gen)
        => gen.ReplyEntry is { } reply && TranscriptItems.Contains(reply) ? reply : null;

    private static void CommitTranscript(ConversationSession session, SessionGeneration gen, string assistantMessage)
    {
        // UI rows (including queued and streaming rows) never own persisted chat history.
        var turns = (gen.RegenerationTranscriptBase ?? session.Transcript)
            .Where(t => SystemNoticePolicy.ShouldPersist(t.Label, t.Text) && t.TurnId != gen.TurnId)
            .ToList();
        turns.Add(new ConversationTurn("你", gen.VisibleUserText) { TurnId = gen.TurnId });
        turns.Add(new ConversationTurn(TranscriptPresentationPolicy.AssistantLabel, assistantMessage) { TurnId = gen.TurnId });
        if (gen.AttachmentWarning is { } warning)
            turns.Add(new ConversationTurn("SYSTEM", warning) { TurnId = gen.TurnId });
        session.Transcript = turns;
    }

    /// <summary>Replace the last assistant body after assistant-prefill continuation.</summary>
    private static void UpsertContinuedAssistantTranscript(ConversationSession session, string assistantMessage)
    {
        var turns = session.Transcript
            .Where(t => SystemNoticePolicy.ShouldPersist(t.Label, t.Text))
            .ToList();
        for (var i = turns.Count - 1; i >= 0; i--)
        {
            if (!TranscriptPresentationPolicy.IsAssistant(turns[i].Label)) continue;
            turns[i] = turns[i] with { Text = assistantMessage };
            session.Transcript = turns;
            session.UpdatedAt = DateTimeOffset.Now;
            return;
        }

        turns.Add(new ConversationTurn(TranscriptPresentationPolicy.AssistantLabel, assistantMessage));
        session.Transcript = turns;
        session.UpdatedAt = DateTimeOffset.Now;
    }

    private void CommitGenerationReply(
        SessionGeneration gen,
        ChatCompletionResult completion,
        int maxOutputTokens,
        MemosStdioClient? memoryClient)
    {
        var assistantMessage = completion.Content;
        var viewing = IsViewingSession(gen.SessionId);

        var apiScope = gen.Submission.Api?.Profile.ScopeId;

        // Always persist into the owning session object (never the currently viewed other session).
        if (gen.IsContinuation)
        {
            // Extend the same assistant turn — do not append a synthetic user/assistant pair.
            gen.Session.History = AssistantContinuation.ReplaceLastAssistant(
                gen.RequestHistory, assistantMessage).ToList();
            UpsertContinuedAssistantTranscript(gen.Session, assistantMessage);
        }
        else
        {
            if (gen.RegenerationRollback is { } previous && (previous.History.Count > gen.RequestHistory.Count + 2
                || gen.Session.Revisions.Any(r => !gen.RequestHistory.Any(m => m.TurnId == r.TurnId))))
            {
                var title = DisplayConversationTitle(gen.Session) + UiLanguage.Pick("（修改前）", " (before edit)");
                _sessions.KeepPreviousBranch(gen.Session, previous, title);
            }
            if (gen.RegenerationRollback is not null) gen.Session.LongFormPlan = null;
            gen.Session.History = gen.RequestHistory
                .Concat([new ChatMessage("user", gen.UserMessage) { TurnId = gen.TurnId, Sources = gen.Sources, ApiScopeId = apiScope,
                        ChapterSelection = gen.Submission.Api?.Chapter is not null },
                         new ChatMessage("assistant", assistantMessage) { TurnId = gen.TurnId, Evidence = gen.Evidence,
                        ChapterSelection = gen.Submission.Api?.Chapter is not null }])
                .ToList();
            CommitTranscript(gen.Session, gen, assistantMessage);
            if (gen.Submission.IgnoreMemory) _skipMemoryOnce.Remove(gen.SessionId);
            gen.Session.PruneRevisions();
            if (gen.Submission.RestoreInputOnCancel && gen.Session.TaskProgress is { } submitted
                && ReferenceEquals(submitted,gen.Submission.SubmittedProgress))
            {
                gen.Session.TaskProgress=submitted.AfterSuccess();
                if (viewing) RebuildChatAttachmentChips();
            }
            if (gen.Submission.Api is null && gen.Submission.RestoreInputOnCancel && gen.Session.SkippedRuleIds.Count > 0)
            {
                gen.Session.SkippedRuleIds.Clear();
                if (viewing) RebuildChatAttachmentChips();
            }
            gen.Session.PruneQuestionEdits();
        }
        // A disconnect still restores the draft. A prior context limit still prevents continuation.
        var stopReason = gen.ApiContextFull ? ChatApiHistory.ContextLimitReason : completion.FinishReason;
        gen.Session.History[^1] = ChatApiHistory.RecordReply(gen.Session.History[^1], apiScope, stopReason);
        var apiInterrupted = gen.Session.History[^1].ApiInterrupted;
        gen.Session.LastFinishReason = stopReason;
        gen.Session.UpdatedAt = DateTimeOffset.Now;
        gen.Session.SuggestTitleWhenDefault();

        // Advance segmented long-form progress after a real (non-prefill) segment turn.
        if (gen.IsSegmentTurn && gen.Session.LongFormPlan is { } plan)
        {
            LongFormPlanner.MarkSegmentCompleted(plan);
            if (!plan.Active)
                gen.Session.LongFormPlan = null;
        }

        _sessions.ApplySort();

        if (viewing)
        {
            if (!gen.IsContinuation && !gen.Session.IsTemporary)
                _inputHistory.Record(gen.Submission.PlainPrompt ?? gen.VisibleUserText, gen.TurnId);
            if (apiInterrupted) gen.ReplyEntry?.Complete(assistantMessage);
            gen.ReplyEntry?.SetApiInterrupted(apiInterrupted);
            if (!gen.IsContinuation || gen.Submission.Api is not null) RebuildChatAttachmentChips();

            if (VisibleTranscriptMatches(gen.Session))
            {
                TranscriptContentChanged();
            }
            else
            {
                var readingAnchor = CaptureTranscriptReadingAnchor();
                RebuildVisibleTranscriptFromSession(gen.Session, liveGen: null);
                RestoreTranscriptReadingPosition(readingAnchor);
            }
            // Save whatever is in the composer now, even if the response
            // came from an edited question or a draft was begun mid-answer.
            CaptureIntoSession(gen.Session);
        }
        if (apiInterrupted && completion.FinishReason == "interrupted" && gen.Submission.RecoverDraft() is { } draft)
            RestoreSubmittedDraft(gen.Session, draft);
        else
            PersistSessions();

        if (!apiInterrupted && gen.SaveLog && _chatLog is not null)
        {
            _chatLog.Enabled = true;
            try
            {
                _chatLog.RecordSuccessfulRound(
                    gen.IsContinuation ? ConversationExport.ContinueUserLabel : gen.VisibleUserText,
                    assistantMessage);
            }
            catch (Exception error)
            {
                if (viewing)
                {
                    SetNotice(UiLanguage.IsEnglish ? $"Could not write the log: {error.Message}" : $"日志写入失败：{error.Message}", WarningText);
                }
            }
        }

        if (gen.UseMemos && memoryClient is not null
            && !string.Equals(completion.FinishReason, "cancelled", StringComparison.OrdinalIgnoreCase))
        {
            var capturedClient = memoryClient;
            var memosSessionId = gen.MemosSessionId;
            var userMessage = gen.UserMessage;
            _shared.MemoryQueue.Enqueue(gen.SessionId, async cancellationToken =>
                await capturedClient.RememberAsync(userMessage, assistantMessage, memosSessionId, cancellationToken));
        }

        if (viewing)
        {
            var remaining = gen.Session.LongFormPlan;
            var cjk = CountCjkRough(assistantMessage);
            var elapsed = gen.StartedTimestamp == 0
                ? 0
                : (int)Stopwatch.GetElapsedTime(gen.StartedTimestamp).TotalSeconds;
            if (apiInterrupted)
            {
                if (_chatSaveWarningVersion != _noticeVersion)
                {
                    var status = stopReason switch
                    {
                        ChatApiHistory.ContextLimitReason when completion.FinishReason == "interrupted" =>
                            UiLanguage.Pick("上下文已满，连接中断。已保留部分回复，请核对服务记录并缩短前文。",
                                "Context full. Connection lost. Partial reply kept. Check provider records and shorten the history."),
                        ChatApiHistory.ContextLimitReason => UiLanguage.Pick("上下文已满，已保留部分回复。请缩短前文或选段。", "Context full. Partial reply kept. Shorten the history or excerpt."),
                        "length" when gen.Submission.Api?.Chapter is not null =>
                            UiLanguage.Pick("已达到 API 的回复长度上限。可从这条提问的编辑按钮重新选段并核对。",
                                "The API reply reached its limit. Edit the question to review a new passage request."),
                        "length" when ApiCanContinue =>
                            UiLanguage.Pick("已达到 API 的回复长度上限。可点「继续生成」。", "The API reply reached its limit. Select Continue to resume."),
                        "length" => UiLanguage.Pick("已达到 API 的回复长度上限。已保留部分回复。", "The API reply reached its limit. Partial reply kept."),
                        "interrupted" => UiLanguage.Pick("连接中断，已保留部分回复。重发前请核对服务记录。", "Connection interrupted. Partial reply kept. Check the provider before resending."),
                        _ => UiLanguage.Pick("已停止，已保留部分回复。", "Stopped. Partial reply kept."),
                    };
                    SetNotice(status + UiLanguage.Pick("新提问不会自动带入这一轮。", " New questions will exclude this exchange."), WarningText);
                }
            }
            else if (string.Equals(completion.FinishReason, "cancelled", StringComparison.OrdinalIgnoreCase))
                SetNotice(UiLanguage.IsEnglish
                    ? $"Stopped (about {cjk} CJK characters, {elapsed}s). Select Continue to resume from where it stopped."
                    : $"已停止（约 {cjk} 字，用时 {elapsed}s）。可点「{LongFormPlanner.PrefillContinueButtonLabel}」从中断处接着写。", WarningText);
            else if (gen.Submission.Api is { } api)
            {
                if (_chatSaveWarningVersion != _noticeVersion)
                {
                    var counts = !completion.Interim.OutputTokens && completion.PromptTokens is { } inputTokens
                        && completion.CompletionTokens is { } outputTokens
                        ? UiLanguage.Pick($"输入 {inputTokens}  输出 {outputTokens} 词元", $"{inputTokens} in  {outputTokens} out")
                        : UiLanguage.Pick("用量未完整返回", "Usage incomplete");
                    SetNotice(UiLanguage.Pick($"{api.Profile.Endpoint.Authority} 已回复，用时 {elapsed} 秒。", $"Reply from {api.Profile.Endpoint.Authority} in {elapsed}s.")
                        + "  " + counts, MutedText);
                }
            }
            else if (remaining is not null && remaining.Active)
                SetNotice(UiLanguage.IsEnglish
                    ? $"Segment {remaining.CompletedSegments}/{remaining.TotalSegments} completed (about {cjk} CJK characters, {elapsed}s; target about {remaining.TargetChars} characters). Select Continue to write the next segment."
                    : $"第 {remaining.CompletedSegments}/{remaining.TotalSegments} 段完成（约 {cjk} 字，用时 {elapsed}s，全文约 {remaining.TargetChars} 字）。点「{LongFormPlanner.NextSegmentButtonLabel}」续写。", MutedText);
            else if (gen.IsSegmentTurn && remaining is null)
                SetNotice(UiLanguage.IsEnglish ? $"All long-form segments are complete (last segment about {cjk} CJK characters, {elapsed}s)." : $"长文全部分段已完成（末段约 {cjk} 字，用时 {elapsed}s）。", MutedText);
            else if (string.Equals(completion.FinishReason, "length", StringComparison.OrdinalIgnoreCase))
                SetNotice(UiLanguage.IsEnglish
                    ? $"This response reached its {maxOutputTokens}-token limit (about {cjk} CJK characters, {elapsed}s). Select Continue or increase the output limit in Settings."
                    : $"已达本轮上限 {maxOutputTokens} token（约 {cjk} 字，用时 {elapsed}s）。可点「{LongFormPlanner.PrefillContinueButtonLabel}」接着写，或在设置中提高最大输出。", WarningText);
            else if (gen.IsContinuation)
                SetNotice(UiLanguage.IsEnglish ? $"Continued from where it stopped (this segment about {cjk} CJK characters, {elapsed}s)." : $"已从中断处继续（本段约 {cjk} 字，用时 {elapsed}s）。", MutedText);
            else if (elapsed < 3 && cjk < 200 && gen.ProgressNoticeVersion == _noticeVersion)
                SetNotice(UiLanguage.Pick("本轮完成。", "Reply complete."), MutedText);
            else if (elapsed >= 3 || cjk >= 200)
                SetNotice(UiLanguage.IsEnglish ? $"Response completed (about {cjk} CJK characters, {elapsed}s, limit {maxOutputTokens} tokens)." : $"本轮完成（约 {cjk} 字，用时 {elapsed}s，上限 {maxOutputTokens} token）。", MutedText);
        }
        else
        {
            if (!gen.Session.IsTemporary && apiInterrupted)
                SetNotice(UiLanguage.Pick($"会话「{gen.Session.Title}」已中断，保留了部分回复。",
                    $"Chat \"{gen.Session.Title}\" stopped in the background. Partial reply kept."), WarningText);
            else if (!gen.Session.IsTemporary) SetNotice(UiLanguage.IsEnglish ? $"Chat \"{gen.Session.Title}\" finished generating in the background." : $"会话「{gen.Session.Title}」已在后台生成完成。", MutedText);
        }
    }

    private bool VisibleTranscriptMatches(ConversationSession session)
    {
        var visible = TranscriptItems
            .Where(entry => SystemNoticePolicy.ShouldPersist(entry.Label, entry.Text))
            .ToArray();
        var canonical = session.Transcript
            .Where(turn => SystemNoticePolicy.ShouldPersist(turn.Label, turn.Text))
            .ToArray();
        if (visible.Length != canonical.Length) return false;

        for (var index = 0; index < visible.Length; index++)
        {
            if (visible[index].TurnId != canonical[index].TurnId
                || !string.Equals(visible[index].Label, canonical[index].Label, StringComparison.Ordinal)
                || !string.Equals(visible[index].Text, canonical[index].Text, StringComparison.Ordinal))
                return false;
        }
        return true;
    }

    private bool TryCommitPartial(SessionGeneration gen, string finishReason)
    {
        var partial = gen.ReceivedText;
        if (string.IsNullOrWhiteSpace(partial)) return false;
        if (gen.Submission.Api is null) partial = partial.Trim();
        var body = gen.IsContinuation
            ? AssistantContinuation.MergeResponse(gen.RequestHistory[^1].Content, partial) : partial;
        CommitGenerationReply(gen, new ChatCompletionResult(body, finishReason, null, null),
            _shared.Settings.MaxOutputTokens, memoryClient: null);
        return true;
    }

    private void RestoreContinuation(SessionGeneration gen, bool viewing, Exception? error = null)
    {
        var previous = gen.RequestHistory[^1];
        if (viewing) gen.ReplyEntry?.Complete(previous.Content);
        var limited = ChatApiHistory.TryRecordContinuationLimit(gen.Session, previous, gen.ApiContextFull);
        if (limited)
        {
            if (viewing)
            {
                gen.ReplyEntry?.SetApiInterrupted(true);
                CaptureIntoSession(gen.Session);
            }
            if (!PersistSessions()) return;
        }
        if (!viewing && gen.Session.IsTemporary) return;
        var notice = error is null
            ? viewing
                ? UiLanguage.Pick("已停止继续生成，已保留中断前的内容。", "Stopped continuing; the content before the interruption was kept.")
                : UiLanguage.Pick($"已停止会话「{gen.Session.Title}」的继续生成。", $"Stopped continuing chat \"{gen.Session.Title}\".")
            : viewing
                ? UiLanguage.Pick($"继续生成失败：{error.Message}", $"Could not continue generating: {error.Message}")
                : UiLanguage.Pick($"会话「{gen.Session.Title}」继续生成失败：{error.Message}", $"Could not continue generating chat \"{gen.Session.Title}\": {error.Message}");
        if (limited) notice += UiLanguage.Pick("上下文已满，请缩短前文或选段。", " Context full. Shorten the history or excerpt.");
        SetNotice(notice, error is null ? WarningText : ErrorText);
    }

    private void CommitGenerationCancelled(SessionGeneration gen)
    {
        var viewing = IsViewingSession(gen.SessionId);

        if (!gen.IsContinuation && gen.RegenerationRollback is not null)
        {
            RestoreRegenerationRollback(gen.Session, gen.RegenerationRollback, gen.RegenerationDraftInput);
            if (viewing)
                SetNotice(UiLanguage.Pick("重新生成已停止，原对话已保留。", "Regeneration stopped and the original conversation was kept."), WarningText);
            return;
        }

        if (TryCommitPartial(gen, "cancelled")) return;
        if (gen.IsContinuation)
        {
            RestoreContinuation(gen, viewing);
            return;
        }

        if (viewing) RemoveGenerationBubblesFromUi(gen);
        var (restored, savedForLater) = RestoreSubmittedDraft(gen.Session, gen.Submission.RecoverDraft());
        if (viewing)
        {
            SetNotice(restored
                ? UiLanguage.Pick("已停止生成，原输入和附件已恢复。", "Generation stopped; the original input and attachments were restored.")
                : savedForLater
                    ? UiLanguage.Pick("已停止生成，当前新草稿已保留；可从输入参数菜单取回原提交。", "Generation stopped; the newer draft was kept. Restore the original submission from input details.")
                : UiLanguage.Pick("已停止生成。", "Generation stopped."), WarningText);
        }
        else
        {
            if (!gen.Session.IsTemporary) SetNotice(UiLanguage.IsEnglish ? $"Stopped background generation for chat \"{gen.Session.Title}\"." : $"已停止会话「{gen.Session.Title}」的后台生成。", WarningText);
        }
    }

    private void CommitGenerationFailed(SessionGeneration gen, Exception error)
    {
        if (!gen.IsContinuation && gen.RegenerationRollback is not null)
        {
            RestoreRegenerationRollback(gen.Session, gen.RegenerationRollback, gen.RegenerationDraftInput);
            if (IsViewingSession(gen.SessionId))
                SetNotice(UiLanguage.IsEnglish
                    ? $"Could not regenerate. The original conversation was kept: {error.Message}"
                    : $"重新生成失败，原对话已保留：{error.Message}", ErrorText);
            return;
        }
        var viewing = IsViewingSession(gen.SessionId);
        if (gen.IsContinuation)
        {
            RestoreContinuation(gen, viewing, error);
            return;
        }

        if (viewing) RemoveGenerationBubblesFromUi(gen);
        var (restored, savedForLater) = RestoreSubmittedDraft(gen.Session, gen.Submission.RecoverDraft());
        if (viewing)
        {
            if (gen.Submission.RestoreInputOnCancel)
            {
                if (restored)
                {
                    SetNotice(UiLanguage.IsEnglish ? $"Could not send. The original input and attachments were restored: {error.Message}" : $"发送失败，原输入和附件已恢复：{error.Message}", ErrorText);
                }
                else
                {
                    SetNotice(savedForLater
                        ? UiLanguage.IsEnglish ? $"Could not send. The newer draft was kept; restore the original submission from input details: {error.Message}" : $"发送失败，当前新草稿已保留；可从输入参数菜单取回原提交：{error.Message}"
                        : UiLanguage.IsEnglish ? $"Could not send. The newer draft was kept: {error.Message}" : $"发送失败，当前新草稿已保留：{error.Message}", ErrorText);
                }
            }
            else
            {
                SetNotice(UiLanguage.IsEnglish ? $"Could not send: {error.Message}" : $"发送失败：{error.Message}", ErrorText);
            }
        }
        else
        {
            if (!gen.Session.IsTemporary) SetNotice(UiLanguage.IsEnglish ? $"Background generation failed for chat \"{gen.Session.Title}\": {error.Message}" : $"会话「{gen.Session.Title}」后台生成失败：{error.Message}", ErrorText);
        }
    }

    private async Task<MemosStdioClient> EnsureMemosAsync(CancellationToken token)
    {
        if (_shared.Paths is null) throw new InvalidOperationException(UiLanguage.Pick("项目路径尚未初始化", "Project paths are not initialized."));
        await _shared.MemosGate.WaitAsync(token);
        try
        {
            if (_shared.Memos is { IsStarted: true }) return _shared.Memos;
            if (_shared.Memos is not null) await _shared.Memos.DisposeAsync();
            _shared.Memos = new MemosStdioClient(
                "node.exe", _shared.Paths.McpServerScript, _shared.Paths.ProjectRoot, _shared.Paths.MemosConfigFile);
            await _shared.Memos.StartAsync(token);
            _ = await _shared.Memos.HealthAsync(token);
            return _shared.Memos;
        }
        finally
        {
            _shared.MemosGate.Release();
        }
    }

    private async Task DisposeMemosAsync(bool onlyIfDisabled = false)
    {
        await _shared.MemosGate.WaitAsync();
        try
        {
            if (onlyIfDisabled && _shared.Settings.UseMemos) return;
            if (_shared.Memos is null) return;
            await _shared.Memos.DisposeAsync();
            _shared.Memos = null;
        }
        finally
        {
            _shared.MemosGate.Release();
        }
    }

    private async void ClearButton_Click(object sender, RoutedEventArgs e)
    {
        var session = _sessions.Active;
        var discardManuscript=false;
        if (session.Manuscript is {HasWork:true})
        {
            var panel=new StackPanel {Spacing=8};
            panel.Children.Add(Identify(ChatNote(UiLanguage.Pick(
                "将清空消息和会话进度。保留当前稿时，已收录的选段和撤销记录会留在本会话。已导出的文件不受影响。",
                "Messages and progress will be cleared. Keeping the draft retains excerpts and undo history in this chat. Exported files are unaffected.")),
                "ClearConversationDraftInfo"));
            var result=await ChatDialog(UiLanguage.Pick("清空会话时如何处理当前稿","What to do with the draft"),
                panel,UiLanguage.Pick("保留当前稿","Keep draft"),UiLanguage.Pick("一起清除","Clear both")).ShowAsync();
            if (result==ContentDialogResult.None || _disposed || !ReferenceEquals(_sessions.Active,session)) return;
            discardManuscript=result==ContentDialogResult.Secondary;
        }
        else if (!await WorkspaceConfirmation.AskAsync(this, "ConfirmClearChat",
            UiLanguage.Pick("清空这段对话？", "Clear this chat?"),
            UiLanguage.Pick($"将清空「{DisplayConversationTitle(session)}」的消息和进度，停止当前回复。未发送的草稿和附件会保留。",
                $"Clear messages and progress in “{DisplayConversationTitle(session)}” and stop any reply. Unsent text and attachments will remain."),
            UiLanguage.Pick("清空消息", "Clear messages")) || _disposed || !ReferenceEquals(_sessions.Active, session)) return;
        // Clearing messages keeps the unsent draft, including a pending
        // submission. The normal cancellation path also protects a newer draft.
        CancelActiveChatQueue();
        // Clearing the session that is generating must stop that job first.
        if (ActiveGeneration is { } activeGen)
        {
            try { activeGen.Cts.Cancel(); } catch { }
            for (var i = 0; i < 80 && ReferenceEquals(FindGeneration(session.Id), activeGen); i++)
                await Task.Delay(50);
        }

        if (_sessions.FindSubmission(session.Id) is null) return;
        if (FindGeneration(session.Id) is not null)
        {
            if (IsViewingSession(session.Id)) SetNotice(UiLanguage.Pick("回复尚未停止，请稍后再清空。", "The reply has not stopped yet. Clear it after it stops."), WarningText);
            return;
        }
        var visible = IsViewingSession(session.Id);
        _failedChatGenerations.Remove(session.Id);
        session.Capture([], [], null, visible ? ChatDraftText(session) : null, visible ? _attachmentPaths : null);
        session.LongFormPlan = null;
        if (discardManuscript) session.Manuscript=null;
        session.TaskProgress = null;
        session.ReviewedCorrection = null;
        session.ProgressDismissed = false;
        session.ResetToDefaultTitle();
        if (visible)
        {
            ApplySessionToUi(session);
            AppendSystem(UiLanguage.Pick("已清空当前会话内容。其它会话与 MemOS/日志文件未被删除。", "The current chat was cleared. Other chats and MemOS/log files were not deleted."));
            ShowBriefNotice(UiLanguage.Pick("当前会话已清空。", "Current chat cleared."));
        }
        PersistSessions();
        RefreshSessionPicker();
        UpdateContinueButtonState();
    }

    private void NewSessionButton_Click(object sender, RoutedEventArgs e)
        => NewWorkspaceSession();

    private void NewChatSession()
    {
        ModeSelector.SelectedItem = ChatModeItem;
        // Free switch: current generation keeps running on the previous session.
        _sessions.CreateAndActivate(CaptureIntoSession);
        SetNotice(string.Empty, MutedText);
        ApplySessionToUi(_sessions.Active);
        PersistSessions();
        RefreshSessionPicker();
        RefreshComposerBusyState();
        if (_shared.Generations.Count > 0)
        {
            var titles = string.Join(UiLanguage.Pick("、", ", "), _shared.Generations.Values.Select(g => DisplayConversationTitle(g.Session)));
            SetNotice(UiLanguage.IsEnglish ? $"New chat created. Still generating in the background: {titles}." : $"已新建会话。后台仍在生成：{titles}。", MutedText);
        }
        InputBox.Focus(FocusState.Keyboard);
    }

    private async void DeleteSessionButton_Click(object sender, RoutedEventArgs e)
    {
        var session = _sessions.Active;
        if (session.IsTemporary || _sessions.Sessions.Count <= 1 || !await WorkspaceConfirmation.AskAsync(this, "ConfirmDeleteChat",
            UiLanguage.Pick("删除这段对话？", "Delete this chat?"),
            UiLanguage.Pick($"停止回复，将「{DisplayConversationTitle(session)}」及草稿移到回收站。",
                $"Stop the reply and move “{DisplayConversationTitle(session)}” and its draft to Trash. ") + RecoverLocation,
            UiLanguage.Pick("删除对话", "Delete chat")) || _disposed || !ReferenceEquals(_sessions.Active, session)) return;
        CancelActiveChatQueue(restoreDraft: true);
        if (ActiveGeneration is { } activeGen)
        {
            try { activeGen.Cts.Cancel(); } catch { }
            for (var i = 0; i < 80 && FindGeneration(activeGen.SessionId) is not null; i++)
                await Task.Delay(50);
        }

        if (_disposed || !ReferenceEquals(_sessions.Active, session)) return;
        if (FindGeneration(session.Id) is not null)
        {
            SetNotice(UiLanguage.Pick("回复还在停止中，请稍后再删除。", "The reply is still stopping. Try again shortly."), WarningText);
            return;
        }
        if (MoveActiveChat(session.Id, deleted: true))
            ShowBriefNotice(UiLanguage.Pick("已移到回收站。", "Moved to Trash. ") + RecoverLocation);
    }

    private void SessionPicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_suppressSessionPicker) return;
        if (SessionPicker.SelectedItem is not SessionPickerItem<ConversationSession> { Session: var selected }) return;
        if (selected.Id == _sessions.Active.Id) return;
        // Capture current UI (including in-progress stream bubbles), then show the other thread.
        // Generation for the previous session continues in the background.
        if (!_sessions.TryActivate(selected.Id, CaptureIntoSession, out var session))
        {
            RefreshSessionPicker();
            return;
        }

        SetNotice(string.Empty, MutedText);
        ApplySessionToUi(session, restoreDraft: true);
        PersistSessions();
        RefreshSessionPicker();
        RefreshComposerBusyState();
        if (RefreshQueuedChatNotices()) return;
        var background = OtherRunningGenerations(session.Id).Select(g => g.Session).ToList();
        var participants = background.Append(session);
        // Use the existing duplicate-title rule without exposing unsent drafts.
        var details = DuplicateChoiceDetails(participants, s => s.Id, DisplayConversationTitle, s => s.UpdatedAt,
            s => ConversationSession.ShortTitle(LastVisibleChatText(s) ?? "", 24));
        string Title(ConversationSession s) => details.TryGetValue(s.Id, out var detail)
            ? $"{ConversationSession.ShortTitle(DisplayConversationTitle(s), 24)} — {detail}"
            : DisplayConversationTitle(s);
        var currentTitle = Title(session);
        var others = background.Select(Title).ToList();
        if (FindGeneration(session.Id) is { } current)
            SetGenerationProgress(current, others.Count > 0
                ? UiLanguage.IsEnglish ? $"Returned to the generating chat: {currentTitle} (also in background: {string.Join(", ", others)})" : $"已回到生成中的会话：{currentTitle}（另有后台：{string.Join("、", others)}）"
                : UiLanguage.IsEnglish ? $"Returned to the generating chat: {currentTitle}" : $"已回到生成中的会话：{currentTitle}", WarningText);
        else if (others.Count > 0)
            SetNotice(UiLanguage.IsEnglish ? $"Current chat: {currentTitle} (generating in background: {string.Join(", ", others)})" : $"当前会话：{currentTitle}（后台生成中：{string.Join("、", others)}）", MutedText);
        else
            ShowMemoryWriteFailureForActiveSession();
    }

    private void CaptureActiveSession()
        => CaptureIntoSession(_sessions.Active);

    // Even an empty expanded editor owns the draft. Writing a failed prompt into
    // the hidden footer would leave its materials attached to the text saved here.
    private bool IsChatEditorExpanded => ExpandedEditorOverlay.IsHitTestVisible && _expandedEditorMode == ExpandedEditorMode.Chat;

    private string ChatDraftText(ConversationSession session)
    {
        var text = IsChatEditorExpanded ? ExpandedEditorText.Text : InputBox.Text;
        return _chatBrowse?.DraftForSave(session.Id, text) ?? text;
    }

    private void CaptureIntoSession(ConversationSession session)
    {
        // Never overwrite a background session with the currently viewed transcript/history.
        // Background sessions are updated only by CommitGeneration* using their own snapshot.
        if (_sessions.Sessions.Count > 0 && session.Id != _sessions.Active.Id)
            return;

        // A footer with no changes must not short-circuit capture of an
        // independent, in-place edit. Never copy the edited text to history.
        if (TranscriptItems.FirstOrDefault(item => item.IsEditing) is { } editing)
            session.QuestionDraft = CaptureQuestionDraft(session, editing);

        // Completed messages are committed by the owning generation only. Capturing
        // a draft must never regenerate UI rows or write a cancelled send as a prompt.
        CaptureComposerDraft(session, ChatDraftText(session));
    }

    private void CaptureComposerDraft(ConversationSession session, string draft)
    {
        if (session.DraftInput == draft && session.DraftAttachmentPaths.SequenceEqual(_attachmentPaths))
            return;
        session.DraftInput = draft;
        session.DraftAttachmentPaths = _attachmentPaths.ToList();
        session.UpdatedAt = DateTimeOffset.Now;
        _sessions.ApplySort();
    }

    // Cancellation, close and failed sends share the same draft, never model text.
    private (bool Restored, bool SavedForLater) RestoreSubmittedDraft(
        ConversationSession session, ConversationDraftRecovery? draft)
    {
        if (draft is null) return default;
        var viewing = !_disposed && IsViewingSession(session.Id);
        if (viewing) CaptureActiveSession();
        var restored = draft.RestoreOrKeep(session, viewing && (IsChatEditorExpanded || InputBox.Text.Length != 0));
        if (viewing && restored)
        {
            InputBox.Text = session.DraftInput;
            _attachmentPaths.Clear();
            _attachmentPaths.AddRange(session.DraftAttachmentPaths);
            RebuildChatAttachmentChips();
        }
        _sessions.ApplySort();
        PersistSessions();
        if (viewing && !restored) RefreshDraftRecoverySurface();
        return (restored, !restored);
    }

    private void RestoreRegenerationRollback(
        ConversationSession session,
        ConversationEdit.RegenerationRollback rollback,
        string? regenerationDraftInput)
    {
        ConversationEdit.RestoreRollback(session, rollback);
        var viewing = !_disposed && IsViewingSession(session.Id);
        if (viewing) RebuildVisibleTranscriptFromSession(session, liveGen: null);
        if (rollback.RecoverDraft(regenerationDraftInput) is { } draft)
            RestoreSubmittedDraft(session, draft);
        else
        {
            if (viewing) CaptureActiveSession();
            PersistSessions();
        }
        if (!viewing) return;
        UpdateContinueButtonState();
        RefreshSessionPicker();
    }

    private void RemoveGenerationBubblesFromUi(SessionGeneration gen)
    {
        if (gen.ReplyEntry is not null) TranscriptItems.Remove(gen.ReplyEntry);
        if (gen.SubmittedEntry is not null) TranscriptItems.Remove(gen.SubmittedEntry);
        gen.ReplyEntry = null;
        gen.SubmittedEntry = null;
    }

    private void EnsureLiveGenerationBubbles(SessionGeneration gen)
    {
        if (!IsViewingSession(gen.SessionId)) return;
        var partial = gen.ReceivedText;
        if (gen.IsContinuation)
        {
            var previous = gen.RequestHistory[^1].Content;
            var body = partial.Length == 0 ? previous : AssistantContinuation.MergeResponse(previous, partial);
            var current = TranscriptItems.LastOrDefault(item => item.IsAssistant
                && (gen.RequestHistory[^1].TurnId is null || item.TurnId == gen.TurnId));
            current?.ResumeStreaming(body);
            gen.ReplyEntry = current ?? AppendTurn(TranscriptPresentationPolicy.AssistantLabel, body,
                PrimaryText, isStreaming: true, turnId: gen.TurnId);
            return;
        }

        if (gen.SubmittedEntry is null || !TranscriptItems.Contains(gen.SubmittedEntry))
        {
            gen.SubmittedEntry = AppendTurn("你", gen.VisibleUserText, PrimaryText, turnId: gen.TurnId);
            gen.SubmittedEntry.SetSource(gen.Submission.Reference);
        }
        if ((gen.Submission.Api?.Stream ?? _shared.Settings.StreamResponses) && FindStreamingReplyForGeneration(gen) is null)
            gen.ReplyEntry = AppendTurn(TranscriptPresentationPolicy.AssistantLabel, partial,
                PrimaryText, isStreaming: true, turnId: gen.TurnId);
    }

    /// <summary>
    /// Rebuild the visible transcript from session data; attach live generation bubbles without
    /// reinterpreting an older completed assistant row as the current stream.
    /// </summary>
    private void RebuildVisibleTranscriptFromSession(ConversationSession session, SessionGeneration? liveGen,
        IReadOnlyList<ConversationTurn>? regenerationBase = null)
    {
        BeginTranscriptRebuild();
        TranscriptItems.Clear();

        var references = ChatReference.SentByTurn(session);
        var interrupted = session.History.Where(m => m.Role == "assistant" && m.ApiInterrupted && m.TurnId is not null)
            .Select(m => m.TurnId).ToHashSet(StringComparer.Ordinal);
        regenerationBase ??= liveGen?.RegenerationTranscriptBase;
        foreach (var turn in regenerationBase ?? session.Transcript)
        {
            if (string.Equals(turn.Label, "SYSTEM", StringComparison.OrdinalIgnoreCase))
            {
                if (SystemNoticePolicy.IsModelLifecycleNotice(turn.Text)
                    || SystemNoticePolicy.IsEmptySessionPlaceholder(turn.Label, turn.Text))
                    continue;
                AppendSystem(turn.Text);
                continue;
            }

            var entry = AppendTurn(turn.Label, turn.Text, PrimaryText, turnId: turn.TurnId);
            if (entry.IsAssistant && interrupted.Contains(turn.TurnId)) entry.SetApiInterrupted(true);
            if (entry.CanEdit && turn.TurnId is { } id && references.TryGetValue(id, out var quote)) entry.SetSource(quote);
            if (!entry.CanEdit || turn.TurnId is null || regenerationBase is not null) continue;
            if (session.QuestionDraft is { } draft)
            {
                if (turn.TurnId == draft.TurnId && OriginalQuestionInput(session, entry) is { } original)
                    entry.BeginEdit(draft.Restore(original), hadQuote: original.Reference is not null);
            }
            else if (liveGen is null && session.RetryEdit is { } retry && turn.TurnId == retry.TurnId)
                entry.BeginEdit(retry.Restore());
        }

        if (liveGen is not null && IsViewingSession(liveGen.SessionId))
        {
            liveGen.SubmittedEntry = null;
            liveGen.ReplyEntry = null;
            EnsureLiveGenerationBubbles(liveGen);
        }

        TranscriptContentChanged();
    }

    private void ApplySessionSortMode(SessionSortMode mode)
    {
        _sessions.SortMode = mode;
        RefreshSessionPicker();
    }

    private bool PersistSessions()
    {
        if (_shared.SessionStore is null || _sessions.Sessions.Count == 0) return false;
        try
        {
            _shared.SessionStore.Save(_sessions);
        }
        catch (Exception error)
        {
            SetNotice(UiLanguage.IsEnglish ? $"Could not save the chat: {error.Message}" : $"会话保存失败：{error.Message}", WarningText);
            _chatSaveWarningVersion = _noticeVersion;
            return false;
        }
        if (!_disposed && _chatSaveWarningVersion == _noticeVersion) SetNotice(string.Empty, MutedText);
        _chatSaveWarningVersion = null;
        return true;
    }

    private void ApplySessionToUi(ConversationSession session, bool restoreDraft = false)
    {
        _chatDetailId = restoreDraft && session.Transcript.Count == 0 && WorkspaceHistoryPolicy.HasConversationContent(session)
            ? session.Id : null;
        if (_chatDetailId != null) ChatDraftDetails.ChangeView(null, 0, null, true);
        ClearRequestPrefix();
        _recentImage.Clear();
        ClearNoticeAction();
        LeaveVoiceEditor();
        HidePassageAction();
        _inputHistory.Clear();
        _chatBrowse = null;
        InputBox.Text = session.DraftInput ?? string.Empty;
        if (InputBox.Text.Length > 0)
            InputBox.SelectionStart = InputBox.Text.Length;
        _attachmentPaths.Clear();
        _attachmentPaths.AddRange(session.DraftAttachmentPaths);
        ClearAttachmentNotice(changingSession: true);
        RebuildChatAttachmentChips();
        RefreshDraftRecoverySurface();
        SyncChatInstructionEditor(session);
        RefreshChatConnection(reload: true);

        var liveGen = FindGeneration(session.Id);
        if (session.Transcript.Count == 0)
        {
            BeginTranscriptRebuild();
            TranscriptItems.Clear();
            if (liveGen is not null) EnsureLiveGenerationBubbles(liveGen);
        }
        else
        {
            RebuildVisibleTranscriptFromSession(session, liveGen);
        }

        UpdateContinueButtonState();
    }

    private void SyncChatInstructionEditor(ConversationSession session)
    {
        // A Flyout stays in the visual tree during session-picker navigation.
        // Assign under the guard so the prior session's editor text cannot be
        // written back into the newly active session by TextChanged.
        _syncingInstructionEditor = true;
        try
        {
            ChatInstructionBox.Text = session.SystemInstruction ?? string.Empty;
            ChatInstructionPresetPicker.SelectedItem = null;
            ChatInstructionPresetNameBox.Text = string.Empty;
        }
        finally { _syncingInstructionEditor = false; }
    }

    private void RefreshSessionPicker()
    {
        _suppressSessionPicker = true;
        try
        {
            SessionPicker.ItemsSource = null;
            var details = DuplicateChoiceDetails(_sessions.Sessions, s => s.Id, DisplayConversationTitle, s => s.UpdatedAt,
                ChatSearchSummary);
            string ChoiceTitle(ConversationSession s) => details.TryGetValue(s.Id, out var detail)
                ? DisplayConversationTitle(s) + "  " + detail : DisplayConversationTitle(s);
            SessionPicker.ItemsSource = _sessions.Sessions
                .Select(session => new SessionPickerItem<ConversationSession>(session, session.Id, ChoiceTitle(session)))
                .ToList();
            var active = _sessions.Sessions.Count > 0 ? _sessions.Active : null;
            SessionPicker.SelectedItem = active is null ? null : ((IEnumerable<SessionPickerItem<ConversationSession>>)SessionPicker.ItemsSource)
                .FirstOrDefault(item => item.Session.Id == active.Id);
            ToolTipService.SetToolTip(SessionPicker, active is null ? null : ChoiceTitle(active));
            DeleteSessionButton.IsEnabled = _sessions.Sessions.Count > 1 && !_sessions.Active.IsTemporary;
            if (SelectedWorkspace != ChatModeItem)
            {
                UpdateChatClipState();
                return;
            }
            RecentChatCaption.Text = UiLanguage.Pick("最近对话", "Recent chats");
            RecentGlyph.Glyph = SecondRecentGlyph.Glyph = "\uE8BD";
            var eligible = _sessions.Sessions
                .Where(session => session != active && WorkspaceHistoryPolicy.HasConversationContent(session))
                .OrderByDescending(session => session.UpdatedAt);
            var recents = _reading.Workspaces.History("chat", eligible, session => session.Id)
                .Take(active?.IsTemporary == true ? 0 : 2).ToArray();
            var recent = recents.FirstOrDefault();
            UpdateChatClipState();
            void FillRecent(ConversationSession? session, Button button, TextBlock title, TextBlock preview)
            {
                button.Tag = session;
                var name = session is null ? "" : DisplayConversationTitle(session);
                var excerpt = !string.IsNullOrWhiteSpace(session?.DraftInput) ? session.DraftInput
                    : session?.Transcript.LastOrDefault(turn => !string.Equals(turn.Label, "SYSTEM", StringComparison.OrdinalIgnoreCase)
                        && !TranscriptPresentationPolicy.IsAssistant(turn.Label) && !string.IsNullOrWhiteSpace(turn.Text))?.Text;
                SetRecentText(title, preview, name, excerpt);
                var choice = session is null ? null : ChoiceTitle(session);
                AutomationProperties.SetName(button, UiLanguage.Pick("打开最近对话 ", "Open recent chat ") + choice);
                ToolTipService.SetToolTip(button, choice);
            }
            FillRecent(recent, ResumeRecentChat, RecentChatTitle, RecentChatPreview);
            FillRecent(recents.ElementAtOrDefault(1), SecondRecentChat, SecondRecentTitle, SecondRecentPreview);
            RefreshRailHistory();
            UpdateChatLandingLayout();
        }
        finally
        {
            _suppressSessionPicker = false;
        }
    }

    private void RefreshVideoSessionPicker()
    {
        if (SelectedWorkspace != VideoModeItem) return;
        RefreshWorkspaceApi(WorkspaceKind.Video);
        _suppressVideoSessionPicker = true;
        try
        {
            VideoSessionPicker.ItemsSource = null;
            var details = DuplicateChoiceDetails(VideoPanel.Sessions, s => s.Id, DisplayVideoTitle, s => s.UpdatedAt,
                s => string.IsNullOrWhiteSpace(s.DraftPrompt) ? s.LastPrompt ?? s.LastOutputPath : s.DraftPrompt);
            string ChoiceTitle(VideoSession s) => details.TryGetValue(s.Id, out var detail)
                ? DisplayVideoTitle(s) + "  " + detail : DisplayVideoTitle(s);
            VideoSessionPicker.ItemsSource = VideoPanel.Sessions
                .Select(session => new SessionPickerItem<VideoSession>(session, session.Id, ChoiceTitle(session)))
                .ToList();
            VideoSessionPicker.SelectedItem = ((IEnumerable<SessionPickerItem<VideoSession>>)VideoSessionPicker.ItemsSource)
                .FirstOrDefault(item => item.Session.Id == VideoPanel.ActiveSession.Id);
            DeleteVideoSessionButton.IsEnabled = VideoPanel.Sessions.Count > 1;
            RefreshRailHistory();
            UpdateStudioRecents();
            UpdateChatLandingLayout();
        }
        finally
        {
            _suppressVideoSessionPicker = false;
        }
    }

    private void NewVideoSession()
    {
        _writingOnHome = _welcomeSession = null;
        VideoPanel.NewSession();
        RefreshVideoSessionPicker();
        VideoPanel.ShowBackgroundNotice();
    }

    private async void ClearVideoSession_Click(object sender, RoutedEventArgs e)
    {
        var session = VideoPanel.ActiveSession;
        if (!await ConfirmVideoRemoval(session, clear: true) || _disposed || VideoPanel.ActiveSession.Id != session.Id) return;
        await VideoPanel.ClearActiveSessionAsync();
        RefreshVideoSessionPicker();
    }

    private Task<bool> ConfirmVideoRemoval(VideoSession session, bool clear)
        => WorkspaceConfirmation.AskAsync(this, clear ? "ConfirmClearVideo" : "ConfirmDeleteVideo",
            clear ? UiLanguage.Pick("清空视频会话？", "Clear video session?") : UiLanguage.Pick("删除视频会话？", "Delete video session?"),
            clear ? UiLanguage.Pick($"「{DisplayVideoTitle(session)}」的任务会停止，草稿和版本记录会移除。原素材和成片文件都会保留。",
                $"Stop work on “{DisplayVideoTitle(session)}” and remove its draft and version history. Source and output files remain.")
                : UiLanguage.Pick($"停止任务，将「{DisplayVideoTitle(session)}」移到回收站。", $"Stop work and move “{DisplayVideoTitle(session)}” to Trash. ") + RecoverLocation,
            clear ? UiLanguage.Pick("清空会话", "Clear session") : UiLanguage.Pick("删除会话", "Delete session"));

    private async void DeleteVideoSessionButton_Click(object sender, RoutedEventArgs e)
    {
        var session = VideoPanel.ActiveSession;
        if (VideoPanel.Sessions.Count <= 1 || !await ConfirmVideoRemoval(session, clear: false)
            || _disposed || VideoPanel.ActiveSession.Id != session.Id) return;
        if (!await VideoPanel.DeleteActiveSessionAsync())
        {
            VideoPanel.ShowWorkspaceNotice(UiLanguage.Pick("未移除视频记录。请检查任务状态和保存权限。", "Video record retained. Check job status and write access."));
            return;
        }

        RefreshVideoSessionPicker();
    }

    private void VideoSessionPicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_suppressVideoSessionPicker) return;
        if (VideoSessionPicker.SelectedItem is not SessionPickerItem<VideoSession> { Session: var selected }) return;
        if (selected.Id == VideoPanel.ActiveSession.Id) return;
        _writingOnHome = null;
        if (!VideoPanel.TryActivateSession(selected.Id))
        {
            RefreshVideoSessionPicker();
            return;
        }

        RefreshVideoSessionPicker();
        // The picker already names the active session. Do not overwrite its status.
        VideoPanel.ShowBackgroundNotice();
    }

    private void RefreshHanhuaSessionPicker()
    {
        if (SelectedWorkspace != HanhuaModeItem) return;
        RefreshWorkspaceApi(WorkspaceKind.Hanhua);
        _suppressHanhuaSessionPicker = true;
        try
        {
            HanhuaSessionPicker.ItemsSource = null;
            var details = DuplicateChoiceDetails(HanhuaPanel.Sessions, s => s.Id, DisplayHanhuaTitle, s => s.UpdatedAt,
                s => s.SourcePath, pathSummary: _ => true);
            string ChoiceTitle(HanhuaSession s) => details.TryGetValue(s.Id, out var detail)
                ? DisplayHanhuaTitle(s) + "  " + detail : DisplayHanhuaTitle(s);
            DeleteHanhuaSessionButton.IsEnabled = HanhuaPanel.Sessions.Count > 1;
            HanhuaSessionPicker.ItemsSource = HanhuaPanel.Sessions
                .Select(session => new SessionPickerItem<HanhuaSession>(session, session.Id, ChoiceTitle(session)))
                .ToList();
            HanhuaSessionPicker.SelectedItem = ((IEnumerable<SessionPickerItem<HanhuaSession>>)HanhuaSessionPicker.ItemsSource)
                .FirstOrDefault(item => item.Session.Id == HanhuaPanel.ActiveSession.Id);
            RefreshRailHistory();
            UpdateStudioRecents();
            UpdateChatLandingLayout();
        }
        finally
        {
            _suppressHanhuaSessionPicker = false;
        }
    }

    private void NewHanhuaSession()
    {
        _welcomeSession = null;
        HanhuaPanel.NewSession();
        RefreshHanhuaSessionPicker();
        HanhuaPanel.ShowBackgroundNotice();
    }

    private async void DeleteHanhuaSessionButton_Click(object sender, RoutedEventArgs e)
    {
        var session = HanhuaPanel.ActiveSession;
        if (HanhuaPanel.Sessions.Count > 1 && !await WorkspaceConfirmation.AskAsync(this, "ConfirmDeleteTranslation",
            UiLanguage.Pick("删除汉化任务？", "Delete translation task?"),
            UiLanguage.Pick($"取消排队，将「{DisplayHanhuaTitle(session)}」移到回收站。",
                $"Cancel any queue entry and move “{DisplayHanhuaTitle(session)}” to Trash. ") + RecoverLocation,
            UiLanguage.Pick("删除任务", "Delete task"))) return;
        if (_disposed || HanhuaPanel.ActiveSession.Id != session.Id) return;
        if (!HanhuaPanel.DeleteActiveSession(out var blocked))
        {
            HanhuaPanel.ShowWorkspaceNotice(blocked ?? UiLanguage.Pick("至少保留一个汉化任务。", "Keep at least one translation task."));
            return;
        }
        RefreshHanhuaSessionPicker();
    }

    private void HanhuaSessionPicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_suppressHanhuaSessionPicker) return;
        if (HanhuaSessionPicker.SelectedItem is not SessionPickerItem<HanhuaSession> { Session: var selected }) return;
        if (selected.Id == HanhuaPanel.ActiveSession.Id) return;
        if (!HanhuaPanel.TryActivateSession(selected.Id))
        {
            RefreshHanhuaSessionPicker();
            return;
        }
        RefreshHanhuaSessionPicker();
        HanhuaPanel.ShowBackgroundNotice();
    }

    private long? _exportProblemVersion;

    private void SetExportProblem(string message, SolidColorBrush brush)
    {
        SetNotice(message, brush);
        _exportProblemVersion = _noticeVersion;
    }

    private async void ExportButton_Click(object sender, RoutedEventArgs e)
    {
        if (IsActiveSessionGenerating())
        {
            SetExportProblem(UiLanguage.Pick("当前会话仍在生成，请停止或等完成后再导出。", "This chat is still generating. Stop it or wait for it to finish before exporting."), WarningText);
            return;
        }

        var turns = ConversationExport.FromTranscript(
            _sessions.Active.Transcript
                .Where(t => SystemNoticePolicy.ShouldPersist(t.Label, t.Text)
                    && !SystemNoticePolicy.IsEmptySessionPlaceholder(t.Label, t.Text))
                .Select(item => (item.Label, item.Text)));
        if (turns.Count == 0)
        {
            SetExportProblem(UiLanguage.Pick("当前窗口没有可导出的对话内容。", "There is no conversation content to export in this window."), WarningText);
            return;
        }

        await SaveMarkdownAsync(ConversationExport.ToMarkdown(turns), ConversationExport.SuggestFileName(DateTimeOffset.Now), revealInExplorer: true);
    }

    private void ShowChatSessions_Click(object sender, RoutedEventArgs args)
        => QueueStudioHistory(ReferenceEquals(sender, BrowseRecentChats) ? BrowseRecentChats : MoreButton);

    private void ConversationMenu_Opening(object sender, object args)
    {
        bool home = WorkspaceSessionBar.Visibility != Visibility.Visible;
        ChatReferencesGroup.Text = UiLanguage.Pick("引用资料", "References");
        ChatWritingGroup.Text = UiLanguage.Pick("写作与记忆", "Writing and memory");
        ChatVoiceGroup.Text = UiLanguage.Pick("语音", "Voice");
        ChatSessionGroup.Text = UiLanguage.Pick("会话与连接", "Chat and connections");
        ApiReviewPreviousParametersItem.Visibility = SelectedChatApi is { } activeApi
            && _parameterHistoryCandidates.TryGetValue(_sessions.Active.Id, out var candidate)
            && candidate.NewScope == activeApi.ScopeId ? Visibility.Visible : Visibility.Collapsed;
        ApiReviewPreviousParametersItem.Text = UiLanguage.Pick("接续参数变更前的问答…", "Continue previous-parameter exchanges…");
        ApiContextPreviewItem.Visibility = ChatUsesApi ? Visibility.Visible : Visibility.Collapsed;
        ApiContextPreviewItem.Text = UiLanguage.Pick("查看 API 发送范围…", "Review API context…");
        TemporaryChatMenu.Text = _sessions.Active.IsTemporary ? UiLanguage.Pick("转存或丢弃临时对话…", "Save or discard temporary chat…")
            : _sessions.Temporary != null ? UiLanguage.Pick("返回临时对话", "Return to temporary chat") : UiLanguage.Pick("新建临时对话…", "New temporary chat…");
        MemorySourcesMenu.Text = UiLanguage.Pick("停用的记忆来源…", "Suppressed memories…");
        MemorySourcesMenu.IsEnabled = ChatRuleMenuButton.IsEnabled = !_sessions.Active.IsTemporary;
        ChatWebReadMenu.Text = UiLanguage.Pick("读取公开网页…", "Read public webpage…");
        ChatClipsItem.Visibility = ChatDeleteItem.Visibility =
            home ? Visibility.Visible : Visibility.Collapsed;
        ChatNewItem.Visibility = home && ShowNewInHomeMenu ? Visibility.Visible : Visibility.Collapsed;
        ChatHistoryItem.Visibility = home && ShowHistoryInHomeMenu ? Visibility.Visible : Visibility.Collapsed;
        FillContinuationMenu(ChatBranchMenu, home);
        StudioChatHome.Visibility = home ? Visibility.Visible : Visibility.Collapsed;
        StudioChatHome.Text = UiLanguage.Pick("作品与往返…","Works and transfers…");
        ChatClipsItem.Text = UiLanguage.Pick("摘录夹", "Clips");
        ChatNewItem.Text = UiLanguage.Pick("新建对话", "New chat");
        ChatHistoryItem.Text = UiLanguage.Pick("全部会话", "All chats");
        ChatDeleteItem.Text = UiLanguage.Pick("删除会话", "Delete chat");
        ChatDeleteItem.IsEnabled = DeleteSessionButton.IsEnabled;
        SaveLatestReplyItem.Visibility = TranscriptItems.Any(item => TranscriptPresentationPolicy.IsAssistant(item.Label)
            && !string.IsNullOrWhiteSpace(item.Text)) ? Visibility.Visible : Visibility.Collapsed;
        SaveLatestReplyItem.IsEnabled = !IsActiveSessionGenerating();
    }

    private async void SaveLatestReply_Click(object sender, RoutedEventArgs e)
    {
        if (IsActiveSessionGenerating())
        {
            SetExportProblem(UiLanguage.Pick("请在回复完成后保存。", "Wait until the reply is complete before saving."), WarningText);
            return;
        }
        var reply = TranscriptItems.LastOrDefault(item => TranscriptPresentationPolicy.IsAssistant(item.Label)
            && !string.IsNullOrWhiteSpace(item.Text));
        if (reply is null)
        {
            SetNotice(UiLanguage.Pick("当前会话还没有可保存的回复。", "This chat has no reply to save yet."), MutedText);
            return;
        }
        await SaveMarkdownAsync(reply.Text, $"local-ai-reply-{DateTime.Now:yyyyMMdd-HHmmss}.md");
    }

    private async Task SaveMarkdownAsync(string markdown, string fileName, bool revealInExplorer = false)
    {
        var owner = _sessions.Active;
        bool Current() => !_disposed && ReferenceEquals(owner, _sessions.Active);
        // A retry supersedes only the previous export problem, never a newer attachment or task warning.
        if (_exportProblemVersion == _noticeVersion) SetNotice(string.Empty, MutedText);
        try
        {
            var picker = new Microsoft.Windows.Storage.Pickers.FileSavePicker(XamlRoot.ContentIslandEnvironment.AppWindowId)
            {
                SuggestedStartLocation = Microsoft.Windows.Storage.Pickers.PickerLocationId.DocumentsLibrary,
                SuggestedFileName = Path.GetFileNameWithoutExtension(fileName),
                DefaultFileExtension = ".md",
            };
            picker.FileTypeChoices.Add("Markdown", [".md"]);
            var file = await picker.PickSaveFileAsync();
            if (file is null)
            {
                if (Current()) ShowBriefNotice(UiLanguage.Pick("已取消导出。", "Export cancelled."));
                return;
            }

            await ConversationExport.SaveMarkdownAsync(file.Path, markdown);
            // Reveal the file in Explorer so the user can open it or its folder.
            if (revealInExplorer)
            {
                try
                {
                    ExplorerFileReveal.Show(file.Path);
                }
                catch
                {
                    // Saving succeeded even if Explorer is unavailable.
                }
            }

            if (Current()) ShowBriefNotice(UiLanguage.IsEnglish ? $"Saved: {file.Path}" : $"已保存：{file.Path}");
        }
        catch (Exception error)
        {
            if (Current()) SetExportProblem(UiLanguage.IsEnglish ? $"Export failed: {error.Message}" : $"导出失败：{error.Message}", ErrorText);
        }
    }

    private async void SettingsPanel_OpenLogsRequested(object? sender, EventArgs e)
    {
        if (_shared.Paths is null) return;
        try
        {
            var directory = Directory.CreateDirectory(_shared.Paths.LogsRoot);
            var folder = await StorageFolder.GetFolderFromPathAsync(directory.FullName);
            if (!await Launcher.LaunchFolderAsync(folder))
                throw new InvalidOperationException(UiLanguage.Pick("Windows 未能打开此文件夹。", "Windows could not open this folder."));
            SettingsPanel.ShowMemoryAndLogFeedback(UiLanguage.Pick("已打开日志目录。", "Log folder opened."));
        }
        catch (Exception error)
        {
            var message = UiLanguage.IsEnglish ? $"Could not open the log folder: {error.Message}" : $"无法打开日志目录：{error.Message}";
            SetNotice(message, WarningText);
            SettingsPanel.ShowMemoryAndLogFeedback(message);
        }
    }

    private async void SettingsPanel_MemoryAndLogSettingsChanged(object? sender, MemoryAndLogSettingsChangedEventArgs e)
    {
        if (_settingsStore is null) return;
        var previous = _shared.Settings;
        var candidate = previous with { UseMemos = e.UseMemos, SaveChatLogs = e.SaveChatLogs };
        try
        {
            _settingsStore.Save(candidate);
        }
        catch (Exception error)
        {
            var message = UiLanguage.IsEnglish ? $"Could not save settings: {error.Message}" : $"设置保存失败：{error.Message}";
            SettingsPanel.RestoreMemoryAndLogSettings(previous.UseMemos, previous.SaveChatLogs, message);
            SetNotice(message, ErrorText);
            return;
        }

        _shared.Settings = candidate;
        if (_chatLog is not null) _chatLog.Enabled = e.SaveChatLogs;
        if (previous.UseMemos && !e.UseMemos)
        {
            try
            {
                await _shared.MemoryQueue.DrainAsync();
                await DisposeMemosAsync(onlyIfDisabled: true);
            }
            catch (Exception error)
            {
                var message = UiLanguage.IsEnglish ? $"Could not clear memory: {error.Message}" : $"记忆清理失败：{error.Message}";
                SettingsPanel.ShowMemoryAndLogFeedback(message);
                SetNotice(message, WarningText);
            }
        }
    }

    private long? _editGuardNotice;

    private ChatTurnInput? OriginalQuestionInput(ConversationSession session, TranscriptEntry entry)
        => session.RetryEdit is { } retry && entry.TurnId == retry.TurnId ? retry.Restore()
            : ConversationEdit.GetInput(session, entry.TurnId, entry.Text, OccurrenceFromEnd(entry));

    private ChatQuestionDraft? CaptureQuestionDraft(ConversationSession session, TranscriptEntry entry)
        => entry.TurnId is { } id && OriginalQuestionInput(session, entry) is { } original
            ? ChatQuestionDraft.Capture(id, original, new(entry.EditText, entry.EditFiles, entry.EditQuote))
            : null;

    private bool HasUnsavedQuestionEdit(ConversationSession session, TranscriptEntry entry)
    {
        if (CaptureQuestionDraft(session, entry) is not null) return true;
        // A restored retry can still differ from the sent question even if the
        // user hasn't typed anything since reopening it. There is only one retry slot.
        if (session.RetryEdit is not { } retry || retry.TurnId != entry.TurnId) return false;
        var sent = ConversationEdit.GetInput(session, retry.TurnId, entry.Text, 0);
        return sent is null || ChatQuestionDraft.Capture(retry.TurnId, sent, retry.Restore()) is not null;
    }

    private async void EditUserMessageButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: TranscriptEntry entry }) return;
        if (!entry.CanEdit) return;
        if (IsActiveSessionGenerating())
        {
            SetNotice(UiLanguage.Pick("当前会话仍在生成中，请先停止或等完成后再改提问。", "This chat is still generating. Stop it or wait for it to finish before editing the prompt."), WarningText);
            return;
        }

        if (TranscriptItems.FirstOrDefault(item => item.IsEditing) is { } editing)
        {
            if (ReferenceEquals(editing, entry)) return;
            if (HasUnsavedQuestionEdit(_sessions.Active, editing))
            {
                ScrollTranscriptToQuestion(editing);
                var before = _noticeVersion;
                ShowBriefNotice(UiLanguage.Pick("上一条提问还有修改。请先重新生成或取消编辑。",
                    "Another question has unsaved changes. Regenerate or cancel that edit first."));
                if (before != _noticeVersion) _editGuardNotice = _noticeVersion;
                return;
            }
            editing.CancelEdit();
            _sessions.Active.QuestionDraft = null;
        }
        // A position-only match cannot own an unsent edit after a switch or restart.
        if (entry.TurnId is null || OriginalQuestionInput(_sessions.Active, entry) is not { } input)
        {
            await ReviewUnmatchedTurnAsync(entry);
            return;
        }
        var index = _sessions.Active.History.FindIndex(m => m.Role == "user" && m.TurnId == entry.TurnId);
        if (ChapterHistory.RequiresReview(_sessions.Active.History, index))
        {
            await RevisitChapterAsync(_sessions.Active, index);
            return;
        }
        entry.BeginEdit(input);
        ScrollTranscriptToQuestion(entry);
    }

    private void CancelEditUserMessageButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: TranscriptEntry entry })
        {
            if (!TranscriptItems.Contains(entry)) return;
            entry.CancelEdit();
            if (_editGuardNotice == _noticeVersion) DismissBriefNotice();
            var session = _sessions.Active;
            if (session.QuestionDraft?.TurnId == entry.TurnId) session.QuestionDraft = null;
            if (session.RetryEdit?.TurnId == entry.TurnId) session.RetryEdit = null;
            CaptureActiveSession();
            PersistSessions();
        }
    }

    private async void RegenerateUserMessageButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: TranscriptEntry entry }) await RegenerateEditedAsync(entry);
    }

    private async Task RegenerateEditedAsync(TranscriptEntry entry, bool skipMissing = false)
    {
        if (IsActiveSessionGenerating())
        {
            SetNotice(UiLanguage.Pick("当前会话仍在生成中，请先停止或等完成后再重新生成。", "This chat is still generating. Stop it or wait for it to finish before regenerating."), WarningText);
            return;
        }

        if (!entry.IsEditing || !TranscriptItems.Contains(entry)) return;
        // Resolve the edited question in its own context. The composer may
        // already contain a completely different draft and selected passage.
        var editingOwner=_sessions.Active;
        if (await PrepareQuotesAsync(editingOwner,entry.EditText,entry,skipMissing)==ContentDialogResult.None ||
            _disposed || !ReferenceEquals(editingOwner,_sessions.Active) || !entry.IsEditing ||
            !TranscriptItems.Contains(entry) || IsActiveSessionGenerating()) return;
        var occurrenceFromEnd = OccurrenceFromEnd(entry);
        var owner = _sessions.Active;
        var entered = new ChatTurnInput(entry.EditText, entry.EditFiles, entry.EditQuote);
        if (!ConversationEdit.TryPrepareRegenerate(
                _history,
                owner.Transcript,
                entry.Text,
                occurrenceFromEnd,
                entry.EditText,
                out var prepared,
                out var error,
                entry.TurnId,
                entered)
            || prepared is null)
        {
            SetNotice(error ?? UiLanguage.Pick("这条提问无法重新生成。", "This prompt cannot be regenerated."), WarningText);
            return;
        }
        // Preparing the API request trims the prompt. A rejected review or a
        // failed retry must restore what the author actually typed.
        var recoveryInput = owner.ApiScopeId is null ? prepared.Input : entered;
        var editDraft = prepared.VisibleUserText != entry.Text || recoveryInput.Prompt != prepared.Input.Prompt
            ? recoveryInput.Prompt : null;
        var rollback = ConversationEdit.CaptureRollback(owner, entry.TurnId, recoveryInput);
        // A different connection must not inherit this edit as an ordinary draft on refusal.
        if (owner.ApiScopeId is not null && ApiEditProblem(SelectedChatApi, rollback, prepared.History) is { } sourceWarning)
        {
            SetNotice(sourceWarning, WarningText);
            return;
        }
        // The existing regeneration path now owns failure/close recovery.
        owner.QuestionDraft = null;

        // Keep the persisted branch unchanged until a replacement answer
        // succeeds. The visible preview is allowed to show the proposed
        // branch, but a crash or ordinary close can still reopen the old one.
        RebuildVisibleTranscriptFromSession(owner, liveGen: null, regenerationBase: prepared.Transcript);
        UpdateContinueButtonState();
        var accepted = await SendAsync(
            forcedUserMessage: prepared.ModelUserText,
            displayUserLabel: prepared.VisibleUserText,
            skipAttachments: true,
            regenerationRollback: rollback,
            regenerationDraftInput: editDraft,
            requestHistoryOverride: prepared.History,
            regenerationTranscriptBase: prepared.Transcript,
            editedInput: prepared.Input, skipMissing:skipMissing);
        if (!accepted)
            RestoreRegenerationRollback(owner, rollback, editDraft);
    }

    private static FrameworkElement? FindTranscriptMessageTextOwner(DependencyObject root)
    {
        if (root is MarkdownPresenter) return root as FrameworkElement;
        if (root is TextBlock { IsTextSelectionEnabled: true }) return root as FrameworkElement;
        for (var index = 0; index < VisualTreeHelper.GetChildrenCount(root); index++)
        {
            var owner = FindTranscriptMessageTextOwner(VisualTreeHelper.GetChild(root, index));
            if (owner is not null) return owner;
        }
        return null;
    }

    private void OpenAssistantReplyButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: TranscriptEntry { IsAssistant: true } entry } source) return;
        ShowExpandedEditor(
            ExpandedEditorMode.ReadOnly,
            UiLanguage.Pick("完整回复", "Full response"),
            MarkdownPresentation.ToPlainText(entry.Text),
            UiLanguage.Pick("关闭", "Close"),
            returnFocus: source);
    }

    private void AppendSystem(string text, bool dedupeIdentical = false)
    {
        if (SystemNoticePolicy.IsEmptySessionPlaceholder("SYSTEM", text))
        {
            SetNotice(text, MutedText);
            return;
        }

        if (dedupeIdentical
            && TranscriptItems.Any(item =>
                string.Equals(item.Label, "SYSTEM", StringComparison.OrdinalIgnoreCase)
                && string.Equals(item.Text, text, StringComparison.Ordinal)))
        {
            return;
        }

        // Strip stale lifecycle rows restored from older sessions.json (pre-filter versions).
        if (SystemNoticePolicy.IsModelLifecycleNotice(text))
        {
            for (var i = TranscriptItems.Count - 1; i >= 0; i--)
            {
                var item = TranscriptItems[i];
                if (string.Equals(item.Label, "SYSTEM", StringComparison.OrdinalIgnoreCase)
                    && SystemNoticePolicy.IsModelLifecycleNotice(item.Text))
                {
                    TranscriptItems.RemoveAt(i);
                }
            }
        }

        var entry = AppendFormatted("SYSTEM", text, MutedText, 12);
        ScrollTranscriptToEnd(entry);
    }

    private TranscriptEntry AppendTurn(string speaker, string text, SolidColorBrush speakerColor, bool isStreaming = false, string? turnId = null)
    {
        // Role labels are display text, not enum keys; new assistant rows use the generic AI label.
        return AppendFormatted(speaker, text, speakerColor, 13, isStreaming, turnId);
    }

    private TranscriptEntry AppendFormatted(string label, string text, SolidColorBrush labelColor, double labelSize, bool isStreaming = false, string? turnId = null)
    {
        var entry = new TranscriptEntry(
            label,
            text,
            labelColor,
            labelSize,
            isStreaming) { TurnId = turnId };
        entry.SetBrandIcon(AppearanceController.IconBitmap(AppearanceController.Current.IconId, 64));
        TranscriptItems.Add(entry);
        return entry;
    }

    private void ScrollTranscriptToEnd(TranscriptEntry entry)
    {
        DispatcherQueue.TryEnqueue(() =>
        {
            TranscriptList.ScrollIntoView(entry);
        });
    }

    private void ScrollTranscriptToQuestion(TranscriptEntry questionEntry)
    {
        _keepTranscriptAtEnd = false;
        _pendingTranscriptLatestRevision = null;
        DispatcherQueue.TryEnqueue(() =>
        {
            TranscriptList.UpdateLayout();
            TranscriptList.ScrollIntoView(questionEntry, ScrollIntoViewAlignment.Leading);
            TranscriptContentChanged();
        });
    }

    private ChatAttachmentPolicy CurrentAttachmentPolicy()
        => (_shared.Settings.ChatAttachments ?? ChatAttachmentPolicy.SafeDefaults).Normalized();

    private void SaveChatAttachmentDraft(ConversationSession owner)
    {
        CaptureIntoSession(owner);
        PlaceNewCommand();
        // Attachment-only edits do not raise TextChanged. Use the same one-shot
        // retry as a restored draft, without capturing this owner's UI again.
        if (!PersistSessions()) ScheduleChatDraftSave(retry: true);
    }

    private async void AttachChatFileButton_Click(object sender, RoutedEventArgs e)
    {
        var policy = CurrentAttachmentPolicy();
        var extensions = policy.AllowedExtensions();
        if (extensions.Count == 0)
        {
            SetNotice(UiLanguage.Pick("设置里至少打开一种聊天附件类型。", "Enable at least one chat attachment type in Settings."), WarningText);
            return;
        }

        if (_attachmentPaths.Count >= policy.MaxFiles)
        {
            SetNotice(UiLanguage.IsEnglish ? $"You can attach at most {policy.MaxFiles} files." : $"附件最多 {policy.MaxFiles} 个。", WarningText);
            return;
        }

        var owner = _sessions.Active;
        try
        {
            var picker = new Microsoft.Windows.Storage.Pickers.FileOpenPicker(XamlRoot.ContentIslandEnvironment.AppWindowId)
            {
                SuggestedStartLocation = Microsoft.Windows.Storage.Pickers.PickerLocationId.DocumentsLibrary,
                ViewMode = Microsoft.Windows.Storage.Pickers.PickerViewMode.List,
            };
            foreach (var extension in extensions)
                picker.FileTypeFilter.Add(extension);
            var files = await picker.PickMultipleFilesAsync();
            if (_disposed || !ReferenceEquals(owner, _sessions.Active) || files is null || files.Count == 0) return;
            var remaining = CurrentAttachmentPolicy().MaxFiles - _attachmentPaths.Count;
            _attachmentPaths.AddRange(ChatAttachmentComposer.AdditionalPaths(
                _attachmentPaths, files.Select(file => file.Path), remaining));
            ClearAttachmentNotice();
            RebuildChatAttachmentChips();
            SaveChatAttachmentDraft(owner);
        }
        catch (Exception error)
        {
            if (_disposed || !ReferenceEquals(owner, _sessions.Active)) return;
            SetNotice(UiLanguage.IsEnglish ? $"Could not choose attachments: {error.Message}" : $"选择附件失败：{error.Message}", ErrorText);
        }
    }

    private void RebuildChatAttachmentChips()
    {
        if (ChatAttachmentsHost is null) return;
        RefreshChatDraftDetails();
        ChatAttachmentsHost.Items.Clear();
        AddTemporaryChip();
        AddMemorySkipChip();
        AddApiParameterCandidateChip();
        AddApiContextBoundaryChip();
        if (_sessions.Active.DraftReference is { } quote) AddChatReferenceChip(quote);
        AddSessionInstructionChip();
        AddRuleChip();
        AddProgressChip();
        AddPendingChangesChip();
        AddManuscriptChip();
        var loaded = LoadAttachments();
        var budget = AttachmentBudget(loaded.Attachments);
        foreach (var path in _attachmentPaths.ToArray())
        {
            var current = path;
            var name = AttachmentLabel(current, _attachmentPaths);
            var attachment = loaded.FindByPath(current);
            var clear = new Button
            {
                Content = new FontIcon { Glyph = "\uE74D", FontSize = 13 },
                Width = 28, Height = 28, Padding = new Thickness(0),
                Style = (Style)Application.Current.Resources["ToolbarButtonStyle"],
            };
            AutomationProperties.SetAutomationId(clear, "RemoveChatAttachment_" + _attachmentPaths.IndexOf(current));
            AutomationProperties.SetName(clear, UiLanguage.Pick("清除 ", "Remove ") + name);
            ToolTipService.SetToolTip(clear, UiLanguage.Pick("移除附件", "Remove attachment"));
            clear.Click += (_, _) =>
            {
                _attachmentPaths.Remove(current);
                ClearAttachmentNotice();
                RebuildChatAttachmentChips();
                SaveChatAttachmentDraft(_sessions.Active);
            };
            var row = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 2 };
            var preview = MaterialAction(string.IsNullOrWhiteSpace(name) ? UiLanguage.Pick("未命名", "Untitled") : name,
                "PreviewChatAttachment_" + _attachmentPaths.IndexOf(current));
            preview.Content = new TextBlock
            {
                Text = string.IsNullOrWhiteSpace(name) ? UiLanguage.Pick("未命名", "Untitled") : name,
                MaxWidth = 112, TextTrimming = TextTrimming.CharacterEllipsis,
            };
            AutomationProperties.SetName(preview, UiLanguage.Pick("查看附件：", "Preview attachment: ") + name);
            preview.Click += (_, _) => PreviewChatAttachment(attachment?.Path ?? current, attachment, name);
            if (attachment?.HasImageForModel == true && ChatAttachmentThumbnail(attachment.Path) is { } thumbnail)
            {
                thumbnail.Width = thumbnail.Height = 28;
                AutomationProperties.SetName(thumbnail, UiLanguage.Pick("图片缩略图：", "Image thumbnail: ") + name);
                row.Children.Add(thumbnail);
            }
            row.Children.Add(preview);
            var replace = new Button
            {
                Content = new FontIcon { Glyph = "\uE72C", FontSize = 13 },
                Width = 28, Height = 28, Padding = new Thickness(0),
                Style = (Style)Application.Current.Resources["ToolbarButtonStyle"],
            };
            AutomationProperties.SetAutomationId(replace, "ReselectChatAttachment_" + _attachmentPaths.IndexOf(current));
            AutomationProperties.SetName(replace, UiLanguage.Pick("重新选择 ", "Reselect ") + name);
            ToolTipService.SetToolTip(replace, UiLanguage.Pick("重新选择附件", "Reselect attachment"));
            var owner = _sessions.Active;
            replace.Click += async (_, _) =>
            {
                var previousNotice = _noticeVersion;
                var file = await PickReplacementAsync();
                var index = _attachmentPaths.IndexOf(current);
                if (file is null || !ReferenceEquals(owner, _sessions.Active) || index < 0) return;
                var others = _attachmentPaths.Where((_, i) => i != index);
                if (ChatAttachmentComposer.AdditionalPaths(others, [file.Path], 1).Count == 0)
                {
                    if (previousNotice == _noticeVersion && !_showingUnavailableAttachments)
                    {
                        ShowBriefNotice(UiLanguage.Pick("文件已在附件中。", "This file is already attached."));
                        if (_briefNoticeVersion == _noticeVersion) _attachmentNoticeVersion = _noticeVersion;
                    }
                    return;
                }
                _attachmentPaths[index] = file.Path;
                _attachmentPreviewKey = null;
                RebuildChatAttachmentChips();
                SaveChatAttachmentDraft(owner);
                if (previousNotice == _noticeVersion)
                {
                    ClearAttachmentNotice();
                    ShowBriefNotice(UiLanguage.Pick("已重新选择附件，请核对后发送。", "File reselected. Review before sending."));
                    if (_briefNoticeVersion == _noticeVersion) _attachmentNoticeVersion = _noticeVersion;
                }
            };
            row.Children.Add(replace);
            ToolTipService.SetToolTip(row, attachment?.Error ?? (attachment?.HasImageForModel == true
                ? UiLanguage.Pick("图片仅随本次消息发送；点击名称预览。", "Image is used only for this message; select its name to preview.")
                : attachment?.Truncated == true
                    ? UiLanguage.Pick("已按单文件读取上限截断；点击名称查看实际读入内容。", "Truncated at the per-file limit; select its name to inspect the text.")
                    : UiLanguage.Pick("点击名称预览附件。", "Select its name to preview the attachment.")));
            row.Children.Add(clear);
            ChatAttachmentsHost.Items.Add(row);
        }

        // Keep the estimate in the normal reading flow: a tooltip is useful
        // for detail, but it should not be the only way to discover that text
        // will be left out of the next request.
        if (loaded.Attachments.Any(file => file.HasTextForModel))
        {
            var estimate = budget.OmittedCharacters > 0
                ? UiLanguage.IsEnglish
                    ? $"Estimated this turn: {budget.IncludedCharacters:N0} characters read; {budget.OmittedCharacters:N0} omitted."
                    : $"预计本次读入 {budget.IncludedCharacters:N0} 字；另有 {budget.OmittedCharacters:N0} 字会省略。"
                : UiLanguage.IsEnglish
                    ? $"Estimated this turn: {budget.IncludedCharacters:N0} characters read."
                    : $"预计本次读入 {budget.IncludedCharacters:N0} 字。";
            ChatAttachmentsHost.Items.Add(Identify(new TextBlock
            {
                Text = estimate, TextWrapping = TextWrapping.Wrap,
                Style = (Style)Application.Current.Resources["ComposerMetaTextStyle"],
            }, "ChatAttachmentBudget"));
        }

        ChatAttachmentsHost.Visibility = ChatAttachmentsHost.Items.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
        if (_attachmentPaths.Count == 0) ToolTipService.SetToolTip(ChatAttachmentsHost, null);
        else if (loaded.Attachments.Any(file => file.HasImageForModel))
            ToolTipService.SetToolTip(ChatAttachmentsHost, UiLanguage.Pick(
                "单独发送一张图后，可直接追问“那右下角呢”。切换会话、换模型或换话题后请重选。历史只保存图片名。",
                "Send one image and ask about it in the next message. Reattach after switching chats, models or topics. History keeps only the file name."));
        else if (budget.OmittedCharacters > 0)
            ToolTipService.SetToolTip(ChatAttachmentsHost, UiLanguage.IsEnglish ? $"Estimate: this message can include up to {budget.IncludedCharacters:N0} characters; {budget.OmittedCharacters:N0} more characters will be omitted for the current context. The model tokenizer verifies this before sending." : $"估算：本次发送最多读入 {budget.IncludedCharacters:N0} 字，另有 {budget.OmittedCharacters:N0} 字会因当前上下文空间省略。发送前会按模型实际 tokenizer 复核。");
        else ToolTipService.SetToolTip(ChatAttachmentsHost, UiLanguage.IsEnglish ? $"Estimate: this message will include {budget.IncludedCharacters:N0} characters. The model tokenizer verifies this before sending." : $"估算：本次发送将读入 {budget.IncludedCharacters:N0} 字。发送前会按模型实际 tokenizer 复核。");
        UpdateChatComposerLayout();
    }

    private ChatAttachmentBudget AttachmentBudget(IReadOnlyList<ChatAttachment> attachments)
    {
        var context = _shared.ModelManager?.EffectiveContextSize > 0 ? _shared.ModelManager.EffectiveContextSize : _shared.Settings.ContextSize;
        var output = Math.Min(_shared.Settings.MaxOutputTokens, Math.Max(256, context / 3));
        var tokens = ContextBudget.InputTokenBudget(new ContextWindowPolicy(context, output, _shared.Settings.MaxHistoryRounds));
        var availableCharacters = Math.Max(0, tokens * 3 - (InputBox.Text?.Length ?? 0));
        return ChatAttachmentComposer.FitToContext(attachments, availableCharacters);
    }

    private ChatAttachmentLoadResult LoadAttachments(bool refresh = false)
    {
        var policy = CurrentAttachmentPolicy();
        var key = string.Join("\u001F", _attachmentPaths) + "\u001E" + policy;
        if (!refresh && _attachmentPreviewKey == key && _attachmentPreview is not null) return _attachmentPreview;
        _attachmentPreview = ChatAttachmentComposer.Load(_attachmentPaths, policy);
        _attachmentPreviewKey = key;
        return _attachmentPreview;
    }

    private void UpdateAttachmentBudgetPreview()
    {
        if (_attachmentPaths.Count > 0 || _composerRuleState != RulePreviewKey()) RebuildChatAttachmentChips();
    }

    private void ChatInputInfoFlyout_Opening(object sender, object e)
    {
        ChatComposerMetaText.Text = SelectedChatApi is { } api
            ? DescribeApiLimits(ApiContextBudget.For(api, []))
            : ChatUsesApi ? UiLanguage.Pick("API 连接不可用，上下文和输出上限未知。", "API connection unavailable; context and output limits are unknown.")
            : UiLanguage.IsEnglish ? $"Context {_shared.Settings.ContextSize}    Output limit {_shared.Settings.MaxOutputTokens}" : $"上下文 {_shared.Settings.ContextSize}　　输出上限 {_shared.Settings.MaxOutputTokens}";
        if (ChatInputInfoButton.Flyout is not Flyout { Content: StackPanel content }) return;
        if (_restorePendingSubmissionButton is null)
        {
            var restoreButton = new Button
            {
                Style = (Style)Application.Current.Resources["ToolbarButtonStyle"],
                HorizontalAlignment = HorizontalAlignment.Left,
                MinHeight = 32,
            };
            AutomationProperties.SetName(restoreButton, UiLanguage.Pick("取回失败的提交", "Restore failed submission"));
            AutomationProperties.SetAutomationId(restoreButton, "RestoreFailedChatSubmissionButton");
            _restorePendingSubmissionButton = restoreButton;
            content.Children.Add(restoreButton);
        }

        var pending = _sessions.Active.PendingRecoveries.Where(recovery => recovery.HasContent).ToList();
        _restorePendingSubmissionButton.Content = UiLanguage.Pick("取回保留的提交", "Restore saved submission");
        _restorePendingSubmissionButton.Visibility = pending.Count > 0
            ? Visibility.Visible
            : Visibility.Collapsed;
        var recoveryFlyout = new MenuFlyout();
        foreach (var (recovery, index) in pending.AsEnumerable().Reverse().Select((recovery, index) => (recovery, index)))
        {
            var label = recovery.ChapterSource != null ? UiLanguage.Pick("取回选段要求", "Recover passage request") : recovery.IsFailedSubmission
                ? UiLanguage.Pick("取回失败的提交", "Restore failed submission")
                : UiLanguage.Pick("切回上一份草稿", "Switch back to previous draft");
            var preview = ConversationSession.ShortTitle(recovery.Input);
            var item = new MenuFlyoutItem
            {
                Text = string.IsNullOrWhiteSpace(preview) ? label : $"{label}：{preview}",
                Tag = recovery,
            };
            AutomationProperties.SetAutomationId(item, $"RestoreSavedChatSubmissionItem_{index}");
            item.Click += RestorePendingSubmissionMenuItem_Click;
            recoveryFlyout.Items.Add(item);
        }
        _restorePendingSubmissionButton.Flyout = recoveryFlyout;
    }

    private async void RestorePendingSubmissionMenuItem_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not MenuFlyoutItem { Tag: ConversationDraftRecovery recovery }) return;
        await RestorePendingSubmissionAsync(recovery);
    }

    private void ChatInstructionFlyout_Opening(object sender, object e)
    {
        if (_sessions.Sessions.Count == 0) return;
        _syncingInstructionEditor = true;
        try
        {
            ChatInstructionBox.Text = _sessions.Active.SystemInstruction;
            _instructionPresets = _instructionPresetStore?.Load(out _) ?? [];
            ChatInstructionPresetPicker.ItemsSource = _instructionPresets;
            ChatInstructionPresetPicker.DisplayMemberPath = nameof(ChatInstructionPreset.Name);
            ChatInstructionPresetPicker.SelectedItem = null;
            ChatInstructionPresetNameBox.Text = string.Empty;
        }
        finally { _syncingInstructionEditor = false; }
    }

    private void ChatInstructionBox_TextChanged(object sender, TextChangedEventArgs e)
    {
        UpdateCurrentInstruction();
    }

    private void UpdateCurrentInstruction()
    {
        if (_syncingInstructionEditor || !_initialized || _sessions.Sessions.Count == 0) return;
        var value = ChatInstructionBox.Text.Trim();
        if (string.Equals(value, _sessions.Active.SystemInstruction, StringComparison.Ordinal)) return;
        _sessions.Active.SystemInstruction = value;
        if (value.Length == 0) _skipInstructionOnce.Remove(_sessions.Active.Id);
        PersistSessions();
    }

    private void ChatInstructionPresetPicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_syncingInstructionEditor || ChatInstructionPresetPicker.SelectedItem is not ChatInstructionPreset preset) return;
        _syncingInstructionEditor = true;
        try { ChatInstructionBox.Text = preset.Instruction; ChatInstructionPresetNameBox.Text = preset.Name; }
        finally { _syncingInstructionEditor = false; }
        UpdateCurrentInstruction();
    }

    private void SaveChatInstructionPresetButton_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            var name = ChatInstructionPresetNameBox.Text.Trim();
            var instruction = ChatInstructionBox.Text.Trim();
            _instructionPresetStore?.Save(name, instruction);
            _instructionPresets = _instructionPresetStore?.Load(out _) ?? [];
            ChatInstructionPresetPicker.ItemsSource = _instructionPresets;
            ShowBriefNotice(UiLanguage.IsEnglish ? $"Instruction preset \"{name}\" saved." : $"已保存指令预设「{name}」。");
        }
        catch (Exception error) { SetNotice(UiLanguage.IsEnglish ? $"Could not save the instruction preset: {error.Message}" : $"指令预设未保存：{error.Message}", WarningText); }
    }

    private async void DeleteChatInstructionPresetButton_Click(object sender, RoutedEventArgs e)
    {
        if (ChatInstructionPresetPicker.SelectedItem is not ChatInstructionPreset preset) return;
        if (!await WorkspaceConfirmation.AskAsync(this, "ConfirmDeleteInstruction", UiLanguage.Pick("删除指令预设？", "Delete preset?"),
            UiLanguage.Pick($"将移除「{preset.Name}」，已填入当前会话的指令会保留。", $"Remove “{preset.Name}”. The current chat instruction will remain."),
            UiLanguage.Pick("删除预设", "Delete preset")) || _disposed) return;
        try
        {
            _instructionPresetStore?.Remove(preset.Id);
            _instructionPresets = _instructionPresetStore?.Load(out _) ?? [];
            ChatInstructionPresetPicker.ItemsSource = _instructionPresets;
            ChatInstructionPresetPicker.SelectedItem = null;
        }
        catch (Exception error) { SetNotice(UiLanguage.IsEnglish ? $"Could not delete the instruction preset: {error.Message}" : $"指令预设未删除：{error.Message}", WarningText); }
    }

    private void SetSendLabel()
    {
        SendButton.Content = ChatSendLabel;
        if (ChatUsesApi)
        {
            AutomationProperties.SetName(SendButton, ChatSendLabel);
            return;
        }
        AutomationProperties.SetName(SendButton, AppearanceController.Current.ButtonTextFor("chat").Action is { Length: > 0 } label
            ? label : UiLanguage.Pick("发送消息", "Send message"));
    }

    private void RefreshComposerBusyState()
    {
        // Stop mode only when the *currently viewed* session owns an in-flight generation.
        var busyHere = IsActiveSessionGenerating();
        if (SelectedWorkspace == ChatModeItem && _shared.ChatModelState == ModelLifecycleState.NotStarted
            && _shared.ModelManager is not null)
            RenderTextModelStatus(_shared.ChatModelState, null, "聊天");
        var queuedHere = _shared.ChatQueue.Position(_sessions.Active.Id) is not null;
        _busy = busyHere;
        var composerState = ChatInteractionPolicy.ComposerState(busyHere || queuedHere);
        SendButton.IsEnabled = composerState.ActionEnabled;
        InputBox.IsEnabled = true;
        InputBox.IsReadOnly = false;
        if (busyHere || queuedHere)
        {
            SendButton.Content = UiLanguage.Pick(ChatInteractionPolicy.ActionLabel(busy: true), "Stop");
            SendButton.ContentTemplate = null;
            SendButton.Style = (Style)Application.Current.Resources["SecondaryButtonStyle"];
            AutomationProperties.SetName(SendButton, queuedHere ? UiLanguage.Pick("取消排队", "Cancel queue") : UiLanguage.Pick("停止生成", "Stop generating"));
            SendButton.IsEnabled = true;
        }
        else
        {
            SetSendLabel();
            SendButton.ContentTemplate = (DataTemplate)Resources["SendLabelTemplate"];
            SendButton.Style = (Style)Application.Current.Resources["WorkspacePrimaryButtonStyle"];
        }

        MoreButton.IsEnabled = true;
        SessionPicker.IsEnabled = true;
        NewSessionButton.IsEnabled = true;
        DeleteSessionButton.IsEnabled = _sessions.Sessions.Count > 1 && !_sessions.Active.IsTemporary
                                        && ActiveGeneration is null;
        UpdateContinueButtonState();
        if (!busyHere) InputBox.Focus(FocusState.Programmatic);
    }

    private void SetBusy(bool busy)
    {
        // Kept for call sites that still pass a local busy flag; prefer RefreshComposerBusyState.
        _busy = busy;
        RefreshComposerBusyState();
    }

    private void UpdateContinueButtonState()
    {
        if (_busy)
        {
            ContinueButton.IsEnabled = false;
            ContinueButton.Visibility = Visibility.Collapsed;
            return;
        }

        var plan = _sessions.Active.LongFormPlan;
        var canSegment = !ChatUsesApi && _shared.Settings.SegmentedLongForm
            && LongFormPlanner.CanContinueNextSegment(plan, _history);
        // Drop stale segment plans when the feature is off so the button does not linger.
        if (!_shared.Settings.SegmentedLongForm && plan is not null)
            _sessions.Active.LongFormPlan = null;
        var canPrefill = (!ChatUsesApi || ApiCanContinue) && ConversationExport.CanContinue(_history, _lastFinishReason);
        var canContinue = canSegment || canPrefill;
        ContinueButton.IsEnabled = canContinue;
        ContinueButton.Visibility = canContinue ? Visibility.Visible : Visibility.Collapsed;
        if (canSegment)
        {
            ContinueButton.Content = UiLanguage.Pick(LongFormPlanner.NextSegmentButtonLabel, "Continue next segment");
            ToolTipService.SetToolTip(ContinueButton, UiLanguage.Pick(LongFormPlanner.NextSegmentTooltip(plan!), "Continue writing the next long-form segment."));
            AutomationProperties.SetName(ContinueButton, UiLanguage.Pick("续写下一段", "Continue next segment"));
        }
        else
        {
            ContinueButton.Content = UiLanguage.Pick(LongFormPlanner.PrefillContinueButtonLabel, "Continue");
            ToolTipService.SetToolTip(ContinueButton, UiLanguage.Pick(LongFormPlanner.PrefillContinueTooltip, "Continue generating from where the response stopped."));
            AutomationProperties.SetName(ContinueButton, UiLanguage.Pick("继续生成", "Continue generating"));
        }
    }

    private static string TaskTime(TimeSpan time)
        => $"{(long)time.TotalHours:00}:{time.Minutes:00}:{time.Seconds:00}";

    private static string TimedChatPhase(SessionGeneration gen)
        => $"{gen.ProgressBaseNote}  {TaskTime(Stopwatch.GetElapsedTime(gen.StartedTimestamp))}";

    private string FormatLiveGenerationProgress(SessionGeneration gen, int outputChars)
    {
        var elapsed = gen.StartedTimestamp == 0
            ? 0
            : (int)Stopwatch.GetElapsedTime(gen.StartedTimestamp).TotalSeconds;
        var maxTok = gen.AppliedMaxOutputTokens > 0
            ? gen.AppliedMaxOutputTokens
            : gen.RequestedMaxOutputTokens;
        if (UiLanguage.IsEnglish)
        {
            var mode = gen.IsContinuation ? "Continuing"
                : gen.IsSegmentTurn && gen.Session.LongFormPlan is { } plan
                    ? $"Segment {plan.NextSegmentNumber}/{plan.TotalSegments}" : "Generating";
            var progress = $"{mode}, {elapsed}s elapsed, limit {maxTok} tokens";
            if (outputChars > 0) progress += $", about {outputChars} CJK characters";
            if (gen.IsSegmentTurn && gen.Session.LongFormPlan is { } target)
                progress += $", target about {target.TargetChars} characters";
            return progress;
        }
        return LongFormPlanner.FormatGenerationProgress(
            maxTok,
            elapsed,
            outputChars,
            gen.Session.LongFormPlan,
            gen.IsSegmentTurn,
            gen.IsContinuation);
    }

    private static int CountCjkRough(string? text)
    {
        if (string.IsNullOrEmpty(text)) return 0;
        var n = 0;
        foreach (var ch in text)
        {
            if (ch is >= '\u4e00' and <= '\u9fff')
                n++;
        }
        return n;
    }

    private void RecordMemoryWriteOutcome(MemoryWriteOutcome outcome)
    {
        if (outcome.Error is null || outcome.WasCancelled || string.IsNullOrWhiteSpace(outcome.SessionId)) return;
        _shared.MemoryWriteFailures[outcome.SessionId] = outcome;
        if (IsViewingSession(outcome.SessionId)) ShowMemoryWriteFailure(outcome);
    }

    private void ShowMemoryWriteFailureForActiveSession()
    {
        if (_shared.MemoryWriteFailures.TryGetValue(_sessions.Active.Id, out var outcome))
            ShowMemoryWriteFailure(outcome);
    }

    private void ShowMemoryWriteFailure(MemoryWriteOutcome outcome)
    {
        if (!IsViewingSession(outcome.SessionId) || outcome.Error is null) return;
        // A late background result must not displace a current warning, error, or task.
        if (ActiveGeneration is not null || ChatNoticeAction.Visibility == Visibility.Visible ||
            ReferenceEquals(NoticeText.Foreground, ErrorText) || ReferenceEquals(NoticeText.Foreground, WarningText)) return;
        SetNotice(UiLanguage.IsEnglish
            ? $"MemOS write failed: {outcome.Error.Message}"
            : $"MemOS 写入失败：{outcome.Error.Message}", WarningText);
    }

    private MarkdownChatLog NewLog()
    {
        if (_shared.Paths is null) throw new InvalidOperationException(UiLanguage.Pick("项目路径尚未初始化", "Project paths are not initialized."));
        var active = _sessions.EnsureBootstrap();
        var stamp = active.MemosSessionId.StartsWith("qwen-local-chat-", StringComparison.Ordinal)
            ? active.MemosSessionId["qwen-local-chat-".Length..]
            : active.Id;
        return new MarkdownChatLog(_shared.Paths.LogsRoot, stamp)
        {
            Enabled = _shared.Settings.SaveChatLogs,
        };
    }

    private void SetGenerationProgress(SessionGeneration gen, string text, SolidColorBrush? color = null)
    {
        SetNotice(text, color ?? MutedText);
        gen.ProgressNoticeVersion = _noticeVersion;
    }

    private long _noticeVersion;
    private long? _briefNoticeVersion;
    private long? _attachmentNoticeVersion;

    private bool _showingUnavailableAttachments;

    private bool ShowUnavailableAttachments(ChatAttachmentLoadResult loaded, IReadOnlyList<string> paths)
    {
        var missing = loaded.UnavailablePaths(paths);
        if (missing.Count == 0) return false;
        var names = string.Join("、", missing.Select(path => AttachmentLabel(path, paths)));
        var reason = loaded.Errors.FirstOrDefault();
        var detail = reason is null ? "" : reason + " ";
        var label = reason?.Contains(names, StringComparison.Ordinal) == true ? "" : "：" + names;
        var message = UiLanguage.IsEnglish
            ? $"Not sent. Reselect or remove the unavailable files: {names}."
            : $"未发送。{detail}请重选或清除未读入的附件{label}。";
        if (_showingUnavailableAttachments && NoticeText.Text == message) return true;
        SetNotice(message, WarningText);
        _attachmentNoticeVersion = _noticeVersion;
        _showingUnavailableAttachments = true;
        return true;
    }

    private void ClearAttachmentNotice(bool changingSession = false)
    {
        if (_attachmentNoticeVersion != _noticeVersion) return;
        // A removal can free a slot, and a reselected path may now be readable.
        if (!changingSession && _showingUnavailableAttachments
            && ShowUnavailableAttachments(LoadAttachments(), _attachmentPaths)) return;
        SetNotice(UiWorkspaceText.For(AppearanceController.Current, "chat").Idle, MutedText);
    }

    private void DismissBriefNotice()
    {
        if (_briefNoticeVersion == _noticeVersion)
            SetNotice(UiWorkspaceText.For(AppearanceController.Current, "chat").Idle, MutedText);
    }

    // Only explicit confirmations expire. A later task or warning owns its own version.
    private void ShowBriefNotice(string text)
    {
        if (SelectedWorkspace != ChatModeItem || ActiveGeneration is not null ||
            ChatNoticeAction.Visibility == Visibility.Visible ||
            ReferenceEquals(NoticeText.Foreground, ErrorText) || ReferenceEquals(NoticeText.Foreground, WarningText)) return;
        ShowConfirmation(text);
    }

    private async void ShowConfirmation(string text)
    {
        SetNotice(text, MutedText);
        var version = _noticeVersion;
        _briefNoticeVersion = version;
        await Task.Delay(TimeSpan.FromSeconds(2.5));
        if (!_disposed && version == _noticeVersion) DismissBriefNotice();
    }


    private void SetNotice(string text, SolidColorBrush brush)
    {
        _noticeVersion++;
        _briefNoticeVersion = null;
        _attachmentNoticeVersion = null;
        _showingUnavailableAttachments = false;
        ClearNoticeAction();
        NoticeText.Text = text;
        NoticeText.Foreground = brush;
        UpdateChatNoticeVisibility();
    }

    private void UpdateChatNoticeVisibility()
    {
        var text = NoticeText.Text;
        bool chat = SelectedWorkspace == ChatModeItem;
        bool idle = text == UiLanguage.Pick("就绪", "Ready")
            || text == StartupModelPlan.ChatNoticeForTextServiceAvailability(true);
        bool notice = chat && !string.IsNullOrWhiteSpace(text) && !idle;
        NoticeText.Visibility = notice ? Visibility.Visible : Visibility.Collapsed;
        ChatTaskStatusSurface.Visibility = notice ? Visibility.Visible : Visibility.Collapsed;
    }
}
