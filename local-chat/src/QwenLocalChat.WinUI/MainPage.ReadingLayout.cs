using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private ReadingLayoutStore? _readingStore;
    private ReadingLayoutPreferences _reading = ReadingLayoutPreferences.SafeDefaults;
    // Dragging and inline reading tools preview changes before the timer writes them.
    private ReadingLayoutPreferences _savedReading = ReadingLayoutPreferences.SafeDefaults;
    private event Action<ReadingLayoutPreferences>? ReadingPreviewRejected;
    private readonly DispatcherTimer _layoutSaveTimer = new() { Interval = TimeSpan.FromMilliseconds(220) };
    private bool _applyingSharedComposerHeight;

    private void ConnectWorkspacePreferences()
    {
        ConnectInlineEditors();
        ConnectWorkspaceNavigation();
        _layoutSaveTimer.Tick += (_, _) => FlushLayoutSave();
        ChatInputResizeHost.ResizeBy += ResizeSharedComposer;
        ChatInputResizeHost.RestoreAutomatic += () => SetSharedComposerHeight(null);
    }

    private void RememberRatio(ReadingLayoutPreferences value)
    {
        _reading = value.Normalize();
        _layoutSaveTimer.Stop();
        _layoutSaveTimer.Start();
    }

    private void FlushLayoutSave()
    {
        if (!_layoutSaveTimer.IsEnabled) return;
        _layoutSaveTimer.Stop();
        if (TrySaveReadingLayout(_reading)) SettingsPanel.SetReadingLayout(_reading);
    }

    private void LoadReadingLayout(AppPaths paths, Task<StartupReading>? pending)
    {
        var (store, loaded) = pending?.GetAwaiter().GetResult() ?? StartupReading.Load(paths.LocalChatRoot);
        _readingStore = store;
        _savedReading = loaded.Preferences;
        ApplyReadingLayout(loaded.Preferences);
        if (loaded.Warning is not null) SetNotice(loaded.Warning, WarningText);
    }

    private void ApplyReadingLayout(ReadingLayoutPreferences preferences)
    {
        var previousUiFontSize = _reading.UiFontSize;
        var previousWorkspaces = _reading.Workspaces;
        _reading = preferences.Normalize();
        ApplyWorkspaceNavigation();
        ((ReadingTypography)Application.Current.Resources["ReadingTypeScale"]).Apply(_reading);
        if (_moreShortcuts is not null && previousUiFontSize != _reading.UiFontSize)
            RefreshStarters();
        var width = _reading.ChatReadingWidth == 0 ? double.PositiveInfinity : _reading.ChatReadingWidth;
        ChatInputReadingColumn.MaxWidth = width;
        ChatSendKeyHint.Text = ChatInteractionPolicy.EnterHint(_reading.Workspaces.ChatCtrlEnter,
            UiLanguage.Pick("发送", "send"), UiLanguage.Pick("换行", "new line"));
        UpdateRailLayout();
        if (_shared.VideoProfiles is not null)
        {
            ApplyWorkspaceVisibility(CurrentWorkspaceKey);
            if (!previousWorkspaces.Equals(_reading.Workspaces))
            {
                RefreshSessionPicker();
                if (SelectedWorkspace != ChatModeItem) UpdateStudioRecents();
                // Crossing zero changes whether a personal image can be used
                // for inspiration. Keep the live editor and its pending save.
                if (IsImageHome && (previousWorkspaces.RecentCount == 0) != (_reading.Workspaces.RecentCount == 0))
                    RefreshCreativeContext(_images!.Active, _previewVersion);
            }
        }
        ChatComposerHost.Padding = WorkspaceLayoutMetrics.ComposerPadding(_reading.CompactDensity);
        VideoPanel?.ApplyReadingLayout(_reading);
        HanhuaPanel?.ApplyReadingLayout(_reading);
        SettingsPanel.SetReadingLayout(_reading);
        ApplySharedComposerHeight();
    }

    private void ReadingLayoutChanged(ReadingLayoutPreferences preferences)
    {
        if (preferences == _reading) return;
        _layoutSaveTimer.Stop();
        if (TrySaveReadingLayout(preferences)) ApplyReadingLayout(preferences);
    }

    private bool TrySaveReadingLayout(ReadingLayoutPreferences preferences)
    {
        if (_readingStore is null) return false;
        try
        {
            _readingStore.Save(preferences);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            // Do not let an unrelated later edit commit the rejected change.
            if (!_disposed)
            {
                ApplyReadingLayout(_savedReading);
                ReadingPreviewRejected?.Invoke(_savedReading);
                var message = UiLanguage.Pick($"阅读布局保存失败：{error.Message}", $"Could not save reading layout: {error.Message}");
                if (SettingsPanel.IsHitTestVisible) SettingsPanel.SetReadingSaveError(message);
                else SetNotice(message, ErrorText);
            }
            return false;
        }
        _savedReading = preferences;
        SettingsPanel.SetReadingSaveError(null);
        return true;
    }

    // Use only the two resizable rows: the header and footer stay accessible at every window size.
    private double ChatLayoutBudget => Math.Max(0, WorkspaceLayoutHost.ActualHeight
        // The hidden header can still report the height of the previous page during a switch.
        - (WorkspaceSessionBar.Visibility != Visibility.Visible || ShowingImages ? 0 : WorkspaceLayoutHost.RowDefinitions[0].ActualHeight)
        - WorkspaceFooterRow.ActualHeight - ModelFooterRow.ActualHeight);

    // All three cards fill this column at the narrow breakpoint. A collapsed
    // chat card can still report the previous width when another page resizes.
    private double SharedComposerMinimumHeight =>
        WorkspaceLayoutMetrics.ComposerNaturalCardHeight(
            ChatComposerHost, ChatComposerGrid, WorkspaceLayoutHost.ActualWidth);

    private double SharedComposerMaximumHeight => Math.Max(
        SharedComposerMinimumHeight,
        ChatLayoutBudget - WorkspaceLayoutMetrics.MinimumLandingContentHeight
        - WorkspaceLayoutMetrics.MinimumLandingTailHeight);

    private double? SharedComposerHeight
    {
        get
        {
            if (_reading.ManualInputRatio is not { } ratio || ChatLayoutBudget <= 0) return null;
            return Math.Clamp(ChatLayoutBudget * ratio, SharedComposerMinimumHeight, SharedComposerMaximumHeight);
        }
    }

    private void SetSharedComposerHeight(double? height)
    {
        if (_applyingSharedComposerHeight) return;
        if (height is null)
        {
            ReadingLayoutChanged(_reading with { ManualInputRatio = null });
            return;
        }

        if (ChatLayoutBudget <= 0) return;
        var ratio = Math.Clamp(height.Value / ChatLayoutBudget,
            ReadingLayoutPreferences.MinimumManualInputRatio,
            ReadingLayoutPreferences.MaximumManualInputRatio);
        RememberRatio(_reading with { ManualInputRatio = ratio });
        ApplySharedComposerHeight();
    }

    private void ApplySharedComposerHeight()
    {
        if (_applyingSharedComposerHeight) return;
        _applyingSharedComposerHeight = true;
        try
        {
            var height = SharedComposerHeight;
            ChatInputResizeHost.ShowReset(TranscriptItems.Count > 0 || IsChatDraftDetails || height.HasValue);
            VideoPanel?.SetSharedComposerHeight(height);
            HanhuaPanel?.SetSharedComposerHeight(height);
            if (ShowingImages) ArrangeImageComposer();
            UpdateChatComposerLayout();
            if (IsStudioHome || IsImageHome) UpdateChatLandingLayout();
        }
        finally
        {
            _applyingSharedComposerHeight = false;
        }
    }

    private double ChatComposerChromeHeight()
    {
        double attachments = ChatAttachmentsHost.Visibility == Visibility.Visible
            ? ChatAttachmentsHost.ActualHeight + ChatAttachmentsHost.Margin.Top + ChatAttachmentsHost.Margin.Bottom : 0;
        var card = ChatComposerHost;
        return card.Padding.Top + card.Padding.Bottom
            + card.BorderThickness.Top + card.BorderThickness.Bottom + ChatComposerGrid.RowSpacing
            + Math.Max(ChatSubmitActions.ActualHeight, ChatComposerTools.ActualHeight)
            + (WorkspaceLayoutMetrics.StackComposerActions(card.ActualWidth) ? ChatComposerGrid.RowSpacing + ChatComposerTools.ActualHeight : 0)
            + attachments;
    }

    private void UpdateChatComposerLayout()
    {
        if (InputBox is null || ChatComposerHost.Visibility != Visibility.Visible) return;
        UpdateChatComposerToolOverflow();
        UpdateChatLandingLayout();
        if (SharedComposerHeight is not { } composerHeight)
        {
            ChatComposerHost.ClearValue(FrameworkElement.HeightProperty);
            InputBox.MaxHeight = ComposerHeightPolicy.LargeMaximumHeight;
            ComposerTextBoxLayout.Apply(InputBox, ActualHeight);
            // Use the spare room already reserved by the card. Short drafts
            // must accept a click below the first line, outside the tool row.
            if (ChatSubmitActions.ActualHeight > 0 && ChatAttachmentsHost.Visibility != Visibility.Visible)
                InputBox.Height = Math.Max(InputBox.Height, Math.Floor(ChatComposerHost.MinHeight - ChatComposerChromeHeight()));
            return;
        }

        double chrome = ChatComposerChromeHeight();
        double minimum = Math.Max(InputBox.MinHeight, Math.Ceiling(InputBox.FontSize * 1.6) + InputBox.Padding.Top + InputBox.Padding.Bottom);
        ChatComposerHost.Height = composerHeight;
        double editorHeight = Math.Max(minimum, composerHeight - chrome);
        InputBox.MaxHeight = double.PositiveInfinity;
        InputBox.Height = editorHeight;
        ScrollViewer.SetVerticalScrollBarVisibility(InputBox, ScrollBarVisibility.Auto);
    }

    private void UpdateChatComposerToolOverflow()
    {
        var width = ChatComposerHost.ActualWidth;
        ChatComposerTools.ColumnSpacing = width >= 790 ? 6 : 2;
        WorkspaceLayoutMetrics.ArrangeComposerActions(width, ChatComposerGrid, ChatComposerTools, ChatSubmitActions);
        var compactTools = width > 0 && width < 495;
        ChatAttachLabel.Visibility = ChatExpandLabel.Visibility = Visibility.Collapsed;
        ChatInstructionLabel.Visibility = compactTools ? Visibility.Collapsed : Visibility.Visible;
    }

    private static string ModelPickerHelp => UiLanguage.Pick("左键打开设置，右键切换或管理模型", "Click for settings, right-click to switch or manage models");

    private void ArrangeModelTools(bool chat, bool studioHome, double columnWidth)
    {
        var image = CurrentApiArea == WorkspaceKind.Image;
        var width = image ? ImageComposer?.ActualWidth ?? 0
            : Math.Min(WorkspaceLayoutHost.ActualWidth, chat || studioHome ? columnWidth : double.PositiveInfinity);
        var extra = Math.Max(0, _reading.UiFontSize - 14);
        var fits = width >= (UiLanguage.IsEnglish ? 780 : 680) + extra * 16;
        var inline = chat && fits;
        var studioInline = studioHome && fits && (SelectedWorkspace == VideoModeItem || SelectedWorkspace == HanhuaModeItem);
        // The image surface is lazy-loaded, so use the footer until its grid is measured.
        var imageSlot = image && fits ? ImageModelSlot : null;
        var slot = inline ? ChatModelSlot : studioInline ? StudioModelSlot
            : imageSlot ?? WorkspaceModelFooter;
        if (WorkspaceModelsHost.Parent is Grid old && old != slot)
        {
            old.Children.Remove(WorkspaceModelsHost);
            slot.Children.Add(WorkspaceModelsHost);
        }
        ChatModelSlot.Visibility = inline ? Visibility.Visible : Visibility.Collapsed;
        // On the compact landing pages the same space below recents keeps
        // the art and editor stationary, even on pages without a local action.
        StudioModelSlot.Visibility = studioInline ? Visibility.Visible : Visibility.Collapsed;
        if (ImageModelSlot != null)
            ImageModelSlot.Visibility = ImageNext.Visibility = imageSlot != null ? Visibility.Visible : Visibility.Collapsed;
        var footer = slot == WorkspaceModelFooter;
        WorkspaceModelFooter.Visibility = footer ? Visibility.Visible : Visibility.Collapsed;
        var video = studioHome && SelectedWorkspace == VideoModeItem;
        ImageCompactParameters.Visibility = image && footer ? Visibility.Visible : Visibility.Collapsed;
        VideoCompactParameters.Visibility = video && footer ? Visibility.Visible : Visibility.Collapsed;
        // Keep both generation cards' sliders in place when the summary moves below.
        VideoHomeParameters.Visibility = video ? Visibility.Visible : Visibility.Collapsed;
        VideoHomeNext.Visibility = video && !footer ? Visibility.Visible : Visibility.Collapsed;
        WorkspaceModelFooter.MaxWidth = image || chat || studioHome ? Math.Max(1, width) : double.PositiveInfinity;

        // Each inline grid reserves the actual tool and submit widths before the model.
        // Leave room for a clickable parameter summary below both generation cards.
        WorkspaceModelsHost.MaxWidth = !footer ? double.PositiveInfinity
            : image || video ? Math.Max(128, width * .52) : Math.Max(1, width);
        RefreshModelSignal();
    }

    private static string CloudModelHelp => UiLanguage.Pick("开始任务时连接云端，无需启动本机模型。点击打开汉化设置。",
        "Connects to the cloud when the task starts. No local model needed. Click for localization settings.");

    private void ResizeSharedComposer(double delta)
    {
        if (delta == 0) return;
        var current = SharedComposerHeight ?? Math.Max(SharedComposerMinimumHeight,
            ShowingImages ? ImageComposer.ActualHeight : ChatComposerHost.ActualHeight);
        SetSharedComposerHeight(current + delta);
    }
}
