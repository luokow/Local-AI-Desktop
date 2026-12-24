using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Documents;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    // Full-text work is deliberately entered only after a non-empty query. The task
    // drawer refreshes once a second, so putting transcript scans in AllActivityItems
    // would turn idle task monitoring into repeated document indexing.
    private IEnumerable<ActivityDrawerItem> SearchActivityItems(string query)
    {
        // Keep the original title/status route. Full-text search augments it; it
        // must not make queued, failed, or ready work undiscoverable.
        var firstMessageHits = new HashSet<string>(StringComparer.Ordinal);
        foreach (var item in AllActivityItems(tasksOnly: false))
        {
            if (!MatchesSearch(query, item.Title) && !MatchesSearch(query, item.Detail)) continue;
            // A title taken from the first question and that question describe
            // one hit. Keep the actual jump target and the session's status.
            var index = -1;
            if (item.Workspace == "chat" && MatchesSearch(query, item.Title)
                && _sessions.Find(item.SessionId)?.Transcript.FirstOrDefault() is { } first
                && TranscriptPresentationPolicy.CanEdit(first.Label) && MatchesSearch(query, first.Text)
                && (item.Title == first.Text || item.Title == ConversationSession.ShortTitle(first.Text)))
            {
                firstMessageHits.Add(item.SessionId);
                index = 0;
            }
            yield return SearchItem(item.Workspace, item.SessionId, item.Title, item.Glyph, SearchUpdatedAt(item),
                item.Detail, SearchChoiceSummary(item), index, query);
        }

        if (_reading.Workspaces.ChatVisible)
        {
            foreach (var session in WorkspaceHistoryPolicy.MostRecent(_sessions.Sessions,
                WorkspaceHistoryPolicy.HasConversationContent, value => value.UpdatedAt, int.MaxValue))
            {
                var title = DisplayConversationTitle(session);
                if (MatchesSearch(query, session.DraftInput) && !MatchesSearch(query, title))
                    yield return SearchItem("chat", session.Id, title, "\uE8BD", session.UpdatedAt,
                        UiLanguage.Pick("未发送草稿", "Unsent draft"), session.DraftInput, -1, query, "draft");

                var visibleIndex = 0;
                foreach (var turn in session.Transcript)
                {
                    if (string.Equals(turn.Label, "SYSTEM", StringComparison.OrdinalIgnoreCase)
                        && (SystemNoticePolicy.IsModelLifecycleNotice(turn.Text)
                            || SystemNoticePolicy.IsEmptySessionPlaceholder(turn.Label, turn.Text)))
                        continue;
                    if ((visibleIndex != 0 || !firstMessageHits.Contains(session.Id)) && MatchesSearch(query, turn.Text))
                        yield return SearchItem("chat", session.Id, title, "\uE8BD", session.UpdatedAt,
                            TranscriptPresentationPolicy.IsAssistant(turn.Label) ? UiLanguage.Pick("AI 回复", "AI reply") : UiLanguage.Pick("你的消息", "Your message"),
                            turn.Text, visibleIndex, query);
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
        DateTimeOffset updatedAt, string source, string? text, int transcriptIndex, string query, string? key = null)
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
            TranscriptIndex = transcriptIndex, AutomationId = $"ActivitySearch_{workspace}_{sessionId}_{suffix}",
            AutomationName = $"{title}  {detail}"
        };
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
        Func<T, string> id, Func<T, string> title, Func<T, DateTimeOffset> updatedAt, Func<T, string?> summary)
    {
        var result = new Dictionary<string, string>(StringComparer.Ordinal);
        foreach (var group in items.GroupBy(title, StringComparer.CurrentCulture).Where(group => group.Count() > 1))
        {
            var candidates = group.Select(item => new
            {
                Id = id(item),
                Time = updatedAt(item),
                Summary = SearchPreview(summary(item))
            }).ToArray();
            var sameSummary = candidates.GroupBy(candidate => candidate.Summary, StringComparer.CurrentCulture)
                .ToDictionary(grouping => grouping.Key, grouping => grouping.Count(), StringComparer.CurrentCulture);
            var sameSummaryMinute = candidates.GroupBy(candidate => (candidate.Summary, Minute: DisplayMinute(candidate.Time)))
                .ToDictionary(grouping => grouping.Key, grouping => grouping.Count());
            foreach (var candidate in candidates)
            {
                var detail = string.IsNullOrWhiteSpace(candidate.Summary)
                    ? UiLanguage.IsEnglish ? $"Updated {candidate.Time.LocalDateTime:g}" : $"更新于 {candidate.Time.LocalDateTime:g}"
                    : candidate.Summary;
                if (candidate.Summary.Length > 0 && sameSummary[candidate.Summary] > 1)
                    detail += UiLanguage.IsEnglish ? $"  Updated {candidate.Time.LocalDateTime:g}" : $"  更新于 {candidate.Time.LocalDateTime:g}";
                if (sameSummaryMinute[(candidate.Summary, DisplayMinute(candidate.Time))] > 1)
                    detail += $"  {candidate.Id[..Math.Min(6, candidate.Id.Length)]}";
                result[candidate.Id] = detail;
            }
        }
        return result;
    }

    private static string DisplayMinute(DateTimeOffset value)
        => value.LocalDateTime.ToString("g", System.Globalization.CultureInfo.CurrentCulture);

    private void FocusActivitySearchResult(ActivityDrawerItem item)
    {
        if (item.Workspace != "chat" || item.TranscriptIndex < 0 || _sessions.Active.Id != item.SessionId) return;
        var target = item.TranscriptIndex < TranscriptItems.Count ? TranscriptItems[item.TranscriptIndex] : null;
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
        "video" => VideoPanel?.Sessions.FirstOrDefault(session => session.Id == item.SessionId)?.UpdatedAt ?? DateTimeOffset.MinValue,
        "hanhua" => HanhuaPanel?.Sessions.FirstOrDefault(session => session.Id == item.SessionId)?.UpdatedAt ?? DateTimeOffset.MinValue,
        _ => _sessions.Find(item.SessionId)?.UpdatedAt ?? DateTimeOffset.MinValue
    };

    private string SearchChoiceSummary(ActivityDrawerItem item) => item.Workspace switch
    {
        "video" => VideoPanel?.Sessions.FirstOrDefault(session => session.Id == item.SessionId) is { } video
            ? video.LastPrompt ?? video.DraftPrompt : item.Title,
        "hanhua" => HanhuaPanel?.Sessions.FirstOrDefault(session => session.Id == item.SessionId) is { } translation
            ? IsTranslationResultCurrent(translation)
                ? translation.ResultOutputPath ?? translation.ResultSourcePath ?? translation.SourcePath
                : translation.SourcePath : item.Title,
        _ => _sessions.Find(item.SessionId) is { } chat
            ? chat.Transcript.LastOrDefault()?.Text ?? chat.DraftInput : item.Title
    };

    private ActivityDrawerItem[] AddActivityDistinguishers(ActivityDrawerItem[] items)
    {
        if (items.Length < 2) return items;
        var summaries = new Dictionary<string, string>(StringComparer.Ordinal);
        foreach (var chat in _sessions.Sessions)
            summaries[$"chat\0{chat.Id}"] = chat.Transcript.LastOrDefault()?.Text ?? chat.DraftInput;
        if (VideoPanel is not null)
            foreach (var video in VideoPanel.Sessions)
                summaries[$"video\0{video.Id}"] = video.LastPrompt ?? video.DraftPrompt;
        if (HanhuaPanel is not null)
            foreach (var translation in HanhuaPanel.Sessions)
                summaries[$"hanhua\0{translation.Id}"] = IsTranslationResultCurrent(translation)
                    ? translation.ResultOutputPath ?? translation.ResultSourcePath ?? translation.SourcePath
                    : translation.SourcePath;
        var details = DuplicateChoiceDetails(items.DistinctBy(item => (item.Workspace, item.SessionId)), item => $"{item.Workspace}\0{item.SessionId}", item => item.Title,
            SearchUpdatedAt, item => summaries.GetValueOrDefault($"{item.Workspace}\0{item.SessionId}"));
        return details.Count == 0 ? items : items.Select(item =>
            details.TryGetValue($"{item.Workspace}\0{item.SessionId}", out var detail)
                && !item.Detail.Contains(detail, StringComparison.Ordinal) && item.Title != detail
                ? item with { Detail = $"{item.Detail}  {ActivityDetailLabel(item.Workspace)}{detail}",
                    AutomationName = $"{item.AutomationName}  {ActivityDetailLabel(item.Workspace)}{detail}" }
                : item).ToArray();
    }

    private static string ActivityDetailLabel(string workspace) => workspace switch
    {
        "video" => UiLanguage.Pick("提示：", "Prompt: "),
        "hanhua" => UiLanguage.Pick("文件：", "File: "),
        _ => UiLanguage.Pick("后文：", "Later: ")
    };
}
