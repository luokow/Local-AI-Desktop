using System.Diagnostics;
using Microsoft.UI.Xaml;
using Microsoft.UI.Input;
using Windows.UI.Core;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media.Imaging;
using QwenLocalChat.Core;
using Windows.System;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private ImageWorkspace? _images;
    private ImageSessionStore? _imageStore;
    private CancellationTokenSource? _imageStop;
    private Task? _imageRun;
    private ImageSession? _runningImage;
    private string _imageProgress = "";
    private readonly Stopwatch _imageElapsed = new();
    private bool _bindingImage;
    private int _previewVersion;
    private bool _imageShowsIdle;
    private readonly InputHistoryNavigator _imagePromptHistory = new();
    // A saved draft and a blank editor are both Draft. Change views only on
    // navigation, never because autosave or typing made a draft non-empty.
    private string? _imageDetailId;
    private bool IsImageDraftDetails => ShowingImages && _images?.Active is { State: ImageState.Draft } draft
        && draft.Id == _imageDetailId;
    private bool IsImageHome => ShowingImages && _images?.Active.State == ImageState.Draft && !IsImageDraftDetails;
    private void RestoreImageView()
    {
        var active = _images!.Active;
        _imageDetailId = active.State == ImageState.Draft && HasImageWork(active) ? active.Id : null;
    }
    private bool ShowingImages => ImageStudioOverlay?.Visibility == Visibility.Visible;

    private bool LoadImages(out string? problem)
    {
        problem = null;
        if (_images != null) return true;
        if (_shared.Paths == null) return false;
        try
        {
            _imageStore = new(_shared.Paths.LocalChatRoot);
            _images = _imageStore.Load();
            RestoreImageView();
            return true;
        }
        catch (Exception error)
        {
            problem = UiLanguage.Pick("无法读取生图记录，已保留原文件。", "Could not read image history. The original is unchanged. ") + error.Message;
            return false;
        }
    }

    private bool SaveImages(bool allowUnopened = false)
    {
        if (_images == null || (!allowUnopened && ImageStudioOverlay == null)) return true;
        try { _imageStore!.Save(_images); return true; }
        catch (Exception error)
        {
            var warning = UiLanguage.Pick("未能保存生图记录。", "Image history was not saved. ") + error.Message;
            if (ShowingImages) SetImageStatus(warning);
            else SetNotice(warning, ErrorText);
            return false;
        }
    }

    private ListViewItem? _imageReturnItem;
    private readonly DispatcherTimer _imageDraftTimer = new() { Interval = TimeSpan.FromMilliseconds(350) };

    private void ImageShortcut_Invoked(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        if (!ModeSelector.IsEnabled || ActivityDrawer.IsOpen || SettingsPanel.IsHitTestVisible
            || ExpandedEditorOverlay.IsHitTestVisible || ClosePromptOverlay.IsHitTestVisible) return;
        if (ImageDockButton.Visibility != Visibility.Visible) return;
        if (ShowingImages) ImagePrompt.Focus(FocusState.Keyboard);
        else OpenImages();
        args.Handled = true;
    }

    private void OpenImages(string? id = null)
    {
        if (_disposed || _workspaceRecovery != null || _shared.Paths == null || ClosePromptOverlay.IsHitTestVisible
            || !_reading.Workspaces.ImageVisible) return;
        CloseActivityDrawer(false);
        if (!LoadImages(out var problem))
        {
            if (problem != null) SetNotice(problem, ErrorText);
            return;
        }
        if (id != null)
        {
            if (!_images!.Select(id)) return;
            RestoreImageView();
        }
        if (!ShowingImages) ModeSelector.SelectedItem = ImageDockButton;
        else BindImageTask();
        if (!ShowingImages) return;
        if (id != null) SaveImages();
        FocusImageComposer();
    }

    private void FocusImageComposer()
    {
        if (!ShowingImages || _images == null) return;
        if (ImagePrompt.IsLoaded)
        {
            ImagePrompt.Focus(FocusState.Programmatic);
            return;
        }
        // On first navigation x:Load creates the editor before its visual tree
        // is ready. Even a low-priority dispatch can run before the first layout.
        ImagePrompt.Loaded -= FocusFirstImagePrompt;
        ImagePrompt.Loaded += FocusFirstImagePrompt;
    }

    private void FocusFirstImagePrompt(object sender, RoutedEventArgs args)
    {
        ImagePrompt.Loaded -= FocusFirstImagePrompt;
        if (_disposed || !ShowingImages || XamlRoot == null || ActivityDrawer.IsOpen
            || SettingsPanel.IsHitTestVisible || ExpandedEditorOverlay.IsHitTestVisible || ClosePromptOverlay.IsHitTestVisible
            || _imageParameterDialog || _imageGuideDialog || _imageFileAction) return;
        var focused = FocusManager.GetFocusedElement(XamlRoot) as FrameworkElement;
        if (focused == null || focused == ImageDockButton || focused == ImageStoryIdea || focused == ImageContinueShortcut || focused == ImageViewIdea
            || IsDescendantOf(focused, ImageIntroduction))
            ImagePrompt.Focus(FocusState.Programmatic);
    }

    private bool PrepareImageWorkspace(ListViewItem? previous)
    {
        if (!LoadImages(out var problem))
        {
            if (problem != null) SetNotice(problem, ErrorText);
            return false;
        }
        if (previous != ImageDockButton) _imageReturnItem = previous;
        if (ImageStudioOverlay == null)
        {
            FindName(nameof(ImageStudioOverlay));
            ImageIntroduction.ConnectHomeEditor(() => OpenHomeEditor(ImageIntroduction, "image"),
                async () => await EditHomeShortcutAsync(null));
            ElevateSurface(ImageComposer, 16);
            var more = UiLanguage.Pick("更多操作", "More actions");
            AutomationProperties.SetName(ImageHomeMore, more);
            ToolTipService.SetToolTip(ImageHomeMore, more);
            ImageComposer.SizeChanged += (_, _) => { if (ShowingImages) UpdateChatLandingLayout(); };
            ImageSubmitActions.SizeChanged += (_, _) => { if (ShowingImages) FitImageTools(); };
            ImageResize.ResizeBy += ResizeSharedComposer;
            ImageResize.RestoreAutomatic += () => SetSharedComposerHeight(null);
            AutomationProperties.SetName(ImageResize, UiLanguage.Pick("调整生图输入区高度", "Resize image prompt"));
            AutomationProperties.SetName(ImageComposer, UiLanguage.Pick("生图输入区域", "Image composer"));
            var back = UiLanguage.Pick("返回上一工作区", "Back to previous workspace");
            AutomationProperties.SetName(ImageBack, back);
            ToolTipService.SetToolTip(ImageBack, back);
            AutomationProperties.SetName(ImageHistory, UiLanguage.Pick("生图记录", "Image history"));
            var remove = UiLanguage.Pick("删除当前生图记录，保留原图", "Delete this image record and keep the original file");
            AutomationProperties.SetName(DeleteImageSessionButton, remove);
            ToolTipService.SetToolTip(DeleteImageSessionButton, remove);
            var expand = UiLanguage.Pick("展开编辑画面描述", "Expand image prompt");
            AutomationProperties.SetName(ExpandImagePrompt, expand);
            ToolTipService.SetToolTip(ExpandImagePrompt, expand);
            ImageOpen.Content = UiLanguage.Pick("打开原图", "Open original");
            InitializeImageTools();
            ImagePrompt.PlaceholderText = UiLanguage.Pick("描述想画的画面，例如雨后巷子里的一家花店…",
                "Describe an image, such as a flower shop on a lane after the rain…");
            AutomationProperties.SetName(ImagePrompt, UiLanguage.Pick("画面描述", "Image prompt"));
            ImageParametersLabel.Text = UiLanguage.Pick("生图参数", "Parameters");
            AutomationProperties.SetName(ImageParameters, ImageParametersLabel.Text);
            InitializeCreationTools();
            ImageGuideLabel.Text = UiLanguage.Pick("取色", "Colors");
            var guideName = UiLanguage.Pick("只借颜色、画幅和文字要求", "Sample colors, framing or instructions only");
            AutomationProperties.SetName(ImageGuide, guideName);
            ToolTipService.SetToolTip(ImageGuide, guideName);
            _imageDraftTimer.Tick += (_, _) =>
            {
                _imageDraftTimer.Stop();
                if (_disposed || !ShowingImages) return;
                SaveImages();
                if (!ImageHistory.IsDropDownOpen) RefreshImageChoices();
                RefreshRailHistory();
            };
        }
        ImageStudioOverlay!.Visibility = Visibility.Visible;
        return true;
    }

    private ListViewItem? ImageReturnTarget =>
        _imageReturnItem is { Visibility: Visibility.Visible } ? _imageReturnItem :
        ModeSelector.Items.OfType<ListViewItem>().FirstOrDefault(item =>
            item != ImageDockButton && item.Visibility == Visibility.Visible);

    private void ImageBack_Click(object sender, RoutedEventArgs e)
    {
        if (ImageReturnTarget is not { } target) return;
        ModeSelector.SelectedItem = target;
        if (SelectedWorkspace == target) target.Focus(FocusState.Programmatic);
    }

    private bool LeaveImageWorkspace()
    {
        _imageDraftTimer.Stop();
        if (!SaveImages()) return false;
        ImagePrompt.Loaded -= FocusFirstImagePrompt;
        _imagePromptHistory.ResetNavigation();
        ClearRecentImages();
        ++_previewVersion;
        CloseImageComparison();
        ImageThumbnails.Children.Clear();
        ImagePreview.Source = null;
        ImageBusy.IsActive = false;
        ImageCompactParameters.Visibility = Visibility.Collapsed;
        ImageStudioOverlay.Visibility = Visibility.Collapsed;
        return true;
    }

    private void ImageStudio_KeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key != VirtualKey.Escape || ImageHistory.IsDropDownOpen || ImageCompareChoice.IsDropDownOpen || _imageParameterDialog
            || _imageFileAction || _imageGuideDialog || _creativeDialog
            || ClosePromptOverlay.IsHitTestVisible || ActivityDrawer.IsOpen) return;
        if (ImageCompareHost.Visibility == Visibility.Visible)
        {
            e.Handled = true;
            CloseImageComparison();
            ArrangeImageTools();
            (ImageInspector.Visibility == Visibility.Visible ? ImageCompare : ImageActions).Focus(FocusState.Programmatic);
            return;
        }
        if (ImageReturnTarget == null) return;
        e.Handled = true;
        ImageBack_Click(sender, e);
    }

    private void NewImageSession()
    {
        if (!ShowingImages || _images is null) return;
        _images.NewDraft();
        _imageDetailId = null;
        BindImageTask();
        SaveImages();
        FocusImageComposer();
    }

    private async void DeleteImageSessionButton_Click(object sender, RoutedEventArgs e)
    {
        if (!ShowingImages || _images is null || _images.Sessions.Count <= 1) return;
        var task = _images.Active;
        if (task == _runningImage || !await WorkspaceConfirmation.AskAsync(this, "ConfirmDeleteImage",
            UiLanguage.Pick("删除生图记录？", "Delete image record?"),
            UiLanguage.Pick($"将「{task.Title}」的记录和草稿移到回收站。",
                $"Move the record and draft for “{task.Title}” to Trash. ") + RecoverLocation,
            UiLanguage.Pick("删除记录", "Delete record"))) return;
        if (_disposed || !ShowingImages || task != _images.Active || task == _runningImage) return;
        MoveActiveImage(task.Id, deleted: true);
    }

    private void ImageHistory_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_bindingImage || ImageHistory.SelectedItem is not SessionPickerItem<ImageSession> choice
            || !_images!.Select(choice.Id)) return;
        RestoreImageView();
        BindImageTask();
        SaveImages();
    }

    private void ImagePrompt_TextChanged(object sender, TextChangedEventArgs e)
    {
        if (_bindingImage || !ShowingImages || _images == null) return;
        CaptureImageDraft(_images.Active);
        _imageDraftTimer.Stop();
        _imageDraftTimer.Start();
        UpdateChatLandingLayout();
        UpdateImageAction();
    }

    private void CaptureImageDraft(ImageSession task)
    {
        if (_imagePromptHistory.IsPreview(task.Id, ImagePrompt.Text)) return;
        _imagePromptHistory.ResetNavigation();
        if (task.Draft == ImagePrompt.Text || task.Draft.ReplaceLineEndings("\r") == ImagePrompt.Text) return;
        task.Draft = ImagePrompt.Text;
        if (task.State == ImageState.Draft) task.UpdatedAt = DateTimeOffset.UtcNow;
    }

    private static string ImageReturnLabel => UiLanguage.Pick("返回生成", "View progress");

    private string ImageKeyHint => ChatInteractionPolicy.EnterHint(_reading.Workspaces.ImageCtrlEnter,
        _runningImage == null ? UiLanguage.Pick("生成图片", "generate image") : ImageReturnLabel,
        UiLanguage.Pick("换行", "new line"));

    private void RefreshImageKeyHint()
    {
        // While the original is read-only only the button can cancel the job.
        var key = ImagePrompt.IsReadOnly ? "" : _reading.Workspaces.ImageCtrlEnter ? "Ctrl+Enter" : "Enter";
        AutomationProperties.SetAcceleratorKey(ImagePrompt, key);
        ToolTipService.SetToolTip(ImagePrompt, ImagePrompt.IsReadOnly ? null : ImageKeyHint);
    }

    private void ImagePrompt_PreviewKeyDown(object sender, KeyRoutedEventArgs e)
    {
        var shift = InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Shift).HasFlag(CoreVirtualKeyStates.Down);
        if (!ImagePrompt.IsReadOnly && !shift && e.Key is VirtualKey.Up or VirtualKey.Down
            && !ControlDown
            && !InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Menu).HasFlag(CoreVirtualKeyStates.Down)
            && ComposerTextBoxLayout.CanRecall(ImagePrompt))
        {
            e.Handled = true;
            ImagePrompt.Text = _imagePromptHistory.Browse(_images!.Active.Id, ImagePrompt.Text, e.Key == VirtualKey.Up);
            ImagePrompt.SelectionStart = ImagePrompt.Text.Length;
            return;
        }
        if (ChatInteractionPolicy.ResolveEnter(e.Key == VirtualKey.Enter, shift, ControlDown,
            _reading.Workspaces.ImageCtrlEnter) != ComposerKeyAction.Send) return;
        e.Handled = true;
        SubmitImagePrompt();
    }

    private void SubmitImagePrompt()
    {
        if (ShowingImages && !ImagePrompt.IsReadOnly && ImageSubmit.IsEnabled)
            SubmitOrCancelImage();
    }

    private void ExpandImagePrompt_Click(object sender, RoutedEventArgs e)
    {
        if (!ShowingImages || ImagePrompt.IsReadOnly) return;
        ShowExpandedEditor(ExpandedEditorMode.Image, UiLanguage.Pick("编辑画面描述", "Edit image prompt"),
            ImagePrompt.Text, UiWorkspaceText.ActionLabel("image"));
    }

    private void RefreshExpandedImageAction()
    {
        if (_expandedEditorMode != ExpandedEditorMode.Image || !ExpandedEditorOverlay.IsHitTestVisible) return;
        ExpandedEditorHint.Text = ImageKeyHint;
        ExpandedEditorActionButton.Content = ImageSubmit.Content;
        ExpandedEditorActionButton.IsEnabled = _runningImage is not null
            ? ImageSubmit.IsEnabled
            : !string.IsNullOrWhiteSpace(ExpandedEditorText.Text);
    }

    private void FitImageTools()
    {
        // The tools' ActualWidth can include clipped children. Reserve the *other*
        // column (including More, progress and batch size) before adding labels.
        var width = ImageComposer.ActualWidth;
        var padding = ImageComposer.Padding;
        var border = ImageComposer.BorderThickness;
        var available = width - padding.Left - padding.Right - border.Left - border.Right;
        if (!WorkspaceLayoutMetrics.StackComposerActions(width))
            available -= ImageSubmitActions.ActualWidth + ImageComposerGrid.ColumnSpacing;
        var back = ImageBack.Visibility == Visibility.Visible;
        // The readout and model have priority over optional tool captions.
        var icons = 36 + 32 * (back ? 3 : 2) + 4 * 6 + 4;
        var tight = available < icons;
        ImageComposerTools.ColumnSpacing = tight ? 2 : 6;
        ImageParameters.Padding = new Thickness(tight ? 4 : 9,0,tight ? 4 : 9,0);
        ImageBack.Padding = ImageGuide.Padding = ImageMaterials.Padding = new Thickness(tight ? 4 : 7,0,tight ? 4 : 7,0);
        var room = available - icons;
        var extra = Math.Max(0, _reading.UiFontSize - 14);
        if (ImageModelSlot.Visibility == Visibility.Visible)
        {
            // Reserve the model name and both actions before measuring optional captions.
            room -= 180 + 6 * extra + 6;
            ImageNext.Width = Math.Clamp(room, 120, 144 + 8 * extra);
            room -= ImageNext.Width;
        }
        bool AddLabel(TextBlock label,double threshold)
        {
            if (width < threshold || room <= 0) return false;
            var sample = new TextBlock { Text=label.Text, FontFamily=label.FontFamily, FontSize=label.FontSize, FontWeight=label.FontWeight };
            sample.Measure(new Windows.Foundation.Size(double.PositiveInfinity,double.PositiveInfinity));
            room -= Math.Ceiling(sample.DesiredSize.Width) + 6;
            return room >= 0;
        }
        bool parameters = AddLabel(ImageParametersLabel,(UiLanguage.IsEnglish ? 500 : 405) + extra * 15);
        bool captions = parameters && AddLabel(ImageGuideLabel, 0) && AddLabel(ImageMaterialsLabel, 0);
        ImageParametersLabel.Visibility = parameters ? Visibility.Visible : Visibility.Collapsed;
        ImageGuideLabel.Visibility = ImageMaterialsLabel.Visibility = captions ? Visibility.Visible : Visibility.Collapsed;
    }

    private void ArrangeImageComposer()
    {
        ArrangeImageTools();
        ImageBack.Visibility = ImageReturnTarget is null ? Visibility.Collapsed : Visibility.Visible;
        RefreshImageKeyHint();
        var home = IsImageHome;
        ImageIntroduction.Margin = home ? new Thickness(0, 12, 0, -12) : new Thickness(0);
        ImageResize.Opacity = home && !SharedComposerHeight.HasValue ? .27 : 1;
        ImageComposer.Padding = WorkspaceLayoutMetrics.ComposerPadding(_reading.CompactDensity);
        var width = ImageComposer.ActualWidth;
        FitImageTools();
        WorkspaceLayoutMetrics.ArrangeComposerActions(ImageComposer.ActualWidth, ImageComposerGrid, ImageComposerTools, ImageSubmitActions);
        ImageComposer.MinHeight = !_reading.CompactDensity && WorkspaceLayoutHost.ActualHeight >= 545
            && !SharedComposerHeight.HasValue ? 146 : 0;
        ImageResize.ShowReset(SharedComposerHeight.HasValue);
        if (SharedComposerHeight is { } height)
        {
            ImageComposer.Height = height;
            ImagePrompt.ClearValue(HeightProperty);
            ScrollViewer.SetVerticalScrollBarVisibility(ImagePrompt, ScrollBarVisibility.Auto);
        }
        else
        {
            ImageComposer.ClearValue(HeightProperty);
            ComposerTextBoxLayout.Apply(ImagePrompt, ActualHeight);
            // Keep the entire body above the tools editable, including the spare
            // height reserved for short drafts on the four welcome pages.
            if (ImageSubmitActions.ActualHeight > 0 && !WorkspaceLayoutMetrics.StackComposerActions(width))
            {
                var chrome = ImageComposer.Padding.Top + ImageComposer.Padding.Bottom
                    + ImageComposer.BorderThickness.Top + ImageComposer.BorderThickness.Bottom
                    + ImageComposerGrid.RowSpacing + Math.Max(ImageSubmitActions.ActualHeight, ImageComposerTools.ActualHeight);
                ImagePrompt.Height = Math.Max(ImagePrompt.Height, Math.Floor(ImageComposer.MinHeight - chrome));
            }
        }
    }

    private bool HasImageWork(ImageSession task) => WorkspaceHistoryPolicy.HasImageWork(task, _images!.Preferences);

    private string DisplayImageTitle(ImageSession task) =>
        task.State == ImageState.Draft && string.IsNullOrWhiteSpace(task.Draft) && task.DraftPlan.Materials.Length > 0
            ? UiLanguage.Pick("待画 · ","Draft · ") + ConversationSession.ShortTitle(string.Join("、",task.DraftPlan.Materials
                .OrderBy(m => m.Kind is MaterialKind.Person or MaterialKind.Scene or MaterialKind.Object ? 0 : 1)
                .Take(2).Select(m => m.Name)),32)
            : !string.IsNullOrWhiteSpace(task.Title) ? task.Title
            : task.State == ImageState.Completed ? ImageHome.Caption(task, !UiLanguage.IsEnglish)
            : HasImageWork(task)
            ? UiLanguage.Pick("生图草稿  ·  ", "Image draft  ·  ") + BatchLabel(task.DraftCount) + "  ·  " + ImageSizeText(task.DraftSettings)
            : UiLanguage.Pick("生图记录", "Image history");

    private SessionPickerItem<ImageSession>[] ImageChoices(IEnumerable<ImageSession> items,
        Func<ImageSession, string>? caption = null)
    {
        caption ??= DisplayImageTitle;
        var details = DuplicateChoiceDetails(items, task => task.Id, caption, task => task.UpdatedAt,
            task => task.Local != null ? LocalOrigin(task.Local.Origin) : task.Result != null ? ImageResultSource(task) : null);
        return items.Select(task => new SessionPickerItem<ImageSession>(task, task.Id,
            (details.TryGetValue(task.Id, out var detail) ? detail + "  " : "") + caption(task))).ToArray();
    }

    private void RefreshImageChoices()
    {
        var active = _images!.Active;
        _bindingImage = true;
        try
        {
            var items = WorkspaceHistoryPolicy.MostRecent(_images.Sessions,
                task => task == active || HasImageWork(task), task => task.UpdatedAt, int.MaxValue);
            var choices = ImageChoices(items);
            ImageHistory.ItemsSource = choices;
            ImageHistory.SelectedItem = choices.First(choice => choice.Id == active.Id);
            ToolTipService.SetToolTip(ImageHistory, ((SessionPickerItem<ImageSession>)ImageHistory.SelectedItem).Title);
        }
        finally { _bindingImage = false; }
    }

    private void BindImageTask()
    {
        if (!ShowingImages || _disposed) return;
        var active = _images!.Active;
        _imagePromptHistory.ResetNavigation();
        CloseImageComparison();
        ImageThumbnails.Children.Clear();
        ImageThumbnails.Visibility = Visibility.Collapsed;
        ImagePreview.Source = null;
        ImageOpen.Visibility = Visibility.Collapsed;
        _imageDraftTimer.Stop();
        RefreshImageChoices();
        _bindingImage = true;
        try { if (ImagePrompt.Text != active.Draft) ImagePrompt.Text = active.Draft; }
        finally { _bindingImage = false; }
        RefreshRailHistory();
        UpdateStudioRecents();
        UpdateChatLandingLayout();
        UpdateImageAction();
        ImageIntroduction.Visibility = active == _runningImage || IsImageDraftDetails ? Visibility.Collapsed : Visibility.Visible;
        if (ImageDraftDetails.Tag as string != active.Id)
        {
            ImageDraftDetails.Tag = active.Id;
            ImageDraftDetails.ChangeView(null, 0, null, true);
        }
        ImageBusy.IsActive = active == _runningImage;
        RefreshImageElapsed();
        if (active.State == ImageState.Draft) ShowImageIdle();
        else SetImageStatus(active == _runningImage ? _imageProgress : ImageActivity(active).Text);
        var version = ++_previewVersion;
        RefreshCreativeContext(active, version);
        ArrangeImageTools();
        if (active != _runningImage && active.State != ImageState.Draft)
            _ = ShowOriginalAsync(active, version);
    }

    private void ShowImageIdle()
    {
        var prefs = AppearanceController.Current;
        var idle = UiWorkspaceText.For(prefs, "image").Idle;
        if (_images?.Active.DraftPlan is { HasContent: true } plan)
        {
            try
            {
                var list = plan.Prepare("").Labels;
                SetImageStatus(plan.Area != null ? UiLanguage.Pick("局部修正 · 把改动写在下方，保留原画及保护区。", "Local edit · Describe the change below. The original stays intact.")
                    : plan.Canvas != null ? UiLanguage.Pick($"整图重画可能多出人物。只换衣服可点原画圈选，选「仅用原画」。本次用图 {list.Length} 张。", $"Redrawing may add people. For a try-on, click the original, outline the outfit and select Original only. Images: {list.Length}.")
                    : list.Length == 0 && plan.Materials.Length > 0 ? UiLanguage.Pick("只用文字资料 · 可在素材中增减。", "Text references only · Edit in Materials.")
                    : list.Length == 0 ? UiLanguage.Pick("机位与视线将写入文字描述。", "Camera and gaze will be described in text.")
                    : UiLanguage.Pick($"将送入 {list.Length} 张参考图 · 可以继续增减素材。", $"{list.Length} image references · Edit before generating."));
            }
            catch (InvalidDataException error) { SetImageStatus(error.Message); }
            return;
        }
        if (_images?.Active.ParentId != null)
        {
            SetImageStatus(UiLanguage.Pick("已用原图另起草稿。确认提示词和参数后再生成。", "Draft based on the original. Review before generating."));
            return;
        }
        if (_images?.Active.ChatSource is { } source)
        {
            SetImageStatus(UiLanguage.Pick($"来自对话 · {source.Title}　确认画面描述后再生成。",
                $"From chat · {source.Title}  Review the prompt before generating."));
            return;
        }
        SetImageStatus(prefs.PageTextOverrides.ContainsKey("image") ? idle : "");
        _imageShowsIdle = true;
    }

    private void SetImageStatus(string message)
    {
        _imageShowsIdle = false;
        ImageStatusHost.Visibility = string.IsNullOrWhiteSpace(message) ? Visibility.Collapsed : Visibility.Visible;
        ImageStatus.Text = message;
        ToolTipService.SetToolTip(ImageStatus, message);
    }

    private void UpdateImageAction()
    {
        var active = _images!.Active;
        ImagePrompt.IsReadOnly = active == _runningImage;
        RefreshImageKeyHint();
        ImageMaterials.IsEnabled = ImageCompactParameters.IsEnabled = ImageParameters.IsEnabled = ImageGuide.IsEnabled = ExpandImagePrompt.IsEnabled = active != _runningImage;
        DeleteImageSessionButton.IsEnabled = active != _runningImage && _images.Sessions.Count > 1;
        if (ShowingImages) PlaceNewCommand();
        var next = active.DraftSettings;
        ImageModel.Text = active.ApiScopeId is { } scope ? WorkspaceApiLabel(WorkspaceKind.Image,scope) : ImageModelName;
        var modelDetails = active.ApiScopeId != null ? ImageModel.Text : ImageModelName + " · " + ImageModelDetails(next);
        var nextLabel = active.State != ImageState.Draft && active.Settings != next
            ? UiLanguage.Pick("下一张  ", "Next  ") : "";
        ImageNext.Text = nextLabel + NextImageSettings(active);
        ImageDraftDetails.Visibility = IsImageDraftDetails ? Visibility.Visible : Visibility.Collapsed;
        if (IsImageDraftDetails)
        {
            ImageDraftHeading.Text = ArtText("生图草稿（未生成）", "Draft (not generated)");
            ImageDraftSummary.Text = ImageModel.Text + "    " + ImageNext.Text;
            ImageDraftText.Visibility = string.IsNullOrWhiteSpace(active.Draft)
                && ImageDraftMaterials.Children.Count > 0 ? Visibility.Collapsed : Visibility.Visible;
            ImageDraftText.Text = string.IsNullOrWhiteSpace(active.Draft)
                ? ArtText("还没有画面描述，可在下方补充。", "Add a description in the editor below.")
                : active.Draft;
        }
        ToolTipService.SetToolTip(ImageModel, modelDetails);
        AutomationProperties.SetHelpText(ImageModel, modelDetails);
        var details = modelDetails + Environment.NewLine + ImageNext.Text;
        AutomationProperties.SetHelpText(ImageParameters, details);
        ToolTipService.SetToolTip(ImageParameters, ImageParametersLabel.Text + Environment.NewLine + details);
        ImageCompactSettings.Text = nextLabel + NextImageSettings(active, compact: true);
        ToolTipService.SetToolTip(ImageCompactParameters, ImageNext.Text);
        AutomationProperties.SetName(ImageCompactParameters, ImageParametersLabel.Text + "  " + ImageNext.Text);
        if (ShowingImages) RefreshModelSignal();
        var changed = active.Local == null && active.State != ImageState.Draft && ImagePrompt.Text != active.Prompt;
        ImageOriginalHost.Visibility = changed ? Visibility.Visible : Visibility.Collapsed;
        ImageOriginalPrompt.Text = changed ? UiLanguage.Pick("原提示词　", "Original prompt  ") + active.Prompt : "";
        ImageSubmit.Content = _runningImage == null ? UiWorkspaceText.ActionLabel("image") +
                (active.DraftCount > 1 ? $" ×{active.DraftCount}" : "")
            : active != _runningImage ? ImageReturnLabel
            : _imageStop!.IsCancellationRequested ? UiLanguage.Pick("正在取消", "Cancelling")
            : _runningImage.BatchSize > 1 ? UiLanguage.Pick("取消本组", "Cancel batch") : UiLanguage.Pick("取消生成", "Cancel");
        AutomationProperties.SetName(ImageSubmit, (string)ImageSubmit.Content);
        ImageSubmit.IsEnabled = _runningImage == null ? !string.IsNullOrWhiteSpace(ImagePrompt.Text)
            : active != _runningImage || !_imageStop!.IsCancellationRequested;
        RefreshExpandedImageAction();
    }

    private async Task ShowOriginalAsync(ImageSession task, int version)
    {
        var path = _imageStore!.Output(task.Id);
        var initialStatus = ImageStatus.Text;
        if (!File.Exists(path) && task.State != ImageState.Completed && task.PreviewSha256 == null) return;
        try
        {
            using var stream = File.OpenRead(path);
            var verified = await ImageGenerationClient.VerifyAsync(path, task);
            if (verified == null) throw new InvalidDataException();
            if (_disposed || version != _previewVersion) return;
            if (task.State == ImageState.Completed)
            {
                if (task.Local is { } local)
                    task.Local = local with { Length = verified.Length, ModifiedTicks = verified.ModifiedTicks };
                else task.Result = task.Result! with { Sha256 = verified.Digest, Length = verified.Length, ModifiedTicks = verified.ModifiedTicks };
                // Do not erase a newer save warning while the original was decoding.
                if (ImageStatus.Text == initialStatus) SetImageStatus(ImageActivity(task).Text);
            }
            var preview = new BitmapImage();
            using var input = stream.AsRandomAccessStream();
            await preview.SetSourceAsync(input);
            if (version != _previewVersion || _disposed) return;
            ImagePreview.Source = preview;
            AutomationProperties.SetName(ImagePreview, string.IsNullOrWhiteSpace(task.Prompt) ? DisplayImageTitle(task) : task.Prompt);
            ImageIntroduction.Visibility = Visibility.Collapsed;
            ImageOpen.Visibility = Visibility.Visible;
            ArrangeImageTools();
            if (task.BatchSize > 1) _ = ShowImageThumbnailsAsync(task, version);
            ToolTipService.SetToolTip(ImageOpen, path);
            if (task.State != ImageState.Completed)
            {
                SetImageStatus(ImageActivity(task).Text + UiLanguage.Pick(" 已保留落盘图片，完成状态未确认。", " Saved image available. Completion unconfirmed."));
                if (task.PreviewSha256 == null)
                {
                    task.PreviewSha256 = verified.Digest;
                    SaveImages();
                }
            }
        }
        catch (Exception)
        {
            if (version == _previewVersion && !_disposed && (task.State == ImageState.Completed || task.PreviewSha256 != null))
                SetImageStatus(task.Local != null || string.IsNullOrWhiteSpace(task.Prompt)
                    ? UiLanguage.Pick("原图副本已移走、被替换或损坏。请恢复副本或重新导入。", "Original copy missing, replaced or damaged. Restore the copy or import again.")
                    : UiLanguage.Pick("原图已移走、被替换或损坏，可用原提示词重新生成。", "Original missing, replaced or damaged. You can generate again."));
        }
    }

    private async void ImageOpen_Click(object sender, RoutedEventArgs e)
    {
        var task = _images!.Active;
        var version = _previewVersion;
        var path = _imageStore!.Output(task.Id);
        if (await ImageGenerationClient.VerifyAsync(path, task) == null)
        {
            if (version == _previewVersion && !_disposed) BindImageTask();
            return;
        }
        if (version != _previewVersion || _disposed) return;
        try
        {
            // Use the decoded original at one image pixel per screen pixel.
            var scale = XamlRoot.RasterizationScale;
            var original = Identify(new Image
            {
                Source = ImagePreview.Source, Width = task.Settings.Width / scale, Height = task.Settings.Height / scale
            }, "ImageOriginal");
            AutomationProperties.SetName(original, string.IsNullOrWhiteSpace(task.Prompt) ? DisplayImageTitle(task) : task.Prompt);
            var viewer = Identify(new ScrollViewer
            {
                Content = original, IsTabStop = true, ZoomMode = ZoomMode.Enabled,
                MinZoomFactor = .15f, MaxZoomFactor = 4f,
                HorizontalScrollMode = ScrollMode.Enabled, HorizontalScrollBarVisibility = ScrollBarVisibility.Auto,
                VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
                Height = Math.Clamp(ActualHeight - 255, 180, 550)
            }, "ImageOriginalScroll");
            viewer.Loaded += (_, _) => viewer.ChangeView(viewer.ScrollableWidth / 2, viewer.ScrollableHeight / 2, null, true);
            var dialog = new ContentDialog
            {
                XamlRoot = XamlRoot, RequestedTheme = ActualTheme,
                Title = UiLanguage.Pick("原图 · ", "Original · ") + ImageSizeText(task.Settings),
                Tag = new FloatingPanel.Purpose("image-original"),
                Content = viewer, PrimaryButtonText = UiLanguage.Pick("用系统打开", "Open in default app"),
                SecondaryButtonText = UiLanguage.Pick("文件位置", "File location"),
                CloseButtonText = UiLanguage.Pick("返回", "Back"),
            };
            var result = await DialogAppearance.AllowPreviewDismiss(dialog).ShowAsync();
            if (result == ContentDialogResult.None || version != _previewVersion || _disposed) return;
            if (await ImageGenerationClient.VerifyAsync(path, task) == null)
            {
                if (version == _previewVersion && !_disposed) BindImageTask();
                return;
            }
            if (version == _previewVersion && !_disposed)
            {
                if (result == ContentDialogResult.Secondary)
                    ExplorerFileReveal.Show(path);
                else
                    Process.Start(new ProcessStartInfo(path) { UseShellExecute = true })?.Dispose();
            }
        }
        catch (Exception error) { SetImageStatus(UiLanguage.Pick("无法打开原图。", "Could not open original. ") + error.Message); }
    }

    private void ImageSubmit_Click(object sender, RoutedEventArgs e) => SubmitOrCancelImage();

    // A .104 transfer can mix material captions with prose. Only the Studio
    // owner has the source snapshots to identify it and offer a reversible edit.
    partial void ReviewStudioImage(ImageSession task, ref Task<bool>? review);
    private bool _reviewingImage;

    private async void SubmitOrCancelImage()
    {
        if (_disposed || !ShowingImages) return;
        if (_runningImage != null)
        {
            if (_images!.Active == _runningImage)
            {
                _imageStop!.Cancel();
                _imageProgress = BatchProgress(_runningImage) + UiLanguage.Pick("正在取消…", "Cancelling…");
                SetImageStatus(_imageProgress);
                UpdateImageAction();
            }
            else OpenImages(_runningImage.Id);
            return;
        }
        if (_reviewingImage || _creativeDialog || string.IsNullOrWhiteSpace(ImagePrompt.Text)) return;
        ImageSession? task;
        ImageApiApproval? approved = null;
        var next = _images!.Active;
        _reviewingImage = true;
        try
        {
            CaptureImageDraft(next);
            Task<bool>? review = null;
            ReviewStudioImage(next, ref review);
            if (review != null && !await review) return;
            if (!OwnsImage(next) || _runningImage != null || string.IsNullOrWhiteSpace(ImagePrompt.Text)) return;
            if (next.ApiScopeId == null && ImageStartConflict() is { } conflict)
            {
                SetImageStatus(conflict);
                return;
            }
            if (next.ApiScopeId is { } scope)
            {
                approved = await ConfirmImageApiAsync(next, scope);
                if (approved == null) return;
            }
            else if (next.DraftPlan is { Area: not null, Canvas: { } canvas } plan)
            {
                var request = (ImagePrompt.Text, next.DraftSettings, next.DraftCount, _previewVersion);
                var original = (await RepairSourceAsync(canvas)).Settings;
                if (!OwnsImage(next) || _runningImage != null || _creativeDialog || next.DraftPlan != plan ||
                    request != (ImagePrompt.Text, next.DraftSettings, next.DraftCount, _previewVersion)) return;
                if (original.Width != next.DraftSettings.Width || original.Height != next.DraftSettings.Height)
                {
                    SetImageStatus(original.IsValid
                        ? UiLanguage.Pick($"局部修正请保留原画幅 {original.Width} × {original.Height}。", $"Restore the original {original.Width} × {original.Height} size for a local edit.")
                        : UiLanguage.Pick("原图尺寸不支持局部修正。请点「调整选区」，另做适配副本后重新圈选。",
                            "This size cannot be used for a local edit. Choose Edit area, make a fitted copy and redraw the selection."));
                    return;
                }
            }
            if (next.ApiScopeId == null)
            {
                // A declined handoff is still the same draft. Do not create a
                // failed history item, reset a batch or send after an edit.
                var request = (ImagePrompt.Text, next.DraftSettings, next.DraftCount, next.DraftPlan, _previewVersion);
                await InspectModelsAsync(Resident.All, CancellationToken.None);
                if (!OwnsImage(next) || next.ApiScopeId != null || _runningImage != null || _creativeDialog ||
                    request != (ImagePrompt.Text, next.DraftSettings, next.DraftCount, next.DraftPlan, _previewVersion)) return;
                if (ImageStartConflict() is { } changed)
                {
                    SetImageStatus(changed);
                    return;
                }
            }
        }
        catch (Exception error)
        {
            if (OwnsImage(next)) SetImageStatus(error.Message);
            return;
        }
        finally { _reviewingImage = false; }
        try { task = _images.BeginAndSave(ImagePrompt.Text, () => SaveImages(), approved?.AsNewRequest == true); }
        catch (InvalidDataException error) { SetImageStatus(error.Message); return; }
        if (task == null) return;
        _imagePromptHistory.Record(task.Prompt);
        _runningImage = task;
        _imageStop = new();
        _imageElapsed.Restart();
        _imageProgress = BatchProgress(task) + (approved == null
            ? UiLanguage.Pick("正在启动本机生图程序…", "Starting local image generator…")
            : UiLanguage.Pick("正在请求生图服务…", "Requesting image…"));
        BindImageTask();
        _imageRun = GenerateImageAsync(task, _imageStop.Token, approved);
    }

    private static string BatchProgress(ImageSession task) => task.BatchSize > 1
        ? UiLanguage.Pick($"第 {task.BatchIndex}/{task.BatchSize} 张  ", $"{task.BatchIndex}/{task.BatchSize}  ") : "";

    private IProgress<string> ImageProgressFor(ImageSession task, CancellationToken token)
        => new Progress<string>(message =>
    {
        if (_disposed || task != _runningImage || token.IsCancellationRequested) return;
        _imageProgress = BatchProgress(task) + message;
        if (ShowingImages && _images!.Active == task) SetImageStatus(_imageProgress);
    });

    private string ImageTime => TaskTime(_imageElapsed.Elapsed);

    private void RefreshImageElapsed()
    {
        if (_disposed || !ShowingImages) return;
        var running = _runningImage != null && _images?.Active == _runningImage;
        ImageElapsed.Visibility = running ? Visibility.Visible : Visibility.Collapsed;
        ImageElapsed.Text = running ? ImageTime : "";
    }

    private async Task GenerateImageAsync(ImageSession task, CancellationToken token, ImageApiApproval? approval)
    {
        // One clock per submission, across pictures, page switches and periods
        // without callbacks. Keep ticks out of the live announcement region.
        var clock = DispatcherQueue.CreateTimer();
        clock.Interval = TimeSpan.FromSeconds(1);
        clock.IsRepeating = true;
        void Tick(Microsoft.UI.Dispatching.DispatcherQueueTimer sender, object args) => RefreshImageElapsed();
        clock.Tick += Tick;
        clock.Start();
        var stoppedForSave = false;
        bool SaveBatchStep()
        {
            if (SaveImages()) return true;
            stoppedForSave = true;
            return false;
        }
        try
        {
            while (true)
            {
                var result = approval == null && task.ApiScopeId == null
                    ? await ImageGenerationClient.RunAsync(_shared.Paths!.LocalChatRoot, task.Plan.Prepare(task.Prompt),
                        _imageStore!.Output(task.Id), task.Settings, ImageProgressFor(task, token), token, PrepareForLocalImageAsync)
                    : await RunImageApiAsync(task, approval ?? throw new InvalidOperationException(), token);
                _images!.Finish(task.Id, ImageState.Completed, result);
                if (token.IsCancellationRequested || _disposed || task.BatchIndex == task.BatchSize
                    || !SaveBatchStep() || _images.BeginNextAndSave(task, SaveBatchStep) is not { } next) break;
                task = _runningImage = next;
                _imageProgress = BatchProgress(task) + UiLanguage.Pick("正在准备…", "Preparing…");
                if (_images.Active == task) BindImageTask();
                else if (ShowingImages)
                {
                    RefreshImageChoices();
                    RefreshRailHistory();
                    UpdateStudioRecents();
                    if (_images.Active.BatchId == task.BatchId && ImagePreview.Source != null)
                        _ = ShowImageThumbnailsAsync(_images.Active, _previewVersion);
                }
            }
        }
        catch (Exception) when (token.IsCancellationRequested && task.ApiOutcome != ImageApiOutcome.Rejected)
        {
            _images!.Finish(task.Id, ImageState.Cancelled);
        }
        catch (Exception error) { _images!.Finish(task.Id, ImageState.Failed, error: error.Message); }
        finally
        {
            clock.Stop();
            clock.Tick -= Tick;
            _imageElapsed.Stop();
            _runningImage = null;
            RefreshImageElapsed();
            if (SettingsPanel.ShowingImageSettings) ShowImageSettings(ImageSettingsAction.Overview);
            _imageStop!.Dispose();
            _imageStop = null;
            if (_images!.Active == task) BindImageTask();
            else if (ShowingImages)
            {
                RefreshImageChoices();
                RefreshRailHistory();
                UpdateStudioRecents();
                UpdateImageAction();
                ArrangeImageTools();
                if (_images.Active.BatchId == task.BatchId && task.BatchSize > 1 && ImagePreview.Source != null)
                    _ = ShowImageThumbnailsAsync(_images.Active, _previewVersion);
            }
            if (SaveImages() && stoppedForSave && !_disposed && ShowingImages)
                SetImageStatus(UiLanguage.Pick("保存时出错，本组已停止。已完成的图片已保留。",
                    "A save error stopped the batch. Completed images were kept."));
        }
    }

    private ActivityStatus ImageActivity(ImageSession task) => task.State switch
    {
        ImageState.Running => new(task == _runningImage ? $"{_imageProgress}  {ImageTime}" : BatchProgress(task), ActivityKind.Running),
        ImageState.Failed => new(BatchProgress(task) + UiLanguage.Pick("生图失败。", "Generation failed. ") + task.Error + ImageApiBatchNotice(task), ActivityKind.Attention),
        ImageState.Interrupted => new(BatchProgress(task) + UiLanguage.Pick("生成已中断，提示词已保留。", "Interrupted. Prompt saved.") + ImageApiBatchNotice(task), ActivityKind.Attention),
        ImageState.Cancelled when task.ApiOutcome is ImageApiOutcome.Unknown or ImageApiOutcome.Received =>
            new(BatchProgress(task) + UiLanguage.Pick("已停止等待，请核对服务商记录。", "Stopped waiting. Check the provider record.")
                + ImageApiBatchNotice(task), ActivityKind.Attention),
        ImageState.Cancelled => new(BatchProgress(task) + UiLanguage.Pick("已取消生成", "Cancelled") + ImageApiBatchNotice(task)),
        ImageState.Completed when !MatchesOriginalFile(task) =>
            new(UiLanguage.Pick("原图已移走或发生变化，请核对。", "Original moved or changed. Check this image."), ActivityKind.Attention),
        ImageState.Completed when task.Local != null => new(PictureDescription(task)),
        ImageState.Completed => new(BatchProgress(task) + (task.ApiReceipt is { } label ? label + "  " : "") + PictureDescription(task) +
            UiLanguage.Pick($"  {task.Result!.Elapsed:0.##} 秒", $"  {task.Result!.Elapsed:0.##} s") +
            _images!.CopiedBatchNotice(task, !UiLanguage.IsEnglish)),
        _ => new(UiWorkspaceText.For(AppearanceController.Current, "image").Idle)
    };

    private string ImageApiBatchNotice(ImageSession task) => _images!.ApiBatchNotice(task, !UiLanguage.IsEnglish);

    // The task drawer polls every second. Use metadata here, verify the full hash and
    // decode before preview or launch, and accept a timestamp change only after that.
    private bool MatchesOriginalFile(ImageSession task)
    {
        var file = new FileInfo(_imageStore!.Output(task.Id));
        return file.Exists && file.Length == (task.Local?.Length ?? task.Result?.Length)
            && file.LastWriteTimeUtc.Ticks == (task.Local?.ModifiedTicks ?? task.Result?.ModifiedTicks);
    }
}
