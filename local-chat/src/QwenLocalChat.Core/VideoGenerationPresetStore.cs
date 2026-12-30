using System.Text;
using System.Text.Json;

namespace QwenLocalChat.Core;

public sealed record VideoGenerationPreset(string Id, string ProfileId, string Name, VideoGenerationOverrides Overrides)
{
    public VideoGenerationOverrides ApplyTo(VideoGenerationOverrides draft)
    {
        // Save as preset captures every control. A null file or workflow there clears the draft's choice.
        if (Overrides is { Width: not null, Height: not null, Steps: not null, DurationSeconds: not null,
            Seed: not null, RandomSeed: not null, LoraEnabled: not null, LoraStrength: not null,
            QualityMode: not null, AutomaticMedia: not null, AutomaticDuration: not null })
            return Overrides;

        var timing = Overrides.DurationSeconds is null ? draft : Overrides;
        var applied = Overrides with
        {
            Width = Overrides.Width ?? draft.Width,
            Height = Overrides.Height ?? draft.Height,
            Steps = Overrides.Steps ?? draft.Steps,
            DurationSeconds = timing.DurationSeconds,
            Seed = Overrides.Seed ?? draft.Seed,
            RandomSeed = Overrides.RandomSeed ?? draft.RandomSeed,
            LoraEnabled = Overrides.LoraEnabled ?? draft.LoraEnabled,
            LoraStrength = Overrides.LoraStrength ?? draft.LoraStrength,
            LoraFileName = Overrides.LoraFileName ?? draft.LoraFileName,
            Workflow = Overrides.Workflow ?? draft.Workflow,
            AutomaticMedia = Overrides.AutomaticMedia ?? draft.AutomaticMedia,
            AutomaticDuration = Overrides.AutomaticDuration ?? timing.AutomaticDuration,
            QualityMode = Overrides.QualityMode ?? (Overrides is { Width: null, Height: null, Steps: null } ? draft.QualityMode : null)
        };
        // Keep an omitted flag unless mixing in the other record's quality would reverse its meaning.
        var automatic = timing.UsesAutomaticDuration();
        if (applied.AutomaticDuration is null && applied.UsesAutomaticDuration() != automatic)
            return applied with { AutomaticDuration = automatic };
        return applied;
    }
}

public sealed class VideoGenerationPresetStore(string dataDirectory)
{
    private readonly string _path = Path.Combine(dataDirectory, "video-generation-presets.json");
    private static readonly JsonSerializerOptions Json = new() { WriteIndented = true, PropertyNameCaseInsensitive = true };
    private byte[]? _snapshot;
    private bool _incomplete;

    public IReadOnlyList<VideoGenerationPreset> Load() => Load(out _);

    // A null set means that the profile links could not be determined, not an empty library.
    public IReadOnlyList<VideoGenerationPreset> Load(out IReadOnlySet<string>? referencedProfiles)
    {
        try
        {
            _snapshot = PresetFile.ReadBytes(_path);
            var items = PresetFile.ReadList<VideoGenerationPreset>(_snapshot, Json);
            // Removing a profile would orphan its presets, including ones the picker cannot apply.
            referencedProfiles = items.Where(item => !string.IsNullOrWhiteSpace(item?.ProfileId))
                .Select(item => item.ProfileId).ToHashSet(StringComparer.Ordinal);
            var usable = UsablePresets(items);
            _incomplete = usable.Length != items.Length;
            return usable;
        }
        catch (Exception error) when (error is JsonException or IOException or UnauthorizedAccessException or ArgumentException)
        {
            _incomplete = true;
            referencedProfiles = null;
            return [];
        }
    }

    // The picker and deletion both identify a preset by (profile, id). Keep independent
    // entries available for selection even if another entry makes the library read-only.
    private static VideoGenerationPreset[] UsablePresets(IReadOnlyList<VideoGenerationPreset> items)
        => items.Where(item => item is not null)
            .GroupBy(item => (item.ProfileId, item.Id))
            .Where(group => group.Count() == 1).Select(group => group.First())
            .Where(item => item.Overrides is not null && !string.IsNullOrWhiteSpace(item.Id)
                && !string.IsNullOrWhiteSpace(item.ProfileId) && !string.IsNullOrWhiteSpace(item.Name)).ToArray();

    public void Save(IReadOnlyList<VideoGenerationPreset> presets)
    {
        if (_incomplete)
            throw new IOException("预设文件未能完整读取，请检查文件后重新打开客户端。 / Check the preset file and reopen the app.");
        if (UsablePresets(presets).Length != presets.Count)
            throw new IOException("参数预设内容不完整或标识重复。 / Incomplete or duplicate preset.");

        var json = JsonSerializer.Serialize(presets, Json);
        using var lease = PresetFile.LockForUpdate(_path);
        var current = PresetFile.ReadBytes(_path);
        if ((current is null) != (_snapshot is null) || !current.AsSpan().SequenceEqual(_snapshot))
            throw new IOException("预设文件已变化，请重新打开客户端后再试。 / Presets changed. Reopen the app and retry.");
        AtomicTextFile.Write(_path, json);
        _snapshot = Encoding.UTF8.GetBytes(json);
    }
}
