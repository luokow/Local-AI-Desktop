from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import renpy_text


class RenpyTextTests(unittest.TestCase):
    def test_menu_branch_dialogue_and_unrelated_screen_fields(self):
        with tempfile.TemporaryDirectory() as temp:
            game = Path(temp) / "game"
            game.mkdir()
            (game / "script.rpy").write_text('label start:\n    menu:\n        "Go":\n            e "Off we go."\nscreen extra():\n    key "back"\n', encoding="utf-8")
            self.assertEqual(["Go", "Off we go."], renpy_text.visible_sources(game))

    def test_partially_translated_repeated_dialogue(self):
        with tempfile.TemporaryDirectory() as temp:
            game = Path(temp) / "game"
            folder = game / "tl/chinese"
            folder.mkdir(parents=True)
            (game / "script.rpy").write_text('label start:\n    e "Again."\n    m "Again."\n', encoding="utf-8")
            (folder / "script.rpy").write_text('# game/script.rpy:2\ntranslate chinese start_1:\n    # e "Again."\n    e "再来。"\n', encoding="utf-8")
            self.assertEqual(["Again."], renpy_text.visible_sources(game))
            renpy_text.write_translation(game, {"Again.": "再一次。"})
            self.assertIn('e "Again."\n    m "再一次。"', (game / "script.rpy").read_text(encoding="utf-8"))

    def game(self, root: Path, chinese: bool = False) -> Path:
        game = root / "Game" / "game"
        game.mkdir(parents=True, exist_ok=True)
        (game / "script.rpy").write_text('label start:\n    e "Hello world"\n    "Choose me":\n        pass\n    $ ignored = "code"\n', encoding="utf-8")
        if chinese:
            tl = game / "tl" / "chinese"; tl.mkdir(parents=True, exist_ok=True)
            tl.joinpath("script.rpy").write_text('translate chinese start_x:\n    # "Hello world"\n    "你好，世界"\n', encoding="utf-8")
            tl.joinpath("style.rpy").write_text('init python:\n    renpy.game.preferences.language = "chinese"\n', encoding="utf-8")
        return game.parent

    def test_inspect_reports_remaining_visible_text(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            report = renpy_text.inspect(self.game(Path(temp), chinese=True))
            self.assertEqual("ready", report["outcome"])
            self.assertEqual(1, report["translated_source_count"])
            self.assertEqual(["Choose me"], renpy_text.visible_sources(self.game(Path(temp), chinese=True)))

    def test_write_translation_changes_only_recognized_source_lines(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = self.game(Path(temp))
            result = renpy_text.write_translation(root, {"Hello world": "你好世界", "Choose me": "选择我"})
            text = (root / "game" / "script.rpy").read_text(encoding="utf-8")
            self.assertEqual(2, result["translated_count"])
            self.assertIn('e "你好世界"', text)
            self.assertIn('"选择我":', text)
            self.assertIn('$ ignored = "code"', text)

    def test_write_preserves_bom_crlf_quotes_and_invalidates_matching_cache(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            game = Path(temp) / "game"; game.mkdir()
            script = game / "script.rpy"
            script.write_bytes(b'\xef\xbb\xbflabel start:\r\n    e "He said \\"go\\""\r\n')
            script.with_suffix(".rpyc").write_bytes(b"stale")
            result = renpy_text.write_translation(game, {'He said "go"': '他说“去”'})
            raw = script.read_bytes()
            self.assertTrue(raw.startswith(b'\xef\xbb\xbf'))
            self.assertIn(b'\r\n', raw)
            self.assertEqual(1, result["removed_compiled_cache"])
            self.assertFalse(script.with_suffix(".rpyc").exists())
            line = renpy_text._read_rpy(script)[0].splitlines()[1]
            self.assertEqual('他说“去”', renpy_text._literal(renpy_text.STRING_LINE.match(line).group("literal")))

    def test_compiled_only_game_is_explicitly_unsupported(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            game = Path(temp) / "game"; game.mkdir(); (game / "script.rpyc").write_bytes(b"untrusted")
            report = renpy_text.inspect(game)
            self.assertEqual("unsupported", report["outcome"])
            self.assertIn("Ren'Py 编译版", report["message"])
            self.assertEqual(0, report["source_count"])

    def test_rejects_unknown_or_empty_translation(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = self.game(Path(temp))
            with self.assertRaises(ValueError):
                renpy_text.write_translation(root, {"unknown": "未知"})
            with self.assertRaises(ValueError):
                renpy_text.write_translation(root, {"Hello world": ""})

    def test_ignores_paths_and_code_but_keeps_japanese_dialogue(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "game"; root.mkdir()
            root.joinpath("script.rpy").write_text(
                'image hero = "images/hero.png"\nlabel start:\n    play music "audio/theme.ogg"\n    return "not dialogue"\n    e "漢字を含む台詞"\n    menu:\n        "選びます":\n            pass\n', encoding="utf-8")
            self.assertEqual(["漢字を含む台詞", "選びます"], renpy_text.visible_sources(root))

    def test_ignores_nested_python_and_existing_chinese_source(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "game"; root.mkdir()
            root.joinpath("script.rpy").write_text(
                'label start:\n    python:\n        message = "code string"\n    e "中文原文"\n    e "dialogue"\n', encoding="utf-8")
            self.assertEqual(["dialogue"], renpy_text.visible_sources(root))

    def test_string_translation_block_counts_old_new_pair(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = self.game(Path(temp))
            folder = root / "game" / "tl" / "chinese"; folder.mkdir(parents=True)
            folder.joinpath("ui.rpy").write_text('translate chinese strings:\n    old "Choose me"\n    new "选择我"\n', encoding="utf-8")
            self.assertEqual(["Hello world"], renpy_text.visible_sources(root))

    def test_rejects_new_or_lost_renpy_tags(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = self.game(Path(temp))
            (root / "game" / "script.rpy").write_text('label start:\n    e "Hi [name] {i}there{/i}"\n', encoding="utf-8")
            with self.assertRaises(ValueError):
                renpy_text.write_translation(root, {"Hi [name] {i}there{/i}": "你好 [other] {i}那里{/i}"})
