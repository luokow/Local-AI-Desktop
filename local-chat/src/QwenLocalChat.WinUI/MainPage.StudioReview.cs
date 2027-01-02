using QwenLocalChat.Core;
using System.Text.Json;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private async Task<bool> StillExistsAsync(CreativePiece source)
    {
        if (source.Picture != null && !ImageSessionStore.Matches(StudioPictures.AssetPath(source.Picture),source.Picture)) return false;
        if (source.IsWorkNote) return StudioStore.Load().FindNote(source)!=null;
        if (source.Area==StudioArea.Chat && source.Item.StartsWith("chapter/",StringComparison.Ordinal))
            return StudioStore.Load().ChapterSource(source)!=null;
        switch (source.Area)
        {
            case StudioArea.Chat:
                var session = _sessions.Find(source.Session);
                if (session == null) return false;
                if (source.Passage == null && source.Item.StartsWith("input/",StringComparison.Ordinal))
                    return CreativePiece.Digest(DraftAtSource(session)) == source.Version;
                if (CurrentArea == StudioArea.Chat) CaptureActiveSession();
                if (source.Passage is { } excerpt)
                    return excerpt.Parts().All(p => p.Resolve(_sessions.Sessions) != null);
                return source.Item.StartsWith("part/",StringComparison.Ordinal) &&
                    session.Manuscript?.Parts.Any(p => "part/"+p.Id == source.Item &&
                        CreativePiece.Digest(p.Text) == source.Version) == true;
            case StudioArea.Image:
                if (!LoadImages(out _)) return false;
                if (source.Session == "library") return _images!.Library.Any(x => x.Id == source.Item && source.MatchesPictureVersion(x.Sha256));
                var picture = _images!.Sessions.FirstOrDefault(s => s.Frame == source.Session &&
                    (s.Id == source.Item || "draft/"+s.Id == source.Item));
                if (picture == null) return false;
                if (source.Item.StartsWith("draft/",StringComparison.Ordinal)) return CreativePiece.Digest(picture.Draft) == source.Version;
                return source.MatchesPictureVersion(picture.PictureHash) &&
                    ImageSessionStore.Matches(_imageStore!.Output(picture.Id),source.Version);
            case StudioArea.Video:
                EnsureVideoPanel();
                return await VideoPanel.StudioSourceExistsAsync(source);
            default:
                EnsureHanhuaPanel();
                if (source.Item == "translation")
                    return StudioStore.Load().Translations.Any(t => t.Id == source.Session && DraftPiece(t).Version == source.Version);
                if (source.Item.StartsWith("manual/",StringComparison.Ordinal))
                {
                    var book = StudioStore.Load();
                    var selected = book.Returns.FirstOrDefault(r => "manual/"+r.Id == source.Item);
                    var trip = selected == null ? null : book.Trips.Single(t => t.Id == selected.TripId);
                    return trip != null && trip.Source.Area == StudioArea.Translation && trip.Source.Item == "art" &&
                        trip.Source.Session == source.Session && book.Chosen(trip)?.Id == selected!.Id &&
                        selected.Output.Area == StudioArea.Image && source.Picture != null &&
                        source.MatchesPictureVersion(selected.Output.Picture) &&
                        await StillExistsAsync(trip.Source) && await StillExistsAsync(selected.Output);
                }
                if (source.Item.StartsWith("translated/",StringComparison.Ordinal))
                {
                    if (ReadyTranslation(source.Session) is not { } rendered || "translated/"+rendered.Job.Id != source.Item) return false;
                    return source.MatchesPictureVersion(StudioPictures.KeepAsset(await ReadPicturePngAsync(rendered.Path)));
                }
                if (source.Item == "art")
                {
                    var target = HanhuaPanel.Sessions.SingleOrDefault(s => s.Id == source.Session);
                    if (!File.Exists(target?.SourcePath)) return false;
                    var bytes = await ReadPicturePngAsync(target.SourcePath);
                    return source.MatchesPictureVersion(Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(bytes)));
                }
                return await IsCurrentLineAsync(source);
        }
    }

    private (string Text, int Start, int Length)? StudioInputRange(CreativePiece source)
    {
        if (!source.Item.StartsWith("input/",StringComparison.Ordinal)) return null;
        var parts = source.Item.Split('/');
        var text = DraftAtSource(_sessions.Find(source.Session) ?? throw MissingSource());
        if (parts.Length != 3 || !int.TryParse(parts[1],out var start) || !int.TryParse(parts[2],out var length) ||
            start < 0 || length <= 0 || start > text.Length-length ||
            !text.AsSpan(start,length).SequenceEqual(source.Text)) throw MissingSource();
        return (text, start, length);
    }

    private async Task LocateAsync(CreativePiece source, CreativeReturn? fillTranslation = null)
    {
        if (source.Area==StudioArea.Chat && source.Item.StartsWith("chapter/",StringComparison.Ordinal))
        {
            var location=StudioStore.Load().ChapterSource(source) ?? throw MissingSource();
            ModeSelector.SelectedItem=ChatModeItem;
            if (CurrentArea!=StudioArea.Chat) throw MissingSource();
            await ManageChaptersAsync(_sessions.Active,location.Work.Id,location);
            return;
        }
        if (source.IsWorkNote)
        {
            var note=StudioStore.Load().FindNote(source) ?? throw MissingSource();
            await ItemAsync(source.Session[5..],note.Id,note.Revision);
            return;
        }
        if (!Available(source.Area) || !await StillExistsAsync(source)) throw MissingSource();
        switch (source.Area)
        {
            case StudioArea.Chat:
                if (source.Passage != null)
                {
                    if (!OpenChatSource(source.Passage)) throw MissingSource();
                    RevealStudioExcerpt(source);
                    break;
                }
                var input = StudioInputRange(source);
                ModeSelector.SelectedItem = ChatModeItem;
                if (SelectedWorkspace != ChatModeItem) throw MissingSource();
                SessionPicker.SelectedItem = SessionPicker.Items.OfType<SessionPickerItem<ConversationSession>>()
                    .FirstOrDefault(s => s.Id == source.Session);
                if (_sessions.Active.Id != source.Session) throw MissingSource();
                if (source.Item.StartsWith("part/",StringComparison.Ordinal))
                    await ManageManuscriptAsync(_sessions.Active,source.Item[5..]);
                if (input is { } range && !TrySelectChatDraft(source.Session,range.Text,range.Start,range.Length))
                    throw MissingSource();
                break;
            case StudioArea.Image:
                var imageId = source.Item.StartsWith("draft/",StringComparison.Ordinal) ? source.Item[6..] : source.Item;
                OpenImages(imageId);
                if (!ShowingImages || _images!.ActiveId != imageId || _images.Active.Frame != source.Session) throw MissingSource();
                break;
            case StudioArea.Video:
                ModeSelector.SelectedItem = VideoModeItem;
                if (SelectedWorkspace != VideoModeItem || !await VideoPanel.LocateStudioSourceAsync(source)) throw MissingSource();
                break;
            case StudioArea.Translation:
                ModeSelector.SelectedItem = HanhuaModeItem;
                if (SelectedWorkspace != HanhuaModeItem) throw MissingSource();
                if (source.Item == "translation") { await EditTranslationAsync(source.Session,fillTranslation); break; }
                if (HanhuaPanel.ActiveSession.Id != source.Session && !HanhuaPanel.TryActivateSession(source.Session)) throw MissingSource();
                break;
        }
    }

    private async Task OpenTargetAsync(CreativeTrip trip)
    {
        if (!Available(trip.Destination)) throw MissingSource();
        switch (trip.Destination)
        {
            case StudioArea.Image:
                if (!LoadImages(out _)) throw MissingSource();
                var series = _images!.TargetSeries(trip.TargetSession);
                var target = _images.Sessions.FirstOrDefault(s => s.Series == series && s.Frame == trip.TargetSession);
                if (target == null) throw MissingSource();
                OpenImages(target.Id);
                break;
            case StudioArea.Chat:
                ModeSelector.SelectedItem = ChatModeItem;
                var item = SessionPicker.Items.OfType<SessionPickerItem<ConversationSession>>()
                    .FirstOrDefault(s => s.Id == trip.TargetSession) ?? throw MissingSource();
                SessionPicker.SelectedItem = item;
                break;
            case StudioArea.Video:
                EnsureVideoPanel();
                ModeSelector.SelectedItem = VideoModeItem;
                if (VideoPanel.ActiveSession.Id != trip.TargetSession && !VideoPanel.TryActivateSession(trip.TargetSession)) throw MissingSource();
                if (trip.Source.Cue != null && VideoPanel.ActiveSession.Versions.Count == 0) await SubtitleAsync(trip);
                break;
            case StudioArea.Translation:
                EnsureHanhuaPanel();
                ModeSelector.SelectedItem = HanhuaModeItem;
                if (StudioStore.Load().Translations.Any(t => t.Id == trip.TargetSession))
                    await EditTranslationAsync(trip.TargetSession);
                else if (HanhuaPanel.ActiveSession.Id != trip.TargetSession && !HanhuaPanel.TryActivateSession(trip.TargetSession)) throw MissingSource();
                break;
        }
    }

    private async Task TripsAsync(string? workId = null)
    {
        var book = StudioStore.Load();
        var sheet = new StudioSheet(this,"Trips",ArtText("往返记录","Transfers"), allowBackdrop: true);
        var trips = book.Trips.Where(t => workId == null || t.WorkId == workId).ToArray();
        if (trips.Length == 0) sheet.Note(ArtText("把选中的文字、图片或镜头带到另一页后，从这里继续。","Send a selection to another workspace to continue it here."));
        var number = trips.Length;
        foreach (var trip in trips)
        {
            var count = book.Returns.Count(r => r.TripId == trip.Id);
            var state = count == 0 ? ArtText("草稿","Draft") : ArtText($"回稿 {count}",$"{count} returned");
            var title = book.Works.FirstOrDefault(w => w.Id == trip.WorkId);
            sheet.Add("StudioTrip"+trip.Id,AreaName(trip.Source.Area) + " → " + AreaName(trip.Destination) +
                " · " + (title == null ? "" : WorkTitle(title) + " / ") +
                StudioExcerpt(trip.Source.Caption,16) + " · " + state + " · #" + number--,() => ShowTripAsync(trip));
        }
        await sheet.ShowAsync();
    }

    private async Task ShowTripAsync(CreativeTrip trip)
    {
        var book = StudioStore.Load();
        var sheet = new StudioSheet(this,"Trip",AreaName(trip.Source.Area) + " → " + AreaName(trip.Destination), allowBackdrop: true);
        if (book.Works.FirstOrDefault(w => w.Id == trip.WorkId) is { } work) sheet.Note(WorkTitle(work));
        await ShowPieceAsync(sheet.Body,trip.Source,"StudioTripSource");
        if (trip.BoardSources is { Length: > 1 } panels)
        {
            foreach (var pair in panels.Select((piece,i)=>(piece,i)))
            {
                var open = sheet.Button("StudioBoardSource"+(pair.i+1),ArtText($"第 {pair.i+1} 镜原图",$"Shot {pair.i+1} source") +
                    "  ·  " + Short(pair.piece.Item),()=>LocateAsync(pair.piece));
                sheet.Body.Children.Add(PictureRow(open,pair.piece.Picture));
            }
        }
        if (trip.Language != "") sheet.Note(trip.Language);
        if (trip.Instruction != "") sheet.Note(trip.Instruction);
        foreach (var pick in trip.Picks) sheet.Add("StudioPicked"+pick.Id,KindName(pick.Kind) + " · " + pick.Name + $" · v{pick.Revision}",
            () => ItemAsync(trip.WorkId!,pick.Id,pick.Revision));
        sheet.Body.Children.Add(ArtPair(sheet.Button("StudioLocate",ArtText("回到原位","Open source"),() => LocateAsync(trip.Source)),
            sheet.Button("StudioContinue",ArtText("继续处理","Resume"),() => OpenTargetAsync(trip))));
        foreach (var r in book.Returns.Where(r => r.TripId == trip.Id))
            sheet.Add("StudioCompare"+r.Id,(book.Chosen(trip)?.Id != r.Id ? "" :
                IsTranslationReply(trip) ? ArtText("已关联 · ","Linked · ") : ArtText("已选用 · ","In use · ")) +
                StudioExcerpt(r.Output.Caption,26) + " · " + r.Time.ToLocalTime().ToString("MM-dd HH:mm:ss"),() => ReviewAsync(r.Id));
        await sheet.ShowAsync();
    }

    private async Task ReturnPieceAsync(CreativeTrip trip, CreativePiece result)
    {
        if (!await StillExistsAsync(result)) throw MissingSource();
        var book = StudioStore.Load();
        if (trip.Destination == StudioArea.Translation && trip.Source.Picture != null && trip.Source.Cue == null &&
            !result.Item.StartsWith("manual/",StringComparison.Ordinal) &&
            (ReadyTranslation(trip.TargetSession) is not { } translated || result.Item != "translated/"+translated.Job.Id ||
            !ImageSessionStore.Matches(translated.Job.SourcePath,trip.Source.Picture))) throw MissingSource();
        var candidate = book.Return(trip.Id,result);
        StudioStore.Save(book);
        await ReviewAsync(candidate.Id);
    }

    private static bool IsTranslationReply(CreativeTrip trip) =>
        trip.Source is { Area: StudioArea.Translation, Item: "translation" } && trip.Destination == StudioArea.Chat;

    private async Task ReviewAsync(string id)
    {
        var book = StudioStore.Load();
        var candidate = book.Returns.Single(r => r.Id == id);
        var trip = book.Trips.Single(t => t.Id == candidate.TripId);
        var current = book.Chosen(trip);
        var selected = current?.Id == id;
        var origin = trip.Source;
        var output = candidate.Output;
        var applied = book.AppliedLines.ContainsKey(id);
        var valid = !applied && await StillExistsAsync(origin);
        var translation = IsTranslationReply(trip) && output.Area == StudioArea.Chat && !string.IsNullOrWhiteSpace(output.Text);
        var title = !selected ? ArtText("对照回稿","Review result") :
            !translation ? ArtText("正在选用","In use") :
            valid ? ArtText("已关联的备选","Linked suggestion") : ArtText("原稿的关联记录","Link to an earlier draft");
        var sheet = new StudioSheet(this,"Review",title, allowBackdrop: true);
        if (book.Works.FirstOrDefault(w => w.Id == trip.WorkId) is { } work) sheet.Note(WorkTitle(work));
        sheet.Note(ArtText("原位  ","Source  ") + (origin.Cue != null ? ArtText("· 时间已保留","· Timing retained") : ""));
        await ShowPieceAsync(sheet.Body,origin,"StudioBefore",158);
        if (current != null && !selected)
        {
            sheet.Note(translation ? ArtText("原稿的备选","Linked suggestion") : ArtText("当前选用","Current choice"));
            await ShowPieceAsync(sheet.Body,current.Output,"StudioCurrentChoice",136);
        }
        sheet.Note(ArtText("带回的版本","Returned version"));
        await ShowPieceAsync(sheet.Body,output,"StudioAfter",158);
        var line = IsGameLine(origin) && trip.Destination == StudioArea.Chat;
        if (!valid && !applied)
            sheet.Note(translation
                ? ArtText("译稿已更新或不可用。这份回稿仅供对照，不会改动现稿。",
                    "The draft changed or is unavailable. This result is for comparison only and cannot change the current draft.")
                : ArtText("原位已变化或不可用。仍可查看这份回稿。请重新选择来源。","The source changed or is unavailable. This result is kept. Select a new source."),"StudioConflict");
        if (valid && (!line || await ShowLinePreviewAsync(sheet,origin,output)))
        {
            if (translation)
            {
                sheet.Note(selected
                    ? ArtText("取消关联不会改动译稿。","Unlinking does not change the translation.")
                    : ArtText("填入后可以继续编辑。仅留作备选不会改动译稿。",
                        "Edit before saving. Linking a suggestion leaves the draft unchanged."));
                if (Available(StudioArea.Translation))
                    sheet.Add("StudioAdoptAndFill",ArtText("采用并填入译稿","Use in translation draft"),
                        () => LocateAsync(origin,candidate));
            }
            else sheet.Note(ArtText("选用只关联原位，保留原文、原片和未提交的修改。","Selection links this version here. Original files and drafts stay intact."));
            var action = translation
                ? selected ? ArtText("取消关联","Unlink suggestion") : ArtText("仅留作备选","Link as suggestion only")
                : selected ? ArtText("撤销这次选用","Undo selection") : ArtText("在原位选用这版","Select this version");
            sheet.Add(selected ? "StudioUndo" : "StudioAdopt",action,async () =>
            {
                if (!await StillExistsAsync(origin)) throw MissingSource();
                if (!selected && output.Picture != null) Asset(output.Picture);
                if (line && !selected) await CheckDialogueAsync(origin,output.Text);
                if (selected) book.Undo(id,origin); else book.Adopt(id,origin);
                var protectedDraft = false;
                if (origin.Area == StudioArea.Video && current != null)
                    protectedDraft = await VideoPanel.SaveStudioChoiceAsync(StudioStore,book,origin.Session,current.Id);
                else StudioStore.Save(book);
                if (protectedDraft) ShowBriefNotice(ArtText("已撤下首帧，保留你后来写的内容。可用「换回草稿」取回原稿。",
                    "First frame withdrawn. Your changes are kept. Choose Swap draft to find the original."));
                if (origin.Item!="translation" && !origin.IsWorkNote && !origin.Item.StartsWith("part/",StringComparison.Ordinal))
                    await LocateAsync(origin);
                await ReviewAsync(id);
            });
        }
        if (valid && selected && origin.Area == StudioArea.Translation && origin.Item == "art" &&
            output.Area == StudioArea.Image && output.Picture is { } revised &&
            !string.Equals(revised,origin.Picture,StringComparison.OrdinalIgnoreCase) &&
            book.Trips.FirstOrDefault(t => t.Destination == StudioArea.Translation && t.TargetSession == origin.Session
                && t.Source.Cue == null && t.Source.Picture != null) is { } parent)
        {
            sheet.Add("StudioRelay",ArtText("把选用的修订图带回","Return selected artwork to ") + AreaName(parent.Source.Area) +
                ArtText("对照"," for comparison"),async () =>
            {
                var session = HanhuaPanel.Sessions.SingleOrDefault(s => s.Id == origin.Session);
                if (session == null || !ImageSessionStore.Matches(session.SourcePath,parent.Source.Picture!)) throw MissingSource();
                var linked = new CreativePiece(StudioArea.Translation,origin.Session,"manual/"+id,revised,
                    ArtText("手动选用的修订图","Manually selected artwork"),Picture:revised,VersionLabel:output.VersionLabel);
                await ReturnPieceAsync(parent,linked);
            });
        }
        if (applied) sheet.Note(ArtText("中文副本已写入并核对。原作保留。","Applied and verified in the translated copy."));
        if (selected && line && (valid || applied))
            sheet.Add(applied ? "StudioUndoGame" : "StudioApplyGame",
                applied ? ArtText("撤销中文副本中的改译","Restore translated copy") :
                ArtText("预览写入中文副本…","Preview change to translated copy…"),() => CommitLineAsync(id));
        if (valid && selected && origin.Area == StudioArea.Video && origin.Locator != null &&
            (output.Area == StudioArea.Image || output.Item.StartsWith("translated/",StringComparison.Ordinal) ||
             output.Item.StartsWith("manual/",StringComparison.Ordinal)) &&
            output.Picture is { } hash && JsonSerializer.Deserialize<CreativeShotAnchor>(origin.Locator) is { ShotNumber: > 0 } shot)
        {
            if (VideoPanel.IsBoardPreview(shot))
                sheet.Add("StudioBoardReplace",ArtText($"仅换第 {shot.ShotNumber} 镜，另存静帧预演",$"Replace panel {shot.ShotNumber} in a new still preview"),
                    () => ReplaceBoardAsync(origin,output,shot,id));
            else sheet.Add("StudioRetake",ArtText($"用作第 {shot.ShotNumber} 镜重拍首帧",$"Prepare shot {shot.ShotNumber} retake"),async () =>
            {
                await LocateAsync(origin);
                if (!await VideoPanel.PrepareCreativeShotRetakeAsync(shot,Asset(hash),hash,id,CancellationToken.None)) throw MissingSource();
            });
        }
        if (valid && origin.Area == StudioArea.Video && output.Cue != null && output.Area == StudioArea.Translation)
            sheet.Add("StudioSubtitles",selected ? ArtText("预览字幕与另存","Preview subtitles and export") :
                ArtText("预览并另存这份未选用的回稿","Preview and export this unselected return"),
                () => RenderSubtitleAsync(origin,output,workId:trip.WorkId));
        if (valid) sheet.Add("StudioBack",ArtText("回原位","Open source"),() => LocateAsync(origin));
        if (Available(output.Area))
        {
            var actual = output.Item.StartsWith("manual/",StringComparison.Ordinal)
                ? book.Returns.FirstOrDefault(r => "manual/" + r.Id == output.Item)?.Output : output;
            if (actual != null)
                sheet.Add("StudioOpenResult",ArtText("打开这版继续","Continue with result"),() => LocateAsync(actual));
        }
        if (output.Picture != null && Available(StudioArea.Video) && output.Area == StudioArea.Image)
            sheet.Add("StudioAnimate",ArtText("带到视频","Use for video"),() => ComposeTripAsync(output,StudioArea.Video,trip.WorkId));
        if (Available(output.Area)) sheet.Add("StudioKeepResult",ArtText("留作作品资料","Save to work"),() => KeepPieceAsync(output,workId:trip.WorkId));
        await sheet.ShowAsync();
    }
}
