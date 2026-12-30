import tempfile
from pathlib import Path
import unittest
from probe_payload import check_launch


class ProbePayloadTests(unittest.TestCase):
    def test_debug_build_alone_cannot_be_treated_as_an_unpacked_release(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            exe = folder / "QwenLocalChat.WinUI.exe"
            for name in [exe.name, "resources.pri", "App.xbf", "MainPage.xbf", "AppxManifest.xml"]:
                (folder / name).write_bytes(b"fixture")
            with self.assertRaisesRegex(RuntimeError, "Microsoft.WindowsAppRuntime.dll"):
                check_launch(exe, packaged=False)
            # The dedicated registration path runs inside a package.
            check_launch(exe, packaged=True)
            for name in ["Microsoft.WindowsAppRuntime.dll", "Microsoft.UI.Xaml.dll",
                         "Assets/AppIconMark.png", "Assets/AppIcon.ico", "Assets/LocalAiSignature.png"]:
                path = folder / name
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(b"fixture")
            check_launch(exe, packaged=False)
            generated = exe.with_suffix(".pri")
            generated.write_bytes(b"updated")
            # The two resources have the same size. XAML connection IDs can still differ.
            with self.assertRaisesRegex(RuntimeError, "resources.pri.*QwenLocalChat.WinUI.pri"):
                check_launch(exe, packaged=False)
            check_launch(exe, packaged=True)
            (folder / "resources.pri").write_bytes(generated.read_bytes())
            check_launch(exe, packaged=False)
            (folder / "MainPage.xbf").write_bytes(b"")
            with self.assertRaisesRegex(RuntimeError, "MainPage.xbf"):
                check_launch(exe, packaged=False)
