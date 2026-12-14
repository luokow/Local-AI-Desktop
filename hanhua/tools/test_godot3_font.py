import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import godot3_font
import godot_pck
from test_godot_pck import SCENE, pack_fixture


class Godot3FontTests(unittest.TestCase):
    def test_temporary_windows_lock_retries_the_verified_pack(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pack_fixture(root / "game.pck", 1, {"project.godot": b"config_version=5"})
            replace = godot_pck.os.replace
            attempts = []
            def transient_lock(source, destination):
                attempts.append(source)
                if len(attempts) == 1:
                    error = PermissionError("temporarily busy")
                    error.winerror = 5
                    raise error
                replace(source, destination)
            with patch.object(godot_pck.os, "replace", transient_lock), patch.object(godot_pck.time, "sleep"):
                godot_pck.add_v1_resources(root, {"extra.txt": b"ok"})
            self.assertEqual(2, len(attempts))
            with (root / "game.pck").open("rb") as stream:
                self.assertEqual(b"ok", godot_pck._payload(stream, godot_pck._index(stream).entries["extra.txt"]))

    def test_normal_translation_adds_pck_resources_and_merges_override(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pack_fixture(root / "game.pck", 1, {"project.godot": b"config_version=5", "menu.tscn": SCENE})
            (root / "override.cfg").write_text("[autoload]\nExisting=\"*res://author.gd\"\n[display]\nvsync=true\n", encoding="utf-8")
            noto = root / "noto.otf"
            noto.write_bytes(b"OTTO" + bytes(32))
            with patch.object(godot3_font, "_FONT_SOURCE", noto):
                self.assertEqual(1, godot_pck.write_translation(root, {"Play now": "开始"}))
            with (root / "game.pck").open("rb") as stream:
                indexed = godot_pck._index(stream)
                self.assertIn(godot3_font._FONT_NAME, indexed.entries)
                self.assertIn(godot3_font._SCRIPT_NAME, indexed.entries)
                self.assertIn(godot3_font._LICENSE_NAME, indexed.entries)
                script = godot_pck._payload(stream, indexed.entries[godot3_font._SCRIPT_NAME])
                self.assertIn(b"add_fallback(CJK_DATA)", script)
                self.assertIn(b"extra_spacing_top", script)
                self.assertIn("开始".encode(), godot_pck._payload(stream, indexed.entries["menu.tscn"]))
            override = (root / "override.cfg").read_text(encoding="utf-8")
            self.assertIn('Existing="*res://author.gd"', override)
            self.assertIn("[display]", override)
            self.assertIn(godot3_font._AUTOLOAD_BASE, override)


if __name__ == "__main__":
    unittest.main()
