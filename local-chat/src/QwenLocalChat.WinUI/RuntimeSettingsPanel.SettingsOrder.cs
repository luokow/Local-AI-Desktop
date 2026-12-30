using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using QwenLocalChat.Core;
using Windows.Foundation;
using Windows.System;

namespace QwenLocalChat_WinUI;

public sealed partial class RuntimeSettingsPanel
{
    private const double SettingsOrderDragThreshold = 8;
    private readonly DispatcherTimer _settingsOrderHoldTimer = new() { Interval = TimeSpan.FromMilliseconds(450) };
    private SelectorBarItem? _settingsOrderPressedItem;
    private SelectorBarItem? _settingsOrderSelectedBeforePress;
    private uint _settingsOrderPointerId;
    private Point _settingsOrderPressPoint;
    private bool _settingsOrderDragging;
    private bool _settingsOrderInitialized;
    private bool _reorderingSettingsSections;

    private void InitializeSettingsSectionOrder()
    {
        if (_settingsOrderInitialized) return;
        _settingsOrderInitialized = true;
        _settingsOrderHoldTimer.Tick += SettingsOrderHoldTimer_Tick;
        SettingsSectionSelector.Unloaded += (_, _) => CancelSettingsSectionPointer();
        SettingsSectionSelector.SizeChanged += (_, _) => CancelSettingsSectionPointer();
        PreviewKeyDown += (_, args) =>
        {
            if (_settingsOrderPressedItem is null || args.Key != VirtualKey.Escape) return;
            CancelSettingsSectionPointer();
            args.Handled = true;
        };
        foreach (var item in SettingsSectionItems())
        {
            item.AddHandler(PointerPressedEvent, new PointerEventHandler(SettingsSectionItem_PointerPressed), true);
            item.AddHandler(PointerMovedEvent, new PointerEventHandler(SettingsSectionItem_PointerMoved), true);
            item.AddHandler(PointerReleasedEvent, new PointerEventHandler(SettingsSectionItem_PointerReleased), true);
            item.AddHandler(PointerCanceledEvent, new PointerEventHandler(SettingsSectionItem_PointerCanceled), true);
            item.AddHandler(PointerCaptureLostEvent, new PointerEventHandler(SettingsSectionItem_PointerCanceled), true);
            item.IsHoldingEnabled = false;
            item.ContextFlyout = CreateSettingsSectionOrderMenu(item);
        }
        ApplySettingsSectionOrder(_readingLayout.SettingsSectionOrder);
    }

    private IEnumerable<SelectorBarItem> SettingsSectionItems() =>
    [
        GeneralSettingsSectionItem, TextSettingsSectionItem, VideoSettingsSectionItem,
        HanhuaSettingsSectionItem, ReadingSettingsSectionItem, AppearanceSettingsSectionItem,
        StarterSettingsSectionItem, ImageSettingsSectionItem,
    ];

    private static string SettingsSectionKey(SelectorBarItem item) => item.Name switch
    {
        nameof(GeneralSettingsSectionItem) => "general",
        nameof(TextSettingsSectionItem) => "text",
        nameof(VideoSettingsSectionItem) => "video",
        nameof(HanhuaSettingsSectionItem) => "hanhua",
        nameof(ReadingSettingsSectionItem) => "reading",
        nameof(AppearanceSettingsSectionItem) => "appearance",
        nameof(StarterSettingsSectionItem) => "starter",
        nameof(ImageSettingsSectionItem) => SettingsSectionKind.Image,
        _ => "",
    };

    private SelectorBarItem? SettingsSectionItemForKey(string key) => SettingsSectionItems()
        .FirstOrDefault(item => string.Equals(SettingsSectionKey(item), key, StringComparison.Ordinal));

    private MenuFlyout CreateSettingsSectionOrderMenu(SelectorBarItem item)
    {
        var menu = new MenuFlyout();
        var earlier = new MenuFlyoutItem { Text = UiLanguage.Pick("前移", "Move earlier") };
        var later = new MenuFlyoutItem { Text = UiLanguage.Pick("后移", "Move later") };
        var restore = new MenuFlyoutItem { Text = UiLanguage.Pick("恢复默认顺序", "Restore default order") };
        var prefix = item.Name;
        AutomationProperties.SetAutomationId(earlier, prefix + "Earlier");
        AutomationProperties.SetAutomationId(later, prefix + "Later");
        AutomationProperties.SetAutomationId(restore, prefix + "ResetOrder");
        earlier.Click += (_, _) => MoveSettingsSection(item, -1);
        later.Click += (_, _) => MoveSettingsSection(item, 1);
        restore.Click += (_, _) => RestoreSettingsSectionOrder();
        menu.Opening += (_, _) =>
        {
            var index = OrderedSettingsSectionKeys().IndexOf(SettingsSectionKey(item));
            earlier.IsEnabled = index > 0;
            later.IsEnabled = index >= 0 && index < SettingsSectionItems().Count() - 1;
        };
        menu.Items.Add(earlier);
        menu.Items.Add(later);
        menu.Items.Add(new MenuFlyoutSeparator());
        menu.Items.Add(restore);
        return menu;
    }

    private void SettingsSectionItem_PointerPressed(object sender, PointerRoutedEventArgs e)
    {
        if (_settingsOrderPressedItem is not null || sender is not SelectorBarItem item || SettingsSectionSelector.Visibility != Visibility.Visible) return;
        var point = e.GetCurrentPoint(SettingsSectionSelector);
        if (!point.Properties.IsLeftButtonPressed || !item.CapturePointer(e.Pointer)) return;
        _settingsOrderPointerId = e.Pointer.PointerId;
        BeginSettingsSectionPress(item, point.Position);
        // Selection is applied on release. A held pointer must never switch pages.
        e.Handled = true;
    }

    private void SettingsSectionItem_PointerMoved(object sender, PointerRoutedEventArgs e)
    {
        if (_settingsOrderPressedItem is null || e.Pointer.PointerId != _settingsOrderPointerId) return;
        MoveSettingsSectionPress(e.GetCurrentPoint(SettingsSectionSelector).Position);
        e.Handled = true;
    }

    private void SettingsOrderHoldTimer_Tick(object? sender, object e)
    {
        _settingsOrderHoldTimer.Stop();
        if (_settingsOrderPressedItem is null) return;
        if (!_settingsOrderPressedItem.IsLoaded || _settingsOrderPressedItem.Visibility != Visibility.Visible || !SettingsSectionSelector.IsEnabled)
        {
            CancelSettingsSectionPointer();
            return;
        }
        _settingsOrderDragging = true;
        SettingsSectionSelector.SelectedItem = _settingsOrderSelectedBeforePress;
        ShowSettingsSectionDropCue(_settingsOrderPressedItem);
    }

    private void SettingsSectionItem_PointerReleased(object sender, PointerRoutedEventArgs e)
    {
        if (_settingsOrderPressedItem is null || e.Pointer.PointerId != _settingsOrderPointerId) return;
        FinishSettingsSectionPress(e.GetCurrentPoint(SettingsSectionSelector).Position);
        e.Handled = true;
    }

    private void BeginSettingsSectionPress(SelectorBarItem item, Point point)
    {
        _settingsOrderPressedItem = item;
        _settingsOrderSelectedBeforePress = SettingsSectionSelector.SelectedItem as SelectorBarItem;
        _settingsOrderPressPoint = point;
        _settingsOrderDragging = false;
        _settingsOrderHoldTimer.Start();
    }

    private void MoveSettingsSectionPress(Point point)
    {
        if (_settingsOrderPressedItem is null) return;
        if (!_settingsOrderDragging)
        {
            if (Distance(point, _settingsOrderPressPoint) > SettingsOrderDragThreshold) _settingsOrderHoldTimer.Stop();
            return;
        }
        ShowSettingsSectionDropCue(SettingsSectionItemAt(point));
    }

    private void FinishSettingsSectionPress(Point point)
    {
        var pressed = _settingsOrderPressedItem;
        var previous = _settingsOrderSelectedBeforePress;
        var wasDragging = _settingsOrderDragging;
        var target = SettingsSectionItemAt(point);
        CancelSettingsSectionPointer();
        if (pressed is null || !SettingsSectionSelector.IsEnabled) return;
        if (wasDragging)
        {
            SettingsSectionSelector.SelectedItem = previous;
            if (target is null) return;
            if (target == pressed) { pressed.ContextFlyout?.ShowAt(pressed); return; }
            MoveSettingsSection(pressed, target);
        }
        else
        {
            // A slip before the hold threshold only disarms dragging. It cannot
            // turn a release over a neighbouring page into navigation.
            if (target == pressed) SettingsSectionSelector.SelectedItem = pressed;
            else SettingsSectionSelector.SelectedItem = previous;
        }
    }

    private void SettingsSectionItem_PointerCanceled(object sender, PointerRoutedEventArgs e)
    {
        if (_settingsOrderPressedItem is not null && e.Pointer.PointerId == _settingsOrderPointerId)
        {
            SettingsSectionSelector.SelectedItem = _settingsOrderSelectedBeforePress;
            CancelSettingsSectionPointer();
        }
    }

    private void CancelSettingsSectionPointer()
    {
        var pressed = _settingsOrderPressedItem;
        if (pressed is null) return;
        _settingsOrderHoldTimer.Stop();
        _settingsOrderPressedItem = null;
        _settingsOrderSelectedBeforePress = null;
        _settingsOrderPointerId = 0;
        _settingsOrderDragging = false;
        SettingsSectionDropCue.Visibility = Visibility.Collapsed;
        pressed.ReleasePointerCaptures();
    }

    private SelectorBarItem? SettingsSectionItemAt(Point point) => SettingsSectionItems().FirstOrDefault(item =>
    {
        var local = SettingsSectionSelector.TransformToVisual(item).TransformPoint(point);
        return local.X >= 0 && local.X <= item.ActualWidth && local.Y >= 0 && local.Y <= item.ActualHeight;
    });

    private void ShowSettingsSectionDropCue(SelectorBarItem? target)
    {
        if (target is null) { SettingsSectionDropCue.Visibility = Visibility.Collapsed; return; }
        var position = target.TransformToVisual((UIElement)SettingsSectionDropCue.Parent).TransformPoint(new Point());
        SettingsSectionDropCue.Width = target.ActualWidth;
        SettingsSectionDropCue.Height = target.ActualHeight;
        SettingsSectionDropCueTransform.X = position.X;
        SettingsSectionDropCueTransform.Y = position.Y;
        SettingsSectionDropCue.Visibility = Visibility.Visible;
    }

    private static double Distance(Point first, Point second)
    {
        var x = first.X - second.X;
        var y = first.Y - second.Y;
        return Math.Sqrt(x * x + y * y);
    }

    private List<string> OrderedSettingsSectionKeys() => ReadingLayoutPreferences.NormalizeSettingsSectionOrder(_readingLayout.SettingsSectionOrder).Split(',').ToList();

    private void MoveSettingsSection(SelectorBarItem source, SelectorBarItem target)
    {
        var ordered = OrderedSettingsSectionKeys();
        var sourceKey = SettingsSectionKey(source);
        var targetIndex = ordered.IndexOf(SettingsSectionKey(target));
        if (targetIndex < 0 || !ordered.Remove(sourceKey)) return;
        ordered.Insert(targetIndex, sourceKey);
        SaveSettingsSectionOrder(ordered);
    }

    private void MoveSettingsSection(SelectorBarItem item, int delta)
    {
        var ordered = OrderedSettingsSectionKeys();
        var index = ordered.IndexOf(SettingsSectionKey(item));
        var target = index + delta;
        if (index < 0 || target < 0 || target >= ordered.Count) return;
        ordered.RemoveAt(index);
        ordered.Insert(target, SettingsSectionKey(item));
        SaveSettingsSectionOrder(ordered);
    }

    private void RestoreSettingsSectionOrder() => SaveSettingsSectionOrder(ReadingLayoutPreferences.DefaultSettingsSectionOrder.Split(','));

    private void SaveSettingsSectionOrder(IEnumerable<string> keys)
        => ApplyReadingLayout(_readingLayout with { SettingsSectionOrder = string.Join(',', keys) }, raiseChanged: true);

    private void ApplySettingsSectionOrder(string order)
    {
        if (!_settingsOrderInitialized) return;
        var selected = SettingsSectionSelector.SelectedItem as SelectorBarItem;
        _reorderingSettingsSections = true;
        try
        {
            var index = 0;
            foreach (var key in ReadingLayoutPreferences.NormalizeSettingsSectionOrder(order).Split(','))
            {
                var selectorItem = SettingsSectionItemForKey(key);
                if (selectorItem is not null && SettingsSectionSelector.Items.IndexOf(selectorItem) != index)
                {
                    SettingsSectionSelector.Items.Remove(selectorItem);
                    SettingsSectionSelector.Items.Insert(index, selectorItem);
                }
                var compactItem = CompactSettingsPagePicker.Items.OfType<ComboBoxItem>()
                    .FirstOrDefault(item => string.Equals(item.Tag as string, selectorItem?.Name, StringComparison.Ordinal));
                if (compactItem is not null && CompactSettingsPagePicker.Items.IndexOf(compactItem) != index)
                {
                    CompactSettingsPagePicker.Items.Remove(compactItem);
                    CompactSettingsPagePicker.Items.Insert(index, compactItem);
                }
                index++;
            }
            if (selected is not null) SettingsSectionSelector.SelectedItem = selected;
        }
        finally { _reorderingSettingsSections = false; }
        SyncCompactSettingsPagePicker();
    }
}
