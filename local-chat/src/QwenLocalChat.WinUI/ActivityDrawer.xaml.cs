using System.Collections.ObjectModel;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using System.Numerics;
using Windows.System;

namespace QwenLocalChat_WinUI;

public sealed record class ActivityDrawerItem
{
    public required string Workspace { get; init; }
    public required string SessionId { get; init; }
    public required string Title { get; init; }
    public required string Detail { get; init; }
    public required string Glyph { get; init; }
    /// <summary>Stable probe and accessibility identity; never derived from a display title.</summary>
    public required string AutomationId { get; init; }
    public required string AutomationName { get; init; }
    /// <summary>Visible transcript row when this is a full-text chat search hit.</summary>
    public int TranscriptIndex { get; init; } = -1;
    public string? ReplyText { get; init; }
    public Visibility ClipVisibility => string.IsNullOrWhiteSpace(ReplyText) ? Visibility.Collapsed : Visibility.Visible;
}

public sealed class ActivityDrawerClip
{
    public required string Id { get; init; }
    public required string SessionId { get; init; }
    public required string Text { get; init; }
    public required string Preview { get; init; }
    public string RestoreLabel => UiLanguage.Pick("放入草稿", "Use in draft");
    public string RemoveLabel => UiLanguage.Pick("移除摘录", "Remove clip");
    public string CopyLabel => UiLanguage.Pick("复制摘录", "Copy clip");
}

public enum ActivityDrawerView { Search, Tasks, Clips }

public sealed partial class ActivityDrawer : UserControl
{
    private readonly ObservableCollection<ActivityDrawerItem> _items = [];
    private readonly ObservableCollection<ActivityDrawerClip> _clips = [];
    private int _closeAnimationVersion;
    private ActivityDrawerView _view;

    public event EventHandler? CloseRequested;
    public event EventHandler<string>? SearchChanged;
    public event EventHandler<ActivityDrawerItem>? ItemInvoked;
    public event EventHandler<ActivityDrawerItem>? ReplyClipRequested;
    public event EventHandler? SelectionClipRequested;
    public event EventHandler<ActivityDrawerClip>? ClipRestoreRequested;

    public event EventHandler<ActivityDrawerClip>? ClipRemoveRequested;

    private void RemoveClipButton_Click(object sender, RoutedEventArgs args)
    {
        if (sender is FrameworkElement { Tag: ActivityDrawerClip clip }) ClipRemoveRequested?.Invoke(this, clip);
    }

    internal void ArrangeForChat(bool docked)
    {
        DismissLayer.Visibility = docked ? Visibility.Collapsed : Visibility.Visible;
        Margin = docked ? new Thickness(0, -34, 12, 6) : new Thickness(0);
        DrawerRoot.TabFocusNavigation = docked ? KeyboardNavigationMode.Local : KeyboardNavigationMode.Cycle;
        Width = docked ? 278 : double.NaN;
        HorizontalAlignment = docked ? HorizontalAlignment.Right : HorizontalAlignment.Stretch;
        DrawerCard.MaxWidth = docked ? 252 : double.PositiveInfinity;
        DrawerCard.Padding = new Thickness(docked ? 12 : 16);
        DrawerCard.CornerRadius = new CornerRadius(docked ? 20 : 12);
    }

    public bool IsOpen => Visibility == Visibility.Visible;

    public ActivityDrawer()
    {
        InitializeComponent();
        ActivityList.ItemsSource = _items;
        ClipList.ItemsSource = _clips;
        UpdateLocalizedText();
    }

    public void UpdateLocalizedText()
    {
        DrawerTitle.Text = _view switch
        {
            ActivityDrawerView.Tasks => UiLanguage.Pick("任务中心", "Task center"),
            ActivityDrawerView.Clips => UiLanguage.Pick("摘录夹", "Excerpt tray"),
            _ => UiLanguage.Pick("搜索会话", "Search sessions")
        };
        DrawerHint.Text = _view switch
        {
            ActivityDrawerView.Tasks => UiLanguage.Pick("查看进行中、排队和已结束的任务", "Only real running, queued, or saved-result tasks are shown"),
            ActivityDrawerView.Clips => UiLanguage.Pick("仅本次打开有效，退出应用后清空。点选摘录可追加到当前草稿。", "Clips clear when the app closes. Select one to append it to this draft."),
            _ => UiLanguage.Pick("查标题、正文、状态、提示词或文件路径", "Find titles, messages, status, prompts or file paths")
        };
        SearchBox.PlaceholderText = UiLanguage.Pick("搜索标题、正文、提示或文件", "Search title, text, prompt, or file");
        ClipsTitle.Text = UiLanguage.Pick("本对话摘录", "This chat's excerpts");
        ClipsCountText.Text = _clips.Count == 0 ? string.Empty
            : UiLanguage.IsEnglish ? $"{_clips.Count} saved" : $"已收集 " + _clips.Count + " 条";
        ClipsCountText.Visibility = _clips.Count == 0 ? Visibility.Collapsed : Visibility.Visible;
        EmptyClipsLabel.Text = UiLanguage.Pick("尚未收进摘录。", "No excerpts collected yet.");
        ActivityEmptyLabel.Text = _view == ActivityDrawerView.Tasks
            ? UiLanguage.Pick("暂无正在运行、排队或已有结果的任务。", "No running, queued, or saved-result tasks.")
            : UiLanguage.Pick("没有匹配的会话。", "No matching sessions.");
        ToolTipService.SetToolTip(CloseButton, UiLanguage.Pick("关闭", "Close"));
        ToolTipService.SetToolTip(ClipSelectionButton, UiLanguage.Pick("临时摘录，退出后清空", "Clip until you exit"));
    }

    public void SetView(ActivityDrawerView view)
    {
        _view = view;
        SearchBox.Text = "";
        ClipSelectionButton.Visibility = view == ActivityDrawerView.Clips ? Visibility.Visible : Visibility.Collapsed;
        bool clips = view == ActivityDrawerView.Clips;
        ActivityContent.Visibility = clips ? Visibility.Collapsed : Visibility.Visible;
        ClipsContent.Visibility = clips ? Visibility.Visible : Visibility.Collapsed;
        SearchBox.Visibility = clips ? Visibility.Collapsed : Visibility.Visible;
        Grid.SetColumn(ClipSelectionButton, clips ? 0 : 1);
        Grid.SetColumnSpan(ClipSelectionButton, clips ? 2 : 1);
        UpdateLocalizedText();
    }

    public void SetEntries(IEnumerable<ActivityDrawerItem> items)
    {
        if (_view == ActivityDrawerView.Tasks)
            ActivityEmptyLabel.Text = string.IsNullOrWhiteSpace(SearchBox.Text)
                ? UiLanguage.Pick("暂无正在运行、排队或已有结果的任务。", "No running, queued, or saved-result tasks.")
                : UiLanguage.Pick("没有匹配的任务，换个关键词或清空搜索。", "No matching tasks. Try another term or clear the search.");
        var next = items.ToArray();
        if (_items.Count != 0 && next.Length == _items.Count &&
            next.Zip(_items).All(pair => pair.First.SessionId == pair.Second.SessionId && pair.First.Workspace == pair.Second.Workspace
                && pair.First.Title == pair.Second.Title && pair.First.Detail == pair.Second.Detail
                && pair.First.AutomationId == pair.Second.AutomationId && pair.First.ReplyText == pair.Second.ReplyText)) return;
        _items.Clear();
        foreach (var item in next) _items.Add(item);
        ActivityEmptyLabel.Visibility = _items.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
    }

    public void SetClips(IEnumerable<ActivityDrawerClip> clips)
    {
        _clips.Clear();
        foreach (var clip in clips) _clips.Add(clip);
        EmptyClipsLabel.Visibility = _clips.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
        ClipsCountText.Text = _clips.Count == 0 ? string.Empty
            : UiLanguage.IsEnglish ? $"{_clips.Count} saved" : $"已收集 {_clips.Count} 条";
        ClipsCountText.Visibility = _clips.Count == 0 ? Visibility.Collapsed : Visibility.Visible;
    }

    public void SetSelectionAvailable(bool available)
    {
        SearchRow.Visibility = _view != ActivityDrawerView.Clips || available ? Visibility.Visible : Visibility.Collapsed;
        ClipSelectionButton.IsEnabled = available;
    }

    public void Open(bool motion)
    {
        _closeAnimationVersion++;
        Visibility = Visibility.Visible;
        IsHitTestVisible = true;
        var visual = Microsoft.UI.Xaml.Hosting.ElementCompositionPreview.GetElementVisual(DrawerCard);
        visual.Opacity = motion ? 0 : 1;
        Microsoft.UI.Xaml.Hosting.ElementCompositionPreview.SetIsTranslationEnabled(DrawerCard, true);
        visual.StopAnimation("Translation");
        if (motion)
        {
            var easing = visual.Compositor.CreateCubicBezierEasingFunction(new(0.2f, 0), new(0.2f, 1));
            var opacity = visual.Compositor.CreateScalarKeyFrameAnimation();
            opacity.InsertKeyFrame(0, 0);
            opacity.InsertKeyFrame(1, 1, easing);
            opacity.Duration = TimeSpan.FromMilliseconds(160);
            visual.StartAnimation("Opacity", opacity);
            var offset = visual.Compositor.CreateVector3KeyFrameAnimation();
            offset.InsertKeyFrame(0, new Vector3(28, 0, 0));
            offset.InsertKeyFrame(1, Vector3.Zero, easing);
            offset.Duration = TimeSpan.FromMilliseconds(180);
            visual.StartAnimation("Translation", offset);
        }
        DispatcherQueue.TryEnqueue(() =>
        {
            if (_view == ActivityDrawerView.Clips) CloseButton.Focus(FocusState.Programmatic);
            else SearchBox.Focus(FocusState.Keyboard);
        });
    }

    public void Close(bool motion)
    {
        if (!IsOpen) return;
        var version = ++_closeAnimationVersion;
        if (!motion)
        {
            Visibility = Visibility.Collapsed;
            IsHitTestVisible = false;
            return;
        }
        var visual = Microsoft.UI.Xaml.Hosting.ElementCompositionPreview.GetElementVisual(DrawerCard);
        var animation = visual.Compositor.CreateScalarKeyFrameAnimation();
        animation.InsertKeyFrame(0, 1);
        animation.InsertKeyFrame(1, 0);
        animation.Duration = TimeSpan.FromMilliseconds(120);
        visual.StartAnimation("Opacity", animation);
        visual.Properties.InsertVector3("Translation", Vector3.Zero);
        var offset = visual.Compositor.CreateVector3KeyFrameAnimation();
        offset.InsertKeyFrame(0, Vector3.Zero);
        offset.InsertKeyFrame(1, new Vector3(20, 0, 0));
        offset.Duration = TimeSpan.FromMilliseconds(120);
        visual.StartAnimation("Translation", offset);
        _ = CloseAfterAnimationAsync(version);
    }

    private async Task CloseAfterAnimationAsync(int version)
    {
        await Task.Delay(120);
        if (version != _closeAnimationVersion || !IsOpen) return;
        DispatcherQueue.TryEnqueue(() =>
        {
            if (version != _closeAnimationVersion || !IsOpen) return;
            Visibility = Visibility.Collapsed;
            IsHitTestVisible = false;
        });
    }

    private void DrawerRoot_KeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key != VirtualKey.Escape) return;
        e.Handled = true;
        CloseRequested?.Invoke(this, EventArgs.Empty);
    }

    private void DismissLayer_PointerPressed(object sender, PointerRoutedEventArgs e)
        => CloseRequested?.Invoke(this, EventArgs.Empty);

    private void CloseButton_Click(object sender, RoutedEventArgs e) => CloseRequested?.Invoke(this, EventArgs.Empty);

    private void SearchBox_TextChanged(object sender, TextChangedEventArgs e)
        => SearchChanged?.Invoke(this, SearchBox.Text);

    private void SearchBox_KeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key != VirtualKey.Enter) return;
        e.Handled = true;
        if (_items.FirstOrDefault() is { } item) ItemInvoked?.Invoke(this, item);
    }

    private void ActivityList_ItemClick(object sender, ItemClickEventArgs e)
    {
        if (e.ClickedItem is ActivityDrawerItem item) ItemInvoked?.Invoke(this, item);
    }

    private void ActivityItemButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { Tag: ActivityDrawerItem item }) ItemInvoked?.Invoke(this, item);
    }

    private void ClipReplyButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { Tag: ActivityDrawerItem item }) ReplyClipRequested?.Invoke(this, item);
    }

    private void ClipSelectionButton_Click(object sender, RoutedEventArgs e) => SelectionClipRequested?.Invoke(this, EventArgs.Empty);

    private void ClipList_ItemClick(object sender, ItemClickEventArgs e)
    {
        if (e.ClickedItem is ActivityDrawerClip clip) ClipRestoreRequested?.Invoke(this, clip);
    }

    private void RestoreClipButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { Tag: ActivityDrawerClip clip }) ClipRestoreRequested?.Invoke(this, clip);
    }
}
