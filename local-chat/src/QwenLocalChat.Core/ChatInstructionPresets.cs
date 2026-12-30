using System.Text;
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
            var items = PresetFile.ReadList<ChatInstructionPreset>(PresetFile.ReadBytes(_path), Json);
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
        using var lease = PresetFile.LockForUpdate(_path);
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
        using var lease = PresetFile.LockForUpdate(_path);
        var items = Load(out var warning).ToList();
        if (warning is not null) throw new IOException(warning);
        if (items.RemoveAll(item => item.Id == id) == 0) throw new ArgumentException("找不到这个指令预设。");
        Write(items);
    }

    private static void Validate(IReadOnlyList<ChatInstructionPreset> items)
    {
        var ids = new HashSet<string>(StringComparer.Ordinal);
        var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var item in items)
        {
            if (item is null || string.IsNullOrWhiteSpace(item.Id) || !item.Id.StartsWith("instruction-", StringComparison.Ordinal)
                || string.IsNullOrWhiteSpace(item.Name) || string.IsNullOrWhiteSpace(item.Instruction))
                throw new ArgumentException("指令预设内容不完整。");
            if (!ids.Add(item.Id)) throw new ArgumentException("有多个指令预设使用同一标识。");
            if (!names.Add(item.Name.Trim())) throw new ArgumentException($"已有名为「{item.Name}」的指令预设。");
        }
    }

    private void Write(IReadOnlyList<ChatInstructionPreset> items)
        => AtomicTextFile.Write(_path, JsonSerializer.Serialize(items, Json));
}

internal static class PresetFile
{
    // Match the BOMs accepted by File.ReadAllText, without substituting damaged bytes.
    // The UTF-32 LE marker begins with the complete UTF-16 LE marker.
    private static readonly Encoding Utf8 = new UTF8Encoding(true, true);
    private static readonly Encoding[] Encodings =
    [
        Utf8, new UTF32Encoding(false, true, true), new UTF32Encoding(true, true, true),
        new UnicodeEncoding(false, true, true), new UnicodeEncoding(true, true, true)
    ];

    public static byte[]? ReadBytes(string path)
    {
        try { return File.ReadAllBytes(path); }
        catch (FileNotFoundException) { return null; }
        catch (DirectoryNotFoundException) { return null; }
    }

    public static T[] ReadList<T>(byte[]? data, JsonSerializerOptions options)
    {
        if (data is null) return [];
        return JsonSerializer.Deserialize<T[]>(Decode(data), options) ?? throw new JsonException("预设文件应为列表。");
    }

    public static string Decode(byte[] data)
    {
        var marked = Encodings.FirstOrDefault(encoding => data.AsSpan().StartsWith(encoding.Preamble));
        return (marked ?? Utf8).GetString(data.AsSpan(marked is null ? 0 : marked.Preamble.Length));
    }

    // Serialize the read/check/replace sequence across clients, even on first save.
    public static FileStream LockForUpdate(string path)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        return new FileStream(path + ".lock", FileMode.CreateNew, FileAccess.Write, FileShare.None, 1, FileOptions.DeleteOnClose);
    }
}
