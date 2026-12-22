using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;
using Windows.Foundation;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private readonly List<(Button Button, Grid Tile, double Width)> _shortcuts = [];
    private int _inlineCount = -1;
    private Button? _moreShortcuts;
    private Button? _newShortcut;

    private const double StarterCardHeight = 37;

    private void RefreshStarters()
    {
        _shortcuts.Clear();
        _inlineCount = -1;
        var resources = Application.Current.Resources;
        foreach (var item in StarterController.Items)
        {
            (string color, string glyph) = item.Id switch
            {
                "organize" => ("Notes", "\uE8A5"),
                "polish" => ("Edit", "\uE70F"),
                "compare" => ("Compare", "\uE9D5"),
                _ => ("Notes", "\uE8BD")
            };
            var content = new Grid { ColumnSpacing = 7, HorizontalAlignment = HorizontalAlignment.Stretch };
            content.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            content.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            content.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            var icon = new Border
            {
                Width = 26, Height = 26, CornerRadius = new CornerRadius(6),
                Background = (Brush)resources[color + "FillBrush"],
                Child = new FontIcon { Glyph = glyph, FontSize = 14, Foreground = (Brush)resources[color + "InkBrush"] }
            };
            content.Children.Add(icon);
            var label = new TextBlock
            {
                Text = item.Name, VerticalAlignment = VerticalAlignment.Center, HorizontalAlignment = HorizontalAlignment.Left,
                MaxWidth = 132, TextTrimming = TextTrimming.CharacterEllipsis
            };
            Grid.SetColumn(label, 1);
            content.Children.Add(label);
            var reserve = new Border { Width = 26 };
            Grid.SetColumn(reserve, 2);
            content.Children.Add(reserve);
            var button = new Button
            {
                Tag = item, Content = content, Style = (Style)Resources["StarterStyle"],
                HorizontalContentAlignment = HorizontalAlignment.Stretch,
                VerticalContentAlignment = VerticalAlignment.Center,
                Padding = new Thickness(10, 3, 7, 3), MinHeight = StarterCardHeight,
                UseSystemFocusVisuals = true
            };
            AutomationProperties.SetName(button, item.Name);
            AutomationProperties.SetAutomationId(button, "StarterModule_" + item.Id);
            ToolTipService.SetToolTip(button, UiLanguage.IsEnglish
                ? $"Insert the prompt from “{item.Name}”"
                : $"填入「{item.Name}」提示词");
            button.Click += StarterPrompt_Click;
            var menu = StarterCommands(item);
            button.ContextFlyout = menu;
            ItemReorder.Attach(button, item.Pinned ? "starter/pin" : "starter/regular", item.Id, true, MoveHomeShortcut);
            var more = new Button
            {
                Content = new FontIcon { Glyph = "\uE712", FontSize = 14 },
                Style = (Style)Application.Current.Resources["QuietToolbarButtonStyle"],
                HorizontalAlignment = HorizontalAlignment.Right, VerticalAlignment = VerticalAlignment.Center,
                MinWidth = 32, MinHeight = 32, Margin = new Thickness(0, 0, 4, 0), Padding = new Thickness(3),
                Opacity = 0.54,
                UseSystemFocusVisuals = true,
                Flyout = menu
            };
            more.PointerEntered += (_, _) => more.Opacity = 1;
            more.PointerExited += (_, _) =>
            {
                if (more.FocusState == FocusState.Unfocused)
                {
                    more.Opacity = 0.54;
                }
            };
            more.GotFocus += (_, _) => more.Opacity = 1;
            more.LostFocus += (_, _) => more.Opacity = 0.54;
            AutomationProperties.SetAutomationId(more, "StarterOptions_" + item.Id);
            string labelText = UiLanguage.Pick($"管理「{item.Name}」", $"Manage {item.Name}");
            AutomationProperties.SetName(more, labelText);
            ToolTipService.SetToolTip(more, labelText);
            if (item.Pinned)
            {
                var pin = new FontIcon { Glyph = "\uE718", FontSize = 12 };
                Grid.SetColumn(pin, 2);
                pin.HorizontalAlignment = HorizontalAlignment.Left;
                reserve.Width += 14;
                content.Children.Add(pin);
            }
            var tile = new Grid { Children = { button, more } };
            _shortcuts.Add((button, tile, MeasuredWidth(button)));
        }
        _newShortcut = new Button
        {
            Content = new FontIcon { Glyph = "\uE710", FontSize = 16 },
            Style = (Style)Resources["StarterStyle"], Width = 37, MinWidth = 0, MinHeight = 37, CornerRadius = new CornerRadius(19),
            Padding = new Thickness(6)
        };
        AutomationProperties.SetAutomationId(_newShortcut, "NewHomeShortcut");
        string addName = UiLanguage.Pick("新建快捷模块", "New shortcut");
        AutomationProperties.SetName(_newShortcut, addName);
        ToolTipService.SetToolTip(_newShortcut, addName);
        _newShortcut.Click += async (_, _) => await EditHomeShortcutAsync(null);
        _moreShortcuts = new Button
        {
            Content = UiLanguage.Pick("更多模块", "More modules"),
            Style = (Style)Resources["StarterStyle"], Padding = new Thickness(10, 3, 10, 3), MinHeight = 42
        };
        AutomationProperties.SetAutomationId(_moreShortcuts, "MoreStarterModules");
        UpdateChatLandingLayout();
    }

    private static double MeasuredWidth(Button button)
    {
        button.Measure(new Size(double.PositiveInfinity, double.PositiveInfinity));
        return Math.Ceiling(button.DesiredSize.Width);
    }

    private void ArrangeStarters(double available, bool compact)
    {
        if (_moreShortcuts is null || _newShortcut is null || available <= 0) return;
        var gap = StarterPrompts.Spacing;
        available -= _newShortcut.Width + gap;
        _moreShortcuts.MaxWidth = Math.Max(48, available);
        double used = _shortcuts.Sum(pair => pair.Width + gap) - gap;
        int count = _shortcuts.Count;
        if (used > available)
        {
            // Compact landing rows share their width with Recent chats.  Keep
            // the existing overflow and New actions, but use a spare card slot
            // for the first (already pinned/custom-prioritized) shortcut.
            count = 0;
            used = MeasuredWidth(_moreShortcuts);
            while (count < _shortcuts.Count)
            {
                var next = used + gap + _shortcuts[count].Width;
                if (next > available) break;
                used = next;
                count++;
            }
        }
        // Keep the card as wide as its label and controls, even with only one card.
        // Overflow affects which items fit, never the width of the remaining cards.
        if (count == _inlineCount) return;
        _inlineCount = count;
        StarterPrompts.Children.Clear();
        for (int i = 0; i < count; i++) StarterPrompts.Children.Add(_shortcuts[i].Tile);
        if (count == _shortcuts.Count)
        {
            StarterPrompts.Children.Add(_newShortcut);
            return;
        }
        var menu = new MenuFlyout();
        foreach (var pair in _shortcuts.Skip(count))
        {
            var item = (StarterModule)pair.Button.Tag;
            var action = new MenuFlyoutItem { Text = item.Name, Tag = item };
            AutomationProperties.SetAutomationId(action, "StarterModule_" + item.Id);
            action.ContextFlyout = StarterCommands(item);
            action.Click += StarterPrompt_Click;
            menu.Items.Add(action);
        }
        var manage = new MenuFlyoutSubItem { Text = UiLanguage.Pick("管理模块", "Manage shortcuts") };
        foreach (var pair in _shortcuts.Skip(count))
        {
            var item = (StarterModule)pair.Button.Tag;
            var sub = new MenuFlyoutSubItem { Text = item.Name };
            var commands = StarterCommands(item);
            while (commands.Items.Count > 0)
            {
                var command = commands.Items[0];
                commands.Items.RemoveAt(0);
                sub.Items.Add(command);
            }
            manage.Items.Add(sub);
        }
        menu.Items.Add(new MenuFlyoutSeparator());
        menu.Items.Add(manage);
        _moreShortcuts.Flyout = menu;
        StarterPrompts.Children.Add(_moreShortcuts);
        StarterPrompts.Children.Add(_newShortcut);
    }

    private MenuFlyout StarterCommands(StarterModule item)
    {
        var menu = new MenuFlyout();
        void Add(string command, string text, RoutedEventHandler click, bool enabled = true)
        {
            var choice = new MenuFlyoutItem { Text = text, IsEnabled = enabled };
            AutomationProperties.SetAutomationId(choice, $"HomeShortcut{command}_{item.Id}");
            if (enabled) choice.Click += click;
            menu.Items.Add(choice);
        }
        var group = StarterController.Items.Where(x => x.Pinned == item.Pinned).ToArray();
        int i = Array.FindIndex(group, x => x.Id == item.Id);
        Add("Edit", UiLanguage.Pick("编辑名称和提示词", "Edit name and prompt"), async (_, _) => await EditHomeShortcutAsync(item));
        Add("Copy", UiLanguage.Pick("复制为新模块", "Duplicate"), async (_, _) => await EditHomeShortcutAsync(item, copy: true));
        menu.Items.Add(new MenuFlyoutSeparator());
        Add("Pin", item.Pinned ? UiLanguage.Pick("取消置顶", "Unpin") : UiLanguage.Pick("置顶", "Pin"),
            (_, _) => UpdateHomeShortcut(() => StarterController.SetPinned(item.Id, !item.Pinned)));
        Add("Earlier", UiLanguage.Pick("前移", "Move earlier"), (_, _) => MoveHomeShortcut(item.Id, group[i-1].Id), i > 0);
        Add("Later", UiLanguage.Pick("后移", "Move later"), (_, _) => MoveHomeShortcut(item.Id, group[i+1].Id), i >= 0 && i + 1 < group.Length);
        menu.Items.Add(new MenuFlyoutSeparator());
        Add("Delete", UiLanguage.Pick("删除…", "Delete…"), async (_, _) =>
        {
            var text = StarterController.DefaultFor(item.Id) is null
                ? UiLanguage.Pick("将删除这个模块及其提示词。", "This removes the shortcut and its prompt.")
                : UiLanguage.Pick("可在设置里恢复内置模块，自定义内容会丢失。", "Settings can restore the original shortcut. Your edits will be lost.");
            var dialog = ChatDialog(UiLanguage.Pick($"删除「{item.Name}」？", $"Delete “{item.Name}”?"),
                new StackPanel { Children = { ChatNote(text) } }, UiLanguage.Pick("删除", "Delete"));
            if (await dialog.ShowAsync() == ContentDialogResult.Primary && !_disposed)
                UpdateHomeShortcut(() => StarterController.Remove(item.Id));
        });
        return menu;
    }

    private void UpdateHomeShortcut(Action change)
    {
        try { change(); }
        catch (Exception error)
        {
            SetNotice(UiLanguage.Pick("快捷模块未更新。", "Shortcut update failed. ") + error.Message, WarningText);
        }
    }

    private void MoveHomeShortcut(string source, string target)
    {
        var order = StarterController.Items.ToList();
        int from = order.FindIndex(item => item.Id == source), to = order.FindIndex(item => item.Id == target);
        if (from < 0 || to < 0 || from == to || order[from].Pinned != order[to].Pinned) return;
        var moved = order[from];
        order.RemoveAt(from);
        order.Insert(to, moved);
        UpdateHomeShortcut(() => StarterController.Reorder(order.Select(item => item.Id)));
        var button = _shortcuts.FirstOrDefault(pair => (pair.Button.Tag as StarterModule)?.Id == source).Button;
        DispatcherQueue.TryEnqueue(() =>
        {
            if (button?.IsLoaded == true) button.Focus(FocusState.Programmatic);
            else _moreShortcuts?.Focus(FocusState.Programmatic);
        });
    }

    private async Task EditHomeShortcutAsync(StarterModule? item, bool copy = false)
    {
        bool create = copy || item is null;
        string initial = item?.Name ?? "";
        if (copy) initial += UiLanguage.Pick(" 副本", " copy");
        var name = ChatField("HomeShortcutName", UiLanguage.Pick("名称", "Name"), initial);
        var prompt = ChatField("HomeShortcutPrompt", UiLanguage.Pick("提示词", "Prompt"), item?.Prompt ?? "", multiline: true);
        prompt.MinHeight = 108;
        var feedback = Identify(ChatNote(""), "HomeShortcutFeedback");
        feedback.Visibility = Visibility.Collapsed;
        var body = new StackPanel { Spacing = 12, MinWidth = Math.Clamp(ActualWidth - 160, 180, 412),
            Children = { name, prompt, feedback } };
        var dialog = ChatDialog(create ? UiLanguage.Pick("新建快捷模块", "New shortcut") : UiLanguage.Pick("编辑快捷模块", "Edit shortcut"),
            body, UiLanguage.Pick("保存", "Save"));
        dialog.PrimaryButtonClick += (_, args) =>
        {
            try
            {
                StarterController.Save(create ? null : item!.Id, name.Text,
                    item is null ? prompt.Text : LineEndingsOf(item.Prompt, prompt.Text));
            }
            catch (Exception error)
            {
                args.Cancel = true;
                feedback.Text = error.Message;
                feedback.Visibility = Visibility.Visible;
                feedback.StartBringIntoView();
            }
        };
        await dialog.ShowAsync();
    }
}
