"""Concurrent RPG edits through the actual batch sender, local files and recovery CLI."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import local_qwen
import test_mt_wire as wire
import test_rm_upgrade_relay as relay
import translate_direct


def counts(ledger):
    return tuple(ledger[k] for k in ("sent", "received", "saved", "unknown"))


class EditingReceiver(relay.Receiver):
    def send_response(self, code, message=None):
        # The HTTP request is already recorded. The worker cannot have received
        # the reply yet. No clock, polling or worker-side monkeypatch is needed.
        if len(self.server.receipts) == self.server.edit_at:
            self.server.edit()
        super().send_response(code, message)


@relay.managed_api
class ConcurrentWrite(unittest.TestCase):
    def prepare(self, size):
        self.enterContext(patch.dict(os.environ, RM_UPGRADE_RELAY_EVIDENCE=""))
        self.case = relay.UpgradeRelay("test_version_relay")
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.answers = dict(list(relay.additions().items())[:size])
        self.keys = list(self.answers)
        self.game = game = relay.edition(self.case.root, "island", relay.route(False),
                                        {**relay.OLD, relay.MENU: "查看航线"}, extra=self.answers)
        game.set_translation(relay.SHARED, relay.LOCKED, scope="location", location=0)
        game.set_translation("潮の駅", "手改车站", lock=True)
        self.original = relay.hashes(game.source)
        self.copy = relay.hashes(game.dest)
        self.case.start_receiver(self.answers, hold_table=game.translation_path)
        self.peer = self.case.peer
        batch = json.loads(self.case.env["HANHUA_API_BATCH"])
        self.case.env["HANHUA_API_BATCH"] = json.dumps(dict(batch, limit=8))
        self.pending = self.peer.ledger.with_suffix(".pending")
        self.stamp = self.peer.ledger.with_suffix(".review")

    def review(self, action="inspect", **kwargs):
        request = dict(action=action, pack=str(self.game.dest.parent), kind="game", source=str(self.game.source),
                       ledger_dir=str(self.case.batches), job=relay.JOB, session=relay.SESSION, scope=relay.SCOPE)
        result = self.case.run_tool("api_reconcile.py", request={**request, **kwargs})
        self.assertEqual(0, result.returncode, result.stdout[-260:] + result.stderr[-180:])
        return json.loads(result.stdout)

    def check_receipts(self, expected):
        ledger = relay.read(self.peer.ledger)
        self.assertEqual(8, ledger["limit"])
        self.assertEqual(expected, counts(ledger))
        self.assertEqual(expected[0], len(self.peer.receipts))
        for index, receipt in enumerate(self.peer.receipts):
            self.assertEqual(self.keys[index * 20:(index + 1) * 20], receipt["texts"])
            self.assertEqual((index + 1, index, min(index, 6), 1), counts(receipt["reserved"]))
            self.assertTrue(receipt["selected"])
            self.assertEqual("/v1/chat/completions", receipt["path"])
            payload = json.dumps(receipt["body"], ensure_ascii=False)
            for private in (relay.BEFORE, relay.RAIL, "手改车站", "改走三号码头。", self.peer.other_secret):
                self.assertNotIn(private, payload)
        self.assertEqual(self.original, relay.hashes(self.game.source))
        self.assertEqual("手改车站", relay.read(self.game.translation_path)["潮の駅"])
        self.assertIn("潮の駅", relay.read(self.game.review_path)["global_locks"])

    def restore(self, expected):
        before = self.peer.ledger.read_bytes()
        view = self.review()
        offer = view["recovery"]
        by_id = {row["id"]: row["source"] for row in view["rows"]}
        self.assertEqual({key: self.answers[key] for key in expected},
                         {by_id[e["id"]]: e["text"] for e in offer["entries"]})
        self.assertTrue(self.review("restore_reply", token=view["token"], item=offer["revision"])["done"])
        self.assertEqual(before, self.peer.ledger.read_bytes())
        self.assertFalse(self.pending.exists())

    def recover_seventh(self):
        self.prepare(160)
        try:
            failure = self.case.translate(self.game, "seventh", 1)
        finally:
            if self.peer.reader:
                self.peer.reader.close()
        self.assertIn("占用", failure[-1]["message"])
        self.assertIn("暂存", failure[-1]["message"])
        self.assertIn("「核对 API 内容」", failure[-1]["message"])
        self.check_receipts((7, 7, 6, 0))
        self.assertEqual(self.copy, relay.hashes(self.game.dest))
        self.assertFalse(self.stamp.exists())
        self.restore(self.keys[120:140])
        self.check_receipts((7, 7, 6, 0))
        self.assertEqual(20, relay.read(self.stamp)["manual_items"])
        self.assertTrue(self.review("verify_review")["reviewed"])
        table = relay.read(self.game.translation_path)
        self.assertEqual([self.answers[s] for s in self.keys[:140]] + [""] * 20, [table[s] for s in self.keys])

    def test_unchanged_resume_sends_only_the_eighth_and_keeps_both_branches(self):
        self.recover_seventh()
        self.assertEqual("writeback_complete", self.case.translate(self.game, "resume", 0)[-1]["outcome"])
        self.check_receipts((8, 8, 7, 0))
        self.assertFalse(self.pending.exists())
        self.assertEqual(20, relay.read(self.stamp)["manual_items"])
        saved = relay.reopen(self.game)
        self.assertEqual(self.answers, {s: saved.translations[s] for s in self.answers})
        self.assertEqual([relay.LOCKED, relay.OLD_BASE],
                         [r["translation"] for r in saved.rows() if r["source"] == relay.SHARED])

    def conflict(self, index, edit, expected):
        self.recover_seventh()
        game = self.game
        changed = self.keys[index]

        def before_reply():
            edit(changed)
            self.edited = game.translation_path.read_bytes(), game.review_path.read_bytes()

        self.peer.edit_at, self.peer.edit = 8, before_reply
        self.peer.RequestHandlerClass = EditingReceiver
        self.peer.phase = "eighth"
        result = self.case.run_tool("one_click_rm.py", "--output-root", game.dest.parent,
                                    "--progress-jsonl", game.source)
        self.assertEqual(expected, relay.read(game.translation_path)[changed])
        self.assertEqual(self.edited, (game.translation_path.read_bytes(), game.review_path.read_bytes()))
        self.assertEqual(1, result.returncode)
        last = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")][-1]
        self.assertEqual(("error", "translate"), (last["type"], last["phase"]))
        self.assertIn("变化", last["message"])
        self.assertIn("暂存", last["message"])
        self.check_receipts((8, 8, 6, 0))
        self.assertEqual(self.copy, relay.hashes(game.dest))
        self.assertTrue(self.pending.is_file())
        journal = relay.read(next(game.work.glob(".api-positions-*.json")))
        self.assertEqual([20, 20], [len(g["entries"]) for g in journal["groups"]])
        self.assertEqual(20, len(journal["decisions"]))
        self.assertFalse(self.review("verify_review")["reviewed"])
        pending = self.pending.read_bytes()
        self.case.translate(game, "reopen", 1)
        self.assertEqual(pending, self.pending.read_bytes())
        self.check_receipts((8, 8, 6, 0))
        self.restore([s for s in self.keys[140:] if s != changed])
        view = self.review()
        remaining, = [r for r in view["rows"] if r.get("received_unsaved")]
        self.assertEqual(changed, remaining["source"])
        self.assertTrue(remaining["can_keep"])
        self.assertTrue(self.review("keep_manual", token=view["token"], item=remaining["id"])["done"])
        self.assertTrue(self.review("verify_review")["reviewed"])
        self.assertEqual(40, relay.read(self.stamp)["manual_items"])
        table = relay.read(game.translation_path)
        self.assertEqual({**self.answers, changed: expected}, {s: table[s] for s in self.answers})
        self.check_receipts((8, 8, 6, 0))
        self.assertEqual(self.copy, relay.hashes(game.dest))

    def test_edit_to_recovered_seventh_survives_eighth_reply(self):
        manual = "改走三号码头。"
        self.conflict(120, lambda key: relay.reopen(self.game).set_translation(key, manual, lock=True), manual)
        self.assertIn(self.keys[120], relay.reopen(self.game).state["global_locks"])

    def test_table_only_edit_to_current_batch_is_excluded_from_recovery(self):
        manual = "末班船明天出发。"

        def edit(key):
            path = self.game.translation_path
            relay.put(path, {**relay.read(path), key: manual})

        self.conflict(140, edit, manual)

    def test_lock_only_edit_keeps_the_selected_original(self):
        self.conflict(159, lambda key: relay.reopen(self.game).keep(key), "")
        self.assertIn(self.keys[159], relay.reopen(self.game).state["kept"])

    def test_per_location_lock_survives_without_a_global_translation(self):
        manual = "今天改从东岸上船。"
        self.conflict(150, lambda key: relay.reopen(self.game).set_translation(
            key, manual, scope="location", location=0, lock=True), "")
        row, = [r for r in relay.reopen(self.game).rows() if r["source"] == self.keys[150]]
        self.assertEqual(manual, row["translation"])
        self.assertTrue(row["locked"])

    def test_one_line_conflict_does_not_repost_even_with_seven_calls_left(self):
        self.prepare(1)
        self.case.env["LOCALAI_REVIEW_LANGUAGE"] = "en"
        manual = "改在桥头集合。"
        self.peer.edit_at = 1
        self.peer.edit = lambda: relay.reopen(self.game).set_translation(relay.BEFORE, manual)
        self.peer.RequestHandlerClass = EditingReceiver
        failure = self.case.translate(self.game, "single", 1)
        self.assertIn("encrypted locally", failure[-1]["message"])
        self.assertIn("Open Review API entries.", failure[-1]["message"])
        self.assertEqual(manual, relay.read(self.game.translation_path)[relay.BEFORE])
        self.assertEqual("", relay.read(self.game.translation_path)[self.keys[0]])
        self.check_receipts((1, 1, 0, 0))
        pending = self.pending.read_bytes()
        for text in (*self.keys, *self.answers.values(), manual, self.peer.secret):
            self.assertNotIn(text.encode(), pending)
        self.case.translate(self.game, "still-held", 1)
        self.check_receipts((1, 1, 0, 0))
        self.assertEqual(pending, self.pending.read_bytes())
        self.assertEqual(self.copy, relay.hashes(self.game.dest))
        self.restore(self.keys)
        self.assertTrue(self.review("verify_review")["reviewed"])
        self.assertEqual(1, relay.read(self.stamp)["manual_items"])
        self.assertEqual("writeback_complete", self.case.translate(self.game, "apply", 0)[-1]["outcome"])
        saved = relay.reopen(self.game)
        self.assertEqual(manual, saved.translations[relay.BEFORE])
        self.assertEqual(self.answers[self.keys[0]], saved.translations[self.keys[0]])
        self.check_receipts((1, 1, 0, 0))

    def test_no_valid_reply_does_not_claim_a_recovery_file_or_repost(self):
        self.prepare(1)
        self.peer.answers = {self.keys[0]: ""}
        self.peer.edit_at = 1
        self.peer.edit = lambda: relay.reopen(self.game).keep(relay.BEFORE)
        self.peer.RequestHandlerClass = EditingReceiver
        failure = self.case.translate(self.game, "empty", 1)
        self.assertIn("API 已返回，译表未写入", failure[-1]["message"])
        self.assertNotIn("已在本机加密暂存", failure[-1]["message"])
        self.assertFalse(self.pending.exists())
        self.check_receipts((1, 1, 0, 0))
        self.case.translate(self.game, "held-empty", 1)
        self.check_receipts((1, 1, 0, 0))
        unresolved, = [r for r in self.review()["rows"] if r.get("received_unsaved")]
        self.assertEqual(self.keys[0], unresolved["source"])
        self.assertFalse(unresolved["can_release"])


class LocalReceiver(wire.ChatReceiver):
    def do_GET(self):
        self.send_response(200 if self.path == "/health" else 404)
        self.end_headers()

    def send_response(self, code, message=None):
        if self.command == "POST":
            self.server.edit()
        super().send_response(code, message)


class Standalone(unittest.TestCase):
    def setUp(self):
        wire.TermDelivery.setUp(self)
        self.server.RequestHandlerClass = LocalReceiver
        self.enterContext(patch.object(local_qwen, "LOCAL_CHAT", self.url))
        self.enterContext(patch.object(local_qwen, "LOCAL_PORT", self.server.server_port))
        self.enterContext(patch.dict(os.environ, HANHUA_LOCAL_MODEL="local-json", HANHUA_FILL_CHUNK="1"))
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "ManualTransFile.json"

    def test_local_same_size_same_time_edit_stops_before_next_request(self):
        data = {"前の話。": "原译", "灯台へ行く。": "", "島に戻る。": ""}
        relay.put(self.path, data)
        before = self.path.stat()

        def edit():
            if len(self.bodies) == 1:
                relay.put(self.path, {**data, "前の話。": "手改"})
                os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))

        self.server.edit = edit
        original = data.copy()
        with self.assertRaises(RuntimeError):
            translate_direct.translate_mapping(data, self.path, engine="local")
        self.assertEqual(original, data)
        self.assertEqual({**data, "前の話。": "手改"}, relay.read(self.path))
        self.assertEqual(1, len(self.bodies))
        self.assertFalse((self.path.parent / "translation-quality.json").exists())

    def test_legacy_mt_preserves_an_edit_without_a_managed_session(self):
        key = "灯台へ行く。"
        relay.put(self.path, {key: ""})
        cfg = self.path.with_name("synthetic.json")
        relay.put(cfg, dict(baseUrl=self.url, apiKey="loopback-only", model="qwen-mt-plus"))
        self.server.edit = lambda: relay.put(self.path, {key: "明天去灯塔。"})
        with patch.dict(os.environ, HANHUA_CLOUD_CONFIG=str(cfg)):
            os.environ.pop("HANHUA_API_BATCH", None)
            os.environ.pop("HANHUA_API_SCOPE", None)
            with self.assertRaises(RuntimeError):
                translate_direct.translate_mapping({key: ""}, self.path, engine="mt")
        self.assertEqual({key: "明天去灯塔。"}, relay.read(self.path))
        self.assertEqual(1, len(self.bodies))
        self.assertEqual([key], json.loads(self.bodies[0]["messages"][0]["content"]))
        self.assertEqual({self.path, cfg}, set(self.path.parent.iterdir()))

    def test_local_new_file_then_next_checkpoint(self):
        self.server.edit = lambda: None
        data = {"前の話。": "手改", "灯台へ行く。": "", "灯台に向かう。": ""}
        result = translate_direct.translate_mapping(data, self.path, engine="local")
        self.assertEqual({"前の話。": "手改", "灯台へ行く。": "去灯塔。", "灯台に向かう。": "去灯塔。"}, result)
        self.assertEqual(result, relay.read(self.path))
        self.assertEqual(2, len(self.bodies))

    def test_edit_between_checkpoints_is_not_adopted_as_the_next_base(self):
        self.server.edit = lambda: None
        data = {"灯台へ行く。": "", "島に戻る。": ""}
        edited = {"灯台へ行く。": "查看灯塔。", "島に戻る。": ""}

        def edit_on_progress(*args, **fields):
            if fields["done"] == 1:
                relay.put(self.path, edited)

        with patch.object(local_qwen, "emit", side_effect=edit_on_progress), self.assertRaises(RuntimeError):
            translate_direct.translate_mapping(data, self.path, engine="local")
        self.assertEqual(edited, relay.read(self.path))
        self.assertEqual(1, len(self.bodies))

    def test_stale_rpg_input_stops_before_the_first_post(self):
        self.server.edit = lambda: None
        data = {"灯台へ行く。": ""}
        relay.put(self.path, {"灯台へ行く。": "手改。"})
        relay.put(self.path.with_name("locations.json"), {"locations": {}})
        with self.assertRaises(RuntimeError):
            translate_direct.translate_mapping(data, self.path, engine="local", game_locations={})
        self.assertEqual({"灯台へ行く。": "手改。"}, relay.read(self.path))
        self.assertEqual([], self.bodies)

    def test_new_review_file_after_temp_flush_stops_replace_and_cleans_up(self):
        self.server.edit = lambda: None
        data = {"灯台へ行く。": ""}
        relay.put(self.path, data)
        before = self.path.read_bytes()
        review = self.path.with_name("正文复核.json")
        fsync = os.fsync

        def review_during_save(fd):
            fsync(fd)
            relay.put(review, {"kept": list(data)})

        with patch.object(os, "fsync", side_effect=review_during_save), self.assertRaises(RuntimeError):
            translate_direct.translate_mapping(data, self.path, engine="local")
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual({"kept": list(data)}, relay.read(review))
        self.assertEqual({self.path, review}, set(self.path.parent.iterdir()))
        self.assertEqual(1, len(self.bodies))

    def test_interrupted_paired_edit_is_left_for_its_own_recovery(self):
        from rm_version_bridge import PENDING
        marker = self.path.with_name(PENDING)
        self.server.edit = lambda: marker.write_bytes(b"{}")
        data = {"灯台へ行く。": ""}
        relay.put(self.path, data)
        before = self.path.read_bytes()
        with self.assertRaises(RuntimeError):
            translate_direct.translate_mapping(data.copy(), self.path, engine="local")
        with self.assertRaises(RuntimeError):
            translate_direct.translate_mapping(data.copy(), self.path, engine="local")
        self.assertEqual(1, len(self.bodies))
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(b"{}", marker.read_bytes())

    def test_existing_explicit_export_still_accepts_a_different_input_table(self):
        self.server.edit = lambda: None
        src = self.path.with_name("sample.json")
        relay.put(src, {"灯台へ行く。": ""})
        relay.put(self.path, {"別の表": "另一张表"})
        before = src.read_bytes()
        with patch("sys.argv", ["translate_direct.py", "--local", str(src), str(self.path)]):
            self.assertEqual(0, translate_direct.main())
        self.assertEqual(before, src.read_bytes())
        self.assertEqual({"灯台へ行く。": "去灯塔。"}, relay.read(self.path))
        self.assertEqual(1, len(self.bodies))

    def test_late_speaker_repair_cannot_replace_a_newer_manual_line(self):
        # The last post-processing pass can still write after the last batch.
        a, b, c = ("エリカ\n「" + s + "」" for s in ("明日もね！", "今日も来たよ！", "久しぶり！"))
        replies = {a: "エリカ\n「明天也要来啊！」", b: "绘里香\n「今天也来啦！」", c: "绘里香\n「好久不见！」"}
        data = dict.fromkeys(replies, "")
        loc = {s: [dict(kind="message", file="CommonEvents.json", owner="common:3", index=i*3)]
               for i, s in enumerate(replies)}
        manual = "手改名字\n「明天见！」"

        def edit_at_last_progress(*args, **fields):
            if fields["done"] == fields["total"]:
                relay.put(self.path, {**relay.read(self.path), a: manual})

        with patch.dict(os.environ, HANHUA_LOCAL_MODEL="sakura-galtransl"), \
                patch.object(local_qwen, "translate_chat", side_effect=lambda *a, **kw: [replies[k] for k in a[3]]), \
                patch.object(local_qwen, "emit", side_effect=edit_at_last_progress), self.assertRaises(RuntimeError):
            translate_direct.translate_mapping(data, self.path, engine="local", game_locations=loc,
                defer_control_errors=True, contexts={s: {"location": p[0]} for s, p in loc.items()})
        self.assertEqual({**replies, a: manual}, relay.read(self.path))
        self.assertEqual({**replies, a: ""}, data)
