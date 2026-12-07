namespace QwenLocalChat.Core;

public sealed record FittedAttachmentMessage(
    string Message,
    int IncludedAttachmentCharacters,
    int OmittedAttachmentCharacters,
    int PromptTokens,
    IReadOnlyList<string> PerFileTruncatedFiles,
    IReadOnlyList<string> ContextTruncatedFiles,
    IReadOnlyList<string> ContextOmittedFiles)
{
    public bool HasMissingAttachmentContent
        => PerFileTruncatedFiles.Count > 0 || ContextTruncatedFiles.Count > 0 || ContextOmittedFiles.Count > 0;
}

/// <summary>Uses the model tokenizer to fit attachment text after system instructions and history are known.</summary>
public static class ChatAttachmentContextFitter
{
    public static async Task<FittedAttachmentMessage> FitAttachmentsAsync(
        IReadOnlyList<ChatMessage> prefix,
        string prompt,
        IReadOnlyList<ChatAttachment> attachments,
        int inputTokenBudget,
        IPromptTokenCounter tokens,
        CancellationToken cancellationToken = default)
    {
        prompt ??= string.Empty;
        var readable = (attachments ?? []).Where(item => item.HasTextForModel).ToArray();
        var perFileTruncated = readable.Where(item => item.Truncated).Select(BaseName).ToArray();
        async Task<int> CountAsync(IReadOnlyList<ChatAttachment> candidate)
            => await tokens.CountAsync(prefix.Append(new ChatMessage("user", ChatAttachmentComposer.BuildModelMessage(prompt, candidate))).ToArray(), cancellationToken);

        var fullTokens = await CountAsync(readable);
        if (fullTokens <= inputTokenBudget)
            return new(ChatAttachmentComposer.BuildModelMessage(prompt, readable), readable.Sum(item => item.TextContent!.Length), 0, fullTokens,
                perFileTruncated, [], []);
        if (await CountAsync([]) > inputTokenBudget)
            throw new InvalidOperationException("当前问题和系统上下文已占满模型窗口，请缩短输入、减少记忆召回或增大上下文窗口。");

        var fitted = new List<ChatAttachment>();
        var contextTruncated = new List<string>();
        var contextOmitted = new List<string>();
        for (var index = 0; index < readable.Length; index++)
        {
            var item = readable[index];
            var withFull = fitted.Append(item).ToArray();
            if (await CountAsync(withFull) <= inputTokenBudget)
            {
                fitted.Add(item);
                continue;
            }
            var text = item.TextContent!;
            var low = 0;
            var high = text.Length;
            while (low < high)
            {
                var middle = low + (high - low + 1) / 2;
                var clipped = item with { TextContent = text[..middle], Truncated = middle < text.Length };
                if (await CountAsync(fitted.Append(clipped).ToArray()) <= inputTokenBudget) low = middle;
                else high = middle - 1;
            }
            if (low > 0)
            {
                fitted.Add(item with { TextContent = text[..low], Truncated = true });
                contextTruncated.Add(BaseName(item));
            }
            else
            {
                contextOmitted.Add(BaseName(item));
            }
            contextOmitted.AddRange(readable.Skip(index + 1).Select(BaseName));
            break;
        }
        var message = ChatAttachmentComposer.BuildModelMessage(prompt, fitted);
        var actualTokens = await tokens.CountAsync(prefix.Append(new ChatMessage("user", message)).ToArray(), cancellationToken);
        var included = fitted.Sum(item => item.TextContent!.Length);
        var total = readable.Sum(item => item.TextContent!.Length);
        return new(message, included, total - included, actualTokens,
            perFileTruncated, contextTruncated, contextOmitted);
    }

    private static string BaseName(ChatAttachment attachment)
    {
        var name = Path.GetFileName(attachment.Path);
        return string.IsNullOrWhiteSpace(name) ? attachment.FileName : name;
    }
}
