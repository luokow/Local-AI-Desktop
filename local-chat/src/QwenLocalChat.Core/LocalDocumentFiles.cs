using System.Security.Cryptography;

namespace QwenLocalChat.Core;

internal static class LocalDocumentFiles
{
    internal static string Hash(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes));

    internal static string CheckPath(string path, bool directory = false)
    {
        if (!Path.IsPathFullyQualified(path)) throw new IOException();
        var full = Path.GetFullPath(path);
        var root = Path.GetPathRoot(full) ?? throw new IOException();
        if (OperatingSystem.IsWindows() && (root.Length != 3 || !char.IsAsciiLetter(root[0])
            || full.AsSpan(root.Length).Contains(':') || new DriveInfo(root).DriveType is not (DriveType.Fixed or DriveType.Removable)))
            throw new IOException();
        var here = root;
        var attrs = File.GetAttributes(root);
        foreach (var part in full[root.Length..].Split(Path.DirectorySeparatorChar, StringSplitOptions.RemoveEmptyEntries))
        {
            here = Path.Combine(here,part);
            attrs = File.GetAttributes(here);
            if ((attrs & (FileAttributes.ReparsePoint | FileAttributes.Device | FileAttributes.Offline)) != 0)
                throw new IOException();
        }
        if (attrs.HasFlag(FileAttributes.Directory) != directory) throw new IOException();
        return full;
    }

    internal static string? SelectionVersion(string path)
    {
        var dir = Path.GetDirectoryName(path);
        if (dir is null || Path.GetFileName(dir).Length != 64) return null;
        var parent = Path.GetDirectoryName(dir);
        if (!string.Equals(Path.GetFileName(parent),"selections",StringComparison.OrdinalIgnoreCase)
            || !string.Equals(Path.GetFileName(Path.GetDirectoryName(parent)),"document-library",StringComparison.OrdinalIgnoreCase)) return null;
        return Path.GetFileName(dir);
    }

    internal static byte[] Read(string path, int limit)
    {
        using var stream = File.Open(CheckPath(path),FileMode.Open,FileAccess.Read,FileShare.Read);
        CheckPath(path);
        if (stream.Length > limit) throw new InvalidDataException();
        var bytes = new byte[checked((int)stream.Length)];
        stream.ReadExactly(bytes);
        return bytes;
    }
}
