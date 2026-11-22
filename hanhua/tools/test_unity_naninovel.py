from __future__ import annotations

import unittest
import struct
import sys
import tempfile
import types
from pathlib import Path
from unittest.mock import patch

import unity_naninovel as naninovel
import unity_xuat


class NaninovelLocalizationTests(unittest.TestCase):
    def test_declared_japanese_document_preserves_visible_tagged_line_and_markers(self):
        payload = (
            "; English <en> to Japanese <ja> localization document for 'EP01/1_1' Naninovel scenario script\n\n"
            "# ~abcde|~12345678\n"
            "; > Pilot: |#~abcde|[wait 0.5]\\|#~12345678|\n"
            "; <i>*turning*</i>|\\nHello.\n"
            "<i>*振り返って*</i>|\\n<rb>操縦</rb>席に戻る。\n\n"
            "# ~abcdef\n"
            "; source-only comment\n"
            "@print internal command\n\n"
            "# ~1234567\n"
            "; narration\n"
            "静かな自信\n"
        )
        self.assertEqual(
            naninovel.read_japanese_localization_records(payload),
            [
                naninovel.NaninovelLocalizationRecord(
                    ("~abcde", "~12345678"),
                    "<i>*振り返って*</i>|\\n<rb>操縦</rb>席に戻る。",
                ),
                naninovel.NaninovelLocalizationRecord(("~1234567",), "静かな自信"),
            ],
        )

    def test_requires_explicit_naninovel_english_to_japanese_declaration(self):
        payload = "# ~abcdef\n; English\n日本語\n"
        self.assertEqual(naninovel.read_japanese_localization_records(payload), [])

    def test_accepts_ja_jp_and_safe_non_hash_compiled_ids(self):
        payload = (
            "; English <en> to Japanese <ja-JP> localization document for 'EP01/1_1' Naninovel scenario script\n\n"
            "# aj0e5dea|id1\n; English source\n表示テキスト\n"
        )
        self.assertEqual(
            naninovel.read_japanese_localization_records(payload),
            [naninovel.NaninovelLocalizationRecord(("aj0e5dea", "id1"), "表示テキスト")],
        )

    def test_ambiguous_multiline_block_is_not_guessed(self):
        payload = (
            "; English <en> to Japanese <ja> localization document for 'EP01/1_1' Naninovel scenario script\n\n"
            "# ~abcdef\n一行目\n二行目\n"
        )
        self.assertEqual(naninovel.read_japanese_localization_records(payload), [])

    def test_reads_only_single_visible_english_comment_for_empty_japanese_record(self):
        payload = (
            "; English <en> to Japanese <ja-JP> localization document for 'EP01/4_1' Naninovel scenario script\n\n"
            "# id1\n; > Actor: |#id1|\n; A verified visible English line.\n\n"
            "# id2\n; > @choice internal\n; First\n; Second\n\n"
            "# id3\n; English with target\n日本語\n"
        )
        self.assertEqual(
            naninovel.read_empty_japanese_english_fallback_records(payload),
            [naninovel.NaninovelEnglishFallbackRecord(("id1",), "A verified visible English line.")],
        )

    def test_unity_reader_extracts_only_declared_visible_naninovel_records(self):
        name = b"episode_1"
        body = (
            "; English <en> to Japanese <ja> localization document for 'EP01/1_1' Naninovel scenario script\n\n"
            "# ~abcde\n; English source line\n<i>*振り返って*</i>|\\n<rb>操縦</rb>席へ。\n\n"
            "# ~fedcba\n; internal source\n@print ignored\n"
        ).encode("utf-8")
        raw = struct.pack("<I", len(name)) + name
        raw += b"\0" * ((-len(raw)) % 4) + struct.pack("<I", len(body)) + body
        raw += b"\0" * ((-len(raw)) % 4)
        obj = types.SimpleNamespace(
            type=types.SimpleNamespace(name="TextAsset"), path_id=9,
            parse_as_dict=lambda: {"m_Name": "episode_1", "m_Script": "lossy"},
            get_raw_data=lambda: raw,
        )
        fake = types.SimpleNamespace(load=lambda _: types.SimpleNamespace(objects=[obj]))
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, {"UnityPy": fake}):
            path = Path(tmp) / "scenario.bundle"
            path.write_bytes(b"fixture")
            keys, audit = unity_xuat.dump_file_jp_with_audit(path)
        expected = "<i>*振り返って*</i>|\\n<rb>操縦</rb>席へ。"
        self.assertEqual(keys, {expected})
        self.assertEqual(audit.key_sources[expected], {"scenario.bundle#path_id=9#naninovel_record=~abcde"})


if __name__ == "__main__":
    unittest.main()
