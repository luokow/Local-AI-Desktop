namespace QwenLocalChat.Core;

/// <summary>A rewrite is provisional until it passes the same checks as the first answer.</summary>
public sealed record ChatOutputReview(ChatCompletionResult Result, string? Warning = null)
{
    public static async Task<ChatOutputReview> CheckAsync(
        ChatOutputContract? contract,
        ChatCompletionResult draft,
        Func<string, CancellationToken, Task<ChatCompletionResult>> rewrite,
        CancellationToken cancellationToken)
    {
        if (contract is null || cancellationToken.IsCancellationRequested)
            return new(draft);
        if (draft.FinishReason is not (null or "stop") &&
            !(draft.FinishReason == "length" && contract.RepeatedSingleValue(draft.Content)))
            return new(draft);

        var clean = contract.Normalize(draft.Content);
        var issue = contract.Violation(clean);
        if (issue is null && !string.IsNullOrWhiteSpace(clean))
            return new(draft with { Content = clean });
        // A disagreement is for the author to review. A formatting repair
        // must not introduce a new discrepancy in a previously correct reply.
        if (issue is not null && issue==contract.FactWarning(clean)) return new(draft,issue);
        issue ??= "未提供正文";
        try
        {
            var candidate = await rewrite(contract.RepairInstruction(issue), cancellationToken);
            var text = contract.Normalize(candidate.Content);
            if (!cancellationToken.IsCancellationRequested && candidate.FinishReason is (null or "stop")
                && !string.IsNullOrWhiteSpace(text) && contract.Violation(text) is null)
                return new(candidate with { Content = text });
        }
        catch (Exception ex) when (ex is HttpRequestException or OperationCanceledException or InvalidOperationException
                                   or System.Text.Json.JsonException or IOException or KeyNotFoundException)
        {
            // A cancelled or failed repair must not lose the completed first answer.
        }
        return new(draft, issue);
    }
}
