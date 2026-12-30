"""Regression cases for project guidance carried by a historical source archive."""
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import maintenance_snapshot as snapshot


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.live = self.folder / "experiments/memos-local-codex/local-chat"
        self.work = self.folder / "artifacts/isolated/local-chat"
        for name, data in snapshot.expected(snapshot.ROOT).items():
            for root in (self.live, self.work):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        self.old = self.folder / "published.zip"
        self.new = self.folder / "next.zip"
        with zipfile.ZipFile(self.old, "x") as out:
            for path in snapshot.PRODUCT:
                out.writestr(path, b"historical product input")
            out.writestr("local-chat/docs/product-direction.md", b"old priorities")
        self.sha = hashlib.sha256(self.old.read_bytes()).hexdigest()

    def test_missing_or_obsolete_directions_are_detected_and_the_release_is_preserved(self):
        path = "local-chat/docs/product-direction.md"
        diff = snapshot.inspect_archive(self.old, self.live)["differences"]
        self.assertIn(path, diff)
        self.assertIn("local-chat/AGENTS.md", diff)
        self.assertIn("local-chat/docs/windows-installer.md", diff)
        self.assertIn("local-chat/docs/chat-api.md", diff)
        self.assertIn("local-chat/tools/release_retention.py", diff)
        self.assertIn("local-chat/tools/clear-archived-release.ps1", diff)
        self.assertIn("local-chat/tools/clear-staged-installer.ps1", diff)
        self.assertIn("local-chat/tests/test_release_retention.py", diff)
        self.assertIn("local-chat/tools/asset_retention.py", diff)
        self.assertIn("local-chat/tests/test_asset_retention.py", diff)
        self.assertIn("local-chat/tests/WorkspaceWindowProbe/chat_sources.py", diff)
        self.assertIn("local-chat/tests/WorkspaceWindowProbe/image_studio.py", diff)
        self.assertIn("local-chat/tests/WorkspaceWindowProbe/image_polish.py", diff)
        snapshot.inspect_archive(self.old, self.live, self.new, self.sha)
        self.assertEqual([], snapshot.inspect_archive(self.new, self.live)["differences"])
        with zipfile.ZipFile(self.new) as bundle:
            for script in ("chat_api", "chat_api_catalog", "test_chat_api_catalog",
                           "chat_api_quick", "chat_api_layout", "test_chat_api_layout",
                           "chat_api_discovery", "test_chat_api_discovery",
                           "chat_api_continuity", "test_chat_api_continuity", "chat_api_page_race", "chat_ambiguous_draft", "recall_drafts", "video_blank_full_prompt",
                           "chat_api_discovery_race", "test_chat_api_discovery_race",
                           "menu_keyboard", "test_menu_keyboard", "model_quick_switch",
                           "chat_general", "chat_revision", "chat_manuscript", "chat_progress", "settings_paths",
                           "prototype_acceptance", "navigation_motion", "test_navigation_motion", "chat_sources", "chat_continuity", "chat_automatic", "chat_everyday",
                           "video_relocation", "video_recovery_edges", "video_entry", "video_lora", "visual_versions", "close_prompt", "run", "customization", "window_layout", "visual_homes",
                           "reading_scope", "media_customization", "visual_writing",
                           "geometry", "verify_receipt", "interface_language", "image_generation", "image_studio", "image_polish",
                           "image_single_file_export", "image_real_e2e", "translation_memory_review", "game_text_window",
                           "vision_review_child", "test_reply",
                           "workspace_details", "settings_order", "workspace_modules", "workspace_starters", "starter_editing", "workspace_feedback",
                           "test_customization_sections", "test_window_layout_sections", "hanhua_submission",
                           "hanhua_queue", "chat_customization", "video_composer", "workspace_reconnect", "model_start_feedback", "operations", "task_windows", "window_ownership", "overlay_theme",
                           "chat_reference", "explorer_probe", "export_roundtrip",
                           "icons", "style_library", "settings_layout", "edit_regeneration",
                           "footer_actions", "first_question", "theme_sweep", "theme_caption", "artwork_picker", "toggle_theme",
                           "text_selection_theme", "product_transfer", "product_starters", "product_search",
                           "offline_preservation", "video_versions", "video_clip_edit", "video_clip_media",
                           "draft_return", "recall_sources", "search_sources", "video_worker_timing", "video_worker_mix"):
                name = f"tests/WorkspaceWindowProbe/{script}.py"
                self.assertEqual(bundle.read("local-chat/" + name), (self.live / name).read_bytes())
            self.assertEqual(bundle.read("local-chat/docs/winui-ui-baseline.json"),
                             (self.live / "docs/winui-ui-baseline.json").read_bytes())
            for item in snapshot.PRODUCT:
                self.assertEqual(b"historical product input", bundle.read(item))
        self.assertEqual(self.sha, hashlib.sha256(self.old.read_bytes()).hexdigest())
        with (self.live / "docs/product-direction.md").open("ab") as note:
            note.write(b"\nnew decision")
        self.assertEqual([path], snapshot.inspect_archive(self.new, self.live)["differences"])

    def test_build_under_artifacts_uses_separate_project_as_reference(self):
        owner = snapshot.authority_for(self.work)
        self.assertEqual(owner, self.live.resolve())
        self.assertEqual(snapshot.tree_diff(self.work, owner), [])
        # A version-specific UI inventory may differ, whereas split guidance must not.
        (self.work / "tests/ui-surface-inventory.json").write_text("historical")
        self.assertEqual(snapshot.tree_diff(self.work, owner), [])
        (self.work / "docs/workspace-ui-sop.md").write_text("old")
        self.assertEqual(snapshot.tree_diff(self.work, owner), ["docs/workspace-ui-sop.md"])

    def test_wrong_source_or_existing_target_cannot_be_overwritten(self):
        with self.assertRaisesRegex(ValueError, "receipt"):
            snapshot.inspect_archive(self.old, self.live, self.new, "0" * 64)
        self.assertFalse(self.new.exists())
        with self.assertRaises(FileExistsError):
            snapshot.inspect_archive(self.old, self.live, self.old, self.sha)
        self.assertEqual(self.sha, hashlib.sha256(self.old.read_bytes()).hexdigest())

    def test_disconnected_project_entry_rejected_even_if_its_name_is_unchanged(self):
        (self.live / "AGENTS.md").write_text("no direction")
        with self.assertRaisesRegex(ValueError, "AGENTS.md"):
            snapshot.tree_diff(self.work, self.live)


if __name__ == "__main__":
    unittest.main()
