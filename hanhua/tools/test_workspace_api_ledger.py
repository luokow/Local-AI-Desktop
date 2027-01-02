import json
from pathlib import Path
import tempfile
import unittest

from workspace_api_ledger import BatchLedger, LedgerFailure
from workspace_api_positions import Positions, source_version


class BatchLedgerTests(unittest.TestCase):
    def test_changed_source_version_with_unknown_never_reuses_position(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = Positions(root, "a" * 12, "c" * 32, "Japanese", document="one.json",
                              source_version=source_version(["一", "二"]))
            first.change(["一"], "unknown")
            with self.assertRaisesRegex(RuntimeError, "原文已变化"):
                Positions(root, "a" * 12, "c" * 32, "Japanese", document="one.json",
                          source_version=source_version(["一", "三"]))
            other = Positions(root, "a" * 12, "c" * 32, "Japanese", document="two.json",
                              source_version=source_version(["一", "三"]))
            self.assertEqual(["一"], other.pending(["一"]))

    def test_session_identity_is_opaque_but_job_file_is_not(self):
        with tempfile.TemporaryDirectory() as folder:
            job, scope = "a" * 12, "c" * 32
            for identity in ("hanhua-empty", "a123456789bb-restored-1", "旧稿 1"):
                args = (Path(folder) / identity, job, identity, scope, 2)
                ledger = BatchLedger(*args)
                self.assertEqual(1, ledger.reserve())
                self.assertEqual(job + ".json", ledger.path.name)
                self.assertEqual(identity, json.loads(ledger.path.read_text(encoding="utf-8"))["session_id"])
                with self.assertRaises(LedgerFailure):
                    BatchLedger(*args).reserve()
                ledger.received(1)
                ledger.saved()
                with self.assertRaises(LedgerFailure):
                    BatchLedger(args[0], job, identity + "x", scope, 2).reserve()
                self.assertEqual(2, BatchLedger(*args).reserve())
            for bad in ("", "   ", None, 123):
                with self.assertRaises(LedgerFailure):
                    BatchLedger(Path(folder), job, bad, scope, 2)
            with self.assertRaises(LedgerFailure):
                BatchLedger(Path(folder), "../bad", "hanhua-empty", scope, 2)

    def test_limit_restart_and_unconfirmed_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = (Path(tmp), "a" * 12, "b" * 12, "c" * 32, 2)
            ledger = BatchLedger(*args)
            self.assertEqual(1, ledger.reserve())
            with self.assertRaises(LedgerFailure):
                BatchLedger(*args).reserve()
            ledger.received(1)
            with self.assertRaises(LedgerFailure):
                BatchLedger(*args).reserve()
            ledger.saved()
            resumed = BatchLedger(*args)
            self.assertEqual(2, resumed.reserve())
            resumed.received(2)
            resumed.saved()
            with self.assertRaises(LedgerFailure):
                ledger.reserve()
            row = json.loads(ledger.path.read_text(encoding="utf-8"))
            self.assertEqual((2, 2, 2, 0), tuple(row[k] for k in ("sent", "received", "saved", "unknown")))
            self.assertEqual(set(row), {"version", "job_id", "session_id", "scope_id", "limit",
                                        "sent", "received", "saved", "unknown", "updated_utc"})

    def test_multiple_requests_in_one_persistence_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = (Path(tmp), "a" * 12, "b" * 12, "c" * 32, 3)
            ledger = BatchLedger(*args)
            first = ledger.reserve()
            ledger.received(first)
            second = ledger.reserve()
            ledger.received(second)
            with self.assertRaises(LedgerFailure):
                BatchLedger(*args).reserve()
            ledger.saved()
            self.assertEqual(3, BatchLedger(*args).reserve())

    def test_identity_and_corruption_do_not_reset_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = (Path(tmp), "a" * 12, "b" * 12, "c" * 32, 2)
            ledger = BatchLedger(*args)
            ledger.reserve()
            with self.assertRaises(LedgerFailure):
                BatchLedger(Path(tmp), "a" * 12, "b" * 12, "d" * 32, 2).reserve()
            ledger.path.write_text("{", encoding="utf-8")
            with self.assertRaises(LedgerFailure):
                ledger.reserve()

    def test_explicit_limit_increase_preserves_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = (Path(tmp), "a" * 12, "b" * 12, "c" * 32)
            ledger = BatchLedger(*args, 1)
            ledger.received(ledger.reserve())
            ledger.saved()
            with self.assertRaises(LedgerFailure):
                ledger.reserve()
            higher = BatchLedger(*args, 2)
            self.assertEqual(2, higher.reserve())
            row = json.loads(higher.path.read_text(encoding="utf-8"))
            self.assertEqual((2, 2, 1, 1, 1), tuple(row[k] for k in ("limit", "sent", "received", "saved", "unknown")))


if __name__ == "__main__":
    unittest.main()
