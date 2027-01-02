using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using QwenLocalChat.Core;
using Windows.Foundation;
using Windows.Graphics.Imaging;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static async Task<(byte[] Pixels, int Width, int Height)> ProofPixelsAsync(string path, string expected)
    {
        using var file = File.OpenRead(path);
        if (!ImageSessionStore.Matches(path,expected))
            throw new InvalidDataException(ArtText("对照文件已变化，请恢复原件。","Comparison file changed. Restore the original."));
        using var input = file.AsRandomAccessStream();
        var decoder = await BitmapDecoder.CreateAsync(input);
        if ((long)decoder.PixelWidth * decoder.PixelHeight is < 1 or > 16_777_216) throw new InvalidDataException();
        var pixels = await decoder.GetPixelDataAsync(BitmapPixelFormat.Bgra8,BitmapAlphaMode.Straight,new BitmapTransform(),
            ExifOrientationMode.IgnoreExifOrientation,ColorManagementMode.DoNotColorManage);
        return (pixels.DetachPixelData(),(int)decoder.PixelWidth,(int)decoder.PixelHeight);
    }

    private async Task ShowEditProofAsync(ImageSession task)
    {
        var local = task.Result?.Conditioning;
        var cloud = task.Result?.ApiEditProof;
        var mask = cloud?.MaskSha256 ?? local?.MaskSha256;
        var raw = cloud?.RawSha256 ?? local?.RawSha256;
        if (mask == null || raw == null || task.Plan.Canvas is not { } source || task.PictureHash == null) return;
        var output = _imageStore!.Output(task.Id);
        var original = _imageStore.Output(source.Id);
        var maskFile = Path.ChangeExtension(output,".mask.png");
        var rawFile = Path.ChangeExtension(output,".raw.png");
        var before = await ProofPixelsAsync(original,source.Sha256);
        var after = await ProofPixelsAsync(output,task.PictureHash);
        var area = await ProofPixelsAsync(maskFile,mask);
        if (before.Width != after.Width || before.Height != after.Height ||
            before.Width != area.Width || before.Height != area.Height) throw new InvalidDataException();
        var diff = await Task.Run(() => ImageProof.Inspect(before.Pixels,after.Pixels,area.Pixels,before.Width,before.Height));
        if (!OwnsImage(task)) return;
        var rawOutside = cloud?.RawOutside ?? local?.RawOutside;
        var changed = cloud?.Changed ?? local?.Changed;
        var protectedCount = cloud?.Protected ?? local?.Protected;
        var counters = ArtNote(ArtText($"保护区 {diff.Protected:N0} 像素，模型直出改了 {rawOutside:N0}，合成后改了 {diff.OutsideChanged:N0}。允许区有 {diff.InsideChanged:N0} 像素变化。",
            $"Protected {diff.Protected:N0} pixels. Raw changed {rawOutside:N0}, final changed {diff.OutsideChanged:N0}. {diff.InsideChanged:N0} changed inside."),"ArtCounters");
        if (diff.OutsideChanged != 0 || diff.InsideChanged != changed || diff.Protected != protectedCount)
            counters.Text = ArtText("实际像素与记录不一致，请先核对原件。","Pixels differ from the saved counts. Check originals. ") + counters.Text;
        var sources = new List<(string Key,string Name,string Path,string Hash)>
        {
            ("final",ArtText("保护区合成","Protected result"),output,task.PictureHash),
            ("raw",ArtText("模型原候选","Raw candidate"),rawFile,raw),
            ("mask",ArtText("写入范围 · 白色可改","Mask · white is editable"),maskFile,mask),
            ("original",ArtText("原图","Original"),original,source.Sha256)
        };
        foreach (var group in task.Plan.SelectedInputs().Where(m => !m.TextOnly).GroupBy(m => m.Sha256,StringComparer.OrdinalIgnoreCase))
        {
            if (string.Equals(group.Key,source.Sha256,StringComparison.OrdinalIgnoreCase)) continue;
            sources.Add((group.First().Id, ArtText("参考 · ","Reference · ") + string.Join(" / ",group.Select(m => m.Name)),
                _imageStore.AssetPath(group.Key), group.Key));
        }
        var key = ImageChoice(ArtText("查看","View"),"ArtProofSource",sources.Select(x => (x.Key,x.Name)),"final");
        var zoom = ChatCheck("ArtProofFocus",ArtText("聚焦变化处","Focus on changes"),diff.Focus != null);
        var slider = Identify(new Slider { Minimum = 0, Maximum = 100, Value = 50, StepFrequency = 1 },"ArtProofSlider");
        AutomationProperties.SetName(slider,ArtText("左右滑动，比较原图和当前画面","Slide to compare with the original"));
        var baseImage = new Image { Stretch = Stretch.Uniform };
        var clip = new RectangleGeometry();
        var top = new Image { Stretch = Stretch.Uniform, Clip = clip };
        var bar = new Border { Width = 2, Background = new SolidColorBrush(Microsoft.UI.Colors.White),
            HorizontalAlignment = HorizontalAlignment.Left, IsHitTestVisible = false };
        var panel = new Grid { Children = { baseImage,top,bar } };
        var holder = new Viewbox { Stretch = Stretch.Uniform, MaxHeight = 304, Child = panel };
        var status = ArtNote("","ArtProofStatus");
        var body = new StackPanel { Spacing = 6, Children = { key,holder,status,slider,zoom,counters } };
        void Slide()
        {
            if (double.IsNaN(panel.Width)) return;
            var x = slider.Value / 100 * panel.Width;
            clip.Rect = new Rect(0,0,x,panel.Height);
            bar.Margin = new Thickness(Math.Max(0,x-1),0,0,0);
        }
        slider.ValueChanged += (_,_) => Slide();
        int revision = 0;
        async Task<BitmapImage> Crop(string path,string hash,ImageBox? box)
        {
            if (box == null) return await ReadArtAsync(path,hash,840);
            using var file = File.OpenRead(path);
            if (!ImageSessionStore.Matches(path,hash))
                throw new InvalidDataException(ArtText("文件已变化。","File changed."));
            using var memory = new MemoryStream(await ExtractArtAsync(file,box));
            using var input = memory.AsRandomAccessStream();
            var picture = new BitmapImage { DecodePixelWidth = 840 };
            await picture.SetSourceAsync(input);
            return picture;
        }
        async Task Refresh()
        {
            int token = ++revision;
            top.Source = baseImage.Source = null;
            bar.Visibility = slider.Visibility = Visibility.Collapsed;
            try
            {
                var entry = sources.Single(s => s.Key == ChoiceKey(key));
                bool compare = entry.Key is "final" or "raw" or "mask";
                zoom.IsEnabled = diff.Focus != null && (compare || entry.Key == "original");
                var box = zoom.IsEnabled && zoom.IsChecked == true ? diff.Focus : null;
                var current = await Crop(entry.Path,entry.Hash,box);
                var first = compare ? await Crop(original,source.Sha256,box) : current;
                if (token != revision || !OwnsImage(task)) return;
                panel.Width = 440;
                panel.Height = 440d * current.PixelHeight / Math.Max(1,current.PixelWidth);
                baseImage.Source = first;
                if (compare)
                {
                    top.Source = current;
                    bar.Visibility = slider.Visibility = Visibility.Visible;
                    Slide();
                }
                status.Text = compare ? entry.Name + ArtText("  ←  滑动对比  →  原图","  ←  Slide  →  Original") : entry.Name;
            }
            catch (Exception error)
            {
                if (token == revision) status.Text = ArtText("无法核对这张图，请恢复原件。","Restore the missing or changed picture. ") + error.Message;
            }
        }
        await Refresh();
        key.SelectionChanged += async (_,_) => await Refresh();
        zoom.Click += async (_,_) => await Refresh();
        if (OwnsImage(task)) await ArtDialog("Proof",ArtText("修正对照","Local edit proof"),body).ShowAsync();
        revision++;
    }
}
