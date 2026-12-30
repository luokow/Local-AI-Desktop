"""Exercise local edits and pick up a shot through the native video workspace."""
import argparse
import hashlib
import json
import shutil
import subprocess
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
    client.edit_video_draft()
    session = read_session(sfile)
    one, two = session["versions"]
    assert session["selectedVersionId"] == one["id"]
    assert state(client, "VideoPromptInput") == "暂存的日落镜头"
    assert state(client, "FirstFramePathText") == "paper-boat.png"
    client.shot(args.out / "before.png")
    client.expose_clip_action("MuteVideoClipButton")
    actions = client.req("interactive-rects")["bounds"]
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
    client.click_clip_action("EditVideoClipButton")
    wait_until(client, lambda: not client.req("dialog-primary-enabled")["enabled"], seconds=12)
    client.req("capture-dialog")
    shutil.copyfile(client.dir / "frame.png", args.out / "edit.png")
    client.req("dialog-choice", "cancel")
    assert len(current()["versions"]) == 3
    assert current()["selectedVersionId"] == one["id"]
    client.click_clip_action("EditVideoClipButton")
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
        client.expose_clip_action("ContinueVideoClipButton")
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
    client.click_clip_action("RestoreVideoDraftButton")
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
    client.edit_video_draft()
    assert current()["draftSourceId"] == one["id"] and current()["firstFramePath"] == str(source)
    assert state(client, "VideoPromptInput") == instruction
    client.click_clip_action("RestoreVideoDraftButton")
    wait_until(client, lambda: state(client, "VideoPromptInput") == "暂存的日落镜头")
    client.click_clip_action("RestoreVideoDraftButton")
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
    client.edit_video_draft()
    for item, name in [(original, "original"), (new, "nextAgain")]:
        client.select("VideoVersionPicker", item["id"])
        wait_until(client, lambda: read_session(sfile)["selectedVersionId"] == item["id"])
        result["afterRestart"][name] = playback(client)
        assert state(client, "VideoPromptInput") == instruction
    result["label"] = client.clip_metadata()[1]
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
    client.edit_video_draft()
    versions = read_session(sfile)["versions"]
    one, two = versions

    def settled(selected):
        wait_until(client, lambda: {"ContinueVideoClipButton", "ClipMenuButton"}.intersection(client.req("rects")["bounds"]) and
                   "CancelVideoClipButton" not in client.req("rects")["bounds"], seconds=15)
        session = read_session(sfile)
        assert session["selectedVersionId"] == selected["id"] and session["versions"] == versions
        assert state(client, "VideoPromptInput") == "暂存的日落镜头" and not session.get("draftContinuation")
        assert not list(folder.glob("*")) and not runtime.exists()

    client.expose_clip_action("MuteVideoClipButton")
    client.req("click", "MuteVideoClipButton")
    assert "CancelVideoClipButton" in client.req("rects")["bounds"]
    client.req("click", "CancelVideoClipButton")
    settled(one)
    marks["cancelled"] = state(client, "VideoJobStatus")
    assert "已取消" in marks["cancelled"]
    client.req("video-pause-at", "VideoPreview", "2.5")
    client.expose_clip_action("ContinueVideoClipButton")
    client.req("click", "ContinueVideoClipButton")
    assert "CancelVideoClipButton" in client.req("rects")["bounds"]
    client.select("VideoVersionPicker", two["id"])
    settled(two)
    playback(client)
    marks["changedSelection"] = state(client, "VideoJobStatus")
    client.req("video-pause-at", "VideoPreview", "1.5")
    client.click_clip_action("ContinueVideoClipButton")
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
    client.edit_video_draft()
    assert state(client, "VideoPromptInput") == "纸船向左漂出画面。"
    client.click("StartVideoButton")
    marks["replaced"] = state(client, "VideoJobStatus")
    assert "内容已变" in marks["replaced"], marks["replaced"]
    assert not runtime.exists() and read_session(sfile)["versions"] == versions
    assert read_session(sfile)["draftContinuation"] == frame
    client.shot(args.out / "replacement.png")
    client.click_clip_action("RestoreVideoDraftButton")
    wait_until(client, lambda: state(client, "VideoPromptInput") == "暂存的日落镜头")
    assert state(client, "FirstFramePathText") == "paper-boat.png"
    assert not read_session(sfile).get("draftContinuation")
    normal_close(client)
    image.write_bytes(original)
    assert sha(image) == frame["sha256"]
    assert all(sha(Path(v["outputPath"])) == v["outputSha256"] for v in versions)
    marks.update(restoreOrdinary=True, noSubmission=True, noStaleOutput=True, versionsUnchanged=True)


def check_returned_draft(session, expected):
    keys = ("draftPrompt", "extraSound", "firstFramePath", "conditioningMode", "seed", "steps",
            "randomSeed", "draftSourceId", "draftContinuation")
    changed = [key for key in keys if session.get(key) != expected.get(key)]
    assert not changed, f"Wrong draft restored: {changed}"


def repeat_frame_at(paused, times):
    """Match the actual paused position with the decoded frame timestamps."""
    assert paused["state"] == "Paused" and 0 <= paused["seconds"] < paused["duration"], paused
    # The Windows playback clock reports 100 ns ticks. Account for rounding
    # to the nearest tick at an exact presentation boundary.
    index = max(i for i, t in enumerate(times) if t <= paused["seconds"] + 0.00000005)
    return index, times[index]


def read_unplayed_preview(client, times, *, require_zero=True):
    # The relocation check plays 650 ms and seeks back. A paused seek can settle
    # on a later frame, so observe this silent fixture at its original position.
    def ready():
        row = client.req("video-position", "VideoPreview")
        if (row["state"] == "Paused" and row["duration"] > 0
                and (row["width"], row["height"]) == (640, 360)):
            return row

    paused = wait_until(client, ready, seconds=15)
    if require_zero:
        assert repeat_frame_at(paused, times)[0] == 0, paused
    return paused


def offline_processor(processor, source):
    """Expose the existing local codecs to a private, inert video workspace."""
    env = processor / ".venv"
    # Only expose the worker interpreter and its codecs. Keep the fixture's private
    # ports and startup_model=none. This root has no server entry point.
    (env / "Scripts").mkdir(parents=True)
    (env / "Lib/site-packages").mkdir(parents=True)
    (processor / "output").mkdir()
    for name in ("Scripts/python.exe", "pyvenv.cfg"):
        shutil.copyfile(source / name, env / name)
    (env / "Lib/site-packages/runtime.pth").write_text(str(source / "Lib/site-packages") + "\n", encoding="utf-8")

    def offline(home):
        config = home / "runtime/video-model-profiles.json"
        profiles = run.get(config)
        for profile in profiles["profiles"]:
            assert profile["Service"]["port"] != 8188 and not (processor / "main.py").exists()
            profile["Service"].update(comfyUiRoot=str(processor), outputDirectory=str(processor / "output"))
        run.put(config, profiles)
        assert run.get(home / "local-chat/data/settings.json")["startup_model"] == "none"

    return offline


def check_repeat(client, args, result):
    """Use private drafts for either repeated takes or the paired playback clock check."""
    from PIL import Image
    from video_versions import prepare, MEDIA_FIXTURE

    frame_origin = getattr(args, "frame_origin", None)
    drift = getattr(args, "frame_drift", False)
    frame_clock = getattr(args, "frame_clock", False) or bool(frame_origin) or drift
    sfile = client.dir / "local-chat/data/video-sessions.json"
    if client.history or sfile.exists():
        raise ValueError("Use a fresh private root without automatic history reseeding on restart")
    processor = client.dir / "processor"
    source = args.comfy.resolve() / ".venv"
    preview = client.dir / "repeat-preview.mp4"
    fixture = json.loads(subprocess.check_output(
        [str(source / "Scripts/python.exe"), "-I", "-B", str(run.HERE / "video_clip_media.py"),
         "--frame-clock" if frame_clock else "--repeat-copy", str(preview)],
        timeout=10, creationflags=subprocess.CREATE_NO_WINDOW))
    times = fixture.pop("times")
    assert fixture["source"] == sha(MEDIA_FIXTURE) and fixture["copy"] == sha(preview)
    assert len(times) > 1 and all(a < b for a, b in zip(times, times[1:]))
    result.update(previews=[], captures={}, frameTimes=times, previewFixture=fixture)
    offline = offline_processor(processor, source)

    def seed(home):
        offline(home)
        shutil.copyfile(run.HERE / "fixtures/history/video-sessions.json", sfile)
        (sfile.parent / "ui-language.txt").write_text("en-US" if args.english else "zh-CN", encoding="utf-8")
        prepare(home, media=MEDIA_FIXTURE if frame_clock else preview)
        doc = run.get(sfile)
        owner, other = (next(s for s in doc["sessions"] if s["id"] == key)
                        for key in ("video-history", "video-same-title"))
        owner.update(lastError=None, lastStatus=None, lastPrompt=None)
        if frame_clock:
            # Open B unmodified. A is the same 48 pictures with a zero-based Windows clock.
            control = next(v for v in owner["versions"] if v["id"] == "a")
            shutil.copyfile(preview, control["outputPath"])
            control["outputSha256"] = sha(Path(control["outputPath"]))
            assert {v["id"]: v["outputSha256"] for v in owner["versions"]} == {
                "a": fixture["copy"], "b": fixture["source"]}
        assert owner["title"] == other["title"]
        for item, name, asset, number in ((owner, "甲", "BrandApricot.png", 797), (other, "乙", "BrandCoast.png", 798)):
            path = home / (name + ".png")
            shutil.copyfile(run.HERE.parents[1] / "src/QwenLocalChat.WinUI/Assets" / asset, path)
            item.update(draftPrompt="手写" + name, extraSound=name + "的声音", firstFramePath=str(path),
                        conditioningMode="first_frame", seed=number, steps=14, randomSeed=False)
        if frame_origin:
            from video_frame_origin import seed_film
            seed_film(home, owner, frame_origin)
        doc.update(activeId=owner["id"], sessions=[owner, other])
        run.put(sfile, doc)
        run.put(args.out / "start.json", doc)

    def bounds():
        return client.req("interactive-rects")["bounds"]

    def enter():
        wait_until(client, lambda: client.req("workspace-ready")["loaded"], seconds=15)
        client.resize(1150, 860)
        if not {"VideoPreview", "VideoPromptInput", "VideoEditDraft"}.intersection(bounds()):
            client.click("VideoModeItem")
        wait_until(client, lambda: "VideoPreview" in bounds(), seconds=15)
        result["previews"].append(read_unplayed_preview(client, times, require_zero=not frame_clock))
        if "VideoEditDraft" in bounds():
            client.click("VideoEditDraft")
        wait_until(client, lambda: "VideoPromptInput" in bounds())
        assert client.req("selected", "VideoSessionPicker")["id"] == original["id"]
        assert client.req("selected", "VideoVersionPicker")["id"] == "b"

    def save_stage(name, take="b"):
        doc = run.get(sfile)
        run.put(args.out / (name + ".json"), doc)
        assert doc["activeId"] == original["id"] and len(doc["sessions"]) == 2
        left, right = (next(s for s in doc["sessions"] if s["id"] == row["id"]) for row in (original, sibling))
        check_returned_draft(right, sibling)
        expected_path = original["lastOutputPath"] if take == "b" else next(path for key, path, _ in versions if key == take)
        assert left["selectedVersionId"] == take and left["lastOutputPath"] == expected_path
        assert [(v["id"], v["outputPath"], v["outputSha256"]) for v in left["versions"]] == versions
        assert all(sha(Path(path)) == digest for path, digest in inputs.items())
        assert not (sfile.parent / "video-job-runtime.json").exists()
        return left

    def action(key):
        client.click_clip_action(key)

    def capture_frame(name, row):
        # Keep the actual evidence even if the wrong image was saved or the UI timed out.
        doc = run.get(sfile)
        run.put(args.out / (name + ".json"), doc)
        current = next(s for s in doc["sessions"] if s["id"] == original["id"])
        frame = current.get("draftContinuation")
        row["actual"] = frame
        if not frame:
            return
        path = Path(frame["framePath"])
        if path.is_file() and path.resolve().parent == (sfile.parent / "video-clips").resolve():
            copy = args.out / (name + ".png")
            shutil.copyfile(path, copy)
            row.update(png=copy.name, sha256=sha(copy))
            with Image.open(copy) as image:
                row.update(rgb=hashlib.sha256(image.convert("RGB").tobytes()).hexdigest(),
                           size=list(image.size))

    def extract(name, prior=None, *, target=None, take="b", follow_native=False):
        paused = client.req("video-position", "VideoPreview")
        if target is None:
            index, seconds = repeat_frame_at(paused, times)
            result["captures"][name] = dict(index=index, seconds=seconds, player=paused)
            assert index == result["captures"]["first"]["index"] == 0, result["captures"]
        else:
            row = result["captures"][name] = dict(take=take, player=paused, expectedIndex=target,
                expectedSeconds=times[target], expectedRgb=fixture["referenceRgb"][str(target)],
                timeline=float(state(client, "VideoPreviewTimeline")))
        try:
            action("ContinueVideoClipButton")
            # The frame number alone is already correct before the second click.
            wait_until(client, lambda: (read_session(sfile).get("draftContinuation") or {}).get("framePath")
                       not in (None, prior) and client.info("StartVideoButton")["enabled"], seconds=20)
        finally:
            if target is not None:
                capture_frame(name, row)
        current = save_stage(name, take)
        frame = current["draftContinuation"]
        path = Path(frame["framePath"])
        assert path.resolve().parent == (sfile.parent / "video-clips").resolve()
        assert frame["sha256"] == sha(path)
        assert current["firstFramePath"] == str(path) and current["draftSourceId"] == take
        assert current["draftPrompt"] == state(client, "VideoPromptInput") == "" and not current["extraSound"]
        assert current["seed"] == (81 if take == "b" else 37) and current["conditioningMode"] == "first_frame"
        label = client.info("FirstFramePathText")
        if target is None:
            assert (frame["frameIndex"], frame["frameSeconds"]) == (index, seconds), frame
            with Image.open(path) as image:
                assert hashlib.sha256(image.convert("RGB").tobytes()).hexdigest() == fixture["firstRgb"]
            assert label["tooltip"] == str(path) and "2" in label["text"] and "0" in label["text"], label
            shutil.copyfile(path, args.out / (name + ".png"))
        else:
            assert frame == row["actual"] and frame["sha256"] == row["sha256"]
            row["label"] = label["text"]
            row["frameMatches"] = (frame["frameIndex"], frame["frameSeconds"]) == (target, times[target])
            row["pixelsMatch"] = row["size"] == [640, 360] and row["rgb"] == row["expectedRgb"]
            stamp = f"{times[target]:.3f}".rstrip("0").rstrip(".")
            number = 2 if take == "b" else 1
            expected_label = f"Version {number} · {stamp} s" if args.english else f"第 {number} 版 · {stamp} 秒"
            row["labelMatches"] = label["tooltip"] == str(path) and label["text"].replace(",", ".") == expected_label
            row["timelineMatches"] = abs(row["timeline"] - (paused["seconds"] if follow_native else times[target])) < .001
            row["matched"] = (paused["state"] == "Paused" and row["timelineMatches"] and row["frameMatches"]
                              and row["pixelsMatch"] and row["labelMatches"])
        return frame

    def swap(name, expected, take="b"):
        before = read_session(sfile)["firstFramePath"]
        action("RestoreVideoDraftButton")
        wait_until(client, lambda: read_session(sfile)["firstFramePath"] != before)
        check_returned_draft(save_stage(name, take), expected)
        assert state(client, "VideoPromptInput") == expected["draftPrompt"]
        if expected is original:
            assert state(client, "FirstFramePathText") == "甲.png"

    def seek(name, seconds):
        # Drive the actual WinUI slider and its ValueChanged handler. Writing the
        # native player position directly would bypass the paused-frame overlay.
        key = "VideoPreviewTimeline"
        wait_until(client, lambda: key in bounds())
        entry = result["seeks"][name] = dict(route="Slider.ValueChanged", requested=seconds,
            before=client.req("video-position", "VideoPreview"), sliderBefore=state(client, key))
        assert float(entry["sliderBefore"]) != seconds, entry
        client.set_value(key, str(seconds))

        def settled():
            entry["player"] = client.req("video-position", "VideoPreview")
            entry["overlay"] = "ShotPauseFrame" in client.req("rects")["bounds"]
            return entry["overlay"] and entry["player"]["state"] == "Paused"

        wait_until(client, settled, seconds=15)
        entry["sliderAfter"] = state(client, key)

    def displace(name, target):
        # Only the private player is moved here. The user's visible selection
        # went through Slider.ValueChanged. Verify that the same image is visible
        # on both sides of the fault before interpreting a saved frame.
        from PIL import ImageChops, ImageOps, ImageStat

        def overlay(suffix):
            assert "ShotPauseFrame" in client.req("rects")["bounds"]
            client.req("capture-element", "ShotPauseFrame")
            path = args.out / (name + "-" + suffix + ".png")
            shutil.copyfile(client.dir / "frame.png", path)
            with Image.open(path) as surface:
                return surface.convert("RGB")

        entry = result["seeks"][name]
        before = overlay("before")
        other = 30 - target
        entry["injected"] = client.req("video-pause-at", "VideoPreview", str(times[other]))
        after = overlay("after")
        entry["raw"] = client.req("video-position", "VideoPreview")
        assert repeat_frame_at(entry["raw"], times)[0] == other, entry
        assert before.size == after.size and not ImageChops.difference(before, after).getbbox()
        errors = entry["visibleMeanErrors"] = {}
        for index, source in ((0, "original-initial"), (30, "original-inside")):
            with Image.open(args.out / (source + ".png")) as sample:
                reference = ImageOps.pad(sample.convert("RGB"), after.size)
                errors[index] = sum(ImageStat.Stat(ImageChops.difference(reference, after)).mean) / 3
        assert errors[target] < errors[other] and errors[target] < 6, entry

    def resume_clock():
        def clock():
            return client.req("video-position", "VideoPreview")

        client.click("VideoPlayPauseButton")
        wait_until(client, lambda: (row := clock())["state"] == "Playing" and row["seconds"] >= .45)
        client.click("VideoPlayPauseButton")
        wait_until(client, lambda: (row := clock())["state"] == "Paused"
                   and abs(float(state(client, "VideoPreviewTimeline")) - row["seconds"]) < .001)
        assert "ShotPauseFrame" not in client.req("rects")["bounds"]
        index, _ = repeat_frame_at(clock(), times)
        assert index > 2
        extract("played", target=index, follow_native=True)
        swap("played-restored", original)
        # Switching to a zero-based copy must not carry the old nonzero selection.
        if float(state(client, "VideoPreviewTimeline")) == times[30]:
            seek("leave-played", times[12])
        seek("before-switch", times[30])

    def check_preview_text():
        # Type before seeking. Only the relative request follows the playhead.
        result.update(plans={}, commands={})
        seek("plan-start", .5)
        for key, prompt, start, inside, back in (
                ("here", "从这里接拍", "从 0.5 秒取帧", "从 1.25 秒取帧", "从 0 秒取帧"),
                ("fixed", "从 1 秒接拍", *("从 1 秒取帧",) * 3),
                ("end", "下一幕，小船靠岸", *("用最后一帧",) * 3)):
            client.set_value("VideoPromptInput", prompt)
            wait_until(client, lambda: start in (client.req("video-plan")["preview"] or ""))
            for step, seconds, text in (("start", None, start), ("inside", 1.25, inside), ("back", 0, back)):
                name = key + "-" + step
                if seconds is not None:
                    seek(name, seconds)
                info = client.req("video-plan")
                result["plans"][name] = dict(expected=text, shown=info["preview"], action=info["primary"],
                                             matched=text in (info["preview"] or "") and info["primary"] == "准备接拍")
                assert state(client, "VideoPromptInput") == prompt
            if key == "here":
                displace("here-back", 0)
            # Stop at the prepared draft. Never click a generation action.
            plan = client.req("video-plan")
            assert plan["primary"] == "准备接拍" and state(client, "VideoPromptInput") == prompt
            i = {"here": 0, "fixed": 24, "end": len(times) - 1}[key]
            name = "submitted-" + key
            row = result["commands"][key] = dict(preview=plan["preview"], prompt=prompt,
                                                player=client.req("video-position", "VideoPreview"),
                                                expectedIndex=i, expectedSeconds=times[i])
            try:
                client.click("StartVideoButton")
                wait_until(client, lambda: read_session(sfile).get("draftContinuation")
                           and client.info("StartVideoButton")["enabled"], seconds=20)
            finally:
                capture_frame(name, row)
            current = save_stage(name, "a")
            frame = row["actual"]
            assert frame == current["draftContinuation"] and sha(Path(frame["framePath"])) == frame["sha256"] == row["sha256"]
            assert current["firstFramePath"] == frame["framePath"] and current["draftSourceId"] == "a"
            assert current["seed"] == 37 and current["conditioningMode"] == "first_frame"
            if key == "end":
                assert "小船靠岸" in current["draftPrompt"]
            assert current["draftPrompt"] == state(client, "VideoPromptInput")
            row["matched"] = (back in plan["preview"] and row["size"] == [640, 360]
                              and (frame["frameIndex"], frame["frameSeconds"]) == (i, times[i])
                              and row["rgb"] == fixture["referenceRgb"][str(i)])
            swap(name + "-restored", original, "a")

    def check_clock():
        result.update(frameClock=True, frameDrift=drift, seeks={}, mediaProbeSha256=sha(run.HERE / "video_clip_media.py"))
        for take, kind in (("b", "original"), ("a", "repacked")):
            if take == "a":
                client.select("VideoVersionPicker", take)
                wait_until(client, lambda: read_session(sfile)["selectedVersionId"] == take)
                result["previews"].append(read_unplayed_preview(client, times, require_zero=False))
            for step, target in (("initial", 0), ("inside", 30), ("back", 0)):
                name = kind + "-" + step
                check_returned_draft(save_stage(name + "-before", take), original)
                if step != "initial":
                    if drift and take == "a" and step == "back":
                        seek("between-injections", times[12])
                    seek(name, times[target])
                    if drift and take == "a":
                        displace(name, target)
                extract(name, target=target, take=take)
                # Restore before changing the frame. A different frame is a distinct draft.
                swap(name + "-restored", original, take)
            if drift and take == "b":
                resume_clock()
        if drift:
            check_preview_text()
        client.select("VideoVersionPicker", "b")
        wait_until(client, lambda: read_session(sfile)["selectedVersionId"] == "b")
        normal_close(client)
        check_returned_draft(save_stage("final"), original)
        result["mismatches"] = [name for group in (result["captures"], result.get("plans", {}), result.get("commands", {}))
                                for name, row in group.items() if not row["matched"]]
        assert not result["mismatches"], result["mismatches"]

    client.start(configure=seed)
    original, sibling = run.get(args.out / "start.json")["sessions"]
    versions = [(v["id"], v["outputPath"], v["outputSha256"]) for v in original["versions"]]
    inputs = {path: digest for _, path, digest in versions}
    inputs.update({row["firstFramePath"]: sha(Path(row["firstFramePath"])) for row in (original, sibling)})
    result.update(inputs=inputs, repeat=not frame_clock, probeSha256=sha(Path(__file__)), hookSha256=sha(run.HOOK))
    enter()
    check_returned_draft(save_stage("opened"), original)
    if frame_origin:
        from video_frame_origin import verify
        return verify(client, args, result, offline, enter, action, save_stage)
    if frame_clock:
        return check_clock()
    first = extract("first")
    second = extract("second", first["framePath"])
    assert first["sha256"] == second["sha256"]
    normal_close(client)
    saved = save_stage("closed")
    assert saved["draftContinuation"] == second
    client.start(configure=offline, preserve_settings=True)
    enter()
    check_returned_draft(save_stage("reopened"), saved)
    swap("restored", original)
    swap("swapped-back", saved)
    third = extract("third", second["framePath"])
    assert third["sha256"] == first["sha256"]
    swap("restored-again", original)
    normal_close(client)
    check_returned_draft(save_stage("final"), original)
    for name in ("first", "second", "closed", "reopened", "third"):
        prior = read_session(args.out / (name + ".json"))["previousDraft"]
        assert (prior["editor"]["text"], prior["editor"]["extras"]["sound"], prior["media"]["firstFramePath"],
                prior["parameters"]["seed"]) == ("手写甲", "甲的声音", original["firstFramePath"], 797), name


def main(args):
    args.out.mkdir(parents=True, exist_ok=False)
    result = dict(app=str(args.exe), ui=sha(args.exe.with_suffix(".dll")),
                  core=sha(args.exe.parent / "QwenLocalChat.Core.dll"))
    name = "LocalClip-" + uuid.uuid4().hex[:12]
    desk = win32service.CreateDesktop(name, 0, win32con.MAXIMUM_ALLOWED, None)
    try:
        offline = args.repeat or args.frame_clock or getattr(args, "frame_origin", None)
        with tempfile.TemporaryDirectory(prefix="clip-check-", dir=args.out.resolve() if offline else None,
                                         ignore_cleanup_errors=True) as tmp:
            client = run.Client(args.exe, Path(tmp), False, desktop=(name, desk))
            try:
                if offline:
                    check_repeat(client, args, result)
                elif args.guards:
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
    for key in ("exe", "out", "comfy"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--clips", type=Path)
    parser.add_argument("--english", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--repeat", action="store_true", help="Repeat the same frame using the bundled offline preview.")
    mode.add_argument("--frame-clock", action="store_true", help="Check original and zero-based MP4 takes at frames 0, 30, 0.")
    mode.add_argument("--frame-drift", action="store_true", help="Separate the paused selection from the private player clock.")
    mode.add_argument("--frame-origin", choices=["opening", "ending", "reuse"],
                      help="Check an extracted frame and a manual pick when starting a new story offline (Chinese UI).")
    mode.add_argument("--guards", action="store_true", help="Cancel, switch versions, and change a temporary frame.")
    mode.add_argument("--real", action="store_true", help="Actually generate one new shortest 5-second H3 shot.")
    options = parser.parse_args()
    if options.frame_drift:
        options.frame_clock = True
        if options.english:
            parser.error("--frame-drift expects a Chinese UI")
    if options.frame_origin and options.english:
        parser.error("--frame-origin expects a Chinese UI")
    if not (options.repeat or options.frame_clock or options.frame_origin) and options.clips is None:
        parser.error("--clips is required outside the offline preview tests")
    main(options)
