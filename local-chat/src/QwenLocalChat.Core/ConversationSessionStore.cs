using System.Text.Json;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

public sealed record ConversationSessionLoadResult(
    bool Restored,
    int SessionCount,
    string? Warning,
    string? CorruptBackupPath);

/// <summary>
/// Persists multi-session workspace (history, transcript, drafts, active id) under data/sessions.json.
/// </summary>
public sealed class ConversationSessionStore(string path)
{
    public const int CurrentVersion = 1;

    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = true,
        PropertyNameCaseInsensitive = true,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
    };

    public string Path { get; } = path;

    public ConversationSessionLoadResult LoadInto(ConversationSessionWorkspace workspace)
    {
        if (!File.Exists(Path))
        {
            workspace.EnsureBootstrap();
            return new(false, workspace.Sessions.Count, null, null);
        }

        try
        {
            var document = JsonSerializer.Deserialize<SessionsDocument>(File.ReadAllText(Path), JsonOptions)
                ?? throw new JsonException("会话文件内容为空");
            var sessions = document.Sessions
                .Select(ToSession)
                .Where(s => s is not null)
                .Cast<ConversationSession>()
                .ToList();
            if (sessions.Count == 0)
                throw new JsonException("会话列表为空");

            var activeId = document.ActiveId;
            if (string.IsNullOrWhiteSpace(activeId) || sessions.All(s => s.Id != activeId))
                activeId = sessions[0].Id;

            workspace.ReplaceAll(sessions, activeId);
            workspace.LoadRules(document.ChatRules ?? []);
            return new(true, sessions.Count, null, null);
        }
        catch (Exception error) when (error is JsonException or IOException or UnauthorizedAccessException or ArgumentException)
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

            workspace.EnsureBootstrap();
            return new(false, workspace.Sessions.Count,
                $"会话文件损坏，已恢复空会话：{error.Message}", backup);
        }
    }

    public void Save(ConversationSessionWorkspace workspace)
    {
        if (workspace.Sessions.Count == 0) return;

        var snapshot = workspace.ForPersistence();
        var document = new SessionsDocument
        {
            Version = CurrentVersion,
            ActiveId = snapshot.ActiveId,
            ChatRules = workspace.ChatRules.ToList(),
            Sessions = snapshot.Sessions.Select(ToDto).ToList(),
        };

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

    private static SessionDto ToDto(ConversationSession session) => new()
    {
        Id = session.Id,
        Title = session.Title,
        IsDefaultTitle = session.IsDefaultTitle,
        CreatedAt = session.CreatedAt,
        UpdatedAt = session.UpdatedAt,
        MemosSessionId = session.MemosSessionId,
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
            })
            .ToList(),
        History = session.History
            .Select(m => new HistoryMessageDto { Role = m.Role, Content = m.Content, TurnId = m.TurnId, Sources = m.Sources })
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

    private static ConversationSession? ToSession(SessionDto dto)
    {
        if (string.IsNullOrWhiteSpace(dto.Id)) return null;
        var id = dto.Id.Trim();
        var memos = string.IsNullOrWhiteSpace(dto.MemosSessionId)
            ? $"qwen-local-chat-{id}"
            : dto.MemosSessionId.Trim();
        var created = dto.CreatedAt == default ? DateTimeOffset.Now : dto.CreatedAt;
        var updated = dto.UpdatedAt == default ? created : dto.UpdatedAt;
        var history = (dto.History ?? [])
            .Where(m => !string.IsNullOrWhiteSpace(m.Role))
            .Select(m => new ChatMessage(m.Role!.Trim(), m.Content ?? string.Empty) { TurnId = m.TurnId, Sources = m.Sources })
            .ToList();
        var transcript = (dto.Transcript ?? [])
            .Where(t => !string.IsNullOrWhiteSpace(t.Label) && !string.IsNullOrWhiteSpace(t.Text))
            .Select(t => new ConversationTurn(t.Label!.Trim(), t.Text!) { TurnId = t.TurnId })
            .ToList();
        LinkLegacyTurns(history, transcript);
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
                .Select(recovery => ConversationDraftRecovery.FromSubmission(
                    recovery.Input ?? string.Empty,
                    recovery.AttachmentPaths,
                    recovery.IsFailedSubmission, recovery.Reference))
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
        for (var i = 0; i < rows.Length; i += 2)
        {
            var (question, q) = rows[i];
            var (answer, a) = rows[i + 1];
            if (question.TurnId is not null || answer.TurnId is not null
                || history[i].TurnId is not null || history[i + 1].TurnId is not null
                || question.Label != "你" || !TranscriptPresentationPolicy.IsAssistant(answer.Label)
                || history[i].Role != "user" || history[i + 1].Role != "assistant"
                || history[i + 1].Content != answer.Text) continue;
            if (history[i].Content != question.Text
                && ChatTurnInput.Restore(question.Text, history[i]) is not { Missing: false, Files.Count: > 0 })
                continue;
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

        [JsonPropertyName("activeId")]
        public string ActiveId { get; set; } = string.Empty;

        [JsonPropertyName("sessions")]
        public List<SessionDto> Sessions { get; set; } = [];

        [JsonPropertyName("chatRules")]
        public List<ChatRule>? ChatRules { get; set; }
    }

    private sealed class SessionDto
    {
        [JsonPropertyName("id")]
        public string? Id { get; set; }

        [JsonPropertyName("title")]
        public string? Title { get; set; }

        [JsonPropertyName("isDefaultTitle")]
        public bool? IsDefaultTitle { get; set; }

        [JsonPropertyName("createdAt")]
        public DateTimeOffset CreatedAt { get; set; }

        [JsonPropertyName("updatedAt")]
        public DateTimeOffset UpdatedAt { get; set; }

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
