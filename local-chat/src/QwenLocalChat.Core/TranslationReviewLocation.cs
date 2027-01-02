using System.Text.Json;

namespace QwenLocalChat.Core;

/// <summary>Readable locations for API reconciliation. Only the original token and item ID authorize a change.</summary>
public static class TranslationReviewLocation
{
    public static string ForEntry(JsonElement row, bool english)
    {
        var location = row.GetProperty("location");
        if (!row.TryGetProperty("location_values", out var values))
            return Describe(location, english);
        if (location.ValueKind != JsonValueKind.Array || values.ValueKind != JsonValueKind.Array
            || location.GetArrayLength() != values.GetArrayLength()) throw new JsonException();
        var count = values.GetArrayLength();
        int? target = row.TryGetProperty("manual_target", out var index) ? index.GetInt32() : null;
        if (target is < 0 || target >= count) throw new JsonException();
        var lines = new List<string> { Describe(location, english) };
        if (target is int next)
            lines.Add(english ? $"Only fill location {next + 1}. Other translations stay as they are."
                              : $"本次只补第 {next + 1} 处，其他位置不变。");
        for (int i = 0; i < count; i++)
        {
            var place = location[i];
            var file = place.TryGetProperty("file", out var name) ? name.GetString() : "";
            var text = values[i].GetString();
            var display = string.IsNullOrEmpty(text) ? (english ? "Not translated" : "尚未翻译") : text;
            lines.Add($"{i + 1}. {file}  {Describe(place, english)}\n{display}");
        }
        return string.Join("\n", lines);
    }

    public static string Describe(JsonElement value, bool english)
    {
        if (value.ValueKind == JsonValueKind.Array)
        {
            var count = value.GetArrayLength();
            if (count == 1) return Describe(value[0], english);
            if (count == 0) return "";
            return english ? $"{count} matching locations" : $"同文共 {count} 处";
        }
        if (value.ValueKind != JsonValueKind.Object) return "";
        string Text(string key) => value.TryGetProperty(key, out var v) && v.ValueKind == JsonValueKind.String
            ? v.GetString()?.Trim() ?? "" : "";
        int? Number(string key) => value.TryGetProperty(key, out var v) && v.ValueKind == JsonValueKind.Number
            && v.TryGetInt32(out var n) && n is >= 0 and < int.MaxValue ? n : null;
        string[] Lines(string key) => value.TryGetProperty(key, out var v) && v.ValueKind == JsonValueKind.Array
            ? v.EnumerateArray().Where(x => x.ValueKind == JsonValueKind.String).Select(x => x.GetString()!.Trim())
                .Where(x => x.Length > 0).ToArray() : [];
        var parts = new List<string>();
        var owner = Text("owner").Split(':');
        if (owner is ["event", var id, "page", var offset] && int.TryParse(id, out var ev)
            && int.TryParse(offset, out var page) && page is >= 0 and < int.MaxValue)
            parts.Add(english ? $"Event {ev} · Page {page + 1}" : $"事件 {ev} · 第 {page + 1} 页");
        else if (owner is ["common", var common] && int.TryParse(common, out var ce))
            parts.Add(english ? $"Common event {ce}" : $"公共事件 {ce}");
        if (Number("eventId") is { } eventId)
            parts.Add(english ? $"Event {eventId}" : $"事件 {eventId}");
        if (Number("line") is { } line) parts.Add(english ? $"Line {line}" : $"第 {line} 行");
        if (Number("index") is { } index) parts.Add(english ? $"Entry {index+1}" : $"第 {index+1} 项");
        if (Number("choice") is { } choice) parts.Add(english ? $"Choice {choice+1}" : $"选项 {choice+1}");
        if (Number("id") is { } record) parts.Add(english ? $"Record {record}" : $"记录 {record}");
        if (Text("field") is { Length: >0 } field) parts.Add(field);
        if (Text("speaker") is { Length: >0 } speaker) parts.Add(speaker);
        if (value.TryGetProperty("box", out var box) && box.ValueKind == JsonValueKind.Array && box.GetArrayLength() == 4
            && box.EnumerateArray().All(n => n.ValueKind == JsonValueKind.Number))
            parts.Add((english ? "Bubble " : "气泡 ") + string.Join(", ", box.EnumerateArray()));
        var rows = new List<string>();
        if (parts.Count > 0) rows.Add(string.Join(" · ", parts));
        if (Lines("before").LastOrDefault() is { } before) rows.Add((english ? "Before  " : "上句　") + before);
        if (Lines("following").FirstOrDefault() is { } next) rows.Add((english ? "Next  " : "下句　") + next);
        if (Lines("after") is { Length: >0 } after)
            rows.Add((english ? "Context  " : "相关内容　") + string.Join(" / ", after));
        return string.Join("\n", rows);
    }
}
