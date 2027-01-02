using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.Windows.Storage.Pickers;
using QwenLocalChat.Core;
using QwenLocalChat.Captions;
using System.Text.Json;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static CreativePiece DraftPiece(TranslationDraft t)
    {
        var text = string.IsNullOrWhiteSpace(t.Text) ? t.Original.Text : t.Text;
        return new(StudioArea.Translation,t.Id,"translation",
            CreativePiece.Digest(JsonSerializer.Serialize(new { t.Original,t.Language,t.Text })),
            t.Language + ArtText("译稿"," translation"),text,t.Original.Picture,
            Cue:t.Original.Cue is { } timing ? timing with { Text = text } : null,
            Context:ArtText("目标语言  ","Target language  ") + t.Language,VersionLabel:t.Changed.ToLocalTime().ToString("MM-dd HH:mm"));
    }

    private static TextBox TranslationField(string id,string title,string text = "")
    {
        var box = ImageField(id,title);
        box.AcceptsReturn = true;
        box.TextWrapping = TextWrapping.Wrap;
        box.MinHeight = 88;
        box.MaxHeight = 180;
        box.Text = text;
        return box;
    }

    private static string CaptionTimeHint => ArtText("请核对起止时间，按毫秒取整后结束时间要晚于开始时间。",
        "Check the times. After rounding to milliseconds, the end must be later than the start.");

    private async Task NewTranslationAsync()
    {
        var line = TranslationField("StudioOriginal",ArtText("原文","Original"));
        var language = ImageField("StudioLanguage",ArtText("译成","Translate into"));
        language.Text = ArtText("简体中文","English");
        var timed = ChatCheck("StudioTimed",ArtText("用作字幕","Use as subtitle"),false);
        var start = ImageField("StudioStart",ArtText("开始（秒）","From (s)"));
        var end = ImageField("StudioEnd",ArtText("结束（秒）","To (s)"));
        var timing = ArtPair(start,end);
        timing.Visibility = Visibility.Collapsed;
        timed.Checked += (_,_) => timing.Visibility = Visibility.Visible;
        timed.Unchecked += (_,_) => timing.Visibility = Visibility.Collapsed;
        var hint = ArtNote("","StudioSaveWarning");
        var sheet = new StackPanel { Spacing = 8, Children = { line,language,timed,timing,hint } };
        var dialog = ArtDialog("TranslationNew",ArtText("新建译稿","New translation"),sheet,ArtText("开始翻译","Start draft"));
        var id = Guid.NewGuid().ToString("N");
        CreativeTiming? cue = null;
        dialog.PrimaryButtonClick += (_,e) =>
        {
            cue = null;
            if (string.IsNullOrWhiteSpace(line.Text) || string.IsNullOrWhiteSpace(language.Text))
            {
                hint.Text = ArtText("请填写原文和目标语言。","Enter text and a target language.");
                e.Cancel = true;
            }
            else if (timed.IsChecked == true)
            {
                if (double.TryParse(start.Text,out var from) && double.TryParse(end.Text,out var to) &&
                    VideoCaptionRenderer.CanRepresentSrtInterval(from, to)) cue = new(from,to,line.Text);
                else { hint.Text = CaptionTimeHint; e.Cancel = true; }
            }
            if (e.Cancel) return;
            try
            {
                var book = StudioStore.Load();
                var original = new CreativePiece(StudioArea.Translation,id,"source",CreativePiece.Digest(line.Text),
                    ArtText("原文","Source"),line.Text,Cue:cue);
                book.Translations.Insert(0,new(id,original,language.Text.Trim(),"",DateTimeOffset.UtcNow));
                StudioStore.Save(book);
            }
            catch (Exception error)
            {
                e.Cancel = true;
                hint.Text = TranslationSaveError(error);
            }
        };
        if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
        await EditTranslationAsync(id);
    }

    private static string TranslationSaveError(Exception error) => ArtText(
        "译稿未保存。输入已保留，可重试或先复制。","Not saved. Your edits are still here. Retry or copy them first. ") + error.Message;

    private async Task TranslationsAsync()
    {
        var book = StudioStore.Load();
        var sheet = new StudioSheet(this,"Translations",ArtText("译稿与字幕","Translations and subtitles"), allowBackdrop: true);
        sheet.Add("StudioNewTranslation",ArtText("新建译稿","New translation"),NewTranslationAsync);
        AddSubtitleTracks(sheet,book);
        foreach (var export in book.CaptionExports)
            sheet.Add("StudioExport"+export.Id,ExportLabel(export),()=>CaptionExportAsync(export.Id));
        foreach (var draft in book.Translations.OrderByDescending(t => t.Changed))
            sheet.Add("StudioDraft"+draft.Id,draft.Language+" · "+StudioExcerpt(draft.Original.Text,18) + " · " + draft.Changed.ToLocalTime().ToString("MM-dd HH:mm"),() => EditTranslationAsync(draft.Id));
        await sheet.ShowAsync();
    }

    private async Task EditTranslationAsync(string id, CreativeReturn? fill = null)
    {
        var book = StudioStore.Load();
        var draft = book.Translations.Single(d => d.Id == id);
        var point = DraftPiece(draft);
        var replies = book.Trips.Where(t => t.Source.Matches(point) && t.Destination == StudioArea.Chat).ToArray();
        var review = fill == null ? null : replies.FirstOrDefault(t => t.Id == fill.TripId);
        if (fill != null && (review == null || !book.Returns.Any(r => r.Id == fill.Id &&
            r.TripId == review.Id && r.Output.Area == StudioArea.Chat && r.Output.Session == review.TargetSession &&
            r.Output.Text == fill.Output.Text && r.Output.Matches(fill.Output)))) throw MissingSource();
        var incoming = book.Trips.FirstOrDefault(t => t.Destination == StudioArea.Translation && t.TargetSession == id);
        var editor = TranslationField("StudioTranslation",draft.Language,draft.Text);
        var panel = new StackPanel { Spacing = 8 };
        ContentDialog? dialog = null;
        await ShowPieceAsync(panel,draft.Original,"StudioOriginal");
        if (incoming != null)
        {
            if (incoming.Picks.Length > 0)
                panel.Children.Add(ArtNote(CarriedText(draft.Original with { Text = "", Context = "" },incoming.Picks,"")));
            if (incoming.Instruction.Length != 0) panel.Children.Add(ArtNote(incoming.Instruction));
        }
        panel.Children.Add(editor);
        var warning = ArtNote("","StudioSaveWarning");
        var adoptOnSave = false;
        var ask = new StackPanel { Spacing = 6, Visibility = Visibility.Collapsed };
        Button? retryFill = null;
        void KeepDraft()
        {
            ask.Visibility = Visibility.Collapsed;
            if (retryFill != null) retryFill.Visibility = Visibility.Visible;
        }
        var revert = ArtCommand("StudioRevertTranslation",ArtText("还原为打开时的译稿","Restore text from when opened"),() =>
        {
            adoptOnSave = false;
            KeepDraft();
            editor.Text = draft.Text;
            warning.Visibility = Visibility.Collapsed;
        });
        warning.Visibility = revert.Visibility = Visibility.Collapsed;
        panel.Children.Add(warning);
        panel.Children.Add(revert);
        IEnumerable<CreativeReturn> suggestions = fill == null
            ? replies.Select(book.Chosen).OfType<CreativeReturn>().DistinctBy(r => r.Id) : [fill];
        void Apply(CreativeReturn proposal)
        {
            ask.Visibility = Visibility.Collapsed;
            editor.Text = proposal.Output.Text;
            adoptOnSave = review != null && book.Chosen(review)?.Id != proposal.Id;
            revert.Visibility = Visibility.Visible;
            editor.StartBringIntoView();
        }
        void Offer(CreativeReturn proposal)
        {
            if (retryFill != null) retryFill.Visibility = Visibility.Collapsed;
            var before = editor.Text;
            if (before.Length == 0 || before == proposal.Output.Text)
            {
                Apply(proposal);
                return;
            }
            ask.Children.Clear();
            ask.Children.Add(ArtNote(ArtText("用下方回稿替换现有译文？","Replace this draft with the suggestion below?")));
            ask.Children.Add(ArtNote(proposal.Output.Text));
            ask.Children.Add(ArtPair(
                ArtCommand("StudioKeepTranslation",ArtText("保留现稿","Keep draft"),KeepDraft),
                ArtCommand("StudioReplaceTranslation",ArtText("替换译文","Replace text"),() =>
                {
                    if (editor.Text == before) Apply(proposal);
                    else Offer(proposal);
                })));
            ask.Visibility = Visibility.Visible;
            ask.StartBringIntoView();
        }
        panel.Children.Add(ask);
        foreach (var proposal in suggestions)
        {
            if (fill == null) panel.Children.Add(ArtNote(proposal.Output.Text));
            var use = ArtCommand("StudioFill"+proposal.Id,ArtText("用这版填入译稿","Use this wording"),() => Offer(proposal));
            panel.Children.Add(use);
            if (fill == null) continue;
            retryFill = use;
            Offer(proposal);
        }
        var sendToChat = false;
        panel.Children.Add(ArtCommand("StudioTranslateInChat",ArtText("交给对话起译","Start this translation in Chat"),() =>
        {
            sendToChat = true;
            dialog?.Hide();
        }));
        dialog = ArtDialog("Translation",ArtText("对照翻译","Translate in context"),panel,
            incoming == null ? ArtText("保存并继续","Save and continue") : ArtText("带回原位对照","Return for review"));
        dialog.CloseButtonText = ArtText("保存草稿","Save draft");
        if (incoming != null) dialog.SecondaryButtonText = ArtText("更多去向","More options");
        dialog.IsPrimaryButtonEnabled = incoming == null || !string.IsNullOrWhiteSpace(editor.Text);
        editor.TextChanged += (_,_) => dialog.IsPrimaryButtonEnabled = incoming == null || !string.IsNullOrWhiteSpace(editor.Text);
        panel.Children.Add(ArtNote(ArtText("可自己翻译，或带去对话讨论。关闭会保留未完成的译稿。",
            "Write a translation or discuss it in Chat. Closing saves this draft.")));
        // All exits, including Save draft and the in-panel Chat button, need
        // the same save. Do not let a failed exit destroy the live editor.
        dialog.Closing += (_,e) =>
        {
            if (_disposed) return;
            var associate = adoptOnSave && !string.IsNullOrWhiteSpace(editor.Text) &&
                (editor.Text != draft.Text || editor.Text == fill!.Output.Text);
            if (editor.Text == draft.Text && !associate) return;
            var updated = draft with { Text = editor.Text, Changed = DateTimeOffset.UtcNow };
            var index = book.Translations.IndexOf(draft);
            var linked = false;
            try
            {
                // Persist the selection and the editable translation in the same store write.
                if (associate)
                {
                    book.Adopt(fill!.Id,point);
                    linked = true;
                }
                book.Translations[index] = updated;
                StudioStore.Save(book);
                draft = updated;
            }
            catch (Exception error)
            {
                book.Translations[index] = draft;
                if (linked) book.Undo(fill!.Id,point);
                sendToChat = false;
                e.Cancel = true;
                warning.Text = TranslationSaveError(error);
                warning.Visibility = revert.Visibility = Visibility.Visible;
                warning.StartBringIntoView();
            }
        };
        var action = await dialog.ShowAsync();
        if (sendToChat)
        {
            // Delivery creates a new, explicit Chat draft.  It carries the selected line,
            // language, terminology/call-name picks and hand-entered context, but never
            // runs a model or writes the Chat result back automatically.
            var instruction=ArtText($"请将原文翻译成{draft.Language}。保留控制符，只输出本句译文。",
                $"Translate the original into {draft.Language}. Keep control codes and return just the translated line.");
            if (!string.IsNullOrWhiteSpace(draft.Text))
                instruction+="\n"+ArtText("原文  ","Original  ")+draft.Original.Text;
            if (!string.IsNullOrWhiteSpace(incoming?.Instruction)) instruction+="\n"+incoming.Instruction;
            await DeliverAsync(book,DraftPiece(draft),StudioArea.Chat,incoming?.WorkId,
                incoming?.Picks ?? [],draft.Language,instruction);
            return;
        }
        if (action == ContentDialogResult.None) return;
        if (action == ContentDialogResult.Primary && incoming != null)
            await ReturnPieceAsync(incoming,DraftPiece(draft));
        else await OpenStudioAsync(DraftPiece(draft));
    }

    private async Task SubtitleAsync(CreativeTrip trip)
    {
        var original = StudioStore.Load().Translations.FirstOrDefault(t => t.Id == trip.Source.Session)?.Original;
        if (original is { Area: StudioArea.Video, Locator: not null })
            await RenderSubtitleAsync(original,trip.Source,trip.TargetSession,workId:trip.WorkId);
        else
        {
            var picker = new FileOpenPicker(XamlRoot.ContentIslandEnvironment.AppWindowId);
            foreach (var ext in new[] { ".mp4",".mov",".mkv",".webm" }) picker.FileTypeFilter.Add(ext);
            if (await picker.PickSingleFileAsync() is { } file)
                await RenderSubtitleAsync(null,trip.Source,trip.TargetSession,file.Path,trip.WorkId);
        }
    }

    private async Task RenderSubtitleAsync(CreativePiece? origin, CreativePiece output, string? target = null, string? file = null,
        string? workId = null)
    {
        EnsureVideoPanel();
        var cue = output.Cue ?? throw MissingSource();
        if (!VideoCaptionRenderer.CanRepresentSrtInterval(cue.Start, cue.End))
            throw new InvalidDataException(CaptionTimeHint);
        if (origin != null)
        {
            if (!await StillExistsAsync(origin) || origin.Cue?.Start != cue.Start || origin.Cue?.End != cue.End)
                throw MissingSource();
            file = VideoPanel.SourceVideoFile(origin);
        }
        if (!File.Exists(file)) throw MissingSource();
        var hash = origin?.Version ?? await VideoVersionFiles.DigestAsync(file,CancellationToken.None);
        var overlay = ArtText("在原画面上另加一条字幕，已压在画面里的字仍会保留。另存视频和 SRT 字幕，保留原片与音轨。",
            "Adds a subtitle over existing footage. Burned-in text remains. Saves a new video and SRT with original audio.");
        var scope = ArtNote(overlay);
        var timing = ArtNote(origin == null
            ? Path.GetFileName(file) + $"  ·  {cue.Start:0.###} – {cue.End:0.###} s"
            : Where(origin),"StudioTiming");
        if (origin != null) ToolTipService.SetToolTip(timing,Path.GetFileName(file));
        var body = new StackPanel { Spacing = 10, Children = { timing,ArtNote(cue.Text,"StudioCaption"),scope } };
        var track = target == null ? VideoPanel.EditableTrack(origin,cue.Text) : null;
        var replace = ChatCheck("StudioReplaceTrack",ArtText("从原镜头重建整条字幕，只换这一句","Rebuild from original shots and replace this cue"),false);
        if (track != null)
        {
            body.Children.Add(replace);
            var details = ArtNote(string.Join("\n",track.Cues.Select(c=>$"{c.Start:0.###}–{c.End:0.###} s   {c.Text}")),"StudioAllCaptions");
            details.Visibility = Visibility.Collapsed;
            body.Children.Add(details);
            replace.Checked += (_,_) =>
            {
                scope.Text = ArtText("逐帧核对原镜头，保留成片音轨，另存整条字幕和新版视频。镜头或混音不匹配会停止。","Check the cut and keep the final soundtrack. Export a new film and the full track only when they match.");
                details.Visibility = Visibility.Visible;
            };
            replace.Unchecked += (_,_) => { scope.Text = overlay; details.Visibility = Visibility.Collapsed; };
        }
        var dialog = ArtDialog("Subtitle",ArtText("字幕预览","Review caption"),body,ArtText("另存一版","Export copy"));
        dialog.SecondaryButtonText = ArtText("只存这句 SRT","Cue only (SRT)");
        var action = await dialog.ShowAsync();
        if (action == ContentDialogResult.None) return;
        if (replace.IsChecked != true) track = null;
        if (origin != null && !await StillExistsAsync(origin)) throw MissingSource();
        var folder = Path.Combine(_shared.Paths!.LocalChatRoot,"data","video-clips");
        Directory.CreateDirectory(folder);
        var renderer = new VideoCaptionRenderer(new(VideoPanel.StudioRuntime,folder));
        async Task SaveCueAsync()
        {
            var path = Path.Combine(folder,$"caption-{Guid.NewGuid():N}.srt");
            await renderer.WriteSrtAsync(new(cue.Text,cue.Start,cue.End),path);
            await RememberCaptionExportAsync(workId,origin,output,null,path);
            var saved = new StudioSheet(this,"CueSaved",ArtText("仅保存了这一句字幕","Single cue saved"), allowBackdrop: true);
            saved.Note(path,"StudioSavedCue");
            await saved.ShowAsync();
        }
        if (action == ContentDialogResult.Secondary) { await SaveCueAsync(); return; }
        ShowBriefNotice(ArtText("正在本机制作字幕版…","Rendering a subtitled copy…"));
        var filename = $"caption-{Guid.NewGuid():N}.mp4";
        CaptionRenderResult result;
        try
        {
            result = track != null ? await renderer.RenderTrackAsync(track,new(file,hash),filename)
                : await renderer.RenderAsync(file,hash,new(cue.Start,cue.End,cue.Text),filename,true);
        }
        catch (InvalidDataException) when (track != null)
        {
            var blocked = new StudioSheet(this,"TrackConflict",ArtText("无法安全重建字幕","Could not rebuild captions"), allowBackdrop: true);
            blocked.Note(ArtText("原镜头、画面时间或音轨未通过核对，未选用新片。可以单独保存这句，或重开预览在原成片上加字幕。",
                "The scene, timing or audio could not be verified. Save one cue or reopen the preview to overlay the existing film."),"StudioTrackConflict");
            blocked.Add("StudioSaveCue",ArtText("只存这句 SRT","Save this cue only"),SaveCueAsync);
            await blocked.ShowAsync();
            return;
        }
        if (!File.Exists(result.SrtPath) || !File.Exists(result.OutputPath)) throw MissingSource();
        var version = VideoPanel.KeepCaptionVersion(origin,target,result,track);
        var savedExport = await RememberCaptionExportAsync(workId,origin,output,version,result.SrtPath);
        var review = new StudioSheet(this,"CaptionSaved",ArtText("字幕版已另存","Captioned copy saved"), allowBackdrop: true);
        review.Note(result.OutputPath + "\n" + result.SrtPath,"StudioExportPaths");
        if (version != null) review.Add("StudioPlayCaption",ArtText("查看字幕版","View subtitled copy"),() => LocateAsync(version));
        if (track != null && version != null && Available(StudioArea.Translation) &&
            VideoPanel.Sessions.FirstOrDefault(s=>s.Id==version.Session) is { } owner &&
            StudioStore.Load().NextCaption(savedExport,owner,track) is { } next)
            review.Add("StudioNextCaption",ArtText("在这版翻下一句","Translate the next cue on this copy"),async () =>
            {
                var book=StudioStore.Load();
                var latest=book.CaptionExports.FirstOrDefault(e=>e.Id==savedExport.Id);
                if (latest==null || book.NextCaption(latest,owner,track) is not { } current ||
                    !current.Source.Matches(next.Source) || !await StillExistsAsync(current.Source))
                    throw MissingSource();
                current = current with { Source=VideoPanel.DescribeStudioShot(current.Source) };
                await ComposeTripAsync(current.Source,StudioArea.Translation,current.WorkId,replay:current);
            });
        await review.ShowAsync();
    }

    private async Task<CreativeCaptionExport> RememberCaptionExportAsync(string? workId, CreativePiece? origin, CreativePiece output,
        CreativePiece? version, string srtPath)
    {
        if (output.Cue is null || !File.Exists(srtPath)) throw MissingSource();
        var srtSha256 = await VideoVersionFiles.DigestAsync(srtPath,CancellationToken.None);
        var book = StudioStore.Load();
        var result=book.RememberCaptionExport(workId,origin,output,version,srtPath,srtSha256,DateTimeOffset.UtcNow);
        StudioStore.Save(book);
        return result;
    }

    private async Task CaptionExportAsync(string id)
    {
        var book = StudioStore.Load();
        var export = book.CaptionExports.Single(item => item.Id == id);
        var sheet = new StudioSheet(this,"CaptionExport",ArtText("字幕版记录","Caption export"), allowBackdrop: true);
        sheet.Note(export.Withdrawn ? ArtText("关联已撤回；文件和其他稿件均保留。","Association withdrawn; files and other drafts remain.") :
            ArtText("字幕版已另存；原片和译稿均未覆盖。","Exported separately; source and draft remain unchanged."),"StudioCaptionExportState");
        if (book.CaptionInUse(export) is bool chosen)
            sheet.Note(chosen ? ArtText("原位正在选用这份译文。","The source uses this wording.") :
                ArtText("这份译文当前未在原位选用。","This wording is not currently selected at the source."),"StudioCaptionChoice");
        sheet.Note(export.Output.Text+"\n"+export.SrtPath,"StudioCaptionExportFile");
        if (export.Origin != null) sheet.Add("StudioCaptionOrigin",ArtText("查看原位置","Open source"),() => LocateAsync(export.Origin));
        if (export.Version != null) sheet.Add("StudioCaptionVersion",ArtText("查看字幕版","Open subtitle version"),() => LocateAsync(export.Version));
        sheet.Add("StudioCaptionSrt",ArtText("核对并查看 SRT","Verify and view SRT"),async () =>
        {
            if (!File.Exists(export.SrtPath) || !string.Equals(export.SrtSha256,
                await VideoVersionFiles.DigestAsync(export.SrtPath,CancellationToken.None),StringComparison.OrdinalIgnoreCase)) throw MissingSource();
            var srt = await File.ReadAllTextAsync(export.SrtPath);
            var view = new StudioSheet(this,"CaptionSrt",ArtText("已核对的 SRT","Verified SRT"), allowBackdrop: true);
            view.Note(srt,"StudioCaptionSrtText");
            await view.ShowAsync();
        });
        sheet.Add(export.Withdrawn ? "StudioCaptionRestore" : "StudioCaptionWithdraw",
            export.Withdrawn ? ArtText("恢复关联","Restore association") : ArtText("撤回关联","Withdraw association"),async () =>
        {
            var latest = StudioStore.Load();
            latest.SetCaptionExportWithdrawn(id,!export.Withdrawn);
            StudioStore.Save(latest);
            await CaptionExportAsync(id);
        });
        await sheet.ShowAsync();
    }
}
