using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

// Transient observations belong to one editor. Only Save commits them to the matching model.
internal sealed class ApiEvidenceView
{
    internal ChatApiModelList? Directory { get; set; }
    private ApiModelEvidence _trial = new();
    internal void Reset(bool clearDirectory)
    {
        if (clearDirectory) Directory = null;
        _trial = new();
    }

    internal void Received(ApiTrialReceipt receipt) => _trial = _trial.WithReceipt(receipt);

    internal ApiModelEvidence For(ChatApiProfile? selected, ChatApiProtocol protocol, string address, string model,
        bool savedKey, bool sameOptions = true)
    {
        string id;
        try { id = ChatApiProtocolInfo.ValidateModel(model, protocol); }
        catch (ArgumentException) { return new(); }
        var prior = savedKey && selected?.Protocol == protocol && selected.Model == id && selected.Endpoint.AbsoluteUri == address
            ? selected.Evidence : new ApiModelEvidence();
        var facts = sameOptions ? prior : new ApiModelEvidence(prior.Declaration);
        if (Directory?.Declarations.GetValueOrDefault(id) is { } declaration)
            facts = facts with { Declaration = declaration };
        return facts with { Received = facts.Received | _trial.Received,
            LastReceivedAt = _trial.LastReceivedAt ?? facts.LastReceivedAt };
    }

    internal static string Scope(ChatApiProfile? service, IEnumerable<ChatApiProfile> profiles,
        IEnumerable<string?>? draftScopes, string? active)
    {
        if (service == null) return Pick("新服务只保存在当前工作区。", "New service for this workspace only.");
        var scopes = profiles.Where(p => p.ServiceId == service.ServiceId).Select(p => p.ScopeId).ToHashSet();
        var count = draftScopes?.Count(id => id != null && scopes.Contains(id));
        var used = active != null && scopes.Contains(active);
        return Pick($"本工作区有 {scopes.Count} 个模型共用地址、协议和密钥" +
            (count.HasValue ? $"，已载入的关联稿件 {count} 份" : "") + (used ? "，含当前稿。" : "。") +
            "同一网关的后端和留存规则可能不同。",
            $"In this workspace, {scopes.Count} model(s) share the URL, protocol and key" +
            (count.HasValue ? $", linked to {count} loaded draft(s)" : "") + (used ? ", including this draft." : ".") +
            " Backends and retention may vary within a gateway.");
    }

    internal static string Describe(ChatApiProtocol protocol, ApiModelEvidence facts)
    {
        static string Yn(bool? value) => value switch
        {
            true => Pick("支持", "yes"), false => Pick("不支持", "no"), _ => Pick("未知", "unknown")
        };
        string Seen(ApiTrialReceipt flag) => facts.Received.HasFlag(flag) ? Pick("已收到", "received") : Pick("未验证", "unverified");
        var row = facts.Declaration;
        var limit = row?.ContextWindowTokens is int tokens
            ? (row.LimitSource == "context_length" ? Pick("上下文", "context") : Pick("输入上限", "input limit")) +
              $" {tokens:N0} ({row.LimitSource})"
            : Pick("上下文未知", "context unknown");
        var input = Yn(row?.AcceptsImages) + (row?.ImageSource is { } source ? $" ({source})" : "");
        var listed = row == null ? "" : Pick($"  目录 {row.ListedAt.ToLocalTime():yyyy-MM-dd}", $"  list {row.ListedAt.ToLocalTime():yyyy-MM-dd}");
        if (row?.TextTariff is { } price)
            listed += Pick($"  每百万文字词元输入 {price.Input * 1_000_000m:G29}、输出 {price.Output * 1_000_000m:G29} 美元，每次另计 {price.Request:G29} 美元",
                $"  Text per million tokens: USD {price.Input * 1_000_000m:G29} in, {price.Output * 1_000_000m:G29} out, plus USD {price.Request:G29} per request");
        var time = facts.LastReceivedAt is { } at ? Pick($"  最近 {at.ToLocalTime():yyyy-MM-dd HH:mm}", $"  latest {at.ToLocalTime():yyyy-MM-dd HH:mm}") : "";
        var (declared, client, received) = protocol switch
        {
            ChatApiProtocol.OpenAIImages => (
                Pick($"图片输出{Yn(row?.OutputsImages)}，图片输入{input}", $"image output {Yn(row?.OutputsImages)}, image input {input}"),
                Pick("文字生图或上传参考图改图，接收 PNG", "Generate or edit with reference images, receive PNG"),
                Pick($"生图 PNG {Seen(ApiTrialReceipt.Image)}，改图 PNG {Seen(ApiTrialReceipt.Edit)}",
                    $"Generated PNG {Seen(ApiTrialReceipt.Image)}, edited PNG {Seen(ApiTrialReceipt.Edit)}")),
            ChatApiProtocol.DashScopeVideo => (
                Pick($"视频输出{Yn(row?.OutputsVideo)}，图片输入{input}", $"video output {Yn(row?.OutputsVideo)}, image input {input}"),
                Pick("文字、首尾帧或参考图，按编号查询", "Text, keyframes or references, lookup by task ID"),
                Pick($"编号{Seen(ApiTrialReceipt.VideoId)}，样片{Seen(ApiTrialReceipt.VideoDownload)}，带图未验证",
                    $"ID {Seen(ApiTrialReceipt.VideoId)}, clip {Seen(ApiTrialReceipt.VideoDownload)}, image input unverified")),
            ChatApiProtocol.QwenMt or ChatApiProtocol.TranslationChat => (
                Pick($"文字输出{Yn(row?.OutputsText)}，{limit}", $"text output {Yn(row?.OutputsText)}, {limit}"),
                Pick("提取的文字和术语，要求返回等长译文列表", "Extracted text and terms, matching translation list required"),
                Pick($"两条译文列表{Seen(ApiTrialReceipt.TranslationList)}，译文质量未验证",
                    $"Two-item list {Seen(ApiTrialReceipt.TranslationList)}, quality unverified")),
            _ => (
                Pick($"文字输入{Yn(row?.AcceptsText)}、输出{Yn(row?.OutputsText)}，图片输入{input}，{limit}",
                    $"text input {Yn(row?.AcceptsText)}, output {Yn(row?.OutputsText)}, image input {input}, {limit}"),
                !ChatApiClient.SupportsImageSample(protocol) ? Pick("可发文字，此协议未接入带图发送", "Text only. Image input unavailable in this adapter")
                : row?.AcceptsImages == true ? Pick("可发文字或单图", "Text or one image")
                : Pick("可发文字。发送单图需要目录声明支持", "Text. Image sending requires declared support"),
                Pick($"文字{Seen(ApiTrialReceipt.Text)}，带图文字回复{Seen(ApiTrialReceipt.ChatWithImage)}，识图准确性未验证",
                    $"Text {Seen(ApiTrialReceipt.Text)}, image request reply {Seen(ApiTrialReceipt.ChatWithImage)}, accuracy unverified"))
        };
        return Pick($"服务声明　{declared}{listed}\n客户端　{client}\n本账号试发　{received}{time}",
            $"Service   {declared}{listed}\nClient   {client}\nAccount tests   {received}{time}");
    }
}
