"""Exercise explicit recovery when a saved video output was moved on disk."""

import argparse
import hashlib
import shutil
import struct
import tempfile
import time
import traceback
from pathlib import Path

import win32con as con
import win32service as svc

import run
from run import drive_native_file_picker
from footer_actions import MEDIA_FIXTURE, wait_until
from window_layout import normal_close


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


def prepare_replaced_previous(root, moved):
    store = root / "local-chat/data/video-sessions.json"
    sessions = run.get(store)
    peer = next(item for item in sessions["sessions"] if item["id"] == "video-same-title")
    previous, current = (root / folder / moved.name for folder in ("earlier", "current"))
    for path in (previous, current):
        path.parent.mkdir()
        shutil.copyfile(moved, path)
    digest = hashlib.sha256(current.read_bytes()).hexdigest()
    # Still a playable MP4 with the same name, but no longer the recorded original.
    with previous.open("ab") as stream:
        stream.write(struct.pack(">I4s", 8, b"free"))
    peer.update(draftPrompt="乙的独立稿", lastOutputPath=str(current), selectedVersionId="new",
                versions=[dict(id="old", outputPath=str(previous), outputSha256=digest),
                          dict(id="new", outputPath=str(current), outputSha256=digest)])
    run.put(store, sessions)
    return current


def check_compact_clip(client, current, out):
    # This transition used to leave enough room for the welcome page below
    # a real clip and hide both the version selector and the way back to Watch.
    def visible():
        return client.req("rects")["bounds"]

    def saved():
        items = run.get(client.dir / "local-chat/data/video-sessions.json")["sessions"]
        peer = next(item for item in items if item["id"] == "video-same-title")
        return (peer["selectedVersionId"] == "new" and peer["draftPrompt"] == "乙的独立稿"
                and peer["lastOutputPath"] == str(current) and len(peer["versions"]) == 2)

    measurements = {}
    for name, width, height in (("afterRelocation", 960, 740), ("short", 960, 645),
                                ("narrow", 515, 645), ("restored", 960, 740)):
        if name != "afterRelocation":
            client.resize(width, height)
        wait_until(client, lambda: "VideoWatchClip" in visible() and "VideoPromptInput" in visible())
        bounds = visible()
        assert client.info("VideoWatchClip")["enabled"]
        assert client.req("value", "VideoPromptInput")["value"] == "乙的独立稿"
        assert saved()
        direct = "VideoVersionPicker" in bounds
        if name in ("afterRelocation", "restored"):
            assert direct, (name, bounds["VideoPreviewSurface"])
        if not direct:
            client.expose_clip_action("VideoVersionPicker")
        assert client.req("selected", "VideoVersionPicker")["id"] == "new"
        if not direct:
            client.req("close-flyout", "ClipMenuButton")
            wait_until(client, lambda: "VideoVersionPicker" not in client.req("interactive-rects")["bounds"])
        measurements[name] = dict(preview=bounds["VideoPreviewSurface"]["h"], direct=direct,
                                  selected="new", kept=True)
        if name in ("short", "narrow"):
            client.shot(out / ("clip-" + name + ".png"))
            client.click("VideoWatchClip")
            wait_until(client, lambda: "VideoEditDraft" in visible() and "VideoPromptInput" not in visible())
            client.edit_video_draft()
            assert client.req("value", "VideoPromptInput")["value"] == "乙的独立稿" and saved()
    assert abs(measurements["restored"]["preview"] - measurements["afterRelocation"]["preview"]) <= 2
    return measurements


def check_replaced_previous(client, current, out):
    client.select("VideoSessionPicker", "video-same-title")
    wait_until(client, lambda: "VideoVersionPicker" in client.req("rects")["bounds"])
    wait_for_playable_preview(client)
    client.click_clip_action("CompareVideoVersionsButton")
    def status():
        return client.req("value", "VideoJobStatus").get("value") or ""
    wait_until(client, lambda: "已停止对比" in status())
    assert "VideoVersionComparePrevious" not in client.req("interactive-rects")["bounds"]
    client.edit_video_draft()
    client.set_value("VideoPromptInput", "还是上一个版本好")
    wait_until(client, lambda: client.req("video-plan")["primary"] == "回到上版")
    client.click("StartVideoButton")
    wait_until(client, lambda: "已保留当前版" in status())
    assert client.req("selected", "VideoVersionPicker")["id"] == "new"
    assert client.req("value", "VideoPromptInput")["value"] == "乙的独立稿"
    assert persisted_path(client, "video-same-title") == str(current)
    wait_for_playable_preview(client)
    return check_compact_clip(client, current, out)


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
                if not large_fixture:
                    prepared["peer"] = prepare_replaced_previous(root, prepared["moved"])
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
            invalid_bounds = client.req("rects")["bounds"]
            assert "OpenVideoOutputButton" not in invalid_bounds
            if "VideoPreviewOpenOutputButton" in invalid_bounds:
                assert not client.info("VideoPreviewOpenOutputButton")["enabled"]
            assert persisted_path(client, "video-history") == str(original)

            if not large_fixture:
                # Deny atomic replacement of this test history, then retry without changing sessions.
                with (client.dir / "local-chat/data/video-sessions.json").open("rb"):
                    client.click("RelocateVideoOutputButton")
                    assert drive_native_file_picker(client, moved) == "selected"
                    wait_until(client, lambda: "已保留原选择" in (client.req("value", "VideoJobStatus").get("value") or ""))
                    assert persisted_path(client, "video-history") == str(original)
                    assert "RelocateVideoOutputButton" in client.req("rects")["bounds"]

            client.click("RelocateVideoOutputButton")
            assert drive_native_file_picker(client, moved) == "selected"
            wait_until(client, lambda: persisted_path(client, "video-history") == str(moved))
            wait_until(client, lambda: client.info("VideoPreviewOpenOutputButton")["enabled"])
            relocated_player = wait_for_playable_preview(client)
            if not large_fixture:
                compact = check_replaced_previous(client, prepared["peer"], out)
                assert persisted_path(client, "video-history") == str(moved)

            # The native picker is modal, so switching sessions while it is open is
            # intentionally not synthetic-tested. The C# guard separately rejects a
            # stale picker completion after a real session switch.
            normal_close(client)
            client.history = False
            client.start(preserve_settings=True)
            client.click("VideoModeItem")
            client.select("VideoSessionPicker", "video-history")
            wait_until(client, lambda: client.info("VideoPreviewOpenOutputButton")["enabled"])
            reopened_player = wait_for_playable_preview(client)
            assert persisted_path(client, "video-history") == str(moved)
            if not large_fixture:
                assert persisted_path(client, "video-same-title") == str(prepared["peer"])
            normal_close(client)
            return {"original": str(original), "relocated": str(moved), "invalidRejected": True, "reopened": True,
                    "saveRollbackAndReplacedPrevious": "skipped" if large_fixture else "pass",
                    "compactClip": None if large_fixture else compact,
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
