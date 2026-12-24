using System.Diagnostics;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Input;
using QwenLocalChat.Core;
using Windows.ApplicationModel.DataTransfer;
using Windows.Media.Core;
using Windows.Storage;
using Windows.Storage.FileProperties;
using Windows.Storage.Pickers;
using Windows.Storage.Streams;
using Windows.System;
using Windows.UI.Core;
using WinRT.Interop;
using ModernPickerLocationId = Microsoft.Windows.Storage.Pickers.PickerLocationId;
using ModernPickerViewMode = Microsoft.Windows.Storage.Pickers.PickerViewMode;

namespace QwenLocalChat_WinUI;

internal enum ModelLifecycleState
{
    NotStarted,
    Starting,
    Ready,
    Reused,
    Failed,
    Released,
}

internal sealed record ModelLifecycleUpdate(ModelLifecycleState State, string? Detail = null);

public sealed partial class VideoGenerationPanel : UserControl
{
    private const string DefaultAppliedTemplateTitle = "__local_ai_default_applied_template__";
    private const string CompletedStatus = "__local_ai_video_completed__";
    private const string CompletedWithoutOutputStatus = "__local_ai_video_completed_without_output__";
    private const string CancelledStatus = "__local_ai_video_cancelled__";
    private const string QueueCancelledStatus = "__local_ai_video_queue_cancelled__";
    private const string FailedStatus = "__local_ai_video_failed__";
    private Func<CancellationToken, Task>? _prepareForVideoAsync;
    private Func<VideoGenerationSettings>? _settingsProvider;
    private Func<VideoPromptTemplatePhrases>? _templatePhrasesProvider;
    private Func<VideoModelProfile>? _profileProvider;
    private string? _projectRoot;
    private CancellationTokenSource? _jobCts;
    private ComfyUiServiceManager? _serviceManager;
    private ComfyUiWorkflowVideoClient? _client;
    private string? _activeProfileId;
    private VideoJob? _job;
    private readonly Stopwatch _elapsed = new();
    private Microsoft.UI.Dispatching.DispatcherQueueTimer? _elapsedTicker;
    private VideoProgressObservation? _lastProgressObservation;
    private double _mediaWidth;
    private double _mediaHeight;
    private string? _previewOutputPath;
    private long _previewLoadVersion;
    private readonly InputHistoryNavigator _promptHistory = new();
    private string? _fullError;
    private bool _populatingJobParameters;
    private VideoGenerationCheckpointStore? _checkpointStore;
    private VideoJobRuntimeStore? _runtimeStore;
    private VideoQueuedJob? _runningRequest;
    private VideoRuntimeRunningJob? _pendingRestore;
    private bool _restoreQueued;
    private bool _submitting;
    private bool _cancelOnReceipt;
    private bool _stopOnDetach;
    private TimeSpan _elapsedOffset;
    private bool _detaching;
    private bool _applyingSession;
    private DateTimeOffset? _runningStartedAtUtc;
    private Microsoft.UI.Dispatching.DispatcherQueueTimer? _draftPersistTimer;
    private string? _appliedTemplate;
    private string? _appliedTemplateTitle;
    private string? _assembledOverride;
    private bool _suppressSlotOverrideClear;
    private VideoGenerationSettings? _lastSettings;
    private bool _resumeRequested;
    private VideoConditioningMode _conditioningMode = VideoConditioningMode.Text;
    internal VideoConditioningMode CurrentConditioningMode => _conditioningMode;
    private string? _firstFramePath;
    private string? _lastFramePath;
    private string? _referenceImagePath;
    private readonly List<string> _referenceImagePaths = [];
    private readonly List<string> _referenceVideoPaths = [];
    private readonly List<string> _referenceAudioPaths = [];
    private readonly List<(string Kind, string? Path, Button Button)> _referenceMediaControls = [];
    private bool _suppressModeUi;
    private readonly VideoSessionWorkspace _sessions = new();
    private readonly VideoJobQueue _queue = new();
    private VideoSessionStore? _sessionStore;
    private string? _runningSessionId;
    private bool _drainQueue = true;
    private VideoGenerationPresetStore? _generationPresetStore;
    private List<VideoGenerationPreset> _generationPresets = [];
    private string _idleStatus = UiLanguage.Pick("就绪", "Ready");

    public bool IsGenerating { get; private set; }
    public bool HasRunningJob => _runningSessionId is not null;
    public bool HasPendingWork => HasRunningJob || _pendingRestore != null || _queue.Count > 0;
    public bool IsActiveSessionGenerating =>
        _sessions.Sessions.Count > 0
        && _runningSessionId is not null
        && _runningSessionId == _sessions.Active.Id;
    public bool IsActiveSessionQueued =>
        _sessions.Sessions.Count > 0
        && _queue.Position(_sessions.Active.Id) is not null;
    public IReadOnlyList<VideoSession> Sessions => _sessions.Sessions;
    public VideoSession ActiveSession => _sessions.Sessions.Count == 0 ? _sessions.EnsureBootstrap() : _sessions.Active;
    public event EventHandler? SessionsChanged;
    public bool OwnsModel => _serviceManager?.OwnsModel == true;
    public bool HasInitializedRuntime => _serviceManager is not null || _client is not null;
    public bool HasInterruptedWork { get; private set; }
    public string? InterruptedWorkSummary { get; private set; }
    private TimeSpan DisplayElapsed => _elapsedOffset + _elapsed.Elapsed;

    public VideoGenerationPanel()
    {
        InitializeComponent();
        InitializeEditorialVideoLayout();
        // Direct validation, version, workflow and task messages all use this
        // text. Re-evaluate its parent as soon as the message changes.
        VideoJobStatus.RegisterPropertyChangedCallback(TextBlock.TextProperty, (_, _) =>
        {
            _waitingForPrompt = false;
            VideoJobStatus.Visibility = string.IsNullOrWhiteSpace(VideoJobStatus.Text)
                ? Visibility.Collapsed : Visibility.Visible;
            UpdateVideoWorkspaceChrome();
        });
        ConfigureWorkflowLabels();
        VideoConditioningModeBox.SizeChanged += (_, _) => FitMediaModeLabels();
        VideoConditioningModeBox.DropDownOpened += (_, _) => FitMediaModeLabels();
        VideoConditioningModeBox.DropDownClosed += (_, _) => FitMediaModeLabels();
        VideoComposerSurface.SizeChanged += (_, e) =>
        {
            ArrangeVideoComposerActions();
            UpdateLandingTail();
            if (WorkspaceLayoutMetrics.NeedsShortComposerLabels(e.PreviousSize.Width)
                != WorkspaceLayoutMetrics.NeedsShortComposerLabels(e.NewSize.Width))
                ShowShotPreview();
        };
        VideoActionRow.SizeChanged += (_, _) => ArrangeVideoComposerActions();
        StartVideoButton.SizeChanged += (_, _) => ArrangeVideoComposerActions();
        VideoInputResizeBar.ResizeBy += VideoInputResizeBar_ResizeBy;
        VideoInputResizeBar.RestoreAutomatic += VideoInputResizeBar_RestoreAutomatic;
        Loaded += (_, _) =>
        {
            ApplyVideoStudioLayout();
            UpdatePromptLayout();
            UpdateLandingTail();
            RefreshShotPreview();
        };
        SizeChanged += (_, _) =>
        {
            ArrangeVideoJobParameters();
            UpdatePromptLayout();
            ApplyVideoInputRatio();
        };
        VideoPromptInput.TextChanged += VideoPromptInput_TextChanged;
        VideoPromptInput.SizeChanged += (_, _) => FitPromptPlaceholder();
        VideoPromptInput.SelectionChanged += VideoPromptInput_SelectionChanged;
        Loaded += (_, _) =>
        {
            VideoJobExtremeRealismLoraStrengthBox.NumberFormatter = NumberBoxEditDisplay.DecimalFormat(0.01, fractionDigits: 0);
        };
        Loaded += (_, _) => RefreshGeneratingUi();
        Unloaded += (_, _) => VideoJobActivityRing.IsActive = false;
    }

    public void Configure(
        Func<CancellationToken, Task> prepareForVideoAsync,
        Func<VideoGenerationSettings> settingsProvider,
        Func<VideoModelProfile> profileProvider,
        string projectRoot,
        Func<VideoPromptTemplatePhrases>? templatePhrasesProvider = null)
    {
        _prepareForVideoAsync = prepareForVideoAsync;
        _settingsProvider = settingsProvider;
        _templatePhrasesProvider = templatePhrasesProvider;
        _profileProvider = profileProvider;
        _projectRoot = projectRoot;
        try
        {
            var localChatRoot = AppPaths.Discover().LocalChatRoot;
            _checkpointStore = new VideoGenerationCheckpointStore(VideoGenerationCheckpointStore.DefaultPath(localChatRoot));
            _runtimeStore = new VideoJobRuntimeStore(VideoJobRuntimeStore.DefaultPath(localChatRoot));
            _generationPresetStore = new VideoGenerationPresetStore(Path.Combine(localChatRoot, "data"));
            InitializeWorkflows(Path.Combine(localChatRoot, "data"));
        }
        catch
        {
            _checkpointStore = new VideoGenerationCheckpointStore(
                Path.Combine(projectRoot, "local-chat", "data", "video-generation-checkpoint.json"));
            _runtimeStore = new VideoJobRuntimeStore(
                Path.Combine(projectRoot, "local-chat", "data", "video-job-runtime.json"));
            _generationPresetStore = new VideoGenerationPresetStore(Path.Combine(projectRoot, "local-chat", "data"));
            InitializeWorkflows(Path.Combine(projectRoot, "local-chat", "data"));
        }
        _generationPresets = _generationPresetStore.Load().ToList();
        PopulateGenerationPresets();
        RefreshPresetSummary();
        RefreshMediaModeUi();
        LoadSessions();
        LoadRuntimeIntoMemory();
        RefreshResumeUi();
        UpdateOpenOutputButtonState();
    }

    public void NewSession()
    {
        _watchRequestedFor = null;
        _sessions.CreateAndActivate(CaptureIntoSession);
        _studioEntrySessions.Remove(_sessions.Active.Id);
        // A new workspace starts with its canvas clear.  Do not carry the previous
        // session's inspector over it; users can deliberately open it again.
        SetJobParametersExpanded(false, focus: false);
        _ = ApplySessionToUiAsync(_sessions.Active);
        VideoPromptInput.Focus(FocusState.Programmatic);
        PersistSessions();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
    }

    private string? _modelError;

    internal void ClearModelError()
    {
        if (_modelError is not { } error) return;
        _modelError = null;
        if (VideoJobStatus.Text == error && !IsActiveSessionGenerating && !IsActiveSessionQueued && string.IsNullOrWhiteSpace(_fullError))
        {
            VideoJobStatus.Text = _idleStatus;
            VideoJobStatus.Visibility = string.IsNullOrWhiteSpace(_idleStatus) ? Visibility.Collapsed : Visibility.Visible;
            UpdateVideoWorkspaceChrome();
        }
    }

    /// <summary>
    /// Shows a session-management or lifecycle notice on the video page without
    /// displacing its queued, active generation or terminal error status.
    /// </summary>
    public void ShowWorkspaceNotice(string message) => ShowWorkspaceNotice(message, modelError: false);

    internal void ShowWorkspaceNotice(string message, bool modelError)
    {
        if (string.IsNullOrWhiteSpace(message)
            || IsActiveSessionGenerating
            || IsActiveSessionQueued
            || !string.IsNullOrWhiteSpace(_fullError))
            return;

        if (modelError) _modelError = message;
        VideoJobStatus.Text = message;
        VideoJobStatus.Visibility = Visibility.Visible;
        UpdateVideoWorkspaceChrome();
    }

    /// <summary>Updates empty-state copy while preserving queued, active and error status.</summary>
    public void SetIdleStatusText(string? text)
    {
        var previous = _idleStatus;
        _idleStatus = NormalizeIdleStatus(text);
        if (!IsActiveSessionGenerating && !IsActiveSessionQueued && string.IsNullOrWhiteSpace(_fullError)
            && (string.IsNullOrWhiteSpace(VideoJobStatus.Text)
                || string.Equals(VideoJobStatus.Text, previous, StringComparison.Ordinal)
                || string.Equals(VideoJobStatus.Text, UiLanguage.Pick("等待开始", "Waiting to start"), StringComparison.Ordinal)))
        {
            VideoJobStatus.Text = _idleStatus;
            VideoJobStatus.Visibility = string.IsNullOrWhiteSpace(_idleStatus) ? Visibility.Collapsed : Visibility.Visible;
        }
        UpdateVideoWorkspaceChrome();
    }

    public async Task<bool> DeleteActiveSessionAsync()
    {
        var sessionId = _sessions.Active.Id;
        DropSessionFromQueue(sessionId);
        if (string.Equals(_runningSessionId, sessionId, StringComparison.Ordinal)
            && !await CancelJobForSessionAsync(sessionId))
            return false;
        if (!IsViewingSession(sessionId)) return false;
        if (!_sessions.TryDeleteActive(CaptureIntoSession, out var next))
            return false;
        _studioEntrySessions.Remove(sessionId);
        await ApplySessionToUiAsync(next);
        PersistSessions();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
        return true;
    }

    public bool TryActivateSession(string id)
    {
        if (!_sessions.TryActivate(id, CaptureIntoSession, out var session))
            return false;
        _watchRequestedFor = !string.IsNullOrWhiteSpace(session.LastOutputPath) && !IsRunning(id) && !IsQueued(id)
            ? id : null;
        SetJobParametersExpanded(false, focus: false);
        _ = ApplySessionToUiAsync(session);
        PersistSessions();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
        return true;
    }

    public async Task ClearActiveSessionAsync()
    {
        var sessionId = _sessions.Active.Id;
        DropSessionFromQueue(sessionId);
        if (string.Equals(_runningSessionId, sessionId, StringComparison.Ordinal)
            && !await CancelJobForSessionAsync(sessionId))
        {
            if (IsViewingSession(sessionId))
                VideoJobStatus.Text = UiLanguage.Pick("正在取消视频任务，完成后可再次清空。", "Cancelling the video task. You can clear it again when complete.");
            return;
        }

        var session = _sessions.Find(sessionId);
        if (session is null) return;
        session.ClearWindow();
        if (IsViewingSession(sessionId))
        {
            await ApplySessionToUiAsync(session);
            _briefVideoFeedback.Update(VideoJobStatus,
                UiLanguage.Pick("当前窗口已清空。成片文件仍在输出目录。", "The current workspace is cleared. Output files remain in the output folder."), _idleStatus);
        }
        PersistSessions();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
    }

    private void LoadSessions()
    {
        try
        {
            _sessionStore = new VideoSessionStore(AppPaths.Discover().VideoSessionsFile);
        }
        catch
        {
            var root = _projectRoot ?? AppContext.BaseDirectory;
            _sessionStore = new VideoSessionStore(Path.Combine(root, "local-chat", "data", "video-sessions.json"));
        }

        _sessionStore.LoadInto(_sessions);
        // Earlier builds persisted transient UI feedback in the task field. Retire
        // only those exact literals, independent of the current interface language.
        // Do this before rendering or capturing a session so neither the status row
        // nor a subsequent normal save can bring an old notification back.
        foreach (var session in _sessions.Sessions)
        {
            if (session.LastStatus is "已新建视频窗口。" or "New video window created."
                or "已新建视频窗口。上一窗口的任务继续在后台跑。"
                or "New video window created. The previous window's task continues in the background."
                or "已删除视频窗口。" or "Video window deleted."
                or "当前窗口已清空。成片文件仍在输出目录。"
                or "The current workspace is cleared. Output files remain in the output folder."
                or "等待开始" or "Waiting to start")
            {
                session.LastStatus = string.IsNullOrWhiteSpace(session.LastError) ? null : FailedStatus;
            }
        }
        _filmHistory = new(Path.Combine(Path.GetDirectoryName(_sessionStore.Path)!, "video-runs.json"));
        _watchRequestedFor = !string.IsNullOrWhiteSpace(_sessions.Active.LastOutputPath)
            ? _sessions.Active.Id : null;
        ApplySessionToUi(_sessions.Active);
    }

    private void LoadRuntimeIntoMemory()
    {
        var snapshot = _runtimeStore?.Load() ?? VideoJobRuntimeSnapshot.Empty;
        _queue.ReplaceAll(snapshot.Queue);
        _pendingRestore = snapshot.Running;
        _restoreQueued = snapshot.HasWork;
        HasInterruptedWork = snapshot.HasWork;
        InterruptedWorkSummary = DescribeInterruptedWork(snapshot);
        if (snapshot.Queue.Count > 0)
            ApplyQueueStatuses(persistRuntime: false);
    }

    private static string? DescribeInterruptedWork(VideoJobRuntimeSnapshot snapshot)
    {
        if (!snapshot.HasWork) return null;
        if (snapshot.Running is not null && snapshot.QueuedCount > 0)
            return UiLanguage.IsEnglish
                ? $"Restoring an unfinished video task, with {snapshot.QueuedCount} more queued."
                : $"正在恢复未完成的视频任务，另外还有 {snapshot.QueuedCount} 个已排队。";
        if (snapshot.Running is not null)
            return UiLanguage.Pick("正在恢复未完成的视频任务。", "Restoring an unfinished video task.");
        return snapshot.QueuedCount == 1
            ? UiLanguage.Pick("正在恢复 1 个已排队的视频任务。", "Restoring 1 queued video task.")
            : UiLanguage.IsEnglish ? $"Restoring {snapshot.QueuedCount} queued video tasks." : $"正在恢复 {snapshot.QueuedCount} 个已排队的视频任务。";
    }

    private void PersistRuntime(bool clearPromptId = false)
    {
        if (_runtimeStore is null) return;
        try
        {
            VideoRuntimeRunningJob? running = _pendingRestore;
            if (_runningRequest is not null)
            {
                var elapsed = DisplayElapsed.TotalSeconds;
                running = new VideoRuntimeRunningJob(
                    _runningRequest,
                    clearPromptId || _stopOnDetach ? null : _job?.PromptId,
                    CurrentProfileOrNull()?.Id,
                    _runningStartedAtUtc ?? DateTimeOffset.UtcNow,
                    elapsed, _submitting && !_stopOnDetach);
            }
            _runtimeStore.Save(new VideoJobRuntimeSnapshot(
                VideoJobRuntimeSnapshot.CurrentSchemaVersion,
                running,
                _queue.Items.ToArray()));
            HasInterruptedWork = running is not null || _queue.Count > 0;
        }
        catch
        {
            /* best effort; a failed write must not stop generate or exit */
        }
    }

    private VideoModelProfile? CurrentProfileOrNull()
    {
        try { return CurrentProfile; }
        catch (InvalidOperationException) { return null; }
    }

    public async Task RestoreInterruptedWorkAsync()
    {
        if (HasRunningJob || _detaching) return;
        var snapshot = _runtimeStore?.Load() ?? VideoJobRuntimeSnapshot.Empty;
        _restoreQueued = false;
        _pendingRestore = snapshot.Running;
        if (!snapshot.HasWork) return;
        _drainQueue = true;
        _queue.ReplaceAll(snapshot.Queue);
        foreach (var queued in snapshot.Queue)
            RestorePromptOntoSession(queued);
        ApplyQueueStatuses(persistRuntime: false);
        if (snapshot.Running is { } running)
        {
            RestorePromptOntoSession(running.Job);
            var elapsed = running.StartedAtUtc == default
                ? TimeSpan.FromSeconds(Math.Max(0, running.ElapsedSeconds))
                : DateTimeOffset.UtcNow - running.StartedAtUtc;
            if (elapsed < TimeSpan.Zero) elapsed = TimeSpan.Zero;
            var request = running.Job;
            var attach = running.PromptId;
            var awaiting = running.AwaitingResponse;
            if (request.Film is { } restored && _sessions.Find(request.SessionId) is { } stored)
            {
                if (stored.Versions.Any(clip => clip.Edit?.Film?.Id == restored.Id))
                {
                    stored.ForgetFilm(restored.Id);
                    _pendingRestore = null;
                    PersistSessions();
                    await StartNextQueuedAsync();
                    return;
                }
                if (stored.PendingFilm is { Film: { } newer } committed && restored.Id == newer.Id
                    && newer.Scenes.Count(s => s.ClipId != null) > restored.Scenes.Count(s => s.ClipId != null))
                {
                    request = committed;
                    attach = null;
                    awaiting = false;
                }
            }
            var checkpoint = RefreshH3CheckpointFromDisk(request.SessionId, "ready_to_resume")
                ?? _checkpointStore?.Load();
            if (VideoRetryPresentation.UsesH3NestedTensor(CurrentProfileOrNull())
                && checkpoint is { CanResume: true, CheckpointFormat: VideoGenerationCheckpoint.H3NestedTensorFormat }
                && string.Equals(checkpoint.SessionId, request.SessionId, StringComparison.Ordinal)
                && checkpoint.Prompt == request.Prompt && (request.Film == null || request.Film.Next == request.FilmIndex))
            {
                // The old Comfy prompt may be gone after a service restart. Defer the full
                // identity check to RunH3CheckpointGenerationAsync, where the current media
                // bytes and workflow digest are available.
                request = request with { ResumeRequested = true };
            }
            if ((running.ProfileId is { Length: > 0 } id && id != CurrentProfile.Id)
                || (awaiting && string.IsNullOrWhiteSpace(running.PromptId)))
            {
                var reason = awaiting
                    ? UiLanguage.Pick("提交时中断，尚未取得任务编号。请先核对输出，避免重复生成。", "The submission was interrupted. Check for an output before retrying.")
                    : UiLanguage.Pick("原任务使用了其他模型。请切回原模型再恢复。", "Switch to the original model to reconnect.");
                _restoreQueued = !awaiting;
                if (awaiting)
                {
                    _pendingRestore = null;
                    BindJobResult(request.SessionId, null, reason, reason, request.Film?.Original ?? request.Prompt);
                    PersistRuntime();
                    await StartNextQueuedAsync();
                }
                if (IsViewingSession(request.SessionId)) SetVideoError(reason);
                RefreshResumeUi();
                return;
            }
            await ExecuteJobAsync(request, attach, elapsed);
            return;
        }
        await StartNextQueuedAsync();
    }

    private Microsoft.UI.Dispatching.DispatcherQueueTimer? _historyRetry;
    private int _historyRetryStep;

    private void PersistSessions()
    {
        _historyRetry?.Stop();
        _historyRetryStep = 0;
        SaveCurrentHistory();
    }

    private void SaveCurrentHistory()
    {
        try { _sessionStore?.Save(_sessions); }
        catch (Exception error) when (!_detaching && _historyRetryStep < 3 &&
            error is IOException or UnauthorizedAccessException && (error.HResult & 0xffff) is 5 or 32 or 33)
        {
            // Another reader can briefly prevent Windows from replacing the file.
            // Retry only sharing/access errors, on the UI queue and from live data.
            // A newer change supersedes the pending write. Never restore an old snapshot.
            if (_historyRetry is null)
            {
                _historyRetry = DispatcherQueue.CreateTimer();
                _historyRetry.IsRepeating = false;
                _historyRetry.Tick += (_, _) => { if (!_detaching) SaveCurrentHistory(); };
            }
            _historyRetry.Interval = TimeSpan.FromMilliseconds(_historyRetryStep++ switch
            {
                0 => 150, 1 => 450, _ => 1000
            });
            _historyRetry.Start();
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or System.Text.Json.JsonException)
        {
            // The output may still be on disk. Don't misreport a history write failure as failed inference.
            ShowVersionMessage(UiLanguage.Pick("视频记录未能保存，请检查存储位置。", "Video history could not be saved. Check the storage location.") + " " + error.Message);
        }
    }

    private bool _waitingForPrompt;
    private readonly BriefFeedback _briefVideoFeedback = new();

    private void VideoPromptInput_TextChanged(object sender, TextChangedEventArgs e)
    {
        if (_detaching) return;
        UpdatePromptLayout();
        UpdateMentionPopup();
        if (_applyingSession) return;
        if (_waitingForPrompt && !string.IsNullOrWhiteSpace(VideoPromptInput.Text))
            VideoJobStatus.Text = _idleStatus;
        RememberComposerChange();
        if (_commandTarget is null && _storyboardDraft is { } draft && !draft.Matches(VideoPromptInput.Text))
            _storyboardDraft = null;
        ScheduleDraftPersist();
    }

    private void VideoPromptInput_SelectionChanged(object sender, RoutedEventArgs e)
        => UpdateMentionPopup();

    private void ScheduleDraftPersist()
    {
        if (_detaching) return;
        ScheduleShotPreview();
        _draftPersistTimer ??= DispatcherQueue.CreateTimer();
        _draftPersistTimer.Interval = TimeSpan.FromMilliseconds(400);
        _draftPersistTimer.IsRepeating = false;
        _draftPersistTimer.Tick -= DraftPersistTimer_Tick;
        _draftPersistTimer.Tick += DraftPersistTimer_Tick;
        _draftPersistTimer.Start();
    }

    private void DraftPersistTimer_Tick(Microsoft.UI.Dispatching.DispatcherQueueTimer sender, object args)
    {
        if (!_detaching) FlushActiveDraft();
    }

    private void FlushActiveDraft()
    {
        if (_sessions.Sessions.Count == 0) return;
        CaptureIntoSession(_sessions.Active);
        PersistSessions();
    }

    private void RestorePromptOntoSession(VideoQueuedJob job)
    {
        var session = _sessions.Find(job.SessionId);
        if (session is null) return;
        if (string.IsNullOrWhiteSpace(session.LastPrompt))
            session.LastPrompt = job.Prompt;
        if (string.IsNullOrWhiteSpace(session.DraftPrompt)
            && string.IsNullOrWhiteSpace(session.DraftTemplate)
            && session.Id == _sessions.Active.Id
            && string.IsNullOrWhiteSpace(VideoPromptInput.Text))
            VideoPromptInput.Text = job.Prompt;
        PersistSessions();
    }

    private void CaptureIntoSession(VideoSession session)
    {
        if (_sessions.Sessions.Count > 0 && session.Id != _sessions.Active.Id)
            return;

        // A request about the playing take must never replace an independent creation draft.
        if (DescribeEdit(ComposerText) is not null)
        {
            session.DraftPrompt = TextBeforeEdit(session);
            return;
        }

        var viewingRunning = _runningSessionId == session.Id;
        RememberShotSources();
        session.PromptTagSources = new(_shotSources, StringComparer.Ordinal);
        session.Capture(new VideoSessionSnapshot(
            ComposerText,
            VideoMediaCapabilities.ToId(_conditioningMode),
            _firstFramePath,
            _lastFramePath,
            _referenceImagePaths.FirstOrDefault(),
            ReadJobOverrides(),
            session.LastOutputPath,
            viewingRunning ? session.LastStatus : StatusForStorage(VideoJobStatus.Text, session.LastOutputPath, _fullError) ?? session.LastStatus,
            viewingRunning ? session.LastError : _fullError,
            viewingRunning ? _runningRequest?.Prompt ?? session.LastPrompt : session.LastPrompt,
            _referenceImagePaths.ToArray(),
            _referenceVideoPaths.ToArray(),
            _referenceAudioPaths.ToArray(),
            _appliedTemplate,
            _appliedTemplateTitle,
            ExtraActionBox?.Text,
            ExtraSoundBox?.Text,
            ExtraMusicBox?.Text,
            ExtraIdentityBox?.Text,
            _assembledOverride,
            _storyboardDraft));
        RefreshChatSourcePresentation(session);
        _sessions.ApplySort();
    }

    private void ApplySessionToUi(VideoSession session)
        => _ = ApplySessionToUiAsync(session);

    private async Task ApplySessionToUiAsync(VideoSession session, bool preservePreview = false)
    {
        if (VideoWorkflowOverlay.Visibility == Visibility.Visible) CloseWorkflowPanel();
        if (preservePreview || session.Id != _watchRequestedFor) _watchRequestedFor = null;
        _applyingSession = true;
        try
        {
        VideoPromptInput.Text = session.DraftPrompt ?? string.Empty;
        _storyboardDraft = session.StoryboardDraft;
        ResetComposerHistory(session);
        _appliedTemplate = session.DraftTemplate;
        _appliedTemplateTitle = CanonicalTemplateTitle(session.DraftTemplateTitle);
        _assembledOverride = session.AssembledOverride;
        ApplySessionExtras(session);
        _conditioningMode = VideoMediaCapabilities.ParseMode(session.ConditioningMode) ?? VideoConditioningMode.Text;
        _firstFramePath = session.FirstFramePath;
        _lastFramePath = session.LastFramePath;
        _referenceImagePath = session.ReferenceImagePath;
        _referenceImagePaths.Clear();
        _referenceImagePaths.AddRange(session.ReferenceImagePaths.Count > 0
            ? session.ReferenceImagePaths
            : string.IsNullOrWhiteSpace(session.ReferenceImagePath) ? [] : [session.ReferenceImagePath]);
        _referenceVideoPaths.Clear();
        _referenceVideoPaths.AddRange(session.ReferenceVideoPaths);
        _referenceAudioPaths.Clear();
        _referenceAudioPaths.AddRange(session.ReferenceAudioPaths);
        RestoreShotSources(session);
        _fullError = session.LastError;
        RefreshPresetSummary();
        if (session.JobOverrides is { } overrides)
        {
            RestoreWorkflowDraft(overrides);
            _populatingJobParameters = true;
            try
            {
                if (overrides.Width is int width) VideoJobWidthBox.Value = width;
                if (overrides.Height is int height) VideoJobHeightBox.Value = height;
                if (overrides.DurationSeconds is int duration) VideoJobDurationBox.Value = duration;
                if (overrides.Steps is int steps) VideoJobStepsBox.Value = steps;
                if (overrides.Seed is long seed) VideoJobSeedBox.Value = seed;
                if (overrides.RandomSeed is bool random) VideoJobRandomSeedToggle.IsOn = random;
                if (overrides.LoraEnabled is bool loraEnabled) VideoJobExtremeRealismLoraToggle.IsOn = loraEnabled;
                if (overrides.LoraStrength is double loraStrength) VideoJobExtremeRealismLoraStrengthBox.Value = loraStrength;
                SetJobLora(overrides.LoraFileName ?? CurrentSettings.LoraFileName);
            }
            finally { _populatingJobParameters = false; }
            UpdateJobParameterSummary();
        }
        RefreshMediaModeUi();
        UpdateAppliedTemplateUi();
        SetVideoError(session.LastError);
        RefreshChatSourcePresentation(session);
        var isEmpty = string.IsNullOrWhiteSpace(session.LastStatus);
        VideoJobStatus.Text = isEmpty ? _idleStatus : DisplaySessionStatus(session.LastStatus, session.LastOutputPath, session.LastError);
        VideoJobStatus.Visibility = isEmpty && string.IsNullOrWhiteSpace(_idleStatus) ? Visibility.Collapsed : Visibility.Visible;
        if (HasMissingSessionOutput && !IsActiveSessionGenerating && !IsActiveSessionQueued && string.IsNullOrWhiteSpace(session.LastError))
        {
            VideoJobStatus.Text = UiLanguage.Pick($"找不到成片  {Path.GetFileName(session.LastOutputPath)}",
                $"Clip missing  {Path.GetFileName(session.LastOutputPath)}");
            VideoJobStatus.Visibility = Visibility.Visible;
        }
        if (!preservePreview) ClearVideoPreview();
        RefreshGeneratingUi();
        if (!IsGenerating) RefreshResumeUi();
        if (!preservePreview && VideoPreviewHistory.ResolveSessionPreview(session.LastOutputPath, null) is { } preview)
            await TryOpenVersionAsync(preview, session.Id);
        }
        finally
        {
            _applyingSession = false;
            RefreshShotPreview();
            ScheduleStudioLayout();
        }
    }

    private bool IsViewingSession(string sessionId)
        => _sessions.Sessions.Count > 0
           && string.Equals(sessionId, _sessions.Active.Id, StringComparison.Ordinal);

    private bool IsViewingRunningSession
        => _runningSessionId is not null && IsViewingSession(_runningSessionId);

    private void SetRunningVideoError(string? error)
    {
        if (IsViewingRunningSession) SetVideoError(error);
    }

    private void SetRunningVideoStatus(string status)
    {
        if (IsViewingRunningSession)
        {
            VideoJobStatus.Visibility = Visibility.Visible;
            VideoJobStatus.Text = status;
            UpdateVideoWorkspaceChrome();
        }
    }

    private void BindJobResult(
        string sessionId,
        string? outputPath,
        string status,
        string? error,
        string? prompt = null)
    {
        var session = _sessions.Find(sessionId);
        if (session is null) return;
        session.LastOutputPath = string.IsNullOrWhiteSpace(outputPath) ? session.LastOutputPath : outputPath;
        session.LastStatus = StatusForStorage(status, outputPath, error);
        session.LastError = error;
        session.LastPrompt = prompt ?? session.LastPrompt;
        if (IsDefaultVideoSessionTitle(session.Title))
            session.Title = VideoSession.SuggestTitle(session.LastPrompt ?? session.DraftPrompt);
        session.UpdatedAt = DateTimeOffset.UtcNow;
        _sessions.ApplySort();
        PersistSessions();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
    }

    private async Task<bool> CancelJobForSessionAsync(string sessionId)
    {
        if (!string.Equals(_runningSessionId, sessionId, StringComparison.Ordinal)) return true;
        var cts = _jobCts;
        var client = _client;
        var promptId = _job?.PromptId;
        var jobIsTerminal = _job?.IsTerminal ?? true;
        try
        {
            if (!string.IsNullOrWhiteSpace(promptId) && client is not null && !jobIsTerminal)
                await client.CancelAsync(promptId);
        }
        catch { }
        finally
        {
            if (ReferenceEquals(_jobCts, cts)) cts?.Cancel();
            for (var i = 0; i < 40
                && string.Equals(_runningSessionId, sessionId, StringComparison.Ordinal)
                && ReferenceEquals(_jobCts, cts); i++)
                await Task.Delay(50);
        }
        return !string.Equals(_runningSessionId, sessionId, StringComparison.Ordinal)
            || !ReferenceEquals(_jobCts, cts);
    }

    internal event Action<string, string, bool>? ExpandedTextRequested;
    internal event Action<ModelLifecycleUpdate>? ModelStatusChanged;
    internal event EventHandler? VideoSetupRequested;

    private async void StartVideoButton_Click(object sender, RoutedEventArgs e)
    {
        _resumeRequested = false;
        await StartVideoAsync();
    }

    private async void RetryVideoButton_Click(object sender, RoutedEventArgs e)
    {
        if (_restoreQueued) { await RestoreInterruptedWorkAsync(); return; }
        if (ActiveSession.PendingFilm != null) { await ResumeFilmAsync(); return; }
        _resumeRequested = false;
        var session = _sessions.Active;
        if (string.IsNullOrWhiteSpace(session.LastError)) return;
        if (!string.IsNullOrWhiteSpace(session.LastPrompt) && string.IsNullOrWhiteSpace(_appliedTemplate))
            VideoPromptInput.Text = session.LastPrompt;
        await StartVideoAsync();
    }

    private async void ResumeVideoButton_Click(object sender, RoutedEventArgs e)
    {
        if (_restoreQueued) { await RestoreInterruptedWorkAsync(); return; }
        if (ActiveSession.PendingFilm != null) { await ResumeFilmAsync(); return; }
        var checkpoint = GetResumableCheckpointForActiveSession();
        if (checkpoint is null)
        {
            SetVideoError(UiLanguage.Pick("没有可恢复的视频检查点。", "There is no video checkpoint to resume."));
            RefreshResumeUi();
            return;
        }
        _resumeRequested = true;
        await StartVideoAsync();
    }

    private async Task StartVideoAsync(bool reviewedCamera = false)
    {
        var resumeCheckpoint = _resumeRequested
            ? GetResumableCheckpointForActiveSession()
            : null;
        var resuming = resumeCheckpoint is { CanResume: true };
        if (_preparingTake || _checkingVersion || _clipOperation is not null || _detaching || _resolvingShot) return;
        if (_restoreQueued && (resuming || DescribeEdit(ComposerText) is not { IsLocalExport:true }))
        {
            ShowVersionMessage(UiLanguage.Pick("请先接回未完成的任务，再提交新任务。", "Reconnect unfinished work before submitting another job."));
            RefreshResumeUi();
            return;
        }
        if (!resuming && DescribeEdit(ComposerText) is { } edit)
        {
            await ExecuteEditAsync(edit);
            return;
        }
        if (!resuming)
        {
            RefreshAudioSources();
            RememberShotSources();
        }
        // A manually selected frame mode cannot be submitted without its
        // required pictures. Do not wait for analysis of the other picture.
        // Automatic routing can still choose a different mode. Keep the
        // common validation below so parameter errors retain priority.
        if (!resuming && (_automaticMedia || !ReadMediaInputs().ValidateIssues(CurrentProfile.EffectiveMedia)
            .Any(issue => issue.Target is VideoMediaValidationTarget.FirstFrame or VideoMediaValidationTarget.LastFrame)))
        {
            var sessionId = ActiveSession.Id;
            var input = AuthoredTags;
            var inputs = InspectionKey(CreationPaths());
            _resolvingShot = true;
            StartVideoButton.IsEnabled = false;
            try { await UpdateAutomaticParametersAsync(); }
            finally
            {
                _resolvingShot = false;
                if (!_detaching) StartVideoButton.IsEnabled = _clipOperation is null && !_preparingTake;
            }
            if (_detaching || !IsViewingSession(sessionId) || input != AuthoredTags || _clipOperation != null
                || inputs != InspectionKey(CreationPaths()) || DescribeEdit(ComposerText) is not null) return;
        }
        var shot = resuming ? null : DescribeShot();
        var prompt = shot?.Prompt ?? resumeCheckpoint!.Prompt;
        if (prompt.Length == 0)
        {
            VideoJobStatus.Text = string.IsNullOrWhiteSpace(_appliedTemplate)
                ? UiLanguage.Pick("请输入视频提示词。", "Enter a video prompt.")
                : UiLanguage.Pick("请先插入模板，或填写补充内容。", "Insert a template or enter additional prompt text.");
            _waitingForPrompt = true;
            VideoPromptInput.Focus(FocusState.Programmatic);
            return;
        }

        var settings = ReadJobOverrides().ApplyTo(CurrentSettings);
        if (resumeCheckpoint is { CanResume: true })
        {
            settings = settings with
            {
                Width = resumeCheckpoint.Width,
                Height = resumeCheckpoint.Height,
                DurationSeconds = resumeCheckpoint.DurationSeconds,
                Steps = resumeCheckpoint.Steps,
                Seed = Math.Clamp(resumeCheckpoint.Seed, 0, int.MaxValue),
                RandomSeed = false,
                LoraEnabled = resumeCheckpoint.LoraEnabled,
                LoraStrength = resumeCheckpoint.LoraStrength,
                LoraFileName = resumeCheckpoint.LoraFileName,
                Workflow = resumeCheckpoint.Workflow,
            };
            RefreshPresetSummary();
            _activeWorkflow = settings.Workflow;
            _qualityMode = VideoQuality.Manual;
            // Re-apply resume values after RefreshPresetSummary resets boxes from defaults.
            _populatingJobParameters = true;
            try
            {
                VideoJobWidthBox.Value = settings.Width;
                VideoJobHeightBox.Value = settings.Height;
                VideoJobDurationBox.Value = settings.DurationSeconds;
                VideoJobStepsBox.Value = settings.Steps;
                VideoJobSeedBox.Value = settings.Seed;
                VideoJobRandomSeedToggle.IsOn = false;
                VideoJobExtremeRealismLoraToggle.IsOn = settings.LoraEnabled;
                VideoJobExtremeRealismLoraStrengthBox.Value = settings.LoraStrength;
                SetJobLora(settings.LoraFileName);
            }
            finally { _populatingJobParameters = false; }
            UpdateJobParameterSummary();
        }

        var media = ReadMediaInputs();
        var parameterErrors = settings.Validate()
            .Concat(CurrentProfile.Capabilities.Validate(settings))
            .ToArray();
        var mediaIssues = media.ValidateIssues(CurrentProfile.EffectiveMedia);
        if (parameterErrors.Length > 0 || mediaIssues.Count > 0)
        {
            var messages = parameterErrors.Concat(mediaIssues.Select(issue => issue.Message));
            VideoJobStatus.Text = string.Join("；", messages.Distinct().Select(message => message.TrimEnd('。', '；'))) + "。";
            if (parameterErrors.Length > 0)
                SetJobParametersExpanded(true);
            else
                FocusMediaInput(mediaIssues[0]);
            return;
        }

        if (shot is { CameraConflict: true } && !reviewedCamera)
        {
            OpenVideoPromptEditor();
            return;
        }
        if (shot is { Warning.Length: > 0, CameraConflict: false })
        {
            VideoJobStatus.Text = shot.Warning;
            RefreshShotPreview();
            VideoShotPreviewButton.Focus(FocusState.Programmatic);
            return;
        }
        var request = shot?.Story is { } story ? await PrepareStoryAsync(story, settings, media)
            : await PrepareTakeAsync(prompt, settings, media, _resumeRequested);
        if (request is null) return;
        _promptHistory.Record(request.Film?.Original ?? prompt);
        await SubmitVideoAsync(request);
    }

    private async Task SubmitVideoAsync(VideoQueuedJob request)
    {
        if (!VideoJobSlotPolicy.CanStart(HasRunningJob ? 1 : 0))
        {
            var position = _queue.Enqueue(request);
            ApplyQueueStatuses();
            PersistRuntime();
            VideoJobStatus.Text = VideoJobQueue.FormatStatus(position);
            return;
        }

        await ExecuteJobAsync(request);
    }

    private async Task ExecuteJobAsync(VideoQueuedJob request, string? attachPromptId = null, TimeSpan? elapsedOffset = null)
    {
        _pendingRestore = null;
        _cancelOnReceipt = false;
        _submitting = false;
        _job = string.IsNullOrWhiteSpace(attachPromptId) ? null : new VideoJob(attachPromptId, "pending");
        _runningSessionId = request.SessionId;
        _runningRequest = request;
        _lastSettings = request.Settings;
        _resumeRequested = false;
        _elapsedOffset = elapsedOffset ?? TimeSpan.Zero;
        _runningStartedAtUtc = DateTimeOffset.UtcNow - _elapsedOffset;
        SetRunningVideoError(null);
        SetGenerating(true);
        UpdateOpenOutputButtonState();
        PersistRuntime();
        var viewing = request.SessionId == _sessions.Active.Id;
        try
        {
            if (request.Film is { } pending && _sessions.Find(request.SessionId) is { } filmOwner)
            {
                filmOwner.RememberFilm(request);
                PersistSessions();
                if (pending.Next == -1)
                {
                    _elapsed.Restart();
                    await AssembleFilmAsync(filmOwner, pending, _jobCts!.Token);
                    return;
                }
            }
            ModelStatusChanged?.Invoke(new(ModelLifecycleState.Starting));
            if (viewing && request.SessionId == _sessions.Active.Id)
                VideoJobStatus.Text = UiLanguage.IsEnglish
                    ? $"Checking {CurrentProfile.DisplayName}…"
                    : $"正在检查 {CurrentProfile.DisplayName}…";
            if (_prepareForVideoAsync is not null) await _prepareForVideoAsync(_jobCts!.Token);

            EnsureClients();
            var processorRoot = CurrentProfile.Service.ComfyUiRoot;
            if (attachPromptId is null && request.Origin is { } queued &&
                (queued.ProfileId != CurrentProfile.Id || (queued.WorkflowSha256 is { } sha &&
                !string.Equals(sha, VideoGenerationCheckpointStore.ComputeWorkflowSha256(_client!.WorkflowPath), StringComparison.OrdinalIgnoreCase))))
                throw new InvalidOperationException(UiLanguage.Pick("排队后模型或工作流已更换，请核对后重新提交。", "The model or workflow changed while waiting. Review and resubmit."));
            bool started;
            try
            {
                started = await _serviceManager!.EnsureAvailableAsync(_jobCts!.Token);
                ModelStatusChanged?.Invoke(new(started ? ModelLifecycleState.Ready : ModelLifecycleState.Reused));
            }
            catch (Exception error)
            {
                ModelStatusChanged?.Invoke(new(ModelLifecycleState.Failed, error.Message));
                throw;
            }
            if (viewing && request.SessionId == _sessions.Active.Id)
                VideoJobStatus.Text = string.IsNullOrWhiteSpace(attachPromptId)
                    ? UiLanguage.IsEnglish ? $"{CurrentProfile.DisplayName} is ready. Submitting task…" : $"{CurrentProfile.DisplayName} 已就绪，正在提交任务…"
                    : UiLanguage.IsEnglish ? $"{CurrentProfile.DisplayName} is ready. Restoring unfinished task…" : $"{CurrentProfile.DisplayName} 已就绪，正在接回未完成任务…";
            var resumeCheckpoint = request.ResumeRequested ? _checkpointStore?.Load() : null;
            _elapsed.Restart();
            if (request.Film != null)
            {
                await RunFilmAsync(request, attachPromptId, _jobCts.Token);
                return;
            }
            ObserveTake(request,attachPromptId);
            if (string.IsNullOrWhiteSpace(attachPromptId)
                || !await TryAttachRunningJobAsync(attachPromptId, request, _jobCts.Token))
                await RunSegmentedGenerationAsync(request.Prompt, request.Settings, request.Media, resumeCheckpoint, _jobCts.Token);

            _elapsed.Stop();
            var jobSessionId = request.SessionId;
            viewing = jobSessionId == _sessions.Active.Id;
            if (_job?.Status == "completed" && _job.OutputPath is { } output && File.Exists(output))
            {
                SetRunningVideoStatus(UiLanguage.Pick("正在核对成片…", "Checking video output…"));
                var digest = await CheckOutputAsync(output);
                _jobCts.Token.ThrowIfCancellationRequested();
                if (_sessions.Find(jobSessionId) is not { } owner) return;
                var firstCompletion = owner.Versions.All(v => v.PromptId != _job.PromptId);
                var clip = owner.RecordOutput(_runningRequest ?? request, _job.PromptId, output, digest);
                FinishObservation(clip);
                var audioNote = "";
                if (firstCompletion && VideoPromptComposer.Inspect(request.Prompt).RequiresSilentOutput)
                {
                    PersistSessions();
                    (clip, audioNote) = await SaveSilentOutputAsync(owner, clip, processorRoot, _jobCts.Token);
                    if (_detaching || _sessions.Find(jobSessionId) != owner) return;
                    output = clip.OutputPath;
                }
                PersistSessions();
                if (firstCompletion) await ReleaseOwnedVideoModelBeforeReviewAsync(_jobCts.Token);
                if (_detaching || _sessions.Find(jobSessionId) != owner) return;
                BeginReview(owner,clip,firstCompletion);
                viewing = IsViewingSession(jobSessionId);
                var status = UiLanguage.IsEnglish
                    ? $"Generation complete  {DisplayElapsed:hh\\:mm\\:ss}  {Path.GetFileName(output)}"
                    : $"生成完成  {DisplayElapsed:hh\\:mm\\:ss}  {Path.GetFileName(output)}";
                status += audioNote;
                BindJobResult(jobSessionId, owner.LastOutputPath, status, null, request.Prompt);
                if (viewing && owner.SelectedVersionId == clip.Id)
                {
                    ClearVideoPreview();
                    UpdateVideoResultPresentation();
                    ShowVersionMessage(status);
                    await TryOpenVersionAsync(clip.OutputPath, jobSessionId);
                }
                var checkpoint = _checkpointStore?.Load();
                if (VideoGenerationCheckpoint.CanClearAfterVerifiedOutput(checkpoint, jobSessionId))
                    _checkpointStore?.Clear();
            }
            else if (_job?.Status == "completed")
            {
                var status = UiLanguage.Pick("任务完成，但 ComfyUI 未返回可用的本地视频路径。", "Task completed, but ComfyUI did not return a usable local video path.");
                BindJobResult(jobSessionId, null, status, null, request.Prompt);
                if (viewing && jobSessionId == _sessions.Active.Id)
                    VideoJobStatus.Text = status;
            }
            else if (!string.IsNullOrWhiteSpace(_job?.Error))
            {
                BindJobResult(jobSessionId, null, _job.Error, _job.Error, request.Prompt);
                if (viewing && jobSessionId == _sessions.Active.Id)
                SetVideoError(_job.Error);
            }
            else if (_job is not null)
            {
                var status = StatusLabel(_job.Status);
                BindJobResult(jobSessionId, null, status, null, request.Prompt);
                if (viewing && jobSessionId == _sessions.Active.Id)
                    VideoJobStatus.Text = status;
            }
        }
        catch (VideoLookupUnavailableException unavailable) when (!_detaching)
        {
            ParkVideoLookup(unavailable.PromptId);
        }
        catch (Exception) when (!_detaching && _jobCts?.IsCancellationRequested==false && _job is { IsTerminal:false }
            && !_submitting && !_elapsed.IsRunning && attachPromptId is { Length:>0 })
        {
            ParkVideoLookup(attachPromptId);
        }
        catch (OperationCanceledException) when (!_submitting || _jobCts?.IsCancellationRequested != false)
        {
            FinishObservation(null,cancelled:true);
            if (!_detaching)
            {
                BindJobResult(request.SessionId, null, UiLanguage.Pick("已取消", "Cancelled"), null, request.Prompt);
                if (request.SessionId == _sessions.Active.Id)
                    VideoJobStatus.Text = UiLanguage.Pick("已取消", "Cancelled");
            }
        }
        catch (Exception error)
        {
            FinishObservation(null,error.Message);
            if (_submitting && error is not System.Net.Http.HttpRequestException { StatusCode: >= System.Net.HttpStatusCode.BadRequest and < System.Net.HttpStatusCode.InternalServerError })
            {
                var uncertain = UiLanguage.Pick("未收到任务编号，后台可能已接单。请先核对输出再重试。",
                    "No task ID received. The service may have accepted it. Check outputs before retrying.");
                BindJobResult(request.SessionId,null,uncertain,uncertain,request.Film?.Original ?? request.Prompt);
                if (IsViewingSession(request.SessionId)) SetVideoError(uncertain);
                return;
            }
            if (request.Film != null)
            {
                var message = StudioError(error) + UiLanguage.Pick(" 可继续未完成的部分。", " Resume to finish the remaining work.");
                BindJobResult(request.SessionId, null, message, message, request.Film.Original);
                if (IsViewingSession(request.SessionId)) SetVideoError(message);
                return;
            }
            BindJobResult(request.SessionId, null, UiLanguage.IsEnglish ? $"Generation failed: {error.Message}" : $"生成失败：{error.Message}", error.Message, request.Prompt);
            if (request.SessionId == _sessions.Active.Id)
                SetVideoError(
                    UiLanguage.IsEnglish ? $"Generation failed: {error.Message}" : $"生成失败：{error.Message}",
                    CurrentProfileOrNull() is { } profile
                    && !VideoModelProfileImport.HasSupportedComfyUiLayout(profile.Service.ComfyUiRoot));
        }
        finally
        {
            FinishObservation(null,_job?.Error,_job?.Status == "cancelled");
            _elapsed.Stop();
            if (_detaching)
            {
                PersistRuntime();
            }
            else
            {
                _runningSessionId = null;
                _runningRequest = null;
                _runningStartedAtUtc = null;
                _elapsedOffset = TimeSpan.Zero;
                PersistRuntime();
                SetGenerating(false);
                RefreshResumeUi();
                await StartNextQueuedAsync();
            }
        }
    }

    private async Task<bool> TryAttachRunningJobAsync(string promptId, VideoQueuedJob request, CancellationToken cancellationToken)
    {
        // Never infer permission to submit again from a failed lookup. Only a confirmed orphan
        // with a resumable checkpoint may proceed to the full workflow/media identity check.
        await foreach (var update in _client!.ObserveSubmittedAsync(promptId,cancellationToken))
        {
            var job = update;
            if (job.AbsentFromQueueAndHistory)
            {
                if (request.ResumeRequested
                    && _checkpointStore?.Load() is { CanResume: true } saved && saved.SessionId == request.SessionId
                    && saved.Prompt == request.Prompt && saved.ProfileId == CurrentProfile.Id)
                {
                    _job = null;
                    return false;
                }
                throw new InvalidOperationException(UiLanguage.Pick("未找到原任务，已停止自动提交。请核对输出后再重试。",
                    "Original job not found. Check for an output before retrying."));
            }
            if (job.Status == "failed" && string.IsNullOrWhiteSpace(job.Error))
                job = job with { Error = UiLanguage.Pick("原任务已失败，请检查后重试。", "The original task failed. Check it before retrying.") };
            _job = job;
            PersistRuntime();
            if (_job.IsTerminal) return true;
            ApplyProgressUi(VideoProgressObservation.FromJob(_job, DisplayElapsed, totalSteps: request.Settings.Steps));
        }
        throw new VideoLookupUnavailableException(promptId);
    }

    private void ParkVideoLookup(string promptId)
    {
        if (_runningRequest is not { } request) return;
        _pendingRestore = new(request,promptId,CurrentProfileOrNull()?.Id,_runningStartedAtUtc ?? DateTimeOffset.UtcNow,
            DisplayElapsed.TotalSeconds);
        _restoreQueued = true;
        _drainQueue = false;
        var message = UiLanguage.Pick("暂时联系不上视频服务，已保留任务编号和排队顺序。可点「重新连接」继续。",
            "Service unavailable. Task ID and queue order kept. Choose Reconnect to continue.");
        BindJobResult(request.SessionId,null,message,message,request.Film?.Original ?? request.Prompt);
        if (IsViewingSession(request.SessionId)) SetVideoError(message);
    }

    private async Task StartNextQueuedAsync()
    {
        if (!_drainQueue || !VideoJobSlotPolicy.CanStart(HasRunningJob ? 1 : 0)) return;
        var next = _queue.Dequeue();
        // Keep the queued job on disk until ExecuteJobAsync records it as running.
        // Even a UI refresh must not persist the gap between these two states.
        ApplyQueueStatuses(persistRuntime: next is null);
        if (next is not null) await ExecuteJobAsync(next);
    }

    private void ApplyQueueStatuses(bool persistRuntime = true)
    {
        foreach (var item in _queue.Items)
        {
            var position = _queue.Position(item.SessionId) ?? 0;
            var status = VideoJobQueue.FormatStatus(position);
            var session = _sessions.Find(item.SessionId);
            if (session is not null)
            {
                session.LastStatus = $"queued:{position}";
                session.LastError = null;
                session.UpdatedAt = DateTimeOffset.Now;
            }
            if (item.SessionId == _sessions.Active.Id && !IsActiveSessionGenerating)
                VideoJobStatus.Text = status;
        }
        PersistSessions();
        if (persistRuntime) PersistRuntime();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
        RefreshGeneratingUi();
    }

    private bool DropActiveFromQueue()
    {
        return DropSessionFromQueue(_sessions.Active.Id);
    }

    private bool DropSessionFromQueue(string sessionId)
    {
        if (!_queue.Remove(sessionId)) return false;
        ApplyQueueStatuses();
        PersistRuntime();
        return true;
    }

    private async Task RunSegmentedGenerationAsync(
        string prompt,
        VideoGenerationSettings settings,
        VideoMediaInputs media,
        VideoGenerationCheckpoint? resume,
        CancellationToken cancellationToken)
    {
        // Force a fixed seed for checkpoint continuity across segments / resume.
        if (settings.RandomSeed && resume is null)
        {
            var rolled = Random.Shared.NextInt64(0, (long)int.MaxValue + 1);
            settings = settings with { RandomSeed = false, Seed = rolled };
        }
        else if (resume is not null)
        {
            settings = settings with
            {
                RandomSeed = false,
                Seed = Math.Clamp(resume.Seed, 0, int.MaxValue),
            };
        }
        else
        {
            settings = settings with { RandomSeed = false };
        }

        if (VideoRetryPresentation.UsesH3NestedTensor(CurrentProfile))
        {
            await RunH3CheckpointGenerationAsync(prompt, settings, media, resume, cancellationToken);
            return;
        }

        // Resume keeps text/seed continuity; media for the current UI selection still applies on resubmit.
        var request = TakeRequest(prompt, settings, media);
        var totalSteps = settings.Steps;
        var segmentSize = resume?.SegmentSize > 0
            ? resume.SegmentSize
            : VideoSegmentedWorkflowBuilder.SegmentSizeFor(totalSteps);
        var seed = (long)settings.Seed;
        var resumeFromStep = resume is { CanResume: true } ? resume.CompletedSteps : 0;
        var resumeLatent = resume is { CanResume: true } ? resume.LatentFileName : null;
        if (resumeFromStep > 0 && !string.IsNullOrWhiteSpace(resumeLatent))
        {
            // Ensure LoadLatent can see the file under ComfyUI/input.
            var inputPath = Path.Combine(CurrentProfile.Service.ComfyUiRoot, "input", resumeLatent);
            if (!File.Exists(inputPath))
            {
                var fromOutput = FindLatestLatent(
                    CurrentProfile.Service.OutputDirectory,
                    VideoGenerationCheckpointStore.BuildLatentPrefix(CurrentProfile.Id, seed),
                    resumeFromStep);
                if (fromOutput is not null)
                    resumeLatent = StageLatentForLoad(CurrentProfile.Service.ComfyUiRoot, fromOutput);
            }
            SetRunningVideoStatus(UiLanguage.IsEnglish
                ? $"Resuming from step {resumeFromStep}/{totalSteps}…"
                : $"从第 {resumeFromStep}/{totalSteps} 步继续…");
        }

        var workflowSha = VideoGenerationCheckpointStore.ComputeWorkflowSha256(_client!.WorkflowPath);
        var latentPrefix = VideoGenerationCheckpointStore.BuildLatentPrefix(CurrentProfile.Id, seed);

        _checkpointStore?.Save(new VideoGenerationCheckpoint(
            VideoGenerationCheckpoint.CurrentSchemaVersion,
            CurrentProfile.Id,
            prompt,
            settings.Width,
            settings.Height,
            settings.DurationSeconds,
            totalSteps,
            seed,
            resumeFromStep,
            segmentSize,
            resumeLatent,
            "latents",
            workflowSha,
            "running",
            DateTimeOffset.UtcNow));

        var useStepCheckpoints = false;
        var graph = await _client.BuildGraphObjectAsync(request, g =>
        {
            // NestedTensor AV latents cannot use stock SaveLatent (.contiguous).
            useStepCheckpoints = VideoSegmentedWorkflowBuilder.SupportsStepLatentCheckpoints(g);
            if (useStepCheckpoints)
            {
                VideoSegmentedWorkflowBuilder.ApplySegmentedSampler(
                    g,
                    totalSteps,
                    segmentSize,
                    seed,
                    latentPrefix,
                    resumeFromStep,
                    resumeLatent);
            }
        }, cancellationToken);
        seed = _client.TakeResolvedSeed(graph);
        if (seed == 0) seed = settings.Seed;
        latentPrefix = VideoGenerationCheckpointStore.BuildLatentPrefix(CurrentProfile.Id, seed);

        // NestedTensor AV models: ignore stale step latents; full-graph KSampler only.
        if (!useStepCheckpoints)
        {
            resumeFromStep = 0;
            resumeLatent = null;
        }

        SetRunningVideoStatus(useStepCheckpoints
            ? (resumeFromStep > 0
                ? UiLanguage.IsEnglish ? $"Resume submitted from step {resumeFromStep}…" : $"已提交续跑（从步 {resumeFromStep}）…"
                : UiLanguage.Pick("已提交分段检查点任务…", "Segmented checkpoint task submitted…"))
            : UiLanguage.Pick("已提交视频任务…", "Video task submitted…"));
        ApplyProgressUi(new VideoProgressObservation(
            DisplayElapsed,
            "pending",
            CompletedSteps: useStepCheckpoints ? resumeFromStep : null,
            TotalSteps: totalSteps));
        SaveSubmittedTake(seed, graph);
        _job = await _client.SubmitGraphAsync(graph, cancellationToken);
        await AcknowledgeSubmissionAsync(cancellationToken);

        await foreach (var update in _client.WatchPromptAsync(_job.PromptId, cancellationToken))
        {
            _job = update;

            int? completedSteps = null;
            if (useStepCheckpoints)
            {
                // Opportunistically record the newest on-disk latent while still running.
                var latestStep = FindNewestCheckpointStep(CurrentProfile.Service.OutputDirectory, latentPrefix);
                if (latestStep is int step && step > resumeFromStep)
                {
                    var path = FindLatestLatent(CurrentProfile.Service.OutputDirectory, latentPrefix, step);
                    if (path is not null)
                    {
                        var staged = StageLatentForLoad(CurrentProfile.Service.ComfyUiRoot, path);
                        _checkpointStore?.Save(new VideoGenerationCheckpoint(
                            VideoGenerationCheckpoint.CurrentSchemaVersion,
                            CurrentProfile.Id,
                            prompt,
                            settings.Width,
                            settings.Height,
                            settings.DurationSeconds,
                            totalSteps,
                            seed,
                            step,
                            segmentSize,
                            staged,
                            "latents",
                            workflowSha,
                            "running",
                            DateTimeOffset.UtcNow));
                    }
                }

                completedSteps = latestStep ?? resumeFromStep;
            }

            if (completedSteps is null
                && totalSteps > 0
                && _job.Progress is double backend
                && backend > 0)
            {
                var fraction = VideoProgressEstimator.NormalizeBackendProgress(backend);
                completedSteps = (int)Math.Round(fraction * totalSteps);
            }

            var observation = VideoProgressObservation.FromJob(
                _job,
                DisplayElapsed,
                completedSteps: completedSteps,
                totalSteps: totalSteps);
            if (!string.IsNullOrWhiteSpace(_job.Error))
            {
                SetRunningVideoError(_job.Error);
                ApplyProgressUi(observation, updateStatusText: false);
            }
            else
            {
                ApplyProgressUi(observation);
            }
        }

        if (_job.Status == "completed")
            return; // Clear only after the outer completion path verifies the resulting media.

        var completed = 0;
        string? latentName = null;
        if (useStepCheckpoints)
        {
            completed = FindNewestCheckpointStep(CurrentProfile.Service.OutputDirectory, latentPrefix) ?? resumeFromStep;
            if (completed > 0)
            {
                var path = FindLatestLatent(CurrentProfile.Service.OutputDirectory, latentPrefix, completed);
                if (path is not null)
                    latentName = StageLatentForLoad(CurrentProfile.Service.ComfyUiRoot, path);
            }
        }

        // When step checkpoints are unavailable, keep seed/params for identical re-run only.
        _checkpointStore?.Save(new VideoGenerationCheckpoint(
            VideoGenerationCheckpoint.CurrentSchemaVersion,
            CurrentProfile.Id,
            prompt,
            settings.Width,
            settings.Height,
            settings.DurationSeconds,
            totalSteps,
            seed,
            completed,
            segmentSize,
            latentName,
            "latents",
            workflowSha,
            useStepCheckpoints && completed > 0 && latentName is not null ? "ready_to_resume" : "failed",
            DateTimeOffset.UtcNow,
            _job.Error));

        try { await _client.CancelAsync(_job.PromptId, CancellationToken.None); }
        catch { /* best-effort release of a stuck backend job */ }
    }

    private async Task RunH3CheckpointGenerationAsync(
        string prompt,
        VideoGenerationSettings settings,
        VideoMediaInputs media,
        VideoGenerationCheckpoint? resume,
        CancellationToken cancellationToken)
    {
        var client = _client ?? throw new InvalidOperationException(UiLanguage.Pick("视频客户端尚未初始化。", "Video client is not initialized."));
        var profile = CurrentProfile;
        if (resume is not null)
            resume = RefreshH3CheckpointFromDisk(_runningSessionId ?? _sessions.Active.Id, "ready_to_resume") ?? resume;
        var isResume = resume is not null;

        if (isResume && !string.Equals(resume!.CheckpointFormat, VideoGenerationCheckpoint.H3NestedTensorFormat, StringComparison.Ordinal))
            throw new InvalidOperationException(UiLanguage.IsEnglish
                ? $"This checkpoint is incompatible with the current {profile.DisplayName} profile."
                : $"此检查点与当前的 {profile.DisplayName} 档位不兼容。");

        // Hash local file contents before each resume. The upload name changes per request and
        // cannot prove that an image/video/audio reference is still the same source material.
        if (!VideoWorkflowTuning.CanResume(settings.Workflow?.Parameters ?? profile.EffectiveWorkflow))
        {
            if (isResume) throw new InvalidOperationException(UiLanguage.Pick("当前采样方式无法从这个断点恢复，请切回原工作流。", "Restore the original workflow to resume this checkpoint."));
            SetRunningVideoStatus(UiLanguage.Pick("本模板整段生成，不支持断点续跑。", "This sampler renders in one pass without checkpoints."));
            await RunH3WithoutCheckpointAsync(client, prompt, settings, media, cancellationToken);
            return;
        }
        var checkpointNodeAvailable = await client.SupportsNodeAsync(H3CheckpointWorkflowBuilder.NodeClass, cancellationToken);
        if (!checkpointNodeAvailable)
        {
            if (isResume)
                throw new InvalidOperationException(UiLanguage.IsEnglish
                    ? $"Install {profile.DisplayName}'s checkpoint node and restart ComfyUI to resume this task."
                    : $"安装 {profile.DisplayName} 的检查点节点并重启 ComfyUI 后，可继续此任务。");

            SetRunningVideoStatus(UiLanguage.IsEnglish
                ? $"{profile.DisplayName}'s checkpoint node is not installed. This run starts from step 1."
                : $"{profile.DisplayName} 的检查点节点未安装，本次从第 1 步生成。");
            await RunH3WithoutCheckpointAsync(client, prompt, settings, media, cancellationToken);
            return;
        }

        // This can read large reference video/audio files.  Keep it off the UI dispatcher and
        // reuse the result in the binding instead of synchronously re-reading it in Create.
        var mediaSha = await Task.Run(() => H3CheckpointBinding.ComputeMediaSha256(media), cancellationToken);
        var request = TakeRequest(prompt, settings, media);
        var graph = await client.BuildGraphObjectAsync(request, cancellationToken: cancellationToken);
        var resolvedSeed = client.TakeResolvedSeed(graph);
        var resolvedSettings = settings with { Seed = resolvedSeed, RandomSeed = false };
        var workflowSha = H3CheckpointWorkflowBuilder.ComputeEffectiveWorkflowSha256(graph, profile.Id, media);
        var binding = H3CheckpointBinding.Create(
            isResume ? resume!.RunId ?? string.Empty : H3CheckpointBinding.NewRunId(),
            _runningSessionId ?? _sessions.Active.Id,
            profile.Id,
            workflowSha,
            prompt,
            resolvedSettings,
            mediaSha);

        if (isResume && !resume!.CanResumeH3(binding))
            throw new InvalidOperationException(UiLanguage.Pick("检查点与当前视频窗口、提示词、参数、工作流或参考媒体不一致，已拒绝续跑。", "The checkpoint differs from the current video session, prompt, parameters, workflow, or reference media. Resume was rejected."));

        var checkpointPath = isResume
            ? H3CheckpointWorkflowBuilder.PathFor(profile.Service.OutputDirectory, binding.RunId, resume!.CompletedSteps)
            : null;
        if (isResume && !File.Exists(checkpointPath))
            throw new InvalidOperationException(UiLanguage.Pick("找不到完整的检查点文件，无法继续此任务。", "A complete checkpoint file was not found, so this task cannot resume."));

        var startAtStep = isResume ? resume!.CompletedSteps : 0;
        var segmentSize = isResume && resume!.SegmentSize > 0
            ? resume.SegmentSize
            : VideoSegmentedWorkflowBuilder.SegmentSizeFor(settings.Steps);
        H3CheckpointWorkflowBuilder.Apply(graph, binding, segmentSize, startAtStep);

        SetRunningVideoStatus(startAtStep > 0
            ? UiLanguage.IsEnglish ? $"Completed {startAtStep}/{settings.Steps} steps. Continuing generation…" : $"已完成 {startAtStep}/{settings.Steps} 步，正在继续生成…"
            : UiLanguage.Pick("正在生成视频，采样进度将分段保存…", "Generating video. Sampling progress is being saved in segments…"));
        ApplyProgressUi(new VideoProgressObservation(
            DisplayElapsed,
            "pending",
            CompletedSteps: startAtStep,
            TotalSteps: settings.Steps));
        // Write a durable identity before the first boundary exists.  It is intentionally not
        // resumable yet, but lets an AppX/service interruption retain ownership instead of
        // silently attaching a later session to a same-seed run.
        if (!isResume)
            _checkpointStore?.Save(VideoGenerationCheckpoint.CreateH3(binding, 0, segmentSize, "running"));
        try
        {
            SaveSubmittedTake(resolvedSeed, graph);
            _job = await client.SubmitGraphAsync(graph, cancellationToken);
        }
        catch
        {
            if (!isResume)
                _checkpointStore?.Save(VideoGenerationCheckpoint.CreateH3(binding, 0, segmentSize, "failed"));
            throw;
        }
        await AcknowledgeSubmissionAsync(cancellationToken);

        try
        {
            await foreach (var update in client.WatchPromptAsync(_job.PromptId, cancellationToken))
            {
                _job = update;
                var refreshed = RefreshH3CheckpointFromDisk(binding.SessionId, "running");
                var completed = refreshed is not null
                    && string.Equals(refreshed.RunId, binding.RunId, StringComparison.Ordinal)
                    ? refreshed.CompletedSteps
                    : startAtStep;
                SaveH3Checkpoint(binding, completed, segmentSize, "running", _job.Error);
                var observation = VideoProgressObservation.FromJob(
                    _job,
                    DisplayElapsed,
                    completedSteps: completed,
                    totalSteps: settings.Steps);
                if (!string.IsNullOrWhiteSpace(_job.Error))
                {
                    SetRunningVideoError(_job.Error);
                    ApplyProgressUi(observation, updateStatusText: false);
                }
                else
                {
                    ApplyProgressUi(observation);
                }
            }
        }
        catch (OperationCanceledException)
        {
            var completed = RefreshH3CheckpointFromDisk(binding.SessionId, "ready_to_resume")?.CompletedSteps ?? startAtStep;
            SaveH3Checkpoint(binding, completed, segmentSize,
                completed > 0 ? "ready_to_resume" : "cancelled");
            throw;
        }

        if (_job?.Status == "completed")
        {
            // The outer completion branch verifies that ComfyUI returned an actual local
            // video before clearing the durable identity.  A completed sampler alone is
            // not sufficient: VAE/save output can still be unavailable at that point.
            return;
        }

        var lastCompleted = RefreshH3CheckpointFromDisk(binding.SessionId, "ready_to_resume")?.CompletedSteps ?? startAtStep;
        SaveH3Checkpoint(binding, lastCompleted, segmentSize,
            VideoGenerationCheckpoint.TerminalH3Status(_job?.Status, lastCompleted), _job?.Error);
        try { await client.CancelAsync(_job?.PromptId ?? string.Empty, CancellationToken.None); }
        catch { /* A terminal backend may already have released this prompt. */ }
    }

    private async Task RunH3WithoutCheckpointAsync(
        ComfyUiWorkflowVideoClient client,
        string prompt,
        VideoGenerationSettings settings,
        VideoMediaInputs media,
        CancellationToken cancellationToken)
    {
        var graph = await client.BuildGraphObjectAsync(
            TakeRequest(prompt, settings, media), cancellationToken: cancellationToken);
        SaveSubmittedTake(client.TakeResolvedSeed(graph), graph);
        _job = await client.SubmitGraphAsync(graph, cancellationToken);
        await AcknowledgeSubmissionAsync(cancellationToken);
        await foreach (var update in client.WatchPromptAsync(_job.PromptId, cancellationToken))
        {
            _job = update;
            var observation = VideoProgressObservation.FromJob(_job, DisplayElapsed, totalSteps: settings.Steps);
            if (!string.IsNullOrWhiteSpace(_job.Error))
            {
                SetRunningVideoError(_job.Error);
                ApplyProgressUi(observation, updateStatusText: false);
            }
            else
            {
                ApplyProgressUi(observation);
            }
        }
    }

    private void SaveH3Checkpoint(H3CheckpointBinding binding, int completedSteps, int segmentSize, string status, string? error = null)
    {
        var hasBoundary = completedSteps > 0 && File.Exists(H3CheckpointWorkflowBuilder.PathFor(
            CurrentProfile.Service.OutputDirectory, binding.RunId, completedSteps));
        if (!VideoGenerationCheckpoint.CanPersistH3State(completedSteps, binding.Steps, hasBoundary)) return;
        var current = _checkpointStore?.Load();
        if (current is not null
            && string.Equals(current.RunId, binding.RunId, StringComparison.Ordinal)
            && current.CompletedSteps == completedSteps
            && string.Equals(current.Status, status, StringComparison.Ordinal)
            && string.Equals(current.LastError, error, StringComparison.Ordinal))
            return;
        _checkpointStore?.Save(VideoGenerationCheckpoint.CreateH3(
            binding, completedSteps, segmentSize, status, error));
    }

    private static int? FindNewestCheckpointStep(string outputDirectory, string latentPrefix)
    {
        var relative = latentPrefix.Replace('/', Path.DirectorySeparatorChar);
        var directory = Path.GetDirectoryName(Path.Combine(outputDirectory, relative));
        if (directory is null || !Directory.Exists(directory)) return null;
        var baseName = Path.GetFileName(relative);
        var best = 0;
        foreach (var path in Directory.EnumerateFiles(directory, "*.latent"))
        {
            var name = Path.GetFileNameWithoutExtension(path);
            if (!name.Contains(baseName, StringComparison.OrdinalIgnoreCase)) continue;
            var marker = "_step";
            var idx = name.LastIndexOf(marker, StringComparison.OrdinalIgnoreCase);
            if (idx < 0) continue;
            var numberPart = name[(idx + marker.Length)..];
            var digits = new string(numberPart.TakeWhile(char.IsDigit).ToArray());
            if (int.TryParse(digits, out var step) && step > best)
                best = step;
        }
        return best > 0 ? best : null;
    }

    private static string? FindLatestLatent(string outputDirectory, string latentPrefix, int endStep)
    {
        var relative = latentPrefix.Replace('/', Path.DirectorySeparatorChar);
        var directory = Path.GetDirectoryName(Path.Combine(outputDirectory, relative));
        if (directory is null || !Directory.Exists(directory)) return null;
        var marker = $"_step{endStep}";
        return Directory.EnumerateFiles(directory, "*.latent")
            .Where(path => Path.GetFileName(path).Contains(marker, StringComparison.OrdinalIgnoreCase)
                || Path.GetFileNameWithoutExtension(path).Contains(Path.GetFileName(relative) + marker, StringComparison.OrdinalIgnoreCase))
            .OrderByDescending(File.GetLastWriteTimeUtc)
            .FirstOrDefault();
    }

    private static string StageLatentForLoad(string comfyRoot, string latentPath)
    {
        var inputDir = Path.Combine(comfyRoot, "input");
        Directory.CreateDirectory(inputDir);
        var fileName = Path.GetFileName(latentPath);
        var destination = Path.Combine(inputDir, fileName);
        File.Copy(latentPath, destination, overwrite: true);
        return fileName;
    }

    private async Task AcknowledgeSubmissionAsync(CancellationToken token)
    {
        _submitting = false;
        PersistRuntime();
        if (_cancelOnReceipt && !_detaching && _runningSessionId is { } owner)
        {
            _cancelOnReceipt = false;
            await CancelRunningAsync(owner);
        }
        token.ThrowIfCancellationRequested();
    }

    private async void CancelVideoButton_Click(object sender, RoutedEventArgs e)
    {
        var sessionId = _sessions.Active.Id;
        if (DropSessionFromQueue(sessionId))
        {
            BindJobResult(sessionId, null, UiLanguage.Pick("已取消排队", "Queue entry cancelled"), null);
            if (IsViewingSession(sessionId))
                VideoJobStatus.Text = UiLanguage.Pick("已取消排队", "Queue entry cancelled");
            RefreshGeneratingUi();
            return;
        }

        if (!string.Equals(_runningSessionId, sessionId, StringComparison.Ordinal)) return;
        if (_submitting)
        {
            // An interrupted POST can leave a live sampler without an ID. Keep listening
            // for its acknowledgement and cancel this exact ID as soon as it arrives.
            _cancelOnReceipt = true;
            CancelVideoButton.IsEnabled = false;
            VideoJobStatus.Text = UiLanguage.Pick("等待任务编号，收到后立即取消…","Waiting for the task ID to cancel…");
            return;
        }
        await CancelRunningAsync(sessionId);
    }

    private async Task CancelRunningAsync(string sessionId)
    {
        var cts = _jobCts;
        var client = _client;
        var promptId = _job?.PromptId;
        var jobIsTerminal = _job?.IsTerminal ?? true;

        try
        {
            if (IsViewingSession(sessionId))
            {
                CancelVideoButton.IsEnabled = false;
                VideoJobStatus.Text = UiLanguage.Pick("正在取消视频任务…", "Cancelling video task…");
            }
            if (!string.IsNullOrWhiteSpace(promptId) && client is not null && !jobIsTerminal)
                await client.CancelAsync(promptId);
        }
        catch (Exception error)
        {
            if (IsViewingSession(sessionId) && ReferenceEquals(_jobCts, cts) && _job?.PromptId == promptId)
            {
                CancelVideoButton.IsEnabled = true;
                SetVideoError(UiLanguage.Pick($"取消未获确认，仍在跟踪原任务。{error.Message}",
                    $"Cancellation was not confirmed. Still tracking this task. {error.Message}"));
            }
            return;
        }
        if (string.Equals(_runningSessionId, sessionId, StringComparison.Ordinal) && ReferenceEquals(_jobCts, cts))
            cts?.Cancel();
    }

    private void OpenVideoOutputButton_Click(object sender, RoutedEventArgs e)
        => RevealVideoFile(SessionOutputPath);

    private void VideoPreviewOpenOutputButton_Click(object sender, RoutedEventArgs e)
        => RevealVideoFile(_previewOutputPath);

    private async void RelocateVideoOutputButton_Click(object sender, RoutedEventArgs e)
    {
        var unavailablePath = SessionOutputPath;
        var versionId = _sessions.Active.SelectedVersionId;
        if (unavailablePath is null || !VideoSessionOutputRelocation.NeedsRelocation(unavailablePath)) return;

        var sessionId = _sessions.Active.Id;
        string? replacementPath;
        try
        {
            // Use the Windows App SDK picker bound to this control's island so
            // the dialog stays owned by the current Local AI window.
            var picker = new Microsoft.Windows.Storage.Pickers.FileOpenPicker(
                XamlRoot.ContentIslandEnvironment.AppWindowId);
            foreach (var extension in new[] { ".mp4", ".webm", ".mov", ".mkv", ".avi" })
                picker.FileTypeFilter.Add(extension);
            var file = await picker.PickSingleFileAsync();
            replacementPath = file?.Path;
        }
        catch (Exception error)
        {
            VideoJobStatus.Text = UiLanguage.IsEnglish
                ? $"Could not choose a moved output video: {error.Message}"
                : $"选择已移动的成片失败：{error.Message}";
            return;
        }

        if (string.IsNullOrWhiteSpace(replacementPath)
            || !IsViewingSession(sessionId))
            return;

        var session = _sessions.Find(sessionId);
        if (session is null || !VideoSessionOutputRelocation.CanBindReplacement(session, sessionId, unavailablePath, IsViewingSession(sessionId)))
            return;

        string digest;
        try { digest = await CheckOutputAsync(replacementPath); }
        catch (Exception error) when (error is InvalidDataException or OperationCanceledException)
        {
            if (IsViewingSession(sessionId) && session.SelectedVersionId == versionId)
                ShowVersionMessage(InvalidOutput);
            return;
        }

        // The picker is asynchronous: bind only if the user is still viewing the
        // original session and it still points to the missing file.
        if (session is null || !VideoSessionOutputRelocation.CanBindReplacement(session, sessionId, unavailablePath, IsViewingSession(sessionId)))
            return;

        if (versionId is null || !session.RebindSelected(versionId, unavailablePath, replacementPath, digest))
        {
            ShowVersionMessage(UiLanguage.Pick("所选文件与这一版不符，请选择原成片。", "Select the original video for this version."));
            return;
        }
        session.UpdatedAt = DateTimeOffset.UtcNow;
        _sessions.ApplySort();
        PersistSessions();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
        VideoJobStatus.Visibility = Visibility.Visible;
        VideoJobStatus.Text = UiLanguage.IsEnglish
            ? $"Output relocated  {Path.GetFileName(replacementPath)}"
            : $"成片已重新定位  {Path.GetFileName(replacementPath)}";
        UpdateOpenOutputButtonState();
        await TryOpenVersionAsync(replacementPath, sessionId);
    }

    private string? SessionOutputPath => _sessions.Sessions.Count == 0 ? null : _sessions.Active.LastOutputPath;

    private bool HasMissingSessionOutput
        => VideoSessionOutputRelocation.NeedsRelocation(SessionOutputPath);

    private void RevealVideoFile(string? path)
    {
        try
        {
            if (!File.Exists(path))
            {
                VideoJobStatus.Text = UiLanguage.Pick("当前成片已无法定位。", "The current output video can no longer be located.");
                if (HasMissingSessionOutput) ClearVideoPreview();
                else UpdateOpenOutputButtonState();
                return;
            }

            Process.Start(WindowsFileReveal.CreateExplorerSelectStartInfo(path));
        }
        catch (Exception error)
        {
            VideoJobStatus.Text = UiLanguage.IsEnglish ? $"Could not locate current output video: {error.Message}" : $"无法定位当前成片：{error.Message}";
        }
    }

    private void UpdateOpenOutputButtonState()
    {
        var hasOutput = File.Exists(SessionOutputPath);
        OpenVideoOutputButton.IsEnabled = hasOutput;
        OpenVideoOutputButton.Visibility = hasOutput && string.IsNullOrEmpty(_previewOutputPath)
            ? Visibility.Visible : Visibility.Collapsed;
        VideoPreviewOpenOutputButton.IsEnabled = File.Exists(_previewOutputPath);
        var missing = HasMissingSessionOutput;
        RelocateVideoOutputButton.Visibility = missing && !IsActiveSessionGenerating && !IsActiveSessionQueued
            && string.IsNullOrWhiteSpace(_previewOutputPath) ? Visibility.Visible : Visibility.Collapsed;
        if (missing) VideoIntroduction.Visibility = Visibility.Collapsed;
        UpdatePreviewMetric();
    }

    public async Task<bool> IsServiceRunningAsync(CancellationToken cancellationToken = default)
        => _serviceManager is not null && (OwnsModel || await _serviceManager.IsHealthyAsync(cancellationToken));

    public async Task ReleaseModelAsync(CancellationToken cancellationToken = default)
    {
        if (IsGenerating) throw new InvalidOperationException(UiLanguage.Pick("视频仍在生成，不能启动聊天模型。", "Video is still generating, so the chat model cannot start."));
        if (_serviceManager is null)
        {
            ModelStatusChanged?.Invoke(new(ModelLifecycleState.Released));
            return;
        }
        if (_serviceManager.OwnsModel) await _serviceManager.StopOwnedAsync(cancellationToken);
        else await _serviceManager.UnloadReusedAsync(cancellationToken);
        ModelStatusChanged?.Invoke(new(ModelLifecycleState.Released));
    }

    // Unlike ReleaseModelAsync, profile selection may never unload a reused
    // listener. The manager also checks ComfyUI's remote queue while holding its
    // ownership gate, so a local empty queue alone is not sufficient.
    public async Task<bool> ReleaseOwnedModelForQuickSwitchAsync(CancellationToken cancellationToken = default)
    {
        if (IsGenerating || HasPendingWork || _serviceManager is not { OwnsModel: true }) return false;
        if (!await _serviceManager.TryStopOwnedIdleAsync(cancellationToken)) return false;
        ModelStatusChanged?.Invoke(new(ModelLifecycleState.Released));
        return true;
    }

    /// <summary>
    /// Stops the service for an explicit user close action. This deliberately
    /// differs from <see cref="ReleaseModelAsync"/>, which is GPU arbitration
    /// and may only unload a reused ComfyUI model.
    /// </summary>
    public async Task StopModelServiceAsync(CancellationToken cancellationToken = default)
    {
        if (HasPendingWork) throw new InvalidOperationException(UiLanguage.Pick("视频任务正在生成或排队，不能关闭模型。", "Video work is generating or queued, so the model cannot close."));
        if (_serviceManager is null)
        {
            ModelStatusChanged?.Invoke(new(ModelLifecycleState.Released));
            return;
        }

        await _serviceManager.StopIdleServiceAsync(cancellationToken);
        ModelStatusChanged?.Invoke(new(ModelLifecycleState.Released));
    }

    public async Task StartModelAsync(CancellationToken cancellationToken = default)
    {
        if (IsGenerating) throw new InvalidOperationException(UiLanguage.Pick("视频仍在生成，不能重复启动模型。", "Video is still generating, so the model cannot start again."));
        ModelStatusChanged?.Invoke(new(ModelLifecycleState.Starting));
        try
        {
            if (_prepareForVideoAsync is not null) await _prepareForVideoAsync(cancellationToken);
            EnsureClients();
            var started = await _serviceManager!.EnsureAvailableAsync(cancellationToken);
            ModelStatusChanged?.Invoke(new(started ? ModelLifecycleState.Ready : ModelLifecycleState.Reused));
        }
        catch (Exception error)
        {
            ModelStatusChanged?.Invoke(new(ModelLifecycleState.Failed, error.Message));
            throw;
        }
    }

    public async Task RefreshModelStatusAsync(CancellationToken cancellationToken = default)
    {
        try
        {
            EnsureClients();
            ModelStatusChanged?.Invoke(new(
                await _serviceManager!.IsHealthyAsync(cancellationToken)
                    ? ModelLifecycleState.Reused
                    : ModelLifecycleState.NotStarted));
        }
        catch (Exception error)
        {
            ModelStatusChanged?.Invoke(new(ModelLifecycleState.Failed, error.Message));
        }
    }

    public async Task ShutdownAsync(bool stopModel, bool detachRunningWork = false)
    {
        CloseWorkflowPanel();
        // Applying the expanded editor can post TextChanged just before shutdown.
        // Prevent it from rearming timers while the dispatcher drains after Close().
        if (detachRunningWork)
        {
            _detaching = true;
            _reviewStop.Cancel();
            _stopOnDetach = stopModel;
            _clipOperation?.Cancel();
            _drainQueue = false;
            _draftPersistTimer?.Stop();
        }
        CancelTrackProbe();
        _trackKey = "";
        _shotTimer?.Stop();
        _historyRetry?.Stop();
        StopCreationInspection();
        FlushActiveDraft();
        if (detachRunningWork)
            PersistRuntime(clearPromptId: stopModel);
        if (stopModel)
        {
            try
            {
                if (_job is not null && _client is not null && !_job.IsTerminal)
                    await _client.CancelAsync(_job.PromptId);
            }
            catch { }
        }
        _jobCts?.Cancel();
        if (stopModel && _serviceManager is null)
        {
            try { EnsureClients(); }
            catch { /* Invalid profile configuration must not block app exit. */ }
        }
        if (_serviceManager is not null)
        {
            if (stopModel)
                await _serviceManager.StopServiceAsync();
            await _serviceManager.DisposeAsync();
            _serviceManager = null;
        }
        _client?.Dispose();
        _client = null;
        _activeProfileId = null;
        _jobCts?.Dispose();
        _jobCts = null;
        if (stopModel) ModelStatusChanged?.Invoke(new(ModelLifecycleState.Released));
    }

    private void EnsureClients()
    {
        var profile = CurrentProfile;
        if (_serviceManager is not null && _client is not null && string.Equals(_activeProfileId, profile.Id, StringComparison.Ordinal))
            return;
        if (_serviceManager is not null || _client is not null)
            throw new InvalidOperationException(UiLanguage.Pick("视频模型档案已切换，请先释放旧模型后重试。", "The video model profile changed. Release the previous model before retrying."));
        if (string.IsNullOrWhiteSpace(_projectRoot)) throw new InvalidOperationException(UiLanguage.Pick("视频模型目录尚未初始化。", "Video model directory is not initialized."));
        // A missing workflow can be fixed on disk. Keep initialization retryable.
        var client = new ComfyUiWorkflowVideoClient(_projectRoot, profile);
        try { _serviceManager = new ComfyUiServiceManager(profile.Service, requiredNodeClasses: profile.RequiredNodeClasses); }
        catch { client.Dispose(); throw; }
        _client = client;
        _activeProfileId = profile.Id;
    }

    private VideoGenerationSettings CurrentSettings
        => _settingsProvider?.Invoke() ?? VideoGenerationSettings.SafeDefaults;

    private VideoModelProfile CurrentProfile
        => _profileProvider?.Invoke() ?? throw new InvalidOperationException(UiLanguage.Pick("视频模型档案尚未初始化。", "Video model profile is not initialized."));

    public async Task ResetProfileAsync(bool stopModel)
    {
        if (IsGenerating) throw new InvalidOperationException(UiLanguage.Pick("视频仍在生成，不能切换视频模型。", "Video is still generating, so the video model cannot change."));
        await ShutdownAsync(stopModel);
        ClearVideoPreview();
        RefreshRetryVideoPresentation();
        RefreshPresetSummary();
        RefreshMediaModeUi();
        await RestoreActiveSessionPreviewAsync();
    }

    public void RefreshPresetSummary()
    {
        var settings = CurrentSettings;
        var capabilities = CurrentProfile.Capabilities;
        ResetWorkflowSelection(settings);
        _populatingJobParameters = true;
        try
        {
            ConfigureJobNumberBox(VideoJobWidthBox, capabilities.MinimumDimension, capabilities.MaximumDimension, capabilities.DimensionStep, settings.Width);
            ConfigureJobNumberBox(VideoJobHeightBox, capabilities.MinimumDimension, capabilities.MaximumDimension, capabilities.DimensionStep, settings.Height);
            ConfigureJobNumberBox(VideoJobDurationBox, capabilities.MinimumDurationSeconds, capabilities.MaximumDurationSeconds, 1, settings.DurationSeconds);
            ConfigureJobNumberBox(VideoJobStepsBox, capabilities.MinimumSteps, capabilities.MaximumSteps, 1, settings.Steps);
            VideoJobSeedBox.Value = settings.Seed;
            VideoJobRandomSeedToggle.IsOn = settings.RandomSeed;
            VideoJobExtremeRealismLoraToggle.IsOn = settings.LoraEnabled;
            VideoJobExtremeRealismLoraStrengthBox.Value = settings.LoraStrength;
            SetJobLora(settings.LoraFileName);
        }
        finally
        {
            _populatingJobParameters = false;
        }
        UpdateJobParameterSummary();
        RefreshVisualAspectCards();
        PopulateGenerationPresets();
    }

    private static void ConfigureJobNumberBox(NumberBox box, int minimum, int maximum, int step, int value)
    {
        box.Minimum = minimum;
        box.Maximum = maximum;
        box.SmallChange = step;
        box.LargeChange = step;
        box.Value = value;
    }

    private NumberBox? _committingNumber;
    private string? PendingText(NumberBox box) => ReferenceEquals(box, _committingNumber) ? null : box.Text;

    private VideoGenerationOverrides ReadJobOverrides()
    {
        var supportsH3Lora = SupportsH3Lora;
        return new()
        {
            QualityMode = _qualityMode,
            Workflow = _activeWorkflow,
            AutomaticMedia = _automaticMedia ? true : null,
            AutomaticDuration = _automaticDuration,
            Width = SettingsNumberInput.Whole(PendingText(VideoJobWidthBox), VideoJobWidthBox.Value),
            Height = SettingsNumberInput.Whole(PendingText(VideoJobHeightBox), VideoJobHeightBox.Value),
            DurationSeconds = SettingsNumberInput.Whole(PendingText(VideoJobDurationBox), VideoJobDurationBox.Value),
            Steps = SettingsNumberInput.Whole(PendingText(VideoJobStepsBox), VideoJobStepsBox.Value),
            Seed = SettingsNumberInput.Whole(PendingText(VideoJobSeedBox), VideoJobSeedBox.Value),
            RandomSeed = VideoJobRandomSeedToggle.IsOn,
            LoraEnabled = supportsH3Lora && VideoJobExtremeRealismLoraToggle.IsOn,
            LoraFileName = supportsH3Lora ? _jobLoraFileName : null,
            LoraStrength = SettingsNumberInput.Decimal(
                PendingText(VideoJobExtremeRealismLoraStrengthBox),
                VideoJobExtremeRealismLoraStrengthBox.Value),
        };
    }

    private void PopulateGenerationPresets()
    {
        if (VideoGenerationPresetPicker is null || _profileProvider is null) return;
        // Rebuilding a ComboBox raises SelectionChanged. It is presentation only,
        // so never retain an ID from another video window or apply a preset here.
        _populatingJobParameters = true;
        try
        {
            VideoGenerationPresetPicker.Items.Clear();
            VideoGenerationPresetPicker.Items.Add(new ComboBoxItem { Content = UiLanguage.Pick("使用当前参数", "Use current parameters"), Tag = "" });
            foreach (var preset in _generationPresets.Where(item => item.ProfileId == CurrentProfile.Id))
                VideoGenerationPresetPicker.Items.Add(NamedOption(preset.Name, preset.Id));
            VideoGenerationPresetPicker.SelectedIndex = 0;
            DeleteVideoGenerationPresetButton.IsEnabled = false;
        }
        finally { _populatingJobParameters = false; }
    }

    private static ComboBoxItem NamedOption(string title, string id)
    {
        var option = new ComboBoxItem { Tag = id };
        WorkspaceLayoutMetrics.OptionText(option, title).MaxWidth = 320;
        return option;
    }

    private void VideoGenerationPresetPicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_populatingJobParameters || VideoGenerationPresetPicker.SelectedItem is not ComboBoxItem { Tag: string id } || string.IsNullOrEmpty(id))
        {
            if (DeleteVideoGenerationPresetButton is not null) DeleteVideoGenerationPresetButton.IsEnabled = false;
            return;
        }
        var preset = _generationPresets.FirstOrDefault(item => item.Id == id && item.ProfileId == CurrentProfile.Id);
        if (preset is null) return;
        ApplyJobOverrides(preset.Overrides);
        CaptureIntoSession(ActiveSession);
        PersistSessions();
        DeleteVideoGenerationPresetButton.IsEnabled = true;
    }

    private void ApplyJobOverrides(VideoGenerationOverrides overrides)
    {
        _populatingJobParameters = true;
        try
        {
            RestoreWorkflowDraft(overrides);
            var value = overrides.ApplyTo(CurrentSettings);
            VideoJobWidthBox.Value = value.Width;
            VideoJobHeightBox.Value = value.Height;
            VideoJobDurationBox.Value = value.DurationSeconds;
            VideoJobStepsBox.Value = value.Steps;
            VideoJobSeedBox.Value = value.Seed;
            VideoJobRandomSeedToggle.IsOn = value.RandomSeed;
            VideoJobExtremeRealismLoraToggle.IsOn = value.LoraEnabled;
            VideoJobExtremeRealismLoraStrengthBox.Value = value.LoraStrength;
            SetJobLora(value.LoraFileName);
        }
        finally { _populatingJobParameters = false; }
        UpdateJobParameterSummary();
        RefreshVisualAspectCards();
    }

    private async void SaveVideoGenerationPresetButton_Click(object sender, RoutedEventArgs e)
    {
        var nameBox = new TextBox { Name = "VideoGenerationPresetName", PlaceholderText = UiLanguage.Pick("例如 竖屏口播", "For example, vertical presenter"), MinWidth = 260 };
        AutomationProperties.SetAutomationId(nameBox, "VideoGenerationPresetName");
        var dialog = new ContentDialog
        {
            Tag = new FloatingPanel.Purpose("video-preset"),
            XamlRoot = XamlRoot, RequestedTheme = ActualTheme, Title = UiLanguage.Pick("保存视频参数预设", "Save video parameter preset"),
            Content = nameBox,
            PrimaryButtonText = UiLanguage.Pick("保存", "Save"), CloseButtonText = UiLanguage.Pick("取消", "Cancel"), DefaultButton = ContentDialogButton.Primary,
        };
        var profile = CurrentProfile.Id;
        void ValidateName()
        {
            var duplicate = _generationPresets.Any(item => item.ProfileId == profile
                && string.Equals(item.Name, nameBox.Text.Trim(), StringComparison.OrdinalIgnoreCase));
            dialog.IsPrimaryButtonEnabled = !string.IsNullOrWhiteSpace(nameBox.Text) && !duplicate;
            nameBox.Description = duplicate ? L("该模型已有同名预设，请换个名称。", "This model already has a preset with that name.") : null;
        }
        nameBox.TextChanged += (_, _) => ValidateName();
        ValidateName();
        if (await dialog.ShowAsync() != ContentDialogResult.Primary || profile != CurrentProfile.Id || dialog.Content is not TextBox { Text: var name }) return;
        name = name.Trim();
        if (string.IsNullOrWhiteSpace(name)) return;
        if (_generationPresets.Any(item => item.ProfileId == profile && string.Equals(item.Name, name, StringComparison.OrdinalIgnoreCase))) return;
        var saved = _generationPresets.ToList();
        saved.Add(new VideoGenerationPreset(Guid.NewGuid().ToString("N"), CurrentProfile.Id, name, ReadJobOverrides()));
        if (!TrySaveGenerationPresets(saved)) return;
        _generationPresets = saved;
        PopulateGenerationPresets();
    }

    private async void DeleteVideoGenerationPresetButton_Click(object sender, RoutedEventArgs e)
    {
        if (VideoGenerationPresetPicker.SelectedItem is not ComboBoxItem { Tag: string id } || string.IsNullOrEmpty(id)) return;
        var selected = _generationPresets.FirstOrDefault(item => item.Id == id && item.ProfileId == CurrentProfile.Id);
        if (selected is null || !await WorkspaceConfirmation.AskAsync(this, "ConfirmDeleteVideoPreset",
            L("删除参数预设？", "Delete preset?"), L($"将移除「{selected.Name}」，当前草稿的参数会保留。", $"Remove “{selected.Name}”. Current draft settings will remain."),
            L("删除预设", "Delete preset")) || selected.ProfileId != CurrentProfile.Id) return;
        var saved = _generationPresets.Where(item => item.Id != id || item.ProfileId != CurrentProfile.Id).ToList();
        if (!TrySaveGenerationPresets(saved)) return;
        _generationPresets = saved;
        PopulateGenerationPresets();
    }

    private bool TrySaveGenerationPresets(IReadOnlyList<VideoGenerationPreset> presets)
    {
        try
        {
            _generationPresetStore?.Save(presets);
            return true;
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            ShowWorkspaceNotice(UiLanguage.IsEnglish ? $"Could not save parameter preset: {error.Message}" : $"参数预设未能保存：{error.Message}");
            return false;
        }
    }

    private void UpdateJobParameterSummary()
    {
        if (_settingsProvider is null || _profileProvider is null) return;
        var settings = ReadJobOverrides().ApplyTo(CurrentSettings);
        // Same meta style as chat "上下文 / 输出上限": compact values only, no extra labels.
        VideoPresetText.Text = $"{settings.Width} × {settings.Height}";
        if (_clipSeconds <= 0) UpdatePreviewMetric(settings.DurationSeconds);
        VideoDurationSummaryText.Text = L($"{settings.DurationSeconds} 秒", $"{settings.DurationSeconds} sec");
        UpdateParameterLabels();
        SyncDraftChoices();
        ScheduleShotPreview();
    }

    private void VideoJobParameter_ValueChanged(NumberBox sender, NumberBoxValueChangedEventArgs args)
    {
        if (_populatingJobParameters) return;
        if (sender == VideoJobDurationBox) _automaticDuration = false;
        if (sender == VideoJobWidthBox || sender == VideoJobHeightBox || sender == VideoJobStepsBox) _qualityMode = VideoQuality.Manual;
        // WinUI raises ValueChanged before updating NumberBox.Text. Commit the new
        // value for this field while keeping uncommitted text in the other fields.
        _committingNumber = sender;
        try { MarkJobParametersEdited(); }
        finally { _committingNumber = null; }
    }

    private void VideoJobRandomSeedToggle_Toggled(object sender, RoutedEventArgs e)
    {
        if (!_populatingJobParameters) MarkJobParametersEdited();
    }

    private void VideoJobExtremeRealismLoraToggle_Toggled(object sender, RoutedEventArgs e)
    {
        UpdateExtremeRealismLoraUi();
        if (!_populatingJobParameters) MarkJobParametersEdited();
    }

    private void VideoJobExtremeRealismLoraStrengthBox_ValueChanged(NumberBox sender, NumberBoxValueChangedEventArgs args)
    {
        if (!_populatingJobParameters) MarkJobParametersEdited();
    }

    private void MarkJobParametersEdited()
    {
        UpdateJobParameterSummary();
        RefreshVisualAspectCards();
        if (VideoGenerationPresetPicker is not null)
        {
            _populatingJobParameters = true;
            try { VideoGenerationPresetPicker.SelectedIndex = 0; }
            finally { _populatingJobParameters = false; }
        }
        if (_sessions.Sessions.Count == 0 || _applyingSession) return;
        CaptureIntoSession(ActiveSession);
        PersistSessions();
        ScheduleShotPreview();
    }

    private void UpdateExtremeRealismLoraUi()
    {
        VideoLoraEdit.Visibility = VideoJobExtremeRealismLoraToggle.Visibility = SupportsH3Lora ? Visibility.Visible : Visibility.Collapsed;
        if (SupportsH3Lora) UpdateLoraName();
        VideoJobExtremeRealismLoraStrengthBox.Visibility = SupportsH3Lora ? Visibility.Visible : Visibility.Collapsed;
        VideoJobExtremeRealismLoraStrengthBox.IsEnabled = SupportsH3Lora && VideoJobExtremeRealismLoraToggle.IsOn;
    }

    private bool SupportsH3Lora => _profileProvider is not null && CurrentProfile.SupportsH3Lora;

    private void ResetVideoJobParametersButton_Click(object sender, RoutedEventArgs e)
    {
        RefreshPresetSummary();
        MarkJobParametersEdited();
    }

    private void VideoJobParametersToggle_Click(object sender, RoutedEventArgs e)
        => SetJobParametersExpanded(VideoJobParametersDetails.Visibility != Visibility.Visible);

    private void CloseVideoJobParametersButton_Click(object sender, RoutedEventArgs e)
        => SetJobParametersExpanded(false);

    private void VideoJobParametersPane_KeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key != VirtualKey.Escape) return;
        e.Handled = true;
        if (VideoLoraEditor.Visibility == Visibility.Visible) CloseLoraEditor();
        else SetJobParametersExpanded(false);
    }

    private void SetJobParametersExpanded(bool expanded, bool focus = true)
    {
        VideoLoraEditor.Visibility = Visibility.Collapsed;
        if (expanded)
        {
            if (WatchingClip) ShowClipEditor(focus: false);
            RefreshLoraFiles();
        }
        VideoJobParametersDetails.Visibility = expanded ? Visibility.Visible : Visibility.Collapsed;
        VideoJobParametersChevron.Glyph = expanded ? "\uE76B" : "\uE76C";
        AutomationProperties.SetName(VideoJobParametersToggle, expanded
            ? UiLanguage.Pick("收起本次生成参数", "Collapse generation parameters")
            : UiLanguage.Pick("展开本次生成参数", "Expand generation parameters"));
        ArrangeVideoJobParameters();
        UpdateLandingTail();
        UpdatePromptLayout();
        if (!focus) return;
        void FocusPane()
        {
            if (expanded != EditingParameters) return;
            (expanded ? CloseVideoJobParametersButton : VideoJobParametersToggle).Focus(FocusState.Programmatic);
        }
        FocusPane();
        DispatcherQueue.TryEnqueue(FocusPane);
    }

    private void FocusMediaInput(VideoMediaValidationIssue issue)
    {
        Control? target = issue.Target switch
        {
            VideoMediaValidationTarget.FirstFrame => PickFirstFrameButton,
            VideoMediaValidationTarget.LastFrame => PickLastFrameButton,
            VideoMediaValidationTarget.ReferenceMedia => _referenceMediaControls.FirstOrDefault(entry => entry.Path is null).Button,
            VideoMediaValidationTarget.ReferenceImage => ReferenceButton("image"),
            VideoMediaValidationTarget.ReferenceVideo => ReferenceButton("video"),
            VideoMediaValidationTarget.ReferenceAudio => ReferenceButton("audio"),
            _ => VideoConditioningModeBox
        };
        if (target?.Focus(FocusState.Programmatic) != true)
            VideoConditioningModeBox.Focus(FocusState.Programmatic);

        Button? ReferenceButton(string kind) => _referenceMediaControls.FirstOrDefault(entry =>
            entry.Kind == kind && (issue.ReferencePath is null ||
                string.Equals(entry.Path, issue.ReferencePath, StringComparison.OrdinalIgnoreCase))).Button;
    }

    private void ArrangeVideoJobParameters()
    {
        var split = IsVideoStudioSplitLayout;
        Grid.SetColumn(VideoJobParametersDetails, split ? 1 : 0);
        Grid.SetColumnSpan(VideoJobParametersDetails, split ? 1 : 2);
        Grid.SetRowSpan(VideoJobParametersDetails, split ? 1 : 4);
        VideoContentHost.Visibility = EditingParameters && !split ? Visibility.Collapsed : Visibility.Visible;
        VideoComposerSurface.Visibility = EditingParameters || WatchingClip ? Visibility.Collapsed : Visibility.Visible;
        VideoInputResizeBar.Visibility = StudioControls || EditingParameters || WatchingClip ? Visibility.Collapsed : Visibility.Visible;
        if (EditingParameters || WatchingClip) VideoLandingTailRow.Height = new GridLength(0);
    }

    private void UpdatePromptLayout()
    {
        if (IsVideoStudioSplitLayout)
        {
            VideoPromptInput.ClearValue(FrameworkElement.HeightProperty);
            VideoPromptInput.MaxHeight = double.PositiveInfinity;
            return;
        }
        if (StackedStudio)
        {
            VideoPromptInput.MaxHeight = VideoPromptInput.Height =
                Math.Clamp(VideoLayoutRoot.ActualHeight - 475, 42, 94);
            return;
        }
        var protectPreview = UseNarrowVideoComposer();
        VideoPromptInput.MaxHeight = protectPreview ? NarrowAutomaticPromptMaximumHeight : 188;
        if (HasAppliedTemplate) return;
        ComposerTextBoxLayout.Apply(
            VideoPromptInput,
            ActualHeight,
            VideoJobParametersDetails.Visibility == Visibility.Visible);
        var maximumForPreview = MaximumPromptHeightForPreview();
        if (protectPreview && VideoPromptInput.Height > maximumForPreview)
        {
            VideoPromptInput.Height = maximumForPreview;
            ScrollViewer.SetVerticalScrollBarVisibility(VideoPromptInput, ScrollBarVisibility.Auto);
        }
    }

    private void SetGenerating(bool generating)
    {
        IsGenerating = generating;
        if (generating)
        {
            _jobCts?.Dispose();
            _jobCts = new CancellationTokenSource();
            StartElapsedTicker();
        }
        else
        {
            StopElapsedTicker();
        }
        RefreshGeneratingUi();
    }

    private void StartElapsedTicker()
    {
        _elapsedTicker ??= DispatcherQueue.CreateTimer();
        _elapsedTicker.Interval = TimeSpan.FromSeconds(1);
        _elapsedTicker.IsRepeating = true;
        _elapsedTicker.Tick -= ElapsedTicker_Tick;
        _elapsedTicker.Tick += ElapsedTicker_Tick;
        _elapsedTicker.Start();
    }

    private void StopElapsedTicker()
    {
        if (_elapsedTicker is null) return;
        _elapsedTicker.Stop();
        _elapsedTicker.Tick -= ElapsedTicker_Tick;
    }

    private void ElapsedTicker_Tick(Microsoft.UI.Dispatching.DispatcherQueueTimer sender, object args)
    {
        ObserveResources();
        if (!IsActiveSessionGenerating || !_elapsed.IsRunning) return;
        if (_lastProgressObservation is { } observation)
            ApplyProgressUi(observation with { Elapsed = DisplayElapsed });
    }

    private string? _backgroundNotice;

    internal void ShowBackgroundNotice()
    {
        if (!HasRunningJob || IsActiveSessionGenerating || IsActiveSessionQueued
            || (!string.IsNullOrWhiteSpace(VideoJobStatus.Text) && VideoJobStatus.Text != _idleStatus)
            || _idleStatus != UiLanguage.Pick("就绪", "Ready")) return;
        _backgroundNotice = _cancelOnReceipt
            ? UiLanguage.Pick("上一项视频正在取消，新任务会排队。", "Cancelling the previous video. New tasks will queue.")
            : UiLanguage.Pick("上一项视频仍在生成，新任务会排队。", "Another video is still generating. New tasks will queue.");
        ShowWorkspaceNotice(_backgroundNotice);
    }

    private void RefreshGeneratingUi()
    {
        var generating = IsActiveSessionGenerating;
        var queued = IsActiveSessionQueued;
        var occupied = HasRunningJob && !generating;
        if (!occupied && _backgroundNotice is not null)
        {
            if (VideoJobStatus.Text == _backgroundNotice) VideoJobStatus.Text = _idleStatus;
            _backgroundNotice = null;
        }
        StartVideoButton.IsEnabled = !_preparingTake && _clipOperation is null;
        CancelVideoButton.IsEnabled = generating && !_cancelOnReceipt || queued;
        VideoPromptInput.IsEnabled = true;
        ExpandVideoInputButton.IsEnabled = true;
        VideoConditioningModeBox.IsEnabled = true;
        PickFirstFrameButton.IsEnabled = true;
        ClearFirstFrameButton.IsEnabled = true;
        PickLastFrameButton.IsEnabled = true;
        ClearLastFrameButton.IsEnabled = true;
        ReferenceMediaHost.IsHitTestVisible = true;
        if (generating)
        {
            VideoJobProgress.Maximum = 100;
            if (_lastProgressObservation is null)
            {
                VideoJobProgress.IsIndeterminate = true;
                VideoJobProgress.Value = 0;
                VideoJobPercentText.Text = "0%";
                VideoJobPercentText.Visibility = Visibility.Visible;
            }
        }
        else
        {
            VideoJobProgress.IsIndeterminate = false;
            VideoJobPercentText.Visibility = Visibility.Collapsed;
        }
        VideoJobProgress.Visibility = generating ? Visibility.Visible : Visibility.Collapsed;
        VideoJobActivityRing.IsActive = generating;
        VideoJobActivityRing.Visibility = generating ? Visibility.Visible : Visibility.Collapsed;
        CancelVideoButton.Visibility = generating ? Visibility.Visible : Visibility.Collapsed;
        if (queued)
            CancelVideoButton.Visibility = Visibility.Visible;
        if (generating || occupied || queued)
        {
            RetryVideoButton.Visibility = Visibility.Collapsed;
            ResumeVideoButton.Visibility = Visibility.Collapsed;
        }
        UpdateVideoResultPresentation();
        UpdateVideoIntroductionVisibility();
        UpdateOpenOutputButtonState();
        UpdateVideoWorkspaceChrome();
    }

    /// <summary>
    /// Merge multi-source progress into status text and the determinate/indeterminate bar.
    /// Adapter-agnostic: new models only need to fill <see cref="VideoProgressObservation"/>.
    /// </summary>
    private void ApplyProgressUi(VideoProgressObservation observation, bool updateStatusText = true)
    {
        if (!IsActiveSessionGenerating) return;
        _lastProgressObservation = observation;
        var estimate = VideoProgressEstimator.Estimate(observation);
        if (updateStatusText)
        {
            var text = VideoProgressEstimator.FormatLiveStatus(
                StatusLabel(observation.Status),
                estimate,
                observation.Elapsed);
            if (IsActiveSessionQueued)
                text += UiLanguage.Pick("  下个视频已排队", "  Next video queued");
            VideoJobStatus.Text = FilmProgressText(text);
        }

        if (!IsGenerating) return;

        var percent = VideoProgressEstimator.FormatPercent(estimate);
        VideoJobPercentText.Text = percent;
        VideoJobPercentText.Visibility = string.IsNullOrWhiteSpace(percent) ? Visibility.Collapsed : Visibility.Visible;
        var fraction = estimate.Fraction ?? 0;
        if (estimate.HasDeterminateProgress
            && estimate.Source is not VideoProgressSource.Phase
            && fraction > 0)
        {
            VideoJobProgress.IsIndeterminate = false;
            VideoJobProgress.Maximum = 100;
            VideoJobProgress.Value = Math.Clamp(fraction * 100, 0, 100);
        }
        else
        {
            // Phase-only / unknown: pulse the bar instead of pinning a fake 5%.
            VideoJobProgress.IsIndeterminate = true;
        }
    }

    private void RefreshResumeUi()
    {
        if (_restoreQueued && !IsGenerating)
        {
            RetryVideoButton.Visibility = Visibility.Collapsed;
            ResumeVideoButton.Content = UiLanguage.Pick("重新连接","Reconnect");
            ResumeVideoButton.Visibility = Visibility.Visible;
            UpdateVideoWorkspaceChrome();
            return;
        }
        if (!IsGenerating && !IsActiveSessionQueued && _sessions.Sessions.Count > 0 && ActiveSession.PendingFilm?.Film is { } film)
        {
            RetryVideoButton.Visibility = Visibility.Collapsed;
            ResumeVideoButton.Visibility = Visibility.Visible;
            ResumeVideoButton.Content = film.Next < 0 ? UiLanguage.Pick("继续合成", "Finish film") : UiLanguage.Pick("继续拍摄", "Resume film");
            if (string.IsNullOrWhiteSpace(_fullError))
            {
                VideoJobStatus.Text = film.Next < 0 ? UiLanguage.Pick("镜头已备齐，可继续合成。", "All shots are ready to join.")
                    : UiLanguage.Pick($"可从第 {film.Next+1}/{film.Scenes.Length} 镜继续。", $"Resume at shot {film.Next+1}/{film.Scenes.Length}.");
                VideoJobStatus.Visibility = Visibility.Visible;
            }
            UpdateVideoWorkspaceChrome();
            return;
        }
        ResumeVideoButton.Content = UiLanguage.Pick("继续生成", "Resume");
        var checkpoint = GetResumableCheckpointForActiveSession();
        var canResume = !IsGenerating && checkpoint is not null;
        ResumeVideoButton.Visibility = canResume ? Visibility.Visible : Visibility.Collapsed;
        if (canResume && string.IsNullOrWhiteSpace(_fullError))
        {
            VideoJobStatus.Text = UiLanguage.IsEnglish
                ? $"Previous task can resume: {checkpoint!.CompletedSteps}/{checkpoint.Steps} steps completed"
                : $"可继续上次任务：已完成 {checkpoint!.CompletedSteps}/{checkpoint.Steps} 步";
            VideoJobStatus.Visibility = Visibility.Visible;
        }
        UpdateVideoWorkspaceChrome();
    }

    // The checkpoint file is global, while a video window is not.  Centralizing this gate keeps
    // its display and click path bound to the active session, so an old session can never surface
    // a misleading "continue" action in the currently selected window.
    private VideoGenerationCheckpoint? GetResumableCheckpointForActiveSession()
    {
        var checkpoint = VideoRetryPresentation.UsesH3NestedTensor(CurrentProfile)
            ? RefreshH3CheckpointFromDisk(_sessions.Active.Id, "ready_to_resume")
            : _checkpointStore?.Load();
        if (checkpoint is not { CanResume: true }
            || !string.Equals(checkpoint.ProfileId, CurrentProfile.Id, StringComparison.Ordinal))
            return null;
        if (!VideoRetryPresentation.UsesH3NestedTensor(CurrentProfile))
            return checkpoint;
        if (checkpoint is not { CheckpointFormat: VideoGenerationCheckpoint.H3NestedTensorFormat, RunId: not null, SessionId: not null }
            || !H3CheckpointWorkflowBuilder.IsValidRunId(checkpoint.RunId)
            || !string.Equals(checkpoint.SessionId, _sessions.Active.Id, StringComparison.Ordinal)
            || !File.Exists(H3CheckpointWorkflowBuilder.PathFor(
                CurrentProfile.Service.OutputDirectory, checkpoint.RunId, checkpoint.CompletedSteps)))
            return null;
        return checkpoint;
    }

    private VideoGenerationCheckpoint? RefreshH3CheckpointFromDisk(string sessionId, string statusWhenAdvanced)
    {
        var checkpoint = _checkpointStore?.Load();
        var profile = CurrentProfileOrNull();
        if (checkpoint is not { CheckpointFormat: VideoGenerationCheckpoint.H3NestedTensorFormat, RunId: not null, SessionId: not null }
            || !VideoRetryPresentation.UsesH3NestedTensor(profile)
            || profile is null
            || !string.Equals(checkpoint.ProfileId, profile.Id, StringComparison.Ordinal)
            || !string.Equals(checkpoint.SessionId, sessionId, StringComparison.Ordinal))
            return null;
        var refreshed = H3CheckpointWorkflowBuilder.DiscoverLatestBoundary(
            checkpoint, profile.Service.OutputDirectory, statusWhenAdvanced);
        if (refreshed != checkpoint)
            _checkpointStore?.Save(refreshed);
        return refreshed;
    }

    private async Task<bool> LoadVideoPreviewAsync(string output, string sessionId)
    {
        var loadVersion = ++_previewLoadVersion;
        var file = await StorageFile.GetFileFromPathAsync(output);
        var properties = await file.Properties.GetVideoPropertiesAsync();
        if (loadVersion != _previewLoadVersion
            || !string.Equals(sessionId, _sessions.Active.Id, StringComparison.Ordinal))
            return false;

        if (properties.Width == 0 || properties.Height == 0 || properties.Duration <= TimeSpan.Zero)
            throw new InvalidDataException(InvalidOutput);
        _mediaWidth = properties.Width;
        _mediaHeight = properties.Height;
        _clipSeconds = properties.Duration.TotalSeconds;
        DetachPreviewPlayer();
        VideoPreview.Source = MediaSource.CreateFromStorageFile(file);
        AttachPreviewPlayer();
        VideoPreviewFrame.Visibility = Visibility.Visible;
        VideoPreview.Visibility = Visibility.Visible;
        _previewOutputPath = output;
        SetPreviewTimelineVisible(true);
        ApplyVideoStudioLayout();
        ScheduleStudioLayout();
        UpdateVideoPreviewLayout();
        if (ActiveSession.SelectedVersion is { } selected && selected.OutputPath == output)
            BeginReview(ActiveSession,selected);
        UpdatePromptModeHints();
        ScheduleShotPreview();
        UpdateVideoResultPresentation();
        UpdateVideoIntroductionVisibility();
        UpdateOpenOutputButtonState();
        return true;
    }

    private async Task RestoreActiveSessionPreviewAsync()
    {
        if (_sessions.Sessions.Count == 0) return;
        var sessionId = _sessions.Active.Id;
        var preview = VideoPreviewHistory.ResolveSessionPreview(_sessions.Active.LastOutputPath, null);
        if (preview is null || IsActiveSessionGenerating) return;
        await TryOpenVersionAsync(preview, sessionId);
        if (IsViewingSession(sessionId) && _previewOutputPath == preview
            && (string.IsNullOrWhiteSpace(VideoJobStatus.Text) || VideoJobStatus.Text == _idleStatus))
            VideoJobStatus.Text = UiLanguage.IsEnglish
                ? $"Workspace output  {Path.GetFileName(preview)}"
                : $"窗口成片  {Path.GetFileName(preview)}";
    }

    private void ClearVideoPreview()
    {
        _previewLoadVersion++;
        DetachPreviewPlayer();
        VideoPreview.Source = null;
        VideoPreview.Visibility = Visibility.Collapsed;
        VideoPreviewFrame.Visibility = Visibility.Collapsed;
        VideoResultSummary.Visibility = Visibility.Collapsed;
        _previewOutputPath = null;
        _clipSeconds = 0;
        _mediaWidth = 0;
        _mediaHeight = 0;
        SetPreviewTimelineVisible(false);
        ScheduleStudioLayout();
        UpdateVideoIntroductionVisibility();
        UpdateOpenOutputButtonState();
        UpdateVideoWorkspaceChrome();
    }

    private void UpdateVideoIntroductionVisibility()
    {
        if (VideoIntroduction is null) return;
        var showIntroduction = string.IsNullOrWhiteSpace(_previewOutputPath) && !HasMissingSessionOutput
            && !IsActiveSessionGenerating
            && !IsActiveSessionQueued;
        VideoIntroduction.Visibility = showIntroduction ? Visibility.Visible : Visibility.Collapsed;
        UpdateLandingTail();
    }

    private void UpdateVideoWorkspaceChrome()
    {
        if (VideoTaskStatusSurface is null || VideoPreviewCaption is null) return;
        var session = _sessions.Sessions.Count == 0 ? null : _sessions.Active;
        var hasLiveWork = IsActiveSessionGenerating || IsActiveSessionQueued || !string.IsNullOrWhiteSpace(_fullError);
        var hasRecoveryAction = ResumeVideoButton.Visibility == Visibility.Visible
            || RetryVideoButton.Visibility == Visibility.Visible
            || RelocateVideoOutputButton.Visibility == Visibility.Visible;
        var hasStatusNotice = VideoJobStatus.Visibility == Visibility.Visible
            && !string.IsNullOrWhiteSpace(VideoJobStatus.Text)
            && !string.Equals(VideoJobStatus.Text, UiLanguage.Pick("就绪", "Ready"), StringComparison.Ordinal);
        var hasOutputPresentation = !string.IsNullOrWhiteSpace(_previewOutputPath)
            || session?.SelectedVersion is not null;

        var completion = HasClip && (VideoJobStatus.Text.StartsWith("生成完成", StringComparison.Ordinal)
            || VideoJobStatus.Text.StartsWith("Generation complete", StringComparison.OrdinalIgnoreCase));
        VideoTaskStatusSurface.Visibility = hasLiveWork || hasRecoveryAction || hasStatusNotice && !completion
            ? Visibility.Visible
            : Visibility.Collapsed;
        UpdateVideoPreviewCaption(hasOutputPresentation);
    }

    private void UpdateVideoResultPresentation()
    {
        var hasHistory = _sessions.Sessions.Count > 0 && _sessions.Active.SelectedVersion is not null;
        if (string.IsNullOrWhiteSpace(_previewOutputPath) && !hasHistory)
        {
            VideoResultSummary.Visibility = Visibility.Collapsed;
            UpdateVideoWorkspaceChrome();
            return;
        }
        RefreshVersionActions();

        VideoResultSummary.Visibility = Visibility.Visible;
        VideoResultNameText.Text = Path.GetFileName(_previewOutputPath);
        var dimensions = _mediaWidth > 0 && _mediaHeight > 0
            ? $"{_mediaWidth} × {_mediaHeight}"
            : UiLanguage.Pick("本地成片", "Local output");
        VideoResultDetailText.Text = IsActiveSessionGenerating
            ? UiLanguage.IsEnglish ? $"{dimensions}  Generating new segment" : $"{dimensions}　正在生成新片段"
            : IsActiveSessionQueued
                ? UiLanguage.IsEnglish ? $"{dimensions}  New task queued" : $"{dimensions}　新任务排队中"
                : dimensions;
        ShowVersionDetail();
        UpdateVideoResultLayout();
        UpdateVideoWorkspaceChrome();
    }

    private void UpdateVideoPreviewCaption(bool hasOutput)
    {
        // The result card already shows the clip metadata. On short canvases
        // give the player that space and keep both playback controls usable.
        var shortPlayer = _mediaHeight > 0 && VideoPreviewRegion.ActualHeight < 240;
        VideoPreviewCaption.Visibility = !shortPlayer && (StudioControls
            || hasOutput && RelocateVideoOutputButton.Visibility != Visibility.Visible
            || IsActiveSessionGenerating || IsActiveSessionQueued)
            ? Visibility.Visible : Visibility.Collapsed;
    }

    private void VideoPreviewRegion_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        UpdateVideoPreviewCaption(!string.IsNullOrWhiteSpace(_previewOutputPath)
            || _sessions.Sessions.Count > 0 && _sessions.Active.SelectedVersion is not null);
        UpdateStudioAspectFrame(VideoStudioEmptyPreview.Visibility == Visibility.Visible);
    }

    private void VideoStudioCompositionHost_SizeChanged(object sender, SizeChangedEventArgs e)
        => UpdateStudioAspectFrame(VideoStudioEmptyPreview.Visibility == Visibility.Visible);

    private void VideoPreviewViewport_SizeChanged(object sender, SizeChangedEventArgs e)
        => UpdateVideoPreviewLayout();

    private void VideoLayoutRoot_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        ApplyVideoStudioLayout();
        UpdateLandingTail();
        UpdateVideoResultLayout();
    }

    internal WorkspaceIntroduction Introduction => VideoIntroduction;

    private void UpdateLandingTail()
    {
        if (VideoComposerSurface is null) return;
        UpdateStudioPreviewPresentation();
        if (StudioControls || WatchingClip || EditingParameters)
        {
            VideoLandingTailRow.Height = new GridLength(0);
            VideoInputResizeBar.ShowReset(false);
            Introduction.MaxWidth = double.PositiveInfinity;
            VideoComposerSurface.MaxWidth = double.PositiveInfinity;
            return;
        }
        bool landing = Introduction.Visibility == Visibility.Visible;
        VideoInputResizeBar.ShowReset(!landing || _sharedComposerHeight.HasValue);
        var columnWidth = WorkspaceLayoutMetrics.LandingColumnWidth(VideoLayoutRoot.ActualWidth);
        Introduction.MaxWidth = landing ? columnWidth : double.PositiveInfinity;
        VideoComposerSurface.MaxWidth = VideoInputResizeBar.MaxWidth = landing ? columnWidth : double.PositiveInfinity;
        WorkspaceIntroduction.ArrangeTail(
            VideoLandingTailRow,
            landing && VideoJobParametersDetails.Visibility != Visibility.Visible,
            VideoLayoutRoot.ActualHeight - VideoLayoutRoot.RowDefinitions[4].ActualHeight,
            VideoComposerSurface,
            manualCardHeight: _sharedComposerHeight,
            naturalCardHeight: WorkspaceLayoutMetrics.ComposerNaturalCardHeight(VideoComposerSurface, VideoComposerGrid),
            minimumContentHeight: WorkspaceLayoutMetrics.MinimumLandingContentHeight);
    }

    private void UpdateVideoPreviewLayout()
    {
        VideoPreviewSizeButton.Visibility = _mediaWidth > 0 && _mediaHeight > 0 ? Visibility.Visible : Visibility.Collapsed;
        UpdatePreviewSizeAction();
        var padding = VideoPreviewFrame.Padding;
        var border = VideoPreviewFrame.BorderThickness;
        var insetX = padding.Left + padding.Right + border.Left + border.Right;
        var insetY = padding.Top + padding.Bottom + border.Top + border.Bottom;
        var scale = XamlRoot?.RasterizationScale ?? 1d;
        var size = _previewActualSize
            ? new VideoPreviewSize(_mediaWidth / scale, _mediaHeight / scale)
            : VideoPreviewLayout.Fit(VideoPreviewViewport.ActualWidth - insetX,
                VideoPreviewViewport.ActualHeight - insetY, _mediaWidth, _mediaHeight);
        VideoPreviewFrame.Width = size.Width + insetX;
        VideoPreviewFrame.Height = size.Height + insetY;
    }

    private async void VideoPromptInput_PreviewKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (sender is not TextBox input) return;
        var shift = InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Shift)
            .HasFlag(CoreVirtualKeyStates.Down);

        if (IsMentionListOpen())
        {
            if (e.Key == VirtualKey.Escape)
            {
                e.Handled = true;
                HideMentionPopup();
                return;
            }
            if (e.Key is VirtualKey.Down or VirtualKey.Up)
            {
                e.Handled = true;
                MoveMentionSelection(e.Key == VirtualKey.Down ? 1 : -1);
                return;
            }
            if (e.Key is VirtualKey.Enter or VirtualKey.Tab)
            {
                e.Handled = true;
                InsertSelectedMention();
                return;
            }
        }

        if (!shift && e.Key is VirtualKey.Up or VirtualKey.Down
            && !InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Control).HasFlag(CoreVirtualKeyStates.Down)
            && !InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Menu).HasFlag(CoreVirtualKeyStates.Down)
            && ComposerTextBoxLayout.CanRecall(input))
        {
            e.Handled = true;
            var recalled = e.Key == VirtualKey.Up
                ? _promptHistory.Previous(input.Text)
                : _promptHistory.Next(input.Text);
            input.Text = recalled;
            input.SelectionStart = input.Text.Length;
            return;
        }

        if (ChatInteractionPolicy.ResolveEnter(e.Key == VirtualKey.Enter, shift,
            InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Control).HasFlag(CoreVirtualKeyStates.Down),
            _readingLayout.Workspaces.VideoCtrlEnter) != ComposerKeyAction.Send)
            return;
        e.Handled = true;
        await StartVideoAsync();
    }

    private void ExpandVideoInputButton_Click(object sender, RoutedEventArgs e)
        => OpenVideoPromptEditor();

    internal TextBox? EditablePrompt => HasAppliedTemplate ? null : VideoPromptInput;
    internal void FocusPrompt() => (HasAppliedTemplate ? ExtraActionBox : VideoPromptInput).Focus(FocusState.Programmatic);

    private void OpenVideoPromptEditor()
        => ExpandedTextRequested?.Invoke(
            HasAppliedTemplate
                ? UiLanguage.Pick("查看并修改完整提示词", "View and edit full prompt")
                : UiLanguage.Pick("编辑视频提示词", "Edit video prompt"),
            HasAppliedTemplate ? CurrentAssembledPrompt() : (VideoPromptInput.Text ?? ""),
            false);

    internal void ApplyExpandedPrompt(string text)
    {
        if (HasAppliedTemplate)
        {
            text = text.ReplaceLineEndings("\n");
            if (text == CurrentAssembledPrompt()) return;
            _assembledOverride = text;
            UpdateAssembledOverrideHint();
            ScheduleShotPreview();
            FlushActiveDraft();
            return;
        }
        VideoPromptInput.Text = text;
    }

    internal async Task GenerateFromExpandedPromptAsync(string text)
    {
        ApplyExpandedPrompt(text);
        await StartVideoAsync(reviewedCamera: true);
    }

    private void SetVideoError(string? error, bool setupNeeded = false)
    {
        _fullError = string.IsNullOrWhiteSpace(error) ? null : error;
        RefreshRetryVideoPresentation();
        VideoErrorDetailsButton.Visibility = _fullError is null ? Visibility.Collapsed : Visibility.Visible;
        ConfigureVideoModelButton.Visibility = setupNeeded
            ? Visibility.Visible
            : Visibility.Collapsed;
        if (_fullError is not null)
        {
            VideoJobStatus.Visibility = Visibility.Visible;
            VideoJobStatus.Text = VideoErrorPresentation.Summarize(_fullError);
        }
        RetryVideoButton.Visibility = !IsGenerating && _fullError is not null ? Visibility.Visible : Visibility.Collapsed;
        UpdateVideoWorkspaceChrome();
    }

    private void RefreshRetryVideoPresentation()
    {
        var profile = CurrentProfileOrNull();
        var restarts = VideoRetryPresentation.RestartsFromFirstStep(profile);
        if (!UiLanguage.IsEnglish)
        {
            RetryVideoButton.Content = VideoRetryPresentation.Label(profile);
            AutomationProperties.SetName(RetryVideoButton, VideoRetryPresentation.AutomationName(profile));
            ToolTipService.SetToolTip(RetryVideoButton, VideoRetryPresentation.ToolTip(profile));
            return;
        }

        RetryVideoButton.Content = restarts ? "Generate again" : "Retry";
        AutomationProperties.SetName(RetryVideoButton, restarts
            ? "Generate video again from step 1"
            : "Retry video generation after failure");
        ToolTipService.SetToolTip(RetryVideoButton, restarts
            ? "This workflow cannot resume from an intermediate step, so it will generate again from step 1."
            : "Retry video generation. Use Continue previous for resumable tasks.");
    }

    private void VideoErrorDetailsButton_Click(object sender, RoutedEventArgs e)
        => ExpandedTextRequested?.Invoke(UiLanguage.Pick("视频生成错误", "Video generation error"), _fullError ?? VideoJobStatus.Text, true);

    private void ConfigureVideoModelButton_Click(object sender, RoutedEventArgs e)
        => VideoSetupRequested?.Invoke(this, EventArgs.Empty);

    private static string NormalizeIdleStatus(string? text)
        => text?.Replace('\n', ' ').Replace('\r', ' ').Trim() ?? "";

    private static string? StatusForStorage(string? displayStatus, string? outputPath, string? error)
    {
        if (!string.IsNullOrWhiteSpace(error)) return FailedStatus;
        var value = displayStatus?.Trim();
        if (string.IsNullOrWhiteSpace(value)) return null;
        if (!string.IsNullOrWhiteSpace(outputPath)
            && (value.StartsWith("生成完成", StringComparison.Ordinal)
                || value.StartsWith("Generation complete", StringComparison.Ordinal)))
            return CompletedStatus;
        if (value is "任务完成，但 ComfyUI 未返回可用的本地视频路径。"
            or "Task completed, but ComfyUI did not return a usable local video path.")
            return CompletedWithoutOutputStatus;
        if (value is "已取消" or "Cancelled") return CancelledStatus;
        if (value is "已取消排队" or "Queue entry cancelled") return QueueCancelledStatus;
        return value is "等待执行" or "Pending" ? "pending"
            : value is "正在生成" or "Generating" ? "in_progress"
            : value is "生成完成" or "Generation complete" ? CompletedStatus
            : value is "生成失败" or "Generation failed" ? FailedStatus
            : null;
    }

    private static string DisplaySessionStatus(string? storedStatus, string? outputPath, string? error)
    {
        if (string.IsNullOrWhiteSpace(storedStatus)) return string.Empty;
        // Old versions stored the rendered Chinese/English result text. Recognize only the
        // former product strings here; all other values remain literal user/external content.
        storedStatus = StatusForStorage(storedStatus, outputPath, error) ?? storedStatus;
        if (storedStatus.StartsWith("queued:", StringComparison.Ordinal)
            && int.TryParse(storedStatus["queued:".Length..], out var position))
            return UiLanguage.IsEnglish ? $"Queued ({position} ahead)" : $"队列中（前方 {position} 个）";
        return storedStatus switch
        {
            CompletedStatus when !string.IsNullOrWhiteSpace(outputPath)
                => UiLanguage.IsEnglish ? $"Generation complete  {Path.GetFileName(outputPath)}" : $"生成完成  {Path.GetFileName(outputPath)}",
            CompletedStatus => UiLanguage.Pick("生成完成", "Generation complete"),
            CompletedWithoutOutputStatus => UiLanguage.Pick("任务完成，但 ComfyUI 未返回可用的本地视频路径。", "Task completed, but ComfyUI did not return a usable local video path."),
            CancelledStatus => UiLanguage.Pick("已取消", "Cancelled"),
            QueueCancelledStatus => UiLanguage.Pick("已取消排队", "Queue entry cancelled"),
            FailedStatus => string.IsNullOrWhiteSpace(error)
                ? UiLanguage.Pick("生成失败", "Generation failed")
                : UiLanguage.IsEnglish ? $"Generation failed: {error}" : $"生成失败：{error}",
            "pending" or "in_progress" or "completed" or "failed" or "cancelled" => StatusLabel(storedStatus),
            _ => storedStatus,
        };
    }

    private static string? CanonicalTemplateTitle(string? storedTitle)
        => storedTitle is "已套模板" or "Template applied" ? DefaultAppliedTemplateTitle : storedTitle;

    private static string DisplayTemplateTitle(string? storedTitle)
        => CanonicalTemplateTitle(storedTitle) == DefaultAppliedTemplateTitle
            ? UiLanguage.Pick("已套模板", "Template applied")
            : storedTitle ?? string.Empty;

    private static bool IsDefaultVideoSessionTitle(string? title)
        => title is VideoSession.EmptyTitle or "";

    private static string StatusLabel(string status) => status switch
    {
        "pending" => UiLanguage.Pick("等待执行", "Pending"),
        "in_progress" => UiLanguage.Pick("正在生成", "Generating"),
        "completed" => UiLanguage.Pick("生成完成", "Generation complete"),
        "failed" => UiLanguage.Pick("生成失败", "Generation failed"),
        "cancelled" => UiLanguage.Pick("已取消", "Cancelled"),
        _ => status,
    };

    private VideoMediaInputs ReadMediaInputs()
        => new VideoMediaInputs(
            _conditioningMode,
            _firstFramePath,
            _lastFramePath,
            _referenceImagePaths.FirstOrDefault(),
            CurrentProfileOrNull()?.EffectiveMedia.DefaultRefImageSize ?? "match",
            _referenceImagePaths.ToArray(),
            _referenceVideoPaths.ToArray(),
            _referenceAudioPaths.ToArray()).ActiveInputs();

    private readonly List<(VideoConditioningMode Mode, TextBlock Label)> _mediaModeLabels = [];

    private void RefreshMediaModeUi()
    {
        if (_profileProvider is null) return;
        var media = CurrentProfile.EffectiveMedia;
        var modes = media.EnabledModes();
        _suppressModeUi = true;
        try
        {
            _mediaModeLabels.Clear();
            VideoConditioningModeBox.Items.Clear();
            foreach (var mode in modes)
            {
                var option = new ComboBoxItem { Tag = mode };
                _mediaModeLabels.Add((mode, WorkspaceLayoutMetrics.OptionText(option, DisplayMediaMode(mode))));
                VideoConditioningModeBox.Items.Add(option);
            }

            FitMediaModeLabels();
            if (!modes.Contains(_conditioningMode))
            {
                if (VideoMediaCapabilities.IsReferenceFamily(_conditioningMode)
                    && modes.Contains(VideoConditioningMode.SingleReferenceImage))
                    _conditioningMode = VideoConditioningMode.SingleReferenceImage;
                else
                    _conditioningMode = media.ResolveDefaultMode();
            }

            for (var i = 0; i < VideoConditioningModeBox.Items.Count; i++)
            {
                if (VideoConditioningModeBox.Items[i] is ComboBoxItem item && item.Tag is VideoConditioningMode mode
                    && mode == _conditioningMode)
                {
                    VideoConditioningModeBox.SelectedIndex = i;
                    break;
                }
            }
        }
        finally
        {
            _suppressModeUi = false;
        }

        UpdateMediaSlotVisibility();
        RebuildReferenceMediaSlots();
        UpdateMediaPathLabels();
    }

    private void VideoConditioningModeBox_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_suppressModeUi) return;
        _automaticMedia = false;
        HideMentionPopup();
        if (VideoTemplatePicker is not null) VideoTemplatePicker.Visibility = Visibility.Collapsed;
        if (VideoConditioningModeBox.SelectedItem is ComboBoxItem { Tag: VideoConditioningMode mode })
            _conditioningMode = mode;
        UpdateStudioModeButtons();
        UpdateMediaSlotVisibility();
        if (!_applyingSession) FlushActiveDraft();
    }

    private void UpdateMediaSlotVisibility()
    {
        var media = _profileProvider is null ? VideoMediaCapabilities.MiniMaxH3Local8Gb : CurrentProfile.EffectiveMedia;
        var showFirst = _conditioningMode is VideoConditioningMode.FirstFrame or VideoConditioningMode.FirstLastFrame;
        var showLast = _conditioningMode is VideoConditioningMode.LastFrame or VideoConditioningMode.FirstLastFrame;
        var showRefFamily = VideoMediaCapabilities.IsReferenceFamily(_conditioningMode);
        var showRef = showRefFamily && (
            media.MaxReferenceImages > 0 || media.MaxReferenceVideos > 0 || media.MaxReferenceAudios > 0);
        var showStrip = showFirst || showLast || showRef;
        FirstFrameSlot.Visibility = showFirst ? Visibility.Visible : Visibility.Collapsed;
        LastFrameSlot.Visibility = showLast ? Visibility.Visible : Visibility.Collapsed;
        ReferenceMediaHost.Visibility = showRef ? Visibility.Visible : Visibility.Collapsed;
        VideoMediaSlots.Visibility = showFirst || showLast ? Visibility.Visible : Visibility.Collapsed;
        ArrangeFrameSlots(VideoMediaSlots.ActualWidth);
        // Keep text-mode height aligned with chat: hide the whole media strip when unused.
        VideoMediaCard.Visibility = showStrip ? Visibility.Visible : Visibility.Collapsed;
        RebuildReferenceMediaSlots();
        UpdatePromptModeHints();
    }

    private void FitPromptPlaceholder()
    {
        var full = _previewOutputPath is not null
            ? UiLanguage.Pick("描述新镜头，或直接说怎么改这版，例如「只保留前三秒」", "Describe a new shot or edit this take, e.g. “Keep the first 3 seconds”.")
            : PromptPlaceholder(_conditioningMode);
        var input = VideoPromptInput;
        var label = new TextBlock { Text = full, FontFamily = input.FontFamily, FontSize = input.FontSize };
        label.Measure(new Windows.Foundation.Size(double.PositiveInfinity, double.PositiveInfinity));
        var compact = input.ActualWidth > 0 && label.DesiredSize.Width > input.ActualWidth - input.Padding.Left - input.Padding.Right - 8;
        input.PlaceholderText = !compact ? full : _previewOutputPath is not null
            ? UiLanguage.Pick("新镜头或修改要求", "New shot or edit")
            : UiLanguage.Pick("描述画面与声音", "Describe the scene");
        ToolTipService.SetToolTip(input, compact ? full : null);
    }

    private void UpdatePromptModeHints()
    {
        FitPromptPlaceholder();
        var mentionable = MentionCandidates().Count != 0;
        var tagHint = !mentionable ? "" : VideoMediaCapabilities.IsReferenceFamily(_conditioningMode)
            ? CurrentReferenceHint()
            : PromptTagHint(_conditioningMode);
        if (string.IsNullOrWhiteSpace(tagHint))
        {
            VideoPromptTagHintText.Text = string.Empty;
            VideoPromptTagHintText.Visibility = Visibility.Collapsed;
        }
        else
        {
            VideoPromptTagHintText.Text = tagHint;
            // Hint lives inside the media strip (only visible for image modes).
            VideoPromptTagHintText.Visibility = Visibility.Visible;
        }

        if (StudioMentionHelp is not null)
            StudioMentionHelp.Visibility = mentionable ? Visibility.Visible : Visibility.Collapsed;
        if (InsertVideoPromptTemplateButton is not null)
        {
            var canInsert = CanInsertPromptTemplate;
            InsertVideoPromptTemplateButton.Visibility = canInsert && !StudioControls ? Visibility.Visible : Visibility.Collapsed;
            if (!canInsert && VideoTemplatePicker is not null)
                VideoTemplatePicker.Visibility = Visibility.Collapsed;
        }
        if (!mentionable) HideMentionPopup();
        UpdateAppliedTemplateUi();
        UpdateStudioModeButtons();
    }

    internal IReadOnlyList<VideoPromptMention> MentionCandidates()
        => VideoPromptMentions.ForMedia(ReadMediaInputs(), _soundtrackPaths, AudioTagsReady)
            .Select(item => item.IsSoundtrack ? item with
            {
                FileName = UiLanguage.Pick("视频原声 ", "Video sound ") + item.FileName
            } : item).ToArray();

    internal bool CanInsertPromptTemplate
        => VideoPromptTemplates.CanInsertAny(
            _conditioningMode,
            CurrentTemplateMedia().Count(item => item.Kind == "Picture"),
            CurrentTemplateMedia().Count(item => item.Kind == "Video"),
            CurrentTemplateMedia().Count(item => item.Kind == "Audio"));

    internal IReadOnlyList<VideoPromptMediaChoice> CurrentTemplateMedia()
        => MentionCandidates().Select(item => new VideoPromptMediaChoice(item.Kind, item.Index, item.FileName)
            { IsSoundtrack = item.IsSoundtrack }).ToArray();

    private void FitMediaModeLabels()
    {
        var width = VideoConditioningModeBox.ActualWidth;
        VideoConditioningModeBox.Padding = width < 108
            ? new Thickness(4, 0, 0, 0) : new Thickness(10, 0, 0, 0);
        // A native ComboBox removes the displayed label from its item while selected.
        foreach (var (mode, label) in _mediaModeLabels)
        {
            var name = DisplayMediaMode(mode);
            label.Text = width >= (UiLanguage.IsEnglish ? 130 : 108)
                ? name : mode switch
                {
                    VideoConditioningMode.Text => UiLanguage.Pick("文字", "Text"),
                    VideoConditioningMode.FirstFrame => UiLanguage.Pick("首帧", width >= 120 ? "First frame" : "First"),
                    VideoConditioningMode.LastFrame => UiLanguage.Pick("尾帧", width >= 120 ? "Last frame" : "Last"),
                    VideoConditioningMode.FirstLastFrame => UiLanguage.Pick("首尾", width >= 120 ? "Both frames" : "Both"),
                    _ => UiLanguage.Pick("参考", width >= 120 ? "Reference" : "Ref.")
                };
        }
    }

    private static string DisplayMediaMode(VideoConditioningMode mode) => mode switch
    {
        VideoConditioningMode.Text => UiLanguage.Pick("文生视频", "Text to video"),
        VideoConditioningMode.FirstFrame => UiLanguage.Pick("首帧图生视频", "First-frame image to video"),
        VideoConditioningMode.FirstLastFrame => UiLanguage.Pick("首帧 + 尾帧", "First and last frame"),
        VideoConditioningMode.LastFrame => UiLanguage.Pick("尾帧图生视频", "Last-frame image to video"),
        VideoConditioningMode.SingleReferenceImage or VideoConditioningMode.ReferenceVideo or VideoConditioningMode.ReferenceAudio
            => UiLanguage.Pick("参考（图/视频/音频）", "Reference (image/video/audio)"),
        _ => VideoMediaCapabilities.DisplayName(mode),
    };

    private static string PromptPlaceholder(VideoConditioningMode mode) => mode switch
    {
        VideoConditioningMode.FirstFrame => UiLanguage.Pick("描述从首帧开始的运动、镜头和环境声音", "Describe motion, camera work, and ambient sound from the first frame."),
        VideoConditioningMode.FirstLastFrame => UiLanguage.Pick("描述从首帧到尾帧的过渡、镜头和环境声音", "Describe the transition, camera work, and ambient sound from first to last frame."),
        VideoConditioningMode.LastFrame => UiLanguage.Pick("描述如何从合理前态落到尾帧，以及镜头和环境声音", "Describe how the scene reaches the last frame, with camera work and ambient sound."),
        VideoConditioningMode.SingleReferenceImage or VideoConditioningMode.ReferenceVideo or VideoConditioningMode.ReferenceAudio
            => UiLanguage.Pick("描述画面；用 <Picture N> / <Video N> / <Audio N> 引用已上传的参考素材", "Describe the scene; use <Picture N> / <Video N> / <Audio N> for uploaded references."),
        _ => UiLanguage.Pick("描述画面、镜头与声音", "Describe the scene, camera work, and sound."),
    };

    private static string? PromptTagHint(VideoConditioningMode mode) => mode switch
    {
        VideoConditioningMode.FirstFrame => UiLanguage.Pick("首帧锚定开场；提示词写镜头与运动即可。Comfy 把这张图标成 <Picture 1>。", "The first frame anchors the opening; describe camera work and motion. Comfy labels it <Picture 1>."),
        VideoConditioningMode.FirstLastFrame => UiLanguage.Pick("首帧开场、尾帧收束；提示词写中间过程即可。Comfy 固定图 1 = 首帧、图 2 = 尾帧。", "The first frame opens and the last frame closes; describe the transition. Comfy fixes image 1 as first frame and image 2 as last frame."),
        VideoConditioningMode.LastFrame => UiLanguage.Pick("尾帧锚定收束；提示词写如何落到这张图。Comfy 把这张图标成 <Picture 1>。", "The last frame anchors the ending; describe how the scene reaches it. Comfy labels it <Picture 1>."),
        VideoConditioningMode.SingleReferenceImage => ReferencePromptTagHint(1),
        VideoConditioningMode.ReferenceVideo => ReferenceVideoPromptTagHint(1),
        VideoConditioningMode.ReferenceAudio => ReferenceAudioPromptTagHint(1),
        _ => null,
    };

    private static string ReferencePromptTagHint(int count)
    {
        var n = Math.Max(1, count);
        if (n == 1) return UiLanguage.Pick("用 <Picture 1> 对应图 1；输入 @ 插入", "Use <Picture 1> for image 1; type @ to insert.");
        var tags = string.Join(UiLanguage.Pick("、", ", "), Enumerable.Range(1, n).Select(i => $"<Picture {i}>"));
        return UiLanguage.IsEnglish ? $"Use {tags} for images 1–{n}; type @ to insert." : $"用 {tags} 对应图 1–{n}；输入 @ 插入";
    }

    private static string ReferenceVideoPromptTagHint(int count)
    {
        var n = Math.Max(1, count);
        if (n == 1) return UiLanguage.Pick("用 <Video 1> 对应参考视频；输入 @ 插入", "Use <Video 1> for the reference video; type @ to insert.");
        var tags = string.Join(UiLanguage.Pick("、", ", "), Enumerable.Range(1, n).Select(i => $"<Video {i}>"));
        return UiLanguage.IsEnglish ? $"Use {tags} for videos 1–{n}; type @ to insert." : $"用 {tags} 对应视频 1–{n}；输入 @ 插入";
    }

    private static string ReferenceAudioPromptTagHint(int count)
    {
        var n = Math.Max(1, count);
        if (n == 1) return UiLanguage.Pick("用 <Audio 1> 对应参考音频；输入 @ 插入", "Use <Audio 1> for the reference audio; type @ to insert.");
        var tags = string.Join(UiLanguage.Pick("、", ", "), Enumerable.Range(1, n).Select(i => $"<Audio {i}>"));
        return UiLanguage.IsEnglish ? $"Use {tags} for audio 1–{n}; type @ to insert." : $"用 {tags} 对应音频 1–{n}；输入 @ 插入";
    }

    private static string ReferenceFamilyPromptTagHint(int imageCount, int videoCount, int audioCount)
    {
        var parts = new List<string>();
        if (imageCount > 0) parts.Add(ReferencePromptTagHint(imageCount).Replace(UiLanguage.Pick("；输入 @ 插入", "; type @ to insert."), "", StringComparison.Ordinal));
        if (videoCount > 0) parts.Add(ReferenceVideoPromptTagHint(videoCount).Replace(UiLanguage.Pick("；输入 @ 插入", "; type @ to insert."), "", StringComparison.Ordinal));
        if (audioCount > 0) parts.Add(ReferenceAudioPromptTagHint(audioCount).Replace(UiLanguage.Pick("；输入 @ 插入", "; type @ to insert."), "", StringComparison.Ordinal));
        if (parts.Count == 0) return UiLanguage.Pick("用 <Picture N>、<Video N>、<Audio N> 引用参考素材；输入 @ 插入", "Use <Picture N>, <Video N>, and <Audio N> for reference media; type @ to insert.");
        return UiLanguage.IsEnglish ? string.Join("; ", parts) + "; type @ to insert." : string.Join("；", parts) + "；输入 @ 插入";
    }

    private void ArrangeVideoComposerActions()
    {
        var cardWidth = VideoComposerSurface.ActualWidth;
        if (cardWidth <= 0 || VideoActionRow.ActualWidth <= 0) return;
        bool wide = IsVideoStudioSplitLayout;
        bool header = StudioControls;
        WorkspaceLayoutMetrics.ArrangeComposerActions(cardWidth, VideoActionRow, VideoComposerTools, StartVideoButton, wide);
        Grid.SetColumn(StartVideoButton, wide ? 0 : 1);
        Grid.SetColumnSpan(StartVideoButton, wide ? 2 : 1);
        StartVideoButton.HorizontalAlignment = wide ? HorizontalAlignment.Stretch : HorizontalAlignment.Right;
        var width = VideoActionRow.ActualWidth;
        if (!wide && !WorkspaceLayoutMetrics.StackComposerActions(cardWidth))
            width -= StartVideoButton.ActualWidth + VideoActionRow.ColumnSpacing;
        // Reparent the actual controls: mode, workflow and template must never
        // have two visible entries that toggle each other's state.
        var tools = header ? (Panel)StudioHeaderTools : VideoInlineActions;
        if (!tools.Children.Contains(VideoComposerMoreButton))
        {
            VideoComposerMoreButton.Flyout?.Hide();
            MoveToPanel(VideoComposerMoreButton, tools);
        }
        VideoComposerMoreButton.Visibility = Visibility.Visible;
        StudioToolsLabel.Text = L("创作工具", "Tools");
        StudioToolsLabel.Visibility = header ? Visibility.Visible : Visibility.Collapsed;
        StudioToolsGlyph.Glyph = header ? "\uE70D" : "\uE712";
        var big = _readingLayout.UiFontSize >= 18;
        var inline = !header && width >= (UiLanguage.IsEnglish ? 405 : 338) + (big ? 50 : 0);
        var useModeRow = header && (HasClip || _conditioningMode != VideoConditioningMode.Text);
        var modeHost = useModeRow ? StudioModeRow : header || !inline ? StudioModeMenu : StudioInlineMode;
        MoveToPanel(VideoConditioningModeBox, modeHost);
        StudioModeRow.Visibility = useModeRow ? Visibility.Visible : Visibility.Collapsed;
        StudioModeChoice.Visibility = !useModeRow ? Visibility.Visible : Visibility.Collapsed;
        StudioInlineMode.Visibility = modeHost == StudioInlineMode ? Visibility.Visible : Visibility.Collapsed;
        StudioModeMenu.Visibility = modeHost == StudioModeMenu ? Visibility.Visible : Visibility.Collapsed;
        VideoComposerTools.ColumnDefinitions[0].Width = modeHost == StudioInlineMode ? new GridLength(122) : new GridLength(0);
        VideoComposerTools.ColumnDefinitions[1].Width = new GridLength(1, GridUnitType.Star);
        VideoComposerTools.ColumnSpacing = modeHost == StudioInlineMode ? 5 : 0;
        VideoInlineActions.HorizontalAlignment = HorizontalAlignment.Stretch;
        VideoParameterLabel.Text = header ? L("生成参数", "Settings") : L("参数", "Settings");
        VideoParameterLabel.Visibility = VideoJobParametersChevron.Visibility = width > (UiLanguage.IsEnglish ? 250 : 205) || header
            ? Visibility.Visible : Visibility.Collapsed;
        VideoParameterIcon.Visibility = Visibility.Visible;
        UpdateParameterLabels();
        VideoJobParametersToggle.HorizontalContentAlignment = HorizontalAlignment.Left;
        VideoJobParametersToggle.Padding = new Thickness(4,0,4,0);
        VideoJobParametersToggle.Width = wide ? Math.Max(84, width - 2) : double.NaN;
        bool showInlineTemplate = !header && width >= (UiLanguage.IsEnglish ? 300 : 250) + (big ? 55 : 0) + (inline ? 122 : 0);
        MoveToPanel(InsertVideoPromptTemplateButton, showInlineTemplate ? VideoInlineActions : VideoOverflowActions, 1);
        InsertVideoPromptTemplateButton.Visibility = !header && CanInsertPromptTemplate ? Visibility.Visible : Visibility.Collapsed;
        MoveToPanel(ExpandVideoInputButton, !header && width < 221 ? VideoOverflowActions : VideoInlineActions, 2);
        ExpandVideoInputButton.Visibility = header ? Visibility.Collapsed : Visibility.Visible;
    }

    private void InsertVideoPromptTemplateButton_Click(object sender, RoutedEventArgs e)
    {
        VideoComposerMoreButton.Flyout?.Hide();
        if (VideoTemplatePicker is null) return;
        if (VideoTemplatePicker.Visibility == Visibility.Visible)
        {
            VideoTemplatePicker.Visibility = Visibility.Collapsed;
            UpdateStudioModeButtons();
            return;
        }
        VideoTemplatePicker.Refresh(
            _conditioningMode,
            CurrentTemplateMedia(),
            _templatePhrasesProvider?.Invoke());
        VideoTemplatePicker.Visibility = Visibility.Visible;
        UpdateStudioModeButtons();
    }

    private void VideoTemplatePicker_InsertRequested(object sender, VideoPromptTemplateInsert insert)
    {
        ApplyPromptTemplate(insert.Title, insert.Text);
        if (VideoTemplatePicker is not null)
            VideoTemplatePicker.Visibility = Visibility.Collapsed;
    }

    private void VideoTemplatePicker_Cancelled(object sender, EventArgs e)
    {
        if (VideoTemplatePicker is not null)
            VideoTemplatePicker.Visibility = Visibility.Collapsed;
    }

    internal bool HasAppliedTemplate => !string.IsNullOrWhiteSpace(_appliedTemplate);

    internal string ComposerText => HasAppliedTemplate
        ? VideoPromptComposer.WriteExtras(ReadSlotExtras(), CurrentPhrases())
        : VideoPromptInput.Text ?? "";

    internal VideoPromptTemplatePhrases CurrentPhrases()
        => (_templatePhrasesProvider?.Invoke() ?? VideoPromptTemplatePhrases.OfficialDefaults).WithDefaults();

    private VideoPromptExtras ReadSlotExtras()
        => new(
            Action: ExtraActionBox?.Text ?? "",
            Sound: ExtraSoundBox?.Text ?? "",
            Music: ExtraMusicBox?.Text ?? "",
            Identity: ExtraIdentityBox?.Text ?? "");

    internal string CurrentAssembledPrompt() => HasAppliedTemplate ? AssembleShot() : DescribeShot().Prompt;

    private int CurrentDurationSeconds()
    {
        if (VideoJobDurationBox is null) return CurrentSettings.DurationSeconds;
        return SettingsNumberInput.Whole(PendingText(VideoJobDurationBox), VideoJobDurationBox.Value);
    }

    private void ApplySessionExtras(VideoSession session)
    {
        var phrases = CurrentPhrases();
        var extras = !string.IsNullOrWhiteSpace(session.ExtraAction)
            || !string.IsNullOrWhiteSpace(session.ExtraSound)
            || !string.IsNullOrWhiteSpace(session.ExtraMusic)
            || !string.IsNullOrWhiteSpace(session.ExtraIdentity)
            ? new VideoPromptExtras(session.ExtraAction, session.ExtraSound, session.ExtraMusic, session.ExtraIdentity)
            : VideoPromptComposer.ReadExtras(session.DraftPrompt, phrases);
        WriteSlotBoxes(extras);
    }

    private void WriteSlotBoxes(VideoPromptExtras extras)
    {
        _suppressSlotOverrideClear = true;
        try
        {
            if (ExtraActionBox is not null) ExtraActionBox.Text = extras.Action;
            if (ExtraSoundBox is not null) ExtraSoundBox.Text = extras.Sound;
            if (ExtraMusicBox is not null) ExtraMusicBox.Text = extras.Music;
            if (ExtraIdentityBox is not null) ExtraIdentityBox.Text = extras.Identity;
        }
        finally
        {
            _suppressSlotOverrideClear = false;
        }
    }

    internal void ApplyPromptTemplate(string title, string text, string? extrasSource = null)
    {
        var phrases = CurrentPhrases();
        var current = extrasSource ?? ComposerText;
        var extras = VideoPromptComposer.ReadExtras(
            VideoPromptComposer.ExtractExtras(current),
            phrases);
        WriteSlotBoxes(extras);
        _appliedTemplate = text;
        _appliedTemplateTitle = string.IsNullOrWhiteSpace(title) ? DefaultAppliedTemplateTitle : title.Trim();
        _assembledOverride = null;
        UpdateAppliedTemplateUi();
        FlushActiveDraft();
        if (extrasSource is null) ExtraActionBox?.Focus(FocusState.Programmatic);
    }

    private void ClearAppliedTemplateButton_Click(object sender, RoutedEventArgs e)
    {
        // The hidden text box still contains the pre-template draft. Rebuild
        // from the current slots, or keep the user's hand-edited full text.
        var extras = ReadSlotExtras();
        var plain = !string.IsNullOrWhiteSpace(_assembledOverride) ? _assembledOverride
            : string.IsNullOrWhiteSpace(extras.Sound) && string.IsNullOrWhiteSpace(extras.Music)
                && string.IsNullOrWhiteSpace(extras.Identity) ? extras.Action
            : VideoPromptComposer.WriteExtras(extras, CurrentPhrases());
        VideoPromptInput.Text = plain;
        _appliedTemplate = null;
        _appliedTemplateTitle = null;
        _assembledOverride = null;
        UpdateAppliedTemplateUi();
        FlushActiveDraft();
        VideoPromptInput.Focus(FocusState.Programmatic);
        VideoPromptInput.Select(VideoPromptInput.Text.Length, 0);
    }

    private void PromptSlot_TextChanged(object sender, TextChangedEventArgs e)
    {
        if (_detaching || _applyingSession) return;
        if (!_suppressSlotOverrideClear && !string.IsNullOrWhiteSpace(_assembledOverride))
        {
            _assembledOverride = null;
            UpdateAssembledOverrideHint();
        }
        ScheduleDraftPersist();
        if (ReferenceEquals(sender, ExtraActionBox) || ReferenceEquals(sender, ExtraIdentityBox))
            UpdateMentionPopup();
    }

    private void UpdateAppliedTemplateUi()
    {
        var applied = HasAppliedTemplate;
        if (AppliedTemplateText is not null)
        {
            AppliedTemplateText.Text = applied
                ? UiLanguage.IsEnglish ? $"Applied: {DisplayTemplateTitle(_appliedTemplateTitle)}" : $"已套：{DisplayTemplateTitle(_appliedTemplateTitle)}"
                : string.Empty;
            AppliedTemplateText.Visibility = applied ? Visibility.Visible : Visibility.Collapsed;
        }
        if (ClearAppliedTemplateButton is not null)
            ClearAppliedTemplateButton.Visibility = applied ? Visibility.Visible : Visibility.Collapsed;
        if (InsertVideoPromptTemplateButton is not null && InsertVideoPromptTemplateButton.Visibility == Visibility.Visible)
            InsertVideoPromptTemplateButton.Content = applied
                ? UiLanguage.Pick("更换模板", "Change template")
                : UiLanguage.Pick("插入模板", "Insert template");
        if (VideoPromptInput is not null)
            VideoPromptInput.Visibility = applied ? Visibility.Collapsed : Visibility.Visible;
        if (PromptSlotsHost is not null)
            PromptSlotsHost.Visibility = applied ? Visibility.Visible : Visibility.Collapsed;
        if (ExpandVideoInputButton is not null)
        {
            ExpandVideoInputButton.Content = applied
                ? UiLanguage.Pick("查看正文", "View prompt")
                : UiLanguage.Pick("展开", "Expand");
            AutomationProperties.SetName(ExpandVideoInputButton, applied
                ? UiLanguage.Pick("查看并修改完整提示词", "View and edit full prompt")
                : UiLanguage.Pick("展开视频提示词", "Expand video prompt"));
        }
        ApplySlotHeaders(CurrentPhrases());
        UpdateAssembledOverrideHint();
        UpdatePromptLayout();
        RefreshShotPreview();
    }

    private void ApplySlotHeaders(VideoPromptTemplatePhrases phrases)
    {
        foreach (var (slot, prefix) in phrases.ExtraPrefixSlots())
        {
            if (string.IsNullOrWhiteSpace(prefix)) continue;
            var label = slot switch
            {
                "description" => ExtraActionLabel,
                "overall_soundscape" => ExtraSoundLabel,
                "non_diegetic_music" => ExtraMusicLabel,
                "subject_definitions" => ExtraIdentityLabel,
                _ => null,
            };
            if (label is not null)
                label.Text = prefix;
            var box = slot switch
            {
                "description" => ExtraActionBox,
                "overall_soundscape" => ExtraSoundBox,
                "non_diegetic_music" => ExtraMusicBox,
                "subject_definitions" => ExtraIdentityBox,
                _ => null,
            };
            if (box is not null)
                AutomationProperties.SetName(box, prefix);
        }
    }

    private void UpdateAssembledOverrideHint()
    {
        if (AssembledOverrideHint is null) return;
        AssembledOverrideHint.Visibility = HasAppliedTemplate && !string.IsNullOrWhiteSpace(_assembledOverride)
            ? Visibility.Visible
            : Visibility.Collapsed;
    }

    private bool IsMentionListOpen()
        => VideoMentionList is not null && VideoMentionList.Visibility == Visibility.Visible;

    private TextBox? ActivePromptBox()
    {
        if (!HasAppliedTemplate) return VideoPromptInput;
        foreach (var box in new[] { ExtraActionBox, ExtraIdentityBox, ExtraSoundBox, ExtraMusicBox })
        {
            if (box is not null && box.FocusState != FocusState.Unfocused)
                return box;
        }
        return ExtraActionBox;
    }

    private void UpdateMentionPopup()
    {
        var box = ActivePromptBox();
        if (box is null || VideoMentionList is null) return;
        if (_applyingSession)
        {
            HideMentionPopup();
            return;
        }

        var text = box.Text ?? "";
        var caret = box.SelectionStart;
        var candidates = MentionCandidates();
        if (candidates.Count == 0
            || !VideoPromptMentions.TryGetActiveQuery(text, caret, out _, out var query))
        {
            HideMentionPopup();
            return;
        }

        var filtered = VideoPromptMentions.Filter(candidates, query);
        if (filtered.Count == 0)
        {
            HideMentionPopup();
            return;
        }

        VideoMentionList.ItemsSource = filtered.ToArray();
        if (VideoMentionList.SelectedIndex < 0)
            VideoMentionList.SelectedIndex = 0;
        VideoMentionList.Visibility = Visibility.Visible;
    }

    private void HideMentionPopup()
    {
        if (VideoMentionList is null) return;
        VideoMentionList.Visibility = Visibility.Collapsed;
    }

    private void MoveMentionSelection(int delta)
    {
        if (VideoMentionList.Items.Count == 0) return;
        var next = VideoMentionList.SelectedIndex + delta;
        if (next < 0) next = VideoMentionList.Items.Count - 1;
        if (next >= VideoMentionList.Items.Count) next = 0;
        VideoMentionList.SelectedIndex = next;
        if (VideoMentionList.SelectedItem is not null)
            VideoMentionList.ScrollIntoView(VideoMentionList.SelectedItem);
    }

    private void VideoMentionList_ItemClick(object sender, ItemClickEventArgs e)
    {
        if (e.ClickedItem is VideoPromptMention item)
            InsertMention(item.Tag);
    }

    private void InsertSelectedMention()
    {
        var item = VideoMentionList.SelectedItem as VideoPromptMention
                   ?? VideoMentionList.Items.OfType<VideoPromptMention>().FirstOrDefault();
        if (item is not null)
            InsertMention(item.Tag);
    }

    private void InsertMention(string tag)
    {
        var box = ActivePromptBox();
        if (box is null) return;
        var text = box.Text ?? "";
        var caret = box.SelectionStart;
        if (!VideoPromptMentions.TryGetActiveQuery(text, caret, out var atIndex, out _))
        {
            HideMentionPopup();
            return;
        }

        var next = VideoPromptMentions.Insert(text, atIndex, caret, tag, out var newCaret);
        box.Text = next;
        box.SelectionStart = newCaret;
        HideMentionPopup();
        box.Focus(FocusState.Programmatic);
    }

    private void UpdateMediaPathLabels()
    {
        ToolTipService.SetToolTip(FirstFramePathText, _firstFramePath);
        ToolTipService.SetToolTip(LastFramePathText, _lastFramePath);
        FirstFramePathText.Text = FirstFrameLabel();
        LastFramePathText.Text = string.IsNullOrWhiteSpace(_lastFramePath) ? UiLanguage.Pick("未选择", "Not selected") : Path.GetFileName(_lastFramePath);
        SetStillThumbnail(FirstFrameThumbHost, FirstFrameThumb, _firstFramePath);
        RefreshOpeningFrame();
        SetStillThumbnail(LastFrameThumbHost, LastFrameThumb, _lastFramePath);
        PreviewFirstFrameButton.IsEnabled = !string.IsNullOrWhiteSpace(_firstFramePath) && File.Exists(_firstFramePath);
        PreviewLastFrameButton.IsEnabled = !string.IsNullOrWhiteSpace(_lastFramePath) && File.Exists(_lastFramePath);
        SwapVideoFramesButton.IsEnabled = PreviewFirstFrameButton.IsEnabled && PreviewLastFrameButton.IsEnabled;
        ScheduleShotPreview();
        RebuildReferenceMediaSlots();
        if (!_applyingSession) FlushActiveDraft();
    }

    private void RebuildReferenceMediaSlots()
    {
        if (ReferenceMediaHost is null) return;
        var media = CurrentProfileOrNull()?.EffectiveMedia ?? VideoMediaCapabilities.MiniMaxH3Local8Gb;
        var imageMax = Math.Max(0, media.MaxReferenceImages);
        var videoMax = Math.Max(0, media.MaxReferenceVideos);
        var audioMax = Math.Max(0, media.MaxReferenceAudios);

        CompactReferencePaths(_referenceImagePaths, imageMax);
        CompactReferencePaths(_referenceVideoPaths, videoMax);
        CompactReferencePaths(_referenceAudioPaths, audioMax);
        RefreshAudioSources();

        _referenceMediaControls.Clear();
        var items = new List<UIElement>();
        items.AddRange(CreateReferenceChips(_referenceImagePaths, UiLanguage.Pick("图", "Image"), "image", PickImagePathAsync));
        items.AddRange(CreateReferenceChips(_referenceVideoPaths, UiLanguage.Pick("视频", "Video"), "video", PickVideoPathAsync));
        items.AddRange(CreateReferenceChips(_referenceAudioPaths, UiLanguage.Pick("音频", "Audio"), "audio", PickAudioPathAsync));
        foreach (var action in VideoMediaCapabilities.ReferenceAddActions(
            _referenceImagePaths.Count, imageMax,
            _referenceVideoPaths.Count, videoMax,
            _referenceAudioPaths.Count, audioMax))
        {
            items.Add(CreateReferenceAddButton(action, imageMax, videoMax, audioMax));
        }

        ReferenceMediaHost.Items.Clear();
        foreach (var item in items)
            ReferenceMediaHost.Items.Add(item);
        UpdatePromptModeHints();
        if (!_applyingSession)
        {
            UpdateMentionPopup();
            if (VideoTemplatePicker?.Visibility == Visibility.Visible)
                VideoTemplatePicker.Refresh(_conditioningMode, CurrentTemplateMedia(), CurrentPhrases());
        }
    }

    private static void CompactReferencePaths(List<string> paths, int max)
    {
        var compact = VideoMediaInputs.MergeReferencePaths(paths, null, max).ToList();
        paths.Clear();
        paths.AddRange(compact);
    }

    private IEnumerable<UIElement> CreateReferenceChips(
        List<string> paths,
        string labelPrefix,
        string mediaKind,
        Func<Task<string?>> pickOneAsync)
    {
        for (var i = 0; i < paths.Count; i++)
        {
            var index = i;
            yield return CreateReferenceChip(
                mediaKind == "audio" && !AudioTagsReady
                    ? labelPrefix
                    : $"{labelPrefix}{i + 1 + (mediaKind == "audio" ? _soundtrackPaths.Count : 0)}",
                paths[i],
                mediaKind,
                replaceAsync: async () =>
                {
                    var path = await pickOneAsync();
                    if (path is null) return;
                    if (index < paths.Count) paths[index] = path;
                    RebuildReferenceMediaSlots();
                    FlushActiveDraft();
                },
                clear: () =>
                {
                    if (index < paths.Count) paths.RemoveAt(index);
                    RebuildReferenceMediaSlots();
                    FlushActiveDraft();
                });
        }
    }

    private Button CreateReferenceAddButton(ReferenceAddAction action, int imageMax, int videoMax, int audioMax)
    {
        var add = new Button
        {
            Content = LocalizedReferenceAddLabel(action),
            Style = (Style)Application.Current.Resources["ToolbarButtonStyle"],
            HorizontalAlignment = HorizontalAlignment.Left,
        };
        AutomationProperties.SetName(add, LocalizedReferenceAddName(action));
        ToolTipService.SetToolTip(add, LocalizedReferenceAddToolTip(action));
        add.Click += async (_, _) =>
        {
            switch (action.Kind)
            {
                case "image":
                    await AppendPickedReferences(_referenceImagePaths, imageMax, PickImagePathsAsync);
                    break;
                case "video":
                    await AppendPickedReferences(_referenceVideoPaths, videoMax, PickVideoPathsAsync);
                    break;
                case "audio":
                    await AppendPickedReferences(_referenceAudioPaths, audioMax, PickAudioPathsAsync);
                    break;
            }
        };
        _referenceMediaControls.Add((action.Kind, null, add));
        return add;
    }

    private static string LocalizedReferenceAddLabel(ReferenceAddAction action) => action.Kind switch
    {
        "image" => UiLanguage.Pick("添加图", "Add image"),
        "video" => UiLanguage.Pick("添加视频", "Add video"),
        "audio" => UiLanguage.Pick("添加音频", "Add audio"),
        _ => action.Label,
    };

    private static string LocalizedReferenceAddName(ReferenceAddAction action) => action.Kind switch
    {
        "image" => UiLanguage.Pick("添加参考图", "Add reference image"),
        "video" => UiLanguage.Pick("添加参考视频", "Add reference video"),
        "audio" => UiLanguage.Pick("添加参考音频", "Add reference audio"),
        _ => action.Name,
    };

    private static string LocalizedReferenceAddToolTip(ReferenceAddAction action) => action.Kind switch
    {
        "image" => UiLanguage.Pick("一次可选多张参考图", "Select multiple reference images at once"),
        "video" => UiLanguage.Pick("一次可选多段参考视频", "Select multiple reference videos at once"),
        "audio" => UiLanguage.Pick("一次可选多段参考音频", "Select multiple reference audio clips at once"),
        _ => action.Tooltip,
    };

    private async Task AppendPickedReferences(
        List<string> paths,
        int max,
        Func<Task<IReadOnlyList<string>>> pickManyAsync)
    {
        var remaining = max - paths.Count;
        if (remaining <= 0) return;
        var picked = await pickManyAsync();
        if (picked.Count == 0) return;
        var merged = VideoMediaInputs.MergeReferencePaths(paths, picked.Take(remaining), max);
        paths.Clear();
        paths.AddRange(merged);
        RebuildReferenceMediaSlots();
        FlushActiveDraft();
    }

    private Border CreateReferenceChip(string label, string fullPath, string mediaKind, Func<Task> replaceAsync, Action clear)
    {
        var displayName = string.IsNullOrWhiteSpace(fullPath) ? UiLanguage.Pick("未选择", "Not selected") : Path.GetFileName(fullPath);
        var nameText = new TextBlock
        {
            Text = displayName,
            TextTrimming = TextTrimming.CharacterEllipsis,
            MaxWidth = 112,
            VerticalAlignment = VerticalAlignment.Center,
        };
        var nameButton = new Button
        {
            Content = nameText,
            Style = (Style)Application.Current.Resources["ToolbarButtonStyle"],
            Padding = new Thickness(8, 0, 8, 0),
            MinWidth = 0,
            MinHeight = 0,
        };
        nameButton.Click += async (_, _) => await replaceAsync();
        ToolTipService.SetToolTip(nameButton, UiLanguage.IsEnglish ? displayName + " (select to replace)" : displayName + "（点击更换）");
        _referenceMediaControls.Add((mediaKind, fullPath, nameButton));

        var clearButton = new Button
        {
            Content = UiLanguage.Pick("清除", "Clear"),
            Style = (Style)Application.Current.Resources["ToolbarButtonStyle"],
        };
        AutomationProperties.SetName(clearButton, UiLanguage.IsEnglish ? $"Clear {label}" : "清除" + label);
        clearButton.Click += (_, _) => clear();

        var previewButton = new Button
        {
            Content = UiLanguage.Pick("预览", "Preview"),
            Style = (Style)Application.Current.Resources["ToolbarButtonStyle"],
            Visibility = IsImagePath(fullPath) ? Visibility.Visible : Visibility.Collapsed,
        };
        AutomationProperties.SetAutomationId(previewButton, "PreviewReference_" + mediaKind + "_" + label);
        AutomationProperties.SetName(previewButton, UiLanguage.IsEnglish ? $"Preview {label}" : "预览" + label);
        previewButton.Click += (_, _) => ShowImagePreview(fullPath,
            UiLanguage.IsEnglish ? $"Reference {label}" : "参考" + label + "预览");

        var row = new Grid
        {
            ColumnSpacing = 6,
            VerticalAlignment = VerticalAlignment.Center,
        };
        row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var labelText = new TextBlock
        {
            Text = label,
            Style = (Style)Application.Current.Resources["ComposerHintTextStyle"],
            VerticalAlignment = VerticalAlignment.Center,
        };
        var thumb = CreateThumbnailShell(mediaKind);
        _ = FillThumbnailAsync(thumb, fullPath, mediaKind);
        Grid.SetColumn(thumb, 0);
        Grid.SetColumn(labelText, 1);
        Grid.SetColumn(nameButton, 2);
        Grid.SetColumn(previewButton, 3);
        Grid.SetColumn(clearButton, 4);
        row.Children.Add(thumb);
        row.Children.Add(labelText);
        row.Children.Add(nameButton);
        row.Children.Add(previewButton);
        row.Children.Add(clearButton);

        return new Border
        {
            Child = row,
            Padding = new Thickness(0),
            Margin = new Thickness(0),
        };
    }

    private static void SetStillThumbnail(Border host, Image image, string? path)
    {
        if (host is null || image is null) return;
        if (string.IsNullOrWhiteSpace(path) || !File.Exists(path))
        {
            image.Source = null;
            host.Visibility = Visibility.Collapsed;
            return;
        }

        try
        {
            image.Source = new BitmapImage
            {
                DecodePixelWidth = 72,
                CreateOptions = BitmapCreateOptions.IgnoreImageCache,
                UriSource = new Uri(path),
            };
            host.Visibility = Visibility.Visible;
        }
        catch
        {
            image.Source = null;
            host.Visibility = Visibility.Collapsed;
        }
    }

    private static Border CreateThumbnailShell(string mediaKind)
    {
        return new Border
        {
            Width = 36,
            Height = 36,
            CornerRadius = new CornerRadius(6),
            BorderBrush = (Brush)Application.Current.Resources["BorderBrush"],
            BorderThickness = new Thickness(1),
            VerticalAlignment = VerticalAlignment.Center,
            Child = CreateMediaGlyph(mediaKind),
        };
    }

    private static FontIcon CreateMediaGlyph(string mediaKind)
        => new()
        {
            Glyph = mediaKind switch
            {
                "video" => "\uE714",
                "audio" => "\uE8D6",
                _ => "\uE91B",
            },
            FontFamily = new FontFamily("Segoe Fluent Icons"),
            FontSize = 14,
            HorizontalAlignment = HorizontalAlignment.Center,
            VerticalAlignment = VerticalAlignment.Center,
            Foreground = (Brush)Application.Current.Resources["TextSecondaryBrush"],
        };

    private static async Task FillThumbnailAsync(Border host, string path, string mediaKind)
    {
        if (string.IsNullOrWhiteSpace(path) || !File.Exists(path)) return;
        try
        {
            if (mediaKind == "image" || IsImagePath(path))
            {
                host.Child = new Image
                {
                    Width = 36,
                    Height = 36,
                    Stretch = Stretch.UniformToFill,
                    Source = new BitmapImage
                    {
                        DecodePixelWidth = 72,
                        CreateOptions = BitmapCreateOptions.IgnoreImageCache,
                        UriSource = new Uri(path),
                    },
                };
                return;
            }

            var file = await StorageFile.GetFileFromPathAsync(path);
            var mode = mediaKind == "audio" || IsAudioPath(path)
                ? ThumbnailMode.MusicView
                : ThumbnailMode.VideosView;
            using var thumb = await file.GetThumbnailAsync(mode, 72, ThumbnailOptions.UseCurrentScale);
            if (thumb is null || thumb.Size == 0) return;

            var memory = new InMemoryRandomAccessStream();
            await RandomAccessStream.CopyAsync(thumb, memory);
            memory.Seek(0);
            var bitmap = new BitmapImage();
            await bitmap.SetSourceAsync(memory);
            host.Child = new Image
            {
                Width = 36,
                Height = 36,
                Stretch = Stretch.UniformToFill,
                Source = bitmap,
            };
        }
        catch
        {
            // Keep the kind glyph when a still cannot be decoded.
        }
    }

    private static bool IsImagePath(string path)
    {
        var ext = Path.GetExtension(path);
        return ext.Equals(".png", StringComparison.OrdinalIgnoreCase)
            || ext.Equals(".jpg", StringComparison.OrdinalIgnoreCase)
            || ext.Equals(".jpeg", StringComparison.OrdinalIgnoreCase)
            || ext.Equals(".webp", StringComparison.OrdinalIgnoreCase)
            || ext.Equals(".bmp", StringComparison.OrdinalIgnoreCase);
    }

    private static bool IsAudioPath(string path)
    {
        var ext = Path.GetExtension(path);
        return ext.Equals(".wav", StringComparison.OrdinalIgnoreCase)
            || ext.Equals(".mp3", StringComparison.OrdinalIgnoreCase)
            || ext.Equals(".flac", StringComparison.OrdinalIgnoreCase)
            || ext.Equals(".ogg", StringComparison.OrdinalIgnoreCase)
            || ext.Equals(".m4a", StringComparison.OrdinalIgnoreCase)
            || ext.Equals(".aac", StringComparison.OrdinalIgnoreCase);
    }

    private void EnsureReferenceSlot(int index)
    {
        while (_referenceImagePaths.Count <= index)
            _referenceImagePaths.Add(string.Empty);
    }

    private async void PickFirstFrameButton_Click(object sender, RoutedEventArgs e)
    {
        var path = await PickImagePathAsync();
        if (path is null) return;
        _firstFramePath = path;
        UpdateMediaPathLabels();
    }

    private async void PickLastFrameButton_Click(object sender, RoutedEventArgs e)
    {
        var path = await PickImagePathAsync();
        if (path is null) return;
        _lastFramePath = path;
        UpdateMediaPathLabels();
    }

    private async void PickReferenceImageButton_Click(object sender, RoutedEventArgs e)
    {
        var path = await PickImagePathAsync();
        if (path is null) return;
        EnsureReferenceSlot(0);
        _referenceImagePaths[0] = path;
        UpdateMediaPathLabels();
    }

    private void ClearFirstFrameButton_Click(object sender, RoutedEventArgs e)
    {
        _firstFramePath = null;
        UpdateMediaPathLabels();
    }

    private void ClearLastFrameButton_Click(object sender, RoutedEventArgs e)
    {
        _lastFramePath = null;
        UpdateMediaPathLabels();
    }

    private void ClearReferenceImageButton_Click(object sender, RoutedEventArgs e)
    {
        _referenceImagePaths.Clear();
        _referenceImagePaths.Add(string.Empty);
        UpdateMediaPathLabels();
    }

    private Task<string?> PickImagePathAsync()
        => PickMediaPathAsync(
            ModernPickerLocationId.PicturesLibrary,
            ModernPickerViewMode.Thumbnail,
            [".png", ".jpg", ".jpeg", ".webp", ".bmp"],
            "选择图片失败");

    private Task<IReadOnlyList<string>> PickImagePathsAsync()
        => PickMediaPathsAsync(
            ModernPickerLocationId.PicturesLibrary,
            ModernPickerViewMode.Thumbnail,
            [".png", ".jpg", ".jpeg", ".webp", ".bmp"],
            "选择图片失败");

    private Task<string?> PickVideoPathAsync()
        => PickMediaPathAsync(
            ModernPickerLocationId.VideosLibrary,
            ModernPickerViewMode.Thumbnail,
            [".mp4", ".webm", ".mov", ".mkv", ".avi"],
            "选择视频失败");

    private Task<IReadOnlyList<string>> PickVideoPathsAsync()
        => PickMediaPathsAsync(
            ModernPickerLocationId.VideosLibrary,
            ModernPickerViewMode.Thumbnail,
            [".mp4", ".webm", ".mov", ".mkv", ".avi"],
            "选择视频失败");

    private Task<string?> PickAudioPathAsync()
        => PickMediaPathAsync(
            ModernPickerLocationId.MusicLibrary,
            ModernPickerViewMode.List,
            [".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac"],
            "选择音频失败");

    private Task<IReadOnlyList<string>> PickAudioPathsAsync()
        => PickMediaPathsAsync(
            ModernPickerLocationId.MusicLibrary,
            ModernPickerViewMode.List,
            [".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac"],
            "选择音频失败");

    private Microsoft.Windows.Storage.Pickers.FileOpenPicker CreateMediaPicker(
        ModernPickerLocationId startLocation,
        ModernPickerViewMode viewMode,
        IReadOnlyList<string> extensions)
    {
        // Bind to this XAML island directly.  The legacy WinRT picker plus
        // InitializeWithWindow relies on an HWND that is not valid on every
        // desktop/context; the modern picker is already used by relocation.
        var picker = new Microsoft.Windows.Storage.Pickers.FileOpenPicker(
            XamlRoot.ContentIslandEnvironment.AppWindowId)
        {
            SuggestedStartLocation = startLocation,
            ViewMode = viewMode,
        };
        foreach (var extension in extensions)
            picker.FileTypeFilter.Add(extension);
        return picker;
    }

    private async Task<string?> PickMediaPathAsync(
        ModernPickerLocationId startLocation,
        ModernPickerViewMode viewMode,
        IReadOnlyList<string> extensions,
        string errorPrefix)
    {
        try
        {
            var file = await CreateMediaPicker(startLocation, viewMode, extensions).PickSingleFileAsync();
            return file?.Path;
        }
        catch (Exception error)
        {
            SetVideoError($"{errorPrefix}：{error.Message}");
            return null;
        }
    }

    private async Task<IReadOnlyList<string>> PickMediaPathsAsync(
        ModernPickerLocationId startLocation,
        ModernPickerViewMode viewMode,
        IReadOnlyList<string> extensions,
        string errorPrefix)
    {
        try
        {
            var files = await CreateMediaPicker(startLocation, viewMode, extensions).PickMultipleFilesAsync();
            if (files is null || files.Count == 0) return [];
            return files.Select(file => file.Path).Where(path => !string.IsNullOrWhiteSpace(path)).ToArray();
        }
        catch (Exception error)
        {
            SetVideoError($"{errorPrefix}：{error.Message}");
            return [];
        }
    }
}
