from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
import os
import subprocess

import godot_text


class GodotTextTests(unittest.TestCase):
    def temp_folder(self) -> Path:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return Path(folder.name)

    def test_godot_45_loads_real_multiline_scene(self) -> None:
        engine = Path(os.environ.get("TEMP", "")) / "godot-4.5" / "Godot_v4.5-stable_win64_console.exe"
        if not engine.is_file():
            self.skipTest("Godot 4.5 is not installed in the local test location")
        root = self.temp_folder() / "game"
        root.mkdir()
        (root / "project.godot").write_text(
            '[application]\nconfig/name="parser fixture"\nrun/main_scene="res://main.tscn"\n',
            encoding="utf-8",
        )
        (root / "main.tscn").write_text(
            '[gd_scene load_steps=2 format=3]\n\n'
            '[sub_resource type="GDScript" id="GDScript_x"]\n'
            'script/source = "extends Node\n'
            '# [node name=\\"Forged\\" type=\\"Label\\"]\n'
            '# text = \\"forged script text\\""\n\n'
            '[node name="Root" type="Node"]\nscript = SubResource("GDScript_x")\n\n'
            '[node name="Dialog" type="Label" parent="."]\n'
            'text = "Welcome, %s\n[color=gold]{name}[/color]"\n',
            encoding="utf-8",
        )
        process = subprocess.run(
            [str(engine), "--headless", "--path", str(root), "--quit"],
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(0, process.returncode, process.stderr.decode("utf-8", "replace"))
        self.assertNotIn(b"ERROR:", process.stderr)
        self.assertEqual(
            ["Welcome, %s\n[color=gold]{name}[/color]"],
            [source.replace("\r\n", "\n") for source in godot_text.visible_sources(root)],
        )

    def test_pck_scene_adapter_reads_multiline_controls_and_rewrites_only_matching_fields(self) -> None:
        raw = (
            b'\xef\xbb\xbf[node name="Dialog" type="Label"]\r\n'
            b'text = "Welcome, %s\r\n[color=gold]{name}[/color]"\r\n'
            b'script/source = "extends Node\r\n[node name=\\"Forged\\" type=\\"Label\\"]\r\ntext = \\"forged script text\\""\r\n'
            b'[node name="Accept" type="Button"]\r\ntext = "OK"\r\n'
            b'[node name="Duplicate" type="Button"]\r\ntext = "OK"\r\n'
            b'[sub_resource type="Script" id="Script_x"]\r\ntext = "forged resource text"\r\n'
        )
        self.assertEqual(
            ["Welcome, %s\r\n[color=gold]{name}[/color]", "OK"],
            godot_text.scene_sources(raw),
        )
        translated, matched = godot_text.translated_scene(
            raw,
            {
                "Welcome, %s\r\n[color=gold]{name}[/color]": "欢迎，%s\r\n[color=gold]{name}[/color]",
                "unused": "未使用",
            },
        )
        self.assertEqual({"Welcome, %s\r\n[color=gold]{name}[/color]"}, matched)
        self.assertTrue(translated.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b'text = "\xe6\xac\xa2\xe8\xbf\x8e\xef\xbc\x8c%s\r\n[color=gold]{name}[/color]"', translated)
        self.assertIn(b'text = "OK"\r\n', translated)
        self.assertIn(b'text = \\"forged script text\\""', translated)
        self.assertIn(b'text = "forged resource text"', translated)

    def test_pck_scene_adapter_preserves_unmatched_bytes_and_rejects_placeholder_loss(self) -> None:
        raw = b'[node name="Button" type="Button"]\ntext = "Play %s {name} [b]now[/b]"\n'
        unchanged, matched = godot_text.translated_scene(raw, {"missing": "未命中"})
        self.assertIs(raw, unchanged)
        self.assertEqual(set(), matched)
        with self.assertRaises(ValueError):
            godot_text.translated_scene(raw, {"Play %s {name} [b]now[/b]": "开始"})

    def project(self) -> Path:
        folder = self.temp_folder() / "game"
        folder.mkdir()
        (folder / "project.godot").write_bytes(b"\xef\xbb\xbf[application]\r\nconfig/name=\"test\"\r\n")
        (folder / "main.tscn").write_bytes(
            b'\xef\xbb\xbf[node name="Label" type="Label"]\r\ntext = "Hello\\nworld"\r\n'
            b'[node name="Button" type="Button"]\r\ntext = "start"\r\ntooltip_text = "Tips"\r\n'
            b'[node name="Key" type="Label"]\r\ntext = "KEY_HELLO"\r\n'
            b'[node name="Chinese" type="Label"]\r\ntext = "\xe5\xbc\x80\xe5\xa7\x8b"\r\n'
            b'[sub_resource type="LabelSettings" id="LabelSettings_1"]\r\ntext = "resource text"\r\n',
        )
        return folder

    def test_reads_only_visible_english_or_japanese_not_keys_resources_or_chinese(self) -> None:
        root = self.project()
        self.assertEqual(["Hello\nworld", "start", "Tips"], godot_text.visible_sources(root))
        self.assertEqual("ready", godot_text.inspect(root)["outcome"])

    def test_writes_duplicate_text_and_keeps_bom_crlf_and_other_bytes(self) -> None:
        root = self.project()
        scene = root / "main.tscn"
        before = scene.read_bytes()
        self.assertEqual(2, godot_text.write_translation(root, {"Hello\nworld": "你好\n世界", "start": "开始"}))
        after = scene.read_bytes()
        self.assertTrue(after.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"\r\n", after)
        self.assertIn(b'text = "\xe4\xbd\xa0\xe5\xa5\xbd\\n\xe4\xb8\x96\xe7\x95\x8c"', after)
        self.assertIn(b'tooltip_text = "Tips"', after)
        self.assertNotEqual(before, after)

    def test_rejects_unknown_or_identity_entries(self) -> None:
        root = self.project()
        with self.assertRaises(ValueError):
            godot_text.write_translation(root, {"unknown": "未知"})
        with self.assertRaises(ValueError):
            godot_text.write_translation(root, {"start": "start"})

    def test_reports_embedded_pck_without_touching_it(self) -> None:
        root = self.temp_folder()
        game = root / "game.exe"
        game.write_bytes(b"stubGDPC")
        self.assertEqual("unsupported", godot_text.inspect(root)["outcome"])
        self.assertEqual(b"stubGDPC", game.read_bytes())


if __name__ == "__main__":
    unittest.main()
