"""A controlled real H3 comparison. Start with a verified old two-take session on a private desktop."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import traceback
import urllib.request
import uuid

import win32con
import win32service

import run
from first_question import close_test_server
from footer_actions import wait_until
from video_clip_edit import paper
from video_real_e2e import (digest, read_history_seed, read_mp4_prompt_metadata, read_running_prompt_id,
                            read_session, verify_first_frame_metadata)
from video_versions_real import configure, playback, state, show, LOCAL
from video_workflows import idle, port_open, ready
from window_layout import normal_close
from operations import wait_for_workspace


def advancing(client, width, height):
    wait_until(client, lambda: ready(client, "VideoPreview"), seconds=24)
    for _ in range(8):
        detail = client.req("playback", "VideoPreview")
        if (detail.get("advanced") and detail["positionAfterMilliseconds"] - detail["positionBeforeMilliseconds"] > 100
                and detail["naturalVideoWidth"] == width and detail["naturalVideoHeight"] == height):
            return detail
        time.sleep(.4)
    raise AssertionError(detail)


def verify(args):
    exe, out, comfy = args.exe, args.out, args.comfy
    source = args.source.resolve()
    if port_open():
        raise RuntimeError("A service already owns 8188. Do not stop or queue behind it.")
    out.mkdir(parents=True, exist_ok=False)
    name = "H3Auto-" + uuid.uuid4().hex
    desktop = win32service.CreateDesktop(name, 0, win32con.MAXIMUM_ALLOWED, None)
    home = Path(tempfile.mkdtemp(prefix="h3-real-workflow-"))
    client = run.Client(exe, home, False, desktop=(name, desktop))
    folder = home / "local-chat/data"
    sfile = folder / "video-sessions.json"
    runtime = folder / "video-job-runtime.json"
    templates = folder / "video-workflows.json"
    proof = dict(status="running", home=str(home), exe=str(exe), ui=digest(exe.with_suffix(".dll")),
                 core=digest(exe.parent / "QwenLocalChat.Core.dll"), original=digest(args.clips / "A.mp4"),
                 source=str(source), sourceSha=digest(source), real=not args.review_only)
    def record():
        run.put(out / "progress.json", proof)
    def stop():
        if port_open():
            assert idle()
            close_test_server(client)
            proof["closedOwnService"] = True
        else:
            normal_close(client)
        client.stop()
    try:
        client.start(configure=lambda root: paper(root, args.clips, comfy))
        wait_for_workspace(client)
        client.resize(1160, 850)
        client.click("VideoModeItem")
        proof["oldPlayback"] = playback(client)
        session = read_session(sfile)
        initial = session["versions"][0]
        req = initial["request"]
        settings = req["settings"]
        assert session["selectedVersionId"] == initial["id"] and initial["outputSha256"] == proof["original"]
        assert settings["steps"] == 10 and settings["width"] == settings["height"] == 256
        assert settings["duration_seconds"] == 5 and not settings["lora_enabled"]
        client.click("ReuseVideoVersionButton")
        wait_until(client, lambda: state(client, "VideoPromptInput") == req["origin"]["editor"]["text"])
        client.click("VideoWorkflowsButton")
        proof["before"] = state(client, "WorkflowSummary")
        assert "256×256" in proof["before"], proof
        client.popup_select("WorkflowQualityPicker", "auto")
        wait_until(client, lambda: "512×512" in state(client,"WorkflowSummary"), seconds=12)
        proof["automatic"] = state(client, "WorkflowSummary")
        show(proof["automatic"])
        client.shot(out / "automatic.png")
        if args.roundtrip:
            client.click("WorkflowEdit")
            wait_until(client, lambda: ready(client,"WorkflowReadGraph") or
                       (ready(client, "WorkflowEdit") and "草稿未变" in state(client,"WorkflowNotice")), seconds=180)
            assert ready(client, "WorkflowReadGraph"), state(client,"WorkflowNotice")
            proof["graph"] = client.req("video-graph-preview")
            shutil.copyfile(home / "workflow-canvas.png", out / "canvas.png")
            assert (proof["graph"]["width"],proof["graph"]["height"],proof["graph"]["steps"]) == (512,512,10)
            assert proof["graph"]["seed"] == settings["seed"]
            assert proof["graph"]["labelsVisible"] and proof["graph"]["dialogs"] == 0 and 0 < proof["graph"]["scale"] < 1
            client.click("WorkflowReadGraph")
            wait_until(client, lambda: not ready(client, "WorkflowReadGraph"), seconds=35)
            assert "512×512" in state(client,"WorkflowDetails")
            client.set_value("WorkflowName","方图短片")
            client.click("WorkflowSave")
            saved = run.get(templates)[-1]
            assert saved["width"] == saved["height"] == 512 and saved["steps"] == 10
            client.popup_select("WorkflowTemplatePicker","builtin")
            client.popup_select("WorkflowTemplatePicker",saved["id"])
            client.popup_select("WorkflowQualityPicker","auto")
            proof["reapplied"] = state(client,"WorkflowSummary")
            assert "方图短片" in proof["reapplied"] and "512×512" in proof["reapplied"]
            assert idle()
        client.click("WorkflowClose")
        assert not runtime.exists()
        client.click("VideoShotPreviewButton")
        client.click("ExpandedShotDetailButton")
        shot = client.req("video-plan")
        assert not shot["warning"] and shot["actual"] == req["prompt"] and "512×512" in shot["expanded"], shot
        proof["matchedPreview"] = True
        client.shot(out / "review.png")
        client.click("ExpandedEditorCloseButton")
        current = read_session(sfile)
        assert current["qualityMode"] == "auto" and current["steps"] == 10
        assert current["width"] == current["height"] == 512 and current["durationSeconds"] == 5
        assert not current["randomSeed"] and current["seed"] == settings["seed"]
        assert digest(Path(current["firstFramePath"])) == proof["sourceSha"]
        record()
        if args.review_only:
            proof["status"] = "PASS"
            stop()
            show("PASS: automatic preset and exact shot reviewed without generation")
            return
        assert client.req("video-watch-phases")["observing"]
        clicked = time.time()
        client.click("StartVideoButton")
        proof.update(feedback=state(client, "VideoJobStatus"), responsiveSeconds=round(time.time()-clicked,3))
        show(str(proof["responsiveSeconds"])+" s  "+proof["feedback"])
        record()
        tick = time.monotonic()
        job = None
        while time.time() - clicked < args.timeout:
            client.ensure_running()
            if not job:
                job = read_running_prompt_id(runtime)
                if job:
                    proof.update(promptId=job, acceptedSeconds=round(time.time()-clicked,3))
                    show("Service accepted " + job)
                    shutil.copyfile(runtime, out / "running.json")
                    record()
            latest = read_session(sfile)
            if len(latest["versions"]) == len(session["versions"])+1:
                break
            if not runtime.exists() and time.time()-clicked>7:
                raise AssertionError((latest.get("lastError"),state(client,"VideoJobStatus")))
            if time.monotonic()-tick>=45:
                tick = time.monotonic()
                # A delayed UI heartbeat during H3 execution must never terminate an accepted
                # render. Observe the queue and persisted versions, leave the UI pipe idle.
                phase = "accepted" if job else "submitting"
                show(f"{time.time()-clicked:.0f}s  {phase}, {len(latest['versions'])} stored takes")
            time.sleep(.8)
        else:
            raise TimeoutError("H3 result not ready")
        proof["readySeconds"] = round(time.time()-clicked,3)
        wait_until(client, lambda: not runtime.exists(), seconds=20)
        current = read_session(sfile)
        v = current["versions"][-1]
        assert current["selectedVersionId"] == v["id"] and v["promptId"] == job
        path = Path(v["outputPath"])
        assert path.resolve().is_relative_to((comfy / "output").resolve()) and path.stat().st_mtime >= clicked-3
        final = out / "automatic.mp4"
        shutil.copyfile(path,final)
        proof.update(outputSha=digest(final),sourceFile=str(path),version=v["id"],bytes=final.stat().st_size)
        show(f"Video saved in {proof['readySeconds']} s, {proof['bytes']} bytes")
        record()
        assert proof["outputSha"] == v["outputSha256"] and proof["original"] == digest(args.clips / "A.mp4")
        if (home / "video-phases.jsonl").is_file():
            shutil.copyfile(home / "video-phases.jsonl",out / "video-phases.jsonl")
            proof["observedPhases"] = [json.loads(s) for s in (home / "video-phases.jsonl").read_text(encoding="utf-8-sig").splitlines()]
        proof["playback"] = advancing(client,512,512)
        client.shot(out/"result.png")
        metadata = verify_first_frame_metadata(comfy,final,source)
        graph = read_mp4_prompt_metadata(comfy,final)
        run.put(out/"actual-workflow.json",graph)
        original = read_mp4_prompt_metadata(comfy,args.clips / "A.mp4")
        assert metadata["resolvedPrompt"] == shot["actual"] == v["request"]["prompt"] == original["5"]["inputs"]["prompt"]
        assert read_history_seed(LOCAL,job) == graph["7"]["inputs"]["seed"] == settings["seed"]
        assert graph["5"]["inputs"]["width"] == graph["5"]["inputs"]["height"] == 512
        assert graph["5"]["inputs"]["length"] == 124
        assert v["request"]["origin"]["parentId"] == initial["id"]
        for key in ("1","2","3","4","6","9","10","11","12"):
            assert graph[key] == original[key], key
        for key in ("steps","sampler_name","scheduler","denoise","cfg","seed"):
            assert graph["7"]["inputs"][key] == original["7"]["inputs"][key], key
        assert graph["7"]["class_type"] == original["7"]["class_type"]
        assert not v["request"]["settings"]["lora_enabled"] and not v["request"]["settings"]["random_seed"]
        proof["matchedInputs"] = True
        proof["settings"] = v["request"]["settings"]
        if args.roundtrip:
            assert proof["settings"]["workflow"]["name"] == "方图短片"
            shutil.copyfile(templates,out/"video-workflows.json")
        stop()
        client.start(configure=lambda root: configure(root,comfy),preserve_settings=True)
        wait_for_workspace(client)
        client.resize(1136,820)
        client.click("VideoModeItem")
        proof["reopened"] = advancing(client,512,512)
        assert read_session(sfile)["selectedVersionId"] == v["id"]
        stop()
        shutil.copyfile(sfile,out/"video-sessions.json")
        subprocess.run([str(comfy / ".venv/Scripts/python.exe"), "-I", "-B", "-X", "utf8",
                        str(Path(__file__).with_name("video_water_compare.py")), "--source", str(source),
                        "--comfy", str(comfy), "--before", str(args.clips / "A.mp4"), "--after", str(final),
                        "--report", str(out / "water-comparison.json")], check=True)
        proof["status"]="PASS"
        show("PASS: generated, input and graph matched, replayed and reopened")
    except Exception as exc:
        proof.update(status="FAIL",error=str(exc),trace=traceback.format_exc())
        if sfile.exists(): shutil.copyfile(sfile,out/"failure-session.json")
        if client.process:
            try:
                client.shot(out/"failure.png")
                if not runtime.exists() and port_open() and idle(): stop()
            except Exception as cleanup:
                proof["cleanup"]=str(cleanup)
        raise
    finally:
        client.stop()
        desktop.CloseDesktop()
        run.put(out/"receipt.json",proof)


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    for x in ("exe","clips","source","comfy","out"):
        p.add_argument("--"+x, type=Path, required=True)
    p.add_argument("--timeout",type=int,default=4800)
    p.add_argument("--roundtrip",action="store_true")
    p.add_argument("--review-only",action="store_true")
    verify(p.parse_args())
