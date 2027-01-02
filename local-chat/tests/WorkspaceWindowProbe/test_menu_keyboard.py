"""Offline checks. Use the real landing loop, Client.select and Client.click.

Keep this file with menu_keyboard.py in tests/WorkspaceWindowProbe. Only
the transport and the unrelated geometry/screenshot checks are simulated.
"""

from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import landing_continuity as landing
import menu_keyboard as menu
import run


class ImageReturnMenuTests(unittest.TestCase):
    def test_new_after_cancellation_checks_the_settled_point_without_retrying_a_click(self):
        from image_generation import verify_landing_target

        def rect(center_y):
            return {"bounds": {"ExpandImagePrompt": dict(x=769.333, y=center_y - 16, w=30, h=32)}}

        def verify(replies, samples):
            calls = []
            def request(action, *args):
                calls.append((action, args))
                return replies.pop(0)
            with patch("image_generation.time.sleep"):
                verify_landing_target(SimpleNamespace(req=request), "ExpandImagePrompt", samples)
            self.assertFalse(replies)
            self.assertTrue(all(name in ("rects", "hit-test-point") for name, _ in calls))
            self.assertEqual(calls[-2][1], ("ExpandImagePrompt", "784.333,504.667"))

        arrived = rect(504.667)
        ok, miss = {"ownsFirst": True}, {"ownsFirst": False}
        samples = []
        verify([rect(559.904), miss, arrived, arrived, ok, arrived], samples)
        self.assertEqual([s["owned"] for s in samples], [False, True])
        verify([arrived, ok, arrived], [])
        blocked = []
        with self.assertRaisesRegex(AssertionError, "ExpandImagePrompt"):
            verify([arrived, miss, arrived, arrived, ok, arrived], blocked)
        self.assertEqual(len(blocked), 1)
        with patch("image_generation.time.monotonic", side_effect=[0, 0, 0, .1, 4]):
            with self.assertRaisesRegex(AssertionError, "Timed out"):
                verify([rect(559.904), miss, arrived], [])

    def test_open_after_selecting_image_draft(self):
        from image_generation import draft_menu_rows
        rows = ["StudioHomeDelete", "StudioOpenImage", "StudioHomeWork", "StudioHomeApi", "StudioHomeHistory", "HomePromptFields"]
        current = dict(isOpen=True, childType="MenuFlyoutPresenter", menuItemIds=rows)
        tooltip = dict(isOpen=True, childType="ToolTip", tooltipIsOpen=True)
        self.assertEqual(draft_menu_rows([tooltip, current], ""), rows)
        self.assertEqual(draft_menu_rows([current, dict(current, isOpen=False)], ""), rows)
        compact = ["StudioHomeApi", "StudioOpenImage", "HomePromptFields"]
        self.assertEqual(draft_menu_rows([dict(current, menuItemIds=compact)], "", detail=True), compact)
        with self.assertRaises(AssertionError):
            draft_menu_rows([current], "", detail=True)
        for popups, diagnostics in [
                ([], ""), ([current, current], ""), ([tooltip], ""),
                ([dict(current, menuItemIds=rows + rows[:1])], ""),
                ([dict(current, menuItemIds=rows[:-1] + ["BrowseVideo_old"])], ""),
                ([dict(current, menuItemIds=rows[1:])], ""),
                ([dict(current, menuItemIds=rows[:-1])], ""),
                ([current], "0x80004005 at IFlyoutBaseMethods.ShowAt")]:
            with self.subTest(popups=popups, diagnostics=diagnostics), self.assertRaises(AssertionError):
                draft_menu_rows(popups, diagnostics)

    def test_selected_draft_requires_detail_and_visible_toolbar(self):
        from image_generation import draft_detail_bounds
        keys = ("ImageDraftDetails", "ImageDraftHeading", "ImageDraftSummary", "ImageHistory",
                "WorkspaceModeToolbar", "DeleteImageSessionButton", "NewSessionButton", "ImageComposerSurface")
        bounds = {key: dict(x=10, y=10, w=480, h=35) for key in keys}
        bounds["NewSessionButton"] = dict(x=398, y=10, w=92, h=35)
        draft_detail_bounds(bounds)
        for key in keys:
            with self.subTest(key=key), self.assertRaises(AssertionError):
                draft_detail_bounds({k: v for k, v in bounds.items() if k != key})
        for extra in ("ImageIntroduction", "RecentChatStrip", "ImageOpen", "ImageContinueShortcut"):
            with self.subTest(extra=extra), self.assertRaises(AssertionError):
                draft_detail_bounds({**bounds, extra: bounds["ImageHistory"]})
        bounds["NewSessionButton"]["x"] = 10
        with self.assertRaises(AssertionError):
            draft_detail_bounds(bounds)
        draft_detail_bounds(bounds, across=False)


class Transport(run.Client):
    def __init__(self):
        # No desktop, native windows, services, files or messages.
        self.dir = Path("unused")
        self.hwnd, self.process = 10, 20
        self.dpi = 144
        self.geometry_reads = 0
        self.dpi_reads = 0
        self.focused = "StudioHomePrompt"
        self.open = False
        self.calls = []
        self.fault = None
        self.active = "video-empty"
        self.data = {"activeId": self.active, "sessions": [
            *[{"id": key, "lastStatus": status} for key, status in landing.OLD_VIDEO_NOTICES.items()],
            {"id": "external-status", "lastStatus": landing.CUSTOM_STATUS},
            {"id": "video-history", "lastStatus": "生成失败", "lastError": "known error"},
            {"id": "video-same-title"},
        ]}

    def _input_site(self):
        return 11

    def get_dpi(self, hwnd):
        self.dpi_reads += 1
        if self.fault == "before drift" and self.dpi_reads == 25:
            return 96  # Only the first read of the fifth pre-open sample.
        if self.fault == "opened drift" and self.dpi_reads == 28:
            return 96  # After the fifth open, before the choice.
        if self.fault == "no dpi" and self.dpi_reads == 30:
            return 0
        return self.dpi if hwnd == 10 else 0

    def window_key(self, key):
        self.calls.append(("key", self._input_site(), key))
        self.open = True

    def req(self, action, id="", value=None):
        if action == "selected":
            return {"id": self.active}
        if action == "focused":
            return {"id": self.focused}
        if action == "focus":
            self.calls.append(("focus", id))
            self.focused = id
            return {"focused": True, "id": id}
        if action == "open-tooltips":
            if not self.open:
                return {"popups": []}
            child = "Border" if self.fault == "unrelated" else "MenuFlyoutPresenter"
            popup = {"isOpen": True, "childType": child}
            if child == "MenuFlyoutPresenter":
                # Keep the flattened geometry below intact even when the presenter
                # contains stale entries. Menu display order may differ from disk.
                rows = ["BrowseVideo_" + s["id"] for s in reversed(self.data["sessions"])]
                if self.active == "old-deleted" and self.fifth_items:
                    rows = self.fifth_items(rows)
                if rows is not None:
                    popup["menuItemIds"] = rows
            return {"popups": [popup] * (2 if self.fault == "double" else 1)}
        if action == "interactive-rects":
            self.geometry_reads += 1
            bounds = {"BrowseVideo_" + s["id"]: {} for s in self.data["sessions"]} if self.open else {}
            if self.active != "external-status":
                bounds["BrowseRecentChats"] = {"x": 1186.67, "y": 770, "w": 86, "h": 32}
            frame = {"bounds": bounds, "scale": self.dpi / 96, "width": 1705.33, "height": 1018}
            if self.geometry_reads == 14:  # Fifth opened sample only.
                if self.fault == "error message":
                    bounds["HistoryOpenError"] = {"x": 5, "y": 30, "w": 300, "h": 32}
                if self.fault == "lost focus":
                    self.focused = "StudioHomePrompt"
                if self.fault == "wrong scale":
                    frame["scale"] = 1
                if self.fault in ("missing scale", "missing height"):
                    del frame[self.fault.split()[-1]]
            return frame
        if action == "rects":
            bounds = {"StudioHomeCard": {}, "BrowseRecentChats": {}}
            if self.fault == "picker":
                bounds["VideoSessionPicker"] = {}
            if self.active == "external-status":
                bounds.update(VideoTaskStatusSurface={}, VideoJobStatus={})
            return {"bounds": bounds}
        if action == "value" and id == "VideoJobStatus":
            return {"value": landing.CUSTOM_STATUS}
        if action != "click":
            raise AssertionError(f"unexpected request {action} {id}")
        self.calls.append(("invoke", id))
        if id == "BrowseRecentChats":
            if self.fault == "fifth" and self.active == "old-deleted":
                raise RuntimeError("click BrowseRecentChats: IFlyoutBaseMethods.ShowAt (0x80004005)")
            if self.fault == "second" and self.active == "old-en":
                raise RuntimeError("ShowAt failed")
            self.open = True
        elif id.startswith("BrowseVideo_"):
            self.active = "video-same-title" if self.fault == "wrong" else id[len("BrowseVideo_"):]
            self.data["activeId"] = self.active
            for session in self.data["sessions"]:
                if session["id"] in landing.OLD_VIDEO_NOTICES and self.fault != "expired":
                    session["lastStatus"] = None
                if self.fault == "lost-error":
                    session.pop("lastError", None)
            self.open = self.fault == "stuck"
        return True


class Client(menu.MenuTrace, Transport):
    pass


class ClipRouteTests(unittest.TestCase):
    def setUp(self):
        self.visible = {"ClipMenuButton", "ContinueVideoClipButton", "VideoEditDraft"}
        self.actions = []
        self.client = object.__new__(run.Client)
        self.client.req = self.request
        delay = patch("run.time.sleep")
        delay.start()
        self.addCleanup(delay.stop)

    def request(self, op, key=None):
        if op in ("rects", "interactive-rects"):
            return {"bounds": dict.fromkeys(self.visible, {})}
        self.assertIn(key, self.visible)
        if op == "info":
            return {"enabled": True}
        if op == "value":
            return {"value": key}
        self.actions.append((op, key))
        if (op, key) == ("click", "VideoEditDraft"):
            self.visible.remove(key)
            self.visible.add("VideoPromptInput")
        elif (op, key) == ("click", "ClipMenuButton"):
            self.visible.update({"RestoreVideoDraftButton", "VideoResultDetailText", "VideoResultNameText"})
        else:
            self.visible.difference_update({"RestoreVideoDraftButton", "VideoResultDetailText", "VideoResultNameText"})

    def test_direct_and_collapsed_and_already_open(self):
        self.client.click_clip_action("ContinueVideoClipButton")
        self.client.expose_clip_action("RestoreVideoDraftButton")
        self.client.click_clip_action("RestoreVideoDraftButton")
        self.assertEqual(self.actions, [("click", key) for key in (
            "ContinueVideoClipButton", "ClipMenuButton", "RestoreVideoDraftButton")])

    def test_metadata_closes_its_menu_and_draft_is_opened_only_once(self):
        self.assertEqual(self.client.clip_metadata(), ("VideoResultNameText", "VideoResultDetailText"))
        self.client.edit_video_draft()
        self.client.edit_video_draft()
        self.assertEqual(self.actions, [("click", "ClipMenuButton"), ("close-flyout", "ClipMenuButton"),
                                        ("click", "VideoEditDraft")])

    def test_absent_action_cannot_be_reported_as_a_click(self):
        with self.assertRaises(AssertionError):
            self.client.click_clip_action("ReviewVideoButton", seconds=.02)
        self.assertEqual(self.actions, [("click", "ClipMenuButton")])


class MenuKeyboardTests(unittest.TestCase):
    def replay(self, opening="invoke", focus="natural", fault=None, start="StudioHomePrompt",
               fifth_items=None, dpi=144, required=None):
        client = self.client = Client()
        client.dpi = dpi
        client.fault = fault
        client.fifth_items = fifth_items
        client.focused = start
        runtime = SimpleNamespace(
            get=lambda path: client.data, con=run.con,
            u=SimpleNamespace(GetDpiForWindow=client.get_dpi),
            proc=SimpleNamespace(GetWindowThreadProcessId=lambda hwnd: (1, 20), GetProcessId=lambda p: p),
            gui=SimpleNamespace(GetClassName=lambda hwnd: "InputSiteWindowClass" if hwnd == 11 else "main"))
        self.report = menu.new_report(opening, focus, required)
        self.report.update(mainWindow={"hwnd": 10, "pid": 20, "thread": 1, "class": "main"},
                           hookWindow={"hwnd": 12 if fault == "wrong owner" else 10, "visible": True},
                           dpi=dpi)
        self.report["fixture"] = menu.history(client.data)
        client.trace(runtime, self.report)
        with (patch.object(run.time, "sleep"),
              patch.object(landing, "_save", return_value={"bounds": {}}),
              patch.object(landing, "_landing_errors", return_value=[]),
              patch.object(landing, "_cross_page_errors", return_value=[])):
            menu.exercise(runtime, landing, client, client.dir, self.report)
        return client.calls

    def test_each_phase_keeps_live_window_and_xaml_measurements_without_extra_requests(self):
        for dpi, scale in ((96, 1), (120, 1.25), (144, 1.5)):
            with self.subTest(dpi=dpi):
                calls = self.replay(start=menu.BUTTON, dpi=dpi)
                self.assertEqual(30, self.client.geometry_reads)
                self.assertNotIn(("focus", menu.BUTTON), calls)
                for step in self.report["steps"]:
                    for phase in ("before", "opened", "closed"):
                        self.assertIn("layout", step[phase], phase)
                        layout = step[phase]["layout"]
                        self.assertEqual((10, dpi, dpi, scale, 1705.33, 1018),
                                         tuple(layout[k] for k in ("hwnd", "dpiBefore", "dpi", "scale", "width", "height")))
                        self.assertIsNone(layout["historyOpenError"])
                self.assertEqual(86, self.report["steps"][4]["before"]["layout"]["opener"]["w"])
                self.assertIsNone(self.report["steps"][-1]["closed"]["layout"]["opener"])

    def test_required_dpi_rejects_a_single_changed_or_incomplete_fifth_sample(self):
        for fault, phase in (("before drift", "before"), ("opened drift", "opened"),
                             ("wrong scale", "opened"), ("missing scale", "opened"),
                             ("missing height", "opened"), ("no dpi", "closed")):
            with self.subTest(fault=fault):
                with self.assertRaisesRegex(AssertionError, f"turn 5 {phase}"):
                    self.replay(start=menu.BUTTON, required=144, fault=fault)
                self.assertEqual(5, len(self.report["steps"]))
                self.assertIn("layout", self.report["steps"][4][phase])
                self.assertEqual("old-deleted-en", self.report["upgrade"]["pending"])
                if phase != "closed":
                    self.assertNotIn(("invoke", "BrowseVideo_old-deleted-en"), self.client.calls)

    def test_required_dpi_binds_to_the_hook_owner_and_rejects_the_wrong_environment(self):
        for dpi, fault in ((96, None), (144, "wrong owner")):
            with self.subTest(dpi=dpi, fault=fault):
                with self.assertRaisesRegex(AssertionError, "DPI|window"):
                    self.replay(start=menu.BUTTON, dpi=dpi, required=144, fault=fault)
                self.assertNotIn(("invoke", menu.BUTTON), self.client.calls)

    def test_strict_natural_and_keyboard_runs_allow_complete_evidence(self):
        for opening, focus, dpi in (("invoke", "natural", 144), ("space", "set", 144),
                                    ("invoke", "natural", 120)):
            with self.subTest(opening=opening, dpi=dpi):
                self.replay(opening, focus, start=menu.BUTTON, dpi=dpi, required=dpi)
                self.assertEqual(10, len(self.report["steps"]))
                self.assertEqual("old-deleted-en", self.report["steps"][4]["saved"]["activeId"])
                self.assertEqual("external-status", self.report["saved"]["activeId"])

    def test_fifth_error_indicator_is_reported_even_if_all_rows_are_present(self):
        with self.assertRaisesRegex(AssertionError, "turn 5 opened.*HistoryOpenError"):
            self.replay(start=menu.BUTTON, required=144, fault="error message")
        fifth = self.report["steps"][4]
        self.assertEqual(13, len(fifth["opened"]["items"]))
        self.assertEqual(300, fifth["opened"]["layout"]["historyOpenError"]["w"])
        self.assertNotIn("choice", fifth)
        self.assertEqual("old-deleted", self.client.data["activeId"])

    def test_fifth_invoke_failure_preserves_both_samples_and_never_retries(self):
        try:
            self.replay(start=menu.BUTTON, required=144, fault="fifth")
        except RuntimeError as exc:
            with patch.object(self.client, "ensure_running", return_value=None):
                menu.capture_failure(self.client, self.report, exc)
        else:
            self.fail("expected ShowAt failure")
        self.assertIn("0x80004005", self.report["errors"][0])
        self.assertEqual(5, self.client.calls.count(("invoke", menu.BUTTON)))
        self.assertEqual("old-deleted-en", self.report["upgrade"]["pending"])
        self.assertNotIn("opened", self.report["steps"][4])
        for sample in (self.report["steps"][4]["before"], self.report["afterFailure"]):
            self.assertEqual("old-deleted", sample["selected"])
            self.assertEqual(144, sample["layout"]["dpi"])
            self.assertEqual(1.5, sample["layout"]["scale"])

    def test_strict_natural_focus_never_silently_changes_to_the_wrong_target(self):
        with self.assertRaisesRegex(AssertionError, "natural focus"):
            self.replay(start=menu.BUTTON, required=144, fault="lost focus")
        self.assertEqual(5, self.client.calls.count(("invoke", menu.BUTTON)))
        self.assertNotIn(("focus", menu.BUTTON), self.client.calls)
        self.assertEqual("StudioHomePrompt", self.report["steps"][5]["before"]["focus"]["id"])

    def test_only_opener_differs_in_matched_focus_pair(self):
        invoke = self.replay("invoke", "set")
        space = self.replay("space", "set")
        self.assertEqual(10, invoke.count(("invoke", menu.BUTTON)))
        self.assertEqual(10, space.count(("focus", menu.BUTTON)))
        self.assertEqual([("key", 11, run.con.VK_SPACE) if c == ("invoke", menu.BUTTON) else c
                          for c in invoke], space)
        self.assertEqual(menu.IDS, self.report["upgrade"]["selected"])
        self.assertEqual([], self.report["upgrade"]["errors"])
        self.assertEqual(landing.CUSTOM_STATUS, self.report["states"][-1]["text"])
        for step in self.report["steps"]:
            self.assertEqual(11, step["keyWindow"]["hwnd"])
            self.assertEqual(13, len(step["opened"]["items"]))
            self.assertEqual([], step["closed"]["items"])
            self.assertEqual(step["pending"], step["saved"]["activeId"])

    def test_natural_never_sets_focus_or_posts_to_another_target(self):
        with self.assertRaisesRegex(AssertionError, "no Space sent"):
            self.replay("space")
        self.assertEqual([("invoke", page) for page in menu.PAGES], self.client.calls)
        self.assertEqual("StudioHomePrompt", self.report["steps"][0]["before"]["focus"]["id"])
        self.assertEqual("old-en", self.report["upgrade"]["pending"])
        calls = self.replay("space", start=menu.BUTTON)
        self.assertNotIn(("focus", menu.BUTTON), calls)
        self.assertEqual(10, calls.count(("key", 11, run.con.VK_SPACE)))

    def test_exception_keeps_completed_and_pending_without_retry(self):
        with self.assertRaisesRegex(RuntimeError, "ShowAt failed"):
            self.replay(fault="second")
        self.assertEqual(["video-empty", "old-en"], self.report["upgrade"]["selected"])
        self.assertEqual("old-busy", self.report["upgrade"]["pending"])
        self.assertEqual(2, self.client.calls.count(("invoke", menu.BUTTON)))

    def test_fifth_open_requires_the_exact_presenter_rows_before_selection(self):
        for label, change in (
            ("26 repeated rows", lambda rows: rows * 2),
            ("foreign row", lambda rows: rows + ["BrowseHanhua_hanhua-history"]),
            ("empty id", lambda rows: rows + [""]),
            ("missing row", lambda rows: rows[1:]),
            ("duplicate replacing a row", lambda rows: [rows[1], *rows[1:]]),
            ("old hook", lambda rows: None),
        ):
            with self.subTest(label=label):
                with self.assertRaisesRegex(AssertionError, "presenter rows"):
                    self.replay(start=menu.BUTTON, fifth_items=change)
                self.assertEqual(5, self.client.calls.count(("invoke", menu.BUTTON)))
                self.assertNotIn(("invoke", "BrowseVideo_old-deleted-en"), self.client.calls)
                self.assertEqual("old-deleted-en", self.report["upgrade"]["pending"])
                self.assertEqual("old-deleted", self.client.data["activeId"])

    def test_same_presenter_rows_in_different_order_allow_all_ten_natural_opens(self):
        calls = self.replay(start=menu.BUTTON)
        self.assertEqual(10, calls.count(("invoke", menu.BUTTON)))
        self.assertNotIn(("focus", menu.BUTTON), calls)
        fifth = self.report["steps"][4]
        self.assertEqual("old-deleted", fifth["prior"])
        self.assertEqual("old-deleted-en", fifth["saved"]["activeId"])
        self.assertEqual(13, len(fifth["opened"]["popups"][0]["menuItemIds"]))

    def test_popup_identity_and_intercepted_exception(self):
        for fault in ("double", "unrelated"):
            with self.subTest(fault=fault), self.assertRaisesRegex(AssertionError, "open popup"):
                self.replay(fault=fault)
            self.assertEqual("old-en", self.report["upgrade"]["pending"])
        self.assertTrue(menu.show_at_error('{"stack":"ABI.Microsoft.UI.Xaml.Controls.Primitives.IFlyoutBaseMethods.ShowAt("}'))
        self.assertFalse(menu.show_at_error('{"stack":"Other.Init()"}'))

    def test_no_picker_fallback_wrong_selection_stuck_menu_or_lost_error(self):
        for fault, message in [("picker", "unexpected fallback"), ("wrong", "History requested"),
                               ("stuck", "menu still open"), ("lost-error", "saved video errors")]:
            with self.subTest(fault=fault), self.assertRaisesRegex(AssertionError, message):
                self.replay(fault=fault)
            self.assertEqual("old-en", self.report["upgrade"]["pending"])

    def test_same_dispatch_evidence_survives_the_native_error(self):
        error = "System.Runtime.InteropServices.COMException (0x80004005) IFlyoutBaseMethods.ShowAt"
        with tempfile.TemporaryDirectory() as folder:
            client = SimpleNamespace(dir=Path(folder), ensure_running=lambda: None,
                                     diagnostic_tail=lambda: "unrelated")
            for evidence in ({"open": ["MenuFlyoutPresenter"], "loaded": True, "hit": False}, None):
                reply = {"error": error, "historyFailure": evidence, "observed": [{"type": "Button"}]}
                with (patch.object(run, "await_reply", return_value=reply) as receive,
                      self.assertRaises(RuntimeError) as caught):
                    run.Client.req(client, "click", menu.BUTTON)
                receive.assert_called_once()
                self.assertIn(error, str(caught.exception))
                self.assertIn("observed UI", str(caught.exception))
                self.assertEqual(evidence is not None, "history at failure" in str(caught.exception))
                if evidence:
                    self.assertIn("MenuFlyoutPresenter", str(caught.exception))

    def test_original_landing_save_errors_are_preserved(self):
        self.replay(fault="expired")
        self.assertTrue(any("expired notice" in e for e in self.report["upgrade"]["errors"]))
