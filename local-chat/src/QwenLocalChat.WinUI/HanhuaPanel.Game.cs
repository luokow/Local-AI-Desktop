using System.Diagnostics;
using System.Text.Json;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class HanhuaPanel
{
    private bool _managingGame;
    private bool _reviewRendering;
    private readonly HashSet<string> _openReviews = new(StringComparer.OrdinalIgnoreCase);
    private const string QualityReportName = "LocalAI-翻译结果.json";

    private bool MatchesGameSelection(HanhuaJob? job)
        => job is not { Kind: HanhuaKind.Game }
            || SelectedKind == HanhuaKind.Game && SourcePath.Length > 0
                && (HanhuaCatchUp.SameSource(SourcePath, job.SourcePath)
                    || HanhuaCommand.ResolveUnityRoot(SourcePath) is { } resolved
                    && HanhuaCatchUp.SameSource(resolved, job.SourcePath));

    private static bool HasReview(LocalChatSettings settings, string output)
        => !string.IsNullOrWhiteSpace(settings.HanhuaPackRoot)
            && File.Exists(Path.Combine(HanhuaCommand.ReviewWork(settings, output), "正文复核.json"));

    private string? ReviewAlbum(HanhuaJob? job)
    {
        if (SelectedKind != HanhuaKind.Image || !ImageResult(job)
            || _settings is null || !HanhuaCatchUp.SameSource(SourcePath, job.SourcePath)) return null;
        var settings = _settings();
        if (job.HistoryOnly && (!VerifiedComic(job) || !Path.IsPathFullyQualified(settings.HanhuaPackRoot)
            || !Path.IsPathFullyQualified(settings.HanhuaPythonExe) || !File.Exists(settings.HanhuaPythonExe))) return null;
        return File.Exists(Path.Combine(HanhuaReviewTools.Root(ComicToolSettings(settings, job)), "tools", "image_text_review.py"))
            ? HanhuaCommand.ImageReviewWork(job.OutputPath, job.WorkPath) : null;
    }

    private void UpdateGameActions(HanhuaJob? displayed, bool busy, bool play)
    {
        if (HanhuaReviewButton is null || HanhuaUnityInspectItem is null) return;
        // The worker can store the accounting record before it has time to
        // report an output path. Only the local API review can use that record.
        var reviewJob = displayed;
        if (!TranslationResults.Exists(displayed?.OutputPath))
        {
            displayed = null;
            if (reviewJob?.ApiScopeId is null || BatchReceipt(_sessions.Active) is not { } receipt
                || receipt.JobId != reviewJob.Id || receipt.ScopeId != reviewJob.ApiScopeId
                || !receipt.Unsettled && receipt.ConfirmedTranslations == 0)
                reviewJob = null;
        }
        if (_managingGame || _reviewRendering)
        {
            ComposerStartButton.IsEnabled = KindBox.IsEnabled = EngineBox.IsEnabled = false;
            HanhuaPickFolderSurface.IsEnabled = HanhuaAlternateImageSource.IsEnabled = false;
        }
        CatchUpHanhuaButton.IsEnabled = !_managingGame && !_reviewRendering;
        var root = !busy && SelectedKind == HanhuaKind.Game && SourcePath.Length > 0
            ? HanhuaCommand.ResolveUnityRoot(SourcePath) : null;
        var installed = root != null && File.Exists(Path.Combine(root, ".localai-unity-managed.json"));
        var playing = root != null && (_launchedUnityGames.Contains(root) || _openReviews.Contains(root));
        var hasOutput = !busy && displayed is { Kind: HanhuaKind.Game, OutputPath.Length: > 0 }
            && (displayed.Status == HanhuaJobStatus.Succeeded || displayed.GameReady == true);
        var output = displayed?.OutputPath ?? "";
        var review = hasOutput && root is null && _settings is not null && HasReview(_settings(), output);
        var report = hasOutput && File.Exists(Path.Combine(output, QualityReportName));
        var trace = root != null && (play || installed || File.Exists(Path.Combine(root, "hanhua_unity.txt")));
        var image = !busy && ReviewAlbum(displayed) is not null;
        HanhuaReviewButton.Visibility = trace || review || report || image ? Visibility.Visible : Visibility.Collapsed;
        HanhuaReviewButton.IsEnabled = !_managingGame && !_reviewRendering && !_openReviews.Contains(output)
            && !_playingCopies.ContainsKey(output);
        var title = image ? UiLanguage.Pick("复核图片", "Review images") : trace ? UiLanguage.Pick("查漏译", "Trace text")
            : review ? UiLanguage.Pick("复核正文", "Review text") : UiLanguage.Pick("查看清单", "View report");
        HanhuaReviewButton.Content = title;
        AutomationProperties.SetName(HanhuaReviewButton, title);
        // Comparing a pair of images and editing the review album are separate actions.
        HanhuaCompareButton.Visibility = image ? Visibility.Visible : Visibility.Collapsed;
        HanhuaCompareButton.IsEnabled = image && HanhuaReviewButton.IsEnabled;
        void SetItem(MenuFlyoutItem item, string label, bool visible, bool enabled = true)
        {
            item.Text = label;
            item.Visibility = visible ? Visibility.Visible : Visibility.Collapsed;
            item.IsEnabled = enabled && !_managingGame;
        }
        SetItem(HanhuaApiReconcileItem, UiLanguage.Pick("核对 API 内容", "Review API entries"),
            reviewJob is { HistoryOnly: false } && (reviewJob.ApiScopeId is not null
                || reviewJob.Kind == HanhuaKind.Game && SelectedApiScope is not null), !busy && !playing && !_reviewRendering);
        SetItem(HanhuaCoverageItem, UiLanguage.Pick("查看覆盖范围", "View translation coverage"),
            displayed is { Kind: HanhuaKind.Game }, !busy);
        if (HanhuaStoryItem is not null)
        {
            var story = !busy ? StoryForSelection(displayed) : null;
            SetItem(HanhuaStoryItem, UiLanguage.Pick("剧情审校", "Review dialogue"),
                story is not null, story is not null && CanReviewStory(story));
        }
        if (HanhuaScreenshotItem is not null)
            SetItem(HanhuaScreenshotItem, UiLanguage.Pick("截图查漏译", "Check screenshot"),
                SelectedKind == HanhuaKind.Game && _settings is not null
                    && File.Exists(Path.Combine(HanhuaReviewTools.Root(_settings()), "tools", "vision_window.py")),
                !busy && !_reviewRendering && !_openReviews.Contains(review ? output : ScreenshotReview)
                && !_playingCopies.ContainsKey(output));
        SetItem(HanhuaUnityInspectItem, UiLanguage.Pick("检查游戏与插件", "Check game and plug-ins"), root != null);
        SetItem(HanhuaUnityCatchUpItem, UiLanguage.Pick("补翻译", "Fill missing text"), play && CatchUpTarget() != null, !playing);
        SetItem(HanhuaUnityTermsItem, UiLanguage.Pick("查看术语影响", "Check glossary changes"), trace);
        SetItem(HanhuaUnityRestoreItem, UiLanguage.Pick("撤回本次汉化", "Undo translation"), installed, !playing && !IsBusy);
    }

    private async Task<ContentDialogResult> GameDialogAsync(string title, string message,
        string? primary = null, string? secondary = null, TextBox? input = null,
        [System.Runtime.CompilerServices.CallerMemberName] string owner = "")
    {
        var body = new StackPanel { Spacing = 12 };
        body.Children.Add(new TextBlock { Style = (Style)Application.Current.Resources["DialogBodyTextStyle"], Text = message, TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true });
        if (input != null) body.Children.Add(input);
        var dialog = new ContentDialog
        {
            XamlRoot = XamlRoot,
            RequestedTheme = ActualTheme,
            Title = title,
            Tag = new FloatingPanel.Purpose("game-" + owner),
            Content = new ScrollViewer
            {
                Style = (Style)Application.Current.Resources["FormScrollViewerStyle"],
                Content = body,
                MaxHeight = Math.Max(140, Math.Min(360, ActualHeight - 220))
            },
            PrimaryButtonText = primary ?? "",
            SecondaryButtonText = secondary ?? "",
            // Keep destructive confirmations secondary to the safe default.
            DefaultButton = ContentDialogButton.Close,
            CloseButtonText = primary is null ? UiLanguage.Pick("关闭", "Close") : UiLanguage.Pick("取消", "Cancel"),
        };
        AutomationProperties.SetAutomationId(dialog, "HanhuaGameDialog");
        if (primary is null && secondary is null && input is null) DialogAppearance.AllowPreviewDismiss(dialog);
        return await dialog.ShowAsync();
    }

    private sealed record GameCheck(string Message, bool Blocked, bool CanCopy, string? Root);
    private static async Task<GameCheck> CheckGameAsync(HanhuaLaunch launch)
    {
        if (!File.Exists(launch.Arguments[1]))
            throw new InvalidOperationException(UiLanguage.Pick("当前工具包缺少游戏检查工具，请更新汉化工具包。", "Update the translation pack to check this game."));
        using var process = Process.Start(HanhuaProcessHost.CreateStartInfo(launch, redirect: true))
            ?? throw new InvalidOperationException(UiLanguage.Pick("无法启动游戏检查工具。", "Cannot start game check."));
        var output = process.StandardOutput.ReadToEndAsync();
        var errors = process.StandardError.ReadToEndAsync();
        await process.WaitForExitAsync();
        var raw = (await output).Trim();
        var detail = (await errors).Trim();
        if (raw.Length == 0 || process.ExitCode is not (0 or 2))
            throw new InvalidOperationException(detail.Length > 0 ? detail : UiLanguage.Pick("游戏检查未返回结果。", "No result from game check."));
        using var doc = JsonDocument.Parse(raw);
        var data = doc.RootElement;
        var blocked = process.ExitCode != 0 || data.TryGetProperty("blocked", out var block) && block.GetBoolean();
        var message = data.GetProperty("message").GetString() ?? "";
        return new GameCheck(message, blocked, data.TryGetProperty("can_copy", out var copy) && copy.GetBoolean(),
            data.TryGetProperty("root", out var path) ? path.GetString() : null);
    }

    private async Task<string?> ChooseUnityTargetAsync(LocalChatSettings settings, string root)
    {
        var session = _sessions.Active.Id;
        _managingGame = true;
        try
        {
            SetIdleStatus(UiLanguage.Pick("正在检查游戏目录、插件和可用空间…", "Checking the game, plug-ins and disk space…"));
            var check = await CheckGameAsync(HanhuaCommand.UnityManagement(settings, "--inspect", root));
            if (session != _sessions.Active.Id) return null;
            var choice = await GameDialogAsync(UiLanguage.Pick("Unity 安装前检查", "Unity installation check"),
                root + "\n\n" + check.Message,
                check.Blocked ? null : UiLanguage.Pick("在原目录安装", "Install here"),
                !check.Blocked && check.CanCopy ? UiLanguage.Pick("在副本安装", "Install in copy") : null);
            if (check.Blocked || choice == ContentDialogResult.None)
            {
                SetIdleStatus(check.Blocked ? check.Message : UiLanguage.Pick("已取消安装，游戏未改动。", "Installation cancelled. Game unchanged."));
                return null;
            }
            if (choice == ContentDialogResult.Primary) return root;
            SetIdleStatus(UiLanguage.Pick("正在复制游戏，完成后会在副本中安装。", "Copying the game before installation…"));
            var copy = await CheckGameAsync(HanhuaCommand.UnityManagement(settings, "--copy", root));
            if (copy.Blocked || string.IsNullOrWhiteSpace(copy.Root) || !HanhuaCommand.LooksLikeUnity(copy.Root)
                || HanhuaCatchUp.SameSource(copy.Root, root)) throw new InvalidOperationException(copy.Message);
            if (session != _sessions.Active.Id) return null;
            SetSourcePath(copy.Root);
            return copy.Root;
        }
        catch (Exception error)
        {
            if (session == _sessions.Active.Id) SetIdleStatus(error.Message);
            return null;
        }
        finally { _managingGame = false; UpdateButtons(); }
    }

    private async void UnityAction_Click(object sender, RoutedEventArgs e)
        => await ManageUnityAsync(ReferenceEquals(sender, HanhuaUnityRestoreItem) ? "--restore"
            : ReferenceEquals(sender, HanhuaUnityTermsItem) ? "--terms-impact" : "--inspect");

    private async Task ManageUnityAsync(string action)
    {
        if (_managingGame || _settings is null || SelectedKind != HanhuaKind.Game
            || HanhuaCommand.ResolveUnityRoot(SourcePath) is not { } root
            || action == "--restore" && _openReviews.Contains(root)) return;
        var session = _sessions.Active.Id;
        var settings = _settings();
        var glossary = ActiveGlossary;
        var title = action switch
        {
            "--restore" => HanhuaUnityRestoreItem.Text,
            "--terms-impact" => HanhuaUnityTermsItem.Text,
            "--trace" => UiLanguage.Pick("查漏译", "Trace text"),
            _ => HanhuaUnityInspectItem.Text,
        };
        _managingGame = true;
        UpdateButtons();
        try
        {
            string? query = null;
            if (action == "--trace")
            {
                var input = new TextBox { PlaceholderText = UiLanguage.Pick("输入游戏里的原文", "Enter the original game text"), MaxLength = 4096 };
                AutomationProperties.SetAutomationId(input, "HanhuaTraceInput");
                if (await GameDialogAsync(title, UiLanguage.Pick("按原文检查词库和游玩记录。", "Check the dictionary and play log for this text."),
                    UiLanguage.Pick("查询", "Trace"), input: input) != ContentDialogResult.Primary) return;
                query = input.Text.Trim();
                if (query.Length == 0) return;
            }
            if (action == "--restore")
            {
                if (IsBusy || _launchedUnityGames.Contains(root)) return;
                if (await GameDialogAsync(title, root + "\n\n" + UiLanguage.Pick(
                    "请先关闭游戏。只恢复有记录且安装后未改动的文件。手动修改、存档和无法确认的文件会保留。",
                    "Close the game first. Only recorded, unchanged files will be restored. Edits, saves and unverified files will be kept."),
                    UiLanguage.Pick("确认撤回", "Undo translation")) != ContentDialogResult.Primary) return;
            }
            if (action == "--terms-impact")
            {
                ValidateGlossaryLength(glossary);
                if (glossary.Length == 0)
                {
                    await GameDialogAsync(title, UiLanguage.Pick("先在本任务术语表里填写译名。", "Add an entry to this task’s glossary first."));
                    return;
                }
            }
            SetIdleStatus(UiLanguage.Pick("正在处理…", "Working…"));
            var result = await CheckGameAsync(HanhuaCommand.UnityManagement(settings, action, root, query,
                action == "--terms-impact" ? glossary : null));
            if (session != _sessions.Active.Id) return;
            SetIdleStatus(result.Message);
            if (action == "--restore") _sessionStatus[session] = OneLine(result.Message);
            await GameDialogAsync(title, result.Message);
        }
        catch (Exception error) { if (session == _sessions.Active.Id) SetIdleStatus(error.Message); }
        finally { _managingGame = false; UpdateButtons(); }
    }

    private const string ScreenshotReview = "local-screenshot";

    private HanhuaCommand.StoryTarget? StoryForSelection(HanhuaJob? job)
    {
        if (SelectedKind != HanhuaKind.Game || _settings is null || SourcePath.Length == 0
            || !File.Exists(Path.Combine(HanhuaReviewTools.Root(_settings()), "tools", "story_external.py"))) return null;
        var output = job is { Kind: HanhuaKind.Game, OutputPath.Length: > 0 }
            && (job.Status == HanhuaJobStatus.Succeeded || job.GameReady == true) && MatchesGameSelection(job)
            ? job.OutputPath : null;
        return HanhuaCommand.ResolveStory(SourcePath, output);
    }

    private bool CanReviewStory(HanhuaCommand.StoryTarget target)
        => !_managingGame && !IsBusy && !_reviewRendering && !_launchedUnityGames.Contains(target.Source)
            && !_playingCopies.ContainsKey(target.Destination) && !_openReviews.Contains(target.Destination);

    private async void ReviewStory_Click(object sender, RoutedEventArgs e)
    {
        if (_settings is null || StoryForSelection(DisplayedJob()) is not { } target || !CanReviewStory(target)) return;
        if (!_openReviews.Add(target.Destination)) return;
        var session = _sessions.Active.Id;
        UpdateButtons();
        try
        {
            var glossary = ActiveGlossary;
            ValidateGlossaryLength(glossary);
            var launch = HanhuaCommand.ReviewStory(_settings(), target, glossary);
            var start = HanhuaProcessHost.CreateStartInfo(launch, redirect: true);
            start.RedirectStandardInput = true;
            start.Environment["HANHUA_REVIEW_PREPARE"] = "1";
            start.Environment.Remove("HANHUA_GAME_REQUEST");
            start.Environment.Remove(HanhuaCommand.CloudConfigEnv);
            await RunReviewAsync(start, session, null, SelectedEngine);
        }
        catch (Exception error) { if (session == _sessions.Active.Id) SetIdleStatus(error.Message); }
        finally { _openReviews.Remove(target.Destination); UpdateButtons(); }
    }

    private async void ReviewGame_Click(object sender, RoutedEventArgs e)
        => await ReviewGameAsync(sender, e);

    private async Task ReviewGameAsync(object sender, RoutedEventArgs e, string? focusImagePage = null, string? focusImageId = null)
    {
        if (_managingGame || IsBusy || _settings is null) return;
        var screenshot = ReferenceEquals(sender, HanhuaScreenshotItem);
        if (!screenshot && SelectedKind == HanhuaKind.Game && HanhuaCommand.LooksLikeUnity(SourcePath))
        {
            await ManageUnityAsync("--trace");
            return;
        }
        var job = DisplayedJob();
        if (!screenshot && job is { Kind: HanhuaKind.Image, HistoryOnly: true }
            && (!await CheckComicViewAsync(job) || !IsLoaded || IsBusy || _managingGame)) return;
        var album = ReviewAlbum(job);
        var settings = ComicToolSettings(_settings(), job);
        var hasResult = job is { OutputPath.Length: > 0 }
            && (job.Status == HanhuaJobStatus.Succeeded || job.GameReady == true || album != null)
            && job.Kind == SelectedKind && MatchesGameSelection(job);
        var resultPath = hasResult ? job!.OutputPath! : "";
        var standalone = screenshot && (!hasResult || !HasReview(settings, resultPath));
        if (!standalone && (!hasResult || SelectedKind == HanhuaKind.Image && album is null)) return;
        var output = standalone ? ScreenshotReview : resultPath;
        if (!standalone && ObserveCopy(PlayableCopy(job), refresh: true))
        {
            UpdateButtons();
            SetIdleStatus(UiLanguage.Pick("请先退出游戏，再复核此副本。", "Close the game before reviewing this copy."));
            return;
        }
        if (!_openReviews.Add(output)) return;
        var session = _sessions.Active.Id;
        UpdateButtons();
        try
        {
            if (!standalone && album is null && !HasReview(settings, output))
            {
                var report = Path.Combine(output, QualityReportName);
                if (File.Exists(report)) ExplorerFileReveal.Show(report);
                return;
            }
            var glossary = ActiveGlossary;
            ValidateGlossaryLength(glossary);
            var engine = SelectedEngine;
            var cloudReview = !standalone && album is null && engine == HanhuaEngine.Aliyun;
            if (cloudReview)
            {
                if (_sessions.Active.ApiScopeId is { } scope && await HasUnsettledApiBatchAsync(settings, scope, job, null))
                {
                    SetIdleStatus(UiLanguage.Pick("此稿有未确认的请求。请先核对 API 内容，或切回本机复核。",
                        "This draft has unresolved requests. Review the API entries first, or switch to local review."));
                    return;
                }
                var approved = await TranslationApiAsync(settings, _sessions.Active.ApiScopeId, output, glossary, review: true);
                if (approved == null) return;
                settings = approved;
            }
            var launch = standalone ? HanhuaCommand.ReviewScreenshot(settings, glossary)
                : album is not null ? HanhuaCommand.ReviewImage(settings, album, FillPort(), FillModel(settings), glossary, focusImagePage, focusImageId)
                : HanhuaCommand.ReviewGame(settings, engine, output, FillModel(settings), FillPort(), glossary);
            if (cloudReview)
                launch = AttachApiBatch(launch, Guid.NewGuid().ToString("N")[..12], session, settings.HanhuaApiScope, settings.HanhuaApiPolicy);
            var start = HanhuaProcessHost.CreateStartInfo(launch, redirect: true);
            start.RedirectStandardInput = true;
            start.Environment["HANHUA_REVIEW_PREPARE"] = "1";
            start.Environment["HANHUA_PICK_SCREENSHOT"] = screenshot ? "1" : "0";
            await RunReviewAsync(start, session, album is null ? null : job, engine);
        }
        catch (Exception error) { if (session == _sessions.Active.Id) SetIdleStatus(error.Message); }
        finally { _openReviews.Remove(output); UpdateButtons(); }
    }
}
