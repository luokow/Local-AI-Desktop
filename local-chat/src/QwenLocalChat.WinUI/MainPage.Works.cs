using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static string KindName(StudioKind kind) => kind switch
    {
        StudioKind.Person => ArtText("人物","Character"), StudioKind.Outfit => ArtText("造型","Outfit"),
        StudioKind.Setting => ArtText("设定","Setting"), StudioKind.Place => ArtText("地点","Location"),
        StudioKind.Prop => ArtText("道具","Prop"), StudioKind.Picture => ArtText("图片","Picture"),
        StudioKind.Passage => ArtText("段落","Paragraph"), StudioKind.Clip => ArtText("片段","Clip"),
        StudioKind.Shot => ArtText("镜头","Shot"), StudioKind.Line => ArtText("对白","Dialogue"),
        StudioKind.Address => ArtText("称谓","Form of address"), StudioKind.Term => ArtText("术语","Term"),
        StudioKind.PersonView => ArtText("定妆角度","Character view"),
        _ => ArtText("画风","Style")
    };

    private static string WorkTitle(CreativeWork work) => work.Name + (work.Number > 0 ? $"  ·  #{work.Number}" : "  ·  " + Short(work.Id));

    private static ComboBox WorkSelector(CreativeStudio book,string id,string? initial = null,bool create = false)
        => ImageChoice(ArtText("作品","Work"),id, new[] { ("", create ? ArtText("新建作品","New work") :
            ArtText("只用这一次","Just this time")) }.Concat(book.Works.Select(w => (w.Id,WorkTitle(w)))), initial ?? "");

    private static StudioKind SavedKind(ImageMaterial m) => m.Kind switch
    {
        MaterialKind.Person => StudioKind.Person, MaterialKind.Outfit => StudioKind.Outfit,
        MaterialKind.PersonView => StudioKind.PersonView,
        MaterialKind.Scene => StudioKind.Place, MaterialKind.Style => StudioKind.Style,
        MaterialKind.Object => StudioKind.Prop, _ => StudioKind.Picture
    };

    private static CreativePiece MaterialPiece(ImageMaterial m)
        => new(StudioArea.Image,"library",m.Id,m.Sha256,m.Name,m.Description ?? "",Picture:m.Sha256);

    private async Task KeepGroupAsync()
    {
        var book = StudioStore.Load();
        var work = WorkSelector(book,"StudioKeepWork",create:true);
        var title = ImageField("StudioWorkName",ArtText("作品名","Work title"));
        work.SelectionChanged += (_,_) => title.Visibility = ChoiceKey(work) == "" ? Visibility.Visible : Visibility.Collapsed;
        var body = new StackPanel { Spacing=6, Children={work,title,ArtNote(ArtText(
            "同时选中人物和造型会保留搭配。单独选择的造型只存为独立资料。","Select a character and their outfit together to keep the pairing. Outfits alone are saved separately."))} };
        var selected = new List<(ImageMaterial Material,CheckBox Box)>();
        var library = _images!.Library.ToArray();
        foreach (var m in library)
        {
            var owner = library.FirstOrDefault(p => p.Id == m.PersonId);
            var text = MaterialLabel(m.Kind) + " · " + (owner == null ? "" : owner.Name + " / ") + m.Name;
            var box = ChatCheck("StudioCollect"+m.Id,text,false);
            selected.Add((m,box));
            body.Children.Add(PictureRow(box,m.Sha256));
        }
        var note = ArtNote(ArtText("勾选的内容将另存为新资料。","Checked items will be saved as new entries."));
        body.Children.Add(note);
        var dialog = ArtDialog("Collect",ArtText("一起留作作品资料","Save materials together"),body,ArtText("保存所选","Save selected"));
        dialog.PrimaryButtonClick += (_,e) =>
        {
            e.Cancel = !selected.Any(s => s.Box.IsChecked == true) || ChoiceKey(work) == "" && string.IsNullOrWhiteSpace(title.Text);
            if (e.Cancel) note.Text = ArtText("请选素材，填写或选择作品。","Choose materials and a work.");
        };
        if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
        var id = ChoiceKey(work);
        if (id == "") id = book.NewWork(title.Text).Id;
        var saved = new Dictionary<string,string>();
        foreach (var m in selected.Where(s => s.Box.IsChecked == true).Select(s => s.Material)
            .OrderBy(m => m.Kind is MaterialKind.Outfit or MaterialKind.PersonView))
        {
            var source = MaterialPiece(m);
            if (!await StillExistsAsync(source)) throw MissingSource();
            var person = m.Kind is MaterialKind.Outfit or MaterialKind.PersonView && m.PersonId != null
                ? saved.GetValueOrDefault(m.PersonId) : null;
            saved[m.Id] = book.Keep(id,SavedKind(m),m.Name,source,person).Id;
        }
        StudioStore.Save(book);
        await WorkAsync(id);
    }

    private FrameworkElement PictureRow(FrameworkElement control, string? digest,string? path=null)
    {
        if (digest == null) return control;
        var picture = new Image { Height=40, Width=44 };
        var grid = new Grid { ColumnSpacing=6 };
        grid.ColumnDefinitions.Add(new() { Width=GridLength.Auto });
        grid.ColumnDefinitions.Add(new());
        Grid.SetColumn(control,1);
        grid.Children.Add(picture);
        grid.Children.Add(control);
        picture.Loaded += async (_,_) =>
        {
            try { picture.Source = await ReadArtAsync(path ?? StudioPictures.AssetPath(digest),digest,88); }
            catch (Exception) { picture.Visibility = Visibility.Collapsed; }
        };
        return grid;
    }

    private async Task KeepMaterialAsync()
    {
        var sheet = new StudioSheet(this,"WorkMaterial",ArtText("人物与素材","Characters and materials"), allowBackdrop: true);
        if (_images!.Library.Count > 1)
            sheet.Add("StudioCollectGroup",ArtText("多选，一起保存人物和造型…","Save several materials together…"),KeepGroupAsync);
        foreach (var m in _images!.Library)
        {
            var button = sheet.Button("StudioMaterial"+m.Id,MaterialLabel(m.Kind) + " · " + m.Name,
                () => KeepPieceAsync(MaterialPiece(m),SavedKind(m),m.Name));
            sheet.Body.Children.Add(PictureRow(button,m.Sha256));
        }
        await sheet.ShowAsync();
    }

    private async Task KeepPieceAsync(CreativePiece piece, StudioKind? type = null, string? label = null, string? workId = null)
    {
        var book = StudioStore.Load();
        var area = piece.Area;
        var title = ImageField("StudioWorkName",ArtText("作品名","Work title"));
        var work = WorkSelector(book,"StudioKeepWork", workId ?? book.Trips.FirstOrDefault(t =>
            t.TargetSession == piece.Session && t.Destination == area)?.WorkId, true);
        var location=book.ChapterSource(piece);
        if (location!=null)
        {
            if (ChoiceKey(work)!=location.Work.Id) throw MissingSource();
            work.IsEnabled=false;
        }
        var name = ImageField("StudioItemName",ArtText("名称","Name"));
        name.Text = label ?? StudioExcerpt(piece.Text.Length == 0 ? piece.Caption : piece.Text,24);
        var first = type ?? area switch
        {
            StudioArea.Image => StudioKind.Picture, StudioArea.Video => StudioKind.Shot,
            StudioArea.Translation => StudioKind.Line, _ => StudioKind.Passage
        };
        var kind = ImageChoice(ArtText("用途","Use as"),"StudioKind", Enum.GetValues<StudioKind>()
            .Select(k => (k.ToString(),KindName(k))),first.ToString());
        var scope=ChatField("StudioOnlyChapter",location==null
            ? ArtText("本机写作仅限章号（留空不限）","Local writing  only chapter (blank for any)")
            : ArtText("本机写作仅限章号（留空从本章起）","Local writing  only chapter (blank from this chapter on)"),
            piece.OnlyChapter?.ToString() ?? "",9);
        bool scopeAvailable=piece.Area==StudioArea.Chat && !piece.IsWorkNote;
        var options = new StackPanel { Spacing = 6 };
        ComboBox? person = null;
        ComboBox? replace = null;
        void ShowOptions()
        {
            options.Children.Clear();
            person = replace = null;
            var current = book.Works.FirstOrDefault(w => w.Id == ChoiceKey(work));
            title.Visibility = current == null ? Visibility.Visible : Visibility.Collapsed;
            if (current == null) return;
            var chosen = Enum.Parse<StudioKind>(ChoiceKey(kind));
            var items = current.Items.Where(i => i.Latest.Kind == chosen).ToArray();
            if (items.Length != 0)
            {
                replace = ImageChoice(ArtText("另存或追加版本","Save as"),"StudioAppend",
                    new[] { ("", ArtText("新资料","New item")) }.Concat(items.Select(i =>
                        (i.Id,i.Latest.Name+EntrySuffix(current,i.Latest)+" · v"+i.Latest.Revision))),"");
                options.Children.Add(replace);
                if (scopeAvailable) replace.SelectionChanged+=(_,_)=>
                {
                    var prior=items.FirstOrDefault(i=>i.Id==ChoiceKey(replace))?.Latest.Source.OnlyChapter;
                    scope.Text=(piece.OnlyChapter ?? prior)?.ToString() ?? "";
                };
            }
            if (chosen is StudioKind.Outfit or StudioKind.PersonView && current.Items.Any(i => i.Latest.Kind == StudioKind.Person))
            {
                person = ImageChoice(ArtText("所属人物","Character"),"StudioWornBy",new[] { ("",ArtText("单独保留","Independent")) }
                    .Concat(current.Items.Where(i => i.Latest.Kind == StudioKind.Person).Select(i => (i.Id,i.Latest.Name+EntrySuffix(current,i.Latest)))),"");
                options.Children.Add(person);
                if (replace != null) replace.SelectionChanged += (_,_) =>
                {
                    var owner = items.FirstOrDefault(i=>i.Id==ChoiceKey(replace))?.Latest.PersonId ?? "";
                    person.SelectedItem = person.Items.OfType<ComboBoxItem>().FirstOrDefault(i=>(string)i.Tag==owner);
                };
            }
        }
        kind.SelectionChanged += (_,_) => ShowOptions();
        work.SelectionChanged += (_,_) => ShowOptions();
        ShowOptions();
        var body = new StackPanel { Spacing = 8 };
        await ShowPieceAsync(body,piece,"StudioKeep",112);
        foreach (var control in new FrameworkElement[] { work,title,kind,name,options }) body.Children.Add(control);
        if (scopeAvailable) body.Children.Add(scope);
        var note = ArtNote(ArtText("此处保存长期资料。已有稿件仍用当时选中的版本。","Save for future use. Earlier drafts keep their chosen version."));
        body.Children.Add(note);
        var dialog = ArtDialog("Keep",ArtText("留作作品资料","Save to a work"),body,ArtText("保存","Save"));
        dialog.PrimaryButtonClick += (_,e) =>
        {
            e.Cancel = string.IsNullOrWhiteSpace(name.Text) || ChoiceKey(work) == "" && string.IsNullOrWhiteSpace(title.Text);
            if (e.Cancel) note.Text = ArtText("请填写作品名和资料名称。","Enter both names.");
            if (scopeAvailable && !string.IsNullOrWhiteSpace(scope.Text) &&
                (!int.TryParse(scope.Text,out var n) || n<0 || location!=null && n<location.Chapter.Number))
            {
                e.Cancel=true;
                note.Text=ArtText("章号须为非负整数，不能早于出处。","Enter a non-negative number no earlier than the source.");
            }
        };
        if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
        if (!await StillExistsAsync(piece)) throw MissingSource();
        if (scopeAvailable) piece=piece with { OnlyChapter=int.TryParse(scope.Text,out var chapterNumber) ? chapterNumber : null };
        var id = ChoiceKey(work);
        if (id == "") id = book.NewWork(title.Text).Id;
        if (replace != null && ChoiceKey(replace) is { Length: > 0 } oldId &&
            !await ConfirmCardChangeAsync(book,id,book.Works.Single(w=>w.Id==id).Items.Single(i=>i.Id==oldId).Latest,
                ArtText("追加新版本","Add version"),name.Text,piece)) return;
        var entry = book.Keep(id,Enum.Parse<StudioKind>(ChoiceKey(kind)),name.Text,piece,
            person != null && ChoiceKey(person) != "" ? ChoiceKey(person) : null,
            replace != null && ChoiceKey(replace) != "" ? ChoiceKey(replace) : null);
        StudioStore.Save(book);
        await ItemAsync(id,entry.Id,entry.Revision);
    }

    private async Task WorksAsync()
    {
        var book = StudioStore.Load();
        var sheet = new StudioSheet(this,"Works",ArtText("我的作品","My works"), allowBackdrop: true);
        sheet.Add("StudioNewWork",ArtText("新建作品","New work"),async () =>
        {
            var name = ImageField("StudioWorkName",ArtText("作品名","Work title"));
            var ask = ArtDialog("NewWork",ArtText("新建作品","New work"),
                new StackPanel { Children = { name } },ArtText("创建","Create"));
            ask.PrimaryButtonClick += (_,e) => e.Cancel = string.IsNullOrWhiteSpace(name.Text);
            if (await ask.ShowAsync() != ContentDialogResult.Primary) return;
            var work = book.NewWork(name.Text);
            StudioStore.Save(book);
            await WorkAsync(work.Id);
        });
        sheet.Add("ArchiveCenter", ArtText("备份与导入…", "Back up and import…"), ArchiveCenterAsync);
        if (book.Works.Count == 0)
            sheet.Note(ArtText("想让一个角色再出现？选好图或设定，用「留作作品资料」收下它。","To bring a character back, save a picture or description from any workspace."));
        foreach (var work in book.Works)
            sheet.Add("StudioWork" + work.Id,WorkTitle(work) + $"  ({work.Items.Count})", () => WorkAsync(work.Id));
        await sheet.ShowAsync();
    }

    private static string EntrySuffix(CreativeWork work, CreativePick pick)
    {
        // New entries are inserted at the front. Counting from the back gives
        // namesakes a consistent human number even when another one is added.
        if (!work.Items.Any(i=>i.Id!=pick.Id && i.Versions.Any(v=>v.Kind==pick.Kind && v.Name==pick.Name))) return "";
        int index=work.Items.Count-work.Items.FindIndex(i=>i.Id==pick.Id);
        return ArtText($" · 资料 {index}",$" · Entry {index}");
    }

    private static TextBlock WorkHeading(string title,int size=16)
    {
        var text=ArtNote(title);
        ReadingTypography.SetInterfaceSize(text,size);
        text.FontWeight=Microsoft.UI.Text.FontWeights.SemiBold;
        text.Foreground=(Brush)Application.Current.Resources["TextPrimaryBrush"];
        return text;
    }

    private static Button WorkLink(Button button,string label,bool quiet=false)
    {
        if (quiet) button.Style=(Style)Application.Current.Resources["QuietToolbarButtonStyle"];
        button.HorizontalContentAlignment=HorizontalAlignment.Stretch;
        button.Padding=new Thickness(quiet ? 4 : 10,6,quiet ? 4 : 10,6);
        button.Content=ArtNote(label);
        return button;
    }

    private Button EntryLink(StudioSheet sheet,CreativeWork work,CreativePick pick)
    {
        var title=pick.Name+EntrySuffix(work,pick)+$"  ·  v{pick.Revision}";
        return WorkLink(sheet.Button("StudioItem"+pick.Id,title,()=>ItemAsync(work.Id,pick.Id,pick.Revision)),title);
    }

    private FrameworkElement PersonPanel(StudioSheet sheet,CreativeStudio book,CreativeWork work,CreativePick person)
    {
        var info=new StackPanel { Spacing=4, VerticalAlignment=VerticalAlignment.Center };
        var row=new Grid { ColumnSpacing=12 };
        row.ColumnDefinitions.Add(new() { Width=GridLength.Auto });
        row.ColumnDefinitions.Add(new());
        var title=person.Name+EntrySuffix(work,person);
        var show=sheet.Button("StudioItem"+person.Id,title,()=>ItemAsync(work.Id,person.Id,person.Revision));
        WorkLink(show,title,true);
        show.Content=WorkHeading(title,17);
        info.Children.Add(show);
        var edit=sheet.Button("StudioEditPerson"+person.Id,ArtText("编辑资料","Edit details"),
            ()=>EditCardAsync(book,work.Id,person));
        var version=ArtNote(ArtText($"人物  ·  v{person.Revision}",$"Character  ·  v{person.Revision}"));
        version.VerticalAlignment=VerticalAlignment.Center;
        info.Children.Add(ArtPair(version,edit));
        if (person.Source.Picture is { } sha)
        {
            var portrait=new Border { Width=ActualWidth<540 ? 82 : 116,Height=ActualWidth<540 ? 122 : 155,
                CornerRadius=new CornerRadius(7),Background=(Brush)Application.Current.Resources["StudioMatBrush"] };
            var open=sheet.Button("StudioPortrait"+person.Id,title,()=>ItemAsync(work.Id,person.Id,person.Revision));
            open.Content=portrait;
            open.Padding=new Thickness(0);
            open.VerticalAlignment=VerticalAlignment.Top;
            portrait.Loaded+=async (_,_) =>
            {
                try
                {
                    portrait.Background=new ImageBrush { ImageSource=await ReadArtAsync(StudioPictures.AssetPath(sha),sha,360),
                        Stretch=Stretch.UniformToFill, AlignmentY=AlignmentY.Top };
                }
                catch (Exception) { portrait.Child=ArtNote(ArtText("原图不可用","Missing image")); }
            };
            row.Children.Add(open);
            Grid.SetColumn(info,1);
        }
        else Grid.SetColumnSpan(info,2);
        var looks=work.Items.Select(i=>i.Latest).Where(i=>i.PersonId==person.Id).ToArray();
        foreach (var group in looks.GroupBy(p=>p.Kind))
        {
            var label=ArtNote(group.Key==StudioKind.Outfit ? ArtText("衣橱","Wardrobe") : ArtText("定妆角度","Views"));
            label.Margin=new Thickness(4,3,0,0);
            info.Children.Add(label);
            foreach (var item in group)
            {
                var link=EntryLink(sheet,work,item);
                info.Children.Add(item.Source.Picture==person.Source.Picture ? link : PictureRow(link,item.Source.Picture));
            }
        }
        row.Children.Add(info);
        return new Border { Padding=new Thickness(10),CornerRadius=new CornerRadius(11),
            BorderBrush=(Brush)Application.Current.Resources["BorderBrush"],BorderThickness=new Thickness(1),
            Background=(Brush)Application.Current.Resources["RaisedBrush"],Child=row };
    }

    private async Task WorkAsync(string id)
    {
        var book = StudioStore.Load();
        var work = book.Works.Single(w => w.Id == id);
        var sheet = new StudioSheet(this,"Work",WorkTitle(work), allowBackdrop: true);
        sheet.Body.MinWidth=Math.Clamp(ActualWidth-128,0,456);
        var point = await SelectedPieceAsync();
        var browse=sheet.Button("StudioBrowse",ArtText("作品目录","Contents"),()=>BrowseWorkAsync(work.Id));
        var history=sheet.Button("StudioWorkHistory",ArtText("往返记录","Transfers"),()=>TripsAsync(work.Id));
        history.Style=(Style)Application.Current.Resources["QuietToolbarButtonStyle"];
        sheet.Body.Children.Add(ArtPair(browse,history));
        sheet.Add("ArchiveWork", ArtText("打包作品或找回素材…", "Package work or relink media…"),
            () => ArchiveActionAsync(() => ExportArchiveAsync(ArchiveKind.Work, work.Id)));
        if (CurrentArea==StudioArea.Chat)
            sheet.Add("StudioWorkChapters",ArtText("章节与组稿…","Chapters and export…"),()=>ManageChaptersAsync(_sessions.Active,id));
        ShowRecentWork(sheet,book,work);
        var cast=work.Items.Select(i=>i.Latest).Where(p=>p.Kind==StudioKind.Person).ToArray();
        if (cast.Length>0)
        {
            sheet.Body.Children.Add(WorkHeading(SectionTitle(WorkSection.People)));
            foreach (var person in cast) sheet.Body.Children.Add(PersonPanel(sheet,book,work,person));
        }
        var note=sheet.Button("StudioWriteNote",ArtText("写一份资料…","Write a note…"),()=>WriteWorkNoteAsync(work));
        if (point!=null)
        {
            var keep=sheet.Button("StudioWorkKeep",ArtText("保存当前内容","Save current item"),()=>KeepPieceAsync(point,workId:id));
            sheet.Body.Children.Add(ArtPair(note,keep));
        }
        else sheet.Body.Children.Add(note);
        if (work.Items.Count==0)
            sheet.Note(ArtText("选段、选图或选镜头后，点「作品」留下资料。","Select a passage, picture or shot, then use Works to keep it."));
        var loose=work.Items.Select(i=>i.Latest).Where(p=>p.Kind!=StudioKind.Person && !cast.Any(c=>c.Id==p.PersonId));
        foreach (var group in loose.GroupBy(p=>CreativeStudio.SectionOf(p.Kind)).OrderBy(g=>g.Key))
        {
            sheet.Body.Children.Add(WorkHeading(SectionTitle(group.Key)));
            foreach (var item in group) sheet.Body.Children.Add(PictureRow(EntryLink(sheet,work,item),item.Source.Picture));
        }
        await sheet.ShowAsync();
    }
}
