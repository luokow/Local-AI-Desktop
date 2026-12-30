"""Private WinUI test of API quick switching and an unavailable session file.

Place beside chat_api.py and model_quick_switch.py. Run with --exe STAGED_EXE
--out NEW_DIRECTORY. Uses only isolated synthetic inputs and loopback receivers.
Pass --candidate-version for .109, .110, .111 or .113. The default is 1.0.14.108.
--expect-duplicate stops at a confirmed pre-fix .108 duplicate. It never verifies a release.
"""
import argparse
from contextlib import ExitStack, contextmanager
import hashlib
import json
from pathlib import Path
import re
import tempfile
import traceback
import uuid

import win32con as con
import win32file

import chat_api as api
import chat_api_catalog as catalog
from chat_api import require, wait
import model_quick_switch as quick
import run


NAME = "同名网关"
PRIMARY = api.MODEL
SECONDARY = api.MODEL + "-second"
DUPLICATE = "B1-duplicate"
MODELS = {"A1": PRIMARY, "A2": SECONDARY, "B1": PRIMARY, "B2": SECONDARY, DUPLICATE: PRIMARY}
ITEM = {"A1": "QuickChatApi_0_0", "A2": "QuickChatApi_0_1",
        "B1": "QuickChatApi_1_0", "B2": "QuickChatApi_1_1",
        DUPLICATE: "QuickChatApi_2_0",
        "local": "QuickChatApi_Local", "edit": "QuickChatApi_Settings"}
SERVICE, MODEL = "ChatApiServicePicker", "ChatApiModelPicker"
RESET = "ChatApiResetDraft"
PARTIAL = {
    "连接可用，但此对话未切换。请检查会话文件后再试。": "zh",
    "The connection is available. This chat did not switch. Check the chat file and retry.": "en",
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ExactRequest(api.Handler):
    """Keep the stock fail-closed socket counter. Match each actual model independently."""
    def do_POST(self):
        self.close_connection = True
        server = self.server
        row, expected = server.current
        if expected is None:
            return
        messages, answer = expected
        body = json.loads(api.read_body(self), object_pairs_hook=api.distinct_fields)
        other = [v for k, v in self.headers.items() if k.lower() != "authorization"]
        row.update(
            route=self.path == api.CHAT_PATH and self.headers.get_all("Host") == [server.authority],
            auth=self.headers.get_all("Authorization") == ["Bearer " + api.KEYS[server.site]],
            clean=not any(k in self.headers for k in ("api-key", "x-api-key", "x-goog-api-key", "proxy-authorization", "cookie"))
                  and not any(token in v for v in other for token in
                              (*api.KEYS.values(), api.OLD_FILE, api.OLD_BODY, api.OLD_REPLY, api.RULE,
                               api.SIBLING, api.LOCAL_FIRST, api.MEMORY_ID, api.OLD_QUESTION)),
            model=body.get("model") == server.expected_model,
            messages=body.get("messages") == messages,
            defaults=set(body) == {"stream", "model", "messages"} and body.get("stream") is False,
        )
        if not all(row.values()):
            self.send_response(400)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        data = json.dumps({"choices": [{"index": 0, "message": {"role": "assistant", "content": answer},
                                        "finish_reason": "stop"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)
        row["answered"] = True


@contextmanager
def deny_replace(path):
    # Share reads with Local AI, deny both write and delete/rename on this specific file.
    handle = win32file.CreateFile(str(path), con.GENERIC_READ, con.FILE_SHARE_READ, None,
                                  con.OPEN_EXISTING, con.FILE_ATTRIBUTE_NORMAL, None)
    try:
        yield
    finally:
        handle.Close()


def stage_fixture(root):
    settings = api.seed(root)
    doc = api.sessions(root)
    owner = api.chat(doc, "A")
    api.chat(doc, "untouched")["draftAttachmentPaths"] = owner.pop("draftAttachmentPaths")
    owner["draftInput"] = ""
    run.put(root / "local-chat/data/sessions.json", doc)
    return settings


def checked_rows(report, calls):
    for site in ("A", "B"):
        rows = report[site]
        require(len(rows) == sum(alias[0] == site for alias, _, _ in calls)
                and all(item.get("answered") and all(item.values()) for item in rows), "unexpected_api_" + site)


class Scenario:
    def __init__(self, root, client, servers, settings, profiles, report):
        self.root, self.client, self.servers = root, client, servers
        self.settings, self.profiles, self.report = settings, profiles, report
        self.data = root / "local-chat/data"
        self.sessions = self.data / "sessions.json"
        self.vault = self.data / "chat-api.bin"
        self.catalog = []
        self.scope = {"local": None}
        self.calls = []

    def begin(self, stage):
        self.report["stage"] = stage
        run.put(self.root.parent / "receipt.json", self.report)

    def route_words(self, alias):
        service, _ = ITEM[alias].removeprefix("QuickChatApi_").split("_")
        return ["API", f"{int(service) + 1}.", NAME, MODELS[alias], self.servers[alias[0]].authority]

    def check(self, alias, *, first=False, closed=False):
        doc = api.sessions(self.root)
        owner, sibling = api.chat(doc, "A"), api.chat(doc, "untouched")
        require(len(doc["sessions"]) == 2 and doc["activeId"] == "A" and owner["memosSessionId"] == api.MEMORY_ID
                and not owner.get("draftInput") and not owner.get("draftAttachmentPaths")
                and any(r.get("instruction") == api.RULE for r in doc["chatRules"]), "main_session_changed")
        require(sibling.get("draftInput") == api.SIBLING and sibling.get("apiScopeId") is None
                and sibling.get("draftAttachmentPaths") == [str(self.root / api.OLD_FILE)]
                and not sibling.get("history") and (self.root / api.OLD_FILE).read_text(encoding="utf-8") == api.OLD_BODY,
                "untouched_draft_or_file_changed")
        actual = owner.get("apiScopeId")
        if first:
            require(alias not in self.scope and isinstance(actual, str) and re.fullmatch("[0-9a-f]{32}", actual)
                    and actual not in self.scope.values(), "missing_or_reused_scope_" + alias)
            self.scope[alias] = actual
        require(actual == self.scope[alias], "wrong_saved_selection_" + alias)
        history = owner["history"]
        require(len(history) == 2 + 2 * len(self.calls)
                and [r["content"] for r in history[:2]] == [api.OLD_QUESTION, api.OLD_REPLY]
                and all(not r.get("apiScopeId") for r in history[:2]), "history_count_or_origin")
        seen = set()
        for i, (route, question, answer) in enumerate(self.calls):
            q, a = history[2 + 2*i : 4 + 2*i]
            require((q["role"], a["role"], q["content"], a["content"]) == ("user", "assistant", question, answer)
                    and q.get("turnId") and q["turnId"] == a.get("turnId") and q["turnId"] not in seen
                    and q.get("apiScopeId") == a.get("apiScopeId") == self.scope[route], "committed_pair_mismatch")
            seen.add(q["turnId"])
        current = run.get(self.data / "settings.json")
        require(all(current.get(k) == v for k, v in self.settings.items())
                and all(run.get(f) == v for f, v in self.profiles.items()), "local_or_translation_profile_changed")
        for path in (self.sessions, self.data / "settings.json", self.vault):
            if path == self.vault and not self.catalog:
                require(not path.exists(), "initial_vault_present")
                continue
            raw = path.read_bytes()
            for secret in api.KEYS.values():
                require(all(secret.encode(enc) not in raw for enc in ("utf-8", "utf-16le")), "plaintext_key")
        require(not list(self.data.glob("sessions.json.*.tmp")) and not list(self.data.glob("chat-api.bin.*.tmp"))
                and not (self.data / "chat-api.bin.lock").exists(), "unreleased_update_file")
        require(api.local_counts(self.root, self.report["local"]) == (0, 0), "unexpected_local_generation")
        checked_rows(self.report, self.calls)
        if not closed:
            client = self.client
            api.selected(client)
            def correct():
                name = client.info("ComposerModelButton")["accessibleName"] or ""
                label = client.info("SendButton")["accessibleName"] or ""
                if alias == "local":
                    return "API" not in label and not name.startswith("API ")
                return "API" in label and name.split() == self.route_words(alias)
            wait(correct, "wrong_composer_route_" + alias)
        self.report["checks"].append(dict(stage=self.report["stage"], selection=alias,
            scopeSha256=hashlib.sha256(actual.encode()).hexdigest() if actual else None,
            sessionSha256=digest(self.sessions), vaultSha256=digest(self.vault) if self.catalog else None,
            deliveries=[x[0] for x in self.calls], closed=closed, siblingAndAttachmentIntact=True,
            noLeftoverWriteFilesOrPlaintextKey=True))
        run.put(self.root.parent / "receipt.json", self.report)

    def launch(self, alias):
        self.begin("launch-" + alias)
        client = self.client
        client.start()
        api.wait_for_workspace(client)
        client.resize(1110, 810)
        latest = self.calls[-1][2] if self.calls else api.OLD_REPLY
        wait(lambda: api.INPUT in api.bounds(client) and client.req("selected", "SessionPicker")["id"] == "A"
             and client.req("contains", latest)["contains"], "synthetic_chat_not_loaded")
        self.report["launches"].append(dict(pid=run.proc.GetProcessId(client.process), hwnd=client.hwnd))
        self.check(alias)

    def close(self, alias):
        self.begin("close-" + alias)
        api.normal_close(self.client)
        self.report["launches"][-1]["normalExit"] = True
        self.check(alias, closed=True)

    def menu(self, current, target):
        """Read the native popup before invoking anything. A disabled menu alone is insufficient."""
        c = self.client
        require(api.selected(c) == "A" and ITEM["edit"] not in api.bounds(c), "unexpected_open_menu")
        previous = len(getattr(c, "quick_menu_routes", []))
        quick.open_quick_menu(c, ITEM["edit"])
        require(len(getattr(c, "quick_menu_routes", [])) == previous + 1, "menu_not_opened_by_this_action")
        expected = [*self.catalog, "edit"]
        if current != "local":
            expected.append("local")
        wait(lambda: {ITEM[k] for k in expected} <= api.bounds(c).keys(), "menu_incomplete")
        ids = {key for key in api.bounds(c) if key.startswith("QuickChatApi_")}
        require(ids == {ITEM[k] for k in expected}, "duplicate_or_missing_quick_entry")
        observed = []
        for key in expected:
            info = c.info(ITEM[key])
            require(info["control"] == "MenuFlyoutItem" and info["enabled"] == (key != current),
                    "wrong_menu_selection_" + key)
            if key in MODELS:
                words = (info.get("label") or "").split()
                require(words == self.route_words(key), "wrong_menu_target_" + key)
                selected = (info.get("accessibleName") or "").split() in (
                    ["当前连接", *words], ["Current", "connection", *words])
                require(selected == (key == current), "wrong_menu_marker_" + key)
                observed.append(dict(id=ITEM[key], label=" ".join(words), selected=selected, enabled=info["enabled"]))
        self.report["menus"].append(dict(stage=self.report["stage"], items=expected, current=current,
                                          clicked=target, route=c.quick_menu_routes[-1], observed=observed))
        if target is None:
            c.req("close-flyout", "ComposerModelButton")
        else:
            require(target in expected and target != current, "invalid_menu_action")
            c.click(ITEM[target])
        wait(lambda: ITEM["edit"] not in api.bounds(c), "menu_did_not_close")
        if target == "edit":
            wait(lambda: "ChatApiCancel" in api.bounds(c), "manage_did_not_open")

    def switch(self, current, target, *, first=False):
        self.begin("quick-" + current + "-to-" + target)
        before = digest(self.vault)
        self.menu(current, target)
        self.check(target, first=first)
        require(digest(self.vault) == before, "switch_rewrote_catalog")

    def popup(self, control, requested, actual):
        c = self.client
        observed = c.popup_select(control, requested)
        require(observed["popupOpened"] and observed["route"] == "uia-popup-selection-item"
                and not c.info(control)["expanded"], "no_popup_choice")
        # The hook reads the picker after the change handler. A dirty draft can
        # restore the original item, even though a different item was invoked.
        selected = observed["selected"]
        final = c.req("selected", control).get("id")
        require(selected in (None, "0", "1") and final in (None, "0", "1"), "unexpected_popup_choice")
        self.report["popups"].append(dict(stage=self.report["stage"], control=control,
            requested=requested, selected=selected, final=final, closedBySelection=observed["closedBySelection"],
            forcedTestCollapse=observed["forcedTestCollapse"]))
        require(selected == actual and final == actual, "popup_target_not_preserved_" + control)

    def picker(self, alias):
        c = self.client
        service, model = ITEM[alias].removeprefix("QuickChatApi_").split("_")
        require(c.req("selected", SERVICE)["id"] == service and c.req("selected", MODEL)["id"] == model
                and api.value(c, "ChatApiModel") == MODELS[alias]
                and api.value(c, "ChatApiAddress") == self.servers[alias[0]].address + "/chat/completions",
                "wrong_editor_target_" + alias)

    def end_editor(self, action):
        api.click(self.client, action)
        wait(lambda: {"ChatApiCancel", "CloseSettingsButton"}.isdisjoint(api.bounds(self.client)),
             "editor_did_not_finish_" + action)

    def new_service(self, alias):
        self.begin("save-service-" + alias)
        c, server = self.client, self.servers[alias[0]]
        if alias == "A1":
            api.editor(c)
        else:
            self.menu("A1", "edit")
            self.picker("A1")
            api.click(c, "ChatApiNewService")
            api.reject_empty(c, server, "")
        c.set_value("ChatApiName", NAME)
        api.address(c, server)
        require(c.req("fixture-chat-api-key", "ChatApiKey", server.site) is True, "fixture_key_rejected")
        if alias == "B1":
            self.retry_new_service()
            return
        self.end_editor("ChatApiApply")
        self.catalog.append(alias)
        self.check(alias, first=True)

    def apply_locked(self, current, alias):
        c = self.client
        previous, old = digest(self.sessions), digest(self.vault)
        api.click(c, "ChatApiApply")
        wait(lambda: "ChatApiCancel" in api.bounds(c) and api.status(c) in PARTIAL,
             "partial_save_not_disclosed")
        feedback = api.status(c)
        during, saved = digest(self.sessions), digest(self.vault)
        require(feedback in PARTIAL and during == previous and saved != old
                and api.chat(api.sessions(self.root), "A").get("apiScopeId") == self.scope[current],
                "unexpected_write_during_partial_save")
        checked_rows(self.report, self.calls)
        return dict(language=PARTIAL[feedback], message=feedback,
                    sessionBefore=previous, sessionDuring=during, vaultBefore=old, vaultAfter=saved,
                    attempted=alias, persisted=current, requestCounts={s: len(self.report[s]) for s in ("A", "B")})

    def retry_new_service(self):
        self.begin("new-B1-session-locked")
        with deny_replace(self.sessions):
            retry = self.report["serviceRetry"] = self.apply_locked("A1", "B1")
            self.catalog.append("B1")
        # Same open form, no cancel, key entry, reselection or intervening menu.
        self.begin("retry-B1-after-unlock")
        self.end_editor("ChatApiApply")
        after = digest(self.vault)
        retry.update(vaultAfterRetry=after, sessionAfterRetry=digest(self.sessions),
                     vaultRewritten=after != retry["vaultAfter"])
        require(retry["sessionAfterRetry"] != retry["sessionBefore"], "retry_selection_not_saved")
        prior = self.report["expectDuplicate"]
        if prior:
            require(retry["vaultRewritten"], "missing_prior_catalog_rewrite")
            self.catalog.append(DUPLICATE)
        else:
            require(not retry["vaultRewritten"], "retry_rewrote_service_catalog")
        chosen = DUPLICATE if prior else "B1"
        self.check(chosen, first=True)
        self.menu(chosen, None)
        retry["menu"] = self.report["menus"][-1]["observed"]
        retry["selectedItem"] = next(row["id"] for row in retry["menu"] if row["selected"])
        require(digest(self.vault) == after and digest(self.sessions) == retry["sessionAfterRetry"],
                "opening_retry_menu_changed_store")

    def add_model(self, current, alias, *, lock):
        self.begin("add-" + alias + ("-locked" if lock else "-unlocked"))
        c = self.client
        self.menu(current, "edit")
        self.picker(current)
        api.click(c, "ChatApiAddModel")
        wait(lambda: "ChatApiAddress" not in api.bounds(c) and api.value(c, "ChatApiModel") == "",
             "add_model_not_in_draft")
        api.enter(c, "ChatApiModel", MODELS[alias])
        if not lock:
            old = digest(self.vault)
            self.end_editor("ChatApiApply")
            self.catalog.append(alias)
            require(digest(self.vault) != old, "model_not_created")
            self.check(alias, first=True)
            return
        with deny_replace(self.sessions):
            self.report["partial"] = self.apply_locked(current, alias)
            self.end_editor("ChatApiCancel")
            self.catalog.append(alias)
            self.check(current)
            self.menu(current, None)
            require(digest(self.sessions) == self.report["partial"]["sessionBefore"], "selection_changed_before_unlock")
        self.check(current)

    def send(self, alias, question, answer, prior=()):
        self.begin("send-" + alias + "-" + str(len(self.calls) + 1))
        server = self.servers[alias[0]]
        server.expected_model = MODELS[alias]
        api.enter(self.client, api.INPUT, question)
        api.send(self.client, question, answer, server, prior)
        wait(lambda: server.rows and server.rows[-1].get("answered"), "response_not_sent")
        self.calls.append((alias, question, answer))
        self.check(alias)

    def key_draft(self):
        self.begin("blocked-secret-only-switch")
        c = self.client
        before = digest(self.vault)
        self.menu("A2", "edit")
        self.picker("A2")
        require(c.req("fixture-chat-api-key", "ChatApiKey", "B") is True, "fixture_draft_failed")
        wait(lambda: RESET in api.bounds(c), "secret_not_dirty")
        before_warning = api.status(c)
        self.popup(MODEL, "0", "1")
        self.picker("A2")
        def blocked():
            feedback = api.status(c).lower()
            return (("保存" in feedback and "放弃" in feedback) or ("save" in feedback and "discard" in feedback))
        wait(lambda: api.status(c) != before_warning and blocked(), "failed_to_warn_before_discard")
        require(RESET in api.bounds(c) and c.info(RESET)["enabled"], "credential_draft_lost")
        checked_rows(self.report, self.calls)
        api.click(c, RESET)
        wait(lambda: RESET not in api.bounds(c), "draft_still_dirty")
        self.picker("A2")
        self.begin("discard-then-switch")
        self.popup(MODEL, "0", "0")
        self.picker("A1")
        require(RESET not in api.bounds(c), "draft_transferred_to_model")
        self.end_editor("ChatApiApply")
        require(digest(self.vault) == before, "unsaved_key_was_applied")
        self.check("A1")
        self.report["keyDraft"] = dict(switchBlocked=True, requiredSaveOrDiscard=True, vaultUnchanged=True)

    def cancel_selection(self):
        self.begin("cancel-another-service")
        before = digest(self.vault)
        self.menu("B1", "edit")
        self.picker("B1")
        self.popup(SERVICE, "0", "0")
        require(self.client.req("selected", MODEL).get("id") is None
                and "ChatApiApply" not in api.bounds(self.client), "multi_model_service_auto_selected")
        self.popup(MODEL, "1", "1")
        self.picker("A2")
        self.end_editor("ChatApiCancel")
        self.check("B1")
        require(digest(self.vault) == before, "cancel_rewrote_catalog")


def journey(exe, root, report):
    name = "LocalAIQuickApi" + uuid.uuid4().hex
    with ExitStack() as stack:
        desktop = run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)
        stack.callback(run.close_desktop, desktop)
        client = api.PrivateClient(exe, root, False, desktop=(name, desktop))
        client.prepare_fixture()
        settings = stage_fixture(root)
        fixture = stack.enter_context(api.local_fixture(root, report["local"]))
        profiles = {root / "runtime" / f: run.get(root / "runtime" / f)
                    for f in ("model-service.json", "model-profiles.json", "video-model-profiles.json")}
        servers = {s: stack.enter_context(api.endpoint(s, report[s])) for s in ("A", "B")}
        for server in servers.values():
            server.RequestHandlerClass = ExactRequest
        stack.callback(client.stop)
        task = Scenario(root, client, servers, settings, profiles, report)
        task.launch("local")
        task.new_service("A1")
        first = ("盒子是银色，请回复收到。", "收到银盒。")
        task.send("A1", *first)
        task.add_model("A1", "A2", lock=True)
        # The failed switch must leave the actual next request on A1 with its original context.
        task.send("A1", "刚才盒子是什么颜色？", "刚才的盒子是银色。", prior=first)
        task.close("A1")
        task.launch("A1")
        task.switch("A1", "A2", first=True)
        task.send("A2", "只回复方位。", "东北角。")
        task.switch("A2", "A1")
        task.new_service("B1")
        if report["expectDuplicate"]:
            task.close(DUPLICATE)
        else:
            # Prove where the retry actually sends before a later switch can repair the selection.
            task.send("B1", "给出一个编号。", "编号七十三。")
            task.cancel_selection()
            task.switch("B1", "local")
            task.switch("local", "A1")
            task.switch("A1", "B1")
            task.add_model("B1", "B2", lock=False)
            task.close("B2")
            task.launch("B2")
            task.switch("B2", "A2")
            task.key_draft()
            # A1 and B1 have the same model ID and service name. A leaked B credential must fail here.
            task.send("A1", "给出一个日期。", "九月二十一日。")
            task.switch("A1", "local")
            task.close("local")
        require(fixture.poll() is None and all(x.pending is None for x in servers.values()), "unfinished_fixture")
    # The application, receivers, local stub and private desktop have now all been released.
    checked_rows(report, task.calls)
    require(report["local"].get("released") and api.local_counts(root, report["local"]) == (0, 0),
            "late_local_request")
    expected = ["A1", "A1", "A2"] if report["expectDuplicate"] else ["A1", "A1", "A2", "B1", "A1"]
    require([x[0] for x in task.calls] == expected
            and len(report["launches"]) == (2 if report["expectDuplicate"] else 3)
            and all(x["normalExit"] for x in report["launches"]),
            "incomplete_sequence")


def sources():
    return {path.name: digest(path) for path in
            (Path(__file__), Path(api.__file__), Path(catalog.__file__),
             Path(quick.__file__), Path(run.__file__), run.HOOK)}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--expect-duplicate", action="store_true",
                        help="Diagnostic only. Require the pre-fix duplicate and stop before sending to B.")
    args = catalog.parse_probe_args(parser)
    out = catalog.single_output(parser, args)
    out.mkdir(parents=True, exist_ok=False)
    receipt = out / "receipt.json"
    report = dict(status="RUNNING", case="api-prior-duplicate" if args.expect_duplicate else "api-quick-and-session-lock",
                  stage="preflight", launches=[], checks=[], menus=[], popups=[], A=[], B=[], local={},
                  expectedCandidateVersion=args.candidate_version, expectDuplicate=args.expect_duplicate,
                  priorDuplicateReproduced=False, quickVerified=False)
    run.put(receipt, report)
    try:
        require(__debug__, "python_optimization_not_supported")
        exe = catalog.single_candidate(args.exe, out)
        report["target"] = api.identity(exe)
        require(catalog.matches_version(report["target"], args.candidate_version),
                "expected_" + args.candidate_version.rsplit(".", 1)[-1] + "_candidate")
        report["sha256"] = sources()
        report["stage"] = "setup"
        with tempfile.TemporaryDirectory(prefix="private-quick-", dir=out) as private:
            journey(exe, Path(private), report)
        require(not Path(private).exists() and api.identity(exe) == report["target"]
                and sources() == report["sha256"], "workspace_remains_or_inputs_changed")
        report.update(status="REPRODUCED" if args.expect_duplicate else "PASS", stage="complete",
                      priorDuplicateReproduced=args.expect_duplicate, quickVerified=not args.expect_duplicate,
                      temporaryRootReleased=True)
    except (Exception, KeyboardInterrupt) as error:
        # Do not serialize hook payloads, HTTP data, system exception text, or passwords.
        reason = str(error) if isinstance(error, (api.ProbeError, catalog.CheckError)) else type(error).__name__
        report.update(status="FAIL", reason=reason,
                      location=[(Path(f.filename).name, f.name, f.lineno)
                                for f in traceback.extract_tb(error.__traceback__)])
    run.put(receipt, report)
    return 0 if report["status"] == ("REPRODUCED" if args.expect_duplicate else "PASS") else 1


if __name__ == "__main__":
    raise SystemExit(main())
