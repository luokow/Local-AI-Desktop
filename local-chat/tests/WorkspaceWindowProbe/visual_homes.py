"""Open the actual home editor, cancel, apply, switch workspace and reopen."""
import time
import run
from operations import wait_for_workspace
from footer_actions import open_settings, wait_until


def panel_position(client, key, dx=0, dy=0):
    """Check the visible panel, the first XAML hit on its handle and the field beneath."""
    time.sleep(.32)
    result = client.req("panel-state", key)
    root, box = result["root"], result["panel"]
    assert result["gripHit"] and result["fieldHit"], (key, "unreachable handle or field", result)
    for axis, size, delta in (("x", "w", dx), ("y", "h", dy)):
        free = root[size] - box[size]
        assert abs(box[axis] - free / 2 - delta) <= 2, (key, axis, delta, result)
    return result


def move_panel(client, key, dx, dy):
    client.req("panel-drag", key, f"{dx},{dy}")
    return panel_position(client, key, dx, dy)


def verify(client, root, out):
    data = root / "local-chat/data"
    prefs = data / "appearance.json"
    reading = data / "reading-layout.json"
    initial = run.get(prefs)
    positions = {}
    offset = (92, -56)
    def open_editor():
        # The pencil stays out of the title until the user reaches it.
        if "EditWorkspaceHome" not in client.req("rects")["bounds"]:
            for _ in range(80):
                if client.move_focus("previous")["id"] == "EditWorkspaceHome":
                    break
            else:
                raise AssertionError("Home editor is not reachable by keyboard")
        client.click("EditWorkspaceHome")
        wait_until(client, lambda: client.info("HomeTitle")["enabled"])
    def check_title(expected):
        wait_until(client, lambda: client.req("value", "ChapterTitle")["value"] == expected)
    def home(page, heading, cancel=False):
        client.click("ImageDockButton" if page == "Image" else page + "ModeItem")
        bounds = client.req("rects")["bounds"]
        if page == "Video" and "VideoStudioHeader" in bounds:
            assert "StudioCanvasLabel" in bounds and "VideoStudioEmptyPreview" in bounds
            old = None
        else:
            old = client.req("value", "ChapterTitle")["value"]
        open_editor()
        if cancel:
            positions["default"] = panel_position(client, "HomeTitle")
            positions["moved"] = move_panel(client, "HomeTitle", *offset)
            panel_position(client, "CancelWorkspaceHome", *offset)
        elif page == "Chat":
            positions["reopened"] = panel_position(client, "HomeTitle", *offset)
        elif page == "Hanhua":
            clipped = client.req("panel-state", "HomeTitle")
            card, viewport = clipped["panel"], clipped["root"]
            assert clipped["gripHit"] and clipped["fieldHit"] and card["x"] >= 0, clipped
            assert card["x"] + card["w"] <= viewport["w"] + 1, clipped
            positions["narrow"] = clipped
        client.set_value("HomeTitle", heading)
        check_title(heading)
        if page == "Chat":
            client.select("HomeArtwork", "coast")
            client.select("HomeImagePlacement", "background")
            client.req("set", "HomeOpacity", "32")
        if cancel:
            assert run.get(prefs) == initial
            client.click("CancelWorkspaceHome")
            check_title(old)
            assert run.get(prefs) == initial
            return
        client.click("ApplyWorkspaceHome")
        key = page.lower()
        wait_until(client, lambda: run.get(prefs)["PageTextOverrides"][key]["Heading"] == heading)
        check_title(heading)
        if page == "Chat":
            client.shot(out / "home-background.png")
            art = run.get(prefs)["WorkspaceArtworkOverrides"][key]
            assert art["ArtworkId"] == "coast" and art["Placement"] == "background" and abs(art["Opacity"] - .32) < .001, art
    home("Chat", "取消的预览", cancel=True)
    # A native dialog has its own popup host, different from the home flyout.
    client.req("sample-dialog", "safe")
    positions["dialog"] = panel_position(client, "IndependentDraft")
    positions["dialogMoved"] = move_panel(client, "IndependentDraft", -75, 38)
    assert client.req("dialog-choice", "cancel")["result"] == "None"
    # Only the button label is a settings draft. A newer title saved from the
    # home editor must survive both a later settings save and a restart.
    open_settings(client, "AppearanceSettingsSectionItem", "PageTextWorkspace")
    client.select("PageTextWorkspace", "chat")
    client.set_value("PageTextAction", "提问")
    client.click("CloseSettingsButton")
    assert run.get(prefs) == initial
    home("Chat", "写一段故事")
    saved_home = run.get(prefs)
    open_settings(client, "AppearanceSettingsSectionItem", "PageTextWorkspace")
    client.select("PageTextWorkspace", "chat")
    assert client.req("value", "PageTextHeading")["value"] == "写一段故事"
    assert client.req("value", "PageTextAction")["value"] == "提问"
    client.click("SavePageText")
    client.click("CloseSettingsButton")
    saved_button = run.get(prefs)
    assert saved_button["PageTextOverrides"] == saved_home["PageTextOverrides"]
    assert saved_button["WorkspaceArtworkOverrides"] == saved_home["WorkspaceArtworkOverrides"]
    assert saved_button["ButtonTextOverrides"]["chat"]["Action"] == "提问"
    home("Video", "准备下一镜")
    home("Image", "画一座灯塔")
    client.resize(500, 720)
    home("Hanhua", "核对译名")
    client.stop()
    client.preserve_reading = True
    client.start(preserve_settings=True)
    wait_for_workspace(client)
    client.resize(960, 740)
    for page, title in (("Image", "画一座灯塔"), ("Hanhua", "核对译名"), ("Video", "准备下一镜"), ("Chat", "写一段故事")):
        client.click("ImageDockButton" if page == "Image" else page + "ModeItem")
        check_title(title)
    cfg = run.get(prefs)
    assert list(cfg["WorkspaceArtworkOverrides"]) == ["chat"] and cfg["PaletteId"] == initial["PaletteId"]
    assert cfg["ArtworkId"] == initial["ArtworkId"]
    assert cfg["ButtonTextOverrides"] == saved_button["ButtonTextOverrides"]
    assert cfg["WorkspaceArtworkOverrides"] == saved_home["WorkspaceArtworkOverrides"]
    client.req("sample-dialog", "safe")
    positions["dialogRestart"] = panel_position(client, "IndependentDraft", -75, 38)
    client.click("CenterFloatingPanel")
    panel_position(client, "IndependentDraft")
    assert client.req("dialog-choice", "cancel")["result"] == "None"
    open_editor()
    positions["restart"] = panel_position(client, "HomeTitle", *offset)
    assert client.focus("FloatingPanelGrip")["id"] == "FloatingPanelGrip"
    client.window_key(run.con.VK_LEFT)
    panel_position(client, "HomeTitle", offset[0] - 16, offset[1])
    client.window_key(run.con.VK_HOME)
    positions["reset"] = panel_position(client, "HomeTitle")
    client.select("HomeArtwork", "follow")
    client.click("ApplyWorkspaceHome")
    wait_until(client, lambda: not run.get(prefs)["WorkspaceArtworkOverrides"])
    check_title("写一段故事")
    return {"homes": cfg["PageTextOverrides"], "background": cfg["WorkspaceArtworkOverrides"],
            "noWriteOnCancel": True, "followPreservesTitle": True, "floatingPanels": positions}

