using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Automation;

namespace QwenLocalChat_WinUI;

public sealed record GlossaryEntryView(int LineIndex, string Source, string Translation, string Notice)
{
    public string Display => $"{Source} = {Translation}";
    public override string ToString() => Display;
    public Visibility NoticeVisibility => string.IsNullOrWhiteSpace(Notice) ? Visibility.Collapsed : Visibility.Visible;
}

public sealed partial class HanhuaPanel
{
    private readonly List<GlossaryEntryView> _glossaryEntries = [];
    private int? _editingGlossaryLine;
    private string? _glossaryOwner;
    // WinUI may deliver TextChanged after the binding operation has already returned.
    private string? _boundGlossaryText;
    private sealed record GlossaryDraft(string Search, string Source, string Translation,
        int? Row, string Original, string? UnsavedBulk);
    private readonly Dictionary<string, GlossaryDraft> _glossaryDrafts = new(StringComparer.Ordinal);

    // The single-term editor and search are transient. Only confirmed terms belong in a task or queue.
    private void RestoreGlossaryEditor(string id, string glossary)
    {
        // Rebinding the same task (e.g. Revert edits) deliberately restores its committed form.
        if (_glossaryOwner is { } previous && previous != id
            && _sessions.Sessions.FirstOrDefault(s => s.Id == previous) is { } owner)
        {
            var search = HanhuaGlossarySearchBox.Text;
            var source = HanhuaGlossarySourceBox.Text;
            var translation = HanhuaGlossaryTranslationBox.Text;
            var bulk = ActiveGlossary;
            string? unsaved = bulk.Length > MaxGlossaryCharacters ? HanhuaGlossaryBox.Text : null;
            int? row = null;
            if (_editingGlossaryLine is { } index && unsaved is null)
            {
                // Saving the task drops blank lines. Keep the original ordinal among the remaining lines.
                row = GlossaryLines(HanhuaGlossaryBox.Text)
                    .Take(index).Count(line => !string.IsNullOrWhiteSpace(line));
            }
            if (search.Length + source.Length + translation.Length > 0 || row is not null || unsaved is not null)
                _glossaryDrafts[previous] = new(search, source, translation, row, unsaved is null ? bulk : owner.Glossary, unsaved);
        }

        _glossaryOwner = id;
        _glossaryDrafts.Remove(id, out var draft);
        ClearGlossaryLineSelection();
        _suppressGlossary = true;
        try
        {
            var unchanged = draft?.Original == glossary;
            HanhuaGlossaryBox.Text = unchanged ? draft?.UnsavedBulk ?? glossary : glossary;
            _boundGlossaryText = GlossaryLineEndings(HanhuaGlossaryBox.Text);
            HanhuaGlossarySearchBox.Text = draft?.Search ?? "";
            HanhuaGlossarySourceBox.Text = draft?.Source ?? "";
            HanhuaGlossaryTranslationBox.Text = draft?.Translation ?? "";
            // A replaced task glossary must not redirect an update to a different row.
            if (unchanged) _editingGlossaryLine = draft?.Row;
        }
        finally { _suppressGlossary = false; }
        RefreshGlossaryEntries();
    }

    private static string GlossaryLimitNotice => UiLanguage.Pick(
        $"未保存，最多 {MaxGlossaryCharacters:N0} 个字符。", $"Not saved. Limit: {MaxGlossaryCharacters:N0} characters.");

    private void SetGlossaryNotice(string text, string? detail = null)
    {
        HanhuaGlossaryEntryStatus.Text = text;
        ToolTipService.SetToolTip(HanhuaGlossaryEntryStatus, detail);
        AutomationProperties.SetHelpText(HanhuaGlossaryEntryStatus, detail ?? "");
    }

    private void RefreshGlossaryEntries()
    {
        if (HanhuaGlossaryList is null) return;
        HanhuaGlossarySearchBox.PlaceholderText = UiLanguage.Pick("搜索原文或译名", "Search source or translation");
        HanhuaGlossarySourceBox.Header = UiLanguage.Pick("原文", "Source");
        HanhuaGlossarySourceBox.PlaceholderText = UiLanguage.Pick("原文", "Source");
        HanhuaGlossaryTranslationBox.Header = UiLanguage.Pick("译名", "Translation");
        HanhuaGlossaryTranslationBox.PlaceholderText = UiLanguage.Pick("固定译名", "Fixed translation");
        HanhuaGlossaryNewEntryButton.Content = UiLanguage.Pick("新建条目", "New term");
        HanhuaGlossaryDeleteEntryButton.Content = UiLanguage.Pick("删除条目", "Delete term");
        HanhuaGlossaryBulkTextLabel.Text = UiLanguage.Pick("批量文本（兼容原格式）", "Bulk text (original format)");
        HanhuaGlossarySaveEntryButton.Content = _editingGlossaryLine is null
            ? UiLanguage.Pick("保存条目", "Save term") : UiLanguage.Pick("更新条目", "Update term");
        if (HanhuaGlossaryBox.Text.Length > MaxGlossaryCharacters && ActiveGlossary.Length > MaxGlossaryCharacters)
        {
            HanhuaGlossaryList.ItemsSource = null;
            _glossaryEntries.Clear();
            SetGlossaryNotice(GlossaryLimitNotice);
            return;
        }
        var lines = GlossaryLines(HanhuaGlossaryBox.Text);
        var sources = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
        var parsed = new List<(int Line, string Source, string Translation)>();
        for (int line = 0; line < lines.Length; line++)
        {
            var text = lines[line].Trim();
            int split = text.IndexOf('=');
            if (split <= 0 || split == text.Length - 1) continue;
            var source = text[..split].Trim();
            var translation = text[(split + 1)..].Trim();
            if (source.Length == 0 || translation.Length == 0) continue;
            parsed.Add((line, source, translation));
            sources[source] = sources.TryGetValue(source, out var count) ? count + 1 : 1;
        }
        var query = HanhuaGlossarySearchBox?.Text.Trim() ?? "";
        _glossaryEntries.Clear();
        foreach (var item in parsed)
        {
            if (query.Length > 0 && item.Source.IndexOf(query, StringComparison.OrdinalIgnoreCase) < 0
                && item.Translation.IndexOf(query, StringComparison.OrdinalIgnoreCase) < 0) continue;
            var notice = sources[item.Source] > 1
                ? UiLanguage.Pick("原文重复，最终翻译以提交文本顺序为准。", "Duplicate source. Submission text order decides the final translation.")
                : "";
            _glossaryEntries.Add(new GlossaryEntryView(item.Line, item.Source, item.Translation, notice));
        }
        HanhuaGlossaryList.ItemsSource = null;
        HanhuaGlossaryList.ItemsSource = _glossaryEntries;
        if (_editingGlossaryLine is { } selected)
            HanhuaGlossaryList.SelectedItem = _glossaryEntries.FirstOrDefault(item => item.LineIndex == selected);
        var malformed = lines.Count(line =>
        {
            var text = line.Trim();
            return text.Length > 0 && !text.StartsWith("#", StringComparison.Ordinal) && !text.Contains('=');
        });
        SetGlossaryNotice(_sessionStore?.HasIdentityConflict == true ? TranslationIdentityWarning : malformed > 0
            ? UiLanguage.Pick($"{malformed} 行未改动，将按原样保留。", $"{malformed} unparsed line(s) will be preserved as-is.")
            : UiLanguage.Pick($"{_glossaryEntries.Count} 条可编辑术语。", $"{_glossaryEntries.Count} editable term(s)."));
    }

    private void HanhuaGlossarySearchBox_TextChanged(object sender, TextChangedEventArgs e)
    {
        if (!_suppressGlossary) RefreshGlossaryEntries();
    }

    private void ClearGlossaryLineSelection()
    {
        _editingGlossaryLine = null;
        if (HanhuaGlossaryList is not null) HanhuaGlossaryList.SelectedItem = null;
        if (HanhuaGlossarySaveEntryButton is not null)
            HanhuaGlossarySaveEntryButton.Content = UiLanguage.Pick("保存条目", "Save term");
    }

    private void HanhuaGlossaryList_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (HanhuaGlossaryList.SelectedItem is not GlossaryEntryView entry || _editingGlossaryLine == entry.LineIndex) return;
        _editingGlossaryLine = entry.LineIndex;
        HanhuaGlossarySourceBox.Text = entry.Source;
        HanhuaGlossaryTranslationBox.Text = entry.Translation;
        HanhuaGlossarySaveEntryButton.Content = UiLanguage.Pick("更新条目", "Update term");
    }

    private void HanhuaGlossaryNewEntryButton_Click(object sender, RoutedEventArgs e)
    {
        ClearGlossaryLineSelection();
        HanhuaGlossarySourceBox.Text = HanhuaGlossaryTranslationBox.Text = "";
        HanhuaGlossarySaveEntryButton.Content = UiLanguage.Pick("保存条目", "Save term");
        HanhuaGlossarySourceBox.Focus(FocusState.Keyboard);
    }

    private void HanhuaGlossarySaveEntryButton_Click(object sender, RoutedEventArgs e)
    {
        var source = HanhuaGlossarySourceBox.Text.Trim();
        var translation = HanhuaGlossaryTranslationBox.Text.Trim();
        if (source.Length == 0 || translation.Length == 0 || source.Contains('=') || translation.Contains('='))
        {
            SetGlossaryNotice(UiLanguage.Pick("原文和译名不能为空，且不能包含“=”。", "Source and translation are required and cannot contain '='."));
            return;
        }
        var lines = GlossaryLines(HanhuaGlossaryBox.Text).ToList();
        var row = source + " = " + translation;
        if (_editingGlossaryLine is { } index && index >= 0 && index < lines.Count) lines[index] = row;
        else lines.Add(row);
        if (TrySetGlossaryEditorText(string.Join(Environment.NewLine, lines)))
            HanhuaGlossaryNewEntryButton_Click(sender, e);
    }

    private void HanhuaGlossaryDeleteEntryButton_Click(object sender, RoutedEventArgs e)
    {
        if (_editingGlossaryLine is not { } index) return;
        var lines = GlossaryLines(HanhuaGlossaryBox.Text).ToList();
        if (index < 0 || index >= lines.Count) return;
        lines.RemoveAt(index);
        if (TrySetGlossaryEditorText(string.Join(Environment.NewLine, lines)))
            HanhuaGlossaryNewEntryButton_Click(sender, e);
    }

    private bool TrySetGlossaryEditorText(string text)
    {
        var normalized = NormalizeGlossary(text);
        if (normalized.Length > MaxGlossaryCharacters)
        {
            SetGlossaryNotice(GlossaryLimitNotice);
            return false;
        }
        // Some characters round-trip through the file parser but are replaced by the native
        // editor. Commit only what we can display without changing the terms.
        var before = HanhuaGlossaryBox.Text;
        _suppressGlossary = true;
        try
        {
            HanhuaGlossaryBox.Text = text;
            if (GlossaryLineEndings(HanhuaGlossaryBox.Text) != GlossaryLineEndings(text))
            {
                HanhuaGlossaryBox.Text = before;
                SetGlossaryNotice(UiLanguage.Pick("有字符无法原样显示，未保存。", "Unsupported characters. Not saved."),
                    UiLanguage.Pick("请检查特殊字符后重试，原术语表已保留。",
                        "Check for special characters and retry. Your previous glossary is unchanged."));
                return false;
            }
        }
        finally
        {
            _boundGlossaryText = GlossaryLineEndings(HanhuaGlossaryBox.Text);
            _suppressGlossary = false;
        }
        ClearGlossaryLineSelection();
        if (_sessions.Sessions.Count > 0)
        {
            _sessions.Remember(_sessions.Active with { Glossary = normalized });
            PersistSessions();
            RefreshQueueNotice();
        }
        RefreshGlossaryEntries();
        return true;
    }
}
