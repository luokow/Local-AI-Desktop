import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import unreal_pak
from test_unreal_text import make_table


class PakCoverageTests(unittest.TestCase):
    def test_unwritable_patch_priority_is_reported_before_translation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.locres"
            source.write_bytes(make_table("Start game"))
            pak = root / "Demo/Content/Paks/Game_1000_P.pak"
            files = [(pak, "Demo/Content/Localization/Game/en/Game.locres", source)]
            with patch.object(unreal_pak, "_paks", return_value=[pak]), patch.object(
                unreal_pak, "_read", return_value=("en", files, [], tempfile.TemporaryDirectory())
            ):
                result = unreal_pak.inspect(root)
            self.assertEqual(("unsupported", 0), (result["outcome"], result["source_count"]))
            self.assertIn("优先级", result["message"])

    def test_targets_and_keys_must_match_the_same_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            game = root / "game.locres"
            chinese = root / "zh.locres"
            game.write_bytes(make_table("Start game"))
            chinese.write_bytes(make_table("开始游戏"))
            en = [(root / "base.pak", "Demo/Content/Localization/Game/en/Game.locres", game)]
            zh = [(root / "base.pak", "Demo/Plugins/Extra/Content/Localization/Game/zh/Game.locres", chinese)]
            self.assertFalse(unreal_pak._fully_covered(en, zh))
            with patch.object(unreal_pak, "_paks", return_value=[root / "base.pak"]), patch.object(
                unreal_pak, "_read", return_value=("en", en, zh, tempfile.TemporaryDirectory())
            ):
                self.assertEqual("unsupported", unreal_pak.inspect(root)["outcome"])
                self.assertEqual([], unreal_pak.visible_sources(root))
                with self.assertRaises(ValueError):
                    unreal_pak.write_translation(root, {"Start game": "启动"})

    def test_existing_copy_is_identified_before_requesting_more_translations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paks = root / "Content/Paks"
            paks.mkdir(parents=True)
            (paks / "local-ai-hanhua_999_P.pak").touch()
            report = unreal_pak.inspect(root)
            self.assertEqual("unsupported", report["outcome"])
            self.assertIn("已有 Local AI 中文补丁", report["message"])
