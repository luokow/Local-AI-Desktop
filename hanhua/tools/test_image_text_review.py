import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image, ImageDraw

import image_text_review as review
from image_text_window import ImageWindow


class ImageMemoryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name) / "album"
        for sub in ["typeset_in", "ocr_sidecars", "out"]:
            (self.work / sub).mkdir(parents=True)
        (self.work / "translations.json").write_text(json.dumps({"いいよ": "好", "行きますか？": "去吗？", "すみません": "抱歉"}), "utf8")
        self.page("a", "#eeeeee", ["行きますか？", "いいよ", "すみません", "いいよ"])
        self.page("b", "#ffefd0", ["行きますか？", "いいよ"])
        self.page("c", "#ffefcc", [])
        self.reopen()

    def automatic_output(self):
        # Distinguish a completed automatic render from untracked legacy images.
        review.record_outputs(self.work, list((self.work/"typeset_in").glob("*.png")))
        self.reopen()

    def page(self, stem, color, texts):
        for folder in ["typeset_in", "out"]:
            Image.new("RGB", (360, 420), color).save(self.work / folder / f"{stem}.png")
        blocks = []
        for n, text in enumerate(texts):
            y = 10 + n * 80
            blocks.append(f"-- {n+1} --\ncolor: #1\ntext:  {text}\ntrans: \ncoords: [20,{y}, 90,{y}, 90,{y+41}, 20,{y+41}]\n")
        (self.work / "ocr_sidecars" / f"{stem}_translations.txt").write_text(f"\n[{stem}.png]\n" + "\n".join(blocks), "utf8")

    def reopen(self):
        self.state = review.ImageReview(self.work)
        self.lines = [r for r in self.state.rows() if r["source"] == "いいよ"]

    def test_repeat_in_same_page_and_renamed_page_and_inserted_page(self):
        self.assertEqual(len(self.lines), 3)
        self.state.edit(self.lines[0]["id"], "好啊", note="答应邀请")
        self.state.edit(self.lines[1]["id"], "没事啦")
        self.reopen()
        self.assertEqual([r["translation"] for r in self.lines], ["好啊", "没事啦", "好"])
        for sub, suffix in [("typeset_in", ".png"), ("out", ".png"), ("ocr_sidecars", "_translations.txt")]:
            (self.work / sub / ("a" + suffix)).rename(self.work / sub / ("z" + suffix))
        self.page("00", "#001122", ["いいよ"])
        self.reopen()
        self.assertEqual([r["translation"] for r in self.lines], ["好", "好", "好啊", "没事啦"])
        self.assertEqual(len(self.state.memory_records()), 2)
        self.assertTrue(self.state.pages["c.png"]["empty"])
        self.assertFalse(any(r["file"] == "c.png" for r in self.state.rows()))

    def test_locations_json_is_read_only_and_carries_bubble_ids(self):
        import io
        import sys
        before = self.state.review_path.read_bytes()
        with patch.object(sys, "argv", ["image_text_review.py", "--work", str(self.work), "--locations-json"]), \
                patch("sys.stdout", new_callable=io.StringIO) as stream:
            review.main()
        rows = json.loads(stream.getvalue())
        self.assertTrue(rows)
        self.assertTrue(all({"id", "file", "box", "source", "translation", "review_state", "needs_review", "unpublished_edit"} <= set(row) for row in rows))
        self.assertTrue(all(row["review_state"] in {"reviewable", "needs_review", "unpublished_edit"} for row in rows))
        self.assertEqual(rows[0]["file"], "a.png")
        self.assertEqual(self.state.review_path.read_bytes(), before)

        # A preview must not initialize review data for an untouched album.
        album = self.work.parent / "unreviewed"
        shutil.copytree(self.work, album, ignore=shutil.ignore_patterns(self.state.review_path.name))
        with patch.object(sys, "argv", ["image_text_review.py", "--work", str(album), "--locations-json"]), \
                patch("sys.stdout", new_callable=io.StringIO) as stream:
            review.main()
        self.assertTrue(json.loads(stream.getvalue()))
        self.assertFalse((album / self.state.review_path.name).exists())

    def test_locations_json_separates_review_warning_from_unpublished_edit(self):
        import io
        import sys
        review_target, edit_target = [row for row in self.state.rows() if row["file"] == "b.png"]
        self.state.edit(review_target["id"], review_target["source"])
        self.state.edit(edit_target["id"], "好呀")
        with patch.object(sys, "argv", ["image_text_review.py", "--work", str(self.work), "--locations-json"]), \
                patch("sys.stdout", new_callable=io.StringIO) as stream:
            review.main()
        rows = {row["id"]: row for row in json.loads(stream.getvalue())}
        self.assertTrue(rows[review_target["id"]]["needs_review"])
        self.assertEqual(rows[review_target["id"]]["review_state"], "needs_review")
        self.assertFalse(rows[edit_target["id"]]["needs_review"])
        self.assertTrue(rows[edit_target["id"]]["unpublished_edit"])
        self.assertEqual(rows[edit_target["id"]]["review_state"], "unpublished_edit")

    def test_first_open_of_old_pages_keeps_the_dictionary_as_a_reference(self):
        self.state.review_path.unlink()
        review.record_outputs(self.work, list((self.work / "typeset_in").glob("*.png")))
        table = self.work / "translations.json"
        table.write_text(json.dumps({**self.state.translations, "いいよ": "行"}), "utf8")
        notice = "自动底稿用字未确认，译文待核"
        reader = review.ImageReview(self.work, readonly=True)
        self.assertFalse(reader.review_path.exists())
        self.assertFalse(any(reader.pending(name) for name in reader.pages))
        self.assertEqual([page["problems"].count(notice) for page in reader.pages.values()], [1, 1, 0])
        self.assertFalse(reader.rows(problems_only=True))
        self.reopen()
        self.assertEqual([row["translation"] for row in self.lines], ["行"] * 3)
        self.assertFalse(self.state.state.get("automatic_text"))
        self.assertFalse(self.state.state["overrides"])
        self.state.protect_here(self.lines[0]["id"])
        self.state.edit(self.lines[-1]["id"], "行")
        self.reopen()
        self.assertEqual([name for name in self.state.pages if self.state.pending(name)], ["b.png"])
        self.assertFalse(self.state.state.get("automatic_text"))
        self.assertTrue(self.lines[0]["pinned"])
        self.assertFalse(self.lines[1]["locked"])

    def test_host_focus_page_and_bubble_id_reaches_review_window_selection(self):
        class Var:
            def __init__(self, value=""):
                self.value = value
            def get(self): return self.value
            def set(self, value): self.value = value
        class Pages:
            def configure(self, **kwargs): self.values = kwargs["values"]
        window = object.__new__(ImageWindow)
        window.remember_draft = lambda: None
        window.state = self.state
        window.groups = {}
        window.mode, window.page = Var("全部"), Var()
        window.pages, window.count = Pages(), Var()
        # Make both identifiers necessary: neither the page nor the bubble is first.
        import sys
        target = [row for row in self.state.rows() if row["file"] == "b.png"][-1]
        selected = []
        window.switch = lambda key=None: selected.append(key)

        def receive(root, model, focus_page, focus_id):
            window.state = model
            window._focus_page, window._focus_id = focus_page, focus_id
            ImageWindow.refresh(window)

        with patch.object(sys, "argv", ["image_text_review.py", "--work", str(self.work),
                                        "--focus-page", "B.jpg", "--focus-id", target["id"]]), \
                patch("tkinter.Tk"), patch("image_text_window.ImageWindow", side_effect=receive):
            review.main()
        self.assertEqual(window.page.get(), "b.png")
        self.assertEqual(selected, [target["id"]])

    def test_kept_bubble_and_changing_neighbour_block_reuse(self):
        a, b, c = self.lines
        self.state.edit(a["id"], "好啊")
        items = {r["id"]: r for r in self.state.similar(a["id"])}
        self.assertFalse(items[b["id"]]["eligible"])
        self.state.keep_here(c["id"])
        self.reopen()
        self.assertEqual(self.lines[2]["status"], "kept")
        self.assertEqual(self.lines[2]["translation"], "いいよ")
        with self.assertRaises(ValueError):
            self.state.adopt_similar(a["id"], [c["id"]])
        self.state.revert(c["id"])
        self.assertEqual(len(self.state.memory_records()), 1)
        self.assertEqual(json.loads((self.work / "translations.json").read_text("utf8"))["いいよ"], "好")

    def test_initial_fill_and_retry_both_honor_task_glossary(self):
        import os
        import fill_ocr_local as fill
        term = "港町 = 潮音港"
        with patch.dict(os.environ, {"HANHUA_GLOSSARY": term, "HANHUA_REVIEW_PREPARE": "0"}), \
                patch("local_qwen.probe", return_value=(True, "ok")), \
                patch("local_qwen.fill_local_model", return_value="sakura-galtransl-7b-v3-7"), \
                patch("local_qwen.galtransl_glossary", return_value="先輩 = 学长"), \
                patch.object(fill, "_translate_batch", return_value=["一起去潮音港吗？"]) as first, \
                patch("local_qwen.translate_chat", return_value=["可以"]) as retry:
            fill.translate_mapping({"港町に行きませんか？": ""}, self.work / "first.json")
            self.state.retry(self.lines[0]["id"])
        self.assertIn(term, first.call_args.kwargs["glossary"])
        self.assertIn("先輩 = 学长", first.call_args.kwargs["glossary"])
        self.assertIn(term, retry.call_args.kwargs["glossary"])

    def test_contextual_retry_is_local_single_bubble_and_unconfirmed(self):
        import os
        a,b,c = self.lines
        self.state.edit(a["id"], "好啊", note="只在第一处")
        before = self.state.review_path.read_bytes()
        with patch.dict(os.environ,{"HANHUA_ENGINE":"mt","HANHUA_GLOSSARY":"人名=角色","HANHUA_REVIEW_PREPARE":"0"}), \
                patch("local_qwen.translate_chat",return_value=["没关系"]) as call:
            with self.assertRaises(ValueError):
                self.state.retry(a["id"])
            self.assertEqual(self.state.retry(b["id"]), "没关系")
        call.assert_called_once()
        self.assertTrue(call.call_args.args[0].startswith("http://127.0.0.1:"))
        self.assertEqual(call.call_args.args[3], ["いいよ"])
        self.assertEqual(call.call_args.kwargs["contexts"][0]["previous"], ["すみません"])
        self.assertNotIn("好啊",str(call.call_args.kwargs))
        self.assertEqual(call.call_args.kwargs["glossary"],"人名=角色")
        self.assertEqual(call.call_args.kwargs["temperature"],0)
        self.assertEqual(self.state.review_path.read_bytes(),before)
        self.reopen()
        self.assertEqual([r["translation"] for r in self.lines],["好啊","好","好"])

    def test_render_preparation_failure_never_leaves_client_busy(self):
        import io
        import os
        self.state.edit(self.lines[0]["id"], "没关系")
        target = self.work / "out/a.png"
        prior = target.read_bytes()
        with patch.dict(os.environ, {"HANHUA_REVIEW_PREPARE": "1"}), \
                patch("sys.stdin", io.StringIO("ready\n")), patch("sys.stdout", io.StringIO()) as stream, \
                patch("image_text_review.shutil.copy2", side_effect=OSError("copy failed")):
            with self.assertRaisesRegex(OSError, "copy failed"):
                self.state.preview("a.png")
        events = [json.loads(line)["type"] for line in stream.getvalue().splitlines()]
        self.assertIn(events, [[], ["prepare_mit", "render_done"]])
        self.assertEqual(target.read_bytes(), prior)

    def test_mit_repeated_text_binds_by_position_and_rejects_ambiguous_boxes(self):
        from mit_review_local import bind
        from types import SimpleNamespace

        def region(y):
            return SimpleNamespace(text="いいよ", translation="好",
                                   lines=[SimpleNamespace(ravel=lambda: (20, y, 90, y, 90, y + 40, 20, y + 40))])

        top, bottom = region(10), region(100)
        decisions = [
            dict(id="a", source="いいよ", box=[20, 10, 90, 50], translation="不用了"),
            dict(id="b", source="いいよ", box=[20, 101, 90, 141], translation="没事啦"),
        ]
        selected, receipt = bind([bottom, top], decisions)
        self.assertEqual(selected, [top, bottom])
        self.assertEqual([r["translation"] for r in receipt], ["不用了", "没事啦"])
        self.assertEqual((top.translation, bottom.translation), ("不用了", "没事啦"))
        first, second, off = region(10), region(11), region(15)
        self.assertEqual(bind([first, second, off], decisions[:1]), ([], []))
        self.assertEqual(bind([off], decisions[:1]), ([], []))
        self.assertEqual([r.translation for r in (first, second, off)], ["好"] * 3)
        collision = [decisions[0], dict(decisions[0], id="other", translation="另一处")]
        self.assertEqual(bind([first], collision), ([], []))
        self.assertEqual(first.translation, "好")

    def test_first_pass_keeps_surrounding_dialogue_on_its_page(self):
        import fill_ocr_local as fill
        self.page("d", "#aaedea", ["荷物、持とうか？", "いいよ", "自分で持てるから。"])
        self.page("e", "#baebed", ["明日、一緒に帰らない？", "いいよ", "じゃ、いつもの場所で！"])
        self.automatic_output()
        table = {r["source"]: "" for r in review.ImageReview(self.work).rows()}
        (self.work / "translations.json").write_text(json.dumps(table), "utf8")
        calls = []

        def client(url, key, model, texts, system, **opts):
            contexts = opts.get("contexts") or [None] * len(texts)
            self.assertEqual(len(texts), len(contexts))
            calls.append((list(texts), contexts))
            return ["译文"] * len(texts)

        with patch.object(fill.local_qwen, "probe", return_value=(True, "ok")), \
                patch.object(fill.local_qwen, "translate_chat", side_effect=client):
            fill.translate_mapping(table, self.work / "translations.json")
        targets = [(batch, ctx[batch.index("自分で持てるから。")]) for batch,ctx in calls if "自分で持てるから。" in batch]
        self.assertEqual(len(targets), 1)
        self.assertLessEqual(set(targets[0][0]), {"荷物、持とうか？", "自分で持てるから。"})
        self.assertEqual(targets[0][1]["previous"], ["荷物、持とうか？", "いいよ"])
        self.assertEqual(targets[0][1]["following"], [])
        self.assertIn((["いいよ"], [None]), calls)
        for batch, contexts in calls:
            if "行きますか？" in batch:
                self.assertIsNone(contexts[batch.index("行きますか？")])
        self.assertFalse(review.ImageReview(self.work).memory_records())

    def test_repaired_ocr_does_not_pick_up_another_pages_context(self):
        import fill_ocr_local as fill
        self.page("extra", "#bebeba", ["お茶を入れようか？", "もう一杯だけ。"])
        self.automatic_output()
        data = dict(self.state.translations)
        data.update({"注文は一杯。": "", "もう一杯だけ。": ""})
        (self.work / "translations.json").write_text(json.dumps(data), "utf8")
        original = fill.local_qwen.preferred_ocr_key
        calls = []

        def remap(table, key):
            return "もう一杯だけ。" if key == "注文は一杯。" else original(table, key)

        def client(batch, **kwargs):
            calls.append(kwargs.get("contexts"))
            return ["再一杯就好"] * len(batch)

        with patch.object(fill.local_qwen, "probe", return_value=(True, "ok")), \
                patch.object(fill.local_qwen, "preferred_ocr_key", side_effect=remap), \
                patch.object(fill, "_translate_batch", side_effect=client):
            fill.translate_mapping(data, self.work / "translations.json")
        self.assertIsNone(calls[0])
        self.assertEqual(calls[1][0]["previous"], ["お茶を入れようか？"])

    def test_pending_recall_elsewhere_does_not_suppress_local_context(self):
        self.page("context", "#cceeff", ["荷物、持とうか？", "返事する", "自分で持てるから。"])
        self.automatic_output()
        pending = self.work / "bubble_recall.json"
        pending.write_text(json.dumps({"context": {"regions": [
            {"xyxy": [250, 300, 330, 360], "text": "待核", "covered": False}
        ]}}, ensure_ascii=False), "utf8")
        _, hints, _ = review.initial_translation(self.work, {"返事する"})
        self.assertEqual(hints["返事する"]["previous"], ["荷物、持とうか？"])
        pending.write_text(json.dumps({"context": {"regions": [
            {"xyxy": [20, 90, 90, 131], "text": "待核", "covered": False}
        ]}}, ensure_ascii=False), "utf8")
        _, hints, _ = review.initial_translation(self.work, {"返事する"})
        self.assertNotIn("返事する", hints)
        pending.write_text(json.dumps({"context": {"regions": [
            {"xyxy": [20, 90, 90, 131], "text": "返事する", "covered": False}
        ]}}, ensure_ascii=False), "utf8")
        _, hints, _ = review.initial_translation(self.work, {"返事する"})
        self.assertIn("返事する", hints)

    def test_confirmed_comic_reading_changes_only_the_request_text(self):
        import fill_ocr_local as fill
        data = dict(self.state.translations)
        data["行きますか？"] = ""
        seen = []

        def translate(batch, **kwargs):
            seen.extend(batch)
            return ["去吗？"] * len(batch)

        with patch.object(fill.local_qwen, "probe", return_value=(True, "ok")), \
                patch("manga_assist.corrected_sources", return_value={"行きますか？": "一緒に行きますか？"}, create=True), \
                patch.object(fill, "_translate_batch", side_effect=translate):
            fill.translate_mapping(data, self.work / "translations.json")
        self.assertIn("一緒に行きますか？", seen)
        self.assertEqual(data["行きますか？"], "去吗？")

    def test_sentence_context_can_cross_a_skipped_art_label_only(self):
        head, label, tail = "処理を続行すること", "tool-x", "ができません。"
        self.page("split", "#cceeff", [head, label, tail])
        sidecar = self.work / "ocr_sidecars" / "split_translations.txt"
        sidecar.write_text(
            "[split.png]\n"
            f"-- 1 --\ntext:  {head}\ntrans: \ncoords: [20,20,170,20,170,140,20,140]\n\n"
            f"-- 2 --\ntext:  {label}\ntrans: \ncoords: [70,10,130,10,130,35,70,35]\n\n"
            f"-- 3 --\ntext:  {tail}\ntrans: \ncoords: [30,120,150,120,150,165,30,165]\n",
            "utf8",
        )
        self.automatic_output()
        _, hints, _ = review.initial_translation(self.work, {head, tail})
        self.assertEqual(hints[head]["following"], [tail])
        sidecar.write_text(sidecar.read_text("utf8").replace(label, "ユーザー確認"), "utf8")
        self.automatic_output()
        _, hints, _ = review.initial_translation(self.work, {head, tail})
        self.assertNotEqual(hints[head].get("following"), [tail])

    def test_confirmed_source_can_use_context_despite_a_conflicting_recall(self):
        head, tail = "処理を続行すること", "ができません。"
        self.page("confirmed", "#cceeff", [head, tail])
        self.automatic_output()
        (self.work / "bubble_recall.json").write_text(json.dumps({"confirmed": {"regions": [
            {"xyxy": [20, 10, 90, 51], "text": "別の読取り", "covered": False}
        ]}}, ensure_ascii=False), "utf8")
        _, hints, _ = review.initial_translation(self.work, {head, tail})
        self.assertNotIn(head, hints)
        _, hints, _ = review.initial_translation(self.work, {head, tail}, confirmed_sources={head})
        self.assertEqual(hints[head]["following"], [tail])

    def test_first_pass_renders_distinct_positions_and_only_receipted_matches_are_shown(self):
        self.automatic_output()
        import fill_ocr_local as fill
        import typeset_ocr_local as typeset
        import mit_review_local
        from types import SimpleNamespace
        import sys
        import os
        data = dict(self.state.translations)
        data["いいよ"] = ""
        data["行きますか？"] = ""
        calls = []

        def local(url, key, model, texts, system, **kwargs):
            self.assertEqual(texts, ["いいよ"])
            self.assertIn("名前 = 名字", kwargs["glossary"])
            ctx = kwargs["contexts"][0]
            calls.append(ctx)
            if ctx.get("following"):
                return ["好呀"]
            return ["没关系" if ctx.get("previous") == ["すみません"] else "可以呀"]

        with patch.dict(os.environ, HANHUA_GLOSSARY="名前 = 名字"), \
                patch.object(fill.local_qwen, "probe", return_value=(True, "ok")), \
                patch.object(fill, "_translate_batch", side_effect=lambda texts, **kw: [
                    "好的" if text == "いいよ" and len(texts) == 1 else "去吗？" for text in texts]), \
                patch.object(fill.local_qwen, "translate_chat", side_effect=local):
            fill.translate_mapping(data, self.work / "translations.json")
        self.assertEqual(len(calls), 3)
        self.reopen()
        self.assertEqual([r["translation"] for r in self.lines], ["好的"] * 3)
        self.assertFalse(self.state.state["overrides"])
        self.assertFalse(self.state.memory_records())
        staged = {}

        def fake(root, src, dest, *, context_regions):
            request = json.loads(context_regions.read_text("utf8"))
            for page in sorted(src.glob("*.png")):
                entries = review.read_boxes((root / "ocr_sidecars" / (page.stem + "_translations.txt")).read_text("utf8"))
                regions = []
                for item in entries:
                    x, y, right, bottom = item["box"]
                    if page.stem == "b":
                        y += 10  # detector drift must not receive a guess from another page
                    coords = (x, y, right, y, right, bottom, x, bottom)
                    regions.append(SimpleNamespace(text=item["source"], translation=data[item["source"]],
                        lines=[SimpleNamespace(ravel=lambda c=coords: c)]))
                mit_review_local.apply_context(regions, page, request, context_regions)
                staged[page.name] = [r.translation for r in regions]
                Image.new("RGB", (360, 420), "white").save(dest / page.name)
            return 0

        with patch.object(sys, "argv", ["typeset", str(self.work)]), \
                patch.object(typeset, "run_mit_folder", side_effect=fake), \
                patch.object(typeset, "after_mit_passes"), patch("bubble_recall_local.restore_source_art"):
            self.assertEqual(typeset.main(), 0)
        self.assertEqual(staged["a.png"], ["去吗？", "好呀", "抱歉", "没关系"])
        self.assertEqual(staged["b.png"], ["去吗？", "好的"])
        self.reopen()
        self.assertEqual([r["translation"] for r in self.lines], ["好呀", "没关系", "好的"])
        self.assertTrue(self.lines[0]["contextual"])
        self.assertFalse(self.lines[2]["contextual"])
        self.assertIn("待核", "".join(self.lines[2]["warnings"]))
        self.assertFalse(self.state.memory_records())
        self.state.edit(self.lines[1]["id"], "不用客气")
        self.reopen()
        self.assertEqual(self.lines[1]["translation"], "不用客气")
        self.assertIn("a.png", review.protected_pages(self.work))

    def test_no_automatic_retranslation_for_completed_unknown_or_protected_pages(self):
        import fill_ocr_local as fill
        self.state.keep_here(self.lines[1]["id"])
        self.state.keep_here(self.lines[2]["id"])
        data = dict(self.state.translations)
        with patch.object(fill.local_qwen, "probe", return_value=(True, "ok")), \
                patch.object(fill, "_translate_batch", side_effect=lambda texts, **kw: ["好的"] * len(texts)), \
                patch.object(fill.local_qwen, "translate_chat") as chat:
            fill.translate_mapping(data, self.work / "translations.json")
            for options in [{}, {"leftover_only": True}, {"rewrite": True}, {"engine": "mt"}]:
                data["いいよ"] = ""
                fill.translate_mapping(data, self.work / "translations.json", **options)
            chat.assert_not_called()

    def test_changed_source_or_box_does_not_rebind(self):
        self.state.edit(self.lines[0]["id"], "好啊")
        self.state.edit(self.lines[2]["id"], "好吧")
        self.page("b", "#123456", ["行きますか？", "いいよ"])
        file = self.work / "ocr_sidecars/a_translations.txt"
        file.write_text(file.read_text("utf8").replace("20,90", "12,90").replace("20,131", "12,131"), "utf8")
        self.reopen()
        self.assertEqual([r["translation"] for r in self.lines], ["好", "好", "好"])
        self.assertEqual(len(self.state.unmatched), 2)
        self.assertFalse(self.state.memory_records())

    def test_replaced_page_in_open_review_cannot_change_or_drop_its_existing_edit(self):
        first, _, second = self.lines
        key = second["id"]
        source = self.work / "typeset_in/b.png"
        original = source.read_bytes()
        for action in ("edit", "keep_here", "protect_here", "revert"):
            with self.subTest(action=action):
                source.write_bytes(original)
                self.state.edit(key, "第二页手改", note="保留此稿")
                before = self.state.review_path.read_bytes()
                Image.new("RGB", (360, 420), "navy").save(source)
                with self.assertRaisesRegex(ValueError, "原图"):
                    if action == "edit":
                        self.state.edit(key, "另一页的新译")
                    else:
                        getattr(self.state, action)(key)
                self.assertEqual(self.state.review_path.read_bytes(), before)
        self.state.edit(first["id"], "第一页手改")
        self.reopen()
        self.assertIn(key, self.state.unmatched)
        self.assertEqual(self.state.unmatched[key]["translation"], "第二页手改")
        self.assertEqual(self.lines[-1]["translation"], "好")
        source.write_bytes(original)
        self.reopen()
        self.assertEqual([r["translation"] for r in self.lines], ["第一页手改", "好", "第二页手改"])
        self.assertEqual(self.lines[-1]["note"], "保留此稿")
        self.assertFalse(self.lines[-1]["pinned"])

    def test_renumber_during_edit_requires_refresh_before_recording_the_new_origin(self):
        key = self.lines[-1]["id"]
        path = self.work / "ocr_sidecars/b_translations.txt"
        path.write_text(path.read_text("utf8").replace("-- 2 --", "-- 7 --"), "utf8")
        with self.assertRaisesRegex(ValueError, "框号"):
            self.state.edit(key, "新编号时确认")
        self.reopen()
        self.assertEqual(self.lines[-1]["id"], key)
        self.state.edit(key, "新编号时确认")
        self.reopen()
        entry, = self.state.memory_records()
        self.assertEqual(entry["origin"]["position"], {"file": "b.png", "page_number": 2, "box_number": 7})

    def test_ocr_enumeration_change_keeps_exact_positions_and_pinned_chinese(self):
        a, b, c = self.lines
        self.state.edit(a["id"], "好啊")
        self.state.edit(b["id"], "没关系")
        self.state.protect_here(c["id"])
        f = self.work/"ocr_sidecars/a_translations.txt"
        header, boxes = f.read_text("utf8").split("\n",2)[1:]
        f.write_text(header + "\n" + "\n\n".join(reversed(boxes.strip().split("\n\n"))), "utf8")
        self.reopen()
        self.assertEqual([r["translation"] for r in self.lines], ["好啊", "没关系", "好"])
        self.assertEqual(len(self.state.memory_records()), 2)
        self.assertTrue(self.lines[2]["locked"])
        self.assertFalse(self.state.unmatched)
        self.assertFalse(self.state.pending("b.png"))

    def test_external_change_prevents_overwrite_and_rebuild(self):
        self.state.edit(self.lines[0]["id"], "好啊")
        dest = self.work / "out/a.png"
        Image.new("RGB", (360, 420), "#abcdef").save(dest)
        changed = dest.read_bytes()
        self.reopen()
        with self.assertRaisesRegex(ValueError, "外部|工具外"):
            self.state.preview("a.png")
        self.assertEqual(dest.read_bytes(), changed)
        self.assertIn("a.png", review.protected_pages(self.work))

    def test_preview_keeps_untouched_page_and_original_then_revert_byte_exact(self):
        self.automatic_output()
        dest, original = self.work / "out/a.png", self.work / "typeset_in/a.png"
        prior, source = dest.read_bytes(), original.read_bytes()
        other = (self.work / "out/b.png").read_bytes()
        self.state.keep_here(self.lines[0]["id"])
        image = self.state.preview("a.png")
        self.assertEqual(prior, dest.read_bytes())
        self.state.commit_preview(image)
        self.assertIn("a.png", review.protected_pages(self.work))
        self.reopen()
        self.state.revert(self.lines[0]["id"])
        self.state.commit_preview(self.state.preview("a.png"))
        self.assertEqual(dest.read_bytes(), prior)
        self.assertEqual(original.read_bytes(), source)
        self.assertEqual((self.work / "out/b.png").read_bytes(), other)
        self.assertNotIn("a.png", review.protected_pages(self.work))

    def test_new_automatic_edition_after_revert_gets_its_own_restore_point(self):
        self.automatic_output()
        dest = self.work / "out/a.png"
        source = self.work / "typeset_in/a.png"
        snapshots = []
        for color in ("#c2eefa", "#ffeec2"):
            self.assertNotIn("a.png", review.protected_pages(self.work))
            Image.new("RGB", (360, 420), color).save(dest)
            review.record_outputs(self.work, [source])
            snapshots.append(dest.read_bytes())
            self.reopen()
            self.state.keep_here(self.lines[0]["id"])
            self.state.commit_preview(self.state.preview("a.png"))
            self.assertNotEqual(dest.read_bytes(), snapshots[-1])
            self.reopen()
            self.state.revert(self.lines[0]["id"])
            self.state.commit_preview(self.state.preview("a.png"))
            self.assertEqual(dest.read_bytes(), snapshots[-1])
        self.assertNotEqual(*snapshots)

    def test_partial_retypeset_retires_only_the_replaced_pages_context_receipts(self):
        first, _, second = (r["id"] for r in self.lines)
        self.state.state["initial_context"] = {
            first: {"base": "好", "translation": "好呀"},
            second: {"base": "好", "translation": "没事"},
        }
        self.state.save()
        source = self.work / "typeset_in"
        review.record_outputs(self.work, [source / "a.png", source / "b.png"],
                              matches={first: "好呀", second: "没事"})
        self.reopen()
        self.assertEqual([r["translation"] for r in self.lines], ["好呀", "好", "没事"])
        table = self.work / "translations.json"
        original = table.read_bytes()
        table.write_text(json.dumps({**self.state.translations, "いいよ": "行呀"}), "utf8")
        Image.new("RGB", (360, 420), "navy").save(self.work / "out/b.png")
        review.record_outputs(self.work, [source / "b.png"], matches={})
        self.reopen()
        self.assertEqual((self.lines[0]["translation"], self.lines[-1]["translation"]), ("好呀", "行呀"))
        table.write_bytes(original)
        self.reopen()
        self.assertTrue(self.lines[0]["contextual"])
        self.assertFalse(self.lines[-1]["contextual"])
        self.assertEqual([r["translation"] for r in self.lines], ["好呀", "好", "行呀"])
        self.assertIn("待核", "".join(self.lines[-1]["warnings"]))

    def test_portable_unknown_word_is_local_to_one_box_and_distinct_from_known_empty(self):
        unknown, known, empty = (r["id"] for r in self.lines)
        matches = {unknown: "好呀", known: "没关系"}
        self.state.state["initial_context"] = {k: {"base": "好", "translation": v} for k, v in matches.items()}
        self.state.save()
        source = self.work / "typeset_in"
        review.record_outputs(self.work, [source / "a.png", source / "b.png"], matches=matches)
        self.reopen()
        self.assertTrue(self.lines[0]["contextual"])
        state = self.state.state
        state["portable"] = True
        words = state["automatic_text"]
        words[self.state.pages["a.png"]["hash"]]["words"][unknown] = None
        words[self.state.pages["b.png"]["hash"]]["words"][empty] = ""
        self.state.save()
        self.reopen()
        reference, contextual, blank = self.lines
        self.assertEqual([r["translation"] for r in self.lines], ["好", "没关系", ""])
        self.assertEqual([r["global_translation"] for r in self.lines], ["好"] * 3)
        self.assertFalse(reference["contextual"])
        self.assertIn("待核", "".join(reference["warnings"]))
        self.assertEqual((contextual["contextual"], contextual["warnings"]), (True, []))
        self.assertEqual(blank["warnings"], ["待翻译"])
        self.assertFalse(any(self.state.pending(page) for page in self.state.pages))
        self.state.protect_here(known)
        self.assertFalse(self.state.pending("a.png"))
        self.state.edit(unknown, "好")
        self.state.edit(empty, "好")
        self.reopen()
        self.assertEqual([r["translation"] for r in self.lines], ["好", "没关系", "好"])
        self.assertEqual([r["status"] for r in self.lines], ["needs_review", "translated", "translated"])
        self.assertTrue(self.state.pending("a.png") and self.state.pending("b.png"))
        self.state.revert(unknown)
        self.reopen()
        self.assertEqual(self.state.state["automatic_text"], words)
        self.assertFalse(self.state.pending("a.png"))
        self.assertTrue(self.lines[1]["pinned"])
        self.assertTrue(self.state.pending("b.png"))

    def test_changed_restore_source_never_overwrites_the_page(self):
        dest = self.work / "out/a.png"
        self.state.keep_here(self.lines[0]["id"])
        self.state.commit_preview(self.state.preview("a.png"))
        old = dest.read_bytes()
        backup, = (self.work / "图片复核原版").glob("*.original")
        backup.write_bytes(b"different content")
        self.reopen()
        self.state.revert(self.lines[0]["id"])
        with self.assertRaisesRegex(ValueError, "备份有外部修改"):
            self.state.preview("a.png")
        self.assertEqual(dest.read_bytes(), old)

    def test_no_cross_work_or_ambiguous_duplicate_or_stale_preview(self):
        self.state.keep_here(self.lines[0]["id"])
        preview = self.state.preview("a.png")
        self.state.edit(self.lines[1]["id"], "没事啦")
        with self.assertRaises(ValueError):
            self.state.commit_preview(preview)
        other = self.work.parent / "different"
        shutil.copytree(self.work, other)
        with self.assertRaises(ValueError):
            review.ImageReview(other)
        self.page("extra", "#eeeeee", ["行きますか？", "いいよ", "すみません", "いいよ"])
        self.reopen()
        self.assertFalse(self.state.memory_records())
        self.assertTrue(self.state.unmatched)

    def test_jpeg_output_exports_png_without_changing_output_or_unedited_pixels(self):
        target = self.work / "out/a.png"
        # Sniff the actual file format, including files whose extension lies.
        Image.new("RGB", (360,420), "#202020").save(target,format="JPEG")
        self.state.review_path.unlink()
        self.reopen()
        original = target.read_bytes()
        key = self.lines[0]["id"]
        self.state.keep_here(key)
        preview = self.state.preview("a.png")
        self.assertTrue(preview.copy_only)
        receipt = self.state.review_path.read_bytes()
        copied = self.state.commit_preview(preview)
        self.assertEqual(copied.parent, self.work / "复核导出")
        self.assertEqual(copied.suffix, ".png")
        with Image.open(target) as before, Image.open(copied) as after:
            self.assertEqual(after.format,"PNG")
            self.assertEqual(before.getpixel((330,330)),after.getpixel((330,330)))
            self.assertNotEqual(before.getpixel((40,100)),after.getpixel((40,100)))
        self.assertEqual(self.state.commit_preview(preview),copied)
        copied.write_bytes(b"manual")
        second = self.state.commit_preview(preview)
        self.assertNotEqual(copied,second)
        self.assertEqual(copied.read_bytes(),b"manual")
        self.assertEqual(self.state.review_path.read_bytes(),receipt)
        self.assertTrue(self.state.pending("a.png"))
        self.state.revert(key)
        with self.assertRaisesRegex(ValueError, "过期"):
            self.state.commit_preview(preview)
        self.assertEqual(target.read_bytes(),original)
        self.assertFalse(self.state.pending("a.png"))

    def test_preview_rejects_stale_mit_pixels_for_a_changed_translation(self):
        """A receipt is insufficient when the actual target bubble keeps old ink."""
        source, target = self.work / "typeset_in/a.png", self.work / "out/a.png"
        Image.new("RGB", (360, 420), "white").save(source)
        stale = Image.new("RGB", (360, 420), "white")
        ImageDraw.Draw(stale).rectangle((25, 95, 85, 125), fill="black")
        stale.save(target)
        review.record_outputs(self.work, [source])
        self.reopen()
        key = self.lines[0]["id"]
        self.state.edit(key, "新的译文")
        rendered = self.work / "stale-render.png"
        stale.save(rendered)
        with patch.object(self.state, "_render", return_value=(rendered, [{"id": key, "translation": "新的译文"}])):
            with self.assertRaisesRegex(ValueError, "没有写入目标框"):
                self.state.preview("a.png")

    def test_preview_rejects_neighbour_noise_without_target_bubble_change(self):
        source, target = self.work / "typeset_in/a.png", self.work / "out/a.png"
        Image.new("RGB", (360, 420), "white").save(source)
        old = Image.new("RGB", (360, 420), "white")
        ImageDraw.Draw(old).rectangle((25, 95, 85, 125), fill="black")
        old.save(target)
        review.record_outputs(self.work, [source])
        self.reopen()
        key = self.lines[0]["id"]
        self.state.edit(key, "新的译文")
        rendered = old.copy()
        # It is inside the padded replacement area, but outside the requested OCR box.
        rendered.putpixel((100, 110), (255, 0, 0))
        ImageDraw.Draw(rendered).rectangle((25, 98, 32, 105), fill="#010101")
        rendered_path = self.work / "neighbour-noise.png"
        rendered.save(rendered_path)
        with patch.object(self.state, "_render", return_value=(rendered_path, [{"id": key, "translation": "新的译文"}])):
            with self.assertRaisesRegex(ValueError, "没有写入目标框"):
                self.state.preview("a.png")

    def test_preview_allows_substantive_changed_pixels_in_a_jpeg_export(self):
        source, target = self.work / "typeset_in/a.png", self.work / "out/a.png"
        Image.new("RGB", (360, 420), "white").save(source)
        old = Image.new("RGB", (360, 420), "#202020")
        old.save(target, format="JPEG")
        review.record_outputs(self.work, [source])
        self.reopen()
        key = self.lines[0]["id"]
        self.state.edit(key, "新的译文")
        rendered = old.copy()
        ImageDraw.Draw(rendered).rectangle((25, 95, 85, 125), fill="white")
        rendered_path = self.work / "changed-render.png"
        rendered.save(rendered_path)
        with patch.object(self.state, "_render", return_value=(rendered_path, [{"id": key, "translation": "新的译文"}])):
            preview = self.state.preview("a.png")
        self.assertTrue(preview.copy_only)
        exported = self.state.commit_preview(preview)
        with Image.open(target) as before, Image.open(exported) as after:
            self.assertNotEqual(before.crop((20, 90, 90, 131)).tobytes(),
                                after.crop((20, 90, 90, 131)).tobytes())

    def test_review_keeps_original_box_number_after_a_missing_coordinate(self):
        """The second balloon is still MIT box 7, even if box 4 has no coordinates."""
        path = self.work / "ocr_sidecars/b_translations.txt"
        self.state.edit(self.lines[-1]["id"], "好啊")
        path.write_text(path.read_text("utf8").replace(
            "-- 2 --", "-- 4 --\ntext:  トン\ntrans: \n-- 7 --"), "utf8")
        self.reopen()
        row = self.lines[-1]
        self.assertEqual((row.get("box_number"), row["translation"]), (7, "好啊"))
        self.assertEqual(self.state.pages["b.png"]["unlocated"], [{"number": 4, "source": "トン"}])
        self.assertFalse(self.state.unmatched)

    def test_coordinate_reader_uses_latest_complete_group_and_multiline(self):
        sample = "\n[a.png]\n-- 1 --\ntext:  旧\ntrans: \ncoords: [1, 2, 3, 2, 3, 4, 1, 4]\n"
        sample += "\n[a.png]\n-- 1 --\ntext:  いいよ\ntrans: \ncoords: [20,5,40,5,40,22,20,22]\ncoords: [20,25,40,25,40,42,20,42]\n"
        self.assertEqual(review.read_boxes(sample), [{"source": "いいよ", "box": [20, 5, 40, 42]}])

    def test_repeated_automatic_typeset_never_stages_protected_pages(self):
        self.automatic_output()
        import typeset_ocr_local as typeset
        self.state.edit(self.lines[0]["id"], "不用啦")
        expected = (self.work / "out/a.png").read_bytes()
        invoked = []
        def fake(root, src, dest):
            invoked.extend(sorted(p.name for p in src.glob("*.png")))
            for file in src.glob("*.png"):
                Image.new("RGB",(360,420),"red").save(dest/file.name)
            return 0
        with patch("sys.argv",["typeset_ocr_local.py",str(self.work)]), patch.object(typeset, "run_mit_folder", fake), \
             patch.object(typeset,"after_mit_passes"), patch("bubble_recall_local.restore_source_art") as restore:
            self.assertEqual(typeset.main(),0)
        self.assertEqual(invoked,["b.png","c.png"])
        self.assertEqual(set(restore.call_args.args[1]),{"b","c"})
        self.assertEqual(expected,(self.work / "out/a.png").read_bytes())
        self.assertEqual(review.protected_pages(self.work), {"a.png"})

    def test_changed_input_is_detected_before_copying_over_a_saved_page(self):
        import ocr_extract_local as ocr
        self.state.edit(self.lines[0]["id"], "不用啦")
        old = (self.work / "typeset_in/a.png").read_bytes()
        source = self.work / "input"
        source.mkdir()
        Image.new("RGB", (360,420), "red").save(source / "a.png")
        with patch("sys.argv",["ocr_extract_local.py","--missing-only",str(source),str(self.work)]), \
             patch("local_qwen.probe",return_value=(True,"busy")):
            self.assertNotEqual(ocr.main(),0)
        self.assertEqual((self.work / "typeset_in/a.png").read_bytes(),old)
