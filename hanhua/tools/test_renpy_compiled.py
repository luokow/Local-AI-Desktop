from __future__ import annotations

import pickle
import struct
import sys
import tempfile
import types
import unittest
import zlib
import shutil
import json
import textwrap
from pathlib import Path

import renpy_compiled
import renpy_text


def compiled(path: Path, contents: object) -> None:
    data = zlib.compress(pickle.dumps(contents, protocol=2))
    header = b"RENPY RPC2" + struct.pack("<III", 1, 46, len(data)) + bytes(24)
    path.write_bytes(header + data)


def archived(path: Path, name: str, contents: bytes) -> None:
    """Make a minimal RPA-3.0 fixture with one encrypted index entry."""
    key = 0x42424242
    offset = 40
    index_offset = offset + len(contents)
    index = {name: [(offset ^ key, len(contents) ^ key, None)]}
    header = b"RPA-3.0 %016x %08x\n" % (index_offset, key)
    path.write_bytes(header.ljust(offset, b" ") + contents + zlib.compress(pickle.dumps(index, protocol=4)))


class CompiledRenpyTests(unittest.TestCase):
    def game(self, *, chinese_ui: bool = False, chinese_translation: bool = False, japanese_story: bool = False) -> Path:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        game = Path(temporary.name) / "game"
        english = game / "tl" / "english"
        english.mkdir(parents=True)
        renpy = types.ModuleType("renpy")
        ast = types.ModuleType("renpy.ast")
        Say = type("Say", (), {"__init__": lambda self, what: setattr(self, "what", what)})
        Menu = type("Menu", (), {"__init__": lambda self, items: setattr(self, "items", items)})
        TranslateString = type("TranslateString", (), {"__init__": lambda self, old, new: (setattr(self, "language", "english"), setattr(self, "old", old), setattr(self, "new", new)) and None})
        Say.__module__ = Menu.__module__ = TranslateString.__module__ = "renpy.ast"
        ast.Say, ast.Menu, ast.TranslateString, renpy.ast = Say, Menu, TranslateString, ast
        old_renpy, old_ast = sys.modules.get("renpy"), sys.modules.get("renpy.ast")
        sys.modules["renpy"], sys.modules["renpy.ast"] = renpy, ast
        try:
            compiled(game / "script.rpyc", [Say("これは日本語の物語です")] if japanese_story else {"items": ["ignored bytecode"]})
            compiled(english / "script.rpyc", [Say("これは日本語の物語です" if japanese_story else "Welcome, [player]!"), Menu([("Shoot towards yourself", None, None)]), TranslateString("\u5f00\u59cb\u6e38\u620f" if chinese_ui else "Start", "\u5f00\u59cb\u6e38\u620f" if chinese_translation else "Start Game"), "ignored"])
        finally:
            if old_renpy is None: del sys.modules["renpy"]
            else: sys.modules["renpy"] = old_renpy
            if old_ast is None: del sys.modules["renpy.ast"]
            else: sys.modules["renpy.ast"] = old_ast
        return game

    def test_static_reader_uses_english_layer_and_writes_source_overlay(self) -> None:
        game = self.game()
        self.assertEqual(["Welcome, [player]!", "Shoot towards yourself", "Start Game"], renpy_text.visible_sources(game))
        report = renpy_text.inspect(game)
        self.assertEqual(("ready", 3, "english"), (report["outcome"], report["source_count"], report["language_layer"]))
        receipt = renpy_text.write_translation(game, {"Welcome, [player]!": "欢迎，[player]！", "Shoot towards yourself": "朝自己开枪", "Start Game": "开始游戏"})
        overlay = Path(receipt["overlay"])
        self.assertEqual(3, receipt["translated_count"])
        self.assertIn('config.say_menu_text_filter', overlay.read_text(encoding="utf-8"))
        self.assertIn('renpy.translation.add_string_translation', overlay.read_text(encoding="utf-8"))
        self.assertNotIn('config.replace_text', overlay.read_text(encoding="utf-8"))
        self.assertIn('_localai_compiled_say_filter', overlay.read_text(encoding="utf-8"))
        self.assertNotIn('preferences.language', overlay.read_text(encoding="utf-8"))
        self.assertIn("欢迎", overlay.read_text(encoding="utf-8"))
        self.assertNotIn("json.loads('\\\"", overlay.read_text(encoding="utf-8"))
        self.assertFalse((game / "script.rpyc").read_bytes().endswith("欢迎".encode()))

    def test_rejects_damaged_slot_and_unknown_map(self) -> None:
        game = self.game()
        compiled_path = game / "tl" / "english" / "script.rpyc"
        raw = bytearray(compiled_path.read_bytes())
        raw[14:18] = (2 ** 32 - 1).to_bytes(4, "little")
        compiled_path.write_bytes(raw)
        self.assertEqual("unsupported", renpy_text.inspect(game)["outcome"])
        game = self.game()
        with self.assertRaises(ValueError):
            renpy_text.write_translation(game, {"Unknown": "未知"})

    def test_reads_rpa_language_script_and_merges_a_separate_source_stem(self) -> None:
        game = self.game()
        payload = (game / "tl" / "english" / "script.rpyc").read_bytes()
        (game / "tl" / "english" / "script.rpyc").unlink()
        archived(game / "archive.rpa", "tl/english/script.rpyc", payload)
        (game / "screens.rpy").write_text('label screen_test:\n    "Source screen text"\n', encoding="utf-8")
        sources = renpy_text.visible_sources(game)
        self.assertEqual(["Source screen text", "Welcome, [player]!", "Shoot towards yourself", "Start Game"], sources)
        receipt = renpy_text.write_translation(game, {"Source screen text": "源界面文字", "Welcome, [player]!": "欢迎，[player]！"})
        self.assertEqual(2, receipt["translated_count"])
        self.assertIn("源界面文字", (game / "screens.rpy").read_text(encoding="utf-8"))
        self.assertIn("欢迎", Path(receipt["compiled_overlay"]["overlay"]).read_text(encoding="utf-8"))

    def test_reads_native_rpa_story_when_no_english_layer_is_shipped(self) -> None:
        game = self.game()
        payload = (game / "tl" / "english" / "script.rpyc").read_bytes()
        shutil.rmtree(game / "tl")
        (game / "script.rpyc").unlink()
        archived(game / "archive.rpa", "script.rpyc", payload)
        report = renpy_compiled.inspect(game)
        self.assertEqual(("ready", "native", 3), (report["outcome"], report["language_layer"], report["source_count"]))
        self.assertEqual(["Welcome, [player]!", "Shoot towards yourself", "Start Game"], renpy_compiled.visible_sources(game))

    def test_partial_english_layer_keeps_native_archive_story(self) -> None:
        game = self.game()
        payload = (game / "tl" / "english" / "script.rpyc").read_bytes()
        (game / "tl" / "english" / "script.rpyc").rename(game / "tl" / "english" / "screens.rpyc")
        archived(game / "archive.rpa", "story/extra.rpyc", payload)
        values = renpy_compiled.visible_sources(game)
        self.assertIn("Welcome, [player]!", values)

    def test_archive_english_layer_keeps_native_same_stem_at_a_different_relative_path(self) -> None:
        game = self.game()
        english_payload = (game / "tl" / "english" / "script.rpyc").read_bytes()
        native_game = self.game(japanese_story=True)
        native_payload = (native_game / "tl" / "english" / "script.rpyc").read_bytes()
        shutil.rmtree(game / "tl")
        (game / "script.rpyc").unlink()
        archived(game / "english.rpa", "tl/english/ui/script.rpyc", english_payload)
        archived(game / "native.rpa", "story/bonus/script.rpyc", native_payload)
        values = renpy_compiled.visible_sources(game)
        self.assertIn("Welcome, [player]!", values)
        self.assertIn("これは日本語の物語です", values)

    def test_registered_chinese_layer_inside_rpa_blocks_retranslation(self) -> None:
        game = self.game(chinese_translation=True)
        payload = (game / "tl" / "english" / "script.rpyc").read_bytes()
        archived(game / "schinese.rpa", "tl/schinese/script.rpyc", payload)
        report = renpy_compiled.inspect(game)
        self.assertEqual("unsupported", report["outcome"])
        self.assertIn("\u5df2\u6ce8\u518c\u7b80\u4e2d\u8bed\u8a00\u5c42", report["message"])

    def test_reads_screen_language_textbutton_literal_not_action(self) -> None:
        game = self.game()
        renpy = types.ModuleType("renpy")
        ast = types.ModuleType("renpy.ast")
        sl2 = types.ModuleType("renpy.sl2")
        slast = types.ModuleType("renpy.sl2.slast")
        PyExpr = type("PyExpr", (), {"__init__": lambda self, value: setattr(self, "value", value),
                                      "__getnewargs__": lambda self: (self.value, "game/screens.rpy", 1, 3)})
        Displayable = type("SLDisplayable", (), {})
        PyExpr.__module__ = "renpy.ast"
        Displayable.__module__ = "renpy.sl2.slast"
        ast.PyExpr, renpy.ast, renpy.sl2, sl2.slast, slast.SLDisplayable = PyExpr, ast, sl2, slast, Displayable
        old_renpy, old_ast = sys.modules.get("renpy"), sys.modules.get("renpy.ast")
        old_sl2, old_slast = sys.modules.get("renpy.sl2"), sys.modules.get("renpy.sl2.slast")
        sys.modules.update({"renpy": renpy, "renpy.ast": ast, "renpy.sl2": sl2, "renpy.sl2.slast": slast})
        try:
            action = PyExpr('Function(save_game)')
            caption = PyExpr('_("Back")')
            button = Displayable()
            button.name, button.positional = "textbutton", [action, caption]
            button.keyword = [("action", action), ("style", PyExpr('"nav_button"'))]
            compiled(game / "tl" / "english" / "screens.rpyc", [button])
        finally:
            if old_renpy is None: del sys.modules["renpy"]
            else: sys.modules["renpy"] = old_renpy
            if old_ast is None: del sys.modules["renpy.ast"]
            else: sys.modules["renpy.ast"] = old_ast
            if old_sl2 is None: del sys.modules["renpy.sl2"]
            else: sys.modules["renpy.sl2"] = old_sl2
            if old_slast is None: del sys.modules["renpy.sl2.slast"]
            else: sys.modules["renpy.sl2.slast"] = old_slast
        values = renpy_compiled.visible_sources(game)
        self.assertIn("Back", values)
        self.assertNotIn("Function(save_game)", values)
        receipt = renpy_compiled.write_translation(game, {"Back": "\u8fd4\u56de"})
        overlay = Path(receipt["overlay"]).read_text(encoding="utf-8")
        self.assertIn("renpy.translation.add_string_translation(_localai_language, _localai_source, _localai_target, None)", overlay)
        self.assertIn("if _localai_source not in _localai_existing", overlay)
        self.assertNotIn("translate None strings:", overlay)

    def test_overlay_without_screen_ui_has_no_runtime_translation_hook(self) -> None:
        overlay = renpy_compiled._overlay({"Story": "故事"}, {})
        self.assertNotIn("init 999 python:", overlay)
        self.assertNotIn("add_string_translation", overlay)

    def test_english_screen_layer_translates_the_displayed_value_and_keeps_other_locales(self) -> None:
        slots = {"english": types.SimpleNamespace(translations={"初めから": "Start", "設定": "自定义设置"}),
                 None: types.SimpleNamespace(translations={"Start": "原版设置"})}
        def add(language, source, target, _):
            self.assertNotIn(source, slots[language].translations)
            slots[language].translations[source] = target
        api = types.SimpleNamespace(game=types.SimpleNamespace(script=types.SimpleNamespace(
            translator=types.SimpleNamespace(strings=slots))), translation=types.SimpleNamespace(add_string_translation=add))
        generated = renpy_compiled._overlay({}, {"Start": "开始"}, language="english")
        code = generated.split("init 999 python:\n", 1)[1]
        exec(textwrap.dedent(code), {"renpy": api, "json": json})
        self.assertIn("开始", slots["english"].translations["初めから"])
        self.assertEqual("自定义设置", slots["english"].translations["設定"])
        self.assertEqual({"Start": "原版设置"}, slots[None].translations)

    def test_chinese_ui_with_readable_japanese_story_remains_translatable(self) -> None:
        game = self.game(chinese_ui=True, japanese_story=True)
        report = renpy_compiled.inspect(game)
        self.assertEqual("ready", report["outcome"])
        self.assertIn("これは日本語の物語です", renpy_compiled.visible_sources(game))


if __name__ == "__main__":
    unittest.main()
