using System.Diagnostics;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Runtime.CompilerServices;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Input;

// Private desktop probe loaded through DOTNET_STARTUP_HOOKS. It never ships with the client.
public static class StartupHook
{
    private const int PollMilliseconds = 5;
    private const int TimeoutMilliseconds = 15_000;
    private const int SettleMilliseconds = 350;
    private static readonly Stopwatch Clock = new();
    private static readonly object Gate = new();
    private static readonly List<string> Trace = [];
    private static string? _rootDirectory;
    private static uint _threadId;
    private static string _expectedPage = "chat";
    private static string? _injectText;
    private static string? _earlyInputText;
    private static FrameworkElement? _root;
    private static FrameworkElement? _main;
    private static ListView? _modeSelector;
    private static TextBox? _input;
    private static bool _windowVisible;
    private static volatile bool _windowPresented;
    private static bool _firstWorkspaceFrame;
    private static bool _firstEditableFrame;
    private static bool _ready;
    private static bool _injected;
    private static TextBox? _earlyInput;
    private static int _earlyInputIdentity;
    private static int _earlySelectionStart;
    private static int _earlySelectionLength;
    private static bool _earlyInputInjected;
    private static bool _earlyInputPreserved;
    private static long _readyAt;

    [DllImport("kernel32.dll")] private static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] [return: MarshalAs(UnmanagedType.Bool)] private static extern bool IsWindowVisible(nint hwnd);
    private delegate bool EnumWindowProc(nint hwnd, nint state);
    [DllImport("user32.dll")] [return: MarshalAs(UnmanagedType.Bool)] private static extern bool EnumThreadWindows(uint threadId, EnumWindowProc callback, nint state);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetClassNameW(nint hwnd, StringBuilder text, int maxCount);
    [DllImport("dwmapi.dll")] private static extern int DwmGetWindowAttribute(nint hwnd, int attribute, out uint value, int size);

    public static void Initialize()
    {
        var root = Environment.GetEnvironmentVariable("LOCAL_AI_FRAME_TEST");
        if (root is null || Environment.GetEnvironmentVariable("QWEN_LOCAL_CHAT_ROOT") != Path.Combine(root, "local-chat")
            || !string.Equals(Path.GetFileName(Environment.ProcessPath), "QwenLocalChat.WinUI.exe", StringComparison.OrdinalIgnoreCase)) return;
        _rootDirectory = root;
        _threadId = GetCurrentThreadId();
        _expectedPage = Environment.GetEnvironmentVariable("LOCAL_AI_EXPECTED_STARTUP_PAGE") ?? "chat";
        _injectText = Environment.GetEnvironmentVariable("LOCAL_AI_STARTUP_INJECT_TEXT");
        _earlyInputText = Environment.GetEnvironmentVariable("LOCAL_AI_EARLY_INPUT");
        Clock.Start();
        new Thread(Probe) { IsBackground = true, Name = "Local AI startup workspace probe" }.Start();
    }

    private static void Probe()
    {
        try
        {
            var app = Assembly.GetEntryAssembly()?.GetType("QwenLocalChat_WinUI.App") ?? throw new InvalidOperationException("App type unavailable.");
            var queue = app.GetProperty("DispatcherQueue") ?? throw new InvalidOperationException("Dispatcher unavailable.");
            nint hwnd = nint.Zero;
            var attached = false;
            while (Clock.ElapsedMilliseconds < TimeoutMilliseconds)
            {
                if (hwnd == nint.Zero) hwnd = FindWindow();
                if (!_windowVisible && hwnd != nint.Zero && IsWindowVisible(hwnd)) { _windowVisible = true; Add("window-visible"); }
                if (!_windowPresented && hwnd != nint.Zero && IsWindowVisible(hwnd) && !IsApplicationCloaked(hwnd))
                {
                    _windowPresented = true;
                    Add("window-presented");
                    // Input can be dispatched between frames. Don't require a second
                    // rendered frame to deliver the first keystroke to the editor.
                    if (!string.IsNullOrEmpty(_earlyInputText) && queue.GetValue(null) is DispatcherQueue inputQueue)
                        inputQueue.TryEnqueue(DispatcherQueuePriority.High, () =>
                        {
                            try
                            {
                                Resolve();
                                Add($"input-dispatched pending={StartupChromePending()} tools={FieldState("ChatComposerTools")}");
                                TryExerciseEarlyInput();
                            }
                            catch (Exception error) { WriteFailure(error); }
                        });
                }
                if (!attached && hwnd != nint.Zero && queue.GetValue(null) is DispatcherQueue dispatcher)
                    attached = dispatcher.TryEnqueue(DispatcherQueuePriority.High, () => Attach(app, dispatcher));
                if (_readyAt > 0 && Clock.ElapsedMilliseconds - _readyAt >= SettleMilliseconds) break;
                Thread.Sleep(PollMilliseconds);
            }
            if (_readyAt == 0) Add("timeout");
            WriteTrace();
        }
        catch (Exception error) { WriteFailure(error); }
    }

    private static nint FindWindow()
    {
        nint found = nint.Zero;
        EnumThreadWindows(_threadId, (hwnd, _) =>
        {
            var name = new StringBuilder(128);
            GetClassNameW(hwnd, name, name.Capacity);
            if (name.ToString() != "WinUIDesktopWin32WindowClass") return true;
            found = hwnd;
            return false;
        }, nint.Zero);
        return found;
    }

    private static bool IsApplicationCloaked(nint hwnd)
    {
        const int DwmCloaked = 14;
        const uint DwmCloakedApp = 1;
        return DwmGetWindowAttribute(hwnd, DwmCloaked, out var flags, sizeof(uint)) != 0 || (flags & DwmCloakedApp) != 0;
    }

    private static void Attach(Type app, DispatcherQueue dispatcher)
    {
        try
        {
            _root = app.GetProperty("Window")?.GetValue(null) is Window { Content: FrameworkElement root } ? root
                : throw new InvalidOperationException("Main window root unavailable.");
            CompositionTarget.Rendered += OnRendered;
            _ = Task.Run(() => ServeRequests(app, dispatcher));
        }
        catch (Exception error) { WriteFailure(error); }
    }

    // UI assertions begin only after a compositor frame was rendered.
    private static void OnRendered(object? sender, object args)
    {
        try
        {
            if (_root is null) return;
            if (_readyAt > 0)
            {
                // A complete workspace can already be ready while DWM still
                // hides it. Check the first edit on the next rendered frame.
                TryExerciseEarlyInput();
                return;
            }
            Resolve();
            if (!_firstEditableFrame && _expectedPage == "chat"
                && _input is { IsEnabled: true, IsReadOnly: false } editor && IsPaintable(editor)
                && editor.XamlRoot is { } inputRoot && ReferenceEquals(FocusManager.GetFocusedElement(inputRoot), editor))
            {
                _firstEditableFrame = true;
                Add($"chat-input-focused restoreSessions={RestoreSessionsState()}");
            }
            if (!_injected && !string.IsNullOrEmpty(_injectText) && _input is { IsEnabled: true } pendingInput
                && IsPaintable(pendingInput) && !RestoreSessionsCompleted())
            {
                pendingInput.Text = _injectText;
                _injected = true;
                Add($"input-injected-during-restore focused={ReferenceEquals(FocusManager.GetFocusedElement(_root!.XamlRoot), pendingInput)} readOnly={pendingInput.IsReadOnly}");
            }
            TryExerciseEarlyInput();
            if (HasVisibleStartupSurface())
            {
                Add("startup-animation-present");
                _readyAt = Clock.ElapsedMilliseconds;
                return;
            }
            if (_main is not null && IsPaintable(_main) && !_firstWorkspaceFrame)
            {
                _firstWorkspaceFrame = true;
                Add($"workspace-first-rendered selected={SelectedName()} video={FieldState("VideoPanel")} hanhua={FieldState("HanhuaPanel")} panelShell={PanelShellState()} expandedEditor={FieldState("ExpandedEditorText")} restoreSessions={RestoreSessionsState()} pending={StartupChromePending()} tools={FieldState("ChatComposerTools")} {InputBounds()}");
                if (_expectedPage == "chat" && !CompleteChatShell())
                {
                    Add("partial-workspace");
                    _readyAt = Clock.ElapsedMilliseconds;
                    return;
                }
                if (!WorkspaceFieldsMatchExpected() || Field("ExpandedEditorText") is not null)
                {
                    Add("legacy-eager-content");
                    _readyAt = Clock.ElapsedMilliseconds;
                    return;
                }
            }
            if (_windowVisible && _main is not null && IsPaintable(_main) && WorkspaceMatchesExpected() && WorkspaceSurfaceReady())
            {
                _ready = true;
                _readyAt = Clock.ElapsedMilliseconds;
                Add($"workspace-ready expected={_expectedPage} selected={SelectedName()} input={InputState()} video={FieldState("VideoPanel")} hanhua={FieldState("HanhuaPanel")} panelShell={PanelShellState()} restoreSessions={RestoreSessionsState()} {InputBounds()}");
            }
        }
        catch (Exception error) { WriteFailure(error); }
    }

    private static void Resolve()
    {
        if (_root is not Grid grid) return;
        _main ??= grid.Children.OfType<Frame>().FirstOrDefault(frame => frame.Name == "RootFrame")?.Content as FrameworkElement;
        if (_main is null) return;
        _modeSelector ??= Field("ModeSelector") as ListView;
        _input ??= Field("InputBox") as TextBox;
    }

    private static bool WorkspaceSurfaceReady()
    {
        return _expectedPage switch
        {
            "video" => VisibleField("VideoPanel") && VisibleNamed("VideoPromptInput") && WorkspaceFieldsMatchExpected() && RestoreSessionsCompleted(),
            "hanhua" => VisibleField("HanhuaPanel") && VisibleNamed("HanhuaPickFolderSurface") && WorkspaceFieldsMatchExpected() && RestoreSessionsCompleted(),
            _ => _input is { IsEnabled: true, IsReadOnly: false } input && IsPaintable(input)
                && WorkspaceFieldsMatchExpected() && RestoreSessionsCompleted(),
        };
    }

    private static bool WorkspaceFieldsMatchExpected() => _expectedPage switch
    {
        "video" => Field("VideoPanel") is not null && Field("HanhuaPanel") is null && PanelShellState() == "absent",
        "hanhua" => Field("VideoPanel") is null && Field("HanhuaPanel") is not null && PanelShellState() == "absent",
        _ => Field("VideoPanel") is null && Field("HanhuaPanel") is null && PanelShellState() == "absent",
    };

    private static bool WorkspaceMatchesExpected() => SelectedName() == (_expectedPage switch
    {
        "video" => "VideoModeItem",
        "hanhua" => "HanhuaModeItem",
        _ => "ChatModeItem",
    });

    private static string SelectedName() => _modeSelector?.SelectedItem is FrameworkElement item ? item.Name : "none";
    private static string InputState() => _input is { } input ? $"loaded={input.IsLoaded} enabled={input.IsEnabled} textLength={input.Text.Length}" : "absent";
    private static bool CompleteChatShell() => VisibleField("ModeToolbar") && VisibleField("ChatComposerTools")
        && VisibleField("ChatSubmitActions") && VisibleField("SettingsButton");
    private static bool StartupChromePending() => _expectedPage == "chat" && !CompleteChatShell();
    private static string InputBounds()
    {
        if (_input is not { IsLoaded: true } input || !IsPaintable(input)) return "";
        var p = input.TransformToVisual(_root).TransformPoint(new Windows.Foundation.Point(0, 0));
        return $"bounds={p.X:F1},{p.Y:F1},{input.ActualWidth:F1},{input.ActualHeight:F1}";
    }
    private static void TryExerciseEarlyInput()
    {
        if (string.IsNullOrEmpty(_earlyInputText) || _expectedPage != "chat" || _input is null || !_windowPresented) return;
        if (!_earlyInputInjected)
        {
            if (!CompleteChatShell() || !_input.IsEnabled || _input.IsReadOnly || !IsPaintable(_input)
                || _input.XamlRoot is not { } root || !ReferenceEquals(FocusManager.GetFocusedElement(root), _input)) return;
            _earlyInput = _input;
            _earlyInputIdentity = RuntimeHelpers.GetHashCode(_input);
            _input.Text = _earlyInputText;
            _earlySelectionStart = Math.Min(1, _input.Text.Length);
            _earlySelectionLength = Math.Min(2, _input.Text.Length - _earlySelectionStart);
            _input.SelectionStart = _earlySelectionStart;
            _input.SelectionLength = _earlySelectionLength;
            _earlyInputInjected = true;
            Add($"early-input-injected identity={_earlyInputIdentity} selection={_earlySelectionStart},{_earlySelectionLength}");
            return;
        }
        if (_earlyInputPreserved || StartupChromePending()) return;
        var focused = _input.XamlRoot is { } inputRoot && ReferenceEquals(FocusManager.GetFocusedElement(inputRoot), _input);
        var intact = ReferenceEquals(_earlyInput, Field("InputBox")) && ReferenceEquals(_earlyInput, _input)
            && Field("ChatComposerTools") is not null
            && RuntimeHelpers.GetHashCode(_input) == _earlyInputIdentity
            && _input.Text == _earlyInputText
            && _input.SelectionStart == _earlySelectionStart
            && _input.SelectionLength == _earlySelectionLength
            && focused;
        if (!intact) throw new InvalidOperationException("The first chat edit changed after the workspace became visible.");
        _earlyInputPreserved = true;
        Add($"early-input-preserved identity={_earlyInputIdentity} selection={_earlySelectionStart},{_earlySelectionLength}");
    }
    private static object? Field(string name) => _main?.GetType().GetField(name, BindingFlags.Instance | BindingFlags.NonPublic)?.GetValue(_main);
    private static string FieldState(string name) => Field(name) is null ? "absent" : "present";
    private static bool VisibleField(string name) => Field(name) is FrameworkElement element && IsPaintable(element);
    private static bool VisibleNamed(string name) => _main is not null && Descendants(_main).Any(element => element.Name == name && IsPaintable(element));
    private static string PanelShellState()
    {
        var settings = Field("SettingsPanel");
        return settings?.GetType().GetField("PanelShell", BindingFlags.Instance | BindingFlags.NonPublic)?.GetValue(settings) is null ? "absent" : "present";
    }
    private static bool RestoreSessionsCompleted()
        => Field("_restoreSessions") is Task { IsCompletedSuccessfully: true };
    private static string RestoreSessionsState() => RestoreSessionsCompleted() ? "completed" : "pending-or-absent";
    private static bool HasVisibleStartupSurface() => _root is Grid grid
        && grid.Children.OfType<FrameworkElement>().Any(element => element.Name == "StartupSurface" && IsPaintable(element));

    private static void ServeRequests(Type app, DispatcherQueue dispatcher)
    {
        if (_rootDirectory is null) return;
        var request = Path.Combine(_rootDirectory, "startup-request.json");
        var reply = Path.Combine(_rootDirectory, "startup-reply.json");
        while (Clock.ElapsedMilliseconds < TimeoutMilliseconds + 10_000)
        {
            try
            {
                if (!File.Exists(request)) { Thread.Sleep(15); continue; }
                using var document = JsonDocument.Parse(File.ReadAllText(request));
                File.Delete(request);
                var action = document.RootElement.GetProperty("action").GetString() ?? "";
                var value = document.RootElement.TryGetProperty("value", out var supplied) ? supplied.GetString() : null;
                var done = new TaskCompletionSource<object>(TaskCreationOptions.RunContinuationsAsynchronously);
                if (!dispatcher.TryEnqueue(() =>
                {
                    try { done.SetResult(HandleRequest(action, value)); }
                    catch (Exception error) { done.SetException(error); }
                })) throw new InvalidOperationException("Could not enqueue request.");
                var result = done.Task.GetAwaiter().GetResult();
                File.WriteAllText(reply + ".tmp", JsonSerializer.Serialize(result));
                File.Move(reply + ".tmp", reply, overwrite: true);
            }
            catch (Exception error) { File.WriteAllText(reply, JsonSerializer.Serialize(new { error = error.Message })); }
        }
    }

    private static object HandleRequest(string action, string? value)
    {
        Resolve();
        return action switch
        {
            "snapshot" => Snapshot(),
            "set-input" => SetInput(value ?? string.Empty),
            "persist" => Persist(),
            "activate-session" => ActivateSession(value ?? throw new InvalidOperationException("A session id is required.")),
            _ => throw new InvalidOperationException($"Unknown startup probe request: {action}"),
        };
    }

    private static object Snapshot() => new
    {
        selected = SelectedName(),
        input = _input is null ? null : new { text = _input.Text, loaded = _input.IsLoaded, enabled = _input.IsEnabled, readOnly = _input.IsReadOnly,
            focused = _root?.XamlRoot is { } xamlRoot && ReferenceEquals(FocusManager.GetFocusedElement(xamlRoot), _input) },
        video = FieldState("VideoPanel"), hanhua = FieldState("HanhuaPanel"), panelShell = PanelShellState(), startupChromePending = StartupChromePending(), earlyInputInjected = _earlyInputInjected, earlyInputPreserved = _earlyInputPreserved, restoreSessions = RestoreSessionsState(), sessions = SessionStates(), ready = _ready
    };

    private static object SetInput(string text)
    {
        if (_input is null || !_input.IsLoaded || !_input.IsEnabled) throw new InvalidOperationException("Chat input was not ready.");
        _input.Focus(FocusState.Programmatic);
        _input.Text = text;
        return Snapshot();
    }

    private static object Persist()
    {
        var flags = BindingFlags.Instance | BindingFlags.NonPublic;
        _main?.GetType().GetMethod("CaptureActiveSession", flags)?.Invoke(_main, []);
        _main?.GetType().GetMethod("PersistSessions", flags)?.Invoke(_main, []);
        return Snapshot();
    }

    private static object ActivateSession(string id)
    {
        var workspace = Field("_sessions") ?? throw new InvalidOperationException("Conversation workspace unavailable.");
        var sessionType = workspace.GetType().GetMethod("Find")?.ReturnType ?? throw new InvalidOperationException("Conversation session type unavailable.");
        var capture = Delegate.CreateDelegate(typeof(Action<>).MakeGenericType(sessionType), _main!, "CaptureIntoSession", true);
        var arguments = new object?[] { id, capture, null };
        if (workspace.GetType().GetMethod("TryActivate")?.Invoke(workspace, arguments) is not true || arguments[2] is null)
            throw new InvalidOperationException($"Could not activate session {id}.");
        _main!.GetType().GetMethod("ApplySessionToUi", BindingFlags.Instance | BindingFlags.NonPublic)?.Invoke(_main, [arguments[2]]);
        _main.GetType().GetMethod("RefreshSessionPicker", BindingFlags.Instance | BindingFlags.NonPublic)?.Invoke(_main, []);
        return Snapshot();
    }

    private static object[] SessionStates()
    {
        var workspace = Field("_sessions");
        if (workspace?.GetType().GetProperty("Sessions")?.GetValue(workspace) is not System.Collections.IEnumerable sessions) return [];
        var rows = new List<object>();
        foreach (var session in sessions)
        {
            if (session is null) continue;
            var type = session.GetType();
            var transcript = type.GetProperty("Transcript")?.GetValue(session) as System.Collections.ICollection;
            rows.Add(new {
                id = type.GetProperty("Id")?.GetValue(session)?.ToString(),
                draft = type.GetProperty("DraftInput")?.GetValue(session)?.ToString(),
                transcriptCount = transcript?.Count ?? 0,
            });
        }
        return rows.ToArray();
    }

    private static bool IsPaintable(FrameworkElement element) => element.IsLoaded && element.ActualWidth > 0 && element.ActualHeight > 0
        && element.Visibility == Visibility.Visible && element.Opacity > 0.01;
    private static IEnumerable<FrameworkElement> Descendants(DependencyObject node)
    {
        if (node is FrameworkElement element) yield return element;
        for (var index = 0; index < VisualTreeHelper.GetChildrenCount(node); index++)
            foreach (var descendant in Descendants(VisualTreeHelper.GetChild(node, index))) yield return descendant;
    }
    private static void Add(string entry) { lock (Gate) Trace.Add($"{Clock.Elapsed.TotalMilliseconds:F1} {entry}"); }
    private static void WriteTrace()
    {
        if (_rootDirectory is null) return;
        lock (Gate)
        {
            // Publish only the completed trace. The runner polls for its name.
            var path = Path.Combine(_rootDirectory, "startup-timing.txt");
            File.WriteAllLines(path + ".tmp", Trace);
            File.Move(path + ".tmp", path, overwrite: true);
        }
    }
    private static void WriteFailure(Exception error) { if (_rootDirectory is not null) File.WriteAllText(Path.Combine(_rootDirectory, "startup-timing-failure.txt"), error.ToString()); }
}
