using System.Globalization;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace QwenLocalChat.Core;

public sealed record VideoWorkflowInspection(
    int Nodes, bool Live, bool Nested, string[] MissingNodes, string[] MissingModels,
    string[] Incompatible, VideoWorkflowTemplate? Template, string[] Models);

/// <summary>Parse as data, never as a program. JSON can only describe an existing H3 pipeline.</summary>
public static class VideoWorkflowImport
{
    public const int MaxBytes = 4 * 1024 * 1024;

    private static readonly Dictionary<string, string[]> WidgetNames = new(StringComparer.Ordinal)
    {
        ["UNETLoader"] = ["unet_name", "weight_dtype"], ["CLIPLoader"] = ["clip_name", "type", "device"],
        ["VAELoader"] = ["vae_name"], ["LoraLoaderModelOnly"] = ["lora_name", "strength_model"],
        ["LoraLoader"] = ["lora_name"], ["CheckpointLoaderSimple"] = ["ckpt_name"], ["CheckpointLoader"] = ["config_name", "ckpt_name"],
        ["CLIPVisionLoader"] = ["clip_name"], ["UpscaleModelLoader"] = ["model_name"],
        ["KSampler"] = ["seed", "", "steps", "cfg", "sampler_name", "scheduler", "denoise"],
        [H3CheckpointWorkflowBuilder.NodeClass] = ["seed", "", "steps", "cfg", "sampler_name", "scheduler", "denoise"],
        ["MiniMaxH3ImageToVideo"] = ["prompt", "width", "height", "length"],
        ["MiniMaxH3ReferenceToVideo"] = ["prompt", "width", "height", "length", "ref_image_size"],
        ["MiniMaxH3SigmaShift"] = ["shift_video", "shift_audio"], ["CLIPTextEncode"] = ["text"],
        ["ImageSharpen"] = ["sharpen_radius", "sigma", "alpha"],
        ["CreateVideo"] = ["fps"], ["SaveVideo"] = ["filename_prefix", "format", "codec"],
    };

    private static readonly Dictionary<string, string[]> ModelDirectories = new(StringComparer.Ordinal)
    {
        ["unet_name"] = ["diffusion_models", "unet"], ["clip_name"] = ["text_encoders", "clip"],
        ["vae_name"] = ["vae"], ["lora_name"] = ["loras"], ["ckpt_name"] = ["checkpoints"],
        ["model_name"] = ["upscale_models"]
    };

    private sealed record Node(string Id, string Type, JsonObject Inputs)
    {
        internal string? Str(string key) => Inputs[key] is JsonValue v && v.TryGetValue<string>(out var value) ? value : null;
        internal double Num(string key)
        {
            if (Inputs[key] is JsonValue v && v.TryGetValue<double>(out var number) && double.IsFinite(number)) return number;
            throw new InvalidDataException(Type + "." + key);
        }
        internal int Int(string key)
        {
            var n = Num(key);
            return n == Math.Truncate(n) && n is >= 0 and <= int.MaxValue ? (int)n : throw new InvalidDataException(Type + "." + key);
        }
    }

    private static string Id(JsonNode? value) => value?.ToString() ?? "";

    private static List<Node> Read(JsonObject root, out bool nested)
    {
        var nodes = new List<Node>();
        nested = false;
        if (root["nodes"] is not JsonArray)
        {
            foreach (var (id, value) in root["prompt"] as JsonObject ?? root)
            {
                if (id == "__resolved_seed") continue;
                if (value is not JsonObject n || n["inputs"] is not JsonObject inputs || n["class_type"] is null)
                    throw new InvalidDataException("ComfyUI API JSON");
                nodes.Add(new(id, Id(n["class_type"]), inputs));
            }
            return nodes;
        }

        var definitions = (root["definitions"]?["subgraphs"] as JsonArray ?? []).OfType<JsonObject>()
            .ToDictionary(sub => Id(sub["id"]), StringComparer.Ordinal);
        var visited = new HashSet<string>(StringComparer.Ordinal);
        void ReadGraph(JsonObject graph)
        {
            var links = new Dictionary<string, (string origin, int slot)>();
            foreach (var item in graph["links"] as JsonArray ?? [])
            {
                if (item is JsonArray a && a.Count >= 5)
                    links.Add(Id(a[0]), (Id(a[1]), a[2]!.GetValue<int>()));
                else if (item is JsonObject link)
                    links.Add(Id(link["id"]), (Id(link["origin_id"]), link["origin_slot"]!.GetValue<int>()));
                else throw new InvalidDataException("links");
            }
            foreach (var obj in (graph["nodes"] as JsonArray ?? []).OfType<JsonObject>())
            {
                string type = Id(obj["type"]);
                if (type is "Note" or "MarkdownNote" || Id(obj["mode"]) is "2" or "4") continue;
                if (definitions.TryGetValue(type, out var sub))
                {
                    if (visited.Add(type))
                    {
                        if (visited.Count > 32) throw new InvalidDataException("subgraphs");
                        ReadGraph(sub);
                    }
                    continue;
                }
                var inputs = new JsonObject();
                if (obj["widgets_values"] is JsonArray values && WidgetNames.TryGetValue(type, out var names))
                {
                    var afterGenerate = type == "KSampler" && values.Count == 6;
                    for (var i = 0; i < values.Count; i++)
                    {
                        int k = afterGenerate && i > 0 ? i + 1 : i;
                        if (k < names.Length && names[k].Length != 0) inputs[names[k]] = values[i]?.DeepClone();
                    }
                }
                else if (obj["widgets_values"] is JsonObject widgets) inputs = widgets.DeepClone().AsObject();
                foreach (var entry in (obj["inputs"] as JsonArray ?? []).OfType<JsonObject>())
                {
                    if (entry["link"] is null) continue;
                    if (!links.TryGetValue(Id(entry["link"]), out var source))
                        throw new InvalidDataException(type + " · link " + Id(entry["link"]));
                    if (source.origin.StartsWith('-') && inputs.ContainsKey(Id(entry["name"]))) continue;
                    inputs[Id(entry["name"])] = new JsonArray(source.origin, source.slot);
                }
                nodes.Add(new(Id(obj["id"]), type, inputs));
            }
        }
        ReadGraph(root);
        nested = visited.Count != 0;
        return nodes;
    }

    private static string[] Options(JsonObject? catalog, string type, string key)
    {
        if (catalog?[type]?["input"]?["required"]?[key] is not JsonArray { Count: > 0 } tuple) return [];
        return (tuple[0] as JsonArray ?? (tuple.Count > 1 ? tuple[1]?["options"] as JsonArray : null) ?? [])
            .Select(Id).ToArray();
    }

    private static bool ModelFound(string root, Node node, string key, string file, JsonObject? catalog)
    {
        var normalized = file.Replace('\\', '/');
        if (string.IsNullOrWhiteSpace(file) || normalized.Contains(':') ||
            normalized.Split('/').Any(part => part is "" or "." or "..")) return false;
        if (catalog?[node.Type] is not null)
        {
            var options = Options(catalog, node.Type, key);
            if (options.Length > 0) return options.Any(f => string.Equals(f.Replace('\\', '/'), normalized, StringComparison.OrdinalIgnoreCase));
        }
        var folders = node.Type == "CLIPVisionLoader" ? new[] { "clip_vision" } : ModelDirectories[key];
        return folders.Any(folder => File.Exists(Path.Combine(root, "models", folder, file)));
    }

    public static async Task<JsonObject?> DiscoverAsync(Uri service, CancellationToken token)
    {
        if (!service.IsLoopback || service.Scheme != "http") return null;
        using var handler = new HttpClientHandler { AllowAutoRedirect = false, UseProxy = false };
        using var http = new HttpClient(handler) { Timeout = TimeSpan.FromSeconds(12), MaxResponseContentBufferSize = 32 * 1024 * 1024 };
        try
        {
            var data = await http.GetByteArrayAsync(new Uri(service, "/object_info"), token).ConfigureAwait(false);
            return JsonNode.Parse(data) is JsonObject { Count: > 0 } info ? info : null;
        }
        catch (Exception ex) when (!token.IsCancellationRequested && ex is HttpRequestException or OperationCanceledException or JsonException)
        { return null; }
    }

    public static VideoWorkflowInspection Inspect(string text, string name, VideoModelProfile profile,
        string workflowPath, JsonObject? catalog = null)
    {
        if (text.Length > MaxBytes) throw new InvalidDataException("JSON > 4 MB");
        List<Node> nodes;
        bool nested;
        try
        {
            nodes = Read(JsonNode.Parse(text)?.AsObject() ?? throw new InvalidDataException("JSON"), out nested);
        }
        catch (Exception e) when (e is InvalidOperationException or JsonException or ArgumentException or FormatException
            or NullReferenceException or OverflowException or InvalidCastException)
        { throw new InvalidDataException("ComfyUI JSON", e); }
        if (nodes.Count is < 1 or > 2048) throw new InvalidDataException("ComfyUI · 1–2048 nodes");
        var models = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var missing = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var missingNodes = new HashSet<string>(StringComparer.Ordinal);
        var issues = new HashSet<string>(StringComparer.Ordinal);
        foreach (var n in nodes)
        {
            if (catalog is not null && !catalog.ContainsKey(n.Type) && n.Type is not ("Reroute" or "PrimitiveNode"))
                missingNodes.Add(n.Type);
            foreach (var key in ModelDirectories.Keys)
                if (n.Str(key) is { Length: > 0 } file)
                {
                    models.Add(file);
                    if (!ModelFound(profile.Service.ComfyUiRoot, n, key, file, catalog)) missing.Add(file);
                }
        }
        VideoWorkflowTemplate? template = null;
        if (nested) issues.Add("subgraph");
        else
        {
            try { template = Extract(nodes, name, profile, workflowPath, catalog, issues); }
            catch (InvalidDataException e) { issues.Add(e.Message); }
            catch (Exception e) when (e is InvalidOperationException or FormatException or ArgumentException or OverflowException)
            { issues.Add("H3 · links"); }
        }
        return new(nodes.Count, catalog is not null, nested, [.. missingNodes], [.. missing], [.. issues],
            missing.Count + missingNodes.Count + issues.Count == 0 ? template : null, [.. models]);
    }

    private static VideoWorkflowTemplate Extract(List<Node> source, string name, VideoModelProfile profile, string path,
        JsonObject? catalog, HashSet<string> issues)
    {
        if (!profile.SupportsH3Lora) throw new InvalidDataException("MiniMax H3");
        var baseline = Read(JsonNode.Parse(File.ReadAllText(path))!.AsObject(), out _).ToDictionary(n => n.Id);
        var nodes = source.ToDictionary(n => n.Id, StringComparer.Ordinal);
        var used = new HashSet<string>();
        Node Link(Node node, string key, int slot, params string[] allowed)
        {
            if (node.Inputs[key] is not JsonArray { Count: 2 } link || !nodes.TryGetValue(Id(link[0]), out var input)
                || Id(link[1]) != slot.ToString(CultureInfo.InvariantCulture) || !allowed.Contains(input.Type))
                throw new InvalidDataException(node.Type + "." + key);
            used.Add(input.Id);
            return input;
        }

        void Match(Node node, string original, string field)
        {
            if (!baseline.TryGetValue(original, out var value) || node.Str(field) != value.Str(field))
                issues.Add(node.Type + "." + field);
        }

        var save = source.SingleOrDefault(n => n.Type == "SaveVideo") ?? throw new InvalidDataException("SaveVideo");
        used.Add(save.Id);
        var video = Link(save, "video", 0, "CreateVideo");
        if (video.Num("fps") != profile.Capabilities.FramesPerSecond) issues.Add("fps");
        var decode = Link(video, "images", 0, "VAEDecode", "ImageSharpen");
        VideoWorkflowSharpen? sharpen = null;
        if (decode.Type == "ImageSharpen")
        {
            sharpen = new(decode.Int("sharpen_radius"), decode.Num("sigma"), decode.Num("alpha"));
            decode = Link(decode, "image", 0, "VAEDecode");
        }
        var audio = Link(video, "audio", 0, "VAEDecodeAudio");
        Match(Link(audio, "vae", 0, "VAELoader"), "4", "vae_name");
        var vae = Link(decode, "vae", 0, "VAELoader");
        Match(vae, "3", "vae_name");
        var sampler = Link(decode, "samples", 0, "KSampler", H3CheckpointWorkflowBuilder.NodeClass);
        if (Link(audio, "samples", 0, sampler.Type) != sampler) issues.Add("VAEDecodeAudio.samples");
        var conditioning = Link(sampler, "positive", 0, "MiniMaxH3ImageToVideo", "MiniMaxH3ReferenceToVideo");
        if (Link(sampler, "latent_image", 1, conditioning.Type) != conditioning) issues.Add("latent_image");
        if (Link(conditioning, "vae", 0, "VAELoader") != vae) issues.Add("vae");
        if (conditioning.Type == "MiniMaxH3ReferenceToVideo")
        {
            Match(Link(conditioning, "audio_vae", 0, "VAELoader"), "4", "vae_name");
            if (conditioning.Str("ref_image_size") is { } size && size != profile.EffectiveMedia.DefaultRefImageSize)
                issues.Add("ref_image_size");
        }
        var clip = Link(conditioning, "clip", 0, "CLIPLoader");
        Match(clip, "2", "clip_name");
        Match(clip, "2", "type");
        var negative = Link(sampler, "negative", 0, "CLIPTextEncode");
        if (Link(negative, "clip", 0, "CLIPLoader") != clip || negative.Str("text") == null)
            issues.Add("CLIPTextEncode");
        foreach (var (key, entry) in conditioning.Inputs)
        {
            if (entry is not JsonArray || key is "clip" or "vae" or "audio_vae") continue;
            if (key is "first_frame" or "last_frame" || key.StartsWith("ref_images.", StringComparison.Ordinal))
                Link(conditioning, key, 0, "LoadImage");
            else if (key.StartsWith("ref_videos.", StringComparison.Ordinal))
                Link(Link(conditioning, key, 0, "GetVideoComponents"), "video", 0, "LoadVideo");
            else if (key.StartsWith("ref_video_audios.", StringComparison.Ordinal))
                Link(Link(conditioning, key, 1, "GetVideoComponents"), "video", 0, "LoadVideo");
            else if (key.StartsWith("ref_audios.", StringComparison.Ordinal))
                Link(conditioning, key, 0, "LoadAudio");
            else issues.Add(conditioning.Type + "." + key);
        }
        var shift = Link(sampler, "model", 0, "MiniMaxH3SigmaShift");
        var model = Link(shift, "model", 0, "UNETLoader", "LoraLoaderModelOnly");
        bool lora = model.Type == "LoraLoaderModelOnly";
        double strength = 0.8;
        string? loraFileName = null;
        if (lora)
        {
            loraFileName = model.Str("lora_name");
            if (!H3LoraCatalog.IsSafeFileName(loraFileName)) issues.Add("lora_name");
            else if (!string.Equals(loraFileName, ComfyUiWorkflowVideoClient.MiniMaxH3LoraFileName, StringComparison.Ordinal)
                && H3LoraCatalog.Find(H3LoraCatalog.Discover(profile.Service.ComfyUiRoot), loraFileName) is null)
                issues.Add("lora_name");
            if (loraFileName == H3LoraCatalog.LegacyFileName) loraFileName = null;
            strength = model.Num("strength_model");
            model = Link(model, "model", 0, "UNETLoader");
        }
        Match(model, "1", "unet_name");
        Match(model, "1", "weight_dtype");
        foreach (var n in source.Where(n => !used.Contains(n.Id))) issues.Add(n.Type);

        var tuning = new VideoWorkflowParameters
        {
            Cfg = sampler.Num("cfg"), SamplerName = sampler.Str("sampler_name"), Scheduler = sampler.Str("scheduler"),
            Denoise = sampler.Num("denoise"), NegativePrompt = negative.Str("text"),
            ShiftVideo = shift.Num("shift_video"), ShiftAudio = shift.Num("shift_audio")
        };
        foreach (string key in new[] { "sampler_name", "scheduler" })
        {
            var options = Options(catalog, "KSampler", key);
            if (options.Length != 0 && !options.Contains(sampler.Str(key))) issues.Add("KSampler." + key);
        }
        var width = conditioning.Int("width");
        var height = conditioning.Int("height");
        var steps = sampler.Int("steps");
        var request = new VideoGenerationSettings { Width = width, Height = height, Steps = steps,
            DurationSeconds = profile.Capabilities.MinimumDurationSeconds, LoraEnabled = lora, LoraStrength = strength, LoraFileName = loraFileName };
        if (profile.Capabilities.Validate(request).Count > 0) issues.Add($"{width}×{height} · {steps}");
        var template = new VideoWorkflowTemplate(Guid.NewGuid().ToString("N"),
            new(name.Trim(), profile.Id, tuning, VideoGenerationCheckpointStore.ComputeWorkflowSha256(path), sharpen),
            width, height, steps, lora, strength, loraFileName);
        if (!template.IsValid()) issues.Add("H3 · parameters");
        return template;
    }


    /// <summary>Node counts cannot tell two takes with the same topology apart. Compare each input we supplied.</summary>
    public static string? ChangedEditorInput(JsonObject expected, JsonObject rendered)
    {
        if (expected.Count != rendered.Count) return "nodes";
        foreach (var (id, item) in expected)
        {
            if (item?["inputs"] is not JsonObject inputs || rendered[id]?["inputs"] is not JsonObject actual ||
                Id(item["class_type"]) != Id(rendered[id]?["class_type"])) return "node " + id;
            foreach (var (key, value) in inputs)
            {
                if (Equal(value, actual[key])) continue;
                return Id(item["class_type"]) + "." + key;
            }
            foreach (var (key, value) in actual)
                if (value is JsonArray && !inputs.ContainsKey(key)) return Id(item["class_type"]) + "." + key;
        }
        return null;

        static bool Equal(JsonNode? a, JsonNode? b)
        {
            if (JsonNode.DeepEquals(a, b)) return true;
            if (a is JsonArray { Count: 2 } left && b is JsonArray { Count: 2 } right)
                return Id(left[0]) == Id(right[0]) && Id(left[1]) == Id(right[1]);
            if (a is not JsonValue || b is not JsonValue) return false;
            if (a.GetValueKind() == JsonValueKind.Number && b.GetValueKind() == JsonValueKind.Number)
                return double.TryParse(Id(a), NumberStyles.Float, CultureInfo.InvariantCulture, out var first)
                    && double.TryParse(Id(b), NumberStyles.Float, CultureInfo.InvariantCulture, out var second) && first.Equals(second);
            return Id(a).ReplaceLineEndings("\n") == Id(b).ReplaceLineEndings("\n");
        }
    }


    // Frontend API import expects numeric node IDs. Do not replay a previous run's mutable checkpoint state.
    public static JsonObject ForEditor(JsonObject input)
    {
        var graph = input["prompt"] as JsonObject ?? input;
        var ids = graph.Where(p => p.Key != "__resolved_seed").Select((p, i) => (p.Key, id: (i + 1).ToString(CultureInfo.InvariantCulture)))
            .ToDictionary(p => p.Key, p => p.id);
        var result = new JsonObject();
        foreach (var (key, id) in ids)
        {
            var node = graph[key]!.DeepClone().AsObject();
            var inputs = node["inputs"]!.AsObject();
            if (Id(node["class_type"]) == H3CheckpointWorkflowBuilder.NodeClass)
            {
                node["class_type"] = "KSampler";
                foreach (var field in new[] { "run_id", "workflow_sha256", "start_at_step", "segment_size" }) inputs.Remove(field);
            }
            foreach (var (_, value) in inputs)
                if (value is JsonArray { Count: 2 } link && ids.TryGetValue(Id(link[0]), out var target))
                    link[0] = target;
            result[id] = node;
        }
        return result;
    }
}
