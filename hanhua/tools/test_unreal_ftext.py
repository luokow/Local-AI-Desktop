import struct
import tempfile
import unittest
from pathlib import Path

import unreal_ftext as ft
import unreal_text


def fstring(value):
    return ft._encode(value)


class UnrealFTextTests(unittest.TestCase):
    def test_extracts_only_strict_base_history_and_writes_legacy_locres(self):
        raw = struct.pack("<I", 0) + b"\0" + fstring("Widget") + struct.pack("<i", 33) + b"A" * 32 + b"\0" + fstring("Start game")
        rows = ft._items(raw, "Demo/Content/Blueprints/Menu.uexp")
        self.assertEqual([("Widget", "A" * 32, "Start game", "Demo/Content/Blueprints/Menu.uexp")], rows)
        table_raw = ft._legacy(rows, {"Start game": "开始游戏"})
        with self.subTest("legacy LocRes is readable"):
            from pathlib import Path
            import tempfile
            with tempfile.TemporaryDirectory() as work:
                path = Path(work) / "Game.locres"
                path.write_bytes(table_raw)
                table = unreal_text.Table.read(path)
                self.assertEqual(0, table.version)
                self.assertEqual("开始游戏", table.pool[0][0])
                signed_hash = struct.unpack("<i", struct.pack("<I", ft._crc32("Start game")))[0]
                self.assertIn(("Widget", "A" * 32, signed_hash), table.refs)

    def test_rejects_non_base_or_malformed_text(self):
        key = struct.pack("<i", 33) + b"A" * 32 + b"\0"
        self.assertEqual([], ft._items(struct.pack("<I", 0) + b"\1" + fstring("") + key + fstring("Start game"), "Demo/Content/UI.uexp"))
        self.assertEqual([], ft._items(struct.pack("<I", 1) + b"\0" + fstring("") + key + fstring("Start game"), "Demo/Content/UI.uexp"))

    def test_project_root_wins_when_engine_entries_are_listed_first(self):
        with tempfile.TemporaryDirectory() as work:
            pak = Path(work) / "Marie/Content/Paks/Marie-Windows.pak"
            pak.parent.mkdir(parents=True)
            pak.touch()
            entries = [
                "Engine/Content/Localization/Engine/en/Engine.locres",
                "Engine/Content/Blueprints/EngineMenu.uexp",
                "Marie/Config/DefaultGame.ini",
                "Engine/Config/BaseGame.ini",
                "Marie/Content/Blueprints/UI/MainMenu.uexp",
            ]
            project = ft._project_name(pak, entries)
            self.assertEqual("Marie", project)
            self.assertFalse(ft._authored(entries[1], project))
            self.assertTrue(ft._authored(entries[-1], project))
        self.assertTrue(ft._configured(
            "[Internationalization]\n+LocalizationPaths=%GAMEDIR%Content/Localization/Game\n",
            "[InternationalizationSettings]\nDefaultCulture=en\n",
        ))
        self.assertFalse(ft._configured(
            "[Internationalization]\n+LocalizationPaths=%GAMEDIR%Content/Localization/Engine\n",
            "DefaultCulture=en\n",
        ))

    def test_ini_removals_and_unrelated_sections_cannot_enable_ftext_fallback(self):
        base = "[Internationalization]\n+LocalizationPaths=%GAMEDIR%Content/Localization/Game\n"
        staged = "[/Script/UnrealEd.ProjectPackagingSettings]\n+CulturesToStage=en\n"
        self.assertFalse(ft._configured(base + "-LocalizationPaths=%GAMEDIR%Content/Localization/Game\n", staged))
        self.assertFalse(ft._configured(base, staged + "-CulturesToStage=en\n"))
        self.assertFalse(ft._configured(
            "[Unrelated]\n+LocalizationPaths=%GAMEDIR%Content/Localization/Game\n",
            "[Other]\nDefaultCulture=en\n",
        ))
