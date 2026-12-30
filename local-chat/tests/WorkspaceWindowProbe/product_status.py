"""Result ownership on the active page, in Tasks and on disk. Use Invoke-GameValidation.ps1."""
from pathlib import Path
import argparse
import os
import traceback
import run
import operations
from footer_actions import wait_until, MEDIA_FIXTURE
from hanhua_queue import choose_folder
from video_relocation import prepare as video_fixture, wait_for_playable_preview, drive_native_file_picker
from window_layout import normal_close


def visible(c, name):
    return name in c.req("interactive-rects")["bounds"]


def contains(c, text):
    return c.req("contains", text)["contains"]


def tasks(c, out, label, *, present=(), absent=(), invoke=None):
    """Check the actionable task list without confusing it with history."""
    c.click("TasksDockButton")
    wait_until(c, lambda: visible(c, "ActivityDrawerSearch"))
    c.shot(out / (label + ".png"))
    bounds = c.req("interactive-rects")["bounds"]
    for item in present:
        assert item in bounds, ("missing task", item, label, bounds.keys())
    for item in absent:
        assert item not in bounds, ("completed history leaked into tasks", item, label)
    if invoke is not None:
        assert "找不到成片" in c.info(invoke)["accessibleName"]
        c.click(invoke)
        wait_until(c, lambda: not visible(c, "ActivityDrawerClose"))
        return
    c.click("ActivityDrawerClose")
    wait_until(c, lambda: not visible(c, "ActivityDrawerClose"))


def open_history(c, entry, picker, session_id, expected):
    """Use the visible history rail or its compact menu to recover a result."""
    bounds = c.req("interactive-rects")["bounds"]
    if entry in bounds:
        c.click(entry)
    elif "CompactHistoryButton" in bounds:
        compact = entry.replace("RailHistory_", "CompactHistory_")
        c.click("CompactHistoryButton")
        wait_until(c, lambda: visible(c, compact))
        c.click(compact)
    else:
        # The session picker remains the history control in the workbench.
        c.select(picker, session_id)
    wait_until(c, lambda: c.req("selected", picker)["id"] == session_id)
    if expected == "VideoPreview":
        wait_for_playable_preview(c)
    else:
        wait_until(c, lambda: visible(c, expected))


def verify_game(exe, out, root, mode):
    first, second = root / "input/星港", root / "input/月台"
    dest = root / "output/星港-中文版"
    for path in (first, second, dest):
        path.mkdir(exist_ok=True)
    path = root / "runtime" / mode
    path.mkdir()
    sessions = path / "local-chat/data/hanhua-sessions.json"

    def prepare(d):
        if mode == "new":
            # Cover the More-menu fallback after the user removes the card.
            run.put(sessions.with_name("hanhua-starter-modules.json"),
                    dict(Version=1, BuiltIns={"hanhua-single-image": {"Removed": True}}, Custom=[]))
        source = second if mode == "legacy" else first
        record = dict(id="original", title=source.name, sourcePath=str(source), jobId="task-1",
                      kind="game", engine="localQwen", updatedAt="2026-12-20T10:00:00+08:00",
                      resultKind="game", resultSourcePath=str(first), resultStatus="succeeded",
                      resultOutputPath=str(dest), resultMessage="汉化完成。")
        run.put(sessions, dict(version=1, active_id="original", sessions=[record], queue=[]))

    observations = []
    for reopen in (False, True):
        c = run.Client(exe, path, False)
        try:
            c.start(None if reopen else prepare, preserve_settings=True)
            operations.wait_for_workspace(c)
            c.resize(1100, 800)
            c.click("HanhuaModeItem")
            wait_until(c, lambda: visible(c, "HanhuaPickFolderSurface"))
            if not reopen and mode != "legacy":
                assert visible(c, "OpenHanhuaOutputButton")
                choose_folder(c, first)
                assert visible(c, "OpenHanhuaOutputButton")
                assert len(run.get(sessions)["sessions"]) == 1
                if mode == "new":
                    c.click("NewSessionButton")
                choose_folder(c, second)
            run.wait_value(c, "HanhuaSourcePath", str(second))
            tag = mode + ("-reopened" if reopen else "-after")
            c.shot(out / (tag + ".png"))
            assert not visible(c, "OpenHanhuaOutputButton")
            assert not contains(c, "汉化完成"), tag
            rows = run.get(sessions)["sessions"]
            receipts = [s for s in rows if s.get("ResultStatus")]
            assert len(receipts) == 1 and receipts[0]["ResultSourcePath"] == str(first), receipts
            assert receipts[0]["ResultOutputPath"] == str(dest)
            if mode != "legacy":
                assert receipts[0]["SourcePath"] == str(first)
                assert len(rows) == 2 and any(s["SourcePath"] == str(second) and not s.get("JobId") for s in rows)
                # The completed original belongs to history. The task centre is
                # for work that needs attention, even while another draft is open.
                tasks(c, out, tag + "-tasks", absent=("ActivityItem_hanhua_original",))
            if reopen:
                if mode == "new":
                    open_history(c, "RailHistory_Hanhua_original", "HanhuaSessionPicker", "original",
                                 "OpenHanhuaOutputButton")
                else:
                    choose_folder(c, first)
                wait_until(c, lambda: visible(c, "OpenHanhuaOutputButton"))
                run.wait_value(c, "HanhuaSourcePath", str(first))
                assert len(run.get(sessions)["sessions"]) == len(rows)
                if mode == "new":
                    c.select("HanhuaKind", "image")
                    wait_until(c, lambda: not visible(c, "OpenHanhuaOutputButton"))
                    # Switching type after a finished job creates a *blank* draft.
                    # Its single-image picker lives in the shared home menu.
                    wait_until(c, lambda: visible(c, "BeginHanhuaStudio"))
                    assert "图片" in c.req("value", "SourceHint")["value"]
                    assert not visible(c, "StarterModule_hanhua-single-image")
                    c.click("StudioHomeMore")
                    c.click("StudioSingleImage")
                    assert run.drive_native_file_picker(c) == "cancelled"
                    wait_until(c, lambda: visible(c, "BeginHanhuaStudio"))
                    assert not visible(c, "HanhuaSourcePath") and not contains(c, "汉化完成")
                    state = run.get(sessions)
                    changed = state["sessions"]
                    active = next(row for row in changed if row["Id"] == state["active_id"])
                    assert active["SourcePath"] == "" and active["Kind"] == "image" and not active.get("JobId")
                    assert not active.get("ResultStatus") and not active.get("ResultOutputPath")
                    original = next(row for row in changed if row["Id"] == "original")
                    assert original["JobId"] == "task-1" and original["ResultOutputPath"] == str(dest)
                    assert len(changed) == 3 and sum(bool(s.get("JobId")) for s in changed) == 1
                    assert any(s["Kind"].lower() == "image" and not s.get("JobId") for s in changed)
                    c.select("HanhuaSessionPicker", "original")
                    wait_until(c, lambda: visible(c, "OpenHanhuaOutputButton"))
            observations.append([tag, len(rows), receipts[0]["Id"]])
            normal_close(c)
        finally:
            if c.process:
                c.stop()
    return observations


def verify_video(exe, out, root):
    def prepare(d):
        nonlocal moved
        _, moved = video_fixture(d)
        sessions = d / "local-chat/data/video-sessions.json"
        saved = run.get(sessions)
        for row in saved["sessions"]:
            if row["id"] == "video-history":
                row["title"] = "渡口 · 移走"
            elif row["id"] == "video-same-title":
                row.update(title="晨雾 · 原位", lastOutputPath=str(MEDIA_FIXTURE.resolve()),
                           lastStatus="生成完成 neutral-preview.mp4")
        run.put(sessions, saved)

    moved = None
    path = root / "runtime/video"
    path.mkdir()
    c = run.Client(exe, path, False, True)
    try:
        c.start(prepare, preserve_settings=True)
        operations.wait_for_workspace(c)
        c.resize(1100, 800)
        c.click("VideoModeItem")
        c.select("VideoSessionPicker", "video-history")
        wait_until(c, lambda: visible(c, "RelocateVideoOutputButton"))
        c.shot(out / "missing.png")
        assert not visible(c, "OpenVideoOutputButton")
        boxes = c.req("rects")["bounds"]
        button, preview = boxes["RelocateVideoOutputButton"], boxes["VideoPreviewSurface"]
        assert preview["y"] <= button["y"] < preview["y"] + preview["h"], (button, preview)
        assert not contains(c, "待生成") and not contains(c, "生成完成")
        # First choose the healthy result from history. It must stay out of Tasks.
        open_history(c, "RailHistory_Video_video-same-title", "VideoSessionPicker", "video-same-title",
                     "VideoPreview")
        assert not visible(c, "RelocateVideoOutputButton")
        # From a different active result, Tasks must jump to the missing clip's
        # exact session. This keeps the actionable exception discoverable.
        c.click("ChatModeItem")
        tasks(c, out, "video-tasks", present=("ActivityItem_video_video-history",),
              absent=("ActivityItem_video_video-same-title",),
              invoke="ActivityItem_video_video-history")
        assert c.req("selected", "VideoSessionPicker")["id"] == "video-history"
        wait_until(c, lambda: visible(c, "RelocateVideoOutputButton"))
        c.click("RelocateVideoOutputButton")
        drive_native_file_picker(c, moved)
        player = wait_for_playable_preview(c)
        assert not visible(c, "RelocateVideoOutputButton")
        tasks(c, out, "recovered", absent=("ActivityItem_video_video-history", "ActivityItem_video_video-same-title"))
        open_history(c, "RailHistory_Video_video-history", "VideoSessionPicker", "video-history",
                     "VideoPreview")
        open_history(c, "RailHistory_Video_video-same-title", "VideoSessionPicker", "video-same-title",
                     "VideoPreview")
        normal_close(c)
        return player
    finally:
        if c.process:
            c.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--case", choices=["direct", "new", "legacy", "video", "all"], default="all")
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    base = Path(os.environ["LOCALAI_GAME_VALIDATION_ROOT"])
    assert base.drive == "D:" and base.resolve() == base
    checks = {}
    for case in ("direct", "new", "legacy", "video"):
        if args.case not in (case, "all"):
            continue
        try:
            result = verify_video(args.exe, args.out, base) if case == "video" else verify_game(args.exe, args.out, base, case)
            checks[case] = {"status": "PASS", "observed": result}
        except Exception:
            checks[case] = {"status": "FAIL", "trace": traceback.format_exc()}
            traceback.print_exc()
        state = "PASS" if all(v["status"] == "PASS" for v in checks.values()) else "FAIL"
        if state == "PASS" and args.case == "all" and len(checks) < 4:
            state = "RUNNING"
        run.put(args.out / "receipt.json", {"status": state, "exe": str(args.exe), "sha256": run.sha(args.exe), "cases": checks})
    assert all(v["status"] == "PASS" for v in checks.values()), checks.keys()
