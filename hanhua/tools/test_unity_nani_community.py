from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import unity_nani_community as community
import unity_xuat


class NaninovelCommunityTests(unittest.TestCase):
    def _record(self, source: str = "こんにちは|<rb>世界</rb>。"):
        return community.ScenarioRecord(
            scenario="EP01/1_1", record_ids=("~abcde", "~123456"), source=source,
            asset_path="Game_Data/StreamingAssets/story.bundle", path_id=77,
        )

    def test_stage_writes_complete_keys_as_pending_identity_without_touching_extractor(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "Game"
            root.mkdir()
            record = self._record()
            with patch.object(community, "collect_records", return_value=[record]):
                result = community.stage_records(root)
            staged = unity_xuat.parse_xuat(unity_xuat.text_dir(root) / "00_naninovel.txt")
            self.assertEqual(result["records"], 1)
            self.assertEqual(staged, {record.source: record.source})
            manifest = (unity_xuat.text_dir(root) / "00_naninovel_sources.json").read_text(encoding="utf-8")
            self.assertIn("~abcde", manifest)
            self.assertIn(record.source, manifest)

    def test_writes_official_script_document_and_preserves_id_pipe_and_tags(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "Game"
            root.mkdir()
            localization = base / "Localization"
            (localization / "Text").mkdir(parents=True)
            (localization / "Info.txt").write_text("Author\nFont\n", encoding="utf-8")
            font = base / community.FONT_NAME
            font.write_bytes(b"font")
            record = self._record()
            folder = unity_xuat.text_dir(root)
            unity_xuat.write_xuat(folder / "01_filled.txt", {record.source: "你好|<rb>世界</rb>。"})
            with patch.dict(os.environ, {"HANHUA_NANINOVEL_LOCALIZATION": str(localization)}, clear=False), \
                 patch.object(community, "collect_records", return_value=[record]), \
                 patch.object(community, "_available_font", return_value=font):
                result = community.write_community_localization(root)
                again = community.write_community_localization(root)
            script = localization / "Text/Scripts/EP01/1_1.txt"
            content = script.read_text(encoding="utf-8")
            self.assertEqual(result["status"], "written")
            self.assertEqual(again["status"], "written")
            self.assertIn("# ~abcde|~123456", content)
            self.assertIn("; こんにちは|<rb>世界</rb>。", content)
            self.assertIn("你好|<rb>世界</rb>。", content)
            self.assertEqual((localization / "Info.txt").read_text(encoding="utf-8"), "Local AI\nNotoSansSC-VF.ttf\n")
            self.assertTrue((localization / community.FONT_NAME).is_file())

    def test_never_overwrites_third_party_or_manually_changed_output(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "Game"
            root.mkdir()
            loc = base / "Localization"
            (loc / "Text/Scripts").mkdir(parents=True)
            (loc / "Info.txt").write_text("Someone Else\nSome.ttf\n", encoding="utf-8")
            (loc / "Text/Scripts/EP01.txt").write_text("third party", encoding="utf-8")
            with patch.dict(os.environ, {"HANHUA_NANINOVEL_LOCALIZATION": str(loc)}, clear=False):
                blocked = community.write_community_localization(root, [self._record()])
            self.assertEqual(blocked["reason"], "third_party_scripts_present")

    def test_rejects_broken_pipe_translation_and_migrates_only_old_crlf_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "Game"
            root.mkdir()
            loc = base / "Localization"
            (loc / "Text").mkdir(parents=True)
            (loc / "Info.txt").write_text("Author\nFont\n", encoding="utf-8")
            font = base / community.FONT_NAME
            font.write_bytes(b"font")
            record = self._record()
            folder = unity_xuat.text_dir(root)
            # It lost the inline command separator, so native output must keep
            # the Japanese source rather than a structurally corrupt Chinese line.
            unity_xuat.write_xuat(folder / "01_filled.txt", {record.source: "你好世界。"})
            with patch.dict(os.environ, {"HANHUA_NANINOVEL_LOCALIZATION": str(loc)}, clear=False), \
                 patch.object(community, "collect_records", return_value=[record]), \
                 patch.object(community, "_available_font", return_value=font):
                self.assertEqual(community.write_community_localization(root)["status"], "written")
                doc = loc / "Text/Scripts/EP01/1_1.txt"
                # Simulate the older logical-LF manifest against a text-mode
                # CRLF write; it is safe to migrate without accepting edits.
                state = loc / community.STATE_NAME
                data = state.read_text(encoding="utf-8")
                old_hash = community._sha(doc.read_bytes().replace(b"\r\n", b"\n"))
                state.write_text(data.replace(community._sha(doc.read_bytes()), old_hash), encoding="utf-8")
                migrated = community.write_community_localization(root)
            self.assertEqual(migrated["status"], "written")
            self.assertIn(record.source, doc.read_text(encoding="utf-8"))
            self.assertEqual(community.community_pending(root, [record]), [record.source])

    def test_requeues_only_generated_structurally_broken_native_destinations(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "Game"
            root.mkdir()
            record = self._record()
            folder = unity_xuat.text_dir(root)
            unity_xuat.write_xuat(folder / "00_naninovel.txt", {record.source: record.source})
            unity_xuat.write_xuat(folder / "00_preextract.txt", {record.source: "损坏了"})
            unity_xuat.write_xuat(folder / "01_filled.txt", {record.source: "损坏了"})
            unity_xuat.write_xuat(folder / "00_terms.txt", {record.source: "用户词条"})
            self.assertEqual(community.requeue_unsafe_records(root, [record]), 2)
            self.assertNotIn(record.source, unity_xuat.parse_xuat(folder / "00_preextract.txt"))
            self.assertNotIn(record.source, unity_xuat.parse_xuat(folder / "01_filled.txt"))
            self.assertEqual(unity_xuat.parse_xuat(folder / "00_terms.txt")[record.source], "用户词条")

    def test_pending_includes_managed_kana_residue_but_allows_renderer_tags(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "Game"
            root.mkdir()
            document = community.managed.ManagedTextDocument(
                "DefaultUI", ("; English <en> to Japanese <ja-JP> localization document for 'DefaultUI' managed text document", "Unknown: 未知"),
                (community.managed.ManagedTextEntry("Unknown", "未知", 1),),
            )
            source = community.ManagedDocumentSource(document, "asset", 1)
            unity_xuat.write_xuat(unity_xuat.text_dir(root) / "01_filled.txt", {"未知": "未知ナ"})
            self.assertEqual(community.community_pending(root, [], [source]), ["未知"])
            unity_xuat.write_xuat(unity_xuat.text_dir(root) / "01_filled.txt", {"未知": "未知内容"})
            self.assertEqual(community.community_pending(root, [], [source]), [])

    def test_managed_first_create_then_second_fill_preserves_manual_edit(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "Game"
            root.mkdir()
            loc = base / "Localization"
            (loc / "Text").mkdir(parents=True)
            (loc / "Info.txt").write_text("Author\nFont\n", encoding="utf-8")
            font = base / community.FONT_NAME
            font.write_bytes(b"font")
            scenario = self._record("物語")
            document = community.managed.ManagedTextDocument(
                "CharacterNames", ("; English <en> to Japanese <ja> localization document for 'CharacterNames' managed text document", "Kira: キラ"),
                (community.managed.ManagedTextEntry("Kira", "キラ", 1),),
            )
            source = community.ManagedDocumentSource(document, "asset", 1)
            folder = unity_xuat.text_dir(root)
            unity_xuat.write_xuat(folder / "01_filled.txt", {scenario.source: "故事"})
            with patch.dict(os.environ, {"HANHUA_NANINOVEL_LOCALIZATION": str(loc)}, clear=False), \
                 patch.object(community, "_available_font", return_value=font):
                self.assertEqual(community.write_community_localization(root, [scenario], [source])["status"], "written")
                ui = loc / "Text/CharacterNames.txt"
                self.assertIn("Kira: ", ui.read_text(encoding="utf-8"))
                unity_xuat.write_xuat(folder / "01_filled.txt", {scenario.source: "故事", "キラ": "琪拉"})
                self.assertEqual(community.write_community_localization(root, [scenario], [source])["status"], "written")
                self.assertIn("Kira: 琪拉", ui.read_text(encoding="utf-8"))
                ui.write_text("; キラ\nKira: 用户自译\n", encoding="utf-8")
                self.assertEqual(community.write_community_localization(root, [scenario], [source])["status"], "written")
            self.assertIn("Kira: 用户自译", ui.read_text(encoding="utf-8"))

    def test_verified_empty_title_menu_english_falls_back_to_chinese(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp); root = base / "Game"; root.mkdir(); loc = base / "Localization"
            (loc / "Text").mkdir(parents=True); (loc / "Info.txt").write_text("Author\nFont\n", encoding="utf-8")
            font = base / community.FONT_NAME; font.write_bytes(b"font")
            scenario = self._record("物語")
            document = community.managed.ManagedTextDocument(
                "DefaultUI", ("; English <en> to Japanese <ja> localization document for 'DefaultUI' managed text document", "; NEW GAME", "TitleMenu.NewGame: "),
                (community.managed.ManagedTextEntry("TitleMenu.NewGame", "", 2, "NEW GAME"),),
            )
            source = community.ManagedDocumentSource(document, "asset", 1)
            unity_xuat.write_xuat(unity_xuat.text_dir(root) / "01_filled.txt", {scenario.source: "故事"})
            with patch.dict(os.environ, {"HANHUA_NANINOVEL_LOCALIZATION": str(loc)}, clear=False), patch.object(community, "_available_font", return_value=font):
                community.write_community_localization(root, [scenario], [source])
            self.assertIn("TitleMenu.NewGame: 新游戏", (loc / "Text/DefaultUI.txt").read_text(encoding="utf-8"))

    def test_actual_tmp_cjk_failure_falls_back_only_for_managed_ui_english_annotation(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp); root = base / "Game"; root.mkdir(); loc = base / "Localization"
            (loc / "Text").mkdir(parents=True); (loc / "Info.txt").write_text("Author\nFont\n", encoding="utf-8")
            (base / "Player.log").write_text(
                "The character with Unicode value \\u7EE7 was not found in the [Inter-Regular SDF] font asset or any potential fallbacks.\n",
                encoding="utf-8",
            )
            font = base / community.FONT_NAME; font.write_bytes(b"font")
            scenario = self._record("物語")
            document = community.managed.ManagedTextDocument(
                "DefaultUI",
                ("; English <en> to Japanese <ja> localization document for 'DefaultUI' managed text document", "; > CONTINUE", "; コンティニュー", "ControlPanel.Continue: 続行", "; > SAVE", "; セーブ", "ControlPanel.Save: セーブ", "; CONTINUE", "TitleMenu.Continue: "),
                (community.managed.ManagedTextEntry("ControlPanel.Continue", "続行", 3, "コンティニュー", "CONTINUE"),
                 community.managed.ManagedTextEntry("ControlPanel.Save", "セーブ", 6, "セーブ", "SAVE"),
                 # This is the real title-menu format: the Japanese value is
                 # empty and its official display text is the ASCII comment.
                 community.managed.ManagedTextEntry("TitleMenu.Continue", "", 8, "CONTINUE")),
            )
            source = community.ManagedDocumentSource(document, "asset", 1)
            unity_xuat.write_xuat(unity_xuat.text_dir(root) / "01_filled.txt", {scenario.source: "故事", "続行": "继续", "セーブ": "存档"})
            with patch.dict(os.environ, {"HANHUA_NANINOVEL_LOCALIZATION": str(loc)}, clear=False), patch.object(community, "_available_font", return_value=font):
                result = community.write_community_localization(root, [scenario], [source])
            text = (loc / "Text/DefaultUI.txt").read_text(encoding="utf-8")
            self.assertIn("ControlPanel.Continue: CONTINUE", text)
            self.assertIn("ControlPanel.Save: 存档", text)
            self.assertIn("TitleMenu.Continue: CONTINUE", text)
            self.assertEqual(result["managed_ui_ascii_fallback"], 2)
            (base / "Player.log").unlink()
            with patch.dict(os.environ, {"HANHUA_NANINOVEL_LOCALIZATION": str(loc)}, clear=False), patch.object(community, "_available_font", return_value=font):
                stable = community.write_community_localization(root, [scenario], [source])
            self.assertEqual(stable["managed_ui_ascii_fallback"], 2)
            self.assertIn("ControlPanel.Continue: CONTINUE", (loc / "Text/DefaultUI.txt").read_text(encoding="utf-8"))
            self.assertIn("TitleMenu.Continue: CONTINUE", (loc / "Text/DefaultUI.txt").read_text(encoding="utf-8"))

    def test_id_backed_managed_same_form_flows_through_pending_and_acceptance(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "Game"; root.mkdir()
            folder = unity_xuat.text_dir(root); folder.mkdir(parents=True)
            (folder / unity_xuat.PREEXTRACT_SOURCES_NAME).write_text(
                '{"japanese_string_table_sources": {}, "same_form_accepted": []}', encoding="utf-8"
            )
            (folder / "00_naninovel_managed_sources.json").write_text(
                '{"same_form_sources": {"空": ["bundle#path_id=1#naninovel_managed=UI:Blank"]}, "same_form_accepted": []}', encoding="utf-8"
            )
            unity_xuat.write_xuat(folder / "00_naninovel_managed.txt", {"空": "空"})
            keys, accepted = unity_xuat.japanese_string_table_review(folder)
            self.assertIn("空", keys); self.assertNotIn("空", accepted)
            filled, total = unity_xuat.fill_dump(root, lambda batch: ["空" for _ in batch])
            self.assertEqual((filled, total), (0, 1))
            _keys, accepted = unity_xuat.japanese_string_table_review(folder)
            self.assertIn("空", accepted)

    def test_id_backed_pure_han_scenario_same_form_is_accepted_and_not_pending(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "Game"; root.mkdir(); folder = unity_xuat.text_dir(root); folder.mkdir(parents=True)
            (folder / unity_xuat.PREEXTRACT_SOURCES_NAME).write_text(
                '{"japanese_string_table_sources": {}, "same_form_accepted": []}', encoding="utf-8"
            )
            (folder / "00_naninovel_sources.json").write_text(
                '{"same_form_sources": {"沈黙。": ["bundle#path_id=9#naninovel_record=id1"]}, "same_form_accepted": []}', encoding="utf-8"
            )
            unity_xuat.write_xuat(folder / "00_naninovel.txt", {"沈黙。": "沈黙。"})
            self.assertEqual(unity_xuat.fill_dump(root, lambda batch: ["沈黙。" for _ in batch]), (0, 1))
            _keys, accepted = unity_xuat.japanese_string_table_review(folder)
            self.assertIn("沈黙。", accepted)
            record = community.ScenarioRecord("EP01/X", ("id1",), "沈黙。", "bundle", 9)
            self.assertEqual(community.community_pending(root, [record], []), [])

    def test_english_fallback_requires_chinese_and_renders_through_stable_id(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp); root = base / "Game"; root.mkdir(); loc = base / "Localization"
            (loc / "Text").mkdir(parents=True); (loc / "Info.txt").write_text("Author\nFont\n", encoding="utf-8")
            font = base / community.FONT_NAME; font.write_bytes(b"font")
            record = community.ScenarioRecord("EP01/4_1", ("id1",), "A final English line.", "bundle", 1, True)
            unity_xuat.write_xuat(unity_xuat.text_dir(root) / "00_naninovel_english.txt", {record.source: "最后一行英文。"})
            # The generic dump can contain the original English key too; the
            # dedicated reader-verified fallback must take precedence.
            unity_xuat.write_xuat(unity_xuat.text_dir(root) / "01_filled.txt", {record.source: record.source})
            with patch.dict(os.environ, {"HANHUA_NANINOVEL_LOCALIZATION": str(loc)}, clear=False), patch.object(community, "_available_font", return_value=font):
                self.assertEqual(community.community_pending(root, [record], []), [])
                community.write_community_localization(root, [record], [])
            text = (loc / "Text/Scripts/EP01/4_1.txt").read_text(encoding="utf-8")
            self.assertIn("# id1", text); self.assertIn("最后一行英文。", text)


if __name__ == "__main__":
    unittest.main()
