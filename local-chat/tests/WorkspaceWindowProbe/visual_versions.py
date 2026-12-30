"""Isolated visual history comparison; uses the existing tiny safe MP4 fixture only."""
import argparse
import tempfile
import traceback
from pathlib import Path

import run
import shutil
from footer_actions import wait_until
from video_versions import prepare


def verify(exe, out):
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="localai-version-visual-", ignore_cleanup_errors=True) as temp:
        client = run.Client(exe, Path(temp), False, history=True)
        try:
            store = Path(temp) / "local-chat/data/video-sessions.json"
            def setup(root):
                prepare(root)
                document = run.get(store)
                second = next(s for s in document["sessions"] if s["id"] == "video-same-title")
                asset = Path(__file__).resolve().parents[2] / "src/QwenLocalChat.WinUI/Assets/AppIconMark.png"
                for name in ("a.png", "b.png"):
                    shutil.copyfile(asset, root / name)
                second.update(conditioningMode="first_last_frame", firstFramePath=str(root / "a.png"),
                              lastFramePath=str(root / "b.png"))
                run.put(store, document)
            client.start(configure=setup)
            client.resize(1100, 820)
            client.click("VideoModeItem")
            client.select("VideoSessionPicker", "video-history")
            wait_until(client, lambda: "VideoPreview" in client.req("rects")["bounds"])
            assert all(client.clip_metadata()), "name and details must remain reachable"
            client.click_clip_action("CompareVideoVersionsButton")
            wait_until(client, lambda: "VideoVersionCompareCurrent" in client.req("interactive-rects")["bounds"])
            bounds = client.req("interactive-rects")["bounds"]
            for key in ("VideoVersionComparePrevious", "VideoVersionCompareCurrent", "VideoVersionCompareSync"):
                assert key in bounds, f"comparison dialog missing {key}"
            ids = ("VideoVersionComparePrevious", "VideoVersionCompareCurrent")
            def positions():
                return [client.req("video-position", key) for key in ids]
            wait_until(client, lambda: all(p["width"] and p["height"] and p["duration"] > 1.0 for p in positions()))
            assert all(p["muted"] and p["state"] != "Playing" for p in positions())
            client.req("video-pause-at", ids[1], "0.75")
            assert positions()[0]["seconds"] < .1
            client.click("VideoVersionCompareSync")
            wait_until(client, lambda: all(abs(p["seconds"] - .75) < .04 for p in positions()))
            synced = positions()
            client.req("capture-dialog")
            shutil.copyfile(client.dir / "frame.png", out / "version-comparison.png")
            client.req("dialog-choice", "cancel")
            client.select("VideoSessionPicker", "video-same-title")
            wait_until(client, lambda: client.info("SwapVideoFramesButton")["enabled"])
            for width in (1100, 535):
                client.resize(width, 800)
                bounds = client.req("rects")["bounds"]
                swap = bounds["SwapVideoFramesButton"]
                for key in ("FirstFrameThumbnail", "LastFrameThumbnail", "ClearLastFrameButton", "PreviewFirstFrameButton"):
                    assert bounds[key]["y"] + bounds[key]["h"] <= swap["y"] + 1, (key, bounds[key], swap)
            client.shot(out / "frames-narrow.png")
            for key in ("PreviewFirstFrameButton", "PreviewLastFrameButton"):
                client.click(key)
                wait_until(client, lambda: "VideoImagePreview" in client.req("interactive-rects")["bounds"])
                if key == "PreviewFirstFrameButton":
                    from overlay_theme import check_dialog_surface
                    run.put(out / "video-frame-backdrop.json", check_dialog_surface(client, preview=True))
                else:
                    client.req("dialog-choice", "cancel")
                wait_until(client, lambda: "VideoImagePreview" not in client.req("interactive-rects")["bounds"])
            client.click("SwapVideoFramesButton")
            def selected():
                return next(s for s in run.get(store)["sessions"] if s["id"] == "video-same-title")
            wait_until(client, lambda: Path(selected()["firstFramePath"]).name == "b.png")
            assert Path(selected()["lastFramePath"]).name == "a.png"
            client.click("ClearLastFrameButton")
            wait_until(client, lambda: not client.info("SwapVideoFramesButton")["enabled"])
            assert Path(selected()["firstFramePath"]).name == "b.png" and not selected().get("lastFramePath")
            assert len(next(s for s in run.get(store)["sessions"] if s["id"] == "video-history")["versions"]) == 2
            return {"comparison": True, "synced": synced, "modelStarted": False,
                    "previewSwapClear": True, "widths": [1100, 535]}
        except Exception:
            if client:
                try:
                    client.shot(out / "failure.png")
                except Exception:
                    pass
            raise
        finally:
            client.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    try:
        result = verify(options.exe, options.out)
        run.put(options.out / "receipt.json", {"status": "PASS", "sha256": run.sha(options.exe), **result})
    except Exception as error:
        run.put(options.out / "receipt.json", {"status": "FAIL", "error": str(error), "trace": traceback.format_exc()})
        raise
