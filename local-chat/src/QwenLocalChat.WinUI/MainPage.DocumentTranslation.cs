using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.Windows.Storage.Pickers;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private void OpenDocuments()
    {
        if (SelectedWorkspace == HanhuaModeItem) RunStudio(DocumentShelfAsync);
    }

    private ModelServiceConfig? DocumentModel() => IsHanhuaFillSharedWithChat() ? _shared.ModelConfig :
        _shared.ModelProfiles?.FindHanhuaFillProfile(_shared.Settings.HanhuaFillProfileId)?.Service;

    private static string DocumentTitle => ArtText("文档翻译", "Document translation");

    private async Task DocumentShelfAsync()
    {
        if (_shared.Paths == null) return;
        var store = new DocumentTranslationStore(_shared.Paths.LocalChatRoot);
        var choices = new StackPanel { Spacing = 8 };
        var warning = ArtNote("", "DocumentImportStatus");
        var body = new StackPanel { Spacing = 8, Children =
        {
            ArtNote(ArtText("仅在本机保存原件快照和译稿。选文件后先对照，不会自动翻译。",
                "Source copies and drafts stay on this device. Opening a file starts a review without translating.")),
            choices, warning
        }};
        var shelf = ArtDialog("DocumentShelf", DocumentTitle, body);
        DocumentTranslation? opened = null;
        bool busy = false;
        shelf.Closing += (_,e) => e.Cancel = busy;
        async Task ChooseAsync(string? id)
        {
            if (busy || _disposed) return;
            busy = true;
            choices.IsHitTestVisible = false;
            warning.Text = ArtText("正在打开…", "Opening…");
            try
            {
                if (id == null)
                {
                    var picker = new FileOpenPicker(XamlRoot.ContentIslandEnvironment.AppWindowId);
                    foreach (var extension in new[] { ".docx", ".txt", ".md", ".markdown" }) picker.FileTypeFilter.Add(extension);
                    var file = await picker.PickSingleFileAsync();
                    if (file == null) { warning.Text = ""; return; }
                    var path = file.Path;
                    opened = await Task.Run(() => store.Import(path));
                }
                else opened = await Task.Run(() => store.Open(id));
            }
            catch (Exception)
            {
                warning.Text = id == null
                    ? ArtText("未导入。请检查文件占用、编码或大小。暂不支持含宏、外部关系、嵌入对象、域或受保护的 DOCX。",
                        "Import failed. Check file access, encoding and size. DOCX macros, external links, embedded objects, fields and protection are unsupported.")
                    : ArtText("未打开。请检查任务占用和记录完整性。副本缺原件时，可在「备份与导入」打开资料包，按内容找回后恢复到新目录。",
                        "Cannot open this task. Check for another editor or incomplete records. For a missing source, open the backup in Back up and import, relink by content and restore a new copy.");
                warning.StartBringIntoView();
            }
            finally { busy = false; choices.IsHitTestVisible = true; }
            if (opened != null) shelf.Hide();
        }
        var import = ArtCommand("DocumentImport", ArtText("导入 DOCX、TXT 或 Markdown", "Import DOCX, TXT or Markdown"),
            async () => await ChooseAsync(null));
        WrapDocumentAction(import);
        choices.Children.Add(import);
        choices.Children.Add(ArtNote(ArtText("DOCX 正文与表格最多 16 MiB，文本最多 2 MiB，支持 UTF-8 或带字节序标记的 Unicode。最多 5,000 个片段。",
            "DOCX body and tables up to 16 MiB. Text up to 2 MiB, UTF-8 or Unicode with a BOM. Up to 5,000 fragments.")));
        var tasks = await Task.Run(() => store.List().ToArray());
        if (tasks.Length > 0) choices.Children.Add(ArtNote(ArtText("继续校对", "Continue reviewing")));
        foreach (var item in tasks)
        {
            var label = item.Version == 0 ? ArtText("记录不完整", "Incomplete task") :
                $"{Path.GetFileName(item.Original)}  {item.Created.ToLocalTime():MM-dd HH:mm}";
            if (item.SourceExcluded) label += ArtText("  原件受限，请回原库校对", "  Source excluded. Review in the original library.");
            else if (item.MissingSnapshot) label += ArtText("  原件缺失", "  Source missing");
            var button = ArtCommand("DocumentResume" + item.Id, $"{label}  {item.Id[..8]}", async () => await ChooseAsync(item.Id));
            var caption = ArtNote($"{label}  {item.Id[..8]}");
            caption.IsTextSelectionEnabled = false;
            button.Content = caption;
            button.IsEnabled = item.Version != 0 && !item.SourceExcluded;
            choices.Children.Add(button);
        }
        try
        {
            if (!_disposed) await shelf.ShowAsync();
            if (opened != null && !_disposed) await EditDocumentAsync(opened);
        }
        finally { opened?.Dispose(); }
    }

    private static void WrapDocumentAction(Button button)
    {
        if (button.Content is string label)
            button.Content = new TextBlock { Text = label, TextWrapping = TextWrapping.Wrap, TextAlignment = TextAlignment.Center };
    }

    private async Task EditDocumentAsync(DocumentTranslation job)
    {
        var info = job.Info;
        var index = Enumerable.Range(0, info.Count).FirstOrDefault(i => !job[i].Accepted);
        var oldIssues = Enumerable.Range(0, info.Count).Where(job.NeedsControlReview).ToHashSet();
        var status = ArtNote("", "DocumentProgress");
        var position = ArtNote("", "DocumentPosition");
        var source = TranslationField("DocumentSource", ArtText("原文", "Source"));
        source.IsReadOnly = true;
        var draft = TranslationField("DocumentEdit", ArtText("译文", "Translation"));
        draft.MaxLength = 16000;
        var scale = (ReadingTypography)Application.Current.Resources["ReadingTypeScale"];
        draft.FontSize = source.FontSize = scale.InputFontSize;
        var context = ArtNote("", "DocumentContext");
        var notice = ArtNote("", "DocumentNotice");
        var filename = ImageField("DocumentFilename", ArtText("新文件名", "New filename"));
        filename.Text = Path.GetFileNameWithoutExtension(info.Original) + ArtText("-译文", "-translated") + Path.GetExtension(info.Original);
        var previous = ArtCommand("DocumentPrevious", ArtText("上一处","Previous"));
        var next = ArtCommand("DocumentNext", ArtText("下一处","Next"));
        var pending = ArtCommand("DocumentUnreviewed", ArtText("下一处未确认","Next unreviewed"));
        var problem = ArtCommand("DocumentIssue", ArtText("下一处异常或结果未知","Next invalid or unknown result"));
        var save = ArtCommand("DocumentSave", ArtText("存草稿", "Save draft"));
        var accept = ArtCommand("DocumentAccept", ArtText("采纳译文", "Accept"));
        accept.Style = (Style)Application.Current.Resources["CompactPrimaryButtonStyle"];
        var keep = ArtCommand("DocumentKeep", ArtText("确认保留原文", "Keep original"));
        var single = ArtCommand("DocumentTranslateOne", ArtText("本机翻译此处…","Translate this part locally…"));
        var all = ArtCommand("DocumentTranslateAll", ArtText("本机翻译剩余片段…","Translate remaining parts locally…"));
        var export = ArtCommand("DocumentExport", ArtText("选择目录并另存","Choose folder and save copy"));
        var panel = new StackPanel { Spacing = 8, Children =
        {
            ArtPair(previous,next), position, source, draft, ArtPair(save,accept), keep, pending,
            context, single, all, problem,
            ArtNote(ArtText("按原格式拆分片段。控制符和代码留在原位。手改或确认后锁定，切换与关闭时保存。另存只写入已确认的片段。",
                "Formatting splits the text into parts. Codes stay in place. Edits and accepted parts are protected. Switching or closing saves drafts. Only confirmed parts go into the copy.")),
            filename, export
        }};
        var question = ArtNote("", "DocumentQuestion");
        var yes = ArtCommand("DocumentConfirm", ArtText("确认本机翻译","Confirm local translation"));
        var no = ArtCommand("DocumentDecline", ArtText("返回校对","Back to review"));
        var confirm = new StackPanel { Spacing = 8, Visibility = Visibility.Collapsed, Children = { question, yes, no } };
        var cancel = ArtCommand("DocumentCancel", ArtText("停止翻译","Stop translation"));
        foreach (var button in new[] {previous, next, save, accept, keep, pending, single, all, problem, export, yes, no, cancel})
            WrapDocumentAction(button);
        cancel.Visibility = Visibility.Collapsed;
        var body = new StackPanel { Spacing = 8, Children = {
            ArtNote($"{Path.GetFileName(info.Original)}  {info.Id[..8]}"), status, notice, confirm, cancel, panel
        }};
        var dialog = ArtDialog("DocumentReview", DocumentTitle, body);
        bool exporting = false;
        int? selected = null;
        ModelServiceConfig? approved = null;
        CancellationTokenSource? stop = null;

        void Report(string message)
        {
            notice.Text = message;
            if (message.Length != 0) notice.StartBringIntoView();
        }
        void Counts()
        {
            var c = job.Counts;
            status.Text = ArtText($"共 {info.Count} 处，已收到 {c.Received}，已存译稿 {c.Saved}，已确认 {c.Accepted}，结果未知 {c.Unknown}，未发 {c.Unsent}，格式异常 {c.Invalid}。",
                $"{info.Count} parts. Received {c.Received}, saved drafts {c.Saved}, confirmed {c.Accepted}, unknown {c.Unknown}, unsent {c.Unsent}, invalid {c.Invalid}.");
            if (oldIssues.Count > 0)
                status.Text += ArtText($"\n有 {oldIssues.Count} 处旧译文缺原文中的变量或控制符。可点“下一处异常或结果未知”核对。另存会沿用已确认的译文。",
                    $"\nMissing placeholders or codes in prior translations ({oldIssues.Count}). Review with “Next invalid or unknown result”. Saved copies keep confirmed text.");
            all.IsEnabled = c.Eligible > 0;
            single.IsEnabled = job[index].Eligible;
            pending.IsEnabled = c.Accepted < info.Count;
            problem.Visibility = Enumerable.Range(0,info.Count).Any(NeedsCheck) ? Visibility.Visible : Visibility.Collapsed;
            export.IsEnabled = c.Accepted != 0;
        }
        bool NeedsCheck(int i) => oldIssues.Contains(i) ||
            !job[i].Accepted && job[i].Delivery is DocumentDelivery.Invalid or DocumentDelivery.Unknown;
        void SaveAction(bool accepted, bool original = false)
        {
            if (!Save(accepted, true, original)) return;
            Show();
            Report(original ? ArtText("此处将保留原文。","Original kept.") : accepted ?
                ArtText("已采纳。","Accepted.") : ArtText("已存为草稿。","Draft saved."));
        }
        void Show()
        {
            var part = job.Parts[index];
            var edit = job[index];
            var label = part.Table == 0 ? "" : ArtText($"表 {part.Table} 行 {part.Row} 格 {part.Cell}  ",
                $"Table {part.Table} row {part.Row} cell {part.Cell}  ");
            var state = oldIssues.Contains(index) ? ArtText("已确认，缺变量或控制符", "Confirmed, missing placeholder or code") :
                edit.KeepOriginal ? ArtText("保留原文", "Keep original") : edit.Accepted ? ArtText("已确认", "Confirmed") :
                edit.Edited ? ArtText("手改草稿", "Edited draft") : edit.Delivery switch
                {
                    DocumentDelivery.Unknown => ArtText("结果未知，请手动校对", "Unknown result. Review manually"),
                    DocumentDelivery.Invalid => ArtText("回复格式异常，请手动校对", "Invalid reply. Review manually"),
                    DocumentDelivery.Received => ArtText("待确认", "Review translation"),
                    _ => ArtText("未发送", "Unsent")
                };
            var model = edit.Model == "Local" ? ArtText("本机", "Local") : edit.Model;
            position.Text = $"{index + 1}/{info.Count}  {label}" +
                ArtText($"段 / 行 {part.Paragraph}", $"Paragraph / line {part.Paragraph}") + $"  {state}  {model}";
            source.Text = part.Source;
            draft.Text = edit.Draft;
            context.Text = part.Context == part.Source ? "" : ArtText("所在原文  ", "In context  ") + part.Context;
            previous.IsEnabled = index > 0;
            next.IsEnabled = index + 1 < info.Count;
            Counts();
        }
        bool Save(bool acceptText = false, bool explicitSave = false, bool original = false)
        {
            var text = draft.Text;
            try
            {
                job.FlushReceipt();
                if (!explicitSave && text == job[index].Draft) return true;
                job.Save(index, text, acceptText, original);
                oldIssues.Remove(index);
                return true;
            }
            catch (InvalidDataException)
            {
                Report(ArtText("请填写一行译文，去掉首尾空格。按原顺序保留变量和控制符，不要增减。",
                    "Enter one line without outer spaces. Keep all original placeholders and codes in order, with no additions."));
            }
            catch (Exception)
            {
                Report(ArtText("保存失败，输入仍在。请检查文件占用和可用空间。", "Save failed. Edits kept. Check file access and disk space."));
            }
            return false;
        }
        void Move(int to)
        {
            if (!Save()) return;
            index = to;
            Report("");
            Show();
            position.StartBringIntoView();
        }
        previous.Click += (_,_) => Move(Math.Max(0,index-1));
        next.Click += (_,_) => Move(Math.Min(info.Count-1,index+1));
        pending.Click += (_,_) =>
        {
            var target = Enumerable.Range(1,info.Count).Select(n => (index+n)%info.Count).FirstOrDefault(i => !job[i].Accepted,index);
            Move(target);
        };
        problem.Click += (_,_) => Move(Enumerable.Range(1,info.Count).Select(n => (index+n)%info.Count).FirstOrDefault(NeedsCheck,index));
        save.Click += (_,_) => SaveAction(false);
        accept.Click += (_,_) => SaveAction(true);
        keep.Click += (_,_) => SaveAction(true, true);

        void ReturnToReview()
        {
            approved = null;
            confirm.Visibility = cancel.Visibility = Visibility.Collapsed;
            panel.Visibility = Visibility.Visible;
            Show();
        }
        void Ask(bool one)
        {
            if (!Save()) return;
            Show();
            if (!HanhuaPanel.CanTranslateDocument || DocumentModel() is not { } model || _shared.ApplyingSettings ||
                _shared.TextModelPageActionInFlight || _shared.VideoModelPageActionInFlight || _shared.ChatQueue.Items.Any())
            {
                Report(ArtText("本机模型未就绪或正忙，请稍后再试。","Local model unavailable or busy. Try again later."));
                return;
            }
            selected = one ? index : null;
            var count = one ? (job[index].Eligible ? 1 : 0) : job.Counts.Eligible;
            if (count == 0)
            {
                Report(ArtText("没有可提交的未译片段。","No untouched parts to submit."));
                return;
            }
            Report("");
            approved = model;
            var scope = one ? ArtText($"仅第 {index+1} 处", $"Only part {index+1}") : ArtText($"全部 {count} 处未发且未手改的原文", $"All {count} untouched, unsent parts");
            var lang = model.ModelAlias.Contains("sakura", StringComparison.OrdinalIgnoreCase) ||
                model.ModelAlias.Contains("galtransl", StringComparison.OrdinalIgnoreCase)
                ? ArtText("日文译为简体中文", "Japanese to Simplified Chinese") : ArtText("译为简体中文", "To Simplified Chinese");
            question.Text = $"{scope}\n{model.ModelAlias}  {lang}\n" + ArtText(
                "只使用本机模型，可能切换当前模型。逐处保存，跳过手改、已收到及结果未知的位置。译文需逐处采纳。",
                "Local model only. This may switch the loaded model. Saves each reply and skips edits, received and unknown results. Review before accepting.");
            panel.Visibility = Visibility.Collapsed;
            confirm.Visibility = Visibility.Visible;
            no.Focus(FocusState.Programmatic);
        }
        single.Click += (_,_) => Ask(true);
        all.Click += (_,_) => Ask(false);
        no.Click += (_,_) => { ReturnToReview(); draft.Focus(FocusState.Programmatic); };
        void RequestStop()
        {
            if (stop == null) return;
            stop.Cancel();
            cancel.IsEnabled = false;
            Report(ArtText("正在停止…","Stopping…"));
        }
        cancel.Click += (_,_) => RequestStop();
        yes.Click += async (_,_) =>
        {
            if (approved is not { } model || stop != null || _disposed) return;
            approved = null;
            confirm.Visibility = Visibility.Collapsed;
            cancel.Visibility = Visibility.Visible;
            cancel.IsEnabled = true;
            using var cts = new CancellationTokenSource();
            stop = cts;
            try
            {
                if (DocumentModel() != model || _shared.ChatQueue.Items.Any()) throw new InvalidOperationException();
                Report(ArtText("准备本机模型…","Preparing local model…"));
                await HanhuaPanel.RunDocumentAsync(token =>
                {
                    if (DocumentModel() != model) throw new InvalidOperationException();
                    return job.TranslateAsync(model, selected, i =>
                    {
                        if (_disposed) return;
                        Counts();
                        notice.Text = ArtText($"正在翻译第 {i+1} 处", $"Translating part {i+1}");
                    }, token);
                }, cts);
                Report(cts.IsCancellationRequested ? ArtText("已停止。","Stopped.") :
                    ArtText("本次翻译已结束，请逐处校对。","Translation run finished. Review each part."));
            }
            catch (OperationCanceledException) when (cts.IsCancellationRequested)
            {
                Report(ArtText("已停止，已保存的译稿可继续校对。","Stopped. Saved drafts are available for review."));
            }
            catch (Exception) when (job.UnsavedIndex != null)
            {
                index = job.UnsavedIndex.Value;
                Report(ArtText("回复已到，尚未写入文件。请先复制译文，解除文件占用后点「存草稿」。不会再次提交。",
                    "Reply received but not saved. Copy it first. Release the file lock and select Save draft. No new request will be sent."));
            }
            catch (Exception)
            {
                Report(ArtText("本次未完成。请检查本机模型和文件占用。结果未知的片段需手动校对，继续时不会重发。",
                    "Incomplete. Check the local model and file access. Review unknown results manually. Resume skips them."));
            }
            finally { stop = null; if (!_disposed) ReturnToReview(); }
        };
        export.Click += async (_,_) =>
        {
            if (exporting || !Save()) return;
            Show();
            var name = filename.Text.Trim();
            if (name.Length == 0 || name.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 ||
                !Path.GetExtension(name).Equals(Path.GetExtension(info.Original), StringComparison.OrdinalIgnoreCase))
            {
                Report(ArtText("请使用有效的新文件名并保留扩展名。","Use a valid filename with the original extension."));
                return;
            }
            exporting = true;
            panel.Visibility = Visibility.Collapsed;
            try
            {
                var folder = await PickHanhuaFolderAsync(ArtText("另存到此处", "Save copy here"));
                if (folder == null || _disposed) { Report(ArtText("已取消另存。","Save cancelled.")); return; }
                var path = Path.Combine(folder, name);
                await Task.Run(() => job.Export(path));
                Report(ArtText("已另存  ","Saved copy  ") + path);
            }
            catch (Exception)
            {
                Report(ArtText("另存失败。请选择本机可写目录和未使用的文件名。","Save failed. Use a writable local folder and a new filename."));
            }
            finally { exporting = false; panel.Visibility = Visibility.Visible; }
        };
        dialog.Closing += (_,e) =>
        {
            if (stop != null) { e.Cancel = true; RequestStop(); }
            else if (exporting) e.Cancel = true;
            else if (approved != null) { e.Cancel = true; ReturnToReview(); }
            else if (!Save()) e.Cancel = true;
        };
        Show();
        HanhuaPanel.SaveDocumentDraft = () => stop != null || exporting || Save();
        try { await dialog.ShowAsync(); }
        finally { HanhuaPanel.SaveDocumentDraft = null; }
    }
}
