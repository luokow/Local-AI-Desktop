import struct
import unittest
from unittest.mock import patch

import unreal_iostore_fonts as fonts


def _fixture(title_import=-2, stride=96):
    names = ["Widget", "MainTitle", "Subtitle", "TextBlock", "Decorative_Font", "Font", "Package", "/Game/UI/Fonts/Decorative_Font", "Material"]
    name_map = b"".join(struct.pack("<i", len(name) + 1) + name.encode() + b"\0\0\0\0\0" for name in names)
    name_start = 127
    imports_at = name_start + len(name_map)
    exports_at = imports_at + 32 * 4
    raw = bytearray(exports_at + stride * 4)
    raw[name_start:name_start + len(name_map)] = name_map

    def imported(number, class_name, outer, object_name):
        at = imports_at + 32 * (number - 1)
        struct.pack_into("<i", raw, at + 8, class_name)
        struct.pack_into("<i", raw, at + 16, outer)
        struct.pack_into("<i", raw, at + 20, object_name)

    imported(1, 0, 0, 3)
    imported(2, 5, -3, 4)
    imported(3, 6, 0, 7)
    imported(4, 8, 0, 0)
    for index, (name_index, serial_offset, serial_size) in enumerate(((1, 100, 10), (2, 110, 10), (3, 120, 10), (3, 130, 10))):
        offset = exports_at + index * stride
        struct.pack_into("<i", raw, offset, -1)
        struct.pack_into("<i", raw, offset + 16, name_index)
        struct.pack_into("<q", raw, offset + 28, serial_size)
        struct.pack_into("<q", raw, offset + 36, len(raw) + serial_offset)
    uexp = bytearray(b"x" * 140)
    struct.pack_into("<i", uexp, 105, title_import)
    struct.pack_into("<i", uexp, 115, title_import)
    return {"Project/Content/UI/WB_MainMenu.uasset": bytes(raw), "Project/Content/UI/WB_MainMenu.uexp": bytes(uexp)}


class UnrealIoStoreFontTests(unittest.TestCase):
    def test_font_import_chain_binds_only_controls_referencing_font(self):
        calls = iter([[("", "title-key", "A Bardic Tale", "ignored")], [("", "subtitle-key", "The Troupe", "ignored")]])
        with patch("unreal_iostore_fonts.unreal_ftext._items", side_effect=lambda raw, asset: next(calls)):
            bindings = fonts.font_bindings(_fixture())
        self.assertEqual({("", "title-key"): "/Game/UI/Fonts/Decorative_Font", ("", "subtitle-key"): "/Game/UI/Fonts/Decorative_Font"}, bindings)

    def test_material_import_with_the_same_title_shape_does_not_bind(self):
        with patch("unreal_iostore_fonts.unreal_ftext._items", return_value=[("", "wrong", "Title", "ignored")]):
            self.assertEqual({}, fonts.font_bindings(_fixture(title_import=-4)))

    def test_ue51_export_stride_from_unaligned_import_table(self):
        with patch("unreal_iostore_fonts.unreal_ftext._items", return_value=[("", "title", "Survival Horror Demo", "")]):
            self.assertEqual({("", "title"): "/Game/UI/Fonts/Decorative_Font"},
                             fonts.font_bindings(_fixture(stride=104)))

    def test_non_umg_asset_does_not_scan_name_map(self):
        assets = {"Project/Content/Dialogue/Line.uasset": b"ordinary binary", "Project/Content/Dialogue/Line.uexp": b""}
        with patch("unreal_iostore_fonts._name_map", side_effect=AssertionError("must short-circuit")):
            self.assertEqual({}, fonts.font_bindings(assets))

    def test_textblock_without_base_ftext_reports_dynamic_font_family(self):
        with patch("unreal_iostore_fonts.unreal_ftext._items", return_value=[]):
            bindings, dynamic = fonts.widget_fonts(_fixture())
        self.assertEqual({}, bindings)
        self.assertEqual({"/Game/UI/Fonts/Decorative_Font"}, dynamic)


if __name__ == "__main__":
    unittest.main()
