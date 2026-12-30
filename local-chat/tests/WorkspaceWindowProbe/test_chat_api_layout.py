"""Offline controls for the supported editor journeys. No client, screenshots or sockets."""
from contextlib import redirect_stderr
import io
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import chat_api_layout as probe


class PickerEvidence(unittest.TestCase):
    """The popup reports the app's settled selection, including a rejected switch."""

    def choose(self, requested, expected, observed, final, *, opened=True, expanded=False):
        from unittest.mock import Mock
        import chat_api_quick as quick

        client = Mock()
        client.popup_select.return_value = dict(popupOpened=opened, route="uia-popup-selection-item",
            selected=observed, closedBySelection=not expanded, forcedTestCollapse=False)
        client.info.return_value = dict(expanded=expanded)
        client.req.return_value = dict(id=final)
        report = {"stage": "picker", "popups": []}
        quick.Scenario.popup(SimpleNamespace(client=client, report=report), quick.MODEL, requested, expected)
        client.popup_select.assert_called_once_with(quick.MODEL, requested)
        client.req.assert_called_once_with("selected", quick.MODEL)
        return report["popups"][0]

    def test_dirty_secret_reverts_then_discard_allows_the_same_choice(self):
        blocked = self.choose("0", "1", "1", "1")
        allowed = self.choose("0", "0", "0", "0")
        self.assertEqual((blocked["requested"], blocked["selected"], blocked["final"]), ("0", "1", "1"))
        self.assertEqual((allowed["requested"], allowed["selected"], allowed["final"]), ("0", "0", "0"))

    def test_attempt_echo_stale_readback_or_unintended_switch_is_not_proof(self):
        for wanted, reply, final in (("1", "0", "1"), ("1", "1", "0"), ("1", "0", "0"),
                                     ("0", "1", "1"), ("0", "0", "1"), ("0", None, "0")):
            with self.subTest(wanted=wanted, reply=reply, final=final), self.assertRaises(probe.api.ProbeError):
                self.choose("0", wanted, reply, final)

    def test_no_popup_or_expanded_popup_is_not_a_choice(self):
        for opened, expanded in ((False, False), (True, True)):
            with self.subTest(opened=opened, expanded=expanded), self.assertRaises(probe.api.ProbeError):
                self.choose("0", "1", "1", "1", opened=opened, expanded=expanded)


class Window:
    """The transport can open and cancel a warning. It must never fetch or approve."""
    def __init__(self, lang, fault):
        self.lang, self.fault = lang, fault
        self.endpoint = SimpleNamespace(authority="127.0.0.1:49153", address="http://127.0.0.1:49153/v1", rows=[])
        self.buttons = []
        self.edits = []
        self.warning = False
        self.prompt = "可能计费" if lang == "zh-CN" else "Charges may apply."
        self.values = {
            "SettingsPageTitle": "设置" if lang == "zh-CN" else "Settings",
            probe.ID: probe.M1, probe.NAME: probe.TITLE, probe.ADDRESS: self.endpoint.address + "/chat/completions",
            probe.LIMIT: "", probe.TEMP: "", probe.CAPTION: f"{self.endpoint.authority} {probe.M1} {self.prompt}",
        }

    def req(self, action, key="", value=None):
        if action == "settings-layout":
            viewport = dict(x=0, y=0, w=490, h=600)
            return dict(window=viewport, contentViewport=viewport, scale=1.5)
        if action in ("rects", "interactive-rects"):
            fields = [probe.ID, "ChatApiKey", probe.FETCH, probe.TRY, probe.CANCEL]
            if self.warning:
                fields.extend(probe.PROMPT)
            boxes = {k: dict(x=15, y=45*i, w=280, h=40) for i, k in enumerate(fields)}
            if self.warning and self.fault == "overlap":
                boxes[probe.CONFIRM] = boxes[probe.BACK]
            return {"bounds": boxes}
        if action == "value":
            return {"value": self.values[key]}
        if action == "text-layout":
            return {"font": 14 if self.fault == "font" else 22}
        if action == "selected":
            return {"id": "0"}
        if action == "hit-test-point":
            return {"ownsFirst": key != self.fault}
        raise AssertionError(action)

    def info(self, key):
        return dict(enabled=True, readOnly=self.fault == "readonly",
                    label=probe.LABELS[self.lang].get(key))

    def set_value(self, key, value):
        if key != probe.ID:
            raise AssertionError(key)
        self.values[key] = value
        self.edits.append(value)

    def click(self, key):
        self.buttons.append(key)
        if key == probe.TRY:
            self.warning = True
            if self.fault == "early":
                self.endpoint.rows.append({})
        elif key == probe.BACK:
            self.warning = False
            if self.fault == "late":
                self.endpoint.rows.append({})
            if self.fault == "lost":
                self.values[probe.ID] = ""
        elif key != probe.CANCEL:
            raise AssertionError("Unexpected action " + key)


class LayoutTests(unittest.TestCase):
    def test_health_ports_and_both_api_listeners_must_be_distinct(self):
        profiles = {
            "model-service.json": {"port": 18000},
            "model-profiles.json": {"profiles": [{"service": {"port": 18000}}, {"service": {"port": 18001}}]},
            "video-model-profiles.json": {"profiles": [{"Service": {"port": 18002}}]},
        }
        def verify(a, b):
            endpoints = {k: SimpleNamespace(server_address=("127.0.0.1", n))
                         for k, n in (("A", a), ("B", b))}
            return probe.check_ports(profiles, endpoints)

        self.assertEqual(verify(19000, 19001)["models"], [18000, 18001, 18002])
        for pair in [(19000, 18000), (18001, 19001), (19000, 18002), (19000, 19000)]:
            with self.subTest(pair=pair), self.assertRaisesRegex(probe.api.ProbeError, "listener_collision"):
                verify(*pair)

    def test_unexpected_traffic_is_classified_without_persisting_content(self):
        for method, path, label in [
            ("GET", "/health", "health"), ("GET", "/system_stats", "video-health"),
            ("GET", "/v1/models", "models"), ("POST", probe.api.CHAT_PATH, "chat-post"),
            ("POST", "/other?private=query", "other"), ("GET", "/health?private=query", "other"),
        ]:
            with self.subTest(label=label):
                row = {"expected": False, "route": False, "messages": False}
                probe.note_unexpected(row, method, path, {"Authorization": "fixture-value", "Content-Length": "14"})
                self.assertEqual(row["unexpected"], {"kind": label, "authorization": True, "bodyDeclared": True})
                self.assertFalse(all(row.values()))
                self.assertNotIn("fixture-value", str(row))
                self.assertNotIn("private", str(row))
        row = {"expected": True}
        probe.note_unexpected(row, "POST", probe.api.CHAT_PATH, {})
        self.assertEqual(row, {"expected": True})

    def test_version_gate_keeps_the_original_default(self):
        args = ["--exe", "unused", "--out", "unused"]
        self.assertEqual(probe.parse_args(args)[1].candidate_version, "1.0.14.108")
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            probe.parse_args(args + ["--discovery-only"])
        for version in ("1.0.14.109", "1.0.14.110", "1.0.14.111", "1.0.14.113"):
            newer = args + ["--candidate-version", version]
            self.assertFalse(probe.parse_args(newer)[1].discovery_only)
            parsed = probe.parse_args(newer + ["--discovery-only"])[1]
            self.assertTrue(parsed.discovery_only)
            self.assertEqual(parsed.candidate_version, version)
        for version in ("1.0.14.108", "1.0.14.112", "110", "111", "113", "1.0.15.113"):
            with self.subTest(version=version), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                probe.parse_args(args + ["--candidate-version", version, "--discovery-only"])

    def replay(self, case, fault=None):
        client = Window(case[0], fault)
        editor = probe.Editor(client, None, case, {"windows": []}, True)

        def frame(name, anchor, *, together, static_anchor=False):
            boxes = client.req("rects")["bounds"]
            editor.record["images"].append(dict(fieldRects={key: boxes[key] for key in together}))

        with (patch.object(probe.api, "editor"), patch.object(probe.layout, "wait_for_settled_bounds"),
              patch.object(editor, "phase"), patch.object(editor, "frame", frame)):
            editor.inspect_discovery(client.endpoint)
        return client, editor.record

    def test_narrow_both_languages_edit_and_cancel_only(self):
        for case in (probe.NARROW_ZH, probe.NARROW):
            with self.subTest(case=case):
                c, evidence = self.replay(case)
                self.assertEqual(c.edits, ["manual-entry", probe.M1])
                self.assertEqual(c.buttons, [probe.TRY, probe.BACK, probe.CANCEL])
                self.assertTrue(evidence["trial"]["cancelled"])
                self.assertEqual(evidence["trial"]["afterCancel"], 0)

    def test_blocked_actions_overlap_request_or_lost_id(self):
        for fault in (probe.ID, probe.FETCH, probe.TRY, probe.BACK, probe.CONFIRM,
                      "readonly", "font", "overlap", "early", "late", "lost"):
            with self.subTest(fault=fault), self.assertRaises(probe.api.ProbeError):
                self.replay(probe.NARROW, fault)

    def test_edit_guidance_distinguishes_saved_sibling_from_replacement_in_both_languages(self):
        for lang, new, existing in (
                ("zh-CN", "保存会替换当前模型。请放弃更改后点添加模型。", "已保存。放弃更改后选择已存模型。"),
                ("en-US", "Saving will replace it. Discard and choose Add model.",
                 "Already saved. Discard and choose a saved model.")):
            probe.verify_replacement(new, lang, False)
            probe.verify_replacement(existing, lang, True)
            for wrong, duplicate in ((existing, False), (new, True), (existing + new, True),
                                     ("", False), ("", True), ("Saving will replace it.", False)):
                with self.subTest(lang=lang, duplicate=duplicate, wrong=wrong), self.assertRaises(probe.api.ProbeError):
                    probe.verify_replacement(wrong, lang, duplicate)

    def test_charge_warning_cannot_use_a_different_target_or_language(self):
        host = "127.0.0.1:5000"
        for prompt in (f"{host}0 quartz 可能计费", f"{host} quartz-other 可能计费",
                       f"{host} quartz.2 可能计费", f"{host} quartz 不可能计费",
                       f"{host} quartz", f"{host} quartz Charges may apply."):
            with self.subTest(prompt=prompt), self.assertRaises(probe.api.ProbeError):
                probe.verify_prompt(prompt, host, "zh-CN")
