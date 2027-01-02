using System.Text.Json;

namespace QwenLocalChat.Core;

public sealed record PromptRevision(string Id, string Name, int Version, string Template);

/// <summary>Explicitly saved templates only. Never upgrade or rewrite the source shortcut.</summary>
public sealed class PromptRevisionStore(string directory, StarterWorkspace workspace)
{
    private readonly string _path = Path.Combine(directory, workspace.ToString().ToLowerInvariant() + "-prompt-revisions.json");
    private static readonly JsonSerializerOptions Json = new() { WriteIndented = true };

    public IReadOnlyList<PromptRevision> Load()
    {
        try
        {
            var entries = PresetFile.ReadList<PromptRevision>(PresetFile.ReadBytes(_path), Json);
            var ids = new HashSet<string>(StringComparer.Ordinal);
            var versions = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
            foreach (var item in entries.Reverse())
            {
                if (item == null || !Guid.TryParseExact(item.Id, "N", out _) || !ids.Add(item.Id)
                    || !ValidName(item.Name) || string.IsNullOrWhiteSpace(item.Template)
                    || item.Version != versions.GetValueOrDefault(item.Name) + 1)
                    throw new JsonException();
                _ = new PromptTemplate(item.Template);
                versions[item.Name] = item.Version;
            }
            return entries;
        }
        catch (Exception ex) when (ex is JsonException or ArgumentException)
        {
            throw new IOException("Invalid prompt revision library.", ex);
        }
    }

    public PromptRevision Save(string name, string template)
    {
        name = name.Trim();
        if (!ValidName(name) || string.IsNullOrWhiteSpace(template)) throw new ArgumentException("Invalid prompt.");
        _ = new PromptTemplate(template);
        using var lease = PresetFile.LockForUpdate(_path);
        var entries = Load().ToList();
        var previous = entries.FirstOrDefault(e => string.Equals(e.Name, name, StringComparison.OrdinalIgnoreCase));
        if (previous?.Template == template) return previous;
        var saved = new PromptRevision(Guid.NewGuid().ToString("N"), name, (previous?.Version ?? 0) + 1, template);
        entries.Insert(0, saved);
        AtomicTextFile.Write(_path, JsonSerializer.Serialize(entries, Json));
        return saved;
    }

    private static bool ValidName(string? name) =>
        !string.IsNullOrWhiteSpace(name) && name.Trim() == name && !name.Any(char.IsControl);
}
