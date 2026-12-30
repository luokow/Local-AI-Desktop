namespace QwenLocalChat.Core;

public static partial class ChatApiClient
{
    public static async Task TestModelAsync(
        ChatApiConnection connection, bool stream, TimeSpan timeout, CancellationToken cancellationToken)
    {
        const int cap = 128;
        var profile = connection.Profile;
        var options = profile.Options;
        var limited = profile with
        {
            Options = options with { MaxTokens = Math.Min(options.MaxTokens ?? cap, cap) }
        };

        // Await and discard the validated reply. Returning the original Task would expose its result.
        await CompleteAsync(new ChatApiConnection(limited, connection.ApiKey),
            [new("user", "Reply only with OK.")], stream, timeout, onDelta: null,
            cancellationToken: cancellationToken).ConfigureAwait(false);
    }
}
