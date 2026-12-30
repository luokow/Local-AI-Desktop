using System.Text.Json;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

// A readable document with ambiguous ownership must stay in place for a retry.
// This is deliberately an I/O refusal, not the broken-JSON backup path.
public sealed class HistoryIdentityException(string subject)
    : IOException($"{subject}编号或归属异常，原记录已保留。")
{
}

internal static class HistoryIdentity
{
    // Check definitions within one picker, not references to them. Keep the original
    // spelling for links, but reject aliases that older readers would trim to one ID.
    internal static void RequireUnique(IEnumerable<string?> ids, string subject)
    {
        var seen = new HashSet<string>(StringComparer.Ordinal);
        foreach (var id in ids)
            if (string.IsNullOrWhiteSpace(id) || !seen.Add(id.Trim()))
                throw new HistoryIdentityException(subject);
    }

    // Older files may omit the active pointer. An explicit pointer must resolve
    // after the definition list has been checked, even if its owner is not first.
    internal static string ActiveId(IEnumerable<string> ids, string? savedId, string subject)
    {
        if (string.IsNullOrWhiteSpace(savedId)) return ids.First();
        return ids.FirstOrDefault(id => id.Trim() == savedId.Trim())
            ?? throw new HistoryIdentityException(subject);
    }

    internal static void CheckVersions(IReadOnlyList<VideoClipVersion>? versions, string? selectedId, string? lastPath)
    {
        if (versions is not { Count: > 0 }) return; // pre-version files only have lastOutputPath
        RequireUnique(versions.Select(v => v?.Id), "视频版本");
        if (versions.Any(v => string.IsNullOrWhiteSpace(v.OutputPath)))
            throw new HistoryIdentityException("视频版本");
        if (string.IsNullOrWhiteSpace(selectedId)) return;

        // Only a persisted pair must agree. A live preview may be staging a switch.
        // An old path not in the list is not evidence for a different listed take.
        var selected = versions.FirstOrDefault(v => v.Id.Trim() == selectedId.Trim());
        bool MatchesPath(VideoClipVersion v) => string.Equals(v.OutputPath, lastPath, StringComparison.OrdinalIgnoreCase);
        if (selected is null || (!MatchesPath(selected) && versions.Any(MatchesPath)))
            throw new HistoryIdentityException("已选视频版本");
    }
}

// A number, object or array in an ID field is still legal JSON. Do not let
// string conversion move the user's whole file to a corrupt backup.
internal sealed class HistoryIdConverter : JsonConverter<string>
{
    public override string? Read(ref Utf8JsonReader reader, Type typeToConvert, JsonSerializerOptions options)
        => reader.TokenType == JsonTokenType.String ? reader.GetString() : throw new HistoryIdentityException("历史记录");

    public override void Write(Utf8JsonWriter writer, string value, JsonSerializerOptions options)
        => writer.WriteStringValue(value);
}
