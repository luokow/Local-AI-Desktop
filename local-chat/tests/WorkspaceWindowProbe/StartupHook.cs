// Only loaded by the isolated acceptance runner. No reference from the shipped app.
using System.Reflection;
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
    private static string? CapturedCopyText;
    private static int CapturedCopyCount;
    private static bool CopyCaptureInstalled;
    private static UIElement? PointerTraceRoot;
    private static readonly List<PointerTraceEntry> PointerTrace = [];
    private const int PointerTraceLimit = 12;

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
                try {
                    var window = app.GetProperty("Window")?.GetValue(null) as Window;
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
                    var root = (FrameworkElement)window!.Content;
                    visible = Enumerate(root).ToList();
                    if (action == "trace-pointer") {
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
                    else if (action == "workspace-shortcut-owners") {
                        var targets = new[] { "ChatModeTooltipTarget", "VideoModeTooltipTarget", "HanhuaModeTooltipTarget" };
                        var shortcuts = visible
                            .SelectMany(e => e.KeyboardAccelerators
                                .Where(k => k.Key is Windows.System.VirtualKey.Number1 or Windows.System.VirtualKey.Number2 or Windows.System.VirtualKey.Number3)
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
                        reply.SetResult(new { shortcuts, tips });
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
                        var hits = VisualTreeHelper.FindElementsInHostCoordinates(point, root)
                            .Take(12).Select(DescribeElement).ToArray();
                        reply.SetResult(new { x = point.X, y = point.Y, hits });
                    }
                    else if (action == "click-point") {
                        if (!TryReadPoint(value, out var point))
                            throw new ArgumentException("click-point requires value 'x,y' in root DIP coordinates");
                        var item = FindInteractiveAtPoint(root, point)
                            ?? throw new InvalidOperationException("No interactive control owns the requested point.");
                        ActivateInteractive(item, root, Id(item));
                        reply.SetResult(new { id = Id(item), x = point.X, y = point.Y });
                    }
                    else if (action == "click") {
                        var item = FindInteractive(visible, root, target!);
                        ActivateInteractive(item, root, target!);
                        reply.SetResult(true);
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
                    else if (action == "select-rich-range") {
                        if (string.IsNullOrWhiteSpace(value)) throw new ArgumentException("Expected a nonblank excerpt");
                        var rich = Enumerate(root).OfType<RichTextBlock>()
                            .First(b => b.IsTextSelectionEnabled && b.ActualHeight > 0 && b.ActualWidth > 0
                                && b.Blocks.OfType<Paragraph>().Any(p => p.Inlines.OfType<Run>()
                                    .Any(r => r.Text.Contains(value, StringComparison.Ordinal))));
                        if (target == "focus")
                            await Microsoft.UI.Xaml.Input.FocusManager.TryFocusAsync(rich, FocusState.Programmatic);
                        var run = rich.Blocks.OfType<Paragraph>().SelectMany(p => p.Inlines.OfType<Run>())
                            .First(r => r.Text.Contains(value, StringComparison.Ordinal));
                        var index = run.Text.IndexOf(value, StringComparison.Ordinal);
                        rich.Select(run.ContentStart.GetPositionAtOffset(index, LogicalDirection.Forward),
                            run.ContentStart.GetPositionAtOffset(index + value.Length, LogicalDirection.Backward));
                        reply.SetResult(new { selected = rich.SelectedText });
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
                    else if (action == "scroll-into-view") {
                        var item = visible.First(e => Id(e) == target);
                        item.StartBringIntoView(new BringIntoViewOptions {
                            AnimationDesired = false, VerticalAlignmentRatio = value == "center" ? .5 : 0 });
                        reply.SetResult(true);
                    }
                    else if (action == "artwork-state") {
                        var images = visible.OfType<Microsoft.UI.Xaml.Controls.Image>();
                        var backdrop = images.FirstOrDefault(image => Id(image) == "WorkspaceBackdrop");
                        var header = images.FirstOrDefault(image => Id(image) == "ChapterImage");
                        static string? Asset(Microsoft.UI.Xaml.Controls.Image? image)
                            => (image?.Source as Microsoft.UI.Xaml.Media.Imaging.BitmapImage)?.UriSource?.ToString();
                        reply.SetResult(new { backdrop = Asset(backdrop), opacity = backdrop?.Opacity ?? 0, header = Asset(header) });
                    }
                    else if (action == "header-baselines") {
                        var title = visible.OfType<Microsoft.UI.Xaml.Controls.TextBlock>()
                            .FirstOrDefault(text => Id(text) == "WorkspaceTitle")
                            ?? throw new InvalidOperationException("WorkspaceTitle is not visible.");
                        var separator = visible.OfType<Microsoft.UI.Xaml.Controls.TextBlock>()
                            .FirstOrDefault(text => Id(text) == "WorkspaceSeparator")
                            ?? (VisualTreeHelper.GetParent(title) is DependencyObject crumb
                                ? Enumerate(crumb).OfType<Microsoft.UI.Xaml.Controls.TextBlock>()
                                    .FirstOrDefault(text => text.Text == "/")
                                : null)
                            ?? throw new InvalidOperationException("WorkspaceSeparator is not visible.");
                        var picker = visible.OfType<Microsoft.UI.Xaml.Controls.ComboBox>()
                            .FirstOrDefault(combo => Id(combo) is "SessionPicker" or "VideoSessionPicker" or "HanhuaSessionPicker")
                            ?? throw new InvalidOperationException("No visible workspace session picker.");
                        var selectedTitle = picker.SelectedItem?.GetType().GetProperty("Title")?.GetValue(picker.SelectedItem)?.ToString();
                        var selection = Enumerate(picker).OfType<Microsoft.UI.Xaml.Controls.TextBlock>()
                            .Where(text => text.ActualHeight > 0 && !string.IsNullOrEmpty(text.Text))
                            .FirstOrDefault(text => string.Equals(text.Text, selectedTitle, StringComparison.Ordinal))
                            ?? throw new InvalidOperationException("The visible picker selection text was not found.");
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
                        reply.SetResult(new {
                            title = Baseline(title),
                            separator = Baseline(separator),
                            selection = Baseline(selection),
                            typography = new {
                                title = Typography(title),
                                separator = Typography(separator),
                                selection = Typography(selection)
                            }
                        });
                    }
                    else if (action == "rects") {
                        var bounds = new Dictionary<string, object>();
                        var candidates = new Dictionary<string, (FrameworkElement element, double visibleArea)>();
                        foreach (var e in visible) {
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
                            bounds[name] = new { x = p.X, y = p.Y, w = e.ActualWidth, h = e.ActualHeight };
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
                            Microsoft.UI.Xaml.Controls.ComboBox combo => new {
                                control = "ComboBox", enabled = combo.IsEnabled, expanded = combo.IsDropDownOpen, accessibleName
                            },
                            Microsoft.UI.Xaml.Controls.MenuFlyoutItem menuItem => new {
                                control = "MenuFlyoutItem", enabled = menuItem.IsEnabled, accessibleName, label = menuItem.Text
                            },
                            Microsoft.UI.Xaml.Controls.TextBlock textBlock => new {
                                control = "TextBlock",
                                visible = textBlock.ActualWidth > 0 && textBlock.ActualHeight > 0,
                                text = textBlock.Text, accessibleName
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
                    else if (action == "set") {
                        var item = FindInteractive(visible, root, target!);
                        switch (item)
                        {
                            case Microsoft.UI.Xaml.Controls.TextBox box: box.Text = value ?? ""; break;
                            case Microsoft.UI.Xaml.Controls.NumberBox number:
                                number.Value = double.Parse(value!, System.Globalization.CultureInfo.InvariantCulture); break;
                            case Microsoft.UI.Xaml.Controls.Slider slider:
                                slider.Value = double.Parse(value!, System.Globalization.CultureInfo.InvariantCulture); break;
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
                        Microsoft.UI.Xaml.Controls.ComboBoxItem? selected = null;
                        for (var attempt = 0; attempt < 50 && selected is null; attempt++)
                        {
                            selected = VisualTreeHelper.GetOpenPopupsForXamlRoot(root.XamlRoot)
                                .Where(popup => popup.Child is not null)
                                .SelectMany(popup => Enumerate(popup.Child!))
                                .OfType<Microsoft.UI.Xaml.Controls.ComboBoxItem>()
                                .FirstOrDefault(item => picker.Items.Contains(item)
                                    && string.Equals(SelectionKey(item), value, StringComparison.Ordinal));
                            if (selected is null) await Task.Delay(20);
                        }
                        if (selected is null)
                            throw new InvalidOperationException($"Popup item {value} did not open for {target}");
                        var selectedIndex = picker.Items.IndexOf(selected);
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
                            selected = SelectionKey(selected),
                            route = "uia-popup-selection-item",
                            closedBySelection,
                            forcedTestCollapse = !closedBySelection
                        });
                    }
                    else if (action is "expand" or "collapse") {
                        var item = visible.First(e => Id(e) == target);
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
                            modes = new[] { Mode("ChatModeItem"), Mode("VideoModeItem"), Mode("HanhuaModeItem") },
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
                        var item = InteractiveElements(visible, root).OfType<Microsoft.UI.Xaml.Controls.Primitives.Selector>()
                            .First(e => Id(e) == target);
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
                    else if (action == "video-position") {
                        var preview = visible.OfType<Microsoft.UI.Xaml.Controls.MediaPlayerElement>().First(e => Id(e) == target);
                        var session = preview.MediaPlayer!.PlaybackSession;
                        reply.SetResult(new { seconds = session.Position.TotalSeconds,
                            state = session.PlaybackState.ToString(), duration = session.NaturalDuration.TotalSeconds });
                    }
                    else if (action == "video-review") {
                        var dialog = InteractiveElements(visible,root).OfType<ContentDialog>()
                            .FirstOrDefault(e=>Id(e)=="VideoReviewDialog");
                        var points = dialog == null ? [] : Enumerate(dialog).OfType<Button>()
                            .Where(e=>Id(e)?.StartsWith("VideoReviewPoint")==true)
                            .Select(e=>new { id=Id(e), name=Microsoft.UI.Xaml.Automation.AutomationProperties.GetName(e) }).ToArray();
                        reply.SetResult(new { open=dialog!=null, title=dialog?.Title?.ToString(), points });
                    }
                    else if (action == "video-pause-at") {
                        var preview = visible.OfType<Microsoft.UI.Xaml.Controls.MediaPlayerElement>()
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
                        var preview = visible.OfType<Microsoft.UI.Xaml.Controls.MediaPlayerElement>()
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
                    else if (action is "capture" or "capture-element" or "capture-dialog") {
                        // On a private desktop PrintWindow can return only the border or a
                        // previous dialog. Render the actual XAML element read by this probe.
                        FrameworkElement surface = action switch {
                            "capture-element" => FindInteractive(visible, root, target!),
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
                        if (action == "capture" || (action == "capture-dialog" && target != "details")) reply.SetResult(true);
                        else reply.SetResult(new { width = surface.ActualWidth, height = surface.ActualHeight,
                            title = (surface as ContentDialog)?.Title?.ToString() });
                    } else throw new ArgumentException(action);
                }
                catch (Exception e)
                {
                    reply.SetResult(new {
                        error = e.ToString(), target,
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
        var text = EnumerateAll(child).OfType<TextBlock>()
            .Where(block => block.ActualWidth > 0 && block.ActualHeight > 0)
            .Select(block => block.Text)
            .Where(value => !string.IsNullOrWhiteSpace(value))
            .Distinct()
            .ToArray();
        return new {
            isOpen = popup.IsOpen,
            childType = child.GetType().Name,
            tooltipIsOpen = tooltip?.IsOpen,
            tooltipContent = tooltip?.Content as string,
            text
        };
    }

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
            stack = error.StackTrace
        });
        lock (Gate)
        {
            if (_path is not { } path || Seen.Count >= Limit || !Seen.Add(compact)) return;
            try { File.AppendAllText(path, compact + Environment.NewLine); }
            catch (IOException) { }
        }
    }
}
