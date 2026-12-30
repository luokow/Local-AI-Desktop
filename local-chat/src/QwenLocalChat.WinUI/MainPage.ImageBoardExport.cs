using Microsoft.UI.Xaml.Controls;
using Microsoft.Windows.Storage.Pickers;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private async Task ExportImageBoardAsync(ImageSession task, IReadOnlyList<ImageSession> ordered)
    {
        if (!OwnsImage(task)) return;
        var kind = ImageChoice(ArtText("导出用途", "Export"), "ImageBoardExportKind", [
            ("album", ArtText("画册 · 离线 HTML", "Album · offline HTML")),
            ("storyboard", ArtText("分镜联系表 · 离线 HTML", "Storyboard contact sheet · offline HTML")),
            ("video", ArtText("视频素材 · PNG ZIP", "Video materials · PNG ZIP"))], "album");
        var notice = ArtNote(ArtText("按图板顺序导出选用的画面。草稿、提示词和生成参数不随图导出。",
            "Chosen pictures in board order. Drafts, prompts and generation settings stay here."), "ArtExportNotice");
        var body = new StackPanel { Spacing = 8, Children = { kind, notice } };
        var picks = new List<(ImageSession Session,CheckBox Box)>();
        var dialog = ArtDialog("BoardExport",ArtText("选图导出","Export selection"),body,ArtText("选择位置","Choose location"));
        foreach (var (frame,index) in ordered.Select((s,i) => (s,i)))
        {
            if (frame.State != ImageState.Completed) continue;
            var thumb = _images!.CanExportFrame(task.Series, frame)
                ? await ReadVerifiedImageAsync(_imageStore!.Output(frame.Id),frame,148) : null;
            if (!OwnsImage(task)) return;
            var check = ChatCheck("ArtExportPick"+index,$"{index+1:00}   {ImageHome.Caption(frame,!UiLanguage.IsEnglish)}",thumb != null);
            check.IsEnabled = thumb != null;
            var line = new Grid { ColumnSpacing = 10 };
            line.ColumnDefinitions.Add(new() { Width = new Microsoft.UI.Xaml.GridLength(76) });
            line.ColumnDefinitions.Add(new());
            line.Children.Add(new Image { Height = 54, Source = thumb, Stretch = Microsoft.UI.Xaml.Media.Stretch.Uniform });
            Grid.SetColumn(check,1);
            line.Children.Add(check);
            body.Children.Add(line);
            picks.Add((frame,check));
            check.Checked += (_,_) => dialog.IsPrimaryButtonEnabled = true;
            check.Unchecked += (_,_) => dialog.IsPrimaryButtonEnabled = picks.Any(p => p.Box.IsChecked == true);
            if (thumb == null) body.Children.Add(ArtNote(_images!.Chosen(task.Series,frame.Frame) != frame
                ? ArtText("请先回到画组，采用本组的一个版本。","Choose a version in this sequence before exporting.")
                : frame.PictureHash == null
                    ? ArtText("请先单独打开这张图核对原图，再选图导出。","Open this picture first to verify it, then export again.")
                    : ArtText("原图缺失或已变化，已停用此项。","Missing or changed file. This item is unavailable.")));
        }
        dialog.IsPrimaryButtonEnabled = picks.Any(p => p.Box.IsChecked == true);
        while (await dialog.ShowAsync() == ContentDialogResult.Primary && OwnsImage(task))
        {
            var sessions = picks.Where(p => p.Box.IsChecked == true).Select(p => p.Session).ToArray();
            var choices = _images!.ExportBoard(task.Series,sessions.Select(p => p.Frame).ToArray());
            if (!sessions.Select(s => s.Id).SequenceEqual(choices.Select(c => c.VersionId)))
                throw new InvalidDataException(ArtText("画组已变化，请重新选择。","Please reselect the changed sequence."));
            try
            {
                await SaveImageBoardCopyAsync(task, sessions, ChoiceKey(kind));
                return;
            }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException or InvalidDataException)
            {
                // Keep the caller's unsaved order and this dialog's exact subset and format.
                if (!OwnsImage(task)) return;
                notice.Text = ArtText("未能导出。", "Export failed. ") + error.Message;
                SetImageStatus(notice.Text);
            }
        }
    }

    private async Task SaveImageBoardCopyAsync(ImageSession task, ImageSession[] sessions, string kind)
    {
        bool video = kind == "video", storyboard = kind == "storyboard";
        var extension = video ? ".zip" : ".html";
        var picker = new FileSavePicker(XamlRoot.ContentIslandEnvironment.AppWindowId) { SuggestedFileName = video ? "LocalAI-video-materials" : storyboard ? "LocalAI-storyboard" : "LocalAI-album", DefaultFileExtension = extension };
        picker.FileTypeChoices.Add(video ? "PNG ZIP" : "Offline HTML", [extension]);
        var opened = DateTime.UtcNow;
        var file = await picker.PickSaveFileAsync();
        if (file == null || !OwnsImage(task)) return;
        var path = Path.GetFullPath(file.Path);
        var store = _imageStore!;
        if (!Path.GetExtension(path).Equals(extension, StringComparison.OrdinalIgnoreCase) || store.IsOriginalPath(path))
            throw new IOException(ArtText("请另选一个尚不存在的文件名，原图不会被覆盖。", "Choose a new file name; originals and existing files are never overwritten."));
        Stream Verified(ImageSession session)
        {
            var stream = File.OpenRead(store.Output(session.Id));
            if (ImageSessionStore.Matches(stream.Name,session.PictureHash!)) return stream;
            stream.Dispose();
            throw new InvalidDataException(ArtText("原图已变化，未导出。","Original changed. Nothing was exported."));
        }
        string caption = storyboard ? ArtText("分镜","Shot") : ArtText("画面","Picture");
        var title = storyboard ? ArtText("分镜表","Storyboard") : ArtText("画册","Album");
        var items = sessions.Select((s,i) => new ImageBoardExportSource($"frame-{i+1:000}.png", $"{caption} {i+1:00}", () => Verified(s))).ToArray();
        var temporary = Path.Combine(Path.GetDirectoryName(path)!, $".{Guid.NewGuid():N}.tmp");
        var output = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None, 81920, true);
        var cleanupWarning = "";
        try
        {
            await using (output)
            {
                await Task.Run(() =>
                {
                    if (video) ImageBoardExporter.WriteVideoMaterialsZip(output,items);
                    else ImageBoardExporter.WriteAlbumHtml(output,items,title,storyboard);
                });
                await output.FlushAsync();
            }
            if (!OwnsImage(task)) return;
            await ImageBoardExporter.PublishAsync(temporary,path,opened);
        }
        finally
        {
            // A cleanup failure must not ask the user to repeat a completed export.
            try { File.Delete(temporary); }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException)
            {
                cleanupWarning = ArtText("。未能清理临时文件：", ". Could not remove the temporary file: ") + temporary;
            }
        }
        if (OwnsImage(task)) SetImageStatus(ArtText("已导出画组副本：", "Storyboard copy exported: ") + path + cleanupWarning);
    }
}
