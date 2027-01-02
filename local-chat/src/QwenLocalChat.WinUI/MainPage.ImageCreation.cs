using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private bool _creativeDialog;
    private static string ArtText(string zh, string en) => UiLanguage.Pick(zh, en);
    private static string MaterialLabel(MaterialKind kind) => kind switch
    {
        MaterialKind.Person => ArtText("人物", "Person"), MaterialKind.Outfit => ArtText("造型", "Outfit"),
        MaterialKind.Scene => ArtText("场景", "Scene"), MaterialKind.Object => ArtText("物件", "Object"),
        MaterialKind.Style => ArtText("风格", "Style"), MaterialKind.PersonView => ArtText("补充角度","Extra view"),
        _ => ArtText("构图", "Layout")
    };

    private static Button ArtCommand(string id, string caption, Action? execute = null)
    {
        var button = Identify(new Button { Content = caption, Style = (Style)Application.Current.Resources["ToolbarButtonStyle"],
            HorizontalAlignment = HorizontalAlignment.Stretch, MinWidth = 0 }, id);
        AutomationProperties.SetName(button, caption);
        if (execute != null) button.Click += (_, _) => execute();
        return button;
    }

    private static TextBlock ArtNote(string text, string id = "")
    {
        var note = ChatNote(text);
        note.TextWrapping = TextWrapping.Wrap;
        if (id != "") Identify(note, id);
        return note;
    }

    private static Grid ArtPair(FrameworkElement first, FrameworkElement second)
    {
        var pair = new Grid { ColumnSpacing = 8 };
        pair.ColumnDefinitions.Add(new());
        pair.ColumnDefinitions.Add(new());
        Grid.SetColumn(second, 1);
        pair.Children.Add(first);
        pair.Children.Add(second);
        return pair;
    }

    private ContentDialog ArtDialog(string name, string title, StackPanel body, string primary = "")
    {
        var dialog = new ContentDialog
        {
            XamlRoot = XamlRoot, RequestedTheme = ActualTheme, Tag = new FloatingPanel.Purpose("image-" + name),
            Title = title, Content = new ScrollViewer
            {
                Style = (Style)Application.Current.Resources["FormScrollViewerStyle"], Content = body,
                MaxHeight = Math.Clamp(ActualHeight - 220, 140, 640),
                HorizontalScrollMode = ScrollMode.Disabled, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled
            },
            PrimaryButtonText = primary, CloseButtonText = primary.Length == 0 ? ArtText("关闭", "Close") : ArtText("取消", "Cancel")
        };
        if (name is "Inputs" or "Proof" or "People" or "StudioProblem") DialogAppearance.AllowPreviewDismiss(dialog);
        return Identify(dialog, "Art" + name);
    }

    // Keep only the local dialog's controls adjacent to its buttons. The original
    // viewport height still limits the combined content on short windows.
    private static void ArtDialogFooter(ContentDialog dialog,FrameworkElement footer)
    {
        var list = (ScrollViewer)dialog.Content;
        var panel = new Grid { MaxHeight = list.MaxHeight };
        panel.RowDefinitions.Add(new());
        panel.RowDefinitions.Add(new() { Height = GridLength.Auto });
        Grid.SetRow(footer,1);
        dialog.Content = panel;
        panel.Children.Add(list);
        panel.Children.Add(footer);
    }

    private static string SamplePicture(string key) => Path.Combine(AppContext.BaseDirectory, "ImageHost", key + ".png");

    private void InitializeCreationTools()
    {
        ImageCamera.Content = ArtText("机位与视线","Camera");
        ImageMaterialsLabel.Text = ArtText("素材", "Materials");
        AutomationProperties.SetName(ImageMaterials, ArtText("我的素材与镜头", "My materials and camera"));
        ToolTipService.SetToolTip(ImageMaterials, ArtText("让模型看图 · 选择人物、造型、场景或机位", "Use pictures, outfits, scenes or camera directions"));
        ImageRetouch.Content = ArtText("排字与原件合成","Lettering & compositing");
        ImageRevise.Content = ArtText("改这张", "Revise");
        ImageContinue.Content = ArtText("下一张", "Next image");
        ToolTipService.SetToolTip(ImageContinue, ArtText("沿用保留的素材，为下一张图另起草稿。", "Start a draft for the next image using the materials you kept."));
        ImageContinueLabel.Text = ArtText("另起画稿", "New image draft");
        ImageBorrow.Content = ArtText("拿去另画", "Borrow");
        ImageRepair.Content = ArtText("圈选修正", "Local edit");
        ImageSavePart.Content = ArtText("留下素材", "Save part");
        ImageSequence.Content = ArtText("画组与版本", "Versions");
        ImageMoreIdeas.Content = ArtText("更多灵感 …", "More ideas …");
        ImageViewIdea.Content = ArtText("换个视角", "Change view");
        ImageWorldIdea.Content = ArtText("换个世界", "Change world");
        ImageSceneIdea.Content = ArtText("只留场景", "Keep setting");
    }

    private static async Task<BitmapImage> ReadArtAsync(string path, string? expected = null, int width = 440)
    {
        using var file = File.OpenRead(path);
        if (expected != null && !ImageSessionStore.Matches(path, expected)) throw new InvalidDataException(
            ArtText("参考图已变化，请重新选择。", "Reference changed. Select it again."));
        using var input = file.AsRandomAccessStream();
        var picture = new BitmapImage { DecodePixelWidth = width };
        await picture.SetSourceAsync(input);
        return picture;
    }

    private void ImagePicks_Resize(object sender, SizeChangedEventArgs e)
    {
        if (ImagePickItems == null || ImagePickHost == null || ImagePickMore == null) return;
        // Keep the full strip measured for later window resizes. A visible
        // menu replaces it when the last thumbnail would be clipped.
        var overflow = ImagePickItems.ActualWidth > ImagePickHost.ActualWidth + 1;
        ImagePickScroll.Opacity = overflow ? 0 : 1;
        ImagePickScroll.IsHitTestVisible = !overflow;
        ImagePickScroll.IsTabStop = !overflow;
        foreach (var button in ImagePickItems.Children.OfType<Button>()) button.IsTabStop = !overflow;
        ImagePickMore.Visibility = overflow ? Visibility.Visible : Visibility.Collapsed;
    }

    private void ImagePickMore_Click(object sender, RoutedEventArgs e)
    {
        if (_images?.Active is not { } task) return;
        QueueWorkspaceMenu(ImagePickMore, menu => PopulateImageMaterials(menu, task));
    }

    private void PopulateImageMaterials(MenuFlyout menu, ImageSession task)
    {
        if (!OwnsImage(task)) return;
        void Entry(string text,string command)
        {
            var item = Identify(new MenuFlyoutItem { Text = text },"PickMenu"+command);
            item.Click += (_,_) => DispatcherQueue.TryEnqueue(() => { if (OwnsImage(task)) RunCreative(command); });
            menu.Items.Add(item);
        }
        if (task.DraftPlan.Canvas != null) Entry(ArtText("原画与选区","Original and selection"),"ImageAdjustArea");
        Entry(ArtText("选择人物、造型与素材","Choose materials"),"ImageMaterials");
    }

    private async void RefreshCreativeContext(ImageSession task, int version)
    {
        ImagePickItems.Children.Clear();
        ImageDraftMaterials.Children.Clear();
        var showReferences = IsImageDraftDetails;
        ImageDraftMaterials.Visibility = Visibility.Collapsed;
        if (showReferences) ImageDraftText.Visibility = Visibility.Visible;
        var plan = task.DraftPlan;
        ImagePicks.Visibility = plan.HasContent || task.Plan.HasContent ? Visibility.Visible : Visibility.Collapsed;
        ImageReceiptPreview.Content = task.State == ImageState.Completed ? ArtText("查看用图", "Inputs") : ArtText("预览请求", "Preview");
        ImageCamera.Visibility = plan.Area == null && plan.HasContent ? Visibility.Visible : Visibility.Collapsed;
        ImageCamera.IsEnabled = ImagePickMore.IsEnabled = task != _runningImage;
        ImagePickMore.Content = ArtText("用图…","Pictures…");
        var thumbnails = new List<(Image Thumbnail, Image? Reference, string Path, string Hash)>();
        void Add(string name, string? path, string? digest, Action action, string? roles = null)
        {
            var strip = new StackPanel { Spacing = 6, Orientation = Orientation.Horizontal };
            Image? reference = null;
            if (showReferences)
            {
                var index = ImageDraftMaterials.Children.Count;
                var row = new Grid { ColumnSpacing = 14 };
                row.ColumnDefinitions.Add(new() { Width = GridLength.Auto });
                row.ColumnDefinitions.Add(new());
                if (path != null && digest != null)
                {
                    reference = Identify(new Image { Width = 84, Height = 84, Stretch = Stretch.Uniform },
                        "ImageDraftReference" + index);
                    AutomationProperties.SetName(reference, name);
                    row.Children.Add(reference);
                }
                var label = ArtNote(roles ?? name, "ImageDraftRole" + index);
                label.VerticalAlignment = VerticalAlignment.Center;
                Grid.SetColumn(label, 1);
                row.Children.Add(label);
                ImageDraftMaterials.Children.Add(row);
                ImageDraftMaterials.Visibility = Visibility.Visible;
                if (string.IsNullOrWhiteSpace(task.Draft)) ImageDraftText.Visibility = Visibility.Collapsed;
            }
            if (path != null && digest != null)
            {
                var pic = new Image { Width = 32, Height = 32, Stretch = Stretch.Uniform };
                strip.Children.Add(pic);
                thumbnails.Add((pic,reference,path,digest));
            }
            strip.Children.Add(new TextBlock { Text = name, MaxWidth = 180, VerticalAlignment = VerticalAlignment.Center,
                TextTrimming = TextTrimming.CharacterEllipsis });
            var button = ArtCommand("ImagePick" + ImagePickItems.Children.Count, name, action);
            button.Content = strip;
            button.Padding = new Thickness(6,2,6,2);
            button.IsEnabled = task != _runningImage;
            ToolTipService.SetToolTip(button,name);
            ImagePickItems.Children.Add(button);
        }
        try
        {
            if (plan.Canvas is { } origin)
                Add(plan.Area == null ? ArtText("原画", "Original") : ArtText("调整选区", "Edit area"),
                    _imageStore!.Output(origin.Id), origin.Sha256, () => RunCreative("ImageAdjustArea"));
            foreach (var group in plan.SelectedInputs().GroupBy(m => m.TextOnly ? m.Id : m.Sha256))
            {
                var person = group.FirstOrDefault(m => m.Kind == MaterialKind.Person);
                var label = person != null && group.Any(m => m.Kind == MaterialKind.Outfit && m.PersonId == person.Id) ?
                    person.Name + ArtText(" · 含造型"," · Outfit") : group.First().Name + " · " + MaterialLabel(group.First().Kind);
                bool text = group.First().TextOnly;
                var details = string.Join("\n",group.Select(m => MaterialLabel(m.Kind)+" · "+m.Name));
                Add(text ? ArtText("文字 · ","Text · ") + label : label,text ? null : _imageStore!.AssetPath(group.Key),
                    text ? null : group.Key, () => RunCreative("ImageMaterials"), details);
                var button = ImagePickItems.Children.Last();
                ToolTipService.SetToolTip(button,details);
                AutomationProperties.SetName(button,details);
            }
            ImagePickMore.Content = ArtText($"素材 {ImagePickItems.Children.Count}…",$"{ImagePickItems.Children.Count} items…");
            if (IsImageHome && task.ParentId == null && task.ChatSource == null && !task.FromWorkspace)
            {
                var own = HomeIdeaSource;
                ImageInspirationPicture.Source = ImageContinueThumbnail.Source = null;
                ImageContinueShortcut.Tag = own?.Id;
                ImageContinueSourceTitle.Text = own == null ? "" : ImageHome.Caption(own,!UiLanguage.IsEnglish);
                var from = ImageContinueLabel.Text + " · " + ImageContinueSourceTitle.Text;
                AutomationProperties.SetName(ImageContinueShortcut, from);
                var help = ArtText("用这张灵感图准备可编辑的画稿，保留原图，不自动生成。",
                    "Prepare an editable draft from this inspiration. The original is kept. Nothing is generated.");
                ToolTipService.SetToolTip(ImageContinueShortcut, from + "\n" + help);
                AutomationProperties.SetHelpText(ImageContinueShortcut, help);
                ImageInspirationTitle.Text = own == null ? ArtText("示例 · 末班渡船", "Sample · The last ferry")
                    : ArtText("我的画 · ", "My image · ") + ImageHome.Caption(own,!UiLanguage.IsEnglish);
                var suggestion = own == null ? ArtText("奔向最后一班船", "Run for the ferry") :
                    ImageHome.Draft(ImageHomeContinuation.Next,own.Prompt,own.NextMaterials,!UiLanguage.IsEnglish).Split('。','.')[0];
                bool bareScene = own != null && !ImageHome.Continue(own,ImageHomeContinuation.Scene).Materials.Any(m => !m.TextOnly);
                ImageSceneIdea.Content = bareScene ? ArtText("只留场景 · 文字","Scene · Text only") : ArtText("只留场景","Keep setting");
                ImageStoryText.Text = ImageContinueLabel.Text + " · " + suggestion;
                AutomationProperties.SetName(ImageStoryIdea,ImageStoryText.Text);
                ToolTipService.SetToolTip(ImageStoryIdea,ImageStoryText.Text);
                var picture = own == null ? await ReadArtAsync(SamplePicture("station"),width:240)
                    : await ReadVerifiedImageAsync(_imageStore!.Output(own.Id),own,240);
                if (!IsCurrentImage(task, version)) return;
                if (own?.Id == HomeIdeaSource?.Id)
                {
                    ImageInspirationPicture.Source = picture;
                    if (own != null) ImageContinueThumbnail.Source = picture;
                }
            }
            foreach (var (thumb,reference,path,hash) in thumbnails)
            {
                if (!IsCurrentImage(task,version)) return;
                try
                {
                    var picture = await ReadArtAsync(path,hash,reference == null ? 80 : 220);
                    if (!IsCurrentImage(task,version)) return;
                    thumb.Source = picture;
                    if (reference != null) reference.Source = picture;
                }
                catch (Exception) when (!_disposed)
                {
                    if (reference != null) reference.Visibility = Visibility.Collapsed;
                    if (IsCurrentImage(task,version)) SetImageStatus(ArtText("有参考图丢失或已变化。打开「素材」重新选择或移除。", "A reference changed. Replace or remove it in Materials."));
                }
            }
        }
        catch (Exception error)
        {
            if (IsCurrentImage(task,version)) SetImageStatus(error.Message);
        }
    }

    private void ImageMoreIdeas_Click(object sender, RoutedEventArgs args)
        => QueueWorkspaceMenu(ImageMoreIdeas, PopulateImageIdeas);

    private bool ImageIdeaIsDirect(Button button) =>
        ImageInspiration.Visibility == Visibility.Visible && button.Visibility == Visibility.Visible;

    private void PopulateImageIdeas(MenuFlyout menu)
    {
        if (!CanStartImageIdea || StudioHomeSessionId is not string session) return;
        foreach (var (id, button) in new[] { ("ViewIdea",ImageViewIdea), ("WorldIdea",ImageWorldIdea), ("SceneIdea",ImageSceneIdea) })
        {
            if (ImageIdeaIsDirect(button)) continue;
            var choice = new MenuFlyoutItem { Text = button.Content.ToString() };
            AutomationProperties.SetAutomationId(choice,"ArtMore"+id);
            choice.Click += (_,_) => DispatcherQueue.TryEnqueue(() => { if (!_disposed && CanStartImageIdea && StudioHomeSessionId == session) RunCreative(id); });
            menu.Items.Add(choice);
        }
    }

    private void ImageStoryIdea_Click(object sender, RoutedEventArgs e)
    {
        if (!CanStartImageIdea) return;
        // A completion or a history edit can change the default inspiration
        // between displaying the shortcut and invoking it.
        if (ReferenceEquals(sender, ImageContinueShortcut) && (ImageContinueShortcut.Tag is not string id || id != HomeIdeaSource?.Id))
        {
            BindImageTask();
            return;
        }
        RunCreative("StoryIdea");
    }
    private void ImageViewIdea_Click(object sender, RoutedEventArgs e) => RunCreative("ViewIdea");
    private void ImageWorldIdea_Click(object sender, RoutedEventArgs e) => RunCreative("WorldIdea");
    private void ImageSceneIdea_Click(object sender, RoutedEventArgs e) => RunCreative("SceneIdea");
    private void ImageCreative_Click(object sender, RoutedEventArgs e) => RunCreative(((Button)sender).Name);
    private bool OwnsImage(ImageSession task) => !_disposed && ShowingImages && _images?.Active == task;

    private async void RunCreative(string command)
    {
        if (_creativeDialog || _imageFileAction || _imageGuideDialog || !ShowingImages || _images?.Active is not { } task) return;
        if (task == _runningImage && command != "ImageReceiptPreview") return;
        _creativeDialog = true;
        try
        {
            CaptureImageDraft(task);
            if (!SaveImages()) return;
            if (command is "ImageMaterials" or "ImageBorrow") { await ChooseMaterialsAsync(task, command == "ImageBorrow"); return; }
            if (command == "ImageImport") { await ImportPictureAsync(task); return; }
            if (command == "ImageCamera") { await DirectPictureAsync(task); return; }
            if (command == "ImageReceiptPreview") { await PreviewImageInputAsync(task); return; }
            if (command is "WorldIdea" or "SceneIdea")
            {
                StartHomeIdea(task,command == "WorldIdea" ? ImageHomeContinuation.World : ImageHomeContinuation.Scene);
                return;
            }
            if (command is "StoryIdea" or "ViewIdea") { StartIdea(task,command == "ViewIdea"); return; }
            if (command == "ImageAdjustArea") { await RepairAreaAsync(task,false); return; }
            if (task.State != ImageState.Completed || task.PictureHash == null ||
                await ImageGenerationClient.VerifyAsync(_imageStore!.Output(task.Id),task) == null)
                throw new InvalidDataException(ArtText("请先恢复这张原图。", "Restore the original file first."));
            if (!OwnsImage(task)) return;
            switch (command)
            {
                case "ImageRetouch": await LocalEditAsync(task); break;
                case "ImageRevise": StartImageFrom(task, ImageDestination.Revise); break;
                case "ImageContinue": StartImageFrom(task, ImageDestination.Next); break;
                case "ImageSavePart": await SaveImagePartAsync(task, _imageStore!.Output(task.Id), true); break;
                case "ImageSequence": await ManageSequenceAsync(task); break;
                case "ImageRepair":
                    if (await FitForRepairAsync(task) is { } fitted) await RepairAreaAsync(fitted,true);
                    break;
                case "ImageEditProof": await ShowEditProofAsync(task); break;
                case "ImagePinIdea":
                    var previous = _images.InspirationId;
                    _images.InspirationId = previous == task.Id ? null : task.Id;
                    if (!SaveImages()) _images.InspirationId = previous;
                    else SetImageStatus(_images.InspirationId == null ? ArtText("首页将跟随最近成图。", "Home will follow the latest picture.") :
                        ArtText("新建空白稿后，从「更多」里的灵感用这张图起稿。", "Start from this picture under More in a new draft."));
                    break;
            }
        }
        catch (Exception error) { if (ShowingImages && !_disposed) SetImageStatus(error.Message); }
        finally { _creativeDialog = false; }
    }

    private ImageSession? StartImageFrom(ImageSession source, ImageDestination action, ImageMaterial[]? selected = null,
        bool insert = false, bool link = false, Func<ImagePlan, ImagePlan>? configure = null, string prompt = "", bool show = true)
    {
        if (!OwnsImage(source)) return null;
        var previousOrder = _images!.FrameOrder;
        var draft = _images.CreateFrom(source, action, selected, insert, link);
        draft.Draft = action == ImageDestination.Revise && configure == null && source.Local != null
            ? source.Draft : prompt;
        if (configure != null) draft.ApplyMaterials(configure(draft.DraftPlan));
        if (!SaveImages())
        {
            _images.FrameOrder = previousOrder;
            _images.Sessions.Remove(draft);
            _images.Select(source.Id);
            return null;
        }
        if (show) ShowSavedImageDraft();
        return draft;
    }

    private ImageSession? UpdatePlan(ImageSession task, ImagePlan plan, string? draft = null, bool show = true)
    {
        if (!OwnsImage(task) || task == _runningImage) return null;
        var before = (task.DraftPlan,task.PreviousMaterials,task.Draft,task.UpdatedAt);
        // Local edits can replace a temporary outfit just like the wardrobe.
        if (plan.Area != null) task.ApplyMaterials(plan);
        else task.DraftPlan = plan;
        if (draft != null) task.Draft = draft;
        if (task.State == ImageState.Draft) task.UpdatedAt = DateTimeOffset.UtcNow;
        if (!SaveImages()) { (task.DraftPlan,task.PreviousMaterials,task.Draft,task.UpdatedAt) = before; return null; }
        if (show) ShowSavedImageDraft();
        return task;
    }

    private void ShowSavedImageDraft()
    {
        BindImageTask();
        FocusImageComposer();
    }

    private bool CanStartImageIdea => IsImageHome && _images?.Active is { State: ImageState.Draft, ParentId: null, ChatSource: null, FromWorkspace: false } draft
        && !draft.DraftPlan.HasContent && string.IsNullOrEmpty(ImagePrompt.Text)
        && (HomeIdeaSource != null || AppearanceController.Current.ArtworkFor("image") is { Placement: "header", ArtworkId: not "none" });

    private ImageSession? HomeIdeaSource => _reading.Workspaces.RecentCount == 0 ? null : _images?.Sessions.FirstOrDefault(s => s.Id == _images.InspirationId && s.State == ImageState.Completed)
        ?? _images?.Sessions.Where(s => s.State == ImageState.Completed && s.PictureHash != null)
            .OrderBy(s => s.Local != null || s.FromWorkspace).ThenByDescending(s => s.UpdatedAt).FirstOrDefault();

    private bool SelectHomeIdea(ImageSession picture)
    {
        if (_images is null || picture.State != ImageState.Completed || picture.PictureHash == null) return false;
        var before = _images.InspirationId;
        _images.InspirationId = picture.Id;
        if (SaveImages()) { BindImageTask(); return true; }
        _images.InspirationId = before;
        return false;
    }

    private void StartIdea(ImageSession task, bool moveCamera)
        => StartHomeIdea(task, moveCamera ? ImageHomeContinuation.View : ImageHomeContinuation.Next);

    private void StartHomeIdea(ImageSession task, ImageHomeContinuation continuation)
    {
        if (task.State != ImageState.Draft || !string.IsNullOrWhiteSpace(task.Draft) || task.DraftPlan.HasContent) return;
        var own = HomeIdeaSource;
        if (own != null)
        {
            if (own.PictureHash == null || !ImageSessionStore.Matches(_imageStore!.Output(own.Id),own.PictureHash))
            {
                SetImageStatus(ArtText("找不到这张灵感原图。请从最近作品重新选择。", "The selected picture is unavailable. Choose it again from recent work."));
                return;
            }
            var ideaPlan = ImageHome.Continue(own, continuation);
            var draft = ImageHome.Draft(continuation, own.Prompt, own.NextMaterials, !UiLanguage.IsEnglish);
            try { ideaPlan.Prepare(draft); }
            catch (InvalidDataException error) { SetImageStatus(error.Message); return; }
            UpdatePlan(task, ideaPlan, draft);
            if (continuation == ImageHomeContinuation.Scene && task.DraftPlan == ideaPlan && !ideaPlan.Materials.Any(m => !m.TextOnly))
                SetImageStatus(ArtText("文字起稿 · 本次没有场景参考图。可以先写下地点，也可以添加场景素材。","Text draft · No setting image. Describe the place or add a scene reference."));
            return;
        }
        if (continuation == ImageHomeContinuation.Scene)
        {
            UpdatePlan(task,new(),"十年后的海边站台空无一人。薄荷绿的列车正渐渐远去，长椅上只剩一封拆开的信。");
            return;
        }
        var materials = new List<ImageMaterial>();
        foreach (var (path,name,outfit) in new[] { ("bob","黑色短发","红夹克、深蓝长裤和白色球鞋"),("pony","高马尾与圆眼镜","青色长风衣和棕色短靴") })
        {
            var sha = _imageStore!.KeepAsset(File.ReadAllBytes(SamplePicture(path)));
            var person = new ImageMaterial(Guid.NewGuid().ToString("N"),name,MaterialKind.Person,sha);
            materials.Add(person);
            materials.Add(new(Guid.NewGuid().ToString("N"),outfit,MaterialKind.Outfit,sha,person.Id));
        }
        var plan = new ImagePlan { Materials = materials.ToArray() };
        if (continuation == ImageHomeContinuation.View) plan = plan with { Direction = ReadingAngle(plan.Materials) };
        UpdatePlan(task,plan,continuation switch
        {
            ImageHomeContinuation.View => "站台上，两人低头一起读刚拆开的信。镜头越过她们的肩膀，看清她们手中的信。",
            ImageHomeContinuation.Next => "两人发现快赶不上末班渡船了。渔港的午后，马尾女孩在左边指向渡船，短发女孩抱着信封从右边追上来。",
            ImageHomeContinuation.World => "短发女孩和马尾女孩保留各自的定妆，穿过雨夜渡口的霓虹雾气，登上另一世界的末班船。",
            _ => "渔港码头的午后空无一人，只留下渡船、栈桥、雨后反光和被风吹动的信纸。"
        });
    }

    private async Task PreviewImageInputAsync(ImageSession task)
    {
        var stack = new StackPanel { Spacing = 10 };
        void Section(string title, ImagePlan plan, string text, ImageReceipt? proof, bool submitted = false)
        {
            stack.Children.Add(ArtNote(title));
            try
            {
                var request = plan.Prepare(text);
                if (proof != null && (request.Input == null || !proof.References.SequenceEqual(request.Input.References)))
                    throw new InvalidDataException(ArtText("保存的用图与提交记录不一致。","Input list differs from the saved receipt."));
                var inputs = request.Labels.Length == 0 ? ArtText("只用文字", "Text only") :
                    string.Join("   ",request.Labels.Select((s,i) => $"{i+1} · {s}"));
                stack.Children.Add(ArtNote(inputs, proof == null ? "ImageInputList" : "ImageActualList"));
                if (proof != null) stack.Children.Add(ArtNote(ArtText("已核对图像输入与顺序，细节仍可能变化。", "Input order verified. Details can vary.")));
                stack.Children.Add(ArtNote(submitted ? task.SubmittedDescription ?? request.Prompt : request.Prompt,
                    submitted ? "ImageActualPrompt" : "ImagePlannedPrompt"));
            }
            catch (InvalidDataException error) { stack.Children.Add(ArtNote(error.Message)); }
        }
        if (task.State != ImageState.Draft)
            Section(task.Plan.HasContent && task.SubmittedDescription == null ? ArtText("旧记录 · 按当时选材重建说明","Legacy · reconstructed from saved materials") :
                task.Result?.Conditioning == null ? ArtText("提交记录", "Submission") : ArtText("已读取", "Verified images"),
                task.Plan, task.Prompt, task.Result?.Conditioning,true);
        if (task.State == ImageState.Draft || task.DraftPlan != task.Plan || task.Prompt != task.Draft)
            Section(ArtText("下一稿", "Next draft"),task.DraftPlan,task.Draft,null);
        await ArtDialog("Inputs",ArtText("实际用图与描述", "Pictures and prompt"),stack).ShowAsync();
    }
}
