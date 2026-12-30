"""A clip picker must never use the current draft as an old take's recipe."""
import argparse
import hashlib
import tempfile
import traceback
import uuid
from pathlib import Path

import win32con
import win32service
import run
from footer_actions import MEDIA_FIXTURE, wait_until
from window_layout import normal_close


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def selected(client, session="video-history"):
    state = run.get(client.dir / "local-chat/data/video-sessions.json")
    return next(s for s in state["sessions"] if s["id"] == session)


def prepare(root, *, media=MEDIA_FIXTURE):
    sessions = root / "local-chat/data/video-sessions.json"
    data = run.get(sessions)
    history = next(s for s in data["sessions"] if s["id"] == "video-history")
    versions = []
    for key, prompt, seed in [("a", "小船靠左岸", 37), ("b", "小船停在桥边", 81)]:
        clip = root / key / "same.mp4"
        clip.parent.mkdir()
        clip.write_bytes(media.read_bytes())
        origin = dict(editor=dict(text=prompt), profileId="minimax-h3", mediaHashes={},
                      workflowSha256=sha(root / "runtime/workflows/minimax-h3-api.json"),
                      parentId="a" if key == "b" else None)
        request = dict(sessionId=history["id"], prompt=prompt, media=dict(mode=0),
                       settings=dict(width=256, height=256, duration_seconds=5, steps=10,
                                     seed=seed, random_seed=False), origin=origin)
        versions.append(dict(id=key, outputPath=str(clip), request=request, outputSha256=sha(clip)))
    history.update(versions=versions, selectedVersionId="b", draftPrompt="未发送的新想法",
                   lastStatus="生成失败", lastError="故意失败", lastPrompt="失败的尝试",
                   lastOutputPath=versions[1]["outputPath"], seed=999, randomSeed=True)
    run.put(sessions, data)


def select_in_short_editor(client):
    client.resize(515, 645)
    visible = lambda: client.req("rects")["bounds"]
    wait_until(client, lambda: "VideoWatchClip" in visible() and "VideoPromptInput" in visible())
    changes = []
    for take in ("a", "b"):
        client.expose_clip_action("VideoVersionPicker")
        via_menu = "VideoVersionPicker" not in visible()
        assert via_menu and client.req("flyout-surface")["height"] > 0
        client.select("VideoVersionPicker", take)
        wait_until(client, lambda: selected(client).get("selectedVersionId") == take)
        wait_until(client, lambda: "VideoPreview" in visible() and "VideoWatchClip" in visible())
        if via_menu:
            wait_until(client, lambda: "VideoResultNameText" not in client.req("interactive-rects")["bounds"])
        assert Path(selected(client)["lastOutputPath"]).parent.name == take
        assert client.req("value", "VideoPromptInput")["value"] == "未发送的新想法"
        changes.append(dict(version=take, menu=via_menu, draftKept=True))
    client.resize(1100, 820)
    wait_until(client, lambda: "VideoVersionPicker" in visible())
    assert client.req("selected", "VideoVersionPicker")["id"] == "b"
    return changes


def verify(exe, out):
    name = "VideoVersions-" + uuid.uuid4().hex
    desk = win32service.CreateDesktop(name, 0, win32con.MAXIMUM_ALLOWED, None)
    with tempfile.TemporaryDirectory(prefix="localai-clip-", ignore_cleanup_errors=True) as tmp:
        client = run.Client(exe, Path(tmp), False, history=True, desktop=(name, desk))
        try:
            client.start(configure=prepare)
            client.resize(1100, 820)
            client.click("VideoModeItem")
            client.select("VideoSessionPicker", "video-history")
            wait_until(client, lambda: "VideoPreview" in client.req("rects")["bounds"])
            client.shot(out / "history.png")
            assert "VideoVersionPicker" in client.req("rects")["bounds"], "Two saved clips but no version picker"
            client.select("VideoVersionPicker", "a")
            wait_until(client, lambda: selected(client).get("selectedVersionId") == "a")
            assert "VideoEditDraft" in client.req("rects")["bounds"]
            client.click("VideoEditDraft")
            assert client.req("value", "VideoPromptInput")["value"] == "未发送的新想法"
            assert Path(selected(client)["lastOutputPath"]).parent.name == "a"
            client.click("ReuseVideoVersionButton")
            wait_until(client, lambda: client.req("value", "VideoPromptInput")["value"] == "小船靠左岸")
            wait_until(client, lambda: selected(client).get("draftSourceId") == "a")
            draft = selected(client)
            assert (draft["seed"], draft["randomSeed"], draft["durationSeconds"]) == (37, False, 5)
            assert not (client.dir / "local-chat/data/video-job-runtime.json").is_file()
            client.shot(out / "reused.png")
            client.resize(820, 750)
            client.shot(out / "narrow.png")
            client.select("VideoSessionPicker", "video-same-title")
            assert "VideoVersionPicker" not in client.req("rects")["bounds"]
            client.select("VideoSessionPicker", "video-history")
            wait_until(client, lambda: "VideoVersionPicker" in client.req("rects")["bounds"])
            normal_close(client)
            client.stop()
            client.history = False
            client.start(preserve_settings=True)
            client.click("VideoModeItem")
            client.select("VideoSessionPicker", "video-history")
            wait_until(client, lambda: "VideoVersionPicker" in client.req("rects")["bounds"])
            client.click("VideoEditDraft")
            assert client.req("value", "VideoPromptInput")["value"] == "小船靠左岸"
            client.click_clip_action("RestoreVideoDraftButton")
            wait_until(client, lambda: client.req("value", "VideoPromptInput")["value"] == "未发送的新想法")
            client.select("VideoVersionPicker", "b")
            wait_until(client, lambda: selected(client).get("selectedVersionId") == "b")
            assert Path(selected(client)["lastOutputPath"]).parent.name == "b"
            assert client.req("value", "VideoPromptInput")["value"] == "未发送的新想法"
            assert len(selected(client)["versions"]) == 2
            assert all(sha(Path(v["outputPath"])) == sha(MEDIA_FIXTURE) for v in draft["versions"])
            changes = select_in_short_editor(client)
            normal_close(client)
            return dict(sameNames=True, draftRestored=True, seed=37, switchedTwice=True, reopened=True,
                        shortEditor=changes)
        finally:
            client.stop()
            desk.CloseDesktop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    receipt = {"app": str(args.exe), "ui": sha(args.exe.with_suffix(".dll")),
               "core": sha(args.exe.parent / "QwenLocalChat.Core.dll")}
    try:
        result = verify(args.exe, args.out)
        run.put(args.out / "receipt.json", dict(receipt, status="PASS", **result))
    except Exception as error:
        run.put(args.out / "receipt.json", dict(receipt, status="FAIL", error=str(error), trace=traceback.format_exc()))
        raise
