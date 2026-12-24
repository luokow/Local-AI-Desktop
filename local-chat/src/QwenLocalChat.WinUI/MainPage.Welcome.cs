using Microsoft.UI.Composition;
using System.Numerics;
using Windows.Foundation;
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
    private string? _lastScene, _pendingScene;
    private Rect _sceneCard;
    private Action? _finishScene;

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
            SourceGameText.Text = compact ? UiLanguage.Pick("游戏", "Game") : UiLanguage.Pick("游戏汉化", "Game translation");
            SourceImageText.Text = compact ? UiLanguage.Pick("图片", "Image") : UiLanguage.Pick("图片汉化", "Image translation");
            SourceHint.Text = image ? UiLanguage.Pick("点击这里选择图片所在的文件夹", "Choose the folder containing your images.")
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

    internal async Task<bool> PickStudioSourceAsync(bool video, bool single = false, HanhuaKind? kind = null)
    {
        if (_choosingSource) return false;
        _choosingSource = true;
        try
        {
            bool chosen = video ? await VideoPanel.BeginStudioImageAsync()
                                : single ? await HanhuaPanel.BeginStudioSingleImageAsync()
                                         : await HanhuaPanel.BeginStudioSourceAsync(kind ?? _welcomeKind);
            if (!chosen || _disposed) return false;
            if (video) _writingOnHome = null;
            else _welcomeHanhuaSession = null;
            _welcomeSession = null;
            UpdateChatLandingLayout();
            return true;
        }
        finally { _choosingSource = false; }
    }

    internal async Task<bool> PickStudioFramesAsync()
    {
        if (_choosingSource) return false;
        _choosingSource = true;
        try
        {
            if (!await VideoPanel.BeginStudioFirstLastFramesAsync() || _disposed) return false;
            _writingOnHome = _welcomeSession = null;
            UpdateChatLandingLayout();
            return true;
        }
        finally { _choosingSource = false; }
    }

    private void StudioHomeMore_Click(object sender, RoutedEventArgs args)
    {
        if (!StudioHomeMoreHasActions()) return;
        var menu = new MenuFlyout();
        void Add(string title, string id, Action action)
        {
            var entry = new MenuFlyoutItem { Text = title };
            AutomationProperties.SetAutomationId(entry, id);
            entry.Click += (_, _) => DispatcherQueue.TryEnqueue(() => action());
            menu.Items.Add(entry);
        }
        var video = SelectedWorkspace == VideoModeItem;
        if (ShowNewInHomeMenu)
            Add(video ? UiLanguage.Pick("新建视频","New video") : UiLanguage.Pick("新建汉化","New translation"),
                "StudioHomeNew", NewWorkspaceSession);
        if (ShowHistoryInHomeMenu)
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

    // Left/right rails own New even on the welcome page. The recent strip
    // already offers the full picker, unlike the filtered recent items in the rail.
    private bool ShowNewInHomeMenu => Across;
    private bool ShowHistoryInHomeMenu => RecentChatStrip.Visibility != Visibility.Visible;

    private bool StudioHomeMoreHasActions()
        => IsStudioHome && (ShowNewInHomeMenu || ShowHistoryInHomeMenu
            || SelectedWorkspace == HanhuaModeItem || VideoPanel.Sessions.Count > 1);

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

    // A one-turn conversation and a single-shot video often use their prompt
    // as the title. Use both lines for that text instead of repeating its start.
    private static void SetRecentText(TextBlock heading, TextBlock subheading,
        string title, string? summary, bool video = false)
    {
        var preview = (summary ?? "").Trim().ReplaceLineEndings(" ");
        var shared = preview.Length > 0 && (title == preview || title ==
            (video ? VideoSession.SuggestTitle(preview) : ConversationSession.ShortTitle(preview)));
        heading.Text = shared ? preview : title;
        heading.TextWrapping = shared ? TextWrapping.Wrap : TextWrapping.NoWrap;
        heading.MaxLines = shared ? 2 : 1;
        subheading.Text = shared ? "" : preview;
        subheading.Visibility = subheading.Text.Length == 0 ? Visibility.Collapsed : Visibility.Visible;
    }

    private void UpdateStudioRecents()
    {
        var items = _recentItems.Where(item => !item.IsActive).Take(2).ToArray();
        RecentChatCaption.Text = RailHistoryTitle.Text;
        void Fill(int i, Button button, TextBlock title, TextBlock preview, FontIcon icon)
        {
            var item = items.ElementAtOrDefault(i);
            button.Tag = item;
            SetRecentText(title, preview, item?.Title ?? "", item?.Detail ?? item?.Summary,
                video: item?.Workspace == RailHistoryWorkspace.Video);
            icon.Glyph = item?.Glyph ?? "\uE714";
            AutomationProperties.SetName(button,title.Text);
            ToolTipService.SetToolTip(button, item?.Title);
        }
        Fill(0,ResumeRecentChat,RecentChatTitle,RecentChatPreview,RecentGlyph);
        Fill(1,SecondRecentChat,SecondRecentTitle,SecondRecentPreview,SecondRecentGlyph);
    }

    private void AnimateScene(string scene)
    {
        // Several synchronous updates (clear, restore, rebind) may belong to
        // one navigation. Compare only layouts that reached the screen.
        if (scene != _lastScene || !_reading.InterfaceMotion) _finishScene?.Invoke();
        if (_pendingScene is null) WorkspaceLayoutHost.LayoutUpdated += SceneLayoutUpdated;
        _pendingScene = scene;
    }

    private void SceneLayoutUpdated(object? sender, object args)
    {
        WorkspaceLayoutHost.LayoutUpdated -= SceneLayoutUpdated;
        var scene = _pendingScene;
        _pendingScene = null;
        if (scene is null || _disposed) return;
        var previous = _lastScene;
        var source = _sceneCard;
        // On a studio task the home card is collapsed. Keep the visible work
        // area's bounds instead, so New can return from the action row.
        FrameworkElement card = scene switch
        {
            "chat" or "chat-home" => ChatComposerHost,
            "video" => VideoModeHost,
            "hanhua" => HanhuaModeHost,
            _ => StudioHomeCard
        };
        _lastScene = scene;
        _sceneCard = new Rect(card.ActualOffset.X, card.ActualOffset.Y, card.ActualWidth, card.ActualHeight);

        // Switching tabs moves just the navigation indicator. Only a change
        // between a home and its own task transforms the work surface.
        if (previous is null || scene == previous || !IsLoaded || !MotionEnabled) return;
        bool entering = previous == scene + "-home";
        if (!entering && scene != previous + "-home") return;
        _finishScene?.Invoke();
        var compositor = ElementCompositionPreview.GetElementVisual(this).Compositor;
        var ease = compositor.CreateCubicBezierEasingFunction(new(.26f,.04f), new(.24f,1));
        var duration = TimeSpan.FromMilliseconds(entering ? 420 : 340);
        var batch = compositor.CreateScopedBatch(CompositionBatchTypes.Animation);
        var animations = new List<(UIElement Item, KeyFrameAnimation Animation)>();
        void Play(UIElement item, KeyFrameAnimation animation)
        {
            // StopAnimation otherwise freezes the current presentation value.
            // A tab switch must leave shared controls at their real layout,
            // including still-transparent shortcuts and the editor's depth.
            animation.StopBehavior = AnimationStopBehavior.SetToFinalValue;
            animation.Duration = duration;
            animations.Add((item, animation));
            item.StartAnimation(animation);
        }
        void Appear(UIElement item, bool afterCard = false)
        {
            var opacity = compositor.CreateScalarKeyFrameAnimation();
            opacity.Target = nameof(UIElement.Opacity);
            opacity.InsertKeyFrame(0, afterCard ? 0 : .4f);
            if (afterCard) opacity.InsertKeyFrame(.64f, 0);
            opacity.InsertKeyFrame(1, 1, ease);
            Play(item, opacity);
        }
        void Move(UIElement item, float dy)
        {
            var move = compositor.CreateVector3KeyFrameAnimation();
            move.Target = nameof(UIElement.Translation);
            var rest = new Vector3(0, 0, item.Translation.Z);
            move.InsertKeyFrame(0, rest + new Vector3(0, dy, 0));
            move.InsertKeyFrame(1, rest, ease);
            Play(item, move);
        }
        Visual? studio = null;
        CompositionClip? previousClip = null;
        if (scene is "chat" or "chat-home" && source.Width > 0 && _sceneCard.Width > 0)
        {
            // Keep the live editor (including its caret, shadow and draft).
            // Never obtain the backing Visual of an elevated XAML control.
            var center = new Vector3((float)_sceneCard.Width / 2, (float)_sceneCard.Height / 2, 0);
            ChatComposerHost.CenterPoint = center;
            var scale = compositor.CreateVector3KeyFrameAnimation();
            scale.Target = nameof(UIElement.Scale);
            scale.InsertKeyFrame(0, new((float)(source.Width / _sceneCard.Width),
                (float)(source.Height / _sceneCard.Height), 1));
            scale.InsertKeyFrame(1, Vector3.One, ease);
            Play(ChatComposerHost, scale);
            Move(ChatComposerHost, (float)(source.Y - _sceneCard.Y + (source.Height - _sceneCard.Height) / 2));
            Move(ChatInputResizeHost, (float)(source.Y - _sceneCard.Y));
            if (entering)
            {
                Appear(ChatContentHost);
                Appear(ChatFooterHost, afterCard: true);
            }
        }
        else if (entering && source.Width > 0 && source.Height > 0)
        {
            // Reveal the actual studio outwards from the submitted card.
            // Only the boundary moves, so text and images stay undistorted.
            var host = scene == "video" ? VideoModeHost : HanhuaModeHost;
            studio = ElementCompositionPreview.GetElementVisual(host);
            previousClip = studio.Clip;
            var clip = compositor.CreateInsetClip();
            studio.Clip = clip;
            void OpenEdge(string edge, double inset)
            {
                var open = compositor.CreateScalarKeyFrameAnimation();
                open.Duration = duration;
                open.InsertKeyFrame(0, (float)Math.Max(0, inset));
                open.InsertKeyFrame(1, 0, ease);
                clip.StartAnimation(edge, open);
            }
            var origin = host.ActualOffset;
            OpenEdge(nameof(clip.LeftInset), source.Left - origin.X);
            OpenEdge(nameof(clip.TopInset), source.Top - origin.Y);
            OpenEdge(nameof(clip.RightInset), origin.X + host.ActualWidth - source.Right);
            OpenEdge(nameof(clip.BottomInset), origin.Y + host.ActualHeight - source.Bottom);
        }
        if (entering) Appear(WorkspaceSessionBar);
        else
        {
            Appear(LandingTools, afterCard: true);
            if (scene != "chat-home")
            {
                // Keep the card and grip together. Text and controls retain their
                // natural size even when returning from a full-width workspace.
                float dy = (float)Math.Max(0, source.Bottom - _sceneCard.Bottom);
                Move(StudioHomeCard, dy);
                Move(StudioResize, dy);
                Appear(StudioWelcome);
            }
        }
        // An interrupted transition must neither clip the next workspace nor
        // let an old completion callback reset a newer animation.
        void Finish()
        {
            if (_finishScene != Finish) return;
            _finishScene = null;
            foreach (var (item, animation) in animations) item.StopAnimation(animation);
            if (studio is not null) studio.Clip = previousClip;
        }
        _finishScene = Finish;
        batch.Completed += (_, _) => Finish();
        batch.End();
    }
}
