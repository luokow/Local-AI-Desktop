"""Private WinUI desktop, 124-frame 24fps silent paper boat. No generation."""
import argparse
from pathlib import Path
import shutil
import tempfile

import run
from chat_reference import read, choose
from footer_actions import wait_until
from video_real_e2e import configure_real_profile
from video_versions import prepare, selected, sha
from window_layout import normal_close


def verify(exe, out, comfy, boat):
    def setup(root):
        prepare(root)
        configure_real_profile(root, comfy)
        file = root / "local-chat/data/video-sessions.json"
        doc = run.get(file)
        history = next(s for s in doc["sessions"] if s["id"] == "video-history")
        item = history["versions"][1]
        shutil.copyfile(boat, item["outputPath"])
        item["outputSha256"] = sha(boat)
        run.put(file, doc)

    with tempfile.TemporaryDirectory(prefix="cut-preview-", dir=out) as temp:
        c = run.Client(exe, Path(temp), False, history=True)
        def shot(name):
            c.req("capture-dialog")
            shutil.copyfile(c.dir / "frame.png", out / (name + ".png"))
        def open_edit(seconds=1.25):
            wait_until(c, lambda: "VideoPreview" in c.req("rects")["bounds"])
            pause = c.req("video-pause-at", "VideoPreview", str(seconds))
            assert abs(pause["seconds"] - seconds) < .02, pause
            if "EditVideoClipButton" not in c.req("rects")["bounds"]:
                c.click("ClipMenuButton")
            c.click("EditVideoClipButton")
            assert read(c, "ClipStart", "0") == "0"
        try:
            c.start(configure=setup)
            c.resize(1150, 860)
            c.click("VideoModeItem")
            c.select("VideoSessionPicker", "video-history")
            open_edit()
            c.set_value("ClipStart", "3")
            c.set_value("ClipEnd", "4")
            if c.req("dialog-primary-enabled")["enabled"]:
                assert "保留末帧 3.958" in read(c, "ClipPreviewTime"), "Save raced ahead of frame validation"
            assert "ClipPreviewTime" in c.req("interactive-rects")["bounds"], "No updated cut preview time"
            last = read(c, "ClipPreviewTime", "3.958")
            assert c.req("dialog-primary-enabled")["enabled"]
            assert "时长 1 秒" in last, last
            shot("tail")
            c.set_value("ClipLeft", "12")
            c.set_value("ClipStartSlider", "3.01")
            assert read(c, "ClipStart", "3.01") == "3.01"
            fractional = read(c, "ClipPreviewTime", "3.042")
            assert read(c, "ClipLeft") == "12"
            c.set_value("ClipEndSlider", "4.01")
            assert read(c, "ClipEnd", "4.01") == "4.01"
            read(c, "ClipPreviewTime", "4 ")
            c.set_value("ClipEnd", "1")
            assert not c.req("dialog-primary-enabled")["enabled"]
            c.set_value("ClipEnd", "4")
            # This 24 fps fixture has no presentation timestamp in this interval.
            # A preview failure must keep the edit open and make its incomplete
            # cut ineligible for saving, instead of deferring the failure until
            # after the dialog closes.
            c.set_value("ClipStart", "3.001")
            c.set_value("ClipEnd", "3.002")
            read(c, "ClipPreviewTime", "区间内没有画面")
            assert not c.req("dialog-primary-enabled")["enabled"]
            assert read(c, "ClipStart") == "3.001"
            assert read(c, "ClipEnd") == "3.002"
            assert read(c, "ClipLeft") == "12"
            # The adjacent single source frame is a valid minimal cut.
            c.set_value("ClipEnd", "3.05")
            read(c, "ClipPreviewTime", "保留末帧 3.042")
            assert c.req("dialog-primary-enabled")["enabled"]
            c.set_value("ClipStart", "3")
            c.set_value("ClipEnd", "4")
            choose(c, "cancel")
            assert len(selected(c)["versions"]) == 2
            c.resize(760, 688)
            open_edit()
            c.click("ClipMarkIn")
            assert read(c, "ClipStart", "1.25") == "1.25"
            c.set_value("ClipEnd", "4")
            c.set_value("ClipStart", "3")
            first = read(c, "ClipPreviewTime", "3 ")
            shot("head")
            choose(c)
            wait_until(c, lambda: len(selected(c)["versions"]) == 3, seconds=18)
            saved = selected(c)
            child = saved["versions"][-1]
            assert child["edit"]["parentId"] == "b" and abs(child["edit"]["durationSeconds"] - 1) < .001, child
            assert sha(Path(saved["versions"][1]["outputPath"])) == sha(boat)
            assert saved["draftPrompt"] == "未发送的新想法"
            assert not (c.dir / "local-chat/data/video-job-runtime.json").exists()
            # The session is persisted before the result player opens and the
            # clip operation releases its temporary paused image in finally.
            wait_until(c, lambda: not list((c.dir / "local-chat/data/video-clips").glob("*.png")), seconds=8)
            shutil.copyfile(child["outputPath"], out / "edit.mp4")

            # Frame 13 starts at 13/24 s, just before the displayed 0.542.
            # Typing that number and marking the paused frame must keep different edges.
            c.select("VideoVersionPicker", "b")
            wait_until(c, lambda: selected(c)["selectedVersionId"] == "b")
            wait_until(c, lambda: c.req("video-position", "VideoPreview")["duration"] > 5)
            open_edit(.56)
            read(c, "ClipPreviewTime", "当前帧 0.542")
            assert read(c, "ClipEnd") == "5.167"
            assert not c.req("dialog-primary-enabled")["enabled"]
            edges = {}

            def check_edge(name, expected):
                edges[name] = read(c, "ClipPreviewTime", expected)
                assert c.req("dialog-primary-enabled")["enabled"], edges[name]

            c.set_value("ClipStart", "0.25")
            c.set_value("ClipEnd", "0.542")
            check_edge("typedEnd", "保留末帧 0.542 秒")
            c.click("ClipMarkOut")
            assert read(c, "ClipEnd") == "0.542"
            check_edge("markedEnd", "保留末帧 0.5 秒")
            c.set_value("ClipEnd", "0.5420")
            check_edge("extendedEnd", "保留末帧 0.542 秒")
            c.set_value("ClipEnd", "1")
            c.set_value("ClipStart", "0.542")
            check_edge("typedStart", "保留首帧 0.583 秒")
            c.click("ClipMarkIn")
            assert read(c, "ClipStart") == "0.542"
            check_edge("markedStart", "保留首帧 0.542 秒")
            c.set_value("ClipLeft", "12")
            c.click("ClipReset")
            assert read(c, "ClipLeft", "0") == "0"
            check_edge("resetCrop", "保留首帧 0.542 秒")
            c.set_value("ClipStartSlider", "0.55")
            c.set_value("ClipStartSlider", "0.542")
            assert read(c, "ClipStart") == "0.542"
            check_edge("sliderStart", "保留首帧 0.583 秒")
            choose(c)
            wait_until(c, lambda: len(selected(c)["versions"]) == 4, seconds=18)
            result = selected(c)
            cut = result["versions"][-1]
            assert result["selectedVersionId"] == cut["id"] and cut["edit"]["parentId"] == "b", cut
            assert cut["edit"]["changes"]["startSeconds"] == .542 and cut["edit"]["changes"]["endSeconds"] == 1, cut
            assert abs(cut["edit"]["durationSeconds"] - 10/24) < .001, cut  # frames 14 through 23
            assert sha(Path(cut["outputPath"])) == cut["outputSha256"]
            assert result["versions"][:-1] == saved["versions"] and result["draftPrompt"] == saved["draftPrompt"]
            wait_until(c, lambda: not list((c.dir / "local-chat/data/video-clips").glob("*.png")), seconds=8)
            normal_close(c)
            return dict(first=first, last=last, fractional=fractional, edit=child["edit"],
                        original=sha(boat), draft=saved["draftPrompt"], cancel=True,
                        edges=edges, sliderEdit=cut["edit"])
        finally:
            if c.process is not None:
                c.stop()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for field in ("exe", "out", "comfy", "boat"):
        p.add_argument("--" + field, type=Path, required=True)
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    run.put(args.out / "receipt.json", verify(**vars(args)))
