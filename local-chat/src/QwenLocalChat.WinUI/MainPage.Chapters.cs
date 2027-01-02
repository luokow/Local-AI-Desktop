using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using Microsoft.Windows.Storage.Pickers;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static string ChapterName(BookChapter chapter) =>
        $"{chapter.Number}  {chapter.Title}  "+(chapter.Final ? ArtText("定稿","Final") : ArtText("试稿","Trial"))+
        "  #"+Short(chapter.Id);

    private void AddChapterUses(StackPanel panel,CreativeWork work,string id)
    {
        var latest=work.Items.Single(i=>i.Id==id).Latest.Revision;
        foreach (var (chapterId,version) in work.CardUses(id))
        {
            var chapter=work.Chapters.Single(c=>c.Id==chapterId);
            var status=version==latest ? "" : ArtText($"（旧版，现为 v{latest}）",$" (older, now v{latest})");
            panel.Children.Add(ArtNote(ChapterName(chapter)+ArtText($"  引用 v{version}",$"  uses v{version}")+status,
                "StudioChapterUse_"+chapterId));
        }
        // The author may have repinned the chapter since an answer was written.
        // Only an actual evidence entry can attest to what that turn received.
        var prefix=work.Id+"/"+id+"/";
        foreach (var session in _sessions.Sessions)
        {
            for (int i=0;i<session.History.Count;i++)
            {
                var message=session.History[i];
                if (message.Role!="assistant" || message.Evidence==null) continue;
                var entry=message.Evidence.Items.FirstOrDefault(item=>item.Kind=="book" &&
                    item.Id.StartsWith(prefix,StringComparison.Ordinal));
                if (entry==null || !int.TryParse(entry.Id[prefix.Length..],out var revision)) continue;
                var label=DisplayConversationTitle(session)+" #"+Short(session.Id);
                panel.Children.Add(ArtNote(ArtText($"{label}  第 {i/2+1} 轮曾提供 v{revision}",
                    $"{label}  supplied v{revision} to turn {i/2+1}"),$"StudioChapterAnswer_{session.Id}_{i}"));
            }
        }
    }

    private bool ChapterOwner(ConversationSession owner) =>
        !_disposed && CurrentArea==StudioArea.Chat && ReferenceEquals(owner,_sessions.Active);

    private async Task<string?> ChooseChapterWorkAsync(ConversationSession owner)
    {
        var studio=StudioStore.Load();
        var choice=WorkSelector(studio,"BookWork",create:true);
        var title=ChatField("BookWorkName",ArtText("作品名","Work title"),"");
        var panel=new StackPanel { Spacing=8,Children={choice,title,
            ArtNote(ArtText("各对话可打开同一部作品。不会更改当前稿或发送内容。",
                "Reopen this work from any chat. Your chat draft stays intact. Nothing is sent."))} };
        var dialog=ChatDialog(ArtText("章节与组稿","Chapters and export"),panel,ArtText("打开","Open"));
        void Update()
        {
            var create=ChoiceKey(choice)=="";
            title.Visibility=create ? Visibility.Visible : Visibility.Collapsed;
            dialog.PrimaryButtonText=create ? ArtText("创建作品","Create work") : ArtText("打开","Open");
            dialog.IsPrimaryButtonEnabled=!create || !string.IsNullOrWhiteSpace(title.Text);
        }
        choice.SelectionChanged+=(_,_)=>Update();
        title.TextChanged+=(_,_)=>Update();
        Update();
        if (await dialog.ShowAsync()!=ContentDialogResult.Primary || !ChapterOwner(owner)) return null;
        if (ChoiceKey(choice)!="") return ChoiceKey(choice);
        var work=studio.NewWork(title.Text);
        StudioStore.Save(studio);
        return work.Id;
    }

    private async Task<bool> ManageChaptersAsync(ConversationSession owner,string? workId=null,ChapterLocation? location=null,ChapterRetry? retry=null)
    {
        if (_shared.Paths==null || !ChapterOwner(owner) || RequiresSavedChat(owner)) return false;
        workId??=await ChooseChapterWorkAsync(owner);
        if (workId==null) return false;
        string? selected=location?.Chapter.Id ?? retry?.Id;
        while (ChapterOwner(owner))
        {
            var studio=StudioStore.Load();
            var work=studio.Works.Single(w=>w.Id==workId);
            var picker=ChatChoice(ArtText("章节与版本","Chapters and versions"),"BookChapter",
                work.Chapters.Select(c=>(c.Id,ChapterName(c))),selected ?? "");
            var body=ChatField("BookText",ArtText("正文  可选段","Text  select an excerpt"),"",multiline:true);
            body.IsReadOnly=true;
            body.SelectionHighlightColorWhenNotFocused =
                (Microsoft.UI.Xaml.Media.SolidColorBrush)Application.Current.Resources["AccentFillColorTertiaryBrush"];
            body.MinHeight=124;
            body.MaxHeight=240;
            var source=ArtNote("","BookOrigin");
            var inputs=new ChipWrapPanel { HorizontalSpacing=6,VerticalSpacing=6 };
            var actions=new ChipWrapPanel { HorizontalSpacing=6,VerticalSpacing=6 };
            var note=ArtNote("","BookStatus");
            var panel=new StackPanel { Spacing=8,Children={inputs,picker,source,body,actions,note} };
            var dialog=ChatDialog(WorkTitle(work),panel,"");
            dialog.CloseButtonText=ArtText("返回","Back");
            var action="";
            CreativePiece? selectedSource=null;
            Button Command(ChipWrapPanel row,string id,string label)
            {
                var button=MaterialAction(label,"Book"+id);
                row.Children.Add(button);
                button.Click+=(_,_)=>
                {
                    if (id is "Keep" or "ApiSelection")
                    {
                        var current=work.Chapters.SingleOrDefault(c=>c.Id==ChoiceKey(picker));
                        if (current==null || string.IsNullOrWhiteSpace(body.SelectedText)) return;
                        try
                        {
                            selectedSource=work.DisplayExcerpt(current.Id,body.SelectionStart,body.SelectionLength);
                            if (id=="ApiSelection" && (body.Text!=QuoteText(current.Text) ||
                                QuoteText(body.SelectedText)!=QuoteText(selectedSource.Text))) throw MissingSource();
                        }
                        catch (InvalidOperationException error) { note.Text=error.Message; return; }
                    }
                    action=id;
                    dialog.Hide();
                };
                return button;
            }
            Command(inputs,"Import",ArtText("导入 TXT / MD…","Import TXT / MD…"));
            if (owner.Manuscript is { Parts.Count:>0 })
                Command(inputs,"Capture",ArtText("从当前稿另存…","From chat draft…"));
            var arrange=Command(inputs,"Arrange",ArtText("组稿导出…","Arrange & export…"));
            Command(actions,"Edit",ArtText("改写另存…","Edit as trial…"));
            Command(actions,"Links",ArtText("定稿与前情…","Version & context…"));
            var keep=Command(actions,"Keep",ArtText("存选段为设定…","Save detail…"));
            var write=Command(actions,"Write",ArtText("本机写作…","Write locally…"));
            var targetApi=SelectedChatApi;
            var share=owner.ApiScopeId==null ? null :
                Command(actions,"ApiSelection",ArtText("发送选段到 API…","Send excerpt to API…"));
            BookChapter? Current()=>work.Chapters.SingleOrDefault(c=>c.Id==ChoiceKey(picker));
            void CheckSelection()
            {
                var text=body.SelectedText;
                keep.IsEnabled=!string.IsNullOrWhiteSpace(text);
                if (share!=null) share.IsEnabled=targetApi!=null && keep.IsEnabled;
            }
            void Display()
            {
                var current=Current();
                var visible=current!=null ? Visibility.Visible : Visibility.Collapsed;
                picker.Visibility=source.Visibility=body.Visibility=actions.Visibility=visible;
                arrange.IsEnabled=current!=null;
                if (current==null)
                {
                    note.Text=ArtText("导入后先看拆章结果，确认后保存试稿。","Preview chapter breaks before saving trials.");
                    return;
                }
                selected=current.Id;
                var displayed=QuoteText(current.Text);
                body.Text=displayed;
                body.Select(0,0);
                CheckSelection();
                var parent=current.ParentId==null ? "" : ArtText("  改自 #","  Based on #")+Short(current.ParentId);
                source.Text=current.SourceName+ArtText($"  原文起点 {current.SourceStart+1}",$"  Source offset {current.SourceStart+1}")+
                    parent+"\n"+ChapterName(current);
                note.Text=ChapterSummary(work,current);
                if (retry?.Id==current.Id && retry.Saved==null) note.Text+="\n"+ArtText(
                    "重新选段后可修改原要求。资料卡需重新选择，确认后另存一轮，保留原回复。",
                    "Select the passage again to edit your request. Choose any card again. The new reply will keep the original intact.");
                write.IsEnabled=owner.ApiScopeId==null;
                if (share!=null) note.Text+="\n"+(targetApi==null ? SelectApiAgain :
                    ArtText("选中正文后可预览要发给 API 的文字。不会自动带入前情和资料。",
                        "Select text to preview it for this API. Earlier chapters and cards are not included automatically."));
            }
            body.SelectionChanged+=(_,_)=>CheckSelection();
            picker.SelectionChanged+=(_,_)=>Display();
            Display();
            if (location is {} original)
            {
                if (Current() is not {} target || target.Text!=original.Chapter.Text) throw MissingSource();
                var start=QuoteText(target.Text[..original.Start]).Length;
                var count=QuoteText(target.Text.Substring(original.Start,original.Length)).Length;
                dialog.Opened+=(_,_)=>
                {
                    body.Focus(FocusState.Programmatic);
                    body.Select(start,count);
                    DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low,()=>
                    {
                        if (!body.IsLoaded || body.SelectionStart!=start || body.SelectionLength!=count ||
                            FindViewport(body) is not { ScrollableHeight:>0 } viewport) return;
                        var first=body.GetRectFromCharacterIndex(0,false);
                        var position=body.GetRectFromCharacterIndex(start,false);
                        if (first.Height<=0 || position.Height<=0) return;
                        var top=position.Y-first.Y-viewport.ViewportHeight/4;
                        viewport.ChangeView(null,Math.Clamp(top,0,viewport.ScrollableHeight),null,true);
                    });
                };
                location=null;
            }
            await dialog.ShowAsync();
            if (!ChapterOwner(owner) || action=="") return false;
            if (action is "Import" or "Capture")
            {
                selected=await ImportChaptersAsync(owner,studio,work,action=="Capture") ?? selected;
                continue;
            }
            if (action=="Arrange")
            {
                await ArrangeChaptersAsync(owner,studio,work);
                continue;
            }
            var chapter=Current() ?? throw MissingSource();
            if (action=="ApiSelection")
            {
                if (targetApi==null || selectedSource==null || studio.ChapterSource(selectedSource)?.Chapter.Id!=chapter.Id)
                    throw MissingSource();
                if (await ReviewChapterApiAsync(owner,work,chapter,selectedSource,targetApi,
                    retry?.Id==chapter.Id ? retry : null)) return true;
            }
            else if (action=="Edit")
            {
                var before=chapter.AsEditor();
                var edited=await EditManuscriptPartAsync(owner,before,0,chapter:true);
                if (edited.Text!=chapter.Text && ChapterOwner(owner))
                {
                    selected=await SaveChapterTrialAsync(owner,studio,work,chapter,edited.Text) ?? selected;
                }
            }
            else if (action=="Links") await ChapterLinksAsync(owner,studio,work,chapter);
            else if (action=="Keep")
            {
                var piece=selectedSource ?? throw MissingSource();
                await KeepPieceAsync(piece,StudioKind.Setting,workId:work.Id);
            }
            else if (action=="Write" && await WriteChapterAsync(owner,work,chapter)) return true;
        }
        return false;
    }

    private async Task<string?> SaveChapterTrialAsync(ConversationSession owner,CreativeStudio studio,
        CreativeWork work,BookChapter source,string text)
    {
        while (ChapterOwner(owner))
        {
            try
            {
                var trial=work.NewVersion(source.Id,text);
                StudioStore.Save(studio);
                return trial.Id;
            }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException or InvalidOperationException)
            {
                var copy=ChatField("BookUnsavedText",ArtText("未保存的手改稿  可复制","Unsaved changes  copy to keep"),text,multiline:true);
                copy.IsReadOnly=true;
                var reason=ArtNote(error.Message);
                var panel=new StackPanel { Spacing=8,Children={reason,copy} };
                var retry=ChatDialog(ArtText("试稿未保存","Trial not saved"),panel,ArtText("重试","Retry"));
                retry.CloseButtonText=ArtText("放弃手改","Discard changes");
                retry.PrimaryButtonClick+=(_,args)=>
                {
                    try
                    {
                        var reopened=StudioStore.Load();
                        var current=reopened.Works.SingleOrDefault(w=>w.Id==work.Id);
                        if (current==null || !current.Chapters.Any(c=>c.Id==source.Id && c.Text==source.Text))
                            throw MissingSource();
                        studio=reopened;
                        work=current;
                    }
                    catch (Exception unavailable)
                    {
                        args.Cancel=true;
                        reason.Text=unavailable.Message;
                    }
                };
                if (await retry.ShowAsync()!=ContentDialogResult.Primary) return null;
            }
        }
        return null;
    }

    private async Task<string?> ImportChaptersAsync(ConversationSession owner,CreativeStudio studio,CreativeWork work,bool fromDraft)
    {
        ChapterImport input;
        var draft=owner.Manuscript;
        if (fromDraft)
        {
            if (draft is not { Parts.Count:>0 }) throw MissingSource();
            input=new(ArtText("当前稿","Chat draft")+" #"+Short(owner.Id),draft.Text);
        }
        else
        {
            var open=new FileOpenPicker(XamlRoot.ContentIslandEnvironment.AppWindowId)
                { SuggestedStartLocation=PickerLocationId.DocumentsLibrary };
            foreach (var ext in new[]{".txt",".md",".markdown"}) open.FileTypeFilter.Add(ext);
            var file=await open.PickSingleFileAsync();
            if (file==null || !ChapterOwner(owner)) return null;
            input=await Task.Run(()=>ChapterImport.Read(file.Path));
        }
        var split=await Task.Run(()=>input.Split());
        if (!ChapterOwner(owner)) return null;
        var whole=input.Split(false);
        var byTitle=ChatCheck("BookSplit",ArtText("按标题拆章","Split at headings"),!fromDraft);
        var preview=ChatChoice(ArtText("检查每一章","Review chapters"),"BookPreviewList",[],"");
        var number=ChatField("BookNumber",ArtText("章号","Chapter number"),"",9);
        var title=ChatField("BookTitle",ArtText("标题（不改正文）","Title (text stays intact)"),"",100);
        var text=ChatField("BookPreview",ArtText("原文","Original text"),"",multiline:true);
        text.IsReadOnly=true;
        var info=ArtNote("","BookImportInfo");
        var panel=new StackPanel { Spacing=8,Children={ArtNote(WorkTitle(work)+"  "+input.Name),byTitle,info,preview,number,title,text} };
        var dialog=ChatDialog(ArtText("拆章预览","Preview chapters"),panel,ArtText("存为试稿","Save trials"));
        var parts=Array.Empty<BookChapter>();
        var titles=new Dictionary<string,(string Number,string Title)>();
        bool updating=false;
        void Validate()
        {
            if (updating || preview.SelectedIndex<0) return;
            var id=parts[preview.SelectedIndex].Id;
            titles[id]=(number.Text,title.Text);
            if (preview.SelectedItem is ComboBoxItem item)
                item.Content=$"{preview.SelectedIndex+1}  {title.Text}";
            dialog.IsPrimaryButtonEnabled=parts.All(p=>!titles.TryGetValue(p.Id,out var value) ||
                int.TryParse(value.Number,out var n) && n>=0 && !string.IsNullOrWhiteSpace(value.Title));
            info.Text=dialog.IsPrimaryButtonEnabled
                ? ArtText($"{parts.Length} 章  同号保留不同稿，原文件不变。",$"{parts.Length} chapter(s). Same numbers keep separate versions. Source unchanged.")
                : ArtText("请逐章核对标题和非负整数章号。","Check titles and non-negative chapter numbers.");
        }
        void Show()
        {
            if (updating || preview.SelectedIndex<0) return;
            var chapter=parts[preview.SelectedIndex];
            updating=true;
            var values=titles.GetValueOrDefault(chapter.Id,(chapter.Number.ToString(),chapter.Title));
            number.Text=values.Item1;
            title.Text=values.Item2;
            text.Text=chapter.Text;
            updating=false;
            Validate();
        }
        void Populate()
        {
            updating=true;
            parts=(byTitle.IsChecked==true ? split : whole).ToArray();
            preview.Items.Clear();
            foreach (var part in parts)
            {
                var label=titles.TryGetValue(part.Id,out var value) ? value.Title : part.Title;
                preview.Items.Add(new ComboBoxItem { Tag=part.Id,Content=$"{preview.Items.Count+1}  {label}" });
            }
            preview.SelectedIndex=0;
            updating=false;
            Show();
        }
        byTitle.Checked+=(_,_)=>Populate();
        byTitle.Unchecked+=(_,_)=>Populate();
        preview.SelectionChanged+=(_,_)=>Show();
        number.TextChanged+=(_,_)=>Validate();
        title.TextChanged+=(_,_)=>Validate();
        Populate();
        if (await dialog.ShowAsync()!=ContentDialogResult.Primary || !ChapterOwner(owner)) return null;
        if (fromDraft && !ReferenceEquals(owner.Manuscript,draft)) throw MissingSource();
        work.Chapters.AddRange(parts.Select(p=>titles.TryGetValue(p.Id,out var value)
            ? p with { Number=int.Parse(value.Number),Title=value.Title.Trim() } : p));
        StudioStore.Save(studio);
        return parts[0].Id;
    }
}
