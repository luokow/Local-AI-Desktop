using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using Microsoft.Windows.Storage.Pickers;
using QwenLocalChat.Core;
using Windows.Graphics.Imaging;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private sealed record ImageEdit(int AspectX, int AspectY, int Scale, int Turns, bool Mirror, int Position)
    {
        internal static ImageEdit Original => new(0, 0, 100, 0, false, 50);

        internal BitmapTransform Transform(ImageGenerationSettings size)
        {
            var scaledW = (uint)(size.Width * Scale / 100);
            var scaledH = (uint)(size.Height * Scale / 100);
            var sideways = Turns % 2 == 1;
            var w = sideways ? scaledH : scaledW;
            var h = sideways ? scaledW : scaledH;
            var cropW = w;
            var cropH = h;
            if (AspectX > 0 && AspectY > 0)
            {
                // Keep whole pixel multiples of the chosen ratio, even on odd crops.
                var k = Math.Min(w / (uint)AspectX, h / (uint)AspectY);
                cropW = k * (uint)AspectX;
                cropH = k * (uint)AspectY;
            }
            // WIC scales, flips, rotates, then crops in the final coordinate space.
            return new BitmapTransform
            {
                ScaledWidth = scaledW, ScaledHeight = scaledH,
                InterpolationMode = BitmapInterpolationMode.Fant,
                Rotation = Turns switch
                {
                    1 => BitmapRotation.Clockwise90Degrees, 2 => BitmapRotation.Clockwise180Degrees,
                    3 => BitmapRotation.Clockwise270Degrees, _ => BitmapRotation.None
                },
                Flip = !Mirror ? BitmapFlip.None : sideways ? BitmapFlip.Vertical : BitmapFlip.Horizontal,
                Bounds = new BitmapBounds
                {
                    X = (w - cropW) * (uint)Position / 100, Y = (h - cropH) * (uint)Position / 100,
                    Width = cropW, Height = cropH
                }
            };
        }
    }

    // No source metadata is transferred. In particular, the local renderer may
    // embed the whole prompt in a PNG; a shareable copy must contain pixels only.
    private async Task<MemoryStream> EncodeImageCopyAsync(ImageSession task, ImageEdit edit, bool jpeg)
    {
        var path = _imageStore!.Output(task.Id);
        using var source = File.OpenRead(path);
        if (await ImageGenerationClient.VerifyAsync(path, task) == null)
            throw new InvalidDataException(UiLanguage.Pick("原图已变化，请重新核对。", "The original has changed."));
        using var input = source.AsRandomAccessStream();
        var decoder = await BitmapDecoder.CreateAsync(BitmapDecoder.PngDecoderId, input);
        var transform = edit.Transform(task.Settings);
        var pixels = await decoder.GetPixelDataAsync(BitmapPixelFormat.Bgra8, BitmapAlphaMode.Straight,
            transform, ExifOrientationMode.IgnoreExifOrientation, ColorManagementMode.DoNotColorManage);
        var output = new MemoryStream();
        var stream = output.AsRandomAccessStream();
        var encoder = await BitmapEncoder.CreateAsync(jpeg ? BitmapEncoder.JpegEncoderId : BitmapEncoder.PngEncoderId, stream);
        var bounds = transform.Bounds;
        encoder.SetPixelData(BitmapPixelFormat.Bgra8, jpeg ? BitmapAlphaMode.Ignore : BitmapAlphaMode.Straight,
            bounds.Width, bounds.Height, 96, 96, pixels.DetachPixelData());
        await encoder.FlushAsync();
        output.Position = 0;
        return output;
    }

    private async void ImageExport_Click(object sender, RoutedEventArgs e)
    {
        if (_imageFileAction || _images?.Active is not { } task || ImagePreview.Source == null) return;
        _imageFileAction = true;
        var version = _previewVersion;
        try
        {
            var (edit, jpeg) = await ChooseImageCopyAsync(task);
            if (edit == null || !IsCurrentImage(task, version)) return;
            var extension = jpeg ? ".jpg" : ".png";
            var picker = new FileSavePicker(XamlRoot.ContentIslandEnvironment.AppWindowId)
            {
                SuggestedStartLocation = PickerLocationId.PicturesLibrary,
                SuggestedFileName = "LocalAI-" + task.Id[..8],
                DefaultFileExtension = extension
            };
            picker.FileTypeChoices.Add(jpeg ? "JPEG" : "PNG", [extension]);
            var file = await picker.PickSaveFileAsync();
            if (file == null || !IsCurrentImage(task, version)) return;
            var path = Path.GetFullPath(file.Path);
            if (!Path.GetExtension(path).Equals(extension, StringComparison.OrdinalIgnoreCase))
                throw new IOException(UiLanguage.Pick("请按所选格式保存文件。", "The extension must match the selected format."));
            if (_imageStore!.IsOriginalPath(path))
                throw new IOException(UiLanguage.Pick("请为副本另选文件名，保留生成的原图。", "Choose a different filename to keep the original."));
            using var copy = await EncodeImageCopyAsync(task, edit, jpeg);
            if (!IsCurrentImage(task, version)) return;
            var temporary = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
            try
            {
                await using (var target = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None, 81920, true))
                    await copy.CopyToAsync(target);
                File.Move(temporary, path, overwrite: true);
            }
            finally { File.Delete(temporary); }
            if (IsCurrentImage(task, version))
                SetImageStatus(UiLanguage.Pick("已导出副本  ", "Copy saved  ") + path);
        }
        catch (Exception error)
        {
            if (IsCurrentImage(task, version))
                SetImageStatus(UiLanguage.Pick("未能导出。", "Export failed. ") + error.Message);
        }
        finally { _imageFileAction = false; }
    }

    private async Task<(ImageEdit? Edit, bool Jpeg)> ChooseImageCopyAsync(ImageSession task)
    {
        var resources = Application.Current.Resources;
        var preview = Identify(new Image
        {
            Height = Math.Clamp(ActualHeight * .27, 112, 250), Stretch = Stretch.Uniform, Source = ImagePreview.Source
        }, "ImageCopyPreview");
        AutomationProperties.SetName(preview, UiLanguage.Pick("导出预览", "Export preview"));
        var formats = new (string Key,int X,int Y)[] { ("original",0,0), ("1:1",1,1), ("4:3",4,3), ("3:4",3,4),
            ("16:9",16,9), ("9:16",9,16), ("3:2",3,2), ("2:3",2,3), ("4:5",4,5), ("5:4",5,4) };
        var aspect = ImageChoice(UiLanguage.Pick("裁切画幅", "Crop"), "ImageCopyAspect",
            formats.Select(r => (r.Key,r.X == 0 ? UiLanguage.Pick("全图","Full") : r.Key)), "original");
        var scale = ImageChoice(UiLanguage.Pick("尺寸", "Size"), "ImageCopyScale",
            [("50","50%"), ("100","100%"), ("200","200%")], "100");
        var format = ImageChoice(UiLanguage.Pick("格式", "Format"), "ImageCopyFormat",
            [("png","PNG"), ("jpg","JPEG")], "png");
        var controls = new Grid { ColumnSpacing = 8 };
        foreach (var child in new[] { aspect,scale,format })
        {
            child.MinWidth = 0;
            Grid.SetColumn(child, controls.ColumnDefinitions.Count);
            controls.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(child == aspect ? 1.4 : 1, GridUnitType.Star) });
            controls.Children.Add(child);
        }
        var pan = Identify(new Slider
        {
            Header = UiLanguage.Pick("裁切位置", "Crop position"), Minimum = 0, Maximum = 100, Value = 50,
            StepFrequency = 1, Visibility = Visibility.Collapsed
        }, "ImageCopyPosition");
        var info = Identify(new TextBlock
        {
            Style = (Style)resources["DialogBodyTextStyle"], TextWrapping = TextWrapping.Wrap
        }, "ImageCopySize");
        AutomationProperties.SetLiveSetting(info, Microsoft.UI.Xaml.Automation.Peers.AutomationLiveSetting.Polite);
        var tools = new ChipWrapPanel { HorizontalSpacing = 6, VerticalSpacing = 6, HorizontalAlignment = HorizontalAlignment.Center };
        var stack = new StackPanel { Spacing = 8, Children = { preview,tools,controls,pan,info } };
        var dialog = new ContentDialog
        {
            XamlRoot = XamlRoot, RequestedTheme = ActualTheme, Tag = new FloatingPanel.Purpose("image-copy"),
            Title = UiLanguage.Pick("裁切与导出", "Crop and export"),
            Content = new ScrollViewer { Content = stack, MaxHeight = Math.Clamp(ActualHeight - 232, 140, 652),
                HorizontalScrollMode = ScrollMode.Disabled, VerticalScrollBarVisibility = ScrollBarVisibility.Auto },
            PrimaryButtonText = UiLanguage.Pick("另存为", "Save as"), CloseButtonText = UiLanguage.Pick("取消", "Cancel"),
            IsPrimaryButtonEnabled = false
        };
        int turns = 0, revision = 0;
        bool flip = false, resetting = false;
        ImageEdit? ready = null;
        async void Update()
        {
            if (resetting) return;
            var current = ++revision;
            dialog.IsPrimaryButtonEnabled = false;
            ready = null;
            if (aspect.SelectedIndex < 0 || scale.SelectedIndex < 0) return;
            var ratio = formats[aspect.SelectedIndex];
            var edit = new ImageEdit(ratio.X, ratio.Y, int.Parse(ChoiceKey(scale)), turns, flip, (int)pan.Value);
            var transform = edit.Transform(task.Settings);
            var bounds = transform.Bounds;
            var w = turns % 2 == 0 ? transform.ScaledWidth : transform.ScaledHeight;
            var h = turns % 2 == 0 ? transform.ScaledHeight : transform.ScaledWidth;
            pan.Visibility = w == bounds.Width && h == bounds.Height ? Visibility.Collapsed : Visibility.Visible;
            pan.Header = w - bounds.Width > h - bounds.Height ?
                UiLanguage.Pick("左右取景", "Move crop horizontally") : UiLanguage.Pick("上下取景", "Move crop vertically");
            var size = $"{bounds.Width} × {bounds.Height} px";
            info.Text = size + UiLanguage.Pick("  ·  正在预览…", "  ·  Preparing preview…");
            try
            {
                await Task.Delay(90);
                if (current != revision || _disposed) return;
                using var image = await EncodeImageCopyAsync(task, edit, ChoiceKey(format) == "jpg");
                if (current != revision || _disposed) return;
                using var stream = image.AsRandomAccessStream();
                var picture = new BitmapImage { DecodePixelWidth = Math.Min(720, (int)bounds.Width) };
                await picture.SetSourceAsync(stream);
                if (current != revision || _disposed) return;
                preview.Source = picture;
                info.Text = size + UiLanguage.Pick("  ·  副本不含生成参数，原图不变。", "  ·  No prompt metadata. Original unchanged.");
                ready = edit;
                dialog.IsPrimaryButtonEnabled = true;
            }
            catch (Exception error)
            {
                if (current == revision && !_disposed) info.Text = UiLanguage.Pick("预览失败。", "Preview failed. ") + error.Message;
            }
        }
        void Tool(string id, string text, Action change)
        {
            var button = Identify(new Button { Content = text, Padding = new Thickness(9,4,9,4),
                Style = (Style)resources["ToolbarButtonStyle"] }, id);
            button.Click += (_, _) => { resetting = true; change(); resetting = false; Update(); };
            tools.Children.Add(button);
        }
        // Mirror is defined on the final display. After a flip the equivalent
        // rotation of the underlying pixels goes in the opposite direction.
        Tool("ImageCopyRotate", UiLanguage.Pick("右转 90°", "Rotate 90°"), () => turns = (turns+(flip ? 3 : 1))%4);
        Tool("ImageCopyFlip", UiLanguage.Pick("水平翻转", "Flip"), () => flip = !flip);
        Tool("ImageCopyReset", UiLanguage.Pick("还原", "Reset"), () =>
        {
            aspect.SelectedIndex = 0; scale.SelectedIndex = 1; turns = 0; flip = false; pan.Value = 50;
        });
        foreach (var choice in new[] { aspect, scale, format }) choice.SelectionChanged += (_, _) => Update();
        pan.ValueChanged += (_, _) => Update();
        dialog.Opened += (_, _) => Update();
        try
        {
            return (await dialog.ShowAsync() == ContentDialogResult.Primary ? ready : null, ChoiceKey(format) == "jpg");
        }
        finally { ++revision; }
    }
}
