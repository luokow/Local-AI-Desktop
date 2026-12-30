using System.Diagnostics;

namespace QwenLocalChat.Core;

public static class WindowsFileReveal
{
    public static ProcessStartInfo CreateExplorerSelectStartInfo(string filePath)
    {
        if (string.IsNullOrWhiteSpace(filePath) || !Path.IsPathFullyQualified(filePath))
            throw new ArgumentException("目标文件必须使用绝对路径。", nameof(filePath));
        var fullPath = Path.GetFullPath(filePath);
        return new ProcessStartInfo
        {
            FileName = "explorer.exe",
            Arguments = $"/select,\"{fullPath}\"",
            UseShellExecute = true,
        };
    }

    // Explorer's localized drive label may include a prefix. Require every directory
    // component and the drive. A title or a matching path suffix is not sufficient.
    public static bool MatchesFolder(string directory, IReadOnlyList<string> breadcrumbs)
    {
        if (!Path.IsPathFullyQualified(directory)) return false;
        var full = Path.GetFullPath(directory);
        var root = Path.GetPathRoot(full)!;
        if (root.Length != 3 || root[1] != ':') return false;
        var parts = full[root.Length..].Split(Path.DirectorySeparatorChar, StringSplitOptions.RemoveEmptyEntries);
        var index = breadcrumbs.Count - parts.Length - 1;
        if (index < 0) return false;
        var drive = breadcrumbs[index];
        if (!drive.Equals(root[..2], StringComparison.OrdinalIgnoreCase)
            && !drive.EndsWith($"({root[..2]})", StringComparison.OrdinalIgnoreCase)) return false;
        for (int i = 0; i < parts.Length; i++)
            if (!parts[i].Equals(breadcrumbs[index + i + 1], StringComparison.OrdinalIgnoreCase)) return false;
        return true;
    }

    public static bool MatchesDisplayName(string path, string displayName)
    {
        var file = Path.GetFileName(path);
        if (displayName != file && displayName != Path.GetFileNameWithoutExtension(file)) return false;
        // A hidden extension can make "a.png.exe" look like "a.png", or make two
        // siblings share a stem. Only the requested file may have this display name.
        if (!File.Exists(path)) return false;
        foreach (var entry in Directory.EnumerateFileSystemEntries(Path.GetDirectoryName(path)!, displayName + "*"))
        {
            var other = Path.GetFileName(entry);
            if (other == file) continue;
            if (other.Equals(displayName, StringComparison.OrdinalIgnoreCase)
                || Path.GetFileNameWithoutExtension(other).Equals(displayName, StringComparison.OrdinalIgnoreCase))
                return false;
        }
        return true;
    }

    /// <summary>
    /// Open a folder in Explorer. Prefer this while a video job is still writing files.
    /// </summary>
    public static ProcessStartInfo CreateExplorerOpenDirectoryStartInfo(string directoryPath)
    {
        if (string.IsNullOrWhiteSpace(directoryPath) || !Path.IsPathFullyQualified(directoryPath))
            throw new ArgumentException("目录路径必须是绝对路径。", nameof(directoryPath));
        var fullPath = Path.GetFullPath(directoryPath);
        return new ProcessStartInfo
        {
            FileName = "explorer.exe",
            Arguments = $"\"{fullPath}\"",
            UseShellExecute = true,
        };
    }

    /// <summary>
    /// Prefer selecting an existing file; otherwise open its parent or a known output directory.
    /// </summary>
    public static ProcessStartInfo CreateExplorerRevealStartInfo(string? preferredFilePath, string? fallbackDirectory)
    {
        if (!string.IsNullOrWhiteSpace(preferredFilePath)
            && Path.IsPathFullyQualified(preferredFilePath)
            && File.Exists(preferredFilePath))
            return CreateExplorerSelectStartInfo(preferredFilePath);

        if (!string.IsNullOrWhiteSpace(preferredFilePath) && Path.IsPathFullyQualified(preferredFilePath))
        {
            var parent = Path.GetDirectoryName(Path.GetFullPath(preferredFilePath));
            if (!string.IsNullOrWhiteSpace(parent) && Directory.Exists(parent))
                return CreateExplorerOpenDirectoryStartInfo(parent);
        }

        if (!string.IsNullOrWhiteSpace(fallbackDirectory)
            && Path.IsPathFullyQualified(fallbackDirectory)
            && Directory.Exists(fallbackDirectory))
            return CreateExplorerOpenDirectoryStartInfo(fallbackDirectory);

        throw new InvalidOperationException("没有可打开的视频文件或输出目录。");
    }
}
