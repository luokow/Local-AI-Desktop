using Microsoft.UI.Xaml.Controls;
using Microsoft.Windows.Storage.Pickers;
using QwenLocalChat.Core;
using Windows.Graphics.Imaging;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static string LocalOrigin(ImageOrigin origin) => origin switch
    {
        ImageOrigin.Frame => ArtText("视频取帧","Video frame"),
        ImageOrigin.Artwork => ArtText("汉化原画","Translation artwork"),
        ImageOrigin.Typeset => ArtText("本机排字","Local typesetting"),
        ImageOrigin.Composite => ArtText("选区合成","Local composite"),
        ImageOrigin.Selected => ArtText("选用已有图片","Existing picture"),
        ImageOrigin.Resized => ArtText("适配副本","Fitted copy"),
        _ => ArtText("外来图片","Imported image")
    };

    private static string PictureDescription(ImageSession task) => task.Local is { } local
        ? LocalOrigin(local.Origin) + "  ·  " + ImageSizeText(task.Settings)
        : task.ApiReceipt != null ? ImageSizeText(task.Settings)
        : ImageSettingsText(task.Settings with { Seed = task.Result?.Seed ?? task.Settings.Seed });

    private async Task<string?> ChooseArtAsync()
    {
        var picker = new FileOpenPicker(XamlRoot.ContentIslandEnvironment.AppWindowId);
        foreach (var extension in new[] { ".png", ".jpeg", ".jpg", ".webp", ".bmp" })
            picker.FileTypeFilter.Add(extension);
        return (await picker.PickSingleFileAsync())?.Path;
    }

    private static async Task<byte[]> ReadPicturePngAsync(string path)
    {
        using var file = File.OpenRead(path);
        if (file.Length is < 1 or > 128_000_000) throw new InvalidDataException(
            ArtText("请选择小于 128 MB 的图片。","Choose an image under 128 MB."));
        return await ExtractArtAsync(file, null);
    }

    private async Task<ImageSession> SaveLocalPictureAsync(byte[] png, ImageOrigin origin, string label,
        ImageSession? parent = null, ImageMaterial[]? materials = null, ImageSession? request = null,
        string? pickedId = null, string? studioDraft = null, Action<ImageSession, Action>? commit = null,
        ImageSession? repairDraft = null)
    {
        if (!LoadImages(out var problem)) throw new InvalidDataException(problem);
        using var bytes = new MemoryStream(png);
        using var input = bytes.AsRandomAccessStream();
        var decoder = await BitmapDecoder.CreateAsync(BitmapDecoder.PngDecoderId,input);
        if (repairDraft != null && (origin != ImageOrigin.Resized || !OwnsImage(repairDraft) ||
            parent == null || repairDraft.DraftPlan.Canvas is not { } canvas || canvas.Id != parent.Id ||
            !string.Equals(canvas.Sha256,parent.PictureHash,StringComparison.OrdinalIgnoreCase)))
            throw new InvalidOperationException();
        if (parent != null && repairDraft == null && !OwnsImage(parent) ||
            request != null && (!OwnsImage(request) || request.State != ImageState.Draft)) throw new InvalidOperationException();
        var previous = _images!.ActiveId;
        var local = _imageStore!.Import(_images, png, (int)decoder.PixelWidth, (int)decoder.PixelHeight,
            label, origin, parent);
        if (repairDraft != null)
        {
            // A revision may be editing a different session's canvas. Keep the
            // author's draft choices, but never transfer geometry across padding.
            local.FrameId = repairDraft.Frame;
            local.SeriesId = repairDraft.Series;
            local.ChatSource = repairDraft.ChatSource;
            local.FromWorkspace = repairDraft.FromWorkspace;
            local.Draft = repairDraft.Draft;
            local.DraftCount = repairDraft.DraftCount;
            local.DraftSettings = repairDraft.DraftSettings with { Width = local.Settings.Width, Height = local.Settings.Height };
            local.DraftPlan = local.Plan with { Materials = repairDraft.DraftPlan.Materials, Following = repairDraft.DraftPlan.Following };
            if (repairDraft.Id != parent?.Id)
            {
                // A borrowed canvas supplies pixels only. On the original itself,
                // Import keeps the finished picture's own cast and later choices.
                local.Plan = local.DraftPlan;
                local.Continuity = local.Plan.Carry;
            }
        }
        if (request != null)
        {
            local.FrameId = request.Frame;
            local.SeriesId = request.Series;
            local.ChatSource = request.ChatSource;
            local.FromWorkspace = true;
            local.Local = local.Local! with { SelectedImageId = pickedId };
            materials = request.DraftPlan.Materials;
        }
        if (materials?.Length > 0)
        {
            local.Plan = local.DraftPlan = local.Plan with { Materials = materials };
            local.Continuity = materials;
        }
        if (studioDraft != null)
        {
            local.Draft = studioDraft;
            local.FromWorkspace = true;
        }
        SaveNewImage(local,previous,commit);
        return local;
    }

    private void SaveNewImage(ImageSession image, string previous, Action<ImageSession, Action>? commit)
    {
        try
        {
            if (commit != null) commit(image, () => _imageStore!.Save(_images!));
            else if (!SaveImages(allowUnopened:true))
                throw new IOException(ArtText("未能保存这张图片。","Could not save this picture."));
        }
        catch
        {
            _images!.Sessions.Remove(image);
            _images.Select(previous);
            // Import created a new file for this ID. Never remove the source
            // or the content-addressed asset that other editors can still use.
            if (image.Local != null)
            {
                var path = _imageStore!.Output(image.Id);
                if (ImageSessionStore.Matches(path,image.Local.Sha256)) File.Delete(path);
            }
            throw;
        }
    }

    private async Task PickFinishedPictureAsync(ImageSession request,CreativeTrip trip,int offset = 0)
    {
        if (!OwnsImage(request) || request.Frame != trip.TargetSession) throw MissingSource();
        var choices = _images!.Sessions.Where(s=>s.State == ImageState.Completed && s.PictureHash != null &&
            s.Frame != request.Frame && File.Exists(_imageStore!.Output(s.Id))).OrderByDescending(s=>s.UpdatedAt).ToArray();
        var sheet = new StudioSheet(this,"PickIllustration",ArtText("选一张成图","Choose a finished picture"), allowBackdrop: true);
        sheet.Note(ArtText("保留未提交的要求，用现成图另存一版，带回原段落对照。","Keep your prompt. Bring an existing picture back as a separate version."));
        // An older completed image can have pixels but no saved prompt. The
        // imported version needs a label even when the original has none.
        string Label(ImageSession image) => string.IsNullOrWhiteSpace(image.Title)
            ? ArtText("已有图片 · ", "Existing picture · ") + Short(image.Id) : image.Title;
        async Task UseAsync(ImageSession? source)
        {
            var selected = source == null ? await ChooseArtAsync() : _imageStore!.Output(source.Id);
            if (selected == null || !OwnsImage(request)) return;
            var pixels = source == null ? await ReadPicturePngAsync(selected)
                : await _imageStore!.ReadOriginalAsync(source) ?? throw MissingSource();
            if (!OwnsImage(request)) return;
            CreativeReturn? returned = null;
            void SaveReturn(ImageSession version, Action save)
            {
                // PicturePiece verifies this newly imported version and keeps a
                // stable copy. The link belongs to its requesting frame, not the picker.
                var book = StudioStore.Load();
                returned = book.Return(trip.Id,PicturePiece(version));
                StudioStore.Save(book,save);
            }
            var local = await SaveLocalPictureAsync(pixels,source == null ? ImageOrigin.Disk : ImageOrigin.Selected,
                source == null ? Path.GetFileName(selected) : Label(source),request:request,pickedId:source?.Id,commit:SaveReturn);
            OpenImages(local.Id);
            await ReviewAsync(returned!.Id);
        }
        sheet.Add("StudioUseFile",ArtText("从磁盘选择…","Choose file…"),()=>UseAsync(null));
        foreach (var choice in choices.Skip(offset).Take(6))
        {
            var preview = new Image { Height = 98 };
            try { preview.Source = await ReadArtAsync(_imageStore!.Output(choice.Id),choice.PictureHash,192); }
            catch (Exception error)
            {
                System.Diagnostics.Trace.WriteLine(error);
                if (!OwnsImage(request)) return;
                sheet.Note(ArtText("无法核对原图，已跳过 · ","Unverified image skipped · ") + DisplayImageTitle(choice));
                continue;
            }
            if (!OwnsImage(request)) return;
            var open = sheet.Button("StudioUseImage"+choice.Id,StudioExcerpt(Label(choice),24),()=>UseAsync(choice));
            var pane = new StackPanel { Spacing = 4 };
            pane.Children.Add(preview);
            pane.Children.Add(open);
            sheet.Body.Children.Add(pane);
        }
        if (offset > 0) sheet.Add("StudioPriorImages",ArtText("上一页","Previous"),()=>PickFinishedPictureAsync(request,trip,offset-6));
        if (offset+6 < choices.Length) sheet.Add("StudioNextImages",ArtText("下一页","Next"),()=>PickFinishedPictureAsync(request,trip,offset+6));
        await sheet.ShowAsync();
    }

    private async Task ImportPictureAsync(ImageSession task)
    {
        var selected = await ChooseArtAsync();
        if (selected == null || !OwnsImage(task)) return;
        var png = await ReadPicturePngAsync(selected);
        if (!OwnsImage(task)) return;
        var local = await SaveLocalPictureAsync(png, ImageOrigin.Disk, Path.GetFileName(selected));
        OpenImages(local.Id);
    }

    // Keep the entire image at its aspect ratio; pad with edge pixels rather
    // than stretching a face or cropping part of an annotated picture.
    private async Task<ImageSession?> FitForRepairAsync(ImageSession task, ImageSession? repairDraft = null)
    {
        if (task.Settings.IsValid || repairDraft == null && task.ApiScopeId != null && task.Settings.IsApiValid) return task;
        var size = ImageLocalSource.WorkingSize(task.Settings.Width, task.Settings.Height);
        var note = ArtNote(ArtText($"原图 {ImageSizeText(task.Settings)} 不符合模型画幅。保留原件，另做 {ImageSizeText(size)} 的等比副本，空边用边缘像素补齐。只排字或合成时可以直接用原尺寸。",
            $"The model needs a different size. Keep the {ImageSizeText(task.Settings)} original and fit a copy to {ImageSizeText(size)} with edge padding. Local lettering and compositing keep the original size."));
        if (repairDraft?.DraftPlan.Area != null)
            note.Text += ArtText("原选区留在原稿中，请在副本上重新圈选。"," The old selection stays on your draft. Draw a new one on the copy.");
        if (await ArtDialog("FitPicture",ArtText("适配画幅","Fit to model size"),
            new StackPanel { Children = { note } },ArtText("另做副本","Make copy")).ShowAsync() != ContentDialogResult.Primary ||
            !OwnsImage(repairDraft ?? task)) return null;
        var path = _imageStore!.Output(task.Id);
        using var file = File.OpenRead(path);
        if (!ImageSessionStore.Matches(path,task.PictureHash!)) throw new InvalidDataException();
        using var input = file.AsRandomAccessStream();
        var decoder = await BitmapDecoder.CreateAsync(input);
        var scale = Math.Min(size.Width/(double)decoder.PixelWidth, size.Height/(double)decoder.PixelHeight);
        var w = Math.Max(1,(int)Math.Round(decoder.PixelWidth * scale));
        var h = Math.Max(1,(int)Math.Round(decoder.PixelHeight * scale));
        var data = await decoder.GetPixelDataAsync(BitmapPixelFormat.Bgra8, BitmapAlphaMode.Straight,
            new BitmapTransform { ScaledWidth = (uint)w, ScaledHeight = (uint)h, InterpolationMode = BitmapInterpolationMode.Fant },
            ExifOrientationMode.IgnoreExifOrientation, ColorManagementMode.DoNotColorManage);
        var source = data.DetachPixelData();
        var canvas = new byte[size.Width * size.Height * 4];
        for (var y = 0; y < size.Height; y++)
        for (var x = 0; x < size.Width; x++)
        {
            var sx = Math.Clamp(x - (size.Width-w)/2,0,w-1);
            var sy = Math.Clamp(y - (size.Height-h)/2,0,h-1);
            Buffer.BlockCopy(source, 4*(sy*w+sx), canvas, 4*(y*size.Width+x), 4);
        }
        using var memory = new MemoryStream();
        using var output = memory.AsRandomAccessStream();
        var encoder = await BitmapEncoder.CreateAsync(BitmapEncoder.PngEncoderId,output);
        encoder.SetPixelData(BitmapPixelFormat.Bgra8, BitmapAlphaMode.Straight,(uint)size.Width,(uint)size.Height,96,96,canvas);
        await encoder.FlushAsync();
        var fitted = await SaveLocalPictureAsync(memory.ToArray(), ImageOrigin.Resized,
            LocalOrigin(ImageOrigin.Resized) + " · " + task.Title, task, repairDraft:repairDraft);
        OpenImages(fitted.Id);
        return fitted;
    }
}
