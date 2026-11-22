from __future__ import annotations

import unittest
import struct
import os
import tempfile
from pathlib import Path

import unity_nani_managed as managed


PAYLOAD = """; English <en> to Japanese <ja> localization document for 'DefaultUI' managed text document

; confirm label
Confirm: 確認
Choice: 選択 {0}
Auto: AUTO
Empty: 
"""

# Exact official managed-document grammar observed for Aurora's empty
# title-menu Japanese fallback rows: comment, then a stable ID and empty value.
TITLE_MENU_PAYLOAD = """; English <en> to Japanese <ja> localization document for 'DefaultUI' managed text document

; NEW GAME
TitleMenu.NewGame: 

; CONTINUE
TitleMenu.Continue: 

; SETTINGS
TitleMenu.Settings: 

; CREDITS
TitleMenu.Credits: 

; EXIT
TitleMenu.Exit: 

; CUSTOM LABEL
Custom.Menu: 
"""


class ManagedTextTests(unittest.TestCase):
    def test_extracts_raw_textasset_without_unitypy_string_decoding(self) -> None:
        name = b"CharacterNames"
        script = PAYLOAD.replace("DefaultUI", "CharacterNames").encode("utf-8")
        raw = struct.pack("<i", len(name)) + name
        raw += b"\0" * ((-len(raw)) % 4) + struct.pack("<i", len(script)) + script
        document = managed.parse_japanese_managed_textasset(raw, "CharacterNames")
        self.assertIsNotNone(document)
        assert document is not None
        self.assertEqual(document.name, "CharacterNames")

    def test_parses_declared_key_value_document_and_native_records(self) -> None:
        document = managed.parse_japanese_managed_document(PAYLOAD)
        self.assertIsNotNone(document)
        assert document is not None
        self.assertEqual(document.name, "DefaultUI")
        self.assertEqual([entry.key for entry in document.entries], ["Confirm", "Choice", "Auto", "Empty"])
        records = managed.managed_locale_records(
            document, asset_path="aa/table.bundle", path_id="7"
        )
        self.assertEqual([(r.document, r.record_id, r.source) for r in records], [
            ("DefaultUI.txt", "Confirm", "確認"),
            ("DefaultUI.txt", "Choice", "選択 {0}"),
        ])
        self.assertTrue(all(r.asset_path == "aa/table.bundle" and r.path_id == "7" for r in records))

    def test_uses_existing_before_fill_and_preserves_tags_placeholders_and_ascii(self) -> None:
        document = managed.parse_japanese_managed_document(PAYLOAD)
        assert document is not None
        resolved, pending = managed.existing_and_pending(document, {"確認": "确认"})
        self.assertEqual(resolved, {"確認": "确认"})
        self.assertEqual(pending, ("選択 {0}",))
        resolved, filled = managed.fill_missing(
            document, {"確認": "确认"}, lambda source: ["选择 {0}"]
        )
        self.assertEqual(filled, ("選択 {0}",))
        rendered = managed.render_managed_document(document, resolved)
        self.assertIn("Confirm: 确认", rendered)
        self.assertIn("Choice: 选择 {0}", rendered)
        self.assertIn("Auto: AUTO", rendered)
        self.assertIn("; confirm label", rendered)
        self.assertFalse(managed.translation_is_compatible("選択 {0}", "选择"))

    def test_rejects_non_managed_or_non_japanese_document(self) -> None:
        self.assertIsNone(managed.parse_japanese_managed_document("not a localization table"))
        self.assertIsNone(managed.parse_japanese_managed_document(
            "; English <en> to French <fr> localization document for 'UI' managed text document\nX: Oui"
        ))

    def test_skips_non_utf8_binary_textasset_without_relaxing_document_grammar(self) -> None:
        # Unity TextAsset is also used for binary payloads (for example audio
        # or packed data).  A bad UTF-8 payload is not a locale document and
        # must be ignored rather than aborting the surrounding asset scan.
        self.assertIsNone(managed.parse_japanese_managed_document(b"\xff\xfe\x00binary"))

    def test_empty_verified_title_menu_rows_get_id_keyed_fallbacks_only(self) -> None:
        document = managed.parse_japanese_managed_document(TITLE_MENU_PAYLOAD)
        assert document is not None
        self.assertEqual(managed.standard_title_menu_translations(document), {
            "TitleMenu.NewGame": "新游戏",
            "TitleMenu.Continue": "继续",
            "TitleMenu.Settings": "设置",
            "TitleMenu.Credits": "制作人员",
            "TitleMenu.Exit": "退出",
        })
        records = managed.managed_locale_records(document)
        self.assertEqual(
            [(item.record_id, item.source) for item in records],
            [
                ("TitleMenu.NewGame", "NEW GAME"),
                ("TitleMenu.Continue", "CONTINUE"),
                ("TitleMenu.Settings", "SETTINGS"),
                ("TitleMenu.Credits", "CREDITS"),
                ("TitleMenu.Exit", "EXIT"),
            ],
        )
        rendered = managed.render_managed_document(
            document, managed.standard_title_menu_translations(document)
        )
        self.assertIn("TitleMenu.NewGame: 新游戏", rendered)
        self.assertIn("TitleMenu.Exit: 退出", rendered)
        self.assertIn("Custom.Menu: ", rendered)

    def test_title_menu_fallback_requires_both_expected_id_and_comment(self) -> None:
        document = managed.parse_japanese_managed_document(
            TITLE_MENU_PAYLOAD.replace("; EXIT", "; QUIT", 1)
        )
        assert document is not None
        self.assertNotIn("TitleMenu.Exit", managed.standard_title_menu_translations(document))

    def test_title_menu_fallback_accepts_real_bundled_english_value(self) -> None:
        payload = TITLE_MENU_PAYLOAD.replace(
            "TitleMenu.NewGame: ", "TitleMenu.NewGame: NEW GAME"
        )
        document = managed.parse_japanese_managed_document(payload)
        assert document is not None
        self.assertEqual(
            managed.standard_title_menu_translations(document)["TitleMenu.NewGame"], "新游戏"
        )
        self.assertIn(
            "TitleMenu.NewGame: 新游戏",
            managed.render_managed_document(
                document, managed.standard_title_menu_translations(document)
            ),
        )

    def test_ascii_ui_fallback_uses_only_the_immediate_official_english_annotation(self) -> None:
        document = managed.parse_japanese_managed_document(TITLE_MENU_PAYLOAD.replace("; CONTINUE", "; > CONTINUE", 1))
        assert document is not None
        entry = next(item for item in document.entries if item.key == "TitleMenu.Continue")
        self.assertEqual(entry.english_comment, "CONTINUE")
        self.assertEqual(managed.ascii_ui_english_fallback(entry), "CONTINUE")
        custom = next(item for item in document.entries if item.key == "Custom.Menu")
        self.assertEqual(managed.ascii_ui_english_fallback(custom), "CUSTOM LABEL")

    def test_real_cached_documents_render_in_tempfile_without_local_low(self) -> None:
        fixture = os.environ.get("LOCAL_AI_AURORA_REAL_FIXTURE")
        if not fixture:
            self.skipTest("set LOCAL_AI_AURORA_REAL_FIXTURE to the released managed text bundle")
        bundle = Path(fixture)
        self.assertTrue(bundle.is_file(), str(bundle))
        try:
            import UnityPy
        except ImportError:
            self.skipTest("UnityPy is unavailable")
        found = {}
        for obj in UnityPy.load(str(bundle)).objects:
            if obj.type.name != "TextAsset":
                continue
            try:
                name = obj.read_typetree().get("m_Name")
            except Exception:
                continue
            if name not in {"CharacterNames", "DefaultUI", "EntropyUI"}:
                continue
            document = managed.parse_japanese_managed_textasset(obj.get_raw_data(), name)
            if document is not None:
                found[name] = document
        self.assertEqual(set(found), {"CharacterNames", "DefaultUI", "EntropyUI"})
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            seen: list[str] = []
            for name in ("CharacterNames", "DefaultUI", "EntropyUI"):
                document = found[name]
                rendered = managed.render_managed_document(
                    document, managed.standard_title_menu_translations(document)
                )
                (output / f"{name}.txt").write_text(rendered, encoding="utf-8")
                seen.append(name)
            self.assertEqual(seen, ["CharacterNames", "DefaultUI", "EntropyUI"])
            default = (output / "DefaultUI.txt").read_text(encoding="utf-8")
            self.assertIn("TitleMenu.NewGame: 新游戏", default)
            self.assertIn("TitleMenu.Exit: 退出", default)


if __name__ == "__main__":
    unittest.main()
