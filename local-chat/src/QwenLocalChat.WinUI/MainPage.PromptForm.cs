using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    // One modal editor for four different draft owners. Nothing in this form
    // resolves files, invokes shortcut actions, or submits a generation.
    private sealed class PromptForm
    {
        private sealed class Copy(string text, string prefix, string name = "", string? compare = null)
        {
            public string Template = text;
            public string Prefix { get; } = prefix;
            public string Name = name;
            public string Original { get; } = compare ?? text;
            public Dictionary<PromptField, string> Values { get; set; } = [];
        }

        private readonly MainPage _page;
        private readonly PromptDraft _original;
        private readonly PromptRevisionStore _store;
        private readonly PromptFill? _last;
        private readonly Dictionary<string, Copy> _copies = new(StringComparer.Ordinal);
        private readonly Dictionary<PromptField, TextBox> _inputs = [];
        private readonly Dictionary<string, Dictionary<int, string>> _versions = new(StringComparer.OrdinalIgnoreCase);
        private readonly ComboBox _source = ChatChoice(Pick("从哪里试填", "Start from"), "PromptSource", [], "");
        private readonly TextBox _template = Field("PromptTemplate", Pick("模板副本", "Template copy"));
        private readonly TextBox _name = Field("PromptName", Pick("变量名", "Field name"), false);
        private readonly ComboBox _kind = ChatChoice(Pick("类型", "Type"), "PromptKind",
            [("text", TypeName(PromptValueKind.Text)), ("textarea", TypeName(PromptValueKind.Multiline)),
             ("number", TypeName(PromptValueKind.Number))], "textarea");
        private readonly CheckBox _required = ChatCheck("PromptRequired", Pick("必填", "Required"), true);
        private readonly TextBox _revision = Field("PromptRevisionName", Pick("模板名称", "Template name"), false);
        private readonly StackPanel _fields = new() { Spacing = 8 };
        private readonly StackPanel _result = new() { Spacing = 8 };
        private readonly TextBlock _mode = ArtNote("", "PromptMode");
        private readonly TextBlock _error = ArtNote("", "PromptError");
        private readonly TextBlock _saved = ArtNote("", "PromptSaved");
        private ContentDialog _dialog = null!;
        private Copy? _copy;
        private PromptFill? _preview;
        private bool _undo;
        internal StackPanel Body { get; } = new() { Spacing = 12 };

        private static TextBox Field(string id, string label, bool multiline = true)
        {
            var box = ChatField(id, label, "", multiline: multiline);
            box.FontSize = ((ReadingTypography)Application.Current.Resources["ReadingTypeScale"]).InputFontSize;
            if (multiline) ScrollViewer.SetVerticalScrollBarVisibility(box, ScrollBarVisibility.Auto);
            return box;
        }

        private static string TypeName(PromptValueKind kind) => kind switch
        {
            PromptValueKind.Text => Pick("单行", "Text"),
            PromptValueKind.Multiline => Pick("多行", "Multiline"),
            _ => Pick("数字", "Number")
        };

        private string Target => _original.Target switch
        {
            "glossary" => Pick("本任务术语表  每行写“原文 = 译名”", "Task glossary  source = translation, one per line"),
            "chat" => Pick("对话输入框", "Chat draft"),
            "image" => Pick("生图描述", "Image draft"),
            "action" => Pick("视频模板的画面动作栏", "Video template  action field"),
            "body" => Pick("手改的视频正文", "Edited video prompt"),
            _ => Pick("视频画面描述", "Video description")
        };

        internal PromptForm(MainPage page, PromptDraft original, PromptRevisionStore store, PromptFill? last)
        {
            _page = page;
            _original = original;
            _store = store;
            _last = last;
            Body.MinWidth = Math.Clamp(page.ActualWidth - 160, 180, 412);
            _template.MinHeight = 84;
            _saved.Visibility = _error.Visibility = Visibility.Collapsed;
            Body.Children.Add(ChatNote(Target + Pick("。只改草稿，不执行任务。", ". Draft only. No task will run.")));
            Body.Children.Add(_source);
            Body.Children.Add(_mode);
            Body.Children.Add(_template);
            Body.Children.Add(ChatNote(Pick("在副本里选中要改的文字，或把光标放在插入处，再添加变量。",
                "Select text to change or place the caret in the copy, then add a field.")));
            Body.Children.Add(ArtPair(_name, _kind));
            Body.Children.Add(ArtPair(_required, ArtCommand("PromptInsert", Pick("添加变量", "Add field"), Insert)));
            Body.Children.Add(_fields);
            Body.Children.Add(ArtCommand("PromptPreview", Pick("试填并比较", "Preview changes"), Preview));
            Body.Children.Add(_error);
            Body.Children.Add(_result);
            if (last != null)
                Body.Children.Add(ArtCommand("PromptUndo", Pick("预览撤回上次填入", "Preview undo"), Undo));
            Body.Children.Add(ChatNote(Pick("另存会把上方模板正文保存在本机，供本区其他稿复用。试填值不另存。同名追加修订，取消试填也保留。",
                "Save the template text locally for other drafts in this workspace. Field values stay out. Saving adds a revision even if you cancel the fill.")));
            Body.Children.Add(_revision);
            Body.Children.Add(ArtCommand("PromptSave", Pick("另存模板修订", "Save template revision"), SaveRevision));
            Body.Children.Add(_saved);

            if (last != null)
                Add("last", Pick("继续上次试填", "Refill last template"), new(last.Template, last.Prefix) { Values = new(last.Values) });
            Add("current", Pick("当前草稿", "Current draft"), new(original.Text, ""));
            string sample = original.Workspace == StarterWorkspace.Hanhua
                ? Pick("{{@原文|text:required}} = {{@译名|text:required}}", "{{@Source|text:required}} = {{@Translation|text:required}}")
                : Pick("人物不变，构图不变，只把背景换成{{@背景|textarea:required}}。",
                    "Keep the character and composition unchanged. Change only the background to {{@Background|textarea:required}}.");
            Add("sample", original.Workspace == StarterWorkspace.Hanhua ? Pick("示例  固定译名", "Example  fixed term")
                : Pick("示例  只换背景", "Example  background only"), new(sample, AppendPrefix));
            try
            {
                var versions = store.Load();
                foreach (var version in versions) RememberVersion(version);
                foreach (var version in versions) AddRevision(version);
            }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException)
            {
                Body.Children.Insert(1, ChatNote(Pick("修订库暂时无法读取，原件保留。", "Revisions unavailable. The original library is unchanged.")));
            }
            try
            {
                foreach (var (key, label, body) in page.PromptSources(original.Workspace))
                    Add(key, label, new(PromptLines(body), AppendPrefix));
                if (StarterController.ShowingFallback(original.Workspace))
                    Body.Children.Insert(1, ChatNote(Pick("快捷模块暂时不可用，已保留原件。", "Shortcuts unavailable. The original library is unchanged.")));
            }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException)
            {
                Body.Children.Insert(1, ChatNote(Pick("部分预设不可用。", "Some presets are unavailable.")));
            }
            _source.SelectedIndex = last == null && original.Text.Length == 0 ? 1 : 0;
        }

        private string AppendPrefix => _original.Text.Length == 0 || _original.Text.EndsWith('\n')
            ? _original.Text : _original.Text + "\n";

        private void Add(string key, string label, Copy copy)
        {
            _copies.Add(key, copy);
            var item = new ComboBoxItem { Tag = key, Content = label };
            ToolTipService.SetToolTip(item, label);
            _source.Items.Add(item);
        }

        private void RememberVersion(PromptRevision version)
        {
            if (!_versions.TryGetValue(version.Name, out var versions))
                _versions.Add(version.Name, versions = []);
            versions[version.Version] = version.Template;
        }

        private void AddRevision(PromptRevision version)
        {
            if (_copies.ContainsKey(version.Id)) return;
            var previous = _versions[version.Name].GetValueOrDefault(version.Version - 1);
            Add(version.Id, $"{version.Name}  v{version.Version}", new(version.Template, AppendPrefix, version.Name, previous));
        }

        internal void Connect(ContentDialog dialog)
        {
            _dialog = dialog;
            _source.SelectionChanged += (_, _) => SelectSource();
            _template.TextChanging += (_, _) => OnEdit();
            dialog.PrimaryButtonClick += (_, args) => args.Cancel = !Commit();
            SelectSource();
        }

        private void SelectSource()
        {
            if (!_copies.TryGetValue(ChoiceKey(_source), out var next)) return;
            if (_copy != null && !_template.IsReadOnly)
            {
                _copy.Template = PromptLines(_template.Text);
                _copy.Values = Values();
                _copy.Name = _revision.Text;
            }
            Invalidate();
            _copy = next;
            _mode.Text = ChoiceKey(_source) == "last" ? Pick("只修订上次填入的部分。", "Revise the last fill.")
                : next.Prefix.Length > 0 ? Pick("保留当前草稿，另起一行追加。", "Append on a new line, keeping the draft.")
                : Pick("比较后再填入当前稿。", "Review changes before filling this draft.");
            _template.Text = next.Template;
            _revision.Text = next.Name;
            _name.Text = "";
            _inputs.Clear();
            _fields.Children.Clear();
            if (PromptLines(_template.Text) != next.Template)
            {
                Feedback(Pick("模板有字符无法原样显示，请取消并检查原件。", "Some template characters cannot be shown. Cancel and check the source."));
                _template.IsReadOnly = true;
                return;
            }
            _template.IsReadOnly = false;
            try { SyncFields(new PromptTemplate(next.Template), next.Values); }
            catch (PromptFieldException error) { FieldError(error); }
        }

        private void OnEdit()
        {
            // Invalidate the receipt synchronously. TextChanging can run during
            // layout, so only touch the visual tree in a later dispatcher turn.
            if (_preview == null && !_undo) return;
            _preview = null;
            _undo = false;
            _page.DispatcherQueue.TryEnqueue(() =>
            {
                if (_preview == null && !_undo && _dialog.IsLoaded) Invalidate();
            });
        }

        private void Invalidate()
        {
            _preview = null;
            _undo = false;
            _dialog.PrimaryButtonText = Pick("填入草稿", "Fill draft");
            _dialog.IsPrimaryButtonEnabled = false;
            _error.Visibility = Visibility.Collapsed;
            _result.Children.Clear();
        }

        private void Feedback(string message, Control? focus = null)
        {
            _error.Text = message;
            _error.Visibility = Visibility.Visible;
            focus?.Focus(FocusState.Programmatic);
            _error.StartBringIntoView();
        }

        private void FieldError(PromptFieldException ex)
        {
            var message = ex.Error switch
            {
                PromptFieldError.Name => Pick("请填写变量名，避开换行、花括号、竖线和英文冒号。", "Enter a name without line breaks, braces, pipes or colons."),
                PromptFieldError.Conflict => Pick($"“{ex.Field}”定义不一致。含义不同请改名。", $"Conflicting definitions for {ex.Field}. Rename distinct fields."),
                PromptFieldError.Missing => Pick($"请填写“{ex.Field}”。", $"Enter a value for {ex.Field}."),
                PromptFieldError.SingleLine => Pick($"“{ex.Field}”只接受一行文字。", $"{ex.Field} accepts one line only."),
                PromptFieldError.Number => Pick($"“{ex.Field}”请填数字，小数用英文句点。", $"Enter a number for {ex.Field} using a decimal point."),
                _ => Pick("变量标记不完整或类型无效，请重新添加。", "Incomplete or unsupported marker. Add the field again.")
            };
            Feedback(message, _inputs.FirstOrDefault(p => p.Key.Name == ex.Field).Value ?? _template);
        }

        private Dictionary<PromptField, string> Values() => _inputs.ToDictionary(p => p.Key, p => PromptLines(p.Value.Text));

        private void SyncFields(PromptTemplate template, IReadOnlyDictionary<PromptField, string> values)
        {
            if (_inputs.Keys.SequenceEqual(template.Fields)) return;
            _inputs.Clear();
            _fields.Children.Clear();
            foreach (var field in template.Fields)
            {
                var label = field.Name + "  " + TypeName(field.Kind) + (field.Required ? Pick("  必填", "  Required") : Pick("  选填", "  Optional"));
                // Let the validator see the whole paste, even in single-line and number fields.
                var box = Field("PromptValue_" + _inputs.Count, label);
                box.Text = values.GetValueOrDefault(field, "");
                box.TextChanging += (_, _) => OnEdit();
                _inputs.Add(field, box);
                _fields.Children.Add(box);
            }
        }

        private void Insert()
        {
            if (_template.IsReadOnly) return;
            var type = ChoiceKey(_kind) switch { "number" => PromptValueKind.Number, "text" => PromptValueKind.Text, _ => PromptValueKind.Multiline };
            var field = new PromptField(_name.Text.Trim(), type, _required.IsChecked == true);
            try
            {
                var old = _template.Text;
                var start = _template.SelectionStart;
                var selected = _template.SelectedText;
                var candidate = old.Remove(start, _template.SelectionLength).Insert(start, field.Marker);
                var parsed = new PromptTemplate(candidate);
                var values = Values();
                if (selected.Length > 0 && values.TryGetValue(field, out var existing) && existing != PromptLines(selected))
                {
                    Feedback(Pick("同名变量已有不同的值。请换个名称，或在空白处插入以复用原值。",
                        "This field has a different value. Rename it, or insert without a selection to reuse it."), _name);
                    return;
                }
                values.TryAdd(field, PromptLines(selected));
                _template.Text = candidate;
                _template.Select(start + field.Marker.Length, 0);
                SyncFields(parsed, values);
                _name.Text = "";
                _inputs[field].Focus(FocusState.Programmatic);
            }
            catch (PromptFieldException ex)
            {
                FieldError(ex);
                if (ex.Error == PromptFieldError.Name) _name.Focus(FocusState.Programmatic);
            }
        }

        private void Preview()
        {
            if (_template.IsReadOnly || _copy == null) return;
            Invalidate();
            try
            {
                string body = PromptLines(_template.Text);
                var parsed = new PromptTemplate(body);
                SyncFields(parsed, Values());
                var edit = PromptFill.Preview(_original, body, Values(), _copy.Prefix);
                if (string.IsNullOrWhiteSpace(edit.After.Text[_copy.Prefix.Length..]))
                {
                    Feedback(Pick("试填结果为空，请补充文字。", "The result is empty. Add some text."), _template);
                    return;
                }
                if (_original.Workspace == StarterWorkspace.Hanhua && !global::QwenLocalChat_WinUI.HanhuaPanel.GlossaryFits(edit.After.Text))
                {
                    Feedback(global::QwenLocalChat_WinUI.HanhuaPanel.PromptGlossaryLimit);
                    return;
                }
                _preview = edit;
                Present(edit.After.Text);
                if (_copy.Original != body)
                    Compare(Pick("模板修订差异", "Template revision changes"), _copy.Original, body, "PromptRevisionDiff");
            }
            catch (PromptFieldException error) { FieldError(error); }
        }

        private void ShowText(string id, string header, string text)
        {
            var box = Field(id, header);
            box.IsReadOnly = true;
            box.Text = text;
            box.MaxHeight = 132;
            _result.Children.Add(box);
        }

        private void Compare(string title, string before, string after, string id)
        {
            var changes = ChatDraftDiff.Between(before, after);
            var rows = changes.Select(change =>
                $"− {change.Before}\n+ {change.After}");
            ShowText(id, title, string.Join("\n\n", rows));
        }

        private void Present(string after)
        {
            ShowText("PromptBefore", Pick("填入前", "Before"), _original.Text);
            ShowText("PromptAfter", Pick("填入后", "After"), after);
            if (_original.Text == after)
                Feedback(Pick("草稿没有变化。", "Draft unchanged."));
            else
            {
                Compare(Pick("改动  − 原文 / + 新文", "Changes  − old / + new"), _original.Text, after, "PromptDiff");
                _dialog.IsPrimaryButtonEnabled = true;
            }
            _result.StartBringIntoView();
        }

        private void Undo()
        {
            Invalidate();
            if (_last == null) return;
            _undo = true;
            _dialog.PrimaryButtonText = Pick("撤回填入", "Undo fill");
            Present(_last.Before.Text);
        }

        private bool Commit()
        {
            var current = _page.CurrentPromptDraft();
            if (current == _original)
            {
                if (_undo && _last != null && _page._promptHistory.Undo(_last, current, _page.WritePromptDraft))
                    return true;
                if (!_undo && _preview is { } edit && _copy != null &&
                    edit.Template == PromptLines(_template.Text) && _copy.Prefix == edit.Prefix &&
                    edit.Values.Count == _inputs.Count && edit.Values.All(pair =>
                        _inputs.TryGetValue(pair.Key, out var input) && PromptLines(input.Text) == pair.Value) &&
                    _page._promptHistory.Apply(edit, current, _page.WritePromptDraft)) return true;
            }
            Invalidate();
            Feedback(current != _original
                ? Pick("草稿或目标已变化。未填入，请关闭后重新打开。", "Draft or target changed. Nothing applied. Reopen to review.")
                : Pick("未填入。请检查特殊字符、长度和试填内容。", "Not applied. Check special characters, length and preview."));
            return false;
        }

        private void SaveRevision()
        {
            _saved.Visibility = Visibility.Collapsed;
            if (_template.IsReadOnly) return;
            if (_page.CurrentPromptDraft() != _original)
            {
                Feedback(Pick("目标已变化，请重新打开。", "The destination changed. Reopen this dialog."));
                return;
            }
            try
            {
                var text = PromptLines(_template.Text);
                var version = _store.Save(_revision.Text, text);
                RememberVersion(version);
                AddRevision(version);
                _saved.Text = Pick($"已保存“{version.Name}”第 {version.Version} 版。", $"Saved {version.Name}  v{version.Version}.");
            }
            catch (PromptFieldException error) { FieldError(error); return; }
            catch (ArgumentException)
            {
                _saved.Text = Pick("请填写单行名称和模板正文。", "Enter a single-line name and template text.");
            }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException)
            {
                _saved.Text = Pick("无法保存，请检查修订库和写入权限。", "Cannot save. Check the revision library and write access.");
            }
            _saved.Visibility = Visibility.Visible;
            _saved.StartBringIntoView();
        }
    }
}
