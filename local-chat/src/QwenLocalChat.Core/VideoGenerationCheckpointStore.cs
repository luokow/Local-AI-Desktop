using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

/// <summary>
/// Persists resumable video-generation progress (params + completed sampler steps + latent file).
/// Latent tensors live under the ComfyUI output tree; this store only keeps small metadata.
/// </summary>
public sealed record VideoGenerationCheckpoint(
    [property: JsonPropertyName("schema_version")] int SchemaVersion,
    [property: JsonPropertyName("profile_id")] string ProfileId,
    [property: JsonPropertyName("prompt")] string Prompt,
    [property: JsonPropertyName("width")] int Width,
    [property: JsonPropertyName("height")] int Height,
    [property: JsonPropertyName("duration_seconds")] int DurationSeconds,
    [property: JsonPropertyName("steps")] int Steps,
    [property: JsonPropertyName("seed")] long Seed,
    [property: JsonPropertyName("completed_steps")] int CompletedSteps,
    [property: JsonPropertyName("segment_size")] int SegmentSize,
    [property: JsonPropertyName("latent_file_name")] string? LatentFileName,
    [property: JsonPropertyName("latent_subfolder")] string? LatentSubfolder,
    [property: JsonPropertyName("workflow_sha256")] string WorkflowSha256,
    [property: JsonPropertyName("status")] string Status,
    [property: JsonPropertyName("updated_at_utc")] DateTimeOffset UpdatedAtUtc,
    [property: JsonPropertyName("last_error")] string? LastError = null,
    [property: JsonPropertyName("checkpoint_format")] string? CheckpointFormat = null,
    [property: JsonPropertyName("run_id")] string? RunId = null,
    [property: JsonPropertyName("session_id")] string? SessionId = null,
    [property: JsonPropertyName("prompt_sha256")] string? PromptSha256 = null,
    [property: JsonPropertyName("media_sha256")] string? MediaSha256 = null,
    [property: JsonPropertyName("lora_enabled")] bool LoraEnabled = false,
    [property: JsonPropertyName("lora_strength")] double LoraStrength = 0.8,
    [property: JsonPropertyName("workflow"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] VideoWorkflowTuning? Workflow = null,
    [property: JsonPropertyName("lora_file_name"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? LoraFileName = null)
{
    public const int CurrentSchemaVersion = 2;
    public const string H3NestedTensorFormat = "h3_nested_tensor_v1";

    /// <summary>
    /// A run with no completed boundary still needs a durable terminal status, but only a
    /// completed boundary can name a latent file that is safe to resume from.
    /// </summary>
    public static bool CanPersistH3State(int completedSteps, int totalSteps, bool boundaryFileExists)
        => completedSteps >= 0
        && completedSteps < totalSteps
        && (completedSteps == 0 || boundaryFileExists);

    public static string TerminalH3Status(string? jobStatus, int completedSteps)
    {
        if (completedSteps > 0) return "ready_to_resume";
        return string.Equals(jobStatus, "cancelled", StringComparison.Ordinal)
            ? "cancelled"
            : "failed";
    }

    public static bool CanClearAfterVerifiedOutput(VideoGenerationCheckpoint? checkpoint, string jobSessionId)
        => checkpoint is not { CheckpointFormat: H3NestedTensorFormat }
        || string.Equals(checkpoint.SessionId, jobSessionId, StringComparison.Ordinal);

    public bool CanResume =>
        Status is "ready_to_resume" or "running"
        && CompletedSteps > 0
        && CompletedSteps < Steps
        && !string.IsNullOrWhiteSpace(LatentFileName);

    public bool CanResumeH3(H3CheckpointBinding binding)
        => CanResume
        && string.Equals(CheckpointFormat, H3NestedTensorFormat, StringComparison.Ordinal)
        && string.Equals(RunId, binding.RunId, StringComparison.Ordinal)
        && string.Equals(SessionId, binding.SessionId, StringComparison.Ordinal)
        && string.Equals(ProfileId, binding.ProfileId, StringComparison.Ordinal)
        && string.Equals(WorkflowSha256, binding.WorkflowSha256, StringComparison.Ordinal)
        && string.Equals(PromptSha256, binding.PromptSha256, StringComparison.Ordinal)
        && string.Equals(MediaSha256, binding.MediaSha256, StringComparison.Ordinal)
        && Width == binding.Width
        && Height == binding.Height
        && DurationSeconds == binding.DurationSeconds
        && Steps == binding.Steps
        && Seed == binding.Seed
        && LoraEnabled == binding.LoraEnabled
        && LoraStrength.Equals(binding.LoraStrength)
        && string.Equals(LoraFileName, binding.LoraFileName, StringComparison.Ordinal);

    public static VideoGenerationCheckpoint CreateH3(
        H3CheckpointBinding binding,
        int completedSteps,
        int segmentSize,
        string status,
        string? lastError = null)
    {
        if (!binding.IsValid)
            throw new ArgumentException("H3 检查点身份无效。", nameof(binding));
        if (completedSteps < 0 || completedSteps >= binding.Steps)
            throw new ArgumentOutOfRangeException(nameof(completedSteps));

        return new VideoGenerationCheckpoint(
            CurrentSchemaVersion,
            binding.ProfileId,
            binding.Prompt,
            binding.Width,
            binding.Height,
            binding.DurationSeconds,
            binding.Steps,
            binding.Seed,
            completedSteps,
            segmentSize,
            completedSteps == 0 ? null : H3CheckpointWorkflowBuilder.FileName(binding.RunId, completedSteps),
            completedSteps == 0 ? null : "local-ai/checkpoints",
            binding.WorkflowSha256,
            status,
            DateTimeOffset.UtcNow,
            lastError,
            H3NestedTensorFormat,
            binding.RunId,
            binding.SessionId,
            binding.PromptSha256,
            binding.MediaSha256,
            binding.LoraEnabled,
            binding.LoraStrength,
            binding.Workflow,
            binding.LoraFileName);
    }
}

/// <summary>
/// Immutable identity for a MiniMax H3 NestedTensor checkpoint. It binds a run to
/// the active video window, workflow, prompt, exact parameters and local-media bytes.
/// ComfyUI upload names are intentionally absent because they are random per upload.
/// </summary>
public sealed record H3CheckpointBinding(
    string RunId,
    string SessionId,
    string ProfileId,
    string WorkflowSha256,
    string PromptSha256,
    string MediaSha256,
    int Width,
    int Height,
    int DurationSeconds,
    int Steps,
    long Seed,
    string Prompt = "",
    bool LoraEnabled = false,
    double LoraStrength = 0.8,
    VideoWorkflowTuning? Workflow = null,
    string? LoraFileName = null)
{
    public bool IsValid =>
        IsHex(RunId, 32)
        && IsLowerHex(WorkflowSha256, 64)
        && IsLowerHex(PromptSha256, 64)
        && IsLowerHex(MediaSha256, 64)
        && !string.IsNullOrWhiteSpace(SessionId)
        && !string.IsNullOrWhiteSpace(ProfileId)
        && Width > 0 && Height > 0 && DurationSeconds > 0 && Steps > 1 && Seed >= 0
        && double.IsFinite(LoraStrength) && LoraStrength is >= 0 and <= 1
        && (LoraFileName is null || H3LoraCatalog.IsSafeFileName(LoraFileName));

    public static H3CheckpointBinding Create(
        string runId,
        string sessionId,
        string profileId,
        string workflowSha256,
        string prompt,
        VideoGenerationSettings settings,
        string mediaSha256)
        => new(
            runId,
            sessionId,
            profileId,
            workflowSha256,
            Sha256(prompt),
            mediaSha256,
            settings.Width,
            settings.Height,
            settings.DurationSeconds,
            settings.Steps,
            settings.Seed,
            prompt,
            settings.LoraEnabled,
            settings.LoraStrength,
            settings.Workflow,
            settings.LoraFileName);

    public static string NewRunId() => Guid.NewGuid().ToString("N");

    public static string Sha256(string value)
        => Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(value ?? string.Empty))).ToLowerInvariant();

    public static string ComputeMediaSha256(VideoMediaInputs media)
    {
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        AppendText(hash, media.Mode.ToString());
        AppendText(hash, media.RefImageSize ?? string.Empty);
        foreach (var path in EnumerateMediaPaths(media))
        {
            var fullPath = Path.GetFullPath(path);
            AppendText(hash, fullPath);
            using var stream = File.OpenRead(fullPath);
            var buffer = new byte[1024 * 1024];
            int read;
            while ((read = stream.Read(buffer, 0, buffer.Length)) > 0)
                hash.AppendData(buffer, 0, read);
        }
        return Convert.ToHexString(hash.GetHashAndReset()).ToLowerInvariant();
    }

    private static IEnumerable<string> EnumerateMediaPaths(VideoMediaInputs media)
    {
        IEnumerable<string?> paths = media.Mode switch
        {
            VideoConditioningMode.FirstFrame => [media.FirstFramePath],
            VideoConditioningMode.LastFrame => [media.LastFramePath],
            VideoConditioningMode.FirstLastFrame => [media.FirstFramePath, media.LastFramePath],
            VideoConditioningMode.SingleReferenceImage or VideoConditioningMode.ReferenceVideo or VideoConditioningMode.ReferenceAudio
                => media.ResolvedReferenceImages().Cast<string?>()
                    .Concat(media.ResolvedReferenceVideos())
                    .Concat(media.ResolvedReferenceAudios()),
            _ => [],
        };
        foreach (var path in paths)
        {
            if (string.IsNullOrWhiteSpace(path) || !File.Exists(path))
                throw new FileNotFoundException("检查点关联的参考媒体不存在。", path);
            yield return path;
        }
    }

    private static void AppendText(IncrementalHash hash, string text)
    {
        var bytes = Encoding.UTF8.GetBytes(text);
        hash.AppendData(BitConverter.GetBytes(bytes.Length));
        hash.AppendData(bytes);
    }

    private static bool IsHex(string? value, int length)
        => value is { Length: var actual } && actual == length && value.All(Uri.IsHexDigit);

    private static bool IsLowerHex(string? value, int length)
        => IsHex(value, length) && string.Equals(value, value!.ToLowerInvariant(), StringComparison.Ordinal);
}

/// <summary>Replaces the existing H3 KSampler in-place with the dedicated AV checkpoint node.</summary>
public static class H3CheckpointWorkflowBuilder
{
    public const string NodeClass = "LocalAiH3CheckpointSampler";

    public static void Apply(
        System.Text.Json.Nodes.JsonObject graph,
        H3CheckpointBinding binding,
        int segmentSize,
        int startAtStep)
    {
        if (!binding.IsValid) throw new ArgumentException("H3 检查点身份无效。", nameof(binding));
        if (segmentSize <= 0 || startAtStep < 0 || startAtStep >= binding.Steps)
            throw new ArgumentOutOfRangeException(startAtStep < 0 || startAtStep >= binding.Steps ? nameof(startAtStep) : nameof(segmentSize));
        if (!graph.TryGetPropertyValue("7", out var node) || node is not System.Text.Json.Nodes.JsonObject sampler
            || sampler["inputs"] is not System.Text.Json.Nodes.JsonObject originalInputs)
            throw new InvalidOperationException("H3 工作流缺少采样节点 7。");

        var inputs = originalInputs.DeepClone()!.AsObject();
        inputs["run_id"] = binding.RunId;
        inputs["workflow_sha256"] = binding.WorkflowSha256;
        inputs["segment_size"] = segmentSize;
        inputs["start_at_step"] = startAtStep;
        sampler["class_type"] = NodeClass;
        sampler["inputs"] = inputs;
    }

    public static string FileName(string runId, int completedSteps)
    {
        if (!IsValidRunId(runId)) throw new ArgumentException("run_id 必须是 32 位十六进制。", nameof(runId));
        if (completedSteps <= 0) throw new ArgumentOutOfRangeException(nameof(completedSteps));
        return $"{runId}_step{completedSteps}.h3latent";
    }

    public static string PathFor(string outputDirectory, string runId, int completedSteps)
        => Path.Combine(outputDirectory, "local-ai", "checkpoints", FileName(runId, completedSteps));

    public static int? FindNewestCompletedStep(string outputDirectory, string runId, int maximumSteps)
    {
        if (!IsValidRunId(runId) || maximumSteps <= 1) return null;
        var directory = Path.Combine(outputDirectory, "local-ai", "checkpoints");
        if (!Directory.Exists(directory)) return null;
        var prefix = runId + "_step";
        var best = 0;
        foreach (var path in Directory.EnumerateFiles(directory, prefix + "*.h3latent"))
        {
            var name = Path.GetFileName(path);
            if (!name.StartsWith(prefix, StringComparison.OrdinalIgnoreCase)
                || !name.EndsWith(".h3latent", StringComparison.OrdinalIgnoreCase)) continue;
            var number = name[prefix.Length..^".h3latent".Length];
            if (int.TryParse(number, out var step) && step > best && step < maximumSteps)
                best = step;
        }
        return best > 0 ? best : null;
    }

    /// <summary>
    /// Reconciles already-persisted metadata with the sampler's atomically published boundary
    /// files.  This is intentionally usable while the client is offline: ComfyUI can finish one
    /// or more segments after AppX exits, and the next client must not resume from stale metadata.
    /// </summary>
    public static VideoGenerationCheckpoint DiscoverLatestBoundary(
        VideoGenerationCheckpoint checkpoint,
        string outputDirectory,
        string statusWhenAdvanced)
    {
        ArgumentNullException.ThrowIfNull(checkpoint);
        if (!string.Equals(checkpoint.CheckpointFormat, VideoGenerationCheckpoint.H3NestedTensorFormat, StringComparison.Ordinal)
            || !IsValidRunId(checkpoint.RunId)
            || checkpoint.Steps <= 1)
            return checkpoint;
        var latest = FindNewestCompletedStep(outputDirectory, checkpoint.RunId!, checkpoint.Steps);
        if (latest is not { } step || step <= checkpoint.CompletedSteps)
            return checkpoint;
        var path = PathFor(outputDirectory, checkpoint.RunId!, step);
        if (!File.Exists(path))
            return checkpoint;
        return checkpoint with
        {
            CompletedSteps = step,
            LatentFileName = FileName(checkpoint.RunId!, step),
            LatentSubfolder = "local-ai/checkpoints",
            Status = statusWhenAdvanced,
            UpdatedAtUtc = DateTimeOffset.UtcNow,
        };
    }

    public static bool IsValidRunId(string? value)
        => value is { Length: 32 } && value.All(Uri.IsHexDigit);

    /// <summary>
    /// Fingerprints the fully resolved graph, not just its template.  Uploaded media names are
    /// deliberately normalized because ComfyUI changes them on every upload; their original
    /// path and bytes are covered independently by <see cref="H3CheckpointBinding.MediaSha256"/>.
    /// </summary>
    public static string ComputeEffectiveWorkflowSha256(
        System.Text.Json.Nodes.JsonObject graph,
        string profileId,
        VideoMediaInputs media)
    {
        var normalized = graph.DeepClone()!.AsObject();
        normalized.Remove("__resolved_seed");
        foreach (var pair in normalized)
        {
            if (pair.Value is not System.Text.Json.Nodes.JsonObject node
                || node["inputs"] is not System.Text.Json.Nodes.JsonObject inputs)
                continue;
            var classType = node["class_type"]?.GetValue<string>();
            if (classType is "LoadImage" or "LoadVideo" or "LoadAudio")
            {
                if (inputs.ContainsKey("image")) inputs["image"] = "<original-media>";
                if (inputs.ContainsKey("video")) inputs["video"] = "<original-media>";
                if (inputs.ContainsKey("audio")) inputs["audio"] = "<original-media>";
            }
        }
        var envelope = new System.Text.Json.Nodes.JsonObject
        {
            ["profile_id"] = profileId,
            ["media_mode"] = media.Mode.ToString(),
            ["ref_image_size"] = media.RefImageSize ?? string.Empty,
            ["graph"] = Canonicalize(normalized),
        };
        return H3CheckpointBinding.Sha256(envelope.ToJsonString());
    }

    private static System.Text.Json.Nodes.JsonNode? Canonicalize(System.Text.Json.Nodes.JsonNode? node)
        => node switch
        {
            System.Text.Json.Nodes.JsonObject obj => new System.Text.Json.Nodes.JsonObject(
                obj.OrderBy(pair => pair.Key, StringComparer.Ordinal)
                    .ToDictionary(pair => pair.Key, pair => Canonicalize(pair.Value))),
            System.Text.Json.Nodes.JsonArray array => new System.Text.Json.Nodes.JsonArray(
                array.Select(Canonicalize).ToArray()),
            _ => node?.DeepClone(),
        };
}

public sealed class VideoGenerationCheckpointStore
{
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = true,
        PropertyNamingPolicy = null,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
    };

    private readonly string _path;
    private readonly object _gate = new();

    public VideoGenerationCheckpointStore(string path)
        => _path = path;

    public static string DefaultPath(string localChatRoot)
        => Path.Combine(localChatRoot, "data", "video-generation-checkpoint.json");

    public VideoGenerationCheckpoint? Load()
    {
        lock (_gate)
        {
            if (!File.Exists(_path)) return null;
            try
            {
                var json = File.ReadAllText(_path);
                var checkpoint = JsonSerializer.Deserialize<VideoGenerationCheckpoint>(json, JsonOptions);
                // Schema 1 describes ordinary KSampler checkpoints.  H3-specific fields were
                // appended in schema 2, so rejecting schema 1 would strand existing users.
                if (checkpoint is null || checkpoint.SchemaVersion is < 1 or > VideoGenerationCheckpoint.CurrentSchemaVersion)
                    return null;
                return checkpoint;
            }
            catch (JsonException)
            {
                return null;
            }
            catch (IOException)
            {
                return null;
            }
        }
    }

    public void Save(VideoGenerationCheckpoint checkpoint)
    {
        lock (_gate)
        {
            var directory = Path.GetDirectoryName(_path);
            if (!string.IsNullOrWhiteSpace(directory))
                Directory.CreateDirectory(directory);
            var temp = _path + ".tmp";
            File.WriteAllText(temp, JsonSerializer.Serialize(checkpoint, JsonOptions));
            // Temp and destination live beside each other, so replacement does not expose a
            // half-written identity when AppX is terminated between sampler segments.
            File.Move(temp, _path, overwrite: true);
        }
    }

    public void Clear()
    {
        lock (_gate)
        {
            if (File.Exists(_path)) File.Delete(_path);
            var temp = _path + ".tmp";
            if (File.Exists(temp)) File.Delete(temp);
        }
    }

    public static string ComputeWorkflowSha256(string workflowPath)
    {
        using var stream = File.OpenRead(workflowPath);
        var hash = SHA256.HashData(stream);
        return Convert.ToHexString(hash);
    }

    public static string BuildLatentPrefix(string profileId, long seed)
        => $"local-ai/checkpoints/{Sanitize(profileId)}_{seed}";

    private static string Sanitize(string value)
    {
        var chars = value.Select(ch => char.IsLetterOrDigit(ch) || ch is '-' or '_' ? ch : '_').ToArray();
        return new string(chars);
    }
}

/// <summary>
/// Builds optional step-segmented graphs using KSamplerAdvanced + SaveLatent/LoadLatent.
/// Mid-node KSampler still cannot resume; segments are the smallest safe recovery unit.
/// Segments are chained in one graph so the model is loaded once per submission.
///
/// MiniMax H3 is excluded: its AV latent is a NestedTensor, and stock SaveLatent calls
/// <c>samples["samples"].contiguous()</c>, which raises AttributeError.
/// </summary>
public static class VideoSegmentedWorkflowBuilder
{
    public const int DefaultSegmentSize = 5;

    /// <summary>
    /// Whether this API graph can use stock SaveLatent/LoadLatent step checkpoints.
    /// Returns false for MiniMax H3 NestedTensor AV latents.
    /// </summary>
    public static bool SupportsStepLatentCheckpoints(System.Text.Json.Nodes.JsonObject graph)
    {
        foreach (var pair in graph)
        {
            if (pair.Value is not System.Text.Json.Nodes.JsonObject node) continue;
            var classType = node["class_type"]?.GetValue<string>();
            if (classType is "MiniMaxH3ReferenceToVideo" or "MiniMaxH3ImageToVideo"
                or "EmptyMiniMaxH3LatentAV")
                return false;
        }
        return true;
    }

    public static int SegmentSizeFor(int totalSteps, int preferred = DefaultSegmentSize)
    {
        if (totalSteps <= 0) throw new ArgumentOutOfRangeException(nameof(totalSteps));
        if (preferred <= 0) preferred = DefaultSegmentSize;
        return Math.Min(preferred, totalSteps);
    }

    public static IReadOnlyList<(int Start, int End)> PlanSegments(int totalSteps, int segmentSize)
    {
        if (totalSteps <= 0) throw new ArgumentOutOfRangeException(nameof(totalSteps));
        segmentSize = SegmentSizeFor(totalSteps, segmentSize);
        var segments = new List<(int, int)>();
        for (var start = 0; start < totalSteps; start += segmentSize)
            segments.Add((start, Math.Min(totalSteps, start + segmentSize)));
        return segments;
    }

    /// <summary>
    /// Rebuilds sampler node 7 into a chain of KSamplerAdvanced segments with SaveLatent
    /// checkpoints. When <paramref name="resumeLatentFileName"/> is set, sampling continues
    /// from that latent at <paramref name="resumeFromStep"/>.
    /// </summary>
    public static System.Text.Json.Nodes.JsonObject ApplySegmentedSampler(
        System.Text.Json.Nodes.JsonObject graph,
        int totalSteps,
        int segmentSize,
        long seed,
        string latentPrefix,
        int resumeFromStep = 0,
        string? resumeLatentFileName = null)
    {
        if (!SupportsStepLatentCheckpoints(graph))
            throw new InvalidOperationException(
                "当前工作流使用 NestedTensor / MiniMax H3 AV latent，不能用标准 SaveLatent 分段检查点。请使用整图 KSampler。");

        if (totalSteps <= 0) throw new ArgumentOutOfRangeException(nameof(totalSteps));
        if (resumeFromStep < 0 || resumeFromStep >= totalSteps)
            throw new ArgumentOutOfRangeException(nameof(resumeFromStep));

        if (!graph.TryGetPropertyValue("7", out var samplerNode) || samplerNode is not System.Text.Json.Nodes.JsonObject sampler)
            throw new InvalidOperationException("工作流缺少采样节点 7。");
        if (sampler["inputs"] is not System.Text.Json.Nodes.JsonObject samplerInputs)
            throw new InvalidOperationException("采样节点 7 缺少 inputs。");

        var positive = samplerInputs["positive"]?.DeepClone()
            ?? throw new InvalidOperationException("采样节点缺少 positive。");
        var negative = samplerInputs["negative"]?.DeepClone()
            ?? throw new InvalidOperationException("采样节点缺少 negative。");
        var model = samplerInputs["model"]?.DeepClone()
            ?? throw new InvalidOperationException("采样节点缺少 model。");
        var originalLatent = samplerInputs["latent_image"]?.DeepClone()
            ?? throw new InvalidOperationException("采样节点缺少 latent_image。");
        var cfg = samplerInputs["cfg"]?.GetValue<double>() ?? 1;
        var samplerName = samplerInputs["sampler_name"]?.GetValue<string>() ?? "euler";
        var scheduler = samplerInputs["scheduler"]?.GetValue<string>() ?? "simple";

        var segments = PlanSegments(totalSteps, segmentSize)
            .Where(segment => segment.End > resumeFromStep)
            .Select(segment => (Start: Math.Max(segment.Start, resumeFromStep), segment.End))
            .ToArray();
        if (segments.Length == 0)
            throw new InvalidOperationException("没有剩余可执行的采样段。");

        System.Text.Json.Nodes.JsonNode latentSource = originalLatent;
        if (resumeFromStep > 0)
        {
            if (string.IsNullOrWhiteSpace(resumeLatentFileName))
                throw new ArgumentException("从检查点恢复时必须提供 latent 文件名。", nameof(resumeLatentFileName));
            graph["20"] = new System.Text.Json.Nodes.JsonObject
            {
                ["class_type"] = "LoadLatent",
                ["inputs"] = new System.Text.Json.Nodes.JsonObject
                {
                    ["latent"] = resumeLatentFileName,
                },
            };
            latentSource = System.Text.Json.Nodes.JsonNode.Parse("""["20", 0]""")!;
        }

        string? lastSamplerId = null;
        for (var index = 0; index < segments.Length; index++)
        {
            var (startStep, endStep) = segments[index];
            var isFinal = index == segments.Length - 1;
            var samplerId = index == 0 ? "7" : $"7s{index}";
            var isFirstOverall = startStep == 0 && resumeFromStep == 0 && index == 0;

            graph[samplerId] = new System.Text.Json.Nodes.JsonObject
            {
                ["class_type"] = "KSamplerAdvanced",
                ["inputs"] = new System.Text.Json.Nodes.JsonObject
                {
                    ["model"] = model.DeepClone(),
                    ["add_noise"] = isFirstOverall ? "enable" : "disable",
                    ["noise_seed"] = seed,
                    ["steps"] = totalSteps,
                    ["cfg"] = cfg,
                    ["sampler_name"] = samplerName,
                    ["scheduler"] = scheduler,
                    ["positive"] = positive.DeepClone(),
                    ["negative"] = negative.DeepClone(),
                    ["latent_image"] = latentSource.DeepClone(),
                    ["start_at_step"] = startStep,
                    ["end_at_step"] = endStep,
                    ["return_with_leftover_noise"] = isFinal ? "disable" : "enable",
                },
            };

            if (!isFinal)
            {
                var saveId = $"21s{index}";
                graph[saveId] = new System.Text.Json.Nodes.JsonObject
                {
                    ["class_type"] = "SaveLatent",
                    ["inputs"] = new System.Text.Json.Nodes.JsonObject
                    {
                        ["samples"] = System.Text.Json.Nodes.JsonNode.Parse($"""["{samplerId}", 0]""")!,
                        ["filename_prefix"] = $"{latentPrefix}_step{endStep}",
                    },
                };
                latentSource = System.Text.Json.Nodes.JsonNode.Parse($"""["{samplerId}", 0]""")!;
            }

            lastSamplerId = samplerId;
        }

        // Point decode nodes at the final sampler output.
        if (lastSamplerId is not null && lastSamplerId != "7")
        {
            RewireSamplerReference(graph, "10", lastSamplerId);
            RewireSamplerReference(graph, "11", lastSamplerId);
        }

        return graph;
    }

    private static void RewireSamplerReference(System.Text.Json.Nodes.JsonObject graph, string nodeId, string samplerId)
    {
        if (!graph.TryGetPropertyValue(nodeId, out var node) || node is not System.Text.Json.Nodes.JsonObject obj)
            return;
        if (obj["inputs"] is not System.Text.Json.Nodes.JsonObject inputs) return;
        if (!inputs.TryGetPropertyValue("samples", out var samples) || samples is not System.Text.Json.Nodes.JsonArray link)
            return;
        if (link.Count > 0) link[0] = samplerId;
    }
}

/// <summary>Explains whether a failed profile can resume from a step checkpoint.</summary>
public static class VideoRetryPresentation
{
    public static bool UsesH3NestedTensor(VideoModelProfile? profile)
        => profile?.RequiredNodeClasses.Any(classType => classType is
            "MiniMaxH3ReferenceToVideo" or "MiniMaxH3ImageToVideo" or "EmptyMiniMaxH3LatentAV") == true;

    public static bool RestartsFromFirstStep(VideoModelProfile? profile)
        => UsesH3NestedTensor(profile);

    public static string Label(VideoModelProfile? profile)
        => RestartsFromFirstStep(profile) ? "重新生成" : "重试";

    public static string AutomationName(VideoModelProfile? profile)
        => RestartsFromFirstStep(profile) ? "从第 1 步重新生成视频" : "失败后重试视频生成";

    public static string ToolTip(VideoModelProfile? profile)
        => RestartsFromFirstStep(profile)
            ? "MiniMax H3 暂不支持从中间步骤续跑，将从第 1 步重新生成。"
            : "重试视频生成；可恢复的任务请使用“继续上次”。";
}
