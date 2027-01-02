"""Verify page-local footer commands and global settings boundaries in a private root."""

import argparse
import shutil
import time
import traceback
from pathlib import Path

import run
import explorer_probe
from operations import open_folder_from_settings, wait_for_workspace


MEDIA_FIXTURE = run.HERE / "fixtures" / "media" / "neutral-preview.mp4"


def wait_until(client, predicate, seconds=6):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            result = predicate()
        except (RuntimeError, StopIteration):
            result = False
        if result:
            return result
        time.sleep(.1)
    raise AssertionError("Timed out waiting for the requested workspace state")


def enter_studio(run, app, mode):
    from overlay_theme import enter_video_studio
    if mode == "video":
        enter_video_studio(app)
    if mode == "hanhua" and "BeginHanhuaStudio" in app.req("rects")["bounds"]:
        folder = run.picker_root(app.dir) / "校对样例"
        folder.mkdir(exist_ok=True)
        app.click("BeginHanhuaStudio")
        if run.drive_native_folder_picker(app, folder) != "selected":
            raise AssertionError("source picker failed")
        run.wait_value(app, "HanhuaSourcePath", str(folder))


def reveal_preset(client, identifier):
    """Use the user-visible More themes disclosure before addressing a hidden card."""
    if identifier in client.req("rects")["bounds"]:
        return
    client.expand("AppearanceMoreThemesExpander")
    wait_until(client, lambda: identifier in client.req("rects")["bounds"])


def reveal_all_presets(client):
    """Expose the complete gallery through its real disclosure, never test-only scrolling."""
    client.expand("AppearanceMoreThemesExpander")
    wait_until(client, lambda: len([key for key in client.req("rects")["bounds"]
                                    if key.startswith("AppearancePreset")]) > 4)


def selected_id(client, identifier):
    return client.req("selected", identifier)["id"]


def fixture_paths(root):
    output = root / "test-comfy" / "output"
    return output, output / "local-ai" / "history-result.mp4"


def prepare_fixture(root):
    data = root / "local-chat" / "data"
    # The configured shared output must be a child of the selected profile's
    # ComfyUI root, matching the product validator's real constraint.
    output, finished = fixture_paths(root)
    comfy = output.parent
    output.mkdir(parents=True, exist_ok=True)
    finished.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(MEDIA_FIXTURE, finished)

    video_sessions = run.get(data / "video-sessions.json")
    history = next(session for session in video_sessions["sessions"] if session["id"] == "video-history")
    history.update(
        lastOutputPath=str(finished),
        lastStatus="生成完成 history-result.mp4",
    )
    run.put(data / "video-sessions.json", video_sessions)

    # A real Unity translation dump makes only the historical task eligible for
    # catch-up. The untouched empty draft remains the negative case.
    hanhua_source = root / "hanhua-catchup-game"
    (hanhua_source / "UnityPlayer.dll").parent.mkdir(parents=True, exist_ok=True)
    (hanhua_source / "UnityPlayer.dll").touch()
    dump = hanhua_source / "BepInEx" / "Translation" / "zh-CN" / "Text" / "dialogue.txt"
    dump.parent.mkdir(parents=True, exist_ok=True)
    dump.write_text("未补译的测试文本", encoding="utf-8")
    hanhua_sessions_path = data / "hanhua-sessions.json"
    hanhua_sessions = run.get(hanhua_sessions_path)
    historical = next(session for session in hanhua_sessions["sessions"] if session["id"] == "hanhua-history")
    historical["sourcePath"] = str(hanhua_source)
    run.put(hanhua_sessions_path, hanhua_sessions)
    # The interrupted run used the cloud. Its saved editor draft now selects
    # local, and a different empty task is active when the application opens.
    run.put(data / "hanhua-jobs.json", {"schema_version": 1, "jobs": [{
        "id": historical["jobId"], "kind": "game", "engine": "aliyun",
        "status": "interrupted", "phase": "translate", "source_path": str(hanhua_source),
        "output_path": str(hanhua_source), "done": 1, "total": 2,
        "started_utc": "2026-12-05T07:00:00Z", "updated_utc": "2026-12-05T07:01:00Z",
    }]})

    profiles_path = root / "runtime" / "video-model-profiles.json"
    profiles = run.get(profiles_path)
    profiles["profiles"][0]["Service"].update(
        comfyUiRoot=str(comfy),
        outputDirectory=str(output),
    )
    run.put(profiles_path, profiles)
    return output, finished


def menu_item(client, opener, item, label):
    client.click(opener)
    if opener == "MoreActionsButton":
        client.expose_chat_menu_item(item)
    details = wait_until(client, lambda: client.info(item))
    assert details["control"] == "MenuFlyoutItem", details
    assert details["enabled"], details
    assert details["label"] == label, details
    return details


def open_settings(client, section, focus):
    client.click("SettingsButton")
    client.click(section)
    client.req("scroll-into-view", focus, "center")


def verify_menus(client, root, out, receipt):
    client.click("ChatModeItem")
    client.select("SessionPicker", "chat-history")
    chat_export = menu_item(client, "MoreActionsButton", "ExportConversationButton", "导出对话")
    client.click("ChatModeItem")
    chat_clear = menu_item(client, "MoreActionsButton", "ClearConversationButton", "清空当前会话")
    client.click("ClearConversationButton")
    assert client.req("dialog-choice", "primary")["result"] == "Primary"
    time.sleep(.36)
    sessions_path = root / "local-chat" / "data" / "sessions.json"

    def chat_clear_persisted():
        sessions = run.get(sessions_path)["sessions"]
        current = next(session for session in sessions if session["id"] == "chat-history")
        return current["title"] == "新会话" and not current["history"] and not current["transcript"]

    wait_until(client, chat_clear_persisted)
    retained = next(
        session for session in run.get(sessions_path)["sessions"]
        if session["id"] == "chat-same-title")
    assert retained["history"] and retained["transcript"], (
        "Clearing the current chat also changed another conversation")

    client.click("VideoModeItem")
    enter_studio(run, client, "video")
    video_clear = menu_item(client, "VideoSessionMenuButton", "ClearVideoSessionButton", "清空当前会话")

    client.click("HanhuaModeItem")
    assert selected_id(client, "HanhuaSessionPicker") == "hanhua-empty", (
        "Recovering the interrupted job displaced the selected empty draft")
    assert "HanhuaCatchUpButton" not in client.req("rects")["bounds"]
    enter_studio(run, client, "hanhua")
    empty_hanhua = client.req("rects")["bounds"]
    assert "HanhuaCatchUpButton" not in empty_hanhua, "An empty task cannot resume"
    assert "OpenHanhuaOutputButton" not in empty_hanhua, "An empty task cannot offer a result"
    assert "HanhuaGlossaryQuickButton" in empty_hanhua and client.info("HanhuaGlossaryQuickButton")["enabled"]
    assert "HanhuaGameSegment" in empty_hanhua or "HanhuaKind" in empty_hanhua
    assert "HanhuaComposerMoreButton" not in empty_hanhua
    assert "HanhuaMoreButton" not in empty_hanhua
    client.open_hanhua_glossary()
    assert "HanhuaGlossaryText" in client.req("rects")["bounds"]
    client.click("HanhuaGlossaryClose")
    assert "HanhuaResultToolsButton" not in empty_hanhua
    assert "HanhuaInlineReviewButton" not in empty_hanhua
    assert "HanhuaMoreResultItem" not in client.req("interactive-rects")["bounds"]
    client.select("HanhuaSessionPicker", "hanhua-history")
    eligible_hanhua = wait_until(
        client, lambda: "HanhuaCatchUpButton" in client.req("rects")["bounds"])
    assert client.info("OpenHanhuaOutputButton")["enabled"], (
        "Hanhua footer lost the current-task result action")
    current_hanhua = client.req("rects")["bounds"]
    assert "HanhuaMoreButton" in current_hanhua
    assert "HanhuaResultToolsButton" not in current_hanhua
    assert "HanhuaInlineReviewButton" not in current_hanhua
    assert "CancelHanhuaButton" not in client.req("rects")["bounds"], (
        "An idle Hanhua task exposed a cancellation action")

    client.click("VideoModeItem")
    client.resize(710, 700)
    bounds = client.req("rects")["bounds"]
    assert "VideoComposerMoreButton" in bounds, "Narrow video input lost its overflow entry"
    expand = [key for key in ("ExpandVideoInputButton", "StudioExpandPrompt") if key in bounds]
    assert len(expand) == 1, ("Expected a single visible prompt expand control", expand)
    client.click(expand[0])
    wait_until(client, lambda: "ExpandedEditorText" in client.req("rects")["bounds"])
    client.click("ExpandedEditorCloseButton")
    client.click("VideoComposerMoreButton")
    wait_until(client, lambda: "VideoWorkflowsButton" in client.req("interactive-rects")["bounds"])
    client.shot(out / "video-narrow-overflow.png")
    client.resize(960, 740)

    receipt["menus"] = {
        "chat": {
            "export": chat_export,
            "clear": chat_clear,
            "clearedOnlyCurrentHistory": True,
        },
        "video": {"clear": video_clear, "narrowOverflowKeepsDraftExpand": True},
        "hanhua": {
            "hasGeneralMore": False,
            "emptyDraftHasNoCatchUp": True,
            "eligibleHistoricalTaskShowsCatchUp": bool(eligible_hanhua),
        },
    }


def verify_video_output_scope(client, output, finished, out, receipt):
    client.click("VideoModeItem")
    client.select("VideoSessionPicker", "video-empty")
    empty_bounds = client.req("rects")["bounds"]
    assert "OpenVideoOutputButton" not in empty_bounds, "An empty task should have no output command"
    assert "VideoPreviewOpenOutputButton" not in empty_bounds, (
        "An empty video session exposed a current-result action")

    client.select("VideoSessionPicker", "video-history")
    wait_until(client, lambda: client.info("VideoPreviewOpenOutputButton")["enabled"])
    assert client.info("VideoPreviewOpenOutputButton")["enabled"], (
        "The current historical result did not expose its concrete file action")

    open_settings(client, "VideoSettingsSectionItem", "VideoOutputDirectoryPathSetting")
    configured = client.req("value", "VideoOutputDirectoryPathSetting")["value"]
    assert Path(configured) == output, (configured, output)
    assert client.info("OpenVideoOutputDirectorySetting")["enabled"]
    opened = open_folder_from_settings(client, "OpenVideoOutputDirectorySetting", output, "已打开视频输出目录。")
    client.shot(out / "video-output-directory-settings.png")
    client.click("CloseSettingsButton")
    client.click("VideoModeItem")
    client.select("VideoSessionPicker", "video-history")
    clear = menu_item(client, "VideoSessionMenuButton", "ClearVideoSessionButton", "清空当前会话")
    client.click("ClearVideoSessionButton")
    assert client.req("dialog-choice", "primary")["result"] == "Primary"
    time.sleep(.36)
    sessions_path = client.dir / "local-chat" / "data" / "video-sessions.json"

    def video_clear_persisted():
        sessions = run.get(sessions_path)["sessions"]
        current = next(session for session in sessions if session["id"] == "video-history")
        return not current.get("lastOutputPath") and not current.get("lastPrompt") and not current["draftPrompt"]

    wait_until(client, video_clear_persisted)
    retained = next(
        session for session in run.get(sessions_path)["sessions"]
        if session["id"] == "video-same-title")
    assert retained["draftPrompt"], "Clearing the current video task also changed another task"
    assert finished.is_file(), "Clearing a current video task deleted its real output file"
    receipt["videoOutput"] = {
        "emptySessionDirectoryActionDisabled": True,
        "currentResultActionEnabled": True,
        "currentResult": str(finished),
        "profileDirectory": str(output),
        "openProfileDirectory": opened,
        "clear": clear,
        "clearKeptOtherTaskAndFile": True,
    }


def verify_hanhua_engine_scope(client, root, out, receipt):
    settings_path = root / "local-chat" / "data" / "settings.json"

    open_settings(client, "HanhuaSettingsSectionItem", "HanhuaDefaultEngineSetting")
    client.select("HanhuaDefaultEngineSetting", "aliyun")
    client.select("HanhuaDefaultKindSetting", "image")
    client.shot(out / "hanhua-default-engine-settings.png")
    client.click("HeaderSaveSettingsButton")
    wait_until(client, lambda: run.get(settings_path).get("hanhua_engine") == "aliyun")
    wait_until(client, lambda: "CloseSettingsButton" not in client.req("rects")["bounds"])

    client.click("HanhuaModeItem")
    client.select("HanhuaSessionPicker", "hanhua-history")
    assert run.get(settings_path).get("hanhua_default_kind") == "image"
    assert selected_id(client, "HanhuaEngine") == "local", (
        "Changing the default rewrote a previous task's engine")

    client.click("NewSessionButton")
    new_id = selected_id(client, "HanhuaSessionPicker")
    assert new_id not in {"hanhua-history", "hanhua-empty"}, new_id
    assert selected_id(client, "HanhuaKind") == "image"
    assert selected_id(client, "HanhuaEngine") == "aliyun", (
        "A new task did not inherit the saved default engine")

    enter_studio(run, client, "hanhua")
    if "HanhuaLocalSegment" in client.req("rects")["bounds"]:
        client.click("HanhuaLocalSegment")
    else:
        client.select("HanhuaEngine", "local")
    assert run.get(settings_path)["hanhua_engine"] == "aliyun", (
        "A task-level engine choice rewrote the saved default")
    sessions_path = root / "local-chat" / "data" / "hanhua-sessions.json"
    sessions = run.get(sessions_path)
    changed = next(session for session in sessions["sessions"] if session["Id"] == new_id)
    assert changed["Engine"] == "localQwen", changed

    client.stop()
    client.history = False
    client.start(preserve_settings=True)
    wait_for_workspace(client)
    client.click("HanhuaModeItem")
    assert selected_id(client, "HanhuaSessionPicker") == new_id, (
        "Restart selected a historical Hanhua job over the active draft")
    assert selected_id(client, "HanhuaEngine") == "local", (
        "The current task's engine did not survive restart")
    client.click("NewSessionButton")
    post_restart_id = selected_id(client, "HanhuaSessionPicker")
    assert selected_id(client, "HanhuaEngine") == "aliyun", (
        "A post-restart new task did not inherit the saved default")
    receipt["hanhuaEngine"] = {
        "savedDefault": "aliyun",
        "historicalTaskUnchanged": "localQwen",
        "interruptedJobEngine": "aliyun",
        "activeDraftRestored": True,
        "currentTask": new_id,
        "currentTaskEngine": "localQwen",
        "postRestartTask": post_restart_id,
        "postRestartDefaultInherited": "aliyun",
    }


def inspect(exe, out, root, receipt):
    name = "LocalAIFooter" + run.uuid.uuid4().hex[:8]
    desk = run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)
    client = run.Client(exe, root, False, history=True, desktop=(name, desk))
    try:
        client.start(configure=prepare_fixture)
        wait_for_workspace(client)
        client.resize(960, 740)
        output, finished = fixture_paths(root)
        verify_menus(client, root, out, receipt)
        verify_video_output_scope(client, output, finished, out, receipt)
        verify_hanhua_engine_scope(client, root, out, receipt)
    except Exception:
        try:
            client.shot(out / "failure-window.png")
        except Exception:
            pass
        raise
    finally:
        client.stop()
        run.close_desktop(desk)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    receipt = {"status": "RUNNING", "sha256": run.sha(args.exe)}
    run.put(args.out / "receipt.json", receipt)
    try:
        with explorer_probe.workspace("localai-footer-actions-") as temp:
            inspect(args.exe, args.out, Path(temp), receipt)
        receipt["status"] = "PASS"
    except Exception:
        receipt.update(status="FAIL", exception=traceback.format_exc())
    finally:
        run.put(args.out / "receipt.json", receipt)
    raise SystemExit(0 if receipt["status"] == "PASS" else 1)
