namespace QwenLocalChat.Core;

/// <summary>Publish a complete translation snapshot even while a viewer briefly reads the previous one.</summary>
internal static class HanhuaStateFile
{
    public static string? Read(string path)
    {
        try
        {
            return Retry(() =>
            {
                using var stream = File.Open(path, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete);
                using var reader = new StreamReader(stream);
                return reader.ReadToEnd();
            });
        }
        catch (Exception error) when (error is FileNotFoundException or DirectoryNotFoundException)
        {
            return null;
        }
    }

    public static void Write(string path, string json)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        var temp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        var owned = false;
        try
        {
            using (var stream = File.Open(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                owned = true;
                using var writer = new StreamWriter(stream);
                writer.Write(json);
            }
            Retry(() =>
            {
                File.Move(temp, path, overwrite: true);
                return true;
            });
            owned = false;
        }
        finally
        {
            if (owned)
            {
                try { File.Delete(temp); }
                catch (Exception error) when (error is IOException or UnauthorizedAccessException) { }
            }
        }
    }

    private static T Retry<T>(Func<T> operation)
    {
        // On Windows a reader that did not share deletion may cause MoveFile to
        // report access denied, not just a sharing violation. Bound the delay
        // to 155 ms. Unrelated I/O failures must reach the caller immediately.
        for (var delay = 5; ; delay *= 2)
        {
            try { return operation(); }
            catch (Exception error) when (delay <= 80 && OperatingSystem.IsWindows()
                && error is IOException or UnauthorizedAccessException
                && (error.HResult & 0xffff) is 5 or 32 or 33)
            {
                Thread.Sleep(delay);
            }
        }
    }
}
