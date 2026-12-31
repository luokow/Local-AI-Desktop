"""Exercise workspace preferences and direct editing through an installed Local AI window on a private desktop."""
import argparse
import importlib
from pathlib import Path
import tempfile
import time
import traceback

from PIL import Image

import run
from footer_actions import open_settings, wait_until
from operations import wait_for_workspace


# Each entry is independently executable with its own private profile.  Keep
# the names literal so the installed-suite coordinator can hash only the
# selected section and its local imports.
SECTIONS = (
    "navigation", "reading_scope", "chat_customization", "media_customization",
    "glossary_customization", "workspace_copy", "artwork_picker", "toggle_theme",
    "interface_language", "visual_shortcuts", "visual_writing", "visual_translation",
    "visual_homes", "visual_reading", "visual_video",
)


def _workspace_checkbox_mark(client, identifier):
    """Measure the rendered checkbox mark, not just its ToggleState.

    The square itself is 20 DIP and vertically centered in each 32-DIP
    CheckBox. Sampling only its inner area avoids treating the border or the
    adjacent label as a mark. A usable check has a multi-row mark; the
    previously observed horizontal bar was one physical-pixel row.
    """
    bounds = client.req("rects")["bounds"]
    rect = bounds[identifier]
    layout = client.req("settings-layout")
    capture = client.dir / f"checkbox-{identifier}.png"
    client.shot(capture)
    image = Image.open(capture).convert("RGB")
    scale = image.width / layout["window"]["w"]
    x = round(rect["x"] * scale)
    y = round((rect["y"] + (rect["h"] - 20) / 2) * scale)
    return run.checkbox_mark(image, scale, x, y)


def _assert_workspace_checkbox_glyphs(client):
    checked = {}
    for identifier in ("ShowChatWorkspace", "ShowVideoWorkspace", "ShowHanhuaWorkspace", "ShowImageWorkspace"):
        assert client.toggle_state(identifier)["isOn"], f"{identifier} must start checked"
        mark = _workspace_checkbox_mark(client, identifier)
        # A tick occupies several rows. The observed one-row horizontal bar
        # must not pass merely because IsChecked is true.
        assert mark["widthDip"] >= 5 and mark["heightDip"] >= 4, (
            f"{identifier} checked mark is not a visible tick: {mark}")
        checked[identifier] = mark

    client.toggle("ShowChatWorkspace")
    time.sleep(.35)
    assert not client.toggle_state("ShowChatWorkspace")["isOn"]
    unchecked = _workspace_checkbox_mark(client, "ShowChatWorkspace")
    assert unchecked["count"] == 0, (
        f"Unchecked workspace checkbox retained a visible mark: {unchecked}")
    client.toggle("ShowChatWorkspace")
    time.sleep(.35)
    return {"checked": checked, "unchecked": unchecked}


def navigation(client, root):
    layout = root / "local-chat/data/reading-layout.json"
    settings_path = root / "local-chat/data/settings.json"

    # The rail is deliberately mode-local on entry, while shared preferences
    # have one owner.  Keep both facts observable instead of relying on the
    # visual order of the selector tabs.
    def history_y(row):
        return client.req("rects")["bounds"][row]["y"]

    for workspace, expected_tab, representative in (
        ("ChatModeItem", "TextSettingsSectionItem", "TextProfileDisplayNameSetting"),
        ("VideoModeItem", "VideoSettingsSectionItem", "VideoProfileDisplayNameSetting"),
        ("HanhuaModeItem", "HanhuaSettingsSectionItem", "HanhuaDefaultEngineSetting"),
    ):
        client.click(workspace)
        mode = workspace.removesuffix("ModeItem")
        suffix = mode + "_" + mode.lower() + "-"
        first, second = ("RailHistory_" + suffix + tail for tail in ("history", "same-title"))
        picker = "SessionPicker" if mode == "Chat" else mode + "SessionPicker"
        # workspace-ready means the shell was created.  The persisted sessions
        # are restored by the page after that signal, so wait for the two
        # actual history rows before checking their ordering or commands.
        # Otherwise a slow initial restore looks like an empty history rail.
        wait_until(client, lambda: all(row in client.req("rects")["bounds"]
                                       for row in (first, second)))
        selected = client.req("selected", picker)["id"]
        row = client.info(first)
        assert row["canDrag"] and row["allowDrop"] and history_y(first) < history_y(second)
        client.req("context-menu-open", first)
        down = "HistoryMoveDown_" + suffix + "history"
        wait_until(client, lambda: client.info(down)["enabled"])
        client.click(down)
        wait_until(client, lambda: history_y(second) < history_y(first))
        assert client.req("selected", picker)["id"] == selected, "Moving a row opened another session"
        client.req("context-menu-open", second)
        wait_until(client, lambda: client.info("HistoryResetOrder_" + mode)["enabled"])
        client.click("HistoryResetOrder_" + mode)
        wait_until(client, lambda: history_y(first) < history_y(second))
        client.click("SettingsButton")
        wait_until(client, lambda: client.req("settings-layout").get("selectedTab") == expected_tab)
        client.req("scroll-into-view", representative, "center")
        client.click("CloseSettingsButton")

    # General-only state must survive tab navigation before it is saved.  The
    # reset action must not leak into module drafts or immediate workspace
    # preferences, which are intentionally outside the general reset scope.
    client.click("ChatModeItem")
    open_settings(client, "GeneralSettingsSectionItem", "StartupSettingsExpander")
    workspace_checkbox_glyphs = _assert_workspace_checkbox_glyphs(client)
    client.select("SessionSortModeSetting", "updated")
    client.expand("StartupSettingsExpander")
    client.select("StartupPageSetting", "video")
    client.click("TextSettingsSectionItem")
    client.req("scroll-into-view", "ChatAttachMaxCharsSetting", "center")
    client.set_value("ChatAttachMaxCharsSetting", "15001")
    # The private fixture provides two text profiles. Switch through the real
    # selector while General has an unsaved startup draft, then restore the
    # normal profile before the remaining checks.
    client.click("TextModelProfileCard_sakura-galtransl-7b-v3-7")
    client.click("GeneralSettingsSectionItem")
    client.expand("StartupSettingsExpander")
    assert client.req("selected", "StartupPageSetting")["id"] == "video", (
        "Changing settings sections or text profiles discarded the unsaved general startup draft")
    assert client.req("selected", "SessionSortModeSetting")["id"] == "updated"
    client.click("TextSettingsSectionItem")
    client.click("TextModelProfileCard_qwen-local")
    client.click("GeneralSettingsSectionItem")

    # Workspace preferences save immediately; make their value observable
    # through a General reset, together with the text draft above.
    client.toggle("VideoCtrlEnterSetting")
    assert client.toggle_state("VideoCtrlEnterSetting")["isOn"]
    client.click("ResetSettingsButton")
    assert client.req("selected", "StartupPageSetting")["id"] == "chat", (
        "General reset did not restore the startup page default")
    assert client.req("selected", "StartupModelSetting")["id"] == "text", (
        "General reset did not restore the startup model default")
    assert client.toggle_state("ModelExclusivitySetting")["isOn"], (
        "General reset did not restore model exclusivity")
    assert client.req("selected", "SessionSortModeSetting")["id"] == "updated", "Startup reset changed the list order"
    assert client.toggle_state("VideoCtrlEnterSetting")["isOn"], (
        "General reset reset an immediate workspace preference")
    client.toggle("VideoCtrlEnterSetting")
    assert not client.toggle_state("VideoCtrlEnterSetting")["isOn"]

    # Populate must not erase a module's profile editor merely because a
    # General-only reset runs. Restore the field before the later normal save
    # so this probe remains a non-persistent draft regression.
    client.click("VideoSettingsSectionItem")
    client.expand("VideoProfileParametersExpander")
    client.req("scroll-into-view", "VideoProfileDisplayNameSetting", "center")
    original_video_name = client.req("value", "VideoProfileDisplayNameSetting")["value"]
    edited_video_name = original_video_name + " 验收草稿"
    client.set_value("VideoProfileDisplayNameSetting", edited_video_name)
    client.click("GeneralSettingsSectionItem")
    client.click("ResetSettingsButton")
    client.click("VideoSettingsSectionItem")
    client.req("scroll-into-view", "VideoProfileDisplayNameSetting", "center")
    assert client.req("value", "VideoProfileDisplayNameSetting")["value"] == edited_video_name, (
        "General reset discarded an unsaved video profile draft")
    client.set_value("VideoProfileDisplayNameSetting", original_video_name)

    client.click("TextSettingsSectionItem")
    client.req("scroll-into-view", "ChatAttachMaxCharsSetting", "center")
    assert client.req("value", "ChatAttachMaxCharsSetting")["value"] == "15001", (
        "General reset discarded an unsaved text-module draft")

    # Save a non-default General value and read it through a fresh process.
    # This catches a selector-only move that forgets to retain the existing
    # settings serialization contract.
    client.click("GeneralSettingsSectionItem")
    client.expand("StartupSettingsExpander")
    client.select("StartupPageSetting", "video")
    client.click("HeaderSaveSettingsButton")
    wait_until(client, lambda: run.get(settings_path).get("startup_page") == "video")
    assert run.get(settings_path)["session_sort_mode"] == "updated"
    client.stop()
    client.history = False
    client.start(preserve_settings=True)
    wait_for_workspace(client)
    client.click("SettingsButton")
    client.click("GeneralSettingsSectionItem")
    client.expand("StartupSettingsExpander")
    assert client.req("selected", "StartupPageSetting")["id"] == "video", (
        "Saved General startup setting did not reload after restart")
    assert client.req("selected", "SessionSortModeSetting")["id"] == "updated"
    client.select("SessionSortModeSetting", "created")
    client.click("HeaderSaveSettingsButton")
    wait_until(client, lambda: run.get(settings_path).get("session_sort_mode") == "created")
    wait_until(client, lambda: "CloseSettingsButton" not in client.req("rects")["bounds"])

    # The remaining exercise starts from chat and intentionally leaves the
    # saved startup setting in the private probe root only.
    client.click("ChatModeItem")
    client.select("SessionPicker", "chat-same-title")
    client.click("PinCurrentWorkspaceItem")
    wait_until(client, lambda: "chat/chat-same-title" in run.get(layout)["Workspaces"]["Pins"])
    open_settings(client, "GeneralSettingsSectionItem", "WorkspaceRecentCount")
    client.set_value("WorkspaceRecentCount", "0")
    client.toggle("VideoCtrlEnterSetting")
    client.click("CloseSettingsButton")
    bounds = client.req("rects")["bounds"]
    assert "RailHistory_Chat_chat-same-title" in bounds and "RailHistory_Chat_chat-history" not in bounds
    client.resize(570, 740)
    client.click("CompactHistoryButton")
    client.click("CompactHistory_Chat_chat-same-title")
    assert client.req("selected", "SessionPicker")["id"] == "chat-same-title"
    client.resize(960, 740)
    open_settings(client, "GeneralSettingsSectionItem", "ShowChatWorkspace")
    client.toggle("ShowChatWorkspace")
    client.toggle("ShowVideoWorkspace")
    client.click("CloseSettingsButton")
    bounds = client.req("rects")["bounds"]
    assert "HanhuaModeItem" in bounds and "ChatModeItem" not in bounds and "VideoModeItem" not in bounds
    assert client.req("selected", "ModeSelector")["selectedElementId"] == "HanhuaModeItem"
    assert "HanhuaSessionPicker" in bounds or {"BeginHanhuaStudio", "SourceHint"} <= bounds.keys()
    open_settings(client, "GeneralSettingsSectionItem", "ShowHanhuaWorkspace")
    client.toggle("ShowHanhuaWorkspace")
    assert client.info("CloseSettingsButton")["enabled"]
    assert client.req("selected", "ModeSelector")["selectedElementId"] == "ImageDockButton"
    client.toggle("ShowImageWorkspace")
    assert not client.info("CloseSettingsButton")["enabled"]
    client.stop()
    client.history = False
    client.preserve_reading = True
    client.start(preserve_settings=True)
    wait_for_workspace(client)
    wait_until(client, lambda: not client.info("CloseSettingsButton")["enabled"])
    assert client.req("settings-layout").get("selectedTab") == "GeneralSettingsSectionItem", (
        "All-hidden startup did not route directly to the General settings page")
    assert all(not client.toggle_state(w)["isOn"] for w in ("ShowChatWorkspace", "ShowVideoWorkspace", "ShowHanhuaWorkspace", "ShowImageWorkspace"))
    assert client.toggle_state("VideoCtrlEnterSetting")["isOn"] and not client.toggle_state("ChatCtrlEnterSetting")["isOn"]
    client.toggle("ShowHanhuaWorkspace")
    client.click("CloseSettingsButton")
    assert client.req("selected", "ModeSelector")["selectedElementId"] == "HanhuaModeItem"
    assert {"BeginHanhuaStudio", "SourceHint"} <= client.req("rects")["bounds"].keys()
    client.stop()
    client.start(preserve_settings=True)
    wait_for_workspace(client)
    assert client.req("selected", "ModeSelector")["selectedElementId"] == "HanhuaModeItem"
    assert {"BeginHanhuaStudio", "SourceHint"} <= client.req("rects")["bounds"].keys()
    open_settings(client, "GeneralSettingsSectionItem", "ShowChatWorkspace")
    client.toggle("ShowChatWorkspace")
    client.toggle("ShowVideoWorkspace")
    client.toggle("ShowImageWorkspace")
    client.click("CloseSettingsButton")
    client.click("ChatModeItem")
    client.click("RailHistory_Chat_chat-same-title")
    client.click("PinCurrentWorkspaceItem")
    assert "chat/chat-same-title" not in run.get(layout)["Workspaces"]["Pins"]
    client.click("ChatInputInfoButton")
    # Flyouts open asynchronously. Wait for the actual text without clicking twice.
    chat_hint = wait_until(client, lambda: client.req("value", "ChatSendKeyHint")["value"])
    assert chat_hint.startswith("Enter 发送") and "Shift+Enter 换行" in chat_hint
    client.click("VideoModeItem")
    if "BeginVideoStudio" in client.req("rects")["bounds"]:
        client.click("BeginVideoStudio")
    client.resize(1360, 900, allow_offscreen=True)
    wait_until(client, lambda: "VideoPromptInput" in client.req("rects")["bounds"])
    more = "VideoComposerMoreButton" in client.req("rects")["bounds"]
    client.click("VideoComposerMoreButton" if more else "VideoComposerInfoButton")
    hint_id = "VideoMoreSendKeyHint" if more else "VideoSendKeyHint"
    video_hint = wait_until(client, lambda: client.req("value", hint_id)["value"])
    assert video_hint.startswith("Ctrl+Enter 生成") and "Enter 换行" in video_hint
    return dict(allHiddenRecovery=True, hiddenStartupFallback=True, generalSettingsOwner=True,
                unsavedGeneralDraftSurvivesTabChange=True, generalResetIsScoped=True,
                generalResetPreservesVideoProfileDraft=True,
                secondTextProfileRoundTrip=True,
                workspaceCheckboxGlyphs=workspace_checkbox_glyphs,
                generalSaveReloadsAfterRestart=True, pinById=True, compactHistory=True,
                historyReorderAndResetById=["Chat", "Video", "Hanhua"],
                independentKeys={"chat": chat_hint, "video": video_hint})


def failure_context(client, root, section):
    result = {}
    probes = {
        "chat_customization": (("selected", "SessionPicker"), ("value", "ChatInstructionSetting")),
        "media_customization": (("selected", "VideoGenerationPresetPicker"), ("value", "VideoJobWidthSetting"),
                                ("value", "VideoJobHeightSetting")),
    }
    for action, control in probes.get(section, ()):
        try:
            result[control] = client.req(action, control)
        except (RuntimeError, TimeoutError):
            pass
    data = root / "local-chat" / "data"
    if section == "chat_customization" and (data / "sessions.json").exists():
        sessions = run.get(data / "sessions.json")
        result["activeId"] = sessions.get("activeId")
        result["instructions"] = {s["id"]: s.get("systemInstruction") for s in sessions["sessions"]}
    if section == "media_customization" and (data / "video-generation-presets.json").exists():
        result["presets"] = run.get(data / "video-generation-presets.json")
    return result


def main(exe, out, section=None):
    if section is not None and section not in SECTIONS:
        raise ValueError(f"Unknown customization section: {section}")
    out.mkdir(parents=True, exist_ok=True)
    receipt = {"status": "RUNNING", "sha256": run.sha(exe), "checks": {}}
    name = "LocalAICustom" + run.uuid.uuid4().hex[:8]
    desktop = run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)
    try:
        selected = [name for name in SECTIONS if section is None or name == section]
        modules = {name: importlib.import_module(name) for name in selected if name != "navigation"}
        seeds = {}
        if "reading_scope" in modules:
            seeds["reading_scope"] = modules["reading_scope"].seed
        if "visual_reading" in modules:
            seeds["visual_reading"] = modules["visual_reading"].seed
        if "media_customization" in modules:
            seeds["media_customization"] = modules["media_customization"]._seed_missing_last_frame
        if "toggle_theme" in modules:
            seeds["toggle_theme"] = modules["toggle_theme"].seed_custom_palette
        if "visual_translation" in modules:
            seeds["visual_translation"] = modules["visual_translation"].prepare_working_hanhua
        editing = {"visual_shortcuts", "visual_writing", "visual_translation", "visual_homes", "visual_reading", "visual_video"}
        blank = {"workspace_copy", "interface_language", *editing} - {"visual_reading", "visual_translation"}
        out_aware = {"toggle_theme", "interface_language", *editing}
        for check_name in selected:
            module = modules.get(check_name)
            with tempfile.TemporaryDirectory(prefix="localai-options-") as temp:
                root = Path(temp)
                client = run.Client(exe, root, False, history=check_name not in blank, desktop=(name, desktop))
                try:
                    # Rail exercises require a visible side dock. A new library defaults to the top bar.
                    if check_name in ("navigation", "visual_reading"):
                        client.ratios = {"NavigationDock": "left"}
                    if check_name == "visual_translation":
                        client.ratios = {"InputFontSize": module.NON_DEFAULT_INPUT_FONT_SIZE}
                    client.start(configure=seeds.get(check_name))
                    wait_for_workspace(client)
                    client.resize(960, 740)
                    if check_name in ("artwork_picker", "media_customization"):
                        # The restored draft has its own detail page, without a home header.
                        client.click("ChatModeItem")
                        client.click("NewSessionButton")
                        wait_until(client, lambda: "NewHomeShortcut" in client.req("rects")["bounds"])
                    fn = navigation if check_name == "navigation" else module.verify
                    receipt["checks"][check_name] = fn(client, root, out) if check_name in out_aware else fn(client, root)
                except Exception:
                    receipt["checks"][check_name] = {"failure": traceback.format_exc(),
                                                      "context": failure_context(client, root, check_name)}
                finally:
                    client.stop()
                run.put(out / "receipt.json", receipt)
        receipt["status"] = "FAIL" if any(isinstance(v, dict) and "failure" in v for v in receipt["checks"].values()) else "PASS"
        if section is not None and receipt["status"] == "PASS":
            receipt.update(status="SECTION_PASS", section=section)
        if receipt["status"] == "FAIL":
            receipt["errors"] = [k + ": " + v["failure"] for k, v in receipt["checks"].items() if isinstance(v, dict) and "failure" in v]
    except Exception:
        receipt.update(status="FAIL", exception=traceback.format_exc())
    finally:
        desktop.CloseDesktop()
        run.put(out / "receipt.json", receipt)
    if receipt["status"] not in ("PASS", "SECTION_PASS"):
        raise SystemExit(f"Installed customization failed. See {out / 'receipt.json'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--section", choices=SECTIONS)
    args = parser.parse_args()
    main(args.exe, args.out, args.section)
