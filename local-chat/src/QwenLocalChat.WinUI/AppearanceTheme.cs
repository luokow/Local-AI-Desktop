using Microsoft.UI;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;
using Windows.UI;

namespace QwenLocalChat_WinUI;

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
        var railSelected = grayscale ? Mix(rail, railText, 0.18) : Mix(accent, rail, 0.78);
        if (Ratio(railText, railSelected) < 4.5) railSelected = rail;
        var railSecondary = Subtle(railText, rail, 0.24, railSelected);
        var railDivider = Mix(railText, rail, 0.76);
        // With a light rail the text is dark. Keep the secondary new-session
        // action on a light surface rather than mixing two dark inks together.
        var railAction = !dark && Luminance(rail) >= 0.179
            ? Mix(rail, canvas, 0.82)
            : Mix(accent, railText, dark ? 0.40 : 0.76);
        var videoCanvas = dark ? Mix(rail, Colors.Black, 0.28) : Mix(accent, Colors.Black, 0.50);

        Set("ChapterRuleBrush", accent);
        Set("ChapterKickerBrush", Ratio(accent, canvas) >= 4.5 ? accent : secondary);
        Set("ChapterInkBrush", primary);
        void SetChip(string chip, Color hue)
        {
            var fill = Mix(hue, canvas, dark ? 0.80 : 0.88);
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
        Set("BorderBrush", border);
        Set("StrongBorderBrush", strongBorder);
        Set("ReadingEdgeBrush", border);
        Set("ComposerSurfaceBrush", surface);
        Set("ComposerEdgeBrush", border);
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
        Set("RailDividerBrush", railDivider);
        Set("RailActionBrush", railAction);
        Set("RailActionTextBrush", Contrast(railAction));
        Set("VideoCanvasBrush", videoCanvas);
        Set("VideoGuideBrush", Mix(Contrast(videoCanvas), videoCanvas, 0.30));
        Set("VideoCanvasTextBrush", Contrast(videoCanvas));
        Set("HanhuaDeskBrush", Mix(accent, surface, 0.88));
        Set("HanhuaMarkBrush", Mix(accent, surface, 0.48));

        var requestedTheme = dark ? ElementTheme.Dark : ElementTheme.Light;
        if (App.Window is MainWindow window)
            window.ApplyAppearanceTheme(requestedTheme, primary, accent);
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
