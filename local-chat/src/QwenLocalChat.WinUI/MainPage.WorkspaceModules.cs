using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;
using Windows.Foundation;
using Windows.System;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private bool _reorderingModes;
    private WorkspaceNavigation NavigationOptions => _reading.Workspaces.Navigation;

    private ListViewItem WorkspaceItem(string key) => key switch
    {
        "chat" => ChatModeItem, "video" => VideoModeItem, "hanhua" => HanhuaModeItem, "image" => ImageDockButton,
        _ => throw new ArgumentOutOfRangeException(nameof(key))
    };

    private static string WorkspaceDefaultName(string key) => key switch
    {
        "chat" => UiLanguage.Pick("对话", "Chat"),
        "video" => UiLanguage.Pick("视频", "Video"),
        "hanhua" => UiLanguage.Pick("汉化", "Translation"),
        "image" => UiLanguage.Pick("生图", "Images"),
        _ => throw new ArgumentOutOfRangeException(nameof(key))
    };

    private string WorkspaceName(string key)
    {
        if (NavigationOptions.Alias(key) is { } alias) return alias;
        // A saved alias can match a newer (or newly localized) default.
        string name = WorkspaceDefaultName(key);
        var aliases = NavigationOptions.Keys().Select(NavigationOptions.Alias).ToArray();
        if (!aliases.Contains(name, StringComparer.OrdinalIgnoreCase)) return name;
        var qualified = UiLanguage.Pick(name + "工作区", name + " workspace");
        return aliases.Contains(qualified, StringComparer.OrdinalIgnoreCase) ? name + " (2)" : qualified;
    }

    private void ConnectWorkspaceNavigation()
    {
        _modeHold.Tick += ModeHeld;
        ModeSelector.Unloaded += (_, _) => CancelModePress();
        ModeSelector.SizeChanged += (_, _) => CancelModePress();
        PreviewKeyDown += (_, args) =>
        {
            if (_pressedMode is null || args.Key != VirtualKey.Escape) return;
            CancelModePress();
            args.Handled = true;
        };
        foreach (string key in NavigationOptions.Keys())
        {
            var item = WorkspaceItem(key);
            var menu = new MenuFlyout();
            void Add(string id, string name, RoutedEventHandler action)
            {
                var entry = new MenuFlyoutItem { Text = name };
                AutomationProperties.SetAutomationId(entry, AutomationProperties.GetAutomationId(item) + id);
                entry.Click += action;
                menu.Items.Add(entry);
            }
            Add("Rename", UiLanguage.Pick("重命名…", "Rename…"), async (_, _) => await RenameWorkspaceAsync(key));
            Add("Earlier", UiLanguage.Pick("前移", "Move earlier"), (_, _) => StepWorkspace(key, -1));
            Add("Later", UiLanguage.Pick("后移", "Move later"), (_, _) => StepWorkspace(key, 1));
            menu.Items.Add(new MenuFlyoutSeparator());
            Add("ResetName", UiLanguage.Pick("恢复默认名称", "Restore default name"),
                (_, _) => SaveNavigation(NavigationOptions.Rename(key, null)));
            Add("ResetOrder", UiLanguage.Pick("恢复默认顺序", "Restore default order"),
                (_, _) => SaveNavigation(NavigationOptions.ResetOrder()));
            menu.Opening += (_, _) =>
            {
                var keys = VisibleWorkspaceKeys();
                int index = Array.IndexOf(keys, key);
                menu.Items[1].IsEnabled = index > 0;
                menu.Items[2].IsEnabled = index >= 0 && index + 1 < keys.Length;
                menu.Items[4].IsEnabled = NavigationOptions.Alias(key) != null;
                menu.Items[5].IsEnabled = NavigationOptions != NavigationOptions.ResetOrder();
            };
            item.ContextFlyout = menu;
            item.IsHoldingEnabled = false;
            item.KeyDown += async (_, args) =>
            {
                if (args.Key != VirtualKey.F2 || _disposed) return;
                args.Handled = true;
                await RenameWorkspaceAsync(key);
            };
        }
    }

    // The transparent template face covers the whole row. Capture here, before
    // ListViewItem can turn a hold into a selection of a different workspace.
    private readonly DispatcherTimer _modeHold = new() { Interval = TimeSpan.FromMilliseconds(380) };
    private ListViewItem? _pressedMode;
    private Point _pressOrigin;
    private uint? _modePointer;
    private bool _modeHeld;

    private void RailFaceLoaded(object sender, RoutedEventArgs args)
    {
        if (sender is not FrameworkElement face || VisualTreeHelper.GetParent(face) is not ListViewItem item ||
            !ModeSelector.Items.Contains(item)) return;
        // A move may reattach a previously loaded template.
        face.IsHoldingEnabled = false;
        face.ManipulationMode = ManipulationModes.None;
        face.PointerPressed -= ModePressed;
        face.PointerMoved -= ModeMoved;
        face.PointerReleased -= ModeReleased;
        face.PointerCanceled -= ModeCancelled;
        face.PointerCaptureLost -= ModeCancelled;
        face.PointerPressed += ModePressed;
        face.PointerMoved += ModeMoved;
        face.PointerReleased += ModeReleased;
        face.PointerCanceled += ModeCancelled;
        face.PointerCaptureLost += ModeCancelled;
    }

    private void ModePressed(object sender, PointerRoutedEventArgs args)
    {
        if (_pressedMode is not null || sender is not FrameworkElement face ||
            VisualTreeHelper.GetParent(face) is not ListViewItem item) return;
        var point = args.GetCurrentPoint(ModeSelector);
        if (!point.Properties.IsLeftButtonPressed || !face.CapturePointer(args.Pointer)) return;
        args.Handled = true;
        _modePointer = args.Pointer.PointerId;
        BeginModePress(item, point.Position);
    }

    private void ModeMoved(object sender, PointerRoutedEventArgs args)
    {
        if (_modePointer != args.Pointer.PointerId) return;
        args.Handled = true;
        MoveModePress(args.GetCurrentPoint(ModeSelector).Position);
    }

    private void ModeReleased(object sender, PointerRoutedEventArgs args)
    {
        if (_modePointer != args.Pointer.PointerId) return;
        args.Handled = true;
        FinishModePress(args.GetCurrentPoint(ModeSelector).Position);
    }

    private void ModeCancelled(object sender, PointerRoutedEventArgs args)
    {
        if (_modePointer == args.Pointer.PointerId) CancelModePress();
    }

    private void BeginModePress(ListViewItem item, Point point)
    {
        _pressedMode = item;
        _pressOrigin = point;
        _modeHold.Start();
    }

    private void ModeHeld(object? sender, object args)
    {
        _modeHold.Stop();
        if (_pressedMode is not { IsLoaded: true, Visibility: Visibility.Visible } item || !ModeSelector.IsEnabled)
        {
            CancelModePress();
            return;
        }
        _modeHeld = true;
        item.Opacity = .65;
        MoveModePress(_pressOrigin);
    }

    private ListViewItem? ModeAt(Point point)
    {
        foreach (var item in ModeSelector.Items.OfType<ListViewItem>())
        {
            if (item.Visibility != Visibility.Visible) continue;
            var local = ModeSelector.TransformToVisual(item).TransformPoint(point);
            if (local.X >= 0 && local.Y >= 0 && local.X < item.ActualWidth && local.Y < item.ActualHeight) return item;
        }
        return null;
    }

    private void MoveModePress(Point point)
    {
        if (!_modeHeld)
        {
            // A slip before the hold threshold disarms reordering, not a click
            // released on the same item. Releasing over a neighbour does nothing.
            if (Math.Abs(point.X - _pressOrigin.X) > 8 || Math.Abs(point.Y - _pressOrigin.Y) > 8)
                _modeHold.Stop();
            return;
        }
        if (ModeAt(point) is not { } target)
        {
            ModeDropCue.Visibility = Visibility.Collapsed;
            return;
        }
        var location = target.TransformToVisual(ModeSelector).TransformPoint(new Point());
        bool forward = ModeSelector.Items.IndexOf(target) > ModeSelector.Items.IndexOf(_pressedMode!);
        ModeDropCue.Width = target.ActualWidth;
        ModeDropCue.Height = target.ActualHeight;
        ModeDropCue.BorderThickness = target == _pressedMode ? new Thickness(2)
            : Across ? new Thickness(forward ? 0 : 3, 0, forward ? 3 : 0, 0)
            : new Thickness(0, forward ? 0 : 3, 0, forward ? 3 : 0);
        ModeDropCue.CornerRadius = new CornerRadius(target == _pressedMode ? 15 : 2);
        ModeDropPosition.X = location.X;
        ModeDropPosition.Y = location.Y;
        ModeDropCue.Visibility = Visibility.Visible;
    }

    private void FinishModePress(Point point)
    {
        var source = _pressedMode;
        var held = _modeHeld;
        var target = ModeAt(point);
        CancelModePress();
        if (source is null || target is null || !ModeSelector.IsEnabled || _disposed) return;
        if (!held)
        {
            if (source == target)
            {
                source.Focus(FocusState.Pointer);
                ModeSelector.SelectedItem = source;
            }
            return;
        }
        if (source == target)
        {
            source.ContextFlyout?.ShowAt(source);
            return;
        }
        var keys = VisibleWorkspaceKeys();
        var from = keys.FirstOrDefault(k => WorkspaceItem(k) == source);
        var to = keys.FirstOrDefault(k => WorkspaceItem(k) == target);
        if (from != null && to != null) SaveNavigation(NavigationOptions.Move(from, to));
    }

    private void CancelModePress()
    {
        _modeHold.Stop();
        if (_pressedMode != null) _pressedMode.Opacity = 1;
        _pressedMode = null;
        _modePointer = null;
        _modeHeld = false;
        ModeDropCue.Visibility = Visibility.Collapsed;
    }

    private string[] VisibleWorkspaceKeys() => NavigationOptions.Keys()
        .Where(key => WorkspaceItem(key).Visibility == Visibility.Visible).ToArray();

    private void StepWorkspace(string key, int offset)
    {
        var keys = VisibleWorkspaceKeys();
        int index = Array.IndexOf(keys, key);
        if (index >= 0 && index + offset >= 0 && index + offset < keys.Length)
            SaveNavigation(NavigationOptions.Move(key, keys[index + offset]));
    }

    private async Task RenameWorkspaceAsync(string key)
    {
        if (_disposed || _readingStore is null) return;
        string fallback = WorkspaceDefaultName(key);
        var input = ChatField("WorkspaceAlias", UiLanguage.Pick("导航名称", "Navigation name"), WorkspaceName(key), 24);
        input.PlaceholderText = fallback;
        var feedback = ChatNote("");
        feedback.Visibility = Visibility.Collapsed;
        var body = new StackPanel { Spacing = 10, MinWidth = Math.Clamp(ActualWidth - 160, 180, 336),
            Children = { input, ChatNote(UiLanguage.Pick("长按导航项后拖动可调整顺序。", "Hold and drag a workspace to reorder it.")), feedback } };
        var dialog = ChatDialog(UiLanguage.Pick($"重命名「{fallback}」", $"Rename {fallback}"), body, UiLanguage.Pick("保存", "Save"));
        dialog.DefaultButton = ContentDialogButton.Primary;
        dialog.Opened += (_, _) => { input.Focus(FocusState.Programmatic); input.SelectAll(); };
        dialog.PrimaryButtonClick += (_, args) =>
        {
            string value = input.Text.Trim();
            if (value.Length == 0 || NavigationOptions.Keys().Any(k => k != key &&
                string.Equals(WorkspaceName(k), value, StringComparison.OrdinalIgnoreCase)))
            {
                args.Cancel = true;
                feedback.Text = value.Length == 0 ? UiLanguage.Pick("请填写名称。", "Enter a name.")
                    : UiLanguage.Pick("另一工作区已使用此名称。", "Another workspace already uses this name.");
                feedback.Visibility = Visibility.Visible;
                input.Focus(FocusState.Programmatic);
                return;
            }
            args.Cancel = !SaveNavigation(NavigationOptions.Rename(key, value == fallback ? null : value));
            if (args.Cancel)
            {
                feedback.Text = UiLanguage.Pick("保存失败，请重试。", "Could not save. Try again.");
                feedback.Visibility = Visibility.Visible;
            }
        };
        await dialog.ShowAsync();
    }

    private bool SaveNavigation(WorkspaceNavigation next)
    {
        if (_disposed || _readingStore is null) return false;
        if (next == NavigationOptions) return true;
        var updated = _reading with { Workspaces = _reading.Workspaces with { Navigation = next } };
        try { _readingStore.Save(updated); }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            SetNotice(UiLanguage.Pick("导航未保存。", "Navigation was not saved. ") + error.Message, WarningText);
            return false;
        }
        _savedReading = _reading = updated;
        SettingsPanel.SetReadingLayout(_reading);
        ApplyWorkspaceNavigation();
        return true;
    }

    private void ApplyWorkspaceNavigation()
    {
        var keys = NavigationOptions.Keys();
        foreach (string key in keys)
        {
            var item = WorkspaceItem(key);
            var label = key switch
            {
                "chat" => ChatRailLabel, "video" => VideoRailLabel, "hanhua" => HanhuaRailLabel,
                "image" => ImageDockLabel, _ => throw new ArgumentOutOfRangeException(nameof(key))
            };
            var alias = NavigationOptions.Alias(key);
            string name = WorkspaceName(key);
            label.Text = name;
            label.TextWrapping = alias is not null ? TextWrapping.NoWrap : TextWrapping.Wrap;
            label.TextTrimming = alias is null ? TextTrimming.None : TextTrimming.CharacterEllipsis;
            AutomationProperties.SetName(item, name);
            string tooltip = name + "  " + AutomationProperties.GetAcceleratorKey(item);
            ToolTipService.SetToolTip(item, tooltip);
            ToolTipService.SetToolTip((Grid)item.Content, tooltip);
        }
        UpdateWorkspaceTitle();
        if (keys.Select(WorkspaceItem).SequenceEqual(ModeSelector.Items.OfType<ListViewItem>())) return;
        var selected = SelectedWorkspace;
        // Moving the existing container must not run ListView's delete/entrance
        // transitions. The separate selection indicator still animates page changes.
        ModeSelector.ItemContainerTransitions = new Microsoft.UI.Xaml.Media.Animation.TransitionCollection();
        _reorderingModes = true;
        try
        {
            for (int i = 0; i < keys.Length; i++)
            {
                var item = WorkspaceItem(keys[i]);
                if (ReferenceEquals(ModeSelector.Items[i], item)) continue;
                ModeSelector.Items.Remove(item);
                ModeSelector.Items.Insert(i, item);
            }
            ModeSelector.SelectedItem = selected;
        }
        finally { _reorderingModes = false; }
        _positionedMode = null;
        ModeSelector.UpdateLayout();
        QueueDockSelection();
    }
}
