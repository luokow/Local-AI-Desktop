"""Isolated WinUI recovery of two edits with the same question ID.

--exe STAGED_110 --out NEW_DIR verifies the repair. Add --reference-109 and
use STAGED_109 to record the old behavior. Neither run sends a message.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import tempfile
import traceback
import uuid

import chat_api_catalog as catalog
from chat_api_catalog import require


BASE, TARGET = "1.0.14.109", "1.0.14.110"
TURN, TITLE, FILE = "t", "同名测试", "同名.txt"
PAIRS = {"A": [("甲问渡船几点到", "渡船九点到"), ("甲问码头在哪里", "码头在东岸")],
         "B": [("乙问哪天出发", "星期三出发")]}
FOOTER = {"A": "甲的底部独立草稿", "B": "乙的底部独立草稿"}
MODIFIED, SAVED = "乙修改后的未发提问", "乙修改后的底部草稿"
DRAFT = {"A": "甲未发修改", "B": "乙未发修改"}
RETRY = {"A": "甲失败重试", "B": "乙失败重试"}
EDIT, INPUT, NOTICE = "EditUserMessageInput", "MessageInput", "ChatWorkspaceStatus"
PREVIEW, TEXT, CLOSE = "PreviewEditFile", "ExpandedEditorText", "ExpandedEditorCloseButton"
CANCEL, REGENERATE = "CancelEditUserMessageButton", "RegenerateUserMessageButton"


def snapshot(prompt, body):
    # ChatAttachmentComposer writes CRLF on Windows. Slice offsets are UTF-16 units.
    prefix = f'{prompt}\r\n\r\n<attached_file name="{FILE}">\r\n'
    part = dict(name=FILE, offset=len(prefix.encode("utf-16-le")) // 2,
                length=len(body.encode("utf-16-le")) // 2, truncated=False)
    return dict(turnId=TURN, message=prefix + body + "\r\n</attached_file>",
                sources=dict(prompt=prompt, files=[part]))


def question(key, prompt):
    return dict(turnId=TURN, prompt=prompt, sourcesChanged=True,
                replacement=snapshot(prompt, DRAFT[key] + "的附件正文"))


def seed():
    rows = []
    for key, turns in PAIRS.items():
        history, transcript = [], []
        for prompt, answer in turns:
            sent = snapshot(prompt, prompt + "的附件正文")
            history.extend([dict(role="user", content=sent["message"], sources=sent["sources"], turnId=TURN),
                            dict(role="assistant", content=answer, turnId=TURN)])
            transcript.extend([dict(label="你", text=prompt + "\r\n\r\n附件：" + FILE, turnId=TURN),
                               dict(label="AI", text=answer, turnId=TURN)])
        rows.append(dict(id=key, title=TITLE, isDefaultTitle=False, history=history, transcript=transcript,
                         draftInput=FOOTER[key], questionDraft=question(key, DRAFT[key]),
                         retryEdit=snapshot(RETRY[key], RETRY[key] + "的附件正文")))
    return dict(version=1, activeId="A", sessions=rows)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def edit_state(obj, expected):
    return "absent" if obj is None else "intact" if obj == expected else "changed"


class Journey:
    def __init__(self, api, client, report, receipt):
        self.api, self.c, self.report, self.receipt = api, client, report, receipt
        self.reference = report["reference109"]
        self.root = client.dir
        self.path = self.root / "local-chat/data/sessions.json"
        self.doc = seed()
        api.run.put(self.path, self.doc)
        self.original = self.path.read_bytes()
        self.backup_stamp = None
        self.report["inputSha256"] = digest(self.original)
        self.edited = self.typed = False
        self.stage("seeded")

    def stage(self, name):
        self.report["stage"] = name
        self.api.run.put(self.receipt, self.report)

    def owner(self):
        return self.c.req("selected", "SessionPicker")["id"]

    def value(self, key):
        return self.c.req("value", key)["value"]

    def ids(self):
        return self.c.req("rects")["bounds"]

    def idle(self):
        settings = self.api.run.get(self.path.with_name("settings.json"))
        require(settings["startup_model"] == "none" and settings["use_memos"] is False
                and settings["save_chat_logs"] is False, "non_private_startup")
        markers = ("enable-model-fixture", "chat-request-body.json", "chat-request-received",
                   "chat-service-requests.txt", "error.txt", "unhandled.txt",
                   "local-chat/data/chat-api.bin", "local-chat/data/video-job-runtime.json")
        require(not any((self.root / f).exists() for f in markers) and not list(self.root.glob("listener-*.pid")),
                "service_request_or_client_error")
        self.report["offline"] = dict(startupModel="none", memos=False, serviceMarkersAbsent=True,
                                      chatRequestMarkersAbsent=True, submissionActionsAllowed=False)

    def storage(self, name, expected_owner):
        self.idle()
        raw = self.path.read_bytes()
        document = json.loads(raw)
        rows = {r["id"]: r for r in document["sessions"]}
        require(len(document["sessions"]) == 2 and set(rows) == {"A", "B"}, "unexpected_sessions")
        backups = list(self.path.parent.glob("sessions.json.ambiguous-*"))
        corrupt = list(self.path.parent.glob("sessions.json.corrupt*"))
        require(all(p.is_file() and p.resolve() == p and p.parent == self.path.parent for p in backups),
                "unsafe_preservation_file")
        same = len(backups) == 1 and backups[0].read_bytes() == self.original
        stable = False
        if same:
            stat = backups[0].stat()
            stamp = (backups[0].name, stat.st_ino, stat.st_mtime_ns)
            if self.backup_stamp is None:
                self.backup_stamp = stamp
            stable = stamp == self.backup_stamp
        backup = dict(count=len(backups), identical=same, stable=stable, corrupt=len(corrupt),
                      sha256=catalog.digest(backups[0]) if len(backups) == 1 else None)
        self.report["backup"] = backup
        state = dict(stage=name, active=document["activeId"], fileSha256=digest(raw), backup=backup, sessions={})
        self.report["checks"].append(state)
        for original in self.doc["sessions"]:
            key = original["id"]
            row = rows[key]
            new_edit = key == "B" and self.edited
            draft = question(key, MODIFIED) if new_edit else original["questionDraft"]
            footer = SAVED if key == "B" and self.typed else FOOTER[key]
            state["sessions"][key] = dict(
                titleMatched=row.get("title") == TITLE,
                historyMatched=row.get("history") == original["history"],
                transcriptMatched=row.get("transcript") == original["transcript"],
                questionDraft=edit_state(row.get("questionDraft"), draft),
                retryEdit=edit_state(row.get("retryEdit"), original["retryEdit"]),
                footerMatched=row.get("draftInput") == footer,
                extraRecovery=bool(row.get("pendingRecoveries") or row.get("draftAttachmentPaths")),
                edited=new_edit)
        self.api.run.put(self.receipt, self.report)
        require(not corrupt, "history_marked_corrupt")
        if self.reference:
            return
        require(same and stable and backups[0].name == "sessions.json.ambiguous-" + self.report["inputSha256"],
                "missing_replaced_or_duplicate_backup")
        require(state["active"] == expected_owner, "wrong_saved_owner")
        for key, data in state["sessions"].items():
            require(data["historyMatched"] and data["transcriptMatched"] and data["titleMatched"]
                    and data["footerMatched"] and not data["extraRecovery"], "saved_content_changed_" + key)
            # The first read can leave the original file untouched until the first save.
            expected = "intact" if key == "B" or (name == "initial-A" and raw == self.original) else "absent"
            require(data["questionDraft"] == data["retryEdit"] == expected, "wrong_saved_edits_" + key)

    def start(self, expected):
        self.stage("start-" + expected)
        self.idle()
        c, run = self.c, self.api.run
        catalog.validate_fixture(c, self.root, run)
        c.start()
        pid = run.proc.GetProcessId(c.process)
        require(c.hwnd in c.desk.EnumDesktopWindows()
                and run.proc.GetWindowThreadProcessId(c.hwnd)[1] == pid
                and Path(run.proc.GetModuleFileNameEx(c.process, 0)).resolve() == c.exe
                and run.gui.GetClassName(c.hwnd) == "WinUIDesktopWin32WindowClass", "wrong_window")
        launch = dict(pid=pid, hwnd=c.hwnd, version=self.report["expectedCandidateVersion"], normalExit=False)
        self.report["launches"].append(launch)
        self.api.wait_for_workspace(c)
        c.resize(1160, 1100, allow_offscreen=True)
        self.api.wait(lambda: INPUT in self.ids() and self.owner() in PAIRS, "seed_not_restored", 12)
        require(c.req("foreground-test-window")["hwnd"] == c.hwnd, "wrong_hook_window")
        launch["restored"] = self.owner()
        require(self.reference or launch["restored"] == expected, "wrong_startup_session")
        return launch["restored"]

    def close(self, name):
        self.stage("closing-" + name)
        launch = self.report["launches"][-1]
        require(self.c.hwnd == launch["hwnd"] and self.c.hwnd in self.c.desk.EnumDesktopWindows()
                and self.api.run.proc.GetWindowThreadProcessId(self.c.hwnd)[1] == launch["pid"], "wrong_close_owner")
        self.api.normal_close(self.c)  # WM_CLOSE, normal confirmation, wait for exit code zero.
        launch["normalExit"] = True
        self.storage(name, "B")

    def notice(self):
        # NoticeText's AutomationId takes priority over its XAML name.
        value = self.value(NOTICE) if NOTICE in self.ids() else ""
        return dict(visible=bool(value), duplicate="重号" in value or "duplicate" in value.lower(),
                    location="sessions.json.ambiguous-" in value.lower())

    def preview(self, expected):
        self.api.click(self.c, PREVIEW)
        self.api.wait(lambda: TEXT in self.ids() and CLOSE in self.ids(), "preview_not_open")
        value = self.value(TEXT)
        readonly = self.c.info(TEXT)["readOnly"]
        self.api.click(self.c, CLOSE)
        self.api.wait(lambda: TEXT not in self.ids(), "preview_not_closed")
        return dict(readOnly=readonly, bodyMatched=value == expected,
                    bodySha256=digest(value.encode("utf-8")))

    def visible_history(self, key, viewport):
        texts = [text for pair in PAIRS[key] for text in pair]
        seen = [False] * len(texts)
        for side in (None, "top", "bottom"):
            if side:
                self.c.req("scroll-transcript-" + side)
            for i, text in enumerate(texts):
                if not seen[i]:
                    seen[i] = catalog.in_transcript(self.c.req("text-bounds", "", text), viewport)
            if self.reference or key != "A" or all(seen):
                break
        return seen

    def view(self, name, key):
        self.stage(name)
        if self.owner() != key:
            self.c.select("SessionPicker", key)
        self.api.wait(lambda: self.owner() == key and INPUT in self.ids(), "cannot_select_" + key)
        self.api.wait(lambda: "TranscriptList" in self.ids(), "transcript_not_laid_out")
        if name == "initial-A" and not self.reference:
            self.api.wait(lambda: self.notice()["location"], "missing_preservation_path")
        if key == "B" and not self.reference:
            self.api.wait(lambda: EDIT in self.ids() and PREVIEW in self.ids(), "normal_edit_not_restored")
        # A dictionary of AutomationIds collapses repeated editing rows. Count every
        # realized Cancel/Regenerate pair, including both rows of the .109 failure.
        bounds = self.ids()
        peers = [p["id"] for p in self.c.req("visual-peers")]
        edits, retry = peers.count(CANCEL), peers.count(REGENERATE)
        value = self.value(EDIT) if EDIT in bounds else None
        expected = MODIFIED if key == "B" and self.edited else DRAFT[key]
        owner = next((k for k, text in {**DRAFT, "retry-A": RETRY["A"], "retry-B": RETRY["B"],
                                       "updated-B": MODIFIED}.items() if text == value), None)
        status = self.notice()
        visible = self.visible_history(key, bounds.get("TranscriptList"))
        ui = dict(stage=name, owner=key, editPresent=EDIT in bounds, editingRows=edits,
                  regenerateRows=retry, doubleAttached=edits == retry == 2, attachedText=owner,
                  previewButtons=peers.count(PREVIEW), historyVisible=visible, notice=status,
                  footerMatched=self.value(INPUT) == (SAVED if key == "B" and self.typed else FOOTER[key]))
        self.report["views"].append(ui)
        self.api.run.put(self.receipt, self.report)
        require("AnimatedReplySignal" not in bounds, "unexpected_generation")
        if key == "B" and PREVIEW in bounds:
            ui["attachment"] = self.preview(DRAFT["B"] + "的附件正文")
        self.storage(name, key)
        if self.reference:
            return
        if name == "reopened-B":
            require(not status["location"] and not status["duplicate"], "repeated_preservation_notice")
        require(ui["footerMatched"], "wrong_ui_composer_" + key)
        if key == "A":
            require(value is None and edits == retry == ui["previewButtons"] == 0
                    and {CANCEL, REGENERATE, PREVIEW, EDIT}.isdisjoint(bounds), "ambiguous_edit_attached")
            require(all(visible), "missing_original_question_or_answer")
            if name == "initial-A":
                require(status["visible"] and status["duplicate"] and status["location"], "missing_preservation_notice")
        else:
            require(edits == retry == ui["previewButtons"] == 1 and value == expected
                    and ui["attachment"]["readOnly"] and ui["attachment"]["bodyMatched"],
                    "sibling_edit_or_attachment_changed")

    def exercise(self):
        self.start("A")
        self.view("initial-A", "A")
        self.view("original-B", "B")
        self.stage("modify-B-without-sending")
        if EDIT in self.ids():
            field = self.c.info(EDIT)
            require(field["enabled"] and not field["readOnly"], "sibling_edit_not_writable")
            self.c.set_value(EDIT, MODIFIED)
            self.api.wait(lambda: self.value(EDIT) == MODIFIED, "sibling_edit_not_applied")
            self.edited = True
        field = self.c.info(INPUT)
        require(field["enabled"] and not field["readOnly"], "sibling_footer_not_writable")
        self.c.set_value(INPUT, SAVED)
        self.api.wait(lambda: self.value(INPUT) == SAVED, "sibling_footer_not_applied")
        self.typed = True
        self.view("after-edit-A", "A")
        self.view("before-close-B", "B")
        self.close("first-exit")
        self.start("B")
        self.view("reopened-B", "B")
        self.view("reopened-A", "A")
        self.view("final-B", "B")
        self.close("second-exit")
        require(len(self.report["launches"]) == 2 and all(p["normalExit"] for p in self.report["launches"]),
                "incomplete_restart")
        require(self.reference or self.edited and self.typed, "missing_draft_change")


def exercise(api, exe, root, report, receipt):
    run = api.run

    class OfflineClient(api.PrivateClient):
        def req(self, action, id="", value=None):
            read = {"workspace-ready", "foreground-test-window", "selected", "value", "info", "rects",
                    "interactive-rects", "visual-peers", "text-bounds", "scroll-transcript-top",
                    "scroll-transcript-bottom"}
            require(action in read
                    or action == "select" and id == "SessionPicker" and value in PAIRS
                    or action == "set" and (id, value) in ((EDIT, MODIFIED), (INPUT, SAVED))
                    or action == "click" and id in (PREVIEW, CLOSE, "CloseKeepModelButton"),
                    "unexpected_hook_action")
            return super().req(action, id, value)

    with ExitStack() as stack:
        name = "PrivateAmbiguousDraft" + uuid.uuid4().hex
        desktop = run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)
        stack.callback(run.close_desktop, desktop)
        client = OfflineClient(exe, root, False, desktop=(name, desktop))
        stack.callback(client.stop)
        client.prepare_fixture()
        catalog.validate_fixture(client, root, run)
        # Reuse the offline profile and isolated settings. No listener or model fixture.
        api.seed(root)
        (root / "local-chat/data/ui-language.txt").write_text("zh-CN", encoding="utf-8")
        Journey(api, client, report, receipt).exercise()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reference-109", action="store_true")
    args = parser.parse_args(argv)
    version = BASE if args.reference_109 else TARGET
    report = dict(status="RUNNING", stage="preflight", reference109=args.reference_109,
                  expectedCandidateVersion=version, ambiguousDraftVerified=False,
                  launches=[], checks=[], views=[], temporaryRootReleased=False)
    receipt = api = None
    try:
        require(__debug__, "optimized_interpreter")
        out = catalog.single_output(parser, args)
        exe = catalog.single_candidate(args.exe, out)
        out.mkdir(parents=True, exist_ok=False)
        receipt = out / "receipt.json"
        here = Path(__file__).resolve().parent
        require(Path(catalog.__file__).resolve() == here / "chat_api_catalog.py", "wrong_catalog")
        api = catalog.load_helpers(here)
        report["target"] = catalog.artifact(api, exe, version)
        files = [Path(__file__), Path(catalog.__file__), Path(api.__file__), Path(api.run.__file__),
                 api.run.HOOK, here / "operations.py", here / "window_layout.py"]
        report["probes"] = {p.name: catalog.digest(p) for p in files}
        api.run.put(receipt, report)
        with tempfile.TemporaryDirectory(prefix="private-draft-", dir=out) as folder:
            root = Path(folder).resolve(strict=True)
            require(root.parent == out, "unsafe_fixture_root")
            exercise(api, exe, root, report, receipt)
        report["stage"] = "recheck"
        require(not root.exists() and catalog.artifact(api, exe, version) == report["target"]
                and {p.name: catalog.digest(p) for p in files} == report["probes"], "inputs_or_cleanup")
        report.update(stage="complete", temporaryRootReleased=True,
                      status="OBSERVED" if args.reference_109 else "PASS",
                      ambiguousDraftVerified=not args.reference_109)
    except (Exception, KeyboardInterrupt) as exc:
        safe = isinstance(exc, catalog.CheckError) or api is not None and isinstance(exc, api.ProbeError)
        report.update(status="FAIL", reason=str(exc) if safe else type(exc).__name__,
                      location=[(Path(f.filename).name, f.name, f.lineno)
                                for f in traceback.extract_tb(exc.__traceback__)])
    if receipt is not None:
        receipt.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(report["status"], report["stage"], report.get("reason", ""))
    return 0 if report["status"] in ("PASS", "OBSERVED") else 1


if __name__ == "__main__":
    raise SystemExit(main())
