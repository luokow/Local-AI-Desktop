using System.Text.Json;

namespace QwenLocalChat.Core;

public enum SetupResponse { Invalid, Unknown, Loading, AliasMissing, AliasMatches, NodeMissing, NodesPresent }
public sealed record SetupProbeResult(SetupResponse Response, string? MissingNode = null);

// Separate from lifecycle probes: no process ownership, launches, stop requests or credentials.
// The caller must explicitly request the check. Even redirects stay disabled on the loopback client.
public static class LocalSetupProbe
{
    public static Uri? BaseAddress(string host, int port) =>
        host is "127.0.0.1" or "::1" && port is >= 1 and <= 65535
            ? new UriBuilder(Uri.UriSchemeHttp, host, port).Uri : null;

    public static async Task<SetupProbeResult> CheckAsync(ModelServiceConfig text, VideoModelProfile? video,
        CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        var address = video is null ? BaseAddress(text.BindHost, text.Port)
            : BaseAddress(video.Service.BindHost, video.Service.Port);
        if (address is null || video is null && (text.Port < 1024 || string.IsNullOrWhiteSpace(text.ModelAlias)))
            return new(SetupResponse.Invalid);

        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(token);
        timeout.CancelAfter(TimeSpan.FromSeconds(4));
        using var http = new HttpClient(new SocketsHttpHandler
        {
            UseProxy = false, AllowAutoRedirect = false, UseCookies = false
        }) { BaseAddress = address, MaxResponseContentBufferSize = 1024 * 1024 };
        try
        {
            if (video is not null)
            {
                using var stats = await Get("system_stats");
                if (!HasObject(stats.RootElement, "system") || video.RequiredNodeClasses.Count is < 1 or > 32)
                    return new(SetupResponse.Unknown);
                foreach (var node in video.RequiredNodeClasses.Distinct(StringComparer.Ordinal))
                {
                    if (string.IsNullOrWhiteSpace(node) || node.Length > 160 || node is "." or ".."
                        || node.Any(char.IsControl) || node.IndexOfAny(['/', '\\']) >= 0) return new(SetupResponse.Invalid);
                    using var details = await Get("object_info/" + Uri.EscapeDataString(node));
                    if (details.RootElement.ValueKind != JsonValueKind.Object) return new(SetupResponse.Unknown);
                    if (!HasObject(details.RootElement, node)) return new(SetupResponse.NodeMissing, node);
                }
                return new(SetupResponse.NodesPresent);
            }
            using var response = await http.GetAsync("health", timeout.Token);
            if (response.StatusCode == System.Net.HttpStatusCode.ServiceUnavailable) return new(SetupResponse.Loading);
            if (!response.IsSuccessStatusCode) return new(SetupResponse.Unknown);
            using var health = JsonDocument.Parse(await response.Content.ReadAsByteArrayAsync(timeout.Token));
            if (health.RootElement.ValueKind != JsonValueKind.Object
                || !health.RootElement.TryGetProperty("status", out var status)
                || status.ValueKind != JsonValueKind.String || status.GetString() != "ok") return new(SetupResponse.Unknown);
            using var models = await Get("v1/models");
            if (models.RootElement.ValueKind != JsonValueKind.Object
                || !models.RootElement.TryGetProperty("data", out var data) || data.ValueKind != JsonValueKind.Array)
                return new(SetupResponse.Unknown);
            var aliases = data.EnumerateArray()
                .Where(m => m.ValueKind == JsonValueKind.Object && m.TryGetProperty("id", out var id) && id.ValueKind == JsonValueKind.String)
                .Select(m => m.GetProperty("id").GetString()).Where(id => !string.IsNullOrWhiteSpace(id)).ToArray();
            if (aliases.Length == 0) return new(SetupResponse.Unknown);
            return new(aliases.Contains(text.ModelAlias, StringComparer.Ordinal)
                ? SetupResponse.AliasMatches : SetupResponse.AliasMissing);
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested) { return new(SetupResponse.Unknown); }
        catch (Exception ex) when (ex is HttpRequestException or IOException or JsonException)
        { return new(SetupResponse.Unknown); }

        async Task<JsonDocument> Get(string path)
        {
            using var result = await http.GetAsync(path, timeout.Token);
            result.EnsureSuccessStatusCode();
            return JsonDocument.Parse(await result.Content.ReadAsByteArrayAsync(timeout.Token));
        }

        static bool HasObject(JsonElement root, string key) => root.ValueKind == JsonValueKind.Object
            && root.TryGetProperty(key, out var value) && value.ValueKind == JsonValueKind.Object;
    }
}
