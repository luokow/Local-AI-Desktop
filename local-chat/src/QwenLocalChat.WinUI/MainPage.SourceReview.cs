using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    // For a single either/or question let the user pick the answer directly.
    // Reuse the full review for changed snapshots, retained terms, multi-way
    // conflicts and anyone who wants to combine or reselect the passages.
    private async Task<(bool Handled,ChatReference? Selected)> ChooseQuotePairAsync(
        List<ChatReference> items,IReadOnlySet<int> issues)
    {
        if (issues.Count is <1 or >2 || issues.Any(i=>items[i].Retained is not null ||
            items[i].Changed(_sessions.Sessions))) return default;
        var left=issues.Min();
        var right=issues.Max();
        var first=items[left];
        var later=ChatReferenceReview.Later(first,_sessions.Sessions);
        var update=left==right;
        ChatReference second;
        string question;
        if (update)
        {
            if (later.Count!=1 || later[0].Retained is not null) return default;
            second=later[0];
            if (ChatReferenceReview.Conflicts(items.Select((q,i)=>i==left ? second : q).ToArray()).Count!=0)
                return default;
            question=UiLanguage.Pick($"《{first.Title}》后文有变动。",$"A later message in {first.Title} may change this.");
        }
        else
        {
            var differences=ChatReferenceReview.Conflicts(items);
            second=items[right];
            if (differences.Count!=1 || later.Count!=0 || ChatReferenceReview.Later(second,_sessions.Sessions).Count!=0)
                return default;
            var fields=string.Join(" / ",differences[0].Fields.Select(DisplayFact));
            question=UiLanguage.Pick($"两份资料的{fields}不同。",$"These sources differ in {fields}.");
        }

        var body=new StackPanel {Spacing=8};
        body.Children.Add(Identify(ChatNote(question),"QuoteConflict"));
        body.Children.Add(ChatNote(update ? UiLanguage.Pick("原先","Original") : $"1   《{first.Title}》"));
        body.Children.Add(Identify(ChatNote(first.Excerpt),$"ReferencePreview_{left}"));
        body.Children.Add(Identify(ChatNote(update ? UiLanguage.Pick("后文","Later") : $"2   《{second.Title}》"),
            update ? $"QuoteUpdate_{left}" : $"QuoteHeading_{right}"));
        body.Children.Add(Identify(ChatNote(second.Excerpt),update ? $"QuoteLater_{left}_1" : $"ReferencePreview_{right}"));
        body.Children.Add(Identify(ChatNote(UiLanguage.Pick("选定后直接发送，其他引用保持不变。",
            "Send with your choice and keep the other references.")),"QuoteQuickNote"));
        var more=MaterialAction(UiLanguage.Pick("逐项调整…","Review details…"),"QuoteReviewMore");
        body.Children.Add(more);

        static string? ClockLabel(ChatReference quote)
        {
            var times=ChatFacts.Read(quote.Excerpt).GetValueOrDefault("time");
            if (times is not {Count:1}) return null;
            var value=times.Single();
            return value.Length==4 && value[1]==':' ? "0"+value : value;
        }
        var a=ClockLabel(first);
        var b=ClockLabel(second);
        var clocks=a is {Length:<=8} && b is {Length:<=8} && a!=b;
        var dialog=ChatDialog(UiLanguage.Pick("这次用哪一条？","Which one should I use?"),body,
            clocks ? UiLanguage.Pick($"用 {a}",$"Use {a}") : update ? UiLanguage.Pick("用原先的","Original") : UiLanguage.Pick("用第一份","First"),
            clocks ? UiLanguage.Pick($"用 {b}",$"Use {b}") : update ? UiLanguage.Pick("用后文","Later") : UiLanguage.Pick("用第二份","Second"));
        var details=false;
        more.Click+=(_,_)=>{details=true;dialog.Hide();};
        var result=await dialog.ShowAsync();
        if (details) return default;
        if (result==ContentDialogResult.None) return (true,null);
        var useSecond=result==ContentDialogResult.Secondary;
        if (update) items[left]=useSecond ? second : first;
        else items.RemoveAt(useSecond ? left : right);
        return (true,ChatReference.Combine(items));
    }

    // The final review works on a local copy. A cancelled picker cannot
    // corrupt a historical edit or overwrite an unrelated composer draft.
    private async Task<bool> ReviewQuotesAsync(ChatReference initial, bool sending, TranscriptEntry? editing = null,
        IReadOnlySet<int>? reviewOnly = null)
    {
        var owner = _sessions.Active;
        var items = initial.Parts().ToList();
        bool Active() => !_disposed && ReferenceEquals(owner, _sessions.Active)
            && (editing is null || (editing.IsEditing && TranscriptItems.Contains(editing)));
        if (sending && reviewOnly is not null)
        {
            var (handled,selected)=await ChooseQuotePairAsync(items,reviewOnly);
            if (!Active()) return false;
            if (handled)
            {
                if (selected is null) return false;
                if (editing is not null) editing.SetEditQuote(selected);
                else SetReferenceDraft(selected);
                return true;
            }
        }
        while (Active())
        {
            var body = new StackPanel { Spacing = 10 };
            var status = Identify(ChatNote(""),"QuoteConflict");
            var dialog = ChatDialog(UiLanguage.Pick("核对本次引用","Review quotes"),body,
                sending ? UiLanguage.Pick("按选择发送","Send selected") : UiLanguage.Pick("保留选择","Apply"),
                UiLanguage.Pick("再加一段","Add passage"));
            var editIndex = -1;
            var slots = new List<(ComboBox Choice, List<ChatReference?> Options)>();
            List<ChatReference?> Current() => slots.Select(s=>s.Options[Math.Max(0,s.Choice.SelectedIndex)]).ToList();

            void Review()
            {
                var included=Current().Select((r,i)=>(Reference:r,Index:i)).Where(x=>x.Reference is not null).ToList();
                var changes=ChatReferenceReview.Conflicts(included.Select(x=>x.Reference!).ToList());
                var issues=changes.Select(d=>
                {
                    var left=included[d.Left].Index+1;
                    var right=included[d.Right].Index+1;
                    var fields=string.Join(" / ",d.Fields.Select(DisplayFact));
                    return UiLanguage.Pick($"第 {left}、{right} 份的{fields}不同。", $"Sources {left} and {right} differ in {fields}.");
                });
                status.Text = changes.Count==0
                    ? UiLanguage.Pick($"将使用 {included.Count} 段。可单独换用原文或移除。",
                        $"{included.Count} selected. You can change or remove each passage.")
                    : string.Join("\n",issues) + "\n" + UiLanguage.Pick(
                        "请核对适用对象。要比较两个版本可以都留，否则请移除不用的那份。",
                        "Check which applies. Keep both for comparison, or remove the one you do not need.");
                dialog.IsPrimaryButtonEnabled = !sending || included.Count>0;
            }

            body.Children.Add(status);
            for (int i=0; i<items.Count; i++)
            {
                int slot=i;
                var q=items[slot];
                var missing=q.Changed(_sessions.Sessions);
                var updates=ChatReferenceReview.Later(q,_sessions.Sessions);
                var panel = new StackPanel { Spacing=6 };
                var heading=ChatNote($"{slot+1}   《{q.Title}》   {q.Speaker}  ·  {ReferencePurposeLabel(q.Purpose)}");
                heading.FontWeight=Microsoft.UI.Text.FontWeights.SemiBold;
                panel.Children.Add(heading);
                var preview=Identify(ChatNote(q.Evidence), $"ReferencePreview_{slot}");
                panel.Children.Add(preview);
                if (missing) panel.Children.Add(Identify(ChatNote(UiLanguage.Pick(
                    "原消息已变化或不可用，以上为保存的副本。","Source changed or unavailable. This is the saved copy.")),
                    $"ReferenceChanged_{slot}"));
                if (updates.Count>0)
                    panel.Children.Add(Identify(ChatNote(UiLanguage.Pick(
                        "后文有新的说法，请确认是否与本次有关。","Later messages may change this decision. Check which applies.")),
                        $"QuoteUpdate_{slot}"));
                var options = new List<ChatReference?> { q };
                var labels = new List<(string,string)> { ("keep",UiLanguage.Pick("保留选段","Keep selected passage")) };
                foreach (var later in updates)
                {
                    var number=options.Count;
                    panel.Children.Add(Identify(ChatNote(UiLanguage.Pick($"后文 {number}　", $"Later {number}   ")+later.Excerpt),
                        $"QuoteLater_{slot}_{number}"));
                    labels.Add(($"later{number}",later.Retained is null
                        ? UiLanguage.Pick($"改用后文 {number}", $"Use later passage {number}")
                        : UiLanguage.Pick($"按后文 {number} 更正，保留原条件",$"Use update {number} with retained terms")));
                    options.Add(later);
                    if (later.Retained is not null)
                    {
                        panel.Children.Add(Identify(ChatNote(UiLanguage.Pick("后文沿用原条件。选择保留时会同时带上这段已选原文。",
                            "The update refers to earlier terms. Keeping them includes the selected passage above.")),
                            $"QuoteTerms_{slot}_{number}"));
                        labels.Add(($"only{number}",UiLanguage.Pick($"只带后文 {number}",$"Only update {number}")));
                        options.Add(later with {Retained=null});
                    }
                }
                if (q.Retained is not null)
                {
                    labels.Add(("only",UiLanguage.Pick("去掉原条件，只带更正","Keep only the correction")));
                    options.Add(q with {Retained=null});
                }
                labels.Add(("drop",UiLanguage.Pick("移除这份","Remove this passage")));
                options.Add(null);
                var combo = ChatChoice(UiLanguage.Pick($"第 {slot+1} 份", $"Source {slot+1}"), $"ReferenceDisposition_{slot}",labels,"keep");
                slots.Add((combo,options));
                combo.SelectionChanged+=(_,_)=> Review();
                panel.Children.Add(combo);
                var change=MaterialAction(UiLanguage.Pick("重选文字或用途","Edit excerpt or purpose"),$"ReferenceChange_{slot}");
                change.Click+=(_,_)=>{ editIndex=slot;dialog.Hide(); };
                panel.Children.Add(change);
                // Keep unaffected passages in the result without making them
                // additional decisions. A manual review still shows everything.
                if (reviewOnly is null || reviewOnly.Contains(slot))
                    body.Children.Add(new Border { Child=panel, Padding=new Thickness(0,6,0,6) });
            }
            Review();
            var outcome=await dialog.ShowAsync();
            if (!Active()) return false;
            var selected=Current();
            if (editIndex>=0 || outcome==ContentDialogResult.Secondary)
            {
                var item=editIndex<0 ? null : selected[editIndex] ?? items[editIndex];
                var (_,choice)=await PickReferenceAsync(item,false,item is null ? new ChatReferenceIntent("","raw") : null,
                    editing:editing);
                if (choice is not null)
                {
                    if (editIndex<0) selected.Add(choice);
                    else selected[editIndex]=choice;
                }
                items=selected.OfType<ChatReference>().ToList();
                reviewOnly=null;
                continue;
            }
            if (outcome!=ContentDialogResult.Primary) return false;
            var ready=ChatReference.Combine(selected.OfType<ChatReference>());
            if (sending && ready is null) return false;
            if (editing is not null) editing.SetEditQuote(ready);
            else SetReferenceDraft(ready);
            return true;
        }
        return false;
    }

    private static string DisplayFact(string key) => key switch
    {
        "time" => UiLanguage.Pick("时间","time"),
        "day" or "date" => UiLanguage.Pick("日期","date"),
        "room" or "place" => UiLanguage.Pick("地点","location"),
        "money" => UiLanguage.Pick("金额","price"),
        "person" => UiLanguage.Pick("人名","person"),
        "organization" => UiLanguage.Pick("单位","organization"),
        "quote" => UiLanguage.Pick("原话","quotation"),
        "amount" => UiLanguage.Pick("数量或单位","quantity or units"),
        _ => UiLanguage.Pick("内容","details")
    };

    private async Task<ContentDialogResult> PrepareQuotesAsync(ConversationSession owner, string text,
        TranscriptEntry? editing=null, bool skipMissing=false)
    {
        // An API edit, like an initial API submission, uses only explicit selections.
        // SendChatApiAsync validates the saved selections and asks for approval.
        if (editing is not null && owner.ApiScopeId is not null) return ContentDialogResult.Primary;
        if (owner.IsTemporary && owner.DraftReference is null && editing?.EditQuote is null) return ContentDialogResult.Primary;
        var intents=ChatReferenceSearch.ParseFor(text,owner,_sessions.Sessions);
        var original=editing is null ? owner.DraftReference : editing.EditQuote;
        var saved=original;
        if (editing is not null)
        {
            // A deliberate removal in the editor takes precedence over the prompt.
            if (editing.ReviewedSavedQuote && saved is null) return ContentDialogResult.Primary;
            if (editing.EditText==editing.Text && saved is null) return ContentDialogResult.Primary;
            if (!editing.ReviewedSavedQuote && editing.EditText!=editing.Text)
                saved=ChatReferenceSearch.ForEdit(saved,ChatReferenceSearch.ParseFor(editing.Text,owner,_sessions.Sessions),intents,text);
        }
        if (saved is null && intents.Count==0)
        {
            if (editing is not null)
            {
                if (original is not null) editing.SetEditQuote(null);
                return ContentDialogResult.Primary;
            }
            if(text.Trim()!="@") return ContentDialogResult.Primary;
            if (await EditReferenceAsync(null,false,new ChatReferenceIntent("","raw"))==ContentDialogResult.Primary)
            {
                InputBox.Text="";
                CaptureActiveSession();
                PersistSessions();
            }
            return ContentDialogResult.None;
        }
        saved=ChatReferenceSearch.ForRequest(saved,text,intents);
        var selected=saved?.Parts().ToList() ?? [];
        // Decide the clear sources first. Keep the results local until the
        // uncertain ones have been resolved; Cancel leaves the composer intact.
        var requested=ChatReferenceSearch.Missing(intents,saved);
        if (requested.Length>0 && editing is { SentReference: { } sent } && original is not null
            && (editing.ReviewedSavedQuote
                || owner.QuestionDraft is { SourcesChanged: true } draft && draft.TurnId==editing.TurnId
                || owner.RetryEdit is { } retry && retry.TurnId==editing.TurnId))
        {
            // Compare the actual selections before inferring any new use.
            // A stopped edit has a retry instead of a draft. Its remaining
            // sources still need review, but the removed ones stay removed.
            var removed=ChatReferenceSearch.Missing(intents,original)
                .Except(ChatReferenceSearch.Missing(intents,sent));
            requested=requested.Except(removed).ToArray();
        }
        var pending=requested
            .Select(intent=>(Intent:intent,Source:ChatReferenceSearch.Automatic(owner,_sessions.Sessions,intent))).ToArray();
        var missing = pending.Where(p => p.Source is null &&
            ChatReferenceSearch.Choices(owner, _sessions.Sessions, p.Intent).Count == 0)
            .Select(p => p.Intent).ToHashSet();
        if (missing.Count > 0 && !skipMissing)
        {
            OfferSkipMissing(owner, editing, text, missing.Select(i=>i.Query).Distinct().ToArray(),
                saved is not null || pending.Length > missing.Count);
            return ContentDialogResult.None;
        }
        var unresolved=pending.Count(p=>p.Source is null && !missing.Contains(p.Intent));
        var index=0;
        foreach (var part in pending)
        {
            if (part.Source is not null) { selected.AddRange(part.Source.Parts()); continue; }
            if (missing.Contains(part.Intent)) continue;
            var single=saved is null && pending.Length-missing.Count==1;
            index++;
            var title=single ? null : unresolved==1
                ? UiLanguage.Pick("选择引用","Choose a source")
                : UiLanguage.Pick($"选择引用  {index} / {unresolved}", $"Choose source  {index} / {unresolved}");
            var (result,choice)=await PickReferenceAsync(null,false,part.Intent,sending:single,editing:editing,step:title,projectOnly:true);
            if (result==ContentDialogResult.None || _disposed || !ReferenceEquals(owner,_sessions.Active))
                return ContentDialogResult.None;
            if (single && result==ContentDialogResult.Secondary)
            {
                editing?.SetEditQuote(null);
                return result;
            }
            if (choice is not null) selected.Add(choice);
        }

        var ready=ChatReference.Combine(selected);
        if (ready is null)
        {
            if (missing.Count == 0) return ContentDialogResult.None;
            editing?.SetEditQuote(null);
            return ContentDialogResult.Secondary;
        }
        var reviewed=editing?.ReviewedSavedQuote==true && selected.SequenceEqual(original?.Parts() ?? []);
        if (!reviewed && ready is { Count:1, Retained:null } && ready.Resolve(_sessions.Sessions) is null && !ready.IsWeb)
            return await EditReferenceAsync(ready,false,sending:true,editing:editing);
        if (!reviewed || ready.Count>1)
        {
            var issues=ChatReferenceSearch.ReviewIndices(ready,_sessions.Sessions,text);
            if (issues.Count>0)
                return await ReviewQuotesAsync(ready,true,editing,issues) ? ContentDialogResult.Primary : ContentDialogResult.None;
        }
        if (!selected.SequenceEqual(original?.Parts() ?? []))
        {
            if (editing is not null) editing.SetEditQuote(ready,reviewed:false);
            else SetReferenceDraft(ready);
        }
        return ContentDialogResult.Primary;
    }
}
