"""Offline layout regressions for the chosen workspace prototype.

These hand-checked rectangles describe the observable wide and narrow layouts;
they deliberately do not reuse landing_continuity's geometry helpers.
"""

from __future__ import annotations

import unittest

import landing_continuity as landing


def rect(x, y, w, h):
    return {"x": x, "y": y, "w": w, "h": h}


def frame(workspace: str, stage: dict, composer: dict, width: int = 1000) -> dict:
    _, _, composer_id, command_id, _ = landing.WORKSPACES[workspace]
    stage_id = "ChatEmptyState" if workspace == "chat" else (
        "VideoPreviewSurface" if workspace == "video" else "HanhuaPrimarySurface")
    bounds = {
        "WorkspaceLayoutHost": rect(0, 0, width, 650),
        "ChapterArtwork": rect(190, 72, 220, 112),
        "ChapterTitle": rect(150, 200, 300, 42),
        composer_id: composer,
        command_id: rect(composer["x"], 580, composer["w"], 56),
        stage_id: stage,
    }
    if workspace == "video":
        bounds["VideoPreviewCaption"] = rect(stage["x"] + 12, stage["y"] + 5, stage["w"] - 24, 30)
        bounds["VideoPreviewTimelineSurface"] = rect(stage["x"] + 24, stage["y"] + stage["h"] - 48, stage["w"] - 48, 32)
        bounds["StartVideoButton"] = rect(composer["x"] + composer["w"] - 116, composer["y"] + composer["h"] - 52, 104, 40)
    if workspace == "hanhua":
        bounds["HanhuaComposerStartButton"] = rect(composer["x"] + composer["w"] - 116, composer["y"] + composer["h"] - 52, 104, 40)
    return {"width": width, "height": 650, "bounds": bounds}


class LandingContinuityLayoutTests(unittest.TestCase):
    def test_wide_video_allows_preview_left_and_settings_right(self):
        actual = frame("video", rect(24, 50, 590, 500), rect(638, 50, 338, 500))
        self.assertEqual([], landing._landing_errors(actual, "video"))

    def test_wide_hanhua_allows_review_left_and_settings_right(self):
        actual = frame("hanhua", rect(24, 50, 590, 500), rect(638, 50, 338, 500))
        self.assertEqual([], landing._landing_errors(actual, "hanhua"))

    def test_previous_centered_video_layout_is_rejected(self):
        old = frame("video", rect(0, 50, 1000, 250), rect(120, 340, 760, 160))
        errors = landing._landing_errors(old, "video")
        self.assertTrue(any("wide workbench is not split" in error for error in errors), errors)

    def test_narrow_hanhua_stacks_without_requiring_centered_columns(self):
        narrow = frame("hanhua", rect(16, 48, 428, 300), rect(16, 366, 428, 170), width=460)
        self.assertEqual([], landing._landing_errors(narrow, "hanhua"))


if __name__ == "__main__":
    unittest.main()
