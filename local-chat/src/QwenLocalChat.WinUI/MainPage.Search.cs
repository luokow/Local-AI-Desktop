using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Documents;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private string DraftAtSource(ConversationSession owner)
        => owner == _sessions.Active ? ChatDraftText(owner) : owner.DraftInput;

    // Read through the pending autosave without capturing it. Capturing here would
    // make the timer see an unchanged draft and skip its write. Use the same view
    // for history eligibility, generated titles, duplicate labels and body hits.
    private ConversationSession? EditedSearchChat()
    {
        if (!_reading.Workspaces.ChatVisible || _sessions.Sessions.Count == 0) return null;
        var owner = _sessions.Active;
        if (owner.IsTemporary) return null;
        var text = ChatDraftText(owner);
        if (text == owner.DraftInput) return null;
        return new ConversationSession
        {
            Id = owner.Id, Title = owner.Title, IsDefaultTitle = owner.IsDefaultTitle, UpdatedAt = owner.UpdatedAt,
            DraftInput = text, DraftAttachmentPaths = _attachmentPaths, DraftReference = owner.DraftReference,
            Transcript = owner.Transcript, History = owner.History, PendingRecoveries = owner.PendingRecoveries,
            Manuscript = owner.Manuscript, TaskProgress = owner.TaskProgress
        };
    }

    private IEnumerable<ConversationSession> ActivityChats(ConversationSession? edited)
        => edited == null ? _sessions.Sessions : _sessions.Sessions.Select(s => s.Id == edited.Id ? edited : s);

    // Full-text work is deliberately entered only after a non-empty query. The task
    // drawer refreshes once a second, so putting transcript scans in AllActivityItems
    // would turn idle task monitoring into repeated document indexing.
    private IEnumerable<ActivityDrawerItem> SearchActivityItems(string query, ConversationSession? edited)
    {
        // Keep the original title/status route. Full-text search augments it; it
        // must not make queued, failed, or ready work undiscoverable.
        var firstMessageHits = new HashSet<string>(StringComparer.Ordinal);
        foreach (var item in AllActivityItems(tasksOnly: false, edited))
        {
            if (!MatchesSearch(query, item.Title) && !MatchesSearch(query, item.Detail)
                && !(item.Workspace == "image" && MatchesSearch(query, SearchChoiceSummary(item)))) continue;
            // A title taken from the first question and that question describe
            // one hit. Keep the actual jump target and the session's status.
            ConversationTurn? hit = null;
            var chat = item.Workspace != "chat" ? null
                : edited?.Id == item.SessionId ? edited : _sessions.Find(item.SessionId);
            if (chat != null && MatchesSearch(query, item.Title)
                && chat.Transcript.FirstOrDefault(TranscriptPresentationPolicy.IsVisible) is { } first
                && TranscriptPresentationPolicy.CanEdit(first.Label) && MatchesSearch(query, first.Text)
                && (item.Title == first.Text || item.Title == ConversationSession.ShortTitle(first.Text)))
            {
                firstMessageHits.Add(item.SessionId);
                hit = first;
            }
            var draft = hit == null && chat is { IsDefaultTitle: true } && MatchesSearch(query, item.Title)
                && MatchesSearch(query, chat.DraftInput) ? new DraftSearchHit(_sessions.Active.Id, chat.DraftInput, query) : null;
            yield return SearchItem(item.Workspace, item.SessionId, item.Title, item.Glyph, SearchUpdatedAt(item),
                item.Detail, chat == null ? SearchChoiceSummary(item) : ChatSearchSummary(chat),
                hit == null ? -1 : 0, query, turn: hit, draft: draft);
        }

        if (_reading.Workspaces.ChatVisible)
        {
            foreach (var session in WorkspaceHistoryPolicy.MostRecent(ActivityChats(edited),
                WorkspaceHistoryPolicy.HasConversationContent, value => value.UpdatedAt, int.MaxValue))
            {
                var title = DisplayConversationTitle(session);
                if (MatchesSearch(query, session.DraftInput)
                    && (!session.IsDefaultTitle || !MatchesSearch(query, title) || firstMessageHits.Contains(session.Id)))
                    yield return SearchItem("chat", session.Id, title, "\uE8BD", session.UpdatedAt,
                        UiLanguage.Pick("未发送草稿", "Unsent draft"), session.DraftInput, -1, query, "draft",
                        draft: new DraftSearchHit(_sessions.Active.Id, session.DraftInput, query));

                var visibleIndex = 0;
                foreach (var turn in session.Transcript)
                {
                    if (!TranscriptPresentationPolicy.IsVisible(turn)) continue;
                    if ((visibleIndex != 0 || !firstMessageHits.Contains(session.Id)) && MatchesSearch(query, turn.Text))
                        yield return SearchItem("chat", session.Id, title, "\uE8BD", session.UpdatedAt,
                            SearchTurnSource(turn.Label), turn.Text, visibleIndex, query, turn: turn);
                    visibleIndex++;
                }
            }
        }

        if (_shared.Paths is not null && _shared.VideoProfiles is not null && _reading.Workspaces.VideoVisible)
            EnsureVideoPanel();
        if (VideoPanel is not null && _reading.Workspaces.VideoVisible)
            foreach (var session in WorkspaceHistoryPolicy.MostRecent(VideoPanel.Sessions,
                WorkspaceHistoryPolicy.HasVideoWork, value => value.UpdatedAt, int.MaxValue))
            {
                if (MatchesSearch(query, DisplayVideoTitle(session))) continue;
                var match = FirstSearchMatch(query, (UiLanguage.Pick("视频标题", "Video title"), DisplayVideoTitle(session)),
                    (UiLanguage.Pick("视频提示", "Video prompt"), session.DraftPrompt),
                    (UiLanguage.Pick("上次提示", "Last prompt"), session.LastPrompt),
                    (UiLanguage.Pick("成片", "Clip"), session.LastOutputPath),
                    (UiLanguage.Pick("任务提示", "Task note"), session.LastError));
                if (match is { } found)
                    yield return SearchItem("video", session.Id, DisplayVideoTitle(session), "\uE714", session.UpdatedAt,
                        $"{VideoActivityState(session, VideoPanel.IsRunning(session.Id), VideoPanel.IsQueued(session.Id)).Text}  {found.Label}", found.Text, -1, query);
            }

        if (_shared.Paths is not null && _shared.ModelProfiles is not null && _reading.Workspaces.HanhuaVisible)
            EnsureHanhuaPanel();
        if (HanhuaPanel is not null && _reading.Workspaces.HanhuaVisible)
            foreach (var session in WorkspaceHistoryPolicy.MostRecent(HanhuaPanel.Sessions,
                WorkspaceHistoryPolicy.HasHanhuaWork, value => value.UpdatedAt, int.MaxValue))
            {
                if (MatchesSearch(query, DisplayHanhuaTitle(session))) continue;
                // A changed form keeps its current source and live task state,
                // but its old receipt must not be attributed to that new source.
                var fields = new List<(string Label, string? Text)>
                {
                    (UiLanguage.Pick("汉化源", "Translation source"), session.SourcePath)
                };
                if (IsTranslationResultCurrent(session))
                    fields.AddRange(new[]
                    {
                        (UiLanguage.Pick("结果来源", "Result source"), session.ResultSourcePath),
                        (UiLanguage.Pick("结果文件", "Result output"), session.ResultOutputPath),
                        (UiLanguage.Pick("结果说明", "Result note"), session.ResultMessage)
                    });
                var match = FirstSearchMatch(query, fields.ToArray());
                if (match is { } found)
                    yield return SearchItem("hanhua", session.Id, DisplayHanhuaTitle(session), "\uE8C1", session.UpdatedAt,
                        $"{TranslationActivityState(session, HanhuaPanel.IsRunning(session.Id), HanhuaPanel.IsQueued(session.Id)).Text}  {found.Label}", found.Text, -1, query);
            }
    }

    private ActivityDrawerItem SearchItem(string workspace, string sessionId, string title, string glyph,
        DateTimeOffset updatedAt, string source, string? text, int transcriptIndex, string query, string? key = null,
        ConversationTurn? turn = null, DraftSearchHit? draft = null)
    {
        var suffix = key ?? (transcriptIndex >= 0 ? transcriptIndex.ToString(System.Globalization.CultureInfo.InvariantCulture) : "session");
        var preview = SearchPreview(text, query);
        var kind = WorkspaceSearchLabel(workspace);
        var context = workspace == "chat" && source == UiLanguage.Pick("对话记录", "Conversation")
            ? kind : $"{source}  {kind}";
        if (preview == title || text == title)
        {
            preview = transcriptIndex < 0 ? "" : UiLanguage.Pick($"第 {transcriptIndex + 1} 条", $"Message {transcriptIndex + 1}");
        }
        var detail = $"{preview}  {context}  {updatedAt.LocalDateTime:g}".TrimStart();
        return new ActivityDrawerItem
        {
            Workspace = workspace, SessionId = sessionId, Title = title, Detail = detail, Glyph = glyph,
            TranscriptIndex = transcriptIndex, SearchTurn = turn, SearchDraft = draft,
            AutomationId = $"ActivitySearch_{workspace}_{sessionId}_{suffix}",
            AutomationName = $"{title}  {detail}"
        };
    }

    private static string? LastVisibleChatText(ConversationSession session)
        => session.Transcript.LastOrDefault(turn => !string.IsNullOrWhiteSpace(turn.Text) && TranscriptPresentationPolicy.IsVisible(turn))?.Text;

    private static string ChatSearchSummary(ConversationSession session)
        => LastVisibleChatText(session) ?? session.DraftInput;

    private static string SearchTurnSource(string label)
    {
        if (TranscriptPresentationPolicy.IsAssistant(label)) return UiLanguage.Pick("AI 回复", "AI reply");
        if (TranscriptPresentationPolicy.CanEdit(label)) return UiLanguage.Pick("你的消息", "Your message");
        return string.Equals(label, "SYSTEM", StringComparison.OrdinalIgnoreCase)
            ? UiLanguage.Pick("系统提示", "System notice") : label;
    }

    private static bool MatchesSearch(string query, string? value)
        => !string.IsNullOrWhiteSpace(value) && value.Contains(query, StringComparison.CurrentCultureIgnoreCase);

    private static (string Label, string Text)? FirstSearchMatch(string query, params (string Label, string? Text)[] fields)
        => fields.FirstOrDefault(field => MatchesSearch(query, field.Text)) is var match && match.Text is not null
            ? (match.Label, match.Text) : null;

    private static string SearchPreview(string? text, string? query = null)
    {
        var normalized = (text ?? "").ReplaceLineEndings(" ").Trim();
        if (string.IsNullOrWhiteSpace(query)) return ConversationSession.ShortTitle(normalized, 96);
        var index = normalized.IndexOf(query, StringComparison.CurrentCultureIgnoreCase);
        if (index < 0) return ConversationSession.ShortTitle(normalized, 96);
        var start = Math.Max(0, index - 8);
        if (start > 0 && char.IsLowSurrogate(normalized[start])) start--;
        var length = Math.Min(normalized.Length - start, query.Length + 26);
        if (length > 0 && char.IsHighSurrogate(normalized[start + length - 1])) length--;
        return (start > 0 ? "…" : "") + normalized.Substring(start, length).Trim() + (start + length < normalized.Length ? "…" : "");
    }

    private static string WorkspaceSearchLabel(string workspace) => workspace switch
    {
        "image" => UiLanguage.Pick("生图", "Images"),
        "video" => UiLanguage.Pick("视频", "Video"),
        "hanhua" => UiLanguage.Pick("汉化", "Translation"),
        _ => UiLanguage.Pick("对话", "Chat")
    };

    /// <summary>
    /// Returns display-only suffixes for duplicate titles. The persisted title and
    /// identifier are deliberately untouched; callers use this for pickers, landing
    /// cards and history rows that would otherwise offer indistinguishable choices.
    /// A short content/path/prompt preview wins over time, and the stable ID breaks
    /// the rare import case where both the summary and timestamp are the same.
    /// </summary>
    private static IReadOnlyDictionary<string, string> DuplicateChoiceDetails<T>(IEnumerable<T> items,
        Func<T, string> id, Func<T, string> title, Func<T, DateTimeOffset> updatedAt, Func<T, string?> summary,
        Func<T, string>? lookupKey = null, Func<T, bool>? pathSummary = null)
    {
        static string ShortId(string value) => value[..Math.Min(6, value.Length)];

        var result = new Dictionary<string, string>(StringComparer.Ordinal);
        foreach (var group in items.GroupBy(title, StringComparer.CurrentCulture).Where(group => group.Count() > 1))
        {
            var hints = pathSummary == null ? null :
                WorkspaceHistoryPolicy.TranslationPathHints(group.Where(pathSummary).Select(summary));
            string Preview(T item)
            {
                var raw = summary(item);
                return SearchPreview(raw is not null && pathSummary?.Invoke(item) == true
                    && hints!.TryGetValue(raw, out var hint) ? hint : raw);
            }
            var candidates = group.Select(item => new
            {
                Id = id(item),
                Key = lookupKey?.Invoke(item) ?? id(item),
                Time = updatedAt(item),
                Summary = Preview(item)
            }).ToArray();
            var sameSummary = candidates.GroupBy(candidate => candidate.Summary, StringComparer.CurrentCulture)
                .ToDictionary(grouping => grouping.Key, grouping => grouping.Count(), StringComparer.CurrentCulture);
            var sameSummaryMinute = candidates.GroupBy(candidate => (candidate.Summary, Minute: DisplayMinute(candidate.Time)))
                .Where(grouping => grouping.Count() > 1)
                .ToDictionary(grouping => grouping.Key, grouping => grouping.ToLookup(item => ShortId(item.Id), StringComparer.Ordinal));
            foreach (var candidate in candidates)
            {
                var detail = string.IsNullOrWhiteSpace(candidate.Summary)
                    ? UiLanguage.IsEnglish ? $"Updated {candidate.Time.LocalDateTime:g}" : $"更新于 {candidate.Time.LocalDateTime:g}"
                    : candidate.Summary;
                if (candidate.Summary.Length > 0 && sameSummary[candidate.Summary] > 1)
                    detail += UiLanguage.IsEnglish ? $"  Updated {candidate.Time.LocalDateTime:g}" : $"  更新于 {candidate.Time.LocalDateTime:g}";
                if (sameSummaryMinute.TryGetValue((candidate.Summary, DisplayMinute(candidate.Time)), out var prefixes))
                {
                    var prefix = ShortId(candidate.Id);
                    detail += "  " + (prefixes[prefix].Count() > 1 ? candidate.Id : prefix);
                }
                result[candidate.Key] = detail;
            }
        }
        return result;
    }

    private static string DisplayMinute(DateTimeOffset value)
        => value.LocalDateTime.ToString("g", System.Globalization.CultureInfo.CurrentCulture);

    private TranscriptEntry? TranscriptEntryAt(int index, ConversationTurn turn)
    {
        if (index < 0 || index >= TranscriptItems.Count) return null;
        var entry = TranscriptItems[index];
        // AppendSystem normalizes the speaker and does not attach a turn ID.
        var system = string.Equals(turn.Label, "SYSTEM", StringComparison.OrdinalIgnoreCase);
        return entry.Text == turn.Text && (system ? entry.Label == "SYSTEM"
            : entry.Label == turn.Label && entry.TurnId == turn.TurnId) ? entry : null;
    }

    private bool FocusDraftSearchResult(string sessionId, DraftSearchHit hit)
    {
        var text = hit.Text.ReplaceLineEndings("\r");
        var start = System.Globalization.CultureInfo.CurrentCulture.CompareInfo.IndexOf(
            text.AsSpan(), hit.Query.AsSpan(), System.Globalization.CompareOptions.IgnoreCase, out var length);
        return TrySelectChatDraft(sessionId, text, start, length);
    }

    private bool TrySelectChatDraft(string sessionId, string text, int start, int length)
    {
        if (_disposed || SelectedWorkspace != ChatModeItem || IsChatEditorExpanded ||
            _sessions.Active.Id != sessionId || start < 0 || length <= 0 || start > text.Length - length ||
            ChatDraftText(_sessions.Active) != text) return false;
        // Same-session navigation does not reapply the session. Only leave a
        // verified history preview, never replace a hand-edited input or its files.
        if (_chatBrowse?.IsPreview(sessionId, InputBox.Text) == true)
        {
            _chatBrowse = null;
            InputBox.Text = text;
        }
        if (InputBox.Text != text) return false;
        InputBox.Focus(FocusState.Keyboard);
        InputBox.Select(start, length);
        return true;
    }

    private void FocusActivitySearchResult(ActivityDrawerItem item)
    {
        if (item.SearchTurn is not { } turn || _sessions.Active.Id != item.SessionId || SelectedWorkspace != ChatModeItem) return;
        var target = TranscriptEntryAt(item.TranscriptIndex, turn);
        if (target is null) return;
        var query = _activitySearch.Trim();
        var revision = _transcriptRevision;
        var request = ++_transcriptJumpHighlightRequestId;
        ScrollTranscriptToQuestion(target);
        // ScrollIntoView realizes a virtualized message, but only brings its
        // leading edge into view. Locate the actual typeset word after layout.
        void Reveal(int remaining)
        {
            if (_disposed || revision != _transcriptRevision || request != _transcriptJumpHighlightRequestId ||
                _sessions.Active.Id != item.SessionId || _transcriptViewport is not { } viewport) return;
            TranscriptList.UpdateLayout();
            if (TranscriptList.ContainerFromItem(target) is FrameworkElement row &&
                TranscriptList.IndexFromContainer(row) == item.TranscriptIndex &&
                FindSearchLine(row, query, viewport) is { } line)
            {
                if (line.Top < 0 || line.Bottom > viewport.ViewportHeight)
                    viewport.ChangeView(null, Math.Clamp(viewport.VerticalOffset + line.Top -
                        viewport.ViewportHeight / 3, 0, viewport.ScrollableHeight), null, true);
                return;
            }
            if (remaining > 0)
                DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () => Reveal(remaining - 1));
        }
        if (query.Length != 0)
            DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () => Reveal(2));
    }

    private static Windows.Foundation.Rect? FindSearchLine(DependencyObject node, string query, ScrollViewer viewport)
    {
        if (node is UIElement { Visibility: Visibility.Collapsed }) return null;
        if (node is RichTextBlock text && text.ActualHeight > 0)
        {
            foreach (var paragraph in text.Blocks.OfType<Paragraph>())
            foreach (var run in TextRuns(paragraph.Inlines))
            {
                var index = run.Text.IndexOf(query, StringComparison.CurrentCultureIgnoreCase);
                if (index < 0) continue;
                var pointer = run.ContentStart.GetPositionAtOffset(index, LogicalDirection.Forward);
                if (pointer is null) continue;
                var rect = pointer.GetCharacterRect(LogicalDirection.Forward);
                if (!rect.IsEmpty && rect.Height > 0)
                    return text.TransformToVisual(viewport).TransformBounds(rect);
            }
        }
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(node); i++)
            if (FindSearchLine(VisualTreeHelper.GetChild(node, i), query, viewport) is { } line) return line;
        return null;

        static IEnumerable<Run> TextRuns(InlineCollection inlines)
        {
            foreach (var inline in inlines)
                if (inline is Run run) yield return run;
                else if (inline is Span span)
                    foreach (var child in TextRuns(span.Inlines)) yield return child;
        }
    }

    private DateTimeOffset SearchUpdatedAt(ActivityDrawerItem item) => item.Workspace switch
    {
        "image" => _images?.Sessions.FirstOrDefault(s => s.Id == item.SessionId)?.UpdatedAt ?? DateTimeOffset.MinValue,
        "video" => VideoPanel?.Sessions.FirstOrDefault(session => session.Id == item.SessionId)?.UpdatedAt ?? DateTimeOffset.MinValue,
        "hanhua" => HanhuaPanel?.Sessions.FirstOrDefault(session => session.Id == item.SessionId)?.UpdatedAt ?? DateTimeOffset.MinValue,
        _ => _sessions.Find(item.SessionId)?.UpdatedAt ?? DateTimeOffset.MinValue
    };

    private string SearchChoiceSummary(ActivityDrawerItem item) => item.Workspace switch
    {
        "image" => _images?.Sessions.FirstOrDefault(s => s.Id == item.SessionId) is { } image
            ? image.Draft == image.Prompt ? image.Prompt : image.Prompt + "  " + image.Draft : item.Title,
        "video" => VideoPanel?.Sessions.FirstOrDefault(session => session.Id == item.SessionId) is { } video
            ? video.LastPrompt ?? video.DraftPrompt : item.Title,
        "hanhua" => HanhuaPanel?.Sessions.FirstOrDefault(session => session.Id == item.SessionId) is { } translation
            ? IsTranslationResultCurrent(translation)
                ? translation.ResultOutputPath ?? translation.ResultSourcePath ?? translation.SourcePath
                : translation.SourcePath : item.Title,
        _ => _sessions.Find(item.SessionId) is { } chat
            ? ChatSearchSummary(chat) : item.Title
    };

    private ActivityDrawerItem[] AddActivityDistinguishers(ActivityDrawerItem[] items, ConversationSession? edited)
    {
        if (items.Length < 2) return items;
        // Two replies in one chat can have the same clipped preview, role and date.
        var repeats = items.Select((item, index) => (item, index))
            .Where(pair => pair.item.SearchTurn != null)
            .GroupBy(pair => (pair.item.SessionId, pair.item.Detail)).Where(group => group.Count() > 1);
        foreach (var group in repeats)
        foreach (var (item, index) in group)
        {
            var number = item.TranscriptIndex + 1;
            var detail = UiLanguage.Pick($"第 {number} 条", $"Message {number}") + "  " + item.Detail;
            items[index] = item with { Detail = detail, AutomationName = $"{item.Title}  {detail}" };
        }
        var summaries = new Dictionary<string, string>(StringComparer.Ordinal);
        if (_images != null)
            foreach (var image in _images.Sessions)
                summaries[$"image\0{image.Id}"] = image.ApiReceipt ?? (image.Result != null ? $"Seed {image.Result.Seed}" : image.Draft);
        foreach (var chat in ActivityChats(edited))
            summaries[$"chat\0{chat.Id}"] = ChatSearchSummary(chat);
        if (VideoPanel is not null)
            foreach (var video in VideoPanel.Sessions)
                summaries[$"video\0{video.Id}"] = video.LastPrompt ?? video.DraftPrompt;
        if (HanhuaPanel is not null)
            foreach (var translation in HanhuaPanel.Sessions)
                summaries[$"hanhua\0{translation.Id}"] = IsTranslationResultCurrent(translation)
                    ? translation.ResultOutputPath ?? translation.ResultSourcePath ?? translation.SourcePath
                    : translation.SourcePath;
        // Only the dictionary needs the workspace prefix. Never put its NUL separator in a label.
        static string LookupKey(ActivityDrawerItem item) => $"{item.Workspace}\0{item.SessionId}";
        var details = DuplicateChoiceDetails(items.DistinctBy(item => (item.Workspace, item.SessionId)), item => item.SessionId, item => item.Title,
            SearchUpdatedAt, item => summaries.GetValueOrDefault(LookupKey(item)), LookupKey,
            item => item.Workspace == "hanhua");
        return details.Count == 0 ? items : items.Select(item =>
            details.TryGetValue(LookupKey(item), out var detail)
                && !item.Detail.Contains(detail, StringComparison.Ordinal) && item.Title != detail
                ? item with { Detail = $"{item.Detail}  {ActivityDetailLabel(item.Workspace)}{detail}",
                    AutomationName = $"{item.AutomationName}  {ActivityDetailLabel(item.Workspace)}{detail}" }
                : item).ToArray();
    }

    private static string ActivityDetailLabel(string workspace) => workspace switch
    {
        "image" => UiLanguage.Pick("生图：", "Image: "),
        "video" => UiLanguage.Pick("提示：", "Prompt: "),
        "hanhua" => UiLanguage.Pick("文件：", "File: "),
        _ => UiLanguage.Pick("后文：", "Later: ")
    };
}
