namespace QwenLocalChat.Core;

/// <summary>
/// Truncates a thread from a user turn so the client can replace that question and regenerate.
/// </summary>
public static class ConversationEdit
{
    public sealed record Result(
        IReadOnlyList<ChatMessage> History,
        IReadOnlyList<ConversationTurn> Transcript,
        string ModelUserText,
        string VisibleUserText,
        ChatTurnInput Input);

    /// <summary>
    /// The persisted conversation immediately before a regeneration replaces an
    /// earlier turn.  The caller keeps this until the replacement receives a
    /// response, so a startup or transport failure cannot erase later turns.
    /// </summary>
    public sealed record RegenerationRollback(
        IReadOnlyList<ChatMessage> History,
        IReadOnlyList<ConversationTurn> Transcript,
        string? LastFinishReason,
        LongFormPlan? LongFormPlan)
    {
        internal string? EditedTurnId { get; init; }
        internal bool ApiEdit { get; init; }
        public ChatEditRetry? Retry { get; init; }

        // A composer draft follows connection changes. An API edit must be
        // explicitly picked up before it can become an ordinary new question.
        public ConversationDraftRecovery? RecoverDraft(string? text) =>
            Retry is null && !string.IsNullOrWhiteSpace(text)
                ? new() { Input = text, RequiresSelection = ApiEdit }
                : null;
    }

    public static RegenerationRollback CaptureRollback(ConversationSession session)
        => new(
            session.History.ToArray(),
            session.Transcript.ToArray(),
            session.LastFinishReason,
            session.LongFormPlan);

    public static RegenerationRollback CaptureRollback(ConversationSession session, string? turnId, ChatTurnInput input)
        => CaptureRollback(session) with
        {
            EditedTurnId = turnId,
            ApiEdit = session.ApiScopeId is not null,
            Retry = ChatEditRetry.Create(turnId, input)
        };

    public static void RestoreRollback(ConversationSession session, RegenerationRollback rollback)
    {
        session.History = rollback.History.ToList();
        session.Transcript = rollback.Transcript.ToList();
        session.LastFinishReason = rollback.LastFinishReason;
        session.LongFormPlan = rollback.LongFormPlan;
        if (rollback.Retry is { } retry) session.RetryEdit = retry;
        // Retire only this turn's earlier materials.
        else if (session.RetryEdit is { } previous && previous.TurnId == rollback.EditedTurnId)
            session.RetryEdit = null;
        session.UpdatedAt = DateTimeOffset.Now;
    }

    public static bool CanEdit(string? label)
        => TranscriptPresentationPolicy.CanEdit(label);

    public static bool TryPrepareRegenerate(
        IReadOnlyList<ChatMessage> history,
        IReadOnlyList<ConversationTurn> transcript,
        string originalVisibleUserText,
        int occurrenceFromEnd,
        string newUserText,
        out Result? result,
        out string? error,
        string? turnId = null,
        ChatTurnInput? editedMaterials = null)
    {
        result = null;
        error = null;
        history ??= [];
        transcript ??= [];
        if (occurrenceFromEnd < 0)
        {
            error = "要编辑的提问位置无效。";
            return false;
        }

        var transcriptIndex = turnId is null
            ? FindUserTranscriptIndex(transcript, originalVisibleUserText, occurrenceFromEnd)
            : FindUserById(transcript, turnId);
        if (transcriptIndex < 0)
        {
            error = "找不到要编辑的提问。";
            return false;
        }

        var historyIndex = MapHistoryUserIndex(history, transcript, transcriptIndex);
        if (historyIndex < 0)
        {
            error = "这条提问无法对应到模型历史，不能重新生成。";
            return false;
        }

        if (ChapterHistory.RequiresReview(history, historyIndex))
        {
            error = "这条提问只批准发送一次。请在原章节重新选段并核对本次要求。";
            return false;
        }

        var edited = (newUserText ?? "").Trim();
        var originalVisible = originalVisibleUserText ?? "";
        var originalModel = history[historyIndex].Content ?? "";
        var original = ChatTurnInput.Restore(originalVisible, history[historyIndex]);
        var unchanged = editedMaterials is null && string.Equals(edited, originalVisible.Trim(), StringComparison.Ordinal);
        var input = unchanged ? original : (editedMaterials ?? original) with { Prompt = edited };
        if (input.Files.Any(f => f.Kind == ChatAttachmentKind.Image && !f.IsReadable))
        {
            error = "历史仅保留图片名称，请重选图片或移除后再发送。";
            return false;
        }
        if (input.Missing && !(unchanged && originalModel.Contains("<attached_file name=", StringComparison.Ordinal)
                && originalModel.EndsWith("</attached_file>", StringComparison.Ordinal)))
        {
            error = "缺少附件正文，请重新选择文件或移除缺件后再发送。";
            return false;
        }
        var modelText = unchanged ? originalModel : input.ModelText;
        var visibleText = unchanged ? originalVisible : input.Visible;
        if (string.IsNullOrWhiteSpace(modelText))
        {
            error = "修改后的提问不能为空。";
            return false;
        }

        result = new Result(
            history.Take(historyIndex).ToArray(),
            transcript.Take(transcriptIndex).ToArray(),
            modelText,
            visibleText,
            input);
        return true;
    }

    public static int FindUserTranscriptIndex(
        IReadOnlyList<ConversationTurn> transcript,
        string visibleUserText,
        int occurrenceFromEnd)
    {
        var seen = 0;
        for (var i = transcript.Count - 1; i >= 0; i--)
        {
            if (transcript[i].Label != "你") continue;
            if (!string.Equals(transcript[i].Text, visibleUserText, StringComparison.Ordinal)) continue;
            if (seen == occurrenceFromEnd) return i;
            seen++;
        }
        return -1;
    }

    private static int FindUserById(IReadOnlyList<ConversationTurn> transcript, string id)
    {
        var match = -1;
        for (var i = 0; i < transcript.Count; i++)
        {
            if (transcript[i].Label != "你" || transcript[i].TurnId != id) continue;
            if (match >= 0) return -1;
            match = i;
        }
        return match;
    }

    public static ChatTurnInput? GetInput(ConversationSession session, string? turnId, string visible, int occurrenceFromEnd)
    {
        var index = turnId is null ? FindUserTranscriptIndex(session.Transcript, visible, occurrenceFromEnd)
            : FindUserById(session.Transcript, turnId);
        var model = index < 0 ? -1 : MapHistoryUserIndex(session.History, session.Transcript, index);
        return model < 0 ? null : ChatTurnInput.Restore(visible, session.History[model]);
    }

    private static int MapHistoryUserIndex(
        IReadOnlyList<ChatMessage> history,
        IReadOnlyList<ConversationTurn> transcript,
        int transcriptIndex)
    {
        if (transcript[transcriptIndex].TurnId is { } id)
        {
            var hits = history.Select((message, i) => (message, i))
                .Where(row => row.message.Role == "user" && row.message.TurnId == id).Take(2).ToArray();
            return hits.Length == 1 ? hits[0].i : -1;
        }
        // Legacy files may have an orphan answer at the start and a cancelled
        // question at the end. Counting only the user rows silently pairs the
        // wrong source with an edit. Do not change or "repair" these on load.
        var rows = transcript.Select((turn, index) => (turn, index))
            .Where(row => row.turn.Label == "你" || TranscriptPresentationPolicy.IsAssistant(row.turn.Label))
            .ToArray();
        if (rows.Length != history.Count || rows.Length % 2 != 0) return -1;
        var result = -1;
        for (var i = 0; i < rows.Length; i += 2)
        {
            var question = rows[i].turn;
            if (question.Label != "你" || !TranscriptPresentationPolicy.IsAssistant(rows[i + 1].turn.Label)
                || history[i].Role != "user" || history[i + 1].Role != "assistant"
                || history[i + 1].Content != rows[i + 1].turn.Text) return -1;
            if (rows[i].index == transcriptIndex && history[i].TurnId is null)
            {
                // Identical short replies are common. A position and reply alone
                // cannot pair two different prompts. Attachment labels have a
                // separate reconstruction path, including missing-file recovery.
                if (history[i].Content != question.Text
                    && ChatTurnInput.Restore(question.Text,history[i]).Files.Count == 0) return -1;
                result = i;
            }
        }
        return result;
    }
}
