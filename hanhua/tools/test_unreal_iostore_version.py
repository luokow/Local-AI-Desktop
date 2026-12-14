import tempfile
import unittest
from pathlib import Path

from unreal_iostore_version import matches_ue51


class IoStoreVersionTests(unittest.TestCase):
    header = "version: PerfectHashWithOverflow\ncontainer_header_version: Some(OptionalSegmentPackages)\n"

    def test_shipping_stamp_must_agree_with_header(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "Demo/Binaries/Win64/Demo-Win64-Shipping.exe"
            path.parent.mkdir(parents=True)
            for encoding in ("ascii", "utf-16-le"):
                path.write_bytes("++UE5+Release-5.1".encode(encoding))
                self.assertTrue(matches_ue51(root, self.header))
                self.assertFalse(matches_ue51(root, self.header.replace("OptionalSegmentPackages", "NoExportInfo")))
            path.write_bytes(b"++UE5+Release-5.10")
            self.assertFalse(matches_ue51(root, self.header))
            path.write_bytes(b"++UE5+Release-5.1\x00++UE5+Release-5.2")
            self.assertFalse(matches_ue51(root, self.header))

    def test_unrelated_launcher_cannot_select_native_writer(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "Other.exe").write_bytes(b"++UE5+Release-5.1")
            self.assertFalse(matches_ue51(root, self.header))
