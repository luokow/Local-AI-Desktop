using System.Globalization;
using System.Net.Http.Headers;
using System.Text.Json;

namespace QwenLocalChat.Core;

/// <summary>Explicit single requests only. The workspace owns confirmation, task identity and result validation.</summary>
public static partial class MediaApiClient
{
    private static readonly HttpClient Http = new(new SocketsHttpHandler
    {
        AllowAutoRedirect = false, UseCookies = false, ConnectTimeout = TimeSpan.FromSeconds(20),
        PooledConnectionLifetime = TimeSpan.FromMinutes(5),
    }) { Timeout = Timeout.InfiniteTimeSpan };

    private static string Pick(string cn, string en) =>
        CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "en" ? en : cn;

    private static InvalidDataException Invalid() => new(Pick(
        "API 回执不完整或与所选模型、任务不符。请先查服务记录，避免重复提交。",
        "The API response is incomplete or for a different model or job. Check the provider before resubmitting."));

    private static void CheckResponse(HttpResponseMessage response)
    {
        if (response.IsSuccessStatusCode) return;
        int code = (int)response.StatusCode;
        throw new HttpRequestException(code switch
        {
            401 or 403 => Pick("API 拒绝访问，请核对服务、密钥和模型权限。", "Access denied. Check the service, API key and model permissions."),
            429 => Pick("服务限流或额度不足，请先核对服务用量。", "Rate or quota limit. Check provider usage."),
            >= 300 and < 400 => Pick("已拒绝跳转，请填写最终的服务地址。", "Redirect refused. Use the final endpoint."),
            _ => Pick($"API 请求失败（HTTP {code}）。请核对服务记录。", $"API request failed (HTTP {code}). Check the provider."),
        }, null, response.StatusCode);
    }

    private static async Task<JsonDocument> RequestAsync(ChatApiConnection target, HttpRequestMessage message,
        int limit, CancellationToken token)
    {
        using (message)
        {
            message.Headers.Authorization = new AuthenticationHeaderValue("Bearer", target.ApiKey);
            using var deadline = CancellationTokenSource.CreateLinkedTokenSource(token);
            deadline.CancelAfter(TimeSpan.FromMinutes(8));
            try
            {
                using var response = await Http.SendAsync(message, HttpCompletionOption.ResponseHeadersRead,
                    deadline.Token).ConfigureAwait(false);
                CheckResponse(response);
                await response.Content.LoadIntoBufferAsync(limit, deadline.Token).ConfigureAwait(false);
                var bytes = await response.Content.ReadAsByteArrayAsync(deadline.Token).ConfigureAwait(false);
                var doc = JsonDocument.Parse(bytes);
                if (doc.RootElement.ValueKind == JsonValueKind.Object &&
                    (!doc.RootElement.TryGetProperty("error", out var error) || error.ValueKind == JsonValueKind.Null)
                    && (!doc.RootElement.TryGetProperty("model", out var model) ||
                        model.ValueKind == JsonValueKind.String && model.GetString() == target.Profile.Model))
                    return doc;
                doc.Dispose();
                throw Invalid();
            }
            catch (OperationCanceledException) when (token.IsCancellationRequested) { throw; }
            catch (HttpRequestException error) when (error.StatusCode != null) { throw; }
            catch (Exception error) when (error is OperationCanceledException or IOException or JsonException or HttpRequestException)
            {
                throw Invalid();
            }
        }
    }

    public static async Task<byte[]> ImageAsync(ChatApiConnection target, string prompt, ImageGenerationSettings settings,
        IReadOnlyList<byte[]> references, CancellationToken token)
    {
        if (target.Profile.Protocol != ChatApiProtocol.OpenAIImages || !settings.IsValid || string.IsNullOrWhiteSpace(prompt)
            || references.Count > 4 || references.Any(p => p.Length == 0) || references.Sum(p => (long)p.Length) > 50_000_000)
            throw Invalid();
        var model = target.Profile.Model;
        var size = $"{settings.Width}x{settings.Height}";
        var endpoint = target.Profile.Endpoint;
        HttpRequestMessage message;
        if (references.Count == 0)
            message = ChatApiWireFormat.Post(endpoint, new { model, prompt, size, n = 1 });
        else
        {
            var form = new MultipartFormDataContent
            {
                { new StringContent(model), "model" },
                { new StringContent(prompt), "prompt" },
                { new StringContent(size), "size" },
                { new StringContent("1"), "n" },
            };
            for (var i = 0; i < references.Count; i++)
            {
                var part = new ByteArrayContent(references[i]);
                part.Headers.ContentType = new MediaTypeHeaderValue("image/png");
                form.Add(part, references.Count == 1 ? "image" : "image[]", $"reference-{i+1}.png");
            }
            message = new HttpRequestMessage(HttpMethod.Post, new Uri(endpoint, "edits")) { Content = form };
        }
        using var result = await RequestAsync(target, message, 40 * 1024 * 1024, token).ConfigureAwait(false);
        if (!result.RootElement.TryGetProperty("data", out var data) || data.ValueKind != JsonValueKind.Array ||
            data.GetArrayLength() != 1 || data[0].ValueKind != JsonValueKind.Object ||
            !data[0].TryGetProperty("b64_json", out var encoded) || encoded.ValueKind != JsonValueKind.String ||
            !encoded.TryGetBytesFromBase64(out var png) || png.Length < 45 ||
            !png.AsSpan(0,8).SequenceEqual(new byte[] { 137,80,78,71,13,10,26,10 })) throw Invalid();
        return png;
    }
}
