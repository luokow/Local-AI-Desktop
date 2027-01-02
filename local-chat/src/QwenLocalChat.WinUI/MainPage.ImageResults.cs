using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using QwenLocalChat.Core;
using Windows.ApplicationModel.DataTransfer;
using Windows.Storage.Streams;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private int _comparisonVersion;
    private int _thumbnailVersion;
    private bool _imageFileAction;

    private void ClearRecentImages()
    {
        foreach (var image in new[] { RecentImageThumbnail, SecondRecentImageThumbnail })
        {
            image.Tag = image.Source = null;
            image.Visibility = Visibility.Collapsed;
        }
        RecentGlyph.Visibility = SecondRecentGlyph.Visibility = Visibility.Visible;
    }

    private static string ImageResultSource(ImageSession task) =>
        task.ApiReceipt ?? UiLanguage.Pick($"种子 {task.Result!.Seed}", $"Seed {task.Result!.Seed}");

    private async void ShowRecentImage(Button button, Image image, FontIcon icon, TextBlock detail)
    {
        var item = button.Tag as RailHistoryItem;
        var record = item?.Workspace == WorkspaceKind.Image
            ? _images?.Sessions.FirstOrDefault(s => s.Id == item.SessionId) : null;
        var session = record?.State == ImageState.Completed ? record : null;
        if (record != null && session == null)
        {
            var state = record.State == ImageState.Draft ? ArtText("草稿，尚未生成", "Draft (not generated)")
                : ImageActivity(record).Text;
            detail.Text = item!.Detail is { Length: > 0 } hint ? hint + "    " + state : state;
            detail.Visibility = Visibility.Visible;
            var label = item.Title + "  " + detail.Text;
            AutomationProperties.SetName(button, label);
            ToolTipService.SetToolTip(button, label);
        }
        if (session != null)
        {
            var description = session.Local != null ? PictureDescription(session) :
                BatchProgress(session) + ImageSizeText(session.Settings) + "  " + ImageResultSource(session);
            detail.Text = item!.Detail is { Length: > 0 } note ? note + "  " + description : description;
            var label = item.Title + "  " + detail.Text;
            AutomationProperties.SetName(button, label);
            ToolTipService.SetToolTip(button, label);
            detail.Visibility = Visibility.Visible;
        }
        if (session != null && image.Tag as string == session.Id && image.Source != null && MatchesOriginalFile(session)) return;
        image.Source = null;
        image.Visibility = Visibility.Collapsed;
        icon.Visibility = Visibility.Visible;
        image.Tag = session?.Id;
        if (session == null) return;
        var thumbnail = await ReadVerifiedImageAsync(_imageStore!.Output(session.Id), session, 180);
        if (_disposed || !IsImageHome || image.Tag as string != session.Id || button.Tag is not RailHistoryItem current
            || current.SessionId != session.Id || thumbnail == null) return;
        image.Source = thumbnail;
        AutomationProperties.SetName(image, session.Title);
        icon.Visibility = Visibility.Collapsed;
        image.Visibility = Visibility.Visible;
    }

    private void InitializeImageTools()
    {
        ImageCanvas.SizeChanged += (_, _) => ArrangeImageTools();
        ImagePreview.Tapped += (sender, args) =>
        {
            if (ImagePreview.Source != null && ImageOpen.Visibility == Visibility.Visible)
                ImageOpen_Click(sender, args);
        };
        ToolTipService.SetToolTip(ImagePreview, ImageOpen.Content);
        ImageCompare.Content = UiLanguage.Pick("对照图片", "Compare images");
        ImageExport.Content = UiLanguage.Pick("裁切导出", "Export");
        ImageToVideo.Content = UiLanguage.Pick("视频首帧", "To video");
        ToolTipService.SetToolTip(ImageToVideo,UiLanguage.Pick("用这张原画新建视频首帧草稿","Use as the first frame in a new video draft"));
        AutomationProperties.SetName(ImageInspector, UiLanguage.Pick("这张图片", "Image actions"));
        AutomationProperties.SetName(ImageCompareChoice, UiLanguage.Pick("选择对照图", "Comparison image"));
        AutomationProperties.SetName(ImageThumbnails, UiLanguage.Pick("同组图片", "Images in this batch"));
    }

    private bool IsCurrentImage(ImageSession task, int version) =>
        !_disposed && ShowingImages && _previewVersion == version && _images?.Active == task;

    private void ArrangeImageTools()
    {
        if (!ShowingImages || _images == null || ImageInspector == null) return;
        var task = _images.Active;
        var hasPicture = ImagePreview.Source != null;
        var comparing = ImageCompareHost.Visibility == Visibility.Visible;
        var extra = Math.Max(0, _reading.UiFontSize - 14);
        var inline = hasPicture && !comparing && ImageCanvas.ActualWidth >= 720 + extra * 12
            && ImageCanvas.ActualHeight >= 235 + extra * 5;
        ImageInspector.Visibility = inline ? Visibility.Visible : Visibility.Collapsed;
        ImageInspector.Width = (UiLanguage.IsEnglish ? 260 : 228) + extra * 6;
        ImageRetouch.Visibility = ImageSecondaryDestinations.Visibility = ImageDestinations.Visibility = task.State == ImageState.Completed ? Visibility.Visible : Visibility.Collapsed;
        var canCompare = hasPicture && _images.Sessions.Any(s => s != task && s.State == ImageState.Completed);
        ImageCompare.Visibility = canCompare ? Visibility.Visible : Visibility.Collapsed;
        ImageToVideo.Visibility = VideoModeItem.Visibility;
        ImageResultTitle.Text = task.BatchSize > 1 ?
            UiLanguage.Pick($"本组图片  {task.BatchIndex} / {task.BatchSize}", $"Batch  {task.BatchIndex} / {task.BatchSize}")
            : UiLanguage.Pick("这张图片", "This image");
        ImageResultHint.Text = UiLanguage.Pick("另起草稿会保留原图和未提交的修改。", "A new draft keeps the original image and any unsent edits.");
        if (task.Result?.Conditioning is { } proof)
            ImageResultHint.Text = proof.Protected is int protectedCount
                ? UiLanguage.Pick($"保护区改动 0 / {protectedCount:N0} 像素。可对照原图和模型直出。", $"Protected {protectedCount:N0} pixels. Compare with the raw image.")
                : UiLanguage.Pick($"模型已读取 {proof.References.Length} 张参考图。细节请对照原件。", $"Model read {proof.References.Length} references. Compare details.");
        ImageFork.Visibility = task.Local == null ? Visibility.Visible : Visibility.Collapsed;
        ImageFork.Content = task.ApiReceipt == null ? UiLanguage.Pick("沿用参数", "Reuse seed") : UiLanguage.Pick("沿用原稿","Reuse draft");
        ToolTipService.SetToolTip(ImageFork, task.ApiReceipt == null
            ? UiLanguage.Pick("复制原提示词、实际种子和参数；保留下一稿，不会自动生成。",
                "Use the original prompt, actual seed and settings. Your edits stay here. No generation starts.")
            : UiLanguage.Pick("复制原提示词、参考图和尺寸。新稿默认用本机，生成前可以改选 API。",
                "Copy the original prompt, references and size. The draft starts locally. You can choose an API before generating."));
        if (task.Local != null) ImageResultHint.Text = LocalOrigin(task.Local.Origin) + ArtText(" · 保留独立原件，未调用模型。"," · Saved separately, no generation.");
        var draft = task.State == ImageState.Draft;
        var parent = task.ParentId != null && _images.Sessions.Any(s => s.Id == task.ParentId);
        var chat = task.ChatSource != null && _reading.Workspaces.ChatVisible;
        ImageActions.Visibility = task.State == ImageState.Running || draft && !parent && !chat
            ? Visibility.Collapsed : Visibility.Visible;
        ImageActions.Content = comparing ? UiLanguage.Pick("结束对照", "Done")
            : draft && !parent && chat ? UiLanguage.Pick("回原对话", "Open chat")
            : draft ? UiLanguage.Pick("回原记录", "Source")
            : inline ? UiLanguage.Pick("更多", "More") : UiLanguage.Pick("图片操作", "Actions");
        var small = ImageCanvas.ActualWidth < 515 + 10 * extra;
        ImageStatusHost.ColumnSpacing = small ? 4 : 12;
        ImageOpen.Content = small ? UiLanguage.Pick("原图", "View") : UiLanguage.Pick("打开原图", "Open original");
        AutomationProperties.SetName(ImageOpen, UiLanguage.Pick("打开原图", "Open original"));
    }

    private static async Task<BitmapImage?> ReadVerifiedImageAsync(string path, ImageSession task, int decodeWidth)
    {
        try
        {
            using var file = File.OpenRead(path);
            if (await ImageGenerationClient.VerifyAsync(path, task) == null) return null;
            using var input = file.AsRandomAccessStream();
            var image = new BitmapImage { DecodePixelWidth = decodeWidth };
            await image.SetSourceAsync(input);
            return image;
        }
        catch (Exception error) { System.Diagnostics.Trace.WriteLine(error); return null; }
    }

    private async Task ShowImageThumbnailsAsync(ImageSession task, int version)
    {
        var request = ++_thumbnailVersion;
        var peers = _images!.Sessions.Where(s => s.BatchId == task.BatchId && s.State == ImageState.Completed)
            .OrderBy(s => s.BatchIndex).ToArray();
        ImageThumbnails.Children.Clear();
        ImageThumbnails.Visibility = Visibility.Collapsed;
        if (peers.Length < 2) return;
        ImageThumbnails.ColumnDefinitions.Clear();
        foreach (var item in peers)
        {
            var view = new Image { Stretch = Stretch.UniformToFill };
            var button = Identify(new Button
            {
                Content = view, Padding = new Thickness(2), Height = 46, MinWidth = 0,
                HorizontalAlignment = HorizontalAlignment.Stretch,
                HorizontalContentAlignment = HorizontalAlignment.Stretch,
                VerticalContentAlignment = VerticalAlignment.Stretch,
                Style = (Style)Application.Current.Resources["ToolbarButtonStyle"]
            }, "ImageSibling_" + item.Id);
            var label = BatchProgress(item) + ImageResultSource(item);
            AutomationProperties.SetName(button, label);
            ToolTipService.SetToolTip(button, label);
            if (item == task)
            {
                button.BorderBrush = (Brush)Application.Current.Resources["AccentBrush"];
                button.BorderThickness = new Thickness(2);
                view.Source = ImagePreview.Source;
            }
            else
            {
                button.Click += (_, _) => { if (IsCurrentImage(task, version)) OpenImages(item.Id); };
                view.Source = await ReadVerifiedImageAsync(_imageStore!.Output(item.Id), item, 108);
                if (!IsCurrentImage(task, version) || request != _thumbnailVersion) return;
                if (view.Source == null) button.Content = item.BatchIndex.ToString();
            }
            Grid.SetColumn(button, ImageThumbnails.ColumnDefinitions.Count);
            ImageThumbnails.ColumnDefinitions.Add(new ColumnDefinition());
            ImageThumbnails.Children.Add(button);
        }
        ImageThumbnails.Visibility = Visibility.Visible;
    }

    private void ImageFork_Click(object sender, RoutedEventArgs e) => ForkImage(true);

    private async void ImageToVideo_Click(object sender, RoutedEventArgs e)
    {
        if (_imageFileAction || _images?.Active is not { } task || ImagePreview.Source == null ||
            VideoModeItem.Visibility != Visibility.Visible) return;
        var version = _previewVersion;
        _imageFileAction = true;
        try
        {
            var path = _imageStore!.Output(task.Id);
            using var file = File.OpenRead(path);
            var verified = await ImageGenerationClient.VerifyAsync(path, task);
            if (!IsCurrentImage(task, version) || VideoModeItem.Visibility != Visibility.Visible) return;
            if (verified == null) { BindImageTask(); return; }
            if (!SaveImages()) return;
            EnsureVideoPanel();
            var source = PicturePiece(task);
            VideoPanel.CreateFirstFrameDraft(path, source.Version, task.Prompt,commit:DirectTransfer(source,StudioArea.Video));
            ModeSelector.SelectedItem = VideoModeItem;
            if (SelectedWorkspace == VideoModeItem)
                VideoPanel.ShowWorkspaceNotice(UiLanguage.Pick("已用这张图新建视频草稿。写下动作和运镜后再生成。",
                    "First frame added to a new video draft. Describe the motion before generating."));
        }
        catch (Exception error)
        {
            if (IsCurrentImage(task, version))
                SetImageStatus(UiLanguage.Pick("未能将原图用作视频首帧。", "Could not use this image as a first frame. ") + error.Message);
        }
        finally { _imageFileAction = false; }
    }

    private void ForkImage(bool reuseSeed)
    {
        if (!ShowingImages || _images?.Active is not { } source || source.State is ImageState.Draft or ImageState.Running) return;
        var draft = _images.Fork(source, reuseSeed);
        if (!SaveImages())
        {
            _images.Sessions.Remove(draft);
            _images.Select(source.Id);
            return;
        }
        BindImageTask();
        ImagePrompt.Focus(FocusState.Programmatic);
        ImagePrompt.SelectionStart = ImagePrompt.Text.Length;
    }

    private void CloseImageComparison()
    {
        ++_comparisonVersion;
        ImageCompareHost.Visibility = Visibility.Collapsed;
        ImageComparePreview.Visibility = Visibility.Collapsed;
        ImageArtworkPair.ColumnSpacing = 0;
        ImageComparePreview.Source = null;
        ImageCompareChoice.ItemsSource = null;
        ImageArtworkPair.ColumnDefinitions[1].Width = GridLength.Auto;
    }

    private void ImageCompare_Click(object sender, RoutedEventArgs e)
    {
        if (!ShowingImages || _images?.Active is not { } task || ImagePreview.Source == null) return;
        var candidates = _images.Sessions.Where(s => s != task && s.State == ImageState.Completed)
            .OrderByDescending(s => s.Id == task.ParentId)
            .ThenByDescending(s => task.BatchId != null && s.BatchId == task.BatchId)
            .ThenByDescending(s => s.UpdatedAt)
            .ToArray();
        if (candidates.Length == 0) return;
        ImageCompareChoice.ItemsSource = ImageChoices(candidates);
        ImageCurrentLabel.Text = UiLanguage.Pick("当前图  ·  ", "Current  ·  ") + task.Title;
        ImageCurrentCaption.Text = PictureDescription(task);
        ToolTipService.SetToolTip(ImageCurrentLabel, task.Prompt);
        ToolTipService.SetToolTip(ImageCurrentCaption, ImageCurrentCaption.Text);
        ImageArtworkPair.ColumnSpacing = 12;
        ImageArtworkPair.ColumnDefinitions[1].Width = new GridLength(1, GridUnitType.Star);
        ImageComparePreview.Visibility = Visibility.Visible;
        ImageCompareHost.Visibility = Visibility.Visible;
        ImageCompareChoice.SelectedIndex = 0;
        ArrangeImageTools();
        ImageCompareChoice.Focus(FocusState.Programmatic);
    }

    private async void ImageCompareChoice_Changed(object sender, SelectionChangedEventArgs e)
    {
        var version = ++_comparisonVersion;
        if (ImageCompareHost.Visibility != Visibility.Visible ||
            ImageCompareChoice.SelectedItem is not SessionPickerItem<ImageSession> selected) return;
        var other = selected.Session;
        ImageComparePreview.Source = null;
        ImageCompareCaption.Text = UiLanguage.Pick("正在核对原图…", "Checking the original…");
        var preview = await ReadVerifiedImageAsync(_imageStore!.Output(other.Id), other, Math.Min(other.Settings.Width, 1024));
        if (_disposed || !ShowingImages || version != _comparisonVersion) return;
        ImageComparePreview.Source = preview;
        AutomationProperties.SetName(ImageComparePreview, other.Prompt);
        ImageCompareCaption.Text = preview == null ? UiLanguage.Pick("对照图已移走或发生变化。", "Comparison image missing or changed.")
            : PictureDescription(other);
        ToolTipService.SetToolTip(ImageCompareCaption, ImageCompareCaption.Text + "\n" + other.Prompt);
    }

    private void ImageActions_Click(object sender, RoutedEventArgs e)
    {
        if (!ShowingImages || _images?.Active is not { } task) return;
        if (ImageCompareHost.Visibility == Visibility.Visible)
        {
            CloseImageComparison();
            ArrangeImageTools();
            return;
        }
        if (task.State == ImageState.Draft)
        {
            if (task.ParentId != null && _images.Sessions.Any(s => s.Id == task.ParentId)) OpenImages(task.ParentId);
            else if (task.ChatSource != null) OpenImageChatSource(task.ChatSource);
            return;
        }
        var version = _previewVersion;
        QueueWorkspaceMenu(ImageActions, menu => PopulateImageActions(menu, task, version, sender, e));
    }

    private void PopulateImageActions(MenuFlyout menu, ImageSession task, int version, object sender, RoutedEventArgs e)
    {
        if (_images == null || !IsCurrentImage(task, version)) return;
        void Add(string id, object caption, Action action)
        {
            var entry = Identify(new MenuFlyoutItem { Text = (string)caption }, id);
            entry.Click += (_, _) => DispatcherQueue.TryEnqueue(() => { if (IsCurrentImage(task, version)) action(); });
            menu.Items.Add(entry);
        }
        var hasPicture = ImagePreview.Source != null;
        if (_images.CanContinueUnsent(task))
            Add("ImageContinueUnsent", UiLanguage.Pick("准备未发送的图片", "Prepare unsent images"), () =>
            {
                var previousId = _images.ActiveId;
                var prior = task.UnsentContinuationId;
                var continuation = _images.ContinueUnsent(task);
                if (continuation == null)
                {
                    SetImageStatus(task.ApiOutcome == ImageApiOutcome.Unknown
                        ? UiLanguage.Pick("没有可继续的未发送图片。结果未知的请求请先向服务商核对。",
                            "No unsent images can be continued. Check unknown requests with the provider.")
                        : UiLanguage.Pick("没有可继续的未发送图片。请核对本组记录和已有的续稿。",
                            "No unsent images can be continued. Check this batch and any existing continuation."));
                    return;
                }
                _images.Select(continuation.Id);
                if (!SaveImages())
                {
                    _images.Select(previousId);
                    if (prior == null) _images.Sessions.Remove(continuation);
                    task.UnsentContinuationId = prior;
                    SetImageStatus(UiLanguage.Pick("未能保存继续稿，尚未发送。", "Could not save the continuation. Nothing was sent."));
                    return;
                }
                BindImageTask();
                SetImageStatus(UiLanguage.Pick("已准备未发送的图片。请核对草稿并确认后生成。", "Prepared the unsent images. Review the draft and confirm before generating."));
            });
        Add("ImageImportFile", ArtText("打开图片修改…","Open image to edit…"), () => RunCreative("ImageImport"));
        Add("ImagePromptFields", PromptFieldCaption(StarterWorkspace.Image), OpenPromptFields);
        if (ImageInspector.Visibility != Visibility.Visible)
        {
            if (task.Local == null) Add("ImageCompactFork", ImageFork.Content, () => ForkImage(true));
            if (ImageCompare.Visibility == Visibility.Visible)
                Add("ImageCompactCompare", ImageCompare.Content, () => ImageCompare_Click(sender, e));
            if (hasPicture)
            {
                Add("ImageCompactExport", ImageExport.Content, () => ImageExport_Click(sender, e));
                if (VideoModeItem.Visibility == Visibility.Visible)
                    Add("ImageCompactVideo", ImageToVideo.Content, () => ImageToVideo_Click(sender, e));
            }
        }
        if (hasPicture && task.State == ImageState.Completed)
        {
            if (ImageInspector.Visibility != Visibility.Visible)
                foreach (var button in new[] { ImageRevise, ImageContinue, ImageBorrow, ImageRepair, ImageSavePart, ImageSequence, ImageRetouch })
                    Add("Compact" + button.Name, button.Content, () => ImageCreative_Click(button, e));
            if (task.Result?.Conditioning?.MaskSha256 != null || task.Result?.ApiEditProof != null)
                Add("ImageEditProof", UiLanguage.Pick("原图、直出与修正版", "Original, raw and final"), () => RunCreative("ImageEditProof"));
            Add("ArchivePicture", ArtText("另存图片与做法…", "Save picture and recipe…"),
                () => RunStudio(() => ArchiveActionAsync(() => ExportArchiveAsync(ArchiveKind.Picture, task.Id, task))));
            Add("ImagePinIdea", _images.InspirationId == task.Id ? UiLanguage.Pick("跟随最近成图", "Follow latest picture") :
                UiLanguage.Pick("设为生图首页灵感", "Use as home inspiration"), () => RunCreative("ImagePinIdea"));
        }
        if (task.Local == null && task.ApiReceipt == null) Add("ImageRandomFork", UiLanguage.Pick("换随机种子起稿", "Draft with a random seed"), () => ForkImage(false));
        if (task.ParentId is { } id && _images.Sessions.Any(s => s.Id == id))
            Add("ImageSource", UiLanguage.Pick("回原记录", "Open source record"), () => OpenImages(id));
        if (task.ChatSource is { } source && _reading.Workspaces.ChatVisible)
            Add("ImageChatSource", UiLanguage.Pick("回原对话", "Open source chat"), () => OpenImageChatSource(source));
        if (task.Local == null) Add("ImageCopyPrompt", UiLanguage.Pick("复制原提示词", "Copy original prompt"), () => CopyImageText(task.Prompt));
        if (task.Local == null) Add("ImageCopySettings", UiLanguage.Pick("复制提示词和参数", "Copy prompt and settings"), () =>
            CopyImageText(task.Prompt + "\n\n" + (task.ApiReceipt ?? ImageModelName) + "  " +
                PictureDescription(task)));
        if (hasPicture)
            Add("ImageCopyPixels", UiLanguage.Pick("复制图片", "Copy image"), () => CopyImagePixels(task, version));
    }

    private void CopyImageText(string text)
    {
        try
        {
            var package = new DataPackage();
            package.SetText(text);
            Clipboard.SetContent(package);
            SetImageStatus(UiLanguage.Pick("已复制文字。", "Text copied."));
        }
        catch (Exception error) { SetImageStatus(UiLanguage.Pick("未能复制。", "Copy failed. ") + error.Message); }
    }

    private async void CopyImagePixels(ImageSession task, int version)
    {
        if (_imageFileAction) return;
        _imageFileAction = true;
        try
        {
            var image = await EncodeImageCopyAsync(task, ImageEdit.Original, false);
            if (!IsCurrentImage(task, version)) return;
            var package = new DataPackage();
            package.SetBitmap(RandomAccessStreamReference.CreateFromStream(image.AsRandomAccessStream()));
            Clipboard.SetContent(package);
            SetImageStatus(UiLanguage.Pick("已复制图片。", "Image copied."));
        }
        catch (Exception error)
        {
            if (IsCurrentImage(task, version)) SetImageStatus(UiLanguage.Pick("未能复制图片。", "Copy failed. ") + error.Message);
        }
        finally { _imageFileAction = false; }
    }
}
