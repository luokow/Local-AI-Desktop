"""Focused safety and evidence tests for the read-only game probe."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import game_probe


class GameProbeTests(unittest.TestCase):
    def write(self, path: Path, value: object = {"name": "テスト"}) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False), "utf-8")

    def test_requires_system_and_core_database_in_same_data_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.write(root / "data/System.json")
            self.write(root / "unrelated/data/Actors.json")
            self.assertEqual("unknown", game_probe.probe(root)["engine"])
            self.write(root / "data/Actors.json")
            self.assertEqual("rpgmaker-mv-mz", game_probe.probe(root)["engine"])

    def test_detects_web_deployment_data_pair(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.write(root / "www/data/System.json")
            self.write(root / "www/data/MapInfos.json")
            report = game_probe.probe(root)
            self.assertEqual("rpgmaker-mv-mz", report["engine"])
            self.assertIn("www/data/System.json", report["evidence"])

    def test_skips_private_and_reparse_directories_before_reading(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.write(root / "data/System.json")
            self.write(root / "data/Actors.json")
            self.write(root / "save/private.json", {"secret": "秘密です"})
            self.write(root / "junction/data/System.json")
            self.write(root / "junction/data/Actors.json")
            real = game_probe._is_reparse
            with mock.patch.object(game_probe, "_is_reparse", side_effect=lambda path: path.name == "junction" or real(path)):
                report = game_probe.probe(root)
            self.assertGreaterEqual(report["private_paths_skipped"], 2)
            self.assertNotIn("秘密", json.dumps(report, ensure_ascii=False))

    def test_bounds_text_reads_and_rejects_empty_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for index in range(4):
                self.write(root / "data" / f"Text{index}.json", {"name": "あ" * 50})
            report = game_probe.probe(root, sample_limit=12, sample_byte_limit=120)
            self.assertLessEqual(report["sample_bytes_read"], 120)
            self.assertEqual(120, report["sample_byte_limit"])
            with self.assertRaises(ValueError):
                game_probe.probe("")


if __name__ == "__main__":
    unittest.main()
