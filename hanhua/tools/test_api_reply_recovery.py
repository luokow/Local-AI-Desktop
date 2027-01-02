"""After a denied rename, review just the validated current reply without another request."""
import json
import os
import unittest
from unittest.mock import patch

import test_rm_upgrade_relay as relay


@relay.managed_api
class ReplyRecovery(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, RM_UPGRADE_RELAY_EVIDENCE=""))
        self.run_case = case = relay.UpgradeRelay("test_version_relay")
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.extra = relay.additions()
        self.old, self.game = case.prepare_upgrade(self.extra)
        self.initial = relay.hashes(self.game.dest)
        case.start_receiver(self.extra, glossary=relay.GLOSSARY, hold_table=self.game.translation_path)
        self.peer = case.peer
        try:
            self.failure = case.translate(self.game, "write-fail", 1)
        finally:
            if self.peer.reader:
                self.peer.reader.close()
        self.assertEqual(7, len(self.peer.receipts))
        self.assertTrue(self.peer.reader.closed)
        self.original = self.peer.ledger.read_bytes()
        self.pending = self.peer.ledger.with_suffix(".pending")
        self.keys = self.peer.receipts[-1]["texts"]
        self.request = dict(pack=str(self.game.dest.parent), kind="game", source=str(self.game.source),
                            ledger_dir=str(case.batches), job=relay.JOB, session=relay.SESSION, scope=relay.SCOPE)

    def review(self, action="inspect", expected=0, **kwargs):
        result = self.run_case.run_tool("api_reconcile.py", request={**self.request, "action": action, **kwargs})
        self.assertEqual(expected, result.returncode, result.stdout[-260:] + result.stderr[-180:])
        return json.loads(result.stdout)

    def test_restore_unchanged_positions_and_resume_the_unsubmitted_batches_only(self):
        self.assertTrue(self.pending.exists(), "Received reply not recoverable")
        self.assertIn("暂存", self.failure[-1]["message"])
        raw = self.pending.read_bytes()
        for src in self.keys:
            for value in (src, self.extra[src]):
                self.assertNotIn(value.encode(), raw)
                self.assertNotIn(value.encode("utf-16-le"), raw)
        self.assertFalse(list(self.game.dest.parent.rglob("*.pending")))
        before = relay.hashes(self.game.work)
        view = self.review()
        proposal = view["recovery"]
        self.assertEqual(20, len(proposal["entries"]))
        self.assertEqual(before, relay.hashes(self.game.work))
        self.assertEqual(raw, self.pending.read_bytes())
        self.review("restore_reply", 1, token=view["token"], item=proposal["revision"], scope=relay.OTHER)
        self.review("restore_reply", 1, token=view["token"], item="b" * 64)
        # An edit made while the confirmation is open invalidates the entire preview.
        keep, own = self.keys[0], "这班船改走一号码头。"
        relay.reopen(self.game).set_translation(keep, own, lock=True)
        new = relay.hashes(self.game.work)
        self.review("restore_reply", 1, token=view["token"], item=proposal["revision"])
        self.assertEqual(new, relay.hashes(self.game.work))
        current = self.review()
        entries = current["recovery"]["entries"]
        self.assertEqual(19, len(entries))
        self.assertEqual(sorted(self.extra[k] for k in self.keys[1:]), sorted(e["text"] for e in entries))
        with self.game.translation_path.open("rb"):
            self.review("restore_reply", 1, token=current["token"], item=proposal["revision"])
        self.assertEqual(raw, self.pending.read_bytes())
        self.assertEqual(new, relay.hashes(self.game.work))
        self.assertTrue(self.review("restore_reply", token=current["token"], item=proposal["revision"])["done"])
        self.assertFalse(self.pending.exists())
        self.assertEqual(self.initial, relay.hashes(self.game.dest))
        self.assertEqual(self.original, self.peer.ledger.read_bytes())
        current = self.review()
        remaining, = [r for r in current["rows"] if r["status"] == "unknown"]
        self.assertEqual((keep, own, True), (remaining["source"], remaining["translation"], remaining["can_keep"]))
        self.assertTrue(self.review("keep_manual", token=current["token"], item=remaining["id"])["done"])
        self.assertEqual(self.original, self.peer.ledger.read_bytes())
        self.assertTrue(self.review("verify_review")["reviewed"])
        own = "这班船改走二号码头。"
        relay.reopen(self.game).set_translation(keep, own, lock=True)
        self.assertFalse(self.review("verify_review")["reviewed"])
        self.assertFalse(self.review("confirm_resume")["reviewed"])
        current = self.review()
        self.assertTrue(self.review("keep_manual", token=current["token"], item=remaining["id"])["done"])
        self.assertTrue(self.review("verify_review")["reviewed"])
        self.assertEqual("writeback_complete", self.run_case.translate(self.game, "resume", 0)[-1]["outcome"])
        self.assertEqual(list(self.extra), [s for post in self.peer.receipts for s in post["texts"]])
        saved = relay.reopen(self.game)
        self.assertEqual({**self.extra, keep:own}, {s:saved.translations[s] for s in self.extra})
        self.assertEqual({"潮の駅", keep}, set(saved.state["global_locks"]))
        self.assertEqual((10, 10, 9, 0), tuple(relay.read(self.peer.ledger)[k]
                                              for k in ("sent", "received", "saved", "unknown")))
        self.assertEqual(self.run_case.originals, [relay.hashes(self.old.source), relay.hashes(self.game.source)])

    def test_another_draft_cannot_spend_on_the_same_outstanding_table(self):
        # Both drafts have an approval, but the second has no decision about
        # the first one's interrupted positions. Distinct work is independent.
        case = self.run_case
        batch = json.loads(case.env["HANHUA_API_BATCH"])
        other = "9" * 12
        config = {**batch, "job_id": other, "session_id": "unrelated-draft"}
        original = self.peer.ledger
        before = relay.hashes(self.game.work)
        pending = self.pending.read_bytes()
        self.peer.ledger = case.batches / (other + ".json")
        with patch.dict(case.env, HANHUA_API_BATCH=json.dumps(config), HANHUA_JOB_ID=other):
            result = case.run_tool("one_click_rm.py", "--output-root", self.game.dest.parent,
                                   "--progress-jsonl", self.game.source)
            self.assertEqual(7, len(self.peer.receipts), "another job repeated an already received request")
            self.assertEqual(1, result.returncode)
            self.assertIn("原任务", result.stdout)
            self.assertFalse(self.peer.ledger.exists())
            self.assertEqual(before, relay.hashes(self.game.work))
            self.assertEqual(pending, self.pending.read_bytes())
            self.assertEqual(self.original, original.read_bytes())
            another = relay.edition(case.root, "separate", relay.route(False), relay.OLD,
                                    extra=dict(list(self.extra.items())[:2]))
            result = case.run_tool("one_click_rm.py", "--output-root", another.dest.parent,
                                   "--progress-jsonl", another.source)
            self.assertGreater(len(self.peer.receipts), 7, result.stdout[-220:])
            self.assertEqual(0, result.returncode, result.stdout[-220:])
        self.peer.ledger = original
        self.assertEqual(pending, self.pending.read_bytes())
        self.assertEqual(20, len(self.review()["recovery"]["entries"]))

    def test_corrupt_response_can_be_discarded_but_never_used_for_replay(self):
        self.assertTrue(self.pending.exists())
        before = relay.hashes(self.game.work)
        old = self.review()
        self.pending.write_bytes(b"invalid data")
        self.review("restore_reply", 1, token=old["token"], item=old["recovery"]["revision"])
        self.review("discard_reply", 1, token=old["token"], item=old["recovery"]["revision"])
        new = self.review()
        self.assertEqual([], new["recovery"]["entries"])
        self.assertTrue(self.review("discard_reply", token=new["token"], item=new["recovery"]["revision"])["done"])
        self.assertFalse(self.pending.exists())
        self.assertNotIn("recovery", self.review())
        self.assertEqual(self.original, self.peer.ledger.read_bytes())
        self.assertEqual(before, relay.hashes(self.game.work))
        self.assertEqual(7, len(self.peer.receipts))
        self.assertFalse(self.peer.ledger.with_suffix(".review").exists())
