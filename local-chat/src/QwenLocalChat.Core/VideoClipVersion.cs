namespace QwenLocalChat.Core;

public sealed record VideoDraftText(
    string Text, string? Template = null, string? TemplateTitle = null,
    VideoPromptExtras? Extras = null, string? AssembledOverride = null,
    IReadOnlyDictionary<string, string>? TagSources = null,
    VideoStoryboardDraft? Storyboard = null);

public sealed record VideoTakeOrigin(
    VideoDraftText Editor,
    string? ParentId,
    string ProfileId,
    string? WorkflowSha256,
    IReadOnlyDictionary<string, string> MediaHashes,
    string? GraphSha256 = null,
    bool Recovered = false,
    VideoContinuation? Continuation = null);

public sealed record VideoContinuation(string FramePath, string Sha256, double FrameSeconds, int FrameIndex);

/// <summary>A finished take belongs to one session. An older file may have no trustworthy recipe.</summary>
public sealed record VideoClipVersion(
    string Id,
    string OutputPath,
    DateTimeOffset CreatedAt = default,
    string? OutputSha256 = null,
    string? PromptId = null,
    VideoQueuedJob? Request = null,
    VideoClipEdit? Edit = null);

// A local export is not a generation request. Coordinates count pixels removed from each edge.
public sealed record VideoClipChanges(bool Mute = false, double StartSeconds = 0, double? EndSeconds = null,
    int Left = 0, int Top = 0, int Right = 0, int Bottom = 0, double Speed = 1,
    bool Stabilize = false, string? ReplacementAudioPath = null)
{
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingDefault)]
    public bool MotionRepair { get; init; }
    [System.Text.Json.Serialization.JsonIgnore]
    public bool Cropped => Left != 0 || Top != 0 || Right != 0 || Bottom != 0;
    [System.Text.Json.Serialization.JsonIgnore]
    public bool Trimmed => StartSeconds != 0 || EndSeconds.HasValue;
    [System.Text.Json.Serialization.JsonIgnore]
    public bool Retimed => Math.Abs(Speed - 1) > 0.000001;
    [System.Text.Json.Serialization.JsonIgnore]
    public bool ReplacesAudio => !string.IsNullOrWhiteSpace(ReplacementAudioPath);
}

public sealed record VideoClipEdit(string ParentId, VideoClipChanges Changes,
    int Width, int Height, double DurationSeconds, bool HasAudio, VideoFilmPlan? Film = null);

public sealed partial class VideoSession
{
    private readonly List<VideoClipVersion> _versions = [];
    public IReadOnlyList<VideoClipVersion> Versions => _versions;
    public string? SelectedVersionId { get; private set; }
    public VideoClipVersion? SelectedVersion => _versions.Find(v => v.Id == SelectedVersionId);

    internal void LoadVersions(IEnumerable<VideoClipVersion>? versions, string? selectedId)
    {
        _versions.Clear();
        var ids = new HashSet<string>(StringComparer.Ordinal);
        foreach (var item in versions ?? [])
        {
            if (item is null || string.IsNullOrWhiteSpace(item.Id) || string.IsNullOrWhiteSpace(item.OutputPath)
                || !ids.Add(item.Id)) continue;
            _versions.Add(item);
        }

        // A pre-version session's draft, seed and last attempted prompt can belong to a later retry.
        // Preserve only the known file. Never turn mutable editor fields into generation evidence.
        var selected = _versions.Find(v => v.Id == selectedId)
            ?? _versions.LastOrDefault(v => string.Equals(v.OutputPath, LastOutputPath, StringComparison.OrdinalIgnoreCase));
        if (selected is null && !string.IsNullOrWhiteSpace(LastOutputPath))
        {
            selected = new("legacy-" + Id, LastOutputPath);
            _versions.Add(selected);
        }
        selected ??= _versions.LastOrDefault();
        SelectedVersionId = selected?.Id;
        LastOutputPath = selected?.OutputPath;
    }

    public string? DraftSourceId { get; internal set; }
    public VideoContinuation? DraftContinuation { get; internal set; }
    public VideoDraftState? PreviousDraft { get; internal set; }
    public VideoQueuedJob? PendingFilm { get; internal set; }
    public List<VideoQueuedJob> DeferredFilms { get; internal set; } = [];

    public void RememberFilm(VideoQueuedJob job)
    {
        if (job.SessionId != Id || job.Film is not { Id.Length: > 0 } next) throw new ArgumentException("Invalid film.");
        DeferredFilms.RemoveAll(item=>item.Film?.Id==next.Id);
        if (PendingFilm is { Film: { } other } current && other.Id!=next.Id) DeferredFilms.Add(current);
        PendingFilm = job;
    }

    public void ForgetFilm(string filmId)
    {
        DeferredFilms.RemoveAll(item=>item.Film?.Id==filmId);
        if (PendingFilm?.Film?.Id!=filmId) return;
        PendingFilm = DeferredFilms.LastOrDefault();
        if (PendingFilm!=null) DeferredFilms.RemoveAt(DeferredFilms.Count-1);
    }

    public VideoClipVersion? PreviousVersion(VideoClipVersion version)
    {
        int index = _versions.IndexOf(version);
        if (index <= 0) return null;
        if (version.Edit is { Changes.MotionRepair: true } repair)
            return _versions.Take(index).LastOrDefault(v=>v.Id==repair.ParentId);
        if (version.Edit?.Film is { } film)
        {
            if (film.ParentId is { } parent)
            {
                var prior = _versions.FindLastIndex(index-1,index,v=>v.Id==parent);
                if (prior >= 0) return _versions[prior];
            }
            if (film.Recipe != null)
            {
                var inputs = film.Scenes.Select(s=>s.ClipId).ToHashSet();
                return _versions.Take(index).LastOrDefault(v=>!inputs.Contains(v.Id));
            }
        }
        return _versions[index-1];
    }

    public VideoFilmPlan? OriginalFilm(VideoClipVersion version)
    {
        var index = _versions.IndexOf(version);
        while (index >= 0 && _versions[index].Edit is { } edit)
        {
            if (edit.Film is { Recipe: not null, Scenes.Length: > 0 } plan) return plan;
            // A manually joined timeline has no single original script. A prefix extension
            // continues the selected version, never the last generated tail shot.
            if (edit.Film is { Scenes.Length: > 1, Original.Length: 0 }) return null;
            var parent = edit.Film?.ParentId ?? edit.ParentId;
            index = index == 0 ? -1 : _versions.FindLastIndex(index-1,index,v=>v.Id==parent);
        }
        return null;
    }

    public bool ReuseFilm(string id, string? revision = null)
    {
        var version = _versions.Find(v=>v.Id==id);
        if (version == null || OriginalFilm(version) is not { Recipe: { } recipe } plan) return false;
        var first = _versions.Find(v=>v.Id==plan.Scenes[0].ClipId);
        if (first?.Request is not { Settings: { RandomSeed:false } settings } job || job.SessionId!=Id) return false;
        var editor = recipe.Editor;
        if (!string.IsNullOrWhiteSpace(revision)) editor = editor with { Text=VideoShotRevision.Apply(editor.Text,revision) };
        var parameters = ParametersFrom(settings) with { AutomaticDuration=recipe.AutomaticDuration, QualityMode=VideoQuality.Manual };
        PreviousDraft = CurrentDraft();
        ApplyDraft(new(editor,recipe.Media.ActiveInputs(),parameters,id));
        return true;
    }

    public VideoDraftText EditorText() => new(DraftPrompt, DraftTemplate, DraftTemplateTitle,
        new(ExtraAction, ExtraSound, ExtraMusic, ExtraIdentity), AssembledOverride,
        PromptTagSources is null ? null : new Dictionary<string, string>(PromptTagSources), StoryboardDraft);

    private VideoDraftState CurrentDraft() => new(EditorText(),
        new VideoMediaInputs(VideoMediaCapabilities.ParseMode(ConditioningMode) ?? VideoConditioningMode.Text,
            FirstFramePath, LastFramePath, ReferenceImagePath, ReferenceImagePaths: ReferenceImagePaths.ToArray(),
            ReferenceVideoPaths: ReferenceVideoPaths.ToArray(), ReferenceAudioPaths: ReferenceAudioPaths.ToArray()),
        JobOverrides, DraftSourceId, DraftContinuation);

    private void ApplyDraft(VideoDraftState draft)
    {
        var text = draft.Editor;
        var media = draft.Media;
        DraftPrompt = text.Text;
        DraftTemplate = text.Template;
        DraftTemplateTitle = text.TemplateTitle;
        ExtraAction = text.Extras?.Action ?? "";
        ExtraSound = text.Extras?.Sound ?? "";
        ExtraMusic = text.Extras?.Music ?? "";
        ExtraIdentity = text.Extras?.Identity ?? "";
        AssembledOverride = text.AssembledOverride;
        PromptTagSources = text.TagSources is null ? null : new(text.TagSources, StringComparer.Ordinal);
        StoryboardDraft = text.Storyboard;
        ConditioningMode = VideoMediaCapabilities.ToId(media.Mode);
        FirstFramePath = media.FirstFramePath;
        LastFramePath = media.LastFramePath;
        ReferenceImagePaths = [.. media.ResolvedReferenceImages()];
        ReferenceImagePath = ReferenceImagePaths.FirstOrDefault();
        ReferenceVideoPaths = [.. media.ResolvedReferenceVideos()];
        ReferenceAudioPaths = [.. media.ResolvedReferenceAudios()];
        JobOverrides = draft.Parameters;
        DraftSourceId = draft.SourceId;
        DraftContinuation = draft.Continuation;
        LastError = null;
        LastStatus = null;
        UpdatedAt = DateTimeOffset.Now;
    }

    public VideoClipVersion? RecordEdit(VideoClipVersion parent, string output, string digest, VideoClipEdit edit, bool select = true)
    {
        if ((select ? SelectedVersion != parent : !_versions.Contains(parent)) || edit.ParentId != parent.Id || string.IsNullOrWhiteSpace(output)
            || string.IsNullOrWhiteSpace(digest) || edit.Width <= 0 || edit.Height <= 0 || !(edit.DurationSeconds > 0)
            || _versions.Any(v => string.Equals(v.OutputPath, output, StringComparison.OrdinalIgnoreCase)))
            return null;
        var next = new VideoClipVersion(Guid.NewGuid().ToString("N"), output, DateTimeOffset.Now, digest, Edit: edit);
        _versions.Add(next);
        if (select) SelectVersion(next.Id);
        return next;
    }

    // A local cut has its own media, but no invented generation. Follow only earlier versions.
    public VideoClipVersion? GenerationFor(VideoClipVersion version)
    {
        var index = _versions.IndexOf(version);
        while (index >= 0 && _versions[index].Edit is { } edit)
            index = index == 0 ? -1 : _versions.FindLastIndex(index - 1, index, v => v.Id == edit.ParentId);
        return index < 0 ? null : _versions[index];
    }

    public bool ContinueFrom(VideoClipVersion parent, VideoContinuation basis)
    {
        if (SelectedVersion != parent || string.IsNullOrWhiteSpace(basis.FramePath)
            || string.IsNullOrWhiteSpace(basis.Sha256) || basis.FrameIndex < 0 || !(basis.FrameSeconds >= 0))
            return false;
        var settings = GenerationFor(parent)?.Request?.Settings;
        PreviousDraft = CurrentDraft();
        ApplyDraft(new(new(""), new VideoMediaInputs(VideoConditioningMode.FirstFrame, FirstFramePath: basis.FramePath),
            settings is null ? JobOverrides : ParametersFrom(settings), parent.Id, basis));
        return true;
    }

    private static VideoGenerationOverrides ParametersFrom(VideoGenerationSettings settings) => new()
    {
        Width = settings.Width, Height = settings.Height, DurationSeconds = settings.DurationSeconds,
        Steps = settings.Steps, Seed = settings.Seed, RandomSeed = settings.RandomSeed,
        LoraEnabled = settings.LoraEnabled, LoraStrength = settings.LoraStrength, LoraFileName = settings.LoraFileName, Workflow = settings.Workflow,
    };

    public bool ReuseVersion(string id)
    {
        var version = _versions.Find(v => v.Id == id);
        if (version?.Request is not { Origin.Editor: { } text, Media: { } media, Settings: { RandomSeed: false } settings } job
            || job.SessionId != Id || string.IsNullOrWhiteSpace(job.Prompt)) return false;
        // Only active inputs were submitted. Hidden picks belong to the prior draft.
        PreviousDraft = CurrentDraft();
        ApplyDraft(new(text, media.ActiveInputs(), ParametersFrom(settings), id));
        return true;
    }

    public bool RestoreDraft()
    {
        if (PreviousDraft is not { } previous) return false;
        PreviousDraft = CurrentDraft();
        ApplyDraft(previous);
        return true;
    }

    public bool SelectVersion(string id)
    {
        var version = _versions.Find(v => v.Id == id);
        if (version is null) return false;
        SelectedVersionId = id;
        LastOutputPath = version.OutputPath;
        UpdatedAt = DateTimeOffset.Now;
        return true;
    }

    public VideoClipVersion RecordOutput(VideoQueuedJob job, string promptId, string outputPath, string outputSha256)
    {
        if (job.SessionId != Id || string.IsNullOrWhiteSpace(promptId) || string.IsNullOrWhiteSpace(outputPath)
            || string.IsNullOrWhiteSpace(outputSha256))
            throw new ArgumentException("Invalid video version binding.");
        // A successful history entry may be seen again after a restart before the runtime file clears.
        var found = _versions.Find(v => v.PromptId == promptId);
        if (found is not null) return found;
        if (_versions.Count == 0 && !string.IsNullOrWhiteSpace(LastOutputPath))
            LoadVersions(null, null);
        var media = job.Media.ActiveInputs();
        var frozen = job with
        {
            Film = null,
            FilmIndex = -1,
            Media = media with
            {
                ReferenceImagePaths = media.ReferenceImagePaths?.ToArray(),
                ReferenceVideoPaths = media.ReferenceVideoPaths?.ToArray(),
                ReferenceAudioPaths = media.ReferenceAudioPaths?.ToArray(),
            },
            Origin = job.Origin is { } origin ? origin with
            {
                Editor = origin.Editor with { TagSources = origin.Editor.TagSources?.ToDictionary() },
                MediaHashes = new Dictionary<string, string>(origin.MediaHashes, StringComparer.OrdinalIgnoreCase),
            } : null,
        };
        var version = new VideoClipVersion(Guid.NewGuid().ToString("N"), outputPath,
            DateTimeOffset.Now, outputSha256, promptId, frozen);
        _versions.Add(version);
        SelectVersion(version.Id);
        return version;
    }

    public VideoClipVersion? AttachRecoveredRequest(string id, string digest, VideoQueuedJob request)
    {
        if (SelectedVersion is not { } original || original.Request?.Origin is not null || original.Id != id || request.SessionId != Id
            || request.Origin?.Recovered != true || (original.OutputSha256 is not null
            && !string.Equals(original.OutputSha256, digest, StringComparison.OrdinalIgnoreCase))) return null;
        var recovered = original with { OutputSha256 = digest, Request = request };
        _versions[_versions.IndexOf(original)] = recovered;
        return recovered;
    }

    public bool RebindSelected(string expectedId, string expectedPath, string replacement, string sha256)
    {
        if (SelectedVersion is not { } version || version.Id != expectedId || version.OutputPath != expectedPath
            || !string.Equals(LastOutputPath, expectedPath, StringComparison.Ordinal)
            || (version.OutputSha256 is not null && !string.Equals(version.OutputSha256, sha256,
                StringComparison.OrdinalIgnoreCase))) return false;
        _versions[_versions.IndexOf(version)] = version with { OutputPath = replacement, OutputSha256 = sha256 };
        return SelectVersion(expectedId);
    }
}

public sealed record VideoDraftState(VideoDraftText Editor, VideoMediaInputs Media,
    VideoGenerationOverrides? Parameters, string? SourceId, VideoContinuation? Continuation = null);

public static class VideoVersionFiles
{
    public static async Task<string> DigestAsync(string path, CancellationToken token = default)
    {
        await using var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read,
            128 * 1024, FileOptions.Asynchronous | FileOptions.SequentialScan);
        return Convert.ToHexStringLower(await System.Security.Cryptography.SHA256.HashDataAsync(file, token)
            .ConfigureAwait(false));
    }

    public static async Task<Dictionary<string, string>> InputsAsync(VideoMediaInputs media, CancellationToken token = default)
    {
        var active = media.ActiveInputs();
        var paths = new[] { active.FirstFramePath, active.LastFramePath }
            .Concat(active.ResolvedReferenceImages()).Concat(active.ResolvedReferenceVideos())
            .Concat(active.ResolvedReferenceAudios());
        var hashes = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        foreach (var path in paths)
        {
            if (string.IsNullOrWhiteSpace(path) || hashes.ContainsKey(path)) continue;
            hashes[path] = await DigestAsync(path, token).ConfigureAwait(false);
        }
        return hashes;
    }

    public static string? ChangedInput(IReadOnlyDictionary<string, string> original,
        IReadOnlyDictionary<string, string> current)
    {
        foreach (var (path, hash) in current)
        {
            if (!original.TryGetValue(path, out var expected))
                expected = original.FirstOrDefault(x => string.Equals(x.Key, path, StringComparison.OrdinalIgnoreCase)).Value;
            if (expected is not null && !string.Equals(hash, expected, StringComparison.OrdinalIgnoreCase))
                return path;
        }
        return null;
    }
}
