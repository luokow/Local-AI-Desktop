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

    private static ScrollViewer? FindViewport(DependencyObject node)
    {
        if (node is ScrollViewer viewport) return viewport;
        for (var child=0;child<Microsoft.UI.Xaml.Media.VisualTreeHelper.GetChildrenCount(node);child++)
            if (FindViewport(Microsoft.UI.Xaml.Media.VisualTreeHelper.GetChild(node,child)) is { } found) return found;
        return null;
    }

    private async Task ManageManuscriptAsync(ConversationSession owner,string? selectedPartId=null)
    {
        bool Active()=>!_disposed && ReferenceEquals(owner,_sessions.Active);
        int index=selectedPartId==null ? 0 : owner.Manuscript?.Parts.ToList().FindIndex(p=>p.Id==selectedPartId) ?? -1;
        if (index<0) throw MissingSource();
        while (Active())
        {
            var book=owner.Manuscript ?? ChatManuscript.Empty;
            var panel=new StackPanel {Spacing=9};
            var preview=ChatField("ManuscriptBody",UiLanguage.Pick("正文预览","Preview"),book.Text,multiline:true);
            preview.MinHeight=112;
            preview.MaxHeight=184;
            preview.IsReadOnly=true;
            preview.SelectionHighlightColorWhenNotFocused =
                (Microsoft.UI.Xaml.Media.SolidColorBrush)Application.Current.Resources["AccentFillColorTertiaryBrush"];
            preview.PlaceholderText=UiLanguage.Pick("从不同轮次选取开头、表格和结尾。这里只保存摘录，原回答不会变。",
                "Collect an opening, a table or a closing from different replies. The originals stay intact.");
            var picker=ChatChoice(UiLanguage.Pick("选中一段","Section"),"ManuscriptPart",[],"");
            var partCards=Identify(new ListView
            {
                CanDragItems=true, CanReorderItems=true, AllowDrop=true, SelectionMode=ListViewSelectionMode.Single,
                MaxHeight=160, IsItemClickEnabled=true,
            },"ManuscriptPartCards");
            var provenance=Identify(ChatNote(""),"ManuscriptOrigin");
            ReadingTypography.SetInterfaceSize(provenance, 12);
            provenance.Opacity=.84;
            var bodyNote=Identify(ChatNote(""),"ManuscriptCheck");
            var add=MaterialAction(UiLanguage.Pick("选段加入","Add excerpt"),"ManuscriptAdd");
            var undo=MaterialAction(UiLanguage.Pick("撤销一步","Undo"),"ManuscriptUndo");
            var origin=MaterialAction(UiLanguage.Pick("看原句","Source"),"ManuscriptSource");
            var toVideo=MaterialAction(UiLanguage.Pick("用当前稿起视频草稿","Start video draft from current draft"),"CreateVideoDraftFromManuscript");
            var toImage=MaterialAction(UiLanguage.Pick("用当前稿起生图草稿","Start image draft from current draft"),"CreateImageDraftFromManuscript");
            var up=MaterialAction(UiLanguage.Pick("上移","Up"),"ManuscriptUp");
            var down=MaterialAction(UiLanguage.Pick("下移","Down"),"ManuscriptDown");
            var remove=MaterialAction(UiLanguage.Pick("移除这段","Remove section"),"ManuscriptRemove");
            var clear=MaterialAction(UiLanguage.Pick("清除当前稿和撤销记录…","Clear draft and undo history…"),"ManuscriptClear");
            var actions=new ChipWrapPanel {HorizontalSpacing=7,VerticalSpacing=5,Children={add,undo,origin}};
            var chapters=MaterialAction(UiLanguage.Pick("章节与组稿…","Chapters…"),"ManuscriptChapters");
            actions.Children.Add(chapters);
            if (VideoModeItem.Visibility == Visibility.Visible) actions.Children.Add(toVideo);
            if (ImageDockButton.Visibility == Visibility.Visible) actions.Children.Add(toImage);
            var ordering=new StackPanel {Orientation=Orientation.Horizontal,Spacing=7,Children={up,down,remove}};
            panel.Children.Add(actions);
            var drag=new ManuscriptDrag(partCards);
            panel.Children.Add(drag.Host);
            panel.Children.Add(picker);
            panel.Children.Add(provenance);
            panel.Children.Add(ordering);
            panel.Children.Add(preview);
            panel.Children.Add(bodyNote);
            panel.Children.Add(clear);
            var dialog=ChatDialog(UiLanguage.Pick("当前稿","Current draft"),panel,
                UiLanguage.Pick("修改这段","Edit section"),UiLanguage.Pick("导出正文…","Export text…"));
            dialog.CloseButtonText=UiLanguage.Pick("完成","Done");
            var form=(ScrollViewer)dialog.Content;
            void FitPreview()
            {
                if (!preview.IsLoaded || form.ViewportHeight<=0) return;
                var top=preview.TransformToVisual(panel).TransformPoint(new Windows.Foundation.Point()).Y;
                preview.MaxHeight=Math.Clamp(form.ViewportHeight-top-4,preview.MinHeight,184);
            }
            form.SizeChanged+=(_,_)=>FitPreview();
            partCards.SizeChanged+=(_,_)=>FitPreview();
            var reloading=false;
            var ranges=new List<(int Start,int Length)>();
            var request="";
            string[] checks=[];
            void Update(bool selectPreview=true)
            {
                if (reloading) return;
                index=Math.Max(0,picker.SelectedIndex);
                var part=book.Parts.ElementAtOrDefault(index);
                var hasText=part is not null;
                dialog.IsPrimaryButtonEnabled=dialog.IsSecondaryButtonEnabled=origin.IsEnabled=hasText;
                origin.Visibility=picker.Visibility=ordering.Visibility=provenance.Visibility=hasText ? Visibility.Visible : Visibility.Collapsed;
                undo.IsEnabled=book.UndoLog.Count>0;
                toVideo.IsEnabled=toImage.IsEnabled=book.Parts.Count>0;
                clear.Visibility=book.HasWork ? Visibility.Visible : Visibility.Collapsed;
                up.IsEnabled=index>0;
                down.IsEnabled=index+1<book.Parts.Count;
                if (part is null) return;
                dialog.PrimaryButtonText=UiLanguage.Pick($"修改第 {index+1} 段",$"Edit section {index+1}");
                // One selection owns the visible card, the keyboard picker and the body target.
                // Keep the body read-only so highlighting never changes draft text.
                if (partCards.SelectedIndex!=index)
                {
                    reloading=true;
                    partCards.SelectedIndex=index;
                    reloading=false;
                }
                if (selectPreview)
                {
                    var range=ranges[index];
                    reloading=true;
                    preview.Select(range.Start,range.Length);
                    reloading=false;
                }
                // Both containers receive their final extent after this dialog layout pass.
                // Keep focus and a manual partial selection intact; only a section change
                // reveals the matching paragraph in the read-only preview.
                var selectedIndex=index;
                var selectedRange=ranges[index];
                var selectedBook=book;
                void Reveal()
                {
                    if (!preview.IsLoaded || !ReferenceEquals(selectedBook,book) ||
                        selectedIndex!=index || selectedIndex>=partCards.Items.Count) return;
                    FitPreview();
                    panel.UpdateLayout();
                    partCards.ScrollIntoView(partCards.Items[selectedIndex]);
                    if (!selectPreview || preview.SelectionStart!=selectedRange.Start ||
                        preview.SelectionLength!=selectedRange.Length || selectedRange.Length==0) return;
                    if (FindViewport(preview) is not { ScrollableHeight:>0 } viewport) return;
                    var first=preview.GetRectFromCharacterIndex(0,false);
                    var target=preview.GetRectFromCharacterIndex(selectedRange.Start,false);
                    var end=preview.GetRectFromCharacterIndex(selectedRange.Start+selectedRange.Length-1,true);
                    if (first.Height<=0 || target.Height<=0) return;
                    var top=target.Y-first.Y;
                    var bottom=end.Bottom-first.Y;
                    if (top>=viewport.VerticalOffset && bottom<=viewport.VerticalOffset+viewport.ViewportHeight) return;
                    var context=Math.Clamp(viewport.ViewportHeight-(bottom-top),4,Math.Max(4,viewport.ViewportHeight/3));
                    var offset=Math.Clamp(top-context,0,viewport.ScrollableHeight);
                    viewport.ChangeView(null,offset,null,true);
                }
                void QueueReveal()=>DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low,Reveal);
                if (preview.IsLoaded) QueueReveal();
                else
                {
                    // Opened can precede the first layout of both nested scrollers.
                    // Wait for the first frame, without reselecting text or taking focus.
                    void FirstFrame(object? sender,object args)
                    {
                        Microsoft.UI.Xaml.Media.CompositionTarget.Rendering-=FirstFrame;
                        QueueReveal();
                    }
                    preview.Loaded+=(_,_)=>Microsoft.UI.Xaml.Media.CompositionTarget.Rendering+=FirstFrame;
                    dialog.Closed+=(_,_)=>Microsoft.UI.Xaml.Media.CompositionTarget.Rendering-=FirstFrame;
                }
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
                // WinUI TextBox normalizes CRLF and LF to a single CR. Keep both
                // directions in display coordinates, without modifying the export.
                ranges.Clear();
                var body=new System.Text.StringBuilder();
                for (int i=0;i<book.Parts.Count;i++)
                {
                    if (i>0) body.Append("\r\r");
                    var text=book.Parts[i].Text.ReplaceLineEndings("\r");
                    ranges.Add((body.Length,text.Length));
                    body.Append(text);
                    picker.Items.Add(new ComboBoxItem {Tag=i.ToString(),
                        Content=$"{i+1}    {ConversationSession.ShortTitle(book.Parts[i].Text,25)}"});
                    var label=$"{i+1}    {ConversationSession.ShortTitle(book.Parts[i].Text,80)}";
                    var card=Identify(new ManuscriptDrag.Row(drag) { Tag=book.Parts[i].Id, Content=label },"ManuscriptPartCard_"+book.Parts[i].Id);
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
                preview.Text=body.ToString();
                reloading=false;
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
            preview.SelectionChanged+=(_,_) =>
            {
                if (reloading || book.Parts.Count==0) return;
                // Use character ranges, not text matching: two sections may begin alike.
                var offset=Math.Clamp(preview.SelectionStart,0,preview.Text.Length);
                var selected=ranges.FindLastIndex(range=>range.Start<=offset);
                if (selected<0) return;
                if (selected==index) return;
                reloading=true;
                picker.SelectedIndex=selected;
                partCards.SelectedIndex=selected;
                reloading=false;
                // Do not replace a pointer/keyboard selection with the whole paragraph.
                Update(selectPreview:false);
            };
            drag.Dropped+=(from,to)=>
            {
                if (!reloading && Active()) ShowBook(book.MoveTo(from,to),to);
            };
            partCards.DragItemsCompleted+=(_,_) =>
            {
                if (reloading) return;
                var ids=partCards.Items.OfType<ListViewItem>().Select(item => item.Tag as string ?? "").ToArray();
                if (ids.SequenceEqual(book.Parts.Select(p=>p.Id))) return;
                var selected=partCards.SelectedIndex;
                try { ShowBook(book.Reorder(ids), selected); }
                catch (InvalidOperationException error) { bodyNote.Text=error.Message; ShowBook(book,index,false); }
            };
            chapters.Click+=(_,_)=>Open("chapters");
            add.Click+=(_,_)=>Open("add");
            origin.Click+=(_,_)=>Open("source");
            toVideo.Click+=(_,_)=>Open("video");
            toImage.Click+=(_,_)=>Open("image");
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
            if (request=="chapters")
            {
                if (await ManageChaptersAsync(owner)) return;
                continue;
            }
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
                var comparison=ChatDialog(UiLanguage.Pick("对照原句","Compare source"),sourcePanel,UiLanguage.Pick("返回稿件","Back"));
                await DialogAppearance.AllowPreviewDismiss(comparison).ShowAsync();
                continue;
            }
            if (request=="image")
            {
                if (CreativePiece.FromManuscript(book) is { } source && CreateImageDraftFromChat(owner,source)) return;
                continue;
            }
            if (request=="video")
            {
                if (CreativePiece.FromManuscript(book) is { } source && CreateVideoDraftFromChat(owner,source)) return;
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
