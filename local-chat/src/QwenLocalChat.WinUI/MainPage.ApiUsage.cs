using System.Globalization;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private bool _openingApiUsage;

    private void AppendApiUsage(MenuFlyout menu, WorkspaceKind area, string owner)
    {
        var command = Identify(new MenuFlyoutItem { Text = Pick("API 用量与请求记录…", "API usage and requests…") },
            "WorkspaceApiUsage");
        command.Click += (_, _) => DispatcherQueue.TryEnqueue(() => ShowApiUsage(area, owner));
        menu.Items.Add(command);
    }

    private async void ShowApiUsage(WorkspaceKind area, string owner)
    {
        bool Here() => !_disposed && XamlRoot != null && MenuSessionId == owner
            && (area == WorkspaceKind.Chat ? SelectedWorkspace == ChatModeItem : CurrentApiArea == area);
        if (_openingApiUsage || _shared.Paths is null || !Here()) return;
        _openingApiUsage = true;
        try
        {
            var root = _shared.Paths.LocalChatRoot;
            var report = await Task.Run(() => ApiUsageSnapshot.Load(root));
            if (!Here()) return;
            var scope = area == WorkspaceKind.Chat ? _sessions.Active.ApiScopeId : CurrentApiScope(area);
            IReadOnlyList<ChatApiProfile> profiles;
            try { profiles = new ChatApiStore(root, area).LoadAll(); }
            catch (Exception ex) when (ex is IOException or InvalidOperationException) { profiles = []; }

            var privateChat = area == WorkspaceKind.Chat && _sessions.Active.IsTemporary;
            var services = profiles.Select(p => p.ServiceId).Distinct(StringComparer.Ordinal).ToList();
            var byScope = profiles.ToDictionary(p => p.ScopeId, StringComparer.Ordinal);
            var entries = report.Entries.Where(entry => entry.Workspace == area).ToArray();
            var options = new List<(string Key,string Label)> {
                ("draft", Pick("当前稿件", "Current draft")),
                ("all", Pick("本工作区全部记录", "All in this workspace"))
            };
            if (scope != null) options.Add(("model", Pick("当前 API 模型", "Current API model")));
            if (entries.Any(e => e.Trial)) options.Add(("trial", Pick("仅试发", "Test requests only")));
            var filter = ChatChoice(Pick("统计范围", "Show"), "ApiUsageRange", options,
                "draft");
            var total = Identify(ChatNote(""), "ApiUsageTotal");
            var groups = Identify(ChatNote(""), "ApiUsageByModel");
            var detail = Identify(ChatNote(""), "ApiUsageRequests");
            var hint = area == WorkspaceKind.Video ? ChatNote(Pick(
                "总时长按服务回报统计，可能包含参考视频。同一任务多次查单只计一次生成。实际服务模型可能与请求的模型不同。破折号表示缺少回报。实际费用请核对服务商账单。",
                "Reported time may include input video. Multiple lookups of one job count as one generation. The served model may differ from the selected model. A dash means not reported. Confirm actual charges with the provider."))
                : ChatNote(Pick("尝试次数包括发送前的预留。收到回执不代表作品已保存。服务回报和目录估价分开显示。「中途」表示服务只在回答过程中报过这个数。目录估价只用完整的文字用量和固定单价。破折号表示缺少回报或无法估价。未返回的部分也可能计费，结算以服务商账单为准。",
                "Attempts include reserved requests. A response does not confirm a saved file. Interim figures may not cover the whole reply. Estimates use complete token counts and fixed rates. A dash means unreported or unavailable. Missing costs may still be billed. See the provider’s bill for final charges."));
            var body = new StackPanel { Spacing = 12 };
            body.Children.Add(filter);
            body.Children.Add(total);
            body.Children.Add(groups);
            body.Children.Add(hint);
            if (report.Unreadable != 0) body.Children.Add(ChatNote(Pick(
                $"有 {report.Unreadable} 处用量记录无法核对，未计入统计。", $"{report.Unreadable} unreadable usage records excluded.")));
            var previous = PageButton("Older", Pick("较早记录", "Older"));
            var next = PageButton("Newer", Pick("较新记录", "Newer"));
            var paging = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 };
            paging.Children.Add(previous);
            paging.Children.Add(next);
            body.Children.Add(paging);
            body.Children.Add(detail);

            string Label(ApiUsageEntry row)
            {
                if (byScope.TryGetValue(row.ScopeId, out var match))
                    return (row.Trial ? Pick("试发  ", "Test  ") : "")
                        + $"{services.IndexOf(match.ServiceId) + 1}. {ApiLabel(match)}";
                return (row.Trial ? Pick("试发", "Test") : Pick("历史连接", "Past connection"))
                    + "  " + row.ScopeId[..8];
            }
            int offset = 0;
            const int pageSize = 12;
            void ShowPage()
            {
                var rows = entries.Where(e => ChoiceKey(filter) switch
                {
                    "draft" => owner == e.SessionId,
                    "model" => scope == e.ScopeId,
                    "trial" => e.Trial,
                    _ => true,
                }).ToArray();
                var sent = rows.Where(e => !e.Query).ToArray();
                var calls = sent.Sum(e => (long)e.Attempted);
                var queries = rows.LongCount(e => e.Query);
                var received = sent.Sum(e => (long)e.Received);
                var unknown = sent.Sum(e => (long)e.Unknown);
                var rejected = sent.Sum(e => (long)e.Rejected);
                total.Text = rows.Length == 0
                    ? privateChat && ChoiceKey(filter) == "draft"
                        ? Pick("临时对话不记本机 API 用量，服务方仍可能计费。", "Temporary chat usage is not recorded here. Provider charges may still apply.")
                        : Pick("这个范围还没有请求记录。", "No requests in this range.")
                    : Pick($"尝试 {calls} 次  收到 {received}  结果未知 {unknown}  拒绝 {rejected}  查单 {queries}",
                        $"Attempts {calls}  received {received}  unknown {unknown}  rejected {rejected}  lookups {queries}");
                groups.Text = string.Join("\n\n", sent.GroupBy(e => (e.ScopeId, e.Trial)).Select(g =>
                    $"{Label(g.First())}\n{UsageTotals(g.ToArray())}"));
                detail.Text = string.Join("\n\n", rows.Skip(offset).Take(pageSize).Select(row =>
                {
                    var context = row.SessionId == owner ? Pick("本稿", "This draft")
                        : row.SessionId is { Length: > 0 } id && id.All(char.IsAsciiHexDigit)
                            ? Pick("稿件 ", "Draft ") + id[..Math.Min(id.Length, 12)] : "";
                    var state = AttemptState(row);
                    if (row.ClientRequestId != null) state += "\nX-Client-Request-Id  " + row.ClientRequestId;
                    if (row.EstimatedUsd != null && row.PriceListedUtc is { } listed) state += Pick(
                        $"  目录价格 {listed.ToLocalTime():yyyy-MM-dd}", $"  price list {listed.ToLocalTime():yyyy-MM-dd}");
                    if (row.Query && row.Video is { UnmatchedLookup: true } report)
                        state += Pick("\n无法确定对应的提交。以下回报未计入合计。",
                            "\nNo unique submission. This report is excluded from totals.") +
                            "\n" + UsageTotals([row with { ProviderCost = report.LookupCost }]);
                    return $"{row.StartedUtc.ToLocalTime():yyyy-MM-dd HH:mm:ss}  {context}\n{Label(row)}\n{state}" +
                        (row.Query ? "" : "\n" + UsageTotals([row]));
                }));
                previous.IsEnabled = offset + pageSize < rows.Length;
                next.IsEnabled = offset > 0;
                paging.Visibility = rows.Length > pageSize ? Visibility.Visible : Visibility.Collapsed;
            }
            previous.Click += (_, _) => { offset += pageSize; ShowPage(); };
            next.Click += (_, _) => { offset = Math.Max(0, offset - pageSize); ShowPage(); };
            filter.SelectionChanged += (_, _) => { offset = 0; ShowPage(); };
            ShowPage();
            var dialog = ChatDialog(Pick("API 用量与请求记录", "API usage and requests"), body, "");
            dialog.CloseButtonText = Pick("关闭", "Close");
            await dialog.ShowAsync();
        }
        catch (Exception error) when (error is IOException or InvalidOperationException or UnauthorizedAccessException
            or System.Runtime.InteropServices.COMException or OverflowException)
        {
            if (Here()) ShowQuickModelError(Pick("无法显示用量记录，请核对工作区后再试。", "Unable to show usage. Check workspace storage."));
        }
        finally { _openingApiUsage = false; }

        static Button PageButton(string id, string label) => Identify(new Button { Content = label,
            Style = (Style)Application.Current.Resources["ToolbarButtonStyle"] }, "ApiUsage" + id);
    }

    private static string AttemptState(ApiUsageEntry row)
    {
        static string Reason(ApiLimitReason code) => code switch
        {
            ApiLimitReason.Rate => Pick("请求过快", "Rate limit"),
            ApiLimitReason.Balance => Pick("余额用完", "Balance exhausted"),
            ApiLimitReason.Project => Pick("项目支出上限", "Project spending limit"),
            ApiLimitReason.Key => Pick("密钥支出上限", "API key spending limit"),
            ApiLimitReason.Organization => Pick("组织支出上限", "Organization spending limit"),
            ApiLimitReason.Usage => Pick("组织用量上限", "Organization usage limit"),
            ApiLimitReason.Quota => Pick("配额受限", "Quota limit"),
            _ => Pick("原因未明", "Reason unclear")
        };

        if (row.Limit != null)
        {
            var counts = Pick(
                $"批量提交  尝试 {row.Attempted}/{row.Limit}  收到 {row.Received}  已保存 {row.Saved}  拒绝 {row.Rejected}  结果未知 {row.Unknown}",
                $"Batch  attempts {row.Attempted}/{row.Limit}  received {row.Received}  saved {row.Saved}  rejected {row.Rejected}  unknown {row.Unknown}");
            if (row.Limits is { Length: > 0 } reasons)
                counts += "\nHTTP 429  " + string.Join("  ", reasons.Select(e => $"{Reason(e.Reason)} × {e.Count}"));
            return counts;
        }

        var state = row.Query ? Pick("查单", "Lookup") : Pick("提交", "Submission");
        state += row.Unknown > 0 ? Pick("  结果未知", "  unknown")
            : row.Rejected > 0 ? Pick("  收到拒绝", "  rejected") : Pick("  已收到", "  received");
        if (row.HttpStatus != null) state += "  HTTP " + row.HttpStatus;
        if (row.HttpStatus == 429)
        {
            if (row.Limits is not [var detail]) return state + Pick("  未记录原因", "  Reason not recorded");
            state += "  " + Reason(detail.Reason);
            if (detail.RetryAtUtc is { } time)
                state += Pick("\n当时建议等到 ", "\nSuggested then: wait until ") + time.ToLocalTime().ToString("yyyy-MM-dd HH:mm:ss");
        }
        return state;
    }

    private static string UsageTotals(ApiUsageEntry[] rows)
    {
        string Count(Func<ApiUsageEntry,int?> get)
        {
            var known = rows.Select(get).OfType<int>().ToArray();
            if (known.Length == 0) return "—";
            return known.Sum(x => (long)x).ToString("N0") +
                (known.Length == rows.Length ? "" : Pick("（部分）", " (partial)"));
        }
        string Sum(decimal[] values, string unit, string missing)
        {
            if (values.Length == 0) return missing;
            try
            {
                return values.Sum().ToString("G29", CultureInfo.CurrentCulture) + unit
                    + (values.Length == rows.Length ? "" : Pick("（部分）", " (partial)"));
            }
            catch (OverflowException) { return Pick("数值超出范围", "Out of range"); }
        }
        string Interim(bool any) => !any ? "" : rows.Length == 1
            ? Pick("（中途）", " (interim)") : Pick("（含中途值）", " (includes interim figures)");
        var charges = rows.Where(e => e.ProviderCost.HasValue).ToArray();
        var sum = Sum(charges.Select(e => e.ProviderCost!.Value).ToArray(),
            charges.All(e => e.Credits) ? " credits" : Pick(" 服务计价单位", " provider units"),
            Pick("未返回", "not reported"));
        if (rows.Length > 0 && rows[0].Workspace == WorkspaceKind.Video)
        {
            string Time(Func<ApiVideoUsage, decimal?> get) => Sum(
                rows.Select(e => e.Video == null ? null : get(e.Video)).OfType<decimal>().ToArray(),
                Pick(" 秒", " s"), "—");
            var duration = Time(v => v.TotalSeconds);
            var source = Time(v => v.InputSeconds);
            var clip = Time(v => v.OutputSeconds);
            var models = rows.Select(r => r.Video?.ServedModel).OfType<string>().Distinct().ToArray();
            var detail = models.Length == 0 ? "" : Pick("\n实际服务模型  ", "\nServed model  ") + string.Join(", ", models);
            return Pick($"总时长 {duration}  输入 {source}  输出 {clip}\n回报费用 {sum}",
                $"Total {duration}  input {source}  output {clip}\nProvider cost {sum}") + detail;
        }
        string input = Count(e => e.PromptTokens), output = Count(e => e.CompletionTokens);
        output += Interim(rows.Any(e => e.Interim.OutputTokens));
        sum += Interim(rows.Any(e => e.Interim.Cost));
        var estimated = rows.Select(e => e.EstimatedUsd).OfType<decimal>().ToArray();
        var quote = estimated.Length == 0 ? "—" : "USD " + Sum(estimated, "", "—");
        return Pick($"输入 {input}  输出 {output} 词元  回报费用 {sum}  目录估价 {quote}",
            $"In {input}  out {output} tokens  provider cost {sum}  estimate {quote}");
    }
}
