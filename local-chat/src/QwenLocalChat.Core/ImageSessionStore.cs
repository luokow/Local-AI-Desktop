using System.Text.Json;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

[JsonConverter(typeof(JsonStringEnumConverter<ImageState>))]
public enum ImageState { Draft, Running, Completed, Cancelled, Interrupted, Failed }

/// <summary>Parameters submitted with one image request. A completed task retains this exact snapshot.</summary>
public sealed record ImageGenerationSettings(int Width = 1024, int Height = 1024,
    int Steps = 4, double Cfg = 1, int Seed = -1)
{
    public const int MinimumDimension = 256;
    public const int MaximumDimension = 2048;
    public const int DimensionMultiple = 16;
    public const int MaximumPixels = 1_572_864;
    public const int MinimumSteps = 1;
    public const int MaximumSteps = 50;
    public const double MinimumCfg = 1;
    public const double MaximumCfg = 20;
    public const int DefaultDimension = 1024;
    public const int DefaultSteps = 4;
    public const double DefaultCfg = 1;
    public const int DefaultSeed = -1;

    [JsonIgnore]
    public bool IsValid => Width is >= MinimumDimension and <= MaximumDimension && Width % DimensionMultiple == 0
        && Height is >= MinimumDimension and <= MaximumDimension && Height % DimensionMultiple == 0
        && (long)Width * Height <= MaximumPixels && Steps is >= MinimumSteps and <= MaximumSteps
        && double.IsFinite(Cfg) && Cfg is >= MinimumCfg and <= MaximumCfg
        && Seed is DefaultSeed or >= 0 and <= int.MaxValue;

    [JsonIgnore]
    public string Adapter => Steps == 4 ? "turbo4" : Steps == 8 ? "turbo8" : "none";
}

// The selected target keeps the legacy flat fields. Only park parameters, never
// a second copy of prompts, image materials, results or connection details.
public sealed record ImageTargetParameters(ImageGenerationSettings Settings, bool LocalSettings, int Count = 1);

public sealed class ImageSession
{
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? ApiScopeId { get; set; }
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? ApiReceipt { get; set; }
    public required string Id { get; init; }
    public string Draft { get; set; } = "";
    public string Prompt { get; set; } = "";
    public ImageState State { get; set; }
    public ImageResult? Result { get; set; }
    public ImageLocalSource? Local { get; set; }
    [JsonIgnore] public string? PictureHash => Local?.Sha256 ?? Result?.Sha256;
    // An interrupted job may leave a readable image without a completion receipt.
    // Remember the bytes first displayed, without upgrading the task to Completed.
    public string? PreviewSha256 { get; set; }
    public string? Error { get; set; }
    public DateTimeOffset UpdatedAt { get; set; } = DateTimeOffset.UtcNow;
    public ImageGenerationSettings Settings { get; set; } = new();
    private ImageGenerationSettings? _draftSettings;
    public ImageGenerationSettings DraftSettings { get => _draftSettings ??= new(); set => _draftSettings = value; }
    // Count belongs to the next submission only. The runtime still gets one
    // request, seed, receipt and PNG per record.
    public int DraftCount { get; set; } = 1;
    public bool LocalSettings { get; set; }
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public ImageTargetParameters? InactiveParameters { get; set; }

    public void SelectTarget(string? scope)
    {
        if ((ApiScopeId == null) != (scope == null))
        {
            // Never take a local batch count into the first potentially billed request.
            var next = InactiveParameters ?? new ImageTargetParameters(DraftSettings, LocalSettings);
            InactiveParameters = new(DraftSettings, LocalSettings, DraftCount);
            (DraftSettings, LocalSettings, DraftCount) = (next.Settings, next.LocalSettings, next.Count);
        }
        ApiScopeId = scope;
    }

    public string? BatchId { get; set; }
    public int BatchIndex { get; set; } = 1;
    public int BatchSize { get; set; } = 1;
    public string? SeriesId { get; set; }
    public string? FrameId { get; set; }
    [JsonIgnore] public string Frame => FrameId ?? BatchId ?? Id;
    [JsonIgnore] public string Series => SeriesId ?? Frame;
    public ImageMaterial[]? Continuity { get; set; }
    [JsonIgnore] public ImageMaterial[] NextMaterials => Continuity ?? Plan.Carry;
    public Dictionary<string, ImageBox> Subjects { get; init; } = [];
    public string? ParentId { get; set; }
    public ChatReference? ChatSource { get; set; }
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)]
    public bool FromWorkspace { get; set; }
    private ImagePlan? _plan, _draftPlan;
    public ImagePlan Plan { get => _plan ??= new(); set => _plan = value ?? throw new InvalidDataException(); }
    public ImagePlan DraftPlan { get => _draftPlan ??= new(); set => _draftPlan = value ?? throw new InvalidDataException(); }
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public ImagePlan? PreviousMaterials { get; set; }
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? SubmittedDescription { get; set; }

    // Run before reading the lazy defaults. An explicitly empty plan means
    // the author removed the original, even when it is still on disk.
    internal void RestoreMissingDraftFields(ImageGenerationSettings preferences)
    {
        if (InactiveParameters is { } other && (other.Settings is not { IsValid: true }
            || other.Count is < 1 or > ImageWorkspace.MaximumBatchSize))
            InactiveParameters = null;
        _draftSettings ??= State == ImageState.Draft ? preferences :
            Settings.IsValid ? Settings : ImageLocalSource.WorkingSize(Settings.Width, Settings.Height);
        if (Local == null) return;
        _plan ??= new() { Canvas = new(Id, Local.Sha256) };
        _draftPlan ??= _plan;
    }

    public void ApplyMaterials(ImagePlan next)
    {
        if (State == ImageState.Running) throw new InvalidOperationException();
        var prior = DraftPlan;
        if (!prior.Materials.SequenceEqual(next.Materials) ||
            (prior.Following == null) != (next.Following == null) || !prior.Carry.SequenceEqual(next.Carry))
        {
            // Retain only the positions implicitly removed with a character. A later
            // undo must not reset the camera or edits to anyone who stayed selected.
            var lost = prior.Direction?.Positions.Where(p=>prior.Materials.Any(m=>m.Id==p.Id && m.Kind==MaterialKind.Person)
                && !next.Materials.Any(m=>m.Id==p.Id)).ToArray();
            PreviousMaterials = new() { Materials = prior.Materials, Following = prior.Following,
                Direction = lost is { Length: > 0 } ? new("","","","","",lost) : null };
        }
        DraftPlan = next;
    }

    [JsonIgnore] public string Title => ConversationSession.ShortTitle(State == ImageState.Draft ? Draft : Prompt, 36);
}

public sealed partial class ImageWorkspace
{
    public List<ImageMaterial> Library { get; init; } = [];
    public const int MaximumBatchSize = 4;
    public List<ImageSession> Sessions { get; init; } = [];
    public string ActiveId { get; set; } = "";
    public ImageGenerationSettings Preferences { get; set; } = new();
    [JsonIgnore] public ImageSession Active => Sessions.First(s => s.Id == ActiveId);

    public bool Select(string id)
    {
        if (Sessions.All(s => s.Id != id)) return false;
        ActiveId = id;
        return true;
    }

    public ImageSession NewDraft()
    {
        // An empty draft can only stand in for a new task when it carries the
        // current defaults.  A blank draft with an older parameter set is a
        // separate, user-editable task and must remain available in history.
        var draft = ReusableDraft(Preferences);
        if (draft == null)
        {
            draft = new() { Id = Guid.NewGuid().ToString("N"), DraftSettings = Preferences };
            Sessions.Insert(0, draft);
        }
        ActiveId = draft.Id;
        return draft;
    }

    private ImageSession? ReusableDraft(ImageGenerationSettings settings) =>
        Sessions.FirstOrDefault(s => s.State == ImageState.Draft && s.ApiScopeId == null && s.InactiveParameters == null
            && s.DraftCount == 1 && !s.LocalSettings
            && s.ParentId == null && s.ChatSource == null && !s.FromWorkspace && !s.DraftPlan.HasContent && s.PreviousMaterials == null
            && string.IsNullOrWhiteSpace(s.Draft) && s.DraftSettings == settings);

    public ImageSession FromChat(ChatReference source, string text)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(text);
        if (!source.ValidSnapshot()) throw new InvalidDataException();
        var draft = new ImageSession
        {
            Id = Guid.NewGuid().ToString("N"), Draft = text, DraftSettings = Preferences, ChatSource = source
        };
        Sessions.Insert(0, draft);
        ActiveId = draft.Id;
        return draft;
    }

    public ImageSession Fork(ImageSession original, bool reuseSeed)
    {
        if (!Sessions.Contains(original) || original.State is ImageState.Draft or ImageState.Running)
            throw new InvalidOperationException();
        var seed = reuseSeed ? original.Result?.Seed ?? original.Settings.Seed : -1;
        var draft = new ImageSession
        {
            Id = Guid.NewGuid().ToString("N"), ParentId = original.Id, Draft = original.Prompt,
            DraftPlan = original.Plan, DraftSettings = (original.Settings.IsValid ? original.Settings : original.DraftSettings) with { Seed = seed }, LocalSettings = true, ChatSource = original.ChatSource
        };
        Sessions.Insert(0, draft);
        ActiveId = draft.Id;
        return draft;
    }

    // Editing the defaults does not rebind a parked draft, even if its text is blank.
    public void ApplyNewDraftDefaults(ImageGenerationSettings settings)
    {
        if (!settings.IsValid) throw new ArgumentOutOfRangeException(nameof(settings));
        Preferences = settings;
    }

    // Only an explicit settings confirmation may change the next blank draft.
    // Submitting an older image or an already parked draft uses its own canvas.
    public void ApplyParameters(ImageGenerationSettings settings, int count, bool remember)
    {
        if (!settings.IsValid) throw new ArgumentOutOfRangeException(nameof(settings));
        if (count is < 1 or > MaximumBatchSize) throw new ArgumentOutOfRangeException(nameof(count));
        var task = Active;
        if (task.State == ImageState.Running) throw new InvalidOperationException();
        task.DraftSettings = settings;
        task.DraftCount = count;
        task.LocalSettings = !remember;
        if (remember) Preferences = settings;
    }

    public ImageSession Begin(string prompt)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(prompt);
        if (Sessions.Any(s => s.State == ImageState.Running)) throw new InvalidOperationException();
        // Editing the next prompt may never replace an already submitted task or its file.
        var previous = Active;
        var submittedSettings = previous.DraftSettings;
        var prepared = previous.DraftPlan.Prepare(prompt);
        if (!submittedSettings.IsValid || previous.DraftCount is < 1 or > MaximumBatchSize)
            throw new InvalidOperationException("Invalid image settings.");
        var task = previous.State == ImageState.Draft ? previous : null;
        if (task == null)
        {
            task = new()
            {
                Id = Guid.NewGuid().ToString("N"), DraftSettings = submittedSettings,
                InactiveParameters = previous.InactiveParameters is { } parked ? parked with { Count = 1 } : null
            };
            Sessions.Insert(0, task);
        }
        ActiveId = task.Id;
        task.FrameId = previous.Frame;
        task.SeriesId = previous.Series;
        task.ApiScopeId = previous.ApiScopeId;
        task.Plan = task.DraftPlan = previous.DraftPlan;
        task.SubmittedDescription = prepared.Prompt == prompt ? null : prepared.Prompt;
        task.BatchSize = previous.DraftCount;
        task.LocalSettings = previous.LocalSettings;
        task.BatchId = task.BatchSize > 1 ? task.Id : null;
        previous.DraftCount = 1;
        if (previous != task)
        {
            task.ParentId = previous.Id;
            task.ChatSource = previous.ChatSource;
            previous.Draft = previous.Local == null ? previous.Prompt : "";
            previous.DraftPlan = previous.Plan;
            if (previous.Settings.IsValid) previous.DraftSettings = previous.Settings;
        }
        task.Prompt = task.Draft = prompt;
        task.Settings = submittedSettings;
        task.DraftSettings = task.Settings;
        task.UpdatedAt = DateTimeOffset.UtcNow;
        task.State = ImageState.Running;
        return task;
    }

    // A rejected history write is not a failed generation. Nothing has started,
    // so leave the exact editor (including its next submission) in place.
    public ImageSession? BeginAndSave(string prompt, Func<bool> save)
    {
        var source = Active;
        var draft = (source.Draft, source.DraftSettings, source.DraftPlan, source.DraftCount);
        var original = (source.FrameId, source.SeriesId, source.Plan, source.SubmittedDescription,
            source.BatchId, source.BatchSize, source.Prompt, source.Settings, source.UpdatedAt, source.State);
        var task = Begin(prompt);
        return SaveStart(task, source.Id, save, () =>
        {
            (source.Draft, source.DraftSettings, source.DraftPlan, source.DraftCount) = draft;
            if (task == source)
                (source.FrameId, source.SeriesId, source.Plan, source.SubmittedDescription,
                    source.BatchId, source.BatchSize, source.Prompt, source.Settings, source.UpdatedAt, source.State) = original;
        });
    }

    public ImageSession? BeginNextAndSave(ImageSession previous, Func<bool> save)
    {
        var active = ActiveId;
        return BeginNext(previous) is { } next ? SaveStart(next, active, save) : null;
    }

    private ImageSession? SaveStart(ImageSession task, string active, Func<bool> save, Action? restore = null)
    {
        var saved = false;
        try
        {
            saved = save();
            return saved ? task : null;
        }
        finally
        {
            if (!saved)
            {
                if (task.Id != active) Sessions.Remove(task);
                ActiveId = active;
                restore?.Invoke();
            }
        }
    }

    // Only the live caller can advance a batch, after verifying the last file.
    // Loading a workspace never schedules work. A user may be in another draft.
    public ImageSession? BeginNext(ImageSession previous)
    {
        if (!Sessions.Contains(previous) || previous.State != ImageState.Completed || previous.BatchId == null
            || previous.BatchIndex >= previous.BatchSize || Sessions.Any(s => s.State == ImageState.Running ||
                s.BatchId == previous.BatchId && s.BatchIndex > previous.BatchIndex))
            return null;
        var seed = previous.Settings.Seed;
        var settings = previous.Settings with { Seed = seed == int.MaxValue ? 0 : seed < 0 ? -1 : seed + 1 };
        var next = new ImageSession
        {
            Id = Guid.NewGuid().ToString("N"), ParentId = previous.ParentId,
            ApiScopeId = previous.ApiScopeId,
            InactiveParameters = previous.InactiveParameters is { } parked ? parked with { Count = 1 } : null,
            BatchId = previous.BatchId, BatchSize = previous.BatchSize, BatchIndex = previous.BatchIndex + 1,
            State = ImageState.Running, Prompt = previous.Prompt, Draft = previous.Prompt,
            SeriesId = previous.Series, FrameId = previous.Frame,
            Plan = previous.Plan, DraftPlan = previous.Plan, SubmittedDescription = previous.SubmittedDescription,
            Settings = settings, DraftSettings = settings, LocalSettings = true, ChatSource = previous.ChatSource
        };
        Sessions.Insert(0, next);
        if (ActiveId == previous.Id) ActiveId = next.Id;
        return next;
    }

    public void Finish(string id, ImageState state, ImageResult? result = null, string? error = null)
    {
        var task = Sessions.Single(s => s.Id == id);
        if (task.State != ImageState.Running || state is ImageState.Running or ImageState.Draft
            || (state == ImageState.Completed) != (result != null))
            throw new InvalidOperationException();
        task.Result = result;
        task.Error = error;
        task.State = state;
        task.UpdatedAt = DateTimeOffset.UtcNow;
    }
}

public sealed partial class ImageSessionStore(string localChatRoot)
{
    private readonly string _path = Path.Combine(localChatRoot, "data", "image-sessions.json");
    private readonly string _originals = Path.Combine(localChatRoot, "data", "generated-images");
    private static readonly JsonSerializerOptions Options = new(JsonSerializerDefaults.Web);

    public string Output(string id)
    {
        if (!Guid.TryParseExact(id, "N", out _)) throw new InvalidDataException();
        return Path.Combine(_originals, id + ".png");
    }

    public bool IsOriginalPath(string path)
    {
        // Deleting a record deliberately keeps its file. Video drafts may still
        // reference it. Use the reserved namespace even when the record is gone.
        // Includes the model output and mask of a local edit, and content-addressed references.
        static string DirectoryPath(string location)
        {
            var dir = new DirectoryInfo(location);
            var names = new Stack<string>();
            while (dir.Parent != null)
            {
                if (dir.Exists && (dir.Attributes & FileAttributes.ReparsePoint) != 0 && dir.ResolveLinkTarget(true) is DirectoryInfo resolved)
                {
                    dir = resolved;
                    break;
                }
                names.Push(dir.Name);
                dir = dir.Parent;
            }
            return Path.Combine([dir.FullName, .. names]);
        }
        var parent = Path.GetDirectoryName(Path.GetFullPath(path))!;
        if (DirectoryPath(parent).Equals(DirectoryPath(_assets), StringComparison.OrdinalIgnoreCase)) return true;
        var parts = Path.GetFileName(path).Split('.');
        return DirectoryPath(parent).Equals(DirectoryPath(_originals), StringComparison.OrdinalIgnoreCase)
            && Guid.TryParseExact(parts[0], "N", out _)
            && parts[^1].Equals("png", StringComparison.OrdinalIgnoreCase)
            && (parts.Length == 2 || parts.Length == 3 && parts[1].ToLowerInvariant() is "raw" or "mask");
    }

    public ImageWorkspace Load()
    {
        var work = File.Exists(_path)
            ? JsonSerializer.Deserialize<ImageWorkspace>(File.ReadAllBytes(_path), Options) ?? throw new InvalidDataException()
            : new ImageWorkspace();
        var ids = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        if (work.Sessions == null || work.Library == null || work.Choice == null || work.FrameOrder == null
            || work.PreviousChoice == null || !ImagePlan.ValidMaterials(work.Library) || work.Library.Any(m => m.TextOnly)) throw new InvalidDataException();
        work.Preferences ??= new();
        if (!work.Preferences.IsValid) throw new InvalidDataException();
        foreach (var task in work.Sessions)
        {
            if (task == null || !Guid.TryParseExact(task.Id, "N", out _) || !ids.Add(task.Id)
                || task.Prompt == null || task.Draft == null || !Enum.IsDefined(task.State)
                || (task.State == ImageState.Completed) != (task.Result != null || task.Local != null)
                || task.Local != null && task.Result != null)
                throw new InvalidDataException();
            task.Settings ??= new();
            if (task.Local == null ? !task.Settings.IsValid : !task.Local.Valid(task.Settings))
                throw new InvalidDataException();
            task.RestoreMissingDraftFields(work.Preferences);
            if (!task.DraftPlan.CanReopen() || !task.Plan.CanReopen() || task.Subjects == null
                || task.PreviousMaterials?.CanReopen() == false
                || task.Subjects.Values.Any(b => b == null || b.Left < 0 || b.Top < 0 || b.Right > 1 || b.Bottom > 1
                    || b.Left >= b.Right || b.Top >= b.Bottom)
                || task.Continuity != null && !ImagePlan.ValidMaterials(task.Continuity)
                || task.Result?.Conditioning is { References: null }
                || !Guid.TryParseExact(task.Frame, "N", out _) || !Guid.TryParseExact(task.Series, "N", out _)) throw new InvalidDataException();
            if (!task.DraftSettings.IsValid
                || task.DraftCount is < 1 or > ImageWorkspace.MaximumBatchSize
                || task.BatchSize is < 1 or > ImageWorkspace.MaximumBatchSize
                || task.BatchIndex < 1 || task.BatchIndex > task.BatchSize
                || task.ParentId != null && !Guid.TryParseExact(task.ParentId, "N", out _)
                || task.BatchSize > 1 && !Guid.TryParseExact(task.BatchId, "N", out _))
                throw new InvalidDataException();
            if (task.State == ImageState.Running) task.State = ImageState.Interrupted;
        }
        if (!work.Select(work.ActiveId)) work.NewDraft();
        return work;
    }

    public void Save(ImageWorkspace work)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(_path)!);
        var temporary = _path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            File.WriteAllBytes(temporary, JsonSerializer.SerializeToUtf8Bytes(work, Options));
            File.Move(temporary, _path, overwrite: true);
        }
        finally { File.Delete(temporary); }
    }
}
