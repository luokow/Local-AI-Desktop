import struct
import tempfile
import unittest
from pathlib import Path

import unreal_text as ue


def make_table(value, version=2, source_hash=17):
    def string(s):
        raw = s.encode("utf-16-le") + b"\0\0"
        return struct.pack("<i", -(len(raw) // 2)) + raw
    head = (struct.pack("<iiI", 2, 1, 23) + string("Menu") + struct.pack("<i", 2)
            + b"".join(struct.pack("<I", 31) + string(key) + struct.pack("<Ii", source_hash, 0) for key in ("A", "B")))
    return ue.MAGIC + bytes([version]) + struct.pack("<q", 25 + len(head)) + head + struct.pack("<i", 1) + string(value) + struct.pack("<i", 2)


def make_legacy(value):
    def string(s):
        raw = s.encode("utf-16-le") + b"\0\0"
        return struct.pack("<i", -(len(raw) // 2)) + raw
    return struct.pack("<i", 1) + string("Menu") + struct.pack("<i", 1) + string("Start") + struct.pack("<I", 17) + string(value)


def make_compact(value):
    def string(s):
        raw = s.encode("utf-16-le") + b"\0\0"
        return struct.pack("<i", -(len(raw) // 2)) + raw
    head = struct.pack("<i", 1) + string("Menu") + struct.pack("<i", 1) + string("Start") + struct.pack("<Ii", 17, 0)
    return ue.MAGIC + bytes([1]) + struct.pack("<q", 25 + len(head)) + head + struct.pack("<i", 1) + string(value)


class UnrealTextTests(unittest.TestCase):
    def test_numeric_resolution_is_not_a_translation_candidate(self):
        self.assertFalse(ue._eligible("1920 x 1080"))
        self.assertTrue(ue._eligible("Resolution: 1920 x 1080"))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "Engine").mkdir()

    def slot(self, lang, value, **kwargs):
        f = self.root / "Demo/Content/Localization/Game" / lang / "Game.locres"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(make_table(value, **kwargs))
        return f

    def test_edits_only_source_slot_and_keeps_keys_and_refs(self):
        for version in (2, 3):
            src = self.slot("en", "Continue {n}", version=version)
            other = self.slot("fr", "Continue {n}")
            original = src.read_bytes()
            foreign = other.read_bytes()
            self.assertEqual("en", ue.inspect(self.root)["locale"])
            with self.assertRaises(ValueError):
                ue.write_translation(self.root, {"Continue {n}": "继续"})
            self.assertEqual(1, ue.write_translation(self.root, {"Continue {n}": "继续🌟 {n}"}))
            table = ue.Table.read(src)
            self.assertEqual("继续🌟 {n}", table.pool[0][0])
            self.assertEqual([0, 0], list(table.refs.values()))
            offset = int.from_bytes(original[17:25], "little")
            self.assertEqual(original[:offset + 4], src.read_bytes()[:offset + 4])
            self.assertEqual(foreign, other.read_bytes())

    def test_existing_chinese_must_match_source_hashes(self):
        self.slot("en", "Continue")
        self.slot("zh-Hans", "继续")
        self.assertEqual("already_zh", ue.inspect(self.root)["outcome"])
        self.slot("zh-Hans", "继续", source_hash=19)
        self.assertEqual("unsupported", ue.inspect(self.root)["outcome"])
        with self.assertRaises(ValueError):
            ue.write_translation(self.root, {"Continue": "继续！"})

    def test_truncated_unused_or_unknown_locale_is_not_ready(self):
        self.slot("fr", "Jouer")
        self.assertEqual("unsupported", ue.inspect(self.root)["outcome"])

    def test_legacy_and_compact_locres_round_trip_without_key_rewrite(self):
        for encoded, version in ((make_legacy("Start game"), 0), (make_compact("Start game"), 1)):
            with self.subTest(version=version):
                source = self.slot("en", "placeholder")
                source.write_bytes(encoded)
                self.assertEqual(("ready", 1), (ue.inspect(self.root)["outcome"], ue.inspect(self.root)["source_count"]))
                self.assertEqual(1, ue.write_translation(self.root, {"Start game": "开始游戏"}))
                table = ue.Table.read(source)
                self.assertEqual((version, "开始游戏"), (table.version, table.pool[0][0]))
        f = self.slot("en", "Continue")
        f.write_bytes(f.read_bytes()[:-1])
        self.assertEqual("unsupported", ue.inspect(self.root)["outcome"])
        f.write_bytes(make_table("Continue")[:-4] + struct.pack("<i", 0))
        self.assertEqual("unsupported", ue.inspect(self.root)["outcome"])
