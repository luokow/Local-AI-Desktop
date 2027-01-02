using System.Diagnostics;
using System.Text;
using System.Text.Json;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using Microsoft.Windows.Storage.Pickers;
using QwenLocalChat.Core;
using Windows.ApplicationModel.DataTransfer;
using Windows.Storage;
using Windows.Storage.Streams;

namespace QwenLocalChat_WinUI;

public sealed class HanhuaGpuNeedChangedEventArgs(HanhuaGpuNeed need, string? statusText) : EventArgs
{
    public HanhuaGpuNeed Need { get; } = need;
    public string? StatusText { get; } = statusText;
}

public sealed partial class HanhuaPanel : UserControl
{
    private readonly List<string> _log = [];
    private bool _logRefreshQueued;
    private bool _followJobLogOnLayout = true;
    private bool _changingLogViewport;
    private bool _logWrap = true;
    private bool _logFollow = true;
    private double? _sharedComposerHeight;
    private readonly HanhuaProcessHost _host = new();
    private readonly StringBuilder _detail = new();
    // The final script receipt describes what really changed. Do not replace it
    // with a generic success message after a zero exit code.
    private readonly Dictionary<HanhuaPhase, HanhuaProgressEvent> _completionReceipts = [];
    private readonly Stopwatch _elapsed = new();
    private Microsoft.UI.Dispatching.DispatcherQueueTimer? _elapsedTicker;
    private HanhuaJobStore? _store;
    private string? _pendingReadyCheckpoint;
    private HanhuaSessionStore? _sessionStore;
    private bool _sessionSavePending;
    private Func<LocalChatSettings>? _settings;
    private Func<bool>? _chatBusy;
    private Func<bool>? _videoBusy;
    private Func<HanhuaGpuNeed, CancellationToken, Task>? _prepareGpu;
    private Func<Task>? _releaseCancelledFillModel;
    private Func<string, Task<string?>>? _pickFolder;
    private Func<string?>? _fillModel;
    private Func<int?>? _fillPort;
    private CancellationTokenSource? _runCts;
    private HanhuaJob? _job;
    private IReadOnlyList<HanhuaPhase>? _runPhases;
    private bool _suppressEngine;
    private bool _suppressGlossary;
    private const int MaxGlossaryCharacters = 12_000;
    private HanhuaSessionWorkspace _sessions = HanhuaSessionWorkspace.FromJobs([]);
    private readonly SessionJobQueue<HanhuaQueuedStart> _queue = new(item => item.SessionId);
    private readonly Dictionary<string, List<string>> _sessionLogs = new(StringComparer.Ordinal);
    private readonly Dictionary<string, string> _sessionStatus = new(StringComparer.Ordinal);
    private string? _runningSessionId;
    private string _idleStatus = UiLanguage.Pick("就绪", "Ready");
    private readonly HashSet<string> _launchedUnityGames = new(StringComparer.OrdinalIgnoreCase);

    public HanhuaPanel()
    {
        InitializeComponent();
        HanhuaComposerMoreButton.Flyout = HanhuaMoreButton.Flyout;
        HanhuaCommandSurface.MinHeight = WorkspaceLayoutMetrics.CommandAreaHeight;
        HanhuaCommandSurface.SizeChanged += (_, e) =>
        {
            HanhuaMoreButton.Content = WorkspaceLayoutMetrics.NeedsShortComposerLabels(e.NewSize.Width)
                ? UiLanguage.Pick("更多", "More") : UiLanguage.Pick("汉化操作", "Task actions");
        };
        HanhuaComposerHost.SizeChanged += (_, e) =>
        {
            ArrangeHanhuaActions(e.NewSize.Width);
            ArrangeDuplicateConfirmActions(e.NewSize.Width);
            UpdateLandingTail();
            if (WorkspaceLayoutMetrics.NeedsShortComposerLabels(e.PreviousSize.Width)
                != WorkspaceLayoutMetrics.NeedsShortComposerLabels(e.NewSize.Width))
                UpdateButtons();
        };
        var game = WorkspaceLayoutMetrics.OptionText(GameTextKind, (string)GameTextKind.Content);
        var image = WorkspaceLayoutMetrics.OptionText(ImageKind, (string)ImageKind.Content);
        void FitKindLabels()
        {
            bool brief = KindBox.ActualWidth < 112;
            game.Text = brief ? UiLanguage.Pick("游戏", "Game") : AutomationProperties.GetName(GameTextKind);
            image.Text = brief ? UiLanguage.Pick("图片", "Image") : AutomationProperties.GetName(ImageKind);
        }
        FitKindLabels();
        KindBox.SizeChanged += (_, _) => FitKindLabels();
        HanhuaPickFolderSurface.SizeChanged += (_, _) => UpdateDirectoryPickerChrome();
        KindBox.SelectedIndex = 0;
        EngineBox.SelectedIndex = 0;
        HanhuaInputResizeBar.ResizeBy += ResizeInputArea;
        HanhuaInputResizeBar.RestoreAutomatic += RestoreAutomaticInputArea;
        Loaded += (_, _) =>
        {
            UpdateLandingTail();
            RefreshSegmentedSelectors();
            if (ViewingRunning) ApplyProgressUi();
        };
        Unloaded += (_, _) => HanhuaJobActivityRing.IsActive = false;
    }

    public bool IsBusy => _documentStop != null || _reviewRendering || _job?.Status is HanhuaJobStatus.Running or HanhuaJobStatus.Cancelling;
    public bool HasInterruptedWork { get; private set; }
    public event EventHandler? SessionsChanged;
    public IReadOnlyList<HanhuaSession> Sessions => _sessions.Sessions;
    public HanhuaSession ActiveSession => _sessions.Active;
    internal bool IsRunning(string id) => _runningSessionId == id && IsBusy;
    internal bool HasQueuedWork => _queue.Items.Count > 0;
    internal bool IsQueued(string id) => _queue.Position(id) is not null;

    // The shell owns the shared empty landing. This panel owns the honest handoff
    // into its workbench. A recovered task may have a glossary before any
    // source was selected. Merely switching to the Hanhua page is not work.
    internal bool HasStudioWork => ViewingRunning || WaitingSubmission is not null
        || HasTaskOrReceiptForActiveSession() || _log.Count > 0 || !string.IsNullOrWhiteSpace(SourcePath)
        || _sessions.Sessions.Count > 0 && _glossaryOnHome != _sessions.Active.Id
            && WorkspaceHistoryPolicy.HasHanhuaGlossary(_sessions.Active);

    private bool ViewingRunning => IsBusy && _runningSessionId == _sessions.Active.Id;
    public string? InterruptedWorkSummary { get; private set; }
    private TimeSpan DisplayElapsed => _elapsed.Elapsed;

    internal void ShowBackgroundNotice()
    {
        if (!IsBusy || !IsEmptyHanhuaWorkspace() || !IsIdleStatusText(HanhuaStatusBox.Text)) return;
        _backgroundNotice = UiLanguage.Pick("上一项任务仍在运行，新提交的任务会排队。", "Another task is running. New submissions will queue.");
        SetIdleStatus(_backgroundNotice);
    }

    private string? _backgroundNotice;

    private (string Session, string Text)? _modelError;

    internal void ClearModelError()
    {
        if (_modelError is not { } error) return;
        _modelError = null;
        if (!_sessionStatus.TryGetValue(error.Session, out var text) || text != error.Text) return;
        _sessionStatus.Remove(error.Session);
        if (_sessions.Active.Id == error.Session && !ViewingRunning && DisplayedJob() is null && HanhuaStatusBox.Text == text)
            SetIdleStatus(_idleStatus);
    }

    public void ShowWorkspaceNotice(string message) => ShowWorkspaceNotice(message, modelError: false);

    internal void ShowWorkspaceNotice(string message, bool modelError)
    {
        if (string.IsNullOrWhiteSpace(message) || _sessions.Sessions.Count == 0) return;

        // Session changes and picker feedback belong to this page. Do not replace a
        // queued, running, or terminal task result with an unrelated shell notice.
        if (ViewingRunning || DisplayedJob() is not null) return;

        var text = OneLine(message);
        if (modelError) _modelError = (_sessions.Active.Id, text);
        _sessionStatus[_sessions.Active.Id] = text;
        SetIdleStatus(text);
    }

    /// <summary>Refreshes customizable empty-state copy without hiding task feedback.</summary>
    public void SetIdleStatusText(string? text)
    {
        var previous = _idleStatus;
        _idleStatus = NormalizeIdleStatus(text);
        if (!ViewingRunning && DisplayedJob() is null
            && (string.IsNullOrWhiteSpace(HanhuaStatusBox.Text)
                || string.Equals(HanhuaStatusBox.Text, previous, StringComparison.Ordinal)
                || string.Equals(HanhuaStatusBox.Text, UiLanguage.Pick("等待开始", "Waiting to start"), StringComparison.Ordinal)))
        {
            HanhuaStatusBox.Text = _idleStatus;
            HanhuaStatusBox.Visibility = string.IsNullOrWhiteSpace(_idleStatus) ? Visibility.Collapsed : Visibility.Visible;
            AutomationProperties.SetName(HanhuaStatusBox, _idleStatus);
        }
        RefreshLandingChrome();
    }

    public event EventHandler<HanhuaGpuNeedChangedEventArgs>? GpuNeedChanged;
    public event EventHandler? WorkspaceContextChanged;
    public event Action<double?>? ComposerHeightChanged;
    public event Action<bool>? LogWrapChanged;
    public event Action<bool>? LogFollowChanged;

    public HanhuaKind CurrentKind => WaitingSubmission?.Kind ?? SelectedKind;
    public HanhuaEngine CurrentEngine => WaitingSubmission?.Engine ?? SelectedEngine;

    public void ApplyReadingLayout(ReadingLayoutPreferences preferences)
    {
        var value = ReadingLayoutPreferences.WithDefaults(preferences);
        _compactDensity = value.CompactDensity;
        _logWrap = value.LogWrap;
        _logFollow = value.LogFollow;
        JobLogWrapToggle.IsChecked = _logWrap;
        JobLogText.TextWrapping = _logWrap ? TextWrapping.Wrap : TextWrapping.NoWrap;
        JobLogScrollViewer.HorizontalScrollMode = _logWrap ? ScrollMode.Disabled : ScrollMode.Enabled;
        JobLogScrollViewer.HorizontalScrollBarVisibility = _logWrap ? ScrollBarVisibility.Disabled : ScrollBarVisibility.Auto;
        JobLogScrollViewer.Padding = value.CompactDensity ? new Thickness(6) : new Thickness(8);
        HanhuaComposerHost.Padding = WorkspaceLayoutMetrics.ComposerPadding(value.CompactDensity);
        ArrangeHanhuaActions(HanhuaComposerHost.ActualWidth);
        UpdateButtons();
        ApplyInputRatio();
        UpdateLogFollowChrome();
    }

    private bool _compactDensity;

    private bool StackedInspector => !WideHanhuaLayout.IsActive && HanhuaLayoutRoot.ActualHeight >= 470
        && HanhuaLayoutRoot.ActualWidth >= 320 && DuplicateConfirmBar.Visibility != Visibility.Visible
        && SourceReady;

    private bool SourceReady => !IsEmptyHanhuaWorkspace() && !ViewingRunning && WaitingSubmission is null
        && !HasTaskOrReceiptForActiveSession() && _log.Count == 0 && !string.IsNullOrWhiteSpace(SourcePath);

    private void ArrangeHanhuaActions(double width)
    {
        // The inspector contains both full-width type and engine selectors.
        var inspector = WideHanhuaLayout.IsActive;
        var stacked = StackedInspector;
        var tall = stacked || inspector && HanhuaLayoutRoot.ActualHeight >= 505
            && DuplicateConfirmBar.Visibility != Visibility.Visible;
        var tight = WorkspaceLayoutMetrics.CompactStudioCaptions(HanhuaLayoutRoot.ActualHeight);
        var shortJob = !tall && HanhuaLayoutRoot.ActualHeight < 610
            && HanhuaLayoutRoot.ActualWidth >= 320 && !IsEmptyHanhuaWorkspace();
        Grid.SetRow(CompactHanhuaEngineOptions, shortJob ? 1 : 3);
        CompactHanhuaEngineOptions.Margin = shortJob ? new Thickness(KindBox.ActualWidth > 0
            ? KindBox.ActualWidth + 10 : 122, 0, 0, 0) : new Thickness(0);
        CompactHanhuaEngineOptions.HorizontalAlignment = HorizontalAlignment.Left;
        CompactHanhuaOptions.HorizontalAlignment = HorizontalAlignment.Left;
        bool labels = !stacked || !tight;
        // The selected folder, both segmented controls and the glossary button
        // already carry their names. In a short stack reserve the first source row.
        HanhuaInspectorHeader.Visibility = HanhuaInspectorChoices.Visibility = HanhuaInspectorAdvancedChoices.Visibility = tall ? Visibility.Visible : Visibility.Collapsed;
        UpdateTaskMenuLayout();
        HanhuaFolderCaption.Visibility = tall && labels ? Visibility.Visible : Visibility.Collapsed;
        InspectorKindLabel.Visibility = InspectorEngineLabel.Visibility =
            labels ? Visibility.Visible : Visibility.Collapsed;
        HanhuaReviewSurface.Padding = stacked || shortJob ? new Thickness(12, 8, 12, 8) : new Thickness(20, 18, 20, 20);
        JobLogHeader.Margin = new Thickness(0, 0, 0, stacked || shortJob || _compactDensity ? 4 : 16);
        CompactHanhuaOptions.Visibility = CompactHanhuaEngineOptions.Visibility = tall ? Visibility.Collapsed : Visibility.Visible;
        var spacious = inspector && !_compactDensity && HanhuaLayoutRoot.ActualHeight >= 720;
        HanhuaFields.RowSpacing = shortJob ? 4 : stacked ? 6 : spacious ? 20 : tight ? 8 : 12;
        HanhuaInspectorChoices.Spacing = HanhuaInspectorAdvancedChoices.Spacing = stacked ? 3 : spacious ? 12 : tight ? 5 : 9;
        HanhuaPickFolderSurface.MinHeight = tall && !stacked && !tight ? 82 : 40;
        HanhuaPickFolderSurface.Padding = tall && !stacked && !tight ? new Thickness(14, 10, 14, 10) : new Thickness(7, 2, 7, 2);
        HanhuaComposerHost.Padding = shortJob || stacked ? new Thickness(12,9,12,10) : spacious ? new Thickness(20,18,20,18) : tall ? new Thickness(18) : WorkspaceLayoutMetrics.ComposerPadding(_compactDensity);
        HanhuaComposerHost.Margin = stacked ? new Thickness(0,12,0,0) : new Thickness(0);
        RefreshSegmentedSelectors();
    }

    private void ResizeInputArea(double delta)
    {
        if (delta == 0) return;
        var current = _sharedComposerHeight ?? HanhuaComposerHost.ActualHeight;
        ComposerHeightChanged?.Invoke(current + (WideHanhuaLayout.IsActive ? -delta : delta));
    }

    private void RestoreAutomaticInputArea()
    {
        ComposerHeightChanged?.Invoke(null);
    }

    public void SetSharedComposerHeight(double? height)
    {
        _sharedComposerHeight = height;
        ApplyInputRatio();
    }

    private void HanhuaLayoutRoot_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        RefreshLandingChrome();
        ArrangeHanhuaActions(HanhuaComposerHost.ActualWidth);
        ArrangeProgressSummary(e.NewSize.Width);
        UpdateLandingTail();
        ApplyInputRatio();
    }

    // The desktop workbench keeps its evidence column flexible and its task
    // controls readable.  One shared metric keeps video and Hanhua in step
    // while retaining the compact, stacked workbench below the breakpoint.
    private void ArrangeWorkbenchColumns()
    {
        if (WideHanhuaLayout.IsActive)
        {
            var availableWidth = HanhuaLayoutRoot.ActualWidth;
            HanhuaSettingsColumn.Width = new GridLength(WorkspaceLayoutMetrics.InspectorWidth(availableWidth));
            HanhuaResultColumn.Margin = new Thickness(0, 0, WorkspaceLayoutMetrics.InspectorGap(availableWidth), 0);
            return;
        }

        HanhuaSettingsColumn.Width = new GridLength(0);
        HanhuaResultColumn.Margin = new Thickness(0);
    }

    private void ArrangeProgressSummary(double availableWidth)
    {
        if (HanhuaProgressSummary is null || HanhuaProgressLine is null) return;

        // The phase label is localized while the bar deliberately keeps a readable
        // fixed width. At compact widths, place the bar below the phase instead of
        // letting either one be clipped by the status surface.
        var stack = availableWidth is > 0 and < 520;
        HanhuaProgressSummary.Orientation = stack ? Orientation.Vertical : Orientation.Horizontal;
        HanhuaProgressSummary.Spacing = stack ? 4 : 8;
    }

    private void UpdateEmptyPathDetails()
    {
        if (HanhuaIntroduction is null || SourcePathText is null) return;
        var path = SourcePathText.Text.Trim();
        if (!_customLanding && !SourceReady) HanhuaIntroduction.Description = path.Length > 0 ? path
            : UiLanguage.Pick("选好后在这里浏览原文，翻译完成即可逐句校对。",
                "Choose a source to review the original and completed translation here.");
        UpdateDirectoryPickerChrome();
    }

    private void KindSegment_Click(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { Tag: string tag })
        {
            SelectTagged(KindBox, tag);
            RefreshSegmentedSelectors();
        }
    }

    private void EngineSegment_Click(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { Tag: string tag })
        {
            SelectTagged(EngineBox, tag);
            RefreshSegmentedSelectors();
        }
    }

    private void RefreshSegmentedSelectors()
    {
        if (HanhuaGameSegment is null) return;
        var image = SelectedKind == HanhuaKind.Image;
        HanhuaGameSegment.Content = UiLanguage.Pick("游戏汉化", "Game translation");
        HanhuaImageSegment.Content = UiLanguage.Pick("图片汉化", "Image translation");
        HanhuaLocalSegment.Content = UiLanguage.Pick("本机", "Local");
        HanhuaCloudSegment.Content = UiLanguage.Pick("云端", "Cloud");
        InspectorTitle.Text = UiLanguage.Pick("汉化设置", "Translation settings");
        InspectorEngineLabel.Text = UiLanguage.Pick("翻译引擎", "Engine");
        InspectorKindLabel.Text = UiLanguage.Pick("汉化类型", "Content type");
        HanhuaFolderCaption.Text = image ? UiLanguage.Pick("图片或目录", "Images or folder") : UiLanguage.Pick("原文目录", "Source folder");
        HanhuaGlossaryQuickButton.Content = UiLanguage.Pick("编辑本任务术语表", "Edit task glossary");
        HanhuaGameSegment.IsEnabled = HanhuaImageSegment.IsEnabled = KindBox.IsEnabled;
        HanhuaLocalSegment.IsEnabled = HanhuaCloudSegment.IsEnabled = EngineBox.IsEnabled;
        RefreshGameIntroduction();
        ApplySegmentChrome(HanhuaGameSegment, !image);
        ApplySegmentChrome(HanhuaImageSegment, image);
        var cloud = SelectedEngine == HanhuaEngine.Aliyun;
        ApplySegmentChrome(HanhuaLocalSegment, !cloud);
        ApplySegmentChrome(HanhuaCloudSegment, cloud);
    }

    private static void ApplySegmentChrome(Button button, bool selected)
    {
        button.Background = (Brush)Application.Current.Resources[selected ? "ChoiceSelectedBrush" : "TransparentBrush"];
        button.BorderBrush = (Brush)Application.Current.Resources[selected ? "ReadingEdgeBrush" : "TransparentBrush"];
        button.FontWeight = selected ? Microsoft.UI.Text.FontWeights.SemiBold : Microsoft.UI.Text.FontWeights.Normal;
    }

    private void SourcePathSizeChanged(object sender, SizeChangedEventArgs args)
    {
        // Wait for the new extent after binding a path or resizing the inspector.
        DispatcherQueue.TryEnqueue(() =>
        {
            if (!IsLoaded || SourcePathViewport.ActualWidth <= 0) return;
            var available = SourcePathViewport.ActualWidth + SourcePathEllipsis.ActualWidth;
            SourcePathEllipsis.Visibility = SourcePathText.ActualWidth > available + 1
                ? Visibility.Visible : Visibility.Collapsed;
            SourcePathViewport.ChangeView(SourcePathViewport.ScrollableWidth, null, null, true);
        });
    }

    private string SourcePath => SourcePathText.Text.Trim();

    private bool PrimaryPicksImage => SelectedKind == HanhuaKind.Image
        && (SourcePath.Length == 0 || HanhuaImageFiles.IsSingleImage(SourcePath));

    private void SetSourcePath(string? path)
    {
        SourcePathText.Text = path?.Trim() ?? string.Empty;
        UpdateEmptyPathDetails();
    }

    private void UpdateDirectoryPickerChrome()
    {
        if (HanhuaPickFolderSurface is null) return;
        var imageMode = SelectedKind == HanhuaKind.Image;
        var single = PrimaryPicksImage;
        var kind = single ? UiLanguage.Pick("单张图片", "image")
            : imageMode ? UiLanguage.Pick("图片目录", "image folder") : UiLanguage.Pick("游戏目录", "game folder");
        var hasSource = !string.IsNullOrWhiteSpace(SourcePath);
        var action = hasSource
            ? UiLanguage.IsEnglish ? $"Change {kind}" : $"更换{kind}"
            : UiLanguage.IsEnglish ? $"Choose {kind}" : $"选择{kind}";
        var pickerWidth = HanhuaPickFolderSurface.ActualWidth;
        bool brief = pickerWidth is > 0 and < 245
            || hasSource && (WorkspaceLayoutMetrics.StackComposerActions(pickerWidth)
                || WorkspaceLayoutMetrics.NeedsShortComposerLabels(pickerWidth));
        HanhuaPickFolderLabel.Visibility = hasSource || HanhuaPickFolderSurface.ActualWidth is > 0 and < 128
            ? Visibility.Collapsed : Visibility.Visible;
        HanhuaPickFolderLabel.Text = brief
            ? single ? UiLanguage.Pick("图片", "Image") : UiLanguage.Pick("目录", "Folder")
            : action;
        HanhuaSourceIcon.Glyph = single ? "\uEB9F" : "\uE8B7";
        HanhuaAlternateImageSource.Visibility = imageMode ? Visibility.Visible : Visibility.Collapsed;
        var alternate = single
            ? UiLanguage.Pick("选择图片目录", "Choose image folder")
            : UiLanguage.Pick("选择单张图片", "Choose image");
        HanhuaAlternateImageSource.Content = WorkspaceLayoutMetrics.StackComposerActions(HanhuaComposerHost.ActualWidth)
            ? single ? UiLanguage.Pick("目录", "Folder") : UiLanguage.Pick("图片", "Image")
            : alternate;
        AutomationProperties.SetName(HanhuaAlternateImageSource, alternate);
        ToolTipService.SetToolTip(HanhuaAlternateImageSource, alternate);
        HanhuaSourceDetails.Visibility = hasSource ? Visibility.Visible : Visibility.Collapsed;
        HanhuaSourceNameText.Text = hasSource ? SourceCaption(SourcePath) : string.Empty;
        if (hasSource && string.IsNullOrWhiteSpace(HanhuaSourceNameText.Text)) HanhuaSourceNameText.Text = SourcePath;
        AutomationProperties.SetName(SourcePathText, UiLanguage.Pick("汉化来源", "Translation source"));
        AutomationProperties.SetName(HanhuaPickFolderSurface,
            hasSource ? $"{action}  {SourcePath}" : action);
        ToolTipService.SetToolTip(HanhuaPickFolderSurface,
            hasSource ? SourcePath : brief ? action : null);
    }

    private void ApplyInputRatio()
    {
        // A confirmation always sizes to its content. Reserve the inactive
        // resize handle's space for the task status until editing resumes.
        var confirming = DuplicateConfirmBar?.Visibility == Visibility.Visible;
        // A resizer between equal-height desktop cards reads as a broken frame.
        // Keep the existing manual-height affordance on compact layouts only.
        HanhuaInputResizeBar.Visibility = confirming || WideHanhuaLayout.IsActive || StackedInspector
            ? Visibility.Collapsed : Visibility.Visible;
        if (confirming || WideHanhuaLayout.IsActive || StackedInspector || _sharedComposerHeight is null)
        {
            HanhuaComposerHost.MinHeight = WideHanhuaLayout.IsActive ? 170 : 0;
            HanhuaComposerRow.Height = GridLength.Auto;
            return;
        }

        // Keep the shared size unless the source and actions need more space.
        // The Auto row measures the localized controls at their current width.
        HanhuaComposerRow.Height = GridLength.Auto;
        HanhuaComposerHost.MinHeight = _sharedComposerHeight.Value;
    }

    private void ArrangeDuplicateConfirmActions(double cardWidth)
    {
        if (DuplicateConfirmGrid is null || DuplicateConfirmActions is null) return;

        // The duplicate explanation is localized and can be long. Below this card
        // width, reserve a full line for the three decisions instead of forcing the
        // explanation into an unusably narrow column beside them.
        var stack = cardWidth is > 0 and < 520;
        Grid.SetRow(DuplicateConfirmActions, stack ? 1 : 0);
        Grid.SetColumn(DuplicateConfirmActions, stack ? 0 : 1);
        Grid.SetColumnSpan(DuplicateConfirmActions, stack ? 2 : 1);
        DuplicateConfirmGrid.RowDefinitions[1].Height = stack ? GridLength.Auto : new GridLength(0);
    }

    internal WorkspaceIntroduction Introduction => HanhuaIntroduction;

    private bool IsEmptyHanhuaWorkspace() => !HasStudioWork;

    // A saved job id can outlive the job store. Only a resolved record or
    // the saved result warrants a workbench. Never read the store in layout.
    private string? _restoredJobId;
    private bool HasTaskOrReceiptForActiveSession()
        => _sessions.Sessions.Count > 0 && _sessions.Active.JobId is { } id
           && (id == _restoredJobId || TranslationResults.IsCurrent(_sessions.Active));

    private bool IsIdleStatusText(string? text)
        => string.IsNullOrWhiteSpace(text)
           || string.Equals(text, UiLanguage.Pick("就绪", "Ready"), StringComparison.Ordinal)
           || string.Equals(text, UiLanguage.Pick("等待开始", "Waiting to start"), StringComparison.Ordinal);

    private void RefreshLandingChrome()
    {
        if (HanhuaLayoutRoot is null) return;
        var landing = IsEmptyHanhuaWorkspace();
        // New jobs need the same left evidence / right decision layout as active
        // jobs.  The illustration on the left is an honest empty state, while the
        // controls on the right remain immediately actionable.
        WideHanhuaLayout.IsActive = HanhuaLayoutRoot.ActualWidth >= 860
            && HanhuaLayoutRoot.ActualHeight >= 440;
        ArrangeWorkbenchColumns();
        // Switching sessions can change the content without a window resize.
        // Do not leave the previous session's tall inspector over a job log.
        if (HanhuaInspectorHeader.Visibility == Visibility.Visible && !WideHanhuaLayout.IsActive && !StackedInspector
            || HanhuaInspectorHeader.Visibility != Visibility.Visible && StackedInspector)
        {
            ArrangeHanhuaActions(HanhuaComposerHost.ActualWidth);
            ApplyInputRatio();
        }
        var sourceReady = SourceReady;
        // Picking a source should hide the idle placeholder, never the reason
        // a start was refused (missing connection, checkpoint, file or approval).
        HanhuaTaskProgressSurface.Visibility = (!landing && !sourceReady) || !IsIdleStatusText(HanhuaStatusBox.Text)
            ? Visibility.Visible
            : Visibility.Collapsed;
        // A source may already have a recoverable translation even before this task runs.
        bool showCommands = !landing && !sourceReady || CatchUpHanhuaButton.Visibility == Visibility.Visible;
        HanhuaCommandSurface.Visibility = showCommands ? Visibility.Visible : Visibility.Collapsed;
        UpdateTaskMenuLayout();
        // Preserve the shared one-row height but allow e.g. Save and Review to wrap at large type.
        HanhuaLayoutRoot.RowDefinitions[4].Height = showCommands ? GridLength.Auto : new GridLength(0);
        JobLogTitle.Text = WorkspaceLayoutMetrics.NeedsShortComposerLabels(HanhuaResultColumn.ActualWidth)
            ? landing || sourceReady ? "Review" : "Log"
            : landing || sourceReady ? UiLanguage.Pick("原译文校对", "Review translation") : UiLanguage.Pick("译文日志", "Translation log");
        JobLogHeader.Visibility = !WideHanhuaLayout.IsActive && !StackedInspector && (landing || sourceReady) ? Visibility.Collapsed : Visibility.Visible;
        HanhuaResultHeaderActions.Visibility = landing || sourceReady ? Visibility.Collapsed : Visibility.Visible;
    }

    private void UpdateTaskMenuLayout()
    {
        // Use one menu, anchored in the card only when the command strip isn't present.
        // The source can provide extra tools, e.g. checking a Unity installation.
        bool inline = HanhuaCommandSurface.Visibility != Visibility.Visible;
        bool directGlossary = HanhuaInspectorAdvancedChoices.Visibility == Visibility.Visible;
        HanhuaMoreGlossaryItem.Visibility = directGlossary ? Visibility.Collapsed : Visibility.Visible;
        bool onlyGuidance = directGlossary && HanhuaMoreButton.Flyout is MenuFlyout menu
            && !menu.Items.Any(item => item.Visibility == Visibility.Visible && item != HanhuaMoreInfoItem);
        HanhuaComposerMoreButton.Visibility = inline && !onlyGuidance ? Visibility.Visible : Visibility.Collapsed;
        HanhuaComposerInfoButton.Visibility = inline && onlyGuidance ? Visibility.Visible : Visibility.Collapsed;
        HanhuaSubmitActions.ColumnSpacing = inline ? 10 : 0;
    }

    private void UpdateLandingTail()
    {
        if (HanhuaComposerHost is null) return;
        bool landing = IsEmptyHanhuaWorkspace();
        var sourceReady = SourceReady;
        HanhuaIntroduction.Visibility = landing || sourceReady ? Visibility.Visible : Visibility.Collapsed;
        if (landing || sourceReady) RefreshGameIntroduction();
        ShowSourceSample(sourceReady);
        HanhuaInputResizeBar.ShowReset(!landing || _sharedComposerHeight.HasValue);
        var columnWidth = WorkspaceLayoutMetrics.LandingColumnWidth(HanhuaLayoutRoot.ActualWidth);
        Introduction.MaxWidth = landing ? columnWidth : double.PositiveInfinity;
        HanhuaComposerHost.MaxWidth = HanhuaInputResizeBar.MaxWidth = landing ? columnWidth : double.PositiveInfinity;
        if (WideHanhuaLayout.IsActive)
        {
            HanhuaLandingTailRow.Height = new GridLength(1, GridUnitType.Star);
            return;
        }
        WorkspaceIntroduction.ArrangeTail(
            HanhuaLandingTailRow,
            landing,
            HanhuaLayoutRoot.ActualHeight - HanhuaLayoutRoot.RowDefinitions[4].ActualHeight,
            HanhuaComposerHost,
            manualCardHeight: _sharedComposerHeight,
            naturalCardHeight: WorkspaceLayoutMetrics.ComposerNaturalCardHeight(HanhuaComposerHost, HanhuaComposerGrid),
            minimumContentHeight: WorkspaceLayoutMetrics.MinimumLandingContentHeight);
    }

    public void Configure(
        Func<LocalChatSettings> settings,
        Func<bool> chatBusy,
        Func<bool> videoBusy,
        Func<HanhuaGpuNeed, CancellationToken, Task> prepareGpu,
        Func<Task> releaseCancelledFillModel,
        Func<string, Task<string?>> pickFolder,
        string localChatRoot,
        Func<string?>? fillModel = null,
        Func<int?>? fillPort = null)
    {
        string? restoredStatus = null;
        _settings = settings;
        _apiCatalog = new ChatApiStore(localChatRoot, WorkspaceKind.Hanhua);
        _chatBusy = chatBusy;
        _videoBusy = videoBusy;
        _prepareGpu = prepareGpu;
        _releaseCancelledFillModel = releaseCancelledFillModel;
        _pickFolder = pickFolder;
        _fillModel = fillModel;
        _fillPort = fillPort;
        _comicLibraryRoot = localChatRoot;
        _store = new HanhuaJobStore(HanhuaJobStore.DefaultPath(localChatRoot));
        RefreshComposerHint();
        var freshInterrupt = _store.MarkInterruptedIfRunning(ReportHistoryError);
        var jobsReadable = _store.TryLoad(out var snapshot);
        var jobs = snapshot.Jobs;
        if (freshInterrupt is not null)
        {
            // A read-only file may still say Running. Never restore its inputs
            // over the editable form just because the status could not be saved.
            jobs = jobs.Select(job => job.Id == freshInterrupt.Id ? freshInterrupt : job).ToArray();
            HasInterruptedWork = true;
            InterruptedWorkSummary = UiLanguage.Pick("有未完成的汉化任务。打开汉化页后可继续，不会自动开始。", "A translation job was interrupted. Open Translation to continue. It will not start automatically.");
            restoredStatus = freshInterrupt.Message ?? UiLanguage.Pick("上次汉化未完成。", "The previous translation was not completed.");
            _job = freshInterrupt;
        }
        else
        {
            HasInterruptedWork = false;
            InterruptedWorkSummary = null;
            var parked = jobs
                .Where(job => job.Status == HanhuaJobStatus.Interrupted && job.CanResume)
                .OrderByDescending(job => job.UpdatedUtc)
                .FirstOrDefault();
            if (parked is not null)
            {
                restoredStatus = parked.GameReady == true
                    ? UiLanguage.Pick("贴图检查中断，已写入的中文副本仍可启动。", "Texture scan interrupted. The translated copy is still available.")
                    : UiLanguage.Pick("上次汉化未完成。点「开始汉化」可从当前步骤继续。", "The previous translation was not completed. Select Start translation to continue from the current step.");
                _job = parked;
            }
            else
            {
                var catchUp = HanhuaCatchUp.Latest(jobs);
                if (catchUp is not null)
                {
                    _job = catchUp;
                    restoredStatus = HanhuaCompletion.RestoredMessage(
                        catchUp,
                        catchUp.Kind == HanhuaKind.Image
                            ? UiLanguage.Pick("上次图片汉化可点补翻译，或点开始汉化选择接着上次/全新。", "For the previous image translation, choose Catch up or Start translation to continue or start fresh.")
                            : UiLanguage.Pick("点「开始汉化」可更新游戏的预译资源和启动器。", "Select Start translation to update the game's pretranslated assets and launcher."));
                }
            }
        }
        _sessionStore = new HanhuaSessionStore(Path.Combine(localChatRoot, "data", "hanhua-sessions.json"));
        var restored = _sessionStore.Load(
            jobs,
            HanhuaEngineCodec.Parse(settings().HanhuaEngine), settings().NewHanhuaKind, jobsReadable);
        _sessions = restored.Workspace;
        _queue.ReplaceAll(restored.Queue);
        foreach (var job in restored.UnconfirmedJobs) PersistJob(job);
        foreach (var completed in restored.RecoveredResults)
        {
            PersistJob(completed);
            if (_job?.Id != completed.Id) continue;
            _job = completed;
            HasInterruptedWork = false;
            InterruptedWorkSummary = null;
            restoredStatus = null;
        }
        if (_job is { IsActive: false } parkedJob && !_sessions.Sessions.Any(s => s.JobId == parkedJob.Id)
            && _sessions.Shelved.Any(e => e.Session.JobId == parkedJob.Id))
        {
            _job = null;
            restoredStatus = null;
            HasInterruptedWork = false;
            InterruptedWorkSummary = null;
        }
        HanhuaSession? recoveredSession = null;
        if (_job is not null)
        {
            var match = _sessions.Sessions.FirstOrDefault(session => session.JobId == _job.Id);
            if (match is null)
            {
                _sessions.Append(HanhuaSessionWorkspace.FromJob(_job));
                match = _sessions.Sessions.First(session => session.JobId == _job.Id);
            }
            recoveredSession = match;
            if (!restored.HasSavedSessions)
                _sessions.Select(match.Id);
        }
        ApplyActiveSessionToForm();
        if (_job is not null && recoveredSession is not null && restoredStatus is not null)
            RestoreRecoveredJobState(recoveredSession.Id, _job, restoredStatus);
        PersistSessions(SessionSave.Open);
        UpdateButtons();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
    }

    private static bool IsHistoryError(Exception error) =>
        error is IOException or UnauthorizedAccessException or JsonException;

    private static string HistorySaveWarning => UiLanguage.Pick(
        "汉化记录暂时无法保存。请检查文件是否被占用及磁盘空间。",
        "Translation history could not be saved. Check file access and free disk space.");

    private static string TranslationIdentityWarning => UiLanguage.Pick(
        "汉化会话或队列编号异常，原记录已保留。新稿尚未保存，请修复 hanhua-sessions.json 后重试退出。",
        "Invalid translation session or queue IDs. History is unchanged. New drafts are unsaved. Repair hanhua-sessions.json and try exiting again.");

    private void ReportHistoryError(Exception error) =>
        AppendLog(HistorySaveWarning, diagnosticLine: error.ToString());

    private bool PersistJob(HanhuaJob job, bool progressOnly = false)
    {
        try
        {
            _store?.Upsert(job);
            return true;
        }
        catch (Exception error) when (IsHistoryError(error))
        {
            // The next progress event and the terminal receipt both retry. A
            // temporarily unavailable history must not kill a healthy worker.
            if (!progressOnly) ReportHistoryError(error);
            else lock (_detail) _detail.AppendLine(error.Message);
            return false;
        }
    }

    // Checking for the old queue before a command is not an edit. A failed
    // check must neither create a pending draft nor clear an earlier one.
    private enum SessionSave { Edit, Open, RetryRead, Close }

    private void PersistSessions(SessionSave reason = SessionSave.Edit)
    {
        if (_sessionStore is null) return;
        try
        {
            HanhuaSessionState? recovered = null;
            var jobsPending = _sessionStore.JobsReadPending;
            if (reason == SessionSave.Close)
                recovered = _sessionStore.SaveWindowDraft(_sessions, _queue.Items, _store);
            else if (jobsPending && reason != SessionSave.Open && _store is not null)
                recovered = _sessionStore.SaveAfterJobRead(_sessions, _store);
            else _sessionStore.Save(_sessions, _queue.Items);
            if (recovered is not null)
            {
                if (jobsPending)
                    foreach (var completed in recovered.RecoveredResults) PersistJob(completed);
                // Another workspace may still veto closing. Future saves need the
                // complete session list and the original submitted queue.
                _sessions = recovered.Workspace;
                _queue.ReplaceAll(recovered.Queue);
                foreach (var id in _sessionStatus.Where(pair => pair.Value == TranslationIdentityWarning).Select(pair => pair.Key).ToArray())
                    _sessionStatus.Remove(id);
                if (_glossaryOwner != _sessions.Active.Id) ApplyActiveSessionToForm();
                else if (HanhuaStatusBox.Text == TranslationIdentityWarning) SetIdleStatus(_idleStatus);
                if (HanhuaGlossaryEntryStatus?.Text == TranslationIdentityWarning) RefreshGlossaryEntries();
                RefreshQueueNotice();
                UpdateButtons();
                SessionsChanged?.Invoke(this, EventArgs.Empty);
            }
            _sessionSavePending = false;
        }
        catch (HistoryIdentityException error)
        {
            if (reason == SessionSave.Open || !_sessionSavePending)
                AppendLog(TranslationIdentityWarning, diagnosticLine: error.ToString());
            if (reason == SessionSave.Edit) _sessionSavePending = true;
            ShowWorkspaceNotice(TranslationIdentityWarning);
            if (HanhuaGlossaryEditor.Visibility == Visibility.Visible) SetGlossaryNotice(TranslationIdentityWarning);
            if (reason == SessionSave.Close) throw;
        }
        catch (Exception error) when (IsHistoryError(error))
        {
            if (reason == SessionSave.Edit) _sessionSavePending = true;
            ReportHistoryError(error);
        }
    }

    internal bool TrySaveWindowDraft()
    {
        if (SaveDocumentDraft?.Invoke() == false) return false;
        if (_sessionStore is null || _sessions.Sessions.Count == 0) return true;
        var active = _sessions.Active;
        // A final bulk edit can still be waiting for TextChanged. Never submit the
        // search or single-term fields, or copy text from a different task.
        if (!_suppressGlossary && _glossaryOwner == active.Id &&
            _boundGlossaryText != GlossaryLineEndings(HanhuaGlossaryBox.Text))
        {
            var glossary = GlossaryForDraft();
            if (glossary != active.Glossary)
            {
                _sessions.Remember(active with { Glossary = glossary });
                _sessionSavePending = true;
            }
        }
        if (!_sessionSavePending) return true;
        PersistSessions(SessionSave.Close);
        if (_sessionSavePending && HanhuaGlossaryEditor.Visibility == Visibility.Visible)
            SetGlossaryNotice(HistorySaveWarning);
        return !_sessionSavePending;
    }

    public void NewSession()
    {
        CaptureActiveForm();
        var preferences = _settings?.Invoke() ?? LocalChatSettings.SafeDefaults;
        _sessions.NewSession(HanhuaEngineCodec.Parse(preferences.HanhuaEngine), preferences.NewHanhuaKind);
        ApplyActiveSessionToForm();
        PersistSessions();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
    }

    public bool DeleteActiveSession(out string? blocked)
    {
        if (_sessionStore?.JobsReadPending == true)
        {
            PersistSessions(SessionSave.RetryRead);
            if (_sessionStore.JobsReadPending) { blocked = HistorySaveWarning; return false; }
        }
        if (ViewingRunning)
        {
            blocked = UiLanguage.Pick("先取消正在运行的汉化，再删除这个任务。", "Cancel the running translation before deleting this task.");
            return false;
        }
        var active = _sessions.Active;
        if (_sessions.Sessions.Count <= 1)
        {
            blocked = UiLanguage.Pick("至少保留一个汉化任务。", "Keep at least one translation task.");
            return false;
        }
        if (IsQueued(active.Id)) CancelQueuedStart();
        var saved = ChangeHistory(active.Id, restore: false, deleted: true);
        blocked = saved ? null : HistorySaveWarning;
        return saved;
    }

    public bool TryActivateSession(string id)
    {
        if (_sessions.Sessions.All(session => session.Id != id)) return false;
        if (id == _sessions.Active.Id) return true;
        var changed = CaptureActiveForm();
        _sessions.Select(id);
        ApplyActiveSessionToForm();
        PersistSessions(!changed && _sessionStore?.JobsReadPending == true ? SessionSave.RetryRead : SessionSave.Edit);
        return true;
    }

    private bool CaptureActiveForm(HanhuaSessionWorkspace? destination = null)
    {
        if (_sessions.Sessions.Count == 0) return false;
        var active = _sessions.Active;
        _sessionLogs[active.Id] = _log.ToList();
        if (_backgroundNotice is not null && HanhuaStatusBox.Text == _backgroundNotice)
            _sessionStatus.Remove(active.Id);
        else
            _sessionStatus[active.Id] = HanhuaStatusBox.Text;
        var form = active with
        {
            SourcePath = SourcePath,
            Kind = SelectedKind,
            Engine = SelectedEngine,
            Title = SourceCaption(WaitingSubmission?.SourcePath ?? SourcePath),
            Glossary = GlossaryForDraft(),
        };
        // Displaying an old path or glossary can trim it or normalize line endings.
        // While waiting for the queue, keep the original if only selection changed.
        var changed = form.SourcePath != (active.SourcePath?.Trim() ?? "") || form.Kind != active.Kind ||
            form.Engine != active.Engine || (form.Glossary != active.Glossary &&
                _boundGlossaryText != GlossaryLineEndings(HanhuaGlossaryBox.Text));
        if (changed || _sessionStore?.JobsReadPending != true) (destination ?? _sessions).Remember(form);
        return changed;
    }

    private void ApplyActiveSessionToForm()
    {
        // Two tasks can have the same kind. Changing tasks need not raise
        // SelectionChanged, but the old task's decision must never follow it.
        HideDuplicateConfirm();
        var active = _sessions.Active;
        SetSourcePath(active.SourcePath);
        _suppressEngine = true;
        SelectTagged(KindBox, active.Kind == HanhuaKind.Image ? "image" : "game");
        SelectTagged(EngineBox, HanhuaEngineCodec.ToJson(active.Engine));
        RestoreGlossaryEditor(active.Id, active.Glossary ?? "");
        _suppressEngine = false;
        RefreshComposerHint();
        _log.Clear();
        if (_sessionLogs.TryGetValue(active.Id, out var lines))
            _log.AddRange(lines);
        var restored = DisplayedJob();
        _restoredJobId = restored?.Id;
        RenderJobLog(resetScroll: true);
        if (ViewingRunning) ApplyProgressUi();
        else if (WaitingSubmission is null && restored is null && active.ResultStatus is not null
            && !TranslationResults.IsCurrent(active))
        {
            var name = HanhuaSession.TitleFor(active.ResultSourcePath);
            SetIdleStatus(UiLanguage.Pick($"当前素材尚未提交。选回「{name}」可查看上次结果。",
                $"Not submitted. Select “{name}” to see the previous result."));
        }
        else if (restored is { Status: HanhuaJobStatus.Succeeded } && !TranslationResults.Exists(restored.OutputPath))
            SetIdleStatus(TranslationResults.Missing);
        else SetIdleStatus(_sessionStatus.TryGetValue(active.Id, out var status)
            ? status
            : HanhuaCompletion.RestoredMessage(restored, _idleStatus));
        RefreshQueueNotice();
        UpdateButtons();
        WorkspaceContextChanged?.Invoke(this, EventArgs.Empty);
        _ = ShowPreviewAsync(restored);
    }

    private HanhuaJob? StudioIndexedJob(HanhuaJob? current)
    {
        if (current is not { Kind: HanhuaKind.Game, Status: HanhuaJobStatus.Succeeded, OutputPath: { Length: > 0 } output } job)
            return current;
        if (job.WorkPath is { Length: > 0 } work && File.Exists(Path.Combine(work,"locations.json"))) return job;
        if (_settings?.Invoke() is not { } settings) return null;
        var folder = HanhuaCommand.ReviewWork(settings,output);
        return File.Exists(Path.Combine(folder,"locations.json")) ? job with { WorkPath = folder } : null;
    }

    internal HanhuaJob? StudioGameJob => StudioIndexedJob(DisplayedJob()) is
        { Kind: HanhuaKind.Game, Status: HanhuaJobStatus.Succeeded } game ? game : null;

    internal HanhuaJob? StudioJob(string session)
        => Sessions.FirstOrDefault(s => s.Id == session) is { } current &&
            SavedJob(current) is { } job && TranslationResults.SameWork(current.Kind,current.SourcePath,job.Kind,job.SourcePath)
                ? StudioIndexedJob(job) : null;

    private HanhuaJob? DisplayedJob()
    {
        if (ViewingRunning) return _job;
        if (_sessions.Sessions.Count == 0) return null;
        var job = SavedJob(_sessions.Active);
        return job is null || job.IsActive || TranslationResults.SameWork(SelectedKind, SourcePath, job.Kind, job.SourcePath)
            ? job : null;
    }

    private HanhuaJob? SavedJob(HanhuaSession active)
    {
        if (active.JobId is not null && _store is not null)
        {
            if (_sessions.JobIdFor(active, _queue.Items) is not { } jobId) return null;
            var current = _store.Load().Jobs.FirstOrDefault(job => job.Id == jobId);
            if (current is not null && HanhuaSessionWorkspace.NewerResult(active, current) is { } completed)
                return completed;
            if (current is { IsActive: true } && _job is { IsActive: false } latest && current.Id == latest.Id
                && latest.UpdatedUtc >= current.UpdatedUtc) return latest;
            if (current is not null) return current;
        }
        return HanhuaSessionWorkspace.RestoredResult(active);
    }

    private void RestoreRecoveredJobState(string sessionId, HanhuaJob job, string status)
    {
        _sessionStatus[sessionId] = status;
        if (_sessions.Active.Id != sessionId || DisplayedJob()?.Id != job.Id) return;
        RenderJobLog(resetScroll: true);
        SetIdleStatus(status);
    }

    public async Task ShutdownAsync()
    {
        _shuttingDown = true;
        if (_documentStop != null) await StopDocumentAsync();
        else if (IsBusy) await CancelAsync();
    }

    private HanhuaKind SelectedKind
        => KindBox.SelectedItem is ComboBoxItem { Tag: "image" } ? HanhuaKind.Image : HanhuaKind.Game;

    private HanhuaEngine SelectedEngine
        => HanhuaEngineCodec.Parse(EngineBox.SelectedItem is ComboBoxItem { Tag: string tag } ? tag : HanhuaEngineCodec.Local);

    private string ActiveGlossary => NormalizeGlossary(HanhuaGlossaryBox.Text);

    private string GlossaryForDraft()
    {
        var text = ActiveGlossary;
        return text.Length <= MaxGlossaryCharacters ? text : _sessions.Active.Glossary;
    }

    private static string GlossaryLineEndings(string? value)
        => (value ?? "").Replace("\r\n", "\n").Replace('\r', '\n');

    private static string[] GlossaryLines(string? value) => GlossaryLineEndings(value).Split('\n');

    private static string NormalizeGlossary(string? value)
        => string.Join('\n', GlossaryLines(value).Select(line => line.Trim()).Where(line => line.Length > 0));

    private static void ValidateGlossaryLength(string glossary)
    {
        if (glossary.Length > MaxGlossaryCharacters)
            throw new ArgumentException(UiLanguage.IsEnglish
                ? $"The glossary supports at most {MaxGlossaryCharacters:N0} characters to stay within the Windows process-environment limit. Split it before importing."
                : $"术语表最多 {MaxGlossaryCharacters:N0} 个字符，避免超过 Windows 进程环境限制。请拆分后再导入。");
    }

    private Button? _glossaryReturn;

    private void HanhuaGlossaryButton_Click(object sender, RoutedEventArgs e)
    {
        if (HanhuaGlossaryEditor.Visibility == Visibility.Visible)
        {
            DismissGlossary();
            return;
        }
        _glossaryReturn = ReferenceEquals(sender, HanhuaGlossaryQuickButton) ? HanhuaGlossaryQuickButton : TaskMenuAnchor;
        GlossaryBackdrop.Visibility = HanhuaGlossaryEditor.Visibility = Visibility.Visible;
        RefreshGlossaryEntries();
        // The native menu restores focus to its anchor when it closes.
        DispatcherQueue.TryEnqueue(DispatcherQueuePriority.Low, () =>
        {
            if (HanhuaGlossaryEditor.Visibility == Visibility.Visible)
                HanhuaGlossarySearchBox.Focus(FocusState.Programmatic);
        });
    }

    private void Glossary_KeyDown(object sender, Microsoft.UI.Xaml.Input.KeyRoutedEventArgs e)
    {
        if (e.Handled || e.Key != Windows.System.VirtualKey.Escape) return;
        e.Handled = true;
        DismissGlossary();
    }

    private void GlossaryBackdrop_Tapped(object sender, Microsoft.UI.Xaml.Input.TappedRoutedEventArgs e)
    {
        e.Handled = true;
        DismissGlossary();
    }

    private void DismissGlossary()
    {
        GlossaryBackdrop.Visibility = HanhuaGlossaryEditor.Visibility = Visibility.Collapsed;
        if (_glossaryReturn?.Focus(FocusState.Programmatic) != true
            && !HanhuaGlossaryQuickButton.Focus(FocusState.Programmatic))
            TaskMenuAnchor.Focus(FocusState.Programmatic);
        _glossaryReturn = null;
        // Clearing the last term can make the task empty again. Keep the editor
        // reachable until the user has finished typing a replacement.
        if (string.IsNullOrWhiteSpace(SourcePath) && _sessions.Active.JobId is null)
            SessionsChanged?.Invoke(this, EventArgs.Empty);
    }

    private Button TaskMenuAnchor => HanhuaCommandSurface.Visibility == Visibility.Visible
        ? HanhuaMoreButton : HanhuaComposerMoreButton;

    private void ShowHanhuaComposerInfoFromMore_Click(object sender, RoutedEventArgs e)
    {
        if (HanhuaComposerInfoButton.Flyout is Flyout flyout)
            flyout.ShowAt(TaskMenuAnchor);
    }

    private void FocusHanhuaJobLog_Click(object sender, RoutedEventArgs e)
        => JobLogScrollViewer.Focus(FocusState.Keyboard);

    private void HanhuaGlossaryBox_TextChanged(object sender, TextChangedEventArgs e)
    {
        if (_suppressGlossary || _sessions.Sessions.Count == 0) return;
        if (_boundGlossaryText == GlossaryLineEndings(HanhuaGlossaryBox.Text)) return;
        _boundGlossaryText = null;
        ClearGlossaryLineSelection();
        var glossary = ActiveGlossary;
        if (glossary.Length > MaxGlossaryCharacters)
        {
            RefreshGlossaryEntries();
            return;
        }
        _sessions.Remember(_sessions.Active with { Glossary = glossary });
        PersistSessions();
        RefreshQueueNotice();
        RefreshGlossaryEntries();
    }

    private async void ImportHanhuaGlossaryButton_Click(object sender, RoutedEventArgs e)
    {
        var requestedSessionId = _sessions.Active.Id;
        var picker = new FileOpenPicker(XamlRoot.ContentIslandEnvironment.AppWindowId);
        picker.FileTypeFilter.Add(".txt");
        picker.FileTypeFilter.Add(".csv");
        picker.FileTypeFilter.Add(".json");
        var file = await picker.PickSingleFileAsync();
        if (file is null || _sessions.Active.Id != requestedSessionId) return;

        void ReportImportError(string summary, string detail)
        {
            if (_sessions.Active.Id != requestedSessionId) return;
            // The overlay hides task status. Don't leave an import failure on the job after a successful retry.
            if (HanhuaGlossaryEditor.Visibility == Visibility.Visible)
                SetGlossaryNotice(summary, detail);
            else
                SetIdleStatus(UiLanguage.IsEnglish ? $"Could not read glossary: {detail}" : $"读取术语表失败：{detail}");
        }

        try
        {
            var imported = await HanhuaGlossary.ImportFileAsync(file.Path);
            if (_sessions.Active.Id != requestedSessionId) return;
            var combined = string.IsNullOrWhiteSpace(HanhuaGlossaryBox.Text)
                ? imported : HanhuaGlossaryBox.Text.TrimEnd() + Environment.NewLine + imported;
            TrySetGlossaryEditorText(combined);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or InvalidDataException or JsonException or FormatException or ArgumentException)
        {
            var summary = error switch
            {
                DecoderFallbackException => UiLanguage.Pick("编码无效，请另存为 UTF-8。", "Invalid encoding. Save as UTF-8."),
                InvalidDataException => UiLanguage.Pick("请移除空字符（NUL）。", "Remove NUL characters."),
                FormatException { InnerException: InvalidOperationException } => UiLanguage.Pick("JSON 转义无效。", "Invalid JSON escape."),
                JsonException => UiLanguage.Pick("JSON 格式有误。", "Invalid JSON."),
                FormatException when Path.GetExtension(file.Path).Equals(".csv", StringComparison.OrdinalIgnoreCase)
                    => UiLanguage.Pick("请检查 CSV 两列。", "Check both CSV columns."),
                FormatException => UiLanguage.Pick("请检查术语表格式。", "Check glossary format."),
                _ => UiLanguage.Pick("请检查文件和权限。", "Check file access.")
            };
            ReportImportError(summary, error is DecoderFallbackException or InvalidDataException ? summary : error.Message);
        }
    }

    private string? FillModel(LocalChatSettings settings)
    {
        var fromCatalog = _fillModel?.Invoke();
        return HanhuaCommand.ResolveFillModel(settings, fromCatalog);
    }

    private int? FillPort() => _fillPort?.Invoke();

    private async void PickSourceButton_Click(object sender, RoutedEventArgs e)
    {
        await PickStudioSourceAsync(SelectedKind, ReferenceEquals(sender, HanhuaAlternateImageSource));
    }

    /// <summary>
    /// Opens the existing source picker for the shared landing. A cancelled picker
    /// deliberately leaves the current Hanhua session and the shell on its landing.
    /// It never submits a translation.
    /// </summary>
    internal Task<bool> BeginStudioSourceAsync(HanhuaKind kind)
        => PickStudioSourceAsync(kind, alternateImageSource: false, forceSingleImage: false);

    internal Task<bool> BeginStudioSingleImageAsync()
        => PickStudioSourceAsync(HanhuaKind.Image, alternateImageSource: true, forceSingleImage: true);

    internal bool CanContinueDraft(string id) => !IsQueued(id) && !IsRunning(id) &&
        _sessions.Sessions.Any(s => s.Id == id &&
            (!string.IsNullOrWhiteSpace(s.SourcePath) || WorkspaceHistoryPolicy.HasHanhuaGlossary(s)));

    internal void ContinueDraft(string id)
    {
        if (!CanContinueDraft(id)) throw new InvalidOperationException();
        var store = _sessionStore ?? throw new InvalidOperationException(HistorySaveWarning);
        if (store.JobsReadPending) PersistSessions(SessionSave.RetryRead);
        var staged = _sessions.CopyForEdit();
        CaptureActiveForm(staged);
        var draft = staged.CreateContinuation(id);
        store.Save(staged, _queue.Items);
        _sessions = staged;
        _sessionSavePending = false;
        ApplyActiveSessionToForm();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
        if (!string.IsNullOrWhiteSpace(draft.SourcePath)) _ = PreviewPickedSourceAsync();
    }

    internal void CreateStudioImage(string path, Action<string, Action> commit)
    {
        var store = _sessionStore ?? throw new InvalidOperationException(HistorySaveWarning);
        if (!File.Exists(path) || !HanhuaImageFiles.IsSingleImage(path))
            throw new FileNotFoundException(MissingSourceMessage(HanhuaKind.Image), path);
        if (store.JobsReadPending) PersistSessions(SessionSave.RetryRead);

        // Keep the editor and its active ID untouched until both the transfer and
        // the complete image draft are saved. A failed write cannot leak into a later save.
        var staged = _sessions.CopyForEdit();
        CaptureActiveForm(staged);
        var preferences = _settings?.Invoke() ?? LocalChatSettings.SafeDefaults;
        var draft = staged.NewSession(HanhuaEngineCodec.Parse(preferences.HanhuaEngine), HanhuaKind.Image);
        staged.Restore(draft with { SourcePath = path, Title = HanhuaSession.TitleFor(path) });
        commit(draft.Id, () => store.Save(staged, _queue.Items));

        _sessions = staged;
        _sessionSavePending = false;
        ApplyActiveSessionToForm();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
        _ = PreviewPickedSourceAsync();
    }

    private async Task<bool> PickStudioSourceAsync(HanhuaKind kind, bool alternateImageSource, bool? forceSingleImage = null)
    {
        if (_pickFolder is null || ViewingRunning) return false;
        var pickingFor = _sessions.Active.Id;
        string? path;
        try
        {
            var pickImage = forceSingleImage ?? kind == HanhuaKind.Image
                && (alternateImageSource ? !PrimaryPicksImage : PrimaryPicksImage);
            if (pickImage)
            {
                var picker = new FileOpenPicker(XamlRoot.ContentIslandEnvironment.AppWindowId);
                foreach (var ext in HanhuaCatchUp.ImageSuffixes) picker.FileTypeFilter.Add(ext);
                path = (await picker.PickSingleFileAsync())?.Path;
            }
            else
                path = await _pickFolder(kind == HanhuaKind.Image
                    ? UiLanguage.Pick("选择图片目录", "Choose image folder")
                    : UiLanguage.Pick("选择游戏目录", "Choose game folder"));
        }
        catch (Exception error)
        {
            SetIdleStatus(error.Message);
            return false;
        }
        if (string.IsNullOrWhiteSpace(path) || ViewingRunning || _sessions.Active.Id != pickingFor) return false;
        return TryApplyStudioSource(kind, path);
    }

    private bool TryApplyStudioSource(HanhuaKind kind, string? path)
    {
        if (ViewingRunning || string.IsNullOrWhiteSpace(path)
            || !HanhuaImageFiles.SourceExists(kind, path)) return false;
        var pickingKind = kind;
        _suppressEngine = true;
        try { SelectTagged(KindBox, pickingKind == HanhuaKind.Image ? "image" : "game"); }
        finally { _suppressEngine = false; }
        HideDuplicateConfirm();
        var active = _sessions.Active;
        var previous = WaitingSubmission is null ? SavedJob(active) : null;
        if (previous is { IsActive: false } && !TranslationResults.SameWork(pickingKind, path, previous.Kind, previous.SourcePath))
        {
            CaptureActiveForm();
            StartSeparateDraft(previous, pickingKind, path);
        }
        else if (previous is { IsActive: false } && !TranslationResults.SameWork(active.Kind, active.SourcePath, previous.Kind, previous.SourcePath))
        {
            // A pre-upgrade form may describe B while still holding A's receipt.
            // Selecting A again must restore the actual result, not B's idle message.
            _sessions.Remember(active with { SourcePath = path, Title = HanhuaSession.TitleFor(path) });
            _sessionStatus.Remove(active.Id);
            ApplyActiveSessionToForm();
        }
        else if (previous is null && WaitingSubmission is null && active.JobId is null
            && active.SourcePath.Length > 0 && !HanhuaCatchUp.SameSource(path, active.SourcePath)
            && string.IsNullOrWhiteSpace(ActiveGlossary) && TryReturnToResult(path, pickingKind))
        {
            // The unsubmitted draft stays in history.
            return true;
        }
        else
        {
            SetSourcePath(path);
            CaptureActiveForm();
        }
        PersistSessions();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
        RenderJobLog(resetScroll: true);
        UpdateButtons();
        RefreshQueueNotice();
        WorkspaceContextChanged?.Invoke(this, EventArgs.Empty);
        if (!HasTaskOrReceiptForActiveSession()) _ = PreviewPickedSourceAsync();
        return true;
    }

    private bool TryReturnToResult(string path, HanhuaKind kind)
    {
        // Never guess between two translations of the same work or repurpose a queued session.
        var matches = _sessions.Sessions.Where(s => s.ResultStatus is not null && !IsQueued(s.Id)
            && !IsRunning(s.Id) && TranslationResults.IsCurrent(s)
            && TranslationResults.SameWork(kind, path, s.Kind, s.SourcePath)).Take(2).ToArray();
        if (matches.Length != 1 || !TryActivateSession(matches[0].Id)) return false;
        SessionsChanged?.Invoke(this, EventArgs.Empty);
        return true;
    }

    private void StartSeparateDraft(HanhuaJob previous, HanhuaKind kind, string path, bool keepGlossary = false)
    {
        var active = _sessions.Active;
        if (!TranslationResults.SameWork(active.Kind, active.SourcePath, previous.Kind, previous.SourcePath))
        {
            _sessions.Restore(active with { SourcePath = previous.SourcePath, Kind = previous.Kind,
                Title = HanhuaSession.TitleFor(previous.SourcePath), Engine = previous.Engine, ApiScopeId = previous.ApiScopeId });
            _sessionStatus.Remove(active.Id);
        }
        var glossary = keepGlossary || previous.Kind == HanhuaKind.Image && kind == previous.Kind ? GlossaryForDraft() : "";
        var draft = _sessions.NewSession(SelectedEngine);
        _sessions.Remember(draft with { SourcePath = path, Title = HanhuaSession.TitleFor(path),
            Kind = kind, Glossary = glossary, ApiScopeId = SelectedEngine == HanhuaEngine.Aliyun ? active.ApiScopeId : null });
        ApplyActiveSessionToForm();
    }

    private void KindBox_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (HanhuaIntroduction is null || CatchUpHanhuaButton is null) return;
        HideDuplicateConfirm();
        UpdateEmptyPathDetails();
        RefreshComposerHint();
        if (!_suppressEngine && _sessions.Sessions.Count > 0)
        {
            if (!ViewingRunning && WaitingSubmission is null && _sessions.Active.Kind != SelectedKind
                && SavedJob(_sessions.Active) is { IsActive: false } previous)
            {
                StartSeparateDraft(previous, SelectedKind, "");
                SessionsChanged?.Invoke(this, EventArgs.Empty);
            }
            else _sessions.Remember(_sessions.Active with { Kind = SelectedKind });
            PersistSessions();
            RefreshQueueNotice();
        }
        UpdateButtons();
        RefreshSegmentedSelectors();
        WorkspaceContextChanged?.Invoke(this, EventArgs.Empty);
    }

    private void EngineBox_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        RefreshComposerHint();
        if (!_suppressEngine && _sessions.Sessions.Count > 0)
        {
            var active = _sessions.Active;
            _sessions.Remember(active with { Engine = SelectedEngine,
                ApiScopeId = SelectedEngine == HanhuaEngine.Aliyun ? active.ApiScopeId : null });
            PersistSessions();
            RefreshQueueNotice();
        }
        RefreshSegmentedSelectors();
        WorkspaceContextChanged?.Invoke(this, EventArgs.Empty);
    }

    private void RefreshComposerHint()
    {
        if (HanhuaComposerHint is not null)
            HanhuaComposerHint.Text = HanhuaProgressStatus.ComposerHint(SelectedKind, SelectedEngine);
    }

    private async void StartOrCancel_Click(object sender, RoutedEventArgs e)
    {
        if (ViewingRunning) { await CancelAsync(); return; }
        if (ReferenceEquals(sender, CancelHanhuaButton) && IsActiveSessionQueued())
        {
            CancelQueuedStart();
            return;
        }
        if (ShouldPromptDuplicateStart())
        {
            ShowDuplicateConfirm();
            return;
        }
        await StartAsync();
    }

    private bool IsActiveSessionQueued()
        => !ViewingRunning && WaitingSubmission is not null;

    private void CancelQueuedStart()
    {
        if (_sessions.Sessions.Count == 0) return;
        CaptureActiveForm();
        if (!_queue.TryRemove(_sessions.Active.Id, out var cancelledRequest) || cancelledRequest is null) return;
        _sessions.SeparateQueuedDraft(cancelledRequest);
        var active = _sessions.Active;
        var job = DisplayedJob();
        var message = UiLanguage.Pick("已取消排队任务。", "Queued translation cancelled.");
        if (job is not null)
        {
            var cancelled = job with
            {
                Status = HanhuaJobStatus.Cancelled,
                Message = message,
                OutputPath = null,
                GameReady = null,
                Error = null,
                UpdatedUtc = DateTimeOffset.UtcNow,
            };
            PersistJob(cancelled);
            _sessions.Remember(active.WithJobReceipt(cancelled));
        }
        ApplyActiveSessionToForm();
        SetIdleStatus(message);
        WorkspaceContextChanged?.Invoke(this, EventArgs.Empty);
        PersistSessions();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
        UpdateButtons();
    }

    private async void CatchUpButton_Click(object sender, RoutedEventArgs e)
    {
        if (ViewingRunning) return;
        HideDuplicateConfirm();
        await StartAsync(catchUp: true);
    }

    private async void DuplicateContinueButton_Click(object sender, RoutedEventArgs e)
    {
        if (ViewingRunning) return;
        HideDuplicateConfirm();
        await StartAsync(catchUp: true);
    }

    private async void DuplicateFreshButton_Click(object sender, RoutedEventArgs e)
    {
        if (ViewingRunning) return;
        HideDuplicateConfirm();
        await StartAsync(startFresh: true);
    }

    private void DuplicateCancelButton_Click(object sender, RoutedEventArgs e)
        => HideDuplicateConfirm();

    private static bool CanPlayUnity(HanhuaJob? job)
        => job is { Kind: HanhuaKind.Game, Status: HanhuaJobStatus.Succeeded, OutputPath.Length: > 0 }
            && File.Exists(Path.Combine(job.OutputPath, HanhuaCommand.UnityRuntimeMarker));

    private async void OpenOutputButton_Click(object sender, RoutedEventArgs e)
    {
        var job = DisplayedJob();
        if (job?.OutputPath is not { Length: > 0 } output || !MatchesGameSelection(job) || _managingGame) return;
        try
        {
            bool launch = ReferenceEquals(sender, OpenHanhuaOutputButton);
            if (launch && job.Kind == HanhuaKind.Game && _openReviews.Contains(output)) return;
            if (launch && CanPlayUnity(job))
            {
                await PlayUnityAsync(output);
                return;
            }
            if (launch && PlayableCopy(job) is { } copy)
            {
                await PlayCopyAsync(job, copy);
                return;
            }
            if (job.Kind == HanhuaKind.Image)
            {
                if (job.HistoryOnly && (!await CheckComicViewAsync(job) || !IsLoaded)) return;
                var rendered = ComicImage(job);
                if (rendered is null)
                {
                    SetIdleStatus(job.HistoryOnly ? MissingComicImage(job) : MissingImageResult());
                    return;
                }
                ExplorerFileReveal.Show(rendered);
                return;
            }
            var unityBat = Path.Combine(output, "点我启动汉化版.bat");
            var bat = Path.Combine(output, "点我打开中文版.bat");
            var exe = Path.Combine(output, "Game.exe");
            var reveal = File.Exists(unityBat) ? unityBat
                : File.Exists(bat) ? bat
                : File.Exists(exe) ? exe
                : output;
            if (File.Exists(reveal))
                ExplorerFileReveal.Show(reveal);
            else
                Process.Start(WindowsFileReveal.CreateExplorerOpenDirectoryStartInfo(output))?.Dispose();
        }
        catch (Exception error)
        {
            SetIdleStatus(UiLanguage.IsEnglish ? $"Could not open result: {error.Message}" : $"无法打开结果：{error.Message}");
        }
    }

    private static string MissingImageResult()
        => UiLanguage.Pick("找不到这项任务的成图。请检查结果目录，或从原图重新汉化。", "The rendered image is missing. Check the result folder or translate the source again.");

    private async void SaveImageButton_Click(object sender, RoutedEventArgs e)
    {
        var job = DisplayedJob();
        if (!ImageResult(job)) return;
        try
        {
            if (job.HistoryOnly && (!await CheckComicViewAsync(job) || !IsLoaded)) return;
            var rendered = ComicImage(job);
            if (rendered is null) { SetIdleStatus(job.HistoryOnly ? MissingComicImage(job) : MissingImageResult()); return; }
            var extension = Path.GetExtension(rendered);
            var picker = new FileSavePicker(XamlRoot.ContentIslandEnvironment.AppWindowId)
            {
                SuggestedStartLocation = PickerLocationId.PicturesLibrary,
                SuggestedFileName = Path.GetFileNameWithoutExtension(job.SourcePath) + UiLanguage.Pick("-译图", "-translated"),
                DefaultFileExtension = extension,
            };
            picker.FileTypeChoices.Add(extension.TrimStart('.').ToUpperInvariant(), [extension]);
            var destination = await picker.PickSaveFileAsync();
            if (destination is null) return;
            if (HanhuaCatchUp.SameSource(destination.Path, job.SourcePath))
            {
                SetIdleStatus(UiLanguage.Pick("所选位置是原图，请给译图另选文件名。", "Choose a different file name to keep the original image."));
                return;
            }
            var destinationExtension = Path.GetExtension(destination.Path);
            if (!string.Equals(destinationExtension, extension, StringComparison.OrdinalIgnoreCase)
                && !(IsJpeg(destinationExtension) && IsJpeg(extension)))
            {
                SetIdleStatus(UiLanguage.IsEnglish ? $"Save this image with the {extension} extension." : $"请使用 {extension} 扩展名保存这张译图。");
                return;
            }
            await Task.Run(() => HanhuaImageFiles.SaveCopy(rendered, destination.Path));
            if (DisplayedJob()?.Id == job.Id)
                SetIdleStatus(UiLanguage.Pick("译图已保存到 ", "Image saved to ") + destination.Path);
        }
        catch (Exception error)
        {
            SetIdleStatus(UiLanguage.Pick("无法保存译图：", "Could not save image: ") + error.Message);
        }
    }

    private static bool IsJpeg(string extension)
        => extension.Equals(".jpg", StringComparison.OrdinalIgnoreCase) || extension.Equals(".jpeg", StringComparison.OrdinalIgnoreCase);

    private async Task PlayUnityAsync(string output)
    {
        if (_settings is null || _prepareGpu is null) return;
        var session = _sessions.Active.Id;
        var settings = _settings();
        var engine = SelectedEngine;
        if (engine == HanhuaEngine.LocalQwen)
        {
            var blocked = HanhuaArbitration.RefuseHanhua(_chatBusy?.Invoke() == true, _videoBusy?.Invoke() == true);
            if (blocked is not null || IsBusy)
            {
                SetIdleStatus(blocked ?? UiLanguage.Pick("另一项汉化正在使用模型，结束后即可启动游戏。", "Another translation is using the model. Start the game when it has finished."));
                return;
            }
        }
        var glossary = ActiveGlossary;
        try { ValidateGlossaryLength(glossary); }
        catch (ArgumentException error) { SetIdleStatus(error.Message); return; }
        if (!_launchedUnityGames.Add(output)) return;
        UpdateButtons();
        try
        {
            if (engine == HanhuaEngine.Aliyun)
            {
                var approved = await TranslationApiAsync(settings, _sessions.Active.ApiScopeId, output, glossary, live: true);
                if (approved == null) return;
                settings = approved;
            }
            if (engine == HanhuaEngine.LocalQwen)
            {
                SetIdleStatus(UiLanguage.Pick("正在准备游玩补译使用的本机模型。", "Preparing the local model used for in-game catch-up translation."));
                await _prepareGpu(HanhuaGpuNeed.GalTransl, CancellationToken.None);
            }
            var launch = HanhuaCommand.UnityPlay(settings, engine, output, FillModel(settings), FillPort(), glossary);
            if (engine == HanhuaEngine.Aliyun)
                launch = AttachApiBatch(launch, Guid.NewGuid().ToString("N")[..12], session, settings.HanhuaApiScope, settings.HanhuaApiPolicy);
            var start = HanhuaProcessHost.CreateStartInfo(launch);
            using var process = Process.Start(start) ?? throw new InvalidOperationException(UiLanguage.Pick("无法启动游戏汉化服务。", "Could not start the translated game."));
            if (session == _sessions.Active.Id) SetIdleStatus(UiLanguage.Pick("正在启动汉化版。新出现的文字会自动补译。", "Starting the translated game. Newly encountered text will be translated automatically."));
            await process.WaitForExitAsync();
            if (process.ExitCode != 0 && session == _sessions.Active.Id && !ViewingRunning)
                SetIdleStatus(UiLanguage.IsEnglish
                    ? $"The game or launcher exited with code {process.ExitCode}. Check the translation runtime log in the game folder."
                    : $"游戏或启动器已退出（代码 {process.ExitCode}）。可在游戏目录检查汉化运行日志。");
        }
        catch (Exception error)
        {
            if (session == _sessions.Active.Id && !ViewingRunning) SetIdleStatus(UiLanguage.IsEnglish ? $"Could not start translated game: {error.Message}" : $"无法启动汉化版：{error.Message}");
        }
        finally
        {
            _launchedUnityGames.Remove(output);
            UpdateButtons();
        }
    }

    private void ErrorDetailsButton_Click(object sender, RoutedEventArgs e)
    {
        var data = new DataPackage();
        lock (_detail)
            data.SetText(_detail.ToString());
        Clipboard.SetContent(data);
        SetIdleStatus(UiLanguage.Pick("已复制错误详情，任务日志在下方。", "Error details copied. The task log is below."));
    }

    private HanhuaJob? CatchUpTarget(string? sourcePath = null, HanhuaKind? taskKind = null, HanhuaQueuedStart? submission = null)
    {
        var source = sourcePath ?? SourcePath;
        var kind = taskKind ?? SelectedKind;
        // An update to a waiting catch-up still targets the chosen translation,
        // even when that job has since dropped out of recent history.
        if (submission is null && WaitingSubmission is { } waiting && waiting.IsImageCatchUpFor(kind, source))
            submission = waiting;
        var targetId = submission?.CatchUpJobId;
        bool Matches(HanhuaJob job) => job.Kind == kind && (targetId is null || job.Id == targetId)
            && (string.IsNullOrWhiteSpace(source) || HanhuaCatchUp.SameSource(job.SourcePath, source));
        var displayed = DisplayedJob();
        // Selecting a detached record must not pick a different local job at the same source.
        if (submission is null && displayed is { Kind: HanhuaKind.Image, HistoryOnly: true }) return null;
        if (displayed is not null && Matches(displayed) && HanhuaCatchUp.CanCatchUp(displayed))
            return displayed;
        if (displayed is { Status: HanhuaJobStatus.Queued } && submission is not null
            && submission.SessionId == _sessions.Active.Id && Matches(displayed) && submission.MatchesApiCatchUp(displayed))
            return kind == HanhuaKind.Image ? HanhuaCatchUp.QueuedImageTarget(submission, displayed)
                : HanhuaCommand.UnityHasDump(displayed.SourcePath) ? displayed : null;
        if (_store is null || string.IsNullOrWhiteSpace(source))
            return null;
        var jobs = _store.Load().Jobs;
        var fromStore = HanhuaCatchUp.Latest(jobs.Where(Matches));
        if (fromStore is not null)
            return fromStore;
        if (kind == HanhuaKind.Image && submission is not null && !jobs.Any(job => job.Id == targetId))
            return HanhuaCatchUp.QueuedImageTarget(submission, displayed);
        var unity = kind == HanhuaKind.Game ? HanhuaCatchUp.UnityFromSource(source) : null;
        return unity is not null && (targetId is null || unity.Id == targetId) ? unity : null;
    }

    private bool ShouldPromptDuplicateStart()
    {
        var displayed = DisplayedJob();
        return _store is not null && displayed is not { Kind: HanhuaKind.Image, HistoryOnly: true }
            && HanhuaCatchUp.ShouldPromptInsteadOfFreshStart(SelectedKind, SourcePath, displayed,
                _store.Load().Jobs, WaitingSubmission);
    }

    private void ShowDuplicateConfirm()
    {
        if (DuplicateConfirmBar is null) return;
        DuplicateConfirmText.Text = HanhuaImageFiles.IsSingleImage(SourcePath)
            ? UiLanguage.Pick("这张图片已经汉化过。接着上次只补未译文字，全新会重新识别整张图片。", "This image was translated before. Continue to fill missing text, or start fresh to recognize it again.")
            : UiLanguage.Pick(HanhuaProgressStatus.DuplicateStartPrompt,
                "This folder was translated before. Continue to fill gaps or start fresh to process every page again.");
        // The choice is explained in the bar. Keep the actual task result
        // (and any newer progress) independent of this transient question.
        DuplicateConfirmBar.Visibility = Visibility.Visible;
        ArrangeDuplicateConfirmActions(HanhuaComposerHost.ActualWidth);
        ApplyInputRatio();
    }

    private void HideDuplicateConfirm()
    {
        if (DuplicateConfirmBar is null || DuplicateConfirmBar.Visibility == Visibility.Collapsed)
            return;
        DuplicateConfirmBar.Visibility = Visibility.Collapsed;
        ApplyInputRatio();
    }

    /// <returns>true once a job was admitted; false when its current input is rejected.</returns>
    private async Task<bool> StartAsync(bool catchUp = false, HanhuaQueuedStart? submission = null, bool startFresh = false)
    {
        HideDuplicateConfirm();
        if (_settings is null || _store is null || _prepareGpu is null || _releaseCancelledFillModel is null) return false;
        if (_shuttingDown || (submission is not null && submission.SessionId != _sessions.Active.Id)) return false;
        if (_sessionStore?.JobsReadPending == true)
        {
            PersistSessions(SessionSave.RetryRead);
            if (_sessionStore.JobsReadPending) { SetIdleStatus(HistorySaveWarning); return false; }
            // A click on Start must not silently become Update queue.
            if (WaitingSubmission is not null) return false;
        }
        // Older builds could persist a new, unsent source on a completed task.
        // Keep that receipt under its original ID when the user submits the edit.
        if (submission is null && WaitingSubmission is null && !ViewingRunning
            && SavedJob(_sessions.Active) is { IsActive: false } previous
            && !TranslationResults.SameWork(SelectedKind, SourcePath, previous.Kind, previous.SourcePath))
        {
            StartSeparateDraft(previous, SelectedKind, SourcePath, keepGlossary: true);
            PersistSessions();
            SessionsChanged?.Invoke(this, EventArgs.Empty);
        }
        var kind = submission?.Kind ?? SelectedKind;
        var engine = submission?.Engine ?? SelectedEngine;
        var source = submission?.SourcePath ?? SourcePath;
        var settings = _settings() with { HanhuaEngine = HanhuaEngineCodec.ToJson(engine) };
        catchUp = submission?.CatchUp ?? catchUp;
        if (_managingGame || _reviewRendering) return false;
        if (kind == HanhuaKind.Image && DisplayedJob()?.OutputPath is { } album && _openReviews.Contains(album))
        {
            SetIdleStatus(UiLanguage.Pick("请先关闭这组图片的复核窗口。", "Close this image review first."));
            return false;
        }
        if (kind == HanhuaKind.Game && (CopyInUse(source)
            || HanhuaCommand.ResolveUnityRoot(source) is { } game && (_launchedUnityGames.Contains(game) || _openReviews.Contains(game))
            || _openReviews.Count > 0 && HanhuaCommand.ResolveStory(source, null) is { } story && _openReviews.Contains(story.Destination)
            || DisplayedJob()?.OutputPath is { } copy && _openReviews.Contains(copy)))
        {
            SetIdleStatus(UiLanguage.Pick("请先关闭此游戏或正文复核窗口。", "Close this game or its text review first."));
            return false;
        }
        var glossary = submission?.Glossary ?? ActiveGlossary;
        try { ValidateGlossaryLength(glossary); }
        catch (ArgumentException error) { SetIdleStatus(error.Message); return false; }
        var blocked = HanhuaArbitration.RefuseHanhua(_chatBusy?.Invoke() == true, _videoBusy?.Invoke() == true);
        if (blocked is not null) { SetIdleStatus(blocked); return false; }
        var apiScope = engine != HanhuaEngine.Aliyun ? null
            : submission is null ? _sessions.Active.ApiScopeId : submission.ApiScopeId;
        var catchUpTarget = catchUp ? CatchUpTarget(source, kind, submission) : null;
        if (catchUp && catchUpTarget is null)
        {
            SetIdleStatus(UiLanguage.Pick("没有可补的汉化任务。漫画请先完成一次；Unity 请选已装过汉化插件的游戏目录。", "There is no translation task to catch up. Complete one image translation first, or select a Unity game folder with the translation plug-in installed."));
            return false;
        }
        if (engine == HanhuaEngine.Aliyun)
        {
            if (!HanhuaImageFiles.SourceExists(kind,source))
            {
                SetIdleStatus(MissingSourceMessage(kind));
                return false;
            }
            var checkpoint = DisplayedJob();
            var waiting = submission ?? WaitingSubmission;
            var continuing = !startFresh && checkpoint is not null && checkpoint.ApiScopeId == apiScope
                && checkpoint.Kind == kind && HanhuaCatchUp.SameSource(checkpoint.SourcePath, source)
                && (catchUp ? catchUpTarget?.Id == checkpoint.Id
                    : checkpoint.CanRestartInPlace(apiScope)
                      || waiting?.ResumesApiJob(checkpoint) == true);
            if (apiScope is not null && await HasUnsettledApiBatchAsync(settings, apiScope, checkpoint,
                    continuing ? checkpoint!.Id : null))
            {
                SetIdleStatus(UiLanguage.Pick("此稿有未确认的请求或未保存的回执。请先核对服务记录和译文。仅有未知请求时，可用原连接跳过这些内容续做。",
                    "Some requests are unresolved or replies are not saved. Check the provider record and translations. If only unknown requests remain, continue with the original connection to skip them."));
                return false;
            }
            var approved = await TranslationApiAsync(settings, apiScope, source, glossary, queued: submission != null,
                catchUp: catchUp, continuing: continuing);
            if (approved == null || _shuttingDown) return false;
            settings = submission is null ? approved : approved with { HanhuaApiPolicy = submission.ApiPolicy };
            if (settings.HanhuaApiPolicy is null)
            {
                SetIdleStatus(UiLanguage.Pick("排队任务缺少请求上限，请重新提交并确认。", "The queued task has no request limit. Submit and confirm it again."));
                return false;
            }
        }
        if (submission is null && ((IsBusy && !HanhuaSlotPolicy.CanStart(1)) || WaitingSubmission is not null))
        {
            if (!QueueActiveStart(kind, engine, source, catchUpTarget, glossary, startFresh, settings.HanhuaApiPolicy)) return false;
            if (!IsBusy) await StartNextQueuedAsync();
            return true;
        }
        HanhuaJob job;
        if (catchUpTarget is { } target)
        {
            if (HanhuaCatchUp.ExecutionId(target, apiScope, _sessions.Active.JobId, submission) is not { } executionId)
            {
                SetIdleStatus(UiLanguage.Pick("补译记录与本稿不符，请回到原稿核对。", "The catch-up record belongs to a different job. Check the original draft."));
                return false;
            }
            source = target.SourcePath;
            kind = target.Kind;
            if (!HanhuaImageFiles.SourceExists(kind, source))
            {
                SetIdleStatus(UiLanguage.Pick("找不到原来的汉化来源，无法补翻译。", "The original translation source is unavailable."));
                return false;
            }
            if (kind == HanhuaKind.Game && HanhuaCommand.UsesTextInspector(settings, source))
            {
                SetIdleStatus(UiLanguage.Pick("此类游戏暂不支持补翻译。请保留已有汉化副本。", "Catch-up is unavailable for this game format. Keep the existing translated copy."));
                return false;
            }
            var missingCatchUp = HanhuaCommand.Validate(settings, kind, source);
            if (missingCatchUp is not null) { SetIdleStatus(missingCatchUp); return false; }
            SetSourcePath(source);
            SelectTagged(KindBox, kind == HanhuaKind.Image ? "image" : "game");
            _runPhases = HanhuaCatchUp.Phases(target);
            job = HanhuaCatchUp.Begin(target) with { Id = executionId, Engine = engine };
        }
        else
        {
            if (!HanhuaImageFiles.SourceExists(kind, source))
            {
                SetIdleStatus(MissingSourceMessage(kind));
                return false;
            }
            var electronSource = kind == HanhuaKind.Game && HanhuaCommand.LooksLikeElectronCandidate(source);
            var missing = electronSource
                ? HanhuaCommand.ValidateElectron(settings, source)
                : HanhuaCommand.Validate(settings, kind, source);
            if (missing is not null) { SetIdleStatus(missing); return false; }
            var unity = kind == HanhuaKind.Game && HanhuaCommand.LooksLikeUnity(source);
            if (unity)
            {
                var unityTarget = await ChooseUnityTargetAsync(settings, HanhuaCommand.ResolveUnityRoot(source) ?? source);
                if (unityTarget is null) return false;
                source = unityTarget;
            }
            _runPhases = unity ? HanhuaCommand.UnityPhases : HanhuaCommand.Phases(kind);

            var current = DisplayedJob();
            var queued = submission is not null && current is { Status: HanhuaJobStatus.Queued };
            var queuedResume = submission?.ResumesImage(current) == true || submission?.ResumesApiJob(current) == true;
            if (submission?.ResumeJobId is not null && !queuedResume)
            {
                SetIdleStatus(UiLanguage.Pick("找不到排队时的汉化进度。请核对原任务后重试。",
                    "The queued translation checkpoint is unavailable. Check the original task and try again."));
                return false;
            }
            var resume = queuedResume || (!startFresh && current is not null
                && current.CanRestartInPlace(apiScope)
                && HanhuaCatchUp.SameSource(current.SourcePath, source) && current.Kind == kind);
            job = resume && current is not null
                ? current with { Status = HanhuaJobStatus.Running, Engine = engine, Error = null, GameReady = null,
                    OutputPath = kind == HanhuaKind.Game ? null : current.OutputPath,
                    Message = UiLanguage.Pick("开始汉化", "Starting translation"), UpdatedUtc = DateTimeOffset.UtcNow }
                : new HanhuaJob(
                    queued ? current!.Id : Guid.NewGuid().ToString("N")[..12],
                    kind,
                    engine,
                    kind == HanhuaKind.Game ? HanhuaPhase.Copy : HanhuaPhase.Ocr,
                    HanhuaJobStatus.Running,
                    source,
                    kind == HanhuaKind.Image ? HanhuaCommand.ImageWorkPath(settings.HanhuaPackRoot, Guid.NewGuid().ToString("N")[..12]) : null,
                    null, 0, 0, UiLanguage.Pick("开始汉化", "Starting translation"), null, DateTimeOffset.UtcNow, DateTimeOffset.UtcNow);
        }
        job = job with { ApiScopeId = apiScope, ApiPolicy = settings.HanhuaApiPolicy, CoverageRunId = Guid.NewGuid().ToString("N") };
        if (!PersistJob(job))
        {
            SetIdleStatus(HistorySaveWarning);
            return false;
        }
        _job = job;
        var active = _sessions.Active;
        _sessions.Remember(active.WithJobReceipt(job) with
        {
            SourcePath = source,
            Kind = kind,
            Engine = job.Engine,
            ApiScopeId = apiScope,
            Title = HanhuaSession.TitleFor(source),
            Glossary = glossary,
            IsUnsubmittedDraft = false,
        });
        _runningSessionId = active.Id;
        PersistSessions();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
        _runCts = new CancellationTokenSource();
        lock (_detail)
            _detail.Clear();
        _completionReceipts.Clear();
        _log.Clear();
        RenderJobLog(resetScroll: true);
        HanhuaIntroduction.Visibility = Visibility.Collapsed;
        ResultPreviewButton.Visibility = Visibility.Collapsed;
        var unityJob = kind == HanhuaKind.Game && HanhuaCommand.LooksLikeUnity(source);
        var inspectText = kind == HanhuaKind.Game && HanhuaCommand.UsesTextInspector(settings, source);
        AppendLog(catchUp
            ? unityJob
                ? UiLanguage.Pick("补翻译：收 unmatched 并填未译句子，不重装插件。", "Catch-up: collect unmatched strings and fill untranslated text without reinstalling the plug-in.")
                : UiLanguage.Pick("补翻译：只填未译句子，缺页才抽字，改动页才嵌字。", "Catch-up: fill untranslated text only. Extract text only for missing pages and typeset only changed pages.")
            : inspectText
                ? UiLanguage.Pick("正在检查游戏中的可汉化文本和已有中文。", "Checking game text and existing Chinese translations.")
                : HanhuaProgressStatus.StartBanner(kind, unityJob, engine));
        StartElapsedTicker();
        ApplyProgressUi();
        UpdateButtons();
        try
        {
            if (kind == HanhuaKind.Game && HanhuaCommand.LooksLikeUnity(source))
            {
                if (catchUp)
                    await RunUnityCatchUpAsync(settings, job, source, glossary, _runCts.Token);
                else
                    await RunUnityAsync(settings, job, source, glossary, _runCts.Token);
            }
            else if (inspectText)
            {
                await RunLaunchAsync(HanhuaCommand.TextInspect(settings, source), job.Engine, HanhuaPhase.Extract, _runCts.Token);
                if (AlreadyHasChinese())
                {
                    var receipt = _completionReceipts[HanhuaPhase.Extract];
                    Finish(HanhuaJobStatus.Succeeded, HanhuaPhase.Extract, receipt.Message!);
                    return true;
                }
                if (!TextReadyForTranslation())
                    throw new InvalidOperationException(TextInspectFailureMessage());
                await RunLaunchAsync(HanhuaCommand.Game(settings, job.Engine, source, FillModel(settings), FillPort(), glossary), job.Engine, HanhuaPhase.Translate, _runCts.Token);
                if (!TextTranslatedToCopy())
                    throw new InvalidOperationException(UiLanguage.Pick("未收到汉化副本的写回校验结果。", "No verified game copy was reported."));
            }
            else if (kind == HanhuaKind.Game)
                await RunLaunchAsync(HanhuaCommand.Game(settings, job.Engine, source, FillModel(settings), FillPort(), glossary), job.Engine, HanhuaPhase.Translate, _runCts.Token);
            else if (catchUp)
                await RunImageCatchUpAsync(settings, job, glossary, _runCts.Token);
            else
                await RunImageAsync(settings, job, glossary, _runCts.Token);
            if (_job.Status == HanhuaJobStatus.Cancelling)
                throw new OperationCanceledException();
            Finish(
                HanhuaJobStatus.Succeeded,
                _job.Phase,
                HanhuaCompletion.DescribeSuccess(kind, catchUp, _completionReceipts));
            if (active.Id == _sessions.Active.Id)
                await ShowPreviewAsync(_job);
        }
        catch (OperationCanceledException)
        {
            try
            {
                await _releaseCancelledFillModel();
                Finish(HanhuaJobStatus.Cancelled, _job.Phase, HanhuaErrorPresentation.CancelledMessage);
            }
            catch (Exception error)
            {
                Finish(HanhuaJobStatus.Failed, _job.Phase, UiLanguage.IsEnglish ? $"Translation stopped, but releasing the typesetting model failed: {error.Message}" : $"已停止汉化，释放填字模型失败：{error.Message}");
            }
        }
        catch (Exception error)
        {
            Finish(HanhuaJobStatus.Failed, _job.Phase, error.Message);
        }
        finally
        {
            StopElapsedTicker();
            GpuNeedChanged?.Invoke(this, new(HanhuaGpuNeed.None, null));
            _runCts?.Dispose();
            _runCts = null;
            var ended = _runningSessionId;
            _runningSessionId = null;
            UpdateButtons();
            if (ended is not null)
                await StartNextQueuedAsync();
        }
        return true;
    }

    private bool QueueActiveStart(HanhuaKind kind, HanhuaEngine engine, string source, HanhuaJob? target, string glossary, bool startFresh, HanhuaApiPolicy? apiPolicy)
    {
        if (!HanhuaImageFiles.SourceExists(kind, source))
        {
            SetIdleStatus(MissingSourceMessage(kind));
            return false;
        }
        var active = _sessions.Active;
        var existing = DisplayedJob();
        var request = new HanhuaQueuedStart(active.Id, source, kind, engine, target is not null, glossary, target?.Id)
        {
            ApiScopeId = engine == HanhuaEngine.Aliyun ? active.ApiScopeId : null,
            ApiPolicy = apiPolicy,
            CatchUpWorkPath = target is { Kind: HanhuaKind.Image } ? target.WorkPath : null
        };
        var (submitted, job) = request.PrepareQueue(existing, WaitingSubmission, startFresh);
        var position = _queue.Position(submitted.SessionId) ?? _queue.Count + 1;
        var message = QueueSummary(submitted, position);
        job = job with { Message = message, ApiScopeId = submitted.ApiScopeId, ApiPolicy = submitted.ApiPolicy };
        if (!PersistJob(job))
        {
            SetIdleStatus(HistorySaveWarning);
            return false;
        }
        _queue.Enqueue(submitted);
        _sessions.Remember(active.WithJobReceipt(job) with
        {
            SourcePath = source,
            Kind = kind,
            Engine = engine,
            Title = HanhuaSession.TitleFor(source),
            Glossary = glossary,
            IsUnsubmittedDraft = false,
        });
        SetIdleStatus(message);
        RefreshQueueNotice();
        WorkspaceContextChanged?.Invoke(this, EventArgs.Empty);
        PersistSessions();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
        return true;
    }

    private async Task StartNextQueuedAsync()
    {
        if (_shuttingDown || IsBusy || _chatBusy?.Invoke() == true || _videoBusy?.Invoke() == true) return;
        CaptureActiveForm();
        var next = _queue.Dequeue();
        if (next is null || _sessions.Sessions.All(session => session.Id != next.SessionId)) return;
        // Removing the persisted queue entry before admission prevents a job
        // already starting from being replayed after a restart. A rejected
        // head becomes a visible failed task rather than silently vanishing or
        // retrying forever; the following queue item can still be checked.
        _sessions.SeparateQueuedDraft(next);
        _sessions.Select(next.SessionId);
        PersistSessions();
        ApplyActiveSessionToForm();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
        if (!await StartAsync(submission: next))
        {
            if (_chatBusy?.Invoke() == true || _videoBusy?.Invoke() == true)
            {
                // A competing page won the slot between the first check and
                // admission. Keep the payload unchanged for a later turn.
                _queue.ReplaceAll(new[] { next }.Concat(_queue.Items).ToArray());
                PersistSessions();
            }
            else
            {
                FailQueuedStart(next, HanhuaStatusBox.Text);
                await StartNextQueuedAsync();
            }
            SessionsChanged?.Invoke(this, EventArgs.Empty);
        }
    }

    private void FailQueuedStart(HanhuaQueuedStart queued, string reason)
    {
        var session = _sessions.Sessions.FirstOrDefault(item => item.Id == queued.SessionId);
        if (session is null) return;
        var message = string.IsNullOrWhiteSpace(reason)
            ? UiLanguage.Pick("排队任务未能启动。", "Queued translation could not start.")
            : reason;
        var job = _store?.Load().Jobs.FirstOrDefault(j => j.Id == session.JobId);
        if (job is not { Status: HanhuaJobStatus.Queued }) return;
        var failed = job with
        {
            Status = HanhuaJobStatus.Failed,
            Message = message,
            OutputPath = null,
            GameReady = null,
            Error = message,
            UpdatedUtc = DateTimeOffset.UtcNow,
        };
        PersistJob(failed);
        _sessions.Remember(session.WithJobReceipt(failed));
        PersistSessions();
    }

    private async Task RunUnityAsync(LocalChatSettings settings, HanhuaJob job, string source, string glossary, CancellationToken cancellationToken)
    {
        var root = HanhuaCommand.ResolveUnityRoot(source) ?? source;
        await RunLaunchAsync(
            HanhuaCommand.Unity(settings, job.Engine, root, fill: false, FillModel(settings), FillPort(), glossary),
            job.Engine,
            HanhuaPhase.Copy,
            cancellationToken);
        if (_job is null || _job.Status == HanhuaJobStatus.Cancelling) return;
        _job = _job with { OutputPath = root, UpdatedUtc = DateTimeOffset.UtcNow };
        if (HanhuaCommand.UnityHasDump(root))
        {
            await RunLaunchAsync(
                HanhuaCommand.UnityPrefill(settings, job.Engine, root, FillModel(settings), FillPort(), glossary),
                job.Engine,
                HanhuaPhase.Translate,
                cancellationToken);
            if (_job.Status == HanhuaJobStatus.Cancelling) return;
        }
        _job = _job with { OutputPath = root, UpdatedUtc = DateTimeOffset.UtcNow };
    }

    private async Task RunUnityCatchUpAsync(LocalChatSettings settings, HanhuaJob job, string source, string glossary, CancellationToken cancellationToken)
    {
        var root = HanhuaCommand.ResolveUnityRoot(source) ?? source;
        await RunLaunchAsync(
            HanhuaCommand.Unity(settings, job.Engine, root, fill: true, FillModel(settings), FillPort(), glossary),
            job.Engine,
            HanhuaPhase.Translate,
            cancellationToken);
        if (_job is null || _job.Status == HanhuaJobStatus.Cancelling) return;
        _job = _job with { OutputPath = root, UpdatedUtc = DateTimeOffset.UtcNow };
    }

    private static string MissingSourceMessage(HanhuaKind kind) => kind == HanhuaKind.Image
        ? UiLanguage.Pick("请重新选择要汉化的图片或目录。", "Choose an available image or image folder.")
        : UiLanguage.Pick("请先选择有效的源目录。", "Choose a valid source folder first.");

    private async Task RunImageAsync(LocalChatSettings settings, HanhuaJob job, string glossary, CancellationToken cancellationToken)
    {
        var work = job.WorkPath ?? HanhuaCommand.ImageWorkPath(settings.HanhuaPackRoot, job.Id);
        Directory.CreateDirectory(work);
        _job = job with { WorkPath = work, UpdatedUtc = DateTimeOffset.UtcNow };
        var input = job.Phase == HanhuaPhase.Ocr
            ? await Task.Run(() => HanhuaImageFiles.PrepareOcrInput(job.SourcePath, work), cancellationToken)
            : job.SourcePath;
        var phases = new (HanhuaPhase Phase, HanhuaLaunch Launch)[]
        {
            (HanhuaPhase.Ocr, HanhuaCommand.AttachLocalPort(HanhuaCommand.ImageOcr(settings, input, work), FillPort())),
            (HanhuaPhase.Fill, HanhuaCommand.ImageFill(settings, job.Engine, work, FillModel(settings), FillPort(), glossary)),
            (HanhuaPhase.Typeset, HanhuaCommand.AttachLocalPort(HanhuaCommand.ImageTypeset(settings, work), FillPort())),
        };
        var startIndex = Math.Max(0, Array.FindIndex(phases, item => item.Phase == job.Phase));
        for (var i = startIndex; i < phases.Length; i++)
        {
            cancellationToken.ThrowIfCancellationRequested();
            await RunLaunchAsync(phases[i].Launch, job.Engine, phases[i].Phase, cancellationToken);
            if (_job.Status == HanhuaJobStatus.Cancelling) return;
        }
        var output = Path.Combine(work, "out");
        if (HanhuaImageFiles.FindResult(job.SourcePath, output) is null)
            throw new IOException(MissingImageResult());
        _job = _job with { OutputPath = output };
    }

    private async Task RunImageCatchUpAsync(LocalChatSettings settings, HanhuaJob job, string glossary, CancellationToken cancellationToken)
    {
        var work = job.WorkPath ?? HanhuaCommand.ImageWorkPath(settings.HanhuaPackRoot, job.Id);
        Directory.CreateDirectory(work);
        _job = job with { WorkPath = work, UpdatedUtc = DateTimeOffset.UtcNow };
        foreach (var phase in HanhuaCatchUp.Phases(job.SourcePath, work))
        {
            cancellationToken.ThrowIfCancellationRequested();
            var launch = phase switch
            {
                HanhuaPhase.Ocr => HanhuaCommand.AttachLocalPort(HanhuaCommand.ImageOcrCatchUp(settings,
                    await Task.Run(() => HanhuaImageFiles.PrepareOcrInput(job.SourcePath, work), cancellationToken), work), FillPort()),
                HanhuaPhase.Fill => HanhuaCommand.ImageFillCatchUp(settings, job.Engine, work, FillModel(settings), FillPort(), glossary),
                HanhuaPhase.Typeset => HanhuaCommand.AttachLocalPort(HanhuaCommand.ImageTypesetCatchUp(settings, work), FillPort()),
                _ => throw new InvalidOperationException(phase.ToString()),
            };
            await RunLaunchAsync(launch, job.Engine, phase, cancellationToken);
            if (_job.Status == HanhuaJobStatus.Cancelling) return;
        }
        var output = Path.Combine(work, "out");
        if (HanhuaImageFiles.FindResult(job.SourcePath, output) is null)
            throw new IOException(MissingImageResult());
        _job = _job with { OutputPath = output };
    }

    private async Task RunLaunchAsync(HanhuaLaunch launch, HanhuaEngine engine, HanhuaPhase phase, CancellationToken cancellationToken)
    {
        if (_job is null || _prepareGpu is null) return;
        var need = HanhuaCommand.GpuNeed(_job.Kind, engine, phase);
        GpuNeedChanged?.Invoke(this, new(need, need == HanhuaGpuNeed.Mit ? "汉化占用 GPU" : null));
        _job = HanhuaProgressStatus.BeginPhase(_job, phase);
        PersistJob(_job, progressOnly: true);
        if (phase is HanhuaPhase.Translate or HanhuaPhase.Fill)
            AppendLog(engine == HanhuaEngine.Aliyun
                ? UiLanguage.Pick("使用云端翻译待译文字。", "Translating text in the cloud.")
                : UiLanguage.Pick("使用本机模型翻译。", "Translating locally."));
        var rpg = _job.Kind == HanhuaKind.Game && HanhuaProgressStatus.UsesRpgProgress(launch);
        if (!rpg || phase != HanhuaPhase.Translate)
            AppendLog($"开始{HanhuaProgressStatus.PhaseLabel(phase)}。");
        DispatcherQueue.TryEnqueue(ApplyProgressUi);
        await _prepareGpu(need, cancellationToken);
        var ownedEnvironment = new Dictionary<string, string>(launch.Environment, StringComparer.Ordinal) { ["HANHUA_JOB_ID"] = _job.Id,
            ["HANHUA_COVERAGE_RUN_ID"] = _job.CoverageRunId ?? "" };
        launch = launch with { Environment = ownedEnvironment };
        if (launch.Environment.ContainsKey(HanhuaCommand.ApiScopeEnv)
            || engine == HanhuaEngine.Aliyun && phase is HanhuaPhase.Translate or HanhuaPhase.Fill)
            launch = AttachApiBatch(launch, _job.Id, _runningSessionId!, _job.ApiScopeId, _job.ApiPolicy);
        var code = await _host.RunAsync(launch, OnProgress, line => AppendLog(line, rpgOutput: rpg), cancellationToken);
        if (cancellationToken.IsCancellationRequested || _job.Status == HanhuaJobStatus.Cancelling)
            throw new OperationCanceledException();
        if (code != 0)
            throw new InvalidOperationException(string.IsNullOrWhiteSpace(_job.Error) ? $"脚本退出码 {code}。" : _job.Error);
    }

    private bool AlreadyHasChinese()
        => _completionReceipts.TryGetValue(HanhuaPhase.Extract, out var receipt)
           && string.Equals(receipt.Outcome, "already_zh", StringComparison.Ordinal)
           && !string.IsNullOrWhiteSpace(receipt.Output);

    private bool TextTranslatedToCopy()
        => _completionReceipts.TryGetValue(HanhuaPhase.Copy, out var receipt)
           && string.Equals(receipt.Outcome, "translated", StringComparison.Ordinal)
           && !string.IsNullOrWhiteSpace(receipt.Output);

    private bool TextReadyForTranslation()
        => _completionReceipts.TryGetValue(HanhuaPhase.Extract, out var receipt)
           && string.Equals(receipt.Outcome, "ready", StringComparison.Ordinal);

    private string TextInspectFailureMessage()
    {
        if (_completionReceipts.TryGetValue(HanhuaPhase.Extract, out var receipt)
            && !string.IsNullOrWhiteSpace(receipt.Message))
            return receipt.Message;
        return UiLanguage.Pick("此游戏的文本结构暂不支持处理。", "This game's text layout is not supported yet.");
    }

    private void OnProgress(HanhuaProgressEvent progress)
    {
        // HanhuaProcessHost already forwards plain output through AppendLog.
        if (_job is null || !progress.IsJson) return;
        var phase = HanhuaProgress.TryPhase(progress.Phase) ?? _job.Phase;
        if (progress.Type == "done")
            _completionReceipts[phase] = progress;
        var (done, total) = progress.Type == "done"
            ? HanhuaProgressStatus.TerminalCounters(progress.Done, progress.Total)
            : phase == _job.Phase
            ? HanhuaProgressStatus.MergePhaseCounters(_job.Done, _job.Total, progress.Done, progress.Total)
            : (progress.Done, progress.Total);
        bool? ready = null;
        if (_job.Kind == HanhuaKind.Game && phase == HanhuaPhase.Inject)
        {
            ready = progress switch
            {
                { Type: "phase", Outcome: "game_ready", Output.Length: > 0 } => true,
                { Type: "done", Outcome: "writeback_review" } => false,
                _ when string.IsNullOrWhiteSpace(progress.Output)
                    || HanhuaCatchUp.SameSource(_job.OutputPath, progress.Output) => _job.GameReady,
                _ => null,
            };
        }
        _job = _job with
        {
            GameReady = ready,
            Phase = phase,
            Done = done,
            Total = total,
            Message = progress.Message ?? _job.Message,
            OutputPath = string.IsNullOrWhiteSpace(progress.Output) ? _job.OutputPath : progress.Output,
            Error = progress.Type == "error" ? progress.Message : _job.Error,
            UpdatedUtc = DateTimeOffset.UtcNow,
        };
        // Once the copy is verified, each texture number is presentation only.
        // Keep readiness and completion durable without rewriting the history
        // hundreds of times for a large graphics directory.
        var onlyCounter = ready == true && progress is { Type: "phase", Message: { } counter, Outcome: null }
            && string.IsNullOrWhiteSpace(progress.Output) && HanhuaProgressStatus.IsTextureCounter(counter);
        if (!onlyCounter || _pendingReadyCheckpoint == _job.Id)
            _pendingReadyCheckpoint = !PersistJob(_job, progressOnly: true) && ready == true ? _job.Id : null;
        if (!string.IsNullOrWhiteSpace(progress.Message))
        {
            AppendLog(progress.Type == "error"
                ? HanhuaErrorPresentation.Summarize(progress.Message, phase)
                : progress.Message, diagnosticLine: progress.Message);
        }
        DispatcherQueue.TryEnqueue(ApplyProgressUi);
    }

    private async Task CancelAsync()
    {
        if (_job is null || _reviewRendering) return;
        _job = _job with { Status = HanhuaJobStatus.Cancelling, UpdatedUtc = DateTimeOffset.UtcNow };
        PersistJob(_job, progressOnly: true);
        ApplyProgressUi();
        try { _runCts?.Cancel(); } catch { }
        await Task.Delay(50);
    }

    private void Finish(HanhuaJobStatus status, HanhuaPhase phase, string message)
    {
        if (_job is null) return;
        StopElapsedTicker();
        var display = HanhuaErrorPresentation.DisplayMessage(
            _job.Kind, phase, status, message, _job.Done, _job.Total);
        if (_job.GameReady == true && status == HanhuaJobStatus.Cancelled)
            display = UiLanguage.Pick("已停止贴图扫描，中文副本已保留。", "Texture scan stopped. The translated copy is intact.");
        if (_job.GameReady == true && status == HanhuaJobStatus.Failed)
            display = UiLanguage.Pick("贴图检查未完成，中文副本仍可启动。", "Texture scan incomplete. The translated copy is still available.");
        _job = _job with { Status = status, Phase = phase, Message = display, Error = status == HanhuaJobStatus.Failed ? message : null, UpdatedUtc = DateTimeOffset.UtcNow };
        if (!PersistJob(_job)) display += " " + HistorySaveWarning;
        if (_runningSessionId is not null)
        {
            var session = _sessions.Sessions.FirstOrDefault(item => item.Id == _runningSessionId);
            if (session is not null)
            {
                _sessions.Remember(session.WithJobReceipt(_job) with
                {
                    SourcePath = _job.SourcePath,
                    Kind = _job.Kind,
                    Engine = _job.Engine,
                    Title = HanhuaSession.TitleFor(_job.SourcePath),
                });
            }
        }
        PersistSessions();
        AppendLog(display);
        var finished = HanhuaProgressStatus.FormatFinished(display, DisplayElapsed);
        if (_runningSessionId is not null)
            _sessionStatus[_runningSessionId] = OneLine(finished);
        if (_runningSessionId is null || _sessions.Sessions.Count == 0 || _runningSessionId == _sessions.Active.Id)
            SetIdleStatus(finished);
        HasInterruptedWork = false;
        InterruptedWorkSummary = null;
        HanhuaErrorDetailsButton.Visibility = status == HanhuaJobStatus.Failed ? Visibility.Visible : Visibility.Collapsed;
    }

    private void AppendLog(string line, string? diagnosticLine = null, bool rpgOutput = false)
    {
        lock (_detail)
            _detail.AppendLine(diagnosticLine ?? line);
        if (rpgOutput)
        {
            if (HanhuaProgressStatus.RpgWorkerMessage(line) is not { } visible) return;
            line = visible;
        }
        if (IsNoiseLog(line) || HanhuaProgressStatus.IsCounterOnlyLog(line)) return;
        var owner = _runningSessionId;
        var kind = _job?.Kind;
        DispatcherQueue.TryEnqueue(() =>
        {
            var lines = _log;
            if (owner is not null && _sessions.Sessions.Count > 0 && owner != _sessions.Active.Id)
            {
                if (!_sessionLogs.TryGetValue(owner, out var sessionLines))
                    _sessionLogs[owner] = sessionLines = [];
                lines = sessionLines;
            }
            if (!HanhuaProgressStatus.AppendVisibleLog(lines, line, kind)) return;
            if (lines.Count > 400) lines.RemoveAt(0);
            if (ReferenceEquals(lines, _log) && !_logRefreshQueued)
                _logRefreshQueued = DispatcherQueue.TryEnqueue(DispatcherQueuePriority.Low, () =>
                {
                    _logRefreshQueued = false;
                    RenderJobLog();
                });
        });
    }

    private void RenderJobLog(bool resetScroll = false)
    {
        // Read the previous viewport before the new lines change the scroll extent.
        _followJobLogOnLayout = _logFollow && (resetScroll || JobLogScrollViewer.ScrollableHeight - JobLogScrollViewer.VerticalOffset <= 8);

        // Keep a single text provider so UI Automation does not traverse changing list item containers.
        JobLogText.Text = string.Join('\n', _log);
        var isEmpty = IsEmptyHanhuaWorkspace();
        HanhuaIntroduction.Visibility = isEmpty ? Visibility.Visible : Visibility.Collapsed;
        // The review card retains its title in the honest empty state. The
        // result-specific controls stay hidden until real output exists.
        JobLogHeader.Visibility = Visibility.Visible;
        UpdateLandingTail();
        UpdateEmptyPathDetails();
        JobLogWrapToggle.Visibility = isEmpty ? Visibility.Collapsed : Visibility.Visible;
        JobLogTitle.Visibility = Visibility.Visible;
        JobLogTitleAccent.Visibility = Visibility.Visible;
        JobLogEmptyLabel.Visibility = Visibility.Collapsed;
        HanhuaResultHeaderActions.Visibility = isEmpty ? Visibility.Collapsed : Visibility.Visible;
        FollowJobLog();
        RefreshLandingChrome();
    }

    private void JobLogText_SizeChanged(object sender, SizeChangedEventArgs e) => FollowJobLog();

    private void FollowJobLog()
    {
        if (_followJobLogOnLayout)
        {
            _changingLogViewport = true;
            JobLogScrollViewer.ChangeView(null, JobLogScrollViewer.ScrollableHeight, null, disableAnimation: true);
            _changingLogViewport = false;
        }
        UpdateLogFollowChrome();
    }

    private void JobLogScrollViewer_ViewChanged(object sender, ScrollViewerViewChangedEventArgs e)
    {
        if (_changingLogViewport) return;
        var atLatest = JobLogScrollViewer.ScrollableHeight - JobLogScrollViewer.VerticalOffset <= 8;
        if (_logFollow != atLatest)
        {
            _logFollow = atLatest;
            LogFollowChanged?.Invoke(_logFollow);
        }
        _followJobLogOnLayout = _logFollow;
        UpdateLogFollowChrome();
    }

    private void GoToLatestLogButton_Click(object sender, RoutedEventArgs e)
    {
        _logFollow = true;
        _followJobLogOnLayout = true;
        LogFollowChanged?.Invoke(true);
        FollowJobLog();
    }

    private void JobLogWrapToggle_Changed(object sender, RoutedEventArgs e)
    {
        var next = JobLogWrapToggle.IsChecked == true;
        if (_logWrap == next) return;
        _logWrap = next;
        JobLogText.TextWrapping = next ? TextWrapping.Wrap : TextWrapping.NoWrap;
        JobLogScrollViewer.HorizontalScrollMode = next ? ScrollMode.Disabled : ScrollMode.Enabled;
        JobLogScrollViewer.HorizontalScrollBarVisibility = next ? ScrollBarVisibility.Disabled : ScrollBarVisibility.Auto;
        LogWrapChanged?.Invoke(next);
    }

    private void UpdateLogFollowChrome()
        => GoToLatestLogButton.Visibility = _logFollow ? Visibility.Collapsed : Visibility.Visible;

    private static bool IsNoiseLog(string line)
    {
        var text = line.Trim();
        return text.StartsWith("Don't continue if --save-text", StringComparison.OrdinalIgnoreCase)
            || text.StartsWith("mit_exit=", StringComparison.OrdinalIgnoreCase)
            || text.Contains("Failed to open image:", StringComparison.OrdinalIgnoreCase)
            || text.Contains("TypeError: 'str' object does not support item assignment", StringComparison.Ordinal);
    }

    private void StartElapsedTicker()
    {
        _elapsed.Restart();
        _elapsedTicker ??= DispatcherQueue.CreateTimer();
        _elapsedTicker.Interval = TimeSpan.FromSeconds(1);
        _elapsedTicker.IsRepeating = true;
        _elapsedTicker.Tick -= ElapsedTicker_Tick;
        _elapsedTicker.Tick += ElapsedTicker_Tick;
        _elapsedTicker.Start();
    }

    private void StopElapsedTicker()
    {
        _elapsed.Stop();
        if (_elapsedTicker is null) return;
        _elapsedTicker.Stop();
        _elapsedTicker.Tick -= ElapsedTicker_Tick;
    }

    private void ElapsedTicker_Tick(Microsoft.UI.Dispatching.DispatcherQueueTimer sender, object args)
    {
        if (!IsBusy) return;
        ApplyProgressUi();
    }

    private void ApplyProgressUi()
    {
        if (_job is null) return;
        if (_runningSessionId is not null && _sessions.Sessions.Count > 0 && _runningSessionId != _sessions.Active.Id) return;
        var live = HanhuaProgressStatus.FromJob(_job, DisplayElapsed, _runPhases);
        if (_job.GameReady == true && _job.Status == HanhuaJobStatus.Running)
        {
            var prompt = _playingCopies.ContainsKey(_job.OutputPath ?? "")
                ? UiLanguage.Pick("游戏运行中，正在检查贴图", "Game running · Scanning textures")
                : UiLanguage.Pick(live.PhaseText, "Ready to play · Scanning textures");
            var detail = UiLanguage.Pick(live.DetailText, $"Elapsed {DisplayElapsed:hh\\:mm\\:ss}");
            live = live with { PhaseText = prompt, DetailText = detail, StatusText = $"{prompt}  {detail}" };
        }
        HanhuaStatusBox.Visibility = Visibility.Collapsed;
        HanhuaProgressSummary.Visibility = Visibility.Visible;
        ArrangeProgressSummary(HanhuaLayoutRoot.ActualWidth);
        HanhuaStatusBox.Text = live.StatusText;
        HanhuaPhaseTitle.Text = _job.Phase is HanhuaPhase.Translate or HanhuaPhase.Fill
            ? $"{EngineLabel(_job.Engine)}  {live.PhaseText}" : live.PhaseText;
        AutomationProperties.SetName(HanhuaStatusBox, live.StatusText);
        HanhuaStatusDetails.Text = live.DetailText;
        HanhuaStatusDetails.Visibility = string.IsNullOrWhiteSpace(live.DetailText)
            ? Visibility.Collapsed
            : Visibility.Visible;
        HanhuaProgressLine.Visibility = Visibility.Visible;
        HanhuaJobProgress.Visibility = Visibility.Visible;
        HanhuaJobActivityRing.IsActive = true;
        HanhuaJobActivityRing.Visibility = Visibility.Visible;
        if (live.Determinate)
        {
            HanhuaJobProgress.IsIndeterminate = false;
            HanhuaJobProgress.Maximum = 100;
            HanhuaJobProgress.Value = Math.Clamp((live.Fraction ?? 0) * 100, 0, 100);
            HanhuaJobPercentText.Text = live.PercentText;
            HanhuaJobPercentText.Visibility = Visibility.Visible;
        }
        else
        {
            HanhuaJobProgress.IsIndeterminate = true;
            HanhuaJobPercentText.Visibility = Visibility.Collapsed;
        }
        RefreshLandingChrome();
        UpdateButtons();
    }

    private void SetIdleStatus(string text)
    {
        var status = OneLine(text);
        HanhuaProgressSummary.Visibility = Visibility.Collapsed;
        HanhuaStatusBox.Visibility = Visibility.Visible;
        HanhuaStatusBox.Text = status;
        AutomationProperties.SetName(HanhuaStatusBox, status);
        HanhuaStatusDetails.Text = string.Empty;
        HanhuaStatusDetails.Visibility = Visibility.Collapsed;
        HanhuaProgressLine.Visibility = Visibility.Collapsed;
        HanhuaJobProgress.Visibility = Visibility.Collapsed;
        HanhuaJobActivityRing.IsActive = false;
        HanhuaJobActivityRing.Visibility = Visibility.Collapsed;
        HanhuaJobPercentText.Visibility = Visibility.Collapsed;
        RefreshLandingChrome();
        UpdateButtons();
    }

    private string _actionOverride = "";
    internal void RefreshActionLabel()
    {
        var label = AppearanceController.Current.ButtonTextFor("hanhua").Action;
        if (_actionOverride == label) return;
        _actionOverride = label;
        UpdateButtons();
    }

    private void UpdateButtons()
    {
        if (_backgroundNotice is not null && !IsBusy)
        {
            if (HanhuaStatusBox.Text == _backgroundNotice)
            {
                HanhuaStatusBox.Text = _idleStatus;
                AutomationProperties.SetName(HanhuaStatusBox, _idleStatus);
            }
            _backgroundNotice = null;
        }
        var busy = ViewingRunning;
        var scanning = busy && _job?.GameReady == true;
        var queued = IsActiveSessionQueued();
        RefreshQueueNotice(updateStatus: false);
        // During a run the primary button already cancels. A queued draft needs both update and cancel.
        CancelHanhuaButton.Visibility = queued ? Visibility.Visible : Visibility.Collapsed;
        var primaryAction = busy
            ? scanning ? UiLanguage.Pick("停止扫描", "Stop scan") : UiLanguage.Pick("取消", "Cancel")
            : queued
                ? UiLanguage.Pick("更新队列", "Update queue")
                : IsBusy
                    ? UiLanguage.Pick("加入队列", "Add to queue")
            : UiWorkspaceText.ActionLabel("hanhua");
        var shortLabels = WorkspaceLayoutMetrics.NeedsShortComposerLabels(HanhuaComposerHost.ActualWidth);
        ComposerStartButton.ContentTemplate = busy || queued || IsBusy || shortLabels
            ? null : (DataTemplate)ComposerStartButton.Resources["TranslateAction"];
        ComposerStartButton.Content = shortLabels && !busy
            ? queued ? "Update" : IsBusy ? "Queue" : _actionOverride.Length > 0 ? primaryAction : "Translate"
            : primaryAction;
        ComposerStartButton.IsEnabled = busy || (!busy && !string.IsNullOrWhiteSpace(SourcePath));
        AutomationProperties.SetName(ComposerStartButton, busy
            ? scanning ? UiLanguage.Pick("停止贴图扫描", "Stop texture scan") : UiLanguage.Pick("取消汉化", "Cancel translation")
            : queued
                ? UiLanguage.Pick("更新排队汉化", "Update queued translation")
                : IsBusy
                    ? UiLanguage.Pick("加入汉化队列", "Add translation to queue")
            : UiWorkspaceText.ActionLabel("hanhua"));
        KindBox.IsEnabled = !busy;
        EngineBox.IsEnabled = !busy;
        RefreshSegmentedSelectors();
        HanhuaPickFolderSurface.IsEnabled = !busy;
        HanhuaAlternateImageSource.IsEnabled = !busy;
        var displayed = DisplayedJob();
        var matches = MatchesGameSelection(displayed);
        var play = matches && CanPlayUnity(displayed);
        var copy = matches && !play ? PlayableCopy(displayed) : null;
        var playing = ObserveCopy(copy);
        RefreshGameIntroduction();
        var canOpenOutput = (!busy || scanning) && !_managingGame && matches && displayed?.OutputPath is { Length: > 0 }
            && TranslationResults.Exists(displayed.OutputPath)
            && (displayed.Kind != HanhuaKind.Image || ImageResult(displayed)
                && (!displayed.HistoryOnly || ComicImage(displayed) != null)
                && SelectedKind == HanhuaKind.Image && HanhuaCatchUp.SameSource(displayed.SourcePath, SourcePath));
        if (OpenHanhuaOutputButton is not null)
        {
            var action = playing ? UiLanguage.Pick("游戏运行中", "Game running")
                : play || copy is not null ? UiLanguage.Pick("启动汉化版", "Launch translated game")
                : UiLanguage.Pick("打开结果", "Open result");
            OpenHanhuaOutputButton.Content = action;
            AutomationProperties.SetName(OpenHanhuaOutputButton, play || copy is not null
                ? action : UiLanguage.Pick("打开汉化结果", "Open translation result"));
            OpenHanhuaOutputButton.IsEnabled = canOpenOutput && !playing
                && !_launchedUnityGames.Contains(displayed!.OutputPath!) && (!play || !_openReviews.Contains(displayed.OutputPath!))
                && (copy is null || !_openReviews.Contains(copy.Folder));
            OpenHanhuaOutputButton.Visibility = canOpenOutput ? Visibility.Visible : Visibility.Collapsed;
            var emphasizePlay = (play || copy is not null) && OpenHanhuaOutputButton.IsEnabled;
            OpenHanhuaOutputButton.Style = (Style)Application.Current.Resources[
                emphasizePlay ? "WorkspacePlayButtonStyle" : "ToolbarButtonStyle"];
            ComposerStartButton.Style = (Style)Application.Current.Resources[
                emphasizePlay || playing ? "ComposerSecondaryButtonStyle" : "WorkspacePrimaryButtonStyle"];
            if ((copy is not null || play) && !busy && !queued && !IsBusy)
            {
                var again = UiLanguage.Pick("重新汉化", "Retranslate");
                ComposerStartButton.Content = again;
                AutomationProperties.SetName(ComposerStartButton, again);
            }
        }
        if (playing && !busy) ComposerStartButton.IsEnabled = false;
        if (CatchUpHanhuaButton is not null)
            CatchUpHanhuaButton.Visibility = !busy && !play && CatchUpTarget() is not null
                ? Visibility.Visible
                : Visibility.Collapsed;
        HanhuaMoreGlossaryItem.IsEnabled = !busy;
        HanhuaGlossaryBox.IsReadOnly = busy;
        // Opening the folder is a separate action only when the primary command launches a game.
        HanhuaMoreResultItem.Visibility = canOpenOutput && (play || copy is not null) ? Visibility.Visible : Visibility.Collapsed;
        HanhuaSaveImageButton.Content = UiLanguage.Pick("另存译图", "Save image as");
        HanhuaSaveImageButton.Visibility = canOpenOutput && !busy && ImageResult(displayed)
            && SelectedKind == HanhuaKind.Image && HanhuaCatchUp.SameSource(displayed.SourcePath, SourcePath)
            && HanhuaImageFiles.IsSingleImage(SourcePath) ? Visibility.Visible : Visibility.Collapsed;
        HanhuaMoreLogItem.Visibility = _log.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
        UpdateGameActions(matches ? displayed : null, busy, play);
        RefreshLandingChrome();
    }

    private async Task ShowPreviewAsync(HanhuaJob? job)
    {
        _comicCheck?.Cancel();
        _comicView = null;
        ResultPreviewButton.Visibility = Visibility.Collapsed;
        ResultPreview.Source = null;
        SourcePreview.Source = null;
        if (!ImageResult(job) || !HanhuaCatchUp.SameSource(job.SourcePath, SourcePath)
            || SelectedKind != HanhuaKind.Image) return;
        var session = _sessions.Active.Id;
        try
        {
            if (!await CheckComicViewAsync(job)) return;
            var png = job.HistoryOnly ? ComicImage(job)
                : await Task.Run(() => HanhuaImageFiles.FindResult(job.SourcePath, job.OutputPath));
            if (png is null)
            {
                if (job.HistoryOnly && session == _sessions.Active.Id && DisplayedJob()?.Id == job.Id && !IsBusy)
                    SetIdleStatus(MissingComicImage(job));
                return;
            }
            var image = await LoadHanhuaImageAsync(png);
            var work = ReviewAlbum(job);
            var sourcePath = ComicSourceImage(job, png, work);
            var source = sourcePath == null ? null : await LoadHanhuaImageAsync(sourcePath);
            if (image is null) return;
            if (session != _sessions.Active.Id || DisplayedJob()?.Id != job.Id || !HanhuaCatchUp.SameSource(SourcePath, job.SourcePath)
                || SelectedKind != HanhuaKind.Image) return;
            ResultPreview.Source = image;
            SourcePreview.Source = source;
            DescribeComicPreview(source != null, work != null);
            ResultPreviewButton.Visibility = Visibility.Visible;
        }
        catch { /* preview is optional */ }
    }

    private static void SelectTagged(ComboBox box, string tag)
    {
        foreach (var item in box.Items.OfType<ComboBoxItem>())
        {
            if (string.Equals(item.Tag as string, tag, StringComparison.OrdinalIgnoreCase))
            {
                box.SelectedItem = item;
                return;
            }
        }
        box.SelectedIndex = 0;
    }

    private string OneLine(string text)
        => string.IsNullOrWhiteSpace(text) ? _idleStatus : text.Replace('\n', ' ').Replace('\r', ' ').Trim();

    private static string NormalizeIdleStatus(string? text)
        => text?.Replace('\n', ' ').Replace('\r', ' ').Trim() ?? "";
}
