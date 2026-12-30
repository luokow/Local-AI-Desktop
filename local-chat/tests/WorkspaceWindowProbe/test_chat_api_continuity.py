"""Offline checks of the continuity probe. No desktop, transport, app or key store."""

from contextlib import redirect_stderr
import io
import unittest

import chat_api_continuity as continuity
from chat_api_catalog import CheckError


class ContinuityTests(unittest.TestCase):
    def test_baselines_and_reference_flags_are_separate(self):
        def parse(*args):
            return continuity.parse_args(["--exe", "fixture", "--out", "receipt", *args])[1]

        for args, seed, target in (
            (["--reference-109"], "1.0.14.109", "1.0.14.109"),
            (["--reference-110", "--case", "catalog"], "1.0.14.110", "1.0.14.110"),
            (["--baseline-exe", "prev"], "1.0.14.109", "1.0.14.110"),
            (["--baseline-exe", "prev", "--candidate-version", "1.0.14.111"], "1.0.14.110", "1.0.14.111"),
        ):
            parsed = parse(*args)
            self.assertEqual((parsed.seed, parsed.version), (seed, target))
            self.assertEqual(parsed.reference_109 or parsed.reference_110, seed == target)
        for args in (["--reference-109", "--reference-110"],
                     ["--reference-110", "--baseline-exe", "prev"],
                     ["--reference-110", "--candidate-version", "1.0.14.111"],
                     ["--baseline-exe", "prev", "--candidate-version", "1.0.14.112"]):
            with self.subTest(args=args), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parse(*args)

    def test_replacement_and_connection_are_distinct(self):
        warning = "保存会替换当前模型。如需保留原模型，请放弃更改后点「添加模型」。"
        directory = "已连接，取得 3 个模型。列表不代表调用权限，可单独测试模型。"
        for hint, feedback in ((warning, directory),
                               ("Saving replaces the current model. Discard changes and choose Add model.",
                                "Connected. Received 3 models. Listing does not verify access.")):
            continuity.check_hint(continuity.replacement_state(hint, feedback), True, "edited")
        # The previous build only showed the warning immediately after the choice.
        legacy = continuity.replacement_state("", "已填入模型 ID。" + warning)
        continuity.check_hint(legacy, True, "selected", check_directory=False)
        with self.assertRaisesRegex(CheckError, "missing_directory_feedback"):
            continuity.check_hint(legacy, True, "selected")
        normal = continuity.replacement_state("", directory)
        continuity.check_hint(normal, False, "reverted")
        for step in ("temperature", "limit", "cancelled"):
            with self.subTest(step=step), self.assertRaisesRegex(CheckError, "missing_replacement_guidance_" + step):
                continuity.check_hint(normal, True, step)
        for hint in (warning, "保存会替换当前模型。"):
            with self.assertRaisesRegex(CheckError, "unexpected_replacement_guidance"):
                continuity.check_hint(continuity.replacement_state(hint, directory), False, "adding")
        with self.assertRaisesRegex(CheckError, "missing_directory_feedback"):
            continuity.check_hint(continuity.replacement_state(warning, "已连接，取得 13 个模型。"), True, "limit")

    def wire(self, *stages):
        wire = continuity.Wire()
        for stage in stages:
            wire.arm(stage, continuity.probe.Directory(continuity.A))
            for path in ("/v1/models", "/v1/models?after=catalog%2Fother%2B1"):
                ticket = wire.accept("A")
                wire.record(ticket, "GET", path)
                wire.responded(ticket)
        return wire

    def test_sibling_refetch_allowed_only_as_an_observation(self):
        report = dict(reference109=False, reference110=False, targetVersion="1.0.14.111",
                      cases=["catalog"], observations={"sibling": {"directory": True}})
        continuity.verify_wire(self.wire("catalog", "sibling"), report)
        self.assertEqual((report["getCount"], report["postCount"]), (4, 0))
        extra = self.wire("catalog", "sibling", "reference-sibling-refetch")
        with self.assertRaisesRegex(CheckError, "wrong_count"):
            continuity.verify_wire(extra, report)
        ref = dict(report, reference110=True, targetVersion="1.0.14.110",
                   observations={"sibling": {"directory": False}})
        continuity.verify_wire(extra, ref)
        self.assertEqual((ref["getCount"], ref["postCount"]), (6, 0))
        with self.assertRaisesRegex(CheckError, "wrong_count"):
            continuity.verify_wire(self.wire("catalog", "sibling"), ref)
        # Same count, but misleading attribution/order or a trial instead of page two.
        for key, value in (("stage", "catalog-next"), ("site", "B"), ("page", 1),
                           ("method", "POST"), ("trial", True), ("messages", 1)):
            with self.subTest(key=key), self.assertRaisesRegex(CheckError, "wrong_requests"):
                wire = self.wire("catalog", "sibling")
                wire.rows[-1][key] = value
                continuity.verify_wire(wire, report)


if __name__ == "__main__":
    unittest.main()
