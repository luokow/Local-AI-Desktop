"""Private-desktop regression for automatic gait repair after a normal video submit.

The fixture starts only its own loopback Comfy stub and writes only the private
`run.Client` root. It never contacts the configured real ComfyUI service.
`LOCAL_AI_VIDEO_TOOLS` is intentionally inherited from the caller so candidate
and installed payloads can be checked with their respective pose weights.
"""
import argparse, hashlib, json, shutil, time
from pathlib import Path

import run
from footer_actions import wait_until
from video_film_fixture import configure, fixture, read
from window_layout import normal_close

PROMPT = "成年女士自然步行，镜头固定，环境声"
ISSUE = {"limb-break": "limb-break", "foot-slide": "foot-slide"}

def load(path): return run.get(path)
def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()

def sessions(path):
    doc = load(path)
    assert len(doc["sessions"]) == 1, doc
    return doc, doc["sessions"][0]

def review_files(cache): return [load(path) for path in cache.glob("*.json")]

def exercise(args):
    args.out.mkdir(parents=True, exist_ok=False)
    assert args.sample.is_file() and args.comfy.is_dir() and args.exe.is_file()
    assert args.expect in (*ISSUE, "clean")
    args.video = args.sample # VideoFilmFixture names this input `video`.
    with fixture(args) as root:
        data = root / "local-chat/data"; store = data / "video-sessions.json"; cache = data / "video-reviews"
        client = run.Client(args.exe, root, False)
        report = {"expect": args.expect, "sample": str(args.sample), "prompt": PROMPT}
        try:
            client.start(configure=lambda home: configure(root))
            if "VideoPromptInput" not in client.req("rects")["bounds"]: client.click("VideoModeItem")
            client.set_value("VideoPromptInput", PROMPT)
            client.click("StartVideoButton")
            wait_until(client, lambda: any(s.get("versions") for s in read(store).get("sessions",[])), seconds=55)
            _, session = sessions(store)
            parent, = session["versions"]
            parent_path = Path(parent["outputPath"]); parent_hash = sha(parent_path)
            assert parent_path.is_file() and parent_hash == parent["outputSha256"].lower(), parent
            wait_until(client, lambda: bool(list(cache.glob("*.json"))), seconds=55)
            if args.expect == "clean":
                time.sleep(1)
                _, session = sessions(store)
                assert len(session["versions"]) == 1, session
                assert sha(parent_path) == parent_hash
                report["parent"] = parent
                report["reviews"] = review_files(cache)
                assert report["reviews"][0]["PoseSamples"]>0 and not any(
                    i["Code"] in ISSUE for i in report["reviews"][0]["Issues"])
            else:
                code = ISSUE[args.expect]
                wait_until(client, lambda: any(item.get("RepairedFrames", 0) > 0 and any(p.get("Code") == code for p in item.get("Issues", [])) for item in review_files(cache)), seconds=80)
                wait_until(client, lambda: len(sessions(store)[1].get("versions", [])) == 2, seconds=80)
                _, session = sessions(store); parent, child = session["versions"]
                assert Path(parent["outputPath"]) == parent_path and sha(parent_path) == parent_hash
                assert child["edit"]["changes"]["motionRepair"] is True, child
                assert Path(child["outputPath"]).is_file() and Path(child["outputPath"]) != parent_path
                wait_until(client, lambda: len(list(cache.glob("*.json"))) >= 2, seconds=55)
                reviews = review_files(cache)
                parent_review = next(item for item in reviews if item.get("RepairedFrames", 0) > 0 and any(p.get("Code") == code for p in item.get("Issues", [])))
                child_review = next(item for item in reviews if item is not parent_review and
                                    not any(p["Code"] in ISSUE for p in item["Issues"]))
                assert parent_review.get("PoseSamples", 0) > 0, parent_review
                assert child_review["PoseSamples"]>=.95*parent_review["PoseSamples"]
                assert parent_hash==sha(args.sample)
                shutil.copyfile(child["outputPath"],args.out/"corrected.mp4")
                if session.get('selectedVersionId')!=parent['id']:
                    client.select("VideoVersionPicker",parent["id"])
                time.sleep(.6)
                client.click("ReviewVideoButton")
                wait_until(client,lambda:client.req("video-review")["open"],seconds=15)
                dialog=client.req("video-review")
                label="疑似变形" if code=="limb-break" else "疑似滑动"
                point=next(p for p in dialog["points"] if label in p["name"])
                client.req('click',point['id'])
                wait_until(client,lambda:not client.req('video-review')['open'])
                time.sleep(.55)
                position=client.req('video-position','VideoPreview')
                expected=next(p['Seconds'] for p in parent_review['Issues'] if p['Code']==code)
                assert position['state']=='Paused' and abs(position['seconds']-expected)<.08,position
                report.update(dialog=dialog,position=position)
                report.update(parent=parent, child=child, parentReview=parent_review, childReview=child_review)
            before_reopen = len(sessions(store)[1]["versions"])
            normal_close(client); client.stop()
            client = run.Client(args.exe, root, False); client.start(configure=lambda home: configure(root))
            wait_until(client, lambda: "VideoPromptInput" in client.req("rects")["bounds"], seconds=25)
            restored = sessions(store)[1]["versions"]
            assert len(restored) == before_reopen
            assert sha(Path(restored[0]["outputPath"])) == parent_hash
            if args.expect != "clean":
                assert sha(Path(restored[1]["outputPath"])) == sha(args.out/"corrected.mp4")
                assert restored[1]["edit"]["parentId"] == restored[0]["id"]
            assert (root/"events.txt").read_text().count("submit ")==1
            normal_close(client)
            report["status"] = "PASS"
        finally:
            if store.exists():shutil.copyfile(store,args.out/'session.json')
            for p in cache.glob('*.json'):shutil.copyfile(p,args.out/p.name)
            client.stop()
            (args.out / "receipt.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("exe", "comfy", "sample", "out"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--expect", required=True, choices=("limb-break", "foot-slide", "clean"))
    exercise(parser.parse_args())
