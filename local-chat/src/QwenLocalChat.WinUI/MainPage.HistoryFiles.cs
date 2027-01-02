using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    // Snapshot only references already available to the open editors. The
    // footprint reader checks metadata for the selected record, never a tree.
    private IEnumerable<HistoryLocation> HistoryLocations()
    {
        if (_reading.Workspaces.ChatVisible)
            foreach (var s in _sessions.Sessions.Concat(_sessions.Shelved.Select(e => e.Session)))
                foreach (var path in s.DraftAttachmentPaths.Concat(s.PendingRecoveries.SelectMany(d => d.AttachmentPaths)))
                    yield return new(WorkspaceKind.Chat,s.Id,path,false);
        if (_reading.Workspaces.VideoVisible && VideoPanel != null)
            foreach (var s in VideoPanel.Sessions.Concat(VideoPanel.Shelved.Select(e => e.Session)))
                foreach (var location in HistoryFootprint.VideoLocations(s))
                    yield return location;
        if (_reading.Workspaces.HanhuaVisible && HanhuaPanel != null)
            foreach (var s in HanhuaPanel.Sessions.Concat(HanhuaPanel.Shelved.Select(e => e.Session)))
            {
                yield return new(WorkspaceKind.Hanhua,s.Id,s.SourcePath,false);
                if (s.ResultSourcePath != null) yield return new(WorkspaceKind.Hanhua,s.Id,s.ResultSourcePath,false);
                if (s.ResultOutputPath != null) yield return new(WorkspaceKind.Hanhua,s.Id,s.ResultOutputPath,true);
                if (s.ResultProgress?.WorkPath is { } path) yield return new(WorkspaceKind.Hanhua,s.Id,path,true);
            }
        if (_reading.Workspaces.ImageVisible && _images != null && _imageStore != null)
            foreach (var s in _images.Sessions.Concat(_images.Shelved.Select(e => e.Session)))
            {
                if (s.State != ImageState.Draft) yield return new(WorkspaceKind.Image,s.Id,_imageStore.Output(s.Id),true);
                foreach (var plan in new[] {s.DraftPlan,s.Plan,s.PreviousMaterials}.OfType<ImagePlan>())
                {
                    if (plan.Canvas is { } origin && Guid.TryParseExact(origin.Id,"N",out _))
                        yield return new(WorkspaceKind.Image,s.Id,_imageStore.Output(origin.Id),false);
                    foreach (var material in plan.Materials.Concat(plan.Carry))
                        if (!material.TextOnly && material.Sha256 is { Length:64 } hash && hash.All(char.IsAsciiHexDigit))
                            yield return new(WorkspaceKind.Image,s.Id,_imageStore.AssetPath(hash),false);
                }
            }
    }

    private static string DescribeFootprint(HistoryFootprint report)
    {
        var lines = new List<string>
        {
            UiLanguage.Pick($"按路径去重，已核实 {report.KnownBytes:N0} 字节。", $"Known size by unique path: {report.KnownBytes:N0} bytes."),
            UiLanguage.Pick("只列已加载页面记录里的文件引用。目录、缺件、网络位置和链接不计。未记录路径的附件、导出副本、历史正文、日志和缓存不计。此数值不代表可释放空间。",
                "Only file references in loaded workspaces are shown. Folders, missing files, network paths, links, untracked attachments and exports, message text, logs and caches are excluded. This is not reclaimable space.")
        };
        foreach (var file in report.Files)
        {
            var length = file.Folder ? UiLanguage.Pick("目录", "Folder") : file.Bytes is long n
                ? UiLanguage.Pick($"{n:N0} 字节", $"{n:N0} bytes") : UiLanguage.Pick("缺失或未核实", "Missing or unchecked");
            lines.Add(length + "  " + file.Path);
            foreach (var reference in file.References)
            {
                var area = reference.Area switch
                {
                    WorkspaceKind.Chat => UiLanguage.Pick("对话", "Chat"),
                    WorkspaceKind.Video => UiLanguage.Pick("视频", "Video"),
                    WorkspaceKind.Image => UiLanguage.Pick("生图", "Image"),
                    _ => UiLanguage.Pick("汉化", "Translation")
                };
                lines.Add(area + "  " + reference.Id + "  " +
                    (reference.Output ? UiLanguage.Pick("产物", "Output") : UiLanguage.Pick("原件或引用", "Source / reference")));
            }
        }
        return string.Join("\n", lines);
    }
}
