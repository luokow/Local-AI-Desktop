"""Private-desktop checks for chat customisation controls.

The caller launches the probe with an isolated QWEN_LOCAL_CHAT_ROOT, then calls
verify(client, root).  This module deliberately never starts a desktop itself.
"""

from pathlib import Path
import time

import run
from operations import wait_for_workspace


def _wait(predicate, seconds=5):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.08)
    raise AssertionError("chat customisation control did not settle")


def _normalized_lines(value):
    """Compare TextBox content by text, not the platform's line-ending form."""
    return (value or "").replace("\r\n", "\n").replace("\r", "\n")


def _starter_prompt(client):
    return _normalized_lines(client.req("value", "StarterModulePromptSetting")["value"])


def _open_instruction(client):
    client.click("ChatInstructionButton")


def verify(client, root):
    """Exercise the visible entry points and prove their private-data effects."""
    root = Path(root)
    client.click("ChatModeItem")
    for identifier in ("ChatInstructionButton", "AttachChatFileButton"):
        assert client.info(identifier)["enabled"], f"{identifier} must be available in chat"

    original_session_id = client.req("selected", "SessionPicker")["id"]
    first_instruction = "只按原文列出待办"
    second_instruction = "先给结论，再给依据"
    _open_instruction(client)
    _wait(lambda: client.info("ChatInstructionSetting")["enabled"])
    client.set_value("ChatInstructionSetting", first_instruction)
    sessions_path = root / "local-chat" / "data" / "sessions.json"
    _wait(lambda: any(item.get("systemInstruction") == first_instruction
                      for item in run.get(sessions_path)["sessions"]))
    client.set_value("ChatInstructionPresetName", "原文待办")
    client.click("SaveChatInstructionPresetButton")
    presets_path = root / "local-chat" / "data" / "chat-instruction-presets.json"
    _wait(lambda: any(item["Name"] == "原文待办" for item in run.get(presets_path)))

    # Opening Settings dismisses the flyout, so each session reads its own saved
    # instruction through the same normal entry point.
    client.click("SettingsButton")
    client.click("CloseSettingsButton")
    client.select("SessionPicker", "chat-history")
    _open_instruction(client)
    _wait(lambda: client.info("ChatInstructionSetting")["enabled"])
    client.set_value("ChatInstructionSetting", second_instruction)
    client.click("SettingsButton")
    client.click("CloseSettingsButton")
    client.select("SessionPicker", original_session_id)
    _open_instruction(client)
    try:
        _wait(lambda: client.req("value", "ChatInstructionSetting")["value"] == first_instruction)
    except AssertionError as error:
        stored = {item["id"]: item.get("systemInstruction", "") for item in run.get(sessions_path)["sessions"]}
        actual = client.req("value", "ChatInstructionSetting")["value"]
        selected = client.req("selected", "SessionPicker")["id"]
        raise AssertionError(
            f"session instruction mismatch. selected={selected!r}, original={original_session_id!r}, "
            f"history='chat-history', displayed={actual!r}, stored={stored!r}") from error
    preset_id = next(item["Id"] for item in run.get(presets_path) if item["Name"] == "原文待办")
    client.select("ChatInstructionPresetPicker", preset_id)
    client.click("DeleteChatInstructionPresetButton")
    assert client.req("dialog-choice", "cancel")["result"] == "None"
    time.sleep(.32)
    assert any(item["Id"] == preset_id for item in run.get(presets_path))
    if "ChatInstructionPresetPicker" not in client.req("interactive-rects")["bounds"]:
        _open_instruction(client)
    client.select("ChatInstructionPresetPicker", preset_id)
    client.click("DeleteChatInstructionPresetButton")
    assert client.req("dialog-choice", "primary")["result"] == "Primary"
    _wait(lambda: all(item["Name"] != "原文待办" for item in run.get(presets_path)))
    if "ChatInstructionSetting" not in client.req("interactive-rects")["bounds"]:
        _open_instruction(client)
    assert client.req("value", "ChatInstructionSetting")["value"] == first_instruction, \
        "deleting a reusable preset changed the selected session snapshot"

    client.click("SettingsButton")
    client.click("StarterSettingsSectionItem")
    client.click("NewStarterModuleButton")
    client.set_value("StarterModuleNameSetting", "验收置顶模块")
    client.set_value("StarterModulePromptSetting", "把这段内容整理成三点。")
    client.click("SaveStarterModuleButton")
    starters_path = root / "local-chat" / "data" / "starter-modules.json"
    _wait(lambda: any(item["Name"] == "验收置顶模块" for item in run.get(starters_path)["Custom"]))
    custom_id = next(item["Id"] for item in run.get(starters_path)["Custom"] if item["Name"] == "验收置顶模块")
    assert not client.toggle_state("StarterPinnedSetting")["isOn"]
    client.toggle("StarterPinnedSetting")
    _wait(lambda: next(item["Pinned"] for item in run.get(starters_path)["Custom"] if item["Id"] == custom_id))

    # Selection and creation must leave an unsaved starter draft intact. Use the
    # ordinary popup route for the selection attempt, because direct assignment
    # would skip the control's normal SelectionChanged protection.
    saved_prompt = "把这段内容整理成三点。"
    draft_prompt = saved_prompt + "\n并保留未确定事项。"
    client.set_value("StarterModulePromptSetting", draft_prompt)
    client.click("NewStarterModuleButton")
    assert client.req("value", "StarterModuleSelectionFeedback")["value"] == (
        "当前编辑稿尚未保存。请先保存或放弃编辑后再新建模块。")
    actual_draft_prompt = _starter_prompt(client)
    assert actual_draft_prompt == draft_prompt, (
        "Blocked new starter creation changed the draft prompt. "
        f"expected={draft_prompt!r}, actual={actual_draft_prompt!r}")
    client.popup_select("StarterModulePicker", "organize")
    assert client.req("value", "StarterModuleSelectionFeedback")["value"] == (
        "当前编辑稿尚未保存。请先保存或放弃编辑后再切换模块。")
    actual_draft_prompt = _starter_prompt(client)
    assert actual_draft_prompt == draft_prompt, (
        "Blocked starter selection changed the draft prompt. "
        f"expected={draft_prompt!r}, actual={actual_draft_prompt!r}")

    # Immediate pinning is allowed while the text draft remains unsaved. The
    # refreshed saved snapshot must retain that pin state when the text draft
    # is discarded, rather than restoring the value from before the toggle.
    client.toggle("StarterPinnedSetting")
    _wait(lambda: not next(item["Pinned"] for item in run.get(starters_path)["Custom"] if item["Id"] == custom_id))
    client.click("DiscardStarterModuleButton")
    custom = next(item for item in run.get(starters_path)["Custom"] if item["Id"] == custom_id)
    assert not client.toggle_state("StarterPinnedSetting")["isOn"] and not custom["Pinned"], (
        "Discarding a text draft restored an earlier pin state")
    assert client.req("value", "StarterModulePromptSetting")["value"] == saved_prompt == custom["Prompt"], (
        "Discarding a text draft changed the saved shortcut prompt")
    client.toggle("StarterPinnedSetting")
    _wait(lambda: next(item["Pinned"] for item in run.get(starters_path)["Custom"] if item["Id"] == custom_id))

    client.click("TextSettingsSectionItem")
    client.req("scroll-into-view", "ChatAttachMaxCharsSetting", "center")
    client.set_value("ChatAttachMaxCharsSetting", "15001")
    assert client.req("value", "ChatAttachMaxCharsSetting")["value"] in ("15001", 15001), "attachment text limit must be editable"
    client.click("HeaderSaveSettingsButton")
    _wait(lambda: run.get(root / "local-chat" / "data" / "settings.json")["chat_attachments"]["max_chars_per_file"] == 15001)

    client.resize(570, 740)
    client.click("ChatModeItem")
    # Clearing a restored draft stays on its detail page. Keep that draft
    # intact and use the same New action a user takes to reach the home page.
    draft = client.req("value", "MessageInput")["value"]
    assert draft and "ChatDraftDetails" in client.req("rects")["bounds"]
    client.click("NewSessionButton")
    _wait(lambda: "NewHomeShortcut" in client.req("rects")["bounds"])
    assert client.req("selected", "SessionPicker")["id"] != original_session_id
    custom_button = "StarterModule_" + custom_id

    def check_pinned_starter():
        # If the recent chat and actions share one row, the pinned entry must
        # lead the overflow menu. Test the actual prompt before growing the window.
        bounds = client.req("rects")["bounds"]
        assert "ResumeRecentChat" in bounds and "NewHomeShortcut" in bounds
        if custom_button not in bounds:
            assert "MoreStarterModules" in bounds and not any(key.startswith("StarterModule_") for key in bounds)
            client.click("MoreStarterModules")
            _wait(lambda: custom_button in client.req("interactive-rects")["bounds"])
            menu = client.req("interactive-rects")["bounds"]
            assert menu[custom_button]["y"] == min(r["y"] for key, r in menu.items() if key.startswith("StarterModule_"))
            client.click(custom_button)
            _wait(lambda: client.req("value", "MessageInput")["value"].strip() == saved_prompt)
            client.set_value("MessageInput", "")
            layout = "overflow"
        else:
            assert bounds[custom_button]["x"] == min(r["x"] for key, r in bounds.items() if key.startswith("StarterModule_"))
            layout = "inline"
        # On the same narrow column with sufficient height the pinned card must
        # be inline, not just present somewhere in an overflow flyout.
        client.resize(570, 960, allow_offscreen=True)
        bounds = client.req("rects")["bounds"]
        assert custom_button in bounds and "StarterModule_organize" in bounds
        assert bounds[custom_button]["x"] == min(r["x"] for key, r in bounds.items() if key.startswith("StarterModule_"))
        return layout

    narrow = check_pinned_starter()

    client.stop()
    client.history = False
    client.preserve_reading = True
    client.start(preserve_settings=True)
    wait_for_workspace(client)
    client.resize(570, 740)
    client.click("ChatModeItem")
    assert check_pinned_starter() == narrow, "pinned shortcut layout changed after restart"
    client.select("SessionPicker", original_session_id)
    run.wait_value(client, "MessageInput", draft)
    assert "ChatDraftDetails" in client.req("rects")["bounds"]
    _open_instruction(client)
    _wait(lambda: client.req("value", "ChatInstructionSetting")["value"] == first_instruction)
    assert run.get(root / "local-chat" / "data" / "settings.json")["chat_attachments"]["max_chars_per_file"] == 15001
    return {
        "instructions": {
            "isolated": True,
            "presetDeletionKeptSnapshot": True,
            "firstSessionId": original_session_id,
            "secondSessionId": "chat-history",
            "stored": {item["id"]: item.get("systemInstruction", "") for item in run.get(sessions_path)["sessions"]},
            "displayed": client.req("value", "ChatInstructionSetting")["value"],
        },
        "starterOrdering": {
            "customId": custom_id,
            "pinnedFirstNarrow": True,
            "shortWindow": narrow, "tallWindow": "inline",
            "draftKeepsPromptOnBlockedNewAndSwitch": True,
            "discardKeepsImmediatePinState": True,
            "restart": True,
        },
        "attachmentLength": {"value": 15001, "restart": True},
    }
