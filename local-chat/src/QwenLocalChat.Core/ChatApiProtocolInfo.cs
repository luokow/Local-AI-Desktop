using System.Globalization;

namespace QwenLocalChat.Core;

public static class ChatApiProtocolInfo
{
    public static Uri ParseEndpoint(string? input, ChatApiProtocol protocol)
    {
        static ArgumentException Invalid() => new(Pick(
            "请填写 HTTPS 地址，不含登录信息、查询参数或片段。仅 127.0.0.1、[::1] 和 localhost 可用 HTTP。",
            "Enter an HTTPS URL without credentials, query or fragment. HTTP is only allowed for 127.0.0.1, [::1] and localhost."));
        if (!Enum.IsDefined(protocol) || string.IsNullOrWhiteSpace(input) || input.Any(char.IsControl)) throw Invalid();
        var text = input.Trim();
        if (text.IndexOfAny(['?', '#', '\\']) >= 0 || text.Any(char.IsWhiteSpace)
            || !Uri.TryCreate(text, UriKind.Absolute, out var uri) || !uri.IsWellFormedOriginalString()
            || uri.Scheme is not ("https" or "http") || uri.Host.Length == 0 || uri.Port == 0
            || uri.UserInfo.Length != 0 || Uri.UnescapeDataString(text).Any(char.IsControl))
            throw Invalid();

        // Uri canonicalizes numeric loopbacks. Check the original authority as well.
        var authority = text[(uri.Scheme.Length + 3)..].Split('/', 2)[0];
        if (authority.Contains('@') || authority.EndsWith(':')) throw Invalid();
        if (uri.Scheme == "http")
        {
            var rawHost = uri.HostNameType == UriHostNameType.IPv6
                ? authority[..(authority.IndexOf(']') + 1)]
                : authority.Split(':', 2)[0];
            if (rawHost is not ("127.0.0.1" or "[::1]") && !rawHost.Equals("localhost", StringComparison.OrdinalIgnoreCase))
                throw Invalid();
        }

        var path = uri.AbsolutePath.TrimEnd('/');
        var end = uri.AbsoluteUri.TrimEnd('/');
        var tail = OperationSuffix(protocol);
        // Remove the optional collection suffix before adding a default version.
        // Reopening any normalized address must reproduce the identical route.
        if (protocol == ChatApiProtocol.Gemini)
        {
            if (path.Contains("/models/", StringComparison.Ordinal) || path.EndsWith(":generateContent", StringComparison.Ordinal)
                || path.EndsWith(":streamGenerateContent", StringComparison.Ordinal))
                throw new ArgumentException(Pick("Gemini 只填版本基地址，模型 ID 在下方填写。",
                    "Use the Gemini version base URL and enter the model ID separately."));
            if (path.EndsWith("/models", StringComparison.Ordinal))
            {
                path = path[..^7].TrimEnd('/');
                end = end[..^7].TrimEnd('/');
            }
        }
        if (path.Length == 0)
        {
            if (protocol == ChatApiProtocol.DashScopeVideo && IsBailian(uri.IdnHost)) end += "/api/v1";
            else if (protocol == ChatApiProtocol.QwenMt && IsBailian(uri.IdnHost)) end += "/compatible-mode/v1";
            else if (protocol == ChatApiProtocol.AzureOpenAI) end += "/openai/v1";
            else if (uri.Host == "generativelanguage.googleapis.com" && protocol == ChatApiProtocol.Gemini) end += "/v1beta";
            else if (uri.Host == "api.anthropic.com" && protocol == ChatApiProtocol.Anthropic
                     || uri.Host == "api.openai.com" && protocol is ChatApiProtocol.OpenAIChat or ChatApiProtocol.Responses
                         or ChatApiProtocol.OpenAIImages or ChatApiProtocol.TranslationChat)
                end += "/v1";
        }

        if (!path.EndsWith(tail, StringComparison.Ordinal)) end += tail;
        // Keep the generic .107 path rule intact, including custom gateway prefixes.
        if (protocol != ChatApiProtocol.ChatCompletions && new[] { "/chat/completions", "/responses", "/messages",
                "/images/generations", "/images/edits", VideoSubmission }
            .Any(other => other != tail && path.EndsWith(other, StringComparison.Ordinal)))
            throw new ArgumentException(Pick("地址的接口路径和所选协议不符，请核对服务地址。",
                "The endpoint path does not match the selected protocol."));
        return Uri.TryCreate(end, UriKind.Absolute, out var endpoint) ? endpoint : throw Invalid();
    }

    public static Uri ModelDirectory(string? address, ChatApiProtocol protocol)
    {
        var endpoint = ParseEndpoint(address, protocol);
        var url = endpoint.AbsoluteUri.TrimEnd('/');
        var suffix = OperationSuffix(protocol);
        var prefix = url[..^suffix.Length];
        if (protocol == ChatApiProtocol.DashScopeVideo && endpoint.Scheme == "https" && endpoint.IsDefaultPort &&
            IsBailian(endpoint.IdnHost) && prefix == endpoint.GetLeftPart(UriPartial.Authority) + "/api/v1")
            return new Uri(prefix + "/models?capabilities=VG");
        // Never substitute a provider host for a user gateway, even when its path looks familiar.
        if (protocol is ChatApiProtocol.ChatCompletions or ChatApiProtocol.OpenAIChat or ChatApiProtocol.Responses
            or ChatApiProtocol.QwenMt or ChatApiProtocol.TranslationChat or ChatApiProtocol.OpenAIImages)
        {
            if (prefix == "https://openrouter.ai/api/v1")
                return new Uri(prefix + "/models/user");
            if (protocol == ChatApiProtocol.Responses && prefix == "https://api.grok.com/v1")
                return new Uri(prefix + "/language-models");
            if (protocol != ChatApiProtocol.OpenAIImages && endpoint.Scheme == "https" && endpoint.IsDefaultPort && IsBailian(endpoint.IdnHost)
                && prefix == endpoint.GetLeftPart(UriPartial.Authority) + "/compatible-mode/v1")
                return new Uri(endpoint, "/api/v1/models?capabilities=TG");
        }
        return new Uri(prefix + "/models");
    }

    private static bool IsBailian(string host)
        => host is "dashscope.aliyuncs.com" or "dashscope-us.aliyuncs.com" or "dashscope-intl.aliyuncs.com"
            || host.Split('.') is [ { Length: > 0 }, "cn-beijing" or "ap-southeast-1" or "ap-northeast-1"
            or "cn-hongkong" or "eu-central-1" or "us-east-1", "maas", "aliyuncs", "com" ];

    internal const string VideoSubmission = "/services/aigc/video-generation/video-synthesis";

    private static string OperationSuffix(ChatApiProtocol protocol) => protocol switch
        {
            ChatApiProtocol.OpenAIImages => "/images/generations",
            ChatApiProtocol.DashScopeVideo => VideoSubmission,
            ChatApiProtocol.Anthropic => "/messages",
            ChatApiProtocol.Responses => "/responses",
            ChatApiProtocol.Gemini => "",
            _ => "/chat/completions"
        };

    public static string ValidateModel(string? model, ChatApiProtocol protocol)
    {
        if (!Enum.IsDefined(protocol) || string.IsNullOrWhiteSpace(model) || model.Any(char.IsControl))
            throw new ArgumentException(Pick("请填写有效的 API 模型名称。", "Enter a valid API model name."));
        var id = model.Trim();
        if (protocol != ChatApiProtocol.Gemini) return id;
        if (id.StartsWith("models/", StringComparison.Ordinal)) id = id[7..];
        if (id is "" or "." or ".." || id.Any(c => !char.IsAsciiLetterOrDigit(c) && c is not ('.' or '-' or '_')))
            throw new ArgumentException(Pick("请填写 Gemini 模型 ID，不要包含地址、路径或查询参数。",
                "Enter just the Gemini model ID, without a URL, path or query."));
        return id;
    }

    public static void ValidateOptions(ChatApiOptions options, ChatApiProtocol protocol)
    {
        if (!Enum.IsDefined(protocol) || options == null)
            throw new ArgumentException(Pick("请选择可用的 API 协议。", "Choose an available API protocol."));
        if (options.MaxTokens is <= 0)
            throw new ArgumentException(Pick("最大输出须为正整数，或留空。", "Enter a positive output limit or leave it blank."));
        int top = protocol == ChatApiProtocol.Anthropic ? 1 : 2;
        if (options.Temperature is { } t && (!double.IsFinite(t) || t < 0 || t > top))
            throw new ArgumentException(Pick($"温度须在 0 至 {top} 之间，或留空。", $"Enter a temperature from 0 to {top} or leave it blank."));
    }

    private static string Pick(string chinese, string english)
        => CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "en" ? english : chinese;
}
