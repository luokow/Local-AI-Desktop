"""Fresh comic tasks. Keep model outputs independent of the expected ledger."""
import json
import io
import os
import runpy
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

import bubble_recall_local as recall
import manga_detail
import manga_assist
import vision_ocr


class LocalReaders(unittest.TestCase):
    def test_workers_share_original_models_outside_the_scripts(self):
        with tempfile.TemporaryDirectory(prefix="离线 模型 ") as name:
            root = Path(name).resolve()
            detector = root / "models" / "detection" / recall.MODEL_NAME
            hayai = root / "models" / manga_assist.HAYAI
            hayai.mkdir(parents=True)
            (hayai / "model.safetensors").touch()
            with patch.dict(os.environ, {"HANHUA_PACK_ROOT": str(root), "HANHUA_RTDETR_ONNX": ""}):
                with self.subTest("bubble detector"):
                    self.assertEqual(recall.default_model_path(), detector)
                    self.assertTrue(manga_assist.HayaiReader(recall.pack_root()).enabled)
                with self.subTest("offline reader subprocess"), patch.object(manga_assist, "load_hayai") as load, \
                        patch.object(sys, "argv", [vision_ocr.__file__, "--hayai"]), \
                        patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO())):
                    runpy.run_path(vision_ocr.__file__, run_name="__main__")
                    load.assert_called_once_with(hayai)
                override = root / "explicit.onnx"
                os.environ["HANHUA_RTDETR_ONNX"] = str(override)
                self.assertEqual(recall.default_model_path(), override)
            with patch.dict(os.environ, {"HANHUA_PACK_ROOT": "", "HANHUA_RTDETR_ONNX": ""}):
                self.assertEqual(recall.pack_root(), Path(recall.__file__).resolve().parents[1])


class SupplementalReading(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.work = self.root / "work"
        src = self.work / "typeset_in"
        src.mkdir(parents=True)
        self.page = src / "sign.png"
        im = Image.new("RGB", (250, 160), "white")
        pen = ImageDraw.Draw(im)
        for x in range(16, 140, 22):
            pen.rectangle((x, 32, x+14, 60), outline="black", width=3)
        im.save(self.page)
        self.box = [10, 24, 150, 72]
        self.hit = dict(cls_id=2, cls="text_free", score=.97, xyxy=self.box)
        self.evidence = dict(box=self.box, text="生徒会室", confidence=.98, recheck="agrees", reasons=[])
        self.model = self.root / "models/hayai-ocr-v2.7-supernova/model.safetensors"
        self.model.parent.mkdir(parents=True)
        self.model.touch()
        self.table = self.work / "translations.json"
        self.table.write_text('{"図書室":"图书室"}', encoding="utf8")

    def extract(self, answer):
        with (patch.object(recall, "pack_root", return_value=self.root),
              patch.object(recall, "ensure_model", return_value=self.model),
              patch.object(recall, "_session", return_value=object()),
              patch.object(recall, "detect_image", return_value=[self.hit]),
              patch.object(recall, "_ocr_engine", return_value=lambda crop:"土徒会室"),
              patch.object(vision_ocr.BatchReader, "read_output", return_value=[self.evidence]),
              patch.object(vision_ocr.BatchReader, "__call__", side_effect=answer)):
            recall.recall_pages(self.work)
        return json.loads((self.work/"bubble_recall.json").read_text("utf8"))["sign"]["regions"][0]

    def test_fresh_supplement_resolves_only_with_independent_confident_reading(self):
        # Existing Manga OCR confused 土 and 生. The local reread and Hayai both read 生.
        row = self.extract(lambda *_: ["生徒会室"])
        self.assertEqual({"図書室":"图书室", "生徒会室":""}, json.loads(self.table.read_text("utf8")))
        self.assertEqual("土徒会室", row["manga_reading"])
        self.assertEqual("生徒会室", row["text"])
        self.assertFalse(recall.needs_confirmation(row))
        self.assertEqual(0, recall.merge_cached_recall_keys(self.work))

    def test_faint_single_or_ambiguous_evidence_keeps_original(self):
        self.evidence["confidence"] = .81
        row = self.extract(lambda *_: self.fail("no strong independent evidence"))
        self.assertTrue(recall.needs_confirmation(row))
        self.assertEqual("土徒会室", row["text"])
        self.assertEqual({"図書室":"图书室"}, json.loads(self.table.read_text("utf8")))
        self.assertEqual(row, self.extract(lambda *_: self.fail("reopened cached crop")))

    def test_no_model_timeout_and_old_work_preserve_prior_decisions(self):
        for mode in ("timeout", "old", "reviewed", "existing_output", "missing"):
            with self.subTest(mode=mode):
                (self.work/"bubble_recall.json").unlink(missing_ok=True)
                original = {"土徒会室":"之前的译文"} if mode == "old" else {"図書室":"图书室"}
                self.table.write_text(json.dumps(original),encoding="utf8")
                if mode == "missing":
                    self.model.unlink()
                if mode == "reviewed":
                    (self.work/"图片复核.json").write_text("{}",encoding="utf8")
                if mode == "existing_output":
                    (self.work/"out").mkdir()
                    (self.work/"out"/"sign.png").write_bytes(self.page.read_bytes())
                fail = ValueError("timeout") if mode == "timeout" else AssertionError(mode)
                row = self.extract(fail)
                self.assertEqual("土徒会室",row["text"])
                self.assertTrue(recall.needs_confirmation(row))
                self.assertEqual(original,json.loads(self.table.read_text("utf8")))
                (self.work/"图片复核.json").unlink(missing_ok=True)
                (self.work/"out"/"sign.png").unlink(missing_ok=True)

    def test_review_disagreement_adds_alternative_without_changing_adoption(self):
        worker = manga_detail.ComicWorker()
        worker.model = lambda image: "土徒会室"
        with (patch.object(recall,"pack_root",return_value=self.root),
              patch("manga_assist.load_hayai",return_value=lambda image:"生徒会室") as load):
            with Image.open(self.page) as image:
                same, = worker.compare_crop(image,[dict(text="土徒会室")])
                load.assert_not_called()
                self.assertNotIn("hayai_reading",same)
                for ordinary in ("", "土徒会至"):
                    row, = worker.compare_crop(image,[dict(text=ordinary)])
                    self.assertEqual("生徒会室",row.pop("hayai_reading"))
                    self.assertEqual(dict(manga_detail.compare(ordinary,"土徒会室"),vertical=False),row)
                load.assert_called_once()

    def test_broken_review_model_keeps_original_comparison_and_stops_retrying(self):
        worker = manga_detail.ComicWorker()
        worker.model = lambda image:"土徒会室"
        with (patch.object(recall,"pack_root",return_value=self.root),
              patch("manga_assist.load_hayai",side_effect=ValueError("damaged")) as load,
              Image.open(self.page) as image):
            for _ in range(2):
                row, = worker.compare_crop(image,[])
                self.assertEqual("土徒会室",row["comic"])
                self.assertFalse(row["supported"])
            load.assert_called_once()
