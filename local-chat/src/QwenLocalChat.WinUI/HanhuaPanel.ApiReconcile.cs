using System.Diagnostics;
using System.Text;
using System.Text.Json;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class HanhuaPanel
{
    private sealed record ApiReviewRow(string Id, string Source, string Translation, string Status, string File,
        string Location, string LocationKey, bool CanRelease, bool CanKeep, bool CanManual, bool ReceivedUnsaved, bool ReviewedSave, bool Multiple, bool GroupCandidate, string Reason);

    private async Task<JsonDocument> RunApiReviewAsync(object request, LocalChatSettings settings)
    {
        var script = Path.Combine(HanhuaReviewTools.Root(settings), "tools", "api_reconcile.py");
        if (!File.Exists(script)) throw new InvalidOperationException(UiLanguage.Pick("汉化工具缺少核账模块。", "The translation pack lacks the reconciliation module."));
        var start = new ProcessStartInfo(settings.HanhuaPythonExe) { UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false), StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8 };
        start.ArgumentList.Add("-B"); start.ArgumentList.Add("-X"); start.ArgumentList.Add("utf8"); start.ArgumentList.Add(script);
        start.Environment["PYTHONUTF8"] = "1";
        using var process = Process.Start(start) ?? throw new InvalidOperationException("无法启动核账工具。");
        var output = process.StandardOutput.ReadToEndAsync();
        var errors = process.StandardError.ReadToEndAsync();
        await process.StandardInput.WriteAsync(JsonSerializer.Serialize(request));
        process.StandardInput.Close();
        await process.WaitForExitAsync();
        var raw = await output;
        _ = await errors;
        var json = JsonDocument.Parse(raw);
        if (process.ExitCode != 0 || json.RootElement.TryGetProperty("error", out _))
        {
            var message = json.RootElement.TryGetProperty("error_code", out var code) && code.GetString() == "review_io"
                ? UiLanguage.Pick("无法读写核对文件。检查文件占用和访问权限后重新打开。", "Cannot read or save the review. Check open files and permissions, then reopen it.")
                : json.RootElement.TryGetProperty("error", out var error) ? error.GetString() : null;
            json.Dispose();
            throw new InvalidOperationException(message ?? UiLanguage.Pick("未能核对，请保留原记录。", "Could not review the record."));
        }
        return json;
    }

    private static ApiReviewRow[] ReviewEntries(JsonElement reply)
        => reply.GetProperty("rows").EnumerateArray().Select(row => new ApiReviewRow(
            row.GetProperty("id").GetString() ?? "", row.GetProperty("source").GetString() ?? "",
            row.GetProperty("translation").GetString() ?? "", row.GetProperty("status").GetString() ?? "",
            row.GetProperty("file").GetString() ?? "", TranslationReviewLocation.ForEntry(row, UiLanguage.IsEnglish),
            row.GetProperty("location").GetRawText(),
            row.GetProperty("can_release").GetBoolean(), row.GetProperty("can_keep").GetBoolean(),
            row.TryGetProperty("can_manual", out var manual) && manual.GetBoolean(),
            row.TryGetProperty("received_unsaved", out var missed) && missed.GetBoolean(),
            row.TryGetProperty("manual_saved", out var confirmed) && confirmed.GetBoolean(),
            row.TryGetProperty("location_values", out _),
            row.TryGetProperty("manual_group_candidate", out var group) && group.ValueKind == JsonValueKind.True,
            row.GetProperty("reason").GetString() is { Length: >0 } reason
                ? UiLanguage.Pick(reason, "Cannot verify a single unchanged position. Check the source and the saved version.") : ""))
            .OrderByDescending(row => row.ReceivedUnsaved).ThenByDescending(row => row.Status == "unknown").ToArray();

    private sealed record ReplyOffer(string Revision, string Details, int Count);
    private static ReplyOffer? ReplyPreview(JsonElement data, IReadOnlyList<ApiReviewRow> rows)
    {
        if (!data.TryGetProperty("recovery", out var recovery)) return null;
        var revision = recovery.GetProperty("revision").GetString();
        if (string.IsNullOrEmpty(revision)) throw new JsonException();
        var eligible = rows.Where(row => row.CanManual && row.ReceivedUnsaved && !row.Multiple).ToDictionary(row => row.Id);
        var samples = new List<string>();
        foreach (var entry in recovery.GetProperty("entries").EnumerateArray())
        {
            if (!eligible.Remove(entry.GetProperty("id").GetString() ?? "", out var row)
                || string.IsNullOrWhiteSpace(entry.GetProperty("text").GetString())) throw new JsonException();
            samples.Add($"{row.File}\n{row.Source}\n{entry.GetProperty("text").GetString()}\n{row.Location}");
        }
        return new ReplyOffer(revision, string.Join("\n\n", samples), samples.Count);
    }

    private async Task<(ApiReviewRow? Row, string Action, string Text)?> ChooseReviewEntryAsync(
        IReadOnlyList<ApiReviewRow> rows, string serviceLabel, string note, ApiReviewRow? focus,
        Dictionary<ApiReviewRow, string> drafts, ReplyOffer? offer, int savedInReview)
    {
        var list = new ListBox { MaxHeight = 235 };
        AutomationProperties.SetAutomationId(list, "HanhuaApiReviewList");
        foreach (var row in rows)
        {
            var label = row is { ReceivedUnsaved: true, Status: "saved", CanKeep: true }
                ? UiLanguage.Pick("译文已更改，请重新核对", "Translation changed. Review again.") :
                row.ReceivedUnsaved ? UiLanguage.Pick("已收未存", "Received, not saved") :
                row.ReviewedSave ? UiLanguage.Pick("已核对保存", "Saved after review") : row.Status switch
            {
                "saved" => UiLanguage.Pick("已有", "Existing"),
                "retry" => UiLanguage.Pick("已核实未受理，曾尝试", "Confirmed not accepted; previously attempted"),
                "rejected" => UiLanguage.Pick("已拒绝", "Rejected"),
                "unsent" => UiLanguage.Pick("未发", "Not sent"),
                _ => UiLanguage.Pick("未知", "Unknown")
            };
            list.Items.Add(new ListBoxItem { Tag = row, HorizontalContentAlignment = HorizontalAlignment.Stretch,
                Content = new TextBlock { TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true,
                    Text = string.Join("\n", new[] { $"{label}  {row.File}", row.Source,
                        row.Multiple || string.IsNullOrWhiteSpace(row.Translation) ? "" : UiLanguage.Pick("译文　", "Translation  ") + row.Translation,
                        row.Location, row.Reason }.Where(line => !string.IsNullOrWhiteSpace(line))) } });
        }
        var panel = new StackPanel { Spacing = 8 };
        var unknown = rows.Count(row => row.Status == "unknown" && !row.ReceivedUnsaved);
        var changed = rows.Count(row => row.ReceivedUnsaved && row.Status == "saved");
        var pending = rows.Count(row => row.ReceivedUnsaved) - changed;
        var summary = pending == 0 ? "" : UiLanguage.Pick($"已收未存 {pending} 条。已有手改请另行核对。", $"Received but not saved: {pending}. Review your manual edits separately.");
        if (rows.Any(row => row.Multiple && row.CanManual))
            summary += UiLanguage.Pick("同一条原文有多个位置时，请逐处补译。", " Translate each missing occurrence separately.");
        if (changed > 0)
            summary += UiLanguage.Pick($"有 {changed} 条已保存的译文需要重新核对。", $" Saved entries to check again: {changed}.");
        if (unknown != 0 || pending + changed == 0)
            summary += UiLanguage.Pick($"待核 {unknown} 处。请先核对服务记录，重投仍可能重复计费。", $" {unknown} to review. Check the provider first. A retry may be billed twice.");
        panel.Children.Add(new TextBlock { Text = serviceLabel + "\n" + summary
            + (note.Length == 0 ? "" : "\n" + UiLanguage.Pick(note, "Unity may discover new text during play; the number not yet sent is unknown.")), TextWrapping = TextWrapping.Wrap });
        var offerActions = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 6 };
        if (offer != null) panel.Children.Add(offerActions);
        panel.Children.Add(list);
        var manualText = new TextBox { Header = UiLanguage.Pick("人工译文", "Manual translation"), MaxHeight = 135, AcceptsReturn = true, TextWrapping = TextWrapping.Wrap };
        AutomationProperties.SetAutomationId(manualText, "HanhuaApiManualTranslation");
        panel.Children.Add(manualText);
        var draftStatus = new TextBlock { TextWrapping = TextWrapping.Wrap };
        panel.Children.Add(draftStatus);
        var canGroup = rows.Count(row => row.GroupCandidate) > 1;
        var draftActions = new StackPanel { Spacing = 6, Visibility = canGroup ? Visibility.Visible : Visibility.Collapsed };
        var nextDraft = new Button { Content = UiLanguage.Pick("下一处", "Next entry"),
            Style = (Style)Application.Current.Resources["ToolbarButtonStyle"] };
        var saveDrafts = new Button { Style = (Style)Application.Current.Resources["ToolbarButtonStyle"] };
        AutomationProperties.SetAutomationId(nextDraft, "HanhuaApiNextDraft");
        AutomationProperties.SetAutomationId(saveDrafts, "HanhuaApiSaveDrafts");
        draftActions.Children.Add(nextDraft);
        draftActions.Children.Add(saveDrafts);
        panel.Children.Add(draftActions);
        var dialog = new ContentDialog { XamlRoot = XamlRoot, RequestedTheme = ActualTheme,
            Tag = new FloatingPanel.Purpose("HanhuaApiReconcile"), Title = UiLanguage.Pick("核对 API 内容", "Review API entries"),
            Content = new ScrollViewer { Style = (Style)Application.Current.Resources["FormScrollViewerStyle"],
                MaxHeight = Math.Clamp(XamlRoot.Size.Height - 230, 130, 490),
                HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled, Content = panel },
            PrimaryButtonText = UiLanguage.Pick("确认未受理", "Confirm not accepted"),
            SecondaryButtonText = UiLanguage.Pick("保留人工译文", "Keep manual edit"),
            CloseButtonText = UiLanguage.Pick("关闭核对", "Close review"), DefaultButton = ContentDialogButton.Close };
        AutomationProperties.SetAutomationId(dialog, "HanhuaApiReconcileDialog");
        string? batchAction = null;
        if (offer != null)
        {
            if (offer.Count > 0)
            {
                var restore = new Button { Content = UiLanguage.Pick($"核对暂存的 {offer.Count} 条译文…", $"Review {offer.Count} replies…"),
                    Style = (Style)Application.Current.Resources["ToolbarButtonStyle"] };
                AutomationProperties.SetAutomationId(restore, "HanhuaApiReplyPreview");
                restore.Click += (_, _) => { batchAction = "restore_reply"; dialog.Hide(); };
                offerActions.Children.Add(restore);
            }
            else
                panel.Children.Add(new TextBlock { TextWrapping = TextWrapping.Wrap, Text = UiLanguage.Pick(
                    "暂存中没有能直接填入的空位。可逐项核对或清除暂存。", "No eligible empty entries. Review individually or clear the local copy.") });
            var clear = new Button { Content = UiLanguage.Pick("清除暂存…", "Clear copy…"),
                Style = (Style)Application.Current.Resources["ToolbarButtonStyle"] };
            AutomationProperties.SetAutomationId(clear, "HanhuaApiReplyDiscard");
            clear.Click += (_, _) => { batchAction = "discard_reply"; dialog.Hide(); };
            offerActions.Children.Add(clear);
        }
        ApiReviewRow? selected = null;

        ListBoxItem? NextDraft()
        {
            var items = list.Items.OfType<ListBoxItem>().ToArray();
            var start = Array.FindIndex(items, item => ReferenceEquals(item, list.SelectedItem));
            return items.Skip(start + 1).Concat(items.Take(Math.Max(start, 0))).FirstOrDefault(item => item.Tag is ApiReviewRow row
                && row.GroupCandidate && !drafts.ContainsKey(row));
        }
        nextDraft.Click += (_, _) =>
        {
            var nextItem = NextDraft();
            if (nextItem != null) { list.SelectedItem = nextItem; list.ScrollIntoView(nextItem); }
        };
        saveDrafts.Click += (_, _) => { batchAction = "save_drafts"; dialog.Hide(); };

        void UpdateActions()
        {
            var typing = !string.IsNullOrWhiteSpace(manualText.Text);
            var batchEnabled = drafts.Count == 0;
            draftStatus.Text = UiLanguage.Pick($"已保存 {savedInReview} 条，待保存 {drafts.Count} 条。清空输入可移除这条草稿。",
                $"Saved {savedInReview}. Unsaved drafts {drafts.Count}. Clear the text to remove this draft.");
            draftStatus.Visibility = drafts.Count > 0 || savedInReview > 0 ? Visibility.Visible : Visibility.Collapsed;
            saveDrafts.IsEnabled = canGroup && drafts.Count > 1 && drafts.Keys.All(row => row.GroupCandidate);
            saveDrafts.Content = saveDrafts.IsEnabled
                ? UiLanguage.Pick($"合并核对 {drafts.Count} 条…", $"Review {drafts.Count} drafts…")
                : UiLanguage.Pick("合并核对…", "Review drafts…");
            nextDraft.IsEnabled = canGroup && selected?.GroupCandidate == true && typing && NextDraft() != null;
            foreach (var button in offerActions.Children.OfType<Button>()) button.IsEnabled = batchEnabled;
            dialog.IsPrimaryButtonEnabled = selected?.CanRelease == true && !typing;
            dialog.IsSecondaryButtonEnabled = typing ? selected?.CanManual == true : selected?.CanKeep == true;
            dialog.SecondaryButtonText = typing
                ? drafts.Count > 1 ? UiLanguage.Pick("只保存此条", "Save this entry") : UiLanguage.Pick("核对并保存", "Review and save")
                : selected is { ReceivedUnsaved: true, Status: "saved", CanKeep: true }
                    ? UiLanguage.Pick("确认现有译文", "Confirm current translation")
                    : UiLanguage.Pick("保留人工译文", "Keep manual edit");
        }

        list.SelectionChanged += (_, _) =>
        {
            selected = (list.SelectedItem as ListBoxItem)?.Tag as ApiReviewRow;
            manualText.IsReadOnly = selected?.CanManual != true;
            manualText.Text = selected is not null ? drafts.GetValueOrDefault(selected, "") : "";
            manualText.PlaceholderText = manualText.IsReadOnly
                ? UiLanguage.Pick("请选择可补译的未决位置", "Choose a missing translation you can edit")
                : canGroup && selected?.GroupCandidate == true
                    ? UiLanguage.Pick("可以先填多处，切换不会保存", "Draft several entries without saving as you switch")
                    : UiLanguage.Pick("只存到本机，保存后转到下一处", "Save locally, then review the next entry");
            UpdateActions();
        };
        manualText.TextChanged += (_, _) =>
        {
            if (selected?.CanManual == true)
            {
                if (string.IsNullOrWhiteSpace(manualText.Text)) drafts.Remove(selected);
                else drafts[selected] = manualText.Text;
            }
            UpdateActions();
        };
        UpdateActions();
        if (focus != null)
        {
            var active = list.Items.OfType<ListBoxItem>().FirstOrDefault(item => focus.Equals(item.Tag));
            if (active != null)
            {
                list.SelectedItem = active;
                dialog.Opened += (_, _) => list.ScrollIntoView(active);
            }
        }
        var choice = await dialog.ShowAsync();
        if (batchAction != null) return (selected, batchAction, "");
        if (choice == ContentDialogResult.None || selected == null) return null;
        var typed = !string.IsNullOrWhiteSpace(manualText.Text);
        if (choice == ContentDialogResult.Primary)
            return selected.CanRelease && !typed ? (selected, "not_accepted", "") : null;
        if (typed) return selected.CanManual ? (selected, "manual", manualText.Text) : null;
        return selected.CanKeep ? (selected, "keep_manual", "") : null;
    }

    private async void HanhuaApiReconcile_Click(object sender, RoutedEventArgs e)
    {
        if (_managingGame || IsBusy || _settings is null || _store is null || _apiCatalog is null) return;
        var job = DisplayedJob();
        if (job is null) return;
        var selectedAtOpen = SelectedApiScope;
        var session = _sessions.Active.Id;
        try
        {
            // A group saves several entries after the dialog has closed. Keep a second
            // review or a new translation from starting between these writes.
            _managingGame = true;
            UpdateButtons();
            var settings = _apiCatalog.TranslationReviewSettings(_settings());
            var ledger = Path.Combine(Path.GetDirectoryName(_store.FilePath)!, "hanhua-api-batches");
            var work = job.Kind == HanhuaKind.Game && !string.IsNullOrEmpty(job.OutputPath)
                ? HanhuaCommand.ReviewWork(settings, job.OutputPath) : null;
            var target = HanhuaApiBatch.ReviewTarget(ledger, session, job, selectedAtOpen, work)
                ?? throw new InvalidOperationException(UiLanguage.Pick("此任务没有可核对的 API 记录。", "This task has no API record to review."));
            var (reviewJobId, scope) = target;
            string provider;
            try
            {
                var profile = _apiCatalog.Require(scope);
                provider = $"{profile.ServiceName}  {profile.Model}  {profile.Endpoint.Authority}";
            }
            catch (Exception error) when (error is InvalidOperationException or IOException)
            {
                provider = UiLanguage.Pick($"原连接不可用，编号尾号 {scope[^6..]}。仅核对本机记录。",
                    $"Original connection unavailable (ending {scope[^6..]}). Local review only.");
            }
            var serviceLabel = UiLanguage.Pick("本批原连接  ", "Original connection  ") + provider;
            object Request(string action, string? token = null, string? item = null, string? translation = null) => new
            {
                action, token, item, translation, pack = settings.HanhuaPackRoot, source = job.SourcePath,
                kind = job.Kind == HanhuaKind.Image ? "image" : "game", work = job.WorkPath,
                ledger_dir = ledger, job = reviewJobId, session, scope
            };
            bool StillCurrent() => _sessions.Active.Id == session && DisplayedJob() is { } current
                && current.Id == job.Id && current.ApiScopeId == job.ApiScopeId && SelectedApiScope == selectedAtOpen && !IsBusy;

            void EnsureOwner()
            {
                if (!StillCurrent())
                    throw new InvalidOperationException(UiLanguage.Pick("任务或服务已改变，请重新核对。", "The task or service changed. Review again."));
            }
            var drafts = new Dictionary<ApiReviewRow, string>();
            ApiReviewRow? focus = null;
            string? draftRevision = null;
            var next = false;
            var savedInReview = 0;
            while (true)
            {
                try
                {
                    EnsureOwner();
                    using var response = await RunApiReviewAsync(Request("inspect"), settings);
                    EnsureOwner();
                    if (response.RootElement.TryGetProperty("job", out var selectedJob))
                    {
                        var resolved = selectedJob.GetString() ?? job.Id;
                        if (resolved != reviewJobId && drafts.Count != 0)
                        {
                            await RecoverReviewDraftsAsync(drafts, serviceLabel, null);
                            return;
                        }
                        if (next && resolved != reviewJobId) return;
                        reviewJobId = resolved;
                    }
                    var token = response.RootElement.GetProperty("token").GetString() ?? "";
                    var note = response.RootElement.TryGetProperty("note", out var noteValue) ? noteValue.GetString() ?? "" : "";
                    var rows = ReviewEntries(response.RootElement);
                    // After an uncertain save, only the exact original revision can
                    // receive the drafts again. A successful save legitimately advances
                    // that revision, but the unsaved rows and their raw locations must still match.
                    if (drafts.Count != 0 && ((draftRevision != null && (token.Length == 0 || token != draftRevision))
                        || drafts.Keys.Any(row => !row.CanManual || !rows.Contains(row))))
                    {
                        await RecoverReviewDraftsAsync(drafts, serviceLabel, null);
                        return;
                    }
                    if (next && !rows.Any(row => row.CanManual)) return;
                    focus ??= next ? rows.First(row => row.CanManual) : null;
                    var offer = ReplyPreview(response.RootElement, rows);
                    var decision = await ChooseReviewEntryAsync(rows, serviceLabel, note, focus, drafts, offer, savedInReview);
                    draftRevision = drafts.Count == 0 ? null : token;
                    if (decision == null)
                    {
                        if (drafts.Count == 0 || await DiscardReviewDraftsAsync(drafts)) return;
                        focus = drafts.Keys.First();
                        continue;
                    }
                    var (selected, action, text) = decision.Value;
                    if (action == "save_drafts")
                    {
                        var pending = drafts.ToArray();
                        if (pending.Length < 2 || pending.Any(pair => !pair.Key.GroupCandidate)) continue;
                        var details = string.Join("\n\n", pending.Select(pair => string.Join("\n",
                            pair.Key.File, pair.Key.Source, pair.Key.Location, pair.Value)));
                        if (!await WorkspaceConfirmation.AskAsync(this, "HanhuaApiDraftBatchConfirm",
                            UiLanguage.Pick($"保存这 {pending.Length} 条译文？", $"Save {pending.Length} drafts?"),
                            UiLanguage.Pick("只填本机空位，不会重发。确认后逐条保存。若中断，请核对已保存内容和剩余草稿。",
                                "Fill only these local empty entries without sending. Each entry saves separately. If interrupted, check saved entries and remaining drafts.")
                            + "\n\n" + serviceLabel + "\n\n" + details, UiLanguage.Pick("保存译文", "Save translations")))
                        {
                            focus = selected;
                            continue;
                        }
                        var expectedToken = token;
                        if (string.IsNullOrEmpty(expectedToken)) throw new JsonException();
                        EnsureOwner();
                        SetIdleStatus(UiLanguage.Pick($"正在保存 {pending.Length} 条译文…", $"Saving {pending.Length} translations…"));
                        foreach (var pair in pending)
                        {
                            EnsureOwner();
                            using var savedDraft = await RunApiReviewAsync(Request("manual", expectedToken, pair.Key.Id, pair.Value), settings);
                            EnsureOwner();
                            if (!savedDraft.RootElement.GetProperty("done").GetBoolean()) throw new JsonException();
                            drafts.Remove(pair.Key);
                            savedInReview++;
                            if (drafts.Count == 0) break;
                            SetIdleStatus(UiLanguage.Pick($"正在保存译文，已存 {pending.Length - drafts.Count}/{pending.Length} 条。",
                                $"Saving translations. Saved {pending.Length - drafts.Count} of {pending.Length}."));
                            // The next inspect must establish the new token, while matching
                            // all remaining original rows before any further write.
                            using var after = await RunApiReviewAsync(Request("inspect"), settings);
                            EnsureOwner();
                            var remaining = ReviewEntries(after.RootElement);
                            if (!after.RootElement.TryGetProperty("job", out var afterJob) || afterJob.GetString() != reviewJobId
                                || drafts.Keys.Any(row => !row.GroupCandidate || !remaining.Contains(row)))
                                throw new InvalidOperationException(UiLanguage.Pick("剩余位置已变化，请重新核对。", "Remaining entries changed. Review again."));
                            expectedToken = after.RootElement.GetProperty("token").GetString() ?? "";
                            if (string.IsNullOrEmpty(expectedToken)) throw new JsonException();
                            draftRevision = expectedToken;
                        }
                        SetIdleStatus(UiLanguage.Pick($"已保存 {pending.Length} 条译文。未重发。", $"Saved {pending.Length} translations without sending."));
                        draftRevision = null;
                        focus = null;
                        next = true;
                        continue;
                    }
                    if (action is "restore_reply" or "discard_reply")
                    {
                        if (offer == null) return;
                        var restoring = action == "restore_reply";
                        var title = restoring ? UiLanguage.Pick($"核对 {offer.Count} 条译文", $"Review {offer.Count} replies")
                            : UiLanguage.Pick("清除本批暂存译文？", "Clear this local copy?");
                        var detail = serviceLabel + "\n\n" + (restoring
                            ? UiLanguage.Pick("只填下列空位，不覆盖手改，不会重新发送。保存后清除本批暂存，不锁定译文。",
                                "Fill only the empty entries below, without overwriting edits or sending anything. Clear the local copy after saving. Translations stay editable.") + "\n\n" + offer.Details
                            : UiLanguage.Pick("清除后无法再取回这份本机暂存。保留已保存的译文和请求记录，不会重发。",
                                "You will lose the temporary replies. Saved translations and request counts stay intact. Nothing is sent."));
                        if (!await WorkspaceConfirmation.AskAsync(this, "HanhuaApiReplyConfirm", title, detail,
                            restoring ? UiLanguage.Pick("保存译文", "Save translations") : UiLanguage.Pick("清除暂存", "Clear copy")))
                        {
                            focus = selected;
                            continue;
                        }
                        EnsureOwner();
                        using var completed = await RunApiReviewAsync(Request(action, token, offer.Revision), settings);
                        EnsureOwner();
                        if (!completed.RootElement.GetProperty("done").GetBoolean()) throw new JsonException();
                        SetIdleStatus(restoring
                            ? UiLanguage.Pick($"已保存 {offer.Count} 条译文。未重发。", $"Saved {offer.Count} replies without sending anything.")
                            : UiLanguage.Pick("本批暂存已清除，请继续核对未决位置。", "Local copy cleared. Review outstanding entries."));
                        return;
                    }
                    if (selected == null) return;
                    if (action == "manual")
                    {
                        drafts[selected] = text;
                        draftRevision = token;
                    }
                    var warning = action == "not_accepted"
                        ? UiLanguage.Pick("请确认已在所选服务核实这句未受理。下次重投仍可能重复计费；原尝试次数不会清零。\n\n", "Confirm the provider did not accept this entry. A retry may still be billed twice; the old attempt remains counted.\n\n")
                        : action == "manual" && selected.Multiple
                            ? UiLanguage.Pick("只修改下方标明的一处，不会套用到其他说话人。\n\n", "Only the indicated location will change. Other speakers are unaffected.\n\n")
                        : action == "manual"
                            ? UiLanguage.Pick("确认将输入的译文保存到本任务；原件和已有手改不会被覆盖。\n\n", "Save the entered translation to this task; existing edits and the source are preserved.\n\n")
                            : UiLanguage.Pick("确认此处的人工译文或保留决定已保存；不会覆盖原件或锁定。\n\n", "Confirm the manual edit or keep decision is saved. Existing locks and source are preserved.\n\n");
                    if (!await WorkspaceConfirmation.AskAsync(this, "HanhuaApiReconcileConfirm", UiLanguage.Pick("确认所选内容？", "Confirm selected entry?"),
                            warning + serviceLabel + "\n" + selected.File + "\n" + selected.Source + "\n" + selected.Location +
                            (action == "manual" || action == "keep_manual" && !selected.Multiple && !string.IsNullOrWhiteSpace(selected.Translation)
                                ? "\n\n" + UiLanguage.Pick("人工译文", "Manual translation") + "\n" +
                                    (action == "manual" ? text : selected.Translation) : ""),
                            UiLanguage.Pick("确认", "Confirm")))
                    {
                        if (action != "manual" && drafts.Count == 0) return;
                        focus = selected;
                        continue;
                    }
                    focus = selected;
                    EnsureOwner();
                    SetIdleStatus(UiLanguage.Pick("正在保存核对结果…", "Saving review…"));
                    using var saved = await RunApiReviewAsync(Request(action, token, selected.Id, text), settings);
                    EnsureOwner();
                    SetIdleStatus(UiLanguage.Pick("已记录本次核对。不会自动发送。", "Review recorded. Nothing was sent."));
                    drafts.Remove(selected);
                    if (action == "manual") savedInReview++;
                    if (action != "manual" && drafts.Count == 0) return;
                    draftRevision = null;
                    focus = drafts.Keys.FirstOrDefault();
                    next = true;
                }
                catch (Exception error) when (drafts.Count != 0)
                {
                    // Reopening the review is an explicit read, never a replay of the save.
                    var current = StillCurrent();
                    if (current) SetIdleStatus(UiLanguage.Pick("保存结果待核对。", "Check whether your changes were saved."));
                    if (!await RecoverReviewDraftsAsync(drafts, serviceLabel, current ? error.Message : null, savedInReview)) return;
                }
            }
        }
        catch (Exception error) { if (_sessions.Active.Id == session) SetIdleStatus(error.Message); }
        finally { _managingGame = false; UpdateButtons(); }
    }
}
