using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private readonly HashSet<string> _skipMemoryOnce = new(StringComparer.Ordinal);

    private void SkipPriorContextOnce(ConversationSession owner)
    {
        // Both choices target the next question in this chat. Keep only the last explicit choice.
        _parameterHistoryApprovals.Remove(owner.Id);
        _skipMemoryOnce.Add(owner.Id);
        RebuildChatAttachmentChips();
    }

    private void AddMemorySkipChip()
    {
        var id = _sessions.Active.Id;
        if (!_skipMemoryOnce.Contains(id)) return;
        var chip = MaterialAction(UiLanguage.Pick("下一条忽略旧对话和自动记忆 ×", "Skip history and memory once ×"),
            "AnswerEvidenceSkipChip");
        chip.Click += (_, _) =>
        {
            _skipMemoryOnce.Remove(id);
            if (IsViewingSession(id)) RebuildChatAttachmentChips();
        };
        ChatAttachmentsHost.Items.Add(chip);
    }

    private async void ViewAnswerEvidence_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: TranscriptEntry entry } && entry.IsAssistant && !entry.IsStreaming
            && TranscriptItems.Contains(entry)) await ShowAnswerEvidenceAsync(_sessions.Active, entry.TurnId);
    }

    private static string DescribeWebSelection(AnswerSource item)
    {
        var pasted = item.Kind == "webPasted";
        var note = pasted
            ? UiLanguage.Pick("手动摘录，来源未联网核验。", "Pasted excerpt. Source not verified online.")
            : UiLanguage.Pick("已读取网页。", "Webpage retrieved.");
        if (item.Reason == "edited") note += UiLanguage.Pick(" 用户已整理。", " Edited by you.");
        if (item.Timestamp is > 0 and < 253402300800000L)
            note += "\n" + (pasted ? UiLanguage.Pick("粘贴时间 ", "Pasted ") : UiLanguage.Pick("读取时间 ", "Retrieved "))
                + DateTimeOffset.FromUnixTimeMilliseconds(item.Timestamp.Value).ToLocalTime().ToString("yyyy-MM-dd HH:mm");
        if (!string.IsNullOrWhiteSpace(item.Origin)) note += "\n" + item.Origin;
        return note + "\n" + item.Text;
    }

    private static string DescribeBasis(ConversationSession owner, ChatMessage? answer, ChatMessage? request)
    {
        if (answer?.Evidence is not { } record)
            return UiLanguage.Pick("这条回答没有保存当时的依据，无法确认用过哪些资料。",
                "No source record was saved for this reply.");
        var caption = record.Mode switch
        {
            "apiSingle" => UiLanguage.Pick("只向 API 发送了本次提问。", "Only the current question was sent to the API."),
            "api" => UiLanguage.Pick("API 收到了这条提问及同一连接的近期对话。下方最多列出四条相关提问。",
                "The API received this question and recent turns from the same connection. Up to four previous questions are shown below."),
            "literal" => UiLanguage.Pick("直接从原话取值，未调用模型生成回答。", "Read directly from the source without model generation."),
            "fallback" => UiLanguage.Pick("没有找到对应记录，按你指定的缺省答法回复。", "No match. Used the fallback you requested."),
            "clarify" => UiLanguage.Pick("适用对象或安排待确认，没有代你决定。", "The subject or scope needs clarification."),
            "ignored" => UiLanguage.Pick("本次已忽略旧对话和自动记忆。", "History and automatic memory were skipped."),
            "empty" => UiLanguage.Pick("没有找到适用的自动记忆。", "No matching memory was found."),
            "filtered" => UiLanguage.Pick("已过滤候选记忆，可能涉及停用来源、时间或范围限制。", "Memory was filtered by source, time or scope."),
            "failed" => UiLanguage.Pick("记忆检索未完成，本次没有提供自动记忆。", "Retrieval failed. No automatic memory was supplied."),
            "model" => UiLanguage.Pick("已向模型提供历史资料。无法确认模型采纳了哪一条。", "Memory was supplied. Its influence on the answer is unknown."),
            "manuscript" => UiLanguage.Pick("本次提供了当时的当前稿。没有另存整份稿件。", "The manuscript was supplied. No duplicate was saved."),
            "explicit" => UiLanguage.Pick("本次提供了指定的材料。", "Selected materials were supplied."),
            _ => UiLanguage.Pick("本次没有检索跨会话记忆。", "No cross-chat lookup was made.")
        };
        var lines = new List<string> { caption };
        if (owner.Revisions.Any(r => r.TurnId == answer.TurnId))
            lines.Add(UiLanguage.Pick("回答后来有过修改。下面列出生成时的资料。", "The reply was edited. These are the original inputs."));
        if (request is not null)
        {
            var prompt = request.Sources?.Prompt ?? request.Content;
            if (prompt.Length > 0) lines.Add(UiLanguage.Pick("本次要求", "Request") + "\n" + AnswerSource.Excerpt(prompt));
            if (request.Sources?.Reference is { } reference)
                foreach (var part in reference.Parts())
                    lines.Add(UiLanguage.Pick("指定摘录", "Selected excerpt") + " / " + part.Title + "\n"
                        + (part.IsWeb ? DescribeWebSelection(AnswerSource.WebSelection(part)) : AnswerSource.Excerpt(part.Evidence)));
            if (request.Sources is { } files)
                foreach (var file in files.Files.Select(f => f.Name).Concat(files.ImageNames ?? []))
                    lines.Add(UiLanguage.Pick("附件", "Attachment") + " / " + file);
        }
        foreach (var item in record.Items)
        {
            if (item.Kind is "webRead" or "webPasted")
            {
                lines.Add(DescribeWebSelection(item));
                continue;
            }
            var title = item.Kind switch
            {
                "rule" => UiLanguage.Pick("约定", "Rule"),
                "creative" => UiLanguage.Pick("创作设定", "Story detail"),
                "book" => UiLanguage.Pick("章节与设定", "Chapter and story details"),
                "progress" => UiLanguage.Pick("会话进度", "Progress"),
                "instruction" => UiLanguage.Pick("会话指令", "Chat instruction"),
                _ => UiLanguage.Pick("历史原话", "Earlier message")
            };
            var reason = item.Reason switch
            {
                "current" => UiLanguage.Pick("当前约定", "Current"),
                "temporary" => UiLanguage.Pick("临时安排", "Temporary"),
                "original" or "history" => UiLanguage.Pick("原先约定", "Earlier"),
                "uncertain" => UiLanguage.Pick("待确认", "Unconfirmed"),
                _ => item.Reason
            };
            if (!string.IsNullOrWhiteSpace(reason)) title += " / " + reason;
            if (item.Timestamp is >0 and <253402300800000L)
                title += " / " + DateTimeOffset.FromUnixTimeMilliseconds(item.Timestamp.Value).ToLocalTime().ToString("yyyy-MM-dd HH:mm");
            var origin = item.Kind == "creative" && item.Origin is { Length:>0 } text && text != item.Text
                ? "\n" + UiLanguage.Pick("原话  ", "Source  ") + text : "";
            lines.Add(title + "\n" + item.Text + origin);
        }
        if (record.PriorTurns is { } previous)
        {
            foreach (var id in previous)
            {
                var earlier = owner.History.FirstOrDefault(m => m.Role == "user" && m.TurnId == id);
                if (earlier is null || record.Items.Any(s => s.Origin == earlier.Content)) continue;
                lines.Add(UiLanguage.Pick("当时可见的上文", "Earlier context") + "\n" + AnswerSource.Excerpt(earlier.Content, 260));
            }
        }
        return string.Join("\n\n", lines);
    }

    private async Task ShowAnswerEvidenceAsync(ConversationSession owner, string? id)
    {
        var index = id is null ? -1 : owner.History.FindLastIndex(m => m.Role == "assistant" && m.TurnId == id);
        var answer = index < 0 ? null : owner.History[index];
        var prompt = index < 1 || owner.History[index - 1].TurnId != id ? null : owner.History[index - 1];
        var body = new StackPanel { Spacing = 12 };
        var explanation = Identify(ChatNote(DescribeBasis(owner, answer, prompt)), "AnswerEvidenceBody");
        explanation.TextWrapping = TextWrapping.Wrap;
        body.Children.Add(explanation);
        AppendSavedDocuments(body, prompt);
        var dialog = ChatDialog(UiLanguage.Pick("本次回答依据", "Sources for this reply"), body, "");
        dialog.CloseButtonText = UiLanguage.Pick("关闭", "Close");
        var action = "";
        if (answer is not null && FindGeneration(owner.Id) is null && _shared.ChatQueue.Position(owner.Id) is null)
        {
            var actions = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 };
            var correct = MaterialAction(UiLanguage.Pick("纠正", "Correct"), "AnswerEvidenceCorrect");
            var ignore = MaterialAction(UiLanguage.Pick("本次忽略", "Ignore once"), "AnswerEvidenceIgnore");
            correct.Click += (_, _) => { action = "correct"; dialog.Hide(); };
            ignore.Click += (_, _) => { action = "ignore"; dialog.Hide(); };
            actions.Children.Add(correct);
            actions.Children.Add(ignore);
            body.Children.Add(actions);
            if (!owner.IsTemporary && answer.Evidence?.Items.Any(s => s.Id.Length > 0 && s.Kind is "memory" or "rule") == true)
            {
                var sources = MaterialAction(UiLanguage.Pick("管理记忆与约定…", "Manage sources…"), "AnswerEvidenceSources");
                sources.Click += (_, _) => { action = "sources"; dialog.Hide(); };
                body.Children.Add(sources);
            }
            body.Children.Add(ChatNote(UiLanguage.Pick("纠正会在输入框起草。本次忽略仅跳过下一条的旧对话和自动记忆，保留手选材料和约定。",
                "Correct starts an editable draft. Ignore skips history and automatic memory for the next request only. Selected sources and rules stay in place.")));
        }
        await dialog.ShowAsync();
        if (_disposed || !ReferenceEquals(owner, _sessions.Active) || FindGeneration(owner.Id) is not null
            || _shared.ChatQueue.Position(owner.Id) is not null || index < 0 || owner.History.ElementAtOrDefault(index) != answer) return;
        if (action == "sources") await ShowMemorySourcesAsync(answer?.Evidence);
        else if (action == "ignore")
        {
            SkipPriorContextOnce(owner);
        }
        else if (action == "correct")
        {
            var existing = InputBox.Text;
            var lead = UiLanguage.Pick("更正：", "Correction: ");
            var draft = lead + (existing.Length > 0 ? "\r" + existing : "");
            InputBox.Text = owner.DraftInput = draft;
            InputBox.SelectionStart = lead.Length;
            InputBox.SelectionLength = 0;
            PersistSessions();
        }
        else return;
        InputBox.Focus(FocusState.Programmatic);
    }
}
