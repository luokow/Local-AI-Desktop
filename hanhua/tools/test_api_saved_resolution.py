"""A received translation that could not be saved needs its own local proof."""
from collections import Counter
from contextlib import chdir
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import api_reconcile
import test_rm_upgrade_relay as relay
from test_rm_upgrade_relay import JOB, SESSION, SCOPE, read, put, hashes, reopen
from workspace_api_ledger import BatchLedger, LedgerFailure
from workspace_api_positions import Positions, source_version


def counters(row):
    return tuple(row[k] for k in ("sent", "received", "saved", "unknown"))


class SavedDecisions(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.extra = dict(list(relay.additions().items())[:5])
        self.a, self.b, self.c, self.d, self.e = self.extra
        self.game = relay.edition(self.root, "game", relay.route(False), relay.OLD, extra=self.extra)
        self.batch = (self.root / "hanhua-api-batches", JOB, SESSION, SCOPE, 10)
        self.args = (self.game.source, self.game.dest, self.game.work, *self.batch[:-1])
        self.ledger = BatchLedger(*self.batch)
        self.stamp = self.ledger.path.with_suffix(".review")
        pos = self.positions()
        pos.change([self.a, self.b], "unknown")
        self.ledger.received(self.ledger.reserve())
        self.original = self.ledger.path.read_bytes()

    def positions(self):
        return Positions(self.game.work, JOB, SCOPE, "Japanese", document="ManualTransFile.json",
                         source_version=source_version(self.game.translations))

    def inspect(self, key):
        token, rows = api_reconcile.inspect(*self.args)
        row, = [row for row in rows if row["source"] == key]
        return token, row

    def decide(self, key, action="keep_manual", **kwargs):
        token, row = self.inspect(key)
        return api_reconcile.decide(*self.args, token, row["id"], action, **kwargs)

    def refresh(self):
        return api_reconcile.decide(*self.args, None, None, "refresh_review")

    def confirm(self):
        for key in (self.a, self.b):
            self.game.set_translation(key, self.extra[key], lock=True)
            self.decide(key)
        self.assertEqual(self.original, self.ledger.path.read_bytes())
        self.assertTrue(self.stamp.is_file())

    def reserve(self, key, *, checked=True, leased=True, pack=None, reply=None):
        """Stage a new position before reserve, as the managed sender does."""
        worker = BatchLedger(*self.batch)
        pos = self.positions()
        self.assertEqual([key], pos.pending([key]))
        if leased:
            worker.acquire_run()
        pos.change([key], "unknown")
        try:
            with chdir(pack or self.game.dest.parent):
                seq = worker.reserve(positions_checked=checked)
                if reply:
                    worker.received(seq)
                    if reply == "saved":
                        worker.saved()
                        pos.change([key], "saved")
        except LedgerFailure:
            pos.change([key], None)
            raise
        finally:
            worker.close()
        return seq

    def test_stamp_and_boolean_alone_do_not_authorize_a_replay(self):
        self.confirm()
        with self.assertRaises(LedgerFailure):
            BatchLedger(*self.batch).reserve(positions_checked=True)
        for invalid in (dict(checked=False), dict(leased=False), dict(pack=self.root)):
            with self.subTest(invalid=invalid), self.assertRaises(LedgerFailure):
                self.reserve(self.c, **invalid)
        good = read(self.stamp)
        for changes in (dict(scope_id=relay.OTHER), dict(session_id="another-draft"),
                        dict(job_id="e" * 12), dict(unknown=1), dict(received=2), dict(saved=1),
                        dict(manual_items=1), dict(resolved_unsaved=True), dict(proof="0" * 64),
                        dict(version=1), dict(version=2.0)):
            with self.subTest(changes=changes):
                put(self.stamp, {**good, **changes})
                with self.assertRaises(LedgerFailure):
                    self.reserve(self.c)
                self.assertEqual(self.original, self.ledger.path.read_bytes())
        put(self.stamp, good)
        self.assertEqual(2, self.reserve(self.c))

    def test_copied_document_and_stale_session_do_not_inherit_review(self):
        self.confirm()
        dest = self.root / "other-pack" / self.game.dest.name
        work = dest.parent / "work" / dest.name
        shutil.copytree(self.game.dest, dest)
        shutil.copytree(self.game.work, work)
        review = work / "正文复核.json"
        put(review, {**read(review), "dest": str(dest)})
        self.assertFalse(api_reconcile.decide(self.game.source, dest, work, *self.batch[:-1],
                                              None, None, "refresh_review"))
        for session, scope in ((SESSION, relay.OTHER), ("other-draft", SCOPE)):
            with self.assertRaises((ValueError, RuntimeError)):
                api_reconcile.decide(*self.args[:5], session, scope, None, None, "refresh_review")
        self.assertEqual(self.original, self.ledger.path.read_bytes())

    def test_new_selection_cannot_replay_a_saved_or_locked_entry(self):
        self.confirm()
        self.game.set_translation(self.d, self.d, lock=True)
        worker = BatchLedger(*self.batch)
        worker.acquire_run()
        self.addCleanup(worker.close)
        for key in (self.a, relay.BEFORE, self.d):
            with self.subTest(key=key), chdir(self.game.dest.parent):
                pos = self.positions()
                pos.change([key], "unknown")
                try:
                    with self.assertRaises(LedgerFailure):
                        worker.reserve(positions_checked=True)
                finally:
                    pos.change([key], None)
                self.assertEqual(self.original, self.ledger.path.read_bytes())

    def test_a_manual_edit_at_one_speaker_does_not_block_an_untranslated_occurrence(self):
        self.confirm()
        self.game.set_translation(relay.SHARED, relay.LOCKED, scope="location", location=0)
        table = read(self.game.translation_path)
        put(self.game.translation_path, {**table, relay.SHARED: ""})
        self.assertFalse(reopen(self.game).manually_covered(relay.SHARED))
        self.assertEqual(2, self.reserve(relay.SHARED))

    def test_incomplete_or_unrelated_journal_does_not_refresh_or_release(self):
        self.confirm()
        file = self.positions().path
        good = read(file)
        for mutation in ("previous-group", "missing", "duplicate", "release", "unsaved", "different-item",
                         "change-group", "no-group", "extra-unknown", "wrong-job", "other-document"):
            with self.subTest(mutation=mutation):
                data = deepcopy(good)
                edits, group = data["decisions"], data["groups"][0]
                if mutation == "previous-group":
                    group["start"] = 1
                elif mutation == "missing":
                    edits.pop()
                elif mutation == "duplicate":
                    edits[1] = edits[0]
                elif mutation == "release":
                    edits[0]["action"] = "not_accepted"
                elif mutation == "unsaved":
                    data["items"][edits[0]["item"]] = "unknown"
                elif mutation == "different-item":
                    edits[0]["item"] = self.positions().key(self.d)
                elif mutation == "change-group":
                    group["entries"][0] = group["entries"][1]
                elif mutation == "no-group":
                    data.pop("groups")
                elif mutation == "extra-unknown":
                    data["items"][self.positions().key(self.d)] = "unknown"
                elif mutation == "wrong-job":
                    group["job"] = "e" * 12
                else:
                    put(file.with_name(".api-positions-" + JOB + "-aaaaaaaaaaaaaaaa.json"), data)
                put(file, data)
                self.assertFalse(self.refresh())
                with self.assertRaises(LedgerFailure):
                    self.reserve(self.c)
                self.assertEqual(self.original, self.ledger.path.read_bytes())
                put(file, good)

    def test_an_edit_cannot_follow_the_same_text_to_another_location(self):
        self.confirm()
        path = self.game.source / "data/Map002.json"
        data = read(path)
        commands = data["events"][1]["pages"][0]["list"]
        commands[1], commands[3] = commands[3], commands[1]
        put(path, data)
        # A fresh extraction has the same source keys, but the approvals
        # refer to two other addresses in the original edition.
        _, locations = relay.rm_embed.extract_game(self.game.source / "data")
        put(self.game.work / "locations.json", dict(locations=locations))
        self.assertFalse(self.inspect(self.a)[1]["can_keep"])
        self.assertFalse(self.refresh())
        with self.assertRaises(LedgerFailure):
            self.reserve(self.c)
        self.assertEqual(self.original, self.ledger.path.read_bytes())

    def test_recover_last_marker_only_after_position_commit(self):
        for key in (self.a, self.b):
            self.game.set_translation(key, self.extra[key], lock=True)
        self.decide(self.a)
        file = self.positions().path
        original = file.read_bytes()
        with patch.object(api_reconcile.os, "replace", side_effect=OSError("position interrupted")):
            with self.assertRaises(OSError):
                self.decide(self.b)
        self.assertEqual(original, file.read_bytes())
        self.assertFalse(self.refresh())
        with patch("rm_text_review._atomic_json", side_effect=OSError("receipt interrupted")):
            with self.assertRaises(OSError):
                self.decide(self.b)
        self.assertFalse(self.stamp.exists())
        before = file.read_bytes()
        self.assertTrue(self.refresh())
        self.assertTrue(self.refresh())
        self.assertEqual(before, file.read_bytes())
        self.assertEqual(self.original, self.ledger.path.read_bytes())
        self.assertEqual(2, len(self.positions().decisions))

    def test_a_later_unsaved_reply_requires_its_own_confirmation(self):
        self.confirm()
        self.reserve(self.c, reply="received")
        self.assertFalse(self.refresh())
        with self.assertRaises(LedgerFailure):
            self.reserve(self.d)
        self.assertEqual((2, 2, 0, 0), counters(read(self.ledger.path)))
        self.game.set_translation(self.c, "新的第三班。", lock=True)
        self.decide(self.c)
        self.assertTrue(self.refresh())
        self.assertEqual((2, 3), tuple(read(self.stamp)[k] for k in ("resolved_unsaved", "manual_items")))
        self.assertEqual(3, self.reserve(self.d))

    def test_before_approval_check_is_read_only_and_allows_an_unrelated_later_unknown(self):
        self.confirm()
        def verify():
            with chdir(self.game.dest.parent):
                return api_reconcile.saved_review_matches(self.ledger, self.ledger._read(), preparing=False)
        self.assertTrue(verify())
        self.reserve(self.c)
        self.assertTrue(verify())
        self.game.set_translation(self.a, "当地的新叫法。", lock=True)
        before = hashes(self.root)
        self.assertFalse(verify())
        self.assertEqual(before, hashes(self.root))
        self.assertTrue(self.inspect(self.c)[1]["can_release"])

    def test_later_connection_loss_stays_unknown_but_unsubmitted_work_can_continue(self):
        self.confirm()
        self.reserve(self.c)
        self.assertFalse(self.refresh())
        self.assertEqual(0, read(self.stamp)["unknown"])
        self.assertEqual((2, 1, 0, 1), counters(read(self.ledger.path)))
        self.assertTrue(self.inspect(self.c)[1]["can_release"])
        self.reserve(self.d, reply="saved")
        self.assertEqual((3, 2, 1, 1), counters(read(self.ledger.path)))
        self.assertFalse(self.refresh())
        self.game.set_translation(self.c, "失联后自行改译。", lock=True)
        self.decide(self.c)
        self.assertTrue(self.refresh())
        self.assertEqual((3, 2, 1, 1), counters(read(self.ledger.path)))
        self.assertEqual((1, 2, 1), tuple(read(self.stamp)[k] for k in ("resolved_unsaved", "manual_items", "unknown")))

    def test_ambiguous_mixed_ledger_cannot_guess_which_group_was_received(self):
        self.confirm()
        self.reserve(self.c)
        row = read(self.ledger.path)
        self.assertEqual([0], row.pop("unsaved_slots"))
        put(self.ledger.path, row)
        self.assertFalse(self.inspect(self.c)[1]["can_release"])
        self.assertFalse(self.refresh())
        with self.assertRaises(LedgerFailure):
            self.reserve(self.d)
        for slots in ([False], [], [2], [-1], "0"):
            with self.subTest(slots=slots):
                put(self.ledger.path, {**row, "unsaved_slots": slots})
                with self.assertRaises(LedgerFailure):
                    self.refresh()

    def test_an_unanswered_selection_needs_its_own_explicit_release_before_retry(self):
        self.confirm()
        self.reserve(self.c)
        pos = self.positions()
        self.assertEqual([], pos.pending([self.c]))
        original = self.ledger.path.read_bytes()
        worker = BatchLedger(*self.batch)
        worker.acquire_run()
        pos.change([self.c], "unknown")
        try:
            with chdir(self.game.dest.parent), self.assertRaises(LedgerFailure):
                worker.reserve(positions_checked=True)
        finally:
            worker.close()
            pos.change([self.c], None)
        self.assertEqual(original, self.ledger.path.read_bytes())
        self.decide(self.c, "not_accepted")
        self.assertTrue(self.refresh())
        self.assertEqual(3, self.reserve(self.c, reply="saved"))
        self.assertEqual((3, 2, 1, 1), counters(read(self.ledger.path)))

    def test_an_interrupted_manual_decision_keeps_the_save_for_explicit_confirmation(self):
        path = self.positions().path
        replace = os.replace
        def stop_at_position(source, target):
            if Path(target) == path:
                raise PermissionError("interrupted before position commit")
            replace(source, target)
        with patch.object(os, "replace", side_effect=stop_at_position), self.assertRaises(PermissionError):
            self.decide(self.a, "manual", translation="已手动保存。")
        self.assertEqual("已手动保存。", reopen(self.game).translations[self.a])
        self.assertEqual([], self.positions().decisions)
        self.assertFalse(self.refresh())
        self.assertTrue(self.inspect(self.a)[1]["can_keep"])
        self.decide(self.a)
        self.assertFalse(self.stamp.exists())
        self.decide(self.b, "manual", translation="第二条也已保存。")
        self.assertEqual(["keep_manual", "manual"], [d["action"] for d in self.positions().decisions])
        self.assertTrue(self.refresh())
        self.assertEqual(self.original, self.ledger.path.read_bytes())

    def test_a_closed_worker_cannot_acknowledge_an_old_reply_or_save(self):
        worker = BatchLedger(self.batch[0], "d" * 12, SESSION, SCOPE, 10)
        worker.acquire_run()
        seq = worker.reserve()
        worker.close()
        for callback in (worker.received, worker.rejected):
            with self.assertRaises(LedgerFailure):
                callback(seq)
        self.assertEqual((1, 0, 0, 1), counters(read(worker.path)))
        self.ledger.close()
        with self.assertRaises(LedgerFailure):
            self.ledger.saved()
        self.assertEqual(self.original, self.ledger.path.read_bytes())

    def test_received_cannot_be_released_or_counted_as_not_accepted(self):
        token, row = self.inspect(self.a)
        self.assertFalse(row["can_release"])
        self.assertTrue(row["received_unsaved"])
        self.assertFalse(row["can_keep"])
        with self.assertRaises(ValueError):
            api_reconcile.decide(*self.args, token, row["id"], "not_accepted")
        self.assertEqual([], self.positions().decisions)
        self.assertFalse(self.refresh())
        self.assertEqual(self.original, self.ledger.path.read_bytes())

    def test_manual_action_persists_only_one_validated_entry_and_preserves_locks(self):
        before = hashes(self.game.source), hashes(self.game.dest)
        self.assertTrue(self.inspect(self.a)[1].get("can_manual"))
        with self.assertRaises(ValueError):
            self.decide(self.a, "manual", translation="  ")
        self.decide(self.a, "manual", translation="第一班船去灯塔。")
        game = reopen(self.game)
        self.assertEqual(("第一班船去灯塔。", ""), (game.translations[self.a], game.translations[self.b]))
        self.assertEqual([self.a], game.state["global_locks"])
        self.assertFalse(self.stamp.exists())
        game.set_translation(self.b, "我的旧译。", lock=True)
        row = self.inspect(self.b)[1]
        self.assertFalse(row["can_manual"])
        self.assertTrue(row["can_keep"])
        with self.assertRaises(ValueError):
            self.decide(self.b, "manual", translation="覆盖旧译")
        self.decide(self.b)
        self.assertEqual("我的旧译。", reopen(game).translations[self.b])
        self.assertEqual(before, (hashes(self.game.source), hashes(self.game.dest)))
        self.assertEqual(["manual", "keep_manual"], [d["action"] for d in self.positions().decisions])
        self.assertTrue(self.refresh())
        self.assertEqual((1, 2, 0), tuple(read(self.stamp)[k] for k in ("resolved_unsaved", "manual_items", "unknown")))
        self.assertEqual(self.original, self.ledger.path.read_bytes())

    @unittest.skipUnless(os.name == "nt", "Windows sharing modes")
    def test_busy_old_receipt_after_a_recheck_is_repairable_without_resaving_or_resending(self):
        self.confirm()
        self.game.set_translation(self.a, "新稿已修改。", lock=True)
        before = self.stamp.read_bytes()
        with self.stamp.open("rb") as held, self.assertRaises(PermissionError) as denied:
            self.decide(self.a)
        self.assertIn(denied.exception.winerror, (5, 32))
        self.assertEqual(before, self.stamp.read_bytes())
        row = self.inspect(self.a)[1]
        self.assertTrue(row["manual_saved"])
        self.assertFalse(row["can_keep"] or row["can_release"] or row["can_manual"])
        previous = self.positions().path.read_bytes()
        with chdir(self.game.dest.parent):
            self.assertFalse(api_reconcile.saved_review_matches(self.ledger, self.ledger._read(), preparing=False))
        verdict = api_reconcile.confirmed_for_resume(*self.args)
        self.assertTrue(verdict)
        self.assertNotEqual(before, self.stamp.read_bytes())
        self.assertEqual(previous, self.positions().path.read_bytes())
        self.assertEqual(self.original, self.ledger.path.read_bytes())
        self.assertEqual(2, self.reserve(self.c, reply="saved"))

    def test_withdrawing_an_edit_is_never_permission_to_resend_but_can_be_refilled(self):
        self.confirm()
        state = reopen(self.game)
        state.revert(self.a)
        _, row = self.inspect(self.a)
        self.assertTrue(row["received_unsaved"])
        self.assertFalse(row["can_keep"] or row["can_release"])
        self.assertTrue(row["can_manual"])
        with self.assertRaises(LedgerFailure):
            self.reserve(self.c)
        # Explicitly re-entering exactly the same text is a valid new decision.
        self.decide(self.a, "manual", translation=self.extra[self.a])
        self.assertTrue(self.inspect(self.a)[1]["manual_saved"])
        self.assertEqual(self.original, self.ledger.path.read_bytes())
        self.assertEqual(2, len(self.positions().decisions))
        self.assertEqual(2, self.reserve(self.c, reply="saved"))

    def test_rechecked_edit_updates_only_the_current_position_without_another_submission(self):
        self.confirm()
        first = read(self.stamp)
        record = self.positions().path
        previous = read(record)
        self.game.set_translation(self.a, "另一份结局。", lock=True)
        old_token, edited = self.inspect(self.a)
        self.assertTrue(edited["received_unsaved"])
        self.assertFalse(edited["can_release"] or edited["can_manual"])
        self.assertFalse(self.refresh())
        with self.assertRaises(LedgerFailure):
            self.reserve(self.c)
        self.assertTrue(edited["can_keep"])
        self.game.set_translation(self.a, "我又改了一次。", lock=True)
        with self.assertRaises(ValueError):
            api_reconcile.decide(*self.args, old_token, edited["id"], "keep_manual")
        self.assertEqual(previous, read(record))
        self.decide(self.a)
        self.assertNotEqual(first["proof"], read(self.stamp)["proof"])
        after = read(record)
        self.assertEqual(previous["groups"], after["groups"])
        self.assertEqual(2, len(after["decisions"]))
        self.assertEqual(previous["decisions"][1], after["decisions"][1])
        self.assertEqual(self.original, self.ledger.path.read_bytes())
        self.assertTrue(self.inspect(self.a)[1]["manual_saved"])
        self.assertFalse(self.inspect(self.a)[1]["can_keep"])
        self.assertEqual("我又改了一次。", self.inspect(self.a)[1]["translation"])
        self.assertEqual(2, self.reserve(self.c, reply="saved"))

    def test_failure_to_flush_an_encrypted_reply_leaves_no_orphan_file(self):
        import api_reply_recovery
        from types import SimpleNamespace
        ledger_dir = self.ledger.path.parent
        before = set(ledger_dir.iterdir())
        worker = SimpleNamespace(path=self.ledger.path, _group_open=True, _read=self.ledger._read)
        with patch.object(api_reply_recovery.os, "fsync", side_effect=OSError("disk full")) as flush:
            self.assertFalse(api_reply_recovery.preserve(
                worker, self.positions(), self.game.translation_path, [self.a], self.extra,
                [{"source": self.a, "state": "valid"}]))
            flush.assert_called_once()
        self.assertEqual(before, set(ledger_dir.iterdir()))
        self.assertEqual(self.original, self.ledger.path.read_bytes())

    def test_review_recognizes_the_single_game_folder_supplied_to_the_sender(self):
        import subprocess
        import sys
        request = dict(action="inspect", pack=str(self.game.dest.parent), kind="game", source=str(self.root),
                       ledger_dir=str(self.batch[0]), job=JOB, session=SESSION, scope=SCOPE)
        def inspect():
            result = subprocess.run([sys.executable, "-B", "-X", "utf8", api_reconcile.__file__],
                                    input=json.dumps(request), text=True, encoding="utf8", capture_output=True, timeout=20)
            return result.returncode, json.loads(result.stdout)
        rc, view = inspect()
        self.assertEqual(0, rc, view.get("error"))
        self.assertFalse(view["rows"][0]["can_release"] and view["rows"][0]["received_unsaved"])
        self.assertEqual({self.a, self.b}, {r["source"] for r in view["rows"] if r.get("received_unsaved")})
        shutil.copytree(self.game.source, self.root / "also-a-game")
        self.assertNotEqual(inspect()[0], 0)
        self.assertEqual(self.original, self.ledger.path.read_bytes())

    def test_review_reopens_proven_pack_pair_by_parent_or_its_exact_copy(self):
        import subprocess
        import sys
        pack = self.game.dest.parent
        original = self.game.source.rename(pack / "Voyage-cn")
        copy = self.game.dest
        (copy / "来源.txt").write_text(str(original), encoding="utf8")
        (self.game.work / "source.txt").write_text(str(original), encoding="utf8")
        put(self.game.review_path, {**read(self.game.review_path), "source": str(original)})
        request = dict(action="inspect", pack=str(pack), kind="game",
                       ledger_dir=str(self.batch[0]), job=JOB, session=SESSION, scope=SCOPE)
        def inspect(selected):
            result = subprocess.run([sys.executable, "-B", "-X", "utf8", api_reconcile.__file__],
                input=json.dumps(dict(request, source=str(selected))), text=True, encoding="utf8",
                capture_output=True, timeout=20)
            return result.returncode, json.loads(result.stdout)
        before = hashes(pack)
        for chosen in [original, pack, copy]:
            with self.subTest(chosen=chosen.name):
                rc, view = inspect(chosen)
                self.assertEqual(0, rc, view.get("error"))
                self.assertEqual({self.a, self.b}, {r["source"] for r in view["rows"] if r.get("received_unsaved")})
        self.assertEqual(before, hashes(pack))
        wrong = shutil.copytree(copy, pack / "also-cn")
        self.assertNotEqual(inspect(wrong)[0], 0)
        self.assertNotEqual(inspect(pack)[0], 0)
        self.assertEqual(self.original, self.ledger.path.read_bytes())

    def test_a_changed_table_during_preview_cannot_share_the_new_token(self):
        self.game.set_translation(self.a, "保留甲。", lock=True)
        before = read(self.game.translation_path)
        swapped = {**before, self.a: "", self.b: "手改乙。"}
        extract = api_reconcile.rm_embed.extract_game

        def swap_once(*args, **kwargs):
            put(self.game.translation_path, swapped)
            return extract(*args, **kwargs)

        with patch.object(api_reconcile.rm_embed, "extract_game", side_effect=swap_once):
            with self.assertRaisesRegex(ValueError, "变化"):
                self.inspect(self.a)
        self.assertTrue(self.inspect(self.b)[1]["can_keep"])
        self.assertEqual(swapped, read(self.game.translation_path))
        self.assertEqual(self.original, self.ledger.path.read_bytes())

    def test_reopen_between_table_and_lock_does_not_certify_a_partial_manual_edit(self):
        import story_changes
        import rm_version_bridge
        from rm_text_review import TextReview
        state = TextReview(self.game.source, self.game.dest, self.game.work)
        old = state.translation_path.read_bytes()
        put_original = story_changes._put

        def power_loss(path, data, expected):
            if path == state.review_path:
                raise SystemExit("interrupted before writing the review")
            return put_original(path, data, expected)

        with patch.object(story_changes, "_put", side_effect=power_loss), self.assertRaises(SystemExit):
            state.set_translation(self.a, "尚未提交。", lock=True)
        self.assertTrue((state.work / rm_version_bridge.PENDING).is_file())
        self.assertNotEqual(old, state.translation_path.read_bytes())
        self.assertFalse(self.inspect(self.a)[1]["can_keep"])
        self.assertEqual(old, state.translation_path.read_bytes())
        self.assertTrue(self.inspect(self.a)[1]["can_manual"])
        self.assertFalse(self.stamp.exists())
        self.assertEqual(self.original, self.ledger.path.read_bytes())

    def test_unknown_before_an_unsaved_reply_does_not_force_a_retry_or_block_untouched_text(self):
        self.confirm()
        self.reserve(self.c)
        self.reserve(self.d, reply="received")
        self.assertEqual([0, 2], read(self.ledger.path)["unsaved_slots"])
        self.decide(self.d, "manual", translation="已经收到的第四句。")
        self.assertTrue(self.inspect(self.c)[1]["can_release"])
        self.assertFalse(self.inspect(self.d)[1]["can_release"])
        stamp = read(self.stamp)
        self.assertEqual((3, 2, 3), (stamp["version"], stamp["resolved_unsaved"], stamp["manual_items"]))
        self.assertEqual((3, 2, 0, 1), counters(read(self.ledger.path)))
        with chdir(self.game.dest.parent):
            self.assertTrue(api_reconcile.saved_review_matches(self.ledger, self.ledger._read(), preparing=False))
        self.assertFalse(self.positions().pending([self.c, self.d]))
        self.assertEqual(4, self.reserve(self.e, reply="saved"))
        self.assertEqual((4, 3, 1, 1), counters(read(self.ledger.path)))
        self.assertFalse(self.positions().pending([self.c, self.d]))
        self.decide(self.c, "not_accepted")
        self.assertEqual(2, read(self.stamp)["version"])
        self.assertEqual(5, self.reserve(self.c, reply="saved"))

    def test_confirmed_text_moved_or_edited_before_refresh_is_not_certified_again(self):
        self.confirm()
        self.stamp.unlink()  # interrupt between the last decision and the optional receipt
        self.game.set_translation(self.a, "另一份结局。", lock=True)
        self.assertFalse(self.inspect(self.a)[1]["manual_saved"])
        self.assertFalse(self.refresh())
        self.assertFalse(self.stamp.exists())
        self.assertEqual(self.original, self.ledger.path.read_bytes())

    def test_explicit_keep_and_unique_location_edit_are_real_saves_but_an_empty_lock_is_not(self):
        self.game.keep_here(self.a)
        self.game.set_translation(self.b, "第二班船。", scope="location", lock=True)
        self.assertEqual(self.a, self.inspect(self.a)[1]["translation"])
        self.assertEqual("第二班船。", self.inspect(self.b)[1]["translation"])
        self.decide(self.a)
        self.decide(self.b)
        self.assertTrue(self.refresh())
        self.assertEqual(2, self.reserve(self.c, reply="received"))
        review = self.game.work / "正文复核.json"
        put(review, {**read(review), "global_locks": [self.c]})
        empty = self.inspect(self.c)[1]
        self.assertFalse(any(empty[k] for k in ("can_release", "can_keep", "can_manual", "manual_saved")))
        self.assertFalse(self.refresh())

    def test_old_keep_requires_the_original_review_writer_and_matching_edition(self):
        self.confirm()
        pos = self.positions().path
        data = read(pos)
        for decision in data["decisions"]:
            del decision["save_proof"]
        put(pos, data)
        self.assertTrue(self.refresh())
        review = self.game.work / "正文复核.json"
        prior = read(review)
        for wrong in ("version", "text", "missing"):
            value = deepcopy(prior)
            origins = value["global_origins"]
            if wrong == "missing":
                del origins[self.a]
            else:
                origins[self.a][wrong] = "1" * 64
            put(review, value)
            self.assertFalse(self.refresh())
            with self.assertRaises(LedgerFailure):
                self.reserve(self.c)
        self.assertEqual(self.original, self.ledger.path.read_bytes())

    def test_only_original_worker_can_acknowledge_an_attempt_once(self):
        other = BatchLedger(*self.batch)
        with self.assertRaises(LedgerFailure):
            other.reserve(positions_checked=True)
        job = (self.batch[0], "d" * 12, SESSION, SCOPE, 10)
        dropped, current = BatchLedger(*job), BatchLedger(*job)
        dropped.reserve()
        second = current.reserve(positions_checked=True)
        with self.assertRaises(LedgerFailure):
            dropped.received(second)
        with self.assertRaises(LedgerFailure):
            BatchLedger(*job).rejected(second)
        current.received(second)
        for callback in (current.received, current.rejected):
            with self.assertRaises(LedgerFailure):
                callback(second)
        current.saved()
        self.assertEqual((2, 1, 1, 1), counters(read(current.path)))


class LostReviewProof(unittest.TestCase):
    single = r"次は\V[5]号です。"

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.game = relay.edition(root, "ferry", relay.route(False), {**relay.OLD, relay.SHARED: ""},
                                  extra={self.single: "", "渡りますか。": ""})
        self.batch = (root / "hanhua-api-batches", JOB, SESSION, SCOPE, 5)
        self.args = self.game.source, self.game.dest, self.game.work, *self.batch[:-1]
        self.ledger = BatchLedger(*self.batch)
        self.stamp = self.ledger.path.with_suffix(".review")

    def attempt(self, text, *, received=False):
        from translation_memory import fingerprint
        pos = Positions(self.game.work, JOB, SCOPE, "Japanese", document="ManualTransFile.json",
                        source_version=source_version(self.game.translations))
        worker = BatchLedger(*self.batch)
        worker.acquire_run()
        try:
            pos.bind_worker(worker, worker._read())
            self.assertEqual([text], pos.pending([text]))
            pos.change([text], "unknown", evidence={text: fingerprint(self.game.locations[text])})
            with chdir(self.game.dest.parent):
                sequence = worker.reserve(positions_checked=True)
                if received:
                    worker.received(sequence)
        finally:
            worker.close()
        return pos.path

    def manual(self, text, value):
        token, rows = api_reconcile.inspect(*self.args)
        row, = [r for r in rows if r["source"] == text]
        self.assertTrue(row["can_manual"])
        self.assertFalse(row["can_release"])
        api_reconcile.decide(*self.args, token, row["id"], "manual", translation=value)

    def fill_both(self):
        path = self.attempt(relay.SHARED)
        self.manual(relay.SHARED, relay.LOCKED)
        self.assertFalse(self.stamp.exists())
        self.manual(relay.SHARED, relay.NEW_BASE)
        self.assertEqual(1, len(read(path)["decisions"]))
        self.assertEqual((1, 0, 0, 1), counters(read(self.ledger.path)))
        self.assertEqual(1, read(self.stamp)["version"])

    def other_draft(self):
        from api_reply_recovery import managed_table
        return managed_table(self.game.work, self.game.source, self.game.dest)

    def test_refresh_checks_each_lost_occurrence_without_resubmitting(self):
        from api_reply_recovery import UnresolvedTable
        self.fill_both()
        config = dict(directory=str(self.ledger.path.parent), job_id="9" * 12, scope_id=relay.OTHER)
        self.enterContext(patch.dict(os.environ, HANHUA_API_BATCH=json.dumps(config)))
        with self.other_draft():
            pass
        self.stamp.unlink()  # The final receipt was interrupted after the position commit.
        original = self.ledger.path.read_bytes()
        source = self.game.source / "data/Map001.json"
        review = self.game.review_path
        old_map, old_review = source.read_bytes(), review.read_bytes()
        for change in ("move", "speaker", "remove", "control", "undo"):
            with self.subTest(change=change):
                source.write_bytes(old_map)
                review.write_bytes(old_review)
                if change == "control":
                    data = read(review)
                    edit, = [e for e in data["overrides"].values() if e["translation"] == relay.NEW_BASE]
                    edit["translation"] = relay.NEW_BASE.replace(r"\V[2]", r"\V[4]")
                    put(review, data)
                    with self.assertRaisesRegex(ValueError, "控制码"):
                        reopen(self.game).apply()
                elif change == "undo":
                    reopen(self.game).revert(relay.SHARED, scope="location", location=1)
                else:
                    data = read(source)
                    commands = data["events"][1]["pages"][0]["list"]
                    index = max(i for i, c in enumerate(commands) if c["parameters"] == [relay.SHARED]) - 1
                    if change == "move":
                        commands.insert(index, relay.cmd(108, ["shift"], 1))
                    elif change == "speaker":
                        commands[index]["parameters"][-1] = "別人"
                    else:
                        del commands[index:index + 2]
                    put(source, data)
                before = hashes(self.game.work), hashes(self.game.dest), hashes(self.game.source)
                self.assertFalse(api_reconcile.decide(*self.args, None, None, "refresh_review"))
                with self.assertRaises(UnresolvedTable), self.other_draft():
                    self.fail("a different job would repeat a lost submission")
                self.assertFalse(self.stamp.exists())
                self.assertEqual(before, (hashes(self.game.work), hashes(self.game.dest), hashes(self.game.source)))
        source.write_bytes(old_map)
        review.write_bytes(old_review)
        reopen(self.game).set_translation(relay.SHARED, relay.OLD_BASE, scope="location", location=1)
        self.assertTrue(api_reconcile.decide(*self.args, None, None, "refresh_review"))
        self.assertEqual(original, self.ledger.path.read_bytes())
        reopen(self.game).apply()
        commands = read(self.game.dest / "data/Map001.json")["events"][1]["pages"][0]["list"]
        self.assertEqual([relay.LOCKED, relay.OLD_BASE],
                         [c["parameters"][0] for c in commands if c["code"] == 401 and r"\V[2]" in c["parameters"][0]])

    def test_keep_rechecks_the_effective_value_in_main_and_retry_reviews(self):
        from rm_text_review import _RETRY_RESULTS
        value = r"下一个是\V[5]号。"
        self.game.set_translation(self.single, value, lock=True)
        table = self.game.translation_path
        for staged, job in ((False, JOB), (True, "e" * 12)):
            with self.subTest(staged=staged):
                args = (*self.args[:4], job, SESSION, SCOPE)
                batch = BatchLedger(*args[3:], 2)
                pos = Positions(self.game.work / "重译检查" if staged else self.game.work, job, SCOPE, "Japanese",
                                document=_RETRY_RESULTS if staged else table.name,
                                source_version=source_version(self.game.translations))
                pos.change([self.single], "unknown")
                batch.reserve()
                # A legacy single loss has no per-request group or location digest.
                old = read(pos.path)
                del old["groups"]
                put(pos.path, old)
                put(table, {**read(table), self.single: value})
                token, rows = api_reconcile.inspect(*args)
                row, = [r for r in rows if r["source"] == self.single]
                self.assertTrue(row["can_keep"])
                api_reconcile.decide(*args, token, row["id"], "keep_manual")
                stamp = batch.path.with_suffix(".review")
                stamp.unlink()
                original = batch.path.read_bytes(), pos.path.read_bytes()
                for bad in ("", r"下一个是\V[6]号。"):
                    put(table, {**read(table), self.single: bad})
                    self.assertFalse(api_reconcile.decide(*args, None, None, "refresh_review"))
                    self.assertFalse(stamp.exists())
                put(table, {**read(table), self.single: value})
                self.assertTrue(api_reconcile.decide(*args, None, None, "refresh_review"))
                self.assertEqual(original, (batch.path.read_bytes(), pos.path.read_bytes()))

    def test_mixed_receipt_cannot_carry_a_lost_edit_past_a_changed_occurrence(self):
        self.fill_both()
        position = self.attempt(self.single, received=True)
        self.manual(self.single, r"下一个是\V[5]号。")
        stamp = read(self.stamp)
        self.assertEqual((2, 1, 0, 1), counters(stamp))
        self.assertEqual(1, stamp["manual_items"])  # Only the received slot.

        def verify():
            return api_reconcile.saved_review_matches(self.ledger, self.ledger._read(), preparing=False,
                                                       pack=self.game.dest.parent, source=self.game.source)

        self.assertTrue(verify())
        source = self.game.source / "data/Map001.json"
        original = source.read_bytes()
        moved = read(source)
        moved["events"][1]["pages"][0]["list"] = relay.route(True)
        put(source, moved)
        before = hashes(self.game.work), self.ledger.path.read_bytes(), self.stamp.read_bytes()
        self.assertFalse(verify())
        self.assertFalse(api_reconcile.confirmed_for_resume(*self.args))
        self.assertEqual(before, (hashes(self.game.work), self.ledger.path.read_bytes(), self.stamp.read_bytes()))
        source.write_bytes(original)
        self.assertTrue(verify())
        review = self.game.review_path
        good = review.read_bytes()
        broken = read(review)
        edit, = [e for e in broken["overrides"].values() if e["translation"] == relay.NEW_BASE]
        edit["translation"] = relay.NEW_BASE.replace(r"\C[0]", "")
        put(review, broken)
        self.assertFalse(verify())
        self.assertFalse(api_reconcile.decide(*self.args, None, None, "refresh_review"))
        with self.assertRaises(LedgerFailure):
            self.attempt("渡りますか。")
        self.assertEqual(before[1:], (self.ledger.path.read_bytes(), self.stamp.read_bytes()))
        review.write_bytes(good)
        self.assertTrue(verify())
        self.attempt("渡りますか。")
        self.assertEqual((3, 1, 0, 2), counters(read(self.ledger.path)))
        self.assertEqual(2, len(read(position)["decisions"]))


class SavedResolutionRelay(unittest.TestCase):
    @relay.managed_api
    def test_locked_seventh_reply_only_last_sixty_are_submitted(self):
        # The same two-edition fixture as the failed handoff. Hold the real
        # destination open *after* request seven arrives and before replying.
        case = relay.UpgradeRelay("test_version_relay")
        self.enterContext(patch.dict(os.environ, RM_UPGRADE_RELAY_EVIDENCE=
                                     os.environ.get("API_SAVED_RESOLUTION_EVIDENCE", "")))
        self.addCleanup(case.doCleanups)
        case.setUp()
        extra = relay.additions()
        keys = list(extra)
        old, game = case.prepare_upgrade(extra)
        initial = hashes(game.dest)
        case.start_receiver(extra, glossary=relay.GLOSSARY, hold_table=game.translation_path)
        peer = case.peer
        stamp = peer.ledger.with_suffix(".review")
        request = dict(action="inspect", pack=str(game.dest.parent), kind="game", source=str(game.source),
                       ledger_dir=str(case.batches), job=JOB, session=SESSION, scope=SCOPE)

        def review(action="inspect", expected=0, **kwargs):
            result = case.run_tool("api_reconcile.py", request={**request, "action": action, **kwargs})
            self.assertEqual(expected, result.returncode, result.stdout[-300:] + result.stderr[-300:])
            return json.loads(result.stdout)

        def checkpoint(phase, counts, positions, edits):
            response = review()
            rows = [r for r in response["rows"] if r["source"] in extra]
            ledger = read(peer.ledger)
            table = read(game.translation_path)
            journal = read(next(game.work.glob(".api-positions-*.json")))
            put(case.root / (phase + "-counts.json"), dict(ledger=ledger, rows=rows, table=table,
                positions=journal, posts=len(peer.receipts), review=read(stamp) if stamp.exists() else None,
                originals=[hashes(old.source), hashes(game.source)], copy=hashes(game.dest)))
            self.assertEqual(counts, counters(ledger))
            self.assertEqual(positions, Counter(r["status"] for r in rows))
            self.assertEqual(edits, len(journal["decisions"]))
            self.assertEqual(counts[0], len(peer.receipts))
            self.assertEqual(keys[:counts[0] * 20], [k for post in peer.receipts for k in post["texts"]])
            self.assertEqual(case.originals, [hashes(old.source), hashes(game.source)])
            self.assertEqual(case.old_files, [hashes(old.dest), hashes(old.work)])
            self.assertTrue(all(table[k] == extra[k] for k in keys[:120]))
            self.assertTrue(all(not table[k] for k in keys[counts[0]*20:]))
            if counts[0] == 7:
                self.assertEqual(initial, hashes(game.dest))
            return response["token"], rows

        try:
            failed = case.translate(game, "write-fail", 1)
        finally:
            if peer.reader:
                peer.reader.close()
        self.assertEqual(("error", "translate"), (failed[-1]["type"], failed[-1]["phase"]))
        self.assertTrue(peer.reader and peer.reader.closed)
        original = peer.ledger.read_bytes()
        first = (7, 7, 6, 0)
        pending = dict(saved=120, unknown=20, unsent=60)
        token, rows = checkpoint("write-fail", first, pending, 0)
        pending_rows = [r for r in rows if r["status"] == "unknown"]
        self.assertTrue(all(r["received_unsaved"] and r["can_manual"] and not r["can_release"]
                            for r in pending_rows))
        # Cancelling an open review submits no decision. A new inspection,
        # a previous batch, and a stale service/session must have no effect.
        before = hashes(game.work)
        self.assertEqual(token, review()["token"])
        rejected = {}
        for label, action, arg in (
                ("wrong-api", "inspect", dict(scope=relay.OTHER)),
                ("wrong-draft", "refresh_review", dict(session=SESSION + "-other")),
                ("wrong-decision", "not_accepted", dict(token=token, item=rows[120]["id"])),
                ("previous", "manual", dict(token=token, item=rows[0]["id"], translation="不要更改。")),
                ("stale", "manual", dict(token="old", item=rows[120]["id"], translation="不要更改。"))):
            rejected[label] = review(action, 1, **arg)["error"]
        put(case.root / "refused.json", rejected)
        self.assertEqual(before, hashes(game.work))
        self.assertEqual(original, peer.ledger.read_bytes())
        self.assertFalse(stamp.exists())
        case.translate(game, "unlocked", 1)
        _, rows = checkpoint("unlocked", first, pending, 0)
        state = reopen(game)
        args = (state.source, state.dest, state.work, case.batches, JOB, SESSION, SCOPE)
        manual = {}
        for i, row in enumerate([r for r in rows if r["status"] == "unknown"], 1):
            source = row["source"]
            self.assertEqual(keys[119 + i], source)
            manual[source] = f"开往灯塔的是第{source[1:4]}班船。"
            state.set_translation(source, manual[source], lock=True)
            token, _ = api_reconcile.inspect(*args)
            if i == 20:
                self.assertFalse(review("refresh_review")["reviewed"])
                case.translate(game, "one-missing", 1)
                token, _ = checkpoint("one-missing", first, dict(saved=139, unknown=1, unsent=60), 19)
                self.assertTrue(review("keep_manual", token=token, item=row["id"])["done"])
            else:
                api_reconcile.decide(*args, token, row["id"], "keep_manual")
                self.assertFalse(stamp.exists())
        put(case.root / "manual.json", manual)
        checkpoint("confirmed", first, dict(saved=140, unsent=60), 20)
        self.assertEqual(original, peer.ledger.read_bytes())
        self.assertTrue(stamp.exists(), "20 confirmed manual saves must settle the received group")
        self.assertTrue(review("refresh_review")["reviewed"])
        self.assertEqual(original, peer.ledger.read_bytes())
        self.assertEqual(7, len(peer.receipts))
        with patch.dict(case.env, HANHUA_API_SCOPE=relay.OTHER):
            case.translate(game, "other-service", 1)
        self.assertEqual(original, peer.ledger.read_bytes())
        self.assertEqual(7, len(peer.receipts))
        last = case.translate(game, "resume", 0)
        self.assertEqual("writeback_complete", last[-1]["outcome"])
        checkpoint("resume", (10, 10, 9, 0), dict(saved=200), 20)
        self.assertEqual(["write-fail"] * 7 + ["resume"] * 3, [p["phase"] for p in peer.receipts])
        for i, post in enumerate(peer.receipts, 1):
            self.assertEqual((i, i-1, i-1-int(i > 7), 1), counters(post["reserved"]))
            self.assertEqual(keys[(i-1)*20:i*20], post["texts"])
            self.assertEqual([extra[k] for k in post["texts"]], post["reply"])
        saved = reopen(game)
        self.assertEqual({**extra, **manual}, {s: saved.translations[s] for s in keys})
        self.assertEqual(set(manual) | {"潮の駅"}, set(saved.state["global_locks"]))
        output = game.dest / "data"
        lines = read(output / "Map002.json")["events"][1]["pages"][0]["list"]
        self.assertEqual([manual.get(k, extra[k]) for k in keys if k != relay.MENU],
                         [c["parameters"][0] for c in lines if c["code"] == 401])
        self.assertEqual(extra[relay.MENU], read(output / "System.json")["terms"]["commands"][11])
        self.assertEqual(relay.MANUAL, read(output / "CommonEvents.json")[1]["list"][1]["parameters"][0])
        self.assertEqual([(relay.CAPTAIN, relay.LOCKED, True), (relay.CONDUCTOR, relay.NEW_BASE, False)],
                         [(r["speaker"], r["translation"], r["locked"]) for r in saved.rows()
                          if r["source"] == relay.SHARED])
        cli = case.run_tool("rm_text_review.py", "--review", game.dest, "--work", game.work)
        self.assertEqual(0, cli.returncode, cli.stderr)
        entries = json.loads(cli.stdout)
        self.assertEqual({**extra, **manual}, {r["source"]: r["translation"] for r in entries if r["source"] in extra})
        import one_click_rm
        message, checked = one_click_rm.check_game_copy(game.source, game.dest, game.work)
        self.assertTrue(checked, message)
        self.assertEqual(len(entries), read(game.work / "正文自动质检.json")["verified"])
        put(case.root / "reopened.json", entries)
