using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using QwenLocalChat.Core;
using Windows.ApplicationModel.DataTransfer;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private void AddManuscriptChip()
    {
        if (_sessions.Active.Manuscript is not { HasWork:true } book) return;
        var count=book.Parts.Count;
        var label=count>0 ? UiLanguage.Pick($"当前稿 · {count} 段",$"Draft · {count} sections")
            : UiLanguage.Pick("当前稿可撤销","Undo draft change");
        var button=MaterialAction(label,"ReviewManuscript");
        button.Click+=ChatManuscriptMenu_Click;
        ChatAttachmentsHost.Items.Add(button);
    }

    private void SaveManuscript(ConversationSession owner,ChatManuscript draft)
    {
        if (_disposed || !ReferenceEquals(owner,_sessions.Active)) return;
        owner.Manuscript=draft.HasWork ? draft : null;
        owner.UpdatedAt=DateTimeOffset.Now;
        _sessions.ApplySort();
        RebuildChatAttachmentChips();
        PersistSessions();
        RefreshSessionPicker();
    }

    private static string[] ManuscriptChecks(ConversationSession owner,ChatManuscript draft)
    {
        var issues=new List<string>();
        if (owner.TaskProgress is {InUse:true} progress)
            issues.AddRange(ChatFactReview.Compare(progress.Value("confirmed"),draft.Text)
                .Select(c=>UiLanguage.Pick("已确认　","Confirmed   ")+FactNotice(c)));
        for (var i=0;i<draft.Parts.Count;i++)
        {
            var part=draft.Parts[i];
            var label=UiLanguage.Pick($"第 {i+1} 段　",$"Section {i+1}   ");
            if (part.Source.Resolve([owner]) is null)
                issues.Add(label+UiLanguage.Pick("原消息已改动或不在此处，稿件保留摘录副本。","The source changed or was removed. The saved copy is intact."));
            issues.AddRange(ChatFactReview.Compare(part.Source.Excerpt,part.Text,true).Select(c=>label+FactNotice(c)));
        }
        return issues.Distinct().ToArray();
    }

    private async void ChatManuscriptMenu_Click(object sender,RoutedEventArgs e)
    {
        try { await ManageManuscriptAsync(_sessions.Active); }
        catch (OperationCanceledException) { }
        catch (Exception error)
        {
            if (!_disposed) SetNotice(UiLanguage.Pick("未能完成当前稿操作。","Could not finish the draft action. ")+error.Message,WarningText);
        }
    }

    private async Task ManageManuscriptAsync(ConversationSession owner)
    {
        bool Active()=>!_disposed && ReferenceEquals(owner,_sessions.Active);
        int index=0;
        while (Active())
        {
            var book=owner.Manuscript ?? ChatManuscript.Empty;
            var panel=new StackPanel {Spacing=9};
            var preview=ChatField("ManuscriptBody",UiLanguage.Pick("正文预览","Preview"),book.Text,multiline:true);
            preview.MinHeight=112;
            preview.MaxHeight=184;
            preview.IsReadOnly=true;
            preview.PlaceholderText=UiLanguage.Pick("从不同轮次选取开头、表格和结尾。这里只保存摘录，原回答不会变。",
                "Collect an opening, a table or a closing from different replies. The originals stay intact.");
            var picker=ChatChoice(UiLanguage.Pick("选中一段","Section"),"ManuscriptPart",[],"");
            var partCards=Identify(new ListView
            {
                CanDragItems=true, CanReorderItems=true, AllowDrop=true, SelectionMode=ListViewSelectionMode.Single,
                MaxHeight=180, IsItemClickEnabled=true,
            },"ManuscriptPartCards");
            var provenance=Identify(ChatNote(""),"ManuscriptOrigin");
            ReadingTypography.SetInterfaceSize(provenance, 12);
            provenance.Opacity=.84;
            var bodyNote=Identify(ChatNote(""),"ManuscriptCheck");
            var add=MaterialAction(UiLanguage.Pick("选段加入","Add excerpt"),"ManuscriptAdd");
            var undo=MaterialAction(UiLanguage.Pick("撤销一步","Undo"),"ManuscriptUndo");
            var origin=MaterialAction(UiLanguage.Pick("看原句","Source"),"ManuscriptSource");
            var toVideo=MaterialAction(UiLanguage.Pick("用当前稿起视频草稿","Start video draft from current draft"),"CreateVideoDraftFromManuscript");
            var up=MaterialAction(UiLanguage.Pick("上移","Up"),"ManuscriptUp");
            var down=MaterialAction(UiLanguage.Pick("下移","Down"),"ManuscriptDown");
            var remove=MaterialAction(UiLanguage.Pick("移除这段","Remove section"),"ManuscriptRemove");
            var clear=MaterialAction(UiLanguage.Pick("清除当前稿和撤销记录…","Clear draft and undo history…"),"ManuscriptClear");
            var actions=new StackPanel {Orientation=Orientation.Horizontal,Spacing=7,Children={add,undo,origin}};
            if (VideoModeItem.Visibility == Visibility.Visible) actions.Children.Add(toVideo);
            var ordering=new StackPanel {Orientation=Orientation.Horizontal,Spacing=7,Children={up,down,remove}};
            panel.Children.Add(actions);
            panel.Children.Add(partCards);
            panel.Children.Add(picker);
            panel.Children.Add(provenance);
            panel.Children.Add(ordering);
            panel.Children.Add(preview);
            panel.Children.Add(bodyNote);
            panel.Children.Add(clear);
            var dialog=ChatDialog(UiLanguage.Pick("当前稿","Current draft"),panel,
                UiLanguage.Pick("修改这段","Edit section"),UiLanguage.Pick("导出正文…","Export text…"));
            dialog.CloseButtonText=UiLanguage.Pick("完成","Done");
            var reloading=false;
            var request="";
            string[] checks=[];
            void Update()
            {
                if (reloading) return;
                index=Math.Max(0,picker.SelectedIndex);
                var part=book.Parts.ElementAtOrDefault(index);
                var hasText=part is not null;
                dialog.IsPrimaryButtonEnabled=dialog.IsSecondaryButtonEnabled=origin.IsEnabled=hasText;
                origin.Visibility=picker.Visibility=ordering.Visibility=provenance.Visibility=hasText ? Visibility.Visible : Visibility.Collapsed;
                undo.IsEnabled=book.UndoLog.Count>0;
                toVideo.IsEnabled=book.Parts.Count>0;
                clear.Visibility=book.HasWork ? Visibility.Visible : Visibility.Collapsed;
                up.IsEnabled=index>0;
                down.IsEnabled=index+1<book.Parts.Count;
                if (part is null) return;
                var source=part.Source;
                var current=source.Resolve([owner]);
                provenance.Text=(current is null ? UiLanguage.Pick("保存的副本","Saved excerpt")
                    : UiLanguage.Pick($"摘自第 {source.Row/2+1} 轮",$"From turn {source.Row/2+1}"))+
                    "  ·  "+source.Speaker+(part.Text==source.Excerpt ? "" : UiLanguage.Pick("  ·  已修改","  ·  Edited"));
            }
            void ShowBook(ChatManuscript current,int at,bool save=true)
            {
                book=current;
                if (save) SaveManuscript(owner,book);
                reloading=true;
                picker.Items.Clear();
                partCards.Items.Clear();
                for (int i=0;i<book.Parts.Count;i++)
                {
                    picker.Items.Add(new ComboBoxItem {Tag=i.ToString(),
                        Content=$"{i+1}    {ConversationSession.ShortTitle(book.Parts[i].Text,25)}"});
                    var label=$"{i+1}    {ConversationSession.ShortTitle(book.Parts[i].Text,80)}";
                    var card=Identify(new ListViewItem { Tag=book.Parts[i].Id, Content=label },"ManuscriptPartCard_"+book.Parts[i].Id);
                    AutomationProperties.SetName(card,label);
                    var partIndex=i;
                    card.DoubleTapped+=(_,_)=>
                    {
                        index=partIndex;
                        request="edit";
                        dialog.Hide();
                    };
                    var menu=new MenuFlyout();
                    void Command(string id,string text,Action action)
                    {
                        var item=new MenuFlyoutItem {Text=text};
                        AutomationProperties.SetAutomationId(item,id+"_"+book.Parts[partIndex].Id);
                        item.Click+=(_,_)=>action();
                        menu.Items.Add(item);
                    }
                    Command("ManuscriptCardEdit",UiLanguage.Pick("编辑段落","Edit section"),()=>
                    {
                        index=partIndex; request="edit"; dialog.Hide();
                    });
                    Command("ManuscriptCardSource",UiLanguage.Pick("看原句","View source"),()=>
                    {
                        index=partIndex; request="source"; dialog.Hide();
                    });
                    Command("ManuscriptCardCopy",UiLanguage.Pick("复制文字","Copy text"),()=>
                    {
                        var package=new DataPackage();
                        package.SetText(book.Parts[partIndex].Text);
                        Clipboard.SetContent(package);
                        bodyNote.Text=UiLanguage.Pick("已复制当前段落。","Current section copied.");
                    });
                    menu.Items.Add(new MenuFlyoutSeparator());
                    Command("ManuscriptCardRemove",UiLanguage.Pick("移除这段","Remove section"),()=>ShowBook(book.Remove(partIndex),partIndex));
                    card.ContextFlyout=menu;
                    partCards.Items.Add(card);
                }
                picker.SelectedIndex=book.Parts.Count==0 ? -1 : Math.Clamp(at,0,book.Parts.Count-1);
                partCards.SelectedIndex=picker.SelectedIndex;
                reloading=false;
                preview.Text=book.Text;
                checks=ManuscriptChecks(owner,book);
                bodyNote.Text=checks.Length==0 ? UiLanguage.Pick("按上面的顺序保存。导出只含正文，不含对话、出处和修改记录。",
                    "Saved in the displayed order. Export includes only the draft text.") : string.Join("\n",checks);
                Update();
            }
            void Open(string action){ request=action;dialog.Hide(); }
            picker.SelectionChanged+=(_,_)=>Update();
            partCards.SelectionChanged+=(_,_) =>
            {
                if (!reloading && partCards.SelectedIndex >= 0 && picker.SelectedIndex != partCards.SelectedIndex)
                    picker.SelectedIndex=partCards.SelectedIndex;
            };
            partCards.DragItemsCompleted+=(_,_) =>
            {
                if (reloading) return;
                var ids=partCards.Items.OfType<ListViewItem>().Select(item => item.Tag as string ?? "").ToArray();
                var selected=partCards.SelectedIndex;
                try { ShowBook(book.Reorder(ids), selected); }
                catch (InvalidOperationException error) { bodyNote.Text=error.Message; ShowBook(book,index,false); }
            };
            add.Click+=(_,_)=>Open("add");
            origin.Click+=(_,_)=>Open("source");
            toVideo.Click+=(_,_)=>Open("video");
            clear.Click+=(_,_)=>Open("clear");
            up.Click+=(_,_)=>ShowBook(book.Move(index,-1),index-1);
            down.Click+=(_,_)=>ShowBook(book.Move(index,1),index+1);
            remove.Click+=(_,_)=>ShowBook(book.Remove(index),index);
            undo.Click+=(_,_)=>
            {
                if (book.UndoLog.Count==0) return;
                try { ShowBook(book.Undo(),book.UndoLog[^1].Index); }
                catch (InvalidOperationException ex) {bodyNote.Text=ex.Message;}
            };
            ShowBook(book,index,false);
            var result=await dialog.ShowAsync();
            if (!Active()) return;
            if (request=="add")
            {
                var (_,picked)=await PickReferenceAsync(null,false,new ChatReferenceIntent("","raw"),
                    restrictTo:owner.Id,step:UiLanguage.Pick("加入当前稿","Add to current draft"),manuscript:true);
                if (picked is not null && Active())
                {
                    SaveManuscript(owner,book.Append(picked));
                    index=book.Parts.Count;
                }
                continue;
            }
            if (request=="edit" && book.Parts.Count>0)
            {
                var edited=await EditManuscriptPartAsync(owner,book,Math.Clamp(index,0,book.Parts.Count-1));
                if (edited!=book && Active()) SaveManuscript(owner,edited);
                continue;
            }
            if (request=="clear")
            {
                var warning=new StackPanel {Spacing=8};
                warning.Children.Add(ChatNote(UiLanguage.Pick("此操作无法撤销。会话里的消息、输入框和导出文件不受影响。",
                    "This cannot be undone. Chat messages, unsent input and exported files stay intact.")));
                if (await ChatDialog(UiLanguage.Pick("清除当前稿和撤销记录","Clear draft and undo history"),warning,
                    UiLanguage.Pick("确认清除","Clear")).ShowAsync()==ContentDialogResult.Primary && Active())
                {
                    SaveManuscript(owner,ChatManuscript.Empty);
                    index=0;
                }
                continue;
            }
            if (request=="source")
            {
                var part=book.Parts[index];
                var sourcePanel=new StackPanel {Spacing=10};
                var saved=ChatField("ManuscriptOriginal",UiLanguage.Pick("摘录时的原文","Saved original"),part.Source.Excerpt,multiline:true);
                saved.IsReadOnly=true;
                sourcePanel.Children.Add(saved);
                if (part.Source.Resolve([owner]) is null) sourcePanel.Children.Add(ChatNote(UiLanguage.Pick(
                    "原消息已变化或不在此处，显示的是选取时的副本。","The source has changed or is unavailable. This is the saved excerpt.")));
                var current=ChatField("ManuscriptCurrent",UiLanguage.Pick("当前段落","Current section"),part.Text,multiline:true);
                current.IsReadOnly=true;
                sourcePanel.Children.Add(current);
                await ChatDialog(UiLanguage.Pick("对照原句","Compare source"),sourcePanel,UiLanguage.Pick("返回稿件","Back")).ShowAsync();
                continue;
            }
            if (request=="video")
            {
                var source=ManuscriptSource(book);
                if (source is not null && CreateVideoDraftFromChat(owner, source, book.Text)) return;
                continue;
            }
            if (result==ContentDialogResult.Primary)
            {
                var edited=await EditManuscriptPartAsync(owner,book,index);
                if (edited!=book && Active()) SaveManuscript(owner,edited);
                continue;
            }
            if (result==ContentDialogResult.Secondary && book.Parts.Count>0)
            {
                if (checks.Length>0)
                {
                    var checkPanel=new StackPanel {Spacing=10};
                    checkPanel.Children.Add(Identify(ChatNote(string.Join("\n",checks)),"DraftExportReview"));
                    var review=ChatDialog(UiLanguage.Pick("导出前核对","Review before export"),checkPanel,
                        UiLanguage.Pick("按当前稿导出","Export as shown"));
                    review.CloseButtonText=UiLanguage.Pick("返回稿件","Back");
                    if (await review.ShowAsync()!=ContentDialogResult.Primary || !Active()) continue;
                }
                await SaveMarkdownAsync(book.Text,$"local-ai-draft-{DateTime.Now:yyyyMMdd-HHmmss}.md");
            }
            return;
        }
    }
}
