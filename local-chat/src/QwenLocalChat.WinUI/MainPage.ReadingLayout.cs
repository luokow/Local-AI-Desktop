using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private ReadingLayoutStore? _readingStore;
    private ReadingLayoutPreferences _reading = ReadingLayoutPreferences.SafeDefaults;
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
        SettingsPanel.SetReadingLayout(_reading);
        SaveReadingLayout();
    }

    private void LoadReadingLayout(AppPaths paths, Task<ReadingLayoutLoadResult>? pending)
    {
        _readingStore = new ReadingLayoutStore(Path.Combine(paths.LocalChatRoot, "data", "reading-layout.json"));
        var loaded = pending?.GetAwaiter().GetResult() ?? _readingStore.Load();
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
                UpdateStudioRecents();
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
        ApplyReadingLayout(preferences);
        SaveReadingLayout();
    }

    private void SaveReadingLayout()
    {
        try
        {
            _readingStore?.Save(_reading);
            foreach (var other in OtherEditors)
            {
                other._layoutSaveTimer.Stop();
                if (other._reading != _reading) other.ApplyReadingLayout(_reading);
            }
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            SetNotice(UiLanguage.Pick($"阅读布局保存失败：{error.Message}", $"Could not save reading layout: {error.Message}"), ErrorText);
        }
    }

    // Use only the two resizable rows: the header and footer stay accessible at every window size.
    private double ChatLayoutBudget => Math.Max(0, WorkspaceLayoutHost.ActualHeight
        - WorkspaceLayoutHost.RowDefinitions[0].ActualHeight - WorkspaceFooterRow.ActualHeight);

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
            ChatInputResizeHost.ShowReset(TranscriptItems.Count > 0 || height.HasValue);
            VideoPanel?.SetSharedComposerHeight(height);
            HanhuaPanel?.SetSharedComposerHeight(height);
            UpdateChatComposerLayout();
            if (IsStudioHome) UpdateChatLandingLayout();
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
        var modelThreshold = (UiLanguage.IsEnglish ? 645 : 568) + Math.Max(0, _reading.UiFontSize - 14) * 14;
        var modelVisible = width >= modelThreshold;
        ChatComposerTools.Spacing = width >= modelThreshold + 160 ? 6 : 2;
        ComposerModelButton.Visibility = modelVisible ? Visibility.Visible : Visibility.Collapsed;
        // On a wide composer card the model can use its spare space; at the
        // compact threshold we keep the action controls protected.
        ComposerModelName.MaxWidth = modelVisible
            ? Math.Clamp(width - (UiLanguage.IsEnglish ? 600 : 570) - Math.Max(0, _reading.UiFontSize - 14) * 14, 112, 280)
            : 112;
        WorkspaceLayoutMetrics.ArrangeComposerActions(width, ChatComposerGrid, ChatComposerTools, ChatSubmitActions);
        var compactTools = width > 0 && width < 495;
        ChatAttachLabel.Visibility = ChatExpandLabel.Visibility = Visibility.Collapsed;
        ChatInstructionLabel.Visibility = compactTools ? Visibility.Collapsed : Visibility.Visible;
    }

    private void ResizeSharedComposer(double delta)
    {
        if (delta == 0) return;
        var current = SharedComposerHeight ?? Math.Max(SharedComposerMinimumHeight, ChatComposerHost.ActualHeight);
        SetSharedComposerHeight(current + delta);
    }
}
