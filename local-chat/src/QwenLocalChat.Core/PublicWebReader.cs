using System.Net;
using System.Net.Http.Headers;
using System.Net.Sockets;
using System.Text;

namespace QwenLocalChat.Core;

public sealed record PublicWebPage(Uri Source, DateTimeOffset RetrievedAt, string Title, string Text, bool Truncated);
public enum PublicWebFailure { InvalidAddress, NonPublic, Redirect, HttpStatus, TooLarge, ContentType, Encoding, Empty }
public sealed class PublicWebException(PublicWebFailure reason, int? status = null) : InvalidOperationException(reason.ToString())
{
    public PublicWebFailure Reason { get; } = reason;
    public int? Status { get; } = status;
}

/// <summary>Explicit, anonymous one-page reading. No redirect, proxy, credentials or automatic fetch.</summary>
public static class PublicWebReader
{
    public const int MaxAddressCharacters = 2048;
    public const int MaxBytes = 1_048_576;
    public const int MaxCharacters = 120_000;

    public static bool TryValidateUrl(string? value, out Uri? uri)
    {
        try { return TryValidateUrlCore(value, out uri); }
        catch (Exception error) when (error is UriFormatException or ArgumentException)
        {
            uri = null;
            return false;
        }
    }

    private static bool TryValidateUrlCore(string? value, out Uri? uri)
    {
        uri = null;
        if (string.IsNullOrWhiteSpace(value) || value.Length > MaxAddressCharacters
            || !Uri.TryCreate(value.Trim(), UriKind.Absolute, out var parsed) || parsed.AbsoluteUri.Length > MaxAddressCharacters
            || parsed.Scheme is not ("http" or "https") || parsed.UserInfo.Length != 0 || string.IsNullOrWhiteSpace(parsed.IdnHost)) return false;
        foreach (var pair in parsed.Query.TrimStart('?').Split('&', StringSplitOptions.RemoveEmptyEntries))
        {
            string name;
            try { name = Uri.UnescapeDataString(pair.Split('=', 2)[0]).Replace("-", "_", StringComparison.Ordinal).ToLowerInvariant(); }
            catch (UriFormatException) { return false; }
            if (name is "key" or "apikey" or "auth" or "authorization" or "passwd" or "sig" or "session" or "sessionid"
                || name.EndsWith("_key", StringComparison.Ordinal) || name.Contains("token", StringComparison.Ordinal)
                || name.Contains("secret", StringComparison.Ordinal) || name.Contains("signature", StringComparison.Ordinal)
                || name.Contains("password", StringComparison.Ordinal) || name.Contains("credential", StringComparison.Ordinal)) return false;
        }
        var host = parsed.IdnHost.TrimEnd('.');
        if (host.Equals("localhost", StringComparison.OrdinalIgnoreCase) || host.EndsWith(".localhost", StringComparison.OrdinalIgnoreCase)
            || host.EndsWith(".local", StringComparison.OrdinalIgnoreCase) || host.EndsWith(".internal", StringComparison.OrdinalIgnoreCase)) return false;
        if (IPAddress.TryParse(host.Trim('[', ']'), out var address) && !IsPublicAddress(address)) return false;
        uri = parsed;
        return true;
    }

    public static bool IsPublicAddress(IPAddress address)
    {
        if (address.IsIPv4MappedToIPv6) address = address.MapToIPv4();
        var b = address.GetAddressBytes();
        if (address.AddressFamily == AddressFamily.InterNetwork)
        {
            if (b[0] is 0 or 10 or 127 || b[0] >= 224 || b[0] == 100 && b[1] is >= 64 and <= 127
                || b[0] == 169 && b[1] == 254 || b[0] == 172 && b[1] is >= 16 and <= 31
                || b[0] == 192 && (b[1] == 168 || b[1] == 0 && b[2] is 0 or 2 || b[1] == 88 && b[2] == 99
                    || b[1] == 31 && b[2] == 196 || b[1] == 52 && b[2] == 193 || b[1] == 175 && b[2] == 48)
                || b[0] == 198 && (b[1] is 18 or 19 || b[1] == 51 && b[2] == 100)
                || b[0] == 203 && b[1] == 0 && b[2] == 113) return false;
            return true;
        }
        if (address.AddressFamily != AddressFamily.InterNetworkV6 || address.ScopeId != 0 || (b[0] & 0xe0) != 0x20) return false;
        // Exclude IETF protocol-assignment, documentation and tunnelling ranges.
        if (b[0] == 0x20 && b[1] == 0x01 && (b[2] is 0 or 1 || b[2] == 0x0d && b[3] == 0xb8)
            || b[0] == 0x20 && b[1] == 0x02 || b[0] == 0x3f && b[1] == 0xff && (b[2] & 0xf0) == 0) return false;
        return true;
    }

    public static bool ArePublicAddresses(IReadOnlyCollection<IPAddress> addresses)
        => addresses.Count > 0 && addresses.All(IsPublicAddress);

    private static async ValueTask<Stream> ConnectPublicAsync(SocketsHttpConnectionContext context, CancellationToken token)
    {
        var addresses = await Dns.GetHostAddressesAsync(context.DnsEndPoint.Host, token).ConfigureAwait(false);
        // Mixed answers are rejected, not filtered: the selected destination must be unambiguous and safe.
        if (!ArePublicAddresses(addresses))
            throw new PublicWebException(PublicWebFailure.NonPublic);
        Exception? failure = null;
        foreach (var address in addresses)
        {
            var socket = new Socket(address.AddressFamily, SocketType.Stream, ProtocolType.Tcp);
            try
            {
                await socket.ConnectAsync(new IPEndPoint(address, context.DnsEndPoint.Port), token).ConfigureAwait(false);
                return new NetworkStream(socket, ownsSocket: true);
            }
            catch (Exception error) when (error is SocketException or IOException)
            {
                failure = error;
                socket.Dispose();
            }
            catch { socket.Dispose(); throw; }
        }
        throw new IOException("Could not connect to the public destination.", failure);
    }

    public static async Task<PublicWebPage> ReadAsync(string value, CancellationToken token = default)
    {
        if (!TryValidateUrl(value, out var uri)) throw new PublicWebException(PublicWebFailure.InvalidAddress);
        using var handler = new SocketsHttpHandler
        {
            AllowAutoRedirect = false, UseCookies = false, UseProxy = false, Credentials = null,
            AutomaticDecompression = DecompressionMethods.None, ConnectCallback = ConnectPublicAsync,
        };
        using var client = new HttpClient(handler) { Timeout = System.Threading.Timeout.InfiniteTimeSpan };
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(token);
        deadline.CancelAfter(TimeSpan.FromSeconds(15));
        var requestUri = new UriBuilder(uri!) { Fragment = "" }.Uri;
        using var request = new HttpRequestMessage(HttpMethod.Get, requestUri)
        {
            Version = HttpVersion.Version11,
            VersionPolicy = HttpVersionPolicy.RequestVersionExact,
        };
        request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("text/html"));
        request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("text/plain"));
        using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, deadline.Token).ConfigureAwait(false);
        return await ExtractResponseAsync(uri!, response, deadline.Token).ConfigureAwait(false);
    }

    // Response processing is separate from the locked-down transport for isolated fixture tests.
    public static async Task<PublicWebPage> ExtractResponseAsync(Uri uri, HttpResponseMessage response, CancellationToken token)
    {
        if ((int)response.StatusCode is >= 300 and < 400) throw new PublicWebException(PublicWebFailure.Redirect);
        if (!response.IsSuccessStatusCode) throw new PublicWebException(PublicWebFailure.HttpStatus, (int)response.StatusCode);
        if (response.Content.Headers.ContentEncoding.Count > 0) throw new PublicWebException(PublicWebFailure.Encoding);
        var contentType = response.Content.Headers.ContentType;
        var media = contentType?.MediaType?.ToLowerInvariant();
        if (media is not ("text/html" or "text/plain")) throw new PublicWebException(PublicWebFailure.ContentType);
        var charset = contentType?.CharSet?.Trim().Trim('"').ToLowerInvariant();
        if (charset is not (null or "utf-8" or "utf8" or "us-ascii")) throw new PublicWebException(PublicWebFailure.Encoding);
        if (response.Content.Headers.ContentLength > MaxBytes) throw new PublicWebException(PublicWebFailure.TooLarge);
        await using var input = await response.Content.ReadAsStreamAsync(token).ConfigureAwait(false);
        using var output = new MemoryStream();
        var buffer = new byte[16_384];
        int count;
        while ((count = await input.ReadAsync(buffer, token).ConfigureAwait(false)) != 0)
        {
            if (output.Length + count > MaxBytes) throw new PublicWebException(PublicWebFailure.TooLarge);
            output.Write(buffer, 0, count);
        }
        return Extract(uri, media, output.ToArray(), DateTimeOffset.UtcNow);
    }

    public static PublicWebPage Extract(Uri source, string mediaType, byte[] bytes, DateTimeOffset retrievedAt)
    {
        ArgumentNullException.ThrowIfNull(source);
        ArgumentNullException.ThrowIfNull(bytes);
        if (bytes.Length > MaxBytes) throw new PublicWebException(PublicWebFailure.TooLarge);
        string text;
        try { text = new UTF8Encoding(false, true).GetString(bytes).TrimStart('\ufeff'); }
        catch (DecoderFallbackException) { throw new PublicWebException(PublicWebFailure.Encoding); }
        string title;
        if (mediaType.Equals("text/html", StringComparison.OrdinalIgnoreCase))
        {
            title = ReadTitle(text) ?? source.IdnHost;
            text = ExtractHtmlText(text);
        }
        else if (mediaType.Equals("text/plain", StringComparison.OrdinalIgnoreCase)) title = source.IdnHost;
        else throw new InvalidOperationException("Unsupported content type.");
        text = text.Trim();
        if (string.IsNullOrWhiteSpace(text)) throw new PublicWebException(PublicWebFailure.Empty);
        var truncated = text.Length > MaxCharacters;
        if (truncated) text = text[..ChatAttachmentComposer.PrefixLength(text, MaxCharacters)];
        return new(source, retrievedAt, title, text, truncated);
    }

    private static string? ReadTitle(string html)
    {
        var start = html.IndexOf("<title", StringComparison.OrdinalIgnoreCase);
        if (start < 0) return null;
        start = html.IndexOf('>', start);
        if (start < 0) return null;
        var end = html.IndexOf("</title", start + 1, StringComparison.OrdinalIgnoreCase);
        if (end < 0) return null;
        var title = WebUtility.HtmlDecode(html[(start + 1)..end]).Trim();
        return title.Length == 0 ? null : title[..Math.Min(title.Length, 200)];
    }

    private static string ExtractHtmlText(string html)
    {
        var output = new StringBuilder(Math.Min(html.Length, MaxBytes));
        var skip = "";
        for (var i = 0; i < html.Length;)
        {
            if (html[i] != '<')
            {
                if (skip.Length == 0) output.Append(html[i]);
                i++;
                continue;
            }
            if (html.AsSpan(i).StartsWith("<!--", StringComparison.Ordinal))
            {
                var end = html.IndexOf("-->", i + 4, StringComparison.Ordinal);
                i = end < 0 ? html.Length : end + 3;
                continue;
            }
            var tagStart = i + 1;
            var endTag = tagStart < html.Length && html[tagStart] == '/';
            if (endTag) tagStart++;
            var nameEnd = tagStart;
            while (nameEnd < html.Length && char.IsAsciiLetterOrDigit(html[nameEnd])) nameEnd++;
            if (nameEnd == tagStart) { if (skip.Length == 0) output.Append('<'); i++; continue; }
            var tag = html[tagStart..nameEnd].ToLowerInvariant();
            var cursor = nameEnd;
            char quote = '\0';
            for (; cursor < html.Length; cursor++)
            {
                var c = html[cursor];
                if (quote != '\0') { if (c == quote) quote = '\0'; }
                else if (c is '\'' or '"') quote = c;
                else if (c == '>') break;
            }
            if (cursor == html.Length) break;
            i = cursor + 1;
            if (skip.Length > 0) { if (endTag && tag == skip) skip = ""; continue; }
            if (!endTag && tag is "head" or "script" or "style" or "noscript" or "template" or "svg" or "math" or "iframe" or "object")
            { skip = tag; continue; }
            if (tag is "p" or "div" or "br" or "li" or "article" or "section" or "h1" or "h2" or "h3" or "tr") output.Append('\n');
            else output.Append(' ');
        }
        return WebUtility.HtmlDecode(output.ToString());
    }
}
