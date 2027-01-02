using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.Windows.Storage.Pickers;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private LibraryScan? _lastLibraryScan;
    private string? _libraryOwner;

    private async void ChatLibraryMenu_Click(object sender, RoutedEventArgs e)
        => await OpenLibraryAsync(_sessions.Active);

    private async Task OpenLibraryAsync(ConversationSession owner, string? replace = null)
    {
        bool Active() => !_disposed && ReferenceEquals(owner,_sessions.Active) && SelectedWorkspace == ChatModeItem;
        if (!Active() || _shared.Paths is null) return;
        if (owner.IsTemporary)
        {
            SetNotice(Pick("资料夹会保存校正和选段副本。请先转存临时对话，或直接在输入框粘贴选段。",
                "Local documents save corrections and excerpts. Save this temporary chat first or paste a passage in the composer."), WarningText);
            return;
        }
        if (!CurrentAttachmentPolicy().AllowText)
        {
            SetNotice(Pick("请先在设置里允许文本附件。","Enable text attachments in Settings first."),WarningText);
            return;
        }

        try
        {
            var library = new DocumentLibrary(_shared.Paths.LocalChatRoot);
            var body = new StackPanel { Spacing=8 };
            var dialog = Identify(ChatDialog(Pick("本机资料夹","Local documents"),body,
                Pick("加入选段","Add passage"),Pick("加入全文","Add full text")),"ChatLibraryDialog");
            var view = new DocumentView(this,library,body,dialog,replace);
            if (replace != null)
                dialog.Opened += async (_,_) => await view.LoadAsync(replace,false);
            ContentDialogResult result;
            try { result = await dialog.ShowAsync(); }
            finally { view.Cancel(); }
            if (!Active() || result == ContentDialogResult.None || view.SelectedPath is not { } path) return;
            var index = replace == null ? -1 : _attachmentPaths.IndexOf(replace);
            var policy = CurrentAttachmentPolicy();
            if ((replace != null && index < 0) || (replace == null && _attachmentPaths.Count >= policy.MaxFiles)
                || _attachmentPaths.Contains(path,StringComparer.OrdinalIgnoreCase) ||
                ChatAttachmentComposer.Load([path],policy).Readable.Count != 1)
            {
                SetNotice(Pick("未加入。请核对已有附件、数量和读取限制。","Not added. Check existing files and attachment limits."),WarningText);
                return;
            }
            if (index >= 0) _attachmentPaths[index] = path;
            else _attachmentPaths.Add(path);
            ClearAttachmentNotice();
            RebuildChatAttachmentChips();
            SaveChatAttachmentDraft(owner);
            InputBox.Focus(FocusState.Keyboard);
        }
        catch (Exception e) when (e is not OutOfMemoryException)
        {
            if (Active()) SetNotice(Pick("资料夹暂时无法打开。请检查本机资料目录。","Could not open the library. Check the local data folder."),WarningText);
        }
    }

    private static void AppendSavedDocuments(StackPanel panel, ChatMessage? request)
    {
        if (request?.Sources?.Files is not { Count: > 0 }) return;
        // Restore uses the persisted offsets and checks the message round trip.
        // Never reopen a mutable file when reviewing a previous answer.
        var input = ChatTurnInput.Restore("",request);
        for (var i=0; i<input.Files.Count; i++)
        {
            var file = input.Files[i];
            if (!file.IsReadable || !LocalDocumentReader.Supports(file.FileName)) continue;
            string title = file.FileName + (file.Truncated ? Pick("（节选）"," (trimmed)") : "");
            var view = Identify(new TextBox { Header=title, IsReadOnly=true, AcceptsReturn=true,
                TextWrapping=TextWrapping.Wrap, MinHeight=88, MaxHeight=200,
                Visibility=Visibility.Collapsed },"LibraryEvidenceText_" + i);
            var toggle = MaterialAction(Pick("查看本次文字","View supplied text") + $"  {i+1}","LibraryEvidence_" + i);
            toggle.Click += (_,_) =>
            {
                bool open = view.Visibility != Visibility.Visible;
                view.Text = open ? file.TextContent! : "";
                view.Visibility = open ? Visibility.Visible : Visibility.Collapsed;
            };
            panel.Children.Add(toggle);
            panel.Children.Add(view);
        }
    }

    private sealed class DocumentView
    {
        private readonly MainPage _page;
        private readonly ConversationSession _owner;
        private readonly DocumentLibrary _store;
        private readonly ContentDialog _dialog;
        private readonly bool _replacing;
        private readonly CancellationTokenSource _stop = new();
        private readonly StackPanel _choose = new() { Spacing=8 };
        private readonly TextBlock _source = Identify(ChatNote(""),"LibrarySource");
        private readonly TextBlock _status = Identify(ChatNote(""),"LibraryStatus");
        private readonly TextBlock _location = Identify(ChatNote(""),"LibraryLocation");
        private readonly Button _refresh = MaterialAction(Pick("读取 / 更新","Load / refresh"),"LibraryRefresh");
        private readonly Button _save = MaterialAction(Pick("保存校正","Save correction"),"LibrarySave");
        private readonly Button _undo = MaterialAction(Pick("放弃未存修改","Discard edits"),"LibraryDiscard");
        private readonly Button _ocr = MaterialAction(Pick("识别这一页","Recognize page"),"LibraryOcr");
        private readonly TextBox _query = Identify(new TextBox { PlaceholderText=Pick("文件名、位置或正文关键词","File, location or keyword"),
            Header=Pick("在所选资料中查找","Search selected documents") },"LibraryQuery");
        private readonly ComboBox _files = ChatChoice(Pick("文件","File"),"LibraryFiles",[],"");
        private readonly ComboBox _passages = ChatChoice(Pick("位置与摘录","Location and excerpt"),"LibraryPassages",[],"");
        private readonly TextBox _original = TextArea("LibraryOriginal", Pick("原提取文字","Original extraction"),true);
        private readonly TextBox _copy = TextArea("LibraryCopy",Pick("本机副本，可校正或选字","Local copy  edit or select text"),false);
        private readonly TextBox _old = TextArea("LibraryPrevious",Pick("旧版手改，仅供对照","Earlier corrections  reference only"),true);
        private LibraryScan? _scan;
        private LibraryItem[] _shown = [];
        private LibraryHit[] _matches = [];
        private LibraryHit? _hit;
        private string? _path;
        private bool _changing, _busy, _saving, _confirmClose;
        private string _filteredQuery = "";
        internal string? SelectedPath { get; private set; }

        private static TextBox TextArea(string id, string header, bool readOnly)
            => Identify(new TextBox { AcceptsReturn=true, IsReadOnly=readOnly, Header=header, TextWrapping=TextWrapping.Wrap,
                MinHeight=88,MaxHeight=180,Visibility=Visibility.Collapsed },id);

        private static Grid Actions(Button first, Button second)
        {
            var grid = new Grid { ColumnSpacing=8 };
            grid.ColumnDefinitions.Add(new ColumnDefinition());
            grid.ColumnDefinitions.Add(new ColumnDefinition());
            Grid.SetColumn(second,1);
            grid.Children.Add(first);
            grid.Children.Add(second);
            foreach (var button in new[] { first,second })
            {
                button.Content = new TextBlock { Text=button.Content.ToString(),TextWrapping=TextWrapping.Wrap };
                button.HorizontalAlignment=HorizontalAlignment.Stretch;
            }
            return grid;
        }

        internal DocumentView(MainPage page, DocumentLibrary store, StackPanel body, ContentDialog dialog, string? replace)
        {
            _page=page;
            _owner=page._sessions.Active;
            _store=store;
            _dialog=dialog;
            _replacing=replace != null;
            _scan = replace == null && _page._libraryOwner == _owner.Id ? _page._lastLibraryScan : null;
            _path = replace ?? _scan?.Source ?? store.LastSource;
            if (replace == null)
            {
                var folder = MaterialAction(Pick("选资料夹","Choose folder"),"LibraryFolder");
                var file = MaterialAction(Pick("选文档或扫描图","Choose file or scan"),"LibraryFile");
                folder.Click += async (_,_)=> await PickAsync(true);
                file.Click += async (_,_)=> await PickAsync(false);
                _choose.Children.Add(Actions(folder,file));
                if (store.RestoredSource is { } restored)
                {
                    var copies = MaterialAction(Pick("打开恢复的校正","Open restored corrections"),"LibraryRestored");
                    WrapDocumentAction(copies);
                    copies.HorizontalAlignment = HorizontalAlignment.Stretch;
                    copies.Click += async (_,_) => await LoadAsync(restored,true);
                    _choose.Children.Add(copies);
                }
            }
            else _choose.Children.Add(ChatNote(Pick("加入后仅替换草稿中的这个附件。","Adding a copy replaces this draft attachment only.")));

            _choose.Children.Add(_source);
            _choose.Children.Add(_refresh);
            _choose.Children.Add(ChatNote(Pick(
                "只在本机读取文档和子目录。更新保留手改，原件变化时旧校正仅供对照。选段和校正存到本机，加入草稿不会发送。",
                "Reads documents and subfolders locally. Refresh keeps corrections. Changed files retain old edits for comparison only. Copies stay on this device. Adding to a draft does not send it.")));
            _choose.Children.Add(_query);
            _choose.Children.Add(_files);
            _choose.Children.Add(_passages);
            body.Children.Add(_choose);
            body.Children.Add(_location);
            body.Children.Add(_original);
            body.Children.Add(_copy);
            body.Children.Add(_ocr);
            body.Children.Add(Actions(_save,_undo));
            body.Children.Add(_status);
            body.Children.Add(_old);
            body.Children.Add(ChatNote(Pick("不选字时加入当前整段。全文使用该文件全部可读文字，仍受模型上下文限制。",
                "Without a selection, the entire passage is added. Full text uses this file’s extracted text within the model context limit.")));
            _refresh.Click += async (_,_)=> { if (_path != null) await LoadAsync(_path); };
            // A programmatic reset after saving must not post a second filter that loses the corrected passage.
            _query.TextChanged += (_,_)=> { if (!_changing && _query.Text != _filteredQuery) Filter(); };
            _files.SelectionChanged += (_,_)=> { if (!_changing) ShowFile(); };
            _passages.SelectionChanged += (_,_)=> { if (!_changing) ShowPassage(); };
            _copy.SelectionChanged += (_,_) => _dialog.PrimaryButtonText = _copy.SelectionLength > 0
                ? Pick("加入所选文字","Add selection") : Pick("加入本段","Add passage");
            _copy.TextChanged += (_,_)=> { if (!_changing) { _confirmClose=false; Update(); } };
            _undo.Click += (_,_)=>ShowPassage();
            _save.Click += async (_,_)=> await SaveAsync(false);
            _ocr.Click += async (_,_)=> await SaveAsync(true);
            dialog.PrimaryButtonClick += async (_,args)=>await AddAsync(args,false);
            dialog.SecondaryButtonClick += async (_,args)=>await AddAsync(args,true);
            dialog.Closing += (_,args)=>
            {
                if (_saving) { args.Cancel=true; return; }
                if (Dirty && !_confirmClose)
                {
                    args.Cancel=true;
                    _confirmClose=true;
                    _status.Text=Pick("修改尚未保存。请保存校正，或再次取消以放弃本次修改。",
                        "Unsaved changes. Save your correction or cancel again to discard it.");
                }
                else _stop.Cancel();
            };
            Filter();
        }

        public void Cancel() => _stop.Cancel();
        private bool Active => !_stop.IsCancellationRequested && !_page._disposed && ReferenceEquals(_owner,_page._sessions.Active);
        private bool Dirty => _hit is not null && _copy.Text.ReplaceLineEndings("\n") != _hit.Passage.Text.ReplaceLineEndings("\n");

        private void Update()
        {
            _choose.IsHitTestVisible = !_busy && !Dirty;
            foreach (var control in _choose.Children.OfType<Control>()) control.IsEnabled = !_busy && !Dirty;
            foreach (var button in _choose.Children.OfType<Grid>().SelectMany(g=>g.Children.OfType<Button>())) button.IsEnabled = !_busy && !Dirty;
            _refresh.IsEnabled = _path != null && !_busy && !Dirty;
            _copy.IsReadOnly = _busy;
            _save.IsEnabled = !_busy && Dirty && !string.IsNullOrWhiteSpace(_copy.Text);
            _undo.IsEnabled = !_busy && Dirty;
            _ocr.IsEnabled = !_busy && !Dirty;
            _dialog.IsPrimaryButtonEnabled = !_busy && !Dirty && _hit is not null && !string.IsNullOrWhiteSpace(_copy.Text);
            _dialog.IsSecondaryButtonEnabled = _dialog.IsPrimaryButtonEnabled;
        }

        private async Task PickAsync(bool folder)
        {
            if (_busy || Dirty) return;
            _busy=true;
            Update();
            string? path=null;
            try
            {
                var id = _page.XamlRoot.ContentIslandEnvironment.AppWindowId;
                if (folder) path = (await new FolderPicker(id).PickSingleFolderAsync())?.Path;
                else
                {
                    var picker = new FileOpenPicker(id);
                    foreach (var ext in LocalDocumentReader.Extensions.Concat([".png",".jpg",".jpeg"])) picker.FileTypeFilter.Add(ext);
                    path = (await picker.PickSingleFileAsync())?.Path;
                }
            }
            catch (Exception) { _status.Text=Pick("没有选入资料，请重试。","Nothing selected. Try again."); }
            finally { _busy=false; Update(); }
            if (path != null && Active) await LoadAsync(path,folder);
        }

        internal async Task LoadAsync(string path, bool? expectedFolder = null)
        {
            if (_busy || Dirty || !Active) return;
            _busy=true;
            _source.Text=Pick("正在本机读取… ","Reading locally… ") + path;
            Update();
            try
            {
                var scan = await Task.Run(()=>_store.Scan(path,_stop.Token,expectedFolder ?? (path == _scan?.Source ? _scan?.Folder : null)),_stop.Token);
                if (!Active) return;
                _scan=scan;
                _path=scan.Source;
                _page._lastLibraryScan=scan;
                _page._libraryOwner=_owner.Id;
                _changing=true;
                _query.Text="";
                _changing=false;
                Filter();
            }
            catch (OperationCanceledException) { }
            catch (Exception)
            {
                _source.Text = _path ?? "";
                _status.Text=Pick("未更新。请选择可读取的本机普通文档或较小的资料夹。跳过链接，最多 256 份文件。",
                    "Not refreshed. Choose a readable local document or a smaller folder. Links are skipped. Limit 256 files.");
            }
            finally { _busy=false; Update(); }
        }

        private static string State(LibraryItem item) => item.Status switch
        {
            LibraryStatus.Added => Pick("新增","New"),
            LibraryStatus.Updated => Pick("原件已更新","Changed"),
            LibraryStatus.Missing => Pick("原件不在此处","Source missing"),
            LibraryStatus.Unreadable => Pick("无法提取，请检查格式、加密和大小","Cannot extract. Check format, encryption and size"),
            _ => Pick("未变化","Unchanged")
        };

        private void Filter(LibraryItem? keep=null, int index=0)
        {
            if (keep == null && _hit is { } previous)
            {
                keep=previous.Item;
                index=previous.Index;
            }
            _changing=true;
            _source.Text=_path ?? Pick("选择本机文档，或选一个资料夹反复查找。","Choose a local file or folder to search.");
            _filteredQuery = _query.Text;
            var words = _filteredQuery.Trim();
            var ids = words.Length > 0 ? _scan?.Search(words).Select(m=>m.Item.Id).ToHashSet() : null;
            _shown = _scan?.Items.Where(item=>ids == null || ids.Contains(item.Id)).ToArray() ?? [];
            _files.Items.Clear();
            var restored = _scan != null && _scan.Source == _store.RestoredSource;
            foreach (var file in _shown)
            {
                var name = restored ? Path.GetFileName(file.Path) + "  #" + Path.GetFileName(Path.GetDirectoryName(file.Path))![..8] :
                    _scan!.Folder ? Path.GetRelativePath(_scan.Source,file.Path) : Path.GetFileName(file.Path);
                _files.Items.Add(new ComboBoxItem { Tag=file.Id,Content=$"{name}  {State(file)}" });
            }
            // A refreshed scan has new item instances. Keep the same passage
            // only while the file and revision still match the current filter.
            var selected = keep == null ? -1 : Array.FindIndex(_shown,file => file.Id == keep.Id);
            _files.SelectedIndex = _shown.Length == 0 ? -1 : Math.Max(0,selected);
            _files.Visibility = _passages.Visibility = _shown.Length == 0 ? Visibility.Collapsed : Visibility.Visible;
            _query.Visibility=_scan == null ? Visibility.Collapsed : Visibility.Visible;
            _changing=false;
            ShowFile(selected >= 0 && _shown[selected].Version == keep?.Version ? index : 0);
        }

        private void ShowFile(int index=0)
        {
            _changing=true;
            var item = _shown.ElementAtOrDefault(_files.SelectedIndex);
            _matches = item == null ? [] : new LibraryScan("",false,[item],0).Search(_query.Text).ToArray();
            _passages.ItemsSource = _matches.Select(h => $"{h.Passage.Location}  {AnswerSource.Excerpt(h.Passage.Text.ReplaceLineEndings(" "),42)}").ToArray();
            _passages.SelectedIndex = _matches.Length == 0 ? -1 : Math.Max(0,Array.FindIndex(_matches,h=>h.Index == index));
            _passages.Visibility = _matches.Length == 0 ? Visibility.Collapsed : Visibility.Visible;
            _old.Text = item == null ? "" : string.Join("\n\n",item.Previous.Select(edit => $"{edit.Location}  {AnswerSource.Excerpt(edit.Version,8)}\n{edit.Text}"));
            _old.Visibility = _old.Text.Length == 0 ? Visibility.Collapsed : Visibility.Visible;
            _changing=false;
            ShowPassage();
        }

        private void ShowPassage()
        {
            _changing=true;
            _confirmClose=false;
            var item = _shown.ElementAtOrDefault(_files.SelectedIndex);
            _hit = _matches.ElementAtOrDefault(_passages.SelectedIndex);
            var raw = _hit == null ? null : _hit.Item.Parts[_hit.Index];
            _copy.Text=_hit?.Passage.Text ?? "";
            _original.Text=raw?.Text ?? "";
            _original.Visibility = _original.Text != _copy.Text ? Visibility.Visible : Visibility.Collapsed;
            _copy.Visibility = _hit == null ? Visibility.Collapsed : Visibility.Visible;
            _ocr.Visibility = raw is { Page:not null,Text.Length:0 } && _copy.Text.Length==0 ? Visibility.Visible : Visibility.Collapsed;
            _location.Text = item == null ? "" : $"{item.Path}\n{State(item)}  {_hit?.Passage.Location}" +
                (raw?.IsOcr == true ? "  OCR" : "") + (_old.Text.Length > 0 ? Pick("  有旧版手改","  Earlier edits available") : "");
            _status.Text = _scan == null ? "" : _shown.Length == 0 ? Pick("没有匹配的文档。","No matching documents.")
                : Pick($"匹配 {_shown.Length} 份，当前文件 {_matches.Length} 段。扫描跳过 {_scan.Skipped} 项。",
                    $"{_shown.Length} files, {_matches.Length} passages in this file. {_scan.Skipped} items skipped.");
            if (item?.Status == LibraryStatus.Missing && _scan?.Source == _store.RestoredSource)
                _status.Text=Pick("原件未带入。缺失或变更的文件可在「备份与导入」按内容找回后恢复到新目录。受限来源请回原库查看。",
                    "Source omitted. For missing or changed files, relink by content in Back up and import and restore a new copy. Review excluded sources in the original library.");
            if (_hit is { Passage.Text.Length:0 })
                _status.Text=Pick("此页没有可提取文字。可尝试本机 OCR，或手动录入。","No text on this page. Try local OCR or enter text manually.");
            _changing=false;
            Update();
        }

        private async Task SaveAsync(bool ocr)
        {
            if (_busy || _hit is not { } hit || _scan == null || !Active) return;
            var value = _copy.Text;
            _busy=true;
            _saving=!ocr;
            Update();
            try
            {
                if (ocr)
                {
                    _status.Text=Pick("正在识别这一页…","Recognizing this page…");
                    value = await Task.Run(()=>LocalDocumentOcr.ReadPageAsync(hit.Item,hit.Index,_stop.Token));
                    if (!Active) return;
                    _saving=true;
                }
                var item = await Task.Run(()=>_store.Edit(hit.Item,hit.Index,value,ocr));
                if (!Active) return;
                _scan = _scan with { Items=_scan.Items.Select(f=>f.Id==item.Id ? item : f).ToArray() };
                _page._lastLibraryScan=_scan;
                _changing=true;
                _query.Text="";
                _changing=false;
                Filter(item,hit.Index);
                _status.Text=Pick("已保存本机副本，原件不变。","Local copy saved. Original unchanged.");
            }
            catch (Exception)
            {
                _status.Text=ocr ? Pick("识别失败。请检查本机 OCR 语言和原件，也可手动录入。",
                    "Recognition failed. Check installed OCR languages and the source, or enter text manually.")
                    : Pick("校正未保存。请先复制修改，再更新原件或检查目录权限。",
                        "Correction not saved. Copy your changes before refreshing or checking folder access.");
            }
            finally { _busy=_saving=false; Update(); }
        }

        private async Task AddAsync(ContentDialogButtonClickEventArgs args, bool full)
        {
            args.Cancel=true;
            if (_busy || Dirty || _hit is not { } hit || !Active) return;
            var policy = _page.CurrentAttachmentPolicy();
            if (!_replacing && _page._attachmentPaths.Count >= policy.MaxFiles)
            {
                _status.Text=Pick($"草稿已有 {policy.MaxFiles} 个附件，请先移除一份。",
                    $"The draft already has {policy.MaxFiles} files. Remove one before adding a copy.");
                return;
            }
            var selection = full || _copy.SelectionLength == 0 ? null : _copy.SelectedText;
            var deferral = args.GetDeferral();
            _busy=_saving=true;
            Update();
            try
            {
                SelectedPath=await Task.Run(()=>_store.Attach(hit.Item,full ? null : hit.Index,policy,selection));
                if (Active) args.Cancel=false;
            }
            catch (InvalidDataException) when (full && hit.Item.FirstSlideWithoutText() is int page)
            {
                _status.Text=Pick($"幻灯片第 {page} 页没有可读文字，未加入全文。可改选一段，或在原件补上文字后更新。",
                    $"Slide {page} has no readable text. Full text was not added. Choose a passage or add text to the source and refresh.");
            }
            catch (InvalidDataException)
            {
                _status.Text=Pick($"请先校正空白页或改选短段。本次限 {policy.MaxCharsPerFile:N0} 字、{policy.MaxBytesPerFile/1024} KB。",
                    $"Review empty pages or select less text. Limit {policy.MaxCharsPerFile:N0} characters, {policy.MaxBytesPerFile/1024} KB.");
            }
            catch (Exception)
            {
                _status.Text=Pick("未加入。原件或校正可能已变化，请更新并重新选择。","Not added. Refresh and reselect the source or correction.");
            }
            finally { _busy=_saving=false; Update(); deferral.Complete(); }
        }
    }
}
