"""Edit a moving sign in the real app, compare privately, and mix a distinct test signal. No model runs."""
import argparse
import copy
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import traceback

import run
from footer_actions import wait_until
from video_film_fixture import configure, events, fixture, paths, read
from video_studio import play, sha
from video_versions import prepare
from video_versions_real import state
from window_layout import normal_close


def media(args, directory, *extra):
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    tool = Path(__file__).with_name("video_precision_media.py")
    result = subprocess.run([str(args.comfy / ".venv/Scripts/python.exe"), "-I", "-B", str(tool), str(directory), *extra],
                            env=env, check=True, text=True, stdout=subprocess.PIPE, timeout=25, creationflags=subprocess.CREATE_NO_WINDOW)
    if extra:
        return json.loads(result.stdout)


def prepare_transfer(home):
    data = home / "local-chat/data"
    chats = run.get(data / "sessions.json")
    chats["activeId"] = "chat-history"
    run.put(data / "sessions.json", chats)
    # Associate a single film with a work, with an unrelated same-title work next to it.
    work = dict(id="film", name="河岸", items=[])
    other = dict(id="other", name="河岸", items=[])
    origin = dict(area="Chat", session="chat-history", item="excerpt", version="v1",
                  caption="选段", text="小船停在桥边")
    trip = dict(id="trip-film", workId="film", source=origin, destination="Video",
                targetSession="video-history", picks=[], priorChoice=None)
    run.put(data / "creative-studio.json", dict(works=[work, other], trips=[trip]))


def transfer_film(c, results):
    from chat_reference import choose, read as text
    from search_sources import click_path
    c.resize(1120, 810)
    click_path(c, "ChatModeItem", "StudioAction", "StudioWorks", "StudioWorkfilm", "ArchiveWork")
    details = text(c, "ArchiveDetails", "#film")
    assert "#video-history" in details and "#other" not in details and "#video-same-title" not in details
    target = c.dir / "film.laipack"
    choose(c)
    run.drive_native_file_picker(c, target, saving=True)
    text(c, "ArchiveSavedPath", target.name, seconds=18)
    assert target.is_file()
    click_path(c, "ArchiveCheckCopy")
    preview = text(c, "ArchiveDetails", "#video-history")
    assert "#other" not in preview
    dest = c.dir / "restored"
    dest.mkdir()
    choose(c)
    run.drive_native_folder_picker(c, dest)
    restored = Path(text(c, "ArchiveCopyPath", "LocalAI-", seconds=16)).resolve(strict=True)
    assert restored.parent == dest and (restored / "LocalAI-copy.json").is_file()
    choose(c, "cancel")
    results["transfer"] = dict(package=sha(target), preview=preview, details=details)
    return restored


def check_film(root, previous, original):
    restored = read(root / "local-chat/data/video-sessions.json")
    assert len(restored["sessions"]) == 1
    row = restored["sessions"][0]
    assert row["id"] == "video-history" and row["selectedVersionId"] == previous["selectedVersionId"]
    assert row["draftPrompt"] == previous["draftPrompt"]
    versions = row["versions"]
    assert [v["id"] for v in versions] == [v["id"] for v in previous["versions"]]
    assert len(versions) == 4
    sign = versions[2]["edit"]["changes"]["sign"]
    recording = versions[1]["edit"]["film"]["h3Recordings"][0]
    assert versions[3]["edit"]["changes"]["voiceSourceVersionId"] == versions[1]["id"]
    files = [v["outputPath"] for v in versions] + [sign["logoPath"], recording["path"]]
    for name, expected in zip(files, original, strict=True):
        assert Path(name).resolve(strict=True).is_relative_to(root) and sha(name) == expected
    assert row["lastOutputPath"] == versions[-1]["outputPath"]
    return files


def run_review(c, results, setup, store, assets, args):
    def current():
        doc = read(store)
        return next(s for s in doc["sessions"] if s["id"] == "video-history")

    def chosen(count):
        try:
            wait_until(c, lambda: len(current()["versions"]) == count and
                       current()["selectedVersionId"] == current()["versions"][-1]["id"] and
                       "VideoPreview" in c.req("rects")["bounds"], seconds=35)
        except AssertionError as exc:
            raise AssertionError((state(c, "VideoJobStatus"), current().get("lastStatus"))) from exc
        clip = current()["versions"][-1]
        assert sha(clip["outputPath"]) == clip["outputSha256"] and current()["draftPrompt"] == draft
        return clip

    def pos(tag):
        return c.req("video-position", "VideoVersionCompare" + tag)

    def note(text, timeout=12):
        return wait_until(c, lambda: text in state(c, "VideoSignStatus"), seconds=timeout)

    def mark(timecode, left):
        c.set_value("VideoSignTime", str(timecode))
        c.click("VideoSignReadFrame")
        note(("Loaded " if args.english else "已读取 ") + str(timecode))
        c.set_value("VideoSignPosition", f"{left} 52 90 36")
        c.set_value("VideoSignForeground", "112 30 24 132")
        c.click("VideoSignAddKey")
        note(("Saved boxes at " if args.english else "已保存 ") + str(timecode))

    def select(clip):
        c.select("VideoVersionPicker", clip["id"])
        wait_until(c, lambda: current()["selectedVersionId"] == clip["id"])
        play(c)

    def step(label):
        print(label, flush=True)
        results["step"] = label

    step("opening")
    c.start(configure=setup)
    c.resize(824 if args.english else 1150, 790)
    if "VideoPromptInput" not in c.req("rects")["bounds"]:
        c.click("VideoModeItem")
    results["open"] = play(c)
    c.edit_video_draft()
    draft = state(c, "VideoPromptInput")
    assert draft == current()["draftPrompt"] and draft
    one, two = current()["versions"][:2]
    assert current()["selectedVersionId"] == (current()["versions"][-1] if args.switch_only else one)["id"]
    saved = {x["id"]: sha(x["outputPath"]) for x in (one, two)}
    if args.switch_only:
        mixed = current()["versions"][-1]
    else:
        step("drawing")
        c.click_clip_action("VideoSignEditButton", seconds=10)
        wait_until(c, lambda: state(c, "VideoSignEnd"), seconds=15)
        c.set_value("VideoSignEnd", "2.5")
        c.set_value("VideoSignPosition", "319 100 100 60")
        c.click("VideoSignAddKey")
        note("integers" if args.english else "整数")
        mark(0, 40)
        mark(2, 136)
        step("choosing file")
        c.click("VideoSignLogo")
        assert run.drive_native_file_picker(c, assets / "marker.png", saving=False) == "selected"
        note("marker.png")
        c.req("dialog-choice", "primary")
        step("rendering")
        sign = chosen(3)
        results["sign"] = sign["edit"]["changes"]["sign"]
        definition = results["sign"]
        assert definition["sourceVersionId"] == one["id"]
        assert definition["logoSha256"].lower() == sha(assets / "marker.png")
        assert [x["seconds"] for x in definition["keys"]] == [0, 2]
        assert all(x["occlusion"] and x["occlusion"]["x"] == .35 for x in definition["keys"])
        assert definition["end"] == 2.5
        play(c)
        step("reopening")
        c.click_clip_action("VideoSignEditButton", seconds=10)
        note("marker.png")
        assert state(c, "VideoSignEnd") == "2.5"
        c.req("dialog-choice", "cancel")
        assert len(current()["versions"]) == 3
        step("checking audio")
        c.click_clip_action("ReviewVideoButton", seconds=10)
        wait_until(c, lambda: c.req("video-review")["open"], seconds=30)
        c.click("VideoReviewAudioPeak")
        wait_until(c, lambda: not c.req("video-review")["open"])
        focus = wait_until(c, lambda: (p if .61 < (p := c.req("video-position", "VideoPreview"))["seconds"] < .86 and
                                       p["state"] == "Paused" and p["muted"] else None))
        results["peak"] = focus
        step("mixing")
        c.click_clip_action("VideoVoiceMixButton", seconds=10)
        wait_until(c, lambda: c.req("dialog-primary-enabled")["enabled"])
        c.req("dialog-choice", "cancel")
        assert len(current()["versions"]) == 3
        c.click_clip_action("VideoVoiceMixButton", seconds=10)
        wait_until(c, lambda: c.req("dialog-primary-enabled")["enabled"])
        c.req("dialog-choice", "primary")
        mixed = chosen(4)
        assert mixed["edit"]["parentId"] == sign["id"] and mixed["edit"]["hasAudio"]
        results["voice"] = mixed["edit"]["changes"]["voiceSourceVersionId"]
        assert results["voice"] == two["id"]
        results["measured"] = media(args, assets, "--verify", sign["outputPath"], mixed["outputPath"])
        play(c)
    def main_pos():
        return c.req("video-position", "VideoPreview")

    c.req("video-pause-at", "VideoPreview", "0")
    assert main_pos()["muted"]
    c.click("VideoPlayPauseButton")
    wait_until(c, lambda: main_pos()["state"] == "Playing" and main_pos()["seconds"] > .04)
    monitor = results["monitor"] = dict(start=main_pos())
    assert monitor["start"]["muted"]
    step("comparing")
    c.click_clip_action("CompareVideoVersionsButton", seconds=10)
    wait_until(c, lambda: pos("Previous")["duration"] > 2.9 and pos("Current")["duration"] > 2.9, seconds=14)
    wait_until(c, lambda: c.info("VideoVersionCompareTime")["enabled"])
    for side in ("Previous", "Current"):
        assert pos(side)["muted"]
    monitor["entered"] = main_pos()
    # Both comparison players are paused. Select each source and return to mute before playing.
    for key, zh, en, muted in (
            ("left", "听左侧整条音轨", "Listen to left soundtrack", [False,True]),
            ("right", "听右侧整条音轨", "Listen to right soundtrack", [True,False]),
            ("off", "静音对比", "Muted comparison", [True,True])):
        assert all(pos(s)["state"] == "Paused" for s in ("Previous", "Current"))
        c.select("VideoVersionCompareSound", en if args.english else zh)
        monitor[key] = [pos(s)["muted"] for s in ("Previous", "Current")]
        assert monitor[key] == muted
    monitor["after"] = main_pos()
    assert monitor["entered"]["state"] == "Paused" and monitor["after"]["state"] == "Paused", monitor
    assert abs(monitor["after"]["seconds"] - monitor["entered"]["seconds"]) < .05
    c.set_value("VideoVersionCompareZoom", "2")
    c.set_value("VideoVersionCompareFocusX", ".42")
    c.set_value("VideoVersionCompareFocusY", ".32")
    assert float(state(c, "VideoVersionCompareZoom")) == 2
    c.set_value("VideoVersionCompareTime", "2.65")
    wait_until(c, lambda: all(abs(pos(s)["seconds"] - 2.65) < .07 for s in ("Previous", "Current")))
    results["compared"] = [pos(s) for s in ("Previous", "Current")]
    # The default left source is the parent. Select a different saved take, then an exchanged file.
    c.select("VideoVersionComparePicker", one["id"])
    wait_until(c, lambda: pos("Previous")["duration"] > 2.9 and pos("Current")["seconds"] < .09)
    def checkpoint(label):
        try:
            results[label] = dict(picker=c.req("selected", "VideoVersionComparePicker"),
                                  previous=pos("Previous"), current=pos("Current"),
                                  button=c.info("VideoVersionCompareTime").get("enabled"))
        except Exception as err:
            results[label] = dict(error=str(err))
        print(label, results[label], flush=True)
    checkpoint("beforeMismatch")
    second_file = Path(two["outputPath"])
    original = second_file.read_bytes()
    try:
        second_file.write_bytes(original + b"changed")
        c.select("VideoVersionComparePicker", two["id"])
        wait_until(c, lambda: c.req("selected", "VideoVersionComparePicker")["id"] == one["id"] and
                   pos("Previous")["duration"] > 2.9)
        results["mismatch_keeps_prior"] = True
    finally:
        checkpoint("afterMismatch")
        second_file.write_bytes(original)
    c.select("VideoVersionComparePicker", two["id"])
    wait_until(c, lambda: c.req("selected", "VideoVersionComparePicker")["id"] == two["id"] and
               pos("Previous")["duration"] > 2.9)
    c.set_value("VideoVersionCompareTime", ".15")
    c.click("VideoVersionComparePlay")
    wait_until(c, lambda: pos("Current")["seconds"] > .48 and pos("Previous")["seconds"] > .45)
    c.click("VideoVersionComparePlay")
    assert all(pos(s)["muted"] for s in ("Previous", "Current"))
    c.req("dialog-choice", "cancel")
    assert current()["selectedVersionId"] == mixed["id"]
    monitor["closed"] = main_pos()
    assert monitor["closed"]["state"] == "Paused"
    assert abs(monitor["closed"]["seconds"] - monitor["entered"]["seconds"]) < .05
    select(one)
    select(mixed)
    assert {x["id"]: sha(x["outputPath"]) for x in (one, two)} == saved
    assert draft == current()["draftPrompt"]
    results["originals"] = saved
    if args.portable:
        step("packing the selected film")
        before = current()
        restored = transfer_film(c, results)
    step("closing")
    normal_close(c)
    if args.switch_only:
        return
    step("reopening mixed version")
    prior = {Path(p): sha(p) for p in [one["outputPath"], two["outputPath"], sign["outputPath"],
                                       mixed["outputPath"], assets / "marker.png", assets / "voice.wav"]}
    c.history = False  # Restart from the saved workspace, without copying the seed history over it.
    service_home = c.dir
    logo = "marker.png"
    if args.portable:
        files = check_film(restored, before, prior.values())
        results["transfer"]["verifiedInputs"] = len(files)
        # Remove every original input from its test location before the restored editor starts.
        offline = {}
        for name, expected in prior.items():
            replacement = name.with_name(name.name + ".offline")
            assert not replacement.exists()
            name.rename(replacement)
            offline[replacement] = expected
        prior = {**offline, **{Path(p): sha(p) for p in files}}
        c.dir = restored
        store, _ = paths(restored)
        one, two, sign, mixed = current()["versions"]
        logo = Path(files[4]).name
        results["transfer"]["openedWithOriginalsOffline"] = True
    def reopen(home):
        configure(home, service_home=service_home)
        if args.english:
            (home / "local-chat/data/ui-language.txt").write_text("en-US", encoding="utf-8")
    c.start(preserve_settings=True, configure=reopen)
    c.resize(824 if args.english else 1150, 790)
    if "VideoPromptInput" not in c.req("rects")["bounds"]:
        c.click("VideoModeItem")
    play(c)
    assert current()["selectedVersionId"] == mixed["id"]
    step("editing sign over a saved voice mix")
    c.click_clip_action("VideoSignEditButton", seconds=10)
    wait_until(c, lambda: state(c, "VideoSignEnd"), seconds=15)
    results["reopenedSign"] = dict(status=state(c, "VideoSignStatus"), end=state(c, "VideoSignEnd"))
    note(logo)
    assert state(c, "VideoSignEnd") == "2.5"
    mark(0, 174)
    mark(2, 210)
    c.req("dialog-choice", "primary")
    moved = chosen(5)
    moved_sign = moved["edit"]["changes"]["sign"]
    assert moved["edit"]["parentId"] == mixed["id"] and moved["edit"]["hasAudio"]
    assert moved_sign["sourceVersionId"] == one["id"] and moved_sign["logoSha256"] == definition["logoSha256"]
    assert [key["seconds"] for key in moved_sign["keys"]] == [0, 2]
    assert moved_sign["end"] == 2.5
    results["moved"] = media(args, assets, "--moved", mixed["outputPath"], moved["outputPath"])
    assert all(sha(p) == expected for p, expected in prior.items())
    play(c)
    select(mixed)
    select(moved)
    assert current()["draftPrompt"] == draft
    step("closing after sign and voice")
    normal_close(c)


def verify(args, results):
    args.out.mkdir(exist_ok=False, parents=True)
    results.update(status="FAIL", candidate=sha(args.exe))
    try:
        with tempfile.TemporaryDirectory(prefix="precision-fixture-") as tmp:
            assets = Path(tmp)
            media(args, assets)
            args.video = assets / "clip.mp4"
            with fixture(args) as root, ExitStack() as owned:
                store, rt = paths(root)
                name = "Precision" + run.uuid.uuid4().hex[:12]
                desk = run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)
                owned.callback(run.close_desktop, desk)
                c = run.Client(args.exe, root, False, history=True, desktop=(name, desk))

                def setup(home):
                    prepare(home, media=args.video)
                    if args.portable:
                        prepare_transfer(home)
                    configure(home)
                    if args.english:
                        (store.parent / "ui-language.txt").write_text("en-US", encoding="utf-8")
                    doc = read(store)
                    doc["activeId"] = "video-history"
                    active = next(s for s in doc["sessions"] if s["id"] == "video-history")
                    one, two = active["versions"]
                    active.update(selectedVersionId=one["id"], lastOutputPath=one["outputPath"],
                                  lastError=None, lastStatus="", lastPrompt=one["request"]["prompt"])
                    # Substitute a measurable test signal in the saved separate-recording slot.
                    # No speech model or external service participates.
                    line = "出发。"
                    recording = assets / "voice.wav"
                    film = dict(id="fixture-film", original=line, fps=0, parentId=one["id"],
                                scenes=[dict(action="", prompt="", seconds=3, clipId=one["id"], sha256=one["outputSha256"])],
                                finish=dict(narration=line, voiceEngine="minimax-h3-recording", voiceGain=1.0),
                                h3Recordings=[dict(text=line, path=str(recording), sha256=sha(recording))])
                    two.pop("request")
                    two["edit"] = dict(parentId=one["id"], changes={}, width=320, height=192,
                                       durationSeconds=3, hasAudio=True, film=film)
                    if args.switch_only:
                        for label in ("c", "d"):
                            path = home / (label + ".mp4")
                            shutil.copyfile(args.video, path)
                            clip = dict(copy.deepcopy(one), id=label, outputPath=str(path))
                            active["versions"].append(clip)
                            active.update(lastOutputPath=str(path), selectedVersionId=label)
                    run.put(store, doc)

                try:
                    run_review(c, results, setup, store, assets, args)
                    assert not events(root) and not rt.exists()
                    results.update(status="PASS", service_submissions=0, signal="synthetic 257 Hz base and 1123 Hz separate")
                finally:
                    c.stop()
    except Exception:
        results["error"] = traceback.format_exc()
        raise
    finally:
        run.put(args.out / "receipt.json", results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--comfy", type=Path, required=True)
    parser.add_argument("--english", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--switch-only", action="store_true")
    mode.add_argument("--portable", action="store_true")
    verify(parser.parse_args(), {})
