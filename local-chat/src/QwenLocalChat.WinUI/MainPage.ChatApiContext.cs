using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static string DescribeApiLimits(ApiContextBudget budget)
    {
        var output = budget.OutputLimit?.ToString("N0") ?? UiLanguage.Pick("服务默认（未知）", "service default (unknown)");
        var label = budget.InputLimitOnly ? UiLanguage.Pick("输入上限", "input limit") : UiLanguage.Pick("上下文上限", "context limit");
        var size = budget.ServiceLimit?.ToString("N0") ?? UiLanguage.Pick("未知", "unknown");
        return UiLanguage.Pick($"API 输出上限 {output}  {label} {size}", $"API output limit {output}  {label} {size}");
    }

    private static string DescribeApiBudget(ApiContextBudget budget)
    {
        var summary = DescribeApiLimits(budget) + "\n" + UiLanguage.Pick($"已选文字 {budget.Characters:N0} 个字符。", $"Selected text has {budget.Characters:N0} characters. ");
        if (budget.EstimatedTextTokens is not { } estimate)
            return summary + UiLanguage.Pick("分词方式未知，无法估算剩余容量。", "Tokenization is unknown. Remaining capacity cannot be estimated.");
        var basis = budget.DeepSeek ? "DeepSeek" : UiLanguage.Pick("英文经验值", "English text heuristic");
        summary += UiLanguage.Pick($"粗估 {estimate:N0} 词元（{basis}）。", $"About {estimate:N0} tokens ({basis}). ");
        if (budget.EstimatedSpare is { } spare)
            summary += spare < 0
                ? UiLanguage.Pick($"预计超出约 {-spare:N0} 词元，可缩短选段或不带旧问答。", $"May exceed the limit by {-spare:N0} tokens. Shorten the excerpt or omit history. ")
                : UiLanguage.Pick($"预计还余 {spare:N0} 词元。", $"About {spare:N0} tokens left. ");
        else summary += UiLanguage.Pick("剩余容量未知。", "Remaining capacity unknown. ");
        return summary + UiLanguage.Pick("估算不含消息结构和图片，实际以服务计数为准。", "The estimate excludes message structure and images. Actual usage may differ.");
    }

    private static void AddApiSourceNotice(StackPanel panel, ChatReference part, int index)
    {
        if (part.WebModelAddress is not { } source) return;
        var edited = part.WebOriginalExcerpt is not null;
        if (part.WebPastedAt is not null)
        {
            var message = edited
                ? UiLanguage.Pick("手动摘录，已整理。只发送改文和以下地址，原选段留在本机。", "Edited paste. Only the edited passage and the address below are included. The original stays on this device.")
                : UiLanguage.Pick("手动摘录。随选段发送以下地址。", "Pasted excerpt. The selection includes this address.");
            panel.Children.Add(Identify(ChatNote(message + UiLanguage.Pick("来源未联网核验。\n", " Source not verified online.\n") + source), "ApiPastedSourceNotice" + index));
            return;
        }
        var type = edited ? UiLanguage.Pick("用户整理的网页摘录", "User-edited web excerpt")
                          : UiLanguage.Pick("网页摘录", "Web excerpt");
        panel.Children.Add(ChatNote(UiLanguage.Pick(
            $"{type}。随选段发送以下来源及读取时间。\n{source}\n{part.WebRetrievedAt:O}",
            $"{type}. The selection includes this source and retrieval time.\n{source}\n{part.WebRetrievedAt:O}")));
    }

    private void AddApiContextBoundaryChip()
    {
        var owner = _sessions.Active;
        if (SelectedChatApi is not { } profile || owner.History.Count == 0
            || _skipMemoryOnce.Contains(owner.Id) || _shared.Settings.MaxHistoryRounds <= 0
            || owner.DraftReference is not null || _attachmentPaths.Count > 0
            || ManuscriptRequest.Requested(InputBox.Text)) return;
        var approved = ValidApiHistoryApproval(owner, profile, out _);
        var included = (ChatApiHistory.Build(owner.History, profile.ScopeId, "", _shared.Settings.MaxHistoryRounds,
            ChatApiHistory.CaptureEdits(owner)).Count - 1) / 2;
        var possible = Math.Min((owner.History.Count + 1) / 2, _shared.Settings.MaxHistoryRounds);
        if (!approved && included >= possible) return;
        var chip = MaterialAction(approved
            ? UiLanguage.Pick("已选旧参数前文  查看", "Previous-parameter history selected  Review")
            : included == 0 ? UiLanguage.Pick("旧问答未自动带入  查看", "Prior exchanges excluded  Review")
            : UiLanguage.Pick("部分旧问答未带入  查看", "Some prior exchanges excluded  Review"), "ApiContextBoundaryChip");
        chip.Click += ApiContextPreview_Click;
        ChatAttachmentsHost.Items.Add(chip);
    }

    private static bool SelectingApiText(IReadOnlyList<string> paths)
        => paths is [var file] && ChatAttachmentCatalog.KindFor(file) == ChatAttachmentKind.Text;

    private bool OmitApiHistory(ConversationSession owner, bool hasMaterial)
        => hasMaterial || _skipMemoryOnce.Contains(owner.Id);

    private async void ApiContextPreview_Click(object sender, RoutedEventArgs args)
    {
        var owner = _sessions.Active;
        if (SelectedChatApi is not { } profile) { SetNotice(SelectApiAgain, WarningText); return; }
        var prompt = InputBox.Text.Trim();
        var hasSelectedMaterial = owner.DraftReference is not null || _attachmentPaths.Count > 0 || ManuscriptRequest.Requested(prompt);
        var omit = OmitApiHistory(owner, hasSelectedMaterial);
        var rounds = omit ? 0 : _shared.Settings.MaxHistoryRounds;
        var modelPrompt = owner.DraftReference?.Wrap(prompt) ?? prompt;
        var scope = profile.ScopeId;
        if (!omit && ValidApiHistoryApproval(owner, profile, out var approval))
        {
            scope = approval.OldScope;
            rounds = approval.Rounds;
        }
        var messages = ChatApiHistory.Build(owner.History, scope, modelPrompt, rounds, ChatApiHistory.CaptureEdits(owner));
        var budget = ApiContextBudget.For(profile, messages.Select(m => m.Content),
            _attachmentPaths.Any(path => ChatAttachmentCatalog.KindFor(path) == ChatAttachmentKind.Image));
        var panel = new StackPanel { Spacing = 8 };
        var prior = (messages.Count - 1) / 2;
        panel.Children.Add(ChatNote(UiLanguage.Pick(
            $"将向 {CurrentApiLabel(profile)} 发送本次提问和 {prior} 轮完整问答。改稿或换连接后请重新核对。",
            $"{CurrentApiLabel(profile)} will receive this question and {prior} complete exchanges. Review again if the chat or connection changes.")));
        if (_attachmentPaths.Count != 0)
            panel.Children.Add(ChatNote(UiLanguage.Pick("文字附件发送时须选择并核对；PDF 须先选页。单张 PNG、JPEG 或 WebP 仅在 OpenAI Chat 或 Responses 且模型声明支持图片时可发。多份附件暂不支持。", "Text requires selection and review; PDFs require a page. One PNG, JPEG or WebP can be sent only with OpenAI Chat or Responses when the model declares image support. Multiple attachments are not yet supported.")));
        if (ManuscriptRequest.Requested(prompt))
            panel.Children.Add(ChatNote(UiLanguage.Pick("当前稿还未选段；发送时须选取并核对。", "The draft excerpt is not selected yet; sending requires selection and review.")));
        else if (owner.DraftReference is null && ChatReferenceSearch.RequiresApiSelection(prompt, owner, _sessions.Sessions,
            scope, rounds, selectingText: SelectingApiText(_attachmentPaths)))
            panel.Children.Add(ChatNote(UiLanguage.Pick("自动检索引用暂不支持，发送会被阻止。", "Automatic reference lookup is not supported and will block sending.")));
        panel.Children.Add(Identify(ChatNote(DescribeApiBudget(budget)), "ApiContextBudget"));
        for (var i = 0; i < messages.Count - 1; i++)
        {
            var item = messages[i];
            var field = ChatField("ApiContextRow" + i, item.Role == "user" ? UiLanguage.Pick("提问", "Question") : UiLanguage.Pick("回答", "Answer"), item.Content, multiline: true);
            field.IsReadOnly = true;
            field.MaxHeight = 150;
            panel.Children.Add(field);
        }
        if (owner.DraftReference is { } reference)
            foreach (var (part, index) in reference.Parts().Select((part, index) => (part, index)))
            {
                AddApiSourceNotice(panel, part, index);
                var field = ChatField("ApiContextReference" + index, part.Title + "  " + part.PurposeLabel, part.Evidence, multiline: true);
                field.IsReadOnly = true;
                field.MaxHeight = 150;
                panel.Children.Add(field);
            }
        var current = ChatField("ApiContextQuestion", UiLanguage.Pick("当前输入", "Current input"), prompt, multiline: true);
        current.IsReadOnly = true;
        current.MaxHeight = 150;
        panel.Children.Add(current);
        var dialog = ChatDialog(UiLanguage.Pick("API 发送范围", "API context"), panel, UiLanguage.Pick("关闭", "Close"),
            UiLanguage.Pick("下次不带旧问答", "Skip prior exchanges next time"));
        if (await dialog.ShowAsync() == ContentDialogResult.Secondary && !_disposed && ReferenceEquals(owner, _sessions.Active)
            && SelectedChatApi == profile)
        {
            if (FindGeneration(owner.Id) is not null || _shared.ChatQueue.Position(owner.Id) is not null)
            {
                SetNotice(UiLanguage.Pick("请等当前请求结束，再选择下次要带的问答。", "Wait for this request to finish before choosing history for the next one."), WarningText);
                return;
            }
            SkipPriorContextOnce(owner);
        }
    }
}
