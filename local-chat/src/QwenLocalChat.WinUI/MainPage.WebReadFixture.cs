#if LOCALAI_WEBREAD_FIXTURE && !DEBUG
#error The private web fixture must never be included in a non-Debug build.
#endif
#if LOCALAI_WEBREAD_FIXTURE && DEBUG
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    // Compiled only into an explicitly instrumented Debug candidate. The
    // ordinary build contains neither this hook nor a loopback exception.
    private static async Task<PublicWebPage> ReadPrivateWebFixtureOrPublicAsync(string value, CancellationToken token)
    {
        const string marker = "https://public-web-fixture.invalid/article";
        if (!string.Equals(value, marker, StringComparison.Ordinal)) return await PublicWebReader.ReadAsync(value, token);
        var root = Environment.GetEnvironmentVariable("LOCAL_AI_FRAME_TEST");
        if (string.IsNullOrWhiteSpace(root) || !int.TryParse(await File.ReadAllTextAsync(Path.Combine(root, "web-fixture-port.txt"), token), out var port)
            || port is < 1 or > 65535) throw new InvalidOperationException("Private fixture is not configured.");
        using var handler = new SocketsHttpHandler { UseCookies = false, UseProxy = false, AllowAutoRedirect = false };
        using var client = new HttpClient(handler) { Timeout = TimeSpan.FromSeconds(10) };
        using var response = await client.GetAsync($"http://127.0.0.1:{port}/article", HttpCompletionOption.ResponseHeadersRead, token);
        return await PublicWebReader.ExtractResponseAsync(new Uri(marker), response, token);
    }
}
#endif
