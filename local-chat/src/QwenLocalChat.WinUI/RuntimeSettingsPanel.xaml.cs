using CommunityToolkit.WinUI.Controls;
using Microsoft.UI.Composition;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Hosting;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;
using Windows.Globalization.NumberFormatting;

namespace QwenLocalChat_WinUI;

internal enum ImageSettingsAction { Overview, Current, SaveDefaults }

public sealed class SettingsSaveRequestedEventArgs(
    LocalChatSettings settings,
    VideoModelProfile editedVideoProfile,
    TextModelProfile? editedHanhuaFillProfile,
    ModelProfileCatalog texts,
    VideoModelProfileCatalog videos) : EventArgs
{
    public ModelProfileCatalog Texts { get; } = texts;
    public VideoModelProfileCatalog Videos { get; } = videos;
    public LocalChatSettings Settings { get; } = settings;
    public VideoModelProfile EditedVideoProfile { get; } = editedVideoProfile;
    public TextModelProfile? EditedHanhuaFillProfile { get; } = editedHanhuaFillProfile;
}

public sealed class MemoryAndLogSettingsChangedEventArgs(bool useMemos, bool saveChatLogs) : EventArgs
{
    public bool UseMemos { get; } = useMemos;
    public bool SaveChatLogs { get; } = saveChatLogs;
}

public sealed partial class RuntimeSettingsPanel : UserControl
{
    private const double TemperatureStep = 0.1;
    private const double PenaltyStep = 0.05;
    private const double RepeatPenaltyStep = 0.01;
    private LocalChatSettings _original = LocalChatSettings.SafeDefaults;
    // The controls may normalize stored values while loading (notably per-profile cards).
    // Compare edits with this populated snapshot instead of the pre-population settings record.
    private LocalChatSettings _openedDraft = LocalChatSettings.SafeDefaults;
    private VideoModelProfile? _openedVideoProfile;
    private TextModelProfile? _openedHanhuaFillProfile;
    private ModelProfileCatalog? _textProfiles;
    private string _projectRoot = "";
    private VideoModelProfileCatalog? _videoProfiles;
    private Dictionary<string, TextModelSettingsCard> _textCards = new(StringComparer.Ordinal);
    private Dictionary<string, VideoGenerationSettings> _videoCards = new(StringComparer.Ordinal);
    private string? _textCardId;
    private string? _videoCardId;
    private bool _populatingProfiles;
    private bool _isClosing;
    private bool _compositionReady;
    private bool _syncingCompactSettingsPagePicker;
    private bool _syncingThinkingMode;
    private bool _populatingReadingLayout = true;
    private ReadingLayoutPreferences _readingLayout = ReadingLayoutPreferences.SafeDefaults;
    private string _layoutWorkspace = "chat";
    private readonly Dictionary<string, TextBox> _phraseBoxes = new(StringComparer.Ordinal);

    private bool _contentReady;
    private string? _pendingTextStatus;
    private string? _pendingVideoStatus;
    private bool _pendingModelBusy;

    public RuntimeSettingsPanel() => InitializeComponent();

    private void VideoRandomSeedToggle_Toggled(object sender, RoutedEventArgs e)
    {
        if (VideoFixedSeedRow is null || VideoSeedBox is null) return;
        var label = UiLanguage.VideoSeedLabel(((ToggleSwitch)sender).IsOn);
        VideoFixedSeedRow.Header = label;
        AutomationProperties.SetName(VideoSeedBox, label);
    }

    // x:Load parents precede their children. The hidden form is never populated
    // with model profiles or a settings draft until the user actually opens it.
    private static readonly string[] FormParts =
    [
        nameof(PanelShell), nameof(TextSettingsSection), nameof(TextSettingsAdvancedSection),
        nameof(GenerationSettingsExpander), nameof(ContextControls), nameof(MemoryControls),
        nameof(BackendControls), nameof(ReasoningControls), nameof(LocalServiceControls),
        nameof(AttachmentTypes), nameof(AttachmentLimits), nameof(GeneralSettingsSection),
        nameof(VideoSettingsSection), nameof(VideoProfileParametersExpander),
        nameof(HanhuaSettingsSection), nameof(ReadingSettingsSection),
        nameof(AppearanceSettingsSection), nameof(StarterSettingsSection), nameof(ImageSettingsSection)
    ];
    private int _nextPart;

    internal bool ContentPrepared => _contentReady;

    internal void PrepareNextPart()
    {
        if (_contentReady) return;
        if (_nextPart < FormParts.Length)
        {
            _ = FindName(FormParts[_nextPart]);
            _nextPart++;
            return;
        }
        InitializeForm();
    }

    private void EnsureSettingsContent()
    {
        // A click takes over the remaining work without waiting for another timer.
        while (!_contentReady) PrepareNextPart();
    }

    private void InitializeForm()
    {
        LanguagePicker.SelectedIndex = UiLanguage.Selected == UiLanguage.English ? 1 : 0;
        InitializeSettingsSectionOrder();
        SyncCompactSettingsPagePicker();
        ApplyNavigationPreferenceLanguage();
        ConfigureTemperatureBox();
        ConfigurePenaltyBoxes();
        ConfigureIntegerBoxes();
        InitializeChatApiFields();
        ConfigurePathChoice(TextModelPathPickButton, TextModelPathEditButton, ModelPathBox, false);
        ModelPathBox.TextChanged += (_, _) =>
        {
            if (!_populatingProfiles) _updateSelectedFileLabel?.Invoke(ModelPathBox.Text.Trim());
        };
        ConfigurePathChoice(HanhuaPackRootPickButton, HanhuaPackRootEditButton, HanhuaPackRootBox, true);
        ConfigurePathChoice(HanhuaPythonExePickButton, HanhuaPythonExeEditButton, HanhuaPythonExeBox, false);
        ConfigurePathChoice(HanhuaMitRootPickButton, HanhuaMitRootEditButton, HanhuaMitRootBox, true);
        ConfigurePathChoice(HanhuaFillModelPickButton, HanhuaFillModelEditButton, HanhuaFillModelPathBox, false);
        ConfigurePathChoice(HanhuaCloudConfigPickButton, HanhuaCloudConfigEditButton, HanhuaCloudConfigBox, false);
        ReturnToWorkspaceText.Text = UiLanguage.Pick("返回工作区", "Back to workspace");
        AutomationProperties.SetName(CloseSettingsButton, ReturnToWorkspaceText.Text);
        ToolTipService.SetToolTip(CloseSettingsButton, ReturnToWorkspaceText.Text);
        InitializeProfileActions();
        SettingsHeaderStack.SizeChanged += (_, args) => ReturnToWorkspaceText.Visibility =
            args.NewSize.Width > 570 ? Visibility.Visible : Visibility.Collapsed;
        SettingsContentScrollViewer.SizeChanged += (_, args) => AppearanceSettingsSection.SetViewportHeight(args.NewSize.Height);
        AppearanceSettingsSection.SetFixedPreviewHost(AppearanceFixedPreviewHost);
        AppearanceSettingsSection.SetViewportHeight(SettingsContentScrollViewer.ActualHeight);
        AppearanceSettingsSection.MotionChanged += enabled => InterfaceMotionToggle.IsOn = enabled;
        _contentReady = true;
        SetReadingLayout(_readingLayout);
        if (PanelShell.IsLoaded) EnsureCompositionReady();
        else PanelShell.Loaded += (_, _) => EnsureCompositionReady();
        EnsurePhraseEditors();
        foreach (var section in new[] { GeneralSettingsSection, TextSettingsSection, TextSettingsAdvancedSection,
                                        VideoSettingsSection, HanhuaSettingsSection })
            WatchDraftInputs(section);
        if (_pendingTextStatus is not null) SetModelOperationStatus(false, _pendingTextStatus, _pendingModelBusy);
        if (_pendingVideoStatus is not null) SetModelOperationStatus(true, _pendingVideoStatus, _pendingModelBusy);
        _pendingTextStatus = _pendingVideoStatus = null;
    }

    public event EventHandler<SettingsSaveRequestedEventArgs>? SaveRequested;
    internal bool ShowingImageSettings => IsHitTestVisible && _displayedSection == SettingsSectionKind.Image;
    internal event Action<ImageSettingsAction>? ImageParametersRequested;
    private void EditImageDefaults_Click(object sender, RoutedEventArgs args) => ImageParametersRequested?.Invoke(ImageSettingsAction.Current);
    private void EditImageBlankDefaults_Click(object sender, RoutedEventArgs args)
    {
        HideDiscardConfirm();
        ImageParametersRequested?.Invoke(ImageSettingsAction.SaveDefaults);
    }

    // Like the API editor, image defaults have their own store. Keep an unfinished
    // edit across tabs, include it in discard, and never save it from another tab.
    internal bool ImageDefaultsDirty { get; private set; }
    internal bool HasImageDefaultsEditor => ImageDefaultsEditorHost.Content != null;
    internal void SetImageDefaultsEditor(FrameworkElement editor) => ImageDefaultsEditorHost.Content = editor;

    internal void ImageDefaultsChanged(bool changed, bool valid)
    {
        ImageDefaultsDirty = changed;
        EditImageBlankDefaults.IsEnabled = changed && valid;
        QueueSaveHint();
    }

    internal void SetImageSummary(string owner, string current, string defaults, string detail, bool editable, string? notice = null,
        string? selectedApi = null)
    {
        // The local image runner currently exposes one engine. Neither an arbitrary
        // executable path nor a text/video profile is a compatible image model.
        // WinUI tests IList.IndexOf with a ComboBoxItem while measuring.
        // An array returns -1 for that probe. The compiler-generated singleton
        // collection casts the foreign container to string and throws instead.
        ImageModelProfileBox.ItemsSource ??= ImageGenerationClient.SupportedModels.ToArray();
        ImageModelProfileBox.SelectedItem = MainPage.ImageModelName;
        var count = ImageGenerationClient.SupportedModels.Count;
        ImageSettingsModel.Header = UiLanguage.Pick($"已接入 {count} 个生图模型", count == 1 ? "1 supported image model" : $"{count} supported image models");
        AutomationProperties.SetName(ImageModelProfileBox, UiLanguage.Pick("生图模型", "Image model"));
        ImageSettingsOwner.Text = selectedApi == null ? owner : owner + "  " + selectedApi;
        ToolTipService.SetToolTip(ImageSettingsOwner, ImageSettingsOwner.Text);
        ImageDefaultsSummary.Text = current;
        ImageBlankSummary.Text = defaults.Length == 0 ? "" : UiLanguage.Pick("已保存  ", "Saved  ") + defaults;
        ImageSettingsModel.Description = detail.Length == 0 ? "" : UiLanguage.Pick("本机权重  ", "Local weights  ") + detail;
        EditImageDefaults.IsEnabled = editable;
        if (defaults.Length == 0) EditImageBlankDefaults.IsEnabled = false;
        ImageSettingsNotice.Text = notice ?? "";
        ImageSettingsNotice.Visibility = string.IsNullOrEmpty(notice) ? Visibility.Collapsed : Visibility.Visible;
    }

    public event EventHandler? CloseRequested;
    public event EventHandler? TextImportRequested;
    public event EventHandler? VideoImportRequested;
    public event EventHandler? ReleaseTextModelRequested;
    public event EventHandler? ReleaseVideoModelRequested;
    public event EventHandler? OpenLogsRequested;
    public event EventHandler<MemoryAndLogSettingsChangedEventArgs>? MemoryAndLogSettingsChanged;
    public event EventHandler<string>? HanhuaPathPickRequested;
    public event EventHandler? TextModelPathPickRequested;
    public event Action<ReadingLayoutPreferences>? ReadingLayoutChanged;
    /// <summary>Raised after the panel is fully closed (animation finished or instant hide).</summary>
    public event EventHandler? Closed;

    /// <summary>Updates independent reading controls without feeding a programmatic change back to the owner.</summary>
    public void SetReadingLayout(ReadingLayoutPreferences preferences)
    {
        if (!_contentReady) _readingLayout = preferences;
        else ApplyReadingLayout(preferences, raiseChanged: false);
    }

    public void SelectLayoutWorkspace(string key)
    {
        _layoutWorkspace = NormalizeLayoutWorkspace(key);
        if (!_contentReady) return;
        foreach (var item in LayoutWorkspaceBox.Items.OfType<ComboBoxItem>())
        {
            if (string.Equals(item.Tag as string, _layoutWorkspace, StringComparison.OrdinalIgnoreCase))
            {
                LayoutWorkspaceBox.SelectedItem = item;
                break;
            }
        }
    }

    public void Open(
        LocalChatSettings settings,
        ModelProfileCatalog textProfiles,
        VideoModelProfileCatalog videoProfiles,
        string projectRoot,
        string section = SettingsSectionKind.Text)
    {
        EnsureSettingsContent();
        _isClosing = false;
        _displayedSection = null;
        ImageDefaultsEditorHost.Content = null;
        ImageDefaultsDirty = false;
        EditImageBlankDefaults.IsEnabled = false;
        var saveImages = UiLanguage.Pick("保存新稿默认值", "Save new draft defaults");
        AutomationProperties.SetName(EditImageBlankDefaults, saveImages);
        ToolTipService.SetToolTip(EditImageBlankDefaults, saveImages);
        _videoScrollOffset = 0;
        _projectRoot = projectRoot;
        _openedTexts = _textProfiles = textProfiles;
        _openedVideos = _videoProfiles = videoProfiles;
        TextModelOperationStatus.Visibility = VideoModelOperationStatus.Visibility = Visibility.Collapsed;
        _textCards = ModelSettingsCards.EnsureText(settings, textProfiles);
        _videoCards = ModelSettingsCards.EnsureVideo(settings, videoProfiles);
        _textCardId = null;
        _videoCardId = null;
        _original = settings with
        {
            TextModelCards = ModelSettingsCards.NormalizeText(_textCards),
            VideoModelCards = ModelSettingsCards.NormalizeVideo(_videoCards),
        };
        _original = _original.ApplySelectedModelCards();
        HideDiscardConfirm();
        StartupSettingsExpander.IsExpanded = false;
        VideoProfileParametersExpander.IsExpanded = false;
        ProfileValidationInfo.IsOpen = false;
        TextModelDownloadHelpButton.Visibility = Visibility.Collapsed;
        Populate(settings);
        _openedDraft = BuildDraft();
        _openedVideoProfile = BuildEditedVideoProfile();
        _openedHanhuaFillProfile = BuildEditedHanhuaFillProfile();
        var kind = SettingsSectionKind.Normalize(section);
        SettingsSectionSelector.SelectedItem = kind switch
        {
            SettingsSectionKind.General => GeneralSettingsSectionItem,
            SettingsSectionKind.Video => VideoSettingsSectionItem,
            SettingsSectionKind.Hanhua => HanhuaSettingsSectionItem,
            SettingsSectionKind.Reading => ReadingSettingsSectionItem,
            SettingsSectionKind.Appearance => AppearanceSettingsSectionItem,
            SettingsSectionKind.Starter => StarterSettingsSectionItem,
            SettingsSectionKind.Image => ImageSettingsSectionItem,
            _ => TextSettingsSectionItem,
        };
        SyncCompactSettingsPagePicker();
        ApplySectionVisibility(kind);
        IsEnabled = true;
        IsHitTestVisible = true;
        Opacity = 1;
        PanelShell.Opacity = 1;
        EnsureCompositionReady();
        PlayOpenAnimation();
        ResetSettingsScroll();
    }

    public void Close()
    {
        if (_isClosing) return;
        _isClosing = true;
        ApplyClosedVisualState(raiseClosed: true);
    }

    private void EnsureCompositionReady()
    {
        if (_compositionReady) return;
        // Compositor opacity only. A XAML opacity storyboard on this full page restyles the form.
        var visual = ElementCompositionPreview.GetElementVisual(PanelShell);
        visual.Opacity = 0;
        _compositionReady = true;
    }

    private Visual PanelVisual => ElementCompositionPreview.GetElementVisual(PanelShell);

    private void ApplyClosedVisualState(bool raiseClosed)
    {
        HideChatApi();
        _isClosing = false;
        HideDiscardConfirm();
        IsEnabled = false;
        IsHitTestVisible = false;
        Opacity = 0;
        if (_compositionReady)
        {
            var visual = PanelVisual;
            visual.StopAnimation("Opacity");
            visual.Opacity = 0;
        }

        if (raiseClosed)
            Closed?.Invoke(this, EventArgs.Empty);
    }

    private void PlayOpenAnimation()
    {
        var visual = PanelVisual;
        visual.StopAnimation("Opacity");
        if (!new Windows.UI.ViewManagement.UISettings().AnimationsEnabled)
        {
            visual.Opacity = 1;
            return;
        }
        visual.Opacity = 0;

        var compositor = visual.Compositor;
        var fade = compositor.CreateScalarKeyFrameAnimation();
        fade.InsertKeyFrame(1f, 1f);
        fade.Duration = TimeSpan.FromMilliseconds(180);
        fade.StopBehavior = AnimationStopBehavior.SetToFinalValue;
        visual.StartAnimation("Opacity", fade);
    }

    private void ConfigureTemperatureBox()
    {
        // Code-side doubles + IncrementNumberRounder keep spin buttons on clean 0.1 steps.
        // Default NumberBox formatting shows float noise (0.799999999) and XAML "0.1" is unreliable.
        var rounder = new IncrementNumberRounder
        {
            Increment = TemperatureStep,
            RoundingAlgorithm = RoundingAlgorithm.RoundHalfUp,
        };
        TemperatureBox.NumberFormatter = new DecimalFormatter
        {
            IntegerDigits = 1,
            FractionDigits = 1,
            IsGrouped = false,
            NumberRounder = rounder,
        };
        TemperatureBox.SmallChange = TemperatureStep;
        TemperatureBox.LargeChange = TemperatureStep;
    }

    private void SettingPair_SizeChanged(object sender, SizeChangedEventArgs args)
    {
        // Keep real NumberBoxes / ComboBoxes in tab order. A narrow setting
        // column (including the inset profile editor) stacks the very same fields.
        if (sender is not Grid pair || pair.Children.Count != 2) return;
        bool sideBySide = args.NewSize.Width >= (UiLanguage.IsEnglish ? 960 : 820);
        var first = (SettingsCard)pair.Children[0];
        var second = (SettingsCard)pair.Children[1];
        first.BorderThickness = sideBySide ? new Thickness(0, 0, 1, 0) : new Thickness(0, 0, 0, 1);
        Grid.SetColumnSpan(first, sideBySide ? 1 : 2);
        Grid.SetColumnSpan(second, sideBySide ? 1 : 2);
        Grid.SetColumn(second, sideBySide ? 1 : 0);
        Grid.SetRow(second, sideBySide ? 0 : 1);
    }

    private void SectionWidthChanged(object sender, SizeChangedEventArgs e)
        => UpdateSettingsWidth(e.NewSize.Width);

    private void UpdateSettingsWidth(double availableWidth)
    {
        if (!_contentReady || availableWidth <= 0) return;
        // Size from the settings column, not the window. Leave room for the card's
        // padding, a browse button and the extra inset inside the video expander.
        var fieldWidth = Math.Clamp(availableWidth - 72, 0, 360);
        ModelAliasBox.Width = ChatAttachExtraExtensionsBox.Width = fieldWidth;
        TextProfileDisplayNameBox.Width = VideoProfileDisplayNameBox.Width = Math.Clamp(availableWidth - 360, 160, 260);
        VideoProfileNegativePromptBox.Width = fieldWidth;
        TextModelProfileBox.MaxWidth = Math.Clamp(availableWidth - 60, 220, 540);
        var pathWidth = Math.Clamp(availableWidth - 84, 0, 360);
        ModelPathBox.Width =
        HanhuaPackRootBox.Width = HanhuaPythonExeBox.Width = HanhuaMitRootBox.Width =
            HanhuaFillModelPathBox.Width = HanhuaCloudConfigBox.Width = pathWidth;

        var scale = Math.Max(1, _readingLayout.UiFontSize / 14d);
        _profileCardsFit = availableWidth >= 640 * scale;
        UpdateProfileChoices(false);
        UpdateProfileChoices(true);
        VideoModelProfileBox.MaxWidth = TextModelProfileBox.MaxWidth;
        SaveScopeHint.Visibility = availableWidth >= (UiLanguage.IsEnglish ? 840 : 670) * scale
            ? Visibility.Visible : Visibility.Collapsed;
        // Both strips use one density for all four model labels.
        var compact = availableWidth < 622 * scale;
        foreach (var tab in SettingsSectionSelector.Items)
        {
            // In the narrowest strip, keep eight two-character labels and full-height targets.
            if (compact && !UiLanguage.IsEnglish) tab.Padding = new Thickness(9, 10, 9, 7);
            else tab.ClearValue(Control.PaddingProperty);
        }
        TextSettingsSectionItem.Text = UiLanguage.Pick(compact ? "文本" : "文本模型", "Text models");
        VideoSettingsSectionItem.Text = UiLanguage.Pick(compact ? "视频" : "视频模型", "Video models");
        HanhuaSettingsSectionItem.Text = UiLanguage.Pick(compact ? "汉化" : "汉化模型", "Translation models");
        ImageSettingsSectionItem.Text = UiLanguage.Pick(compact ? "生图" : "生图模型", "Image models");
        ReadingSettingsSectionItem.Text = UiLanguage.Pick(compact ? "阅读" : "阅读与布局", "Reading & layout");
        StarterSettingsSectionItem.Text = UiLanguage.Pick(compact ? "快捷" : "快捷模块", "Shortcuts");
        UpdateCompactSettingsPagePicker(availableWidth, scale);
    }

    private void SettingsSectionSelector_SelectionChanged(SelectorBar sender, SelectorBarSelectionChangedEventArgs args)
    {
        if (!_contentReady || _reorderingSettingsSections) return;
        SyncCompactSettingsPagePicker();
        ApplySectionVisibility(CurrentSection);
    }

    private void CompactSettingsPagePicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_reorderingSettingsSections || _syncingCompactSettingsPagePicker
            || CompactSettingsPagePicker.SelectedItem is not ComboBoxItem { Tag: string selectorName })
            return;

        var item = SelectorItemForName(selectorName);
        if (item is null || SettingsSectionSelector.SelectedItem == item) return;
        SettingsSectionSelector.SelectedItem = item;
    }

    private void UpdateCompactSettingsPagePicker(double availableWidth, double scale)
    {
        // Use the same accessible picker when large Chinese labels no longer fit.
        // All eight full English labels measure 844 DIP at the default size.
        // Keep the row usable in the common 960 DIP window (871 DIP of strip).
        var usePicker = availableWidth < (UiLanguage.IsEnglish ? 860 : 390) * scale;
        SettingsSectionSelector.Visibility = usePicker ? Visibility.Collapsed : Visibility.Visible;
        CompactSettingsPagePicker.Visibility = usePicker ? Visibility.Visible : Visibility.Collapsed;
        SyncCompactSettingsPagePicker();
    }

    private void SyncCompactSettingsPagePicker()
    {
        var name = SettingsSectionSelector.SelectedItem is FrameworkElement element ? element.Name : null;
        if (string.IsNullOrWhiteSpace(name)) return;
        _syncingCompactSettingsPagePicker = true;
        try
        {
            CompactSettingsPagePicker.SelectedItem = CompactSettingsPagePicker.Items
                .OfType<ComboBoxItem>()
                .FirstOrDefault(item => string.Equals(item.Tag as string, name, StringComparison.Ordinal));
        }
        finally
        {
            _syncingCompactSettingsPagePicker = false;
        }
    }

    private SelectorBarItem? SelectorItemForName(string name) => name switch
    {
        nameof(GeneralSettingsSectionItem) => GeneralSettingsSectionItem,
        nameof(TextSettingsSectionItem) => TextSettingsSectionItem,
        nameof(VideoSettingsSectionItem) => VideoSettingsSectionItem,
        nameof(HanhuaSettingsSectionItem) => HanhuaSettingsSectionItem,
        nameof(ReadingSettingsSectionItem) => ReadingSettingsSectionItem,
        nameof(AppearanceSettingsSectionItem) => AppearanceSettingsSectionItem,
        nameof(StarterSettingsSectionItem) => StarterSettingsSectionItem,
        nameof(ImageSettingsSectionItem) => ImageSettingsSectionItem,
        _ => null,
    };

    private string CurrentSection
        => SettingsSectionSelector.SelectedItem == GeneralSettingsSectionItem ? SettingsSectionKind.General
            : SettingsSectionSelector.SelectedItem == ImageSettingsSectionItem ? SettingsSectionKind.Image
            : SettingsSectionSelector.SelectedItem == StarterSettingsSectionItem ? SettingsSectionKind.Starter
            : SettingsSectionSelector.SelectedItem == AppearanceSettingsSectionItem ? SettingsSectionKind.Appearance
            : SettingsSectionSelector.SelectedItem == ReadingSettingsSectionItem ? SettingsSectionKind.Reading
            : SettingsSectionSelector.SelectedItem == HanhuaSettingsSectionItem ? SettingsSectionKind.Hanhua
            : SettingsSectionSelector.SelectedItem == VideoSettingsSectionItem ? SettingsSectionKind.Video
            : SettingsSectionKind.Text;

    private string? _displayedSection;
    private double _videoScrollOffset;
    private int _scrollRevision;

    private void ApplySectionVisibility(string section)
    {
        if (GeneralSettingsSection is null || TextSettingsSection is null || TextSettingsAdvancedSection is null || VideoSettingsSection is null || HanhuaSettingsSection is null || ReadingSettingsSection is null || AppearanceSettingsSection is null || StarterSettingsSection is null || ImageSettingsSection is null)
            return;
        var kind = SettingsSectionKind.Normalize(section);
        if (_displayedSection == SettingsSectionKind.Text && kind != _displayedSection && EditingChatApi)
            InvalidateApiCheck(clearDirectory: true);
        if (_displayedSection == SettingsSectionKind.Video && kind != _displayedSection)
            _videoScrollOffset = SettingsContentScrollViewer.VerticalOffset;
        _displayedSection = kind;
        GeneralSettingsSection.Visibility = kind == SettingsSectionKind.General ? Visibility.Visible : Visibility.Collapsed;
        TextSettingsSection.Visibility = kind == SettingsSectionKind.Text ? Visibility.Visible : Visibility.Collapsed;
        TextSettingsAdvancedSection.Visibility = kind == SettingsSectionKind.Text ? Visibility.Visible : Visibility.Collapsed;
        VideoSettingsSection.Visibility = kind == SettingsSectionKind.Video ? Visibility.Visible : Visibility.Collapsed;
        HanhuaSettingsSection.Visibility = kind == SettingsSectionKind.Hanhua ? Visibility.Visible : Visibility.Collapsed;
        ReadingSettingsSection.Visibility = kind == SettingsSectionKind.Reading ? Visibility.Visible : Visibility.Collapsed;
        AppearanceSettingsSection.Visibility = kind == SettingsSectionKind.Appearance ? Visibility.Visible : Visibility.Collapsed;
        AppearanceSettingsSection.SetPresentationActive(kind == SettingsSectionKind.Appearance);
        StarterSettingsSection.Visibility = kind == SettingsSectionKind.Starter ? Visibility.Visible : Visibility.Collapsed;
        if (kind == SettingsSectionKind.Appearance) AppearanceSettingsSection.Refresh();
        if (kind == SettingsSectionKind.Starter) StarterSettingsSection.Refresh();
        ImageSettingsSection.Visibility = kind == SettingsSectionKind.Image ? Visibility.Visible : Visibility.Collapsed;
        EditImageBlankDefaults.Visibility = ImageSettingsSection.Visibility;
        if (kind == SettingsSectionKind.Image) ImageParametersRequested?.Invoke(ImageSettingsAction.Overview);
        var saveVisibility = kind is SettingsSectionKind.General or SettingsSectionKind.Text or SettingsSectionKind.Video or SettingsSectionKind.Hanhua
            ? Visibility.Visible : Visibility.Collapsed;
        if (FooterActionsBar is not null) FooterActionsBar.Visibility = saveVisibility;
        if (HeaderSaveSettingsButton is not null) HeaderSaveSettingsButton.Visibility = saveVisibility;
        if (ResetSettingsButton is not null)
        {
            var general = kind == SettingsSectionKind.General;
            ResetSettingsButton.Content = UiLanguage.Pick(general ? "恢复启动默认值" : "恢复默认值",
                general ? "Restore startup defaults" : "Restore defaults");
            AutomationProperties.SetName(ResetSettingsButton, UiLanguage.Pick(general ? "恢复启动默认值" : "恢复默认值",
                general ? "Restore startup defaults" : "Restore defaults"));
        }
        // Switching tabs must not reopen an intentionally folded editor.
        QueueSaveHint();
        ResetSettingsScroll(kind == SettingsSectionKind.Video ? _videoScrollOffset : 0);
    }

    private void ResetSettingsScroll(double offset = 0)
    {
        var revision = ++_scrollRevision;
        SettingsContentScrollViewer.UpdateLayout();
        SettingsContentScrollViewer.ChangeView(null, offset, null, true);
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () =>
        {
            if (revision != _scrollRevision) return;
            SettingsContentScrollViewer.UpdateLayout();
            SettingsContentScrollViewer.ChangeView(null, offset, null, true);
        });
    }

    private void ConfigurePenaltyBoxes()
    {
        ConfigureDecimalBox(FrequencyPenaltyBox, PenaltyStep, fractionDigits: 2);
        ConfigureDecimalBox(PresencePenaltyBox, PenaltyStep, fractionDigits: 2);
        ConfigureDecimalBox(RepeatPenaltyBox, RepeatPenaltyStep, fractionDigits: 2);
        ConfigureDecimalBox(DryMultiplierBox, PenaltyStep, fractionDigits: 2);
    }

    private void ConfigureIntegerBoxes()
    {
        foreach (var box in new[]
        {
            MaxOutputTokensBox, RequestTimeoutBox, RepeatLastNBox, ContextSizeBox,
            MaxHistoryRoundsBox, MemosTopKBox, GpuLayersBox, ParallelSlotsBox,
            StartupTimeoutBox, PortBox, ChatAttachMaxFilesBox, ChatAttachMaxKbBox, ChatAttachMaxCharsBox,
            VideoProfileFpsBox, VideoProfileAlignmentMultipleBox, VideoProfileAlignmentOffsetBox,
            VideoProfileDimensionStepBox, VideoProfileMinimumDimensionBox, VideoProfileMaximumDimensionBox,
            VideoProfileMaximumPixelsBox, VideoProfileMinimumDurationBox, VideoProfileMaximumDurationBox,
            VideoProfileMinimumStepsBox, VideoProfileMaximumStepsBox,
            VideoProfileMaxReferenceImagesBox, VideoProfileMaxReferenceVideosBox, VideoProfileMaxReferenceAudiosBox,
            VideoWidthBox, VideoHeightBox, VideoDurationBox, VideoStepsBox, VideoSeedBox,
            ReadingBodyFontSizeBox, ReadingInputFontSizeBox, ReadingUiFontSizeBox, ReadingLineSpacingBox,
        })
        {
            box.NumberFormatter = new DecimalFormatter
            {
                IntegerDigits = 1,
                FractionDigits = 0,
                IsGrouped = false,
            };
        }
    }

    private void ReadingFontSize_ValueChanged(NumberBox sender, NumberBoxValueChangedEventArgs args)
    {
        // NumberBox raises ValueChanged before it updates its edit text when a spin button is used.
        if (_populatingReadingLayout || !double.IsFinite(args.NewValue)) return;
        int size = (int)Math.Round(args.NewValue, MidpointRounding.AwayFromZero);
        var next = sender == ReadingBodyFontSizeBox ? _readingLayout with { BodyFontSize = size }
            : sender == ReadingInputFontSizeBox ? _readingLayout with { InputFontSize = size }
            : _readingLayout with { UiFontSize = size };
        ApplyReadingLayout(next, raiseChanged: true);
    }

    private void ReadingLineSpacingBox_ValueChanged(NumberBox sender, NumberBoxValueChangedEventArgs args)
    {
        if (_populatingReadingLayout || !double.IsFinite(args.NewValue)) return;
        ApplyReadingLayout(_readingLayout with { LineSpacingPercent = (int)Math.Round(args.NewValue) }, raiseChanged: true);
    }

    private void ReadingLayoutToggle_Toggled(object sender, RoutedEventArgs e)
    {
        if (_populatingReadingLayout) return;
        ApplyReadingLayout(_readingLayout with
        {
            CompactDensity = CompactDensityToggle.IsOn,
            WrapCode = WrapCodeToggle.IsOn,
            WideSettings = WideSettingsToggle.IsOn,
            PinHistory = PinHistoryToggle.IsOn,
            InterfaceMotion = InterfaceMotionToggle.IsOn,
        }, raiseChanged: true);
    }

    private void NavigationDockBox_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_populatingReadingLayout
            || NavigationDockBox.SelectedItem is not RadioButton { Tag: string dock }) return;
        ApplyReadingLayout(_readingLayout with
        {
            NavigationDock = ReadingLayoutPreferences.NormalizeNavigationDock(dock)
        }, raiseChanged: true);
    }

    private void MemoryAndLogToggle_Toggled(object sender, RoutedEventArgs e)
    {
        if (!_contentReady || _populatingProfiles) return;
        MemoryAndLogFeedback.Text = "";
        var updated = _original with { UseMemos = UseMemosToggle.IsOn, SaveChatLogs = SaveLogsToggle.IsOn };
        _original = updated;
        _openedDraft = _openedDraft with { UseMemos = updated.UseMemos, SaveChatLogs = updated.SaveChatLogs };
        MemoryAndLogSettingsChanged?.Invoke(this, new MemoryAndLogSettingsChangedEventArgs(
            updated.UseMemos, updated.SaveChatLogs));
    }

    public void RestoreMemoryAndLogSettings(bool useMemos, bool saveChatLogs, string feedback)
    {
        _populatingProfiles = true;
        try
        {
            UseMemosToggle.IsOn = useMemos;
            SaveLogsToggle.IsOn = saveChatLogs;
            _original = _original with { UseMemos = useMemos, SaveChatLogs = saveChatLogs };
            _openedDraft = _openedDraft with { UseMemos = useMemos, SaveChatLogs = saveChatLogs };
        }
        finally
        {
            _populatingProfiles = false;
        }

        MemoryAndLogFeedback.Text = feedback;
    }

    public void ShowMemoryAndLogFeedback(string feedback) => MemoryAndLogFeedback.Text = feedback;

    private void ThinkingModeToggle_Toggled(object sender, RoutedEventArgs e)
    {
        if (_syncingThinkingMode || _populatingProfiles) return;
        if (ReferenceEquals(sender, AutoReasoningToggle) && AutoReasoningToggle.IsOn)
            SetThinkingModeControls(false, true);
        else if (ReferenceEquals(sender, ReasoningToggle) && ReasoningToggle.IsOn)
            SetThinkingModeControls(true, false);
    }

    private void SetThinkingModeControls(bool fixedReasoning, bool automaticReasoning)
    {
        _syncingThinkingMode = true;
        try
        {
            ReasoningToggle.IsOn = fixedReasoning;
            AutoReasoningToggle.IsOn = automaticReasoning;
        }
        finally
        {
            _syncingThinkingMode = false;
        }
    }

    private void ChatReadingWidthBox_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_populatingReadingLayout || ChatReadingWidthBox.SelectedItem is not ComboBoxItem { Tag: string value }
            || !int.TryParse(value, out var width)) return;
        ApplyReadingLayout(_readingLayout with { ChatReadingWidth = width }, raiseChanged: true);
    }

    private void LayoutWorkspaceBox_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (LayoutWorkspaceBox.SelectedItem is ComboBoxItem { Tag: string key }) _layoutWorkspace = NormalizeLayoutWorkspace(key);
    }

    private void ResetWorkspaceLayoutButton_Click(object sender, RoutedEventArgs e)
    {
        var next = _readingLayout.ResetWorkspace(_layoutWorkspace);
        ApplyReadingLayout(next, raiseChanged: true);
    }

    private void RestoreAutomaticInputHeightButton_Click(object sender, RoutedEventArgs e)
        => ApplyReadingLayout(_readingLayout with { ManualInputRatio = null }, raiseChanged: true);

    private void WorkspacePreference_Changed(object sender, RoutedEventArgs e)
    {
        if (_populatingReadingLayout) return;
        ApplyReadingLayout(_readingLayout with { Workspaces = _readingLayout.Workspaces with {
            ChatVisible = ShowChatWorkspace.IsChecked == true,
            VideoVisible = ShowVideoWorkspace.IsChecked == true,
            HanhuaVisible = ShowHanhuaWorkspace.IsChecked == true,
            ImageVisible = ShowImageWorkspace.IsChecked == true
        } }, raiseChanged: true);
    }

    private void WorkspaceSendKey_Toggled(object sender, RoutedEventArgs e)
    {
        if (_populatingReadingLayout) return;
        ApplyReadingLayout(_readingLayout with { Workspaces = _readingLayout.Workspaces with {
            ChatCtrlEnter = ChatCtrlEnterSetting.IsOn,
            VideoCtrlEnter = VideoCtrlEnterSetting.IsOn,
            ImageCtrlEnter = ImageCtrlEnterSetting.IsOn
        } }, raiseChanged: true);
    }

    private void WorkspaceRecentCount_Changed(NumberBox sender, NumberBoxValueChangedEventArgs args)
    {
        if (_populatingReadingLayout || !double.IsFinite(args.NewValue)) return;
        ApplyReadingLayout(_readingLayout with { Workspaces = _readingLayout.Workspaces with {
            RecentCount = (int)Math.Round(args.NewValue)
        } }, raiseChanged: true);
    }

    private void ResetReadingLayoutButton_Click(object sender, RoutedEventArgs e)
        => ApplyReadingLayout(ReadingLayoutPreferences.SafeDefaults with { Workspaces = _readingLayout.Workspaces, SettingsSectionOrder = _readingLayout.SettingsSectionOrder }, raiseChanged: true);

    private void ApplyReadingLayout(ReadingLayoutPreferences preferences, bool raiseChanged)
    {
        var normalized = ReadingLayoutPreferences.WithDefaults(preferences);
        _readingLayout = normalized;
        ApplySettingsSectionOrder(normalized.SettingsSectionOrder);
        _populatingReadingLayout = true;
        try
        {
            ReadingBodyFontSizeBox.Value = normalized.BodyFontSize;
            ReadingInputFontSizeBox.Value = normalized.InputFontSize;
            ReadingUiFontSizeBox.Value = normalized.UiFontSize;
            ReadingLineSpacingBox.Value = normalized.LineSpacingPercent;
            var workspaces = normalized.Workspaces;
            ShowChatWorkspace.IsChecked = workspaces.ChatVisible;
            ShowVideoWorkspace.IsChecked = workspaces.VideoVisible;
            ShowHanhuaWorkspace.IsChecked = workspaces.HanhuaVisible;
            ShowImageWorkspace.IsChecked = workspaces.ImageVisible;
            WorkspaceRecentCount.Value = workspaces.RecentCount;
            ChatCtrlEnterSetting.IsOn = workspaces.ChatCtrlEnter;
            VideoCtrlEnterSetting.IsOn = workspaces.VideoCtrlEnter;
            ImageCtrlEnterSetting.IsOn = workspaces.ImageCtrlEnter;
            CloseSettingsButton.IsEnabled = workspaces.Resolve(null) is not null;
            CompactDensityToggle.IsOn = normalized.CompactDensity;
            WrapCodeToggle.IsOn = normalized.WrapCode;
            WideSettingsToggle.IsOn = normalized.WideSettings;
            PinHistoryToggle.IsOn = normalized.PinHistory;
            InterfaceMotionToggle.IsOn = normalized.InterfaceMotion;
            AppearanceSettingsSection?.SetInterfaceMotion(normalized.InterfaceMotion);
            SelectDock(normalized.NavigationDock);
            SelectTagged(ChatReadingWidthBox, normalized.ChatReadingWidth.ToString());
            SelectLayoutWorkspace(_layoutWorkspace);
            ApplySettingsColumnWidth(normalized.WideSettings);
            SettingsCardStack.Spacing = normalized.CompactDensity ? 8 : 16;
            SettingsPageColumn.RowSpacing = normalized.CompactDensity ? 10 : 14;
            // The 32-DIP caption safety row is structural in XAML. Compact density
            // only affects content rhythm below it, never title-bar clearance.
            // The header and cards each own 20 DIP of the existing inset.
            // This lets the native scroll bar expand outside the card edges.
            SettingsPageColumn.Padding = normalized.CompactDensity ? new Thickness(4, 6, 4, 12) : new Thickness(16, 8, 16, 16);
            // ReadingTypography already scales bound roles. Never use the effective
            // size of a realized template as the baseline of the next page.
            UpdateSettingsWidth(SettingsHeaderStack.ActualWidth);
            ReadingLayoutStatusText.Text = normalized.ManualInputRatio is null
                ? UiLanguage.Pick("卡片高度自动调整", "Composer height adjusts automatically")
                : UiLanguage.Pick($"各页共用手动高度 {normalized.ManualInputRatio.Value:P0}",
                    $"Shared manual composer height {normalized.ManualInputRatio.Value:P0}");
            UpdateReadingLayoutPreview(normalized);
        }
        finally
        {
            _populatingReadingLayout = false;
        }
        if (raiseChanged) ReadingLayoutChanged?.Invoke(normalized);
    }

    private void ReadingDisplayEditor_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        // The drawer has its own width preference and is materialized on demand.
        // The actual content width determines when both columns fit.
        if (sender is not Grid host || host.ColumnDefinitions.Count != 2 || ReadingLayoutPreview is null) return;
        bool split = e.NewSize.Width >= 800;
        if (Grid.GetColumn(ReadingLayoutPreview) == (split ? 1 : 0)) return;
        host.ColumnSpacing = split ? 16 : 0;
        host.ColumnDefinitions[0].Width = new GridLength(split ? 3 : 1, GridUnitType.Star);
        host.ColumnDefinitions[1].Width = split ? new GridLength(2, GridUnitType.Star) : new GridLength(0);
        Grid.SetColumn(ReadingLayoutPreview, split ? 1 : 0);
        Grid.SetRow(ReadingLayoutPreview, split ? 0 : 1);
    }

    private void UpdateReadingLayoutPreview(ReadingLayoutPreferences preferences)
    {
        if (ReadingPreviewTitle is null || ReadingPreviewBody is null || ReadingPreviewQuestion is null || ReadingPreviewInput is null) return;
        var width = preferences.ChatReadingWidth > 0 ? $"{preferences.ChatReadingWidth} px" : UiLanguage.Pick("自适应", "Auto");
        ReadingPreviewTitle.Text = UiLanguage.Pick($"预览    与聊天同步 / {width}", $"Preview    Chat sync / {width}");
        ReadingPreviewTitle.FontSize = preferences.UiFontSize;
        ReadingPreviewQuestion.Text = UiLanguage.Pick("去江边的时候，带哪本书好？", "Which book should I take to the river?");
        ReadingPreviewBody.Text = UiLanguage.Pick("如果想读得轻松一些，选一本短篇集会很合适。江边的风和光会让段落慢下来，你可以随时停在喜欢的句子旁。", "A short-story collection is a gentle choice. The river light gives each paragraph room to breathe, and you can pause wherever a line stays with you.");
        ReadingPreviewInput.Text = UiLanguage.Pick("想想一本适合散步时读的书…", "Ask about a book for a walk…");
        ReadingPreviewQuestion.FontSize = preferences.BodyFontSize;
        ReadingPreviewBody.FontSize = preferences.BodyFontSize;
        ReadingPreviewBody.LineHeight = preferences.BodyFontSize * 24.0 / 14 * preferences.LineSpacingPercent / 100d;
        ReadingPreviewInput.FontSize = preferences.InputFontSize;
        ReadingLayoutPreview.Padding = preferences.CompactDensity ? new Thickness(9) : new Thickness(12);
        ReadingPreviewStack.Spacing = preferences.CompactDensity ? 6 : 10;
        ReadingPreviewStack.MaxWidth = preferences.ChatReadingWidth == 720 ? 360 : double.PositiveInfinity;
        ReadingPreviewQuestionSurface.Padding = preferences.CompactDensity ? new Thickness(8, 5, 8, 5) : new Thickness(10, 6, 10, 6);
        ReadingPreviewInputSurface.Padding = preferences.CompactDensity ? new Thickness(8, 5, 8, 5) : new Thickness(10, 7, 10, 7);
    }

    private static string NormalizeLayoutWorkspace(string? key)
        => key?.Trim().ToLowerInvariant() is "video" or "hanhua" or "image" or "settings" ? key.Trim().ToLowerInvariant() : "chat";

    private static void SelectTagged(ComboBox box, string tag)
    {
        foreach (var item in box.Items.OfType<ComboBoxItem>())
        {
            if (string.Equals(item.Tag as string, tag, StringComparison.OrdinalIgnoreCase))
            {
                box.SelectedItem = item;
                return;
            }
        }
    }

    private void SelectDock(string dock)
    {
        var normalized = ReadingLayoutPreferences.NormalizeNavigationDock(dock);
        NavigationDockBox.SelectedItem = NavigationDockBox.Items.OfType<RadioButton>()
            .FirstOrDefault(item => string.Equals(item.Tag as string, normalized, StringComparison.OrdinalIgnoreCase));
    }

    private void ApplyNavigationPreferenceLanguage()
    {
        NavigationDockCard.Header = UiLanguage.Pick("导航固定位置", "Navigation position");
        NavigationDockCard.Description = UiLanguage.Pick(
            "各工作区共用。窄窗口会自动收起侧栏文字。",
            "Shared by all workspaces. Left and right show recent work in wide windows and collapse to an icon rail when narrow.");
        void Preview(RadioButton choice, string title, HorizontalAlignment x, VerticalAlignment y)
        {
            if (choice.Content is not StackPanel tile)
            {
                tile = new StackPanel { Spacing = 5, Padding = new Thickness(0, 5, 0, 5) };
                tile.Children.Add(new Border
                {
                    Width = 66, Height = 40, CornerRadius = new CornerRadius(6), Padding = new Thickness(3),
                    BorderBrush = (Brush)Application.Current.Resources["StrongBorderBrush"], BorderThickness = new Thickness(1),
                    Background = (Brush)Application.Current.Resources["SurfaceBrush"],
                    Child = new Border
                    {
                        Background = (Brush)Application.Current.Resources["RailBrush"],
                        HorizontalAlignment = x, VerticalAlignment = y, CornerRadius = new CornerRadius(3),
                        Width = x == HorizontalAlignment.Stretch ? double.NaN : 11,
                        Height = y == VerticalAlignment.Stretch ? double.NaN : 8
                    }
                });
                tile.Children.Add(new TextBlock { TextAlignment = TextAlignment.Center });
                choice.Content = tile;
            }
            ((TextBlock)tile.Children[1]).Text = title;
            AutomationProperties.SetName(choice, title);
        }
        Preview(NavigationDockTop, UiLanguage.Pick("顶部", "Top"), HorizontalAlignment.Stretch, VerticalAlignment.Top);
        Preview(NavigationDockBottom, UiLanguage.Pick("底部", "Bottom"), HorizontalAlignment.Stretch, VerticalAlignment.Bottom);
        Preview(NavigationDockLeft, UiLanguage.Pick("左侧", "Left"), HorizontalAlignment.Left, VerticalAlignment.Stretch);
        Preview(NavigationDockRight, UiLanguage.Pick("右侧", "Right"), HorizontalAlignment.Right, VerticalAlignment.Stretch);
        AutomationProperties.SetName(NavigationDockBox, UiLanguage.Pick("导航固定位置", "Navigation position"));

        PinHistoryCard.Header = UiLanguage.Pick("固定历史记录", "Pin recent history");
        PinHistoryCard.Description = UiLanguage.Pick(
            "导航在顶部或底部时，在宽窗口左侧显示最近记录。",
            "Keep the current workspace's recent items beside horizontal navigation.");
        PinHistoryToggle.OnContent = UiLanguage.Pick("固定", "Pinned");
        PinHistoryToggle.OffContent = UiLanguage.Pick("按需展开", "On demand");
        AutomationProperties.SetName(PinHistoryToggle, UiLanguage.Pick("固定历史记录", "Pin recent history"));

        InterfaceMotionCard.Header = UiLanguage.Pick("界面动效", "Interface motion");
        InterfaceMotionCard.Description = UiLanguage.Pick(
            "切换工作区与任务状态时显示轻微反馈。系统关闭动画时自动静止。",
            "Show subtle feedback for workspace and task changes. It stays still when Windows reduces motion.");
        InterfaceMotionToggle.OnContent = UiLanguage.Pick("开启", "On");
        InterfaceMotionToggle.OffContent = UiLanguage.Pick("关闭", "Off");
        AutomationProperties.SetName(InterfaceMotionToggle, UiLanguage.Pick("界面动效", "Interface motion"));
    }

    private void ApplySettingsColumnWidth(bool wide)
    {
        var maximumWidth = wide ? double.PositiveInfinity : 1440d;
        SettingsPageColumn.MaxWidth = maximumWidth;
    }

    private static void ConfigureDecimalBox(NumberBox box, double step, int fractionDigits)
    {
        box.NumberFormatter = NumberBoxEditDisplay.DecimalFormat(step, fractionDigits);
        box.SmallChange = step;
        box.LargeChange = step;
    }

    private void Populate(LocalChatSettings settings)
    {
        _populatingProfiles = true;
        TextModelProfileBox.ItemsSource = _textProfiles?.Profiles;
        VideoModelProfileBox.ItemsSource = _videoProfiles?.Profiles;
        if (_textProfiles is not null) TextModelProfileBox.SelectedItem = _textProfiles.Resolve(settings.SelectedTextProfileId);
        if (_videoProfiles is not null) VideoModelProfileBox.SelectedItem = _videoProfiles.Resolve(settings.SelectedVideoProfileId);
        MaxOutputTokensBox.Value = settings.MaxOutputTokens;
        TemperatureBox.Value = SettingsNumberInput.Temperature(settings.Temperature);
        FrequencyPenaltyBox.Value = SettingsNumberInput.OpenAiPenalty(settings.FrequencyPenalty);
        PresencePenaltyBox.Value = SettingsNumberInput.OpenAiPenalty(settings.PresencePenalty);
        RepeatPenaltyBox.Value = SettingsNumberInput.RepeatPenalty(settings.RepeatPenalty);
        DryMultiplierBox.Value = SettingsNumberInput.DryMultiplier(settings.DryMultiplier);
        RepeatLastNBox.Value = settings.RepeatLastN;
        StreamResponsesToggle.IsOn = settings.StreamResponses;
        ModelExclusivityToggle.IsOn = settings.EnforceTextVideoModelExclusivity;
        SelectStartupModel(settings.StartupModel);
        SelectStartupPage(settings.StartupPage);
        AutoTightenOutputToggle.IsOn = settings.AutoTightenOutputTokens;
        SegmentedLongFormToggle.IsOn = settings.SegmentedLongForm;
        ClientRepetitionGuardToggle.IsOn = settings.ClientRepetitionGuard;
        RequestTimeoutBox.Value = settings.RequestTimeoutSeconds;
        ContextSizeBox.Value = settings.ContextSize;
        MaxHistoryRoundsBox.Value = settings.MaxHistoryRounds;
        MemosTopKBox.Value = settings.MemosTopK;
        GpuLayersBox.Value = settings.GpuLayers;
        ParallelSlotsBox.Value = settings.ParallelSlots;
        StartupTimeoutBox.Value = settings.StartupTimeoutSeconds;
        ReasoningToggle.IsOn = settings.ReasoningEnabled;
        JinjaToggle.IsOn = settings.UseJinja;
        ModelAliasBox.Text = settings.ModelAlias;
        ModelPathBox.Text = settings.ModelPath;
        PortBox.Value = settings.Port;
        var video = settings.VideoGeneration ?? VideoGenerationSettings.SafeDefaults;
        VideoWidthBox.Value = video.Width;
        VideoHeightBox.Value = video.Height;
        VideoDurationBox.Value = video.DurationSeconds;
        VideoStepsBox.Value = video.Steps;
        VideoSeedBox.Value = video.Seed;
        VideoRandomSeedToggle.IsOn = video.RandomSeed;
        SelectTaggedItem(VideoOutputFormatBox, video.OutputFormat);
        SelectTaggedItem(VideoCodecBox, video.VideoCodec);
        AutoStartOnDemandToggle.IsOn = settings.AutoStartOnDemand;
        HanhuaPackRootBox.Text = LocalChatSettings.CoalesceHanhuaPath(settings.HanhuaPackRoot);
        HanhuaPythonExeBox.Text = LocalChatSettings.CoalesceHanhuaPath(settings.HanhuaPythonExe);
        HanhuaMitRootBox.Text = LocalChatSettings.CoalesceHanhuaPath(settings.HanhuaMitRoot);
        SelectTaggedItem(HanhuaEditorSourceBox, settings.HanhuaUseBundledEditors ? "bundled" : "directory");
        SelectTaggedItem(HanhuaDefaultKindBox, settings.HanhuaDefaultKind);
        SelectTaggedItem(HanhuaDefaultEngineBox, HanhuaEngineCodec.ToJson(HanhuaEngineCodec.Parse(settings.HanhuaEngine)));
        PopulateHanhuaFillProfile(settings.HanhuaFillProfileId);
        if (HanhuaCloudConfigBox is not null)
            HanhuaCloudConfigBox.Text = LocalChatSettings.CoalesceHanhuaPath(settings.HanhuaCloudConfig);
        SelectSessionSortMode(settings.SessionSortMode);
        var attachments = settings.ChatAttachments ?? ChatAttachmentPolicy.SafeDefaults;
        ChatAttachTextToggle.IsOn = attachments.AllowText;
        ChatAttachImageToggle.IsOn = attachments.AllowImage;
        ChatAttachAudioToggle.IsOn = attachments.AllowAudio;
        ChatAttachVideoToggle.IsOn = attachments.AllowVideo;
        ChatAttachMaxFilesBox.Value = attachments.MaxFiles;
        ChatAttachMaxKbBox.Value = Math.Max(4, attachments.MaxBytesPerFile / 1024);
        ChatAttachMaxCharsBox.Value = attachments.MaxCharsPerFile;
        ChatAttachExtraExtensionsBox.Text = attachments.ExtraExtensions ?? "";
        WritePhraseEditors(settings.VideoPromptPhrases);
        UseMemosToggle.IsOn = settings.UseMemos;
        SaveLogsToggle.IsOn = settings.SaveChatLogs;
        ValidationInfo.IsOpen = false;
        HideDiscardConfirm();
        _textCardId = SelectedTextProfile?.Id;
        TextProfileDisplayNameBox.Text = SelectedTextProfile?.DisplayName ?? "";
        _videoCardId = SelectedVideoProfile?.Id;
        if (_textCardId is not null && _textCards.TryGetValue(_textCardId, out var textCard))
            ApplyTextCard(textCard);
        UpdateTextProfileDetails();
        UpdateVideoProfileDetails();
        if (_videoCardId is not null && _videoCards.TryGetValue(_videoCardId, out var videoCard))
            ApplyVideoCard(videoCard);
        _populatingProfiles = false;
        PopulateTextProfileCards();
        PopulateVideoProfileCards();
    }

    private void PopulateHanhuaFillProfile(string? selectedId)
    {
        if (HanhuaFillProfileBox is null) return;
        HanhuaFillProfileBox.ItemsSource = _textProfiles?.Profiles;
        if (_textProfiles is null)
        {
            HanhuaFillProfileBox.SelectedItem = null;
            if (HanhuaFillModelPathBox is not null) HanhuaFillModelPathBox.Text = "";
            return;
        }
        HanhuaFillProfileBox.SelectedItem = _textProfiles.FindHanhuaFillProfile(selectedId);
        SyncHanhuaFillModelPath();
    }

    private void SyncHanhuaFillModelPath()
    {
        if (HanhuaFillModelPathBox is null) return;
        _syncingPaths = true;
        try
        {
            HanhuaFillModelPathBox.Text = HanhuaFillProfileBox.SelectedItem is TextModelProfile fill
                ? fill.Id == _textCardId && !_populatingProfiles ? ModelPathBox.Text : _textProfiles!.Resolve(fill.Id).Service.ModelPath
                : "";
        }
        finally { _syncingPaths = false; }
    }

    private void HanhuaFillProfileBox_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_populatingProfiles) return;
        SyncHanhuaFillModelPath();
    }

    // Keep one draft value per field. Picking or pasting only edits that draft.
    private static void ConfigurePathChoice(Button picker, Button edit, TextBox editor, bool folder)
    {
        var title = AutomationProperties.GetName(editor);
        var action = folder ? UiLanguage.Pick("选择目录", "Choose folder") : UiLanguage.Pick("选择文件", "Choose file");
        var icon = new FontIcon { Glyph = folder ? "\uE8B7" : "\uE8A5", FontSize = 16 };
        var caption = new TextBlock { Text = action, VerticalAlignment = VerticalAlignment.Center };
        var value = new TextBlock
        {
            TextTrimming = TextTrimming.CharacterEllipsis, VerticalAlignment = VerticalAlignment.Center,
            Foreground = (Brush)Application.Current.Resources["TextSecondaryBrush"]
        };
        // Preserve the most distinctive part of a long name (quantization,
        // split shard and extension). The unabridged path remains in the tooltip
        // and accessible name. The editor always keeps the exact original string.
        var tail = new TextBlock { Foreground = value.Foreground, VerticalAlignment = VerticalAlignment.Center };
        var filename = new Grid();
        filename.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        filename.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        Grid.SetColumn(tail, 1);
        filename.Children.Add(value);
        filename.Children.Add(tail);
        var row = new Grid { ColumnSpacing = 8, MaxWidth = 376 };
        row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        Grid.SetColumn(caption, 1);
        Grid.SetColumn(filename, 2);
        row.Children.Add(icon);
        row.Children.Add(caption);
        row.Children.Add(filename);
        picker.Content = row;
        void Refresh()
        {
            var path = editor.Text.Trim();
            var name = System.IO.Path.GetFileName(System.IO.Path.TrimEndingDirectorySeparator(path));
            var display = string.IsNullOrEmpty(name) ? path : name;
            var breaks = System.Globalization.StringInfo.ParseCombiningCharacters(display);
            var split = breaks.Length > 22 ? breaks[^13] : display.Length;
            value.Text = display[..split];
            tail.Text = display[split..];
            var label = $"{action}，{title}" + (path.Length == 0 ? "" : $"，{path}");
            AutomationProperties.SetName(picker, label);
            ToolTipService.SetToolTip(picker, label);
        }
        void SetEditing(bool editing)
        {
            editor.Visibility = editing ? Visibility.Visible : Visibility.Collapsed;
            var prompt = editing ? UiLanguage.Pick("收起路径", "Hide path") : UiLanguage.Pick("手动编辑路径", "Edit path manually");
            AutomationProperties.SetName(edit, $"{prompt}，{title}");
            ToolTipService.SetToolTip(edit, prompt);
            ((FontIcon)edit.Content).Glyph = editing ? "\uE70E" : "\uE70F";
            if (editing) editor.Focus(FocusState.Programmatic);
        }
        edit.Click += (_, _) => SetEditing(editor.Visibility != Visibility.Visible);
        // A collapsed editor can receive a new draft without raising TextChanged.
        editor.RegisterPropertyChangedCallback(TextBox.TextProperty, (_, _) => Refresh());
        picker.Unloaded += (_, _) => SetEditing(false);
        SetEditing(false);
        Refresh();
    }

    private void TextModelPathPickButton_Click(object sender, RoutedEventArgs e)
        => TextModelPathPickRequested?.Invoke(this, EventArgs.Empty);

    public void SetTextModelPath(string path) => ModelPathBox.Text = path;

    public void SetHanhuaPath(string kind, string path)
    {
        var value = LocalChatSettings.CoalesceHanhuaPath(path);
        switch (kind)
        {
            case HanhuaSettingsPathKind.PackRoot:
                HanhuaPackRootBox.Text = value;
                break;
            case HanhuaSettingsPathKind.PythonExe:
                HanhuaPythonExeBox.Text = value;
                break;
            case HanhuaSettingsPathKind.MitRoot:
                HanhuaMitRootBox.Text = value;
                break;
            case HanhuaSettingsPathKind.FillModel:
                HanhuaFillModelPathBox.Text = value;
                break;
            case HanhuaSettingsPathKind.CloudConfig:
                HanhuaCloudConfigBox.Text = value;
                break;
        }
    }

    private void HanhuaPackRootPickButton_Click(object sender, RoutedEventArgs e)
        => HanhuaPathPickRequested?.Invoke(this, HanhuaSettingsPathKind.PackRoot);

    private void HanhuaPythonExePickButton_Click(object sender, RoutedEventArgs e)
        => HanhuaPathPickRequested?.Invoke(this, HanhuaSettingsPathKind.PythonExe);

    private void HanhuaMitRootPickButton_Click(object sender, RoutedEventArgs e)
        => HanhuaPathPickRequested?.Invoke(this, HanhuaSettingsPathKind.MitRoot);

    private void HanhuaFillModelPickButton_Click(object sender, RoutedEventArgs e)
        => HanhuaPathPickRequested?.Invoke(this, HanhuaSettingsPathKind.FillModel);

    private void HanhuaCloudConfigPickButton_Click(object sender, RoutedEventArgs e)
        => HanhuaPathPickRequested?.Invoke(this, HanhuaSettingsPathKind.CloudConfig);

    internal (string Id, bool? Supported) LiveReasoning { get; set; }
    private TextModelProfile? SelectedTextProfile => TextModelProfileBox.SelectedItem as TextModelProfile;
    private VideoModelProfile? SelectedVideoProfile => VideoModelProfileBox.SelectedItem as VideoModelProfile;

    private ModelLifecycleState _textServiceState;
    private Action<string>? _updateSelectedFileLabel;

    internal void SetTextServiceState(ModelLifecycleState state)
    {
        _textServiceState = state;
        if (!_contentReady || SelectedTextProfile is not { } profile) return;
        ToolTipService.SetToolTip(TextModelProfileBox, profile.DisplayName);
        TextServiceState.Text = profile.Id != LiveReasoning.Id
            ? UiLanguage.Pick("保存后切换档案", "Save to switch profiles")
            : state switch
            {
                ModelLifecycleState.Starting => UiLanguage.Pick("聊天服务启动中", "Starting chat service"),
                ModelLifecycleState.Ready or ModelLifecycleState.Reused => UiLanguage.Pick("聊天服务已就绪", "Chat service ready"),
                ModelLifecycleState.Failed => UiLanguage.Pick("聊天服务启动失败", "Chat service failed to start"),
                ModelLifecycleState.Released => UiLanguage.Pick("聊天模型已释放", "Chat model released"),
                _ => UiLanguage.Pick("聊天模型尚未启动", "Chat model not started")
            };
        AutomationProperties.SetName(TextServiceState, TextServiceState.Text);
    }

    private bool HasLocalModel(TextModelProfile profile)
    {
        if (string.IsNullOrWhiteSpace(profile.Service.ModelPath)) return false;
        try
        {
            // Use the loader's base directory even when the shortcut starts in the install folder.
            return System.IO.File.Exists(profile.Service.ResolveModelPath(_projectRoot));
        }
        catch (Exception error) when (error is ArgumentException or NotSupportedException or System.IO.IOException)
        {
            return false;
        }
    }

    // Cards intentionally select the existing ComboBox. The ComboBox remains the
    // single persistence/automation path, while the cards expose useful state at a glance.
    private void PopulateTextProfileCards()
    {
        if (TextModelProfileCardsHost is null) return;
        SetTextServiceState(_textServiceState);
        _updateSelectedFileLabel = null;
        TextModelProfileCardsHost.Children.Clear();
        UpdateProfileChoices(false);
        foreach (var profile in _textProfiles?.Profiles ?? [])
        {
            var isSelected = string.Equals(profile.Id, SelectedTextProfile?.Id, StringComparison.Ordinal);
            var hasLocalModel = HasLocalModel(profile);
            var status = hasLocalModel
                ? TextModelProfileImport.IsSplitGguf(profile.Service.ModelPath)
                    ? UiLanguage.Pick("已找到所选分片。点「检查模型环境」核对全部分片。", "Selected shard found. Use Check model environment to verify the full set.")
                    : UiLanguage.Pick("本地文件可用", "Local file ready")
                : UiLanguage.Pick("配置路径待检查", "Path needs checking");
            var fileLabel = new TextBlock
            {
                Style = (Style)Application.Current.Resources["SettingsSectionHintStyle"],
                TextWrapping = TextWrapping.NoWrap,
                TextTrimming = TextTrimming.CharacterEllipsis,
                MaxWidth = 222,
            };
            var card = new Button
            {
                Tag = profile,
                Style = (Style)Application.Current.Resources["SecondaryButtonStyle"],
                Padding = new Thickness(10, 8, 10, 8),
                MinWidth = 172,
                MaxWidth = 300,
                BorderBrush = (Brush)Application.Current.Resources[isSelected ? "AccentBrush" : "BorderBrush"],
                BorderThickness = new Thickness(isSelected ? 2 : 1),
                Opacity = isSelected ? 1 : .82,
                Content = new Grid
                {
                    ColumnSpacing = 8,
                    ColumnDefinitions =
                    {
                        new ColumnDefinition { Width = GridLength.Auto },
                        new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) },
                        new ColumnDefinition { Width = GridLength.Auto },
                    },
                    Children =
                    {
                        new Border { Width = 24, Height = 24, CornerRadius = new CornerRadius(12), Background = (Brush)Application.Current.Resources["SurfaceBrush"], VerticalAlignment = VerticalAlignment.Top, Child = new FontIcon { Glyph = "\uE950", FontSize = 12, Foreground = (Brush)Application.Current.Resources["AccentBrush"], HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center } },
                        new StackPanel
                        {
                            Spacing = 2,
                            Children =
                            {
                                new TextBlock { Text = profile.DisplayName, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold, TextTrimming = TextTrimming.CharacterEllipsis, MaxWidth = 222 },
                                fileLabel,
                            }
                        },
                        new FontIcon { Glyph = "\uE73E", FontSize = 13, Foreground = (Brush)Application.Current.Resources["AccentBrush"], HorizontalAlignment = HorizontalAlignment.Right, VerticalAlignment = VerticalAlignment.Top, Visibility = isSelected ? Visibility.Visible : Visibility.Collapsed }
                    }
                }
            };
            var grid = (Grid)card.Content;
            Grid.SetColumn((StackPanel)grid.Children[1], 1);
            Grid.SetColumn((FontIcon)grid.Children[2], 2);
            AutomationProperties.SetAutomationId(card, $"TextModelProfileCard_{profile.Id}");
            // The file check belongs to the saved path. Never probe a partial path while typing.
            void UpdateFileLabel(string path)
            {
                fileLabel.Text = string.Equals(path, profile.Service.ModelPath, StringComparison.Ordinal)
                    ? status : UiLanguage.Pick("新路径待保存", "Unsaved file path");
                AutomationProperties.SetName(card, UiLanguage.Pick($"选择模型档案 {profile.DisplayName}，{fileLabel.Text}",
                    $"Select model profile {profile.DisplayName}, {fileLabel.Text}"));
                ToolTipService.SetToolTip(card, profile.DisplayName + Environment.NewLine + path);
            }
            UpdateFileLabel(profile.Service.ModelPath);
            if (isSelected)
            {
                _updateSelectedFileLabel = UpdateFileLabel;
                _activeTextName = (TextBlock)((StackPanel)grid.Children[1]).Children[0];
            }
            ItemReorder.Attach(card, "profiles/text", profile.Id, true, (from, to) => ReorderProfiles(false, from, to));
            card.Click += TextProfileCard_Click;
            TextModelProfileCardsHost.Children.Add(card);
        }
        UpdateMoveButtons(false);
    }

    private void TextProfileCard_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: TextModelProfile profile })
        {
            TextModelProfileBox.SelectedItem = profile;
            // Selecting rebuilds the visual cards to update the selected mark.
            // Restore focus to that same logical card, not a NumberBox.
            var selectedCard = TextModelProfileCardsHost.Children.OfType<Button>()
                .FirstOrDefault(candidate => (candidate.Tag as TextModelProfile)?.Id == profile.Id);
            selectedCard?.Focus(FocusState.Programmatic);
        }
    }

    public TextModelProfile? CurrentTextProfile => SelectedTextProfile;
    public VideoModelProfile? CurrentVideoProfile => SelectedVideoProfile;

    public void SetModelOperationStatus(bool video, string message, bool busy)
    {
        if (!_contentReady)
        {
            if (video) _pendingVideoStatus = message;
            else _pendingTextStatus = message;
            _pendingModelBusy = busy;
            return;
        }
        var status = video ? VideoModelOperationStatus : TextModelOperationStatus;
        status.Text = message;
        status.Visibility = string.IsNullOrWhiteSpace(message) ? Visibility.Collapsed : Visibility.Visible;
        TextImportButton.IsEnabled = !busy;
        ReleaseTextModelButton.IsEnabled = !busy;
        VideoImportButton.IsEnabled = !busy;
        ReleaseVideoModelButton.IsEnabled = !busy;
    }

    public void ShowTextModelImport(string message)
    {
        TextModelDownloadHelpButton.Visibility = Visibility.Visible;
        SetModelOperationStatus(false, message, busy: false);
        RequestImportButtonFocus(TextImportButton);
    }

    public void ShowVideoModelImport(string message)
    {
        SetModelOperationStatus(true, message, busy: false);
        RequestImportButtonFocus(VideoImportButton);
    }

    private void RequestImportButtonFocus(Control target)
    {
        EventHandler<object>? afterLayout = null;
        void FocusWhenReady()
        {
            if (!target.IsLoaded || target.Visibility != Visibility.Visible
                || target.ActualWidth <= 0 || target.ActualHeight <= 0)
                return;

            target.LayoutUpdated -= afterLayout;
            // Do not pull keyboard focus away if the user has already chosen
            // another control inside the just-opened settings panel.
            if (FocusIsInsideSettingsPanel()) return;
            target.StartBringIntoView();
            target.Focus(FocusState.Programmatic);
        }

        afterLayout = (_, _) => FocusWhenReady();
        target.LayoutUpdated += afterLayout;
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () =>
        {
            FocusWhenReady();
        });
    }

    private bool FocusIsInsideSettingsPanel()
    {
        for (var element = FocusManager.GetFocusedElement(XamlRoot) as DependencyObject;
             element is not null;
             element = VisualTreeHelper.GetParent(element))
        {
            if (ReferenceEquals(element, this)) return true;
        }
        return false;
    }

    private void TextImportButton_Click(object sender, RoutedEventArgs e) => TextImportRequested?.Invoke(this, EventArgs.Empty);
    private void VideoImportButton_Click(object sender, RoutedEventArgs e) => VideoImportRequested?.Invoke(this, EventArgs.Empty);
    private void ReleaseTextModelButton_Click(object sender, RoutedEventArgs e) => ReleaseTextModelRequested?.Invoke(this, EventArgs.Empty);
    private void ReleaseVideoModelButton_Click(object sender, RoutedEventArgs e) => ReleaseVideoModelRequested?.Invoke(this, EventArgs.Empty);

    private void SelectStartupModel(string? startupModel)
    {
        var normalized = StartupModelSelection.Normalize(startupModel);
        foreach (var item in StartupModelBox.Items.OfType<ComboBoxItem>())
        {
            if (string.Equals(item.Tag as string, normalized, StringComparison.Ordinal))
            {
                StartupModelBox.SelectedItem = item;
                return;
            }
        }
        StartupModelBox.SelectedIndex = 0;
    }

    private string ReadStartupModel()
        => StartupModelBox.SelectedItem is ComboBoxItem { Tag: string tag }
            ? StartupModelSelection.Normalize(tag)
            : StartupModelSelection.Text;

    private void SelectStartupPage(string? startupPage)
    {
        var normalized = StartupPageSelection.Normalize(startupPage);
        foreach (var item in StartupPageBox.Items.OfType<ComboBoxItem>())
        {
            if (string.Equals(item.Tag as string, normalized, StringComparison.Ordinal))
            {
                StartupPageBox.SelectedItem = item;
                return;
            }
        }
        StartupPageBox.SelectedIndex = 0;
    }

    private string ReadStartupPage()
        => StartupPageBox.SelectedItem is ComboBoxItem { Tag: string tag }
            ? StartupPageSelection.Normalize(tag)
            : StartupPageSelection.Chat;

    private void TextModelProfileBox_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_populatingProfiles || SelectedTextProfile is not { } profile) return;
        CaptureTextProfile();
        SelectTextProfile(profile.Id);
        TextModelOperationStatus.Visibility = Visibility.Collapsed;
    }

    private void LoadTextProfile(TextModelProfile profile)
    {
        TextProfileDisplayNameBox.Text = profile.DisplayName;
        var service = profile.Service;
        ContextSizeBox.Value = service.ContextSize;
        GpuLayersBox.Value = service.GpuLayers;
        ParallelSlotsBox.Value = service.ParallelSlots;
        StartupTimeoutBox.Value = service.StartupTimeoutSeconds;
        ReasoningToggle.IsOn = service.ReasoningEnabled;
        JinjaToggle.IsOn = service.UseJinja;
        ModelAliasBox.Text = service.ModelAlias;
        ModelPathBox.Text = service.ModelPath;
        PortBox.Value = service.Port;
        AutoStartOnDemandToggle.IsOn = service.AutoStartOnDemand;
        _textCardId = profile.Id;
        if (!_textCards.TryGetValue(profile.Id, out var card))
        {
            card = TextModelSettingsCard.FromSettings(_original, profile).Normalized();
            _textCards[profile.Id] = card;
        }
        ApplyTextCard(card);
        UpdateTextProfileDetails();
    }

    private void VideoModelProfileBox_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_populatingProfiles || SelectedVideoProfile is not { } profile) return;
        CaptureVideoProfile();
        SelectVideoProfile(profile.Id);
        VideoModelOperationStatus.Visibility = Visibility.Collapsed;
    }

    private void LoadVideoProfile(VideoModelProfile profile)
    {
        _videoCardId = profile.Id;
        if (!_videoCards.ContainsKey(profile.Id))
            _videoCards[profile.Id] = (_original.VideoGeneration ?? VideoGenerationSettings.SafeDefaults).Normalized();
        ApplyVideoCapabilities();
        UpdateVideoProfileDetails();
        ApplyVideoCard(_videoCards[profile.Id]);
    }

    private void UpdateTextProfileDetails()
    {
        if (SelectedTextProfile is not { } profile) return;
        TextModelProfileDetails.Text = $"{profile.Adapter}  /  {profile.Service.BindHost}:{profile.Service.Port}  /  API model: {profile.Service.ModelAlias}";
        if (_textCardId is not null && _textCards.TryGetValue(_textCardId, out var card))
            WriteTextCardSummary(profile, card.Support ?? TextModelSettingSupport.Unrestricted);
    }

    private void RememberTextCard()
    {
        if (_populatingProfiles || _textCardId is null) return;
        if (!_textCards.TryGetValue(_textCardId, out var existing)) return;
        _textCards[_textCardId] = ReadTextCard(existing.Support ?? TextModelSettingSupport.Unrestricted);
    }

    private void RememberVideoCard()
    {
        if (_populatingProfiles || _videoCardId is null) return;
        _videoCards[_videoCardId] = ReadVideoCard();
    }

    private void ApplyTextCard(TextModelSettingsCard card)
    {
        var support = (card.Support ?? TextModelSettingSupport.Unrestricted).Normalized();
        ContextSizeBox.Minimum = support.ContextMinimum;
        ContextSizeBox.Maximum = support.ContextMaximum;
        if (ContextSizeBox.Value < support.ContextMinimum) ContextSizeBox.Value = support.ContextMinimum;
        if (ContextSizeBox.Value > support.ContextMaximum) ContextSizeBox.Value = support.ContextMaximum;
        MaxOutputTokensBox.Value = card.MaxOutputTokens;
        TemperatureBox.Value = SettingsNumberInput.Temperature(card.Temperature);
        FrequencyPenaltyBox.Value = SettingsNumberInput.OpenAiPenalty(card.FrequencyPenalty);
        PresencePenaltyBox.Value = SettingsNumberInput.OpenAiPenalty(card.PresencePenalty);
        RepeatPenaltyBox.Value = SettingsNumberInput.RepeatPenalty(card.RepeatPenalty);
        DryMultiplierBox.Value = SettingsNumberInput.DryMultiplier(card.DryMultiplier);
        RepeatLastNBox.Value = card.RepeatLastN;
        StreamResponsesToggle.IsOn = card.StreamResponses;
        AutoTightenOutputToggle.IsOn = card.AutoTightenOutputTokens;
        SegmentedLongFormToggle.IsOn = card.SegmentedLongForm;
        ClientRepetitionGuardToggle.IsOn = card.ClientRepetitionGuard;
        SetThinkingModeControls(ReasoningToggle.IsOn, card.AutoReasoning);
        RequestTimeoutBox.Value = card.RequestTimeoutSeconds;
        MaxHistoryRoundsBox.Value = card.MaxHistoryRounds;
        var attachments = card.EffectiveAttachments();
        ChatAttachTextToggle.IsOn = attachments.AllowText;
        ChatAttachImageToggle.IsOn = attachments.AllowImage;
        ChatAttachAudioToggle.IsOn = attachments.AllowAudio;
        ChatAttachVideoToggle.IsOn = attachments.AllowVideo;
        ChatAttachMaxFilesBox.Value = attachments.MaxFiles;
        ChatAttachMaxKbBox.Value = Math.Max(4, attachments.MaxBytesPerFile / 1024);
        ChatAttachMaxCharsBox.Value = attachments.MaxCharsPerFile;
        ChatAttachExtraExtensionsBox.Text = attachments.ExtraExtensions ?? "";
        SetSettingsRowVisible(ReasoningToggle, support.Reasoning);
        SetSettingsRowVisible(AutoReasoningSettingsCard,
            support.Reasoning && SelectedTextProfile is { } autoProfile && ChatThinkingPolicy.SupportsAutoReasoning(autoProfile,
                autoProfile.Id == LiveReasoning.Id ? LiveReasoning.Supported : null));
        SetSettingsRowVisible(ChatAttachImageToggle, support.ImageAttachments);
        SetSettingsRowVisible(ChatAttachAudioToggle, support.AudioAttachments);
        SetSettingsRowVisible(ChatAttachVideoToggle, support.VideoAttachments);
        if (SelectedTextProfile is { } profile)
            WriteTextCardSummary(profile, support);
    }

    private void WriteTextCardSummary(TextModelProfile profile, TextModelSettingSupport support)
    {
        var normalized = support.Normalized();
        var limits = new List<string>
        {
            UiLanguage.Pick("生成、历史轮数和附件按这个档案单独保存。切换档案后，下面这些设置换成该档案自己的记录。",
                "Generation, history, and attachments are stored for this profile. Switching profiles loads its own settings."),
            normalized.Reasoning ? UiLanguage.Pick("思考模式可以单独开关。", "Reasoning can be turned on or off.")
                : UiLanguage.Pick("此模型不使用思考模式。", "This model does not use reasoning."),
        };
        if (!normalized.ImageAttachments && !normalized.AudioAttachments && !normalized.VideoAttachments)
            limits.Add(UiLanguage.Pick("只支持文本附件。", "Only text attachments are supported."));
        limits.Add(UiLanguage.Pick($"上下文 {normalized.ContextMinimum}–{normalized.ContextMaximum}。",
            $"Context {normalized.ContextMinimum}–{normalized.ContextMaximum}."));
        TextModelSettingsCardTitle.Text = UiLanguage.Pick($"{profile.DisplayName} 的设置记录",
            $"Settings for {profile.DisplayName}");
        TextModelSettingsCardSummary.Text = string.Join(string.Empty, limits);
    }

    private static void SetSettingsRowVisible(FrameworkElement control, bool visible)
    {
        var row = FindSettingsCard(control) ?? control;
        row.Visibility = visible ? Visibility.Visible : Visibility.Collapsed;
        if (!ReferenceEquals(row, control))
            control.Visibility = Visibility.Visible;
    }

    private static FrameworkElement? FindSettingsCard(FrameworkElement start)
    {
        DependencyObject? current = start;
        while (current is not null)
        {
            if (current is SettingsCard card)
                return card;
            var next = current is FrameworkElement element ? element.Parent : null;
            next ??= VisualTreeHelper.GetParent(current);
            if (ReferenceEquals(next, current))
                return null;
            current = next;
        }

        return null;
    }

    private TextModelSettingsCard ReadTextCard(TextModelSettingSupport support)
    {
        var normalized = support.Normalized();
        var attachments = new ChatAttachmentPolicy
        {
            AllowText = ChatAttachTextToggle.IsOn,
            AllowImage = normalized.ImageAttachments && ChatAttachImageToggle.IsOn,
            AllowAudio = normalized.AudioAttachments && ChatAttachAudioToggle.IsOn,
            AllowVideo = normalized.VideoAttachments && ChatAttachVideoToggle.IsOn,
            MaxFiles = Whole(ChatAttachMaxFilesBox),
            MaxBytesPerFile = Whole(ChatAttachMaxKbBox) * 1024,
            MaxCharsPerFile = Whole(ChatAttachMaxCharsBox),
            ExtraExtensions = ChatAttachExtraExtensionsBox.Text ?? "",
        };
        return new TextModelSettingsCard
        {
            MaxOutputTokens = Whole(MaxOutputTokensBox),
            Temperature = SettingsNumberInput.Temperature(TemperatureBox.Text, TemperatureBox.Value),
            FrequencyPenalty = SettingsNumberInput.OpenAiPenalty(FrequencyPenaltyBox.Text, FrequencyPenaltyBox.Value),
            PresencePenalty = SettingsNumberInput.OpenAiPenalty(PresencePenaltyBox.Text, PresencePenaltyBox.Value),
            RepeatPenalty = SettingsNumberInput.RepeatPenalty(RepeatPenaltyBox.Text, RepeatPenaltyBox.Value),
            DryMultiplier = SettingsNumberInput.DryMultiplier(DryMultiplierBox.Text, DryMultiplierBox.Value),
            RepeatLastN = Whole(RepeatLastNBox),
            StreamResponses = StreamResponsesToggle.IsOn,
            AutoTightenOutputTokens = AutoTightenOutputToggle.IsOn,
            SegmentedLongForm = SegmentedLongFormToggle.IsOn,
            ClientRepetitionGuard = ClientRepetitionGuardToggle.IsOn,
            AutoReasoning = AutoReasoningToggle.IsOn,
            RequestTimeoutSeconds = Whole(RequestTimeoutBox),
            MaxHistoryRounds = Whole(MaxHistoryRoundsBox),
            ChatAttachments = attachments,
            Support = normalized,
        }.Normalized();
    }

    private void ApplyVideoCard(VideoGenerationSettings card)
    {
        var value = card.Normalized();
        if (SelectedVideoProfile is { } profile)
        {
            var capabilities = profile.Capabilities;
            VideoWidthBox.Value = Math.Clamp(value.Width, capabilities.MinimumDimension, capabilities.MaximumDimension);
            VideoHeightBox.Value = Math.Clamp(value.Height, capabilities.MinimumDimension, capabilities.MaximumDimension);
            VideoDurationBox.Value = Math.Clamp(value.DurationSeconds, capabilities.MinimumDurationSeconds, capabilities.MaximumDurationSeconds);
            VideoStepsBox.Value = Math.Clamp(value.Steps, capabilities.MinimumSteps, capabilities.MaximumSteps);
            VideoModelSettingsCardTitle.Text = UiLanguage.Pick($"{profile.DisplayName} 的设置记录",
                $"Settings for {profile.DisplayName}");
        }
        else
        {
            VideoWidthBox.Value = value.Width;
            VideoHeightBox.Value = value.Height;
            VideoDurationBox.Value = value.DurationSeconds;
            VideoStepsBox.Value = value.Steps;
        }
        VideoSeedBox.Value = value.Seed;
        VideoRandomSeedToggle.IsOn = value.RandomSeed;
        SelectTaggedItem(VideoOutputFormatBox, value.OutputFormat);
        SelectTaggedItem(VideoCodecBox, value.VideoCodec);
        VideoModelSettingsCardSummary.Text = UiLanguage.Pick(
            "分辨率、时长、步数和种子按这个视频档案单独保存。切换档案后，生成默认值换成该档案自己的记录。",
            "Resolution, duration, steps, and seed are stored for this video profile. Switching profiles loads its own generation defaults.");
    }

    private VideoGenerationSettings ReadVideoCard()
    {
        var existing = _videoCardId is not null && _videoCards.TryGetValue(_videoCardId, out var card)
            ? card
            : _original.VideoGeneration ?? VideoGenerationSettings.SafeDefaults;
        return (existing with
        {
            Width = Whole(VideoWidthBox),
            Height = Whole(VideoHeightBox),
            DurationSeconds = Whole(VideoDurationBox),
            Steps = Whole(VideoStepsBox),
            Seed = Whole(VideoSeedBox),
            RandomSeed = VideoRandomSeedToggle.IsOn,
            OutputFormat = ReadTaggedItem(VideoOutputFormatBox, "mp4"),
            VideoCodec = ReadTaggedItem(VideoCodecBox, "auto"),
        }).Normalized();
    }

    private void UpdateVideoProfileDetails()
    {
        VideoOutputDirectoryPath.Text = SelectedVideoProfile?.Service.OutputDirectory ?? "";
        VideoOutputDirectoryFeedback.Visibility = Visibility.Collapsed;
        OpenVideoOutputDirectoryButton.IsEnabled = SelectedVideoProfile is not null;
        if (SelectedVideoProfile is not { } profile) return;
        ApplyVideoCapabilities();
        var capabilities = profile.Capabilities;
        VideoModelProfileDetails.Text = $"{profile.Adapter}  /  {profile.Service.BindHost}:{profile.Service.Port}  /  {capabilities.FramesPerSecond} fps";
        VideoCapabilityHint.Text = UiLanguage.Pick(
            $"保存为视频默认值。本稿已单独设置的参数优先。宽高 {capabilities.MinimumDimension}–{capabilities.MaximumDimension}，步进 {capabilities.DimensionStep}；时长 {capabilities.MinimumDurationSeconds}–{capabilities.MaximumDurationSeconds} 秒；步数 {capabilities.MinimumSteps}–{capabilities.MaximumSteps}。",
            $"Save as video defaults. Settings for this draft take priority. Dimensions {capabilities.MinimumDimension}–{capabilities.MaximumDimension}, step {capabilities.DimensionStep}; duration {capabilities.MinimumDurationSeconds}–{capabilities.MaximumDurationSeconds} seconds; steps {capabilities.MinimumSteps}–{capabilities.MaximumSteps}.");
        VideoProfileDisplayNameBox.Text = profile.DisplayName;
        VideoProfileFpsBox.Value = capabilities.FramesPerSecond;
        VideoProfileAlignmentMultipleBox.Value = capabilities.AlignmentMultiple;
        VideoProfileAlignmentOffsetBox.Value = capabilities.AlignmentOffset;
        VideoProfileMinimumDimensionBox.Value = capabilities.MinimumDimension;
        VideoProfileMaximumDimensionBox.Value = capabilities.MaximumDimension;
        VideoProfileDimensionStepBox.Value = capabilities.DimensionStep;
        VideoProfileMaximumPixelsBox.Value = capabilities.MaximumPixels;
        VideoProfileMinimumDurationBox.Value = capabilities.MinimumDurationSeconds;
        VideoProfileMaximumDurationBox.Value = capabilities.MaximumDurationSeconds;
        VideoProfileMinimumStepsBox.Value = capabilities.MinimumSteps;
        VideoProfileMaximumStepsBox.Value = capabilities.MaximumSteps;
        var media = profile.EffectiveMedia;
        VideoProfileMaxReferenceImagesBox.Minimum = 0;
        VideoProfileMaxReferenceImagesBox.Maximum = Math.Max(0, media.EffectiveNodeMaxReferenceImages);
        VideoProfileMaxReferenceImagesBox.Value = media.MaxReferenceImages;
        VideoProfileMaxReferenceVideosBox.Minimum = 0;
        VideoProfileMaxReferenceVideosBox.Maximum = Math.Max(0, media.EffectiveNodeMaxReferenceVideos);
        VideoProfileMaxReferenceVideosBox.Value = media.MaxReferenceVideos;
        VideoProfileMaxReferenceAudiosBox.Minimum = 0;
        VideoProfileMaxReferenceAudiosBox.Maximum = Math.Max(0, media.EffectiveNodeMaxReferenceAudios);
        VideoProfileMaxReferenceAudiosBox.Value = media.MaxReferenceAudios;
        SelectTaggedItem(VideoProfileRefImageSizeBox, media.DefaultRefImageSize);
        SelectTaggedItem(VideoProfileDefaultModeBox, media.DefaultMode);
        VideoProfileTextToVideoToggle.IsOn = media.TextToVideo;
        VideoProfileFirstFrameToggle.IsOn = media.FirstFrame;
        VideoProfileFirstLastFrameToggle.IsOn = media.FirstLastFrame;
        var workflow = profile.EffectiveWorkflow;
        VideoProfileCfgBox.Value = workflow.Cfg ?? 1;
        VideoProfileDenoiseBox.Value = workflow.Denoise ?? 1;
        VideoProfileShiftVideoBox.Value = workflow.ShiftVideo ?? 12;
        VideoProfileShiftAudioBox.Value = workflow.ShiftAudio ?? 3;
        EnsureTaggedItem(VideoProfileSamplerBox, workflow.SamplerName ?? "euler");
        EnsureTaggedItem(VideoProfileSchedulerBox, workflow.Scheduler ?? "simple");
        VideoProfileNegativePromptBox.Text = workflow.NegativePrompt ?? "";
    }

    private void ApplyVideoCapabilities()
    {
        if (SelectedVideoProfile is not { } profile) return;
        var capabilities = profile.Capabilities;
        VideoWidthBox.Minimum = capabilities.MinimumDimension;
        VideoWidthBox.Maximum = capabilities.MaximumDimension;
        VideoWidthBox.SmallChange = capabilities.DimensionStep;
        VideoHeightBox.Minimum = capabilities.MinimumDimension;
        VideoHeightBox.Maximum = capabilities.MaximumDimension;
        VideoHeightBox.SmallChange = capabilities.DimensionStep;
        VideoDurationBox.Minimum = capabilities.MinimumDurationSeconds;
        VideoDurationBox.Maximum = capabilities.MaximumDurationSeconds;
        VideoStepsBox.Minimum = capabilities.MinimumSteps;
        VideoStepsBox.Maximum = capabilities.MaximumSteps;
    }

    private void SelectSessionSortMode(string? mode)
    {
        var normalized = SessionSortModes.Normalize(mode);
        for (var i = 0; i < SessionSortModeBox.Items.Count; i++)
        {
            if (SessionSortModeBox.Items[i] is ComboBoxItem item
                && string.Equals(item.Tag as string, normalized, StringComparison.OrdinalIgnoreCase))
            {
                SessionSortModeBox.SelectedIndex = i;
                return;
            }
        }

        SessionSortModeBox.SelectedIndex = 0;
    }

    private string ReadSessionSortMode()
    {
        if (SessionSortModeBox.SelectedItem is ComboBoxItem item && item.Tag is string tag)
            return SessionSortModes.Normalize(tag);
        return SessionSortModes.Created;
    }

    private static void SelectTaggedItem(ComboBox box, string value)
    {
        foreach (var item in box.Items.OfType<ComboBoxItem>())
        {
            if (string.Equals(item.Tag as string, value, StringComparison.OrdinalIgnoreCase))
            {
                box.SelectedItem = item;
                return;
            }
        }
        box.SelectedIndex = 0;
    }

    private static string ReadTaggedItem(ComboBox box, string fallback)
        => box.SelectedItem is ComboBoxItem { Tag: string tag } ? tag : fallback;

    private LocalChatSettings BuildDraft()
    {
        RememberTextCard();
        RememberVideoCard();
        return _original with
        {
            MaxOutputTokens = Whole(MaxOutputTokensBox),
            Temperature = SettingsNumberInput.Temperature(TemperatureBox.Text, TemperatureBox.Value),
            FrequencyPenalty = SettingsNumberInput.OpenAiPenalty(FrequencyPenaltyBox.Text, FrequencyPenaltyBox.Value),
            PresencePenalty = SettingsNumberInput.OpenAiPenalty(PresencePenaltyBox.Text, PresencePenaltyBox.Value),
            RepeatPenalty = SettingsNumberInput.RepeatPenalty(RepeatPenaltyBox.Text, RepeatPenaltyBox.Value),
            DryMultiplier = SettingsNumberInput.DryMultiplier(DryMultiplierBox.Text, DryMultiplierBox.Value),
            RepeatLastN = Whole(RepeatLastNBox),
            StreamResponses = StreamResponsesToggle.IsOn,
            EnforceTextVideoModelExclusivity = ModelExclusivityToggle.IsOn,
            StartupModel = ReadStartupModel(),
            StartupPage = ReadStartupPage(),
            AutoTightenOutputTokens = AutoTightenOutputToggle.IsOn,
            SegmentedLongForm = SegmentedLongFormToggle.IsOn,
            ClientRepetitionGuard = ClientRepetitionGuardToggle.IsOn,
            RequestTimeoutSeconds = Whole(RequestTimeoutBox),
            ContextSize = Whole(ContextSizeBox),
            MaxHistoryRounds = Whole(MaxHistoryRoundsBox),
            MemosTopK = Whole(MemosTopKBox),
            UseMemos = UseMemosToggle.IsOn,
            SaveChatLogs = SaveLogsToggle.IsOn,
            GpuLayers = Whole(GpuLayersBox),
            ParallelSlots = Whole(ParallelSlotsBox),
            StartupTimeoutSeconds = Whole(StartupTimeoutBox),
            ReasoningEnabled = ReasoningToggle.IsOn,
            UseJinja = JinjaToggle.IsOn,
            ModelAlias = ModelAliasBox.Text.Trim(),
            ModelPath = ModelPathBox.Text.Trim(),
            Port = Whole(PortBox),
            AutoStartOnDemand = AutoStartOnDemandToggle.IsOn,
            HanhuaPackRoot = LocalChatSettings.CoalesceHanhuaPath(HanhuaPackRootBox.Text),
            HanhuaUseBundledEditors = ReadTaggedItem(HanhuaEditorSourceBox, "directory") == "bundled",
            HanhuaPythonExe = LocalChatSettings.CoalesceHanhuaPath(HanhuaPythonExeBox.Text),
            HanhuaMitRoot = LocalChatSettings.CoalesceHanhuaPath(HanhuaMitRootBox.Text),
            HanhuaFillProfileId = (HanhuaFillProfileBox.SelectedItem as TextModelProfile)?.Id ?? "",
            HanhuaCloudConfig = LocalChatSettings.CoalesceHanhuaPath(HanhuaCloudConfigBox.Text),
            HanhuaDefaultKind = ReadTaggedItem(HanhuaDefaultKindBox, "game"),
            HanhuaEngine = HanhuaEngineCodec.ToJson(HanhuaEngineCodec.Parse(ReadTaggedItem(HanhuaDefaultEngineBox, "local"))),
            SelectedTextProfileId = SelectedTextProfile?.Id,
            SelectedVideoProfileId = SelectedVideoProfile?.Id,
            SessionSortMode = ReadSessionSortMode(),
            ChatAttachments = new ChatAttachmentPolicy
            {
                AllowText = ChatAttachTextToggle.IsOn,
                AllowImage = ChatAttachImageToggle.IsOn,
                AllowAudio = ChatAttachAudioToggle.IsOn,
                AllowVideo = ChatAttachVideoToggle.IsOn,
                MaxFiles = Whole(ChatAttachMaxFilesBox),
                MaxBytesPerFile = Whole(ChatAttachMaxKbBox) * 1024,
                MaxCharsPerFile = Whole(ChatAttachMaxCharsBox),
                ExtraExtensions = ChatAttachExtraExtensionsBox.Text ?? "",
            },
            VideoGeneration = (_original.VideoGeneration ?? VideoGenerationSettings.SafeDefaults) with
            {
                Width = Whole(VideoWidthBox),
                Height = Whole(VideoHeightBox),
                DurationSeconds = Whole(VideoDurationBox),
                Steps = Whole(VideoStepsBox),
                Seed = Whole(VideoSeedBox),
                RandomSeed = VideoRandomSeedToggle.IsOn,
                OutputFormat = ReadTaggedItem(VideoOutputFormatBox, "mp4"),
                VideoCodec = ReadTaggedItem(VideoCodecBox, "auto"),
            },
            VideoPromptPhrases = ReadPhraseEditors(),
            TextModelCards = ModelSettingsCards.NormalizeText(_textCards),
            VideoModelCards = ModelSettingsCards.NormalizeVideo(_videoCards),
        };
    }

    private VideoModelProfile BuildEditedVideoProfile(VideoModelProfile? outgoing = null)
    {
        var selected = outgoing ?? SelectedVideoProfile ?? throw new InvalidOperationException(UiLanguage.Pick("请先选择视频模型档案。", "Choose a video model profile first."));
        var media = selected.EffectiveMedia;
        return selected with
        {
            DisplayName = VideoProfileDisplayNameBox.Text.Trim(),
            Capabilities = new VideoGenerationCapabilities(
                Whole(VideoProfileFpsBox),
                Whole(VideoProfileAlignmentMultipleBox),
                Whole(VideoProfileAlignmentOffsetBox),
                Whole(VideoProfileMinimumDimensionBox),
                Whole(VideoProfileMaximumDimensionBox),
                Whole(VideoProfileDimensionStepBox),
                Whole(VideoProfileMaximumPixelsBox),
                Whole(VideoProfileMinimumDurationBox),
                Whole(VideoProfileMaximumDurationBox),
                Whole(VideoProfileMinimumStepsBox),
                Whole(VideoProfileMaximumStepsBox)),
            Media = media with
            {
                TextToVideo = VideoProfileTextToVideoToggle.IsOn,
                FirstFrame = VideoProfileFirstFrameToggle.IsOn,
                FirstLastFrame = VideoProfileFirstLastFrameToggle.IsOn,
                MaxReferenceImages = Whole(VideoProfileMaxReferenceImagesBox),
                MaxReferenceVideos = Whole(VideoProfileMaxReferenceVideosBox),
                MaxReferenceAudios = Whole(VideoProfileMaxReferenceAudiosBox),
                DefaultRefImageSize = ReadTaggedItem(VideoProfileRefImageSizeBox, "match"),
                DefaultMode = ReadTaggedItem(VideoProfileDefaultModeBox, "text"),
            },
            Workflow = new VideoWorkflowParameters
            {
                Cfg = Decimal(VideoProfileCfgBox),
                SamplerName = ReadTaggedItem(VideoProfileSamplerBox, "euler"),
                Scheduler = ReadTaggedItem(VideoProfileSchedulerBox, "simple"),
                Denoise = Decimal(VideoProfileDenoiseBox),
                ShiftVideo = Decimal(VideoProfileShiftVideoBox),
                ShiftAudio = Decimal(VideoProfileShiftAudioBox),
                NegativePrompt = VideoProfileNegativePromptBox.Text ?? string.Empty,
            },
        };
    }

    private static bool IsSemanticallySameVideoProfile(VideoModelProfile left, VideoModelProfile right)
        // Older catalogs may omit Media/Workflow. The editor materializes their
        // effective defaults, which must not turn an unrelated save into a reset.
        => (left with { Media = left.EffectiveMedia, Workflow = left.EffectiveWorkflow })
            == (right with { Media = right.EffectiveMedia, Workflow = right.EffectiveWorkflow });

    private TextModelProfile? BuildEditedHanhuaFillProfile()
    {
        if (HanhuaFillProfileBox.SelectedItem is not TextModelProfile selected) return null;
        selected = _textProfiles!.Resolve(selected.Id);
        var path = LocalChatSettings.CoalesceHanhuaPath(HanhuaFillModelPathBox.Text);
        if (string.IsNullOrWhiteSpace(path) || string.Equals(path, selected.Service.ModelPath, StringComparison.OrdinalIgnoreCase))
            return selected;
        return selected with { Service = selected.Service with { ModelPath = path } };
    }

    private bool _saveHintQueued;
    private bool _pendingHighlight = true;

    // Follow authored fields, including editors inside closed expanders. Watching
    // control templates would count the NumberBox edit box twice and miss folded pages.
    private void WatchDraftInputs(object? element)
    {
        switch (element)
        {
            case NumberBox number:
                number.ValueChanged += (_, _) => QueueSaveHint();
                number.RegisterPropertyChangedCallback(NumberBox.TextProperty, (_, _) => QueueSaveHint());
                break;
            case TextBox text: text.TextChanged += (_, _) => QueueSaveHint(); break;
            case ToggleSwitch toggle: toggle.Toggled += (_, _) => QueueSaveHint(); break;
            case ComboBox combo: combo.SelectionChanged += (_, _) => QueueSaveHint(); break;
            case Panel panel:
                foreach (var child in panel.Children) WatchDraftInputs(child);
                break;
            case Border border: WatchDraftInputs(border.Child); break;
            case SettingsExpander expander:
                foreach (var item in expander.Items) WatchDraftInputs(item);
                break;
            case ContentControl content: WatchDraftInputs(content.Content); break;
        }
    }

    private void QueueSaveHint()
    {
        if (_saveHintQueued || !_contentReady || _isClosing) return;
        _saveHintQueued = DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () =>
        {
            _saveHintQueued = false;
            if (_isClosing || !IsEnabled || _populatingProfiles) return;
            // Use the close/discard baseline, including unsaved edits from other tabs.
            bool pending = IsDirty();
            if (_pendingHighlight != pending)
            {
                HeaderSaveSettingsButton.Style = (Style)Application.Current.Resources[
                    pending ? "PrimaryButtonStyle" : "SecondaryButtonStyle"];
                _pendingHighlight = pending;
            }
            SaveScopeHint.Text = CurrentSection switch
            {
                SettingsSectionKind.Reading => UiLanguage.Pick("本页自动保存", "This page saves automatically"),
                SettingsSectionKind.Appearance => UiLanguage.Pick("主题即时应用", "Themes apply immediately"),
                SettingsSectionKind.Image when ImageDefaultsDirty => UiLanguage.Pick("新稿默认值尚未保存", "Unsaved image defaults"),
                SettingsSectionKind.Image => UiLanguage.Pick("保存只改新稿默认值", "Save applies to new drafts"),
                SettingsSectionKind.Starter => UiLanguage.Pick("在模块内保存", "Save in the module"),
                _ when pending => UiLanguage.Pick("有未保存的更改", "Unsaved changes"),
                SettingsSectionKind.General => UiLanguage.Pick("启动项与对话列表排序需保存", "Save startup and chat list sorting changes"),
                _ => UiLanguage.Pick("修改后点保存", "Save after editing")
            };
            if (pending && HeaderSaveSettingsButton.Visibility == Visibility.Collapsed && CurrentSection != SettingsSectionKind.Image)
                SaveScopeHint.Text = UiLanguage.Pick("其他分区有未保存的更改", "Unsaved changes in other sections");
            AutomationProperties.SetName(SaveScopeHint, SaveScopeHint.Text);
            ToolTipService.SetToolTip(SaveScopeHint, SaveScopeHint.Text);
        });
    }

    internal bool IsDirty()
    {
        if (ImageDefaultsDirty || ChatApiDirty) return true;
        if (!BuildDraft().IsSameAs(_openedDraft) || BuildEditedVideoProfile() != _openedVideoProfile
            || BuildEditedHanhuaFillProfile()?.Service.ModelPath != _openedHanhuaFillProfile?.Service.ModelPath)
            return true;
        // The editors are authoritative for the current selection. A failed Save
        // can leave an earlier (invalid) draft in the catalog until the next switch.
        if (_openedTexts != null && _textProfiles != null)
        {
            if (!_openedTexts.Profiles.Select(p => p.Id).SequenceEqual(_textProfiles.Profiles.Select(p => p.Id))) return true;
            if (_openedTexts.Resolve(_textCardId).DisplayName != TextProfileDisplayNameBox.Text.Trim()) return true;
            if (_textProfiles.Profiles.Any(p => p.Id != _textCardId && _openedTexts.Resolve(p.Id) != p)) return true;
        }
        if (_openedVideos != null && _videoProfiles != null)
        {
            if (!_openedVideos.Profiles.Select(p => p.Id).SequenceEqual(_videoProfiles.Profiles.Select(p => p.Id))) return true;
            if (_videoProfiles.Profiles.Any(p => p.Id != _videoCardId && _openedVideos.Resolve(p.Id) != p)) return true;
        }
        return false;
    }

    internal static string PhraseEditorLabel(VideoPromptPhraseEditor editor)
    {
        if (!UiLanguage.IsEnglish) return editor.Label;
        return editor.Key switch
        {
            "extraDescriptionPrefix" => "Additional visual prefix",
            "extraSoundPrefix" => "Additional sound prefix",
            "extraMusicPrefix" => "Additional music prefix",
            "extraIdentityPrefix" => "Additional identity prefix",
            "style" => "Visual style line",
            "soundscape" => "Ambient sound",
            "music" => "Music",
            "summaryTag" => "Task tag",
            "personDefinition" => "Person definition",
            "appearanceClause" => "Appearance clause",
            "characterClause" => "Multi-person clause",
            "appearanceSummary" => "Appearance summary",
            "appearanceRetention" => "Appearance retention",
            "appearanceDetail" => "Appearance detail",
            "poseClause" => "Pose and action clause",
            "poseSummary" => "Pose summary",
            "poseRetention" => "Pose retention",
            "poseDetail" => "Pose detail",
            "poseReplaceDetail" => "Pose replacement line",
            "poseContinueDetail" => "Pose continuation line",
            "clothingClause" => "Clothing clause",
            "clothingSummary" => "Clothing summary",
            "clothingRetention" => "Clothing retention",
            "clothingDetail" => "Clothing detail",
            "standalonePoseDefinition" => "Standalone pose definition",
            "standalonePoseSummary" => "Standalone pose summary",
            "standalonePoseRetention" => "Standalone pose retention",
            "standalonePoseDetail" => "Standalone pose detail",
            "sceneDefinition" => "Scene definition",
            "sceneSummary" => "Scene summary",
            "sceneRetention" => "Scene retention",
            "sceneDetail" => "Scene detail",
            "styleDefinition" => "Style definition",
            "styleSummary" => "Style summary",
            "styleRetention" => "Style retention",
            "styleDetail" => "Style detail",
            "weakDefinition" => "Weak-reference definition",
            "weakSummary" => "Weak-reference summary",
            "weakRetention" => "Weak-reference retention",
            "weakDetail" => "Weak-reference detail",
            "videoDefinition" => "Reference video definition",
            "videoOfSubjectDefinition" => "Subject-with-video definition",
            "videoSummary" => "Reference video summary",
            "videoRetention" => "Reference video retention",
            "videoDetail" => "Reference video detail",
            "videoOfSubjectDetail" => "Subject-with-video detail",
            "audioDefinition" => "Reference audio definition",
            "audioSummary" => "Reference audio summary",
            "audioRetention" => "Reference audio retention",
            "audioDetail" => "Reference audio detail",
            _ => editor.Label
        };
    }

    private void EnsurePhraseEditors()
    {
        if (_phraseBoxes.Count > 0 || VideoPromptPhraseHost is null) return;
        foreach (var editor in VideoPromptTemplatePhrases.Editors)
        {
            var prefix = editor.Key.StartsWith("extra", StringComparison.Ordinal)
                && editor.Key.EndsWith("Prefix", StringComparison.Ordinal);
            var box = new TextBox
            {
                Header = PhraseEditorLabel(editor),
                AcceptsReturn = !prefix,
                TextWrapping = TextWrapping.Wrap,
                MinHeight = prefix ? 36 : 52,
                HorizontalAlignment = HorizontalAlignment.Stretch,
            };
            AutomationProperties.SetAutomationId(box, editor.AutomationId);
            AutomationProperties.SetName(box, PhraseEditorLabel(editor));
            _phraseBoxes[editor.Key] = box;
            var host = prefix && VideoPromptPrefixHost is not null
                ? VideoPromptPrefixHost
                : VideoPromptPhraseHost;
            host.Children.Add(box);
        }
    }

    private void WritePhraseEditors(VideoPromptTemplatePhrases? phrases)
    {
        EnsurePhraseEditors();
        var filled = (phrases ?? VideoPromptTemplatePhrases.OfficialDefaults).WithDefaults();
        foreach (var editor in VideoPromptTemplatePhrases.Editors)
        {
            if (_phraseBoxes.TryGetValue(editor.Key, out var box))
                box.Text = editor.Read(filled);
        }
    }

    private VideoPromptTemplatePhrases ReadPhraseEditors()
    {
        EnsurePhraseEditors();
        var current = VideoPromptTemplatePhrases.OfficialDefaults;
        foreach (var editor in VideoPromptTemplatePhrases.Editors)
        {
            if (_phraseBoxes.TryGetValue(editor.Key, out var box))
                current = editor.Write(current, box.Text ?? "");
        }
        return current.WithDefaults();
    }

    private void ResetVideoPromptPhrasesButton_Click(object sender, RoutedEventArgs e)
        => WritePhraseEditors(VideoPromptTemplatePhrases.OfficialDefaults);

    private void ResetButton_Click(object sender, RoutedEventArgs e)
    {
        HideDiscardConfirm();
        CaptureTextProfile();
        CaptureVideoProfile();
        if (CurrentSection == SettingsSectionKind.Video)
        {
            var draft = BuildDraft();
            if (_videoCardId is not null)
                _videoCards[_videoCardId] = VideoGenerationSettings.SafeDefaults;
            Populate(draft with
            {
                VideoGeneration = VideoGenerationSettings.SafeDefaults,
                VideoPromptPhrases = VideoPromptTemplatePhrases.OfficialDefaults,
                VideoModelCards = ModelSettingsCards.NormalizeVideo(_videoCards),
            });
            return;
        }
        if (CurrentSection == SettingsSectionKind.Hanhua)
        {
            Populate(BuildDraft() with
            {
                HanhuaPackRoot = "",
                HanhuaUseBundledEditors = LocalChatSettings.SafeDefaults.HanhuaUseBundledEditors,
                HanhuaPythonExe = "",
                HanhuaMitRoot = "",
                HanhuaFillProfileId = "",
                HanhuaCloudConfig = "",
                HanhuaDefaultKind = LocalChatSettings.SafeDefaults.HanhuaDefaultKind,
                HanhuaEngine = LocalChatSettings.SafeDefaults.HanhuaEngine,
            });
            return;
        }
        if (CurrentSection == SettingsSectionKind.Reading)
        {
            ApplyReadingLayout(ReadingLayoutPreferences.SafeDefaults with { Workspaces = _readingLayout.Workspaces, SettingsSectionOrder = _readingLayout.SettingsSectionOrder }, raiseChanged: true);
            return;
        }
        if (CurrentSection == SettingsSectionKind.General)
        {
            var defaults = LocalChatSettings.ResetToDefaults();
            SelectStartupModel(defaults.StartupModel);
            SelectStartupPage(defaults.StartupPage);
            ModelExclusivityToggle.IsOn = defaults.EnforceTextVideoModelExclusivity;
            return;
        }
        var preservedVideo = BuildDraft();
        var reset = LocalChatSettings.ResetToDefaults() with
        {
            UseMemos = preservedVideo.UseMemos,
            SaveChatLogs = preservedVideo.SaveChatLogs,
            ContextSize = preservedVideo.ContextSize,
            GpuLayers = preservedVideo.GpuLayers,
            ParallelSlots = preservedVideo.ParallelSlots,
            ReasoningEnabled = preservedVideo.ReasoningEnabled,
            UseJinja = preservedVideo.UseJinja,
            ModelAlias = preservedVideo.ModelAlias,
            ModelPath = preservedVideo.ModelPath,
            Port = preservedVideo.Port,
            StartupTimeoutSeconds = preservedVideo.StartupTimeoutSeconds,
            AutoStartOnDemand = preservedVideo.AutoStartOnDemand,
            SelectedTextProfileId = preservedVideo.SelectedTextProfileId,
            HanhuaPackRoot = preservedVideo.HanhuaPackRoot,
            HanhuaUseBundledEditors = preservedVideo.HanhuaUseBundledEditors,
            HanhuaPythonExe = preservedVideo.HanhuaPythonExe,
            HanhuaMitRoot = preservedVideo.HanhuaMitRoot,
            HanhuaFillProfileId = preservedVideo.HanhuaFillProfileId,
            HanhuaCloudConfig = preservedVideo.HanhuaCloudConfig,
            HanhuaEngine = preservedVideo.HanhuaEngine,
            HanhuaDefaultKind = preservedVideo.HanhuaDefaultKind,
            SessionSortMode = preservedVideo.SessionSortMode,
            EnforceTextVideoModelExclusivity = preservedVideo.EnforceTextVideoModelExclusivity,
            StartupModel = preservedVideo.StartupModel,
            StartupPage = preservedVideo.StartupPage,
            SelectedVideoProfileId = preservedVideo.SelectedVideoProfileId,
            VideoGeneration = BuildDraft().VideoGeneration,
            VideoPromptPhrases = preservedVideo.VideoPromptPhrases,
            TextModelCards = preservedVideo.TextModelCards,
            VideoModelCards = preservedVideo.VideoModelCards,
        };
        if (SelectedTextProfile is { } profile)
        {
            var support = _textCards.TryGetValue(profile.Id, out var existing)
                ? existing.Support
                : TextModelSettingSupport.ForProfile(profile);
            _textCards[profile.Id] = TextModelSettingsCard.FromSettings(reset, profile).Normalized() with
            {
                Support = (support ?? TextModelSettingSupport.Unrestricted).Normalized(),
            };
        }
        Populate(reset);
    }

    private void CloseButton_Click(object sender, RoutedEventArgs e)
        => RequestClose();

    private void RequestClose()
    {
        if (_isClosing) return;
        if (!IsDirty())
        {
            CloseRequested?.Invoke(this, EventArgs.Empty);
            return;
        }

        // Avoid ContentDialog (known Microsoft.UI.Xaml native crash path). Use inline confirm.
        ShowDiscardConfirm();
        ValidationInfo.IsOpen = false;
    }

    private void KeepEditingButton_Click(object sender, RoutedEventArgs e)
        => HideDiscardConfirm();

    private void DiscardAndCloseButton_Click(object sender, RoutedEventArgs e)
    {
        HideDiscardConfirm();
        CloseRequested?.Invoke(this, EventArgs.Empty);
    }

    private void ShowDiscardConfirm()
    {
        FooterActionsBar.Opacity = 0;
        FooterActionsBar.IsHitTestVisible = false;
        DiscardConfirmBar.Height = double.NaN;
        DiscardConfirmBar.Opacity = 1;
        DiscardConfirmBar.IsHitTestVisible = true;
        KeepEditingButton.IsEnabled = true;
        DiscardAndCloseButton.IsEnabled = true;
        BringSettingsFeedbackIntoView(DiscardConfirmBar);
    }

    private void HideDiscardConfirm()
    {
        KeepEditingButton.IsEnabled = false;
        DiscardAndCloseButton.IsEnabled = false;
        DiscardConfirmBar.IsHitTestVisible = false;
        DiscardConfirmBar.Opacity = 0;
        DiscardConfirmBar.Height = 0;
        FooterActionsBar.Opacity = 1;
        FooterActionsBar.IsHitTestVisible = true;
    }

    private void BringSettingsFeedbackIntoView(FrameworkElement feedback)
    {
        ++_scrollRevision;
        SettingsContentScrollViewer.UpdateLayout();
        feedback.StartBringIntoView(new BringIntoViewOptions
        {
            AnimationDesired = false,
            VerticalAlignmentRatio = 0.35,
        });
        DispatcherQueue.TryEnqueue(() =>
        {
            SettingsContentScrollViewer.UpdateLayout();
            feedback.StartBringIntoView(new BringIntoViewOptions
            {
                AnimationDesired = false,
                VerticalAlignmentRatio = 0.35,
            });
        });
    }

    private bool ValidateProfileDrafts()
    {
        bool Invalid(bool video, string id, string error)
        {
            SettingsSectionSelector.SelectedItem = video ? VideoSettingsSectionItem : TextSettingsSectionItem;
            if (video) SelectVideoProfile(id);
            else SelectTextProfile(id);
            ResetSettingsScroll(0);
            SetModelOperationStatus(video, error, false);
            (video ? VideoProfileDisplayNameBox : TextProfileDisplayNameBox).Focus(FocusState.Programmatic);
            return false;
        }
        foreach (var text in _textProfiles!.Profiles)
        {
            if (string.IsNullOrWhiteSpace(text.DisplayName))
                return Invalid(false, text.Id, UiLanguage.Pick("请填写文本档案显示名。", "Enter a text profile name."));
            var problems = text.Service.Validate(checkFiles: false, _projectRoot);
            if (problems.Count > 0) return Invalid(false, text.Id, string.Join("；", problems));
        }
        foreach (var video in _videoProfiles!.Profiles)
        {
            if (string.IsNullOrWhiteSpace(video.DisplayName))
                return Invalid(true, video.Id, UiLanguage.Pick("请填写视频档案显示名。", "Enter a video profile name."));
            if (video.Id == _videoCardId) continue;
            var problems = video.Capabilities.ValidateDefinition().Concat(video.EffectiveMedia.ValidateDefinition())
                .Concat(video.EffectiveWorkflow.Validate()).ToList();
            if (problems.Count > 0) return Invalid(true, video.Id, string.Join("；", problems));
        }
        return true;
    }

    private void SaveButton_Click(object sender, RoutedEventArgs e)
    {
        HideDiscardConfirm();
        if (ChatApiDirty)
        {
            FocusChatApi();
            ChatApiStatus.Text = UiLanguage.Pick("请先点「保存并用于此对话」或「取消」，再保存其他设置。",
                "Choose Save and use in this chat or Cancel before saving other settings.");
            return;
        }
        if (ImageDefaultsDirty)
        {
            SettingsSectionSelector.SelectedItem = ImageSettingsSectionItem;
            ImageSettingsNotice.Text = UiLanguage.Pick("请先保存或撤销新稿默认值的修改，再保存其他设置。",
                "Save or undo the image defaults before saving other settings.");
            ImageSettingsNotice.Visibility = Visibility.Visible;
            return;
        }
        CaptureTextProfile();
        CaptureVideoProfile();
        if (!ValidateProfileDrafts()) return;
        var candidate = BuildDraft();
        var editedVideoProfile = _videoProfiles!.Resolve(candidate.SelectedVideoProfileId);
        var errors = candidate.Validate().ToList();
        // Another window may have added presets while the removal was still a settings draft.
        if (_openedVideos is not null && VideoPresetRemovalBlock(_openedVideos.Profiles.Select(p => p.Id)
                .Except(_videoProfiles.Profiles.Select(p => p.Id), StringComparer.Ordinal).ToArray()) is { } blocked)
            errors.Add(blocked);
        int priorErrors = errors.Count;
        if (string.IsNullOrWhiteSpace(editedVideoProfile.DisplayName)) errors.Add(UiLanguage.Pick("视频档案显示名称不能为空", "Video profile display name is required"));
        errors.AddRange(editedVideoProfile.Capabilities.ValidateDefinition());
        errors.AddRange(editedVideoProfile.EffectiveMedia.ValidateDefinition());
        errors.AddRange(editedVideoProfile.EffectiveWorkflow.Validate());
        bool invalidProfile = errors.Count > priorErrors;
        errors.AddRange(editedVideoProfile.Capabilities.Validate(candidate.VideoGeneration));
        ProfileValidationInfo.IsOpen = false;
        if (invalidProfile)
        {
            SettingsSectionSelector.SelectedItem = VideoSettingsSectionItem;
            VideoProfileParametersExpander.IsExpanded = true;
            ValidationInfo.IsOpen = false;
            ProfileValidationInfo.Message = string.Join("；", errors.Distinct());
            ProfileValidationInfo.IsOpen = true;
            // A visible notice alone does not bring the first field below it on screen.
            // Anchor to the expander header, which stays put while its content opens.
            SettingsContentScrollViewer.UpdateLayout();
            var top = VideoProfileParametersExpander.TransformToVisual(SettingsContentScrollViewer)
                .TransformPoint(default).Y;
            ResetSettingsScroll(Math.Max(0, SettingsContentScrollViewer.VerticalOffset + top - 12));
            return;
        }
        if (errors.Count > 0)
        {
            ValidationInfo.Message = string.Join("；", errors);
            ValidationInfo.IsOpen = true;
            BringSettingsFeedbackIntoView(ValidationInfo);
            return;
        }
        SaveRequested?.Invoke(this, new SettingsSaveRequestedEventArgs(candidate, editedVideoProfile, BuildEditedHanhuaFillProfile(), _textProfiles!, _videoProfiles!));
    }

    /// <summary>
    /// Advances the dirty-state baseline only after the owner has completed its
    /// persistence and runtime transaction. The supplied snapshot deliberately
    /// remains the baseline if the user continued editing during that await.
    /// </summary>
    public void ConfirmSaved(
        LocalChatSettings saved,
        VideoModelProfile savedVideoProfile,
        TextModelProfile? savedHanhuaFillProfile)
    {
        _original = saved;
        _openedDraft = saved;
        _openedTexts = _textProfiles;
        _openedVideos = _videoProfiles;
        _openedVideoProfile = savedVideoProfile;
        _openedHanhuaFillProfile = savedHanhuaFillProfile;
    }

    public void SetSaving(bool saving)
    {
        IsEnabled = !saving;
        IsHitTestVisible = !saving;
        if (saving)
        {
            ValidationInfo.IsOpen = false;
            SaveScopeHint.Text = UiLanguage.Pick("正在保存…", "Saving…");
            ToolTipService.SetToolTip(SaveScopeHint, SaveScopeHint.Text);
            AutomationProperties.SetName(SaveScopeHint, SaveScopeHint.Text);
        }
        else QueueSaveHint();
    }

    private string? _readingSaveError;

    internal void SetReadingSaveError(string? message)
    {
        if (!_contentReady) return;
        if (message is not null) ShowSaveFailure(message);
        else if (_readingSaveError is not null && ValidationInfo.Message == _readingSaveError)
            ValidationInfo.IsOpen = false;
        _readingSaveError = message;
    }

    public void ShowSaveFailure(string message)
    {
        ValidationInfo.Message = message;
        ValidationInfo.IsOpen = true;
        BringSettingsFeedbackIntoView(ValidationInfo);
    }

    private void OpenLogsButton_Click(object sender, RoutedEventArgs e)
        => OpenLogsRequested?.Invoke(this, EventArgs.Empty);

    private async void OpenVideoOutputDirectory_Click(object sender, RoutedEventArgs e)
    {
        if (SelectedVideoProfile is not { } profile) return;
        string message;
        try
        {
            var folder = await Windows.Storage.StorageFolder.GetFolderFromPathAsync(profile.Service.OutputDirectory);
            message = await Windows.System.Launcher.LaunchFolderAsync(folder)
                ? UiLanguage.Pick("已打开视频输出目录。", "Opened the video output folder.")
                : UiLanguage.Pick("Windows 未能打开此目录。", "Windows could not open this folder.");
        }
        catch (Exception error) when (error is FileNotFoundException or DirectoryNotFoundException)
        {
            message = UiLanguage.Pick("此档案的输出目录尚不存在。", "This profile's output folder does not exist yet.");
        }
        catch (Exception error)
        {
            message = UiLanguage.Pick($"无法打开视频输出目录：{error.Message}", $"Could not open the video output folder: {error.Message}");
        }
        if (SelectedVideoProfile != profile) return;
        VideoOutputDirectoryFeedback.Text = message;
        VideoOutputDirectoryFeedback.Visibility = Visibility.Visible;
    }

    private static int Whole(NumberBox box) => SettingsNumberInput.Whole(box.Text, box.Value);

    private void LanguagePicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_contentReady || sender is not ComboBox { SelectedItem: ComboBoxItem { Tag: string language } } picker) return;
        try
        {
            UiLanguage.Save(language);
            ApplyNavigationPreferenceLanguage();
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or InvalidOperationException)
        {
            picker.SelectedIndex = UiLanguage.Selected == UiLanguage.English ? 1 : 0;
            ShowSaveFailure(UiLanguage.Pick("无法保存界面语言。", "Could not save the interface language.") + " " + error.Message);
        }
    }

    private static double Decimal(NumberBox box) => SettingsNumberInput.Decimal(box.Text, box.Value);

    private static void EnsureTaggedItem(ComboBox box, string value)
    {
        if (box.Items.OfType<ComboBoxItem>().All(item =>
                !string.Equals(item.Tag as string, value, StringComparison.OrdinalIgnoreCase)))
        {
            box.Items.Add(new ComboBoxItem { Content = value, Tag = value });
        }
        SelectTaggedItem(box, value);
    }
}
