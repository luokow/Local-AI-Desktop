using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;
using Windows.UI;

namespace QwenLocalChat_WinUI;

public sealed record ThemeCard(string Name, string Description, ImageBrush Artwork, Brush RailBrush, Brush CanvasBrush, Brush AccentBrush);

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
    private readonly Dictionary<string, WorkspaceArtworkDraft> _workspaceArtworkDrafts = new(StringComparer.Ordinal);
    private readonly Dictionary<string, WorkspacePageText> _pageTextDrafts = new(StringComparer.Ordinal);
    private string _workspaceArtworkWorkspace = "chat";
    private string _pageTextWorkspace = "chat";
    // A ComboBox or RadioButtons selection is still being dispatched when its
    // handler commits the new appearance. Rebuilding that same native control
    // from the synchronous Changed event corrupts the active selection session.
    private bool _updatingDirectAppearanceSelection;
    private long _directSelectionRevision;

    public AppearanceSettingsView()
    {
        InitializeComponent();
        foreach (var field in new[] { StyleNameBox, StyleRailColorBox, StyleCanvasColorBox, StyleAccentColorBox })
            field.TextChanged += (_, _) => StyleEditorHint.Text = string.Empty;
        Loaded += AppearanceSettingsView_Loaded;
        Unloaded += AppearanceSettingsView_Unloaded;
    }

    private void AppearanceSettingsView_Loaded(object sender, RoutedEventArgs e)
    {
        AppearanceController.Changed += Controller_Changed;
        Refresh();
    }

    private void AppearanceSettingsView_Unloaded(object sender, RoutedEventArgs e)
        => AppearanceController.Changed -= Controller_Changed;

    private void Controller_Changed()
    {
        if (_updatingDirectAppearanceSelection) return;
        var feedback = _pendingFeedback;
        _pendingFeedback = null;
        Refresh(feedback);
    }

    private void AppearanceRoot_SizeChanged(object sender, SizeChangedEventArgs e)
        => UpdatePresetLayout(e.NewSize.Width);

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
            CurrentAppearanceText.Text = $"当前：{preferences.PaletteName}";
            AppearanceFeedbackText.Text = feedback ?? AppearanceController.Warning ?? string.Empty;
            if (CanKeepDraft(preferences)) SetPickerColors(_draftColors!);
            else SetPickerColors(preferences.Colors, preferences.PaletteId);
            RestoreCustomColorsButton.Visibility = preferences.CustomColors is not null && preferences.PaletteId != "custom"
                ? Visibility.Visible : Visibility.Collapsed;
            PopulatePresetCards(preferences);
            PopulateManagedStyles(preferences);
            PopulateArtworkPicker(preferences);
            PopulateWorkspaceArtwork(preferences);
            PopulateIconPicker(preferences);
            SelectPlacement(preferences.Placement);
            PopulateImportedArtwork(preferences);
            PopulateImportedIcons(preferences);
        }
        catch (Exception error)
        {
            AppearanceFeedbackText.Text = $"无法读取外观：{error.Message}";
        }
        finally
        {
            _refreshing = false;
        }
    }

    private void PopulatePresetCards(AppearancePreferences preferences)
    {
        PresetGrid.Children.Clear();
        foreach (var preset in preferences.ManageableAppearances)
        {
            var preview = new ImageBrush
            {
                ImageSource = AppearanceController.ArtworkBitmap(preset.ArtworkId, 360),
                Stretch = Stretch.UniformToFill,
            };
            var button = new Button
            {
                Tag = preset.Id,
                Style = (Style)Resources["AppearancePresetCardStyle"],
                ContentTemplate = (DataTemplate)Resources["ThemeCardTemplate"],
                Content = new ThemeCard(preset.Name, preset.Description, preview, Brush(preset.Colors.Rail), Brush(preset.Colors.Canvas), Brush(preset.Colors.Accent)),
                BorderBrush = new SolidColorBrush(ColorFromHex(preferences.Colors.Accent)) { Opacity = preferences.PaletteId == preset.Id ? 1 : 0.34 },
                BorderThickness = new Thickness(preferences.PaletteId == preset.Id ? 2 : 1)
            };
            AutomationProperties.SetAutomationId(button, "AppearancePreset" + char.ToUpperInvariant(preset.Id[0]) + preset.Id[1..]);
            AutomationProperties.SetName(button, $"应用{preset.Name}外观");
            button.Click += PresetButton_Click;
            PresetGrid.Children.Add(button);
        }
        UpdatePresetLayout(AppearanceRoot.ActualWidth);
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
            var swatches = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 3, VerticalAlignment = VerticalAlignment.Center };
            foreach (var color in new[] { style.Colors.Rail, style.Colors.Canvas, style.Colors.Accent })
                swatches.Children.Add(new Border { Width = 10, Height = 24, CornerRadius = new CornerRadius(3), Background = Brush(color) });
            var label = new TextBlock
            {
                Text = style.IsHidden ? $"{style.Name} · 已隐藏" : style.Name,
                TextTrimming = TextTrimming.CharacterEllipsis,
                VerticalAlignment = VerticalAlignment.Center,
            };
            AutomationProperties.SetAutomationId(label, $"AppearanceManagedStyle_{style.Id}");
            AutomationProperties.SetName(label, style.IsHidden ? $"已隐藏的风格 {style.Name}" : $"风格 {style.Name}");
            var edit = new Button { Content = "编辑", Tag = style, Style = ToolbarButtonStyle(), IsEnabled = !style.IsHidden };
            AutomationProperties.SetAutomationId(edit, $"AppearanceEditStyle_{style.Id}");
            AutomationProperties.SetName(edit, $"编辑风格 {style.Name}");
            edit.Click += ManagedStyleEdit_Click;
            if (style.IsBuiltIn && style.IsOverridden && !style.IsHidden)
            {
                var restore = new Button { Content = "恢复默认", Tag = style, Style = ToolbarButtonStyle() };
                AutomationProperties.SetAutomationId(restore, $"AppearanceRestoreStyle_{style.Id}");
                AutomationProperties.SetName(restore, $"恢复内置风格 {style.Name} 的默认搭配");
                restore.Click += ManagedStyleRestoreDefault_Click;
                Grid.SetColumn(restore, 3);
                row.Children.Add(restore);
            }
            var actionText = style.IsHidden ? "恢复" : style.IsBuiltIn ? "隐藏" : "删除";
            var action = new Button { Content = actionText, Tag = style, Style = ToolbarButtonStyle() };
            AutomationProperties.SetAutomationId(action, style.IsHidden
                ? $"AppearanceRestoreStyle_{style.Id}"
                : $"AppearanceRemoveStyle_{style.Id}");
            AutomationProperties.SetName(action, style.IsHidden ? $"恢复内置风格 {style.Name}" : $"{actionText}风格 {style.Name}");
            action.Click += ManagedStyleRemoveOrRestore_Click;
            row.Children.Add(swatches);
            Grid.SetColumn(label, 1); row.Children.Add(label);
            Grid.SetColumn(edit, 2); row.Children.Add(edit);
            Grid.SetColumn(action, style.IsBuiltIn && style.IsOverridden && !style.IsHidden ? 4 : 3); row.Children.Add(action);
            ManagedStylesHost.Children.Add(row);
        }
    }

    private void UpdatePresetLayout(double availableWidth)
    {
        bool wide = availableWidth >= 610;
        ArtworkSample.Visibility = wide && ArtworkSample.Background != null ? Visibility.Visible : Visibility.Collapsed;
        ArtworkSample.Width = Math.Clamp(availableWidth * 0.42, 150, 330);
        ArtworkSample.Height = ArtworkSample.Width * 0.52;
        int columns = wide ? 4 : 2;
        int rows = (PresetGrid.Children.Count + columns - 1) / columns;
        if (PresetGrid.ColumnDefinitions.Count != columns || PresetGrid.RowDefinitions.Count != rows)
        {
            PresetGrid.ColumnDefinitions.Clear();
            PresetGrid.RowDefinitions.Clear();
            for (int index = 0; index < columns; index++)
                PresetGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            for (int index = 0; index < rows; index++)
                PresetGrid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        }
        var cards = PresetGrid.Children;
        for (int index = 0; index < cards.Count; index++)
        {
            var card = (Button)cards[index];
            Grid.SetRow(card, index / columns);
            Grid.SetColumn(card, index % columns);
        }
    }

    private void PopulateArtworkPicker(AppearancePreferences preferences)
    {
        ArtworkPicker.Items.Clear();
        foreach (var artwork in AppearanceCatalog.Artworks)
            ArtworkPicker.Items.Add(new ComboBoxItem { Content = artwork.Name, Tag = artwork.Id });
        foreach (var artwork in preferences.Library)
            ArtworkPicker.Items.Add(new ComboBoxItem { Content = $"本地 · {artwork.Name}", Tag = artwork.Id });
        ArtworkPicker.SelectedItem = ArtworkPicker.Items.OfType<ComboBoxItem>()
            .FirstOrDefault(item => string.Equals(item.Tag as string, preferences.ArtworkId, StringComparison.Ordinal));
    }

    private void PresetButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: string id }) return;
        var name = AppearanceController.Current.ManageableAppearances.FirstOrDefault(preset => preset.Id == id)?.Name ?? id;
        TryApply(() => AppearanceController.SelectPreset(id), $"已应用「{name}」。");
    }

    private void NewStyleButton_Click(object sender, RoutedEventArgs e)
    {
        var current = AppearanceController.Current;
        _editingStyleId = null;
        StyleEditorTitle.Text = "新建风格";
        StyleNameBox.Text = string.Empty;
        SetStyleEditorColors(current.Colors);
        PopulateStyleEditorChoices(current, current.ArtworkId, current.Placement, current.IconId);
        StyleEditorHint.Text = string.Empty;
        StyleEditor.Visibility = Visibility.Visible;
        StyleNameBox.Focus(FocusState.Programmatic);
    }

    private void ManagedStyleEdit_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: AppearanceOption style }) return;
        _editingStyleId = style.Id;
        StyleEditorTitle.Text = style.IsBuiltIn ? $"编辑内置风格「{style.Name}」" : $"编辑「{style.Name}」";
        StyleNameBox.Text = style.EditableName;
        SetStyleEditorColors(style.Colors);
        PopulateStyleEditorChoices(AppearanceController.Current, style.ArtworkId, style.Placement, style.IconId);
        StyleEditorHint.Text = string.Empty;
        StyleEditor.Visibility = Visibility.Visible;
        StyleNameBox.Focus(FocusState.Programmatic);
    }

    private async void ManagedStyleRemoveOrRestore_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: AppearanceOption style }) return;
        if (style.IsHidden)
        {
            TryApply(() => AppearanceController.RestoreBuiltIn(style.Id), $"已恢复内置风格「{style.Name}」。");
            return;
        }

        var title = style.IsBuiltIn ? $"隐藏「{style.Name}」？" : $"删除「{style.Name}」？";
        var message = style.IsBuiltIn
            ? "隐藏会移除这套风格及其当前自定义覆盖。它仍会保留在此处，可随时恢复为默认搭配。"
            : "删除后无法从风格列表恢复。";
        if (!await ConfirmStyleRemovalAsync(title, message, style.IsBuiltIn ? "隐藏风格" : "删除风格"))
            return;
        TryApply(() => AppearanceController.RemoveCombination(style.Id), style.IsBuiltIn
            ? $"已隐藏内置风格「{style.Name}」，可在这里恢复。"
            : $"已删除「{style.Name}」。");
    }

    private async void ManagedStyleRestoreDefault_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: AppearanceOption style }) return;
        if (!await ConfirmStyleRemovalAsync($"恢复「{style.Name}」默认风格？",
                "你对这套内置风格的名称、配色、图片位置和标识修改会被移除，随后恢复为应用提供的默认搭配。",
                "恢复默认"))
            return;
        TryApply(() => AppearanceController.RestoreBuiltIn(style.Id), $"已恢复「{style.Name}」的默认风格。");
    }

    private async Task<bool> ConfirmStyleRemovalAsync(string title, string message, string confirmLabel)
    {
        if (XamlRoot is null) return false;
        var dialog = new ContentDialog
        {
            XamlRoot = XamlRoot,
            Title = title,
            Content = message,
            PrimaryButtonText = confirmLabel,
            CloseButtonText = "取消",
            DefaultButton = ContentDialogButton.Close
        };
        return await dialog.ShowAsync() == ContentDialogResult.Primary;
    }

    private void CancelStyleEditorButton_Click(object sender, RoutedEventArgs e)
    {
        _editingStyleId = null;
        StyleEditor.Visibility = Visibility.Collapsed;
        StyleEditorHint.Text = string.Empty;
    }

    private void SaveStyleEditorButton_Click(object sender, RoutedEventArgs e)
    {
        var name = StyleNameBox.Text?.Trim();
        if (string.IsNullOrWhiteSpace(name))
        {
            StyleEditorHint.Text = "请先填写风格名称。";
            return;
        }
        if (StyleArtworkPicker.SelectedItem is not ComboBoxItem { Tag: string artworkId } ||
            StyleIconPicker.SelectedItem is not ComboBoxItem { Tag: string iconId } ||
            StylePlacementBox.SelectedItem is not RadioButton { Tag: string placement })
        {
            StyleEditorHint.Text = "请补齐背景图片、呈现位置和左上角标识。";
            return;
        }
        try
        {
            var colors = new AppearanceColors(StyleRailColorBox.Text ?? string.Empty, StyleCanvasColorBox.Text ?? string.Empty, StyleAccentColorBox.Text ?? string.Empty).Normalize();
            var id = _editingStyleId;
            AppearanceController.UpsertCombination(id, name, colors, artworkId, placement, iconId);
            Refresh(id is null ? $"已新建并应用「{name}」。" : $"已保存并应用「{name}」。");
            _editingStyleId = null;
            StyleEditor.Visibility = Visibility.Collapsed;
        }
        catch (Exception error)
        {
            StyleEditorHint.Text = $"无法保存：{error.Message}";
        }
    }

    private void PopulateStyleEditorChoices(AppearancePreferences preferences, string artworkId, string placement, string iconId)
    {
        StyleArtworkPicker.Items.Clear();
        StyleArtworkPicker.Items.Add(new ComboBoxItem { Content = "不显示", Tag = "none" });
        foreach (var artwork in AppearanceCatalog.Artworks)
            StyleArtworkPicker.Items.Add(new ComboBoxItem { Content = artwork.Name, Tag = artwork.Id });
        foreach (var artwork in preferences.Library)
            StyleArtworkPicker.Items.Add(new ComboBoxItem { Content = $"本地 · {artwork.Name}", Tag = artwork.Id });
        StyleArtworkPicker.SelectedItem = StyleArtworkPicker.Items.OfType<ComboBoxItem>().FirstOrDefault(item => Equals(item.Tag, artworkId));

        StyleIconPicker.Items.Clear();
        foreach (var icon in AppearanceCatalog.BrandIcons)
            StyleIconPicker.Items.Add(new ComboBoxItem { Content = $"主题 · {icon.Name}", Tag = icon.Id });
        foreach (var icon in preferences.IconLibrary)
            StyleIconPicker.Items.Add(new ComboBoxItem { Content = $"本地 · {icon.Name}", Tag = icon.Id });
        StyleIconPicker.SelectedItem = StyleIconPicker.Items.OfType<ComboBoxItem>().FirstOrDefault(item => Equals(item.Tag, iconId));
        StylePlacementBox.SelectedItem = StylePlacementBox.Items.OfType<RadioButton>().FirstOrDefault(item => Equals(item.Tag, placement));
    }

    private void SetStyleEditorColors(AppearanceColors colors)
    {
        StyleRailColorBox.Text = colors.Rail;
        StyleCanvasColorBox.Text = colors.Canvas;
        StyleAccentColorBox.Text = colors.Accent;
    }

    private void ArtworkPicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_refreshing || ArtworkPicker.SelectedItem is not ComboBoxItem { Tag: string id }) return;
        ApplyDirectAppearanceSelection(() => AppearanceController.SelectArtwork(id), "已更换背景图片。",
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
            IconPicker.Items.Add(new ComboBoxItem { Content = $"主题 · {icon.Name}", Tag = icon.Id });
        foreach (var icon in preferences.IconLibrary)
            IconPicker.Items.Add(new ComboBoxItem { Content = $"本地 · {icon.Name}", Tag = icon.Id });
        IconPicker.SelectedItem = IconPicker.Items.OfType<ComboBoxItem>()
            .FirstOrDefault(item => string.Equals(item.Tag as string, preferences.IconId, StringComparison.Ordinal));
        UpdateIconPresentation(preferences);
    }

    private void UpdateIconPresentation(AppearancePreferences preferences)
    {
        IconPreview.Source = AppearanceController.IconBitmap(preferences.IconId, 128);
        IconStatusText.Text = string.IsNullOrWhiteSpace(preferences.IconFile)
            ? $"当前标识：{IconName(preferences, preferences.IconId)}"
            : "当前标识：已导入本地图片（保持原始比例与透明区域）。";
    }

    private void IconPicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_refreshing || IconPicker.SelectedItem is not ComboBoxItem { Tag: string id }) return;
        ApplyDirectAppearanceSelection(() => AppearanceController.SelectIcon(id), "已更换应用标识，背景保持不变。",
            (_, current) => UpdateIconPresentation(current), RestoreIconSelection);
    }

    private async void ImportIconButton_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            if (XamlRoot is null) throw new InvalidOperationException("外观面板尚未准备好。");
            AppearanceFeedbackText.Text = "正在选择本地标识…";
            _pendingFeedback = "已上传并应用本地标识，背景保持不变。";
            bool applied = await AppearanceController.PickLocalIconAsync(XamlRoot);
            if (!applied)
            {
                _pendingFeedback = null;
                AppearanceFeedbackText.Text = "未更换应用标识。";
            }
        }
        catch (Exception error)
        {
            _pendingFeedback = null;
            AppearanceFeedbackText.Text = $"导入标识失败：{error.Message}";
        }
    }

    private void FollowThemeIconButton_Click(object sender, RoutedEventArgs e)
        => TryApply(AppearanceController.FollowThemeIcon, "已恢复为当前主题的配套标识，背景保持不变。");

    private async void ImportArtworkButton_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            if (XamlRoot is null) throw new InvalidOperationException("外观面板尚未准备好。");
            AppearanceFeedbackText.Text = "正在选择本地图片…";
            _pendingFeedback = "已上传并应用本地背景图片。";
            bool applied = await AppearanceController.PickLocalArtworkAsync(XamlRoot);
            if (!applied)
            {
                _pendingFeedback = null;
                AppearanceFeedbackText.Text = "未更换背景图片。";
            }
        }
        catch (Exception error)
        {
            _pendingFeedback = null;
            AppearanceFeedbackText.Text = $"导入背景图片失败：{error.Message}";
        }
    }

    private void NoArtworkButton_Click(object sender, RoutedEventArgs e)
        => TryApply(() => AppearanceController.SelectArtwork("none"), "已隐藏背景图片。");

    private void ArtworkPlacementBox_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_refreshing || ArtworkPlacementBox.SelectedItem is not RadioButton { Tag: string placement }) return;
        ApplyDirectAppearanceSelection(() => AppearanceController.SetPlacement(placement),
            placement == "background" ? "背景图片已作为淡化工作区背景。" : "背景图片已显示为首页题图。",
            (previous, current) =>
            {
                UpdateArtworkPresentation(current);
                UpdateFollowingWorkspaceArtwork(previous, current);
            }, RestoreArtworkSelection);
    }

    private void UpdateArtworkPresentation(AppearancePreferences preferences)
    {
        var currentImage = AppearanceController.ArtworkBitmap(preferences.ArtworkId, 480);
        ArtworkSample.Background = currentImage is null ? null :
            new ImageBrush { ImageSource = currentImage, Stretch = Stretch.UniformToFill };
        UpdatePresetLayout(AppearanceRoot.ActualWidth);
        ArtworkStatusText.Text = string.IsNullOrWhiteSpace(preferences.ImageFile)
            ? $"当前背景图片：{ArtworkName(preferences, preferences.ArtworkId)}"
            : "当前背景图片：已导入本地图片";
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
        WorkspaceArtworkPicker.Items.Add(new ComboBoxItem { Content = "不显示", Tag = "none" });
        foreach (var artwork in AppearanceCatalog.Artworks)
            WorkspaceArtworkPicker.Items.Add(new ComboBoxItem { Content = artwork.Name, Tag = artwork.Id });
        foreach (var artwork in preferences.Library)
            WorkspaceArtworkPicker.Items.Add(new ComboBoxItem { Content = $"本地 · {artwork.Name}", Tag = artwork.Id });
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
        var saved = AppearanceController.Current.ArtworkFor(_workspaceArtworkWorkspace);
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
        var saved = AppearanceController.Current.ArtworkFor(workspace);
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
        WorkspaceArtworkStatusText.Text = draft is not null
            ? "此工作区有尚未应用的图片设置。"
            : AppearanceController.Current.WorkspaceArtworkOverrides.ContainsKey(workspace)
                ? "此工作区正在使用单独的图片设置。"
                : "此工作区跟随全局背景。";
    }

    private string PageTextWorkspaceId => (PageTextWorkspace.SelectedItem as ComboBoxItem)?.Tag as string ?? "chat";

    private void PopulatePageText(AppearancePreferences preferences)
    {
        _pageTextWorkspace = PageTextWorkspaceId;
        var text = CurrentPageTextDraft() ?? preferences.PageTextFor(PageTextWorkspaceId);
        PageTextSection.Text = text.Section;
        PageTextHeading.Text = text.Heading;
        PageTextDescription.Text = text.Description;
        PageTextIdle.Text = text.Idle;
    }

    private WorkspacePageText? CurrentPageTextDraft()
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
        var draft = new WorkspacePageText(PageTextSection.Text, PageTextHeading.Text, PageTextDescription.Text, PageTextIdle.Text);
        if (draft == AppearanceController.Current.PageTextFor(_pageTextWorkspace))
        {
            _pageTextDrafts.Remove(_pageTextWorkspace);
            return;
        }
        _pageTextDrafts[_pageTextWorkspace] = draft;
    }

    private void WorkspaceArtworkDraft_Changed(object sender, SelectionChangedEventArgs e)
    {
        StoreWorkspaceArtworkDraft();
    }

    private void PageTextDraft_Changed(object sender, TextChangedEventArgs e)
    {
        StorePageTextDraft();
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
    }

    private void SavePageText_Click(object sender, RoutedEventArgs e)
    {
        var workspace = PageTextWorkspaceId;
        var draft = CurrentPageTextDraft();
        _pageTextDrafts.Remove(workspace);
        if (!TryApply(() => AppearanceController.SetPageText(workspace,
                new(PageTextSection.Text, PageTextHeading.Text, PageTextDescription.Text, PageTextIdle.Text)), "首页文字已保存。")
            && draft is not null)
            _pageTextDrafts[workspace] = draft;
    }

    private void ResetPageText_Click(object sender, RoutedEventArgs e)
    {
        var workspace = PageTextWorkspaceId;
        var draft = CurrentPageTextDraft();
        _pageTextDrafts.Remove(workspace);
        if (!TryApply(() => AppearanceController.SetPageText(workspace, null), "此工作区已恢复默认文字。")
            && draft is not null)
            _pageTextDrafts[workspace] = draft;
    }

    private void WorkspaceArtworkWorkspacePicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_refreshing) return;
        StoreWorkspaceArtworkDraft();
        Refresh();
    }

    private void ApplyWorkspaceArtwork_Click(object sender, RoutedEventArgs e) => SaveWorkspaceArtwork();

    private void WorkspaceArtworkOpacity_ValueChanged(object sender, RangeBaseValueChangedEventArgs args)
    {
        if (_refreshing) return;
        WorkspaceArtworkOpacityText.Text = $"{args.NewValue:0}%";
        StoreWorkspaceArtworkDraft();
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
                "已保存此工作区的图片设置。") && draft is not null)
            _workspaceArtworkDrafts[workspace] = draft;
    }

    private void ClearWorkspaceArtworkButton_Click(object sender, RoutedEventArgs e)
    {
        if (WorkspaceArtworkWorkspacePicker.SelectedItem is not ComboBoxItem { Tag: string workspace }) return;
        var draft = CurrentWorkspaceArtworkDraft();
        _workspaceArtworkDrafts.Remove(workspace);
        if (!TryApply(() => AppearanceController.ClearWorkspaceArtwork(workspace), "已恢复工作区跟随全局背景。")
            && draft is not null)
            _workspaceArtworkDrafts[workspace] = draft;
    }
    private void ApplyCustomColorsButton_Click(object sender, RoutedEventArgs e)
    {
        var colors = new AppearanceColors(Hex(RailColorPicker.Color), Hex(CanvasColorPicker.Color), Hex(AccentColorPicker.Color));
        TryApply(() => AppearanceController.SetCustomColors(colors), "已应用并保存自定义颜色。");
    }

    private void RestoreCustomColorsButton_Click(object sender, RoutedEventArgs e)
        => TryApply(() => AppearanceController.SelectPreset("custom"), "已恢复上次自定义颜色。");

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
            ImportedArtworkHost.Children.Add(new TextBlock { Text = "还没有上传图片。", Style = (Style)Application.Current.Resources["SettingsSectionHintStyle"] });
            return;
        }
        foreach (var artwork in preferences.Library)
        {
            var row = new Grid { ColumnSpacing = 8, MinHeight = 50 };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            var thumbnail = new Image
            {
                Width = 58, Height = 42, Stretch = Stretch.UniformToFill,
                Source = AppearanceController.ArtworkBitmap(artwork.Id, 116),
            };
            var select = new Button
            {
                Content = new TextBlock { Text = artwork.Name, TextTrimming = TextTrimming.CharacterEllipsis, MaxLines = 2 },
                Tag = artwork, HorizontalContentAlignment = HorizontalAlignment.Left, Style = ToolbarButtonStyle(),
            };
            AutomationProperties.SetAutomationId(select, $"AppearanceArtwork_{artwork.Id}");
            AutomationProperties.SetName(select, $"使用本地背景图片 {artwork.Name}");
            select.Click += ImportedArtworkSelect_Click;
            var remove = new Button { Content = "移除", Tag = artwork, Style = ToolbarButtonStyle() };
            AutomationProperties.SetAutomationId(remove, $"AppearanceRemoveArtwork_{artwork.Id}");
            AutomationProperties.SetName(remove, $"移除本地背景图片 {artwork.Name}");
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
            ImportedIconHost.Children.Add(new TextBlock { Text = "还没有上传标识。", Style = (Style)Application.Current.Resources["SettingsSectionHintStyle"] });
            return;
        }
        foreach (var icon in preferences.IconLibrary)
        {
            var row = new Grid { ColumnSpacing = 8, MinHeight = 42 };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.Children.Add(new Image { Width = 32, Height = 32, Stretch = Stretch.Uniform, Source = AppearanceController.IconBitmap(icon.Id, 64) });
            var select = new Button { Content = new TextBlock { Text = icon.Name, TextTrimming = TextTrimming.CharacterEllipsis }, Tag = icon, HorizontalContentAlignment = HorizontalAlignment.Left, Style = ToolbarButtonStyle() };
            AutomationProperties.SetAutomationId(select, $"AppearanceIcon_{icon.Id}");
            AutomationProperties.SetName(select, $"使用本地应用标识 {icon.Name}");
            select.Click += ImportedIconSelect_Click;
            var remove = new Button { Content = "移除", Tag = icon, Style = ToolbarButtonStyle() };
            AutomationProperties.SetAutomationId(remove, $"AppearanceRemoveIcon_{icon.Id}");
            AutomationProperties.SetName(remove, $"移除本地应用标识 {icon.Name}");
            remove.Click += ImportedIconRemove_Click;
            Grid.SetColumn(select, 1);
            Grid.SetColumn(remove, 2);
            row.Children.Add(select);
            row.Children.Add(remove);
            ImportedIconHost.Children.Add(row);
        }
    }

    private void ImportedArtworkSelect_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: ImportedArtwork artwork })
            TryApply(() => AppearanceController.SelectArtwork(artwork.Id), $"已应用背景图片「{artwork.Name}」。");
    }

    private void ImportedArtworkRemove_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: ImportedArtwork artwork })
            TryApply(() => AppearanceController.RemoveArtwork(artwork.Id), $"已移除背景图片「{artwork.Name}」。");
    }

    private void ImportedIconSelect_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: ImportedBrandIcon icon })
            TryApply(() => AppearanceController.SelectIcon(icon.Id), $"已应用本地标识「{icon.Name}」。");
    }

    private void ImportedIconRemove_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: ImportedBrandIcon icon })
            TryApply(() => AppearanceController.RemoveIcon(icon.Id), $"已移除本地标识「{icon.Name}」。");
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
            AppearanceFeedbackText.Text = success;
        }
        catch (Exception error)
        {
            RestoreDirectSelectionAfterDispatch(revision, restoreSelection);
            AppearanceFeedbackText.Text = Equals(previous, AppearanceController.Current)
                ? $"外观未能应用：{error.Message}"
                : $"外观已保存，但显示未能刷新：{error.Message}";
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
            AppearanceFeedbackText.Text = $"外观未能应用：{error.Message}";
            return false;
        }
    }

    private static string ArtworkName(AppearancePreferences preferences, string id)
        => AppearanceCatalog.Artworks.FirstOrDefault(artwork => artwork.Id == id)?.Name
            ?? preferences.Library.FirstOrDefault(artwork => artwork.Id == id)?.Name
            ?? (id == "none" ? "不显示" : "本地图片");

    private static string IconName(AppearancePreferences preferences, string id)
        => AppearanceCatalog.BrandIcons.FirstOrDefault(icon => icon.Id == id)?.Name
            ?? preferences.IconLibrary.FirstOrDefault(icon => icon.Id == id)?.Name
            ?? "本地标识";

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

    private bool HasUnappliedColorEdits()
        => !Equals((_draftColors ?? DraftColors()).Normalize(), AppearanceController.Current.Colors.Normalize());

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
            throw new ArgumentException("颜色必须是六位十六进制值，例如 #24624F。", nameof(value));
        return Color.FromArgb(255, (byte)(rgb >> 16), (byte)(rgb >> 8), (byte)rgb);
    }
}
