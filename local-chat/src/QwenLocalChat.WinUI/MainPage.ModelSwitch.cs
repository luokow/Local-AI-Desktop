using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private enum QuickModelKind { Text, Video, HanhuaFill }

    private sealed record QuickModelChoice(QuickModelKind Kind, string ProfileId, string DisplayName);

    private void WorkspaceModelMenu_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button target)
            QueueWorkspaceMenu(target, menu => ModelPicker_Opening(menu, e));
    }

    // This is attached to ComposerModelButton's ContextFlyout.  It deliberately
    // uses the persisted catalogs, rather than settings-panel controls, so a
    // context click never captures or overwrites an unfinished settings draft.
    private void ModelPicker_Opening(object sender, object e)
    {
        if (sender is not MenuFlyout menu) return;
        menu.Items.Clear();
        if (AppendWorkspaceApiChoices(menu)) return;
        AppendChatApiChoices(menu);
        if (ShowingChatApi) return;

        if (_shared.ModelProfiles is null || _shared.VideoProfiles is null)
        {
            AddQuickModelNotice(menu, UiLanguage.Pick("模型档案尚未载入。", "Model profiles are not loaded."));
            return;
        }

        var kind = CurrentModelKind;
        if (SelectedWorkspace == HanhuaModeItem && IsCloudGameHanhua())
        {
            AppendModelCommands(menu, kind);
            return;
        }

        var selectedId = kind switch
        {
            QuickModelKind.Video => _shared.VideoProfiles.Resolve(_shared.Settings.SelectedVideoProfileId).Id,
            QuickModelKind.HanhuaFill => (_shared.ModelProfiles.FindHanhuaFillProfile(_shared.Settings.HanhuaFillProfileId)
                ?? _shared.ModelProfiles.Resolve(_shared.Settings.SelectedTextProfileId)).Id,
            _ => _shared.ModelProfiles.Resolve(_shared.Settings.SelectedTextProfileId).Id,
        };
        var blockedReason = QuickModelSwitchBlockReason(kind);
        if (blockedReason is not null)
            AddQuickModelNotice(menu, blockedReason, "QuickModel_Blocked");

        if (kind == QuickModelKind.Video)
        {
            foreach (var profile in _shared.VideoProfiles.Profiles)
                AddQuickModelItem(menu, new QuickModelChoice(kind, profile.Id, profile.DisplayName), selectedId, blockedReason);
        }
        else
        {
            foreach (var profile in _shared.ModelProfiles.Profiles)
                AddQuickModelItem(menu, new QuickModelChoice(kind, profile.Id, profile.DisplayName), selectedId, blockedReason);
        }
        AppendModelCommands(menu, kind);
    }

    private void AddQuickModelItem(MenuFlyout menu, QuickModelChoice choice, string? selectedId, string? blockedReason)
    {
        var selected = string.Equals(choice.ProfileId, selectedId, StringComparison.Ordinal);
        var label = choice.DisplayName;
        var item = new MenuFlyoutItem { Text = label, Tag = choice, IsEnabled = !selected && blockedReason is null };
        AutomationProperties.SetAutomationId(item, "QuickModel_" + choice.ProfileId);
        AutomationProperties.SetName(item, selected
            ? UiLanguage.Pick($"当前模型 {label}", $"Current model {label}")
            : UiLanguage.Pick($"切换到模型 {label}", $"Switch to model {label}"));
        if (selected)
        {
            item.Icon = new FontIcon { Glyph = "\uE73E" };
            AutomationProperties.SetHelpText(item, UiLanguage.Pick("当前已选。", "Currently selected."));
        }
        else if (blockedReason is not null)
        {
            AutomationProperties.SetHelpText(item, blockedReason);
            ToolTipService.SetToolTip(item, blockedReason);
        }
        item.Click += QuickModelItem_Click;
        menu.Items.Add(item);
    }

    private static void AddQuickModelNotice(MenuFlyout menu, string message, string automationId = "QuickModelNotice")
    {
        var item = new MenuFlyoutItem { Text = message, IsEnabled = false };
        AutomationProperties.SetAutomationId(item, automationId);
        AutomationProperties.SetName(item, message);
        AutomationProperties.SetHelpText(item, message);
        menu.Items.Add(item);
    }

    private string? QuickModelSwitchBlockReason(QuickModelKind kind, bool ignoreApplyingSettings = false)
    {
        var role = ServiceFor(kind);
        if (ModelConflict(role | ConflictsFor(role)) is { } blocked) return blocked;
        if (!ignoreApplyingSettings && _shared.ApplyingSettings)
            return UiLanguage.Pick("设置正在保存，请稍候。", "Settings are being saved. Please wait.");
        if (!ignoreApplyingSettings && SettingsPanel.IsHitTestVisible && SettingsPanel.IsDirty())
            return UiLanguage.Pick("设置中有未保存的修改。请先保存或放弃后再切换。",
                "Settings have unsaved changes. Save or discard them before switching.");
        if (_shared.TextModelPageActionInFlight || _shared.VideoModelPageActionInFlight ||
            _shared.ChatModelState == ModelLifecycleState.Starting || _shared.VideoModelState == ModelLifecycleState.Starting ||
            _shared.HanhuaFillModelState == ModelLifecycleState.Starting)
            return UiLanguage.Pick("模型正在启动或关闭，请稍候。", "Wait for the model to start or stop.");
        if (_shared.Generations.Count > 0 || _shared.ChatQueue.Items.Any() || HanhuaPanel?.IsBusy == true)
            return UiLanguage.Pick("有对话或汉化任务正在运行或排队。", "A chat or localization task is running or queued.");
        if (HanhuaPanel?.HasQueuedWork == true && (kind == QuickModelKind.HanhuaFill ||
            kind == QuickModelKind.Text && _shared.ModelProfiles?.FindHanhuaFillProfile(_shared.Settings.HanhuaFillProfileId) == null))
            return UiLanguage.Pick("汉化任务正在排队，请在任务结束后切换填字模型。", "Wait until queued translations finish before changing their model.");
        if (VideoPanel?.HasPendingWork == true || VideoPanel?.IsGenerating == true)
            return UiLanguage.Pick("视频任务正在生成、恢复或排队。", "A video task is generating, restoring, or queued.");

        return kind switch
        {
            // Ownership is the authority boundary.  A model this window owns can be
            // released after the idle checks above; a reused or untracked service is
            // never stopped by profile selection.
            QuickModelKind.Video when VideoPanel?.OwnsModel == true => null,
            QuickModelKind.Video when _shared.VideoModelState is ModelLifecycleState.Ready or ModelLifecycleState.Reused =>
                UiLanguage.Pick("视频模型服务不是由本窗口启动，不能在切换时关闭。", "The video model service is not owned by this window, so switching will not close it."),
            QuickModelKind.Text when _shared.ModelManager?.OwnsModel == true => null,
            QuickModelKind.Text when _shared.ChatModelState is ModelLifecycleState.Ready or ModelLifecycleState.Reused =>
                UiLanguage.Pick("文本模型服务不是由本窗口启动，不能在切换时关闭。", "The text model service is not owned by this window, so switching will not close it."),
            QuickModelKind.HanhuaFill when ActiveHanhuaFillManager()?.OwnsModel == true => null,
            QuickModelKind.HanhuaFill when _shared.HanhuaFillModelState is ModelLifecycleState.Ready or ModelLifecycleState.Reused =>
                UiLanguage.Pick("汉化填字模型不是由本窗口启动，不能在切换时关闭。", "The translation fill model is not owned by this window, so switching will not close it."),
            _ => null,
        };
    }

    private async void QuickModelItem_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not MenuFlyoutItem { Tag: QuickModelChoice choice }) return;
        if (choice.Kind != CurrentModelKind || ShowingImages || ShowingChatApi ||
            CurrentApiArea is { } activeArea && CurrentApiScope(activeArea) != null)
        {
            ShowQuickModelError(UiLanguage.Pick("工作区已切换，请重新打开模型菜单。", "The workspace changed. Open the model menu again."));
            return;
        }
        if (choice.Kind == QuickModelKind.HanhuaFill && IsCloudGameHanhua())
        {
            ShowQuickModelError(UiLanguage.Pick("当前游戏任务使用云端翻译，不能切换本机填字模型。",
                "This game task uses cloud translation and cannot switch a local fill model."));
            return;
        }
        var blockedReason = QuickModelSwitchBlockReason(choice.Kind);
        if (blockedReason is not null)
        {
            ShowQuickModelError(blockedReason);
            return;
        }

        var replaceRunning = false;
        _shared.ApplyingSettings = true;
        try
        {
            var candidate = choice.Kind switch
            {
                QuickModelKind.Video => (_shared.Settings with { SelectedVideoProfileId = choice.ProfileId }).ApplySelectedModelCards(),
                QuickModelKind.HanhuaFill => _shared.Settings with { HanhuaFillProfileId = choice.ProfileId },
                _ => SelectTextProfileForQuickSwitch(choice.ProfileId),
            };
            if (candidate == _shared.Settings) return;
            var service = ServiceFor(choice.Kind);
            var release = service | ConflictsFor(service);
            replaceRunning = Services.Any(s => (release & s) != 0 && ServicePid(s).HasValue);
            if (replaceRunning) ValidateQuickLaunch(choice);
            var releaseFailure = await ReleaseOwnedModelForQuickSwitchAsync(choice.Kind, replaceRunning);
            if (releaseFailure is not null)
            {
                ShowQuickModelError(releaseFailure);
                return;
            }
            var failure = await ApplyRuntimeSettingsAsync(candidate, _shared.ModelProfiles!, _shared.VideoProfiles!, quickSwitch: true);
            if (failure is not null)
            {
                ShowQuickModelError(failure);
                return;
            }
            if (choice.Kind == QuickModelKind.HanhuaFill)
                RefreshHanhuaModelChrome();
        }
        catch (Exception error)
        {
            ShowQuickModelError(UiLanguage.IsEnglish ? $"Could not switch model: {error.Message}" : $"切换模型失败：{error.Message}");
            return;
        }
        finally
        {
            _shared.ApplyingSettings = false;
            RefreshModelLock();
        }

        // Changing an idle profile should not allocate VRAM. When replacing
        // a loaded model, complete the same action without a second menu visit.
        if (!replaceRunning || _disposed || choice.Kind != CurrentModelKind || ShowingImages ||
            ShowingChatApi || CurrentApiArea is { } area && CurrentApiScope(area) != null) return;
        var command = CurrentModelCommand(choice.Kind);
        if (!command.Ready && !command.Busy && command.ProfileId == choice.ProfileId)
            await RunModelCommandAsync(command);
    }

    private void ValidateQuickLaunch(QuickModelChoice choice)
    {
        if (choice.Kind == QuickModelKind.Video)
        {
            ValidateVideoLaunch(_shared.VideoProfiles!.Resolve(choice.ProfileId));
            return;
        }
        var errors = _shared.ModelProfiles!.Resolve(choice.ProfileId).Service.Validate(true, _shared.Paths!.ProjectRoot);
        if (errors.Count != 0) throw new InvalidOperationException(string.Join("；", errors));
    }

    private void ValidateVideoLaunch(VideoModelProfile profile)
    {
        profile.Service.Validate(_shared.Paths!.ProjectRoot);
        if (_videoProfileStore is null || !File.Exists(_videoProfileStore.ResolveWorkflowPath(profile.WorkflowPath)))
            throw new InvalidOperationException(UiLanguage.Pick("缺少视频工作流，请先在设置里检查。", "Video workflow not found. Check settings first."));
        var root = profile.Service.ComfyUiRoot;
        if ((profile.Id != _shared.Settings.SelectedVideoProfileId || VideoPanel?.HasLocalListener != true) &&
            (!File.Exists(Path.Combine(root, "main.py")) || !File.Exists(Path.Combine(root, ".venv", "Scripts", "python.exe"))))
            throw new InvalidOperationException(UiLanguage.Pick("缺少本机视频服务，请先在设置里检查。", "Local video service not found. Check settings first."));
    }

    private LocalChatSettings SelectTextProfileForQuickSwitch(string profileId)
    {
        var profile = _shared.ModelProfiles!.Resolve(profileId);
        return (_shared.Settings with { SelectedTextProfileId = profile.Id })
            .ApplySelectedModelCards().WithModelService(profile.Service);
    }

    private QwenServiceManager? ActiveHanhuaFillManager()
        => IsHanhuaFillSharedWithChat() ? _shared.ModelManager : _shared.HanhuaFillManager;

    private async Task<string?> ReleaseOwnedModelForQuickSwitchAsync(QuickModelKind kind, bool replacing = false)
    {
        var blocked = QuickModelSwitchBlockReason(kind, ignoreApplyingSettings: true);
        if (blocked is not null) return blocked;
        var role = ServiceFor(kind);
        var release = replacing ? role | ConflictsFor(role) : role;
        if (!Services.Any(s => (release & s) != 0 && ServicePid(s).HasValue)) return null;
        try
        {
            await ReleaseIdleModelsAsync(release, CancellationToken.None, "quick_model_switch");
            return null;
        }
        catch (InvalidOperationException error) { return error.Message; }
    }

    private void ShowQuickModelError(string message)
    {
        if (IsStudioHome && StudioHomeSessionId is string home)
        {
            ShowLandingWarning(home, message, CurrentModelKind);
            return;
        }
        if (SelectedWorkspace == ImageDockButton)
        {
            SetImageStatus(message);
            return;
        }
        if (SelectedWorkspace == VideoModeItem)
        {
            VideoPanel?.ShowWorkspaceNotice(message);
            return;
        }
        if (SelectedWorkspace == HanhuaModeItem)
        {
            HanhuaPanel?.ShowWorkspaceNotice(message);
            return;
        }
        SetNotice(message, WarningText);
    }
}
