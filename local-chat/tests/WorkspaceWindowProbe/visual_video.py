"""Change a storyboard on an isolated workspace, without submitting a generation."""
from footer_actions import wait_until
from operations import wait_for_workspace
import run
import shutil


def verify(client, root, out):
    def value(key):
        return client.req("value", key)["value"]

    def ready():
        return client.req("interactive-rects")["bounds"]

    def open_cards():
        wait_until(client, lambda: "VideoShotPreviewButton" in client.req("rects")["bounds"])
        client.click("VideoShotPreviewButton")
        wait_until(client, lambda: "VideoStoryboardAction_1" in ready())

    def close(which):
        client.req("dialog-choice", which)
        wait_until(client, lambda: "VideoStoryboardAction_1" not in ready())

    client.click("VideoModeItem")
    client.click("BeginVideoStudio")
    wait_until(client, lambda: "VideoPromptInput" in ready())
    client.resize(980, 760)
    prompt = "做一个18秒的视频，第一镜小猫看向窗外，第二镜小猫走到门边，第三镜小猫推开门。"
    client.set_value("VideoPromptInput", prompt)
    open_cards()
    client.click("VideoStoryboardAddShot")
    wait_until(client, lambda: "VideoStoryboardAction_4" in ready())
    close("cancel")
    assert value("VideoPromptInput") == prompt
    open_cards()
    client.req("expand", "VideoStoryboardDetails_2")
    wait_until(client, lambda: "VideoStoryboardCamera_2" in ready())
    assert client.info("VideoStoryboardShot_1")["canDrag"]
    assert not client.info("VideoStoryboardMoveUp_1")["enabled"]
    client.set_value("VideoStoryboardAction_2", "小猫慢慢穿过门槛")
    client.set_value("VideoStoryboardCamera_2", "侧面跟拍")
    client.set_value("VideoStoryboardTransition_2", "从上一镜自然接拍")
    client.click("VideoStoryboardMoveUp_2")
    client.click("VideoStoryboardCopy_1")
    assert value("VideoStoryboardAction_2") == "小猫慢慢穿过门槛"
    client.click("VideoStoryboardDelete_2")
    close("primary")
    applied = value("VideoPromptInput")
    assert "第 1 镜：小猫慢慢穿过门槛" in applied and "侧面跟拍" in applied, applied
    assert "第 2 镜" in applied and "第 3 镜" in applied and "第 4 镜" not in applied, applied
    # The rendered text is identical before and after this edit. Losing the
    # per-shot metadata would go undetected in a text-only save assertion.
    open_cards()
    client.set_value("VideoStoryboardSeconds_1", "7")
    client.set_value("VideoStoryboardSeconds_2", "5")
    close("primary")
    assert value("VideoPromptInput") == applied
    data = root / "local-chat/data/video-sessions.json"
    owner = run.get(data)["activeId"]

    def stored():
        return next(s for s in run.get(data)["sessions"] if s["id"] == owner)

    wait_until(client, lambda: [s["seconds"] for s in (stored().get("storyboardDraft") or {}).get("shots", [])] == [7, 5, 6])
    before = stored()["storyboardDraft"]
    assert [s["action"] for s in before["shots"]] == ["小猫慢慢穿过门槛", "小猫看向窗外", "小猫推开门"]
    # Restoring the exact text must recover the cards even after autosave.
    changed = applied.replace("小猫慢慢穿过门槛", "小猫停在门口")
    client.set_value("VideoPromptInput", changed)
    wait_until(client, lambda: stored()["draftPrompt"] == changed)
    assert not stored().get("storyboardDraft")
    client.set_value("VideoPromptInput", applied)
    wait_until(client, lambda: stored()["draftPrompt"] == applied)
    assert stored().get("storyboardDraft") == before
    client.stop()
    client.start(preserve_settings=True)
    wait_for_workspace(client)
    client.resize(980, 760)
    client.click("VideoModeItem")
    assert value("VideoPromptInput") == applied
    assert run.get(data)["activeId"] == owner and stored().get("storyboardDraft") == before
    open_cards()
    assert [float(value("VideoStoryboardSeconds_" + str(i))) for i in (1, 2, 3)] == [7, 5, 6]
    client.req("expand", "VideoStoryboardDetails_1")
    wait_until(client, lambda: "VideoStoryboardCamera_1" in ready())
    client.req("capture-dialog")
    shutil.copyfile(client.dir / "frame.png", out / "storyboard.png")
    assert value("VideoStoryboardCamera_1") == "侧面跟拍"
    assert value("VideoStoryboardTransition_1") == "从上一镜自然接拍"
    close("cancel")
    client.click("ExpandVideoInputButton")
    client.click("ExpandedShotDetailButton")
    plan = client.req("video-plan")
    actual = plan["actual"]
    assert all(f"第 {n} 镜   {duration} s" in actual for n, duration in enumerate((7, 5, 6), 1)), actual[:180]
    assert "侧面跟拍" in actual and "小猫慢慢穿过门槛" in actual
    client.click("ExpandedEditorCloseButton")
    client.click("VideoJobParametersExpander")
    bounds = client.req("rects")["bounds"]
    for key in ("VideoAspectLandscape", "VideoAspectPortrait", "VideoAspectSquare", "VideoAspectSummary"):
        assert key in bounds, f"visual aspect control missing {key}"
    client.click("VideoAspectPortrait")
    aspect = value("VideoAspectSummary")
    assert "×" in aspect, aspect
    client.shot(out / "video-visual-editing.png")
    return {"storyboardApplied": True, "sameTotalRestored": [7, 5, 6], "textRestoredAfterSave": True,
            "cancel": True, "aspect": aspect}
