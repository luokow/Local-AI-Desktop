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


import design_parity as design


class OriginalDesignTests(unittest.TestCase):
    def test_role_fonts_and_explicit_legacy_customization(self):
        for role, size, line in [('question',17,30.6),('reply',19,37.05)]:
            self.assertTrue(design.type_errors(14,24,role=role))
            self.assertEqual([],design.type_errors(size,line,role=role))
            self.assertEqual([],design.type_errors(14,24,role=role,custom=(14,24)))
        self.assertTrue(design.type_errors(17,33.2,role="reply"))
        self.assertEqual([],design.type_errors(15,29.25,role='reply',compact=True))

    def test_ratio_is_measured_instead_of_assuming_button_state(self):
        self.assertTrue(design.aspect_errors(rect(0,0,544.67,408.67),864/480))
        self.assertTrue(design.aspect_errors(rect(0,0,520,292),9/16))
        self.assertEqual([],design.aspect_errors(rect(0,0,197.3,354.7),352/640))

    def test_consistent_home_and_real_editor_have_different_requirements(self):
        start = {k:{"bounds":{"WorkspaceLayoutHost":rect(0,0,1000,650),
                       "ChapterArtwork":rect(410,60,180,115),"ChapterTitle":rect(340,200,320,60),
                       design.CARDS[k]:rect(135,300,730,146),design.ACTIONS[k]:rect(640,375,185,40)}}
                 for k in design.CARDS}
        for page in start:
            self.assertFalse(design.home_errors(start[page],page))
        self.assertFalse(design.compare_homes(start))
        start["video"]["bounds"]["StudioHomeCard"]["y"]+=12
        self.assertTrue(design.compare_homes(start))
        start["hanhua"]["bounds"]["HanhuaPrimarySurface"]=rect(0,0,200,200)
        self.assertTrue(design.home_errors(start["hanhua"],"hanhua"))

    def test_compact_work_is_not_the_old_landing_form(self):
        video = {"width":521,"height":732,"bounds":{
            "VideoPreviewSurface":rect(18,198,485,230), "VideoComposerSurface":rect(18,452,485,107),
            "StartVideoButton":rect(390,505,96,40)}}
        self.assertEqual(6,len(design.compact_work_errors(video,"video")))
        video["bounds"].update(VideoPreviewCaption=rect(28,202,406,36),VideoPreviewMetric=rect(303,207,120,18),
            VideoCompositionFrame=rect(130,248,200,112),
            VideoPreviewTimeline=rect(38,367,392,30),VideoStudioDuration15=rect(271,505,75,38),
            VideoStudioPortrait=rect(271,459,75,38))
        self.assertFalse(design.compact_work_errors(video,"video"))
        video["bounds"]["VideoCompositionFrame"]["h"]=166
        self.assertTrue(design.compact_work_errors(video,"video"))

    def test_reordered_caption_and_settings_tabs(self):
        h = {"HanhuaGameSegment":rect(80,180,130,30),"HanhuaPickFolderSurface":rect(80,266,300,70),
             "HanhuaFolderCaption":rect(80,133,80,20)}
        self.assertTrue(design.work_errors("hanhua",h))
        h["HanhuaFolderCaption"]["y"]=225
        self.assertFalse(design.work_errors("hanhua",h))
        s = {"CurrentAppearancePreview":rect(20,100,260,520),
             "AppearanceSettingsSectionItem":rect(105,64,72,24)}
        self.assertTrue(design.work_errors("settings",s))
        s["AppearanceSettingsSectionItem"]=rect(302,115,84,24)
        self.assertFalse(design.work_errors("settings",s))


class LandingContinuityLayoutTests(unittest.TestCase):
    def test_wide_video_allows_preview_left_and_settings_right(self):
        actual = frame("video", rect(24, 50, 590, 500), rect(638, 50, 338, 500))
        self.assertEqual([], landing._work_errors(actual, "video"))

    def test_wide_hanhua_allows_review_left_and_settings_right(self):
        actual = frame("hanhua", rect(24, 50, 590, 500), rect(638, 50, 338, 500))
        self.assertEqual([], landing._work_errors(actual, "hanhua"))

    def test_previous_centered_video_layout_is_rejected(self):
        old = frame("video", rect(0, 50, 1000, 250), rect(120, 340, 760, 160))
        errors = landing._work_errors(old, "video")
        self.assertTrue(any("wide workbench is not split" in error for error in errors), errors)

    def test_narrow_hanhua_stacks_without_requiring_centered_columns(self):
        narrow = frame("hanhua", rect(16, 48, 428, 300), rect(16, 366, 428, 170), width=460)
        self.assertEqual([], landing._work_errors(narrow, "hanhua"))


if __name__ == "__main__":
    unittest.main()
