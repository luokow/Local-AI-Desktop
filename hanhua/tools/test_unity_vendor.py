"""Offline Unity installer tests. All archives and games here are inert fixtures."""
from __future__ import annotations

import io
import json
import os
import struct
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import one_click_unity
import unity_manage
import unity_xuat as xu
from test_unity_plugin_arch import pe
from test_unity_managed_strings import managed_image


IL64 = "BepInEx-Unity.IL2CPP-win-x64-6.0.0-be.785+6abdba4.zip"
IL86 = "BepInEx-Unity.IL2CPP-win-x86-6.0.0-be.785+6abdba4.zip"
MONO64 = "BepInEx_win_x64_5.4.23.2.zip"
MONO86 = "BepInEx_win_x86_5.4.23.2.zip"
IL_XUAT = "XUnity.AutoTranslator-BepInEx-IL2CPP-5.6.2.zip"
MONO_XUAT = "XUnity.AutoTranslator-BepInEx-5.6.2.zip"
IL_PLUGIN = "BepInEx/plugins/XUnity.AutoTranslator/XUnity.AutoTranslator.Plugin.BepInEx-IL2CPP.dll"
MONO_PLUGIN = "BepInEx/plugins/XUnity.AutoTranslator/XUnity.AutoTranslator.Plugin.BepInEx.dll"
PATCH = "bruteforce/bin/BruteForceFix.dll"
INSTALLED = "BepInEx/plugins/AutoTranslator.IL2CPP.BruteForceFix.dll"


def helper(folder: Path, tag: bytes = b"fixture") -> bytes:
    # Inert PE/CLI metadata containing the namespace and type from the shipped C# source.
    names = b"\0AutoTranslator.IL2CPP.BruteForceFix\0AutoTranslatorBruteForceFixPlugin\0BepInEx.Unity.IL2CPP\0"
    data = bytearray(managed_image(names + tag, pe64=False))
    struct.pack_into("<H", data, 0x84, 0x14C)
    # Use the CLR identifier heap, not the literal (#US) heap.
    meta, _ = struct.unpack_from("<II", data, 0x208)
    root = meta - 0x2000 + 0x200
    struct.pack_into("<II", data, root + 24, 0x70, len(names + tag))
    struct.pack_into("<II", data, root + 44, 0x40, 8)
    source = folder / PATCH
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(data)
    return bytes(data)


def archive(path: Path, files: dict[str, bytes]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as package:
        for name, content in files.items():
            package.writestr(name, content)


def plugins(folder: Path, be: str, machine: int, *, tag: bytes = b"original") -> None:
    mono = be in {MONO64, MONO86}
    core = "BepInEx.dll" if mono else "BepInEx.Unity.IL2CPP.dll"
    archive(folder / be, {"winhttp.dll": pe(machine), f"BepInEx/core/{core}": tag})
    archive(folder / (MONO_XUAT if mono else IL_XUAT), {MONO_PLUGIN if mono else IL_PLUGIN: tag})


def game(root: Path, machine: int, *, mono: bool = False) -> Path:
    data = root / "Demo_Data"
    data.mkdir(parents=True)
    (root / "Demo.exe").write_bytes(pe(machine))
    if mono:
        (data / "Managed").mkdir()
    else:
        (root / "GameAssembly.dll").write_bytes(b"fixture")
    return root


class UnityVendorTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.pack = base / "旧 工具和作品"
        self.vendor = self.pack / "tools/vendor/unity"
        self.tools = base / "随 应用/Resources/hanhua/tools"
        self.tools.mkdir(parents=True)
        self.local = base / "用户 缓存"
        self.enterContext(patch.object(xu, "TOOLS", self.tools))
        self.enterContext(patch.dict(os.environ, {
            "HANHUA_PACK_ROOT": str(self.pack),
            "HANHUA_UNITY_VENDOR": "",
            "LOCALAPPDATA": str(self.local),
            "USERPROFILE": str(base / "用户 目录"),
            "HOME": str(base / "用户 目录"),
            "LOCALAI_UNITY_STATE_ROOT": str(base / "安装记录"),
        }))
        self.offline = self.enterContext(patch.object(xu.urllib.request, "urlopen", side_effect=OSError("offline")))
        self.addCleanup(one_click_unity.local_qwen.enable_progress, one_click_unity.local_qwen.PROGRESS_JSONL)

    def test_app_install_reuses_the_matching_original_packages_offline(self):
        for be, machine, plugin in ((IL64, 0x8664, IL_PLUGIN), (IL86, 0x14C, IL_PLUGIN),
                                    (MONO64, 0x8664, MONO_PLUGIN)):
            with self.subTest(package=be):
                plugins(self.vendor, be, machine, tag=be.encode())
                root = game(self.pack / "work" / be[:-4], machine, mono=be == MONO64)
                rc = one_click_unity.main(["--install-only", str(root)])
                self.assertEqual(rc, 0)
                self.assertEqual((root / plugin).read_bytes(), be.encode())
                self.assertEqual((root / "winhttp.dll").read_bytes(), pe(machine))
                self.assertTrue((root / "点我启动汉化版.bat").is_file())
        self.offline.assert_not_called()
        self.assertEqual(list(self.tools.iterdir()), [])

    def test_missing_mono_x86_download_goes_to_user_cache_then_reopens_offline(self):
        os.environ.pop("HANHUA_PACK_ROOT")
        upstream = self.pack / "模拟响应"
        plugins(upstream, MONO86, 0x14C)
        self.offline.side_effect = [io.BytesIO((upstream / name).read_bytes()) for name in (MONO86, MONO_XUAT)]
        paths = xu.ensure_plugin_zips("mono", x64=False)
        self.assertEqual([p.name for p in paths], [MONO86, MONO_XUAT])
        self.assertTrue(all(p.is_relative_to(self.local) for p in paths), paths)
        self.assertEqual(list(self.tools.iterdir()), [])
        self.offline.reset_mock()
        self.offline.side_effect = OSError("offline")
        root = game(self.pack / "另一个游戏", 0x14C, mono=True)
        xu.install_plugins(root, "mono")
        self.assertEqual((root / MONO_PLUGIN).read_bytes(), b"original")
        self.assertEqual((root / "winhttp.dll").read_bytes(), pe(0x14C))
        self.offline.assert_not_called()

    def test_no_pack_and_redirected_appdata_never_put_install_state_in_the_script_directory(self):
        os.environ.pop("HANHUA_PACK_ROOT")
        os.environ.pop("LOCALAI_UNITY_STATE_ROOT")
        os.environ["LOCALAPPDATA"] = str(self.tools)
        source = self.pack / "模拟响应"
        plugins(source, MONO86, 0x14C)
        self.offline.side_effect = [io.BytesIO((source / n).read_bytes()) for n in (MONO86, MONO_XUAT)]
        root = game(self.pack / "新游戏", 0x14C, mono=True)
        self.assertEqual(one_click_unity.main(["--install-only", str(root)]), 0)
        self.assertEqual(list(self.tools.iterdir()), [])
        self.assertTrue(xu.managed_registry_path(root).is_relative_to(Path.home()))
        self.assertIsNotNone(xu.trusted_managed_state(root))

    def test_wrong_proxy_never_reaches_the_game_even_in_a_mono_archive(self):
        for name in (MONO86, IL86):
            with self.subTest(name=name):
                root = game(self.pack / name, 0x14C, mono=name == MONO86)
                plugins(self.vendor, name, 0x8664)
                with self.assertRaisesRegex(FileNotFoundError, "架构.*x86"):
                    xu.install_plugins(root, "mono" if name == MONO86 else "il2cpp")
                self.assertFalse((root / "winhttp.dll").exists())
                self.assertFalse((root / "BepInEx").exists())
        self.offline.assert_not_called()

    def test_cache_falls_back_when_primary_is_unwritable_or_points_into_the_install(self):
        upstream = self.pack / "模拟响应"
        plugins(upstream, MONO86, 0x14C)
        blocked = self.local / "LocalAI"
        blocked.parent.mkdir()
        blocked.write_bytes(b"not a directory")
        os.environ.pop("HANHUA_PACK_ROOT")
        for index, local in enumerate((self.tools, self.local)):
            home = self.pack.parent / f"用户 {index}"
            with self.subTest(local=local), patch.dict(os.environ, {
                    "LOCALAPPDATA": str(local), "USERPROFILE": str(home), "HOME": str(home)}):
                self.offline.side_effect = [io.BytesIO((upstream / n).read_bytes()) for n in (MONO86, MONO_XUAT)]
                paths = xu.ensure_plugin_zips("mono", x64=False)
                self.assertTrue(all(path.is_relative_to(home) for path in paths), paths)
                self.assertEqual(list(self.tools.iterdir()), [])
                self.offline.reset_mock()
                self.offline.side_effect = OSError("offline")
                self.assertEqual(xu.ensure_plugin_zips("mono", x64=False), paths)
                self.offline.assert_not_called()
        self.assertEqual(blocked.read_bytes(), b"not a directory")

    def test_invalid_first_candidate_does_not_hide_a_valid_cache_or_legacy_zip(self):
        plugins(self.vendor, IL86, 0x8664, tag=b"vendor")
        bad = (self.vendor / IL86).read_bytes()
        plugins(self.local / "LocalAI/unity-cache", IL86, 0x14C, tag=b"cache")
        root = game(self.pack / "旧项目", 0x14C)
        xu.install_plugins(root, "il2cpp")
        self.assertEqual((root / "winhttp.dll").read_bytes(), pe(0x14C))
        self.assertEqual((root / IL_PLUGIN).read_bytes(), b"vendor")
        self.assertEqual((self.vendor / IL86).read_bytes(), bad)
        os.environ.pop("HANHUA_PACK_ROOT")
        old = self.tools / "vendor/unity"
        plugins(old, IL64, 0x8664, tag=b"standalone")
        (old / IL64).rename(old / "BepInEx-IL2CPP-be785.zip")
        second = game(self.pack / "独立项目", 0x8664)
        xu.install_plugins(second, "il2cpp")
        self.assertEqual((second / "winhttp.dll").read_bytes(), pe(0x8664))
        self.assertEqual((second / IL_PLUGIN).read_bytes(), b"standalone")
        self.offline.assert_not_called()

    def test_missing_package_reports_exact_name_and_writable_offline_destination(self):
        plugins(self.vendor, MONO64, 0x8664)
        root = game(self.pack / "缺件", 0x14C, mono=True)
        with self.assertRaises(OSError) as failure:
            xu.install_plugins(root, "mono")
        self.assertIn(MONO86, str(failure.exception))
        self.assertIn(str(self.local), str(failure.exception))
        self.assertNotIn(str(self.tools), str(failure.exception))
        self.assertFalse((root / "winhttp.dll").exists())
        self.assertFalse((root / "BepInEx").exists())
        self.assertFalse(list(self.local.rglob("*.part")))

    def test_bad_download_is_not_published_and_interrupted_transfer_is_cleaned_up(self):
        class Interrupted(io.BytesIO):
            def read(self, *args):
                raise OSError("fixture disconnected")

        upstream = self.pack / "模拟响应"
        plugins(upstream, MONO86, 0x8664)
        wrong = (upstream / MONO86).read_bytes()
        for i, response in enumerate((io.BytesIO(wrong), Interrupted(b"partial"), io.BytesIO(b"not a zip"))):
            local = self.local / str(i)
            with self.subTest(response=i), patch.dict(os.environ, {"LOCALAPPDATA": str(local)}):
                self.offline.side_effect = [response]
                try:
                    with self.assertRaisesRegex(OSError, MONO86):
                        xu.download_vendor_zip(MONO86, xu.PLUGIN_DOWNLOADS[MONO86])
                finally:
                    self.assertFalse(list(local.rglob(MONO86)))
                    self.assertFalse(list(local.rglob("*.part")))
        self.assertEqual(list(self.tools.iterdir()), [])

    def test_corrupt_user_cache_can_be_replaced_but_never_overwrites_the_vendor(self):
        plugins(self.vendor, MONO64, 0x8664)
        upstream = self.pack / "模拟响应"
        plugins(upstream, MONO86, 0x14C)
        valid = (upstream / MONO86).read_bytes()
        cache = self.local / "LocalAI/unity-cache"
        cache.mkdir(parents=True)
        (cache / MONO86).write_bytes(b"old damaged download")
        self.offline.side_effect = [io.BytesIO(valid)]
        got = xu.ensure_plugin_zips("mono", x64=False)
        self.assertEqual(got, [cache / MONO86, self.vendor / MONO_XUAT])
        self.assertEqual(got[0].read_bytes(), valid)
        self.assertFalse((self.vendor / MONO86).exists())

    def test_wrong_backend_or_extra_executable_cannot_be_extracted_as_xunity(self):
        plugins(self.vendor, IL64, 0x8664)
        for i, files in enumerate((
            {MONO_PLUGIN: b"mono"},
            {IL_PLUGIN: b""},
            {IL_PLUGIN: b"x", "BepInEx/plugins/Other.dll": b"other"},
            {IL_PLUGIN: b"x", "BepInEx/plugins/XUnity.AutoTranslator/../Other.dll": b"other"},
            {IL_PLUGIN: b"x", "BepInEx/config/hanhua_unity_play.py": b"unexpected"},
            {IL_PLUGIN: b"x", "winhttp.dll": pe(0x14C)},
            {IL_PLUGIN: b"x", MONO_PLUGIN: b"mono"},
            {IL_PLUGIN: b"x", "BepInEx/plugins/XUnity.AutoTranslator/Unrelated.dll": b"other"},
            {IL_PLUGIN: b"x", "BepInEx/plugins/XUnity.ResourceRedirector/BruteForceFix.dll": b"other"},
        )):
            with self.subTest(case=i):
                archive(self.vendor / IL_XUAT, files)
                root = game(self.pack / f"游戏 {i}", 0x8664)
                with self.assertRaisesRegex(FileNotFoundError, "XUnity"):
                    xu.install_plugins(root, "il2cpp")
                self.assertFalse((root / "winhttp.dll").exists())
                self.assertFalse((root / "BepInEx").exists())
        self.offline.assert_not_called()

    def test_unsupported_game_machine_is_not_mistaken_for_x64(self):
        plugins(self.vendor, IL64, 0x8664)
        root = game(self.pack / "ARM64", 0xAA64)
        with self.assertRaisesRegex(RuntimeError, "架构"):
            xu.install_plugins(root, "il2cpp")
        self.assertFalse((root / "winhttp.dll").exists())
        self.offline.assert_not_called()

    def test_packaged_xunity_components_and_translator_remain_usable(self):
        plugins(self.vendor, IL64, 0x8664)
        components = {
            IL_PLUGIN: b"entry",
            "BepInEx/plugins/README (AutoTranslator).md": b"XUnity.AutoTranslator 5.6.2",
            "BepInEx/plugins/XUnity.AutoTranslator/XUnity.AutoTranslator.Plugin.Core.dll": b"core",
            "BepInEx/plugins/XUnity.AutoTranslator/Translators/CustomTranslate.dll": b"custom",
            "BepInEx/plugins/XUnity.ResourceRedirector/XUnity.ResourceRedirector.BepInEx-IL2CPP.dll": b"redirect",
            "BepInEx/core/XUnity.Common.dll": b"common",
        }
        archive(self.vendor / IL_XUAT, components)
        root = game(self.pack / "插件依赖", 0x8664)
        xu.install_plugins(root, "il2cpp")
        self.assertEqual({name: (root / name).read_bytes() for name in components}, components)
        self.offline.assert_not_called()

    def test_zip_without_the_right_bepinex_entry_is_not_a_runtime(self):
        plugins(self.vendor, MONO64, 0x8664)
        for i, files in enumerate((
            {"BepInEx/core/BepInEx.Unity.IL2CPP.dll": b"wrong backend"},
            {"BepInEx/core/BepInEx.dll": b"ok", "BepInEx/plugins/Bad.dll": b"wrong"},
            {"BepInEx/core/BepInEx.dll": b"ok", "WINHTTP.dll": pe(0x14C)},
        )):
            with self.subTest(case=i):
                archive(self.vendor / MONO64, {"winhttp.dll": pe(0x8664), **files})
                root = game(self.pack / f"游戏 {i}", 0x8664, mono=True)
                with self.assertRaisesRegex(FileNotFoundError, "BepInEx"):
                    xu.install_plugins(root, "mono")
                self.assertFalse((root / "winhttp.dll").exists())
                self.assertFalse((root / "BepInEx").exists())

    def test_damaged_xunity_falls_back_to_valid_cache_before_any_extraction(self):
        plugins(self.vendor, IL64, 0x8664)
        damaged = self.vendor / IL_XUAT
        damaged.write_bytes(b"partial zip")
        second = self.local / "LocalAI/unity-cache"
        archive(second / IL_XUAT, {IL_PLUGIN: b"good", "BepInEx/plugins/XUnity.ResourceRedirector/XUnity.ResourceRedirector.dll": b"ok"})
        root = game(self.pack / "旧游戏", 0x8664)
        xu.install_plugins(root, "il2cpp")
        self.assertEqual((root / IL_PLUGIN).read_bytes(), b"good")
        self.assertEqual(damaged.read_bytes(), b"partial zip")
        self.offline.assert_not_called()

    def test_repeat_mono_repairs_proxy_or_missing_entry_and_keeps_hand_edits(self):
        plugins(self.vendor, MONO86, 0x14C, tag=b"correct")
        for i, (machine, entry) in enumerate(((0x8664, MONO_PLUGIN), (0x14C, MONO_PLUGIN.replace("BepInEx.", "Core.")))):
            with self.subTest(machine=machine, entry=entry):
                root = game(self.pack / f"重开 {i}", 0x14C, mono=True)
                (root / "BepInEx/core").mkdir(parents=True)
                (root / "BepInEx/core/BepInEx.dll").write_bytes(b"previous")
                (root / "winhttp.dll").write_bytes(pe(machine))
                (root / entry).parent.mkdir(parents=True)
                (root / entry).write_bytes(b"previous")
                manual = root / "BepInEx/Translation/zh-CN/Text/01_filled.txt"
                manual.parent.mkdir(parents=True)
                manual.write_text("おはよう=早上好呀\n", encoding="utf8")
                xu.install_plugins(root, "mono")
                self.assertEqual((root / MONO_PLUGIN).read_bytes(), b"correct")
                self.assertEqual((root / "winhttp.dll").read_bytes(), pe(0x14C))
                self.assertEqual(manual.read_text("utf8"), "おはよう=早上好呀\n")

    def test_repair_of_missing_proxy_preserves_a_modified_plugin_and_other_mod(self):
        plugins(self.vendor, MONO64, 0x8664)
        for changed in (MONO_PLUGIN, "BepInEx/core/BepInEx.dll", "BepInEx/core/extra.dll", None):
            with self.subTest(changed=changed):
                root = game(self.pack / (Path(changed).stem if changed else "正常缺件"), 0x8664, mono=True)
                self.assertEqual(one_click_unity.main(["--install-only", str(root)]), 0)
                (root / "winhttp.dll").unlink()
                other = root / "BepInEx/plugins/Other.dll"
                other.write_bytes(b"external")
                if changed:
                    (root / changed).write_bytes(b"manual")
                runtime = {"winhttp.dll": pe(0x8664), "BepInEx/core/BepInEx.dll": b"original"}
                if changed == "BepInEx/core/extra.dll":
                    runtime[changed] = b"new runtime file"
                archive(self.vendor / MONO64, runtime)
                rc = one_click_unity.main(["--install-only", str(root)])
                self.assertEqual(other.read_bytes(), b"external")
                if changed:
                    self.assertEqual((root / changed).read_bytes(), b"manual")
                    self.assertFalse((root / "winhttp.dll").exists())
                    self.assertNotEqual(rc, 0)
                else:
                    self.assertEqual(rc, 0)
                    self.assertEqual((root / "winhttp.dll").read_bytes(), pe(0x8664))

    def test_archive_swapped_after_selection_cannot_install_extra_dll(self):
        plugins(self.vendor, IL64, 0x8664)
        root = game(self.pack / "换包", 0x8664)
        packages = xu.ensure_plugin_zips("il2cpp", root / "Demo.exe")
        archive(packages[1], {IL_PLUGIN: b"ok", "BepInEx/plugins/Unrelated.dll": b"other"})
        with patch.object(xu, "ensure_plugin_zips", return_value=packages):
            with self.assertRaisesRegex((OSError, RuntimeError), "非预期"):
                xu.install_plugins(root, "il2cpp")
        self.assertFalse((root / "BepInEx/plugins/Unrelated.dll").exists())

    def test_partial_override_and_original_plugin_work_together_offline(self):
        override = self.pack / "另一个插件目录"
        plugins(self.vendor, IL64, 0x8664)
        override.mkdir()
        (self.vendor / IL64).rename(override / IL64)
        patch_bytes = helper(self.vendor)
        with patch.dict(os.environ, {"HANHUA_UNITY_VENDOR": str(override)}):
            self.assertEqual(tuple(xu.ensure_plugin_zips("il2cpp", x64=True)), (override / IL64, self.vendor / IL_XUAT))
            root = game(self.pack / "混合来源", 0x8664)
            xu.install_plugins(root, "il2cpp")
            self.assertEqual((root / INSTALLED).read_bytes(), patch_bytes)
        self.offline.assert_not_called()

    def test_patch_and_zips_use_the_same_explicit_override_or_original_pack(self):
        override = self.pack / "用户 自选"
        plugins(self.vendor, IL64, 0x8664)
        plugins(override, IL64, 0x8664, tag=b"override")
        default_dll = helper(self.vendor)
        override_dll = helper(override, b"override")
        for i, (setting, expected, plugin) in enumerate((
            ("", default_dll, b"original"), (str(override), override_dll, b"override"),
        )):
            with self.subTest(vendor=setting), patch.dict(os.environ, {"HANHUA_UNITY_VENDOR": setting}):
                root = game(self.pack / f"画面 {i}", 0x8664)
                xu.install_plugins(root, "il2cpp")
                self.assertEqual((root / IL_PLUGIN).read_bytes(), plugin)
                self.assertTrue((root / INSTALLED).is_file())
                self.assertEqual((root / INSTALLED).read_bytes(), expected)
        self.offline.assert_not_called()

    def test_optional_patch_absent_or_unrelated_reports_to_app_without_blocking_xuat(self):
        plugins(self.vendor, IL86, 0x14C)
        # A random DLL in the cache, top-level, or another legacy build is never a fallback.
        helper(self.local / "LocalAI/unity-cache")
        (self.vendor / "BruteForceFix.dll").write_bytes(b"loose")
        literal = b"\0AutoTranslator.IL2CPP.BruteForceFix\0AutoTranslatorBruteForceFixPlugin\0BepInEx.Unity.IL2CPP\0"
        for i, binary in enumerate((None, b"foreign", pe(0x14C), managed_image(b"unrelated", pe64=False),
                                    managed_image(literal, pe64=False))):
            with self.subTest(case=i):
                if binary is not None:
                    (self.vendor / PATCH).parent.mkdir(parents=True, exist_ok=True)
                    (self.vendor / PATCH).write_bytes(binary)
                root = game(self.pack / f"补丁缺失 {i}", 0x14C)
                output = io.StringIO()
                with redirect_stdout(output):
                    rc = one_click_unity.main(["--progress-jsonl", "--install-only", str(root)])
                self.assertEqual(rc, 0)
                self.assertTrue((root / IL_PLUGIN).is_file())
                self.assertFalse((root / INSTALLED).exists())
                events = [json.loads(line) for line in output.getvalue().splitlines() if line.startswith("{")]
                self.assertEqual(events[-1]["outcome"], "installed")
                self.assertIn("BruteForceFix", events[-1]["message"])
                self.assertIn("显示", events[-1]["message"])

    def test_mono_never_installs_helper_and_standalone_il2cpp_rejects_unrelated_dll(self):
        os.environ.pop("HANHUA_PACK_ROOT")
        vendor = self.tools / "vendor/unity"
        helper(vendor)
        mono = game(self.pack / "Mono", 0x8664, mono=True)
        xu.install_bruteforce_fix(mono, "mono")
        self.assertFalse((mono / INSTALLED).exists())
        root = game(self.pack / "IL2CPP", 0x8664)
        (vendor / PATCH).write_bytes(pe(0x8664) + b"unrelated")
        xu.install_bruteforce_fix(root, "il2cpp")
        self.assertFalse((root / INSTALLED).exists())
        expected = helper(vendor)
        xu.install_bruteforce_fix(root, "il2cpp")
        self.assertEqual((root / INSTALLED).read_bytes(), expected)

    def test_missing_first_install_creates_no_authority_over_a_later_mod(self):
        root = game(self.pack / "缺包后放入自己的插件", 0x14C, mono=True)
        self.assertEqual(one_click_unity.main(["--install-only", str(root)]), 1)
        self.assertFalse(xu.managed_state_path(root).exists())
        self.assertFalse(xu.managed_registry_path(root).exists())
        mod = root / "BepInEx/plugins/Other.dll"
        mod.parent.mkdir(parents=True)
        mod.write_bytes(b"user")
        self.assertFalse(xu.installation_preflight(root)[0])

    def test_il2cpp_rollback_removes_bundled_runtime_files_only(self):
        runtime_file = "dotnet/shared/Microsoft.NETCore.App/6.0.0/System.Runtime.dll"
        archive(self.vendor / IL64, {
            "winhttp.dll": pe(0x8664), "BepInEx/core/BepInEx.Unity.IL2CPP.dll": b"fixture",
            ".doorstop_version": b"runtime", runtime_file: b"bundled",
        })
        archive(self.vendor / IL_XUAT, {IL_PLUGIN: b"fixture"})
        root = game(self.pack / "包含运行库", 0x8664)
        keep = root / "dotnet/game-owned.dll"
        keep.parent.mkdir()
        keep.write_bytes(b"user")
        self.assertEqual(one_click_unity.main(["--install-only", str(root)]), 0)
        self.assertEqual((root / runtime_file).read_bytes(), b"bundled")
        self.assertTrue((root / ".doorstop_version").is_file())
        restored = unity_manage.restore(root)
        self.assertFalse(restored["blocked"], restored)
        self.assertEqual([f for f in (runtime_file, ".doorstop_version") if (root / f).exists()], [])
        self.assertEqual(keep.read_bytes(), b"user")

    def test_runtime_collision_does_not_replace_an_unowned_file_or_leave_a_partial_install(self):
        runtime_file = "dotnet/hostfxr.dll"
        archive(self.vendor / IL64, {
            "winhttp.dll": pe(0x8664), "BepInEx/core/BepInEx.Unity.IL2CPP.dll": b"fixture",
            runtime_file: b"bundled",
        })
        archive(self.vendor / IL_XUAT, {IL_PLUGIN: b"fixture"})
        root = game(self.pack / "自带运行库", 0x8664)
        (root / "dotnet").mkdir()
        (root / runtime_file).write_bytes(b"original")
        self.assertEqual(one_click_unity.main(["--install-only", str(root)]), 1)
        self.assertEqual((root / runtime_file).read_bytes(), b"original")
        self.assertFalse((root / "winhttp.dll").exists())
        self.assertFalse(xu.managed_state_path(root).exists())

    def test_restore_does_not_claim_an_unrelated_file_created_during_install(self):
        root = game(self.pack / "同时写入", 0x8664)
        plugins(self.vendor, IL64, 0x8664)
        concurrent = root / "dotnet/other-owner.dll"
        original = xu.write_translator_config
        def write_and_continue(*args, **kwargs):
            concurrent.parent.mkdir(parents=True, exist_ok=True)
            concurrent.write_bytes(b"not installed by this tool")
            return original(*args, **kwargs)
        with patch.object(xu, "write_translator_config", side_effect=write_and_continue):
            self.assertEqual(one_click_unity.main(["--install-only", str(root)]), 0)
        self.assertFalse(unity_manage.restore(root)["blocked"])
        self.assertTrue(concurrent.is_file())
        self.assertEqual(concurrent.read_bytes(), b"not installed by this tool")

    def test_reprepare_updates_owned_patch_and_preserves_replacement_through_restore(self):
        plugins(self.vendor, IL64, 0x8664)
        root = game(self.pack / "待升级", 0x8664)
        original = helper(self.vendor)
        self.assertEqual(one_click_unity.main(["--install-only", str(root)]), 0)
        self.assertEqual((root / INSTALLED).read_bytes(), original)
        newer = helper(self.vendor, b"revision two")
        self.assertEqual(one_click_unity.main(["--install-only", str(root)]), 0)
        self.assertEqual((root / INSTALLED).read_bytes(), newer)
        (root / INSTALLED).write_bytes(b"custom patch")
        self.assertEqual(one_click_unity.main(["--install-only", str(root)]), 0)
        self.assertEqual((root / INSTALLED).read_bytes(), b"custom patch")
        self.assertGreater(unity_manage.restore(root)["preserved"], 0)
        self.assertEqual((root / INSTALLED).read_bytes(), b"custom patch")
