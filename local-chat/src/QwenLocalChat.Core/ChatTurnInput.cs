using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

/// <summary>Offsets into the already persisted model message. Never save local paths
/// or a second copy of a file, and never use a filename as an identity.</summary>
public sealed record ChatFileSlice(
    [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("offset")] int Offset,
    [property: JsonPropertyName("length")] int Length,
    [property: JsonPropertyName("truncated")] bool Truncated);
public sealed record ChatSourceMap(
    [property: JsonPropertyName("prompt")] string Prompt,
    [property: JsonPropertyName("files")] IReadOnlyList<ChatFileSlice> Files,
    [property: JsonPropertyName("reference")] ChatReference? Reference = null)
{
    [JsonPropertyName("imageNames"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public IReadOnlyList<string>? ImageNames { get; init; }
}

// A failed edit is still an edit of a specific message. It cannot be retried
// as a new, ungrounded prompt or by rereading the original file path.
public sealed record ChatEditRetry(
    [property: JsonPropertyName("turnId")] string TurnId,
    [property: JsonPropertyName("message")] string Message,
    [property: JsonPropertyName("sources")] ChatSourceMap Sources)
{
    public static ChatEditRetry? Create(string? turnId, ChatTurnInput input)
    {
        if (turnId is null || (input.Files.Count == 0 && input.Reference is null)) return null;
        var text = input.Build(out var map);
        return map is null ? null : new(turnId, text, map);
    }

    public ChatTurnInput Restore() => ChatTurnInput.Restore("", new ChatMessage("user", Message) { Sources = Sources });
}

// A draft is never a model message or a retry. A text-only edit refers to
// the original sources by turn id. Only changed sources need their own
// snapshot, using the existing safe serializer (no paths or image bytes).
public sealed record ChatQuestionDraft(
    [property: JsonPropertyName("turnId")] string TurnId,
    [property: JsonPropertyName("prompt")] string Prompt,
    [property: JsonPropertyName("sourcesChanged")] bool SourcesChanged,
    [property: JsonPropertyName("replacement")] ChatEditRetry? Replacement)
{
    public static ChatQuestionDraft? Capture(string turnId, ChatTurnInput original, ChatTurnInput edited)
    {
        // A retry and the committed turn deserialize their passage lists separately.
        bool changed = !edited.Files.SequenceEqual(original.Files)
            || !(edited.Reference?.Parts() ?? []).SequenceEqual(original.Reference?.Parts() ?? []);
        if (!changed && edited.Prompt.ReplaceLineEndings() == original.Prompt.ReplaceLineEndings()) return null;
        return new(turnId, edited.Prompt, changed, changed ? ChatEditRetry.Create(turnId, edited) : null);
    }

    public ChatTurnInput Restore(ChatTurnInput original)
    {
        var source = SourcesChanged ? Replacement?.Restore() ?? new ChatTurnInput("", []) : original;
        return source with { Prompt = Prompt };
    }
}

public sealed record ChatTurnInput(string Prompt, IReadOnlyList<ChatAttachment> Files, ChatReference? Reference = null)
{
    public bool Missing => Files.Any(f => !f.IsReadable);
    public string Visible
    {
        get
        {
            var visible = ChatAttachmentComposer.BuildVisibleMessage(Prompt, Files);
            if (Reference is null) return visible;
            return (visible + Environment.NewLine + Environment.NewLine
                + string.Join(Environment.NewLine,Reference.Parts().Select(r => $"引用《{r.Title}》　{r.PurposeLabel}"))).TrimStart();
        }
    }
    public string ModelPrompt => Reference?.Wrap(Prompt) ?? Prompt;
    public string ModelText => Build(out _);
    public string Build(out ChatSourceMap? sources)
    {
        var body = ChatAttachmentComposer.BuildModelMessage(ModelPrompt, Files, out var fileMap);
        sources = Reference is null ? fileMap : new ChatSourceMap(Prompt, fileMap?.Files ?? [], Reference)
            { ImageNames = fileMap?.ImageNames };
        return body;
    }

    public static ChatTurnInput Restore(string visible, ChatMessage message)
        => Restore(visible, message, out _);

    internal static ChatTurnInput Restore(string visible, ChatMessage message, out bool partialLegacyFiles)
    {
        partialLegacyFiles = false;
        if (message.Sources is { } saved)
        {
            var files = new List<ChatAttachment>();
            foreach (var f in saved.Files ?? [])
            {
                if (f is null || string.IsNullOrWhiteSpace(f.Name) || f.Offset < 0 || f.Length <= 0
                    || f.Offset > message.Content.Length - f.Length)
                    return Unavailable(saved.Prompt, "附件");
                files.Add(new ChatAttachment(f.Name, f.Name, ChatAttachmentKind.Text,
                    message.Content.Substring(f.Offset, f.Length), f.Truncated));
            }
            // Images are intentionally transient. Never silently regenerate a vision answer as text.
            foreach (var name in saved.ImageNames ?? [])
            {
                var imageName = Path.GetFileName(name);
                if (string.IsNullOrWhiteSpace(imageName)) imageName = "图片";
                files.Add(new(imageName, imageName, ChatAttachmentKind.Image, Error: "请重选图片"));
            }
            if (saved.Reference is { } r && !r.ValidSnapshot())
                return Unavailable(saved.Prompt, "引用原文");
            var restored = new ChatTurnInput(saved.Prompt ?? "", files, saved.Reference);
            return (files.Count > 0 || saved.Reference is not null) && restored.ModelText == message.Content
                ? restored : Unavailable(saved.Prompt, "附件");
        }

        // Version 1 had separate visible and model strings but no file metadata.
        // Accept only an exact round trip through the original serializer. An
        // ambiguous suffix, omitted file or lost payload needs an explicit decision.
        const string label = "附件：";
        var prefix = visible.LastIndexOf("\n\n" + label, StringComparison.Ordinal);
        if (prefix < 0) prefix = visible.LastIndexOf("\r\n\r\n" + label, StringComparison.Ordinal);
        if (prefix < 0 && !visible.StartsWith(label, StringComparison.Ordinal))
            return new(visible, []);
        var prompt = prefix < 0 ? "" : visible[..prefix].TrimEnd();
        var names = visible[(visible.LastIndexOf(label, StringComparison.Ordinal) + label.Length)..];
        var wire = message.Content;
        var opening = prompt.Length == 0 ? "" : prompt + Environment.NewLine + Environment.NewLine;
        if (!wire.StartsWith(opening, StringComparison.Ordinal)) return Unavailable(prompt, names);
        var pos = opening.Length;
        var legacy = new List<ChatAttachment>();
        const string tag = "<attached_file name=\"";
        var nl = Environment.NewLine;
        while (pos < wire.Length && wire.AsSpan(pos).StartsWith(tag, StringComparison.Ordinal))
        {
            var endName = wire.IndexOf("\">" + nl, pos + tag.Length, StringComparison.Ordinal);
            if (endName < 0) break;
            var name = wire[(pos + tag.Length)..endName];
            var start = endName + 2 + nl.Length;
            var end = wire.IndexOf(nl + "</attached_file>", start, StringComparison.Ordinal);
            if (end <= start) break;
            var content = wire[start..end];
            var truncated = content.EndsWith(nl + "[truncated]", StringComparison.Ordinal);
            if (truncated) content = content[..^(nl.Length + "[truncated]".Length)];
            legacy.Add(new(name, name, ChatAttachmentKind.Text, content, truncated));
            pos = end + nl.Length + "</attached_file>".Length;
            if (pos < wire.Length) pos += nl.Length;
        }
        var input = new ChatTurnInput(prompt, legacy);
        if (legacy.Count > 0 && input.ModelText == wire)
        {
            var recorded = input.Visible;
            if (recorded == visible) return input;
            // Older context fitting could omit the last files without shortening the display.
            // The prefix helps identify the turn only. It cannot identify which same-name copy to reuse.
            partialLegacyFiles = visible.StartsWith(recorded + "、", StringComparison.Ordinal)
                && !string.IsNullOrWhiteSpace(visible[(recorded.Length + 1)..]);
        }
        return Unavailable(prompt, names);
    }

    private static ChatTurnInput Unavailable(string? prompt, string name)
        => new(prompt ?? "", [new ChatAttachment(name, name, ChatAttachmentKind.Text, Error: "缺少原文")]);
}
