"""Offline checks for model discovery evidence. No client, key store, desktop or sockets."""
from __future__ import annotations

from contextlib import redirect_stderr
import io
import json
from pathlib import PureWindowsPath as Path
import unittest

import chat_api_discovery as probe
from chat_api_catalog import CheckError


class DirectoryReceipt(unittest.TestCase):
    keys = {"A": "fake-alpha", "B": "fake-bravo"}
    host = "127.0.0.1:50901"
    headers = [("Host", host), ("Authorization", "Bearer fake-alpha")]

    def verify(self, request=None, *, site="A", method="GET", path="/v1/models", headers=None):
        probe.verify_get(request or probe.Directory(probe.A), site, self.host, method, path,
                         self.headers if headers is None else headers, self.keys, ("private-draft",))

    def test_discovery_version_selection(self):
        args = ["--exe", "unused", "--out", "unused"]
        self.assertEqual(probe.parse_args(args)[1].candidate_version, "1.0.14.109")
        self.assertEqual(probe.catalog.DISCOVERY_VERSIONS, ("1.0.14.109", "1.0.14.110", "1.0.14.111", "1.0.14.113"))
        for version in ("1.0.14.109", "1.0.14.110", "1.0.14.111", "1.0.14.113"):
            parsed = probe.parse_args(args + ["--candidate-version", version])[1]
            self.assertEqual(parsed.candidate_version, version)
        for version in ("1.0.14.108", "1.0.14.112", "1.0.15.110", "1.0.15.111", "110", "111"):
            with self.subTest(version=version), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                probe.parse_args(args + ["--candidate-version", version])

    def test_discovery_uses_current_catalog_journey(self):
        from types import SimpleNamespace
        api = SimpleNamespace(run=SimpleNamespace(get=lambda path: {}))
        args = (api, SimpleNamespace(dir=Path(r"D:\fixture")), None, {}, {}, None, {})
        task = probe.Journey(*args)
        self.assertEqual((task.baseline_version, task.candidate_version), ("1.0.14.108", probe.VERSION))
        task = probe.Journey(*args, candidate="1.0.14.110")
        self.assertEqual((task.baseline_version, task.candidate_version), ("1.0.14.109", "1.0.14.110"))
        task = probe.Journey(*args, candidate="1.0.14.111")
        self.assertEqual((task.baseline_version, task.candidate_version), ("1.0.14.110", "1.0.14.111"))
        task = probe.Journey(*args, candidate="1.0.14.113")
        self.assertEqual((task.baseline_version, task.candidate_version), ("1.0.14.112", "1.0.14.113"))
        for version in ("1.0.14.108", "1.0.14.112"):
            with self.subTest(version=version), self.assertRaisesRegex(CheckError, "invalid_discovery_candidate"):
                probe.Journey(*args, candidate=version)

    def test_empty_get_and_second_page(self):
        self.verify()
        self.verify(headers=self.headers + [("Content-Length", "0")])
        self.verify(probe.Directory(probe.A, second=True), path="/v1/models?after=catalog%2Fother%2B1")
        self.verify(probe.Directory(probe.B, 404), site="B",
                    headers=[self.headers[0], ("X-API-KEY", self.keys["B"])])

    def test_wrong_target_key_query_and_payload(self):
        for change in (dict(site="B"), dict(method="POST"), dict(path=probe.NEXT),
                       dict(path="/v1/models?key=fake-alpha"), dict(path="/models"),
                       dict(headers=[self.headers[0], ("authorization", "Bearer fake-bravo")])):
            with self.subTest(change=change), self.assertRaises(CheckError):
                self.verify(**change)
        for extra in (("host", self.host), self.headers[1], ("api-key", "fake-alpha"),
                      ("Cookie", "other"), ("X-Api-Key", "fake-bravo"), ("X-Trace", "fake-alpha"),
                      ("X-Trace", "private-draft"), ("Content-Length", "5"), ("Transfer-Encoding", "chunked")):
            with self.subTest(header=extra[0]), self.assertRaises(CheckError):
                self.verify(headers=self.headers + [extra])
        with self.assertRaises(CheckError):
            self.verify(probe.Directory(probe.A, second=True), path="/v1/models?after=catalog/other+1")

    def test_exact_single_trial_and_declared_options(self):
        test = probe.Trial.for_model(probe.ALT, denied=False)
        body = dict(model=probe.ALT.model, messages=[dict(role="user", content="Reply only with OK.")],
                    max_tokens=128, temperature=.25, stream=True)

        def verify(**changes):
            probe.catalog.verify_request(test, "A", self.host, "POST", "/v1/chat/completions",
                                         self.headers + [("Content-Type", "application/json")],
                                         json.dumps({**body, **changes}).encode(), self.keys, ("private-draft",))
        verify()
        for change in (dict(model=probe.A.model), dict(stream=False), dict(max_tokens=321),
                       dict(temperature=.5), dict(attachments=["private-draft"]),
                       dict(messages=[dict(role="user", content="private-draft"), *body["messages"]])):
            with self.subTest(field=next(iter(change))), self.assertRaises(CheckError):
                verify(**change)


class Evidence(unittest.TestCase):
    def first_page(self):
        wire = probe.Wire()
        wire.arm("list", probe.Directory(probe.A))
        first = wire.accept("A")
        wire.record(first, "GET", probe.MODELS)
        wire.responded(first)
        return wire

    def test_trial_http_status_and_response(self):
        for denied, profile, status in [(True, probe.DENIED, 403), (False, probe.ALT, 200)]:
            with self.subTest(denied=denied):
                wire = probe.Wire()
                wire.arm("trial", probe.Trial.for_model(profile, denied=denied))
                ticket = wire.accept(profile.site)
                wire.record(ticket, "POST", probe.catalog.CHAT_PATH)
                wire.responded(ticket)
                wire.check(1)
                self.assertEqual(wire.snapshot()[0]["status"], status)
                body = probe.reply(ticket.request)
                self.assertEqual("error" in body, denied)
                self.assertEqual("choices" in body, not denied)
                self.assertEqual(ticket.request.finish, "stop")

    def test_two_pages_are_one_action_no_extra_calls(self):
        wire = self.first_page()
        with self.assertRaises(CheckError):
            wire.check(1)
        second = wire.accept("A")
        self.assertTrue(second.request.second)
        wire.record(second, "GET", probe.NEXT)
        wire.responded(second)
        wire.check(2)
        self.assertEqual([row["page"] for row in wire.snapshot()], [1, 2])
        self.assertIsNone(wire.accept("A"))
        with self.assertRaisesRegex(CheckError, "unarmed"):
            wire.check(3)

    def test_cross_listener_and_automatic_post_fail(self):
        wire = self.first_page()
        self.assertIsNone(wire.accept("B"))
        with self.assertRaisesRegex(CheckError, "wrong_listener"):
            wire.healthy()
        wire = probe.Wire()
        wire.arm("manual", probe.Directory(probe.B, 404))
        only = wire.accept("B")
        wire.record(only, "GET", probe.MODELS)
        wire.responded(only)
        wire.check(1)
        self.assertIsNone(wire.accept("B"))
        with self.assertRaisesRegex(CheckError, "unarmed"):
            wire.healthy()

    def test_filter_excludes_the_item_not_the_control(self):
        msg = "select ChatApiDiscoveredBox: System.InvalidOperationException: No item x in ChatApiDiscoveredBox"
        self.assertTrue(probe.no_item_error(RuntimeError(msg + "\r\n   at hook"), "x"))
        for error in (RuntimeError(msg + "Other"), RuntimeError("No interactive element has id ChatApiDiscoveredBox."),
                      RuntimeError("hook timeout"), RuntimeError(msg.replace("item x", "item y"))):
            self.assertFalse(probe.no_item_error(error, "x"))

    def test_list_success_is_not_authentication_or_chat_success(self):
        for text in ("读取了 3 个候选模型。未保存，不代表密钥有效。", "3 models listed. Not saved or tested."):
            self.assertTrue(probe.count_feedback(text))
        for text in ("获取 13 个模型", "3 个模型，鉴权成功", "3 个模型，已保存", "3 models. Ready to chat.",
                     "3 models. Saved.", "3 models. Authenticated.", "连接成功"):
            self.assertFalse(probe.count_feedback(text))

    def test_private_paths_only(self):
        appdata = Path("C:/Users/Synthetic/AppData/Local")
        exe = Path("D:/stage/QwenLocalChat.WinUI.exe")
        out = Path("D:/evidence")
        probe.validate_paths(exe, out, appdata)
        for bad, target in ((appdata / "Programs/Local AI" / exe.name, out),
                            (exe, appdata / "Local AI/data"), (exe, exe.parent / "run"),
                            (Path("//host/share") / exe.name, out), (exe, Path("D:/Local AI/logs"))):
            with self.assertRaises(CheckError):
                probe.validate_paths(bad, target, appdata)


if __name__ == "__main__":
    unittest.main()
