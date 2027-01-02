using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.Windows.Storage.Pickers;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private async Task ArrangeChaptersAsync(ConversationSession owner,CreativeStudio studio,CreativeWork work)
    {
        var order=work.Chapters.ToList();
        var selected=order.Where(c=>c.Include).Select(c=>c.Id).ToHashSet();
        var current=order[0];
        var status="";
        while (ChapterOwner(owner))
        {
            var list=Identify(new ListView
            {
                SelectionMode=ListViewSelectionMode.Single,CanDragItems=true,CanReorderItems=true,
                AllowDrop=true,MaxHeight=220
            },"BookOrder");
            var drag=new ManuscriptDrag(list);
            var summary=ArtNote("","BookOrderSummary");
            var excerpt=ChatField("BookOrderBody",ArtText("当前章预览","Chapter preview"),"",multiline:true);
            excerpt.IsReadOnly=true;
            var include=ChatCheck("BookInclude",ArtText("选入导出","Include in export"),false);
            var up=MaterialAction(ArtText("上移","Up"),"BookUp");
            var down=MaterialAction(ArtText("下移","Down"),"BookDown");
            var all=MaterialAction(ArtText("全选","All"),"BookAll");
            var finals=MaterialAction(ArtText("只选定稿","Finals only"),"BookFinals");
            var none=MaterialAction(ArtText("全不选","None"),"BookNone");
            var tools=new ChipWrapPanel { HorizontalSpacing=6,VerticalSpacing=4,Children={up,down,all,finals,none} };
            var panel=new StackPanel { Spacing=8,Children={
                ArtNote(ArtText("拖动或上下移动章节。导出只含选中的正文，前章关系不变。导出后仍可保存排列，取消则放弃本次排列。",
                    "Drag or move chapters. Only selected text is exported. Links stay intact. Save the order separately or cancel to discard it.")),
                drag.Host,tools,include,summary,excerpt,ArtNote(status,"BookExportStatus")} };
            var dialog=ChatDialog(ArtText("组稿  ","Arrange  ")+WorkTitle(work),panel,
                ArtText("保存排列","Save order"),ArtText("导出副本…","Export copy…"));
            var updating=false;
            void Refresh()
            {
                updating=true;
                var at=order.IndexOf(current);
                up.IsEnabled=at>0;
                down.IsEnabled=at<order.Count-1;
                include.IsChecked=selected.Contains(current.Id);
                excerpt.Text=current.Text;
                var trials=order.Count(c=>!c.Final && selected.Contains(c.Id));
                summary.Text=ArtText($"已选 {selected.Count} 章，含 {trials} 份试稿。",$"{selected.Count} selected, including {trials} trials.");
                dialog.IsSecondaryButtonEnabled=selected.Count!=0;
                updating=false;
            }
            void Show()
            {
                updating=true;
                list.Items.Clear();
                foreach (var chapter in order)
                {
                    var label=(selected.Contains(chapter.Id) ? "✓ " : "    ")+ChapterName(chapter);
                    var row=Identify(new ManuscriptDrag.Row(drag) { Tag=chapter.Id,Content=label },"BookRow_"+chapter.Id);
                    AutomationProperties.SetName(row,label);
                    list.Items.Add(row);
                }
                list.SelectedIndex=order.IndexOf(current);
                if (list.IsLoaded) list.ScrollIntoView(list.SelectedItem);
                Refresh();
            }
            void Move(int from,int to)
            {
                if (updating || from<0 || from>=order.Count || to<0 || to>=order.Count || from==to) return;
                current=order[from];
                order.RemoveAt(from);
                order.Insert(to,current);
                Show();
            }
            list.SelectionChanged+=(_,_)=>
            {
                if (updating || list.SelectedItem is not ListViewItem { Tag:string id }) return;
                current=order.Single(c=>c.Id==id);
                Refresh();
            };
            drag.Dropped+=Move;
            list.DragItemsCompleted+=(_,_)=>
            {
                if (updating) return;
                var ids=list.Items.OfType<ListViewItem>().Select(item=>item.Tag as string ?? "").ToArray();
                if (ids.SequenceEqual(order.Select(c=>c.Id))) return;
                var byId=order.ToDictionary(c=>c.Id);
                if (ids.Distinct().Count()==order.Count && ids.Length==order.Count && ids.All(byId.ContainsKey))
                    order=ids.Select(id=>byId[id]).ToList();
                Show();
            };
            void ChangeInclusion()
            {
                if (updating) return;
                if (include.IsChecked==true) selected.Add(current.Id);
                else selected.Remove(current.Id);
                Show();
            }
            include.Checked+=(_,_)=>ChangeInclusion();
            include.Unchecked+=(_,_)=>ChangeInclusion();
            up.Click+=(_,_)=>Move(order.IndexOf(current),order.IndexOf(current)-1);
            down.Click+=(_,_)=>Move(order.IndexOf(current),order.IndexOf(current)+1);
            all.Click+=(_,_)=>{ selected=order.Select(c=>c.Id).ToHashSet(); Show(); };
            finals.Click+=(_,_)=>{ selected=order.Where(c=>c.Final).Select(c=>c.Id).ToHashSet(); Show(); };
            none.Click+=(_,_)=>{ selected.Clear(); Show(); };
            Show();
            var result=await dialog.ShowAsync();
            if (result==ContentDialogResult.None || !ChapterOwner(owner)) return;
            if (result==ContentDialogResult.Primary)
            {
                work.Arrange(order.Select(c=>c.Id).ToArray(),selected.ToArray());
                StudioStore.Save(studio);
                return;
            }
            var picker=new FileSavePicker(XamlRoot.ContentIslandEnvironment.AppWindowId)
            {
                SuggestedStartLocation=PickerLocationId.DocumentsLibrary,
                SuggestedFileName=$"local-ai-book-{DateTime.Now:yyyyMMdd-HHmmss}",
                DefaultFileExtension=".md"
            };
            picker.FileTypeChoices.Add("Markdown",[".md"]);
            picker.FileTypeChoices.Add(ArtText("纯文本","Plain text"),[".txt"]);
            var opened = DateTime.UtcNow;
            var file=await picker.PickSaveFileAsync();
            if (!ChapterOwner(owner)) return;
            if (file==null) { status=ArtText("已取消导出。","Export cancelled."); continue; }
            try
            {
                var text=work.Assemble(order.Where(c=>selected.Contains(c.Id)).Select(c=>c.Id));
                await ChapterImport.ExportAsync(file.Path,text,opened);
                status=ArtText("已另存  ","Saved copy  ")+file.Path;
            }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException or InvalidOperationException)
            {
                status=ArtText("未导出  ","Export failed  ")+error.Message;
            }
        }
    }
}
