"""Replay motion evidence without opening another window."""
import ctypes
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

# A standalone replay must not switch the caller's display context.
_dpi_before_import = ctypes.windll.user32.GetDpiForSystem()
import navigation_motion as motion


def sample(steps, *, enabled=True):
    points = [[i * 40, y, None if y is None else y + 40] for i, y in enumerate(steps)]
    return dict(page="video", enabled=enabled, control="NewSessionButton", settled=True,
                positions=points, intermediate=[ms for ms, y, _ in points if y and y > 385],
                difference=20, frames=[[ms, 0, 20] if y is None else [ms, 20, 0] for ms, y, _ in points])


class StudioReturn(unittest.TestCase):
    def test_send_finishes_during_blocking_native_capture(self):
        # A synchronous PrintWindow straddled the click acknowledgement.
        # Keep the animation after the click, including its adjacent frames.
        for completed in (993, 1055):
            with self.subTest(completed=completed):
                tick = 0
                clock = Mock()
                clock.perf_counter.side_effect = lambda: tick / 1000
                worker = Mock()
                active = False

                def begin():
                    nonlocal active
                    active = True

                def grab():
                    nonlocal tick, active
                    if active and tick == 100:
                        tick = 50 + completed
                        worker.target()
                        active = False
                    else:
                        tick += 50
                    return tick

                def thread(target):
                    worker.target = target
                    worker.start.side_effect = begin
                    worker.is_alive.side_effect = lambda: active
                    return worker

                with patch.object(motion, "time", clock), patch.object(
                    motion, "_region", return_value=nullcontext(grab)
                ), patch.object(motion.threading, "Thread", side_effect=thread):
                    _, images, _ = motion._capture_action(None, None, None, lambda: None, 1.18)
                self.assertGreaterEqual(images[-1][0] - completed, 560)
                self.assertGreaterEqual(len(images), motion.MIN_FRAMES)
                self.assertGreaterEqual(sum(completed + 160 < ms < completed + 430
                                            for ms, _ in images), 3)

    def test_tab_cycle_preserves_early_frames_after_64_captures(self):
        # A fast window yielded 78 frames with its first switch visible only
        # before 247 ms. Keeping a tail silently erased that entire visit.
        clock = Mock()
        tick = 0
        clock.perf_counter.side_effect = lambda: tick / 1000
        def grab():
            nonlocal tick
            tick += 19
            return tick
        thread = Mock()
        thread.is_alive.return_value = False
        with patch.object(motion, "time", clock), patch.object(motion, "_region", return_value=nullcontext(grab)), \
                patch.object(motion.threading, "Thread", return_value=thread):
            def capture(**options):
                return motion._capture_action(None, None, None, lambda: None, 1.48, **options)[1]
            cycle = capture(preserve_start=True)
            self.assertEqual((len(cycle), cycle[0][0], cycle[-1][0]), (78, 19, 1482))
            self.assertEqual(len(capture()), 64)
            self.assertTrue(any(ms < 247 for ms, _ in cycle))
            self.assertFalse(any(ms < 247 for ms, _ in cycle[-64:]))

    def test_offline_replay_keeps_the_suite_display(self):
        self.assertEqual(_dpi_before_import, ctypes.windll.user32.GetDpiForSystem())

    def test_travel_and_disabled_jump(self):
        moving = sample([None, None, 554, 508, 441, 404, 391, 382] + [380] * 8)
        motion.assert_studio_return(moving)
        motion.assert_studio_return(sample([None] * 3 + [380] * 12, enabled=False))

    def test_a_fade_a_frozen_card_and_a_reversal_are_not_a_return(self):
        for points in ([None] * 5, [450] * 5, [510, 480, 440, 490, 432]):
            with self.subTest(points=points), self.assertRaises(AssertionError):
                motion.assert_studio_return(sample(points + [380] * 11))

    def test_old_motion_must_not_survive_disabled_preference(self):
        state = sample([None] * 3 + [380] * 12, enabled=False)
        state["frames"][3] = [120, 11, 9]
        with self.assertRaises(AssertionError):
            motion.assert_studio_return(state)

    def test_unchanged_or_unobserved_disabled_frame_is_not_success(self):
        for value in (0, 20):
            state = sample([None] * 3 + [380] * 12, enabled=False)
            state.update(difference=value, frames=[])
            with self.assertRaises(AssertionError):
                motion.assert_studio_return(state)


if __name__ == "__main__":
    unittest.main()
