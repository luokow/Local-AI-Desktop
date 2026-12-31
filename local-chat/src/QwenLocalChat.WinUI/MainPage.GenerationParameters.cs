using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static Button ParameterCommand(string id, string caption, Action onClick)
    {
        var button = Identify(new Button
        {
            Content = caption, Style = (Style)Application.Current.Resources["ToolbarButtonStyle"], Padding = new Thickness(10, 5, 10, 5)
        }, id);
        button.Click += (_, _) => onClick();
        return button;
    }

    private static Grid ParameterPair(FrameworkElement first, FrameworkElement second)
    {
        var grid = new Grid { ColumnSpacing = 12 };
        grid.ColumnDefinitions.Add(new ColumnDefinition());
        grid.ColumnDefinitions.Add(new ColumnDefinition());
        Grid.SetColumn(second, 1);
        grid.Children.Add(first);
        grid.Children.Add(second);
        return grid;
    }

    private ContentDialog ParameterDialog(string title, string purpose, FrameworkElement body)
        => new()
        {
            XamlRoot = XamlRoot, RequestedTheme = ActualTheme,
            Title = title,
            Tag = new FloatingPanel.Purpose(purpose),
            Content = new ScrollViewer
            {
                Content = body, VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
                HorizontalScrollMode = ScrollMode.Disabled,
                MaxHeight = Math.Clamp(ActualHeight - 240, 156, 520)
            },
            PrimaryButtonText = UiLanguage.Pick("应用", "Apply"),
            CloseButtonText = UiLanguage.Pick("取消", "Cancel"),
            DefaultButton = ContentDialogButton.Primary
        };
}
