using System.Text;

namespace QwenLocalChat.Core;

public enum ChatAttachmentKind
{
    Text = 0,
    Image = 1,
    Audio = 2,
    Video = 3,
}

public sealed record ChatAttachmentPolicy
{
    public const int DefaultMaxFiles = 4;
    public const int NodeMaxFiles = 9;
    public const int DefaultMaxBytesPerFile = 256 * 1024;
    public const int MaximumMaxBytesPerFile = 16 * 1024 * 1024;
    public const int DefaultMaxCharsPerFile = 12_000;
    public const int MaximumMaxCharsPerFile = 120_000;

    [System.Text.Json.Serialization.JsonPropertyName("allow_text")]
    public bool AllowText { get; init; } = true;

    [System.Text.Json.Serialization.JsonPropertyName("allow_image")]
    public bool AllowImage { get; init; }

    [System.Text.Json.Serialization.JsonPropertyName("allow_audio")]
    public bool AllowAudio { get; init; }

    [System.Text.Json.Serialization.JsonPropertyName("allow_video")]
    public bool AllowVideo { get; init; }

    [System.Text.Json.Serialization.JsonPropertyName("max_files")]
    public int MaxFiles { get; init; } = DefaultMaxFiles;

    [System.Text.Json.Serialization.JsonPropertyName("max_bytes_per_file")]
    public int MaxBytesPerFile { get; init; } = DefaultMaxBytesPerFile;

    /// <summary>Comma-separated extra extensions, e.g. <c>.rst,.tex</c>. Treated as text.</summary>
    [System.Text.Json.Serialization.JsonPropertyName("extra_extensions")]
    public string ExtraExtensions { get; init; } = "";

    [System.Text.Json.Serialization.JsonPropertyName("max_chars_per_file")]
    public int MaxCharsPerFile { get; init; } = DefaultMaxCharsPerFile;

    public static ChatAttachmentPolicy SafeDefaults { get; } = new();

    public ChatAttachmentPolicy Normalized()
        => this with
        {
            MaxFiles = Math.Clamp(MaxFiles, 1, NodeMaxFiles),
            MaxBytesPerFile = Math.Clamp(MaxBytesPerFile, 4 * 1024, MaximumMaxBytesPerFile),
            MaxCharsPerFile = Math.Clamp(MaxCharsPerFile, 1_000, MaximumMaxCharsPerFile),
            ExtraExtensions = NormalizeExtra(ExtraExtensions),
        };

    public IReadOnlyList<string> Validate()
    {
        var errors = new List<string>();
        if (MaxFiles is < 1 or > NodeMaxFiles)
            errors.Add($"聊天附件数量必须在 1 到 {NodeMaxFiles} 之间");
        if (MaxBytesPerFile is < 4 * 1024 or > MaximumMaxBytesPerFile)
            errors.Add("聊天附件单文件大小必须在 4 KB 到 16 MB 之间");
        if (MaxCharsPerFile is < 1_000 or > MaximumMaxCharsPerFile)
            errors.Add("聊天附件读取长度必须在 1,000 到 120,000 字之间");
        if (!AllowText && !AllowImage && !AllowAudio && !AllowVideo)
            errors.Add("至少开启一种聊天附件类型");
        return errors;
    }

    public IReadOnlyList<string> AllowedExtensions()
    {
        var list = new List<string>();
        if (AllowText)
        {
            list.AddRange(ChatAttachmentCatalog.TextExtensions);
            list.AddRange(ParseExtra(ExtraExtensions));
        }
        if (AllowImage) list.AddRange(ChatAttachmentCatalog.ImageExtensions);
        if (AllowAudio) list.AddRange(ChatAttachmentCatalog.AudioExtensions);
        if (AllowVideo) list.AddRange(ChatAttachmentCatalog.VideoExtensions);
        return list.Distinct(StringComparer.OrdinalIgnoreCase).OrderBy(ext => ext, StringComparer.OrdinalIgnoreCase).ToArray();
    }

    public bool Allows(string? pathOrExtension)
    {
        var ext = NormalizeExtension(pathOrExtension);
        return ext.Length > 0 && AllowedExtensions().Contains(ext, StringComparer.OrdinalIgnoreCase);
    }

    public static string NormalizeExtra(string? raw)
        => string.Join(",", ParseExtra(raw));

    public static IReadOnlyList<string> ParseExtra(string? raw)
    {
        if (string.IsNullOrWhiteSpace(raw)) return [];
        return raw.Split([',', ';', ' ', '，'], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
            .Select(NormalizeExtension)
            .Where(ext => ext.Length > 1)
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .ToArray();
    }

    public static string NormalizeExtension(string? pathOrExtension)
    {
        if (string.IsNullOrWhiteSpace(pathOrExtension)) return "";
        var value = pathOrExtension.Trim();
        if (value.Contains('\\', StringComparison.Ordinal)
            || value.Contains('/', StringComparison.Ordinal)
            || (value.Contains('.', StringComparison.Ordinal) && !value.StartsWith('.')))
            value = Path.GetExtension(value);
        if (string.IsNullOrWhiteSpace(value)) return "";
        if (!value.StartsWith('.')) value = "." + value;
        return value.ToLowerInvariant();
    }
}

public static class ChatAttachmentCatalog
{
    public static readonly string[] TextExtensions =
    [
        ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".jsonl", ".xml", ".yaml", ".yml",
        ".log", ".ini", ".cfg", ".toml", ".html", ".htm", ".css", ".js", ".ts", ".cs", ".py",
        ".ps1", ".bat", ".cmd", ".sh", ".pdf", ".docx", ".xlsx", ".pptx",
    ];

    public static readonly string[] ImageExtensions = [".png", ".jpg", ".jpeg", ".webp", ".bmp"];
    public static readonly string[] AudioExtensions = [".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac"];
    public static readonly string[] VideoExtensions = [".mp4", ".webm", ".mov", ".mkv", ".avi"];

    public static ChatAttachmentKind? KindFor(string? pathOrExtension)
    {
        var ext = ChatAttachmentPolicy.NormalizeExtension(pathOrExtension);
        if (TextExtensions.Contains(ext, StringComparer.OrdinalIgnoreCase)) return ChatAttachmentKind.Text;
        if (ImageExtensions.Contains(ext, StringComparer.OrdinalIgnoreCase)) return ChatAttachmentKind.Image;
        if (AudioExtensions.Contains(ext, StringComparer.OrdinalIgnoreCase)) return ChatAttachmentKind.Audio;
        if (VideoExtensions.Contains(ext, StringComparer.OrdinalIgnoreCase)) return ChatAttachmentKind.Video;
        if (ext.Length > 1) return ChatAttachmentKind.Text;
        return null;
    }
}

public sealed record ChatAttachment(
    string Path,
    string FileName,
    ChatAttachmentKind Kind,
    string? TextContent = null,
    bool Truncated = false,
    string? Error = null)
{
    public bool HasTextForModel => Kind == ChatAttachmentKind.Text && !string.IsNullOrEmpty(TextContent);
    // The queued request owns the bytes, never a session, export, diagnostic or template request.
    [System.Text.Json.Serialization.JsonIgnore]
    public byte[]? ImageBytes { get; init; }
    public bool HasImageForModel => Kind == ChatAttachmentKind.Image && ImageBytes is { Length: > 0 };
    public bool IsReadable => (HasTextForModel || HasImageForModel) && string.IsNullOrEmpty(Error);
}

public sealed record ChatAttachmentLoadResult(
    IReadOnlyList<ChatAttachment> Attachments,
    IReadOnlyList<string> Errors)
{
    public IReadOnlyList<ChatAttachment> Readable => Attachments.Where(item => item.IsReadable).ToArray();

    // An older draft can name one file twice. A readable file serves only one slot.
    public IReadOnlyList<string> UnavailablePaths(IEnumerable<string> paths)
    {
        var available = Readable.Select(item => item.Path).ToHashSet(StringComparer.OrdinalIgnoreCase);
        return paths.Where(path => ChatAttachmentComposer.ResolvePath(path) is not { } full
            || !available.Remove(full)).ToArray();
    }

    public ChatAttachment? FindByPath(string path)
    {
        var full = ChatAttachmentComposer.ResolvePath(path);
        return full is null ? null : Attachments.FirstOrDefault(item =>
            string.Equals(item.Path, full, StringComparison.OrdinalIgnoreCase));
    }
}

public sealed record ChatAttachmentBudget(int ReadableCharacters, int IncludedCharacters, int OmittedCharacters, int TruncatedFiles);

public static class ChatAttachmentComposer
{
    private static readonly Encoding Utf8 = new UTF8Encoding(encoderShouldEmitUTF8Identifier: true, throwOnInvalidBytes: true);
    private static readonly Encoding Utf16Le = new UnicodeEncoding(bigEndian: false, byteOrderMark: true, throwOnInvalidBytes: true);
    private static readonly Encoding Utf16Be = new UnicodeEncoding(bigEndian: true, byteOrderMark: true, throwOnInvalidBytes: true);

    internal static string DecodeText(ReadOnlySpan<byte> bytes)
    {
        var encoding = bytes.StartsWith(Utf16Le.Preamble) ? Utf16Le
            : bytes.StartsWith(Utf16Be.Preamble) ? Utf16Be : Utf8;
        if (bytes.StartsWith(encoding.Preamble)) bytes = bytes[encoding.Preamble.Length..];
        return encoding.GetString(bytes);
    }

    // Source offsets and limits count UTF-16 code units. Keep the pair together at a cut.
    internal static int PrefixLength(string text, int limit)
    {
        var length = Math.Min(text.Length, limit);
        return length > 0 && char.IsSurrogatePair(text, length - 1) ? length - 1 : length;
    }

    public static ChatAttachmentBudget FitToContext(IReadOnlyList<ChatAttachment> attachments, int availableCharacters)
    {
        var readable = (attachments ?? []).Where(item => item.HasTextForModel).ToArray();
        var total = readable.Sum(item => item.TextContent?.Length ?? 0);
        var remaining = Math.Max(0, availableCharacters);
        var included = 0;
        var truncated = 0;
        foreach (var item in readable)
        {
            var text = item.TextContent!;
            var take = PrefixLength(text, remaining);
            included += take;
            // As in the actual send, a partial file ends the readable prefix.
            remaining = take < text.Length ? 0 : remaining - take;
            if (take < text.Length || item.Truncated) truncated++;
        }
        return new(total, included, total - included, truncated);
    }
    // Drafts may contain Windows short names or relative segments. Keep the
    // stored spelling, but use the loader's full path for identity everywhere.
    internal static string? ResolvePath(string raw)
    {
        if (string.IsNullOrWhiteSpace(raw)) return null;
        try { return System.IO.Path.GetFullPath(raw.Trim()); }
        catch (Exception e) when (e is ArgumentException or NotSupportedException or IOException or System.Security.SecurityException)
        {
            return null;
        }
    }

    // Keep the draft's original paths and order. Only distinct new files consume slots.
    public static IReadOnlyList<string> AdditionalPaths(
        IEnumerable<string> existing, IEnumerable<string> picked, int remaining)
    {
        var seen = existing.Select(ResolvePath).OfType<string>().ToHashSet(StringComparer.OrdinalIgnoreCase);
        return picked.Where(path => ResolvePath(path) is { } full && seen.Add(full))
            .Take(remaining).ToArray();
    }

    public static ChatAttachmentLoadResult Load(IEnumerable<string> paths, ChatAttachmentPolicy policy)
    {
        var normalized = (policy ?? ChatAttachmentPolicy.SafeDefaults).Normalized();
        var attachments = new List<ChatAttachment>();
        var errors = new List<string>();
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

        foreach (var raw in paths ?? [])
        {
            if (attachments.Count >= normalized.MaxFiles) break;
            if (string.IsNullOrWhiteSpace(raw)) continue;
            var full = ResolvePath(raw);
            if (full is null)
            {
                errors.Add("附件路径无效。");
                continue;
            }
            if (!seen.Add(full)) continue;
            attachments.Add(ReadOne(full, normalized, errors));
        }

        return new(attachments, errors);
    }

    public static string BuildModelMessage(string prompt, IReadOnlyList<ChatAttachment> attachments)
        => BuildModelMessage(prompt, attachments, out _);

    public static string BuildModelMessage(string prompt, IReadOnlyList<ChatAttachment> attachments, out ChatSourceMap? sources)
    {
        sources = null;
        var readable = (attachments ?? []).Where(item => item.HasTextForModel).ToArray();
        var images = (attachments ?? []).Where(item => item.Kind == ChatAttachmentKind.Image)
            .Select(item => item.FileName).ToArray();
        var body = prompt?.Trim() ?? "";
        if (images.Length > 0)
        {
            sources = new ChatSourceMap(body, []) { ImageNames = images };
            if (body.Length == 0 && readable.Length == 0)
                return "请描述图片中可见的内容，按原语言读出能看清的文字，无法确定的地方请说明。";
        }
        if (readable.Length == 0) return body;

        var blocks = new System.Text.StringBuilder();
        if (body.Length > 0)
        {
            blocks.AppendLine(body);
            blocks.AppendLine();
        }
        var files = new List<ChatFileSlice>(readable.Length);
        foreach (var file in readable)
        {
            blocks.Append("<attached_file name=\"");
            blocks.Append(file.FileName);
            blocks.AppendLine("\">");
            files.Add(new(file.FileName, blocks.Length, file.TextContent!.Length, file.Truncated));
            blocks.AppendLine(file.TextContent);
            if (file.Truncated)
                blocks.AppendLine("[truncated]");
            blocks.AppendLine("</attached_file>");
        }
        sources = new ChatSourceMap(body, files) { ImageNames = images.Length == 0 ? null : images };
        return blocks.ToString().TrimEnd();
    }

    public static string BuildVisibleMessage(string prompt, IReadOnlyList<ChatAttachment> attachments)
    {
        var names = (attachments ?? [])
            .Where(item => string.IsNullOrWhiteSpace(item.Error))
            .Select(item => item.FileName)
            .ToArray();
        var body = prompt?.Trim() ?? "";
        if (names.Length == 0) return body;
        var suffix = "附件：" + string.Join("、", names);
        return body.Length == 0 ? suffix : body + Environment.NewLine + Environment.NewLine + suffix;
    }

    private static ChatAttachment ReadOne(string fullPath, ChatAttachmentPolicy policy, List<string> errors)
    {
        var name = System.IO.Path.GetFileName(fullPath);
        var kind = ChatAttachmentCatalog.KindFor(fullPath) ?? ChatAttachmentKind.Text;
        if (!policy.Allows(fullPath))
        {
            var message = $"未允许的附件类型：{name}";
            errors.Add(message);
            return new(fullPath, name, kind, Error: message);
        }
        if (LocalDocumentFiles.SelectionVersion(fullPath) is { } version)
        {
            try
            {
                var bytes = LocalDocumentFiles.Read(fullPath,policy.MaxBytesPerFile);
                if (LocalDocumentFiles.Hash(bytes) != version) throw new InvalidDataException();
                var value = DecodeText(bytes);
                if (value.Length > policy.MaxCharsPerFile) throw new InvalidDataException();
                return new(fullPath,name,ChatAttachmentKind.Text,value);
            }
            catch (Exception e) when (e is not OutOfMemoryException)
            {
                var error = $"资料副本已变化、缺失或超过限制，请重新选取：{name}";
                errors.Add(error);
                return new(fullPath,name,ChatAttachmentKind.Text,Error:error);
            }
        }
        if (OfficeDocumentText.Supports(fullPath))
            return ReadOffice(fullPath, name, policy, errors);
        if (!File.Exists(fullPath))
        {
            var message = $"附件不存在：{name}";
            errors.Add(message);
            return new(fullPath, name, kind, Error: message);
        }

        if (kind == ChatAttachmentKind.Image && policy.AllowImage)
            return ReadImage(fullPath, name, policy, errors);
        if (kind != ChatAttachmentKind.Text)
        {
            var message = $"当前文本模型不能读取{DisplayKind(kind)}，已跳过 {name}。";
            errors.Add(message);
            return new(fullPath, name, kind, Error: message);
        }

        FileInfo info;
        try { info = new FileInfo(fullPath); }
        catch (Exception error)
        {
            var message = $"无法读取 {name}：{error.Message}";
            errors.Add(message);
            return new(fullPath, name, kind, Error: message);
        }
        if (info.Length > policy.MaxBytesPerFile)
        {
            var message = $"{name} 超过单文件上限 {policy.MaxBytesPerFile / 1024} KB。";
            errors.Add(message);
            return new(fullPath, name, kind, Error: message);
        }

        if (PdfAttachmentText.IsPdf(fullPath))
            return ReadPdf(fullPath, name, kind, policy, errors);

        string text;
        try
        {
            text = DecodeText(File.ReadAllBytes(fullPath));
            if (text.Contains('\0'))
            {
                var message = $"{name} 不是可读取的文本文件。";
                errors.Add(message);
                return new(fullPath, name, kind, Error: message);
            }
        }
        catch (DecoderFallbackException)
        {
            var message = $"无法读取 {name}：文本编码无效，请另存为 UTF-8 或带 BOM 的 UTF-16。";
            errors.Add(message);
            return new(fullPath, name, kind, Error: message);
        }
        catch (Exception error)
        {
            var message = $"无法读取 {name}：{error.Message}";
            errors.Add(message);
            return new(fullPath, name, kind, Error: message);
        }

        var truncated = false;
        if (text.Length > policy.MaxCharsPerFile)
        {
            text = text[..PrefixLength(text, policy.MaxCharsPerFile)];
            truncated = true;
        }
        return new(fullPath, name, kind, text, truncated);
    }

    private static ChatAttachment ReadOffice(string path, string name, ChatAttachmentPolicy policy, List<string> errors)
    {
        try
        {
            using var stream = new MemoryStream(LocalDocumentFiles.Read(path, policy.MaxBytesPerFile), writable: false);
            var text = new StringBuilder();
            foreach (var part in OfficeDocumentText.Read(stream, Path.GetExtension(path).ToLowerInvariant()))
            {
                if (text.Length > 0) text.AppendLine();
                text.Append(part.Render());
                if (text.Length > policy.MaxCharsPerFile) break;
            }
            if (text.Length == 0) throw new InvalidDataException();
            var result = text.ToString();
            return new(path, name, ChatAttachmentKind.Text, result[..PrefixLength(result,policy.MaxCharsPerFile)],
                result.Length > policy.MaxCharsPerFile);
        }
        catch (Exception e) when (e is not OutOfMemoryException)
        {
            var error = $"无法提取 {name}。请检查本机原件、格式和附件大小限制（{policy.MaxBytesPerFile / 1024} KB）。";
            errors.Add(error);
            return new(path,name,ChatAttachmentKind.Text,Error:error);
        }
    }

    private static ChatAttachment ReadImage(string path, string name, ChatAttachmentPolicy policy, List<string> errors)
    {
        try
        {
            using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read);
            if (stream.Length > policy.MaxBytesPerFile)
                throw new InvalidDataException($"超过单文件上限 {policy.MaxBytesPerFile / 1024} KB");
            var bytes = new byte[checked((int)stream.Length)];
            stream.ReadExactly(bytes);
            var data = bytes.AsSpan();
            bool valid = Path.GetExtension(name).ToLowerInvariant() switch
            {
                ".png" => data.Length >= 33 && data.StartsWith(new byte[] { 137, 80, 78, 71, 13, 10, 26, 10 }) && data[12..16].SequenceEqual("IHDR"u8),
                ".jpg" or ".jpeg" => data.Length >= 12 && data[0] == 255 && data[1] == 216 && data[2] == 255,
                ".bmp" => data.Length >= 26 && data.StartsWith("BM"u8),
                ".webp" => data.Length >= 20 && data.StartsWith("RIFF"u8) && data[8..12].SequenceEqual("WEBP"u8),
                _ => false
            };
            if (!valid) throw new InvalidDataException("文件与图片格式不符");
            return new(path, name, ChatAttachmentKind.Image) { ImageBytes = bytes };
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or InvalidDataException)
        {
            var reason = ex is InvalidDataException ? ex.Message : "请检查文件是否可读";
            var error = $"无法读取图片 {name}，{reason}。";
            errors.Add(error);
            return new(path, name, ChatAttachmentKind.Image, Error: error);
        }
    }

    private static ChatAttachment ReadPdf(string fullPath, string name, ChatAttachmentKind kind, ChatAttachmentPolicy policy, List<string> errors)
    {
        try
        {
            var text = PdfAttachmentText.Extract(fullPath, policy.MaxCharsPerFile, out var truncated);
            if (string.IsNullOrWhiteSpace(text))
            {
                var message = $"未能从 {name} 抽出文字（可能是扫描件或加密文档）。";
                errors.Add(message);
                return new(fullPath, name, kind, Error: message);
            }
            return new(fullPath, name, kind, text, truncated);
        }
        catch (Exception error)
        {
            var message = $"无法读取 PDF {name}：{error.Message}";
            errors.Add(message);
            return new(fullPath, name, kind, Error: message);
        }
    }

    private static string DisplayKind(ChatAttachmentKind kind) => kind switch
    {
        ChatAttachmentKind.Image => "图片",
        ChatAttachmentKind.Audio => "音频",
        ChatAttachmentKind.Video => "视频",
        _ => "该文件",
    };
}
