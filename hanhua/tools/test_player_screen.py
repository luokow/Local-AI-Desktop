"""Regression tests for screenshot-to-dialogue lookup.

The expected matches are hand-checked Chinese dialogue strings.  OCR is the
only external boundary and is replaced here, so no model or game process runs.
"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image


class PlayerScreenTests(unittest.TestCase):
    def _image(self, folder: str) -> Path:
        path = Path(folder) / "screen.png"
        Image.new("RGB", (180, 100), "white").save(path)
        return path

    def test_locates_translation_when_screen_shows_resolved_name_not_control_code(self):
        import player_screen

        rows = [
            {"id": "event:1", "message": r"\c[2]【\N[1]】\c[0]\n\msgev[2]少爷，您回来了。",
             "translation": r"\c[2]【\N[1]】\c[0]\n\msgev[2]少爷，您回来了。", "source": "お帰りなさいませ。"},
            {"id": "event:2", "message": "晚餐已经准备好了。", "translation": "晚餐已经准备好了。", "source": "夕食の準備ができました。"},
        ]
        with tempfile.TemporaryDirectory() as folder, patch("vision_ocr._detect", return_value=[
            {"raw_text": "艾莉丝\n少爷，您回来了", "box": [8, 8, 160, 42]},
        ]):
            shot, hits, ranked = player_screen.locate(self._image(folder), rows)
            shot.check_current()

        self.assertEqual(hits[0]["text"], "艾莉丝\n少爷，您回来了")
        self.assertEqual(ranked[0][0], "event:1")
        self.assertGreaterEqual(ranked[0][1], 0.75)

    def test_keeps_duplicate_and_nearby_candidates_for_human_choice(self):
        import player_screen

        rows = [
            {"id": "first", "message": "请先在这里等我回来。", "translation": "请先在这里等我回来。", "source": "ここで待っていて。"},
            {"id": "second", "message": "请先在这里等我回来。", "translation": "请先在这里等我回来。", "source": "ここで待っていて。"},
            {"id": "near", "message": "请在这里等我一下。", "translation": "请在这里等我一下。", "source": "少し待って。"},
        ]
        with tempfile.TemporaryDirectory() as folder, patch("vision_ocr._detect", return_value=[
            {"text": "请先在这里等我回来", "box": [8, 8, 160, 42]},
        ]):
            _, _, ranked = player_screen.locate(self._image(folder), rows)

        self.assertEqual([item[0] for item in ranked[:2]], ["first", "second"])
        self.assertEqual(ranked[0][1], ranked[1][1])
        self.assertIn("near", [item[0] for item in ranked])

    def test_short_or_unrelated_ocr_is_not_ranked_as_dialogue(self):
        import player_screen

        rows = [
            {"id": "one", "message": "请先在这里等我回来。", "translation": "请先在这里等我回来。", "source": "ここで待っていて。"},
        ]
        with tempfile.TemporaryDirectory() as folder, patch("vision_ocr._detect", return_value=[
            {"text": "菜单", "box": [8, 8, 60, 42]},
        ]):
            _, _, ranked = player_screen.locate(self._image(folder), rows)

        self.assertEqual(ranked, [])


if __name__ == "__main__":
    unittest.main()
