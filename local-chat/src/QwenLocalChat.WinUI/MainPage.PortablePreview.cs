using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static string ArchiveArea(string area) => area switch
    {
        "chat" => AreaName(StudioArea.Chat), "video" => AreaName(StudioArea.Video),
        "image" => AreaName(StudioArea.Image), "translation" => AreaName(StudioArea.Translation),
        "work" => ArtText("作品","Works"), "subtitle" => ArtText("独立字幕","Subtitle tracks"),
        "document" => DocumentTitle, "correction" => ArtText("资料夹校正","Document corrections"),
        _ => ArtText("任务回执","Job receipts")
    };

    private static string ArchiveLine(ArchiveRow item) =>
        $"{item.Updated?.ToLocalTime():yyyy-MM-dd HH:mm}  {StudioExcerpt(item.Title, 64)}  #{item.Id}".Trim();

    private static string ArchiveAssetLine(ArchiveAsset asset)
    {
        var state = asset.State switch
        {
            AssetState.Reconnected => ArtText("已按摘要找回","Relinked by digest"),
            AssetState.Changed => ArtText("内容改变，未带入","Changed, omitted"),
            AssetState.Missing => ArtText("缺失","Missing"),
            AssetState.Excluded => ArtText("外部或不支持，未带入","External or unsupported, omitted"),
            _ => ArtText("已核对","Verified")
        };
        return $"{state}  {asset.Name}  {asset.Sha256?[..12]}";
    }

    private static void AddArchiveDetails(StackPanel panel, ArchiveRow[] rows, PortableArchive archive,
        IReadOnlyList<ArchiveRow>? current)
    {
        var ids = current?.ToLookup(r => (r.Area, r.Id));
        var titles = current?.Select(r => (r.Area, r.Title)).ToHashSet();
        string Label(ArchiveRow row) => ids?[(row.Area, row.Id)].FirstOrDefault() is { } existing
            ? ArtText("已有同号", "Same ID") + (existing.Updated is { } time && existing.Updated != row.Updated
                ? ArtText($"（当前 {time.ToLocalTime():yyyy-MM-dd HH:mm}）", $" (current {time.ToLocalTime():yyyy-MM-dd HH:mm})") : "")
                + (existing.Title != row.Title ? ArtText("  标题不同","  Title differs") : "")
            : titles?.Contains((row.Area, row.Title)) == true && row.Title != "" ? ArtText("同名异号", "Same title, different ID")
            : current == null ? "" : ArtText("新增","New");
        string Asset(int index) => ArchiveAssetLine(archive.Assets[index]) +
            (archive.ReconnectedSource(index) is { } file ? "\n    → " + file : "");
        var documents = rows.Where(r=>r.DocumentAsset.HasValue).Select(r=>r.DocumentAsset!.Value).ToHashSet();
        var lines = rows.Select(r => $"{ArchiveArea(r.Area)}  {Label(r)}  {ArchiveLine(r)}" +
                (r.DocumentAsset is int i ? "\n    " + Asset(i) : "") +
                (r.NeedsConnection ? ArtText("  需重配连接","  Reconnect service") : ""))
            .Concat(archive.Assets.Select((asset,index) => (asset,index)).Where(p => !p.asset.Folder && !documents.Contains(p.index))
                .OrderBy(p => p.asset.Available).Select(p => Asset(p.index))).ToArray();
        var page = 0;
        var text = ArtNote("", "ArchiveDetails");
        text.IsTextSelectionEnabled = true;
        panel.Children.Add(text);
        var back = ArtCommand("ArchivePrevious", ArtText("上一页", "Previous"));
        var next = ArtCommand("ArchiveNext", ArtText("下一页", "Next"));
        void Show(int number)
        {
            page = number;
            back.IsEnabled = page > 0;
            next.IsEnabled = (page + 1) * 12 < lines.Length;
            text.Text = string.Join("\n", lines.Skip(page * 12).Take(12));
        }
        back.Click += (_,_) => Show(page - 1);
        next.Click += (_,_) => Show(page + 1);
        if (lines.Length > 12) panel.Children.Add(ArtPair(back, next));
        Show(0);
    }

    private async Task<string[]?> PickArchiveChatsAsync(ArchiveRow[] all)
    {
        var rows = all.Where(r => r.Area == "chat").OrderByDescending(r => r.Updated).ToArray();
        var chosen = new HashSet<string>();
        var panel = new StackPanel { Spacing = 8 };
        var filter = ImageField("ArchiveFilter", ArtText("按日期、标题或编号筛选", "Filter by date, title or ID"));
        filter.PlaceholderText = "2026-12-31";
        var count = ArtNote("", "ArchiveSelectedCount");
        var matches = new StackPanel { Spacing = 4 };
        var select = ArtCommand("ArchiveSelectMatches", ArtText("选中所有匹配项", "Select all matches"));
        var clear = ArtCommand("ArchiveClear", ArtText("清除选择", "Clear selection"));
        var next = ArtCommand("ArchiveMore", ArtText("再显示 30 条", "Show 30 more"));
        panel.Children.Add(filter);
        panel.Children.Add(count);
        panel.Children.Add(select);
        panel.Children.Add(clear);
        panel.Children.Add(matches);
        panel.Children.Add(next);
        var dialog = ArtDialog("ArchiveChats", ArtText("选择要恢复的对话", "Choose chats to restore"), panel, ArtText("预览所选", "Preview"));
        var filtered = rows;
        void Update()
        {
            dialog.IsPrimaryButtonEnabled = chosen.Count > 0;
            count.Text = ArtText($"匹配 {filtered.Length} 条，已选 {chosen.Count} 条。改筛选条件会保留选择。",
                $"{filtered.Length} matches, {chosen.Count} selected. Filtering keeps your selection.");
        }
        void Render(bool reset)
        {
            if (reset)
            {
                matches.Children.Clear();
                filtered = rows.Where(r => ArchiveLine(r).Contains(filter.Text.Trim(), StringComparison.OrdinalIgnoreCase)).ToArray();
            }
            foreach (var row in filtered.Skip(matches.Children.Count).Take(30))
            {
                var line = ArchiveLine(row);
                var check = Identify(new CheckBox { Content = ArtNote(line), IsChecked = chosen.Contains(row.Id) },
                    "ArchiveChat_" + row.Id);
                AutomationProperties.SetName(check, line);
                check.Click += (_,_) =>
                {
                    if (check.IsChecked == true) chosen.Add(row.Id);
                    else chosen.Remove(row.Id);
                    Update();
                };
                matches.Children.Add(check);
            }
            next.Visibility = matches.Children.Count < filtered.Length ? Visibility.Visible : Visibility.Collapsed;
            Update();
        }
        filter.TextChanged += (_,_) => Render(true);
        clear.Click += (_,_) => { chosen.Clear(); Render(true); };
        select.Click += (_,_) => { chosen.UnionWith(filtered.Select(r => r.Id)); Render(true); };
        next.Click += (_,_) => Render(false);
        Render(true);
        return await dialog.ShowAsync() == ContentDialogResult.Primary ? chosen.ToArray() : null;
    }
}
