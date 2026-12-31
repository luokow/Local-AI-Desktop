using System.Net;
using System.Text.Json;

namespace QwenLocalChat.Core;

public sealed record VideoApiPlan(string Resolution, string Ratio, int Duration, bool Audio, int Seed)
{
    public const int MinimumSeconds = 2;
    public const int MaximumSeconds = 30;

    public static VideoApiPlan For(VideoGenerationSettings settings, string prompt)
    {
        if (settings.DurationSeconds is < MinimumSeconds or > MaximumSeconds || settings.Width <= 0 || settings.Height <= 0 ||
            !settings.RandomSeed && settings.Seed is < 0 or > int.MaxValue)
            throw new ArgumentException("万相 3.0  2–30 s  Seed 0–2147483647");
        var frame = Frame(settings.Width, settings.Height);
        return new(frame.Resolution, frame.Ratio, settings.DurationSeconds,
            !VideoPromptComposer.Inspect(prompt).RequiresSilentOutput, settings.RandomSeed ? -1 : (int)settings.Seed);
    }

    public static (string Resolution, string Ratio) Frame(int width, int height)
    {
        ArgumentOutOfRangeException.ThrowIfNegativeOrZero(width);
        ArgumentOutOfRangeException.ThrowIfNegativeOrZero(height);
        double aspect = (double)width / height;
        var ratios = new (string Name, double Ratio)[] { ("16:9", 16d/9), ("21:9", 21d/9), ("4:3", 4d/3),
            ("1:1", 1), ("3:4", .75), ("9:16", 9d/16) };
        var ratio = ratios.MinBy(r => Math.Abs(Math.Log(aspect / r.Ratio)));
        var resolution = Math.Min(width,height) switch
        {
            <= 480 => "480P", <= 720 => "720P", _ => "1080P",
        };
        return (resolution, ratio.Name);
    }

    public static IReadOnlyList<(string Type, string Path)> ActivePictures(VideoMediaInputs input)
    {
        var media = input.ActiveInputs();
        var refs = media.ResolvedReferenceImages();
        if (media.ResolvedReferenceAudios().Count > 0 || media.ResolvedReferenceVideos().Count > 0 || refs.Count > 10)
            throw new InvalidDataException();
        static string Required(string? path) => string.IsNullOrWhiteSpace(path) ? throw new InvalidDataException() : path;
        return media.Mode switch
        {
            VideoConditioningMode.Text => [],
            VideoConditioningMode.FirstFrame => [("first_frame", Required(media.FirstFramePath))],
            VideoConditioningMode.FirstLastFrame => [("first_frame", Required(media.FirstFramePath)), ("last_frame", Required(media.LastFramePath))],
            VideoConditioningMode.SingleReferenceImage when refs.Count > 0 => refs.Select(path => ("reference_image", Required(path))).ToArray(),
            _ => throw new InvalidDataException(),
        };
    }
}

// The pending row is durable before POST. With no task ID the outcome is uncertain;
// with an ID the only allowed network operation on resume is a lookup.
public sealed record VideoApiPending(ChatApiProfile Target, VideoQueuedJob Request,
    VideoApiPlan Plan, string? TaskId = null);

public enum VideoPollStatus { Waiting, Running, Completed, Failed, Expired }

public static partial class MediaApiClient
{
    private static string? Field(JsonElement parent, string name) => parent.ValueKind == JsonValueKind.Object &&
        parent.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() : null;

    private static bool ValidId(string? id) => id is { Length: > 0 and <= 160 } &&
        id.All(c => char.IsAsciiLetterOrDigit(c) || c is '-' or '_');

    private static void CheckTarget(ChatApiConnection connection, VideoApiPending pending)
    {
        var profile = connection.Profile;
        if (profile.Protocol != ChatApiProtocol.DashScopeVideo || pending.Target.Protocol != profile.Protocol ||
            profile.ScopeId != pending.Target.ScopeId || profile.Model != pending.Target.Model ||
            profile.Endpoint.AbsoluteUri != pending.Target.Endpoint.AbsoluteUri ||
            !profile.Endpoint.AbsoluteUri.EndsWith(ChatApiProtocolInfo.VideoSubmission, StringComparison.Ordinal))
            throw Invalid();
    }

    public static async Task<string> SubmitVideoAsync(ChatApiConnection connection, VideoApiPending pending,
        IReadOnlyList<byte[]> pictures, CancellationToken token)
    {
        CheckTarget(connection, pending);
        if (pending.TaskId != null || string.IsNullOrWhiteSpace(pending.Request.Prompt)) throw Invalid();
        var selected = VideoApiPlan.ActivePictures(pending.Request.Media);
        // The desktop encoder strips metadata and flattens transparency. Never
        // label original or legacy PNG bytes as an opaque JPEG upload.
        if (selected.Count != pictures.Count || pictures.Any(p => p.Length is < 5 or > 20_000_000
                || p[0] != 0xff || p[1] != 0xd8 || p[2] != 0xff || p[^2] != 0xff || p[^1] != 0xd9)
            || pictures.Sum(p => (long)p.Length) > 45_000_000) throw Invalid();
        var input = new Dictionary<string,object> { ["prompt"] = pending.Request.Prompt };
        if (pictures.Count != 0)
            input["media"] = pictures.Select((bytes, i) => new
            {
                type = selected[i].Type, url = "data:image/jpeg;base64," + Convert.ToBase64String(bytes)
            }).ToArray();
        var plan = pending.Plan;
        var message = ChatApiWireFormat.Post(connection.Profile.Endpoint, new
        {
            model = connection.Profile.Model, input, parameters = new
            {
                resolution = plan.Resolution, ratio = plan.Ratio, duration = plan.Duration, audio = plan.Audio,
                seed = plan.Seed, prompt_extend = false
            }
        });
        message.Headers.Add("X-DashScope-Async", "enable");
        using var result = await RequestAsync(connection, message, 1024 * 1024, token).ConfigureAwait(false);
        if (!result.RootElement.TryGetProperty("output",out var output) ||
            Field(output, "task_id") is not { } task || !ValidId(task) ||
            task.Contains(connection.ApiKey, StringComparison.Ordinal)) throw Invalid();
        return task;
    }

    public static async Task<VideoPollStatus> PollVideoAsync(ChatApiConnection connection, VideoApiPending pending,
        string outputPath, CancellationToken token)
    {
        CheckTarget(connection, pending);
        if (!ValidId(pending.TaskId) || pending.TaskId!.Contains(connection.ApiKey, StringComparison.Ordinal)) throw Invalid();
        var endpoint = connection.Profile.Endpoint;
        var url = endpoint.AbsoluteUri[..^ChatApiProtocolInfo.VideoSubmission.Length] + "/tasks/" + pending.TaskId;
        using var doc = await RequestAsync(connection, new HttpRequestMessage(HttpMethod.Get, url), 1024 * 1024, token)
            .ConfigureAwait(false);
        if (!doc.RootElement.TryGetProperty("output",out var row) || Field(row,"task_id") != pending.TaskId) throw Invalid();
        switch (Field(row, "task_status"))
        {
            case "PENDING": return VideoPollStatus.Waiting;
            case "RUNNING": return VideoPollStatus.Running;
            case "FAILED" or "CANCELED" or "CANCELLED": return VideoPollStatus.Failed;
            case "UNKNOWN": return VideoPollStatus.Expired;
            case "SUCCEEDED":
                if (Field(row,"video_url") is not { } value || value.Contains(connection.ApiKey,StringComparison.Ordinal)
                    || Uri.UnescapeDataString(value).Contains(connection.ApiKey,StringComparison.Ordinal)
                    || !Uri.TryCreate(value, UriKind.Absolute, out var link)
                    || !SafeResultUrl(endpoint,link)) throw Invalid();
                await DownloadVideoAsync(link,outputPath,token).ConfigureAwait(false);
                return VideoPollStatus.Completed;
            default: throw Invalid();
        }
    }

    private static bool SafeResultUrl(Uri service, Uri url)
    {
        if (!string.IsNullOrEmpty(url.UserInfo) || !string.IsNullOrEmpty(url.Fragment)) return false;
        if (service.GetLeftPart(UriPartial.Authority) == url.GetLeftPart(UriPartial.Authority)) return true;
        var host = url.IdnHost;
        return url.Scheme == Uri.UriSchemeHttps && url.IsDefaultPort && url.HostNameType == UriHostNameType.Dns &&
            host.EndsWith(".aliyuncs.com", StringComparison.OrdinalIgnoreCase) &&
            host.Contains(".oss-", StringComparison.OrdinalIgnoreCase);
    }

    private static async Task DownloadVideoAsync(Uri url, string path, CancellationToken token)
    {
        const int limit = 384 * 1024 * 1024;
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(token);
        deadline.CancelAfter(TimeSpan.FromMinutes(8));
        bool created = false;
        try
        {
            // The signed media URL is never persisted. No service token or cookies on this request.
            using var response = await Http.GetAsync(url, HttpCompletionOption.ResponseHeadersRead, deadline.Token).ConfigureAwait(false);
            if (response.StatusCode != HttpStatusCode.OK || response.Content.Headers.ContentLength is > limit or 0) throw Invalid();
            await using var input = await response.Content.ReadAsStreamAsync(deadline.Token).ConfigureAwait(false);
            await using var output = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None, 65536, true);
            created = true;
            var buffer = new byte[65536];
            int count;
            while ((count = await input.ReadAsync(buffer, deadline.Token).ConfigureAwait(false)) > 0)
            {
                if (output.Position + count > limit) throw Invalid();
                await output.WriteAsync(buffer.AsMemory(0,count), deadline.Token).ConfigureAwait(false);
            }
            if (output.Position < 32) throw Invalid();
            await output.FlushAsync(deadline.Token).ConfigureAwait(false);
        }
        catch (Exception)
        {
            if (created) File.Delete(path);
            token.ThrowIfCancellationRequested();
            throw Invalid();
        }
    }
}
