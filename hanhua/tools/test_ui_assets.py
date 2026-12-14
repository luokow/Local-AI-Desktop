from __future__ import annotations

import base64
import json
import tempfile
import unittest
from pathlib import Path

from ui_assets import iter_assets

# A valid, tiny transparent PNG.  Tests create their own disposable trees and
# never depend on a user game, a model, or an absolute local path.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAF/gL+3+aaTQAAAABJRU5ErkJggg=="
)


def write_png(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(PNG)


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


class UiAssetsPortableTests(unittest.TestCase):
    def test_plain_folder_is_recursive_ordered_and_isolates_bad_png(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "assets"
            write_png(root / "z.png")
            write_png(root / "nested" / "a.png")
            (root / "nested" / "bad.png").write_bytes(b"not a png")
            (root / "ignored.jpg").write_bytes(b"not examined")

            rows = list(iter_assets(root))

        self.assertEqual(
            [row[0] for row in rows], ["nested/a.png", "nested/bad.png", "z.png"]
        )
        self.assertEqual(rows[0], ("nested/a.png", PNG, None))
        self.assertIsNone(rows[1][1])
        self.assertIsInstance(rows[1][2], str)
        self.assertEqual(rows[2], ("z.png", PNG, None))

    def test_events_has_exact_references_and_excludes_unrelated_or_missing_names(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            game = Path(temporary) / "mz"
            system = {
                "encryptionKey": "00" * 16,
                "title1Name": "title",
                "battlerName": "enemy",
                "airship": {"characterName": "vehicle"},
            }
            write_json(game / "data" / "System.json", system)
            write_json(
                game / "data" / "Map001.json",
                {
                    "events": [
                        None,
                        {
                            "pages": [
                                {
                                    "list": [
                                        {
                                            "code": 231,
                                            "parameters": [1, "shown", 0, 0, 0, 0],
                                        },
                                        {
                                            "code": 231,
                                            "parameters": [2, "missing", 0, 0, 0, 0],
                                        },
                                        # A filename outside pictures is not a valid Show
                                        # Picture reference and must not traverse folders.
                                        {
                                            "code": 231,
                                            "parameters": [3, "../secret", 0, 0, 0, 0],
                                        },
                                    ]
                                }
                            ]
                        },
                    ]
                },
            )
            for relative in (
                "pictures/shown.png",
                "pictures/unrelated.png",
                "titles1/title.png",
                "enemies/enemy.png",
                "characters/vehicle.png",
                "characters/unrelated.png",
            ):
                write_png(game / "img" / relative)

            rows = list(iter_assets(game, "events"))

        self.assertEqual(
            [path for path, _data, _error in rows],
            [
                "characters/vehicle.png",
                "enemies/enemy.png",
                "pictures/shown.png",
                "titles1/title.png",
            ],
        )
        self.assertTrue(
            all(data == PNG and error is None for _path, data, error in rows)
        )

    def test_game_all_keeps_special_rpgmaker_suffixes_and_reports_each_bad_asset(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            game = Path(temporary) / "mv"
            write_json(
                game / "www" / "data" / "System.json", {"encryptionKey": "00" * 16}
            )
            write_png(game / "www" / "img" / "pictures" / "normal.png")
            # Plain PNG bytes with an encrypted suffix are still accepted by
            # decode_image; this also proves suffix enumeration is not PNG-only.
            write_png(game / "www" / "img" / "pictures" / "legacy.png_")
            bad = game / "www" / "img" / "pictures" / "damaged.rpgmvp"
            bad.write_bytes(b"broken encrypted image")

            rows = list(iter_assets(game, "all"))

        self.assertEqual(
            [path for path, _data, _error in rows],
            ["pictures/damaged.rpgmvp", "pictures/legacy.png_", "pictures/normal.png"],
        )
        self.assertIsNone(rows[0][1])
        self.assertIsInstance(rows[0][2], str)
        self.assertEqual(rows[1], ("pictures/legacy.png_", PNG, None))
        self.assertEqual(rows[2], ("pictures/normal.png", PNG, None))

    def test_scope_validation_and_non_game_events_are_explicit(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            plain = Path(temporary)
            with self.assertRaises(ValueError):
                list(iter_assets(plain, "events"))
            with self.assertRaises(ValueError):
                list(iter_assets(plain, "other"))


if __name__ == "__main__":
    unittest.main()
