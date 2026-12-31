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

    private StarterWorkspace CurrentStarterWorkspace => SelectedWorkspace == VideoModeItem ? StarterWorkspace.Video
        : SelectedWorkspace == HanhuaModeItem ? StarterWorkspace.Hanhua
        : SelectedWorkspace == ImageDockButton ? StarterWorkspace.Image : StarterWorkspace.Chat;

    private IReadOnlyList<StarterModule> HomeStarterItems()
    {
        var workspace = CurrentStarterWorkspace;
        return StarterController.ItemsFor(workspace).Where(item => !IsRedundantHomeStarter(workspace, item)).ToArray();
    }

    private bool IsRedundantHomeStarter(StarterWorkspace workspace, StarterModule item)
    {
        // A changed built-in can carry a user-authored prompt or an intentional
        // placement. Keep it visible even if its default action overlaps with
        // a fixed control on the welcome card.
        if (StarterController.DefaultFor(workspace, item.Id) != item) return false;
        return workspace == StarterWorkspace.Video && item.Action == "video-image"
            || workspace == StarterWorkspace.Hanhua && item.Action == (_welcomeKind == HanhuaKind.Image
                ? "hanhua-image" : "hanhua-game");
    }

    private bool HasHomeStarterAction(string action)
        => StarterPrompts.Visibility == Visibility.Visible
            && _shortcuts.Take(Math.Max(0, _inlineCount)).Any(pair => pair.Button.Tag is StarterModule item && item.Action == action);

    // The first measure precedes the button's live size binding. Measure both captions
    // at the selected size, keeping the native button face. Size changes rebuild this row.
    private TextBlock StarterCaption(string text) => new()
    {
        Text = text, FontSize = _reading.UiFontSize * 13d / 14,
        VerticalAlignment = VerticalAlignment.Center, HorizontalAlignment = HorizontalAlignment.Left,
        TextTrimming = TextTrimming.CharacterEllipsis
    };

    private void RefreshStarters()
    {
        var workspace = CurrentStarterWorkspace;
        _shortcuts.Clear();
        _inlineCount = -1;
        var resources = Application.Current.Resources;
        foreach (var item in HomeStarterItems())
        {
            (string color, string glyph) = item.Id switch
            {
                "organize" => ("Notes", "\uE8A5"),
                "polish" => ("Edit", "\uE70F"),
                "compare" => ("Compare", "\uE9D5"),
                "video-prompt" => ("Edit", "\uE768"),
                "video-image" or "video-frames" => ("Compare", "\uEB9F"),
                "hanhua-game" => ("Notes", "\uE774"),
                "hanhua-image" or "hanhua-single-image" => ("Edit", "\uEB9F"),
                "image-portrait" => ("Notes", "\uE8A5"),
                "image-anime" => ("Edit", "\uE8B9"),
                "image-product" => ("Compare", "\uEB9F"),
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
            var label = StarterCaption(item.Name);
            label.MaxWidth = 132;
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
            ToolTipService.SetToolTip(button, item.Action == "prompt"
                ? UiLanguage.IsEnglish ? $"Insert the prompt from “{item.Name}”" : $"填入「{item.Name}」提示词"
                : UiLanguage.IsEnglish ? $"Open “{item.Name}”" : $"打开「{item.Name}」");
            button.Click += StarterPrompt_Click;
            var menu = StarterCommands(item);
            button.ContextFlyout = menu;
            ItemReorder.Attach(button, item.Pinned ? "starter/pin" : "starter/regular", item.Id, true,
                (source, target) => MoveHomeShortcut(workspace, source, target));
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
        var moreName = UiLanguage.Pick("更多模块", "More modules");
        _moreShortcuts = new Button
        {
            Content = StarterCaption(moreName),
            Style = (Style)Resources["StarterStyle"], Padding = new Thickness(10, 3, 10, 3), MinHeight = 42
        };
        AutomationProperties.SetName(_moreShortcuts, moreName);
        AutomationProperties.SetAutomationId(_moreShortcuts, "MoreStarterModules");
        UpdateChatLandingLayout();
    }

    private static double MeasuredWidth(FrameworkElement element)
    {
        element.Measure(new Size(double.PositiveInfinity, double.PositiveInfinity));
        return Math.Ceiling(element.DesiredSize.Width);
    }

    private void ArrangeStarters(double available)
    {
        if (_moreShortcuts is null || _newShortcut is null || available <= 0) return;
        var gap = StarterPrompts.Spacing;
        available -= _newShortcut.Width + gap;
        _moreShortcuts.MaxWidth = Math.Max(48, available);
        double used = _shortcuts.Sum(pair => pair.Width + gap) - gap;
        int count = _shortcuts.Count;
        if (used > available)
        {
            // Reserve both fixed actions before placing pinned and custom shortcuts in order.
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
        var workspace = CurrentStarterWorkspace;
        var menu = new MenuFlyout();
        void Add(string command, string text, RoutedEventHandler click, bool enabled = true)
        {
            var choice = new MenuFlyoutItem { Text = text, IsEnabled = enabled };
            AutomationProperties.SetAutomationId(choice, $"HomeShortcut{command}_{item.Id}");
            if (enabled) choice.Click += click;
            menu.Items.Add(choice);
        }
        var group = HomeStarterItems().Where(x => x.Pinned == item.Pinned).ToArray();
        int i = Array.FindIndex(group, x => x.Id == item.Id);
        Add("Edit", workspace is StarterWorkspace.Chat or StarterWorkspace.Image
            ? UiLanguage.Pick("编辑名称和提示词", "Edit name and prompt") : UiLanguage.Pick("编辑快捷模块", "Edit shortcut"), async (_, _) => await EditHomeShortcutAsync(item, owner: workspace));
        Add("Copy", UiLanguage.Pick("复制为新模块", "Duplicate"), async (_, _) => await EditHomeShortcutAsync(item, copy: true, owner: workspace));
        menu.Items.Add(new MenuFlyoutSeparator());
        Add("Pin", item.Pinned ? UiLanguage.Pick("取消置顶", "Unpin") : UiLanguage.Pick("置顶", "Pin"),
            (_, _) => UpdateHomeShortcut(workspace, () => StarterController.SetPinned(workspace, item.Id, !item.Pinned)));
        Add("Earlier", UiLanguage.Pick("前移", "Move earlier"), (_, _) => MoveHomeShortcut(workspace, item.Id, group[i-1].Id), i > 0);
        Add("Later", UiLanguage.Pick("后移", "Move later"), (_, _) => MoveHomeShortcut(workspace, item.Id, group[i+1].Id), i >= 0 && i + 1 < group.Length);
        menu.Items.Add(new MenuFlyoutSeparator());
        Add("Delete", UiLanguage.Pick("删除…", "Delete…"), async (_, _) =>
        {
            var text = StarterController.DefaultFor(workspace, item.Id) is null
                ? UiLanguage.Pick("将删除这个模块及其提示词。", "This removes the shortcut and its prompt.")
                : UiLanguage.Pick("可在设置里恢复内置模块，自定义内容会丢失。", "Settings can restore the original shortcut. Your edits will be lost.");
            var dialog = ChatDialog(UiLanguage.Pick($"删除「{item.Name}」？", $"Delete “{item.Name}”?"),
                new StackPanel { Children = { ChatNote(text) } }, UiLanguage.Pick("删除", "Delete"));
            if (await dialog.ShowAsync() == ContentDialogResult.Primary && !_disposed)
                UpdateHomeShortcut(workspace, () =>
                {
                    if (!StarterController.ItemsFor(workspace).Contains(item))
                        throw new InvalidOperationException(UiLanguage.Pick("模块已发生变化，请核对后再删除。",
                            "This shortcut changed. Review it before deleting."));
                    StarterController.Remove(workspace, item.Id);
                });
        });
        return menu;
    }

    private void RefreshShortcutFeedback(bool showStarters)
    {
        var message = showStarters ? StarterController.WarningFor(CurrentStarterWorkspace) : null;
        HomeShortcutStatus.Text = message ?? "";
        HomeShortcutStatus.Visibility = string.IsNullOrEmpty(message) ? Visibility.Collapsed : Visibility.Visible;
        ToolTipService.SetToolTip(HomeShortcutStatus, message);
    }

    private void UpdateHomeShortcut(StarterWorkspace workspace, Action change)
    {
        try { change(); }
        catch (Exception error)
        {
            StarterController.ReportUpdateFailure(workspace, error);
            UpdateChatLandingLayout();
        }
    }

    private void MoveHomeShortcut(StarterWorkspace workspace, string source, string target)
    {
        if (workspace != CurrentStarterWorkspace) return;
        // The welcome card replaces one stock action. Leave its settings slot
        // intact when moving between the remaining cards, including overflow.
        var order = StarterController.ItemsFor(workspace).ToArray();
        var slots = Enumerable.Range(0, order.Length).Where(i => !IsRedundantHomeStarter(workspace, order[i])).ToArray();
        var visible = slots.Select(i => order[i]).ToList();
        int from = visible.FindIndex(item => item.Id == source), to = visible.FindIndex(item => item.Id == target);
        if (from < 0 || to < 0 || from == to || visible[from].Pinned != visible[to].Pinned) return;
        var moved = visible[from];
        visible.RemoveAt(from);
        visible.Insert(to, moved);
        for (int i = 0; i < slots.Length; i++) order[slots[i]] = visible[i];
        UpdateHomeShortcut(workspace, () => StarterController.Reorder(workspace, order.Select(item => item.Id)));
        var button = _shortcuts.FirstOrDefault(pair => (pair.Button.Tag as StarterModule)?.Id == source).Button;
        DispatcherQueue.TryEnqueue(() =>
        {
            if (workspace != CurrentStarterWorkspace) return;
            if (button?.IsLoaded == true) button.Focus(FocusState.Programmatic);
            else _moreShortcuts?.Focus(FocusState.Programmatic);
        });
    }

    private async Task EditHomeShortcutAsync(StarterModule? item, bool copy = false, StarterWorkspace? owner = null)
    {
        var workspace = owner ?? CurrentStarterWorkspace;
        bool create = copy || item is null;
        string initial = item?.Name ?? "";
        if (copy) initial += UiLanguage.Pick(" 副本", " copy");
        var name = ChatField("HomeShortcutName", UiLanguage.Pick("名称", "Name"), initial);
        var prompt = ChatField("HomeShortcutPrompt", workspace == StarterWorkspace.Video
            ? UiLanguage.Pick("提示词（可选）", "Prompt (optional)") : UiLanguage.Pick("提示词", "Prompt"),
            item?.Prompt ?? "", multiline: true);
        var actions = new ComboBox { Header = UiLanguage.Pick("操作", "Action"), HorizontalAlignment = HorizontalAlignment.Stretch };
        AutomationProperties.SetAutomationId(actions, "HomeShortcutAction");
        StarterController.ConfigureActions(actions, workspace, item);
        prompt.MinHeight = 108;
        var feedback = Identify(ChatNote(""), "HomeShortcutFeedback");
        feedback.Visibility = Visibility.Collapsed;
        bool validationError = false;
        void ClearValidationError()
        {
            if (!validationError) return;
            validationError = false;
            feedback.Text = "";
            feedback.Visibility = Visibility.Collapsed;
        }
        name.TextChanged += (_, _) => ClearValidationError();
        prompt.TextChanged += (_, _) => ClearValidationError();
        actions.SelectionChanged += (_, _) => ClearValidationError();
        var body = new StackPanel { Spacing = 12, MinWidth = Math.Clamp(ActualWidth - 160, 180, 412),
            Children = { name } };
        if (workspace is not (StarterWorkspace.Chat or StarterWorkspace.Image)) body.Children.Add(actions);
        if (workspace != StarterWorkspace.Hanhua) body.Children.Add(prompt);
        body.Children.Add(feedback);
        var dialog = ChatDialog(create ? UiLanguage.Pick("新建快捷模块", "New shortcut") : UiLanguage.Pick("编辑快捷模块", "Edit shortcut"),
            body, UiLanguage.Pick("保存", "Save"));
        dialog.PrimaryButtonClick += (_, args) =>
        {
            try
            {
                if (!create && !StarterController.ItemsFor(workspace).Contains(item!))
                    throw new StarterModuleChangedException();
                StarterController.Save(workspace, create ? null : item!.Id, name.Text,
                    item is null ? prompt.Text : LineEndingsOf(item.Prompt, prompt.Text),
                    (actions.SelectedItem as ComboBoxItem)?.Tag as string);
            }
            catch (Exception error)
            {
                args.Cancel = true;
                validationError = error is ArgumentException;
                if (error is StarterModuleChangedException)
                {
                    dialog.IsPrimaryButtonEnabled = false;
                    feedback.Text = UiLanguage.Pick("模块已变化。请复制要保留的编辑，关闭后重新选择模块。",
                        "This shortcut changed. Copy any edits you want to keep, then close and select it again.");
                }
                else feedback.Text = error.Message;
                feedback.Visibility = Visibility.Visible;
                feedback.StartBringIntoView();
            }
        };
        await dialog.ShowAsync();
    }
}
