"""Private WinUI video editor check. No generation, submission keys, or model fixture.

--exe STAGED_EXE --out NEW_DIRECTORY [--reference-109]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
import traceback
import uuid

import win32api

import recall_drafts as recall
import run
from operations import wait_for_workspace
from window_layout import normal_close


REFERENCE = "1.0.14.109"
CANDIDATE = "1.0.14.110"
BASE_MANIFEST = "85ec1d424e5a722b8933113e518279a085be3151acf1680d3822aab97498e345"
PLAIN, PICKER, STORE, DRAFT = recall.VIDEO
EDITOR, CLOSE = "ExpandedEditorText", "ExpandedEditorCloseButton"
CLEAR, HOME = "ClearAppliedTemplateButton", "StudioHomePrompt"
TOOLBAR = ("StudioExpandPrompt", "ExpandVideoInputButton")
PREVIEW = "VideoShotPreviewButton"
EXPAND = (*TOOLBAR, PREVIEW)
CLEARED_HINTS = {
    "查看正文": "正文已清空。可重新填写正文，或修改四格重新组装。",
    "View prompt": "Prompt cleared. Edit the prompt or change a field to rebuild it.",
}
SLOTS = dict(extraIdentity="原人物", extraAction="原镜头", extraSound="原声音", extraMusic="原配乐")
BOXES = {field: field[0].upper() + field[1:] + "Box" for field in SLOTS}
TEMPLATE, INITIAL = "夜晚，固定机位。", "保留手改的整稿"
MANUAL = {"slots": "天亮后纸船向南漂，镜头不动。", "spaces": "石桥边的橙灯逐盏亮起。"}
NEW_ACTION = "白帆穿过水面倒影"
OWNERS = {"A", "B", "slots", "spaces", "template"}
CLICKABLE = {*EXPAND, CLEAR, CLOSE, "VideoModeItem", "CloseKeepModelButton", "StudioHomeMore",
             "StudioHomeHistory", "BrowseRecentChats", *("BrowseVideo_" + key for key in OWNERS)}


class CheckError(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise CheckError(reason)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identity(exe, reference):
    version = REFERENCE if reference else CANDIDATE
    files = {}
    for name in ("QwenLocalChat.WinUI.dll", "QwenLocalChat.Core.dll"):
        path = exe.with_name(name)
        info = win32api.GetFileVersionInfo(str(path), "\\")
        hi, lo = info["FileVersionMS"], info["FileVersionLS"]
        actual = f"{hi >> 16}.{hi & 65535}.{lo >> 16}.{lo & 65535}"
        require(actual == version, "wrong_assembly_version")
        files[name] = digest(path)
    target = dict(exe=str(exe), exeSha256=digest(exe), version=version, assemblies=files)
    if reference:
        manifest = exe.with_name("release-manifest.json")
        require(digest(manifest) == BASE_MANIFEST, "unexpected_reference_manifest")
        doc = json.loads(manifest.read_text(encoding="utf-8-sig"))
        rows = {item["Path"]: item["Sha256"].lower() for item in doc["Files"]}
        require(doc["Version"] == version and doc["Executable"] == exe.name
                and doc["ExecutableSha256"].lower() == target["exeSha256"]
                and all(rows.get(k) == v for k, v in files.items()), "reference_payload_mismatch")
        target["manifest"] = BASE_MANIFEST
    return target


def configure(directory):
    recall.configure_video(directory)
    data = directory / "local-chat/data"
    video = data / STORE
    doc = run.get(video)
    original = next(s for s in doc["sessions"] if s["id"] == "slots")
    require(original["draftTemplate"] == TEMPLATE and original["assembledOverride"] == INITIAL
            and all(original[k] == v for k, v in SLOTS.items()), "unexpected_slots_fixture")
    # Keep the same title. A fallback by name would modify a different draft.
    normal = dict(original, id="template")
    del normal["assembledOverride"]
    doc["sessions"].extend([dict(original, id="spaces"), normal])
    run.put(video, doc)
    reading = data / "reading-layout.json"
    run.put(reading, dict(run.get(reading), NavigationDock="left"))


class EditorClient(run.Client):
    def prepare_fixture(self, *args, **kwargs):
        env = super().prepare_fixture(*args, **kwargs)
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            env.pop(key, None)
        for key, expected in (("LOCAL_AI_FRAME_TEST", self.dir), ("LOCAL_AI_USER_ROOT", self.dir / "test-user"),
                              ("QWEN_LOCAL_CHAT_ROOT", self.dir / "local-chat"), ("DOTNET_STARTUP_HOOKS", run.HOOK)):
            require(Path(env[key]).resolve() == expected, "wrong_fixture_" + key)
        settings = run.get(self.dir / "local-chat/data/settings.json")
        require(settings["startup_model"] == "none" and not settings["use_memos"]
                and not settings["save_chat_logs"], "non_inert_settings")
        profiles = run.get(self.dir / "runtime/video-model-profiles.json")["profiles"]
        require(profiles and all(p["Service"]["BaseUri"].startswith("http://127.0.0.1:")
                                 and Path(p["Service"]["comfyUiRoot"]).is_relative_to(self.dir)
                                 for p in profiles), "non_fixture_profile")
        return env

    def req(self, action, id="", value=None):
        if action == "click":
            require(id in CLICKABLE, "unexpected_activation")
            self.activated.append(id)
        elif action == "select":
            require(id == PICKER and value in OWNERS, "unexpected_selection")
        elif action == "set":
            require(id in (EDITOR, "ExtraActionBox"), "unexpected_edit")
        else:
            require(action in {"workspace-ready", "rects", "info", "value", "selected", "video-plan",
                               "hit-test-point", "select-text", "text-selection"}, "unexpected_probe_action")
        return super().req(action, id, value)


def lines(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


class Check:
    def __init__(self, client, report):
        self.c, self.report = client, report
        self.reference = report["reference109"]
        self.receipt = client.dir.parent / "receipt.json"
        self.store = client.dir / "local-chat/data" / STORE
        self.normal = None

    def note(self, step, **values):
        self.report["steps"].append(dict(step=step, **values))
        run.put(self.receipt, self.report)

    def wait(self, read, label, seconds=6):
        self.report["operation"] = label
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            value = read()
            if value:
                return value
            time.sleep(.06)
        raise CheckError(label)

    def bounds(self):
        return self.c.req("rects")["bounds"]

    def selected(self):
        return self.c.req("selected", PICKER)["id"]

    def value(self, key):
        return self.c.req("value", key)["value"]

    def saved(self, active, key=None):
        doc = run.get(self.store)
        owners = {s["id"]: s for s in doc["sessions"]}
        require(doc["activeId"] == active and len(doc["sessions"]) == len(owners)
                and set(owners) == OWNERS, "wrong_saved_owner_or_missing_draft")
        require(owners["A"][DRAFT] == recall.A and owners["B"][DRAFT] == recall.B
                and owners["A"]["lastPrompt"] == recall.OLD, "neighbor_changed")
        require(not any(s.get("versions") or s.get("lastOutputPath") for s in owners.values()),
                "unexpected_video_output")
        return owners[key or active]

    def open_app(self, first):
        self.c.start(configure if first else None, preserve_settings=not first)
        wait_for_workspace(self.c)
        self.c.resize(1110, 810)
        pid = run.proc.GetProcessId(self.c.process)
        hwnd = self.c.hwnd
        require(Path(run.proc.GetModuleFileNameEx(self.c.process, 0)).resolve() == self.c.exe
                and hwnd in self.c.desk.EnumDesktopWindows()
                and run.proc.GetWindowThreadProcessId(hwnd)[1] == pid
                and run.gui.GetClassName(hwnd) == "WinUIDesktopWin32WindowClass", "wrong_window")
        self.report["launches"].append(dict(pid=pid, hwnd=hwnd, normalExit=False))
        self.c.click("VideoModeItem")
        expected = "B" if first else "slots"
        self.wait(lambda: PICKER in self.bounds() and self.selected() == expected, "wrong_restored_owner")
        self.saved(expected)
        self.note("launch" if first else "restart", selected=expected, store=digest(self.store))

    def close_app(self, active):
        normal_close(self.c)
        self.report["launches"][-1]["normalExit"] = True
        self.saved(active)
        require(not any((self.c.dir / f).exists() for f in ("error.txt", "unhandled.txt")), "unexpected_client_error")
        self.note("normal-exit", selected=active, store=digest(self.store))

    def switch(self, owner):
        self.report["operation"] = "select-" + owner
        self.c.select(PICKER, owner)
        self.wait(lambda: self.selected() == owner and run.get(self.store)["activeId"] == owner, "switch_failed")
        if owner == "A":
            run.wait_value(self.c, PLAIN, recall.A)
        self.saved(owner)
        self.note("switch", selected=owner)

    def hit(self, choices):
        view = self.c.req("rects")
        for key in choices:
            box = view["bounds"].get(key)
            if box is None or box["w"] <= 0 or box["h"] <= 0 or not self.c.info(key)["enabled"]:
                continue
            x, y = box["x"] + box["w"]/2, box["y"] + box["h"]/2
            if (0 <= x < view["width"] and 0 <= y < view["height"]
                    and self.c.req("hit-test-point", key, f"{x:.3f},{y:.3f}")["ownsFirst"]):
                return key
        return None

    def check_cleared_preview(self, owner):
        view = self.c.req("rects")
        bounds = view["bounds"]
        button = bounds[PREVIEW]
        plan = self.c.req("video-plan")
        label, hint = plan.get("editLabel"), plan.get("preview")
        self.note("cleared-preview", id=owner, button=PREVIEW, centerHit=True, label=label, hint=hint,
                  bounds={k: bounds.get(k) for k in (PREVIEW, "VideoShotLabel", "VideoShotSummary")})
        require(plan["assembled"] == "" and label in CLEARED_HINTS and hint == CLEARED_HINTS[label],
                "wrong_cleared_preview")
        # A visible TextBlock can still have zero width in the toolbar's star column.
        for key in ("VideoShotLabel", "VideoShotSummary"):
            box = bounds.get(key)
            require(box is not None and all(
                max(0, button[p], box[p]) < min(view[limit], button[p] + button[size], box[p] + box[size])
                for p, size, limit in (("x", "w", "width"), ("y", "h", "height"))),
                "hidden_" + key)

    def expand(self, owner, expected, *, choices=EXPAND):
        require(self.selected() == owner and EDITOR not in self.bounds(), "wrong_editor_owner")
        key = self.wait(lambda: self.hit(choices), "no_reachable_expand_action")
        if choices == (PREVIEW,):
            self.check_cleared_preview(owner)
        self.c.click(key)
        self.wait(lambda: EDITOR in self.bounds() and CLOSE in self.bounds(), "editor_did_not_open")
        text = self.value(EDITOR)
        self.note("open-full", id=owner, button=key, editor=text)
        require(lines(text) == lines(expected) and not self.c.info(EDITOR)["readOnly"], "wrong_expanded_prompt")
        return text

    def close_editor(self):
        self.wait(lambda: self.hit((CLOSE,)), "close_not_reachable")
        self.c.click(CLOSE)
        self.wait(lambda: EDITOR not in self.bounds(), "editor_did_not_close")

    def slots(self, step, owner, state):
        expected = dict(SLOTS)
        if state == "reassembled":
            expected["extraAction"] = NEW_ACTION
        self.wait(lambda: set(BOXES.values()) <= self.bounds().keys(), "slot_boxes_missing")
        ui = {name: self.value(box) for name, box in BOXES.items()}
        record = self.saved(owner)
        disk = {name: record.get(name) for name in SLOTS}
        manual = record.get("assembledOverride")
        assembled = self.c.req("video-plan")["assembled"]
        self.note(step, id=owner, selected=self.selected(), slots=ui, disk=disk, assembled=assembled,
                  overridePresent="assembledOverride" in record, override=manual, expected=state)
        require(self.selected() == owner and ui == disk == expected and record.get("draftTemplate") == TEMPLATE
                and record.get("draftTemplateTitle") == "夜景", "slot_or_template_loss")
        if state in ("initial", "manual"):
            target = INITIAL if state == "initial" else MANUAL[owner]
            require(manual == target and target in assembled, "wrong_manual_prompt")
        elif state == "blank" and not self.reference:
            require(manual == "" and assembled == "", "blank_not_preserved")
        else:
            require(manual is None and TEMPLATE in assembled and all(v in assembled for v in expected.values())
                    and not any(v in assembled for v in (INITIAL, *MANUAL.values())), "wrong_assembled_text")
            if state == "normal":
                if self.normal is None:
                    self.normal = assembled
                require(assembled == self.normal, "normal_template_changed")
            elif state == "blank":
                require(self.reference and assembled == self.normal, "old_fallback_not_observed")
            else:
                require(state == "reassembled" and SLOTS["extraAction"] not in assembled, "stale_slot_in_prompt")
        return assembled

    def blank(self, owner, replacement):
        self.switch(owner)
        self.expand(owner, self.slots("before-manual", owner, "initial"))
        self.c.set_value(EDITOR, MANUAL[owner])
        run.wait_value(self.c, EDITOR, MANUAL[owner])
        self.close_editor()
        current = self.slots("manual-saved", owner, "manual")
        original = self.expand(owner, current)
        selected = self.c.select_text(EDITOR)
        span = self.c.req("text-selection", EDITOR)
        require(selected["selectedLength"] == selected["length"] > 0 and span["start"] == 0
                and span["selected"] == original, "not_fully_selected")
        self.c.set_value(EDITOR, replacement)
        run.wait_value(self.c, EDITOR, replacement)
        self.note("select-all-and-replace", id=owner, length=span["length"], replacement=replacement)
        self.close_editor()
        self.slots("blank-saved", owner, "blank")
        self.switch("A")
        self.switch(owner)
        self.expand(owner, self.slots("blank-after-switch", owner, "blank"))
        self.close_editor()
        self.slots("blank-after-inspection", owner, "blank")

    def plain_empty(self, step):
        visible = self.wait(lambda: next((k for k in (PLAIN, HOME) if k in self.bounds()), None),
                            "plain_or_home_editor_missing")
        record = self.saved("spaces")
        value = self.value(visible)
        assembled = self.c.req("video-plan")["assembled"] if visible == PLAIN else None
        left = [name for name in SLOTS if record.get(name)]
        self.note(step, id="spaces", selected=self.selected(), input=visible, text=value, prompt=record.get(DRAFT),
                  assembled=assembled, remainingSlots=left, template=record.get("draftTemplate"),
                  override=record.get("assembledOverride"))
        require(self.selected() == "spaces" and value == "" and (visible == HOME or assembled == "")
                and not record.get(DRAFT) and not record.get("draftTemplate") and not record.get("assembledOverride")
                and CLEAR not in self.bounds(), "clearing_template_revived_prompt")
        require(not left, "old_slot_content_left_in_history")

    def exercise(self):
        self.open_app(True)
        self.switch("template")
        self.expand("template", self.slots("never-edited", "template", "normal"))
        self.close_editor()
        self.slots("unchanged-editor-closed", "template", "normal")
        self.blank("slots", "")
        self.blank("spaces", "   ")
        self.switch("slots")
        self.close_app("slots")
        self.open_app(False)
        for owner in ("slots", "spaces"):
            if owner != "slots":
                self.switch(owner)
            # Retain the reference's original entry order. In the candidate neither
            # the summary nor the toolbar can hide the loss of the other entry.
            choices = EXPAND if self.reference else (PREVIEW,) if owner == "slots" else TOOLBAR
            self.expand(owner, self.slots("after-restart", owner, "blank"), choices=choices)
            self.close_editor()
        if not self.reference:
            self.wait(lambda: self.hit((CLEAR,)), "template_removal_not_reachable")
            self.c.click(CLEAR)
            self.plain_empty("template-removed")
            self.switch("A")
            self.switch("spaces")
            self.plain_empty("removed-after-switch")
            self.switch("slots")
            self.slots("before-real-slot-change", "slots", "blank")
            self.c.set_value(BOXES["extraAction"], NEW_ACTION)
            run.wait_value(self.c, BOXES["extraAction"], NEW_ACTION)
            self.switch("A")
            self.switch("slots")
            self.expand("slots", self.slots("real-slot-change", "slots", "reassembled"))
            self.close_editor()
        self.switch("template")
        self.slots("normal-control-final", "template", "normal")
        self.close_app("template")
        require(len(self.report["launches"]) == 2 and all(row["normalExit"] for row in self.report["launches"]),
                "incomplete_restart")


def run_roundtrip(exe, out, *, reference=False):
    exe, out = Path(exe).resolve(strict=True), Path(out).resolve()
    appdata = Path(os.environ["LOCALAPPDATA"]).resolve()
    for path in (exe, out):
        roots = (appdata / "Local AI", appdata / "Programs/Local AI", Path(path.anchor) / "Local AI")
        require(path.drive and not path.drive.startswith("\\")
                and not any(path.is_relative_to(p) for p in roots), "private_paths_required")
    require(exe.name == "QwenLocalChat.WinUI.exe" and not out.is_relative_to(exe.parent)
            and not any(p.with_suffix(".dat").is_file() for p in exe.parent.glob("unins[0-9][0-9][0-9].exe")),
            "staged_copy_required")
    out.mkdir(parents=True, exist_ok=False)
    receipt = out / "receipt.json"
    report = dict(status="RUNNING", reference109=reference, operation="identity", launches=[], steps=[],
                  blankPromptVerified=False, activated=[])
    try:
        require(__debug__, "optimized_interpreter")
        here = Path(__file__).resolve().parent
        require(run.HERE == here and Path(recall.__file__).resolve().parent == here, "wrong_probe_directory")
        sources = [Path(__file__), Path(recall.__file__), Path(run.__file__), run.HOOK,
                   here / "operations.py", here / "window_layout.py", here / "fixtures/video-model-profiles.json"]
        report["target"] = identity(exe, reference)
        report["probes"] = {p.name: digest(p) for p in sources}
        report["operation"] = "private-desktop"
        run.put(receipt, report)
        name = "LocalAIBlankPrompt" + uuid.uuid4().hex
        desk = run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)
        try:
            with tempfile.TemporaryDirectory(prefix="blank-video-", dir=out) as folder:
                root = Path(folder).resolve(strict=True)
                require(root.parent == out, "redirected_private_root")
                client = EditorClient(exe, root, False, desktop=(name, desk))
                client.activated = report["activated"]
                client.extra_env.update(LOCAL_AI_USER_ROOT=str(root / "test-user"), LOCAL_AI_RELEASE_TEST="0",
                                        NO_PROXY="127.0.0.1")
                client.preserve_reading = True
                try:
                    Check(client, report).exercise()
                finally:
                    client.stop()
        finally:
            run.close_desktop(desk)
        report["operation"] = "recheck"
        require(not root.exists() and identity(exe, reference) == report["target"]
                and {p.name: digest(p) for p in sources} == report["probes"], "inputs_changed_or_fixture_left")
        report.update(status="OBSERVED" if reference else "PASS", temporaryRootReleased=True,
                      operation="complete", blankPromptVerified=not reference, oldFallbackObserved=reference)
    except (Exception, KeyboardInterrupt) as exc:
        report.update(status="FAIL", reason=str(exc) if isinstance(exc, CheckError) else type(exc).__name__,
                      location=[(Path(f.filename).name, f.name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)])
    run.put(receipt, report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reference-109", action="store_true")
    args = parser.parse_args(argv)
    result = run_roundtrip(args.exe, args.out, reference=args.reference_109)
    print(result["status"], result["operation"], result.get("reason", ""))
    return 0 if result["status"] in ("PASS", "OBSERVED") else 1


if __name__ == "__main__":
    raise SystemExit(main())
