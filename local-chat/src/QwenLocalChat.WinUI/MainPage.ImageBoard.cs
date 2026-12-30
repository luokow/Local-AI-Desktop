using Windows.ApplicationModel.DataTransfer;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private async Task ManageSequenceAsync(ImageSession task)
    {
        var workspace = _images!;
        var order = workspace.Sequence(task.Series).ToList();
        var useOriginal = false;
        while (OwnsImage(task))
        {
            var body = new StackPanel { Spacing = 8 };
            var selected = workspace.Chosen(task.Series,task.Frame);
            var action = "";
            var dialog = ArtDialog("Series",ArtText("画组与版本","Sequence & versions"),body, ArtText("保存顺序","Save order"));
            var notice = ArtNote("","ArtSeriesNotice");
            notice.Foreground = (Brush)Application.Current.Resources["WarningBrush"];
            notice.Margin = new Thickness(0,8,0,0);
            notice.Visibility = Visibility.Collapsed;
            ArtDialogFooter(dialog,notice);
            var saving = false;
            Button Run(string id, string text, string key)
                => ArtCommand(id,text,() => { if (!saving) { action = key; dialog.Hide(); } });
            var versions = workspace.Versions(task.Series,task.Frame).ToList();
            var versionTitle = ArtNote("","ArtFrame");
            body.Children.Add(versionTitle);
            var adopt = Run("ArtAdopt",selected == task ? ArtText("已用于画组","In sequence") : ArtText("采用当前版本","Use this version"),"adopt");
            adopt.IsEnabled = selected != task;
            var undo = Run("ArtUndoChoice",ArtText("撤销上次采用","Undo choice"),"undo");
            var previous = workspace.PreviousVersion(task.Series,task.Frame);
            undo.IsEnabled = previous != null && previous != selected;
            body.Children.Add(ArtPair(adopt,undo));
            var possible = order.SelectMany(s => workspace.Versions(task.Series,s.Frame)).Where(s => s.State == ImageState.Completed).ToList();
            var people = possible.SelectMany(s => s.Plan.Materials).Where(m => m.Kind == MaterialKind.Person).DistinctBy(m => m.Id).ToArray();
            var export = Run("ArtExport",ArtText("选图导出","Export selection"),"export");
            var faces = Run("ArtFaces",ArtText("按人对照","Compare by person"),"people");
            faces.IsEnabled = people.Length != 0;
            body.Children.Add(ArtPair(faces,export));
            var link = ChatCheck("ArtLink",ArtText("起稿时也参考原画的动作与空间","Also use this image as a reference"),useOriginal);
            body.Children.Add(link);
            body.Children.Add(ArtPair(Run("ArtInsert",ArtText("插在这张后面","Insert after"),"insert"),
                ArtPair(Run("ArtAppend",ArtText("续到组尾","Append"),"append"),
                    Run("ArtBranch",ArtText("另开分支","Branch"),"branch"))));
            body.Children.Add(ArtNote(ArtText("拖动图号或点前移、后移。打开版本会保存顺序。","Drag a frame number or use the arrows. Opening a version saves the order.")));
            var list = new StackPanel { Spacing = 14 };
            body.Children.Add(list);
            var thumbnails = new Dictionary<string,BitmapImage?>();
            foreach (var s in possible)
            {
                thumbnails[s.Id] = await ReadVerifiedImageAsync(_imageStore!.Output(s.Id),s,320);
                if (!OwnsImage(task)) return;
            }
            async Task<bool> VerifyVersionAsync(ImageSession version)
            {
                var path = _imageStore!.Output(version.Id);
                if (thumbnails.GetValueOrDefault(version.Id) != null)
                    return await ImageGenerationClient.VerifyAsync(path,version) != null;
                // A temporary lock may have prevented the initial preview. This also verifies the original.
                thumbnails[version.Id] = await ReadVerifiedImageAsync(path,version,320);
                return thumbnails[version.Id] != null;
            }
            ImageSession? dragging = null;
            void Move(ImageSession item, int target)
            {
                int from = order.IndexOf(item);
                if (saving || from < 0 || target < 0 || target >= order.Count || from == target) return;
                order.RemoveAt(from);
                order.Insert(target,item);
                Fill();
            }
            StackPanel Card(ImageSession item)
            {
                int index = order.IndexOf(item);
                var items = workspace.Versions(task.Series,item.Frame).ToList();
                var chosen = workspace.Chosen(task.Series,item.Frame);
                var tile = new StackPanel { Spacing = 4, AllowDrop = true, Background = new SolidColorBrush(Microsoft.UI.Colors.Transparent) };
                var handle = ArtNote(ArtText($"⠿  第 {index+1} 张 · {items.Count} 版", $"⠿  {index+1} · {items.Count} versions"),"ArtDrag"+index);
                handle.CanDrag = true;
                handle.DragStarting += (_,e) =>
                {
                    dragging = item;
                    e.Data.RequestedOperation = DataPackageOperation.Move;
                    e.Data.SetData("LocalAI.Frame",item.Frame);
                };
                handle.DropCompleted += (_,_) => dragging = null;
                tile.DragOver += (_,e) =>
                {
                    if (dragging == null || !e.DataView.Contains("LocalAI.Frame")) return;
                    e.AcceptedOperation = DataPackageOperation.Move;
                    e.Handled = true;
                };
                tile.Drop += (_,e) =>
                {
                    if (dragging == null || !e.DataView.Contains("LocalAI.Frame")) return;
                    e.AcceptedOperation = DataPackageOperation.Move;
                    e.Handled = true;
                    Move(dragging,index);
                    dragging = null;
                };
                tile.Children.Add(handle);
                Button OpenVersion(ImageSession version, bool main)
                {
                    int number = items.IndexOf(version)+1;
                    var caption = ArtText($"版本 {number}",$"V{number}");
                    if (version.State != ImageState.Completed) caption += " · " + ImageActivity(version).Text;
                    else if (main) caption += chosen == version ? ArtText(" · 选用"," · Chosen")
                        : ArtText(" · 待选用"," · Choose a version");
                    if (version == task) caption += ArtText(" · 当前"," · Open");
                    var button = Run($"ArtVersion{index}_{number-1}",caption+" "+version.Title,version.Id);
                    var preview = new Image { Source = thumbnails.GetValueOrDefault(version.Id), Height = main ? 112 : 40, Stretch = Stretch.Uniform };
                    if (!main) preview.Width = 48;
                    var content = new StackPanel { Spacing = 4, Orientation = main ? Orientation.Vertical : Orientation.Horizontal };
                    if (preview.Source != null) content.Children.Add(preview);
                    var label = ArtNote(caption);
                    label.VerticalAlignment = VerticalAlignment.Center;
                    content.Children.Add(label);
                    if (main) content.Children.Add(new TextBlock { Text = version.State == ImageState.Completed
                        ? ImageHome.Caption(version,!UiLanguage.IsEnglish) : version.Title, TextTrimming = TextTrimming.CharacterEllipsis });
                    button.HorizontalContentAlignment = HorizontalAlignment.Stretch;
                    button.Content = content;
                    ToolTipService.SetToolTip(button,version.Title);
                    return button;
                }
                tile.Children.Add(OpenVersion(item,true));
                var earlier = ArtCommand("ArtEarlier"+index,ArtText("前移","Earlier"),()=>Move(item,index-1));
                var later = ArtCommand("ArtLater"+index,ArtText("后移","Later"),()=>Move(item,index+1));
                earlier.IsEnabled = index > 0;
                later.IsEnabled = index+1 < order.Count;
                tile.Children.Add(ArtPair(earlier,later));
                foreach (var version in items.Where(v => v != item)) tile.Children.Add(OpenVersion(version,false));
                return tile;
            }
            void Fill()
            {
                int position = order.FindIndex(s => s.Frame == task.Frame)+1;
                versionTitle.Text = ArtText($"第 {position} 张 · 正在看版本 {versions.IndexOf(task)+1}",
                    $"Frame {position} · Version {versions.IndexOf(task)+1}");
                list.Children.Clear();
                foreach (var pair in order.Chunk(2))
                    list.Children.Add(ArtPair(Card(pair[0]),pair.Length == 2 ? Card(pair[1]) : new Grid()));
            }
            Fill();
            var saved = false;
            ImageSession? versionToOpen = null;
            // Let SaveSequence roll back the workspace before deciding whether to dismiss
            // the live board. A failed command must never replay on Cancel or Escape.
            dialog.Closing += async (_,e) =>
            {
                if (saving) { e.Cancel = true; return; }
                if (!OwnsImage(task) || action is "people" or "export" ||
                    action == "" && e.Result != ContentDialogResult.Primary) return;
                void KeepOpen(string message)
                {
                    action = "";
                    e.Cancel = true;
                    notice.Text = message + ArtText("调整还在，请重试原操作或取消。",
                        " Your edits are here. Retry the same action or cancel.");
                    notice.Visibility = Visibility.Visible;
                }
                var deferral = e.GetDeferral();
                saving = true;
                try
                {
                    var adoptVersion = action is "adopt" or "undo";
                    ImageSession? target = action switch
                    {
                        "adopt" => task,
                        "undo" => previous,
                        "" or "branch" or "insert" or "append" => null,
                        _ => workspace.Sessions.Single(s => s.Id == action)
                    };
                    if (adoptVersion)
                    {
                        if (target == null || !await VerifyVersionAsync(target))
                            throw new InvalidDataException(ArtText("无法核对这个版本的原图。","Could not verify this version."));
                        if (!OwnsImage(task)) return;
                    }
                    saved = workspace.SaveSequence(task.Series,order.Select(s => s.Frame).ToArray(),target,adoptVersion,() => SaveImages());
                    if (saved) versionToOpen = target;
                    else KeepOpen(ArtText("未能保存画组。","Could not save the sequence."));
                }
                catch (Exception error)
                {
                    if (OwnsImage(task))
                    {
                        KeepOpen(error.Message);
                        SetImageStatus(error.Message);
                    }
                }
                finally { saving = false; deferral.Complete(); }
            };
            await dialog.ShowAsync();
            if (!OwnsImage(versionToOpen ?? task)) return;
            useOriginal = link.IsChecked == true;
            if (action == "people") { await CompareSubjectsAsync(task,people,possible); continue; }
            if (action == "export") { await ExportImageBoardAsync(task,order); continue; }
            if (!saved) return;
            if (action is "adopt" or "undo")
            {
                OpenImages();
                SetImageStatus(ArtText("已更新画组选用的版本，其他版本和草稿都保留了。","Sequence updated. Other versions and drafts are kept."));
            }
            else if (action == "branch") StartImageFrom(task,ImageDestination.Branch,link:useOriginal);
            else if (action is "insert" or "append") StartImageFrom(task,ImageDestination.Next,insert:action == "insert",link:useOriginal);
            else if (versionToOpen != null) OpenImages();
            else SetImageStatus(ArtText("顺序已保存。","Order saved."));
            return;
        }
    }

    private async Task CompareSubjectsAsync(ImageSession task, ImageMaterial[] actors, List<ImageSession> frames)
    {
        var actor = actors[0];
        while (OwnsImage(task))
        {
            var choice = ImageChoice(ArtText("对照谁","Person"),"ArtSubject",actors.Select(m => (m.Id,ImagePlan.PersonLabel(m,actors))),actor.Id);
            var body = new StackPanel { Spacing = 8, Children = { choice,
                ArtNote(ArtText("手动标出同一个人，左右换位也按人物对齐。没拍到的部分不作判断。",
                    "Mark the same person even when sides switch. Compare only visible details.")) } };
            var dialog = ArtDialog("People",ArtText("按人对照","Compare by person"),body);
            ImageSession? mark = null;
            var change = false;
            choice.SelectionChanged += (_,_) => { actor = actors.First(m => m.Id == ChoiceKey(choice)); change = true; dialog.Hide(); };
            var tiles = new List<FrameworkElement>();
            foreach (var item in frames.Where(f => f.Plan.Materials.Any(m => m.Id == actor.Id)))
            {
                var path = _imageStore!.Output(item.Id);
                if (!ImageSessionStore.Matches(path,item.PictureHash!))
                {
                    body.Children.Add(ArtNote(ArtText("无法核对原图，已跳过 · ","Unverified image skipped · ")+item.Title));
                    continue;
                }
                using var file = File.OpenRead(path);
                var box = item.Subjects.GetValueOrDefault(actor.Id);
                var cropped = await ExtractArtAsync(file,box);
                using var memory = new MemoryStream(cropped);
                using var input = memory.AsRandomAccessStream();
                var pic = new BitmapImage { DecodePixelHeight = 460 };
                await pic.SetSourceAsync(input);
                var label = box == null ? ArtText("全图 · 框选此人","Full · Mark person") : ArtText("调整位置","Adjust crop");
                var command = ArtCommand("ArtMark"+tiles.Count,label,() => { mark = item; dialog.Hide(); });
                tiles.Add(new StackPanel { Spacing = 4, Children = { new Image { Source = pic, Height = 204, Stretch = Stretch.Uniform },
                    new TextBlock { Text = item.Title, TextTrimming = TextTrimming.CharacterEllipsis },command } });
            }
            foreach (var pair in tiles.Chunk(2)) body.Children.Add(ArtPair(pair[0],pair.Length == 2 ? pair[1] : new Grid()));
            if (!OwnsImage(task)) return;
            await dialog.ShowAsync();
            if (!OwnsImage(task)) return;
            if (change) continue;
            if (mark == null) return;
            var image = await ReadArtAsync(_imageStore!.Output(mark.Id),mark.PictureHash,0);
            if (!OwnsImage(task)) return;
            var prior = mark.Subjects.GetValueOrDefault(actor.Id);
            var select = SelectionView(image,false,prior == null ? null : [[new(prior.Left,prior.Top),new(prior.Right,prior.Top),
                new(prior.Right,prior.Bottom),new(prior.Left,prior.Bottom)]],markSubject:true);
            var save = ArtDialog("Mark",actor.Name,select.View,ArtText("保存位置","Save crop"));
            select.BindCrop(save);
            if (await save.ShowAsync() != ContentDialogResult.Primary || !OwnsImage(task)) continue;
            void Assign(ImageBox? area)
            {
                if (area == null) mark.Subjects.Remove(actor.Id);
                else mark.Subjects[actor.Id] = area;
            }
            Assign(select.Box);
            if (!SaveImages()) { Assign(prior); return; }
        }
    }

}
