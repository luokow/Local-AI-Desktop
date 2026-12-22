using System.Runtime.InteropServices;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

public sealed record H3LoraItem(string FileName, string AutoName, IReadOnlyList<string> Files);

public static class H3LoraCatalog
{
    public const string LegacyFileName = "HMNSFW-Extreme-Realism.safetensors";

    private const int MaximumHeaderBytes = 4 * 1024 * 1024;
    private static readonly Regex H3Name = new(@"minimax[-_ ]?h3(?![a-z0-9])", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    private static readonly Regex VersionedName = new(@"(?:^|[_ -])v\d+(?:$|[_ -])", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    private static readonly Regex H3Suffix = new(@"(?:[_ -]+(?:minimax[-_ ]?h3|lora))+$", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    private static readonly Regex Separators = new(@"[_-]+", RegexOptions.CultureInvariant);
    private static readonly Regex Spaces = new(@"\s+", RegexOptions.CultureInvariant);

    public static IReadOnlyList<H3LoraItem> Discover(string comfyUiRoot)
    {
        if (string.IsNullOrWhiteSpace(comfyUiRoot)) return [];

        DirectoryInfo directory;
        try { directory = new DirectoryInfo(Path.Combine(Path.GetFullPath(comfyUiRoot), "models", "loras")); }
        catch (ArgumentException) { return []; }

        if (!directory.Exists || IsReparsePoint(directory)) return [];
        var groups = new Dictionary<FileIdentity, List<FileInfo>>();
        foreach (var file in CandidateFiles(directory))
        {
            if (!IsH3Lora(file)) continue;
            var identity = GetIdentity(file);
            if (!groups.TryGetValue(identity, out var files)) groups[identity] = files = [];
            files.Add(file);
        }

        return groups.Values
            .Select(CreateItem)
            .OrderBy(item => item.AutoName, StringComparer.OrdinalIgnoreCase)
            .ThenBy(item => item.FileName, StringComparer.OrdinalIgnoreCase)
            .ToArray();
    }

    public static H3LoraItem? Find(IReadOnlyList<H3LoraItem> items, string? fileName)
    {
        if (items is null) return null;
        var name = string.IsNullOrWhiteSpace(fileName) ? LegacyFileName : fileName;
        if (!IsSafeFileName(name)) return null;
        return items.FirstOrDefault(item => item.Files.Contains(name, StringComparer.OrdinalIgnoreCase));
    }

    public static bool IsSafeFileName(string? name)
        => !string.IsNullOrWhiteSpace(name)
            && string.Equals(name, Path.GetFileName(name), StringComparison.Ordinal)
            && name.IndexOfAny(Path.GetInvalidFileNameChars()) < 0
            && name.EndsWith(".safetensors", StringComparison.OrdinalIgnoreCase);

    public static string AutoName(string fileName)
    {
        var name = Path.GetFileNameWithoutExtension(Path.GetFileName(fileName));
        name = H3Suffix.Replace(name, "");
        name = Separators.Replace(name, " ");
        var label = Spaces.Replace(name, " ").Trim();
        return label.Length == 0 ? fileName : label;
    }

    private static IReadOnlyList<FileInfo> CandidateFiles(DirectoryInfo directory)
    {
        try
        {
            return directory.EnumerateFiles("*.safetensors", SearchOption.TopDirectoryOnly)
                .Where(file => !IsReparsePoint(file) && IsSafeFileName(file.Name))
                .ToArray();
        }
        catch (IOException) { return []; }
        catch (UnauthorizedAccessException) { return []; }
    }

    private static H3LoraItem CreateItem(List<FileInfo> files)
    {
        var names = files.OrderBy(file => Preference(file.Name))
            .ThenBy(file => file.Name, StringComparer.OrdinalIgnoreCase)
            .Select(file => file.Name)
            .ToArray();
        return new H3LoraItem(names[0], AutoName(names[0]), names);
    }

    private static int Preference(string name)
        => VersionedName.IsMatch(Path.GetFileNameWithoutExtension(name)) ? 0
            : string.Equals(name, LegacyFileName, StringComparison.OrdinalIgnoreCase) ? 2
            : 1;

    private static bool IsH3Lora(FileInfo file)
    {
        var metadata = DetectMetadata(file);
        return metadata is not (MetadataKind.Other or MetadataKind.Invalid)
            && (string.Equals(file.Name, LegacyFileName, StringComparison.OrdinalIgnoreCase)
                || H3Name.IsMatch(file.Name)
                || metadata == MetadataKind.H3);
    }

    private static MetadataKind DetectMetadata(FileInfo file)
    {
        try
        {
            using var stream = file.Open(FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
            if (stream.Length < sizeof(ulong)) return MetadataKind.Invalid;
            using var reader = new BinaryReader(stream, System.Text.Encoding.UTF8, leaveOpen: true);
            var length = reader.ReadUInt64();
            if (length == 0 || length > MaximumHeaderBytes || length > (ulong)(stream.Length - sizeof(ulong))) return MetadataKind.Invalid;
            var bytes = reader.ReadBytes((int)length);
            if (bytes.Length != (int)length) return MetadataKind.Invalid;
            using var header = JsonDocument.Parse(bytes);
            if (header.RootElement.ValueKind != JsonValueKind.Object) return MetadataKind.Invalid;
            if (!header.RootElement.TryGetProperty("__metadata__", out var metadata)) return MetadataKind.Unknown;
            if (metadata.ValueKind != JsonValueKind.Object) return MetadataKind.Invalid;
            var baseModel = MetadataString(metadata, "ss_base_model_version");
            var architecture = MetadataString(metadata, "modelspec.architecture");
            var network = MetadataString(metadata, "ss_network_module");
            if (ExplicitlyOtherBase(baseModel) || ExplicitlyOtherBase(architecture) || ExplicitlyOtherBase(network)) return MetadataKind.Other;
            return IsH3(baseModel) || IsH3(architecture) || IsH3(network) ? MetadataKind.H3 : MetadataKind.Unknown;
        }
        catch (IOException) { return MetadataKind.Invalid; }
        catch (UnauthorizedAccessException) { return MetadataKind.Invalid; }
        catch (JsonException) { return MetadataKind.Invalid; }
    }

    private static string? MetadataString(JsonElement metadata, string property)
        => metadata.TryGetProperty(property, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() : null;

    private static bool IsH3(string? value)
        => value is not null && H3Name.IsMatch(value);

    private static bool ExplicitlyOtherBase(string? value)
        => value is not null && !IsH3(value)
            && (value.Contains("stable-diffusion", StringComparison.OrdinalIgnoreCase)
                || value.Contains("sdxl", StringComparison.OrdinalIgnoreCase)
                || value.Contains("flux", StringComparison.OrdinalIgnoreCase)
                || value.Contains("wan", StringComparison.OrdinalIgnoreCase)
                || value.Contains("hunyuan", StringComparison.OrdinalIgnoreCase));

    private static bool IsReparsePoint(FileSystemInfo info)
        => (info.Attributes & FileAttributes.ReparsePoint) != 0;

    private static FileIdentity GetIdentity(FileInfo file)
    {
        try
        {
            using var stream = file.Open(FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
            if (GetFileInformationByHandle(stream.SafeFileHandle, out var info))
                return new FileIdentity(info.VolumeSerialNumber, ((ulong)info.FileIndexHigh << 32) | info.FileIndexLow, null);
        }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
        return new FileIdentity(0, 0, file.FullName);
    }

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool GetFileInformationByHandle(Microsoft.Win32.SafeHandles.SafeFileHandle handle, out ByHandleFileInformation information);

    [StructLayout(LayoutKind.Sequential)]
    private struct ByHandleFileInformation
    {
        public uint FileAttributes;
        public System.Runtime.InteropServices.ComTypes.FILETIME CreationTime;
        public System.Runtime.InteropServices.ComTypes.FILETIME LastAccessTime;
        public System.Runtime.InteropServices.ComTypes.FILETIME LastWriteTime;
        public uint VolumeSerialNumber;
        public uint FileSizeHigh;
        public uint FileSizeLow;
        public uint NumberOfLinks;
        public uint FileIndexHigh;
        public uint FileIndexLow;
    }

    private readonly record struct FileIdentity(uint Volume, ulong Index, string? FallbackPath);

    private enum MetadataKind { Unknown, H3, Other, Invalid }
}
