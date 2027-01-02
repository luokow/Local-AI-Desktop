import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import subprocess

import unreal_pak
import unreal_text as ue
from test_unreal_text import make_table


class UnrealPakTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.pak = self.root / "Demo/Content/Paks/demo.pak"
        self.pak.parent.mkdir(parents=True)
        self.pak.write_bytes(b"source")

    def test_repaks_overlay_and_preserves_path(self):
        store = {"Demo/Content/Localization/Game/en/Game.locres": make_table("Start {n}")}
        commands = []
        def run(_root, *args, **kwargs):
            commands.append(args)
            if args[0] == "list": return ("\n".join(store) + "\n").encode()
            if args[0] == "get":
                if args[2] not in store:
                    raise AssertionError((args, list(store)))
                return store[args[2]]
            if args[0] == "info":
                return b"mount point: ../../../\nversion: V8B\n"
            if args[0] == "pack":
                overlay = Path(args[-2])
                for candidate in overlay.rglob("*.locres"):
                    entry = candidate.relative_to(overlay).as_posix()
                    store[entry] = candidate.read_bytes()
                Path(args[-1]).write_bytes(b"pak")
                return b""
            raise AssertionError(args)
        with patch.object(unreal_pak, "_run", side_effect=run):
            self.assertEqual(("ready", 1), (unreal_pak.inspect(self.root)["outcome"], unreal_pak.inspect(self.root)["source_count"]))
            self.assertEqual(1, unreal_pak.write_translation(self.root, {"Start {n}": "开始 {n}"}))
        self.assertIn("pack", [item[0] for item in commands])
        stored = next(value for key, value in store.items() if key.endswith("Game.locres"))
        parsed = ue.Table.read(self._save(stored))
        self.assertEqual("开始 {n}", parsed.pool[0][0])

    def _save(self, content):
        file = self.root / "readback.locres"
        file.write_bytes(content)
        return file

    def test_missing_repak_is_explicit(self):
        with patch.object(unreal_pak, "_repak", side_effect=ValueError("missing")):
            self.assertEqual("unsupported", unreal_pak.inspect(self.root)["outcome"])

    def test_signed_or_unsafe_pak_never_extracts_to_a_stage_directory(self):
        self.pak.with_suffix(".sig").write_bytes(b"signature")
        self.assertEqual("unsupported", unreal_pak.inspect(self.root)["outcome"])
        self.pak.with_suffix(".sig").unlink()
        with patch.object(unreal_pak, "_run", return_value=b"../../../outside.locres\n"):
            self.assertEqual("unsupported", unreal_pak.inspect(self.root)["outcome"])

    def test_engine_resources_are_excluded_and_numbered_patch_wins(self):
        base = self.pak
        patch2 = base.with_name("demo_2_P.pak")
        patch10 = base.with_name("demo_10_P.pak")
        patch2.touch()
        patch10.touch()
        path = "Demo/Content/Localization/Game/en/Game.locres"
        engine = "Engine/Content/Localization/Engine/en/Engine.locres"
        def run(_root, *args, **kwargs):
            if args[0] == "list":
                if args[1].endswith("demo.pak"):
                    return f"{path}\n{engine}\n".encode()
                return f"{path}\n".encode()
            raise AssertionError(args)
        with patch.object(unreal_pak, "_run", side_effect=run):
            entries = unreal_pak._entries(self.root)
        self.assertEqual([(patch10.resolve(), path)], entries)

    def test_same_priority_duplicate_is_rejected(self):
        duplicate = self.pak.with_name("another.pak")
        duplicate.touch()
        with patch.object(unreal_pak, "_run", return_value=b"Demo/Content/Localization/Game/en/Game.locres\n"):
            with self.assertRaisesRegex(ValueError, "优先级"):
                unreal_pak._entries(self.root)

    def test_chinese_keys_are_compared_without_english_filter(self):
        source = self.root / "source.locres"
        chinese = self.root / "chinese.locres"
        source.write_bytes(make_table("Start game"))
        chinese.write_bytes(make_table("开始游戏"))
        src = [(self.pak, "Demo/Content/Localization/Game/en/Game.locres", source)]
        zh = [(self.pak, "Demo/Content/Localization/Game/zh-Hans/Game.locres", chinese)]
        self.assertTrue(unreal_pak._fully_covered(src, zh))

    def test_nondefault_mount_is_removed_only_for_staging(self):
        entry = "Demo/Content/Localization/Game/en/Game.locres"
        self.assertEqual(
            "Localization/Game/en/Game.locres",
            unreal_pak._stage_entry(entry, "../../../Demo/Content/").as_posix(),
        )
        with self.assertRaisesRegex(ValueError, "不一致"):
            unreal_pak._stage_entry(entry, "../../../Other/Content/")

    def test_vendor_repak_generates_and_reads_an_overlay_pak(self):
        repak = Path(unreal_pak.__file__).resolve().parent / "vendor/repak/repak.exe"
        if not repak.is_file():
            self.skipTest("repak is not packaged")
        source = self.root / "source/Demo/Content/Localization/Game/en/Game.locres"
        source.parent.mkdir(parents=True)
        source.write_bytes(make_table("Start game"))
        subprocess.run(
            # Marie's Room ships an unsigned V4 Pak.  Exercise the same
            # container version rather than only repak's current default.
            [str(repak), "pack", "--mount-point", "../../../", "--version", "V4",
             str(self.root / "source"), str(self.pak)],
            check=True,
            capture_output=True,
        )
        self.assertEqual(("ready", 1), (unreal_pak.inspect(self.root)["outcome"], unreal_pak.inspect(self.root)["source_count"]))
        self.assertEqual(1, unreal_pak.write_translation(self.root, {"Start game": "开始游戏"}))
        overlay = self.pak.parent / "local-ai-hanhua_999_P.pak"
        entry = "Demo/Content/Localization/Game/en/Game.locres"
        written = subprocess.check_output([str(repak), "get", str(overlay), entry])
        check = self.root / "check.locres"
        check.write_bytes(written)
        self.assertEqual("开始游戏", ue.Table.read(check).pool[0][0])
