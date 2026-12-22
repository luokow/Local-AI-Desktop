using System.Text.Json;

namespace QwenLocalChat.Core;

public sealed class H3LoraNames(string dataDirectory)
{
    private readonly string _path = Path.Combine(dataDirectory, "video-lora-names.json");

    private Dictionary<string, string> Read()
    {
        var values = File.Exists(_path)
            ? JsonSerializer.Deserialize<Dictionary<string, string>>(File.ReadAllText(_path))
            : null;
        return new(values ?? [], StringComparer.OrdinalIgnoreCase);
    }

    public IReadOnlyDictionary<string, string> ForRoot(string root)
    {
        var prefix = Path.TrimEndingDirectorySeparator(Path.GetFullPath(root)) + Path.DirectorySeparatorChar;
        return Read().Where(pair => pair.Key.StartsWith(prefix, StringComparison.OrdinalIgnoreCase)
                && !string.IsNullOrWhiteSpace(pair.Value))
            .ToDictionary(pair => pair.Key[prefix.Length..], pair => pair.Value, StringComparer.OrdinalIgnoreCase);
    }

    public void Set(string root, H3LoraItem item, string displayName)
    {
        var values = Read();
        foreach (var file in item.Files)
            values.Remove(Path.GetFullPath(file, root));
        var name = displayName.Trim();
        if (name.Length > 0 && name != item.AutoName)
            values[Path.GetFullPath(item.FileName, root)] = name;

        Directory.CreateDirectory(dataDirectory);
        var temporary = _path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            File.WriteAllText(temporary, JsonSerializer.Serialize(values));
            File.Move(temporary, _path, overwrite: true);
        }
        finally { if (File.Exists(temporary)) File.Delete(temporary); }
    }
}
