namespace QwenLocalChat.Core;

public sealed record HistoryLocation(WorkspaceKind Area, string Id, string Path, bool Output);
public sealed record HistoryFile(string Path, long? Bytes, bool Folder, HistoryLocation[] References);
public sealed record HistoryFootprint(HistoryFile[] Files)
{
    public long KnownBytes => Files.Sum(file => file.Bytes ?? 0);

    // Changing the editor's picks does not release inputs of a reusable take,
    // another draft or a storyboard that is waiting for its next shot.
    public static IEnumerable<HistoryLocation> VideoLocations(VideoSession s)
    {
        static IEnumerable<string?> Media(VideoMediaInputs? m) => m is null ? [] :
            new[] {m.FirstFramePath,m.LastFramePath,m.ReferenceImagePath}
                .Concat(m.ReferenceImagePaths ?? []).Concat(m.ReferenceAudioPaths ?? []).Concat(m.ReferenceVideoPaths ?? []);
        static IEnumerable<string?> Board(VideoStoryboardDraft? board) =>
            (board?.Shots ?? []).Select(shot=>shot?.OpeningFrame?.Path);
        static IEnumerable<string?> Film(VideoFilmPlan? film) => film is null ? [] :
            Media(film.Recipe?.Media).Concat(Board(film.Recipe?.Editor?.Storyboard))
                .Concat((film.Scenes ?? []).Select(scene=>scene?.OpeningFrame?.Path));
        static IEnumerable<string?> Job(VideoQueuedJob? job) => job is null ? [] :
            Media(job.Media).Concat(Board((job.ApiOrigin?.Editor ?? job.Origin?.Editor)?.Storyboard)).Concat(Film(job.Film));

        var inputs = new[] {s.FirstFramePath,s.LastFramePath,s.ReferenceImagePath}
            .Concat(s.ReferenceImagePaths).Concat(s.ReferenceAudioPaths).Concat(s.ReferenceVideoPaths)
            .Concat(Board(s.StoryboardDraft))
            .Concat(s.HeldDrafts.SelectMany(d=>Media(d.Media).Concat(Board(d.Editor?.Storyboard))))
            .Concat(Job(s.ApiPending?.Request)).Concat(Job(s.PendingFilm)).Concat(s.DeferredFilms.SelectMany(Job))
            .Concat(s.Versions.SelectMany(v=>Job(v.Request).Concat(Film(v.Edit?.Film))));
        foreach (var input in inputs)
            if (input != null) yield return new(WorkspaceKind.Video,s.Id,input,false);
        foreach (var output in s.Versions.Select(v=>v.OutputPath).Append(s.LastOutputPath))
            if (output != null) yield return new(WorkspaceKind.Video,s.Id,output,true);
    }

    // Index metadata without opening other files. Only inspect the requested
    // record's local paths. A directory or an unreadable reference is not zero.
    public static HistoryFootprint Measure(WorkspaceKind area, string id, IEnumerable<HistoryLocation> references)
    {
        var keys = OperatingSystem.IsWindows() ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal;
        return new(references.Where(r => !string.IsNullOrWhiteSpace(r.Path))
            .GroupBy(r => Normalize(r.Path), keys)
            .Where(g => g.Any(r => r.Area == area && r.Id == id))
            .Select(g =>
            {
                var (length, folder) = Inspect(g.Key);
                return new HistoryFile(g.Key, length, folder, g.DistinctBy(r => (r.Area, r.Id, r.Output)).ToArray());
            }).ToArray());
    }

    private static string Normalize(string path)
    {
        try { return Path.IsPathFullyQualified(path) ? Path.GetFullPath(path) : path; }
        catch (Exception ex) when (ex is ArgumentException or IOException or NotSupportedException) { return path; }
    }

    private static (long? Bytes, bool Directory) Inspect(string path)
    {
        try
        {
            if (!Path.IsPathFullyQualified(path) || path.StartsWith(@"\\",StringComparison.Ordinal)
                || path.StartsWith("//",StringComparison.Ordinal)) return default;
            if (OperatingSystem.IsWindows() && (path.AsSpan(2).Contains(':')
                || new DriveInfo(Path.GetPathRoot(path)!).DriveType is not (DriveType.Fixed or DriveType.Removable))) return default;
            var chain = new Stack<string>();
            for (string? part = path; part != null; part = Path.GetDirectoryName(part)) chain.Push(part);
            foreach (var part in chain)
                if (File.GetAttributes(part).HasFlag(FileAttributes.ReparsePoint)) return default;
            if (Directory.Exists(path)) return (null,true);
            return (new FileInfo(path).Length,false);
        }
        catch (Exception ex) when (ex is ArgumentException or IOException or UnauthorizedAccessException or NotSupportedException)
        { return default; }
    }
}
