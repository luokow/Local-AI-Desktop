using QwenLocalChat.Core;

internal static class VisualManuscriptTests
{
    private static void Check(bool value, string message)
    {
        if (!value) throw new InvalidOperationException(message);
    }

    private static void Reject(Action action, string message)
    {
        try { action(); }
        catch (InvalidOperationException) { return; }
        catch (ArgumentOutOfRangeException) { return; }
        throw new InvalidOperationException(message);
    }

    public static void Run()
    {
        // Same display title and row must remain distinguishable by stable source/session IDs.
        ConversationSession Source(string id, string text) => new()
        {
            Id = id,
            Title = "同名资料",
            IsDefaultTitle = false,
            Transcript = [new("AI", text) { TurnId = id + "-turn" }],
        };
        var first = Source("first", "第一份来源。");
        var second = Source("second", "第二份来源。");
        var third = Source("third", "第三份来源。");

        var book = ChatManuscript.Empty
            .Append(ChatReference.From(first, 0, "第一份来源。", "raw"))
            .Append(ChatReference.From(second, 0, "第二份来源。", "raw"))
            .Append(ChatReference.From(third, 0, "第三份来源。", "raw"));
        var originalIds = book.Parts.Select(part => part.Id).ToArray();
        Check(book.Parts.Select(part => part.Source.SessionId).SequenceEqual(["first", "second", "third"]),
            "same-title sources must not collapse into one manuscript part");
        Check(book.Parts.All(part => part.Source.Resolve([first, second, third]) is not null),
            "visual draft must keep each source snapshot resolvable");

        var reordered = book.Reorder([originalIds[2], originalIds[0], originalIds[1]]);
        Check(reordered.Parts.Select(part => part.Id).SequenceEqual([originalIds[2], originalIds[0], originalIds[1]]),
            "drag-list order was not applied by part identity");
        var restored = reordered.Undo().Undo();
        Check(restored.Parts.Select(part => part.Id).SequenceEqual(originalIds)
            && restored.Parts.Select(part => part.Source.SessionId).SequenceEqual(["first", "second", "third"]),
            "undoing a visual reorder must restore order without losing source linkage");

        var beforeInvalid = book.Text;
        Reject(() => book.Reorder([originalIds[0], originalIds[0], originalIds[2]]),
            "duplicate drag IDs must be rejected");
        Reject(() => book.Reorder([originalIds[0], originalIds[1], "not-a-part"]),
            "unknown drag IDs must be rejected");
        Reject(() => book.Revise(0, "outdated text", []),
            "editing a changed selection must be rejected");
        Reject(() => book.Remove(-1), "invalid removal index must be rejected");
        Check(book.Move(0, -1) == book && book.Text == beforeInvalid
            && book.Parts.Select(part => part.Id).SequenceEqual(originalIds),
            "invalid visual operations must leave the saved manuscript untouched");
    }
}
