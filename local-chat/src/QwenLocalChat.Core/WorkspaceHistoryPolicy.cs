namespace QwenLocalChat.Core;

/// <summary>
/// Defines which saved work can appear in the recent-work list.
/// The list is a recovery surface, so transient status text and empty drafts do not qualify.
/// </summary>
public static class WorkspaceHistoryPolicy
{
    public static bool HasConversationContent(ConversationSession session)
        => session.Manuscript is { HasWork:true } || session.TaskProgress is { IsEmpty:false }
        || session.DraftReference is not null || !string.IsNullOrWhiteSpace(session.DraftInput)
        || session.DraftAttachmentPaths.Any(path => !string.IsNullOrWhiteSpace(path))
        || session.PendingRecoveries.Any(recovery => recovery.HasContent)
        || session.History.Any(message => message.Role is "user" or "assistant"
            && !string.IsNullOrWhiteSpace(message.Content))
        || session.Transcript.Any(turn => !string.IsNullOrWhiteSpace(turn.Text)
            && (TranscriptPresentationPolicy.CanEdit(turn.Label)
                || TranscriptPresentationPolicy.IsAssistant(turn.Label)));

    public static string? ConversationDraftPreview(ConversationSession session)
    {
        if (!string.IsNullOrWhiteSpace(session.DraftInput))
            return ConversationSession.ShortTitle(session.DraftInput);
        if (session.DraftReference is { } reference)
            return ConversationSession.ShortTitle(reference.Title ?? reference.Excerpt ?? "");
        var draftFile = session.DraftAttachmentPaths.FirstOrDefault(path => !string.IsNullOrWhiteSpace(path));
        if (draftFile is not null) return Path.GetFileName(draftFile);
        if (session.Manuscript?.Parts.FirstOrDefault() is { } section)
            return ConversationSession.ShortTitle(section.Text);
        if (session.TaskProgress is { IsEmpty:false } progress)
            return ConversationSession.ShortTitle(progress.Summary);
        var recovery = session.PendingRecoveries.LastOrDefault(item => item.HasContent);
        if (recovery is null) return null;
        return !string.IsNullOrWhiteSpace(recovery.Input)
            ? ConversationSession.ShortTitle(recovery.Input)
            : Path.GetFileName(recovery.AttachmentPaths.FirstOrDefault(path => !string.IsNullOrWhiteSpace(path)));
    }

    public static string? VideoRecoveryContent(VideoSession session)
        => new[]
        {
            session.DraftPrompt, session.LastPrompt, session.AssembledOverride,
            session.DraftTemplateTitle, session.DraftTemplate, session.ExtraAction,
            session.ExtraIdentity, session.ExtraSound, session.ExtraMusic,
        }.FirstOrDefault(value => !string.IsNullOrWhiteSpace(value))
        ?? Path.GetFileName(new[]
        {
            session.LastOutputPath, session.FirstFramePath, session.LastFramePath,
            session.ReferenceImagePath, session.ReferenceImagePaths?.FirstOrDefault(),
            session.ReferenceVideoPaths?.FirstOrDefault(), session.ReferenceAudioPaths?.FirstOrDefault(),
        }.FirstOrDefault(value => !string.IsNullOrWhiteSpace(value)));

    public static bool HasVideoWork(VideoSession session)
        => !string.IsNullOrWhiteSpace(VideoRecoveryContent(session));

    public static string VideoTitle(VideoSession session)
        => string.IsNullOrWhiteSpace(session.Title) || session.Title == VideoSession.EmptyTitle
            ? VideoSession.SuggestTitle(VideoRecoveryContent(session))
            : session.Title;

    public static bool HasHanhuaWork(HanhuaSession session)
        => !string.IsNullOrWhiteSpace(session.SourcePath) || !string.IsNullOrWhiteSpace(session.JobId);

    // OrderByDescending is stable. Older Hanhua records without a persisted UpdatedAt
    // therefore keep their saved order while later work rises to the top.
    public static IReadOnlyList<T> MostRecent<T>(IEnumerable<T> items, Func<T, bool> qualifies,
        Func<T, DateTimeOffset> updatedAt, int maximum = 7)
        => items.Where(qualifies).OrderByDescending(updatedAt).Take(maximum).ToArray();
}
