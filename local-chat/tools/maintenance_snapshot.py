"""Check maintenance inputs separately from the immutable release record.

Use with known Local AI source archives only. Never extracts or runs their files.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import stat
import zipfile

ROOT = Path(__file__).resolve().parents[1]
# A source manifest describes the version being maintained. Keep its UI allow-list,
# product files and build settings; refresh only guidance and its validation tools.
MAINTENANCE = (
    "AGENTS.md", "docs/product-direction.md", "docs/local-ai-maintenance-sop.md",
    "docs/workspace-ui-sop.md", "docs/winui-ui-baseline.md", "docs/winui-ui-baseline.json", "docs/ui-change-ledger.json",
    "tools/maintenance_snapshot.py", "tests/test_maintenance_snapshot.py",
    "docs/windows-installer.md", "docs/chat-api.md", "tools/release_retention.py", "tests/test_release_retention.py",
    "tools/clear-archived-release.ps1", "tools/clear-staged-installer.ps1",
    "tools/asset_retention.py", "tests/test_asset_retention.py",
    "tests/verify-winui-ui-baseline.ps1", "tests/verify_ui_surface_inventory.py",
    "tests/test_ui_surface_inventory.py", "tests/WorkspaceWindowProbe/related_controls.py",
    "tests/WorkspaceWindowProbe/test_related_controls.py", "tests/WorkspaceWindowProbe/native_review.py",
    "tests/test_review_children.py", "tests/verify-installed-release.ps1",
    "tests/installed_release_suite.py", "tests/test_installed_release_suite.py",
    # Keep the shared picker, chat fixtures and their callers on the same revision.
    "tests/WorkspaceWindowProbe/run.py", "tests/WorkspaceWindowProbe/customization.py",
    "tests/WorkspaceWindowProbe/chat_reading_wheel.py",
    "tests/WorkspaceWindowProbe/reading_scope.py", "tests/WorkspaceWindowProbe/media_customization.py",
    "tests/WorkspaceWindowProbe/visual_writing.py",
    "tests/WorkspaceWindowProbe/geometry.py", "tests/WorkspaceWindowProbe/verify_receipt.py",
    "tests/WorkspaceWindowProbe/interface_language.py", "tests/WorkspaceWindowProbe/image_generation.py",
    "tests/WorkspaceWindowProbe/image_studio.py", "tests/WorkspaceWindowProbe/image_single_file_export.py",
    "tests/WorkspaceWindowProbe/image_polish.py",
    "tests/WorkspaceWindowProbe/image_continuous.py", "tests/WorkspaceWindowProbe/image_continuous_real.py",
    "tests/WorkspaceWindowProbe/image_real_e2e.py", "tests/WorkspaceWindowProbe/translation_memory_review.py",
    "tests/WorkspaceWindowProbe/game_text_window.py", "tests/WorkspaceWindowProbe/vision_review_child.py",
    "tests/WorkspaceWindowProbe/test_reply.py",
    "tests/WorkspaceWindowProbe/workspace_details.py", "tests/WorkspaceWindowProbe/settings_order.py",
    "tests/WorkspaceWindowProbe/workspace_modules.py", "tests/WorkspaceWindowProbe/workspace_starters.py",
    "tests/WorkspaceWindowProbe/starter_editing.py", "tests/WorkspaceWindowProbe/workspace_feedback.py",
    "tests/WorkspaceWindowProbe/window_layout.py", "tests/WorkspaceWindowProbe/test_window_layout_sections.py",
    "tests/WorkspaceWindowProbe/test_customization_sections.py",
    "tests/WorkspaceWindowProbe/hanhua_queue.py", "tests/WorkspaceWindowProbe/hanhua_submission.py",
    "tests/WorkspaceWindowProbe/chat_customization.py", "tests/WorkspaceWindowProbe/video_composer.py",
    "tests/WorkspaceWindowProbe/workspace_reconnect.py", "tests/WorkspaceWindowProbe/model_start_feedback.py",
    "tests/WorkspaceWindowProbe/operations.py",
    "tests/WorkspaceWindowProbe/task_windows.py", "tests/WorkspaceWindowProbe/window_ownership.py",
    "tests/WorkspaceWindowProbe/test_navigation_motion.py", "tests/WorkspaceWindowProbe/settings_paths.py",
    "tests/WorkspaceWindowProbe/chat_general.py", "tests/WorkspaceWindowProbe/chat_revision.py",
    "tests/WorkspaceWindowProbe/chat_progress.py", "tests/WorkspaceWindowProbe/chat_manuscript.py",
    "tests/WorkspaceWindowProbe/chat_reference.py", "tests/WorkspaceWindowProbe/overlay_theme.py",
    "tests/WorkspaceWindowProbe/video_relocation.py", "tests/WorkspaceWindowProbe/video_recovery_edges.py",
    "tests/WorkspaceWindowProbe/chat_api.py", "tests/WorkspaceWindowProbe/model_quick_switch.py",
    "tests/WorkspaceWindowProbe/workspace_api_fixture.py", "tests/WorkspaceWindowProbe/workspace_api_flow.py",
    "tests/WorkspaceWindowProbe/workspace_api_menu.py", "tests/WorkspaceWindowProbe/workspace_continue.py",
    "tests/WorkspaceWindowProbe/probe_payload.py", "tests/WorkspaceWindowProbe/test_probe_payload.py",
    "tests/WorkspaceWindowProbe/chat_api_catalog.py", "tests/WorkspaceWindowProbe/test_chat_api_catalog.py",
    "tests/WorkspaceWindowProbe/chat_api_quick.py", "tests/WorkspaceWindowProbe/chat_api_layout.py",
    "tests/WorkspaceWindowProbe/chat_api_discovery.py", "tests/WorkspaceWindowProbe/test_chat_api_discovery.py",
    "tests/WorkspaceWindowProbe/chat_api_discovery_race.py", "tests/WorkspaceWindowProbe/test_chat_api_discovery_race.py",
    "tests/WorkspaceWindowProbe/test_chat_api_layout.py", "tests/WorkspaceWindowProbe/chat_api_continuity.py",
    "tests/WorkspaceWindowProbe/test_chat_api_continuity.py",
    "tests/WorkspaceWindowProbe/chat_ambiguous_draft.py", "tests/WorkspaceWindowProbe/chat_api_page_race.py",
    "tests/WorkspaceWindowProbe/recall_drafts.py", "tests/WorkspaceWindowProbe/video_blank_full_prompt.py",
    "tests/WorkspaceWindowProbe/menu_keyboard.py", "tests/WorkspaceWindowProbe/test_menu_keyboard.py",
    "tests/WorkspaceWindowProbe/chat_continuity.py", "tests/WorkspaceWindowProbe/chat_sources.py",
    "tests/WorkspaceWindowProbe/chat_everyday.py", "tests/WorkspaceWindowProbe/chat_automatic.py",
    "tests/WorkspaceWindowProbe/media_reveal.py",
    "tests/WorkspaceWindowProbe/export_roundtrip.py", "tests/WorkspaceWindowProbe/explorer_probe.py",
    "tests/WorkspaceWindowProbe/StartupHook.cs", "tests/WorkspaceWindowProbe/landing_continuity.py",
    "tests/WorkspaceWindowProbe/video_entry.py", "tests/WorkspaceWindowProbe/video_lora.py",
    "tests/WorkspaceWindowProbe/visual_versions.py", "tests/WorkspaceWindowProbe/close_prompt.py",
    "tests/WorkspaceWindowProbe/visual_homes.py",
    "tests/WorkspaceWindowProbe/design_parity.py", "tests/WorkspaceWindowProbe/prototype_acceptance.py",
    "tests/WorkspaceWindowProbe/test_landing_continuity_layout.py", "tests/WorkspaceWindowProbe/navigation_motion.py",
    "tests/WorkspaceWindowProbe/offline_preservation.py", "tests/WorkspaceWindowProbe/video_versions.py",
    "tests/WorkspaceWindowProbe/video_clip_edit.py", "tests/WorkspaceWindowProbe/video_clip_media.py",
    "tests/WorkspaceWindowProbe/video_frame_origin.py", "tests/WorkspaceWindowProbe/video_board_return.py",
    "tests/WorkspaceWindowProbe/draft_return.py", "tests/WorkspaceWindowProbe/recall_sources.py",
    "tests/WorkspaceWindowProbe/search_sources.py",
    "tests/WorkspaceWindowProbe/video_worker_timing.py", "tests/WorkspaceWindowProbe/video_worker_mix.py",
    "tests/WorkspaceWindowProbe/product_transfer.py", "tests/WorkspaceWindowProbe/visual_translation.py",
    "tests/WorkspaceWindowProbe/product_starters.py", "tests/WorkspaceWindowProbe/product_search.py",
    "tests/WorkspaceWindowProbe/workspace_actions.py", "tests/WorkspaceWindowProbe/workspace_copy.py", "tests/WorkspaceWindowProbe/product_status.py",
    # Older snapshots still contain the rejected artwork, layout and transient-status checks.
    "tests/WorkspaceWindowProbe/icons.py", "tests/WorkspaceWindowProbe/style_library.py",
    "tests/WorkspaceWindowProbe/first_question.py", "tests/WorkspaceWindowProbe/footer_actions.py", "tests/WorkspaceWindowProbe/theme_sweep.py",
    "tests/WorkspaceWindowProbe/theme_caption.py", "tests/WorkspaceWindowProbe/artwork_picker.py",
    "tests/WorkspaceWindowProbe/toggle_theme.py", "tests/WorkspaceWindowProbe/text_selection_theme.py",
    "tests/WorkspaceWindowProbe/settings_layout.py", "tests/WorkspaceWindowProbe/edit_regeneration.py",
)
PRODUCT = ("local-chat/src/QwenLocalChat.WinUI/QwenLocalChat.WinUI.csproj",
           "local-chat/tools/build-release-installer.ps1", "local-chat/tests/ui-surface-inventory.json")


def authority_for(root: Path) -> Path:
    # An isolated build under the workspace's artifacts directory must compare
    # against the working project, not the copy that supplied the old snapshot.
    for parent in root.resolve().parents:
        if parent.name.casefold() == "artifacts":
            live = parent.parent / "experiments/memos-local-codex/local-chat"
            if live.is_dir():
                return live
    return root


def expected(root: Path) -> dict[str, bytes]:
    result = {}
    for name in MAINTENANCE:
        path = root / name
        if not path.is_file() or path.resolve() != root.resolve() / name:
            raise ValueError(f"Missing or redirected maintenance file: {name}")
        result[name] = path.read_bytes()
    for path, references in (
        ("AGENTS.md", ("docs/product-direction.md", "docs/local-ai-maintenance-sop.md", "docs/workspace-ui-sop.md")),
        ("docs/local-ai-maintenance-sop.md", ("product-direction.md", "workspace-ui-sop.md", "tools/maintenance_snapshot.py")),
        ("docs/workspace-ui-sop.md", ("product-direction.md", "local-ai-maintenance-sop.md", "native_review.py")),
        ("docs/product-direction.md", ("## 本机使用定位", "local-ai-maintenance-sop.md", "workspace-ui-sop.md")),
    ):
        text = result[path].decode("utf-8-sig")
        for ref in references:
            if ref not in text:
                raise ValueError(f"Missing maintenance reference in {path}: {ref}")
    return result


def tree_diff(root: Path, authority: Path) -> list[str]:
    current = expected(authority)
    if root.resolve() == authority.resolve():
        return []
    return [name for name, data in current.items()
            if not (root / name).is_file() or (root / name).read_bytes() != data]


def digest(stream) -> str:
    stream.seek(0)
    return hashlib.file_digest(stream, "sha256").hexdigest()


def members(z: zipfile.ZipFile) -> set[str]:
    seen = set()
    paths = set()
    for item in z.infolist():
        path = item.filename
        if (path.casefold() in seen or "\\" in path or ":" in path
                or any(part in {"", ".", ".."} for part in path.rstrip("/").split("/"))
                or stat.S_ISLNK(item.external_attr >> 16) or item.flag_bits & 1):
            raise ValueError("Ambiguous, unsafe or encrypted archive entry")
        seen.add(path.casefold())
        paths.add(path)
    if not set(PRODUCT) <= paths:
        raise ValueError("Not a Local AI source archive")
    return paths


def inspect_archive(path: Path, authority: Path, output: Path | None = None,
                    approved: str | None = None) -> dict:
    content = {"local-chat/" + key: value for key, value in expected(authority).items()}
    with path.open("rb") as stream:
        original = digest(stream)
        if output is not None and (not approved or original != approved.lower()):
            raise ValueError("Source archive does not match the release receipt")
        with zipfile.ZipFile(stream) as source:
            names = members(source)
            changes = [key for key, value in content.items()
                       if key not in names or source.getinfo(key).file_size != len(value) or source.read(key) != value]
            result = dict(sourceSha256=original, differences=changes, members=len(names))
            if output is None:
                return result
            if output.exists() or output.is_symlink():
                raise FileExistsError("Choose an unused output path. Existing archives are preserved.")
            # The approved input is immutable. Only allow-listed project files can be added.
            with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as target:
                for name in sorted(names | content.keys()):
                    target.writestr(name, content[name] if name in content else source.read(name))
            with zipfile.ZipFile(output) as copy:
                if members(copy) != names | content.keys():
                    raise ValueError("Unexpected maintenance archive inventory")
                for name in copy.namelist():
                    wanted = content[name] if name in content else source.read(name)
                    if copy.read(name) != wanted:
                        raise ValueError(f"Content mismatch: {name}")
                result.update(outputMembers=len(copy.namelist()), preserved=len(names - set(changes)))
        if digest(stream) != original:
            raise ValueError("Input changed during refresh")
    with output.open("rb") as stream:
        result["outputSha256"] = digest(stream)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    for action in ("tree", "check", "refresh"):
        mode.add_argument("--" + action, type=Path)
    parser.add_argument("--authority", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--sha256")
    args = parser.parse_args()
    if bool(args.refresh) != bool(args.output) or bool(args.refresh) != bool(args.sha256):
        parser.error("Only --refresh requires both --output and --sha256")
    authority = args.authority or authority_for(args.tree or ROOT)
    try:
        if args.tree:
            report = {"differences": tree_diff(args.tree, authority)}
        else:
            report = inspect_archive(args.check or args.refresh, authority, args.output, args.sha256)
        ok = bool(args.refresh) or not report["differences"]
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        ok, report = False, {"error": str(exc)}
    print(json.dumps(dict(status="PASS" if ok else "FAIL", **report), ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
