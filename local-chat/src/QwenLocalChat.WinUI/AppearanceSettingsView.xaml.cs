using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using Microsoft.UI.Xaml.Media.Animation;
using QwenLocalChat.Core;
using Windows.UI;

namespace QwenLocalChat_WinUI;

public sealed record ThemeCard(string Name, string Description, ImageBrush Artwork, Brush RailBrush, Brush CanvasBrush, Brush AccentBrush, Visibility SelectionMark);

public sealed partial class AppearanceSettingsView : UserControl
{
    // Null fields deliberately follow the latest effective (global or persisted
    // workspace) value. Drafts therefore survive an unrelated theme change.
    private sealed record WorkspaceArtworkDraft(string Workspace, string? ArtworkId, string? Placement, double? Opacity);

    private bool _refreshing = true;
    private AppearanceColors? _draftColors;
    private AppearanceColors? _draftBaseColors;
    private string? _draftPaletteId;
    private string? _pendingFeedback;
    private string? _editingStyleId;
    private bool _showingStyleDraftPreview;
    private readonly Dictionary<string, WorkspaceArtworkDraft> _workspaceArtworkDrafts = new(StringComparer.Ordinal);
    // A home editor can save newer values while the settings page is closed.
    // Null tracks an untouched field, while an explicit empty string hides text.
    private sealed record PageDraft(string? Section = null, string? Heading = null, string? Description = null,
        string? Idle = null, string? Action = null, string? Entry = null);
    private readonly Dictionary<string, PageDraft> _pageTextDrafts = new(StringComparer.Ordinal);
    private string _workspaceArtworkWorkspace = "chat";
    private string _pageTextWorkspace = "chat";
    // A ComboBox or RadioButtons selection is still being dispatched when its
    // handler commits the new appearance. Rebuilding that same native control
    // from the synchronous Changed event corrupts the active selection session.
    private bool _updatingDirectAppearanceSelection;
    private long _directSelectionRevision;
    private bool _interfaceMotion = true;
    private bool _syncingMotionToggle;
    private bool _syncingArtworkToggle;

    // The settings host owns persistence. This page owns the immediately visible
    // state and reports an explicit user change without feeding host updates back.
    internal event Action<bool>? MotionChanged;

    public AppearanceSettingsView()
    {
        InitializeComponent();
        // The closed disclosure reads as a caption below the four presets.
        // Open the native expander to the full gallery width, including on keyboard activation.
        MoreThemesExpander.RegisterPropertyChangedCallback(Expander.IsExpandedProperty, (_, _) =>
        {
            MoreThemesExpander.HorizontalAlignment = MoreThemesExpander.IsExpanded
                ? HorizontalAlignment.Stretch : HorizontalAlignment.Center;
            if (MoreThemesExpander.IsExpanded)
                DispatcherQueue.TryEnqueue(ShowActivePreset);
        });
        WorkspaceArtworkBackgroundExpander.Expanding += (_, _) => PreviewWorkspace(_workspaceArtworkWorkspace);
        HomePageTextExpander.Expanding += (_, _) => PreviewWorkspace(_pageTextWorkspace);
        AppearanceHero.SizeChanged += (_, _) => UpdateFixedPreviewMode();
        AppearanceFeedbackHost.SizeChanged += (_, _) => UpdateFixedPreviewMode();
        foreach (var field in new[] { StyleNameBox, StyleRailColorBox, StyleCanvasColorBox, StyleAccentColorBox })
            field.TextChanged += (_, _) =>
            {
                StyleEditorHint.Text = string.Empty;
                UpdateStyleDraftPreview();
            };
        StyleArtworkPicker.SelectionChanged += (_, _) => UpdateStyleDraftPreview();
        StyleIconPicker.SelectionChanged += (_, _) => UpdateStyleDraftPreview();
        StylePlacementBox.SelectionChanged += (_, _) => UpdateStyleDraftPreview();
        StyleEditorHint.RegisterPropertyChangedCallback(TextBlock.TextProperty, (_, _) =>
            StyleEditorHint.Visibility = string.IsNullOrEmpty(StyleEditorHint.Text) ? Visibility.Collapsed : Visibility.Visible);
        ConnectStyleColor(StyleRailSwatch, StyleRailColorBox);
        ConnectStyleColor(StyleCanvasSwatch, StyleCanvasColorBox);
        ConnectStyleColor(StyleAccentSwatch, StyleAccentColorBox);
        AppearanceFeedbackText.RegisterPropertyChangedCallback(TextBlock.TextProperty, (_, _) =>
        {
            ToolTipService.SetToolTip(AppearanceFeedbackText, AppearanceFeedbackText.Text);
            AppearanceFeedbackHost.Visibility = string.IsNullOrWhiteSpace(AppearanceFeedbackText.Text)
                ? Visibility.Collapsed
                : Visibility.Visible;
        });
        Loaded += AppearanceSettingsView_Loaded;
        Unloaded += AppearanceSettingsView_Unloaded;
    }

    private void AppearanceSettingsView_Loaded(object sender, RoutedEventArgs e)
    {
        AppearanceController.Changed += Controller_Changed;
        AppearanceController.ImageReadFailed += ShowImageWarning;
        Refresh();
    }

    private void AppearanceSettingsView_Unloaded(object sender, RoutedEventArgs e)
    {
        ClearStyleDraftPreview();
        AppearanceController.Changed -= Controller_Changed;
        AppearanceController.ImageReadFailed -= ShowImageWarning;
    }

    private void ShowImageWarning()
        => _briefFeedback.Update(AppearanceFeedbackText, null, AppearanceController.Warning);

    /// <summary>Uses the shared layout preference, then defers to Windows' reduced-motion setting.</summary>
    public void SetInterfaceMotion(bool enabled)
    {
        _interfaceMotion = enabled;
        SyncMotionToggle();
        ApplyMotionPreference();
    }

    private void AppearanceMotionToggle_Toggled(object sender, RoutedEventArgs e)
    {
        if (_syncingMotionToggle) return;
        _interfaceMotion = AppearanceMotionToggle.IsOn;
        ApplyMotionPreference();
        MotionChanged?.Invoke(_interfaceMotion);
    }

    private void AppearanceArtworkToggle_Toggled(object sender, RoutedEventArgs e)
    {
        if (_syncingArtworkToggle || _refreshing) return;
        var visible = AppearanceArtworkToggle.IsOn;
        TryApply(() => AppearanceController.SetArtworkVisible(visible),
            UiLanguage.Pick(visible ? "已显示题图。" : "已隐藏题图。", visible ? "Artwork shown." : "Artwork hidden."));
    }

    private void SyncArtworkToggle(AppearancePreferences preferences)
    {
        if (AppearanceArtworkToggle is null) return;
        // A persisted blank selection remains visibly off; turning the switch
        // on resolves a safe theme image in the core model.
        bool showArtwork = preferences.ShowArtwork && preferences.HasConfiguredArtwork;
        if (AppearanceArtworkToggle.IsOn == showArtwork) return;
        _syncingArtworkToggle = true;
        try
        {
            AppearanceArtworkToggle.IsOn = showArtwork;
        }
        finally
        {
            _syncingArtworkToggle = false;
        }
    }

    private void SyncMotionToggle()
    {
        if (AppearanceMotionToggle is null || AppearanceMotionToggle.IsOn == _interfaceMotion) return;
        _syncingMotionToggle = true;
        try
        {
            AppearanceMotionToggle.IsOn = _interfaceMotion;
        }
        finally
        {
            _syncingMotionToggle = false;
        }
    }

    private void Controller_Changed()
    {
        if (_updatingDirectAppearanceSelection) return;
        var feedback = _pendingFeedback;
        _pendingFeedback = null;
        Refresh(feedback);
    }

    private void AppearanceRoot_SizeChanged(object sender, SizeChangedEventArgs e)
        => UpdateAppearanceLayout(e.NewSize.Width);

    private readonly BriefFeedback _briefFeedback = new();

    public void Refresh(string? feedback = null)
    {
        _refreshing = true;
        try
        {
            var preferences = AppearanceController.Current;
            UpdateArtworkPresentation(preferences);
            CurrentRailSwatch.Background = Brush(preferences.Colors.Rail);
            CurrentCanvasSwatch.Background = Brush(preferences.Colors.Canvas);
            CurrentAccentSwatch.Background = Brush(preferences.Colors.Accent);
            // Fixed examples never read the user's conversation or draft.
            PreviewQuestionText.Text = UiLanguage.Pick("雨停了，我们一起去江边书店吧。", "The rain stopped. Shall we walk to the bookshop?");
            PreviewReplyText.Text = UiLanguage.Pick("她把伞搁在门边。玻璃窗上还挂着水珠，推门时，铜铃轻轻响了一声。", "She left her umbrella by the door. A brass bell rang softly as she stepped inside.");
            CurrentAppearanceText.Text = UiStyleNames.Palette(preferences);
            CurrentStyleDescription.Text = preferences.ManageableAppearances.FirstOrDefault(
                option => option.Id == preferences.PaletteId) is { } chosen ? UiStyleNames.Description(chosen) : "";
            ApplyPresentationLanguage();
            SyncArtworkToggle(preferences);
            SyncMotionToggle();
            ApplyMotionPreference();
            _briefFeedback.Update(AppearanceFeedbackText, feedback, AppearanceController.Warning);
            if (CanKeepDraft(preferences)) SetPickerColors(_draftColors!);
            else SetPickerColors(preferences.Colors, preferences.PaletteId);
            RestoreCustomColorsButton.Visibility = preferences.CustomColors is not null && preferences.PaletteId != "custom"
                ? Visibility.Visible : Visibility.Collapsed;
            PopulatePresetCards(preferences);
            PopulateManagedStyles(preferences);
            PopulateArtworkPicker(preferences);
            PopulateWorkspaceArtwork(preferences);
            UpdatePreviewCopy(preferences);
            PopulateIconPicker(preferences);
            SelectPlacement(preferences.Placement);
            PopulateImportedArtwork(preferences);
            PopulateImportedIcons(preferences);
            if (_showingStyleDraftPreview) UpdateStyleDraftPreview();
        }
        catch (Exception error)
        {
            AppearanceFeedbackText.Text = UiLanguage.Pick($"无法读取外观：{error.Message}", $"Could not load appearance: {error.Message}");
        }
        finally
        {
            _refreshing = false;
        }
    }

    private void PopulatePresetCards(AppearancePreferences preferences)
    {
        PresetGrid.Children.Clear();
        MorePresetGrid.Children.Clear();
        var styles = AppearanceController.GalleryStyles(preferences);
        MoreThemesExpander.Header = UiLanguage.Pick($"更多主题（{Math.Max(0, styles.Count - 4)}）", $"More themes ({Math.Max(0, styles.Count - 4)})");
        MoreThemesExpander.Visibility = styles.Count > 4 ? Visibility.Visible : Visibility.Collapsed;
        ResetStyleOrderButton.IsEnabled = preferences.StyleOrder.Length > 0;
        for (int index = 0; index < styles.Count; index++)
        {
            var preset = styles[index];
            bool selected = preferences.PaletteId == preset.Id;
            var preview = new ImageBrush
            {
                ImageSource = AppearanceController.ArtworkBitmap(preset.ArtworkId, 360),
                Stretch = Stretch.Uniform,
            };
            var button = new Button
            {
                Tag = preset.Id,
                Style = (Style)Resources["AppearancePresetCardStyle"],
                ContentTemplate = (DataTemplate)Resources["ThemeCardTemplate"],
                Content = new ThemeCard(UiStyleNames.Name(preset), UiStyleNames.Description(preset), preview, Brush(preset.Colors.Rail), Brush(preset.Colors.Canvas), Brush(preset.Colors.Accent), selected ? Visibility.Visible : Visibility.Collapsed),
                BorderBrush = (Brush)Application.Current.Resources[selected ? "AccentBrush" : "TransparentBrush"],
                BorderThickness = new Thickness(2)
            };
            AutomationProperties.SetAutomationId(button, "AppearancePreset" + char.ToUpperInvariant(preset.Id[0]) + preset.Id[1..]);
            AutomationProperties.SetName(button, UiLanguage.Pick($"应用{preset.Name}外观", $"Apply {UiStyleNames.Name(preset)} appearance"));
            if (selected) AutomationProperties.SetItemStatus(button, UiLanguage.Pick("已选中", "Selected"));
            button.Click += PresetButton_Click;
            var menu = StyleActions(styles, index);
            button.ContextFlyout = menu;
            ItemReorder.Attach(button, "styles", preset.Id, true, MoveStyle);
            var card = new Grid { HorizontalAlignment = HorizontalAlignment.Stretch, Children = { button } };
            (index < 4 ? PresetGrid : MorePresetGrid).Children.Add(card);
        }
        UpdateAppearanceLayout(AppearanceRoot.ActualWidth);
    }

    private MenuFlyout StyleActions(IReadOnlyList<AppearanceOption> styles, int index)
    {
        var style = styles[index];
        var menu = new MenuFlyout();
        void Command(string key, string text, RoutedEventHandler click, bool enabled = true)
        {
            var item = new MenuFlyoutItem { Text = text, Tag = style, IsEnabled = enabled };
            AutomationProperties.SetAutomationId(item, $"Style{key}_{style.Id}");
            if (enabled) item.Click += click;
            menu.Items.Add(item);
        }

        Command("Edit", UiLanguage.Pick("编辑风格", "Edit style"), ManagedStyleEdit_Click);
        Command("Earlier", UiLanguage.Pick("前移", "Move earlier"),
            (_, _) => MoveStyle(style.Id, styles[index - 1].Id), index > 0);
        Command("Later", UiLanguage.Pick("后移", "Move later"),
            (_, _) => MoveStyle(style.Id, styles[index + 1].Id), index < styles.Count - 1);
        menu.Items.Add(new MenuFlyoutSeparator());
        if (style.IsBuiltIn && style.IsOverridden)
            Command("Default", UiLanguage.Pick("恢复默认搭配", "Restore default"), ManagedStyleRestoreDefault_Click);
        Command("Remove", style.IsBuiltIn ? UiLanguage.Pick("隐藏", "Hide") : UiLanguage.Pick("删除", "Delete"),
            ManagedStyleRemoveOrRestore_Click);
        return menu;
    }

    private void MoveStyle(string source, string target)
    {
        if (TryApply(() => AppearanceController.MoveStyle(source, target),
            UiLanguage.Pick("已调整风格顺序。", "Style order updated.")))
        {
            // Return keyboard users to the same style after the gallery is rebuilt.
            var moved = PresetGrid.Children.Concat(MorePresetGrid.Children).OfType<Grid>().Select(card => (Button)card.Children[0])
                .FirstOrDefault(button => Equals(button.Tag, source));
            if (moved is not null) DispatcherQueue.TryEnqueue(() => moved.Focus(FocusState.Programmatic));
        }
    }

    private void ResetStyleOrder_Click(object sender, RoutedEventArgs e) =>
        TryApply(AppearanceController.ResetStyleOrder, UiLanguage.Pick("已恢复默认顺序。", "Style order reset."));

    private static void ConnectStyleColor(Button button, TextBox field)
    {
        var swatch = new Border { Height = 18, CornerRadius = new CornerRadius(3) };
        button.Content = swatch;
        string label = UiLanguage.Pick($"选择{field.Header}颜色", $"Choose {field.Header} color");
        ToolTipService.SetToolTip(button, label);
        field.TextChanged += (_, _) =>
        {
            string value = field.Text.Trim();
            swatch.Background = AppearanceColors.IsHex(value) ? Brush(value) : null;
            AutomationProperties.SetName(button, $"{label} {value}");
        };
        button.Click += (_, _) =>
        {
            string value = field.Text.Trim();
            var picker = new ColorPicker
            {
                Color = AppearanceColors.IsHex(value) ? ColorFromHex(value) : Microsoft.UI.Colors.White,
                IsAlphaEnabled = false, IsColorChannelTextInputVisible = true, IsHexInputVisible = true,
                Width = 260
            };
            AutomationProperties.SetName(picker, label);
            AutomationProperties.SetAutomationId(picker, AutomationProperties.GetAutomationId(button) + "Picker");
            picker.ColorChanged += (_, args) => field.Text = Hex(args.NewColor);
            new Flyout { Content = FloatingPanel.WithHeader(picker, label, button.Name) }.ShowAt(button);
        };
    }

    private void PopulateManagedStyles(AppearancePreferences preferences)
    {
        ManagedStylesHost.Children.Clear();
        foreach (var style in preferences.ManageableAppearances.Concat(preferences.BuiltInAppearances.Where(item => item.IsHidden)))
        {
            var row = new Grid { ColumnSpacing = 8, MinHeight = 38, Opacity = style.IsHidden ? 0.58 : 1 };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            row.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            var swatches = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 3, VerticalAlignment = VerticalAlignment.Center };
            foreach (var color in new[] { style.Colors.Rail, style.Colors.Canvas, style.Colors.Accent })
                swatches.Children.Add(new Border { Width = 10, Height = 24, CornerRadius = new CornerRadius(3), Background = Brush(color) });
            var label = new TextBlock
            {
                Text = style.IsHidden ? UiLanguage.Pick($"{style.Name} · 已隐藏", $"{UiStyleNames.Name(style)} · hidden") : UiStyleNames.Name(style),
                TextTrimming = TextTrimming.CharacterEllipsis,
                VerticalAlignment = VerticalAlignment.Center,
            };
            AutomationProperties.SetAutomationId(label, $"AppearanceManagedStyle_{style.Id}");
            AutomationProperties.SetName(label, style.IsHidden
                ? UiLanguage.Pick($"已隐藏的风格 {style.Name}", $"Hidden style {UiStyleNames.Name(style)}")
                : UiLanguage.Pick($"风格 {style.Name}", $"Style {UiStyleNames.Name(style)}"));
            var edit = new Button { Content = UiLanguage.Pick("编辑", "Edit"), Tag = style, Style = ToolbarButtonStyle(), IsEnabled = !style.IsHidden };
            AutomationProperties.SetAutomationId(edit, $"AppearanceEditStyle_{style.Id}");
            AutomationProperties.SetName(edit, UiLanguage.Pick($"编辑风格 {style.Name}", $"Edit style {UiStyleNames.Name(style)}"));
            edit.Click += ManagedStyleEdit_Click;
            if (style.IsBuiltIn && style.IsOverridden && !style.IsHidden)
            {
                var restore = new Button { Content = UiLanguage.Pick("恢复默认", "Restore default"), Tag = style, Style = ToolbarButtonStyle() };
                AutomationProperties.SetAutomationId(restore, $"AppearanceRestoreStyle_{style.Id}");
                AutomationProperties.SetName(restore, UiLanguage.Pick($"恢复内置风格 {style.Name} 的默认搭配", $"Restore default built-in style {UiStyleNames.Name(style)}"));
                restore.Click += ManagedStyleRestoreDefault_Click;
                Grid.SetColumn(restore, 3);
                row.Children.Add(restore);
            }
            var actionText = style.IsHidden ? UiLanguage.Pick("恢复", "Restore") : style.IsBuiltIn ? UiLanguage.Pick("隐藏", "Hide") : UiLanguage.Pick("删除", "Delete");
            var action = new Button { Content = actionText, Tag = style, Style = ToolbarButtonStyle() };
            AutomationProperties.SetAutomationId(action, style.IsHidden
                ? $"AppearanceRestoreStyle_{style.Id}"
                : $"AppearanceRemoveStyle_{style.Id}");
            AutomationProperties.SetName(action, style.IsHidden
                ? UiLanguage.Pick($"恢复内置风格 {style.Name}", $"Restore built-in style {UiStyleNames.Name(style)}")
                : UiLanguage.Pick($"{actionText}风格 {style.Name}", $"{actionText} style {UiStyleNames.Name(style)}"));
            action.Click += ManagedStyleRemoveOrRestore_Click;
            row.Children.Add(swatches);
            Grid.SetColumn(label, 1); row.Children.Add(label);
            Grid.SetColumn(edit, 2); row.Children.Add(edit);
            Grid.SetColumn(action, style.IsBuiltIn && style.IsOverridden && !style.IsHidden ? 4 : 3); row.Children.Add(action);
            if (style.IsOverridden && !style.IsHidden)
            {
                ToolTipService.SetToolTip(label, label.Text);
                row.SizeChanged += (_, args) =>
                {
                    bool narrow = args.NewSize.Width < 460;
                    Grid.SetColumnSpan(label, narrow ? 4 : 1);
                    Grid.SetRow(swatches, 0);
                    foreach (var child in row.Children.OfType<Button>())
                        Grid.SetRow(child, narrow ? 1 : 0);
                };
            }
            ManagedStylesHost.Children.Add(row);
        }
    }

    private double _previewViewportHeight;
    private bool _splitPreview;
    private bool _expandedPreview;
    private string _previewWorkspace = "chat";
    private Panel? _fixedPreviewHost;
    private bool _presentationActive;

    private void ShowActivePreset()
    {
        if (!MoreThemesExpander.IsExpanded) return;
        var active = AppearanceController.Current.PaletteId;
        foreach (var tile in MorePresetGrid.Children.OfType<Grid>())
        {
            if (tile.Children[0] is not Button button || !Equals(button.Tag, active)) continue;
            MorePresetGrid.UpdateLayout();
            button.StartBringIntoView(new BringIntoViewOptions { AnimationDesired = false });
            break;
        }
    }

    public void SetScrollOffset(double offset)
    {
        // Retained for older hosts.  A fixed wide preview is now physically
        // outside the scrolling content, so no scroll-offset compensation is
        // needed and no intermediate frame can expose a delayed translation.
        PreviewScrollOffset.Y = 0;
    }

    public void SetFixedPreviewHost(Panel host)
    {
        if (ReferenceEquals(_fixedPreviewHost, host)) return;
        RestoreInlinePreview();
        _fixedPreviewHost = host;
        UpdateFixedPreviewMode();
    }

    public void SetPresentationActive(bool active)
    {
        _presentationActive = active;
        UpdateFixedPreviewMode();
    }

    private void UpdateFixedPreviewMode()
    {
        var notice = AppearanceFeedbackHost.Visibility == Visibility.Visible
            ? AppearanceFeedbackHost.ActualHeight + 8 : 0;
        var canFix = _presentationActive && _fixedPreviewHost is not null && _splitPreview
            && AppearanceHero.ActualHeight > 0 && _previewViewportHeight > 0
            && AppearanceHero.ActualHeight + notice + 24 <= _previewViewportHeight;
        if (canFix) MovePreviewToFixedHost(notice);
        else RestoreInlinePreview();
    }

    private void MovePreviewToFixedHost(double notice)
    {
        if (_fixedPreviewHost is null) return;
        if (!_fixedPreviewHost.Children.Contains(AppearanceHero))
        {
            if (!AppearanceWorkspace.Children.Remove(AppearanceHero)) return;
            Grid.SetColumn(AppearanceHero, 0);
            Grid.SetRow(AppearanceHero, 0);
            _fixedPreviewHost.Children.Add(AppearanceHero);
        }
        _fixedPreviewHost.Width = AppearancePreviewColumn.Width.Value;
        _fixedPreviewHost.Margin = new Thickness(20, 12 + notice, 0, 0);
        _fixedPreviewHost.Visibility = Visibility.Visible;
        PreviewScrollOffset.Y = 0;
    }

    private void RestoreInlinePreview()
    {
        // Parent can be null before the template enters the visual tree, even
        // though XAML already placed the preview in AppearanceWorkspace.
        if (_fixedPreviewHost is not null && _fixedPreviewHost.Children.Remove(AppearanceHero))
        {
            Grid.SetColumn(AppearanceHero, 0);
            Grid.SetRow(AppearanceHero, 0);
            AppearanceWorkspace.Children.Add(AppearanceHero);
        }
        if (_fixedPreviewHost is not null) _fixedPreviewHost.Visibility = Visibility.Collapsed;
        PreviewScrollOffset.Y = 0;
    }

    private void TogglePreview_Click(object sender, RoutedEventArgs e)
    {
        _expandedPreview = !_expandedPreview;
        UpdateAppearanceLayout(AppearanceRoot.ActualWidth);
    }


    public void SetViewportHeight(double height)
    {
        _previewViewportHeight = height;
        UpdateAppearanceLayout(AppearanceRoot.ActualWidth);
    }

    private void UpdateAppearanceLayout(double availableWidth)
    {
        if (availableWidth <= 0) return;

        // The selected theme has a dedicated, practical preview at working
        // widths. At narrow widths controls follow it without horizontal scroll.
        bool splitPreview = _splitPreview = availableWidth >= 860;
        AppearanceWorkspace.ColumnSpacing = splitPreview ? 24 : 0;
        AppearancePreviewColumn.Width = splitPreview
            ? new GridLength(Math.Clamp(availableWidth * .325, 278, 445))
            : new GridLength(1, GridUnitType.Star);
        AppearanceOptionsColumn.Width = splitPreview ? new GridLength(1, GridUnitType.Star) : new GridLength(0);
        Grid.SetColumn(AppearanceHero, 0);
        Grid.SetRow(AppearanceHero, 0);
        Grid.SetColumn(AppearanceOptionsPanel, splitPreview ? 1 : 0);
        Grid.SetRow(AppearanceOptionsPanel, splitPreview ? 0 : 1);

        var optionWidth = splitPreview ? availableWidth - AppearancePreviewColumn.Width.Value - 24 : availableWidth;
        // The first gallery uses four equal tracks at normal desktop widths;
        // compact windows progressively reduce tracks without horizontal scroll.
        var themeColumns = splitPreview || optionWidth >= 640 ? 4 : optionWidth >= 480 ? 3 : optionWidth >= 320 ? 2 : 1;
        bool stackLabel = optionWidth < (UiLanguage.IsEnglish ? 570 : 400);
        Grid.SetColumn(ActiveThemeStatus, stackLabel ? 0 : 1);
        Grid.SetRow(ActiveThemeStatus, stackLabel ? 1 : 0);
        Grid.SetColumnSpan(ActiveThemeStatus, stackLabel ? 2 : 1);
        bool spacious = splitPreview && optionWidth >= 740 && _previewViewportHeight >= 780
            && HeroArtwork.Visibility == Visibility.Visible;
        LayoutThemeCards(PresetGrid, themeColumns, spacious);
        LayoutThemeCards(MorePresetGrid, themeColumns, spacious);
        AppearanceOptionsPanel.Padding = new Thickness(0, spacious ? 12 : 0, 0, 0);
        AppearanceOptionsPanel.Spacing = spacious ? 8 : 6;
        bool wide = optionWidth >= 610;
        bool inlineAssets = optionWidth >= (UiLanguage.IsEnglish ? 845 : 715);
        var fieldsWidth = Math.Clamp(optionWidth * .60, 438, 560);
        ArrangeAssetRow(GlobalArtLabels, GlobalArtFields, inlineAssets, fieldsWidth);
        ArrangeAssetRow(PlacementCaption, ArtworkPlacementBox, inlineAssets, fieldsWidth);
        ArrangeAssetRow(GlobalIconLabels, GlobalIconFields, inlineAssets, fieldsWidth);
        ArtworkSample.Visibility = wide && ArtworkSample.Background != null ? Visibility.Visible : Visibility.Collapsed;
        ArtworkSample.Width = inlineAssets ? 82 : Math.Clamp(optionWidth * .24, 120, 188);
        ArtworkSample.Height = ArtworkSample.Width * 0.52;
        bool inline = wide && (inlineAssets || ArtworkSample.Visibility != Visibility.Visible);
        Grid.SetColumn(ArtworkActions, inline ? 1 : 0);
        Grid.SetRow(ArtworkActions, inline ? 0 : 1);
        Grid.SetColumnSpan(ArtworkActions, inline ? 1 : 2);
        Grid.SetColumnSpan(ArtworkPicker, inline ? 1 : 2);
        Grid.SetColumn(IconActions, wide ? 1 : 0);
        Grid.SetRow(IconActions, wide ? 0 : 1);
        Grid.SetColumnSpan(IconActions, wide ? 1 : 2);
        Grid.SetColumnSpan(IconPicker, wide ? 1 : 2);
        Grid.SetColumn(WorkspaceArtworkPicker, wide ? 1 : 0);
        Grid.SetRow(WorkspaceArtworkPicker, wide ? 0 : 1);
        Grid.SetColumnSpan(WorkspaceArtworkPicker, wide ? 1 : 2);
        Grid.SetColumnSpan(WorkspaceArtworkWorkspacePicker, wide ? 1 : 2);

        // The two placements are alternatives. On a working-width settings
        // page they need to be compared side by side; a narrow column keeps
        // the same native options in a vertical reading order.
        ArtworkPlacementBox.MaxColumns = wide ? 2 : 1;
        WorkspaceArtworkPlacement.MaxColumns = wide ? 2 : 1;
        StylePlacementBox.MaxColumns = wide ? 2 : 1;

        // Keep the live sample and the first theme action together on shorter screens.
        // Compact the sample itself, without scaling or clipping interactive controls.
        var compact = !splitPreview || _previewViewportHeight is > 0 and < 700;
        AppearanceHero.Padding = new Thickness(compact ? 12 : 20);
        AppearanceHeroLayout.Spacing = compact ? 8 : spacious ? 24 : 16;
        PreviewCanvas.Padding = compact ? new Thickness(10, 8, 10, 8) : new Thickness(16, 18, 16, 18);
        bool summary = !splitPreview && !_expandedPreview;
        bool sideBySide = summary && availableWidth >= 480;
        PreviewSizeButton.Visibility = splitPreview ? Visibility.Collapsed : Visibility.Visible;
        PreviewSizeLabel.Text = _expandedPreview ? UiLanguage.Pick("收起预览", "Collapse") : UiLanguage.Pick("完整预览", "Full preview");
        PreviewSizeChevron.Glyph = _expandedPreview ? "\uE70E" : "\uE70D";
        AutomationProperties.SetName(PreviewSizeButton, PreviewSizeLabel.Text);
        PreviewSwatches.Visibility = summary ? Visibility.Collapsed : Visibility.Visible;
        PreviewQuestion.Visibility = AppearancePreviewReply.Visibility =
            !summary && _previewWorkspace == "chat" ? Visibility.Visible : Visibility.Collapsed;
        PreviewCanvas.ColumnSpacing = sideBySide ? 18 : 0;
        PreviewComposerColumn.Width = sideBySide ? new GridLength(1.65, GridUnitType.Star) : new GridLength(0);
        Grid.SetColumn(AppearancePreviewComposer, sideBySide ? 1 : 0);
        Grid.SetRow(AppearancePreviewComposer, sideBySide ? 0 : 1);
        PreviewCanvas.RowSpacing = sideBySide ? 0 : compact ? 6 : spacious ? 16 : 12;
        PreviewCover.Spacing = compact ? 6 : spacious ? 16 : 12;
        HeroArtwork.Height = !compact ? 136 : splitPreview ? 74 : 52;
        PreviewHeading.FontSize = compact ? 17 : 21;
        AppearancePreviewComposer.Padding = compact ? new Thickness(10, 6, 10, 6) : new Thickness(14, 12, 14, 12);
        PreviewComposerContent.Spacing = compact ? 6 : spacious ? 36 : 22;
        PreviewQuestion.Padding = compact ? new Thickness(10, 6, 10, 6) : new Thickness(14, 10, 14, 10);
        // Let the swatches end the tall sample with a quiet margin, without
        // reserving empty space when the viewport is short or the artwork is off.
        AppearancePreviewReply.Margin = new Thickness(2, 0, 0, compact ? 0 :
            spacious ? 88 : 16);
        AppearancePreviewReply.Spacing = compact ? 4 : 8;
        ThemePickerHint.Visibility = Visibility.Collapsed;
        UpdateFixedPreviewMode();
    }

    private static void ArrangeAssetRow(FrameworkElement label, FrameworkElement fields, bool inline, double width)
    {
        Grid.SetColumnSpan(label, inline ? 1 : 2);
        Grid.SetColumnSpan(fields, inline ? 1 : 2);
        Grid.SetColumn(fields, inline ? 1 : 0);
        Grid.SetRow(fields, inline ? 0 : 1);
        fields.Width = inline ? width : double.NaN;
    }

    private static void LayoutThemeCards(Grid gallery, int columns, bool spacious)
    {
        gallery.ColumnDefinitions.Clear();
        gallery.RowDefinitions.Clear();
        for (int column = 0; column < columns; column++)
            gallery.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });

        for (int index = 0; index < gallery.Children.Count; index++)
        {
            var card = (Grid)gallery.Children[index];
            card.Width = double.NaN;
            card.HorizontalAlignment = HorizontalAlignment.Stretch;
            var button = (Button)card.Children[0];
            button.HorizontalAlignment = HorizontalAlignment.Stretch;
            button.Width = double.NaN;
            button.MaxWidth = double.PositiveInfinity;
            button.Padding = spacious ? new Thickness(10, 14, 10, 14) : new Thickness(8);
            Grid.SetColumn(card, index % columns);
            Grid.SetRow(card, index / columns);
        }

        int rows = (gallery.Children.Count + columns - 1) / columns;
        for (int row = 0; row < rows; row++)
            gallery.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
    }

    private void ApplyMotionPreference()
    {
        if (PresetGrid is null) return;
        PresetGrid.ChildrenTransitions = new TransitionCollection();
        if (_interfaceMotion && new Windows.UI.ViewManagement.UISettings().AnimationsEnabled)
            PresetGrid.ChildrenTransitions.Add(new EntranceThemeTransition { FromVerticalOffset = 8 });
    }

    private void ApplyPresentationLanguage()
    {
        SaveCurrentAppearanceButton.Content = UiLanguage.Pick("保存当前搭配", "Save this combination");
        AutomationProperties.SetName(SaveCurrentAppearanceButton, UiLanguage.Pick("保存当前搭配为新风格", "Save current combination as a new style"));
        ThemePickerTitle.Text = UiLanguage.Pick("换主题", "Change theme");
        ThemePickerHint.Text = UiLanguage.Pick("点卡片立即预览并应用", "Choose a card to preview and apply");
        AppearanceMotionCard.Header = UiLanguage.Pick("界面动效", "Interface motion");
        AppearanceMotionCard.Description = UiLanguage.Pick("与「阅读与布局」同步，遵循系统动画设置。", "Shared with Reading & layout and respects system animations.");
        AppearanceMotionToggle.OnContent = UiLanguage.Pick("开", "On");
        AppearanceMotionToggle.OffContent = UiLanguage.Pick("关", "Off");
        AutomationProperties.SetName(AppearanceMotionToggle, UiLanguage.Pick("界面动效", "Interface motion"));
        AppearanceArtworkVisibilityCard.Header = UiLanguage.Pick("显示所有工作区题图", "Show artwork in all workspaces");
        AppearanceArtworkVisibilityCard.Description = UiLanguage.Pick("关闭时保留全局和各工作区的选图。", "Turning this off keeps global and workspace selections.");
        AppearanceArtworkToggle.OnContent = UiLanguage.Pick("开", "On");
        AppearanceArtworkToggle.OffContent = UiLanguage.Pick("关", "Off");
        AutomationProperties.SetName(AppearanceArtworkToggle, UiLanguage.Pick("显示所有工作区题图", "Show artwork in all workspaces"));
        ActiveThemeLabel.Text = UiLanguage.Pick($"当前使用 · {CurrentAppearanceText.Text}", $"In use · {CurrentAppearanceText.Text}");
        ToolTipService.SetToolTip(ActiveThemeLabel, ActiveThemeLabel.Text);
        WorkspaceAppearanceTitle.Text = UiLanguage.Pick("分工作区设置", "Workspace overrides");
    }

    private void PopulateArtworkPicker(AppearancePreferences preferences)
    {
        ArtworkPicker.Items.Clear();
        foreach (var artwork in AppearanceCatalog.Artworks)
            ArtworkPicker.Items.Add(new ComboBoxItem { Content = UiStyleNames.Artwork(artwork.Id, artwork.Name), Tag = artwork.Id });
        foreach (var artwork in preferences.Library)
            ArtworkPicker.Items.Add(new ComboBoxItem { Content = UiLanguage.Pick($"本地 · {artwork.Name}", $"Local · {artwork.Name}"), Tag = artwork.Id });
        ArtworkPicker.SelectedItem = ArtworkPicker.Items.OfType<ComboBoxItem>()
            .FirstOrDefault(item => string.Equals(item.Tag as string, preferences.ArtworkId, StringComparison.Ordinal));
    }

    private void PresetButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: string id }) return;
        var preset = AppearanceController.Current.ManageableAppearances.FirstOrDefault(candidate => candidate.Id == id);
        var name = preset?.Name ?? id;
        var translatedName = preset is null ? id : UiStyleNames.Name(preset);
        TryApply(() => AppearanceController.SelectPreset(id), UiLanguage.Pick($"已应用「{name}」。", $"Applied “{translatedName}”."));
    }

    private bool ResumeStyleDraft()
    {
        if (StyleEditor.Visibility != Visibility.Visible) return false;
        StyleEditorHint.Text = UiLanguage.Pick("请先保存或取消当前编辑。", "Save or cancel the current edit first.");
        ShowStyleEditor();
        return true;
    }

    private void ShowStyleEditor()
    {
        StyleEditor.Visibility = Visibility.Visible;
        DispatcherQueue.TryEnqueue(() =>
        {
            if (StyleEditor.Visibility != Visibility.Visible) return;
            StyleNameBox.Focus(FocusState.Programmatic);
            StyleEditor.StartBringIntoView(new BringIntoViewOptions { VerticalAlignmentRatio = 0, AnimationDesired = false });
        });
    }

    private void NewStyleButton_Click(object sender, RoutedEventArgs e)
    {
        if (ResumeStyleDraft()) return;
        var current = AppearanceController.Current;
        _editingStyleId = null;
        StyleEditorTitle.Text = UiLanguage.Pick("新建风格", "New style");
        ToolTipService.SetToolTip(StyleEditorTitle, null);
        StyleNameBox.Text = string.Empty;
        SetStyleEditorColors(current.Colors);
        var draft = current.WithColors(current.Colors);
        PopulateStyleEditorChoices(current, draft.ArtworkId, draft.Placement, draft.IconId);
        StyleEditorHint.Text = string.Empty;
        ShowStyleEditor();
        UpdateStyleDraftPreview();
    }

    private void ManagedStyleEdit_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { Tag: AppearanceOption style }) return;
        if (ResumeStyleDraft()) return;
        _editingStyleId = style.Id;
        StyleEditorTitle.Text = style.IsBuiltIn
            ? UiLanguage.Pick($"编辑内置风格「{style.Name}」", $"Edit built-in style “{UiStyleNames.Name(style)}”")
            : UiLanguage.Pick($"编辑「{style.Name}」", $"Edit “{UiStyleNames.Name(style)}”");
        ToolTipService.SetToolTip(StyleEditorTitle, StyleEditorTitle.Text);
        StyleNameBox.Text = style.EditableName;
        SetStyleEditorColors(style.Colors);
        PopulateStyleEditorChoices(AppearanceController.Current, style.ArtworkId, style.Placement, style.IconId);
        StyleEditorHint.Text = string.Empty;
        ShowStyleEditor();
        UpdateStyleDraftPreview();
    }

    private async void ManagedStyleRemoveOrRestore_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { Tag: AppearanceOption style }) return;
        if (_editingStyleId == style.Id && ResumeStyleDraft()) return;
        if (style.IsHidden)
        {
            TryApply(() => AppearanceController.RestoreBuiltIn(style.Id), UiLanguage.Pick($"已恢复内置风格「{style.Name}」。", $"Restored built-in style “{UiStyleNames.Name(style)}”."));
            return;
        }

        var title = style.IsBuiltIn ? UiLanguage.Pick($"隐藏「{style.Name}」？", $"Hide “{UiStyleNames.Name(style)}”?")
            : UiLanguage.Pick($"删除「{style.Name}」？", $"Delete “{UiStyleNames.Name(style)}”?");
        var message = style.IsBuiltIn
            ? UiLanguage.Pick("隐藏会移除这套风格及其当前自定义覆盖。它仍会保留在此处，可随时恢复为默认搭配。",
                "Hiding removes this style and its current overrides. It remains here and can be restored to its default pairing.")
            : UiLanguage.Pick("删除后无法从风格列表恢复。", "A deleted style cannot be restored from the style list.");
        if (!await ConfirmStyleRemovalAsync(title, message, style.IsBuiltIn ? UiLanguage.Pick("隐藏风格", "Hide style") : UiLanguage.Pick("删除风格", "Delete style")))
            return;
        TryApply(() => AppearanceController.RemoveCombination(style.Id), style.IsBuiltIn
            ? UiLanguage.Pick($"已隐藏内置风格「{style.Name}」，可在这里恢复。", $"Built-in style “{UiStyleNames.Name(style)}” is hidden and can be restored here.")
            : UiLanguage.Pick($"已删除「{style.Name}」。", $"Deleted “{UiStyleNames.Name(style)}”."));
    }

    private async void ManagedStyleRestoreDefault_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { Tag: AppearanceOption style }) return;
        if (_editingStyleId == style.Id && ResumeStyleDraft()) return;
        if (!await ConfirmStyleRemovalAsync(
                UiLanguage.Pick($"恢复「{style.Name}」默认风格？", $"Restore default style for “{UiStyleNames.Name(style)}”?"),
                UiLanguage.Pick("你对这套内置风格的名称、配色、图片位置和标识修改会被移除，随后恢复为应用提供的默认搭配。",
                    "Your changes to this built-in style's name, colors, image placement, and icon will be removed."),
                UiLanguage.Pick("恢复默认", "Restore default")))
            return;
        TryApply(() => AppearanceController.RestoreBuiltIn(style.Id), UiLanguage.Pick($"已恢复「{style.Name}」的默认风格。", $"Restored the default style for “{UiStyleNames.Name(style)}”."));
    }

    private async Task<bool> ConfirmStyleRemovalAsync(string title, string message, string confirmLabel)
    {
        if (XamlRoot is null) return false;
        var dialog = new ContentDialog
        {
            XamlRoot = XamlRoot, RequestedTheme = ActualTheme,
            Title = title,
            Tag = new FloatingPanel.Purpose("style-reset"),
            Content = message,
            PrimaryButtonText = confirmLabel,
            CloseButtonText = UiLanguage.Pick("取消", "Cancel"),
            // Keep destructive confirmations secondary to the safe default.
            DefaultButton = ContentDialogButton.Close
        };
        return await dialog.ShowAsync() == ContentDialogResult.Primary;
    }

    private void CancelStyleEditorButton_Click(object sender, RoutedEventArgs e)
    {
        ClearStyleDraftPreview();
        _editingStyleId = null;
        StyleEditor.Visibility = Visibility.Collapsed;
        StyleEditorHint.Text = string.Empty;
    }

    private void SaveStyleEditorButton_Click(object sender, RoutedEventArgs e)
    {
        var name = StyleNameBox.Text?.Trim();
        if (string.IsNullOrWhiteSpace(name))
        {
            StyleEditorHint.Text = UiLanguage.Pick("请先填写风格名称。", "Enter a style name first.");
            return;
        }
        if (StyleArtworkPicker.SelectedItem is not ComboBoxItem { Tag: string artworkId } ||
            StyleIconPicker.SelectedItem is not ComboBoxItem { Tag: string iconId } ||
            StylePlacementBox.SelectedItem is not RadioButton { Tag: string placement })
        {
            StyleEditorHint.Text = UiLanguage.Pick("请补齐背景图片、呈现位置和左上角标识。", "Choose a background image, placement, and top-left icon.");
            return;
        }
        try
        {
            var colors = new AppearanceColors(StyleRailColorBox.Text ?? string.Empty, StyleCanvasColorBox.Text ?? string.Empty, StyleAccentColorBox.Text ?? string.Empty).Normalize();
            var id = _editingStyleId;
            AppearanceController.UpsertCombination(id, name, colors, artworkId, placement, iconId);
            ClearStyleDraftPreview();
            Refresh(id is null
                ? UiLanguage.Pick($"已新建并应用「{name}」。", $"Created and applied “{name}”.")
                : UiLanguage.Pick($"已保存并应用「{name}」。", $"Saved and applied “{name}”."));
            _editingStyleId = null;
            StyleEditor.Visibility = Visibility.Collapsed;
        }
        catch (Exception error)
        {
            StyleEditorHint.Text = UiLanguage.Pick($"无法保存：{error.Message}", $"Could not save: {error.Message}");
        }
    }

    private void PopulateStyleEditorChoices(AppearancePreferences preferences, string artworkId, string placement, string iconId)
    {
        StyleArtworkPicker.Items.Clear();
        StyleArtworkPicker.Items.Add(new ComboBoxItem { Content = UiLanguage.Pick("不显示", "Do not show"), Tag = "none" });
        foreach (var artwork in AppearanceCatalog.Artworks)
            StyleArtworkPicker.Items.Add(new ComboBoxItem { Content = UiStyleNames.Artwork(artwork.Id, artwork.Name), Tag = artwork.Id });
        foreach (var artwork in preferences.Library)
            StyleArtworkPicker.Items.Add(new ComboBoxItem { Content = UiLanguage.Pick($"本地 · {artwork.Name}", $"Local · {artwork.Name}"), Tag = artwork.Id });
        StyleArtworkPicker.SelectedItem = StyleArtworkPicker.Items.OfType<ComboBoxItem>().FirstOrDefault(item => Equals(item.Tag, artworkId));

        StyleIconPicker.Items.Clear();
        foreach (var icon in AppearanceCatalog.BrandIcons)
            StyleIconPicker.Items.Add(new ComboBoxItem { Content = UiLanguage.Pick($"主题 · {icon.Name}", $"Theme · {UiStyleNames.Icon(icon.Id, icon.Name)}"), Tag = icon.Id });
        foreach (var icon in preferences.IconLibrary)
            StyleIconPicker.Items.Add(new ComboBoxItem { Content = UiLanguage.Pick($"本地 · {icon.Name}", $"Local · {icon.Name}"), Tag = icon.Id });
        StyleIconPicker.SelectedItem = StyleIconPicker.Items.OfType<ComboBoxItem>().FirstOrDefault(item => Equals(item.Tag, iconId));
        StylePlacementBox.SelectedItem = StylePlacementBox.Items.OfType<RadioButton>().FirstOrDefault(item => Equals(item.Tag, placement));
    }

    private bool TryGetStyleEditorDraft(out AppearanceColors colors, out string artworkId, out string placement, out string iconId)
    {
        colors = new AppearanceColors(StyleRailColorBox.Text?.Trim() ?? "", StyleCanvasColorBox.Text?.Trim() ?? "",
            StyleAccentColorBox.Text?.Trim() ?? "");
        artworkId = placement = iconId = "";
        if (StyleEditor.Visibility != Visibility.Visible
            || !colors.IsValid
            || StyleArtworkPicker.SelectedItem is not ComboBoxItem { Tag: string selectedArtwork }
            || StyleIconPicker.SelectedItem is not ComboBoxItem { Tag: string selectedIcon }
            || StylePlacementBox.SelectedItem is not RadioButton { Tag: string selectedPlacement }) return false;
        colors = colors.Normalize();
        artworkId = selectedArtwork;
        placement = selectedPlacement;
        iconId = selectedIcon;
        return true;
    }

    private void SetPreviewBrushes(AppearanceColors? draft)
    {
        var colors = draft is null ? null : AppearanceTheme.Preview(draft);
        SolidColorBrush Resolve(string key) => colors is null
            ? (SolidColorBrush)Application.Current.Resources[key] : new SolidColorBrush(colors[key]);
        AppearanceHero.Background = Resolve("WorkspacePanelBrush");
        AppearanceHero.BorderBrush = Resolve("WorkspaceRuleBrush");
        AppearanceHeroPreview.Background = Resolve("WindowBackgroundBrush");
        AppearancePreviewComposer.Background = Resolve("ComposerSurfaceBrush");
        AppearancePreviewComposer.BorderBrush = Resolve("ComposerEdgeBrush");
        AppearancePreviewSend.Background = Resolve("PrimaryActionFillBrush");
        PreviewSendText.Foreground = Resolve("PrimaryActionTextBrush");
        PreviewHeading.Foreground = Resolve("ChapterInkBrush");
        PreviewQuestion.Background = Resolve("UserMessageBrush");
        PreviewCaption.Foreground = PreviewQuestionText.Foreground = PreviewReplyText.Foreground = Resolve("TextPrimaryBrush");
        CurrentAppearanceText.Foreground = PreviewInputText.Foreground = PreviewAuthor.Foreground =
            PreviewChat.Foreground = PreviewAttach.Foreground = Resolve("TextSecondaryBrush");
        CurrentStyleDescription.Foreground = Resolve("TextMutedBrush");
        PreviewSwatches.BorderBrush = Resolve("ReadingEdgeBrush");
        CurrentRailSwatch.BorderBrush = CurrentCanvasSwatch.BorderBrush = CurrentAccentSwatch.BorderBrush = Resolve("BorderBrush");
    }

    private void UpdateStyleDraftPreview()
    {
        if (!TryGetStyleEditorDraft(out var colors, out var artworkId, out var placement, out var iconId)) return;
        _showingStyleDraftPreview = true;
        SetPreviewBrushes(colors);
        CurrentRailSwatch.Background = Brush(colors.Rail);
        CurrentCanvasSwatch.Background = Brush(colors.Canvas);
        CurrentAccentSwatch.Background = Brush(colors.Accent);
        CurrentAppearanceText.Text = UiLanguage.Pick("预览中，尚未保存", "Previewing, not saved");
        CurrentStyleDescription.Text = StyleNameBox.Text.Trim();
        var prefs = AppearanceController.Current with { ArtworkId = artworkId, Placement = placement };
        ShowPreviewArtwork(prefs);
        if (iconId == "auto") iconId = AppearanceCatalog.DefaultIcon(_editingStyleId, colors);
        PreviewAssistantIcon.Source = AppearanceController.IconBitmap(iconId, 128);
    }

    private void ClearStyleDraftPreview()
    {
        if (!_showingStyleDraftPreview) return;
        _showingStyleDraftPreview = false;
        SetPreviewBrushes(null);
        var prefs = AppearanceController.Current;
        CurrentAppearanceText.Text = UiStyleNames.Palette(prefs);
        CurrentStyleDescription.Text = prefs.ManageableAppearances.FirstOrDefault(
            option => option.Id == prefs.PaletteId) is { } chosen ? UiStyleNames.Description(chosen) : "";
        CurrentRailSwatch.Background = Brush(prefs.Colors.Rail);
        CurrentCanvasSwatch.Background = Brush(prefs.Colors.Canvas);
        CurrentAccentSwatch.Background = Brush(prefs.Colors.Accent);
        UpdatePreviewCopy(prefs);
        UpdateArtworkPresentation(prefs);
        UpdateIconPresentation(prefs);
    }

    private void SetStyleEditorColors(AppearanceColors colors)
    {
        StyleRailColorBox.Text = colors.Rail;
        StyleCanvasColorBox.Text = colors.Canvas;
        StyleAccentColorBox.Text = colors.Accent;
    }

    private void ArtworkPicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_refreshing || ArtworkPicker.SelectedItem is not ComboBoxItem { Tag: string id }
            || id == AppearanceController.Current.ArtworkId) return;
        ApplyDirectAppearanceSelection(() => AppearanceController.SelectArtwork(id), UiLanguage.Pick("已更换背景图片。", "Background image changed."),
            (previous, current) =>
            {
                UpdateArtworkPresentation(current);
                UpdateFollowingWorkspaceArtwork(previous, current);
            }, RestoreArtworkSelection);
    }

    private void PopulateIconPicker(AppearancePreferences preferences)
    {
        IconPicker.Items.Clear();
        foreach (var icon in AppearanceCatalog.BrandIcons)
            IconPicker.Items.Add(new ComboBoxItem { Content = UiLanguage.Pick($"主题 · {icon.Name}", $"Theme · {UiStyleNames.Icon(icon.Id, icon.Name)}"), Tag = icon.Id });
        foreach (var icon in preferences.IconLibrary)
            IconPicker.Items.Add(new ComboBoxItem { Content = UiLanguage.Pick($"本地 · {icon.Name}", $"Local · {icon.Name}"), Tag = icon.Id });
        IconPicker.SelectedItem = IconPicker.Items.OfType<ComboBoxItem>()
            .FirstOrDefault(item => string.Equals(item.Tag as string, preferences.IconId, StringComparison.Ordinal));
        UpdateIconPresentation(preferences);
    }

    private void UpdateIconPresentation(AppearancePreferences preferences)
    {
        PreviewAssistantIcon.Source = IconPreview.Source = AppearanceController.IconBitmap(preferences.IconId, 128);
        IconStatusText.Text = string.IsNullOrWhiteSpace(preferences.IconFile)
            ? UiLanguage.Pick($"当前标识：{IconName(preferences, preferences.IconId)}", $"Current icon: {IconName(preferences, preferences.IconId)}")
            : UiLanguage.Pick("当前标识：已导入本地图片（保持原始比例与透明区域）。", "Current icon: imported local image, preserving aspect ratio and transparency.");
    }

    private void IconPicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_refreshing || IconPicker.SelectedItem is not ComboBoxItem { Tag: string id }
            || id == AppearanceController.Current.IconId) return;
        ApplyDirectAppearanceSelection(() => AppearanceController.SelectIcon(id), UiLanguage.Pick("已更换应用标识，背景保持不变。", "Application icon changed. Background is unchanged."),
            (_, current) => UpdateIconPresentation(current), RestoreIconSelection);
    }

    private async void ImportIconButton_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            if (XamlRoot is null) throw new InvalidOperationException(UiLanguage.Pick("外观面板尚未准备好。", "Appearance panel is not ready."));
            AppearanceFeedbackText.Text = UiLanguage.Pick("正在选择本地标识…", "Choosing a local icon…");
            _pendingFeedback = UiLanguage.Pick("已上传并应用本地标识，背景保持不变。", "Uploaded and applied a local icon. Background is unchanged.");
            bool applied = await AppearanceController.PickLocalIconAsync(XamlRoot);
            if (!applied)
            {
                _pendingFeedback = null;
                _briefFeedback.Update(AppearanceFeedbackText, UiLanguage.Pick("未更换应用标识。", "Application icon was not changed."), AppearanceController.Warning);
            }
        }
        catch (Exception error)
        {
            _pendingFeedback = null;
            AppearanceFeedbackText.Text = UiLanguage.Pick($"导入标识失败：{error.Message}", $"Could not import icon: {error.Message}");
        }
    }

    private void FollowThemeIconButton_Click(object sender, RoutedEventArgs e)
        => TryApply(AppearanceController.FollowThemeIcon, UiLanguage.Pick("已恢复为当前主题的配套标识，背景保持不变。", "Restored the current theme icon. Background is unchanged."));

    private async void ImportArtworkButton_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            if (XamlRoot is null) throw new InvalidOperationException(UiLanguage.Pick("外观面板尚未准备好。", "Appearance panel is not ready."));
            AppearanceFeedbackText.Text = UiLanguage.Pick("正在选择本地图片…", "Choosing a local image…");
            _pendingFeedback = UiLanguage.Pick("已上传并应用本地背景图片。", "Uploaded and applied a local background image.");
            bool applied = await AppearanceController.PickLocalArtworkAsync(XamlRoot);
            if (!applied)
            {
                _pendingFeedback = null;
                _briefFeedback.Update(AppearanceFeedbackText, UiLanguage.Pick("未更换背景图片。", "Background image was not changed."), AppearanceController.Warning);
            }
        }
        catch (Exception error)
        {
            _pendingFeedback = null;
            AppearanceFeedbackText.Text = UiLanguage.Pick($"导入背景图片失败：{error.Message}", $"Could not import background image: {error.Message}");
        }
    }

    private void NoArtworkButton_Click(object sender, RoutedEventArgs e)
    {
        // This control changes the global image selection. The master switch
        // above it independently suspends all artwork, including page overrides.
        TryApply(() => AppearanceController.SelectArtwork("none"), UiLanguage.Pick("已清除全局选图，保留各工作区独立设置。", "Global selection cleared. Workspace overrides are unchanged."));
    }

    private void ArtworkPlacementBox_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        // RadioButtons raises its initial selection after the first layout, once
        // Refresh has finished. Opening the page must never write appearance.json.
        if (_refreshing || ArtworkPlacementBox.SelectedItem is not RadioButton { Tag: string placement }
            || placement == AppearanceController.Current.Placement) return;
        ApplyDirectAppearanceSelection(() => AppearanceController.SetPlacement(placement),
            placement == "background"
                ? UiLanguage.Pick("背景图片已作为淡化工作区背景。", "Background image is shown as a faded workspace background.")
                : UiLanguage.Pick("背景图片已显示为首页题图。", "Background image is shown as the home-page artwork."),
            (previous, current) =>
            {
                UpdateArtworkPresentation(current);
                UpdateFollowingWorkspaceArtwork(previous, current);
            }, RestoreArtworkSelection);
    }

    private static string WorkspaceName(string id) => id switch
    {
        "video" => UiLanguage.Pick("视频", "Video"),
        "hanhua" => UiLanguage.Pick("汉化", "Translation"),
        "image" => UiLanguage.Pick("生图", "Image"),
        _ => UiLanguage.Pick("对话", "Chat")
    };

    private void UpdatePreviewCopy(AppearancePreferences preferences)
    {
        var source = _workspaceArtworkDrafts.ContainsKey(_workspaceArtworkWorkspace)
            ? UiLanguage.Pick("待应用", "Draft")
            : preferences.WorkspaceArtworkOverrides.ContainsKey(_workspaceArtworkWorkspace)
                ? UiLanguage.Pick("单独设置", "Override") : UiLanguage.Pick("跟随全局", "Follows global");
        WorkspaceArtworkBackgroundSummary.Text = $"{WorkspaceName(_workspaceArtworkWorkspace)} · {source}";
        var state = _pageTextDrafts.ContainsKey(_pageTextWorkspace)
            ? UiLanguage.Pick("待保存", "Draft")
            : preferences.PageTextOverrides.ContainsKey(_pageTextWorkspace) || preferences.ButtonTextOverrides.ContainsKey(_pageTextWorkspace)
                ? UiLanguage.Pick("已自定义", "Custom") : UiLanguage.Pick("默认文字", "Default");
        HomePageTextSummary.Text = $"{WorkspaceName(_pageTextWorkspace)} · {state}";
        if (_workspaceArtworkDrafts.ContainsKey(_workspaceArtworkWorkspace))
            WorkspaceArtworkStatusText.Text = UiLanguage.Pick("待应用，仅影响这个工作区。", "Apply to update just this workspace.");
        else
            WorkspaceArtworkStatusText.Text = preferences.WorkspaceArtworkOverrides.ContainsKey(_workspaceArtworkWorkspace)
                ? UiLanguage.Pick("已单独设置。", "Using an override.") : UiLanguage.Pick("此工作区跟随全局设置。", "Following the global selection.");
        var (text, buttons) = ResolvePageText(preferences, _previewWorkspace);
        var title = _previewWorkspace switch
        {
            "video" => UiLanguage.Pick("视频预览", "Video preview"),
            "hanhua" => UiLanguage.Pick("汉化预览", "Translation preview"),
            "image" => UiLanguage.Pick("生图预览", "Image preview"),
            _ => UiLanguage.Pick("对话预览", "Chat preview")
        };
        PreviewCaption.Text = _pageTextDrafts.ContainsKey(_previewWorkspace) || _workspaceArtworkDrafts.ContainsKey(_previewWorkspace)
            ? title + UiLanguage.Pick(" · 草稿", " · Draft") : title;
        PreviewHeading.Text = text.Heading;
        PreviewInputText.Text = _previewWorkspace == "chat" ? UiLanguage.Pick("写下你的问题…", "Ask a question…") : text.Description;
        PreviewSendText.Text = UiWorkspaceText.HomeLabel(_previewWorkspace, buttons) + (_previewWorkspace == "chat" ? "  ↑" : "");
    }

    private void PreviewWorkspace(string workspace, bool artworkChanged = false)
    {
        if (_refreshing) return;
        bool changed = workspace != _previewWorkspace;
        _previewWorkspace = workspace;
        var preferences = AppearanceController.Current;
        UpdatePreviewCopy(preferences);
        if (_showingStyleDraftPreview) UpdateStyleDraftPreview();
        else if (changed || artworkChanged) UpdateArtworkPresentation(preferences);
    }

    private (WorkspaceArtwork Art, BitmapImage? Bitmap) ShowPreviewArtwork(AppearancePreferences preferences)
    {
        var art = preferences.ArtworkFor(_previewWorkspace);
        if (preferences.ShowArtwork && _workspaceArtworkDrafts.TryGetValue(_previewWorkspace, out var draft))
            art = new WorkspaceArtwork(draft.ArtworkId ?? art.ArtworkId, draft.Placement ?? art.Placement, draft.Opacity / 100d ?? art.Opacity);
        var bitmap = art.ArtworkId == "none" ? null : AppearanceController.ArtworkBitmap(art.ArtworkId, 840);
        var image = bitmap is null ? null : new ImageBrush { ImageSource = bitmap, Stretch = Stretch.Uniform };
        HeroArtwork.Background = art.Placement == "header" ? image : null;
        HeroArtwork.Visibility = HeroArtwork.Background is null ? Visibility.Collapsed : Visibility.Visible;
        PreviewBackdrop.Background = art.Placement == "background" ? image : null;
        PreviewBackdrop.Opacity = art.Opacity;
        return (art, bitmap);
    }

    private void UpdateArtworkPresentation(AppearancePreferences preferences)
    {
        var (art, bitmap) = ShowPreviewArtwork(preferences);
        var global = preferences.ArtworkId;
        var currentImage = global == "none" || (global == art.ArtworkId && art.Placement == "header" && bitmap is not null)
            ? null : AppearanceController.ArtworkBitmap(global, 480);
        ArtworkSample.Background = currentImage is null ? null :
            new ImageBrush { ImageSource = currentImage, Stretch = Stretch.Uniform };
        SyncArtworkToggle(preferences);
        UpdateAppearanceLayout(AppearanceRoot.ActualWidth);
        ArtworkStatusText.Text = string.IsNullOrWhiteSpace(preferences.ImageFile)
            ? UiLanguage.Pick($"当前背景图片：{ArtworkName(preferences, preferences.ArtworkId)}", $"Current background image: {ArtworkName(preferences, preferences.ArtworkId)}")
            : UiLanguage.Pick("当前背景图片：已导入本地图片", "Current background image: imported local image");
    }

    private void RestoreArtworkSelection(AppearancePreferences preferences)
    {
        ArtworkPicker.SelectedItem = ArtworkPicker.Items.OfType<ComboBoxItem>()
            .FirstOrDefault(item => string.Equals(item.Tag as string, preferences.ArtworkId, StringComparison.Ordinal));
        SelectPlacement(preferences.Placement);
        UpdateArtworkPresentation(preferences);
    }

    private void RestoreIconSelection(AppearancePreferences preferences)
    {
        IconPicker.SelectedItem = IconPicker.Items.OfType<ComboBoxItem>()
            .FirstOrDefault(item => string.Equals(item.Tag as string, preferences.IconId, StringComparison.Ordinal));
        UpdateIconPresentation(preferences);
    }

    private void UpdateFollowingWorkspaceArtwork(AppearancePreferences previous, AppearancePreferences current)
    {
        var workspace = (WorkspaceArtworkWorkspacePicker.SelectedItem as ComboBoxItem)?.Tag as string ?? "chat";
        _workspaceArtworkWorkspace = workspace;
        if (current.WorkspaceArtworkOverrides.ContainsKey(workspace)) return;
        var wasRefreshing = _refreshing;
        _refreshing = true;
        try { RestoreWorkspaceArtworkDraft(CurrentWorkspaceArtworkDraft()); }
        finally { _refreshing = wasRefreshing; }
    }

    private void PopulateWorkspaceArtwork(AppearancePreferences preferences)
    {
        WorkspaceArtworkWorkspacePicker.SelectedItem ??= WorkspaceArtworkWorkspacePicker.Items.OfType<ComboBoxItem>().FirstOrDefault();
        var workspace = (WorkspaceArtworkWorkspacePicker.SelectedItem as ComboBoxItem)?.Tag as string ?? "chat";
        _workspaceArtworkWorkspace = workspace;
        PageTextWorkspace.SelectedItem ??= PageTextWorkspace.Items[0];
        PopulatePageText(preferences);
        WorkspaceArtworkPicker.Items.Clear();
        WorkspaceArtworkPicker.Items.Add(new ComboBoxItem { Content = UiLanguage.Pick("不显示", "Do not show"), Tag = "none" });
        foreach (var artwork in AppearanceCatalog.Artworks)
            WorkspaceArtworkPicker.Items.Add(new ComboBoxItem { Content = UiStyleNames.Artwork(artwork.Id, artwork.Name), Tag = artwork.Id });
        foreach (var artwork in preferences.Library)
            WorkspaceArtworkPicker.Items.Add(new ComboBoxItem { Content = UiLanguage.Pick($"本地 · {artwork.Name}", $"Local · {artwork.Name}"), Tag = artwork.Id });
        RestoreWorkspaceArtworkDraft(CurrentWorkspaceArtworkDraft());
    }

    private WorkspaceArtworkDraft? CurrentWorkspaceArtworkDraft()
    {
        var workspace = (WorkspaceArtworkWorkspacePicker.SelectedItem as ComboBoxItem)?.Tag as string ?? "chat";
        return _workspaceArtworkDrafts.TryGetValue(workspace, out var draft) ? draft : null;
    }

    private void StoreWorkspaceArtworkDraft()
    {
        if (_refreshing
            || WorkspaceArtworkPicker.SelectedItem is not ComboBoxItem { Tag: string artworkId }
            || WorkspaceArtworkPlacement.SelectedItem is not RadioButton { Tag: string placement })
            return;
        var saved = AppearanceController.Current.ConfiguredArtworkFor(_workspaceArtworkWorkspace);
        var opacity = WorkspaceArtworkOpacity.Value;
        var draft = new WorkspaceArtworkDraft(_workspaceArtworkWorkspace,
            artworkId == saved.ArtworkId ? null : artworkId,
            placement == saved.Placement ? null : placement,
            opacity == Math.Round(saved.Opacity * 100, MidpointRounding.AwayFromZero) ? null : opacity);
        if (draft.ArtworkId is null && draft.Placement is null && draft.Opacity is null)
        {
            _workspaceArtworkDrafts.Remove(_workspaceArtworkWorkspace);
            return;
        }
        _workspaceArtworkDrafts[_workspaceArtworkWorkspace] = draft;
    }

    private void RestoreWorkspaceArtworkDraft(WorkspaceArtworkDraft? draft)
    {
        if (WorkspaceArtworkWorkspacePicker.SelectedItem is not ComboBoxItem { Tag: string workspace }
            || (draft is not null && !string.Equals(workspace, draft.Workspace, StringComparison.Ordinal)))
            return;
        var saved = AppearanceController.Current.ConfiguredArtworkFor(workspace);
        var artworkId = draft?.ArtworkId ?? saved.ArtworkId;
        var placement = draft?.Placement ?? saved.Placement;
        var opacity = draft?.Opacity ?? Math.Round(saved.Opacity * 100, MidpointRounding.AwayFromZero);
        var artwork = WorkspaceArtworkPicker.Items.OfType<ComboBoxItem>()
            .FirstOrDefault(item => string.Equals(item.Tag as string, artworkId, StringComparison.Ordinal));
        if (artwork is null && draft?.ArtworkId is not null)
        {
            // An imported image can be removed while this editor still has a draft.
            // Do not leave an empty selector and imply that a missing image is applicable.
            draft = draft with { ArtworkId = null };
            if (draft.Placement is null && draft.Opacity is null)
            {
                _workspaceArtworkDrafts.Remove(draft.Workspace);
                draft = null;
            }
            else
                _workspaceArtworkDrafts[draft.Workspace] = draft;
            artwork = WorkspaceArtworkPicker.Items.OfType<ComboBoxItem>()
                .FirstOrDefault(item => Equals(item.Tag, saved.ArtworkId));
        }
        WorkspaceArtworkPicker.SelectedItem = artwork;
        WorkspaceArtworkPlacement.SelectedItem = WorkspaceArtworkPlacement.Items.OfType<RadioButton>()
            .FirstOrDefault(item => string.Equals(item.Tag as string, placement, StringComparison.Ordinal));
        WorkspaceArtworkOpacity.Value = opacity;
        WorkspaceArtworkOpacityText.Text = $"{opacity:0}%";
    }

    private string PageTextWorkspaceId => (PageTextWorkspace.SelectedItem as ComboBoxItem)?.Tag as string ?? "chat";

    private (WorkspacePageText Text, WorkspaceButtonText Buttons) ResolvePageText(
        AppearancePreferences preferences, string workspace)
    {
        var draft = _pageTextDrafts.GetValueOrDefault(workspace);
        var text = UiWorkspaceText.For(preferences, workspace);
        var buttons = preferences.ButtonTextFor(workspace);
        return (new WorkspacePageText(draft?.Section ?? text.Section, draft?.Heading ?? text.Heading,
                    draft?.Description ?? text.Description, draft?.Idle ?? text.Idle),
                new WorkspaceButtonText(draft?.Action ?? buttons.Action, draft?.Entry ?? buttons.Entry));
    }

    private void PopulatePageText(AppearancePreferences preferences)
    {
        _pageTextWorkspace = PageTextWorkspaceId;
        var (text, buttons) = ResolvePageText(preferences, _pageTextWorkspace);
        PageTextEntry.Visibility = _pageTextWorkspace is "video" or "hanhua" ? Visibility.Visible : Visibility.Collapsed;
        PageTextEntry.Header = UiLanguage.Pick("首页按钮文字", "Home button label");
        PageTextEntry.PlaceholderText = UiWorkspaceText.DefaultEntry(_pageTextWorkspace);
        PageTextEntry.Text = buttons.Entry;
        PageTextAction.Header = _pageTextWorkspace switch
        {
            "chat" => UiLanguage.Pick("发送按钮文字", "Send button label"),
            "hanhua" => UiLanguage.Pick("汉化按钮文字", "Translate button label"),
            _ => UiLanguage.Pick("生成按钮文字", "Generate button label")
        };
        PageTextAction.PlaceholderText = UiWorkspaceText.DefaultAction(_pageTextWorkspace);
        PageTextAction.Text = buttons.Action;
        PageTextSection.Text = text.Section;
        PageTextHeading.Text = text.Heading;
        PageTextDescription.Text = text.Description;
        PageTextIdle.Text = text.Idle;
    }

    private PageDraft? CurrentPageTextDraft()
    {
        var workspace = PageTextWorkspaceId;
        return _pageTextDrafts.TryGetValue(workspace, out var text)
            ? text : null;
    }

    private void StorePageTextDraft()
    {
        if (_refreshing) return;
        // Keep exactly what the person typed while they move between workspaces.
        // Normalization belongs to the explicit save path, not a draft restore.
        static string? Edited(string value, string saved) => value == saved ? null : value;
        var preferences = AppearanceController.Current;
        var text = UiWorkspaceText.For(preferences, _pageTextWorkspace);
        var buttons = preferences.ButtonTextFor(_pageTextWorkspace);
        var draft = new PageDraft(Edited(PageTextSection.Text, text.Section), Edited(PageTextHeading.Text, text.Heading),
            Edited(PageTextDescription.Text, text.Description), Edited(PageTextIdle.Text, text.Idle),
            Edited(PageTextAction.Text, buttons.Action), Edited(PageTextEntry.Text, buttons.Entry));
        if (draft == new PageDraft())
        {
            _pageTextDrafts.Remove(_pageTextWorkspace);
            return;
        }
        _pageTextDrafts[_pageTextWorkspace] = draft;
    }

    private void WorkspaceArtworkDraft_Changed(object sender, SelectionChangedEventArgs e)
    {
        StoreWorkspaceArtworkDraft();
        PreviewWorkspace(_workspaceArtworkWorkspace, artworkChanged: true);
    }

    private void PageTextDraft_Changed(object sender, TextChangedEventArgs e)
    {
        StorePageTextDraft();
        PreviewWorkspace(_pageTextWorkspace);
    }

    private void PageTextWorkspace_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_refreshing) return;
        StorePageTextDraft();
        _refreshing = true;
        try
        {
            PopulatePageText(AppearanceController.Current);
        }
        finally
        {
            _refreshing = false;
        }
        PreviewWorkspace(_pageTextWorkspace);
    }

    private void SavePageText_Click(object sender, RoutedEventArgs e)
    {
        var workspace = PageTextWorkspaceId;
        var draft = CurrentPageTextDraft();
        _pageTextDrafts.Remove(workspace);
        var text = new WorkspacePageText(PageTextSection.Text, PageTextHeading.Text, PageTextDescription.Text, PageTextIdle.Text);
        var current = AppearanceController.Current;
        WorkspacePageText? value = !current.PageTextOverrides.ContainsKey(workspace)
            && text.Normalize() == UiWorkspaceText.For(current, workspace).Normalize() ? null : text;
        if (!TryApply(() => AppearanceController.SetPageText(workspace, value, new(PageTextAction.Text, PageTextEntry.Text)),
            UiLanguage.Pick("首页文字已保存。", "Home-page text saved."))
            && draft is not null)
            _pageTextDrafts[workspace] = draft;
    }

    private void ResetPageText_Click(object sender, RoutedEventArgs e)
    {
        var workspace = PageTextWorkspaceId;
        var draft = CurrentPageTextDraft();
        _pageTextDrafts.Remove(workspace);
        if (!TryApply(() => AppearanceController.SetPageText(workspace, null, new()),
                UiLanguage.Pick("此工作区已恢复默认文字。", "Default text restored for this workspace."))
            && draft is not null)
            _pageTextDrafts[workspace] = draft;
    }

    private void WorkspaceArtworkWorkspacePicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_refreshing) return;
        StoreWorkspaceArtworkDraft();
        _previewWorkspace = (WorkspaceArtworkWorkspacePicker.SelectedItem as ComboBoxItem)?.Tag as string ?? "chat";
        Refresh();
    }

    private void ApplyWorkspaceArtwork_Click(object sender, RoutedEventArgs e) => SaveWorkspaceArtwork();

    private void WorkspaceArtworkOpacity_ValueChanged(object sender, RangeBaseValueChangedEventArgs args)
    {
        if (_refreshing) return;
        WorkspaceArtworkOpacityText.Text = $"{args.NewValue:0}%";
        StoreWorkspaceArtworkDraft();
        PreviewWorkspace(_workspaceArtworkWorkspace, artworkChanged: true);
    }

    private void SaveWorkspaceArtwork()
    {
        if (_refreshing
            || WorkspaceArtworkWorkspacePicker.SelectedItem is not ComboBoxItem { Tag: string workspace }
            || WorkspaceArtworkPicker.SelectedItem is not ComboBoxItem { Tag: string artworkId }
            || WorkspaceArtworkPlacement.SelectedItem is not RadioButton { Tag: string placement }) return;
        var draft = CurrentWorkspaceArtworkDraft();
        _workspaceArtworkDrafts.Remove(workspace);
        if (!TryApply(() => AppearanceController.SetWorkspaceArtwork(workspace, artworkId, placement, WorkspaceArtworkOpacity.Value / 100d),
                UiLanguage.Pick("已保存此工作区的图片设置。", "Saved this workspace's image settings.")) && draft is not null)
            _workspaceArtworkDrafts[workspace] = draft;
    }

    private void ClearWorkspaceArtworkButton_Click(object sender, RoutedEventArgs e)
    {
        if (WorkspaceArtworkWorkspacePicker.SelectedItem is not ComboBoxItem { Tag: string workspace }) return;
        var draft = CurrentWorkspaceArtworkDraft();
        _workspaceArtworkDrafts.Remove(workspace);
        if (!TryApply(() => AppearanceController.ClearWorkspaceArtwork(workspace),
                UiLanguage.Pick("已恢复工作区跟随全局背景。", "This workspace now follows the global background."))
            && draft is not null)
            _workspaceArtworkDrafts[workspace] = draft;
    }
    private void ApplyCustomColorsButton_Click(object sender, RoutedEventArgs e)
    {
        var colors = new AppearanceColors(Hex(RailColorPicker.Color), Hex(CanvasColorPicker.Color), Hex(AccentColorPicker.Color));
        TryApply(() => AppearanceController.SetCustomColors(colors), UiLanguage.Pick("已应用并保存自定义颜色。", "Custom colors applied and saved."));
    }

    private void RestoreCustomColorsButton_Click(object sender, RoutedEventArgs e)
        => TryApply(() => AppearanceController.SelectPreset("custom"), UiLanguage.Pick("已恢复上次自定义颜色。", "Previous custom colors restored."));

    private void ColorPicker_ColorChanged(ColorPicker sender, ColorChangedEventArgs args)
    {
        if (_refreshing) return;
        _draftColors = DraftColors().Normalize();
        UpdateDraftColorPresentation();
    }

    private void PopulateImportedArtwork(AppearancePreferences preferences)
    {
        ImportedArtworkHost.Children.Clear();
        if (preferences.Library.Count == 0)
        {
            ImportedArtworkHost.Children.Add(new TextBlock { Text = UiLanguage.Pick("还没有上传图片。", "No images have been uploaded."), Style = (Style)Application.Current.Resources["SettingsSectionHintStyle"] });
            return;
        }
        foreach (var artwork in preferences.Library)
        {
            var isCurrent = string.Equals(preferences.ArtworkId, artwork.Id, StringComparison.Ordinal);
            var row = new Grid { ColumnSpacing = 8, MinHeight = 50 };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            var thumbnail = new Image
            {
                Width = 58, Height = 42, Stretch = Stretch.Uniform,
                Source = AppearanceController.ArtworkBitmap(artwork.Id, 116),
            };
            var select = new Button
            {
                Content = ImportedAssetSelectContent(artwork.Name, isCurrent, maxLines: 2),
                Tag = artwork, HorizontalContentAlignment = HorizontalAlignment.Left, Style = ToolbarButtonStyle(),
            };
            AutomationProperties.SetAutomationId(select, $"AppearanceArtwork_{artwork.Id}");
            AutomationProperties.SetName(select, UiLanguage.Pick(
                $"使用本地背景图片 {artwork.Name}" + (isCurrent ? "，当前正在使用" : string.Empty),
                $"Use local background image {artwork.Name}" + (isCurrent ? ", currently in use" : string.Empty)));
            AutomationProperties.SetItemStatus(select, isCurrent ? UiLanguage.Pick("当前正在使用", "Currently in use") : string.Empty);
            select.Click += ImportedArtworkSelect_Click;
            var remove = new Button { Content = UiLanguage.Pick("移除", "Remove"), Tag = artwork, Style = ToolbarButtonStyle() };
            AutomationProperties.SetAutomationId(remove, $"AppearanceRemoveArtwork_{artwork.Id}");
            AutomationProperties.SetName(remove, UiLanguage.Pick($"移除本地背景图片 {artwork.Name}", $"Remove local background image {artwork.Name}"));
            remove.Click += ImportedArtworkRemove_Click;
            row.Children.Add(thumbnail);
            Grid.SetColumn(select, 1);
            row.Children.Add(select);
            Grid.SetColumn(remove, 2);
            row.Children.Add(remove);
            ImportedArtworkHost.Children.Add(row);
        }
    }

    private void PopulateImportedIcons(AppearancePreferences preferences)
    {
        ImportedIconHost.Children.Clear();
        if (preferences.IconLibrary.Count == 0)
        {
            ImportedIconHost.Children.Add(new TextBlock { Text = UiLanguage.Pick("还没有上传标识。", "No icons have been uploaded."), Style = (Style)Application.Current.Resources["SettingsSectionHintStyle"] });
            return;
        }
        foreach (var icon in preferences.IconLibrary)
        {
            var isCurrent = string.Equals(preferences.IconId, icon.Id, StringComparison.Ordinal);
            var row = new Grid { ColumnSpacing = 8, MinHeight = 42 };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.Children.Add(new Image { Width = 32, Height = 32, Stretch = Stretch.Uniform, Source = AppearanceController.IconBitmap(icon.Id, 64) });
            var select = new Button { Content = ImportedAssetSelectContent(icon.Name, isCurrent), Tag = icon, HorizontalContentAlignment = HorizontalAlignment.Left, Style = ToolbarButtonStyle() };
            AutomationProperties.SetAutomationId(select, $"AppearanceIcon_{icon.Id}");
            AutomationProperties.SetName(select, UiLanguage.Pick(
                $"使用本地应用标识 {icon.Name}" + (isCurrent ? "，当前正在使用" : string.Empty),
                $"Use local application icon {icon.Name}" + (isCurrent ? ", currently in use" : string.Empty)));
            AutomationProperties.SetItemStatus(select, isCurrent ? UiLanguage.Pick("当前正在使用", "Currently in use") : string.Empty);
            select.Click += ImportedIconSelect_Click;
            var remove = new Button { Content = UiLanguage.Pick("移除", "Remove"), Tag = icon, Style = ToolbarButtonStyle() };
            AutomationProperties.SetAutomationId(remove, $"AppearanceRemoveIcon_{icon.Id}");
            AutomationProperties.SetName(remove, UiLanguage.Pick($"移除本地应用标识 {icon.Name}", $"Remove local application icon {icon.Name}"));
            remove.Click += ImportedIconRemove_Click;
            Grid.SetColumn(select, 1);
            Grid.SetColumn(remove, 2);
            row.Children.Add(select);
            row.Children.Add(remove);
            ImportedIconHost.Children.Add(row);
        }
    }

    private static Grid ImportedAssetSelectContent(string name, bool isCurrent, int maxLines = 1)
    {
        var content = new Grid
        {
            ColumnSpacing = 6,
            ColumnDefinitions =
            {
                new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) },
                new ColumnDefinition { Width = new GridLength(16) },
            },
        };
        var label = new TextBlock { Text = name, TextTrimming = TextTrimming.CharacterEllipsis, MaxLines = maxLines, VerticalAlignment = VerticalAlignment.Center };
        var current = new FontIcon
        {
            Glyph = "\uE73E",
            FontSize = 13,
            Foreground = (Brush)Application.Current.Resources["AccentBrush"],
            HorizontalAlignment = HorizontalAlignment.Right,
            VerticalAlignment = VerticalAlignment.Center,
            Opacity = isCurrent ? 1 : 0,
        };
        Grid.SetColumn(current, 1);
        content.Children.Add(label);
        content.Children.Add(current);
        return content;
    }

    private void ImportedArtworkSelect_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: ImportedArtwork artwork })
            TryApply(() => AppearanceController.SelectArtwork(artwork.Id),
                UiLanguage.Pick($"已应用背景图片「{artwork.Name}」。", $"Applied background image “{artwork.Name}”."));
    }

    private void ImportedArtworkRemove_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: ImportedArtwork artwork })
            TryApply(() => AppearanceController.RemoveArtwork(artwork.Id),
                UiLanguage.Pick($"已移除背景图片「{artwork.Name}」。", $"Removed background image “{artwork.Name}”."));
    }

    private void ImportedIconSelect_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: ImportedBrandIcon icon })
            TryApply(() => AppearanceController.SelectIcon(icon.Id),
                UiLanguage.Pick($"已应用本地标识「{icon.Name}」。", $"Applied local icon “{icon.Name}”."));
    }

    private void ImportedIconRemove_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: ImportedBrandIcon icon })
            TryApply(() => AppearanceController.RemoveIcon(icon.Id),
                UiLanguage.Pick($"已移除本地标识「{icon.Name}」。", $"Removed local icon “{icon.Name}”."));
    }

    private void ApplyDirectAppearanceSelection(
        Action apply,
        string success,
        Action<AppearancePreferences, AppearancePreferences> updatePresentation,
        Action<AppearancePreferences> restoreSelection)
    {
        var previous = AppearanceController.Current;
        var revision = ++_directSelectionRevision;
        try
        {
            _updatingDirectAppearanceSelection = true;
            apply();
            updatePresentation(previous, AppearanceController.Current);
            _briefFeedback.Update(AppearanceFeedbackText, success, AppearanceController.Warning);
        }
        catch (Exception error)
        {
            RestoreDirectSelectionAfterDispatch(revision, restoreSelection);
            AppearanceFeedbackText.Text = Equals(previous, AppearanceController.Current)
                ? UiLanguage.Pick($"外观未能应用：{error.Message}", $"Appearance could not be applied: {error.Message}")
                : UiLanguage.Pick($"外观已保存，但显示未能刷新：{error.Message}", $"Appearance was saved but the display could not refresh: {error.Message}");
        }
        finally
        {
            _updatingDirectAppearanceSelection = false;
        }
    }

    private void RestoreDirectSelectionAfterDispatch(long revision, Action<AppearancePreferences> restoreSelection)
    {
        _ = DispatcherQueue.TryEnqueue(() =>
        {
            if (revision != _directSelectionRevision) return;
            var wasRefreshing = _refreshing;
            _refreshing = true;
            try { restoreSelection(AppearanceController.Current); }
            finally { _refreshing = wasRefreshing; }
        });
    }

    private bool TryApply(Action apply, string success)
    {
        try
        {
            _pendingFeedback = success;
            apply();
            // Every controller commit publishes Changed synchronously. Keep a small
            // fallback for a no-op implementation without paying for a second refresh.
            if (_pendingFeedback is not null)
            {
                var feedback = _pendingFeedback;
                _pendingFeedback = null;
                Refresh(feedback);
            }
            return true;
        }
        catch (Exception error)
        {
            _pendingFeedback = null;
            AppearanceFeedbackText.Text = UiLanguage.Pick($"外观未能应用：{error.Message}", $"Appearance could not be applied: {error.Message}");
            AppearanceFeedbackText.StartBringIntoView();
            return false;
        }
    }

    private static string ArtworkName(AppearancePreferences preferences, string id)
    {
        var artwork = AppearanceCatalog.Artworks.FirstOrDefault(item => item.Id == id);
        return artwork is not null ? UiStyleNames.Artwork(artwork.Id, artwork.Name)
            : preferences.Library.FirstOrDefault(item => item.Id == id)?.Name
                ?? (id == "none" ? UiLanguage.Pick("不显示", "Do not show") : UiLanguage.Pick("本地图片", "Local image"));
    }

    private static string IconName(AppearancePreferences preferences, string id)
    {
        var icon = AppearanceCatalog.BrandIcons.FirstOrDefault(item => item.Id == id);
        return icon is not null ? UiStyleNames.Icon(icon.Id, icon.Name)
            : preferences.IconLibrary.FirstOrDefault(item => item.Id == id)?.Name
                ?? UiLanguage.Pick("本地标识", "Local icon");
    }

    private void SelectPlacement(string placement)
        => ArtworkPlacementBox.SelectedItem = ArtworkPlacementBox.Items.OfType<RadioButton>()
            .FirstOrDefault(item => string.Equals(item.Tag as string, placement, StringComparison.OrdinalIgnoreCase));

    private bool CanKeepDraft(AppearancePreferences preferences)
        => _draftColors is not null
            && _draftBaseColors is not null
            && string.Equals(_draftPaletteId, preferences.PaletteId, StringComparison.Ordinal)
            && Equals(_draftBaseColors.Normalize(), preferences.Colors.Normalize());

    private void SetPickerColors(AppearanceColors colors, string? paletteId = null)
    {
        if (paletteId is not null)
        {
            _draftPaletteId = paletteId;
            _draftBaseColors = colors.Normalize();
            _draftColors = _draftBaseColors;
        }
        colors = (_draftColors ?? colors).Normalize();
        RailColorPicker.Color = ColorFromHex(colors.Rail);
        CanvasColorPicker.Color = ColorFromHex(colors.Canvas);
        AccentColorPicker.Color = ColorFromHex(colors.Accent);
        UpdateDraftColorPresentation();
    }

    private AppearanceColors DraftColors()
        => new(Hex(RailColorPicker.Color), Hex(CanvasColorPicker.Color), Hex(AccentColorPicker.Color));

    private void UpdateDraftColorPresentation()
    {
        var colors = (_draftColors ?? DraftColors()).Normalize();
        RailDraftSwatch.Background = Brush(colors.Rail);
        CanvasDraftSwatch.Background = Brush(colors.Canvas);
        AccentDraftSwatch.Background = Brush(colors.Accent);
        RailColorHexText.Text = colors.Rail;
        CanvasColorHexText.Text = colors.Canvas;
        AccentColorHexText.Text = colors.Accent;
    }

    private static SolidColorBrush Brush(string hex) => new(ColorFromHex(hex));

    private static Style ToolbarButtonStyle() => (Style)Application.Current.Resources["ToolbarButtonStyle"];

    private static string Hex(Color color) => $"#{color.R:X2}{color.G:X2}{color.B:X2}";

    private static Color ColorFromHex(string value)
    {
        var hex = value.Trim().TrimStart('#');
        if (hex.Length != 6 || !uint.TryParse(hex, System.Globalization.NumberStyles.HexNumber, null, out var rgb))
            throw new ArgumentException(UiLanguage.Pick("颜色必须是六位十六进制值，例如 #24624F。", "Colors must use six hexadecimal digits, for example #24624F."), nameof(value));
        return Color.FromArgb(255, (byte)(rgb >> 16), (byte)(rgb >> 8), (byte)rgb);
    }
}
