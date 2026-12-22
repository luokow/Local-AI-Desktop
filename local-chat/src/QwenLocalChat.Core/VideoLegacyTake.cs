using System.Text.Json;
using System.Text.Json.Nodes;

namespace QwenLocalChat.Core;

/// <summary>Recover only known Local AI H3 keyframe/text graphs. Never run file-supplied nodes
/// or follow their filenames. A frame must match a previously chosen local file by content.</summary>
public static class VideoLegacyTake
{
    private const string ReadGraph = """
        import sys, av
        with open(sys.argv[1], "rb") as f, av.open(f, format="mov", options={"protocol_whitelist": "file", "enable_drefs": "0"}) as c:
            graph = c.metadata.get("prompt", "")
            if len(graph) <= 262144 and next(c.decode(video=0), None) is not None:
                print(graph)
        """;

    public static async Task<string?> ReadEmbeddedGraphAsync(VideoModelProfile profile, string output, CancellationToken token = default)
    {
        if (!string.Equals(Path.GetExtension(output), ".mp4", StringComparison.OrdinalIgnoreCase)) return null;
        return await VideoSoundtrackProbe.RunPyAvAsync(profile.Service.ComfyUiRoot, output, ReadGraph, token).ConfigureAwait(false);
    }

    public static async Task<VideoQueuedJob?> RecoverAsync(VideoModelProfile profile, string sessionId,
        string output, IReadOnlyList<string?> knownImages, CancellationToken token = default)
    {
        if (profile.Id != "minimax-h3" || !string.Equals(Path.GetExtension(output), ".mp4", StringComparison.OrdinalIgnoreCase))
            return null;
        var payload = await ReadEmbeddedGraphAsync(profile, output, token).ConfigureAwait(false);
        if (string.IsNullOrWhiteSpace(payload)) return null;
        try
        {
            var graph = JsonNode.Parse(payload)?.AsObject();
            if (graph is null || graph["13"]?["class_type"]?.GetValue<string>() != "SaveVideo"
                || graph["7"]?["class_type"]?.GetValue<string>() is not ("KSampler" or "LocalAiH3CheckpointSampler")
                || graph["7"]?["inputs"]?["positive"]?[0]?.GetValue<string>() != "5"
                || graph["12"]?["inputs"]?["fps"]?.GetValue<double>() != profile.Capabilities.FramesPerSecond
                || graph["5"]?["inputs"] is not JsonObject shot
                || graph["7"]?["inputs"] is not JsonObject sampler
                || graph["13"]?["inputs"] is not JsonObject save
                || shot["prompt"]?.GetValue<string>() is not { Length: > 0 } prompt
                || shot["length"]?.GetValue<int>() is not int length
                || graph.Any(n => n.Value?["class_type"]?.GetValue<string>() is "LoadVideo" or "LoadAudio"))
                return null;

            var capabilities = profile.Capabilities;
            var durations = Enumerable.Range(capabilities.MinimumDurationSeconds,
                    capabilities.MaximumDurationSeconds - capabilities.MinimumDurationSeconds + 1)
                .Where(d => capabilities.AlignFrames(d) == length).ToList();
            if (durations.Count != 1) return null;
            var lora = graph[ComfyUiWorkflowVideoClient.MiniMaxH3LoraNodeId]?["inputs"];
            if (lora is not null && (lora["lora_name"]?.GetValue<string>() is not { } loraFileName
                || !H3LoraCatalog.IsSafeFileName(loraFileName)
                || (!string.Equals(loraFileName, ComfyUiWorkflowVideoClient.MiniMaxH3LoraFileName, StringComparison.Ordinal)
                    && H3LoraCatalog.Find(H3LoraCatalog.Discover(profile.Service.ComfyUiRoot), loraFileName) is null)))
                return null;
            var settings = new VideoGenerationSettings
            {
                Width = shot["width"]!.GetValue<int>(), Height = shot["height"]!.GetValue<int>(),
                DurationSeconds = durations[0], Seed = sampler["seed"]!.GetValue<long>(), RandomSeed = false,
                Steps = sampler["steps"]!.GetValue<int>(), OutputFormat = save["format"]!.GetValue<string>(),
                VideoCodec = save["codec"]!.GetValue<string>(), LoraEnabled = lora is not null,
                LoraStrength = lora?["strength_model"]?.GetValue<double>() ?? VideoGenerationSettings.SafeDefaults.LoraStrength,
                LoraFileName = lora?["lora_name"]?.GetValue<string>() is { } selected && selected != H3LoraCatalog.LegacyFileName
                    ? selected : null,
            };
            if (settings.Validate().Count > 0 || capabilities.Validate(settings).Count > 0) return null;

            var hashes = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            async Task<string?> FrameAsync(string key)
            {
                if (shot[key] is not JsonArray link || link.Count != 2 || link[1]?.GetValue<int>() != 0
                    || link[0]?.GetValue<string>() is not { } id
                    || graph[id]?["class_type"]?.GetValue<string>() != "LoadImage"
                    || graph[id]?["is_changed"]?[0]?.GetValue<string>() is not { Length: 64 } expected) return null;
                foreach (var path in knownImages.Distinct(StringComparer.OrdinalIgnoreCase))
                {
                    if (string.IsNullOrWhiteSpace(path) || !File.Exists(path)) continue;
                    var actual = await VideoVersionFiles.DigestAsync(path, token).ConfigureAwait(false);
                    if (!string.Equals(actual, expected, StringComparison.OrdinalIgnoreCase)) continue;
                    hashes[path] = actual;
                    return path;
                }
                return null;
            }
            var first = await FrameAsync("first_frame").ConfigureAwait(false);
            var last = await FrameAsync("last_frame").ConfigureAwait(false);
            if ((shot.ContainsKey("first_frame") && first is null) || (shot.ContainsKey("last_frame") && last is null))
                return null;
            var mode = first is not null
                ? last is not null ? VideoConditioningMode.FirstLastFrame : VideoConditioningMode.FirstFrame
                : last is not null ? VideoConditioningMode.LastFrame : VideoConditioningMode.Text;
            var kind = graph["5"]?["class_type"]?.GetValue<string>();
            if (mode == VideoConditioningMode.Text
                ? kind != "MiniMaxH3ReferenceToVideo" || graph.Any(n => n.Value?["class_type"]?.GetValue<string>() == "LoadImage")
                : kind != "MiniMaxH3ImageToVideo") return null;

            var media = new VideoMediaInputs(mode, first, last);
            if (media.Validate(profile.EffectiveMedia).Count != 0) return null;
            return new VideoQueuedJob(sessionId, prompt, settings, media)
            {
                Origin = new(new VideoDraftText(prompt), null, profile.Id, null, hashes,
                    sampler["workflow_sha256"]?.GetValue<string>(), Recovered: true),
            };
        }
        catch (Exception error) when (error is JsonException or InvalidOperationException or ArgumentException
            or FormatException or InvalidCastException or IndexOutOfRangeException or OverflowException or NullReferenceException)
        {
            return null;
        }
    }
}
