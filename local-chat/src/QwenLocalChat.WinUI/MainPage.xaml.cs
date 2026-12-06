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
using FolderPicker = Microsoft.Windows.Storage.Pickers.FolderPicker;
using Windows.Storage.Pickers;
using QwenLocalChat.Core;
using Windows.Storage;
using Windows.System;
using Windows.UI;
using Windows.UI.Core;
using Windows.ApplicationModel.DataTransfer;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage : Page
{
    private static SolidColorBrush PrimaryText => (SolidColorBrush)Application.Current.Resources["TextPrimaryBrush"];
    private static SolidColorBrush SecondaryText => (SolidColorBrush)Application.Current.Resources["TextSecondaryBrush"];
    private static SolidColorBrush MutedText => (SolidColorBrush)Application.Current.Resources["TextMutedBrush"];
    private static SolidColorBrush WarningText => (SolidColorBrush)Application.Current.Resources["WarningBrush"];
    private static SolidColorBrush ErrorText => (SolidColorBrush)Application.Current.Resources["DangerBrush"];

    private readonly List<ChatMessage> _history = [];
    private readonly List<string> _attachmentPaths = [];
    private ChatAttachmentLoadResult? _attachmentPreview;
    private string? _attachmentPreviewKey;
    private readonly InputHistoryNavigator _inputHistory = new();
    private readonly MemoryWriteQueue _memoryQueue = new();
    private readonly SemaphoreSlim _memosGate = new(1, 1);
    private readonly ConversationSessionWorkspace _sessions = new();
    private bool _suppressSessionPicker;
    private bool _suppressVideoSessionPicker;
    private bool _suppressHanhuaSessionPicker;
    private AppPaths? _paths;
    private SettingsStore? _settingsStore;
    private ModelServiceConfigStore? _modelConfigStore;
    private ModelServiceConfig? _modelConfig;
    private ModelProfileCatalogStore? _modelProfileStore;
    private ModelProfileCatalog? _modelProfiles;
    private VideoModelProfileCatalogStore? _videoProfileStore;
    private VideoModelProfileCatalog? _videoProfiles;
    private ConversationSessionStore? _sessionStore;
    private ChatInstructionPresetStore? _instructionPresetStore;
    private IReadOnlyList<ChatInstructionPreset> _instructionPresets = [];
    private bool _syncingInstructionEditor;
    private bool _applyingSettings;
    private QwenServiceManager? _modelManager;
    private QwenServiceManager? _hanhuaFillManager;
    private QwenChatClient? _chatClient;
    private MemosStdioClient? _memos;
    private MarkdownChatLog? _chatLog;
    private LocalChatSettings _settings = LocalChatSettings.SafeDefaults;
    private LocalChatSettings _activeModelSettings = LocalChatSettings.SafeDefaults;
    private bool _busy;
    private bool _initialized;
    private bool _disposed;
    private ExpandedEditorMode _expandedEditorMode;
    private string? _lastFinishReason;
    private string _initializationStage = "页面加载";
    /// <summary>
    /// In-flight generations keyed by session id. Count is capped by the model
    /// <c>parallel_slots</c> setting so multi-session concurrent replies stay isolated.
    /// </summary>
    private readonly Dictionary<string, SessionGeneration> _generations = new(StringComparer.Ordinal);
    private readonly SessionJobQueue<ChatQueuedTurn> _chatQueue = new(turn => turn.SessionId);
    private bool _drainChatQueue = true;
    /// <summary>Last conversation that used llama-server. Switching threads must drop that slot KV.</summary>
    private string? _lastModelSessionId;
    private ModelLifecycleState _chatModelState = ModelLifecycleState.NotStarted;
    private ModelLifecycleState _hanhuaFillModelState = ModelLifecycleState.NotStarted;
    private ModelLifecycleState _videoModelState = ModelLifecycleState.NotStarted;
    private bool _chatCloseFailed;
    private bool _hanhuaCloseFailed;
    private bool _videoCloseFailed;
    private bool _textModelPageActionInFlight;
    private bool _videoModelPageActionInFlight;

    private enum ExpandedEditorMode { Chat, Video, ReadOnly }

    public ObservableCollection<TranscriptEntry> TranscriptItems { get; } = [];

    private ListViewItem? SelectedWorkspace => ModeSelector.SelectedItem as ListViewItem;

    private void WorkspaceShortcut_Invoked(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        if (SettingsPanel.IsHitTestVisible || ExpandedEditorOverlay.IsHitTestVisible || ClosePromptOverlay.IsHitTestVisible)
            return;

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
        if (sender is not Button { Tag: ConversationSession recent }) return;
        ModeSelector.SelectedItem = ChatModeItem;
        // The picker owns switching, including saving the outgoing draft and restoring history.
        SessionPicker.SelectedItem = recent;
        InputBox.Focus(FocusState.Keyboard);
    }

    private void UpdateChatLandingLayout()
    {
        // A draft and its attachments use the same editor before and after the first turn.
        bool landing = TranscriptItems.Count == 0 && SelectedWorkspace == ChatModeItem;
        double readingWidth = _reading.ChatReadingWidth == 0 ? double.PositiveInfinity : _reading.ChatReadingWidth;
        double columnWidth = landing
            ? WorkspaceLayoutMetrics.LandingColumnWidth(WorkspaceLayoutHost.ActualWidth)
            : readingWidth;
        ChatTranscriptHost.MaxWidth = columnWidth;
        ChatIntroduction.MaxWidth = columnWidth;
        ChatComposerHost.MaxWidth = columnWidth;
        RecentChatStrip.MaxWidth = columnWidth;
        ChatInputResizeHost.MaxWidth = columnWidth;
        LandingTools.MaxWidth = columnWidth;
        ChatInputResizeHost.Visibility = SelectedWorkspace == ChatModeItem
            ? Visibility.Visible : Visibility.Collapsed;
        double availableHeight = WorkspaceLayoutHost.ActualHeight - ChatComposerHost.ActualHeight;
        bool roomy = availableHeight >= 370;
        double width = WorkspaceLayoutHost.ActualWidth;
        WorkspaceIntroduction.ArrangeTail(
            ChatLandingTailRow,
            landing,
            ChatLayoutBudget,
            ChatComposerHost,
            chat: true,
            manualCardHeight: SharedComposerHeight,
            naturalCardHeight: SharedComposerMinimumHeight,
            minimumContentHeight: WorkspaceLayoutMetrics.MinimumLandingContentHeight);
        StarterPrompts.Visibility = landing && StarterController.Items.Count > 0 && availableHeight >= 255 && width >= 170 && string.IsNullOrEmpty(InputBox.Text)
            ? Visibility.Visible : Visibility.Collapsed;
        RecentChatStrip.Visibility = landing && CompactRail && ResumeRecentChat.Tag is not null && roomy
            ? Visibility.Visible : Visibility.Collapsed;
    }

    private void ModeSelector_SelectionChanged(object sender, SelectionChangedEventArgs args)
    {
        // View navigation deliberately does not cancel a running chat, video, or hanhua job.
        var chat = SelectedWorkspace == ChatModeItem;
        var video = SelectedWorkspace == VideoModeItem;
        var hanhua = SelectedWorkspace == HanhuaModeItem;
        foreach (ListViewItem item in ModeSelector.Items)
            item.Background = (Brush)Application.Current.Resources[item == SelectedWorkspace ? "RailSelectedBrush" : "TransparentBrush"];
        WorkspaceTitle.Text = video ? "视频创作" : hanhua ? "游戏汉化" : "对话";
        VideoModeHost.Visibility = video ? Visibility.Visible : Visibility.Collapsed;
        HanhuaModeHost.Visibility = hanhua ? Visibility.Visible : Visibility.Collapsed;
        ChatContentHost.Visibility = chat ? Visibility.Visible : Visibility.Collapsed;
        ChatTranscriptHost.Visibility = chat ? Visibility.Visible : Visibility.Collapsed;
        ChatComposerHost.Visibility = chat ? Visibility.Visible : Visibility.Collapsed;
        ChatInputResizeHost.Visibility = chat ? Visibility.Visible : Visibility.Collapsed;
        ChatFooterHost.Visibility = chat ? Visibility.Visible : Visibility.Collapsed;
        ChatToolsHost.Visibility = chat ? Visibility.Visible : Visibility.Collapsed;
        VideoSessionToolsHost.Visibility = video ? Visibility.Visible : Visibility.Collapsed;
        HanhuaSessionToolsHost.Visibility = hanhua ? Visibility.Visible : Visibility.Collapsed;
        // The rail is the single New command. Keep the top bar for recovery/picking and deletion.
        NewVideoSessionButton.Visibility = Visibility.Collapsed;
        NewHanhuaSessionButton.Visibility = Visibility.Collapsed;
        TextModelToolsHost.Visibility = video ? Visibility.Collapsed : Visibility.Visible;
        VideoToolsHost.Visibility = video ? Visibility.Visible : Visibility.Collapsed;
        QwenStatusBorder.Visibility = video ? Visibility.Collapsed : Visibility.Visible;
        VideoStatusBorder.Visibility = video ? Visibility.Visible : Visibility.Collapsed;
        NoticeText.Visibility = chat ? Visibility.Visible : Visibility.Collapsed;
        if (hanhua)
        {
            RefreshHanhuaModelChrome();
        }
        else if (chat)
        {
            ShowWorkspaceModel();
            ToolTipService.SetToolTip(StartTextModelPageButton, null);
            UpdateTextModelStatus(_chatModelState);
        }
        UpdateRailWorkspaceAction();
        RefreshRailHistory();
        UpdateChatLandingLayout();
        if (IsLoaded) ApplyArtwork();
        if (chat) UpdateChatComposerLayout();

        if (IsLoaded && (chat || video || hanhua) && new Windows.UI.ViewManagement.UISettings().AnimationsEnabled)
        {
            var canvas = chat ? ChatContentHost : video ? VideoModeHost : HanhuaModeHost;
            var visual = Microsoft.UI.Xaml.Hosting.ElementCompositionPreview.GetElementVisual(canvas);
            var fade = visual.Compositor.CreateScalarKeyFrameAnimation();
            fade.InsertKeyFrame(0, 0.70f);
            fade.InsertKeyFrame(1, 1f);
            fade.Duration = TimeSpan.FromMilliseconds(160);
            visual.StartAnimation("Opacity", fade);
        }
    }

    private sealed class SessionGeneration
    {
        public required string SessionId { get; init; }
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
        public List<ChatMessage> RequestHistory { get; init; } = [];
        public CancellationTokenSource Cts { get; } = new();
        /// <summary>UI bubbles for this job only — never look up "last streaming" globally.</summary>
        public TranscriptEntry? SubmittedEntry { get; set; }
        public TranscriptEntry? ReplyEntry { get; set; }
        public int RequestedMaxOutputTokens { get; set; }
        public string SystemInstruction { get; init; } = string.Empty;
        public IReadOnlyList<ChatAttachment>? AttachmentSnapshot { get; init; }
        public string? UserPrompt { get; init; }
        /// <summary>Actual max_tokens after context budget clamp.</summary>
        public int AppliedMaxOutputTokens { get; set; }
        public long StartedTimestamp { get; set; }
        public string? ProgressBaseNote { get; set; }
    }

    private SessionGeneration? ActiveGeneration
        => _generations.TryGetValue(_sessions.Active.Id, out var gen) ? gen : null;

    private SessionGeneration? FindGeneration(string sessionId)
        => _generations.TryGetValue(sessionId, out var gen) ? gen : null;

    private int MaxParallelGenerations
        => Math.Clamp(_activeModelSettings.ParallelSlots, 1, 8);

    private IEnumerable<SessionGeneration> OtherRunningGenerations(string sessionId)
        => _generations.Values.Where(g => g.SessionId != sessionId);

    public MainPage()
    {
        InitializeComponent();
        TranscriptItems.CollectionChanged += (_, _) => UpdateChatEmptyState();
        UpdateChatEmptyState();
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
        InputBox.TextChanged += (_, _) => { UpdateChatComposerLayout(); UpdateAttachmentBudgetPreview(); };
        ConnectWorkspacePreferences();
        SettingsPanel.ReadingLayoutChanged += ReadingLayoutChanged;
        WorkspaceLayoutHost.SizeChanged += (_, _) => ApplySharedComposerHeight();
        ChatComposerTools.SizeChanged += (_, _) => UpdateChatComposerLayout();
        ChatAttachmentsHost.SizeChanged += (_, _) => UpdateChatComposerLayout();
        InputBox.SizeChanged += (_, args) =>
        {
            if (args.NewSize.Width != args.PreviousSize.Width) UpdateChatComposerLayout();
        };
        ExpandedEditorText.TextChanged += (_, _) => UpdateExpandedMentions();
        ExpandedEditorText.SelectionChanged += (_, _) => UpdateExpandedMentions();
        _memoryQueue.StateChanged += MemoryQueue_StateChanged;
        SettingsPanel.SaveRequested += SettingsPanel_SaveRequested;
        SettingsPanel.CloseRequested += SettingsPanel_CloseRequested;
        SettingsPanel.TextImportRequested += async (_, _) => await ImportTextModelAsync();
        SettingsPanel.VideoImportRequested += async (_, _) => await ImportVideoModelAsync();
        SettingsPanel.ReleaseTextModelRequested += async (_, _) => await ReleaseTextModelAsync();
        SettingsPanel.ReleaseVideoModelRequested += async (_, _) => await ReleaseVideoModelAsync();
        SettingsPanel.OpenLogsRequested += SettingsPanel_OpenLogsRequested;
        SettingsPanel.MemoryAndLogSettingsChanged += SettingsPanel_MemoryAndLogSettingsChanged;
        // Focus only after close animation finishes — focusing mid-slide causes UI thrash/jank.
        VideoPanel.ModelStatusChanged += UpdateVideoModelStatus;
        SettingsPanel.HanhuaPathPickRequested += SettingsPanel_HanhuaPathPickRequested;
        HanhuaPanel.GpuNeedChanged += HanhuaPanel_GpuNeedChanged;
        HanhuaPanel.WorkspaceContextChanged += (_, _) =>
        {
            if (SelectedWorkspace == HanhuaModeItem)
                RefreshHanhuaModelChrome();
        };
        VideoPanel.ExpandedTextRequested += ShowVideoExpandedText;
        VideoPanel.SessionsChanged += (_, _) => RefreshVideoSessionPicker();
        HanhuaPanel.SessionsChanged += (_, _) => RefreshHanhuaSessionPicker();
        SettingsPanel.Closed += (_, _) => SettingsButton.Focus(FocusState.Programmatic);
    }

    private async void MainPage_Loaded(object sender, RoutedEventArgs e)
    {
        if (_initialized) return;
        _initialized = true;
        try
        {
            _initializationStage = "解析本地路径";
            _paths = AppPaths.Discover();
            _instructionPresetStore = new ChatInstructionPresetStore(Path.Combine(_paths.LocalChatRoot, "data"));
            AppearanceController.Initialize(_paths.LocalChatRoot);
            StarterController.Initialize(_paths.LocalChatRoot);
            LoadReadingLayout(_paths);
            _initializationStage = "加载设置";
            _settingsStore = new SettingsStore(_paths.SettingsFile);
            _modelConfigStore = new ModelServiceConfigStore(_paths.ProjectRoot, _paths.ModelServiceConfigFile);
            var modelConfigLoad = _modelConfigStore.LoadOrMigrate(_paths.SettingsFile);
            _modelConfig = modelConfigLoad.Config;
            _modelProfileStore = new ModelProfileCatalogStore(_paths.ProjectRoot, _paths.ModelProfilesFile);
            _modelProfiles = _modelProfileStore.Load();
            _videoProfileStore = new VideoModelProfileCatalogStore(_paths.ProjectRoot, _paths.VideoModelProfilesFile);
            _videoProfiles = _videoProfileStore.Load();
            LoadSettings();
            VideoPanel.Configure(
                PrepareForVideoAsync,
                () => _settings.VideoGeneration,
                () => _videoProfiles!.Resolve(_settings.SelectedVideoProfileId),
                _paths.ProjectRoot,
                () => _settings.VideoPromptPhrases);
            HanhuaPanel.Configure(
                () => _settings,
                () => _generations.Count > 0,
                () => VideoPanel.IsGenerating,
                PrepareForHanhuaGpuAsync,
                ReleaseCancelledHanhuaFillModelAsync,
                PickHanhuaFolderAsync,
                _paths.LocalChatRoot,
                () => _modelProfiles?.FindHanhuaFillProfile(_settings.HanhuaFillProfileId)?.Service.ModelAlias,
                () => _modelProfiles?.FindHanhuaFillProfile(_settings.HanhuaFillProfileId)?.Service.Port);
            if (modelConfigLoad.Migrated) _settingsStore.Save(_settings);
            _initializationStage = "创建模型客户端";
            CreateModelClients(_settings);
            _initializationStage = "创建聊天日志";
            _chatLog = NewLog();
            _initializationStage = "加载会话";
            _sessionStore = new ConversationSessionStore(_paths.SessionsFile);
            _sessions.SortMode = _settings.ResolveSessionSortMode();
            var sessionLoad = _sessionStore.LoadInto(_sessions);
            if (sessionLoad.Warning is not null)
                SetNotice(sessionLoad.Warning, WarningText);
            if (sessionLoad.Restored)
            {
                ApplySessionToUi(_sessions.Active);
            }
            else
            {
                CaptureActiveSession();
                PersistSessions();
            }

            RefreshSessionPicker();
            RefreshVideoSessionPicker();
            RefreshHanhuaSessionPicker();
            _initializationStage = "准备模型服务";
            UpdateTextModelStatus(ModelLifecycleState.NotStarted);
            UpdateVideoModelStatus(new(ModelLifecycleState.NotStarted));
            ApplyStartupPage();
            if (SelectedWorkspace == ChatModeItem && TranscriptItems.Count == 0)
                InputBox.Focus(FocusState.Keyboard);
            if (StartupPageSelection.ResumeInterruptedVideo(_settings.StartupPage, VideoPanel.HasInterruptedWork))
            {
                try { await StartVideoModelAsync(); }
                catch (Exception error) { VideoPanel.ShowWorkspaceNotice($"恢复视频任务前启动服务失败：{error.Message}"); }
                _ = RestoreInterruptedVideoWorkAsync();
            }
            else
            {
                await ApplyStartupModelSelectionAsync();
            }
            if (VideoPanel.HasInterruptedWork)
            {
                if (VideoPanel.InterruptedWorkSummary is { } summary)
                    VideoPanel.ShowWorkspaceNotice(summary);
            }
            else if (HanhuaPanel.HasInterruptedWork)
            {
                if (HanhuaPanel.InterruptedWorkSummary is { } summary)
                {
                    HanhuaPanel.ShowWorkspaceNotice(summary);
                }
            }
            UpdateContinueButtonState();
        }
        catch (Exception error)
        {
            SendButton.IsEnabled = false;
            ContinueButton.IsEnabled = false;
            SetNotice($"初始化失败（{_initializationStage}）：{error.Message}", ErrorText);
        }
    }

    private TaskCompletionSource<AppCloseDecision>? _closeDecisionTcs;

    /// <summary>
    /// Ask whether to stop the local model when leaving. Shows for both owned and reused services
    /// (reused = previous session left the process running). Avoids ContentDialog (crash-prone here).
    /// </summary>
    public Task<AppCloseDecision> RequestCloseDecisionAsync()
    {
        if (_disposed) return Task.FromResult(AppCloseDecision.ExitKeepModel);
        var presentation = AppClosePromptPresentation.Create();

        _closeDecisionTcs?.TrySetResult(AppCloseDecision.Cancel);
        _closeDecisionTcs = new TaskCompletionSource<AppCloseDecision>(TaskCreationOptions.RunContinuationsAsynchronously);
        ClosePromptTitle.Text = "退出 Local AI";
        ClosePromptMessage.Text = presentation.Message;
        CloseStopModelHint.Text = presentation.Hint;
        ClosePromptOverlay.Visibility = Visibility.Visible;
        ClosePromptOverlay.IsHitTestVisible = true;
        CloseStopModelButton.Focus(FocusState.Programmatic);
        return _closeDecisionTcs.Task;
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
        var tcs = _closeDecisionTcs;
        _closeDecisionTcs = null;
        tcs?.TrySetResult(decision);
    }

    public async Task ShutdownAsync(bool stopOwnedModel = false)
    {
        if (_disposed) return;
        _disposed = true;
        _drainChatQueue = false;
        while (_chatQueue.Dequeue() is not null) { }
        CompleteClosePrompt(AppCloseDecision.Cancel);
        _memoryQueue.StateChanged -= MemoryQueue_StateChanged;
        SettingsPanel.SaveRequested -= SettingsPanel_SaveRequested;
        SettingsPanel.CloseRequested -= SettingsPanel_CloseRequested;
        SettingsPanel.OpenLogsRequested -= SettingsPanel_OpenLogsRequested;
        SettingsPanel.MemoryAndLogSettingsChanged -= SettingsPanel_MemoryAndLogSettingsChanged;
        FlushLayoutSave();
        SettingsPanel.ReadingLayoutChanged -= ReadingLayoutChanged;
        SettingsPanel.HanhuaPathPickRequested -= SettingsPanel_HanhuaPathPickRequested;
        foreach (var gen in _generations.Values.ToList())
        {
            try { gen.Cts.Cancel(); } catch { }
        }
        // Flush active UI (incl. unsent draft) before tearing down generation.
        try
        {
            if (_sessions.Sessions.Count > 0)
            {
                CaptureActiveSession();
                PersistSessions();
            }
        }
        catch { /* never block close on disk issues */ }

        foreach (var gen in _generations.Values.ToList())
        {
            try { gen.Cts.Dispose(); } catch { }
        }
        _generations.Clear();
        _memoryQueue.CancelPending();
        try { await _memoryQueue.DrainAsync(); } catch { }
        await DisposeMemosAsync();
        await HanhuaPanel.ShutdownAsync();
        await VideoPanel.ShutdownAsync(stopOwnedModel, detachRunningWork: true);
        _chatClient?.Dispose();
        if (_hanhuaFillManager is not null)
        {
            try
            {
                if (stopOwnedModel)
                    await _hanhuaFillManager.StopServiceAsync();
            }
            catch { /* best-effort stop; still release handles */ }
            await _hanhuaFillManager.DisposeAsync();
            _hanhuaFillManager = null;
        }
        if (_modelManager is not null)
        {
            try
            {
                // Stop owned process, or the reused listener on our port when user chose "停止模型".
                if (stopOwnedModel)
                    await _modelManager.StopServiceAsync();
            }
            catch { /* best-effort stop; still release handles */ }
            await _modelManager.DisposeAsync();
        }
        _memoryQueue.Dispose();
        _memosGate.Dispose();
    }

    private void MemoryQueue_StateChanged(object? sender, EventArgs e)
    {
        if (_disposed) return;
        DispatcherQueue.TryEnqueue(UpdateMemosStatus);
    }

    private void LoadSettings()
    {
        if (_settingsStore is null || _modelProfiles is null || _videoProfiles is null || _modelConfigStore is null) return;
        var loaded = _settingsStore.Load();
        var selectedText = _modelProfiles.Resolve(loaded.Settings.SelectedTextProfileId);
        var selectedVideo = _videoProfiles.Resolve(loaded.Settings.SelectedVideoProfileId);
        _modelConfig = selectedText.Service;
        _modelConfigStore.Save(_modelConfig);
        _settings = loaded.Settings with
        {
            SelectedTextProfileId = selectedText.Id,
            SelectedVideoProfileId = selectedVideo.Id,
        };
        _settings = _settings.WithModelService(_modelConfig);
        if (!string.Equals(loaded.Settings.SelectedTextProfileId, selectedText.Id, StringComparison.Ordinal)
            || !string.Equals(loaded.Settings.SelectedVideoProfileId, selectedVideo.Id, StringComparison.Ordinal))
            _settingsStore.Save(_settings);
        if (_chatLog is not null) _chatLog.Enabled = loaded.Settings.SaveChatLogs;
        if (loaded.Warning is not null) SetNotice(loaded.Warning, WarningText);
    }

    private void CreateModelClients(LocalChatSettings settings)
    {
        if (_paths is null || _modelConfig is null || _modelProfiles is null || _videoProfiles is null)
            throw new InvalidOperationException("模型档案尚未初始化");
        var options = _modelConfig.ToLocalModelOptions(
            _paths.ProjectRoot,
            _paths.ModelLogFile,
            _paths.ModelStartLockFile,
            _paths.ModelLifecycleLogFile);
        _modelManager = new QwenServiceManager(options, new WindowsModelProcessLauncher());
        _chatClient = new QwenChatClient(options.ChatCompletionsUri);
        _activeModelSettings = settings;
        var videoProfile = _videoProfiles.Resolve(settings.SelectedVideoProfileId);
        ShowWorkspaceModel();
        SetModelSummary(VideoModelSummaryText, videoProfile.DisplayName, videoProfile.Service.BindHost, videoProfile.Service.Port);
    }

    private void SettingsButton_Click(object sender, RoutedEventArgs e)
    {
        OpenSettings(SettingsSectionKind.ForWorkspace(
            SelectedWorkspace == VideoModeItem,
            SelectedWorkspace == HanhuaModeItem));
    }

    private async Task<string?> PickHanhuaFolderAsync(string commitButtonText)
    {
        var picker = CreateModelFolderPicker(commitButtonText);
        var folder = await picker.PickSingleFolderAsync();
        return folder?.Path;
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
                HanhuaSettingsPathKind.MitRoot => await PickHanhuaFolderAsync("选择 manga-image-translator 目录"),
                _ => await PickHanhuaFolderAsync("选择汉化工具包目录"),
            };
            if (string.IsNullOrWhiteSpace(path)) return;
            SettingsPanel.SetHanhuaPath(kind, path);
        }
        catch (Exception error)
        {
            HanhuaPanel.ShowWorkspaceNotice($"选择汉化路径失败：{error.Message}");
        }
    }

    private async Task<string?> PickHanhuaFileAsync(string extension)
    {
        var picker = new FileOpenPicker
        {
            SuggestedStartLocation = PickerLocationId.ComputerFolder,
            ViewMode = PickerViewMode.List,
        };
        picker.FileTypeFilter.Add(extension);
        if (App.WindowHandle != 0)
            WinRT.Interop.InitializeWithWindow.Initialize(picker, App.WindowHandle);
        var file = await picker.PickSingleFileAsync();
        return file?.Path;
    }

    private void HanhuaPanel_GpuNeedChanged(object? sender, HanhuaGpuNeedChangedEventArgs e)
    {
        if (IsCloudGameHanhua())
        {
            RefreshHanhuaModelChrome();
            return;
        }
        if (!string.IsNullOrWhiteSpace(e.StatusText))
            SetStatus(QwenStatusText, "• " + e.StatusText, WarningText);
        RefreshHanhuaModelChrome();
    }

    private async Task PrepareForHanhuaGpuAsync(HanhuaGpuNeed need, CancellationToken cancellationToken)
    {
        if (need == HanhuaGpuNeed.None)
        {
            await StopHanhuaFillModelAsync(cancellationToken);
            return;
        }
        if (need == HanhuaGpuNeed.Qwen)
        {
            await StopHanhuaFillModelAsync(cancellationToken);
            if (_settings.EnforceTextVideoModelExclusivity)
                await VideoPanel.ReleaseModelAsync(cancellationToken);
            if (_modelManager is null) throw new InvalidOperationException("文本模型尚未初始化。");
            await _modelManager.EnsureAvailableAsync(cancellationToken);
            if (!await _modelManager.IsHealthyAsync(cancellationToken))
                throw new InvalidOperationException("本机填字模型没能自动启动，填字无法继续。");
            var state = _modelManager.OwnsModel ? ModelLifecycleState.Ready : ModelLifecycleState.Reused;
            _chatModelState = state;
            UpdateTextModelStatus(state, role: "填字");
            return;
        }
        if (need == HanhuaGpuNeed.GalTransl)
        {
            if (_settings.EnforceTextVideoModelExclusivity)
                await VideoPanel.ReleaseModelAsync(cancellationToken);
            await EnsureHanhuaFillModelAsync(cancellationToken);
            return;
        }

        await StopHanhuaFillModelAsync(cancellationToken);
        if (_modelManager is not null)
            await _modelManager.StopServiceAsync(cancellationToken);
        await VideoPanel.ReleaseModelAsync(cancellationToken);
        if (_modelManager is not null && await _modelManager.IsHealthyAsync(cancellationToken))
            throw new InvalidOperationException("聊天服务仍在占用本地端口；OCR 和嵌字需要先停掉本机填字模型。");
        UpdateTextModelStatus(ModelLifecycleState.Released);
    }

    private async Task EnsureHanhuaFillModelAsync(CancellationToken cancellationToken)
    {
        var fillProfile = _modelProfiles?.FindHanhuaFillProfile(_settings.HanhuaFillProfileId);
        if (fillProfile is null)
        {
            if (_modelManager is null) throw new InvalidOperationException("文本模型尚未初始化。");
            await _modelManager.EnsureAvailableAsync(cancellationToken);
            if (!await _modelManager.IsHealthyAsync(cancellationToken))
                throw new InvalidOperationException("本机填字模型没能自动启动，填字无法继续。");
            var state = _modelManager.OwnsModel ? ModelLifecycleState.Ready : ModelLifecycleState.Reused;
            _chatModelState = state;
            UpdateTextModelStatus(state, role: "填字");
            return;
        }
        if (_paths is null) throw new InvalidOperationException("文本模型尚未初始化。");
        if (_modelConfig is not null
            && string.Equals(_modelConfig.ModelPath, fillProfile.Service.ModelPath, StringComparison.OrdinalIgnoreCase)
            && _modelManager is not null)
        {
            await _modelManager.EnsureAvailableAsync(cancellationToken);
            if (!await _modelManager.IsHealthyAsync(cancellationToken))
                throw new InvalidOperationException("汉化填字模型没能自动启动。");
            UpdateTextModelStatus(_modelManager.OwnsModel ? ModelLifecycleState.Ready : ModelLifecycleState.Reused, role: "填字");
            return;
        }
        if (_modelManager is not null)
        {
            await _modelManager.StopServiceAsync(cancellationToken);
            if (await _modelManager.IsHealthyAsync(cancellationToken))
                throw new InvalidOperationException("聊天模型还在运行，无法切换到独立填字模型。");
            _chatCloseFailed = false;
            UpdateTextModelStatus(ModelLifecycleState.Released);
        }
        if (_hanhuaFillManager is not null && await _hanhuaFillManager.IsHealthyAsync(cancellationToken))
        {
            UpdateTextModelStatus(_hanhuaFillManager.OwnsModel ? ModelLifecycleState.Ready : ModelLifecycleState.Reused, role: "填字");
            return;
        }
        await StopHanhuaFillModelAsync(cancellationToken);
        var options = fillProfile.Service.ToLocalModelOptions(
            _paths.ProjectRoot,
            Path.Combine(_paths.DiagnosticsRoot, "llama-hanhua-fill.log"),
            _paths.ModelStartLockFile,
            _paths.ModelLifecycleLogFile);
        _hanhuaFillManager = new QwenServiceManager(options, new WindowsModelProcessLauncher());
        await _hanhuaFillManager.EnsureAvailableAsync(cancellationToken);
        if (!await _hanhuaFillManager.IsHealthyAsync(cancellationToken))
            throw new InvalidOperationException("汉化填字模型没能自动启动。");
        UpdateTextModelStatus(_hanhuaFillManager.OwnsModel ? ModelLifecycleState.Ready : ModelLifecycleState.Reused, role: "填字");
        HanhuaPanel.ShowWorkspaceNotice($"填字模型只监听 {fillProfile.Service.BindHost}:{fillProfile.Service.Port}。");
    }

    private async Task ReleaseCancelledHanhuaFillModelAsync()
    {
        if (_hanhuaFillManager is not { } fill) return;
        if (!fill.OwnsModel && await fill.IsHealthyAsync()) return;

        // The job token is already cancelled. Wait for the model process to exit before showing completion.
        await fill.StopOwnedAsync("hanhua_cancel");
        await fill.DisposeAsync();
        _hanhuaFillManager = null;

        var chatModel = _modelManager;
        _chatModelState = ModelLifecycleState.Released;
        if (chatModel is not null && await chatModel.IsHealthyAsync())
            _chatModelState = chatModel.OwnsModel ? ModelLifecycleState.Ready : ModelLifecycleState.Reused;

        if (SelectedWorkspace == HanhuaModeItem)
            UpdateTextModelStatus(ModelLifecycleState.Released, role: "填字");
        else
            UpdateTextModelStatus(_chatModelState);
    }

    private async Task StopHanhuaFillModelAsync(CancellationToken cancellationToken)
    {
        if (_hanhuaFillManager is null) return;
        try
        {
            await _hanhuaFillManager.StopServiceAsync(cancellationToken);
            if (!await _hanhuaFillManager.IsHealthyAsync(cancellationToken))
            {
                _hanhuaCloseFailed = false;
                UpdateTextModelStatus(ModelLifecycleState.Released, role: "填字");
            }
        }
        catch { /* fill model is best-effort; MIT still needs the GPU */ }
        try { await _hanhuaFillManager.DisposeAsync(); }
        catch { /* already stopped */ }
        _hanhuaFillManager = null;
    }

    private void OpenSettings(string section)
    {
        if (_applyingSettings || _modelProfiles is null || _videoProfiles is null) return;
        var kind = SettingsSectionKind.Normalize(section);
        SettingsPanel.SetReadingLayout(_reading);
        SettingsPanel.SelectLayoutWorkspace(SelectedWorkspace == VideoModeItem ? "video" :
            SelectedWorkspace == HanhuaModeItem ? "hanhua" : "chat");
        SettingsPanel.Open(_settings, _modelProfiles, _videoProfiles, kind);
    }

    private async void SettingsPanel_SaveRequested(object? sender, SettingsSaveRequestedEventArgs e)
    {
        if (_applyingSettings) return;
        _applyingSettings = true;
        SettingsPanel.SetSaving(true);
        var panelClosed = false;
        try
        {
            var failure = await ApplyRuntimeSettingsAsync(e.Settings, e.EditedVideoProfile, e.EditedHanhuaFillProfile);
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
            _applyingSettings = false;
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
        VideoModelProfile editedVideoProfile,
        TextModelProfile? editedHanhuaFillProfile = null)
    {
        if (_settingsStore is null) return "设置存储尚未初始化。";
        if (VideoPanel.IsGenerating)
        {
            SetNotice("视频仍在生成，暂不能重启聊天模型；请等待完成或先取消视频任务。", WarningText);
            return "视频仍在生成，请等待完成或先取消任务后重试。";
        }

        var previous = _settings;
        var previousModelConfig = _modelConfig;
        var previousProfiles = _modelProfiles;
        var previousVideoProfiles = _videoProfiles;
        try
        {
            if (_modelConfigStore is null || previousModelConfig is null || _modelProfileStore is null
                || _modelProfiles is null || _videoProfiles is null)
                throw new InvalidOperationException("模型档案尚未初始化");
            var selectedText = _modelProfiles.Resolve(candidate.SelectedTextProfileId);
            if (!string.Equals(editedVideoProfile.Id, candidate.SelectedVideoProfileId, StringComparison.Ordinal))
                throw new InvalidOperationException("编辑的视频档案与当前选择不一致。");
            var candidateVideoProfiles = _videoProfiles.AddOrReplace(editedVideoProfile);
            var selectedVideo = candidateVideoProfiles.Resolve(candidate.SelectedVideoProfileId);
            var videoErrors = selectedVideo.Capabilities.Validate(candidate.VideoGeneration);
            if (videoErrors.Count > 0) throw new ArgumentException(string.Join("；", videoErrors), nameof(candidate));
            var candidateModelConfig = candidate.ApplyToModelService(selectedText.Service);
            var candidateProfiles = _modelProfiles.Replace(selectedText with { Service = candidateModelConfig });
            if (editedHanhuaFillProfile is not null
                && !string.Equals(editedHanhuaFillProfile.Id, selectedText.Id, StringComparison.Ordinal))
                candidateProfiles = candidateProfiles.AddOrReplace(editedHanhuaFillProfile);
            _modelProfileStore.Save(candidateProfiles);
            _modelConfigStore.Save(candidateModelConfig);
            _videoProfileStore!.Save(candidateVideoProfiles);
            _settingsStore.Save(candidate);
            _settings = candidate;
            if (_chatLog is not null) _chatLog.Enabled = candidate.SaveChatLogs;
            if (previous.UseMemos && !candidate.UseMemos)
            {
                await _memoryQueue.DrainAsync();
                await DisposeMemosAsync();
            }
            _modelConfig = candidateModelConfig;
            _modelProfiles = candidateProfiles;
            _videoProfiles = candidateVideoProfiles;
            var videoProfileChanged = !string.Equals(previous.SelectedVideoProfileId, candidate.SelectedVideoProfileId, StringComparison.Ordinal);
            var previousVideoProfile = previousVideoProfiles!.Resolve(previous.SelectedVideoProfileId);
            var videoProfileEdited = previousVideoProfile != editedVideoProfile;
            if (videoProfileChanged || videoProfileEdited)
                await VideoPanel.ResetProfileAsync(stopModel: VideoPanel.HasInitializedRuntime);
            else if (previous.VideoGeneration != candidate.VideoGeneration)
                VideoPanel.RefreshPresetSummary();
            ShowWorkspaceModel();
            SetModelSummary(VideoModelSummaryText, selectedVideo.DisplayName, selectedVideo.Service.BindHost, selectedVideo.Service.Port);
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
                    notice = $"{notice} 会话列表：{SessionSortModes.DisplayName(candidate.ResolveSessionSortMode())}。";
                SetNotice(notice, MutedText);
                return null;
            }

            if (_modelManager is { OwnsModel: true })
            {
                SetNotice("正在按新启动参数重启本窗口拥有的模型…", WarningText);
                await ModelRestartTransaction.RunAsync(
                    stopPrevious: async () =>
                    {
                        await _modelManager.StopOwnedAsync("settings_restart");
                        await _modelManager.DisposeAsync();
                        _chatClient?.Dispose();
                        _modelManager = null;
                        _chatClient = null;
                    },
                    startCandidate: async () =>
                    {
                        CreateModelClients(candidate);
                        await InitializeModelAsync(throwOnFailure: true);
                    },
                    restorePersistentState: () =>
                    {
                        _settings = previous;
                        _modelConfig = previousModelConfig;
                        _modelProfiles = previousProfiles;
                        if (previousProfiles is not null) _modelProfileStore.Save(previousProfiles);
                        _modelConfigStore.Save(previousModelConfig);
                        _settingsStore.Save(previous);
                        return Task.CompletedTask;
                    },
                    stopCandidate: async () =>
                    {
                        var candidateManager = _modelManager;
                        var candidateChatClient = _chatClient;
                        _modelManager = null;
                        _chatClient = null;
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
                        _settings = previous;
                        _modelConfig = previousModelConfig;
                        CreateModelClients(previous);
                        await InitializeModelAsync(throwOnFailure: true);
                    });
                SetNotice(candidate.DescribeSaveResult(previous, modelOwnedByWindow: true), MutedText);
            }
            else
            {
                SetNotice(candidate.DescribeSaveResult(previous, modelOwnedByWindow: false), WarningText);
            }
            return null;
        }
        catch (Exception error)
        {
            _settings = previous;
            if (_chatLog is not null) _chatLog.Enabled = previous.SaveChatLogs;
            _modelConfig = previousModelConfig;
            _modelProfiles = previousProfiles;
            _videoProfiles = previousVideoProfiles;
            if (previousProfiles is not null && _modelProfileStore is not null)
            {
                try { _modelProfileStore.Save(previousProfiles); } catch { }
            }
            if (previousModelConfig is not null && _modelConfigStore is not null)
            {
                try { _modelConfigStore.Save(previousModelConfig); } catch { }
            }
            if (previousVideoProfiles is not null && _videoProfileStore is not null)
            {
                try { _videoProfileStore.Save(previousVideoProfiles); } catch { }
            }
            try { _settingsStore.Save(previous); } catch { }
            if (error is ModelRestartException restartError)
            {
                var rollbackStatus = restartError.PreviousRuntimeRestored
                    ? "已恢复原设置和原模型运行状态"
                    : "已恢复磁盘设置，模型运行状态仍需处理";
                SetNotice($"设置应用失败；{rollbackStatus}：{restartError.ApplyError.Message}", ErrorText);
                return $"设置应用失败；{rollbackStatus}：{restartError.ApplyError.Message}";
            }
            SetNotice($"设置应用失败，已恢复原参数：{error.Message}", ErrorText);
            return $"设置应用失败，已恢复原参数：{error.Message}";
        }
    }

    private async Task InitializeModelAsync(bool throwOnFailure = false)
    {
        if (_modelManager is null) return;
        try
        {
            UpdateTextModelStatus(ModelLifecycleState.Starting);
            var availability = await _modelManager.EnsureAvailableAsync();
            UpdateTextModelStatus(availability.Reused ? ModelLifecycleState.Reused : ModelLifecycleState.Ready);
            var action = availability.Reused ? "已连接本地模型" : "本地模型已启动";
            SetNotice($"{action}，服务地址 127.0.0.1:{_activeModelSettings.Port}。", MutedText);
            InputBox.Focus(FocusState.Programmatic);
        }
        catch (Exception error)
        {
            UpdateTextModelStatus(ModelLifecycleState.Failed, error.Message);
            SetNotice($"模型启动失败：{error.Message}", ErrorText);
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
            VideoPanel.ShowWorkspaceNotice($"恢复视频任务失败：{error.Message}");
        }
    }

    private void ApplyStartupPage()
    {
        var page = StartupPageSelection.Resolve(
            _settings.StartupPage,
            HanhuaPanel.HasInterruptedWork,
            VideoPanel.HasInterruptedWork);
        ApplyWorkspaceVisibility(page);
        if (SelectedWorkspace is null) OpenSettings(SettingsSectionKind.General);
    }

    private async Task ApplyStartupModelSelectionAsync()
    {
        var plan = StartupModelPlan.Resolve(_settings.StartupModel);
        switch (plan.Mode)
        {
            case StartupModelSelection.Video:
                if (plan.StartVideoModel) await StartVideoModelAsync();
                break;
            case StartupModelSelection.None:
                var textServiceAvailable = _modelManager is not null && await _modelManager.IsHealthyAsync();
                if (textServiceAvailable)
                {
                    UpdateTextModelStatus(ModelLifecycleState.Reused);
                    SetNotice(StartupModelPlan.ChatNoticeForTextServiceAvailability(true), MutedText);
                }
                else
                    SetNotice(AppearanceController.Current.PageTextFor("chat").Idle, MutedText);
                await VideoPanel.RefreshModelStatusAsync();
                break;
            default:
                if (plan.ChatNotice is not null) SetNotice(plan.ChatNotice, WarningText);
                if (plan.StartTextModel) await StartTextModelAsync();
                break;
        }
    }

    private async Task PrepareForVideoAsync(CancellationToken cancellationToken)
    {
        var hanhuaBusy = HanhuaArbitration.RefuseVideo(HanhuaPanel.IsBusy);
        if (hanhuaBusy is not null)
            throw new InvalidOperationException(hanhuaBusy);
        if (_generations.Count > 0)
            throw new InvalidOperationException("仍有聊天回复正在生成，请先在对应会话停止后再生成视频。");
        if (_modelManager is null || !_settings.EnforceTextVideoModelExclusivity) return;

        SetStatus(QwenStatusText, "• 正在释放聊天模型", WarningText);
        await _modelManager.StopServiceAsync(cancellationToken);
        if (await _modelManager.IsHealthyAsync(cancellationToken))
            throw new InvalidOperationException("聊天服务仍在占用本地端口；为避免显存冲突，已拒绝启动视频模型。");
        UpdateTextModelStatus(ModelLifecycleState.Released);
    }

    private FolderPicker CreateModelFolderPicker(string commitButtonText)
    {
        if (App.Window is not MainWindow window)
            throw new InvalidOperationException("无法取得 Local AI 主窗口，目录选择器未打开。");
        return new FolderPicker(window.AppWindowId) { CommitButtonText = commitButtonText };
    }

    private async Task ImportTextModelAsync()
    {
        if (_paths is null || _modelProfileStore is null || _modelProfiles is null || SettingsPanel.CurrentTextProfile is not { } template)
            return;
        SettingsPanel.SetModelOperationStatus(video: false, "正在选择本地目录…", busy: true);
        SetNotice("正在打开文本模型目录选择器…", WarningText);
        try
        {
            var picker = CreateModelFolderPicker("导入唯一 GGUF");
            var folder = await picker.PickSingleFolderAsync();
            if (folder is null)
            {
                SettingsPanel.SetModelOperationStatus(false, "已取消目录选择。", false);
                SetNotice("已取消文本模型目录选择。", MutedText);
                return;
            }
            var imported = TextModelProfileImport.CreateProfile(_modelProfiles, template, TextModelProfileImport.FindSingleGguf(folder.Path));
            _modelProfiles = _modelProfiles.AddOrReplace(imported);
            _modelProfileStore.Save(_modelProfiles);
            if (_modelManager is not null) await _modelManager.StopServiceAsync();
            _modelConfig = imported.Service;
            _modelConfigStore?.Save(_modelConfig);
            _settings = _settings with { SelectedTextProfileId = imported.Id };
            _settingsStore?.Save(_settings);
            CreateModelClients(_settings);
            SettingsPanel.RefreshTextProfiles(_modelProfiles, imported.Id);
            SettingsPanel.SetModelOperationStatus(false, $"已导入 {imported.DisplayName}。", false);
            SetNotice($"已导入文本模型：{imported.DisplayName}。", MutedText);
        }
        catch (Exception error)
        {
            SettingsPanel.SetModelOperationStatus(false, $"未导入：{error.Message}", false);
            SetNotice($"文本模型目录选择失败：{error.Message}", ErrorText);
        }
    }

    private async Task ImportVideoModelAsync()
    {
        if (_videoProfileStore is null || _videoProfiles is null || _settingsStore is null || SettingsPanel.CurrentVideoProfile is not { } template)
            return;
        SettingsPanel.SetModelOperationStatus(video: true, "正在选择 ComfyUI 根目录…", busy: true);
        VideoPanel.ShowWorkspaceNotice("正在打开视频模型目录选择器…");
        try
        {
            var picker = CreateModelFolderPicker("导入兼容视频模型");
            var folder = await picker.PickSingleFolderAsync();
            if (folder is null) { SettingsPanel.SetModelOperationStatus(true, "已取消目录选择。", false); VideoPanel.ShowWorkspaceNotice("已取消视频模型目录选择。"); return; }
            var imported = VideoModelProfileImport.CreateCompatibleProfile(_videoProfiles, template, folder.Path);
            await VideoPanel.ResetProfileAsync(stopModel: true);
            _videoProfiles = _videoProfiles.AddOrReplace(imported);
            _videoProfileStore.Save(_videoProfiles);
            _settings = _settings with { SelectedVideoProfileId = imported.Id };
            _settingsStore.Save(_settings);
            SettingsPanel.RefreshVideoProfiles(_videoProfiles, imported.Id);
            VideoPanel.RefreshPresetSummary();
            SetModelSummary(VideoModelSummaryText, imported.DisplayName, imported.Service.BindHost, imported.Service.Port);
            SettingsPanel.SetModelOperationStatus(true, $"已导入 {imported.DisplayName}；沿用所选档案的兼容工作流，首次生成前会校验节点。", false);
            VideoPanel.ShowWorkspaceNotice($"已导入视频模型：{imported.DisplayName}。");
        }
        catch (Exception error) { SettingsPanel.SetModelOperationStatus(true, $"未导入：{error.Message}", false); VideoPanel.ShowWorkspaceNotice($"视频模型目录选择失败：{error.Message}"); }
    }

    private async Task StartTextModelAsync()
    {
        if (HanhuaPanel.IsBusy)
        {
            SetNotice("汉化正在占用 GPU，请等它结束或取消后再启动文本模型。", WarningText);
            return;
        }
        _chatCloseFailed = false;
        UpdateTextModelStatus(ModelLifecycleState.Starting);
        try
        {
            await StopHanhuaFillModelAsync(CancellationToken.None);
            if (_settings.EnforceTextVideoModelExclusivity) await VideoPanel.ReleaseModelAsync();
            await InitializeModelAsync(throwOnFailure: true);
        }
        catch { }
    }

    private async Task ReleaseTextModelAsync()
    {
        if (_generations.Count > 0 || HanhuaPanel.IsBusy || VideoPanel.IsGenerating)
        {
            SetNotice("当前有任务正在使用模型，请等任务结束或先取消后再关闭模型。", WarningText);
            return;
        }
        _chatCloseFailed = false;
        UpdateTextModelStatus(ModelLifecycleState.Starting, "正在关闭");
        try
        {
            if (_modelManager is not null)
            {
                if (!_modelManager.OwnsModel && await _modelManager.HasBusySlotsAsync())
                    throw new InvalidOperationException("复用的聊天模型仍有进行中的槽位，或无法确认其已空闲，未执行关闭。");
                await _modelManager.StopServiceAsync();
                if (await _modelManager.IsHealthyAsync())
                    throw new InvalidOperationException("服务仍在运行。它不属于当前模型档案或拒绝关闭，请在对应程序中停止它。");
            }
            _lastModelSessionId = null;
            if (IsHanhuaFillSharedWithChat())
                _hanhuaFillModelState = ModelLifecycleState.Released;
            UpdateTextModelStatus(ModelLifecycleState.Released);
        }
        catch (Exception error)
        {
            _chatCloseFailed = true;
            UpdateTextModelStatus(ModelLifecycleState.Failed, $"关闭失败：{error.Message}");
        }
    }

    private async Task ReleaseHanhuaFillModelAsync()
    {
        if (HanhuaPanel.IsBusy || _generations.Count > 0 || VideoPanel.IsGenerating)
        {
            HanhuaPanel.ShowWorkspaceNotice("当前有任务正在使用模型，请等任务结束或先取消后再关闭模型。");
            return;
        }

        _hanhuaCloseFailed = false;
        UpdateTextModelStatus(ModelLifecycleState.Starting, "正在关闭", "填字");
        try
        {
            var sharedWithChat = IsHanhuaFillSharedWithChat();
            var manager = sharedWithChat ? _modelManager : _hanhuaFillManager;
            if (manager is null)
                throw new InvalidOperationException("独立填字模型尚未初始化，未回退关闭聊天模型。");
            if (!manager.OwnsModel && await manager.HasBusySlotsAsync())
                throw new InvalidOperationException("复用的填字模型仍有进行中的槽位，或无法确认其已空闲，未执行关闭。");
            await manager.StopServiceAsync();
            if (await manager.IsHealthyAsync())
                throw new InvalidOperationException("服务仍在运行。它不属于当前填字模型档案或拒绝关闭，请在对应程序中停止它。");
            if (_hanhuaFillManager is not null)
            {
                await _hanhuaFillManager.DisposeAsync();
                _hanhuaFillManager = null;
            }
            _lastModelSessionId = null;
            if (sharedWithChat) _chatModelState = ModelLifecycleState.Released;
            UpdateTextModelStatus(ModelLifecycleState.Released, role: "填字");
            HanhuaPanel.ShowWorkspaceNotice("填字模型已关闭。");
        }
        catch (Exception error)
        {
            _hanhuaCloseFailed = true;
            UpdateTextModelStatus(ModelLifecycleState.Failed, $"关闭失败：{error.Message}", "填字");
            HanhuaPanel.ShowWorkspaceNotice($"填字模型关闭失败：{error.Message}");
        }
    }

    private async Task StartVideoModelAsync()
    {
        _videoCloseFailed = false;
        try { await VideoPanel.StartModelAsync(); }
        catch (Exception error) { VideoPanel.ShowWorkspaceNotice($"视频模型启动失败：{error.Message}"); }
    }

    private async Task ReleaseVideoModelAsync()
    {
        if (VideoPanel.IsGenerating)
        {
            VideoPanel.ShowWorkspaceNotice("视频正在生成，请等待完成或先取消后再关闭模型。");
            return;
        }
        _videoCloseFailed = false;
        UpdateVideoModelStatus(new(ModelLifecycleState.Starting, "正在关闭"));
        try { await VideoPanel.StopModelServiceAsync(); }
        catch (Exception error)
        {
            _videoCloseFailed = true;
            UpdateVideoModelStatus(new(ModelLifecycleState.Failed, $"关闭失败：{error.Message}"));
        }
    }

    private async void StartTextModelPageButton_Click(object sender, RoutedEventArgs e)
    {
        if (_textModelPageActionInFlight) return;
        _textModelPageActionInFlight = true;
        try
        {
            if (SelectedWorkspace == HanhuaModeItem)
            {
                if (IsCloudGameHanhua())
                {
                    HanhuaPanel.ShowWorkspaceNotice("当前游戏任务使用云端翻译，不会启动本机填字模型。");
                    RefreshHanhuaModelChrome();
                    return;
                }
                if (_hanhuaFillModelState is ModelLifecycleState.Ready or ModelLifecycleState.Reused || _hanhuaCloseFailed)
                {
                    await ReleaseHanhuaFillModelAsync();
                    return;
                }
                try { await EnsureHanhuaFillModelAsync(CancellationToken.None); }
                catch (Exception error)
                {
                    UpdateTextModelStatus(ModelLifecycleState.Failed, error.Message, "填字");
                    HanhuaPanel.ShowWorkspaceNotice($"填字模型启动失败：{error.Message}");
                }
                return;
            }
            if (_chatModelState is ModelLifecycleState.Ready or ModelLifecycleState.Reused || _chatCloseFailed)
                await ReleaseTextModelAsync();
            else
                await StartTextModelAsync();
        }
        finally { _textModelPageActionInFlight = false; }
    }

    private async void StartVideoModelPageButton_Click(object sender, RoutedEventArgs e)
    {
        if (_videoModelPageActionInFlight) return;
        _videoModelPageActionInFlight = true;
        try
        {
            if (_videoModelState is ModelLifecycleState.Ready or ModelLifecycleState.Reused || _videoCloseFailed)
                await ReleaseVideoModelAsync();
            else
                await StartVideoModelAsync();
        }
        finally { _videoModelPageActionInFlight = false; }
    }

    private void ShowWorkspaceModel()
    {
        if (TextModelSummaryText is null || _modelProfiles is null || _modelConfig is null) return;
        if (SelectedWorkspace == HanhuaModeItem)
        {
            if (IsCloudGameHanhua())
            {
                TextModelSummaryText.Text = "云端翻译";
                const string detail = "游戏文本使用云端翻译，不会启动本机填字模型。";
                ToolTipService.SetToolTip(TextModelSummaryText, detail);
                AutomationProperties.SetHelpText(TextModelSummaryText, detail);
                return;
            }
            var fill = _modelProfiles.FindHanhuaFillProfile(_settings.HanhuaFillProfileId);
            if (fill is null)
            {
                TextModelSummaryText.Text = "未配置填字模型";
                ToolTipService.SetToolTip(TextModelSummaryText, null);
                AutomationProperties.SetHelpText(TextModelSummaryText, "");
            }
            else
            {
                SetModelSummary(TextModelSummaryText, fill.DisplayName, fill.Service.BindHost, fill.Service.Port);
            }
            return;
        }
        var textProfile = _modelProfiles.Resolve(_settings.SelectedTextProfileId);
        SetModelSummary(TextModelSummaryText, textProfile.DisplayName, _modelConfig.BindHost, _modelConfig.Port);
    }

    private static void SetModelSummary(TextBlock summary, string name, string host, int port)
    {
        summary.Text = name;
        var detail = $"{name}\n服务地址 {host}:{port}";
        ToolTipService.SetToolTip(summary, detail);
        AutomationProperties.SetHelpText(summary, detail);
    }

    private void UpdateTextModelStatus(ModelLifecycleState state, string? detail = null, string role = "聊天")
    {
        if (IsHanhuaFillSharedWithChat())
        {
            _chatModelState = _hanhuaFillModelState = state;
            if (role == "聊天") _hanhuaCloseFailed = _chatCloseFailed;
            else _chatCloseFailed = _hanhuaCloseFailed;
        }
        else if (role == "聊天")
        {
            _chatModelState = state;
        }
        else if (role == "填字") _hanhuaFillModelState = state;
        var name = role + "模型";
        bool closeFailed = role == "聊天" ? _chatCloseFailed : _hanhuaCloseFailed;
        var (text, color, busy, ready) = state switch
        {
            ModelLifecycleState.Starting when detail is "正在释放" or "正在关闭" => ($"• {name}正在关闭", WarningText, true, false),
            ModelLifecycleState.Starting => ($"• {name}正在启动", WarningText, true, false),
            ModelLifecycleState.Ready => ($"• {name}已启动", PrimaryText, false, true),
            ModelLifecycleState.Reused => ($"• {name}已复用", PrimaryText, false, true),
            ModelLifecycleState.Failed when closeFailed => ($"× {name}关闭失败", ErrorText, false, true),
            ModelLifecycleState.Failed => ($"× {name}启动失败", ErrorText, false, false),
            ModelLifecycleState.Released => ($"○ {name}已释放", MutedText, false, false),
            _ => ($"○ {name}未启动", MutedText, false, false),
        };
        if (QwenStatusText is null || StartTextModelPageButton is null) return;
        SettingsPanel.SetModelOperationStatus(false, detail is null ? text.TrimStart('•', '×', '○', ' ') : $"{text.TrimStart('•', '×', '○', ' ')}：{detail}", busy);
        if ((role == "填字") != (SelectedWorkspace == HanhuaModeItem)) return;
        if (IsCloudGameHanhua())
        {
            RefreshHanhuaModelChrome();
            return;
        }
        StartTextModelPageButton.Visibility = Visibility.Visible;
        SetStatus(QwenStatusText, text, color);
        StartTextModelPageButton.Content = busy ? (detail is "正在释放" or "正在关闭" ? "模型关闭中" : "模型启动中")
            : closeFailed ? "重试关闭模型"
            : ready ? "关闭模型"
            : state == ModelLifecycleState.Failed ? "重新启动模型" : "启动模型";
        StartTextModelPageButton.IsEnabled = !busy;
        var actionName = closeFailed ? $"重试关闭当前{name}" : ready ? $"关闭当前{name}" : $"启动当前{name}";
        AutomationProperties.SetName(StartTextModelPageButton, actionName);
        ToolTipService.SetToolTip(StartTextModelPageButton, ready ? $"关闭当前{name}" : null);
    }

    private bool IsCloudGameHanhua()
        => SelectedWorkspace == HanhuaModeItem
           && HanhuaPanel.CurrentKind == HanhuaKind.Game
           && HanhuaPanel.CurrentEngine == HanhuaEngine.Aliyun;

    private bool IsHanhuaFillSharedWithChat()
    {
        var fillProfile = _modelProfiles?.FindHanhuaFillProfile(_settings.HanhuaFillProfileId);
        return fillProfile is null
            || (_modelConfig is not null
                && _modelManager is not null
                && string.Equals(_modelConfig.ModelPath, fillProfile.Service.ModelPath, StringComparison.OrdinalIgnoreCase));
    }

    private void RefreshHanhuaModelChrome()
    {
        if (TextModelSummaryText is null || QwenStatusText is null || StartTextModelPageButton is null) return;
        ShowWorkspaceModel();
        if (IsCloudGameHanhua())
        {
            SetStatus(QwenStatusText, "○ 开始任务时连接", MutedText);
            ToolTipService.SetToolTip(StartTextModelPageButton, null);
            StartTextModelPageButton.Visibility = Visibility.Collapsed;
            StartTextModelPageButton.IsEnabled = false;
            return;
        }

        ToolTipService.SetToolTip(StartTextModelPageButton, "启动汉化填字模型。开始汉化时也会自动启动。");
        UpdateTextModelStatus(_hanhuaFillModelState, role: "填字");
    }

    private void UpdateVideoModelStatus(ModelLifecycleUpdate update)
    {
        _videoModelState = update.State;
        var (text, color, busy, ready) = update.State switch
        {
            ModelLifecycleState.Starting when update.Detail == "正在关闭" => ("• 视频模型正在关闭", WarningText, true, false),
            ModelLifecycleState.Starting => ("• 视频模型正在启动", WarningText, true, false),
            ModelLifecycleState.Ready => ("• 视频模型已启动", PrimaryText, false, true),
            ModelLifecycleState.Reused => ("• 视频模型已复用", PrimaryText, false, true),
            ModelLifecycleState.Failed when _videoCloseFailed => ("× 视频模型关闭失败", ErrorText, false, true),
            ModelLifecycleState.Failed => ("× 视频模型启动失败", ErrorText, false, false),
            ModelLifecycleState.Released => ("○ 视频模型已释放", MutedText, false, false),
            _ => ("○ 视频模型未启动", MutedText, false, false),
        };
        SetStatus(VideoModelStatusText, text, color);
        StartVideoModelPageButton.Content = busy ? (update.Detail == "正在关闭" ? "模型关闭中" : "模型启动中")
            : _videoCloseFailed ? "重试关闭模型"
            : ready ? "关闭模型"
            : update.State == ModelLifecycleState.Failed ? "重新启动模型" : "启动模型";
        StartVideoModelPageButton.IsEnabled = !busy;
        AutomationProperties.SetName(StartVideoModelPageButton,
            _videoCloseFailed ? "重试关闭当前视频模型"
            : ready ? "关闭当前视频模型" : "启动当前视频模型");
        ToolTipService.SetToolTip(StartVideoModelPageButton, ready
            ? _videoCloseFailed ? "重试关闭当前视频模型" : "关闭当前视频模型" : null);
        SettingsPanel.SetModelOperationStatus(true, update.Detail is null ? text.TrimStart('•', '×', '○', ' ') : $"{text.TrimStart('•', '×', '○', ' ')}：{update.Detail}", busy);
    }

    private async void SendButton_Click(object sender, RoutedEventArgs e)
    {
        if (IsActiveSessionGenerating())
        {
            try { ActiveGeneration?.Cts.Cancel(); } catch { }
            SetNotice("正在停止当前会话的生成…", WarningText);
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
        if (_settings.SegmentedLongForm
            && LongFormPlanner.CanContinueNextSegment(plan, _history))
        {
            await SendAsync(isSegmentContinue: true);
            return;
        }

        if (!ConversationExport.CanContinue(_history, _lastFinishReason))
        {
            SetNotice("当前没有可继续的回复。", WarningText);
            UpdateContinueButtonState();
            return;
        }

        // True assistant prefill: no synthetic "请继续写" user turn.
        await SendAsync(isContinuation: true);
    }

    private static bool ControlDown => InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Control).HasFlag(CoreVirtualKeyStates.Down);

    private async void InputBox_PreviewKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (sender is not TextBox input) return;
        var shift = InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Shift)
            .HasFlag(CoreVirtualKeyStates.Down);

        if (!shift && (e.Key == VirtualKey.Up || e.Key == VirtualKey.Down) && !input.Text.Contains('\n'))
        {
            e.Handled = true;
            var recalled = e.Key == VirtualKey.Up
                ? _inputHistory.Previous(input.Text)
                : _inputHistory.Next(input.Text);
            input.Text = recalled;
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

    private void UpdateChatEmptyState()
    {
        var empty = TranscriptItems.Count == 0;
        ChatIntroduction.Visibility = empty ? Visibility.Visible : Visibility.Collapsed;
        TranscriptList.Visibility = empty ? Visibility.Collapsed : Visibility.Visible;
        UpdateChatLandingLayout();
    }

    private void ExpandChatInputButton_Click(object sender, RoutedEventArgs e)
        => ShowExpandedEditor(ExpandedEditorMode.Chat, "展开编辑聊天消息", InputBox.Text, "发送");

    private void ShowVideoExpandedText(string title, string text, bool readOnly)
        => ShowExpandedEditor(readOnly ? ExpandedEditorMode.ReadOnly : ExpandedEditorMode.Video, title, text, readOnly ? "关闭" : "生成视频");

    private void ShowExpandedEditor(ExpandedEditorMode mode, string title, string text, string actionLabel)
    {
        _expandedEditorMode = mode;
        ExpandedEditorTitle.Text = title;
        ExpandedEditorText.Text = text;
        ExpandedEditorText.IsReadOnly = mode == ExpandedEditorMode.ReadOnly;
        ExpandedEditorHint.Text = mode == ExpandedEditorMode.ReadOnly
            ? "完整内容可选择，也可以复制到剪贴板"
            : mode == ExpandedEditorMode.Chat
                ? ChatInteractionPolicy.EnterHint(_reading.Workspaces.ChatCtrlEnter, "发送")
                : ChatInteractionPolicy.EnterHint(_reading.Workspaces.VideoCtrlEnter, "生成") + "    输入 @ 插入参考标签";
        ExpandedEditorCopyButton.Visibility = mode == ExpandedEditorMode.ReadOnly ? Visibility.Visible : Visibility.Collapsed;
        ExpandedEditorCloseButton.Content = mode == ExpandedEditorMode.ReadOnly ? "关闭" : "收起";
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
        DispatcherQueue.TryEnqueue(() =>
        {
            ExpandedEditorText.SelectionStart = ExpandedEditorText.Text.Length;
            ExpandedEditorText.Focus(FocusState.Programmatic);
        });
    }

    private void CloseExpandedEditorButton_Click(object sender, RoutedEventArgs e)
        => CloseExpandedEditor(commitText: true);

    private void CloseExpandedEditor(bool commitText)
    {
        if (commitText)
        {
            if (_expandedEditorMode == ExpandedEditorMode.Chat) InputBox.Text = ExpandedEditorText.Text;
            else if (_expandedEditorMode == ExpandedEditorMode.Video) VideoPanel.ApplyExpandedPrompt(ExpandedEditorText.Text);
        }
        HideExpandedMentions();
        ExpandedEditorOverlay.Visibility = Visibility.Collapsed;
        ExpandedEditorOverlay.IsHitTestVisible = false;
        if (_expandedEditorMode == ExpandedEditorMode.Chat) InputBox.Focus(FocusState.Programmatic);
    }

    private async void ExpandedEditorActionButton_Click(object sender, RoutedEventArgs e)
    {
        if (_expandedEditorMode == ExpandedEditorMode.ReadOnly) { CloseExpandedEditor(commitText: false); return; }
        var mode = _expandedEditorMode;
        var text = ExpandedEditorText.Text;
        CloseExpandedEditor(commitText: true);
        if (mode == ExpandedEditorMode.Chat) await SendAsync();
        else await VideoPanel.GenerateFromExpandedPromptAsync(text);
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
        bool controlRequired = _expandedEditorMode == ExpandedEditorMode.Video ? _reading.Workspaces.VideoCtrlEnter : _reading.Workspaces.ChatCtrlEnter;
        if (ChatInteractionPolicy.ResolveEnter(e.Key == VirtualKey.Enter, shift, ControlDown, controlRequired) != ComposerKeyAction.Send) return;
        e.Handled = true;
        var mode = _expandedEditorMode;
        var text = ExpandedEditorText.Text;
        CloseExpandedEditor(commitText: true);
        if (mode == ExpandedEditorMode.Chat) await SendAsync();
        else await VideoPanel.GenerateFromExpandedPromptAsync(text);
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
            VideoPanel.CurrentTemplateMedia());
        ExpandedTemplatePicker.Visibility = Visibility.Visible;
    }

    private void ExpandedTemplatePicker_InsertRequested(object sender, VideoPromptTemplateInsert insert)
    {
        VideoPanel.ApplyPromptTemplate(insert.Title, insert.Text, ExpandedEditorText.Text);
        ExpandedEditorText.Text = VideoPanel.ComposerText;
        if (ExpandedTemplatePicker is not null)
            ExpandedTemplatePicker.Visibility = Visibility.Collapsed;
    }

    private void ExpandedTemplatePicker_Cancelled(object sender, EventArgs e)
    {
        if (ExpandedTemplatePicker is not null)
            ExpandedTemplatePicker.Visibility = Visibility.Collapsed;
    }

    private void ExpandedEditorCopyButton_Click(object sender, RoutedEventArgs e)
    {
        var package = new DataPackage();
        package.SetText(ExpandedEditorText.Text);
        Clipboard.SetContent(package);
        Clipboard.Flush();
    }

    private bool IsActiveSessionGenerating()
        => ActiveGeneration is not null;

    private bool IsViewingSession(string sessionId)
        => _sessions.Active.Id == sessionId;

    private async Task SendAsync(
        string? forcedUserMessage = null,
        string? displayUserLabel = null,
        bool isContinuation = false,
        bool isSegmentContinue = false,
        bool skipAttachments = false)
    {
        if (_modelManager is null || _chatClient is null) return;

        var hanhuaBusy = HanhuaArbitration.RefuseChat(HanhuaPanel.IsBusy);
        if (hanhuaBusy is not null)
        {
            SetNotice(hanhuaBusy, WarningText);
            return;
        }

        if (VideoPanel.IsGenerating)
        {
            SetNotice("视频仍在生成；请先等待完成或取消视频任务。", WarningText);
            return;
        }

        var owner = _sessions.Active;
        if (FindGeneration(owner.Id) is not null)
        {
            SetNotice("当前会话仍在生成中，请先点「停止」或等完成后再发。", WarningText);
            return;
        }

        var submittedInput = InputBox.Text;
        string userMessage;
        string visibleUserText;
        List<ChatMessage> requestHistory;
        var isSegmentTurn = false;
        var requestedMax = _settings.MaxOutputTokens;
        IReadOnlyList<ChatAttachment>? attachmentSnapshot = null;
        string? attachmentPrompt = null;

        if (isContinuation && !isSegmentContinue)
        {
            if (!ConversationExport.CanContinue(_history, _lastFinishReason))
            {
                SetNotice("当前没有可继续的回复。", WarningText);
                return;
            }
            // Prefill uses history as-is (ends on incomplete assistant). UserMessage is only
            // a log label — it is not sent as a new chat turn.
            userMessage = ConversationExport.ContinuePrompt;
            visibleUserText = displayUserLabel ?? ConversationExport.ContinueUserLabel;
            requestHistory = _history.Select(m => new ChatMessage(m.Role, m.Content)).ToList();
            // Prefill continue: keep settings max (already length-capped last turn).
            requestedMax = _settings.MaxOutputTokens;
        }
        else if (isSegmentContinue)
        {
            if (!_settings.SegmentedLongForm)
            {
                SetNotice("长文分段写作已关闭，可在设置中开启。", WarningText);
                owner.LongFormPlan = null;
                UpdateContinueButtonState();
                return;
            }

            var plan = owner.LongFormPlan;
            if (!LongFormPlanner.CanContinueNextSegment(plan, _history) || plan is null)
            {
                SetNotice("当前没有待续写的长文分段。", WarningText);
                UpdateContinueButtonState();
                return;
            }

            var segIndex = plan.NextSegmentIndex;
            userMessage = LongFormPlanner.BuildSegmentUserMessage(plan, segIndex);
            visibleUserText = displayUserLabel ?? LongFormPlanner.SegmentVisibleLabel(plan, segIndex);
            requestHistory = _history.Select(m => new ChatMessage(m.Role, m.Content)).ToList();
            isSegmentTurn = true;
            requestedMax = LongFormPlanner.SuggestMaxOutputTokens(
                plan.SegmentChars, _settings.MaxOutputTokens, segmentTurn: true);
        }
        else
        {
            var prompt = forcedUserMessage ?? submittedInput.Trim();
            if (skipAttachments)
            {
                userMessage = prompt;
                visibleUserText = displayUserLabel ?? prompt;
            }
            else
            {
                var loaded = LoadAttachments(refresh: true);
                attachmentSnapshot = loaded.Attachments;
                attachmentPrompt = prompt;
                if (loaded.Errors.Count > 0)
                    SetNotice(string.Join(" ", loaded.Errors), WarningText);
                userMessage = ChatAttachmentComposer.BuildModelMessage(prompt, loaded.Attachments);
                var truncated = loaded.Attachments.Where(item => item.Truncated).ToArray();
                if (truncated.Length > 0)
                {
                    var limit = CurrentAttachmentPolicy().MaxCharsPerFile;
                    SetNotice($"已读入 {loaded.Readable.Sum(item => item.TextContent?.Length ?? 0):N0} 字。{string.Join("、", truncated.Select(item => item.FileName))} 已按每文件 {limit:N0} 字截断。", WarningText);
                }
                if (userMessage.Length == 0)
                {
                    if (loaded.Errors.Count == 0)
                        SetNotice("请输入消息，或添加可读的文本附件。", WarningText);
                    return;
                }
                visibleUserText = displayUserLabel ?? ChatAttachmentComposer.BuildVisibleMessage(prompt, loaded.Attachments);
                _attachmentPaths.Clear();
                RebuildChatAttachmentChips();
            }
            if (userMessage.Length == 0)
            {
                SetNotice("请输入消息，或添加可读的文本附件。", WarningText);
                return;
            }
            requestHistory = _history.Select(m => new ChatMessage(m.Role, m.Content)).ToList();

            // New user turn replaces any unfinished long-form plan.
            owner.LongFormPlan = null;
            if (_settings.SegmentedLongForm
                && LongFormPlanner.TryBeginSegmentedPlan(prompt) is { } newPlan)
            {
                owner.LongFormPlan = newPlan;
                userMessage = LongFormPlanner.BuildSegmentUserMessage(newPlan, 0);
                visibleUserText = displayUserLabel
                    ?? LongFormPlanner.SegmentVisibleLabel(newPlan, 0);
                isSegmentTurn = true;
                requestedMax = LongFormPlanner.SuggestMaxOutputTokens(
                    newPlan.SegmentChars, _settings.MaxOutputTokens, segmentTurn: true);
            }
            else if (_settings.AutoTightenOutputTokens)
            {
                requestedMax = LongFormPlanner.ResolveRequestMaxOutputTokens(
                    userMessage, _settings.MaxOutputTokens, activePlan: null, isSegmentTurn: false);
            }
            else
            {
                requestedMax = _settings.MaxOutputTokens;
            }
            // The first segment keeps the original attachment snapshot. Its segment
            // instruction becomes the protected prompt, and the real tokenizer still
            // decides how much file content can accompany that segment.
            if (isSegmentTurn && attachmentSnapshot is not null)
                attachmentPrompt = userMessage;
        }

        var turn = new ChatQueuedTurn(
            owner.Id,
            userMessage,
            visibleUserText,
            submittedInput,
            isContinuation && !isSegmentContinue,
            isSegmentTurn,
            !(isContinuation && !isSegmentContinue) && _settings.UseMemos,
            _settings.SaveChatLogs,
            owner.MemosSessionId,
            requestHistory,
            requestedMax,
            RestoreInputOnCancel: !isContinuation && !isSegmentContinue && forcedUserMessage is null,
            SystemInstruction: owner.SystemInstruction,
            AttachmentSnapshot: attachmentSnapshot,
            UserPrompt: attachmentPrompt);

        if (_generations.Count >= MaxParallelGenerations)
        {
            EnqueueActiveChatTurn(turn);
            if (turn.RestoreInputOnCancel)
                InputBox.Text = string.Empty;
            return;
        }

        if (turn.RestoreInputOnCancel)
            InputBox.Text = string.Empty;
        await RunChatTurnAsync(turn, owner);
    }

    private async Task RunChatTurnAsync(ChatQueuedTurn turn, ConversationSession owner)
    {
        // Snapshot history/session before any await so a later session switch cannot re-route this job.
        var gen = new SessionGeneration
        {
            SessionId = turn.SessionId,
            Session = owner,
            UserMessage = turn.UserMessage,
            VisibleUserText = turn.VisibleUserText,
            IsContinuation = turn.IsContinuation,
            IsSegmentTurn = turn.IsSegmentTurn,
            UseMemos = turn.UseMemos,
            SaveLog = turn.SaveLog,
            MemosSessionId = turn.MemosSessionId,
            RequestHistory = turn.RequestHistory.ToList(),
            RequestedMaxOutputTokens = turn.RequestedMaxOutputTokens,
            SystemInstruction = turn.SystemInstruction,
            AttachmentSnapshot = turn.AttachmentSnapshot,
            UserPrompt = turn.UserPrompt,
        };

        var sendToken = gen.Cts.Token;
        _generations[gen.SessionId] = gen;
        RefreshComposerBusyState();
        if (_generations.Count > 1)
        {
            SetNotice($"并发生成 {_generations.Count}/{MaxParallelGenerations}：当前会话已发送，其它会话后台继续。", MutedText);
        }
        else
        {
            var goalNote = LongFormPlanner.GoalFeedback(
                userMessage: gen.Session.LongFormPlan?.OriginalUserPrompt ?? gen.VisibleUserText,
                settingsMax: _settings.MaxOutputTokens,
                effectiveMax: gen.RequestedMaxOutputTokens,
                autoTighten: _settings.AutoTightenOutputTokens,
                segmentedEnabled: _settings.SegmentedLongForm,
                plan: gen.Session.LongFormPlan,
                isSegmentTurn: gen.IsSegmentTurn);
            gen.ProgressBaseNote = goalNote;
            if (goalNote is not null)
                SetNotice(goalNote, MutedText);
        }

        TranscriptEntry? submittedEntry = null;
        TranscriptEntry? replyEntry = null;
        try
        {
            if (IsViewingSession(gen.SessionId))
                UpdateTextModelStatus(ModelLifecycleState.Starting);
            if (_settings.EnforceTextVideoModelExclusivity)
                await VideoPanel.ReleaseModelAsync(sendToken);
            try
            {
                await _modelManager.EnsureAvailableAsync(sendToken);
            }
            catch (Exception error)
            {
                if (IsViewingSession(gen.SessionId)) UpdateTextModelStatus(ModelLifecycleState.Failed, error.Message);
                throw;
            }
            if (IsViewingSession(gen.SessionId))
                UpdateTextModelStatus(_modelManager.OwnsModel ? ModelLifecycleState.Ready : ModelLifecycleState.Reused);

            var resetServerCache = ModelSessionCache.ShouldReset(
                _lastModelSessionId, gen.SessionId, _generations.Count);
            if (resetServerCache)
            {
                try { await _modelManager.EraseIdleSlotsAsync(sendToken); }
                catch (Exception) { /* older llama-server builds may lack /slots */ }
            }

            string? memoryContext = null;
            MemosStdioClient? memoryClient = null;
            if (gen.UseMemos)
            {
                try
                {
                    if (IsViewingSession(gen.SessionId))
                        SetNotice("记忆召回中", WarningText);
                    memoryClient = await EnsureMemosAsync();
                    memoryContext = await memoryClient.RecallAsync(gen.UserMessage, _settings.MemosTopK, sendToken);
                }
                catch (OperationCanceledException) when (sendToken.IsCancellationRequested)
                {
                    throw;
                }
                catch (Exception error)
                {
                    if (IsViewingSession(gen.SessionId))
                    {
                        SetNotice($"MemOS 召回失败，本轮按无记忆模式继续：{error.Message}", WarningText);
                    }
                }
            }

            // Prefer live server n_ctx (after kv-unified / slot split) over the settings label.
            var effectiveContext = _modelManager.EffectiveContextSize > 0
                ? _modelManager.EffectiveContextSize
                : _activeModelSettings.ContextSize;
            var contextPolicy = new ContextWindowPolicy(
                effectiveContext,
                gen.RequestedMaxOutputTokens,
                _settings.MaxHistoryRounds);
            if (_chatClient is null) throw new InvalidOperationException("文本模型尚未初始化。");
            FittedPrompt fitted;
            if (gen.IsContinuation)
            {
                fitted = await AssistantContinuation.BuildPrefillAsync(
                    gen.RequestHistory, _chatClient, contextPolicy, sendToken, gen.SystemInstruction);
            }
            else
            {
                // The chip preview is an estimate. Before the actual request, count the
                // current system instruction, recalled memory and retained history with
                // the model tokenizer, then trim only the attachment suffix if needed.
                if (gen.AttachmentSnapshot is { Count: > 0 } && gen.UserPrompt is not null)
                {
                    var prefix = await ConversationContext.BuildAsync(
                        gen.RequestHistory, string.Empty, _chatClient,
                        recalledMemory: memoryContext,
                        systemInstruction: gen.SystemInstruction,
                        policy: contextPolicy,
                        cancellationToken: sendToken);
                    var prefixMessages = prefix.Messages.Take(prefix.Messages.Count - 1).ToArray();
                    var exact = await ChatAttachmentContextFitter.FitAttachmentsAsync(
                        prefixMessages, gen.UserPrompt, gen.AttachmentSnapshot,
                        ContextBudget.InputTokenBudget(contextPolicy), _chatClient, sendToken);
                    gen.UserMessage = exact.Message;
                    if (exact.OmittedAttachmentCharacters > 0 && IsViewingSession(gen.SessionId))
                        SetNotice($"附件按当前上下文实际读入 {exact.IncludedAttachmentCharacters:N0} 字，省略 {exact.OmittedAttachmentCharacters:N0} 字。", WarningText);
                }
                fitted = await ConversationContext.BuildAsync(
                    gen.RequestHistory, gen.UserMessage, _chatClient,
                    recalledMemory: memoryContext,
                    systemInstruction: gen.SystemInstruction,
                    policy: contextPolicy,
                    cancellationToken: sendToken);
            }
            var requestMessages = fitted.Messages;
            var thinking = _activeModelSettings.ReasoningEnabled && !gen.IsContinuation;
            var budget = ContextBudget.Plan(
                fitted.PromptTokens,
                effectiveContext,
                gen.RequestedMaxOutputTokens,
                thinking);
            var maxOutputTokens = budget.AnswerTokens;
            gen.AppliedMaxOutputTokens = maxOutputTokens;
            gen.StartedTimestamp = Stopwatch.GetTimestamp();
            if (IsViewingSession(gen.SessionId) && _generations.Count == 1)
                SetNotice(FormatLiveGenerationProgress(gen, outputChars: 0), MutedText);

            // Prefill continuation turns thinking off. A normal turn keeps the server think cap
            // separate from the answer budget.
            var generation = ChatGenerationOptions.FromSettings(
                _settings,
                _activeModelSettings.ModelAlias,
                budget.MaxTokens,
                enableThinking: gen.IsContinuation ? false : null,
                reasoningEnabled: thinking,
                thinkingTokens: budget.ThinkingTokens)
                with
                {
                    SlotId = 0,
                    CachePrompt = !resetServerCache,
                };
            _lastModelSessionId = gen.SessionId;

            var previousAssistant = gen.IsContinuation ? gen.RequestHistory[^1].Content : string.Empty;

            if (IsViewingSession(gen.SessionId))
            {
                if (gen.IsContinuation)
                {
                    // Extend the existing assistant bubble — do not invent a fake user turn.
                    replyEntry = TranscriptItems.LastOrDefault(item => TranscriptPresentationPolicy.IsAssistant(item.Label));
                    if (replyEntry is not null)
                    {
                        replyEntry.ResumeStreaming(previousAssistant);
                        gen.ReplyEntry = replyEntry;
                        ScrollTranscriptToQuestion(replyEntry);
                    }
                    else
                    {
                        replyEntry = AppendTurn(TranscriptPresentationPolicy.AssistantLabel, previousAssistant, PrimaryText, isStreaming: true);
                        gen.ReplyEntry = replyEntry;
                    }
                }
                else
                {
                    submittedEntry = AppendTurn("你", gen.VisibleUserText, PrimaryText);
                    gen.SubmittedEntry = submittedEntry;
                }
            }

            ChatCompletionResult completion;
            if (_settings.StreamResponses)
            {
                if (IsViewingSession(gen.SessionId) && !gen.IsContinuation)
                {
                    replyEntry = AppendTurn(TranscriptPresentationPolicy.AssistantLabel, string.Empty, PrimaryText, isStreaming: true);
                    gen.ReplyEntry = replyEntry;
                    if (submittedEntry is not null)
                        ScrollTranscriptToQuestion(submittedEntry);
                }

                var lastUpdate = Stopwatch.GetTimestamp();
                var lastProgressUpdate = Stopwatch.GetTimestamp();
                completion = await _chatClient.CompleteStreamingAsync(requestMessages, generation, delta =>
                {
                    gen.Accumulated.Append(delta);
                    // Slightly longer throttle: live Markdown re-parse is heavier than plain text.
                    if (Stopwatch.GetElapsedTime(lastUpdate) < TimeSpan.FromMilliseconds(120)) return;
                    lastUpdate = Stopwatch.GetTimestamp();
                    // Prefill streams re-emit prior text then new tokens; snapshot is the full body.
                    var snapshot = gen.IsContinuation
                        ? AssistantContinuation.MergeResponse(previousAssistant, gen.Accumulated.ToString())
                        : gen.Accumulated.ToString();
                    // Only paint tokens onto this job's bubble while its session is on screen.
                    if (!IsViewingSession(gen.SessionId)) return;
                    var refreshProgress = Stopwatch.GetElapsedTime(lastProgressUpdate) >= TimeSpan.FromSeconds(1);
                    if (refreshProgress)
                        lastProgressUpdate = Stopwatch.GetTimestamp();
                    var charsForProgress = CountCjkRough(snapshot);
                    DispatcherQueue.TryEnqueue(() =>
                    {
                        if (!IsViewingSession(gen.SessionId)) return;
                        // Prefer the bubble created for this gen — never "last streaming in the list".
                        var live = gen.ReplyEntry;
                        if (live is null || !TranscriptItems.Contains(live))
                        {
                            live = FindStreamingReplyForGeneration(gen);
                            gen.ReplyEntry = live;
                        }
                        live?.UpdateStreamingText(snapshot);
                        if (refreshProgress && _generations.Count == 1)
                            SetNotice(FormatLiveGenerationProgress(gen, charsForProgress), MutedText);
                    });
                }, sendToken);

                var finalBody = gen.IsContinuation
                    ? AssistantContinuation.MergeResponse(previousAssistant, completion.Content)
                    : completion.Content;
                completion = completion with { Content = finalBody };

                if (IsViewingSession(gen.SessionId))
                {
                    var live = gen.ReplyEntry;
                    if (live is null || !TranscriptItems.Contains(live))
                        live = FindStreamingReplyForGeneration(gen) ?? replyEntry;
                    live?.Complete(finalBody);
                    gen.ReplyEntry = live;
                    var question = gen.SubmittedEntry ?? submittedEntry ?? live;
                    if (question is not null && live is not null)
                        ScrollTranscriptToQuestion(TranscriptPresentationPolicy.AnchorAfterReply(question, live));
                }
            }
            else
            {
                completion = await _chatClient.CompleteWithDetailsAsync(requestMessages, generation, sendToken);
                var finalBody = gen.IsContinuation
                    ? AssistantContinuation.MergeResponse(previousAssistant, completion.Content)
                    : completion.Content;
                completion = completion with { Content = finalBody };
                gen.Accumulated.Clear();
                gen.Accumulated.Append(finalBody);
                if (IsViewingSession(gen.SessionId))
                {
                    if (gen.IsContinuation)
                    {
                        var live = gen.ReplyEntry ?? TranscriptItems.LastOrDefault(item => TranscriptPresentationPolicy.IsAssistant(item.Label));
                        live?.Complete(finalBody);
                        gen.ReplyEntry = live;
                        if (live is not null)
                            ScrollTranscriptToQuestion(live);
                    }
                    else
                    {
                        replyEntry = AppendTurn(TranscriptPresentationPolicy.AssistantLabel, finalBody, PrimaryText);
                        gen.ReplyEntry = replyEntry;
                        var question = gen.SubmittedEntry ?? submittedEntry;
                        if (question is not null)
                            ScrollTranscriptToQuestion(TranscriptPresentationPolicy.AnchorAfterReply(question, replyEntry));
                    }
                }
            }

            CommitGenerationSuccess(gen, completion, maxOutputTokens, memoryClient);
        }
        catch (OperationCanceledException) when (sendToken.IsCancellationRequested)
        {
            CommitGenerationCancelled(
                gen,
                turn.SubmittedInput,
                restoreInput: turn.RestoreInputOnCancel);
        }
        catch (Exception error)
        {
            CommitGenerationFailed(
                gen,
                error,
                turn.SubmittedInput,
                restoreInput: turn.RestoreInputOnCancel);
        }
        finally
        {
            if (_generations.TryGetValue(gen.SessionId, out var current) && ReferenceEquals(current, gen))
                _generations.Remove(gen.SessionId);
            try { gen.Cts.Dispose(); } catch { }
            RefreshComposerBusyState();
            UpdateMemosStatus();
            UpdateContinueButtonState();
            RefreshSessionPicker();
            await StartNextChatQueuedAsync();
        }
    }

    private void EnqueueActiveChatTurn(ChatQueuedTurn turn)
    {
        var position = _chatQueue.Enqueue(turn);
        var status = SessionJobQueue<ChatQueuedTurn>.FormatStatus(position);
        SetNotice(status, MutedText);
        if (IsViewingSession(turn.SessionId))
            AppendSystem(status, dedupeIdentical: true);
        CaptureActiveSession();
        PersistSessions();
        RefreshComposerBusyState();
        RefreshSessionPicker();
    }

    private bool CancelActiveChatQueue()
    {
        if (!_chatQueue.Remove(_sessions.Active.Id)) return false;
        SetNotice("已取消排队。", MutedText);
        RefreshQueuedChatNotices();
        RefreshComposerBusyState();
        return true;
    }

    private void RefreshQueuedChatNotices()
    {
        var position = _chatQueue.Position(_sessions.Active.Id);
        if (position is int place)
            SetNotice(SessionJobQueue<ChatQueuedTurn>.FormatStatus(place), MutedText);
    }

    private async Task StartNextChatQueuedAsync()
    {
        if (!_drainChatQueue || _generations.Count >= MaxParallelGenerations) return;
        if (VideoPanel.IsGenerating) return;
        var next = _chatQueue.Dequeue();
        if (next is null) return;
        var session = _sessions.Find(next.SessionId);
        if (session is null)
        {
            await StartNextChatQueuedAsync();
            return;
        }
        RefreshQueuedChatNotices();
        await RunChatTurnAsync(next, session);
    }

    private TranscriptEntry? FindStreamingReplyEntry()
        => TranscriptItems.LastOrDefault(item => TranscriptPresentationPolicy.IsAssistant(item.Label) && item.IsStreaming);

    /// <summary>Locate this job's streaming bubble without stealing another generation's row.</summary>
    private TranscriptEntry? FindStreamingReplyForGeneration(SessionGeneration gen)
    {
        if (gen.ReplyEntry is not null && TranscriptItems.Contains(gen.ReplyEntry))
            return gen.ReplyEntry;

        // Prefer the assistant row after this generation's user bubble.
        if (gen.SubmittedEntry is not null && TranscriptItems.Contains(gen.SubmittedEntry))
        {
            var idx = TranscriptItems.IndexOf(gen.SubmittedEntry);
            for (var i = idx + 1; i < TranscriptItems.Count; i++)
            {
                if (TranscriptPresentationPolicy.IsAssistant(TranscriptItems[i].Label) && TranscriptItems[i].IsStreaming)
                    return TranscriptItems[i];
            }
        }

        // Fallback: use the last streaming assistant only when its preceding user matches this generation.
        for (var i = TranscriptItems.Count - 1; i >= 0; i--)
        {
            var item = TranscriptItems[i];
            if (!TranscriptPresentationPolicy.IsAssistant(item.Label) || !item.IsStreaming) continue;
            for (var j = i - 1; j >= 0; j--)
            {
                if (TranscriptItems[j].Label != "你") continue;
                return string.Equals(TranscriptItems[j].Text, gen.VisibleUserText, StringComparison.Ordinal)
                    ? item
                    : null;
            }
            return null;
        }

        return null;
    }

    /// <summary>
    /// Upsert this round's user/assistant pair into a session transcript (idempotent — fixes double replies).
    /// </summary>
    private static void UpsertGenerationTranscript(ConversationSession session, SessionGeneration gen, string assistantMessage)
    {
        var turns = session.Transcript
            .Where(t => SystemNoticePolicy.ShouldPersist(t.Label, t.Text))
            .ToList();

        // Remove any existing pair for this user turn (partial stream capture, retries, etc.).
        for (var i = turns.Count - 1; i >= 0; i--)
        {
            if (turns[i].Label != "你"
                || !string.Equals(turns[i].Text, gen.VisibleUserText, StringComparison.Ordinal))
            {
                continue;
            }

            var removeCount = 1;
            if (i + 1 < turns.Count && TranscriptPresentationPolicy.IsAssistant(turns[i + 1].Label))
                removeCount = 2;
            turns.RemoveRange(i, removeCount);
            // Keep scanning in case older partial duplicates exist.
        }

        turns.Add(new ConversationTurn("你", gen.VisibleUserText));
        turns.Add(new ConversationTurn(TranscriptPresentationPolicy.AssistantLabel, assistantMessage));
        session.Transcript = turns;
        session.UpdatedAt = DateTimeOffset.Now;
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
            turns[i] = new ConversationTurn(TranscriptPresentationPolicy.AssistantLabel, assistantMessage);
            session.Transcript = turns;
            session.UpdatedAt = DateTimeOffset.Now;
            return;
        }

        turns.Add(new ConversationTurn(TranscriptPresentationPolicy.AssistantLabel, assistantMessage));
        session.Transcript = turns;
        session.UpdatedAt = DateTimeOffset.Now;
    }

    private void CommitGenerationSuccess(
        SessionGeneration gen,
        ChatCompletionResult completion,
        int maxOutputTokens,
        MemosStdioClient? memoryClient)
    {
        var assistantMessage = completion.Content;
        var viewing = IsViewingSession(gen.SessionId);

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
            gen.Session.History = gen.RequestHistory
                .Concat([new ChatMessage("user", gen.UserMessage), new ChatMessage("assistant", assistantMessage)])
                .ToList();
            // Idempotent transcript write for this round avoids duplicate assistant rows after mid-stream capture.
            UpsertGenerationTranscript(gen.Session, gen, assistantMessage);
        }
        gen.Session.LastFinishReason = completion.FinishReason;
        gen.Session.UpdatedAt = DateTimeOffset.Now;
        if (gen.Session.Title is "新会话" or "")
            gen.Session.Title = ConversationSession.SuggestTitle(gen.Session.History);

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
            _history.Clear();
            _history.AddRange(gen.Session.History.Select(m => new ChatMessage(m.Role, m.Content)));
            if (!gen.IsContinuation) _inputHistory.Record(gen.UserMessage);
            _lastFinishReason = completion.FinishReason;

            // Rebuild UI from the canonical session transcript so any stale stream rows are gone.
            RebuildVisibleTranscriptFromSession(gen.Session, liveGen: null);
            RestoreQuestionAnchorAfterRebuild(gen.Session, gen.VisibleUserText);
            PersistSessions();
        }
        else
        {
            PersistSessions();
        }

        if (gen.SaveLog && _chatLog is not null)
        {
            _chatLog.Enabled = true;
            try
            {
                _chatLog.RecordSuccessfulRound(
                    gen.IsContinuation ? ConversationExport.ContinueUserLabel : gen.UserMessage,
                    assistantMessage);
            }
            catch (Exception error)
            {
                if (viewing)
                {
                    SetNotice($"日志写入失败：{error.Message}", WarningText);
                }
            }
        }

        if (gen.UseMemos && memoryClient is not null
            && !string.Equals(completion.FinishReason, "cancelled", StringComparison.OrdinalIgnoreCase))
        {
            var capturedClient = memoryClient;
            var memosSessionId = gen.MemosSessionId;
            var userMessage = gen.UserMessage;
            _memoryQueue.Enqueue(async cancellationToken =>
                await capturedClient.RememberAsync(userMessage, assistantMessage, memosSessionId, cancellationToken));
        }

        if (viewing)
        {
            var remaining = gen.Session.LongFormPlan;
            var cjk = CountCjkRough(assistantMessage);
            var elapsed = gen.StartedTimestamp == 0
                ? 0
                : (int)Stopwatch.GetElapsedTime(gen.StartedTimestamp).TotalSeconds;
            if (string.Equals(completion.FinishReason, "cancelled", StringComparison.OrdinalIgnoreCase))
                SetNotice(
                    $"已停止（约 {cjk} 字，用时 {elapsed}s）。可点「{LongFormPlanner.PrefillContinueButtonLabel}」从中断处接着写。",
                    WarningText);
            else if (remaining is not null && remaining.Active)
                SetNotice(
                    $"第 {remaining.CompletedSegments}/{remaining.TotalSegments} 段完成（约 {cjk} 字，用时 {elapsed}s，全文约 {remaining.TargetChars} 字）。点「{LongFormPlanner.NextSegmentButtonLabel}」续写。",
                    MutedText);
            else if (gen.IsSegmentTurn && remaining is null)
                SetNotice($"长文全部分段已完成（末段约 {cjk} 字，用时 {elapsed}s）。", MutedText);
            else if (string.Equals(completion.FinishReason, "length", StringComparison.OrdinalIgnoreCase))
                SetNotice(
                    $"已达本轮上限 {maxOutputTokens} token（约 {cjk} 字，用时 {elapsed}s）。可点「{LongFormPlanner.PrefillContinueButtonLabel}」接着写，或在设置中提高最大输出。",
                    WarningText);
            else if (gen.IsContinuation)
                SetNotice($"已从中断处继续（本段约 {cjk} 字，用时 {elapsed}s）。", MutedText);
            else if (elapsed >= 3 || cjk >= 200)
                SetNotice($"本轮完成（约 {cjk} 字，用时 {elapsed}s，上限 {maxOutputTokens} token）。", MutedText);
        }
        else
        {
            SetNotice($"会话「{gen.Session.Title}」已在后台生成完成。", MutedText);
        }
    }

    private void CommitGenerationCancelled(SessionGeneration gen, string submittedInput, bool restoreInput)
    {
        var partial = gen.Accumulated.ToString().Trim();
        var viewing = IsViewingSession(gen.SessionId);

        if (gen.IsContinuation)
        {
            var previous = gen.RequestHistory[^1].Content;
            if (partial.Length > 0)
            {
                var merged = AssistantContinuation.MergeResponse(previous, partial);
                CommitGenerationSuccess(
                    gen,
                    new ChatCompletionResult(merged, "cancelled", null, null),
                    _settings.MaxOutputTokens,
                    memoryClient: null);
                return;
            }

            // No new tokens: restore the incomplete answer; never delete the original bubble.
            if (viewing && gen.ReplyEntry is not null)
                gen.ReplyEntry.Complete(previous);
            if (viewing)
                SetNotice("已停止继续生成，已保留中断前的内容。", WarningText);
            else
                SetNotice($"已停止会话「{gen.Session.Title}」的继续生成。", WarningText);
            return;
        }

        if (partial.Length > 0)
        {
            // Keep partial like a cancelled completion.
            CommitGenerationSuccess(
                gen,
                new ChatCompletionResult(partial, "cancelled", null, null),
                _settings.MaxOutputTokens,
                memoryClient: null);
            return;
        }

        if (viewing)
        {
            RemoveGenerationBubblesFromUi(gen);
            if (restoreInput && InputBox.Text.Length == 0) InputBox.Text = submittedInput;
            SetNotice("已停止生成。", WarningText);
        }
        else
        {
            // Drop a partial mid-stream capture for this round if nothing useful was produced.
            StripIncompleteGenerationFromTranscript(gen.Session, gen);
            SetNotice($"已停止会话「{gen.Session.Title}」的后台生成。", WarningText);
        }
    }

    private void CommitGenerationFailed(
        SessionGeneration gen,
        Exception error,
        string submittedInput,
        bool restoreInput)
    {
        var viewing = IsViewingSession(gen.SessionId);
        if (gen.IsContinuation)
        {
            var previous = gen.RequestHistory[^1].Content;
            if (viewing && gen.ReplyEntry is not null)
                gen.ReplyEntry.Complete(previous);
            if (viewing)
                SetNotice($"继续生成失败：{error.Message}", ErrorText);
            else
                SetNotice($"会话「{gen.Session.Title}」继续生成失败：{error.Message}", ErrorText);
            return;
        }

        if (viewing)
        {
            RemoveGenerationBubblesFromUi(gen);
            if (restoreInput)
            {
                if (InputBox.Text.Length == 0)
                {
                    InputBox.Text = submittedInput;
                    SetNotice($"发送失败，原输入已恢复：{error.Message}", ErrorText);
                }
                else
                {
                    SetNotice($"发送失败，当前新草稿已保留：{error.Message}", ErrorText);
                }
            }
            else
            {
                SetNotice($"发送失败：{error.Message}", ErrorText);
            }
        }
        else
        {
            StripIncompleteGenerationFromTranscript(gen.Session, gen);
            SetNotice($"会话「{gen.Session.Title}」后台生成失败：{error.Message}", ErrorText);
        }
    }

    private async Task<MemosStdioClient> EnsureMemosAsync()
    {
        if (_paths is null) throw new InvalidOperationException("项目路径尚未初始化");
        await _memosGate.WaitAsync();
        try
        {
            if (_memos is { IsStarted: true }) return _memos;
            if (_memos is not null) await _memos.DisposeAsync();
            _memos = new MemosStdioClient(
                "node.exe", _paths.McpServerScript, _paths.ProjectRoot, _paths.MemosConfigFile);
            await _memos.StartAsync();
            _ = await _memos.HealthAsync();
            return _memos;
        }
        finally
        {
            _memosGate.Release();
        }
    }

    private async Task DisposeMemosAsync(bool onlyIfDisabled = false)
    {
        await _memosGate.WaitAsync();
        try
        {
            if (onlyIfDisabled && _settings.UseMemos) return;
            if (_memos is null) return;
            await _memos.DisposeAsync();
            _memos = null;
        }
        finally
        {
            _memosGate.Release();
        }
    }

    private async void ClearButton_Click(object sender, RoutedEventArgs e)
    {
        var session = _sessions.Active;
        CancelActiveChatQueue();
        // Clearing the session that is generating must stop that job first.
        if (ActiveGeneration is { } activeGen)
        {
            try { activeGen.Cts.Cancel(); } catch { }
            for (var i = 0; i < 80 && ReferenceEquals(FindGeneration(session.Id), activeGen); i++)
                await Task.Delay(50);
        }

        if (_sessions.Find(session.Id) is null) return;
        if (FindGeneration(session.Id) is not null)
        {
            if (IsViewingSession(session.Id)) SetNotice("回复尚未停止，请稍后再清空。", WarningText);
            return;
        }
        var visible = IsViewingSession(session.Id);
        session.Capture([], [], null, visible ? InputBox.Text : null, visible ? _attachmentPaths : null);
        session.LongFormPlan = null;
        session.Title = "新会话";
        if (visible)
        {
            ApplySessionToUi(session);
            AppendSystem("已清空当前会话内容。其它会话与 MemOS/日志文件未被删除。");
            SetNotice("当前会话已清空。", MutedText);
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
        if (_generations.Count > 0)
        {
            var titles = string.Join("、", _generations.Values.Select(g => g.Session.Title));
            SetNotice($"已新建会话。后台仍在生成：{titles}。", MutedText);
        }
        InputBox.Focus(FocusState.Keyboard);
    }

    private async void DeleteSessionButton_Click(object sender, RoutedEventArgs e)
    {
        CancelActiveChatQueue();
        if (ActiveGeneration is { } activeGen)
        {
            try { activeGen.Cts.Cancel(); } catch { }
            for (var i = 0; i < 80 && FindGeneration(activeGen.SessionId) is not null; i++)
                await Task.Delay(50);
        }

        if (!_sessions.TryDeleteActive(CaptureIntoSession, out var next))
        {
            SetNotice("至少保留一个会话。", WarningText);
            return;
        }

        ApplySessionToUi(next);
        PersistSessions();
        RefreshSessionPicker();
        RefreshComposerBusyState();
        SetNotice("已删除会话。", MutedText);
    }

    private void SessionPicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_suppressSessionPicker) return;
        if (SessionPicker.SelectedItem is not ConversationSession selected) return;
        if (selected.Id == _sessions.Active.Id) return;

        // Capture current UI (including in-progress stream bubbles), then show the other thread.
        // Generation for the previous session continues in the background.
        if (!_sessions.TryActivate(selected.Id, CaptureIntoSession, out var session))
        {
            RefreshSessionPicker();
            return;
        }

        SetNotice(string.Empty, MutedText);
        ApplySessionToUi(session);
        PersistSessions();
        RefreshSessionPicker();
        RefreshComposerBusyState();
        RefreshQueuedChatNotices();
        var others = OtherRunningGenerations(session.Id).Select(g => g.Session.Title).ToList();
        if (FindGeneration(session.Id) is not null)
            SetNotice(others.Count > 0
                ? $"已回到生成中的会话：{session.Title}（另有后台：{string.Join("、", others)}）"
                : $"已回到生成中的会话：{session.Title}", WarningText);
        else if (others.Count > 0)
            SetNotice($"当前会话：{session.Title}（后台生成中：{string.Join("、", others)}）", MutedText);
    }

    private void CaptureActiveSession()
        => CaptureIntoSession(_sessions.Active);

    private void CaptureIntoSession(ConversationSession session)
    {
        // Never overwrite a background session with the currently viewed transcript/history.
        // Background sessions are updated only by CommitGeneration* using their own snapshot.
        if (_sessions.Sessions.Count > 0 && session.Id != _sessions.Active.Id)
            return;

        // Flush latest stream tokens into this job's bubble before snapshotting.
        if (FindGeneration(session.Id) is { } gen && IsViewingSession(session.Id))
            EnsureLiveGenerationBubbles(gen);

        // While a generation is in flight, do not persist its partial user/assistant pair into sessions.json
        // via Capture — CommitGenerationSuccess upserts the final pair once (prevents double replies).
        IEnumerable<(string Label, string Text)> turns;
        if (FindGeneration(session.Id) is { } liveGen)
        {
            turns = TranscriptItems
                .Where(item => SystemNoticePolicy.ShouldPersist(item.Label, item.Text))
                .Where(item =>
                    !(item.Label == "你" && string.Equals(item.Text, liveGen.VisibleUserText, StringComparison.Ordinal))
                    && !(TranscriptPresentationPolicy.IsAssistant(item.Label) && (item.IsStreaming || ReferenceEquals(item, liveGen.ReplyEntry))))
                .Select(item => (item.Label, item.Text));
            session.Capture(_history, turns, _lastFinishReason, draftInput: InputBox.Text, draftAttachmentPaths: _attachmentPaths);
        }
        else
        {
            session.Capture(
                _history,
                TranscriptItems
                    .Where(item => SystemNoticePolicy.ShouldPersist(item.Label, item.Text))
                    .Select(item => (item.Label, item.Text)),
                _lastFinishReason,
                draftInput: InputBox.Text,
                draftAttachmentPaths: _attachmentPaths);
        }

        _sessions.ApplySort();
    }

    private void RemoveGenerationBubblesFromUi(SessionGeneration gen)
    {
        if (gen.ReplyEntry is not null)
            TranscriptItems.Remove(gen.ReplyEntry);
        else
        {
            var streaming = FindStreamingReplyForGeneration(gen);
            if (streaming is not null) TranscriptItems.Remove(streaming);
        }

        if (gen.SubmittedEntry is not null)
            TranscriptItems.Remove(gen.SubmittedEntry);
        else
        {
            var lastUser = TranscriptItems.LastOrDefault(t =>
                t.Label == "你" && string.Equals(t.Text, gen.VisibleUserText, StringComparison.Ordinal));
            if (lastUser is not null) TranscriptItems.Remove(lastUser);
        }

        gen.ReplyEntry = null;
        gen.SubmittedEntry = null;
    }

    private static void StripIncompleteGenerationFromTranscript(ConversationSession session, SessionGeneration gen)
    {
        var turns = session.Transcript.ToList();
        for (var i = turns.Count - 1; i >= 0; i--)
        {
            if (turns[i].Label != "你"
                || !string.Equals(turns[i].Text, gen.VisibleUserText, StringComparison.Ordinal))
            {
                continue;
            }

            var removeCount = 1;
            if (i + 1 < turns.Count && TranscriptPresentationPolicy.IsAssistant(turns[i + 1].Label))
                removeCount = 2;
            turns.RemoveRange(i, removeCount);
        }

        session.Transcript = turns;
    }

    /// <summary>
    /// Ensure this job has user and streaming assistant bubbles on the current UI (bound to gen.*Entry).
    /// </summary>
    private void EnsureLiveGenerationBubbles(SessionGeneration gen)
    {
        if (!IsViewingSession(gen.SessionId)) return;

        if (gen.SubmittedEntry is null || !TranscriptItems.Contains(gen.SubmittedEntry))
        {
            var existingUser = TranscriptItems.LastOrDefault(t =>
                t.Label == "你" && string.Equals(t.Text, gen.VisibleUserText, StringComparison.Ordinal));
            gen.SubmittedEntry = existingUser ?? AppendTurn("你", gen.VisibleUserText, PrimaryText);
        }

        var partial = gen.Accumulated.ToString();
        if (gen.ReplyEntry is null || !TranscriptItems.Contains(gen.ReplyEntry))
        {
            var existing = FindStreamingReplyForGeneration(gen);
            if (existing is not null)
            {
                gen.ReplyEntry = existing;
                existing.UpdateStreamingText(partial);
            }
            else
            {
                gen.ReplyEntry = AppendTurn(TranscriptPresentationPolicy.AssistantLabel, partial, PrimaryText, isStreaming: true);
            }
        }
        else
        {
            gen.ReplyEntry.UpdateStreamingText(partial);
        }
    }

    /// <summary>
    /// Rebuild the visible transcript from session data; attach live generation bubbles without
    /// reinterpreting an older completed assistant row as the current stream.
    /// </summary>
    private void RebuildVisibleTranscriptFromSession(ConversationSession session, SessionGeneration? liveGen)
    {
        TranscriptItems.Clear();

        // Completed turns only — if live gen's user line was partially captured earlier, skip it here
        // and re-add from liveGen so one round never gets two user/assistant pairs.
        var turns = session.Transcript;
        for (var i = 0; i < turns.Count; i++)
        {
            var turn = turns[i];
            if (string.Equals(turn.Label, "SYSTEM", StringComparison.OrdinalIgnoreCase))
            {
                if (SystemNoticePolicy.IsModelLifecycleNotice(turn.Text)
                    || SystemNoticePolicy.IsEmptySessionPlaceholder(turn.Label, turn.Text))
                    continue;
                AppendSystem(turn.Text);
                continue;
            }

            if (liveGen is not null
                && turn.Label == "你"
                && string.Equals(turn.Text, liveGen.VisibleUserText, StringComparison.Ordinal))
            {
                // Skip this user and an immediate following assistant row captured from the live job.
                if (i + 1 < turns.Count && TranscriptPresentationPolicy.IsAssistant(turns[i + 1].Label))
                    i++;
                continue;
            }

            AppendTurn(turn.Label, turn.Text, PrimaryText);
        }

        if (liveGen is not null && IsViewingSession(liveGen.SessionId))
        {
            liveGen.SubmittedEntry = null;
            liveGen.ReplyEntry = null;
            EnsureLiveGenerationBubbles(liveGen);
        }
    }

    private void ApplySessionSortMode(SessionSortMode mode)
    {
        _sessions.SortMode = mode;
        RefreshSessionPicker();
    }

    private void PersistSessions()
    {
        if (_sessionStore is null || _sessions.Sessions.Count == 0) return;
        try
        {
            _sessionStore.Save(_sessions);
        }
        catch (Exception error)
        {
            SetNotice($"会话保存失败：{error.Message}", WarningText);
        }
    }

    private void ApplySessionToUi(ConversationSession session)
    {
        _history.Clear();
        _history.AddRange(session.History.Select(m => new ChatMessage(m.Role, m.Content)));
        _lastFinishReason = session.LastFinishReason;
        _inputHistory.Clear();
        InputBox.Text = session.DraftInput ?? string.Empty;
        if (InputBox.Text.Length > 0)
            InputBox.SelectionStart = InputBox.Text.Length;
        _attachmentPaths.Clear();
        _attachmentPaths.AddRange(session.DraftAttachmentPaths);
        RebuildChatAttachmentChips();
        SyncChatInstructionEditor(session);

        var liveGen = FindGeneration(session.Id);
        if (session.Transcript.Count == 0)
        {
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
            SessionPicker.ItemsSource = _sessions.Sessions.ToList();
            SessionPicker.DisplayMemberPath = nameof(ConversationSession.Title);
            var active = _sessions.Sessions.Count > 0 ? _sessions.Active : null;
            SessionPicker.SelectedItem = active;
            DeleteSessionButton.IsEnabled = _sessions.Sessions.Count > 1;
            var recent = _sessions.Sessions
                .Where(session => session != active && WorkspaceHistoryPolicy.HasConversationContent(session))
                .MaxBy(session => session.UpdatedAt);
            ResumeRecentChat.Tag = recent;
            RefreshRailHistory();
            RecentChatTitle.Text = recent?.Title ?? string.Empty;
            AutomationProperties.SetName(ResumeRecentChat, $"继续最近对话 {RecentChatTitle.Text}");
            ToolTipService.SetToolTip(ResumeRecentChat, recent?.Title);
            UpdateChatLandingLayout();
        }
        finally
        {
            _suppressSessionPicker = false;
        }
    }

    private void RefreshVideoSessionPicker()
    {
        _suppressVideoSessionPicker = true;
        try
        {
            VideoSessionPicker.ItemsSource = null;
            VideoSessionPicker.ItemsSource = VideoPanel.Sessions.ToList();
            VideoSessionPicker.DisplayMemberPath = nameof(VideoSession.Title);
            VideoSessionPicker.SelectedItem = VideoPanel.Sessions.FirstOrDefault(s => s.Id == VideoPanel.ActiveSession.Id);
            DeleteVideoSessionButton.IsEnabled = VideoPanel.Sessions.Count > 1;
            if (SelectedWorkspace == VideoModeItem) RefreshRailHistory();
        }
        finally
        {
            _suppressVideoSessionPicker = false;
        }
    }

    private void NewVideoSessionButton_Click(object sender, RoutedEventArgs e)
        => NewVideoSession();

    private void NewVideoSession()
    {
        VideoPanel.NewSession();
        RefreshVideoSessionPicker();
        VideoPanel.ShowWorkspaceNotice(VideoPanel.HasRunningJob
            ? "已新建视频窗口。上一窗口的任务继续在后台跑。"
            : "已新建视频窗口。");
    }

    private async void DeleteVideoSessionButton_Click(object sender, RoutedEventArgs e)
    {
        if (!await VideoPanel.DeleteActiveSessionAsync())
        {
            VideoPanel.ShowWorkspaceNotice("至少保留一个视频窗口。");
            return;
        }

        RefreshVideoSessionPicker();
        VideoPanel.ShowWorkspaceNotice("已删除视频窗口。");
    }

    private void VideoSessionPicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_suppressVideoSessionPicker) return;
        if (VideoSessionPicker.SelectedItem is not VideoSession selected) return;
        if (selected.Id == VideoPanel.ActiveSession.Id) return;
        if (!VideoPanel.TryActivateSession(selected.Id))
        {
            RefreshVideoSessionPicker();
            return;
        }

        RefreshVideoSessionPicker();
        // The session picker already names this task. Keep the status of its
        // saved result when there is no concurrent job to announce.
        if (!VideoPanel.HasRunningJob &&
            VideoPreviewHistory.ResolveSessionPreview(selected.LastOutputPath, null) is not null)
            return;
        VideoPanel.ShowWorkspaceNotice(VideoPanel.IsActiveSessionGenerating
            ? $"已回到生成中的视频窗口：{selected.Title}"
            : VideoPanel.HasRunningJob
                ? $"当前视频窗口：{selected.Title}（另一窗口仍在生成）"
                : $"当前视频窗口：{selected.Title}");
    }

    private void RefreshHanhuaSessionPicker()
    {
        _suppressHanhuaSessionPicker = true;
        try
        {
            HanhuaSessionPicker.ItemsSource = null;
            HanhuaSessionPicker.ItemsSource = HanhuaPanel.Sessions.ToList();
            HanhuaSessionPicker.DisplayMemberPath = nameof(HanhuaSession.Title);
            HanhuaSessionPicker.SelectedItem = HanhuaPanel.Sessions.FirstOrDefault(session => session.Id == HanhuaPanel.ActiveSession.Id);
            if (SelectedWorkspace == HanhuaModeItem) RefreshRailHistory();
        }
        finally
        {
            _suppressHanhuaSessionPicker = false;
        }
    }

    private void NewHanhuaSessionButton_Click(object sender, RoutedEventArgs e)
        => NewHanhuaSession();

    private void NewHanhuaSession()
    {
        HanhuaPanel.NewSession();
        RefreshHanhuaSessionPicker();
        HanhuaPanel.ShowWorkspaceNotice(HanhuaPanel.IsBusy
            ? "已新建汉化任务。上一本继续跑，这本会排队。"
            : "已新建汉化任务。");
    }

    private void DeleteHanhuaSessionButton_Click(object sender, RoutedEventArgs e)
    {
        if (!HanhuaPanel.DeleteActiveSession(out var blocked))
        {
            HanhuaPanel.ShowWorkspaceNotice(blocked ?? "至少保留一个汉化任务。");
            return;
        }
        RefreshHanhuaSessionPicker();
        HanhuaPanel.ShowWorkspaceNotice("已删除汉化任务。");
    }

    private void HanhuaSessionPicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_suppressHanhuaSessionPicker) return;
        if (HanhuaSessionPicker.SelectedItem is not HanhuaSession selected) return;
        if (selected.Id == HanhuaPanel.ActiveSession.Id) return;
        if (!HanhuaPanel.TryActivateSession(selected.Id))
        {
            RefreshHanhuaSessionPicker();
            return;
        }
        RefreshHanhuaSessionPicker();
        HanhuaPanel.ShowWorkspaceNotice(HanhuaPanel.IsBusy
            ? $"当前汉化任务：{selected.Title}（另一本仍在运行或排队）"
            : $"当前汉化任务：{selected.Title}");
    }

    private async void ExportButton_Click(object sender, RoutedEventArgs e)
    {
        if (IsActiveSessionGenerating())
        {
            SetNotice("当前会话仍在生成，请停止或等完成后再导出。", WarningText);
            return;
        }

        var turns = ConversationExport.FromTranscript(
            TranscriptItems.Select(item => (item.Label, item.Text)));
        if (turns.Count == 0)
        {
            SetNotice("当前窗口没有可导出的对话内容。", WarningText);
            return;
        }

        try
        {
            var markdown = ConversationExport.ToMarkdown(turns);
            var picker = new FileSavePicker
            {
                SuggestedStartLocation = PickerLocationId.DocumentsLibrary,
                SuggestedFileName = ConversationExport.SuggestFileName(DateTimeOffset.Now),
            };
            picker.FileTypeChoices.Add("Markdown", [".md"]);
            WinRT.Interop.InitializeWithWindow.Initialize(picker, App.WindowHandle);
            var file = await picker.PickSaveFileAsync();
            if (file is null)
            {
                SetNotice("已取消导出。", MutedText);
                return;
            }

            await FileIO.WriteTextAsync(file, markdown);
            // Reveal the file in Explorer so the user can open it or its folder.
            try
            {
                Process.Start(new ProcessStartInfo
                {
                    FileName = "explorer.exe",
                    Arguments = $"/select,\"{file.Path}\"",
                    UseShellExecute = true,
                });
            }
            catch
            {
                // Non-fatal: export already succeeded.
            }

            SetNotice($"已导出并在资源管理器中定位：{file.Path}", MutedText);
        }
        catch (Exception error)
        {
            SetNotice($"导出失败：{error.Message}", ErrorText);
        }
    }

    private async void SettingsPanel_OpenLogsRequested(object? sender, EventArgs e)
    {
        if (_paths is null) return;
        try
        {
            var directory = Directory.CreateDirectory(_paths.LogsRoot);
            var folder = await StorageFolder.GetFolderFromPathAsync(directory.FullName);
            if (!await Launcher.LaunchFolderAsync(folder))
                throw new InvalidOperationException("Windows 未能打开此文件夹。");
            SettingsPanel.ShowMemoryAndLogFeedback("已打开日志目录。");
        }
        catch (Exception error)
        {
            var message = $"无法打开日志目录：{error.Message}";
            SetNotice(message, WarningText);
            SettingsPanel.ShowMemoryAndLogFeedback(message);
        }
    }

    private async void SettingsPanel_MemoryAndLogSettingsChanged(object? sender, MemoryAndLogSettingsChangedEventArgs e)
    {
        if (_settingsStore is null) return;
        var previous = _settings;
        var candidate = previous with { UseMemos = e.UseMemos, SaveChatLogs = e.SaveChatLogs };
        try
        {
            _settingsStore.Save(candidate);
        }
        catch (Exception error)
        {
            var message = $"设置保存失败：{error.Message}";
            SettingsPanel.RestoreMemoryAndLogSettings(previous.UseMemos, previous.SaveChatLogs, message);
            SetNotice(message, ErrorText);
            return;
        }

        _settings = candidate;
        if (_chatLog is not null) _chatLog.Enabled = e.SaveChatLogs;
        if (previous.UseMemos && !e.UseMemos)
        {
            try
            {
                await _memoryQueue.DrainAsync();
                await DisposeMemosAsync(onlyIfDisabled: true);
            }
            catch (Exception error)
            {
                var message = $"记忆清理失败：{error.Message}";
                SettingsPanel.ShowMemoryAndLogFeedback(message);
                SetNotice(message, WarningText);
            }
        }
    }

    private void EditUserMessageButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: TranscriptEntry entry }) return;
        if (!entry.CanEdit) return;
        if (IsActiveSessionGenerating())
        {
            SetNotice("当前会话仍在生成中，请先停止或等完成后再改提问。", WarningText);
            return;
        }

        foreach (var item in TranscriptItems)
        {
            if (!ReferenceEquals(item, entry))
                item.CancelEdit();
        }
        entry.BeginEdit();
        ScrollTranscriptToQuestion(entry);
    }

    private void CancelEditUserMessageButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: TranscriptEntry entry })
            entry.CancelEdit();
    }

    private async void RegenerateUserMessageButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: TranscriptEntry entry }) return;
        if (IsActiveSessionGenerating())
        {
            SetNotice("当前会话仍在生成中，请先停止或等完成后再重新生成。", WarningText);
            return;
        }

        var occurrenceFromEnd = 0;
        var start = TranscriptItems.IndexOf(entry);
        if (start < 0)
        {
            SetNotice("找不到要编辑的提问。", WarningText);
            return;
        }
        for (var i = start + 1; i < TranscriptItems.Count; i++)
        {
            if (TranscriptItems[i].Label == "你"
                && string.Equals(TranscriptItems[i].Text, entry.Text, StringComparison.Ordinal))
            {
                occurrenceFromEnd++;
            }
        }

        var owner = _sessions.Active;
        if (!ConversationEdit.TryPrepareRegenerate(
                _history,
                owner.Transcript,
                entry.Text,
                occurrenceFromEnd,
                entry.EditText,
                out var prepared,
                out var error)
            || prepared is null)
        {
            SetNotice(error ?? "这条提问无法重新生成。", WarningText);
            return;
        }

        CancelActiveChatQueue();
        owner.History = prepared.History.ToList();
        owner.Transcript = prepared.Transcript.ToList();
        owner.LongFormPlan = null;
        owner.LastFinishReason = null;
        owner.UpdatedAt = DateTimeOffset.Now;
        _history.Clear();
        _history.AddRange(prepared.History.Select(m => new ChatMessage(m.Role, m.Content)));
        _lastFinishReason = null;
        RebuildVisibleTranscriptFromSession(owner, liveGen: null);
        PersistSessions();
        UpdateContinueButtonState();
        await SendAsync(
            forcedUserMessage: prepared.ModelUserText,
            displayUserLabel: prepared.VisibleUserText,
            skipAttachments: true);
    }

    private async void CopyMessageButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: string markdown }) return;
        var text = MarkdownPresentation.ToPlainText(markdown);
        if (text.Length == 0) return;

        try
        {
            var copied = await ClipboardWritePolicy.TryWriteAsync(() =>
            {
                var package = new DataPackage();
                package.SetText(text);
                Clipboard.SetContent(package);
                Clipboard.Flush();
            });
            SetNotice(copied ? "已复制整条消息。" : "剪贴板正被占用，请再试一次。", copied ? MutedText : WarningText);
        }
        catch (Exception error)
        {
            SetNotice($"复制失败：{error.Message}", WarningText);
        }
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

    private TranscriptEntry AppendTurn(string speaker, string text, SolidColorBrush speakerColor, bool isStreaming = false)
    {
        // Role labels are display text, not enum keys; new assistant rows use the generic AI label.
        return AppendFormatted(speaker, text, speakerColor, 13, isStreaming);
    }

    private TranscriptEntry AppendFormatted(string label, string text, SolidColorBrush labelColor, double labelSize, bool isStreaming = false)
    {
        var entry = new TranscriptEntry(
            label,
            text,
            labelColor,
            labelSize,
            TranscriptPresentationPolicy.CanCopy(label),
            isStreaming);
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
        DispatcherQueue.TryEnqueue(() =>
        {
            TranscriptList.UpdateLayout();
            TranscriptList.ScrollIntoView(questionEntry, ScrollIntoViewAlignment.Leading);
        });
    }

    private void RestoreQuestionAnchorAfterRebuild(ConversationSession session, string submittedQuestion)
    {
        var turnIndex = TranscriptPresentationPolicy.FindLatestQuestionIndex(session.Transcript, submittedQuestion);
        if (turnIndex < 0) return;
        var question = TranscriptItems.LastOrDefault(entry =>
            string.Equals(entry.Label, "你", StringComparison.Ordinal)
            && string.Equals(entry.Text, session.Transcript[turnIndex].Text, StringComparison.Ordinal));
        if (question is not null) ScrollTranscriptToQuestion(question);
    }

    private ChatAttachmentPolicy CurrentAttachmentPolicy()
        => (_settings.ChatAttachments ?? ChatAttachmentPolicy.SafeDefaults).Normalized();

    private async void AttachChatFileButton_Click(object sender, RoutedEventArgs e)
    {
        var policy = CurrentAttachmentPolicy();
        var extensions = policy.AllowedExtensions();
        if (extensions.Count == 0)
        {
            SetNotice("设置里至少打开一种聊天附件类型。", WarningText);
            return;
        }

        var remaining = policy.MaxFiles - _attachmentPaths.Count;
        if (remaining <= 0)
        {
            SetNotice($"附件最多 {policy.MaxFiles} 个。", WarningText);
            return;
        }

        try
        {
            var picker = new FileOpenPicker
            {
                SuggestedStartLocation = PickerLocationId.DocumentsLibrary,
                ViewMode = PickerViewMode.List,
            };
            foreach (var extension in extensions)
                picker.FileTypeFilter.Add(extension);
            if (App.WindowHandle != 0)
                WinRT.Interop.InitializeWithWindow.Initialize(picker, App.WindowHandle);
            var files = await picker.PickMultipleFilesAsync();
            if (files is null || files.Count == 0) return;
            var incoming = files.Select(file => file.Path).Take(remaining);
            var merged = VideoMediaInputs.MergeReferencePaths(_attachmentPaths, incoming, policy.MaxFiles);
            _attachmentPaths.Clear();
            _attachmentPaths.AddRange(merged);
            RebuildChatAttachmentChips();
            CaptureIntoSession(_sessions.Active);
            PersistSessions();
        }
        catch (Exception error)
        {
            SetNotice($"选择附件失败：{error.Message}", ErrorText);
        }
    }

    private void RebuildChatAttachmentChips()
    {
        if (ChatAttachmentsHost is null) return;
        ChatAttachmentsHost.Items.Clear();
        var loaded = LoadAttachments();
        var byPath = loaded.Attachments.ToDictionary(item => item.Path, StringComparer.OrdinalIgnoreCase);
        var budget = AttachmentBudget(loaded.Attachments);
        foreach (var path in _attachmentPaths.ToArray())
        {
            var current = path;
            var name = Path.GetFileName(current);
            var clear = new Button
            {
                Content = "清除",
                Style = (Style)Application.Current.Resources["ToolbarButtonStyle"],
            };
            clear.Click += (_, _) =>
            {
                _attachmentPaths.Remove(current);
                RebuildChatAttachmentChips();
                CaptureIntoSession(_sessions.Active);
                PersistSessions();
            };
            var row = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 6 };
            row.Children.Add(new TextBlock
            {
                Text = string.IsNullOrWhiteSpace(name) ? "未命名" : name,
                Style = (Style)Application.Current.Resources["ComposerMetaTextStyle"],
                VerticalAlignment = VerticalAlignment.Center,
                MaxWidth = 140,
                TextTrimming = TextTrimming.CharacterEllipsis,
            });
            if (byPath.TryGetValue(current, out var attachment) && attachment.HasTextForModel)
            {
                var suffix = attachment.Truncated ? "已按文件上限截断" : $"{attachment.TextContent!.Length:N0} 字";
                row.Children.Add(new TextBlock { Text = suffix, Style = (Style)Application.Current.Resources["ComposerMetaTextStyle"], VerticalAlignment = VerticalAlignment.Center });
            }
            row.Children.Add(clear);
            ChatAttachmentsHost.Items.Add(row);
        }

        ChatAttachmentsHost.Visibility = _attachmentPaths.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
        if (budget.OmittedCharacters > 0)
            ToolTipService.SetToolTip(ChatAttachmentsHost, $"估算：本次发送最多读入 {budget.IncludedCharacters:N0} 字，另有 {budget.OmittedCharacters:N0} 字会因当前上下文空间省略。发送前会按模型实际 tokenizer 复核。");
        else ToolTipService.SetToolTip(ChatAttachmentsHost, $"估算：本次发送将读入 {budget.IncludedCharacters:N0} 字。发送前会按模型实际 tokenizer 复核。");
        UpdateChatComposerLayout();
    }

    private ChatAttachmentBudget AttachmentBudget(IReadOnlyList<ChatAttachment> attachments)
    {
        var context = _modelManager?.EffectiveContextSize > 0 ? _modelManager.EffectiveContextSize : _settings.ContextSize;
        var output = Math.Min(_settings.MaxOutputTokens, Math.Max(256, context / 3));
        var tokens = ContextBudget.InputTokenBudget(new ContextWindowPolicy(context, output, _settings.MaxHistoryRounds));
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
        if (_attachmentPaths.Count > 0) RebuildChatAttachmentChips();
    }

    private void ChatInputInfoFlyout_Opening(object sender, object e)
        => ChatComposerMetaText.Text = $"上下文 {_settings.ContextSize}　　输出上限 {_settings.MaxOutputTokens}";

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

    private void OpenChatInstructionFromMore_Click(object sender, RoutedEventArgs e)
        => ChatInstructionFlyout.ShowAt(ChatComposerMoreButton);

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
            SetNotice($"已保存指令预设「{name}」。", MutedText);
        }
        catch (Exception error) { SetNotice($"指令预设未保存：{error.Message}", WarningText); }
    }

    private void DeleteChatInstructionPresetButton_Click(object sender, RoutedEventArgs e)
    {
        if (ChatInstructionPresetPicker.SelectedItem is not ChatInstructionPreset preset) return;
        try
        {
            _instructionPresetStore?.Remove(preset.Id);
            _instructionPresets = _instructionPresetStore?.Load(out _) ?? [];
            ChatInstructionPresetPicker.ItemsSource = _instructionPresets;
            ChatInstructionPresetPicker.SelectedItem = null;
        }
        catch (Exception error) { SetNotice($"指令预设未删除：{error.Message}", WarningText); }
    }

    private void RefreshComposerBusyState()
    {
        // Stop mode only when the *currently viewed* session owns an in-flight generation.
        var busyHere = IsActiveSessionGenerating();
        var queuedHere = _chatQueue.Position(_sessions.Active.Id) is not null;
        _busy = busyHere;
        var composerState = ChatInteractionPolicy.ComposerState(busyHere || queuedHere);
        SendButton.IsEnabled = composerState.ActionEnabled;
        InputBox.IsEnabled = true;
        InputBox.IsReadOnly = false;
        if (busyHere || queuedHere)
        {
            SendButton.Content = ChatInteractionPolicy.ActionLabel(busy: true);
            SendButton.ContentTemplate = null;
            SendButton.Style = (Style)Application.Current.Resources["SecondaryButtonStyle"];
            AutomationProperties.SetName(SendButton, queuedHere ? "取消排队" : "停止生成");
            SendButton.IsEnabled = true;
        }
        else
        {
            SendButton.Content = ChatInteractionPolicy.ActionLabel(busy: false);
            SendButton.ContentTemplate = (DataTemplate)Resources["SendLabelTemplate"];
            SendButton.Style = (Style)Application.Current.Resources["PrimaryButtonStyle"];
            AutomationProperties.SetName(SendButton, "发送消息");
        }

        MoreButton.IsEnabled = true;
        SessionPicker.IsEnabled = true;
        NewSessionButton.IsEnabled = true;
        DeleteSessionButton.IsEnabled = _sessions.Sessions.Count > 1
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
        var canSegment = _settings.SegmentedLongForm
            && LongFormPlanner.CanContinueNextSegment(plan, _history);
        // Drop stale segment plans when the feature is off so the button does not linger.
        if (!_settings.SegmentedLongForm && plan is not null)
            _sessions.Active.LongFormPlan = null;
        var canPrefill = ConversationExport.CanContinue(_history, _lastFinishReason);
        var canContinue = canSegment || canPrefill;
        ContinueButton.IsEnabled = canContinue;
        ContinueButton.Visibility = canContinue ? Visibility.Visible : Visibility.Collapsed;
        if (canSegment)
        {
            ContinueButton.Content = LongFormPlanner.NextSegmentButtonLabel;
            ToolTipService.SetToolTip(ContinueButton, LongFormPlanner.NextSegmentTooltip(plan!));
            AutomationProperties.SetName(ContinueButton, "续写下一段");
        }
        else
        {
            ContinueButton.Content = LongFormPlanner.PrefillContinueButtonLabel;
            ToolTipService.SetToolTip(ContinueButton, LongFormPlanner.PrefillContinueTooltip);
            AutomationProperties.SetName(ContinueButton, "继续生成");
        }
    }

    private string FormatLiveGenerationProgress(SessionGeneration gen, int outputChars)
    {
        var elapsed = gen.StartedTimestamp == 0
            ? 0
            : (int)Stopwatch.GetElapsedTime(gen.StartedTimestamp).TotalSeconds;
        var maxTok = gen.AppliedMaxOutputTokens > 0
            ? gen.AppliedMaxOutputTokens
            : gen.RequestedMaxOutputTokens;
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

    private void UpdateMemosStatus()
    {
        if (!_settings.UseMemos || _memoryQueue.LastError is null) return;
        SetNotice($"MemOS 写入失败：{_memoryQueue.LastError.Message}", WarningText);
    }

    private MarkdownChatLog NewLog()
    {
        if (_paths is null) throw new InvalidOperationException("项目路径尚未初始化");
        var active = _sessions.EnsureBootstrap();
        var stamp = active.MemosSessionId.StartsWith("qwen-local-chat-", StringComparison.Ordinal)
            ? active.MemosSessionId["qwen-local-chat-".Length..]
            : active.Id;
        return new MarkdownChatLog(_paths.LogsRoot, stamp)
        {
            Enabled = _settings.SaveChatLogs,
        };
    }

    private void SetNotice(string text, SolidColorBrush brush)
    {
        NoticeText.Text = text;
        NoticeText.Visibility = string.IsNullOrWhiteSpace(text) ? Visibility.Collapsed : Visibility.Visible;
        NoticeText.Foreground = brush;
    }

    private static void SetStatus(TextBlock target, string text, SolidColorBrush brush)
    {
        target.Text = text;
        target.Foreground = brush;
    }
}
