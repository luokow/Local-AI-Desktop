"""Private desktop proof for the completed-film shot strip. Never starts a model."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import traceback
import uuid

from PIL import Image, ImageChops, ImageStat
import win32con
import win32service

import run
from chat_reference import read
from footer_actions import wait_until
from video_real_e2e import configure_real_profile
from video_versions import prepare, selected, sha
from window_layout import normal_close


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inspect_silent_varied_video(comfy, boat):
    """Verify the supplied local clip is silent and has different early/later pixels."""
    python = comfy / ".venv/Scripts/python.exe"
    if not python.is_file():
        raise FileNotFoundError(f"ComfyUI Python missing: {python}")
    code = """
import av, json, sys
with av.open(sys.argv[1]) as media:
    frames = [frame.to_ndarray(format='gray').tobytes() for frame in media.decode(video=0)]
    report = {'frames': len(frames), 'audioStreams': len(media.streams.audio)}
    if len(frames) > 2:
        later = frames[len(frames) // 2]
        report['earlyLaterMeanDifference'] = sum(abs(a-b) for a,b in zip(frames[0], later)) / len(later)
    print(json.dumps(report))
"""
    result = subprocess.run([str(python), "-I", "-B", "-c", code, str(boat)],
                            capture_output=True, text=True, timeout=30, check=False)
    if result.returncode:
        raise RuntimeError(f"Cannot inspect supplied video: {result.stderr[-600:]}")
    report = json.loads(result.stdout)
    if report["audioStreams"] or report["frames"] < 4 or report.get("earlyLaterMeanDifference", 0) < 2:
        raise AssertionError(f"--boat must be a silent clip with differing early/later content: {report}")
    return report


def crop_thumb(screenshot, rect, scale, target):
    left = round(rect["x"] * scale)
    top = round(rect["y"] * scale)
    right = round((rect["x"] + rect["w"]) * scale)
    bottom = round((rect["y"] + rect["h"]) * scale)
    with Image.open(screenshot) as frame:
        image = frame.convert("RGB").crop((left, top, right, bottom))
        image.save(target)
    return image


def thumbnail_evidence(client, out):
    """Keep a screen capture and the two displayed thumbnail crops as proof."""
    deadline = time.monotonic() + 16
    last = None
    while time.monotonic() < deadline:
        bounds = client.req("rects")
        controls = bounds["bounds"]
        assert "VideoShotStripThumb_1" in controls and "VideoShotStripThumb_2" in controls, controls.keys()
        screenshot = out / "shot-strip-expanded.png"
        client.shot(screenshot)
        first = crop_thumb(screenshot, controls["VideoShotStripThumb_1"], bounds["scale"], out / "shot-1-thumb.png")
        second = crop_thumb(screenshot, controls["VideoShotStripThumb_2"], bounds["scale"], out / "shot-2-thumb.png")
        variance = min(sum(ImageStat.Stat(image).var) / 3 for image in (first, second))
        difference = sum(ImageStat.Stat(ImageChops.difference(first, second)).mean) / 3
        last = dict(thumbVariance=round(variance, 3), thumbMeanDifference=round(difference, 3),
                    screenshot=screenshot.name, crops=["shot-1-thumb.png", "shot-2-thumb.png"])
        # A populated BitmapImage has texture; two positions in the supplied
        # moving boat fixture must not render as the same blank placeholder.
        if variance > 4 and difference > 2:
            return last
        time.sleep(.25)
    raise AssertionError(f"Real thumbnail frames did not become distinct: {last}")


def check_paused_timeline(client, out, comfy, boat):
    """Check the actual viewport, including the native video plane, against the local source."""
    from theme_caption import native_frame as frame
    targets = [3.5, 1.5]
    code = """
import av, json, sys
with av.open(sys.argv[1]) as media:
    targets = json.loads(sys.argv[2])
    result = {}
    for f in media.decode(video=0):
        if not result: origin = f.time
        for t in targets:
            if f.time - origin <= t + 1e-7: result[t] = f
        if f.time - origin > max(targets): break
    for t in targets: result[t].to_image().save(sys.argv[3] + '/ref-' + str(t) + '.png')
"""
    subprocess.run([str(comfy / ".venv/Scripts/python.exe"), "-I", "-B", "-c", code,
                    str(boat), json.dumps(targets), str(out)], check=True, timeout=30,
                   creationflags=subprocess.CREATE_NO_WINDOW)
    results = []
    for t in targets:
        if t == 1.5:
            for position in (1, 4, 2.75):
                client.set_value("VideoPreviewTimeline", str(position))
        client.set_value("VideoPreviewTimeline", str(t))
        with Image.open(out / f"ref-{t}.png") as ref:
            expected = ref.convert("RGB")
        limit = time.monotonic() + 4
        while True:
            bounds = client.req("rects")
            r = bounds["bounds"]["VideoPreview"]
            scale = bounds["scale"]
            left, top, _, _ = run.gui.GetWindowRect(client.hwnd)
            cx, cy = run.gui.ClientToScreen(client.hwnd, (0, 0))
            ratio = min(r["w"] / expected.width, r["h"] / expected.height) * scale
            x = cx-left + (r["x"] + r["w"]/2)*scale - expected.width*ratio/2
            y = cy-top + (r["y"] + r["h"]/2)*scale - expected.height*ratio/2
            image = frame(client.hwnd).convert("RGB")
            delta = []
            for col in range(2, 31):
                for row in range(2, 17):
                    u, v = col*expected.width/32, row*expected.height/18
                    shown = image.getpixel((round(x + u*ratio), round(y + v*ratio)))
                    actual = expected.getpixel((int(u), int(v)))
                    delta.append(max(abs(a-b) for a,b in zip(shown,actual)))
            position = client.req("video-position", "VideoPreview")
            # Compare pixels independently of the clock and the paused-still layer.
            still = "ShotPauseFrame" in bounds["bounds"]
            matches = sum(d < 20 for d in delta)
            if (still and position["state"] == "Paused" and abs(position["seconds"]-t) < .05
                    and matches >= .9*len(delta)):
                break
            if time.monotonic() >= limit:
                image.save(out / f"seek-failed-{t}.png")
                raise AssertionError(f"Seek to {t}s: still={still}, {position}, {matches}/{len(delta)} points")
            time.sleep(.08)
        image.save(out / f"seek-{t}.png")
        results.append(dict(seconds=t, matches=matches, points=len(delta)))
    return results


def verify(exe, out, comfy, boat):
    boat = boat.resolve()
    source = inspect_silent_varied_video(comfy, boat)

    def setup(root):
        prepare(root)
        configure_real_profile(root, comfy)
        store = root / "local-chat/data/video-sessions.json"
        document = run.get(store)
        history = next(item for item in document["sessions"] if item["id"] == "video-history")
        # Keep both source takes separate from the playable composite.
        for version in history["versions"]:
            target = Path(version["outputPath"])
            shutil.copyfile(boat, target)
            version["outputSha256"] = sha(boat)
        film = dict(id="assembled", original="小船靠岸后转向。",
                    scenes=[dict(action="靠岸", prompt="小船靠岸", seconds=2.5,
                                 clipId="a", sha256=history["versions"][0]["outputSha256"]),
                            dict(action="转向", prompt="小船转向", seconds=2.5,
                                 clipId="b", sha256=history["versions"][1]["outputSha256"])],
                    fps=24, finish={}, recipe=dict(editor=dict(text="小船靠岸后转向。"),
                    media=dict(mode=0), mediaHashes={}, profileId="minimax-h3", automaticDuration=False))
        composite = root / "finished.mp4"
        shutil.copyfile(boat, composite)
        history["versions"].append(dict(id="assembled", outputPath=str(composite), outputSha256=sha(composite),
              edit=dict(parentId="a", changes={}, width=256, height=256, hasAudio=False, durationSeconds=5, film=film)))
        history["selectedVersionId"] = "assembled"
        history["lastOutputPath"] = str(composite)
        run.put(store, document)

    name = "VideoShotStrip-" + uuid.uuid4().hex
    desktop = win32service.CreateDesktop(name, 0, win32con.MAXIMUM_ALLOWED, None)
    with tempfile.TemporaryDirectory(prefix="shot-strip-", dir=out) as temp:
        client = run.Client(exe, Path(temp), False, history=True, desktop=(name, desktop))
        try:
            client.start(configure=setup)
            client.resize(900, 720)
            client.click("VideoModeItem")
            client.select("VideoSessionPicker", "video-history")
            wait_until(client, lambda: "VideoShotStrip" in client.req("rects")["bounds"], seconds=15)
            bounds = client.req("rects")["bounds"]
            assert "VideoShotStrip" in bounds and "VideoShotStripToggle" in bounds, bounds.keys()
            assert "VideoShotStripShot_1" in bounds and "VideoShotStripShot_2" in bounds, bounds.keys()
            frames = thumbnail_evidence(client, out)
            client.click("VideoShotStripToggle")
            client.shot(out / "shot-strip-collapsed.png")
            assert "VideoShotStripItems" not in client.req("rects")["bounds"], "Toggle should collapse thumbnails"
            client.click("VideoShotStripToggle")
            wait_until(client, lambda: "VideoShotStripItems" in client.req("rects")["bounds"])
            client.click("VideoShotStripShot_2")
            client.shot(out / "shot-strip-shot-2.png")
            assert read(client, "VideoPreviewTimelineText", "0:02").startswith("0:02")
            def playback():
                return client.req("video-position", "VideoPreview")
            assert abs(playback()["seconds"] - 2.5) < .05
            timeline = check_paused_timeline(client, out, comfy, boat)
            # Reaching the end leaves the native player in replay mode until a
            # seek clears it. Check what actually plays, not just the slider.
            client.set_value("VideoPreviewTimeline", "4.8")
            client.click("VideoPlayPauseButton")
            wait_until(client, lambda: playback()["state"] == "Paused" and playback()["seconds"] >= 5, seconds=9)
            client.click("VideoShotStripShot_2")
            assert read(client, "VideoPreviewTimelineText", "0:02").startswith("0:02")
            client.click("VideoPlayPauseButton")
            wait_until(client, lambda: playback()["state"] == "Playing", seconds=3)
            resumed = playback()["seconds"]
            assert 2.48 <= resumed < 4.6, resumed
            client.click("VideoShotStripShot_2")
            assert abs(playback()["seconds"] - 2.5) < .05
            client.click("VideoShotStripRetakeButton")
            assert read(client, "VideoPromptInput", "只重拍第2镜")
            draft = selected(client)["draftPrompt"]
            assert draft == "未发送的新想法", draft
            wait_until(client, lambda: "VideoShotStripItems" not in client.req("rects")["bounds"])
            wait_until(client, lambda: client.req("rects")["bounds"]["VideoPreview"]["h"] > 42)
            client.shot(out / "retake-ready.png")
            assert selected(client)["selectedVersionId"] == "assembled"
            assert not (client.dir / "local-chat/data/video-job-runtime.json").is_file()
            client.set_value("VideoPromptInput", "只重拍第2镜，船向右转")
            client.click("VideoShotStripToggle")
            wait_until(client, lambda: "VideoShotStripShot_1" in client.req("rects")["bounds"])
            client.click("VideoShotStripShot_1")
            client.click("VideoShotStripRetakeButton")
            assert read(client, "VideoPromptInput", "只重拍第2镜，船向右转") == "只重拍第2镜，船向右转"
            client.select("VideoSessionPicker", "video-same-title")
            assert "VideoShotStrip" not in client.req("rects")["bounds"], "Single/no-film session should not show the strip"
            client.select("VideoSessionPicker", "video-history")
            wait_until(client, lambda: "VideoShotStrip" in client.req("rects")["bounds"])
            assert selected(client)["draftPrompt"] == draft
            client.select("VideoVersionPicker", "a")
            wait_until(client,lambda:"VideoShotStrip" not in client.req("rects")["bounds"])
            assert selected(client)["selectedVersionId"] == "a"
            normal_close(client)
            return dict(source=source, sourceSha256=digest(boat), frames=frames, collapsed=True,
                        shot=2, draft=draft, timeline=timeline, singleFilmControl=True, resumedAfterEnd=resumed)
        finally:
            client.stop()
            desktop.CloseDesktop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--comfy", type=Path, required=True)
    parser.add_argument("--boat", type=Path, required=True,
                        help="Known silent local MP4 with visibly different early/later frames.")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    receipt = dict(app=str(args.exe), appSha256=digest(args.exe),
                   uiSha256=digest(args.exe.with_suffix(".dll")),
                   coreSha256=digest(args.exe.parent / "QwenLocalChat.Core.dll"),
                   boat=str(args.boat), comfy=str(args.comfy))
    try:
        run.put(args.out / "receipt.json", dict(receipt, status="PASS", **verify(**vars(args))))
    except Exception as error:
        run.put(args.out / "receipt.json", dict(receipt, status="FAIL", error=str(error),
                                                 trace=traceback.format_exc()))
        raise
