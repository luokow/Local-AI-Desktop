using System.Net;
using System.Net.Http.Headers;
using System.Text.Json;

namespace QwenLocalChat.Core;

public sealed record ChatApiModelList(IReadOnlyList<string> Models, bool Incomplete)
{
    public IReadOnlyDictionary<string, ApiModelDeclaration> Declarations { get; init; }
        = new Dictionary<string, ApiModelDeclaration>(StringComparer.Ordinal);
}

public static partial class ChatApiClient
{
    public static async Task<ChatApiModelList> ListModelsAsync(
        ChatApiConnection connection, TimeSpan timeout, CancellationToken cancellationToken)
    {
        const int maxPages = 20, maxModels = 10_000, pageBytes = 8 * 1024 * 1024;
        int remaining = 24 * 1024 * 1024;
        cancellationToken.ThrowIfCancellationRequested();
        using var limit = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        var token = limit.Token;
        try
        {
            // All pages share one deadline, including receipt of the last response body.
            limit.CancelAfter(timeout);
            var protocol = connection.Profile.Protocol;
            var directory = ChatApiProtocolInfo.ModelDirectory(connection.Profile.Endpoint.AbsoluteUri, protocol).AbsoluteUri;
            string separator = directory.Contains('?') ? "&" : "?";
            var parameter = protocol switch
            {
                ChatApiProtocol.Gemini => "pageToken",
                ChatApiProtocol.Anthropic => "after_id",
                _ => "after"
            };
            var models = new List<string>();
            var declarations = new Dictionary<string, ApiModelDeclaration>(StringComparer.Ordinal);
            ChatApiModelList Finish(bool incomplete) => new(models, incomplete) { Declarations = declarations };
            var cursors = new HashSet<string>(StringComparer.Ordinal);
            var url = directory;
            for (int number = 1; ; number++)
            {
                token.ThrowIfCancellationRequested();
                var (page, length) = await FetchDirectoryPageAsync(
                    connection, url, number, Math.Min(remaining, pageBytes), token).ConfigureAwait(false);
                remaining -= length;
                token.ThrowIfCancellationRequested();
                foreach (var id in page.Models)
                {
                    if (declarations.ContainsKey(id)) continue;
                    if (models.Count == maxModels) return Finish(true);
                    models.Add(id);
                    declarations.Add(id, page.Declarations[id]);
                }
                token.ThrowIfCancellationRequested();
                if (page.Incomplete || page.Next is not { Length: > 0 } next)
                    return Finish(page.Incomplete);
                if (number == maxPages || models.Count == maxModels || remaining == 0 || !cursors.Add(next))
                    return Finish(true);

                // Never resolve a server-provided URL or carry its query into a credentialed request.
                var name = page.Numbered ? "page_no" : parameter;
                url = $"{directory}{separator}{name}={Uri.EscapeDataString(next)}";
            }
        }
        catch (Exception) when (cancellationToken.IsCancellationRequested)
        {
            throw new OperationCanceledException(cancellationToken);
        }
        catch (Exception) when (limit.IsCancellationRequested)
        {
            throw new ChatApiRequestException("API 请求超时，请稍后重试。", "The API request timed out. Try again later.");
        }
        catch (ChatApiRequestException) { throw; }
        catch (HttpRequestException error) when (error.HttpRequestError == HttpRequestError.ConfigurationLimitExceeded)
        {
            throw new ChatApiRequestException("模型列表响应过大，请手动填写模型 ID。",
                "The model list response is too large. Enter the model ID manually.");
        }
        catch (Exception error) when (error is HttpRequestException or IOException)
        {
            throw new ChatApiRequestException("API 连接失败或中断，请检查网络和服务地址。",
                "The API connection failed or was interrupted. Check the network and service URL.");
        }
        catch (Exception)
        {
            throw new ChatApiRequestException("无法读取模型列表，请检查所选协议或手动填写模型 ID。",
                "Could not read the model list. Check the protocol or enter the model ID manually.");
        }
    }

    private static async Task<(ChatApiDirectoryPage Page, int Length)> FetchDirectoryPageAsync(
        ChatApiConnection connection, string url, int number, int byteLimit, CancellationToken token)
    {
        using var request = new HttpRequestMessage(HttpMethod.Get, url);
        var protocol = connection.Profile.Protocol;
        var key = connection.ApiKey;
        switch (protocol)
        {
            case ChatApiProtocol.ChatCompletions or ChatApiProtocol.OpenAIChat or ChatApiProtocol.Responses:
            case ChatApiProtocol.DashScopeVideo or ChatApiProtocol.OpenAIImages or ChatApiProtocol.TranslationChat or ChatApiProtocol.QwenMt:
                request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", key);
                break;
            case ChatApiProtocol.AzureOpenAI:
                request.Headers.Add("api-key", key);
                break;
            case ChatApiProtocol.Anthropic or ChatApiProtocol.XApiKeyChat:
                request.Headers.Add("x-api-key", key);
                if (protocol == ChatApiProtocol.Anthropic) request.Headers.Add("anthropic-version", "2023-06-01");
                break;
            case ChatApiProtocol.Gemini:
                request.Headers.Add("x-goog-api-key", key);
                break;
            default:
                throw ChatApiWireFormat.Invalid();
        }

        using var response = await Http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, token).ConfigureAwait(false);
        if (!response.IsSuccessStatusCode)
        {
            int status = (int)response.StatusCode;
            if (response.StatusCode is HttpStatusCode.NotFound or HttpStatusCode.MethodNotAllowed or HttpStatusCode.NotImplemented)
                throw new ChatApiRequestException($"模型列表接口不可用（HTTP {status}），请检查服务地址或手动填写模型 ID。",
                    $"Model listing is unavailable (HTTP {status}). Check the service URL or enter the model ID manually.", status);
            throw await StatusErrorAsync(response, token).ConfigureAwait(false);
        }

        // Bound the actual body, including chunked responses with no Content-Length.
        await response.Content.LoadIntoBufferAsync(byteLimit, token).ConfigureAwait(false);
        ReadOnlyMemory<byte> json = await response.Content.ReadAsByteArrayAsync(token).ConfigureAwait(false);
        token.ThrowIfCancellationRequested();
        int length = json.Length;
        if (json.Span.StartsWith("\uFEFF"u8)) json = json[3..];
        using var document = JsonDocument.Parse(json);
        var page = ChatApiDirectoryPage.Parse(document.RootElement, protocol, key, number, connection.Profile.Endpoint);
        if (response.StatusCode == HttpStatusCode.PartialContent) page = page with { Incomplete = true };
        return (page, length);
    }
}
