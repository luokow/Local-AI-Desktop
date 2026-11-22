"""Focused checks for safe cross-game StreamingAssets text pre-extraction."""

from __future__ import annotations

import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import unity_xuat


class StreamingPreextractTests(unittest.TestCase):
    def test_tmp_font_tables_and_line_break_assets_do_not_enter_dialogue(self):
        def obj(path_id, kind, name, text, component):
            script = types.SimpleNamespace(m_Namespace="TMPro", m_ClassName=component)
            return types.SimpleNamespace(
                type=types.SimpleNamespace(name=kind), path_id=path_id,
                parse_as_dict=lambda: {"m_Name": name, "m_Script": text},
                get_raw_data=lambda: text.encode(),
                parse_monobehaviour_head=lambda: types.SimpleNamespace(
                    m_Name=name, m_GameObject=types.SimpleNamespace(m_PathID=0),
                    m_Script=types.SimpleNamespace(read=lambda: script),
                ),
            )

        objects = [
            obj(1, "MonoBehaviour", "Display SDF", "ぁぃぅぇぉ", "TMP_FontAsset"),
            obj(2, "TextAsset", "LineBreaking Following Characters", "ゎヵヶぁぃぅぇぉ", ""),
            obj(3, "MonoBehaviour", "label", "ぁぃぅぇぉ", "TextMeshProUGUI"),
        ]
        fake = types.SimpleNamespace(load=lambda _: types.SimpleNamespace(objects=objects))
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, {"UnityPy": fake}):
            path = Path(tmp) / "sharedassets0.assets"
            path.write_bytes(b"fixture")
            keys, audit = unity_xuat.dump_file_jp_with_audit(path)
        self.assertEqual(keys, {"ぁぃぅぇぉ"})
        self.assertEqual(audit.key_sources["ぁぃぅぇぉ"], {"sharedassets0.assets#path_id=3"})

    def test_wide_bilingual_table_keeps_existing_translation_on_its_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "Example_Data" / "StreamingAssets"
            folder.mkdir(parents=True)
            (folder / "menu.tsv").write_text("id\tja\tzh-Hans\ten\n1\t次へ進む\t继续前进\tNext\n2\t秒\t秒\ts\n", encoding="utf-16")
            unity_xuat.dump_addressable_jp(root)
            text = unity_xuat.text_dir(root)
            values = unity_xuat.parse_xuat(text / unity_xuat.PREEXTRACT_NAME)
            self.assertEqual(values["次へ進む"], "继续前进")
            self.assertNotIn("继续前进", values)
            self.assertIn("秒", unity_xuat.japanese_string_table_review(text)[0])

    def test_json_uses_text_values_and_preserves_field_origin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dialogue.json"
            path.write_text(
                json.dumps(
                    {
                        "id": "開始イベント",
                        "lines": [{"speaker": "案内人", "text": "始めましょう"}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            keys, audit = unity_xuat.dump_streaming_text_with_audit(path)
            self.assertEqual(keys, {"案内人", "始めましょう"})
            self.assertNotIn("開始イベント", keys)
            self.assertEqual(
                audit.key_sources["始めましょう"],
                {"dialogue.json#$.lines[0].text"},
            )

    def test_declared_non_japanese_json_and_localized_csv_are_not_mixed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            english = folder / "english.json"
            english.write_text(
                json.dumps({"locale": "en-US", "text": "日本語の例文"}, ensure_ascii=False),
                encoding="utf-8",
            )
            keys, audit = unity_xuat.dump_streaming_text_with_audit(english)
            self.assertEqual(keys, set())
            self.assertEqual(audit.status, "skipped")

            table = folder / "localized.tsv"
            table.write_text(
                "id\tlocale\ttext\n1\ten-US\t日本語の例文\n2\tja-JP\t終了する\n",
                encoding="utf-8",
            )
            keys, audit = unity_xuat.dump_streaming_text_with_audit(table)
            self.assertEqual(keys, {"終了する"})
            self.assertEqual(
                audit.key_sources["終了する"],
                {"localized.tsv#row=2;column=2"},
            )

    def test_large_and_document_files_are_reported_or_excluded_without_reading_binary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            streaming = root / "Demo_Data" / "StreamingAssets"
            streaming.mkdir(parents=True)
            large = streaming / "dialogue.txt"
            large.write_bytes(b"x" * (unity_xuat.UNITY_STREAMING_TEXT_MAX_BYTES + 1))
            readme = streaming / "README.txt"
            readme.write_text("これは資料です", encoding="utf-8")
            binary = streaming / "voice.bin"
            binary.write_bytes("これは対象外".encode("utf-8"))

            files = {path.name for path in unity_xuat.iter_unity_streaming_text_files(root)}
            self.assertEqual(files, {"dialogue.txt"})
            keys, audit = unity_xuat.dump_streaming_text_with_audit(large)
            self.assertEqual(keys, set())
            self.assertEqual(audit.status, "skipped")
            self.assertIn("size limit", audit.error)

    def test_contextual_table_keys_are_kept_out_of_context_free_fill(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / unity_xuat.PREEXTRACT_SOURCES_NAME).write_text(
                json.dumps(
                    {
                        "contextual_only_string_table_keys": ["装備"],
                        "binary_localization_tables": [
                            {
                                "table": "Ui",
                                "rows": {
                                    "button": {"ja": "装備", "zh-Hans": "装备"},
                                    "state": {"ja": "装備", "zh-Hans": "已装备"},
                                },
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            contextual = unity_xuat.contextual_only_string_table_keys(folder)
            self.assertEqual(contextual, {"装備"})
            self.assertNotIn(
                "装備",
                unity_xuat.pending_for_fill({"装備": "装備"}, contextual_only_keys=contextual),
            )
            self.assertIn(
                "開始する",
                unity_xuat.pending_for_fill(
                    {"開始する": "開始する"}, contextual_only_keys=contextual
                ),
            )

    def test_standard_stringtable_reuses_same_collection_id_and_keeps_conflicts(self) -> None:
        def asset(path_id, locale, rows):
            return types.SimpleNamespace(
                path_id=path_id,
                type=types.SimpleNamespace(name="MonoBehaviour"),
                parse_as_dict=lambda: {
                    "m_TableCollectionName": "shared-ui",
                    "m_LocaleId": {"m_Code": locale},
                    "m_TableData": [
                        {"m_Id": key, "m_Localized": value} for key, value in rows.items()
                    ],
                },
                get_raw_data=lambda: b"not used",
            )

        objects = [
            asset(1, "zh-Hans", {"equip-button": "装备", "equip-state": "已装备", "start": "开始"}),
            asset(2, "ja-JP", {"equip-button": "装備", "equip-state": "装備", "start": "開始する"}),
        ]
        fake = types.SimpleNamespace(load=lambda _: types.SimpleNamespace(objects=objects))
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, {"UnityPy": fake}):
            root = Path(tmp)
            source = root / "Demo_Data" / "resources.assets"
            source.parent.mkdir()
            source.write_bytes(b"asset")
            unity_xuat.dump_addressable_jp(root)
            folder = unity_xuat.text_dir(root)
            report = json.loads(
                (folder / unity_xuat.PREEXTRACT_SOURCES_NAME).read_text(encoding="utf-8")
            )
            table = report["standard_localization_tables"][0]
            self.assertTrue(table["collection"].endswith(":shared-ui"))
            self.assertEqual(table["rows"]["equip-button"], {"ja": "装備", "zh-Hans": "装备"})
            self.assertEqual(report["contextual_only_string_table_keys"], ["装備"])
            self.assertEqual(unity_xuat.parse_xuat(folder / unity_xuat.PREEXTRACT_NAME)["開始する"], "开始")
            self.assertNotIn(
                "装備",
                unity_xuat.pending_for_fill(
                    {"装備": "装備"},
                    contextual_only_keys=unity_xuat.contextual_only_string_table_keys(folder),
                ),
            )

    def test_standard_table_rejects_cross_file_and_external_pointer_collisions(self) -> None:
        shared = {"m_FileID": 0, "m_PathID": 77}
        first = {"m_SharedData": shared}
        second = {"m_SharedData": shared}
        self.assertNotEqual(
            unity_xuat.standard_localization_collection(first, "first.assets"),
            unity_xuat.standard_localization_collection(second, "second.assets"),
        )
        external = {"m_SharedData": {"m_FileID": 1, "m_PathID": 77}}
        self.assertIsNone(unity_xuat.standard_localization_collection(external, "first.assets"))

    def test_standard_table_pairs_real_external_guid_and_rejects_local_index_collision(self) -> None:
        def pointer(guid, path):
            return types.SimpleNamespace(
                assets_file=types.SimpleNamespace(
                    externals=[types.SimpleNamespace(guid=guid, path=path)]
                )
            )

        shared = {"m_FileID": 1, "m_PathID": 700}
        guid = bytes(range(1, 17))
        ja_scope = unity_xuat._external_shared_scope(
            pointer(guid, "archive:/CAB-UI"), 1, 700
        )
        zh_scope = unity_xuat._external_shared_scope(
            pointer(guid, "archive:/CAB-Other-Local-Name"), 1, 700
        )
        self.assertEqual(ja_scope, zh_scope)
        other_scope = unity_xuat._external_shared_scope(
            pointer(b"x" * 16, "archive:/CAB-UI"), 1, 700
        )
        self.assertNotEqual(ja_scope, other_scope)

        ja = unity_xuat.standard_localization_table(
            {"m_LocaleId": {"m_Code": "ja-JP"}, "m_TableData": [{"m_Id": "title", "m_Localized": "開始"}], "m_SharedData": shared},
            "11",
            "ja.assets",
            ja_scope,
        )
        zh = unity_xuat.standard_localization_table(
            {"m_LocaleId": {"m_Code": "zh-Hans"}, "m_TableData": [{"m_Id": "title", "m_Localized": "开始"}], "m_SharedData": shared},
            "12",
            "zh.assets",
            zh_scope,
        )
        paired = list(unity_xuat.standard_bilingual_tables([ja, zh], "cross-bundle"))
        self.assertEqual(paired[0]["rows"]["title"], {"ja": "開始", "zh-Hans": "开始"})

    def test_managed_assembly_discovery_and_audit_use_only_user_string_offsets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            managed = root / "Demo_Data" / "Managed"
            managed.mkdir(parents=True)
            assembly = managed / "Assembly-CSharp.dll"
            assembly.write_bytes(b"placeholder")
            (managed / "Assembly-Other.dll").write_bytes(b"ignore")
            self.assertEqual(unity_xuat.iter_unity_managed_assemblies(root), [assembly])

            module = types.SimpleNamespace(
                managed_literal_strings=lambda _: iter(
                    [(41, "開始する"), (43, "asset/path"), (47, "説明 {0} 回")]
                )
            )
            with patch.dict(sys.modules, {"unity_managed_strings": module}):
                keys, audit = unity_xuat.dump_managed_literals_with_audit(assembly)
            self.assertEqual(keys, {"開始する", "説明 {0} 回"})
            self.assertEqual(audit.source_kind, "managed_literals")
            self.assertEqual(audit.key_sources["説明 {0} 回"], {"Assembly-CSharp.dll#US[47]"})

            broken = types.SimpleNamespace(
                managed_literal_strings=lambda _: (_ for _ in ()).throw(ValueError("bad metadata"))
            )
            with patch.dict(sys.modules, {"unity_managed_strings": broken}):
                keys, audit = unity_xuat.dump_managed_literals_with_audit(assembly)
            self.assertEqual(keys, set())
            self.assertEqual(audit.status, "failed")


if __name__ == "__main__":
    unittest.main()
