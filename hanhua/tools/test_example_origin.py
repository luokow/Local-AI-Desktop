"""Local-only regression cases for confirmed examples, binding and transfer."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import character_memory as cm
import memory_window as ui
import rm_embed
import rm_text_review as rr
import test_character_memory as characters
import test_image_text_review as images
import test_story_versions as versions
import test_translation_memory as games
import translation_memory as tm


class OriginTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        env = patch.dict(os.environ, LOCALAI_MEMOS_HOME=str(self.home / "no-retriever"),
                         LOCALAI_REVIEW_LANGUAGE="zh", HANHUA_GLOSSARY="")
        env.start()
        self.addCleanup(env.stop)

    def fixture(self, cls):
        sample = cls()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        return sample

    def test_real_moved_inheritance_preserves_original_version_and_undo(self):
        f = self.fixture(versions.Versions)
        current, old = f.both()
        text = "北へ進んでください。"
        old.set_translation(text, "请向北方前进。", scope="location")
        original = tm.fingerprint(old._source_revision)
        path = current.source_data / "Map001.json"
        data = json.loads(path.read_text("utf8"))
        data["events"][1]["pages"][0]["list"].insert(0, games.command(108, "新版本"))
        f.put(path, data)
        _, loc = rm_embed.extract_game(current.source_data)
        f.put(current.locations_path, dict(locations=loc))
        current = rr.load(f.src, f.dest, f.work)
        self.assertIn(text, current.inheritance_candidates(old.work)["moved"])
        current.accept_inheritance(old.work, [text])
        current = rr.load(f.src, f.dest, f.work)
        row, = current.memory_records()
        self.assertEqual(row["origin"]["version"], original)
        self.assertEqual(row["origin"]["position"]["index"], 6)
        self.assertEqual(row["location"]["index"], 7)
        self.assertNotEqual(original, tm.fingerprint(current._source_revision))
        hit, = current.recall(row["id"])["hits"]
        self.assertFalse(hit["eligible"])
        detail = ui._details(row, hit)
        for value in ("沿用前", "索引 6", "现在", "索引 7", "与本次打开的数据不同", original[:12]):
            self.assertIn(value, detail)
        self.assertNotIn(str(old.work), detail)
        current.undo_inheritance()
        self.assertFalse(current.memory_records())

    def test_legacy_position_and_legacy_import_do_not_borrow_the_loaded_version(self):
        f = self.fixture(games.MemoryTests)
        text = "お帰りなさい。"
        f.state.set_translation(text, "少爷，您回来了。", scope="location")
        edit, = f.state.state["overrides"].values()
        edit.pop("example_origin", None)
        edit["edited"] = "2099-12-31T23:59:59"
        f.state.save()
        for inherited in (False, True):
            if inherited:
                edit["inherited_version"] = str(self.home / "foreign.json")
                f.state.save()
            reopened = f.reopen()
            _, query, *_ = [r for r in reopened.rows() if r["source"] == text]
            hit, = reopened.recall(query["id"])["hits"]
            detail = ui._details(query, hit)
            self.assertFalse(hit["eligible"])
            self.assertIn("来源版本未记录", detail)
            self.assertNotIn("2099", detail)
            self.assertNotIn("foreign", detail)
            self.assertNotIn(tm.fingerprint(reopened._source_revision)[:12], detail)
            if inherited:
                self.assertIn("位置未记录", detail)
            else:
                self.assertIn("event:1:page:0", detail)

    def test_global_examples_carry_version_but_no_arbitrary_speaker_or_event(self):
        f = self.fixture(versions.Versions)
        cur, old = f.both()
        text = "はい"
        old.set_translation(text, "同意")
        cur.accept_inheritance(old.work, [text])
        cur = rr.load(f.src, f.dest, f.work)
        query = next(r for r in cur.rows() if r["source"] == text)
        row, = cur.recall(query["id"])["hits"]
        self.assertFalse(row["eligible"])
        self.assertTrue(row["global_example"])
        self.assertEqual(row["origin"]["version"], tm.fingerprint(old._source_revision))
        detail = ui._details(query, row)
        self.assertIn("整句共用", detail)
        for wrong in ("event:", "ユナ", "Map001.json", "打开存档"):
            self.assertNotIn(wrong, detail)
        cur.undo_inheritance()
        self.assertNotIn(text, cur.state.get("global_origins", {}))
        self.assertFalse(cur.memory_records())

    def test_current_game_change_blocks_stale_recall_fill_and_batch(self):
        f = self.fixture(games.MemoryTests)
        text = "お帰りなさい。"
        f.state.set_translation(text, "少爷，您回来了。", scope="location")
        first, query, *_ = f.rows(text)
        hit, = f.state.recall(query["id"])["hits"]
        self.assertTrue(hit["eligible"])
        before = f.state.review_path.read_bytes()
        path = f.src / "data/Map004.json"
        path.write_text(path.read_text("utf8").replace("ミナ", "リコ"), "utf8")
        with self.assertRaises(ValueError):
            f.state.check_example_fill(query, hit)
        with self.assertRaises(ValueError):
            f.state.adopt_similar(first["id"], [query["id"]])
        self.assertEqual(f.state.review_path.read_bytes(), before)
        hit, = f.state.recall(query["id"])["hits"]
        self.assertFalse(hit["eligible"])
        self.assertIn("变化", hit["reason"])
        reopened = f.reopen()
        hit, = reopened.recall(query["id"])["hits"]
        self.assertFalse(hit["eligible"])
        self.assertIn("与本次打开的数据不同", ui._details(query, hit))
        self.assertFalse(any(r["eligible"] for r in reopened.similar(first["id"])))
        self.assertEqual(before, f.state.review_path.read_bytes())

    def test_preceding_speaker_and_mixed_controls_are_not_guessed(self):
        f = self.fixture(versions.Versions)
        cur, _ = f.both()
        text = r"\V[2]個あげます。"
        with self.assertRaises(ValueError):
            cur.set_translation(text, "送你一个。", scope="location")
        cur.set_translation(text, r"给你\V[2]个。", scope="location")
        cur.set_translation("はい", "打开存档", scope="location")
        cur.keep_here("いいえ")
        cur.protect_here(next(r["id"] for r in cur.rows() if r["source"] == "北へ進んでください。"))
        reopened = rr.load(f.src, f.dest, f.work)
        records = {r["source"]: r for r in reopened.memory_records()}
        self.assertEqual(set(records), {text, "はい"})
        self.assertEqual(records[text]["translation"], r"给你\V[2]个。")
        self.assertIn("前句说话人", ui._speaker(records["はい"]))
        self.assertEqual(ui._speaker(records[text]), "ユナ")

    def test_old_image_has_hash_and_coordinates_but_no_historical_file_or_box_number(self):
        f = self.fixture(images.ImageMemoryTests)
        a, _, b = f.lines
        f.state.edit(b["id"], "可以呀。")
        edit = f.state.state["overrides"][b["id"]]
        edit.pop("example_origin", None)
        f.state.save()
        f.reopen()
        row, = f.state.recall(a["id"])["hits"]
        before = f.state.review_path.read_bytes()
        detail = ui._details(a, row)
        self.assertIn("确认时  图名未记录 · 框号未记录", detail)
        self.assertIn("20, 90, 90, 131", detail)
        self.assertIn("现在  第 2 页 · b.png · 框 2", detail)
        self.assertIn(f.state.pages["b.png"]["hash"][:12], detail)
        self.assertEqual(f.state.review_path.read_bytes(), before)

    def test_image_renumber_and_reorder_are_not_original_labels(self):
        f = self.fixture(images.ImageMemoryTests)
        a, _, b = f.lines
        f.state.edit(b["id"], "可以呀。")
        for sub, suffix in (("typeset_in", ".png"), ("out", ".png"), ("ocr_sidecars", "_translations.txt")):
            (f.work / sub / ("b" + suffix)).rename(f.work / sub / ("z" + suffix))
        path = f.work / "ocr_sidecars/z_translations.txt"
        path.write_text(path.read_text("utf8").replace("b.png", "z.png").replace("-- 2 --", "-- 8 --"), "utf8")
        f.reopen()
        hit, = f.state.recall(a["id"])["hits"]
        detail = ui._details(a, hit)
        self.assertIn("确认时  第 2 页 · b.png · 框 2", detail)
        self.assertIn("现在  第 3 页 · z.png · 框 8", detail)
        self.assertTrue(hit["origin"]["verified"])
        self.assertEqual(hit["id"], b["id"])
        f.state.check_example_inputs([hit])

    def test_moving_a_box_and_duplicate_pages_never_restore_a_match_by_name(self):
        f = self.fixture(images.ImageMemoryTests)
        a, _, b = f.lines
        f.state.edit(b["id"], "可以呀。")
        path = f.work / "ocr_sidecars/b_translations.txt"
        original = path.read_bytes()
        path.write_bytes(original.replace(b"20,90", b"18,90").replace(b"20,131", b"18,131"))
        for duplicate in (False, True):
            if duplicate:
                path.write_bytes(original)
                f.page("duplicate", "#ffefd0", ["行きますか？", "いいよ"])
            f.reopen()
            self.assertFalse(f.state.memory_records())
            row, = f.state.recall(a["id"])["hits"]
            self.assertFalse(row["eligible"])
            self.assertTrue(row["detached"])
            self.assertIn("原框未能唯一匹配", ui._details(a, row))
            with self.assertRaises(ValueError):
                f.state.check_example_inputs([row])
            self.assertEqual([r["translation"] for r in f.lines], ["好"] * len(f.lines))

    def test_forgone_untranslated_and_automatic_examples_stay_out_of_history(self):
        f = self.fixture(images.ImageMemoryTests)
        a, b, c = f.lines
        f.state.edit(a["id"], "可以呀。")
        f.state.forget_example(a["id"])
        f.state.edit(b["id"], "いいよ")
        f.state.edit(c["id"], "好啊")
        f.state.state["overrides"][c["id"]]["automatic"] = True
        f.state.save()
        f.page("a", "#abcdef", ["いいよ"])
        f.page("b", "#001122", ["いいよ"])
        f.reopen()
        self.assertFalse(f.state.memory_records())
        self.assertFalse(f.state.recall(f.lines[0]["id"])["hits"])

    def test_character_reassignment_cannot_change_the_confirmation(self):
        f = self.fixture(images.ImageMemoryTests)
        f.page("d", "#667788", ["行きますか？", "いいよ"])
        f.reopen()
        a, b = f.lines[-2:]
        book = cm.Book(f.state)
        card = book.link(cm.profile("アヤ", "小绫", label="幼年"), b["id"], "voice")
        book.save(card)
        f.state.edit(b["id"], "可以呀。")
        cm.Book(f.state).remove(card["id"])
        f.reopen()
        row, = f.state.recall(a["id"])["hits"]
        self.assertFalse(row["eligible"])
        self.assertIn("小绫 (幼年)", ui._speaker(row))
        self.assertIn("角色标记已变化", row["reason"])
        self.assertFalse(any(r["eligible"] for r in f.state.similar(b["id"])))

    def test_external_origin_name_is_never_used_as_a_path(self):
        f = self.fixture(images.ImageMemoryTests)
        a, _, b = f.lines
        f.state.edit(b["id"], "可以呀。")
        trap = self.home / "foreign.png"
        trap.write_bytes(b"do not read")
        edit = f.state.state["overrides"][b["id"]]
        edit["example_origin"]["file"] = str(trap)
        f.state.save()
        opened = []
        original_open = Path.open
        def checked(p, *args, **kwargs):
            opened.append(p)
            return original_open(p, *args, **kwargs)
        with patch.object(Path, "open", checked):
            f.reopen()
            row, = f.state.recall(a["id"])["hits"]
            f.state.check_example_inputs([row])
            self.assertNotIn("foreign", ui._details(a, row))
        self.assertNotIn(trap, opened)

    def test_global_translation_file_replaced_cannot_promote_an_unconfirmed_value(self):
        f = self.fixture(games.MemoryTests)
        text = "お帰りなさい。"
        f.state.set_translation(text, "手改的旧译")
        query = f.rows(text)[0]
        games.put(f.state.translation_path, {**f.state.translations, text: "后来换入的内容"})
        current = f.reopen()
        self.assertEqual(current.translations[text], "后来换入的内容")
        self.assertFalse(current.memory_records())
        result = current.recall(query["id"])
        self.assertEqual(result["hits"], [])
        self.assertEqual(result["unverified"], 1)
        self.assertIn(text, current.state["global_locks"])
        current.set_translation(text, "复核确认过的译法")
        self.assertEqual(current.memory_records()[0]["translation"], "复核确认过的译法")

    def test_direct_change_to_one_locked_edit_is_preserved_but_not_a_confirmation(self):
        f = self.fixture(games.MemoryTests)
        text = "お帰りなさい。"
        first, query, *_ = f.rows(text)
        f.state.set_translation(text, "已确认的单处译文", scope="location")
        actual = json.loads(f.state.review_path.read_text("utf8"))
        actual["overrides"][first["id"]]["translation"] = "外部手改"
        games.put(f.state.review_path, actual)
        f.state = f.reopen()
        before = f.state.review_path.read_bytes()
        self.assertTrue(f.rows(text)[0]["locked"])
        self.assertEqual(f.rows(text)[0]["translation"], "外部手改")
        result = f.state.recall(query["id"])
        self.assertEqual((len(result["hits"]), result["unverified"]), (0, 1))
        self.assertFalse(any(r["eligible"] for r in f.state.similar(first["id"])))
        with self.assertRaises(ValueError):
            f.state.adopt_similar(first["id"], [query["id"]])
        self.assertEqual(before, f.state.review_path.read_bytes())
        f.state.set_translation(text, "外部手改", scope="location")
        self.assertTrue(f.reopen().recall(query["id"])["hits"][0]["eligible"])

    def test_replaced_image_and_edited_record_cannot_invent_a_detached_example(self):
        f = self.fixture(images.ImageMemoryTests)
        query, _, target = f.lines
        f.state.edit(target["id"], "已确认的图片译文")
        actual = json.loads(f.state.review_path.read_text("utf8"))
        actual["overrides"][target["id"]]["translation"] = "换入的文字"
        games.put(f.state.review_path, actual)
        f.page("b", "#778899", ["行きますか？", "いいよ"])
        f.reopen()
        result = f.state.recall(query["id"])
        self.assertEqual((len(result["hits"]), result["unverified"]), (0, 1))
        self.assertEqual(f.state.unmatched[target["id"]]["translation"], "换入的文字")

    def test_one_changed_image_does_not_disable_a_good_match_on_another_page(self):
        f = self.fixture(images.ImageMemoryTests)
        for stem, color in (("d", "#557799"), ("e", "#aabbcc")):
            f.page(stem, color, ["行きますか？", "いいよ"])
        f.reopen()
        query, stale, safe = f.lines[-3:]
        f.state.edit(stale["id"], "可以呀。")
        f.state.edit(safe["id"], "行呢。")
        f.page("d", "#334455", ["行きますか？", "いいよ"])
        hits = {r["id"]: r for r in f.state.recall(query["id"])["hits"]}
        self.assertFalse(hits[stale["id"]]["eligible"])
        self.assertTrue(hits[safe["id"]]["eligible"])
        f.state.check_example_fill(query, hits[safe["id"]])
        before = f.state.review_path.read_bytes()
        with self.assertRaises(ValueError):
            f.state.adopt_similar(stale["id"], [query["id"]])
        self.assertEqual(f.state.review_path.read_bytes(), before)
        f.state.adopt_similar(safe["id"], [query["id"]])
        f.reopen()
        self.assertEqual(f.state.state["overrides"][query["id"]]["translation"], "行呢。")
        self.assertEqual(f.state.undo_batch(), 1)
        self.assertEqual(f.state.state["overrides"][safe["id"]]["translation"], "行呢。")

    def test_duplicate_ocr_numbers_manual_box_and_missing_id_keep_their_own_evidence(self):
        f = self.fixture(images.ImageMemoryTests)
        path = f.work / "ocr_sidecars/b_translations.txt"
        path.write_text(path.read_text("utf8").replace("-- 2 --", "-- 1 --"), "utf8")
        f.reopen()
        query, _, other = f.lines
        f.state.edit(other["id"], "好呀。")
        f.reopen()
        row, = f.state.recall(query["id"])["hits"]
        detail = ui._details(query, row)
        self.assertIn("框 1 · 识别记录 2", detail)
        self.assertNotIn("框 2", detail)
        self.assertIn("20, 90, 90, 131", detail)
        f.state.add_region("c.png", [100, 100, 172, 152], "そこまで。", "就到这里。")
        f.reopen()
        manual, = [r for r in f.state.memory_records() if r.get("manual")]
        self.assertIn("手动框 1", ui._where(manual))
        self.assertEqual(manual["origin"]["box"], [100, 100, 172, 152])
        path.write_text(path.read_text("utf8").replace("-- 1 --\n", "", 1), "utf8")
        f.reopen()
        unnamed = next(r for r in f.state.rows() if r["file"] == "b.png" and r["box_number"] is None)
        f.state.edit(unnamed["id"], "要一起去吗？")
        item = next(r for r in f.state.memory_records() if r["id"] == unnamed["id"])
        self.assertIn("无原框号 · 识别记录 1", ui._where(item))

    def test_joint_character_confirmation_distinguishes_voice_from_mention(self):
        f = self.fixture(characters.CastTests)
        state = f.album()
        voice, _, mention = state.rows()
        book = cm.Book(state)
        profile = book.link(f.person(), voice["id"], "voice")
        book.save(profile, [voice["id"], mention["id"]])
        current = images.review.ImageReview(state.work)
        records = {r["id"]: r for r in current.memory_records()}
        self.assertIn("米歇尔 (管家)", ui._speaker(records[voice["id"]]))
        self.assertEqual(ui._speaker(records[mention["id"]]), "说话人未记录")
        self.assertNotIn("character_id", records[mention["id"]]["origin"])

    def test_interrupted_confirm_batch_forget_and_undo_never_publish_phantom_examples(self):
        f = self.fixture(games.MemoryTests)
        text = "お帰りなさい。"
        first, query, *_ = f.rows(text)
        def interrupted(operation):
            before = f.state.review_path.read_bytes()
            prior = f.state.memory_records()
            with patch("rm_text_review._atomic_json", side_effect=OSError("disk full")), self.assertRaises(OSError):
                operation()
            self.assertEqual(f.state.review_path.read_bytes(), before)
            self.assertEqual(f.state.memory_records(), prior)
            self.assertEqual(f.state.memory_records(), f.reopen().memory_records())
        confirm = lambda: f.state.set_translation(text, "少爷，您回来啦。", scope="location")
        interrupted(confirm)
        confirm()
        batch = lambda: f.state.adopt_similar(first["id"], [query["id"]])
        interrupted(batch)
        interrupted(lambda: f.state.forget_example(first["id"]))
        batch()
        interrupted(f.state.undo_batch)
        self.assertEqual(f.state.undo_batch(), 1)
        self.assertEqual([r["id"] for r in f.reopen().memory_records()], [first["id"]])

    def test_interrupted_image_confirmation_stays_out_of_the_next_save(self):
        f = self.fixture(images.ImageMemoryTests)
        a, _, b = f.lines
        before = f.state.review_path.read_bytes()
        with patch("image_text_review._atomic_json", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            f.state.edit(a["id"], "未写入的改译")
        self.assertEqual(f.state.review_path.read_bytes(), before)
        f.state.edit(b["id"], "确实写入的改译")
        f.reopen()
        self.assertEqual(set(f.state.state["overrides"]), {b["id"]})
        self.assertEqual([row["translation"] for row in f.state.memory_records()], ["确实写入的改译"])

    def test_interrupted_whole_line_confirmation_keeps_the_previous_pair(self):
        import story_changes
        f = self.fixture(games.MemoryTests)
        text = "お帰りなさい。"
        f.state.set_translation(text, "先前的手改")
        before = [p.read_bytes() for p in (f.state.translation_path, f.state.review_path)]
        def fail_review(write):
            def injected(path, *args):
                if path == f.state.review_path:
                    raise OSError("disk full")
                return write(path, *args)
            return injected
        with patch.object(rr, "_atomic_json", side_effect=fail_review(rr._atomic_json)), \
                patch.object(story_changes, "_put", side_effect=fail_review(story_changes._put)), \
                self.assertRaises(OSError):
            f.state.set_translation(text, "中断的后来改动")
        self.assertEqual([p.read_bytes() for p in (f.state.translation_path, f.state.review_path)], before)
        self.assertEqual(f.state.memory_records()[0]["translation"], "先前的手改")
        self.assertEqual(f.reopen().memory_records()[0]["translation"], "先前的手改")

    def test_abrupt_shared_confirmation_recovers_on_reopen_and_respects_external_edit(self):
        import rm_version_bridge
        import story_changes
        f = self.fixture(games.MemoryTests)
        text = "お帰りなさい。"
        f.state.set_translation(text, "保留这版手改")
        original_table = f.state.translation_path.read_bytes()
        original_record = f.state.review_path.read_bytes()
        actual = story_changes._put
        def stop_at_review(path, data, expected):
            if path == f.state.review_path:
                raise KeyboardInterrupt()
            actual(path, data, expected)
        with patch.object(story_changes, "_put", side_effect=stop_at_review), self.assertRaises(KeyboardInterrupt):
            f.state.set_translation(text, "中断时的新稿")
        self.assertTrue((f.work / rm_version_bridge.PENDING).exists())
        self.assertNotEqual(f.state.translation_path.read_bytes(), original_table)
        f.state = f.reopen()
        self.assertFalse((f.work / rm_version_bridge.PENDING).exists())
        self.assertEqual(f.state.translation_path.read_bytes(), original_table)
        self.assertEqual(f.state.review_path.read_bytes(), original_record)
        self.assertEqual(f.state.memory_records()[0]["translation"], "保留这版手改")
        games.put(f.state.translation_path, {text: "窗口外另有手改"})
        with self.assertRaises(ValueError):
            f.state.set_translation(text, "不准覆盖")
        self.assertEqual(json.loads(f.state.translation_path.read_text("utf8")), {text: "窗口外另有手改"})
        self.assertEqual(f.state.review_path.read_bytes(), original_record)
