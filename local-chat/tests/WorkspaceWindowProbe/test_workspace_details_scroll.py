"""Replay real scroll geometry contracts without starting a Windows client."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

import workspace_details as details


def scroll(start, end, middle=None, *, drift=0, stacked=False):
    def sample(stage, y):
        left = 120 - y if stacked else 120
        if stage == "render" and y == middle:
            left += drift
        return dict(stage=stage, scroll=y, leftY=left, rightY=180-y, relativeY=left-(180-y),
                    siblingY=left-(180-y) if stacked else None)
    rows = [sample("before", start), sample("render", start)]
    if middle is not None:
        rows.append(sample("render", middle))
    rows.extend([sample("render", end), sample("after", end)])
    return dict(requested=end, samples=rows)


class PreviewScrollTests(unittest.TestCase):
    def replay(self, traces, *, pinned=True, direction="down"):
        self.client = Mock()
        self.client.req.side_effect = traces
        self.report = dict(errors=[])
        with TemporaryDirectory() as folder:
            details.check_preview_scroll(self.client, Path(folder), self.report, "preview", direction, pinned)
        return self.report["preview"]

    def test_native_rendered_progress_needs_no_extra_gesture(self):
        row = self.replay([scroll(0, 500, 242)])
        self.assertEqual(1, self.client.req.call_count)
        self.assertEqual((1, 0), (row["nativeInterior"], row["peak"]))

    def test_missing_native_middle_needs_distinct_rendered_stop_and_restoration(self):
        for start, end, direction, stacked in [(0, 500, "down", False), (500, 0, "up", True)]:
            with self.subTest(direction=direction):
                legs = [scroll(a, b, stacked=stacked) for a, b in [(start, end), (end, 60), (60, end)]]
                row = self.replay(legs, pinned=not stacked, direction=direction)
                self.assertEqual(0, row["nativeInterior"])
                self.assertGreater(row["controlledInterior"], 0)
                self.assertEqual(0, row["peak"])
                self.assertEqual([direction, "short", direction],
                                 [c.args[1] for c in self.client.req.call_args_list])

    def test_stacked_measurement_does_not_mix_two_root_scroll_positions(self):
        # During a compositor scroll the root-space transform can advance by one
        # step between two reads although these grid siblings stay together.
        state = scroll(500, 0, 100, stacked=True)
        state["samples"][2]["relativeY"] -= 1.2527313232421875
        result = self.replay([state], pinned=False, direction="up")
        self.assertEqual(0, result["peak"])

    def test_stacked_measurement_rejects_one_frame_of_real_drift_or_missing_parent(self):
        for delta in (1.25, -1.25, None, float("nan")):
            state = scroll(500, 0, 100, stacked=True)
            mid = state["samples"][2]
            mid["siblingY"] = None if delta is None else mid["siblingY"] + delta
            with self.subTest(delta=delta), self.assertRaises(AssertionError):
                self.replay([state], pinned=False, direction="up")
        self.assertEqual(1, self.replay([scroll(500, 0, 100, stacked=True, drift=1)],
                                        pinned=False, direction="up")["peak"])

    def test_never_hide_missing_frames_drift_or_unrestored_position(self):
        gap = scroll(0, 500)
        no_render = scroll(500, 60)
        no_render["samples"] = [s for s in no_render["samples"] if s["stage"] != "render"]
        for legs in ([scroll(0, 20)], [scroll(0, 500, 180, drift=5)],
                     [gap, no_render, scroll(60, 500)], [gap, scroll(500, 500), scroll(500, 500)],
                     [gap, scroll(500, 60, 240, drift=4), scroll(60, 500)],
                     [gap, scroll(500, 60), scroll(60, 450)]):
            with self.subTest(legs=legs), self.assertRaises(AssertionError):
                self.replay(legs)
            self.assertTrue(self.report["scrollEvidence"]["preview"])
            self.assertTrue(self.report["errors"])


if __name__ == "__main__":
    unittest.main()
