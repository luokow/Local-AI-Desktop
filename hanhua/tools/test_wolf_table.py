import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import wolf_table


class WolfTableTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "Game"
        self.root.mkdir()
        (self.root / "lastLoadedTrsFile").write_text("translation.json", encoding="utf-8")

    def table(self, values):
        (self.root / "translation.json").write_text(json.dumps(values, ensure_ascii=False), encoding="utf-8")

    def test_inspect_reports_actual_visible_untranslated_text(self):
        self.table({"こんにちは、冒険者さん": "こんにちは、冒険者さん", "[V]体力": "[V]体力", "作者": "作者"})
        report = wolf_table.inspect(self.root)
        self.assertEqual(report["outcome"], "ready")
        self.assertEqual(wolf_table.visible_sources(self.root), ["こんにちは、冒険者さん"])

    def test_existing_chinese_table_is_not_reported_as_ready(self):
        self.table({"こんにちは、冒険者さん": "你好，冒险者", "[V]体力": "[V]体力"})
        self.assertEqual(wolf_table.inspect(self.root)["outcome"], "already_zh")

    def test_write_keeps_existing_values_and_rejects_unknown_source(self):
        self.table({"こんにちは、冒険者さん": "こんにちは、冒険者さん", "保存": "存档"})
        self.assertEqual(wolf_table.write_translation(self.root, {"こんにちは、冒険者さん": "你好，冒险者"}), 1)
        values = json.loads((self.root / "translation.json").read_text(encoding="utf-8"))
        self.assertEqual(values["保存"], "存档")
        with self.assertRaises(ValueError):
            wolf_table.write_translation(self.root, {"未知": "未知"})

    def test_marker_cannot_escape_game_root(self):
        (self.root / "lastLoadedTrsFile").write_text("../translation.json", encoding="utf-8")
        self.assertEqual(wolf_table.inspect(self.root)["outcome"], "unsupported")

    def test_write_preserves_empty_and_non_string_entries(self):
        self.table({"こんにちは、冒険者さん": "", "metadata": {"version": 1}})
        self.assertEqual(wolf_table.write_translation(self.root, {"こんにちは、冒険者さん": "你好，冒险者"}), 1)
        values = json.loads((self.root / "translation.json").read_text(encoding="utf-8"))
        self.assertEqual(values["metadata"], {"version": 1})


if __name__ == "__main__":
    unittest.main()
