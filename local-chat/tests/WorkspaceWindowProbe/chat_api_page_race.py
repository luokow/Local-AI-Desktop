"""Hold A's second authenticated page across three edits in one private .110 or .111 window.

python -B chat_api_page_race.py --exe STAGED_EXE --out NEW_DIRECTORY [--candidate-version 1.0.14.111]
Only synthetic loopback directories are requested. No trial or chat is submitted.
"""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import tempfile
import traceback
import uuid

import chat_api_catalog as catalog
import chat_api_continuity as continuity
import chat_api_discovery as probe
import chat_api_discovery_race as race
from chat_api_discovery import (
    A, ALT, B, ADDRESS, CONFIRM, FETCH, ID, LIST, MODEL, PRESET, SEARCH, SERVICE, TRY, require,
)


VERSION = "1.0.14.110"
CASES = ("address", "credential", "service")


class Wire(race.Wire):
    """A uses discovery's two-page receiver, B uses race's one-page receiver.

    Share a single expectation across the ports, including while A is blocked.
    Only the authenticated second page may disconnect after the UI revoked it.
    """
    page = approved = None

    def record(self, ticket, method, path):
        with self.lock:
            request = ticket.request
            require(isinstance(request, probe.Directory) and request.profile == A, "unexpected_A_request")
            ticket.row["held"] = request.second
            probe.Wire.record(self, ticket, method, path)
            if not request.second:
                # record auto-arms the next page. Close its gate before accept can take it.
                self.page = self.pending
                self.page.gate.clear()
                return
            require(ticket is self.page, "wrong_held_page")
        require(ticket.gate.wait(16), "page_two_gate_timeout")

    def verify(self, ticket, *args):
        require(ticket.request == probe.Directory(B), "unexpected_B_request")
        super().verify(ticket, *args)
        with self.lock:
            ticket.row.update(page=1, status=200, trial=False)

    def fail(self, ticket, reason):
        if (ticket is not None and ticket is self.approved and ticket.valid.is_set()
                and ticket.gate.is_set() and not ticket.sent.is_set()
                and reason in {"http_BrokenPipeError", "http_ConnectionResetError", "http_ConnectionAbortedError"}):
            self.finish(ticket, disconnected=True)
        else:
            super().fail(ticket, reason)

    def unblock(self):
        with self.lock:
            if self.page is not None:
                self.page.gate.set()


class Journey(continuity.Journey):
    def hold(self, case):
        self.stage(case)
        self.fields(A)
        self.expect_target(A)
        self.check_route()
        require(continuity.RESET not in self.ids() and self.cleared(), "not_clean_before_fetch")
        self.reach(FETCH)
        self.wire.check(self.sent)
        first = self.wire.arm(case, probe.Directory(A))
        self.c.click(FETCH)
        self.wait(lambda: first.sent.is_set() and self.wire.page.valid.is_set(), "missing_second_page")
        held = self.wire.page
        self.sent += 2
        require(held.stage == case + "-next" and not held.gate.is_set() and not held.sent.is_set()
                and self.busy() and {LIST, SEARCH}.isdisjoint(self.ids()), "page_two_not_pending")
        return held

    def cleared(self):
        return self.idle() and self.no_consent() and {LIST, SEARCH}.isdisjoint(self.ids()) and not self.feedback()

    def check_edit(self, case):
        require(self.cleared() and continuity.RESET in self.ids() and self.c.info(continuity.RESET)["enabled"],
                "lost_edit_or_stale_directory_" + case)
        if case == "credential":
            self.fields(A)
        else:
            require(self.text(ADDRESS) == self.services["A"].address + "/changed"
                    and self.text(ID) == A.model
                    and all(self.selected_id(box) == "0" for box in (SERVICE, MODEL, PRESET)),
                    "wrong_address_or_saved_target")
        self.check_route()

    def check_b(self):
        self.fields(B)
        require(self.idle() and self.no_consent() and {LIST, SEARCH} <= self.ids()
                and self.selected_id(LIST) is None and self.c.req("value", SEARCH)["value"] == ""
                and continuity.RESET not in self.ids(), "B_not_ready")
        # Check both A-only pages. M1 is shared and cannot identify either catalog.
        for text, enabled in ((probe.EXTRA, False), ("race-b-only", True), (ALT.model, False),
                              (B.model, True), ("", True)):
            self.search(text)
            self.wait(lambda: self.c.info(LIST)["enabled"] == enabled, "mixed_or_stale_B_catalog")
        self.excluded(probe.EXTRA)
        self.excluded(ALT.model)
        require(self.selected_id(LIST) is None and self.text(ID) == B.model, "B_model_changed")
        self.check_route()

    def exercise_case(self, case):
        start = self.sent
        held = self.hold(case)
        observation = self.report["observations"][case] = dict(pageTwoPending=True)
        if case == "address":
            self.enter(ADDRESS, self.services["A"].address + "/changed")
        elif case == "credential":
            self.draft_key()
        else:
            self.choose(B)
        self.wait(self.cleared, "edit_did_not_revoke_page_two_" + case)
        observation["clearedBeforeRelease"] = True
        if case == "service":
            race.Journey.start(self, "current-B", B)
            self.check_b()
            self.report["BVerifiedBeforeRelease"] = True
        else:
            self.check_edit(case)
        status = self.feedback()
        self.wire.approved = held
        race.Journey.release(self, held)
        self.checkpoint(case + "-settled")
        if case == "service":
            self.check_b()
            self.report["BVerifiedAfterRelease"] = True
        else:
            self.check_edit(case)
        require(self.feedback() == status, "late_A_status_" + case)
        observation.update(gets=self.sent - start, oldPageDisconnected=bool(held.row.get("disconnected")),
                           editorPreserved=True, chatRoute="A")
        if case == "service":
            self.choose(A)
        else:
            self.reset()
        self.fields(A)
        require(self.cleared() and continuity.RESET not in self.ids(), "old_A_results_after_reset")
        self.checkpoint(case + "-back-to-A")


def verify_wire(wire, report):
    expected = [(case + suffix, "A", page, path, "Bearer") for case in CASES
                for suffix, page, path in (("", 1, probe.MODELS), ("-next", 2, probe.NEXT))]
    expected.append(("current-B", "B", 1, probe.MODELS, "x-api-key"))
    wire.check(len(expected))
    rows = wire.snapshot()
    require([(r["stage"], r["site"], r["page"], r["path"], r["auth"]) for r in rows] == expected
            and all(r["method"] == "GET" and r["messages"] == 0 and r["verified"] and not r["trial"]
                    and r["status"] == 200 and r["held"] == (r["page"] == 2) for r in rows),
            "wrong_requests_or_unverified_pages")
    report.update(getCount=len(rows), postCount=0)


def exercise(api, exe, root, wire, report, candidate=VERSION):
    run = api.run
    name = "PrivateApiPageRace" + uuid.uuid4().hex

    class Client(api.PrivateClient):
        def req(self, action, id="", value=None):
            catalog.hook_target(action, id, value)
            require(action != "capture" and not (action == "click" and id in {TRY, CONFIRM, "SendButton"}),
                    "forbidden_operation")
            return super().req(action, id, value)

    with ExitStack() as stack:
        desktop = run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)
        stack.callback(run.close_desktop, desktop)
        client = Client(exe, root, False, desktop=(name, desktop))
        client.prepare_fixture()
        catalog.validate_fixture(client, root, run)
        settings = api.seed(root)
        local = stack.enter_context(api.local_fixture(root, report["local"]))
        servers = {"A": stack.enter_context(probe.receiver(api, wire, "A")),
                   "B": stack.enter_context(race.receiver(api, wire, "B"))}
        stack.callback(client.stop)
        stack.callback(wire.unblock)
        report["listeners"] = {site: server.authority for site, server in servers.items()}
        require(len({s.server_address[1] for s in servers.values()} |
                    {run.get(root / "runtime/model-service.json")["port"]}) == 3, "listener_collision")
        task = Journey(api, client, local, servers, settings, wire, report, candidate=candidate)
        race.Journey.setup(task, exe)
        task.checkpoint("saved-A-B")
        for case in CASES:
            task.exercise_case(case)
        task.stage("normal-exit")
        task.cancel()
        task.check_route()
        task.checkpoint("discarded-editor")
        task.close()
    task.checkpoint("drained", closed=True, drained=True)
    verify_wire(wire, report)
    require(report["BVerifiedBeforeRelease"] and report["BVerifiedAfterRelease"]
            and [report["observations"][case]["gets"] for case in CASES] == [2, 2, 3],
            "incomplete_page_race")
    require(len(report["launches"]) == 1 and report["launches"][0]["version"] == candidate
            and report["launches"][0]["normalExit"] and report["local"]["released"]
            and report["local"]["generations"] == 0, "incomplete_exit")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--candidate-version", choices=(VERSION, "1.0.14.111"), default=VERSION,
                        help="Exact version required for both candidate DLLs (default: %(default)s)")
    return parser, parser.parse_args(argv)


def main(argv=None):
    parser, args = parse_args(argv)
    candidate = args.candidate_version
    wire = Wire()
    report = dict(status="RUNNING", stage="preflight", operation="paths", apiPageRaceVerified=False,
                  expectedCandidateVersion=candidate, launches=[], checks=[], observations={}, local={}, requests=[],
                  BVerifiedBeforeRelease=False, BVerifiedAfterRelease=False)
    api = receipt = None
    try:
        require(__debug__, "optimized_interpreter")
        out = catalog.single_output(parser, args)
        exe = catalog.single_candidate(args.exe, out)
        out.mkdir(parents=True, exist_ok=False)
        receipt = out / "receipt.json"
        here = Path(__file__).resolve().parent
        helpers = [catalog, probe, race, continuity]
        require(continuity.TARGET == VERSION and candidate in catalog.DISCOVERY_VERSIONS
                and all(Path(m.__file__).resolve() == here / (m.__name__ + ".py") for m in helpers),
                "wrong_probe_helpers")
        api = catalog.load_helpers(here)
        report["operation"] = "artifact-identity"
        report["target"] = catalog.artifact(api, exe, candidate)
        files = [Path(__file__), *(Path(m.__file__) for m in [*helpers, api, api.run]),
                 api.run.HOOK, here / "fixtures/service/ModelFixture.cs", here / "operations.py",
                 here / "window_layout.py", here / "fixtures/video-model-profiles.json"]
        report["probes"] = {f.name: catalog.digest(f) for f in files}
        report.update(stage="private-fixture", operation="setup")
        api.run.put(receipt, report)
        with tempfile.TemporaryDirectory(prefix="private-page-race-", dir=out) as folder:
            root = Path(folder).resolve(strict=True)
            require(root.parent == out, "unsafe_fixture_root")
            exercise(api, exe, root, wire, report, candidate)
        report.update(stage="recheck", operation="identity-and-release")
        require(not root.exists() and catalog.artifact(api, exe, candidate) == report["target"]
                and {f.name: catalog.digest(f) for f in files} == report["probes"], "changed_inputs_or_root_left")
        report.update(status="PASS", stage="complete", operation="complete",
                      temporaryRootReleased=True, apiPageRaceVerified=True)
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
