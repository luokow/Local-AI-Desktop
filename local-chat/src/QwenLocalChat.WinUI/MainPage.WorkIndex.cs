using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static string SectionTitle(WorkSection section)=>section switch
    {
        WorkSection.Writing=>ArtText("正文与选段","Writing and excerpts"),
        WorkSection.People=>ArtText("人物与衣橱","Characters and wardrobe"),
        WorkSection.Places=>ArtText("场景、物件与设定","Places, objects and setting"),
        WorkSection.Pictures=>ArtText("画组与图片","Series and pictures"),
        WorkSection.Shots=>ArtText("镜头与片段","Shots and clips"),
        WorkSection.Dialogue=>ArtText("对白、译稿与字幕","Dialogue, translations and captions"),
        WorkSection.Terms=>ArtText("术语与称谓","Terms and forms of address"),
        _=>ArtText("其他","Other")
    };

    private IReadOnlyList<WorkLocation> WorkLocations(CreativeStudio book,string id,CreativePick? inspect,StackPanel panel)
    {
        var work=book.Works.Single(w=>w.Id==id);
        var trips=book.Trips.Where(t=>t.WorkId==id).ToArray();
        var areas=trips.SelectMany(t=>new[]{t.Source.Area,t.Destination})
            .Concat(work.Items.SelectMany(i=>i.Versions).Select(v=>v.Source.Area)).ToHashSet();
        if (areas.Contains(StudioArea.Image) && !LoadImages(out var reason))
            panel.Children.Add(ArtNote(reason ?? ArtText("无法读取画组。","Image history unavailable.")));
        if (areas.Contains(StudioArea.Video)) EnsureVideoPanel();
        return book.Locations(id,_images,VideoPanel?.Sessions ?? [],inspect);
    }

    private string LocationLabel(WorkLocation row,CreativeWork work)
    {
        if (row.Export is { } export) return ExportLabel(export);
        if (row.Entry is { } card) return KindName(card.Kind)+" · "+card.Name+EntrySuffix(work,card)+" v"+card.Revision;
        var words=StudioExcerpt(row.Piece.Text,80);
        var caption=StudioExcerpt(row.Piece.Caption,36).TrimEnd('…','.',' ');
        var repeats=caption.Length>0 && words.Length>0 && (words.StartsWith(caption,StringComparison.Ordinal) ||
            caption.StartsWith(words.TrimEnd('…'),StringComparison.Ordinal));
        var title=repeats ? AreaName(row.Piece.Area)+
            (StudioLocationDetail(row.Piece) is { Length: > 0 } detail ? " · "+detail : "") : Where(row.Piece);
        if (row.Trip!=null && !row.Draft && row.Returned==null)
            title+=" → "+AreaName(row.Trip.Destination);
        if (row.Returned!=null) title+=ArtText(" · 回稿"," · Returned");
        if (row.Revision is { } v) title+=" · v"+v;
        if (row.Draft) title+=ArtText(" · 草稿"," · Draft");
        if (row.Preview) title+=ArtText(" · 静帧预演"," · Still preview");
        return words.Length==0 ? title : title+"\n"+words;
    }

    private static string ExportLabel(CreativeCaptionExport export) =>
        (export.Withdrawn ? ArtText("已撤回关联 · ","Withdrawn · ") : "")+
        (export.Version==null ? "SRT" : "MP4 + SRT")+" · "+export.Time.ToLocalTime().ToString("MM-dd HH:mm")+
        " · "+StudioExcerpt(export.Output.Text,24);

    private static string ProofLabel(WorkProof proof)=>proof==WorkProof.Linked
        ? ArtText("确定关联 · 含当时带出的版本","Linked · includes past transfers")
        : ArtText("可能相关 · 仅文字相符","Possible match · text only");

    private void AddImpact(StackPanel panel,CreativeStudio book,string workId,CreativePick pick)
    {
        var rows=WorkLocations(book,workId,pick,panel);
        var work=book.Works.Single(w=>w.Id==workId);
        panel.Children.Add(ArtNote(ArtText("只追加资料版本。正文、画面、镜头和译稿都保留原样。可从使用记录另起一稿。",
            "Only a new entry version will be added. Writing, images, clips and translations stay unchanged. Start a new draft from a transfer.")));
        AddChapterUses(panel,work,pick.Id);
        foreach (var group in rows.GroupBy(x=>x.Proof).OrderBy(g=>g.Key))
        {
            panel.Children.Add(ArtNote(ProofLabel(group.Key)+"  "+group.Count(),"StudioImpact"+group.Key));
            foreach (var row in group) panel.Children.Add(ArtNote(SectionTitle(row.Section)+" · "+LocationLabel(row,work)));
        }
    }

    private void AddWorkBoard(StudioSheet sheet, CreativeStudio book, string id, IReadOnlyList<WorkLocation> rows)
    {
        if (_images==null || !Available(StudioArea.Video)) return;
        var images=book.BoardPictures(id,rows,_images);
        if (images.Length>=2)
            sheet.Add("StudioWorkBoard",ArtText("从作品排分镜…","Storyboard from this work…"),
                ()=>ChooseBoardAsync(images,id,fromWork:true));
    }

    private void ShowRecentWork(StudioSheet sheet, CreativeStudio book, CreativeWork work)
    {
        var rows=WorkLocations(book,work.Id,null,sheet.Body);
        var images=_images?.Sessions.ToDictionary(i=>i.Id);
        var latestImage=images==null ? null : rows.Where(r=>r.ImageId!=null)
            .OrderByDescending(r=>images[r.ImageId!].UpdatedAt).FirstOrDefault();
        var latestShot=CreativeStudio.LatestShot(rows,VideoPanel?.Sessions ?? []);
        var translation=book.Translations.OrderByDescending(t=>t.Changed)
            .Select(t=>rows.FirstOrDefault(r=>r.Draft && r.Section==WorkSection.Dialogue && r.Piece.Session==t.Id))
            .FirstOrDefault(r=>r!=null);
        var recent=new List<FrameworkElement>();
        void Add(WorkSection section,string label,WorkLocation? preferred=null)
        {
            var row=preferred ?? rows.FirstOrDefault(r=>r.Section==section && r.Trip!=null) ??
                rows.FirstOrDefault(r=>r.Section==section);
            if (row==null) return;
            var text=StudioExcerpt(string.IsNullOrWhiteSpace(row.Piece.Text) ? row.Piece.Caption : row.Piece.Text,26);
            var action=sheet.Button("StudioRecent"+section,label+" · "+text,()=>ViewLocationAsync(work.Id,row));
            var detail=new StackPanel { Spacing=3,Children={ WorkHeading(label,14),ArtNote(text) } };
            action.HorizontalContentAlignment=HorizontalAlignment.Stretch;
            action.HorizontalAlignment=HorizontalAlignment.Stretch;
            action.VerticalAlignment=VerticalAlignment.Stretch;
            action.Padding=new Thickness(10,7,10,7);
            action.Content=row is {ImageId:{ } id,Draft:false}
                ? PictureRow(detail,row.Piece.Version,StudioPictures.Output(id)) : detail;
            recent.Add(action);
        }
        Add(WorkSection.Pictures,ArtText("画组","Images"),latestImage);
        Add(WorkSection.Writing,ArtText("正文","Writing"));
        Add(WorkSection.Shots,ArtText("镜头","Shots"),latestShot);
        Add(WorkSection.Dialogue,ArtText("译稿与对白","Translation and lines"),translation);
        AddWorkBoard(sheet,book,work.Id,rows);
        if (recent.Count==0) return;
        sheet.Body.Children.Add(WorkHeading(ArtText("接着做","Continue")));
        for (int i=0;i<recent.Count;i++)
            sheet.Body.Children.Add(ActualWidth>540 && i+1<recent.Count ? ArtPair(recent[i],recent[++i]) : recent[i]);
    }

    private async Task BrowseWorkAsync(string id,CreativePick? inspect=null)
    {
        var book=StudioStore.Load();
        var work=book.Works.Single(w=>w.Id==id);
        var sheet=new StudioSheet(this,"Browse",inspect==null ? WorkTitle(work) : inspect.Name+EntrySuffix(work,inspect)+" · v"+inspect.Revision, allowBackdrop: false);
        sheet.Body.MinWidth=Math.Clamp(ActualWidth-128,0,456);
        var rows=WorkLocations(book,id,inspect,sheet.Body);
        if (inspect!=null)
        {
            AddChapterUses(sheet.Body,work,inspect.Id);
            sheet.Note(ArtText("带出记录按当时版本显示，画格按当前勾选或实际生成时的资料显示。同名仅供逐条核对。",
                "Transfers show past versions. Images use draft selections or generation records. Check name matches individually."));
        }
        else AddWorkBoard(sheet,book,id,rows);
        var filters=rows.Select(r=>r.Section).Distinct().OrderBy(s=>s).ToArray();
        var section=ImageChoice(ArtText("查看","View"),"StudioSection",new[]{("",ArtText("全部","All"))}
            .Concat(filters.Select(s=>(s.ToString(),SectionTitle(s)))),"");
        var search=ImageField("StudioSearch",ArtText("查名称、原文或版本","Find name, text or version"));
        if (filters.Length>1) sheet.Body.Children.Add(section);
        if (rows.Count>0) sheet.Body.Children.Add(search);
        var list=new StackPanel { Spacing=6 };
        sheet.Body.Children.Add(list);
        void Show()
        {
            list.Children.Clear();
            var query=search.Text.Trim();
            var visible=rows.Where(r=>(ChoiceKey(section)=="" || ChoiceKey(section)==r.Section.ToString()) &&
                (query.Length==0 || (LocationLabel(r,work)+"\n"+r.Piece.Text+"\n"+r.Piece.Context+"\n"+r.Entry?.Card?.ForText())
                    .Contains(query,StringComparison.OrdinalIgnoreCase))).ToArray();
            if (visible.Length==0) list.Children.Add(ArtNote(ArtText("没有找到对应内容。","No matching entries.")));
            foreach (var group in visible.GroupBy(r=>r.Proof).OrderBy(g=>g.Key))
            {
                if (inspect!=null) list.Children.Add(ArtNote(ProofLabel(group.Key)+"  "+group.Count()));
                foreach (var part in group.GroupBy(r=>r.Section).OrderBy(g=>g.Key))
                {
                    list.Children.Add(ArtNote(SectionTitle(part.Key)+"  "+part.Count()));
                    foreach (var row in part)
                    {
                        var key=row.Entry is { } card ? card.Id+"v"+card.Revision :
                            row.Export?.Id ?? row.ImageId ?? row.Returned?.Id ??
                            CreativePiece.Digest(row.Piece.Session+"|"+row.Piece.Item+"|"+row.Trip?.Id);
                        var label=LocationLabel(row,work);
                        var open=WorkLink(sheet.Button("StudioLocation"+key,label,()=>ViewLocationAsync(id,row)),label);
                        list.Children.Add(row is { ImageId:{ } image,Draft:false }
                            ? PictureRow(open,row.Piece.Version,StudioPictures.Output(image)) : PictureRow(open,row.Piece.Picture));
                    }
                }
            }
        }
        search.TextChanged+=(_,_)=>Show();
        section.SelectionChanged+=(_,_)=>Show();
        Show();
        if (inspect!=null) sheet.Add("StudioBackCard",ArtText("回资料卡","Back to card"),()=>ItemAsync(id,inspect.Id,inspect.Revision));
        sheet.Add("StudioBrowseBack",ArtText("回作品","Back to work"),()=>WorkAsync(id));
        await sheet.ShowAsync();
    }

    private async Task ViewLocationAsync(string workId,WorkLocation row)
    {
        if (row.Entry is { } card) { await ItemAsync(workId,card.Id,card.Revision); return; }
        if (row.Export is { } export) { await CaptionExportAsync(export.Id); return; }
        if (row.Returned is { } returned) { await ReviewAsync(returned.Id); return; }
        var point=row.Piece;
        var sheet=new StudioSheet(this,"WorkLocation",SectionTitle(row.Section), allowBackdrop: true);
        var valid=await StillExistsAsync(point);
        if (valid && row is { ImageId:{ } image,Draft:false })
            point=PicturePiece(_images!.Sessions.Single(s=>s.Id==image));
        if (valid && point.Item=="translation")
            point=DraftPiece(StudioStore.Load().Translations.Single(t=>t.Id==point.Session));
        await ShowPieceAsync(sheet.Body,point,"StudioLocation",200);
        if (row.Preview) sheet.Note(ArtText("静帧预演 · 每镜按时长显示原图","Still preview · each shot holds its original image"));
        if (row.Trip!=null)
            sheet.Add("StudioLocationTrip",ArtText("查看这次往返","Review this transfer"),()=>ShowTripAsync(row.Trip));
        if (valid)
        {
            if (point.Session!="library" && Available(point.Area))
                sheet.Add("StudioLocationOpen",ArtText("回到原位","Open source"),()=>LocateAsync(point));
            AddDestinations(sheet,point,workId);
        }
        else sheet.Note(ArtText("原位置已变化或文件缺失，保留当时的记录。","Source changed or missing. The saved record remains."));
        sheet.Add("StudioLocationBack",ArtText("回作品目录","Back to contents"),()=>BrowseWorkAsync(workId));
        await sheet.ShowAsync();
    }
}
