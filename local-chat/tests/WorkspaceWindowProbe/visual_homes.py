"""Open the actual home editor, cancel, apply, switch workspace and reopen."""
import time
import run
from operations import wait_for_workspace
from footer_actions import wait_until


def verify(client, root, out):
    data = root / "local-chat/data"
    prefs = data / "appearance.json"
    reading = data / "reading-layout.json"
    initial = run.get(prefs)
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
        client.click(page + "ModeItem")
        bounds = client.req("rects")["bounds"]
        if page == "Video" and "VideoStudioHeader" in bounds:
            assert "StudioCanvasLabel" in bounds and "VideoStudioEmptyPreview" in bounds
            old = None
        else:
            old = client.req("value", "ChapterTitle")["value"]
        open_editor()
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
    home("Chat", "写一段故事")
    home("Video", "准备下一镜")
    client.resize(500, 720)
    home("Hanhua", "核对译名")
    client.stop()
    client.preserve_reading = True
    client.start(preserve_settings=True)
    wait_for_workspace(client)
    client.resize(960, 740)
    for page, title in (("Hanhua", "核对译名"), ("Video", "准备下一镜"), ("Chat", "写一段故事")):
        client.click(page + "ModeItem")
        check_title(title)
    cfg = run.get(prefs)
    assert list(cfg["WorkspaceArtworkOverrides"]) == ["chat"] and cfg["PaletteId"] == initial["PaletteId"]
    assert cfg["ArtworkId"] == initial["ArtworkId"]
    open_editor()
    client.select("HomeArtwork", "follow")
    client.click("ApplyWorkspaceHome")
    wait_until(client, lambda: not run.get(prefs)["WorkspaceArtworkOverrides"])
    check_title("写一段故事")
    return {"homes": cfg["PageTextOverrides"], "background": cfg["WorkspaceArtworkOverrides"],
            "noWriteOnCancel": True, "followPreservesTitle": True}

