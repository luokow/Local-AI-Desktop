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

public sealed class SettingsSaveRequestedEventArgs(
    LocalChatSettings settings,
    VideoModelProfile editedVideoProfile,
    TextModelProfile? editedHanhuaFillProfile = null) : EventArgs
{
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
    private readonly Dictionary<TextBlock, double> _textScaleBaselines = [];
    private readonly Dictionary<Control, double> _controlScaleBaselines = [];
    private readonly Dictionary<string, TextBox> _phraseBoxes = new(StringComparer.Ordinal);

    private bool _contentReady;
    private string? _pendingTextStatus;
    private string? _pendingVideoStatus;
    private bool _pendingModelBusy;

    public RuntimeSettingsPanel() => InitializeComponent();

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
        nameof(AppearanceSettingsSection), nameof(StarterSettingsSection)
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
        SyncCompactSettingsPagePicker();
        ConfigureTemperatureBox();
        ConfigurePenaltyBoxes();
        ConfigureIntegerBoxes();
        _contentReady = true;
        SetReadingLayout(_readingLayout);
        if (PanelShell.IsLoaded) InitializeLoadedForm();
        else PanelShell.Loaded += (_, _) => InitializeLoadedForm();
        VideoProfileParametersExpander.Expanding += (_, _) => AttachNumberBoxEditDisplay();
        GenerationSettingsExpander.RegisterPropertyChangedCallback(
            SettingsExpander.IsExpandedProperty,
            (_, _) =>
            {
                if (!GenerationSettingsExpander.IsExpanded) return;
                AttachNumberBoxEditDisplay();
                DispatcherQueue.TryEnqueue(
                    Microsoft.UI.Dispatching.DispatcherQueuePriority.Low,
                    AttachNumberBoxEditDisplay);
            });
        EnsurePhraseEditors();
        if (_pendingTextStatus is not null) SetModelOperationStatus(false, _pendingTextStatus, _pendingModelBusy);
        if (_pendingVideoStatus is not null) SetModelOperationStatus(true, _pendingVideoStatus, _pendingModelBusy);
        _pendingTextStatus = _pendingVideoStatus = null;
    }

    private void InitializeLoadedForm()
    {
        EnsureCompositionReady();
        InitializeSettingsControls();
        ApplySettingsUiFontSize(_readingLayout.UiFontSize);
    }

    public event EventHandler<SettingsSaveRequestedEventArgs>? SaveRequested;
    public event EventHandler? CloseRequested;
    public event EventHandler? TextImportRequested;
    public event EventHandler? VideoImportRequested;
    public event EventHandler? ReleaseTextModelRequested;
    public event EventHandler? ReleaseVideoModelRequested;
    public event EventHandler? OpenLogsRequested;
    public event EventHandler<MemoryAndLogSettingsChangedEventArgs>? MemoryAndLogSettingsChanged;
    public event EventHandler<string>? HanhuaPathPickRequested;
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
        string section = SettingsSectionKind.Text)
    {
        EnsureSettingsContent();
        _isClosing = false;
        _textProfiles = textProfiles;
        _videoProfiles = videoProfiles;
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

    private void SectionWidthChanged(object sender, SizeChangedEventArgs e)
    {
        var compact = e.NewSize.Width < 500;
        TextSettingsSectionItem.Text = UiLanguage.Pick(compact ? "文本" : "文本模型", "Text models");
        VideoSettingsSectionItem.Text = UiLanguage.Pick(compact ? "视频" : "视频模型", "Video models");
        ReadingSettingsSectionItem.Text = UiLanguage.Pick(compact ? "阅读" : "阅读与布局", "Reading & layout");
        StarterSettingsSectionItem.Text = UiLanguage.Pick(compact ? "快捷" : "快捷模块", "Shortcuts");
        UpdateCompactSettingsPagePicker(e.NewSize.Width);
    }

    private void SettingsSectionSelector_SelectionChanged(SelectorBar sender, SelectorBarSelectionChangedEventArgs args)
    {
        if (!_contentReady) return;
        SyncCompactSettingsPagePicker();
        ApplySectionVisibility(CurrentSection);
    }

    private void CompactSettingsPagePicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_syncingCompactSettingsPagePicker
            || CompactSettingsPagePicker.SelectedItem is not ComboBoxItem { Tag: string selectorName })
            return;

        var item = SelectorItemForName(selectorName);
        if (item is null || SettingsSectionSelector.SelectedItem == item) return;
        SettingsSectionSelector.SelectedItem = item;
    }

    private void UpdateCompactSettingsPagePicker(double availableWidth)
    {
        // The compact Chinese labels still fit at this width. English needs a picker before the
        // seven full labels are clipped, which is the original narrow-window regression.
        var usePicker = UiLanguage.IsEnglish && availableWidth < 720;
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
        _ => null,
    };

    private string CurrentSection
        => SettingsSectionSelector.SelectedItem == GeneralSettingsSectionItem ? SettingsSectionKind.General
            : SettingsSectionSelector.SelectedItem == StarterSettingsSectionItem ? SettingsSectionKind.Starter
            : SettingsSectionSelector.SelectedItem == AppearanceSettingsSectionItem ? SettingsSectionKind.Appearance
            : SettingsSectionSelector.SelectedItem == ReadingSettingsSectionItem ? SettingsSectionKind.Reading
            : SettingsSectionSelector.SelectedItem == HanhuaSettingsSectionItem ? SettingsSectionKind.Hanhua
            : SettingsSectionSelector.SelectedItem == VideoSettingsSectionItem ? SettingsSectionKind.Video
            : SettingsSectionKind.Text;

    private void ApplySectionVisibility(string section)
    {
        if (GeneralSettingsSection is null || TextSettingsSection is null || TextSettingsAdvancedSection is null || VideoSettingsSection is null || HanhuaSettingsSection is null || ReadingSettingsSection is null || AppearanceSettingsSection is null || StarterSettingsSection is null)
            return;
        var kind = SettingsSectionKind.Normalize(section);
        GeneralSettingsSection.Visibility = kind == SettingsSectionKind.General ? Visibility.Visible : Visibility.Collapsed;
        TextSettingsSection.Visibility = kind == SettingsSectionKind.Text ? Visibility.Visible : Visibility.Collapsed;
        TextSettingsAdvancedSection.Visibility = kind == SettingsSectionKind.Text ? Visibility.Visible : Visibility.Collapsed;
        VideoSettingsSection.Visibility = kind == SettingsSectionKind.Video ? Visibility.Visible : Visibility.Collapsed;
        HanhuaSettingsSection.Visibility = kind == SettingsSectionKind.Hanhua ? Visibility.Visible : Visibility.Collapsed;
        ReadingSettingsSection.Visibility = kind == SettingsSectionKind.Reading ? Visibility.Visible : Visibility.Collapsed;
        AppearanceSettingsSection.Visibility = kind == SettingsSectionKind.Appearance ? Visibility.Visible : Visibility.Collapsed;
        StarterSettingsSection.Visibility = kind == SettingsSectionKind.Starter ? Visibility.Visible : Visibility.Collapsed;
        if (kind == SettingsSectionKind.Appearance) AppearanceSettingsSection.Refresh();
        if (kind == SettingsSectionKind.Starter) StarterSettingsSection.Refresh();
        if (FooterActionsBar is not null) FooterActionsBar.Visibility = kind is SettingsSectionKind.Reading or SettingsSectionKind.Appearance or SettingsSectionKind.Starter ? Visibility.Collapsed : Visibility.Visible;
        if (ResetSettingsButton is not null)
        {
            var general = kind == SettingsSectionKind.General;
            ResetSettingsButton.Content = UiLanguage.Pick(general ? "恢复启动默认值" : "恢复默认值",
                general ? "Restore startup defaults" : "Restore defaults");
            AutomationProperties.SetName(ResetSettingsButton, UiLanguage.Pick(general ? "恢复启动默认值" : "恢复默认值",
                general ? "Restore startup defaults" : "Restore defaults"));
        }
        if (VideoProfileParametersExpander is not null)
            VideoProfileParametersExpander.IsExpanded = kind == SettingsSectionKind.Video;
        ResetSettingsScroll();
        // Collapsed sections are not in the tree at startup, so their number boxes
        // never received the edit-display hook until the section is shown.
        AttachNumberBoxEditDisplay();
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () =>
        {
            InitializeSettingsControls();
            ApplySettingsUiFontSize(_readingLayout.UiFontSize);
        });
    }

    private void ResetSettingsScroll()
    {
        SettingsContentScrollViewer.UpdateLayout();
        SettingsContentScrollViewer.ChangeView(null, 0, null, true);
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () =>
        {
            SettingsContentScrollViewer.UpdateLayout();
            SettingsContentScrollViewer.ChangeView(null, 0, null, true);
        });
    }

    private void ConfigurePenaltyBoxes()
    {
        ConfigureDecimalBox(FrequencyPenaltyBox, PenaltyStep, fractionDigits: 2);
        ConfigureDecimalBox(PresencePenaltyBox, PenaltyStep, fractionDigits: 2);
        ConfigureDecimalBox(RepeatPenaltyBox, RepeatPenaltyStep, fractionDigits: 2);
        ConfigureDecimalBox(DryMultiplierBox, PenaltyStep, fractionDigits: 2);
    }

    private void AttachNumberBoxEditDisplay()
    {
        foreach (var box in EnumerateDescendants<NumberBox>(this))
            NumberBoxEditDisplay.Attach(box);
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
            HanhuaVisible = ShowHanhuaWorkspace.IsChecked == true
        } }, raiseChanged: true);
    }

    private void WorkspaceSendKey_Toggled(object sender, RoutedEventArgs e)
    {
        if (_populatingReadingLayout) return;
        ApplyReadingLayout(_readingLayout with { Workspaces = _readingLayout.Workspaces with {
            ChatCtrlEnter = ChatCtrlEnterSetting.IsOn,
            VideoCtrlEnter = VideoCtrlEnterSetting.IsOn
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
        => ApplyReadingLayout(ReadingLayoutPreferences.SafeDefaults with { Workspaces = _readingLayout.Workspaces }, raiseChanged: true);

    private void ApplyReadingLayout(ReadingLayoutPreferences preferences, bool raiseChanged)
    {
        var normalized = ReadingLayoutPreferences.WithDefaults(preferences);
        _readingLayout = normalized;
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
            WorkspaceRecentCount.Value = workspaces.RecentCount;
            ChatCtrlEnterSetting.IsOn = workspaces.ChatCtrlEnter;
            VideoCtrlEnterSetting.IsOn = workspaces.VideoCtrlEnter;
            CloseSettingsButton.IsEnabled = workspaces.Resolve(null) is not null;
            CompactDensityToggle.IsOn = normalized.CompactDensity;
            WrapCodeToggle.IsOn = normalized.WrapCode;
            WideSettingsToggle.IsOn = normalized.WideSettings;
            SelectTagged(ChatReadingWidthBox, normalized.ChatReadingWidth.ToString());
            SelectLayoutWorkspace(_layoutWorkspace);
            ApplySettingsColumnWidth(normalized.WideSettings);
            SettingsCardStack.Spacing = normalized.CompactDensity ? 8 : 16;
            SettingsPageColumn.RowSpacing = normalized.CompactDensity ? 10 : 14;
            // The 32-DIP caption safety row is structural in XAML. Compact density
            // only affects content rhythm below it, never title-bar clearance.
            SettingsPageColumn.Padding = normalized.CompactDensity ? new Thickness(24, 16, 24, 12) : new Thickness(36, 24, 36, 16);
            ApplySettingsUiFontSize(normalized.UiFontSize);
            ReadingLayoutStatusText.Text = normalized.ManualInputRatio is null
                ? UiLanguage.Pick("卡片高度自动调整", "Composer height adjusts automatically")
                : UiLanguage.Pick($"三页共用手动高度 {normalized.ManualInputRatio.Value:P0}",
                    $"Shared manual composer height {normalized.ManualInputRatio.Value:P0}");
        }
        finally
        {
            _populatingReadingLayout = false;
        }
        if (raiseChanged) ReadingLayoutChanged?.Invoke(normalized);
    }

    private static string NormalizeLayoutWorkspace(string? key)
        => key?.Trim().ToLowerInvariant() is "video" or "hanhua" or "settings" ? key.Trim().ToLowerInvariant() : "chat";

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

    private void ApplySettingsColumnWidth(bool wide)
    {
        var maximumWidth = wide ? double.PositiveInfinity : 1440d;
        SettingsPageColumn.MaxWidth = maximumWidth;
    }

    private void InitializeSettingsControls()
    {
        foreach (var element in EnumerateDescendants<FrameworkElement>(this))
        {
            if (element is NumberBox box) NumberBoxEditDisplay.Attach(box);
            if (element is TextBlock text) _textScaleBaselines.TryAdd(text, text.FontSize);
            if (element is Control control) _controlScaleBaselines.TryAdd(control, control.FontSize);
        }
    }

    private void ApplySettingsUiFontSize(int size)
    {
        if (_textScaleBaselines.Count == 0 && _controlScaleBaselines.Count == 0) return;
        var scale = size / 14d;
        foreach (var (text, baseline) in _textScaleBaselines) text.FontSize = Math.Max(11, baseline * scale);
        foreach (var (control, baseline) in _controlScaleBaselines) control.FontSize = Math.Max(11, baseline * scale);
    }

    private static IEnumerable<T> EnumerateDescendants<T>(DependencyObject root) where T : DependencyObject
    {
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
        _videoCardId = SelectedVideoProfile?.Id;
        if (_textCardId is not null && _textCards.TryGetValue(_textCardId, out var textCard))
            ApplyTextCard(textCard);
        UpdateTextProfileDetails();
        UpdateVideoProfileDetails();
        if (_videoCardId is not null && _videoCards.TryGetValue(_videoCardId, out var videoCard))
            ApplyVideoCard(videoCard);
        _populatingProfiles = false;
        AttachNumberBoxEditDisplay();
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
        HanhuaFillModelPathBox.Text = (HanhuaFillProfileBox.SelectedItem as TextModelProfile)?.Service.ModelPath ?? "";
    }

    private void HanhuaFillProfileBox_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_populatingProfiles) return;
        SyncHanhuaFillModelPath();
    }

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
        (video ? VideoModelOperationStatus : TextModelOperationStatus).Text = message;
        TextImportButton.IsEnabled = !busy;
        ReleaseTextModelButton.IsEnabled = !busy;
        VideoImportButton.IsEnabled = !busy;
        ReleaseVideoModelButton.IsEnabled = !busy;
    }

    public void RefreshTextProfiles(ModelProfileCatalog profiles, string selectedId)
    {
        _textProfiles = profiles;
        RememberTextCard();
        foreach (var profile in profiles.Profiles)
        {
            if (_textCards.ContainsKey(profile.Id)) continue;
            var seed = _textCardId is not null && _textCards.TryGetValue(_textCardId, out var current)
                ? current
                : TextModelSettingsCard.FromSettings(_original, profile);
            _textCards[profile.Id] = seed with { Support = TextModelSettingSupport.ForProfile(profile) };
        }
        _populatingProfiles = true;
        TextModelProfileBox.ItemsSource = profiles.Profiles;
        TextModelProfileBox.SelectedItem = profiles.Resolve(selectedId);
        _textCardId = selectedId;
        if (_textCards.TryGetValue(selectedId, out var card))
            ApplyTextCard(card);
        PopulateHanhuaFillProfile(_original.HanhuaFillProfileId);
        _populatingProfiles = false;
        UpdateTextProfileDetails();
        TextModelDownloadHelpButton.Visibility = Visibility.Collapsed;
    }

    public void ShowTextModelImport(string message)
    {
        TextModelDetailsExpander.IsExpanded = true;
        TextModelDownloadHelpButton.Visibility = Visibility.Visible;
        SetModelOperationStatus(false, message, busy: false);
        RequestImportButtonFocus(TextImportButton);
    }

    public void ShowVideoModelImport(string message)
    {
        VideoModelDetailsExpander.IsExpanded = true;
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

    public void RefreshVideoProfiles(VideoModelProfileCatalog profiles, string selectedId)
    {
        _videoProfiles = profiles;
        RememberVideoCard();
        foreach (var profile in profiles.Profiles)
        {
            if (_videoCards.ContainsKey(profile.Id)) continue;
            _videoCards[profile.Id] = _videoCardId is not null && _videoCards.TryGetValue(_videoCardId, out var current)
                ? current
                : (_original.VideoGeneration ?? VideoGenerationSettings.SafeDefaults).Normalized();
        }
        _populatingProfiles = true;
        VideoModelProfileBox.ItemsSource = profiles.Profiles;
        VideoModelProfileBox.SelectedItem = profiles.Resolve(selectedId);
        _videoCardId = selectedId;
        _populatingProfiles = false;
        ApplyVideoCapabilities();
        UpdateVideoProfileDetails();
        if (_videoCards.TryGetValue(selectedId, out var card))
            ApplyVideoCard(card);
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
        RememberTextCard();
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
        RememberVideoCard();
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
            $"保存后用于下一次视频生成。宽高 {capabilities.MinimumDimension}–{capabilities.MaximumDimension}，步进 {capabilities.DimensionStep}；时长 {capabilities.MinimumDurationSeconds}–{capabilities.MaximumDurationSeconds} 秒；步数 {capabilities.MinimumSteps}–{capabilities.MaximumSteps}。",
            $"Used for the next video. Dimensions {capabilities.MinimumDimension}–{capabilities.MaximumDimension}, step {capabilities.DimensionStep}; duration {capabilities.MinimumDurationSeconds}–{capabilities.MaximumDurationSeconds} seconds; steps {capabilities.MinimumSteps}–{capabilities.MaximumSteps}.");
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
            HanhuaPythonExe = LocalChatSettings.CoalesceHanhuaPath(HanhuaPythonExeBox.Text),
            HanhuaMitRoot = LocalChatSettings.CoalesceHanhuaPath(HanhuaMitRootBox.Text),
            HanhuaFillProfileId = (HanhuaFillProfileBox.SelectedItem as TextModelProfile)?.Id ?? "",
            HanhuaCloudConfig = LocalChatSettings.CoalesceHanhuaPath(HanhuaCloudConfigBox.Text),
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

    private VideoModelProfile BuildEditedVideoProfile()
    {
        var selected = SelectedVideoProfile ?? throw new InvalidOperationException(UiLanguage.Pick("请先选择视频模型档案。", "Choose a video model profile first."));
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
        var path = LocalChatSettings.CoalesceHanhuaPath(HanhuaFillModelPathBox.Text);
        if (string.IsNullOrWhiteSpace(path) || string.Equals(path, selected.Service.ModelPath, StringComparison.OrdinalIgnoreCase))
            return selected;
        return selected with { Service = selected.Service with { ModelPath = path } };
    }

    internal bool IsDirty()
        => !BuildDraft().IsSameAs(_openedDraft)
           || BuildEditedVideoProfile() != _openedVideoProfile
           || BuildEditedHanhuaFillProfile() != _openedHanhuaFillProfile;

    private static string PhraseEditorLabel(VideoPromptPhraseEditor editor)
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
                HanhuaPythonExe = "",
                HanhuaMitRoot = "",
                HanhuaFillProfileId = "",
                HanhuaCloudConfig = "",
            });
            return;
        }
        if (CurrentSection == SettingsSectionKind.Reading)
        {
            ApplyReadingLayout(ReadingLayoutPreferences.SafeDefaults with { Workspaces = _readingLayout.Workspaces }, raiseChanged: true);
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
            UseMemos = _original.UseMemos,
            SaveChatLogs = _original.SaveChatLogs,
            ContextSize = _original.ContextSize,
            GpuLayers = _original.GpuLayers,
            ParallelSlots = _original.ParallelSlots,
            ReasoningEnabled = _original.ReasoningEnabled,
            UseJinja = _original.UseJinja,
            ModelAlias = _original.ModelAlias,
            ModelPath = _original.ModelPath,
            Port = _original.Port,
            StartupTimeoutSeconds = _original.StartupTimeoutSeconds,
            AutoStartOnDemand = _original.AutoStartOnDemand,
            SelectedTextProfileId = _original.SelectedTextProfileId,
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

    private void SaveButton_Click(object sender, RoutedEventArgs e)
    {
        HideDiscardConfirm();
        var candidate = BuildDraft();
        var editedVideoProfile = BuildEditedVideoProfile();
        if (SelectedVideoProfile is { } selected
            && IsSemanticallySameVideoProfile(selected, editedVideoProfile))
            editedVideoProfile = selected;
        var errors = candidate.Validate().ToList();
        if (string.IsNullOrWhiteSpace(editedVideoProfile.DisplayName)) errors.Add(UiLanguage.Pick("视频档案显示名称不能为空", "Video profile display name is required"));
        errors.AddRange(editedVideoProfile.Capabilities.ValidateDefinition());
        errors.AddRange(editedVideoProfile.EffectiveMedia.ValidateDefinition());
        errors.AddRange(editedVideoProfile.EffectiveWorkflow.Validate());
        errors.AddRange(editedVideoProfile.Capabilities.Validate(candidate.VideoGeneration));
        if (errors.Count > 0)
        {
            ValidationInfo.Message = string.Join("；", errors);
            ValidationInfo.IsOpen = true;
            return;
        }
        SaveRequested?.Invoke(this, new SettingsSaveRequestedEventArgs(candidate, editedVideoProfile, BuildEditedHanhuaFillProfile()));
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
        _openedVideoProfile = savedVideoProfile;
        _openedHanhuaFillProfile = savedHanhuaFillProfile;
    }

    public void SetSaving(bool saving)
    {
        IsEnabled = !saving;
        IsHitTestVisible = !saving;
        if (saving) ValidationInfo.IsOpen = false;
    }

    public void ShowSaveFailure(string message)
    {
        ValidationInfo.Message = message;
        ValidationInfo.IsOpen = true;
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
