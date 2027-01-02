"""Check automatic review, legacy cache invalidation and seek in a real private WinUI window."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import time

import run
from footer_actions import wait_until
from video_clip_edit import paper, sha
from video_studio import play
from video_versions_real import state
from window_layout import normal_close


def exercise(args):
    args.out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="motion-ui-") as directory:
        home = Path(directory)
        data = home / "local-chat/data"
        store = data / "video-sessions.json"
        cache = data / "video-reviews"
        client = run.Client(args.exe, home, False)
        report = {}

        def cache_path(session, version, revision):
            raw = "\n".join([revision, session["id"], version["id"], version["outputSha256"]])
            return cache / (hashlib.sha256(raw.encode()).hexdigest() + ".json")

        def setup(root):
            paper(root, args.clips, args.comfy)
            run.put(data / "settings.json", dict(run.get(data / "settings.json"), startup_page="video", startup_model="none"))
            if args.english:
                (data / "ui-language.txt").write_text("en-US", encoding="utf8")
                run.put(data / "appearance.json", dict(PaletteId="orbit", ArtworkId="orbit"))
            doc = run.get(store)
            session = doc["sessions"][0]
            one, two = session["versions"]
            for item, path, prompt in [
                (one, args.sample, "实拍，主体向右运动。"),
                (two, args.control, "定格动画，主体向右运动。" if args.intentional else "主体匀速向右运动。")
            ]:
                item.update(outputPath=str(path), outputSha256=sha(path))
                item["request"]["origin"]["editor"]["text"] = prompt
            session["lastOutputPath"] = one["outputPath"]
            run.put(store, doc)
            cache.mkdir(exist_ok=True)
            run.put(cache_path(session, one, "review4"), {"Frames": 96, "DurationSeconds": 4, "Issues": []})

        try:
            client.start(configure=setup)
            wait_until(client, lambda: client.req("workspace-ready")["loaded"], seconds=15)
            client.resize(820 if args.english else 1100, 760)
            def bounds():
                return client.req("interactive-rects")["bounds"]

            def draft_text():
                # A finished take opens in Watch. Open its real editor rather than
                # reading the hidden composer, including after a version switch.
                wait_until(client, lambda: "VideoPromptInput" in bounds() or "VideoEditDraft" in bounds(), seconds=15)
                if "VideoEditDraft" in bounds():
                    client.click("VideoEditDraft")
                wait_until(client, lambda: "VideoPromptInput" in bounds())
                return state(client, "VideoPromptInput")

            if not {"VideoPreview", "VideoPromptInput", "VideoEditDraft"}.intersection(bounds()):
                client.click("VideoModeItem")
            session = run.get(store)["sessions"][0]
            draft = draft_text()
            for i, version in enumerate(session["versions"]):
                if i:
                    client.select("VideoVersionPicker", version["id"])
                play(client)
                path = cache_path(session, version, "review6")
                wait_until(client, path.exists, seconds=45)
                review = run.get(path)
                observed = [v for v in review["Issues"] if v["Code"] == "motion-break"]
                if "ReviewVideoButton" not in bounds():
                    client.click("ClipMenuButton")
                    wait_until(client, lambda: "ReviewVideoButton" in bounds())
                client.click("ReviewVideoButton")
                wait_until(client, lambda: client.req("video-review")["open"], seconds=15)
                dialog = client.req("video-review")
                report[str(i)] = dict(automatic=review, dialog=dialog)
                text = "Possible local jump" if args.english else "局部画面疑似跳动"
                jumps = [point for point in dialog["points"] if text in point["name"]]
                assert len(observed) == len(jumps) == 1-i, report
                if not i:
                    assert abs(observed[0]["Seconds"] - 2) < .05
                    assert ("slowing" if args.english else "放慢") in jumps[0]["name"]
                    client.req("click", jumps[0]["id"])
                    wait_until(client, lambda: not client.req("video-review")["open"])
                    time.sleep(.55)
                    position = client.req("video-position", "VideoPreview")
                    report["position"] = position
                    assert position["state"] == "Paused" and abs(position["seconds"]-2) < .08, position
                else:
                    client.req("dialog-choice", "cancel")
            assert draft == draft_text()
            assert not (data / "video-job-runtime.json").exists()
            assert cache_path(session, session["versions"][0], "review4").is_file()
            normal_close(client)
            report["status"] = "PASS"
        finally:
            client.stop()
            (args.out / "receipt.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for key in ["exe", "clips", "comfy", "sample", "control", "out"]:
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--english", action="store_true")
    parser.add_argument("--intentional", action="store_true")
    exercise(parser.parse_args())
