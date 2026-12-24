import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import unreal_ftext
import unreal_iostore as io
import unreal_text

_LOCALE_INI = b"[Internationalization]\nLocalizationPaths=%GAMEDIR%Content/Localization/Game\nDefaultCulture=en\n"


def _ftext(value: str) -> bytes:
    return (struct.pack("<I", 0) + b"\0" + unreal_ftext._encode("Widget")
            + struct.pack("<i", 33) + b"A" * 32 + b"\0" + unreal_ftext._encode(value))


class UnrealIoStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.paks = self.root / "Demo/Content/Paks"
        self.paks.mkdir(parents=True)
        (self.paks / "Demo-Windows.utoc").write_bytes(b"utoc")
        (self.paks / "Demo-Windows.ucas").write_bytes(b"ucas")
        # This deliberately plausible companion archive must never be read as
        # a source by the IoStore adapter.
        (self.paks / "Demo-Windows.pak").write_bytes(b"not a source")
        io._CACHE.clear()
        self.addCleanup(io._CACHE.clear)

    def _retoc(self, calls):
        def run(*args, cwd):
            calls.append(args)
            if args[0] == "info":
                return b"container_flags: EIoContainerFlags(Indexed)\nversion: ReplaceIoChunkHashWithIoHash\n"
            if args[0] == "manifest":
                Path(cwd, "pakstore.json").write_text(
                    '{"oplog":{"entries":[{"packagedata":[{"filename":"../../../Demo/Content/Blueprints/BP_Item.uasset"}]}]}}',
                    encoding="utf-8")
                return b""
            if args[0] == "to-legacy":
                self.assertEqual(str(self.paks), args[-2])
                folder = Path(args[-1]) / "Demo/Content/Blueprints"
                folder.mkdir(parents=True, exist_ok=True)
                if "--filter" not in args or "Blueprints" in args[args.index("--filter") + 1]:
                    (folder / "BP_Item.uexp").write_bytes(_ftext("Use item"))
                return b""
            if args[0] == "to-zen":
                Path(args[-1]).write_bytes(b"utoc")
                Path(args[-1]).with_suffix(".ucas").write_bytes(b"ucas")
                return b""
            raise AssertionError(args)
        return run

    def test_records_are_from_retoc_output_not_companion_pak(self):
        calls = []
        with patch.object(io, "_run", side_effect=self._retoc(calls)):
            self.assertEqual(["Use item"], io.visible_sources(self.root))
            rows = io.records(self.root)
        self.assertEqual(("Widget", "A" * 32, "Use item", "Demo/Content/Blueprints/BP_Item.uexp"),
                         (rows[0].namespace, rows[0].key, rows[0].source, rows[0].asset))
        self.assertTrue(all(".pak" not in part for call in calls for part in call))
        with patch.object(io.unreal_pak, "_run", return_value=_LOCALE_INI), \
             patch.object(io.unreal_pak, "_pack_info", return_value=("../../../", "V11")), \
             patch.object(io, "_run", return_value=b"container_flags: EIoContainerFlags(Indexed)\nversion: ReplaceIoChunkHashWithIoHash\n"):
            self.assertEqual("ready", io.inspect(self.root)["outcome"])

    def test_signed_iostore_is_rejected_before_retoc(self):
        (self.paks / "Demo-Windows.sig").write_bytes(b"sig")
        with patch.object(io, "_run") as command:
            result = io.inspect(self.root)
        self.assertEqual("unsupported", result["outcome"])
        command.assert_not_called()

    def test_unusable_font_excludes_only_its_bound_text(self):
        base_run = self._retoc([])
        key = "B" * 32
        def converted(*args, cwd):
            result = base_run(*args, cwd=cwd)
            if args[0] == "to-legacy" and "--filter" not in args:
                path = Path(args[-1], "Demo/Content/Blueprints/BP_Item.uexp")
                title = _ftext("Ancient Kingdom").replace(b"A" * 32, key.encode())
                path.write_bytes(path.read_bytes() + title)
                path.with_suffix(".uasset").touch()
            return result
        with (patch.object(io, "_run", side_effect=converted),
              patch.object(io.unreal_iostore_fonts, "widget_fonts", return_value=({("Widget", key): "/Game/Decorative"}, set())),
              patch.object(io, "_resolve_font_faces", return_value={})):
            self.assertEqual(["Use item"], io.visible_sources(self.root))
            self.assertEqual(1, io._view(self.root).font_skipped)

    def test_overlay_readback_uses_only_verified_identities(self):
        calls, packed = [], {}
        def pak_run(_root, *args, **_):
            if args[0] == "pack":
                stage, output = Path(args[-2]), Path(args[-1])
                packed.update({item.relative_to(stage).as_posix(): item.read_bytes() for item in stage.rglob("*.locres")})
                output.write_bytes(b"pak")
                return b""
            if args[0] == "get":
                if args[2].endswith(".ini"):
                    return _LOCALE_INI
                return packed[args[2]]
            raise AssertionError(args)
        with patch.object(io, "_run", side_effect=self._retoc(calls)), \
             patch.object(io.unreal_pak, "_pack_info", return_value=("../../../", "V11")), \
             patch.object(io.unreal_pak, "_run", side_effect=pak_run):
            self.assertEqual(1, io.write_translation(self.root, {"Use item": "使用物品"}))
        payload = next(iter(packed.values()))
        check = self.root / "check.locres"
        check.write_bytes(payload)
        self.assertEqual("使用物品", unreal_text.Table.read(check).pool[0][0])

