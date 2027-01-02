using QwenLocalChat.Core;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Windows.Graphics.Imaging;
using Windows.Storage.Streams;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private ChatApiStore? _apiCatalog;
    private bool _apiTracking;
    // Deliberately process-only: a public URL may contain a temporary signature.
    private sealed record ApiVideoOptions(string Owner, string Scope, string? Url, int? Seconds,
        string? AudioUrl, int? AudioSeconds, bool Adaptive, bool SmartDuration);
    private readonly Dictionary<(string Owner, string Scope), ApiVideoOptions> _apiVideoOptions = [];
    private bool IsApiVideoDraft => _sessions.Sessions.Count > 0 && ActiveSession.ApiScopeId != null;

    private string DraftFrameLabel(int width, int height)
    {
        if (!IsApiVideoDraft || width < 1 || height < 1) return $"{width} × {height}";
        var frame = VideoApiPlan.Frame(width, height);
        return $"{frame.Resolution}  {frame.Ratio}";
    }

    private void UpdateApiParameterLabels()
    {
        var remote = IsApiVideoDraft;
        ApiReferenceVideoButton.Visibility = remote ? Visibility.Visible : Visibility.Collapsed;
        ApiReferenceVideoButton.Content = Pick("设置本次公开视频参考…", "Set public video reference for this request…");
        if (remote) CloseLoraEditor(focus: false);
        VideoJobStepsBox.IsEnabled = !remote;
        var random = VideoJobRandomSeedToggle.IsOn;
        VideoJobSeedBox.Header = UiLanguage.VideoSeedLabel(random);
        AutomationProperties.SetName(VideoJobSeedBox, random
            ? Pick("视频固定种子（未使用）", "Fixed seed (not used)") : Pick("视频固定种子", "Fixed seed"));
        VideoJobWidthBox.Header = remote ? Pick("参考宽度", "Width hint") : Pick("宽度", "Width");
        VideoJobHeightBox.Header = remote ? Pick("参考高度", "Height hint") : Pick("高度", "Height");
        AutomationProperties.SetName(VideoJobWidthBox,
            remote ? Pick("视频参考宽度", "Reference video width") : Pick("视频宽度", "Video width"));
        AutomationProperties.SetName(VideoJobHeightBox,
            remote ? Pick("视频参考高度", "Reference video height") : Pick("视频高度", "Video height"));
        ParameterPageHint.Text = remote
            ? Pick("按参考宽高匹配云端档位和比例。步数和 LoRA 仅本机使用。",
                   "Size hints select a resolution and aspect ratio. Steps and LoRA are local only.")
            : Pick("更改随当前草稿保留", "Changes stay with the current draft");
        UpdateExtremeRealismLoraUi();
    }
    private static string LocalVideoOperation => Pick(
        "分镜合成、补拍和本机断点需要原模型。请切回本机，或另起单镜头稿使用 API。",
        "Films, retakes and local checkpoints need the original model. Switch to local or use a single-shot API draft.");
    private static string ApiHistoryWarning => Pick(
        "视频历史未保存。请检查存储位置，先到服务商核对已有任务。", "Video history was not saved. Check storage and any existing provider tasks.");

    internal void SetApiScope(string? scope)
    {
        if (_sessionStore == null || ActiveSession.ApiPending != null || HasPendingWork || _preparingTake)
            throw new InvalidOperationException(Pick("视频任务尚未结束。","A video task is still active."));
        var owner = ActiveSession;
        CaptureIntoSession(owner);
        var previous = (owner.ApiScopeId, owner.JobOverrides, owner.InactiveParameters);
        if ((owner.ApiScopeId == null) != (scope == null))
        {
            var next = owner.InactiveParameters is { } saved ? saved.Values : owner.JobOverrides;
            owner.InactiveParameters = new(owner.JobOverrides);
            owner.JobOverrides = RestoreTargetParameters(next, scope != null);
        }
        owner.ApiScopeId = scope;
        if (!SaveCurrentHistory())
        {
            (owner.ApiScopeId, owner.JobOverrides, owner.InactiveParameters) = previous;
            throw new IOException(ApiHistoryWarning);
        }
        RefreshPresetSummary();
        SessionsChanged?.Invoke(this,EventArgs.Empty);
        RefreshShotPreview();
        RefreshResumeUi();
    }

    private VideoGenerationOverrides? RestoreTargetParameters(VideoGenerationOverrides? saved, bool remote)
    {
        // A legacy API draft or a changed local profile can carry an unsupported
        // frame. Fall back by field, before NumberBox clamps and hides the mismatch.
        var limits = ParameterLimits(CurrentProfile.Capabilities, remote);
        var defaults = CurrentSettings;
        var values = saved ?? new VideoGenerationOverrides();
        var applied = values.ApplyTo(defaults);
        if (limits.Validate(applied).Count == 0) return saved;
        if (limits.Validate(defaults with { Width = applied.Width, Height = applied.Height,
            DurationSeconds = limits.MinimumDurationSeconds }).Count != 0)
            values = values with { Width = null, Height = null };
        if (applied.DurationSeconds < limits.MinimumDurationSeconds || applied.DurationSeconds > limits.MaximumDurationSeconds)
            values = values with { DurationSeconds = remote
                ? Math.Clamp(defaults.DurationSeconds, limits.MinimumDurationSeconds, limits.MaximumDurationSeconds) : null };
        if (applied.Steps < limits.MinimumSteps || applied.Steps > limits.MaximumSteps)
            values = values with { Steps = null };
        return values;
    }

    private static string ApiPendingNotice(VideoApiPending pending)
    {
        var identity = pending.TaskId is { } id
            ? Pick($"原任务 {id}  查询只取回结果，不重新提交。", $"Task {id}  Checking it does not submit again.")
            : Pick("未收到有效的任务编号。请先向服务商核对是否已提交，避免重复付费。",
                "No task ID was received. Check with the provider before sending again to avoid duplicate charges.");
        var submitted = pending.SubmittedAt is { } s ? s.ToLocalTime().ToString("g") : Pick("未知", "unknown");
        var checkedAt = pending.LastCheckedAt is { } c ? c.ToLocalTime().ToString("g") : Pick("未知", "unknown");
        var taskExpiry = pending.SubmittedAt is { } start && start <= DateTimeOffset.MaxValue.AddHours(-24)
            ? start.AddHours(24).ToLocalTime().ToString("g") : Pick("未知", "unknown");
        return identity + "\n" + Pick($"本机准备提交时间：{submitted}；上次尝试查询：{checkedAt}。按本机时间粗估任务编号约 {taskExpiry} 到期，以服务商为准。结果链接自成功后另计 24 小时，具体到期时间未知。尚未保存成片。",
            $"Local submission preparation: {submitted}; last query attempt: {checkedAt}. Estimated task ID expiry based on local time: {taskExpiry}; check the provider. The result link has a separate 24-hour lifetime after success; its expiry is unknown. The clip is not saved yet.");
    }

    internal async Task OfferEndTrackingAsync()
    {
        var owner = ActiveSession;
        if (owner.ApiPending is not { } pending) return;
        if (IsRunning(owner.Id) || _preparingTake)
        {
            ShowVersionMessage(Pick("请先停止等待，再管理任务。", "Stop waiting before managing the task."));
            return;
        }
        var task = pending.TaskId is { } id ? Pick($"任务编号  {id}", $"Task ID  {id}")
            : Pick("未收到有效的任务编号。", "No valid task ID was received.");
        var detail = $"{pending.Target.ServiceName}  {pending.Target.Model}\n{pending.Target.Endpoint.Authority}\n{task}\n" + Pick(
                "结束跟踪会移除本机查询入口，无法取消远端任务或计费。请先到服务商核对并保存需要的结果。",
                "Ending tracking removes this lookup. It cannot cancel a remote task or its charges. Save needed results with your provider first.");
        if (!await WorkspaceConfirmation.AskAsync(this,"VideoApiForget",Pick("结束跟踪视频任务？","End video task tracking?"),
            detail, Pick("结束跟踪","End tracking")) || _detaching || ActiveSession != owner ||
            owner.ApiPending != pending || IsRunning(owner.Id)) return;
        owner.ApiPending = null;
        if (!SaveCurrentHistory())
        {
            owner.ApiPending = pending;
            ShowVersionMessage(ApiHistoryWarning);
            return;
        }
        ShowVersionMessage(Pick("已结束跟踪。远端任务请向服务商核对。","Tracking ended. Check remote status with the provider."));
        RefreshShotPreview();
        SessionsChanged?.Invoke(this,EventArgs.Empty);
    }

    private async Task UseVideoApiAsync(bool reviewedCamera = false)
    {
        if (HasPendingWork || _restoreQueued || _apiTracking)
        {
            ShowVersionMessage(Pick("请等当前视频任务结束后再使用 API。", "Wait for current video jobs to finish before using the API."));
            return;
        }
        var owner = ActiveSession;
        if (owner.ApiPending is { TaskId: null }) { await OfferEndTrackingAsync(); return; }
        try
        {
            if (_sessionStore == null || _apiCatalog == null || _sessionStore.HistoryReadPending)
                throw new IOException(ApiHistoryWarning);
            _preparingTake = true;
            StartVideoButton.IsEnabled = false;
            var pending = owner.ApiPending;
            var reference = owner.ApiScopeId is { } apiScope ? _apiVideoOptions.GetValueOrDefault((owner.Id, apiScope)) : null;
            List<byte[]> images = [];
            if (pending == null)
            {
                var target = _apiCatalog.Require(owner.ApiScopeId!);
                var shot = DescribeShot();
                if (shot.Story is { Scenes.Length: > 1 } || _storyboardDraft?.Shots.Any(s => s.OpeningFrame != null) == true
                    || owner.PendingFilm != null) { ShowVersionMessage(LocalVideoOperation); return; }
                if (string.IsNullOrWhiteSpace(shot.Prompt))
                {
                    ShowVersionMessage(Pick("请输入视频提示词。","Enter a video prompt."));
                    return;
                }
                if (shot.CameraConflict && !reviewedCamera) { OpenVideoPromptEditor(); return; }
                if (!shot.CameraConflict && shot.Warning.Length > 0) { ShowVersionMessage(shot.Warning); return; }
                FlushActiveDraft();
                var settings = ReadJobOverrides().ApplyTo(CurrentSettings);
                var media = ReadMediaInputs().ActiveInputs();
                var basisPlan = VideoApiPlan.For(settings, shot.Prompt);
                var plan = basisPlan with { Ratio = reference?.Adaptive == true ? "adaptive" : basisPlan.Ratio,
                    Duration = reference?.SmartDuration == true ? -1 : basisPlan.Duration };
                var selected = VideoApiPlan.ActivePictures(media);
                if (reference != null && ((reference.Url != null || reference.AudioUrl != null) && (media.Mode != VideoConditioningMode.Text || selected.Count != 0) ||
                    reference.Seconds != null && plan.Duration != -1 && reference.Seconds + plan.Duration > 30 ||
                    target.Model is not ("wan3.0-video" or "wan3.0-video-prime")))
                    throw new InvalidOperationException(Pick("公开视频参考只用于文字模式，原片与生成时长合计不能超过 30 秒。",
                        "A public video reference requires text mode and input plus output duration of at most 30 seconds."));
                var (hashes, changed) = await owner.DraftInputsAsync(media);
                if (changed != null) throw new IOException(InputReplaced(changed));
                var basis = owner.Versions.FirstOrDefault(v => v.Id == owner.DraftSourceId)?.Request?.Origin;
                if (basis != null && VideoVersionFiles.ChangedInput(basis.MediaHashes, hashes) is { } other)
                    throw new IOException(InputReplaced(other));
                if (owner.DraftContinuation is { } continuation && media.Mode == VideoConditioningMode.FirstFrame
                    && media.FirstFramePath == continuation.FramePath &&
                    !string.Equals(continuation.Sha256,hashes[continuation.FramePath],StringComparison.OrdinalIgnoreCase))
                    throw new IOException(InputReplaced(continuation.FramePath));
                if (_detaching || ActiveSession != owner) return;
                var label = $"{target.ServiceName}  {target.Model}  {target.Endpoint.Authority}";
                var durationLabel = plan.Duration == -1 ? Pick("智能时长", "Smart duration") : $"{plan.Duration} s";
                var summary = $"{plan.Resolution}  {plan.Ratio}  {durationLabel}  " +
                    (plan.Audio ? Pick("有声","Sound") : Pick("无声","Silent"));
                var seed = plan.Seed < 0 ? Pick("随机种子", "Random seed") : Pick($"固定种子 {plan.Seed}", $"Seed {plan.Seed}");
                var details = $"{label}\n{target.Endpoint.AbsoluteUri}\n\n{summary}  {seed}\n" + Pick(
                    "按上面的档位和比例提交一次，可能收费。本机工作流、步数和 LoRA 不会发送。停止等待不会取消远端生成。",
                    "One potentially billable request with the settings above. Local workflows, steps and LoRA stay local. Stopping does not cancel remote generation.");
                if (selected.Count > 0)
                    details += "\n" + Pick("图片以 JPEG 副本发送，透明处铺白，原图保留。",
                        "Images are sent as JPEG copies with white behind transparency. Originals are kept.");
                foreach (var (type,path) in selected) details += $"\n{type}  {Path.GetFileName(path)}";
                if (reference?.Url is { } videoUrl) details += "\n" + Pick($"本次发送公开视频参考：{new Uri(videoUrl).Host}，原片 {reference.Seconds} 秒。链接不保存。",
                    $"Public video reference: {new Uri(videoUrl).Host}, source {reference.Seconds} seconds. The URL is not saved.");
                if (reference?.AudioUrl is { } audioUrl) details += "\n" + Pick($"本次发送公开音频参考：{new Uri(audioUrl).Host}，{reference.AudioSeconds} 秒。链接不保存。",
                    $"Public audio reference: {new Uri(audioUrl).Host}, {reference.AudioSeconds} seconds. The URL is not saved.");
                details += "\n\n" + shot.Prompt;
                if (!await WorkspaceConfirmation.AskAsync(this, "VideoApiSend",Pick("发送给视频服务？","Send to video service?"),
                    details,Pick("发送并生成","Send and generate"))) return;
                var remaining = 45_000_000;
                foreach (var (_,path) in selected)
                {
                    var file = await ReadApiPictureAsync(path,hashes[path]);
                    remaining -= file.Length;
                    if (remaining < 0) throw new InvalidDataException();
                    images.Add(file);
                }
                if (_detaching || ActiveSession != owner || owner.ApiScopeId != target.ScopeId || HasPendingWork ||
                    owner.ApiPending != null || DescribeShot().Prompt != shot.Prompt ||
                    reference != _apiVideoOptions.GetValueOrDefault((owner.Id, target.ScopeId)) ||
                    !selected.SequenceEqual(VideoApiPlan.ActivePictures(ReadMediaInputs())) ||
                    VideoApiPlan.For(ReadJobOverrides().ApplyTo(CurrentSettings),shot.Prompt) != basisPlan)
                    throw new InvalidOperationException(Pick("稿件已变，请重新确认。","Draft changed. Review again."));
                _ = _apiCatalog.Open(target);
                pending = new(target, new VideoQueuedJob(owner.Id, shot.Prompt, settings, media)
                    { ApiReceipt = $"API  {label}  {summary}", ApiOrigin = new(owner.EditorText(), hashes)
                        { ScopeId = target.ScopeId, AdaptiveRatio = reference?.Adaptive == true,
                          SmartDuration = reference?.SmartDuration == true, HadVideoReference = reference?.Url != null,
                          HadAudioReference = reference?.AudioUrl != null } }, plan)
                    { SubmittedAt = DateTimeOffset.UtcNow };
                owner.ApiPending = pending;
                if (!SaveCurrentHistory())
                {
                    owner.ApiPending = null;
                    throw new IOException(ApiHistoryWarning);
                }
                _promptHistory.Record(shot.Prompt);
            }
            if (pending.Request.SessionId != owner.Id || owner.ApiScopeId != pending.Target.ScopeId)
                throw new InvalidOperationException(Pick("任务与连接不匹配，请核对。","The task and connection do not match."));
            _preparingTake = false;
            await TrackApiVideoAsync(owner,pending,images,reference);
        }
        catch (InvalidDataException)
        {
            if (ActiveSession == owner) ShowVersionMessage(Pick(
                "API 支持单镜头文字、首帧、首尾帧或最多 10 张参考图。每边 240–8000 像素，长宽比不超过 8，每图不超过 20 MB、合计 45 MB。请检查素材。",
                "Use text, first frame, first and last frames or up to 10 reference images. Each side must be 240–8000 px, aspect ≤ 8, up to 20 MB each and 45 MB total."));
        }
        catch (Exception error) { if (!_detaching && ActiveSession == owner) ShowVersionMessage(error.Message); }
        finally
        {
            _preparingTake = false;
            if (!_detaching) { RefreshGeneratingUi(); RefreshShotPreview(); }
        }
    }

    private static async Task<byte[]> ReadApiPictureAsync(string path, string expected)
    {
        using var held = File.OpenRead(path);
        if (held.Length > 20_000_000 || !string.Equals(await VideoVersionFiles.DigestAsync(path),expected,StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException();
        using var input = held.AsRandomAccessStream();
        var decoder = await BitmapDecoder.CreateAsync(input);
        uint w = decoder.PixelWidth, h = decoder.PixelHeight;
        if (w is < 240 or > 8000 || h is < 240 or > 8000 || Math.Max(w,h) > 8 * Math.Min(w,h)) throw new InvalidDataException();
        // The WinRT PNG encoder can produce RGBA even with AlphaMode.Ignore.
        // Composite the *visible* colors before encoding so an invisible pixel
        // cannot disclose its stored RGB to the provider.
        var pixels = await decoder.GetPixelDataAsync(BitmapPixelFormat.Bgra8, BitmapAlphaMode.Straight,
            new BitmapTransform(), ExifOrientationMode.RespectExifOrientation,
            ColorManagementMode.ColorManageToSRgb).AsTask().ConfigureAwait(false);
        var bytes = pixels.DetachPixelData();
        for (int i = 0; i < bytes.Length; i += 4)
        {
            var alpha = bytes[i + 3];
            if (alpha == 255) continue;
            for (int j = i; j < i + 3; j++)
                bytes[j] = (byte)((bytes[j] * alpha + 255 * (255 - alpha) + 127) / 255);
            bytes[i + 3] = 255;
        }
        using var stream = new InMemoryRandomAccessStream();
        var options = new BitmapPropertySet
        {
            ["ImageQuality"] = new BitmapTypedValue(0.96f, Windows.Foundation.PropertyType.Single)
        };
        var writer = await BitmapEncoder.CreateAsync(BitmapEncoder.JpegEncoderId, stream, options);
        writer.SetPixelData(BitmapPixelFormat.Bgra8, BitmapAlphaMode.Ignore, decoder.OrientedPixelWidth,
            decoder.OrientedPixelHeight, 96, 96, bytes);
        await writer.FlushAsync();
        if (stream.Size > 20_000_000) throw new InvalidDataException();
        stream.Seek(0);
        using var reader = stream.AsStreamForRead();
        var encoded = new byte[(int)stream.Size];
        await reader.ReadExactlyAsync(encoded);
        return encoded;
    }

    private async Task TrackApiVideoAsync(VideoSession owner, VideoApiPending pending, List<byte[]> images,
        ApiVideoOptions? reference)
    {
        _apiTracking = true;
        _runningSessionId = owner.Id;
        _runningRequest = null;
        _job = null;
        _lastProgressObservation = null;
        _elapsedOffset = TimeSpan.Zero;
        _elapsed.Restart();
        SetRunningVideoError(null);
        SetGenerating(true);
        RefreshShotPreview();
        var token = _jobCts!.Token;
        string? path = null;
        try
        {
            if (pending.TaskId == null)
            {
                SetRunningVideoStatus(Pick("正在提交视频，等待任务编号…","Sending video request and waiting for its ID…"));
                var id = await MediaApiClient.SubmitVideoAsync(_apiCatalog!.Open(pending.Target, owner.Id),pending,images,token,
                    reference?.Url, reference?.Seconds, reference?.AudioUrl, reference?.AudioSeconds);
                images.Clear();
                _apiVideoOptions.Remove((owner.Id, pending.Target.ScopeId));
                owner.ApiPending = pending = pending with { TaskId = id };
                if (!SaveCurrentHistory()) throw new IOException(ApiHistoryWarning);
                RefreshShotPreview();
            }
            var identity = "api-" + pending.Target.ScopeId + "-" + pending.TaskId;
            if (owner.Versions.Any(v => v.PromptId == identity))
                throw new InvalidOperationException(Pick("该编号已有成片，请核对后结束跟踪。","A clip already has this ID. Check it before ending tracking."));
            path = Path.Combine(StudioFolder(), $"api-{Guid.NewGuid():N}.mp4");
            while (true)
            {
                token.ThrowIfCancellationRequested();
                owner.ApiPending = pending = pending with { LastCheckedAt = DateTimeOffset.UtcNow };
                if (!SaveCurrentHistory()) throw new IOException(ApiHistoryWarning);
                var status = await MediaApiClient.PollVideoAsync(_apiCatalog!.Open(pending.Target, owner.Id),pending,path,token);
                if (status == VideoPollStatus.Completed) break;
                if (status is VideoPollStatus.Failed or VideoPollStatus.Expired)
                {
                    var message = status == VideoPollStatus.Expired
                        ? Pick("服务商已无法查询此任务。", "The provider can no longer retrieve this task.")
                        : Pick("远端任务未完成。","The remote task failed or was cancelled.");
                    throw new InvalidOperationException(message);
                }
                SetRunningVideoStatus(Pick($"云端生成中  {pending.TaskId}",$"Generating remotely  {pending.TaskId}"));
                await Task.Delay(TimeSpan.FromSeconds(5),token);
            }
            token.ThrowIfCancellationRequested();
            SetRunningVideoStatus(Pick("正在核对成片…","Checking the downloaded video…"));
            var digest = await CheckOutputAsync(path);
            token.ThrowIfCancellationRequested();
            if (_detaching || _sessions.Find(owner.Id) != owner || owner.ApiPending != pending) return;
            var clip = owner.RecordOutput(pending.Request, identity, path, digest);
            path = null;
            owner.ApiPending = null;
            var done = Pick("生成完成  ","Generation complete  ") + pending.Request.ApiReceipt;
            BindJobResult(owner.Id,clip.OutputPath,done,null,pending.Request.Prompt);
            if (IsViewingSession(owner.Id) && owner.SelectedVersionId == clip.Id)
            {
                ClearVideoPreview();
                UpdateVideoResultPresentation();
                ShowVersionMessage(_historyWritePending ? ApiHistoryWarning : done);
                await TryOpenVersionAsync(clip.OutputPath,owner.Id);
            }
        }
        catch (Exception error)
        {
            if (!_detaching && IsViewingSession(owner.Id))
            {
                var tracking = owner.ApiPending;
                var why = token.IsCancellationRequested ? Pick("已停止等待。","Stopped waiting. ")
                    : tracking is { TaskId: null } && error is InvalidDataException ? "" : error.Message + " ";
                ShowVersionMessage(why + (tracking == null ? "" : ApiPendingNotice(tracking)));
            }
        }
        finally
        {
            if (path != null) DiscardStudioTemp(path);
            _elapsed.Stop();
            _apiTracking = false;
            _runningSessionId = null;
            SetGenerating(false);
            if (!_detaching)
            {
                RefreshResumeUi();
                SessionsChanged?.Invoke(this,EventArgs.Empty);
                await StartNextQueuedAsync();
            }
        }
    }
}
