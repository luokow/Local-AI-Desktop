using System.Diagnostics;
using System.Text;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private bool _comparingApi;
    private CancellationTokenSource? _comparisonStop;

    private void AppendChatComparison(MenuFlyout menu, string owner, string? blocked)
    {
        var item = Identify(new MenuFlyoutItem
        {
            Text = _sessions.Active.IsTemporary
                ? Pick("同题对比需先转存临时对话", "Save temporary chat to compare")
                : Pick("同题对比两个 API…", "Compare two API models…"),
            IsEnabled = blocked == null && !_comparingApi && CanCompareChat(owner)
        }, "ChatApiCompare");
        item.Click += (_, _) => DispatcherQueue.TryEnqueue(() => CompareChatApis(owner));
        menu.Items.Add(item);
    }

    private bool CanCompareChat(string owner) =>
        !_disposed && XamlRoot != null && SelectedWorkspace == ChatModeItem && MenuSessionId == owner && !_sessions.Active.IsTemporary
        && _shared.SessionStore != null && _restoreSessions is not { IsCompleted: false }
        && !ChatHasPendingTurn(owner) && !_shared.ApplyingSettings
        && !(SettingsPanel.IsHitTestVisible && SettingsPanel.IsDirty());

    private async void CompareChatApis(string owner)
    {
        if (_comparingApi || _shared.Paths == null || !CanCompareChat(owner)) return;
        _comparingApi = true;
        try
        {
            var store = new ChatApiStore(_shared.Paths.LocalChatRoot);
            var profiles = store.LoadAll();
            if (profiles.Count < 2)
            {
                var note = new StackPanel { Spacing = 8 };
                note.Children.Add(ChatNote(Pick("请选择两个已保存的对话 API。可在同一服务添加模型，也可添加另一家服务。本机模型会使用不同的上下文，暂不参加同题对比。",
                    "Two saved chat API models are needed. Add another model to a service or connect a second service. Local models use a different context and are excluded.")));
                var setup = ChatDialog(Pick("同题对比", "Compare models"), note, Pick("管理 API 连接", "Manage APIs"), owner: "CompareChatSetup");
                Identify(setup, "ApiCompareSetupDialog");
                if (await setup.ShowAsync() == ContentDialogResult.Primary && CanCompareChat(owner))
                    OpenSettings(SettingsSectionKind.Text, showChatApi: true);
                return;
            }
            var source = _sessions.Active;
            var draft = InputBox.Text;
            var question = (InputBox.SelectionLength > 0 ? InputBox.SelectedText : draft).Trim();
            var reference = source.DraftReference;
            if (question.Length == 0 || reference is not null && !reference.ValidSnapshot()
                || _attachmentPaths.Count > 0 || ManuscriptRequest.Requested(question)
                || reference is null && ChatReferenceSearch.RequiresApiSelection(question, source, _sessions.Sessions))
            {
                SetNotice(Pick("请输入问题。对比只用文字和手动引用的选段，请先移除附件，或把要比较的文字粘贴到输入框。",
                    "Enter a question. Compare uses text and manual excerpts only. Remove attachments or paste the selected text into the composer."), WarningText);
                InputBox.Focus(FocusState.Keyboard);
                return;
            }
            var panel = new StackPanel { Spacing = 12 };
            panel.Children.Add(ChatNote(Pick("只发下方文字，不带历史或记忆。仅限已配置的对话 API，本机模型的上下文不同。选好两项后分别授权，停止等待仍可能计费。",
                "Only the text below is sent, without history or memory. Saved chat APIs only. Local models use different context. Approve each request separately. Stopping may still incur charges.")));
            var sourceIndex = 0;
            foreach (var part in reference?.Parts() ?? []) AddApiSourceNotice(panel, part, sourceIndex++);
            var preview = new ChatTurnInput(question, [], reference).ModelText;
            var text = ChatField("ApiCompareText", Pick("两边将收到的文字", "Text for both models"), preview, multiline: true);
            text.IsReadOnly = true;
            panel.Children.Add(text);
            var options = new List<(string Key, string Label)> { ("", Pick("选择服务和模型", "Choose a service and model")) };
            var services = profiles.Select(p => p.ServiceId).Distinct().ToList();
            foreach (var profile in profiles)
                options.Add((profile.ScopeId, $"{services.IndexOf(profile.ServiceId) + 1}. {ApiLabel(profile)}"));
            var a = new ComparisonRow("A", options, panel);
            var b = new ComparisonRow("B", options, panel);
            var summary = Identify(ChatNote(""), "ApiCompareSummary");
            panel.Children.Add(summary);
            panel.Children.Add(ChatNote(Pick("收到的版本分别另存为对话。追问只沿用该版的完整问答，不再附带选段。原稿保留。",
                "Each answer is saved in its own chat. Follow-ups can include a complete exchange from that chat without reattaching the excerpt. The original draft stays intact.")));
            var actions = new ChipWrapPanel();
            actions.Children.Add(a.Send);
            actions.Children.Add(b.Send);
            var stop = ComparisonButton("Stop", Pick("停止等待", "Stop waiting"));
            actions.Children.Add(stop);
            panel.Children.Add(actions);
            a.AddResult(panel);
            b.AddResult(panel);
            var dialog = ChatDialog(Pick("同题对比", "Compare models"), panel, "");
            Identify(dialog, "ApiCompareDialog");
            var back = Pick("返回原稿", "Back to draft");
            dialog.CloseButtonText = back;
            bool open = true;
            var settings = _shared.Settings;
            ChatApiComparison? pair = null;
            ConversationSession? chosen = null;
            bool Current() => open && CanCompareChat(owner) && ReferenceEquals(_sessions.Active, source)
                && InputBox.Text == draft && source.DraftReference == reference && _attachmentPaths.Count == 0;

            void Review()
            {
                if (a.Locked) return;
                var first = a.Resolve(profiles);
                var second = b.Resolve(profiles);
                pair = first != null && second != null && first.ScopeId != second.ScopeId
                    ? new ChatApiComparison(store, question, reference, first, second, settings.StreamResponses,
                        TimeSpan.FromSeconds(settings.RequestTimeoutSeconds)) : null;
                a.Describe(first, preview, settings.StreamResponses);
                b.Describe(second, preview, settings.StreamResponses);
                summary.Text = pair == null
                    ? Pick("请选择两个不同的目标。", "Choose two different targets.")
                    : ComparisonDifferences(pair);
                a.Send.IsEnabled = pair != null;
                b.Send.IsEnabled = false;
                stop.Visibility = Visibility.Collapsed;
            }

            void Choose(ComparisonRow row)
            {
                if (_comparisonStop != null || !Current() || row.Saved == null) return;
                chosen = row.Saved;
                dialog.Hide();
            }

            void Save(ComparisonRow row, ChatApiComparison.Target target)
            {
                if (target.Reply == null || row.Saved != null) return;
                if (!Current())
                {
                    row.Show(Pick("已收到，原稿已变，未保存。请先复制答复。", "Received, but the draft changed. Copy the unsaved answer before closing."));
                    return;
                }
                try
                {
                    CaptureActiveSession();
                    var title = Pick("对比 ", "Compare ") + row.Side + "  " +
                        ConversationSession.ShortTitle(target.Profile.Model, 14) + "  " + ConversationSession.ShortTitle(question);
                    row.Saved = _sessions.SaveComparison(target, title, _shared.SessionStore!);
                }
                catch (Exception)
                {
                    row.Show(Pick("已收到，未保存。请检查会话文件后重试保存，或先复制答复。关闭会丢失未保存的答复。",
                        "Received but not saved. Check the chat file and retry saving, or copy the answer. Closing discards unsaved answers."));
                    row.Save.Visibility = Visibility.Visible;
                    return;
                }
                row.Save.Visibility = Visibility.Collapsed;
                row.Use.Visibility = Visibility.Visible;
                row.Show(Pick("已保存到独立对话", "Saved in a separate chat") + "  " + ComparisonUsage(target));
                RefreshSessionPicker();
            }

            async Task SendAsync(ComparisonRow row, ChatApiComparison.Target target)
            {
                if (_comparisonStop != null || !row.Send.IsEnabled || pair == null) return;
                if (!Current() || pair.Text != preview || a.Resolve(profiles) != pair.A.Profile || b.Resolve(profiles) != pair.B.Profile)
                {
                    summary.Text = Pick("目标或原稿已变。请返回原稿重新核对，尚未发送。", "Draft or target changed. Return to the draft and review again. Nothing sent.");
                    return;
                }
                using var stopSource = new CancellationTokenSource();
                _comparisonStop = stopSource;
                a.Locked = b.Locked = true;
                a.Send.IsEnabled = b.Send.IsEnabled = false;
                a.Use.IsEnabled = b.Use.IsEnabled = false;
                dialog.CloseButtonText = Pick("停止等待", "Stop waiting");
                stop.Content = Pick($"停止等待 {row.Side}", $"Stop waiting for {row.Side}");
                stop.Visibility = Visibility.Visible;
                stop.IsEnabled = true;
                stop.Focus(FocusState.Programmatic);
                row.Show(Pick($"正在等待 {row.Side} 回复…", $"Waiting for {row.Side}…"));
                var dispatcher = DispatcherQueue;
                var stream = new StringBuilder();
                long updated = 0;
                void Delta(string delta)
                {
                    stream.Append(delta);
                    if (updated != 0 && Stopwatch.GetElapsedTime(updated) < TimeSpan.FromMilliseconds(120)) return;
                    updated = Stopwatch.GetTimestamp();
                    var body = stream.ToString();
                    dispatcher.TryEnqueue(() =>
                    {
                        if (open && !_disposed && _comparisonStop == stopSource && !stopSource.IsCancellationRequested)
                            row.Display(body);
                    });
                }

                try
                {
                    var reply = await target.SendAsync(stopSource.Token, Delta);
                    if (!open || _disposed) return;
                    row.Display(reply.Content);
                    Save(row, target);
                }
                catch (Exception error)
                {
                    if (!open || _disposed) return;
                    if (target.Reply != null)
                    {
                        row.Show(Pick("已收到，请核对保存结果。", "Received. Check whether the chat was saved."));
                        return;
                    }
                    row.Display("");
                    var detail = error is ChatApiRequestException api
                        ? Pick(api.Message, api.EnglishMessage) : "";
                    row.Show(target.State switch
                    {
                        ChatApiComparison.Status.NotSent => Pick("未发送。连接或目录已变，或无法记录用量。请检查设置和存储。",
                            "Not sent. Check connection changes, directory details and storage."),
                        ChatApiComparison.Status.Rejected => detail,
                        _ => Pick("已停止等待，结果未知，仍可能计费。请先核对服务记录。", "Stopped waiting. Outcome unknown. Charges may apply. Check provider records first.") +
                            (detail.Length == 0 ? "" : "\n" + detail)
                    });
                }
                finally
                {
                    _comparisonStop = null;
                    if (open && !_disposed)
                    {
                        dialog.CloseButtonText = back;
                        stop.Visibility = Visibility.Collapsed;
                        a.Use.IsEnabled = b.Use.IsEnabled = true;
                        b.Send.IsEnabled = pair.B.State == ChatApiComparison.Status.Pending && Current();
                        summary.Text = ComparisonDifferences(pair);
                        if (row == a && b.Send.IsEnabled)
                            summary.Text += "\n" + Pick("B 尚未发送。仍只发上方文字，不发送 A 的答复。", "B has not been sent. Only the reviewed text goes to B, without A’s answer.");
                        row.State.StartBringIntoView();
                    }
                }
            }

            void Stop()
            {
                if (_comparisonStop == null) return;
                stop.IsEnabled = false;
                summary.Text = Pick("正在停止等待，不会重发…", "Stopping without resending…");
                _comparisonStop.Cancel();
            }

            a.Picker.SelectionChanged += (_, _) => Review();
            b.Picker.SelectionChanged += (_, _) => Review();
            a.Send.Click += async (_, _) => { if (pair != null) await SendAsync(a, pair.A); };
            b.Send.Click += async (_, _) => { if (pair != null) await SendAsync(b, pair.B); };
            a.Save.Click += (_, _) => { if (pair != null) Save(a, pair.A); };
            b.Save.Click += (_, _) => { if (pair != null) Save(b, pair.B); };
            a.Use.Click += (_, _) => Choose(a);
            b.Use.Click += (_, _) => Choose(b);
            stop.Click += (_, _) => Stop();
            dialog.Closing += (_, args) =>
            {
                if (_comparisonStop != null && !_disposed)
                {
                    args.Cancel = true;
                    Stop();
                }
            };
            Review();
            try { await dialog.ShowAsync(); }
            finally { open = false; _comparisonStop?.Cancel(); }
            if (_disposed || MenuSessionId != owner) return;
            if (chosen != null && ReferenceEquals(_sessions.Find(chosen.Id), chosen)
                && _sessions.TryActivate(chosen.Id, CaptureIntoSession, out var session))
            {
                SetNotice("", MutedText);
                ApplySessionToUi(session, restoreDraft: true);
                PersistSessions();
                RefreshSessionPicker();
                RefreshComposerBusyState();
                InputBox.Focus(FocusState.Keyboard);
            }
            else ComposerModelButton.Focus(FocusState.Keyboard);
        }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException or IOException
            or UnauthorizedAccessException or System.Runtime.InteropServices.COMException)
        {
            if (!_disposed && MenuSessionId == owner)
                SetNotice(Pick("无法打开同题对比，请核对已保存的连接和当前稿件。", "Could not open comparison. Check saved connections and the draft."), WarningText);
        }
        finally { _comparingApi = false; }
    }

    private static Button ComparisonButton(string key, string label, bool primary = false) =>
        Identify(new Button { Content = label, Style = (Style)Application.Current.Resources[
            primary ? "CompactPrimaryButtonStyle" : "ToolbarButtonStyle"] }, "ApiCompare" + key);

    private static string ComparisonDifferences(ChatApiComparison pair)
    {
        var a = pair.A.Profile;
        var b = pair.B.Profile;
        var differences = new List<string>();
        if (a.ServiceId != b.ServiceId) differences.Add(Pick("服务", "service"));
        if (a.Model != b.Model) differences.Add(Pick("模型", "model"));
        if (a.Protocol != b.Protocol) differences.Add(Pick("格式", "format"));
        if (a.RequestedOutputLimit != b.RequestedOutputLimit) differences.Add(Pick("输出上限", "output limit"));
        if (a.ContextWindowTokens != b.ContextWindowTokens) differences.Add(Pick("上下文", "context"));
        if (a.Options.Temperature != b.Options.Temperature) differences.Add(Pick("温度", "temperature"));
        if (pair.A.Stream != pair.B.Stream) differences.Add(Pick("流式", "streaming"));
        if (a.Evidence.Declaration?.TextTariff != b.Evidence.Declaration?.TextTariff) differences.Add(Pick("目录定价", "listed rates"));
        return Pick("不同项　", "Differences  ") + string.Join(Pick("、", ", "), differences);
    }

    private static string ComparisonUsage(ChatApiComparison.Target target)
    {
        var result = target.Reply!;
        var input = result.PromptTokens?.ToString("N0") ?? "—";
        var output = result.CompletionTokens?.ToString("N0") ?? "—";
        var cost = result.ApiCost?.ToString("G29") ?? Pick("未返回", "not reported");
        if (result.Interim.OutputTokens) output += Pick("（中途）", " (interim)");
        if (result.Interim.Cost) cost += Pick("（中途）", " (interim)");
        var limited = result.FinishReason switch
        {
            ChatApiHistory.ContextLimitReason => Pick("上下文已满，回复未完成  ", "Context full, partial reply  "),
            "length" => Pick("达到上限  ", "Limit reached  "),
            _ => "",
        };
        return limited + Pick($"输入 {input}  输出 {output} 词元  服务回报费用 {cost}（服务计价单位）",
            $"In {input}  out {output} tokens  reported cost {cost} (provider units)");
    }

    private sealed class ComparisonRow
    {
        public readonly string Side;
        public readonly ComboBox Picker;
        public readonly Button Send, Use, Save;
        public readonly TextBlock State;
        public ConversationSession? Saved;
        private readonly TextBlock _details;
        private readonly TextBox _answer;
        private readonly StackPanel _result = new() { Spacing = 8, Visibility = Visibility.Collapsed };
        public bool Locked { get => !Picker.IsEnabled; set => Picker.IsEnabled = !value; }

        public ComparisonRow(string side, List<(string Key, string Label)> options, StackPanel panel)
        {
            Side = side;
            Picker = ChatChoice(Pick($"模型 {side}", $"Model {side}"), "ApiComparePick" + side, options, "");
            panel.Children.Add(Picker);
            _details = Identify(ChatNote(""), "ApiCompareDetails" + side);
            panel.Children.Add(_details);
            Send = ComparisonButton("Send" + side, Pick($"只发给 {side}", $"Send to {side} only"), true);
            State = Identify(ChatNote(""), "ApiCompareState" + side);
            AutomationProperties.SetLiveSetting(State, Microsoft.UI.Xaml.Automation.Peers.AutomationLiveSetting.Polite);
            _result.Children.Add(State);
            _answer = ChatField("ApiCompareAnswer" + side, Pick($"答复 {side}", $"Answer {side}"), "", multiline: true);
            _answer.IsReadOnly = true;
            _answer.Visibility = Visibility.Collapsed;
            _result.Children.Add(_answer);
            Use = ComparisonButton("Use" + side, Pick($"用 {side} 版接着聊", $"Continue with {side}"));
            Save = ComparisonButton("Save" + side, Pick($"只重试保存 {side}", $"Retry saving {side} only"));
            Use.Visibility = Save.Visibility = Visibility.Collapsed;
            _result.Children.Add(Use);
            _result.Children.Add(Save);
        }

        public void AddResult(StackPanel panel) => panel.Children.Add(_result);

        public ChatApiProfile? Resolve(IReadOnlyList<ChatApiProfile> profiles) =>
            profiles.FirstOrDefault(p => p.ScopeId == ChoiceKey(Picker));

        public void Describe(ChatApiProfile? profile, string text, bool defaultStream)
        {
            _details.Visibility = profile == null ? Visibility.Collapsed : Visibility.Visible;
            if (profile == null) return;
            var protocol = ChatApiPresets.All.First(p => p.Protocol == profile.Protocol).Name;
            var temperature = profile.Options.Temperature?.ToString() ?? Pick("服务默认", "service default");
            var streaming = (profile.Options.Stream ?? defaultStream) ? Pick("流式", "streaming") : Pick("整条", "non-streaming");
            var price = profile.Evidence.Declaration is { TextTariff: { } rate } declaration
                ? Pick($"目录 {declaration.ListedAt:yyyy-MM-dd}  每百万词元输入 {rate.Input * 1000000m:G29}、输出 {rate.Output * 1000000m:G29} 美元，另计 {rate.Request:G29} 美元/次。",
                    $"Listed {declaration.ListedAt:yyyy-MM-dd}  USD per million tokens {rate.Input * 1000000m:G29} in, {rate.Output * 1000000m:G29} out, plus USD {rate.Request:G29} per call.")
                : Pick("单价未知，可能计费。", "Rate unknown. Charges may apply.");
            _details.Text = $"{ApiLabel(profile)}\n{profile.Endpoint.AbsoluteUri}\n{protocol}  {streaming}  " +
                Pick($"温度 {temperature}", $"temperature {temperature}") + "\n" +
                DescribeApiLimits(ApiContextBudget.For(profile, [text])) + "\n" + price;
        }

        public void Show(string message)
        {
            _result.Visibility = Visibility.Visible;
            State.Text = Side + "  " + message;
        }

        public void Display(string answer)
        {
            _answer.Text = answer;
            _answer.Visibility = answer.Length == 0 ? Visibility.Collapsed : Visibility.Visible;
        }
    }
}
