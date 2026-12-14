import hashlib
import json
import struct
import tempfile
import unittest
from pathlib import Path

import hinano_asar_inspect as h


class HinanoContractTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.original = Path(directory.name) / "app.asar"
        self.output = self.original.with_name("translated.asar")
        self.js = 'const sentinel="はじめから"; const menu=[' + ",".join(
            '{key:"%s",label:"%s",sub:"%s",onSelect:open}' % (key, label, sub)
            for (key, sub), label in h.MENU.items()) + '];'
        rows = [{"cmd": "text", "text": "こんにちは", "name": "A"}, {"cmd": "bg", "text": "asset.png"}]
        self.rows = rows
        files = {h.PACKAGE: b'{"name":"hinano-game"}', h.RENDERER: self.js.encode(),
                 h.SCENARIO: json.dumps({"common_start": rows}).encode(), ("app", "asset"): b"12345678"}
        tree = {"files": {}}
        payload = bytearray()
        for parts, value in files.items():
            node = tree
            for part in parts[:-1]:
                node = node["files"].setdefault(part, {"files": {}})
            size = 256
            node["files"][parts[-1]] = {"size": len(value), "offset": str(len(payload)), "integrity": {
                "algorithm":"SHA256", "blockSize": size, "hash": hashlib.sha256(value).hexdigest(),
                "blocks": [hashlib.sha256(value[i:i + size]).hexdigest() for i in range(0, len(value), size)]}}
            payload.extend(value)
        raw = json.dumps(tree).encode()
        encoded = raw + bytes(-len(raw) % 4)
        self.original.write_bytes(struct.pack("<4I", 4, 8 + len(encoded), 4 + len(encoded), len(raw)) + encoded + payload)

    def test_only_visible_fields_are_eligible_and_unknown_mapping_creates_no_copy(self):
        self.assertEqual(set(h.MENU.values()) | {"こんにちは"}, set(h.visible_sources(self.original)))
        with self.assertRaises(ValueError):
            h.write_translated_copy(self.original, self.output, {"asset.png": "无效"})
        self.assertFalse(self.output.exists())

    def test_menu_escaping_and_dialogue_preserve_original_control_data_and_asset(self):
        baseline = self.original.read_bytes()
        menu = '点"开始"\\继续'
        report = h.write_translated_copy(self.original, self.output, {"はじめから": menu, "こんにちは": "你好"})
        header, start = h._header(self.output)
        renderer = h._read(self.output, header, start, h.RENDERER).decode()
        self.assertIn('const sentinel="はじめから"', renderer)
        self.assertEqual(menu, json.loads(next(h.LABEL.finditer(renderer))[2]))
        story = json.loads(h._read(self.output, header, start, h.SCENARIO))
        self.assertEqual([dict(self.rows[0], text="你好"), self.rows[1]], story["common_start"])
        self.assertEqual(b"12345678", h._read(self.output, header, start, ("app", "asset")))
        self.assertEqual(1, report["changed_dialogue"])
        self.assertEqual(baseline, self.original.read_bytes())

    def test_reusing_output_preserves_its_contents(self):
        self.output.write_bytes(b"existing copy")
        with self.assertRaises(FileExistsError):
            h.write_translated_copy(self.original, self.output, {"こんにちは": "你好"})
        self.assertEqual(b"existing copy", self.output.read_bytes())


if __name__ == "__main__":
    unittest.main()
