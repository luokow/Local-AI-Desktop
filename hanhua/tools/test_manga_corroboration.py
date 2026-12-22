"""A corroborated gap may change a fresh query, never the original OCR key."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image, ImageDraw
import bubble_recall_local as br
import manga_assist as ma
from vision_ocr import BatchReader


class Reading(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        page_dir = self.work / "typeset_in"
        page_dir.mkdir()
        self.img = page_dir / "sheet.png"
        image = Image.new("RGB", (300,180), "white")
        pen = ImageDraw.Draw(image)
        for x in range(22,220,22):
            pen.rectangle((x,28,x+12,52),outline="black",width=3)
        image.save(self.img)
        self.old = "明日の朝に来てください"
        self.better = "明日の朝に学校に来てください"
        self.info = page_dir / "sheet_translations.txt"
        self.info.write_text(f"-- 1 --\ntext: {self.old}\ntrans:\ncoords: [18, 21, 245, 21, 245, 61, 18, 61]\n",encoding="utf8")
        self.model = self.work / "models" / ma.HAYAI / "model.safetensors"
        self.model.parent.mkdir(parents=True)
        self.model.touch()

    def run_ocr(self,ocr):
        hit = dict(cls_id=2, cls="text_free", score=.97, xyxy=[17,20,246,63])
        with (patch.object(br,"pack_root",return_value=self.work),
              patch.object(br,"ensure_model",return_value=self.model),
              patch.object(br,"_session",return_value=object()),
              patch.object(br,"detect_image",return_value=[hit]),
              patch.object(br,"_ocr_engine",return_value=lambda crop:self.better),
              patch.object(BatchReader,"read_output",return_value=[]),
              patch.object(BatchReader,"__call__",return_value=[ocr])):
            return br.recall_pages(self.work)["sheet"]

    def test_extra_phrase_must_be_confirmed_at_the_same_position(self):
        result = self.run_ocr(self.better)
        self.assertTrue(result.get("confirmed_readings"), result)
        self.assertEqual(ma.corrected_sources(self.work,{self.old}),{self.old:self.better})
        self.assertEqual(ma.corrected_sources(self.work,set()),{})
        self.assertIn(self.old,self.info.read_text("utf8"))
        (self.work/"图片复核.json").write_text("{}",encoding="utf8")
        self.assertEqual(ma.corrected_sources(self.work,{self.old}),{})

    def test_recurrent_kana_spelling_needs_confirmation_from_a_new_reader(self):
        self.old = "ミャット先生はどこ"
        self.better = "ミャット先生はどこ"
        self.info.write_text(f"-- 1 --\ntext: {self.old}\ntrans:\ncoords: [18,21,245,21,245,61,18,61]\n",encoding="utf8")
        self.info.with_name("sheet_ocr.json").write_text(json.dumps([{"text":self.old}]),encoding="utf8")
        for n, text in enumerate(["ミュット先生です","あのミュット君を待とう"]):
            page = self.img.parent/f"earlier{n}.png"
            page.write_bytes(self.img.read_bytes())
            page.with_name(page.stem+"_ocr.json").write_text(json.dumps([{"text":text}]),encoding="utf8")
        self.run_ocr("ミュット先生はどこ")
        self.assertEqual(ma.corrected_sources(self.work,{self.old}),{self.old:"ミュット先生はどこ"})

    def test_no_new_claim_on_conflict_or_stale_coordinates(self):
        self.assertFalse(self.run_ocr("あした天気になれ").get("confirmed_readings"))
        self.assertEqual(ma.corrected_sources(self.work,{self.old}),{})

    def test_recheck_split_warning_requires_matching_predicate_and_one_word(self):
        from unittest.mock import Mock
        src = "登録するまでフアイルを開くこと"
        target = "登録するまでファイルを開くこと"
        tail = "ができません！"
        self.info.write_text(
            f"-- 1 --\ntext: {src}\ntrans:\ncoords: [18,21,245,21,245,82,18,82]\n"
            f"-- 2 --\ntext: {tail}\ntrans:\ncoords: [20,80,95,80,95,103,20,103]\n",
            encoding="utf8")
        extra = [{"text":target+tail,"xyxy":[15,18,246,105]}]
        reader = Mock()
        image = Image.open(self.img).convert("RGB")
        def decide(guess, mapping=None):
            reader.read.return_value=guess
            return ma.confirm_gaps(self.work,self.img,image,extra,reader,mapping or {})
        self.assertEqual(decide(target+tail)[0]["reading"],target)
        self.assertEqual(decide(target+"ができます！"),[])
        self.assertEqual(decide(target+tail,{tail:"不允许"}),[])

    def test_repeat_key_on_another_page_must_not_share_a_correction(self):
        self.run_ocr(self.better)
        (self.img.parent/"new.png").write_bytes(self.img.read_bytes())
        (self.img.parent/"new_translations.txt").write_bytes(self.info.read_bytes())
        self.assertEqual(ma.corrected_sources(self.work,{self.old}),{})
