import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import one_click_game_text
import unreal_ftext
import unreal_pak
import unreal_release
import unreal_text


class MixedUnrealReleaseTests(unittest.TestCase):
    def test_route_merges_menu_and_dialogue_and_preserves_other_keys(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "Windows"
            (root / "Engine").mkdir(parents=True)
            (root / "Test.exe").touch()
            paks = root / "Test/Content/Paks"
            paks.mkdir(parents=True)
            (paks / "Project.utoc").touch()
            (paks / "Project.ucas").touch()
            entry = "Test/Content/Localization/Game/en/Game.locres"
            original = [("UI", "new", "New game", ""), ("UI", "quit", "Quit", "")]
            values = {"New game": "Start here", "Quit": "Quit"}
            locres = base / "stage" / entry
            locres.parent.mkdir(parents=True)
            locres.write_bytes(unreal_ftext._legacy(original, values))
            unreal_pak._run(base, "pack", "--mount-point", "../../../", "--version", "V11",
                            str(base / "stage"), str(paks / "Project.pak"))
            self.assertEqual((root.resolve(), "unreal_release"), one_click_game_text.resolve(root))
            self.assertEqual((root.resolve(), "unreal_release"), one_click_game_text.resolve(paks.parent.parent))
            self.assertEqual((root.resolve(), "unreal_release"), one_click_game_text.resolve(paks / "Project.utoc"))
            rows = [("UI", "new", "New game", "WBP_Title"), ("Scene", "speaks", "Where am I?", "Dialog")]
            with (patch.object(unreal_release.unreal_iostore, "records", return_value=rows),
                  patch.object(unreal_release.unreal_iostore, "mapped_font_payloads", return_value={}),
                  patch.object(unreal_release.unreal_iostore, "validate_mount", return_value={"outcome": "ready"}),
                  patch.object(unreal_release.unreal_iostore, "finalize_overlay") as finalize):
                self.assertEqual(3, unreal_release.inspect(root)["source_count"])
                self.assertEqual({"Start here", "Quit", "Where am I?"}, set(unreal_release.visible_sources(root)))
                self.assertEqual(2, unreal_release.write_translation(root, {"Start here": "开始游戏", "Where am I?": "我在哪儿？"}))
            target = paks / "local-ai-hanhua_999_P.pak"
            finalize.assert_called_once_with(root, target)
            locres.write_bytes(unreal_pak._run(root, "get", str(target), entry))
            table = unreal_text.Table.read(locres)
            actual = {(ns, key, crc & 0xffffffff): table.pool[i][0] for (ns, key, crc), i in table.refs.items()}
            self.assertEqual({("UI", "new", unreal_ftext._crc32("New game")): "开始游戏",
                              ("UI", "quit", unreal_ftext._crc32("Quit")): "Quit",
                              ("Scene", "speaks", unreal_ftext._crc32("Where am I?")): "我在哪儿？"}, actual)
