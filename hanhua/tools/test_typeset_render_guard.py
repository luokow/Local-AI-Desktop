import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from PIL import Image, ImageDraw

import bubble_recall_local as recall
import typeset_ocr_local as typeset


class ConfirmedHeldRegionsTests(unittest.TestCase):
    def _page(self, root: Path, stem: str = "page") -> None:
        folder = root / "typeset_in"
        folder.mkdir()
        Image.new("RGB", (140, 140), "white").save(folder / f"{stem}.png")

    def _sidecar(self, root: Path, text: str, stem: str = "page") -> None:
        (root / "ocr_dump").mkdir()
        (root / "ocr_dump" / f"{stem}_translations.txt").write_text(
            f"-- 1 --\ntext:  {text}\ntrans: \ncoords: [10,20,40,20,40,100,10,100]\n",
            encoding="utf-8",
        )

    def test_fullwidth_uncertain_reading_does_not_hold_translated_primary(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            self._page(root)
            self._sidecar(root, "APTマンです！")
            rules = {"page": [
                {"keys": ["ＡＰＴマンです！"], "box": [9, 19, 41, 101]},
                {"keys": ["読めない候補"], "box": [80, 20, 110, 100]},
            ]}
            self.assertEqual(
                typeset.confirmed_held_regions(root, rules, {"APTマンです！": "我是 APT Man！"}),
                {"page": [rules["page"][1]]},
            )

    def test_untranslated_primary_reading_stays_held(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            self._page(root)
            self._sidecar(root, "APTマンです！")
            rules = {"page": [{"keys": ["ＡＰＴマンです！"], "box": [9, 19, 41, 101]}]}
            self.assertEqual(typeset.confirmed_held_regions(root, rules, {"APTマンです！": ""}), rules)

    def test_hash_matched_retry_sidecar_is_used_when_normal_sidecars_are_absent(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            self._page(root)
            retry = root / "ocr_retry_in"
            retry.mkdir()
            shutil.copyfile(root / "typeset_in" / "page.png", retry / "page.png")
            (retry / "page_translations.txt").write_text(
                "-- 1 --\ntext:  APTマンです！\ntrans: \n"
                "coords: [10,20,40,20,40,100,10,100]\n",
                encoding="utf-8",
            )
            rules = {"page": [{"keys": ["ＡＰＴマンです！"], "box": [9, 19, 41, 101]}]}
            self.assertEqual(
                typeset.confirmed_held_regions(root, rules, {"APTマンです！": "我是 APT Man！"}),
                {},
            )


class RestorePrimaryDialogueTests(unittest.TestCase):
    def _write_page(self, root: Path, text: str, *, source_pixel, output_pixel) -> None:
        (root / "typeset_in").mkdir()
        (root / "out").mkdir()
        (root / "ocr_dump").mkdir()
        original = Image.new("RGB", (160, 160), "white")
        ImageDraw.Draw(original).rectangle([20, 20, 100, 130], fill=source_pixel)
        original.save(root / "typeset_in" / "page.png")
        rendered = original.copy()
        ImageDraw.Draw(rendered).rectangle([20, 20, 100, 130], fill=output_pixel)
        rendered.save(root / "out" / "page.png")
        (root / "ocr_dump" / "page_translations.txt").write_text(
            f"-- 1 --\ntext:  {text}\ntrans: \ncoords: [20,20,100,20,100,130,20,130]\n",
            encoding="utf-8",
        )

    def test_translated_primary_repeated_dialogue_is_not_restored(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            self._write_page(root, "あー良かった良かった", source_pixel=(20, 20, 20), output_pixel=(20, 200, 20))
            (root / "translations.json").write_text(
                json.dumps({"あー良かった良かった": "啊——太好了太好了"}, ensure_ascii=False), encoding="utf-8"
            )
            self.assertEqual(recall.restore_source_art(root, ["page"], generated={"page.png"}), 0)
            self.assertEqual(Image.open(root / "out" / "page.png").getpixel((50, 60)), (20, 200, 20))

    def test_numeric_art_does_not_lose_its_separate_protection(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            self._write_page(root, "第3章", source_pixel=(20, 20, 20), output_pixel=(20, 200, 20))
            (root / "translations.json").write_text(
                json.dumps({"第3章": "第三章"}, ensure_ascii=False), encoding="utf-8"
            )
            recall.restore_source_art(root, ["page"], generated={"page.png"})
            with Image.open(root / "out" / "page.png") as result:
                self.assertEqual(result.getpixel((50, 60)), (20, 20, 20))

    def test_recognised_short_sfx_is_still_restored(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            self._write_page(root, "ドン", source_pixel=(20, 20, 20), output_pixel=(20, 200, 20))
            (root / "translations.json").write_text(
                json.dumps({"ドン": "轰"}, ensure_ascii=False), encoding="utf-8"
            )
            self.assertEqual(recall.restore_source_art(root, ["page"], generated={"page.png"}), 1)
            self.assertEqual(Image.open(root / "out" / "page.png").getpixel((50, 60)), (20, 20, 20))


if __name__ == "__main__":
    unittest.main()
