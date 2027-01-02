import json
from pathlib import Path
import tempfile
import unittest
import shutil
import subprocess
import sys

import api_reconcile
import rm_embed
import rm_text_review
from workspace_api_ledger import BatchLedger, LedgerFailure
from workspace_api_positions import Positions, source_version


class ReconcileTests(unittest.TestCase):
    def test_group_marker_excludes_received_and_ambiguous_entries(self):
        safe = dict(can_manual=True, status="unknown", translation="", location={"file": "Map001.json"}, reason="")
        self.assertTrue(api_reconcile.manual_group_candidate(safe))
        for change in (dict(received_unsaved=True), dict(manual_saved=True), dict(location_values=["", ""]),
                       dict(location=[]), dict(can_manual=False), dict(status="saved"), dict(reason="changed"),
                       dict(translation="原文")):
            self.assertFalse(api_reconcile.manual_group_candidate({**safe, **change}), change)

    def test_cli_marks_only_safe_group_candidates(self):
        pack = self.root / "pack"
        shutil.copytree(self.dest, pack / "copy")
        shutil.copytree(self.work, pack / "work/copy")
        request = dict(action="inspect", pack=str(pack), source=str(self.source), ledger_dir=str(self.ledger_dir),
                       job=self.job, session=self.session, scope=self.scope, kind="game")
        def inspect():
            reply = subprocess.run([sys.executable, "-B", "-X", "utf8", str(Path(api_reconcile.__file__))],
                                   input=json.dumps(request), text=True, encoding="utf8", capture_output=True, check=True)
            return json.loads(reply.stdout)["rows"]
        rows = inspect()
        row = next(row for row in rows if row["source"] == "こんにちは")
        self.assertTrue(row.get("manual_group_candidate"), row)
        table_path = pack / "work/copy/ManualTransFile.json"
        table = json.loads(table_path.read_text(encoding="utf8"))
        table["こんにちは"] = "已有手改"
        table_path.write_text(json.dumps(table, ensure_ascii=False), encoding="utf8")
        protected = next(row for row in inspect() if row["source"] == "こんにちは")
        self.assertFalse(protected.get("manual_group_candidate"), protected)
        self.assertFalse(protected["can_manual"])

    def test_two_unique_entries_recheck_revision_before_each_save(self):
        game = self.source / "data/Map001.json"
        data = json.loads(game.read_text(encoding="utf8"))
        commands = data["events"][1]["pages"][0]["list"]
        commands.extend([{"code": 101, "indent": 0, "parameters": ["", 0, 0, 2, "B"]},
                         {"code": 401, "indent": 0, "parameters": ["さようなら"]}])
        game.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
        (self.dest / "data/Map001.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
        items, locations = rm_embed.extract_game(self.source / "data")
        (self.work / "ManualTransFile.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf8")
        (self.work / "locations.json").write_text(json.dumps({"locations": locations}, ensure_ascii=False), encoding="utf8")
        for path in self.work.glob(".api-positions-*.json"):
            path.unlink()
        pos = Positions(self.work, self.job, self.scope, "Japanese", document="ManualTransFile.json",
                        source_version=source_version(items.keys()))
        pos.change(["こんにちは", "さようなら"], "unknown")
        token, rows = api_reconcile.inspect(*self.args)
        first = next(row for row in rows if row["source"] == "こんにちは")
        second = next(row for row in rows if row["source"] == "さようなら")
        api_reconcile.decide(*self.args, token, first["id"], "manual", translation="你好")
        with self.assertRaises(ValueError):
            api_reconcile.decide(*self.args, token, second["id"], "manual", translation="再见")
        updated, rows = api_reconcile.inspect(*self.args)
        remaining = next(row for row in rows if row["id"] == second["id"])
        self.assertTrue(remaining["can_manual"], remaining)
        self.assertEqual(second, remaining)
        api_reconcile.decide(*self.args, updated, second["id"], "manual", translation="再见")
        table = json.loads((self.work / "ManualTransFile.json").read_text(encoding="utf8"))
        self.assertEqual(("你好", "再见"), (table["こんにちは"], table["さようなら"]))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source, self.dest, self.work = self.root / "source", self.root / "copy", self.root / "work"
        for game in (self.source, self.dest):
            (game / "data").mkdir(parents=True)
            (game / "data/System.json").write_text('{"gameTitle":"sample"}', encoding="utf8")
            map_data = {"events":[None,{"id":1,"name":"", "pages":[{"list":[
                {"code":101,"indent":0,"parameters":["",0,0,2,"A"]},
                {"code":401,"indent":0,"parameters":["こんにちは"]}]}]}]}
            (game / "data/Map001.json").write_text(json.dumps(map_data, ensure_ascii=False), encoding="utf8")
        self.work.mkdir()
        (self.work / "source.txt").write_text(str(self.source), encoding="utf8")
        items, locations = rm_embed.extract_game(self.source / "data")
        self.assertIn("こんにちは", items)
        (self.work / "ManualTransFile.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf8")
        (self.work / "locations.json").write_text(json.dumps({"locations": locations}, ensure_ascii=False), encoding="utf8")
        self.job, self.session, self.scope = "a" * 12, "b" * 12, "c" * 32
        self.ledger_dir = self.root / "hanhua-api-batches"
        ledger = BatchLedger(self.ledger_dir, self.job, self.session, self.scope, 10)
        ledger.reserve()
        pos = Positions(self.work, self.job, self.scope, "Japanese", document="ManualTransFile.json",
                        source_version=source_version(items.keys()))
        pos.change(["こんにちは"], "unknown")
        self.args = (self.source, self.dest, self.work, self.ledger_dir, self.job, self.session, self.scope)

    def test_retry_choice_checks_destination_even_when_label_did_not_move(self):
        from translation_memory import fingerprint
        text = "船に乗る"
        commands = [{"code": code, "indent": depth, "parameters": args} for code, depth, args in (
            (102, 0, [[text], -1, 0, 2, 0]), (402, 0, [0, text]), (201, 1, [0, 11, 4, 6, 2, 0]),
            (0, 1, []), (404, 0, []), (0, 0, []))]
        game = {"events": [None, {"id": 1, "pages": [{"list": commands}]}]}
        path = self.source / "data/Map001.json"
        path.write_text(json.dumps(game), "utf8")
        table, raw = rm_embed.extract_game(path.parent)
        table[text] = "乘船"
        (self.work / "ManualTransFile.json").write_text(json.dumps(table), "utf8")
        (self.work / "locations.json").write_text(json.dumps({"locations": raw}), "utf8")
        review = rm_text_review.load(self.source, self.dest, self.work)
        self.assertNotIn("branch", raw[text][0])
        self.assertIn("branch", review.locations[text][0])
        job = "f" * 12
        args = (*self.args[:4], job, self.session, self.scope)
        BatchLedger(self.ledger_dir, job, self.session, self.scope, 10).reserve()
        stage = self.work / "重译检查"
        stage.mkdir()
        positions = Positions(stage, job, self.scope, "Japanese", document=rm_text_review._RETRY_RESULTS,
                              source_version=source_version(table))
        positions.change([text], "unknown", evidence={text: fingerprint(review.locations[text])})
        token, (item,) = api_reconcile.inspect(*args)
        self.assertTrue(item["can_keep"])
        self.assertFalse(item["can_release"])
        commands[2]["parameters"][1] = 19
        path.write_text(json.dumps(game), "utf8")
        with self.assertRaises(ValueError):
            api_reconcile.decide(*args, token, item["id"], "keep_manual")
        _, (moved,) = api_reconcile.inspect(*args)
        self.assertFalse(moved["can_keep"] or moved["can_release"] or moved["can_manual"])

    def test_restored_session_can_inspect_but_another_session_cannot(self):
        path = self.ledger_dir / (self.job + ".json")
        ledger = json.loads(path.read_text(encoding="utf-8"))
        ledger["session_id"] = self.job + "-restored-1"
        path.write_text(json.dumps(ledger), encoding="utf-8")
        args = (*self.args[:5], ledger["session_id"], self.scope)
        _, rows = api_reconcile.inspect(*args)
        self.assertTrue(any(row["can_release"] for row in rows))
        with self.assertRaises(ValueError):
            api_reconcile.inspect(*self.args)

    def test_explicit_release_only_selected_preserves_audit_and_count(self):
        token, rows = api_reconcile.inspect(*self.args)
        row, = [r for r in rows if r["source"] == "こんにちは"]
        self.assertTrue(row["can_release"])
        self.assertEqual("Map001.json", row["file"])
        api_reconcile.decide(*self.args, token, row["id"], "not_accepted")
        ledger = json.loads((self.ledger_dir / (self.job + ".json")).read_text())
        self.assertEqual((1, 1), (ledger["sent"], ledger["unknown"]))
        record = json.loads(next(self.work.glob(".api-positions-*.json")).read_text())
        self.assertEqual("released", record["items"][row["id"]])
        self.assertEqual("not_accepted", record["decisions"][-1]["action"])

    def test_product_cli_receives_and_saves_one_explicit_decision(self):
        pack = self.root / "pack"
        shutil.copytree(self.dest, pack / "copy")
        work = pack / "work/copy"
        shutil.copytree(self.work, work)
        request = dict(action="inspect", pack=str(pack), source=str(self.source), ledger_dir=str(self.ledger_dir),
                       job=self.job, session=self.session, scope=self.scope, kind="game")
        def run(value):
            return subprocess.run([sys.executable, "-B", "-X", "utf8", str(Path(api_reconcile.__file__))],
                                  input=json.dumps(value, ensure_ascii=False), text=True, encoding="utf8",
                                  capture_output=True, check=True)
        payload = json.loads(run(request).stdout)
        row, = [r for r in payload["rows"] if r["source"] == "こんにちは"]
        self.assertTrue(row["can_release"])
        request.update(action="not_accepted", token=payload["token"], item=row["id"])
        self.assertTrue(json.loads(run(request).stdout)["done"])
        record = json.loads(next(work.glob(".api-positions-*.json")).read_text())
        self.assertEqual("not_accepted", record["decisions"][-1]["action"])

    def test_edited_or_locked_and_stale_inputs_block_release(self):
        token, rows = api_reconcile.inspect(*self.args)
        row, = [r for r in rows if r["source"] == "こんにちは"]
        table = self.work / "ManualTransFile.json"
        data = json.loads(table.read_text(encoding="utf8"))
        data["こんにちは"] = "手改"
        table.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "变化"):
            api_reconcile.decide(*self.args, token, row["id"], "not_accepted")
        token, rows = api_reconcile.inspect(*self.args)
        row, = [r for r in rows if r["source"] == "こんにちは"]
        self.assertFalse(row["can_release"])
        self.assertTrue(row["can_keep"])
        api_reconcile.decide(*self.args, token, row["id"], "keep_manual")
        self.assertEqual("手改", json.loads(table.read_text(encoding="utf8"))["こんにちは"])

    def test_rpg_manual_saves_and_locks_without_sending_or_applying_a_partial_game(self):
        token, rows = api_reconcile.inspect(*self.args)
        row, = [r for r in rows if r["source"] == "こんにちは"]
        self.assertTrue(row.get("can_manual"))
        paths = [self.ledger_dir / (self.job + ".json"), self.source / "data/Map001.json",
                 self.dest / "data/Map001.json", self.work / "locations.json"]
        before = [p.read_bytes() for p in paths]
        for invalid in ("", "   ", r"你好\V[3]"):
            with self.assertRaises(ValueError):
                api_reconcile.decide(*self.args, token, row["id"], "manual", translation=invalid)
            self.assertEqual((token, rows), api_reconcile.inspect(*self.args))
        api_reconcile.decide(*self.args, token, row["id"], "manual", translation="你好，船长！")
        state = rm_text_review.load(self.source, self.dest, self.work)
        self.assertEqual("你好，船长！", state.translations["こんにちは"])
        self.assertIn("こんにちは", state.state["global_locks"])
        newer, now = api_reconcile.inspect(*self.args)
        saved, = [r for r in now if r["id"] == row["id"]]
        self.assertEqual("saved", saved["status"])
        self.assertFalse(saved["can_manual"] or saved["can_release"] or saved["can_keep"])
        for stamp in (token, newer):
            with self.assertRaises(ValueError):
                api_reconcile.decide(*self.args, stamp, row["id"], "manual", translation="不能覆盖")
        self.assertEqual(before, [p.read_bytes() for p in paths])
        self.assertEqual("你好，船长！", rm_text_review.load(self.source, self.dest, self.work).translations["こんにちは"])

    def test_running_worker_blocks_review_change(self):
        token, rows = api_reconcile.inspect(*self.args)
        row, = [r for r in rows if r["source"] == "こんにちは"]
        worker = BatchLedger(self.ledger_dir, self.job, self.session, self.scope, 10)
        worker.acquire_run()
        try:
            with self.assertRaises(LedgerFailure):
                api_reconcile.decide(*self.args, token, row["id"], "not_accepted")
        finally:
            worker.close()

    def add_second_speaker(self):
        map_path = self.source / "data/Map001.json"
        data = json.loads(map_path.read_text(encoding="utf8"))
        page = data["events"][1]["pages"][0]["list"]
        page.extend([{"code":101,"indent":0,"parameters":["",0,0,2,"B"]},
                     {"code":401,"indent":0,"parameters":["こんにちは"]}])
        map_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
        _, locations = rm_embed.extract_game(self.source / "data")
        (self.work / "locations.json").write_text(json.dumps({"locations":locations}, ensure_ascii=False), encoding="utf8")

    def test_two_speakers_same_text_cannot_be_released(self):
        self.add_second_speaker()
        token, rows = api_reconcile.inspect(*self.args)
        row, = [r for r in rows if r["source"] == "こんにちは"]
        self.assertEqual(2, len(row["location"]))
        self.assertFalse(row["can_manual"])
        with self.assertRaises(ValueError):
            api_reconcile.decide(*self.args, token, row["id"], "manual", translation="不能一并替换两个说话人")
        self.assertFalse(row["can_release"])
        with self.assertRaises(ValueError):
            api_reconcile.decide(*self.args, token, row["id"], "not_accepted")

    def test_first_lost_batch_allows_verified_locations_one_at_a_time(self):
        self.add_second_speaker()
        text = "こんにちは"
        job = "e" * 12
        batch = BatchLedger(self.ledger_dir, job, self.session, self.scope, 10)
        args = (*self.args[:4], job, self.session, self.scope)
        table = self.work / "ManualTransFile.json"
        pos = Positions(self.work, job, self.scope, "Japanese", document=table.name,
                        source_version=source_version(json.loads(table.read_bytes())))
        batch.acquire_run()
        try:
            pos.bind_worker(batch, batch._read())
            pos.change([text], "unknown")
            batch.reserve(positions_checked=True)
        finally:
            batch.close()
        before = batch.path.read_bytes()
        stamp = batch.path.with_suffix(".review")
        self.assertFalse((self.work / "正文复核.json").exists())

        def current():
            token, rows = api_reconcile.inspect(*args)
            row, = [r for r in rows if r["source"] == text]
            return token, row

        for i, value in enumerate(("船长早。", "列车长好。")):
            token, row = current()
            self.assertFalse(row["can_release"] or row["can_keep"] or row.get("received_unsaved"))
            self.assertTrue(row["can_manual"])
            self.assertEqual(i, row["manual_target"])
            if i == 1:
                path = self.source / "data/Map001.json"
                original = path.read_bytes()
                moved = json.loads(original)
                moved["events"][1]["pages"][0]["list"][-2]["parameters"][-1] = "C"
                path.write_text(json.dumps(moved), encoding="utf8")
                self.assertFalse(current()[1]["can_manual"])
                with self.assertRaises(ValueError):
                    api_reconcile.decide(*args, token, row["id"], "manual", translation="第三个人")
                path.write_bytes(original)
                token, row = current()
            with self.assertRaises(ValueError):
                api_reconcile.decide(*args, token, row["id"], "not_accepted")
            api_reconcile.decide(*args, token, row["id"], "manual", translation=value)
            with self.assertRaises(ValueError):
                api_reconcile.decide(*args, token, row["id"], "manual", translation="另一个人")
            self.assertEqual(i == 1, stamp.exists())
            self.assertEqual(i, len(json.loads(pos.path.read_bytes()).get("decisions", [])))
            if i == 0:
                self.assertEqual([value, ""], current()[1]["location_values"])
        self.assertEqual(["船长早。", "列车长好。"], current()[1]["location_values"])
        self.assertEqual("", json.loads(table.read_bytes())[text])
        self.assertEqual(before, batch.path.read_bytes())
        self.assertEqual(1, json.loads(stamp.read_bytes())["unknown"])

    def test_legacy_global_lock_cannot_settle_two_unidentified_occurrences(self):
        self.add_second_speaker()
        path, = self.work.glob(".api-positions-*.json")
        legacy = json.loads(path.read_bytes())
        del legacy["groups"]
        path.write_text(json.dumps(legacy), encoding="utf8")
        state = rm_text_review.load(self.source, self.dest, self.work)
        state.set_translation("こんにちは", "到家了。", lock=True)
        ledger = self.ledger_dir / (self.job + ".json")
        original = ledger.read_bytes(), path.read_bytes()
        token, rows = api_reconcile.inspect(*self.args)
        row, = [r for r in rows if r["source"] == "こんにちは"]
        self.assertFalse(row["can_keep"] or row["can_release"] or row["can_manual"])
        with self.assertRaises(ValueError):
            api_reconcile.decide(*self.args, token, row["id"], "keep_manual")
        self.assertFalse(ledger.with_suffix(".review").exists())
        self.assertEqual(original, (ledger.read_bytes(), path.read_bytes()))

    def test_lost_reply_keeps_both_speakers_only_after_separate_review(self):
        self.add_second_speaker()
        ledger = self.ledger_dir / (self.job + ".json")
        before = ledger.read_bytes()
        state = rm_text_review.load(self.source, self.dest, self.work)
        state.set_translation("こんにちは", "船长好！", scope="location", location=0)
        old, rows = api_reconcile.inspect(*self.args)
        first, = [r for r in rows if r["source"] == "こんにちは"]
        self.assertFalse(first["can_release"] or first["can_manual"] or first["can_keep"])
        with self.assertRaises(ValueError):
            api_reconcile.decide(*self.args, old, first["id"], "keep_manual")
        state.keep_here("こんにちは", location=1)
        with self.assertRaisesRegex(ValueError, "变化"):
            api_reconcile.decide(*self.args, old, first["id"], "keep_manual")
        token, rows = api_reconcile.inspect(*self.args)
        row, = [r for r in rows if r["id"] == first["id"]]
        self.assertTrue(row["can_keep"])
        self.assertFalse(row["can_release"] or row["can_manual"] or row.get("received_unsaved"))
        self.assertEqual(["船长好！", "こんにちは"], row["location_values"])
        api_reconcile.decide(*self.args, token, row["id"], "keep_manual")
        self.assertEqual(before, ledger.read_bytes())
        self.assertEqual(1, json.loads(ledger.with_suffix(".review").read_bytes())["unknown"])
        fresh = rm_text_review.load(self.source, self.dest, self.work)
        self.assertEqual("", fresh.translations["こんにちは"])
        self.assertEqual(["船长好！", "こんにちは"],
                         [r["translation"] for r in fresh.rows() if r["source"] == "こんにちは"])

    def test_lost_reply_shows_the_current_location_edit_for_confirmation(self):
        state = rm_text_review.load(self.source, self.dest, self.work)
        state.set_translation("こんにちは", "等你很久了。", scope="location")
        token, rows = api_reconcile.inspect(*self.args)
        row, = [r for r in rows if r["source"] == "こんにちは"]
        self.assertEqual("等你很久了。", row["translation"])
        self.assertTrue(row["can_keep"])
        api_reconcile.decide(*self.args, token, row["id"], "keep_manual")

    def test_lost_reply_cannot_certify_a_table_edit_with_different_controls(self):
        table = self.work / "ManualTransFile.json"
        data = json.loads(table.read_text(encoding="utf8"))
        data["こんにちは"] = r"你好，\N[3]。"
        table.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "控制码"):
            rm_text_review.load(self.source, self.dest, self.work).apply()
        token, rows = api_reconcile.inspect(*self.args)
        row, = [r for r in rows if r["source"] == "こんにちは"]
        self.assertFalse(row["can_keep"] or row["can_release"] or row["can_manual"])
        with self.assertRaises(ValueError):
            api_reconcile.decide(*self.args, token, row["id"], "keep_manual")
        self.assertEqual(data, json.loads(table.read_text(encoding="utf8")))

    def test_independent_retry_never_confirms_an_unwritable_main_table_edit(self):
        job = "f" * 12
        batch = BatchLedger(self.ledger_dir, job, self.session, self.scope, 10)
        args = (*self.args[:4], job, self.session, self.scope)
        table = self.work / "ManualTransFile.json"
        data = json.loads(table.read_bytes())
        pos = Positions(self.work / "重译检查", job, self.scope, "Japanese",
                        document=rm_text_review._RETRY_RESULTS, source_version=source_version(data))
        pos.change(["こんにちは"], "unknown")
        batch.reserve()
        original = pos.path.read_bytes(), batch.path.read_bytes()
        data["こんにちは"] = r"换一个说话人\N[3]"
        table.write_text(json.dumps(data), encoding="utf8")
        token, rows = api_reconcile.inspect(*args)
        row, = rows
        self.assertFalse(row["can_keep"] or row["can_release"] or row["can_manual"])
        with self.assertRaises(ValueError):
            api_reconcile.decide(*args, token, row["id"], "keep_manual")
        self.assertFalse(batch.path.with_suffix(".review").exists())
        self.assertEqual(original, (pos.path.read_bytes(), batch.path.read_bytes()))
        data["こんにちは"] = "很久不见。"
        table.write_text(json.dumps(data), encoding="utf8")
        token, rows = api_reconcile.inspect(*args)
        row, = rows
        self.assertTrue(row["can_keep"])
        self.assertFalse(row["can_manual"])
        api_reconcile.decide(*args, token, row["id"], "keep_manual")
        self.assertTrue(batch.path.with_suffix(".review").exists())
        self.assertEqual(batch.path.read_bytes(), original[1])

    def test_wrong_service_cannot_release(self):
        args = (*self.args[:-1], "d" * 32)
        before = {p:p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        with self.assertRaisesRegex((RuntimeError, ValueError), "服务|连接|记录"):
            api_reconcile.inspect(*args)
        self.assertEqual(before, {p:p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_global_lock_is_never_released(self):
        review = {"source":str(self.source), "dest":str(self.dest), "overrides":{},
                  "kept":[], "global_locks":["こんにちは"]}
        (self.work / "正文复核.json").write_text(json.dumps(review, ensure_ascii=False), encoding="utf8")
        token, rows = api_reconcile.inspect(*self.args)
        row, = [r for r in rows if r["source"] == "こんにちは"]
        self.assertFalse(row["can_release"])
        with self.assertRaises(ValueError):
            api_reconcile.decide(*self.args, token, row["id"], "not_accepted")
        self.assertFalse(row["can_keep"])
        with self.assertRaises(ValueError):
            api_reconcile.decide(*self.args, token, row["id"], "keep_manual")

    def test_image_unique_bubble_requires_matching_original(self):
        from PIL import Image
        album = self.root / "album"
        for part in ("typeset_in", "ocr_sidecars", "out"):
            (album / part).mkdir(parents=True)
        original = self.root / "page.png"
        Image.new("RGB", (100, 100), "white").save(original)
        (album / "typeset_in/page.png").write_bytes(original.read_bytes())
        (album / "ocr_sidecars/page_translations.txt").write_text(
            "[page.png]\n-- 1 --\ntext: こんにちは\ntrans: \ncoords: [10,10, 70,10, 70,60, 10,60]\n", encoding="utf8")
        table = {"こんにちは": ""}
        (album / "translations.json").write_text(json.dumps(table, ensure_ascii=False), encoding="utf8")
        pos = Positions(album, self.job, self.scope, "Japanese", document="translations.json", source_version=source_version(table))
        pos.change(["こんにちは"], "unknown")
        token, rows = api_reconcile.inspect_image(original, album, self.ledger_dir, self.job, self.session, self.scope)
        row, = [r for r in rows if r["source"] == "こんにちは"]
        self.assertTrue(row["can_release"])
        self.assertEqual("page.png", row["file"])
        Image.new("RGB", (100, 100), "black").save(original)
        with self.assertRaisesRegex(ValueError, "变化"):
            api_reconcile.decide(original, album, album, self.ledger_dir, self.job, self.session, self.scope,
                                 token, row["id"], "not_accepted", image=True)

    def tyrano_job(self, original, table):
        import os
        from unittest import mock
        from api_translation_work import translation_work
        game = self.root / "tyrano"
        scenario = game / "data/scenario/main.ks"
        scenario.parent.mkdir(parents=True)
        scenario.write_text(original, encoding="utf8")
        config = json.dumps(dict(directory=str(self.ledger_dir), job_id=self.job, session_id=self.session,
                                 scope_id=self.scope, limit=10))
        import workspace_api
        with mock.patch.dict(os.environ, {"HANHUA_API_BATCH":config, "HANHUA_API_SCOPE":self.scope}), \
             mock.patch.object(workspace_api, "_batch", None), mock.patch.object(workspace_api, "_batch_config", None):
            with translation_work(game, "tyrano_text", list(table)) as work:
                (work / "translated-Japanese.json").write_text(json.dumps(table, ensure_ascii=False), encoding="utf8")
                pos = Positions(work, self.job, self.scope, "Japanese", document="translated-Japanese.json", source_version=source_version(table))
                pos.change(list(table), "unknown")
            workspace_api._batch.close()
        return game, work, scenario

    def test_tyrano_manual_translation_is_staged_without_editing_original(self):
        game, work, scenario = self.tyrano_job("こんにちは[wait]\n", {"こんにちは": ""})
        _, token, rows = api_reconcile._load_tyrano(game, work, self.ledger_dir, self.job, self.session, self.scope)
        row, = rows
        self.assertEqual(1, row["location"][0]["line"])
        api_reconcile.decide(game, work, work, self.ledger_dir, self.job, self.session, self.scope,
                             token, row["id"], "manual", tyrano=True, translation="你好")
        self.assertEqual("你好", json.loads((work / "translated-Japanese.json").read_text(encoding="utf8"))["こんにちは"])
        self.assertEqual("こんにちは[wait]\n", scenario.read_text(encoding="utf8"))

    def test_tyrano_keep_checks_the_original_attribute_and_preserves_the_table(self):
        original = '@glink text=港へ行く target=*sea\nおはよう[p]\n'
        table = {"港へ行く": "去 码头", "おはよう": '他说"早安"'}
        game, work, scenario = self.tyrano_job(original, table)
        args = (game, work, self.ledger_dir, self.job, self.session, self.scope)
        decision = (game, work, *args[1:])
        _, token, rows = api_reconcile._load_tyrano(*args)
        button, dialogue = rows
        self.assertTrue(dialogue["can_keep"])
        self.assertFalse(button["can_keep"] or button["can_manual"] or button["can_release"])
        self.assertIn("TyranoScript", button["reason"])
        with self.assertRaises(ValueError):
            api_reconcile.decide(*decision, token, button["id"], "keep_manual", tyrano=True)
        self.assertEqual(token, api_reconcile._load_tyrano(*args)[1])
        api_reconcile.decide(*decision, token, dialogue["id"], "keep_manual", tyrano=True)
        _, _, reopened = api_reconcile._load_tyrano(*args)
        self.assertEqual(["unknown", "saved"], [r["status"] for r in reopened])
        self.assertFalse((self.ledger_dir / (self.job + ".review")).exists())
        self.assertEqual(table, json.loads((work / "translated-Japanese.json").read_bytes()))
        self.assertEqual(original, scenario.read_text(encoding="utf8"))

    def test_tyrano_two_speakers_cannot_confirm_one_shared_line(self):
        original = "#船長\nここで待って。[p]\n#車掌\nここで待って。[p]\n"
        game, work, scenario = self.tyrano_job(original, {"ここで待って。": "在码头等我。"})
        args = (game, work, self.ledger_dir, self.job, self.session, self.scope)
        _, token, (row,) = api_reconcile._load_tyrano(*args)
        self.assertEqual([2, 4], [loc["line"] for loc in row["location"]])
        self.assertFalse(row["can_keep"] or row["can_manual"] or row["can_release"])
        with self.assertRaises(ValueError):
            api_reconcile.decide(game, work, *args[1:], token, row["id"], "keep_manual", tyrano=True)
        self.assertEqual(token, api_reconcile._load_tyrano(*args)[1])
        self.assertEqual(original, scenario.read_text(encoding="utf8"))

    def test_unity_dynamic_requires_recorded_location_and_version(self):
        import unity_xuat
        from unity_api_evidence import capture_many
        game = self.root / "unity"
        game.mkdir()
        (game / "Game_Data").mkdir()
        exe = game / "Game.exe"
        exe.write_bytes(b"synthetic version 1")
        folder = unity_xuat.text_dir(game)
        folder.mkdir(parents=True)
        unity_xuat.write_xuat(folder / "08_unmatched.txt", {"こんにちは":"こんにちは"})
        pos = Positions(folder, "unity-" + self.scope, self.scope, "Japanese")
        evidence = capture_many(game, ["こんにちは"])
        evidence["こんにちは"]["job"] = self.job
        pos.change(["こんにちは"], "unknown", evidence=evidence)
        _, token, rows = api_reconcile._load_unity(game, self.ledger_dir, self.job, self.session, self.scope)
        row, = rows
        self.assertTrue(row["can_release"])
        self.assertEqual("08_unmatched.txt", row["file"])
        exe.write_bytes(b"synthetic version 2")
        with self.assertRaises(ValueError):
            api_reconcile.decide(game, folder, folder, self.ledger_dir, self.job, self.session, self.scope,
                                 token, row["id"], "not_accepted", unity=True)
        pos.evidence = {}
        pos.change(["こんにちは"], "unknown")
        _, _, rows = api_reconcile._load_unity(game, self.ledger_dir, self.job, self.session, self.scope)
        self.assertFalse(rows[0]["can_release"])

    def test_unity_release_keeps_dictionary_and_old_attempt(self):
        import unity_xuat
        from unity_api_evidence import capture_many
        game = self.root / "unity"
        game.mkdir()
        (game / "Game_Data").mkdir()
        (game / "Game.exe").write_bytes(b"version")
        folder = unity_xuat.text_dir(game)
        folder.mkdir(parents=True)
        dictionary = folder / "08_unmatched.txt"
        unity_xuat.write_xuat(dictionary, {"こんにちは":"こんにちは"})
        before = dictionary.read_bytes()
        pos = Positions(folder, "unity-" + self.scope, self.scope, "Japanese")
        evidence = capture_many(game, ["こんにちは"])
        evidence["こんにちは"]["job"] = self.job
        pos.change(["こんにちは"], "unknown", evidence=evidence)
        _, token, rows = api_reconcile._load_unity(game, self.ledger_dir, self.job, self.session, self.scope)
        row, = rows
        api_reconcile.decide(game, folder, folder, self.ledger_dir, self.job, self.session, self.scope,
                             token, row["id"], "not_accepted", unity=True)
        self.assertEqual(before, dictionary.read_bytes())
        self.assertEqual(1, json.loads((self.ledger_dir / (self.job + ".json")).read_text())["sent"])
        self.assertEqual("not_accepted", json.loads(pos.path.read_text())["decisions"][-1]["action"])
