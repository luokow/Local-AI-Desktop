using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using System.Text.Json;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static bool IsGameLine(CreativePiece piece) =>
        piece.Area == StudioArea.Translation && piece.Item.StartsWith("game/", StringComparison.Ordinal);

    private static string AddressOf(CreativeDialogueCandidate row) =>
        row.Token.File + " · " + row.Owner + " · #" + row.CommandIndex;

    private async Task ChooseGameLineAsync(HanhuaJob job, string session)
    {
        var index = await Task.Run(() => CreativeDialogueIndex.Open(job));
        if (index.Candidates.Count == 0)
            throw new InvalidDataException(ArtText("这个任务没有可定位的地图对白。","No indexed map dialogue in this job."));
        var query = ImageField("StudioLineSearch", ArtText("查原句、说话人或地图","Find original text, speaker or map"));
        var rows = ImageChoice(ArtText("选择位置","Choose occurrence"),"StudioLine",[], "");
        var info = ArtNote("","StudioLineDetail");
        var speaker = ChatCheck("StudioSpeaker","",false,true);
        var before = ChatCheck("StudioBeforeLine","",false,true);
        var after = ChatCheck("StudioAfterLine","",false,true);
        var scene = ChatCheck("StudioScene",ArtText("下一步选一张画面作参考","Choose a scene picture next"),false,true);
        var count = ArtNote("","StudioLineCount");
        var body = new StackPanel { Spacing = 8, Children = { query,rows,count,info,
            ArtNote(ArtText("只带原句和勾选的上下文","Only the line and selected context will be sent")), speaker,before,after,scene } };
        var ask = ArtDialog("GameLine",ArtText("选一句对白","Choose a game line"),body,ArtText("讨论译法","Discuss"));
        ask.SecondaryButtonText = ArtText("更多去向","More options");
        CreativeDialogueCandidate? Selected() => (rows.SelectedItem as ComboBoxItem)?.Tag as CreativeDialogueCandidate;
        static void ContextOption(CheckBox box, string label, string text)
        {
            box.IsChecked = false;
            box.Visibility = string.IsNullOrWhiteSpace(text) ? Visibility.Collapsed : Visibility.Visible;
            box.Content = ArtNote(label + "  " + text);
        }
        void Detail()
        {
            var row = Selected();
            var usable = row != null;
            try
            {
                info.Text = row == null ? "" : AddressOf(row) + "\n" + row.Token.Source + "\n" +
                    ArtText("现译  ","Current  ") + index.ReadState(row).CurrentTranslation;
            }
            catch (Exception ex) { info.Text = ex.Message; usable = false; }
            ContextOption(speaker,ArtText("说话人","Speaker"),row?.Speaker ?? "");
            ContextOption(before,ArtText("前句","Before"),string.Join("\n",row?.Before ?? []));
            ContextOption(after,ArtText("后句","After"),string.Join("\n",row?.After ?? []));
            scene.IsChecked = false;
            ask.IsPrimaryButtonEnabled = usable && Available(StudioArea.Chat);
            ask.IsSecondaryButtonEnabled = usable;
        }
        var offset = 0;
        void ListLines()
        {
            rows.Items.Clear();
            var search = query.Text.Trim();
            var found = index.Candidates.Where(r => search.Length == 0 ||
                r.Token.Source.Contains(search,StringComparison.OrdinalIgnoreCase) ||
                r.Speaker.Contains(search,StringComparison.OrdinalIgnoreCase) ||
                AddressOf(r).Contains(search,StringComparison.OrdinalIgnoreCase)).ToArray();
            if (offset >= found.Length) offset = 0;
            foreach (var row in found.Skip(offset).Take(80))
                rows.Items.Add(new ComboBoxItem { Tag = row, Content = StudioExcerpt(row.Token.Source,22) + " · " + AddressOf(row) });
            count.Text = found.Length == 0 ? ArtText("没有匹配的原句。","No matching lines.") :
                $"{offset+1}–{offset+rows.Items.Count} / {found.Length}";
            if (rows.Items.Count > 0) rows.SelectedIndex = 0;
            else Detail();
        }
        query.TextChanged += (_,_) => { offset = 0; ListLines(); };
        rows.SelectionChanged += (_,_) => Detail();
        if (index.Candidates.Count > 80)
            body.Children.Insert(3, ArtPair(ArtCommand("StudioPrevLines",ArtText("上一页","Previous"),() =>
                { offset = Math.Max(0,offset-80); ListLines(); }),
                ArtCommand("StudioNextLines",ArtText("下一页","Next"),() => { offset += 80; ListLines(); })));
        ListLines();
        var choice = await ask.ShowAsync();
        if (choice == ContentDialogResult.None || Selected() is not { } selected) return;
        var context = new List<string>();
        if (speaker.IsChecked == true) context.Add(ArtText("说话人  ","Speaker  ") + selected.Speaker);
        if (before.IsChecked == true) context.Add(ArtText("前句  ","Before  ") + string.Join("\n",selected.Before));
        if (after.IsChecked == true) context.Add(ArtText("后句  ","After  ") + string.Join("\n",selected.After));
        string? hash = null;
        if (scene.IsChecked == true)
        {
            if (await ChooseArtAsync() is not { } file) return;
            hash = StudioPictures.KeepAsset(await ReadPicturePngAsync(file));
        }
        var token = JsonSerializer.Serialize(selected.Token);
        var piece = new CreativePiece(StudioArea.Translation,session,"game/"+job.Id+"/"+AddressOf(selected),
            CreativePiece.Digest(token),AddressOf(selected),selected.Token.Source,hash,Locator:token,
            Context:string.Join("\n",context));
        if (choice == ContentDialogResult.Primary) await ComposeTripAsync(piece, StudioArea.Chat);
        else await OpenStudioAsync(piece);
    }

    private Task<(CreativeDialogueIndex Index,CreativeDialogueCandidate Row)> ResolveLineAsync(CreativePiece piece,
        CreativeDialogueSnapshot? expected = null)
    {
        EnsureHanhuaPanel();
        if (!IsGameLine(piece) || piece.Locator == null || CreativePiece.Digest(piece.Locator) != piece.Version ||
            JsonSerializer.Deserialize<CreativeDialogueToken>(piece.Locator) is not { } token ||
            HanhuaPanel.StudioJob(piece.Session) is not { } job || job.Id != token.JobId || token.Source != piece.Text)
            throw MissingSource();
        return Task.Run(() =>
        {
            var index = CreativeDialogueIndex.Open(job);
            var match = expected == null ? token : token with { Snapshot = expected };
            var row = index.Candidates.SingleOrDefault(r => r.Token == match) ?? throw MissingSource();
            if (piece.Item != "game/"+job.Id+"/"+AddressOf(row) || index.ReadState(row).Snapshot != match.Snapshot)
                throw MissingSource();
            return (index,row);
        });
    }

    private async Task<bool> IsCurrentLineAsync(CreativePiece source)
    {
        try { await ResolveLineAsync(source); return true; }
        catch (Exception) { return false; }
    }

    private async Task<CreativeDialoguePreview> CheckDialogueAsync(CreativePiece source,string proposal)
    {
        var line = await ResolveLineAsync(source);
        return await Task.Run(() => line.Index.Preview(line.Row,proposal));
    }

    private async Task<bool> ShowLinePreviewAsync(StudioSheet sheet,CreativePiece origin,CreativePiece output)
    {
        try
        {
            var preview = await CheckDialogueAsync(origin,output.Text);
            sheet.Note(ArtText("现译  ","Current  ") + preview.Before.CurrentTranslation,"StudioExistingLine");
            sheet.Note(ArtText("控制符顺序一致  ","Controls match  ") + string.Join(" ",preview.ExpectedControls),"StudioControls");
            if (preview.Before.HasLocationOverride || preview.Before.CurrentTranslation != preview.Before.Baseline)
            {
                sheet.Note(ArtText("此处已有手改或未知差异，只能保留候选。请先到正文复核中确认。","A manual edit or unknown difference is protected here. Check the text review first."));
                return false;
            }
            return true;
        }
        catch (Exception ex) { sheet.Note(ex.Message,"StudioLineConflict"); return false; }
    }

    private async Task CommitLineAsync(string id)
    {
        var book = StudioStore.Load();
        var result = book.Returns.Single(r => r.Id == id);
        var trip = book.Trips.Single(t => t.Id == result.TripId);
        if (book.Chosen(trip)?.Id != id || trip.Destination != StudioArea.Chat) throw MissingSource();
        book.AppliedLines.TryGetValue(id,out var undo);
        var (index,row) = await ResolveLineAsync(trip.Source,undo?.AfterApply);
        var preview = index.Preview(row,result.Output.Text);
        var body = new StackPanel { Spacing = 10, Children = {
            ArtNote(row.Token.Copy + "\n" + AddressOf(row)), ArtNote(row.Token.Source),
            ArtNote(preview.Before.CurrentTranslation + "\n↓\n" + (undo == null ? preview.Proposed : undo.Previous ?? preview.Before.Baseline),"StudioLineChange"),
            ArtNote(ArtText("只改中文副本这一处。原作和其他同文位置保留。请在游戏中复核显示。",
                "Change only this occurrence in the translated copy. Check its appearance in the game.")) } };
        if (await ArtDialog("StudioCommitLine",ArtText("核对具体位置","Check location"),body,
            undo == null ? ArtText("写入这一处","Apply here") : ArtText("撤销改译","Restore")).ShowAsync() != ContentDialogResult.Primary) return;
        // Resolve again from the installed job store. No tool, path or ordinal is taken from the workspace file.
        (index,row) = await ResolveLineAsync(trip.Source,undo?.AfterApply);
        if (undo != null)
        {
            var sent = JsonSerializer.Deserialize<CreativeDialogueToken>(trip.Source.Locator!)!;
            undo = undo with { Token = row.Token with { Snapshot = sent.Snapshot } };
        }
        var settings = _shared.Settings!;
        var tool = new CreativeDialogueToolSettings(settings.HanhuaPythonExe, settings.HanhuaPackRoot,
            settings.HanhuaUseBundledEditors ? HanhuaReviewTools.Root(settings) : null);
        var store = StudioStore;
        await Task.Run(() => index.CommitAsync(preview,undo,tool,saved =>
        {
            if (saved == null) book.AppliedLines.Remove(id);
            else book.AppliedLines[id] = saved;
            store.Save(book);
        },CancellationToken.None));
        ShowBriefNotice(undo == null ? ArtText("已写入这一处并读回核对","Applied and checked") :
            ArtText("已撤销这一处改译并读回核对","Restored and checked"));
        await ReviewAsync(id);
    }
}
