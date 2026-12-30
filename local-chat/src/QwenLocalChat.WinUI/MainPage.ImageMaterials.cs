using System.Security.Cryptography;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using Microsoft.Windows.Storage.Pickers;
using QwenLocalChat.Core;
using Windows.Graphics.Imaging;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    // Keep the input handle through decoding, so a file chosen in the picker
    // cannot be swapped between preview and extraction.
    private static async Task<byte[]> ExtractArtAsync(FileStream file, ImageBox? area)
    {
        file.Position = 0;
        using var stream = file.AsRandomAccessStream();
        var decoder = await BitmapDecoder.CreateAsync(stream);
        var width = decoder.OrientedPixelWidth;
        var height = decoder.OrientedPixelHeight;
        if ((long)width * height is < 1 or > 100_000_000) throw new InvalidDataException();
        static uint Edge(double p,uint size) => (uint)Math.Round(Math.Clamp(p,0,1) * (size-1));
        area ??= new(0,0,1,1);
        uint x = Edge(area.Left,width), y = Edge(area.Top,height);
        var crop = new BitmapBounds { X = x, Y = y, Width = Edge(area.Right,width) - x + 1, Height = Edge(area.Bottom,height) - y + 1 };
        var pixels = await decoder.GetPixelDataAsync(BitmapPixelFormat.Bgra8, BitmapAlphaMode.Straight,
            new BitmapTransform { Bounds = crop },ExifOrientationMode.RespectExifOrientation,ColorManagementMode.ColorManageToSRgb);
        using var png = new MemoryStream();
        using var output = png.AsRandomAccessStream();
        var encoder = await BitmapEncoder.CreateAsync(BitmapEncoder.PngEncoderId,output);
        encoder.SetPixelData(BitmapPixelFormat.Bgra8,BitmapAlphaMode.Straight,crop.Width,crop.Height,96,96,pixels.DetachPixelData());
        await encoder.FlushAsync();
        return png.ToArray();
    }

    private sealed record ArtPart(ImageMaterial[] Items, byte[] Png, bool Save, bool Continue);

    private async Task<ArtPart?> PickArtPartAsync(ImageSession task, string path, bool result,
        IEnumerable<ImageMaterial> candidates, bool libraryOnly = false)
    {
        using var file = File.OpenRead(path);
        if (file.Length is < 1 or > 128_000_000) throw new InvalidDataException(ArtText("请选择小于 128 MB 的图片。","Choose an image under 128 MB."));
        if (result && await ImageGenerationClient.VerifyAsync(path,task) == null) throw new InvalidDataException();
        using var stream = file.AsRandomAccessStream();
        var decoder = await BitmapDecoder.CreateAsync(stream);
        if ((long)decoder.PixelWidth * decoder.PixelHeight is < 1 or > 100_000_000) throw new InvalidDataException();
        var image = await ReadArtAsync(path,width:0);
        if (!OwnsImage(task)) return null;
        var pick = SelectionView(image,false);
        var name = ImageField("ArtMaterialName", ArtText("名称", "Name"));
        name.MaxLength = 60;
        name.PlaceholderText = ArtText("如 雨中的旧书店", "e.g. Old bookshop in the rain");
        var kind = ImageChoice(ArtText("留下什么", "Use as"),"ArtMaterialKind",
            Enum.GetValues<MaterialKind>().Select(k => (k.ToString(),MaterialLabel(k))),"Person");
        var people = candidates.Concat(_images!.Library).Where(m => m.Kind == MaterialKind.Person).DistinctBy(m => m.Id).ToList();
        var owner = ImageChoice(ArtText("给谁穿", "Wearer"),"ArtWearer",
            new[]{("",ArtText("不指定", "Anyone"))}.Concat(people.Select(m => (m.Id,UniqueMaterialName(m,people)))),"");
        var look = ImageField("ArtOutfitName",ArtText("也留下这身造型（可选）","Also keep this outfit (optional)"));
        look.MaxLength = 60;
        look.PlaceholderText = ArtText("如 青色风衣、棕色短靴", "e.g. Teal coat and brown boots");
        var save = ChatCheck("ArtKeep",ArtText("存到我的素材，供以后使用", "Save to my materials"),libraryOnly);
        var later = ChatCheck("ArtReuseNext",ArtText("从这张起，后面沿用", "Carry forward from this image"),false);
        save.Visibility = libraryOnly ? Visibility.Collapsed : Visibility.Visible;
        later.Visibility = libraryOnly ? Visibility.Visible : Visibility.Collapsed;
        var notice = ArtNote(ArtText("框选会裁成矩形。请只框要参考的部分，保留完整轮廓。", "Crop around the subject. Include its full outline."));
        var body = new StackPanel { Spacing = 8, Children = { pick.View,ArtPair(kind,name),owner,look,save,later,notice } };
        var dialog = ArtDialog("Part",ArtText("留下喜欢的部分","Keep a detail"),body,libraryOnly ? ArtText("保存","Save") : ArtText("加入本稿","Add"));
        pick.BindCrop(dialog);
        MaterialKind Kind() => Enum.Parse<MaterialKind>(ChoiceKey(kind));
        void ShowKind()
        {
            owner.Header = Kind() == MaterialKind.Outfit ? ArtText("给谁穿","Wearer") : ArtText("给谁补充角度","Another view of");
            owner.Visibility = Kind() is MaterialKind.Outfit or MaterialKind.PersonView ? Visibility.Visible : Visibility.Collapsed;
            look.Visibility = Kind() == MaterialKind.Person ? Visibility.Visible : Visibility.Collapsed;
            dialog.PrimaryButtonText = !libraryOnly ? ArtText("加入本稿","Add") :
                Kind() == MaterialKind.Outfit ? ArtText("存为新造型","Save new outfit") : ArtText("保存","Save");
        }
        kind.SelectionChanged += (_,_) => ShowKind();
        ShowKind();
        dialog.PrimaryButtonClick += (_,e) =>
        {
            if (Kind() == MaterialKind.PersonView && ChoiceKey(owner) == "")
            {
                notice.Text = ArtText("请选择已有的人物。首次留用请选「人物」。","Choose an existing person, or select Person to create one.");
                e.Cancel = true;
                return;
            }
            if (!string.IsNullOrWhiteSpace(name.Text)) return;
            e.Cancel = true;
            notice.Text = ArtText("取个名字，方便下次辨认。","Give it a name.");
            name.Focus(FocusState.Programmatic);
        };
        if (await dialog.ShowAsync() != ContentDialogResult.Primary || !OwnsImage(task)) return null;
        var png = await ExtractArtAsync(file,pick.Box);
        var hash = Convert.ToHexStringLower(SHA256.HashData(png));
        var m = new ImageMaterial(Guid.NewGuid().ToString("N"),name.Text.Trim(),Kind(),hash,
            (Kind() is MaterialKind.Outfit or MaterialKind.PersonView) && ChoiceKey(owner) != "" ? ChoiceKey(owner) : null);
        List<ImageMaterial> items = [m];
        if (m.Kind == MaterialKind.Person && !string.IsNullOrWhiteSpace(look.Text))
            items.Add(new(Guid.NewGuid().ToString("N"),look.Text.Trim(),MaterialKind.Outfit,hash,m.Id));
        return new(items.ToArray(),png,save.IsChecked == true,libraryOnly && later.IsChecked == true);
    }

    private async Task SaveImagePartAsync(ImageSession task, string path, bool fromResult)
    {
        var part = await PickArtPartAsync(task,path,fromResult,task.Plan.Materials,true);
        if (part == null || !OwnsImage(task)) return;
        _imageStore!.KeepAsset(part.Png);
        var original = task.Continuity;
        _images!.Library.AddRange(part.Items);
        if (part.Continue) task.Continuity = ImagePlan.AddTo(task.NextMaterials,part.Items);
        if (!SaveImages())
        {
            task.Continuity = original;
            foreach (var m in part.Items) _images.Library.Remove(m);
            return;
        }
        SetImageStatus(part.Continue ? ArtText("已保存。接着画时会沿用，之前的画和草稿不变。","Saved for future drawings. Earlier drafts are unchanged.")
            : ArtText("已存入我的素材。可在新稿中选择。","Saved. Choose it in Materials."));
    }

    private async Task ChooseMaterialsAsync(ImageSession task, bool borrow)
    {
        var plan = task.DraftPlan;
        var active = borrow ? Array.Empty<ImageMaterial>() : plan.Materials;
        var available = active.Concat(task.Plan.Materials).Concat(task.NextMaterials).Concat(_images!.Library).DistinctBy(m => m.Id).ToList();
        if (!borrow && task.PreviousMaterials is { } earlier)
            available = available.Concat(earlier.Materials).DistinctBy(m => m.Id).ToList();
        var pending = new List<ImageMaterial>();
        var copies = new List<ImageMaterial>();
        var staged = new Dictionary<string,byte[]>();
        var wearers = new Dictionary<string,string?>();
        ImageMaterial Bind(ImageMaterial m) => wearers.TryGetValue(m.Id,out var id) ? m with { PersonId = id } : m;
        bool InLibrary(ImageMaterial m) => m.TextOnly || _images.Library.Any(known => known.Id == m.Id);
        void Stage(ImageMaterial[] selection)
        {
            active = selection;
            foreach (var value in active)
            {
                var index = available.FindIndex(m => m.Id == value.Id);
                if (index < 0) available.Add(value);
                else available[index] = value;
                wearers.Remove(value.Id);
            }
        }
        bool includeCanvas = plan.Canvas != null;
        bool keepSelected = false;
        // Reopening a confirmed selection must retain its scope. Otherwise Apply
        // alone turns null into a list and replaces the only undo snapshot.
        bool initial = task.State == ImageState.Draft && task.ParentId == null;
        bool carry = plan.Following == null && (!borrow && (initial || task.PreviousMaterials != null)
            || plan.Materials.Length == 0 && plan.Canvas == null);
        while (OwnsImage(task))
        {
            var body = new StackPanel { Spacing = 8 };
            string? inspect = null;
            var action = "";
            var status = ArtNote(borrow ? ArtText("只把勾选的素材放进独立新稿。描述、机位和原画不会跟过去。","Choose what to take. Leave the original and prompt behind.")
                : ArtText("试搭时可换装、看不同角度，或调整物件和场景。","Try a look, another angle, or edit an object or scene."),"ArtMaterialHelp");
            if (!borrow && plan.CanvasOnly)
                status.Text = ArtText("本次圈修仅用原画。要加参考，请点「调整选区」更换本次用图。","This edit uses the original only. To add references, choose Edit area.");
            var import = ArtCommand("ArtImport", ArtText("从图片中选","Import picture"));
            var more = borrow ? ArtCommand("ArtFromResult", ArtText("从这张图中选","Crop this image"))
                : ArtCommand("ArtCamera",ArtText("站位与镜头","Camera & gaze"));
            if (!borrow && plan.Area != null) body.Children.Add(import);
            else body.Children.Add(ArtPair(import,more));
            body.Children.Add(status);
            var rows = new List<(ImageMaterial Material, CheckBox Box)>();
            var missing = new HashSet<string>();
            var previews = new List<(Image Picture,ImageMaterial Material)>();
            var reminder = ArtNote("", "ArtMaterialCount");
            var later = ChatCheck("ArtCarry",ArtText("后续新稿也沿用","Use for future drawings too"),carry);
            var back = ArtCommand("ArtRestoreMaterials",ArtText("退回上次选材","Previous selection"));
            if (!borrow && task.PreviousMaterials != null) body.Children.Add(back);
            body.Children.Add(reminder);
            var canvas = ChatCheck("ArtCanvas",ArtText("保留原画作参考", "Use the original too"),includeCanvas);
            if (!borrow && plan.Canvas != null && plan.Area == null) body.Children.Add(canvas);
            var people = available.Where(m => m.Kind == MaterialKind.Person).ToArray();
            var fittings = new StackPanel { Spacing = 5 };
            var choices = new List<(ComboBox Pick,ImageMaterial Look)>();
            var trialButtons = new List<Button>();
            var labels = new Dictionary<string,TextBlock>();
            foreach (var m in available)
            {
                var thumb = new Image { Width = 54, Height = 52, Stretch = Stretch.Uniform };
                var parent = people.FirstOrDefault(other => other.Id == Bind(m).PersonId);
                var label = MaterialLabel(m.Kind) + (parent == null ? "" : " · " + UniqueMaterialName(parent,people));
                var caption = ArtNote(label + (m.TextOnly ? ArtText(" · 文字"," · Text") : ""));
                if (!string.IsNullOrWhiteSpace(m.Description)) ToolTipService.SetToolTip(caption,m.Description);
                caption.IsTextSelectionEnabled = false;
                var name = new TextBlock { Text = UniqueMaterialName(m,available), TextWrapping = TextWrapping.Wrap };
                var details = new StackPanel { VerticalAlignment = VerticalAlignment.Center, Children = { name,caption } };
                var tile = new Grid { ColumnSpacing = m.TextOnly ? 0 : 10 };
                tile.ColumnDefinitions.Add(new() { Width = GridLength.Auto });
                tile.ColumnDefinitions.Add(new());
                if (!m.TextOnly) tile.Children.Add(thumb);
                Grid.SetColumn(details,1);
                tile.Children.Add(details);
                var check = ChatCheck("ArtUse" + rows.Count,tile,active.Any(p => p.Id == m.Id),true);
                check.HorizontalContentAlignment = HorizontalAlignment.Stretch;
                check.MinWidth = 0;
                Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(check,label + " " + m.Name);
                rows.Add((m,check));
                labels[m.Id] = caption;
                if (!m.TextOnly) previews.Add((thumb,m));
                if (borrow) body.Children.Add(check);
                else
                {
                    var trial = ArtCommand("ArtInspect" + (rows.Count-1),
                        m.Kind == MaterialKind.Person ? ArtText("定妆","Looks") :
                        m.Kind == MaterialKind.Outfit ? ArtText("试搭","Try") : ArtText("细节","Edit"));
                    trial.Click += (_,_) => inspect = m.Id;
                    trialButtons.Add(trial);
                    var row = new Grid { ColumnSpacing = 4 };
                    row.ColumnDefinitions.Add(new());
                    row.ColumnDefinitions.Add(new() { Width = GridLength.Auto });
                    Grid.SetColumn(trial,1);
                    row.Children.Add(check);
                    row.Children.Add(trial);
                    body.Children.Add(row);
                    ToolTipService.SetToolTip(trial,m.Description ?? m.Name);
                }
                if (m.Kind == MaterialKind.Outfit && people.Length > 0)
                {
                    var wearer = ImageChoice(m.Name,"ArtAssign"+choices.Count,
                        new[] { ("",ArtText("不指定","Unassigned")) }.Concat(people.Select(v => (v.Id,UniqueMaterialName(v,people)))),Bind(m).PersonId ?? "");
                    fittings.Children.Add(wearer);
                    choices.Add((wearer,m));
                }
            }
            if (choices.Count > 0) body.Children.Add(Identify(new Expander {
                Header = ArtText("另配造型 · 给谁穿","Reassign outfits"),
                HorizontalAlignment = HorizontalAlignment.Stretch, HorizontalContentAlignment = HorizontalAlignment.Stretch,Content = fittings
            },"ArtAssignments"));
            var keep = ChatCheck("ArtSavePicks",ArtText("把勾选的临时素材也存到我的素材","Save selected temporary materials"),keepSelected);
            if (available.Any(m => !InLibrary(m) && !pending.Contains(m))) body.Children.Add(keep);
            if (!borrow && (available.Count != 0 || plan.Following != null))
            {
                body.Children.Add(later);
                body.Children.Add(ArtNote(ArtText("不勾选时只改这张。已完成的画与其他草稿保持原样。","Leave unchecked to try this image only. Other drafts stay as they are.")));
            }
            var dialog = ArtDialog("Materials", borrow ? ArtText("拿去另画","Borrow") : ArtText("我的素材","My materials"),
                body,borrow ? ArtText("另起一幅","Start new") : ArtText("应用","Apply"));
            TextBlock? focusWarning = null;
            if (!borrow && plan.FocusId != null)
            {
                // Keep the reason visible beside Apply even when the wardrobe is scrolled
                // to the bottom. Other art dialogs retain their normal scrolling layout.
                focusWarning = ArtNote(ArtText("这套造型用于圈修。请先在「调整选区」重选参考，再更换穿着者。",
                    "This outfit is used for a local edit. Choose a new reference in Edit selection before changing the wearer."),
                    "ArtFocusWarning");
                focusWarning.Foreground = (Brush)Application.Current.Resources["WarningBrush"];
                focusWarning.Margin = new Thickness(0,8,0,0);
                focusWarning.Visibility = Visibility.Collapsed;
                ArtDialogFooter(dialog,focusWarning);
            }
            ImageMaterial[] Selected() => rows.Where(r => r.Box.IsChecked == true).Select(r => Bind(r.Material)).ToArray();
            void Count()
            {
                var picked = Selected();
                var pictures = picked.Where(m => !m.TextOnly).Select(m => m.Sha256);
                if (!borrow && canvas.IsChecked == true && plan.Canvas != null) pictures = pictures.Append(plan.Canvas.Sha256);
                int count = pictures.Distinct(StringComparer.OrdinalIgnoreCase).Count();
                string summary = borrow ? ArtText("独立新稿","New draft") : later.IsChecked == true
                    ? ArtText("本张和后续","This and future drawings") : ArtText("只改这张","Only this drawing");
                reminder.Text = summary + ArtText($"  ·  已选 {picked.Length} 项，含图 {count} 张",$"  ·  {picked.Length} items, {count} pictures");
                if (copies.Count != 0) reminder.Text += ArtText($"  ·  将另存 {copies.Count} 份",$"  ·  Save {copies.Count} copies");
                var reassigned = !borrow && plan.ReassignsFocus(picked);
                if (focusWarning != null) focusWarning.Visibility = reassigned ? Visibility.Visible : Visibility.Collapsed;
                more.IsEnabled = !reassigned;
                dialog.IsPrimaryButtonEnabled = !reassigned && (!borrow || picked.Length > 0) && !picked.Any(m => missing.Contains(m.Id));
            }
            void ApplyOutfit(ImageMaterial m)
            {
                if (m.Kind != MaterialKind.Outfit || Bind(m).PersonId == null) return;
                foreach (var other in rows.Where(r => r.Material.Id != m.Id && r.Material.Kind == MaterialKind.Outfit &&
                    Bind(r.Material).PersonId == Bind(m).PersonId)) other.Box.IsChecked = false;
            }
            foreach (var row in rows)
                row.Box.Click += (_,_) =>
                {
                    var m = Bind(row.Material);
                    if (row.Box.IsChecked == true)
                    {
                        if (m.PersonId != null && rows.FirstOrDefault(r => r.Material.Id == m.PersonId).Box is { IsChecked: not true } owner)
                        {
                            if (m.Kind == MaterialKind.PersonView) owner.IsChecked = true;
                            else
                            {
                                // Re-selecting clothing on its own must not silently re-add a wearer.
                                var assignment = choices.FirstOrDefault(c => c.Look.Id == m.Id).Pick;
                                if (assignment != null) assignment.SelectedIndex = 0;
                            }
                        }
                        ApplyOutfit(row.Material);
                    }
                    else if (m.Kind == MaterialKind.Person)
                        foreach (var other in rows.Where(r => Bind(r.Material).PersonId == m.Id)) other.Box.IsChecked = false;
                    Count();
                };
            foreach (var (pick,look) in choices)
                pick.SelectionChanged += (_,_) =>
                {
                    wearers[look.Id] = ChoiceKey(pick) == "" ? null : ChoiceKey(pick);
                    var owner = people.FirstOrDefault(p => p.Id == ChoiceKey(pick));
                    if (owner != null) rows.First(r => r.Material.Id == owner.Id).Box.IsChecked = true;
                    var caption = MaterialLabel(look.Kind) + (owner == null ? "" : " · " + UniqueMaterialName(owner,people));
                    labels[look.Id].Text = caption;
                    var lookBox = rows.First(r => r.Material.Id == look.Id).Box;
                    Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(lookBox,caption + " " + look.Name);
                    lookBox.IsChecked = true;
                    ApplyOutfit(look);
                    Count();
                };
            Count();
            foreach (var trial in trialButtons) trial.Click += (_,_) => { action = "trial"; dialog.Hide(); };
            back.Click += (_,_) => { action = "back"; dialog.Hide(); };
            canvas.Click += (_,_) => Count();
            later.Click += (_,_) => Count();
            import.Click += (_,_) => { action = "import"; dialog.Hide(); };
            more.Click += (_,_) => { action = borrow ? "crop" : "camera"; dialog.Hide(); };
            foreach (var (pic,m) in previews)
            {
                try
                {
                    pic.Source = await MaterialPreviewAsync(m,staged,120);
                }
                catch (Exception)
                {
                    missing.Add(m.Id);
                    status.Text = ArtText($"找不到「{m.Name}」的原件或内容已变。请取消勾选或恢复原件。",$"Missing or changed reference: {m.Name}. Restore or uncheck it.");
                }
            }
            if (!OwnsImage(task)) return;
            Count();
            var result = await dialog.ShowAsync();
            if (!OwnsImage(task) || action == "" && result != ContentDialogResult.Primary) return;
            active = Selected();
            carry = later.IsChecked == true;
            includeCanvas = canvas.IsChecked == true;
            keepSelected = keep.IsChecked == true;
            if (action == "back" && task.PreviousMaterials is { } savedSelection)
            {
                plan = plan.RestoreSelection(savedSelection);
                Stage(plan.Materials);
                // Reference order controls the model's image numbers, including
                // instructions such as “use picture 2”. Restore it verbatim.
                available = active.Concat(available).DistinctBy(m => m.Id).ToList();
                carry = savedSelection.Following == null;
                copies.Clear();
                pending.Clear();
                continue;
            }
            if (action == "trial" && inspect != null)
            {
                var trial = await TryMaterialAsync(task, Bind(available.Single(m => m.Id == inspect)),
                    available.Select(Bind).ToArray(),active,staged,carry);
                if (trial != null)
                {
                    Stage(trial.Selected);
                    carry = trial.Carry;
                    if (trial.Save != null) copies.Add(trial.Save);
                }
                continue;
            }
            if (action == "camera")
            {
                var edited = await EditDirectionAsync(task,plan.SelectMaterials(active,carry));
                if (edited != null) plan = plan with { Direction = edited.Direction };
                continue;
            }
            if (action is "import" or "crop")
            {
                string path;
                if (action == "import")
                {
                    var picker = new FileOpenPicker(XamlRoot.ContentIslandEnvironment.AppWindowId);
                    foreach (var extension in new[] { ".png",".jpeg",".jpg",".webp",".bmp" }) picker.FileTypeFilter.Add(extension);
                    var picked = await picker.PickSingleFileAsync();
                    if (picked == null || !OwnsImage(task)) continue;
                    path = picked.Path;
                }
                else path = _imageStore!.Output(task.Id);
                var part = await PickArtPartAsync(task,path,action == "crop",available);
                if (part == null) continue;
                staged[part.Items[0].Sha256] = part.Png;
                available.AddRange(part.Items);
                active = ImagePlan.AddTo(active,part.Items);
                if (part.Save) pending.AddRange(part.Items);
                continue;
            }
            var nextPlan = borrow ? null : plan.SelectMaterials(active,carry);
            pending = active.Where(v => pending.Any(m => m.Id == v.Id)).ToList();
            pending.AddRange(copies);
            if (keepSelected) pending.AddRange(active.Where(m => !pending.Any(v => v.Id == m.Id) && !InLibrary(m)));
            // No private pixels touch disk before the outer choice is confirmed.
            foreach (var hash in active.Concat(pending).Select(m => m.Sha256).Distinct())
                if (staged.TryGetValue(hash,out var bytes)) _imageStore!.KeepAsset(bytes);
            _images.Library.AddRange(pending);
            var saved = false;
            try
            {
                if (borrow)
                {
                    StartImageFrom(task,ImageDestination.Borrow,active);
                    saved = _images.Active != task;
                    return;
                }
                if (!includeCanvas && plan.Area == null) nextPlan = nextPlan! with { Canvas = null };
                var prior = (task.DraftPlan, task.PreviousMaterials);
                task.ApplyMaterials(nextPlan!);
                if (!(saved = SaveImages())) { (task.DraftPlan, task.PreviousMaterials) = prior; return; }
                BindImageTask();
                FocusImageComposer();
                return;
            }
            finally { if (!saved) foreach (var m in pending) _images.Library.Remove(m); }
        }
    }
}
