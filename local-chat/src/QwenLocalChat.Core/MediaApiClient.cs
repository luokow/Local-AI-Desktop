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

    private static async Task CheckResponseAsync(HttpResponseMessage response, CancellationToken token,
        ApiUsageAttempt? attempt)
    {
        if (response.IsSuccessStatusCode) return;
        int code = (int)response.StatusCode;
        if (code == 429)
        {
            // The provider has already declined this request. Stopping while
            // its explanation is still arriving must not erase that status.
            ApiLimitNotice limit;
            try { limit = await ApiLimitNotice.ReadAsync(response, token).ConfigureAwait(false); }
            catch (OperationCanceledException) when (token.IsCancellationRequested) { limit = ApiLimitNotice.Unclear; }
            attempt?.ResponseError(code, limit);
            throw new HttpRequestException("HTTP 429 · " + Pick(limit.Chinese, limit.English), null, response.StatusCode);
        }
        throw new HttpRequestException(code switch
        {
            401 or 403 => Pick("API 拒绝访问，请核对服务、密钥和模型权限。", "Access denied. Check the service, API key and model permissions."),
            >= 300 and < 400 => Pick("已拒绝跳转，请填写最终的服务地址。", "Redirect refused. Use the final endpoint."),
            _ => Pick($"API 请求失败（HTTP {code}）。请核对服务记录。", $"API request failed (HTTP {code}). Check the provider."),
        }, null, response.StatusCode);
    }

    private static async Task<JsonDocument> RequestAsync(ChatApiConnection target, HttpRequestMessage message,
        int limit, CancellationToken token, ApiUsageAttempt? attempt)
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
                if (!response.IsSuccessStatusCode) attempt?.ResponseError((int)response.StatusCode);
                await CheckResponseAsync(response, deadline.Token, attempt).ConfigureAwait(false);
                await response.Content.LoadIntoBufferAsync(limit, deadline.Token).ConfigureAwait(false);
                var bytes = await response.Content.ReadAsByteArrayAsync(deadline.Token).ConfigureAwait(false);
                var doc = JsonDocument.Parse(bytes);
                if (doc.RootElement.ValueKind == JsonValueKind.Object &&
                    (!doc.RootElement.TryGetProperty("error", out var error) || error.ValueKind == JsonValueKind.Null)
                    && (!doc.RootElement.TryGetProperty("model", out var model) ||
                        model.ValueKind == JsonValueKind.String && model.GetString() is { } actual &&
                        (actual == target.Profile.Model || target.Profile.Protocol == ChatApiProtocol.OpenAIImages &&
                            ImageApiSizeRules.AliasFor(actual) == target.Profile.Model)))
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
        IReadOnlyList<byte[]> references, CancellationToken token, string? quality = null, byte[]? mask = null)
    {
        var message = BuildImageRequest(target, prompt, settings, references, quality, mask);
        var png = await ReadImageAsync(target, message, token).ConfigureAwait(false);
        return png;
    }

    internal static HttpRequestMessage BuildImageRequest(ChatApiConnection target, string prompt,
        ImageGenerationSettings settings, IReadOnlyList<byte[]> references, string? quality = null, byte[]? mask = null)
    {
        if (target.Profile.Protocol != ChatApiProtocol.OpenAIImages || !settings.IsApiValid || string.IsNullOrWhiteSpace(prompt)
            || quality is not (null or "low" or "medium" or "high" or "xhigh" or "max")
            || ImageApiSizeRules.Validate(target.Profile, settings, quality) != null
            || mask != null && (references.Count == 0 || mask.Length is < 45 or >= 4_000_000 ||
                !mask.AsSpan(0,8).SequenceEqual(new byte[] { 137,80,78,71,13,10,26,10 }))
            || references.Count > 4 || references.Any(p => p.Length == 0) || references.Sum(p => (long)p.Length) > 50_000_000)
            throw Invalid();
        var model = target.Profile.Model;
        var size = $"{settings.Width}x{settings.Height}";
        var endpoint = target.Profile.Endpoint;
        HttpRequestMessage message;
        if (references.Count == 0)
            message = quality == null ? ChatApiWireFormat.Post(endpoint, new { model, prompt, size, n = 1 })
                : ChatApiWireFormat.Post(endpoint, new { model, prompt, size, n = 1, quality });
        else
        {
            var form = new MultipartFormDataContent
            {
                { new StringContent(model), "model" },
                { new StringContent(prompt), "prompt" },
                { new StringContent(size), "size" },
                { new StringContent("1"), "n" },
            };
            if (quality != null) form.Add(new StringContent(quality), "quality");
            if (mask != null)
            {
                var maskPart = new ByteArrayContent(mask);
                maskPart.Headers.ContentType = new MediaTypeHeaderValue("image/png");
                form.Add(maskPart, "mask", "mask.png");
            }
            for (var i = 0; i < references.Count; i++)
            {
                var part = new ByteArrayContent(references[i]);
                part.Headers.ContentType = new MediaTypeHeaderValue("image/png");
                form.Add(part, references.Count == 1 ? "image" : "image[]", $"reference-{i+1}.png");
            }
            message = new HttpRequestMessage(HttpMethod.Post, new Uri(endpoint, "edits")) { Content = form };
        }
        return message;
    }

    private static async Task<byte[]> ReadImageAsync(ChatApiConnection target, HttpRequestMessage message, CancellationToken token)
    {
        using var request = message;
        token.ThrowIfCancellationRequested();
        var attempt = ApiUsageAttempt.Begin(target, request: request);
        using var result = await RequestAsync(target, request, 64 * 1024 * 1024, token, attempt).ConfigureAwait(false);
        if (!result.RootElement.TryGetProperty("data", out var data) || data.ValueKind != JsonValueKind.Array ||
            data.GetArrayLength() != 1 || data[0].ValueKind != JsonValueKind.Object ||
            !data[0].TryGetProperty("b64_json", out var encoded) || encoded.ValueKind != JsonValueKind.String ||
            !encoded.TryGetBytesFromBase64(out var png) || png.Length < 45 ||
            !png.AsSpan(0,8).SequenceEqual(new byte[] { 137,80,78,71,13,10,26,10 })) throw Invalid();
        attempt?.Received(result.RootElement);
        return png;
    }
}
