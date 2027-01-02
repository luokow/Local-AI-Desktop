using System.Text.Json;

namespace QwenLocalChat.Core;

public static partial class MediaApiClient
{
    // Synthetic inputs only. No session, current editor content, file path or conversation history.
    private const string ImagePrompt = "A blue circle on a white background.";
    private const string EditPrompt = "Add a blue circle.";
    // 256 × 256 solid black PNG, generated once from an empty 1-bit bitmap.
    internal const string SamplePng = "iVBORw0KGgoAAAANSUhEUgAAAQAAAAEAAQMAAABmvDolAAAAAXNSR0IArs4c6QAAAARnQU1BAACxjwv8YQUAAAAGUExURQAAAP///6XZn90AAAAJcEhZcwAADsMAAA7DAcdvqGQAAAAfSURBVGje7cEBDQAAAMKg909tDjegAAAAAAAAAAC+DSEAAAF/GZynAAAAAElFTkSuQmCC";
    private const string Lines = "[\"朝です。\",\"おやすみ。\"]";

    internal static VideoApiPending VideoSample(ChatApiProfile profile, string? id = null)
    {
        var job = new VideoQueuedJob("api-sample", "A blue circle moves to the right.",
            new() { Width = 864, Height = 480, DurationSeconds = 2 }, new(VideoConditioningMode.Text));
        return new(profile, job, new("480P", "16:9", 2, false, -1), id);
    }

    private static HttpRequestMessage TranslationSample(ChatApiProfile profile)
    {
        if (profile.Protocol == ChatApiProtocol.QwenMt)
            return ChatApiWireFormat.Post(profile.Endpoint, new
            {
                model = profile.Model, messages = new[] { new { role = "user", content = Lines } },
                translation_options = new { source_lang = "Japanese", target_lang = "Chinese" }
            });
        if (profile.Protocol != ChatApiProtocol.TranslationChat) throw Invalid();
        return ChatApiWireFormat.Post(profile.Endpoint, new
        {
            model = profile.Model, messages = new[]
            {
                new { role = "system", content = "Translate Japanese into Simplified Chinese." },
                new { role = "user", content = "Return only a JSON array of two strings.\n" + Lines }
            }
        });
    }

    private static HttpRequestMessage ImageSample(ChatApiConnection connection, bool edit) =>
        BuildImageRequest(connection, edit ? EditPrompt : ImagePrompt, new(), edit ? [Convert.FromBase64String(SamplePng)] : []);

    /// <summary>Build the same single request as a trial. Never send it or persist anything.</summary>
    public static void CheckSample(ChatApiConnection connection, bool edit = false, bool stream = false)
    {
        var profile = connection.Profile;
        if (profile.Model.Length == 0 || edit && profile.Protocol != ChatApiProtocol.OpenAIImages) throw Invalid();
        using var message = profile.Protocol switch
        {
            ChatApiProtocol.OpenAIImages => ImageSample(connection, edit),
            ChatApiProtocol.DashScopeVideo => BuildVideoRequest(connection, VideoSample(profile), []),
            ChatApiProtocol.QwenMt or ChatApiProtocol.TranslationChat => TranslationSample(profile),
            _ => ChatApiClient.BuildTextSample(connection, stream)
        };
    }

    public static async Task<ApiTrialReceipt> SendSampleAsync(ChatApiConnection connection, bool edit, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        if (connection.Profile.Model.Length == 0) throw Invalid();
        connection = connection.AsTrial();
        if (connection.Profile.Protocol == ChatApiProtocol.OpenAIImages)
        {
            var bytes = await ReadImageAsync(connection, ImageSample(connection, edit), token).ConfigureAwait(false);
            using var input = new MemoryStream(bytes, writable: false);
            ImageBoardExporter.CopyPngPixelsOnly(input, Stream.Null);
            return edit ? ApiTrialReceipt.Edit : ApiTrialReceipt.Image;
        }
        if (edit) throw Invalid();
        using var messageRequest = TranslationSample(connection.Profile);
        var attempt = ApiUsageAttempt.Begin(connection);
        using var response = await RequestAsync(connection, messageRequest, 8_388_608, token, attempt)
            .ConfigureAwait(false);
        if (!response.RootElement.TryGetProperty("choices", out var choices) || choices.ValueKind != JsonValueKind.Array ||
            choices.GetArrayLength() != 1 || choices[0].ValueKind != JsonValueKind.Object ||
            !choices[0].TryGetProperty("message", out var message) || Field(message, "content") is not { } body ||
            Field(choices[0], "finish_reason") is not (null or "stop")) throw Invalid();
        try
        {
            if (JsonSerializer.Deserialize<string[]>(body) is not [var first, var second] ||
                string.IsNullOrWhiteSpace(first) || string.IsNullOrWhiteSpace(second) ||
                first.Contains(connection.ApiKey, StringComparison.Ordinal) || second.Contains(connection.ApiKey, StringComparison.Ordinal))
                throw Invalid();
        }
        catch (JsonException) { throw Invalid(); }
        attempt?.Received(response.RootElement);
        return ApiTrialReceipt.TranslationList;
    }
}
