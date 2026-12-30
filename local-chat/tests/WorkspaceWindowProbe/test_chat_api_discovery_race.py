"""Offline receipt checks. No desktop, network or credential store."""
from contextlib import redirect_stderr
import io
from pathlib import PureWindowsPath
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import chat_api_discovery_race as race
from chat_api_catalog import CheckError


class RaceReceipt(unittest.TestCase):
    keys = {"A": "fake-a", "B": "fake-b"}

    def begin(self, wire, site, hold, *, method="GET", secret=None):
        profile = race.A if site == "A" else race.B
        wire.arm(site, race.probe.Directory(profile), hold=hold)
        ticket = wire.accept(site)
        key = secret or self.keys[site]
        header = ("Authorization", "Bearer " + key) if site == "A" else ("x-api-key", key)
        wire.verify(ticket, site, "localhost:3999", method, "/v1/models",
                    [("Host", "localhost:3999"), header], self.keys, ())
        return ticket

    def test_race_uses_the_selected_discovery_build(self):
        args = ["--exe", "unused", "--out", "unused"]
        self.assertEqual(race.parse_args(args)[1].candidate_version, "1.0.14.109")
        api = SimpleNamespace(run=SimpleNamespace(get=lambda path: {}), LOCAL_FIRST="draft", OLD_REPLY="reply")
        client = SimpleNamespace(dir=PureWindowsPath(r"D:\fixture"))
        for version in ("1.0.14.109", "1.0.14.110", "1.0.14.111", "1.0.14.113"):
            parsed = race.parse_args(args + ["--candidate-version", version])[1]
            task = race.Journey(api, client, None, {}, {}, None, {}, candidate=parsed.candidate_version)
            task.stage = Mock()
            task.launch = Mock(side_effect=RuntimeError("stop before launch"))
            with self.assertRaisesRegex(RuntimeError, "stop before launch"):
                task.setup(parsed.exe)
            task.launch.assert_called_once_with(parsed.exe, version, draft="draft", answer="reply")
        for version in ("1.0.14.108", "1.0.14.112", "110", "111"):
            with self.subTest(version=version), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                race.parse_args(args + ["--candidate-version", version])

    def test_second_page_race_pins_the_requested_build(self):
        import chat_api_page_race as page

        args = ["--exe", "unused", "--out", "unused"]
        self.assertEqual(page.parse_args(args)[1].candidate_version, "1.0.14.110")
        for version in ("1.0.14.110", "1.0.14.111"):
            parsed = page.parse_args(args + ["--candidate-version", version])[1]
            self.assertEqual(parsed.candidate_version, version)
        for version in ("1.0.14.109", "1.0.14.112", "1.0.15.111", "110", "111"):
            with self.subTest(version=version), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                page.parse_args(args + ["--candidate-version", version])

    def test_late_reply_or_disconnect_after_both_requests(self):
        for cancelled in (True, False):
            wire = race.Wire()
            a = self.begin(wire, "A", True)
            b = self.begin(wire, "B", False)
            wire.finish(b, disconnected=False)
            with self.assertRaises(CheckError):
                wire.check(2)
            with self.assertRaises(CheckError):
                wire.finish(a, disconnected=cancelled)
            a.gate.set()
            wire.finish(a, disconnected=cancelled)
            wire.check(2, holding=False)
            self.assertEqual([r["replied"] for r in wire.snapshot()], [not cancelled, True])
            self.assertIsNone(wire.accept("A"))
            with self.assertRaises(CheckError):
                wire.check(3)

    def test_wrong_key_post_or_unexpected_disconnect_cannot_pass(self):
        for change in (dict(method="POST"), dict(secret=self.keys["B"])):
            with self.assertRaises(CheckError):
                self.begin(race.Wire(), "A", True, **change)
        wire = race.Wire()
        b = self.begin(wire, "B", False)
        with self.assertRaises(CheckError):
            wire.finish(b, disconnected=True)


if __name__ == "__main__":
    unittest.main()
