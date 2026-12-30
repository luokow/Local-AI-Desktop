using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private async Task LocalEditAsync(ImageSession task)
    {
        var path = _imageStore!.Output(task.Id);
        var original = await ReadArtAsync(path, task.PictureHash, 0);
        if (!OwnsImage(task)) return;
        var marker = await LoadPixelAssistAsync(path, task.PictureHash!);
        if (!OwnsImage(task)) return;
        var area = SelectionView(original,true,markerAssist:marker,localRaster:true);
        var data = StudioStore.Load();
        var trip = data.Trips.FirstOrDefault(t => t.Destination == StudioArea.Image && t.TargetSession == task.Frame &&
            _images!.TargetSeries(task.Frame) == task.Series);
        var words = ImageField("StudioLettering",ArtText("圈住文字，写入新内容","Replace text inside the selection"));
        words.Text = trip?.Source.Area == StudioArea.Translation ? (trip.Source.Item == "art" ? trip.Instruction : trip.Source.Text) : "";
        words.TextWrapping = TextWrapping.Wrap;
        words.AcceptsReturn = true;
        words.MaxHeight = 112;
        var mode = ImageChoice(ArtText("处理方式","Method"), "StudioPaintMethod", [
            ("ink",ArtText("排黑字 · 自动估计底色","Dark type · sampled background")),
            ("light",ArtText("排白字 · 自动估计底色","Light type · sampled background")),
            ("paper",ArtText("白底黑字","Black on white")),
            ("restore",ArtText("从同尺寸原件恢复圈内像素","Restore from a matching image")),
            ("ink-over",ArtText("只加深色字 · 保留原底纹","Add dark text · keep background")),
            ("light-over",ArtText("只加浅色字 · 保留原底纹","Add light text · keep background"))],"ink");
        var instructions = ArtText("先圈一个文字框。自动底色适合简单背景。想在纹理上加字，可选「只加深色字」或「只加浅色字」。",
            "Mark a text box. Sample the background to replace text on a plain surface, or add text over the existing texture.");
        var explanation = ArtNote(instructions,"StudioEditHint");
        var chooseReference = ArtText("选择同尺寸原件…","Choose matching picture…");
        var restoreHint = ArtText("选择与当前图尺寸相同的原件。","Choose an original of the same size.");
        var reference = ArtCommand("StudioReference",chooseReference);
        reference.Visibility = Visibility.Collapsed;
        var view = new StackPanel { Spacing = 8, Children = { area.View, mode, words, reference, explanation } };
        var dialog = ArtDialog("LocalEdit",ArtText("排字与原件合成","Lettering & compositing"),view,ArtText("看效果","Preview"));
        byte[]? replacement = null;
        void UpdatePreview() => dialog.IsPrimaryButtonEnabled =
            reference.IsEnabled && (ChoiceKey(mode) != "restore" || replacement != null);
        mode.SelectionChanged += (_,_) =>
        {
            var key = ChoiceKey(mode);
            var restore = key == "restore";
            explanation.Text = key is "ink-over" or "light-over"
                ? ArtText("只在笔画处加字，原底纹和已有文字都会保留。","Only the strokes change. Existing text and texture stay underneath.")
                : restore ? restoreHint : instructions;
            words.Visibility = restore ? Visibility.Collapsed : Visibility.Visible;
            reference.Visibility = restore ? Visibility.Visible : Visibility.Collapsed;
            UpdatePreview();
        };
        reference.Click += async (_,_) =>
        {
            if (!reference.IsEnabled) return;
            reference.IsEnabled = false;
            UpdatePreview();
            try
            {
                // Cancelling keeps the prior choice. A failed replacement must
                // never make the next preview silently reuse its pixels.
                if (await ChooseArtAsync() is not { } file || !OwnsImage(task)) return;
                replacement = await ReadPicturePngAsync(file);
                reference.Content = Path.GetFileName(file);
                if (ChoiceKey(mode) == "restore") explanation.Text = restoreHint;
            }
            catch (Exception e)
            {
                replacement = null;
                reference.Content = chooseReference;
                explanation.Text = e.Message;
            }
            finally
            {
                reference.IsEnabled = true;
                UpdatePreview();
            }
        };
        byte[]? verified = null;
        dialog.PrimaryButtonClick += async (_,e) =>
        {
            if (area.Areas.Count == 0 || (ChoiceKey(mode) == "restore" ? replacement == null : string.IsNullOrWhiteSpace(words.Text)))
            {
                explanation.Text = ArtText("请先圈出区域，并输入文字或选择原件。","Mark a region and enter text or choose a picture.");
                e.Cancel = true;
                return;
            }
            if (!OwnsImage(task)) return;
            // Read once per explicit preview. A locked original must not dismiss
            // the editor or fall back to bytes from an earlier preview.
            var deferral = e.GetDeferral();
            try
            {
                var bytes = await File.ReadAllBytesAsync(path);
                if (!Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(bytes))
                    .Equals(task.PictureHash,StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException(ArtText("原图已变化，请恢复原图后重试。","The original changed. Restore it and try again."));
                verified = bytes;
            }
            catch (Exception error)
            {
                if (!OwnsImage(task)) return;
                e.Cancel = true;
                explanation.Text = error is InvalidDataException ? error.Message :
                    ArtText("未能读取原图，选区和调整已保留。请检查后重试。","Could not read the original. Your selection and edits are still here. Please try again. ") + error.Message;
                explanation.StartBringIntoView();
            }
            finally { deferral.Complete(); }
        };
        while (OwnsImage(task) && await dialog.ShowAsync() == ContentDialogResult.Primary)
        {
            if (!OwnsImage(task) || verified is not { } png) return;
            verified = null;
            var choice = ChoiceKey(mode);
            var restore = choice == "restore";
            var selection = area.Snapshot();
            var text = words.Text.Trim();
            byte[] pixels;
            try
            {
                pixels = await Task.Run(() => restore ? CreativeRaster.ComposeReferencePng(png,selection,replacement!)
                    : CreativeRaster.ReplaceRegionWithTextPng(png,selection,text,new(
                        ForegroundArgb: choice is "light" or "light-over" ? 0xffffffff : 0xff151515,
                        BackgroundArgb: choice == "paper" ? 0xffffffff : null,
                        PreserveBackground: choice is "ink-over" or "light-over")));
            }
            catch (InvalidDataException e)
            {
                explanation.Text = UiLanguage.IsEnglish ? "Check the selection, image size and text length." : e.Message;
                continue;
            }
            var preview = new BitmapImage();
            using var stream = new MemoryStream(pixels);
            using var input = stream.AsRandomAccessStream();
            await preview.SetSourceAsync(input);
            if (!OwnsImage(task)) return;
            var show = new Image { Source = preview, MaxHeight = 340, Stretch = Stretch.Uniform };
            var compare = ChatCheck("StudioShowOriginal",ArtText("查看原图","Show original"),false);
            compare.Checked += (_,_) => show.Source = original;
            compare.Unchecked += (_,_) => show.Source = preview;
            var origin = restore ? ImageOrigin.Composite : ImageOrigin.Typeset;
            var verify = ArtDialog("LocalPreview",LocalOrigin(origin),
                new StackPanel { Spacing = 8, Children = { show, compare, ArtNote(ArtText("仅保存新版本，不替换画组选用的原图。",
                    "Save a separate version without changing the selected picture.")) } },ArtText("保存新版本","Save version"));
            verify.SecondaryButtonText = ArtText("继续调整","Adjust");
            var answer = await verify.ShowAsync();
            if (answer == ContentDialogResult.Secondary) continue;
            if (answer != ContentDialogResult.Primary || !OwnsImage(task)) return;
            ImageSession edited;
            try
            {
                edited = await SaveLocalPictureAsync(pixels,origin,LocalOrigin(origin) + " · " + task.Title,task);
            }
            catch (Exception error) when (OwnsImage(task))
            {
                explanation.Text = ArtText("保存失败，选区和调整已保留。请检查后重试。","Save failed. Your selection and edits are still here. Please try again. ") + error.Message;
                continue;
            }
            OpenImages(edited.Id);
            return;
        }
    }
}
