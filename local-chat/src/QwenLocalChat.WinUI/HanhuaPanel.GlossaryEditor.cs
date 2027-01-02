using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Automation;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed record GlossaryEntryView(int LineIndex, string Source, string Translation, string Notice = "",
    string Speaker = "", string Scene = "", string Note = "", bool Keep = false, string Badge = "")
{
    // The list shows the effective output. The editor still needs the
    // original target if "Keep source" is later cleared or only a note changes.
    public string Effective => Keep ? Source : Translation;
    public bool Scoped => Speaker.Length > 0 || Scene.Length > 0;
    public string Display => $"{Source} = {Effective}" +
        (Speaker.Length == 0 && Scene.Length == 0 ? "" : $"  [{Speaker} {Scene}]".TrimEnd());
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
    private sealed record GlossaryDraft(string Search, string Source, string Translation, string Speaker, string Scene, string Note, bool Keep,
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
            if (search.Length + source.Length + translation.Length + HanhuaContextSpeaker.Text.Length
                + HanhuaContextScene.Text.Length + HanhuaContextNote.Text.Length > 0
                || HanhuaContextKeep.IsChecked == true || row is not null || unsaved is not null)
                _glossaryDrafts[previous] = new(search, source, translation, HanhuaContextSpeaker.Text, HanhuaContextScene.Text,
                    HanhuaContextNote.Text, HanhuaContextKeep.IsChecked == true, row, unsaved is null ? bulk : owner.Glossary, unsaved);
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
            HanhuaContextSpeaker.Text = draft?.Speaker ?? "";
            HanhuaContextScene.Text = draft?.Scene ?? "";
            HanhuaContextNote.Text = draft?.Note ?? "";
            HanhuaContextKeep.IsChecked = draft?.Keep ?? false;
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
        HanhuaContextTermHint.Text = _settings?.Invoke() is { } settings && HanhuaReviewTools.UsesIncludedTools(settings)
            ? HanhuaReviewTools.MissingBundledRpgScript is { } missing
                ? UiLanguage.Pick($"随应用工具缺少 {missing}，请先检查安装。", $"Bundled tools are missing {missing}. Check the installation.")
                : UiLanguage.Pick("仅用于本机 RPG 新译。按原句和所填的说话人、场景匹配。", "New local RPG translations only. Match the exact line and any speaker or scene you specify.")
            : UiLanguage.Pick("仅供本机 RPG 新译匹配整句。自选脚本未核验，可在设置 → 汉化模型 → 脚本来源选“随应用”。",
                "Exact lines in new local RPG translations only. Custom scripts are unverified. Choose Bundled in Settings → Translation models → Script source.");
        HanhuaContextSpeaker.Header = UiLanguage.Pick("说话人（可选）", "Speaker (optional)");
        HanhuaContextScene.Header = UiLanguage.Pick("场景文件或事件标识（可选）", "Scene file or event ID (optional)");
        HanhuaContextNote.Header = UiLanguage.Pick("备注（可选）", "Note (optional)");
        HanhuaContextKeep.Content = UiLanguage.Pick("此语境保留原文", "Keep source in this context");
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
        var parsed = new List<GlossaryEntryView>();
        for (int line = 0; line < lines.Length; line++)
        {
            var text = lines[line].Trim();
            if (text.StartsWith("#@context ", StringComparison.Ordinal))
            {
                try
                {
                    using var doc = System.Text.Json.JsonDocument.Parse(text[10..]);
                    var root = doc.RootElement;
                    string Get(string name) => root.TryGetProperty(name, out var value) ? value.GetString() ?? "" : "";
                    var s = Get("source"); var t = Get("target");
                    if (s.Length == 0) continue;
                    var keep = root.TryGetProperty("keep", out var k) && k.ValueKind == System.Text.Json.JsonValueKind.True;
                    parsed.Add(new(line, s, t, Speaker: Get("speaker"), Scene: Get("scene"), Note: Get("note"), Keep: keep));
                }
                catch (Exception error) when (error is System.Text.Json.JsonException or InvalidOperationException) { }
                continue;
            }
            if (text.StartsWith("#", StringComparison.Ordinal)) continue;
            int split = text.IndexOf('=');
            if (split <= 0 || split == text.Length - 1) continue;
            var source = text[..split].Trim();
            var translation = text[(split + 1)..].Trim();
            if (source.Length == 0 || translation.Length == 0) continue;
            parsed.Add(new(line, source, translation));
        }
        // Compare all rows before filtering. General terms and contextual rules run in
        // different stages. In the RPG adapter a scope can match the file OR the event.
        var exact = parsed.ToLookup(item => (item.Source, item.Speaker, item.Scene));
        var scoped = parsed.Where(item => item.Scoped).ToLookup(item => item.Source);
        var query = HanhuaGlossarySearchBox?.Text.Trim() ?? "";
        _glossaryEntries.Clear();
        foreach (var item in parsed)
        {
            if (query.Length > 0 && !item.Source.Contains(query, StringComparison.OrdinalIgnoreCase)
                && !item.Translation.Contains(query, StringComparison.OrdinalIgnoreCase)
                && !item.Speaker.Contains(query, StringComparison.OrdinalIgnoreCase)
                && !item.Scene.Contains(query, StringComparison.OrdinalIgnoreCase)) continue;
            var matches = exact[(item.Source, item.Speaker, item.Scene)];
            GlossaryEntryView row = item;
            if (matches.Count() > 1)
            {
                var conflict = matches.Any(other => other.Effective != item.Effective);
                row = item with
                {
                    Badge = conflict ? UiLanguage.Pick("冲突", "Conflict") : UiLanguage.Pick("重复", "Duplicate"),
                    Notice = !conflict ? UiLanguage.Pick("适用范围与实际译法相同。", "Same scope and effective translation.")
                        : item.Scoped ? UiLanguage.Pick("相同范围有不同译法，命中冲突时不自动应用。", "Conflicting translations for the same scope are not applied.")
                        : UiLanguage.Pick("同一通用词有不同译法，请在提交前核对。", "Check the different translations for this general term before submitting.")
                };
            }
            else if (item.Scoped && scoped[item.Source].Any(other =>
                (item.Speaker.Length == 0 || other.Speaker.Length == 0 || other.Speaker == item.Speaker)
                && other.Effective != item.Effective))
            {
                row = item with
                {
                    Badge = UiLanguage.Pick("核对范围", "Check scope"),
                    Notice = UiLanguage.Pick("同一处可能同时匹配文件、事件或说话人。若译法不同，该处不会自动应用。",
                        "A line may match more than one speaker, file or event rule. Different translations on that line require review.")
                };
            }
            _glossaryEntries.Add(row);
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
        HanhuaContextSpeaker.Text = entry.Speaker;
        HanhuaContextScene.Text = entry.Scene;
        HanhuaContextNote.Text = entry.Note;
        HanhuaContextKeep.IsChecked = entry.Keep;
        HanhuaGlossarySaveEntryButton.Content = UiLanguage.Pick("更新条目", "Update term");
    }

    private void HanhuaGlossaryNewEntryButton_Click(object sender, RoutedEventArgs e)
    {
        ClearGlossaryLineSelection();
        HanhuaGlossarySourceBox.Text = HanhuaGlossaryTranslationBox.Text = "";
        HanhuaContextSpeaker.Text = HanhuaContextScene.Text = HanhuaContextNote.Text = "";
        HanhuaContextKeep.IsChecked = false;
        HanhuaGlossarySaveEntryButton.Content = UiLanguage.Pick("保存条目", "Save term");
        HanhuaGlossarySourceBox.Focus(FocusState.Keyboard);
    }

    private void HanhuaGlossarySaveEntryButton_Click(object sender, RoutedEventArgs e)
    {
        var source = HanhuaGlossarySourceBox.Text.Trim();
        var translation = HanhuaGlossaryTranslationBox.Text.Trim();
        var speaker = HanhuaContextSpeaker.Text.Trim(); var scene = HanhuaContextScene.Text.Trim();
        var note = HanhuaContextNote.Text.Trim(); var keep = HanhuaContextKeep.IsChecked == true;
        var contextual = speaker.Length > 0 || scene.Length > 0 || note.Length > 0 || keep;
        if (source.Length == 0 || !keep && translation.Length == 0 || source.Contains('=') || translation.Contains('=')
            || contextual && speaker.Length == 0 && scene.Length == 0)
        {
            SetGlossaryNotice(UiLanguage.Pick("请填写原文与译名；语境条目还需说话人或场景。", "Enter a source and translation; scoped entries also need a speaker or scene."));
            return;
        }
        var lines = GlossaryLines(HanhuaGlossaryBox.Text).ToList();
        var row = contextual ? "#@context " + System.Text.Json.JsonSerializer.Serialize(new { source, target = translation, speaker, scene, note, keep })
            : source + " = " + translation;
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
