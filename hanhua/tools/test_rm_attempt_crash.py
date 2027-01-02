"""A completed or unreserved request must never occupy another RPG reply's slot."""
from contextlib import chdir, contextmanager
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import urllib.error

import api_reconcile
import test_api_guard
import test_rm_upgrade_relay as relay
from test_rm_upgrade_relay import JOB, SCOPE, SESSION, hashes, read
import translate_direct
import workspace_api
from workspace_api_ledger import BatchLedger
from workspace_api_positions import Positions, source_version


def counters(row):
    return tuple(row[k] for k in ("sent", "received", "saved", "unknown"))


class PowerCut(BaseException):
    """Skip the worker's normal exception/rollback path."""


@contextmanager
def interrupt(owner, method, *, before=False):
    original = getattr(owner, method)

    def cut(self, *args, **kwargs):
        if not before:
            original(self, *args, **kwargs)
        raise PowerCut

    with patch.object(owner, method, cut):
        yield


class AttemptCrash(unittest.TestCase):
    def setUp(self):
        case = self.case = test_api_guard.Guard()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.position_file = case.game().path
        self.table = case.work / "ManualTransFile.json"
        self.first, self.second = case.lines
        case.config["limit"] = 2
        self.send = case.managed()
        response = self.send.return_value.__enter__.return_value
        response.read.return_value = json.dumps({
            "choices": [{"message": {"content": '["回到港口。"]'}}]}).encode()

    def translate(self, *lines):
        translate_direct.translate_mapping(read(self.table), self.table, engine="mt", eligible_keys=set(lines))

    def positions(self):
        return workspace_api.positions_for(self.case.work, self.case.scope, "Japanese", document=self.table.name,
                                           source_version=source_version(read(self.table)))

    def snapshot(self):
        return hashes(self.case.work), self.case.ledger.path.read_bytes()

    def check_next_reply(self, terminal):
        self.case.restart()
        self.send.side_effect = None
        with patch.object(translate_direct, "_save_mapping", side_effect=PermissionError("locked")):
            with self.assertRaises((PermissionError, workspace_api.ApiFailure)):
                self.translate(*self.case.lines)
        self.case.restart()
        texts = [json.loads(json.loads(call.args[0].data)["messages"][0]["content"])
                 for call in self.send.call_args_list]
        self.assertEqual([[self.first], [self.second]], texts)
        ledger = self.case.ledger._read()
        self.assertEqual((2, 2, 1, 0) if terminal == "saved" else (2, 1, 0, 0), counters(ledger))
        _, rows = api_reconcile.inspect(*self.case.args)
        self.assertEqual([self.second], [r["source"] for r in rows if r.get("received_unsaved")])
        status = {r["source"]: r["status"] for r in rows}
        self.assertEqual((terminal, "unknown"), (status[self.first], status[self.second]))
        groups = json.loads(self.position_file.read_text("utf8"))["groups"]
        self.assertEqual([[r["id"] for r in rows if r["source"] == self.second]],
                         [group["entries"] for group in groups])

    def test_power_cut_after_ledger_save_before_position_save(self):
        with interrupt(BatchLedger, "saved"), self.assertRaises(PowerCut):
            self.translate(self.first)
        self.check_next_reply("saved")

    def test_power_cut_after_position_save(self):
        self.translate(self.first)
        self.check_next_reply("saved")

    def test_power_cut_after_ledger_rejection_before_position_rejection(self):
        self.send.side_effect = urllib.error.HTTPError(self.case.item.endpoint, 403, "", {}, io.BytesIO(b""))
        with interrupt(BatchLedger, "rejected"), self.assertRaises(PowerCut):
            self.translate(self.first)
        self.check_next_reply("rejected")

    def test_pre_reserve_cut_rolls_back_only_the_new_group(self):
        with interrupt(BatchLedger, "reserve", before=True), self.assertRaises(PowerCut):
            self.translate(self.first)
        self.assertEqual(0, self.case.ledger._read()["sent"])
        self.case.restart()
        self.translate(self.first)
        self.assertEqual(1, self.send.call_count)
        self.assertEqual((1, 1, 1, 0), counters(self.case.ledger._read()))
        self.assertEqual([], read(self.position_file)["groups"])

    def test_post_reserve_cut_remains_unknown_and_never_borrows_second_reply(self):
        with interrupt(BatchLedger, "reserve"), self.assertRaises(PowerCut):
            self.translate(self.first)
        self.assertEqual(0, self.send.call_count)
        self.assertEqual((1, 0, 0, 1), counters(self.case.ledger._read()))
        self.case.restart()
        with patch.object(translate_direct, "_save_mapping", side_effect=PermissionError("locked")):
            with self.assertRaises((PermissionError, workspace_api.ApiFailure)):
                self.translate(*self.case.lines)
        self.case.restart()
        self.assertEqual(1, self.send.call_count)
        self.assertEqual([self.second], json.loads(json.loads(self.send.call_args.args[0].data)["messages"][0]["content"]))
        self.assertEqual((2, 1, 0, 1), counters(self.case.ledger._read()))
        _, rows = api_reconcile.inspect(*self.case.args)
        self.assertEqual([self.second], [r["source"] for r in rows if r.get("received_unsaved")])
        self.assertEqual([self.first], [r["source"] for r in rows if r["can_release"]])

    def test_reserve_io_error_after_replace_cannot_retract_a_committed_attempt(self):
        replace = os.replace

        def report_error(src, dest):
            replace(src, dest)
            if Path(dest) == self.case.ledger.path and read(Path(dest))["sent"] == 1:
                raise OSError("after replace")

        with patch.object(os, "replace", report_error), self.assertRaises(workspace_api.ApiFailure):
            self.translate(self.first)
        self.case.restart()
        self.assertEqual(0, self.send.call_count)
        self.assertEqual((1, 0, 0, 1), counters(self.case.ledger._read()))
        self.assertEqual(1, len(read(self.position_file)["groups"]))
        self.assertEqual([self.second], self.positions().pending(self.case.lines))

    def test_replayed_save_is_a_noop_even_after_another_call_started(self):
        self.translate(self.first)
        saved = self.positions()
        self.translate(self.first)
        with interrupt(BatchLedger, "reserve"), self.assertRaises(PowerCut):
            self.translate(self.second)
        original = self.snapshot()
        with patch.object(os, "replace", side_effect=AssertionError("duplicate write")):
            saved.change([self.first], "saved")
        self.assertEqual(original, self.snapshot())
        self.assertEqual(1, self.send.call_count)

    def test_a_live_reservation_cannot_be_cleared_by_an_unrelated_callback(self):
        pos = self.positions()
        pos.change([self.first], "unknown")
        batch = workspace_api._batch
        sequence = batch.reserve(positions_checked=True)
        before = self.snapshot()
        for state in (None, "saved", "rejected"):
            with self.subTest(state=state):
                with self.assertRaises(RuntimeError):
                    pos.change([self.first], state)
                self.assertEqual(before, self.snapshot())
        batch.rejected(sequence)
        pos.change([self.first], "rejected")
        self.assertEqual([self.second], self.positions().pending(self.case.lines))

    def test_lost_ledger_or_lost_refusal_journal_cannot_start_a_new_budget(self):
        self.send.side_effect = urllib.error.HTTPError(self.case.item.endpoint, 403, "", {}, io.BytesIO(b""))
        with self.assertRaises(workspace_api.ApiFailure):
            self.translate(self.first)
        self.case.restart()
        self.send.side_effect = None
        for path in (self.case.ledger.path, self.position_file):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.unlink()
                try:
                    with self.assertRaises(RuntimeError):
                        self.positions()
                    self.assertFalse(path.exists())
                finally:
                    self.case.restart()
                    path.write_bytes(original)
        self.assertEqual(1, self.send.call_count)
        self.assertEqual([self.second], self.positions().pending(self.case.lines))

    def test_repair_write_failure_stops_before_the_next_post_and_retries_on_reopen(self):
        with interrupt(BatchLedger, "saved"), self.assertRaises(PowerCut):
            self.translate(self.first)
        self.case.restart()
        original = self.snapshot()
        with patch.object(os, "replace", side_effect=PermissionError("journal locked")):
            with self.assertRaises(workspace_api.ApiFailure):
                self.translate(self.second)
        self.assertEqual(original, self.snapshot())
        self.assertEqual(1, self.send.call_count)
        self.case.restart()
        self.translate(self.second)
        self.assertEqual((2, 2, 2, 0), counters(self.case.ledger._read()))
        self.assertEqual(2, self.send.call_count)
        self.assertEqual([], read(self.position_file)["groups"])

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    def test_locked_journal_stops_before_reserve_and_reopens_cleanly(self):
        self.translate(self.first)
        before = self.snapshot()
        with self.position_file.open("rb"), self.assertRaisesRegex(RuntimeError, "位置记录"):
            self.translate(self.second)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(1, self.send.call_count)
        self.case.restart()
        self.translate(self.second)
        self.assertEqual(2, self.send.call_count)
        self.assertEqual((2, 2, 2, 0), counters(self.case.ledger._read()))

    def test_preflight_restores_previous_release_and_keeps_its_decision(self):
        self.send.side_effect = TimeoutError()
        with self.assertRaises(workspace_api.ApiFailure):
            self.translate(self.first)
        self.case.restart()
        self.case.release(self.first)
        original = read(self.position_file)
        ledger = self.case.ledger.path.read_bytes()
        with interrupt(BatchLedger, "reserve", before=True), self.assertRaises(PowerCut):
            self.translate(*self.case.lines)
        self.case.restart()
        self.assertEqual(self.case.lines, self.positions().pending(self.case.lines))
        self.assertEqual(original, read(self.position_file))
        self.assertEqual(ledger, self.case.ledger.path.read_bytes())
        self.assertEqual(1, self.send.call_count)

    def test_unverified_or_missing_old_receipt_cannot_claim_a_group(self):
        with interrupt(BatchLedger, "saved"), self.assertRaises(PowerCut):
            self.translate(self.first)
        self.case.restart()
        path = self.case.ledger.path
        for error in ("another-id", "legacy", "wrong-state", "invalid", "wrong-group"):
            with self.subTest(error=error):
                row, doc = read(path), read(self.position_file)
                original = path.read_bytes(), self.position_file.read_bytes()
                if error == "another-id":
                    row["rm_attempt"]["id"] = "d" * 32
                elif error == "legacy":
                    row.pop("rm_attempt")
                    doc["groups"][0].pop("attempt")
                    doc["groups"][0].pop("membership")
                elif error == "wrong-state":
                    row["rm_attempt"]["state"] = "rejected"
                elif error == "invalid":
                    row["rm_attempt"] = 1
                else:
                    doc["groups"][0]["entries"] *= 2
                relay.put(path, row)
                relay.put(self.position_file, doc)
                try:
                    before = self.snapshot()
                    with self.assertRaises(RuntimeError):
                        self.positions()
                    self.assertEqual(before, self.snapshot())
                    self.assertEqual(1, self.send.call_count)
                finally:
                    self.case.restart()
                    path.write_bytes(original[0])
                    self.position_file.write_bytes(original[1])
        self.assertEqual([self.second], self.positions().pending(self.case.lines))

    def test_old_unanswered_group_can_precede_a_new_received_reply(self):
        pos = Positions(self.case.work, self.case.job, self.case.scope, "Japanese",
                        document=self.table.name, source_version=source_version(read(self.table)))
        pos.change([self.first], "unknown")
        self.case.ledger.reserve()
        with patch.object(translate_direct, "_save_mapping", side_effect=PermissionError("locked")):
            with self.assertRaises((PermissionError, workspace_api.ApiFailure)):
                self.translate(*self.case.lines)
        self.case.restart()
        self.assertEqual(1, self.send.call_count)
        self.assertEqual((2, 1, 0, 1), counters(self.case.ledger._read()))
        _, rows = api_reconcile.inspect(*self.case.args)
        self.assertEqual([self.second], [r["source"] for r in rows if r.get("received_unsaved")])
        self.assertEqual([self.first], [r["source"] for r in rows if r["can_release"]])

    def test_equal_size_unknown_group_cannot_take_another_attempts_save(self):
        self.send.side_effect = TimeoutError()
        with self.assertRaises(workspace_api.ApiFailure):
            self.translate(self.first)
        self.case.restart()
        self.send.side_effect = None
        with interrupt(BatchLedger, "saved"), self.assertRaises(PowerCut):
            self.translate(self.second)
        self.case.restart()
        original = self.position_file.read_bytes()
        doc = read(self.position_file)
        a, b = doc["groups"]
        a["entries"], b["entries"] = b["entries"], a["entries"]
        relay.put(self.position_file, doc)
        before = self.snapshot()
        with self.assertRaises(RuntimeError):
            self.positions()
        self.assertEqual(before, self.snapshot())
        self.case.restart()
        self.position_file.write_bytes(original)
        pos = self.positions()
        self.assertEqual({pos.key(self.first): "unknown", pos.key(self.second): "saved"}, pos.items)
        self.assertEqual([[pos.key(self.first)]], [g["entries"] for g in pos.groups])
        self.assertEqual(2, self.send.call_count)

    def test_unmatched_position_cannot_consume_an_old_receipt_with_equal_counts(self):
        with interrupt(BatchLedger, "reserve"), self.assertRaises(PowerCut):
            self.translate(self.first)
        self.case.restart()
        path = self.case.ledger.path
        row = read(path)
        row.pop("rm_attempt")
        relay.put(path, row)
        before = self.snapshot()
        with self.assertRaises(RuntimeError):
            self.translate(self.second)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(0, self.send.call_count)

    def test_a_previous_save_cannot_turn_the_next_refusal_into_a_save(self):
        self.translate(self.first)
        self.send.side_effect = urllib.error.HTTPError(self.case.item.endpoint, 403, "", {}, io.BytesIO(b""))
        with interrupt(BatchLedger, "rejected"), self.assertRaises(PowerCut):
            self.translate(self.second)
        self.case.restart()
        path = self.case.ledger.path
        row = read(path)
        self.assertEqual((2, 1, 1, 0), counters(row))
        row["rm_attempt"]["state"] = "saved"  # Both outcomes exist in the totals.
        relay.put(path, row)
        before = self.snapshot()
        with self.assertRaises(RuntimeError):
            self.positions()
        self.assertEqual(before, self.snapshot())

    def test_pre_reserve_recovery_requires_the_same_predecessor(self):
        self.translate(self.first)
        with interrupt(BatchLedger, "reserve", before=True), self.assertRaises(PowerCut):
            self.translate(self.second)
        self.case.restart()
        path = self.case.ledger.path
        row = read(path)
        row["rm_attempt"]["id"] = "c" * 32
        relay.put(path, row)
        before = self.snapshot()
        with self.assertRaises(RuntimeError):
            self.translate(self.second)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(1, self.send.call_count)

    def test_an_older_file_with_no_open_group_cannot_replace_a_closed_attempt(self):
        self.translate(self.first)
        path = self.case.ledger.path
        old = {p: p.read_bytes() for p in (path, self.position_file)}
        self.send.side_effect = urllib.error.HTTPError(self.case.item.endpoint, 403, "", {}, io.BytesIO(b""))
        with self.assertRaises(workspace_api.ApiFailure):
            self.translate(self.second)
        self.case.restart()
        for file, earlier in old.items():
            with self.subTest(file=file.name):
                complete = file.read_bytes()
                file.write_bytes(earlier)
                try:
                    before = self.snapshot()
                    with self.assertRaises(RuntimeError):
                        self.positions()
                    self.assertEqual(before, self.snapshot())
                finally:
                    self.case.restart()
                    file.write_bytes(complete)
        self.assertEqual([], self.positions().pending(self.case.lines))
        self.assertEqual(2, self.send.call_count)


class ExistingReview(unittest.TestCase):
    def test_recheck_of_a_changed_saved_line_after_a_later_write_cut(self):
        from test_api_saved_resolution import SavedDecisions
        case = SavedDecisions()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.confirm()
        with chdir(case.game.dest.parent):
            worker = BatchLedger(*case.batch)
            worker.acquire_run()
            try:
                position = case.positions()
                position.bind_worker(worker, worker._read())
                position.change([case.c], "unknown")
                worker.received(worker.reserve(positions_checked=True))
                relay.put(case.game.translation_path, {**read(case.game.translation_path), case.c: case.extra[case.c]})
                worker.saved()
            finally:
                worker.close()
            token, row = case.inspect(case.a)
            bank = case.ledger.path.read_bytes()
            old = position.path.read_bytes()
            relay.reopen(case.game).set_translation(case.a, "重新确认的译文。", lock=True)
            with self.assertRaises(ValueError):
                api_reconcile.decide(*case.args, token, row["id"], "keep_manual")
            self.assertEqual(old, position.path.read_bytes())
            live_token, row = case.inspect(case.a)
            self.assertTrue(row.get("can_keep"))
            self.assertTrue(row.get("received_unsaved"))
            self.assertFalse(api_reconcile.saved_review_matches(case.ledger, case.ledger._read(), preparing=False))
            self.assertEqual(old, position.path.read_bytes())
            api_reconcile.decide(*case.args, live_token, row["id"], "keep_manual")
            self.assertTrue(api_reconcile.saved_review_matches(case.ledger, case.ledger._read(), preparing=False))
            self.assertEqual(bank, case.ledger.path.read_bytes())
            saved = case.positions()
            self.assertEqual((1, 2), (len(saved.groups), len(saved.decisions)))
            self.assertEqual([case.d, case.e], saved.pending(case.extra))
            self.assertEqual("重新确认的译文。", relay.read(case.game.translation_path)[case.a])

    def test_untagged_confirmed_reply_survives_a_new_worker_crash(self):
        from test_api_saved_resolution import SavedDecisions
        case = SavedDecisions()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.confirm()
        stamp, old = case.stamp.read_bytes(), read(case.positions().path)
        self.assertNotIn("rm_attempt", case.ledger._read())
        with chdir(case.game.dest.parent):
            worker = BatchLedger(*case.batch)
            worker.acquire_run()
            try:
                pos = case.positions()
                pos.bind_worker(worker, worker._read())
                pos.change([case.c], "unknown")
                worker.received(worker.reserve(positions_checked=True))
                relay.put(case.game.translation_path, {**read(case.game.translation_path), case.c: case.extra[case.c]})
                worker.saved()
            finally:
                worker.close()
            reopened = BatchLedger(*case.batch)
            reopened.acquire_run()
            try:
                pos = case.positions()
                pos.bind_worker(reopened, reopened._read())
                self.assertEqual(old["groups"], pos.groups)
                self.assertEqual(old["decisions"], pos.decisions)
                self.assertEqual(stamp, case.stamp.read_bytes())
                self.assertEqual([case.d, case.e], pos.pending(case.extra))
                self.assertTrue(api_reconcile.saved_review_matches(reopened, reopened._read(), preparing=False))
            finally:
                reopened.close()


def cut_worker(stage, game):
    """Exit at an actual replacement boundary in the disposable CLI worker."""
    import one_click_rm
    replace = os.replace
    ledger = Path(json.loads(os.environ["HANHUA_API_BATCH"])["directory"]) / (JOB + ".json")

    def replace_and_exit(src, dest):
        replace(src, dest)
        if Path(dest) == ledger:
            stop = {"ledger": (6, 6, 6, 0), "rejection": (6, 5, 5, 0), "reserved": (6, 5, 5, 1),
                    "after-review": (8, 8, 7, 0)}
            if counters(read(ledger)) == stop.get(stage):
                os._exit(86)
        if stage in ("positions", "prepared") and Path(dest).match(".api-positions-*.json"):
            doc = read(Path(dest))
            if len(doc["items"]) == 120 and len(doc["groups"]) == int(stage == "prepared"):
                os._exit(86)

    with patch.object(os, "replace", replace_and_exit):
        return one_click_rm.main(["--output-root", str(Path.cwd()), "--progress-jsonl", game])


class RejectSix(relay.Receiver):
    def send_response(self, code, message=None):
        record = self.server.receipts[-1]
        if record["number"] == 6:
            code = 403
        record["status"] = code
        super().send_response(code, message)


@relay.managed_api
class RpgWorkerRestart(unittest.TestCase):
    def run_restart(self, stage):
        rejected = stage == "rejection"
        reserved = stage == "reserved"
        case = relay.UpgradeRelay("test_version_relay")
        self.enterContext(patch.dict(os.environ, RM_UPGRADE_RELAY_EVIDENCE=""))
        self.addCleanup(case.doCleanups)
        case.setUp()
        extra = dict(list(relay.additions().items())[:160])
        keys = list(extra)
        game = relay.edition(case.root, "rpg", relay.route(False), relay.OLD, extra=extra)
        game.set_translation(relay.MENU, "手改航线", lock=True)
        game.set_translation(relay.SHARED, relay.LOCKED, scope="location", location=0)
        source, copy = hashes(game.source), hashes(game.dest)
        review = read(game.review_path)
        with patch.object(relay, "Receiver", RejectSix if rejected else relay.Receiver):
            case.start_receiver(extra, hold_table=None if reserved else game.translation_path)
        case.env["HANHUA_API_BATCH"] = json.dumps({**json.loads(case.env["HANHUA_API_BATCH"]), "limit": 8})
        peer = case.peer
        self.addCleanup(lambda: peer.reader and peer.reader.close())
        pending, stamp = (peer.ledger.with_suffix(ext) for ext in (".pending", ".review"))
        request = dict(pack=str(game.dest.parent), kind="game", source=str(game.source),
                       ledger_dir=str(case.batches), job=JOB, session=SESSION, scope=SCOPE)
        trace = dict(stage=stage, receipts=peer.receipts, source=source, copy=copy, actions=[])
        if folder := os.environ.get("RM_ATTEMPT_EVIDENCE"):
            self.addCleanup(relay.put, Path(folder) / (stage + ".json"), trace)

        def inspect(action="inspect", expected=0, **kwargs):
            result = case.run_tool("api_reconcile.py", request={**request, "action": action, **kwargs})
            trace["actions"].append(dict(action=action, exit=result.returncode,
                                        same_scope=kwargs.get("scope", SCOPE) == SCOPE,
                                        same_session=kwargs.get("session", SESSION) == SESSION))
            self.assertEqual(expected, result.returncode, result.stdout[-250:] + result.stderr[-250:])
            return json.loads(result.stdout)

        def checkpoint(label, counts):
            journal, = game.work.glob(".api-positions-*.json")
            book, pos, table = read(peer.ledger), read(journal), read(game.translation_path)
            edits = read(game.review_path)
            trace[label] = dict(ledger=book, positions=pos, table=table, edits=edits,
                                original=hashes(game.source), copy=hashes(game.dest),
                                pending=pending.is_file(), review=read(stamp) if stamp.exists() else None)
            self.assertEqual(counts, counters(book))
            self.assertEqual(8, book["limit"])
            sent = keys[:20 * counts[0]]
            if reserved:
                del sent[100:120]  # The ledger charged #6 but the worker never reached the socket.
            self.assertEqual(sent, [k for post in peer.receipts for k in post["texts"]])
            self.assertEqual(source, hashes(game.source))
            self.assertEqual("手改航线", table[relay.MENU])
            self.assertEqual(relay.OLD_BASE, table[relay.SHARED])
            for field in ("overrides", "global_locks"):
                self.assertEqual(review[field], edits[field])
            if counts[0] < 8:
                self.assertEqual(copy, hashes(game.dest))
            return pos, table

        peer.phase = "initial"
        first_cut = "ledger" if stage == "after-review" else stage
        result = case.run_tool(Path(__file__).name, "--cut", first_cut, game.source)
        trace["cut_exit"] = result.returncode
        self.assertEqual(86, result.returncode, result.stdout[-250:] + result.stderr[-250:])
        initial = {"prepared": (5, 5, 5, 0), "reserved": (6, 5, 5, 1), "rejection": (6, 5, 5, 0)}
        pos, table = checkpoint("interrupted", initial.get(stage, (6, 6, 6, 0)))
        self.assertEqual(int(stage != "positions"), len(pos["groups"]))
        if rejected:
            self.assertEqual(403, peer.receipts[5]["status"])
        saved = 100 if stage in initial else 120
        self.assertEqual([extra[k] if i < saved else "" for i, k in enumerate(keys)], [table[k] for k in keys])
        expected = {k: "" if (rejected or reserved) and 100 <= i < 120 else extra[k] for i, k in enumerate(keys)}
        if reserved:
            trace["final"] = case.translate(game, "resume", 1)[-1]
            pos, table = checkpoint("completed", (8, 7, 7, 1))
            self.assertEqual(expected, {k: table[k] for k in keys})
            self.assertEqual([1, 2, 3, 4, 5, 7, 8], [p["reserved"]["sent"] for p in peer.receipts])
            view = trace["preview"] = inspect()
            held = [r for r in view["rows"] if r["status"] == "unknown"]
            self.assertEqual(keys[100:120], [r["source"] for r in held])
            self.assertEqual([[r["id"] for r in held]], [g["entries"] for g in pos["groups"]])
            self.assertFalse(any(r.get("received_unsaved") for r in view["rows"]))
            self.assertFalse(pending.exists() or stamp.exists())
            self.assertEqual(copy, hashes(game.dest))
            return
        try:
            events = case.translate(game, "locked", 1)
        finally:
            if peer.reader:
                peer.reader.close()
        self.assertTrue(peer.reader and peer.reader.closed)
        self.assertIn("暂存", events[-1]["message"])
        counts = (7, 6, 5, 0) if rejected else (7, 7, 6, 0)
        pos, table = checkpoint("locked", counts)
        self.assertTrue(pending.is_file())
        self.assertFalse(stamp.exists())
        self.assertTrue(all(not table[k] for k in keys[120:]))
        before = peer.ledger.read_bytes()
        view = inspect()
        trace["preview"] = view
        seventh = [r for r in view["rows"] if r.get("received_unsaved")]
        self.assertEqual(keys[120:140], [r["source"] for r in seventh])
        self.assertEqual(keys[100:120] if rejected else [], [r["source"] for r in view["rows"] if r["status"] == "rejected"])
        self.assertEqual([[r["id"] for r in seventh]], [g["entries"] for g in pos["groups"]])
        self.assertEqual(7, pos["groups"][0]["attempt"]["sequence"])
        self.assertEqual(peer.receipts[6]["reserved"]["rm_attempt"]["id"], pos["groups"][0]["attempt"]["id"])
        self.assertEqual([{"id": r["id"], "text": extra[r["source"]]} for r in seventh],
                         view["recovery"]["entries"])
        restore = dict(token=view["token"], item=view["recovery"]["revision"])
        unchanged = hashes(game.work), hashes(case.batches), hashes(game.dest), len(peer.receipts)
        self.assertEqual(view, inspect())  # Close without a decision, reopen in a fresh process.
        inspect("restore_reply", 1, **restore, scope=relay.OTHER)
        inspect("restore_reply", 1, **restore, session=SESSION + "-other")
        self.assertEqual(unchanged, (hashes(game.work), hashes(case.batches), hashes(game.dest), len(peer.receipts)))
        self.assertEqual(before, peer.ledger.read_bytes())
        self.assertTrue(inspect("restore_reply", **restore)["done"])
        pos, table = checkpoint("restored", counts)
        self.assertEqual(before, peer.ledger.read_bytes())
        self.assertFalse(pending.exists())
        self.assertEqual(20, read(stamp)["manual_items"])
        self.assertEqual([r["id"] for r in seventh], [d["item"] for d in pos["decisions"]])
        self.assertTrue(inspect("verify_review")["reviewed"])
        self.assertTrue(all(table[k] == expected[k] for k in keys[:140]))
        self.assertTrue(all(not table[k] for k in keys[140:]))
        if stage == "after-review":
            peer.phase = "resume"
            cut = case.run_tool(Path(__file__).name, "--cut", stage, game.source)
            self.assertEqual(86, cut.returncode)
            trace["second_exit"] = cut.returncode
            pos, table = checkpoint("second_cut", (8, 8, 7, 0))
            self.assertEqual(2, len(pos["groups"]))
            before = hashes(game.work), hashes(case.batches)
            # The desktop checks the receipt before it starts a worker.
            trace["review_before_worker"] = inspect("verify_review")["reviewed"]
            self.assertTrue(trace["review_before_worker"])
            self.assertTrue(inspect("confirm_resume")["reviewed"])
            rows = inspect()["rows"]
            self.assertEqual(keys[120:140], [r["source"] for r in rows if r.get("manual_saved")])
            self.assertFalse(any(r.get("received_unsaved") for r in rows))
            self.assertFalse(any(r["status"] == "unknown" for r in rows))
            worker = BatchLedger(case.batches, JOB, SESSION, SCOPE, 8)

            def reopen_positions():
                return Positions(game.work, JOB, SCOPE, "Japanese", document=game.translation_path.name,
                                 source_version=source_version(table))

            preview = reopen_positions()
            self.assertTrue(preview.reconcile_attempt(worker, worker._read()))
            self.assertEqual(pos["groups"][:1], preview.groups)
            self.assertEqual({"saved"}, set(preview.items.values()))
            self.assertEqual(before, (hashes(game.work), hashes(case.batches)))
        final = case.translate(game, "reopen" if stage == "after-review" else "resume", int(rejected))[-1]
        if stage == "after-review":
            trace["review_after_worker"] = inspect("verify_review")["reviewed"]
            self.assertTrue(trace["review_after_worker"])
        trace["final"] = final
        pos, table = checkpoint("completed", (8, 7, 6, 0) if rejected else (8, 8, 7, 0))
        self.assertEqual(expected, {k: table[k] for k in keys})
        first_posts = 5 if stage == "prepared" else 6
        self.assertEqual(["initial"] * first_posts + ["locked"] * (7 - first_posts) + ["resume"],
                         [p["phase"] for p in peer.receipts])
        previous = [i - 1 - int(rejected and i > 6) for i in range(1, 9)]
        self.assertEqual([(i, n, n - int(i == 8), 1) for i, n in enumerate(previous, 1)],
                         [counters(p["reserved"]) for p in peer.receipts])
        self.assertEqual([[r["id"] for r in seventh]], [g["entries"] for g in pos["groups"]])
        if rejected:
            self.assertIn("20 条结果待核", final["message"])
            self.assertEqual(copy, hashes(game.dest))
            return
        self.assertEqual("writeback_complete", final["outcome"])
        self.assertEqual({"saved"}, set(pos["items"].values()))
        events = read(game.dest / "data/Map002.json")["events"][1]["pages"][0]["list"]
        self.assertEqual(list(extra.values()), [c["parameters"][0] for c in events if c["code"] == 401])

    def test_exit_after_sixth_ledger_replacement(self):
        self.run_restart("ledger")

    def test_exit_after_sixth_position_replacement(self):
        self.run_restart("positions")

    def test_exit_after_sixth_refusal_replacement(self):
        self.run_restart("rejection")

    def test_exit_before_sixth_reservation(self):
        self.run_restart("prepared")

    def test_exit_after_sixth_reservation_before_post(self):
        self.run_restart("reserved")

    def test_exit_after_eighth_save_preserves_seventh_review_and_never_reposts(self):
        self.run_restart("after-review")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--cut":
        raise SystemExit(cut_worker(*sys.argv[2:]))
    unittest.main()
