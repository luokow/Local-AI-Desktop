using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.Windows.Storage.Pickers;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static string ArchiveCaption(ArchiveKind kind) => kind switch
    {
        ArchiveKind.Work => ArtText("可续做作品包", "Editable work package"),
        ArchiveKind.Picture => ArtText("图片与做法", "Picture and recipe"),
        ArchiveKind.History => ArtText("对话历史", "Chat history"),
        _ => ArtText("全库备份", "Library backup")
    };

    private Task ArchiveCenterAsync()
    {
        var sheet = new StudioSheet(this, "ArchiveCenter", ArtText("备份与导入", "Back up and import"), allowBackdrop:true);
        sheet.Note(ArtText("全库备份包含四区已保存的记录，也包括已归档和回收站里的内容。只带走一部作品，请从「我的作品」点开它。",
            "Library backups include saved records from all four areas, including the archive and recycle bin. To take one work, open it in My works."));
        sheet.Note(ArtText("全库还包含已导入的文档翻译任务（包括尚未翻译的文档）和资料夹中已保存的识别结果与校正。完整原件可能含未选用的正文和附件。只扫描过的文件不会自动加入。保存前可逐项核对。",
            "A full backup also includes imported translation tasks, even if untranslated, and saved OCR text and corrections. Complete sources may contain unused text and attachments. Scanning alone does not include a file. Review the list before saving."));
        sheet.Add("ArchiveLibrary", ArtText("备份全库…", "Back up library…"),
            () => ArchiveActionAsync(() => ExportArchiveAsync(ArchiveKind.Library)));
        sheet.Add("ArchiveRestore", ArtText("验证并恢复副本…", "Verify and restore a copy…"),
            () => ArchiveActionAsync(() => ReadArchiveAsync(false)));
        sheet.Add("ArchiveHistory", ArtText("导入对话历史…", "Import chat history…"),
            () => ArchiveActionAsync(() => ReadArchiveAsync(true)));
        sheet.Add("ArchiveReopen", ArtText("打开已恢复的副本…", "Reopen restored copy…"),
            () => ArchiveActionAsync(async () =>
            {
                var parent = await ArchiveFolderAsync(ArtText("选择 LocalAI- 开头的副本目录", "Select the LocalAI- copy folder"));
                if (parent != null) await OfferCopyAsync(Path.Combine(parent, "local-chat"), false);
            }));
        sheet.Note(ArtText("只在本机操作。恢复和导入都会新建独立目录，当前库保持原样。",
            "Everything stays on this PC. Restore and import create separate folders and leave this library intact."));
        return sheet.ShowAsync();
    }

    private async Task ArchiveActionAsync(Func<Task> action)
    {
        try { await action(); }
        catch (OperationCanceledException) { }
        catch (Exception e)
        {
            if (_disposed) return;
            var reason = e switch
            {
                PortableArchive.ComicChangedException => ArtText("图片校对资料已变动或无法读取。请检查原任务，重新预览后再保存。",
                    "Review files changed or could not be read. Check the original job and preview again before saving."),
                HistoryIdentityException => ArtText("有重复编号或记录归属不明。请核对原始记录或换一份备份。", "Record IDs conflict or their owner is unclear. Check the original or use another backup."),
                UnauthorizedAccessException => ArtText("无法访问文件。请另选有读写权限的本机位置。", "Access denied. Pick a local folder you can read and write."),
                IOException when e is not EndOfStreamException => ArtText("文件被占用、已存在或空间不足。请检查文件后另选新名称或目录。", "File busy, name in use or insufficient space. Check the files and choose a new name or folder."),
                _ => ArtText("请检查版本、编号、文件完整性和路径。只支持本机普通文件、Local AI 资料包和 sessions.json。", "Check version, IDs, integrity and paths. Use local files, Local AI archives or sessions.json.")
            };
            await ShowArchiveProblemAsync(ArtText("未完成，原库已保留", "Not completed. Original library kept"), reason);
        }
    }

    private async Task ShowArchiveProblemAsync(string title, string reason)
    {
        var panel = new StackPanel { Children = { ArtNote(reason, "ArchiveProblem") } };
        await ArtDialog("ArchiveProblem", title, panel).ShowAsync();
    }

    private async Task<T> ArchiveTaskAsync<T>(string title, Func<CancellationToken,T> work)
    {
        using var stop = new CancellationTokenSource();
        var status = ArtNote(ArtText("正在核对本机资料，随时可以取消。", "Checking local files. You can cancel at any time."), "ArchiveStatus");
        var dialog = ArtDialog("ArchiveProgress", title, new StackPanel { Children = { status } });
        dialog.CloseButtonText = ArtText("取消", "Cancel");
        var done = false;
        var ready = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        dialog.Opened += (_,_) => ready.TrySetResult(true);
        dialog.Closing += (_, e) =>
        {
            if (done) return;
            e.Cancel = true;
            stop.Cancel();
            status.Text = ArtText("正在取消…","Cancelling…");
        };
        async Task ShowProgressAsync()
        {
            try { await dialog.ShowAsync(); }
            finally { ready.TrySetResult(false); }
        }
        var visible = ShowProgressAsync();
        try
        {
            if (!await ready.Task) throw new OperationCanceledException();
            return await Task.Run(() => work(stop.Token), stop.Token);
        }
        finally
        {
            done = true;
            if (!visible.IsCompleted) dialog.Hide();
            await visible;
        }
    }

    private async Task<string?> ArchiveFolderAsync(string label)
    {
        var picker = new FolderPicker(XamlRoot.ContentIslandEnvironment.AppWindowId) { CommitButtonText = label };
        var folder = await picker.PickSingleFolderAsync();
        return _disposed ? null : folder?.Path;
    }

    private async Task ExportArchiveAsync(ArchiveKind kind, string? key = null, ImageSession? image = null)
    {
        var root = _shared.Paths!.LocalChatRoot;
        if (image != null)
        {
            if (!OwnsImage(image)) return;
            CaptureImageDraft(image);
            if (!SaveImages()) throw MissingSource();
        }
        var model = image?.ApiReceipt ?? (image?.Local == null ? ImageModelName : ArtText("本机图片", "Local picture"));
        var comicPackRoot = _shared.Settings.HanhuaPackRoot;
        var package = await ArchiveTaskAsync(ArchiveCaption(kind), stop => kind switch
        {
            ArchiveKind.Work => PortableArchive.ForWork(root, key!, stop, comicPackRoot),
            ArchiveKind.Picture => PortableArchive.ForImage(root, key!, model, stop),
            _ => PortableArchive.ForLibrary(root, stop, comicPackRoot)
        });
        if (!_disposed) await PreviewArchiveAsync(package, true);
    }

    private async Task ReadArchiveAsync(bool history)
    {
        var picker = new FileOpenPicker(XamlRoot.ContentIslandEnvironment.AppWindowId);
        foreach (var extension in history ? new[] { ".json", ".laibackup" } : new[] { ".laipack", ".laibackup", ".lairecipe" })
            picker.FileTypeFilter.Add(extension);
        var file = await picker.PickSingleFileAsync();
        if (file == null || _disposed) return;
        var path = file.Path;
        var json = history && Path.GetExtension(path).Equals(".json", StringComparison.OrdinalIgnoreCase);
        var archive = await ArchiveTaskAsync(ArtText("验证资料", "Verify files"), stop =>
            json ? PortableArchive.History(path) : PortableArchive.Read(path, stop));
        if (_disposed) return;
        if (history && !json)
        {
            var chats = archive.Rows().Where(r => r.Area == "chat").Select(r => r.Id).ToArray();
            if (chats.Length == 0) throw new InvalidDataException();
            archive = archive.OnlyChats(chats);
        }
        await PreviewArchiveAsync(archive, false);
    }

    private static ArchiveRow ArchiveChoiceLabel(ArchiveRow row) => row.Location switch
    {
        ArchiveLocation.Archived => row with { Title = ArtText("【已归档】", "[Archived] ") + row.Title },
        ArchiveLocation.RecycleBin => row with { Title = ArtText("【回收站】", "[Recycle bin] ") + row.Title },
        _ => row
    };

    private async Task PreviewArchiveAsync(PortableArchive archive, bool exporting)
    {
        IReadOnlyList<ArchiveRow>? current = null;
        if (!exporting)
        {
            var root = _shared.Paths!.LocalChatRoot;
            try { current = await Task.Run(() => PortableArchive.CurrentRows(root,
                archive.Kind == ArchiveKind.Library && archive.Rows().Any(r => r.DocumentAsset.HasValue))); }
            catch (Exception) { /* A damaged library must not block recovery into a new one. */ }
        }
        while (!_disposed)
        {
            var panel = new StackPanel { Spacing = 8 };
            var rows = archive.Rows().ToArray();
            var counts = rows.GroupBy(r => r.Area).Select(g => $"{ArchiveArea(g.Key)} {g.Count()}");
            var archived = rows.Count(r => r.Location == ArchiveLocation.Archived);
            var deleted = rows.Count(r => r.Location == ArchiveLocation.RecycleBin);
            var locations = archive.Kind == ArchiveKind.Library || archived + deleted > 0
                ? "\n" + ArtText($"其中已归档 {archived} 条，回收站 {deleted} 条。副本保留原状态。",
                    $"Includes {archived} archived and {deleted} in the recycle bin. The copy keeps these states.")
                : "";
            panel.Children.Add(ArtNote(archive.Created.ToLocalTime().ToString("yyyy-MM-dd HH:mm") + "\n" +
                string.Join("   ", counts) + locations, "ArchiveCounts"));
            var documentAssets = rows.Where(r => r.DocumentAsset.HasValue).Select(r => archive.Assets[r.DocumentAsset!.Value]).ToArray();
            if (documentAssets.Length > 0)
            {
                var unavailable = documentAssets.Count(a => a.State is AssetState.Missing or AssetState.Changed);
                var excluded = documentAssets.Count(a => a.State == AssetState.Excluded);
                var scope = exporting
                    ? ArtText("文档会带上原件快照、未采纳译稿、采纳记录和资料夹历次校正。校正过一处也可能带入整份原件，包括正文、批注和内嵌图片。不会复制来源目录。",
                        "Documents include snapshots, unaccepted drafts, approvals and saved corrections. Even one correction can include the entire source file with text, comments and embedded images. Source folders stay behind.")
                    : ArtText("在副本的「汉化 → 文档翻译」继续校对，或从「对话 → 本机资料夹」打开恢复的校正。不会自动翻译或发送。",
                        "In the copy, resume in Translation → Document translation or open restored corrections in Chat → Local documents. Nothing is translated or sent automatically.");
                if (unavailable > 0)
                    scope += "\n" + ArtText($"文档原件缺 {unavailable} 份。校正和译稿仍会保留。请先按内容找回对应原件，再恢复以继续编辑。",
                        $"{unavailable} document sources unavailable. Edits and drafts are kept. Relink the originals by content before restoring to continue editing.");
                if (excluded > 0)
                    scope += "\n" + ArtText($"另有 {excluded} 份来自日志等受限目录。仅保留译稿和手改记录，排除原件和提取原文。请回原库查看。",
                        $"{excluded} sources from logs or other protected folders are excluded. Only drafts and manual edits are kept. Review the originals in the original library.");
                panel.Children.Add(ArtNote(scope,"ArchiveDocuments"));
            }
            if (archive.Kind == ArchiveKind.Work)
                panel.Children.Add(ArtNote(ArtText("对话来源仅带留在作品里的选段。作为创作目标的对话、画组和视频会带上关联版本。", "Source chats contribute only saved excerpts. Linked destination chats, image series and videos include their versions.")));
            if (archive.Model is { } label)
                panel.Children.Add(ArtNote(label + "\n" + ArtText("请另行准备模型或重新配置服务。相同种子也可能生成不同画面。",
                    "Supply the model or reconnect the service. Results can differ even with the same seed."), "ArchiveModel"));
            var assets = archive.Assets.Where(a => !a.Folder).ToArray();
            var missing = assets.Count(a => !a.Available);
            var found = assets.Count(a => a.State == AssetState.Reconnected);
            panel.Children.Add(ArtNote(ArtText(
                $"素材 {assets.Length} 件，约 {archive.TotalBytes / 1048576d:0.##} MB。未带入 {missing}，找回 {found}。",
                $"{assets.Length} assets, about {archive.TotalBytes / 1048576d:0.##} MB. {missing} omitted, {found} relinked."), "ArchiveAssets"));
            var reviewable = archive.ComicReviews;
            var resultsOnly = archive.ComicsWithoutReview;
            if (reviewable + resultsOnly > 0)
                panel.Children.Add(ArtNote(ArtText(
                    $"图片汉化中，{reviewable} 项带校对稿，{resultsOnly} 项仅保留结果。编辑需本机复核工具，原任务不会重发。" +
                        (resultsOnly > 0 ? "可打开已有译图，单张可另存。若需校对，请在原库补齐对应原图、工作副本和校对资料后重新打包。" : ""),
                    $"Image translations with review files ({reviewable}) and results only ({resultsOnly}). Editing requires local tools. Jobs will not be resubmitted." +
                        (resultsOnly > 0 ? " Open available translations or save a single image. To edit, restore matching originals, working copies and review files in the original library, then export again." : "")),
                    "ArchiveComicReviews"));
            panel.Children.Add(ArtNote(exporting
                ? ArtText("资料包未加密，可能含私人稿件、附件和任务回执。保存前请核对范围。", "This unencrypted file may contain private drafts, attachments and job receipts. Check the scope before saving.")
                : ArtText("新建独立库，同名同号也不会替换原稿。请选择可信来源。", "A separate library keeps existing titles and IDs untouched. Use trusted sources.")));
            var resume = documentAssets.Length > 0
                ? ArtText("其他未完成的任务请回原库处理。", "Resume other unfinished tasks in the original library.")
                : ArtText("未完成的任务请回原库处理。", "Resume unfinished tasks in the original library.");
            panel.Children.Add(ArtNote(ArtText($"需重配连接的记录 {archive.Disconnected} 条。密钥、服务配置、日志、模型、游戏和运行队列不随包迁移。",
                $"{archive.Disconnected} records need reconnection. Keys, service settings, logs, models, games and live queues stay behind. ") + resume));
            var choose = false;
            var locate = false;
            var makeCopy = false;
            var dialog = ArtDialog("ArchivePreview", ArchiveCaption(archive.Kind), panel, exporting
                ? ArtText("选择保存位置", "Save as") : ArtText("恢复到新目录", "Restore copy"));
            if (!exporting && rows.Count(r => r.Area == "chat") > 0)
                panel.Children.Add(ArtCommand("ArchivePickChats", ArtText("只取指定对话…", "Choose chats only…"), () => { choose = true; dialog.Hide(); }));
            if (assets.Any(a => a.State is AssetState.Missing or AssetState.Changed && a.Sha256 != null))
                panel.Children.Add(ArtCommand("ArchiveReconnect", ArtText("选目录按内容找回…", "Relink by content…"), () => { locate = true; dialog.Hide(); }));
            if (exporting && found > 0)
                panel.Children.Add(ArtCommand("ArchiveMakeCopy", ArtText("用找回的素材直接新建副本…", "Create copy with relinked files…"),
                    () => { makeCopy = true; dialog.Hide(); }));
            if (missing > 0)
                panel.Children.Add(ArtNote(ArtText("缺件仍保留位置。没有原摘要的文件需在编辑器里手动重选。",
                    "Missing files keep their slots. Reselect files without a saved digest in the editor.")));
            if (!exporting && current == null) panel.Children.Add(ArtNote(ArtText("当前库无法完整读取，未比较同名记录。", "Current library unavailable. Names could not be compared.")));
            AddArchiveDetails(panel, rows, archive, current);
            var decision = await dialog.ShowAsync();
            if (_disposed) return;
            if (choose)
            {
                if (await PickArchiveChatsAsync(rows.Select(ArchiveChoiceLabel).ToArray()) is { } ids)
                    archive = archive.OnlyChats(ids);
                continue;
            }
            if (locate)
            {
                var folder = await ArchiveFolderAsync(ArtText("在此查找", "Search here"));
                if (folder != null) archive = await ArchiveTaskAsync(ArtText("按摘要核对", "Compare file digests"), stop => archive.Reconnect(folder, stop));
                continue;
            }
            if (!makeCopy && decision != ContentDialogResult.Primary) return;
            if (exporting && !makeCopy) await WriteArchiveAsync(archive);
            else
            {
                var folder = await ArchiveFolderAsync(ArtText("在此新建副本", "Create copy here"));
                if (folder == null) continue;
                var copy = await ArchiveTaskAsync(ArtText("恢复副本", "Restore copy"), stop => archive.Restore(folder, stop));
                if (!_disposed) await OfferCopyAsync(copy, true);
            }
            return;
        }
    }

    private async Task WriteArchiveAsync(PortableArchive archive)
    {
        var ext = archive.Kind switch { ArchiveKind.Picture => ".lairecipe", ArchiveKind.Work => ".laipack", _ => ".laibackup" };
        var picker = new FileSavePicker(XamlRoot.ContentIslandEnvironment.AppWindowId)
        {
            SuggestedFileName = "LocalAI-" + DateTime.Now.ToString("yyyyMMdd-HHmmss"), DefaultFileExtension = ext
        };
        picker.FileTypeChoices.Add(ArchiveCaption(archive.Kind), [ext]);
        var opened = DateTime.UtcNow;
        var file = await picker.PickSaveFileAsync();
        if (file == null || _disposed) return;
        var path = file.Path;
        if (!Path.GetExtension(path).Equals(ext, StringComparison.OrdinalIgnoreCase))
            throw new IOException();
        await ArchiveTaskAsync(ArtText("保存并回读验证", "Save and verify"), stop => { archive.Write(path, stop, opened); return true; });
        if (_disposed) return;
        var sheet = new StudioSheet(this,"ArchiveSaved",ArtText("已保存并验证", "Saved and verified"),allowBackdrop:true);
        sheet.Note(path, "ArchiveSavedPath");
        sheet.Add("ArchiveCheckCopy", ArtText("从此包恢复副本…", "Restore from this file…"), async () =>
        {
            var saved = await ArchiveTaskAsync(ArtText("验证资料", "Verify files"), stop => PortableArchive.Read(path, stop));
            await PreviewArchiveAsync(saved, false);
        });
        await sheet.ShowAsync();
    }

    private async Task OfferCopyAsync(string root, bool created)
    {
        var parent = PortableArchive.CopyParent(root);
        var panel = new StackPanel { Spacing = 8 };
        panel.Children.Add(ArtNote(parent, "ArchiveCopyPath"));
        panel.Children.Add(ArtNote(ArtText("将在独立窗口打开此库。下次从「备份与导入」选择上面的目录。只打开自己信任的本机副本。",
            "Open this library in a separate window. To reopen later, select the folder above in Back up and import. Only open a trusted local copy.")));
        var dialog = ArtDialog("ArchiveReady", created ? ArtText("副本已恢复", "Copy restored") : ArtText("打开副本", "Open copy"),
            panel, ArtText("打开副本", "Open copy"));
        dialog.CloseButtonText = ArtText("关闭", "Close");
        if (await dialog.ShowAsync() != ContentDialogResult.Primary || _disposed) return;
        var app = AppContext.BaseDirectory;
        if (!File.Exists(Path.Combine(app, "release-manifest.json")) || !Directory.Exists(Path.Combine(app, "Resources", "runtime")))
        {
            await ShowArchiveProblemAsync(ArtText("此版本无法打开独立副本", "This build cannot open a separate copy"),
                ArtText("请从带运行模板的 Local AI 发行版打开副本。目录已保留。", "Open this copy from a Local AI release with runtime templates. The folder is unchanged."));
            return;
        }
        var start = PortableArchive.OpenCopy(root, Environment.ProcessPath!);
        using var process = System.Diagnostics.Process.Start(start);
        if (process == null) throw new IOException();
    }
}
