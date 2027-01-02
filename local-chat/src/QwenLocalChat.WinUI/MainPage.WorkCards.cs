using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private async Task WriteWorkNoteAsync(CreativeWork work)
    {
        var book=StudioStore.Load();
        var name=ImageField("StudioNoteName",ArtText("名称","Name"));
        var kind=ImageChoice(ArtText("用途","Use as"),"StudioNoteKind",new[] {
            StudioKind.Person,StudioKind.Outfit,StudioKind.Place,StudioKind.Prop,StudioKind.Setting,
            StudioKind.Passage,StudioKind.Line,StudioKind.Address,StudioKind.Term,StudioKind.Style
        }.Select(k=>(k.ToString(),KindName(k))),StudioKind.Person.ToString());
        var text=TranslationField("StudioNoteBody",ArtText("原文或说明","Text or description"));
        var owner=ImageChoice(ArtText("所属人物","Character"),"StudioNoteOwner",
            new[]{("",ArtText("单独保留","Independent"))}.Concat(work.Items.Where(i=>i.Latest.Kind==StudioKind.Person)
                .Select(i=>(i.Id,i.Latest.Name+EntrySuffix(work,i.Latest)))),"");
        owner.Visibility=Visibility.Collapsed;
        kind.SelectionChanged+=(_,_)=>owner.Visibility=ChoiceKey(kind)=="Outfit" ? Visibility.Visible : Visibility.Collapsed;
        var body=new StackPanel { Spacing=8,Children={ name,kind,owner,text } };
        var dialog=ArtDialog("WorkNote",ArtText("写一份资料","Write a note"),body,ArtText("保存","Save"));
        void Update()=>dialog.IsPrimaryButtonEnabled=!string.IsNullOrWhiteSpace(name.Text) && !string.IsNullOrWhiteSpace(text.Text);
        text.TextChanged+=(_,_)=>Update();
        name.TextChanged+=(_,_)=>Update();
        Update();
        if (await dialog.ShowAsync()!=ContentDialogResult.Primary) return;
        var pick=book.WriteNote(work.Id,Enum.Parse<StudioKind>(ChoiceKey(kind)),name.Text.Trim(),text.Text,
            owner.Visibility==Visibility.Visible && ChoiceKey(owner)!="" ? ChoiceKey(owner) : null);
        StudioStore.Save(book);
        await ItemAsync(work.Id,pick.Id,pick.Revision);
    }

    private static IEnumerable<(string Id,string Label,string Value)> CardDetails(CreativePick pick)
    {
        var card=pick.Card ?? new();
        yield return ("Appearance",pick.Kind==StudioKind.Person ? ArtText("外貌与定妆","Appearance") :
            ArtText("补充说明","Details"),card.Appearance);
        if (pick.Kind==StudioKind.Person)
        {
            yield return ("Nature",ArtText("性格","Personality"),card.Nature);
            yield return ("Relations",ArtText("人物关系","Relationships"),card.Relations);
            yield return ("Voice",ArtText("声音与说话方式","Voice and speech"),card.Voice);
            yield return ("Address",ArtText("称谓","Forms of address"),card.Address);
        }
        yield return ("State",ArtText("本镜状态 · 仅记录","In this shot · note only"),card.State);
        yield return ("Trial",ArtText("尝试 · 仅记录","Experiments · note only"),card.Trial);
    }

    private async Task ShowCardAsync(StackPanel body,CreativePick pick,string prefix)
    {
        await ShowPieceAsync(body,pick.Source,prefix,212);
        foreach (var field in CardDetails(pick).Where(f=>!string.IsNullOrWhiteSpace(f.Value)))
        {
            var label=ArtNote(field.Label+"  "+field.Value,prefix+field.Id);
            label.IsTextSelectionEnabled=true;
            body.Children.Add(label);
        }
    }

    private async Task ItemAsync(string workId,string id,int version)
    {
        var book=StudioStore.Load();
        var work=book.Works.Single(w=>w.Id==workId);
        var entry=work.Items.Single(i=>i.Id==id);
        var pick=entry.Versions.Single(v=>v.Revision==version);
        var sheet=new StudioSheet(this,"Item",pick.Name+EntrySuffix(work,pick)+" · v"+version, allowBackdrop: true);
        sheet.Body.MinWidth=Math.Clamp(ActualWidth-128,0,428);
        sheet.Note(WorkTitle(work)+" · "+KindName(pick.Kind));
        await ShowCardAsync(sheet.Body,pick,"StudioSaved");
        if (pick.Source.OnlyChapter is {} number)
            sheet.Note(ArtText($"本机写作仅限第 {number} 章",$"Local writing  chapter {number} only"),"StudioChapterScope");
        AddChapterUses(sheet.Body,work,pick.Id);
        if (entry.Latest==pick)
            sheet.Body.Children.Add(ArtPair(sheet.Button("StudioEditCard",ArtText("编辑资料","Edit details"),
                ()=>EditCardAsync(book,workId,pick)),sheet.Button("StudioRename",ArtText("改名","Rename"),
                ()=>EditCardAsync(book,workId,pick,true))));
        else
        {
            sheet.Note(ArtText("当前版本  ","Current version  ")+entry.Latest.Name+" · v"+entry.Latest.Revision);
            await ShowCardAsync(sheet.Body,entry.Latest,"StudioLatest");
            sheet.Add("StudioRestore",ArtText("将查看的旧版恢复为新版…","Restore the older version as new…"),async ()=>
            {
                if (!await ConfirmCardChangeAsync(book,workId,entry.Latest,ArtText("恢复为新版","Restore as new"),pick.Name,pick.Source)) return;
                var restored=book.RestorePick(workId,id,entry.Latest.Revision,version);
                StudioStore.Save(book);
                await ItemAsync(workId,id,restored.Revision);
            });
        }
        if (pick.Kind==StudioKind.Person)
        {
            foreach (var kind in new[]{StudioKind.PersonView,StudioKind.Outfit})
            {
                var items=work.Items.Select(i=>i.Latest).Where(i=>i.PersonId==id && i.Kind==kind).ToArray();
                if (items.Length==0) continue;
                sheet.Note(kind==StudioKind.Outfit ? ArtText("衣橱","Wardrobe") : ArtText("定妆与角度","Character views"));
                foreach (var look in items)
                {
                    var button=sheet.Button("StudioLook"+look.Id,look.Name+" · v"+look.Revision,
                        ()=>ItemAsync(workId,look.Id,look.Revision));
                    sheet.Body.Children.Add(PictureRow(button,look.Source.Picture));
                }
            }
        }
        else if (work.Items.FirstOrDefault(i=>i.Id==pick.PersonId)?.Latest is { } owner)
            sheet.Add("StudioOwner",KindName(owner.Kind)+" · "+owner.Name+EntrySuffix(work,owner),()=>ItemAsync(workId,owner.Id,owner.Revision));
        if (pick.Source.Session!="library" && !pick.Source.IsWorkNote)
            sheet.Add("StudioFindOriginal",ArtText("回到出处","Open source"),()=>LocateAsync(pick.Source));
        var point=await SelectedPieceAsync();
        if (point!=null && !point.Matches(pick.Source))
            foreach (var target in Enum.GetValues<StudioArea>().Where(t=>t!=point.Area && Available(t)))
                sheet.Add("StudioUse"+target,ArtText("与当前内容一起带到","Use with current content in ")+AreaName(target),
                    ()=>ComposeTripAsync(point,target,workId,pick));
        sheet.Add("StudioItemSend",ArtText("从这份原稿继续…","Continue from this source…"),
            ()=>ViewLocationAsync(workId,new(CreativeStudio.SectionOf(pick.Kind),pick.Source)));
        sheet.Add("StudioImpact",ArtText("核对使用位置与可能相关的内容…","Review references and possible matches…"),
            ()=>BrowseWorkAsync(workId,pick));
        foreach (var earlier in entry.Versions.AsEnumerable().Reverse().Where(v=>v.Revision!=version))
            sheet.Add("StudioOld"+earlier.Revision,$"v{earlier.Revision} · {earlier.Name}",()=>ItemAsync(workId,id,earlier.Revision));
        var uses=book.Uses(id).ToArray();
        if (uses.Length>0) sheet.Note(ArtText($"带出记录  {uses.Length}",$"Transfers  {uses.Length}"));
        foreach (var trip in uses)
        {
            var used=trip.Picks.Single(p=>p.Id==id);
            sheet.Add("StudioUse"+trip.Id,StudioExcerpt(trip.Source.Caption,20)+" → "+AreaName(trip.Destination)+
                " · "+used.Name+" v"+used.Revision,()=>ShowTripAsync(trip));
            if (used.Revision!=version && trip.BoardSources==null && Available(trip.Destination))
                sheet.Add("StudioReapply"+trip.Id,ArtText($"换用 v{version} 另起一稿…",$"New draft with v{version}…"),
                    ()=>ComposeTripAsync(trip.Source,trip.Destination,workId,pick,trip));
        }
        sheet.Add("StudioItemBack",ArtText("回作品","Back to work"),()=>WorkAsync(workId));
        await sheet.ShowAsync();
    }

    private async Task EditCardAsync(CreativeStudio book,string workId,CreativePick pick,bool rename=false)
    {
        var name=ImageField("StudioNewName",ArtText("名称","Name"));
        name.Text=pick.Name;
        var panel=new StackPanel { Spacing=8,Children={name} };
        var fields=new Dictionary<string,TextBox>();
        if (!rename)
        {
            panel.Children.Add(ArtNote(ArtText("生图采用资料原文和外观说明。性格、关系、声音和称谓供文字创作使用。本镜状态和尝试仅留在资料卡中。",
                "Images use the source and appearance. Personality, relationships, voice and address accompany text. Shot notes and experiments stay here.")));
            foreach (var field in CardDetails(pick))
            {
                var input=TranslationField("Studio"+field.Id,field.Label,field.Value);
                input.MinHeight=58;
                fields.Add(field.Id,input);
                panel.Children.Add(input);
            }
        }
        AddImpact(panel,book,workId,pick);
        var ask=ArtDialog(rename?"Rename":"EditCard",rename?ArtText("核对改名范围","Review name change"):ArtText("编辑资料","Edit details"),
            panel,rename?ArtText("仅改名称","Rename only"):ArtText("存为新版","Save version"));
        ask.PrimaryButtonClick+=(_,e)=>e.Cancel=string.IsNullOrWhiteSpace(name.Text);
        if (await ask.ShowAsync()!=ContentDialogResult.Primary) return;
        string Read(string key)=>fields.GetValueOrDefault(key)?.Text ?? "";
        var card=rename ? pick.Card : new CreativeCard(Read("Appearance"),Read("Nature"),Read("Relations"),
            Read("Voice"),Read("Address"),Read("State"),Read("Trial"));
        if (name.Text.Trim()==pick.Name && card==pick.Card) { await ItemAsync(workId,pick.Id,pick.Revision); return; }
        if (rename) book.Rename(pick.Id,name.Text);
        else book.Revise(workId,pick,name.Text,card!);
        StudioStore.Save(book);
        await ItemAsync(workId,pick.Id,pick.Revision+1);
    }

    private async Task<bool> ConfirmCardChangeAsync(CreativeStudio book,string workId,CreativePick before,string title,
        string name,CreativePiece source)
    {
        var panel=new StackPanel { Spacing=8,Children={ArtNote($"{before.Name} v{before.Revision} → {name} v{before.Revision+1}")} };
        await ShowPieceAsync(panel,source,"StudioProposed",112);
        AddImpact(panel,book,workId,before);
        return await ArtDialog("CardChange",title,panel,title).ShowAsync()==ContentDialogResult.Primary;
    }
}
