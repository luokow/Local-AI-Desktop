using System.Diagnostics;
using System.Text;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media.Imaging;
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
    // These fallbacks describe the status, divider, and command rows before WinUI has measured them.
    // Composer and log limits live in Core so the bounds have an executable regression test.
    private const double FallbackStatusOuterHeight = 54;
    // The resize target remains a 24-DIP touch-sized control until it is measured.
    // Reserving that full target avoids a first layout that accepts a drag only to
    // move the command surface underneath it.
    private const double FallbackResizeBarHeight = 24;
    private const double FallbackCommandSurfaceHeight = 64;
    private readonly List<string> _log = [];
    private bool _logRefreshQueued;
    private bool _followJobLogOnLayout = true;
    private bool _changingLogViewport;
    private bool _logWrap = true;
    private bool _logFollow = true;
    private double? _inputRatio;
    private readonly HanhuaProcessHost _host = new();
    private readonly StringBuilder _detail = new();
    // The final script receipt describes what really changed. Do not replace it
    // with a generic success message after a zero exit code.
    private readonly Dictionary<HanhuaPhase, HanhuaProgressEvent> _completionReceipts = [];
    private readonly Stopwatch _elapsed = new();
    private Microsoft.UI.Dispatching.DispatcherQueueTimer? _elapsedTicker;
    private HanhuaJobStore? _store;
    private HanhuaSessionStore? _sessionStore;
    private Func<LocalChatSettings>? _settings;
    private Func<bool>? _chatBusy;
    private Func<bool>? _videoBusy;
    private Func<HanhuaGpuNeed, CancellationToken, Task>? _prepareGpu;
    private Func<Task>? _releaseCancelledFillModel;
    private Func<string, Task<string?>>? _pickFolder;
    private Action<HanhuaEngine>? _persistEngine;
    private Func<string?>? _fillModel;
    private Func<int?>? _fillPort;
    private CancellationTokenSource? _runCts;
    private HanhuaJob? _job;
    private IReadOnlyList<HanhuaPhase>? _runPhases;
    private bool _suppressEngine;
    private HanhuaSessionWorkspace _sessions = HanhuaSessionWorkspace.FromJobs([]);
    private readonly SessionJobQueue<HanhuaQueuedStart> _queue = new(item => item.SessionId);
    private readonly Dictionary<string, List<string>> _sessionLogs = new(StringComparer.Ordinal);
    private readonly Dictionary<string, string> _sessionStatus = new(StringComparer.Ordinal);
    private string? _runningSessionId;
    private readonly HashSet<string> _launchedUnityGames = new(StringComparer.OrdinalIgnoreCase);

    public HanhuaPanel()
    {
        InitializeComponent();
        KindBox.SelectedIndex = 0;
        EngineBox.SelectedIndex = 0;
        HanhuaInputResizeBar.ResizeBy += ResizeInputArea;
        HanhuaInputResizeBar.RestoreAutomatic += RestoreAutomaticInputArea;
    }

    public bool IsBusy => _job?.Status is HanhuaJobStatus.Running or HanhuaJobStatus.Cancelling;
    public bool HasInterruptedWork { get; private set; }
    public event EventHandler? SessionsChanged;
    public IReadOnlyList<HanhuaSession> Sessions => _sessions.Sessions;
    public HanhuaSession ActiveSession => _sessions.Active;
    private bool ViewingRunning => IsBusy && _runningSessionId == _sessions.Active.Id;
    public string? InterruptedWorkSummary { get; private set; }
    private TimeSpan DisplayElapsed => _elapsed.Elapsed;

    public void ShowWorkspaceNotice(string message)
    {
        if (string.IsNullOrWhiteSpace(message) || _sessions.Sessions.Count == 0) return;

        // Session changes and picker feedback belong to this page. Do not replace a
        // queued, running, or terminal task result with an unrelated shell notice.
        if (ViewingRunning || DisplayedJob() is not null) return;

        var text = OneLine(message);
        _sessionStatus[_sessions.Active.Id] = text;
        SetIdleStatus(text);
    }

    public event EventHandler? SettingsRequested;
    public event EventHandler<HanhuaGpuNeedChangedEventArgs>? GpuNeedChanged;
    public event EventHandler? WorkspaceContextChanged;
    public event Action<double?>? InputRatioChanged;
    public event Action<bool>? LogWrapChanged;
    public event Action<bool>? LogFollowChanged;

    public HanhuaKind CurrentKind => SelectedKind;
    public HanhuaEngine CurrentEngine => SelectedEngine;

    public void ApplyReadingLayout(ReadingLayoutPreferences preferences)
    {
        var value = ReadingLayoutPreferences.WithDefaults(preferences);
        _inputRatio = value.HanhuaInputRatio;
        _logWrap = value.LogWrap;
        _logFollow = value.LogFollow;
        JobLogWrapToggle.IsChecked = _logWrap;
        JobLogText.TextWrapping = _logWrap ? TextWrapping.Wrap : TextWrapping.NoWrap;
        JobLogScrollViewer.HorizontalScrollMode = _logWrap ? ScrollMode.Disabled : ScrollMode.Enabled;
        JobLogScrollViewer.HorizontalScrollBarVisibility = _logWrap ? ScrollBarVisibility.Disabled : ScrollBarVisibility.Auto;
        JobLogScrollViewer.Padding = value.CompactDensity ? new Thickness(6) : new Thickness(8);
        HanhuaTaskOptions.Spacing = value.CompactDensity ? 8 : 12;
        JobLogHeader.Margin = value.CompactDensity ? new Thickness(4, 0, 4, 4) : new Thickness(4, 0, 4, 8);
        ApplyInputRatio();
        UpdateLogFollowChrome();
    }

    private void ResizeInputArea(double delta)
    {
        if (HanhuaLayoutRoot.ActualHeight <= 0 || delta == 0) return;

        var bounds = GetComposerRowBounds();
        // DragDelta can arrive more than once before layout has refreshed ActualHeight.
        // A pixel RowDefinition records the previous intended height immediately, unlike the
        // composer surface whose 10-DIP top and bottom margins distort its rendered height.
        var current = HanhuaComposerRow.Height.GridUnitType == GridUnitType.Pixel
            ? HanhuaComposerRow.Height.Value
            : Math.Clamp(HanhuaComposerRow.ActualHeight, bounds.Minimum, bounds.Maximum);
        var next = Math.Clamp(current + delta, bounds.Minimum, bounds.Maximum);
        HanhuaComposerRow.Height = new GridLength(next);
        _inputRatio = Math.Clamp(next / HanhuaLayoutRoot.ActualHeight,
            ReadingLayoutPreferences.MinimumManualInputRatio, ReadingLayoutPreferences.MaximumManualInputRatio);
        InputRatioChanged?.Invoke(_inputRatio);
    }

    private void RestoreAutomaticInputArea()
    {
        _inputRatio = null;
        ApplyInputRatio();
        InputRatioChanged?.Invoke(null);
    }

    private void HanhuaLayoutRoot_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        ApplyInputRatio();
        UpdateCompactPrimaryAction();
    }

    // The command surface is fixed at the bottom.  Keep the primary action there only
    // when both dimensions are constrained, so normal and wide workspaces retain the
    // composer-local action while a manually shortened narrow composer cannot hide it.
    private bool NeedsCompactPrimaryAction => HanhuaLayoutRoot.ActualWidth < 720
        && HanhuaLayoutRoot.ActualHeight < 640;

    private void UpdateCompactPrimaryAction()
    {
        var compact = NeedsCompactPrimaryAction;
        ComposerStartButton.Visibility = compact ? Visibility.Collapsed : Visibility.Visible;
        CompactComposerStartButton.Visibility = compact ? Visibility.Visible : Visibility.Collapsed;
    }

    private void ApplyInputRatio()
    {
        if (_inputRatio is not { } ratio || HanhuaLayoutRoot.ActualHeight <= 0)
        {
            HanhuaComposerRow.Height = GridLength.Auto;
            return;
        }

        var bounds = GetComposerRowBounds();
        HanhuaComposerRow.Height = new GridLength(Math.Clamp(
            HanhuaLayoutRoot.ActualHeight * ratio,
            bounds.Minimum,
            bounds.Maximum));
    }

    private HanhuaComposerRowBounds GetComposerRowBounds()
    {
        var fixedOutsideComposer = OuterHeight(HanhuaTaskProgressSurface, FallbackStatusOuterHeight)
            + OuterHeight(HanhuaInputResizeBar, FallbackResizeBarHeight)
            + OuterHeight(HanhuaCommandSurface, FallbackCommandSurfaceHeight);
        return HanhuaLayoutBounds.Calculate(HanhuaLayoutRoot.ActualHeight, fixedOutsideComposer);
    }

    private static double OuterHeight(FrameworkElement element, double fallback)
        => Math.Max(fallback, element.ActualHeight + element.Margin.Top + element.Margin.Bottom);

    public void Configure(
        Func<LocalChatSettings> settings,
        Func<bool> chatBusy,
        Func<bool> videoBusy,
        Func<HanhuaGpuNeed, CancellationToken, Task> prepareGpu,
        Func<Task> releaseCancelledFillModel,
        Func<string, Task<string?>> pickFolder,
        Action<HanhuaEngine> persistEngine,
        string localChatRoot,
        Func<string?>? fillModel = null,
        Func<int?>? fillPort = null)
    {
        _settings = settings;
        _chatBusy = chatBusy;
        _videoBusy = videoBusy;
        _prepareGpu = prepareGpu;
        _releaseCancelledFillModel = releaseCancelledFillModel;
        _pickFolder = pickFolder;
        _persistEngine = persistEngine;
        _fillModel = fillModel;
        _fillPort = fillPort;
        _store = new HanhuaJobStore(HanhuaJobStore.DefaultPath(localChatRoot));
        _suppressEngine = true;
        SelectTagged(EngineBox, HanhuaEngineCodec.ToJson(HanhuaEngineCodec.Parse(settings().HanhuaEngine)));
        _suppressEngine = false;
        RefreshComposerHint();
        var freshInterrupt = _store.MarkInterruptedIfRunning();
        if (freshInterrupt is not null)
        {
            HasInterruptedWork = true;
            InterruptedWorkSummary = "有未完成的汉化任务。打开汉化页后可继续，不会自动开始。";
            RestoreJob(freshInterrupt, freshInterrupt.Message ?? "上次汉化未完成。");
        }
        else
        {
            HasInterruptedWork = false;
            InterruptedWorkSummary = null;
            var parked = _store.Load().Jobs
                .Where(job => job.Status == HanhuaJobStatus.Interrupted)
                .OrderByDescending(job => job.UpdatedUtc)
                .FirstOrDefault();
            if (parked is not null)
            {
                RestoreJob(parked, "上次汉化未完成。点「开始汉化」可从当前步骤继续。");
            }
            else
            {
                var catchUp = HanhuaCatchUp.Latest(_store.Load().Jobs);
                if (catchUp is not null)
                {
                    _job = catchUp;
                    SourcePathBox.Text = catchUp.SourcePath;
                    SelectTagged(KindBox, catchUp.Kind == HanhuaKind.Image ? "image" : "game");
                    OpenHanhuaOutputButton.IsEnabled = !string.IsNullOrWhiteSpace(catchUp.OutputPath);
                    SetIdleStatus(HanhuaCompletion.RestoredMessage(
                        catchUp,
                        catchUp.Kind == HanhuaKind.Image
                            ? "上次图片汉化可点补翻译，或点开始汉化选择接着上次/全新。"
                            : "点「开始汉化」可更新游戏的预译资源和启动器。"));
                }
            }
        }
        _sessionStore = new HanhuaSessionStore(Path.Combine(localChatRoot, "data", "hanhua-sessions.json"));
        var restored = _sessionStore.Load(_store.Load().Jobs);
        _sessions = restored.Workspace;
        _queue.ReplaceAll(restored.Queue);
        if (_job is not null)
        {
            var match = _sessions.Sessions.FirstOrDefault(session => session.JobId == _job.Id);
            if (match is not null) _sessions.Select(match.Id);
        }
        else
        {
            ApplyActiveSessionToForm();
        }
        PersistSessions();
        UpdateButtons();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
    }

    private void PersistSessions()
        => _sessionStore?.Save(_sessions, _queue.Items);

    public void NewSession()
    {
        CaptureActiveForm();
        _sessions.NewSession();
        ApplyActiveSessionToForm();
        PersistSessions();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
    }

    public bool DeleteActiveSession(out string? blocked)
    {
        if (ViewingRunning)
        {
            blocked = "先取消正在运行的汉化，再删除这个任务。";
            return false;
        }
        var active = _sessions.Active;
        if (!_sessions.Delete(active.Id))
        {
            blocked = "至少保留一个汉化任务。";
            return false;
        }
        _queue.Remove(active.Id);
        if (active.JobId is not null) _store?.Remove(active.JobId);
        _sessionLogs.Remove(active.Id);
        _sessionStatus.Remove(active.Id);
        blocked = null;
        ApplyActiveSessionToForm();
        PersistSessions();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
        return true;
    }

    public bool TryActivateSession(string id)
    {
        if (_sessions.Sessions.All(session => session.Id != id)) return false;
        if (id == _sessions.Active.Id) return true;
        CaptureActiveForm();
        _sessions.Select(id);
        ApplyActiveSessionToForm();
        PersistSessions();
        return true;
    }

    private void CaptureActiveForm()
    {
        if (_sessions.Sessions.Count == 0) return;
        var active = _sessions.Active;
        _sessionLogs[active.Id] = _log.ToList();
        _sessionStatus[active.Id] = HanhuaStatusBox.Text;
        _sessions.Remember(active with
        {
            SourcePath = SourcePathBox.Text.Trim(),
            Kind = SelectedKind,
            Engine = SelectedEngine,
            Title = HanhuaSession.TitleFor(SourcePathBox.Text),
        });
    }

    private void ApplyActiveSessionToForm()
    {
        var active = _sessions.Active;
        SourcePathBox.Text = active.SourcePath;
        _suppressEngine = true;
        SelectTagged(KindBox, active.Kind == HanhuaKind.Image ? "image" : "game");
        SelectTagged(EngineBox, HanhuaEngineCodec.ToJson(active.Engine));
        _suppressEngine = false;
        RefreshComposerHint();
        _log.Clear();
        if (_sessionLogs.TryGetValue(active.Id, out var lines))
            _log.AddRange(lines);
        RenderJobLog(resetScroll: true);
        OpenHanhuaOutputButton.IsEnabled = !string.IsNullOrWhiteSpace(DisplayedJob()?.OutputPath);
        if (ViewingRunning) ApplyProgressUi();
        else SetIdleStatus(_sessionStatus.TryGetValue(active.Id, out var status)
            ? status
            : HanhuaCompletion.RestoredMessage(DisplayedJob(), "等待开始"));
        UpdateButtons();
    }

    private HanhuaJob? DisplayedJob()
    {
        if (ViewingRunning) return _job;
        var jobId = _sessions.Sessions.Count == 0 ? null : _sessions.Active.JobId;
        if (jobId is null || _store is null) return null;
        return _store.Load().Jobs.FirstOrDefault(job => job.Id == jobId);
    }

    private void RestoreJob(HanhuaJob job, string status)
    {
        _job = job;
        SourcePathBox.Text = job.SourcePath;
        SelectTagged(KindBox, job.Kind == HanhuaKind.Image ? "image" : "game");
        AppendLog(status);
        OpenHanhuaOutputButton.IsEnabled = !string.IsNullOrWhiteSpace(job.OutputPath);
        SetIdleStatus(status);
    }

    public async Task ShutdownAsync()
    {
        if (IsBusy) await CancelAsync();
    }

    private HanhuaKind SelectedKind
        => KindBox.SelectedItem is ComboBoxItem { Tag: "image" } ? HanhuaKind.Image : HanhuaKind.Game;

    private HanhuaEngine SelectedEngine
        => HanhuaEngineCodec.Parse(EngineBox.SelectedItem is ComboBoxItem { Tag: string tag } ? tag : HanhuaEngineCodec.Local);

    private string? FillModel(LocalChatSettings settings)
    {
        var fromCatalog = _fillModel?.Invoke();
        return HanhuaCommand.ResolveFillModel(settings, fromCatalog);
    }

    private int? FillPort() => _fillPort?.Invoke();

    private async void PickFolderButton_Click(object sender, RoutedEventArgs e)
    {
        if (_pickFolder is null || IsBusy) return;
        var path = await _pickFolder(SelectedKind == HanhuaKind.Image ? "选择图片目录" : "选择游戏目录");
        if (string.IsNullOrWhiteSpace(path)) return;
        HideDuplicateConfirm();
        SourcePathBox.Text = path;
        UpdateButtons();
    }

    private void KindBox_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (HanhuaEmptyStateHint is null || CatchUpHanhuaButton is null) return;
        HideDuplicateConfirm();
        HanhuaEmptyStateHint.Text = HanhuaProgressStatus.EmptyHint(SelectedKind);
        RefreshComposerHint();
        UpdateButtons();
        WorkspaceContextChanged?.Invoke(this, EventArgs.Empty);
    }

    private void EngineBox_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        RefreshComposerHint();
        if (!_suppressEngine && _persistEngine is not null)
            _persistEngine(SelectedEngine);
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
        if (ShouldPromptDuplicateStart())
        {
            ShowDuplicateConfirm();
            return;
        }
        await StartAsync();
    }

    private async void CatchUpButton_Click(object sender, RoutedEventArgs e)
    {
        if (IsBusy) return;
        HideDuplicateConfirm();
        await StartAsync(catchUp: true);
    }

    private async void DuplicateContinueButton_Click(object sender, RoutedEventArgs e)
    {
        if (IsBusy) return;
        HideDuplicateConfirm();
        await StartAsync(catchUp: true);
    }

    private async void DuplicateFreshButton_Click(object sender, RoutedEventArgs e)
    {
        if (IsBusy) return;
        HideDuplicateConfirm();
        await StartAsync();
    }

    private void DuplicateCancelButton_Click(object sender, RoutedEventArgs e)
        => HideDuplicateConfirm();

    private void SettingsButton_Click(object sender, RoutedEventArgs e)
        => SettingsRequested?.Invoke(this, EventArgs.Empty);

    private static bool CanPlayUnity(HanhuaJob? job)
        => job is { Kind: HanhuaKind.Game, Status: HanhuaJobStatus.Succeeded, OutputPath.Length: > 0 }
            && File.Exists(Path.Combine(job.OutputPath, HanhuaCommand.UnityRuntimeMarker));

    private async void OpenOutputButton_Click(object sender, RoutedEventArgs e)
    {
        var job = DisplayedJob();
        if (job?.OutputPath is not { Length: > 0 } output) return;
        try
        {
            if (CanPlayUnity(job))
            {
                await PlayUnityAsync(output);
                return;
            }
            var unityBat = Path.Combine(output, "点我启动汉化版.bat");
            var bat = Path.Combine(output, "点我打开中文版.bat");
            var exe = Path.Combine(output, "Game.exe");
            var lastPng = Directory.Exists(output)
                ? Directory.GetFiles(output)
                    .Where(path => HanhuaCatchUp.ImageSuffixes.Contains(Path.GetExtension(path)))
                    .OrderByDescending(File.GetLastWriteTimeUtc)
                    .FirstOrDefault()
                : null;
            var reveal = File.Exists(unityBat) ? unityBat
                : File.Exists(bat) ? bat
                : File.Exists(exe) ? exe
                : lastPng ?? output;
            Process.Start(File.Exists(reveal)
                ? WindowsFileReveal.CreateExplorerSelectStartInfo(reveal)
                : WindowsFileReveal.CreateExplorerOpenDirectoryStartInfo(output));
        }
        catch (Exception error)
        {
            SetIdleStatus($"无法打开结果：{error.Message}");
        }
    }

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
                SetIdleStatus(blocked ?? "另一项汉化正在使用模型，结束后即可启动游戏。");
                return;
            }
        }
        if (!_launchedUnityGames.Add(output)) return;
        UpdateButtons();
        try
        {
            if (engine == HanhuaEngine.LocalQwen)
            {
                SetIdleStatus("正在准备游玩补译使用的本机模型。");
                await _prepareGpu(HanhuaGpuNeed.GalTransl, CancellationToken.None);
            }
            var launch = HanhuaCommand.UnityPlay(settings, engine, output, FillModel(settings), FillPort());
            var start = new ProcessStartInfo(launch.FileName)
            {
                WorkingDirectory = launch.WorkingDirectory,
                UseShellExecute = false,
                CreateNoWindow = true,
            };
            foreach (var arg in launch.Arguments) start.ArgumentList.Add(arg);
            foreach (var pair in launch.Environment) start.Environment[pair.Key] = pair.Value;
            using var process = Process.Start(start) ?? throw new InvalidOperationException("无法启动游戏汉化服务。");
            if (session == _sessions.Active.Id) SetIdleStatus("正在启动汉化版。新出现的文字会自动补译。");
            await process.WaitForExitAsync();
            if (process.ExitCode != 0 && session == _sessions.Active.Id && !ViewingRunning)
                SetIdleStatus($"游戏或启动器已退出（代码 {process.ExitCode}）。可在游戏目录检查汉化运行日志。");
        }
        catch (Exception error)
        {
            if (session == _sessions.Active.Id && !ViewingRunning) SetIdleStatus($"无法启动汉化版：{error.Message}");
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
        SetIdleStatus("已复制错误详情，任务日志在下方。");
    }

    private HanhuaJob? CatchUpTarget()
    {
        var source = SourcePathBox.Text.Trim();
        var displayed = DisplayedJob();
        if (HanhuaCatchUp.CanCatchUp(displayed)
            && (string.IsNullOrWhiteSpace(source)
                || HanhuaCatchUp.SameSource(displayed!.SourcePath, source)))
            return displayed;
        if (_store is null || string.IsNullOrWhiteSpace(source))
            return null;
        var fromStore = HanhuaCatchUp.Latest(
            _store.Load().Jobs.Where(job => HanhuaCatchUp.SameSource(job.SourcePath, source)));
        if (fromStore is not null)
            return fromStore;
        return SelectedKind == HanhuaKind.Game
            ? HanhuaCatchUp.UnityFromSource(source)
            : null;
    }

    private bool ShouldPromptDuplicateStart()
        => _store is not null
            && HanhuaCatchUp.ShouldPromptInsteadOfFreshStart(
                SelectedKind,
                SourcePathBox.Text.Trim(),
                _job,
                _store.Load().Jobs);

    private void ShowDuplicateConfirm()
    {
        if (DuplicateConfirmBar is null) return;
        DuplicateConfirmText.Text = HanhuaProgressStatus.DuplicateStartPrompt;
        DuplicateConfirmBar.Visibility = Visibility.Visible;
        SetIdleStatus(HanhuaProgressStatus.DuplicateStartPrompt);
    }

    private void HideDuplicateConfirm()
    {
        if (DuplicateConfirmBar is null || DuplicateConfirmBar.Visibility == Visibility.Collapsed)
            return;
        DuplicateConfirmBar.Visibility = Visibility.Collapsed;
    }

    private async Task StartAsync(bool catchUp = false)
    {
        HideDuplicateConfirm();
        if (_settings is null || _store is null || _prepareGpu is null || _releaseCancelledFillModel is null) return;
        var settings = _settings();
        var kind = SelectedKind;
        var engine = SelectedEngine;
        var source = SourcePathBox.Text.Trim();
        var blocked = HanhuaArbitration.RefuseHanhua(_chatBusy?.Invoke() == true, _videoBusy?.Invoke() == true);
        if (blocked is not null) { SetIdleStatus(blocked); return; }
        if (IsBusy && !HanhuaSlotPolicy.CanStart(1))
        {
            QueueActiveStart(kind, engine, source, catchUp);
            return;
        }
        HanhuaJob job;
        if (catchUp)
        {
            var target = CatchUpTarget();
            if (target is null)
            {
                SetIdleStatus("没有可补的汉化任务。漫画请先完成一次；Unity 请选已装过汉化插件的游戏目录。");
                return;
            }
            source = target.SourcePath;
            kind = target.Kind;
            engine = target.Engine;
            if (string.IsNullOrWhiteSpace(source) || !Directory.Exists(source))
            {
                SetIdleStatus("源目录不在了，无法补翻译。");
                return;
            }
            var missingCatchUp = HanhuaCommand.Validate(settings, kind);
            if (missingCatchUp is not null) { SetIdleStatus(missingCatchUp); return; }
            SourcePathBox.Text = source;
            SelectTagged(KindBox, kind == HanhuaKind.Image ? "image" : "game");
            _runPhases = HanhuaCatchUp.Phases(target);
            job = HanhuaCatchUp.Begin(target);
        }
        else
        {
            if (string.IsNullOrWhiteSpace(source) || !Directory.Exists(source))
            {
                SetIdleStatus("请先选择有效的源目录。");
                return;
            }
            var missing = HanhuaCommand.Validate(settings, kind);
            if (missing is not null) { SetIdleStatus(missing); return; }
            var unity = kind == HanhuaKind.Game && HanhuaCommand.LooksLikeUnity(source);
            if (unity)
                source = HanhuaCommand.ResolveUnityRoot(source) ?? source;
            _runPhases = unity ? HanhuaCommand.UnityPhases : HanhuaCommand.Phases(kind);

            var current = DisplayedJob();
            var queued = current is { Status: HanhuaJobStatus.Queued }
                && HanhuaCatchUp.SameSource(current.SourcePath, source)
                && current.Kind == kind;
            var resume = current is { CanResume: true }
                && HanhuaCatchUp.SameSource(current.SourcePath, source)
                && current.Kind == kind;
            job = queued || resume
                ? current! with { Status = HanhuaJobStatus.Running, Engine = engine, Error = null, Message = "开始汉化", UpdatedUtc = DateTimeOffset.UtcNow }
                : new HanhuaJob(
                    Guid.NewGuid().ToString("N")[..12],
                    kind,
                    engine,
                    kind == HanhuaKind.Game ? HanhuaPhase.Copy : HanhuaPhase.Ocr,
                    HanhuaJobStatus.Running,
                    source,
                    kind == HanhuaKind.Image ? HanhuaCommand.ImageWorkPath(settings.HanhuaPackRoot, Guid.NewGuid().ToString("N")[..12]) : null,
                    null, 0, 0, "开始汉化", null, DateTimeOffset.UtcNow, DateTimeOffset.UtcNow);
        }
        _job = job;
        _store.Upsert(job);
        var active = _sessions.Active;
        _sessions.Remember(active with
        {
            JobId = job.Id,
            SourcePath = source,
            Kind = kind,
            Engine = job.Engine,
            Title = HanhuaSession.TitleFor(source),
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
        HanhuaEmptyState.Visibility = Visibility.Collapsed;
        ResultPreview.Visibility = Visibility.Collapsed;
        var unityJob = kind == HanhuaKind.Game && HanhuaCommand.LooksLikeUnity(source);
        AppendLog(catchUp
            ? unityJob
                ? "补翻译：收 unmatched 并填未译句子，不重装插件。"
                : "补翻译：只填未译句子，缺页才抽字，改动页才嵌字。"
            : HanhuaProgressStatus.StartBanner(kind, unityJob));
        StartElapsedTicker();
        ApplyProgressUi();
        UpdateButtons();
        try
        {
            if (kind == HanhuaKind.Game && HanhuaCommand.LooksLikeUnity(source))
            {
                if (catchUp)
                    await RunUnityCatchUpAsync(settings, job, source, _runCts.Token);
                else
                    await RunUnityAsync(settings, job, source, _runCts.Token);
            }
            else if (kind == HanhuaKind.Game)
                await RunLaunchAsync(HanhuaCommand.Game(settings, job.Engine, source, FillModel(settings), FillPort()), job.Engine, HanhuaPhase.Translate, _runCts.Token);
            else if (catchUp)
                await RunImageCatchUpAsync(settings, job, _runCts.Token);
            else
                await RunImageAsync(settings, job, _runCts.Token);
            if (_job.Status == HanhuaJobStatus.Cancelling)
                throw new OperationCanceledException();
            Finish(
                HanhuaJobStatus.Succeeded,
                _job.Phase,
                HanhuaCompletion.DescribeSuccess(kind, catchUp, _completionReceipts));
            await ShowPreviewAsync(_job.OutputPath);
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
                Finish(HanhuaJobStatus.Failed, _job.Phase, $"已停止汉化，释放填字模型失败：{error.Message}");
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
    }

    private void QueueActiveStart(HanhuaKind kind, HanhuaEngine engine, string source, bool catchUp)
    {
        if (string.IsNullOrWhiteSpace(source) || !Directory.Exists(source))
        {
            SetIdleStatus("请先选择有效的源目录。");
            return;
        }
        var active = _sessions.Active;
        var existing = DisplayedJob();
        var job = existing is { Status: HanhuaJobStatus.Queued }
            ? existing with { SourcePath = source, Kind = kind, Engine = engine, UpdatedUtc = DateTimeOffset.UtcNow }
            : new HanhuaJob(
                Guid.NewGuid().ToString("N")[..12],
                kind,
                engine,
                kind == HanhuaKind.Game ? HanhuaPhase.Copy : HanhuaPhase.Ocr,
                HanhuaJobStatus.Queued,
                source,
                null,
                null,
                0,
                0,
                null,
                null,
                DateTimeOffset.UtcNow,
                DateTimeOffset.UtcNow);
        var position = _queue.Enqueue(new HanhuaQueuedStart(active.Id, source, kind, engine, catchUp));
        var message = SessionJobQueue<HanhuaQueuedStart>.FormatStatus(position);
        job = job with { Message = message };
        _store?.Upsert(job);
        _sessions.Remember(active with
        {
            JobId = job.Id,
            SourcePath = source,
            Kind = kind,
            Engine = engine,
            Title = HanhuaSession.TitleFor(source),
        });
        SetIdleStatus(message);
        PersistSessions();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
    }

    private async Task StartNextQueuedAsync()
    {
        if (IsBusy || _chatBusy?.Invoke() == true || _videoBusy?.Invoke() == true) return;
        var next = _queue.Dequeue();
        if (next is null || _sessions.Sessions.All(session => session.Id != next.SessionId)) return;
        CaptureActiveForm();
        _sessions.Select(next.SessionId);
        ApplyActiveSessionToForm();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
        await StartAsync(next.CatchUp);
    }

    private async Task RunUnityAsync(LocalChatSettings settings, HanhuaJob job, string source, CancellationToken cancellationToken)
    {
        var root = HanhuaCommand.ResolveUnityRoot(source) ?? source;
        await RunLaunchAsync(
            HanhuaCommand.Unity(settings, job.Engine, root, fill: false, FillModel(settings), FillPort()),
            job.Engine,
            HanhuaPhase.Copy,
            cancellationToken);
        if (_job is null || _job.Status == HanhuaJobStatus.Cancelling) return;
        _job = _job with { OutputPath = root, UpdatedUtc = DateTimeOffset.UtcNow };
        if (HanhuaCommand.UnityHasDump(root))
        {
            await RunLaunchAsync(
                HanhuaCommand.UnityPrefill(settings, job.Engine, root, FillModel(settings), FillPort()),
                job.Engine,
                HanhuaPhase.Translate,
                cancellationToken);
            if (_job.Status == HanhuaJobStatus.Cancelling) return;
        }
        _job = _job with { OutputPath = root, UpdatedUtc = DateTimeOffset.UtcNow };
    }

    private async Task RunUnityCatchUpAsync(LocalChatSettings settings, HanhuaJob job, string source, CancellationToken cancellationToken)
    {
        var root = HanhuaCommand.ResolveUnityRoot(source) ?? source;
        await RunLaunchAsync(
            HanhuaCommand.Unity(settings, job.Engine, root, fill: true, FillModel(settings), FillPort()),
            job.Engine,
            HanhuaPhase.Translate,
            cancellationToken);
        if (_job is null || _job.Status == HanhuaJobStatus.Cancelling) return;
        _job = _job with { OutputPath = root, UpdatedUtc = DateTimeOffset.UtcNow };
    }

    private async Task RunImageAsync(LocalChatSettings settings, HanhuaJob job, CancellationToken cancellationToken)
    {
        var work = job.WorkPath ?? HanhuaCommand.ImageWorkPath(settings.HanhuaPackRoot, job.Id);
        Directory.CreateDirectory(work);
        _job = job with { WorkPath = work, UpdatedUtc = DateTimeOffset.UtcNow };
        var phases = new (HanhuaPhase Phase, HanhuaLaunch Launch)[]
        {
            (HanhuaPhase.Ocr, HanhuaCommand.AttachLocalPort(HanhuaCommand.ImageOcr(settings, job.SourcePath, work), FillPort())),
            (HanhuaPhase.Fill, HanhuaCommand.ImageFill(settings, job.Engine, work, FillModel(settings), FillPort())),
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
        _job = _job with { OutputPath = Directory.Exists(output) ? output : work };
    }

    private async Task RunImageCatchUpAsync(LocalChatSettings settings, HanhuaJob job, CancellationToken cancellationToken)
    {
        var work = job.WorkPath ?? HanhuaCommand.ImageWorkPath(settings.HanhuaPackRoot, job.Id);
        Directory.CreateDirectory(work);
        _job = job with { WorkPath = work, UpdatedUtc = DateTimeOffset.UtcNow };
        foreach (var phase in HanhuaCatchUp.Phases(job.SourcePath, work))
        {
            cancellationToken.ThrowIfCancellationRequested();
            var launch = phase switch
            {
                HanhuaPhase.Ocr => HanhuaCommand.AttachLocalPort(HanhuaCommand.ImageOcrCatchUp(settings, job.SourcePath, work), FillPort()),
                HanhuaPhase.Fill => HanhuaCommand.ImageFillCatchUp(settings, job.Engine, work, FillModel(settings), FillPort()),
                HanhuaPhase.Typeset => HanhuaCommand.AttachLocalPort(HanhuaCommand.ImageTypesetCatchUp(settings, work), FillPort()),
                _ => throw new InvalidOperationException(phase.ToString()),
            };
            await RunLaunchAsync(launch, job.Engine, phase, cancellationToken);
            if (_job.Status == HanhuaJobStatus.Cancelling) return;
        }
        var output = Path.Combine(work, "out");
        _job = _job with { OutputPath = Directory.Exists(output) ? output : work };
    }

    private async Task RunLaunchAsync(HanhuaLaunch launch, HanhuaEngine engine, HanhuaPhase phase, CancellationToken cancellationToken)
    {
        if (_job is null || _prepareGpu is null) return;
        var need = HanhuaCommand.GpuNeed(_job.Kind, engine, phase);
        GpuNeedChanged?.Invoke(this, new(need, need == HanhuaGpuNeed.Mit ? "汉化占用 GPU" : null));
        _job = HanhuaProgressStatus.BeginPhase(_job, phase);
        _store?.Upsert(_job);
        AppendLog($"开始{HanhuaProgressStatus.PhaseLabel(phase)}。");
        DispatcherQueue.TryEnqueue(ApplyProgressUi);
        await _prepareGpu(need, cancellationToken);
        var code = await _host.RunAsync(launch, OnProgress, line => AppendLog(line), cancellationToken);
        if (cancellationToken.IsCancellationRequested || _job.Status == HanhuaJobStatus.Cancelling)
            throw new OperationCanceledException();
        if (code != 0)
            throw new InvalidOperationException(string.IsNullOrWhiteSpace(_job.Error) ? $"脚本退出码 {code}。" : _job.Error);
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
        _job = _job with
        {
            Phase = phase,
            Done = done,
            Total = total,
            Message = progress.Message ?? _job.Message,
            OutputPath = string.IsNullOrWhiteSpace(progress.Output) ? _job.OutputPath : progress.Output,
            Error = progress.Type == "error" ? progress.Message : _job.Error,
            UpdatedUtc = DateTimeOffset.UtcNow,
        };
        _store?.Upsert(_job);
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
        if (_job is null) return;
        _job = _job with { Status = HanhuaJobStatus.Cancelling, UpdatedUtc = DateTimeOffset.UtcNow };
        _store?.Upsert(_job);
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
        _job = _job with { Status = status, Phase = phase, Message = display, Error = status == HanhuaJobStatus.Failed ? message : null, UpdatedUtc = DateTimeOffset.UtcNow };
        _store?.Upsert(_job);
        PersistSessions();
        AppendLog(display);
        var finished = HanhuaProgressStatus.FormatFinished(display, DisplayElapsed);
        if (_runningSessionId is not null)
            _sessionStatus[_runningSessionId] = OneLine(finished);
        if (_runningSessionId is null || _sessions.Sessions.Count == 0 || _runningSessionId == _sessions.Active.Id)
            SetIdleStatus(finished);
        HasInterruptedWork = false;
        InterruptedWorkSummary = null;
        OpenHanhuaOutputButton.IsEnabled = !string.IsNullOrWhiteSpace(_job.OutputPath);
        HanhuaErrorDetailsButton.Visibility = status == HanhuaJobStatus.Failed ? Visibility.Visible : Visibility.Collapsed;
    }

    private void AppendLog(string line, string? diagnosticLine = null)
    {
        lock (_detail)
            _detail.AppendLine(diagnosticLine ?? line);
        if (IsNoiseLog(line) || HanhuaProgressStatus.IsCounterOnlyLog(line)) return;
        var owner = _runningSessionId;
        DispatcherQueue.TryEnqueue(() =>
        {
            var lines = _log;
            if (owner is not null && _sessions.Sessions.Count > 0 && owner != _sessions.Active.Id)
            {
                if (!_sessionLogs.TryGetValue(owner, out var sessionLines))
                    _sessionLogs[owner] = sessionLines = [];
                lines = sessionLines;
            }
            lines.Add(line);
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
        var isEmpty = _log.Count == 0;
        HanhuaEmptyState.Visibility = isEmpty ? Visibility.Visible : Visibility.Collapsed;
        JobLogTitle.Visibility = isEmpty ? Visibility.Collapsed : Visibility.Visible;
        JobLogEmptyLabel.Visibility = isEmpty ? Visibility.Visible : Visibility.Collapsed;
        FollowJobLog();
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
        HanhuaStatusBox.Visibility = Visibility.Collapsed;
        HanhuaProgressSummary.Visibility = Visibility.Visible;
        HanhuaStatusBox.Text = live.StatusText;
        HanhuaPhaseTitle.Text = live.PhaseText;
        AutomationProperties.SetName(HanhuaStatusBox, live.StatusText);
        HanhuaStatusDetails.Text = live.DetailText;
        HanhuaStatusDetails.Visibility = string.IsNullOrWhiteSpace(live.DetailText)
            ? Visibility.Collapsed
            : Visibility.Visible;
        HanhuaProgressLine.Visibility = Visibility.Visible;
        HanhuaJobProgress.Visibility = Visibility.Visible;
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
        HanhuaJobPercentText.Visibility = Visibility.Collapsed;
        UpdateButtons();
    }

    private void UpdateButtons()
    {
        var busy = ViewingRunning;
        var compact = NeedsCompactPrimaryAction;
        CancelHanhuaButton.Visibility = busy && !compact ? Visibility.Visible : Visibility.Collapsed;
        var primaryAction = busy ? "取消" : "开始汉化";
        ComposerStartButton.Content = primaryAction;
        CompactComposerStartButton.Content = primaryAction;
        UpdateCompactPrimaryAction();
        KindBox.IsEnabled = !busy;
        EngineBox.IsEnabled = !busy;
        PickFolderButton.IsEnabled = !busy;
        var displayed = DisplayedJob();
        var play = CanPlayUnity(displayed);
        if (OpenHanhuaOutputButton is not null)
        {
            OpenHanhuaOutputButton.Content = play ? "启动汉化版" : "打开结果";
            AutomationProperties.SetName(OpenHanhuaOutputButton, play ? "启动汉化版" : "打开汉化结果");
            OpenHanhuaOutputButton.IsEnabled = !busy && displayed?.OutputPath is { Length: > 0 } path
                && !_launchedUnityGames.Contains(path);
        }
        if (CatchUpHanhuaButton is not null)
            CatchUpHanhuaButton.Visibility = !busy && !play && CatchUpTarget() is not null
                ? Visibility.Visible
                : Visibility.Collapsed;
    }

    private async Task ShowPreviewAsync(string? output)
    {
        if (string.IsNullOrWhiteSpace(output) || !Directory.Exists(output)) return;
        var png = Directory.GetFiles(output)
            .Where(path => HanhuaCatchUp.ImageSuffixes.Contains(Path.GetExtension(path)))
            .OrderByDescending(File.GetLastWriteTimeUtc)
            .FirstOrDefault();
        if (png is null) return;
        try
        {
            var file = await StorageFile.GetFileFromPathAsync(png);
            using IRandomAccessStream stream = await file.OpenReadAsync();
            var image = new BitmapImage();
            await image.SetSourceAsync(stream);
            ResultPreview.Source = image;
            ResultPreview.Visibility = Visibility.Visible;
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

    private static string OneLine(string text)
        => string.IsNullOrWhiteSpace(text) ? "等待开始" : text.Replace('\n', ' ').Replace('\r', ' ').Trim();
}
