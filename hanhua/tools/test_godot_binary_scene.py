import struct
import unittest

import godot_binary_scene


def _text(value):
    data = value.encode("utf-8") + b"\0"
    return struct.pack("<I", len(data)) + data


def _string(value):
    return struct.pack("<I", 5) + _text(value)


def _integer(value):
    return struct.pack("<Ii", 3, value)


def _array(values):
    return struct.pack("<II", 30, len(values)) + b"".join(values)


def _dictionary(items):
    return struct.pack("<II", 26, len(items)) + b"".join(_string(key) + value for key, value in items)


def _packed_strings(values):
    return struct.pack("<II", 34, len(values)) + b"".join(_text(value) for value in values)


def _packed_ints(values):
    return struct.pack("<II", 32, len(values)) + struct.pack("<" + "i" * len(values), *values)


def fixture(*, shared_nonvisible=False):
    # The layout is the Godot 4.5 PackedScene _bundled format, not a string
    # search fixture: Label and Button records point to their variants by index.
    names = ["Menu", "Label", "Button", "text", "metadata"]
    variants = [_string("Welcome"), _string("Play"), _string("Quit")]
    nodes = [
        -1, -1, 0, 0, -1, 1 if shared_nonvisible else 0,
        *([4, 1] if shared_nonvisible else []), 0,  # root metadata can share Play's variant
        0, 0, 1, 0, -1, 1, 3, 0, 0,  # Label.text -> Welcome
        0, 0, 2, 0, -1, 1, 3, 1, 0,  # Button.text -> Play
        0, 0, 2, 0, -1, 1, 3, 2, 0,  # Button.text -> Quit
    ]
    bundled = _dictionary([
        ("names", _packed_strings(names)),
        ("variants", _array(variants)),
        ("node_count", _integer(4)),
        ("nodes", _packed_ints(nodes)),
        ("conn_count", _integer(0)),
        ("conns", _packed_ints([])),
        ("version", _integer(3)),
    ])
    body = _text("PackedScene") + struct.pack("<I", 2)
    body += struct.pack("<I", 0) + bundled  # string table index: _bundled
    body += struct.pack("<I", 1) + struct.pack("<I", 1)  # script = nil
    header = b"RSRC" + struct.pack("<5I", 0, 0, 4, 5, 6) + _text("PackedScene")
    header += struct.pack("<QIQ", 0, 3, 0) + bytes(44)
    header += struct.pack("<I", 2) + _text("_bundled") + _text("script")
    header += struct.pack("<II", 0, 1) + _text("local://PackedScene_test")
    resource_offset = len(header) + 8
    return header + struct.pack("<Q", resource_offset) + body + b"RSRC"


class GodotBinarySceneTests(unittest.TestCase):
    def test_extracts_only_direct_button_and_label_text(self):
        raw = fixture()
        self.assertEqual(["Welcome", "Play", "Quit"], godot_binary_scene.sources(raw))
        self.assertNotIn("Menu", godot_binary_scene.sources(raw))

    def test_rewrites_only_indexed_visible_variants_and_reparses(self):
        raw = fixture()
        translated, used = godot_binary_scene.translate(raw, {"Welcome": "欢迎", "Play": "开始"})
        self.assertEqual({"Welcome", "Play"}, used)
        # Inspection intentionally omits already-Chinese text; it must still
        # retain the remaining eligible English Button text.
        self.assertEqual(["Quit"], godot_binary_scene.sources(translated))
        self.assertTrue(translated.startswith(b"RSRC") and translated.endswith(b"RSRC"))

    def test_non_rsrc_and_malformed_scene_are_left_untouched(self):
        for raw in (b"RSCCnot-supported", fixture()[:-9]):
            self.assertEqual([], godot_binary_scene.sources(raw))
            self.assertEqual((raw, set()), godot_binary_scene.translate(raw, {"Play": "开始"}))

    def test_bad_mapping_is_rejected_without_writing(self):
        raw = fixture()
        with self.assertRaises(ValueError):
            godot_binary_scene.translate(raw, {"Play": " "})
        with self.assertRaises(ValueError):
            godot_binary_scene.translate(raw, {"Play": "Play"})

    def test_shared_nonvisible_variant_is_not_offered_or_rewritten(self):
        raw = fixture(shared_nonvisible=True)
        self.assertEqual(["Welcome", "Quit"], godot_binary_scene.sources(raw))
        output, used = godot_binary_scene.translate(raw, {"Play": "开始", "Quit": "退出"})
        self.assertEqual({"Quit"}, used)
        selected = godot_binary_scene._visible_values(output, include_noneligible=True)[0].values()
        self.assertNotIn("Play", selected)  # still rejected due to the shared metadata reference
        self.assertIn("退出", selected)
        self.assertIn(b"Play\0", output)
        self.assertNotIn("开始".encode("utf-8"), output)


if __name__ == "__main__":
    unittest.main()
