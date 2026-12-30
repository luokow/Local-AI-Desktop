using System.Text.RegularExpressions;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

internal sealed record VideoShotView(string Prompt, string Summary, string Files, string Warning, bool CanRebind,
    bool CameraConflict, string? EditAction = null, bool DurationConflict = false, VideoStory? Story = null,
    int? RetakeShot = null);

public sealed partial class VideoGenerationPanel
{
    private readonly Dictionary<string, string> _shotSources = new(StringComparer.Ordinal);
    private Microsoft.UI.Dispatching.DispatcherQueueTimer? _shotTimer;
    private static readonly Regex Spaces = new(@"\s+", RegexOptions.Compiled);

    private void RestoreShotSources(VideoSession session)
    {
        _shotSources.Clear();
        if (session.PromptTagSources is not null)
        {
            foreach (var pair in session.PromptTagSources) _shotSources[pair.Key] = pair.Value;
            return;
        }
        // Before soundtrack-aware numbering, an existing Audio 1 label meant the first external file.
        // Don't silently relabel that old draft as a request for the video's own sound.
        if (!VideoMediaCapabilities.IsReferenceFamily(_conditioningMode)) return;
        for (var i = 0; i < _referenceAudioPaths.Count; i++)
            _shotSources[$"<Audio {i + 1}>"] = _referenceAudioPaths[i];
    }

    private string AuthoredTags => PromptTags(ComposerText);

    private string PromptTags(string input) => _assembledOverride is not null
        ? _assembledOverride : (_appliedTemplate ?? "") + "\n" + input;

    private void RememberShotSources(string draftText, string? confirmedText = null)
    {
        var media = MentionCandidates();
        if (confirmedText is not null)
        {
            // Only the references visible in the editor were confirmed. A history
            // preview can omit other references still used by the unsent draft.
            var shown = VideoShotRequirements.Tags(confirmedText).ToHashSet(StringComparer.Ordinal);
            media = media.Where(item => shown.Contains(item.Tag)).ToArray();
        }
        var references = VideoShotRequirements.BindingText(draftText, _appliedTemplate, _assembledOverride);
        VideoShotRequirements.RememberSources(_shotSources, references, media,
            confirmChanges: confirmedText is not null);
    }

    private void ScheduleShotPreview()
    {
        if (_detaching || _applyingSession || _profileProvider is null || VideoShotPreviewButton is null) return;
        if (_shotTimer is null)
        {
            _shotTimer = DispatcherQueue.CreateTimer();
            _shotTimer.IsRepeating = false;
            _shotTimer.Interval = TimeSpan.FromMilliseconds(90);
            _shotTimer.Tick += (_, _) => RefreshShotPreview();
        }
        _shotTimer.Stop();
        _shotTimer.Start();
    }

    private void RefreshShotPreview()
    {
        if (_detaching || _profileProvider is null || _applyingSession || VideoShotPreviewButton is null) return;
        _shotTimer?.Stop();
        var draft = DraftComposerText;
        if (DescribeEdit(draft) is null)
        {
            _ = UpdateAutomaticParametersAsync();
            RememberShotSources(draft);
        }
        ShowShotPreview();
    }

    private string _actionOverride = "";
    internal void RefreshActionLabel()
    {
        var label = AppearanceController.Current.ButtonTextFor("video").Action;
        if (_actionOverride == label) return;
        _actionOverride = label;
        ShowShotPreview();
    }

    // Update the visible instruction after a pause or seek without applying
    // draft parameters or recording media from an unrelated history preview.
    private void RefreshPausedContinuation()
    {
        if (_detaching || _applyingSession || _profileProvider is null ||
            VideoShotPreviewButton?.Visibility != Visibility.Visible) return;
        if (DescribeEdit(ComposerText) is { Kind: VideoEditIntentKind.Continue, FromEnd: false })
            ShowShotPreview();
    }

    private void ArrangeShotActions()
    {
        var width = VideoShotRow.ActualWidth;
        if (width <= 0) return;
        const double titleWidth = 112;
        var gap = 2 * VideoShotRow.ColumnSpacing;
        bool stack = false;
        if (HasAppliedTemplate)
        {
            var clear = UiLanguage.Pick("清除模板", "Clear template");
            ClearAppliedTemplateButton.Content = clear;
            var clearWidth = MeasuredWidth(ClearAppliedTemplateButton);
            if (width < clearWidth + titleWidth + gap)
            {
                ClearAppliedTemplateButton.Content = UiLanguage.Pick("清除", "Remove");
                clearWidth = MeasuredWidth(ClearAppliedTemplateButton);
            }
            ToolTipService.SetToolTip(ClearAppliedTemplateButton, clear);
            // Keep the preview label, a readable piece of the summary and the
            // chevron together. Auto-sized template controls otherwise starve the preview.
            var preview = MeasuredWidth(VideoShotLabel) + 72;
            stack = width < preview + clearWidth + titleWidth + gap;
            var available = stack ? Math.Max(0, width - clearWidth - gap) : titleWidth;
            AppliedTemplateText.MaxWidth = available;
            // Prioritize the template's name over its prefix. Keep the full caption for assistive technology.
            AppliedTemplateText.Text = available < (UiLanguage.IsEnglish ? 8 : 5) * AppliedTemplateText.FontSize
                ? DisplayTemplateTitle(_appliedTemplateTitle)
                : AutomationProperties.GetName(AppliedTemplateText);
        }
        Grid.SetColumnSpan(VideoShotPreviewButton, stack ? 3 : 1);
        Grid.SetColumnSpan(VideoPromptTagHintText, stack ? 3 : 1);
        Grid.SetRow(AppliedTemplateText, stack ? 1 : 0);
        Grid.SetColumn(AppliedTemplateText, stack ? 0 : 1);
        Grid.SetColumnSpan(AppliedTemplateText, stack ? 2 : 1);
        Grid.SetRow(ClearAppliedTemplateButton, stack ? 1 : 0);
        VideoShotRow.ColumnDefinitions[1].Width = stack ? new GridLength(0) : GridLength.Auto;
    }

    private void ShowShotPreview()
    {
        if (_detaching || _applyingSession || _profileProvider is null || VideoShotPreviewButton is null) return;
        var view = DescribeShot(inline: true);
        // A rejected retake owns only its own notice. Once the user fixes it, restore
        // the saved-film hint unless another operation has written a different status.
        var resolved = _reportedRetakeIssue is { } notice && notice == VideoJobStatus.Text &&
            (view.RetakeShot == null || view.Warning != notice);
        RefreshFilmActions(view.RetakeShot, refreshStatus: resolved);
        if (resolved || _reportedRetakeIssue != VideoJobStatus.Text) _reportedRetakeIssue = null;
        var action = view.EditAction ?? (view.Story is { Scenes.Length: > 1 } movie
            ? UiLanguage.Pick($"生成 {movie.Scenes.Length} 镜", $"Make {movie.Scenes.Length} shots") : UiWorkspaceText.ActionLabel("video"));
        if (view is { EditAction:null, Story: { Scenes.Length: > 1 } board } &&
            _storyboardDraft is { ReviewEachShot:true } review && review.Matches(board.Original))
            action = VideoStoryboardDraft.AwaitingShotReview(ActiveSession.PendingFilm)
                ? UiLanguage.Pick("另拍第 1 镜", "New first shot")
                : UiLanguage.Pick("先拍第 1 镜", "Shoot first shot");
        StartVideoButton.Content = WorkspaceLayoutMetrics.NeedsShortComposerLabels(VideoComposerSurface.ActualWidth)
            && _actionOverride.Length == 0 && view.EditAction is null && view.Story is not { Scenes.Length: > 1 }
            ? "Generate" : action;
        if (_sessions.Sessions.Count > 0 && ActiveSession.ApiPending is { } pending)
        {
            action = pending.TaskId == null ? UiLanguage.Pick("核对任务","Check task") : UiLanguage.Pick("查询任务","Check task");
            StartVideoButton.Content = action;
        }
        AutomationProperties.SetName(StartVideoButton, action);
        // Keep the same editing entry available when the user cleared the entire template body.
        var cleared = ClearedTemplateBody;
        var visible = cleared || !string.IsNullOrWhiteSpace(view.Prompt);
        VideoShotPreviewButton.Visibility = visible ? Visibility.Visible : Visibility.Collapsed;
        VideoPromptTagHintText.Visibility = !visible && VideoPromptTagHintText.Text.Length > 0
            ? Visibility.Visible : Visibility.Collapsed;
        VideoShotLabel.Text = cleared ? UiLanguage.Pick("查看正文", "View prompt")
            : view.EditAction != null ? UiLanguage.Pick("修改成片", "Edit take")
            : view.Story is not null ? UiLanguage.Pick("分镜与后期", "Film plan")
            : view.Warning.Length == 0 ? UiLanguage.Pick("拍摄要求", "Shot plan")
            : view.DurationConflict ? UiLanguage.Pick("检查片长", "Check duration")
            : view.CameraConflict ? UiLanguage.Pick("检查运镜", "Check camera") : UiLanguage.Pick("检查素材", "Check media");
        VideoShotSummary.Text = cleared ? EmptyBodyHint : view.Warning.Length == 0 ? view.Summary : view.Warning;
        ArrangeShotActions();
        AutomationProperties.SetName(VideoShotPreviewButton, $"{VideoShotLabel.Text}  {VideoShotSummary.Text}");
        ToolTipService.SetToolTip(VideoShotPreviewButton, cleared ? EmptyBodyHint : string.Join("\n", new[]
        {
            view.Summary, view.Files, view.Warning, UiLanguage.Pick("展开修改并查看实际指令", "Edit and inspect the submitted prompt")
        }.Where(line => line.Length > 0)));
    }

    private string AssembleShot(string? expanded = null)
    {
        var authored = expanded is not null && !HasAppliedTemplate ? expanded : ComposerText;
        var fullPrompt = expanded is not null && HasAppliedTemplate ? expanded : _assembledOverride;
        var creation = CreationFor(authored);
        var duration = creation?.SuggestedSettings.DurationSeconds ?? CurrentDurationSeconds();
        var text = creation is null ? VideoPromptComposer.Compose(authored, _appliedTemplate, CurrentPhrases(),
            fullPrompt, duration, _conditioningMode) :
            VideoCreationPrompt.Enhance(authored, creation, CurrentPhrases(), _appliedTemplate, fullPrompt);
        // WinUI TextBox returns CR for a line break. Keep one representation so
        // inspecting a template does not change what is queued or create an override.
        return VideoPromptComposer.ForSubmission(text, duration, _conditioningMode).ReplaceLineEndings("\n");
    }

    internal VideoShotView DescribeShot(string? expanded = null, bool inline = false)
    {
        if (DescribeEdit(expanded ?? ComposerText) is { } edit) return EditView(edit);
        var creation = CreationFor(expanded ?? ComposerText);
        var shot = VideoPromptComposer.Inspect(AssembleShot(expanded));
        var media = MentionCandidates();
        var changed = shot.FindConflict(media, _shotSources);
        var warning = "";
        if (!AudioTagsReady && VideoMediaCapabilities.IsReferenceFamily(_conditioningMode)
            && (_referenceAudioPaths.Count != 0 || shot.Prompt.Contains("<Audio ", StringComparison.Ordinal)))
            warning = CurrentReferenceHint();
        else if (changed is { Current: null })
            warning = UiLanguage.IsEnglish ? $"{changed.Tag} is missing. Reselect the file or edit the reference."
                : $"{changed.Tag} 没有对应素材，请重新选择或修改引用。";
        else if (changed is not null)
        {
            var before = Path.GetFileName(changed.Original);
            var after = Path.GetFileName(changed.Current);
            if (string.Equals(before, after, StringComparison.OrdinalIgnoreCase))
            {
                before = changed.Original;
                after = changed.Current;
            }
            warning = UiLanguage.IsEnglish
                ? $"{changed.Tag} changed from {before} to {after}. Check the sources."
                : $"{changed.Tag} 已从 {before} 换成 {after}，请核对。";
        }

        if (warning.Length == 0 && _conditioningMode is (VideoConditioningMode.FirstFrame or VideoConditioningMode.FirstLastFrame)
            && string.IsNullOrWhiteSpace(_firstFramePath))
            warning = UiLanguage.Pick("还未选择首帧图片。", "Select an opening image.");
        if (warning.Length == 0 && _conditioningMode is (VideoConditioningMode.LastFrame or VideoConditioningMode.FirstLastFrame)
            && string.IsNullOrWhiteSpace(_lastFramePath))
            warning = UiLanguage.Pick("还未选择尾帧图片。", "Select a closing image.");
        var story = creation != null ? StoryFor(expanded ?? ComposerText) : null;
        var lengthIssue = warning.Length == 0 && creation is not null
            ? story != null ? StoryIssue(story) : CreationWarning(creation) : "";
        if (lengthIssue.Length != 0) warning = lengthIssue;
        var cameraConflict = warning.Length == 0 && (story == null ? shot.HasCameraConflict :
            story.Scenes.Any(s => VideoPromptComposer.Inspect(s.Prompt).HasCameraConflict));
        if (cameraConflict)
            warning = UiLanguage.Pick("同时要求固定机位和移动镜头。请保留一项，或写明先后顺序。",
                "The camera is both fixed and moving. Choose one or specify the order.");
        var files = string.Join("   /   ", media.Select(item => $"{item.Tag}  {item.FileName}{item.LocationHint}"));
        if (creation is not null) files = CreationDetails(files, creation);
        if (story is { Error: VideoEditReason.None, Scenes.Length: > 0 } && creation is not null)
            return StoryView(story, creation, files, warning, changed?.Current != null && AudioTagsReady, cameraConflict);
        return new(shot.Prompt, ShotCaption(shot, creation?.SuggestedSettings.DurationSeconds ?? CurrentDurationSeconds(), creation, inline), files, warning,
            changed?.Current is not null && AudioTagsReady, cameraConflict, DurationConflict: lengthIssue.Length != 0);
    }

    internal void AcceptShotSources(string expanded)
    {
        ApplyExpandedPrompt(expanded);
        RememberShotSources(DraftComposerText, confirmedText: expanded);
        RefreshShotPreview();
        FlushActiveDraft();
    }

    private string ShotCaption(VideoShotRequirements shot, int seconds, VideoCreationPlan? creation, bool inline)
    {
        var parts = new List<string>();
        // In the draft, the time belongs to the controls and timeline. Keep
        // the full plan in the expanded editor and flag conflicting values.
        bool sameDraft = inline && !HasClip && VideoPreviewTimelineSurface.Visibility == Visibility.Visible
            && seconds == CurrentDurationSeconds();
        if (inline && !_automaticDuration && creation?.RequestedDurationSeconds is int requested && requested != seconds)
            parts.Add(UiLanguage.Pick($"文字 {requested} 秒，手动 {seconds} 秒", $"Text {requested} s, manual {seconds} s"));
        else if (!sameDraft)
            parts.Add(UiLanguage.IsEnglish ? $"{seconds} s" : $"{seconds} 秒");
        var route = _conditioningMode switch
        {
            VideoConditioningMode.FirstLastFrame => UiLanguage.Pick("图 1 → 图 2", "Image 1 → 2"),
            VideoConditioningMode.FirstFrame => UiLanguage.Pick("首帧起拍", "From opening frame"),
            VideoConditioningMode.LastFrame => UiLanguage.Pick("尾帧收束", "To ending frame"),
            _ when VideoMediaCapabilities.IsReferenceFamily(_conditioningMode) => UiLanguage.Pick("参考素材", "References"),
            _ => "",
        };
        if (route.Length > 0) parts.Add(route);
        var body = shot.Picture.Replace("[Shot 1]", "", StringComparison.Ordinal).Trim();
        var stock = VideoPromptTemplatePhrases.OfficialDefaults;
        if (body.StartsWith(stock.StyleLine, StringComparison.Ordinal))
        {
            parts.Add(UiLanguage.Pick("电影实拍", "Live action"));
            body = body[stock.StyleLine.Length..].Trim();
        }
        var camera = CameraSummary(body);
        var lines = body.Split('\n', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        var narrative = lines.Where(line => !line.StartsWith("The camera ", StringComparison.Ordinal)
            && line != VideoPromptComposer.DirectorNotesHeading);
        // Enhancement notes follow the user's own description. Keep the subject
        // and action in the compact preview, even after a continuity note is added.
        var action = (creation is null ? narrative.LastOrDefault() : narrative.FirstOrDefault()) ?? body;
        static string[] Clauses(string text) => text.Split(['，','。','；',',',';'],
            StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        var clauses = Clauses(action);
        // Retain linked clauses ("先固定，随后推进") and a separate style followed by the action.
        var visible = clauses.Where(item => item != shot.Sound && item != shot.Music &&
            !(creation != null && Regex.IsMatch(item, @"^(?:(?:生成|拍|制作|做)(?:一个|个)?|时长|片长)?\s*(?:\d+|[一二两三四五六七八九十]+)\s*秒(?:的)?(?:短片|视频|片子)?$|^(?:正方形画幅|横屏|竖屏)$")) &&
            !(shot.Music == "N/A" && item is "无配乐" or "无音乐" or "不要配乐" or "不要音乐") &&
            (camera.Length == 0 || (!item.StartsWith("镜头", StringComparison.Ordinal) &&
                item is not ("固定机位" or "固定镜头" or "不要推进")))).Distinct().ToArray();
        var excerpt = string.Join(UiLanguage.IsEnglish ? ", " : "，", visible);
        // Leave the user's verbatim sentence in the editor. Keep extracted
        // actions and the full narrative in the expanded plan.
        var repeatsInput = inline && !HasAppliedTemplate && VideoPromptInput.Visibility == Visibility.Visible
            && visible.SequenceEqual(Clauses(ComposerText));
        if (excerpt.Length > 0 && !repeatsInput) parts.Add(Brief(excerpt, 40));
        if (camera.Length > 0) parts.Add(camera);
        if (shot.Sound.Length > 0)
            parts.Add(shot.Sound switch
            {
                "Natural ambient sound consistent with the visible scene and action." or
                "Natural ambient sound consistent with the described scene and action." => UiLanguage.Pick("自然环境声", "Ambient sound"),
                "Quiet room tone and soft fabric movement." => UiLanguage.Pick("室内底噪、衣料声", "Room tone and fabric"),
                _ => Brief(shot.Sound, 24)
            });
        if (shot.Music.Length > 0)
            parts.Add(shot.Music == "N/A" ? UiLanguage.Pick("无配乐", "No score")
                : UiLanguage.Pick("配乐 ", "Music ") + Brief(shot.Music, 18));
        if (IsApiVideoDraft)
        {
            var settings = ReadJobOverrides().ApplyTo(CurrentSettings);
            var frame = DraftFrameLabel(settings.Width,settings.Height);
            if (!sameDraft || VideoPreviewMetricText.Text != frame) parts.Add(frame);
        }
        else if (SupportsH3Lora)
        {
            var job = creation?.SuggestedSettings ?? ReadJobOverrides().ApplyTo(CurrentSettings);
            if (!sameDraft || VideoPreviewMetricText.Text != $"{job.Width} × {job.Height}")
                parts.Add(WorkflowCaption(job));
            else
            {
                if (job.Workflow is { } workflow) parts.Add(workflow.Name);
                parts.Add(UiLanguage.Pick($"{job.Steps} 步", $"{job.Steps} steps"));
            }
            if (creation?.ReducedForMemory == true) parts.Add(UiLanguage.Pick("已减小画幅","Reduced size"));
            if (creation?.WaitEstimate is { } estimate) parts.Add(EstimateLabel(estimate));
        }
        return string.Join("  /  ", parts.Distinct());

        static string Brief(string value, int limit)
        {
            value = Spaces.Replace(value, " ").Trim();
            var text = new System.Globalization.StringInfo(value);
            return text.LengthInTextElements <= limit ? value : text.SubstringByTextElements(0, limit) + "…";
        }
    }

    private static string CameraSummary(string body)
    {
        var instruction = body.Split('\n', StringSplitOptions.TrimEntries)
            .FirstOrDefault(line => line.StartsWith("The camera ", StringComparison.Ordinal));
        if (instruction is null) return "";
        var line = instruction.Split('.', 2)[0]["The camera ".Length..];
        if (UiLanguage.IsEnglish) return line;
        var speed = line.Contains("at slow speed") ? "缓慢" : line.Contains("at fast speed") ? "快速" : "";
        var movement = line.Split(" at ", 2)[0].Split(" with ", 2)[0].Split(" from ", 2)[0].Split(" toward ", 2)[0].Split(" on ", 2)[0];
        var label = movement switch
        {
            "holds a static shot" => "固定机位", "pushes in" => "推进", "pulls out" => "拉远",
            "zooms in" => "变焦拉近", "zooms out" => "变焦拉远", "pans left" => "左摇", "pans right" => "右摇",
            "pedestals up" => "机位升起", "pedestals down" => "机位下降", "trucks right" => "向右横移",
            "trucks left" => "向左横移", "shakes slightly" => "轻微晃动", "shakes strongly" => "剧烈晃动",
            "tracks the subject" => "跟拍", "arcs around the subject" => "环绕", "tilts down" => "下摇",
            "tilts up" => "上摇", "rolls clockwise" => "顺时针滚转", "rolls counterclockwise" => "逆时针滚转",
            _ => "",
        };
        return label.Length == 0 ? "" : speed + label;
    }
}
