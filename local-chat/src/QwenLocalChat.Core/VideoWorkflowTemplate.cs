using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

/// <summary>Only portable, validated choices enter a request. Shared paths, seeds and executable graphs never do.</summary>
public sealed record VideoWorkflowTuning(
    string Name, string ProfileId, VideoWorkflowParameters Parameters, string WorkflowSha256,
    VideoWorkflowSharpen? Sharpen = null)
{
    [JsonIgnore]
    public bool CanCheckpoint => CanResume(Parameters);

    public static bool CanResume(VideoWorkflowParameters p) =>
        p.SamplerName is (null or "euler") && p.Scheduler is (null or "simple") && p.Denoise is (null or 1);

    public bool IsValid() => Name is { Length: > 0 and <= 96 } && !Name.Any(char.IsControl)
        && !string.IsNullOrWhiteSpace(ProfileId)
        && WorkflowSha256 is { Length: 64 } && WorkflowSha256.All(char.IsAsciiHexDigit)
        && Parameters is { Cfg: >= 0 and <= 100, ShiftAudio: >= 0.01 and <= 100, ShiftVideo: >= 0.01 and <= 100,
            Denoise: >= 0 and <= 1, SamplerName: not null, Scheduler: not null, NegativePrompt: null or { Length: <= 4096 } }
        && Regex.IsMatch(Parameters.SamplerName, @"^[a-zA-Z0-9_.+-]{1,64}$")
        && Regex.IsMatch(Parameters.Scheduler, @"^[a-zA-Z0-9_.+-]{1,64}$")
        && Sharpen is null or { Radius: >= 1 and <= 31, Sigma: >= 0.1 and <= 10, Alpha: >= 0 and <= 5 };

    public void Verify(VideoModelProfile profile, string path)
    {
        if (!IsValid() || !profile.SupportsH3Lora || ProfileId != profile.Id ||
            !string.Equals(WorkflowSha256, VideoGenerationCheckpointStore.ComputeWorkflowSha256(path), StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("工作流或模型档案已改变，请重新检查模板。");
    }

    internal void ConnectOutput(JsonObject graph)
    {
        if (Sharpen is null) return;
        // Do not replay arbitrary nodes, imports or output paths from a downloaded graph.
        if (graph["12"]?["inputs"] is not JsonObject create || create["images"] is not JsonArray link)
            throw new InvalidOperationException("当前工作流缺少视频合成节点。");
        graph["local_ai_sharpen"] = new JsonObject
        {
            ["class_type"] = "ImageSharpen",
            ["inputs"] = new JsonObject { ["image"] = link.DeepClone(), ["sharpen_radius"] = Sharpen.Radius,
                ["sigma"] = Sharpen.Sigma, ["alpha"] = Sharpen.Alpha }
        };
        create["images"] = new JsonArray("local_ai_sharpen", 0);
    }
}

public sealed record VideoWorkflowSharpen(int Radius, double Sigma, double Alpha);

public sealed record VideoWorkflowTemplate(string Id, VideoWorkflowTuning Tuning,
    int Width, int Height, int Steps, bool LoraEnabled, double LoraStrength, string? LoraFileName = null)
{
    public bool IsValid() => Guid.TryParseExact(Id, "N", out _) && Tuning?.IsValid() == true
        && Width is >= 64 and <= 4096 && Height is >= 64 and <= 4096 && Steps is >= 1 and <= 1000
        && LoraStrength is >= 0 and <= 1
        && (LoraFileName is null || H3LoraCatalog.IsSafeFileName(LoraFileName));

    public VideoGenerationOverrides Apply(VideoGenerationOverrides current) => current with
    {
        Width = Width, Height = Height, Steps = Steps, LoraEnabled = LoraEnabled, LoraStrength = LoraStrength, LoraFileName = LoraFileName,
        Workflow = Tuning, QualityMode = VideoQuality.Manual
    };
}

/// <summary>Kept separate from parameter presets and prompt texts. Draft and queue store independent copies.</summary>
public sealed class VideoWorkflowLibrary(string dataDirectory)
{
    private readonly string _path = Path.Combine(dataDirectory, "video-workflows.json");
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web) { WriteIndented = true };

    public IReadOnlyList<VideoWorkflowTemplate> Load()
    {
        if (!File.Exists(_path)) return [];
        var list = JsonSerializer.Deserialize<List<VideoWorkflowTemplate>>(File.ReadAllText(_path), Json);
        if (list is null || list.Any(x => x?.IsValid() != true) || list.Select(x => x.Id).Distinct().Count() != list.Count)
            throw new InvalidDataException("模板库无法读取，原文件已保留。");
        return list;
    }

    public IReadOnlyList<VideoWorkflowTemplate> Put(VideoWorkflowTemplate value)
    {
        if (!value.IsValid()) throw new ArgumentException("请检查模板名和工作流设置。");
        var list = Load().ToList();
        int i = list.FindIndex(x => x.Id == value.Id);
        if (i < 0) list.Add(value);
        else list[i] = value;
        return Save(list);
    }

    public IReadOnlyList<VideoWorkflowTemplate> Delete(string id) => Save(Load().Where(x => x.Id != id).ToList());

    private IReadOnlyList<VideoWorkflowTemplate> Save(List<VideoWorkflowTemplate> list)
    {
        Directory.CreateDirectory(dataDirectory);
        var temporary = _path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            File.WriteAllText(temporary, JsonSerializer.Serialize(list, Json));
            File.Move(temporary, _path, true);
        }
        finally { if (File.Exists(temporary)) File.Delete(temporary); }
        return list;
    }
}
