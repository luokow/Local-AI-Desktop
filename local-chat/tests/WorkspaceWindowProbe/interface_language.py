"""Exercise the General language selector and the next real application launch."""

import re
from pathlib import Path

from footer_actions import open_settings
from operations import wait_for_workspace
from window_layout import normal_close


def verify(client, root, out):
    preference = Path(root) / "local-chat/data/ui-language.txt"
    picker = "InterfaceLanguagePicker"
    def general():
        open_settings(client, "GeneralSettingsSectionItem", picker)
        return client.info(picker)["accessibleName"]

    def reopen():
        client.click("CloseSettingsButton")
        normal_close(client)
        client.history = False
        client.start(preserve_settings=True)
        wait_for_workspace(client)

    assert general() == "界面语言"
    assert client.req("selected", picker)["id"] == "zh-CN"
    client.click("AppearanceSettingsSectionItem")
    client.select("PageTextWorkspace", "chat")
    heading = "我的中文标题 · Project 7"
    client.set_value("PageTextHeading", heading)
    client.click("SavePageText")
    client.click("GeneralSettingsSectionItem")
    client.popup_select(picker, "en-US")
    assert preference.read_text(encoding="utf-8").strip() == "en-US"
    reopen()
    assert general() == "Interface language"
    assert client.req("selected", picker)["id"] == "en-US"
    assert client.req("value", "SettingsPageTitle")["value"] == "Settings"
    captions = client.req("displayed-captions")
    assert "Interface language" in captions and "Back to workspace" in captions, captions
    assert "Same action as Save above." not in " ".join(captions)
    assert client.info("CloseSettingsButton")["accessibleName"] == "Back to workspace"
    labels = client.req("settings-layout")["tabLabels"]
    assert len(labels) == 8 and all(value and not re.search(r"[\u3400-\u9fff]", value) for value in labels.values()), labels
    assert [labels[k + "SettingsSectionItem"] for k in ("Text", "Video", "Hanhua", "Image")] == [
        "Text models", "Video models", "Translation models", "Image models"], labels
    rects = client.req("rects")["bounds"]
    strip, last = rects["SettingsSelectorHost"], rects["ImageSettingsSectionItem"]
    assert last["x"] + last["w"] <= strip["x"] + strip["w"] + 1, (strip, last)
    from image_generation import pressed
    pressed(client, "ImageSettingsSectionItem")
    assert client.req("settings-layout")["selectedTab"] == "ImageSettingsSectionItem"
    pressed(client, "GeneralSettingsSectionItem")
    client.shot(out / "english-general.png")
    client.click("CloseSettingsButton")
    for nav, content, expected_workspace in (
        ("ChatModeItem", "ChatComposerSurface", "Chat"),
        ("VideoModeItem", "StudioHomePrompt", "Video"),
        ("HanhuaModeItem", "SourceHint", "Translation"),
    ):
        client.click(nav)
        # Welcome pages no longer expose a session picker as a selectable
        # control. Cross-check the visible rail selection with each workspace's
        # real input surface instead of observing that hidden selector.
        selected = client.req("selected", "ModeSelector")
        assert selected["selectedElementId"] == nav, selected
        assert content in client.req("rects")["bounds"], (nav, content)
        client.resize(960, 740)
        compact = client.req("rects")["bounds"]
        assert content in compact and compact[content]["w"] > 0, (nav, content, compact)
        client.resize(1290, 820, allow_offscreen=True)
        label = nav.removesuffix("ModeItem") + "RailLabel"
        assert label in client.req("rects")["bounds"], label
        assert client.req("value", label)["value"] == expected_workspace, nav
        if nav == "ChatModeItem":
            assert client.req("value", "ChapterTitle")["value"] == heading
            assert "MoreActionsButton" in compact and "SessionPicker" not in compact
        else:
            selector = nav.removesuffix("ModeItem") + "SessionPicker"
            action = "BeginVideoStudio" if nav == "VideoModeItem" else "BeginHanhuaStudio"
            assert action in compact and selector not in compact
            visible_title = client.req("value", "ChapterTitle")["value"]
            assert re.search(r"[A-Za-z]", visible_title) and not re.search(r"[\u3400-\u9fff]", visible_title), (nav, visible_title)
    # Images selects a workspace. Back restores the previous selection.
    selected_before_image = client.req("selected", "ModeSelector")["selectedElementId"]
    client.resize(1290, 820, allow_offscreen=True)
    assert client.req("value", "ImageDockLabel")["value"] == "Images"
    assert "Ctrl+4" in client.info("ImageDockButton")["tooltip"]
    client.click("ImageDockButton")
    assert client.req("selected", "ModeSelector")["selectedElementId"] == "ImageDockButton"
    home = client.req("rects")["bounds"]
    assert "ImageHistory" not in home and "ImageStatus" not in home and "ImageBack" in home
    assert client.info("ImageParameters")["accessibleName"] == "Parameters"
    if "NewSessionButton" in home:
        assert client.info("NewSessionButton")["accessibleName"] == "New image"
    else:
        client.click("ImageHomeMore")
        assert client.info("StudioHomeNew")["label"] == "New image"
        client.click("StudioHomeNew")
    client.click("ImageBack")
    assert client.req("selected", "ModeSelector")["selectedElementId"] == selected_before_image
    assert general() == "Interface language"
    client.resize(500, 720)
    client.popup_select("CompactSettingsPagePicker", "ImageSettingsSectionItem")
    assert client.info("EditImageDefaults")["label"] == "Edit parameters"
    assert client.info("EditImageBlankDefaults")["label"] == "Save"
    assert client.info("EditImageBlankDefaults")["accessibleName"] == "Save new draft defaults"
    assert client.info("BlankImageWidth")["accessibleName"] == "Width (px)"
    client.popup_select("CompactSettingsPagePicker", "StarterSettingsSectionItem")
    assert client.info("StarterModulePicker")["accessibleName"] == "Current shortcut"
    client.shot(out / "english-compact.png")
    client.resize(960, 740)
    assert client.req("settings-layout")["selectedTab"] == "StarterSettingsSectionItem"
    client.resize(500, 720)
    client.popup_select("CompactSettingsPagePicker", "GeneralSettingsSectionItem")
    client.popup_select(picker, "zh-CN")
    assert preference.read_text(encoding="utf-8").strip() == "zh-CN"
    reopen()
    assert general() == "界面语言"
    client.click("CloseSettingsButton")
    client.click("ChatModeItem")
    assert client.req("value", "ChapterTitle")["value"] == heading
    client.resize(1210, 780, allow_offscreen=True)
    assert client.req("value", "ImageDockLabel")["value"] == "生图"
    return {"languages": ["zh-CN", "en-US", "zh-CN"], "englishTabs": labels, "customHeadingPreserved": True}
