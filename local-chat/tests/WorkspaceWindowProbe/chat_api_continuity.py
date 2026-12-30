"""Private WinUI continuity checks with a saved catalog and two simulated providers.

Candidate: --baseline-exe RESTORED_109 --exe CANDIDATE_110 --out NEW_DIRECTORY
Candidate: --candidate-version 1.0.14.111 --baseline-exe RESTORED_110 --exe CANDIDATE_111 --out NEW_DIRECTORY
Reference: --reference-109 --exe RESTORED_109 --out NEW_DIRECTORY
Reference: --reference-110 --case catalog --exe RESTORED_110 --out NEW_DIRECTORY
Each invocation uses one private root. No trial is confirmed, and no chat is sent.
Only the complete candidate run can set apiContinuityVerified. Reference runs record observations.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from dataclasses import replace
import json
from pathlib import Path
import re
import tempfile
import threading
import traceback
import uuid

import chat_api_catalog as catalog
import chat_api_discovery as probe
import chat_api_discovery_race as race
from chat_api_discovery import (
    A, ALT, B, ADDRESS, BACK, CONFIRM, FETCH, ID, LIST, MODEL, PRESET, SEARCH, SERVICE, TRY, require,
)


BASE = "1.0.14.109"
TARGET = "1.0.14.110"
BASE_MANIFEST = "85ec1d424e5a722b8933113e518279a085be3151acf1680d3822aab97498e345"
NEXT_TARGET = "1.0.14.111"
TARGET_MANIFEST = "cb3288af4ed2606ddc496865e4b5e6784fdd89d17cdee759601278fe7c51a1fd"
HINT = "ChatApiReplacementHint"
CASES = ("local", "delay", "invalidate", "catalog")
RESET, LOCAL, ADD = "ChatApiResetDraft", "ChatApiLocal", "ChatApiAddModel"
TEMP, LIMIT, NAME, CAPTION = "ChatApiTemperature", "ChatApiMaxTokens", "ChatApiName", "ChatApiTryCaption"
FILTER, MANUAL, TEMPERATURE = "secondary", "manual-during-page-two", "0.375"
MAX_TOKENS = "96"


def replacement_state(hint, feedback):
    # Read both labels independently. A generic connection notice cannot stand in
    # for a warning, and the warning must not erase the connection result.
    def guidance(text):
        return bool(re.search("替换|覆盖|replac", text, re.I) and re.search("放弃|discard", text, re.I)
                    and re.search("添加模型|add model", text, re.I))

    return dict(warning=guidance(hint) or guidance(feedback),
                directory=probe.count_feedback(feedback),
                replacementText=bool(hint or re.search("替换|覆盖|replac", feedback, re.I)))


def check_hint(state, expected, step, *, check_directory=True):
    if expected:
        require(state["warning"], "missing_replacement_guidance_" + step)
    else:
        require(not state["replacementText"], "unexpected_replacement_guidance_" + step)
    if check_directory:
        require(state["directory"], "missing_directory_feedback_" + step)


class Wire(probe.Wire):
    """Use discovery's request parser, paging and reply bytes. Only hold page two of delay."""

    def __init__(self):
        super().__init__()
        self.arrived = threading.Event()
        self.release_page = threading.Event()
        self.allow_disconnect = False

    def record(self, ticket, method, path):
        require(isinstance(ticket.request, probe.Directory), "directory_only")
        delayed = ticket.stage == "delay-next"
        with self.lock:
            ticket.row["held"] = delayed
            super().record(ticket, method, path)
        if delayed:
            require(ticket.request.second and not self.arrived.is_set(), "unexpected_delay")
            self.arrived.set()
            require(self.release_page.wait(16), "page_two_gate_timeout")

    def fail(self, ticket, reason):
        # On the old build, editing the form can cancel an already authenticated GET.
        # Record a broken pipe as a disconnect only after witnessing that cancellation.
        if (self.allow_disconnect and ticket and ticket.stage == "delay-next"
                and ticket.valid.is_set() and self.release_page.is_set()
                and reason in {"http_BrokenPipeError", "http_ConnectionResetError", "http_ConnectionAbortedError"}):
            race.Wire.finish(self, ticket, disconnected=True)
        else:
            super().fail(ticket, reason)

    def check(self, count, *, holding=False):
        if self.allow_disconnect and not holding:
            race.Wire.check(self, count)
        else:
            super().check(count, holding=holding)


class Journey(probe.Journey):
    def boot(self, exe, version):
        self.launch(exe, version, draft=self.api.LOCAL_FIRST, answer=self.api.OLD_REPLY)

    def setup(self, baseline, exe, version):
        self.reference = version == BASE
        seed = self.report["seedVersion"]
        self.stage("seed-A-B-on-" + seed.rsplit(".", 1)[-1])
        self.boot(baseline, seed)
        self.api.editor(self.c)
        # Same display name AND same M1. Only the authority, protocol, and saved scope differ.
        for profile in (A, B):
            if profile == B:
                self.open_current()
                self.click("ChatApiNewService")
                self.pick(PRESET, 6)
            self.enter(NAME, catalog.B_NAME)
            self.enter(ADDRESS, self.services[profile.site].address)
            self.enter(ID, profile.model)
            if profile == B:
                self.options(B)
            self.use_key(profile)
            self.save_route(profile.site, write=True)
        self.open_current()
        self.choose(A)
        self.save_route("A")
        self.close()
        self.checkpoint("baseline-closed", closed=True)
        self.stage("reopen-saved-A")
        self.boot(exe, version)
        self.inventory(["A", "B"])
        self.open_current()
        require(self.text(NAME) == catalog.B_NAME and A.model == B.model, "same_name_control_missing")
        self.checkpoint("saved-A-B")

    def press(self, button):
        self.reach(button)
        self.click(button)

    def reset(self):
        self.press(RESET)
        self.wait(lambda: RESET not in self.ids(), "discard_not_applied")
        self.fields(A)

    def trial_prompt(self, model=A.model, *, temporary=False, limit=None):
        require(self.text(ID) == model and CONFIRM not in self.ids(), "wrong_trial_start")
        self.press(TRY)
        self.wait(lambda: {CONFIRM, BACK, CAPTION} <= self.ids(), "trial_confirmation_missing")
        text = self.c.req("value", CAPTION)["value"]
        origin = "新填写的密钥|newly entered key" if temporary else "已保存的密钥|saved key"
        require(not any(token in text for token in self.api.KEYS.values())
                and self.services["A"].authority in text and model in text
                and re.search(r"服务\s*1\b|service\s+1\b", text, re.I) and re.search(origin, text, re.I)
                and re.search("计费|收费|费用|charg|cost|bill", text, re.I), "wrong_trial_confirmation")
        if limit is not None:
            require(re.search(rf"最多请求\s*{limit}\s*个输出词元|up to\s+{limit}\s+output tokens", text, re.I),
                    "stale_trial_limit")
        self.wire.check(self.sent)

    def no_consent(self):
        return {BACK, CONFIRM, CAPTION}.isdisjoint(self.ids())

    def draft_key(self):
        self.expect_target(A)
        require(self.c.req("fixture-chat-api-key", "ChatApiKey", "B") is True, "fixture_key_input")
        self.wait(lambda: RESET in self.ids(), "key_draft_missing")

    def local_case(self):
        results = self.report["observations"]["local"] = {}
        draft_address = self.services["A"].address + "/unsaved"
        for kind in ("key", "temperature", "address"):
            self.stage("local-with-" + kind)
            if kind == "key":
                self.draft_key()
            elif kind == "address":
                self.enter(ADDRESS, draft_address)
                self.wait(lambda: RESET in self.ids(), "address_draft_missing")
            else:
                self.enter(TEMP, TEMPERATURE)
                self.wait(lambda: RESET in self.ids(), "parameter_draft_missing")
            self.checkpoint(kind + "-before-local")
            previous = self.api.status(self.c)
            self.press(LOCAL)
            self.wait(lambda: "ChatApiEditor" not in self.ids() or self.api.status(self.c) not in ("", previous),
                      "local_had_no_effect")
            stayed = "ChatApiEditor" in self.ids()
            result = results[kind] = dict(editorOpen=stayed, draftRetained=False, warning=False)
            if stayed:
                message = self.api.status(self.c).lower()
                result["warning"] = ("保存" in message and "放弃" in message or
                                     "save" in message and "discard" in message)
                require(result["warning"] and RESET in self.ids() and self.c.info(RESET)["enabled"],
                        "draft_not_protected")
                if kind == "address":
                    require(self.text(ADDRESS) == draft_address and self.text(NAME) == catalog.B_NAME
                            and self.text(ID) == A.model
                            and all(self.selected_id(box) == "0" for box in (SERVICE, MODEL, PRESET)),
                            "draft_address_or_target_changed")
                else:
                    self.fields(A if kind == "key" else replace(A, temperature=float(TEMPERATURE)))
                self.check_route()
                self.checkpoint(kind + "-blocked-local")
                if kind == "key":
                    # Ask the UI for the key *source*, never for the password.
                    self.trial_prompt(temporary=True)
                    self.press(BACK)
                    self.wait(self.no_consent, "trial_not_cancelled")
                result["draftRetained"] = True
                self.reset()
                self.checkpoint(kind + "-discarded")
                self.save_route(None)
            else:
                self.wait(lambda: "CloseSettingsButton" not in self.ids(), "local_editor_not_closed")
                self.selected["A"] = None
                self.check_route()
                self.checkpoint(kind + "-switched-with-draft", changed=True)
                require(self.reference, "local_discarded_unsaved_" + kind)
            self.inventory(["A", "B"])
            self.open(settings=True)
            self.choose(A)
            self.save_route("A")
            self.open_current()
            result.update(localVerified=True, restoredA=True)
            self.checkpoint(kind + "-back-to-A")

    def busy(self):
        return (race.STOP in self.ids() and self.c.info(race.STOP)["enabled"]
                and not self.c.info(FETCH)["enabled"] and not self.c.info(TRY)["enabled"]
                and bool(re.search("正在连接|Connecting", self.feedback(), re.I)))

    def idle(self):
        return race.Journey.idle(self)

    def delay(self):
        self.stage("delay")
        self.fields(A)
        self.expect_target(A)
        self.reach(FETCH)
        self.wire.check(self.sent)
        self.wire.arm("delay", probe.Directory(A))
        self.c.click(FETCH)
        result = self.report["observations"]["delay"] = {}
        try:
            self.wait(self.wire.arrived.is_set, "second_page_not_received")
            self.sent += 2
            self.wire.check(self.sent, holding=True)
            require(self.busy(), "no_pending_state_at_page_two")
            self.enter(TEMP, TEMPERATURE)
            result["busyAfterTemperature"] = self.busy()
            self.enter(LIMIT, MAX_TOKENS)
            result["busyAfterMaxTokens"] = self.busy()
            self.enter(ID, MANUAL)
            result["busyAfterModel"] = self.busy()
            require(self.text(TEMP) == TEMPERATURE and self.text(LIMIT) == MAX_TOKENS
                    and self.text(ID) == MANUAL and RESET in self.ids(),
                    "edits_missing_while_held")
            self.wire.check(self.sent, holding=True)
            self.wire.allow_disconnect = self.reference and not result["busyAfterModel"] and self.idle()
        finally:
            self.wire.release_page.set()
        def settled():
            last = self.wire.snapshot()[-1]
            return (last["replied"] or last.get("disconnected")) and self.idle()

        self.wait(settled, "second_page_not_settled")
        self.wire.check(self.sent)
        result.update(directoryReady={LIST, SEARCH} <= self.ids(), manualModelKept=self.text(ID) == MANUAL,
                      temperatureKept=self.text(TEMP) == TEMPERATURE, maxTokensKept=self.text(LIMIT) == MAX_TOKENS)
        require(result["manualModelKept"] and result["temperatureKept"] and result["maxTokensKept"]
                and RESET in self.ids(),
                "late_directory_overwrote_manual_edits")
        if result["directoryReady"]:
            require(self.c.info(LIST)["enabled"] and self.selected_id(LIST) is None
                    and probe.count_feedback(self.feedback()), "wrong_delayed_directory")
            self.search(FILTER)
            self.excluded(A.model)
            self.excluded(probe.EXTRA)
            require(self.c.info(LIST)["enabled"] and self.text(ID) == MANUAL, "missing_page_two_choice")
        else:
            require(self.reference and self.wire.allow_disconnect and not self.feedback()
                    and {LIST, SEARCH}.isdisjoint(self.ids()), "incomplete_delayed_directory")
        self.checkpoint("page-two-settled")
        require(self.reference or (result["busyAfterTemperature"] and result["busyAfterMaxTokens"]
                                   and result["busyAfterModel"]),
                "manual_edit_interrupted_fetch")
        if not self.reference:
            self.trial_prompt(MANUAL, limit=MAX_TOKENS)
            self.enter(TEMP, "0.5")
            self.wait(self.no_consent, "temperature_kept_stale_confirmation")
            self.filtered()
            self.trial_prompt(MANUAL, limit=MAX_TOKENS)
            self.enter(LIMIT, "73")
            self.wait(self.no_consent, "max_tokens_kept_stale_confirmation")
            self.filtered()
            result["trialRevokedOnMaxTokens"] = True
            self.trial_prompt(MANUAL, limit="73")
            self.enter(ID, A.model)
            self.wait(self.no_consent, "model_kept_stale_confirmation")
            self.choose_m2(A.model)
            result["trialRevokedOnBothEdits"] = True
            self.checkpoint("edited-preview-no-consent")
        self.reset()
        self.cancel()
        self.open_current()
        self.checkpoint("delay-discarded")

    def invalidate(self):
        results = self.report["observations"]["invalidate"] = {}
        for kind in ("service", "address", "credential"):
            self.fetch("boundary-" + kind, A)
            self.search(FILTER)
            self.trial_prompt()
            if kind == "service":
                self.choose(B)
            elif kind == "address":
                self.enter(ADDRESS, self.services["A"].address + "/changed")
            else:
                self.draft_key()
            self.wait(lambda: self.no_consent() and {LIST, SEARCH}.isdisjoint(self.ids())
                      and self.idle() and not self.feedback(), "stale_directory_or_confirmation_" + kind)
            require(self.text(ID) == A.model, "boundary_changed_model")
            self.check_route()
            self.checkpoint("revoked-" + kind)
            if kind == "service":
                self.choose(A)
            else:
                self.reset()
            self.no_results()
            results[kind] = dict(directoryCleared=True, confirmationRevoked=True)

    def filtered(self):
        require({LIST, SEARCH} <= self.ids() and self.c.info(LIST)["enabled"]
                and self.c.req("value", SEARCH)["value"] == FILTER, "missing_filter")
        self.excluded(A.model)
        self.excluded(probe.EXTRA)

    def choose_m2(self, before):
        self.filtered()
        require(self.selected_id(LIST) is None and self.text(ID) == before, "implicit_directory_selection")
        self.reach(LIST)
        popup = self.c.popup_select(LIST, ALT.model)
        require(popup.get("popupOpened") and popup.get("route") == "uia-popup-selection-item"
                and popup.get("selected") == ALT.model and self.selected_id(LIST) == ALT.model
                and not self.c.info(LIST)["expanded"], "wrong_native_choice")
        self.wait(lambda: self.text(ID) == ALT.model and RESET in self.ids(), "M2_did_not_fill")
        self.report["popups"].append(dict(stage=self.report["stage"], requested=ALT.model,
                                          selected=ALT.model, route=popup["route"]))
        self.checkpoint("M2-on-" + ("saved" if before else "adding"))

    def hint(self, step, expected, *, check_directory=False):
        hint = self.c.req("value", HINT)["value"].strip() if HINT in self.ids() else ""
        require(not any(token in hint for token in (*self.api.KEYS.values(), probe.TEST_REPLY, probe.ERROR_BODY)),
                "private_data_in_replacement_hint")
        state = replacement_state(hint, self.feedback())
        self.report["observations"].setdefault("replacement", {})[step] = state
        # The reference can only record observations, never certify the new behavior.
        if not self.report["reference110"] or not expected or step == "selected":
            check_hint(state, expected, step, check_directory=check_directory and not self.report["reference110"])

    def replacement_case(self):
        self.stage("edit-replacement")
        self.enter(TEMP, TEMPERATURE)
        self.hint("temperature", True, check_directory=True)
        self.enter(LIMIT, MAX_TOKENS)
        self.hint("limit", True, check_directory=True)
        self.trial_prompt(ALT.model, limit=MAX_TOKENS)
        self.press(BACK)
        self.wait(self.no_consent, "replacement_trial_not_cancelled")
        self.hint("cancelled", True, check_directory=True)
        self.filtered()
        require(self.selected_id(MODEL) == "0" and self.text(ID) == ALT.model
                and self.text(TEMP) == TEMPERATURE and self.text(LIMIT) == MAX_TOKENS,
                "replacement_draft_changed")
        self.checkpoint("replacement-after-cancel")
        self.enter(ID, A.model)
        self.wait(lambda: self.selected_id(LIST) is None, "old_directory_choice_left")
        self.hint("reverted", False)
        self.choose_m2(A.model)
        self.hint("reselected", True, check_directory=True)

    def sibling_case(self):
        # Begin on saved M1. Select M1 from the directory too, so both the
        # pending confirmation and a *real* selection must disappear on M2.
        start = self.sent
        self.fetch("sibling", A)
        self.search(A.model)
        self.excluded(ALT.model)
        self.excluded(probe.EXTRA)
        self.pick(LIST, A.model)
        self.fields(A)
        require(RESET not in self.ids(), "same_model_created_draft")
        self.trial_prompt()
        require(self.selected_id(LIST) == A.model, "sibling_control_unselected")
        self.checkpoint("M1-selected-with-consent-pending")
        self.choose(ALT)
        ids = self.ids()
        present = {LIST, SEARCH} <= ids
        state = self.report["observations"]["sibling"] = dict(
            directory=present,
            filterKept=present and self.c.req("value", SEARCH)["value"] == A.model,
            selectionCleared=self.selected_id(LIST) is None if present else None,
            confirmationRevoked=self.no_consent())
        require(state["confirmationRevoked"] and RESET not in ids, "sibling_kept_confirmation_or_draft")
        self.check_route()
        self.hint("savedSibling", False)
        self.checkpoint("M1-to-M2")
        if present:
            require(state["filterKept"] and state["selectionCleared"] and self.c.info(LIST)["enabled"],
                    "sibling_stale_choice_or_lost_filter")
            self.excluded(ALT.model)
            self.excluded(probe.EXTRA)
        else:
            require(self.report["reference110"] and {LIST, SEARCH}.isdisjoint(ids), "sibling_directory_lost")
            # Measure the extra user action only on the previous build.
            self.fetch("reference-sibling-refetch", ALT)
        self.search(FILTER)
        self.filtered()
        self.pick(LIST, ALT.model)
        self.fields(ALT)
        self.choose(B)
        require({LIST, SEARCH, RESET}.isdisjoint(self.ids()) and self.no_consent() and not self.feedback(),
                "B_inherited_A_directory_or_draft")
        self.hint("otherService", False)
        self.check_route()
        self.checkpoint("M2-to-B")
        state.update(gets=self.sent-start, BFieldsReadBack=True)
        require(state["gets"] == (2 if present else 4), "unexpected_sibling_requests")

    def catalog_case(self, exe, version):
        start = self.sent
        self.fields(A)
        self.fetch("catalog", A)
        self.search(FILTER)
        self.choose_m2(A.model)
        require(self.selected_id(MODEL) == "0", "selection_moved_before_save")
        extended = self.report["reference110"] or version == NEXT_TARGET
        self.hint("selected", True, check_directory=extended)
        if extended:
            self.replacement_case()
        self.stage("discard-M2")
        self.reset()
        if extended:
            self.hint("discard", False)
        result = self.report["observations"]["catalog"] = {}
        for step in ("discard", "add"):
            if step == "add":
                self.stage("add-model-to-A")
                self.press(ADD)
                self.wait(lambda: ADDRESS not in self.ids() and ID in self.ids(), "no_add_editor")
                self.expect_target(A, adding=True)
                require(not self.text(ID) and not self.text(TEMP) and not self.text(LIMIT)
                        and self.selected_id(catalog.STREAM) == "0", "add_form_not_blank")
            present = {SEARCH, LIST} <= self.ids()
            result[step] = dict(directory=present, filterKept=present and self.c.req("value", SEARCH)["value"] == FILTER,
                                unselected=self.selected_id(LIST) is None if present else None)
            self.checkpoint("catalog-" + step)
            if present:
                self.filtered()
                require(result[step]["unselected"], "inherited_selection_" + step)
            else:
                require(self.reference and {SEARCH, LIST}.isdisjoint(self.ids()), "directory_lost_" + step)
        if not result["add"]["directory"]:
            # Measurement only on .109: following the prompt requires a second complete fetch.
            self.fetch("reference-refetch", A, adding=True)
            self.search(FILTER)
        self.choose_m2("")
        if extended:
            self.hint("adding", False)
        self.options(ALT)
        self.save_route("A2", write=True)
        self.close()
        self.checkpoint("M2-closed", closed=True)
        self.stage("reopen-M2")
        self.boot(exe, version)
        self.inventory(["A", "A2", "B"])
        self.open_current()
        self.choose(A)
        if extended:
            self.sibling_case()
        else:
            self.choose(B)
        self.choose(ALT)
        self.checkpoint("M1-M2-B-read-back")
        result.update(gets=self.sent-start-self.report["observations"].get("sibling", {}).get("gets", 0),
                      bothModelsPersisted=True, BFieldsReadBack=True)
        require(result["gets"] == (2 if result["add"]["directory"] else 4), "unexpected_catalog_requests")


def verify_wire(wire, report):
    expected = []
    for case in report["cases"]:
        if case == "delay":
            expected.append("delay")
        if case == "invalidate":
            expected.extend(["boundary-service", "boundary-address", "boundary-credential"])
        if case == "catalog":
            expected.append("catalog")
            if report["reference109"] and not report["observations"]["catalog"]["add"]["directory"]:
                expected.append("reference-refetch")
            if report["reference110"] or report["targetVersion"] == NEXT_TARGET:
                expected.append("sibling")
                if report["reference110"] and not report["observations"]["sibling"]["directory"]:
                    expected.append("reference-sibling-refetch")
    rows = wire.snapshot()
    wire.check(len(expected) * 2)
    order = [(name + suffix, page, path) for name in expected
             for suffix, page, path in [("", 1, probe.MODELS), ("-next", 2, probe.NEXT)]]
    require([(r["stage"], r["page"], r["path"]) for r in rows] == order
            and all(r["method"] == "GET" and r["site"] == "A" and r["messages"] == 0
                    and r["verified"] and not r["trial"] and r["status"] == 200
                    and r["held"] == (r["stage"] == "delay-next") for r in rows),
            "wrong_requests_or_unverified_pages")
    report["getCount"] = len(rows)
    report["postCount"] = 0


def exercise(api, baseline, exe, root, wire, report):
    """Run in an empty, disposable directory under the requested receipt directory."""
    run = api.run
    name = "PrivateApiContinuity" + uuid.uuid4().hex
    version = report["targetVersion"]

    class Client(api.PrivateClient):
        def req(self, action, id="", value=None):
            catalog.hook_target(action, id, value)
            require(action != "capture" and not (action == "click" and id == CONFIRM), "forbidden_operation")
            return super().req(action, id, value)

    with ExitStack() as stack:
        desktop = run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)
        stack.callback(run.close_desktop, desktop)
        client = Client(baseline, root, False, desktop=(name, desktop))
        client.prepare_fixture()
        catalog.validate_fixture(client, root, run)
        settings = api.seed(root)
        local = stack.enter_context(api.local_fixture(root, report["local"]))
        services = {site: stack.enter_context(probe.receiver(api, wire, site)) for site in ("A", "B")}
        stack.callback(client.stop)
        stack.callback(wire.release_page.set)
        report["listeners"] = {site: server.authority for site, server in services.items()}
        require(len({s.server_address[1] for s in services.values()} |
                    {run.get(root / "runtime/model-service.json")["port"]}) == 3, "listener_collision")
        parameters = (api, client, local, services, settings, wire, report)
        task = Journey(*parameters) if version == BASE else Journey(*parameters, candidate=version)
        require(task.candidate_version == version, "wrong_candidate_helper")
        task.setup(baseline, exe, version)
        for case in report["cases"]:
            start = task.sent
            if case == "local":
                task.local_case()
            elif case == "delay":
                task.delay()
            elif case == "invalidate":
                task.invalidate()
            elif case == "catalog":
                task.catalog_case(exe, version)
            else:
                raise catalog.CheckError("unknown_case")
            report["completed"].append(dict(case=case, gets=task.sent-start))
            task.write()
        task.stage("normal-exit")
        task.cancel()
        task.check_route()
        task.checkpoint("closed-editor")
        task.close()
    task.checkpoint("drained", closed=True, drained=True)
    verify_wire(wire, report)
    launches = report["launches"]
    require([row["version"] for row in launches] == [report["seedVersion"], version] + ([version] if "catalog" in report["cases"] else [])
            and all(row["normalExit"] for row in launches), "incomplete_launch_sequence")
    require([row["case"] for row in report["completed"]] == report["cases"]
            and report["local"]["released"] and report["local"]["generations"] == 0, "incomplete_journey")


def baseline_identity(api, exe, version=BASE):
    manifest_hash = {BASE: BASE_MANIFEST, TARGET: TARGET_MANIFEST}[version]
    identity = catalog.artifact(api, exe, version)
    manifest = exe.with_name("release-manifest.json")
    require(catalog.digest(manifest) == manifest_hash, "wrong_baseline_manifest")
    content = api.run.get(manifest)
    digests = {row["Path"]: row["Sha256"].lower() for row in content["Files"]}
    require(content["Version"] == version and content["Executable"] == exe.name
            and identity["exeSha256"] == content["ExecutableSha256"].lower()
            and all(digests.get(name) == row["sha256"] for name, row in identity["assemblies"].items()),
            "baseline_payload_mismatch")
    return dict(identity, manifest=manifest_hash)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    baseline = parser.add_mutually_exclusive_group(required=True)
    baseline.add_argument("--baseline-exe", type=Path)
    baseline.add_argument("--reference-109", action="store_true")
    baseline.add_argument("--reference-110", action="store_true")
    parser.add_argument("--candidate-version", choices=(TARGET, NEXT_TARGET))
    parser.add_argument("--case", choices=("all", *CASES), default="all")
    args = parser.parse_args(argv)
    if args.reference_109 or args.reference_110:
        if args.candidate_version:
            parser.error("Reference runs do not accept a candidate version")
        args.seed = args.version = BASE if args.reference_109 else TARGET
    else:
        args.version = args.candidate_version or TARGET
        args.seed = TARGET if args.version == NEXT_TARGET else BASE
    return parser, args


def main(argv=None):
    parser, args = parse_args(argv)
    reference = args.reference_109 or args.reference_110
    cases = ([case for case in CASES if not (args.reference_109 and case == "invalidate")]
             if args.case == "all" else [args.case])
    wire = Wire()
    report = dict(status="RUNNING", reference109=args.reference_109, reference110=args.reference_110,
                  seedVersion=args.seed, targetVersion=args.version, requestedCase=args.case,
                  apiContinuityVerified=False,
                  cases=cases, stage="preflight", operation="paths", launches=[], checks=[], menus=[],
                  popups=[], observations={}, completed=[], local={}, requests=[])
    receipt = api = None
    try:
        require(__debug__, "optimized_interpreter")
        out = catalog.single_output(parser, args)
        exe = catalog.single_candidate(args.exe, out)
        old = exe if reference else catalog.single_candidate(args.baseline_exe, out)
        out.mkdir(parents=True, exist_ok=False)
        receipt = out / "receipt.json"
        here = Path(__file__).resolve().parent
        helpers = [catalog, probe, race]
        require(all(Path(m.__file__).resolve() == here / (m.__name__ + ".py") for m in helpers),
                "wrong_probe_directory")
        api = catalog.load_helpers(here)
        report["operation"] = "artifact-identity"
        report["baseline"] = baseline_identity(api, old, args.seed)
        report["target"] = report["baseline"] if reference else catalog.artifact(api, exe, args.version)
        files = [Path(__file__), *(Path(m.__file__) for m in [*helpers, api, api.run]),
                 api.run.HOOK, here / "fixtures/service/ModelFixture.cs",
                 here / "operations.py", here / "window_layout.py", here / "fixtures/video-model-profiles.json"]
        report["probes"] = {f.name: catalog.digest(f) for f in files}
        report.update(stage="private-fixture", operation="setup")
        api.run.put(receipt, report)
        with tempfile.TemporaryDirectory(prefix="private-continuity-", dir=out) as folder:
            root = Path(folder).resolve(strict=True)
            require(root.parent == out, "unsafe_fixture_root")
            exercise(api, old, exe, root, wire, report)
        report.update(stage="recheck", operation="identity-and-release")
        require(not root.exists() and baseline_identity(api, old, args.seed) == report["baseline"]
                and (reference or catalog.artifact(api, exe, args.version) == report["target"])
                and {f.name: catalog.digest(f) for f in files} == report["probes"],
                "inputs_changed_or_private_root_left")
        report.update(stage="complete", operation="complete", temporaryRootReleased=True,
                      status="OBSERVED" if reference else "PASS",
                      apiContinuityVerified=(not reference and args.case == "all"
                                             and report["cases"] == list(CASES)))
    except (Exception, KeyboardInterrupt) as exc:
        safe = isinstance(exc, catalog.CheckError) or api is not None and isinstance(exc, api.ProbeError)
        report.update(status="FAIL", reason=wire.failure or (str(exc) if safe else type(exc).__name__),
                      location=[(Path(f.filename).name, f.name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)])
    report["requests"] = wire.snapshot()
    if receipt is not None:
        receipt.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(report["status"], report["stage"], report["operation"], report.get("reason", ""))
    return 0 if report["status"] in ("OBSERVED", "PASS") else 1


if __name__ == "__main__":
    raise SystemExit(main())
