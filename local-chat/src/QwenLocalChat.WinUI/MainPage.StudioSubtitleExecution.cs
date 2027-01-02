using System.Globalization;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.Windows.Storage.Pickers;
using QwenLocalChat.Captions;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private async Task<string> TranslateSubtitleRangeAsync(SubtitleReview review, SubtitleRange range)
    {
        var model = _shared.ModelConfig;
        var manager = _shared.ModelManager;
        var client = _shared.ChatClient;
        var alias = _shared.ActiveModelSettings.ModelAlias;
        var label = ArtText("每条可参考选段内前后各一条原文，含已锁定句的原文",
            "Include one adjacent original on each side within the range, including locked originals");
        var content = ArtNote(label);
        content.IsTextSelectionEnabled = false;
        var adjacent = ChatCheck("StudioSrtContext",content,false,true);
        adjacent.MinWidth = 0;
        adjacent.HorizontalContentAlignment = HorizontalAlignment.Stretch;
        AutomationProperties.SetName(adjacent,label);
        var terms = TranslationField("StudioSrtTerms",ArtText("本次称谓和术语（可选）","Names and terms for this run (optional)"));
        terms.FontSize = _reading.InputFontSize;
        var n = review.Count(range);
        var status = ArtNote(SrtCounts(n),"StudioSrtProgress");
        var body = new StackPanel { Spacing = 8, Children =
        {
            ArtNote($"{review.Name}    {Short(review.Id)}    {review.Language}\n" +
                ArtText($"本机模型 {alias}，第 {range.From}–{range.Through} 条，最多起译 {n.Ready} 条。",
                    $"Local model {alias}, cues {range.From}–{range.Through}, up to {n.Ready} cues."),"StudioSrtScope"),
            ArtNote(ArtText("逐条提交未发且未锁定的原文和本次填写的称谓。仅保存候选，不读取聊天、记忆或云端连接。",
                "Send unsent, unlocked originals one at a time with the terms below. Save suggestions only. Chat, memory and cloud connections are not used.")),
            adjacent,terms,status
        }};
        var dialog = ArtDialog("StudioSrtRun",ArtText("本机起译","Local translation"),body,ArtText("开始起译","Start"));
        string report = "";
        bool busy = false;
        dialog.Closing += (_,e) =>
        {
            if (!busy || _disposed) return;
            e.Cancel = true;
            _subtitleCancellation?.Cancel();
            status.Text = ArtText("正在停止，保留已存结果…","Stopping and keeping saved results…");
        };
        dialog.PrimaryButtonClick += async (_,e) =>
        {
            e.Cancel = true;
            if (busy || _subtitleCancellation != null || _disposed) return;
            if (client == null || manager == null || model == null || _shared.Paths == null ||
                model.Validate(true,_shared.Paths.ProjectRoot).Count > 0 || alias != model.ModelAlias)
            {
                status.Text = ArtText("请先在设置里准备本机文本模型。","Set up the local text model in Settings first.");
                status.StartBringIntoView();
                return;
            }
            if (_shared.ApplyingSettings || _shared.TextModelPageActionInFlight || _adviceCancellation != null ||
                _shared.Generations.Count != 0 || _shared.ChatQueue.Items.Any() || VideoPanel?.IsGenerating == true ||
                HanhuaPanel?.IsBusy == true || _imageRun is { IsCompleted:false })
            {
                status.Text = ArtText("其他任务仍在运行，结束后可重试。","Wait for the other task to finish before retrying.");
                status.StartBringIntoView();
                return;
            }
            var scope = range with { Neighbours = adjacent.IsChecked == true, Terms = terms.Text.Trim() };
            using var stop = new CancellationTokenSource();
            var token = stop.Token;
            _subtitleCancellation = stop;
            busy = true;
            dialog.IsPrimaryButtonEnabled = adjacent.IsEnabled = terms.IsEnabled = false;
            dialog.CloseButtonText = ArtText("停止","Stop");
            status.Text = ArtText("正在准备本机文本模型…","Preparing the local text model…");
            status.StartBringIntoView();
            try
            {
                // Complete the click event before changing dialog visibility, including synchronous failures.
                await Task.Yield();
                token.ThrowIfCancellationRequested();
                await PrepareForLocalModelAsync(Resident.Chat, token);
                await manager.EnsureAvailableAsync(token);
                token.ThrowIfCancellationRequested();
                if (!ReferenceEquals(client,_shared.ChatClient) || !ReferenceEquals(manager,_shared.ModelManager) ||
                    model != _shared.ModelConfig || alias != _shared.ActiveModelSettings.ModelAlias)
                    throw new InvalidOperationException();
                UpdateTextModelStatus(manager.OwnsModel ? ModelLifecycleState.Ready : ModelLifecycleState.Reused);
                int context = manager.EffectiveContextSize > 0 ? manager.EffectiveContextSize : _shared.ActiveModelSettings.ContextSize;
                int output = Math.Min(Math.Clamp(_shared.Settings.MaxOutputTokens,128,2048),context/2);
                var options = ChatGenerationOptions.FromSettings(_shared.Settings,alias,output,enableThinking:false) with
                {
                    Stream = false, CachePrompt = false, ClientRepetitionGuard = false, SlotId = 0
                };
                _shared.LastModelSessionId = null;
                await review.TranslateAsync(scope,client,options,context,i =>
                {
                    if (!_disposed && !token.IsCancellationRequested)
                        status.Text = ArtText($"第 {i} 条  ",$"Cue {i}  ") + SrtCounts(review.Count(scope));
                },token);
                report = ArtText("本段起译结束，请逐条核对后采用。","Review completed suggestions and accept each cue individually.");
            }
            catch (OperationCanceledException) when (stop.IsCancellationRequested)
            {
                report = ArtText("已停止。已存结果保留，结果未知的条目不会重发。","Stopped. Saved work is kept. Unknown submissions will not be resent.");
            }
            catch (InvalidDataException) { report = ArtText("本机模型无法处理此段，请检查上下文大小和选段。","Check the local model context size and the selected range."); }
            catch (Exception)
            {
                // Local server errors may echo request content. Do not surface a raw response or write a chat log.
                report = ArtText("起译中断。请检查本机模型和作品保存位置。已存结果保留，未知条目不重发。",
                    "Translation interrupted. Check the local model and workspace storage. Saved results remain. Unknown items will not be resent.");
            }
            finally
            {
                _subtitleCancellation = null;
                busy = false;
                if (!_disposed) dialog.Hide();
            }
        };
        await dialog.ShowAsync();
        return report;
    }

    private async Task<string> ExportSubtitlesAsync(SubtitleReview review)
    {
        static string Positions(IEnumerable<int> values)
        {
            var list = values.Take(9).ToArray();
            return string.Join(", ",list.Take(8)) + (list.Length > 8 ? " …" : "");
        }
        var total = review.Cues.Count;
        var counts = review.Count(new(1,total));
        var duration = ImageField("StudioSrtDuration",ArtText("核对片长（秒，可留空）","Check duration in seconds (optional)"));
        var hint = ArtNote("","StudioSrtBounds");
        var body = new StackPanel { Spacing = 8, Children =
        {
            ArtNote($"{review.Name}    {Short(review.Id)}\n" +
                ArtText($"整轨共 {total} 条，写入已采用的 {counts.Accepted} 条，其余 {total-counts.Accepted} 条保留原文。",
                    $"Full track of {total} cues. Write {counts.Accepted} accepted cues and keep the other {total-counts.Accepted} originals."),"StudioSrtExportScope"),
            ArtNote(ArtText("只另存外挂字幕，原片和原声不变。无法去掉画面里的旧字，请用无字版核对遮挡。已有文件不会被覆盖。",
                "Save a separate SRT only. The picture and sound stay intact. Burned-in text remains. Check for obstructions on a clean copy. Existing files are never replaced."))
        }};
        var overlap = Positions(review.Cues.Where(c=>c.Overlaps).Select(c=>c.Position));
        var crowded = Positions(review.CheckLayout());
        if (overlap.Length != 0) body.Children.Add(ArtNote(ArtText("时间交叠，保留原时码。请检查第 ","Overlapping times kept. Check cues ") + overlap));
        if (crowded.Length != 0) body.Children.Add(ArtNote(ArtText("行多或字长，可能遮挡画面。请检查第 ","Long or multiline text may obscure the picture. Check cues ") + crowded));
        body.Children.Add(duration);
        body.Children.Add(hint);
        var dialog = ArtDialog("StudioSrtSave",ArtText("另存整轨字幕","Export full track"),body,ArtText("选择位置","Choose file"));
        void CheckTime()
        {
            dialog.IsPrimaryButtonEnabled = false;
            if (string.IsNullOrWhiteSpace(duration.Text))
                hint.Text = ArtText("未提供片长，尚未核对越界。","Duration unknown. End times have not been checked.");
            else if (!decimal.TryParse(duration.Text.Trim().Replace(',','.'),NumberStyles.AllowDecimalPoint,
                CultureInfo.InvariantCulture,out decimal value) || value < .001m || value > long.MaxValue/1000m)
            {
                hint.Text = ArtText("请输入至少 0.001 秒的有效片长。","Enter a valid duration of at least 0.001 seconds.");
                return;
            }
            else if (review.Beyond((long)(value*1000)) is { Length: >0 } beyond)
            {
                hint.Text = ArtText("超出片长，未裁切。请核对片长或修正原件后再导入。条目 ",
                    "Past the end. No trimming. Check duration or correct and reimport cues ") + Positions(beyond);
                return;
            }
            else hint.Text = ArtText("所有时码均在所填片长内。","All cues fit the supplied duration.");
            dialog.IsPrimaryButtonEnabled = true;
        }
        duration.TextChanged += (_,_) => CheckTime();
        CheckTime();
        if (await dialog.ShowAsync() != ContentDialogResult.Primary || _disposed) return "";
        var picker = new FileSavePicker(XamlRoot.ContentIslandEnvironment.AppWindowId)
        {
            SuggestedFileName = Path.GetFileNameWithoutExtension(review.Name) + ArtText("-译稿","-translated"),
            DefaultFileExtension = ".srt"
        };
        picker.FileTypeChoices.Add("SRT",[".srt"]);
        var opened = DateTime.UtcNow;
        if (await picker.PickSaveFileAsync() is not { } file || _disposed) return "";
        var path = Path.GetFullPath(file.Path);
        try
        {
            var renderer = new VideoCaptionRenderer(new("",Path.GetDirectoryName(path)!));
            var saved = await renderer.WriteTrackSrtAsync(review,path,pickerOpenedUtc:opened);
            if (!(await File.ReadAllBytesAsync(saved)).SequenceEqual(review.Export()))
                return ArtText("导出后核对不一致，请检查文件。","Export verification failed. Check the file. ") + path;
            return ArtText("整轨字幕已另存并核对。","Full SRT saved and verified. ") + saved;
        }
        catch (Exception) { return ArtText("未能核实导出，请检查位置、文件名和写入权限。","Cannot verify export. Check the folder, name and write access."); }
    }
}
