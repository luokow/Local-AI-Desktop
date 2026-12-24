"""Exercise explicit recovery when a saved video output was moved on disk."""

import argparse
import shutil
import tempfile
import time
import traceback
from pathlib import Path

import pywintypes
import win32con as con
import win32gui as gui
import win32service as svc

import run
from footer_actions import MEDIA_FIXTURE, wait_until


def drive_native_file_picker(client, file_path=None):
    """Select or cancel the current native FileOpenPicker on the private desktop."""
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        for window in client.desk.EnumDesktopWindows():
            try:
                if gui.GetClassName(window) != "#32770" or not gui.IsWindowVisible(window):
                    continue
            except pywintypes.error as error:
                if error.winerror != 1400:
                    raise
                continue
            if file_path is None:
                gui.PostMessage(window, con.WM_CLOSE, 0, 0)
                return "cancelled"
            edits = []
            gui.EnumChildWindows(window, lambda hwnd, _: edits.append(hwnd)
                                 if gui.GetClassName(hwnd) == "Edit" and gui.IsWindowVisible(hwnd) else None, None)
            if not edits:
                continue
            gui.SendMessage(edits[-1], con.WM_SETTEXT, 0, str(file_path))
            gui.PostMessage(gui.GetDlgItem(window, 1), con.BM_CLICK, 0, 0)
            return "selected"
        time.sleep(.05)
    raise RuntimeError("Native output relocation picker was unavailable")


def prepare(root):
    data = root / "local-chat" / "data"
    original = root / "old-output" / "history-result.mp4"
    moved = root / "moved-output" / "history-result.mp4"
    original.parent.mkdir(parents=True, exist_ok=True)
    moved.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(MEDIA_FIXTURE, moved)
    sessions = run.get(data / "video-sessions.json")
    history = next(item for item in sessions["sessions"] if item["id"] == "video-history")
    history.update(lastOutputPath=str(original), lastStatus="生成完成 history-result.mp4")
    run.put(data / "video-sessions.json", sessions)
    return original, moved


def persisted_path(client, session_id):
    sessions = run.get(client.dir / "local-chat" / "data" / "video-sessions.json")["sessions"]
    return next(item for item in sessions if item["id"] == session_id).get("lastOutputPath")


def verify(exe, out):
    desktop = ("VideoRelocationQA", svc.CreateDesktop("VideoRelocationQA", 0, con.MAXIMUM_ALLOWED, None))
    with tempfile.TemporaryDirectory(prefix="localai-video-relocation-", ignore_cleanup_errors=True) as temp:
        client = run.Client(exe, run.picker_root(temp), False, history=True, desktop=desktop)
        try:
            # Client.start copies history fixtures first; prepare must run through its callback.
            prepared = {}
            def configure(root):
                prepared["original"], prepared["moved"] = prepare(root)
            client.start(configure=configure)
            client.resize(960, 740)
            original, moved = prepared["original"], prepared["moved"]
            client.click("VideoModeItem")
            client.select("VideoSessionPicker", "video-empty")
            assert "RelocateVideoOutputButton" not in client.req("rects")["bounds"]
            client.select("VideoSessionPicker", "video-history")
            wait_until(client, lambda: "RelocateVideoOutputButton" in client.req("rects")["bounds"])

            client.click("RelocateVideoOutputButton")
            assert drive_native_file_picker(client) == "cancelled"
            assert persisted_path(client, "video-history") == str(original)
            assert "RelocateVideoOutputButton" in client.req("rects")["bounds"]

            client.click("RelocateVideoOutputButton")
            assert drive_native_file_picker(client, moved) == "selected"
            wait_until(client, lambda: persisted_path(client, "video-history") == str(moved))
            wait_until(client, lambda: client.info("OpenVideoOutputButton")["enabled"])
            assert "VideoPreview" in client.req("rects")["bounds"]
            assert "RelocateVideoOutputButton" not in client.req("rects")["bounds"]

            # The native picker is modal, so switching sessions while it is open is
            # intentionally not synthetic-tested. The C# guard separately rejects a
            # stale picker completion after a real session switch.
            client.stop()
            client.history = False
            client.start(preserve_settings=True)
            client.click("VideoModeItem")
            client.select("VideoSessionPicker", "video-history")
            wait_until(client, lambda: client.info("OpenVideoOutputButton")["enabled"])
            return {"original": str(original), "relocated": str(moved), "reopened": True}
        finally:
            client.stop()
            desktop[1].CloseDesktop()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    try:
        result = verify(args.exe, args.out)
        run.put(args.out / "receipt.json", {"status": "PASS", **result})
    except Exception as error:
        run.put(args.out / "receipt.json", {"status": "FAIL", "error": str(error), "trace": traceback.format_exc()})
        raise


if __name__ == "__main__":
    main()
