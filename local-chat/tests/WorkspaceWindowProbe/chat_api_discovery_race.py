"""Private editor cancellation and delayed-directory checks. Synthetic GETs only.

python -B chat_api_discovery_race.py --exe STAGED_EXE --out NEW_DIRECTORY
Pass --candidate-version for .110, .111 or .113. The default is 1.0.14.109.
"""
from contextlib import ExitStack, contextmanager
import json
from pathlib import Path
import re
import socketserver
import tempfile
import threading
import traceback
import uuid

import chat_api_catalog as catalog
import chat_api_discovery as probe
from chat_api_discovery import A, B, ADDRESS, BACK, CONFIRM, FETCH, ID, LIST, PRESET, SEARCH, TRY, require

STOP = "ChatApiStopTestButton"
MODELS = {"A": [A.model, "race-a-only", "race-extra"], "B": [B.model, "race-b-only"]}
ORDER = [("stop-A", "A"), ("edit-key-A", "A"), ("switch-A", "A"), ("current-B", "B"),
         ("change-protocol", "A"), ("change-path", "A")]


class Wire(catalog.WireLog):
    def verify(self, ticket, site, host, method, path, headers, keys, forbidden):
        probe.verify_get(ticket.request, site, host, method, path, headers, keys, forbidden)
        with self.lock:
            ticket.row.update(verified=True, method=method, path=path, held=not ticket.gate.is_set(),
                              auth="Bearer" if site == "A" else "x-api-key", messages=0)
            ticket.valid.set()

    def finish(self, ticket, *, disconnected):
        with self.lock:
            require(ticket.valid.is_set() and ticket.gate.is_set() and not ticket.sent.is_set(),
                    "early_or_duplicate_response")
            require(not disconnected or ticket.row["held"], "unexpected_disconnect")
            ticket.row.update(replied=not disconnected, disconnected=disconnected)
            ticket.sent.set()

    def check(self, count, *, holding=False):
        with self.lock:
            self.healthy()
            require(not holding and self.pending is None and len(self.rows) == count, "wrong_request_count")
            for row in self.rows:
                require(row["verified"] and (row["replied"] or row.get("disconnected") and row["held"]),
                        "unverified_or_unreleased_request")


@contextmanager
def receiver(api, wire, site):
    forbidden = (api.LOCAL_FIRST, api.OLD_BODY, api.OLD_FILE, api.MEMORY_ID, api.SIBLING,
                 api.OLD_QUESTION, api.OLD_REPLY, api.RULE, probe.TEST_TEXT)

    class Handler(api.Handler):
        def receive(self):
            self.close_connection = True
            ticket = self.server.ticket
            wire.verify(ticket, site, self.server.authority, self.command, self.path,
                        self.headers.items(), api.KEYS, forbidden)
            require(ticket.gate.wait(18), "release_timeout")
            body = json.dumps(dict(data=[dict(id=item) for item in MODELS[site]])).encode()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                wire.finish(ticket, disconnected=True)
            else:
                wire.finish(ticket, disconnected=False)

        do_GET = do_POST = receive

    class Server(api.Endpoint):
        # One worker per port. B can complete while A is still at its gate.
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
                require(self.ticket.sent.is_set(), "unhandled_request")
            except catalog.CheckError as exc:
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
            # A failed UI assertion must not leave shutdown waiting on an unreleased gate.
            ticket = getattr(server, "ticket", None)
            if ticket is not None:
                ticket.gate.set()
            server.shutdown()
            worker.join()


class Journey(probe.Journey):
    def setup(self, exe):
        self.stage("setup")
        self.launch(exe, self.candidate_version, draft=self.api.LOCAL_FIRST, answer=self.api.OLD_REPLY)
        self.api.editor(self.c)
        self.enter(ADDRESS, self.services["A"].address)
        self.enter(ID, A.model)
        self.use_key(A)
        self.save_route("A", write=True)
        self.open_current()
        self.click("ChatApiNewService")
        self.pick(PRESET, 6)
        self.enter("ChatApiName", catalog.B_NAME)
        self.enter(ADDRESS, self.services["B"].address)
        self.enter(ID, B.model)
        self.options(B)
        self.use_key(B)
        self.save_route("B", write=True)
        self.open_current()
        self.choose(A)
        self.save_route("A")
        self.open_current()

    def idle(self):
        return STOP not in self.ids() and self.c.info(FETCH)["enabled"] and self.c.info(TRY)["enabled"]

    def cleared(self):
        return {LIST, SEARCH, CONFIRM, BACK}.isdisjoint(self.ids()) and self.idle()

    def start(self, name, profile, *, hold=False):
        self.stage(name)
        self.fields(profile)
        self.reach(FETCH)
        ticket = self.wire.arm(name, probe.Directory(profile), hold=hold)
        self.c.click(FETCH)
        self.wait(ticket.valid.is_set, "missing_valid_get")
        self.sent += 1
        if hold:
            self.wait(lambda: STOP in self.ids() and self.c.info(STOP)["enabled"]
                      and not self.c.info(FETCH)["enabled"] and not self.c.info(TRY)["enabled"]
                      and re.search("正在连接|Connecting", self.feedback(), re.I), "no_pending_state")
            require(not ticket.sent.is_set(), "held_response_escaped")
            self.report["pending"].append(name)
        else:
            self.wait(ticket.sent.is_set, "missing_immediate_response")
            self.wait(lambda: self.idle() and {LIST, SEARCH} <= self.ids()
                      and self.c.info(LIST)["enabled"] and str(len(MODELS[profile.site])) in self.feedback(),
                      "directory_unavailable")
            self.fields(profile)
        return ticket

    def release(self, ticket):
        require(not ticket.sent.is_set() and not ticket.gate.is_set(), "old_request_already_released")
        ticket.gate.set()
        self.wait(ticket.sent.is_set, "held_response_not_settled")
        self.wire.check(self.sent)

    def cancellation(self, *, edit):
        name = "edit-key-A" if edit else "stop-A"
        ticket = self.start(name, A, hold=True)
        if edit:
            # Change the password only while A is already in flight. Never send this draft.
            self.expect_target(A)
            require(self.c.req("fixture-chat-api-key", "ChatApiKey", "B") is True, "draft_key_not_entered")
            self.wait(lambda: "ChatApiResetDraft" in self.ids() and self.cleared()
                      and not self.feedback(), "draft_key_did_not_cancel")
        else:
            self.reach(STOP)
            self.c.click(STOP)
            self.wait(lambda: self.cleared() and re.search("已停止|Stopped", self.feedback(), re.I),
                      "stop_did_not_cancel")
        notice = self.feedback()
        self.release(ticket)
        self.checkpoint(name)
        self.fields(A)
        require(self.cleared() and self.feedback() == notice, "late_A_replaced_cancelled_state")
        if edit:
            self.click("ChatApiResetDraft")
            self.wait(lambda: "ChatApiResetDraft" not in self.ids(), "draft_key_was_not_discarded")

    def assert_b(self):
        self.fields(B)
        require(self.idle() and {LIST, SEARCH} <= self.ids() and self.selected_id(LIST) is None,
                "B_picker_not_ready")
        # A and B share M1. Distinguish their lists without selecting or editing a model.
        for text, expected in (("race-a-only", False), ("race-b-only", True), ("", True)):
            self.search(text)
            self.wait(lambda: self.c.info(LIST)["enabled"] == expected, "wrong_B_directory")
        require(self.text(ID) == B.model and "ChatApiResetDraft" not in self.ids(), "B_form_edited")

    def delayed_switch(self):
        held = self.start("switch-A", A, hold=True)
        self.choose(B)
        self.wait(self.cleared, "B_inherited_A_pending_state")
        self.start("current-B", B)
        self.assert_b()
        status = self.feedback()
        self.report["BVerifiedBeforeRelease"] = True
        self.release(held)
        self.checkpoint("B-after-A")
        self.assert_b()
        require(self.feedback() == status, "late_A_replaced_B_feedback")
        self.report["BVerifiedAfterRelease"] = True
        self.check_route()  # The chat itself still uses saved A.
        self.stage("discard-stale-confirmation")
        self.reach(TRY)
        self.c.click(TRY)
        self.wait(lambda: {CONFIRM, BACK, "ChatApiTryCaption"} <= self.ids()
                  and self.services["B"].authority in self.c.req("value", "ChatApiTryCaption")["value"],
                  "no_B_confirmation")
        self.choose(A)
        self.wait(self.cleared, "confirmation_followed_other_account")
        self.checkpoint("confirmation-revoked-no-post")

    def clear_directory(self, *, protocol):
        name = "change-protocol" if protocol else "change-path"
        self.start(name, A)
        if protocol:
            self.pick(PRESET, 6)
        else:
            self.enter(ADDRESS, self.services["A"].address + "/different")
        self.wait(lambda: self.cleared() and not self.feedback() and "ChatApiResetDraft" in self.ids(),
                  "old_directory_still_visible")
        require(self.text(ID) == A.model, "changed_route_replaced_model")
        self.checkpoint(name)
        self.click("ChatApiResetDraft")
        self.fields(A)


def exercise(api, exe, root, wire, report, candidate=probe.VERSION):
    run = api.run
    name = "PrivateApiRace" + uuid.uuid4().hex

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
        local = stack.enter_context(api.local_fixture(root, report["local"]))
        servers = {site: stack.enter_context(receiver(api, wire, site)) for site in ("A", "B")}
        stack.callback(client.stop)
        report["listeners"] = {site: server.authority for site, server in servers.items()}
        require(len({s.server_address[1] for s in servers.values()} |
                    {run.get(root / "runtime/model-service.json")["port"]}) == 3, "listener_collision")
        task = Journey(api, client, local, servers, settings, wire, report, candidate)
        task.setup(exe)
        task.cancellation(edit=False)
        task.cancellation(edit=True)
        task.delayed_switch()
        task.clear_directory(protocol=True)
        task.clear_directory(protocol=False)
        task.cancel()
        task.check_route()
        task.checkpoint("discarded-editor")
        task.close()
    task.checkpoint("drained", closed=True, drained=True)
    rows = wire.snapshot()
    require([(r["stage"], r["site"]) for r in rows] == ORDER
            and [r["stage"] for r in rows if r["held"]] == report["pending"] == [s for s, _ in ORDER[:3]]
            and report["BVerifiedBeforeRelease"] and report["BVerifiedAfterRelease"], "incomplete_race")
    require(len(report["launches"]) == 1 and report["launches"][0]["version"] == candidate
            and report["launches"][0]["normalExit"]
            and report["local"]["released"] and report["local"]["generations"] == 0, "incomplete_exit")


def parse_args(argv=None):
    return probe.parse_args(argv, description=__doc__)


def main():
    parser, args = parse_args()
    candidate = args.candidate_version
    wire = Wire()
    report = dict(status="RUNNING", apiDiscoveryRaceVerified=False, stage="preflight", operation="paths",
                  expectedCandidateVersion=candidate, launches=[], checks=[], pending=[],
                  BVerifiedBeforeRelease=False, local={}, requests=[])
    api = receipt = None
    try:
        require(__debug__, "python_optimization_not_supported")
        out = catalog.single_output(parser, args)
        exe = catalog.single_candidate(args.exe, out)
        out.mkdir(parents=True, exist_ok=False)
        receipt = out / "receipt.json"
        here = Path(__file__).resolve().parent
        require(probe.VERSION == "1.0.14.109" and candidate in catalog.DISCOVERY_VERSIONS
                and Path(probe.__file__).resolve() == here / "chat_api_discovery.py"
                and Path(catalog.__file__).resolve() == here / "chat_api_catalog.py", "wrong_helpers")
        api = catalog.load_helpers(here)
        report["target"] = catalog.artifact(api, exe, candidate)
        files = [Path(__file__), Path(probe.__file__), Path(catalog.__file__), Path(api.__file__),
                 Path(api.run.__file__), api.run.HOOK, here / "fixtures/service/ModelFixture.cs"]
        report["probes"] = {f.name: catalog.digest(f) for f in files}
        report.update(stage="private-fixture", operation="setup")
        api.run.put(receipt, report)
        with tempfile.TemporaryDirectory(prefix="private-race-", dir=out) as folder:
            root = Path(folder).resolve(strict=True)
            require(root.parent == out, "unsafe_fixture_root")
            exercise(api, exe, root, wire, report, candidate)
        report.update(stage="recheck", operation="identity_and_cleanup")
        require(not root.exists() and catalog.artifact(api, exe, candidate) == report["target"]
                and {f.name: catalog.digest(f) for f in files} == report["probes"], "inputs_changed_or_root_left")
        report.update(status="PASS", stage="complete", operation="complete",
                      temporaryRootReleased=True, apiDiscoveryRaceVerified=True)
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
