namespace QwenLocalChat.Core;

public static partial class ChatApiClient
{
    public static async Task TestModelAsync(
        ChatApiConnection connection, bool stream, TimeSpan timeout, CancellationToken cancellationToken, bool includeImage = false)
    {
        // Await and discard the validated reply. Returning the original Task would expose its result.
        await CompleteAsync(Limited(connection), TestMessages(connection.Profile.Protocol, includeImage), stream, timeout, onDelta: null,
            cancellationToken: cancellationToken).ConfigureAwait(false);
    }

    public static bool SupportsImageSample(ChatApiProtocol protocol) =>
        protocol is ChatApiProtocol.OpenAIChat or ChatApiProtocol.Responses;

    private static ChatMessage[] TestMessages(ChatApiProtocol protocol, bool includeImage)
    {
        if (!includeImage) return [new("user", "Reply only with OK.")];
        if (!SupportsImageSample(protocol)) throw ChatApiWireFormat.Invalid();
        return [new("user", "What color is this image? Reply with one word.")
        {
            ApiImage = new ChatApiImage("image/png", Convert.FromBase64String(MediaApiClient.SamplePng))
        }];
    }

    public static void CheckImageSample(ChatApiConnection connection, bool stream)
    {
        using var request = BuildTextSample(connection, stream, true);
    }

    internal static HttpRequestMessage BuildTextSample(ChatApiConnection connection, bool stream, bool includeImage = false) =>
        Adapter(connection.Profile.Protocol).Build(Limited(connection), TestMessages(connection.Profile.Protocol, includeImage), stream);

    private static ChatApiConnection Limited(ChatApiConnection connection)
    {
        const int cap = 128;
        var profile = connection.Profile;
        var options = profile.Options;
        var limited = profile with
        {
            Options = options with { MaxTokens = Math.Min(options.MaxTokens ?? cap, cap) }
        };

        return connection.AsTrial(limited);
    }
}
