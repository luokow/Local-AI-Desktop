using System.Diagnostics;
using System.Security.Cryptography;

namespace QwenLocalChat.Core;

/// <summary>A translated copy can be opened only by an explicit click. Never execute an output script.</summary>
public sealed record HanhuaGameCopy(string Original, string Executable)
{
    public string Folder => Path.GetDirectoryName(Executable)!;
    public string Source => Path.GetDirectoryName(Original)!;

    public static HanhuaGameCopy? Resolve(HanhuaJob? job, string packRoot)
    {
        if (job is not { Kind: HanhuaKind.Game, OutputPath.Length: > 0 } ||
            job.GameReady == false || !(job.Status == HanhuaJobStatus.Succeeded || job.GameReady == true) ||
            !Path.IsPathFullyQualified(job.SourcePath) || !Path.IsPathFullyQualified(job.OutputPath))
            return null;

        try
        {
            var selected = Full(job.SourcePath);
            var copy = Full(job.OutputPath);
            if (!PlainDirectory(copy) || !PlainDirectory(selected) || Same(copy, selected)) return null;

            // The RPG Maker tool owns a direct child of the configured pack and
            // records the actual source (possibly the only game in a chosen folder).
            var marker = Path.Combine(copy, "来源.txt");
            if (Path.IsPathFullyQualified(packRoot) && Same(Path.GetDirectoryName(copy), Full(packRoot))
                && PlainFile(marker) && new FileInfo(marker).Length is > 0 and < 32768)
            {
                var source = File.ReadAllText(marker).Trim();
                if (!Path.IsPathFullyQualified(source)) return null;
                source = Full(source);
                if (!Selected(source, selected) || Same(source, copy) || !PlainDirectory(source)
                    || !RpgData(source) || !RpgData(copy)) return null;
                return Pair(source, copy, "Game.exe");
            }

            // Text adapters only expose a verified sibling on completion. An
            // "already Chinese" inspection returns the original, never a new copy.
            const string suffix = "-简中";
            if (job.Status != HanhuaJobStatus.Succeeded || !copy.EndsWith(suffix, StringComparison.Ordinal)
                || !(PlainFile(Path.Combine(copy, "LocalAI-翻译结果.json"))
                    || PlainFile(Path.Combine(copy, "resources", "app.asar")))) return null;
            var original = copy[..^suffix.Length];
            if (!Selected(original, selected) || !PlainDirectory(original)) return null;
            var programs = Directory.EnumerateFiles(copy, "*.exe").Take(2).ToArray();
            if (programs.Length != 1) return null;
            var name = Path.GetFileName(programs[0]);
            if (!name.EndsWith(".exe", StringComparison.OrdinalIgnoreCase) ||
                new[] { "setup", "install", "unins", "update", "crash", "notification_helper", "卸载", "安装" }
                    .Any(prefix => name.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))) return null;
            return Pair(original, copy, name);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException or NotSupportedException)
        {
            return null;
        }
    }

    private static bool Selected(string actual, string selected) =>
        Same(actual, selected) || Same(Path.GetDirectoryName(actual), selected);

    private static bool RpgData(string root)
    {
        static bool HasSystem(string data) => PlainDirectory(data)
            && PlainFile(Path.Combine(data, "System.json")) && new FileInfo(Path.Combine(data, "System.json")).Length > 1;
        var www = Path.Combine(root, "www");
        return HasSystem(Path.Combine(root, "data")) || PlainDirectory(www) && HasSystem(Path.Combine(www, "data"));
    }

    public bool Covers(string selection)
    {
        if (!Path.IsPathFullyQualified(selection)) return false;
        try
        {
            var requested = Full(selection);
            return Selected(Source, requested) || Same(Folder, requested);
        }
        catch (Exception ex) when (ex is IOException or ArgumentException or NotSupportedException) { return false; }
    }

    private static Process? FindProcess(string name, Func<string, bool> matches)
    {
        Process? found = null;
        foreach (var process in Process.GetProcessesByName(name))
        {
            try
            {
                if (found is null && process.MainModule?.FileName is { } file && matches(Full(file)))
                    found = process;
            }
            catch (Exception ex) when (ex is InvalidOperationException or System.ComponentModel.Win32Exception
                or NotSupportedException or IOException or UnauthorizedAccessException or ArgumentException)
            {
                // The process may have exited or belong to another Windows session.
            }
            finally { if (process != found) process.Dispose(); }
        }
        return found;
    }

    public Process? FindRunning() =>
        FindProcess(Path.GetFileNameWithoutExtension(Executable), path => Same(path, Executable));

    // Re-selecting the original (or a parent directory) in a new session must
    // not let the next translation overwrite a game launched before restart.
    public static bool IsRpgRunning(string selected, string packRoot)
    {
        if (!Path.IsPathFullyQualified(selected) || !Path.IsPathFullyQualified(packRoot)) return false;
        using var active = FindProcess("Game", path =>
        {
            var folder = Path.GetDirectoryName(path)!;
            if (!Same(Path.GetDirectoryName(folder), Full(packRoot))) return false;
            if (Same(folder, Full(selected))) return true;
            var marker = Path.Combine(folder, "来源.txt");
            if (!PlainFile(marker) || new FileInfo(marker).Length is <= 0 or >= 32768) return false;
            var original = File.ReadAllText(marker).Trim();
            return Path.IsPathFullyQualified(original) && Selected(Full(original), Full(selected));
        });
        return active is not null;
    }

    private static HanhuaGameCopy? Pair(string source, string copy, string name)
    {
        var original = Path.Combine(source, name);
        var program = Path.Combine(copy, name);
        return PlainFile(original) && PlainFile(program) ? new(original, program) : null;
    }

    private static string Full(string path) => Path.TrimEndingDirectorySeparator(Path.GetFullPath(path));
    private static bool Same(string? path, string other) => string.Equals(path, other, StringComparison.OrdinalIgnoreCase);
    private static bool PlainDirectory(string path) =>
        Directory.Exists(path) && !File.GetAttributes(path).HasFlag(FileAttributes.ReparsePoint);
    private static bool PlainFile(string path) =>
        File.Exists(path) && !File.GetAttributes(path).HasFlag(FileAttributes.ReparsePoint);

    public ProcessStartInfo VerifiedStart()
    {
        if (!PlainDirectory(Folder) || !PlainDirectory(Source) || !PlainFile(Executable) || !PlainFile(Original))
            throw new IOException("游戏目录或启动文件已改变。");
        using var original = File.OpenRead(Original);
        using var copy = File.OpenRead(Executable);
        if (copy.Length == 0 || original.Length != copy.Length ||
            !SHA256.HashData(original).AsSpan().SequenceEqual(SHA256.HashData(copy)))
            throw new IOException("启动文件与原游戏不符，请打开结果目录核对。");
        return new ProcessStartInfo(Executable) { WorkingDirectory = Folder, UseShellExecute = false };
    }
}
