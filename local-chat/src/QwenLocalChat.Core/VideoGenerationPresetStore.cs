using System.Text.Json;

namespace QwenLocalChat.Core;

public sealed record VideoGenerationPreset(string Id, string ProfileId, string Name, VideoGenerationOverrides Overrides);

public sealed class VideoGenerationPresetStore(string dataDirectory)
{
    private readonly string _path = Path.Combine(dataDirectory, "video-generation-presets.json");
    private static readonly JsonSerializerOptions Json = new() { WriteIndented = true, PropertyNameCaseInsensitive = true };

    public IReadOnlyList<VideoGenerationPreset> Load()
    {
        try
        {
            if (!File.Exists(_path)) return [];
            return (JsonSerializer.Deserialize<List<VideoGenerationPreset>>(File.ReadAllText(_path), Json) ?? [])
                .Where(item => !string.IsNullOrWhiteSpace(item.Id) && !string.IsNullOrWhiteSpace(item.ProfileId)
                    && !string.IsNullOrWhiteSpace(item.Name)).ToArray();
        }
        catch (JsonException) { return []; }
        catch (IOException) { return []; }
    }

    public void Save(IReadOnlyList<VideoGenerationPreset> presets)
    {
        Directory.CreateDirectory(dataDirectory);
        var temporary = _path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            File.WriteAllText(temporary, JsonSerializer.Serialize(presets, Json));
            File.Move(temporary, _path, overwrite: true);
        }
        finally { if (File.Exists(temporary)) File.Delete(temporary); }
    }
}
