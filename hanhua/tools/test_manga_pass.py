"""Offline regression cases for the ordinary local image pipeline. No models required."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

import bubble_recall_local as recall
import fill_ocr_local as fill
import local_qwen as llm
import manga_assist
import manga_pass as review
import translation_memory
import typeset_ocr_local as typeset


class ManuscriptTests(unittest.TestCase):
    source = "先生、患者さんが待っています！"
    draft = "老师，病人在等！"
    corrected = "医生，病人在等！"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.table = self.root / "translations.json"
        self.ticket = self.root / review.PLAN
        self.page = self.root / "typeset_in" / "sheet.png"
        self.page.parent.mkdir()
        Image.new("RGB", (360, 300), "black").save(self.page)
        self.info = self.page.with_name("sheet_translations.txt")
        self.write_boxes(self.source)
        self.write_table("")
        env = patch.dict(os.environ, HANHUA_LOCAL_MODEL="sakura-galtransl-7b-v3-7", HANHUA_GLOSSARY="")
        env.start()
        self.addCleanup(env.stop)

    def write_boxes(self, *texts):
        rows = []
        for i, text in enumerate(texts):
            y = 20 + i * 50
            rows.append(f"-- {i+1} --\ntext: {text}\ntrans:\n"
                        f"coords: [20,{y},212,{y},212,{y+25},20,{y+25}]\n")
        self.info.write_text("".join(rows), encoding="utf8")

    def write_table(self, text):
        self.table.write_text(json.dumps({self.source: text}), encoding="utf8")

    def read(self):
        return json.loads(self.table.read_text(encoding="utf8"))[self.source]

    def start(self, **kwargs):
        def translate(lines, **_):
            return [self.draft] * len(lines)
        with (patch.object(llm, "probe", return_value=(True, "")),
              patch.object(fill, "_translate_batch", side_effect=translate)):
            fill.translate_mapping({self.source: self.read()}, self.table, **kwargs)

    def test_new_draft_once(self):
        self.start()
        self.assertEqual(self.read(), self.draft)
        with patch.object(review, "review", return_value={self.source: self.corrected}) as remote:
            for _ in range(2):
                review.apply(self.root, [self.page])
        remote.assert_called_once()
        self.assertEqual(self.read(), self.corrected)

    def test_timeout_keeps_draft_no_automatic_retry(self):
        self.start()
        with patch.object(review, "review", side_effect=TimeoutError) as remote:
            review.apply(self.root, [self.page])
            self.assertEqual(self.read(), self.draft)
            self.assertEqual(json.loads(self.ticket.read_text(encoding="utf8"))["state"], "started")
            self.write_table("保留手改")
            review.apply(self.root, [self.page])
        remote.assert_called_once()
        self.assertEqual(self.read(), "保留手改")

    def test_manual_change_during_review(self):
        self.start()
        def edit(*_):
            self.write_table("保留手改")
            return {self.source: self.corrected}
        with patch.object(review, "review", side_effect=edit), self.assertRaises(ValueError):
            review.apply(self.root, [self.page])
        self.assertEqual(self.read(), "保留手改")

    def test_edit_before_review(self):
        self.start()
        self.write_table("保留手改")
        with patch.object(review, "review") as remote:
            review.apply(self.root, [self.page])
        remote.assert_not_called()
        self.assertEqual(self.read(), "保留手改")

    def test_invalid_output(self):
        self.start()
        with patch.object(review, "review", return_value={self.source: "医生，来了5个病人！"}):
            review.apply(self.root, [self.page])
        self.assertEqual(self.read(), self.draft)
        self.assertFalse(review.usable(self.source, "译文：医生，病人在等！"))
        self.assertFalse(review.usable(self.source, "先生、患者です！"))

    def test_dictionary_and_duplicates(self):
        with patch.dict(os.environ, HANHUA_GLOSSARY="患者さん,病友"):
            self.start()
        self.assertFalse(self.ticket.exists())
        self.write_table("")
        self.write_boxes(self.source, self.source)
        # Repeated text also takes the per-position path, outside _translate_batch.
        with patch.object(llm, "translate_chat", return_value=[self.draft]):
            self.start()
        self.assertFalse(self.ticket.exists())

    def test_existing_output(self):
        out = self.root / "out"
        out.mkdir()
        (out / self.page.name).write_bytes(self.page.read_bytes())
        self.start()
        self.assertFalse(self.ticket.exists())

    def test_leftover_and_changed_only(self):
        self.start(leftover_only=True)
        self.assertFalse(self.ticket.exists())
        with (patch.object(sys, "argv", ["typeset", "--progress-jsonl", "--changed-only", str(self.root)]),
              patch.object(llm, "enable_progress"), patch.object(llm, "emit"),
              patch.object(typeset, "load_changed_keys", return_value={self.source}),
              patch.object(typeset, "select_changed_images", return_value=[self.page]),
              patch.object(typeset, "_render_batch", return_value={}) as render,
              patch.object(review, "apply") as consume):
            self.assertEqual(typeset.main(), 0)
            render.assert_called_once()
            consume.assert_not_called()

    def test_held_page_after_staging(self):
        self.start()
        with (patch.object(review.images, "protected_pages", return_value={self.page.name}),
              patch.object(review, "review") as remote):
            review.apply(self.root, [self.page])
        remote.assert_not_called()
        self.assertEqual(self.read(), self.draft)

    def test_tie_and_malformed_response(self):
        from unittest.mock import Mock
        for ballot in ('{"items":[{"id":0,"pick":"tie"}]}', '{"items":[', '{"items":[]}'):
            with self.subTest(ballot=ballot):
                session = Mock()
                session.ask.side_effect = [
                    '{"items":[]}',
                    json.dumps({"items":[{"id":0,"quote":"先生","zh":self.corrected}]}),
                    ballot,
                ]
                rows = [[0, self.source, self.source, self.draft]]
                self.assertEqual(review._ask(session, rows, self.source, 8192), {})
                self.assertEqual(session.ask.call_count, 3)

    def test_confirmed_reading_uses_pending_key_and_requires_unique_box(self):
        raw, better = "彼には言も言わない……", "彼には一言も言わない…"
        key = llm.repair_ocr_bang(raw)
        self.assertNotEqual(key, raw)
        self.write_boxes(raw)
        record = dict(source=raw, reading=better, corroboration=better, box=[20,20,212,45],
                      sha256=translation_memory.file_revision(self.page))
        records = {"sheet": dict(regions=[], confirmed_readings=[record])}
        (self.root / "bubble_recall.json").write_text(json.dumps(records), encoding="utf8")
        self.assertEqual(manga_assist.corrected_sources(self.root, {key}), {key: better})
        self.write_boxes(raw, key)
        self.assertEqual(manga_assist.corrected_sources(self.root, {key}), {})

    def test_quantity_label_in_translation_and_render(self):
        src = "加工材料75単位"
        self.write_boxes(src)
        out = self.root / "out"
        out.mkdir()
        dest = out / self.page.name
        for zh, keep in [("加工材料75单位", True), ("加工材料76单位", False),
                         ("加工材料75単位", False), ("", False), ("加工材料75单位过多", False)]:
            with self.subTest(zh=zh):
                self.assertEqual(llm.translation_ok(src, zh), keep)
                self.table.write_text(json.dumps({src: zh}), encoding="utf8")
                Image.new("RGB", (360, 300), "white").save(dest)
                recall.restore_source_art(self.root, generated={dest.name})
                with Image.open(dest) as result:
                    self.assertEqual(result.getpixel((40, 30)) == (255,255,255), keep)


if __name__ == "__main__":
    unittest.main()

