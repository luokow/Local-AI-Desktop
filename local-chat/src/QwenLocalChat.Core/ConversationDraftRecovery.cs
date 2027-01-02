namespace QwenLocalChat.Core;

/// <summary>One failed submission retained separately from the current draft.</summary>
public sealed class ConversationDraftRecovery
{
    public string Input { get; set; } = string.Empty;
    public List<string> AttachmentPaths { get; set; } = [];
    public ChatReference? Reference { get; init; }
    // A chapter request never becomes an ordinary chat draft with automatic history.
    public string? ChapterSource { get; init; }
    // Only used when first deciding where to restore. Pending items already require a user choice.
    internal bool RequiresSelection { get; init; }
    /// <summary>False only for a draft temporarily swapped out by the user.</summary>
    public bool IsFailedSubmission { get; set; } = true;

    public bool HasContent => Reference is not null || !string.IsNullOrWhiteSpace(Input)
        || AttachmentPaths.Any(path => !string.IsNullOrWhiteSpace(path));

    // The owner must first capture its live composer. A visible editor can also
    // be occupied while its saved draft is empty (expanded or browsing history).
    public bool RestoreOrKeep(ConversationSession owner, bool editorBusy = false)
    {
        if (RequiresSelection || ChapterSource != null || editorBusy || owner.DraftInput.Length != 0
            || owner.DraftAttachmentPaths.Count != 0 || owner.DraftReference is not null)
        {
            owner.PendingRecoveries.Add(this);
            return false;
        }
        owner.DraftInput = Input;
        owner.DraftAttachmentPaths = [.. AttachmentPaths];
        owner.DraftReference = Reference;
        owner.UpdatedAt = DateTimeOffset.Now;
        return true;
    }

    public static ConversationDraftRecovery? FromSubmission(
        string input,
        IReadOnlyList<string>? attachmentPaths,
        bool isFailedSubmission = true, ChatReference? reference = null, string? chapterSource = null)
    {
        if (chapterSource is not null)
            return string.IsNullOrWhiteSpace(input) ? null : new() { Input = input, ChapterSource = chapterSource };
        var recovery = new ConversationDraftRecovery
        {
            Input = input,
            AttachmentPaths = (attachmentPaths ?? [])
                .Where(path => !string.IsNullOrWhiteSpace(path))
                .ToList(),
            IsFailedSubmission = isFailedSubmission,
            Reference = reference,
        };
        return recovery.HasContent ? recovery : null;
    }
}
