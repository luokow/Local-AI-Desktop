using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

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
        if (_editingGlossaryLine is null)
            HanhuaGlossarySaveEntryButton.Content = UiLanguage.Pick("保存条目", "Save term");
        var lines = HanhuaGlossaryBox.Text.Replace("\r\n", "\n").Replace('\r', '\n').Split('\n');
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
        var malformed = lines.Count(line =>
        {
            var text = line.Trim();
            return text.Length > 0 && !text.StartsWith("#", StringComparison.Ordinal) && !text.Contains('=');
        });
        HanhuaGlossaryEntryStatus.Text = malformed > 0
            ? UiLanguage.Pick($"{malformed} 行未改动，将按原样保留。", $"{malformed} unparsed line(s) will be preserved as-is.")
            : UiLanguage.Pick($"{_glossaryEntries.Count} 条可编辑术语。", $"{_glossaryEntries.Count} editable term(s).");
    }

    private void HanhuaGlossarySearchBox_TextChanged(object sender, TextChangedEventArgs e) => RefreshGlossaryEntries();

    private void ClearGlossaryLineSelection()
    {
        _editingGlossaryLine = null;
        if (HanhuaGlossaryList is not null) HanhuaGlossaryList.SelectedItem = null;
        if (HanhuaGlossarySaveEntryButton is not null)
            HanhuaGlossarySaveEntryButton.Content = UiLanguage.Pick("保存条目", "Save term");
    }

    private void HanhuaGlossaryList_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (HanhuaGlossaryList.SelectedItem is not GlossaryEntryView entry) return;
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
            HanhuaGlossaryEntryStatus.Text = UiLanguage.Pick("原文和译名不能为空，且不能包含“=”。", "Source and translation are required and cannot contain '='.");
            return;
        }
        var lines = HanhuaGlossaryBox.Text.Replace("\r\n", "\n").Replace('\r', '\n').Split('\n').ToList();
        var row = source + " = " + translation;
        if (_editingGlossaryLine is { } index && index >= 0 && index < lines.Count) lines[index] = row;
        else lines.Add(row);
        SetGlossaryEditorText(string.Join(Environment.NewLine, lines));
        HanhuaGlossaryNewEntryButton_Click(sender, e);
    }

    private void HanhuaGlossaryDeleteEntryButton_Click(object sender, RoutedEventArgs e)
    {
        if (_editingGlossaryLine is not { } index) return;
        var lines = HanhuaGlossaryBox.Text.Replace("\r\n", "\n").Replace('\r', '\n').Split('\n').ToList();
        if (index < 0 || index >= lines.Count) return;
        lines.RemoveAt(index);
        SetGlossaryEditorText(string.Join(Environment.NewLine, lines));
        HanhuaGlossaryNewEntryButton_Click(sender, e);
    }

    private void SetGlossaryEditorText(string text)
    {
        var normalized = NormalizeGlossary(text);
        try { ValidateGlossaryLength(normalized); }
        catch (ArgumentException error) { HanhuaGlossaryEntryStatus.Text = error.Message; return; }
        _suppressGlossary = true;
        HanhuaGlossaryBox.Text = text;
        _suppressGlossary = false;
        if (_sessions.Sessions.Count > 0)
        {
            _sessions.Remember(_sessions.Active with { Glossary = normalized });
            PersistSessions();
            RefreshQueueNotice();
        }
        RefreshGlossaryEntries();
    }
}
