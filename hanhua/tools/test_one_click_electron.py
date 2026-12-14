from __future__ import annotations

import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import one_click_electron


class ElectronLayoutTests(unittest.TestCase):
    def game(self, root: Path, *, chinese: bool, valid: bool = True) -> Path:
        game = root / "Example"
        source = game / "resources" / "app" / "game"
        (source / "src").mkdir(parents=True)
        (source / "content" / "vn").mkdir(parents=True)
        zh = "开始" if chinese else ""
        rows = ", ".join(f'item{number}: ["Start", "{zh}", "開始"]' for number in range(10))
        (source / "src" / "i18n.js").write_text(f"const STR = {{ {rows} }};\nexport let lang = 'zh'; const LANG_IDX = {{ en: 0, zh: 1, ja: 2 }};\n", encoding="utf-8")
        count = 6 if valid else 5
        for number in range(1, count + 1):
            text = "第一章的对白" if chinese else "最初の台詞"
            (source / "content" / "vn" / f"ch{number}.json").write_text(json.dumps({"id": "safe-id", "assets": {"bg": "asset.png"}, "characters": {"hero": {"name": "主角" if chinese else "主人公"}}, "labels": {"full": [{"type": "command", "name": "cg"}, {"type": "say", "speaker": "hero", "text": text}]}}, ensure_ascii=False), encoding="utf-8")
        return game

    def test_only_documented_layout_resolves(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            game = self.game(Path(temp), chinese=True)
            self.assertEqual(game, one_click_electron.resolve_root(game.parent))
            self.assertEqual(10, len(one_click_electron.parse_menu((game / one_click_electron.I18N).read_text(encoding="utf-8"))))

    def test_menu_and_story_chinese_require_real_language_slots(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            game = self.game(Path(temp), chinese=True)
            menu = one_click_electron.parse_menu((game / one_click_electron.I18N).read_text(encoding="utf-8"))
            self.assertTrue(one_click_electron.enough_chinese([entry.values[1] for entry in menu], [entry.values[2] for entry in menu]))
            chapters = one_click_electron.load_chapters(game)
            self.assertEqual(6, len(chapters))
            self.assertIn("第一章的对白", [value for chapter in chapters for value in chapter])

    def test_control_fields_are_not_story_text(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            game = self.game(Path(temp), chinese=False)
            values = one_click_electron.load_chapters(game)[0]
            self.assertNotIn("safe-id", values)
            self.assertNotIn("asset.png", values)
            self.assertNotIn("cg", values)
            self.assertIn("最初の台詞", values)

    def test_missing_chapter_is_not_a_supported_game(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            game = self.game(Path(temp), chinese=True, valid=False)
            self.assertEqual(5, len(one_click_electron.load_chapters(game)))

    def test_japanese_kanji_is_not_simplified_chinese(self) -> None:
        self.assertFalse(one_click_electron.enough_chinese(["設定を変更します"] * 3, ["設定を変更します"] * 3))

    def test_menu_parser_ignores_comments_and_keeps_escaped_quotes(self) -> None:
        text = '''const STR = {
          // fake: ["x", "假", "y"],
          real: ["He said \\"go\\"", "请继续", "続けて"],
          /* fake2: ["x", "假", "y"], */
        }; const outside = ["x", "假", "y"];'''
        entries = one_click_electron.parse_menu(text)
        self.assertEqual(1, len(entries))
        self.assertEqual(('He said "go"', "请继续", "続けて"), entries[0].values)

    def test_finish_emits_done_or_error_type(self) -> None:
        calls = []
        original = one_click_electron.local_qwen.emit
        one_click_electron.local_qwen.emit = lambda *args, **kwargs: calls.append((args, kwargs))
        try:
            self.assertEqual(0, one_click_electron.finish("already_zh", "已有中文", output="D:/game"))
            self.assertEqual(2, one_click_electron.finish("unsupported", "不支持", output=""))
        finally:
            one_click_electron.local_qwen.emit = original
        self.assertEqual("done", calls[0][0][0])
        self.assertEqual("error", calls[1][0][0])

    def test_asar_dispatcher_passes_offline_mapping_and_isolates_output(self) -> None:
        """CLI contract: --translations is caller-reviewed JSON and output is a new game copy."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            game = root / "game"; archive = game / "resources" / "app.asar"
            archive.parent.mkdir(parents=True); archive.write_bytes(b"source")
            mapping = root / "translations.json"; mapping.write_text(json.dumps({"設定": "设置"}), encoding="utf-8")
            output = root / "output"
            def write_copy(_source, destination, _mapping): destination.write_bytes(b"translated")
            with patch.object(one_click_electron.hinano, "inspect", return_value={"outcome": "ready"}), patch.object(one_click_electron.hinano, "visible_sources", return_value=["設定"]), patch.object(one_click_electron.hinano, "write_translated_copy", side_effect=write_copy) as write:
                self.assertEqual(0, one_click_electron.main(["--translations", str(mapping), "--output-dir", str(output), str(game)]))
            write.assert_called_once()
            self.assertTrue(archive.exists())
            self.assertTrue((output / "resources" / "app.asar").exists())

    def test_mapping_rejects_comments_and_unrelated_objects(self) -> None:
        text = '''// export let lang = "zh"; const LANG_IDX = { en: 0, zh: 1, ja: 2 };
        const other = { zh: 1 }; export let lang = "en";'''
        self.assertFalse(one_click_electron.has_zh_mapping(text))

    def test_local_mode_uses_the_selected_engine_and_cleans_failed_copy(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            game = root / "game"
            archive = game / "resources" / "app.asar"
            archive.parent.mkdir(parents=True)
            archive.write_bytes(b"source")
            output = root / "new-copy"
            def translate(mapping, _dest, *, engine):
                self.assertEqual("local", engine)
                mapping["設定"] = "设置"
            with patch.object(one_click_electron.hinano, "inspect", return_value={"outcome": "ready"}), \
                 patch.object(one_click_electron.hinano, "visible_sources", return_value=["設定"]), \
                 patch.object(one_click_electron.translate_direct, "translate_mapping", side_effect=translate) as service, \
                 patch.object(one_click_electron.hinano, "write_translated_copy", side_effect=ValueError("readback")):
                self.assertEqual(2, one_click_electron.main(["--local", "--output-dir", str(output), str(game)]))
                service.assert_called_once()
                self.assertEqual(b"source", archive.read_bytes())
                self.assertEqual([game], list(root.iterdir()))
                output.mkdir()
                self.assertEqual(2, one_click_electron.main(["--local", "--output-dir", str(output), str(game)]))
                service.assert_called_once()

    def test_mapping_requires_the_exact_lang_idx_order(self) -> None:
        text = 'export let lang = "zh"; const LANG_IDX = { ja: 2, zh: 1, en: 0 };'
        self.assertFalse(one_click_electron.has_zh_mapping(text))

    def test_menu_parser_rejects_unclosed_three_value_array(self) -> None:
        self.assertEqual([], one_click_electron.parse_menu('const STR = { bad: ["a", "中", "j", other: ["x"] };'))


if __name__ == "__main__": unittest.main()
