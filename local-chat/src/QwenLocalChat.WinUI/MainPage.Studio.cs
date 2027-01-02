using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private bool _studioBusy;
    private CreativeStudioStore StudioStore => new(_shared.Paths!.LocalChatRoot);
    private ImageSessionStore StudioPictures => new(_shared.Paths!.LocalChatRoot);
    private StudioArea CurrentArea => ShowingImages ? StudioArea.Image :
        SelectedWorkspace == HanhuaModeItem ? StudioArea.Translation :
        SelectedWorkspace == VideoModeItem ? StudioArea.Video : StudioArea.Chat;

    private static string AreaName(StudioArea area) => area switch
    {
        StudioArea.Chat => ArtText("对话","Chat"),
        StudioArea.Image => ArtText("生图","Images"),
        StudioArea.Video => ArtText("视频","Video"),
        _ => ArtText("汉化","Translation")
    };
    private bool Available(StudioArea area) => area switch
    {
        StudioArea.Chat => _reading.Workspaces.ChatVisible, StudioArea.Image => _reading.Workspaces.ImageVisible,
        StudioArea.Video => _reading.Workspaces.VideoVisible, _ => _reading.Workspaces.HanhuaVisible
    };
    private static string Short(string value) => value[..Math.Min(7,value.Length)];
    private static string StudioExcerpt(string text, int length = 60)
    {
        var t = text.ReplaceLineEndings(" ").Trim();
        return t.Length > length ? t[..length] + "…" : t;
    }

    private string? StudioLocationDetail(CreativePiece source)
    {
        if (source.Passage is not { } part) return source.VersionLabel;
        // Row is a storage offset, even for legacy excerpts with no turn ID.
        // Resolve the saved occurrence before counting the visible messages.
        var owner = _sessions.Find(part.SessionId);
        var index = owner != null && part.Resolve([owner]) is { } turn
            ? TranscriptPresentationPolicy.VisibleIndexOf(owner.Transcript, turn) : -1;
        return index < 0 ? ArtText("选段","Excerpt")
            : ArtText($"第 {index+1} 条消息 · 选段",$"Message {index+1} · excerpt");
    }

    private string Where(CreativePiece source)
    {
        if (source.IsWorkNote) return ArtText("作品资料 · ","Work note · ")+source.Caption;
        var detail = StudioLocationDetail(source);
        var area=source.Area==StudioArea.Chat && source.Item.StartsWith("chapter/",StringComparison.Ordinal)
            ? ArtText("作品章节","Work chapter") : AreaName(source.Area);
        return area + "  ·  " + StudioExcerpt(source.Caption,36) +
            (string.IsNullOrEmpty(detail) ? "" : "  ·  " + detail) +
            (source.Cue is { } cue ? $"  ·  {cue.Start:0.###} – {cue.End:0.###} s" : "");
    }

    private void StudioAction_Click(object sender, RoutedEventArgs e) => RunStudio(() => OpenStudioAsync());
    private void StudioPassage_Click(object sender, RoutedEventArgs e)
    {
        if (_passage is { } p && TakeStudioPassage(p) is { } point)
            RunStudio(() => OpenStudioAsync(point));
    }

    private static StudioRange? SelectedStudioRange(ActivePassage p)
    {
        if (p.Block.SelectedText != p.Excerpt) return null;
        var index = StudioRichBlocks(p.Presenter).ToList().IndexOf(p.Block);
        return index < 0 ? null : new StudioRange(index, p.Block.SelectionStart.Offset, p.Block.SelectionEnd.Offset);
    }

    private CreativePiece? TakeStudioPassage(ActivePassage p)
    {
        HidePassageAction();
        if (!PassageIsCurrent(p) || SelectedStudioRange(p) is not { } range) return null;
        var row = PersistedRow(p.Entry);
        return row < 0 ? null : CreativePiece.FromPassage(ChatReference.From(p.Owner, row, p.Excerpt, "raw"), range);
    }

    private async void RunStudio(Func<Task> action)
    {
        if (_disposed || _studioBusy || _workspaceRecovery != null || _shared.Paths == null) return;
        _studioBusy = true;
        try { await action(); }
        catch (Exception error)
        {
            if (!_disposed)
            {
                var body = new StackPanel { Children = { ArtNote(error.Message) } };
                try
                {
                    // A damaged studio file must not hide the command that opens a backup.
                    var problem = ArtDialog("StudioProblem",ArtText("未完成，请核对来源","Could not finish · check the source"),body);
                    var rescue = false;
                    body.Children.Add(ArtCommand("ArchiveRescue", ArtText("备份与导入…", "Back up and import…"),
                        () => { rescue = true; problem.Hide(); }));
                    await problem.ShowAsync();
                    if (rescue && !_disposed) await ArchiveCenterAsync();
                }
                catch (Exception) { ShowBriefNotice(error.Message); }
            }
        }
        finally { _studioBusy = false; }
    }

    // Close the current overlay before opening a picker, navigating, or showing
    // another dialog. Captured actions retain the displayed version, never a row number.
    private sealed class StudioSheet(MainPage page, string key, string title, bool allowBackdrop)
    {
        public StackPanel Body { get; } = new() { Spacing = 8 };
        private Func<Task>? _next;
        private ContentDialog? _dialog;
        public Button Button(string id, string label, Func<Task> action)
            => ArtCommand(id, label, () => { _next = action; _dialog?.Hide(); });
        public void Add(string id, string label, Func<Task> action) => Body.Children.Add(Button(id,label,action));
        public void Note(string text, string id = "") => Body.Children.Add(ArtNote(text,id));
        public async Task ShowAsync()
        {
            _dialog = page.ArtDialog(key,title,Body);
            // A list can contain a search draft. Its caller must decide explicitly.
            if (allowBackdrop) DialogAppearance.AllowPreviewDismiss(_dialog);
            await _dialog.ShowAsync();
            if (_next != null && !page._disposed) await _next();
        }
    }

    private async Task ShowPieceAsync(StackPanel body, CreativePiece piece, string prefix, int height = 148)
    {
        body.Children.Add(ArtNote(Where(piece),prefix+"Location"));
        if (piece.Picture is { } hash)
        {
            try
            {
                var picture = await ReadArtAsync(StudioPictures.AssetPath(hash),hash);
                var image = Identify(new Image { Source = picture, Stretch = Stretch.Uniform, MaxHeight = height },prefix+"Picture");
                AutomationProperties.SetName(image,piece.Caption);
                body.Children.Add(image);
            }
            catch (Exception) { body.Children.Add(ArtNote(ArtText("原图副本已丢失或更改，请重选。","Missing or changed picture. Select it again."))); }
        }
        if (!string.IsNullOrEmpty(piece.Text))
        {
            var text = ArtNote(piece.Text,prefix+"Text");
            text.IsTextSelectionEnabled = true;
            body.Children.Add(text);
        }
        if (piece.Item != "translation" && !string.IsNullOrEmpty(piece.Context)) body.Children.Add(ArtNote(piece.Context,prefix+"Context"));
    }

    private CreativePiece? SelectedChat()
    {
        CaptureActiveSession();
        PersistSessions();
        var session = _sessions.Active;
        if (_chatBrowse?.IsPreview(session.Id, InputBox.Text) == true)
        {
            // The visible selection belongs to the submitted turn, not the draft beneath it.
            var turnId = _chatBrowse.PreviewTurnId(session.Id, InputBox.Text);
            if (string.IsNullOrEmpty(turnId)) return null;
            var row = session.Transcript.FindIndex(turn =>
                turn.TurnId == turnId && TranscriptPresentationPolicy.CanEdit(turn.Label));
            if (row < 0 || !session.Transcript[row].Text.ReplaceLineEndings("\r")
                .Contains(InputBox.Text, StringComparison.Ordinal)) return null;
            var excerpt = string.IsNullOrWhiteSpace(InputBox.SelectedText) ? InputBox.Text : InputBox.SelectedText;
            return CreativePiece.FromPassage(ChatReference.From(session, row, excerpt, "raw"));
        }
        if (!string.IsNullOrWhiteSpace(session.DraftInput))
        {
            var explicitRange = !string.IsNullOrWhiteSpace(InputBox.SelectedText);
            var text = explicitRange ? InputBox.SelectedText : session.DraftInput;
            return new(StudioArea.Chat,session.Id,$"input/{(explicitRange ? InputBox.SelectionStart : 0)}/{text.Length}",
                CreativePiece.Digest(session.DraftInput),ArtText("未发稿","Unsent draft") + " · " + session.Title,text);
        }
        return null;
    }

    private CreativePiece PicturePiece(ImageSession task)
    {
        var path = StudioPictures.Output(task.Id);
        var png = File.ReadAllBytes(path);
        var digest = Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(png));
        if (!digest.Equals(task.PictureHash,StringComparison.OrdinalIgnoreCase)) throw MissingSource();
        var kept = StudioPictures.KeepAsset(png);
        var version = Array.FindIndex(_images!.Versions(task.Series,task.Frame).Where(s=>s.State == ImageState.Completed).ToArray(),s=>s.Id==task.Id)+1;
        return new(StudioArea.Image, task.Frame, task.Id, digest, task.Title, Picture:kept,
            VersionLabel:ArtText($"第 {version} 版",$"Version {version}"));
    }

    private (HanhuaJob Job,string Path)? ReadyTranslation(string session)
    {
        if (HanhuaPanel.StudioJob(session) is { Kind:HanhuaKind.Image, Status:HanhuaJobStatus.Succeeded } job &&
            File.Exists(job.SourcePath) && HanhuaImageFiles.FindResult(job.SourcePath,job.OutputPath) is { } translated)
            return (job,translated);
        return null;
    }

    private async Task<CreativePiece?> SelectedPieceAsync()
    {
        switch (CurrentArea)
        {
            case StudioArea.Chat: return SelectedChat();
            case StudioArea.Image:
                if (_images?.Active is not { } selected) return null;
                CaptureImageDraft(selected);
                if (!SaveImages()) throw MissingSource();
                if (selected.State == ImageState.Completed) return PicturePiece(selected);
                if (string.IsNullOrWhiteSpace(selected.Draft)) return null;
                return new(StudioArea.Image,selected.Frame,"draft/" + selected.Id,
                    CreativePiece.Digest(selected.Draft),selected.Title,selected.Draft);
            case StudioArea.Video: return await VideoPanel.CurrentPieceAsync();
            default:
                if (HanhuaPanel.ActiveSession is { Kind:HanhuaKind.Image, SourcePath:var path } session && File.Exists(path))
                {
                    var picture = StudioPictures.KeepAsset(await ReadPicturePngAsync(path));
                    return new(StudioArea.Translation,session.Id,"art",picture,ArtText("原画","Original") + " · " + Path.GetFileName(path),Picture:picture);
                }
                return null;
        }
    }

    private static InvalidOperationException MissingSource() => new(ArtText(
        "来源已变更或找不到。已保留之前的内容，请回原处重新选择。","The source changed or is missing. Saved versions are kept. Select the source again."));

    private string ActiveAddress() => CurrentArea switch
    {
        StudioArea.Image => _images!.Active.Frame, StudioArea.Video => VideoPanel.ActiveSession.Id,
        StudioArea.Translation => HanhuaPanel.ActiveSession.Id, _ => _sessions.Active.Id
    };

    private async Task OpenStudioAsync(CreativePiece? selected = null)
    {
        if (CurrentArea == StudioArea.Chat && RequiresSavedChat(_sessions.Active)) return;
        var book = StudioStore.Load();
        var area = CurrentArea;
        var active = ActiveAddress();
        var point = selected ?? await SelectedPieceAsync();
        if (area != CurrentArea || active != ActiveAddress()) return;
        var session = point?.Session ?? active;
        var sheet = new StudioSheet(this,"Studio",ArtText("接着创作","Continue creating"), allowBackdrop: true);
        var incoming = book.Trips.FirstOrDefault(t => t.Destination == area && t.TargetSession == session &&
            (area != StudioArea.Image || _images!.TargetSeries(session) == _images.Active.Series));
        var relatedWorks = book.Works.Where(w=>w.Id==incoming?.WorkId ||
            point!=null && (w.Items.Any(i=>i.Versions.Any(v=>v.Source.Matches(point))) ||
                book.Trips.Any(t=>t.WorkId==w.Id && t.Source.Matches(point))) ||
            area==StudioArea.Image && _images?.Active is { } current &&
                book.Trips.Any(t=>t.WorkId==w.Id && t.Destination==area &&
                    _images.TargetSeries(t.TargetSession)==current.Series)).ToArray();
        foreach (var work in relatedWorks)
            sheet.Add("StudioHere"+work.Id,WorkTitle(work),()=>WorkAsync(work.Id));
        var contextWork=incoming?.WorkId ?? (relatedWorks.Length==1 ? relatedWorks[0].Id : null);
        if (incoming != null)
        {
            sheet.Note(ArtText("来自  ","From  ") + Where(incoming.Source),"StudioOrigin");
            if (area == StudioArea.Image) AddLegacyImageActions(sheet,incoming,_images!.Active);
            if (point != null && point.Session == session && (area != StudioArea.Image || point.Picture != null)
                && point.Item != "art" && (point.Item != "translation" || book.Translations.Any(t => t.Id == session && !string.IsNullOrWhiteSpace(t.Text))))
                sheet.Add("StudioReturn",ArtText("带回","Return to ") + AreaName(incoming.Source.Area) +
                    ArtText("对照"," for review"),() => ReturnPieceAsync(incoming,point));
            if (area == StudioArea.Image && _images!.Active is { State: ImageState.Draft } request)
                sheet.Add("StudioUseExisting", ArtText("选一张已有成图带回…","Return an existing picture…"),()=>PickFinishedPictureAsync(request,incoming));
            sheet.Add("StudioOpenSource",ArtText("查看带来的内容与原位","Review source and materials"),() => ShowTripAsync(incoming));
        }
        if (area == StudioArea.Image && Available(StudioArea.Video) && _images?.Active is { } activeImage)
        {
            var sequence = _images.StoryboardImages(activeImage);
            if (sequence.Length >= 2)
                sheet.Add("StudioBoard",ArtText("从画组排分镜…","Storyboard from this series…"),
                    () => ChooseBoardAsync(sequence,contextWork));
        }
        if (area == StudioArea.Video && VideoPanel.ActiveSession is { Versions.Count:0, StoryboardDraft:{ } board } owner &&
            board.Shots.All(s => s.OpeningFrame is { Valid:true }) && board.Matches(owner.DraftPrompt))
            sheet.Add("StudioBoardRetry",ArtText("制作或重试静帧预演","Render or retry still preview"),() => RunBoardPreviewAsync(owner.Id,board));
        if (area==StudioArea.Video && VideoPanel.ActiveSession.SelectedVersion?.Edit?.Film is { BoardPreview:true } preview &&
            preview.Scenes.All(s=>s.OpeningFrame is { Valid:true }))
            sheet.Add("StudioBoardFromPreview",ArtText("从当前预演另排分镜…","New storyboard from this preview…"),
                ()=>ReopenPreviewAsync(preview,contextWork));
        else if (area==StudioArea.Video && VideoPanel.ActiveSession.StoryboardDraft is { Shots.Length:>1 } retained &&
            retained.Shots.All(s=>s.OpeningFrame is { Valid:true }))
            sheet.Add("StudioBoardReopen",ArtText("从原稿首帧另排分镜…","New storyboard from saved opening images…"),
                ()=>ReopenBoardAsync(retained,contextWork));
        if (area == StudioArea.Translation)
        {
            if (point?.Item == "art" && ReadyTranslation(session) is { } translated)
                sheet.Add("StudioTranslated",ArtText("选汉化后的图片…","Choose translated picture…"),async () =>
                {
                    var sha = StudioPictures.KeepAsset(await ReadPicturePngAsync(translated.Path));
                    var result = new CreativePiece(StudioArea.Translation,session,"translated/"+translated.Job.Id,sha,
                        ArtText("汉化后的图片","Translated image"),Picture:sha,VersionLabel:translated.Job.UpdatedUtc.ToLocalTime().ToString("MM-dd HH:mm"));
                    if (incoming != null && !ImageSessionStore.Matches(translated.Job.SourcePath,incoming.Source.Picture!))
                        throw MissingSource();
                    await OpenStudioAsync(result);
                });
            if (point?.Item.StartsWith("translated/",StringComparison.Ordinal) == true)
                sheet.Add("StudioOriginalArt",ArtText("改选原画","Choose original"),() => OpenStudioAsync());
            if (HanhuaPanel.StudioGameJob is { } job)
                sheet.Add("StudioGameLine",ArtText("选游戏原句讨论…","Discuss a game line…"),() => ChooseGameLineAsync(job,session));
            sheet.Body.Children.Add(ArtPair(
                sheet.Button("StudioNewTranslation",ArtText("新建译稿","New translation"),() => NewTranslationAsync()),
                sheet.Button("StudioTranslations",ArtText($"译稿与字幕  {book.Translations.Count + book.SubtitleTracks.Count}",$"Translations  {book.Translations.Count + book.SubtitleTracks.Count}"),TranslationsAsync)));
        }
        if (point != null)
        {
            await ShowPieceAsync(sheet.Body,point,"StudioCurrent");
            AddDestinations(sheet,point,contextWork);
            if (point.Area==StudioArea.Chat && point.Passage is { Count:1 })
                sheet.Add("StudioKeepSetting",ArtText("选段存为作品设定…","Save excerpt as a story detail…"),
                    ()=>KeepPieceAsync(point,StudioKind.Setting,workId:contextWork));
            sheet.Add("StudioKeep",ArtText("留作作品资料…","Save to a work…"), () => KeepPieceAsync(point,workId:contextWork));
        }
        else if (area == StudioArea.Image)
            sheet.Add("StudioImport", ArtText("打开图片修改…","Open image to edit…"), () => { RunCreative("ImageImport"); return Task.CompletedTask; });
        else if (area == StudioArea.Chat && _sessions.Active.Transcript.Count > 0)
            sheet.Note(ArtText("在消息里选中文字，再点「作品与翻译」。","Select text in a message, then choose Works & translation."));
        else if (area != StudioArea.Translation)
            sheet.Note(ArtText("从一段文字或一张图开始，也可以先找回上次的内容。","Start with text or a picture, or reopen earlier work below."));
        if (area == StudioArea.Chat && _sessions.Active.Manuscript is { Parts.Count: > 0 } manuscript)
            sheet.Add("StudioManuscript",ArtText("选当前稿中的一段…","Choose a manuscript paragraph…"),() => ChooseManuscriptAsync(manuscript));
        if (area == StudioArea.Image && _images!.Library.Count > 0)
            sheet.Add("StudioKeepMaterial",ArtText("选人物、造型或其他素材…","Choose a character, outfit or material…"),KeepMaterialAsync);
        var related = point == null ? [] : book.Trips.Where(t => t.Source.SamePlace(point) ||
            (point.Area == StudioArea.Video && t.Source.Area == point.Area && t.Source.Session == point.Session &&
             t.Source.Version == point.Version && t.Source.Item.StartsWith(point.Item+"/caption/",StringComparison.Ordinal))).ToArray();
        foreach (var trip in related.Take(3))
        {
            var result = book.Chosen(trip) ?? book.Returns.FirstOrDefault(r => r.TripId == trip.Id);
            if (result != null)
                sheet.Add("StudioReview" + trip.Id,AreaName(trip.Destination) + "  ·  " +
                    (book.Chosen(trip) != result ? ArtText("待对照","Review") :
                     IsTranslationReply(trip) ? ArtText("已关联","Linked") : ArtText("已选用","In use")) +
                    "  ·  " + StudioExcerpt(result.Output.Caption,24), () => ReviewAsync(result.Id));
        }
        sheet.Body.Children.Add(ArtPair(sheet.Button("StudioWorks",ArtText("我的作品","My works"),WorksAsync),
            sheet.Button("StudioTrips",ArtText("往返记录","Transfers"),() => TripsAsync())));
        await sheet.ShowAsync();
    }

    private void AddDestinations(StudioSheet sheet, CreativePiece point,string? workId=null)
    {
        var actions = new List<Button>();
        foreach (var target in Enum.GetValues<StudioArea>().Where(a => (a != point.Area || point.IsWorkNote) && Available(a)))
        {
            var title = target switch
            {
                StudioArea.Chat => point.Area == StudioArea.Translation ? ArtText("讨论译法","Discuss wording") :
                    point.Picture != null ? ArtText("看图写故事","Write from image") : ArtText("聊聊这段","Discuss"),
                StudioArea.Video => point.Cue != null ? ArtText("预览字幕","Review subtitles") :
                    point.Picture != null ? ArtText("做视频首帧","First frame") : ArtText("起视频稿","Video draft"),
                StudioArea.Translation => point.Area == StudioArea.Video && point.Locator != null ? ArtText("字幕或画面","Captions or lettering") :
                    point.Picture != null ? ArtText("翻译图片","Translate image") : ArtText("翻译这段","Translate"),
                _ => point.Picture != null || point.Area == StudioArea.Video && point.Locator != null
                    ? ArtText("去生图修改","Edit image") : ArtText("画插图","Illustrate")
            };
            actions.Add(sheet.Button("StudioTo" + target,title,() => ComposeTripAsync(point,target,workId)));
        }
        for (var i=0;i+1<actions.Count;i+=2) sheet.Body.Children.Add(ArtPair(actions[i],actions[i+1]));
        if (actions.Count%2!=0) sheet.Body.Children.Add(actions[^1]);
    }

    private async Task ChooseManuscriptAsync(ChatManuscript manuscript)
    {
        var sheet = new StudioSheet(this,"Passages",ArtText("选一个段落","Select a paragraph"), allowBackdrop: true);
        var owner = _sessions.Active;
        foreach (var part in manuscript.Parts)
        {
            var piece = new CreativePiece(StudioArea.Chat,owner.Id,"part/" + part.Id,CreativePiece.Digest(part.Text),
                owner.Title,part.Text);
            sheet.Add("StudioPart"+part.Id,StudioExcerpt(part.Text,32), () => OpenStudioAsync(piece));
        }
        await sheet.ShowAsync();
    }
}
