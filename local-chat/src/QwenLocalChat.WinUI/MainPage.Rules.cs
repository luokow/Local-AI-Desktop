using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private string _composerRuleState = "";
    private readonly HashSet<string> _skipInstructionOnce = new(StringComparer.Ordinal);

    private static string RuleScopeName(ChatRule rule)
        => rule.Scope == "project" ? rule.Project : UiLanguage.Pick("通用", "All chats");

    private string RulePreviewKey()
    {
        if (_sessions.Sessions.Count == 0) return "";
        var session = _sessions.Active;
        if (session.IsTemporary) return "";
        if (_sessions.ChatRules.Count == 0) return session.Project;
        var matches = _sessions.RulesFor(session.Project, InputBox.Text);
        return session.Project + string.Concat(matches.Select(r => $"|{r.Id}:{r.Revision}:{session.SkippedRuleIds.Contains(r.Id)}"));
    }

    private void AddRuleChip()
    {
        var session = _sessions.Active;
        _composerRuleState = RulePreviewKey();
        if (_composerRuleState.Length == 0) return;
        var rules = _sessions.RulesFor(session.Project,InputBox.Text);
        var active = rules.Count(r => !session.SkippedRuleIds.Contains(r.Id));
        var project = ConversationSession.ShortTitle(session.Project,14);
        var label = rules.Count == 0 ? UiLanguage.Pick("项目  ", "Project  ") + project
            : project + (project.Length > 0 ? "  " : "") + (active == 0
                ? UiLanguage.Pick("本轮已跳过约定","Rules skipped")
                : UiLanguage.Pick($"采用 {active} 条约定", $"{active} rules in use"));
        var button = MaterialAction(label,rules.Count == 0 ? "ChatProjectChip" : "ReviewChatRules");
        button.Content = new TextBlock { Text = label, MaxWidth = 226, TextTrimming = TextTrimming.CharacterEllipsis };
        if (rules.Count == 0) button.Click += ChatRuleMenu_Click;
        else
        {
            ToolTipService.SetToolTip(button,string.Join("\n",rules.Select(r => RuleScopeName(r) + "  " + r.Instruction)));
            button.Click += async (_,_) => await ReviewMatchedRulesAsync(session,rules);
        }
        ChatAttachmentsHost.Items.Add(button);
    }

    private void AddSessionInstructionChip()
    {
        var session = _sessions.Active;
        var instruction = session.SystemInstruction?.Trim() ?? "";
        if (instruction.Length == 0) return;
        var skipped = _skipInstructionOnce.Contains(session.Id);
        var label = (skipped
                ? UiLanguage.Pick("本会话指令（下一条已跳过）  ", "Chat instruction (next skipped)  ")
                : UiLanguage.Pick("本会话指令  ", "Chat instruction  "))
            + ConversationSession.ShortTitle(instruction, 42);
        var button = MaterialAction(label, "ReviewChatInstruction");
        button.Content = new TextBlock { Text = label, MaxWidth = 280, TextTrimming = TextTrimming.CharacterEllipsis };
        AutomationProperties.SetName(button, label);
        ToolTipService.SetToolTip(button, instruction);
        button.Click += (_, _) => ChatInstructionFlyout.ShowAt(button);
        var menu = new MenuFlyout();
        var skip = new MenuFlyoutItem { Text = skipped
            ? UiLanguage.Pick("恢复下一条使用", "Use for next message")
            : UiLanguage.Pick("下一条不使用", "Skip for next message") };
        AutomationProperties.SetAutomationId(skip, "SkipChatInstructionOnce");
        skip.Click += (_, _) =>
        {
            if (_sessions.Active.Id != session.Id) return;
            if (skipped) _skipInstructionOnce.Remove(session.Id);
            else _skipInstructionOnce.Add(session.Id);
            RebuildChatAttachmentChips();
            SetNotice(skipped
                ? UiLanguage.Pick("下一条消息会继续使用本会话指令。", "The next message will use this chat instruction.")
                : UiLanguage.Pick("下一条消息不会使用本会话指令。", "The next message will not use this chat instruction."), MutedText);
        };
        menu.Items.Add(skip);
        button.ContextFlyout = menu;
        ChatAttachmentsHost.Items.Add(button);
    }

    private async Task ReviewMatchedRulesAsync(ConversationSession session, IReadOnlyList<ChatRule> rules)
    {
        var body = new StackPanel { Spacing = 8 };
        body.Children.Add(ChatNote(UiLanguage.Pick("只对下一条消息生效。取消勾选不会停用已保存的约定。",
            "For the next message only. Unchecking a rule here keeps it available later.")));
        var checks = new List<(string Id, CheckBox Box)>();
        foreach (var rule in rules)
        {
            var term = rule.Match(session.Project,InputBox.Text);
            var match = RuleScopeName(rule) + "    " + UiLanguage.Pick("匹配「", "Matched “") + term + UiLanguage.Pick("」", "”");
            body.Children.Add(Identify(ChatNote(match), "ChatRuleMatch_" + checks.Count));
            var box = ChatCheck("UseChatRule_" + checks.Count, ChatNote(rule.Instruction),
                !session.SkippedRuleIds.Contains(rule.Id));
            AutomationProperties.SetName(box,rule.Instruction);
            checks.Add((rule.Id,box));
            body.Children.Add(box);
        }
        var result = await ChatDialog(UiLanguage.Pick("本轮采用的约定", "Rules for this message"),body,
            UiLanguage.Pick("确定", "Done"), UiLanguage.Pick("管理约定", "Manage")).ShowAsync();
        if (session != _sessions.Active) return;
        if (result == ContentDialogResult.Secondary) { await ManageChatRulesAsync(session); return; }
        if (result != ContentDialogResult.Primary) return;
        foreach (var (id,box) in checks)
        {
            if (box.IsChecked == true) session.SkippedRuleIds.Remove(id);
            else session.SkippedRuleIds.Add(id);
        }
        SaveRuleSettings();
    }

    private async void ChatRuleMenu_Click(object sender, RoutedEventArgs e)
    {
        if (_restoreSessions is { IsCompleted: false }) await _restoreSessions;
        if (!_disposed) await ManageChatRulesAsync(_sessions.Active);
    }

    private void SaveRuleSettings()
    {
        CaptureActiveSession();
        RebuildChatAttachmentChips();
        RefreshSessionPicker();
        PersistSessions();
        InputBox.Focus(FocusState.Keyboard);
    }

    private async Task ManageChatRulesAsync(ConversationSession session)
    {
        var projects = _sessions.Sessions.Select(s => s.Project).Concat(_sessions.ChatRules.Select(r => r.Project))
            .Where(s => !string.IsNullOrWhiteSpace(s)).Distinct(StringComparer.OrdinalIgnoreCase)
            .OrderBy(s => s).ToArray();
        var name = ChatField("ChatProjectName",UiLanguage.Pick("这条对话的项目", "Project for this chat"),session.Project,80);
        name.PlaceholderText = UiLanguage.Pick("输入项目名，留空表示不分项目", "Enter a name or leave blank for no project");
        var body = new StackPanel { Spacing = 8 };
        if (projects.Length > 0)
        {
            var existing = ChatChoice(UiLanguage.Pick("选择已有项目", "Choose an existing project"), "ChatProjectChoices",
                projects.Select(s => (s,s)).Prepend(("",UiLanguage.Pick("未分项目", "No project"))),session.Project);
            existing.SelectionChanged += (_,_) => name.Text = ChoiceKey(existing);
            body.Children.Add(existing);
        }
        body.Children.Add(name);
        body.Children.Add(ChatNote(UiLanguage.Pick(
            "同名项目可共用已确认的约定。更换项目只影响后续提问，原有聊天记录保留。项目对话独立于共享记忆。",
            "Chats in a project share confirmed rules. Moving a chat keeps its history and affects future prompts. Projects do not use shared memory.")));
        var list = new StackPanel { Spacing = 6 };
        body.Children.Add(list);
        ChatRule? selected = null;
        var dialog = ChatDialog(UiLanguage.Pick("项目与约定", "Projects and rules"),body,UiLanguage.Pick("保存项目", "Save project"));
        void ShowRules()
        {
            list.Children.Clear();
            if (!string.Equals(name.Text.Trim(), session.Project, StringComparison.OrdinalIgnoreCase))
            {
                list.Children.Add(ChatNote(UiLanguage.Pick("先保存项目，再重新打开这里管理约定。", "Save the project first, then reopen to manage rules.")));
                return;
            }
            var available = _sessions.ChatRules.Where(r => r.InScope(session.Project))
                .OrderByDescending(r => r.Scope == "project").ThenByDescending(r => r.UpdatedAt).ToArray();
            if (available.Length == 0)
            {
                list.Children.Add(ChatNote(UiLanguage.Pick("还没有可用约定。修改一条回答后，可在预览中选择保存范围。",
                    "No rules yet. Revise a reply and choose a scope when reviewing the edit.")));
                return;
            }
            list.Children.Add(ChatNote(UiLanguage.Pick("选择一条约定，查看来源或修改", "Choose a rule to review or edit")));
            for (var i = 0; i < available.Length; i++)
            {
                var r = available[i];
                var caption = RuleScopeName(r) + "    " + (r.Enabled ? UiLanguage.Pick("使用中", "On") : UiLanguage.Pick("已停用", "Off"))
                    + "    " + r.Trigger + "\n" + ConversationSession.ShortTitle(r.Instruction,90);
                var open = Identify(new Button { Style = (Style)Application.Current.Resources["ToolbarButtonStyle"], HorizontalAlignment = HorizontalAlignment.Stretch, HorizontalContentAlignment = HorizontalAlignment.Left,
                    Content = new TextBlock { Style = (Style)Application.Current.Resources["DialogBodyTextStyle"], Text = caption, TextWrapping = TextWrapping.Wrap } }, "ManageChatRule_" + i);
                AutomationProperties.SetName(open,caption);
                open.Click += (_,_) => { selected = r; dialog.Hide(); };
                list.Children.Add(open);
            }
        }
        name.TextChanged += (_,_) => ShowRules();
        ShowRules();
        var action = await dialog.ShowAsync();
        if (session != _sessions.Active || _disposed) return;
        if (selected is not null) { await EditChatRuleAsync(selected); return; }
        if (action != ContentDialogResult.Primary) return;
        var next = name.Text.Trim();
        if (next != session.Project) session.SkippedRuleIds.Clear();
        session.Project = next;
        SaveRuleSettings();
    }

    private async Task EditChatRuleAsync(ChatRule rule)
    {
        var origin = _sessions.Find(rule.SourceSession);
        var row = origin?.Transcript.FindIndex(t => t.TurnId == rule.SourceTurn && TranscriptPresentationPolicy.IsAssistant(t.Label)) ?? -1;
        var source = row >= 0 ? $"《{origin!.Title}》  #{row + 1}" : UiLanguage.Pick("原消息已不可用","Source no longer available");
        var trigger = ChatField("RuleEditTrigger", UiLanguage.Pick("触发关键词，用顿号分开", "Match any of these comma-separated terms"),rule.Trigger,120);
        var instruction = ChatField("RuleEditInstruction",UiLanguage.Pick("具体约定", "Instruction"),rule.Instruction,600,true);
        var enabled = ChatCheck("RuleEnabled", UiLanguage.Pick("启用约定", "Enabled"), rule.Enabled);
        var body = new StackPanel { Spacing = 10, Children =
        {
            ChatNote(RuleScopeName(rule) + "    " + rule.CreatedAt.LocalDateTime.ToString("g") + "\n" + source),
            trigger, instruction, enabled,
        }};
        var dialog = ChatDialog(UiLanguage.Pick("修改约定", "Edit rule"), body, UiLanguage.Pick("保存", "Save"),
            UiLanguage.Pick("撤回约定", "Remove"));
        void Validate() => dialog.IsPrimaryButtonEnabled = ChatRule.IsValid(rule with { Trigger = trigger.Text, Instruction = instruction.Text });
        trigger.TextChanged += (_,_) => Validate();
        instruction.TextChanged += (_,_) => Validate();
        var action = await dialog.ShowAsync();
        if (action == ContentDialogResult.Primary)
        {
            _sessions.UpdateRule(rule.Id,trigger.Text,instruction.Text,enabled.IsChecked == true);
            ShowBriefNotice(UiLanguage.Pick("已保存，之后的匹配按新设置处理。", "Saved for future matches."));
        }
        else if (action == ContentDialogResult.Secondary)
        {
            var panel = new StackPanel { Spacing = 12, Children =
            {
                Identify(ChatNote(rule.Instruction),"ChatRuleRemoval"),
                ChatNote(UiLanguage.Pick("之后不再使用这条约定，已有回答保持原样。", "Remove this rule for future requests. Existing replies will be kept.")),
            }};
            if (await ChatDialog(UiLanguage.Pick("撤回约定", "Remove rule"),panel,UiLanguage.Pick("确认撤回","Remove")).ShowAsync()
                != ContentDialogResult.Primary) return;
            _sessions.RemoveRule(rule.Id);
            foreach (var session in _sessions.Sessions) session.SkippedRuleIds.Remove(rule.Id);
            ShowBriefNotice(UiLanguage.Pick("已撤回约定。", "Rule removed."));
        }
        else return;
        SaveRuleSettings();
    }
}
