import struct
import tempfile
import unittest
from pathlib import Path

from unity_managed_strings import managed_literal_strings


def managed_image(heap: bytes, *, pe64: bool) -> bytes:
    image = bytearray(0x400 + len(heap))
    pe = 0x80
    image[:2] = b"MZ"
    struct.pack_into("<I", image, 0x3C, pe)
    image[pe:pe + 4] = b"PE\0\0"
    opt = pe + 24
    dirs = 112 if pe64 else 96
    opt_size = dirs + 16 * 8
    struct.pack_into("<H", image, pe + 6, 1)
    struct.pack_into("<H", image, pe + 20, opt_size)
    struct.pack_into("<H", image, opt, 0x20B if pe64 else 0x10B)
    struct.pack_into("<I", image, opt + dirs - 4, 16)
    struct.pack_into("<II", image, opt + dirs + 14 * 8, 0x2000, 72)
    section = opt + opt_size
    struct.pack_into("<IIII", image, section + 8, len(image) - 0x200, 0x2000, len(image) - 0x200, 0x200)
    root = 0x250
    struct.pack_into("<II", image, 0x208, 0x2050, 0x70 + len(heap))
    image[root:root + 4] = b"BSJB"
    struct.pack_into("<I", image, root + 12, 4)
    struct.pack_into("<H", image, root + 22, 2)
    struct.pack_into("<II", image, root + 24, 0x40, 8)
    image[root + 32:root + 41] = b"#Strings\0"
    struct.pack_into("<II", image, root + 44, 0x70, len(heap))
    image[root + 52:root + 56] = b"#US\0"
    image[root + 0x40:root + 0x48] = "読み飛ば".encode("utf-16-le")
    image[root + 0x70:root + 0x70 + len(heap)] = heap
    return bytes(image)


class ManagedStringsTests(unittest.TestCase):
    def test_reads_only_user_heap_preserving_ids_and_templates(self):
        text = "残り {0} 秒です。"
        for pe64 in (False, True):
            with self.subTest(pe64=pe64), tempfile.TemporaryDirectory() as temp:
                path = Path(temp) / "Assembly-CSharp.dll"
                raw = text.encode("utf-16-le") + b"\x01"
                long = ("あ" * 100).encode("utf-16-le") + b"\x01"
                heap = b"\0" + bytes([len(raw)]) + raw + (0x8000 + len(long)).to_bytes(2, "big") + long
                path.write_bytes(managed_image(heap, pe64=pe64))
                self.assertEqual(list(managed_literal_strings(path)), [(1, text), (2 + len(raw), "あ" * 100)])

    def test_rejects_truncated_metadata_instead_of_scanning_arbitrary_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "Assembly-CSharp.dll"
            path.write_bytes(managed_image(b"\0\x0f\x42", pe64=True))
            with self.assertRaises(ValueError):
                list(managed_literal_strings(path))
