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
        if (choice.Kind != CurrentModelKind)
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
            var releaseFailure = await ReleaseOwnedModelForQuickSwitchAsync(choice.Kind);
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
        }
        finally
        {
            _shared.ApplyingSettings = false;
        }
    }

    private LocalChatSettings SelectTextProfileForQuickSwitch(string profileId)
    {
        var profile = _shared.ModelProfiles!.Resolve(profileId);
        return (_shared.Settings with { SelectedTextProfileId = profile.Id })
            .ApplySelectedModelCards().WithModelService(profile.Service);
    }

    private QwenServiceManager? ActiveHanhuaFillManager()
        => IsHanhuaFillSharedWithChat() ? _shared.ModelManager : _shared.HanhuaFillManager;

    private async Task<string?> ReleaseOwnedModelForQuickSwitchAsync(QuickModelKind kind)
    {
        // Opening the flyout and clicking an item are separate UI turns.  Recheck
        // the ownership boundary immediately before we change persisted settings.
        var blocked = QuickModelSwitchBlockReason(kind, ignoreApplyingSettings: true);
        if (blocked is not null) return blocked;

        switch (kind)
        {
            case QuickModelKind.Text:
                if (_shared.ModelManager is not { OwnsModel: true } text) return null;
                if (await text.HasBusySlotsAsync())
                    return UiLanguage.Pick("文本模型仍在处理请求，未切换。", "The text model is still handling a request; it was not switched.");
                if (!await text.IsHealthyAsync())
                    return UiLanguage.Pick("文本模型状态尚未确认，未切换。", "The text model state is not confirmed; it was not switched.");
                await text.StopOwnedAsync("quick_model_switch");
                if (text.OwnsModel || await text.IsHealthyAsync())
                    return UiLanguage.Pick("文本模型未能安全释放，未切换。", "The text model could not be safely released; it was not switched.");
                UpdateTextModelStatus(ModelLifecycleState.Released);
                return null;

            case QuickModelKind.HanhuaFill:
                var fill = ActiveHanhuaFillManager();
                if (fill is not { OwnsModel: true }) return null;
                if (await fill.HasBusySlotsAsync())
                    return UiLanguage.Pick("汉化填字模型仍在处理请求，未切换。", "The translation fill model is still handling a request; it was not switched.");
                if (!await fill.IsHealthyAsync())
                    return UiLanguage.Pick("汉化填字模型状态尚未确认，未切换。", "The translation fill model state is not confirmed; it was not switched.");
                await fill.StopOwnedAsync("quick_model_switch");
                if (fill.OwnsModel || await fill.IsHealthyAsync())
                    return UiLanguage.Pick("汉化填字模型未能安全释放，未切换。", "The translation fill model could not be safely released; it was not switched.");
                if (ReferenceEquals(fill, _shared.HanhuaFillManager))
                {
                    await fill.DisposeAsync();
                    _shared.HanhuaFillManager = null;
                }
                UpdateTextModelStatus(ModelLifecycleState.Released, role: "填字");
                return null;

            case QuickModelKind.Video:
                if (VideoPanel?.OwnsModel != true) return null;
                if (!await VideoPanel.ReleaseOwnedModelForQuickSwitchAsync())
                    return UiLanguage.Pick("视频模型状态尚未确认或仍有任务，未切换。", "The video model state is unconfirmed or still busy; it was not switched.");
                return null;

            default:
                return null;
        }
    }

    private void ShowQuickModelError(string message)
    {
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
