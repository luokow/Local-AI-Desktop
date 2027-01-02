using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static TextBox ChatField(string id, string header, string initial, int maxLength = 0, bool multiline = false)
        => Identify(new TextBox
        {
            Header = header, AcceptsReturn = multiline, MaxLength = maxLength,
            TextWrapping = multiline ? TextWrapping.Wrap : TextWrapping.NoWrap,
            Text = initial, MaxHeight = multiline ? 172 : 60,
        }, id);

    private static string LineEndingsOf(string original, string edited)
    {
        if (QuoteText(original) == QuoteText(edited)) return original;
        var newline = original.Contains("\r\n", StringComparison.Ordinal) ? "\r\n" : original.Contains('\r') ? "\r" : "\n";
        // TextBox uses CR internally. Preserve existing per-line endings on
        // unchanged rows, even for an imported file with mixed line endings.
        var lines = QuoteText(edited).Split('\r');
        var breaks = System.Text.RegularExpressions.Regex.Matches(original, @"\r\n|\r|\n");
        if (lines.Length != breaks.Count + 1) return edited.ReplaceLineEndings(newline);
        var builder = new System.Text.StringBuilder();
        for (int i = 0; i < lines.Length; ++i)
        {
            builder.Append(lines[i]);
            if (i < breaks.Count) builder.Append(breaks[i].Value);
        }
        return builder.ToString();
    }

    private bool CanRevise(ConversationSession owner, TranscriptEntry entry)
        => !_disposed && ReferenceEquals(owner, _sessions.Active) && TranscriptItems.Contains(entry)
           && entry.IsAssistant && !entry.IsStreaming && entry.TurnId is not null
           && _shared.ChatQueue.Position(owner.Id) is null && FindGeneration(owner.Id) is null;

    private async void ReviseAssistantMessage_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: TranscriptEntry entry }) return;
        var owner = _sessions.Active;
        if (!CanRevise(owner, entry))
        {
            if (entry.TurnId is null && !entry.IsStreaming && !_disposed)
                await ReviewUnmatchedTurnAsync(entry);
            else
                SetNotice(UiLanguage.Pick("请等本会话的任务结束再改稿。", "Wait for this chat to finish first."), WarningText);
            return;
        }
        await ReviseReplyAsync(owner, entry, entry.SelectedExcerpt);
    }

    private async Task ReviseReplyAsync(ConversationSession owner, TranscriptEntry entry, string? excerpt)
    {
        try { await EditAssistantDraftAsync(owner, entry, excerpt); }
        catch (OperationCanceledException) { }
        catch (Exception error)
        {
            if (!_disposed) SetNotice(UiLanguage.Pick("无法完成改稿。", "Could not finish the revision. ") + error.Message, WarningText);
        }
    }

    private async Task EditAssistantDraftAsync(ConversationSession owner, TranscriptEntry entry, string? selected)
    {
        var id = entry.TurnId!;
        var prior = owner.Revisions.LastOrDefault(r => r.TurnId == id);
        var msg = owner.History.FirstOrDefault(m => m.Role == "user" && m.TurnId == id);
        var prompt = msg?.Sources?.Prompt ?? owner.Transcript.FirstOrDefault(t => t.Label == "你" && t.TurnId == id)?.Text ?? "";
        var earlier = ChatRevisionPlan.EarlierQuestions(owner,id).ToList();
        if (msg?.Sources?.Reference is { } references)
            earlier.AddRange(references.Parts().Where(q=>q.Purpose=="decision").Select(q=>q.Excerpt));
        var original = entry.Text;
        var at = MarkdownPresentation.EditableSelectionStart(original, selected);
        var partial = at >= 0;
        // Ambiguity changes the editing surface, not the scope of a quick save.
        var hasSelection = !string.IsNullOrWhiteSpace(selected) && selected != original;
        var passage = partial ? selected! : original;
        var edited = passage;
        string Full(string replacement) => partial
            ? string.Concat(original.AsSpan(0,at),replacement.AsSpan(),original.AsSpan(at+passage.Length))
            : replacement;
        var reason = "";
        var detailed=false;
        while (CanRevise(owner,entry))
        {
            var header = partial ? UiLanguage.Pick("只修改选段", "Edit selected passage")
                : UiLanguage.Pick("回答正文", "Reply text");
            var edit = ChatField("ChatRevisionDraft", header, edited, multiline:true);
            edit.MinHeight = 146;
            edit.MaxHeight = 280;
            var note = ChatField("ChatRevisionReason", UiLanguage.Pick("修改原因或例外（可选）", "Reason or exception (optional)"), reason, 360);
            note.PlaceholderText = UiLanguage.Pick("如，提醒提前 25 分钟，周三访谈不动", "For example, leave Wednesday unchanged");
            var more = ChatCheck("ChatRevisionMore",
                UiLanguage.Pick("逐处核对或保存为约定", "Review changes or save a rule"), detailed);
            var summary = Identify(ChatNote(""), "ChatAutoAdjustments");
            var adjust = ChatCheck("ChatAutoLink", summary, true, stretch: true);
            adjust.Visibility = Visibility.Collapsed;
            var body = new StackPanel { Spacing = 8, Children = { edit, adjust } };
            if (!partial && hasSelection)
                body.Children.Add(ChatNote(UiLanguage.Pick("选段有重复或排版标记，请在全文中修改。",
                    "The selection repeats or includes formatting. Edit it in context.")));
            body.Children.Add(more);
            body.Children.Add(note);
            var dialog = ChatDialog(UiLanguage.Pick("修改回答", "Revise reply"), body, UiLanguage.Pick("保存", "Save"),
                prior is null ? null : UiLanguage.Pick("查看与撤销", "Review undo"));
            ChatRevisionPlan? quickPlan=null;
            int[] linked=[];
            void Validate()
            {
                var isDetailed=more.IsChecked==true;
                note.Visibility=isDetailed ? Visibility.Visible : Visibility.Collapsed;
                dialog.PrimaryButtonText=isDetailed ? UiLanguage.Pick("预览修改","Review changes") : UiLanguage.Pick("保存","Save");
                var changed=QuoteText(edit.Text)!=QuoteText(passage);
                dialog.IsPrimaryButtonEnabled=changed && (!string.IsNullOrWhiteSpace(edit.Text)
                    || (partial && !string.IsNullOrWhiteSpace(Full(edit.Text))));
                quickPlan=null;
                linked=[];
                adjust.Visibility=Visibility.Collapsed;
                // Only verified arithmetic within this answer is eligible for
                // one-click edits. Never change text outside an explicit selection.
                if (!dialog.IsPrimaryButtonEnabled || hasSelection || isDetailed || !original.Any(char.IsDigit)) return;
                var draft=LineEndingsOf(passage,edit.Text);
                quickPlan=ChatRevisionPlan.QuickAdjustment(original,draft,prompt,earlier);
                if (quickPlan is null) return;
                var verified=quickPlan.Changes;
                linked=verified.Select(c=>c.Start).ToArray();
                summary.Text=UiLanguage.Pick("同时调整本条回答　","Also update this reply   ")+
                    string.Join("、",verified.Select(x=>$"{x.Before} → {x.After}"));
                AutomationProperties.SetName(adjust,summary.Text);
                adjust.Visibility=Visibility.Visible;
            }
            edit.TextChanged += (_, _) => Validate();
            more.Checked+=(_,_)=>Validate();
            more.Unchecked+=(_,_)=>Validate();
            Validate();
            dialog.Opened += (_, _) =>
            {
                edit.Focus(FocusState.Programmatic);
                edit.Select(0,partial ? edit.Text.Length : 0);
            };
            var clicked = await dialog.ShowAsync();
            if (!CanRevise(owner,entry) || clicked == ContentDialogResult.None) return;
            if (clicked == ContentDialogResult.Secondary && prior is not null)
            {
                await UndoDraftAsync(owner,entry,prior);
                return;
            }
            edited = LineEndingsOf(passage,edit.Text);
            var draft = Full(edited);
            detailed=more.IsChecked==true;
            if (!detailed)
            {
                var apply=adjust.IsChecked==true && linked.Length>0 && quickPlan?.Draft==draft;
                var after=apply ? quickPlan!.Apply(linked) : draft;
                var accepted=apply ? quickPlan!.Changes
                    .Select(c=>$"{c.Before} → {c.After}    {c.Reason}").ToArray() : [];
                var saved = _sessions.Revise(owner,id,original,after,partial ? "修改选段" : "修改回答","once","","","",accepted);
                FinishRevision(entry,after,UiLanguage.Pick("已保存修改。","Changes saved."));
                OfferRevisionUndo(owner,[saved]);
                return;
            }
            reason = note.Text.Trim();
            var plan = ChatRevisionPlan.Analyze(original,draft,prompt,reason,earlier);
            if (!await ReviewDraftAsync(owner,entry,plan,prompt)) return;
        }
    }

    private async Task UndoDraftAsync(ConversationSession owner, TranscriptEntry entry, ChatRevision prior)
    {
        var rule = _sessions.ChatRules.FirstOrDefault(r => r.Id == prior.RuleId && r.SourceSession == owner.Id);
        var before = ChatField("ChatRevisionBefore", UiLanguage.Pick("恢复到这份原稿", "Restore this version"),prior.Before,multiline:true);
        before.IsReadOnly = true;
        var body = new StackPanel { Spacing = 8, Children = { ChatNote($"{prior.CreatedAt.LocalDateTime:g}  {prior.Reason}"), before } };
        if (prior.Changes?.Count > 0) body.Children.Add(ChatNote(string.Join("\n",prior.Changes)));
        if (rule is not null) body.Children.Add(ChatNote(rule.Revision == 1
            ? UiLanguage.Pick("也将撤回这次保存的约定。", "The rule saved with this edit will also be removed. ") + rule.Instruction
            : UiLanguage.Pick("约定后来单独改过，会保留最新设置。", "You changed this rule separately. It will be kept.")));
        var dialog = ChatDialog(UiLanguage.Pick("撤销这次修改", "Undo this revision"), body, UiLanguage.Pick("恢复原稿", "Restore"));
        if (await dialog.ShowAsync() != ContentDialogResult.Primary || !CanRevise(owner,entry)) return;
        if (!_sessions.UndoRevision(owner,prior.Id))
        {
            SetNotice(UiLanguage.Pick("回答已有其他变化，未覆盖新内容。", "The reply changed again. No content was replaced."), WarningText);
            return;
        }
        FinishRevision(entry,prior.Before,UiLanguage.Pick("已恢复修改前的回答。", "Previous reply restored."));
    }

    private void OfferRevisionUndo(ConversationSession owner, IReadOnlyList<ChatRevision> saved)
    {
        if (saved.Count == 0 || _disposed || !ReferenceEquals(owner, _sessions.Active)) return;
        OfferNoticeAction("UndoChatRevision", UiLanguage.Pick("撤销", "Undo"), () =>
        {
            if (_disposed || !ReferenceEquals(owner, _sessions.Active)) return Task.CompletedTask;
            if (FindGeneration(owner.Id) is not null || _shared.ChatQueue.Position(owner.Id) is not null ||
                !_sessions.UndoRevisions(owner, saved.Select(r=>r.Id).ToArray()))
            {
                SetNotice(UiLanguage.Pick("回答状态已变化，未覆盖新内容。", "The reply changed. Nothing was overwritten."), WarningText);
                return Task.CompletedTask;
            }
            SyncEditedEntries(owner, saved.Select(r=>r.TurnId));
            RefreshAfterRevision(UiLanguage.Pick("已撤销本次修改。", "Changes undone."));
            return Task.CompletedTask;
        });
    }

    private void FinishRevision(TranscriptEntry entry, string after, string notice)
    {
        entry.SelectedExcerpt = null;
        entry.Complete(after);
        RefreshAfterRevision(notice);
    }

    private void RefreshAfterRevision(string notice)
    {
        CaptureActiveSession();
        TranscriptContentChanged();
        RefreshSessionPicker();
        RebuildChatAttachmentChips();
        UpdateContinueButtonState();
        SetNotice(notice,MutedText);
        PersistSessions();
    }

    // Returning true revisits the same draft. Cancel always discards the preview.
    private async Task<bool> ReviewDraftAsync(ConversationSession owner, TranscriptEntry entry, ChatRevisionPlan plan, string prompt)
    {
        var body = new StackPanel { Spacing = 9 };
        var candidates = new StackPanel { Spacing = 6 };
        var preview = ChatField("ChatRevisionPreview", UiLanguage.Pick("采用后的稿子", "Resulting reply"), plan.Draft,multiline:true);
        preview.MinHeight = 86;
        preview.MaxHeight = 148;
        preview.IsReadOnly = true;
        var picked = new HashSet<int>();
        var count = 0;
        void AddChoice(ChatRelatedChange item)
        {
            var label = $"{item.Before} → {item.After}";
            var box = ChatCheck($"ChatLinkedChange_{count++}", ChatNote(label), false, stretch: true);
            AutomationProperties.SetName(box,label);
            box.Checked += (_,_) => { picked.Add(item.Start); preview.Text = plan.Apply(picked); };
            box.Unchecked += (_,_) => { picked.Remove(item.Start); preview.Text = plan.Apply(picked); };
            candidates.Children.Add(box);
            candidates.Children.Add(ChatNote(plan.Context(item) + "\n" + item.Reason));
        }
        foreach (var item in plan.Changes.Where(c => c.CanApply)) AddChoice(item);
        var instruction = ChatField("ChatRevisionInstruction", UiLanguage.Pick("以后怎样处理", "Instruction for similar requests"),
            plan.Instruction,600,true);
        var condition = ChatField("ChatRevisionTrigger",UiLanguage.Pick("提问含有任一关键词时使用", "Use if the prompt contains any of these terms"),
            plan.Trigger,120);
        condition.PlaceholderText = UiLanguage.Pick("如，周报、周小结", "For example, weekly report, weekly update");
        var project = ChatField("ChatRevisionProject",UiLanguage.Pick("本对话所属项目", "Project for this chat"),owner.Project,80);
        var scope = ChatChoice(UiLanguage.Pick("适用范围", "Scope"), "ChatRevisionScope",
            [("once",UiLanguage.Pick("仅这次修改", "This edit only")),
             ("project",UiLanguage.Pick("本项目的相似任务", "Similar tasks in this project")),
             ("global",UiLanguage.Pick("所有项目的相似任务", "Similar tasks in all chats"))],"once");
        scope.IsEnabled = !owner.IsTemporary;
        body.Children.Add(ChatNote(plan.Reason));
        var advisor = new StackPanel { Spacing = 5 };
        body.Children.Add(advisor);
        body.Children.Add(candidates);
        foreach (var group in plan.Changes.Where(c => !c.CanApply).GroupBy(c => c.Kind))
        {
            var keep = group.Key == "keep";
            var heading = keep ? UiLanguage.Pick("保持原样", "Keep unchanged") : UiLanguage.Pick("需核对，暂不修改", "Check manually");
            var rows = group.Select(c => plan.Context(c) + (keep ? "" : "\n" + c.Reason)).Distinct().Take(6);
            body.Children.Add(Identify(ChatNote(heading + "\n" + string.Join("\n",rows)), keep ? "ChatKeptPositions" : "ChatCheckPositions"));
        }
        var related=ChatRevisionPlan.ForEdit(owner,entry.TurnId!,plan.Original,plan.Draft,plan.Reason);
        var pickedRelated=new HashSet<ChatThreadEdit>();
        ThreadChoices(body,related,pickedRelated);
        var differences=ChatFactReview.Compare(plan.Original,plan.Draft);
        if (differences.Count>0)
            body.Children.Add(Identify(ChatNote(string.Join("\n",differences.Select(FactNotice))),"RevisionFactChanges"));
        body.Children.Add(preview);
        body.Children.Add(scope);
        body.Children.Add(project);
        body.Children.Add(condition);
        body.Children.Add(instruction);
        var scopeNote = ChatNote("");
        body.Children.Add(scopeNote);
        var dialog = ChatDialog(UiLanguage.Pick("确认改动", "Review changes"), body,
            UiLanguage.Pick("采用修改", "Apply changes"), UiLanguage.Pick("返回修改", "Back to editing"));
        void Validate()
        {
            var mode = ChoiceKey(scope);
            var save = mode != "once";
            var hasTrigger = condition.Text.Trim(' ', '、', ',', '，', ';', '；', '|').Length != 0;
            project.Visibility = mode == "project" ? Visibility.Visible : Visibility.Collapsed;
            instruction.Visibility = condition.Visibility = save ? Visibility.Visible : Visibility.Collapsed;
            dialog.PrimaryButtonText = save ? UiLanguage.Pick("采用并保存", "Apply and save") : UiLanguage.Pick("采用修改","Apply changes");
            dialog.IsPrimaryButtonEnabled = !save || (hasTrigger && !string.IsNullOrWhiteSpace(instruction.Text)
                && (mode != "project" || !string.IsNullOrWhiteSpace(project.Text)));
            scopeNote.Text = save ? UiLanguage.Pick("只保存上面的约定。请确认里面没有本次专用的名字、金额或日期。可从「更多」里的「项目与约定」修改或停用。",
                "Check that the instruction contains no one-off details. Manage it in More > Projects and rules.")
                : UiLanguage.Pick("只更新此稿。上版可在这条回答的修改入口恢复。", "Only this draft changes. Reopen the edit action to undo.");
        }
        scope.SelectionChanged += (_,_) => Validate();
        project.TextChanged += (_,_) => Validate();
        condition.TextChanged += (_,_) => Validate();
        instruction.TextChanged += (_,_) => Validate();
        AttachRevisionAdvisor(dialog,advisor,plan,prompt,advice =>
        {
            plan = plan with { Changes = [.. plan.Changes, .. advice.Suggestions] };
            foreach (var option in advice.Suggestions) AddChoice(option);
            // Never overwrite a manual correction, a computed reminder or price.
            if (condition.Text == plan.Trigger && advice.Trigger.Length > 0 && plan.Trigger.Length == 0)
                condition.Text = advice.Trigger;
            if (instruction.Text == plan.Instruction && advice.Instruction.Length > 0
                && !plan.Changes.Any(c => c.Kind == "linked") && plan.Instruction != plan.Reason)
                instruction.Text = advice.Instruction;
            Validate();
        });
        Validate();
        var action = await dialog.ShowAsync();
        if (!CanRevise(owner, entry)) return false;
        if (action != ContentDialogResult.Primary) return action == ContentDialogResult.Secondary;
        var after = plan.Apply(picked);
        var accepted = plan.Changes.Where(c => c.CanApply && picked.Contains(c.Start))
            .Select(c => $"{c.Before} → {c.After}    {c.Reason}").ToArray();
        var firstRevision = owner.Revisions.Count;
        var revision = _sessions.ReviseWithLinks(owner,entry.TurnId!,plan.Original,after,plan.Reason,ChoiceKey(scope),project.Text,
            condition.Text,instruction.Text,accepted,related.Where(pickedRelated.Contains).ToArray());
        SyncEditedEntries(owner,pickedRelated.Select(c=>c.TurnId));
        var saved = owner.Revisions.Skip(firstRevision).ToArray();
        FinishRevision(entry,after,revision.RuleId is null
            ? UiLanguage.Pick($"已保存 {saved.Length} 条回答的修改。",$"Saved changes to {saved.Length} replies.")
            : UiLanguage.Pick("已保存修改和约定。撤销将同时撤回约定。","Changes and rule saved. Undo removes both."));
        OfferRevisionUndo(owner,saved);
        return false;
    }
}
