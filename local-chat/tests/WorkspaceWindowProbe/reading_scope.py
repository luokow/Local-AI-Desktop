"""Verify Reading and layout reset scopes against an isolated real window.

The settings panel saves these preferences immediately.  This probe therefore
compares the serialized reading-layout file after each normal UI action rather
than assuming the visual grouping defines the storage boundary.
"""

from pathlib import Path
import time

import run
from footer_actions import open_settings, wait_until


READING = {
    "BodyFontSize": 18,
    "InputFontSize": 19,
    "UiFontSize": 20,
    "LineSpacingPercent": 125,
    "ManualInputRatio": .48,
    "VideoPreviewActualSize": True,
    "LogWrap": False,
    "LogFollow": False,
    "CompactDensity": True,
    "ShowStatusBadges": False,
    "ChatReadingWidth": 0,
    "WrapCode": False,
    "WideSettings": False,
    "Workspaces": {
        "ChatVisible": True,
        "VideoVisible": True,
        "HanhuaVisible": True,
        "ChatCtrlEnter": True,
        "VideoCtrlEnter": True,
        "RecentCount": 12,
        "Pins": ["chat/chat-history"],
        "HistoryOrder": ["video/video-same-title", "video/video-history"],
    },
}


def seed(root: Path):
    """Provide non-default values for every reset boundary."""
    run.put(root / "local-chat" / "data" / "reading-layout.json", READING)


def _layout_path(root: Path) -> Path:
    return root / "local-chat" / "data" / "reading-layout.json"


def _read_layout(root: Path) -> dict:
    return run.get(_layout_path(root))


def _wait_layout(root: Path, predicate, label: str) -> dict:
    layout = None
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        try:
            layout = _read_layout(root)
        except (OSError, ValueError):
            time.sleep(.06)
            continue
        if predicate(layout):
            return layout
        time.sleep(.06)
    raise AssertionError(f"reading layout did not persist {label}; last read = {layout}")


def _assert_workspace_unchanged(layout: dict, expected: dict):
    if layout.get("Workspaces") != expected:
        raise AssertionError(
            f"Reading reset changed General-owned workspace preferences: {layout.get('Workspaces')}")


def verify(client, root: Path):
    """Exercise shared height, selected-page, and whole-layout restores."""
    open_settings(client, "ReadingSettingsSectionItem", "ReadingBodyFontSizeSetting")
    initial = _read_layout(root)
    workspace_preferences = initial.get("Workspaces")
    if (initial.get("ManualInputRatio"), initial.get("ChatReadingWidth"),
            initial.get("WideSettings")) != (.48, 0, False):
        raise AssertionError(f"Reading scope fixture did not load as expected: {initial}")
    if not isinstance(workspace_preferences, dict):
        raise AssertionError(f"Reading layout did not preserve a workspace preference object: {initial}")

    # These are deliberate normal-entry mutations.  The initial fixture is
    # non-default, then the panel writes each changed value to its own store.
    client.set_value("ReadingBodyFontSizeSetting", "19")
    client.select("ChatReadingWidthSetting", "720")
    client.toggle("WideSettingsSetting")
    changed = _wait_layout(
        root,
        lambda value: value.get("BodyFontSize") == 19
        and value.get("ChatReadingWidth") == 720
        and value.get("WideSettings") is True,
        "normal Reading settings edits",
    )
    _assert_workspace_unchanged(changed, workspace_preferences)

    # This button owns only the common three-workspace input height.
    client.req("scroll-into-view", "RestoreAutomaticInputHeightButton", "center")
    client.click("RestoreAutomaticInputHeightButton")
    automatic = _wait_layout(
        root,
        lambda value: value.get("ManualInputRatio") is None,
        "automatic shared input height",
    )
    _assert_workspace_unchanged(automatic, workspace_preferences)
    if (automatic["BodyFontSize"], automatic["ChatReadingWidth"], automatic["WideSettings"]) != (19, 720, True):
        raise AssertionError(f"Automatic-height reset leaked into another layout scope: {automatic}")

    # Resetting Settings must leave chat and video/hanhua-only values intact.
    client.req("scroll-into-view", "LayoutWorkspaceSetting", "center")
    client.select("LayoutWorkspaceSetting", "settings")
    client.click("ResetWorkspaceLayoutButton")
    settings_reset = _wait_layout(
        root,
        lambda value: value.get("WideSettings") is False,
        "Settings-page layout reset",
    )
    _assert_workspace_unchanged(settings_reset, workspace_preferences)
    if (settings_reset["BodyFontSize"], settings_reset["ChatReadingWidth"],
            settings_reset["VideoPreviewActualSize"], settings_reset["LogWrap"],
            settings_reset["LogFollow"]) != (19, 720, True, False, False):
        raise AssertionError(f"Settings reset leaked into another page: {settings_reset}")

    # The chat target must reset only the chat-owned width and code wrapping.
    client.select("LayoutWorkspaceSetting", "chat")
    client.click("ResetWorkspaceLayoutButton")
    chat_reset = _wait_layout(
        root,
        lambda value: value.get("ChatReadingWidth") == 1040 and value.get("WrapCode") is True,
        "chat layout reset",
    )
    _assert_workspace_unchanged(chat_reset, workspace_preferences)
    if (chat_reset["BodyFontSize"], chat_reset["WideSettings"],
            chat_reset["VideoPreviewActualSize"], chat_reset["LogWrap"],
            chat_reset["LogFollow"]) != (19, False, True, False, False):
        raise AssertionError(f"Chat reset leaked into global or another-page layout: {chat_reset}")

    # The bottom action deliberately restores every reading/layout preference,
    # while preserving the General-owned workspace controls stored in the same
    # JSON document.
    client.req("scroll-into-view", "ResetReadingLayoutButton", "center")
    client.click("ResetReadingLayoutButton")
    all_defaults = _wait_layout(
        root,
        lambda value: (value.get("BodyFontSize"), value.get("InputFontSize"),
                       value.get("UiFontSize"), value.get("LineSpacingPercent"),
                       value.get("ManualInputRatio"), value.get("CompactDensity"),
                       value.get("ChatReadingWidth"), value.get("WrapCode"),
                       value.get("WideSettings"))
        == (17, 15, 14, 114, None, False, 1040, True, False),
        "whole Reading and layout reset",
    )
    _assert_workspace_unchanged(all_defaults, workspace_preferences)
    if (all_defaults["VideoPreviewActualSize"], all_defaults["LogWrap"],
            all_defaults["LogFollow"], all_defaults["ShowStatusBadges"]) != (False, True, True, True):
        raise AssertionError(f"Whole Reading reset did not restore page-local defaults: {all_defaults}")

    return {
        "sharedHeightResetOnlyClearsManualRatio": True,
        "settingsResetIsScoped": True,
        "chatResetIsScoped": True,
        "wholeReadingResetPreservesWorkspacePreferences": True,
        "selectedPage": client.req("selected", "LayoutWorkspaceSetting")["id"],
    }
