// Only loaded by the isolated acceptance runner. No reference from the shipped app.
using System.Reflection;
using System.Collections;
using System.Runtime.ExceptionServices;
using System.Text.Json;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Xaml.Documents;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Automation.Provider;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using Windows.Foundation;
using Windows.Storage.Streams;
using Windows.Graphics.Imaging;

public static class StartupHook
{
    // Observe the private window before navigation. Inspect only arranged controls.
    // LayoutUpdated catches short intermediate states even between render callbacks.
    private sealed class VideoEntryTrace(FrameworkElement root, string sessionId)
    {
        private FrameworkElement? _panel;
        private readonly List<object> _samples = [];
        private readonly System.Diagnostics.Stopwatch _clock = System.Diagnostics.Stopwatch.StartNew();

        public void Start()
        {
            root.LayoutUpdated += OnLayout;
            CompositionTarget.Rendering += OnRendering;
        }

        public object Stop()
        {
            root.LayoutUpdated -= OnLayout;
            CompositionTarget.Rendering -= OnRendering;
            Sample("final");
            return new { samples = _samples };
        }

        private void OnLayout(object? sender, object args) => Sample("layout");
        private void OnRendering(object? sender, object args) => Sample("render");

        private void Sample(string phase)
        {
            if (_samples.Count >= 250 && phase != "final") return;
            _panel ??= Enumerate(root).FirstOrDefault(e => e.GetType().Name == "VideoGenerationPanel");
            if (_panel is null || !Shown(_panel)) return;
            var session = _panel.GetType().GetProperty("ActiveSession")?.GetValue(_panel);
            if (session?.GetType().GetProperty("Id")?.GetValue(session) as string != sessionId) return;
            bool Has(string name) => _panel.FindName(name) is FrameworkElement element && Shown(element);
            _samples.Add(new { ms = _clock.ElapsedMilliseconds, phase,
                editor = Has("VideoComposerSurface"), landing = Has("VideoIntroduction"),
                draft = Has("StudioDraftStrip"), clip = Has("VideoPreviewFrame"),
                play = Has("VideoPlayPauseButton"), loading = Has("VideoOpeningHint") });
        }

        private static bool Shown(FrameworkElement element)
        {
            if (!element.IsLoaded || element.ActualWidth <= 0 || element.ActualHeight <= 0) return false;
            for (DependencyObject? node = element; node != null; node = VisualTreeHelper.GetParent(node))
                if (node is UIElement view && (view.Visibility != Visibility.Visible || view.Opacity == 0)) return false;
            return true;
        }
    }

    private static VideoEntryTrace? _videoEntryTrace;

    private static TaskCompletionSource<bool>? HeldWrite;
    private static (TaskCompletionSource<string?> Choice, Task Apply)? PendingFramePick;
    private static int SelectedWindowIndex;
    private static string? CapturedCopyText;
    private static int CapturedCopyCount;
    private static bool CopyCaptureInstalled;
    private static UIElement? PointerTraceRoot;
    private static readonly List<PointerTraceEntry> PointerTrace = [];
    private const int PointerTraceLimit = 12;
    private static int InnerWheels;
    private static bool LastShift;
    private static byte[]? SavedKeys;
    [System.Runtime.InteropServices.DllImport("user32.dll")]
    private static extern bool GetKeyboardState([System.Runtime.InteropServices.Out] byte[] state);
    [System.Runtime.InteropServices.DllImport("user32.dll")]
    private static extern bool SetKeyboardState(byte[] state);

    private sealed record ElementTrace(string Type, string? Id, string? Role);
    private sealed record PointerTraceEntry(string Event, double X, double Y,
        string? OriginalType, string? OriginalId, string? OriginalRole,
        IReadOnlyList<ElementTrace> Ancestors);

    public static void Initialize()
    {
        if (Path.GetFileNameWithoutExtension(Environment.ProcessPath) != "QwenLocalChat.WinUI") return;
        if (Environment.GetEnvironmentVariable("LOCAL_AI_FRAME_TEST") is not { } dir) return;
        var fixtureRoot = Environment.GetEnvironmentVariable("QWEN_LOCAL_CHAT_ROOT");
        var installedRelease = Environment.GetEnvironmentVariable("LOCAL_AI_RELEASE_TEST") == "1";
        // Fixture runs override the workspace root. Installed-release runs deliberately
        // leave it unset so AppPaths exercises its per-user installed-app layout.
        if (fixtureRoot != Path.Combine(dir, "local-chat") && !installedRelease) return;
        StartupDiagnostics.Begin(dir);
        _ = Task.Run(async () => {
            try { await Watch(dir); }
            catch (Exception e) { File.WriteAllText(Path.Combine(dir,"error.txt"), e.ToString()); }
        });
    }

    private static async Task Watch(string dir)
    {
        var req = Path.Combine(dir, "request.json");
        var observing = false;
        while (true)
        {
            await Task.Delay(35);
            if (!File.Exists(req)) continue;
            var app = Assembly.GetEntryAssembly()?.GetType("QwenLocalChat_WinUI.App");
            if (app?.GetProperty("DispatcherQueue")?.GetValue(null) is not DispatcherQueue dispatcher)
                continue;
            // Python publishes a complete request via rename. Windows can expose
            // the new path before releasing the handle used for that rename.
            // Retry *claiming* the request, never replay an executed UI action.
            string message;
            try {
                using (var input = new FileStream(req, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
                using (var reader = new StreamReader(input))
                    message = reader.ReadToEnd();
                File.Delete(req);
            }
            catch (IOException ex) when ((ex.HResult & 0xffff) is 32 or 33) {
                continue; // The runner has a bounded per-request deadline.
            }
            using var doc = JsonDocument.Parse(message);
            var action = doc.RootElement.GetProperty("action").GetString()!;
            var target = doc.RootElement.GetProperty("id").GetString()!;
            var value = doc.RootElement.TryGetProperty("value", out var supplied) ? supplied.GetString() : null;
            var reply = new TaskCompletionSource<object>(TaskCreationOptions.RunContinuationsAsynchronously);
            if (!dispatcher.TryEnqueue(async () => {
                IReadOnlyList<FrameworkElement> visible = [];
                object? historyFailure = null;
                try {
                    if (!observing)
                    {
                        observing = true;
                        Application.Current.UnhandledException += (_, error) =>
                        {
                            try { File.AppendAllText(Path.Combine(dir, "unhandled.txt"), $"{error.Message}\n{error.Exception}\n"); }
                            catch (IOException) { }
                        };
                    }
                    var window = app.GetProperty("Window")?.GetValue(null) as Window;
                    if (action == "windows" || SelectedWindowIndex != 0)
                    {
                        var all = (app.GetProperty("WorkspaceWindows", BindingFlags.NonPublic | BindingFlags.Static)
                            ?.GetValue(null) as IEnumerable)?.Cast<Window>().ToArray() ?? [window!];
                        if (action == "windows")
                        {
                            if (int.TryParse(target, out var index)) SelectedWindowIndex = index;
                            reply.SetResult(new { windows = all.Select(w => new
                            {
                                hwnd = WinRT.Interop.WindowNative.GetWindowHandle(w).ToInt64(),
                                visible = w.AppWindow.IsVisible,
                            }).ToArray(), selected = SelectedWindowIndex });
                            return;
                        }
                        window = all[SelectedWindowIndex];
                    }
                    if (action == "foreground-test-window")
                    {
                        var hwnd = WinRT.Interop.WindowNative.GetWindowHandle(window!);
                        reply.SetResult(new { hwnd = hwnd.ToInt64(), appWindowId = window!.AppWindow.Id.Value,
                            visible = window.AppWindow.IsVisible });
                        return;
                    }
                    if (action == "workspace-ready")
                    {
                        var loaded = window?.Content is FrameworkElement { XamlRoot: not null } content
                            && Enumerate(content).Any(e => Id(e) == "SettingsButton" && e.IsLoaded);
                        reply.SetResult(new { loaded });
                        return;
                    }
                    // Native review windows are separate WinUI Windows.  The normal
                    // probe root is the main app window, so expose a deliberately
                    // narrow test-only route for the private-desktop acceptance
                    // runner.  Use reflection so this hook still builds before the
                    // production review host has been added to a candidate branch.
                    if (action.StartsWith("review-", StringComparison.Ordinal))
                    {
                        await ReviewWindowRequestAsync(action, target, value, dir, reply);
                        return;
                    }
                    var root = (FrameworkElement)window!.Content;
                    visible = Enumerate(root).ToList();
                    if (action == "new-command")
                    {
                        var page = visible.First(e => e.GetType().Name == "MainPage");
                        var button = page.FindName("NewSessionButton") as Button
                            ?? throw new InvalidOperationException("Missing shared New command");
                        var chain = new List<object>();
                        for (DependencyObject? node = button; node != null; node = VisualTreeHelper.GetParent(node))
                            if (node is FrameworkElement element)
                                chain.Add(new { element.Name, type = node.GetType().Name, width = element.ActualWidth,
                                    height = element.ActualHeight, visible = element.Visibility == Visibility.Visible, element.IsLoaded,
                                    element.IsHitTestVisible, row = Grid.GetRow(element), column = Grid.GetColumn(element) });
                        reply.SetResult(new { chain, name = AutomationProperties.GetName(button),
                            present = visible.Contains(button), button.IsEnabled,
                            hasDraft = page.GetType().GetMethod("HasLandingDraft", BindingFlags.Instance | BindingFlags.NonPublic)?.Invoke(page, null) });
                        return;
                    }
                    if (action == "studio-surface")
                    {
                        // Use a real child as OriginalSource. This exercises the dispatch
                        // boundary without claiming a mouse event on an inactive desktop.
                        var panel = visible.Single(e => e.GetType().Name == "VideoGenerationPanel");
                        var source = panel.FindName(target!) as FrameworkElement;
                        if (source == null || !visible.Contains(source) || !source.IsLoaded)
                            throw new InvalidOperationException("Hidden video surface: " + target);
                        var dismiss = panel.GetType().GetMethod("DismissStudioLayer", BindingFlags.NonPublic | BindingFlags.Instance);
                        dismiss?.Invoke(panel, [source]);
                        bool On(string name) => panel.FindName(name) is UIElement { Visibility: Visibility.Visible };
                        reply.SetResult(new { adapter = dismiss != null, source = source.Name, parameters = On("VideoJobParametersDetails"),
                            lora = On("VideoLoraEditor"), mentions = On("VideoMentionList"), templates = On("VideoTemplatePicker") });
                        return;
                    }
                    if (action == "dialog-surface")
                    {
                        var dialogs = VisualTreeHelper.GetOpenPopupsForXamlRoot(root.XamlRoot)
                            .Where(p => p.IsOpen && p.Child != null).SelectMany(p => Enumerate(p.Child))
                            .Concat(visible).OfType<ContentDialog>().Distinct().ToArray();
                        if (target == "count") { reply.SetResult(new { count = dialogs.Length }); return; }
                        var dialog = dialogs.Single();
                        if (target == "review-scroll")
                        {
                            var view = (ScrollViewer)dialog.Content;
                            var focused = Microsoft.UI.Xaml.Input.FocusManager.GetFocusedElement(root.XamlRoot);
                            reply.SetResult(new { id = Id(dialog), tab = view.IsTabStop, focused = ReferenceEquals(focused, view),
                                offset = view.VerticalOffset, maximum = view.ScrollableHeight });
                            return;
                        }
                        var card = Enumerate(dialog).First(e => e.Name == "BackgroundElement" && e is Border);
                        var start = card.TransformToVisual(null).TransformPoint(new Point(0, 0));
                        var layout = (Grid)VisualTreeHelper.GetParent(card);
                        var origin = layout.TransformToVisual(null).TransformPoint(new Point(0, 0));
                        var center = new Point(start.X + card.ActualWidth / 2, start.Y + card.ActualHeight / 2);
                        var point = target == "card" ? center
                            : start.X - origin.X > 8 ? new Point((start.X + origin.X) / 2, center.Y)
                            : new Point(center.X, (start.Y + card.ActualHeight + origin.Y + layout.ActualHeight) / 2);
                        var ancestors = new List<string>();
                        for (DependencyObject? node = layout; node != null; node = VisualTreeHelper.GetParent(node))
                            ancestors.Add(node.GetType().Name + "." + (node as FrameworkElement)?.Name + ":" + VisualTreeHelper.GetChildrenCount(node));
                        var hits = VisualTreeHelper.FindElementsInHostCoordinates(point, dialog)
                            .OfType<FrameworkElement>().ToArray();
                        var source = hits.FirstOrDefault();
                        var owner = Assembly.GetEntryAssembly()?.GetType("QwenLocalChat_WinUI.DialogAppearance");
                        var dismiss = owner?.GetMethod("DismissPreview", BindingFlags.Static | BindingFlags.NonPublic);
                        var inside = source != null && IsDescendantOf(source, card);
                        var marked = owner?.GetField("PreviewProperty", BindingFlags.Static | BindingFlags.NonPublic)?.GetValue(null) is DependencyProperty property
                            && dialog.GetValue(property) is true;
                        var surface = owner?.GetMethod("PreviewSurface", BindingFlags.Static | BindingFlags.NonPublic)?.Invoke(null, [dialog]);
                        var matchedRoot = ReferenceEquals(surface, layout);
                        var loaded = dialog.IsLoaded;
                        var brush = layout.Background?.GetType().Name;
                        var outsideCard = point.X < start.X || point.X > start.X + card.ActualWidth
                            || point.Y < start.Y || point.Y > start.Y + card.ActualHeight;
                        var inHost = point.X >= origin.X && point.X < origin.X + layout.ActualWidth
                            && point.Y >= origin.Y && point.Y < origin.Y + layout.ActualHeight;
                        var dismissed = dismiss?.Invoke(null, [dialog, source]) is true;
                        reply.SetResult(new { adapter = dismiss != null, inside, dismissed, x = point.X, y = point.Y,
                            outsideCard, inHost, brush, marked, matchedRoot, loaded, ancestors, left = start.X, top = start.Y, ox = origin.X, oy = origin.Y,
                            hit = source?.Name, route = hits.Take(10).Select(e => e.GetType().Name + "." + e.Name).ToArray(),
                            parts = Enumerate(dialog).Where(e => e.Name is "LayoutRoot" or "SmokeLayerBackground" or "BackgroundElement")
                                .Select(e => new { e.Name, e.ActualWidth, e.ActualHeight, e.IsHitTestVisible }).ToArray() });
                        return;
                    }
                    if (action == "video-entry-trace")
                    {
                        if (target == "start")
                        {
                            _videoEntryTrace?.Stop();
                            _videoEntryTrace = new(root, value ?? throw new ArgumentException("Expected video session ID"));
                            _videoEntryTrace.Start();
                            reply.SetResult(true);
                        }
                        else
                        {
                            reply.SetResult(_videoEntryTrace?.Stop() ?? throw new InvalidOperationException("Trace not started"));
                            _videoEntryTrace = null;
                        }
                        return;
                    }
                    if (action is "seedRecall" or "seedChatTurn")
                    {
                        // Seed a submitted line without sending a message or starting a generator.
                        var boxId = action == "seedChatTurn" ? "MessageInput" : target;
                        var (surface, field) = boxId switch
                        {
                            "MessageInput" => ("MainPage", "_inputHistory"),
                            "VideoPromptInput" => ("VideoGenerationPanel", "_promptHistory"),
                            _ => throw new ArgumentException("Unknown history input")
                        };
                        _ = FindInteractive(visible, root, boxId);
                        var owner = visible.Single(e => e.GetType().Name == surface);
                        var history = owner.GetType().GetField(field, BindingFlags.NonPublic | BindingFlags.Instance)
                            ?.GetValue(owner) ?? throw new InvalidOperationException("Missing input history");
                        object[] args = action == "seedChatTurn" ? [value!, target] : [value!];
                        var record = history.GetType().GetMethod("Record", args.Select(_ => typeof(string)).ToArray())
                            ?? throw new MissingMethodException("Record");
                        record.Invoke(history, args);
                        reply.SetResult(true);
                        return;
                    }
                    if (action == "image-original-path")
                    {
                        // Exercise the live export guard without asking Windows to overwrite a file.
                        var page = visible.First(e => e.GetType().Name == "MainPage");
                        var store = page.GetType().GetField("_imageStore", BindingFlags.NonPublic | BindingFlags.Instance)
                            ?.GetValue(page) ?? throw new InvalidOperationException("Image store is not ready");
                        var guard = store.GetType().GetMethod("IsOriginalPath", [typeof(string)])
                            ?? throw new MissingMethodException("IsOriginalPath");
                        reply.SetResult(new { isOriginal = (bool)guard.Invoke(store, [target])! });
                        return;
                    }
                    if (action == "queue-sample") {
                        // Exercise the application's queue and UI subscribers without contacting a service.
                        const BindingFlags member = BindingFlags.NonPublic | BindingFlags.Public | BindingFlags.Instance;
                        var page = EnumerateAll(root).First(element => element.GetType().Name == "MainPage");
                        var shared = page.GetType().GetField("_shared", member)!.GetValue(page)!;
                        var queue = shared.GetType().GetField("MemoryQueue", member)!.GetValue(shared)!;
                        var sessions = page.GetType().GetField("_sessions", member)!.GetValue(page)!;
                        var active = sessions.GetType().GetProperty("Active", member)!.GetValue(sessions)!;
                        var id = (string)active.GetType().GetProperty("Id", member)!.GetValue(active)!;
                        void Enqueue(Func<CancellationToken, Task> write)
                        {
                            var method = queue.GetType().GetMethod("Enqueue", new[] { typeof(string), write.GetType() });
                            if (method != null) method.Invoke(queue, new object[] { id, write });
                            else queue.GetType().GetMethod("Enqueue")!.Invoke(queue, new object[] { write });
                        }
                        var sf = shared.GetType().GetField("Settings", member)!;
                        var settings = sf.GetValue(shared)!;
                        var copy = typeof(object).GetMethod("MemberwiseClone", member)!.Invoke(settings, null)!;
                        copy.GetType().GetProperty("UseMemos")!.SetValue(copy, true);
                        sf.SetValue(shared, copy);
                        try {
                            if (target == "hold") {
                                var pending = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
                                HeldWrite = pending;
                                Enqueue(_ => pending.Task);
                            } else {
                                if (target == "release") HeldWrite!.SetException(new IOException("fixture-A"));
                                else if (target == "ok") Enqueue(_ => Task.CompletedTask);
                                else throw new InvalidOperationException(target);
                                await (Task)queue.GetType().GetMethod("DrainAsync")!.Invoke(queue, null)!;
                                await Task.Delay(240);
                            }
                        } finally { sf.SetValue(shared, settings); }
                        reply.SetResult(new { id, pending = queue.GetType().GetProperty("PendingCount")!.GetValue(queue) });
                    }
                    else if (action == "trace-pointer") {
                        if (string.Equals(target, "stop", StringComparison.OrdinalIgnoreCase))
                            StopPointerTrace();
                        else
                            StartPointerTrace(root);
                        reply.SetResult(new { tracing = PointerTraceRoot is not null, events = PointerTrace,
                            surface = PointerDiagnosticState(root) });
                    }
                    else if (action == "pointer-trace-state") {
                        reply.SetResult(new { tracing = PointerTraceRoot is not null, events = PointerTrace,
                            surface = PointerDiagnosticState(root) });
                    }
                    else if (action == "transcript-point-geometry") {
                        if (!TryReadPoint(value, out var point))
                            throw new ArgumentException("transcript-point-geometry requires value 'x,y' in root DIP coordinates");
                        var source = FindTranscriptHoverSource(root, point)
                            ?? throw new InvalidOperationException("No visual owns the requested geometry point.");
                        reply.SetResult(new {
                            scale = root.XamlRoot.RasterizationScale,
                            coordinateSeed = "test-hook-hit-point",
                            source = DescribeElement(source),
                            messageSurface = TranscriptMessageSurface(source, root),
                            codeViewport = NearestCodeViewport(source, root),
                            surface = PointerDiagnosticState(root)
                        });
                    }
                    else if (action == "transcript-hover-path") {
                        // All points use normal XAML hit testing. Keep file polling and
                        // JSON round trips out of the timing of a continuous movement.
                        using var path = JsonDocument.Parse(value ?? "[]");
                        if (path.RootElement.GetArrayLength() is < 2 or > 40)
                            throw new ArgumentException("Expected 2 to 40 hover points.");
                        var samples = new List<object>();
                        // Do not walk the entire visual tree for every reported
                        // property while measuring the dwell time.
                        var copy = FindNamed(root, "TranscriptVisibleMessageCopyAction")
                            ?? throw new InvalidOperationException("Missing transcript copy action.");
                        var page = EnumerateAll(root).First(element => element.GetType().Name == "MainPage");
                        var start = System.Diagnostics.Stopwatch.GetTimestamp();
                        foreach (var part in path.RootElement.EnumerateArray()) {
                            var point = new Point(part[0].GetDouble(), part[1].GetDouble());
                            int hold = part[2].GetInt32();
                            if (hold is < 1 or > 500) throw new ArgumentOutOfRangeException(nameof(hold));
                            var source = FindTranscriptHoverSource(root, point)
                                ?? throw new InvalidOperationException("No visual owns the requested hover point.");
                            var delivered = InvokeTranscriptHoverRoute(root, source, point);
                            await Task.Delay(hold);
                            var state = new {
                                messageAction = new { visibility = copy.Visibility.ToString() },
                                hoveredRole = HoveredRole(page)
                            };
                            samples.Add(new {
                                point = new[] { point.X, point.Y },
                                source = DescribeElement(source), sourceRole = Role(source), surface = state,
                                delivered = System.Diagnostics.Stopwatch.GetElapsedTime(start, delivered).TotalSeconds,
                                sampled = System.Diagnostics.Stopwatch.GetElapsedTime(start).TotalSeconds
                            });
                        }
                        reply.SetResult(new { samples });
                    }
                    else if (action == "transcript-hover-point") {
                        if (!TryReadPoint(value, out var point))
                            throw new ArgumentException("transcript-hover-point requires value 'x,y' in root DIP coordinates");
                        var source = FindTranscriptHoverSource(root, point)
                            ?? throw new InvalidOperationException("No visual owns the requested hover point.");
                        InvokeTranscriptHoverRoute(root, source, point);
                        await Task.Delay(25);
                        reply.SetResult(new {
                            route = "test-hook-shared-hover-resolution",
                            coordinateSeed = "test-hook-hit-point",
                            source = DescribeElement(source),
                            sourceRole = Role(source),
                            owner = TranscriptOwner(source),
                            messageSurface = TranscriptMessageSurface(source, root),
                            codeViewport = NearestCodeViewport(source, root),
                            sourceInTranscript = IsDescendantOf(source, FindNamed(root, "TranscriptList")!),
                            sourceIsMessageAction = IsTranscriptMessageActionSource(root, source),
                            point = new { x = point.X, y = point.Y },
                            surface = PointerDiagnosticState(root)
                        });
                    }
                    else if (action == "transcript-body-leave") {
                        InvokeTranscriptHoverRoute(root, null, null);
                        await Task.Delay(25);
                        reply.SetResult(new {
                            route = "test-hook-shared-hover-resolution",
                            surface = PointerDiagnosticState(root)
                        });
                    }
                    else if (action == "workspace-press") {
                        // Invoke the timed gesture at the pointer adapter boundary on the inactive desktop.
                        // Actual capture, hardware movement and system dispatch are intentionally not simulated.
                        var page = visible.First(e => e.GetType().Name == "MainPage");
                        var selector = visible.OfType<ListView>().First(e => Id(e) == "ModeSelector");
                        var modes = selector.Items.OfType<ListViewItem>().Where(m => m.Visibility == Visibility.Visible).ToArray();
                        var item = modes.FirstOrDefault(m => Id(m) == target);
                        var point = item is null ? new Point(-40, -40) : item.TransformToVisual(selector)
                            .TransformPoint(new Point(item.ActualWidth / 2, item.ActualHeight / 2));
                        void Call(string name, params object[] args) {
                            var method = page.GetType().GetMethod(name, BindingFlags.Instance | BindingFlags.NonPublic)
                                ?? throw new InvalidOperationException("No workspace gesture: " + name);
                            method.Invoke(page, args);
                        }
                        switch (value) {
                            case "begin":
                                if (item == null) throw new InvalidOperationException("No visible workspace");
                                Call("BeginModePress", item, point); break;
                            case "move": Call("MoveModePress", point); break;
                            case "slip": Call("MoveModePress", new Point(point.X + 10, point.Y)); break;
                            case "release": Call("FinishModePress", point); break;
                            case "cancel": Call("CancelModePress"); break;
                            case "read": break;
                            default: throw new InvalidOperationException("Unknown workspace press phase");
                        }
                        var cue = EnumerateAll(selector.XamlRoot.Content).OfType<Border>().FirstOrDefault(b => b.Name == "ModeDropCue");
                        reply.SetResult(new {
                            selected = (selector.SelectedItem as FrameworkElement)?.Name,
                            order = selector.Items.OfType<ListViewItem>().Where(m => m.Visibility == Visibility.Visible).Select(i => Id(i)).ToArray(),
                            cue = cue?.Visibility == Visibility.Visible,
                            transitions = selector.ItemContainerTransitions?.Select(x => x.GetType().Name).ToArray(),
                            bounds = selector.Items.OfType<ListViewItem>().Where(i => i.Visibility == Visibility.Visible).Select(i => new {
                                id = Id(i), x = i.TransformToVisual(selector).TransformPoint(new Point()).X,
                                y = i.TransformToVisual(selector).TransformPoint(new Point()).Y,
                                template = VisualTreeHelper.GetChild(i, 0).GetType().Name,
                                wired = VisualTreeHelper.GetChild(i, 0) is FrameworkElement face &&
                                    !face.IsHoldingEnabled && face.ManipulationMode == Microsoft.UI.Xaml.Input.ManipulationModes.None,
                                name = AutomationProperties.GetName(i),
                                selected = i.IsSelected,
                                shortcut = AutomationProperties.GetAcceleratorKey(i),
                                tooltip = ToolTipService.GetToolTip(i)?.ToString()
                            }).ToArray(),
                            mode = "test-hook-timed-gesture"
                        });
                    }
                    else if (action == "workspace-shortcut-owners") {
                        // Every selectable workspace retains its own accelerator after sorting.
                        var targets = new[] { "ChatModeTooltipTarget", "VideoModeTooltipTarget", "HanhuaModeTooltipTarget", "ImageDockButton" };
                        var shortcuts = visible
                            .SelectMany(e => e.KeyboardAccelerators
                                .Where(k => k.Key is Windows.System.VirtualKey.Number1 or Windows.System.VirtualKey.Number2 or Windows.System.VirtualKey.Number3 or Windows.System.VirtualKey.Number4)
                                .Select(k => new { owner = Id(e), key = k.Key.ToString(), modifiers = k.Modifiers.ToString() }))
                            .ToArray();
                        var tips = targets.Select(id => {
                            var item = visible.First(e => Id(e) == id);
                            var center = item.TransformToVisual(root).TransformPoint(new Point(item.ActualWidth / 2, item.ActualHeight / 2));
                            var hits = VisualTreeHelper.FindElementsInHostCoordinates(center, root).Take(10).OfType<FrameworkElement>().ToArray();
                            var hit = hits.FirstOrDefault();
                            bool targetHit = false;
                            for (DependencyObject? parent = hit; parent is not null; parent = VisualTreeHelper.GetParent(parent))
                                if (ReferenceEquals(parent, item)) { targetHit = true; break; }
                            return new { id, targetHit, x = center.X, y = center.Y, w = item.ActualWidth, h = item.ActualHeight,
                                hits = hits.Select(x => $"{x.GetType().Name}/{Id(x)}").ToArray(), tooltip = ToolTipService.GetToolTip(item)?.ToString() };
                        }).ToArray();
                        var search = visible.SelectMany(e => e.KeyboardAccelerators
                            .Where(k => k.Key == Windows.System.VirtualKey.K && k.Modifiers == Windows.System.VirtualKeyModifiers.Control)
                            .Select(k => new { owner = e.GetType().Name, placement = e.KeyboardAcceleratorPlacementMode.ToString() }))
                            .ToArray();
                        var imageShortcuts = shortcuts.Where(k => k.key == Windows.System.VirtualKey.Number4.ToString()
                            && k.modifiers == Windows.System.VirtualKeyModifiers.Control.ToString())
                            .Select(k => k.owner).ToArray();
                        reply.SetResult(new { shortcuts, tips, search, imageShortcuts });
                    }
                    else if (action == "sample-dialog") {
                        // Intentionally no Style or application factory. Exercise a future WinUI entry.
                        var sample = new ContentDialog {
                            XamlRoot = root.XamlRoot, Title = "再核对一下这次修改",
                            DefaultButton = target == "safe" ? ContentDialogButton.Close : ContentDialogButton.None,
                            PrimaryButtonText = "保存新的副本", SecondaryButtonText = "Review changes",
                            CloseButtonText = "取消", Content = new TextBox { Text = "独立草稿" }
                        };
                        AutomationProperties.SetAutomationId((TextBox)sample.Content, "IndependentDraft");
                        // Opened may precede template loading. The caller also waits for
                        // the visible editor before measuring the dialog's real buttons.
                        sample.Opened += (_, _) => sample.DispatcherQueue.TryEnqueue(() => reply.TrySetResult(true));
                        _ = sample.ShowAsync();
                    }
                    else if (action == "flyout-surface") {
                        var host = InteractiveElements(visible, root).OfType<FlyoutPresenter>()
                            .FirstOrDefault(e => e.IsLoaded && e.ActualHeight > 0);
                        var border = host is null ? null : Enumerate(host).OfType<Border>().FirstOrDefault();
                        var fill = border?.Background as SolidColorBrush;
                        reply.SetResult(new { width = border?.ActualWidth, height = border?.ActualHeight,
                            theme = host?.ActualTheme.ToString(), type = border?.Background?.GetType().Name,
                            color = fill is null ? null : $"#{fill.Color.R:X2}{fill.Color.G:X2}{fill.Color.B:X2}" });
                    }
                    else if (action == "open-tooltips") {
                        var popups = VisualTreeHelper.GetOpenPopupsForXamlRoot(root.XamlRoot)
                            .Where(popup => popup.Child is not null)
                            .Select(DescribeOpenPopup)
                            .ToArray();
                        reply.SetResult(new { popups });
                    }
                    else if (action == "hit-test-point") {
                        if (!TryReadPoint(value, out var point))
                            throw new ArgumentException("hit-test-point requires value 'x,y' in root DIP coordinates");
                        var first = VisualTreeHelper.FindElementsInHostCoordinates(point, root).Take(12).ToArray();
                        var hits = first.Select(DescribeElement).ToArray();
                        bool ownsFirst = !string.IsNullOrEmpty(target) && first.Length > 0
                            && IsDescendantOf(first[0], FindInteractive(visible, root, target));
                        reply.SetResult(new { x = point.X, y = point.Y, hits, ownsFirst });
                    }
                    else if (action == "click-point") {
                        if (!TryReadPoint(value, out var point))
                            throw new ArgumentException("click-point requires value 'x,y' in root DIP coordinates");
                        var item = FindInteractiveAtPoint(root, point)
                            ?? throw new InvalidOperationException("No interactive control owns the requested point.");
                        ActivateInteractive(item, root, Id(item));
                        reply.SetResult(new { id = Id(item), x = point.X, y = point.Y });
                    }
                    else if (action == "edit-question") {
                        // With two questions the generic click follows the viewport, not
                        // the saved conversation order. Invoke only the requested row.
                        const string edit = "EditUserMessageButton";
                        if (string.IsNullOrWhiteSpace(target)) throw new ArgumentException("Missing question ID.");
                        var item = InteractiveElements(visible, root).OfType<Button>().Single(button =>
                            Id(button) == edit && button.Tag is { } entry &&
                            entry.GetType().GetProperty("TurnId", BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic)
                                ?.GetValue(entry) as string == target);
                        ActivateInteractive(item, root, edit);
                        reply.SetResult(true);
                    }
                    else if (action == "click") {
                        var item = FindInteractive(visible, root, target!);
                        try { ActivateInteractive(item, root, target!); }
                        catch (Exception) when (target is "BrowseRecentChats" or "ImageHomeMore" or "StudioHomeMore" or
                            "CompactHistoryButton" or "ImageActions" or "ImagePickMore" or "ImageMoreIdeas")
                        {
                            // Still in the failing UI dispatch. Do not wait, close a popup or retry the click.
                            historyFailure = HistoryFailure(item, root);
                            throw;
                        }
                        reply.SetResult(true);
                    }
                    else if (action is "panel-state" or "panel-drag") {
                        var item = FindInteractive(visible, root, target!);
                        var popup = VisualTreeHelper.GetOpenPopupsForXamlRoot(root.XamlRoot)
                            .FirstOrDefault(p => p.Child is not null && IsDescendantOf(item, p.Child));
                        var panel = popup?.Child switch {
                            FlyoutPresenter presenter => (FrameworkElement)presenter,
                            ContentDialog dialog => Enumerate(dialog).First(e => e.Name == "BackgroundElement"),
                            _ => visible.First(e => e.Name is "ExpandedEditorContent" or "ExitPromptCard" or "WorkflowCard" or "HanhuaGlossaryEditor"
                                && IsDescendantOf(item, e))
                        };
                        var grip = Enumerate(panel).OfType<Thumb>().FirstOrDefault(e => Id(e) == "FloatingPanelGrip");
                        object Box(FrameworkElement e) {
                            var p = e.TransformToVisual(root).TransformPoint(new Point());
                            return new { x=p.X, y=p.Y, w=e.ActualWidth, h=e.ActualHeight };
                        }
                        bool Hit(FrameworkElement? e) {
                            if (e is null || e.ActualWidth <= 0 || e.ActualHeight <= 0) return false;
                            var p = e.TransformToVisual(root).TransformPoint(new Point(e.ActualWidth / 2, e.ActualHeight / 2));
                            var first = VisualTreeHelper.FindElementsInHostCoordinates(p, popup?.Child ?? root).FirstOrDefault();
                            return first is not null && IsDescendantOf(first, e);
                        }
                        if (action == "panel-drag") {
                            if (grip is null || !Hit(grip) || !TryReadPoint(value, out var delta))
                                throw new InvalidOperationException("No reachable panel grip or missing drag distance");
                            // Like the resize probe, exercise the real Thumb handlers on a
                            // private desktop. This is not a physical pointer injection.
                            var owner = VisualTreeHelper.GetParent(grip);
                            void Drag(string name, object args) {
                                var method = owner.GetType().GetMethod(name, BindingFlags.Instance | BindingFlags.NonPublic)
                                    ?? throw new MissingMethodException(name);
                                method.Invoke(owner, new[] { grip, args });
                            }
                            Drag("Grip_DragDelta", new DragDeltaEventArgs(delta.X, delta.Y));
                            Drag("Grip_DragCompleted", new DragCompletedEventArgs(delta.X, delta.Y, false));
                            reply.SetResult(true);
                        } else {
                            reply.SetResult(new { root=Box(root), panel=Box(panel), field=Box(item), fieldHit=Hit(item),
                                grip=grip is null ? null : Box(grip), gripHit=Hit(grip) });
                        }
                    }
                    else if (action == "resize") {
                        var item = visible.First(e => Id(e) == target);
                        var bar = FindResizeBar(item);
                        var delta = value is null
                            ? throw new ArgumentException("resize requires a delta")
                            : double.Parse(value, System.Globalization.CultureInfo.InvariantCulture);
                        var drag = bar.GetType().GetMethod("Handle_DragDelta", BindingFlags.Instance | BindingFlags.NonPublic)
                            ?? throw new MissingMethodException(bar.GetType().FullName, "Handle_DragDelta");
                        if (item is not Microsoft.UI.Xaml.Controls.Primitives.Thumb grip)
                            throw new InvalidOperationException($"{target} is not the resize thumb");
                        // The production handler converts a negative vertical drag into
                        // a positive height delta. Invoke that exact Thumb handler when
                        // a private desktop declines physical pointer injection.
                        drag.Invoke(bar, new object?[] {
                            grip, new Microsoft.UI.Xaml.Controls.Primitives.DragDeltaEventArgs(0, -delta) });
                        // Private desktops do not consistently deliver synthetic pointer
                        // messages. This is an explicit test-hook fallback that invokes the
                        // same subscribed route as the Thumb DragDelta handler.
                        reply.SetResult(new { route = "test-hook-resize-event", delta });
                    }
                    else if (action == "check") {
                        var check = FindInteractive(visible, root, target!) as Microsoft.UI.Xaml.Controls.CheckBox
                            ?? throw new InvalidOperationException($"{target} is not a CheckBox.");
                        var peer = FrameworkElementAutomationPeer.CreatePeerForElement(check);
                        if (peer?.GetPattern(PatternInterface.Toggle) is not IToggleProvider toggle)
                            throw new InvalidOperationException("Missing native toggle pattern.");
                        if (value == "toggle") toggle.Toggle();
                        reply.SetResult(new { isChecked = check.IsChecked });
                    }
                    else if (action == "toggle") {
                        var item = visible.First(e => Id(e) == target);
                        var peer = FrameworkElementAutomationPeer.CreatePeerForElement(item);
                        if (peer?.GetPattern(PatternInterface.Toggle) is not IToggleProvider toggle)
                            throw new InvalidOperationException($"No toggle pattern for {target}");
                        toggle.Toggle();
                        reply.SetResult(new { activation = "peer-toggle", isOn = toggle.ToggleState == ToggleState.On });
                    }
                    else if (action == "toggle-state") {
                        var item = visible.First(e => Id(e) == target);
                        var peer = FrameworkElementAutomationPeer.CreatePeerForElement(item);
                        if (peer?.GetPattern(PatternInterface.Toggle) is not IToggleProvider toggle)
                            throw new InvalidOperationException($"No toggle pattern for {target}");
                        reply.SetResult(new { isOn = toggle.ToggleState == ToggleState.On });
                    }
                    else if (action == "toggle-track-colors") {
                        var toggle = visible.OfType<Microsoft.UI.Xaml.Controls.ToggleSwitch>()
                            .FirstOrDefault(element => Id(element) == target)
                            ?? throw new InvalidOperationException($"{target} is not a visible ToggleSwitch.");

                        static object? Paint(FrameworkElement element) => element switch {
                            Microsoft.UI.Xaml.Controls.Border border => border.Background,
                            Microsoft.UI.Xaml.Shapes.Shape shape => shape.Fill,
                            Microsoft.UI.Xaml.Controls.Panel panel => panel.Background,
                            Microsoft.UI.Xaml.Controls.Control control => control.Background,
                            _ => null
                        };
                        static string? Color(object? paint) => paint is SolidColorBrush brush
                            ? $"#{brush.Color.R:X2}{brush.Color.G:X2}{brush.Color.B:X2}"
                            : null;
                        object? Part(string name) {
                            var part = Enumerate(toggle).FirstOrDefault(element => element.Name == name
                                && element.ActualWidth > 0 && element.ActualHeight > 0);
                            if (part is null) return null;
                            var paint = Paint(part);
                            return new { name, type = part.GetType().Name, color = Color(paint),
                                paintType = paint?.GetType().Name };
                        }
                        reply.SetResult(new {
                            isOn = toggle.IsOn,
                            // Read the visible on-state track and thumb from the native template.
                            switchKnobBounds = Part("SwitchKnobBounds"),
                            switchKnobOn = Part("SwitchKnobOn")
                        });
                    }
                    else if (action == "entry-label") {
                        var button = FindInteractive(visible, root, target) as Button
                            ?? throw new InvalidOperationException($"{target} is not a visible button.");
                        var text = Enumerate(button).OfType<Microsoft.UI.Xaml.Controls.TextBlock>()
                            .FirstOrDefault(t => t.Text == button.Content?.ToString() && t.ActualWidth > 0);
                        var arrow = Enumerate(button).OfType<FontIcon>().FirstOrDefault(i => i.Glyph == "\uE72A");
                        var left = arrow?.TransformToVisual(button).TransformPoint(new Point(0, 0)).X ?? -1;
                        // Plain text content can be clipped by the presenter even when
                        // IsTextTrimmed is false. Compare against its unbounded width too.
                        bool fits = false;
                        if (text != null)
                        {
                            var natural = new Microsoft.UI.Xaml.Controls.TextBlock {
                                Text = text.Text, FontFamily = text.FontFamily, FontWeight = text.FontWeight,
                                FontSize = text.FontSize, CharacterSpacing = text.CharacterSpacing
                            };
                            natural.Measure(new Windows.Foundation.Size(double.PositiveInfinity, double.PositiveInfinity));
                            var room = button.ActualWidth - button.Padding.Left - button.Padding.Right;
                            fits = !text.IsTextTrimmed && natural.DesiredSize.Width <= Math.Min(text.ActualWidth, room) + 1;
                        }
                        var glyph = arrow is { ActualWidth: > 0, ActualHeight: > 0 }
                            && left >= 0 && left + arrow.ActualWidth <= button.ActualWidth + 1;
                        reply.SetResult(new {
                            text = text?.Text, trimmed = !fits,
                            arrowVisible = glyph || (fits && text?.Text.EndsWith("→", StringComparison.Ordinal) == true)
                        });
                    }
                    else if (action == "select-readout") {
                        // Exercise the native selection without replacing the user's clipboard.
                        var text = visible.OfType<Microsoft.UI.Xaml.Controls.TextBlock>()
                            .Single(element => Id(element) == target);
                        var enabled = text.IsTextSelectionEnabled;
                        if (enabled) text.SelectAll();
                        var selected = text.SelectedText;
                        if (enabled) text.Select(text.ContentStart, text.ContentStart);
                        reply.SetResult(new { enabled, selected, text = text.Text });
                    }
                    else if (action == "text-selection-colors") {
                        var textBox = visible.OfType<Microsoft.UI.Xaml.Controls.TextBox>()
                            .FirstOrDefault(element => Id(element) == target)
                            ?? throw new InvalidOperationException($"{target} is not a visible TextBox.");

                        static string? Color(Brush? paint) => paint is SolidColorBrush brush
                            ? $"#{brush.Color.R:X2}{brush.Color.G:X2}{brush.Color.B:X2}"
                            : null;
                        string? Resource(string key) => Application.Current.Resources.TryGetValue(key, out var value)
                            ? Color(value as Brush)
                            : null;

                        // The TextBox property is the applied template value.  Returning
                        // both it and its semantic sources detects the old regression where
                        // text selection stayed on the Windows violet after a palette change.
                        reply.SetResult(new {
                            selectionHighlight = Color(textBox.SelectionHighlightColor),
                            resources = new {
                                normal = Resource("TextControlSelectionHighlightColor"),
                                focused = Resource("TextControlSelectionHighlightColorFocused"),
                                text = Resource("TextControlSelectionHighlightColorText"),
                                textFocused = Resource("TextControlSelectionHighlightColorTextFocused"),
                                accent = Resource("AccentBrush")
                            }
                        });
                    }
                    else if (action == "rich-text-selection-colors") {
                        static string? Color(Brush? paint) => paint is SolidColorBrush brush
                            ? $"#{brush.Color.R:X2}{brush.Color.G:X2}{brush.Color.B:X2}"
                            : null;
                        var text = Enumerate(root).OfType<RichTextBlock>()
                            .Where(item => item.IsTextSelectionEnabled && item.ActualWidth > 0 && item.ActualHeight > 0)
                            .Select(item => new {
                                selectionHighlight = Color(item.SelectionHighlightColor),
                                width = item.ActualWidth,
                                height = item.ActualHeight
                            })
                            .ToArray();
                        if (text.Length == 0)
                            throw new InvalidOperationException("No realized selectable RichTextBlock was found.");
                        reply.SetResult(new { text });
                    }
                    else if (action == "select-rich-context") {
                        reply.SetResult(SelectRichContext(Enumerate(root).OfType<RichTextBlock>(),target,value));
                    }
                    else if (action is "select-rich-range" or "inspect-rich-range" or "collapse-rich-range") {
                        if (string.IsNullOrWhiteSpace(value)) throw new ArgumentException("Expected a nonblank excerpt");
                        var rich = Enumerate(root).OfType<RichTextBlock>()
                            .First(b => b.IsTextSelectionEnabled && b.ActualHeight > 0 && b.ActualWidth > 0
                                && b.Blocks.OfType<Paragraph>().Any(p => p.Inlines.OfType<Run>()
                                    .Any(r => r.Text.Contains(value, StringComparison.Ordinal))));
                        if (action == "collapse-rich-range")
                            rich.Select(rich.SelectionStart, rich.SelectionStart);
                        else if (action == "select-rich-range") {
                            if (target == "focus")
                                await Microsoft.UI.Xaml.Input.FocusManager.TryFocusAsync(rich, FocusState.Programmatic);
                            var run = rich.Blocks.OfType<Paragraph>().SelectMany(p => p.Inlines.OfType<Run>())
                                .First(r => r.Text.Contains(value, StringComparison.Ordinal));
                            var index = run.Text.IndexOf(value, StringComparison.Ordinal);
                            rich.Select(run.ContentStart.GetPositionAtOffset(index, LogicalDirection.Forward),
                                run.ContentStart.GetPositionAtOffset(index + value.Length, LogicalDirection.Backward));
                        }
                        var startRect = rich.SelectionStart.GetCharacterRect(LogicalDirection.Forward);
                        var endRect = rich.SelectionEnd.GetCharacterRect(LogicalDirection.Backward);
                        var toRoot = rich.TransformToVisual(root);
                        reply.SetResult(new { selected = rich.SelectedText,
                            startOffset = rich.SelectionStart.Offset, endOffset = rich.SelectionEnd.Offset,
                            top = toRoot.TransformPoint(new Point(startRect.X, startRect.Y)).Y,
                            bottom = toRoot.TransformPoint(new Point(endRect.X, endRect.Bottom)).Y });
                    }
                    else if (action == "text-selection") {
                        var box = FindInteractive(visible, root, target!) as Microsoft.UI.Xaml.Controls.TextBox
                            ?? throw new InvalidOperationException($"{target} is not a TextBox.");
                        reply.SetResult(new { start = box.SelectionStart, length = box.SelectionLength,
                            selected = box.SelectedText, focused = box.FocusState.ToString() });
                    }
                    else if (action == "text-scroll-state") {
                        var box = FindInteractive(visible, root, target!) as Microsoft.UI.Xaml.Controls.TextBox
                            ?? throw new InvalidOperationException($"{target} is not a TextBox.");
                        var viewport = Enumerate(box).OfType<ScrollViewer>().FirstOrDefault()
                            ?? throw new InvalidOperationException($"{target} has no ScrollViewer.");
                        var selected = box.GetRectFromCharacterIndex(box.SelectionStart, false);
                        // Character rects are in document space. A modal form can
                        // additionally clip the bottom of the TextBox itself.
                        var start = box.GetRectFromCharacterIndex(0, false);
                        var viewportTop = viewport.VerticalOffset;
                        var visibleHeight = viewport.ViewportHeight;
                        for (var node = VisualTreeHelper.GetParent(box); node != null; node = VisualTreeHelper.GetParent(node))
                            if (node is ScrollViewer outer)
                            {
                                var top = viewport.TransformToVisual(outer).TransformPoint(new Point()).Y;
                                visibleHeight = Math.Min(visibleHeight, outer.ViewportHeight - top);
                            }
                        reply.SetResult(new { offset = viewport.VerticalOffset, viewport = viewport.ViewportHeight,
                            extent = viewport.ExtentHeight, selected = box.SelectedText,
                            selectionTop = selected.Y - start.Y, selectionBottom = selected.Bottom - start.Y,
                            viewportTop, viewportBottom = viewportTop + visibleHeight });
                    }
                    else if (action == "select-range") {
                        var box = FindInteractive(visible, root, target!) as Microsoft.UI.Xaml.Controls.TextBox
                            ?? throw new InvalidOperationException($"{target} is not a TextBox.");
                        var start = box.Text.IndexOf(value!, StringComparison.Ordinal);
                        if (start < 0) throw new InvalidOperationException("Requested excerpt isn't present.");
                        box.Focus(FocusState.Keyboard);
                        box.Select(start, value!.Length);
                        reply.SetResult(new { selected = box.SelectedText });
                    }
                    else if (action == "dialog-primary-enabled") {
                        var dialog = InteractiveElements(visible, root).OfType<Microsoft.UI.Xaml.Controls.ContentDialog>().First();
                        reply.SetResult(new { enabled = dialog.IsPrimaryButtonEnabled });
                    }
                    else if (action == "select-text") {
                        var textBox = visible.OfType<Microsoft.UI.Xaml.Controls.TextBox>()
                            .FirstOrDefault(element => Id(element) == target)
                            ?? throw new InvalidOperationException($"{target} is not a visible TextBox.");
                        textBox.Focus(FocusState.Keyboard);
                        textBox.SelectAll();
                        reply.SetResult(new { length = textBox.Text.Length, selectedLength = textBox.SelectedText?.Length ?? 0 });
                    }
                    else if (action == "selector-active-indicator") {
                        var selector = visible.OfType<Microsoft.UI.Xaml.Controls.SelectorBar>()
                            .FirstOrDefault(element => Id(element) == target)
                            ?? throw new InvalidOperationException($"{target} is not a visible SelectorBar.");
                        // PART_SelectionVisual is the actually laid out selected-item
                        // indicator. Reading it avoids accepting a hidden template brush.
                        var indicator = Enumerate(selector).FirstOrDefault(element => element.Name == "PART_SelectionVisual"
                            && element.ActualWidth > 0 && element.ActualHeight > 0)
                            ?? throw new InvalidOperationException($"{target} has no visible selection indicator.");
                        var paint = indicator is Microsoft.UI.Xaml.Shapes.Shape shape ? shape.Fill
                            : indicator is Microsoft.UI.Xaml.Controls.Border border ? border.Background : null;
                        if (paint is not SolidColorBrush brush)
                            throw new InvalidOperationException($"{target} selection indicator has no SolidColorBrush.");
                        reply.SetResult(new { color = $"#{brush.Color.R:X2}{brush.Color.G:X2}{brush.Color.B:X2}",
                            width = indicator.ActualWidth, height = indicator.ActualHeight,
                            type = indicator.GetType().Name });
                    }
                    else if (action == "starter-pin-layout") {
                        var toggle = visible.OfType<Microsoft.UI.Xaml.Controls.ToggleSwitch>()
                            .FirstOrDefault(element => Id(element) == target)
                            ?? throw new InvalidOperationException($"{target} is not a visible ToggleSwitch.");
                        var isOn = toggle.IsOn;
                        var expectedText = (isOn ? toggle.OnContent : toggle.OffContent)?.ToString()
                            ?? throw new InvalidOperationException($"{target} has no visible state text.");
                        var statePresenterName = isOn ? "OnContentPresenter" : "OffContentPresenter";
                        var statePresenter = Enumerate(toggle)
                            .FirstOrDefault(element => element.Name == statePresenterName
                                && element.ActualWidth > 0 && element.ActualHeight > 0)
                            ?? throw new InvalidOperationException($"{target} has no visible {statePresenterName}.");
                        var stateText = Enumerate(statePresenter).OfType<Microsoft.UI.Xaml.Controls.TextBlock>()
                            .FirstOrDefault(text => text.ActualWidth > 0 && text.ActualHeight > 0
                                && string.Equals(text.Text, expectedText, StringComparison.Ordinal))
                            ?? throw new InvalidOperationException(
                                $"{target} has no visible text for {statePresenterName} ({expectedText}).");
                        // WinUI fades the two full-width track rectangles between ToggleStates.
                        // OuterBorder is the rendered off track, while SwitchKnobBounds is the
                        // rendered on track. Neither is the moving thumb.
                        var trackName = isOn ? "SwitchKnobBounds" : "OuterBorder";
                        var track = Enumerate(toggle)
                            .FirstOrDefault(element => element.Name == trackName
                                && element.ActualWidth > 0 && element.ActualHeight > 0)
                            ?? throw new InvalidOperationException($"{target} has no visible {trackName} track.");
                        var header = Enumerate(toggle)
                            .FirstOrDefault(element => element.Name == "HeaderContentPresenter"
                                && element.ActualWidth > 0 && element.ActualHeight > 0);
                        var up = visible.FirstOrDefault(element => Id(element) == "MoveStarterModuleUpButton")
                            ?? throw new InvalidOperationException("MoveStarterModuleUpButton is not visible.");
                        var down = visible.FirstOrDefault(element => Id(element) == "MoveStarterModuleDownButton")
                            ?? throw new InvalidOperationException("MoveStarterModuleDownButton is not visible.");
                        object Bounds(FrameworkElement element) {
                            var origin = element.TransformToVisual(root).TransformPoint(new Point(0, 0));
                            return new { x = origin.X, y = origin.Y, w = element.ActualWidth, h = element.ActualHeight };
                        }
                        reply.SetResult(new {
                            isOn,
                            stateText = stateText.Text,
                            state = Bounds(stateText),
                            statePresenter = Bounds(statePresenter),
                            toggle = Bounds(toggle),
                            trackName,
                            track = Bounds(track),
                            header = header is null ? null : Bounds(header),
                            orderingButtons = new { up = Bounds(up), down = Bounds(down) }
                        });
                    }
                    else if (action == "dialog-choice") {
                        var dialogs = VisualTreeHelper.GetOpenPopupsForXamlRoot(root.XamlRoot)
                            .Where(popup => popup.Child is not null).SelectMany(popup => Enumerate(popup.Child))
                            .Concat(visible).OfType<Microsoft.UI.Xaml.Controls.ContentDialog>();
                        // A choice of two passages is made in the dialog body. There
                        // is no default primary action, but Cancel must still work.
                        string LabelFor(Microsoft.UI.Xaml.Controls.ContentDialog d) => target switch {
                            "primary" => d.PrimaryButtonText,
                            "secondary" => d.SecondaryButtonText,
                            "cancel" => d.CloseButtonText,
                            _ => throw new ArgumentException(target)
                        };
                        var dialog = dialogs.FirstOrDefault(d => !string.IsNullOrEmpty(LabelFor(d)))
                            ?? throw new InvalidOperationException("Expected a dialog with the requested action.");
                        var label = LabelFor(dialog);
                        var button = Enumerate(dialog).OfType<Microsoft.UI.Xaml.Controls.Button>()
                            .First(b => b.Content?.ToString() == label);
                        var peer = FrameworkElementAutomationPeer.CreatePeerForElement(button);
                        if (peer?.GetPattern(PatternInterface.Invoke) is not IInvokeProvider invoke)
                            throw new InvalidOperationException($"No native dialog button for {label}");
                        dialog.Closed += (_, args) => reply.TrySetResult(new {
                            title = dialog.Title?.ToString(), label, result = args.Result.ToString()
                        });
                        invoke.Invoke();
                    }
                    else if (action == "close-flyout") {
                        var owner = FindInteractive(visible, root, target!) as Button;
                        var flyout = owner?.Flyout ?? owner?.ContextFlyout ?? throw new InvalidOperationException($"No flyout for {target}.");
                        flyout.Hide();
                        reply.SetResult(true);
                    }
                    else if (action == "context-menu-open") {
                        var owner = FindInteractive(visible, root, target!);
                        var menu = owner.ContextFlyout as MenuFlyout
                            ?? throw new InvalidOperationException($"{target} has no MenuFlyout ContextFlyout.");
                        menu.ShowAt(owner);
                        // 'info' and 'click' already search the actual popup tree. Callers
                        // wait for the menu item rather than relying on IsOpen during layout.
                        reply.SetResult(new { route = "native-context-flyout-show-at" });
                    }
                    else if (action == "inspect-rows") {
                        var rows = visible.OfType<Expander>().Select(x => {
                            var header = Enumerate(x).OfType<ToggleButton>().FirstOrDefault();
                            var ancestor = VisualTreeHelper.GetParent(x);
                            while (ancestor != null && ancestor is not Border) ancestor = VisualTreeHelper.GetParent(ancestor);
                            var group = ancestor as Border;
                            double? pos(FrameworkElement? item) => item?.TransformToVisual(root).TransformPoint(default).X;
                            return new { id=Id(x), header=header?.Name, expanded=x.IsExpanded, headerX=pos(header), headerWidth=header?.ActualWidth, headerLine=header?.BorderThickness.Left, headerRadius=header?.CornerRadius.TopLeft, headerColor=(header?.BorderBrush as SolidColorBrush)?.Color.ToString(), groupX=pos(group), groupWidth=group?.ActualWidth, groupLine=group?.BorderThickness.Left, groupColor=(group?.BorderBrush as SolidColorBrush)?.Color.ToString()};
                        }).ToArray();
                        reply.SetResult(rows);
                    }
                    else if (action == "sample-scroll") {
                        var sc = visible.OfType<ScrollViewer>().First(x=>x.Name=="SettingsContentScrollViewer");
                        var hero = visible.First(x=>Id(x)=="CurrentAppearancePreview");
                        var options = visible.First(x=>x.Name=="AppearanceOptionsPanel");
                        var feedback = visible.FirstOrDefault(x=>x.Name=="AppearanceFeedbackHost");
                        var offset = hero.RenderTransform as TranslateTransform;
                        var samples = new List<object>();
                        var clock = System.Diagnostics.Stopwatch.StartNew();
                        double y(FrameworkElement e) => Math.Round(e.TransformToVisual(root).TransformPoint(default).Y,3);
                        // Grid siblings share the same scroll transform. During animated
                        // scrolling a root-space transform can sample two different ticks.
                        // Read the arranged offsets and each child's own translation here.
                        static double? ParentTop(FrameworkElement child) {
                            if (child.Projection != null || child.Transform3D != null ||
                                child.Scale != System.Numerics.Vector3.One || child.Rotation != 0 ||
                                !child.TransformMatrix.IsIdentity) return null;
                            var y = (double)child.ActualOffset.Y + child.Translation.Y;
                            if (child.RenderTransform is not { } transform) return y;
                            var pivot = child.RenderTransformOrigin;
                            var origin = new Point(-pivot.X * child.ActualWidth, -pivot.Y * child.ActualHeight);
                            return y + transform.TransformPoint(origin).Y - origin.Y;
                        }
                        void Snap(string stage, double? next=null) {
                            if (samples.Count >= 600) return;
                            double? siblingY = hero.Parent is Grid { Name: "AppearanceWorkspace" } grid &&
                                ReferenceEquals(grid, options.Parent) ? ParentTop(hero) - ParentTop(options) : null;
                            samples.Add(new { ms=Math.Round(clock.Elapsed.TotalMilliseconds,2), stage, next,
                                scroll=sc.VerticalOffset, compensation=offset?.Y, leftY=y(hero), rightY=y(options),
                                relativeY=hero.TransformToVisual(options).TransformPoint(default).Y, siblingY });
                        }
                        void Changing(object? s, ScrollViewerViewChangingEventArgs ev)=>Snap("changing",ev.NextView.VerticalOffset);
                        void Changed(object? s, ScrollViewerViewChangedEventArgs ev)=>Snap(ev.IsIntermediate?"changed":"end");
                        void Rendering(object? s, object ev)=>Snap("render");
                        sc.ViewChanging += Changing;
                        sc.ViewChanged += Changed;
                        CompositionTarget.Rendering += Rendering;
                        try {
                            Snap("before");
                            var requested = target=="up" ? 0 : target=="short" ? Math.Min(60,sc.ScrollableHeight) : sc.ScrollableHeight;
                            sc.ChangeView(null, requested, null, value=="instant");
                            Snap("issued");
                            await Task.Delay(850);
                            Snap("after");
                            reply.SetResult(new { viewport=sc.ViewportHeight, height=hero.ActualHeight, feedback=feedback?.ActualHeight, max=sc.ScrollableHeight,requested, samples });
                        } finally {
                            sc.ViewChanging -= Changing;
                            sc.ViewChanged -= Changed;
                            CompositionTarget.Rendering -= Rendering;
                        }
                    }
                    else if (action == "settings-section-press") {
                        FrameworkElement? Named(string id) => EnumerateAll(root).FirstOrDefault(e => Id(e) == id);
                        var panel = EnumerateAll(root).FirstOrDefault(e => e.GetType().Name == "RuntimeSettingsPanel")
                            ?? throw new InvalidOperationException("Settings panel is unavailable.");
                        var selector = Named("SettingsSectionSelector") as Microsoft.UI.Xaml.Controls.SelectorBar
                            ?? throw new InvalidOperationException("Settings selector is unavailable.");
                        var item = selector.Items.OfType<Microsoft.UI.Xaml.Controls.SelectorBarItem>()
                            .FirstOrDefault(entry => Id(entry) == target);
                        var point = item is null ? new Windows.Foundation.Point(-40, -40) : item.TransformToVisual(selector)
                            .TransformPoint(new Windows.Foundation.Point(item.ActualWidth / 2, item.ActualHeight / 2));
                        void Call(string name, params object[] args) {
                            var method = panel.GetType().GetMethod(name, BindingFlags.Instance | BindingFlags.NonPublic)
                                ?? throw new MissingMethodException(panel.GetType().FullName, name);
                            method.Invoke(panel, args);
                        }
                        switch (value) {
                            case "begin":
                                if (item is null) throw new InvalidOperationException("No settings section item.");
                                Call("BeginSettingsSectionPress", item, point); break;
                            case "move": Call("MoveSettingsSectionPress", point); break;
                            case "slip": Call("MoveSettingsSectionPress", new Windows.Foundation.Point(point.X + 10, point.Y)); break;
                            case "release": Call("FinishSettingsSectionPress", point); break;
                            case "cancel": Call("CancelSettingsSectionPointer"); break;
                            case "read": break;
                            default: throw new InvalidOperationException("Unknown settings section gesture phase.");
                        }
                        var compact = Named("CompactSettingsPagePicker") as Microsoft.UI.Xaml.Controls.ComboBox;
                        var cue = EnumerateAll(selector.XamlRoot.Content).OfType<Border>().FirstOrDefault(b => b.Name == "SettingsSectionDropCue");
                        var reading = panel.GetType().GetField("_readingLayout", BindingFlags.Instance | BindingFlags.NonPublic)?.GetValue(panel);
                        reply.SetResult(new {
                            selected = (selector.SelectedItem as FrameworkElement)?.Name,
                            order = selector.Items.OfType<Microsoft.UI.Xaml.Controls.SelectorBarItem>().Select(entry => Id(entry)).ToArray(),
                            compactOrder = compact?.Items.OfType<Microsoft.UI.Xaml.Controls.ComboBoxItem>().Select(entry => entry.Tag).ToArray(),
                            cue = cue?.Visibility == Visibility.Visible,
                            persisted = reading?.GetType().GetProperty("SettingsSectionOrder")?.GetValue(reading),
                            mode = "test-hook-production-timed-gesture"
                        });
                    }
                    else if (action == "scroll-into-view") {
                        var item = visible.First(e => Id(e) == target);
                        item.StartBringIntoView(new BringIntoViewOptions {
                            AnimationDesired = false, VerticalAlignmentRatio = value == "center" ? .5 : 0 });
                        reply.SetResult(true);
                    }
                    else if (action == "artwork-state") {
                        var images = visible.OfType<Microsoft.UI.Xaml.Controls.Image>();
                        var backdrop = images.FirstOrDefault(image => Id(image) == "WorkspaceBackdrop");
                        var header = images.FirstOrDefault(image => Id(image) == "StudioArtwork")
                            ?? images.FirstOrDefault(image => Id(image) == "ChapterImage");
                        static string? Asset(Microsoft.UI.Xaml.Controls.Image? image)
                            => (image?.Source as Microsoft.UI.Xaml.Media.Imaging.BitmapImage)?.UriSource?.ToString();
                        reply.SetResult(new { backdrop = Asset(backdrop), opacity = backdrop?.Opacity ?? 0, header = Asset(header) });
                    }
                    else if (action == "transcript-type") {
                        var result = visible.Where(e => e.GetType().Name == "MarkdownPresenter").Select(p =>
                        {
                            var para = Enumerate(p).OfType<RichTextBlock>().SelectMany(t => t.Blocks.OfType<Paragraph>()).FirstOrDefault();
                            return new { role = p.GetType().GetProperty("Role")?.GetValue(p),
                                size = para?.FontSize, line = para?.LineHeight, family = para?.FontFamily.Source };
                        }).ToArray();
                        reply.SetResult(new { paragraphs = result });
                    }
                    else if (action == "header-baselines") {
                        double Baseline(Microsoft.UI.Xaml.Controls.TextBlock text) {
                            var origin = text.TransformToVisual(root).TransformPoint(new Point(0, 0));
                            return origin.Y + text.BaselineOffset;
                        }
                        string? Foreground(Microsoft.UI.Xaml.Controls.TextBlock text)
                            => text.Foreground is SolidColorBrush brush
                                ? $"#{brush.Color.R:X2}{brush.Color.G:X2}{brush.Color.B:X2}{brush.Color.A:X2}"
                                : null;
                        object Typography(Microsoft.UI.Xaml.Controls.TextBlock text) => new {
                            family = text.FontFamily.Source,
                            size = text.FontSize,
                            weight = text.FontWeight.Weight,
                            foreground = Foreground(text)
                        };
                        object Metrics(Microsoft.UI.Xaml.Controls.TextBlock text) {
                            var origin = text.TransformToVisual(root).TransformPoint(new Point(0, 0));
                            return new {
                                baseline = Baseline(text), x = origin.X, y = origin.Y,
                                w = text.ActualWidth, h = text.ActualHeight,
                                typography = Typography(text)
                            };
                        }
                        Microsoft.UI.Xaml.Controls.TextBlock Require(string id) => visible
                            .OfType<Microsoft.UI.Xaml.Controls.TextBlock>()
                            .FirstOrDefault(text => Id(text) == id)
                            ?? throw new InvalidOperationException($"{id} is not visible.");
                        // A named label can also be measured on a docked or settings page
                        // where the three sidebar labels are deliberately absent.
                        if (target.Length > 0) {
                            reply.SetResult(Metrics(Require(target)));
                            return;
                        }
                        // The new workspaces intentionally do not share the retired
                        // breadcrumb.  The common comparison role is the three rail
                        // labels; media pages additionally expose the same new-task
                        // action and their own session selector.
                        var picker = visible.OfType<Microsoft.UI.Xaml.Controls.ComboBox>()
                            .FirstOrDefault(combo => Id(combo) is "SessionPicker" or "VideoSessionPicker" or "HanhuaSessionPicker");
                        var selectedTitle = picker?.SelectedItem?.GetType().GetProperty("Title")?.GetValue(picker.SelectedItem)?.ToString();
                        var selection = picker is null ? null : Enumerate(picker).OfType<Microsoft.UI.Xaml.Controls.TextBlock>()
                            .Where(text => text.ActualHeight > 0 && !string.IsNullOrEmpty(text.Text))
                            .FirstOrDefault(text => string.Equals(text.Text, selectedTitle, StringComparison.Ordinal));
                        var action = visible.OfType<Microsoft.UI.Xaml.Controls.TextBlock>()
                            .FirstOrDefault(text => Id(text) == "NewChatRailLabel");
                        reply.SetResult(new {
                            rail = new {
                                chat = Metrics(Require("ChatRailLabel")),
                                video = Metrics(Require("VideoRailLabel")),
                                hanhua = Metrics(Require("HanhuaRailLabel")),
                                image = Metrics(Require("ImageDockLabel"))
                            },
                            action = action is null ? null : Metrics(action),
                            selector = selection is null ? null : Metrics(selection)
                        });
                    }
                    else if (action is "rects" or "interactive-rects") {
                        var bounds = new Dictionary<string, object>();
                        var candidates = new Dictionary<string, (FrameworkElement element, double visibleArea)>();
                        var elements = action == "interactive-rects" ? InteractiveElements(visible, root) : visible;
                        foreach (var e in elements) {
                            string name = Id(e);
                            if (name.Length == 0 || e.ActualWidth <= 0 || e.ActualHeight <= 0) continue;
                            var p = e.TransformToVisual(root).TransformPoint(new Point(0,0));
                            var visibleWidth = Math.Max(0, Math.Min(p.X + e.ActualWidth, root.ActualWidth) - Math.Max(p.X, 0));
                            var visibleHeight = Math.Max(0, Math.Min(p.Y + e.ActualHeight, root.ActualHeight) - Math.Max(p.Y, 0));
                            var visibleArea = visibleWidth * visibleHeight;
                            if (!candidates.TryGetValue(name, out var prior) || visibleArea > prior.visibleArea)
                                candidates[name] = (e, visibleArea);
                        }
                        foreach (var (name, candidate) in candidates) {
                            var e = candidate.element;
                            var p = e.TransformToVisual(root).TransformPoint(new Point(0,0));
                            // A centered, fixed-width TextBlock reports the text's
                            // measured width via ActualWidth, but p is the origin
                            // of its arranged box. Use matching layout coordinates.
                            var width = name == "ChapterTitle" && e is TextBlock { TextAlignment: TextAlignment.Center }
                                && double.IsFinite(e.Width) ? e.RenderSize.Width : e.ActualWidth;
                            bounds[name] = new { x = p.X, y = p.Y, w = width, h = e.ActualHeight };
                        }
                        // `window` is the real application window already used by this
                        // request.  Do not make an otherwise ordinary geometry request
                        // depend on a reflection-only AppWindowId property.
                        var titleBar = window?.AppWindow.TitleBar
                            ?? throw new InvalidOperationException("The probe could not read the app window title-bar metrics.");
                        string? Color(Windows.UI.Color? color) => color is { } value
                            ? $"#{value.R:X2}{value.G:X2}{value.B:X2}{value.A:X2}"
                            : null;
                        reply.SetResult(new { scale = root.XamlRoot.RasterizationScale, width = root.ActualWidth,
                            height = root.ActualHeight, titleBarRightInset = titleBar.RightInset,
                            titleBarColors = new {
                                background = Color(titleBar.BackgroundColor),
                                foreground = Color(titleBar.ForegroundColor),
                                inactiveBackground = Color(titleBar.InactiveBackgroundColor),
                                inactiveForeground = Color(titleBar.InactiveForegroundColor),
                                buttonBackground = Color(titleBar.ButtonBackgroundColor),
                                buttonForeground = Color(titleBar.ButtonForegroundColor),
                                buttonInactiveBackground = Color(titleBar.ButtonInactiveBackgroundColor),
                                buttonInactiveForeground = Color(titleBar.ButtonInactiveForegroundColor),
                            },
                            bounds });
                    }
                    else if (action == "text-layout") {
                        var editor = (TextBox)FindInteractive(visible, root, target!);
                        reply.SetResult(new { font=editor.FontSize, width=editor.ActualWidth, height=editor.ActualHeight });
                    }
                    else if (action == "number-layout") {
                        var box = (NumberBox)FindInteractive(visible, root, target!);
                        var input = Enumerate(box).OfType<TextBox>().First();
                        var viewport = Enumerate(input).OfType<ScrollViewer>().First();
                        var origin = viewport.TransformToVisual(root).TransformPoint(new Point());
                        reply.SetResult(new {
                            focused = ReferenceEquals(FocusManager.GetFocusedElement(root.XamlRoot), input),
                            text = input.Text, font = input.FontSize, width = box.ActualWidth,
                            x = origin.X, y = origin.Y, height = viewport.ActualHeight,
                            view = viewport.ViewportWidth, extent = viewport.ExtentWidth,
                            offset = viewport.HorizontalOffset,
                            buttons = Enumerate(box).OfType<ButtonBase>().Where(b => b.ActualWidth > 0)
                                .Select(b => new { id = b.Name, x = b.TransformToVisual(root).TransformPoint(new Point()).X,
                                    w = b.ActualWidth, tip = ToolTipService.GetToolTip(b) is not null }).ToArray()
                        });
                    }
                    else if (action == "theme-previews") {
                        reply.SetResult(visible.OfType<Button>()
                            .Where(button => Id(button).StartsWith("AppearancePreset", StringComparison.Ordinal))
                            .ToDictionary(Id, button => {
                                var artwork = Enumerate(button).OfType<Border>().First(b => b.Background is ImageBrush);
                                var point = button.TransformToVisual(root).TransformPoint(new Point());
                                return new { x = point.X, y = point.Y, w = button.ActualWidth, h = button.ActualHeight,
                                    fit = ((ImageBrush)artwork.Background).Stretch.ToString() };
                            }));
                    }
                    else if (action == "settings-layout") {
                        // The production surface deliberately has no test-only IDs for
                        // its decorative page heading.  Keep this lookup in the hook so
                        // every reported rectangle remains in the main XAML root's DIP
                        // coordinate space, alongside the normal `rects` response.
                        object? Rect(FrameworkElement? element)
                        {
                            if (element is null || element.ActualWidth <= 0 || element.ActualHeight <= 0) return null;
                            var point = element.TransformToVisual(root).TransformPoint(new Point(0, 0));
                            return new { x = point.X, y = point.Y, w = element.ActualWidth, h = element.ActualHeight };
                        }
                        FrameworkElement? Named(string id) => visible.FirstOrDefault(e => Id(e) == id);
                        var header = Named("SettingsHeaderStack");
                        var title = Named("SettingsPageTitle");
                        var selector = Named("SettingsSectionSelector") as Microsoft.UI.Xaml.Controls.SelectorBar;
                        var tabLabels = selector?.Items.OfType<Microsoft.UI.Xaml.Controls.SelectorBarItem>()
                            .ToDictionary(item => Id(item), item => item.Text) ?? [];
                        reply.SetResult(new {
                            scale = root.XamlRoot.RasterizationScale,
                            window = Rect(root),
                            workspace = Rect(Named("SettingsRoot")),
                            pageColumn = Rect(Named("SettingsPageColumn")),
                            header = Rect(header),
                            title = Rect(title),
                            tabs = Rect(selector),
                            contentViewport = Rect(Named("SettingsContentScrollViewer")),
                            content = Rect(Named("SettingsCardStack")),
                            verticalBar = Rect(Named("SettingsContentScrollViewer") is { } scroll
                                ? Enumerate(scroll).OfType<ScrollBar>().FirstOrDefault(bar =>
                                    bar.Orientation == Orientation.Vertical && bar.Name == "VerticalScrollBar") : null),
                            selectedTab = selector is null ? null : Id(selector.SelectedItem as FrameworkElement),
                            tabLabels
                        });
                    }
                    else if (action == "value") {
                        var item = FindInteractive(visible, root, target!);
                        var value = item switch
                        {
                            Microsoft.UI.Xaml.Controls.TextBox textBox => textBox.Text,
                            Microsoft.UI.Xaml.Controls.TextBlock textBlock => textBlock.Text,
                            Microsoft.UI.Xaml.Controls.NumberBox number => number.Value.ToString(System.Globalization.CultureInfo.InvariantCulture),
                            Microsoft.UI.Xaml.Controls.Slider slider => slider.Value.ToString(System.Globalization.CultureInfo.InvariantCulture),
                            _ => throw new InvalidOperationException($"No readable value for {target}")
                        };
                        reply.SetResult(new { value });
                    }
                    else if (action == "capture-message-copy") {
                        var copyButton = app.Assembly.GetType("QwenLocalChat_WinUI.MessageCopyButton")
                            ?? throw new InvalidOperationException("MessageCopyButton was not found.");
                        var writer = copyButton.GetProperty("WriteText", BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic)
                            ?? throw new MissingMemberException(copyButton.FullName, "WriteText");
                        if (!writer.CanWrite || writer.PropertyType != typeof(Action<string>))
                            throw new InvalidOperationException("MessageCopyButton.WriteText must be a writable Action<string>.");
                        CapturedCopyText = null;
                        CapturedCopyCount = 0;
                        writer.SetValue(null, (Action<string>)(text => {
                            CapturedCopyText = text;
                            CapturedCopyCount++;
                        }));
                        CopyCaptureInstalled = true;
                        reply.SetResult(true);
                    }
                    else if (action == "clear-captured-message-copy") {
                        RequireCopyCapture();
                        CapturedCopyText = null;
                        reply.SetResult(new { count = CapturedCopyCount });
                    }
                    else if (action == "captured-message-copy") {
                        reply.SetResult(new { text = CapturedCopyText, count = CapturedCopyCount });
                    }
                    else if (action == "copy-presentation") {
                        var button = FindInteractive(visible, root, target!) as Microsoft.UI.Xaml.Controls.Button
                            ?? throw new InvalidOperationException($"{target} is not a Button.");
                        bool IsFontGlyphText(FrameworkElement item)
                        {
                            for (DependencyObject? current = VisualTreeHelper.GetParent(item);
                                 current is not null && !ReferenceEquals(current, button);
                                 current = VisualTreeHelper.GetParent(current))
                            {
                                if (current is FontIcon) return true;
                            }
                            return false;
                        }
                        var labels = Enumerate(button).OfType<TextBlock>()
                            .Where(item => item.ActualWidth > 0 && item.ActualHeight > 0
                                && !string.IsNullOrWhiteSpace(item.Text) && !IsFontGlyphText(item))
                            .Select(item => {
                                var origin = item.TransformToVisual(button).TransformPoint(new Point());
                                var fullyVisible = origin.X >= 0 && origin.Y >= 0
                                    && origin.X + item.ActualWidth <= button.ActualWidth
                                    && origin.Y + item.ActualHeight <= button.ActualHeight;
                                return new { text = item.Text, width = item.ActualWidth, height = item.ActualHeight,
                                    fullyVisible };
                            }).ToArray();
                        reply.SetResult(new {
                            visibleText = labels.Select(label => label.text).ToArray(),
                            labels,
                            hasIcon = Enumerate(button).OfType<FontIcon>()
                                .Any(item => item.ActualWidth > 0 && item.ActualHeight > 0),
                        });
                    }
                    else if (action == "transcript-native-layout") {
                        var list = visible.OfType<ListView>().First(item => Id(item) == "TranscriptList");
                        var viewport = Enumerate(list).OfType<ScrollViewer>().First();
                        var bar = (ScrollBar)viewport.FindName("VerticalScrollBar");
                        bar ??= EnumerateAll(viewport).OfType<ScrollBar>()
                            .Where(item => item.Orientation == Orientation.Vertical)
                            .OrderByDescending(item => item.ActualHeight).First();
                        object Bounds(FrameworkElement e) {
                            var origin = e.TransformToVisual(root).TransformPoint(new Point());
                            return new { x = origin.X, y = origin.Y, w = e.ActualWidth, h = e.ActualHeight };
                        }
                        var rows = Enumerable.Range(0, list.Items.Count)
                            .Select(index => (index, row: list.ContainerFromIndex(index) as FrameworkElement))
                            .Where(pair => pair.row != null)
                            .Select(pair => {
                                var entry = pair.row!.DataContext;
                                return new {
                                    pair.index,
                                    bounds = Bounds(pair.row),
                                    label = entry?.GetType().GetProperty("Label")?.GetValue(entry)?.ToString(),
                                    canEdit = entry?.GetType().GetProperty("CanEdit")?.GetValue(entry) is bool canEdit && canEdit,
                                };
                            }).ToArray();
                        var promptItemIndexes = Enumerable.Range(0, list.Items.Count)
                            .Where(index => list.Items[index]?.GetType().GetProperty("CanEdit")?.GetValue(list.Items[index]) is true)
                            .ToArray();
                        var page = visible.First(e => e.GetType().Name == "MainPage");
                        object? Field(string key) => page.GetType().GetField(key, BindingFlags.Instance | BindingFlags.NonPublic)?.GetValue(page);
                        var bound = Field("_transcriptVerticalScrollbar") as FrameworkElement;
                        var grabbedThumb = Field("_transcriptVerticalScrollThumb") as FrameworkElement;
                        reply.SetResult(new {
                            offset = viewport.VerticalOffset, maximum = viewport.ScrollableHeight,
                            viewport = Bounds(viewport), bar = Bounds(bar), rows, promptItemIndexes,
                            dragState = new { correctBar = ReferenceEquals(bound, bar),
                                bound = bound is null ? null : Bounds(bound), thumb = grabbedThumb?.Name,
                                pointer = Field("_transcriptScrollbarPointerId"), progress = Field("_transcriptScrollbarProgress") },
                            parts = EnumerateAll(bar).Where(e => e is Thumb or RepeatButton && e.ActualHeight > 0 && e.ActualWidth > 0)
                                .Select(e => new { name = e.Name, bounds = Bounds(e) }).ToArray()
                        });
                    }
                    else if (action == "scroll-transcript-bottom") {
                        var transcript = visible.OfType<Microsoft.UI.Xaml.Controls.ListView>()
                            .First(item => Id(item) == "TranscriptList");
                        var viewport = Enumerate(transcript).OfType<Microsoft.UI.Xaml.Controls.ScrollViewer>()
                            .FirstOrDefault()
                            ?? throw new InvalidOperationException("TranscriptList has no ScrollViewer.");
                        // Realizing a tall final reply can change the extent after a jump.
                        // Re-read the measured bottom before reporting the resulting offset.
                        for (var attempt = 0; attempt < 5; attempt++)
                        {
                            viewport.ChangeView(null, viewport.ScrollableHeight, null, true);
                            await Task.Delay(150);
                            if (viewport.ScrollableHeight - viewport.VerticalOffset <= 0.5) break;
                        }
                        reply.SetResult(new { offset = viewport.VerticalOffset, maximum = viewport.ScrollableHeight });
                    }
                    else if (action == "scroll-transcript-top") {
                        var transcript = visible.OfType<Microsoft.UI.Xaml.Controls.ListView>()
                            .First(item => Id(item) == "TranscriptList");
                        var viewport = Enumerate(transcript).OfType<Microsoft.UI.Xaml.Controls.ScrollViewer>()
                            .FirstOrDefault()
                            ?? throw new InvalidOperationException("TranscriptList has no ScrollViewer.");
                        viewport.ChangeView(null, 0, null, true);
                        await Task.Delay(150);
                        reply.SetResult(new { offset = viewport.VerticalOffset });
                    }
                    else if (action is "scroll-transcript-offset" or "transcript-scroll-state") {
                        var transcript = visible.OfType<Microsoft.UI.Xaml.Controls.ListView>()
                            .First(item => Id(item) == "TranscriptList");
                        var viewport = Enumerate(transcript).OfType<Microsoft.UI.Xaml.Controls.ScrollViewer>()
                            .FirstOrDefault()
                            ?? throw new InvalidOperationException("TranscriptList has no ScrollViewer.");
                        if (action == "scroll-transcript-offset")
                        {
                            if (!double.TryParse(value, System.Globalization.NumberStyles.Float,
                                    System.Globalization.CultureInfo.InvariantCulture, out var offset))
                                throw new ArgumentException("scroll-transcript-offset requires a numeric offset");
                            viewport.ChangeView(null, Math.Clamp(offset, 0, viewport.ScrollableHeight), null, true);
                            await Task.Delay(150);
                        }
                        var latest = visible.OfType<Microsoft.UI.Xaml.Controls.Button>()
                            .FirstOrDefault(item => Id(item) == "GoToLatestTranscriptButton");
                        reply.SetResult(new {
                            offset = viewport.VerticalOffset,
                            maximum = viewport.ScrollableHeight,
                            returnToLatestAvailable = latest is { Visibility: Visibility.Visible, IsEnabled: true },
                        });
                    }
                    else if (action == "reading-wheel-state") {
                        var transcript = visible.OfType<ListView>().First(e => Id(e) == "TranscriptList");
                        var outer = Enumerate(transcript).OfType<ScrollViewer>().First();
                        var inner = Enumerate(outer).OfType<ScrollViewer>().First(s => s.Content is RichTextBlock ||
                            s.Content is Grid g && g.Children.OfType<Border>().Any(b => b.Child is RichTextBlock));
                        var position = inner.TransformToVisual(root).TransformPoint(new Point());
                        var origin = outer.TransformToVisual(root).TransformPoint(new Point());
                        var host = (FrameworkElement)VisualTreeHelper.GetParent(inner);
                        var bars = EnumerateAll(host).OfType<ScrollBar>().Where(b => b.Orientation == Orientation.Horizontal).ToArray();
                        if (target is "top-tip" or "bottom-tip") {
                            var top = target == "top-tip";
                            var bar = bars.Single(b => ReferenceEquals(VisualTreeHelper.GetParent(b), host) == top);
                            var tip = ToolTipService.GetToolTip(bar) as ToolTip ?? throw new InvalidOperationException("Missing wheel hint");
                            // Only the native bottom bar relies on pointer entry to expose its thumb.
                            // Model its mouse state without moving the workstation's physical pointer.
                            var original = bar.IndicatorMode;
                            try {
                                if (!top) bar.IndicatorMode = ScrollingIndicatorMode.MouseIndicator;
                                bar.UpdateLayout();
                                var center = bar.TransformToVisual(root).TransformPoint(new Point(bar.ActualWidth / 2, bar.ActualHeight / 2));
                                var hit = VisualTreeHelper.FindElementsInHostCoordinates(center, root).Contains(bar);
                                tip.IsOpen = true;
                                await Task.Delay(220);
                                var popup = VisualTreeHelper.GetOpenPopupsForXamlRoot(root.XamlRoot)
                                    .FirstOrDefault(p => p.Child != null && EnumerateAll(p.Child).Contains(tip));
                                reply.SetResult(new { hit, original = original.ToString(), open = tip.IsOpen,
                                    width = tip.ActualWidth, height = tip.ActualHeight, popup = popup == null ? null : DescribeOpenPopup(popup) });
                            } finally {
                                tip.IsOpen = false;
                                if (!top) bar.IndicatorMode = original;
                            }
                            return;
                        }
                        if (target == "top-bar")
                            bars.Single(b => ReferenceEquals(VisualTreeHelper.GetParent(b), host)).Value =
                                double.Parse(value!, System.Globalization.CultureInfo.InvariantCulture);
                        if (target == "observe")
                        {
                            inner.AddHandler(UIElement.PointerWheelChangedEvent, new PointerEventHandler((_, e) =>
                            {
                                InnerWheels++;
                                LastShift = e.KeyModifiers.HasFlag(Windows.System.VirtualKeyModifiers.Shift);
                            }), true);
                        }
                        var blocks = EnumerateAll(inner).OfType<RichTextBlock>().ToArray();
                        reply.SetResult(new {
                            top = outer.VerticalOffset, left = inner.HorizontalOffset, maxLeft = inner.ScrollableWidth,
                            maxTop = outer.ScrollableHeight, x = position.X, y = position.Y, w = inner.ActualWidth,
                            h = inner.ActualHeight, oy = origin.Y, oh = outer.ActualHeight, innerWheels = InnerWheels,
                            shift = LastShift, help = AutomationProperties.GetHelpText(inner),
                            bodyTip = ToolTipService.GetToolTip(inner)?.ToString(),
                            selectable = blocks.Length > 0 && blocks.All(b => b.IsTextSelectionEnabled),
                            bars = bars.Select(b => {
                                var pt = b.TransformToVisual(root).TransformPoint(new Point());
                                return new { x = pt.X, y = pt.Y, w = b.ActualWidth, h = b.ActualHeight,
                                    visible = b.Visibility == Visibility.Visible, value = b.Value,
                                    top = ReferenceEquals(VisualTreeHelper.GetParent(b), host),
                                    tip = ToolTipService.GetToolTip(b) is ToolTip tt ? tt.Content?.ToString() :
                                        ToolTipService.GetToolTip(b)?.ToString() };
                            }).ToArray()
                        });
                    }
                    else if (action == "reading-shift") {
                        // Limit synthetic modifier state to this isolated test UI thread's input queue.
                        if (Environment.GetEnvironmentVariable("QWEN_LOCAL_CHAT_ROOT") != Path.Combine(dir, "local-chat"))
                            throw new InvalidOperationException("Reading shortcuts require a private workspace.");
                        if (target == "down") {
                            var keys = new byte[256];
                            if (SavedKeys != null || !GetKeyboardState(keys)) throw new InvalidOperationException();
                            SavedKeys = (byte[])keys.Clone();
                            keys[0x10] = keys[0xa0] = 128;
                            if (!SetKeyboardState(keys)) throw new InvalidOperationException();
                        } else if (SavedKeys != null) {
                            if (!SetKeyboardState(SavedKeys)) throw new InvalidOperationException();
                            SavedKeys = null;
                        }
                        reply.SetResult(new { shifted = SavedKeys != null });
                    }
                    else if (action == "text-bounds") {
                        FrameworkElement? text = Enumerate(root).OfType<Microsoft.UI.Xaml.Controls.TextBlock>()
                            .FirstOrDefault(item => item.Text == value) as FrameworkElement;
                        RichTextBlock? richText = null;
                        Run? matchingRun = null;
                        if (text is null)
                        {
                            foreach (var candidate in Enumerate(root).OfType<Microsoft.UI.Xaml.Controls.RichTextBlock>())
                            {
                                matchingRun = candidate.Blocks.OfType<Paragraph>()
                                    .SelectMany(paragraph => EnumerateRuns(paragraph.Inlines))
                                    .FirstOrDefault(run => string.Equals(run.Text, value, StringComparison.Ordinal));
                                if (matchingRun is null) continue;
                                richText = candidate;
                                text = candidate;
                                break;
                            }
                        }
                        if (text is null || text.ActualWidth <= 0 || text.ActualHeight <= 0)
                        {
                            reply.SetResult(new { found = false });
                        }
                        else
                        {
                            var point = text.TransformToVisual(root).TransformPoint(new Point(0, 0));
                            var width = text.ActualWidth;
                            var height = text.ActualHeight;
                            if (richText is not null && matchingRun is not null)
                            {
                                // AppendInlines makes each source line its own Run. Query
                                // that run's TextPointer rather than approximating a line
                                // from the bounds of the entire long RichTextBlock.
                                var character = matchingRun.ContentStart.GetCharacterRect(LogicalDirection.Forward);
                                if (character.IsEmpty)
                                {
                                    reply.SetResult(new { found = false, source = "RichTextRun" });
                                    return;
                                }
                                point.X += character.X;
                                point.Y += character.Y;
                                width = character.Width;
                                height = character.Height;
                            }
                            var found = point.X + width > 0 && point.X < root.ActualWidth
                                && point.Y + height > 0 && point.Y < root.ActualHeight;
                            reply.SetResult(new { found, x = point.X, y = point.Y, w = width, h = height,
                                source = richText is null ? "TextBlock" : "RichTextRun" });
                        }
                    }
                    else if (action == "model-power") {
                        // Inspect the actual model picker and its native tooltip on the private desktop.
                        if (target != "ComposerModelButton")
                            throw new ArgumentException("model-power requires the visible model picker.");
                        if (value is not ("read" or "open" or "close"))
                            throw new ArgumentException("model-power requires value 'read', 'open', or 'close'.");
                        var button = FindInteractive(visible, root, target) as Button
                            ?? throw new InvalidOperationException($"{target} is not a Button.");
                        var attached = ToolTipService.GetToolTip(button);
                        var tooltip = attached as ToolTip;
                        if (value != "read" && tooltip is null)
                            throw new InvalidOperationException($"{target} has no native ToolTip object to {value}.");
                        if (value == "open") {
                            tooltip!.IsOpen = true;
                            await Task.Delay(65);
                        } else if (value == "close") {
                            tooltip!.IsOpen = false;
                            await Task.Delay(35);
                        }
                        var popup = tooltip is null ? null : VisualTreeHelper.GetOpenPopupsForXamlRoot(root.XamlRoot)
                            .FirstOrDefault(candidate => candidate.Child is not null
                                && EnumerateAll(candidate.Child).Contains(tooltip));
                        reply.SetResult(new {
                            open = tooltip?.IsOpen ?? false,
                            text = TooltipText(attached),
                            hostHint = button.Parent is Grid host ? TooltipText(ToolTipService.GetToolTip(host)) : null,
                            itemStatus = AutomationProperties.GetItemStatus(button),
                            enabled = button.IsEnabled,
                            glyphs = Enumerate(button).OfType<FontIcon>().Select(icon => icon.Glyph).ToArray(),
                            progress = Enumerate(button).OfType<ProgressRing>().Any(ring => ring.IsActive),
                            // The profile name is visible, the lifecycle caption belongs to the tooltip.
                            visibleText = Enumerate(button).OfType<TextBlock>()
                                .Where(block => block.ActualWidth > 0 && block.ActualHeight > 0)
                                .Select(block => block.Text).Where(text => !string.IsNullOrWhiteSpace(text))
                                .Distinct().ToArray(),
                            accessibleName = AutomationProperties.GetName(button),
                            help = AutomationProperties.GetHelpText(button),
                            popupText = popup is { IsOpen: true } ? PopupText(popup) : Array.Empty<string>()
                        });
                    }
                    else if (action == "info") {
                        var item = FindInteractive(visible, root, target!);
                        var accessibleName = AutomationProperties.GetName(item);
                        string? Tooltip(FrameworkElement element) => ToolTipService.GetToolTip(element) switch
                        {
                            null => null,
                            string text => text,
                            ToolTip { Content: string text } => text,
                            object tooltip => tooltip.ToString()
                        };
                        object details = item switch
                        {
                            Microsoft.UI.Xaml.Controls.TextBox textBox => new {
                                control = "TextBox", readOnly = textBox.IsReadOnly,
                                acceptsReturn = textBox.AcceptsReturn, enabled = textBox.IsEnabled,
                                accessibleName
                            },
                            Microsoft.UI.Xaml.Controls.Button button => new {
                                control = "Button", enabled = button.IsEnabled, accessibleName,
                                canDrag = button.CanDrag, allowDrop = button.AllowDrop,
                                itemStatus = AutomationProperties.GetItemStatus(button),
                                // MessageCopyButton is icon-only, so its native tooltip
                                // is its feedback. Preserve Content for ordinary buttons.
                                label = button.GetType().Name == "MessageCopyButton"
                                    ? Tooltip(button) ?? button.Content?.ToString()
                                    : button.Content?.ToString(),
                                isTabStop = button.IsTabStop, tooltip = Tooltip(button),
                                textArgument = button.GetType().GetProperty("CopyText", BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic)
                                    ?.GetValue(button) as string ?? button.Tag as string
                            },
                            ListViewItem mode => new {
                                control = "ListViewItem", enabled = mode.IsEnabled, accessibleName,
                                tooltip = Tooltip(mode)
                            },
                            ListView list => new {
                                control = "ListView", enabled = list.IsEnabled, accessibleName,
                                canDrag = list.CanDragItems, canReorder = list.CanReorderItems,
                                allowDrop = list.AllowDrop, count = list.Items.Count
                            },
                            Microsoft.UI.Xaml.Controls.ComboBox combo => new {
                                control = "ComboBox", enabled = combo.IsEnabled, expanded = combo.IsDropDownOpen, accessibleName
                            },
                            Microsoft.UI.Xaml.Controls.Expander expander => new {
                                control = "Expander", enabled = expander.IsEnabled, expanded = expander.IsExpanded, accessibleName
                            },
                            Microsoft.UI.Xaml.Controls.MenuFlyoutItem menuItem => new {
                                control = "MenuFlyoutItem", enabled = menuItem.IsEnabled, accessibleName, label = menuItem.Text
                            },
                            Microsoft.UI.Xaml.Controls.TextBlock textBlock => new {
                                control = "TextBlock",
                                visible = textBlock.ActualWidth > 0 && textBlock.ActualHeight > 0,
                                text = textBlock.Text, accessibleName, tooltip = Tooltip(textBlock)
                            },
                            Microsoft.UI.Xaml.Controls.Control control => new {
                                control = control.GetType().Name, enabled = control.IsEnabled, accessibleName
                            },
                            _ => new { control = item.GetType().Name, accessibleName }
                        };
                        // Prompt markers use UIElement.Scale for their ink while keeping
                        // the Button hit target fixed. Expose only this small rendering
                        // fact to the navigation probe so screenshots remain the visual
                        // evidence.
                        if (item is Microsoft.UI.Xaml.Controls.Button { Content: Border mark } markerButton
                            && Id(markerButton).StartsWith("TranscriptQuestionJump_", StringComparison.Ordinal))
                        {
                            reply.SetResult(new {
                                control = "Button",
                                enabled = markerButton.IsEnabled,
                                accessibleName,
                                label = markerButton.Content?.ToString(),
                                isTabStop = markerButton.IsTabStop,
                                tooltip = Tooltip(markerButton),
                                textArgument = markerButton.Tag as string,
                                itemStatus = AutomationProperties.GetItemStatus(markerButton),
                                navigatorMark = new {
                                    width = mark.Width,
                                    scaleX = mark.Scale.X,
                                    renderedWidth = mark.Width * mark.Scale.X,
                                },
                            });
                        }
                        else reply.SetResult(details);
                    }
                    else if (action == "focus") {
                        var item = FindInteractive(visible, root, target!);
                        var focused = item.Focus(FocusState.Keyboard);
                        await Task.Delay(20);
                        var current = Microsoft.UI.Xaml.Input.FocusManager.GetFocusedElement(root.XamlRoot) as FrameworkElement;
                        reply.SetResult(new {
                            focused,
                            id = current is null ? null : Id(current),
                            accessibleName = current is null ? null : AutomationProperties.GetName(current)
                        });
                    }
                    else if (action == "move-focus") {
                        var direction = string.Equals(value, "previous", StringComparison.OrdinalIgnoreCase)
                            ? Microsoft.UI.Xaml.Input.FocusNavigationDirection.Previous
                            : Microsoft.UI.Xaml.Input.FocusNavigationDirection.Next;
                        var options = new Microsoft.UI.Xaml.Input.FindNextElementOptions { SearchRoot = root };
                        var moved = Microsoft.UI.Xaml.Input.FocusManager.TryMoveFocus(direction, options);
                        await Task.Delay(20);
                        var current = Microsoft.UI.Xaml.Input.FocusManager.GetFocusedElement(root.XamlRoot) as FrameworkElement;
                        reply.SetResult(new { moved, direction = direction.ToString(),
                            id = current is null ? null : Id(current),
                            accessibleName = current is null ? null : AutomationProperties.GetName(current) });
                    }
                    else if (action == "video-end") {
                        var box = (Microsoft.UI.Xaml.Controls.TextBox)FindInteractive(visible, root, target!);
                        box.Focus(FocusState.Keyboard);
                        box.Select(box.Text.Length, 0);
                        reply.SetResult(new { box.Text, box.SelectionStart });
                    }
                    else if (action == "video-pick-reference-images") {
                        // Supply only the picker result. Exercise the actual append, rebuild and save.
                        var panel = visible.Single(e => e.GetType().Name == "VideoGenerationPanel");
                        const BindingFlags flags = BindingFlags.Instance | BindingFlags.NonPublic;
                        var paths = (List<string>)panel.GetType().GetField("_referenceImagePaths", flags)!.GetValue(panel)!;
                        var picked = JsonSerializer.Deserialize<string[]>(value!)!;
                        Func<Task<IReadOnlyList<string>>> pick = () => Task.FromResult<IReadOnlyList<string>>(picked);
                        await (Task)panel.GetType().GetMethod("AppendPickedReferences", flags)!
                            .Invoke(panel, [paths, int.Parse(target), pick])!;
                        reply.SetResult(paths.ToArray());
                    }
                    else if (action == "video-pick-frame") {
                        // Substitute only the native chooser. A missing path holds it across
                        // normal UI requests, an explicit null cancels, a string completes now.
                        if (PendingFramePick != null) throw new InvalidOperationException("Frame picker still pending.");
                        var panel = visible.Single(e => e.GetType().Name == "VideoGenerationPanel");
                        var button = (Button)FindInteractive(visible, root, target);
                        if (!button.IsEnabled) throw new InvalidOperationException(target);
                        var first = target switch {
                            "PickFirstFrameButton" => true, "PickLastFrameButton" => false,
                            _ => throw new ArgumentException(target)
                        };
                        var options = JsonSerializer.Deserialize<Dictionary<string, string?>>(value!)!;
                        var choice = new TaskCompletionSource<string?>(TaskCreationOptions.RunContinuationsAsynchronously);
                        if (options.TryGetValue("path", out var path)) choice.SetResult(path);
                        Func<Task<string?>> pick = () => choice.Task;
                        if (options.TryGetValue("text", out var text))
                            ((TextBox)FindInteractive(visible, root, "VideoPromptInput")).Text = text!;
                        var apply = (Task)panel.GetType().GetMethod("PickFrameAsync", BindingFlags.Instance | BindingFlags.NonPublic)!
                            .Invoke(panel, [first, pick])!;
                        if (choice.Task.IsCompleted) await apply;
                        else PendingFramePick = (choice, apply);
                        reply.SetResult(true);
                    }
                    else if (action == "video-return-frame") {
                        var pending = PendingFramePick ?? throw new InvalidOperationException("No pending frame picker.");
                        PendingFramePick = null;
                        if (target == "error") pending.Choice.SetException(new IOException("frame-picker-failure"));
                        else pending.Choice.SetResult(value);
                        await pending.Apply;
                        reply.SetResult(true);
                    }
                    else if (action == "video-type-and-clear") {
                        // One dispatch, with no round trip for the preview timer to run between actions.
                        var box = (TextBox)FindInteractive(visible, root, "VideoPromptInput");
                        var button = FindInteractive(visible, root, target);
                        box.Text = value!;
                        ActivateInteractive(button, root, target);
                        reply.SetResult(true);
                    }
                    else if (action == "video-suggestions") {
                        var list = visible.OfType<Microsoft.UI.Xaml.Controls.ListView>().FirstOrDefault(e => Id(e) == target);
                        reply.SetResult(new { found = list != null, labels = list?.Items.Cast<object>()
                            .Select(v => v.GetType().GetProperty("Display")?.GetValue(v)?.ToString()).ToArray() });
                    }
                    else if (action == "video-watch-phases") {
                        // Observe the real status control without requiring the private UI thread to
                        // exchange request files while the GPU and CPU are rendering.
                        var label = visible.OfType<TextBlock>().Single(e => Id(e) == "VideoJobStatus");
                        var phases = new HashSet<string>();
                        var filename = Path.Combine(dir, "video-phases.jsonl");
                        var token = label.RegisterPropertyChangedCallback(TextBlock.TextProperty, (_, _) => {
                            var text = label.Text ?? "";
                            string prefix = text.Split("  ", 2, StringSplitOptions.None)[0];
                            if (prefix is not ("等待执行" or "正在生成" or "生成完成" or "Pending" or "Generating" or "Generation complete")
                                || !phases.Add(prefix)) return;
                            try {
                                File.AppendAllText(filename, JsonSerializer.Serialize(new { at = DateTimeOffset.UtcNow, status = text }) + Environment.NewLine);
                            } catch (IOException) { /* Diagnostics cannot affect a render. */ }
                        });
                        reply.SetResult(new { observing = true });
                    }
                    else if (action == "video-graph-preview") {
                        var view = visible.OfType<Microsoft.UI.Xaml.Controls.WebView2>().Single();
                        var result = await view.CoreWebView2.ExecuteScriptAsync("""
                            (() => {
                                const graph = window.app.rootGraph;
                                const node = graph._nodes.find(n => n.type === "MiniMaxH3ImageToVideo" || n.type === "MiniMaxH3ReferenceToVideo");
                                const sampler = graph._nodes.find(n => n.type === "KSampler");
                                return {width: node.widgets.find(w => w.name === "width").value,
                                    height: node.widgets.find(w => w.name === "height").value,
                                    steps: sampler.widgets.find(w => w.name === "steps").value,
                                    seed: sampler.widgets.find(w => w.name === "seed").value,
                                    nodeCount: graph._nodes.length, linkCount: graph.serialize().links.length,
                                    scale: window.app.canvas.ds.scale,
                                    labelsVisible: !window.app.canvas.low_quality,
                                    dialogs: [...document.querySelectorAll('[role=dialog]')].filter(x=>x.clientWidth>0).length};
                            })()
                            """);
                        using var file = File.Create(Path.Combine(dir, "workflow-canvas.png"));
                        using var stream = file.AsRandomAccessStream();
                        await view.CoreWebView2.CapturePreviewAsync(Microsoft.Web.WebView2.Core.CoreWebView2CapturePreviewImageFormat.Png, stream);
                        await stream.FlushAsync();
                        reply.SetResult(JsonSerializer.Deserialize<JsonElement>(result));
                    }
                    else if (action == "video-graph-shift") {
                        // Change a real ComfyUI widget in the private test window. No caller-supplied JavaScript.
                        var view = visible.OfType<Microsoft.UI.Xaml.Controls.WebView2>().Single();
                        var result = await view.CoreWebView2.ExecuteScriptAsync("""
                            (() => {
                                const graph = window.app.rootGraph;
                                const node = graph._nodes.find(n => n.type === "MiniMaxH3SigmaShift");
                                const w = node.widgets.find(w => w.name === "shift_video");
                                const before = w.value;
                                w.value = 7.25;
                                w.callback?.(w.value);
                                graph.change();
                                return {before, after: w.value, count: graph._nodes.length, types: graph._nodes.map(n => n.type)};
                            })()
                            """);
                        reply.SetResult(System.Text.Json.JsonSerializer.Deserialize<JsonElement>(result));
                    }
                    else if (action == "hold-video-submission") {
                        var panel = visible.First(e => e.GetType().Name == "VideoGenerationPanel");
                        var fields = BindingFlags.Instance | BindingFlags.NonPublic;
                        // Stop before service preparation. Only the isolated test process uses this hook.
                        var prepare = panel.GetType().GetField("_prepareForVideoAsync",fields)!;
                        var running = panel.GetType().GetField("_runningRequest",fields)!;
                        var file = Path.Combine(dir,"video-request-observed.json");
                        if (running.GetValue(panel) != null) throw new InvalidOperationException("A video job is already running");
                        if (File.Exists(file)) throw new InvalidOperationException("Already captured");
                        Func<CancellationToken,Task> hold = token => {
                            var request = running.GetValue(panel) ?? throw new InvalidOperationException("Missing job");
                            var options = new JsonSerializerOptions(JsonSerializerDefaults.Web) {
                                MaxDepth = 128, IgnoreReadOnlyProperties = true
                            };
                            File.WriteAllText(file+".new",JsonSerializer.Serialize(request,request.GetType(),options));
                            File.Move(file+".new",file);
                            return Task.Delay(Timeout.Infinite,token);
                        };
                        prepare.SetValue(panel,hold);
                        reply.SetResult(new { armed = ReferenceEquals(hold, prepare.GetValue(panel)),idle=running.GetValue(panel)==null });
                    }
                    else if (action == "video-draft-actions") {
                        var panel = visible.First(e => e.GetType().Name == "VideoGenerationPanel");
                        var fields = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;
                        var result = new Dictionary<string,object>();
                        foreach (var id in new[]{"ResumeVideoButton","VideoEditDraft","EditDraftLabel","NextDraftTitle","NextDraftText","StartVideoButton","VideoJobStatus","VideoShotSummary","ExpandedEditorActionButton"}) {
                            if (panel.GetType().GetField(id, fields)?.GetValue(panel) is not FrameworkElement x) continue;
                            var t = x as TextBlock; var b = x as Button;
                            result[id] = new { label=t?.Text ?? (b?.Content as string),name=AutomationProperties.GetName(x),
                                tip=ToolTipService.GetToolTip(x) as string,width=x.ActualWidth,height=x.ActualHeight,
                                enabled=b?.IsEnabled,shown=visible.Contains(x),trimmed=t?.IsTextTrimmed,
                                childTrimmed=Enumerate(x).OfType<TextBlock>().Any(z=>z.IsTextTrimmed) };
                        }
                        reply.SetResult(result);
                    }
                    else if (action == "video-plan") {
                        var panel = visible.First(e => e.GetType().Name == "VideoGenerationPanel");
                        object? CallVideo(string method) => panel.GetType()
                            .GetMethod(method, BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public)!.Invoke(panel, null);
                        var choices = (System.Collections.IEnumerable)CallVideo("CurrentTemplateMedia")!;
                        string? TextOf(string id) => visible.OfType<Microsoft.UI.Xaml.Controls.TextBlock>()
                            .FirstOrDefault(e => Id(e) == id)?.Text;
                        reply.SetResult(new {
                            assembled = CallVideo("CurrentAssembledPrompt"),
                            choices = choices.Cast<object>().Select(item => item.GetType().GetProperty("Display")?.GetValue(item)?.ToString()).ToArray(),
                            preview = TextOf("VideoShotSummary"), expanded = TextOf("ExpandedShotSummary"),
                            editLabel = TextOf("VideoShotLabel"), files = TextOf("ExpandedShotFiles"),
                            primary = visible.OfType<Microsoft.UI.Xaml.Controls.Button>().FirstOrDefault(e => Id(e) == "StartVideoButton")?.Content?.ToString(),
                            expandedAction = visible.OfType<Microsoft.UI.Xaml.Controls.Button>().FirstOrDefault(e => Id(e) == "ExpandedEditorActionButton")?.Content?.ToString(),
                            actual = TextOf("ExpandedShotActual"), warning = TextOf("ExpandedShotWarning"),
                        });
                    }
                    else if (action == "fixture-chat-api-key") {
            // Only an isolated API probe can select either fixed input. Never inspect the password.
            if (target is not ("ChatApiKey" or "WorkspaceApiKey") || Environment.GetEnvironmentVariable("QWEN_LOCAL_CHAT_ROOT") != Path.Combine(dir, "local-chat"))
                            throw new InvalidOperationException("Expected the private chat API fixture.");
                        var box = InteractiveElements(visible, root).OfType<PasswordBox>().Single(e =>
                AutomationProperties.GetAutomationId(e) == target && e.IsLoaded && e.IsEnabled
                            && e.ActualWidth > 0 && e.ActualHeight > 0);
                        box.Password = value switch {
                            "A" => "fixture-only-chat-alpha-6107",
                            "B" => "fixture-only-chat-bravo-9207",
                            _ => throw new ArgumentException("Unknown chat API fixture.")
                        };
                        reply.SetResult(true);
                    }
                    else if (action == "set") {
                        var item = FindInteractive(visible, root, target!);
                        switch (item)
                        {
                            case Microsoft.UI.Xaml.Controls.TextBox box: box.Text = value ?? ""; break;
                            case Microsoft.UI.Xaml.Controls.NumberBox number:
                                number.Value = double.Parse(value!, System.Globalization.CultureInfo.InvariantCulture); break;
                            case Microsoft.UI.Xaml.Controls.Slider slider:
                                slider.Value = double.Parse(value!, System.Globalization.CultureInfo.InvariantCulture); break;
                            case ColorPicker color when value is { Length: 7 } && value[0] == '#':
                                var rgb = Convert.ToUInt32(value[1..], 16);
                                color.Color = Windows.UI.Color.FromArgb(255, (byte)(rgb >> 16), (byte)(rgb >> 8), (byte)rgb);
                                break;
                            default: throw new InvalidOperationException($"{target} does not accept a value.");
                        }
                        reply.SetResult(true);
                    }
                    else if (action == "select") {
                        var selector = InteractiveElements(visible, root).OfType<Microsoft.UI.Xaml.Controls.Primitives.Selector>()
                            .First(e => Id(e) == target);
                        var selected = selector.Items.Cast<object>().FirstOrDefault(candidate =>
                            string.Equals(SelectionKey(candidate), value, StringComparison.Ordinal));
                        if (selected is null) throw new InvalidOperationException($"No item {value} in {target}");
                        selector.SelectedItem = selected;
                        reply.SetResult(true);
                    }
                    else if (action == "popup-select") {
                        var picker = InteractiveElements(visible, root).OfType<Microsoft.UI.Xaml.Controls.ComboBox>()
                            .First(e => Id(e) == target);
                        var peer = FrameworkElementAutomationPeer.CreatePeerForElement(picker)
                            ?? throw new InvalidOperationException($"No automation peer for {target}");
                        if (peer.GetPattern(PatternInterface.ExpandCollapse) is not IExpandCollapseProvider expand)
                            throw new InvalidOperationException($"No expand/collapse pattern for {target}");
                        expand.Expand();

                        // A ComboBox popup is hosted outside the page visual tree. Wait
                        // for the real item container after it opens, then select through
                        // its UI Automation SelectionItem provider. Assigning SelectedItem
                        // directly would skip the product's normal popup path.
                        var selectedIndex = Array.FindIndex(picker.Items.Cast<object>().ToArray(), item =>
                            string.Equals(SelectionKey(item), value, StringComparison.Ordinal));
                        if (selectedIndex < 0) throw new InvalidOperationException($"No item {value} in {target}");
                        Microsoft.UI.Xaml.Controls.ComboBoxItem? selected = null;
                        for (var attempt = 0; attempt < 50 && selected is null; attempt++)
                        {
                            // ItemsSource may expose strings. Match the container of this exact picker,
                            // not a similarly labelled item in an unrelated popup.
                            var container = picker.Items[selectedIndex] as Microsoft.UI.Xaml.Controls.ComboBoxItem
                                ?? picker.ContainerFromIndex(selectedIndex) as Microsoft.UI.Xaml.Controls.ComboBoxItem;
                            selected = VisualTreeHelper.GetOpenPopupsForXamlRoot(root.XamlRoot)
                                .Where(popup => popup.Child is not null)
                                .SelectMany(popup => Enumerate(popup.Child!))
                                .OfType<Microsoft.UI.Xaml.Controls.ComboBoxItem>()
                                .FirstOrDefault(item => item == container);
                            if (selected is null) await Task.Delay(20);
                        }
                        if (selected is null)
                            throw new InvalidOperationException($"Popup item {value} did not open for {target}");
                        var popupPeers = peer.GetChildren();
                        var itemPeer = popupPeers is not null && selectedIndex >= 0 && selectedIndex < popupPeers.Count
                            ? popupPeers[selectedIndex]
                            : null;
                        if (itemPeer?.GetPattern(PatternInterface.SelectionItem) is not ISelectionItemProvider selection)
                            throw new InvalidOperationException($"No selection-item pattern for popup item {value}");
                        selection.Select();
                        await Task.Delay(20);
                        // Selection through UIA normally closes a real ComboBox. Some
                        // WinUI versions leave its popup open after peer activation, so
                        // close only that residual test popup and report the distinction.
                        var closedBySelection = !picker.IsDropDownOpen;
                        if (!closedBySelection)
                        {
                            expand.Collapse();
                            await Task.Delay(20);
                        }
                        if (picker.IsDropDownOpen)
                            throw new InvalidOperationException($"Popup for {target} remained open after selection");
                        reply.SetResult(new {
                            popupOpened = true,
                            selected = picker.SelectedItem is { } actual ? SelectionKey(actual) : null,
                            route = "uia-popup-selection-item",
                            closedBySelection,
                            forcedTestCollapse = !closedBySelection
                        });
                    }
                    else if (action is "expand" or "collapse") {
                        var item = FindInteractive(visible, root, target!);
                        var peer = FrameworkElementAutomationPeer.CreatePeerForElement(item);
                        if (peer?.GetPattern(PatternInterface.ExpandCollapse) is IExpandCollapseProvider provider)
                        {
                            if (action == "expand") provider.Expand();
                            else provider.Collapse();
                            reply.SetResult(new { route = "uia-expand-collapse" });
                        }
                        else if (item.GetType().FullName == "CommunityToolkit.WinUI.Controls.SettingsExpander")
                        {
                            // The toolkit names the outer SettingsExpander but puts
                            // its user-clickable native Expander below it. Prefer that
                            // descendant's UIA action, just as a real header click
                            // does; some private-desktop templates publish no peer at
                            // all, in which case record the narrow state fallback.
                            var nested = Enumerate(item).Skip(1)
                                .Select(child => FrameworkElementAutomationPeer.CreatePeerForElement(child)
                                    ?.GetPattern(PatternInterface.ExpandCollapse) as IExpandCollapseProvider)
                                .FirstOrDefault(candidate => candidate is not null);
                            if (nested is not null)
                            {
                                if (action == "expand") nested.Expand();
                                else nested.Collapse();
                                reply.SetResult(new { route = "uia-settings-expander-descendant" });
                            }
                            else if (item.GetType().GetProperty("IsExpanded") is PropertyInfo isExpanded)
                            {
                                isExpanded.SetValue(item, action == "expand");
                                reply.SetResult(new { route = "settings-expander-public-state-fallback" });
                            }
                            else throw new InvalidOperationException($"No expand/collapse pattern for {target}");
                        }
                        else throw new InvalidOperationException($"No expand/collapse pattern for {target}");
                    }
                    else if (action == "displayed-captions") {
                        reply.SetResult(visible.OfType<Microsoft.UI.Xaml.Controls.TextBlock>()
                            .Where(text => text.ActualWidth > 0 && text.ActualHeight > 0)
                            .Select(text => text.Text).Where(text => !string.IsNullOrWhiteSpace(text))
                            .Distinct().ToArray());
                    }
                    else if (action == "interaction-state") {
                        // Exercise the shipped template on an isolated desktop. This is a
                        // state transition, not a claim of hardware pointer delivery.
                        var control = visible.OfType<Control>().Single(c => Id(c) == target);
                        if (!string.IsNullOrEmpty(value) && !VisualStateManager.GoToState(control, value, true))
                            throw new InvalidOperationException($"No {value} on {target}");
                        var parts = EnumerateAll(control).Where(e => e.Name is "InteractionTint" or "Grip" or "ContentPresenter"
                                or "Face" or "Sheen" or "Wash" or "Inset")
                            .GroupBy(e => e.Name).ToDictionary(g => g.Key, g => Math.Round(g.First().Opacity, 3));
                        static string? Rgb(Brush? brush) => brush is SolidColorBrush b
                            ? $"#{b.Color.R:X2}{b.Color.G:X2}{b.Color.B:X2}" : null;
                        var face = EnumerateAll(control).FirstOrDefault(e => e.Name == "Face");
                        var presenter = EnumerateAll(control).OfType<ContentPresenter>().FirstOrDefault(e => e.Name == "ContentPresenter");
                        var painted = face is null ? presenter?.Background : EnumerateAll(face).OfType<Border>().FirstOrDefault()?.Background;
                        reply.SetResult(new { parts, fill = Rgb(painted), ink = Rgb(presenter?.Foreground ?? control.Foreground), enabled = control.IsEnabled,
                            focus = control.FocusState.ToString(), systemFocus = control.UseSystemFocusVisuals });
                    }
                    else if (action == "visual-peers") {
                        // Discover members from the live tree, including dynamically added or unnamed rows.
                        var controls = visible.OfType<ContentControl>()
                            .Where(c => c is Button or ListViewItem && c.ActualHeight > 0 && c.ActualWidth > 0);
                        if (!string.IsNullOrEmpty(value)) {
                            var selected = controls.Single(c => Id(c) == target);
                            if (!VisualStateManager.GoToState(selected, value, true))
                                throw new InvalidOperationException($"No {value} on {target}");
                        }
                        string Region(FrameworkElement element) {
                            for (var p = VisualTreeHelper.GetParent(element); p != null; p = VisualTreeHelper.GetParent(p)) {
                                if (p is not FrameworkElement parent) continue;
                                var name = Id(parent);
                                if (name == "WorkspaceRail") return "rail";
                                if (name == "LandingTools") return "landing";
                                if (name == "ExpandedEditorOverlay") return "expanded";
                                if (name.EndsWith("ComposerSurface", StringComparison.Ordinal)) return "composer";
                                if (name.EndsWith("CommandSurface", StringComparison.Ordinal)) return "footer";
                            }
                            return "";
                        }
                        double Left(FrameworkElement e) => e.TransformToVisual(root).TransformPoint(new Point(0, 0)).X;
                        double Inset(FrameworkElement element) {
                            for (var p = VisualTreeHelper.GetParent(element); p != null; p = VisualTreeHelper.GetParent(p))
                                if (p is Grid { Name: "ModePill" } pill) return pill.Padding.Left;
                            return 0;
                        }
                        reply.SetResult(controls.Select(c => {
                            var parts = Enumerate(c).Where(e => e.ActualHeight > 0 && e.ActualWidth > 0).ToList();
                            var icons = parts.OfType<FontIcon>().ToList();
                            var text = parts.OfType<TextBlock>().FirstOrDefault(t => !string.IsNullOrWhiteSpace(t.Text)
                                && !t.FontFamily.Source.Contains("Icons") && !t.FontFamily.Source.Contains("MDL2"));
                            var icon = icons.FirstOrDefault();
                            var layers = EnumerateAll(c).Where(e => e.Name is "Sheen" or "Inset" or "InteractionTint")
                                .GroupBy(e => e.Name).ToDictionary(g => g.Key, g => Math.Round(g.First().Opacity, 3));
                            return new {
                                id = Id(c), region = Region(c), x = Left(c), w = c.ActualWidth,
                                y = c.TransformToVisual(root).TransformPoint(new Point(0, 0)).Y, h = c.ActualHeight,
                                label = text?.Text ?? "", textX = text == null ? (double?)null : Left(text),
                                icons = icons.Select(i => i.Glyph).ToArray(),
                                iconX = icon == null ? (double?)null : Left(icon) + icon.ActualWidth / 2,
                                centered = c.Content is FrameworkElement { HorizontalAlignment: HorizontalAlignment.Center }
                                    || (c.Content is StackPanel && c.HorizontalContentAlignment == HorizontalAlignment.Center),
                                groupInset = Inset(c),
                                layers, status = AutomationProperties.GetItemStatus(c)
                            };
                        }).ToArray());
                    }
                    else if (action == "rail-guidance") {
                        string? Tip(FrameworkElement element) => Microsoft.UI.Xaml.Controls.ToolTipService.GetToolTip(element) switch
                        {
                            null => null,
                            string text => text,
                            Microsoft.UI.Xaml.Controls.ToolTip { Content: string text } => text,
                            object value => value.ToString()
                        };
                        object Mode(string automationId) {
                            var item = visible.OfType<Microsoft.UI.Xaml.Controls.ListViewItem>()
                                .First(element => Id(element) == automationId);
                            var captions = Enumerate(item).OfType<Microsoft.UI.Xaml.Controls.TextBlock>()
                                .Where(text => text.ActualWidth > 0 && text.ActualHeight > 0)
                                .Select(text => text.Text).Where(text => !string.IsNullOrWhiteSpace(text)).ToArray();
                            return new {
                                id = automationId,
                                visible = item.ActualWidth > 0 && item.ActualHeight > 0,
                                captions,
                                tooltip = Tip(item),
                                accessibleName = AutomationProperties.GetName(item),
                                acceleratorKey = AutomationProperties.GetAcceleratorKey(item)
                            };
                        }
                        var history = visible.OfType<Microsoft.UI.Xaml.Controls.Button>()
                            .Where(element => Id(element).StartsWith("RailHistory_", StringComparison.Ordinal))
                            .Select(element => {
                                var title = Enumerate(element).OfType<Microsoft.UI.Xaml.Controls.TextBlock>()
                                    .FirstOrDefault(text => text.ActualWidth > 0 && text.ActualHeight > 0
                                        && text.TextTrimming != TextTrimming.None);
                                return new {
                                    id = Id(element),
                                    title = title?.Text,
                                    titleIsTrimmed = title?.IsTextTrimmed ?? false,
                                    tooltip = Tip(element)
                                };
                            }).ToArray();
                        reply.SetResult(new {
                            modes = visible.OfType<Microsoft.UI.Xaml.Controls.ListView>()
                                .First(element => Id(element) == "ModeSelector")
                                .Items.OfType<Microsoft.UI.Xaml.Controls.ListViewItem>()
                                .Where(element => element.Visibility == Visibility.Visible)
                                .Select(element => Mode(Id(element))).ToArray(),
                            history
                        });
                    }
                    else if (action == "focused") {
                        var focused = Microsoft.UI.Xaml.Input.FocusManager.GetFocusedElement(root.XamlRoot) as FrameworkElement;
                        reply.SetResult(new {
                            id = focused is null ? null : Id(focused),
                            accessibleName = focused is null ? null : AutomationProperties.GetName(focused)
                        });
                    }
                    else if (action == "contains") {
                        reply.SetResult(new {
                            contains = InteractiveElements(visible, root).OfType<Microsoft.UI.Xaml.Controls.TextBlock>()
                                .Any(text => text.Text?.Contains(target, StringComparison.Ordinal) == true)
                                || InteractiveElements(visible, root).OfType<Microsoft.UI.Xaml.Controls.RichTextBlock>()
                                    .SelectMany(rich => rich.Blocks.OfType<Paragraph>())
                                    .Any(para => ReadInlines(para.Inlines).Contains(target, StringComparison.Ordinal))
                        });
                    }
                    else if (action == "selected-caption") {
                        var box = InteractiveElements(visible, root).OfType<Microsoft.UI.Xaml.Controls.ComboBox>()
                            .Single(element => Id(element) == target);
                        var option = box.SelectedItem as Microsoft.UI.Xaml.Controls.ComboBoxItem;
                        var content = option?.Content as Microsoft.UI.Xaml.Controls.TextBlock;
                        var labels = Enumerate(box).OfType<Microsoft.UI.Xaml.Controls.TextBlock>()
                            .Where(text => text.ActualWidth > 0 && text.ActualHeight > 0 && !string.IsNullOrEmpty(text.Text))
                            .Select(text => new { text = text.Text, width = text.ActualWidth, trimmed = text.IsTextTrimmed })
                            .ToArray();
                        reply.SetResult(new {
                            selected = option == null ? null : SelectionKey(option),
                            accessibleName = option == null ? null : AutomationProperties.GetName(option),
                            boxWidth = box.ActualWidth, display = content?.Text, trimmed = content?.IsTextTrimmed,
                            labelWidth = content?.ActualWidth, labels
                        });
                    }
                    else if (action == "selected") {
                        // The welcome page has no persistent session bar. Observe its
                        // real selection without treating that hidden control as clickable.
                        var candidates = target is "SessionPicker" or "ImageHistory" or "VideoSessionPicker" or "HanhuaSessionPicker" or "HanhuaKind" or "HanhuaEngine" ? EnumerateAll(root) : InteractiveElements(visible, root);
                        var item = candidates.OfType<Microsoft.UI.Xaml.Controls.Primitives.Selector>()
                            .FirstOrDefault(e => Id(e) == target);
                        // The initially collapsed welcome toolbar may have no visual
                        // children until the first conversation has been opened.
                        if (item is null && target is ("SessionPicker" or "ImageHistory" or "VideoSessionPicker" or "HanhuaSessionPicker"))
                            item = EnumerateAll(root).First(e => e.GetType().Name == "MainPage")
                                .FindName(target) as Microsoft.UI.Xaml.Controls.Primitives.Selector;
                        if (item is null) throw new InvalidOperationException($"Selection unavailable for {target}");
                        var selected = item.SelectedItem;
                        var title = selected?.GetType().GetProperty("Title")?.GetValue(selected)?.ToString()
                            ?? selected?.ToString();
                        var id = selected is null ? null : SelectionKey(selected);
                        reply.SetResult(new {
                            selected = title,
                            id,
                            selectedElementId = selected is FrameworkElement selectedElement ? Id(selectedElement) : null
                        });
                    }
                    else if (action == "video-review") {
                        var dialog = InteractiveElements(visible,root).OfType<ContentDialog>()
                            .FirstOrDefault(e=>Id(e)=="VideoReviewDialog");
                        var points = dialog == null ? [] : Enumerate(dialog).OfType<Button>()
                            .Where(e=>Id(e)?.StartsWith("VideoReviewPoint")==true)
                            .Select(e=>new { id=Id(e), name=Microsoft.UI.Xaml.Automation.AutomationProperties.GetName(e) }).ToArray();
                        reply.SetResult(new { open=dialog!=null, title=dialog?.Title?.ToString(), points });
                    }
                    else if (action == "video-position") {
                        var element = (MediaPlayerElement)FindInteractive(visible,root,target!);
                        var player = element.MediaPlayer ?? throw new InvalidOperationException("No media player.");
                        var session = player.PlaybackSession;
                        reply.SetResult(new { seconds = session.Position.TotalSeconds,
                            state = session.PlaybackState.ToString(), duration = session.NaturalDuration.TotalSeconds, nativeBar = element.AreTransportControlsEnabled,
                            width = session.NaturalVideoWidth, height = session.NaturalVideoHeight, muted = player.IsMuted });
                    }
                    else if (action == "video-pause-at") {
                        var preview = InteractiveElements(visible, root).OfType<Microsoft.UI.Xaml.Controls.MediaPlayerElement>()
                            .First(e => Id(e) == target);
                        var player = preview.MediaPlayer ?? throw new InvalidOperationException("No player");
                        var position = TimeSpan.FromSeconds(double.Parse(value!, System.Globalization.CultureInfo.InvariantCulture));
                        player.Pause();
                        var session = player.PlaybackSession;
                        session.Position = position;
                        await Task.Delay(350);
                        reply.SetResult(new { seconds = session.Position.TotalSeconds,
                            state = session.PlaybackState.ToString(), duration = session.NaturalDuration.TotalSeconds });
                    }
                    else if (action == "playback") {
                        var preview = InteractiveElements(visible, root).OfType<Microsoft.UI.Xaml.Controls.MediaPlayerElement>()
                            .First(e => Id(e) == target);
                        var player = preview.MediaPlayer
                            ?? throw new InvalidOperationException($"{target} has no media player");
                        var session = player.PlaybackSession;
                        var before = session.Position;
                        // This routes through the actual MediaPlayer used by the UI. It
                        // deliberately avoids trying to copy DComp video into the XAML
                        // screenshot, which RenderTargetBitmap cannot observe.
                        // The test instance lives on a private desktop but shares the system audio device.
                        player.IsMuted = true;
                        if (!player.IsMuted) throw new InvalidOperationException("Could not mute probe playback");
                        player.Play();
                        await Task.Delay(650);
                        var after = session.Position;
                        player.Pause();
                        session.Position = before;
                        await Task.Delay(50);
                        reply.SetResult(new {
                            naturalVideoWidth = session.NaturalVideoWidth,
                            naturalVideoHeight = session.NaturalVideoHeight,
                            positionBeforeMilliseconds = before.TotalMilliseconds,
                            positionAfterMilliseconds = after.TotalMilliseconds,
                            positionRestoredMilliseconds = session.Position.TotalMilliseconds,
                            muted = player.IsMuted,
                            advanced = after > before
                        });
                    }
                    else if (action is "capture" or "capture-element" or "capture-dialog" or "capture-overlay") {
                        // On a private desktop PrintWindow can return only the border or a
                        // previous dialog. Render the actual XAML element read by this probe.
                        FrameworkElement surface = action switch {
                            "capture-element" => FindInteractive(visible, root, target!),
                            "capture-overlay" => InteractiveElements(visible, root).First(e =>
                                e.IsLoaded && e.ActualHeight > 0 && (e.GetType().Name == target || (target == "ContentDialog" && e is ContentDialog))),
                            "capture-dialog" => InteractiveElements(visible, root).OfType<ContentDialog>()
                                .First(d => d.IsLoaded && d.ActualHeight > 0 &&
                                    (!string.IsNullOrEmpty(d.PrimaryButtonText) || !string.IsNullOrEmpty(d.CloseButtonText))),
                            _ => root
                        };
                        var frame = new RenderTargetBitmap();
                        await frame.RenderAsync(surface);
                        var buffer = await frame.GetPixelsAsync();
                        var data = new byte[buffer.Length];
                        using var reader = DataReader.FromBuffer(buffer);
                        reader.ReadBytes(data);
                        using var f = File.Create(Path.Combine(dir,"frame.png"));
                        using var stream = f.AsRandomAccessStream();
                        var encoder = await BitmapEncoder.CreateAsync(BitmapEncoder.PngEncoderId, stream);
                        encoder.SetPixelData(BitmapPixelFormat.Bgra8, BitmapAlphaMode.Ignore,
                            (uint)frame.PixelWidth,(uint)frame.PixelHeight,96,96,data);
                        await encoder.FlushAsync();
                        if (action == "capture-overlay") {
                            var host = (Control)surface;
                            var actions = Enumerate(surface).OfType<Button>()
                                .Where(b => b.Name is "PrimaryButton" or "SecondaryButton" or "CloseButton")
                                .Where(b => b.ActualWidth > 0 && b.ActualHeight > 0 && b.Visibility == Visibility.Visible)
                                .Select(b => {
                                    var rect = b.TransformToVisual(surface).TransformBounds(new Rect(0, 0, b.ActualWidth, b.ActualHeight));
                                    return new { id=b.Name, text=b.Content?.ToString(), x=rect.X, y=rect.Y, w=rect.Width, h=rect.Height,
                                        size=b.FontSize, enabled=b.IsEnabled, focus=b.UseSystemFocusVisuals,
                                        clipped=EnumerateAll(b).OfType<TextBlock>().Any(label => label.IsTextTrimmed
                                            || label.ActualWidth > b.ActualWidth + 1 || label.ActualHeight > b.ActualHeight + 1) };
                                }).ToArray();
                            reply.SetResult(new { width=host.ActualWidth, height=host.ActualHeight, actions,
                                defaultButton=(host as ContentDialog)?.DefaultButton.ToString(),
                                itemSize=Enumerate(host).OfType<MenuFlyoutItem>().FirstOrDefault()?.FontSize,
                                fieldSize=Enumerate(host).OfType<TextBox>().FirstOrDefault(b =>
                                    Id(b) is "VideoStoryboardAction_1" or "IndependentDraft" or "VideoGenerationPresetName")?.FontSize,
                                theme=host.ActualTheme.ToString(), title=(host as ContentDialog)?.Title?.ToString() });
                        }
                        else if (action == "capture" || (action == "capture-dialog" && target != "details")) reply.SetResult(true);
                        else reply.SetResult(new { width = surface.ActualWidth, height = surface.ActualHeight,
                            title = (surface as ContentDialog)?.Title?.ToString() });
                    } else throw new ArgumentException(action);
                }
                catch (Exception e)
                {
                    reply.SetResult(new {
                        error = e.ToString(), target, historyFailure,
                        observed = visible.Select(element => new { id = Id(element), type = element.GetType().Name })
                            .Where(item => item.id.Length > 0).Take(120).ToArray(),
                        initializationExceptions = StartupDiagnostics.ReadTail()
                    });
                }
            })) throw new InvalidOperationException("Window dispatcher is closed.");
            object result = await reply.Task;
            File.WriteAllText(Path.Combine(dir,"reply.tmp"),JsonSerializer.Serialize(result));
            File.Move(Path.Combine(dir,"reply.tmp"),Path.Combine(dir,"reply.json"),true);
        }
    }

    // Select the first occurrence in a known rendered paragraph, even across a style
    // boundary. A single-Run search could silently pick a later plain-text duplicate.
    private static object SelectRichContext(IEnumerable<RichTextBlock> blocks, string paragraph, string? text)
    {
        if (string.IsNullOrWhiteSpace(text)) throw new ArgumentException("Expected a nonblank excerpt");
        var match = blocks.Where(b => b.IsTextSelectionEnabled && b.ActualHeight > 0 && b.ActualWidth > 0)
            .SelectMany(b => b.Blocks.OfType<Paragraph>()
                .Where(p => p.Inlines.All(i => i is Run))
                .Select(p => (Block: b, Runs: p.Inlines.Cast<Run>().ToArray())))
            .Single(row => string.Concat(row.Runs.Select(r => r.Text)) == paragraph);
        var at = paragraph.IndexOf(text, StringComparison.Ordinal);
        if (at < 0) throw new ArgumentException("Excerpt missing from rendered paragraph");
        TextPointer Boundary(int offset, bool end)
        {
            foreach (var run in match.Runs)
            {
                if (offset < run.Text.Length || end && offset == run.Text.Length)
                    return run.ContentStart.GetPositionAtOffset(offset,
                        end ? LogicalDirection.Backward : LogicalDirection.Forward);
                offset -= run.Text.Length;
            }
            throw new ArgumentOutOfRangeException(nameof(offset));
        }
        var start = Boundary(at, false);
        var finish = Boundary(at + text.Length, true);
        match.Block.Select(start, finish);
        return new { selected = match.Block.SelectedText, prefix = paragraph[..at],
            requestedStart = start.Offset, actualStart = match.Block.SelectionStart.Offset,
            requestedEnd = finish.Offset, actualEnd = match.Block.SelectionEnd.Offset };
    }

    private static IReadOnlyList<(string Id, Window Window)> OpenReviewWindows()
    {
        var type = Assembly.GetEntryAssembly()?.GetType("QwenLocalChat_WinUI.ReviewWindow");
        var open = type?.GetField("Open", BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic)?.GetValue(null)
            as IEnumerable;
        if (open is null) return [];
        var result = new List<(string Id, Window Window)>();
        foreach (var pair in open)
        {
            var pairType = pair?.GetType();
            var id = pairType?.GetProperty("Key")?.GetValue(pair)?.ToString();
            var window = pairType?.GetProperty("Value")?.GetValue(pair) as Window;
            if (!string.IsNullOrWhiteSpace(id) && window is not null) result.Add((id, window));
        }
        return result;
    }

    private static (Window Window, FrameworkElement Root) ReviewRoot(string id)
    {
        var found = OpenReviewWindows().FirstOrDefault(item => item.Id == id);
        if (found.Window?.Content is not FrameworkElement root)
            throw new InvalidOperationException($"No open native review window named {id}.");
        return (found.Window, root);
    }

    private static (string WindowId, string ElementId) SplitReviewTarget(string target)
    {
        var parts = target.Split('|', 2);
        if (parts.Length != 2 || string.IsNullOrWhiteSpace(parts[0]) || string.IsNullOrWhiteSpace(parts[1]))
            throw new ArgumentException("Review element target must be windowId|automationId.");
        return (parts[0], parts[1]);
    }

    private static FrameworkElement ReviewElement(FrameworkElement root, string target)
    {
        var matches = Enumerate(root).Where(element => Id(element) == target && element.IsLoaded
            && element.Visibility == Visibility.Visible && element.ActualWidth > 0 && element.ActualHeight > 0).ToArray();
        if (matches.Length != 1) throw new InvalidOperationException($"Expected one visible review control {target}, found {matches.Length}.");
        return matches[0];
    }

    private static object ReviewInfo(FrameworkElement item)
    {
        object? selected = item switch {
            ListView table => table.SelectedItem is null ? null : SelectionKey(table.SelectedItem),
            ComboBox combo => combo.SelectedItem?.ToString(),
            _ => null
        };
        var text = item switch {
            TextBox box => box.Text,
            TextBlock block => block.Text,
            ComboBox combo => combo.SelectedItem?.ToString(),
            Button button => button.Content?.ToString(),
            _ => null
        };
        var rows = item is ListView list
            ? list.Items.Cast<object>().Select(row => new { id = SelectionKey(row), values = row.GetType().GetProperty("Values")?.GetValue(row) }).ToArray()
            : null;
        return new { id = Id(item), control = item.GetType().Name, enabled = item is not Control control || control.IsEnabled,
            readOnly = item is TextBox editable && editable.IsReadOnly, fontSize = (item as Control)?.FontSize, text, selected, rows };
    }

    private static async Task CaptureReviewAsync(FrameworkElement surface, string output)
    {
        var frame = new RenderTargetBitmap();
        await frame.RenderAsync(surface);
        var buffer = await frame.GetPixelsAsync();
        var data = new byte[buffer.Length];
        using var reader = DataReader.FromBuffer(buffer);
        reader.ReadBytes(data);
        using var file = File.Create(output);
        using var stream = file.AsRandomAccessStream();
        var encoder = await BitmapEncoder.CreateAsync(BitmapEncoder.PngEncoderId, stream);
        encoder.SetPixelData(BitmapPixelFormat.Bgra8, BitmapAlphaMode.Ignore, (uint)frame.PixelWidth, (uint)frame.PixelHeight, 96, 96, data);
        await encoder.FlushAsync();
    }

    private static async Task ReviewWindowRequestAsync(string action, string target, string? value, string dir,
        TaskCompletionSource<object> reply)
    {
        if (action == "review-windows")
        {
            reply.SetResult(OpenReviewWindows().Select(item => new {
                id = item.Id, title = item.Window.Title, visible = item.Window.AppWindow.IsVisible,
                hwnd = WinRT.Interop.WindowNative.GetWindowHandle(item.Window).ToInt64(),
                width = (item.Window.Content as FrameworkElement)?.ActualWidth,
                height = (item.Window.Content as FrameworkElement)?.ActualHeight
            }).ToArray());
            return;
        }
        if (action is "review-rects" or "review-capture" or "review-close" or "review-resize" or "review-dialog")
        {
            var (window, root) = ReviewRoot(target);
            if (action == "review-close") { window.Close(); reply.SetResult(true); return; }
            if (action == "review-resize")
            {
                var scale = root.XamlRoot.RasterizationScale;
                window.AppWindow.Resize(new Windows.Graphics.SizeInt32((int)(int.Parse(value!) * scale), (int)(685 * scale)));
                reply.SetResult(true);
                return;
            }
            if (action == "review-dialog")
            {
                var dialog = VisualTreeHelper.GetOpenPopupsForXamlRoot(root.XamlRoot)
                    .SelectMany(popup => Enumerate(popup.Child)).OfType<ContentDialog>().FirstOrDefault();
                if (dialog != null && value is "accept" or "cancel")
                {
                    var name = value == "accept" ? "PrimaryButton" : "CloseButton";
                    var button = Enumerate(dialog).OfType<Button>().Single(b => b.Name == name);
                    ActivateInteractive(button, dialog, name);
                }
                reply.SetResult(new { open = dialog != null, title = dialog?.Title?.ToString() });
                return;
            }
            if (action == "review-capture") {
                var name = $"review-{target}.png";
                await CaptureReviewAsync(root, Path.Combine(dir, name));
                reply.SetResult(new { file = name, width = root.ActualWidth, height = root.ActualHeight });
                return;
            }
            object Bounds(FrameworkElement element)
            {
                var point = element.TransformToVisual(root).TransformPoint(new Point());
                return new { x = point.X, y = point.Y, w = element.ActualWidth, h = element.ActualHeight, control = element.GetType().Name, text = (element as Button)?.Content as string };
            }
            var bounds = Enumerate(root).Where(element => element.IsLoaded && element.ActualWidth > 0 && element.ActualHeight > 0)
                .Select(element => new { id = Id(element), bounds = Bounds(element) }).Where(item => item.id.StartsWith("Review", StringComparison.Ordinal) && !item.id.StartsWith("ReviewRow_", StringComparison.Ordinal))
                .ToDictionary(item => item.id, item => item.bounds);
            reply.SetResult(new { title = window.Title, scale = root.XamlRoot.RasterizationScale, width = root.ActualWidth, height = root.ActualHeight, bounds });
            return;
        }
        var (windowId, elementId) = SplitReviewTarget(target);
        var (_, reviewRoot) = ReviewRoot(windowId);
        var item = ReviewElement(reviewRoot, elementId);
        if (action == "review-info") { reply.SetResult(ReviewInfo(item)); return; }
        if (action == "review-click") { ActivateInteractive(item, reviewRoot, elementId); reply.SetResult(ReviewInfo(item)); return; }
        if (action == "review-set")
        {
            if (item is TextBox textBox) textBox.Text = value ?? "";
            else if (item is ComboBox combo) combo.SelectedItem = combo.Items.Cast<object>().FirstOrDefault(choice => string.Equals(choice?.ToString(), value, StringComparison.Ordinal));
            else throw new InvalidOperationException($"{elementId} does not accept text.");
            reply.SetResult(ReviewInfo(item)); return;
        }
        if (action == "review-select")
        {
            if (item is not ListView list) throw new InvalidOperationException($"{elementId} is not a ListView.");
            list.SelectedItem = list.Items.Cast<object>().FirstOrDefault(row => SelectionKey(row) == value)
                ?? throw new InvalidOperationException($"No review row {value}.");
            reply.SetResult(ReviewInfo(item)); return;
        }
        throw new ArgumentException(action);
    }

    private static string ReadInlines(InlineCollection elements) =>
        string.Concat(elements.Select(el => el switch {
            Run r => r.Text, Microsoft.UI.Xaml.Documents.Span s => ReadInlines(s.Inlines), _ => " "
        }));

    private static IEnumerable<Run> EnumerateRuns(InlineCollection elements)
    {
        foreach (var inline in elements)
        {
            if (inline is Run run) yield return run;
            else if (inline is Microsoft.UI.Xaml.Documents.Span span)
                foreach (var nested in EnumerateRuns(span.Inlines)) yield return nested;
        }
    }

    private static FrameworkElement? FindTranscriptHoverSource(FrameworkElement root, Point point)
    {
        return VisualTreeHelper.FindElementsInHostCoordinates(point, root)
            .OfType<FrameworkElement>()
            .FirstOrDefault(candidate => !ReferenceEquals(candidate, root));
    }

    private static FrameworkElement? FindInteractiveAtPoint(FrameworkElement root, Point point)
    {
        var hit = FindTranscriptHoverSource(root, point);
        if (hit is null) return null;
        for (DependencyObject? current = hit; current is not null; current = VisualTreeHelper.GetParent(current))
        {
            if (current is Microsoft.UI.Xaml.Controls.Control control && control.IsEnabled)
                return control;
        }
        return null;
    }

    private static void RequireCopyCapture()
    {
        if (!CopyCaptureInstalled)
            throw new InvalidOperationException("Enable capture-message-copy before exercising a copy button.");
    }

    private static void ActivateInteractive(FrameworkElement item, FrameworkElement root, string target)
    {
        if (item.GetType().FullName == "QwenLocalChat_WinUI.MessageCopyButton")
            RequireCopyCapture();
        var peer = FrameworkElementAutomationPeer.CreatePeerForElement(item);
        if (item is Microsoft.UI.Xaml.Controls.SelectorBarItem selectorBarItem)
        {
            var owner = Enumerate(root).OfType<Microsoft.UI.Xaml.Controls.SelectorBar>()
                .FirstOrDefault(bar => bar.Items.Contains(selectorBarItem));
            if (owner is null) throw new InvalidOperationException($"No SelectorBar owns {target}");
            owner.SelectedItem = selectorBarItem;
        }
        else if (item is Microsoft.UI.Xaml.Controls.Primitives.SelectorItem selectable) selectable.IsSelected = true;
        else if (peer is IInvokeProvider button) button.Invoke();
        else if (peer?.GetPattern(PatternInterface.Invoke) is IInvokeProvider invoke) invoke.Invoke();
        else if (peer?.GetPattern(PatternInterface.SelectionItem) is ISelectionItemProvider selection) selection.Select();
        else throw new InvalidOperationException($"No activation pattern for {target}");
    }

    private static bool IsDescendantOf(DependencyObject candidate, DependencyObject? ancestor)
    {
        if (ancestor is null) return false;
        for (var current = candidate; current is not null; current = VisualTreeHelper.GetParent(current))
            if (ReferenceEquals(current, ancestor)) return true;
        return false;
    }

    private static bool IsTranscriptMessageActionSource(FrameworkElement root, DependencyObject source)
        => IsDescendantOf(source, FindNamed(root, "TranscriptVisibleMessageCopyAction"))
            || IsDescendantOf(source, FindNamed(root, "TranscriptVisibleCodeCopyAction"));

    private static Point HostPoint(FrameworkElement root, Point rootPoint)
    {
        var host = FindNamed(root, "TranscriptShell")
            ?? throw new InvalidOperationException("Chat transcript host was not found.");
        var hostOrigin = host.TransformToVisual(root).TransformPoint(new Point());
        return new Point(rootPoint.X - hostOrigin.X, rootPoint.Y - hostOrigin.Y);
    }

    /// <summary>
    /// Private desktops cannot reliably promote a window message into WinUI pointer
    /// routing. The test invokes the production resolver with the actual hit-tested
    /// visual and the same host-relative coordinate supplied by PointerMoved. It never
    /// writes product hover state or visibility fields.
    /// </summary>
    private static long InvokeTranscriptHoverRoute(FrameworkElement root, DependencyObject? source, Point? rootPoint)
    {
        var page = EnumerateAll(root).FirstOrDefault(element => element.GetType().Name == "MainPage")
            ?? throw new InvalidOperationException("MainPage was not found.");
        var route = page.GetType().GetMethod("RefreshTranscriptHoveredMessageAction",
            BindingFlags.Instance | BindingFlags.NonPublic)
            ?? throw new MissingMethodException(page.GetType().FullName, "RefreshTranscriptHoveredMessageAction");
        var point = rootPoint is null ? new Point(-1, -1) : HostPoint(root, rootPoint.Value);
        try
        {
            var delivered = System.Diagnostics.Stopwatch.GetTimestamp();
            route.Invoke(page, [source, point]);
            return delivered;
        }
        catch (TargetInvocationException error) when (error.InnerException is not null)
        {
            ExceptionDispatchInfo.Capture(error.InnerException).Throw();
            throw;
        }
    }

    private static void StartPointerTrace(UIElement root)
    {
        if (!ReferenceEquals(PointerTraceRoot, root))
        {
            StopPointerTrace();
            PointerTraceRoot = root;
            root.AddHandler(UIElement.PointerMovedEvent, new PointerEventHandler(TracePointerMoved), true);
            root.AddHandler(UIElement.PointerEnteredEvent, new PointerEventHandler(TracePointerEntered), true);
        }
        PointerTrace.Clear();
    }

    private static void StopPointerTrace()
    {
        if (PointerTraceRoot is null) return;
        PointerTraceRoot.RemoveHandler(UIElement.PointerMovedEvent, new PointerEventHandler(TracePointerMoved));
        PointerTraceRoot.RemoveHandler(UIElement.PointerEnteredEvent, new PointerEventHandler(TracePointerEntered));
        PointerTraceRoot = null;
        PointerTrace.Clear();
    }

    private static void TracePointerMoved(object sender, PointerRoutedEventArgs e)
        => TracePointer("PointerMoved", sender, e);

    private static void TracePointerEntered(object sender, PointerRoutedEventArgs e)
        => TracePointer("PointerEntered", sender, e);

    private static void TracePointer(string eventName, object sender, PointerRoutedEventArgs e)
    {
        if (sender is not UIElement root) return;
        var original = e.OriginalSource as DependencyObject;
        var point = e.GetCurrentPoint(root).Position;
        PointerTrace.Add(new PointerTraceEntry(eventName, point.X, point.Y,
            original?.GetType().Name,
            original is FrameworkElement originalElement ? Id(originalElement) : null,
            Role(original),
            Ancestors(original)));
        if (PointerTrace.Count > PointerTraceLimit) PointerTrace.RemoveAt(0);
    }

    private static ElementTrace DescribeElement(DependencyObject element)
        => new(element.GetType().Name,
            element is FrameworkElement frameworkElement ? Id(frameworkElement) : null,
            Role(element));

    private static IReadOnlyList<ElementTrace> Ancestors(DependencyObject? element)
    {
        var ancestors = new List<ElementTrace>();
        for (var current = element; current is not null && ancestors.Count < 10;
             current = VisualTreeHelper.GetParent(current))
            ancestors.Add(DescribeElement(current));
        return ancestors;
    }

    private static object? TranscriptOwner(DependencyObject? element)
    {
        for (var current = element; current is not null; current = VisualTreeHelper.GetParent(current))
        {
            if (current is not ListViewItem item) continue;
            var context = item.DataContext;
            return new {
                containerType = item.GetType().Name,
                contentType = context?.GetType().Name,
                label = context?.GetType().GetProperty("Label")?.GetValue(context)?.ToString(),
                containerId = Id(item)
            };
        }
        return null;
    }

    private static object? TranscriptMessageSurface(DependencyObject? element, FrameworkElement root)
    {
        for (var current = element; current is not null; current = VisualTreeHelper.GetParent(current))
        {
            if (current is not FrameworkElement { Name: "TranscriptEntryMessageSurface" } surface) continue;
            var origin = surface.TransformToVisual(root).TransformPoint(new Point());
            return new { x = origin.X, y = origin.Y, w = surface.ActualWidth, h = surface.ActualHeight };
        }
        return null;
    }

    private static object? NearestCodeViewport(DependencyObject? element, FrameworkElement root)
    {
        for (var current = element; current is not null; current = VisualTreeHelper.GetParent(current))
        {
            if (current is not ScrollViewer viewport) continue;
            var origin = viewport.TransformToVisual(root).TransformPoint(new Point());
            return new { x = origin.X, y = origin.Y, w = viewport.ActualWidth, h = viewport.ActualHeight };
        }
        return null;
    }

    private static string? Role(DependencyObject? element)
    {
        if (element is not FrameworkElement { DataContext: { } context }) return null;
        return context.GetType().GetProperty("Label")?.GetValue(context)?.ToString();
    }

    private static bool TryReadPoint(string? value, out Point point)
    {
        point = default;
        if (value is null) return false;
        var parts = value.Split(',', StringSplitOptions.TrimEntries);
        if (parts.Length != 2
            || !double.TryParse(parts[0], System.Globalization.NumberStyles.Float,
                System.Globalization.CultureInfo.InvariantCulture, out var x)
            || !double.TryParse(parts[1], System.Globalization.NumberStyles.Float,
                System.Globalization.CultureInfo.InvariantCulture, out var y)) return false;
        point = new Point(x, y);
        return true;
    }

    private static string? HoveredRole(FrameworkElement? page)
    {
        var entry = page?.GetType().GetField("_hoveredTranscriptEntry", BindingFlags.Instance | BindingFlags.NonPublic)
            ?.GetValue(page);
        return entry?.GetType().GetProperty("Label")?.GetValue(entry)?.ToString();
    }

    private static object PointerDiagnosticState(FrameworkElement root)
    {
        object? Rect(FrameworkElement? element)
        {
            if (element is null || !element.IsLoaded || element.ActualWidth <= 0 || element.ActualHeight <= 0) return null;
            var origin = element.TransformToVisual(root).TransformPoint(new Point());
            return new { x = origin.X, y = origin.Y, w = element.ActualWidth, h = element.ActualHeight };
        }

        var messageAction = FindNamed(root, "TranscriptVisibleMessageCopyAction");
        var codeAction = FindNamed(root, "TranscriptVisibleCodeCopyAction");
        var list = FindNamed(root, "TranscriptList");
        var rail = FindNamed(root, "TranscriptQuestionNavigator");
        var railActions = FindNamed(root, "TranscriptRailActions");
        var latest = FindNamed(root, "GoToLatestTranscriptButton");
        var page = EnumerateAll(root).FirstOrDefault(element => element.GetType().Name == "MainPage");
        var pageType = page?.GetType();
        return new {
            messageAction = new { visibility = messageAction?.Visibility.ToString(), bounds = Rect(messageAction) },
            codeAction = new { visibility = codeAction?.Visibility.ToString(), bounds = Rect(codeAction) },
            transcript = Rect(list),
            navigationRail = Rect(rail),
            railActions = Rect(railActions),
            goToLatest = Rect(latest),
            hoveredRole = HoveredRole(page),
            productRoute = new {
                resolver = pageType?.GetMethod("RefreshTranscriptHoveredMessageAction",
                    BindingFlags.Instance | BindingFlags.NonPublic) is not null,
                pointerMovedHandler = pageType?.GetField("_transcriptHostPointerMovedHandler",
                    BindingFlags.Instance | BindingFlags.NonPublic)?.GetValue(page) is not null,
                pointerExitedHandler = pageType?.GetField("_transcriptHostPointerExitedHandler",
                    BindingFlags.Instance | BindingFlags.NonPublic)?.GetValue(page) is not null
            }
        };
    }

    private static object DescribeOpenPopup(Popup popup)
    {
        var child = popup.Child!;
        var tooltip = child as ToolTip ?? EnumerateAll(child).OfType<ToolTip>().FirstOrDefault();
        var text = PopupText(popup);
        var result = new Dictionary<string, object?>
        {
            ["isOpen"] = popup.IsOpen,
            ["childType"] = child.GetType().Name,
            ["tooltipIsOpen"] = tooltip?.IsOpen,
            ["tooltipContent"] = tooltip?.Content as string,
            ["text"] = text
        };
        if (child is MenuFlyoutPresenter presenter)
        {
            // Unlike geometry and tooltip text, preserve every row, including
            // repeated IDs, separators and items without automation IDs.
            result["menuItemIds"] = presenter.Items.Cast<object>().Select(item => item is DependencyObject element
                ? AutomationProperties.GetAutomationId(element) ?? string.Empty : string.Empty).ToArray();
        }
        return result;
    }

    private static string? TooltipText(object? attached) => attached switch
    {
        null => null,
        string text => text,
        ToolTip { Content: string text } => text,
        ToolTip { Content: { } content } => content.ToString(),
        _ => attached.ToString()
    };

    private static string[] PopupText(Popup popup)
        => popup.Child is null ? Array.Empty<string>() : EnumerateAll(popup.Child).OfType<TextBlock>()
            .Where(block => block.ActualWidth > 0 && block.ActualHeight > 0)
            .Select(block => block.Text)
            .Where(value => !string.IsNullOrWhiteSpace(value))
            .Distinct()
            .ToArray();

    private static FrameworkElement? FindNamed(DependencyObject root, string name)
        => EnumerateAll(root).FirstOrDefault(element => string.Equals(Id(element), name, StringComparison.Ordinal));

    private static IEnumerable<FrameworkElement> EnumerateAll(DependencyObject obj)
    {
        if (obj is FrameworkElement element) yield return element;
        for (var index = 0; index < VisualTreeHelper.GetChildrenCount(obj); index++)
            foreach (var child in EnumerateAll(VisualTreeHelper.GetChild(obj, index))) yield return child;
    }

    private static FrameworkElement FindResizeBar(FrameworkElement item)
    {
        for (DependencyObject? current = item; current is not null; current = VisualTreeHelper.GetParent(current))
        {
            if (current.GetType().Name == "WorkspaceResizeBar" && current is FrameworkElement bar)
                return bar;
        }
        throw new InvalidOperationException($"{Id(item)} is not inside a workspace resize bar");
    }


    private static string? SelectionKey(object item) => item switch
    {
        FrameworkElement { Tag: string tag } => tag,
        FrameworkElement { Tag: { } tag } => tag.GetType().GetProperty("Id")?.GetValue(tag)?.ToString()
            ?? tag.ToString(),
        string key => key,
        _ => item.GetType().GetProperty("Id")?.GetValue(item)?.ToString()
            ?? item.GetType().GetProperty("Display")?.GetValue(item)?.ToString()
    };

    private static string Id(FrameworkElement e)
    {
        var id = AutomationProperties.GetAutomationId(e);
        return string.IsNullOrEmpty(id) ? e.Name : id;
    }

    private static IEnumerable<FrameworkElement> InteractiveElements(
        IReadOnlyList<FrameworkElement> visible,
        FrameworkElement root)
        => visible.Concat(VisualTreeHelper.GetOpenPopupsForXamlRoot(root.XamlRoot)
            .Where(popup => popup.Child is not null)
            .SelectMany(popup => Enumerate(popup.Child!)));

    private static object HistoryFailure(FrameworkElement item, FrameworkElement root)
    {
        // The out-of-process screenshot is later and can miss a transient flyout or a recycled anchor.
        // Keep each observation independent. A detached element must not hide the original exception.
        var evidence = new Dictionary<string, object?>();
        void Read(string name, Func<object?> get)
        {
            try { evidence[name] = get(); }
            catch (Exception ex) { evidence[name + "HResult"] = ex.HResult; }
        }
        Read("loaded", () => item.IsLoaded);
        Read("sameRoot", () => root.XamlRoot is not null && root.XamlRoot == item.XamlRoot);
        Read("visible", () => item.Visibility == Visibility.Visible && item.ActualWidth > 0 && item.ActualHeight > 0);
        Read("enabled", () => item is Control control && control.IsEnabled);
        Read("focused", () => ReferenceEquals(FocusManager.GetFocusedElement(root.XamlRoot), item));
        Read("open", () => VisualTreeHelper.GetOpenPopupsForXamlRoot(root.XamlRoot)
            .Where(p => p.IsOpen).Select(p => p.Child?.GetType().Name).ToArray());
        Read("hit", () =>
        {
            var center = item.TransformToVisual(root).TransformPoint(new Point(item.ActualWidth / 2, item.ActualHeight / 2));
            var first = VisualTreeHelper.FindElementsInHostCoordinates(center, root).FirstOrDefault();
            return first is null ? null : (object)(first == item || IsDescendantOf(first, item));
        });
        return evidence;
    }

    private static FrameworkElement FindInteractive(
        IReadOnlyList<FrameworkElement> visible, FrameworkElement root, string target)
    {
        var matches = InteractiveElements(visible, root).Where(element => Id(element) == target).ToArray();
        if (matches.Length == 0) throw new InvalidOperationException($"No interactive element has id {target}.");
        if (matches.Length == 1) return matches[0];

        // Recycled transcript rows can retain a duplicate copy-action ID while
        // they are outside the ListView viewport. Only resolve such ambiguity
        // by view intersection; a unique offscreen control remains inspectable.
        var transcript = FindNamed(root, "TranscriptList");
        var viewport = transcript is null ? null : EnumerateAll(transcript).OfType<ScrollViewer>().FirstOrDefault();
        FrameworkElement scoreRoot = viewport ?? root;
        double VisibleArea(FrameworkElement element)
        {
            var origin = element.TransformToVisual(root).TransformPoint(new Point());
            var clip = scoreRoot.TransformToVisual(root).TransformPoint(new Point());
            var width = Math.Max(0, Math.Min(origin.X + element.ActualWidth, clip.X + scoreRoot.ActualWidth) - Math.Max(origin.X, clip.X));
            var height = Math.Max(0, Math.Min(origin.Y + element.ActualHeight, clip.Y + scoreRoot.ActualHeight) - Math.Max(origin.Y, clip.Y));
            return width * height;
        }
        return matches.OrderByDescending(VisibleArea).First();
    }

    private static IEnumerable<FrameworkElement> Enumerate(DependencyObject obj)
    {
        if (obj is UIElement { Visibility: Visibility.Collapsed } or UIElement { Opacity: 0 }) yield break;
        if (obj is FrameworkElement fe) yield return fe;
        for (int i=0;i<VisualTreeHelper.GetChildrenCount(obj);i++)
            foreach (var child in Enumerate(VisualTreeHelper.GetChild(obj,i))) yield return child;
    }
}

/// <summary>
/// Captures only relevant first-chance exceptions for the isolated probe. This is
/// intentionally outside the product assembly and writes only under the private
/// LOCAL_AI_FRAME_TEST root, so it cannot affect user state or release behavior.
/// </summary>
internal static class StartupDiagnostics
{
    private const int Limit = 20;
    private static readonly object Gate = new();
    private static readonly HashSet<string> Seen = new(StringComparer.Ordinal);
    private static string? _path;

    public static void Begin(string root)
    {
        _path = Path.Combine(root, "initialization-exceptions.jsonl");
        AppDomain.CurrentDomain.FirstChanceException -= OnFirstChanceException;
        AppDomain.CurrentDomain.FirstChanceException += OnFirstChanceException;
    }

    public static IReadOnlyList<string> ReadTail()
    {
        if (_path is not { } path || !File.Exists(path)) return [];
        try { return File.ReadLines(path).TakeLast(Limit).ToArray(); }
        catch (IOException) { return []; }
    }

    private static void OnFirstChanceException(object? sender, FirstChanceExceptionEventArgs args)
    {
        var error = args.Exception;
        var text = error.ToString();
        if (!text.Contains("QwenLocalChat", StringComparison.OrdinalIgnoreCase) &&
            !text.Contains("Microsoft.UI.Xaml", StringComparison.OrdinalIgnoreCase) &&
            !text.Contains("WinUI", StringComparison.OrdinalIgnoreCase)) return;
        var compact = JsonSerializer.Serialize(new {
            type = error.GetType().FullName,
            message = error.Message,
            stack = error is InvalidCastException ? Environment.StackTrace : error.StackTrace
        });
        lock (Gate)
        {
            if (_path is not { } path || Seen.Count >= Limit || !Seen.Add(compact)) return;
            try { File.AppendAllText(path, compact + Environment.NewLine); }
            catch (IOException) { }
        }
    }
}
