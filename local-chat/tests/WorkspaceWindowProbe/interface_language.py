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
    assert "Interface language" in captions and "Close" in captions, captions
    labels = client.req("settings-layout")["tabLabels"]
    assert len(labels) == 7 and all(value and not re.search(r"[\u3400-\u9fff]", value) for value in labels.values()), labels
    client.shot(out / "english-general.png")
    client.click("CloseSettingsButton")
    for nav, session_picker, default_name in (
        ("ChatModeItem", "SessionPicker", "New chat"),
        ("VideoModeItem", "VideoSessionPicker", "New video"),
        ("HanhuaModeItem", "HanhuaSessionPicker", "New translation task"),
    ):
        client.click(nav)
        selected = client.req("selected", session_picker)
        assert selected["id"] and selected["selected"] == default_name, selected
        assert client.req("header-baselines")["selection"] > 0
        title = client.req("value", "ChapterTitle")["value"]
        if nav == "ChatModeItem":
            assert title == heading, (nav, title)
        else:
            assert re.search(r"[A-Za-z]", title) and not re.search(r"[\u3400-\u9fff]", title), (nav, title)
    assert general() == "Interface language"
    client.resize(500, 720)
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
    return {"languages": ["zh-CN", "en-US", "zh-CN"], "englishTabs": labels, "customHeadingPreserved": True}
