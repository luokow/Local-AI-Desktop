import tempfile
import unittest
from pathlib import Path

import godot_catalog
import godot_text


class GodotCatalogTests(unittest.TestCase):
    def test_active_table_maps_visible_keys_and_skips_existing_chinese(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "project.godot").write_text('[internationalization]\nlocale/translations=PackedStringArray("res://ui.en.translation", "res://ui.zh_CN.translation")\n', encoding="utf-8")
            (root / "ui.csv").write_text(',en,zh_CN\nKEY_START,Start game,\nKEY_EXIT,Quit,退出\nKEY_UNUSED,Debug option,\n', encoding="utf-8")
            (root / "ui.csv.import").write_text('[remap]\nimporter="csv_translation"\n', encoding="utf-8")
            (root / "inactive.csv").write_text(',en\nKEY_START,Wrong Table\n', encoding="utf-8")
            scene = root / "menu.tscn"
            scene.write_text('[node name="Play" type="Button"]\ntext = "KEY_START"\n[node name="Exit" type="Button"]\ntext = "KEY_EXIT"\n', encoding="utf-8")
            self.assertEqual({"KEY_START":"Start game", "KEY_UNUSED":"Debug option"}, godot_catalog.scene_catalog(root))
            self.assertEqual(["Start game"], godot_text.visible_sources(root))
            self.assertEqual(1, godot_text.write_translation(root, {"Start game": "开始游戏"}))
            self.assertIn('text = "开始游戏"', scene.read_text(encoding="utf-8"))
            self.assertIn('text = "KEY_EXIT"', scene.read_text(encoding="utf-8"))
