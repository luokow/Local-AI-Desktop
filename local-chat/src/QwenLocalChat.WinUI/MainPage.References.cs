using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static T Identify<T>(T control, string id) where T : FrameworkElement
    {
        AutomationProperties.SetAutomationId(control, id);
        return control;
    }

    private static CheckBox ChatCheck(string id, object content, bool isChecked, bool stretch = false)
        => Identify(new CheckBox
        {
            Style = (Style)Application.Current.Resources["StableCheckBoxStyle"],
            Content = content,
            IsChecked = isChecked,
            HorizontalAlignment = stretch ? HorizontalAlignment.Stretch : HorizontalAlignment.Left,
        }, id);

    private static TextBlock ChatNote(string text) => new()
    {
        Text = text,
        Style = (Style)Application.Current.Resources["DialogBodyTextStyle"],
        IsTextSelectionEnabled = true,
    };

    private ContentDialog ChatDialog(string title, StackPanel body, string primary, string? secondary = null,
        [System.Runtime.CompilerServices.CallerMemberName] string owner = "")
        => new()
        {
            XamlRoot = XamlRoot,
            RequestedTheme = ActualTheme,
            Title = title,
            Tag = new FloatingPanel.Purpose("chat-" + owner),
            Content = new ScrollViewer
            {
                Style = (Style)Application.Current.Resources["FormScrollViewerStyle"],
                Content = body,
                MaxHeight = Math.Clamp(ActualHeight - 200, 160, 550),
                HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled
            },
            PrimaryButtonText = primary,
            SecondaryButtonText = secondary ?? "",
            CloseButtonText = UiLanguage.Pick("取消", "Cancel"),
            DefaultButton = ContentDialogButton.None,
        };

    private static string WebReferenceDetails(ChatReference part)
        => part.WebPastedAt is { } added
            ? UiLanguage.Pick($"手动摘录，来源未联网核验。\n{part.WebUrl}\n粘贴时间 {added:O}", $"Pasted excerpt. Source not verified online.\n{part.WebUrl}\nPasted {added:O}")
            : UiLanguage.Pick($"来源：{part.WebUrl}　读取时间：{part.WebRetrievedAt:O}", $"Source: {part.WebUrl}  Retrieved: {part.WebRetrievedAt:O}");

    private static string ReferencePurposeLabel(string purpose) => purpose switch
    {
        "method" => UiLanguage.Pick("只借思路", "Use method only"),
        "decision" => UiLanguage.Pick("采用结论", "Use decision"),
        "style" => UiLanguage.Pick("只借写法", "Use style only"),
        _ => UiLanguage.Pick("引用原文", "Quote directly"),
    };

    private static ComboBox ChatChoice(string header, string id, IEnumerable<(string Key, string Label)> options, string initial)
    {
        var box = Identify(new ComboBox { Header = header, HorizontalAlignment = HorizontalAlignment.Stretch }, id);
        foreach (var (key, label) in options)
        {
            var item = new ComboBoxItem { Content = label, Tag = key };
            box.Items.Add(item);
            if (initial == key) box.SelectedItem = item;
        }
        if (box.SelectedIndex < 0 && box.Items.Count > 0) box.SelectedIndex = 0;
        return box;
    }

    private static string ChoiceKey(ComboBox box) => (box.SelectedItem as ComboBoxItem)?.Tag as string ?? "";

    private int PersistedRow(TranscriptEntry entry)
    {
        var index = TranscriptItems.IndexOf(entry);
        if (index < 0 || entry.IsStreaming) return -1;
        var rows = _sessions.Active.Transcript;
        // Repeated visible text can belong to different attachments. Keep the
        // actual occurrence even for damaged records with a repeated turn ID.
        var occurrence = TranscriptItems.Take(index).Count(t =>
            t.TurnId == entry.TurnId && t.Label == entry.Label && t.Text == entry.Text);
        return rows.Select((t, row) => (t, row)).Where(r =>
                r.t.TurnId == entry.TurnId && r.t.Label == entry.Label && r.t.Text == entry.Text)
            .Skip(occurrence).Select(r => r.row).FirstOrDefault(-1);
    }

    private async Task ReviewUnmatchedTurnAsync(TranscriptEntry entry)
    {
        var owner = _sessions.Active;
        var row = PersistedRow(entry);
        if (row < 0)
        {
            SetNotice(UiLanguage.Pick("无法定位这条消息，请等它保存后再试。",
                "This message is not saved yet. Please try again later."), WarningText);
            return;
        }
        // Compare roles and match status only. The model history can contain
        // attachment bodies, system additions and unrelated internal prompts.
        var rows = owner.Transcript.Where(t => t.Label == "你" || TranscriptPresentationPolicy.IsAssistant(t.Label)).ToList();
        string Role(string? role) => role switch
        {
            "user" => UiLanguage.Pick("提问","Question"),
            "assistant" => UiLanguage.Pick("回答","Reply"),
            null => UiLanguage.Pick("缺失","Missing"),
            _ => UiLanguage.Pick("其他","Other"),
        };
        var details = new List<string>();
        for (var i = 0; i < Math.Max(rows.Count,owner.History.Count) && details.Count < 6; i++)
        {
            var visible = rows.ElementAtOrDefault(i);
            var sent = owner.History.ElementAtOrDefault(i);
            var shown = visible is null ? null : visible.Label == "你" ? "user" : "assistant";
            var label = UiLanguage.Pick($"第 {i+1} 条", $"Item {i+1}");
            if (shown != sent?.Role)
            {
                details.Add(UiLanguage.Pick($"{label}　界面为{Role(shown)}，记录为{Role(sent?.Role)}",
                    $"{label}    Display: {Role(shown)}, saved: {Role(sent?.Role)}"));
                continue;
            }
            if (sent is null || visible is null) continue;
            if (visible.TurnId is not null && visible.TurnId == sent.TurnId) continue;
            if (visible.Text == sent.Content && visible.TurnId == sent.TurnId) continue;
            if (shown == "user" && visible.TurnId == sent.TurnId &&
                ChatTurnInput.Restore(visible.Text,sent) is { Missing:false, Files.Count: > 0 }) continue;
            details.Add(UiLanguage.Pick($"{label}　{Role(shown)}的内容、材料或编号不一致",
                $"{label}    {Role(shown)} content, materials or ID differ."));
        }
        if (details.Count == 0) details.Add(UiLanguage.Pick("缺少唯一对应的问答编号。","Could not identify a unique pair."));
        var summary = UiLanguage.Pick($"界面显示 {rows.Count} 条，发送记录有 {owner.History.Count} 条。以下为前几处差异。",
            $"Displayed {rows.Count} messages, saved {owner.History.Count}. First differences below.");
        var preview = UiLanguage.Pick("本次选中　","Selected  ") + ConversationSession.ShortTitle(entry.Text,120);
        var body = new StackPanel { Spacing = 10, Children =
        {
            ChatNote(UiLanguage.Pick("无法安全地改写这条旧消息，原记录保持不变。可以把可见原文引用到新草稿。",
                "These messages cannot be paired reliably. The original stays intact. You can quote visible text in a new draft.")),
            Identify(ChatNote(summary + "\n\n" + string.Join('\n',details) + "\n\n" + preview),"ChatLegacyDifferences"),
        } };
        var dialog = ChatDialog(UiLanguage.Pick("核对旧记录", "Review old chat"), body, UiLanguage.Pick("选段引用", "Quote a passage"));
        if (await dialog.ShowAsync() != ContentDialogResult.Primary || _disposed || !ReferenceEquals(owner, _sessions.Active)
            || PersistedRow(entry) != row) return;
        await EditReferenceAsync(ChatReference.From(owner, row, entry.SelectedExcerpt ?? entry.Text,"raw"), newChat:true);
    }

    private async void QuoteMessage_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: TranscriptEntry entry }) return;
        var row = PersistedRow(entry);
        if (row < 0)
        {
            SetNotice(UiLanguage.Pick("请等这条消息保存后再引用。", "Wait for this message to finish before quoting."), WarningText);
            return;
        }
        await UsePassageAsync(entry,row,entry.SelectedExcerpt);
    }

    private async Task UsePassageAsync(TranscriptEntry entry,int row,string? selection)
    {
        var chosen=!string.IsNullOrWhiteSpace(selection);
        var quote=ChatReference.From(_sessions.Active,row,chosen ? selection! : entry.Text,"raw");
        if (!chosen)
        {
            await EditReferenceAsync(quote,newChat:true);
            return;
        }
        if (_expandedEditorMode==ExpandedEditorMode.ReadOnly && ExpandedEditorOverlay.IsHitTestVisible)
            CloseExpandedEditor(commitText:false);
        NewChatSession();
        SetReferenceDraft(quote with { InferPurpose=true });
    }

    private async void ExpandedQuoteButton_Click(object sender, RoutedEventArgs e)
    {
        if (_expandedEditorMode != ExpandedEditorMode.ReadOnly ||
            _expandedEditorReturnFocus is not Button { Tag: TranscriptEntry entry }) return;
        var row = PersistedRow(entry);
        if (row < 0) return;
        await UsePassageAsync(entry,row,ExpandedEditorText.SelectedText);
    }

    private async void ViewChatSource_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: TranscriptEntry { SentReference: { } quote } }) return;
        var sources = quote.Parts();
        var turn = sources[0].Resolve(_sessions.Sessions);
        var panel = new StackPanel { Spacing = 10 };
        ComboBox? location = null;
        if (sources.Count>1)
        {
            location=ChatChoice(UiLanguage.Pick("定位哪一份原文","Locate this source"), "SentChatLocation",
                sources.Select((q,i)=>(i.ToString(), $"{i+1} · {q.Title}")), "0");
            panel.Children.Add(location);
        }
        for (var i=0; i<sources.Count; i++)
        {
            var q=sources[i];
            panel.Children.Add(ChatNote($"《{q.Title}》  {q.Speaker}  {ReferencePurposeLabel(q.Purpose)}"));
            if (q.IsWeb) panel.Children.Add(ChatNote(WebReferenceDetails(q)));
            if (q.WebOriginalExcerpt is { } original) panel.Children.Add(ChatNote(UiLanguage.Pick("原选段：", "Original selection:") + "\n" + original));
            panel.Children.Add(Identify(ChatNote(q.Evidence), i==0 ? "SentChatExcerpt" : $"SentChatExcerpt_{i}"));
            if (q.Changed(_sessions.Sessions)) panel.Children.Add(ChatNote(UiLanguage.Pick(
                "原消息已变化或不可用，以上是当时实际引用的内容。",
                "The source changed or is unavailable. This is the excerpt used at the time.")));
        }
        var dialog = ChatDialog(UiLanguage.Pick("本轮引用", "Quoted passage"), panel,
            UiLanguage.Pick("引用到新对话", "New chat"), turn is null && sources.Count==1 ? null : UiLanguage.Pick("定位原文", "Go to source"));
        dialog.CloseButtonText = UiLanguage.Pick("关闭", "Close");
        var result = await dialog.ShowAsync();
        if (result == ContentDialogResult.Primary)
        {
            NewChatSession();
            SetReferenceDraft(quote);
        }
        else if (result == ContentDialogResult.Secondary)
        {
            quote = sources[location?.SelectedIndex ?? 0];
            if (quote.IsWeb)
            {
                SetNotice(quote.WebPastedAt is not null
                    ? UiLanguage.Pick("当前显示你粘贴的资料和填写的来源，未联网核验。", "This is the text and source you supplied. It was not verified online.")
                    : UiLanguage.Pick("网页来源和读取时间已显示。当前是保存的摘录，未重新联网。", "The source and retrieval time are shown. This is the saved excerpt. The page was not fetched again."), MutedText);
                return;
            }
            if (quote.Resolve(_sessions.Sessions) is not { } source)
            {
                SetNotice(UiLanguage.Pick("原消息已变化，仍可查看引用副本。","Source changed. You can still review the saved excerpt."), WarningText);
                return;
            }
            SessionPicker.SelectedItem = SessionPicker.Items.OfType<SessionPickerItem<ConversationSession>>()
                .FirstOrDefault(item => item.Session.Id == quote.SessionId);
            if (_sessions.Active.Id != quote.SessionId) return;
            var item = TranscriptItems.FirstOrDefault(t => t.TurnId == source.TurnId && t.Text == source.Text
                && t.Label == source.Label && (t.TurnId is not null || PersistedRow(t) == quote.Row));
            if (item is not null) ScrollTranscriptToQuestionFromNavigator(item);
        }
    }

    private void SetReferenceDraft(ChatReference? reference)
    {
        var session = _sessions.Active;
        if (_missingRequest is not null) SetNotice("", MutedText);
        session.DraftReference = reference;
        session.UpdatedAt = DateTimeOffset.Now;
        CaptureActiveSession();
        _sessions.ApplySort();
        RebuildChatAttachmentChips();
        PersistSessions();
        RefreshSessionPicker();
        InputBox.Focus(FocusState.Keyboard);
    }

    private void AddChatReferenceChip(ChatReference quote)
    {
        var label = quote.Count==1 ? ReferencePurposeLabel(quote.Purpose) + "  " + quote.Title
            : UiLanguage.Pick($"引用 {quote.Count} 段  ", $"{quote.Count} quotes  ")
                + string.Join(" · ",quote.Parts().Select(r=>ReferencePurposeLabel(r.Purpose)).Distinct());
        var excerpt = quote.Count == 1 ? ConversationSession.ShortTitle(quote.Excerpt, 90) : label;
        var preview = MaterialAction(label, "ReviewChatReference");
        var snippet = new TextBlock { Text = excerpt, MaxWidth = 284, TextTrimming = TextTrimming.CharacterEllipsis };
        if (quote.Count == 1)
        {
            AutomationProperties.SetAutomationId(snippet, "ChatReferenceExcerptPreview");
            AutomationProperties.SetName(preview, label + "  " + excerpt);
        }
        preview.Content = snippet;
        ToolTipService.SetToolTip(preview, label + "\n" + ConversationSession.ShortTitle(quote.Excerpt, 160));
        preview.Click += async (_, _) => await EditReferenceAsync(quote, newChat: false);
        if (quote.Count>1)
        {
            var list = new StackPanel { Spacing = 4 };
            var parts = quote.Parts().ToArray();
            for (int index = 0; index < parts.Length; index++)
            {
                int slot = index;
                var part = parts[slot];
                var key = parts.Count(other => other.Row == part.Row) == 1 ? part.Row.ToString() : $"{part.Row}_{slot}";
                var row = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 4 };
                var partLabel = ReferencePurposeLabel(part.Purpose) + "  " + ConversationSession.ShortTitle(part.Excerpt, 48);
                var partButton = MaterialAction(partLabel, "ReviewChatReferencePart_" + key);
                partButton.Content = new TextBlock { Text = partLabel, MaxWidth = 280, TextTrimming = TextTrimming.CharacterEllipsis };
                ToolTipService.SetToolTip(partButton, part.Title + "\n" + partLabel);
                partButton.Click += async (_, _) => await EditReferencePartAsync(quote, part, slot);
                var removePart = MaterialAction(UiLanguage.Pick("移除", "Remove"), "RemoveChatReferencePart_" + key);
                removePart.Click += (_, _) =>
                {
                    if (!ReferenceEquals(quote, _sessions.Active.DraftReference)) return;
                    var rest = parts.Where((_, at) => at != slot).ToArray();
                    SetReferenceDraft(ChatReference.Combine(rest));
                };
                row.Children.Add(partButton);
                row.Children.Add(removePart);
                list.Children.Add(row);
            }
            ChatAttachmentsHost.Items.Add(list);
            return;
        }
        var remove = MaterialAction(UiLanguage.Pick("移除", "Remove"), "RemoveChatReference");
        AutomationProperties.SetName(remove, UiLanguage.Pick("移除引用", "Remove quote"));
        remove.Click += (_, _) => SetReferenceDraft(null);
        ChatAttachmentsHost.Items.Add(new StackPanel
        {
            Orientation = Orientation.Horizontal, Spacing = 4, Children = { preview, remove },
        });
    }

    private static string QuoteText(string s) => s.ReplaceLineEndings("\r");

    private async void ReferenceHistory_Click(object sender, RoutedEventArgs e)
        => await EditReferenceAsync(null, false, new ChatReferenceIntent("", "raw"));

    private async void ReviewEditQuote_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: TranscriptEntry { IsEditing:true, EditQuote: { } quote } entry })
            await EditReferenceAsync(quote,false,editing:entry);
    }

    private void RemoveEditQuote_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: TranscriptEntry { IsEditing:true } entry }) entry.SetEditQuote(null);
    }

    // Reuse the picker dialog for the common two-way decision. Full search
    // remains available on demand in this same dialog.
    private static void ShowSourceChoices(ContentDialog dialog, StackPanel body, IReadOnlyList<ChatReference> options,
        bool sending, Action<ChatReference> use, Action openSearch)
    {
        var details = body.Children.ToArray();
        foreach (var child in details) child.Visibility = Visibility.Collapsed;
        var heading = dialog.Title;
        var primary = dialog.PrimaryButtonText;
        dialog.Title = UiLanguage.Pick("你指的是哪一条？", "Which one did you mean?");
        dialog.IsPrimaryButtonEnabled = false;
        dialog.PrimaryButtonText = "";
        var panel = new StackPanel { Spacing = 10 };
        body.Children.Add(panel);
        panel.Children.Add(ChatNote(sending ? UiLanguage.Pick("选中一条原文即可发送。", "Select a passage to send.")
            : UiLanguage.Pick("选好后继续发送，其他引用保持不变。", "Continue sending with your choice and keep the other sources.")));
        for (int i = 0; i < options.Count; ++i)
        {
            var quote = options[i];
            var button = MaterialAction(quote.Title + "  " + quote.Excerpt, $"ChatReferenceChoice_{i}");
            button.HorizontalAlignment = HorizontalAlignment.Stretch;
            button.HorizontalContentAlignment = HorizontalAlignment.Stretch;
            button.Padding = new Thickness(12, 9, 12, 9);
            var title = new TextBlock { Text = quote.Title, Opacity=.78, TextWrapping=TextWrapping.Wrap };
            var text = Identify(new TextBlock { Text=quote.Excerpt, TextWrapping=TextWrapping.Wrap },
                $"ChatReferenceChoicePreview_{i}");
            button.Content = new StackPanel { Spacing = 4, MaxWidth = 360, IsHitTestVisible = false,
                Children = { title, text } };
            button.Click += (_, _) => { use(quote); dialog.Hide(); };
            panel.Children.Add(button);
        }
        var more = MaterialAction(UiLanguage.Pick("查找其他原文…", "Find another passage…"), "ChatReferenceMore");
        panel.Children.Add(more);
        more.Click += (_, _) =>
        {
            panel.Visibility = Visibility.Collapsed;
            dialog.Title = heading;
            dialog.PrimaryButtonText = primary;
            foreach (var child in details) child.Visibility = Visibility.Visible;
            openSearch();
        };
    }

    private async Task<(ContentDialogResult Result, ChatReference? Choice)> PickReferenceAsync(
        ChatReference? initial, bool newChat, ChatReferenceIntent? intent = null, bool sending = false,
        string? restrictTo = null, TranscriptEntry? editing = null, string? step = null, bool projectOnly = false, bool manuscript = false)
    {
        var owner = _sessions.Active;
        var candidates = _sessions.ReferenceSources(manuscript || newChat ? restrictTo ?? initial?.SessionId : null);
        var sessions = candidates.Where(s => restrictTo is not null ? s.Id == restrictTo
            : (!sending && !projectOnly) || intent is null
                || (s.Id != owner.Id && string.Equals(s.Project,owner.Project,StringComparison.OrdinalIgnoreCase))).ToArray();
        var source = initial?.Resolve(sessions);
        var missing = initial is not null && source is null && !initial.IsWeb;
        var canReselect = missing && sessions.Any(s => s.Id == initial!.SessionId && s.Transcript.Count > 0);
        var body = new StackPanel { Spacing = 9 };
        if (initial is { IsWeb: true }) body.Children.Add(ChatNote(WebReferenceDetails(initial)
            + UiLanguage.Pick("\n这是保存在本机的摘录，未重新联网。", "\nThis is a saved excerpt. No new request was made.")));
        if (initial?.WebOriginalExcerpt is { } webOriginal) body.Children.Add(ChatNote(UiLanguage.Pick("原选段：", "Original selection:") + "\n" + webOriginal));
        var query = Identify(new TextBox
        {
            Header = UiLanguage.Pick("搜索本机对话", "Search local chats"),
            PlaceholderText = UiLanguage.Pick("输入标题、正文或附件名", "Title, message text or file name"),
            Text = intent?.Query ?? "",
        }, "ChatReferenceQuery");
        var matches = Identify(new ComboBox { HorizontalAlignment = HorizontalAlignment.Stretch,
            MaxDropDownHeight = 260, PlaceholderText = UiLanguage.Pick("请选择一条原消息", "Select a message") },
            "ChatReferenceMatches");
        var info = Identify(ChatNote(""), "ChatReferenceInfo");
        if (intent is not null)
        {
            body.Children.Add(query);
            body.Children.Add(matches);
        }
        body.Children.Add(info);
        if (missing)
            body.Children.Add(Identify(ChatNote(UiLanguage.Pick("原消息已变化或不可用。这里是选取时的副本。",
                "The original changed or is unavailable. This is the saved excerpt.")), "ChatReferenceChanged"));
        var editor = Identify(new TextBox { IsReadOnly = true, AcceptsReturn = true,
            TextWrapping = TextWrapping.Wrap, MinHeight = 78, MaxHeight = intent is null ? 220 : 142,
            Header = UiLanguage.Pick("选中要引用的文字，未选时使用整段", "Select text to quote, or use the entire passage"),
        }, "ChatReferenceText");
        body.Children.Add(editor);
        var purpose = ChatChoice(UiLanguage.Pick("用途", "Use as"), "ChatReferencePurpose",
            new[] { "raw", "method", "decision", "style" }.Select(k => (k, ReferencePurposeLabel(k))),
            initial?.Purpose ?? intent?.Purpose ?? "raw");
        if (!manuscript) body.Children.Add(purpose);
        var state = Identify(ChatNote(""), "ChatReferenceSummary");
        body.Children.Add(state);
        var dialog = ChatDialog(step ?? (newChat ? UiLanguage.Pick("引用到新对话", "Quote in a new chat")
            : intent is not null ? UiLanguage.Pick("引用旧对话", "Quote another chat") : UiLanguage.Pick("查看引用", "Review quote")),
            body, manuscript ? UiLanguage.Pick("加入当前稿","Add to draft") : step is not null ? UiLanguage.Pick("选好这一份","Select passage") : sending ? UiLanguage.Pick("引用并发送", "Quote and send")
                : newChat ? UiLanguage.Pick("引用到新对话", "New chat") : UiLanguage.Pick("使用选段", "Use selection"),
            canReselect ? UiLanguage.Pick("从原对话重选", "Reselect")
                : newChat && initial is not null && source is not null ? UiLanguage.Pick("加入当前稿","Add to draft")
                : step is not null && restrictTo is null ? UiLanguage.Pick("跳过这份","Skip this one")
                : sending && intent is not null && restrictTo is null ? UiLanguage.Pick("不引用，直接发", "Send without") : null);
        ChatReference? current = null;
        var chosen = "";
        var initializing = false;
        var start = 0;
        void Refresh()
        {
            var count = chosen.Length;
            dialog.IsPrimaryButtonEnabled = current is not null && !string.IsNullOrWhiteSpace(chosen);
            state.Text = !dialog.IsPrimaryButtonEnabled ? "" : manuscript
                ? UiLanguage.Pick($"摘录 {count:N0} 字。仅加入本会话的稿子。",$"Add {count:N0} characters to this chat’s draft.")
                : step is not null ? UiLanguage.Pick($"仅引用选中的 {count:N0} 字。", $"Only these {count:N0} characters will be used.") : sending
                ? UiLanguage.Pick($"本次只带入这 {count:N0} 字。", $"Only these {count:N0} characters will be used.")
                : UiLanguage.Pick($"将引用 {count:N0} 字。只加入草稿，不会自动发送。",
                    $"{count:N0} characters will be added to a draft. Nothing is sent yet.");
        }
        void SelectRange()
        {
            initializing = true;
            if (start >= 0 && QuoteText(chosen).Length < editor.Text.Length)
                editor.Select(start, QuoteText(chosen).Length);
            else editor.Select(0, 0);
            initializing = false;
        }
        void Preview(ChatReference? quote, string? full, string note)
        {
            initializing = true;
            current = quote;
            info.Text = note;
            chosen = quote?.Excerpt ?? "";
            // Markdown rendered by the bubble may not have raw formatting
            // markers. A failed mapping must never broaden a selection.
            start = QuoteText(full ?? "").IndexOf(QuoteText(chosen), StringComparison.Ordinal);
            editor.Text = start < 0 || full is null ? chosen : full;
            editor.Visibility = quote is null ? Visibility.Collapsed : Visibility.Visible;
            SelectRange();
            Refresh();
        }
        editor.SelectionChanged += (_, _) =>
        {
            if (initializing || current is null) return;
            chosen = string.IsNullOrWhiteSpace(editor.SelectedText) ? editor.Text : editor.SelectedText;
            Refresh();
        };

        IReadOnlyList<ChatReferenceHit> hits = [];
        void PreviewHit()
        {
            var hit = hits.FirstOrDefault(h => h.Id == ChoiceKey(matches));
            if (hit is null) return;
            var cue = hit.Cue.Length == 0 ? "" : UiLanguage.Pick("  后文提到「", "  Later: “") + hit.Cue
                + UiLanguage.Pick("」", "”");
            var quote = ChatReference.From(hit, ChoiceKey(purpose));
            Preview(quote, hit.Turn.Text, $"《{quote.Title}》  {quote.Speaker}  {hit.Session.UpdatedAt.LocalDateTime:g}{cue}");
        }
        void Search()
        {
            hits = projectOnly && intent is not null && query.Text == intent.Query
                ? ChatReferenceSearch.Choices(owner, sessions, intent with { Purpose = ChoiceKey(purpose) })
                : ChatReferenceSearch.Find(sessions, query.Text, ChoiceKey(purpose));
            matches.Items.Clear();
            foreach (var hit in hits)
            {
                var summary = ConversationSession.ShortTitle(hit.Turn.Text, 48);
                var caption = $"{hit.Session.Project}  {hit.Session.Title}  {hit.Session.UpdatedAt.LocalDateTime:g}  #{hit.Row + 1}  {hit.Turn.Label}";
                var item = new ComboBoxItem { Tag = hit.Id, Content = new TextBlock
                    { Text = caption + "\n" + summary, TextWrapping = TextWrapping.Wrap, MaxLines = 3, MaxWidth = 340,
                      TextTrimming = TextTrimming.CharacterEllipsis } };
                AutomationProperties.SetName(item, caption + "  " + summary);
                matches.Items.Add(item);
            }
            matches.Visibility = hits.Count == 0 ? Visibility.Collapsed : Visibility.Visible;
            if (hits.Count == 0)
                Preview(null, null, UiLanguage.Pick("未找到匹配的本机对话。可以换个关键词，或取消后粘贴原文。",
                    "No matching local chat. Try different words or cancel and paste the passage."));
            else if (hits.Select(h => h.Session.Id).Distinct().Skip(1).Any()
                || (restrictTo is not null && hits.Count > 1))
                Preview(null, null, UiLanguage.Pick("有多条匹配，请按日期和原句选择来源。", "Choose a source by date and text."));
            else matches.SelectedIndex = 0;
        }
        if (intent is not null)
        {
            matches.SelectionChanged += (_, _) => PreviewHit();
            query.TextChanged += (_, _) => Search();
            Search();
        }
        else if (initial is not null) Preview(initial, source?.Text, $"《{initial.Title}》  {initial.Speaker}");

        ChatReference? quickChoice = null;
        var options = projectOnly && intent is not null && restrictTo is null && initial is null
            ? ChatReferenceSearch.ShortChoices(owner,sessions,intent) : [];
        if (options.Count > 0)
            ShowSourceChoices(dialog,body,options,sending,selected=>quickChoice=selected,() =>
            {
                Search();
                query.Focus(FocusState.Programmatic);
            });
        dialog.Opened += (_, _) =>
        {
            if (options.Count > 0) return;
            if (current is not null)
            {
                editor.Focus(FocusState.Programmatic);
                SelectRange();
            }
            else query.Focus(FocusState.Programmatic);
        };
        var result = await dialog.ShowAsync();
        if (_disposed || !ReferenceEquals(owner, _sessions.Active) ||
            (editing is not null && (!editing.IsEditing || !TranscriptItems.Contains(editing)))) return (ContentDialogResult.None,null);
        if (quickChoice is not null) return (ContentDialogResult.Primary,quickChoice);
        if (result == ContentDialogResult.Secondary && canReselect)
        {
            var (decision, replacement) = await PickReferenceAsync(null, newChat, new ChatReferenceIntent("", ChoiceKey(purpose)),
                sending, initial!.SessionId, editing, step, projectOnly);
            // Reselection is restricted to the same chat. Keep its original search term even
            // when the user cited only a short form of the title.
            return (decision, replacement is null ? null : replacement with { MatchedQuery = initial.MatchedQuery });
        }
        var addToDraft = result==ContentDialogResult.Secondary && newChat && initial is not null && source is not null;
        if ((manuscript || addToDraft) && current?.Resolve([owner]) is { } original)
        {
            // Map WinUI CR selections back to the actual Markdown, including CRLF.
            var normalized=QuoteText(original.Text);
            var excerpt=QuoteText(chosen);
            var at=editor.SelectionLength>0 && QuoteText(editor.Text)==normalized
                ? editor.SelectionStart : normalized.IndexOf(excerpt,StringComparison.Ordinal);
            if (at>=0 && at+excerpt.Length<=normalized.Length && normalized.AsSpan(at,excerpt.Length).SequenceEqual(excerpt))
            {
                int Position(int length)
                {
                    int raw=0;
                    for (int n=0;n<length;n++)
                    {
                        if (original.Text[raw++]=='\r' && raw<original.Text.Length && original.Text[raw]=='\n') raw++;
                    }
                    return raw;
                }
                chosen=original.Text[Position(at)..Position(at+excerpt.Length)];
            }
        }
        var choice = (result==ContentDialogResult.Primary || addToDraft) && current is not null && !string.IsNullOrWhiteSpace(chosen)
            ? current.WithExcerpt(chosen) with { Purpose = ChoiceKey(purpose),
                InferPurpose=false, Retained=ChoiceKey(purpose)=="decision" && QuoteText(current.Excerpt)==QuoteText(chosen) ? current.Retained : null,
                MatchedQuery = (sending || projectOnly) && intent is { Query.Length: > 0 } ? intent.Query : initial?.MatchedQuery } : null;
        return (result,choice);
    }

    private async Task<ContentDialogResult> EditReferenceAsync(ChatReference? initial, bool newChat,
        ChatReferenceIntent? intent = null, bool sending = false, TranscriptEntry? editing = null)
    {
        if (initial is { Count: > 1 } or {Retained:not null})
            return await ReviewQuotesAsync(initial,sending,editing) ? ContentDialogResult.Primary : ContentDialogResult.None;
        var (result,choice)=await PickReferenceAsync(initial,newChat,intent,sending,editing:editing);
        if (choice is not null)
        {
            if (newChat && result==ContentDialogResult.Secondary)
            {
                if (_expandedEditorMode==ExpandedEditorMode.ReadOnly && ExpandedEditorOverlay.IsHitTestVisible)
                    CloseExpandedEditor(commitText:false);
                var owner=_sessions.Active;
                SaveManuscript(owner,(owner.Manuscript ?? ChatManuscript.Empty).Append(choice));
                ShowBriefNotice(UiLanguage.Pick("已加入当前稿，原话和输入框保持不变。","Added to the draft. Messages and input are unchanged."));
                return result;
            }
            if (newChat)
            {
                if (_expandedEditorMode==ExpandedEditorMode.ReadOnly && ExpandedEditorOverlay.IsHitTestVisible)
                    CloseExpandedEditor(commitText:false);
                NewChatSession();
            }
            if (editing is not null) editing.SetEditQuote(choice);
            else if (!newChat && initial is null && _sessions.Active.DraftReference is { } existing)
                SetReferenceDraft(ChatReference.Combine([existing,choice]));
            else SetReferenceDraft(choice);
        }
        return result;
    }

    private async Task EditReferencePartAsync(ChatReference whole, ChatReference part, int slot)
    {
        var (_, edited) = await PickReferenceAsync(part, newChat: false);
        if (edited is null || _disposed || !ReferenceEquals(whole, _sessions.Active.DraftReference)) return;
        var replaced = whole.Parts().Select((item, at) => at == slot ? edited : item).ToArray();
        SetReferenceDraft(ChatReference.Combine(replaced));
    }
}
