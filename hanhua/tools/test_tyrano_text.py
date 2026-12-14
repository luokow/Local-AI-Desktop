import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import tyrano_text


class TyranoTextTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "game"
        self.scenario = self.root / "data" / "scenario"
        self.scenario.mkdir(parents=True)
        (self.scenario / "scene1.ks").write_text("; sample comment\n*start\nこんにちは[r]世界[p]\n[bg storage=room.jpg]\n@iscript\nvar hidden = 'こんにちは'\n@endscript\n", encoding="utf-8")

    def test_extracts_dialogue_and_preserves_inline_tags(self):
        self.assertEqual(tyrano_text.visible_sources(self.root), ["こんにちは"])
        self.assertEqual(tyrano_text.inspect(self.root)["outcome"], "ready")

    def test_write_updates_only_known_dialogue(self):
        self.assertEqual(tyrano_text.write_translation(self.root, {"こんにちは": "你好"}), 1)
        content = (self.scenario / "scene1.ks").read_text(encoding="utf-8")
        self.assertIn("你好[r]世界[p]", content)
        self.assertIn("var hidden = 'こんにちは'", content)

    def test_rejects_lost_tags_and_unknown_text(self):
        with self.assertRaises(ValueError):
            tyrano_text.write_translation(self.root, {"こんにちは": "[eval exp=x]"})
        with self.assertRaises(ValueError):
            tyrano_text.write_translation(self.root, {"不存在": "不存在"})

    def test_finds_electron_resources_layout(self):
        root = self.root.parent / "electron"
        nested = root / "resources" / "app" / "data" / "scenario"
        nested.mkdir(parents=True)
        (nested / "scene1.ks").write_text("テストです", encoding="utf-8")
        self.assertEqual(tyrano_text.inspect(root)["source_count"], 1)

    def test_button_and_same_text_inside_script(self):
        file = self.scenario / "extra.ks"
        before = '\ufeff[iscript]\r\nStart now\r\n[endscript]\r\n  [glink text="Start now" target="*id"]\r\n'
        file.write_bytes(before.encode())
        self.assertIn("Start now", tyrano_text.visible_sources(self.root))
        self.assertEqual(1, tyrano_text.write_translation(self.root, {"Start now": "开始游戏"}))
        self.assertEqual(file.read_bytes(), before.replace('text="Start now"', 'text="开始游戏"').encode())


if __name__ == "__main__":
    unittest.main()
