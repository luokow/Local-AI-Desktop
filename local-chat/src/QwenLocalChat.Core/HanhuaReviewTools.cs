using System.Text;

namespace QwenLocalChat.Core;

/// <summary>Choose code separately from the folder that owns the editable copy.</summary>
public static class HanhuaReviewTools
{
    private static readonly string[] LocalRpg = ["one_click_rm.py", "rm_text_review.py", "context_terms.py"];
    public static string? MissingBundledRpgScript => Array.Find(LocalRpg,
        script => !File.Exists(Path.Combine(BundledRoot, "tools", script)));

    public static string BundledRoot => Path.Combine(AppContext.BaseDirectory, "Resources", "hanhua");

    public static string Root(LocalChatSettings settings) => settings.HanhuaApiPack
        ?? Root(settings.HanhuaPackRoot, settings.HanhuaUseBundledEditors);

    internal static string Root(string folder, bool included) => included ? BundledRoot : folder;

    public static bool UsesIncludedTools(LocalChatSettings settings) =>
        string.Equals(Path.TrimEndingDirectorySeparator(Root(settings)), Path.TrimEndingDirectorySeparator(BundledRoot),
            StringComparison.OrdinalIgnoreCase);

    // one_click_rm.work_folder still recognizes a previous layout truncated to 80 Unicode
    // scalar values. Different originals can share that prefix. Never infer ownership from it.
    public static string WorkFolder(string pack, string output)
    {
        pack = Path.GetFullPath(pack);
        var copy = new DirectoryInfo(output);
        var current = Path.Combine(pack, "work", copy.Name);
        if (copy.Name.Length <= 80 || !Same(copy.Parent?.FullName, pack)) return current;
        var stem = string.Concat(copy.Name.EnumerateRunes().Take(80).Select(rune => rune.ToString()));
        if (stem == copy.Name) return current;
        try
        {
            var legacy = Path.Combine(pack, "work", stem);
            if (Path.Exists(current) || !PlainFolder(copy.FullName)
                || !PlainFolder(Path.Combine(pack, "work")) || !PlainFolder(legacy)) return current;
            var owner = Owner(Path.Combine(copy.FullName, "来源.txt"));
            if (owner is null || !Same(Owner(Path.Combine(legacy, "source.txt")), owner)) return current;
            var reports = Path.Combine(pack, "output");
            if (!Path.Exists(reports)) return legacy;
            if (!PlainFolder(reports)) return current;
            foreach (var name in new[] { copy.Name, stem })
            {
                var dir = Path.Combine(reports, name);
                if (!Path.Exists(dir)) continue;
                if (!PlainFolder(dir)) return current;
                var record = Path.Combine(dir, "source.txt");
                if (Path.Exists(record) && !Same(Owner(record), owner)) return current;
            }
            return legacy;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException
            or NotSupportedException) { return current; }
    }

    private static bool PlainFolder(string path) =>
        (File.GetAttributes(path) & (FileAttributes.Directory | FileAttributes.ReparsePoint)) == FileAttributes.Directory;

    private static bool Same(string? a, string b) => a is not null &&
        string.Equals(Path.TrimEndingDirectorySeparator(a), Path.TrimEndingDirectorySeparator(b), StringComparison.OrdinalIgnoreCase);

    private static string? Owner(string record)
    {
        var file = new FileInfo(record);
        if (!file.Exists || file.Attributes.HasFlag(FileAttributes.ReparsePoint)
            || file.Length is 0 or >= 32768) return null;
        var text = File.ReadAllText(record, new UTF8Encoding(false, true)).Trim();
        return text.IndexOfAny(['\r', '\n', '\0']) >= 0 || !Path.IsPathFullyQualified(text)
            ? null : Path.GetFullPath(text);
    }
}
