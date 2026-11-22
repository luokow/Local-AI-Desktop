import hashlib
import json
import struct
import tempfile
import unittest
from pathlib import Path

import unity_native_scene as native


def field(value):
    data = value.encode("utf-8")
    return struct.pack("<I", len(data)) + data + bytes((-len(data)) % 4)


class NativeSceneTests(unittest.TestCase):
    def test_bilingual_pair_requires_adjacent_complete_fields(self):
        raw = b"\0" * 16 + field("Am I really here?") + field("俺は本当にここにいるのだろうか？")
        pairs = native.bilingual_pairs(raw)
        self.assertEqual([(source.text, target.text) for source, target in pairs], [
            ("俺は本当にここにいるのだろうか？", "Am I really here?"),
        ])
        separated = field("Am I really here?") + b"\0\0\0\0" + field("俺は本当にここにいるのだろうか？")
        self.assertEqual(native.bilingual_pairs(separated), [])

    def test_rewrite_refuses_changed_source_and_updates_only_target_field(self):
        raw = field("The world is broken.") + field("この世界は壊れてしまった。")
        source, target = native.bilingual_pairs(raw)[0]
        record = {
            "source_ordinal": source.ordinal,
            "target_ordinal": target.ordinal,
            "source": source.text,
            "target": target.text,
        }
        updated, count = native._rewrite_object(raw, [record], {
            source.text: "这个世界已经崩坏了。",
        })
        self.assertEqual(count, 1)
        fields = native.aligned_utf8_fields(updated)
        self.assertEqual([item.text for item in fields], ["这个世界已经崩坏了。", source.text])
        with self.assertRaisesRegex(RuntimeError, "内容已改变"):
            native._rewrite_object(field("Changed.") + field(source.text), [record], {
                source.text: "这个世界已经崩坏了。",
            })

    def test_rewrite_keeps_unfilled_and_rejects_untranslated_japanese(self):
        raw = field("I will survive.") + field("生き延びる。")
        source, target = native.bilingual_pairs(raw)[0]
        record = {"source_ordinal": source.ordinal, "target_ordinal": target.ordinal,
                  "source": source.text, "target": target.text}
        untouched, count = native._rewrite_object(raw, [record], {source.text: source.text})
        self.assertEqual((untouched, count), (raw, 0))

    def test_single_language_field_retains_english_key_for_later_revision(self):
        raw = field(" Death wish, huh?")
        source = native.aligned_utf8_fields(raw)[0]
        record = {"source_ordinal": source.ordinal, "target_ordinal": source.ordinal,
                  "source": source.text, "target": source.text, "source_language": "en"}
        written, count = native._rewrite_object(raw, [record], {source.text: " 想找死吗？"})
        self.assertEqual(count, 1)
        translated = native.aligned_utf8_fields(written)[0].text
        record["target"] = translated
        revised, count = native._rewrite_object(written, [record], {source.text: " 真想找死吗？"})
        self.assertEqual((native.aligned_utf8_fields(revised)[0].text, count), (" 真想找死吗？", 1))

    def test_format_signature_must_match(self):
        raw = field("Day {0}") + field("あと{0}日")
        source, target = native.bilingual_pairs(raw)[0]
        record = {"source_ordinal": source.ordinal, "target_ordinal": target.ordinal,
                  "source": source.text, "target": target.text}
        updated, count = native._rewrite_object(raw, [record], {source.text: "第{0}天"})
        self.assertEqual(count, 1)
        self.assertNotEqual(updated, raw)
        untouched, count = native._rewrite_object(raw, [record], {source.text: "第几天"})
        self.assertEqual((untouched, count), (raw, 0))

    def test_translation_keeps_visible_controls_and_outer_whitespace(self):
        source = " <b>Day {0}</b>{/b}\\n\r\n"
        good = " <b>第{0}天</b>{/b}\\n\r\n"
        # The source language contract is tested directly here: a normal
        # Chinese sentence may replace prose, but renderer tokens are exact.
        self.assertTrue(native._safe_translation(source, good, "en"))
        self.assertFalse(native._safe_translation(source, " <b>第{0}天</b>\\n\n", "en"))
        self.assertFalse(native._safe_translation(source, "<b>第{0}天</b>{/b}\\n\r\n", "en"))

    def test_verified_fungus_stringdata_uses_its_direct_offset(self):
        raw = b"\0" * 0x28 + field("[Setting]")
        source = native._fungus_string_data_field(raw)
        self.assertEqual((source.ordinal, source.text), (native.FUNGUS_STRING_DATA_ORDINAL, "[Setting]"))
        record = {"source_ordinal": source.ordinal, "target_ordinal": source.ordinal,
                  "source": source.text, "target": source.text, "source_language": "en"}
        updated, count = native._rewrite_object(raw, [record], {"[Setting]": "[设置]"})
        self.assertEqual((native._fungus_string_data_field(updated).text, count), ("[设置]", 1))

    def test_fungus_language_rejects_code_and_existing_chinese(self):
        self.assertEqual(native._fungus_source_language("[Setting]"), "en")
        self.assertEqual(native._fungus_source_language("こんにちは"), "ja")
        self.assertIsNone(native._fungus_source_language("已经汉化"))
        self.assertIsNone(native._fungus_source_language("{$playerName}"))

    def test_pending_publish_recovers_only_the_verified_saved_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / "Toy_Data" / "level0"
            target.parent.mkdir()
            saved = b"saved container"
            target.write_bytes(saved)
            old_record = {"container": "Toy_Data/level0", "object_path_id": 1}
            new_record = {"container": "Toy_Data/level0", "object_path_id": 1, "target": "中文"}
            manifest_path = root / "BepInEx/Translation/zh-CN/Text/00_native_scene_sources.json"
            manifest_path.parent.mkdir(parents=True)
            manifest_path.write_text(json.dumps({"schema": 1, "records": [old_record]}), encoding="utf8")
            (root / ".localai-native-pending.json").write_text(json.dumps({
                "schema": 1,
                "container": "Toy_Data/level0",
                "before_sha256": hashlib.sha256(b"original container").hexdigest(),
                "saved_sha256": hashlib.sha256(saved).hexdigest(),
                "records": [new_record],
            }), encoding="utf8")
            native._recover_pending(root)
            self.assertEqual(json.loads(manifest_path.read_text("utf8"))["records"], [new_record])
            self.assertFalse((root / ".localai-native-pending.json").exists())


if __name__ == "__main__":
    unittest.main()
