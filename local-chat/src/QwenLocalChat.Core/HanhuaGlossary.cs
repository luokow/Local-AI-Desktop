using System.Text;
using System.Text.Json;
using Microsoft.VisualBasic.FileIO;

namespace QwenLocalChat.Core;

public static class HanhuaGlossary
{
    private static readonly Encoding Utf8 = new UTF8Encoding(encoderShouldEmitUTF8Identifier: true, throwOnInvalidBytes: true);
    // UTF-32 LE starts with the entire UTF-16 LE marker.
    private static readonly Encoding[] MarkedEncodings =
    [
        new UTF32Encoding(bigEndian: false, byteOrderMark: true, throwOnInvalidCharacters: true),
        new UTF32Encoding(bigEndian: true, byteOrderMark: true, throwOnInvalidCharacters: true),
        new UnicodeEncoding(bigEndian: false, byteOrderMark: true, throwOnInvalidBytes: true),
        new UnicodeEncoding(bigEndian: true, byteOrderMark: true, throwOnInvalidBytes: true)
    ];

    public static async Task<string> ImportFileAsync(string path)
    {
        using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read, bufferSize: 4096, useAsync: true);
        var header = new byte[4];
        var count = await stream.ReadAtLeastAsync(header, header.Length, throwOnEndOfStream: false).ConfigureAwait(false);
        var encoding = MarkedEncodings.FirstOrDefault(item => header.AsSpan(0, count).StartsWith(item.Preamble)) ?? Utf8;
        // Let the reader consume its own preamble, but never switch back to a replacement decoder.
        stream.Position = 0;
        using var reader = new StreamReader(stream, encoding, detectEncodingFromByteOrderMarks: false);
        var text = await reader.ReadToEndAsync().ConfigureAwait(false);
        var glossary = Import(text, Path.GetExtension(path));
        // JSON escapes can introduce NUL only after parsing. The process environment cannot carry it.
        if (glossary.Contains('\0'))
            throw new InvalidDataException("术语表含空字符（NUL），请移除后再导入。");
        return glossary;
    }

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
            {
                string source;
                string? target;
                try
                {
                    source = item.Name;
                    target = item.Value.ValueKind == JsonValueKind.String ? item.Value.GetString() : null;
                }
                catch (InvalidOperationException error)
                {
                    throw new FormatException("JSON 术语表中的 Unicode 转义无效。", error);
                }
                Add(source, target);
            }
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
