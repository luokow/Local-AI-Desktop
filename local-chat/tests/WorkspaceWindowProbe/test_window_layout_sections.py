"""Dispatch checks for the selectable window-layout evidence chains."""
import json
from contextlib import ExitStack, contextmanager
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import window_layout
from design_parity import model_group_errors


class WindowLayoutSectionTests(unittest.TestCase):
    @contextmanager
    def isolated_window_chain(self):
        """Exercise the public section dispatch without a Windows desktop or app."""
        events = {"samples": 0, "closes": 0, "independent": [], "moves": 0}

        class Client:
            hwnd = 1
            dpi = 96
            process = object()

            def __init__(self):
                self.starts = []
                self.resizes = []
                self.large = False
                self.page = "chat"

            def start(self, configure=None, preserve_settings=False):
                self.starts.append((configure, preserve_settings))
                self.large = configure is not None or (getattr(self, "preserve_reading", False) and self.large)

            def stop(self):
                pass

            def resize(self, width, height, allow_offscreen=False):
                self.resizes.append((width, height, allow_offscreen))

            def click(self, selector):
                for name, (mode_selector, *_) in window_layout.run.HEIGHT_BARS.items():
                    if selector == mode_selector:
                        self.page = name

            def shot(self, path):
                events["shot"] = path.name

            def req(self, action, *args):
                if action == "header-baselines":
                    size = 22 if self.large else 14
                    rail = {name: {"baseline": 10, "typography": {"family": "Segoe UI", "size": size}}
                            for name in ("chat", "video", "hanhua", "image")}
                    return {"rail": rail, "action": None, "selector": None}
                if action != "rects":
                    raise AssertionError(f"unexpected client request: {action} {args}")
                # The .58 welcome frames have a shared card, no working session
                # picker, and no video or translation inspector until entry.
                width = self.resizes[-1][0]
                if self.page == "chat" and width != 460:
                    events["samples"] += 1
                host, card = {960: (858, 720), 1020: (930, 738), 460: (409, 409)}.get(width, (1300, 840))
                left = (host - card) / 2
                def box(x, y, w, h):
                    return dict(x=x, y=y, w=w, h=h)
                bounds = {"WorkspaceLayoutHost": box(0, 0, host, 700),
                          "ChapterArtwork": box(host/2-150, 20, 300, 151),
                          "ChapterTitle": box(host/2-40, 180, 80, 30)}
                # Video and localization host the shared introduction in a full-width wrapper.
                top = 36 if self.page == getattr(self, "empty_band", None) else 0
                stage = {"chat": "ChatEmptyState", "image": "ImageIntroduction"}.get(self.page, "StudioWelcome")
                bounds[stage] = (box(0, top, host, 240 - top) if stage == "StudioWelcome"
                                 else box(left, top + 12, card, 218 - top))
                if width == "maximize" and hasattr(self, "maximized_intro"):
                    canvas, art = self.maximized_intro
                    bounds[stage]["h"] = canvas
                    bounds["ChapterArtwork"] = box(host/2-art, 12, 2*art, art)
                    if canvas >= 235:
                        bounds["ChapterTitle"]["y"] = 206
                bounds[{"chat":"ChatComposerSurface", "image":"ImageComposerSurface"}.get(self.page,"StudioHomeCard")] = box(left, 280, card, 120)
                name = {"image":"ImageModel", "video":"VideoModelSummaryText"}.get(self.page,"TextModelSummaryText")
                bounds.update(ComposerModelButton=box(left, 408, 160, 32),
                              WorkspaceModelMenu=box(left+160, 408, 32, 32))
                bounds[name] = box(left+28, 416, 106, 16)
                if self.page == "image":
                    bounds["ImageCompactSettings"] = box(left+201, 408, 150, 32)
                if self.page in ("chat", "image"):
                    bounds["MessageInput" if self.page == "chat" else "ImagePrompt"] = box(left+12, 284, card-24, 26)
                tools = {"chat": ["ExpandChatInputButton", "MoreActionsButton", "ChatInputInfoButton", "SendButton"],
                         "video": ["ImportFirstFrame", "StudioHomeMore", "BeginVideoStudio"],
                         "image": ["ImageBack", "ImageParameters", "ExpandImagePrompt", "ImageHomeMore", "ImageSubmit"],
                         "hanhua": ["HomeGameKind", "HomeImageKind", "StudioHomeMore", "BeginHanhuaStudio"]}
                for i, key in enumerate(tools[self.page]):
                    bounds[key] = box(left + 10 + 70*i, 310, 60, 40)
                if getattr(self, "miss", None) in bounds:
                    del bounds[self.miss]
                return dict(width=host+100, height=800, bounds=bounds)

        client, desktop = Client(), mock.Mock()

        def independent(report, section, *_args):
            events["independent"].append(section)
            report["checks"][section] = {"fake": section}
            return []

        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(window_layout.run.svc, "CreateDesktop", return_value=desktop))
            stack.enter_context(mock.patch.object(window_layout.run, "Client", return_value=client))
            stack.enter_context(mock.patch.object(window_layout, "wait_for_workspace"))
            stack.enter_context(mock.patch.object(window_layout, "work_area", return_value=(0, 0, 810, 610)))
            stack.enter_context(mock.patch.object(window_layout.run.gui, "GetWindowRect", return_value=(10, 10, 800, 600)))
            stack.enter_context(mock.patch.object(window_layout.run.gui, "GetWindowPlacement",
                                                   return_value=(0, window_layout.run.con.SW_SHOWMAXIMIZED, 0, 0, 0)))
            stack.enter_context(mock.patch.object(window_layout.run.gui, "SetWindowPos",
                                                   side_effect=lambda *_args: events.__setitem__("moves", events["moves"] + 1)))
            stack.enter_context(mock.patch.object(window_layout, "starter_row", return_value={"ok": True}))
            stack.enter_context(mock.patch.object(window_layout, "normal_close",
                                                   side_effect=lambda _client: events.__setitem__("closes", events["closes"] + 1)))
            stack.enter_context(mock.patch.object(window_layout, "_add_independent_check", side_effect=independent))
            stack.enter_context(mock.patch.object(window_layout.time, "sleep"))
            yield events, client, desktop

    def test_image_tool_row_requires_a_named_settings_target_and_attached_menu(self):
        def rect(x, w, y=440):
            return dict(x=x, y=y, w=w, h=32)
        b = dict(ComposerModelButton=rect(350, 160), ImageModel=rect(378, 105),
                 WorkspaceModelMenu=rect(510, 32), ImageParameters=rect(100, 198), ImageNext=rect(150, 140))
        def check(**changes):
            return model_group_errors("image", dict(width=812, height=648, bounds=dict(b, **changes)))
        self.assertEqual([], check())
        self.assertTrue(check(WorkspaceModelMenu=rect(706, 32)))
        self.assertTrue(check(WorkspaceModelMenu=rect(510, 26)))
        self.assertTrue(check(ImageModel=rect(184, 105)))
        self.assertTrue(check(ImageCompactSettings=rect(550, 140)))
        self.assertTrue(check(ImageParameters=rect(100, 40)))
        b["ImageCompactSettings"] = b.pop("ImageNext")
        self.assertEqual([], check())
        del b["ComposerModelButton"], b["ImageModel"]
        self.assertTrue(check())

    def test_unknown_section_fails_before_private_desktop(self):
        with tempfile.TemporaryDirectory() as temporary:
            with mock.patch.object(window_layout.run.svc, "CreateDesktop") as desktop:
                with self.assertRaisesRegex(ValueError, "Unknown window-layout section"):
                    window_layout.measure(Path("candidate.exe"), Path(temporary), "unknown")
            desktop.assert_not_called()

    def test_landing_section_runs_only_its_existing_chain_and_marks_partial_receipt(self):
        calls = []
        landing = types.SimpleNamespace(
            check=lambda *args: calls.append(args) or {"errors": [], "evidence": "landing"})
        with tempfile.TemporaryDirectory() as temporary:
            desktop = mock.Mock()
            with (mock.patch.dict(sys.modules, {"landing_continuity": landing}),
                  mock.patch.object(window_layout.run.svc, "CreateDesktop", return_value=desktop)):
                window_layout.measure(Path("candidate.exe"), Path(temporary), "landing")
            receipt = json.loads((Path(temporary) / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual("SECTION_PASS", receipt["status"])
        self.assertEqual("landing", receipt["section"])
        self.assertEqual({"landing"}, set(receipt["checks"]))
        self.assertEqual(1, len(calls))

    def test_related_section_uses_its_existing_evidence_gate(self):
        related = types.SimpleNamespace(
            check=lambda *args: {"finding": "related"},
            evidence_errors=lambda result: [] if result["finding"] == "related" else ["wrong result"])
        with tempfile.TemporaryDirectory() as temporary:
            desktop = mock.Mock()
            with (mock.patch.dict(sys.modules, {"related_controls": related}),
                  mock.patch.object(window_layout.run.svc, "CreateDesktop", return_value=desktop)):
                window_layout.measure(Path("candidate.exe"), Path(temporary), "related")
            receipt = json.loads((Path(temporary) / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual("SECTION_PASS", receipt["status"])
        self.assertEqual("related", receipt["section"])
        self.assertEqual({"related"}, set(receipt["checks"]))
        desktop.CloseDesktop.assert_called_once()

    def test_related_section_preserves_an_existing_failure(self):
        related = types.SimpleNamespace(
            check=lambda *args: {"finding": "broken"},
            evidence_errors=lambda result: ["related control missing"])
        with tempfile.TemporaryDirectory() as temporary:
            desktop = mock.Mock()
            with (mock.patch.dict(sys.modules, {"related_controls": related}),
                  mock.patch.object(window_layout.run.svc, "CreateDesktop", return_value=desktop)):
                with self.assertRaisesRegex(SystemExit, "related control missing"):
                    window_layout.measure(Path("candidate.exe"), Path(temporary), "related")
            receipt = json.loads((Path(temporary) / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual("FAIL", receipt["status"])

    def test_responsive_section_keeps_all_five_size_samples_without_restore_chain(self):
        with tempfile.TemporaryDirectory() as temporary, self.isolated_window_chain() as (events, client, _desktop):
            window_layout.measure(Path("candidate.exe"), Path(temporary), "responsive")
            receipt = json.loads((Path(temporary) / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual("SECTION_PASS", receipt["status"])
        self.assertEqual({"workArea", "initial", "dpi", "starterResize", "normal", "transition", "wide", "wideShort", "maximized"}, set(receipt["checks"]))
        self.assertEqual(5, events["samples"])
        self.assertEqual("maximized-chat.png", events["shot"])
        self.assertEqual(0, events["closes"])
        self.assertEqual(1, len(client.starts))

    def test_maximized_art_accounts_for_short_canvas_without_accepting_compact_art(self):
        # A 1024 x 720 desktop produced a 231 DIP introduction with 142 DIP artwork.
        for canvas, art, valid in ((207, 130, True), (231, 142, True), (231, 138, False), (231, 130, False),
                                   (239, 148, True), (254, 142, False), (254, 151, True)):
            with (self.subTest(canvas=canvas, art=art), tempfile.TemporaryDirectory() as temporary,
                  self.isolated_window_chain() as (_, client, _desktop)):
                client.maximized_intro = (canvas, art)
                if valid:
                    window_layout.measure(Path("candidate.exe"), Path(temporary), "responsive")
                else:
                    with self.assertRaisesRegex(SystemExit, "maximized/chat uses the compact illustration"):
                        window_layout.measure(Path("candidate.exe"), Path(temporary), "responsive")

    def test_empty_command_row_does_not_steal_the_top_of_any_landing_page(self):
        for page in ("chat", "video", "hanhua", "image"):
            with self.subTest(page=page), tempfile.TemporaryDirectory() as temporary, self.isolated_window_chain() as (_, client, _desktop):
                client.empty_band = page
                with self.assertRaisesRegex(SystemExit, page + " .*upper canvas"):
                    window_layout.measure(Path("candidate.exe"), Path(temporary), "responsive")

    def test_missing_action_on_a_neighbor_page_fails_even_when_chat_is_valid(self):
        with tempfile.TemporaryDirectory() as temporary, self.isolated_window_chain() as (_, client, _desktop):
            client.miss = "BeginHanhuaStudio"
            with self.assertRaisesRegex(SystemExit, "BeginHanhuaStudio"):
                window_layout.measure(Path("candidate.exe"), Path(temporary), "responsive")
            receipt = json.loads((Path(temporary) / "receipt.json").read_text(encoding="utf-8"))
            self.assertEqual("FAIL", receipt["status"])

    def test_restore_requires_the_actual_session_actions_in_the_compact_card(self):
        with tempfile.TemporaryDirectory() as temporary, self.isolated_window_chain() as (_, client, _desktop):
            client.miss = "MoreActionsButton"
            with self.assertRaisesRegex(SystemExit, "MoreActionsButton"):
                window_layout.measure(Path("candidate.exe"), Path(temporary), "restore")
            receipt = json.loads((Path(temporary) / "receipt.json").read_text(encoding="utf-8"))
            self.assertEqual("FAIL", receipt["status"])

    def test_restore_section_preserves_reopen_chain_without_responsive_samples(self):
        with tempfile.TemporaryDirectory() as temporary, self.isolated_window_chain() as (events, client, _desktop):
            window_layout.measure(Path("candidate.exe"), Path(temporary), "restore")
            receipt = json.loads((Path(temporary) / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual("SECTION_PASS", receipt["status"])
        self.assertEqual({"workArea", "initial", "dpi", "moved", "reopened", "largeFontHeaders", "reopenedMaximized", "unmaximized", "largeFontCompactActions"}, set(receipt["checks"]))
        self.assertEqual(0, events["samples"])
        self.assertEqual(2, events["closes"])
        self.assertEqual([False, True, True], [preserve for _configure, preserve in client.starts])
        self.assertEqual(1, events["moves"])
        self.assertEqual(client.resizes.count(("maximize", None, False)), 2)
        self.assertGreaterEqual(client.resizes.count(("restore", None, False)), 2)

    def test_default_keeps_responsive_restore_and_related_chains_once_each(self):
        with tempfile.TemporaryDirectory() as temporary, self.isolated_window_chain() as (events, client, _desktop):
            window_layout.measure(Path("candidate.exe"), Path(temporary))
            receipt = json.loads((Path(temporary) / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual("PASS", receipt["status"])
        self.assertEqual(5, events["samples"])
        self.assertEqual(2, events["closes"])
        self.assertEqual(["landing", "related"], events["independent"])
        self.assertEqual(3, len(client.starts))


if __name__ == "__main__":
    unittest.main()
