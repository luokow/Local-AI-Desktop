using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

public sealed record ConversationSessionLoadResult(
    bool Restored,
    int SessionCount,
    string? Warning,
    string? CorruptBackupPath)
{
    public string? PreservedEditsPath { get; init; }
}

/// <summary>
/// Persists multi-session workspace (history, transcript, drafts, active id) under data/sessions.json.
/// </summary>
public sealed partial class ConversationSessionStore(string path)
{
    public const int CurrentVersion = 1;

    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = true,
        PropertyNameCaseInsensitive = true,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
    };

    public string Path { get; } = path;
    private bool _readPending;
    public bool HasIdentityConflict { get; private set; }

    public ConversationSessionLoadResult LoadInto(ConversationSessionWorkspace workspace)
        => LoadInto(workspace, backupOnError: true);

    public ConversationSessionLoadResult LoadInto(ConversationSessionWorkspace workspace, bool backupOnError)
    {
        // File.Exists also returns false for denied access. Only a missing file is a first run.
        var previouslyUnread = _readPending;
        _readPending = true;
        HasIdentityConflict = false;
        string? json = null;
        try
        {
            // Keep the same read handle for the exceptional raw copy, including any BOM.
            using var source = File.OpenRead(Path);
            using var reader = new StreamReader(source);
            json = reader.ReadToEnd();
            var document = JsonSerializer.Deserialize<SessionsDocument>(json, JsonOptions)
                ?? throw new JsonException("会话文件内容为空");
            if (document.Sessions is not { Count: > 0 })
                throw new JsonException("会话列表为空");
            var all = document.Sessions.Concat((document.Shelved ?? []).Select(e => e?.Session!)).ToArray();
            HistoryIdentity.RequireUnique(all.Select(s => s?.Id), "对话");
            var activeId = HistoryIdentity.ActiveId(document.Sessions.Select(s => s.Id!), document.ActiveId, "对话");
            string? preserved = null;
            foreach (var session in all)
            {
                var (question, retry) = AmbiguousEdits(session);
                if (!question && !retry) continue;
                // ToSession drops invalid drafts. Preserve the entire input before either
                // kind of edit can be discarded, including during a non-destructive retry.
                preserved ??= PreserveEdits(source);
                if (question) session.QuestionDraft = null;
                if (retry) session.RetryEdit = null;
            }
            var sessions = document.Sessions.Select(ToSession).ToList();
            var shelf = (document.Shelved ?? []).Select(e => e.Map(ToSession)).ToArray();
            workspace.Memory.Load(document.SuppressedMemoryIds ?? []);
            workspace.Shelf.Clear();
            workspace.Shelf.AddRange(shelf);
            workspace.ReplaceAll(sessions, activeId);
            workspace.LoadRules(document.ChatRules ?? []);
            _readPending = false;
            return new(true, sessions.Count, null, null) { PreservedEditsPath = preserved };
        }
        catch (HistoryIdentityException error)
        {
            HasIdentityConflict = true;
            if (!backupOnError) throw;
            workspace.EnsureBootstrap();
            return new(false, workspace.Sessions.Count, error.Message, null);
        }
        catch (Exception error) when (json is null && !previouslyUnread && error is (FileNotFoundException or DirectoryNotFoundException))
        {
            _readPending = false;
            workspace.EnsureBootstrap();
            return new(false, workspace.Sessions.Count, null, null);
        }
        catch (Exception error) when (json is null && backupOnError && error is (IOException or UnauthorizedAccessException or ArgumentException))
        {
            // A different process can deny reads but still allow renaming the original file.
            workspace.EnsureBootstrap();
            return new(false, workspace.Sessions.Count, $"暂时无法读取会话文件，原文件未移动。{error.Message}", null);
        }
        catch (Exception error) when (backupOnError && error is (JsonException or ArgumentException))
        {
            string? backup = null;
            try
            {
                backup = $"{Path}.corrupt-{DateTime.Now:yyyyMMdd-HHmmss}";
                File.Move(Path, backup, overwrite: false);
            }
            catch (Exception backupError) when (backupError is IOException or UnauthorizedAccessException)
            {
                backup = null;
                workspace.EnsureBootstrap();
                return new(false, workspace.Sessions.Count,
                    $"会话文件无法读取且备份失败：{backupError.Message}", null);
            }

            _readPending = false;
            workspace.EnsureBootstrap();
            return new(false, workspace.Sessions.Count,
                $"会话文件损坏，已恢复空会话：{error.Message}", backup);
        }
    }

    private static (bool Question, bool Retry) AmbiguousEdits(SessionDto session)
    {
        // The same user turn normally occurs once in each list, alongside its answer.
        bool Repeated(string? id) => !string.IsNullOrWhiteSpace(id) &&
            (session.History?.Where(m => m.TurnId == id && m.Role?.Trim() == "user").Skip(1).Any() == true
             || session.Transcript?.Where(t => t.TurnId == id && t.Label?.Trim() == "你").Skip(1).Any() == true);
        var questionId = session.QuestionDraft?.TurnId;
        var retryId = session.RetryEdit?.TurnId;
        var question = Repeated(questionId);
        return (question, retryId == questionId ? question : Repeated(retryId));
    }

    private static void RejectLinks(string path)
    {
        var parts = new Stack<string>();
        for (string? part = System.IO.Path.GetFullPath(path); part != null; part = System.IO.Path.GetDirectoryName(part))
            parts.Push(part);
        foreach (var part in parts)
            if ((File.GetAttributes(part) & FileAttributes.ReparsePoint) != 0)
                throw new HistoryIdentityException("对话");
    }

    private static string PreserveEdits(FileStream source)
    {
        try
        {
            source.Position = 0;
            var backup = $"{source.Name}.ambiguous-{Convert.ToHexStringLower(SHA256.HashData(source))}";
            RejectLinks(source.Name);
            if (!File.Exists(backup))
            {
                // Publish only a complete copy. A second reader may have won the race.
                string? temporary = $"{source.Name}.{Guid.NewGuid():N}.tmp";
                var output = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None);
                try
                {
                    using (output)
                    {
                        source.Position = 0;
                        source.CopyTo(output);
                        output.Flush(flushToDisk: true);
                    }
                    try
                    {
                        File.Move(temporary, backup, overwrite: false);
                        temporary = null;
                    }
                    catch (IOException) when (File.Exists(backup)) { }
                }
                finally { if (temporary != null) File.Delete(temporary); }
            }

            // Neither a matching name nor an existing file proves that the edits survived.
            RejectLinks(backup);
            using var copy = File.OpenRead(backup);
            if (copy.Length != source.Length) throw new HistoryIdentityException("对话编辑");
            source.Position = 0;
            Span<byte> expected = stackalloc byte[8192];
            Span<byte> actual = stackalloc byte[8192];
            int count;
            while ((count = source.Read(expected)) != 0)
            {
                copy.ReadExactly(actual[..count]);
                if (!expected[..count].SequenceEqual(actual[..count]))
                    throw new HistoryIdentityException("对话编辑");
            }
            return backup;
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or ArgumentException
            or NotSupportedException or System.Security.SecurityException)
        {
            throw new HistoryIdentityException("对话编辑");
        }
    }

    public void Save(ConversationSessionWorkspace workspace)
    {
        if (workspace.Sessions.Count == 0) return;
        if (HasIdentityConflict) throw new HistoryIdentityException("对话");
        if (_readPending) throw new IOException("请先重新读取原会话文件。");

        var snapshot = workspace.ForPersistence();
        HistoryIdentity.RequireUnique(snapshot.Sessions.Select(s => s?.Id).Concat(workspace.Shelved.Select(e => e.Session.Id)), "对话");
        var document = new SessionsDocument
        {
            Version = CurrentVersion,
            ActiveId = snapshot.ActiveId,
            ChatRules = workspace.ChatRules.ToList(),
            SuppressedMemoryIds = workspace.Memory.Suppressed.Count == 0 ? null : workspace.Memory.Suppressed.ToArray(),
            Sessions = snapshot.Sessions.Select(ToDto).ToList(),
            Shelved = workspace.Shelved.Count == 0 ? null : workspace.Shelved.Select(e => e.Map(ToDto)).ToList(),
        };
        if (document.Sessions.Concat((document.Shelved ?? []).Select(e => e.Session)).Any(session => AmbiguousEdits(session) != (false, false)))
            throw new HistoryIdentityException("对话编辑");

        var directory = System.IO.Path.GetDirectoryName(Path)
            ?? throw new InvalidOperationException("会话路径缺少目录");
        Directory.CreateDirectory(directory);
        var temporary = $"{Path}.{Guid.NewGuid():N}.tmp";
        try
        {
            File.WriteAllText(temporary, JsonSerializer.Serialize(document, JsonOptions));
            File.Move(temporary, Path, overwrite: true);
        }
        finally
        {
            if (File.Exists(temporary))
            {
                try { File.Delete(temporary); } catch { /* best effort */ }
            }
        }
    }

    internal static ConversationSession Branch(ConversationSession source, string title)
    {
        // Reuse the round-trip contract, including nested source lists, revision
        // maps and manuscript undo. No mutable part of the two editors is shared.
        var snapshot = JsonSerializer.Deserialize<SessionDto>(
            JsonSerializer.SerializeToUtf8Bytes(ToDto(source), JsonOptions), JsonOptions)!;
        var fresh = ConversationSession.Create(title);
        snapshot.Id = fresh.Id;
        snapshot.Title = fresh.Title;
        snapshot.IsDefaultTitle = fresh.IsDefaultTitle;
        snapshot.CreatedAt = fresh.CreatedAt;
        snapshot.UpdatedAt = fresh.UpdatedAt;
        snapshot.MemosSessionId = fresh.MemosSessionId;
        // Keep per-turn provenance, never inherit the authority to send new messages.
        snapshot.ApiScopeId = null;
        return ToSession(snapshot);
    }


    // Only keep receipts for answers that still belong to this saved branch.
    // Progress, rules and other private inputs must never become history fields.
    private static Dictionary<string, AnswerEvidence>? Receipts(ConversationSession session)
    {
        Dictionary<string, AnswerEvidence>? records = null;
        foreach (var message in session.History)
            if (message is { Role: "assistant", TurnId: { Length: >0 } id, Evidence: { } record })
                (records ??= new(StringComparer.Ordinal))[id] = record;
        return records;
    }

    private static SessionDto ToDto(ConversationSession session) => new()
    {
        Id = session.Id,
        Title = session.Title,
        IsDefaultTitle = session.IsDefaultTitle,
        CreatedAt = session.CreatedAt,
        UpdatedAt = session.UpdatedAt,
        MemosSessionId = session.MemosSessionId,
        ApiScopeId = session.ApiScopeId,
        LastFinishReason = session.LastFinishReason,
        SystemInstruction = session.SystemInstruction,
        DraftInput = session.DraftInput,
        DraftAttachmentPaths = session.DraftAttachmentPaths,
        DraftReference = session.DraftReference,
        ReviewedCorrection = session.ReviewedCorrection,
        ProgressDismissed = session.ProgressDismissed,
        Manuscript = session.Manuscript is {HasWork:true} ? session.Manuscript : null,
        TaskProgress = session.TaskProgress is {IsEmpty:false} ? session.TaskProgress : null,
        RetryEdit = session.RetryEdit,
        QuestionDraft = session.QuestionDraft,
        Project = session.Project,
        SkippedRuleIds = session.SkippedRuleIds.ToList(),
        Revisions = session.Revisions.ToList(),
        PendingRecoveries = session.PendingRecoveries
            .Where(recovery => recovery.HasContent)
            .Select(recovery => new DraftRecoveryDto
            {
                Input = recovery.Input,
                AttachmentPaths = recovery.AttachmentPaths,
                IsFailedSubmission = recovery.IsFailedSubmission,
                Reference = recovery.Reference,
                ChapterSource = recovery.ChapterSource,
            })
            .ToList(),
        AnswerEvidenceByTurn = Receipts(session),
        History = session.History
            .Select(m => new HistoryMessageDto { Role = m.Role, Content = m.Content, TurnId = m.TurnId,
                Sources = m.Sources, ApiScopeId = m.ApiScopeId, ApiInterrupted = m.ApiInterrupted, ChapterSelection = m.ChapterSelection })
            .ToList(),
        Transcript = session.Transcript
            .Select(t => new TranscriptTurnDto { Label = t.Label, Text = t.Text, TurnId = t.TurnId })
            .ToList(),
        LongForm = session.LongFormPlan is null
            ? null
            : new LongFormPlanDto
            {
                OriginalUserPrompt = session.LongFormPlan.OriginalUserPrompt,
                TargetChars = session.LongFormPlan.TargetChars,
                SegmentChars = session.LongFormPlan.SegmentChars,
                TotalSegments = session.LongFormPlan.TotalSegments,
                CompletedSegments = session.LongFormPlan.CompletedSegments,
            },
    };

    private static ConversationSession ToSession(SessionDto dto)
    {
        var id = dto.Id!;
        var memos = string.IsNullOrWhiteSpace(dto.MemosSessionId)
            ? $"qwen-local-chat-{id}"
            : dto.MemosSessionId.Trim();
        var created = dto.CreatedAt == default ? DateTimeOffset.Now : dto.CreatedAt;
        var updated = dto.UpdatedAt == default ? created : dto.UpdatedAt;
        var history = (dto.History ?? [])
            .Where(m => !string.IsNullOrWhiteSpace(m.Role))
            .Select(m => new ChatMessage(m.Role!.Trim(), m.Content ?? string.Empty) { TurnId = m.TurnId, Sources = m.Sources, ApiScopeId = m.ApiScopeId,
                ApiInterrupted = m.ApiInterrupted, ChapterSelection = m.ChapterSelection,
                Evidence = m.Role == "assistant" && m.TurnId is { Length: >0 } key
                    ? AnswerEvidence.Restore(dto.AnswerEvidenceByTurn?.GetValueOrDefault(key)) : null })
            .ToList();
        var transcript = (dto.Transcript ?? [])
            .Where(t => !string.IsNullOrWhiteSpace(t.Label) && !string.IsNullOrWhiteSpace(t.Text))
            .Select(t => new ConversationTurn(t.Label!.Trim(), t.Text!) { TurnId = t.TurnId })
            .ToList();
        LinkLegacyTurns(history, transcript);
        // Older files have a finish reason only on the last reply, or its saved
        // revision. Keep that boundary even after a new turn or an undo.
        var stoppedEdits = dto.Revisions?.Where(r => r is not null && ChatApiHistory.IsInterrupted(r.Finish))
            .Select(r => r.TurnId).ToHashSet(StringComparer.Ordinal);
        for (var i = 0; i < history.Count; i++)
        {
            var answer = history[i];
            if (answer.Role == "assistant" && answer.ApiScopeId is not null &&
                ((i == history.Count - 1 && ChatApiHistory.IsInterrupted(dto.LastFinishReason))
                 || (answer.TurnId is { } idOfEdit && stoppedEdits?.Contains(idOfEdit) == true)))
                history[i] = answer with { ApiInterrupted = true };
        }
        var title = string.IsNullOrWhiteSpace(dto.Title) ? ConversationSession.DefaultTitle : dto.Title.Trim();
        // Old files have no provenance flag. An untouched empty legacy session is
        // the only safe backward-compatible default; a titled session with content
        // remains literal user/session data even when it says "新会话".
        var isDefaultTitle = dto.IsDefaultTitle
            ?? (title == ConversationSession.DefaultTitle && history.Count == 0 && transcript.Count == 0);
        return new ConversationSession
        {
            Id = id,
            Title = title,
            IsDefaultTitle = isDefaultTitle,
            CreatedAt = created,
            UpdatedAt = updated,
            MemosSessionId = memos,
            ApiScopeId = dto.ApiScopeId,
            LastFinishReason = dto.LastFinishReason,
            SystemInstruction = dto.SystemInstruction ?? string.Empty,
            DraftInput = dto.DraftInput ?? string.Empty,
            DraftReference = dto.DraftReference,
            ReviewedCorrection = dto.ReviewedCorrection,
            ProgressDismissed = dto.ProgressDismissed,
            Manuscript = ChatManuscript.Restore(dto.Manuscript),
            TaskProgress = dto.TaskProgress is { IsEmpty:false } progress
                ? progress.Mode is "use" or "once" or "pause" ? progress : progress with { Mode="pause" } : null,
            Project = dto.Project?.Trim() ?? "",
            SkippedRuleIds = (dto.SkippedRuleIds ?? []).ToHashSet(),
            Revisions = (dto.Revisions ?? []).Where(r => r is { Id.Length: > 0, TurnId.Length: > 0,
                Before: not null, AfterHash.Length: > 0 }).ToList(),
            QuestionDraft = dto.QuestionDraft is { Prompt: not null } draft
                && !string.IsNullOrWhiteSpace(draft.TurnId)
                && history.Count(m => m.Role == "user" && m.TurnId == draft.TurnId) == 1
                && transcript.Count(t => t.Label == "你" && t.TurnId == draft.TurnId) == 1
                && (draft.Replacement is null || (draft.SourcesChanged && draft.Replacement.TurnId == draft.TurnId
                    && draft.Replacement is { Sources: not null, Message: not null }))
                ? draft : null,
            RetryEdit = dto.RetryEdit is { Sources: not null, Message: not null } retry
                && history.Any(m => m.Role == "user" && m.TurnId == retry.TurnId && !string.IsNullOrWhiteSpace(retry.TurnId))
                ? retry : null,
            DraftAttachmentPaths = (dto.DraftAttachmentPaths ?? [])
                .Where(path => !string.IsNullOrWhiteSpace(path))
                .ToList(),
            PendingRecoveries = (dto.PendingRecoveries ?? [])
                .Where(recovery => recovery is not null)
                .Select(recovery => ConversationDraftRecovery.FromSubmission(
                    recovery.Input ?? string.Empty,
                    recovery.AttachmentPaths,
                    recovery.IsFailedSubmission, recovery.Reference, recovery.ChapterSource))
                .Where(recovery => recovery is not null)
                .Cast<ConversationDraftRecovery>()
                .ToList(),
            History = history,
            Transcript = transcript,
            LongFormPlan = dto.LongForm is null
                    || string.IsNullOrWhiteSpace(dto.LongForm.OriginalUserPrompt)
                    || dto.LongForm.TotalSegments < 2
                ? null
                : new LongFormPlan
                {
                    OriginalUserPrompt = dto.LongForm.OriginalUserPrompt.Trim(),
                    TargetChars = Math.Max(200, dto.LongForm.TargetChars),
                    SegmentChars = Math.Clamp(
                        dto.LongForm.SegmentChars <= 0
                            ? LongFormPlanner.SegmentDefaultChars
                            : dto.LongForm.SegmentChars,
                        LongFormPlanner.SegmentMinChars,
                        LongFormPlanner.SegmentMaxChars),
                    TotalSegments = Math.Clamp(dto.LongForm.TotalSegments, 2, 12),
                    CompletedSegments = Math.Clamp(dto.LongForm.CompletedSegments, 0, 12),
                },
        };
    }

    // Never reconstruct a display transcript from raw model input. In a damaged
    // legacy session even equal row counts need not imply a matching conversation.
    private static void LinkLegacyTurns(List<ChatMessage> history, List<ConversationTurn> transcript)
    {
        if (history.Count == 0 || history.Count % 2 != 0 || history.All(m => m.TurnId is not null)) return;
        var rows = transcript.Select((turn, index) => (turn, index))
            .Where(row => row.turn.Label == "你" || TranscriptPresentationPolicy.IsAssistant(row.turn.Label)).ToArray();
        if (rows.Length != history.Count) return;
        bool Aligned(int i) => rows[i].turn.Label == "你" && TranscriptPresentationPolicy.IsAssistant(rows[i + 1].turn.Label)
            && history[i].Role == "user" && history[i + 1].Role == "assistant"
            && history[i + 1].Content == rows[i + 1].turn.Text;

        // Old chats may have kept the prompt and the displayed filename but lost the file body.
        // Only a unique, exact prompt can own an edit. A missing file or a short reply alone is ambiguous.
        bool MissingFileMatches(int index, ChatTurnInput input, bool partialLegacyFiles)
        {
            if (history[index].Sources is not null || input is not { Missing: true, Files: [var file] }
                || string.IsNullOrWhiteSpace(input.Prompt) || (!partialLegacyFiles && input.Prompt != history[index].Content)
                || string.IsNullOrWhiteSpace(file.FileName) || file.FileName.AsSpan().IndexOfAny('\r', '\n') >= 0)
                return false;
            var lf = input.Prompt + "\n\n附件：";
            var crlf = input.Prompt + "\r\n\r\n附件：";
            var visible = rows[index].turn.Text;
            if (visible != lf + file.FileName && visible != crlf + file.FileName) return false;
            // A shifted display row can hide a second copy of the prompt in the saved file blocks.
            var attachedPrefix = partialLegacyFiles
                ? input.Prompt + Environment.NewLine + Environment.NewLine + "<attached_file name=\"" : null;
            for (var i = 0; i < rows.Length; i += 2)
            {
                if (!Aligned(i)) return false;
                if (i == index) continue;
                var other = rows[i].turn.Text;
                if (history[i].Content == input.Prompt || other == input.Prompt
                    || (attachedPrefix is not null && (history[i].Sources?.Prompt == input.Prompt
                        || history[i].Content.StartsWith(attachedPrefix, StringComparison.Ordinal)))
                    || other.StartsWith(lf, StringComparison.Ordinal) || other.StartsWith(crlf, StringComparison.Ordinal))
                    return false;
            }
            return true;
        }

        for (var i = 0; i < rows.Length; i += 2)
        {
            var (question, q) = rows[i];
            var (answer, a) = rows[i + 1];
            if (question.TurnId is not null || answer.TurnId is not null
                || history[i].TurnId is not null || history[i + 1].TurnId is not null
                || !Aligned(i)) continue;
            if (history[i].Content != question.Text)
            {
                var input = ChatTurnInput.Restore(question.Text, history[i], out var partialLegacyFiles);
                if (input is not { Missing: false, Files.Count: > 0 } && !MissingFileMatches(i, input, partialLegacyFiles)) continue;
            }
            var id = Guid.NewGuid().ToString("N");
            history[i] = history[i] with { TurnId = id };
            history[i + 1] = history[i + 1] with { TurnId = id };
            transcript[q] = question with { TurnId = id };
            transcript[a] = answer with { TurnId = id };
        }
    }

    private sealed class SessionsDocument
    {
        [JsonPropertyName("version")]
        public int Version { get; set; } = CurrentVersion;

        [JsonPropertyName("activeId"), JsonConverter(typeof(HistoryIdConverter))]
        public string ActiveId { get; set; } = string.Empty;

        [JsonPropertyName("shelved")]
        public List<HistoryEntry<SessionDto>>? Shelved { get; set; }

        [JsonPropertyName("sessions")]
        public List<SessionDto> Sessions { get; set; } = [];

        [JsonPropertyName("suppressedMemoryIds")]
        public string[]? SuppressedMemoryIds { get; set; }

        [JsonPropertyName("chatRules")]
        public List<ChatRule>? ChatRules { get; set; }
    }

    private sealed class SessionDto
    {
        [JsonPropertyName("id"), JsonConverter(typeof(HistoryIdConverter))]
        public string? Id { get; set; }

        [JsonPropertyName("title")]
        public string? Title { get; set; }

        [JsonPropertyName("isDefaultTitle")]
        public bool? IsDefaultTitle { get; set; }

        [JsonPropertyName("createdAt")]
        public DateTimeOffset CreatedAt { get; set; }

        [JsonPropertyName("updatedAt")]
        public DateTimeOffset UpdatedAt { get; set; }

        [JsonPropertyName("apiScopeId")]
        public string? ApiScopeId { get; set; }

        [JsonPropertyName("memosSessionId")]
        public string? MemosSessionId { get; set; }

        [JsonPropertyName("lastFinishReason")]
        public string? LastFinishReason { get; set; }

        [JsonPropertyName("systemInstruction")]
        public string? SystemInstruction { get; set; }

        [JsonPropertyName("draftInput")]
        public string? DraftInput { get; set; }

        [JsonPropertyName("draftAttachmentPaths")]
        public List<string>? DraftAttachmentPaths { get; set; }

        [JsonPropertyName("draftReference")]
        public ChatReference? DraftReference { get; set; }

        [JsonPropertyName("reviewedCorrection")]
        public string? ReviewedCorrection { get; set; }

        [JsonPropertyName("progressDismissed"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)]
        public bool ProgressDismissed { get; set; }

        [JsonPropertyName("manuscript")]
        public ChatManuscript? Manuscript { get; set; }

        [JsonPropertyName("taskProgress")]
        public ChatProgress? TaskProgress { get; set; }

        [JsonPropertyName("questionDraft")]
        public ChatQuestionDraft? QuestionDraft { get; set; }

        [JsonPropertyName("retryEdit")]
        public ChatEditRetry? RetryEdit { get; set; }

        [JsonPropertyName("project")]
        public string? Project { get; set; }

        [JsonPropertyName("skippedRuleIds")]
        public List<string>? SkippedRuleIds { get; set; }

        [JsonPropertyName("revisions")]
        public List<ChatRevision>? Revisions { get; set; }

        [JsonPropertyName("pendingRecoveries")]
        public List<DraftRecoveryDto>? PendingRecoveries { get; set; }

        [JsonPropertyName("answerEvidence")]
        public Dictionary<string, AnswerEvidence>? AnswerEvidenceByTurn { get; set; }

        [JsonPropertyName("history")]
        public List<HistoryMessageDto>? History { get; set; }

        [JsonPropertyName("transcript")]
        public List<TranscriptTurnDto>? Transcript { get; set; }

        [JsonPropertyName("longForm")]
        public LongFormPlanDto? LongForm { get; set; }
    }

    private sealed class LongFormPlanDto
    {
        [JsonPropertyName("originalUserPrompt")]
        public string? OriginalUserPrompt { get; set; }

        [JsonPropertyName("targetChars")]
        public int TargetChars { get; set; }

        [JsonPropertyName("segmentChars")]
        public int SegmentChars { get; set; }

        [JsonPropertyName("totalSegments")]
        public int TotalSegments { get; set; }

        [JsonPropertyName("completedSegments")]
        public int CompletedSegments { get; set; }
    }

    private sealed class DraftRecoveryDto
    {
        [JsonPropertyName("chapterSource"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
        public string? ChapterSource { get; set; }

        [JsonPropertyName("reference")]
        public ChatReference? Reference { get; set; }

        [JsonPropertyName("input")]
        public string? Input { get; set; }

        [JsonPropertyName("attachmentPaths")]
        public List<string>? AttachmentPaths { get; set; }

        [JsonPropertyName("isFailedSubmission")]
        public bool IsFailedSubmission { get; set; } = true;
    }

    private sealed class HistoryMessageDto
    {
        [JsonPropertyName("sources")]
        public ChatSourceMap? Sources { get; set; }

        [JsonPropertyName("apiScopeId")]
        public string? ApiScopeId { get; set; }

        [JsonPropertyName("apiInterrupted"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)]
        public bool ApiInterrupted { get; set; }

        [JsonPropertyName("chapterSelection"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)]
        public bool ChapterSelection { get; set; }

        [JsonPropertyName("turnId")]
        public string? TurnId { get; set; }

        [JsonPropertyName("role")]
        public string? Role { get; set; }

        [JsonPropertyName("content")]
        public string? Content { get; set; }
    }

    private sealed class TranscriptTurnDto
    {
        [JsonPropertyName("turnId")]
        public string? TurnId { get; set; }

        [JsonPropertyName("label")]
        public string? Label { get; set; }

        [JsonPropertyName("text")]
        public string? Text { get; set; }
    }
}
