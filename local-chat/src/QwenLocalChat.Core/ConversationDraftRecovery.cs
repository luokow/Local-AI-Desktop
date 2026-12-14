namespace QwenLocalChat.Core;

/// <summary>One failed submission retained separately from the current draft.</summary>
public sealed class ConversationDraftRecovery
{
    public string Input { get; set; } = string.Empty;
    public List<string> AttachmentPaths { get; set; } = [];
    public ChatReference? Reference { get; init; }
    /// <summary>False only for a draft temporarily swapped out by the user.</summary>
    public bool IsFailedSubmission { get; set; } = true;

    public bool HasContent => Reference is not null || !string.IsNullOrWhiteSpace(Input)
        || AttachmentPaths.Any(path => !string.IsNullOrWhiteSpace(path));

    public static ConversationDraftRecovery? FromSubmission(
        string input,
        IReadOnlyList<string>? attachmentPaths,
        bool isFailedSubmission = true, ChatReference? reference = null)
    {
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
