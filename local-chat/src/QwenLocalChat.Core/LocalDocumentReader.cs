using UglyToad.PdfPig;

namespace QwenLocalChat.Core;

/// <summary>Local documents only. Callers own the picker and consent, never pass URLs.</summary>
public static class LocalDocumentReader
{
    public static IReadOnlyList<string> Extensions { get; } =
        Array.AsReadOnly(new[] { ".txt", ".md", ".markdown", ".csv", ".tsv", ".docx", ".xlsx", ".pptx", ".pdf" });

    public static bool IsSelection(string path) => LocalDocumentFiles.SelectionVersion(path) is not null;

    public static bool Supports(string path)
        => Extensions.Contains(Path.GetExtension(path), StringComparer.OrdinalIgnoreCase);
    public static bool IsScan(string path) => Path.GetExtension(path).ToLowerInvariant() is ".png" or ".jpg" or ".jpeg";

    public static IReadOnlyList<DocumentPassage> Read(string path, CancellationToken token = default)
        => Extract(path, ReadSource(path), token);

    internal static byte[] ReadSource(string path)
    {
        if (!Supports(path) && !IsScan(path)) throw new InvalidDataException();
        return LocalDocumentFiles.Read(path,ChatAttachmentPolicy.MaximumMaxBytesPerFile);
    }

    internal static IReadOnlyList<DocumentPassage> Extract(string path, byte[] bytes, CancellationToken token)
    {
        var result = new List<DocumentPassage>();
        var size = 0;
        void Append(DocumentPassage source)
        {
            token.ThrowIfCancellationRequested();
            if ((size += source.Text.Length + source.Location.Length) > 1_200_000 || result.Count >= 20000)
                throw new InvalidDataException();
            if (source.Text.Length <= 3000)
            {
                result.Add(source);
                return;
            }

            // A long one-line chapter remains searchable beyond the chat attachment limit.
            for (var offset = 0; offset < source.Text.Length;)
            {
                var length = Math.Min(source.Text.Length - offset, 3000);
                if (char.IsSurrogatePair(source.Text,offset + length - 1)) length--;
                if (result.Count >= 20000) throw new InvalidDataException();
                result.Add(source with
                {
                    Location = $"{source.Location} · +{offset}", Offset = source.Offset + offset,
                    ChunkOffset = offset, Text = source.Text.Substring(offset,length)
                });
                offset += length;
            }
        }

        token.ThrowIfCancellationRequested();
        if (OfficeDocumentText.Supports(path))
        {
            using var stream = new MemoryStream(bytes,writable:false);
            int? heading = null;
            foreach (var part in OfficeDocumentText.Read(stream,Path.GetExtension(path).ToLowerInvariant()))
            {
                // Use the first chunk of this heading, even when two chapters have the same name.
                if (part.IsHeading) heading = result.Count;
                Append(heading == null ? part : part with { HeadingIndex = heading });
            }
        }
        else if (PdfAttachmentText.IsPdf(path))
        {
            using var document = PdfDocument.Open(bytes);
            if (document.NumberOfPages > 2000) throw new InvalidDataException();
            foreach (var page in document.GetPages())
            {
                token.ThrowIfCancellationRequested();
                Append(new($"P{page.Number}",PdfAttachmentText.ExtractWithColumnBoundaries(page).Trim(),page.Number));
            }
        }
        else if (IsScan(path)) Append(new("P1","",1));
        else
        {
            var text = ChatAttachmentComposer.DecodeText(bytes);
            if (text.Contains('\0')) throw new InvalidDataException();
            int line = 0, cursor = 0;
            using var input = new StringReader(text);
            while (input.ReadLine() is { } value)
            {
                ++line;
                if (string.IsNullOrWhiteSpace(value)) continue;
                int start = text.IndexOf(value,cursor,StringComparison.Ordinal);
                Append(new($"L{line}", value) { Offset=start });
                cursor = start + value.Length;
            }
        }
        if (result.Count == 0) throw new InvalidDataException();
        return result;
    }
}
