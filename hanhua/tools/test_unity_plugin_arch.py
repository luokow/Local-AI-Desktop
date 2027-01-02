"""Architecture checks for the Unity BepInEx installer."""
from __future__ import annotations

import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import unity_xuat


def pe(machine: int) -> bytes:
    data = bytearray(0x100)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, 0x80)
    data[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<H", data, 0x84, machine)
    return bytes(data)


def package(path: Path, machine: int) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("winhttp.dll", pe(machine))
        archive.writestr("BepInEx/core/BepInEx.Core.dll", b"fixture")
        archive.writestr("BepInEx/core/BepInEx.Unity.IL2CPP.dll", b"fixture")


class UnityPluginArchitectureTests(unittest.TestCase):
    def test_bruteforce_plugin_has_no_required_tmp_assembly(self) -> None:
        """Legacy UGUI-only IL2CPP games must load the helper without TMP."""
        root = Path(__file__).resolve().parent / "vendor" / "unity" / "bruteforce"
        source = (root / "AutoTranslatorBruteForceFixPlugin.cs").read_text(encoding="utf-8")
        project = (root / "BruteForceFix.csproj").read_text(encoding="utf-8")
        self.assertNotIn("using TMPro;", source)
        self.assertNotIn("<Reference Include=\"Unity.TextMeshPro\">", project)
        self.assertIn('"TMPro.TMP_Text, Unity.TextMeshPro"', source)

    def test_il2cpp_packages_select_the_matching_official_build(self) -> None:
        self.assertEqual(
            unity_xuat.plugin_zip_names("il2cpp", Path("x86.exe"), x64=False)[0][0],
            unity_xuat.IL2CPP_BEPINEX_X86,
        )
        self.assertEqual(
            unity_xuat.plugin_zip_names("il2cpp", Path("x64.exe"), x64=True)[0][0],
            unity_xuat.IL2CPP_BEPINEX_X64,
        )

    def test_bepinex_archive_machine_is_checked_before_install(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "wrong.zip"
            package(archive, unity_xuat.PE_MACHINE_X64)
            self.assertFalse(unity_xuat.bepinex_archive_matches_architecture(archive, x64=False))
            self.assertTrue(unity_xuat.bepinex_archive_matches_architecture(archive, x64=True))

    def test_ensure_il2cpp_rejects_a_wrong_architecture_cache_entry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wrong = Path(tmp) / unity_xuat.IL2CPP_BEPINEX_X86
            xuat = Path(tmp) / unity_xuat.IL2CPP_XUAT
            package(wrong, unity_xuat.PE_MACHINE_X64)
            with zipfile.ZipFile(xuat, "w") as archive:
                archive.writestr("BepInEx/plugins/XUnity.AutoTranslator/XUnity.AutoTranslator.Plugin.IL2CPP.dll", b"x")
            with (mock.patch.object(unity_xuat, "vendor_dirs", return_value=[Path(tmp)]),
                  mock.patch.object(unity_xuat, "_user_cache_dirs", return_value=[Path(tmp) / "cache"]),
                  mock.patch.object(unity_xuat.urllib.request, "urlopen", side_effect=AssertionError("offline"))):
                with self.assertRaisesRegex(FileNotFoundError, "架构"):
                    unity_xuat.ensure_plugin_zips("il2cpp", Path("game.exe"), x64=False)

    def test_install_replaces_wrong_runtime_and_preserves_translations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "game"
            root.mkdir()
            (root / "GameAssembly.dll").write_bytes(pe(unity_xuat.PE_MACHINE_X86))
            (root / "Game.exe").write_bytes(pe(unity_xuat.PE_MACHINE_X86))
            translation = root / "BepInEx/Translation/zh-CN/Text/01_filled.txt"
            translation.parent.mkdir(parents=True)
            translation.write_text("開始=开始\n", encoding="utf-8")
            plugin = root / "BepInEx/plugins/XUnity.AutoTranslator"
            plugin.mkdir(parents=True)
            (plugin / "XUnity.AutoTranslator.Plugin.IL2CPP.dll").write_bytes(b"existing")
            (root / "winhttp.dll").write_bytes(pe(unity_xuat.PE_MACHINE_X64))

            be = Path(tmp) / unity_xuat.IL2CPP_BEPINEX_X86
            xuat = Path(tmp) / unity_xuat.IL2CPP_XUAT
            package(be, unity_xuat.PE_MACHINE_X86)
            with zipfile.ZipFile(xuat, "w") as archive:
                archive.writestr("BepInEx/plugins/XUnity.AutoTranslator/XUnity.AutoTranslator.Plugin.IL2CPP.dll", b"new")
            with mock.patch.object(unity_xuat, "ensure_plugin_zips", return_value=[be, xuat]):
                unity_xuat.install_plugins(root, "il2cpp", root / "Game.exe")

            self.assertEqual(unity_xuat.pe_machine(root / "winhttp.dll"), unity_xuat.PE_MACHINE_X86)
            self.assertEqual(translation.read_text(encoding="utf-8"), "開始=开始\n")


if __name__ == "__main__":
    unittest.main()
