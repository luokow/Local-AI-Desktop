using QwenLocalChat.Core;

internal static class ChatAttachmentContextFitterRegressionTests
{
    public static void Run()
    {
        static void Check(bool condition, string message)
        {
            if (!condition) throw new InvalidOperationException(message);
        }

        var attachments = new[]
        {
            new ChatAttachment(@"D:\private\first.txt", "display-first", ChatAttachmentKind.Text, "abcdefghij", Truncated: true),
            new ChatAttachment(@"D:\private\second.md", "display-second", ChatAttachmentKind.Text, new string('b', 500)),
            new ChatAttachment(@"D:\private\third.csv", "display-third", ChatAttachmentKind.Text, "later"),
        };
        var fitted = ChatAttachmentContextFitter.FitAttachmentsAsync(
                [], "请总结", attachments, 180, new LiteralCounter())
            .GetAwaiter().GetResult();

        Check(fitted.PerFileTruncatedFiles.SequenceEqual(["first.txt"]),
            "single-file read-limit notices must use the path basename");
        Check(fitted.ContextTruncatedFiles.SequenceEqual(["second.md"]),
            $"the partially fitted file must be identified separately from the file limit (actual: {string.Join(",", fitted.ContextTruncatedFiles)})");
        Check(fitted.ContextOmittedFiles.SequenceEqual(["third.csv"]),
            "files after a full context must be identified as omitted instead of only counted");
        Check(fitted.HasMissingAttachmentContent && fitted.PromptTokens <= 180,
            "actual tokenizer result must retain missing-file evidence while fitting the budget");

        var complete = ChatAttachmentContextFitter.FitAttachmentsAsync(
                [], "请总结", [attachments[1] with { TextContent = "short" }], 500, new LiteralCounter())
            .GetAwaiter().GetResult();
        Check(!complete.HasMissingAttachmentContent
            && complete.PerFileTruncatedFiles.Count == 0
            && complete.ContextTruncatedFiles.Count == 0
            && complete.ContextOmittedFiles.Count == 0,
            "fully read attachments must not create a warning payload");
    }

    private sealed class LiteralCounter : IPromptTokenCounter
    {
        public Task<int> CountAsync(IReadOnlyList<ChatMessage> messages, CancellationToken cancellationToken = default)
            => Task.FromResult(messages.Sum(message => message.Content.Length));
    }
}
