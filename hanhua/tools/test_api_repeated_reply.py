"""No shared base translation may be silently applied to two speakers."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import api_reconcile as reconcile
import api_reply_recovery
import test_rm_upgrade_relay as relay
from workspace_api_ledger import BatchLedger
from workspace_api_positions import Positions, source_version


class DistinctSpeakers(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.state = game = relay.edition(root, "two", relay.route(False), {**relay.OLD, relay.SHARED: ""})
        self.batch = BatchLedger(root / "hanhua-api-batches", relay.JOB, relay.SESSION, relay.SCOPE, 2)
        self.positions = Positions(game.work, relay.JOB, relay.SCOPE, "Japanese", document="ManualTransFile.json",
                                   source_version=source_version(game.translations))
        self.positions.change([relay.SHARED], "unknown")
        self.batch.received(self.batch.reserve())
        self.args = game.source, game.dest, game.work, self.batch.path.parent, relay.JOB, relay.SESSION, relay.SCOPE
        self.stamp = self.batch.path.with_suffix(".review")
        self.before = self.batch.path.read_bytes()

    def inspect(self):
        token, rows = reconcile.inspect(*self.args)
        row, = [r for r in rows if r["source"] == relay.SHARED]
        return token, row

    def save(self, text):
        token, row = self.inspect()
        self.assertFalse(row["can_release"])
        self.assertTrue(row["can_manual"])
        reconcile.decide(*self.args, token, row["id"], "manual", translation=text)

    def test_separate_edits_issue_one_receipt_only_after_both_are_saved(self):
        token, first = self.inspect()
        self.assertTrue(first["can_manual"])
        self.assertEqual(0, first["manual_target"])
        self.assertEqual(2, len(first["location"]))
        with self.assertRaises(ValueError):
            reconcile.decide(*self.args, token, first["id"], "not_accepted")
        self.save(relay.LOCKED)
        self.assertFalse(self.stamp.exists())
        self.assertEqual(1, self.inspect()[1]["manual_target"])
        self.assertFalse(self.inspect()[1]["can_keep"])
        self.assertEqual([], relay.read(self.positions.path)["decisions"])
        with self.assertRaises(ValueError):
            reconcile.decide(*self.args, token, first["id"], "manual", translation=relay.NEW_BASE)
        self.save(relay.NEW_BASE)
        row = self.inspect()[1]
        self.assertTrue(row["manual_saved"])
        self.assertEqual([relay.LOCKED, relay.NEW_BASE], row["location_values"])
        self.assertEqual(1, relay.read(self.stamp)["manual_items"])
        self.assertEqual(self.before, self.batch.path.read_bytes())
        fresh = relay.reopen(self.state)
        self.assertEqual("", fresh.translations[relay.SHARED])
        self.assertEqual([relay.LOCKED, relay.NEW_BASE],
                         [r["translation"] for r in fresh.rows() if r["source"] == relay.SHARED])
        self.assertEqual(1, len(relay.read(self.positions.path)["decisions"]))

    def test_new_draft_cannot_borrow_a_receipt_after_one_speaker_was_reverted(self):
        self.save(relay.LOCKED)
        self.save(relay.NEW_BASE)
        stamp = self.stamp.read_bytes()
        config = json.dumps(dict(directory=str(self.batch.path.parent), job_id="9" * 12, scope_id=relay.OTHER))
        with patch.dict("os.environ", HANHUA_API_BATCH=config):
            with api_reply_recovery.managed_table(self.state.work, self.state.source, self.state.dest):
                pass
            relay.reopen(self.state).revert(relay.SHARED, scope="location", location=1)
            before = relay.hashes(self.state.work)
            with self.assertRaises(api_reply_recovery.UnresolvedTable):
                with api_reply_recovery.managed_table(self.state.work, self.state.source, self.state.dest):
                    self.fail("a second job could submit the reverted line")
            self.assertEqual(before, relay.hashes(self.state.work))
            self.assertEqual(stamp, self.stamp.read_bytes())
            self.assertEqual(self.before, self.batch.path.read_bytes())

    def test_saved_speaker_stays_intact_and_a_shared_reply_is_never_bulk_filled(self):
        row = self.inspect()[1]
        self.batch.path.with_suffix(".pending").write_bytes(b"fixture")
        decoded = json.dumps({row["id"]: relay.OLD_BASE}).encode()
        with patch("win32crypt.CryptUnprotectData", return_value=(None, decoded)):
            self.assertEqual([], api_reply_recovery.preview(self.batch.path, self.state.work, [row])["entries"])
        self.state.set_translation(relay.SHARED, relay.NEW_BASE, scope="location", location=1)
        self.save(relay.LOCKED)
        shown = self.inspect()[1]
        self.assertTrue(shown["manual_saved"])
        self.assertEqual([relay.LOCKED, relay.NEW_BASE], shown["location_values"])
        self.assertFalse(self.batch.path.with_suffix(".pending").exists())
        fresh = relay.reopen(self.state)
        fresh.set_translation(relay.SHARED, relay.OLD_BASE, scope="location", location=1)
        token, row = self.inspect()
        self.assertFalse(row["manual_saved"])
        self.assertTrue(row["can_keep"])
        reconcile.decide(*self.args, token, row["id"], "keep_manual")
        self.assertEqual([relay.LOCKED, relay.OLD_BASE], self.inspect()[1]["location_values"])
        self.assertEqual(self.before, self.batch.path.read_bytes())

    def test_keep_original_for_all_supersedes_an_earlier_speaker_edit(self):
        self.state.set_translation(relay.SHARED, relay.LOCKED, scope="location", location=0)
        self.state.keep(relay.SHARED)
        fresh = relay.reopen(self.state)
        fresh.apply()
        commands = relay.read(fresh.dest / "data/Map001.json")["events"][1]["pages"][0]["list"]
        lines = [c["parameters"][0] for c in commands if c["code"] == 401]
        self.assertEqual(2, lines.count(relay.SHARED))
        self.assertNotIn(relay.LOCKED, lines)
        token, row = self.inspect()
        self.assertEqual([relay.SHARED, relay.SHARED], row["location_values"])
        self.assertTrue(row["can_keep"])
        reconcile.decide(*self.args, token, row["id"], "keep_manual")
        self.assertTrue(self.inspect()[1]["manual_saved"])
        self.assertEqual(self.before, self.batch.path.read_bytes())
