"""The bundled Unreal readers must never execute files from the selected pack."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import unreal_iostore
import unreal_oodle
import unreal_pak
import unreal_text
from test_unreal_text import make_table


DLL = "oo2core_9_win64.dll"
DECODER = b"inert decoder fixture, never loaded"
READERS = {"repak": unreal_pak._repak, "retoc": unreal_iostore._retoc}


class BundledUnrealReaders(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="离线 工具 ")))
        self.tools = home / "随应用 只读/Resources/hanhua/tools"
        self.pack = home / "旧 工具"
        self.work = home / "另选 工作目录"
        self.local = home / "用户 缓存"
        self.enterContext(patch.dict(os.environ, {
            "HANHUA_PACK_ROOT": str(self.pack),
            "LOCAL_AI_HANHUA_WORK_ROOT": str(self.work),
            "LOCALAPPDATA": str(self.local),
        }))
        for module in (unreal_pak, unreal_iostore):
            self.enterContext(patch.object(module, "__file__", str(self.tools / Path(module.__file__).name)))
        for name in READERS:
            for root, content in ((self.tools, b"bundled "), (self.pack / "tools", b"old ")):
                exe = root / "vendor" / name / (name + ".exe")
                exe.parent.mkdir(parents=True)
                exe.write_bytes(content + name.encode())

    def decoder(self, name):
        return self.pack / "tools/vendor" / name / DLL

    def allow_fixture(self):
        self.enterContext(patch.object(unreal_oodle, "_DLL_SHA256", hashlib.sha256(DECODER).hexdigest()))

    def symlink(self, link, target):
        try:
            link.symlink_to(target)
        except OSError as error:
            if getattr(error, "winerror", None) == 1314:
                self.skipTest("Creating symbolic links requires Windows Developer Mode or the symlink privilege")
            raise

    def test_readers_pair_only_bundled_exe_with_verified_decoder_and_reopen_offline(self):
        self.allow_fixture()
        self.decoder("repak").write_bytes(DECODER)
        self.decoder("retoc").write_bytes(b"wrong decoder")
        self.work.mkdir()
        edited = self.work / "手改.txt"
        edited.write_bytes(b"keep")
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, b"sample", b"")) as run:
            for attempt in ("initial", "reopen"):
                if attempt == "reopen":
                    self.decoder("repak").unlink()
                for name in READERS:
                    with self.subTest(attempt=attempt, name=name):
                        args = ("info", "中文 文件")
                        result = (unreal_pak._run(self.work, *args) if name == "repak"
                                  else unreal_iostore._run(*args, cwd=self.work))
                        self.assertEqual(b"sample", result)
                        self.assertEqual(self.work, run.call_args.kwargs["cwd"])
                        command = run.call_args.args[0]
                        self.assertEqual(list(args), command[1:])
                        exe = Path(command[0])
                        self.assertTrue(exe.is_relative_to(self.local), exe)
                        self.assertEqual(b"bundled " + name.encode(), exe.read_bytes())
                        self.assertTrue((exe.parent / DLL).is_file(), exe)
                        self.assertEqual(DECODER, (exe.parent / DLL).read_bytes())
                        self.assertFalse((self.tools / "vendor" / name / DLL).exists())
        self.assertEqual(b"wrong decoder", self.decoder("retoc").read_bytes())
        self.assertEqual(b"keep", edited.read_bytes())

    def test_missing_decoder_keeps_plain_readers_outside_install_and_pack(self):
        for name, reader in READERS.items():
            with self.subTest(name=name):
                exe = reader()
                self.assertTrue(exe.is_relative_to(self.local), exe)
                self.assertEqual(b"bundled " + name.encode(), exe.read_bytes())
                self.assertFalse((exe.parent / DLL).is_file())
                self.assertFalse((self.tools / "vendor" / name / DLL).exists())
        self.assertFalse(self.work.exists())

    def test_first_use_keeps_the_normal_loader_then_reuses_its_verified_library(self):
        self.allow_fixture()

        def first_use(command, **kwargs):
            exe = Path(command[0])
            self.assertTrue(exe.is_relative_to(self.local))
            self.assertEqual(b"bundled repak", exe.read_bytes())
            # The native tool downloads only on demand, checks the digest and
            # writes beside itself. Simulate that boundary without networking.
            sidecar = exe.parent / DLL
            self.assertFalse(sidecar.exists())
            sidecar.write_bytes(DECODER)
            return subprocess.CompletedProcess(command, 0, b"decoded", b"")

        with patch("subprocess.run", side_effect=first_use):
            self.assertEqual(b"decoded", unreal_pak._run(self.pack, "get", "fixture.pak", "dialogue"))
        for reader in READERS.values():
            self.assertEqual(DECODER, (reader().parent / DLL).read_bytes())
        self.assertFalse(self.decoder("repak").exists())
        self.assertFalse((self.tools / "vendor" / "repak" / DLL).exists())

    def test_unverified_library_blocks_native_cache_write_and_explains_oodle_failure(self):
        self.decoder("repak").write_bytes(b"arbitrary library")
        for name, reader in READERS.items():
            with self.subTest(name=name):
                exe = reader()
                with self.assertRaises(OSError):
                    (exe.parent / DLL).open("xb").close()
                failed = subprocess.CompletedProcess([], 1, b"", b"Oodle lib unavailable")
                with patch("subprocess.run", return_value=failed):
                    with self.assertRaisesRegex(ValueError, r"校验.*oo2core_9_win64\.dll"):
                        if name == "repak":
                            unreal_pak._run(self.pack, "get", "sample.pak", "sample")
                        else:
                            unreal_iostore._run("manifest", "sample", cwd=self.pack)
                self.assertEqual(b"arbitrary library", self.decoder("repak").read_bytes())

    def test_unrelated_tool_failure_is_not_attributed_to_the_decoder(self):
        failed = subprocess.CompletedProcess([], 1, b"", b"invalid magic in Doodle.pak")
        with patch("subprocess.run", return_value=failed):
            with self.assertRaises(ValueError) as error:
                unreal_pak._run(self.pack, "list", "sample.pak")
        self.assertIn("invalid magic", str(error.exception))
        self.assertNotIn("Oodle", str(error.exception))

    def test_simultaneous_first_use_and_rebuilding_deleted_pair(self):
        self.allow_fixture()
        self.decoder("repak").write_bytes(DECODER)

        def read(_):
            exe = unreal_pak._repak()
            return exe, exe.read_bytes(), (exe.parent / DLL).read_bytes()

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.map(read, range(2))
        self.assertEqual(first, second)
        self.assertEqual((b"bundled repak", DECODER), first[1:])
        exe = first[0]
        exe.unlink()
        (exe.parent / DLL).unlink()
        self.assertEqual(first, read(None))

    def test_cache_corruption_is_repaired_before_launch(self):
        self.allow_fixture()
        self.decoder("retoc").write_bytes(DECODER)
        for name, reader in READERS.items():
            with self.subTest(name=name):
                exe = reader()
                dll = exe.parent / DLL
                for path in (exe, dll):
                    st = path.stat()
                    path.write_bytes(b"x" * st.st_size)
                    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
                repaired = reader()
                self.assertEqual(b"bundled " + name.encode(), repaired.read_bytes())
                self.assertEqual(DECODER, (repaired.parent / DLL).read_bytes())
                self.assertEqual(DECODER, self.decoder("retoc").read_bytes())

    def test_wrong_decoder_in_pack_and_cache_is_never_offered_to_the_reader(self):
        self.allow_fixture()
        self.decoder("repak").write_bytes(DECODER)
        exe = unreal_pak._repak()
        self.decoder("repak").write_bytes(b"not verified")
        (exe.parent / DLL).write_bytes(b"bad cache")
        chosen = unreal_pak._repak()
        self.assertFalse((chosen.parent / DLL).is_file())
        self.assertEqual(b"not verified", self.decoder("repak").read_bytes())

    def test_extra_cache_library_prevents_execution(self):
        exe = unreal_iostore._retoc()
        stray = exe.parent / "other.dll"
        stray.write_bytes(b"untouched")
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, b"ok", b"")) as run:
            with self.assertRaisesRegex(ValueError, "缓存"):
                unreal_iostore._run("info", "demo.utoc", cwd=self.pack)
            run.assert_not_called()
        self.assertEqual(b"untouched", stray.read_bytes())

    def test_linked_pack_decoders_are_ignored_even_when_contents_match(self):
        self.allow_fixture()
        original = self.pack / DLL
        original.write_bytes(DECODER)
        self.decoder("repak").hardlink_to(original)
        self.symlink(self.decoder("retoc"), original)
        for name, reader in READERS.items():
            with self.subTest(name=name):
                self.assertFalse((reader().parent / DLL).is_file())
        self.assertEqual(DECODER, original.read_bytes())

    def test_linked_executable_is_never_trusted_in_install_or_cache(self):
        source = self.tools / "vendor/repak/repak.exe"
        source.unlink()
        self.symlink(source, self.decoder("repak").with_name("repak.exe"))
        with self.assertRaises(ValueError):
            unreal_pak._repak()
        cached = unreal_iostore._retoc()
        cached.unlink()
        target = self.pack / "alias"
        target.write_bytes(b"bundled retoc")
        cached.hardlink_to(target)
        with self.assertRaises(ValueError):
            unreal_iostore._retoc()

    def test_linked_decoder_in_cache_cannot_target_original(self):
        self.allow_fixture()
        original = self.decoder("repak")
        original.write_bytes(DECODER)
        cached = unreal_pak._repak().parent / DLL
        cached.unlink()
        self.symlink(cached, original)
        with self.assertRaises(ValueError):
            unreal_pak._repak()
        self.assertTrue(cached.is_symlink())
        self.assertEqual(DECODER, original.read_bytes())

    @unittest.skipUnless(os.name == "nt", "Windows junction")
    def test_junction_cannot_redirect_old_library_or_cache(self):
        import _winapi
        target = self.pack.parent / "另一个 目录"
        target.mkdir()
        (target / "tools/vendor/repak").mkdir(parents=True)
        (target / "tools/vendor/repak" / DLL).write_bytes(DECODER)
        junction = self.pack.parent / "连接"
        _winapi.CreateJunction(str(target), str(junction))
        self.addCleanup(junction.rmdir)
        self.allow_fixture()
        with patch.dict(os.environ, HANHUA_PACK_ROOT=str(junction)):
            self.assertFalse((unreal_pak._repak().parent / DLL).is_file())
        with patch.dict(os.environ, LOCALAPPDATA=str(junction / "inside")):
            with self.assertRaises(ValueError):
                unreal_iostore._retoc()
        self.assertFalse((target / "inside").exists())

    def test_default_install_never_uses_localappdata_inside_app(self):
        for key in ("HANHUA_PACK_ROOT", "LOCAL_AI_HANHUA_WORK_ROOT"):
            os.environ.pop(key)
        app_root = self.tools.parents[2]
        with patch.dict(os.environ, LOCALAPPDATA=str(app_root / "redirected")):
            with self.assertRaises(ValueError):
                unreal_iostore._retoc()
        self.assertFalse((app_root / "redirected").exists())
        self.assertTrue(unreal_pak._repak().is_relative_to(self.local))

    def test_missing_bundled_exe_cannot_fall_back_to_pack_path_or_warm_cache(self):
        for name, reader in READERS.items():
            with self.subTest(name=name):
                self.assertTrue(reader().is_file())
                (self.tools / "vendor" / name / (name + ".exe")).unlink()
                (self.tools / (name + ".exe")).write_bytes(b"not the vendor tool")
                untrusted = self.decoder(name).with_name(name + ".exe")
                with patch("shutil.which", return_value=str(untrusted)):
                    with self.assertRaisesRegex(ValueError, name):
                        reader()

    def test_standalone_keeps_local_and_path_fallbacks_without_pack_env(self):
        os.environ.pop("HANHUA_PACK_ROOT")
        for module, name in ((unreal_pak, "repak"), (unreal_iostore, "retoc")):
            with self.subTest(name=name), patch.object(module, "__file__", str(self.pack / "tools/reader.py")):
                vendor = self.decoder(name).with_name(name + ".exe")
                sibling = self.pack / "tools" / (name + ".exe")
                sibling.write_bytes(b"standalone")
                self.assertEqual(vendor, READERS[name]())
                vendor.unlink()
                self.assertEqual(sibling, READERS[name]())
                sibling.unlink()
                with patch("shutil.which", return_value=str(self.pack / name)):
                    self.assertEqual(self.pack / name, READERS[name]())
        self.assertFalse(self.local.exists())

    def test_upgrade_and_switch_back_do_not_reuse_a_different_exe(self):
        self.allow_fixture()
        self.decoder("retoc").write_bytes(DECODER)
        for name, reader in READERS.items():
            with self.subTest(name=name):
                source = self.tools / "vendor" / name / (name + ".exe")
                original = source.read_bytes()
                before = reader()
                st = source.stat()
                source.write_bytes(original.upper())
                os.utime(source, ns=(st.st_atime_ns, st.st_mtime_ns))
                after = reader()
                self.assertEqual(original.upper(), after.read_bytes())
                self.assertEqual(DECODER, (after.parent / DLL).read_bytes())
                self.assertEqual(original, before.read_bytes())
                source.write_bytes(original)
                self.assertEqual(original, reader().read_bytes())
                self.assertEqual(original.upper(), after.read_bytes())

    def test_verified_decoder_survives_adding_second_reader_or_upgrading_after_pack_is_gone(self):
        self.allow_fixture()
        self.decoder("repak").write_bytes(DECODER)
        first = unreal_pak._repak()
        self.decoder("repak").unlink()
        (self.tools / "vendor/repak/repak.exe").write_bytes(b"repak upgrade")
        for name, reader in READERS.items():
            with self.subTest(name=name):
                exe = reader()
                self.assertEqual(b"repak upgrade" if name == "repak" else b"bundled retoc", exe.read_bytes())
                self.assertTrue((exe.parent / DLL).is_file(), exe)
                self.assertEqual(DECODER, (exe.parent / DLL).read_bytes())
        self.assertEqual(b"bundled repak", first.read_bytes())

    def test_existing_install_sidecar_can_seed_default_cache_without_writing_beside_it(self):
        self.allow_fixture()
        os.environ.pop("HANHUA_PACK_ROOT")
        installed = self.tools / "vendor/retoc" / DLL
        installed.write_bytes(DECODER)
        before = installed.stat().st_mtime_ns
        exe = unreal_iostore._retoc()
        self.assertTrue(exe.is_relative_to(self.local))
        self.assertTrue((exe.parent / DLL).is_file())
        self.assertEqual(DECODER, (exe.parent / DLL).read_bytes())
        self.assertEqual((DECODER, before), (installed.read_bytes(), installed.stat().st_mtime_ns))

    @unittest.skipUnless(os.name == "nt", "Windows CLI tools")
    def test_real_uncompressed_pair_from_inspect_to_reopened_copy(self):
        # No Oodle assets or real games. Only the trusted bundled executables
        # run here. The other tests use inert data and intercept subprocess.run.
        original = Path(unreal_oodle.__file__).resolve().parent
        for name in READERS:
            rel = Path("vendor", name, name + ".exe")
            # Independently check the pin against both consumer binaries.
            self.assertIn((DLL + unreal_oodle._DLL_SHA256).encode(), (original / rel).read_bytes())
            shutil.copyfile(original / rel, self.tools / rel)
        for script in ("unreal_oodle.py", "unreal_pak.py", "unreal_iostore.py", "one_click_game_text.py"):
            shutil.copyfile(original / script, self.tools / script)
        os.environ["RAYON_NUM_THREADS"] = "1"
        self.decoder("retoc").write_bytes(b"not a decoder")
        self.work.mkdir()
        game = self.pack / "旧 作品"
        paks = game / "Content/Paks"
        paks.mkdir(parents=True)
        stage = self.work / "初始 语言表"
        entry = "Demo/Content/Localization/Game/en/Game.locres"
        (stage / entry).parent.mkdir(parents=True)
        (stage / entry).write_bytes(make_table("Start game"))
        table = self.work / "手改.json"
        table.write_text(json.dumps({"Start game": "开始游戏"}), encoding="utf-8")

        def snapshot(folder):
            return {p.relative_to(folder): hashlib.sha256(p.read_bytes()).digest()
                    for p in folder.rglob("*") if p.is_file()}

        def launch(*args):
            cmd = [sys.executable, "-B", "-X", "utf8", str(self.tools / "one_click_game_text.py"),
                   str(game), *map(str, args)]
            result = subprocess.run(cmd, cwd=self.pack, env={**os.environ, "PYTHONPATH": str(original)},
                                    timeout=45, capture_output=True, encoding="utf-8")
            self.assertEqual(0, result.returncode, (result.stdout, result.stderr))
            return json.loads(result.stdout.strip().splitlines()[-1])

        app_before = snapshot(self.tools)
        pak = paks / "Demo.pak"
        unreal_pak._run(self.work, "pack", "--version", "V11", str(stage), str(pak))
        unreal_iostore._run("to-zen", "--version", "UE5_5", str(pak), str(pak.with_suffix(".utoc")), cwd=self.work)
        pack_before = snapshot(self.pack)
        work_before = snapshot(self.work)
        result = launch("--inspect-only")
        self.assertEqual(("ready", 1), (result["outcome"], result["source_count"]))
        copy = self.work.parent / "翻译 副本"
        result = launch("--translations", table, "--output-dir", copy)
        self.assertEqual(("translated", 1), (result["outcome"], result["translated_count"]))
        self.assertEqual(copy, Path(result["output"]))
        overlay = copy / "Content/Paks/local-ai-hanhua_999_P.pak"
        check = copy / "readback.locres"
        check.write_bytes(unreal_pak._run(copy, "get", str(overlay), entry))
        self.assertEqual("开始游戏", unreal_text.Table.read(check).pool[0][0])
        self.assertTrue(overlay.with_suffix(".ucas").is_file())
        info = unreal_iostore._run("info", str(overlay.with_suffix(".utoc")), cwd=copy)
        self.assertIn(b"compression_methods: []", info)
        self.assertEqual("ready", launch("--inspect-only")["outcome"])
        self.assertEqual(app_before, snapshot(self.tools))
        self.assertEqual(pack_before, snapshot(self.pack))
        self.assertEqual(work_before, snapshot(self.work))
