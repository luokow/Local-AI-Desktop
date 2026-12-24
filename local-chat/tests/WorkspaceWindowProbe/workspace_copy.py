"""Test the three landing pages via controls in the installed window."""
from footer_actions import open_settings
from geometry import contains
from operations import wait_for_workspace

PAGES = {"chat": ("ChatModeItem", "ChatWorkspaceStatus"),
         "video": ("VideoModeItem", "VideoJobStatus"),
         "hanhua": ("HanhuaModeItem", "HanhuaJobStatus")}


def read(client, control):
    return client.req("value", control)["value"]


def _overlaps(left, right):
    return (left["x"] < right["x"] + right["w"]
            and right["x"] < left["x"] + left["w"]
            and left["y"] < right["y"] + right["h"]
            and right["y"] < left["y"] + left["h"])


def check_pin_layout(layout, width, expected_on):
    expected_text = "已置顶" if expected_on else "未置顶"
    assert layout["isOn"] is expected_on, (width, expected_on, layout)
    assert layout["stateText"] == expected_text, (width, expected_text, layout)
    assert contains(layout["toggle"], layout["state"], tolerance=1), (width, "state clipped", layout)
    assert not _overlaps(layout["state"], layout["track"]), (width, "state overlaps track", layout)
    if layout["header"] is not None:
        assert not _overlaps(layout["state"], layout["header"]), (width, "state overlaps header", layout)
    for button in layout["orderingButtons"].values():
        assert not _overlaps(layout["state"], button), (width, "state overlaps sort button", layout)
        assert button["y"] >= layout["state"]["y"] + layout["state"]["h"], (width, "sort button precedes state", layout)
    return layout


def verify(client, root):
    client.resize(944, 732)
    open_settings(client, "StarterSettingsSectionItem", "StarterPinnedSetting")
    assert client.req("contains", "未置顶")["contains"], "the pin switch must have a Chinese off label"
    pin_layouts = {}
    for width in (944, 540):
        client.resize(width, 732)
        client.req("scroll-into-view", "StarterPinnedSetting", "center")
        bounds = client.req("rects")["bounds"]
        toggle = bounds["StarterPinnedSetting"]
        for button in ("MoveStarterModuleUpButton", "MoveStarterModuleDownButton"):
            assert bounds[button]["y"] >= toggle["y"] + toggle["h"], (width, button, toggle, bounds[button])
        off = client.req("starter-pin-layout", "StarterPinnedSetting")
        pin_layouts[str(width)] = {"off": check_pin_layout(off, width, False)}
        client.toggle("StarterPinnedSetting")
        assert client.req("contains", "已置顶")["contains"]
        on = client.req("starter-pin-layout", "StarterPinnedSetting")
        pin_layouts[str(width)]["on"] = check_pin_layout(on, width, True)
        client.toggle("StarterPinnedSetting")
    client.resize(944, 732)
    client.click("CloseSettingsButton")
    open_settings(client, "AppearanceSettingsSectionItem", "PageTextWorkspace")
    client.select("PageTextWorkspace", "chat")
    original_chat = read(client, "PageTextHeading")
    draft_heading = "尚未保存的对话标题 "
    client.set_value("PageTextHeading", draft_heading)
    client.select("WorkspaceArtworkWorkspacePicker", "video")
    assert read(client, "PageTextHeading") == draft_heading, "Changing artwork target discarded the text draft"
    client.select("WorkspaceArtworkPicker", "cinema")
    client.select("WorkspaceArtworkWorkspacePicker", "chat")
    client.select("PageTextWorkspace", "hanhua")
    client.click("AppearancePresetCoast")
    assert client.req("selected", "WorkspaceArtworkPicker")["id"] == "coast", "A visited but unedited workspace stopped following the theme"
    client.set_value("WorkspaceArtworkOpacity", "32")
    client.popup_select("AppearanceArtworkPicker", "folio")
    assert client.req("selected", "WorkspaceArtworkPicker")["id"] == "folio"
    client.select("WorkspaceArtworkWorkspacePicker", "hanhua")
    client.select("WorkspaceArtworkWorkspacePicker", "chat")
    assert client.req("selected", "WorkspaceArtworkPicker")["id"] == "folio"
    assert float(read(client, "WorkspaceArtworkOpacity")) == 32, "Following a new global image discarded the opacity edit"
    client.select("WorkspaceArtworkWorkspacePicker", "video")
    client.select("PageTextWorkspace", "chat")
    assert read(client, "PageTextHeading") == draft_heading
    assert client.req("selected", "WorkspaceArtworkPicker")["id"] == "cinema"
    client.click("ResetPageText")
    assert read(client, "PageTextHeading") == original_chat
    assert client.req("selected", "WorkspaceArtworkPicker")["id"] == "cinema", "Resetting text replaced the artwork draft"
    original = {}
    for key in PAGES:
        client.select("PageTextWorkspace", key)
        original[key] = read(client, "PageTextHeading")
        for control, value in (("Section", key.upper()), ("Heading", "首页 " + key),
                               ("Description", "本页说明 " + key), ("Idle", "当前空闲 " + key)):
            client.set_value("PageText" + control, value)
        client.click("SavePageText")
    client.click("CloseSettingsButton")

    def inspect(width, height=732, *, require_section=False):
        client.resize(width, height, allow_offscreen=width > 960 or height > 740)
        labels = {}
        for key, (selector, status) in PAGES.items():
            client.click(selector)
            assert read(client, "ChapterTitle") == "首页 " + key
            assert read(client, "ChapterSubtitle") == "本页说明 " + key
            # The shared landing deliberately hides the optional kicker when
            # the introduction is shallow, keeping the title and composer
            # intact.  Verify the customized text where the available space
            # requires it, while retaining the normal-size title, subtitle
            # and status checks below.
            bounds = client.req("rects")["bounds"]
            if require_section:
                assert "SectionLabel" in bounds, (width, height, key, bounds)
            if "SectionLabel" in bounds:
                assert read(client, "SectionLabel") == key.upper()
            assert read(client, status) == "当前空闲 " + key, (key, read(client, status))
            labels[key] = bounds[status]
            host = bounds[{"chat": "ChatContentHost", "video": "VideoModeHost", "hanhua": "HanhuaModeHost"}[key]]
            assert host["y"] <= labels[key]["y"] <= host["y"] + 18, (key, host, labels[key])
        # The welcome chat has no session toolbar. The two media workspaces do.
        values = [r["x"] for r in labels.values()]
        assert max(values) - min(values) <= 2, (width, labels)
        assert abs(labels["video"]["y"] - labels["hanhua"]["y"]) <= 2, (width, labels)
        if "HanhuaMoreButton" not in bounds:
            assert all(key in bounds for key in ("HanhuaGlossaryQuickButton", "HanhuaGameSegment", "HanhuaImageSegment"))
            client.click("HanhuaComposerMoreButton")
            client.click("HanhuaComposerGlossaryMenuItem")
            assert "HanhuaGlossaryText" in client.req("rects")["bounds"]
            client.click("CloseHanhuaGlossary")
            assert "HanhuaGlossaryText" not in client.req("rects")["bounds"]
            return labels
        client.click("HanhuaMoreButton")
        assert client.info("HanhuaMoreGlossaryItem")["enabled"]
        assert client.info("HanhuaMoreOptionsItem")["enabled"]
        client.click("HanhuaMoreGlossaryItem")
        assert "HanhuaGlossaryText" in client.req("rects")["bounds"], "More must open the current task's editable glossary"
        client.click("CloseHanhuaGlossary")
        assert "HanhuaGlossaryText" not in client.req("rects")["bounds"]
        client.click("HanhuaMoreButton")
        client.click("HanhuaMoreOptionsItem")
        assert client.info("HanhuaKind")["expanded"], "task options must open the available translation types"
        client.req("collapse", "HanhuaKind")
        return labels

    spacious = inspect(1720, 1026, require_section=True)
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
    return {"defaultHeadings": original, "spacious": spacious, "wide": wide, "narrow": narrow, "restart": True,
            "hideField": True, "resetOnlySelected": True, "pinLabel": "未置顶",
            "pinLayouts": pin_layouts}
