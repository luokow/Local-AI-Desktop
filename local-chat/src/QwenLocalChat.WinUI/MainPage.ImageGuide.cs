using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using Microsoft.Windows.Storage.Pickers;
using QwenLocalChat.Core;
using Windows.Graphics.Imaging;
using Windows.UI;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private sealed record ImageReferenceSample(BitmapImage Thumbnail, uint Width, uint Height, IReadOnlyList<Color> Colors)
    {
        public ImageGenerationSettings Fit(ImageGenerationSettings current)
        {
            // Keep the same framing as a named preset when possible. Other ratios
            // are fitted to the generator's pixel budget and 16-pixel grid.
            var match = ImageFormats.FirstOrDefault(f => (long)f.Width * Height == (long)f.Height * Width);
            if (match.Width != 0) return current with { Width = match.Width, Height = match.Height };
            double aspect = Math.Clamp((double)Width / Height, .125, 8);
            double w = Math.Clamp(1024 * Math.Sqrt(aspect), 256, 2048);
            double h = Math.Clamp(w / aspect, 256, 2048);
            w = h * aspect;
            int Round(double x) => (int)Math.Round(x / ImageGenerationSettings.DimensionMultiple) * ImageGenerationSettings.DimensionMultiple;
            return current with { Width = Round(w), Height = Round(h) };
        }
    }

    private static async Task<ImageReferenceSample> ReadImageReferenceAsync(FileStream file)
    {
        using var stream = file.AsRandomAccessStream();
        var decoder = await BitmapDecoder.CreateAsync(stream);
        var width = decoder.OrientedPixelWidth;
        var height = decoder.OrientedPixelHeight;
        if ((double)width * height is < 1 or > 100_000_000) throw new InvalidDataException();
        double scale = Math.Min(1, 96d / Math.Max(width, height));
        uint Size(uint original) => Math.Max(1u, (uint)Math.Round(original * scale));
        var pixels = await decoder.GetPixelDataAsync(BitmapPixelFormat.Rgba8, BitmapAlphaMode.Straight,
            new BitmapTransform { ScaledWidth = Size(decoder.PixelWidth), ScaledHeight = Size(decoder.PixelHeight),
                InterpolationMode = BitmapInterpolationMode.Fant },
            ExifOrientationMode.RespectExifOrientation, ColorManagementMode.ColorManageToSRgb);
        var bytes = pixels.DetachPixelData();
        // Group near-identical pixels, skip transparent areas and merge adjacent bins.
        var bins = new Dictionary<int,(int Count, int R, int G, int B)>();
        for (var i = 0; i + 3 < bytes.Length; i += 4)
        {
            if (bytes[i + 3] < 128) continue;
            int r = bytes[i], g = bytes[i+1], b = bytes[i+2];
            int key = ((r >> 4) << 8) | ((g >> 4) << 4) | (b >> 4);
            var prior = bins.GetValueOrDefault(key);
            bins[key] = (prior.Count + 1, prior.R + r, prior.G + g, prior.B + b);
        }
        var palette = new List<Color>();
        foreach (var bin in bins.Values.OrderByDescending(b => b.Count))
        {
            var sample = Color.FromArgb(255, (byte)(bin.R/bin.Count), (byte)(bin.G/bin.Count), (byte)(bin.B/bin.Count));
            if (palette.Any(c => Math.Abs(c.R - sample.R) + Math.Abs(c.G - sample.G) + Math.Abs(c.B - sample.B) < 76))
                continue;
            palette.Add(sample);
            if (palette.Count == 5) break;
        }
        stream.Seek(0);
        var preview = new BitmapImage();
        if (width >= height) preview.DecodePixelWidth = (int)Math.Min(320, width);
        else preview.DecodePixelHeight = (int)Math.Min(320, height);
        await preview.SetSourceAsync(stream);
        return new(preview, width, height, palette);
    }

    private static string ImageColorLabel(Color c)
    {
        int max = Math.Max(c.R, Math.Max(c.G, c.B)), min = Math.Min(c.R, Math.Min(c.G, c.B));
        int delta = max - min;
        if (delta < 17) return max switch
        {
            < 42 => UiLanguage.Pick("黑", "black"), > 225 => UiLanguage.Pick("白", "white"),
            _ => UiLanguage.Pick("灰", "gray")
        };
        double hue = (max == c.R ? (double)(c.G-c.B) / delta : max == c.G
            ? 2 + (double)(c.B-c.R) / delta : 4 + (double)(c.R-c.G) / delta) * 60;
        return ((hue + 360) % 360) switch
        {
            < 15 or >= 345 => UiLanguage.Pick("红", "red"),
            < 45 => UiLanguage.Pick("橙", "orange"), < 68 => UiLanguage.Pick("黄", "yellow"),
            < 159 => UiLanguage.Pick("绿", "green"), < 195 => UiLanguage.Pick("青", "teal"),
            < 253 => UiLanguage.Pick("蓝", "blue"), < 300 => UiLanguage.Pick("紫", "purple"),
            _ => UiLanguage.Pick("玫红", "magenta")
        };
    }

    private bool _imageGuideDialog;
    private async void ImageGuide_Click(object sender, RoutedEventArgs e)
    {
        if (_imageGuideDialog || _imageFileAction || !ShowingImages || _images?.Active is not { } task || task == _runningImage) return;
        _imageGuideDialog = true;
        try { await EditImageGuideAsync(task); }
        catch (Exception error)
        {
            if (!_disposed && ShowingImages && _images?.Active == task)
                SetImageStatus(UiLanguage.Pick("未能打开参考。", "Reference unavailable. ") + error.Message);
        }
        finally { _imageGuideDialog = false; }
    }

    private async Task EditImageGuideAsync(ImageSession task)
    {
        var resources = Application.Current.Resources;
        TextBlock Note(string id, string caption = "") => Identify(new TextBlock
        {
            Style = (Style)resources["DialogBodyTextStyle"], TextWrapping = TextWrapping.Wrap, Text = caption
        }, id);
        Button Command(string id, string caption) => Identify(new Button
        {
            Style = (Style)resources["ToolbarButtonStyle"], Content = caption, HorizontalAlignment = HorizontalAlignment.Stretch
        }, id);
        CheckBox Option(string id, string caption) => Identify(new CheckBox
        {
            Style = (Style)resources["StableCheckBoxStyle"], Content = caption, IsChecked = true
        }, id);
        TextBox Field(string id, string label, string example)
        {
            var field = ImageField(id, label);
            field.PlaceholderText = example;
            field.TextWrapping = TextWrapping.Wrap;
            field.MaxHeight = 110;
            field.AcceptsReturn = true;
            return field;
        }
        var pick = Command("ImagePickReference", UiLanguage.Pick("选本地图片", "Choose image"));
        var original = Command("ImageCurrentReference", UiLanguage.Pick("用当前图", "Use this image"));
        original.Visibility = ImagePreview.Source == null ? Visibility.Collapsed : Visibility.Visible;
        var actions = new Grid { ColumnSpacing = 8 };
        actions.ColumnDefinitions.Add(new ColumnDefinition());
        actions.ColumnDefinitions.Add(new ColumnDefinition { Width = original.Visibility == Visibility.Visible
            ? new GridLength(1, GridUnitType.Star) : GridLength.Auto });
        Grid.SetColumn(original, 1);
        actions.Children.Add(pick);
        actions.Children.Add(original);
        var status = Note("ImageReferenceStatus", UiLanguage.Pick(
            "这里只取画幅和主色，不会发送这张图。要让模型看图，请用输入框下方的「素材」。",
            "This tool only samples colors and framing. Choose Materials to send a picture to the model."));
        var photo = new Image { Width = 86, Height = 86, Stretch = Stretch.Uniform };
        var colors = Option("ImageUseColors", UiLanguage.Pick("主色写入提示词", "Use colors"));
        var ratio = Option("ImageUseAspect", UiLanguage.Pick("借用画幅", "Use aspect ratio"));
        ReadingTypography.SetInterfaceSize(colors, 13);
        ReadingTypography.SetInterfaceSize(ratio, 13);
        var palette = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 4 };
        var options = new StackPanel { Spacing = 2, Children = { colors, palette, ratio } };
        var sample = new Grid { ColumnSpacing = 12, Visibility = Visibility.Collapsed };
        sample.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        sample.ColumnDefinitions.Add(new ColumnDefinition());
        Grid.SetColumn(options, 1);
        sample.Children.Add(photo);
        sample.Children.Add(options);
        var keep = Field("ImageKeep", UiLanguage.Pick("想保留", "Keep"), UiLanguage.Pick("如浅色门框、左侧的窗", "e.g. cream frame, window on the left"));
        var avoid = Field("ImageAvoid", UiLanguage.Pick("想避免", "Avoid"), UiLanguage.Pick("如路人、招牌上的文字", "e.g. passersby, shop lettering"));
        var size = Note("ImageGuideSize");
        var preview = Note("ImageGuidePreview");
        preview.IsTextSelectionEnabled = true;
        var note = Note("ImageGuideNotice", UiLanguage.Pick("要求会写进普通提示词，可继续修改，生成时不一定完全遵循。",
            "These instructions are ordinary prompt text. You can edit them before generating. Results may vary."));
        var stack = new StackPanel { Spacing = 8, Children = { actions, status, sample, keep, avoid, size,
            new ScrollViewer { MaxHeight = 120, Content = preview, VerticalScrollBarVisibility = ScrollBarVisibility.Auto }, note } };
        var dialog = new ContentDialog
        {
            XamlRoot = XamlRoot, RequestedTheme = ActualTheme, Tag = new FloatingPanel.Purpose("image-reference"),
            Title = UiLanguage.Pick("参考图与画面要求", "Visual reference"),
            Content = new ScrollViewer { Content = stack, MaxHeight = Math.Clamp(ActualHeight-224, 152, 640),
                HorizontalScrollMode = ScrollMode.Disabled, VerticalScrollBarVisibility = ScrollBarVisibility.Auto },
            PrimaryButtonText = UiLanguage.Pick("写入草稿", "Apply to draft"), CloseButtonText = UiLanguage.Pick("取消", "Cancel")
        };
        var before = ImagePrompt.Text;
        var settings = task.DraftSettings;
        ImageReferenceSample? selected = null;
        bool busy = false, closed = false;
        string Describe(Color c) => $"{ImageColorLabel(c)} #{c.R:X2}{c.G:X2}{c.B:X2}";
        void Update()
        {
            var parts = new List<string>();
            if (before.Length != 0) parts.Add(before);
            if (selected?.Colors.Count > 0 && colors.IsChecked == true)
                parts.Add(UiLanguage.Pick("配色参考　", "Palette  ") + string.Join(UiLanguage.Pick("、", ", "), selected.Colors.Select(Describe)));
            if (!string.IsNullOrWhiteSpace(keep.Text)) parts.Add(UiLanguage.Pick("保留　", "Keep  ") + keep.Text.Trim());
            if (!string.IsNullOrWhiteSpace(avoid.Text)) parts.Add(UiLanguage.Pick("避免出现　", "Avoid  ") + avoid.Text.Trim());
            preview.Text = string.Join("\r", parts);
            settings = selected != null && ratio.IsChecked == true ? selected.Fit(task.DraftSettings) : task.DraftSettings;
            size.Text = UiLanguage.Pick("本次草稿  ·  ", "Draft  ·  ") + ImageSizeText(settings);
            dialog.IsPrimaryButtonEnabled = !busy && settings.IsValid && (preview.Text != before || settings != task.DraftSettings);
        }
        async Task Select(bool fromResult)
        {
            if (busy || closed) return;
            busy = true;
            pick.IsEnabled = original.IsEnabled = false;
            Update();
            try
            {
                string path;
                if (fromResult) path = _imageStore!.Output(task.Id);
                else
                {
                    var picker = new FileOpenPicker(XamlRoot.ContentIslandEnvironment.AppWindowId);
                    foreach (var extension in new[] { ".png", ".jpg", ".jpeg", ".bmp", ".webp" }) picker.FileTypeFilter.Add(extension);
                    var result = await picker.PickSingleFileAsync();
                    if (result == null || closed || _disposed) return;
                    path = result.Path;
                }
                using var input = File.OpenRead(path);
                if (fromResult && await ImageGenerationClient.VerifyAsync(path, task) == null)
                    throw new InvalidDataException();
                var read = await ReadImageReferenceAsync(input);
                if (closed || _disposed) return;
                selected = read;
                photo.Source = read.Thumbnail;
                AutomationProperties.SetName(photo, Path.GetFileName(path));
                sample.Visibility = Visibility.Visible;
                colors.IsEnabled = read.Colors.Count > 0;
                palette.Children.Clear();
                foreach (var color in read.Colors)
                {
                    var swatch = new Border { Width = 23, Height = 16, CornerRadius = new CornerRadius(4),
                        Background = new SolidColorBrush(color), BorderThickness = new Thickness(1),
                        BorderBrush = (Brush)resources["ReadingEdgeBrush"] };
                    ToolTipService.SetToolTip(swatch, Describe(color));
                    AutomationProperties.SetName(swatch, Describe(color));
                    palette.Children.Add(swatch);
                }
                status.Text = $"{read.Width} × {read.Height}  ·  " + UiLanguage.Pick(
                    "只借画幅和颜色，不把图片交给生图程序。", "Only colors and framing. The image stays local and is not sent to the generator.");
                if (!colors.IsEnabled) status.Text += UiLanguage.Pick("未取到不透明的颜色。", " No opaque colors found.");
            }
            catch (Exception)
            {
                if (!closed && !_disposed) status.Text = UiLanguage.Pick("无法读取这张图，请重新选择。", "Could not read this image. Choose another.")
                    + (selected != null ? UiLanguage.Pick("仍沿用上张参考图。", " Previous reference kept.") : "");
            }
            finally
            {
                busy = false;
                if (!closed && !_disposed) { pick.IsEnabled = original.IsEnabled = true; Update(); }
            }
        }
        keep.TextChanged += (_, _) => Update();
        avoid.TextChanged += (_, _) => Update();
        colors.Checked += (_, _) => Update();
        colors.Unchecked += (_, _) => Update();
        ratio.Checked += (_, _) => Update();
        ratio.Unchecked += (_, _) => Update();
        pick.Click += async (_, _) => await Select(false);
        original.Click += async (_, _) => await Select(true);
        Update();
        dialog.Closed += (_, _) => closed = true;
        if (await dialog.ShowAsync() != ContentDialogResult.Primary || _disposed || !ShowingImages || _images?.Active != task
            || task == _runningImage || before != ImagePrompt.Text) return;
        var prior = (task.Draft, task.DraftSettings, task.LocalSettings, task.UpdatedAt);
        task.Draft = preview.Text;
        if (settings != task.DraftSettings) task.LocalSettings = true;
        task.DraftSettings = settings;
        if (task.State == ImageState.Draft) task.UpdatedAt = DateTimeOffset.UtcNow;
        if (!SaveImages())
        {
            (task.Draft, task.DraftSettings, task.LocalSettings, task.UpdatedAt) = prior;
            return;
        }
        ImagePrompt.Text = task.Draft;
        ImagePrompt.SelectionStart = ImagePrompt.Text.Length;
        ImagePrompt.Focus(FocusState.Programmatic);
        UpdateImageAction();
        RefreshImageChoices();
        RefreshRailHistory();
        UpdateStudioRecents();
    }
}
