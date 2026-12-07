namespace QwenLocalChat.Core;

public static class HanhuaImageFiles
{
    public static bool IsSingleImage(string path)
        => HanhuaCatchUp.ImageSuffixes.Contains(Path.GetExtension(path)) && !Directory.Exists(path);

    public static bool SourceExists(HanhuaKind kind, string path)
        => Directory.Exists(path) || kind == HanhuaKind.Image && IsSingleImage(path) && File.Exists(path);

    // Existing tool packs take a folder. Give them just the selected page, while the
    // session and job retain the user's original path for history and catch-up.
    public static string PrepareOcrInput(string source, string work)
    {
        if (!IsSingleImage(source)) return source;
        var folder = Directory.CreateDirectory(Path.Combine(work, "selected_image")).FullName;
        File.Copy(source, Path.Combine(folder, Path.GetFileName(source)), overwrite: true);
        return folder;
    }

    public static string? FindResult(string source, string? output)
    {
        if (string.IsNullOrWhiteSpace(output) || !Directory.Exists(output)) return null;
        var images = Directory.EnumerateFiles(output)
            .Where(file => HanhuaCatchUp.ImageSuffixes.Contains(Path.GetExtension(file)));
        if (IsSingleImage(source))
            images = images.Where(file => string.Equals(Path.GetFileNameWithoutExtension(file),
                Path.GetFileNameWithoutExtension(source), StringComparison.OrdinalIgnoreCase));
        return images.OrderByDescending(File.GetLastWriteTimeUtc).FirstOrDefault();
    }

    public static void SaveCopy(string rendered, string destination)
    {
        if (string.Equals(Path.GetFullPath(rendered), Path.GetFullPath(destination), StringComparison.OrdinalIgnoreCase)) return;
        var folder = Path.GetDirectoryName(Path.GetFullPath(destination))!;
        var temporary = Path.Combine(folder, $".{Guid.NewGuid():N}.tmp");
        try
        {
            using (var input = File.OpenRead(rendered))
            using (var output = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                input.CopyTo(output);
            File.Move(temporary, destination, overwrite: true);
        }
        finally
        {
            File.Delete(temporary);
        }
    }
}
