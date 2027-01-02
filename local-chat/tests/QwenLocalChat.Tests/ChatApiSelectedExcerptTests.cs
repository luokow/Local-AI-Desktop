using QwenLocalChat.Core;

internal static class ChatApiSelectedExcerptTests
{
    public static void ParameterHistoryBoundary()
    {
        ChatMessage[] past = [new("user", "旧问题") { ApiScopeId = "old", TurnId = "a" },
            new("assistant", "旧回答") { ApiScopeId = "old", TurnId = "a" }];
        if (ChatApiHistory.Build(past, "new", "新问题", 3) is not [{ Content: "新问题" }])
            throw new InvalidOperationException("Changed parameters automatically carried history.");
        var selected = ChatApiHistory.Build(past, "old", "新问题", 1);
        if (selected is not [{ Content: "旧问题" }, { Content: "旧回答" }, { Content: "新问题" }])
            throw new InvalidOperationException("An authorized old scope did not carry the selected complete exchange.");
        if (ChatApiHistory.Build(past, "old", "新问题", 1, new HashSet<string> { "a" }) is not [{ Content: "新问题" }])
            throw new InvalidOperationException("Edited text bypassed the scope boundary.");
    }

    public static void SelectedFile()
    {
        var input = new ChatTurnInput("请整理", [new ChatAttachment("local/file.txt", "file.txt", ChatAttachmentKind.Text, "选中段落")]);
        var wire = input.Build(out var sources);
        if (sources is null || !wire.Contains("选中段落", StringComparison.Ordinal)
            || wire.Contains("未选正文", StringComparison.Ordinal) || wire.Contains("local/file.txt", StringComparison.Ordinal))
            throw new InvalidOperationException("The selected text or source boundary is wrong.");
        var stored = new ChatMessage("user", wire) { Sources = sources };
        var restored = ChatTurnInput.Restore(input.Visible, stored);
        if (restored.Files.Count != 1 || restored.Files[0].TextContent != "选中段落")
            throw new InvalidOperationException("The selected text cannot be recovered from its saved source map.");
        ChatMessage[] prior = [stored with { ApiScopeId = "A", TurnId = "a" },
            new("assistant", "答复") { ApiScopeId = "A", TurnId = "a" }];
        if (ChatApiHistory.Build(prior, "A", "下一问", 3) is not [{ Content: "下一问" }])
            throw new InvalidOperationException("File content was automatically carried into the next request.");
    }

    public static void OneShot()
    {
        var workspace = new ConversationSessionWorkspace();
        var session = workspace.EnsureBootstrap();
        session.Transcript.Add(new("AI", "公开选段。未选秘密。") { TurnId = "ending-one" });
        var quote = ChatReference.From(session, 0, "公开选段。", "raw");
        var outgoing = new ChatTurnInput("请改写", [], quote).ModelText;
        if (!outgoing.Contains("公开选段。", StringComparison.Ordinal)
            || outgoing.Contains("未选秘密", StringComparison.Ordinal))
            throw new InvalidOperationException("The outgoing request did not preserve the exact selection.");
        var rows = ChatApiHistory.Build([], "A", outgoing, 8);
        session.Transcript[0] = new("AI", "之后更改的内容") { TurnId = "ending-one" };
        if (rows[^1].Content != outgoing || rows[^1].Content.Contains("之后更改的内容", StringComparison.Ordinal))
            throw new InvalidOperationException("A later edit changed an already prepared request.");
        var source = new ChatSourceMap("请改写", [], quote);
        ChatMessage[] past = [new("user", outgoing) { ApiScopeId = "A", TurnId = "one", Sources = source },
            new("assistant", "改写结果") { ApiScopeId = "A", TurnId = "one" }];
        if (ChatApiHistory.Build(past, "A", "下一问", 8) is not [{ Content: "下一问" }]
            || ChatApiHistory.Build(past, "B", "下一问", 8) is not [{ Content: "下一问" }])
            throw new InvalidOperationException("An explicitly selected source leaked into a later request.");
    }
}
