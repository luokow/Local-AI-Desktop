"""Exercise explicit recovery when a saved video output was moved on disk."""

import argparse
import shutil
import struct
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
from window_layout import normal_close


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


def prepare(root, large_fixture=False):
    data = root / "local-chat" / "data"
    original = root / "old-output" / "history-result.mp4"
    moved = root / "moved-output" / "history-result.mp4"
    original.parent.mkdir(parents=True, exist_ok=True)
    moved.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(MEDIA_FIXTURE, moved)
    if large_fixture:
        # ISO BMFF free space slows the read without changing any video or audio samples.
        # Only the temporary copy is extended.
        size = 384 * 1024 * 1024
        original_size = moved.stat().st_size
        with moved.open("ab") as stream:
            stream.write(struct.pack(">I4s", size, b"free"))
            stream.truncate(original_size + size)
    sessions = run.get(data / "video-sessions.json")
    history = next(item for item in sessions["sessions"] if item["id"] == "video-history")
    history.update(lastOutputPath=str(original), lastStatus="生成完成 history-result.mp4")
    run.put(data / "video-sessions.json", sessions)
    return original, moved


def persisted_path(client, session_id):
    sessions = run.get(client.dir / "local-chat" / "data" / "video-sessions.json")["sessions"]
    return next(item for item in sessions if item["id"] == session_id).get("lastOutputPath")


def wait_for_playable_preview(client):
    # The folder action becomes available before the digest check and player setup finish.
    latest = {}

    def ready():
        nonlocal latest
        if "VideoPreview" not in client.req("rects")["bounds"]:
            return False
        latest = client.req("playback", "VideoPreview")
        advanced = latest["positionAfterMilliseconds"] - latest["positionBeforeMilliseconds"]
        return (latest["advanced"] and advanced > 100
                and (latest["naturalVideoWidth"], latest["naturalVideoHeight"]) == (640, 360))

    try:
        wait_until(client, ready, seconds=15)
    except AssertionError as error:
        message = client.req("value", "VideoJobStatus").get("value")
        raise AssertionError(f"Relocated video did not play. Status={message!r}, player={latest}") from error
    assert "RelocateVideoOutputButton" not in client.req("rects")["bounds"]
    return latest


def verify(exe, out, large_fixture=False):
    desktop = ("VideoRelocationQA", svc.CreateDesktop("VideoRelocationQA", 0, con.MAXIMUM_ALLOWED, None))
    with tempfile.TemporaryDirectory(prefix="localai-video-relocation-", ignore_cleanup_errors=True) as temp:
        client = run.Client(exe, run.picker_root(temp), False, history=True, desktop=desktop)
        try:
            # Client.start copies history fixtures first; prepare must run through its callback.
            prepared = {}
            def configure(root):
                prepared["original"], prepared["moved"] = prepare(root, large_fixture)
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

            # The same picker accepts a text file named .mp4. A selection alone
            # must never retire the last known good path or the recovery action.
            invalid = moved.parent / "bad" / moved.name
            invalid.parent.mkdir()
            invalid.write_bytes(b"not a valid mp4")
            client.click("RelocateVideoOutputButton")
            assert drive_native_file_picker(client, invalid) == "selected"
            def invalid_finished():
                if persisted_path(client, "video-history") != str(original):
                    raise AssertionError("15-byte invalid MP4 replaced the existing output")
                return "无法读取视频" in (client.req("value", "VideoJobStatus").get("value") or "")
            wait_until(client, invalid_finished)
            assert "RelocateVideoOutputButton" in client.req("rects")["bounds"]
            assert not client.info("OpenVideoOutputButton")["enabled"]

            client.click("RelocateVideoOutputButton")
            assert drive_native_file_picker(client, moved) == "selected"
            wait_until(client, lambda: persisted_path(client, "video-history") == str(moved))
            wait_until(client, lambda: client.info("OpenVideoOutputButton")["enabled"])
            relocated_player = wait_for_playable_preview(client)

            # The native picker is modal, so switching sessions while it is open is
            # intentionally not synthetic-tested. The C# guard separately rejects a
            # stale picker completion after a real session switch.
            normal_close(client)
            client.history = False
            client.start(preserve_settings=True)
            client.click("VideoModeItem")
            client.select("VideoSessionPicker", "video-history")
            wait_until(client, lambda: client.info("OpenVideoOutputButton")["enabled"])
            reopened_player = wait_for_playable_preview(client)
            assert persisted_path(client, "video-history") == str(moved)
            normal_close(client)
            return {"original": str(original), "relocated": str(moved), "invalidRejected": True, "reopened": True,
                    "fixtureBytes": moved.stat().st_size, "afterPicker": relocated_player,
                    "afterReopening": reopened_player}
        finally:
            client.stop()
            desktop[1].CloseDesktop()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--large-fixture", action="store_true",
                        help="Add 384 MiB of reserved container space to the disposable copy for a slow read")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    try:
        result = verify(args.exe, args.out, args.large_fixture)
        run.put(args.out / "receipt.json", {"status": "PASS", **result})
    except Exception as error:
        run.put(args.out / "receipt.json", {"status": "FAIL", "error": str(error), "trace": traceback.format_exc()})
        raise


if __name__ == "__main__":
    main()
