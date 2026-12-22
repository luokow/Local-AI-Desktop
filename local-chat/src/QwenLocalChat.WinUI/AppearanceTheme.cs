using Microsoft.UI;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;
using Windows.UI;

namespace QwenLocalChat_WinUI;

// A popup is outside the owner's visual tree. Resolve its theme when it opens,
// including for dialogs created in code after the user switched palettes.
public sealed class DialogAppearance : DependencyObject
{
    public static readonly DependencyProperty FollowOwnerProperty = DependencyProperty.RegisterAttached(
        "FollowOwner", typeof(bool), typeof(DialogAppearance), new PropertyMetadata(false, OnFollowOwnerChanged));

    public static bool GetFollowOwner(DependencyObject obj) => (bool)obj.GetValue(FollowOwnerProperty);
    public static void SetFollowOwner(DependencyObject obj, bool value) => obj.SetValue(FollowOwnerProperty, value);

    private static void OnFollowOwnerChanged(DependencyObject obj, DependencyPropertyChangedEventArgs args)
    {
        if (obj is not ContentDialog dialog) return;
        dialog.Loading -= ApplyOwner;
        dialog.Loaded -= ApplyDefaultCommand;
        if (!(bool)args.NewValue) return;
        dialog.Loading += ApplyOwner;
        dialog.Loaded += ApplyDefaultCommand;
    }

    private static void ApplyDefaultCommand(object sender, RoutedEventArgs args)
    {
        // Opened can run before the popup attaches its visual tree, even one
        // dispatcher turn before the command buttons exist. Loaded also handles
        // a template that WinUI reattaches while opening the dialog.
        if (sender is not ContentDialog dialog || dialog.DefaultButton == ContentDialogButton.None) return;
        var action = (Style)Application.Current.Resources["DialogActionStyle"];
        var option = (Style)Application.Current.Resources["DialogOptionStyle"];
        if (dialog.DefaultButton != ContentDialogButton.Primary) dialog.PrimaryButtonStyle = option;
        // The visual state takes precedence over Button.Style itself. Apply the
        // same setters locally to the default template part, leaving its command,
        // enabled state, focus, label and automation peer owned by ContentDialog.
        var partName = dialog.DefaultButton + "Button";
        if (FindCommand(dialog) is Button command) ApplySetters(command, action);

        Button? FindCommand(DependencyObject element)
        {
            if (ReferenceEquals(element, dialog.Content)) return null;
            if (element is Button button && button.Name == partName) return button;
            for (var i = 0; i < VisualTreeHelper.GetChildrenCount(element); i++)
                if (FindCommand(VisualTreeHelper.GetChild(element, i)) is Button result) return result;
            return null;
        }
    }

    private static void ApplySetters(Button button, Style style)
    {
        if (style.BasedOn is Style basis) ApplySetters(button, basis);
        foreach (var setter in style.Setters.OfType<Setter>())
            button.SetValue(setter.Property, setter.Value);
    }

    private static void ApplyOwner(FrameworkElement sender, object args)
    {
        if (sender.XamlRoot?.Content is FrameworkElement root &&
            sender.ReadLocalValue(FrameworkElement.RequestedThemeProperty) == DependencyProperty.UnsetValue)
            sender.SetBinding(FrameworkElement.RequestedThemeProperty, new Microsoft.UI.Xaml.Data.Binding
            {
                Source = root, Path = new PropertyPath(nameof(FrameworkElement.RequestedTheme))
            });
    }
}

/// <summary>
/// Maps the persisted three-color appearance contract to the shared WinUI brush
/// instances. Updating brush colors in place keeps every StaticResource consumer
/// (including already-realized templates) in sync.
/// </summary>
public static class AppearanceTheme
{
    private static readonly Dictionary<string, Color> PineColors = [];
    private static bool _usePine;

    public static void Apply(AppearanceColors colors)
    {
        _usePine = colors == AppearanceCatalog.Presets[0].Colors;
        var rail = Parse(colors.Rail, ColorHelper.FromArgb(255, 24, 60, 53));
        var canvas = Parse(colors.Canvas, ColorHelper.FromArgb(255, 248, 246, 239));
        var accent = Parse(colors.Accent, ColorHelper.FromArgb(255, 36, 98, 79));
        bool grayscale = IsGray(rail) && IsGray(canvas) && IsGray(accent);
        bool dark = Luminance(canvas) < 0.179;
        var primary = Contrast(canvas);
        var surface = dark ? DarkSurface(canvas, 0.06) : Mix(canvas, Colors.White, 0.60);
        var raised = dark ? DarkSurface(canvas, 0.09) : Mix(canvas, Colors.White, 0.76);
        var secondary = Subtle(primary, canvas, dark ? 0.27 : 0.26, raised);
        var muted = Subtle(primary, canvas, dark ? 0.40 : 0.36, raised);
        var border = Mix(primary, canvas, dark ? 0.84 : 0.87);
        var strongBorder = Mix(primary, canvas, dark ? 0.44 : 0.67);
        var railText = Contrast(rail);
        var railSelected = SelectedSurface(rail, railText, accent);
        var railSecondary = Subtle(railText, rail, 0.21, Mix(rail, railSelected, 0.56));
        var railDivider = Mix(railText, rail, 0.76);
        // With a light rail the text is dark. Keep the secondary new-session
        // action on a light surface rather than mixing two dark inks together.
        var railAction = !dark && Luminance(rail) >= 0.179
            ? Mix(rail, canvas, 0.82)
            : Mix(accent, railText, dark ? 0.40 : 0.76);
        var videoCanvas = dark ? Mix(rail, Colors.Black, 0.28) : Mix(accent, Colors.Black, 0.50);

        Set("ChapterRuleBrush", accent);
        Set("ChapterKickerBrush", Ratio(accent, canvas) >= 4.5 ? accent : secondary);
        var heading = Mix(primary, accent, dark ? 0.22 : 0.32);
        Set("ChapterInkBrush", Ratio(heading, canvas) >= 4.5 ? heading : primary);
        void SetChip(string chip, Color hue)
        {
            var fill = Mix(hue, canvas, dark ? 0.92 : 0.88);
            var ink = Mix(hue, Contrast(fill), dark ? 0.63 : 0.45);
            Set(chip + "FillBrush", fill);
            Set(chip + "InkBrush", Ratio(ink, fill) >= 4.5 ? ink : Contrast(fill));
        }
        SetChip("Notes", accent);
        SetChip("Edit", grayscale ? accent : ColorHelper.FromArgb(255, 205, 119, 78));
        SetChip("Compare", grayscale ? accent : ColorHelper.FromArgb(255, 75, 129, 145));
        Set("WindowBackgroundBrush", canvas);
        Set("SurfaceBrush", surface);
        Set("RaisedBrush", raised);
        // Recess the image surround and keep the reading panel below the inspector.
        // Both follow the user's canvas, including custom palettes.
        Set("StarterFillBrush", dark ? DarkSurface(canvas, .015) : surface);
        Set("StudioMatBrush", dark ? Mix(canvas, Colors.Black, .08) : raised);
        Set("WorkspacePanelBrush", dark ? DarkSurface(canvas, .036) : surface);
        Set("WorkspaceRuleBrush", dark ? Mix(canvas, primary, .086) : border);
        Set("ChoiceTrackBrush", dark ? Mix(canvas, Colors.Black, .10) : Mix(canvas, primary, .075));
        Set("ChoiceSelectedBrush", dark ? Mix(canvas, primary, .16) : Colors.White);
        Set("BorderBrush", border);
        Set("StrongBorderBrush", strongBorder);
        Set("ReadingEdgeBrush", dark ? Mix(canvas, primary, .103) : border);
        Set("ComposerSurfaceBrush", surface);
        Set("ComposerEdgeBrush", dark ? Mix(canvas, primary, .108) : Mix(border, primary, .04));
        Set("TextPrimaryBrush", primary);
        Set("TextSecondaryBrush", secondary);
        Set("TextMutedBrush", muted);
        Set("AccentBrush", accent);
        Set("PrimaryActionFillBrush", accent);
        Set("PrimaryActionBorderBrush", accent);
        Set("PrimaryActionTextBrush", Contrast(accent));
        Set("SystemAccentColorBrush", accent);
        Set("AccentFillColorDefaultBrush", accent);
        Set("AccentFillColorSecondaryBrush", Mix(accent, canvas, 0.80));
        Set("AccentFillColorTertiaryBrush", Mix(accent, canvas, 0.66));
        // WinUI renders selected text with a light foreground.  A pale accent
        // wash looks pleasant at rest but makes that foreground unreadable, so
        // darken only the selection surface until white keeps text contrast.
        Set("SelectionHighlightBrush", ReadableSelection(accent));
        Set("DangerBrush", dark ? ColorHelper.FromArgb(255, 235, 118, 111) : ColorHelper.FromArgb(255, 185, 74, 72));
        Set("WarningBrush", dark ? ColorHelper.FromArgb(255, 239, 183, 102) : ColorHelper.FromArgb(255, 139, 83, 24));
        var userMessage = Mix(accent, canvas, dark ? 0.85 : 0.89);
        Set("UserMessageBrush", Ratio(primary, userMessage) >= 4.5 ? userMessage : surface);
        Set("RailBrush", rail);
        Set("RailTextBrush", railText);
        Set("RailSecondaryTextBrush", railSecondary);
        Set("RailSelectedBrush", railSelected);
        Set("RailCommandBrush", WithOpacity(railText, 18));
        Set("RailCommandEdgeBrush", WithOpacity(railText, 36));
        Set("RailDividerBrush", railDivider);
        Set("RailActionBrush", railAction);
        Set("PreviewMatBrush", Mix(canvas, Colors.Black, dark ? .35 : .095));
        Set("VideoCanvasBrush", videoCanvas);
        Set("VideoGuideBrush", Mix(Contrast(videoCanvas), videoCanvas, 0.30));
        Set("VideoCanvasTextBrush", Contrast(videoCanvas));
        Set("HanhuaDeskBrush", Mix(accent, surface, 0.88));
        Set("HanhuaMarkBrush", Mix(accent, surface, 0.48));
        ApplyMaterial("InputMaterial", Color("ComposerSurfaceBrush"));
        ApplyMaterial("RailMaterial", Color("RailBrush"));
        // Soft reflections remain legible on dark paper and asymmetric custom palettes.
        var input = ((LinearGradientBrush)Application.Current.Resources["InputReflection"]).GradientStops;
        input[0].Color = WithOpacity(Colors.White, dark ? 5 : 40);
        input[1].Color = WithOpacity(accent, dark ? 3 : 2);
        input[3].Color = WithOpacity(accent, dark ? 6 : 5);
        var pane = ((LinearGradientBrush)Application.Current.Resources["RailReflection"]).GradientStops;
        pane[0].Color = WithOpacity(Colors.White, Luminance(rail) < .179 ? 34 : 56);
        pane[3].Color = WithOpacity(Mix(accent, railText, .27), 40);

        var requestedTheme = dark ? ElementTheme.Dark : ElementTheme.Light;
        foreach (var window in App.WorkspaceWindows)
            window.ApplyAppearanceTheme(requestedTheme, primary, accent);
    }

    private static Color WithOpacity(Color color, int alpha) =>
        ColorHelper.FromArgb((byte)alpha, color.R, color.G, color.B);

    private static void ApplyMaterial(string key, Color color)
    {
        var material = (AcrylicBrush)Application.Current.Resources[key];
        material.FallbackColor = color;
        material.TintColor = color;
    }

    public static Color Color(string key) =>
        Application.Current.Resources[key] is SolidColorBrush brush
            ? brush.Color
            : Colors.Black;

    private static void Set(string key, Color color)
    {
        var brush = (SolidColorBrush)Application.Current.Resources[key];
        PineColors.TryAdd(key, brush.Color);
        var target = _usePine ? PineColors[key] : color;
        if (!brush.Color.Equals(target)) brush.Color = target;
    }

    private static Color Parse(string? value, Color fallback)
    {
        var hex = value?.Trim().TrimStart('#');
        if (hex is null || hex.Length is not (6 or 8) || !uint.TryParse(hex, System.Globalization.NumberStyles.HexNumber, null, out var number))
            return fallback;
        return hex.Length == 6
            ? ColorHelper.FromArgb(255, (byte)(number >> 16), (byte)(number >> 8), (byte)number)
            : ColorHelper.FromArgb((byte)(number >> 24), (byte)(number >> 16), (byte)(number >> 8), (byte)number);
    }

    private static Color Mix(Color source, Color target, double amount) =>
        ColorHelper.FromArgb(
            (byte)Math.Round(source.A + (target.A - source.A) * amount),
            (byte)Math.Round(source.R + (target.R - source.R) * amount),
            (byte)Math.Round(source.G + (target.G - source.G) * amount),
            (byte)Math.Round(source.B + (target.B - source.B) * amount));

    private static bool IsGray(Color color) => color.R == color.G && color.G == color.B;

    // A single, quiet wash. Even an accent identical to the rail must show selection.
    // Reverse the wash on mid-tone custom rails before sacrificing text contrast.
    private static Color SelectedSurface(Color rail, Color ink, Color accent)
    {
        bool darkRail = Luminance(rail) < 0.179;
        var tinted = Mix(rail, accent, 0.10);
        var fill = Mix(tinted, ink, darkRail ? 0.18 : 0.14);
        if (Ratio(ink, fill) >= 4.5 && Ratio(rail, fill) >= 1.30) return fill;
        return Mix(rail, darkRail ? Colors.Black : Colors.White, 0.32);
    }

    private static Color Contrast(Color background)
    {
        var ink = IsGray(background) ? ColorHelper.FromArgb(255, 28, 28, 28) : ColorHelper.FromArgb(255, 28, 35, 40);
        return Luminance(background) < 0.179 ? Colors.White :
            Ratio(ink, background) >= 4.5 ? ink : Colors.Black;
    }

    private static Color DarkSurface(Color canvas, double amount)
    {
        var color = Mix(canvas, Colors.White, amount);
        return Ratio(Colors.White, color) >= 4.5 ? color : Mix(canvas, Colors.Black, amount);
    }

    private static Color Subtle(Color ink, Color background, double amount, Color surface)
    {
        for (var a = amount; a > 0; a -= 0.02)
        {
            var color = Mix(ink, background, a);
            if (Ratio(color, background) >= 4.5 && Ratio(color, surface) >= 4.5)
                return color;
        }
        return ink;
    }

    private static Color ReadableSelection(Color accent)
    {
        for (var darkening = 0d; darkening <= 0.80; darkening += 0.04)
        {
            var candidate = Mix(accent, Colors.Black, darkening);
            if (Ratio(Colors.White, candidate) >= 4.5) return candidate;
        }
        return Colors.Black;
    }

    private static double Ratio(Color first, Color second)
    {
        var a = Luminance(first) + 0.05;
        var b = Luminance(second) + 0.05;
        return Math.Max(a,b) / Math.Min(a,b);
    }

    private static double Luminance(Color color) =>
        (0.2126 * Linear(color.R) + 0.7152 * Linear(color.G) + 0.0722 * Linear(color.B));

    private static double Linear(byte channel)
    {
        var value = channel / 255.0;
        return value <= 0.04045 ? value / 12.92 : Math.Pow((value + 0.055) / 1.055, 2.4);
    }
}
