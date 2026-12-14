from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import rm_ui_appearance as appearance


REQUIRED = {
    "id",
    "rail",
    "canvas",
    "accent",
    "ink",
    "muted",
    "surface",
    "raised",
    "border",
    "rail_text",
    "rail_muted",
    "rail_selected",
    "accent_text",
    "accent_ink",
    "selection",
    "selection_text",
    "icon",
}


class AppearanceTests(unittest.TestCase):
    def test_private_review_follows_explicit_client_workspace_only(self):
        from unittest.mock import patch
        import os
        with tempfile.TemporaryDirectory() as name:
            base = Path(name)
            daily = base / "Local AI"
            daily.mkdir()
            (daily / "workspace.txt").write_text(str(daily), "utf8")
            for root, palette in [(daily, "lemon"), (base / "private", "orbit")]:
                (root / "data").mkdir(parents=True)
                (root / "data/appearance.json").write_text(json.dumps({"paletteId":palette}), "utf8")
            with patch.dict(os.environ, {"LOCALAPPDATA":name,"QWEN_LOCAL_CHAT_ROOT":str(base/"private")}):
                self.assertEqual(appearance.read_theme()["id"], "orbit")
                os.environ["QWEN_LOCAL_CHAT_ROOT"] = str(base/"absent")
                self.assertEqual(appearance.read_theme()["id"], "pine")
                del os.environ["QWEN_LOCAL_CHAT_ROOT"]
                self.assertEqual(appearance.read_theme()["id"], "lemon")

    def write(self, value: object) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "appearance.json"
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def test_builtin_snapshots_are_complete_and_readable(self):
        for preset in appearance.PRESETS:
            theme = appearance.read_theme(path=self.write({"PaletteId": preset}))
            self.assertEqual(set(theme), REQUIRED)
            self.assertEqual(theme["id"], preset)
            self.assertTrue(
                all(
                    value.startswith("#") and len(value) == 7
                    for key, value in theme.items()
                    if key != "id" and key != "icon"
                )
            )
            self.assertGreaterEqual(
                appearance.contrast(theme["ink"], theme["canvas"]), 4.5
            )
            self.assertGreaterEqual(
                appearance.contrast(theme["muted"], theme["raised"]), 4.5
            )
            self.assertGreaterEqual(
                appearance.contrast(theme["rail_text"], theme["rail"]), 4.5
            )
            self.assertGreaterEqual(
                appearance.contrast(theme["rail_muted"], theme["rail_selected"]), 4.5
            )
            self.assertGreaterEqual(
                appearance.contrast(theme["accent_text"], theme["accent"]), 4.5
            )
            self.assertGreaterEqual(
                appearance.contrast(theme["selection_text"], theme["selection"]), 4.5
            )

    def test_checked_in_catalog_matches_all_installer_snapshots_when_available(self):
        source = appearance._source_presets(appearance._active_workspace())
        if source:
            self.assertEqual(source, appearance._SNAPSHOTS)

    def test_saved_palette_overrides_builtin_without_trusting_custom_icon(self):
        path = self.write(
            {
                "paletteId": "pine",
                "saved": [
                    {
                        "id": "pine",
                        "name": "mine",
                        "colors": {
                            "rail": "#101112",
                            "canvas": "#F0F0F0",
                            "accent": "#703000",
                        },
                        "iconId": "icon-" + "a" * 64,
                    }
                ],
            }
        )
        theme = appearance.read_theme(path=path)
        self.assertEqual(
            (theme["id"], theme["rail"], theme["canvas"], theme["accent"]),
            ("pine", "#101112", "#F0F0F0", "#703000"),
        )
        self.assertEqual(theme["icon"], "")

    def test_custom_palette_is_used_only_with_three_valid_colors(self):
        good = self.write(
            {
                "paletteId": "custom",
                "customColors": {
                    "rail": "#18191A",
                    "canvas": "#F8F6EF",
                    "accent": "#24624F",
                },
            }
        )
        self.assertEqual(appearance.read_theme(path=good)["id"], "custom")
        bad = self.write(
            {
                "paletteId": "custom",
                "customColors": {
                    "rail": "red",
                    "canvas": "#F8F6EF",
                    "accent": "#24624F",
                },
            }
        )
        self.assertEqual(appearance.read_theme(path=bad)["id"], "pine")

    def test_missing_or_invalid_file_falls_back_to_pine(self):
        self.assertEqual(
            appearance.read_theme(path=Path("Z:/not-a-real-appearance.json"))["id"],
            "pine",
        )
        invalid = self.write("not an object")
        self.assertEqual(appearance.read_theme(path=invalid)["id"], "pine")

    def test_legacy_preset_uses_current_replacement(self):
        self.assertEqual(
            appearance.read_theme(path=self.write({"paletteId": "apricot"}))["id"],
            "lemon",
        )


if __name__ == "__main__":
    unittest.main()
