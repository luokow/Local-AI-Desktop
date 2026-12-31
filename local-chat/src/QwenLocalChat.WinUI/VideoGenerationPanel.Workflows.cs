using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using QwenLocalChat.Core;
using System.Text.Json;
using System.Text.Json.Nodes;
using Windows.ApplicationModel.DataTransfer;
using Windows.Graphics.Imaging;
using Windows.Storage;
using Windows.System;
using PickerLocation = Microsoft.Windows.Storage.Pickers.PickerLocationId;
using PickerView = Microsoft.Windows.Storage.Pickers.PickerViewMode;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private string _workflowData = "";
    private VideoWorkflowLibrary? _workflows;
    private VideoWorkflowTuning? _activeWorkflow;
    private VideoWorkflowTemplate? _importCandidate, _deletedWorkflow;
    private string _qualityMode = VideoQuality.Manual;
    private bool _automaticMedia, _refreshingWorkflows;
    private bool _automaticDuration;
    private CancellationTokenSource? _workflowOperation;
    private IReadOnlyList<VideoWorkflowTemplate> _savedWorkflows = [];

    private static string L(string zh, string en) => UiLanguage.Pick(zh, en);
    private static readonly string[] WorkflowMediaTypes =
        [".png", ".jpg", ".jpeg", ".webp", ".bmp", ".mp4", ".webm", ".mov", ".mkv", ".avi", ".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac"];

    private void InitializeWorkflows(string data)
    {
        _workflowData = data;
        _workflows = new VideoWorkflowLibrary(data);
    }

    private void ConfigureWorkflowLabels()
    {
        VideoWorkflowsButton.Content = L("工作流", "Workflow");
        ToolTipService.SetToolTip(VideoWorkflowsButton, L("拖入素材自动选拍法，也可导入工作流或编辑连线", "Drop media for automatic routing, import a workflow or edit nodes"));
        WorkflowLibraryTitle.Text = L("工作流模板", "Workflow templates");
        WorkflowImport.Content = L("导入 JSON", "Import JSON");
        WorkflowAddMedia.Content = L("选择素材", "Choose media");
        WorkflowEdit.Content = L("编辑草稿连线", "Edit draft graph");
        WorkflowViewVersion.Content = L("查看成片连线", "View clip graph");
        WorkflowReadGraph.Content = L("读取连线", "Read graph");
        WorkflowEditorHint.Text = L("在本机 ComfyUI 里调整连线。读取后先检查，回到视频页点生成才开始拍摄。",
            "Edit in local ComfyUI. Read the graph for validation, then generate from the video page.");
        WorkflowScope.Text = L("模板保存画幅、步数、采样和风格设置。素材、正向提示词、时长和种子沿用当前草稿。",
            "Templates store dimensions, steps, sampling and style. Media, positive prompt, duration and seed stay in this draft.");
        WorkflowName.PlaceholderText = L("输入模板名，同名时自动加序号", "Template name · duplicates are numbered");
        AutomationProperties.SetName(WorkflowTemplatePicker, WorkflowLibraryTitle.Text);
        AutomationProperties.SetName(WorkflowQualityPicker, L("视频画质", "Video quality"));
        AutomationProperties.SetName(WorkflowName, WorkflowName.PlaceholderText);
        foreach (string mode in new[] { VideoQuality.Auto, VideoQuality.Draft, VideoQuality.Detail, VideoQuality.Manual })
            WorkflowQualityPicker.Items.Add(new ComboBoxItem { Tag = mode, Content = QualityLabel(mode) });
    }

    private static string QualityLabel(string mode) => mode switch
    {
        VideoQuality.Auto => L("自动 · 按拍摄要求", "Auto · Match the shot"),
        VideoQuality.Draft => L("快速试拍", "Fast draft"),
        VideoQuality.Detail => L("画质优先", "Higher quality"),
        _ => L("手动参数", "Manual settings")
    };

    private void ResetWorkflowSelection(VideoGenerationSettings value)
    {
        _activeWorkflow = null;
        _automaticMedia = false;
        var standard = VideoGenerationSettings.SafeDefaults;
        var enabled = SupportsH3Lora;
        _automaticDuration = enabled && value.DurationSeconds == standard.DurationSeconds;
        VideoWorkflowsButton.Visibility = enabled ? Visibility.Visible : Visibility.Collapsed;
        _qualityMode = enabled && value.Width == standard.Width && value.Height == standard.Height && value.Steps == standard.Steps
            ? VideoQuality.Auto : VideoQuality.Manual;
    }

    private void RestoreWorkflowDraft(VideoGenerationOverrides value)
    {
        _qualityMode = value.QualityMode ?? VideoQuality.Manual; // Pre-template sessions already have concrete user choices.
        _activeWorkflow = value.Workflow;
        _automaticMedia = value.AutomaticMedia == true;
        _automaticDuration = value.UsesAutomaticDuration();
    }

    private static string WorkflowCaption(VideoGenerationSettings settings)
    {
        var extra = settings.Workflow is { } flow ? flow.Name + " · " : "";
        return extra + $"{settings.Width}×{settings.Height} · {settings.Steps}" + L(" 步", " steps");
    }

    private async Task UpdateAutomaticParametersAsync(bool forSubmission = false)
    {
        string Input() => forSubmission ? ComposerText : DraftComposerText;
        if (_applyingSession || _detaching || _profileProvider == null || !SupportsH3Lora || _sessions.Sessions.Count == 0 || IsApiVideoDraft) return;
        var session = ActiveSession;
        if (_automaticMedia)
        {
            var active = ReadMediaInputs();
            var files = new[] { active.FirstFramePath, active.LastFramePath }.OfType<string>()
                .Concat(active.ResolvedReferenceImages()).Concat(active.ResolvedReferenceVideos()).Concat(active.ResolvedReferenceAudios()).ToArray();
            if (files.Length > 0 && SuggestedMode(files, forSubmission) != _conditioningMode)
                AssignWorkflowMedia(files, rerouting: true, forSubmission: forSubmission);
        }
        if (DescribeEdit(Input()) is not null) return;
        var signature = await InspectCreationMediaAsync();
        if (_detaching || _applyingSession || !IsViewingSession(session.Id) || IsApiVideoDraft || signature != _creationSignature
            || DescribeEdit(Input()) is not null) return;
        var current = ReadJobOverrides().ApplyTo(CurrentSettings);
        var proposed = CreationFor(Input())?.SuggestedSettings ?? current;
        if (current.Width == proposed.Width && current.Height == proposed.Height && current.Steps == proposed.Steps
            && current.DurationSeconds == proposed.DurationSeconds)
        {
            ShowShotPreview();
            return;
        }
        _populatingJobParameters = true;
        try
        {
            VideoJobWidthBox.Value = proposed.Width;
            VideoJobHeightBox.Value = proposed.Height;
            VideoJobStepsBox.Value = proposed.Steps;
            VideoJobDurationBox.Value = proposed.DurationSeconds;
        }
        finally { _populatingJobParameters = false; }
        UpdateJobParameterSummary();
        ShowShotPreview();
        // Media selection saves before the asynchronous image read. Persist the final framing
        // too, even if the user never touches the preset menu or editor again.
        FlushActiveDraft();
        if (WorkflowOverview.Visibility == Visibility.Visible && VideoWorkflowOverlay.Visibility == Visibility.Visible)
            SetWorkflowSummary();
    }

    private VideoConditioningMode SuggestedMode(IReadOnlyList<string> files, bool forSubmission)
    {
        var mode = VideoWorkflowRoute.Select(files, forSubmission ? AuthoredTags : PromptTags(DraftComposerText));
        return VideoMediaCapabilities.IsReferenceFamily(mode) ? VideoConditioningMode.SingleReferenceImage : mode;
    }

    private bool AssignWorkflowMedia(IReadOnlyList<string> files, bool rerouting = false, bool forSubmission = false)
    {
        if (files.Count == 0 || !SupportsH3Lora || _detaching) return false;
        var mode = SuggestedMode(files, forSubmission);
        var images = files.Where(f => Array.IndexOf(WorkflowMediaTypes, Path.GetExtension(f).ToLowerInvariant()) is >= 0 and < 5).ToArray();
        var videos = files.Where(f => Array.IndexOf(WorkflowMediaTypes, Path.GetExtension(f).ToLowerInvariant()) is >= 5 and < 10).ToArray();
        var audio = files.Where(f => Array.IndexOf(WorkflowMediaTypes, Path.GetExtension(f).ToLowerInvariant()) >= 10).ToArray();
        var inputs = new VideoMediaInputs(mode, images.FirstOrDefault(), images.LastOrDefault(),
            ReferenceImagePaths: images, ReferenceVideoPaths: videos, ReferenceAudioPaths: audio).ActiveInputs();
        var errors = inputs.Validate(CurrentProfile.EffectiveMedia);
        if (images.Length + videos.Length + audio.Length != files.Count || errors.Count > 0)
        {
            if (!rerouting) ShowWorkflowMessage(errors.FirstOrDefault() ?? L("请使用支持的图片、音频或视频。", "Choose supported images, audio or video."));
            return false;
        }
        if (!rerouting) RememberPendingReferences();
        _automaticMedia = true;
        _conditioningMode = mode;
        _firstFramePath = inputs.FirstFramePath;
        _lastFramePath = inputs.LastFramePath;
        _referenceImagePaths.Clear();
        _referenceImagePaths.AddRange(inputs.ResolvedReferenceImages());
        _referenceVideoPaths.Clear();
        _referenceVideoPaths.AddRange(inputs.ResolvedReferenceVideos());
        _referenceAudioPaths.Clear();
        _referenceAudioPaths.AddRange(inputs.ResolvedReferenceAudios());
        // A user pick/drop replaces the whole media set. Re-evaluating the current
        // set, or supplying just the soundtrack requested by a clip edit, does not.
        if (!rerouting)
            _clipAudioSession = files.Count == 1 && audio.Length == 1 && IsClipAudioChoice(DescribeEdit(DraftComposerText))
                ? ActiveSession.Id : null;
        if (!rerouting && _clipAudioSession == null) ActiveSession.ReleaseTransferredImages();
        RefreshMediaModeUi(rerouting || _clipAudioSession != null ? null : SaveWorkflowMedia);
        if (!rerouting) ShowWorkflowMessage(L("已根据素材选择拍法，可以在视频页手动切换。", "Media matched. Switch the mode on the video page if needed."));
        return true;
    }

    private static bool IsClipAudioChoice(VideoEditPlan? edit) => edit is
        { Changes.ReplacesAudio: true } or { VoiceOnly: false, Finish.MusicPath: not null } or
        { Reason: VideoEditReason.MusicRequired or VideoEditReason.ReplacementAudioRequired };

    private void SaveWorkflowMedia(VideoSession session)
    {
        SaveSelectedFrames(session);
        session.ConditioningMode = VideoMediaCapabilities.ToId(_conditioningMode);
        session.ReferenceImagePath = _referenceImagePaths.FirstOrDefault();
        session.ReferenceImagePaths = [.. _referenceImagePaths];
        session.ReferenceVideoPaths = [.. _referenceVideoPaths];
        session.ReferenceAudioPaths = [.. _referenceAudioPaths];
        session.JobOverrides = (session.JobOverrides ?? new VideoGenerationOverrides()) with { AutomaticMedia = true };
    }

    private async void WorkflowAddMedia_Click(object sender, RoutedEventArgs e)
    {
        var session = ActiveSession.Id;
        var files = await PickMediaPathsAsync(PickerLocation.PicturesLibrary, PickerView.Thumbnail, WorkflowMediaTypes,
            L("选择素材失败", "Media selection failed"));
        if (IsViewingSession(session) && AssignWorkflowMedia(files))
        {
            await UpdateAutomaticParametersAsync();
            SetWorkflowSummary();
        }
    }

    private void VideoWorkflow_DragOver(object sender, DragEventArgs e)
    {
        if (_profileProvider is not null && SupportsH3Lora && _workflowOperation == null && _workflowBrowser == null
            && e.DataView.Contains(StandardDataFormats.StorageItems))
        {
            e.AcceptedOperation = DataPackageOperation.Copy;
            e.Handled = true;
        }
    }

    private async void VideoWorkflow_Drop(object sender, DragEventArgs e)
    {
        if (!SupportsH3Lora || _workflowOperation != null || _workflowBrowser != null ||
            !e.DataView.Contains(StandardDataFormats.StorageItems)) return;
        e.Handled = true;
        var session = ActiveSession.Id;
        try
        {
            var files = (await e.DataView.GetStorageItemsAsync()).Select(f => f.Path).ToArray();
            if (!IsViewingSession(session)) return;
            if (files.Length == 1 && Path.GetExtension(files[0]).Equals(".json", StringComparison.OrdinalIgnoreCase))
            {
                OpenWorkflowPanel();
                await ReadWorkflowFileAsync(files[0]);
            }
            else if (AssignWorkflowMedia(files)) await UpdateAutomaticParametersAsync();
        }
        catch (Exception ex) { ShowWorkflowMessage(ex.Message); }
    }

    private void WorkflowOverview_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        if (WorkflowBody != null && e.NewSize.Width > 0)
            WorkflowBody.Width = Math.Max(1, e.NewSize.Width - 12);
    }

    private void VideoWorkflowsButton_Click(object sender, RoutedEventArgs e)
    {
        VideoComposerMoreButton.Flyout?.Hide();
        OpenWorkflowPanel();
    }

    private void OpenWorkflowPanel()
    {
        if (!SupportsH3Lora || _detaching) return;
        if (VideoJobParametersDetails.Visibility == Visibility.Visible) SetJobParametersExpanded(false);
        _importCandidate = _deletedWorkflow = null;
        VideoWorkflowOverlay.Visibility = Visibility.Visible;
        WorkflowOverview.Visibility = Visibility.Visible;
        WorkflowTitle.Text = L("视频工作流", "Video workflow");
        WorkflowClose.Content = L("完成", "Done");
        WorkflowNotice.Text = "";
        WorkflowName.Text = "";
        try { _savedWorkflows = _workflows!.Load(); }
        catch (Exception ex) { _savedWorkflows = []; ShowWorkflowMessage(ex.Message); }
        RefreshWorkflowPanel();
        // A closing flyout restores focus to its opener. Move into the new
        // panel only after that restoration, and prevent focus escaping to it.
        void FocusWorkflow()
        {
            if (VideoWorkflowOverlay.Visibility == Visibility.Visible && WorkflowOverview.Visibility == Visibility.Visible)
                WorkflowClose.Focus(FocusState.Programmatic);
        }
        FocusWorkflow();
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, FocusWorkflow);
    }

    private void WorkflowBackdrop_Tapped(object sender, Microsoft.UI.Xaml.Input.TappedRoutedEventArgs e)
    {
        if (!ReferenceEquals(e.OriginalSource, VideoWorkflowOverlay)) return;
        e.Handled = true;
        WorkflowClose_Click(WorkflowClose, e);
    }

    private void CloseWorkflowPanel()
    {
        _workflowOperation?.Cancel();
        _workflowOperation = null;
        CloseWorkflowCanvas();
        _importCandidate = null;
        VideoWorkflowOverlay.Visibility = Visibility.Collapsed;
        SetWorkflowBusy(false);
    }

    private void WorkflowClose_Click(object sender, RoutedEventArgs e)
    {
        if (_workflowBrowser != null)
        {
            _workflowOperation?.Cancel();
            _workflowOperation = null;
            CloseWorkflowCanvas();
            SetWorkflowBusy(false);
            WorkflowOverview.Visibility = Visibility.Visible;
            WorkflowTitle.Text = L("视频工作流", "Video workflow");
            WorkflowClose.Content = L("完成", "Done");
            ShowWorkflowMessage(L("已返回，草稿保持原样。", "Back to the unchanged draft."));
            return;
        }
        CloseWorkflowPanel();
        FlushActiveDraft();
        var returnTarget = VideoOverflowActions.Children.Contains(VideoWorkflowsButton)
            ? VideoComposerMoreButton : VideoWorkflowsButton;
        returnTarget.Focus(FocusState.Programmatic);
    }

    private void VideoWorkflowOverlay_KeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key != VirtualKey.Escape || e.Handled) return;
        e.Handled = true;
        WorkflowClose_Click(sender, e);
    }

    private void ShowWorkflowMessage(string message)
    {
        if (VideoWorkflowOverlay.Visibility != Visibility.Visible)
        {
            VideoJobStatus.Text = message;
            VideoJobStatus.Visibility = Visibility.Visible;
            return;
        }
        WorkflowNotice.Text = message;
        ToolTipService.SetToolTip(WorkflowNotice, message);
    }

    private void SetWorkflowBusy(bool busy)
    {
        WorkflowBusy.Visibility = busy ? Visibility.Visible : Visibility.Collapsed;
        WorkflowBusy.IsActive = busy;
        WorkflowOverview.IsHitTestVisible = !busy;
        WorkflowReadGraph.IsEnabled = !busy;
        foreach (var control in new Control[] { WorkflowQualityPicker, WorkflowAddMedia, WorkflowTemplatePicker,
            WorkflowImport, WorkflowName, WorkflowSave, WorkflowEdit, WorkflowViewVersion }) control.IsEnabled = !busy;
        WorkflowDelete.IsEnabled = !busy && (SelectedWorkflow() != null || _deletedWorkflow != null);
    }

    private VideoWorkflowTemplate? SelectedWorkflow() =>
        WorkflowTemplatePicker.SelectedItem is ComboBoxItem { Tag: string id }
            ? _savedWorkflows.FirstOrDefault(w => w.Id == id && w.Tuning.ProfileId == CurrentProfile.Id) : null;

    private void RefreshWorkflowPanel(bool rebuild = true)
    {
        _refreshingWorkflows = true;
        try
        {
            // Keep the live ComboBox items in place during UIA/keyboard selection.
            // WinUI is still dispatching notifications to the selected item's peer.
            if (rebuild)
            {
                WorkflowTemplatePicker.Items.Clear();
                WorkflowTemplatePicker.Items.Add(new ComboBoxItem { Content = L("内置 · 按素材匹配", "Built-in · Match media"), Tag = "builtin" });
                int selected = 0;
                foreach (var item in _savedWorkflows.Where(x => x.Tuning.ProfileId == CurrentProfile.Id))
                {
                    if (item.Tuning == _activeWorkflow) selected = WorkflowTemplatePicker.Items.Count;
                    WorkflowTemplatePicker.Items.Add(NamedOption(item.Tuning.Name, item.Id));
                }
                if (_activeWorkflow != null && selected == 0)
                {
                    selected = WorkflowTemplatePicker.Items.Count;
                    WorkflowTemplatePicker.Items.Add(NamedOption(L("草稿 · ", "Draft · ") + _activeWorkflow.Name, "snapshot"));
                }
                WorkflowTemplatePicker.SelectedIndex = selected;
            }
            WorkflowQualityPicker.SelectedItem = WorkflowQualityPicker.Items.OfType<ComboBoxItem>().FirstOrDefault(x => (string)x.Tag == _qualityMode);
            var versionVisible = ActiveSession.SelectedVersion is { } clip && File.Exists(clip.OutputPath);
            WorkflowViewVersion.Visibility = versionVisible ? Visibility.Visible : Visibility.Collapsed;
            Grid.SetColumnSpan(WorkflowEdit, versionVisible ? 1 : 2);
            WorkflowDelete.Content = _deletedWorkflow == null ? L("删除", "Delete") : L("撤销删除", "Undo");
            WorkflowDelete.IsEnabled = SelectedWorkflow() != null || _deletedWorkflow != null;
            WorkflowSave.Content = _importCandidate == null ? L("存为模板", "Save as new") : L("保存并使用", "Save and use");
            WorkflowName.Text = _importCandidate?.Tuning.Name ?? "";
            SetWorkflowSummary();
            if (_importCandidate == null) WorkflowDetails.Text = DescribeSettings(ReadJobOverrides().ApplyTo(CurrentSettings));
        }
        finally { _refreshingWorkflows = false; }
    }

    private void SetWorkflowSummary()
    {
        var job = ReadJobOverrides().ApplyTo(CurrentSettings);
        string label = ActiveSession is { DraftContinuation: { } continuation, TransferredImages.FirstFrame: not null }
            && continuation.FramePath == _firstFramePath && _conditioningMode == VideoConditioningMode.FirstFrame
            ? L("接拍", "Continue") : DisplayMediaMode(_conditioningMode);
        WorkflowSummary.Text = $"{label}  ·  {job.DurationSeconds} " + L("秒", "s") + $"  ·  {WorkflowCaption(job)}";
        var mode = VideoQuality.Intent(_qualityMode, AuthoredTags);
        var reason = mode switch
        {
            VideoQuality.Draft => L("优先缩短试拍时间。", "Prioritizes turnaround."),
            VideoQuality.Detail => L("增加采样步数，用时更长，画面和运动可能改变。", "More steps take longer and may change motion and detail."),
            VideoQuality.Auto when CreationPaths().Length > 0 => L("按素材比例与时长定画幅，短片优先保留细节。", "Matches the media ratio and duration, favoring detail in short clips."),
            VideoQuality.Auto => L("优先按画幅要求匹配，未指定时沿用模型设置。", "Matches framing instructions or uses model defaults."),
            _ => L("保留当前参数，在视频页可调宽高和步数。", "Edit dimensions or steps on the video page.")
        };
        WorkflowExplanation.Text = reason + " " + L("拖入素材或点选择素材，即可自动切换拍法。",
            "Drop media or choose files to match a workflow automatically.");
    }

    private string DescribeSettings(VideoGenerationSettings job)
    {
        var p = job.Workflow?.Parameters ?? CurrentProfile.EffectiveWorkflow;
        var parts = new List<string> { $"{p.SamplerName} / {p.Scheduler}", $"CFG {p.Cfg}",
            L("视频偏移 ", "Video shift ") + p.ShiftVideo, L("音频偏移 ", "Audio shift ") + p.ShiftAudio,
            job.LoraEnabled ? LoraLabel(job.LoraFileName) + " " + job.LoraStrength : L("无 LoRA", "LoRA off"),
            VideoWorkflowTuning.CanResume(p) ? L("支持断点", "Checkpoint-compatible") : L("整段生成，不能续跑", "No checkpoint resume") };
        if (job.Workflow?.Sharpen != null) parts.Add(L("锐化", "Sharpen"));
        if (p.NegativePrompt is { Length: > 0 }) parts.Add(L("负面提示词 ", "Negative prompt ") + p.NegativePrompt);
        return string.Join("  ·  ", parts);
    }

    private async void WorkflowQuality_Changed(object sender, SelectionChangedEventArgs e)
    {
        if (_refreshingWorkflows || WorkflowQualityPicker.SelectedItem is not ComboBoxItem { Tag: string mode }) return;
        _qualityMode = mode;
        if (mode == VideoQuality.Auto) _automaticDuration = true;
        _importCandidate = null;
        await UpdateAutomaticParametersAsync();
        if (_detaching) return;
        MarkJobParametersEdited();
        RefreshWorkflowPanel(rebuild: false);
        ShowWorkflowMessage(L("仅对当前草稿生效。", "Applied to this draft only."));
    }

    private async void WorkflowTemplate_Changed(object sender, SelectionChangedEventArgs e)
    {
        if (_refreshingWorkflows || WorkflowTemplatePicker.SelectedItem is not ComboBoxItem { Tag: string id }) return;
        try
        {
            if (id == "builtin")
            {
                _activeWorkflow = null;
                _qualityMode = VideoQuality.Auto;
                _automaticDuration = true;
                _populatingJobParameters = true;
                try
                {
                    VideoJobExtremeRealismLoraToggle.IsOn = CurrentSettings.LoraEnabled;
                    VideoJobExtremeRealismLoraStrengthBox.Value = CurrentSettings.LoraStrength;
                    SetJobLora(CurrentSettings.LoraFileName);
                }
                finally { _populatingJobParameters = false; }
                await UpdateAutomaticParametersAsync();
            }
            else if (SelectedWorkflow() is { } selected)
            {
                selected.Tuning.Verify(CurrentProfile, WorkflowFile(CurrentProfile));
                var options = selected.Apply(ReadJobOverrides());
                if (CurrentProfile.Capabilities.Validate(options.ApplyTo(CurrentSettings)).Count != 0)
                    throw new InvalidDataException(L("本档案不支持模板的尺寸或步数。", "Unsupported template size or steps."));
                ApplyJobOverrides(options);
            }
            _importCandidate = null;
            _deletedWorkflow = null;
            MarkJobParametersEdited();
            ShowWorkflowMessage(L("已应用，未开始生成。", "Applied without starting a render."));
        }
        catch (Exception ex) { ShowWorkflowMessage(ex.Message); }
        RefreshWorkflowPanel(rebuild: false);
    }

    private void WorkflowSave_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            var job = ReadJobOverrides().ApplyTo(CurrentSettings);
            string name = WorkflowName.Text.Trim();
            if (name.Length == 0) name = $"{DisplayMediaMode(_conditioningMode)} · {job.Width}×{job.Height} · {job.Steps}" + L(" 步", " steps");
            string original = name;
            for (int n = 2; _savedWorkflows.Any(x => x.Tuning.ProfileId == CurrentProfile.Id &&
                string.Equals(x.Tuning.Name, name, StringComparison.OrdinalIgnoreCase)); n++)
                name = $"{original[..Math.Min(original.Length, 86)]} ({n})";

            var profile = CurrentProfile;
            var path = WorkflowFile(profile);
            var tuning = _importCandidate?.Tuning ?? _activeWorkflow ??
                new VideoWorkflowTuning(name, profile.Id, profile.EffectiveWorkflow, VideoGenerationCheckpointStore.ComputeWorkflowSha256(path));
            tuning = tuning with { Name = name };
            tuning.Verify(profile, path);
            var next = _importCandidate == null
                ? new VideoWorkflowTemplate(Guid.NewGuid().ToString("N"), tuning, job.Width, job.Height, job.Steps, job.LoraEnabled, job.LoraStrength, job.LoraFileName)
                : _importCandidate with { Tuning = tuning };
            var chosen = next.Apply(ReadJobOverrides());
            if (profile.Capabilities.Validate(chosen.ApplyTo(CurrentSettings)).Count != 0)
                throw new InvalidDataException(L("请先检查尺寸和步数。", "Check the size and steps first."));
            _savedWorkflows = _workflows!.Put(next);
            ApplyJobOverrides(chosen);
            _importCandidate = _deletedWorkflow = null;
            MarkJobParametersEdited();
            RefreshWorkflowPanel();
            ShowWorkflowMessage(L($"已保存并使用「{name}」。", $"Saved and applied “{name}”."));
        }
        catch (Exception ex) { ShowWorkflowMessage(ex.Message); }
    }

    private void WorkflowDelete_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            if (_deletedWorkflow is { } removed)
            {
                _savedWorkflows = _workflows!.Put(removed);
                _deletedWorkflow = null;
                ShowWorkflowMessage(L("已还原模板。", "Template restored."));
            }
            else if (SelectedWorkflow() is { } selected)
            {
                _savedWorkflows = _workflows!.Delete(selected.Id);
                _deletedWorkflow = selected;
                ShowWorkflowMessage(L("模板已移出列表。当前草稿、队列和成片仍保留原设置。", "Removed. Draft, queue and completed clips retain their settings."));
            }
            RefreshWorkflowPanel();
        }
        catch (Exception ex) { ShowWorkflowMessage(ex.Message); }
    }

    private async void WorkflowImport_Click(object sender, RoutedEventArgs e)
    {
        var session = ActiveSession.Id;
        var path = await PickMediaPathAsync(PickerLocation.DocumentsLibrary, PickerView.List, [".json"],
            L("读取工作流失败", "Cannot read workflow"));
        if (path != null && !_detaching && IsViewingSession(session)) await ReadWorkflowFileAsync(path);
    }

    private async Task RunWorkflowActionAsync(string message, Func<CancellationToken, Task> action)
    {
        if (_workflowOperation != null) return;
        using var owner = new CancellationTokenSource();
        _workflowOperation = owner;
        ShowWorkflowMessage(message);
        SetWorkflowBusy(true);
        try { await action(owner.Token); }
        catch (OperationCanceledException) when (owner.IsCancellationRequested) { }
        catch (Exception error)
        {
            if (!owner.IsCancellationRequested)
            {
                ShowWorkflowMessage(L("草稿未变。", "Draft unchanged. ") + error.Message);
                if (_workflowBrowser != null && WorkflowReadGraph.Visibility != Visibility.Visible)
                {
                    CloseWorkflowCanvas();
                    WorkflowOverview.Visibility = Visibility.Visible;
                    WorkflowClose.Content = L("完成", "Done");
                    WorkflowTitle.Text = L("视频工作流", "Video workflow");
                }
            }
        }
        finally
        {
            if (ReferenceEquals(_workflowOperation, owner))
            {
                _workflowOperation = null;
                SetWorkflowBusy(false);
            }
        }
    }

    private Task ReadWorkflowFileAsync(string file)
        => RunWorkflowActionAsync(L("正在核对连线、本机模型和节点…", "Checking wiring, local models and nodes…"), async token =>
        {
            _importCandidate = null;
            RefreshWorkflowPanel();
            var info = new FileInfo(file);
            if (info.Length > VideoWorkflowImport.MaxBytes) throw new InvalidDataException(L("工作流文件超过 4 MB。", "Workflow exceeds 4 MB."));
            var text = await File.ReadAllTextAsync(file, token);
            string name = Path.GetFileNameWithoutExtension(file);
            await InspectWorkflowAsync(text, name[..Math.Min(name.Length, 96)], token);
        });

    private async Task InspectWorkflowAsync(string text, string name, CancellationToken token)
    {
        var profile = CurrentProfile;
        var file = WorkflowFile(profile);
        var local = await Task.Run(() => VideoWorkflowImport.Inspect(text, name, profile, file), token);
        var catalog = await VideoWorkflowImport.DiscoverAsync(profile.Service.BaseUri, token);
        token.ThrowIfCancellationRequested();
        if (catalog == null && !HasPendingWork && File.Exists(Path.Combine(profile.Service.ComfyUiRoot, "main.py"))
            && profile.Service.BaseUri.IsLoopback && profile.Service.BaseUri.Scheme == "http")
        {
            // Starting the service lists node definitions. No imported node or model is executed.
            ShowWorkflowMessage(L("正在启动本机 ComfyUI 核对节点，不会提交视频。", "Starting local ComfyUI to verify nodes. No render will be submitted."));
            try
            {
                await StartModelAsync(token);
                catalog = await VideoWorkflowImport.DiscoverAsync(profile.Service.BaseUri, token);
            }
            catch (Exception ex) when (!token.IsCancellationRequested)
            {
                ShowWorkflowMessage(L("服务未就绪，仅完成本地检查。", "Local checks only. ") + ex.Message);
            }
        }
        var report = catalog == null ? local
            : await Task.Run(() => VideoWorkflowImport.Inspect(text, name, profile, file, catalog), token);
        token.ThrowIfCancellationRequested();
        if (profile != CurrentProfile) return;
        var lines = new List<string>
        {
            L($"共 {report.Nodes} 个节点", $"{report.Nodes} nodes") + (report.Live
                ? L(" · 已核对本机服务", " · Verified against local service")
                : L(" · 仅检查文件，节点尚未实时核对", " · Files only. Live nodes unverified."))
        };
        if (report.MissingNodes.Length != 0) lines.Add(L("缺少节点  ", "Missing nodes  ") + string.Join(", ", report.MissingNodes));
        if (report.MissingModels.Length != 0) lines.Add(L("缺少模型  ", "Missing models  ") + string.Join(", ", report.MissingModels));
        if (report.Nested) lines.Add(L("含子工作流，已检查内部依赖。仅支持将标准 H3 连线保存为模板。",
            "Subgraphs inspected. Template conversion requires a standard H3 graph."));
        else if (report.Incompatible.Length != 0)
            lines.Add(L("与本机 H3 连线不兼容  ", "Unsupported H3 wiring  ") + string.Join(", ", report.Incompatible));
        _importCandidate = report.Template;
        if (report.Template is { } value)
        {
            var job = value.Apply(ReadJobOverrides()).ApplyTo(CurrentSettings);
            lines.Add(WorkflowCaption(job));
            lines.Add(DescribeSettings(job));
        }
        if (_workflowBrowser != null && _importCandidate != null)
        {
            CloseWorkflowCanvas();
            WorkflowOverview.Visibility = Visibility.Visible;
            WorkflowTitle.Text = L("视频工作流", "Video workflow");
            WorkflowClose.Content = L("完成", "Done");
        }
        if (_workflowBrowser == null)
        {
            RefreshWorkflowPanel();
            WorkflowDetails.Text = string.Join("\n", lines);
            WorkflowOverview.ChangeView(null, WorkflowOverview.ScrollableHeight, null, true);
        }
        ShowWorkflowMessage(_workflowBrowser != null ? string.Join(" · ", lines) :
            _importCandidate == null ? L("未应用。没有安装节点、下载模型或运行导入文件。", "Not applied. No installations, downloads or execution.")
            : L("请核对上方设置。点“保存并使用”后才会改动当前草稿。", "Review before saving and applying to this draft."));
    }
}
