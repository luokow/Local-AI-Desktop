"""Real local H3. Generate a first-frame clip, reuse it, change one direction, then reopen both."""
import argparse
import json
import shutil
import socket
import tempfile
import time
import traceback
import urllib.request
import uuid
from pathlib import Path

import win32con
import win32service

import run
from first_question import close_test_server
from footer_actions import wait_until
from video_real_e2e import (configure_real_profile, digest, read_history_seed, read_mp4_prompt_metadata,
                            read_running_prompt_id, read_session, verify_first_frame_metadata, wait_for_selection)
from video_relocation import drive_native_file_picker
from window_layout import normal_close

A = "水彩风格，橙色纸船在清澈的蓝色水面上缓缓向右漂，镜头固定，不要推进，只有轻微水声，无配乐。"
B = A.replace("向右漂", "向左漂")
LOCAL = "http://127.0.0.1:8188/"


def show(message):
    print(time.strftime("%H:%M:%S"), message, flush=True)


def state(client, key):
    return client.req("value", key).get("value") or ""


def playback(client):
    wait_until(client, lambda: "VideoPreview" in client.req("rects")["bounds"], seconds=20)
    for _ in range(8):
        info = client.req("playback", "VideoPreview")
        advance = info.get("positionAfterMilliseconds", 0) - info.get("positionBeforeMilliseconds", 0)
        if info.get("advanced") and advance > 100 and info["naturalVideoWidth"] == info["naturalVideoHeight"] == 256:
            return info
        time.sleep(.35)
    raise AssertionError(f"Player did not advance: {info}")


def configure(home, comfy):
    configure_real_profile(home, comfy)
    run.put(home / "local-chat/data/appearance.json", dict(PaletteId="folio", ArtworkId="folio"))


def submit(client, session_file, comfy, source, out, receipt, index, prompt, timeout):
    prefix = out / ("A" if index == 0 else "B")
    runtime = session_file.parent / "video-job-runtime.json"
    assert not runtime.is_file(), "A review or edit started the model without confirmation"
    initial = client.req("video-plan")
    assert "5" in initial["preview"] and prompt in initial["assembled"], initial
    client.click("VideoShotPreviewButton")
    client.click("ExpandedShotDetailButton")
    plan = client.req("video-plan")
    assert not plan["warning"] and plan["actual"] == initial["assembled"], plan
    assert "The camera pushes in" not in plan["actual"] and "live-action" not in plan["actual"]
    client.shot(prefix.with_suffix(".review.png"))
    client.click("ExpandedEditorCloseButton")
    client.shot(prefix.with_suffix(".before.png"))
    entry = dict(index=index + 1, words=prompt, reviewed=plan["actual"], clickedAt=time.time())
    receipt["takes"].append(entry)
    show(f"Click generate for {index+1}")
    client.click("StartVideoButton")
    entry["feedback"] = state(client, "VideoJobStatus")
    entry["responsiveSeconds"] = round(time.time() - entry["clickedAt"], 3)
    show(f"Responsive in {entry['responsiveSeconds']}s: {entry['feedback']}")
    run.put(out / "progress.json", receipt)
    last_tick = time.monotonic()
    deadline = time.monotonic() + timeout
    job_id = None
    while time.monotonic() < deadline:
        client.ensure_running()
        if not job_id:
            job_id = read_running_prompt_id(runtime)
            if job_id:
                entry.update(jobId=job_id, acceptedSeconds=round(time.time() - entry["clickedAt"], 2))
                show(f"Accepted after {entry['acceptedSeconds']}s: {job_id}")
                run.put(out / "progress.json", receipt)
                shutil.copyfile(runtime, prefix.with_suffix(".running.json"))
        if session_file.is_file():
            current = read_session(session_file)
            if len(current.get("versions", [])) == index + 1:
                break
            if not runtime.exists() and time.time() - entry["clickedAt"] > 4 and current.get("lastError"):
                raise AssertionError(current["lastError"])
        if time.monotonic() - last_tick >= 45:
            last_tick = time.monotonic()
            show(f"{round(time.time()-entry['clickedAt'])}s: {state(client, 'VideoJobStatus')}")
        time.sleep(.8)
    else:
        raise TimeoutError("No new version by the end of the test window")
    entry["readySeconds"] = round(time.time() - entry["clickedAt"], 2)
    wait_until(client, lambda: not runtime.exists(), seconds=30)
    current = read_session(session_file)
    version = current["versions"][index]
    file = Path(version["outputPath"])
    saved = prefix.with_suffix(".mp4")
    assert file.is_file() and file.resolve().is_relative_to((comfy / "output").resolve())
    assert file.stat().st_mtime >= entry["clickedAt"] - 3 and file.stat().st_size > 0
    shutil.copyfile(file, saved)
    run.put(prefix.with_suffix(".session.json"), current)
    entry.update(versionId=version["id"], path=str(file), bytes=saved.stat().st_size, sha256=digest(saved))
    show(f"Finished {saved.name} in {entry['readySeconds']}s, {entry['bytes']} bytes")
    assert current["selectedVersionId"] == version["id"] and current["lastOutputPath"] == str(file)
    assert version["promptId"] == job_id and version["outputSha256"] == digest(saved)
    request = version["request"]
    origin = request["origin"]
    entry["seed"] = read_history_seed(LOCAL, job_id)
    entry["playback"] = playback(client)
    client.shot(prefix.with_suffix(".result.png"))
    metadata = verify_first_frame_metadata(comfy, saved, source)
    graph = read_mp4_prompt_metadata(comfy, saved)
    run.put(prefix.with_suffix(".workflow.json"), graph)
    settings = request["settings"]
    assert metadata["resolvedPrompt"] == request["prompt"] == plan["actual"]
    assert origin["editor"]["text"] == prompt and origin["mediaHashes"][str(source)] == digest(source)
    assert origin["profileId"] == "minimax-h3" and len(origin["graphSha256"]) == 64
    assert not settings["random_seed"] and settings["seed"] == entry["seed"] == graph["7"]["inputs"]["seed"]
    assert (settings["width"], settings["height"], settings["duration_seconds"], settings["steps"]) == (256, 256, 5, 10)
    assert not settings["lora_enabled"] and graph["5"]["inputs"]["length"] == 124
    entry["actualPromptMatched"] = True
    entry["inputDigestMatched"] = True
    entry["sourceVersionId"] = origin.get("parentId")
    run.put(out / "progress.json", receipt)
    return version


def verify(exe, source, comfy, out, timeout):
    with socket.socket() as p:
        if p.connect_ex(("127.0.0.1", 8188)) == 0:
            raise RuntimeError("ComfyUI port is in use. Do not stop any pre-existing model for this test.")
    out.mkdir(parents=True, exist_ok=False)
    receipt = dict(status="RUNNING", start=time.time(), application=str(exe), ui=digest(exe.with_suffix(".dll")),
                   core=digest(exe.parent / "QwenLocalChat.Core.dll"), source=str(source), sourceHash=digest(source),
                   takes=[], realLocalModel=True, isolation="Private desktop and separate user data")
    name = "VideoTakes-" + uuid.uuid4().hex
    desktop = win32service.CreateDesktop(name, 0, win32con.MAXIMUM_ALLOWED, None)
    tmp = Path(tempfile.mkdtemp(prefix="versions-live-"))
    client = run.Client(exe, tmp, False, desktop=(name, desktop))
    receipt["privateRoot"] = str(tmp)
    session_file = tmp / "local-chat/data/video-sessions.json"
    try:
        client.start(configure=lambda home: configure(home, comfy))
        client.resize(1100, 820)
        client.click("VideoModeItem")
        client.popup_select("VideoConditioningMode", "FirstFrame")
        assert client.req("selected", "VideoConditioningMode")["id"] == "FirstFrame"
        client.click("PickFirstFrameButton")
        assert drive_native_file_picker(client, source) == "selected"
        wait_for_selection(client, source)
        client.set_value("VideoPromptInput", A)
        client.click("VideoJobParametersExpander")
        for field, value in [("Width", "256"), ("Height", "256"), ("Duration", "5"), ("Steps", "10")]:
            client.set_value(f"VideoJob{field}Setting", value)
        if not client.toggle_state("VideoJobRandomSeedSetting")["isOn"]:
            client.toggle("VideoJobRandomSeedSetting")
        assert client.toggle_state("VideoJobRandomSeedSetting")["isOn"]
        receipt["firstSeedMode"] = "random"
        client.click("VideoJobParametersExpander")
        first = submit(client, session_file, comfy, source, out, receipt, 0, A, timeout)
        client.set_value("VideoPromptInput", "这是另一份临时草稿，不能被当成成片的原话。")
        client.click("VideoJobParametersExpander")
        client.set_value("VideoJobDurationSetting", "8")
        client.click("VideoJobParametersExpander")
        client.click("ReuseVideoVersionButton")
        wait_until(client, lambda: state(client, "VideoPromptInput") == A)
        wait_until(client, lambda: read_session(session_file).get("draftSourceId") == first["id"])
        draft = read_session(session_file)
        assert draft["seed"] == receipt["takes"][0]["seed"] and draft["randomSeed"] is False
        assert draft["durationSeconds"] == 5 and draft["previousDraft"]["parameters"]["durationSeconds"] == 8
        assert client.req("video-plan")["assembled"] == first["request"]["prompt"]
        receipt["restored"] = dict(exactPrompt=True, lockedSeed=draft["seed"], previousDuration=8, restoredDuration=5)
        client.shot(out / "reuse.png")
        show("Reused the first take, verified prompt, duration, input and locked seed")
        client.set_value("VideoPromptInput", B)
        second = submit(client, session_file, comfy, source, out, receipt, 1, B, timeout)
        a, b = first["request"], second["request"]
        assert first["id"] != second["id"] and first["outputPath"] != second["outputPath"]
        assert digest(Path(first["outputPath"])) == first["outputSha256"]
        assert b["origin"]["parentId"] == first["id"]
        assert a["settings"] == b["settings"] and a["media"] == b["media"]
        assert a["origin"]["mediaHashes"] == b["origin"]["mediaHashes"]
        assert a["prompt"].replace("向右漂", "向左漂") == b["prompt"], (a["prompt"], b["prompt"])
        receipt["oneChange"] = True
        with urllib.request.urlopen(LOCAL + "queue", timeout=10) as response:
            q = json.load(response)
        if q["queue_running"] or q["queue_pending"]:
            raise RuntimeError("An unrelated job joined the queue; leave the service running.")
        close_test_server(client)
        assert run.proc.GetExitCodeProcess(client.process) == 0
        receipt["closedOwnService"] = True
        client.stop()
        client.start(configure=lambda home: configure(home, comfy), preserve_settings=True)
        client.resize(1150, 860)
        client.click("VideoModeItem")
        wait_until(client, lambda: "VideoVersionPicker" in client.req("rects")["bounds"], seconds=15)
        client.edit_video_draft()
        restored = read_session(session_file)
        assert restored["selectedVersionId"] == second["id"] and len(restored["versions"]) == 2
        assert state(client, "VideoPromptInput") == B
        receipt["reopened"] = {"B": playback(client)}
        client.select("VideoVersionPicker", first["id"])
        wait_until(client, lambda: read_session(session_file)["selectedVersionId"] == first["id"])
        assert state(client, "VideoPromptInput") == B, "Selecting A changed the draft"
        receipt["reopened"]["A"] = playback(client)
        client.shot(out / "reopened-A.png")
        client.select("VideoVersionPicker", second["id"])
        wait_until(client, lambda: read_session(session_file)["selectedVersionId"] == second["id"])
        receipt["reopened"]["B-again"] = playback(client)
        client.shot(out / "reopened-B.png")
        normal_close(client)
        shutil.copyfile(session_file, out / "video-sessions.json")
        receipt["status"] = "PASS"
        show("PASS: both versions survived close and replay, first file unchanged")
    except Exception as error:
        receipt.update(status="FAIL", error=str(error), trace=traceback.format_exc())
        if session_file.exists(): shutil.copyfile(session_file, out / "last-session.json")
        if client.process:
            try:
                client.shot(out / "failure.png")
                if not receipt.get("closedOwnService") and not (session_file.parent / "video-job-runtime.json").exists():
                    with urllib.request.urlopen(LOCAL + "queue", timeout=5) as response:
                        q = json.load(response)
                    if q["queue_running"] == q["queue_pending"] == []:
                        close_test_server(client)
                        receipt["closedOwnService"] = True
            except Exception as cleanup:
                receipt["failureCleanup"] = str(cleanup)
        raise
    finally:
        client.stop()
        desktop.CloseDesktop()
        receipt["finished"] = time.time()
        run.put(out / "receipt.json", receipt)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for key in ("exe", "asset", "comfy", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=2700)
    args = parser.parse_args()
    verify(args.exe, args.asset.resolve(), args.comfy.resolve(), args.out, args.timeout)
