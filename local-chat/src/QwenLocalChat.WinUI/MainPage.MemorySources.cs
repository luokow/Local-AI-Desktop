using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private async void MemorySources_Click(object sender, RoutedEventArgs e)
        => await ShowMemorySourcesAsync(null);

    private async Task ShowMemorySourcesAsync(AnswerEvidence? evidence)
    {
        if (_restoreSessions is { IsCompleted: false }) await _restoreSessions;
        if (_disposed || _sessions.Active.IsTemporary) return;
        var owner = _sessions.Active;
        var items = evidence?.Items.Where(x => x.Id.Length > 0 && x.Kind is "memory" or "rule")
            .DistinctBy(x => (x.Kind, x.Id)).ToArray() ??
            _sessions.Memory.Suppressed.Order().Select(key => new AnswerSource("memory", key, "")).ToArray();
        var body = new StackPanel { Spacing = 12 };
        body.Children.Add(ChatNote(UiLanguage.Pick(
            "「本次忽略」只管下一条。「停用」从下次检索起对本工作区所有对话生效。含该编号或无法核对来源的整组记忆都会跳过。已有对话、其他来源、手选内容和在途请求不变。",
            "Ignore once applies to the next message. Suppression applies to future lookups across chats in this workspace. A whole group is skipped if it includes that ID or lacks verifiable sources. Existing messages, other sources, manual selections and in-flight requests remain.")));
        body.Children.Add(ChatNote(UiLanguage.Pick(
            "这里只能停用或恢复引用。当前 MemOS 接口不支持逐条删除。关记忆、移除对话都不会清除记忆库、聊天日志或服务方记录。",
            "These controls only change future use. This MemOS interface cannot delete individual records. Turning memory off or removing a chat does not erase memory, logs or provider records.")));
        if (items.Length == 0) body.Children.Add(ChatNote(UiLanguage.Pick(
            "没有停用的来源。可从回复的「本次回答依据」查看来源并逐条停用。",
            "No suppressed sources. Open Sources for this reply to review and suppress individual sources.")));
        var dialog = Identify(ChatDialog(UiLanguage.Pick("记忆来源", "Memory sources"), body, ""), "MemorySourcesDialog");
        dialog.CloseButtonText = UiLanguage.Pick("关闭", "Close");
        Action? change = null;
        ChatRule? edit = null;
        var index = 0;
        foreach (var source in items)
        {
            var key = source.Id;
            var rule = source.Kind == "rule" ? _sessions.ChatRules.FirstOrDefault(r => r.Id == key) : null;
            var title = source.Kind == "rule" ? rule is null ? UiLanguage.Pick("约定已撤回", "Rule removed") : RuleScopeName(rule)
                : "MemOS";
            var detail = title + "  " + key + (source.Text.Length == 0 ? "" : "\n" + source.Text);
            var text = Identify(ChatNote(detail), "MemoryDetail_" + index);
            text.TextWrapping = TextWrapping.Wrap;
            body.Children.Add(text);
            if (source.Kind == "rule" && rule == null) { index++; continue; }
            var suppress = !_sessions.Memory.Suppressed.Contains(key);
            var label = rule != null ? UiLanguage.Pick("查看原约定…", "Review rule…")
                : suppress ? UiLanguage.Pick("以后停用", "Suppress") : UiLanguage.Pick("恢复使用", "Allow again");
            var button = MaterialAction(label, "MemoryChange_" + index++);
            button.Click += (_, _) =>
            {
                if (rule != null) edit = rule;
                else change = () =>
                {
                    if (!_sessions.Memory.SetSuppressed(key, suppress, PersistSessions))
                        SetNotice(UiLanguage.Pick("未能保存，保留原设置。", "Could not save. Previous settings kept."), WarningText);
                    else ShowBriefNotice(suppress ? UiLanguage.Pick("已停用，记忆原件仍保留。", "Suppressed. Original retained.")
                        : UiLanguage.Pick("已恢复使用。", "Source allowed again."));
                };
                dialog.Hide();
            };
            body.Children.Add(button);
        }
        await dialog.ShowAsync();
        if (_disposed || !ReferenceEquals(owner, _sessions.Active)) return;
        if (edit != null && _sessions.ChatRules.Contains(edit)) await EditChatRuleAsync(edit);
        else change?.Invoke();
    }
}
