using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Data;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

// One source for recycled transcript templates, popups, and the live settings page.
[Bindable]
public sealed class ReadingTypography : DependencyObject, IValueConverter
{
    public static readonly DependencyProperty BodyFontSizeProperty = RegisterSize(nameof(BodyFontSize), 17);
    public static readonly DependencyProperty BodyLineHeightProperty = RegisterSize(nameof(BodyLineHeight), 33);
    public static readonly DependencyProperty InputFontSizeProperty = RegisterSize(nameof(InputFontSize), 15);
    public static readonly DependencyProperty UiFontSizeProperty = RegisterSize(nameof(UiFontSize), 14);
    public static readonly DependencyProperty LineSpacingPercentProperty = RegisterSize(nameof(LineSpacingPercent), 114);
    public static readonly DependencyProperty WrapCodeProperty = DependencyProperty.Register(nameof(WrapCode), typeof(bool), typeof(ReadingTypography), new PropertyMetadata(false));
    public static readonly DependencyProperty MessageSpacingProperty = DependencyProperty.Register(nameof(MessageSpacing), typeof(Thickness), typeof(ReadingTypography), new PropertyMetadata(new Thickness(0, 0, 0, 20)));

    public double BodyFontSize => (double)GetValue(BodyFontSizeProperty);
    public double BodyLineHeight => (double)GetValue(BodyLineHeightProperty);
    public double InputFontSize => (double)GetValue(InputFontSizeProperty);
    public double UiFontSize => (double)GetValue(UiFontSizeProperty);
    public double LineSpacingPercent => (double)GetValue(LineSpacingPercentProperty);
    public bool WrapCode => (bool)GetValue(WrapCodeProperty);
    public Thickness MessageSpacing => (Thickness)GetValue(MessageSpacingProperty);

    private static DependencyProperty RegisterSize(string name, double initial)
        => DependencyProperty.Register(name, typeof(double), typeof(ReadingTypography), new PropertyMetadata(initial));

    internal static double ParagraphHeight(ReadingLayoutPreferences preferences)
        => preferences.BodyFontSize * 24.0 / 14 * preferences.LineSpacingPercent / 100d;

    public void Apply(ReadingLayoutPreferences preferences)
    {
        SetValue(BodyFontSizeProperty, (double)preferences.BodyFontSize);
        SetValue(LineSpacingPercentProperty, preferences.LineSpacingPercent);
        SetValue(BodyLineHeightProperty, ParagraphHeight(preferences));
        SetValue(InputFontSizeProperty, (double)preferences.InputFontSize);
        SetValue(UiFontSizeProperty, (double)preferences.UiFontSize);
        SetValue(WrapCodeProperty, preferences.WrapCode);
        SetValue(MessageSpacingProperty, preferences.CompactDensity ? new Thickness(0, 0, 0, 12) : new Thickness(0, 0, 0, 20));
    }

    // Scale each role from the original graphite type ramp instead of making every label the same size.
    public static readonly DependencyProperty InterfaceSizeProperty = DependencyProperty.RegisterAttached(
        "InterfaceSize", typeof(double), typeof(ReadingTypography), new PropertyMetadata(0d, InterfaceSizeChanged));

    public static void SetInterfaceSize(DependencyObject element, double value) => element.SetValue(InterfaceSizeProperty, value);
    public static double GetInterfaceSize(DependencyObject element) => (double)element.GetValue(InterfaceSizeProperty);

    private static void InterfaceSizeChanged(DependencyObject sender, DependencyPropertyChangedEventArgs args)
    {
        if (sender is not FrameworkElement element || (double)args.NewValue <= 0) return;
        var sizeProperty = element is TextBlock ? TextBlock.FontSizeProperty : Control.FontSizeProperty;
        var scale = (ReadingTypography)Application.Current.Resources["ReadingTypeScale"];
        element.SetBinding(sizeProperty, new Binding
        {
            Source = scale,
            Path = new PropertyPath(nameof(UiFontSize)),
            Converter = scale,
            ConverterParameter = args.NewValue,
        });
    }

    public object Convert(object value, Type targetType, object parameter, string language)
        => (double)value * (double)parameter / 14;

    public object ConvertBack(object value, Type targetType, object parameter, string language)
        => throw new NotSupportedException();
}
