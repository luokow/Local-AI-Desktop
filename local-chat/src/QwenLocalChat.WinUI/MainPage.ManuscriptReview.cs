using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static string ShowDifference(string text) => text.Length==0 ? UiLanguage.Pick("空","Empty")
        : text.ReplaceLineEndings("↵").Replace("\t","⇥");

    private async Task<ChatManuscript> EditManuscriptPartAsync(ConversationSession owner,ChatManuscript book,int index,bool chapter=false)
    {
        var original=book.Parts[index].Text;
        var edited=original;
        bool Active()=>!_disposed && ReferenceEquals(owner,_sessions.Active) && (chapter || ReferenceEquals(owner.Manuscript,book));
        while (Active())
        {
            var panel=new StackPanel {Spacing=9};
            panel.Children.Add(ChatNote(chapter ? ArtText("修改另存为试稿，原版保留。","Changes become a new trial. The original is kept.") : UiLanguage.Pick("只改当前稿。原回答和输入框保持不变。","Only the draft will change. The original reply and input stay intact.")));
            var box=ChatField("ManuscriptEdit",UiLanguage.Pick($"第 {index+1} 段",$"Section {index+1}"),edited,multiline:true);
            box.MinHeight=140;
            box.MaxHeight=315;
            panel.Children.Add(box);
            var dialog=ChatDialog(chapter ? ArtText("另存章节试稿","New chapter trial") : UiLanguage.Pick("修改当前稿","Edit draft"),panel,UiLanguage.Pick("保存","Save"),
                UiLanguage.Pick("逐处核对","Review changes"));
            AddManuscriptVoice(panel, dialog, box, owner, Active);
            void Validate()=>dialog.IsPrimaryButtonEnabled=!string.IsNullOrWhiteSpace(box.Text) && QuoteText(box.Text)!=QuoteText(original);
            box.TextChanged+=(_,_)=>Validate();
            Validate();
            var action=await dialog.ShowAsync();
            if (action==ContentDialogResult.None || !Active() || string.IsNullOrWhiteSpace(box.Text)
                || QuoteText(box.Text)==QuoteText(original)) return book;
            edited=LineEndingsOf(original,box.Text);
            // A single save is a single undo. Detailed review keeps per-change undo.
            if (action==ContentDialogResult.Primary)
                return book.Revise(index,original,[new ChatTextChange(0,original,edited)]);
            var diff=ChatDraftDiff.Between(original,edited);
            var chosen=diff.ToHashSet();
            var linked=new HashSet<ChatThreadEdit>();
            var review=new StackPanel {Spacing=10};
            var additional=new StackPanel {Spacing=6};
            var view=ChatField("ManuscriptAfter",UiLanguage.Pick("采用后的段落","Section preview"),edited,multiline:true);
            view.IsReadOnly=true;
            view.MinHeight=70;
            var facts=Identify(ChatNote(""),"ManuscriptFacts");
            var confirm=ChatDialog(UiLanguage.Pick("逐处核对","Review changes"),review,
                UiLanguage.Pick("采用勾选项","Apply selected"),UiLanguage.Pick("返回修改","Back to edit"));
            void Render()
            {
                var after=ChatDraftDiff.Apply(original,chosen);
                view.Text=after;
                confirm.IsPrimaryButtonEnabled=!string.IsNullOrWhiteSpace(after) && after!=original;
                var comparisons=ChatFactReview.Compare(original,after,true).Select(FactNotice).ToList();
                if (!chapter && owner.TaskProgress is {InUse:true} progress)
                    comparisons.AddRange(ChatFactReview.Compare(progress.Value("confirmed"),after).Select(FactNotice));
                facts.Text=string.Join("\n",comparisons.Distinct());
                facts.Visibility=facts.Text.Length==0 ? Visibility.Collapsed : Visibility.Visible;
                linked.Clear();
                additional.Children.Clear();
                if (!chapter && confirm.IsPrimaryButtonEnabled) ThreadChoices(additional,book.Related(owner,index,after),linked,manuscript:true);
            }
            review.Children.Add(ChatNote(chapter
                ? ArtText("取消勾选保留对应原文。采用后另存试稿，原版保留。","Uncheck to keep a passage. Save the selection as a new trial and keep the original.")
                : UiLanguage.Pick("取消勾选可保留对应原文。每一处修改都能单独撤销。",
                    "Uncheck to keep an original passage. Each accepted change can be undone separately.")));
            for (var i=0;i<diff.Count;i++)
            {
                var item=diff[i];
                var label=ShowDifference(item.Before)+"  →  "+ShowDifference(item.After);
                var choice = ChatCheck("ManuscriptDiff_" + i, ChatNote(label), true, stretch: true);
                AutomationProperties.SetName(choice,label);
                choice.Checked+=(_,_)=>{ chosen.Add(item);Render(); };
                choice.Unchecked+=(_,_)=>{ chosen.Remove(item);Render(); };
                review.Children.Add(choice);
                review.Children.Add(Identify(ChatNote(item.Context(original)),"ManuscriptContext_"+i));
            }
            review.Children.Add(additional);
            review.Children.Add(view);
            review.Children.Add(facts);
            Render();
            var selected=await confirm.ShowAsync();
            if (!Active() || selected==ContentDialogResult.None) return book;
            if (selected==ContentDialogResult.Primary)
                return book.Revise(index,original,diff.Where(chosen.Contains).ToArray()).ApplyRelated(linked);
        }
        return book;
    }
}
