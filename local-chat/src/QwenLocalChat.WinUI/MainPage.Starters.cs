using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;
using Windows.Foundation;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private readonly List<(Button Button, double Width)> _shortcuts = [];
    private int _inlineCount = -1;
    private Button? _moreShortcuts;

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
            var content = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 7 };
            content.Children.Add(new Border
            {
                Width = 24, Height = 24, CornerRadius = new CornerRadius(5),
                Background = (Brush)resources[color + "FillBrush"],
                Child = new FontIcon { Glyph = glyph, FontSize = 13, Foreground = (Brush)resources[color + "InkBrush"] }
            });
            content.Children.Add(new TextBlock { Text = item.Name, VerticalAlignment = VerticalAlignment.Center,
                MaxWidth = 145, TextTrimming = TextTrimming.CharacterEllipsis });
            var button = new Button
            {
                Tag = item, Content = content, Style = (Style)Resources["StarterStyle"]
            };
            AutomationProperties.SetName(button, item.Name);
            AutomationProperties.SetAutomationId(button, "StarterModule_" + item.Id);
            ToolTipService.SetToolTip(button, UiLanguage.IsEnglish
                ? $"Insert the prompt from “{item.Name}”"
                : $"填入「{item.Name}」提示词");
            button.Click += StarterPrompt_Click;
            _shortcuts.Add((button, MeasuredWidth(button)));
        }
        _moreShortcuts = new Button
        {
            Content = UiLanguage.Pick("更多模块", "More modules"),
            Style = (Style)Resources["StarterStyle"], Padding = new Thickness(10, 3, 10, 3)
        };
        AutomationProperties.SetAutomationId(_moreShortcuts, "MoreStarterModules");
        UpdateChatLandingLayout();
        ArrangeStarters(WorkspaceLayoutMetrics.LandingColumnWidth(WorkspaceLayoutHost.ActualWidth));
    }

    private static double MeasuredWidth(Button button)
    {
        button.Measure(new Size(double.PositiveInfinity, double.PositiveInfinity));
        return Math.Ceiling(button.DesiredSize.Width);
    }

    private void StarterPrompts_SizeChanged(object sender, SizeChangedEventArgs e) => ArrangeStarters(e.NewSize.Width);

    private void ArrangeStarters(double available)
    {
        if (_moreShortcuts is null || available <= 0) return;
        var gap = StarterPrompts.Spacing;
        double used = _shortcuts.Sum(pair => pair.Width + gap) - gap;
        int count = _shortcuts.Count;
        if (used > available)
        {
            used += gap + MeasuredWidth(_moreShortcuts);
            while (count > 0 && used > available)
                used -= _shortcuts[--count].Width + gap;
        }
        if (count == _inlineCount) return;
        _inlineCount = count;
        StarterPrompts.Children.Clear();
        for (int i = 0; i < count; i++) StarterPrompts.Children.Add(_shortcuts[i].Button);
        if (count == _shortcuts.Count) return;
        var menu = new MenuFlyout();
        foreach (var pair in _shortcuts.Skip(count))
        {
            var item = (StarterModule)pair.Button.Tag;
            var action = new MenuFlyoutItem { Text = item.Name, Tag = item };
            AutomationProperties.SetAutomationId(action, "StarterModule_" + item.Id);
            action.Click += StarterPrompt_Click;
            menu.Items.Add(action);
        }
        _moreShortcuts.Flyout = menu;
        StarterPrompts.Children.Add(_moreShortcuts);
    }
}
