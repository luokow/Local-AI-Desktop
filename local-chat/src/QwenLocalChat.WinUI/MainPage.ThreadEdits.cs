using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static string FactNotice(ChatFactDifference item)
        => UiLanguage.IsEnglish
            ? $"Check {item.Kind}. Source “{item.Expected}” · Text “{(item.Found=="未找到" ? "missing" : item.Found)}”"
            : item.Notice;

    private static string[] ReplyFacts(ChatQueuedTurn turn,string answer)
    {
        var prompt=turn.PlainPrompt ?? "";
        if (turn.IsContinuation || turn.IsSegmentTurn) return [];
        if (ChatFactReview.MissingGameVariables(prompt, answer) is { } missing)
            return missing.Length == 0 ? [] : [UiLanguage.Pick("译文缺少变量 ", "Missing in translation: ")
                + string.Join(UiLanguage.Pick("、", ", "), missing.Take(5))
                + (missing.Length > 5 ? "…" : "")];
        if (!ChatFactReview.IsWriting(prompt) && !ChatProgress.Resuming(prompt) && turn.Reference is null) return [];
        var reviewed=new List<ChatFactDifference>();
        var primary=ChatFacts.Read(prompt);
        var inputs=new List<string> {prompt};
        if (turn.Reference is { } quote)
            inputs.AddRange(quote.Parts().Where(r=>r.Purpose=="decision").Select(r=>r.Evidence));
        if (turn.SubmittedProgress is {InUse:true} card) inputs.Add(card.Value("confirmed"));
        foreach (var text in inputs.Where(s=>!string.IsNullOrWhiteSpace(s)))
            reviewed.AddRange(ChatFactReview.Compare(text,answer).Where(d=>text==prompt || !primary.ContainsKey(d.Kind)));
        return reviewed.Distinct().Select(FactNotice).Take(4).ToArray();
    }

    private static void ThreadChoices(StackPanel body,IReadOnlyList<ChatThreadEdit> changes,
        HashSet<ChatThreadEdit> chosen,Action? refresh=null,bool manuscript=false)
    {
        if (changes.Count==0) return;
        body.Children.Add(ChatNote(manuscript
            ? UiLanguage.Pick("稿子里的其他段落，勾选后才会一起改。","Other sections. Only checked changes will be applied.")
            : UiLanguage.Pick("仅修改勾选的回答。可在对应回答的修改入口单独撤销，提问和原话保持不变。",
                "Only checked replies will change. Undo each in its own editor. Questions and original quotes are preserved.")));
        for (var i=0;i<changes.Count;i++)
        {
            var item=changes[i];
            var edit=item.Change;
            var location=manuscript ? UiLanguage.Pick($"第 {item.Row/2+1} 段",$"Section {item.Row/2+1}")
                : UiLanguage.Pick($"第 {item.Row/2+1} 轮",$"Turn {item.Row/2+1}");
            var label=$"{location}    {edit.Before} → {edit.After}";
            var box = ChatCheck("ThreadChange_" + i, ChatNote(label), false, stretch: true);
            AutomationProperties.SetName(box,label);
            box.Checked+=(_,_)=>{chosen.Add(item);refresh?.Invoke();};
            box.Unchecked+=(_,_)=>{chosen.Remove(item);refresh?.Invoke();};
            var why=UiLanguage.IsEnglish
                ? edit.Kind=="suggestion" ? "Inferred change. Verify against the original." : "Supported by the earlier values."
                : edit.Reason;
            body.Children.Add(box);
            body.Children.Add(Identify(ChatNote($"{item.Context}\n{why}  {edit.Before} → {edit.After}"),"ThreadChangeInfo_"+i));
        }
    }

    private void AddPendingChangesChip()
    {
        var owner=_sessions.Active;
        var items=ChatRevisionPlan.Latest(owner);
        if (items.Count==0) return;
        var button=MaterialAction(UiLanguage.Pick($"核对 {items.Count} 处改动",$"Review {items.Count} changes"),"ReviewPendingChanges");
        button.Click+=async (_,_)=>await OpenThreadChangesAsync(owner);
        ChatAttachmentsHost.Items.Add(button);
    }

    private void SyncEditedEntries(ConversationSession owner,IEnumerable<string> ids)
    {
        var changed=ids.ToHashSet();
        foreach (var entry in TranscriptItems.Where(e=>e.IsAssistant && e.TurnId is not null && changed.Contains(e.TurnId)))
        {
            var text=owner.Transcript.FirstOrDefault(t=>t.TurnId==entry.TurnId && TranscriptPresentationPolicy.IsAssistant(t.Label))?.Text;
            if (text is null || text==entry.Text) continue;
            entry.SelectedExcerpt=null;
            entry.Complete(text);
        }
    }

    private async Task OpenThreadChangesAsync(ConversationSession owner)
    {
        bool Ready()=>!_disposed && ReferenceEquals(owner,_sessions.Active)
            && FindGeneration(owner.Id) is null && _shared.ChatQueue.Position(owner.Id) is null;
        if (!Ready())
        {
            SetNotice(UiLanguage.Pick("请等本轮结束后再核对。","Wait for the reply to finish before reviewing."),WarningText);
            return;
        }
        var changes=ChatRevisionPlan.Latest(owner);
        var source=owner.Transcript.LastOrDefault(m=>TranscriptPresentationPolicy.CanEdit(m.Label));
        if (changes.Count==0 || source is null) { RebuildChatAttachmentChips(); return; }
        var body=new StackPanel {Spacing=9};
        body.Children.Add(ChatNote(UiLanguage.Pick("你后来的更正　","Your correction   ")+source.Text));
        var dialog=ChatDialog(UiLanguage.Pick("核对前面的回答","Review earlier replies"),body,
            UiLanguage.Pick("修改所选回答","Apply selected"),UiLanguage.Pick("保持原样","Keep all"));
        var chosen=new HashSet<ChatThreadEdit>();
        dialog.IsPrimaryButtonEnabled=false;
        ThreadChoices(body,changes,chosen,()=>dialog.IsPrimaryButtonEnabled=chosen.Count>0);
        var result=await dialog.ShowAsync();
        if (result==ContentDialogResult.None || !Ready()) return;
        try
        {
            if (result==ContentDialogResult.Primary)
            {
                var revisions=_sessions.ApplyThreadEdits(owner,changes.Where(chosen.Contains).ToArray());
                SyncEditedEntries(owner,revisions.Select(v=>v.TurnId));
                TranscriptContentChanged();
                UpdateContinueButtonState();
                SetNotice(UiLanguage.Pick($"已更新 {revisions.Count} 条回答。", $"Updated {revisions.Count} replies."),MutedText);
                OfferRevisionUndo(owner,revisions);
            }
            owner.ReviewedCorrection=source.TurnId;
            RebuildChatAttachmentChips();
            PersistSessions();
            RefreshSessionPicker();
        }
        catch (InvalidOperationException ex) { SetNotice(ex.Message,WarningText); }
    }
}

