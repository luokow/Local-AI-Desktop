"""Private-desktop acceptance for selecting and exporting one translated image.

The caller supplies every user file.  The fixture only seeds the completed
task metadata needed to expose the UI's normal Save image as command.
"""
import argparse
import hashlib
import json
import shutil
import tempfile
import time
import traceback
from pathlib import Path

import run
from operations import wait_for_workspace


def put(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def hash_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def wait_for_export(client, destination, expected_hash, seconds=15):
    """A native save picker can create the name before SaveCopy has replaced its bytes."""
    end = time.monotonic() + seconds
    status = ""
    while time.monotonic() < end:
        status = client.req("value", "HanhuaJobStatus").get("value") or ""
        if destination.name in status and destination.is_file():
            try:
                actual = hash_file(destination)
            except PermissionError:
                time.sleep(.1)
                continue
            if actual != expected_hash:
                raise AssertionError(f"Export completion reported but bytes differ: {actual} vs {expected_hash}")
            return actual
        time.sleep(.1)
    raise AssertionError(f"No export completion for {destination.name}. Last status: {status}")


def _dialog(client, destination=None, *, seconds=12):
    """Drive the modern native file dialog using its writable edit control."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        for window in client.desk.EnumDesktopWindows():
            if run.gui.GetClassName(window) != "#32770" or not run.gui.IsWindowVisible(window):
                continue
            if destination is None:
                run.gui.PostMessage(window, run.con.WM_CLOSE, 0, 0)
                return "cancelled"
            fields = []
            def visit(child, ignored):
                if run.gui.GetClassName(child) == "Edit" and run.gui.IsWindowVisible(child):
                    fields.append(child)
            run.gui.EnumChildWindows(window, visit, None)
            if not fields:
                continue
            run.gui.SendMessage(fields[-1], run.con.WM_SETTEXT, 0, str(destination))
            run.gui.PostMessage(run.gui.GetDlgItem(window, 1), run.con.BM_CLICK, 0, 0)
            return "selected"
        time.sleep(.05)
    raise TimeoutError("Native file dialog was unavailable")


def prepare(root, image, rendered):
    data = root / "local-chat/data"
    rendered_copy = root / "result" / image.name
    rendered_copy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(rendered, rendered_copy)
    now = "2026-12-07T00:00:00+08:00"
    job = {
        "id": "single-image-job", "kind": "image", "engine": "localQwen",
        "phase": "typeset", "status": "succeeded", "source_path": str(image),
        "work_path": str(root / "work"), "output_path": str(rendered_copy.parent),
        "done": 1, "total": 1, "message": "嵌字完成 1 页", "error": None,
        "started_utc": now, "updated_utc": now,
    }
    put(data / "hanhua-jobs.json", {"schema_version": 1, "jobs": [job]})
    put(data / "hanhua-sessions.json", {
        "version": 1, "active_id": "single-image",
        "sessions": [{
            "id": "single-image", "title": image.name, "sourcePath": str(image),
            "kind": "image", "engine": "localQwen", "jobId": job["id"],
            "updatedAt": now, "resultOutputPath": str(rendered_copy.parent),
            "resultStatus": "succeeded", "resultMessage": "嵌字完成 1 页",
        }], "queue": [],
    })


def wait_value(client, expected, seconds=8):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if client.req("value", "HanhuaSourcePath").get("value") == str(expected):
            return
        time.sleep(.08)
    raise AssertionError(f"source path did not become {expected}")


def main(executable, image, replacement_image, rendered, saved, out):
    out.mkdir(parents=True, exist_ok=True)
    report = {"status": "RUNNING", "executable": str(executable), "image": str(image)}
    put(out / "receipt.json", report)
    try:
        with tempfile.TemporaryDirectory(prefix="localai-single-image-", ignore_cleanup_errors=True) as temporary:
            root = Path(temporary)
            client = run.Client(executable, root, False)
            try:
                client.start(configure=lambda test_root: prepare(test_root, image, rendered))
                client.resize(1080, 800)
                wait_for_workspace(client)
                client.click("HanhuaModeItem")
                client.select("HanhuaKind", "image")
                assert client.info("HanhuaSaveImageButton")["enabled"]
                client.click("HanhuaPickFolderSurface")
                report["filePicker"] = _dialog(client, image)
                wait_value(client, image)
                client.click("HanhuaPickFolderSurface")
                report["cancelPicker"] = _dialog(client)
                wait_value(client, image)
                assert client.info("HanhuaSaveImageButton")["enabled"]
                original_session = client.req("selected", "HanhuaSessionPicker")["id"]
                client.click("HanhuaPickFolderSurface")
                report["replacementFilePicker"] = _dialog(client, replacement_image)
                wait_value(client, replacement_image)
                replacement_session = client.req("selected", "HanhuaSessionPicker")["id"]
                assert replacement_session != original_session, (
                    "Picking a different image replaced the completed task instead of creating a new task")
                assert "HanhuaSaveImageButton" not in client.req("rects")["bounds"], (
                    "The new image exposed a prior image's export action")
                client.select("HanhuaSessionPicker", original_session)
                wait_value(client, image)
                assert client.info("HanhuaSaveImageButton")["enabled"], (
                    "The completed image no longer offered export after returning from a new image")
                client.click("HanhuaSaveImageButton")
                report["savePicker"] = _dialog(client, saved)
                wait_for_export(client, saved, hash_file(rendered))
                report.update({
                    "originalSession": original_session,
                    "replacementSession": replacement_session,
                    "saved": str(saved),
                    "sha256": hash_file(saved),
                })
                client.shot(out / "single-image-export.png")
            finally:
                client.stop()
        report["status"] = "PASS"
    except Exception:
        report["status"] = "FAIL"
        report["exception"] = traceback.format_exc()
    finally:
        put(out / "receipt.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--replacement-image", type=Path, required=True)
    parser.add_argument("--rendered", type=Path, required=True)
    parser.add_argument("--saved", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    main(args.exe, args.image, args.replacement_image, args.rendered, args.saved, args.out)
