import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import api_translation_work
import test_rm_upgrade_relay as relay
import workspace_api


class WorkTests(unittest.TestCase):
    @relay.managed_api
    def test_tyrano_review_then_resume_only_the_next_language(self):
        from workspace_api_positions import Positions
        self.enterContext(mock.patch.dict(os.environ, RM_UPGRADE_RELAY_EVIDENCE=""))
        case = relay.UpgradeRelay("test_version_relay")
        self.addCleanup(case.doCleanups)
        case.setUp()
        pack, source, dest = (case.root / name for name in ("pack", "game", "copy"))
        pack.mkdir()
        script = Path("data/scenario/start.ks")
        (source / script).parent.mkdir(parents=True)
        original = '[glink text="港へ行く" target="*sea"]\nStart now[p]\n'
        (source / script).write_text(original, encoding="utf-8")
        case.start_receiver({"Start now":"现在出发"}, drop=1)
        request = dict(pack=str(pack), kind="game", source=str(source), ledger_dir=str(case.batches),
                       job=relay.JOB, session=relay.SESSION, scope=relay.SCOPE)

        def launch(expected):
            case.peer.phase = "start" if not case.peer.receipts else "resume"
            result = case.run_tool("one_click_game_text.py", "--output-dir", dest, source)
            self.assertEqual(expected, result.returncode, result.stdout)

        launch(2)
        self.assertFalse(dest.exists())
        data = json.loads(case.run_tool("api_reconcile.py", request=dict(request, action="inspect")).stdout)
        unknown, = [row for row in data["rows"] if row["status"] == "unknown"]
        self.assertEqual("港へ行く", unknown["source"])
        self.assertEqual(["Start now"], [row["source"] for row in data["rows"] if row["status"] == "unsent"])
        manual = dict(request, action="manual", token=data["token"], item=unknown["id"], translation="去码头")
        work = case.root / "hanhua-api-work" / relay.JOB
        before = relay.hashes(work), relay.hashes(case.batches)
        for invalid in ("去码头[p]", '去"码头', "港へ行く"):
            with self.subTest(invalid=invalid):
                rejected = case.run_tool("api_reconcile.py", request=dict(manual, translation=invalid))
                self.assertEqual(1, rejected.returncode, rejected.stdout)
                self.assertIn("TyranoScript", json.loads(rejected.stdout)["error"])
                self.assertEqual(before, (relay.hashes(work), relay.hashes(case.batches)))
        launch(2)
        self.assertEqual([["港へ行く"]], [r["texts"] for r in case.peer.receipts])
        self.assertFalse(dest.exists() or case.peer.ledger.with_suffix(".review").exists())
        self.assertEqual(0, case.run_tool("api_reconcile.py", request=manual).returncode)
        # An earlier version could have committed this exact invalid edit and its receipt.
        japanese = work / "translated-Japanese.json"
        valid = japanese.read_bytes()
        relay.put(japanese, {"港へ行く": "去码头[p]"})
        prior = relay.hashes(work), relay.hashes(case.batches)
        launch(2)
        self.assertEqual([["港へ行く"]], [r["texts"] for r in case.peer.receipts])
        self.assertEqual(prior, (relay.hashes(work), relay.hashes(case.batches)))
        self.assertFalse(dest.exists())
        # A worker may have stopped after saving its decision but before saving its receipt.
        stamp = case.peer.ledger.with_suffix(".review")
        stamp.unlink()
        refresh = dict(request, action="refresh_review")
        rebuilt = case.run_tool("api_reconcile.py", request=refresh)
        self.assertIn("TyranoScript", json.loads(rebuilt.stdout)["error"])
        self.assertFalse(stamp.exists())
        self.assertEqual(prior[0], relay.hashes(work))
        japanese.write_bytes(valid)
        restored = case.run_tool("api_reconcile.py", request=refresh)
        self.assertTrue(json.loads(restored.stdout)["reviewed"] and stamp.is_file())
        record = Positions(work, relay.JOB, relay.SCOPE, "English", document="translated-English.json",
                           source_version=api_translation_work.source_version(["Start now"])).path
        held = record.rename(record.with_suffix(".held"))
        launch(2)
        self.assertFalse(record.exists() or dest.exists())
        self.assertEqual(1, len(case.peer.receipts))
        held.rename(record)
        launch(0)
        self.assertEqual([["港へ行く"], ["Start now"]], [r["texts"] for r in case.peer.receipts])
        self.assertEqual(original, (source / script).read_text(encoding="utf-8"))
        self.assertEqual('[glink text="去码头" target="*sea"]\n现在出发[p]\n',
                         (dest / script).read_text(encoding="utf-8"))
        ledger = relay.read(case.peer.ledger)
        self.assertEqual((2, 1, 1, 1), tuple(ledger[k] for k in ("sent","received","saved","unknown")))

    def test_managed_checkpoint_persists_and_rejects_other_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            game = root / "game"
            game.mkdir()
            scope = "c" * 32
            config = json.dumps(dict(directory=str(root / "data" / "hanhua-api-batches"),
                                     job_id="a" * 12, session_id="b" * 12, scope_id=scope, limit=10))
            with mock.patch.dict(os.environ, {"HANHUA_API_BATCH":config, "HANHUA_API_SCOPE":scope}), \
                 mock.patch.object(workspace_api, "_batch", None), mock.patch.object(workspace_api, "_batch_config", None):
                with api_translation_work.translation_work(game, "tyrano", ["一", "二"]) as folder:
                    (folder / "translated-Japanese.json").write_text('{"一":"手改","二":""}', encoding="utf-8")
                with api_translation_work.translation_work(game, "tyrano", ["一", "二"]) as folder:
                    self.assertEqual("手改", api_translation_work.saved_mapping(folder / "translated-Japanese.json", ["一", "二"])["一"])
                with self.assertRaises(RuntimeError):
                    with api_translation_work.translation_work(game, "tyrano", ["一", "三"]):
                        pass

    def test_job_lease_blocks_second_worker(self):
        from workspace_api_ledger import BatchLedger, LedgerFailure
        with tempfile.TemporaryDirectory() as tmp:
            args = (Path(tmp), "a" * 12, "b" * 12, "c" * 32, 10)
            first = BatchLedger(*args)
            second = BatchLedger(*args)
            try:
                first.acquire_run()
                with self.assertRaises(LedgerFailure):
                    second.acquire_run()
            finally:
                first.close()
                second.close()


if __name__ == "__main__":
    unittest.main()
