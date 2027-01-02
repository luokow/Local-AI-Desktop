using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using Windows.Media.Editing;
using Windows.Storage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private bool _updatingVersionPicker;
    private bool _checkingVersion;
    private bool _preparingTake;

    private static string TakeLabel(int number) => UiLanguage.IsEnglish ? $"Version {number}" : $"第 {number} 版";

    private void ShowVersionMessage(string message)
    {
        VideoJobStatus.Text = message;
        VideoJobStatus.Visibility = Visibility.Visible;
    }

    private void RefreshVersionActions()
    {
        if (VideoVersionPicker is null || _sessions.Sessions.Count == 0) return;
        var session = _sessions.Active;
        var versions = session.Versions;
        var version = session.SelectedVersion;
        _updatingVersionPicker = true;
        try
        {
            VideoVersionPicker.Items.Clear();
            var index = -1;
            for (var i = 0; i < versions.Count; i++)
            {
                var clip = versions[i];
                var label = TakeLabel(i + 1);
                var title = TakeTitle(clip);
                var notes = !string.IsNullOrWhiteSpace(title)
                    ? VideoSession.SuggestTitle(title, 46) : Path.GetFileName(clip.OutputPath);
                var item = new ComboBoxItem { Tag = clip.Id, Content = label };
                AutomationProperties.SetName(item, $"{label}  {notes}");
                ToolTipService.SetToolTip(item, notes);
                VideoVersionPicker.Items.Add(item);
                if (clip.Id == version?.Id) index = i;
            }
            VideoVersionPicker.SelectedIndex = index;
            VideoVersionPicker.IsEnabled = versions.Count > 1;
            ToolTipService.SetToolTip(VideoVersionPicker, UiLanguage.IsEnglish
                ? $"{versions.Count} saved. Switching playback leaves the draft alone."
                : $"共 {versions.Count} 版，切换播放不会改动草稿");
        }
        finally { _updatingVersionPicker = false; }

        var busy = _checkingVersion || IsActiveSessionGenerating || IsActiveSessionQueued || _preparingTake || _clipOperation is not null;
        RefreshClipActions(version, busy);
        // The film can finish loading before an edit releases its busy state.
        // Refresh the per-shot controls even if the selected version did not change.
        RefreshShotStrip();
        var whole = version != null && session.OriginalFilm(version) != null;
        ReuseVideoVersionButton.Content = whole ? UiLanguage.Pick("沿用整片稿", "Reuse script")
            : version?.Edit is null ? UiLanguage.Pick("沿用这版", "Reuse version")
            : UiLanguage.Pick("沿用原指令", "Reuse original");
        ToolTipService.SetToolTip(ReuseVideoVersionButton, whole
            ? UiLanguage.Pick("把整片最初的拍摄稿、素材和参数放回草稿。保留单镜重拍和后期版本。", "Restore the full original script, media and settings. Keep retakes and edits as versions.")
            : version?.Edit is null
            ? UiLanguage.Pick("将这一版的拍摄要求、素材和参数放入草稿，确认后再生成", "Copy the shot, media and settings into your draft. Generate when ready.")
            : UiLanguage.Pick("恢复原片的生成要求，剪辑不会重复应用", "Use the original recipe without reapplying the edits."));
        ReuseVideoVersionButton.IsEnabled = !busy && version is not null && (version.Request?.Origin is not null
            || File.Exists(version.OutputPath));
        CompareVideoVersionsButton.IsEnabled = !busy && version is not null
            && File.Exists(version.OutputPath) && ComparisonChoices(session,version).Any(v => File.Exists(v.OutputPath));
        RestoreVideoDraftButton.Visibility = session.PreviousDraft is null ? Visibility.Collapsed : Visibility.Visible;
        RestoreVideoDraftButton.IsEnabled = !busy;
        ToolTipService.SetToolTip(VideoPreviewOpenOutputButton,
            UiLanguage.Pick("打开当前成片所在位置", "Show the selected file in its folder"));
    }

    private static string? TakeTitle(VideoClipVersion clip)
    {
        if (clip.Edit is { } edit) return edit.Film is { } film && !edit.Changes.MotionRepair ? FilmTitle(film) : EditName(edit.Changes);
        var editor = clip.Request?.ApiOrigin?.Editor ?? clip.Request?.Origin?.Editor;
        return !string.IsNullOrWhiteSpace(editor?.Template) && !string.IsNullOrWhiteSpace(editor.Extras?.Action)
            ? editor.Extras.Action : editor?.Text;
    }

    private void ShowVersionDetail()
    {
        if (_sessions.Sessions.Count == 0 || _sessions.Active.SelectedVersion is not { } selected) return;
        var versions = _sessions.Active.Versions;
        var file = Path.GetFileName(selected.OutputPath);
        var job = selected.Request;
        var parent = versions.ToList().FindIndex(v => v.Id == (selected.Edit?.ParentId ?? job?.Origin?.ParentId));
        var parentLabel = parent < 0 ? "" : UiLanguage.IsEnglish ? $"  From {TakeLabel(parent + 1)}" : $"  沿用{TakeLabel(parent + 1)}";
        if (job?.Origin?.Continuation is { } frame && parent >= 0)
            parentLabel = VideoMediaCapabilities.IsReferenceFamily(job.Media.Mode)
                ? UiLanguage.Pick($"  参考{TakeLabel(parent + 1)} {frame.FrameSeconds:0.###} 秒的主体图",
                                  $"  Subject from {TakeLabel(parent + 1)} at {frame.FrameSeconds:0.###} s")
                : UiLanguage.Pick($"  接拍自{TakeLabel(parent + 1)} {frame.FrameSeconds:0.###} 秒",
                                  $"  From {TakeLabel(parent + 1)} at {frame.FrameSeconds:0.###} s");
        VideoResultNameText.Text = file;
        if (selected.Edit is { } edit)
        {
            VideoResultNameText.Text = TakeTitle(selected) + (parent < 0 || (edit.Film is { Scenes.Length: > 1 } && !edit.Changes.MotionRepair) ? "" :
                (UiLanguage.IsEnglish ? "  From " : "  来自") + TakeLabel(parent + 1));
            var note = $"{edit.Width} × {edit.Height}  {edit.DurationSeconds:0.###} " + UiLanguage.Pick("秒", "s")
                + (edit.HasAudio ? "" : UiLanguage.Pick("  无声", "  Silent"));
            if (VideoVoiceMix.SourceVersionId(_sessions.Active, selected) is { } voiceId)
            {
                var voice = versions.ToList().FindIndex(v => v.Id == voiceId);
                var source = voice >= 0
                    ? UiLanguage.Pick($"独立朗读来自{TakeLabel(voice + 1)}", $"Separate voice from {TakeLabel(voice + 1)}")
                    : UiLanguage.Pick("独立朗读来源版缺失", "Separate voice source missing");
                note = source + "  " + note;
            }
            if (!IsActiveSessionGenerating && !IsActiveSessionQueued) VideoResultDetailText.Text = note;
            ToolTipService.SetToolTip(VideoResultDetailText, note);
        }
        else if (job?.ApiReceipt is { } receipt)
        {
            var name = TakeTitle(selected);
            VideoResultNameText.Text = VideoSession.SuggestTitle(string.IsNullOrWhiteSpace(name) ? job.Prompt : name, 60);
            var opened = string.Equals(_previewOutputPath, selected.OutputPath, StringComparison.OrdinalIgnoreCase);
            var actual = opened && _clipSeconds > 0 && _mediaWidth > 0 && _mediaHeight > 0
                ? $"{_mediaWidth} × {_mediaHeight}  {_clipSeconds:0.###} " + UiLanguage.Pick("秒", "s") : null;
            if (!IsActiveSessionGenerating && !IsActiveSessionQueued)
                VideoResultDetailText.Text = actual == null ? receipt : actual + "  API";
            ToolTipService.SetToolTip(VideoResultDetailText, actual == null ? receipt : actual + "\n" + receipt);
        }
        else if (job?.Origin is not null && job.Settings is { } settings)
        {
            var s = TakeTitle(selected);
            if (!string.IsNullOrWhiteSpace(s)) VideoResultNameText.Text = VideoSession.SuggestTitle(s, 60);
            var opened = string.Equals(_previewOutputPath, selected.OutputPath, StringComparison.OrdinalIgnoreCase);
            var duration = opened && _clipSeconds > 0 ? _clipSeconds : settings.DurationSeconds;
            var dimensions = opened && _mediaWidth > 0 && _mediaHeight > 0
                ? $"{_mediaWidth} × {_mediaHeight}" : $"{settings.Width} × {settings.Height}";
            var caption = $"{dimensions}  {duration:0.###} " + UiLanguage.Pick("秒", "s") + parentLabel;
            if (_previewOutputPath is not null && !IsActiveSessionGenerating && !IsActiveSessionQueued)
                VideoResultDetailText.Text = caption;
            ToolTipService.SetToolTip(VideoResultDetailText, $"{caption}\n{job.Origin.ProfileId}  " +
                UiLanguage.Pick($"设定 {settings.DurationSeconds} 秒  种子 {settings.Seed}  {settings.Steps} 步",
                                $"Requested {settings.DurationSeconds} s  Seed {settings.Seed}  {settings.Steps} steps"));
        }
        else
        {
            ToolTipService.SetToolTip(VideoResultDetailText, UiLanguage.Pick("旧成片，尚未核对生成参数", "Legacy clip. Generation settings have not been verified."));
        }
        ToolTipService.SetToolTip(VideoResultNameText, selected.OutputPath);
        if (_previewOutputPath is null)
            VideoResultDetailText.Text = File.Exists(selected.OutputPath)
                ? UiLanguage.Pick("正在打开成片…", "Opening video…")
                : UiLanguage.Pick("选择原视频文件即可恢复预览", "Choose the original file to restore the preview.");
    }

    private async void VideoVersionPicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_updatingVersionPicker || VideoVersionPicker.SelectedItem is not ComboBoxItem { Tag: string id }
            || _sessions.Sessions.Count == 0) return;
        var session = _sessions.Active;
        if (session.SelectedVersionId == id || !session.SelectVersion(id)) return;
        if (VideoClipActions.Children.Contains(VideoVersionPicker)) ClipMenuButton.Flyout?.Hide();
        if (_commandTarget != null && _commandTarget != id)
        {
            var command = PromptDraftText(VideoPromptInput);
            session.CaptureClipCommand(command, TextBeforeEdit(session), DescribeEdit(command));
            ShowSavedComposerText(session);
        }
        // Only playback changes. In particular, don't reload the editor or save its values into this take.
        var preview = VideoPreviewHistory.ResolveSessionPreview(session.LastOutputPath, null);
        ClearVideoPreview(opening: preview != null);
        UpdateVideoResultPresentation();
        PersistSessions();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
        if (!IsActiveSessionGenerating && !IsActiveSessionQueued)
            ShowVersionMessage(UiLanguage.Pick("已切换成片，草稿保持不变。", "Switched playback. Your draft is unchanged."));
        if (preview != null)
            await TryOpenVersionAsync(preview, session.Id);
    }

    private string WorkflowFile(VideoModelProfile profile)
    {
        var root = _projectRoot ?? throw new InvalidOperationException(UiLanguage.Pick("尚未设置视频工作区。", "No video workspace configured."));
        return new VideoModelProfileCatalogStore(root, Path.Combine(root, "runtime", "video-model-profiles.json"))
            .ResolveWorkflowPath(profile.WorkflowPath);
    }

    private bool StillSelected(VideoSession session, VideoClipVersion version)
        => IsViewingSession(session.Id) && session.SelectedVersion == version;

    private async void ReuseVideoVersionButton_Click(object sender, RoutedEventArgs e)
        => await ReuseSelectedVersionAsync();

    private async Task ReuseSelectedVersionAsync(string? revision = null)
    {
        if (_checkingVersion || IsActiveSessionGenerating || IsActiveSessionQueued) return;
        var session = _sessions.Active;
        if (session.SelectedVersion is not { } version) return;
        var priorText = ComposerText;
        _checkingVersion = true;
        RefreshVersionActions();
        try
        {
            ShowVersionMessage(UiLanguage.Pick("正在核对这一版的素材…", "Checking the original inputs…"));
            if (version.Edit is null && version.Request?.Origin is null && version.Request?.ApiReceipt == null)
            {
                using var held = File.OpenRead(version.OutputPath);
                var recovered = await VideoLegacyTake.RecoverAsync(CurrentProfile, session.Id, version.OutputPath,
                    [_firstFramePath, _lastFramePath, .. _referenceImagePaths]);
                var hash = recovered is null ? null : await VideoVersionFiles.DigestAsync(version.OutputPath);
                if (!StillSelected(session, version)) return;
                if (recovered is not null && hash is not null)
                    version = session.AttachRecoveredRequest(version.Id, hash, recovered) ?? version;
            }
            if (session.OriginalFilm(version)?.Recipe is { } filmRecipe)
            {
                if (CurrentProfile.Id != filmRecipe.ProfileId)
                {
                    ShowVersionMessage(UiLanguage.Pick("请先切回这部影片的原模型。","Switch to the film's original model first."));
                    return;
                }
                var currentInputs = await VideoVersionFiles.InputsAsync(filmRecipe.Media);
                if (filmRecipe.Editor.Storyboard is { } board)
                    await CheckBoardInputsAsync(board.Shots.Select(s=>s.OpeningFrame),currentInputs);
                if (_detaching || !StillSelected(session,version) || IsActiveSessionGenerating || IsActiveSessionQueued
                    || CurrentProfile.Id != filmRecipe.ProfileId || priorText != ComposerText) return;
                if (VideoVersionFiles.ChangedInput(filmRecipe.MediaHashes,currentInputs) is { } file)
                {
                    ShowVersionMessage(InputReplaced(file));
                    return;
                }
                if (currentInputs.Count != filmRecipe.MediaHashes.Count)
                {
                    ShowVersionMessage(UiLanguage.Pick("整片原素材不完整，已保留草稿。","Original media incomplete. Draft kept."));
                    return;
                }
                FlushActiveDraft();
                if (!session.ReuseFilm(version.Id, revision, out var filmUnchanged, CurrentPhrases()))
                {
                    ShowVersionMessage(UiLanguage.Pick("整片原参数不完整，已保留草稿。","Film settings incomplete. Draft kept."));
                    return;
                }
                if (filmUnchanged)
                {
                    ShowVersionMessage(UiLanguage.Pick("草稿已沿用整片稿，可直接修改。","The draft already uses this script."));
                    return;
                }
                MarkChoice(session,version,revision == null ? "used" : "revised");
                await ApplySessionToUiAsync(session,preservePreview:true);
                if (!StillSelected(session,version)) return;
                FlushActiveDraft();
                RefreshVersionActions();
                RefreshShotPreview();
                var revisedWorkflow = filmRecipe.WorkflowSha256 is { } previous &&
                    !string.Equals(previous,VideoGenerationCheckpointStore.ComputeWorkflowSha256(WorkflowFile(CurrentProfile)),
                        StringComparison.OrdinalIgnoreCase);
                ShowVersionMessage(revisedWorkflow
                    ? UiLanguage.Pick("已取回整片稿。工作流有变化，生成前请核对。","Restored the full script. Check the changed workflow.")
                    : UiLanguage.Pick("已沿用整片创作稿。单镜重拍和追加的后期保留在原版本里。","Full script restored. Retakes and subsequent edits are kept in their versions."));
                VideoPromptInput.Focus(FocusState.Programmatic);
                return;
            }
            var generated = session.GenerationFor(version);
            if (generated?.Request is not { } request || (request.ApiOrigin?.MediaHashes ?? request.Origin?.MediaHashes) is not { } expected)
            {
                ShowVersionMessage(UiLanguage.Pick("旧成片的参数或原图无法核对。可重新选择原图后再试，草稿已保留。",
                    "The clip settings or frames could not be verified. Select the original frames to retry. Draft kept."));
                return;
            }
            var origin = request.Origin;
            if (origin != null && CurrentProfile.Id != origin.ProfileId)
            {
                ShowVersionMessage(UiLanguage.IsEnglish ? $"Choose the original profile {origin.ProfileId} before reusing."
                    : $"请先切回原视频模型 {origin.ProfileId} 再沿用。");
                return;
            }
            if (request.ApiOrigin?.ScopeId is { } oldScope && session.ApiScopeId != oldScope)
            {
                ShowVersionMessage(UiLanguage.Pick("请先切回原云端连接，再沿用这一版。", "Select the original cloud connection before reusing this take."));
                return;
            }
            var hashes = await VideoVersionFiles.InputsAsync(request.Media);
            if (_detaching || !StillSelected(session, version) || IsActiveSessionGenerating || IsActiveSessionQueued
                || priorText != ComposerText) return;
            if (VideoVersionFiles.ChangedInput(expected, hashes) is { } changed)
            {
                ShowVersionMessage(InputReplaced(changed));
                return;
            }
            var workflowChanged = origin?.WorkflowSha256 is { Length: > 0 } recorded
                && !string.Equals(recorded, VideoGenerationCheckpointStore.ComputeWorkflowSha256(WorkflowFile(CurrentProfile)),
                    StringComparison.OrdinalIgnoreCase);
            FlushActiveDraft();
            var cloudOrigin = request.ApiOrigin;
            if (!session.ReuseVersion(generated.Id, revision, out var unchanged, CurrentPhrases()))
            {
                ShowVersionMessage(UiLanguage.Pick("这版的参数不完整，已保留草稿。", "Some settings are missing. Draft kept."));
                return;
            }
            if (cloudOrigin?.ScopeId is { } scope && !_apiVideoOptions.ContainsKey((session.Id, scope)))
                _apiVideoOptions[(session.Id, scope)] = new(session.Id, scope, null, null, null, null, cloudOrigin.AdaptiveRatio, cloudOrigin.SmartDuration);
            var currentCloud = cloudOrigin?.ScopeId is { } targetScope ? _apiVideoOptions.GetValueOrDefault((session.Id, targetScope)) : null;
            var missingCloudReferences = cloudOrigin?.HadVideoReference == true && currentCloud?.Url == null ||
                cloudOrigin?.HadAudioReference == true && currentCloud?.AudioUrl == null;
            if (unchanged)
            {
                ShowVersionMessage(missingCloudReferences
                    ? UiLanguage.Pick("草稿已沿用这一版；公开视频或音频链接未保存，生成前请核对并重新填写。", "This draft already uses the take; public reference URLs were not saved. Check and enter them again before generating.")
                    : UiLanguage.Pick("草稿已沿用这一版，可以直接修改。", "The draft already uses this version. Edit it directly."));
                return;
            }
            MarkChoice(session,version,revision == null ? "used" : "revised");
            await ApplySessionToUiAsync(session, preservePreview: true);
            if (!StillSelected(session, version)) return;
            // A customized template may have changed since generation. In that case preserve the
            // recorded instruction rather than silently rebuilding it from today's defaults.
            var exact = request.Prompt.ReplaceLineEndings("\n").Trim();
            if (revision is null && AssembleShot().Trim() != exact)
            {
                if (HasAppliedTemplate)
                {
                    _assembledOverride = request.Prompt;
                    UpdateAppliedTemplateUi();
                }
                else VideoPromptInput.Text = request.Prompt;
            }
            FlushActiveDraft();
            RefreshVersionActions();
            RefreshShotPreview();
            var index = session.Versions.ToList().FindIndex(v => v.Id == generated.Id);
            var note = revision is not null ? UiLanguage.Pick("已更新拍摄要求。重拍会重新生成画面，请核对后点生成。", "Shot updated. Review the new draft before generating.")
                : request.ApiReceipt != null && missingCloudReferences
                    ? UiLanguage.Pick("已沿用原指令；公开视频或音频链接未保存，生成前请重新填写。", "Prompt restored; public video or audio URLs were not saved. Enter them again before generating.")
                : request.ApiReceipt != null ? UiLanguage.Pick("已沿用原指令和已保存素材，生成前请核对模型与云端选项。", "Prompt and saved media restored. Review the model and cloud options before generating.")
                : origin?.Recovered == true ? UiLanguage.Pick("已从原片读取指令，请核对后再生成。", "Recovered the embedded prompt. Review it before generating.")
                : workflowChanged ? UiLanguage.Pick("工作流有变化，请核对拍摄要求。", "The workflow changed. Check the shot plan.")
                : UiLanguage.Pick("只改需要调整的地方，再点「生成视频」。", "Edit what you want, then choose Generate.");
            ShowVersionMessage(UiLanguage.IsEnglish ? $"{TakeLabel(index + 1)} copied to draft. {note}"
                : $"已沿用{TakeLabel(index + 1)}，{note}");
            (HasAppliedTemplate ? ExtraActionBox : VideoPromptInput).Focus(FocusState.Programmatic);
        }
        catch (Exception error) when (error is IOException or InvalidDataException or UnauthorizedAccessException or InvalidOperationException)
        {
            if (StillSelected(session, version))
                ShowVersionMessage(UiLanguage.Pick("未能沿用，请检查原素材和工作流。", "Cannot reuse. Check the original media and workflow.") + " " + error.Message);
        }
        finally
        {
            _checkingVersion = false;
            RefreshVersionActions();
        }
    }

    private async void RestoreVideoDraftButton_Click(object sender, RoutedEventArgs e)
    {
        if (_checkingVersion || IsActiveSessionGenerating || IsActiveSessionQueued) return;
        var session = _sessions.Active;
        FlushActiveDraft();
        if (!session.RestoreDraft()) return;
        await ApplySessionToUiAsync(session, preservePreview: true);
        if (!IsViewingSession(session.Id)) return;
        FlushActiveDraft();
        RefreshVersionActions();
        var count = session.SwitchableDraftCount;
        ShowVersionMessage(count > 2
            ? UiLanguage.Pick($"共 {count} 份草稿。再点「{RestoreVideoDraftButton.Content}」可逐份切换。",
                $"{count} drafts available. Choose {RestoreVideoDraftButton.Content} again to cycle through them.")
            : UiLanguage.Pick("已换回上一份草稿。再次点击可切回。", "Previous draft restored. Choose again to switch back."));
    }

    private static string InputReplaced(string path) => UiLanguage.IsEnglish
        ? $"{Path.GetFileName(path)} has changed. Restore the original, or choose the new file under a different name."
        : $"{Path.GetFileName(path)} 的内容已变。请找回原素材，或将新素材另存后重新选择。";

    private static string InvalidOutput => UiLanguage.Pick("无法读取视频。请确认文件完整且包含可播放的画面。", "Cannot read this video. Check that it contains playable frames.");

    // A picker accepting a path, a nonempty file or an audio stream alone is not evidence of a clip.
    private static async Task<string> CheckOutputAsync(string path)
    {
        try
        {
            using var held = File.OpenRead(path);
            if (held.Length == 0) throw new InvalidDataException(InvalidOutput);
            var file = await StorageFile.GetFileFromPathAsync(path);
            var clip = await MediaClip.CreateFromFileAsync(file);
            var props = clip.GetVideoEncodingProperties();
            if (clip.OriginalDuration <= TimeSpan.Zero || props.Width == 0 || props.Height == 0)
                throw new InvalidDataException(InvalidOutput);
            var composition = new MediaComposition();
            composition.Clips.Add(clip);
            using var frame = await composition.GetThumbnailAsync(clip.OriginalDuration / 2, 96, 0, VideoFramePrecision.NearestFrame);
            if (frame.Size == 0) throw new InvalidDataException(InvalidOutput);
            return await VideoVersionFiles.DigestAsync(path);
        }
        catch (Exception error) when (error is not OperationCanceledException)
        {
            throw new InvalidDataException(InvalidOutput, error);
        }
    }

    private async Task TryOpenVersionAsync(string path, string sessionId)
    {
        if (_detaching || !IsViewingSession(sessionId)) return;
        var serial = ++_previewLoadVersion;
        bool Current() => !_detaching && _previewLoadVersion == serial && IsViewingSession(sessionId);
        _openingPreview = true;
        try
        {
            if (WatchingClip && !HasClip)
            {
                UpdateVideoIntroductionVisibility();
                ApplyVideoStudioLayout();
                UpdateVideoWorkspaceChrome();
            }
            if (_sessions.Active.SelectedVersion?.OutputSha256 is { } expected)
            {
                var digest = await VideoVersionFiles.DigestAsync(path);
                if (!Current()) return;
                if (!string.Equals(digest, expected, StringComparison.OrdinalIgnoreCase))
                {
                    VideoResultDetailText.Text = UiLanguage.Pick("原文件已被替换", "File replaced");
                    ShowVersionMessage(UiLanguage.Pick("成片与原记录不符，已停止预览。请找回原文件。", "The file no longer matches the saved version. Restore the original to preview."));
                    return;
                }
            }
            await LoadVideoPreviewAsync(path, sessionId, serial);
        }
        catch (Exception)
        {
            if (!Current() || !string.Equals(path, SessionOutputPath, StringComparison.Ordinal)) return;
            VideoResultDetailText.Text = UiLanguage.Pick("成片预览失败", "Preview unavailable");
            ShowVersionMessage(UiLanguage.Pick("成片预览失败。可打开所在位置检查原文件。", "Could not preview this clip. Check the file in its folder."));
        }
        finally
        {
            if (Current())
            {
                _openingPreview = false;
                if (!HasClip)
                {
                    UpdateVideoIntroductionVisibility();
                    ApplyVideoStudioLayout();
                    UpdateVideoWorkspaceChrome();
                }
            }
        }
    }

    private async Task<VideoQueuedJob?> PrepareTakeAsync(string prompt, VideoGenerationSettings settings,
        VideoMediaInputs media, bool resume)
    {
        if (_preparingTake || _clipOperation is not null) return null;
        FlushActiveDraft();
        var session = _sessions.Active;
        var source = session.Versions.FirstOrDefault(v => v.Id == session.DraftSourceId);
        var continuation = resume ? null : session.DraftContinuation;
        if (continuation is not null && (session.TransferredImages?.FirstFrame is null || media.Mode != VideoConditioningMode.FirstFrame
            || !string.Equals(continuation.FramePath, media.FirstFramePath, StringComparison.OrdinalIgnoreCase)))
        {
            source = null;
            continuation = null;
        }
        var editor = resume ? new VideoDraftText(prompt) : session.EditorText();
        var profile = CurrentProfile;
        _preparingTake = true;
        StartVideoButton.IsEnabled = false;
        try
        {
            var workflow = VideoGenerationCheckpointStore.ComputeWorkflowSha256(WorkflowFile(profile));
            if (!resume && continuation is null && source?.Request is { Origin: { } original } saved)
            {
                if (original.ProfileId != profile.Id)
                {
                    ShowVersionMessage(UiLanguage.Pick("沿用的成片使用了其他模型，请先切回原模型。", "Switch back to the original model to reuse this version."));
                    return null;
                }
                settings = settings with { OutputFormat = saved.Settings.OutputFormat, VideoCodec = saved.Settings.VideoCodec };
                if (media.Mode == saved.Media.Mode)
                    media = media with { RefImageSize = saved.Media.RefImageSize };
            }
            if (media.Mode != VideoConditioningMode.Text && !IsActiveSessionGenerating)
                ShowVersionMessage(UiLanguage.Pick("正在核对素材…", "Checking media…"));
            var (hashes, changedImage) = await session.DraftInputsAsync(media);
            if (_detaching || !IsViewingSession(session.Id) || CurrentProfile.Id != profile.Id) return null;
            if (changedImage != null)
            {
                ShowVersionMessage(InputReplaced(changedImage));
                return null;
            }
            if (continuation is not null && (!hashes.TryGetValue(continuation.FramePath, out var expected)
                || !string.Equals(expected, continuation.Sha256, StringComparison.OrdinalIgnoreCase)))
            {
                ShowVersionMessage(InputReplaced(continuation.FramePath));
                return null;
            }
            if (source?.Request?.Origin is { } basis && VideoVersionFiles.ChangedInput(basis.MediaHashes, hashes) is { } changed)
            {
                ShowVersionMessage(InputReplaced(changed));
                return null;
            }
            if (source != null && session.OriginalFilm(source)?.Recipe is { } originalFilm
                && VideoVersionFiles.ChangedInput(originalFilm.MediaHashes,hashes) is { } modified)
            {
                ShowVersionMessage(InputReplaced(modified));
                return null;
            }
            return new VideoQueuedJob(session.Id, prompt, settings, media, resume)
            {
                Origin = new(editor, resume ? null : source?.Id, profile.Id, workflow, hashes, Continuation: continuation),
            };
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or InvalidOperationException)
        {
            if (IsViewingSession(session.Id))
                ShowVersionMessage(UiLanguage.Pick("请检查素材和视频工作流。", "Check the input files and workflow.") + " " + error.Message);
            return null;
        }
        finally
        {
            _preparingTake = false;
            StartVideoButton.IsEnabled = true;
        }
    }

    private VideoGenerationRequest TakeRequest(string prompt, VideoGenerationSettings settings, VideoMediaInputs media)
        => new(prompt, settings, media) { ExpectedMediaHashes = _runningRequest?.Origin?.MediaHashes };

    private void SaveSubmittedTake(long seed, System.Text.Json.Nodes.JsonObject graph)
    {
        if (_runningRequest is not { } job) return;
        var origin = job.Origin;
        _runningRequest = job with
        {
            Settings = job.Settings with { RandomSeed = false, Seed = seed },
            Origin = origin is null ? null : origin with
            {
                GraphSha256 = H3CheckpointWorkflowBuilder.ComputeEffectiveWorkflowSha256(graph, origin.ProfileId, job.Media)
            },
        };
        _submitting = true;
        PersistRuntime(clearPromptId: true);
    }
}
