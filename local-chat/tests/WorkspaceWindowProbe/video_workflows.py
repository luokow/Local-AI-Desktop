"""Private WinUI smoke test. Optional --comfy exercises the installed node editor, never queues a video."""
from pathlib import Path
import argparse
import json
import shutil
import socket
import tempfile
import time
import traceback
import urllib.request
import uuid

import win32con
import win32service

import run
from overlay_theme import enter_video_studio
from first_question import close_test_server
from footer_actions import wait_until
from video_relocation import drive_native_file_picker
from video_real_e2e import configure_real_profile, read_session, digest
from window_layout import normal_close


def value(client, target):
    return client.req("value", target).get("value", "")


def pick(client, control, file):
    client.click(control)
    assert drive_native_file_picker(client, file) == "selected"


def ready(client, target):
    return target in client.req("rects")["bounds"]


def open_workflows(client):
    client.click("VideoComposerMoreButton")
    wait_until(client, lambda: "VideoWorkflowsButton" in client.req("interactive-rects")["bounds"])
    client.click("VideoWorkflowsButton")
    wait_until(client, lambda: ready(client, "WorkflowClose"))


def now(message):
    print(time.strftime("%H:%M:%S"), message, flush=True)


def idle():
    with urllib.request.urlopen("http://127.0.0.1:8188/queue", timeout=5) as response:
        q = json.load(response)
    return not q["queue_running"] and not q["queue_pending"]


def port_open():
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex(("127.0.0.1", 8188)) == 0


def verify(exe, source, out, comfy=None, shared=None, grouped=None, clip_history=None, english=False):
    if comfy and port_open():
        raise RuntimeError("Refusing to affect an existing service")
    out.mkdir(parents=True, exist_ok=False)
    name = "WorkflowTest-" + uuid.uuid4().hex
    desk = win32service.CreateDesktop(name, 0, win32con.MAXIMUM_ALLOWED, None)
    home = Path(tempfile.mkdtemp(prefix="workflow-"))
    data = home / "local-chat/data"
    sessions = data / "video-sessions.json"
    templates = data / "video-workflows.json"
    receipt = dict(status="running", home=str(home), exe=str(exe), sha=digest(exe.with_suffix(".dll")),
                   source=digest(source), realService=bool(comfy), language="en" if english else "zh")
    client = run.Client(exe, home, False, desktop=(name, desk))
    def setup(root):
        if comfy:
            configure_real_profile(root, comfy)
        run.put(data / "appearance.json", dict(PaletteId="orbit" if english else "folio", ArtworkId="folio"))
        if english:
            (data / "ui-language.txt").write_text("en-US", encoding="utf-8")
        if clip_history and not sessions.exists():
            shutil.copyfile(clip_history, sessions)
    def close():
        if comfy and port_open():
            assert idle(), "Editor must never submit anything"
            close_test_server(client)
            receipt["closedOwnService"] = True
        else:
            normal_close(client)
        client.stop()
    def capture(label):
        client.shot(out / (label + ".png"))
    def show_editor(which):
        started = time.monotonic()
        client.click(which)
        now(f"Opening {which}")
        wait_until(client, lambda: ready(client, "WorkflowReadGraph") or
                   (ready(client, "WorkflowEdit") and any(s in value(client, "WorkflowNotice")
                    for s in ("草稿未变", "Draft unchanged"))), seconds=165)
        status = value(client, "WorkflowNotice")
        now(status)
        assert ready(client, "WorkflowReadGraph"), status
        capture(which)
        time.sleep(.55)
        preview = client.req("video-graph-preview")
        shutil.copyfile(home / "workflow-canvas.png", out / (which + ".canvas.png"))
        receipt[which] = dict(message=status, seconds=round(time.monotonic()-started, 3), preview=preview)
        now(preview)
        if which == "WorkflowViewVersion":
            take = read_session(sessions)
            expected = next(v for v in take["versions"] if v["id"] == take["selectedVersionId"])["request"]["settings"]
        else:
            expected = read_session(sessions)
        for key in ("width", "height", "steps"):
            assert preview[key] == expected[key], (key, preview, expected[key])
        assert preview["nodeCount"] == 13 and preview["linkCount"] == 16
        assert preview["labelsVisible"] and preview["dialogs"] == 0 and 0 < preview["scale"] < 1, preview

        assert idle()
    try:
        client.start(configure=setup)
        client.resize(1120, 835)
        client.click("VideoModeItem")
        enter_video_studio(client)
        now("Video workspace")
        if clip_history:
            wait_until(client, lambda: ready(client, "VideoVersionPicker"), seconds=12)
            open_workflows(client)
            show_editor("WorkflowViewVersion")
            client.click("WorkflowClose")
            client.click("WorkflowClose")
        client.set_value("VideoPromptInput", "雨滴落在平静的湖面，固定机位。")
        capture("entry")
        open_workflows(client)
        pick(client, "WorkflowAddMedia", source)
        wait_until(client, lambda: Path(source).name in str(client.req("video-plan")["choices"]), seconds=12)
        now("Selected through one media picker")
        if not clip_history:
            # On a clean setup the ordinary path should not need a trip through the quality menu.
            receipt["initialMode"] = client.req("selected","WorkflowQualityPicker")["id"]
            assert receipt["initialMode"] == "auto", receipt
            wait_until(client, lambda: sessions.exists() and read_session(sessions).get("automaticMedia"), seconds=9)
            wait_until(client, lambda: read_session(sessions).get("steps") == 10, seconds=8)
            first_shot = read_session(sessions)
            receipt["freshAuto"] = [first_shot[k] for k in ("width","height","steps")]
            assert first_shot["qualityMode"] == "auto" and first_shot["steps"] == 10
            assert first_shot["firstFramePath"] == str(source)
            client.click("WorkflowClose")
            receipt["routes"] = []
            for words, mode in (("固定机位，把图片用作最后一帧。","LastFrame"),
                                ("只参考这张图片的色调。","SingleReferenceImage"),
                                ("不要用作尾帧，雨滴落在平静的湖面，固定机位。","FirstFrame")):
                client.set_value("VideoPromptInput", words)
                wait_until(client, lambda: client.req("selected", "VideoConditioningMode")["id"] == mode, seconds=8)
                wait_until(client, lambda: Path(source).name in str(client.req("video-plan")["choices"]), seconds=8)
                receipt["routes"].append(dict(text=words, mode=mode))
                assert not client.req("video-plan")["warning"]
            client.set_value("VideoPromptInput", "雨滴落在平静的湖面，固定机位。")
            open_workflows(client)
        else:
            client.popup_select("WorkflowQualityPicker", "auto")
        receipt["auto"] = value(client, "WorkflowSummary")
        receipt["summary"] = client.req("video-plan")["preview"]
        assert client.req("selected", "VideoConditioningMode")["id"] == "FirstFrame", receipt
        capture("main")
        client.popup_select("WorkflowQualityPicker", "draft")
        receipt["draft"] = value(client, "WorkflowSummary")
        client.popup_select("WorkflowQualityPicker", "detail")
        receipt["detail"] = value(client, "WorkflowSummary")
        assert receipt["draft"] != receipt["detail"], receipt
        # Keep a different size AND step count from the old take, even when both shots last 5 s.
        if not clip_history:
            client.popup_select("WorkflowQualityPicker", "auto")
        client.set_value("WorkflowName", "湖畔")
        client.click("WorkflowSave")
        assert templates.is_file(), value(client, "WorkflowNotice")
        first = run.get(templates)[0]
        assert first["tuning"]["name"] == "湖畔"
        client.click("WorkflowDelete")
        assert run.get(templates) == []
        client.click("WorkflowDelete")
        assert run.get(templates) == [first]
        client.popup_select("WorkflowTemplatePicker", "builtin")
        client.popup_select("WorkflowTemplatePicker", first["id"])
        now("Saved, removed, undid deletion, selected")
        client.resize(842, 615)
        capture("compact")
        bounds = client.req("rects")["bounds"]
        frame = bounds["VideoWorkflowOverlay"]
        receipt["compact"] = {"frame": frame}
        for target in ("WorkflowQualityPicker", "WorkflowAddMedia", "WorkflowTemplatePicker",
                       "WorkflowDelete", "WorkflowSave", "WorkflowViewVersion", "WorkflowClose"):
            if target == "WorkflowViewVersion" and not clip_history:
                assert target not in bounds, "A new draft has no finished clip to inspect"
                continue
            rect = bounds[target]
            assert rect["w"] > 0 and rect["x"] >= frame["x"] - 1, (target, rect, frame)
            assert rect["x"] + rect["w"] <= frame["x"] + frame["w"] + 1, (target, rect, frame)
            receipt["compact"][target] = rect
        client.resize(1180, 848)
        if comfy:
            faulty = run.get(home / "runtime/workflows/minimax-h3-api.json")
            faulty["prompt"]["3"]["inputs"]["vae_name"] = "unavailable.safetensors"
            faulty["prompt"]["399"] = {"class_type":"NotInstalledTestNode","inputs":{}}
            run.put(home / "missing.json", faulty)
            pick(client, "WorkflowImport", home / "missing.json")
            wait_until(client, lambda: "unavailable.safetensors" in value(client, "WorkflowDetails"), seconds=150)
            receipt["missing"] = value(client, "WorkflowDetails")
            now(receipt["missing"])
            assert "NotInstalledTestNode" in receipt["missing"], receipt
            assert run.get(templates) == [first] and idle()
            capture("missing")
            if grouped:
                pick(client, "WorkflowImport", grouped)
                wait_until(client, lambda: any(t in value(client, "WorkflowDetails") for t in ("子工作流", "Subgraphs")), seconds=20)
                receipt["nested"] = value(client, "WorkflowDetails")
            if shared:
                pick(client, "WorkflowImport", shared)
                wait_until(client, lambda: value(client, "WorkflowName") == shared.stem, seconds=30)
                receipt["shared"] = value(client, "WorkflowDetails")
                assert "LoRA" in receipt["shared"]
                capture("imported")
                client.set_value("WorkflowName", "写实样板")
                client.click("WorkflowSave")
                imported = run.get(templates)[-1]
                assert imported["loraEnabled"] and imported["tuning"]["name"] == "写实样板"
                client.popup_select("WorkflowTemplatePicker", first["id"])
            show_editor("WorkflowEdit")
            widget = client.req("video-graph-shift")
            assert widget["after"] == 7.25 and widget["before"] != widget["after"] and "LoadImage" in widget["types"]
            receipt["graphChange"] = widget
            client.click("WorkflowReadGraph")
            wait_until(client, lambda: not ready(client, "WorkflowReadGraph") or "不兼容" in value(client, "WorkflowNotice"), seconds=30)
            assert not ready(client, "WorkflowReadGraph"), value(client, "WorkflowNotice")
            now("Graph accepted · " + value(client,"WorkflowDetails"))
            assert "7.25" in value(client, "WorkflowDetails"), value(client, "WorkflowDetails")
            client.set_value("WorkflowName", "改过连线")
            client.click("WorkflowSave")
            edited = run.get(templates)[-1]
            assert edited["tuning"]["parameters"]["shiftVideo"] == 7.25
            for key in ("width", "height", "steps"):
                assert edited[key] == first[key], (key, edited, first)
            capture("edited")
            assert idle()
        client.click("WorkflowClose")
        wait_until(client, lambda: sessions.is_file() and read_session(sessions).get("workflow"), seconds=15)
        selected = read_session(sessions)
        assert not selected["loraEnabled"] and selected["firstFramePath"] == str(source)
        assert not (data / "video-job-runtime.json").exists()
        expected = selected["workflow"]
        close()
        now("Reopen")
        client.start(configure=setup, preserve_settings=True)
        client.resize(1080, 810)
        client.click("VideoModeItem")
        enter_video_studio(client)
        open_workflows(client)
        receipt["reopened"] = value(client, "WorkflowSummary")
        assert expected["name"] in receipt["reopened"], (expected,receipt)
        assert read_session(sessions)["workflow"] == expected
        capture("reopened")
        client.click("WorkflowClose")
        client.click("VideoJobParametersExpander")
        client.set_value("VideoJobWidthSetting", "320")
        client.set_value("VideoJobHeightSetting", "256")
        client.set_value("VideoJobStepsSetting", "13")
        client.click("CloseVideoJobParametersButton")
        client.set_value("VideoPromptInput", "高清展示雨滴，固定机位。")
        wait_until(client, lambda: read_session(sessions)["steps"] == 13)
        assert read_session(sessions)["width"] == 320
        open_workflows(client)
        receipt["manual"] = value(client,"WorkflowSummary")
        assert "320×256" in receipt["manual"] and "13" in receipt["manual"]
        client.click("WorkflowClose")
        close()
        for item in (templates, sessions):
            shutil.copyfile(item, out / item.name)
        receipt["status"] = "PASS"
        now("PASS")
    except Exception as error:
        receipt.update(status="FAIL",error=str(error),trace=traceback.format_exc())
        if client.process:
            for key in (() if isinstance(error, TimeoutError) else ("WorkflowNotice", "WorkflowSummary", "WorkflowDetails", "VideoJobStatus")):
                try:
                    receipt[key] = value(client,key)
                except Exception:
                    pass
            try:
                if not isinstance(error, TimeoutError): capture("failure")
            except Exception:
                pass
            if comfy and port_open() and idle():
                try:
                    close()
                except Exception as cleanup:
                    receipt["cleanupError"] = str(cleanup)
        raise
    finally:
        client.stop()
        desk.CloseDesktop()
        run.put(out / "receipt.json", receipt)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for key in ("exe", "source", "out", "comfy", "shared", "grouped", "clip_history"):
        parser.add_argument("--" + key, type=Path, required=key in ("exe","source","out"))
    parser.add_argument("--english", action="store_true")
    args = parser.parse_args()
    verify(args.exe, args.source.resolve(), args.out, args.comfy, args.shared, args.grouped, args.clip_history, args.english)
