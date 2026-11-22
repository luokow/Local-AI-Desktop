from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import struct

import unity_native_font as native


class NativeFontTests(unittest.TestCase):
    def test_already_covered_is_a_noop_result(self) -> None:
        result = native._already_covered(Path("C:/already-covered.assets"), [3], b"asset", b"donor")
        self.assertEqual(result.backup, "")
        self.assertEqual(result.source_font_ids, ())
        self.assertEqual(result.tmp_font_asset_ids, (3,))
        self.assertEqual(result.original_sha256, result.output_sha256)

    def test_recovery_manifest_contains_result_before_asset_replace(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            result = native._already_covered(folder / "resources.assets", [7], b"before", b"donor")
            native._write_recovery_manifest(folder, Path(result.asset), result, {7: ("中", "文")})
            manifest = next(folder.glob("*.font-patch.json"))
            record = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertEqual(record["original_sha256"], result.original_sha256)
            self.assertEqual(record["appended_characters"], {"7": "中文"})

    def test_missing_glyphs_handles_truncated_font(self) -> None:
        self.assertEqual(native.missing_glyphs(b"not-a-font", "中文A"), ("中", "文", "A"))

    def test_text_component_requires_matching_stored_source_and_font_pointer(self) -> None:
        tree = {"m_text": "原文", "m_fontAsset": {"m_FileID": 2, "m_PathID": 99}}
        self.assertEqual(native._text_component_font(tree, {"原文": "译文"}), ("译文", (2, 99)))
        self.assertIsNone(native._text_component_font(tree, {"别的": "译文"}))

    def test_normal_name_removes_only_unity_asset_suffixes(self) -> None:
        self.assertEqual(native._normal_name("NotoSansJP-Regular SDF"), native._normal_name("NotoSansJP-Regular"))
        self.assertNotEqual(native._normal_name("Anton SDF"), native._normal_name("NotoSansSC"))

    def test_typed_tmp_rejects_persisted_atlas_tables(self) -> None:
        class Object:
            type = type("Type", (), {"name": "MonoBehaviour"})()

            def read_typetree(self):
                return {"m_Name": "Noto SDF", "m_AtlasPopulationMode": 1,
                        "m_SourceFontFile": {"m_FileID": 0, "m_PathID": 4},
                        "m_CharacterTable": [object()], "m_GlyphTable": []}

        self.assertIsNone(native._typed_tmp_font(Object()))

    def test_default_chinese_font_has_a_clear_missing_font_error(self) -> None:
        # Do not depend on Windows in unit tests. The entry point reports a
        # useful reason before it reads or writes game resources.
        with mock.patch.object(native, "os") as mocked_os:
            mocked_os.environ.get.return_value = "Z:\\missing-windows"
            with self.assertRaisesRegex(native.NativeFontError, "NotoSansSC"):
                native._default_chinese_font()

    def test_tmp11_parser_requires_version_name_and_matching_source(self) -> None:
        class Script:
            m_Namespace = "TMPro"
            m_ClassName = "TMP_FontAsset"

        class Pointer:
            m_PathID = 0

        class ScriptPointer:
            def read(self):
                return Script()

        class Header:
            m_Name = "Example SDF"
            m_Script = ScriptPointer()
            m_GameObject = Pointer()

        class Object:
            type = type("Type", (), {"name": "MonoBehaviour"})()

            def parse_monobehaviour_head(self):
                return Header()

            def get_raw_data(self):
                pack = lambda value: struct.pack("<I", len(value)) + value + bytes((-len(value)) % 4)
                return b"\0" * 28 + pack(b"Example SDF") + pack(b"1.1.0") + b"\0" * 80 + struct.pack("<iq", 0, 7)

        font_trees = {7: {"m_Name": "Example", "m_FontData": b"font"}}
        self.assertEqual(native._tmp11_source_font(Object(), font_trees), ("Example SDF", 7))
