using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Hosting;

namespace QwenLocalChat_WinUI;

/// <summary>The shared introduction above each workspace's real input controls.</summary>
public sealed partial class WorkspaceIntroduction : UserControl
{
    private Button? _homeEditButton;
    private bool _pointerInIntroduction;

    public WorkspaceIntroduction()
    {
        InitializeComponent();
        SizeChanged += (_, _) => ArrangeIntroduction();
        ChapterSubtitle.RegisterPropertyChangedCallback(TextBlock.FontSizeProperty, (_, _) => ArrangeIntroduction());
        PointerEntered += (_, _) =>
        {
            _pointerInIntroduction = true;
            SetHomeEditVisibility(true);
        };
        PointerExited += (_, _) =>
        {
            _pointerInIntroduction = false;
            SetHomeEditVisibility(_homeEditButton?.FocusState == FocusState.Keyboard);
        };
    }

    internal void ConnectHomeEditor(Action edit, Action? createShortcut = null)
    {
        var title = UiLanguage.Pick("编辑本页首页", "Edit this home page");
        var button = new Button
        {
            Style = (Style)Application.Current.Resources["QuietToolbarButtonStyle"],
            Content = new FontIcon { Glyph = "\uE70F", FontSize = 13 },
            MinWidth = 30, MinHeight = 30, Padding = new Thickness(5),
            Margin = new Thickness(0, 4, 8, 0),
            HorizontalAlignment = HorizontalAlignment.Right,
            VerticalAlignment = VerticalAlignment.Top,
            Opacity = 0,
        };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetAutomationId(button, "EditWorkspaceHome");
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(button, title);
        ToolTipService.SetToolTip(button, title);
        button.Click += (_, _) => edit();
        button.GotFocus += (_, _) => SetHomeEditVisibility(true);
        button.LostFocus += (_, _) => SetHomeEditVisibility(_pointerInIntroduction);
        // Keep the landing copy geometrically centered.  This command remains
        // keyboard reachable at the edge of the introduction and in its context menu.
        _homeEditButton = button;
        Grid.SetRow(button, 1);
        ChapterSpread.Children.Add(button);

        var menu = new MenuFlyout();
        var change = new MenuFlyoutItem { Text = title };
        change.Click += (_, _) => DispatcherQueue.TryEnqueue(() => edit());
        menu.Items.Add(change);
        if (createShortcut is not null)
        {
            var add = new MenuFlyoutItem { Text = UiLanguage.Pick("新建快捷模块", "New shortcut") };
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetAutomationId(add, "NewHomeShortcutFromMenu");
            add.Click += (_, _) => createShortcut();
            menu.Items.Add(add);
        }
        ContextFlyout = menu;
        ChapterSpread.Background = (Brush)Application.Current.Resources["TransparentBrush"];
    }

    private void SetHomeEditVisibility(bool visible)
    {
        if (_homeEditButton is not null)
            _homeEditButton.Opacity = visible ? 0.82 : 0;
    }

    public string Section { get => SectionLabel.Text; set => SectionLabel.Text = value; }
    public string Heading { get => ChapterTitle.Text; set { ChapterTitle.Text = value; ArrangeIntroduction(); } }
    public string Description
    {
        get => ChapterSubtitle.Text;
        set
        {
            ChapterSubtitle.Text = value;
            ToolTipService.SetToolTip(ChapterSubtitle, value);
            ArrangeIntroduction();
        }
    }

    internal void SetArtwork(ImageSource? image, string artworkId)
    {
        bool changed = !ReferenceEquals(ChapterImage.Source, image);
        ChapterImage.Stretch = AppearanceController.ArtworkStretch(artworkId);
        // Built-ins already have transparent edges. Keep soft edges only
        // for rectangular uploads and older full-bleed artwork.
        ArtworkSideFade.Visibility = ArtworkEndFade.Visibility =
            ChapterImage.Stretch == Stretch.Uniform ? Visibility.Collapsed : Visibility.Visible;
        ChapterImage.Source = image;
        // ArtworkBitmap is stream-backed. Its UriSource is empty for built-ins and uploads alike.
        CinemaAtmosphere.Visibility = image is not null && artworkId == "cinema" ? Visibility.Visible : Visibility.Collapsed;
        PineAtmosphere.Visibility = image is not null && artworkId == "pine" ? Visibility.Visible : Visibility.Collapsed;
        OrbitAtmosphere.Visibility = image is not null && artworkId == "orbit" ? Visibility.Visible : Visibility.Collapsed;
        var paper = ((SolidColorBrush)Application.Current.Resources["WindowBackgroundBrush"]).Color;
        foreach (var mask in new[] { ChapterEdgeHorizontal, ChapterEdgeVertical })
            foreach (var stop in mask.GradientStops)
            {
                var color = paper;
                color.A = stop.Color.A;
                stop.Color = color;
            }
        ArrangeIntroduction();
        if (changed && image is not null && IsLoaded) RevealArtwork();
    }

    internal bool SimpleChatHome { get; set; }

    private bool _externalPreview;

    // The video canvas supplies its own picture and caption. Keep this control's
    // edit button, focus handling and context menu available on that canvas.
    internal void UseExternalPreview(bool enabled)
    {
        if (_externalPreview == enabled) return;
        _externalPreview = enabled;
        ChapterSpread.VerticalAlignment = enabled ? VerticalAlignment.Stretch : VerticalAlignment.Center;
        Copy.Visibility = enabled ? Visibility.Collapsed : Visibility.Visible;
        if (_homeEditButton is not null) Grid.SetRow(_homeEditButton, enabled ? 0 : 1);
        ArrangeIntroduction();
    }

    private void ArrangeIntroduction()
    {
        if (_externalPreview)
        {
            ChapterArtwork.Visibility = Visibility.Collapsed;
            return;
        }
        var width = ActualWidth;
        var height = ActualHeight;
        var roomy = width >= 530 && height >= 112;
        var wide = width >= 700 && height >= 156;
        // Let the banner shrink all the way to zero. A change in caption
        // alignment or the appearance of the section label must not resize it.
        const double compactSpread = 207; // 130 illustration + 77 for the title and spacing
        double extraInset = wide ? Math.Clamp((height - compactSpread) / 2, 0, 14) : 0;
        // Custom copy needs 43 more DIP once the section label fits at 245.
        // Hold the art at the same size while reserving that space.
        double caption = SimpleChatHome ? 77 + extraInset : Math.Clamp(height - 117, 85, 128);
        double artBudget = Math.Clamp(height - caption, 0, SimpleChatHome ? 165 : 166);
        bool art = ChapterImage.Source != null && width >= 268 && artBudget > 0;
        ChapterArtwork.Visibility = art ? Visibility.Visible : Visibility.Collapsed;
        ChapterSpread.RowSpacing = art ? Math.Min(artBudget, Math.Clamp(5 + (height - 235) * .3, 5, 11)) : 0;
        bool anchor = SimpleChatHome && (height >= 265 || (art && wide && height >= compactSpread));
        double inset = anchor ? (wide ? 8 + extraInset : 22) : 0;
        ChapterSpread.VerticalAlignment = anchor ? VerticalAlignment.Bottom : VerticalAlignment.Center;
        ChapterSpread.Margin = new Thickness(0, 0, 0, inset);
        ChapterArtwork.Width = art ? Math.Min(width * .76, artBudget * 2) : 0;
        ChapterArtwork.Height = art ? ChapterArtwork.Width / 2 : 0;
        ChapterSpread.Padding = new Thickness(0);
        // Reserve the same clearance on both sides of the text when the
        // edit affordance shares this row. A hover never reflows the copy.
        // On narrow landings keep the editor next to the artwork. The full
        // caption can then use the width below it without a permanent side gutter.
        bool editByArt = art && width < 530;
        if (_homeEditButton is not null) Grid.SetRow(_homeEditButton, editByArt ? 0 : 1);
        Copy.MaxWidth = Math.Max(1, Math.Min(620, width - (_homeEditButton is null || editByArt ? 24 : 84)));
        // A tight, centered TextBlock can round its measured width down at
        // fractional font sizes and wrap the last characters during a drag.
        // Center the text in the available column instead.
        ChapterTitle.Width = Copy.MaxWidth;
        Copy.Spacing = height >= 245 ? 8 : 4;
        // Interpolate the heading too, so crossing the former 156 DIP step
        // does not displace the picture and title as a unit.
        ChapterTitle.FontSize = width >= 700 && roomy
            ? 28 + (SimpleChatHome ? 10 : 4) * Math.Clamp((height - 124) / 32, 0, 1)
            : roomy ? 28 : height > 64 && width >= 217 ? 26 : 20;
        ChapterTitle.Padding = PunctuationInset(ChapterTitle);
        ChapterSubtitle.Padding = PunctuationInset(ChapterSubtitle);
        ChapterTitle.Visibility = string.IsNullOrEmpty(Heading) ? Visibility.Collapsed : Visibility.Visible;
        ChapterSubtitle.Visibility = !SimpleChatHome && height >= 87 && !string.IsNullOrEmpty(Description) ? Visibility.Visible : Visibility.Collapsed;
        ChapterSubtitle.MaxLines = height >= 112 ? 2 : 1;
        // Keep the chapter heading and artwork still when a narrow caption wraps.
        ChapterSubtitle.MinHeight = !roomy && ChapterSubtitle.MaxLines == 2
            && ChapterSubtitle.Visibility == Visibility.Visible ? ChapterSubtitle.LineHeight * 2 : 0;
        SectionLabel.MaxWidth = Math.Max(1, Math.Min(width - 84, Copy.MaxWidth - 84));
        Kicker.Visibility = !SimpleChatHome && height >= (art ? 245 : 108) && !string.IsNullOrEmpty(Section) ? Visibility.Visible : Visibility.Collapsed;
        Copy.Visibility = height >= 31 ? Visibility.Visible : Visibility.Collapsed;
        if (Copy.Visibility != Visibility.Visible || width <= 0) return;

        // A wrapped heading and a scaled caption may need more than the nominal
        // two lines. Only show complete lines within the space above the handle.
        var limit = new Windows.Foundation.Size(Math.Max(1, Copy.MaxWidth), double.PositiveInfinity);
        bool Fits()
        {
            Copy.Measure(limit);
            return Copy.DesiredSize.Height + (art ? ChapterArtwork.Height + ChapterSpread.RowSpacing : 0) + 3 <= height;
        }
        ChapterTitle.MaxLines = 0;
        if (Fits()) return;
        Kicker.Visibility = Visibility.Collapsed;
        if (Fits()) return;
        ChapterSubtitle.MinHeight = 0;
        ChapterSubtitle.MaxLines = 1;
        if (Fits()) return;
        ChapterSubtitle.Visibility = Visibility.Collapsed;
        if (Fits()) return;
        ChapterTitle.FontSize = 20;
        if (!Fits())
        {
            ChapterTitle.MaxLines = 1;
            if (art) ChapterArtwork.Visibility = Visibility.Collapsed;
        }
    }

    // A full-width terminal mark leaves most of its final cell blank.
    // Balance that whitespace without modifying the editable string.
    private static Thickness PunctuationInset(TextBlock text)
        => text.Text is { Length: > 0 } value && value[^1] is '？' or '！' or '。'
            ? new Thickness(Math.Round(text.FontSize * .45), 0, 0, 0) : new Thickness(0);

    internal bool InterfaceMotion { get; set; } = true;

    private void RevealArtwork()
    {
        var visual = ElementCompositionPreview.GetElementVisual(ChapterArtwork);
        visual.StopAnimation("Opacity");
        visual.StopAnimation("Scale");
        visual.Opacity = 1;
        visual.Scale = System.Numerics.Vector3.One;
        if (!InterfaceMotion || !new Windows.UI.ViewManagement.UISettings().AnimationsEnabled) return;
        var compositor = visual.Compositor;
        var ease = compositor.CreateCubicBezierEasingFunction(new(0.18f, 0), new(0.24f, 1));
        var reveal = compositor.CreateScalarKeyFrameAnimation();
        reveal.InsertKeyFrame(0, 0.46f);
        reveal.InsertKeyFrame(1, 1, ease);
        reveal.Duration = TimeSpan.FromMilliseconds(245);
        visual.StartAnimation("Opacity", reveal);
        // Keep the heading, text and input fixed. Only the illustration settles into place.
        visual.CenterPoint = new((float)ChapterArtwork.Width / 2, (float)ChapterArtwork.Height / 2, 0);
        var settle = compositor.CreateVector3KeyFrameAnimation();
        settle.InsertKeyFrame(0, new(0.98f, 0.98f, 1));
        settle.InsertKeyFrame(1, System.Numerics.Vector3.One, ease);
        settle.Duration = TimeSpan.FromMilliseconds(310);
        visual.StartAnimation("Scale", settle);
        foreach (var layer in new[] { CinemaAtmosphere, PineAtmosphere, OrbitAtmosphere })
        {
            if (layer.Visibility != Visibility.Visible) continue;
            var detail = ElementCompositionPreview.GetElementVisual(layer);
            var light = compositor.CreateScalarKeyFrameAnimation();
            light.InsertKeyFrame(0, 0);
            light.InsertKeyFrame(.4f, 1, ease);
            light.InsertKeyFrame(.69f, .46f);
            light.InsertKeyFrame(1, (float)layer.Opacity);
            light.Duration = TimeSpan.FromMilliseconds(1650);
            detail.StartAnimation("Opacity", light);
            if (layer != OrbitAtmosphere)
            {
                ElementCompositionPreview.SetIsTranslationEnabled(layer, true);
                var drift = compositor.CreateVector3KeyFrameAnimation();
                drift.InsertKeyFrame(0, new(-16, layer == PineAtmosphere ? 4 : 12, 0));
                drift.InsertKeyFrame(1, System.Numerics.Vector3.Zero, ease);
                drift.Duration = TimeSpan.FromMilliseconds(1850);
                detail.StartAnimation("Translation", drift);
            }
        }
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
                ? .55 : .56;
            double lead = Math.Min(leadRatio * budget, Math.Max(0, budget - 200));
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
                // Keep a stable tool row even when typing hides chat shortcuts.
                // Every workspace reserves the same space, subject to the content floor.
                double available = Math.Max(0, budget - inputHeight - minimumContentHeight);
                tail = new GridLength(Math.Min(available, Math.Max(free, WorkspaceLayoutMetrics.MinimumLandingTailHeight)));
            }
        }
        if (row.Height != tail)
            row.Height = tail;
    }
}
