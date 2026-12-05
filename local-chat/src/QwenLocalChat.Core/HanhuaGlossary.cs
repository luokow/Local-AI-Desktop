using System.Text.Json;
using Microsoft.VisualBasic.FileIO;

namespace QwenLocalChat.Core;

public static class HanhuaGlossary
{
    public static string Import(string text, string extension)
    {
        if (extension.Equals(".txt", StringComparison.OrdinalIgnoreCase))
            return text;
        var rows = new List<string>();
        void Add(string? source, string? target)
        {
            if (string.IsNullOrWhiteSpace(source) || string.IsNullOrWhiteSpace(target)
                || source.IndexOfAny(['\n', '\r']) >= 0 || target.IndexOfAny(['\n', '\r']) >= 0)
                throw new FormatException("每条术语需要一行原文和译名。");
            rows.Add($"{source.Trim()} = {target.Trim()}");
        }

        if (extension.Equals(".json", StringComparison.OrdinalIgnoreCase))
        {
            using var document = JsonDocument.Parse(text);
            if (document.RootElement.ValueKind != JsonValueKind.Object)
                throw new FormatException("JSON 术语表应是从原文到译名的对象。");
            foreach (var item in document.RootElement.EnumerateObject())
                Add(item.Name, item.Value.ValueKind == JsonValueKind.String ? item.Value.GetString() : null);
        }
        else if (extension.Equals(".csv", StringComparison.OrdinalIgnoreCase))
        {
            using var csv = new TextFieldParser(new StringReader(text)) { HasFieldsEnclosedInQuotes = true };
            csv.SetDelimiters(",");
            try
            {
                while (!csv.EndOfData)
                {
                    var fields = csv.ReadFields();
                    if (fields is not { Length: 2 }) throw new FormatException("CSV 术语表每行应有原文、译名两列。");
                    Add(fields[0], fields[1]);
                }
            }
            catch (MalformedLineException error) { throw new FormatException($"CSV 第 {error.LineNumber} 行格式有误。", error); }
        }
        else throw new FormatException("请选择 TXT、CSV 或 JSON 术语表。");
        return string.Join('\n', rows);
    }
}
