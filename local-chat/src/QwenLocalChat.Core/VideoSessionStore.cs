using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.Json.Serialization.Metadata;

namespace QwenLocalChat.Core;

public sealed record VideoSessionLoadResult(
    bool Restored,
    int SessionCount,
    string? Warning,
    string? CorruptBackupPath);

/// <summary>Persists video windows under data/video-sessions.json.</summary>
public sealed partial class VideoSessionStore(string path)
{
    public const int CurrentVersion = 1;

    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = true,
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        PropertyNameCaseInsensitive = true,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
        TypeInfoResolver = new DefaultJsonTypeInfoResolver
        {
            Modifiers =
            {
                static type =>
                {
                    // A completed take's request has no timeline. Keep legacy requests unchanged.
                    // Pending films must still serialize index zero and the assembly marker (-1).
                    if (type.Type != typeof(VideoQueuedJob)) return;
                    var index = type.Properties.Single(p => p.Name == "filmIndex");
                    index.ShouldSerialize = static (job, _) => ((VideoQueuedJob)job).Film != null;
                }
            }
        },
    };

    public string Path { get; } = path;
    public bool HistoryReadPending { get; private set; }
    public bool HasIdentityConflict { get; private set; }

    private (List<VideoSession> Sessions, string ActiveId, List<HistoryEntry<VideoSession>> Shelf) ReadHistory()
    {
        var document = JsonSerializer.Deserialize<SessionsDocument>(File.ReadAllText(Path), JsonOptions)
            ?? throw new JsonException("视频会话文件内容为空");
        if (document.Sessions is not { Count: > 0 }) throw new JsonException("视频会话列表为空");
        HistoryIdentity.RequireUnique(document.Sessions.Select(s => s?.Id).Concat((document.Shelved ?? []).Select(e => e?.Session?.Id)), "视频会话");
        var sessions = document.Sessions.Select(ToSession).ToList();
        var activeId = HistoryIdentity.ActiveId(sessions.Select(s => s.Id), document.ActiveId, "视频会话");
        return (sessions, activeId, (document.Shelved ?? []).Select(e => e.Map(ToSession)).ToList());
    }

    public VideoSessionLoadResult LoadInto(VideoSessionWorkspace workspace)
    {
        try
        {
            var (sessions, activeId, shelf) = ReadHistory();
            workspace.Shelf.Clear();
            workspace.Shelf.AddRange(shelf);
            workspace.ReplaceAll(sessions, activeId);
            HistoryReadPending = false;
            HasIdentityConflict = false;
            return new(true, sessions.Count, null, null);
        }
        catch (Exception error) when (!HistoryReadPending && error is (FileNotFoundException or DirectoryNotFoundException))
        {
            workspace.EnsureBootstrap();
            return new(false, workspace.Sessions.Count, null, null);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException ||
                                      HistoryReadPending && error is (JsonException or ArgumentException))
        {
            // A sharing or access error says nothing about the file's contents.
            HistoryReadPending = true;
            HasIdentityConflict = error is HistoryIdentityException;
            workspace.EnsureBootstrap();
            return new(false, workspace.Sessions.Count, $"视频记录暂时无法读取：{error.Message}", null);
        }
        catch (Exception error) when (error is JsonException or ArgumentException)
        {
            string? backup = null;
            try
            {
                backup = $"{Path}.corrupt-{DateTime.Now:yyyyMMdd-HHmmss}";
                File.Move(Path, backup, overwrite: false);
            }
            catch (Exception backupError) when (backupError is IOException or UnauthorizedAccessException)
            {
                HistoryReadPending = true;
                workspace.EnsureBootstrap();
                return new(false, workspace.Sessions.Count,
                    $"视频会话文件无法读取且备份失败：{backupError.Message}", null);
            }

            HistoryReadPending = false;
            workspace.EnsureBootstrap();
            return new(false, workspace.Sessions.Count,
                $"视频会话文件损坏，已恢复空窗口：{error.Message}", backup);
        }
    }

    private static bool HasNewWork(VideoSession session)
        => WorkspaceHistoryPolicy.HasVideoWork(session) || session.JobOverrides != null ||
            session.InactiveParameters?.Values != null || session.ApiScopeId != null ||
           session.StoryboardDraft != null || session.DraftChatSource != null || session.PreviousDraft != null ||
           session.PendingFilm != null || session.DeferredFilms.Count != 0 || session.Versions.Count != 0;

    public void Save(VideoSessionWorkspace workspace)
    {
        if (workspace.Sessions.Count == 0) return;

        IReadOnlyList<VideoSession> sessions = workspace.Sessions;
        var activeId = workspace.Active.Id;
        var shelf = workspace.Shelved;
        if (HistoryReadPending)
        {
            // Never publish a bootstrap window as a replacement for an unread file.
            // Stage the union separately so a rejected save can roll back the exact
            // editor and a retry reads the latest file without duplicating any IDs.
            if (!sessions.Any(HasNewWork)) return;
            List<VideoSession> saved;
            try
            {
                var read = ReadHistory();
                saved = read.Sessions;
                shelf = [.. read.Shelf, .. shelf];
            }
            catch (Exception error) when (error is JsonException or ArgumentException)
            {
                throw new IOException("无法完整读取视频会话，已保留原记录。", error);
            }
            HistoryIdentity.RequireUnique(saved.Concat(sessions).Select(s => s?.Id), "视频会话");
            saved.AddRange(sessions.Where(item => item.Id == activeId || HasNewWork(item)));
            sessions = saved;
        }
        var combined = sessions.Concat(shelf.Select(e => e.Session));
        HistoryIdentity.RequireUnique(combined.Select(s => s?.Id), "视频会话");
        foreach (var session in combined)
            HistoryIdentity.CheckVersions(session.Versions, session.SelectedVersionId, session.LastOutputPath);

        var document = new SessionsDocument
        {
            Version = CurrentVersion,
            ActiveId = activeId,
            Sessions = sessions.Select(ToDto).ToList(),
            Shelved = shelf.Count == 0 ? null : shelf.Select(e => e.Map(ToDto)).ToList(),
        };

        var directory = System.IO.Path.GetDirectoryName(Path)
            ?? throw new InvalidOperationException("视频会话路径缺少目录");
        Directory.CreateDirectory(directory);
        var temporary = $"{Path}.{Guid.NewGuid():N}.tmp";
        try
        {
            File.WriteAllText(temporary, JsonSerializer.Serialize(document, JsonOptions));
            File.Move(temporary, Path, overwrite: true);
            if (HistoryReadPending)
            {
                workspace.ReplaceAll(sessions, activeId);
                workspace.Shelf.Clear();
                workspace.Shelf.AddRange(shelf);
                HistoryReadPending = false;
                HasIdentityConflict = false;
            }
        }
        finally
        {
            if (File.Exists(temporary))
            {
                try { File.Delete(temporary); } catch { /* best effort */ }
            }
        }
    }

    private static SessionDto ToDto(VideoSession session) => new()
    {
        Id = session.Id,
        Title = session.Title,
        CreatedAt = session.CreatedAt,
        UpdatedAt = session.UpdatedAt,
        DraftPrompt = session.DraftPrompt,
        ApiScopeId = session.ApiScopeId,
        InactiveParameters = session.InactiveParameters,
        ApiPending = session.ApiPending,
        ConditioningMode = session.ConditioningMode,
        FirstFramePath = session.FirstFramePath,
        TransferredImages = session.TransferredImages,
        LastFramePath = session.LastFramePath,
        ReferenceImagePath = session.ReferenceImagePath,
        ReferenceImagePaths = session.ReferenceImagePaths,
        ReferenceVideoPaths = session.ReferenceVideoPaths,
        ReferenceAudioPaths = session.ReferenceAudioPaths,
        Versions = session.Versions.Count == 0 ? null : session.Versions,
        SelectedVersionId = session.SelectedVersionId,
        DraftSourceId = session.DraftSourceId,
        DraftContinuation = session.DraftContinuation,
        InheritedContinuationParameters = session.InheritedContinuationParameters,
        PreviousDraft = session.PreviousDraft,
        OtherDrafts = session.HeldDrafts.Length > 1 ? session.HeldDrafts[1..] : null,
        CreativeShotRetake = session.CreativeShotRetake,
        PendingFilm = session.PendingFilm,
        DeferredFilms = session.DeferredFilms.Count == 0 ? null : session.DeferredFilms,
        LastOutputPath = session.LastOutputPath,
        LastStatus = session.LastStatus,
        LastError = session.LastError,
        LastPrompt = session.LastPrompt,
        DraftTemplate = session.DraftTemplate,
        DraftTemplateTitle = session.DraftTemplateTitle,
        ExtraAction = session.ExtraAction,
        ExtraSound = session.ExtraSound,
        ExtraMusic = session.ExtraMusic,
        ExtraIdentity = session.ExtraIdentity,
        AssembledOverride = session.AssembledOverride,
        StoryboardDraft = session.StoryboardDraft,
        DraftChatSource = session.DraftChatSource,
        PromptTagSources = session.PromptTagSources,
        Width = session.JobOverrides?.Width,
        Height = session.JobOverrides?.Height,
        DurationSeconds = session.JobOverrides?.DurationSeconds,
        Steps = session.JobOverrides?.Steps,
        Seed = session.JobOverrides?.Seed,
        RandomSeed = session.JobOverrides?.RandomSeed,
        LoraEnabled = session.JobOverrides?.LoraEnabled,
        LoraStrength = session.JobOverrides?.LoraStrength,
        LoraFileName = session.JobOverrides?.LoraFileName,
        Workflow = session.JobOverrides?.Workflow,
        QualityMode = session.JobOverrides?.QualityMode,
        AutomaticMedia = session.JobOverrides?.AutomaticMedia,
        AutomaticDuration = session.JobOverrides?.AutomaticDuration,
    };

    private static VideoSession ToSession(SessionDto dto)
    {
        var created = dto.CreatedAt == default ? DateTimeOffset.Now : dto.CreatedAt;
        var updated = dto.UpdatedAt == default ? created : dto.UpdatedAt;
        VideoGenerationOverrides? overrides = null;
        if (dto.Width is not null || dto.Height is not null || dto.DurationSeconds is not null
            || dto.Steps is not null || dto.Seed is not null || dto.RandomSeed is not null
            || dto.LoraEnabled is not null || dto.LoraStrength is not null || dto.LoraFileName is not null
            || dto.Workflow is not null || dto.QualityMode is not null
            || dto.AutomaticMedia is not null || dto.AutomaticDuration is not null)
        {
            overrides = new VideoGenerationOverrides
            {
                Width = dto.Width,
                Height = dto.Height,
                DurationSeconds = dto.DurationSeconds,
                Steps = dto.Steps,
                Seed = dto.Seed,
                RandomSeed = dto.RandomSeed,
                LoraEnabled = dto.LoraEnabled,
                LoraStrength = dto.LoraStrength,
                LoraFileName = dto.LoraFileName,
                Workflow = dto.Workflow,
                QualityMode = dto.QualityMode,
                AutomaticMedia = dto.AutomaticMedia,
                AutomaticDuration = dto.AutomaticDuration,
            };
        }

        var session = new VideoSession
        {
            Id = dto.Id!,
            Title = string.IsNullOrWhiteSpace(dto.Title) ? VideoSession.EmptyTitle : dto.Title.Trim(),
            CreatedAt = created,
            UpdatedAt = updated,
            DraftPrompt = dto.DraftPrompt ?? string.Empty,
            ApiScopeId = dto.ApiScopeId,
            InactiveParameters = dto.InactiveParameters,
            ApiPending = dto.ApiPending,
            ConditioningMode = string.IsNullOrWhiteSpace(dto.ConditioningMode)
                ? VideoMediaCapabilities.ToId(VideoConditioningMode.Text)
                : dto.ConditioningMode.Trim(),
            FirstFramePath = dto.FirstFramePath,
            TransferredImages = dto.TransferredImages ??
                VideoTransferredImages.FromContinuation(dto.DraftContinuation, dto.FirstFramePath),
            LastFramePath = dto.LastFramePath,
            ReferenceImagePath = dto.ReferenceImagePath,
            ReferenceImagePaths = VideoSession.NormalizeStoredPaths(dto.ReferenceImagePaths, dto.ReferenceImagePath),
            ReferenceVideoPaths = VideoSession.NormalizeStoredPaths(dto.ReferenceVideoPaths, null),
            ReferenceAudioPaths = VideoSession.NormalizeStoredPaths(dto.ReferenceAudioPaths, null),
            JobOverrides = overrides,
            LastOutputPath = dto.LastOutputPath,
            DraftSourceId = dto.DraftSourceId,
            DraftContinuation = dto.DraftContinuation,
            InheritedContinuationParameters = dto.InheritedContinuationParameters,
            // Previous builds kept the oldest draft inside the return. Bring it
            // into the switcher once, even if the old clip can no longer be found.
            HeldDrafts = (dto.OtherDrafts ?? []).Prepend(dto.PreviousDraft).Append(dto.CreativeShotRetake?.Earlier)
                .OfType<VideoDraftState>().Where(draft => draft is { Editor.Text: not null, Media: not null }).ToArray(),
            CreativeShotRetake = dto.CreativeShotRetake is { } retake ? retake with { Earlier = null } : null,
            PendingFilm = dto.PendingFilm is { Film.Scenes.Length: > 0 } pending && pending.SessionId == dto.Id ? pending : null,
            DeferredFilms = dto.DeferredFilms?.Where(j=>j is { Film.Scenes.Length: > 0 } && j.SessionId==dto.Id && j.Film.Id!=dto.PendingFilm?.Film?.Id)
                .DistinctBy(j=>j.Film!.Id).ToList() ?? [],
            LastStatus = dto.LastStatus,
            LastError = dto.LastError,
            LastPrompt = dto.LastPrompt,
            DraftTemplate = dto.DraftTemplate,
            DraftTemplateTitle = dto.DraftTemplateTitle,
            ExtraAction = dto.ExtraAction ?? "",
            ExtraSound = dto.ExtraSound ?? "",
            ExtraMusic = dto.ExtraMusic ?? "",
            ExtraIdentity = dto.ExtraIdentity ?? "",
            AssembledOverride = dto.AssembledOverride,
            StoryboardDraft = dto.StoryboardDraft,
            DraftChatSource = dto.DraftChatSource,
            PromptTagSources = dto.PromptTagSources,
        };
        HistoryIdentity.CheckVersions(dto.Versions, dto.SelectedVersionId, dto.LastOutputPath);
        session.LoadVersions(dto.Versions, dto.SelectedVersionId);
        if (dto.OtherDrafts is not { Length: > 0 }) session.RestoreLegacyDraftParameters();
        return session;
    }

    private sealed class SessionsDocument
    {
        [JsonPropertyName("version")]
        public int Version { get; set; } = CurrentVersion;

        [JsonPropertyName("activeId"), JsonConverter(typeof(HistoryIdConverter))]
        public string ActiveId { get; set; } = string.Empty;

        [JsonPropertyName("shelved")]
        public List<HistoryEntry<SessionDto>>? Shelved { get; set; }

        [JsonPropertyName("sessions")]
        public List<SessionDto> Sessions { get; set; } = [];
    }

    private sealed class SessionDto
    {
        [JsonPropertyName("apiScopeId"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
        public string? ApiScopeId { get; set; }
        public VideoTargetParameters? InactiveParameters { get; set; }
        [JsonPropertyName("apiPending"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
        public VideoApiPending? ApiPending { get; set; }

        [JsonPropertyName("id"), JsonConverter(typeof(HistoryIdConverter))]
        public string? Id { get; set; }

        [JsonPropertyName("title")]
        public string? Title { get; set; }

        [JsonPropertyName("createdAt")]
        public DateTimeOffset CreatedAt { get; set; }

        [JsonPropertyName("updatedAt")]
        public DateTimeOffset UpdatedAt { get; set; }

        [JsonPropertyName("draftPrompt")]
        public string? DraftPrompt { get; set; }

        [JsonPropertyName("conditioningMode")]
        public string? ConditioningMode { get; set; }

        [JsonPropertyName("firstFramePath")]
        public string? FirstFramePath { get; set; }

        public VideoTransferredImages? TransferredImages { get; set; }

        [JsonPropertyName("lastFramePath")]
        public string? LastFramePath { get; set; }

        [JsonPropertyName("referenceImagePath")]
        public string? ReferenceImagePath { get; set; }

        [JsonPropertyName("referenceImagePaths")]
        public List<string>? ReferenceImagePaths { get; set; }

        [JsonPropertyName("referenceVideoPaths")]
        public List<string>? ReferenceVideoPaths { get; set; }

        [JsonPropertyName("referenceAudioPaths")]
        public List<string>? ReferenceAudioPaths { get; set; }

        public IReadOnlyList<VideoClipVersion>? Versions { get; set; }
        [JsonConverter(typeof(HistoryIdConverter))]
        public string? SelectedVersionId { get; set; }
        public string? DraftSourceId { get; set; }
        public VideoContinuation? DraftContinuation { get; set; }
        public VideoGenerationOverrides? InheritedContinuationParameters { get; set; }
        public VideoDraftState? PreviousDraft { get; set; }
        public VideoDraftState[]? OtherDrafts { get; set; }
        public CreativeShotRetakeDraft? CreativeShotRetake { get; set; }
        public VideoQueuedJob? PendingFilm { get; set; }
        public List<VideoQueuedJob>? DeferredFilms { get; set; }

        [JsonPropertyName("lastOutputPath")]
        public string? LastOutputPath { get; set; }

        [JsonPropertyName("lastStatus")]
        public string? LastStatus { get; set; }

        [JsonPropertyName("lastError")]
        public string? LastError { get; set; }

        [JsonPropertyName("lastPrompt")]
        public string? LastPrompt { get; set; }

        [JsonPropertyName("draftTemplate")]
        public string? DraftTemplate { get; set; }

        [JsonPropertyName("draftTemplateTitle")]
        public string? DraftTemplateTitle { get; set; }

        [JsonPropertyName("extraAction")]
        public string? ExtraAction { get; set; }

        [JsonPropertyName("extraSound")]
        public string? ExtraSound { get; set; }

        [JsonPropertyName("extraMusic")]
        public string? ExtraMusic { get; set; }

        [JsonPropertyName("extraIdentity")]
        public string? ExtraIdentity { get; set; }

        [JsonPropertyName("assembledOverride")]
        public string? AssembledOverride { get; set; }

        [JsonPropertyName("storyboardDraft")]
        public VideoStoryboardDraft? StoryboardDraft { get; set; }

        [JsonPropertyName("draftChatSource")]
        public ChatReference? DraftChatSource { get; set; }

        [JsonPropertyName("promptTagSources")]
        public Dictionary<string, string>? PromptTagSources { get; set; }

        [JsonPropertyName("width")]
        public int? Width { get; set; }

        [JsonPropertyName("height")]
        public int? Height { get; set; }

        [JsonPropertyName("durationSeconds")]
        public int? DurationSeconds { get; set; }

        [JsonPropertyName("steps")]
        public int? Steps { get; set; }

        [JsonPropertyName("seed")]
        public long? Seed { get; set; }

        [JsonPropertyName("randomSeed")]
        public bool? RandomSeed { get; set; }

        [JsonPropertyName("loraEnabled")]
        public bool? LoraEnabled { get; set; }

        [JsonPropertyName("loraStrength")]
        public double? LoraStrength { get; set; }

        [JsonPropertyName("loraFileName")]
        public string? LoraFileName { get; set; }
        public VideoWorkflowTuning? Workflow { get; set; }
        public string? QualityMode { get; set; }
        public bool? AutomaticMedia { get; set; }
        public bool? AutomaticDuration { get; set; }
    }
}
