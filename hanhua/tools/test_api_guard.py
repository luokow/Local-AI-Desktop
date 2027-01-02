"""Synthetic transport, position and reconciliation regressions. No network."""
import io
import json
import os
from pathlib import Path
import tempfile
from unittest import TestCase, mock
import urllib.error

import api_reconcile
import fill_ocr_local
import rm_embed
import translate_direct
import workspace_api
from workspace_api_ledger import BatchLedger, LedgerFailure
from workspace_api_positions import Positions, source_version


class Guard(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "hanhua-api-batches"
        self.job, self.session, self.scope = "a" * 12, "draft-A", "b" * 32
        self.ledger = BatchLedger(self.folder, self.job, self.session, self.scope, 10)
        self.receipt = self.folder / (self.job + ".review")
        self.work = self.root / "work"
        self.work.mkdir()
        self.source, self.copy = self.root / "game", self.root / "copy"
        self.args = (self.source, self.copy, self.work, self.folder, self.job, self.session, self.scope)
        self.lines = ["物語の結末です", "港へ帰ります"]
        self.config = dict(directory=str(self.folder), job_id=self.job, session_id=self.session,
                           scope_id=self.scope, limit=1, domains="", tm_list=[])
        self.item = workspace_api.Selection(self.root / "hanhua-api.bin", self.scope,
            "https://example.invalid/v1/chat/completions", "qwen-mt", "QwenMt")
        env = self.enterContext(mock.patch.dict(os.environ, {}))
        for name in ("HANHUA_API_SCOPE", "HANHUA_API_BATCH", "HANHUA_CLOUD_CONFIG", "HANHUA_GLOSSARY"):
            env.pop(name, None)
        self.enterContext(mock.patch.multiple(workspace_api, _batch=None, _batch_config=None, _positions_checked=False))
        self.addCleanup(self.restart)

    @staticmethod
    def restart():
        if workspace_api._batch is not None:
            workspace_api._batch.close()
        workspace_api._batch = workspace_api._batch_config = None
        workspace_api._positions_checked = False

    def managed(self):
        os.environ.update(HANHUA_API_BATCH=json.dumps(self.config), HANHUA_API_SCOPE=self.scope)
        self.enterContext(mock.patch.object(workspace_api, "_selection", return_value=(self.item, "test-secret")))
        self.enterContext(mock.patch.object(translate_direct, "load_upstream",
                                            return_value=(self.item.endpoint, self.item, self.item.model)))
        opener = self.enterContext(mock.patch.object(workspace_api.urllib.request, "build_opener"))
        return opener.return_value.open

    def game(self):
        for game in (self.source, self.copy):
            data = game / "data"
            data.mkdir(parents=True)
            (data / "System.json").write_text('{"gameTitle":"demo"}', encoding="utf8")
            commands = []
            for text in self.lines:
                commands.extend([dict(code=101, indent=0, parameters=["", 0, 0, 2, ""]),
                                 dict(code=401, indent=0, parameters=[text])])
            (data / "Map001.json").write_text(json.dumps({"events": [None, {"id": 1, "name": "",
                "pages": [{"list": commands}]}]}), encoding="utf8")
        table, locations = rm_embed.extract_game(self.source / "data")
        self.assertTrue(set(self.lines) <= table.keys())
        (self.work / "source.txt").write_text(str(self.source), encoding="utf8")
        (self.work / "ManualTransFile.json").write_text(json.dumps(table), encoding="utf8")
        (self.work / "locations.json").write_text(json.dumps(dict(locations=locations)), encoding="utf8")
        return Positions(self.work, self.job, self.scope, "Japanese", document="ManualTransFile.json",
                         source_version=source_version(table))

    def release(self, line):
        token, rows = api_reconcile.inspect(*self.args)
        selected, = [row for row in rows if row["source"] == line]
        self.assertTrue(selected["can_release"])
        api_reconcile.decide(*self.args, token, selected["id"], "not_accepted")

    def test_last_entry_clears_only_current_hold_and_keeps_historical_bytes(self):
        positions = self.game()
        positions.change(self.lines, "unknown")
        self.ledger.reserve()
        original = self.ledger.path.read_bytes()
        self.release(self.lines[0])
        self.assertFalse(self.receipt.exists(), "one decision released an entire multi-line request")
        self.release(self.lines[1])
        self.assertEqual(original, self.ledger.path.read_bytes())
        self.assertTrue(self.receipt.exists(), "last review left this session blocked forever")
        receipt = json.loads(self.receipt.read_text(encoding="utf8"))
        self.assertEqual((self.job, self.session, self.scope, 1, 1),
            tuple(receipt[k] for k in ("job_id", "session_id", "scope_id", "sent", "unknown")))
        self.assertEqual(set(receipt), {"version", "job_id", "session_id", "scope_id", "sent", "unknown"})
        self.assertEqual(self.lines, Positions(self.work, self.job, self.scope, "Japanese",
            document="ManualTransFile.json", source_version=positions.source_version).pending(self.lines))

    def test_another_unresolved_batch_or_an_unsaved_reply_still_blocks(self):
        positions = self.game()
        positions.change(self.lines, "unknown")
        self.ledger.reserve()
        other = BatchLedger(self.folder, self.job, self.session, self.scope, 10)
        other.received(other.reserve(positions_checked=True))
        self.release(self.lines[0])
        self.assertFalse(self.receipt.exists())
        self.release(self.lines[1])
        self.assertFalse(self.receipt.exists(), "received without a save cannot be cleared by not-accepted")

    def test_final_marker_failure_and_old_single_entry_recover_without_another_decision(self):
        positions = self.game()
        positions.change(self.lines[:1], "unknown")
        self.ledger.reserve()
        original = self.ledger.path.read_bytes()
        with mock.patch("rm_text_review._atomic_json", side_effect=OSError("interrupted after position save")):
            with self.assertRaises(OSError):
                self.release(self.lines[0])
        self.assertFalse(self.receipt.exists())
        for legacy in (False, True):
            if legacy:
                self.receipt.unlink()
                data = json.loads(positions.path.read_text(encoding="utf8"))
                del data["groups"]
                positions.path.write_text(json.dumps(data), encoding="utf8")
            before = positions.path.read_bytes()
            self.assertTrue(api_reconcile.decide(*self.args, None, None, "refresh_review"))
            self.assertTrue(self.receipt.exists())
            self.assertEqual(before, positions.path.read_bytes())
            self.assertEqual(original, self.ledger.path.read_bytes())

    def test_two_batches_need_all_decisions_even_after_first_batch_was_fully_reviewed(self):
        positions = self.game()
        for line in self.lines:
            positions.change([line], "unknown")
            BatchLedger(self.folder, self.job, self.session, self.scope, 10).reserve(positions_checked=True)
        self.release(self.lines[0])
        self.assertFalse(api_reconcile.decide(*self.args, None, None, "refresh_review"))
        self.assertFalse(self.receipt.exists())
        self.release(self.lines[1])
        self.assertEqual(2, json.loads(self.receipt.read_text(encoding="utf8"))["unknown"])

    def test_missing_or_interrupted_evidence_never_releases_a_batch(self):
        positions = self.game()
        positions.change(self.lines[:1], "unknown")
        self.ledger.reserve()
        BatchLedger(self.folder, self.job, self.session, self.scope, 10).reserve(positions_checked=True)
        before = positions.path.read_bytes()
        with mock.patch.object(api_reconcile.os, "replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                self.release(self.lines[0])
        self.assertEqual(before, positions.path.read_bytes())
        self.assertFalse(self.receipt.exists())
        self.release(self.lines[0])
        self.assertFalse(self.receipt.exists(), "one known entry cannot account for two attempts")

    def test_resume_preserves_a_legacy_single_unknown_when_another_batch_is_interrupted(self):
        positions = self.game()
        positions.change(self.lines[:1], "unknown")
        self.ledger.reserve()
        data = json.loads(positions.path.read_text(encoding="utf8"))
        del data["groups"]
        positions.path.write_text(json.dumps(data), encoding="utf8")
        self.config["limit"] = 10
        send = self.managed()
        send.side_effect = TimeoutError()
        table = self.work / "ManualTransFile.json"
        with self.assertRaises(workspace_api.ApiFailure):
            translate_direct.translate_mapping(json.loads(table.read_text(encoding="utf8")), table,
                                               engine="mt", eligible_keys=set(self.lines))
        self.restart()
        self.assertEqual(1, send.call_count)
        self.assertEqual(self.lines[1:], json.loads(json.loads(send.call_args.args[0].data)["messages"][0]["content"]))
        self.release(self.lines[1])
        self.assertFalse(self.receipt.exists())
        self.release(self.lines[0])
        self.assertTrue(self.receipt.exists())
        self.assertEqual(2, self.ledger._read()["unknown"])

    def test_received_but_unsaved_cannot_be_resubmitted_by_checking_positions(self):
        self.ledger.received(self.ledger.reserve())
        restarted = BatchLedger(self.folder, self.job, self.session, self.scope, 10)
        with self.assertRaises(LedgerFailure):
            restarted.reserve(positions_checked=True)
        self.ledger.saved()
        self.assertEqual(2, restarted.reserve(positions_checked=True))

    def test_legacy_cloud_does_not_retry_ambiguous_post_or_reuse_missing_scope(self):
        config = self.root / "legacy.json"
        config.write_text(json.dumps(dict(baseUrl="https://example.invalid/v1", model="qwen-mt",
                                          apiKey="test-only")), encoding="utf8")
        os.environ["HANHUA_CLOUD_CONFIG"] = str(config)
        original = config.read_bytes()
        dest = self.work / "translations.json"
        with mock.patch.object(translate_direct, "call", side_effect=TimeoutError()), \
             mock.patch.object(translate_direct.time, "sleep"):
            with self.assertRaises(TimeoutError):
                fill_ocr_local.translate_mapping({self.lines[0]: ""}, dest, engine="mt", leftover_only=True)
            self.assertEqual(1, translate_direct.call.call_count)
            translate_direct.call.reset_mock()
            with self.assertRaises(TimeoutError):
                translate_direct.translate_mapping({self.lines[0]: ""}, dest, engine="mt")
            self.assertEqual(1, translate_direct.call.call_count)
        os.environ["HANHUA_API_BATCH"] = json.dumps(self.config)
        with self.assertRaises(workspace_api.ApiFailure):
            translate_direct.load_upstream()
        self.assertEqual(original, config.read_bytes())

    def test_local_transient_error_still_retries(self):
        with mock.patch.object(translate_direct, "call", side_effect=[TimeoutError(), ["结局"]]) as send, \
             mock.patch.object(translate_direct.time, "sleep"):
            result = translate_direct._call_with_retry("local", "", "local", self.lines[:1], engine="local")
        self.assertEqual(["结局"], result)
        self.assertEqual(2, send.call_count)

    def test_sakura_alias_does_not_retry_provider_to_fix_a_term(self):
        import local_qwen
        name = "アリス"
        terms = name + " = 爱丽丝"
        os.environ["HANHUA_GLOSSARY"] = terms
        # Force a usable first reply that misses the explicit terminology.
        with mock.patch.object(local_qwen, "post_chat", return_value={
                "choices": [{"message": {"content": "别的名字"}}]}) as send:
            translate_direct.call("https://example.invalid/chat/completions", "fake", "sakura",
                                  [name], engine="mt", glossary=terms)
            self.assertEqual(1, send.call_count, "the provider was asked twice for the same sentence")
            send.reset_mock()
            translate_direct.call("http://127.0.0.1/local", "local", "sakura", [name], engine="local", glossary=terms)
            self.assertEqual(2, send.call_count, "local terminology repair disappeared")

    def test_legacy_unity_retry_timer_and_live_callback_do_not_repost(self):
        import one_click_unity
        import unity_auto_play
        os.environ["HANHUA_UNITY_ENGINE"] = "aliyun"
        game = mock.Mock()
        game.poll.side_effect = [None, None, 0]
        fill = mock.Mock(return_value=3)
        with mock.patch.object(unity_auto_play, "capture_stamp", return_value=((1, 10),)), \
             mock.patch.object(unity_auto_play.time, "monotonic", side_effect=[0, 0, 25]), \
             mock.patch.object(unity_auto_play, "session_log"):
            unity_auto_play.auto_fill_while_playing(self.root, game, fill=fill, sleep=lambda _: None)
        self.assertEqual(1, fill.call_count)
        with mock.patch.object(translate_direct, "load_upstream", return_value=("url", "key", "model")), \
             mock.patch.object(translate_direct, "call", side_effect=TimeoutError()) as send, \
             one_click_unity.live_translation(self.root):
            with self.assertRaises(TimeoutError):
                one_click_unity.cloud_lines(self.root, self.lines[:1], "", "Japanese")
            self.assertEqual([""], one_click_unity.cloud_lines(self.root, self.lines[:1], "", "Japanese"))
            self.assertEqual(1, send.call_count)

    def test_review_worker_only_transmits_selection_and_counts_cumulative_posts(self):
        import rm_text_review
        self.game()
        source_file = self.source / "data/Map001.json"
        original = source_file.read_bytes()
        table_path = self.work / "ManualTransFile.json"
        table = json.loads(table_path.read_text(encoding="utf8"))
        table[self.lines[1]] = "另一个结局的手改"
        table_path.write_text(json.dumps(table), encoding="utf8")
        before = table_path.read_bytes()
        send = self.managed()
        send.return_value.__enter__.return_value.read.return_value = json.dumps({
            "choices": [{"message": {"content": '["这个故事的结局。"]'}}]}).encode()
        review = rm_text_review.TextReview(self.source, self.copy, self.work)
        result = review.run_retry(self.lines[:1], engine="mt")
        self.assertEqual({self.lines[0]: "这个故事的结局。"}, json.loads(result.read_text(encoding="utf8")))
        with self.assertRaisesRegex(workspace_api.ApiFailure, "上限"):
            review.run_retry(self.lines[1:], engine="mt")
        self.assertEqual(1, send.call_count)
        body = json.loads(send.call_args.args[0].data)
        self.assertEqual(self.lines[:1], json.loads(body["messages"][0]["content"]))
        self.assertNotIn(self.lines[1], str(body))
        self.assertNotIn("另一个结局的手改", str(body))
        self.assertEqual(before, table_path.read_bytes())
        self.assertEqual(original, source_file.read_bytes())
        row = json.loads(self.ledger.path.read_text(encoding="utf8"))
        self.assertEqual((1, 1, 1, 0), tuple(row[k] for k in ("sent", "received", "saved", "unknown")))

    def test_catchup_at_one_of_one_keeps_unknown_skips_other_ending_and_stops_before_post(self):
        send = self.managed()
        send.side_effect = TimeoutError()
        table = {self.lines[0]: "", self.lines[1]: "保留的手改"}
        dest = self.work / "translations.json"
        dest.write_text(json.dumps(table), encoding="utf8")
        for _ in range(2):
            with self.assertRaises(workspace_api.ApiFailure):
                fill_ocr_local.translate_mapping(table.copy(), dest, engine="mt", leftover_only=True)
            self.restart()
        self.assertEqual(1, send.call_count)
        self.assertEqual(table, json.loads(dest.read_text(encoding="utf8")))
        self.assertNotIn(self.lines[1], str(json.loads(send.call_args.args[0].data)))
        self.assertNotIn("保留的手改", str(json.loads(send.call_args.args[0].data)))
        row = json.loads(self.ledger.path.read_text(encoding="utf8"))
        self.assertEqual((1, 1, 1), (row["sent"], row["limit"], row["unknown"]))

    def test_released_position_survives_preflight_stop_among_new_entries(self):
        # A manual release remains distinct from never submitted, even when no
        # budget is left for the newly approved attempt for this mixed group.
        pos = Positions(self.work, self.job, self.scope, "Japanese")
        pos.change(self.lines[:1], "released")
        self.assertEqual(self.lines, pos.pending(self.lines))
        pos.change(self.lines, "unknown")
        pos.failed(self.lines, workspace_api.ApiFailure("limit", disposition="unsent"))
        again = Positions(self.work, self.job, self.scope, "Japanese")
        self.assertEqual({again.key(self.lines[0]): "released"}, again.items)
        self.assertEqual([], again.groups)
        self.assertEqual(self.lines, again.pending(self.lines))
        again.change(self.lines, "unknown")
        again.failed(self.lines, workspace_api.ApiFailure("refused", disposition="rejected"))
        self.assertEqual({"rejected"}, set(again.items.values()))
        self.assertEqual([], again.pending(self.lines))

    def test_image_rejection_is_not_unsent_and_does_not_replay(self):
        send = self.managed()
        send.side_effect = urllib.error.HTTPError(self.item.endpoint, 403, "", {}, io.BytesIO(b""))
        table = dict.fromkeys(self.lines, "")
        dest = self.work / "translations.json"
        for _ in range(2):
            with self.assertRaises(workspace_api.ApiFailure):
                fill_ocr_local.translate_mapping(table.copy(), dest, engine="mt", leftover_only=True)
            self.restart()
        pos = Positions(self.work, self.job, self.scope, "Japanese", document=dest.name,
                        source_version=source_version(table))
        self.assertEqual({pos.key(self.lines[0]): "rejected"}, pos.items)
        self.assertEqual(self.lines[1:], pos.pending(self.lines))
        self.assertEqual(1, send.call_count)
        row = json.loads(self.ledger.path.read_text(encoding="utf8"))
        self.assertEqual((1, 0, 0, 0), tuple(row[k] for k in ("sent", "received", "saved", "unknown")))

    def test_failure_to_store_receipt_after_post_preserves_unknown(self):
        send = self.managed()
        send.return_value.__enter__.return_value.read.return_value = json.dumps({
            "choices": [{"message": {"content": '["结局"]'}}]}).encode()
        table = {self.lines[0]: ""}
        dest = self.work / "translations.json"
        with mock.patch.object(BatchLedger, "received", side_effect=LedgerFailure("interrupted")):
            with self.assertRaises(workspace_api.ApiFailure):
                fill_ocr_local.translate_mapping(table, dest, engine="mt", leftover_only=True)
        pos = Positions(self.work, self.job, self.scope, "Japanese", document=dest.name,
                        source_version=source_version(table))
        self.assertEqual({pos.key(self.lines[0]): "unknown"}, pos.items)
        self.assertEqual(1, send.call_count)

    def test_unchanged_rejected_line_is_not_reposted_when_another_line_is_added(self):
        old = Positions(self.work, self.job, self.scope, "Japanese", document="translations.json",
                        source_version=source_version(self.lines[:1]))
        old.change(self.lines[:1], "unknown")
        old.failed(self.lines[:1], workspace_api.ApiFailure("denied", disposition="rejected"))
        updated = Positions(self.work, self.job, self.scope, "Japanese", document="translations.json",
                            source_version=source_version(self.lines))
        self.assertEqual(self.lines[1:], updated.pending(self.lines))

    def test_failed_rejection_commit_or_earlier_received_part_remains_unresolved(self):
        send = self.managed()
        self.config["limit"] = 2
        os.environ["HANHUA_API_BATCH"] = json.dumps(self.config)
        payload = dict(model=self.item.model, messages=[], translation_options={})
        send.side_effect = urllib.error.HTTPError(self.item.endpoint, 403, "", {}, io.BytesIO(b""))
        with mock.patch.object(BatchLedger, "rejected", side_effect=LedgerFailure("interrupted")):
            with self.assertRaises(workspace_api.ApiFailure) as failed:
                self.item.post(self.item.endpoint, payload, 1)
        self.assertEqual("unknown", failed.exception.disposition)
        self.assertEqual(1, self.ledger._read()["unknown"])
        self.restart()
        self.config["job_id"] = "d" * 12
        os.environ["HANHUA_API_BATCH"] = json.dumps(self.config)
        send.side_effect = None
        send.return_value.__enter__.return_value.read.return_value = json.dumps({
            "choices": [{"message": {"content": "part"}}]}).encode()
        self.item.post(self.item.endpoint, payload, 1)
        send.side_effect = urllib.error.HTTPError(self.item.endpoint, 403, "", {}, io.BytesIO(b""))
        with self.assertRaises(workspace_api.ApiFailure) as partial:
            self.item.post(self.item.endpoint, payload, 1)
        self.assertEqual("unknown", partial.exception.disposition)
        row = workspace_api._batch._read()
        self.assertEqual((2, 1, 0, 0), tuple(row[k] for k in ("sent", "received", "saved", "unknown")))
        self.assertEqual(3, send.call_count)

    def test_changed_connection_and_stale_scope_never_use_a_different_key(self):
        send = self.managed()
        payload = dict(model=self.item.model, messages=[], translation_options={})
        other = workspace_api.Selection(self.item.path, "c" * 32, "https://other.invalid/v1/chat/completions",
                                        self.item.model, self.item.protocol)
        workspace_api._selection.return_value = (other, "dummy-B")
        for target in (self.item, other):
            with self.assertRaises(workspace_api.ApiFailure) as stopped:
                target.post(target.endpoint, payload, 1)
            self.assertEqual("unsent", stopped.exception.disposition)
        send.assert_not_called()
        self.assertFalse(self.ledger.path.exists())

    def test_game_location_fallback_preserves_the_api_position_receipt(self):
        send = self.managed()
        send.return_value.__enter__.return_value.read.return_value = json.dumps({
            "choices": [{"message": {"content": '["这个故事的结局。"]'}}]}).encode()
        table = {self.lines[0]: ""}
        dest = self.work / "ManualTransFile.json"
        translate_direct.translate_mapping(table, dest, engine="mt", contexts={},
            game_locations={self.lines[0]: [dict(kind="message")]})
        pos = Positions(self.work, self.job, self.scope, "Japanese", document=dest.name,
                        source_version=source_version(table))
        self.assertEqual({pos.key(self.lines[0]): "saved"}, pos.items)
        self.assertEqual(1, self.ledger._read()["saved"])
        self.assertEqual(1, send.call_count)

    def test_interrupted_review_has_its_own_reconcilable_selection_without_replacing_the_main_table(self):
        import rm_text_review
        self.work = self.work / self.copy.name
        self.work.mkdir()
        self.game()
        table_path = self.work / "ManualTransFile.json"
        table = json.loads(table_path.read_text(encoding="utf8"))
        table[self.lines[1]] = "另一个结局的手改"
        table_path.write_text(json.dumps(table), encoding="utf8")
        original = table_path.read_bytes()
        send = self.managed()
        send.side_effect = TimeoutError()
        review = rm_text_review.TextReview(self.source, self.copy, self.work)
        with self.assertRaises(workspace_api.ApiFailure):
            review.run_retry(self.lines[:1], engine="mt")
        # A different selection while the earlier POST is still unresolved
        # never reached the provider and must not acquire an unknown position.
        with self.assertRaises(workspace_api.ApiFailure):
            review.run_retry(self.lines[1:], engine="mt")
        self.restart()
        self.assertEqual(1, send.call_count)
        self.assertNotIn(self.lines[1], str(json.loads(send.call_args.args[0].data)))
        before = self.ledger.path.read_bytes()
        self.assertEqual((self.work, self.copy), api_reconcile.discover(self.root, self.source, self.job))
        args = (self.source, self.copy, self.work, self.folder, self.job, self.session, self.scope)
        token, rows = api_reconcile.inspect(*args)
        self.assertEqual(self.lines[:1], [row["source"] for row in rows])
        self.assertTrue(rows[0]["can_release"])
        with self.assertRaisesRegex(ValueError, "批次记录与当前任务或服务不符"):
            api_reconcile.inspect(*args[:-1], "e" * 32)
        api_reconcile.decide(*args, token, rows[0]["id"], "not_accepted")
        self.assertTrue(self.receipt.exists())
        self.assertEqual(before, self.ledger.path.read_bytes())
        self.assertEqual(original, table_path.read_bytes())
        self.assertEqual(1, send.call_count)
