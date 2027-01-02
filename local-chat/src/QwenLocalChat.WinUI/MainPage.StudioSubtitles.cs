using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.Windows.Storage.Pickers;
using QwenLocalChat.Captions;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private const int SrtPage = 8;
    private CancellationTokenSource? _subtitleCancellation;

    private void AddSubtitleTracks(StudioSheet sheet, CreativeStudio book)
    {
        sheet.Add("StudioImportSrt",ArtText("导入整轨 SRT…","Import SRT track…"),ImportSubtitleAsync);
        foreach (var track in book.SubtitleTracks.OrderByDescending(t=>t.Changed))
        {
            var title = $"SRT    {StudioExcerpt(track.Name,22)}    {StudioExcerpt(track.Language,12)}    {Short(track.Id)}";
            var button = sheet.Button("StudioSrtTrack"+track.Id,title,
                () => ReviewSubtitlesAsync(SubtitleReview.Open(StudioStore,track.Id)));
            button.Content = new TextBlock { Text = title, TextWrapping = TextWrapping.Wrap };
            ToolTipService.SetToolTip(button,track.Name + "    " + track.Changed.ToLocalTime().ToString("g"));
            sheet.Body.Children.Add(button);
        }
    }

    private async Task ImportSubtitleAsync()
    {
        var picker = new FileOpenPicker(XamlRoot.ContentIslandEnvironment.AppWindowId);
        picker.FileTypeFilter.Add(".srt");
        if (await picker.PickSingleFileAsync() is not { } file || _disposed) return;
        var bytes = await File.ReadAllBytesAsync(file.Path);
        var document = SubRipDocument.Parse(bytes);
        var language = ImageField("StudioSrtLanguage",ArtText("译成","Translate into"));
        language.Text = ArtText("简体中文","English");
        var hint = ArtNote("","StudioSrtImportHint");
        var panel = new StackPanel { Spacing = 8, Children =
        {
            ArtNote(Path.GetFileName(file.Path) + "    " + TrackSummary(document.Cues),"StudioSrtSource"),
            ArtNote(document.Cues[0].Timing + "\n" + document.Cues[0].Original,"StudioSrtFirst"),
            language, ArtNote(ArtText("在本机另建译稿，保留完整原件。导入不会起译。",
                "Keep the full source in a new local draft. Import does not start translation.")), hint
        }};
        var dialog = ArtDialog("StudioSrtImport",ArtText("导入字幕","Import subtitles"),panel,ArtText("导入","Import"));
        SubtitleReview? review = null;
        dialog.PrimaryButtonClick += (_,e) =>
        {
            try { review = SubtitleReview.Import(StudioStore,file.Path,bytes,language.Text); }
            catch (Exception error) { e.Cancel = true; hint.Text = TranslationSaveError(error); hint.StartBringIntoView(); }
        };
        if (await dialog.ShowAsync() == ContentDialogResult.Primary && review != null && !_disposed)
            await ReviewSubtitlesAsync(review);
    }

    private static string TrackSummary(IReadOnlyList<SubRipCue> cues)
    {
        int overlap = cues.Count(c=>c.Overlaps);
        return ArtText($"共 {cues.Count} 条，{overlap} 条时间交叠",$"{cues.Count} cues, {overlap} overlapping");
    }

    private static string SrtCounts(SubtitleCounts n) => ArtText(
        $"已收到 {n.Received}，其中已存候选 {n.Saved}。结果未知 {n.Unknown}，未发 {n.Unsent}。已采用 {n.Accepted}，含手改锁定 {n.Locked}。",
        $"Received {n.Received}, saved proposals {n.Saved}. Unknown {n.Unknown}, unsent {n.Unsent}. Accepted {n.Accepted}, including {n.Locked} locked edits.");

    private static string SrtStatus(SubtitleChoice state)
    {
        if (state.Locked) return ArtText("手改已锁定","Edit locked");
        if (state.Accepted != null) return ArtText("已采用","Accepted");
        if (state.Proposal != null) return ArtText("待核对","Review");
        return state.Delivery == SubtitleDelivery.Unknown
            ? ArtText("结果未知，不重发，可手改","Unknown  no resend, edit manually")
            : state.Delivery == SubtitleDelivery.Received
            ? ArtText("回复不完整或行数不符，可手改","Incomplete reply or line mismatch  edit manually")
            : ArtText("未发","Unsent");
    }

    private async Task ReviewSubtitlesAsync(SubtitleReview review)
    {
        int total = review.Cues.Count, page = 1;
        var range = new SubtitleRange(1,total);
        string report = "";
        while (!_disposed)
        {
            var from = ImageField("StudioSrtFrom",ArtText("从第几条","First cue"));
            var through = ImageField("StudioSrtThrough",ArtText("到第几条","Last cue"));
            from.Text = range.From.ToString();
            through.Text = range.Through.ToString();
            var details = ArtNote("","StudioSrtRange");
            var notice = ArtNote(report,"StudioSrtNotice");
            var rows = new StackPanel { Spacing = 12 };
            var preview = ArtCommand("StudioSrtPreview",ArtText("查看选段","Preview range"));
            var translate = ArtCommand("StudioSrtTranslate",ArtText("本机起译…","Translate locally…"));
            var earlier = ArtCommand("StudioSrtPrevious",ArtText("上一页","Previous"));
            var later = ArtCommand("StudioSrtNext",ArtText("下一页","Next"));
            var export = ArtCommand("StudioSrtExport",ArtText("另存整轨 SRT…","Export full SRT…"));
            var panel = new StackPanel { Spacing = 8, Children =
            {
                ArtNote($"{review.Name}    {review.Language}    {Short(review.Id)}\n" + TrackSummary(review.Cues),"StudioSrtName"),
                notice, ArtPair(from,through), ArtPair(preview,translate), details,
                ArtPair(earlier,later), export, rows
            }};
            var dialog = ArtDialog("StudioSrtReview",ArtText("校对字幕","Review subtitles"),panel);
            Func<Task>? next = null;

            void Leave(Func<Task> action) { next = action; dialog.Hide(); }
            void Feedback(string message) { notice.Text = report = message; notice.StartBringIntoView(); }
            bool Current() => int.TryParse(from.Text,out int first) && first == range.From &&
                int.TryParse(through.Text,out int last) && last == range.Through;
            void Refresh()
            {
                var n = review.Count(range);
                int end = Math.Min(page+SrtPage-1,range.Through);
                details.Text = ArtText($"选段 {range.From}–{range.Through}，本页 {page}–{end}。按文件顺序计数。\n",
                    $"Range {range.From}–{range.Through}, showing {page}–{end} in file order.\n") + SrtCounts(n);
                translate.IsEnabled = Current() && n.Ready > 0;
                earlier.IsEnabled = page > range.From;
                later.IsEnabled = end < range.Through;
                rows.Children.Clear();
                for (int i = page; i <= end; i++)
                {
                    int position = i;
                    var cue = review.Cues[i-1];
                    var state = review.Choice(i);
                    var note = $"#{i}    {cue.Timing}    " + SrtStatus(state);
                    if (cue.Overlaps) note += ArtText("    时间交叠","    Overlap");
                    var row = new StackPanel { Spacing = 4 };
                    row.Children.Add(ArtNote(note,"StudioSrtState"+i));
                    row.Children.Add(ArtNote(cue.Original,"StudioSrtOriginal"+i));
                    if (state.Accepted != null || state.Proposal != null)
                        row.Children.Add(ArtNote(state.Accepted ?? state.Proposal!,"StudioSrtText"+i));
                    var edit = ArtCommand("StudioSrtEdit"+i,ArtText("手改…","Edit…"),
                        () => Leave(() => EditSubtitleCueAsync(review,position)));
                    if (state.Proposal != null && state.Accepted == null)
                    {
                        var adopt = ArtCommand("StudioSrtAdopt"+i,ArtText("采用","Accept"),() =>
                        {
                            try
                            {
                                review.Adopt(position);
                                report = notice.Text = "";
                                Refresh();
                                if (rows.Children[position-page] is FrameworkElement changed) changed.StartBringIntoView();
                            }
                            catch (Exception error) { Feedback(TranslationSaveError(error)); }
                        });
                        row.Children.Add(ArtPair(adopt,edit));
                    }
                    else row.Children.Add(edit);
                    rows.Children.Add(row);
                }
            }
            preview.Click += (_,_) =>
            {
                if (!int.TryParse(from.Text,out int first) || !int.TryParse(through.Text,out int last) ||
                    first < 1 || last < first || last > total)
                {
                    Feedback(ArtText($"请按文件顺序填写 1 到 {total} 之间的起止条数。",$"Enter a range from 1 to {total} in file order."));
                    return;
                }
                page = first;
                range = new(first,last);
                report = notice.Text = "";
                Refresh();
            };
            void OnRangeChanged(object sender,TextChangedEventArgs args)
            {
                var current = Current();
                translate.IsEnabled = current && review.Count(range).Ready > 0;
                notice.Text = current ? report : ArtText("请点「查看选段」更新下方范围。","Preview to update the range below.");
            }
            from.TextChanged += OnRangeChanged;
            through.TextChanged += OnRangeChanged;
            earlier.Click += (_,_) => { page -= SrtPage; Refresh(); };
            later.Click += (_,_) => { page += SrtPage; Refresh(); };
            translate.Click += (_,_) =>
            {
                if (Current()) Leave(async () => { report = await TranslateSubtitleRangeAsync(review,range); });
            };
            export.Click += (_,_) => Leave(async () => { report = await ExportSubtitlesAsync(review); });
            Refresh();
            await dialog.ShowAsync();
            if (next == null || _disposed) return;
            await next();
        }
    }

    private async Task EditSubtitleCueAsync(SubtitleReview review,int position)
    {
        var cue = review.Cues[position-1];
        var state = review.Choice(position);
        var edit = TranslationField("StudioSrtWording",review.Language,state.Accepted ?? state.Proposal ?? cue.Original);
        edit.FontSize = _reading.InputFontSize;
        var hint = ArtNote("","StudioSrtEditHint");
        var body = new StackPanel { Spacing = 8, Children =
        {
            ArtNote(cue.Timing + "\n" + cue.Original), edit,
            ArtNote(ArtText("请保留行数。保存会采用并锁定这一条，后续起译会跳过它。",
                "Keep the line count. Saving accepts and locks this cue. Translation skips locked cues.")),hint
        }};
        var dialog = ArtDialog("StudioSrtEdit",ArtText($"手改第 {position} 条",$"Edit cue {position}"),body,ArtText("保存并锁定","Save and lock"));
        if (state.Accepted != null) dialog.SecondaryButtonText = ArtText("恢复原文…","Revert…");
        dialog.PrimaryButtonClick += (_,e) =>
        {
            try { review.EditAndLock(position,edit.Text); }
            catch (Exception error) { e.Cancel = true; hint.Text = TranslationSaveError(error); hint.StartBringIntoView(); }
        };
        if (await dialog.ShowAsync() != ContentDialogResult.Secondary || _disposed) return;
        var restore = new StackPanel { Children =
        {
            ArtNote(ArtText("取消采用并移除本条的手改锁。将恢复以下原文。","Clear this choice and its lock. Restore the original below.")),
            ArtNote(cue.Original)
        }};
        if (await ArtDialog("StudioSrtRestore",ArtText($"恢复第 {position} 条",$"Revert cue {position}"),restore,
            ArtText("恢复原文","Revert")).ShowAsync() == ContentDialogResult.Primary) review.RestoreOriginal(position);
    }
}
