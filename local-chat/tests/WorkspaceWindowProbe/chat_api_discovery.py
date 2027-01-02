"""Continuous WinUI connection-picker check on an inactive private desktop.

Place beside chat_api_catalog.py and the built WorkspaceWindowProbe hook.
python -B chat_api_discovery.py --exe STAGED_QwenLocalChat.WinUI.exe --out NEW_DIR
Pass --candidate-version for .110, .111 or .113. The default is 1.0.14.109.

Only a clean exit, PASS and apiDiscoveryVerified=true cover this scenario.
No client data, endpoint, model, prompt or credential is accepted as input.
The only services are two loopback receivers and the existing local fixture.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass, replace
import json
import os
from pathlib import Path
import re
import socketserver
import tempfile
import threading
import traceback
import uuid

import chat_api_catalog as catalog
from chat_api_catalog import A, ALT, B, INPUT, MODEL, PRESET, SERVICE, require

VERSION = "1.0.14.109"
FETCH, TRY = "ChatApiFetchButton", "ChatApiTryButton"
CONFIRM, BACK = "ChatApiConfirmTryButton", "ChatApiCancelTryButton"
STATUS, SEARCH, LIST = "ChatApiDiscoveryStatus", "ChatApiSearchBox", "ChatApiDiscoveredBox"
ID, ADDRESS = "ChatApiModel", "ChatApiAddress"
TEST_TEXT = "Reply only with OK."
TEST_REPLY = "PRIVATE-TRIAL-REPLY-109"
ERROR_BODY = "PRIVATE-ERROR-DETAIL-109"
EXTRA = "catalog/other+1"
DENIED = replace(B, model="restricted-109", max_tokens=47)
MODELS = "/v1/models"
NEXT = MODELS + "?after=catalog%2Fother%2B1"
PROFILES = {"A": A, "A2": ALT, "B": B}
MENU = {"A": "QuickChatApi_0_0", "A2": "QuickChatApi_0_1", "B": "QuickChatApi_1_0"}


@dataclass(frozen=True)
class Directory:
    profile: catalog.Profile
    code: int = 200
    second: bool = False


@dataclass(frozen=True)
class Trial(catalog.Request):
    code: int = 200

    @classmethod
    def for_model(cls, profile, *, denied):
        test = replace(profile, max_tokens=min(profile.max_tokens, 128))
        return cls(test, (TEST_TEXT,), TEST_REPLY, code=403 if denied else 200)


def verify_get(expected, site, authority, method, path, headers, keys, forbidden):
    """The first page is query-free. Subsequent GETs send only the escaped cursor."""
    require(site == expected.profile.site, "directory_wrong_site")
    require(method == "GET" and path == (NEXT if expected.second else MODELS), "directory_method_or_path")
    pairs = [(k.lower(), v) for k, v in headers]
    require([v for k, v in pairs if k == "host"] == [authority], "directory_wrong_host")
    identity = {"authorization", "x-api-key", "api-key", "x-goog-api-key", "proxy-authorization", "cookie"}
    expected_key = ("authorization", "Bearer " + keys["A"]) if site == "A" else ("x-api-key", keys["B"])
    require([(k, v) for k, v in pairs if k in identity] == [expected_key], "directory_wrong_key")
    require(not any(k == "transfer-encoding" for k, _ in pairs)
            and [v for k, v in pairs if k == "content-length"] in ([], ["0"]), "directory_body")
    require(not any(token in part for k, v in pairs if k not in identity
                    for part in (k, v) for token in (*keys.values(), *forbidden)), "directory_header_leak")


def reply(request):
    if getattr(request, "code", 200) != 200:
        return {"error": {"message": ERROR_BODY}}
    if isinstance(request, Directory):
        if request.second:
            return dict(data=[dict(id=A.model), dict(id=ALT.model)], has_more=False)
        return dict(data=[dict(id=A.model), dict(id=EXTRA)], has_more=True, last_id=EXTRA)
    message = dict(role="assistant", content=request.answer)
    key = "delta" if request.profile.stream else "message"
    return dict(choices=[{"index": 0, key: message, "finish_reason": "stop"}])


class Wire(catalog.WireLog):
    """One expectation shared by both ports, including the internally requested next page."""

    def record(self, ticket, method, path):
        req = ticket.request
        with self.lock:
            if isinstance(req, Directory):
                ticket.row.update(verified=True, auth="Bearer" if req.profile.site == "A" else "x-api-key",
                                  messages=0, page=2 if req.second else 1)
                if req.code == 200 and not req.second:
                    self.arm(ticket.stage + "-next", replace(req, second=True))
                ticket.valid.set()
            else:
                self.received(ticket)
            ticket.row.update(method=method, path=path, status=getattr(req, "code", 200),
                              trial=isinstance(req, Trial))


@contextmanager
def receiver(api, wire, site):
    forbidden = (api.LOCAL_FIRST, api.OLD_BODY, api.OLD_FILE, api.MEMORY_ID, api.SIBLING,
                 api.OLD_QUESTION, api.OLD_REPLY, api.RULE, TEST_TEXT, TEST_REPLY, ERROR_BODY)

    class Handler(api.Handler):
        def receive(self):
            self.close_connection = True
            ticket = self.server.ticket
            req = ticket.request
            args = (req, site, self.server.authority, self.command, self.path, self.headers.items())
            if isinstance(req, Directory):
                verify_get(*args, api.KEYS, forbidden)
            else:
                require(self.command == "POST", "expected_chat_post")
                catalog.verify_request(*args, api.read_body(self), api.KEYS, forbidden)
            wire.record(ticket, self.command, self.path)
            code = getattr(req, "code", 200)
            data = json.dumps(reply(req)).encode()
            mime = "application/json"
            if isinstance(req, catalog.Request) and req.profile.stream and code == 200:
                data = b"data: " + data + b"\n\ndata: [DONE]\n\n"
                mime = "text/event-stream"
            self.send_response(code)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)
            wire.responded(ticket)

        do_GET = do_POST = receive

    class Server(api.Endpoint):
        # Single-threaded per port. Record even malformed and unarmed connections at accept.
        def get_request(self):
            connection, address = socketserver.TCPServer.get_request(self)
            self.ticket = wire.accept(site)
            connection.settimeout(4)
            return connection, address

        def finish_request(self, connection, address):
            if self.ticket is None:
                return
            try:
                Handler(connection, address, self)
                require(self.ticket.sent.is_set(), "unhandled_http_request")
            except (api.ProbeError, catalog.CheckError) as exc:
                wire.fail(self.ticket, str(exc))
            except Exception as exc:
                wire.fail(self.ticket, "http_" + type(exc).__name__)

        def handle_error(self, request, client_address):
            wire.fail(None, "receiver_error")

    with Server(site, []) as server:
        worker = threading.Thread(target=server.serve_forever, args=(.05,), daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join()


def count_feedback(message):
    # Remove common disclaimers before testing for a contradictory positive claim.
    claims = re.sub(r"(?:不代表|不保证|并非|未确认|未验证|尚未|不表示|不(?:能)?证明|不等于)"
                    r"(?:已|可)?(?:密钥有效|可用|通过认证|认证成功|鉴权成功|对话|保存)|"
                    r"\b(?:not|never|no longer) (?:yet )?(?:saved|authenticated|ready to chat)\b|"
                    r"does(?: not|n't) (?:prove|mean|verify) (?:the )?key is valid", "", message, flags=re.I)
    return bool(re.search(r"(?<!\d)3(?!\d)", message)
                and re.search(r"模型|候选|目录|列表|models?|candidates?|catalog|list", message, re.I)
                and not re.search(r"已保存|已通过认证|(?:认证|鉴权)(?:成功|通过)|密钥有效|(?:可以|可正常)对话|模型测试成功|"
                                  r"\b(?:saved|authenticated|ready to chat|key is valid|authentication succeeded)\b",
                                  claims, re.I))


def no_item_error(exc, model):
    # StartupHook.select scans the real Items collection by SelectionKey before assigning.
    # Only this exact miss proves a filtered-out choice. A missing selector or timeout must fail.
    expected = f"select {LIST}: System.InvalidOperationException: No item {model} in {LIST}"
    return str(exc).split("\n", 1)[0].rstrip("\r") == expected


class Journey(catalog.Journey):
    vault = None
    vault_identity = None
    unchanged = None

    def __init__(self, api, client, local, services, settings, wire, report, candidate=VERSION):
        require(candidate in catalog.DISCOVERY_VERSIONS, "invalid_discovery_candidate")
        super().__init__(api, client, local, services, settings, wire, report, candidate)

    def ids(self):
        return self.api.bounds(self.c).keys()

    def selected_id(self, box):
        return self.c.req("selected", box)["id"]

    def feedback(self):
        if STATUS not in self.ids():
            return ""
        message = self.c.req("value", STATUS)["value"].strip()
        require(not any(marker in message for marker in (*self.api.KEYS.values(), TEST_REPLY, ERROR_BODY)),
                "private_data_in_feedback")
        return message

    def reach(self, button):
        self.wait(lambda: button in self.ids() and self.c.info(button)["enabled"], "button_missing_" + button)
        self.c.req("scroll-into-view", button, "center")

        def reachable():
            view = self.c.req("rects")
            box = view["bounds"].get(button)
            if not box:
                return False
            fraction = .75 if button in (SEARCH, LIST) else .5
            x, y = box["x"] + box["w"] / 2, box["y"] + box["h"] * fraction
            return (0 <= x < view["width"] and 0 <= y < view["height"]
                    and self.c.req("hit-test-point", button, f"{x:.3f},{y:.3f}")["ownsFirst"])

        self.wait(reachable, "unreachable_" + button)

    def checkpoint(self, name, *, changed=False, closed=False, drained=False):
        """Only explicit route changes or real chat sends may alter the session file."""
        self.report["operation"] = "verify_" + name
        data = self.root / "local-chat/data"
        session = data / "sessions.json"
        digest = catalog.digest(session)
        require(changed or digest == self.unchanged, "preview_changed_session")
        require(self.cipher() == self.vault and self.vault_stamp() == self.vault_identity,
                "unexpected_vault_write")
        require(not list(data.glob("chat-api.bin.*.tmp")) and not (data / "chat-api.bin.lock").exists(),
                "unfinished_vault_write")
        require(not any(p.exists() for p in (self.root / "error.txt", self.root / "unhandled.txt")),
                "unexpected_hook_or_client_error")
        markers = (TEST_REPLY, ERROR_BODY, TEST_TEXT, *self.api.KEYS.values())
        for path in (session, data / "settings.json"):
            raw = path.read_bytes()
            require(not any(s.encode(enc) in raw for s in markers for enc in ("utf-8", "utf-16le")),
                    "private_text_persisted")
        draft = "" if self.local_expected else self.api.LOCAL_FIRST
        if not closed:
            require(not self.contains(TEST_REPLY) and not self.contains(ERROR_BODY), "private_response_visible")
            if not self.local_expected:
                require({"ChatAttachmentsHost", "RemoveChatAttachment_0"} <= self.ids(),
                        "draft_attachment_not_shown")
        sibling = self.item("untouched")
        require(not sibling.get("apiScopeId") and not sibling.get("transcript")
                and not sibling.get("pendingRecoveries"), "sibling_chat_changed")
        super().checkpoint(name, closed=closed, drained=drained, draft=draft)
        self.unchanged = digest
        self.report["checks"][-1].update(vaultSha256=self.vault, sessionSha256=digest,
                                         closed=closed, previewDataAbsent=True)
        self.write()

    def vault_stamp(self):
        # An atomic replacement can be a write even if both ciphertext hashes match.
        stat = (self.root / "local-chat/data/chat-api.bin").stat()
        return stat.st_ino, stat.st_mtime_ns

    def check_route(self):
        tag = self.selected["A"]
        current = self.c.info("ComposerModelButton")["accessibleName"] or ""
        if tag:
            profile = PROFILES[tag]
            require("API" in self.label() and profile.model in current
                    and self.services[profile.site].authority in current, "composer_route_" + tag)
        else:
            require("API" not in self.label() and not current.startswith("API "), "local_route_missing")

    def open_current(self):
        self.check_route()
        self.click("ComposerModelButton")
        self.wait(lambda: {ID, ADDRESS, FETCH, TRY, "ChatApiCancel", "ChatApiKey"} <= self.ids(),
                  "connection_button_did_not_open_editor")
        self.fields(PROFILES[self.selected["A"]])
        require("ChatApiResetDraft" not in self.ids(), "unexpected_existing_password_or_draft")
        self.no_results()

    def no_results(self):
        ids = self.ids()
        require({CONFIRM, BACK}.isdisjoint(ids), "stale_test_confirmation")
        if LIST in ids:
            require(self.selected_id(LIST) is None, "stale_model_choice")
            self.excluded(ALT.model)
        if SEARCH in ids:
            require(not self.c.req("value", SEARCH)["value"], "stale_search")

    def save_route(self, tag, *, write=False):
        self.wire.check(self.sent)
        self.click("ChatApiApply" if tag else "ChatApiLocal")
        self.wait(lambda: {"ChatApiEditor", "CloseSettingsButton"}.isdisjoint(self.ids()),
                  "explicit_apply_did_not_close")
        scope = self.item("A").get("apiScopeId")
        if tag:
            catalog.bind_scope(self.scopes, tag, scope)
        else:
            require(scope is None, "not_local_after_switch")
        self.selected["A"] = tag
        if write:
            current = self.cipher()
            require(current != self.vault, "explicit_save_not_written")
            self.vault = current
            self.vault_identity = self.vault_stamp()
        self.check_route()
        if not self.prefix:
            self.capture_prefix(2)
        self.checkpoint("committed-" + (tag or "local"), changed=True)

    def capture_prefix(self, count):
        item = self.item("A")
        transcript = [t for t in item["transcript"] if t["label"] in ("你", "AI")]
        history = item["history"]
        require(len(history) == len(transcript) == count and not any(t.get("apiScopeId") for t in history)
                and [t["text"] for t in transcript[:2]] == [self.api.OLD_QUESTION, self.api.OLD_REPLY],
                "unexpected_initial_history")
        self.prefix = history, transcript

    def use_key(self, profile):
        site = profile.site
        require(self.text(ADDRESS) == self.services[site].address
                and self.selected_id(PRESET) == ("0" if site == "A" else "6"), "unsafe_key_target")
        require(self.c.req("fixture-chat-api-key", "ChatApiKey", site) is True, "fixture_key_write")

    def expect_target(self, profile, *, adding=False):
        if adding:
            require(ADDRESS not in self.ids() and self.selected_id(SERVICE) == "0"
                    and self.selected_id(MODEL) is None and profile.site == "A", "wrong_add_target")
        else:
            base = self.services[profile.site].address
            require(self.text(ADDRESS) in (base, base + "/chat/completions")
                    and self.selected_id(PRESET) == ("0" if profile.site == "A" else "6"), "wrong_test_target")

    def request(self, button, expected):
        self.reach(button)
        self.wire.check(self.sent)
        ticket = self.wire.arm(self.report["stage"], expected)
        self.c.click(button)
        self.wait(ticket.sent.is_set, "expected_http_exchange_missing", 12)
        self.sent += 2 if isinstance(expected, Directory) and expected.code == 200 else 1

        def finished():
            ids = self.ids()
            stop = "ChatApiStopTestButton"
            return ((stop not in ids or not self.c.info(stop)["enabled"])
                    and FETCH in ids and self.c.info(FETCH)["enabled"] and self.feedback())

        self.wait(finished, "missing_discovery_result", 15)
        self.wire.check(self.sent)

    def fetch(self, stage, profile, *, adding=False, code=200):
        self.stage(stage)
        self.expect_target(profile, adding=adding)
        before = self.text(ID)
        self.request(FETCH, Directory(profile, code))
        require(self.text(ID) == before, "directory_overwrote_model")
        if code == 200:
            self.wait(lambda: {SEARCH, LIST} <= self.ids() and self.c.info(LIST)["enabled"]
                      and count_feedback(self.feedback()), "wrong_directory_count_or_claim")
            require(self.selected_id(LIST) is None and self.c.req("value", SEARCH)["value"] == "",
                    "automatic_model_selection")
        else:
            notice = self.feedback()
            if code == 403:
                require(re.search(r"拒绝|权限|403|denied|permission|forbidden", notice, re.I),
                        "missing_directory_access_error")
            else:
                require(re.search(r"手动|手填|手输|自行填|直接填|manual|enter.*\bID\b", notice, re.I),
                        "missing_manual_fallback")
            self.no_results()
        self.checkpoint(stage)

    def search(self, text):
        state = self.c.info(SEARCH)
        require(state["control"] == "TextBox" and state["enabled"] and not state["readOnly"], "search_disabled")
        self.c.set_value(SEARCH, text)
        self.wait(lambda: self.c.req("value", SEARCH)["value"] == text, "search_not_applied")

    def excluded(self, model):
        try:
            self.c.req("select", LIST, model)
        except RuntimeError as exc:
            if not no_item_error(exc, model):
                raise
        else:
            raise catalog.CheckError("unexpected_discovered_item")

    def choose_result(self, before):
        self.stage("filter-and-select-" + ("existing" if before else "new"))
        self.reach(SEARCH)
        self.search("secondary")
        self.excluded(A.model)
        self.excluded(EXTRA)
        require(self.text(ID) == before and self.selected_id(LIST) is None,
                "filter_changed_model_before_selection")
        self.reach(LIST)
        popup = self.c.popup_select(LIST, ALT.model)
        require(popup.get("popupOpened") and popup.get("route") == "uia-popup-selection-item"
                and popup.get("selected") == ALT.model and self.selected_id(LIST) == ALT.model
                and not self.c.info(LIST)["expanded"], "native_directory_did_not_select")
        self.report.setdefault("directoryPopups", []).append(popup)
        self.wait(lambda: self.text(ID) == ALT.model, "selection_not_copied_to_editor")
        self.search("")
        require(self.text(ID) == ALT.model, "clearing_filter_lost_choice")
        if before:
            # Prove the exclusions above actually resulted from filtering.
            self.pick(LIST, EXTRA)
            require(self.text(ID) == EXTRA, "clear_did_not_restore_first_page")
            self.pick(LIST, A.model)
            require(self.text(ID) == A.model, "original_model_not_available")
            self.pick(LIST, ALT.model)
            require(self.text(ID) == ALT.model, "second_page_not_restored")
        self.checkpoint(self.report["stage"])

    def refuse_key_reuse(self, stage, *, protocol=False, change_host=False):
        self.stage(stage)
        if protocol:
            self.pick(PRESET, 6)
            address = self.services["A"].address + "/chat/completions"
        elif change_host:
            # Even a just-typed A key must be removed when the draft targets B.
            self.enter(ADDRESS, self.services["A"].address)
            self.use_key(A)
            address = self.services["B"].address
        else:
            address = self.services["A"].address + "/other-route"
        self.enter(ADDRESS, address)
        self.no_results()
        self.reach(FETCH)
        self.wire.check(self.sent)
        previous = (self.feedback(), self.api.status(self.c))
        self.c.click(FETCH)

        def refused():
            for before, message in zip(previous, (self.feedback(), self.api.status(self.c))):
                if (message != before and re.search(r"密钥|秘钥|API\s*key", message, re.I)
                        and re.search(r"请.*填|需要|必须|重新|提供|更换|输入|enter|provide|required|missing|change",
                                      message, re.I)):
                    return True
            return False

        self.wait(refused, "missing_key_reuse_refusal")
        require(self.text(ADDRESS) == address and self.text(ID) == A.model, "refusal_changed_editor")
        self.no_results()
        self.checkpoint(stage)
        self.click("ChatApiResetDraft")
        self.fields(A)

    def trial(self, profile, *, denied=False, cancel=False):
        stage = "trial-" + ("cancel" if cancel else "denied" if denied else "confirmed")
        self.stage(stage)
        self.expect_target(profile, adding=profile == ALT)
        require(self.text(ID) == profile.model and {CONFIRM, BACK}.isdisjoint(self.ids()), "wrong_trial_target")
        self.reach(TRY)
        self.c.click(TRY)
        def confirmation():
            if not {CONFIRM, BACK, "ChatApiTryCaption"} <= self.ids():
                return False
            text = self.c.req("value", "ChatApiTryCaption")["value"]
            require(not any(marker in text for marker in (*self.api.KEYS.values(), TEST_REPLY, ERROR_BODY)),
                    "secret_in_trial_confirmation")
            return (self.services[profile.site].authority in text and profile.model in text
                    and re.search(r"计费|收费|付费|费用|扣费|扣款|charg|cost|bill", text, re.I))

        self.wait(confirmation, "trial_destination_or_charge_confirmation_missing")
        self.checkpoint(stage + "-before-consent")
        if cancel:
            self.reach(BACK)
            self.c.click(BACK)
            self.wait(lambda: {CONFIRM, BACK}.isdisjoint(self.ids()), "trial_cancel_failed")
        else:
            self.request(CONFIRM, Trial.for_model(profile, denied=denied))
            message = self.feedback()
            require({CONFIRM, BACK}.isdisjoint(self.ids()), "trial_confirmation_not_closed")
            if denied:
                require(re.search(r"拒绝|权限|403|denied|permission|forbidden", message, re.I),
                        "missing_model_access_error")
            else:
                require(re.search(r"成功|通过|正常|可用|收到|已回复|已响应|已应答|succeed|success|passed|responded|received",
                                  message, re.I)
                        and not re.search(r"失败|不成功|未通过|未收到|拒绝|fail|denied|not received", message, re.I),
                        "trial_success_missing")
        require(self.text(ID) == profile.model, "trial_changed_model")
        self.checkpoint(stage)

    def inventory(self, expected):
        """Read the independently built composer menu. Selecting a row cannot prove uniqueness."""
        self.check_route()
        current = self.selected["A"]
        manage = "QuickChatApi_Settings"
        require(manage not in self.ids(), "unexpected_existing_flyout")
        self.c.req("context-menu-open", "ComposerModelButton")
        self.wait(lambda: manage in self.ids(), "api_quick_menu_missing")
        found = {k for k in self.ids() if k.startswith("QuickChatApi_")}
        wanted = {manage, *(MENU[tag] for tag in expected)}
        if current:
            wanted.add("QuickChatApi_Local")
        require(found == wanted, "missing_or_duplicate_saved_route")
        for tag in expected:
            info = self.c.info(MENU[tag])
            profile = PROFILES[tag]
            words = (info.get("label") or "").split()
            require(info["control"] == "MenuFlyoutItem" and info["enabled"] == (tag != current)
                    and words[-2:] == [profile.model, self.services[profile.site].authority],
                    "saved_menu_model_or_service_mismatch_" + tag)
        self.report["menus"].append(dict(stage=self.report["stage"], current=current, ids=sorted(found)))
        self.c.req("close-flyout", "ComposerModelButton")
        self.wait(lambda: manage not in self.ids(), "menu_not_dismissed")

    def start_with_a(self, exe):
        self.stage("create-synthetic-A")
        self.launch(exe, self.candidate_version, draft=self.api.LOCAL_FIRST, answer=self.api.OLD_REPLY)
        self.api.editor(self.c)
        self.enter(ADDRESS, self.services["A"].address)
        self.enter(ID, A.model)
        self.use_key(A)
        require(not (self.root / "local-chat/data/chat-api.bin").exists(), "implicit_initial_save")
        self.save_route("A", write=True)
        self.close()
        self.checkpoint("A-closed", closed=True)
        self.stage("existing-A-untouched-key")
        self.launch(exe, self.candidate_version, draft=self.api.LOCAL_FIRST, answer=self.api.OLD_REPLY)
        self.open_current()
        self.checkpoint("A-open-no-request")
        self.fetch("A-directory-only", A)
        self.choose_result(A.model)
        require(self.selected_id(MODEL) == "0" and "ChatApiResetDraft" in self.ids(),
                "candidate_changed_saved_selection_or_not_dirty")
        self.cancel()
        self.checkpoint("cancel-M2")
        self.inventory(["A"])
        self.open(settings=True)
        self.fields(A)
        self.no_results()
        self.checkpoint("reopened-still-M1")
        self.refuse_key_reuse("same-host-different-path")
        self.refuse_key_reuse("same-address-different-protocol", protocol=True)
        self.refuse_key_reuse("new-authority-clears-draft-key", change_host=True)

    def manual_b(self):
        self.stage("new-B-no-key")
        self.click("ChatApiNewService")
        self.pick(PRESET, 6)
        self.enter("ChatApiName", catalog.B_NAME)
        self.enter(ADDRESS, self.services["B"].address)
        require(not self.text(ID), "new_model_prefilled")
        self.no_results()
        self.use_key(B)
        self.fetch("B-no-list-blank-model", B, code=404)
        self.enter(ID, DENIED.model)
        self.options(DENIED)
        self.trial(DENIED, denied=True)
        self.enter(ID, B.model)
        self.options(B)
        self.checkpoint("B-hand-entered-unsaved")
        self.save_route("B", write=True)
        self.open_current()
        self.fetch("B-directory-permission-with-saved-key", B, code=403)
        self.fields(B)
        self.choose(A)
        self.no_results()
        self.checkpoint("B-to-A-same-model-no-save")

    def save_second(self, exe):
        self.stage("A-add-no-model")
        self.click("ChatApiAddModel")
        self.wait(lambda: ADDRESS not in self.ids() and not self.text(ID), "add_model_not_blank")
        self.fetch("A-directory-without-model", A, adding=True)
        self.choose_result("")
        self.options(ALT)
        self.trial(ALT, cancel=True)
        self.trial(ALT)
        self.save_route("A2", write=True)
        self.close()
        self.checkpoint("M2-closed", closed=True)
        self.stage("restart-check-exact-catalog")
        self.launch(exe, self.candidate_version, draft=self.api.LOCAL_FIRST, answer=self.api.OLD_REPLY)
        self.inventory(["A", "A2", "B"])
        self.open_current()
        self.choose(A)
        self.choose(B)
        self.choose(ALT)
        self.checkpoint("reopened-all-three-no-change")
        self.save_route(None)
        self.inventory(["A", "A2", "B"])
        self.checkpoint("local-keeps-both-services")

    def normal_controls(self):
        # Only now is the previously protected synthetic local draft deliberately sent.
        self.stage("local-original-draft-and-file")
        self.api.send(self.c, self.api.LOCAL_FIRST, "private-window-ok")
        self.local_expected = 1
        self.capture_prefix(4)
        self.checkpoint("original-draft-sent-only-locally", changed=True)
        for tag, pair in (("A2", catalog.SIBLING), ("B", catalog.OTHER)):
            self.stage("normal-chat-" + tag)
            self.open()
            self.choose(PROFILES[tag])
            self.save_route(tag)
            self.enter(INPUT, pair[0])
            self.ready(PROFILES[tag], pair[0])
            self.wire.check(self.sent)
            ticket = self.wire.arm(self.report["stage"], catalog.Request(PROFILES[tag], (pair[0],), pair[1]))
            self.c.click("SendButton")
            self.wait(ticket.sent.is_set, "normal_chat_request_missing", 15)
            self.sent += 1
            self.complete(pair[1])
            self.record("A", pair)
            self.checkpoint("normal-reply-" + tag, changed=True)
        self.open_current()
        self.save_route(None)
        self.close()
        self.checkpoint("normal-exit-local", closed=True)


ORDER = [
    ("A", "GET", MODELS, 200), ("A", "GET", NEXT, 200),
    ("B", "GET", MODELS, 404), ("B", "POST", catalog.CHAT_PATH, 403),
    ("B", "GET", MODELS, 403),
    ("A", "GET", MODELS, 200), ("A", "GET", NEXT, 200),
    ("A", "POST", catalog.CHAT_PATH, 200),
    ("A", "POST", catalog.CHAT_PATH, 200), ("B", "POST", catalog.CHAT_PATH, 200),
]


def exercise(api, exe, root, wire, report, candidate=VERSION):
    run = api.run
    name = "PrivateDiscovery" + uuid.uuid4().hex

    class Client(api.PrivateClient):
        def req(self, action, id="", value=None):
            catalog.hook_target(action, id, value)
            return super().req(action, id, value)

    with ExitStack() as stack:
        desktop = run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)
        stack.callback(run.close_desktop, desktop)
        client = Client(exe, root, False, desktop=(name, desktop))
        client.prepare_fixture()
        catalog.validate_fixture(client, root, run)
        settings = api.seed(root)
        require(settings["stream_responses"] is False, "expected_non_stream_default")
        local = stack.enter_context(api.local_fixture(root, report["local"]))
        servers = {site: stack.enter_context(receiver(api, wire, site)) for site in ("A", "B")}
        stack.callback(client.stop)
        report["listeners"] = {site: s.authority for site, s in servers.items()}
        require(len({s.server_address[1] for s in servers.values()} |
                    {run.get(root / "runtime/model-service.json")["port"]}) == 3, "listener_collision")
        task = Journey(api, client, local, servers, settings, wire, report, candidate)
        task.start_with_a(exe)
        task.manual_b()
        task.save_second(exe)
        task.normal_controls()
        task.stage("draining")
    task.checkpoint("drained", closed=True, drained=True)
    rows = wire.snapshot()
    require([(r["site"], r["method"], r["path"], r["status"]) for r in rows] == ORDER
            and [i for i, r in enumerate(rows) if r["trial"]] == [3, 7], "wrong_final_delivery_order")
    require(report["local"]["released"] and report["local"]["noKey"] is True
            and report["local"]["generations"] == 1, "local_fixture_not_verified")
    require(len(report["launches"]) == 3
            and all(item["version"] == candidate and item["normalExit"] for item in report["launches"]),
            "incomplete_restart_journey")


def validate_paths(exe, out, appdata):
    for path in (exe, out):
        require(path.is_absolute() and not path.drive.startswith("\\") and path.drive, "local_drive_required")
        reserved = (appdata / "Local AI", appdata / "Programs/Local AI", type(path)(path.anchor) / "Local AI")
        require(not any(path.is_relative_to(p) for p in reserved), "production_root")
    require(exe.name == "QwenLocalChat.WinUI.exe" and not out.is_relative_to(exe.parent), "unsafe_candidate")


def parse_args(argv=None, *, description=__doc__):
    parser = argparse.ArgumentParser(description=description, allow_abbrev=False)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--candidate-version", choices=catalog.DISCOVERY_VERSIONS, default=VERSION,
                        help="Exact version required for both candidate DLLs (default: %(default)s)")
    return parser, parser.parse_args(argv)


def main():
    _, args = parse_args()
    candidate = args.candidate_version
    wire = Wire()
    report = dict(status="RUNNING", apiDiscoveryVerified=False, stage="preflight", operation="paths",
                  expectedCandidateVersion=candidate, launches=[], checks=[], menus=[], local={}, requests=[])
    api = receipt = None
    try:
        require(__debug__, "python_optimization_not_supported")
        exe, out = args.exe.resolve(strict=True), args.out.resolve()
        validate_paths(exe, out, Path(os.environ["LOCALAPPDATA"]).resolve())
        require(not any(p.with_suffix(".dat").is_file() for p in exe.parent.glob("unins[0-9][0-9][0-9].exe")),
                "installed_payload_not_candidate")
        out.mkdir(parents=True, exist_ok=False)
        receipt = out / "receipt.json"
        here = Path(__file__).resolve().parent
        report["operation"] = "helpers"
        require(Path(catalog.__file__).resolve() == here / "chat_api_catalog.py", "wrong_catalog_helper")
        api = catalog.load_helpers(here)
        report["operation"] = "candidate_" + candidate.rsplit(".", 1)[-1]
        report["target"] = catalog.artifact(api, exe, candidate)
        files = [Path(__file__), Path(catalog.__file__), Path(api.__file__), Path(api.run.__file__),
                 api.run.HOOK, here / "fixtures/service/ModelFixture.cs"]
        report["probes"] = {f.name: catalog.digest(f) for f in files}
        report.update(stage="private-fixture", operation="setup")
        api.run.put(receipt, report)
        with tempfile.TemporaryDirectory(prefix="private-discovery-", dir=out) as folder:
            root = Path(folder).resolve(strict=True)
            require(root.parent == out, "unsafe_fixture_root")
            exercise(api, exe, root, wire, report, candidate)
        report.update(stage="recheck", operation="identity_and_cleanup")
        require(not root.exists() and catalog.artifact(api, exe, candidate) == report["target"]
                and {f.name: catalog.digest(f) for f in files} == report["probes"], "inputs_changed_or_root_left")
        report.update(status="PASS", stage="complete", operation="complete",
                      temporaryRootReleased=True, apiDiscoveryVerified=True)
    except (Exception, KeyboardInterrupt) as exc:
        safe = isinstance(exc, catalog.CheckError) or (api is not None and isinstance(exc, api.ProbeError))
        report.update(status="FAIL", reason=wire.failure or (str(exc) if safe else type(exc).__name__),
                      location=[(Path(f.filename).name, f.name, f.lineno)
                                for f in traceback.extract_tb(exc.__traceback__)])
    report["requests"] = wire.snapshot()
    if receipt is not None:
        receipt.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(report["status"], report["stage"], report["operation"], report.get("reason", ""))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
