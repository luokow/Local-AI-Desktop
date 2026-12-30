using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private async Task ChooseBoardAsync(IEnumerable<ImageSession> candidates, string? workId, bool fromWork=false)
    {
        var images = candidates.Where(x=>x.State == ImageState.Completed).DistinctBy(x=>x.Id).ToArray();
        if (images.Length < 2) throw MissingSource();
        var body = new StackPanel { Spacing = 8 };
        var book = StudioStore.Load();
        var work = WorkSelector(book,"StudioBoardWork",workId);
        work.IsEnabled = !fromWork;
        body.Children.Add(work);
        var note = ArtNote(fromWork
            ? ArtText("选至少两张作品里的图。下一步可调顺序、写动作。","Choose at least two pictures from this work. Reorder and add action next.")
            : ArtText("按画组顺序选至少两张。下一步可调顺序、写动作。","Select at least two frames. Reorder and add action next."),"StudioBoardHint");
        body.Children.Add(note);
        var entries = new List<(CheckBox Check,ImageSession Image)>();
        foreach (var image in images)
        {
            var number = entries.Count + 1;
            var label = Identify(new TextBlock { TextWrapping=TextWrapping.Wrap },"StudioBoardName"+image.Id);
            var check = ChatCheck("StudioBoardPick"+image.Id,label,false,true);
            check.HorizontalContentAlignment=HorizontalAlignment.Stretch;
            check.MinWidth=0;
            void RefreshLabel()
            {
                var selectedWork = fromWork ? workId : ChoiceKey(work);
                var name = book.BoardPictureName(selectedWork,image.Frame,image.Id,image.PictureHash) ?? image.Title;
                label.Text = (check.IsEnabled ? "" : ArtText("原图不可用 · ","Missing original · ")) +
                    $"{number}   " + StudioExcerpt(name,28);
                Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(check,label.Text);
            }
            RefreshLabel();
            if (!fromWork) work.SelectionChanged += (_,_) => RefreshLabel();
            entries.Add((check,image));
            var picture = Identify(new Image { Width=80,Height=64,Stretch=Microsoft.UI.Xaml.Media.Stretch.Uniform },"StudioBoardPicture"+image.Id);
            picture.Loaded += async (_,_) =>
            {
                try { picture.Source = await ReadArtAsync(StudioPictures.Output(image.Id),image.PictureHash!,160); }
                catch (Exception) { check.IsEnabled=false; check.IsChecked=false; RefreshLabel(); }
            };
            var row = new Grid { ColumnSpacing=8 };
            row.ColumnDefinitions.Add(new() { Width=GridLength.Auto });
            row.ColumnDefinitions.Add(new());
            Grid.SetColumn(check,1);
            row.Children.Add(picture);
            row.Children.Add(check);
            body.Children.Add(row);
        }
        var pick = ArtDialog("BoardPick",fromWork ? ArtText("从作品排分镜","Storyboard from this work") :
            ArtText("从画组排分镜","Storyboard from images"),body,ArtText("逐镜确认","Review shots"));
        pick.PrimaryButtonClick += (_,e) =>
        {
            e.Cancel = entries.Count(r=>r.Check.IsChecked == true) < 2;
            if (e.Cancel) { note.Text=ArtText("还需要至少两张已完成的图。","Select two or more completed pictures."); note.StartBringIntoView(); }
        };
        if (await pick.ShowAsync() != ContentDialogResult.Primary) return;
        var selected = entries.Where(r=>r.Check.IsChecked==true).Select(r=>PicturePiece(r.Image)).ToArray();
        await EditBoardAsync(selected,fromWork ? workId : ChoiceKey(work) is { Length:>0 } id ? id : null);
    }

    private sealed class BoardEntry(CreativePiece piece,int seconds)
    {
        public CreativePiece Piece { get; } = piece;
        public string Action { get; set; } = "";
        public string Seconds { get; set; } = seconds.ToString();
    }

    private async Task EditBoardAsync(CreativePiece[] images,string? workId,VideoStoryboardDraft? initial = null)
    {
        EnsureVideoPanel();
        var caps = VideoPanel.BoardCaps;
        var names = workId == null ? null : StudioStore.Load();
        var rows = images.Select((p,i) => new BoardEntry(p,initial?.Shots[i].Seconds ?? caps?.MinimumDurationSeconds ?? 5)
        { Action=initial?.Shots[i].Action ?? "" }).ToList();
        var body = new StackPanel { Spacing=8 };
        var note = ArtNote(ArtText("每镜从指定图起拍。拍摄稿需要另点生成。静帧预演只按时长展示图片，不会生成动作。",
            "Each shot starts on its own image. A shooting draft waits for Generate. A still preview holds the pictures without generating motion."),"StudioBoardStatus");
        body.Children.Add(note);
        var cards = new StackPanel { Spacing=12 };
        body.Children.Add(cards);
        void Show(int focus = -1)
        {
            cards.Children.Clear();
            foreach (var row in rows)
            {
                var i = rows.IndexOf(row);
                var number = i+1;
                void Move(int change)
                {
                    var at = rows.IndexOf(row);
                    if (at < 0 || at+change < 0 || at+change >= rows.Count) return;
                    (rows[at],rows[at+change]) = (rows[at+change],rows[at]);
                    Show(at+change);
                }
                var up = ArtCommand("StudioBoardUp"+number,ArtText("上移","Move up"),()=>Move(-1));
                var down = ArtCommand("StudioBoardDown"+number,ArtText("下移","Move down"),()=>Move(1));
                up.IsEnabled = i > 0;
                down.IsEnabled = number < rows.Count;
                var piece = row.Piece;
                var title = piece.Area==StudioArea.Image && piece.MatchesPictureVersion(piece.Picture)
                    ? names?.BoardPictureName(workId,piece.Session,piece.Item,piece.Picture) : null;
                var label = ArtNote(string.Join("   ·   ",new[] { ArtText($"第 {number} 镜",$"Shot {number}"),
                    piece.VersionLabel,StudioExcerpt(title ?? piece.Caption,28) }.Where(s=>!string.IsNullOrWhiteSpace(s))),
                    "StudioBoardFrame"+number);
                var action = ImageField("StudioBoardAction"+number,ArtText("动作与运镜","Action and camera"));
                action.AcceptsReturn = true;
                action.TextWrapping = TextWrapping.Wrap;
                action.MaxHeight = 128;
                action.Text = row.Action;
                action.TextChanged += (_,_) => row.Action = action.Text;
                var seconds = ImageField("StudioBoardSeconds"+number, ArtText("时长（秒）","Seconds"));
                seconds.Text = row.Seconds;
                seconds.TextChanged += (_,_) => row.Seconds = seconds.Text;
                var item = new StackPanel { Spacing=4,Children={
                    PictureRow(label,row.Piece.Picture),action,ArtPair(seconds,ArtPair(up,down)) } };
                cards.Children.Add(item);
                if (i == focus) DispatcherQueue.TryEnqueue(()=> { if (item.IsLoaded) item.StartBringIntoView(); });
            }
        }
        Show();
        var dialog = ArtDialog("StudioBoard",ArtText("逐镜确认","Review each shot"),body,ArtText("新建拍摄稿","Shooting draft"));
        dialog.IsPrimaryButtonEnabled = VideoPanel.CanFilmBoard;
        if (caps != null) body.Children.Add(ArtNote(ArtText(
            $"当前模型每镜 {caps.MinimumDurationSeconds}–{caps.MaximumDurationSeconds} 秒。静帧预演可单独设为 1–300 秒。",
            $"The model accepts {caps.MinimumDurationSeconds}–{caps.MaximumDurationSeconds} s per shot. Still previews accept 1–300 s.")));
        var reviewText = ArtText("每镜暂停，确认后再拍下一镜","Pause after each shot for review");
        var reviewLabel = ArtNote(reviewText);
        reviewLabel.IsTextSelectionEnabled=false;
        var reviewShots = ChatCheck("StudioReviewShots",reviewLabel,initial?.ReviewEachShot == true,true);
        reviewShots.MinWidth=0;
        reviewShots.HorizontalContentAlignment=HorizontalAlignment.Stretch;
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(reviewShots,reviewText);
        (VideoStoryboardDraft Draft, CreativePiece[] Sources, bool Preview)? confirmed = null;
        bool Confirm(bool preview)
        {
            var shots = new List<VideoStoryboardShot>();
            foreach (var r in rows)
            {
                if (string.IsNullOrWhiteSpace(r.Action) || !int.TryParse(r.Seconds,out var sec) || sec < 1 || sec > 300 ||
                    !preview && (caps == null || sec < caps.MinimumDurationSeconds || sec > caps.MaximumDurationSeconds))
                {
                    note.Text = ArtText($"请核对第 {shots.Count+1} 镜的动作和时长，秒数须为整数。",
                        $"Check shot {shots.Count+1}. Enter an action and whole seconds.");
                    note.StartBringIntoView();
                    return false;
                }
                var p = r.Piece;
                shots.Add(new(r.Action,sec,OpeningFrame:VideoOpeningFrame.FromReturn(Asset(p.Picture!),p)));
            }
            var draft = new VideoStoryboardDraft(shots.ToArray()) { ReviewEachShot = !preview && reviewShots.IsChecked == true };
            if (!preview && draft.ToStory(caps!,UiLanguage.IsEnglish) is not { Error:VideoEditReason.None })
            {
                note.Text=ArtText("无法按这些动作解析分镜。请核对每镜动作和分镜编号。","Could not parse these shots. Review actions and numbering.");
                note.StartBringIntoView();
                return false;
            }
            confirmed = (draft,rows.Select(r=>r.Piece).ToArray(),preview);
            return true;
        }
        var render = ArtCommand("StudioBoardPreview",ArtText("制作静帧预演","Render still preview"),() =>
        {
            if (!Confirm(true)) return;
            dialog.Hide();
        });
        var actions = new Grid { ColumnSpacing=10,Margin=new Thickness(0,8,0,0) };
        actions.ColumnDefinitions.Add(new());
        actions.ColumnDefinitions.Add(new() { Width=GridLength.Auto });
        Grid.SetColumn(render,1);
        actions.Children.Add(reviewShots);
        actions.Children.Add(render);
        ArtDialogFooter(dialog,actions);
        dialog.PrimaryButtonClick += (_,e) => e.Cancel = !Confirm(false);
        dialog.Opened += (_,_) => note.StartBringIntoView();
        while (true)
        {
            confirmed = null;
            var result = await dialog.ShowAsync();
            if (confirmed is not { } board || !board.Preview && result != ContentDialogResult.Primary) return;
            var (draft,sources,preview) = board;
            foreach (var source in sources) if (!await StillExistsAsync(source)) throw MissingSource();
            string address;
            var committed = false;
            try
            {
                var book = StudioStore.Load();
                var title = workId == null ? sources[0].Caption : book.Works.Single(w=>w.Id==workId).Name;
                address = await VideoPanel.CreateBoardDraftAsync(draft,
                    (preview ? ArtText("静帧预演 · ","Still preview · ") : ArtText("分镜 · ","Shots · ")) + title,preview,
                    (id,saveTarget) =>
                    {
                        book.Send(sources[0],StudioArea.Video,id,workId,instruction:draft.ToPrompt(UiLanguage.IsEnglish),boardSources:sources);
                        StudioStore.Save(book,saveTarget);
                        // The panel applies the saved session asynchronously. A display error must not create another draft.
                        committed = true;
                    });
            }
            catch (Exception error) when (!committed && !_disposed && error is IOException or UnauthorizedAccessException
                or InvalidOperationException or InvalidDataException or System.Text.Json.JsonException)
            {
                note.Text = ArtText("未能保存分镜。已保留本次编辑，请检查后重试。","Could not save the storyboard. Your edits are here. Check and try again.")
                    + Environment.NewLine + error.Message;
                continue;
            }
            ModeSelector.SelectedItem = VideoModeItem;
            RefreshVideoSessionPicker();
            if (VideoPanel.ActiveSession.Id != address) throw MissingSource();
            if (preview) await RunBoardPreviewAsync(address,draft);
            else VideoPanel.ShowWorkspaceNotice(ArtText("已按顺序准备首帧。请在「编辑分镜」调整，核对后再生成。",
                "Opening images are ready. Use Edit storyboard to adjust, then generate."));
            return;
        }
    }

    private async Task ReopenPreviewAsync(VideoFilmPlan preview,string? workId)
    {
        var draft=new VideoStoryboardDraft(preview.Scenes.Select(s=>new VideoStoryboardShot(s.Action,
            Math.Max(1,(int)Math.Round(s.Seconds)),OpeningFrame:s.OpeningFrame)).ToArray());
        await ReopenBoardAsync(draft,workId);
    }

    private async Task ReopenBoardAsync(VideoStoryboardDraft draft,string? workId)
    {
        var sources=draft.Shots.Select(s=>
        {
            var image=s.OpeningFrame!;
            return new CreativePiece(image.SourceArea,image.FrameId,image.ImageId,image.Sha256,image.Caption,Picture:image.Sha256);
        }).ToArray();
        await EditBoardAsync(sources,workId,draft);
    }

    private async Task RunBoardPreviewAsync(string id,VideoStoryboardDraft draft)
    {
        var owner = VideoPanel.ActiveSession;
        if (owner.Id != id || owner.Versions.Count > 0 || owner.StoryboardDraft != draft ||
            !draft.Matches(owner.DraftPrompt)) throw MissingSource();
        try { await VideoPanel.RenderBoardPreviewAsync(draft,CancellationToken.None); }
        catch (Exception ex) when (ex is InvalidDataException or OperationCanceledException)
        {
            var problem = new StudioSheet(this,"BoardRetry",ArtText("预演未完成","Preview unfinished"), allowBackdrop: true);
            problem.Note(ArtText("草稿已保留，可从视频「作品」重试。","Draft kept. Retry from Works in Video."));
            if (ex is InvalidDataException) problem.Note(ex.Message);
            await problem.ShowAsync();
        }
    }

    private async Task ReplaceBoardAsync(CreativePiece origin,CreativePiece output,CreativeShotAnchor shot,string id)
    {
        await LocateAsync(origin);
        if (!await StillExistsAsync(output)) throw MissingSource();
        var frame = VideoOpeningFrame.FromReturn(Asset(output.Picture!),output);
        try { await VideoPanel.ReplaceBoardPreviewAsync(shot,frame,id,CancellationToken.None); }
        catch (OperationCanceledException)
        {
            VideoPanel.ShowWorkspaceNotice(ArtText("已取消，原预演和回稿保留。","Cancelled. Original preview and returned picture kept."));
        }
    }
}
