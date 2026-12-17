using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;

namespace QwenLocalChat_WinUI;

/// <summary>The shared introduction above each workspace's real input controls.</summary>
public sealed partial class WorkspaceIntroduction : UserControl
{
    public WorkspaceIntroduction()
    {
        InitializeComponent();
        SizeChanged += (_, _) => ArrangeIntroduction();
    }

    public string Section { get => SectionLabel.Text; set => SectionLabel.Text = value; }
    public string Heading { get => ChapterTitle.Text; set => ChapterTitle.Text = value; }
    public string Description
    {
        get => ChapterSubtitle.Text;
        set
        {
            ChapterSubtitle.Text = value;
            ToolTipService.SetToolTip(ChapterSubtitle, value);
        }
    }

    internal void SetArtwork(ImageSource? image)
    {
        ChapterImage.Source = image;
        var paper = ((SolidColorBrush)Application.Current.Resources["WindowBackgroundBrush"]).Color;
        foreach (var mask in new[] { ChapterEdgeHorizontal, ChapterEdgeVertical })
            foreach (var stop in mask.GradientStops)
            {
                var color = paper;
                color.A = stop.Color.A;
                stop.Color = color;
            }
        ArrangeIntroduction();
    }

    private void ArrangeIntroduction()
    {
        var width = ActualWidth;
        var height = ActualHeight;
        var roomy = width >= 530 && height >= 112;
        var wide = width >= 900 && height >= 132;
        var art = ChapterImage.Source != null && width >= 320 && height >= 70;
        ChapterArtwork.Visibility = art ? Visibility.Visible : Visibility.Collapsed;
        ChapterSpread.ColumnSpacing = art ? (wide ? 40 : roomy ? 28 : 12) : 0;
        ChapterArtwork.Width = art
            ? Math.Min(wide ? 420 : 310,
                Math.Min(width * .44, width - ChapterSpread.ColumnSpacing - (wide ? 350 : roomy ? 294 : 220)))
            : 0;
        ChapterArtwork.Height = Math.Min(height, wide ? 196 : roomy ? 136 : 82);
        ChapterSpread.Padding = new Thickness(0, 0, 0, height >= 210 ? 22 : height >= 154 ? 14 : 0);
        Copy.Spacing = wide ? 16 : roomy ? 13 : 6;
        ChapterTitle.FontSize = roomy ? 34 : height > 64 && width >= 217 ? 26 : 20;
        ChapterTitle.Visibility = string.IsNullOrEmpty(Heading) ? Visibility.Collapsed : Visibility.Visible;
        ChapterSubtitle.Visibility = height >= 87 && !string.IsNullOrEmpty(Description) ? Visibility.Visible : Visibility.Collapsed;
        ChapterSubtitle.MaxLines = height >= 112 ? 2 : 1;
        // Keep the chapter heading and artwork still when a narrow caption wraps.
        ChapterSubtitle.MinHeight = !roomy && ChapterSubtitle.MaxLines == 2
            && ChapterSubtitle.Visibility == Visibility.Visible ? ChapterSubtitle.LineHeight * 2 : 0;
        SectionLabel.MaxWidth = Math.Max(1, width - ChapterArtwork.Width - ChapterSpread.ColumnSpacing - 44);
        Kicker.Visibility = height >= 58 && !string.IsNullOrEmpty(Section) ? Visibility.Visible : Visibility.Collapsed;
        Copy.Visibility = height >= 31 ? Visibility.Visible : Visibility.Collapsed;
    }

    // Automatic cards can balance the introduction with their measured content.
    // A manually synchronized card instead keeps the natural-card tail as its
    // baseline, so the card top (and its resize handle) follows the drag.  At the
    // largest sizes the tail yields only after the content area's safe minimum.
    internal static void ArrangeTail(
        RowDefinition row,
        bool landing,
        double budget,
        FrameworkElement input,
        bool chat = false,
        double? manualCardHeight = null,
        double? naturalCardHeight = null,
        double minimumContentHeight = 0)
    {
        var tail = chat ? GridLength.Auto : new GridLength(0);
        if (landing && budget > 0)
        {
            // A wide column carries more of the empty-state composition, so leave
            // less unused height above it on a maximized display.
            double leadRatio = input.ActualWidth >= WorkspaceLayoutMetrics.LandingColumnPreferredWidth + 80
                ? .44 : .50;
            double lead = Math.Min(leadRatio * budget, Math.Max(0, budget - 206));
            double inputMargin = input.Margin.Top + input.Margin.Bottom;
            if (manualCardHeight is { } manualHeight && naturalCardHeight is { } naturalHeight)
            {
                double baselineTail = Math.Max(WorkspaceLayoutMetrics.MinimumLandingTailHeight,
                    budget - lead - naturalHeight - inputMargin);
                double availableTail = Math.Max(0,
                    budget - manualHeight - inputMargin - minimumContentHeight);
                tail = new GridLength(Math.Min(baselineTail, availableTail));
            }
            else
            {
                double inputHeight = input.ActualHeight + inputMargin;
                double free = Math.Max(0, budget - lead - inputHeight);
                if (!chat || free >= WorkspaceLayoutMetrics.MinimumLandingTailHeight)
                    tail = new GridLength(free);
            }
        }
        if (row.Height != tail)
            row.Height = tail;
    }
}
