import json
import struct
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import unity_xuat as u
from unity_l10n_tables import read_json_localization_rows, read_rows, textasset_script_bytes


def encode_rows(rows):
    def string(value):
        data = value.encode()
        length = len(data)
        prefix = bytearray()
        while length >= 128:
            prefix.append(128 | length & 127)
            length >>= 7
        return prefix + bytes([length]) + data
    return struct.pack("<II", 1, len(rows)) + b"".join(string(k) + string(v) for k, v in rows)


class TableTests(unittest.TestCase):
    def test_shipped_alternatives_can_share_display_punctuation_but_not_different_words(self):
        self.assertIn(u.shipped_display_translation({"嘟...嘟...", "嘟…嘟…"}), {"嘟...嘟...", "嘟…嘟…"})
        self.assertIn(u.shipped_display_translation({"你好，请进。", "你好,请进。"}), {"你好，请进。", "你好,请进。"})
        self.assertIsNone(u.shipped_display_translation({"你有什么事？", "有什么事情？"}))
        self.assertIsNone(u.shipped_display_translation({"价格1,000元", "价格1，000元"}))
        self.assertIsNone(u.shipped_display_translation({"<b>你好...</b>", "<b>你好…</b>"}))

    def test_textasset_raw_script_keeps_utf8_when_typetree_is_lossy(self):
        name = b"LocalScriptTable"
        script = '{"Japanese":"何をしたいですか？","Chinese":"想要做什么？"}'.encode("utf8")
        raw = struct.pack("<I", len(name)) + name
        raw += b"\0" * ((-len(raw)) % 4)
        raw += struct.pack("<I", len(script)) + script
        raw += b"\0" * ((-len(raw)) % 4)
        self.assertEqual(textasset_script_bytes(raw, "LocalScriptTable"), script)
        with self.assertRaises(ValueError):
            textasset_script_bytes(raw, "WrongName")

    def test_json_rows_require_explicit_id_and_bilingual_columns(self):
        payload = json.dumps([
            {"id": "line.1", "Japanese": "装備", "Chinese": "装备", "English": "Equipment"},
            {"id": "line.2", "Japanese": "何をしますか？", "Chinese": "要做什么？"},
            {"id": "line.3", "Japanese": "続き", "Chinese": ""},
        ])
        self.assertEqual(read_json_localization_rows(payload), {
            "line.1": {"ja": "装備", "zh-Hans": "装备"},
            "line.2": {"ja": "何をしますか？", "zh-Hans": "要做什么？"},
            "line.3": {"ja": "続き", "zh-Hans": ""},
        })
        for malformed in (
            "[]", json.dumps([{"id": "x", "Japanese": "あ"}]),
            json.dumps([{"id": "x", "Japanese": "あ", "Chinese": "中"}, {"id": "x", "Japanese": "い", "Chinese": "中"}]),
            json.dumps([{"id": "x", "Japanese": "あ", "Chinese": "中"}, {"id": "y", "Japanese": 1, "Chinese": "中"}]),
        ):
            with self.subTest(payload=malformed), self.assertRaises(ValueError):
                read_json_localization_rows(malformed)

    def test_json_textasset_pairs_by_row_id_and_ignores_nonlocalized_json(self):
        def asset(name, script, index):
            return types.SimpleNamespace(
                type=types.SimpleNamespace(name="TextAsset"), path_id=index,
                parse_as_dict=lambda: {"m_Name": name, "m_Script": script},
                get_raw_data=lambda: script.encode(),
            )
        rows = json.dumps([
            {"id": "normal_1", "Japanese": "同じ", "Chinese": "上下文甲"},
            {"id": "normal_2", "Japanese": "同じ", "Chinese": "上下文乙"},
            {"id": "normal_3", "Japanese": "装備", "Chinese": "装备"},
            {"id": "normal_4", "Japanese": "続き", "Chinese": ""},
        ])
        objects = [
            asset("LocalScriptTable", rows, 1),
            asset("DialogTable", json.dumps([{"id": 1, "text_tag": "normal_1"}]), 2),
        ]
        fake = types.SimpleNamespace(load=lambda _: types.SimpleNamespace(objects=objects))
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, UnityPy=fake):
            root = Path(tmp)
            dest = root / "QA_Data" / "resources.assets"
            dest.parent.mkdir()
            dest.write_bytes(b"test")
            folder = u.text_dir(root)
            u.dump_addressable_jp(root)
            values = u.parse_xuat(folder / u.PREEXTRACT_NAME)
            self.assertEqual(values, {"同じ": "同じ", "装備": "装备", "続き": "続き"})
            report = json.loads((folder / u.PREEXTRACT_SOURCES_NAME).read_text("utf8"))
            table = report["json_localization_tables"][0]["rows"]
            self.assertEqual(table["normal_1"], {"ja": "同じ", "zh-Hans": "上下文甲"})
            self.assertEqual(report["contextual_only_string_table_keys"], ["同じ"])

    def test_seed_terms_reuses_real_translations_and_preserves_corrections(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            u.write_xuat(folder / u.TERMS_NAME, {"勝利": "勝利", "代講": "人工校订"})
            u.write_xuat(folder / u.PREEXTRACT_NAME, {"勝利": "胜利", "代講": "代授课", "体幹": "核心"})
            effective = u.load_all_maps(folder)
            with patch.object(u, "collect_term_keys", return_value=["勝利", "代講", "体幹"]):
                u.seed_terms_from_mapping(folder, effective)
            self.assertEqual(u.parse_xuat(folder / u.TERMS_NAME), {"勝利": "胜利", "代講": "人工校订", "体幹": "核心"})

    def test_decode_complete_rows_and_reject_invalid_files(self):
        rows = [("01_a", "あ" * 100 + "\n"), ("02", "")]
        data = encode_rows(rows)
        self.assertEqual(read_rows(data.decode("utf8", "surrogateescape")), dict(rows))
        for bad in (b"", data[:-1], data + b"x", encode_rows([("x", ""), ("x", "a")]), data[:8] + b"\x80" * 5):
            with self.subTest(data=bad[:9]), self.assertRaises(ValueError):
                read_rows(bad)

    def test_localized_rows_match_by_id_and_protect_reviewed_text(self):
        def asset(name, items, index):
            return types.SimpleNamespace(
                type=types.SimpleNamespace(name="TextAsset"), path_id=index,
                parse_as_dict=lambda: {"m_Name": name, "m_Script": encode_rows(items)},
                get_raw_data=lambda: "其他语言片段".encode(),
            )
        objects = [
            asset("L10nDialogChineseSimplifiedTable", [("b", "上下文乙"), ("a", "上下文甲"), ("c", "原厂译文"), ("d", "第一行\n第二行")], 1),
            asset("L10nDialogJapaneseTable", [("a", "同じ"), ("b", "同じ"), ("c", "修正した"), ("d", "一行目\n二行目"), ("e", "続き")], 2),
            asset("L10nDialogChineseTraditionalTable", [("c", "我的修訂")], 3),
        ]
        fake = types.SimpleNamespace(load=lambda _: types.SimpleNamespace(objects=objects))
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, UnityPy=fake):
            root = Path(tmp)
            dest = root / "QA_Data" / "resources.assets"
            dest.parent.mkdir()
            dest.write_bytes(b"test")
            folder = u.text_dir(root)
            u.write_xuat(folder / u.PREEXTRACT_NAME, {"修正した": "人工校订"})
            u.write_xuat(folder / u.VARIANT_NAME, {"一行目\n二行目": "自动生成的旧变体"})
            u.dump_addressable_jp(root)
            values = u.parse_xuat(folder / u.PREEXTRACT_NAME)
            self.assertEqual(values, {"修正した": "人工校订", "同じ": "同じ", "一行目\n二行目": "第一行\n第二行", "続き": "続き"})
            report = json.loads((folder / u.PREEXTRACT_SOURCES_NAME).read_text("utf8"))
            table = report["binary_localization_tables"][0]["rows"]
            self.assertEqual(table["a"], {"ja": "同じ", "zh-Hans": "上下文甲"})
            self.assertIsNone(table["e"]["zh-Hans"])
            self.assertEqual(u.dump_addressable_jp(root), 0)
