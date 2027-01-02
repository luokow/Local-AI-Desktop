using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using System.Text.Json;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private async Task ComposeTripAsync(CreativePiece piece, StudioArea target, string? workId = null,
        CreativePick? chosen = null,CreativeTrip? replay=null)
    {
        if (!Available(target)) throw MissingSource();
        var book = StudioStore.Load();
        var sheet = new StackPanel { Spacing = 8 };
        var isShot = piece.Area == StudioArea.Video && piece.Locator != null;
        var subtitles = isShot && target == StudioArea.Translation;
        await ShowPieceAsync(sheet, subtitles ? piece with { Cue = null, Text = "" } : piece,"StudioSend");
        if (isShot) EnsureVideoPanel();
        var cues = subtitles ? VideoPanel.StudioCaptions(piece) : [];

        var cueIndex = Math.Max(0,Array.FindIndex(cues,c => c.Start == piece.Cue?.Start && c.Text == piece.Cue?.Text));
        var cuePicker = ImageChoice(ArtText("选一条已有字幕","Select an existing subtitle"),"StudioCue",
            cues.Select((c,i)=>(i.ToString(),$"{c.Start:0.###}–{c.End:0.###} s · {StudioExcerpt(c.Text,20)}")),cueIndex.ToString());
        var captionSource = TranslationField("StudioCueSource",ArtText("没有已存字幕，填写本次原文","No saved caption. Enter the source text."));
        var captionDetails = new StackPanel { Spacing=6 };
        if (subtitles)
        {
            if (cues.Length > 0)
            {
                var detail = ArtNote(cues[cueIndex].Text,"StudioCaptionOriginal");
                if (cues.Length > 1)
                {
                    captionDetails.Children.Add(cuePicker);
                    cuePicker.SelectionChanged += (_,_) => { if (cuePicker.SelectedIndex >= 0) detail.Text = cues[cuePicker.SelectedIndex].Text; };
                }
                else captionDetails.Children.Add(ArtNote(ArtText("已有字幕","Existing subtitle") + $"  ·  {cues[0].Start:0.###}–{cues[0].End:0.###} s"));
                captionDetails.Children.Add(detail);
            }
            else
            {
                if (piece.Cue is { } interval) captionDetails.Children.Add(ArtNote(ArtText("拟写字幕","Draft a caption") + $"  ·  {interval.Start:0.###}–{interval.End:0.###} s"));
                if (piece.Item.Contains("/caption/",StringComparison.Ordinal)) captionSource.Text=piece.Cue?.Text ?? piece.Text;
                captionDetails.Children.Add(captionSource);
            }
            sheet.Children.Add(captionDetails);
        }
        var frameText = ChatCheck("StudioFrameText",ArtText("改为汉化画面里的文字","Translate lettering in the frame instead"),false);
        if (isShot && target == StudioArea.Translation) sheet.Children.Add(frameText);
        var include = ChatCheck("StudioIncludeFrame", ArtText("同时取出这一帧","Include this frame"), target == StudioArea.Image);
        if (isShot && target != StudioArea.Image) sheet.Children.Add(include);
        var sourceWork = book.Trips.FirstOrDefault(t => t.Destination == piece.Area && t.TargetSession == piece.Session)?.WorkId;
        var work = WorkSelector(book,"StudioSendWork",workId ?? sourceWork);
        var roster = new StackPanel { Spacing = 4 };
        var choices = new List<(CreativeItem Item,CheckBox Check,ComboBox? Version)>();
        void Rebuild()
        {
            choices.Clear();
            roster.Children.Clear();
            if (book.Works.FirstOrDefault(w => w.Id == ChoiceKey(work)) is not { } current) return;
            if (current.Items.Count == 0)
                roster.Children.Add(ArtNote(ArtText("只关联这部作品，尚无资料。","Link this work. No saved materials yet.")));
            foreach (var entry in current.Items)
            {
                var pick = entry.Latest;
                var owner = current.Items.FirstOrDefault(i => i.Id == pick.PersonId);
                var label = KindName(pick.Kind) + " · " + (owner == null ? "" : owner.Latest.Name + " / ") + StudioExcerpt(pick.Name,31);
                string Distinguish(CreativePick item) => EntrySuffix(current,item);
                var initial=chosen?.Id==pick.Id ? chosen : replay?.Picks.FirstOrDefault(p=>p.Id==pick.Id);
                var box = ChatCheck("StudioTake"+pick.Id,label+Distinguish(pick),initial!=null);
                ComboBox? version = null;
                if (entry.Versions.Count > 1)
                {
                    version = ImageChoice(ArtText("版本","Version"),"StudioVersion"+pick.Id,
                        entry.Versions.AsEnumerable().Reverse().Select(x => (x.Revision.ToString(), $"v{x.Revision} · {StudioExcerpt(x.Name,16)}")),
                        (initial ?? pick).Revision.ToString());
                    var v = version;
                    v.SelectionChanged += (_,_) => box.IsChecked = true;
                    var row = new StackPanel { Spacing=3 };
                    void ShowVersion()
                    {
                        if (row.Children.Count > 0 && row.Children[0] is Grid previous)
                            previous.Children.Remove(box);
                        row.Children.Clear();
                        var revision = entry.Versions.Single(x => x.Revision.ToString() == ChoiceKey(v));
                        var ownerName = current.Items.SingleOrDefault(i => i.Id == revision.PersonId)?.Latest.Name;
                        box.Content = KindName(revision.Kind) + " · " + (ownerName == null ? "" : ownerName + " / ") + revision.Name+Distinguish(revision);
                        row.Children.Add(PictureRow(box,revision.Source.Picture));
                    }
                    ShowVersion();
                    v.SelectionChanged += (_,_) => { if (v.SelectedIndex >= 0) ShowVersion(); };
                    roster.Children.Add(row);
                    roster.Children.Add(v);
                }
                else roster.Children.Add(PictureRow(box,pick.Source.Picture));
                choices.Add((entry,box,version));
            }
            void PairNames()
            {
                CreativePick Current((CreativeItem Item,CheckBox Check,ComboBox? Version) row)
                    => row.Version?.SelectedIndex >= 0 ? row.Item.Versions.Single(x => x.Revision.ToString() == ChoiceKey(row.Version)) : row.Item.Latest;
                var people = choices.Select(Current).Where(p => p.Kind == StudioKind.Person).ToDictionary(p => p.Id);
                foreach (var row in choices)
                {
                    var look = Current(row);
                    if (look.PersonId != null && people.TryGetValue(look.PersonId,out var person))
                        row.Check.Content = KindName(look.Kind) + " · " + person.Name +
                            EntrySuffix(current,person) + " / " + look.Name;
                }
            }
            foreach (var row in choices)
                if (row.Version != null) row.Version.SelectionChanged += (_,_) => PairNames();
            PairNames();
        }
        if (book.Works.Count > 0)
        {
            sheet.Children.Add(work);
            sheet.Children.Add(roster);
            work.SelectionChanged += (_,_) => Rebuild();
            Rebuild();
        }
        var language = ImageField("StudioLanguage",ArtText("目标语言","Target language"));
        language.Text = replay?.Language is { Length:>0 } savedLanguage ? savedLanguage : ArtText("简体中文","English");
        if (target == StudioArea.Translation && piece.Picture == null) sheet.Children.Add(language);
        if (isShot && target == StudioArea.Translation)
        {
            void SetPurpose()
            {
                language.Visibility = include.Visibility = captionDetails.Visibility = frameText.IsChecked == true ? Visibility.Collapsed : Visibility.Visible;
            }
            frameText.Checked += (_,_) => SetPurpose();
            frameText.Unchecked += (_,_) => SetPurpose();
        }
        var instruction = ImageField("StudioInstruction",target switch
        {
            StudioArea.Image when piece.Area == StudioArea.Translation && piece.Item == "art" => ArtText("要排的译文（可选）","Translated lettering (optional)"),
            StudioArea.Image => ArtText("本次画面要求（可选）","Image direction (optional)"),
            StudioArea.Video => ArtText("动作与运镜（可选）","Motion and camera (optional)"),
            StudioArea.Chat => ArtText("想讨论什么","What would you like to discuss?"),
            _ => ArtText("称呼、语气或术语要求（可选）","Terms or tone (optional)")
        });
        instruction.AcceptsReturn = true;
        instruction.TextWrapping = TextWrapping.Wrap;
        instruction.MaxHeight = 136;
        if (target == StudioArea.Chat)
            instruction.Text = piece.Area == StudioArea.Translation
                ? piece.Picture != null && string.IsNullOrWhiteSpace(piece.Text)
                    ? ArtText("讨论画面里文字的译法。","Discuss the wording in this image.")
                    : ArtText("结合所选上下文讨论译法。保留所有控制符，最后单独列出译文。","Discuss this translation in context. Preserve control codes and give the translated line separately.")
                : piece.Picture != null ? ArtText("看图写一小段故事。","Write a short scene based on this picture.")
                : ArtText("这段剧情还可以怎么走？","What could happen next?");
        if (replay!=null) instruction.Text=replay.Instruction;
        if (!(target == StudioArea.Video && piece.Cue != null)) sheet.Children.Add(instruction);
        if (target == StudioArea.Translation && (piece.Picture != null || isShot))
        {
            var note = ArtNote(ArtText("图片汉化只接收原图。选用的资料和要求保存在往返记录中，供手工对照。",
                "Image translation receives the original only. Notes and materials stay with the transfer for review."));
            if (isShot)
            {
                note.Visibility = Visibility.Collapsed;
                frameText.Checked += (_,_) => note.Visibility = Visibility.Visible;
                frameText.Unchecked += (_,_) => note.Visibility = Visibility.Collapsed;
            }
            sheet.Children.Add(note);
        }
        if (target == StudioArea.Video && piece.Cue == null)
        {
            EnsureVideoPanel();
            var limit = VideoPanel.StudioPictureLimit;
            sheet.Children.Add(ArtNote(piece.Picture != null
                ? ArtText("原图用作视频首帧。另选的资料图只作对照，使用名称与文字。","Original as first frame. Additional pictures stay in the record; only their descriptions go into the script.")
                : limit > 0 ? ArtText($"资料图作为参考图输入，当前模型最多 {limit} 张。",$"Selected images become video references, up to {limit}.")
                : ArtText("本模型不接收参考图。图片留作对照，只使用名称与文字。","This profile cannot take references. Pictures stay in the record; descriptions go into the script.")));
        }
        var hint = ArtNote(ArtText("只新建草稿，不自动运行。结果回到 ","Create a separate draft. No automatic run. Return to ") + Where(piece),"StudioSendHint");
        sheet.Children.Add(hint);
        var ask = ArtDialog("StudioSend", ArtText("带到","Send to ") + AreaName(target),sheet,
            isShot && target == StudioArea.Image ? ArtText("取帧修改","Extract frame") : ArtText("新建草稿","Create draft"));
        CreativePick[] Selected() => choices.Where(c => c.Check.IsChecked == true).Select(c => c.Version == null
            ? c.Item.Latest : c.Item.Versions.Single(v => v.Revision.ToString() == ChoiceKey(c.Version))).ToArray();
        ask.PrimaryButtonClick += (_,e) =>
        {
            var materials = Selected();
            if (target == StudioArea.Image && materials.Where(m => m.Kind == StudioKind.Outfit && m.PersonId != null)
                .GroupBy(m => m.PersonId).Any(g => g.Count() > 1))
            {
                hint.Text = ArtText("同一人本次请选择一套造型，其他造型可留给下一张。","Choose one outfit per person for this image.");
                e.Cancel = true;
                return;
            }
            if (subtitles && frameText.IsChecked != true && cues.Length == 0 && string.IsNullOrWhiteSpace(captionSource.Text))
            {
                hint.Text = ArtText("请填写这段字幕的原文，或选择翻译画面文字。","Enter the caption or choose frame lettering.");
                e.Cancel = true;
            }
            if (language.Visibility == Visibility.Visible && target == StudioArea.Translation && piece.Picture == null && string.IsNullOrWhiteSpace(language.Text))
            {
                e.Cancel = true;
                hint.Text = ArtText("请填写目标语言。","Choose the target language.");
            }
        };
        // Keep a hand-edited instruction and the exact checked revisions together.
        // A retry always starts from the original piece, before adding a cue or frame.
        (string,string,string,string,int,bool?,bool?) Fields() => (ChoiceKey(work),instruction.Text,language.Text,
            captionSource.Text,cuePicker.SelectedIndex,include.IsChecked,frameText.IsChecked);
        var initialFields = Fields();
        var originalPicks = Selected();
        var original = piece;
        while (true)
        {
            piece = original;
            if (await ask.ShowAsync() != ContentDialogResult.Primary) return;
            if (!await StillExistsAsync(piece)) throw MissingSource();
            if (subtitles && frameText.IsChecked != true)
            {
                var shot = JsonSerializer.Deserialize<CreativeShotAnchor>(piece.Locator!)!;
                var active = cues.Length == 0 ? null : cues[cuePicker.SelectedIndex];
                var text = active?.Text ?? captionSource.Text;
                var interval = active != null ? new CreativeTiming(active.Start,active.End,text) :
                    piece.Cue is { } length ? length with { Text = text } : null;
                var linked = active == null ? shot with { SubtitleCue = null } : VideoPanel.StudioCueAnchor(shot,active);
                piece = piece with { Item = piece.Item.Split("/caption/",StringSplitOptions.None)[0] + "/caption/" + CreativePiece.Digest(JsonSerializer.Serialize(interval)),
                    Text=text,Cue=interval,Locator=JsonSerializer.Serialize(linked),
                    VersionLabel=piece.VersionLabel + (active == null ? ArtText(" · 新拟字幕"," · New caption") : ArtText(" · 已有字幕"," · Existing caption")) };
            }
            if (isShot && (include.IsChecked == true || frameText.IsChecked == true || target == StudioArea.Image))
            {
                var anchor = JsonSerializer.Deserialize<CreativeShotAnchor>(piece.Locator!)!;
                var frame = await VideoPanel.CaptureCreativeShotAsync(anchor, CancellationToken.None) ?? throw MissingSource();
                try
                {
                    var png = await File.ReadAllBytesAsync(frame.FramePath);
                    var hash = StudioPictures.KeepAsset(png);
                    if (!hash.Equals(frame.FrameSha256,StringComparison.OrdinalIgnoreCase)) throw MissingSource();
                    piece = frameText.IsChecked == true ? piece with { Picture = hash, Cue = null, Text = "" }
                        : piece with { Picture = hash };
                }
                finally { File.Delete(frame.FramePath); }
            }
            var picks = Selected();
            var id = ChoiceKey(work);
            try
            {
                await DeliverAsync(book,piece,target,id.Length == 0 ? null : id,picks,
                    target == StudioArea.Translation && (piece.Cue != null || piece.Picture == null) ? language.Text.Trim() : "",instruction.Text);
                return;
            }
            catch (StudioTransferSaveException error) when (ReferenceEquals(error.Work,book) &&
                (Fields() != initialFields || !picks.SequenceEqual(originalPicks)))
            {
                ask.Title = ArtText("未保存，已保留本次选择","Not saved. Your selections are still here.");
                hint.Text = error.Message;
            }
        }
    }

    // A new translation may itself open a second transfer. Only the form whose
    // own save failed can be retried, never its already committed parent.
    private sealed class StudioTransferSaveException(CreativeStudio work, Exception error) : IOException(error.Message,error)
    {
        public CreativeStudio Work { get; } = work;
    }

    private IReadOnlyList<CreativeFact> StudioMemory(CreativeStudio book, CreativePiece source, string? workId, string instruction)
    {
        if (source.Area != StudioArea.Chat || source.Passage is not { } passage
            || _sessions.Find(passage.SessionId) is not { } owner) return [];
        if (workId != null && !book.Works.Any(w => w.Id == workId && w.Items.Any(i =>
            i.Versions.Any(v => v.Source.Matches(source)))) && !book.Trips.Any(t => t.WorkId == workId &&
                (t.Source.Matches(source) || t.Destination == StudioArea.Chat && t.TargetSession == owner.Id))) return [];
        return CreativeInput.FromAnswer(owner,passage,source.Text,instruction);
    }

    private static string CarriedText(CreativePiece source, CreativePick[] picks, string instruction)
        => StudioImageDraft.Carry(source,picks,instruction,KindName);

    private string Asset(string hash)
    {
        var path = StudioPictures.AssetPath(hash);
        if (!ImageSessionStore.Matches(path,hash)) throw MissingSource();
        return path;
    }

    // Attachment permission is not proof of a successful vision request. If it is off,
    // let the author choose exactly which written information may replace the image.
    private async Task<bool> TextOnlyAsync(CreativePiece source, CreativePick[] picks, string request, Action<string> save)
    {
        var context = CarriedText(source,picks,"");
        var prompt = source.Area == StudioArea.Image ? _images?.Sessions.FirstOrDefault(s =>
            s.Id == source.Item && source.MatchesPictureVersion(s.PictureHash) && s.Result != null)?.Prompt : null;
        var panel = new StackPanel { Spacing = 7 };
        panel.Children.Add(ArtNote(ArtText("对话未启用图片附件。图片留在往返记录里，对话只收到下面的文字。",
            "Image attachments are disabled. Pictures stay in the transfer. Only the text below goes into Chat.")));
        var intent = ChatCheck("StudioIncludeIntent",ArtText("带上创作描述（不代表实际画面）","Include creative intent (not image analysis)"),false);
        if (!string.IsNullOrWhiteSpace(prompt))
        {
            panel.Children.Add(intent);
            panel.Children.Add(ArtNote(prompt,"StudioIntent"));
        }
        var description = TranslationField("StudioDescribe",ArtText("补充画面或原文","Describe the scene or supply the original text"));
        panel.Children.Add(description);
        if (request == ArtText("看图写一小段故事。","Write a short scene based on this picture."))
            request = ArtText("根据这些文字写一小段故事。","Write a short scene from these notes.");
        else if (request == ArtText("讨论画面里文字的译法。","Discuss the wording in this image."))
            request = ArtText("讨论下列原文的译法。","Discuss the wording of this text.");
        var preview = ArtNote("","StudioActualText");
        preview.IsTextSelectionEnabled = true;
        panel.Children.Add(ArtNote(ArtText("对话将收到","Chat will receive")));
        panel.Children.Add(preview);
        var dialog = ArtDialog("StudioTextOnly",ArtText("仅用文字讨论","Continue with text only"),panel,ArtText("仅用文字","Use text only"));
        string instruction = "";
        void Update()
        {
            var supplied = description.Text.Trim();
            var lifted = intent.IsChecked == true && !string.IsNullOrWhiteSpace(prompt)
                ? ArtText("创作意图（非画面识别）  ","Creative intent (not image analysis)  ") + prompt : "";
            instruction = string.Join("\n",new[]{ lifted,supplied,request }.Where(s=>!string.IsNullOrWhiteSpace(s)));
            preview.Text = CarriedText(source,picks,instruction);
            dialog.IsPrimaryButtonEnabled = context.Length + supplied.Length + lifted.Length > 0;
        }
        intent.Checked += (_,_) => Update();
        intent.Unchecked += (_,_) => Update();
        description.TextChanged += (_,_) => Update();
        Update();
        var warning = ArtNote("","StudioTextSaveWarning");
        warning.Visibility = Visibility.Collapsed;
        panel.Children.Add(warning);
        while (await dialog.ShowAsync() == ContentDialogResult.Primary)
        {
            if (!await StillExistsAsync(source)) throw MissingSource();
            try { save(instruction); return true; }
            catch (StudioTransferSaveException error)
            {
                dialog.Title = ArtText("未保存，已保留补充文字","Not saved. Your notes are still here.");
                warning.Text = error.Message;
                warning.Visibility = Visibility.Visible;
            }
        }
        return false;
    }

    private async Task DeliverAsync(CreativeStudio book, CreativePiece piece, StudioArea target,
        string? workId, CreativePick[] picks, string language, string instruction)
    {
        if (_disposed || !Available(target)) throw MissingSource();
        var pictures = new[] {piece.Picture}.Concat(picks.Select(p => p.Source.Picture)).OfType<string>()
            .Distinct().ToArray();
        var files = pictures.Select(Asset).ToArray();
        var facts = target is StudioArea.Image or StudioArea.Video ? StudioMemory(book,piece,workId,instruction) : [];
        // Keep the original trip and its material bindings unchanged. Add only
        // applicable context to the visible draft, before the user's directions.
        var carried = CreativeInput.WithContext(piece, facts, picks, instruction);
        var illustration = target == StudioArea.Image ? StudioImageDraft.Create(carried,picks,instruction) : null;
        var text = illustration?.Text ?? CarriedText(carried,picks,instruction);
        CreativeTrip? trip = null;
        TranslationDraft? translation = null;
        void Commit(string address, Action? saveTarget)
        {
            var link = book.Send(piece,target,address,workId,picks.Select(p => p.Id).ToArray(),
                language,instruction,picks.ToDictionary(p => p.Id,p => p.Revision));
            try { StudioStore.Save(book,saveTarget); }
            catch (Exception error)
            {
                book.Trips.Remove(link);
                if (translation != null) book.Translations.Remove(translation);
                throw new StudioTransferSaveException(book,error);
            }
            trip = link;
        }
        string? linkedImage = null;
        switch (target)
        {
            case StudioArea.Chat:
                void SaveChat(string carried, string[] attachments)
                {
                    if (_shared.SessionStore is not { } store)
                        throw new StudioTransferSaveException(book, new IOException(ArtText(
                            "对话历史尚未读入，未转入这份稿。请在历史恢复后重新发送。",
                            "Chat history is unavailable. Nothing was sent. Restore the history and send again.")));
                    var previousArea = SelectedWorkspace;
                    ModeSelector.SelectedItem = ChatModeItem;
                    if (SelectedWorkspace != ChatModeItem) throw MissingSource();
                    var previousChat = _sessions.Active.Id;
                    var chat = _sessions.CreateAndActivate(CaptureIntoSession);
                    chat.DraftInput = carried;
                    chat.DraftAttachmentPaths = [..attachments];
                    chat.Title = StudioExcerpt(piece.Caption,28) + " · " + AreaName(piece.Area);
                    try { Commit(chat.Id,() => store.Save(_sessions)); }
                    catch
                    {
                        // The composer still holds the previous chat, not the staged transfer.
                        _sessions.TryDeleteActive(static _ => { },out _);
                        if (_sessions.Temporary?.Id == previousChat) _sessions.OpenTemporary(static _ => { });
                        else _sessions.TryActivate(previousChat,static _ => { },out _);
                        if (previousArea != null) ModeSelector.SelectedItem = previousArea;
                        throw;
                    }
                    ApplySessionToUi(chat);
                    RefreshSessionPicker();
                    RefreshComposerBusyState();
                }
                if (files.Length > 0 && !CurrentAttachmentPolicy().AllowImage)
                {
                    if (!await TextOnlyAsync(piece,picks,instruction,approved =>
                    {
                        instruction = approved;
                        SaveChat(CarriedText(piece,picks,approved),[]);
                    })) return;
                }
                else SaveChat(text,files);
                break;
            case StudioArea.Image:
                if (!LoadImages(out var problem)) throw new InvalidDataException(problem);
                var materials = illustration!.Materials;
                ImageSession image;
                void SaveIllustration(ImageSession added, Action save) => Commit(added.Frame,save);
                if (piece.Picture != null)
                {
                    var origin = piece.Area == StudioArea.Video ? ImageOrigin.Frame : ImageOrigin.Artwork;
                    image = await SaveLocalPictureAsync(await File.ReadAllBytesAsync(Asset(piece.Picture)),origin,
                        LocalOrigin(origin) + " · " + piece.Caption,materials:materials,studioDraft:text,commit:SaveIllustration);
                }
                else
                {
                    image = new ImageSession { Id = Guid.NewGuid().ToString("N"),Draft = text,
                        DraftSettings = _images!.Preferences, ChatSource = piece.Passage, FromWorkspace = true,
                        DraftPlan = new() { Materials = materials } };
                    var previous = _images.ActiveId;
                    _images.Sessions.Insert(0,image);
                    _images.Select(image.Id);
                    SaveNewImage(image,previous,SaveIllustration);
                }
                linkedImage = image.Id;
                break;
            case StudioArea.Video:
                EnsureVideoPanel();
                if (piece.Picture != null && piece.Cue == null)
                    VideoPanel.CreateFirstFrameDraft(Asset(piece.Picture),piece.Picture,piece.Caption,text,Commit);
                else if (files.Length > 0 && VideoPanel.StudioPictureLimit > 0 && piece.Cue == null)
                    VideoPanel.NewStudioScript(text,null,files.Zip(pictures).ToArray(),piece.Passage,Commit);
                else if (piece.Passage != null) VideoPanel.CreateChatDraft(piece.Passage,text,Commit);
                else VideoPanel.NewStudioScript(text,piece.Cue,commit:Commit);
                break;
            case StudioArea.Translation:
                EnsureHanhuaPanel();
                if (piece.Picture != null && piece.Cue == null)
                {
                    var folder = Directory.CreateDirectory(Path.Combine(_shared.Paths!.LocalChatRoot,"data","creative-inputs",Guid.NewGuid().ToString("N")));
                    var title = string.Concat(StudioExcerpt(piece.Caption,24).Select(c => Path.GetInvalidFileNameChars().Contains(c) ? '_' : c));
                    var picture = Path.Combine(folder.FullName,ArtText("原画 · ","Original - ") + title + ".png");
                    try
                    {
                        File.Copy(Asset(piece.Picture),picture);
                        HanhuaPanel.CreateStudioImage(picture,Commit);
                    }
                    catch when (trip == null)
                    {
                        // Only this attempt owns the new folder. A later UI error
                        // must leave an already committed draft's input in place.
                        File.Delete(picture);
                        Directory.Delete(folder.FullName);
                        throw;
                    }
                }
                else
                {
                    translation = new(Guid.NewGuid().ToString("N"),piece,language,"",DateTimeOffset.UtcNow);
                    book.Translations.Insert(0,translation);
                    Commit(translation.Id,null);
                }
                break;
        }
        if (trip == null) throw MissingSource();
        if (linkedImage != null) OpenImages(linkedImage);
        if (target == StudioArea.Video) { ModeSelector.SelectedItem = VideoModeItem; RefreshVideoSessionPicker(); }
        if (target == StudioArea.Translation) { ModeSelector.SelectedItem = HanhuaModeItem; RefreshHanhuaSessionPicker(); }
        if (translation != null) await EditTranslationAsync(translation.Id);
        else if (target == StudioArea.Video && piece.Cue != null) await SubtitleAsync(trip);
        else
        {
            var notice = ArtText("已带入草稿，未运行 · 通过「作品」返回 ","Draft ready. Use Works to return to ") + Where(piece);
            if (target == StudioArea.Image) SetImageStatus(notice);
            if (target == StudioArea.Video) VideoPanel.ShowWorkspaceNotice(notice);
            if (target == StudioArea.Chat) ShowBriefNotice(notice);
        }
    }

    private Action<string, Action> DirectTransfer(CreativePiece piece, StudioArea target)
        => (address,save) =>
        {
            var book = StudioStore.Load();
            var parent = book.Trips.FirstOrDefault(t => t.TargetSession == piece.Session && t.Destination == piece.Area);
            book.Send(piece,target,address,parent?.WorkId);
            StudioStore.Save(book,save);
        };
}
