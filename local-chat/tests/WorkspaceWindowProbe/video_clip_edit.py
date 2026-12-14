"""Exercise local edits and pick up a shot through the native video workspace."""
import argparse
import hashlib
import json
import shutil
import tempfile
import time
import traceback
import uuid
from pathlib import Path

import win32con
import win32service

import run
from footer_actions import wait_until
from video_versions_real import configure, playback, state, read_session
from window_layout import normal_close


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def paper(home, clips, comfy):
    configure(home, comfy)
    data = run.get(clips / "video-sessions.json")
    session = data["sessions"][0]
    session.pop("previousDraft", None)
    session["title"] = "纸船漂流"
    for name, item in zip("AB", session["versions"], strict=True):
        path = clips / (name + ".mp4")
        assert sha(path) == item["outputSha256"]
        item["outputPath"] = str(path)
    session.update(lastOutputPath=session["versions"][0]["outputPath"],
                   selectedVersionId=session["versions"][0]["id"], draftPrompt="暂存的日落镜头")
    run.put(home / "local-chat/data/video-sessions.json", data)


def exercise(client, args, result):
    sfile = client.dir / "local-chat/data/video-sessions.json"
    def prepare(home):
        paper(home, args.clips, args.comfy)
        if args.english:
            (home / "local-chat/data/ui-language.txt").write_text("en-US", encoding="utf-8")
            run.put(home / "local-chat/data/appearance.json", dict(PaletteId="orbit", ArtworkId="orbit"))

    client.start(configure=prepare)
    client.resize(820, 750) if args.english else client.resize(1150, 860)
    client.click("VideoModeItem")
    result["opened"] = playback(client)
    session = read_session(sfile)
    one, two = session["versions"]
    assert session["selectedVersionId"] == one["id"]
    assert state(client, "VideoPromptInput") == "暂存的日落镜头"
    assert state(client, "FirstFramePathText") == "paper-boat.png"
    client.shot(args.out / "before.png")
    actions = client.req("rects")["bounds"]
    result["available"] = [k for k in actions if k in (
        "ReuseVideoVersionButton", "VideoVersionPicker", "EditVideoClipButton", "ContinueVideoClipButton")]
    assert "EditVideoClipButton" in actions and "ContinueVideoClipButton" in actions, (
        "The selected paper boat plays, but cannot be edited or continued from playback", result["available"])

    def current():
        return read_session(sfile)

    def wait_versions(count):
        try:
            wait_until(client, lambda: len(current()["versions"]) == count and
                       "VideoPreview" in client.req("rects")["bounds"], seconds=20)
        except AssertionError as error:
            raise AssertionError((state(client, "VideoJobStatus"), current().get("lastStatus"))) from error
        value = current()
        assert value["selectedVersionId"] == value["versions"][-1]["id"]
        assert value["versions"][:2] == [one, two]
        assert not (sfile.parent / "video-job-runtime.json").exists()
        assert state(client, "VideoPromptInput") == "暂存的日落镜头"
        return value["versions"][-1]

    t0 = time.monotonic()
    client.req("click", "MuteVideoClipButton")
    result["muteFeedback"] = state(client, "VideoJobStatus")
    result["feedbackSeconds"] = round(time.monotonic() - t0, 3)
    muted = wait_versions(3)
    assert muted["edit"]["parentId"] == one["id"] and muted["edit"]["changes"]["mute"]
    assert not muted["edit"]["hasAudio"] and not muted.get("promptId") and not muted.get("request")
    result["muteSeconds"] = round(time.monotonic() - t0, 3)
    result["mutedPlayback"] = playback(client)
    client.shot(args.out / "muted.png")
    for item, name in [(muted, "silent")]:
        p = Path(item["outputPath"])
        assert p.is_file() and sha(p) == item["outputSha256"]
        (args.out / (name + ".mp4")).write_bytes(p.read_bytes())

    client.select("VideoVersionPicker", one["id"])
    wait_until(client, lambda: current()["selectedVersionId"] == one["id"])
    playback(client)
    pause = client.req("video-pause-at", "VideoPreview", "1.25")
    result["paused"] = pause
    assert pause["state"] == "Paused" and abs(pause["seconds"] - 1.25) < .02, pause
    client.click("EditVideoClipButton")
    wait_until(client, lambda: not client.req("dialog-primary-enabled")["enabled"], seconds=12)
    client.req("capture-dialog")
    shutil.copyfile(client.dir / "frame.png", args.out / "edit.png")
    client.req("dialog-choice", "cancel")
    assert len(current()["versions"]) == 3
    assert current()["selectedVersionId"] == one["id"]
    client.click("EditVideoClipButton")
    wait_until(client, lambda: not client.req("dialog-primary-enabled")["enabled"], seconds=12)
    client.click("ClipMarkIn")
    client.set_value("ClipEnd", "1")
    assert not client.req("dialog-primary-enabled")["enabled"]
    client.set_value("ClipEnd", "3.25")
    for edge, value in [("Left", "24"), ("Top", "16"), ("Right", "8"), ("Bottom", "48")]:
        client.set_value("Clip" + edge, value)
    assert client.req("dialog-primary-enabled")["enabled"]
    client.req("capture-dialog")
    shutil.copyfile(client.dir / "frame.png", args.out / "chosen.png")
    t0 = time.monotonic()
    client.req("dialog-choice", "primary")
    edited = wait_versions(4)
    result["editedSeconds"] = round(time.monotonic() - t0, 3)
    assert edited["edit"]["parentId"] == one["id"] and edited["edit"]["hasAudio"]
    assert abs(edited["edit"]["changes"]["startSeconds"] - 1.25) < .001
    p = Path(edited["outputPath"])
    assert sha(p) == edited["outputSha256"]
    (args.out / "edit.mp4").write_bytes(p.read_bytes())
    result["edit"] = edited["edit"]
    info = client.req("playback", "VideoPreview")
    assert info["advanced"] and (info["naturalVideoWidth"], info["naturalVideoHeight"]) == (224, 192), info
    client.shot(args.out / "edited.png")
    result["editPlayback"] = info
    run.put(args.out / "sessions.json", run.get(sfile))

    def continue_at(moment, expected_index, origin, stem):
        seek = client.req("video-pause-at", "VideoPreview", str(moment))
        assert seek["state"] == "Paused" and abs(seek["seconds"] - moment) < .021, seek
        started = time.monotonic()
        client.click("ContinueVideoClipButton")
        wait_until(client, lambda: current().get("draftContinuation", {}).get("frameIndex") == expected_index, seconds=14)
        draft = current()
        frame = draft["draftContinuation"]
        asset = Path(draft["firstFramePath"])
        assert frame["framePath"] == str(asset) and sha(asset) == frame["sha256"]
        assert draft["draftSourceId"] == origin and draft["conditioningMode"] == "first_frame"
        assert not draft.get("lastFramePath") and not draft.get("draftPrompt")
        assert draft["durationSeconds"] == 5 and draft["steps"] == 10 and not draft["randomSeed"]
        assert draft["seed"] == one["request"]["settings"]["seed"]
        assert draft["previousDraft"]["editor"]["text"] == "暂存的日落镜头"
        assert not (sfile.parent / "video-job-runtime.json").exists()
        result[stem] = dict(frame=frame, position=seek, preparedSeconds=round(time.monotonic()-started, 3))
        shutil.copyfile(asset, args.out / (stem + ".png"))
        client.shot(args.out / (stem + "-draft.png"))
        label = state(client, "FirstFramePathText")
        result[stem]["label"] = label
        assert str(moment) in label and str(len(draft["versions"]) if stem == "from-edit" else 1) in label and ".png" not in label, label
        return asset

    from_edit = continue_at(.75, 18, edited["id"], "from-edit")
    client.click("RestoreVideoDraftButton")
    wait_until(client, lambda: state(client, "VideoPromptInput") == "暂存的日落镜头")
    assert not current().get("draftContinuation")
    client.select("VideoVersionPicker", one["id"])
    wait_until(client, lambda: current()["selectedVersionId"] == one["id"])
    playback(client)
    source = continue_at(2.50, 60, one["id"], "from-original")
    assert source != from_edit and len(current()["versions"]) == 4
    instruction = "水彩风格，保持相机固定。橙色纸船沿原方向继续向右缓缓漂行，船尾泛起细小的波纹，蓝色水面轻轻起伏。只有轻微水声，无配乐。"
    client.set_value("VideoPromptInput", instruction)
    normal_close(client)
    session = current()
    assert session["draftPrompt"] == instruction and session["draftContinuation"]["frameIndex"] == 60
    client.start(configure=lambda p: configure(p, args.comfy), preserve_settings=True)
    client.resize(820, 750) if args.english else client.resize(1150, 860)
    client.click("VideoModeItem")
    playback(client)
    assert current()["draftSourceId"] == one["id"] and current()["firstFramePath"] == str(source)
    assert state(client, "VideoPromptInput") == instruction
    client.click("RestoreVideoDraftButton")
    wait_until(client, lambda: state(client, "VideoPromptInput") == "暂存的日落镜头")
    client.click("RestoreVideoDraftButton")
    wait_until(client, lambda: state(client, "VideoPromptInput") == instruction)
    assert current()["draftContinuation"]["sha256"] == sha(source)
    assert all(sha(Path(v["outputPath"])) == v["outputSha256"] for v in current()["versions"])
    result.update(reopened=True, restoredDraft=True, noRenderBeforeConfirmation=True, inputsKept=True)
    client.shot(args.out / "next-ready.png")
    run.put(args.out / "drafts.json", run.get(sfile))
    if args.real:
        generate_next(client, args, result, sfile, source, instruction, one)
    else:
        normal_close(client)


def generate_next(client, args, result, sfile, source, instruction, original):
    import socket
    import urllib.request
    from first_question import close_test_server
    from video_versions_real import LOCAL, submit

    def idle():
        with urllib.request.urlopen(LOCAL + "queue", timeout=8) as response:
            q = json.load(response)
        return not q["queue_running"] and not q["queue_pending"]

    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", 8188)) == 0:
            raise RuntimeError("Existing video service. Leave the other client undisturbed.")
    prior = read_session(sfile)["versions"]
    result.update(takes=[], realLocalModel=True, source=str(source), sourceHash=sha(source))
    try:
        new = submit(client, sfile, args.comfy, source, args.out, result, len(prior), instruction, 2700)
        origin = new["request"]["origin"]
        assert origin["parentId"] == original["id"]
        assert origin["continuation"] == result["from-original"]["frame"]
        assert new["request"]["media"]["firstFramePath"] == str(source)
        assert new["request"]["settings"] == original["request"]["settings"]
        assert all(sha(Path(v["outputPath"])) == v["outputSha256"] for v in prior)
        assert len({v["id"] for v in prior + [new]}) == len(prior) + 1
        assert not any(v.get("promptId") == new["promptId"] for v in prior)
        assert idle(), "Another task joined the queue. Leave the server running."
        close_test_server(client)
        assert run.proc.GetExitCodeProcess(client.process) == 0
        result["closedOwnService"] = True
        client.stop()
    except Exception:
        if sfile.exists():
            shutil.copyfile(sfile, args.out / "failed-run-sessions.json")
        if client.process and not (sfile.parent / "video-job-runtime.json").exists() and result.get("takes"):
            try:
                if idle():
                    close_test_server(client)
                    result["closedOwnService"] = True
            except Exception as cleanup:
                result["serviceNote"] = str(cleanup)
        raise
    client.start(configure=lambda p: configure(p, args.comfy), preserve_settings=True)
    client.resize(1150, 860)
    client.click("VideoModeItem")
    wait_until(client, lambda: "VideoVersionPicker" in client.req("rects")["bounds"], seconds=20)
    session = read_session(sfile)
    assert session["selectedVersionId"] == new["id"] and session["versions"] == prior + [new]
    result["afterRestart"] = {"next": playback(client)}
    for item, name in [(original, "original"), (new, "nextAgain")]:
        client.select("VideoVersionPicker", item["id"])
        wait_until(client, lambda: read_session(sfile)["selectedVersionId"] == item["id"])
        result["afterRestart"][name] = playback(client)
        assert state(client, "VideoPromptInput") == instruction
    result["label"] = state(client, "VideoResultDetailText")
    assert "2.5" in result["label"] and "1" in result["label"]
    client.shot(args.out / "reopened.png")
    normal_close(client)
    shutil.copyfile(sfile, args.out / "video-sessions.json")
    result["reopenedFive"] = True


def check_guards(client, args, result):
    """Switch or cancel mid-operation, then replace one derived PNG under a private root."""
    sfile = client.dir / "local-chat/data/video-sessions.json"
    folder = sfile.parent / "video-clips"
    runtime = sfile.parent / "video-job-runtime.json"
    result["guards"] = marks = {}
    client.start(configure=lambda root: paper(root, args.clips, args.comfy))
    client.resize(1150, 860)
    client.click("VideoModeItem")
    playback(client)
    versions = read_session(sfile)["versions"]
    one, two = versions

    def settled(selected):
        wait_until(client, lambda: "ContinueVideoClipButton" in client.req("rects")["bounds"] and
                   "CancelVideoClipButton" not in client.req("rects")["bounds"], seconds=15)
        session = read_session(sfile)
        assert session["selectedVersionId"] == selected["id"] and session["versions"] == versions
        assert state(client, "VideoPromptInput") == "暂存的日落镜头" and not session.get("draftContinuation")
        assert not list(folder.glob("*")) and not runtime.exists()

    client.req("click", "MuteVideoClipButton")
    assert "CancelVideoClipButton" in client.req("rects")["bounds"]
    client.req("click", "CancelVideoClipButton")
    settled(one)
    marks["cancelled"] = state(client, "VideoJobStatus")
    assert "已取消" in marks["cancelled"]
    client.req("video-pause-at", "VideoPreview", "2.5")
    client.req("click", "ContinueVideoClipButton")
    assert "CancelVideoClipButton" in client.req("rects")["bounds"]
    client.select("VideoVersionPicker", two["id"])
    settled(two)
    playback(client)
    marks["changedSelection"] = state(client, "VideoJobStatus")
    client.req("video-pause-at", "VideoPreview", "1.5")
    client.click("ContinueVideoClipButton")
    wait_until(client, lambda: read_session(sfile).get("draftContinuation", {}).get("frameIndex") == 36, seconds=14)
    session = read_session(sfile)
    assert session["draftSourceId"] == two["id"]
    frame = session["draftContinuation"]
    image = Path(frame["framePath"])
    assert image.resolve().parent == folder.resolve() and sha(image) == frame["sha256"]
    marks["secondTake"] = state(client, "FirstFramePathText")
    assert "2" in marks["secondTake"] and "1.5" in marks["secondTake"]
    client.set_value("VideoPromptInput", "纸船向左漂出画面。")
    normal_close(client)

    # Only change a generated PNG owned by this temporary test. Reopen with the
    # inert profile (fresh loopback ports, no model runtime) before trying to submit.
    from PIL import Image
    original = image.read_bytes()
    Image.new("RGB", (256, 256), "blue").save(image)
    assert sha(image) != frame["sha256"]
    client.start(preserve_settings=True)
    client.resize(1150, 860)
    client.click("VideoModeItem")
    playback(client)
    assert state(client, "VideoPromptInput") == "纸船向左漂出画面。"
    client.click("StartVideoButton")
    marks["replaced"] = state(client, "VideoJobStatus")
    assert "内容已变" in marks["replaced"], marks["replaced"]
    assert not runtime.exists() and read_session(sfile)["versions"] == versions
    assert read_session(sfile)["draftContinuation"] == frame
    client.shot(args.out / "replacement.png")
    client.click("RestoreVideoDraftButton")
    wait_until(client, lambda: state(client, "VideoPromptInput") == "暂存的日落镜头")
    assert state(client, "FirstFramePathText") == "paper-boat.png"
    assert not read_session(sfile).get("draftContinuation")
    normal_close(client)
    image.write_bytes(original)
    assert sha(image) == frame["sha256"]
    assert all(sha(Path(v["outputPath"])) == v["outputSha256"] for v in versions)
    marks.update(restoreOrdinary=True, noSubmission=True, noStaleOutput=True, versionsUnchanged=True)


def main(args):
    args.out.mkdir(parents=True, exist_ok=False)
    result = dict(app=str(args.exe), ui=sha(args.exe.with_suffix(".dll")),
                  core=sha(args.exe.parent / "QwenLocalChat.Core.dll"))
    name = "LocalClip-" + uuid.uuid4().hex[:12]
    desk = win32service.CreateDesktop(name, 0, win32con.MAXIMUM_ALLOWED, None)
    try:
        with tempfile.TemporaryDirectory(prefix="clip-check-", ignore_cleanup_errors=True) as tmp:
            client = run.Client(args.exe, Path(tmp), False, desktop=(name, desk))
            try:
                if args.guards:
                    check_guards(client, args, result)
                else:
                    exercise(client, args, result)
            finally:
                client.stop()
        result["status"] = "PASS"
    except Exception as exc:
        result.update(status="FAIL", error=str(exc), trace=traceback.format_exc())
        raise
    finally:
        desk.CloseDesktop()
        run.put(args.out / "receipt.json", result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for key in ("exe", "out", "clips", "comfy"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--english", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--guards", action="store_true", help="Cancel, switch versions, and change a temporary frame.")
    mode.add_argument("--real", action="store_true", help="Actually generate one new shortest 5-second H3 shot.")
    main(parser.parse_args())
