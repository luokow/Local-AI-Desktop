using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static string ChapterSummary(CreativeWork work,BookChapter chapter)
    {
        var lines=new List<string>();
        if (chapter.PreviousId==null) lines.Add(ArtText("未关联前章","No preceding chapter"));
        else
        {
            var previous=work.Chapters.SingleOrDefault(c=>c.Id==chapter.PreviousId);
            lines.Add(previous is { Final:true } && previous.Number<chapter.Number
                ? ArtText("接续 ","Continues ")+ChapterName(previous)
                : ArtText("前章已失效，请重新选择。","Preceding chapter is no longer final or valid. Reselect it."));
        }
        foreach (var pin in chapter.Pins)
        {
            var item=work.Items.SingleOrDefault(i=>i.Id==pin.ItemId);
            var card=item?.Versions.SingleOrDefault(v=>v.Revision==pin.Revision);
            if (item==null || card==null || !work.CanUse(chapter,card))
            {
                lines.Add(ArtText("引用资料已失效，请重选。","Invalid card reference. Select again."));
                continue;
            }
            var current=item.Latest.Revision;
            lines.Add(card.Name+EntrySuffix(work,card)+$"  v{pin.Revision}"+
                (current==pin.Revision ? "" : ArtText($"（旧版，现为 v{current}）",$" (older, now v{current})")));
        }
        return string.Join("\n",lines);
    }

    private async Task ChapterLinksAsync(ConversationSession owner,CreativeStudio studio,CreativeWork work,BookChapter chapter)
    {
        var final=ChatCheck("BookFinal",ArtText("设为本章定稿","Use as final for this chapter"),chapter.Final);
        var impact=ArtNote("","BookLinkImpact");
        var choices=new List<(string Key,string Label)> { ("",ArtText("不接前章","No preceding chapter")) };
        choices.AddRange(work.Chapters.Where(c=>c.Final && c.Number<chapter.Number).Select(c=>(c.Id,ChapterName(c))));
        if (chapter.PreviousId!=null && !choices.Any(x=>x.Key==chapter.PreviousId))
            choices.Add(("!",ArtText("原前章失效，请重选","Previous chapter invalid. Select again.")));
        var previous=ChatChoice(ArtText("前章  只读指定定稿","Continues from  one final only"),"BookPrevious",
            choices,choices[^1].Key=="!" ? "!" : chapter.PreviousId ?? "");
        var panel=new StackPanel { Spacing=8,Children={ArtNote(WorkTitle(work)+"\n"+ChapterName(chapter)),
            final,impact,previous,WorkHeading(ArtText("本章使用的资料","Story details for this chapter")),
            ArtNote(ArtText("只跟随本章。资料有新版时仍用你选的版本。手填外貌或补充说明优先于摘录，尝试和本镜状态不带入。",
                "Pins stay with this chapter. Manual appearance or details take priority over excerpts. Trials and shot notes stay on the card."))} };
        var pins=new List<(string Id,ComboBox Box)>();
        var dialog=ChatDialog(ArtText("定稿与前情","Version and context"),panel,ArtText("保存","Save"));
        void Update()
        {
            var replaced=final.IsChecked==true
                ? work.Chapters.FirstOrDefault(c=>c.Id!=chapter.Id && c.Number==chapter.Number && c.Final)
                : chapter.Final ? chapter : null;
            var lines=new List<string>();
            if (replaced!=null)
            {
                lines.Add(ArtText("以下版本将保留为试稿，需要重新指定接续关系。","This version becomes a trial. Relink dependent chapters."));
                lines.Add(ChapterName(replaced));
                foreach (var child in work.Chapters.Where(c=>c.PreviousId==replaced.Id))
                    lines.Add("→ "+ChapterName(child));
            }
            impact.Text=string.Join("\n",lines);
            impact.Visibility=lines.Count==0 ? Visibility.Collapsed : Visibility.Visible;
            dialog.IsPrimaryButtonEnabled=ChoiceKey(previous)!="!" && pins.All(p=>ChoiceKey(p.Box)!="!");
        }
        foreach (var item in work.Items)
        {
            var active=chapter.Pins.SingleOrDefault(p=>p.ItemId==item.Id);
            var versions=new List<(string Key,string Label)> { ("",ArtText("不使用","Skip")) };
            var unavailable=new List<string>();
            foreach (var pick in item.Versions.AsEnumerable().Reverse())
            {
                var scope=pick.Source.OnlyChapter is {} n ? ArtText($"  仅第 {n} 章",$"  chapter {n} only") : "";
                var label=$"v{pick.Revision}  {pick.Name}"+scope;
                if (work.CanUse(chapter,pick)) versions.Add((pick.Revision.ToString(),label));
                else if (scope!="" && !string.IsNullOrWhiteSpace(CreativeWork.WritingText(pick))) unavailable.Add(label);
            }
            if (unavailable.Count>0)
                panel.Children.Add(ArtNote(ArtText("本章不可用  ","Unavailable here  ")+string.Join(" / ",unavailable),
                    "BookExcluded_"+item.Id));
            if (active==null && versions.Count==1) continue;
            var initial=active?.Revision.ToString() ?? "";
            if (!versions.Any(v=>v.Key==initial))
            {
                initial="!";
                versions.Add(("!",ArtText("旧版不可用，请重选","Unavailable version. Select again.")));
            }
            var header=KindName(item.Latest.Kind)+"  "+item.Latest.Name+EntrySuffix(work,item.Latest);
            var picker=ChatChoice(header,"BookPin_"+item.Id,versions,initial);
            pins.Add((item.Id,picker));
            picker.SelectionChanged+=(_,_)=>Update();
            panel.Children.Add(picker);
        }
        if (chapter.Pins.Any(p=>pins.All(row=>row.Id!=p.ItemId)))
            panel.Children.Add(ArtNote(ArtText("保存后会解除对缺失资料的引用。","Saving removes references to missing cards.")));
        if (work.Items.Count==0)
            panel.Children.Add(ArtNote(ArtText("先选中正文，存为作品设定后即可在这里指定版本。",
                "Select text and save it as a story detail to pin its version here.")));
        previous.SelectionChanged+=(_,_)=>Update();
        final.Checked+=(_,_)=>Update();
        final.Unchecked+=(_,_)=>Update();
        Update();
        if (await dialog.ShowAsync()!=ContentDialogResult.Primary || !ChapterOwner(owner)) return;
        var prior=ChoiceKey(previous);
        work.Configure(chapter.Id,final.IsChecked==true,prior=="" ? null : prior,
            pins.Where(row=>ChoiceKey(row.Box)!="").Select(row=>new ChapterPin(row.Id,int.Parse(ChoiceKey(row.Box)))).ToArray());
        StudioStore.Save(studio);
    }

    private async Task<bool> WriteChapterAsync(ConversationSession owner,CreativeWork work,BookChapter chapter)
    {
        ChapterRequest request;
        try { request=work.Prepare(chapter.Id,UiLanguage.IsEnglish); }
        catch (InvalidOperationException error)
        {
            await ChatDialog(ArtText("请先核对前情","Review links first"),new StackPanel { Children={ArtNote(error.Message)} },
                ArtText("返回","Back")).ShowAsync();
            return false;
        }
        var content=ChatField("BookContext",ArtText("本次提供的全文","Complete context for this request"),
            request.Instruction,multiline:true);
        content.IsReadOnly=true;
        var instruction=ChatField("BookInstruction",ArtText("本次写作要求","Writing request"),"",multiline:true);
        var panel=new StackPanel { Spacing=8,Children={ArtNote(WorkTitle(work)+"\n"+ChapterName(chapter)),
            ArtNote(ArtText("只在本机使用以下内容与要求。跳过聊天历史、自动记忆、会话约定和附件。回复保存在当前对话，章节和未发输入不变。",
                "Use only this context and request locally. Skip history, memory, chat rules and files. Save the reply in this chat. Chapters and unsent input stay intact.")),
            content,instruction} };
        var dialog=ChatDialog(ArtText("本机写作","Write locally"),panel,ArtText("发送到本机","Send locally"));
        dialog.IsPrimaryButtonEnabled=false;
        instruction.TextChanged+=(_,_)=>dialog.IsPrimaryButtonEnabled=!string.IsNullOrWhiteSpace(instruction.Text);
        if (await dialog.ShowAsync()!=ContentDialogResult.Primary || !ChapterOwner(owner)) return false;
        if (owner.ApiScopeId!=null) throw MissingSource();
        var actual=StudioStore.Load().Works.Single(w=>w.Id==work.Id).Prepare(chapter.Id,UiLanguage.IsEnglish);
        if (actual.Instruction!=request.Instruction || !actual.Sources.SequenceEqual(request.Sources)) throw MissingSource();
        return await SendAsync(forcedUserMessage:instruction.Text,skipAttachments:true,chapter:request);
    }
}
