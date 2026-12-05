using System.Text.Json;

namespace QwenLocalChat.Core;

public sealed record ChatInstructionPreset(string Id, string Name, string Instruction);

/// <summary>Small user-owned library of reusable conversation instructions.</summary>
public sealed class ChatInstructionPresetStore(string dataDirectory)
{
    private readonly string _path = Path.Combine(dataDirectory, "chat-instruction-presets.json");
    private static readonly JsonSerializerOptions Json = new() { WriteIndented = true };

    public IReadOnlyList<ChatInstructionPreset> Load(out string? warning)
    {
        warning = null;
        try
        {
            if (!File.Exists(_path)) return [];
            var items = JsonSerializer.Deserialize<List<ChatInstructionPreset>>(File.ReadAllText(_path), Json) ?? [];
            Validate(items);
            return items.OrderBy(item => item.Name, StringComparer.OrdinalIgnoreCase).ToArray();
        }
        catch (Exception error) when (error is JsonException or IOException or UnauthorizedAccessException or ArgumentException)
        {
            warning = $"指令预设读取失败，未载入预设。{error.Message}";
            return [];
        }
    }

    public ChatInstructionPreset Save(string name, string instruction)
    {
        var items = Load(out var warning).ToList();
        if (warning is not null) throw new IOException(warning);
        var preset = new ChatInstructionPreset("instruction-" + Guid.NewGuid().ToString("N"), name.Trim(), instruction.Trim());
        items.Add(preset);
        Validate(items);
        Write(items);
        return preset;
    }

    public void Remove(string id)
    {
        var items = Load(out var warning).ToList();
        if (warning is not null) throw new IOException(warning);
        if (items.RemoveAll(item => item.Id == id) == 0) throw new ArgumentException("找不到这个指令预设。");
        Write(items);
    }

    private static void Validate(IReadOnlyList<ChatInstructionPreset> items)
    {
        var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var item in items)
        {
            if (string.IsNullOrWhiteSpace(item.Id) || !item.Id.StartsWith("instruction-", StringComparison.Ordinal)
                || string.IsNullOrWhiteSpace(item.Name) || string.IsNullOrWhiteSpace(item.Instruction))
                throw new ArgumentException("指令预设内容不完整。");
            if (!names.Add(item.Name.Trim())) throw new ArgumentException($"已有名为「{item.Name}」的指令预设。");
        }
    }

    private void Write(IReadOnlyList<ChatInstructionPreset> items)
    {
        Directory.CreateDirectory(dataDirectory);
        var temp = _path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            File.WriteAllText(temp, JsonSerializer.Serialize(items, Json));
            File.Move(temp, _path, overwrite: true);
        }
        finally { if (File.Exists(temp)) File.Delete(temp); }
    }
}
