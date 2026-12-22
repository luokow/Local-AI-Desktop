using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Hosting;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;
using Windows.System;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    // The video panel still owns typing, autosave and draft recovery. A draft
    // being written here must not cause the interface under the caret to move.
    private string? _writingOnHome;
    private string? _welcomeSession;
    private HanhuaKind _welcomeKind;
    private string? _welcomeHanhuaSession;
    private bool _loadingHome;
    private bool _choosingSource;
    private string? _lastScene;

    private void ConnectWelcome()
    {
        foreach (var (element, depth) in new (UIElement, float)[] { (ModePill, 18), (ChatComposerHost, 16), (StudioHomeCard, 16) })
        {
            element.Shadow = new ThemeShadow();
            element.Translation = new System.Numerics.Vector3(0, 0, depth);
        }
        StudioIntro.ConnectHomeEditor(() => OpenHomeEditor(StudioIntro, CurrentWorkspaceKey!));
        StudioResize.ResizeBy += ResizeSharedComposer;
        StudioResize.RestoreAutomatic += () => SetSharedComposerHeight(null);
        StudioHomeCard.SizeChanged += (_, _) => UpdateChatLandingLayout();
        StudioPrompt.PlaceholderText = UiLanguage.Pick("描述画面、镜头与声音…", "Describe the scene, camera and sound…");
        AutomationProperties.SetName(StudioPrompt, UiLanguage.Pick("视频描述", "Video description"));
        AutomationProperties.SetName(StudioResize, UiLanguage.Pick("调整输入区高度", "Adjust input height"));
        FirstFrameCaption.Text = UiLanguage.Pick("导入首帧", "Import first frame");
        AutomationProperties.SetName(ImportFirstFrame, FirstFrameCaption.Text);
        ToolTipService.SetToolTip(ImportFirstFrame, FirstFrameCaption.Text);
        var more = UiLanguage.Pick("更多操作", "More actions");
        AutomationProperties.SetName(StudioHomeMore, more);
        ToolTipService.SetToolTip(StudioHomeMore, more);
        EnterVideo.Content = UiLanguage.Pick("进入创作  →", "Open studio  →");
        EnterHanhua.Content = UiLanguage.Pick("选择目录  →", "Choose folder  →");
    }

    private bool IsStudioHome =>
        SelectedWorkspace == VideoModeItem && VideoPanel is not null
            && (_writingOnHome == VideoPanel.ActiveSession.Id || !VideoPanel.HasStudioWork)
        || SelectedWorkspace == HanhuaModeItem && HanhuaPanel is not null && !HanhuaPanel.HasStudioWork;

    private void ArrangeWelcome(bool home, bool video, double width, bool spacious)
    {
        StudioWelcome.Visibility = StudioHomeCard.Visibility = home ? Visibility.Visible : Visibility.Collapsed;
        VideoModeHost.Visibility = !home && video ? Visibility.Visible : Visibility.Collapsed;
        HanhuaModeHost.Visibility = !home && SelectedWorkspace == HanhuaModeItem ? Visibility.Visible : Visibility.Collapsed;
        if (!home) return;
        var id = video ? VideoPanel.ActiveSession.Id : HanhuaPanel.ActiveSession.Id;
        var key = (video ? "video:" : "hanhua:") + id;
        if (_welcomeSession != key)
        {
            _welcomeSession = key;
            _loadingHome = true;
            try
            {
                if (video) StudioPrompt.Text = VideoPanel.HomePrompt;
                else if (_welcomeHanhuaSession != id)
                {
                    _welcomeHanhuaSession = id;
                    _welcomeKind = HanhuaPanel.CurrentKind;
                }
            }
            finally { _loadingHome = false; }
        }
        StudioIntro.MaxWidth = StudioResize.MaxWidth = StudioHomeCard.MaxWidth = width;
        var manual = SharedComposerHeight;
        StudioHomeCard.MinHeight = spacious && !manual.HasValue ? 146 : 0;
        StudioHomeCard.Height = manual ?? Math.Max(spacious ? 146 : 0,
            WorkspaceLayoutMetrics.ComposerNaturalCardHeight(ChatComposerHost, ChatComposerGrid, width));
        StudioResize.ShowReset(manual.HasValue);
        StudioResize.Opacity = manual.HasValue ? 1 : .27;
        var compact = width < (UiLanguage.IsEnglish ? 520 : 424) + 12 * Math.Max(0, _reading.UiFontSize-14);
        FirstFrameCaption.Visibility = compact ? Visibility.Collapsed : Visibility.Visible;
        StudioPrompt.Visibility = ImportFirstFrame.Visibility = EnterVideo.Visibility =
            video ? Visibility.Visible : Visibility.Collapsed;
        StudioSourceKinds.Visibility = HomeFolderPicker.Visibility = EnterHanhua.Visibility =
            video ? Visibility.Collapsed : Visibility.Visible;
        if (!video)
        {
            var wideSourceKinds = !compact && width >= (UiLanguage.IsEnglish ? 760 : 700) + Math.Max(0, _reading.UiFontSize - 14) * 14;
            StudioSourceKinds.Width = wideSourceKinds ? Math.Clamp(width * 0.3, 240, 260) : double.NaN;
            // The 3-DIP padding on each side and the 3-DIP gap remain inside the track.
            SourceGame.Width = wideSourceKinds ? (StudioSourceKinds.Width - 9) / 2 : double.NaN;
            SourceImage.Width = wideSourceKinds ? (StudioSourceKinds.Width - 9) / 2 : double.NaN;
            bool spaciousGuide = StudioHomeCard.Height >= 202;
            FolderSymbol.Visibility = spaciousGuide ? Visibility.Visible : Visibility.Collapsed;
            InlineFolderSymbol.Visibility = spaciousGuide ? Visibility.Collapsed : Visibility.Visible;
            SourceGameSymbol.Visibility = SourceImageSymbol.Visibility = compact ? Visibility.Collapsed : Visibility.Visible;
            var image = _welcomeKind == HanhuaKind.Image;
            SourceGameText.Text = compact ? UiLanguage.Pick("游戏", "Game") : UiLanguage.Pick("游戏文本", "Game text");
            SourceImageText.Text = compact ? UiLanguage.Pick("图片", "Art") : UiLanguage.Pick("漫画图片", "Comic images");
            SourceHint.Text = image ? UiLanguage.Pick("点击这里选择漫画图片所在的文件夹", "Choose the folder containing your images.")
                                    : UiLanguage.Pick("点击这里选择游戏原文所在的文件夹", "Choose the folder containing the game.");
            AutomationProperties.SetName(HomeFolderPicker, SourceHint.Text);
            SourceImage.FontWeight = image ? Microsoft.UI.Text.FontWeights.SemiBold : Microsoft.UI.Text.FontWeights.Normal;
            SourceGame.FontWeight = image ? Microsoft.UI.Text.FontWeights.Normal : Microsoft.UI.Text.FontWeights.SemiBold;
            AutomationProperties.SetName(SourceGame, SourceGameText.Text);
            AutomationProperties.SetName(SourceImage, SourceImageText.Text);
            SourceImage.Background = (Brush)Application.Current.Resources[image ? "ChoiceSelectedBrush" : "TransparentBrush"];
            SourceGame.Background = (Brush)Application.Current.Resources[image ? "TransparentBrush" : "ChoiceSelectedBrush"];
            SourceImage.Foreground = (Brush)Application.Current.Resources[image ? "TextPrimaryBrush" : "TextSecondaryBrush"];
            SourceGame.Foreground = (Brush)Application.Current.Resources[image ? "TextSecondaryBrush" : "TextPrimaryBrush"];
            AutomationProperties.SetItemStatus(SourceGame, !image ? UiLanguage.Pick("已选择","Selected") : "");
            AutomationProperties.SetItemStatus(SourceImage, image ? UiLanguage.Pick("已选择","Selected") : "");
        }
    }

    private void StudioPrompt_Changed(object sender, TextChangedEventArgs args)
    {
        if (_loadingHome || _disposed || SelectedWorkspace != VideoModeItem || VideoPanel is null
            || StudioHomeCard.Visibility != Visibility.Visible) return;
        _writingOnHome = VideoPanel.ActiveSession.Id;
        VideoPanel.HomePrompt = StudioPrompt.Text;
    }

    private void StudioPrompt_PreviewKeyDown(object sender, KeyRoutedEventArgs args)
    {
        if (args.Key != VirtualKey.Enter || !ControlDown) return;
        args.Handled = true;
        EnterVideo_Click(EnterVideo, args);
    }

    private void EnterVideo_Click(object sender, RoutedEventArgs args)
    {
        if (SelectedWorkspace != VideoModeItem || _choosingSource) return;
        _writingOnHome = _welcomeSession = null;
        VideoPanel.BeginStudioDraft(StudioPrompt.Text);
        UpdateChatLandingLayout();
    }

    private void HomeKind_Click(object sender, RoutedEventArgs args)
    {
        _welcomeKind = ReferenceEquals(sender, SourceImage) ? HanhuaKind.Image : HanhuaKind.Game;
        UpdateChatLandingLayout();
    }

    private async void EnterHanhua_Click(object sender, RoutedEventArgs args) => await PickStudioSourceAsync(false);
    private async void ImportFirstFrame_Click(object sender, RoutedEventArgs args) => await PickStudioSourceAsync(true);

    private async Task PickStudioSourceAsync(bool video, bool single = false)
    {
        if (_choosingSource) return;
        _choosingSource = true;
        try
        {
            bool chosen = video ? await VideoPanel.BeginStudioImageAsync()
                                : single ? await HanhuaPanel.BeginStudioSingleImageAsync()
                                         : await HanhuaPanel.BeginStudioSourceAsync(_welcomeKind);
            if (!chosen || _disposed) return;
            if (video) _writingOnHome = null;
            else _welcomeHanhuaSession = null;
            _welcomeSession = null;
            UpdateChatLandingLayout();
        }
        finally { _choosingSource = false; }
    }

    private void StudioHomeMore_Click(object sender, RoutedEventArgs args)
    {
        var menu = new MenuFlyout();
        void Add(string title, string id, Action action)
        {
            var entry = new MenuFlyoutItem { Text = title };
            AutomationProperties.SetAutomationId(entry, id);
            entry.Click += (_, _) => DispatcherQueue.TryEnqueue(() => action());
            menu.Items.Add(entry);
        }
        var video = SelectedWorkspace == VideoModeItem;
        Add(video ? UiLanguage.Pick("新建视频","New video") : UiLanguage.Pick("新建汉化","New translation"),
            "StudioHomeNew", NewWorkspaceSession);
        Add(UiLanguage.Pick("历史记录", "History"), "StudioHomeHistory", () => ShowStudioHistory(StudioHomeMore));
        if (!video) Add(UiLanguage.Pick("选择单张图片…", "Choose an image…"), "StudioSingleImage",
            async () => await PickStudioSourceAsync(false, single: true));
        if (video && VideoPanel.Sessions.Count > 1)
            Add(UiLanguage.Pick("删除当前视频会话", "Delete this session"), "StudioHomeDelete",
                () => DeleteVideoSessionButton_Click(sender, args));
        else if (!video && HanhuaPanel.Sessions.Count > 1)
            Add(UiLanguage.Pick("删除当前汉化会话", "Delete this session"), "StudioHomeDelete",
                () => DeleteHanhuaSessionButton_Click(sender, args));
        menu.ShowAt(StudioHomeMore);
    }

    private void ShowStudioHistory(FrameworkElement target)
    {
        var menu = new MenuFlyout();
        void Populate<T>(ComboBox picker, string prefix)
        {
            foreach (var item in picker.Items.OfType<SessionPickerItem<T>>())
            {
                var action = new MenuFlyoutItem { Text = item.Title, MaxWidth = 370 };
                AutomationProperties.SetAutomationId(action, prefix + item.Id);
                action.Click += (_, _) =>
                {
                    if (picker == VideoSessionPicker && item.Id != VideoPanel.ActiveSession.Id) _writingOnHome = null;
                    picker.SelectedItem = item;
                    UpdateChatLandingLayout();
                };
                menu.Items.Add(action);
            }
        }
        if (SelectedWorkspace == VideoModeItem) Populate<VideoSession>(VideoSessionPicker, "BrowseVideo_");
        else Populate<HanhuaSession>(HanhuaSessionPicker, "BrowseHanhua_");
        menu.ShowAt(target);
    }

    private void UpdateStudioRecents()
    {
        var items = _recentItems.Where(item => !item.IsActive).Take(2).ToArray();
        RecentChatCaption.Text = RailHistoryTitle.Text;
        void Fill(int i, Button button, TextBlock title, TextBlock preview, FontIcon icon)
        {
            var item = items.ElementAtOrDefault(i);
            button.Tag = item;
            title.Text = item?.Title ?? "";
            preview.Text = (item?.Detail ?? item?.Summary ?? "").Trim().ReplaceLineEndings(" ");
            icon.Glyph = item?.Glyph ?? "\uE714";
            AutomationProperties.SetName(button,title.Text);
            ToolTipService.SetToolTip(button, item?.Title);
        }
        Fill(0,ResumeRecentChat,RecentChatTitle,RecentChatPreview,RecentGlyph);
        Fill(1,SecondRecentChat,SecondRecentTitle,SecondRecentPreview,SecondRecentGlyph);
    }

    private void AnimateScene(string scene)
    {
        var previous = _lastScene;
        _lastScene = scene;
        if (!IsLoaded || !MotionEnabled || previous is null || previous == scene) return;
        void Enter(UIElement item, double y)
        {
            if (item.Visibility != Visibility.Visible) return;
            SlideIn(item, 0, y);
            var compositor = ElementCompositionPreview.GetElementVisual(this).Compositor;
            var fade = compositor.CreateScalarKeyFrameAnimation();
            fade.Target = nameof(UIElement.Opacity);
            fade.InsertKeyFrame(0, 0);
            fade.InsertKeyFrame(1, 1, compositor.CreateCubicBezierEasingFunction(new(.18f,.55f), new(.28f,1)));
            fade.Duration = TimeSpan.FromMilliseconds(230);
            item.StartAnimation(fade);
        }
        if (scene == "video") Enter(VideoModeHost, 20);
        else if (scene == "hanhua") Enter(HanhuaModeHost, 20);
        else if (scene == "chat")
        {
            Enter(ChatContentHost, 15);
            Enter(ChatComposerHost, -Math.Min(190, WorkspaceLayoutHost.ActualHeight * .26));
        }
        else
        {
            Enter(StudioWelcome, -10);
            Enter(StudioHomeCard, 12);
            Enter(ChatContentHost, -10);
            Enter(ChatComposerHost, 12);
            Enter(LandingTools, 15);
        }
        if (!scene.EndsWith("-home",StringComparison.Ordinal)) Enter(WorkspaceSessionBar, -6);
    }
}
