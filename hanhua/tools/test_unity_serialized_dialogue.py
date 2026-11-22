import struct
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import unity_xuat


class SerializedDialogueTests(unittest.TestCase):
    def test_opaque_behaviour_emits_whole_serialized_fields_without_partial_matches(self):
        def serialized(text):
            data = text.encode("utf-8")
            return struct.pack("<I", len(data)) + data + bytes(-len(data) % 4)

        line = "まだ……戻れない。\nあと 3 日、待って。"
        another = "そこにいるのか？"
        free = "このあとへ"
        body = serialized(line) + serialized(another) + b"\xff\xff\xff\xff" + free.encode("utf-8")

        class Opaque:
            type = types.SimpleNamespace(name="MonoBehaviour")
            path_id = 17

            def get_raw_data(self):
                return body

            def parse_as_dict(self):
                raise ValueError("Missing game type tree")

        mod = types.SimpleNamespace(load=lambda _path: types.SimpleNamespace(objects=[Opaque()]))
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, {"UnityPy": mod}):
            f = Path(tmp) / "level0"
            f.write_bytes(b"fixture")
            keys, _ = unity_xuat.dump_file_jp_with_audit(f)
        self.assertEqual(keys, {line, another, free})
