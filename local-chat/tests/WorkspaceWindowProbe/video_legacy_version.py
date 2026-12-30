"""Explicitly reuse an older H3 keyframe output, with a conflicting later draft."""
import argparse, tempfile, time, traceback, uuid, shutil
from pathlib import Path
import win32con, win32service
import run
from footer_actions import wait_until
from video_real_e2e import configure_real_profile, read_mp4_prompt_metadata, digest
from video_versions import selected
from window_layout import normal_close


def check(exe, result, comfy, old, first, last):
    graph = read_mp4_prompt_metadata(comfy, old)
    expected = graph["5"]["inputs"]["prompt"].strip()
    seed = graph["7"]["inputs"]["seed"]
    name = "VideoLegacy-" + uuid.uuid4().hex
    desktop = win32service.CreateDesktop(name, 0, win32con.MAXIMUM_ALLOWED, None)
    with tempfile.TemporaryDirectory(prefix="old-video-", ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        copied = tmp / "旧成片.mp4"
        shutil.copy2(old, copied)
        one, two = tmp / first.name, tmp / last.name
        shutil.copy2(first, one)
        shutil.copy2(last, two)
        def init(root):
            configure_real_profile(root, comfy)
            path = root / "local-chat/data/video-sessions.json"
            data = run.get(path)
            sess = next(s for s in data["sessions"] if s["id"] == "video-history")
            sess.update(draftPrompt="后来的文字", lastPrompt="后来的提交", lastOutputPath=str(copied),
                        lastStatus="已取消", firstFramePath=str(one), lastFramePath=str(two),
                        conditioningMode="text", seed=84, randomSeed=True, width=640, height=480, steps=20)
            run.put(path, data)
        client = run.Client(exe, tmp, False, history=True, desktop=(name, desktop))
        try:
            client.start(configure=init)
            client.click("VideoModeItem")
            client.select("VideoSessionPicker", "video-history")
            wait_until(client, lambda: "VideoPreview" in client.req("rects")["bounds"])
            client.edit_video_draft()
            client.click("ReuseVideoVersionButton")
            deadline = time.monotonic() + 10
            while not selected(client).get("draftSourceId") and time.monotonic() < deadline:
                client.ensure_running()
                time.sleep(.1)
            data = selected(client)
            status = client.req("value", "VideoJobStatus")["value"]
            plan = client.req("video-plan")
            assert data.get("draftSourceId"), f"Could not recover original MP4 workflow: {status}"
            assert plan["assembled"].strip().replace("\r\n", "\n") == expected, plan
            assert data["seed"] == seed and not data["randomSeed"]
            assert (data["width"], data["height"], data["steps"], data["durationSeconds"]) == (256, 256, 10, 5)
            assert Path(data["firstFramePath"]) == one and Path(data["lastFramePath"]) == two
            assert digest(copied) == digest(old)
            assert data["versions"][0]["request"]["origin"]["recovered"]
            client.shot(result / "recovered.png")
            client.click_clip_action("RestoreVideoDraftButton")
            assert client.req("value", "VideoPromptInput")["value"] == "后来的文字"
            one.write_bytes(two.read_bytes())
            client.click("ReuseVideoVersionButton")
            wait_until(client, lambda: "内容已变" in client.req("value", "VideoJobStatus")["value"])
            assert client.req("value", "VideoPromptInput")["value"] == "后来的文字"
            assert not (tmp / "local-chat/data/video-job-runtime.json").exists()
            client.shot(result / "changed.png")
            normal_close(client)
            return dict(originalSha256=digest(old), seed=seed, verifiedTags=True, changedFileBlocked=True,
                        noAutomaticGeneration=True, draftRestored=True)
        finally:
            client.stop()
            desktop.CloseDesktop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("exe", "out", "comfy", "old", "first", "last"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    try:
        data = check(args.exe, args.out, args.comfy, args.old, args.first, args.last)
        run.put(args.out / "receipt.json", dict(status="PASS", ui=digest(args.exe.with_suffix(".dll")), **data))
    except Exception as err:
        run.put(args.out / "receipt.json", dict(status="FAIL", error=str(err), trace=traceback.format_exc()))
        raise
