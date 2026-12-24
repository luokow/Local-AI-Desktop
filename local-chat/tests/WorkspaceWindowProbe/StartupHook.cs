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
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using Windows.Foundation;
using Windows.Storage.Streams;
using Windows.Graphics.Imaging;

public static class StartupHook
{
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
                    if (action == "workspace-ready")
                    {
                        var loaded = window?.Content is FrameworkElement { XamlRoot: not null } content
                            && Enumerate(content).Any(e => Id(e) == "SettingsButton" && e.IsLoaded);
                        reply.SetResult(new { loaded });
                        return;
                    }
                    var root = (FrameworkElement)window!.Content;
                    visible = Enumerate(root).ToList();
                    if (action == "click") {
                        var item = InteractiveElements(visible, root).First(e => Id(e) == target);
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
                        else if (peer?.GetPattern(PatternInterface.SelectionItem) is ISelectionItemProvider sel) sel.Select();
                        else throw new InvalidOperationException($"No activation pattern for {target}");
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
                        var dialog = dialogs.FirstOrDefault(d => !string.IsNullOrEmpty(d.PrimaryButtonText))
                            ?? throw new InvalidOperationException("Expected a visible confirmation dialog.");
                        var label = target switch {
                            "primary" => dialog.PrimaryButtonText,
                            "cancel" => dialog.CloseButtonText,
                            _ => throw new ArgumentException(target)
                        };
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
                        foreach (var e in visible) {
                            string name = Id(e);
                            if (name.Length == 0 || e.ActualWidth <= 0 || e.ActualHeight <= 0) continue;
                            var p = e.TransformToVisual(root).TransformPoint(new Point(0,0));
                            bounds.TryAdd(name, new { x = p.X, y = p.Y, w = e.ActualWidth, h = e.ActualHeight });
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
                        var item = InteractiveElements(visible, root).First(e => Id(e) == target);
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
                    else if (action == "info") {
                        var item = InteractiveElements(visible, root).First(e => Id(e) == target);
                        var accessibleName = AutomationProperties.GetName(item);
                        object details = item switch
                        {
                            Microsoft.UI.Xaml.Controls.TextBox textBox => new {
                                control = "TextBox", readOnly = textBox.IsReadOnly,
                                acceptsReturn = textBox.AcceptsReturn, enabled = textBox.IsEnabled,
                                accessibleName
                            },
                            Microsoft.UI.Xaml.Controls.Button button => new {
                                control = "Button", enabled = button.IsEnabled, accessibleName, label = button.Content?.ToString(),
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
                                control = "TextBlock", accessibleName
                            },
                            Microsoft.UI.Xaml.Controls.Control control => new {
                                control = control.GetType().Name, enabled = control.IsEnabled, accessibleName
                            },
                            _ => new { control = item.GetType().Name, accessibleName }
                        };
                        reply.SetResult(details);
                    }
                    else if (action == "set") {
                        var item = InteractiveElements(visible, root).First(e => Id(e) == target);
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
                    else if (action == "selected") {
                        var item = visible.OfType<Microsoft.UI.Xaml.Controls.Primitives.Selector>()
                            .First(e => Id(e) == target);
                        var selected = item.SelectedItem;
                        var title = selected?.GetType().GetProperty("Title")?.GetValue(selected)?.ToString()
                            ?? selected?.ToString();
                        var id = selected is null ? null : SelectionKey(selected);
                        reply.SetResult(new { selected = title, id });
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
                            advanced = after > before
                        });
                    }
                    else if (action == "capture") {
                        var frame = new RenderTargetBitmap();
                        await frame.RenderAsync(root);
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
                        reply.SetResult(true);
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
