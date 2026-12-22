using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private CancellationTokenSource? _adviceCancellation;

    private async Task<ChatRevisionAdvice> RequestRevisionAdviceAsync(ChatRevisionPlan plan, string prompt,
        CancellationToken token)
    {
        var manager = _shared.ModelManager;
        var client = _shared.ChatClient;
        if (manager is null || client is null || _shared.ModelConfig is null || _shared.Paths is null ||
            _shared.ModelConfig.Validate(true,_shared.Paths.ProjectRoot).Count > 0)
            throw new InvalidOperationException(UiLanguage.Pick("请先在设置中准备文本模型。", "Set up the text model in Settings first."));
        if (_shared.Generations.Count != 0 || VideoPanel?.IsGenerating == true || HanhuaPanel?.IsBusy == true)
            throw new InvalidOperationException(UiLanguage.Pick("另一个任务还在运行，结束后可重试。", "Another task is running. Try again later."));
        if (_shared.Settings.EnforceTextVideoModelExclusivity && VideoPanel is not null)
            await VideoPanel.ReleaseModelAsync(token);
        await manager.EnsureAvailableAsync(token);
        token.ThrowIfCancellationRequested();
        UpdateTextModelStatus(manager.OwnsModel ? ModelLifecycleState.Ready : ModelLifecycleState.Reused);
        var context = manager.EffectiveContextSize > 0 ? manager.EffectiveContextSize : _shared.ActiveModelSettings.ContextSize;
        var output = Math.Min(720, Math.Max(128, _shared.Settings.MaxOutputTokens));
        var messages = ChatRevisionAdvisor.Messages(plan,prompt);
        var options = ChatGenerationOptions.FromSettings(_shared.Settings, _shared.ActiveModelSettings.ModelAlias, output,
            enableThinking:false) with
        {
            Temperature = 0.15, Stream = false, CachePrompt = false, SlotId = 0,
            ReasoningBudget = null, ReasoningEffort = null,
            ResponseFormat = ChatRevisionAdvisor.ResponseFormat,
        };
        var tokens = await client.ForTemplate(options).CountAsync(messages, token);
        if (tokens > ContextBudget.InputTokenBudget(new ContextWindowPolicy(context,output)))
            throw new InvalidOperationException(UiLanguage.Pick("两版全文超出模型窗口。可以直接核对下方预览，或增大上下文后再试。",
                "Both drafts do not fit. Review the preview or increase context first."));
        _shared.LastModelSessionId = null;
        var result = await client.CompleteWithDetailsAsync(messages,options,token);
        token.ThrowIfCancellationRequested();
        return ChatRevisionAdvisor.Read(plan,result.Content);
    }

    private void AttachRevisionAdvisor(ContentDialog dialog, StackPanel row, ChatRevisionPlan plan, string prompt,
        Action<ChatRevisionAdvice> apply)
    {
        var normal = UiLanguage.Pick("用本机模型找相似表达", "Find similar wording locally");
        var stop = UiLanguage.Pick("停止分析", "Stop analysis");
        var button = MaterialAction(normal,"AnalyzeChatRevision");
        var status = Identify(ChatNote(UiLanguage.Pick("可选。只分析这条提问、两版回答和修改说明，建议须勾选后才会采用。",
            "Optional. Checks the question, both drafts and edit note. Select suggestions to apply them.")), "ChatAdviceStatus");
        row.Children.Add(button);
        row.Children.Add(status);
        var closed = false;
        CancellationTokenSource? request = null;
        dialog.Closing += (_,_) =>
        {
            closed = true;
            request?.Cancel();
        };
        button.Click += async (_,_) =>
        {
            if (request is not null) { request.Cancel(); return; }
            if (_adviceCancellation is not null) return;
            using var cancel = new CancellationTokenSource();
            _adviceCancellation = request = cancel;
            status.Text = UiLanguage.Pick("正在分析改动。可以停止，或直接采用下面的预览。", "Looking for related wording. Stop or apply the preview at any time.");
            button.Content = stop;
            AutomationProperties.SetName(button,stop);
            try
            {
                var advice = await RequestRevisionAdviceAsync(plan,prompt,cancel.Token);
                if (closed || _disposed) return;
                if (!advice.Valid)
                {
                    status.Text = UiLanguage.Pick("没有读到可核对的建议，原稿和勾选均已保留。", "No verifiable suggestions. Your draft and choices are unchanged.");
                    return;
                }
                apply(advice);
                var count = advice.Suggestions.Count;
                var omitted = advice.Rejected;
                var found = UiLanguage.Pick($"找到 {count} 处可选建议。", $"{count} optional suggestions. ");
                var note = omitted == 0 ? "" : UiLanguage.Pick($"已排除 {omitted} 处受保护、重复或无法定位的建议。",
                    $"Skipped {omitted} protected, duplicate or unmatched changes. ");
                status.Text = found + note + (advice.Reason.Length > 0 ? "\n" + UiLanguage.Pick("推测原因　", "Possible intent  ") + advice.Reason : "");
                button.Visibility = Visibility.Collapsed;
            }
            catch (OperationCanceledException) when (cancel.IsCancellationRequested)
            {
                if (!closed && !_disposed) status.Text = UiLanguage.Pick("已停止分析，草稿保留。","Analysis stopped. Draft retained.");
            }
            catch (Exception error)
            {
                if (!closed && !_disposed)
                    status.Text = UiLanguage.Pick("分析没有完成，仍可手动采用修改。", "Could not finish. You can still apply the edit. ")
                        + ConversationSession.ShortTitle(error.Message,150);
            }
            finally
            {
                _adviceCancellation = request = null;
                if (!closed && !_disposed)
                {
                    button.Content = normal;
                    AutomationProperties.SetName(button,normal);
                }
            }
        };
    }
}
