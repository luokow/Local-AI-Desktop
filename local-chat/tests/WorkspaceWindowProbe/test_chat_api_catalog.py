"""Offline negative controls. No Windows imports, clients, sockets or stored credentials."""
import argparse
from contextlib import redirect_stderr
import copy
import io
import json
from pathlib import PureWindowsPath
from types import SimpleNamespace
import unittest

import chat_api_catalog as probe


class VersionSelection(unittest.TestCase):
    def parse(self, *argv):
        parser = argparse.ArgumentParser(allow_abbrev=False)
        parser.add_argument("--expect-duplicate", action="store_true")
        return probe.parse_probe_args(parser, argv)

    def test_default_and_explicit_candidates_pin_the_predecessor(self):
        self.assertEqual(self.parse().candidate_version, "1.0.14.108")
        self.assertEqual(probe.BASELINES, {"1.0.14.108": "1.0.14.107", "1.0.14.109": "1.0.14.108",
                                           "1.0.14.110": "1.0.14.109", "1.0.14.111": "1.0.14.110",
                                           "1.0.14.113": "1.0.14.112"})
        for expected in probe.BASELINES:
            with self.subTest(candidate=expected):
                self.assertEqual(self.parse("--candidate-version", expected).candidate_version, expected)
        prior = self.parse("--expect-duplicate")
        self.assertTrue(prior.expect_duplicate)
        self.assertEqual(prior.candidate_version, "1.0.14.108")

    def test_other_versions_and_wrong_duplicate_diagnostic_fail_before_launch(self):
        for version in ("1.0.14.107", "1.0.14.112", "1.0.15.109", "1.0.15.110", "1.0.15.111",
                        "109", "110", "111", "113", "1.0.15.113",
                        "1.0.14.109", "1.0.14.110", "1.0.14.111", "1.0.14.113"):
            argv = ["--candidate-version", version]
            if version in ("1.0.14.109", "1.0.14.110", "1.0.14.111", "1.0.14.113"):
                argv.append("--expect-duplicate")
            with self.subTest(argv=argv), redirect_stderr(io.StringIO()) as error:
                with self.assertRaises(SystemExit) as stop:
                    self.parse(*argv)
                self.assertEqual(stop.exception.code, 2)
                self.assertIn("--expect-duplicate" if len(argv) == 3 else "--candidate-version", error.getvalue())

    def test_both_named_assemblies_must_match_the_requested_side(self):
        ui, core = "QwenLocalChat.WinUI.dll", "QwenLocalChat.Core.dll"
        exe = PureWindowsPath(r"D:\staging\QwenLocalChat.WinUI.exe")
        for expected, wrong in [("1.0.14.107", "1.0.14.108"), ("1.0.14.108", "1.0.14.107"),
                                ("1.0.14.108", "1.0.14.109"), ("1.0.14.109", "1.0.14.108"),
                                ("1.0.14.109", "1.0.14.110"), ("1.0.14.110", "1.0.14.109"),
                                ("1.0.14.110", "1.0.14.111"), ("1.0.14.111", "1.0.14.110"),
                                ("1.0.14.112", "1.0.14.113"), ("1.0.14.113", "1.0.14.112")]:
            ok, other = {"version": expected}, {"version": wrong}
            identity = {"assemblies": {ui: ok, core: ok}}
            legacy = SimpleNamespace(identity=lambda path: identity)
            self.assertIs(probe.artifact(legacy, exe, expected), identity)
            for invalid in ({}, {ui: ok}, {core: ok}, {ui: ok, "Other.dll": ok},
                            {ui: other, core: ok}, {ui: ok, core: other}, {ui: other, core: other}):
                identity["assemblies"] = invalid
                with self.subTest(expected=expected, files=invalid), self.assertRaisesRegex(
                        probe.CheckError, "expected_both_assemblies"):
                    probe.artifact(legacy, exe, expected)

    def test_all_four_launches_must_use_one_permitted_pair_and_exit_normally(self):
        for old, new in [("1.0.14.107", "1.0.14.108"), ("1.0.14.108", "1.0.14.109"),
                         ("1.0.14.109", "1.0.14.110"), ("1.0.14.110", "1.0.14.111"),
                         ("1.0.14.112", "1.0.14.113")]:
            launches = [dict(version=v, normalExit=True) for v in (old, new, new, new)]
            probe.verify_launches(launches, new)
            for index in range(4):
                changed = copy.deepcopy(launches)
                changed[index]["version"] = new if index == 0 else old
                unclosed = copy.deepcopy(launches)
                unclosed[index]["normalExit"] = False
                for invalid in (changed, unclosed, launches[:index] + launches[index + 1:]):
                    with self.subTest(candidate=new, rows=invalid), self.assertRaisesRegex(
                            probe.CheckError, "incomplete_restart_journey"):
                        probe.verify_launches(invalid, new)

    def test_113_cannot_skip_the_112_baseline(self):
        launches = [dict(version=v, normalExit=True) for v in ["1.0.14.111"] + ["1.0.14.113"] * 3]
        with self.assertRaisesRegex(probe.CheckError, "incomplete_restart_journey"):
            probe.verify_launches(launches, "1.0.14.113")

    def test_111_cannot_skip_the_110_baseline(self):
        launches = [dict(version=v, normalExit=True) for v in ["1.0.14.109"] + ["1.0.14.111"] * 3]
        with self.assertRaisesRegex(probe.CheckError, "incomplete_restart_journey"):
            probe.verify_launches(launches, "1.0.14.111")

    def test_110_cannot_skip_the_109_baseline(self):
        launches = [dict(version=v, normalExit=True) for v in ["1.0.14.108"] + ["1.0.14.110"] * 3]
        with self.assertRaisesRegex(probe.CheckError, "incomplete_restart_journey"):
            probe.verify_launches(launches, "1.0.14.110")


class ReceivedRequest(unittest.TestCase):
    def setUp(self):
        self.keys = {"A": "synthetic-alpha", "B": "synthetic-bravo"}
        self.host = "127.0.0.1:47123"
        self.headers = [("Host", self.host), ("X-API-Key", "synthetic-bravo"),
                        ("Content-Type", "application/json; charset=utf-8")]
        self.turn = probe.Request(probe.Profile("B", "same", 192, None, False),
                                  ("before", "reply", "now"), "answer")
        self.body = {"model": "same", "messages": [
            {"role": "user", "content": "before"}, {"role": "assistant", "content": "reply"},
            {"role": "user", "content": "now"}], "max_tokens": 192, "stream": False}

    def verify(self, *, site="B", method="POST", path="/v1/chat/completions", headers=None,
               body=None, raw=None):
        probe.verify_request(self.turn, site, self.host, method, path,
                             self.headers if headers is None else headers,
                             json.dumps(self.body if body is None else body).encode() if raw is None else raw,
                             self.keys, ("not-for-this-chat",))

    def test_x_key_and_legacy_bearer_with_identical_model_name(self):
        self.verify()
        self.turn = probe.Request(probe.Profile("A", "same"), ("before", "reply", "now"), "answer")
        self.headers[1] = ("authorization", "Bearer synthetic-alpha")
        del self.body["max_tokens"]
        with self.assertRaisesRegex(probe.CheckError, "wrong_listener"):
            self.verify(site="B")
        self.verify(site="A")
        with self.assertRaisesRegex(probe.CheckError, "wrong_auth"):
            self.verify(site="A", headers=self.headers + [("x-api-key", "synthetic-bravo")])
        with self.assertRaisesRegex(probe.CheckError, "unexpected_fields"):
            self.verify(site="A", body={**self.body, "temperature": 0})

    def test_wrong_listener_origin_method_or_path(self):
        for reason, change in [
            ("listener", dict(site="A")), ("method", dict(method="GET")),
            ("path", dict(path="/v1/chat/completions?key=synthetic-bravo")),
            ("host", dict(headers=self.headers + [("host", self.host)])),
            ("host", dict(headers=[("Host", "127.0.0.1:47124"), *self.headers[1:]])),
        ]:
            with self.subTest(reason=reason), self.assertRaisesRegex(probe.CheckError, reason):
                self.verify(**change)

    def test_wrong_key_extra_identity_and_side_channels(self):
        for header in [("Authorization", "Bearer synthetic-bravo"), ("x-api-key", "synthetic-alpha"),
                       ("X-API-KEY", "synthetic-bravo"), ("api-key", "other"),
                       ("Proxy-Authorization", "other"), ("x-goog-api-key", "other"), ("Cookie", "id=x")]:
            with self.subTest(header=header[0]), self.assertRaisesRegex(probe.CheckError, "wrong_auth"):
                self.verify(headers=self.headers + [header])
        with self.assertRaisesRegex(probe.CheckError, "wrong_auth") as failure:
            self.verify(headers=[self.headers[0], ("X-Api-Key", "synthetic-alpha"), self.headers[2]])
        self.assertNotIn("synthetic-alpha", str(failure.exception))
        with self.assertRaisesRegex(probe.CheckError, "header_leak"):
            self.verify(headers=self.headers + [("X-Trace", "not-for-this-chat")])
        with self.assertRaisesRegex(probe.CheckError, "header_leak"):
            self.verify(headers=self.headers + [("X-Trace", "synthetic-bravo")])

    def test_exact_history_and_options(self):
        for reason, change in [
            ("history", {"messages": self.body["messages"][-1:]}),
            ("history", {"messages": list(reversed(self.body["messages"]))}),
            ("history", {"messages": [{"role": "user", "content": "not-for-this-chat"},
                                      *self.body["messages"]]}),
            ("model", {"model": "wrong-model"}), ("stream", {"stream": 0}),
            ("max_tokens", {"max_tokens": 193}), ("unexpected_fields", {"metadata": {}}),
            ("unexpected_fields", {"temperature": None}), ("unexpected_fields", {"max_completion_tokens": 192}),
        ]:
            with self.subTest(reason=reason), self.assertRaisesRegex(probe.CheckError, reason):
                self.verify(body={**self.body, **change})
        with self.assertRaisesRegex(probe.CheckError, "duplicate_json_key"):
            self.verify(raw=b'{"model":"other","model":"same"}')
        self.turn = probe.Request(probe.Profile("A", "alt", 321, 0.25, True), ("only",), "answer")
        self.headers[1] = ("Authorization", "Bearer synthetic-alpha")
        self.body = {"model": "alt", "stream": True, "max_tokens": 321, "temperature": 0.25,
                     "messages": [{"role": "user", "content": "only"}]}
        self.verify(site="A")
        with self.assertRaisesRegex(probe.CheckError, "temperature"):
            self.verify(site="A", body={**self.body, "temperature": 0.5})
        with self.assertRaisesRegex(probe.CheckError, "stream"):
            self.verify(site="A", body={**self.body, "stream": False})


class Ordering(unittest.TestCase):
    def setUp(self):
        self.log = probe.WireLog()
        self.first = probe.Request(probe.Profile("A", "same"), ("one",), "ok-one")
        self.second = probe.Request(probe.Profile("B", "same"), ("two",), "ok-two")

    def test_a_queue_is_silent_until_explicit_release(self):
        self.log.arm("held", self.first, hold=True)
        first = self.log.accept("A")
        self.assertFalse(first.gate.is_set())
        self.log.received(first)
        self.log.check(1, holding=True)
        self.log.release(first, "dequeued", self.second)
        self.assertTrue(first.gate.is_set())
        self.log.responded(first)
        second = self.log.accept("B")
        self.log.received(second)
        self.log.responded(second)
        self.log.check(2)
        self.assertEqual([row["site"] for row in self.log.snapshot()], ["A", "B"])

    def test_duplicate_early_or_wrong_site_is_sticky(self):
        for bad in ("A", "B"):
            with self.subTest(site=bad):
                log = probe.WireLog()
                log.arm("held", self.first, hold=True)
                first = log.accept("A")
                log.received(first)
                log.accept(bad)
                with self.assertRaisesRegex(probe.CheckError, "unarmed_request"):
                    log.check(1, holding=True)
        self.log.arm("single", self.first)
        self.log.accept("B")
        with self.assertRaisesRegex(probe.CheckError, "wrong_listener"):
            self.log.check(1)

    def test_not_received_and_not_delivered_are_distinct(self):
        self.log.arm("single", self.first)
        with self.assertRaisesRegex(probe.CheckError, "missing_request"):
            self.log.check(1)
        first = self.log.accept("A")
        self.log.received(first)
        with self.assertRaisesRegex(probe.CheckError, "reply_not_sent"):
            self.log.check(1)
        self.log.responded(first)
        self.log.check(1)
        self.log.accept("B")
        with self.assertRaisesRegex(probe.CheckError, "unarmed_request"):
            self.log.check(1)


class Persistence(unittest.TestCase):
    def setUp(self):
        self.chat = dict(id="left", apiScopeId="a2", history=[
            dict(role="user", content="one", apiScopeId="a1", turnId="1"),
            dict(role="assistant", content="first", apiScopeId="a1", turnId="1"),
            dict(role="user", content="two", apiScopeId="a2", turnId="2"),
            dict(role="assistant", content="second", apiScopeId="a2", turnId="2")],
            transcript=[dict(label="你", text="one", turnId="1"), dict(label="AI", text="first", turnId="1"),
                        dict(label="你", text="two", turnId="2"), dict(label="AI", text="second", turnId="2")])
        self.expected = [("a1", "one", "first"), ("a2", "two", "second")]

    def test_exact_pairs_in_both_stores(self):
        self.assertEqual(probe.verify_turns(self.chat, self.expected), ["1", "2"])
        for section, index, key, wrong, error in [
            ("history", 2, "apiScopeId", "a1", "history_scope"),
            ("history", 3, "role", "user", "history_role"),
            ("history", 3, "content", "other chat", "history_text"),
            ("history", 3, "turnId", "1", "turn_identity"),
            ("transcript", 2, "turnId", "x", "transcript_identity"),
            ("transcript", 3, "text", "first", "transcript_text"),
        ]:
            item = copy.deepcopy(self.chat)
            item[section][index][key] = wrong
            with self.subTest(error=error), self.assertRaisesRegex(probe.CheckError, error):
                probe.verify_turns(item, self.expected)
        for key in ("history", "transcript"):
            item = copy.deepcopy(self.chat)
            item[key].extend(item[key][-2:])
            with self.assertRaisesRegex(probe.CheckError, "count"):
                probe.verify_turns(item, self.expected)
        item = copy.deepcopy(self.chat)
        for key in ("history", "transcript"):
            for row in item[key][-2:]:
                row["turnId"] = "1"
        with self.assertRaisesRegex(probe.CheckError, "turn_identity"):
            probe.verify_turns(item, self.expected)

    def test_stable_scope_and_explicit_replacement(self):
        ids = {"A": "scope-107"}
        probe.bind_scope(ids, "A", "scope-107")
        probe.bind_scope(ids, "B", "scope-b")
        for tag, value, error in [("A", "scope-b", "changed"), ("A2", "scope-107", "reused"),
                                  ("new-B", "scope-b", "reused"), ("A2", None, "missing")]:
            with self.subTest(tag=tag), self.assertRaisesRegex(probe.CheckError, error):
                probe.bind_scope(ids, tag, value)
        probe.bind_scope(ids, "new-B", "scope-replacement")

    def test_stale_notice_must_explain_how_to_select_a_connection(self):
        self.assertTrue(probe.stale_notice("此对话的 API 连接已更改或清除。请重新选择连接，或切回本机。"))
        self.assertTrue(probe.stale_notice("This chat's API connection changed. Select a connection again."))
        for text in ("", "就绪", "正在等待 API 回复", "The API request timed out.", "已切回本机。"):
            self.assertFalse(probe.stale_notice(text))

    def test_health_queries_do_not_count_as_generation_or_prefill(self):
        # local_counts reports (chat, work); unrelated health calls change neither.
        probe.verify_local((1, 4), (1, 4), 1)
        probe.verify_local((1, 4), (2, 7), 2)
        for calls in ((2, 6), (1, 5), (0, 0)):
            with self.subTest(calls=calls), self.assertRaisesRegex(probe.CheckError, "local"):
                probe.verify_local((1, 4), calls, 1)


class Isolation(unittest.TestCase):
    def test_hook_reports_only_control_ids_and_password_writes_are_fixture_only(self):
        for marker in ("A", "B"):
            self.assertEqual(probe.hook_target("fixture-chat-api-key", "ChatApiKey", marker), "ChatApiKey")
        for action, identifier, value in [("value", "ChatApiKey", None), ("set", "ChatApiKey", "A"),
                                          ("fixture-chat-api-key", "ChatApiKey", "unknown"),
                                          ("fixture-chat-api-key", "Other", "A")]:
            with self.assertRaisesRegex(probe.CheckError, "password"):
                probe.hook_target(action, identifier, value)
        self.assertIsNone(probe.hook_target("contains", "private-message", None))
        self.assertEqual(probe.hook_target("selected", "ChatApiServicePicker", None), "ChatApiServicePicker")

    def test_no_duplicate_or_changed_session_owner(self):
        doc = {"activeId": "left", "sessions": [{"id": "left"}, {"id": "other"}, {"id": "untouched"}]}
        probe.verify_owners(doc, "left", ("left", "other"))
        for invalid in [
            {**doc, "activeId": "other"},
            {**doc, "sessions": [{"id": "left"}, {"id": "left"}, {"id": "untouched"}]},
            {**doc, "sessions": [*doc["sessions"], {"id": "other"}]},
        ]:
            with self.assertRaisesRegex(probe.CheckError, "owner|session_set"):
                probe.verify_owners(invalid, "left", ("left", "other"))

    def test_sidebar_or_clipped_reply_is_not_a_visible_transcript_row(self):
        viewport = dict(x=280, y=110, w=700, h=450)
        for marker in (dict(found=False), dict(found=True, x=10, y=120, w=65, h=22),
                       dict(found=True, x=310, y=40, w=1, h=20)):
            self.assertFalse(probe.in_transcript(marker, viewport))
        self.assertTrue(probe.in_transcript(dict(found=True, x=320, y=365, w=0, h=18), viewport))

    def test_only_exact_reserved_roots_and_payload_directories_are_blocked(self):
        p = PureWindowsPath
        local = p(r"C:\Users\fixture\AppData\Local")
        exe = "QwenLocalChat.WinUI.exe"
        old = p(r"D:\staging\local-chat\release-107") / exe
        new = p(r"D:\staging\Local AI\client") / exe
        out = p(r"D:\staging\Local AI\evidence")
        probe.validate_paths(old, new, out, local)
        probe.validate_candidate_path(new, out, local)
        for bad, reason in [(new.with_name("Other.exe"), "wrong_payload"),
                            (p("relative") / exe, "local_drive"),
                            (p(r"\\server\share\stage") / exe, "local_drive")]:
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(probe.CheckError, reason):
                    probe.validate_candidate_path(bad, out, local)
                with self.assertRaisesRegex(probe.CheckError, reason):
                    probe.validate_paths(bad, new, out, local)
        with self.assertRaisesRegex(probe.CheckError, "payload"):
            probe.validate_paths(old, new, old.parent / "out", local)
        for path in [p(r"D:\Local AI"), local / "Programs/Local AI", local / "Local AI"]:
            with self.assertRaisesRegex(probe.CheckError, "production"):
                probe.validate_paths(old, path / exe, out, local)
            with self.assertRaisesRegex(probe.CheckError, "production"):
                probe.validate_paths(path / exe, new, out, local)
            with self.assertRaisesRegex(probe.CheckError, "production"):
                probe.validate_candidate_path(path / exe, out, local)
            with self.assertRaisesRegex(probe.CheckError, "production"):
                probe.validate_paths(old, new, path / "probe", local)
        with self.assertRaisesRegex(probe.CheckError, "payload"):
            probe.validate_paths(old, new, new.parent / "out", local)
        with self.assertRaisesRegex(probe.CheckError, "same_client"):
            probe.validate_paths(new, new, out, local)


if __name__ == "__main__":
    unittest.main()
