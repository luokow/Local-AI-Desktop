"""Check the visible elapsed label against a two-tick window, without a desktop."""
import unittest
from unittest.mock import patch

import chat_general


class ElapsedStatus(unittest.TestCase):
    def observe(self, ticks):
        now = [0.0]
        def advance(delay):
            now[0] += delay
        def status():
            return next(value for at, value in reversed(ticks) if at <= now[0])
        with patch.object(chat_general.time, "monotonic", lambda: now[0]), \
                patch.object(chat_general.time, "sleep", advance):
            return chat_general.wait_elapsed_label(status)

    def test_early_floor_to_zero_can_advance_at_second_dispatch(self):
        sample = self.observe([(0, "Generating, 0s elapsed, limit 4096 tokens"),
                               (2.02, "Generating, 2s elapsed, limit 4096 tokens")])
        self.assertTrue(sample["first"].startswith("Generating, 0s"))
        self.assertTrue(sample["current"].startswith("Generating, 2s"))
        self.assertLess(sample["waited"], 2.35)

    def test_returns_on_first_real_tick(self):
        sample = self.observe([(0, "Generating, 0s elapsed"), (0.97, "Generating, 1s elapsed")])
        self.assertLess(sample["waited"], 1.3)

    def test_stuck_wrong_phase_or_impossible_time_is_not_progress(self):
        for bad in ("Generating, 0s elapsed", "Stopped after 1s", "Generating, 65s elapsed",
                    "Generating, 0s elapsed, 1s left"):
            with self.subTest(bad=bad), self.assertRaises(AssertionError):
                self.observe([(0, bad)])
