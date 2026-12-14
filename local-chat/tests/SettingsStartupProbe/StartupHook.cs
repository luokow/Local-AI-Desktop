using System.Diagnostics;
using System.Reflection;
using System.Runtime.InteropServices;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Automation.Provider;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;

// Loaded only through DOTNET_STARTUP_HOOKS by run.py on a private desktop.
// It calls the production settings button through UIA, then waits for the same
// usable controls a person receives. The pulse is intentionally tiny and keeps
// one normal-priority callback in flight, so it observes UI queue gaps without
// adding a backlog that could suppress the application's low-priority work.
public static class StartupHook
{
    private static readonly Stopwatch Clock = new();
    private static readonly List<string> Log = new();
    private static readonly object Gate = new();
    private static string root = "";
    private static long lastPulseTicks;
    private static long pulseCount;
    private static double maxQueueMs;
    private static double maxGapMs;
    private static volatile bool monitoring;
    private const string InputSample = "Local中文编辑123";
    private static TextBox? editor;
    private static int typed;
    private static double lastEdit;
    private static double maxEditDelay;
    private static double Now => Clock.Elapsed.TotalMilliseconds;

    [DllImport("user32.dll")] private static extern bool IsWindowVisible(nint window);
    [DllImport("dwmapi.dll")] private static extern int DwmGetWindowAttribute(nint window, int attribute, out uint flags, int size);

    public static void Initialize()
    {
        root = Environment.GetEnvironmentVariable("LOCAL_AI_FRAME_TEST") ?? "";
        if (root.Length == 0 ||
            Environment.GetEnvironmentVariable("QWEN_LOCAL_CHAT_ROOT") != Path.Combine(root, "local-chat") ||
            Path.GetFileName(Environment.ProcessPath) != "QwenLocalChat.WinUI.exe") return;
        Clock.Start();
        new Thread(Observe) { IsBackground = true, Name = "SettingsStartupProbe" }.Start();
    }

    private static void Record(string line)
    {
        lock (Gate) Log.Add($"{Now:F1} {line}");
    }

    private static void Save(Exception? error = null)
    {
        lock (Gate)
        {
            if (error is not null) Log.Add($"error {error}");
            var target = Path.Combine(root, "report.txt");
            File.WriteAllLines(target + ".tmp", Log);
            File.Move(target + ".tmp", target, true);
        }
    }

    private static object? Field(object value, string name) => value.GetType().GetField(name, BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public)?.GetValue(value);
    private static T Get<T>(object value, string name) => Field(value, name) is T result ? result : throw new InvalidOperationException($"missing {name}");

    private static void Observe()
    {
        try
        {
            var app = Assembly.GetEntryAssembly()!.GetType("QwenLocalChat_WinUI.App")!;
            var queueProperty = app.GetProperty("DispatcherQueue")!;
            DispatcherQueue? queue = null;
            while (Now < 15000 && (queue = queueProperty.GetValue(null) as DispatcherQueue) is null) Thread.Sleep(3);
            if (queue is null) throw new TimeoutException("No dispatch queue");
            var handle = new TaskCompletionSource<nint>(TaskCreationOptions.RunContinuationsAsynchronously);
            queue.TryEnqueue(DispatcherQueuePriority.High, () =>
            {
                try { handle.TrySetResult((nint)app.GetProperty("WindowHandle")!.GetValue(null)!); }
                catch (Exception error) { handle.TrySetException(error); }
            });
            var hwnd = handle.Task.GetAwaiter().GetResult();
            while (Now < 15000 && (!IsWindowVisible(hwnd) || DwmGetWindowAttribute(hwnd, 14, out var flags, 4) != 0 || (flags & 1) != 0)) Thread.Sleep(2);
            if (Now >= 15000) throw new TimeoutException("Window was not presented");
            Record("window-presented");
            StartPulse(queue, app, Environment.GetEnvironmentVariable("SETTINGS_PROBE_TYPING") == "1");
            var delay = int.TryParse(Environment.GetEnvironmentVariable("SETTINGS_PROBE_DELAY_MS"), out var value) ? Math.Max(0, value) : 0;
            if (delay > 0) Thread.Sleep(delay);
            Record($"dispatch delay={delay}");
            queue.TryEnqueue(DispatcherQueuePriority.High, () => Run(app));
        }
        catch (Exception error) { Save(error); }
    }

    private static object MainPage(Type app)
    {
        var window = (Window)app.GetProperty("Window")!.GetValue(null)!;
        return ((Grid)window.Content).Children.OfType<Frame>().Single(frame => frame.Name == "RootFrame").Content!;
    }

    private static void StartPulse(DispatcherQueue queue, Type app, bool typing)
    {
        monitoring = true;
        lastPulseTicks = Stopwatch.GetTimestamp();
        var nextEdit = Now + 100;
        new Thread(() =>
        {
            while (monitoring)
            {
                var queuedAt = Stopwatch.GetTimestamp();
                var completion = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
                if (!queue.TryEnqueue(DispatcherQueuePriority.Normal, () =>
                {
                    try
                    {
                        if (!monitoring) return;
                        Pulse(queuedAt);
                        if (typing && typed < InputSample.Length && Now >= nextEdit)
                        {
                            editor ??= Get<TextBox>(MainPage(app), "InputBox");
                            maxEditDelay = Math.Max(maxEditDelay, Now - nextEdit);
                            editor.Text = InputSample[..++typed];
                            editor.Select(typed - 1, 1);
                            lastEdit = Now;
                            nextEdit = lastEdit + 65;
                        }
                    }
                    catch (Exception error) { monitoring = false; Save(error); }
                    finally { completion.TrySetResult(); }
                })) break;
                completion.Task.Wait();
                Thread.Sleep(16);
            }
        }) { IsBackground = true, Name = "SettingsStartupPulse" }.Start();
    }

    private static void Pulse(long queuedAt)
    {
        var at = Stopwatch.GetTimestamp();
        var queueMs = (at - queuedAt) * 1000d / Stopwatch.Frequency;
        var prior = Interlocked.Exchange(ref lastPulseTicks, at);
        var gapMs = (at - prior) * 1000d / Stopwatch.Frequency;
        pulseCount++;
        maxQueueMs = Math.Max(maxQueueMs, queueMs);
        maxGapMs = Math.Max(maxGapMs, gapMs);
        if (queueMs >= 20) Record($"stall queueMs={queueMs:F1}");
    }

    private static void SnapshotPulse(string label)
    {
        lock (Gate) Record($"pulse-{label} count={pulseCount} maxQueueMs={maxQueueMs:F1} maxGapMs={maxGapMs:F1}");
    }

    private static void Click(Button button)
    {
        var peer = FrameworkElementAutomationPeer.CreatePeerForElement(button);
        var invoke = peer as IInvokeProvider ?? (IInvokeProvider)peer.GetPattern(PatternInterface.Invoke);
        invoke.Invoke();
    }

    private static Task Render(Func<bool> check)
    {
        var result = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        void OnRendered(object? sender, object args)
        {
            try
            {
                if (!check()) return;
                CompositionTarget.Rendered -= OnRendered;
                result.TrySetResult();
            }
            catch (Exception error)
            {
                CompositionTarget.Rendered -= OnRendered;
                result.TrySetException(error);
            }
        }
        CompositionTarget.Rendered += OnRendered;
        return result.Task.WaitAsync(TimeSpan.FromSeconds(8));
    }

    private static async void Run(Type app)
    {
        try
        {
            Record("on-ui");
            monitoring = false;
            SnapshotPulse("before-click");
            var page = MainPage(app);
            var panel = Get<Control>(page, "SettingsPanel");
            if (panel.IsHitTestVisible || panel.IsEnabled || panel.Opacity != 0)
                throw new InvalidOperationException("Settings appeared before invocation");
            if (Environment.GetEnvironmentVariable("SETTINGS_PROBE_TYPING") == "1")
            {
                if (editor is null || !ReferenceEquals(editor, Field(page, "InputBox")) ||
                    editor.Text != InputSample || editor.SelectionStart != InputSample.Length - 1 ||
                    editor.SelectionLength != 1 || !ReferenceEquals(editor, FocusManager.GetFocusedElement(editor.XamlRoot)))
                    throw new InvalidOperationException("Text, selection or focus changed before opening settings");
                Record($"typing-ok edits={typed} maxEditDelayMs={maxEditDelay:F1} idleMs={Now - lastEdit:F1}");
            }
            var button = Get<Button>(page, "SettingsButton");
            var restored = Get<Task>(page, "_restoreSessions");
            var click = 0;
            button.Click += (_, _) => Record($"handler-end-{click}");
            for (click = 1; click <= 2; click++)
            {
                Record($"before-{click} history={restored.IsCompletedSuccessfully} settingsBuilt={Field(panel, "PanelShell") is not null} ready={Field(panel, "_contentReady")} part={Field(panel, "_nextPart")} enabled={button.IsEnabled}");
                var rendered = Render(() => panel.IsHitTestVisible && panel.IsEnabled &&
                    Field(panel, "TextModelProfileBox") is ComboBox { IsLoaded: true, ActualWidth: > 0, IsEnabled: true } &&
                    Field(panel, "CloseSettingsButton") is Button { IsLoaded: true, ActualHeight: > 0, IsEnabled: true });
                Record($"invoke-{click}");
                Click(button);
                Record($"sent-{click}");
                await rendered;
                Record($"rendered-{click}");
                await Task.Delay(400);
                var selector = Get<SelectorBar>(panel, "SettingsSectionSelector");
                var general = Get<SelectorBarItem>(panel, "GeneralSettingsSectionItem");
                var next = Render(() => selector.SelectedItem == general &&
                    Get<FrameworkElement>(panel, "StartupSettingsExpander") is { IsLoaded: true, ActualHeight: > 0 });
                Record($"general-{click}");
                selector.SelectedItem = general;
                await next;
                Record($"general-ready-{click}");
                await Task.Delay(200);
                Click(Get<Button>(panel, "CloseSettingsButton"));
                await Task.Delay(400);
                if (panel.IsHitTestVisible) throw new InvalidOperationException("settings did not close");
                Record($"closed-{click}");
            }
            SnapshotPulse("complete");
            monitoring = false;
            Save();
        }
        catch (Exception error)
        {
            monitoring = false;
            Save(error);
        }
    }
}
