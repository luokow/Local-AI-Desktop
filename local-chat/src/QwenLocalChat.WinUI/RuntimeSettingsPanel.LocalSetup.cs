using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class RuntimeSettingsPanel
{
    internal AppPaths? SetupPaths { get; set; }
    private bool _checkingLocalSetup;

    // Read editor values directly: BuildDraft would also update unrelated per-profile cards.
    private SetupDraft ReadSetupDraft()
    {
        var selected = SelectedTextProfile ?? throw new InvalidOperationException();
        var text = selected.Service with
        {
            ModelPath = ModelPathBox.Text.Trim(), ModelAlias = ModelAliasBox.Text.Trim(),
            Port = Whole(PortBox), ContextSize = Whole(ContextSizeBox), ParallelSlots = Whole(ParallelSlotsBox),
            GpuLayers = Whole(GpuLayersBox)
        };
        var fill = BuildEditedHanhuaFillProfile() ?? _textProfiles?.FindHanhuaFillProfile();
        return new(SetupPaths ?? throw new InvalidOperationException(), text,
            fill == null || fill.Id == selected.Id ? text : fill.Service,
            SelectedVideoProfile ?? throw new InvalidOperationException(),
            LocalChatSettings.CoalesceHanhuaPath(HanhuaPackRootBox.Text),
            LocalChatSettings.CoalesceHanhuaPath(HanhuaPythonExeBox.Text),
            LocalChatSettings.CoalesceHanhuaPath(HanhuaMitRootBox.Text), UseMemosToggle.IsOn,
            ReadTaggedItem(HanhuaEditorSourceBox, "directory") == "bundled");
    }

    private async void LocalSetup_Click(object sender, RoutedEventArgs args)
    {
        if (sender is not Button origin || _checkingLocalSetup || XamlRoot == null) return;
        _checkingLocalSetup = true;
        try
        {
            var task = (origin.Tag as string) switch
            {
                "Video" => SetupTask.Video,
                "Image" => SetupTask.Image,
                "Hanhua" => ReadTaggedItem(HanhuaDefaultKindBox, "game") == "image" ? SetupTask.Page : SetupTask.Game,
                _ => SetupTask.Chat
            };
            await ShowSetupAsync(ReadSetupDraft(), task, origin.Tag as string == "Estimate");
        }
        catch (Exception ex) when (ex is InvalidOperationException or ArgumentException or FormatException
            or OverflowException or System.Runtime.InteropServices.COMException)
        {
            if (IsLoaded) ShowSaveFailure(Pick("无法打开检查，请核对当前档案后重试。", "Check the current profile and try again."));
        }
        finally
        {
            _checkingLocalSetup = false;
            if (origin.IsLoaded && origin.IsEnabled && IsHitTestVisible) origin.Focus(FocusState.Programmatic);
        }
    }

    private async Task ShowSetupAsync(SetupDraft draft, SetupTask first, bool estimateFirst)
    {
        var labels = new LocalSetupText(IsEnglish);
        var tasks = Enum.GetValues<SetupTask>();
        var choices = new ComboBox
        {
            ItemsSource = tasks.Select(labels.Label).ToArray(), SelectedIndex = Array.IndexOf(tasks, first),
            HorizontalAlignment = HorizontalAlignment.Stretch
        };
        ReadingTypography.SetInterfaceSize(choices, 14);
        AutomationProperties.SetName(choices, Pick("要做什么", "Choose a task"));
        AutomationProperties.SetAutomationId(choices, "LocalSetupTask");
        var body = new StackPanel { Spacing = 12 };
        var scroll = new ScrollViewer
        {
            Style = (Style)Application.Current.Resources["FormScrollViewerStyle"], Content = body,
            MaxHeight = Math.Clamp(ActualHeight - 220, 140, 420),
            HorizontalScrollMode = ScrollMode.Disabled, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled
        };
        AutomationProperties.SetAutomationId(scroll, "LocalSetupScroll");
        var dialog = new ContentDialog
        {
            XamlRoot = XamlRoot, RequestedTheme = ActualTheme, Tag = new FloatingPanel.Purpose("local-setup"),
            Title = Pick("检查模型环境", "Check model environment"), Content = scroll, CloseButtonText = Pick("关闭", "Close")
        };
        AutomationProperties.SetAutomationId(dialog, "LocalSetupDialog");
        using var lifetime = new CancellationTokenSource();
        CancellationTokenSource? active = null;
        var refresh = Command("LocalSetupRefresh", Pick("刷新", "Refresh"));
        var top = new Grid { ColumnSpacing = 8 };
        top.ColumnDefinitions.Add(new());
        top.ColumnDefinitions.Add(new() { Width = GridLength.Auto });
        Grid.SetColumn(refresh, 1);
        top.Children.Add(choices);
        top.Children.Add(refresh);
        body.Children.Add(top);
        var panel = new StackPanel { Spacing = 12 };
        body.Children.Add(panel);
        choices.SelectionChanged += async (_, _) => await RefreshAsync();
        refresh.Click += async (_, _) => await RefreshAsync();
        dialog.Opened += async (_, _) => await RefreshAsync();
        dialog.Closing += (_, _) => lifetime.Cancel();
        try { await DialogAppearance.AllowPreviewDismiss(dialog).ShowAsync(); }
        finally { lifetime.Cancel(); active?.Dispose(); }

        async Task RefreshAsync()
        {
            if (lifetime.IsCancellationRequested || choices.SelectedIndex < 0) return;
            active?.Cancel();
            active?.Dispose();
            active = CancellationTokenSource.CreateLinkedTokenSource(lifetime.Token);
            var token = active.Token;
            var task = tasks[choices.SelectedIndex];
            panel.Children.Clear();
            scroll.ChangeView(null, 0, null, true);
            var reading = Note("LocalSetupSummary", Pick("正在检查本机文件…", "Checking local files…"));
            panel.Children.Add(reading);
            try
            {
                var result = await Task.Run(() =>
                {
                    var report = LocalSetup.Inspect(draft, task,
                        () => ImageGenerationClient.SetupFiles(draft.Paths.LocalChatRoot), token);
                    token.ThrowIfCancellationRequested();
                    return (Report: report, Resources: LocalResources.Capture(draft.Paths.LocalChatRoot));
                }, token);
                if (token.IsCancellationRequested) return;
                var report = result.Report;
                var service = task is SetupTask.Game or SetupTask.Page ? draft.Fill : draft.Text;
                var hasText = task is SetupTask.Chat or SetupTask.Client or SetupTask.Game or SetupTask.Page;
                var video = task == SetupTask.Video ? draft.Video : null;
                reading.Text = labels.Summary(report) + "\n" + Pick(
                    "按设置草稿检查。文件在不代表可运行，未启动或关闭服务。",
                    "Based on your settings draft. Files alone do not prove readiness. No services started or stopped.");
                var resourcesFirst = estimateFirst && task == SetupTask.Chat;
                if (resourcesFirst) AddResources();
                if (hasText || video != null) AddService(service, video, token);
                panel.Children.Add(Note("LocalSetupFiles", labels.Files(report)));
                if (report.Items.Any(item => item.State == SetupState.Unknown))
                    panel.Children.Add(Note("LocalSetupUnknown", Pick(
                        "未核实的位置可能是网络盘、链接、无权读取或超出快速检查范围。请在本机核对。",
                        "Network drives, links, access restrictions and quick-check limits can leave items unknown. Verify locally.")));
                panel.Children.Add(Heading(Pick("获取与试用", "Get and verify")));
                panel.Children.Add(Note("LocalSetupGuide", labels.Guide(task, draft)));
                if (!resourcesFirst) AddResources();

                void AddResources()
                {
                    panel.Children.Add(Heading(Pick("当前占用", "Current usage")));
                    panel.Children.Add(Note("LocalSetupResources", labels.Resources(result.Resources)));
                    if (!hasText) return;
                    panel.Children.Add(Heading(Pick("文本模型估算", "Text model estimate")));
                    panel.Children.Add(Note("LocalSetupBudget", labels.Estimate(service, report)));
                }
            }
            catch (OperationCanceledException) when (token.IsCancellationRequested) { }
            catch (Exception ex) when (ex is IOException or ArgumentException or UnauthorizedAccessException
                or NotSupportedException or InvalidOperationException or System.Security.SecurityException)
            {
                if (!token.IsCancellationRequested)
                    reading.Text = Pick("检查未完成。请核对本机路径和访问状态后刷新。", "Check incomplete. Verify local paths and access, then refresh.");
            }
        }

        void AddService(ModelServiceConfig text, VideoModelProfile? video, CancellationToken token)
        {
            var address = video == null ? LocalSetupProbe.BaseAddress(text.BindHost, text.Port)
                : LocalSetupProbe.BaseAddress(video.Service.BindHost, video.Service.Port);
            if (address == null || video == null && (text.Port < 1024 || string.IsNullOrWhiteSpace(text.ModelAlias)))
            {
                panel.Children.Add(Note("LocalSetupEndpoint", labels.Probe(new(SetupResponse.Invalid))));
                return;
            }
            var target = video != null ? $"{video.DisplayName}   {address}" :
                $"{text.ModelAlias}   {new Uri(address, "v1")}";
            panel.Children.Add(Note("LocalSetupEndpoint", target));
            var status = Note("LocalSetupResponse", video == null
                ? Pick("服务未查。仅查询本机健康状态和模型列表。", "Service unchecked. Read local health and model list only.")
                : Pick("服务未查。仅查询本机状态与所需节点。", "Service unchecked. Read local status and required nodes only."));
            var check = Command("LocalSetupProbe", Pick("检查现有服务", "Check running service"));
            check.Click += async (_, _) =>
            {
                if (token.IsCancellationRequested || !check.IsEnabled) return;
                check.IsEnabled = false;
                status.Text = Pick("正在查询本机服务…", "Checking the local service…");
                try
                {
                    var result = await LocalSetupProbe.CheckAsync(text, video, token);
                    if (!token.IsCancellationRequested) status.Text = labels.Probe(result);
                }
                catch (OperationCanceledException) when (token.IsCancellationRequested) { }
                finally { if (!token.IsCancellationRequested) check.IsEnabled = true; }
            };
            panel.Children.Add(status);
            panel.Children.Add(check);
        }

        static TextBlock Note(string id, string text)
        {
            var block = new TextBlock { Text = text, TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true,
                Foreground = (Microsoft.UI.Xaml.Media.Brush)Application.Current.Resources["TextPrimaryBrush"] };
            AutomationProperties.SetAutomationId(block, id);
            ReadingTypography.SetInterfaceSize(block, 14);
            return block;
        }

        static TextBlock Heading(string text) => new()
        {
            Text = text, TextWrapping = TextWrapping.Wrap, Style = (Style)Application.Current.Resources["SettingsSectionTitleStyle"]
        };

        static Button Command(string id, string text)
        {
            var button = new Button { Content = text, Style = (Style)Application.Current.Resources["ToolbarButtonStyle"] };
            AutomationProperties.SetAutomationId(button, id);
            AutomationProperties.SetName(button, text);
            return button;
        }
    }
}
