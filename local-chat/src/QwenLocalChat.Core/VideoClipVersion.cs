namespace QwenLocalChat.Core;

public sealed record VideoDraftText(
    string Text, string? Template = null, string? TemplateTitle = null,
    VideoPromptExtras? Extras = null, string? AssembledOverride = null,
    IReadOnlyDictionary<string, string>? TagSources = null,
    VideoStoryboardDraft? Storyboard = null)
{
    public const string DefaultTemplateTitle = "__local_ai_default_applied_template__";

    public static string? CanonicalTemplateTitle(string? storedTitle)
        => storedTitle is "已套模板" or "Template applied" ? DefaultTemplateTitle : storedTitle;
}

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
    [property: System.Text.Json.Serialization.JsonConverter(typeof(HistoryIdConverter))] string Id,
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
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public VideoSignEdit? Sign { get; init; }
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public string? VoiceSourceVersionId { get; init; }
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
        // The store validates persisted ownership before it reaches the picker.
        // A preview may also stage or roll back a complete list in memory.
        var incoming = versions?.ToList() ?? [];

        // A pre-version session's draft, seed and last attempted prompt can belong to a later retry.
        // Preserve only the known file. Never turn mutable editor fields into generation evidence.
        var selected = incoming.Find(v => v.Id.Trim() == selectedId?.Trim())
            ?? incoming.LastOrDefault(v => string.Equals(v.OutputPath, LastOutputPath, StringComparison.OrdinalIgnoreCase));
        if (selected is null && !string.IsNullOrWhiteSpace(LastOutputPath))
        {
            var legacyId = "legacy-" + Id;
            if (incoming.Any(v => v.Id.Trim() == legacyId.Trim()))
                throw new HistoryIdentityException("视频版本");
            selected = new(legacyId, LastOutputPath);
            incoming.Add(selected);
        }
        _versions.Clear();
        _versions.AddRange(incoming);
        selected ??= _versions.LastOrDefault();
        SelectedVersionId = selected?.Id;
        LastOutputPath = selected?.OutputPath;
    }

    public string? DraftSourceId { get; internal set; }
    public VideoContinuation? DraftContinuation { get; internal set; }
    internal VideoGenerationOverrides? InheritedContinuationParameters { get; set; }
    // Usually this is one other draft. A returned shot can overlap the
    // independent editor and a continuation. Preserve all three in this case.
    internal VideoDraftState[] HeldDrafts { get; set; } = [];
    public VideoDraftState? PreviousDraft => HeldDrafts.FirstOrDefault();
    public int SwitchableDraftCount => 1 + HeldDrafts.Length;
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
        // An assembled movie can have a separate navigation parent from its last shot.
        if (version.Edit is { Film: { } film, Changes.MotionRepair: false })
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
        // An edit or continuation of an older take is appended after unrelated branches.
        else if ((version.Edit?.ParentId ?? version.Request?.Origin?.ParentId) is { } source)
            return _versions.Take(index).LastOrDefault(v => v.Id == source);
        return _versions[index-1];
    }

    // A manual join records the selected preview for navigation. It need not
    // have contributed any footage, and is not a generation source.
    private static bool IsManualJoin(VideoFilmPlan? film) =>
        film is { Recipe:null, Scenes.Length: > 1 } && string.IsNullOrWhiteSpace(film.Original);

    public VideoFilmPlan? OriginalFilm(VideoClipVersion version)
    {
        var index = _versions.IndexOf(version);
        while (index >= 0 && _versions[index].Edit is { } edit)
        {
            if (edit.Film is { Recipe: not null, Scenes.Length: > 0 } plan) return plan;
            if (IsManualJoin(edit.Film)) return null;
            // A prefix extension continues the selected version, never the last generated tail shot.
            var parent = edit.Film?.ParentId ?? edit.ParentId;
            index = index == 0 ? -1 : _versions.FindLastIndex(index-1,index,v=>v.Id==parent);
        }
        return null;
    }

    public bool ReuseFilm(string id, string? revision = null)
        => ReuseFilm(id, revision, out _);

    public bool ReuseFilm(string id, string? revision, out bool unchanged, VideoPromptTemplatePhrases? phrases = null)
    {
        unchanged = false;
        var version = _versions.Find(v=>v.Id==id);
        if (version == null || OriginalFilm(version) is not { Recipe: { } recipe } plan) return false;
        var first = _versions.Find(v=>v.Id==plan.Scenes[0].ClipId);
        if (first?.Request is not { Settings: { RandomSeed:false } settings } job || job.SessionId!=Id) return false;
        var editor = recipe.Editor;
        if (!string.IsNullOrWhiteSpace(revision)) editor = editor with { Text=VideoShotRevision.Apply(editor.Text,revision) };
        var parameters = ParametersFrom(settings) with { AutomaticDuration=recipe.AutomaticDuration, QualityMode=VideoQuality.Manual };
        var current = CurrentDraft();
        var next = new VideoDraftState(editor, recipe.Media.ActiveInputs(), parameters, id);
        // Moving a cut between shots can leave both the text and total duration unchanged.
        if (string.IsNullOrWhiteSpace(revision) && SameTakeDraft(current, next, editor.Text, phrases))
        {
            unchanged = true;
            return true;
        }
        KeepBeforeReplacement(current);
        ApplyDraft(next);
        return true;
    }

    public VideoDraftText EditorText() => new(DraftPrompt, DraftTemplate, DraftTemplateTitle,
        new(ExtraAction, ExtraSound, ExtraMusic, ExtraIdentity), AssembledOverride,
        PromptTagSources is null ? null : new Dictionary<string, string>(PromptTagSources), StoryboardDraft);

    private VideoDraftState CurrentDraft() => new(EditorText(),
        new VideoMediaInputs(VideoMediaCapabilities.ParseMode(ConditioningMode) ?? VideoConditioningMode.Text,
            FirstFramePath, LastFramePath, ReferenceImagePath, ReferenceImagePaths: ReferenceImagePaths.ToArray(),
            ReferenceVideoPaths: ReferenceVideoPaths.ToArray(), ReferenceAudioPaths: ReferenceAudioPaths.ToArray()),
        JobOverrides, DraftSourceId, DraftContinuation)
    {
        InheritedContinuationParameters = this.InheritedContinuationParameters,
        TransferredImages = this.TransferredImages,
    };

    public void UseDraftFrom(VideoSession source)
    {
        // Version IDs and completed jobs belong to the old session. Keep the
        // material hashes so replacing a file still requires a new choice.
        var state = source.CurrentDraft();
        ApplyDraft(state with { SourceId = null, Continuation = null, InheritedContinuationParameters = null });
        DraftChatSource = source.DraftChatSource;
        if (!WorkspaceHistoryPolicy.HasVideoWork(this))
            DraftPrompt = source.LastPrompt ?? "";
    }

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
        InheritedContinuationParameters = draft.InheritedContinuationParameters;
        TransferredImages = draft.TransferredImages;
        LastError = null;
        LastStatus = null;
        UpdatedAt = DateTimeOffset.Now;
    }

    public VideoClipVersion RecordCaptionCopy(string path, string hash)
    {
        if (Versions.Count != 0 || !File.Exists(path) || hash.Length != 64) throw new InvalidOperationException();
        var version = new VideoClipVersion(Guid.NewGuid().ToString("N"),path,DateTimeOffset.Now,hash);
        _versions.Add(version);
        SelectVersion(version.Id);
        return version;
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
        {
            if (IsManualJoin(edit.Film)) return null;
            index = index == 0 ? -1 : _versions.FindLastIndex(index - 1, index, v => v.Id == edit.ParentId);
        }
        return index < 0 ? null : _versions[index];
    }

    public bool ContinueFrom(VideoClipVersion parent, VideoContinuation basis)
    {
        if (SelectedVersion != parent || string.IsNullOrWhiteSpace(basis.FramePath)
            || string.IsNullOrWhiteSpace(basis.Sha256) || basis.FrameIndex < 0 || !(basis.FrameSeconds >= 0))
            return false;
        var settings = GenerationFor(parent)?.Request?.Settings;
        var parameters = settings is null ? JobOverrides : ParametersFrom(settings);
        var current = CurrentDraft();
        var initial = settings is null ? current.InheritedContinuationParameters : parameters;
        var sameInputs = SameContinuationInputs(current, parent.Id, basis);
        var settingsChanged = (current.Parameters ?? new()) != (initial ?? PreviousDraft?.Parameters ?? new());
        if (sameInputs && initial is null && settingsChanged && CreativeShotRetake is null && HeldDrafts is [var other])
        {
            // The old save cannot tell which draft was edited. Keep both and compare
            // future extractions with the settings carried forward on this one.
            HeldDrafts = [current with { InheritedContinuationParameters = parameters ?? new() }, other];
        }
        // Re-extraction creates a fresh file even at the same frame. Adopt it, but don't
        // spend a restore slot on another copy of an untouched continuation.
        else if (PreviousDraft is null || (CreativeShotRetake is { } pending && OwnsRetakeDraft(pending)) ||
                 !sameInputs || settingsChanged)
            KeepBeforeReplacement(current);
        ApplyDraft(new(new(""), new VideoMediaInputs(VideoConditioningMode.FirstFrame, FirstFramePath: basis.FramePath),
            parameters, parent.Id, basis)
        {
            InheritedContinuationParameters = settings is null ? parameters ?? new() : null,
        });
        return true;
    }

    private static bool SameContinuationInputs(VideoDraftState draft, string parentId, VideoContinuation next)
    {
        if (draft.SourceId != parentId || draft.Continuation is not { } prior || string.IsNullOrWhiteSpace(prior.FramePath) ||
            prior.FrameIndex != next.FrameIndex || prior.FrameSeconds != next.FrameSeconds ||
            !string.Equals(prior.Sha256, next.Sha256, StringComparison.OrdinalIgnoreCase)) return false;

        // A manual pick can contain the exact same pixels. Compare the active path
        // with the previous extraction, never with the new random destination.
        var media = draft.Media;
        return media.Mode == VideoConditioningMode.FirstFrame && media.FirstFramePath == prior.FramePath &&
            media.LastFramePath is null && media.ResolvedReferenceImages().Count == 0 &&
            media.ResolvedReferenceVideos().Count == 0 && media.ResolvedReferenceAudios().Count == 0 &&
            draft.Editor is { Text: "", Template: null, TemplateTitle: null, AssembledOverride: null,
                Storyboard: null, TagSources: not { Count: > 0 } } && draft.Editor.Extras == new VideoPromptExtras();
    }

    private static VideoGenerationOverrides ParametersFrom(VideoGenerationSettings settings) => new()
    {
        Width = settings.Width, Height = settings.Height, DurationSeconds = settings.DurationSeconds,
        Steps = settings.Steps, Seed = settings.Seed, RandomSeed = settings.RandomSeed,
        LoraEnabled = settings.LoraEnabled, LoraStrength = settings.LoraStrength, LoraFileName = settings.LoraFileName, Workflow = settings.Workflow,
    };

    public bool ReuseVersion(string id) => ReuseVersion(id, null, out _);

    public bool ReuseVersion(string id, string? revision, out bool unchanged, VideoPromptTemplatePhrases? phrases = null)
    {
        unchanged = false;
        var version = _versions.Find(v => v.Id == id);
        if (version?.Request is not { Media: { } media, Settings: { } settings } job ||
            job.SessionId != Id || string.IsNullOrWhiteSpace(job.Prompt)) return false;
        var remote = job.ApiOrigin;
        if (remote == null ? job.ApiReceipt != null || job.Origin == null || settings.RandomSeed :
            job.ApiReceipt == null || job.Origin != null || remote.MediaHashes == null) return false;
        if ((remote?.Editor ?? job.Origin?.Editor) is not { } text) return false;
        // Only active inputs were submitted. Hidden picks belong to the prior draft.
        var current = CurrentDraft();
        var next = new VideoDraftState(text, media.ActiveInputs(), ParametersFrom(settings), id);
        if (remote != null)
        {
            // Only reuse parameters sent to the provider. Keep the current connection.
            var inputs = next.Media;
            var hashes = remote.MediaHashes;
            if (VideoApiPlan.ActivePictures(inputs).Any(item => !hashes.ContainsKey(item.Path))) return false;
            next = next with
            {
                Parameters = new() { Width=settings.Width, Height=settings.Height, DurationSeconds=settings.DurationSeconds,
                    Seed=settings.Seed, RandomSeed=settings.RandomSeed },
                TransferredImages = hashes.Count == 0 ? null : new(
                    inputs.FirstFramePath is { } first ? hashes.GetValueOrDefault(first) : null,
                    inputs.LastFramePath is { } last ? hashes.GetValueOrDefault(last) : null,
                    inputs.ResolvedReferenceImages().Count == 0 ? null : new Dictionary<string,string>(hashes,StringComparer.OrdinalIgnoreCase))
            };
        }
        if (!string.IsNullOrWhiteSpace(revision))
        {
            var updated = VideoShotRevision.Apply(job.Prompt, revision);
            next = next with { Editor = string.IsNullOrWhiteSpace(text.Template)
                ? text with { Text = updated, Extras = text.Extras?.ForPlainEdit(text.Text, updated, phrases) }
                : text with { AssembledOverride = updated } };
        }
        else if (SameTakeDraft(current, next, job.Prompt, phrases))
        {
            unchanged = true;
            return true;
        }
        KeepBeforeReplacement(current);
        ApplyDraft(next);
        return true;
    }

    private static bool SameTakeDraft(VideoDraftState current, VideoDraftState take, string submitted,
        VideoPromptTemplatePhrases? phrases)
    {
        if (current.SourceId != take.SourceId || current.Continuation != null || current.Parameters is not { } parameters)
            return false;
        // The editor and full-film recipes can both spell out manual/off defaults.
        static VideoGenerationOverrides Effective(VideoGenerationOverrides value) => value with
        {
            QualityMode = value.QualityMode == VideoQuality.Manual ? null : value.QualityMode,
            AutomaticDuration = value.AutomaticDuration == true ? true : null,
            AutomaticMedia = value.AutomaticMedia == true ? true : null,
        };
        if (take.Parameters is not { } expected || Effective(parameters) != Effective(expected)) return false;

        var a = current.Media;
        var b = take.Media;
        if (a.Mode != b.Mode && !(VideoMediaCapabilities.IsReferenceFamily(a.Mode) && VideoMediaCapabilities.IsReferenceFamily(b.Mode))
            || a.FirstFramePath != b.FirstFramePath || a.LastFramePath != b.LastFramePath
            || !a.ResolvedReferenceImages().SequenceEqual(b.ResolvedReferenceImages())
            || !a.ResolvedReferenceVideos().SequenceEqual(b.ResolvedReferenceVideos())
            || !a.ResolvedReferenceAudios().SequenceEqual(b.ResolvedReferenceAudios())) return false;

        var draft = current.Editor;
        var original = take.Editor;
        if (draft.Storyboard != original.Storyboard &&
            !(draft.Storyboard is { Shots: { } shots } board && original.Storyboard is { Shots: { } other } saved
              && shots.SequenceEqual(other) && (board with { Shots = other }) == saved)) return false;
        var tags = original.TagSources;
        if (tags is not { Count: > 0 } && draft.TagSources is { Count: > 0 })
        {
            // Recovered takes have no map. Accept only bindings the editor can derive from this take.
            var derived = new Dictionary<string, string>(StringComparer.Ordinal);
            var authored = VideoShotRequirements.BindingText(draft.Text, draft.Template, draft.AssembledOverride);
            VideoShotRequirements.RememberSources(derived, authored, VideoPromptMentions.ForMedia(b));
            tags = derived;
        }
        if ((draft.TagSources?.Count ?? 0) != (tags?.Count ?? 0)
            || tags?.Any(tag => draft.TagSources?.GetValueOrDefault(tag.Key) != tag.Value) == true) return false;

        static bool SameText(string? x, string? y) => (x ?? "").ReplaceLineEndings("\n") == (y ?? "").ReplaceLineEndings("\n");
        var plain = string.IsNullOrWhiteSpace(original.Template);
        // Template text is reconstructed from the slots and the user's current field labels.
        // Compare the slots below as well, so a genuine edit can still be restored.
        var shown = plain ? submitted : VideoPromptComposer.WriteExtras(draft.Extras ?? new(), phrases);
        // Empty and absent text normally display alike. Only a template can supply
        // a non-empty prompt when there is no manual override.
        static bool Cleared(VideoDraftText text) => text.AssembledOverride is not null
            && string.IsNullOrWhiteSpace(text.AssembledOverride);
        if (!SameText(draft.Template, original.Template)
            || !plain && Cleared(draft) != Cleared(original)
            || !SameText(VideoDraftText.CanonicalTemplateTitle(draft.TemplateTitle),
                VideoDraftText.CanonicalTemplateTitle(original.TemplateTitle))
            || !SameText(draft.Text, original.Text) && !SameText(draft.Text, shown)
            || !SameText(draft.AssembledOverride, original.AssembledOverride)
                && !(!plain && SameText(draft.AssembledOverride, submitted.Trim()))) return false;
        var extras = original.Extras ?? new VideoPromptExtras();
        var slots = draft.Extras ?? new VideoPromptExtras();
        if (slots.SameFields(extras)) return true;
        // Returning to the same plain text after editing can remove an old
        // auto-filled copy. Treat both directions alike without consuming undo.
        if (plain && slots == new VideoPromptExtras())
            return extras.SameFields(VideoPromptComposer.ReadExtras(original.Text, phrases));
        return extras == new VideoPromptExtras()
            && slots.SameFields(VideoPromptComposer.ReadExtras(original.Text, phrases));
    }

    private void KeepBeforeReplacement(VideoDraftState current)
    {
        // After a rotation the last item is the one just left, not necessarily
        // the oldest. Keep the independent drafts even after withdrawing a return.
        HeldDrafts = CreativeShotRetake != null || HeldDrafts.Length > 1
            ? [current, .. HeldDrafts]
            : [current];
    }

    public bool RestoreDraft()
    {
        if (PreviousDraft is not { } previous) return false;
        HeldDrafts = [.. HeldDrafts.Skip(1), CurrentDraft()];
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
            ApiOrigin = job.ApiOrigin is { } api ? api with
            {
                Editor = api.Editor with { TagSources = api.Editor.TagSources?.ToDictionary() },
                MediaHashes = new Dictionary<string, string>(api.MediaHashes, StringComparer.OrdinalIgnoreCase),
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
        if (SelectedVersion is not { } original || original.Request?.Origin is not null || original.Request?.ApiReceipt != null ||
            original.Id != id || request.SessionId != Id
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
    VideoGenerationOverrides? Parameters, string? SourceId, VideoContinuation? Continuation = null)
{
    public VideoGenerationOverrides? InheritedContinuationParameters { get; init; }
    public VideoTransferredImages? TransferredImages { get; init; } =
        VideoTransferredImages.FromContinuation(Continuation, Media?.FirstFramePath);
}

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
