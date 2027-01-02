using System.Globalization;
using System.Text;

namespace QwenLocalChat.Core;

public enum PromptValueKind { Text, Multiline, Number }

public sealed record PromptField(string Name, PromptValueKind Kind, bool Required)
{
    public string Marker
    {
        get
        {
            if (string.IsNullOrWhiteSpace(Name) || Name != Name.Trim() ||
                Name.Any(c => c is '{' or '}' or '|' or ':' || char.IsControl(c)))
                throw new PromptFieldException(Name, PromptFieldError.Name);
            var type = Kind switch
            {
                PromptValueKind.Text => "text",
                PromptValueKind.Multiline => "textarea",
                PromptValueKind.Number => "number",
                _ => throw new PromptFieldException(Name, PromptFieldError.Marker)
            };
            return "{{@" + Name + "|" + type + (Required ? ":required" : "") + "}}";
        }
    }
}

public enum PromptFieldError { Name, Marker, Conflict, Missing, SingleLine, Number }

public sealed class PromptFieldException(string field, PromptFieldError error)
    : ArgumentException($"Prompt field: {error}")
{
    public string Field { get; } = field;
    public PromptFieldError Error { get; } = error;
}

/// <summary>Only the explicit, typed marker belongs to this editor. Never rescan a value.</summary>
public sealed class PromptTemplate
{
    private readonly List<(int Start, int End, PromptField Field)> _slots = [];
    public string Body { get; }
    public IReadOnlyList<PromptField> Fields { get; }

    public PromptTemplate(string body)
    {
        Body = body;
        var found = new Dictionary<string, PromptField>(StringComparer.Ordinal);
        int start = 0;
        while ((start = body.IndexOf("{{@", start, StringComparison.Ordinal)) >= 0)
        {
            int end = body.IndexOf("}}", start + 3, StringComparison.Ordinal);
            if (end < 0) throw new PromptFieldException("", PromptFieldError.Marker);
            var descriptor = body[(start + 3)..end];
            var pipe = descriptor.IndexOf('|');
            if (pipe < 0) throw new PromptFieldException("", PromptFieldError.Marker);
            var name = descriptor[..pipe];
            var kind = descriptor[(pipe + 1)..] switch
            {
                "text" or "text:required" => PromptValueKind.Text,
                "textarea" or "textarea:required" => PromptValueKind.Multiline,
                "number" or "number:required" => PromptValueKind.Number,
                _ => throw new PromptFieldException(name, PromptFieldError.Marker)
            };
            var field = new PromptField(name, kind, descriptor.EndsWith(":required", StringComparison.Ordinal));
            _ = field.Marker;
            if (!found.TryAdd(name, field) && found[name] != field)
                throw new PromptFieldException(name, PromptFieldError.Conflict);
            _slots.Add((start, end + 2, field));
            start = end + 2;
        }
        Fields = found.Values.ToArray();
    }

    public string Fill(IReadOnlyDictionary<PromptField, string> values)
    {
        if (_slots.Count == 0) return Body;
        var output = new StringBuilder();
        int offset = 0;
        foreach (var (start, end, field) in _slots)
        {
            string value = values.GetValueOrDefault(field, "");
            if (field.Required && string.IsNullOrWhiteSpace(value))
                throw new PromptFieldException(field.Name, PromptFieldError.Missing);
            if (field.Kind != PromptValueKind.Multiline && value.AsSpan().IndexOfAny('\r', '\n') >= 0)
                throw new PromptFieldException(field.Name, PromptFieldError.SingleLine);
            if (field.Kind == PromptValueKind.Number && value.Length > 0 &&
                (!double.TryParse(value, NumberStyles.Float, CultureInfo.InvariantCulture, out double number) || !double.IsFinite(number)))
                throw new PromptFieldException(field.Name, PromptFieldError.Number);
            output.Append(Body, offset, start - offset).Append(value);
            offset = end;
        }
        return output.Append(Body, offset, Body.Length - offset).ToString();
    }
}
