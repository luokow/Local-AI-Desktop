import hashlib
import io
import json
import sys
import unittest
import base64
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFont

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import game_texture_local as textures


class GameTextureTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.key = bytes.fromhex("01" * 16)
        self.source = self.make_game("source")
        self.copy = self.make_game("copy")
        self.profiles = self.root / "profiles"
        self.profiles.mkdir()

    def make_game(self, name):
        root = self.root / name
        (root / "data").mkdir(parents=True)
        (root / "img" / "ui").mkdir(parents=True)
        (root / "data" / "System.json").write_text(
            json.dumps({"encryptionKey": self.key.hex()}), encoding="utf-8"
        )
        return root

    def status_png(self, word="状態"):
        image = Image.new("RGBA", (79, 25), (199, 199, 199, 255))
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 0, 78, 24), outline=(80, 20, 50, 255), width=2)
        draw.text((8, 1), word, font=ImageFont.truetype("C:/Windows/Fonts/Dengb.ttf", 20), fill=(107, 67, 15, 255))
        return textures.png_from_image(image)

    def write_encrypted(self, game, png):
        path = game / "img" / "ui" / "status.rpgmvp"
        path.write_bytes(textures.encode_image(png, True, self.key))
        return path

    def write_plain(self, game, name, png):
        path = game / "img" / "ui" / name
        path.write_bytes(png)
        return path

    def profile(self, source, legacy, current):
        image = textures.image_from_png(current)
        patch = base64.b64encode(current).decode("ascii")
        (self.profiles / "fixture.json").write_text(
            json.dumps(
                {
                    "rules": [
                        {
                            "path": "ui/status.rpgmvp",
                            "operation": "paste_patch",
                            "source_sha256": hashlib.sha256(source).hexdigest(),
                            "legacy_sha256": hashlib.sha256(legacy).hexdigest(),
                            "current_sha256": hashlib.sha256(current).hexdigest(),
                            "current_rgba_sha256": textures.rgba_sha256(current),
                            "patch": {
                                "encoding": "base64-png", "data": patch,
                                "sha256": hashlib.sha256(current).hexdigest(),
                                "box": [0, 0, image.width, image.height],
                                "expected_size": [image.width, image.height],
                            },
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )

    def patched_png(self, png):
        image = textures.image_from_png(png)
        image.putpixel((0, 0), (1, 2, 3, 4))
        return textures.png_from_image(image)

    def test_encrypted_source_is_updated_and_idempotent(self):
        source = self.status_png()
        legacy = self.status_png("状态")
        self.write_encrypted(self.source, source)
        expected = self.patched_png(source)
        self.profile(source, legacy, expected)

        receipt = textures.apply_game_textures(self.source, profile_root=self.profiles)
        self.assertEqual((receipt.eligible, receipt.updated, receipt.failed), (1, 1, 0))
        payload, encrypted = textures.decode_image(self.source / "img/ui/status.rpgmvp", self.key)
        self.assertTrue(encrypted)
        self.assertEqual(payload, expected)

        second = textures.apply_game_textures(self.source, profile_root=self.profiles)
        self.assertEqual((second.already_current, second.updated), (1, 0))

    def test_legacy_updates_without_a_backup_and_unknown_is_preserved(self):
        source = self.status_png()
        legacy = self.status_png("状态")
        expected = self.patched_png(source)
        self.profile(source, legacy, expected)
        self.write_encrypted(self.source, source)
        target = self.write_encrypted(self.copy, legacy)

        no_source = textures.apply_game_textures(self.copy, profile_root=self.profiles)
        self.assertEqual((no_source.updated, no_source.skipped), (1, 0))
        self.assertEqual(textures.decode_image(target, self.key)[0], expected)

        custom = self.status_png("自定义")
        self.write_encrypted(self.copy, custom)
        unknown = textures.apply_game_textures(
            self.copy, source_root=self.source, profile_root=self.profiles
        )
        self.assertEqual((unknown.custom_or_unknown, unknown.updated), (1, 0))
        self.assertEqual(textures.decode_image(target, self.key)[0], custom)

    def test_unrelated_game_needs_neither_pillow_nor_encryption_key(self):
        plain = self.root / "plain"
        (plain / "data").mkdir(parents=True)
        (plain / "img").mkdir()
        (plain / "data" / "System.json").write_text("{}", encoding="utf-8")
        (self.profiles / "unrelated.json").write_text(
            json.dumps({"rules": [{"path": "ui/does-not-exist.png", "operation": "paste_patch"}]}),
            encoding="utf-8",
        )
        receipt = textures.apply_game_textures(plain, profile_root=self.profiles)
        self.assertEqual((receipt.updated, receipt.failed, receipt.skipped), (0, 0, 1))

    def test_plain_png_patch_is_hash_gated_and_idempotent(self):
        source_image = Image.new("RGBA", (8, 6), (10, 20, 30, 255))
        source = textures.png_from_image(source_image)
        patch_image = Image.new("RGBA", (3, 2), (220, 40, 60, 255))
        patch = textures.png_from_image(patch_image)
        expected_image = source_image.copy()
        expected_image.paste(patch_image, (2, 3))
        expected = textures.png_from_image(expected_image)
        target = self.write_plain(self.copy, "patch.png", source)
        (self.profiles / "patch.json").write_text(
            json.dumps({"rules": [{
                "path": "ui/patch.png", "operation": "paste_patch",
                "source_sha256": hashlib.sha256(source).hexdigest(),
                "current_sha256": hashlib.sha256(expected).hexdigest(),
                "patch": {
                    "encoding": "base64-png", "data": base64.b64encode(patch).decode("ascii"),
                    "sha256": hashlib.sha256(patch).hexdigest(), "box": [2, 3, 5, 5],
                    "expected_size": [3, 2],
                },
            }]}), encoding="utf-8",
        )
        receipt = textures.apply_game_textures(self.copy, profile_root=self.profiles)
        self.assertEqual((receipt.eligible, receipt.updated, receipt.failed), (1, 1, 0))
        self.assertEqual(target.read_bytes(), expected)
        second = textures.apply_game_textures(self.copy, profile_root=self.profiles)
        self.assertEqual((second.already_current, second.updated), (1, 0))

    def test_unreadable_same_path_is_preserved_as_unknown(self):
        raw = textures.RPGMV_HEADER + (b"not-a-valid-encrypted-png" * 2)
        target = self.copy / "img" / "ui" / "status.rpgmvp"
        target.write_bytes(raw)
        (self.copy / "data" / "System.json").write_text("{}", encoding="utf-8")
        (self.profiles / "fixture.json").write_text(
            json.dumps({"rules": [{"path": "ui/status.rpgmvp", "operation": "paste_patch"}]}),
            encoding="utf-8",
        )
        receipt = textures.apply_game_textures(self.copy, profile_root=self.profiles)
        self.assertEqual((receipt.custom_or_unknown, receipt.failed, receipt.updated), (1, 0, 0))
        self.assertEqual(target.read_bytes(), raw)


if __name__ == "__main__":
    unittest.main()
