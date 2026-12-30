namespace QwenLocalChat.Core;

/// <summary>A reviewed image is only a prepared input. It never queues a generation by itself.</summary>
public sealed record CreativeShotRetakeDraft(
    CreativeShotAnchor Anchor,
    string ImagePath,
    string ImageSha256,
    string Command,
    string? ReturnId = null,
    VideoDraftState? Earlier = null)
{
    // The independent draft can itself be edited after "Previous draft" swaps the two.
    public VideoGenerationOverrides? InitialParameters { get; init; }
}

public sealed partial class VideoSession
{
    public CreativeShotRetakeDraft? CreativeShotRetake { get; internal set; }

    public bool PrepareCreativeShotRetake(CreativeShotRetakeDraft draft, out string? reason)
    {
        reason = null;
        if (draft.Anchor.SessionId != Id || string.IsNullOrWhiteSpace(draft.ImagePath) ||
            string.IsNullOrWhiteSpace(draft.ImageSha256))
        {
            reason = "invalid-retake";
            return false;
        }
        if (CreativeShotRetake is { } last)
        {
            if (OwnsRetakeDraft(last) && last.ReturnId == draft.ReturnId && last.Anchor == draft.Anchor && last.ImagePath == draft.ImagePath &&
                last.ImageSha256 == draft.ImageSha256 && FirstFramePath == last.ImagePath) return true;
            reason = "pending-retake";
            return false;
        }
        CreativeShotRetake = draft with { Earlier = null, InitialParameters = JobOverrides ?? new() };
        KeepBeforeReplacement(CurrentDraft());
        var media = new VideoMediaInputs(VideoConditioningMode.FirstFrame, FirstFramePath: draft.ImagePath);
        ApplyDraft(new VideoDraftState(new VideoDraftText(draft.Command), media, JobOverrides, draft.Anchor.VersionId,
            new VideoContinuation(draft.ImagePath, draft.ImageSha256, draft.Anchor.PositionSeconds, 0)));
        return true;
    }

    public bool TryResolveCreativeRetake(VideoClipVersion selected, int number, out CreativeShotRetakeDraft? adopted)
        => TryResolveCreativeRetake(selected, number, out adopted, out _);

    public bool TryResolveCreativeRetake(VideoClipVersion selected, int number, out CreativeShotRetakeDraft? adopted,
        out VideoTagConflict? conflict, string? changes = null)
    {
        adopted = null;
        conflict = null;
        // A restored, independent draft can coexist with a saved return. Only the
        // prepared draft is tied to that return, even after switching the preview.
        if (CreativeShotRetake is not { } pending || !OwnsRetakeDraft(pending))
        {
            if (selected.Edit?.Film is { BoardPreview: false } board && number > 0 && number <= board.Scenes.Length &&
                board.Scenes[number - 1] is { OpeningFrame: { } opening } card)
                conflict = VideoShotRequirements.FindOpeningConflict(card.Prompt, opening.Path, changes: changes);
            return conflict == null;
        }
        var target = pending.Anchor;
        if (target.SessionId != Id || target.VersionId != selected.Id || SelectedVersionId != selected.Id ||
            target.ShotNumber != number || selected.Edit?.Film is not { } film || number < 1 ||
            number > film.Scenes.Length || target.ShotClipId != film.Scenes[number - 1].ClipId ||
            !string.Equals(target.SourceOutputPath, selected.OutputPath, StringComparison.OrdinalIgnoreCase) ||
            (target.SourceOutputSha256 is { Length: > 0 } expected &&
                !string.Equals(expected, selected.OutputSha256, StringComparison.OrdinalIgnoreCase)) ||
            FirstFramePath != pending.ImagePath || DraftContinuation?.Sha256 != pending.ImageSha256)
            return false;
        var scene = film.Scenes[number - 1];
        // A card already owns this shot's Picture 1. Do not borrow another
        // shot's binding from the film-wide media strip.
        var sources = scene.OpeningFrame == null ? film.Recipe?.Editor.TagSources : null;
        conflict = VideoShotRequirements.FindOpeningConflict(scene.Prompt, pending.ImagePath, sources, changes);
        if (conflict != null) return false;
        adopted = pending;
        return true;
    }

    // Only an instruction for this shot edits the prepared draft. Changing its opening
    // or previewing another take affects shooting eligibility, not draft ownership.
    public bool IsPreparedRetakeCommand(VideoEditPlan? edit) =>
        edit is { Kind: VideoEditIntentKind.Reshoot, ShotNumber: int number } &&
        CreativeShotRetake is { } pending && pending.Anchor.ShotNumber == number && OwnsRetakeDraft(pending);

    public void CaptureClipCommand(string command, string textBeforeEdit, VideoEditPlan? edit) =>
        DraftPrompt = IsPreparedRetakeCommand(edit) ? command : textBeforeEdit;

    private bool OwnsRetakeDraft(CreativeShotRetakeDraft pending) =>
        OwnsRetakeDraft(pending, DraftContinuation, DraftSourceId);

    private static bool OwnsRetakeDraft(CreativeShotRetakeDraft pending, VideoContinuation? continuation, string? sourceId) =>
        continuation?.FramePath == pending.ImagePath && sourceId == pending.Anchor.VersionId;

    // Old files could only compare a draft with its original partner. Establish
    // that comparison before a swap or a new continuation changes the partner.
    internal void RestoreLegacyDraftParameters()
    {
        if (PreviousDraft is not { } other) return;
        if (CreativeShotRetake is { InitialParameters: null } pending)
        {
            bool active = OwnsRetakeDraft(pending);
            if (active == OwnsRetakeDraft(pending, other.Continuation, other.SourceId)) return;
            var prepared = active ? JobOverrides : other.Parameters;
            var independent = active ? other.Parameters : JobOverrides;
            // A fully populated panel beside a sparse old draft can still be unchanged.
            bool edited = RetakeParametersChanged(pending, prepared, independent);
            CreativeShotRetake = pending with { InitialParameters = (edited ? independent : prepared) ?? new() };
        }

        if ((JobOverrides ?? new()) != (other.Parameters ?? new())) return;
        bool Imported(string? id) => id != null && _versions.Find(v => v.Id == id) is { } source &&
            GenerationFor(source)?.Request?.Settings == null;
        if (DraftContinuation != null && InheritedContinuationParameters == null && Imported(DraftSourceId) &&
            (CreativeShotRetake is not { } current || !OwnsRetakeDraft(current)))
            InheritedContinuationParameters = JobOverrides ?? new();
        if (other.Continuation != null && other.InheritedContinuationParameters == null && Imported(other.SourceId) &&
            (CreativeShotRetake is not { } held || !OwnsRetakeDraft(held, other.Continuation, other.SourceId)))
            HeldDrafts[0] = other with { InheritedContinuationParameters = other.Parameters ?? new() };
    }

    private static bool RetakeParametersChanged(CreativeShotRetakeDraft pending, VideoGenerationOverrides? saved,
        VideoGenerationOverrides? independent)
    {
        if (pending.InitialParameters is { } initial) return (saved ?? new()) != initial;
        // Legacy saves have no snapshot. The panel fills in missing dimensions and manual/off
        // defaults, so compare the settings both drafts actually specify.
        if (saved == null || independent == null) return saved != independent;
        var baseline = independent.ApplyTo(saved.ApplyTo(VideoGenerationSettings.SafeDefaults));
        return saved.ApplyTo(baseline) != baseline ||
            (saved.QualityMode ?? VideoQuality.Manual) != (independent.QualityMode ?? VideoQuality.Manual) ||
            (saved.AutomaticMedia == true) != (independent.AutomaticMedia == true) ||
            (saved.AutomaticDuration == true) != (independent.AutomaticDuration == true);
    }

    private static bool RetakeEdited(CreativeShotRetakeDraft pending, VideoDraftState draft,
        VideoGenerationOverrides? independent)
    {
        var text = draft.Editor;
        var media = draft.Media;
        return text.Text != pending.Command || text.Template != null || text.AssembledOverride != null ||
            text.Storyboard != null || text.Extras is { } extras && extras != new VideoPromptExtras() ||
            media.Mode != VideoConditioningMode.FirstFrame || media.FirstFramePath != pending.ImagePath ||
            draft.TransferredImages?.FirstFrame == null ||
            media.LastFramePath != null || media.ResolvedReferenceImages().Count > 0 ||
            media.ResolvedReferenceAudios().Count > 0 || media.ResolvedReferenceVideos().Count > 0 ||
            RetakeParametersChanged(pending, draft.Parameters, independent);
    }

    private static VideoDraftState WithdrawFrame(CreativeShotRetakeDraft pending, VideoDraftState draft)
    {
        // Only the adopted slot belongs to this return. The user may have
        // independently chosen the same file in either position.
        var media = draft.Media;
        if (draft.TransferredImages?.FirstFrame != null && media.FirstFramePath == pending.ImagePath)
            media = media with
            {
                FirstFramePath = null,
                Mode = media.Mode == VideoConditioningMode.FirstFrame ? VideoConditioningMode.Text : media.Mode
            };
        if (draft.TransferredImages?.LastFrame != null && media.LastFramePath == pending.ImagePath)
            media = media with { LastFramePath = null };
        return draft with { Media = media, SourceId = null, Continuation = null, TransferredImages = null };
    }

    public bool WithdrawCreativeRetake(string returnId, Action save)
    {
        if (CreativeShotRetake is not { } pending || pending.ReturnId != returnId) return false;
        var draft = CurrentDraft();
        var previous = HeldDrafts;
        // Applying a draft for editing also normalizes media and resets status.
        // A failed save must leave the original values for autosave and shutdown.
        var media = (ConditioningMode, ReferenceImagePath, ReferenceImagePaths, ReferenceVideoPaths, ReferenceAudioPaths);
        var status = (LastStatus, LastError, UpdatedAt);
        try
        {
            var edited = WithdrawCreativeRetake(returnId);
            save();
            return edited;
        }
        catch
        {
            ApplyDraft(draft);
            (ConditioningMode, ReferenceImagePath, ReferenceImagePaths, ReferenceVideoPaths, ReferenceAudioPaths) = media;
            (LastStatus, LastError, UpdatedAt) = status;
            HeldDrafts = previous;
            CreativeShotRetake = pending;
            throw;
        }
    }

    public bool WithdrawCreativeRetake(string returnId)
    {
        if (CreativeShotRetake is not { } pending || pending.ReturnId != returnId) return false;
        CreativeShotRetake = null;
        // Swapping and starting another take can move the prepared shot away
        // from the first position. Remove only that draft's supplied inputs.
        var held = HeldDrafts.ToList();
        if (!OwnsRetakeDraft(pending))
        {
            var index = Array.FindIndex(HeldDrafts, state => OwnsRetakeDraft(pending, state.Continuation, state.SourceId));
            if (index >= 0)
            {
                var prepared = held[index];
                if (RetakeEdited(pending, prepared, JobOverrides))
                    held[index] = WithdrawFrame(pending, prepared);
                else
                    held.RemoveAt(index);
            }
            HeldDrafts = held.ToArray();
            return false;
        }

        var current = CurrentDraft();
        bool edited = RetakeEdited(pending, current, PreviousDraft?.Parameters);
        if (!edited && held.Count > 0)
        {
            ApplyDraft(held[0]);
            held.RemoveAt(0);
        }
        else
        {
            var withdrawn = WithdrawFrame(pending, current);
            FirstFramePath = withdrawn.Media.FirstFramePath;
            LastFramePath = withdrawn.Media.LastFramePath;
            ConditioningMode = VideoMediaCapabilities.ToId(withdrawn.Media.Mode);
            TransferredImages = withdrawn.TransferredImages;
            DraftContinuation = withdrawn.Continuation;
            DraftSourceId = withdrawn.SourceId;
        }
        HeldDrafts = held.ToArray();
        return edited;
    }
}
