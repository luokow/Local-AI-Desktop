using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static string ProgressTitle(string key) => key switch
    {
        "goal" => UiLanguage.Pick("当前目标","Goal"),
        "done" => UiLanguage.Pick("已完成","Done"),
        "confirmed" => UiLanguage.Pick("已确认","Confirmed"),
        "paused" => UiLanguage.Pick("暂缓","On hold"),
        _ => UiLanguage.Pick("下一步","Next step")
    };

    private void AddProgressChip()
    {
        var owner=_sessions.Active;
        if (owner.TaskProgress is not { } progress) return;
        var text=progress.Mode switch
        {
            "pause" => UiLanguage.Pick("会话进度已停用","Progress paused"),
            "once" => UiLanguage.Pick("本轮跳过进度","Skip progress once"),
            _ when progress.NeedsReview(owner) => UiLanguage.Pick("核对会话进度","Check progress"),
            _ => (progress.Value("next").Length>0 ? UiLanguage.Pick("下一步  ","Next  ")
                : UiLanguage.Pick("会话进度  ","Progress  ")) + ConversationSession.ShortTitle(progress.Summary,22)
        };
        var button=MaterialAction(text,"ReviewChatProgress");
        button.Content=new TextBlock {Text=text,MaxWidth=228,TextTrimming=TextTrimming.CharacterEllipsis};
        ToolTipService.SetToolTip(button,string.Join("\n",ChatProgress.Keys.Where(k=>progress.Value(k).Length>0)
            .Select(k=>ProgressTitle(k)+"  "+progress.Value(k))));
        button.Click+=ChatProgressMenu_Click;
        ChatAttachmentsHost.Items.Add(button);
    }

    private async void ChatProgressMenu_Click(object sender,RoutedEventArgs e)
        => await EditProgressAsync(_sessions.Active,false);

    private async Task<(bool Proceed,ChatProgress? Temporary)> PrepareProgressAsync(ConversationSession owner,string message)
    {
        if (!ChatProgress.Resuming(message)) return (true,null);
        var ignoreHistory=_skipMemoryOnce.Contains(owner.Id);
        if (owner.TaskProgress is { } progress)
        {
            if (!progress.InUse || (!progress.NeedsReview(owner,ignoreHistory) && !progress.UnclearNextStep(message))) return (true,null);
        }
        else
        {
            var temporary=ChatProgress.ResumeContext(owner,message,ignoreHistory);
            if (temporary is null || !temporary.UnclearNextStep(message)) return (true,temporary);
        }
        ChatProgress? resolved=null;
        var proceed=await EditProgressAsync(owner,true,p=>resolved=p);
        return (proceed,resolved);
    }

    private void SaveProgress(ConversationSession owner,ChatProgress? progress)
    {
        owner.TaskProgress=progress;
        owner.ProgressDismissed=progress is null;
        owner.UpdatedAt=DateTimeOffset.Now;
        CaptureActiveSession();
        _sessions.ApplySort();
        RebuildChatAttachmentChips();
        PersistSessions();
        RefreshSessionPicker();
    }

    private async Task<bool> EditProgressAsync(ConversationSession owner,bool resuming,Action<ChatProgress>? useOnce=null)
    {
        bool Active()=>!_disposed && ReferenceEquals(owner,_sessions.Active);
        var saved=owner.TaskProgress;
        var draft=saved ?? (owner.ProgressDismissed ? new ChatProgress() : ChatProgress.Suggest(owner));
        var ignoreHistory=resuming && _skipMemoryOnce.Contains(owner.Id);
        var updates=ignoreHistory ? null : saved?.Updates(owner);
        var origins=draft.Origins is null ? new Dictionary<string,ChatReference>() : new(draft.Origins);
        var body=new StackPanel {Spacing=10};
        var nextUnclear=resuming && draft.UnclearNextStep(InputBox.Text);
        var temporary=resuming && saved is null;
        body.Children.Add(ChatNote(resuming
            ? nextUnclear ? UiLanguage.Pick("这次先做哪一件？","What should I do first?")
                : UiLanguage.Pick("有新的说法，核对有变化的部分即可。","Only the changed details need checking.")
            : saved is null && !draft.IsEmpty
            ? UiLanguage.Pick("按你在本会话写下的进度整理。保存后可随时更正、暂停或移除。",
                "Suggestions from your own messages in this chat. Check the sources and keep only what you need.")
            : UiLanguage.Pick("只用于这段对话。可留空，写下次说“继续”时需要的内容。暂缓的事项不会当作下一步。",
                "Only for this chat. Keep what you need to resume. Entries on hold stay separate from the next step.")));
        var mode=ChatChoice(UiLanguage.Pick("使用范围","Use progress"),"ProgressMode",[
            ("use",UiLanguage.Pick("随本会话发送","Use in this chat")),
            ("once",UiLanguage.Pick("仅下一条消息不带进度","Skip the next message")),
            ("pause",UiLanguage.Pick("保存但停用","Save without using"))],draft.Mode);
        if (!resuming) body.Children.Add(mode);
        var dialog=ChatDialog(nextUnclear ? ProgressTitle("next") : UiLanguage.Pick("会话进度","Chat progress"),body,
            temporary ? UiLanguage.Pick("按这一步继续","Continue") : resuming ? UiLanguage.Pick("保存并发送","Save and send") : UiLanguage.Pick("保存","Save"),
            resuming ? UiLanguage.Pick("本轮不带","Skip this time")
                : saved is null ? null : UiLanguage.Pick("移除进度","Remove"));
        var fields=new Dictionary<string,TextBox>();
        void Check()=>dialog.IsPrimaryButtonEnabled=fields.Values.Any(f=>!string.IsNullOrWhiteSpace(f.Text))
            && (!nextUnclear || !fields.TryGetValue("next",out var next)
                || next.Text.Trim()!=draft.Value("next") && !string.IsNullOrWhiteSpace(next.Text));
        foreach (var k in ChatProgress.Keys)
        {
            if (resuming && !(k=="next" && nextUnclear) && string.IsNullOrEmpty(updates?.Value(k))
                && (!origins.TryGetValue(k,out var old) || old?.Resolve([owner]) is not null)) continue;
            var section=new StackPanel {Spacing=4};
            var input=ChatField("Progress"+char.ToUpperInvariant(k[0])+k[1..],ProgressTitle(k),draft.Value(k),multiline:true);
            input.MinHeight=38;
            input.MaxHeight=118;
            fields[k]=input;
            section.Children.Add(input);
            if (temporary)
            {
                body.Children.Add(section);
                input.TextChanged+=(_,_)=>Check();
                continue;
            }
            var note=Identify(ChatNote(""),"ProgressOrigin_"+k);
            note.Opacity=.82;
            ReadingTypography.SetInterfaceSize(note, 12);
            note.MaxLines=2;
            note.TextTrimming=TextTrimming.CharacterEllipsis;
            void UpdateOrigin()
            {
                var origin=origins.GetValueOrDefault(k);
                if (origin is null || origin.SessionId!=owner.Id || input.Text.Trim()!=origin.Excerpt)
                {
                    note.Visibility=Visibility.Collapsed;
                    return;
                }
                var source=origin.Resolve([owner]);
                var raw=source is null
                    ? UiLanguage.Pick("原话已变或已移除，核对后保存为手填进度。","Source changed or removed. Save to keep as a manual note.")
                    : UiLanguage.Pick($"你的第 {origin.Row+1} 条记录　",$"Your message at row {origin.Row+1}   ")+source.Text;
                note.Visibility=Visibility.Visible;
                note.Text=raw;
                ToolTipService.SetToolTip(note,raw);
            }
            section.Children.Add(note);
            UpdateOrigin();
            input.TextChanged+=(_,_)=>{ UpdateOrigin(); Check(); };
            if (updates is not null && updates.Value(k).Length>0)
            {
                var merged=updates.Origins?.TryGetValue(k,out var basis)==true && basis.Excerpt!=updates.Value(k);
                var label=merged ? UiLanguage.Pick("合并后请核对　","Check merged text   ") : UiLanguage.Pick("后来说过　","Later message   ");
                var candidate=Identify(ChatNote(label+updates.Value(k)),"ProgressNew_"+k);
                section.Children.Add(candidate);
                var take=MaterialAction(UiLanguage.Pick("改用这条","Use this update"),"ProgressUse_"+k);
                take.Click+=(_,_)=>
                {
                    if (updates.Origins?.TryGetValue(k,out var from)==true) origins[k]=from;
                    input.Text=updates.Value(k);
                    UpdateOrigin();
                    candidate.Visibility=take.Visibility=Visibility.Collapsed;
                };
                section.Children.Add(take);
            }
            body.Children.Add(section);
        }
        Check();
        var outcome=await dialog.ShowAsync();
        if (!Active() || outcome==ContentDialogResult.None) return false;
        if (outcome==ContentDialogResult.Secondary)
        {
            if (resuming)
            {
                if (saved is not null) SaveProgress(owner,saved with { Mode="once" });
                return true;
            }
            var remove=new StackPanel { Spacing=8 };
            remove.Children.Add(Identify(ChatNote(UiLanguage.Pick("只移除会话进度，保留消息、草稿和本会话指令。",
                "Remove only progress. Keep messages, drafts and chat instructions.")),"RemoveProgressInfo"));
            if (await ChatDialog(UiLanguage.Pick("移除会话进度","Remove progress"),remove,
                UiLanguage.Pick("确认移除","Remove")).ShowAsync()!=ContentDialogResult.Primary || !Active()) return false;
            SaveProgress(owner,null);
            return true;
        }
        var updated=draft with {Mode=ChoiceKey(mode),Origins=origins};
        foreach (var (key,box) in fields) updated=updated.With(key,box.Text.Trim());
        if (temporary) useOnce?.Invoke(updated);
        else
        {
            var progress=updated.Seal(owner);
            // Clarifying a saved field did not review suggestions hidden for this turn.
            if (ignoreHistory) progress=progress with {SeenRows=draft.SeenRows, SeenUser=draft.SeenUser};
            SaveProgress(owner,progress);
        }
        return true;
    }
}
