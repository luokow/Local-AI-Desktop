"""Test the three landing pages via controls in the installed window."""
from footer_actions import open_settings
from operations import wait_for_workspace

PAGES = {"chat": ("ChatModeItem", "ChatWorkspaceStatus"),
         "video": ("VideoModeItem", "VideoJobStatus"),
         "hanhua": ("HanhuaModeItem", "HanhuaJobStatus")}


def read(client, control):
    return client.req("value", control)["value"]


def verify(client, root):
    client.resize(944, 732)
    open_settings(client, "StarterSettingsSectionItem", "StarterPinnedSetting")
    assert client.req("contains", "未置顶")["contains"], "the pin switch must have a Chinese off label"
    for width in (944, 540):
        client.resize(width, 732)
        client.req("scroll-into-view", "StarterPinnedSetting", "center")
        bounds = client.req("rects")["bounds"]
        toggle = bounds["StarterPinnedSetting"]
        for button in ("MoveStarterModuleUpButton", "MoveStarterModuleDownButton"):
            assert bounds[button]["y"] >= toggle["y"] + toggle["h"], (width, button, toggle, bounds[button])
    client.toggle("StarterPinnedSetting")
    assert client.req("contains", "已置顶")["contains"]
    client.toggle("StarterPinnedSetting")
    client.resize(944, 732)
    client.click("CloseSettingsButton")
    open_settings(client, "AppearanceSettingsSectionItem", "PageTextWorkspace")
    original = {}
    for key in PAGES:
        client.select("PageTextWorkspace", key)
        original[key] = read(client, "PageTextHeading")
        for control, value in (("Section", key.upper()), ("Heading", "首页 " + key),
                               ("Description", "本页说明 " + key), ("Idle", "当前空闲 " + key)):
            client.set_value("PageText" + control, value)
        client.click("SavePageText")
    client.click("CloseSettingsButton")

    def inspect(width):
        client.resize(width, 732)
        labels = {}
        for key, (selector, status) in PAGES.items():
            client.click(selector)
            assert read(client, "ChapterTitle") == "首页 " + key
            assert read(client, "ChapterSubtitle") == "本页说明 " + key
            assert read(client, "SectionLabel") == key.upper()
            assert read(client, status) == "当前空闲 " + key, (key, read(client, status))
            labels[key] = client.req("rects")["bounds"][status]
        for axis in ("x", "y"):
            values = [r[axis] for r in labels.values()]
            assert max(values) - min(values) <= 2, (width, axis, labels)
        client.click("HanhuaMoreButton")
        assert client.info("HanhuaMoreGlossaryItem")["enabled"]
        assert client.info("HanhuaMoreOptionsItem")["enabled"]
        client.click("HanhuaMoreGlossaryItem")
        assert "HanhuaGlossaryText" in client.req("rects")["bounds"], "More must open the current task's editable glossary"
        client.click("HanhuaMoreButton")
        client.click("HanhuaMoreGlossaryItem")
        client.click("HanhuaMoreButton")
        client.click("HanhuaMoreOptionsItem")
        assert client.info("HanhuaKind")["expanded"], "task options must open the available translation types"
        client.req("collapse", "HanhuaKind")
        return labels

    wide = inspect(944)
    narrow = inspect(540)
    client.stop()
    client.history = False
    client.preserve_reading = True
    client.start(preserve_settings=True)
    wait_for_workspace(client)
    inspect(944)
    open_settings(client, "AppearanceSettingsSectionItem", "PageTextWorkspace")
    client.select("PageTextWorkspace", "video")
    client.set_value("PageTextSection", "")
    client.click("SavePageText")
    client.click("CloseSettingsButton")
    client.click("VideoModeItem")
    assert "SectionLabel" not in client.req("rects")["bounds"], "empty section still occupies a line"
    open_settings(client, "AppearanceSettingsSectionItem", "PageTextWorkspace")
    client.select("PageTextWorkspace", "video")
    client.click("ResetPageText")
    client.click("CloseSettingsButton")
    assert read(client, "ChapterTitle") == original["video"]
    client.click("ChatModeItem")
    assert read(client, "ChapterTitle") == "首页 chat", "reset affected another workspace"
    return {"defaultHeadings": original, "wide": wide, "narrow": narrow, "restart": True,
            "hideField": True, "resetOnlySelected": True, "pinLabel": "未置顶"}
