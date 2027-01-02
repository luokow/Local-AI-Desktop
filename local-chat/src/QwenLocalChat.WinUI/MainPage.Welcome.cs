using Microsoft.UI.Composition;
using System.Numerics;
using Windows.Foundation;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Hosting;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Input;
using QwenLocalChat.Core;
using Windows.System;
using Windows.UI.Core;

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

    private static void ElevateSurface(UIElement element, float depth)
    {
        element.Shadow = new ThemeShadow();
        element.Translation = new Vector3(0, 0, depth);
    }

    private void ConnectWelcome()
    {
        foreach (var (element, depth) in new (UIElement, float)[] { (ModePill, 18), (ChatComposerHost, 16), (StudioHomeCard, 16) })
        {
            ElevateSurface(element, depth);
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
        var expand = UiLanguage.Pick("展开编辑视频描述", "Expand video description");
        AutomationProperties.SetName(ExpandHomeVideoPrompt, expand);
        ToolTipService.SetToolTip(ExpandHomeVideoPrompt, expand);
        AutomationProperties.SetName(SourceGame, GameSourceLabel);
        AutomationProperties.SetName(SourceImage, PictureSourceLabel);
        ToolTipService.SetToolTip(SourceGame, GameSourceLabel);
        ToolTipService.SetToolTip(SourceImage, PictureSourceLabel);
        RefreshEntryLabels(AppearanceController.Current);
    }

    private void RefreshEntryLabels(AppearancePreferences preferences)
    {
        void Entry(Button button, string key)
        {
            var label = UiWorkspaceText.EntryLabel(key, preferences.ButtonTextFor(key));
            button.Content = label;
            AutomationProperties.SetName(button, label);
        }
        Entry(EnterVideo, "video");
        Entry(EnterHanhua, "hanhua");
        var videoHint = UiLanguage.Pick("Ctrl+Enter 进入创作，Enter 换行", "Ctrl+Enter opens the studio, Enter adds a new line");
        ToolTipService.SetToolTip(EnterVideo, $"{EnterVideo.Content}{Environment.NewLine}{videoHint}");
        AutomationProperties.SetHelpText(EnterVideo, videoHint);
        AutomationProperties.SetHelpText(StudioPrompt, videoHint);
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
                    var priorKind = _welcomeKind;
                    _welcomeKind = HanhuaPanel.CurrentKind;
                    if (priorKind != _welcomeKind) RefreshStarters();
                    RefreshHanhuaModelChrome();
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
        var extra = Math.Max(0, _reading.UiFontSize - 14);
        var compact = width < (UiLanguage.IsEnglish ? 520 : 424) + 12 * extra;
        FirstFrameCaption.Visibility = compact ? Visibility.Collapsed : Visibility.Visible;
        StudioPrompt.Visibility = ExpandHomeVideoPrompt.Visibility = VideoHomeTools.Visibility = EnterVideo.Visibility =
            video ? Visibility.Visible : Visibility.Collapsed;
        StudioSourceKinds.Visibility = FolderGuidance.Visibility = EnterHanhua.Visibility =
            video ? Visibility.Collapsed : Visibility.Visible;
        var padding = StudioHomeCard.Padding;
        var edge = StudioHomeCard.BorderThickness;
        StudioSourceTools.ColumnSpacing = StudioModelSlot.Visibility == Visibility.Collapsed ? 0 : 6;
        var entryInset = compact && extra > 0 ? 6 : 16;
        EnterVideo.Padding = EnterHanhua.Padding = new Thickness(entryInset, 0, entryInset, 0);
        var room = width - padding.Left - padding.Right - edge.Left - edge.Right
            - StudioHomeMore.Width - 3 * StudioActionRow.ColumnSpacing - StudioSourceTools.ColumnSpacing;
        if (StudioModelSlot.Visibility == Visibility.Visible) room -= 174 + 6 * extra;
        var limit = 200 + 4 * extra;
        if (video)
        {
            RefreshVideoHomeParameters();
            // In icon mode keep both 32-DIP targets and give the primary label the spare width.
            var toolInset = compact ? 4 : 9;
            ImportFirstFrame.Padding = VideoHomeParameters.Padding = new Thickness(toolInset, 0, toolInset, 0);
            room -= ExpandHomeVideoPrompt.Width + MeasuredWidth(ImportFirstFrame);
            if (VideoHomeNext.Visibility == Visibility.Collapsed)
                room -= MeasuredWidth(VideoHomeParameters) + VideoHomeTools.Spacing;
            EnterVideo.MaxWidth = Math.Clamp(room, 112, limit);
            if (VideoHomeNext.Visibility == Visibility.Visible)
            {
                // Preserve the action and the split model button before widening the readout.
                var free = room - MeasuredWidth(EnterVideo) - VideoHomeTools.Spacing - 44;
                VideoHomeNext.Width = Math.Clamp(free, 108, 150 + 8 * extra);
            }
        }
        else
        {
            // Leave two independently clickable targets even for a long custom action.
            const double sourceButtonWidth = 36;
            var sides = StudioSourceKinds.Padding.Left + StudioSourceKinds.Padding.Right + StudioSourceKinds.Spacing;
            EnterHanhua.MaxWidth = Math.Clamp(room - 2 * sourceButtonWidth - sides, 112, limit);
            ArrangeSourceKinds(room - MeasuredWidth(EnterHanhua), width, compact, sourceButtonWidth, sides);
            bool spaciousGuide = StudioHomeCard.Height >= 202;
            FolderSymbol.Visibility = spaciousGuide ? Visibility.Visible : Visibility.Collapsed;
            InlineFolderSymbol.Visibility = spaciousGuide ? Visibility.Collapsed : Visibility.Visible;
            var image = _welcomeKind == HanhuaKind.Image;
            SourceHint.Text = image ? UiLanguage.Pick("图片目录应包含待翻译的图片", "Use a folder containing the images to translate.")
                                    : UiLanguage.Pick("游戏目录应包含游戏原文", "Use the game folder containing the original text.");
            AutomationProperties.SetHelpText(EnterHanhua, SourceHint.Text);
            ToolTipService.SetToolTip(EnterHanhua, $"{EnterHanhua.Content}{Environment.NewLine}{SourceHint.Text}");
            SourceImage.FontWeight = image ? Microsoft.UI.Text.FontWeights.SemiBold : Microsoft.UI.Text.FontWeights.Normal;
            SourceGame.FontWeight = image ? Microsoft.UI.Text.FontWeights.Normal : Microsoft.UI.Text.FontWeights.SemiBold;
            SourceImage.Background = (Brush)Application.Current.Resources[image ? "ChoiceSelectedBrush" : "TransparentBrush"];
            SourceGame.Background = (Brush)Application.Current.Resources[image ? "TransparentBrush" : "ChoiceSelectedBrush"];
            SourceImage.Foreground = (Brush)Application.Current.Resources[image ? "TextPrimaryBrush" : "TextSecondaryBrush"];
            SourceGame.Foreground = (Brush)Application.Current.Resources[image ? "TextSecondaryBrush" : "TextPrimaryBrush"];
            AutomationProperties.SetItemStatus(SourceGame, !image ? UiLanguage.Pick("已选择","Selected") : "");
            AutomationProperties.SetItemStatus(SourceImage, image ? UiLanguage.Pick("已选择","Selected") : "");
        }
    }

    private static string GameSourceLabel => UiLanguage.Pick("游戏汉化", "Game translation");
    private static string PictureSourceLabel => UiLanguage.Pick("图片汉化", "Image translation");

    private void ArrangeSourceKinds(double room, double width, bool compact, double iconWidth, double sides)
    {
        // A horizontal StackPanel reports a full button rectangle even when its parent clips it.
        // Measure the wider label in the selected weight before choosing a presentation for both.
        var sample = new TextBlock { FontFamily = SourceGame.FontFamily,
            FontSize = Math.Max(SourceGame.FontSize, SourceGameText.FontSize), FontWeight = Microsoft.UI.Text.FontWeights.SemiBold };
        double Caption(string text)
        {
            sample.Text = text;
            sample.Measure(new Size(double.PositiveInfinity, double.PositiveInfinity));
            return Math.Ceiling(sample.DesiredSize.Width);
        }
        var chrome = SourceGame.Padding.Left + SourceGame.Padding.Right
            + SourceGame.BorderThickness.Left + SourceGame.BorderThickness.Right + 2;
        var game = GameSourceLabel;
        var picture = PictureSourceLabel;
        var full = sides + 2 * (chrome + SourceGameSymbol.FontSize + 7 + Math.Max(Caption(game), Caption(picture)));
        var abbreviated = compact || full > room;
        if (abbreviated)
        {
            game = UiLanguage.Pick("游戏", "Game");
            picture = UiLanguage.Pick("图片", "Image");
        }
        var iconsOnly = abbreviated && sides + 2 * (chrome + Math.Max(Caption(game), Caption(picture))) > room;
        SourceGameText.Text = game;
        SourceImageText.Text = picture;
        SourceGameText.Visibility = SourceImageText.Visibility = iconsOnly ? Visibility.Collapsed : Visibility.Visible;
        SourceGameSymbol.Visibility = SourceImageSymbol.Visibility =
            !abbreviated || iconsOnly ? Visibility.Visible : Visibility.Collapsed;
        var wide = !abbreviated && width >= (UiLanguage.IsEnglish ? 760 : 700);
        var track = wide ? Math.Min(room, Math.Max(full, Math.Clamp(width * .3, 240, 260))) : double.NaN;
        StudioSourceKinds.Width = track;
        SourceGame.Width = SourceImage.Width = iconsOnly ? iconWidth : (track - sides) / 2;
    }

    private void ExpandHomeVideoPrompt_Click(object sender, RoutedEventArgs args)
    {
        if (SelectedWorkspace != VideoModeItem || !IsStudioHome || _choosingSource) return;
        ShowExpandedEditor(ExpandedEditorMode.VideoHome, UiLanguage.Pick("编辑视频描述", "Edit video description"),
            StudioPrompt.Text, (string)EnterVideo.Content);
    }

    private void StudioPrompt_Changed(object sender, TextChangedEventArgs args)
    {
        if (_loadingHome || _disposed || SelectedWorkspace != VideoModeItem || VideoPanel is null
            || StudioHomeCard.Visibility != Visibility.Visible) return;
        _writingOnHome = VideoPanel.ActiveSession.Id;
        VideoPanel.HomePrompt = StudioPrompt.Text;
        PlaceNewCommand();
    }

    private void StudioPrompt_PreviewKeyDown(object sender, KeyRoutedEventArgs args)
    {
        var shift = InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Shift)
            .HasFlag(CoreVirtualKeyStates.Down);
        if (ChatInteractionPolicy.ResolveEnter(args.Key == VirtualKey.Enter, shift, ControlDown, requireControl: true)
            != ComposerKeyAction.Send) return;
        args.Handled = true;
        EnterVideo_Click(EnterVideo, args);
    }

    private void EnterVideo_Click(object sender, RoutedEventArgs args) => BeginVideoFromHome();

    private void BeginVideoFromHome()
    {
        if (SelectedWorkspace != VideoModeItem || _choosingSource) return;
        _writingOnHome = _welcomeSession = null;
        VideoPanel.BeginStudioDraft(StudioPrompt.Text);
        UpdateChatLandingLayout();
    }

    private void HomeKind_Click(object sender, RoutedEventArgs args)
    {
        _welcomeKind = ReferenceEquals(sender, SourceImage) ? HanhuaKind.Image : HanhuaKind.Game;
        RefreshStarters();
        RefreshHanhuaModelChrome();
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
        if (sender is not Button anchor || !StudioHomeMoreHasActions()) return;
        QueueWorkspaceMenu(anchor, menu => PopulateHomeCommands(menu, anchor, args));
    }

    private void PopulateHomeCommands(MenuFlyout menu, Button anchor, RoutedEventArgs args)
    {
        if (!StudioHomeMoreHasActions() || StudioHomeSessionId is not string sessionId) return;
        var image = ShowingImages;
        var imageDetails = IsImageDraftDetails;
        var owner = SelectedWorkspace;
        bool Current() => !_disposed && SelectedWorkspace == owner && StudioHomeSessionId == sessionId
            && imageDetails == IsImageDraftDetails;
        void Add(string title, string id, Action action)
        {
            var entry = new MenuFlyoutItem { Text = title };
            AutomationProperties.SetAutomationId(entry, id);
            entry.Click += (_, _) => DispatcherQueue.TryEnqueue(() =>
            {
                if (Current()) action();
            });
            menu.Items.Add(entry);
        }
        var video = SelectedWorkspace == VideoModeItem;
        if (!imageDetails)
            Add(ArtText("作品与往返…","Works and transfers…"), "StudioHomeWork", () => StudioAction_Click(anchor,args));
        var area = image ? WorkspaceKind.Image : video ? WorkspaceKind.Video : WorkspaceKind.Hanhua;
        Add(UiLanguage.Pick("API 连接…","API connections…"), "StudioHomeApi", () => OpenWorkspaceApi(area));
        Add(PromptFieldCaption(CurrentStarterWorkspace), "HomePromptFields", OpenPromptFields);
        if (!imageDetails && ShowNewInHomeMenu)
            Add(NewChatRailLabel.Text, "StudioHomeNew", NewWorkspaceSession);
        if (!imageDetails && ShowHistoryInHomeMenu)
        {
            var history = new MenuFlyoutItem { Text = UiLanguage.Pick("历史记录", "History") };
            AutomationProperties.SetAutomationId(history, "StudioHomeHistory");
            history.Click += (_, _) => { if (Current()) QueueStudioHistory(anchor); };
            menu.Items.Add(history);
        }
        if (!image)
        {
            var branches = new MenuFlyoutSubItem();
            AutomationProperties.SetAutomationId(branches, "StudioBranchMenu");
            if (FillContinuationMenu(branches, true)) menu.Items.Add(branches);
        }
        if (image)
            Add(ArtText("打开图片修改…","Open image to edit…"), "StudioOpenImage", () => RunCreative("ImageImport"));
        if (image && CanStartImageIdea)
        {
            var sources = _images!.Sessions.Where(s => _reading.Workspaces.RecentCount != 0 && s.State == ImageState.Completed && s.PictureHash != null)
                .OrderByDescending(s => s.UpdatedAt).Take(6).ToArray();
            if (sources.Length > 0)
            {
                var select = new MenuFlyoutSubItem { Text = ArtText("从我的画继续…", "Continue from my picture…") };
                AutomationProperties.SetAutomationId(select, "ArtHomeChoosePicture");
                foreach (var item in ImageChoices(sources, source => ImageHome.Caption(source,!UiLanguage.IsEnglish)))
                {
                    var choice = new MenuFlyoutItem { Text = item.Title, MaxWidth = 340 };
                    AutomationProperties.SetAutomationId(choice, "ArtHomePicture_" + item.Id);
                    choice.Click += (_, _) => DispatcherQueue.TryEnqueue(() =>
                    {
                        if (Current() && CanStartImageIdea && _images!.Sessions.Contains(item.Session))
                            SelectHomeIdea(item.Session);
                    });
                    select.Items.Add(choice);
                }
                menu.Items.Add(select);
            }
            if (ImageContinueShortcut.Visibility != Visibility.Visible)
                Add(ArtText("另起画稿", "New image draft"), "ArtHomeStory", () => RunCreative("StoryIdea"));
            if (!ImageIdeaIsDirect(ImageViewIdea))
                Add(ArtText("换个视角", "Change view"), "ArtHomeAngle", () => RunCreative("ViewIdea"));
            if (!ImageIdeaIsDirect(ImageWorldIdea))
                Add(ArtText("换个世界", "Change world"), "ArtHomeWorld", () => RunCreative("WorldIdea"));
            if (!ImageIdeaIsDirect(ImageSceneIdea))
                Add(ArtText("只留场景", "Keep setting"), "ArtHomeScene", () => RunCreative("SceneIdea"));
        }
        if (image && !imageDetails && _images!.Sessions.Count > 1)
        {
            var session = _images.Active;
            Add(UiLanguage.Pick("删除当前生图记录", "Delete this image record"), "StudioHomeDelete",
                () => { if (_images.Active == session) DeleteImageSessionButton_Click(anchor, args); });
        }
        if (!image && !video) Add(ArtText("文档翻译…", "Document translation…"), "StudioDocumentTranslation", OpenDocuments);
        if (!image && !video && !HasHomeStarterAction("hanhua-single-image")) Add(UiLanguage.Pick("选择单张图片…", "Choose an image…"), "StudioSingleImage",
            async () => await PickStudioSourceAsync(false, single: true));
        if (video && VideoPanel.Sessions.Count > 1)
            Add(UiLanguage.Pick("删除当前视频会话", "Delete this session"), "StudioHomeDelete",
                () => DeleteVideoSessionButton_Click(anchor, args));
        else if (!image && !video && HanhuaPanel.Sessions.Count > 1)
            Add(UiLanguage.Pick("删除当前汉化会话", "Delete this session"), "StudioHomeDelete",
                () => DeleteHanhuaSessionButton_Click(anchor, args));
    }

    // Left/right rails own New even on the welcome page. The recent strip
    // already offers the full picker, unlike the filtered recent items in the rail.
    private bool ShowNewInHomeMenu => Across && !DraftNewSlot.Children.Contains(NewSessionButton);
    private bool ShowHistoryInHomeMenu => RecentChatStrip.Visibility != Visibility.Visible;

    private bool StudioHomeMoreHasActions()
        => IsImageHome || IsImageDraftDetails || IsStudioHome;

    private string? MenuSessionId => SelectedWorkspace == ChatModeItem
        ? (_sessions.Sessions.Count > 0 ? _sessions.Active.Id : null)
        : SelectedWorkspace == ImageDockButton ? _images?.Active.Id
        : SelectedWorkspace == VideoModeItem ? VideoPanel?.ActiveSession.Id
        : SelectedWorkspace == HanhuaModeItem ? HanhuaPanel?.ActiveSession.Id : null;

    private string? StudioHomeSessionId => IsImageHome || IsImageDraftDetails || IsStudioHome || IsChatHome
        ? MenuSessionId : null;

    // Video and translation hide their task panels on the landing page.
    // Keep its warning associated with the draft and the command that raised it.
    private QuickModelKind? _homeModelWarning;

    private void ShowLandingWarning(string home, string message, QuickModelKind? model = null)
    {
        _homeModelWarning = model;
        HistoryOpenError.Tag = home;
        HistoryOpenError.Text = message;
        HistoryOpenError.Visibility = Visibility.Visible;
        ToolTipService.SetToolTip(HistoryOpenError, message);
        UpdateChatLandingLayout();
    }

    private void ClearHomeModelWarning(QuickModelKind kind)
    {
        if (_homeModelWarning != kind || HistoryOpenError.Visibility != Visibility.Visible) return;
        _homeModelWarning = null;
        HistoryOpenError.Visibility = Visibility.Collapsed;
        UpdateChatLandingLayout();
    }

    private void ShowStudioModelStatus(ModelCommand command, string? detail)
    {
        if (_disposed || command.Kind != CurrentModelKind || !IsStudioHome || StudioHomeSessionId is not string home)
            return;
        if (command.State == ModelLifecycleState.Failed && !string.IsNullOrWhiteSpace(detail))
            ShowLandingWarning(home, ModelOperationDetail(command.Status, detail), command.Kind);
        else if (command.Ready || command.Busy || command.State == ModelLifecycleState.Released)
            ClearHomeModelWarning(command.Kind);
    }

    private MenuFlyout? _workspaceCommands;
    private MenuFlyout? _workspaceHistory;
    private object? _pendingMenuOpen;

    private void DismissWorkspaceMenus()
    {
        _pendingMenuOpen = null;
        if (_workspaceCommands?.IsOpen == true) _workspaceCommands.Hide();
        if (_workspaceHistory?.IsOpen == true) _workspaceHistory.Hide();
        if (HistoryOpenError != null) HistoryOpenError.Visibility = Visibility.Collapsed;
    }

    private static MenuFlyout CreateWorkspaceMenu()
    {
        var menu = new MenuFlyout();
        menu.Closed += (sender, _) =>
        {
            if (sender is MenuFlyout { IsOpen: false } closed) closed.Items.Clear();
        };
        return menu;
    }

    // One dispatch per opening, including More → History. The latter needs its
    // own presenter while the parent is closing. Rows never outlive an opening.
    private void QueueWorkspaceMenu(Button target, Action<MenuFlyout> populate, bool history = false)
    {
        if (_disposed || _pendingMenuOpen != null) return;
        var owner = SelectedWorkspace;
        var session = MenuSessionId;
        var request = _pendingMenuOpen = new object();
        if (!DispatcherQueue.TryEnqueue(() =>
        {
            if (_pendingMenuOpen != request) return;
            _pendingMenuOpen = null;
            if (_disposed || SelectedWorkspace != owner || MenuSessionId != session ||
                !target.IsLoaded || !target.IsEnabled || !target.IsHitTestVisible ||
                XamlRoot == null || target.XamlRoot != XamlRoot ||
                target.ActualWidth <= 0 || target.ActualHeight <= 0 ||
                ActivityDrawer.IsOpen || SettingsPanel.IsHitTestVisible ||
                ExpandedEditorOverlay.IsHitTestVisible || ClosePromptOverlay.IsHitTestVisible) return;
            for (DependencyObject? node = target; node != null; node = VisualTreeHelper.GetParent(node))
                if (node is UIElement { Visibility: Visibility.Collapsed }) return;

            var menu = history ? (_workspaceHistory ??= CreateWorkspaceMenu())
                               : (_workspaceCommands ??= CreateWorkspaceMenu());
            if (menu.IsOpen) return;
            menu.Items.Clear();
            populate(menu);
            if (menu.Items.Count == 0) return;
            HistoryOpenError.Visibility = Visibility.Collapsed;
            try { menu.ShowAt(target); }
            catch (System.Runtime.InteropServices.COMException error) when (error.HResult == unchecked((int)0x80004005))
            {
                System.Diagnostics.Trace.WriteLine(error);
                if (history) _workspaceHistory = null;
                else _workspaceCommands = null;
                var message = history
                    ? UiLanguage.Pick("暂时无法打开历史记录，请重试。", "Couldn’t open history. Please try again.")
                    : UiLanguage.Pick("暂时无法打开菜单，请重试。", "Couldn’t open the menu. Please try again.");
                if (StudioHomeSessionId is string id) ShowLandingWarning(id, message);
                else if (ShowingImages) SetImageStatus(message);
                else ShowQuickModelError(message);
            }
        })) _pendingMenuOpen = null;
    }

    private void QueueStudioHistory(Button target)
    {
        QueueWorkspaceMenu(target, menu =>
        {
            if (StudioHomeSessionId is not string session || (target != BrowseRecentChats) != ShowHistoryInHomeMenu)
                return;
            var owner = SelectedWorkspace;
            // Autosave and selection rebuild the picker. Resolve each stable ID
            // against its current items at activation instead of reusing an old row.
            void Populate<T>(ComboBox picker, string prefix, IEnumerable<SessionPickerItem<T>> items)
            {
                foreach (var item in items)
                {
                    var id = item.Id;
                    var action = new MenuFlyoutItem { Text = item.Title, MaxWidth = 370 };
                    AutomationProperties.SetAutomationId(action, prefix + id);
                    action.Click += (_, _) =>
                    {
                        if (_disposed || SelectedWorkspace != owner || StudioHomeSessionId != session) return;
                        var current = picker.Items.OfType<SessionPickerItem<T>>().FirstOrDefault(row => row.Id == id);
                        if (current == null) return;
                        if (picker == ImageHistory) { OpenImages(id); return; }
                        if (picker == SessionPicker && id == _sessions.Active.Id) { OpenCurrentChatDraft(); return; }
                        if (picker == VideoSessionPicker) _writingOnHome = null;
                        picker.SelectedItem = current;
                        UpdateChatLandingLayout();
                    };
                    menu.Items.Add(action);
                }
            }
            if (owner == ChatModeItem)
                Populate(SessionPicker, "BrowseChat_", SessionPicker.Items.OfType<SessionPickerItem<ConversationSession>>()
                    .OrderByDescending(choice => choice.Session.UpdatedAt));
            else if (owner == VideoModeItem)
                Populate(VideoSessionPicker, "BrowseVideo_", VideoSessionPicker.Items.OfType<SessionPickerItem<VideoSession>>());
            else if (ShowingImages)
                Populate(ImageHistory, "BrowseImage_", ImageHistory.Items.OfType<SessionPickerItem<ImageSession>>());
            else if (owner == HanhuaModeItem)
                Populate(HanhuaSessionPicker, "BrowseHanhua_", HanhuaSessionPicker.Items.OfType<SessionPickerItem<HanhuaSession>>());
        }, history: true);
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
        var recent = _recentItems.Where(item => !item.IsActive);
        // The rail already applies recency, pins and manual ordering.
        // A chosen inspiration affects Continue only.
        var items = recent.Take(2).ToArray();
        RecentChatCaption.Text = RailHistoryTitle.Text;
        void Fill(int i, Button button, TextBlock title, TextBlock preview, FontIcon icon)
        {
            var item = items.ElementAtOrDefault(i);
            button.Tag = item;
            SetRecentText(title, preview, item?.Title ?? "", item?.Detail ?? (item?.Workspace == WorkspaceKind.Image ? null : item?.Summary),
                video: item?.Workspace == WorkspaceKind.Video);
            icon.Glyph = item?.Glyph ?? "\uE714";
            var label = item?.Detail is { Length: > 0 } detail ? $"{title.Text}  {detail}" : title.Text;
            AutomationProperties.SetName(button, label);
            ToolTipService.SetToolTip(button, item is null ? null : HistoryToolTip(item, label));
        }
        Fill(0,ResumeRecentChat,RecentChatTitle,RecentChatPreview,RecentGlyph);
        Fill(1,SecondRecentChat,SecondRecentTitle,SecondRecentPreview,SecondRecentGlyph);
        if (IsImageHome)
        {
            ShowRecentImage(ResumeRecentChat, RecentImageThumbnail, RecentGlyph, RecentChatPreview);
            ShowRecentImage(SecondRecentChat, SecondRecentImageThumbnail, SecondRecentGlyph, SecondRecentPreview);
        }
        else ClearRecentImages();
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
            "image" or "image-home" => ImageComposer,
            _ => StudioHomeCard
        };
        _lastScene = scene;
        var offset = card.ActualOffset;
        if (card == ImageComposer) offset += ImageStudioOverlay.ActualOffset;
        _sceneCard = new Rect(offset.X, offset.Y, card.ActualWidth, card.ActualHeight);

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
        if (scene is "image" or "image-home")
        {
            Move(ImageComposer, (float)(source.Y - _sceneCard.Y));
            Move(ImageResize, (float)(source.Y - _sceneCard.Y));
            Appear(ImageCanvas);
        }
        else if (scene is "chat" or "chat-home" && source.Width > 0 && _sceneCard.Width > 0)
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
            if (scene is not ("chat-home" or "image-home"))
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
