namespace QwenLocalChat.Core;

/// <summary>The installed client has a workspace selection that is currently unavailable.</summary>
public sealed class MissingWorkspaceException(string pointerFile, string recordedPath)
    : DirectoryNotFoundException($"找不到已选的工作区：{recordedPath}")
{
    public SavedWorkspaceLocation Selection { get; } = new(pointerFile, recordedPath);
}

public sealed class SavedWorkspaceLocation(string pointerFile, string recordedPath)
{
    public string RecordedPath { get; } = recordedPath;
    public string InstalledWorkspace => Path.Combine(Path.GetDirectoryName(pointerFile)!, "local-chat");

    public bool TryRelocate(string selectedFolder)
    {
        foreach (var folder in new[] { selectedFolder, Path.Combine(selectedFolder, "local-chat") })
        {
            var data = Path.Combine(folder, "data");
            var parent = Directory.GetParent(folder);
            if (parent is null || !Directory.Exists(Path.Combine(parent.FullName, "runtime"))) continue;
            if (!new[] { "settings.json", "sessions.json", "video-sessions.json", "hanhua-sessions.json" }
                    .Any(name => File.Exists(Path.Combine(data, name)))) continue;
            UpdateSelection(Path.GetFullPath(folder));
            return true;
        }
        return false;
    }

    public void SwitchToInstalledWorkspace() => UpdateSelection(null);

    private void UpdateSelection(string? replacement)
    {
        using var selectionLock = new FileStream(pointerFile + ".lock", FileMode.OpenOrCreate,
            FileAccess.ReadWrite, FileShare.None, 1, FileOptions.DeleteOnClose);
        if (!File.Exists(pointerFile) || !string.Equals(File.ReadAllText(pointerFile).Trim(), RecordedPath, StringComparison.Ordinal))
            throw new IOException("Workspace selection changed. Retry.");

        var key = Guid.NewGuid().ToString("N");
        var backup = $"{pointerFile}.{key}.previous";
        if (replacement is null)
        {
            File.Move(pointerFile, backup);
            return;
        }
        var temporary = $"{pointerFile}.{key}.tmp";
        try
        {
            File.WriteAllText(temporary, replacement + Environment.NewLine);
            File.Replace(temporary, pointerFile, backup);
        }
        finally
        {
            if (File.Exists(temporary)) File.Delete(temporary);
        }
    }
}
