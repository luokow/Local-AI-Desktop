using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private ReadingLayoutStore? _readingStore;
    private ReadingLayoutPreferences _reading = ReadingLayoutPreferences.SafeDefaults;
    private readonly DispatcherTimer _layoutSaveTimer = new() { Interval = TimeSpan.FromMilliseconds(220) };

    private void ConnectWorkspacePreferences()
    {
        _layoutSaveTimer.Tick += (_, _) => FlushLayoutSave();
        ChatInputResizeHost.ResizeBy += ResizeChatInput;
        ChatInputResizeHost.RestoreAutomatic += () => ReadingLayoutChanged(_reading with { ManualInputRatio = null });
        VideoPanel.InputRatioChanged += ratio => RememberRatio(_reading with { VideoInputRatio = ratio });
        HanhuaPanel.InputRatioChanged += ratio => RememberRatio(_reading with { HanhuaInputRatio = ratio });
        VideoPanel.PreviewActualSizeChanged += value => ReadingLayoutChanged(_reading with { VideoPreviewActualSize = value });
        HanhuaPanel.LogWrapChanged += value => ReadingLayoutChanged(_reading with { LogWrap = value });
        HanhuaPanel.LogFollowChanged += value => ReadingLayoutChanged(_reading with { LogFollow = value });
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

    private void LoadReadingLayout(AppPaths paths)
    {
        _readingStore = new ReadingLayoutStore(Path.Combine(paths.LocalChatRoot, "data", "reading-layout.json"));
        var loaded = _readingStore.Load();
        ApplyReadingLayout(loaded.Preferences);
        if (loaded.Warning is not null) SetNotice(loaded.Warning, WarningText);
    }

    private void ApplyReadingLayout(ReadingLayoutPreferences preferences)
    {
        _reading = preferences.Normalize();
        ((ReadingTypography)Application.Current.Resources["ReadingTypeScale"]).Apply(_reading);
        var width = _reading.ChatReadingWidth == 0 ? double.PositiveInfinity : _reading.ChatReadingWidth;
        ChatTranscriptReadingColumn.MaxWidth = width;
        ChatInputReadingColumn.MaxWidth = width;
        ChatWideReadingItem.IsChecked = _reading.ChatReadingWidth == 0;
        AppStatusBadges.Visibility = _reading.ShowStatusBadges ? Visibility.Visible : Visibility.Collapsed;
        WorkspaceLayoutHost.Margin = _reading.CompactDensity ? new Thickness(16, 8, 16, 10) : new Thickness(24, 14, 24, 16);
        ChatComposerHost.Padding = _reading.CompactDensity ? new Thickness(10, 5, 10, 5) : new Thickness(12, 8, 12, 8);
        VideoPanel.ApplyReadingLayout(_reading);
        HanhuaPanel.ApplyReadingLayout(_reading);
        SettingsPanel.SetReadingLayout(_reading);
        UpdateChatComposerLayout();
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
        try { _readingStore?.Save(_reading); }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            SetNotice($"阅读布局保存失败：{error.Message}", ErrorText);
        }
    }

    // Use only the two resizable rows: the header and footer stay accessible at every window size.
    private double ChatLayoutBudget => Math.Max(0, WorkspaceLayoutHost.ActualHeight
        - WorkspaceLayoutHost.RowDefinitions[0].ActualHeight - WorkspaceLayoutHost.RowDefinitions[3].ActualHeight);

    private double ChatComposerChromeHeight()
    {
        double attachments = ChatAttachmentsHost.Visibility == Visibility.Visible
            ? ChatAttachmentsHost.ActualHeight + ChatAttachmentsHost.Margin.Top + ChatAttachmentsHost.Margin.Bottom : 0;
        var card = ChatComposerHost;
        return card.Margin.Top + card.Margin.Bottom + card.Padding.Top + card.Padding.Bottom
            + card.BorderThickness.Top + card.BorderThickness.Bottom + 4
            + Math.Max(ChatSubmitActions.ActualHeight, ChatComposerTools.ActualHeight) + attachments;
    }

    private void UpdateChatComposerLayout()
    {
        if (InputBox is null || ChatComposerHost.Visibility != Visibility.Visible) return;
        if (_reading.ManualInputRatio is not { } ratio || ChatLayoutBudget <= 0)
        {
            InputBox.MaxHeight = ComposerHeightPolicy.LargeMaximumHeight;
            ComposerTextBoxLayout.Apply(InputBox, ActualHeight);
            return;
        }

        double budget = ChatLayoutBudget;
        double chrome = ChatComposerChromeHeight();
        double minimum = Math.Max(InputBox.MinHeight, Math.Ceiling(InputBox.FontSize * 1.6) + InputBox.Padding.Top + InputBox.Padding.Bottom);
        double reserved = ChatInputResizeHost.ActualHeight + ChatTaskStatusSurface.ActualHeight + ChatTaskStatusSurface.Margin.Bottom + Math.Max(64, 2 * _reading.BodyFontSize);
        double editorHeight = Math.Clamp(budget * ratio - chrome, minimum, Math.Max(minimum, budget - reserved - chrome));
        InputBox.MaxHeight = double.PositiveInfinity;
        InputBox.Height = editorHeight;
        ScrollViewer.SetVerticalScrollBarVisibility(InputBox, ScrollBarVisibility.Auto);
    }

    private void ResizeChatInput(double delta)
    {
        if (ChatLayoutBudget <= 0 || delta == 0) return;
        var editorHeight = double.IsFinite(InputBox.Height) ? InputBox.Height : InputBox.ActualHeight;
        var height = editorHeight + ChatComposerChromeHeight() + delta;
        RememberRatio(_reading with { ManualInputRatio = height / ChatLayoutBudget });
        UpdateChatComposerLayout();
    }
}
