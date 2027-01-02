"""Private Windows fixture. No real model or external service. Exercise both menu routes."""
import argparse
import hashlib
import tempfile
import traceback
import win32gui
from pathlib import Path

import run
from operations import wait_for_workspace
from footer_actions import wait_until, enter_studio


def exercise(exe, out, english):
    out.mkdir(parents=True, exist_ok=False)
    report = dict(status="FAIL", english=english, exe=str(exe),
                  sha256=hashlib.sha256(exe.read_bytes()).hexdigest())
    with tempfile.TemporaryDirectory(dir=out, prefix="document-review-") as folder:
        root = Path(folder)
        client = run.Client(exe, root, False)
        client.extra_env["LOCAL_AI_USER_ROOT"] = str(root / "private-user")
        if english:
            client.ratios = dict(UiFontSize=22, InputFontSize=24)

        def setup(base):
            data = base / "local-chat/data"
            if english:
                (data / "ui-language.txt").write_text("en-US", encoding="utf-8")
            run.put(data / "appearance.json", dict(PaletteId="orbit" if english else "ripple"))

        def visible(key):
            return key in client.req("interactive-rects")["bounds"]

        def click(key):
            wait_until(client, lambda: visible(key))
            client.click(key)

        def close_to_workspace():
            client.window_key(27)
            wait_until(client, lambda: not visible("DocumentEdit") and not visible("DocumentImport"))

        try:
            client.start(configure=setup)
            wait_for_workspace(client)
            client.resize(480 if english else 1040, 700 if english else 800)
            client.click("HanhuaModeItem")
            click("StudioHomeMore")
            click("StudioDocumentTranslation")
            click("DocumentImport")
            assert run.drive_native_file_picker(client) == "cancelled"
            # The helper posts WM_CLOSE. Wait for the picker AND the async UI operation to finish.
            wait_until(client, lambda: all(not win32gui.IsWindowVisible(h) or win32gui.GetClassName(h) != "#32770"
                                           or not run._owns_picker(client, h) for h in client.desk.EnumDesktopWindows()))
            wait_until(client, lambda: not visible("DocumentImportStatus") or
                       not client.req("value", "DocumentImportStatus").get("value"))
            assert not (root / "local-chat/data/document-translations").exists() or not list(
                (root / "local-chat/data/document-translations").glob("*/task.json"))
            report["cancelSettled"] = True
            click("DocumentImport")
            base = run.picker_root(root)
            source = base / "example.txt"
            original = b"same\r\nsame\r\nother\n"
            source.write_bytes(original)
            assert run.drive_native_file_picker(client, source) == "selected"
            click("DocumentNext")
            client.set_value("DocumentEdit", "第二处")
            click("DocumentAccept")
            client.shot(out / "accepted.png")
            click("DocumentNext")
            client.set_value("DocumentEdit", "未确认")
            click("DocumentTranslateAll")
            click("DocumentDecline")
            close_to_workspace()
            tasks = root / "local-chat/data/document-translations"
            info = run.get(next(tasks.glob("*/task.json")))
            rows = run.get(tasks / info["Id"] / "state-0.json")["Rows"]
            assert all(row["Delivery"] == 0 for row in rows)
            assert [row["Draft"] for row in rows] == ["", "第二处", "未确认"]
            assert [row["Accepted"] for row in rows] == [False, True, False]
            report["afterCancel"] = rows
            enter_studio(run, client, "hanhua")
            value = client.req("value", "HanhuaSourcePath")["value"]
            buttons = client.req("interactive-rects")["bounds"]
            click("HanhuaMoreButton" if "HanhuaMoreButton" in buttons else "HanhuaComposerMoreButton")
            click("HanhuaDocumentTranslation")
            click("DocumentResume" + info["Id"])
            client.shot(out / "reopen.png")
            client.set_value("DocumentFilename", "copy.txt")
            click("DocumentExport")
            assert run.drive_native_folder_picker(client, base) == "selected"
            target = base / "copy.txt"
            wait_until(client, lambda: target.exists())
            assert target.read_bytes() == "same\r\n第二处\r\nother\n".encode()
            assert source.read_bytes() == original
            close_to_workspace()
            assert client.req("value", "HanhuaSourcePath")["value"] == value
            report.update(status="PASS", copy=target.read_bytes().decode(), sourceUnchanged=True)
        except Exception:
            report["error"] = traceback.format_exc()
            try:
                report["visible"] = [k for k in client.req("interactive-rects")["bounds"]
                                     if "Document" in k or "Hanhua" in k or k.startswith("StudioHome")]
                if visible("DocumentImportStatus"):
                    report["notice"] = client.req("value", "DocumentImportStatus").get("value")
            except Exception as error:
                report["inspection"] = str(error)
            raise
        finally:
            client.stop()
            run.put(out / "result.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--english", action="store_true")
    args = parser.parse_args()
    exercise(args.exe.resolve(), args.out.resolve(), args.english)
