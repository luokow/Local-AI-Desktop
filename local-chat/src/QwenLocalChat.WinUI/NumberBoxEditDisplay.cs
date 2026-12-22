using System.Runtime.CompilerServices;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;
using Microsoft.UI.Xaml.Media;
using Windows.Globalization.NumberFormatting;

namespace QwenLocalChat_WinUI;

// Attach through both NumberBox styles. SettingsCard may realize its content after
// the settings page has loaded, so a one-time visual-tree walk can miss the editor.
public sealed class NumberBoxEditDisplay : DependencyObject
{
    public static readonly DependencyProperty EnabledProperty = DependencyProperty.RegisterAttached(
        "Enabled", typeof(bool), typeof(NumberBoxEditDisplay), new PropertyMetadata(false, EnabledChanged));

    public static bool GetEnabled(DependencyObject target) => (bool)target.GetValue(EnabledProperty);
    public static void SetEnabled(DependencyObject target, bool value) => target.SetValue(EnabledProperty, value);

    private sealed class ApplyState
    {
        public bool Pending;
    }

    private static readonly ConditionalWeakTable<NumberBox, ApplyState> ApplyStates = new();

    public static DecimalFormatter DecimalFormat(double increment, int fractionDigits) => new()
    {
        IntegerDigits = 1,
        FractionDigits = fractionDigits,
        IsGrouped = false,
        NumberRounder = new IncrementNumberRounder
        {
            Increment = increment,
            RoundingAlgorithm = RoundingAlgorithm.RoundHalfUp,
        },
    };

    private static void EnabledChanged(DependencyObject target, DependencyPropertyChangedEventArgs args)
    {
        if (target is not NumberBox box) return;
        if (!(bool)args.NewValue)
        {
            box.Loaded -= Box_Loaded;
            box.GotFocus -= Box_GotFocus;
            box.ValueChanged -= Box_ValueChanged;
            return;
        }
        box.Loaded += Box_Loaded;
        box.GotFocus += Box_GotFocus;
        box.ValueChanged += Box_ValueChanged;
        if (box.IsLoaded) QueueApply(box);
    }

    private static void Box_Loaded(object sender, RoutedEventArgs e)
    {
        if (sender is NumberBox box) QueueApply(box);
    }

    private static void Box_GotFocus(object sender, RoutedEventArgs e)
    {
        if (sender is not NumberBox box) return;
        // The delete-button visual state runs after focus and covers the number again.
        QueueApply(box);
    }

    private static void Box_ValueChanged(NumberBox sender, NumberBoxValueChangedEventArgs args)
        => QueueApply(sender);

    private static void QueueApply(NumberBox box)
    {
        var state = ApplyStates.GetValue(box, _ => new ApplyState());
        if (state.Pending) return;
        state.Pending = true;
        if (!box.DispatcherQueue.TryEnqueue(
                Microsoft.UI.Dispatching.DispatcherQueuePriority.Low,
                () =>
                {
                    state.Pending = false;
                    if (box.IsLoaded) Apply(box);
                }))
            state.Pending = false;
    }

    private static void Apply(NumberBox box)
    {
        // WinUI's NumberBox template names all four spinner glyphs but gives them no
        // ToolTip. Apply a field-specific pointer description after the template has
        // materialized. This covers both SpinButtonPlacementMode.Inline and Popup.
        ConfigureSpinButtonToolTips(box);

        var input = FindDescendant<TextBox>(box);
        if (input is null) return;

        // NumberBox owns its internal TextBox template, which does not inherit
        // the application's implicit TextBox style. Keep numeric fields on the
        // same readable selection tint as every other editor.
        input.SelectionHighlightColor = (SolidColorBrush)Application.Current.Resources["SelectionHighlightBrush"];
        input.TextChanged -= Input_TextChanged;
        input.TextChanged += Input_TextChanged;
        if (input.TextAlignment != TextAlignment.Left)
            input.TextAlignment = TextAlignment.Left;
        HideInnerDeleteButtons(box);
        KeepTextInView(input);
    }

    private static void ConfigureSpinButtonToolTips(NumberBox box)
    {
        foreach (var button in EnumerateDescendants<ButtonBase>(box))
        {
            var direction = button.Name switch
            {
                "UpSpinButton" or "PopupUpSpinButton" => UiLanguage.Pick("增大", "Increase "),
                "DownSpinButton" or "PopupDownSpinButton" => UiLanguage.Pick("减小", "Decrease "),
                _ => null
            };
            if (direction is null || HasToolTip(button)) continue;

            ToolTipService.SetToolTip(button, $"{direction}{GetFieldLabel(box)}");
        }
    }

    private static bool HasToolTip(FrameworkElement element)
    {
        var toolTip = ToolTipService.GetToolTip(element);
        return toolTip switch
        {
            null => false,
            string text => !string.IsNullOrWhiteSpace(text),
            _ => true
        };
    }

    private static string GetFieldLabel(NumberBox box)
    {
        var accessibilityName = AutomationProperties.GetName(box);
        if (!string.IsNullOrWhiteSpace(accessibilityName)) return accessibilityName.Trim();
        if (box.Header is string header && !string.IsNullOrWhiteSpace(header)) return header.Trim();
        return UiLanguage.Pick("数值", "Value");
    }

    private static void Input_TextChanged(object sender, TextChangedEventArgs e)
    {
        if (sender is not TextBox input) return;
        HideInnerDeleteButtons(input);
        KeepTextInView(input);
    }

    private static void HideInnerDeleteButtons(DependencyObject root)
    {
        var input = root as TextBox ?? FindDescendant<TextBox>(root);
        if (input is null) return;
        foreach (var button in EnumerateDescendants<ButtonBase>(input))
        {
            if (button.Name != "DeleteButton") continue;
            if (button.MaxWidth != 0) button.MaxWidth = 0;
            if (button.Visibility != Visibility.Collapsed) button.Visibility = Visibility.Collapsed;
            if (button.Width != 0) button.Width = 0;
            if (button.MinWidth != 0) button.MinWidth = 0;
            if (button.Opacity != 0) button.Opacity = 0;
            if (!button.Margin.Equals(default(Thickness))) button.Margin = default;
            if (!button.Padding.Equals(default(Thickness))) button.Padding = default;
            if (button.IsTabStop) button.IsTabStop = false;
            if (button.IsHitTestVisible) button.IsHitTestVisible = false;
        }
    }

    private static void KeepTextInView(TextBox input)
    {
        var viewer = FindDescendant<ScrollViewer>(input);
        if (viewer is null || viewer.HorizontalOffset <= 0.5) return;
        var text = input.Text ?? "";
        // Settings values fit once the delete glyph is gone. Longer text keeps the caret.
        if (text.Length == 0 || text.Length > 12) return;
        viewer.ChangeView(0, null, null, disableAnimation: true);
    }

    private static T? FindDescendant<T>(DependencyObject root) where T : DependencyObject
    {
        foreach (var item in EnumerateDescendants<T>(root))
            return item;
        return null;
    }

    private static IEnumerable<T> EnumerateDescendants<T>(DependencyObject root) where T : DependencyObject
    {
        // Popup.Child is hosted outside the ordinary visual subtree. NumberBox keeps
        // its popup spinner pair there, so include it explicitly rather than making
        // popup-mode icons silently miss their pointer help.
        if (root is Popup popup && popup.Child is DependencyObject popupChild)
        {
            if (popupChild is T popupMatch)
                yield return popupMatch;
            foreach (var nested in EnumerateDescendants<T>(popupChild))
                yield return nested;
        }

        var count = VisualTreeHelper.GetChildrenCount(root);
        for (var i = 0; i < count; i++)
        {
            var child = VisualTreeHelper.GetChild(root, i);
            if (child is T match)
                yield return match;
            foreach (var nested in EnumerateDescendants<T>(child))
                yield return nested;
        }
    }
}
