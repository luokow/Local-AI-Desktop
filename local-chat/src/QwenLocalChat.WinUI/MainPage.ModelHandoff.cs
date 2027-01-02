using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    [Flags]
    private enum Resident { None = 0, Chat = 1, Fill = 2, Video = 4, All = Chat | Fill | Video }
    private static readonly Resident[] Services = [Resident.Chat, Resident.Fill, Resident.Video];
    private readonly Dictionary<Resident, int> _modelLocks = [];
    private bool _handoffInProgress;
    private bool LocalImageRunning => _runningImage is { ApiScopeId: null };

    private Resident ServiceFor(QuickModelKind kind) => kind switch
    {
        QuickModelKind.Video => Resident.Video,
        QuickModelKind.HanhuaFill when !IsHanhuaFillSharedWithChat() => Resident.Fill,
        _ => Resident.Chat
    };

    private Resident ConflictsFor(Resident target) => target switch
    {
        Resident.Chat => Resident.Fill | ExclusiveVideo,
        Resident.Fill => Resident.Chat | ExclusiveVideo,
        Resident.Video => ExclusiveVideo == Resident.None ? Resident.None : Resident.Chat | Resident.Fill,
        _ => Resident.All
    };

    private Resident ExclusiveVideo => _shared.Settings.EnforceTextVideoModelExclusivity ? Resident.Video : Resident.None;

    private int? ServicePid(Resident service) => service switch
    {
        Resident.Chat => _shared.ModelManager?.OwnedProcessId,
        Resident.Fill => _shared.HanhuaFillManager?.OwnedProcessId,
        Resident.Video => VideoPanel?.OwnedProcessId,
        _ => null
    };

    private static string ServiceLabel(Resident service) => service switch
    {
        Resident.Chat => Pick("聊天", "chat"),
        Resident.Fill => Pick("填字", "fill"),
        _ => Pick("视频", "video")
    };

    private bool IsModelLocked(Resident service)
    {
        if (!_modelLocks.TryGetValue(service, out var pid)) return false;
        if (ServicePid(service) == pid) return true;
        _modelLocks.Remove(service);
        return false;
    }

    private Resident LockTarget()
    {
        var local = !ShowingChatApi && !IsCloudGameHanhua() &&
            (CurrentApiArea is not { } area || area != WorkspaceKind.Image && CurrentApiScope(area) == null);
        var current = local ? ServiceFor(CurrentModelKind) : Resident.None;
        if (ServicePid(current) != null) return current;
        // The page trying to use the GPU can unlock its blocker in place.
        return Services.FirstOrDefault(IsModelLocked);
    }

    private void RefreshModelLock()
    {
        if (WorkspaceModelLock == null || _disposed) return;
        var service = LockTarget();
        WorkspaceModelLock.Visibility = service == Resident.None ? Visibility.Collapsed : Visibility.Visible;
        if (service == Resident.None) return;
        var name = ServiceLabel(service);
        var locked = IsModelLocked(service);
        var label = locked ? Pick($"解锁{name}", $"Unlock {name}") : Pick("锁定", "Lock");
        var help = locked
            ? Pick($"{name}模型已锁定。解锁后，下次切换可自动释放空闲模型。", $"The {name} model is locked. Unlock to allow automatic release when idle.")
            : Pick($"锁定{name}模型，切换任务时保留。手动释放或退出后失效。", $"Keep the {name} model loaded across tasks until you release it or exit.");
        WorkspaceModelLock.Tag = (service, ServicePid(service), locked);
        WorkspaceModelLock.IsEnabled = !_handoffInProgress && !_shared.ApplyingSettings;
        ModelLockLabel.Text = label;
        ModelLockIcon.Glyph = locked ? "\uE72E" : "\uE785";
        ModelLockIcon.Foreground = (Brush)Application.Current.Resources[locked ? "AccentBrush" : "TextSecondaryBrush"];
        AutomationProperties.SetName(WorkspaceModelLock, locked ? label : Pick($"锁定{name}模型", $"Lock {name} model"));
        AutomationProperties.SetHelpText(WorkspaceModelLock, help);
        ToolTipService.SetToolTip(WorkspaceModelLock, help);
    }

    private void WorkspaceModelLock_Click(object sender, RoutedEventArgs e)
    {
        var service = LockTarget();
        var pid = ServicePid(service);
        var locked = IsModelLocked(service);
        if (!_disposed && !_handoffInProgress && !_shared.ApplyingSettings && pid.HasValue &&
            Equals(WorkspaceModelLock.Tag, (service, pid, locked)))
        {
            if (locked) _modelLocks.Remove(service);
            else _modelLocks[service] = pid.Value;
            if (locked && _homeModelWarning == CurrentModelKind &&
                HistoryOpenError.Text.Contains(LockedMessage(service), StringComparison.Ordinal))
                ClearHomeModelWarning(CurrentModelKind);
            if (locked && SelectedWorkspace == ChatModeItem && NoticeText.Text == LockedMessage(service))
                SetNotice("", MutedText);
            if (locked && ShowingImages && ImageStatus.Text == LockedMessage(service) && _images?.Active is { } active)
            {
                if (active.State == ImageState.Draft) ShowImageIdle();
                else SetImageStatus(ImageActivity(active).Text);
            }
        }
        RefreshModelLock();
    }

    private static string LockedMessage(Resident service)
    {
        var name = ServiceLabel(service);
        return Pick($"{name}模型已锁定。点模型旁的「解锁{name}」后重试。",
            $"The {name} model is locked. Select Unlock {name} beside the model, then retry.");
    }

    private string? ModelConflict(Resident release, bool preparingImage = false, bool forTranslation = false)
    {
        if (_handoffInProgress)
            return Pick("正在切换模型，请稍候。", "Switching models. Please wait.");
        if (!preparingImage && LocalImageRunning)
            return Pick("本机正在生图，请等它完成或取消后重试。", "Wait for local image generation to finish or cancel it first.");
        foreach (var service in Services)
            if ((release & service) != 0 && IsModelLocked(service)) return LockedMessage(service);
        if (!forTranslation && HanhuaPanel?.HasQueuedWork == true)
        {
            var fill = ServiceFor(QuickModelKind.HanhuaFill);
            if ((release & fill) != 0 && ServicePid(fill).HasValue)
                return Pick("汉化任务正在排队，请在任务结束后重试。", "Wait for queued translations to finish before switching.");
        }
        if ((release & Resident.Chat) != 0 &&
            (_shared.Generations.Values.Any(g => g.Submission.Api == null) || _shared.ChatQueue.Items.Any(t => t.Api == null)
             || _adviceCancellation != null || _subtitleCancellation != null || _shared.ChatModelState == ModelLifecycleState.Starting))
            return Pick("本机文本模型正在使用或有任务排队，请稍后重试。", "The local text model is busy or has queued work. Try again later.");
        if ((release & Resident.Video) != 0 &&
            (VideoPanel?.IsGenerating == true || VideoPanel?.HasPendingWork == true || _shared.VideoModelState == ModelLifecycleState.Starting))
            return Pick("视频任务正在生成、恢复或排队，请稍后重试。", "Video work is generating, restoring or queued. Try again later.");
        return null;
    }

    private string? ImageStartConflict()
    {
        if (_shared.ApplyingSettings || _shared.TextModelPageActionInFlight || _shared.VideoModelPageActionInFlight ||
            _shared.HanhuaFillModelState == ModelLifecycleState.Starting)
            return Pick("正在切换模型或保存设置，请稍后生成。", "Wait for the model or settings change to finish.");
        if (HanhuaPanel?.IsBusy == true || HanhuaPanel?.HasQueuedWork == true)
            return Pick("汉化任务正在运行或排队，请稍后生成。", "Wait for the current or queued translation to finish.");
        return ModelConflict(Resident.All, preparingImage: true);
    }

    private Task PrepareForLocalImageAsync(CancellationToken token)
    {
        if (ImageStartConflict() is { } error) throw new InvalidOperationException(error);
        return ReleaseIdleModelsAsync(Resident.All, token, prechecked: true);
    }

    private Task PrepareForLocalModelAsync(Resident target, CancellationToken token = default, bool forTranslation = false)
    {
        var release = ConflictsFor(target);
        if (ModelConflict(release, forTranslation: forTranslation) is { } error) throw new InvalidOperationException(error);
        return ReleaseIdleModelsAsync(release, token);
    }

    private async Task<List<(Resident Service, int Pid)>> InspectModelsAsync(Resident release, CancellationToken token, bool prechecked = false)
    {
        // Check every conflicting service before releasing any. The actual
        // stop checks the process and remote work again under its start gate.
        var owned = new List<(Resident Service, int Pid)>();
        foreach (var service in Services)
        {
            if ((release & service) == 0) continue;
            if (IsModelLocked(service)) throw new InvalidOperationException(LockedMessage(service));
            var name = ServiceLabel(service);
            var manager = service == Resident.Chat ? _shared.ModelManager : _shared.HanhuaFillManager;
            if (ServicePid(service) is not int pid)
            {
                var external = service == Resident.Video
                    ? VideoPanel?.HasLocalListener == true
                    : manager?.HasLocalListener == true && !OtherRoleOwnsPort(service);
                if (external)
                    throw new InvalidOperationException(Pick($"{name}服务由其他程序管理，请先在原程序中释放。",
                        $"Release the {name} service in the app that started it."));
                continue;
            }
            owned.Add((service, pid));
        }

        if (prechecked && owned.Count == 1) return owned;
        foreach (var (service, _) in owned)
        {
            if (service == Resident.Video)
            {
                if (!await VideoPanel!.CanReleaseOwnedModelAsync(token)) throw VideoStillBusy();
            }
            else
            {
                var manager = service == Resident.Chat ? _shared.ModelManager! : _shared.HanhuaFillManager!;
                if (await manager.HasBusySlotsAsync(token))
                    throw new InvalidOperationException(service == Resident.Chat
                        ? Pick("文本模型仍在处理请求，未切换。", "The text model is still handling a request. Try again later.")
                        : Pick("汉化填字模型仍在处理请求，未切换。", "The fill model is still handling a request. Try again later."));
            }
        }
        return owned;
    }

    private async Task ReleaseIdleModelsAsync(Resident release, CancellationToken token, string reason = "workspace_switch", bool prechecked = false)
    {
        token.ThrowIfCancellationRequested();
        if (release == Resident.None) return;
        if (_handoffInProgress) throw new InvalidOperationException(Pick("正在切换模型，请稍候。", "Switching models. Please wait."));
        _handoffInProgress = true;
        try
        {
            RefreshModelLock();
            var owned = await InspectModelsAsync(release, token, prechecked);
            foreach (var (service, pid) in owned)
            {
                token.ThrowIfCancellationRequested();
                if (service == Resident.Video)
                {
                    if (!await VideoPanel!.ReleaseOwnedIdleModelAsync(pid, token)) throw VideoStillBusy();
                    continue;
                }
                var chat = service == Resident.Chat;
                var manager = chat ? _shared.ModelManager! : _shared.HanhuaFillManager!;
                if (!await manager.TryStopOwnedIdleAsync(pid, reason, token))
                    throw new InvalidOperationException(Pick("模型状态已变化或无法确认空闲，未切换。", "Model changed or could not be confirmed idle. Try again later."));
                if (chat)
                {
                    _shared.LastModelSessionId = null;
                    _shared.ChatCloseFailed = false;
                    ClearRequestPrefix();
                    _recentImage.Clear();
                }
                else
                {
                    _shared.HanhuaCloseFailed = false;
                    await manager.DisposeAsync();
                    _shared.HanhuaFillManager = null;
                }
                UpdateTextModelStatus(ModelLifecycleState.Released, role: chat ? "聊天" : "填字");
            }
        }
        finally
        {
            _handoffInProgress = false;
            RefreshModelLock();
        }
    }

    // A dedicated fill profile can use the same loopback port as chat.
    // In that case the inactive chat manager sees our own fill listener.
    private bool OtherRoleOwnsPort(Resident service) =>
        (service == Resident.Chat ? _shared.HanhuaFillManager : _shared.ModelManager)?.OwnsModel == true &&
        _shared.ModelProfiles?.FindHanhuaFillProfile(_shared.Settings.HanhuaFillProfileId)?.Service.Port == _shared.ModelConfig?.Port;

    private static InvalidOperationException VideoStillBusy() => new(Pick(
        "视频服务仍有任务或未确认空闲，请稍后重试。", "Video service is busy or its idle state is unknown. Try again later."));
}
