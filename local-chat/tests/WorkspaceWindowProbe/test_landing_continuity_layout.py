"""Offline layout regressions for the chosen workspace prototype.

These hand-checked rectangles describe the observable wide and narrow layouts;
they deliberately do not reuse landing_continuity's geometry helpers.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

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


class UpgradeHistoryEvidenceTests(unittest.TestCase):
    def test_failed_selection_keeps_attempt_and_previous_result(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import Mock, patch, call

        run, operations, client = Mock(), Mock(), Mock()
        run.Client.return_value = client
        selected = iter(("video-empty", "video-empty", "video-empty", "old-en"))

        def reply(action, *_):
            if action == "selected":
                return {"id": next(selected)}
            if action == "rects":
                return {"bounds": {}}
            raise RuntimeError("inspection unavailable")

        client.req.side_effect = reply
        client.select.side_effect = [None, RuntimeError("ShowAt failed")]
        with (TemporaryDirectory() as temp,
              patch.object(landing, "_save", return_value={"bounds": {}}),
              patch.object(landing, "_landing_errors", return_value=[]),
              patch.object(landing, "_cross_page_errors", return_value=[])):
            receipt = landing.check(run, operations, Path("fixture.exe"), Path(temp) / "landing", None)
        self.assertEqual("FAIL", receipt["status"])
        self.assertIn("ShowAt failed", receipt["traceback"])
        self.assertEqual([call("VideoSessionPicker", s) for s in ("old-en", "old-busy")],
                         client.select.call_args_list)
        self.assertEqual(["video-empty", "old-en"], receipt["upgrade"]["selected"])
        self.assertEqual("old-busy", receipt["upgrade"]["pending"])
        client.stop.assert_called_once()


class DraftNewTests(unittest.TestCase):
    def video_draft(self, *, delayed=True, missing=False, obscured=False, move=0, sticky=False, stale=False,
                    button_left=708):
        from unittest.mock import Mock, patch

        client = Mock()
        card = rect(100, 330, 720, 146)
        original = {"StudioHomePrompt": rect(116, 340, 650, 70),
                    "ExpandHomeVideoPrompt": rect(772, 340, 32, 32),
                    "BeginVideoStudio": rect(700, 425, 100, 36), "StudioHomeCard": card}
        new = {"NewSessionButton": rect(button_left, 110, 112, 36)}
        empty = {"bounds": original, "scale": 1}
        selected = iter(("old", "fresh"))
        draft = False
        reads = 0

        def enter(_, text):
            nonlocal draft
            draft = bool(text)

        def reply(action, key="", *_):
            nonlocal reads
            if action == "selected":
                return {"id": next(selected)}
            if action == "new-command":
                return dict(present=True, IsEnabled=True, name="New", hasDraft=draft and not stale)
            if action == "rects":
                if not draft:
                    return {"bounds": {**original, **new}, "scale": 1} if sticky else empty
                reads += 1
                measured = not missing and (not delayed or reads > 1)
                bounds = {**original, **(new if measured else {})}
                if reads == 1:
                    bounds["StudioHomeCard"] = dict(card, y=card["y"] + move)
                return {"bounds": bounds, "scale": 1}
            if action == "hit-test-point":
                return {"ownsFirst": not (key == "NewSessionButton" and obscured), "hits": []}
            raise AssertionError(action)

        client.req.side_effect = reply
        client.set_value.side_effect = enter
        client.hit.return_value = 1
        with (patch.object(landing, "_save", return_value=empty),
              patch.object(landing, "_landing_errors", return_value=[])):
            result = landing._new_landing(None, client, Path("."), "top-wide", "video", False)
        self.assertEqual(2, client.set_value.call_count)
        return result

    def test_button_measured_after_text_changed_still_requires_a_real_hit(self):
        for delayed in (True, False):
            with self.subTest(delayed=delayed):
                row = self.video_draft(delayed=delayed)
                self.assertFalse(row["errors"])
                self.assertEqual(2 if delayed else 1, len(row["draftMeasurements"]))
                self.assertEqual([False], row["clearedNewVisibility"])
                hit, = row["pointerTargets"]["top-wide-video-draft"]
                self.assertEqual(("NewSessionButton", 764, 128, 1, True),
                                 tuple(hit[k] for k in ("target", "x", "y", "native", "ownsFirst")))

    def test_clickable_but_left_aligned_new_button_is_not_a_pass(self):
        row = self.video_draft(button_left=100)
        self.assertTrue(row["pointerTargets"]["top-wide-video-draft"][0]["ownsFirst"])
        self.assertIn("right edge", " ".join(row["errors"]))
        self.assertFalse(self.video_draft(button_left=707.5)["errors"])

    def test_waiting_for_layout_keeps_first_movement_and_real_failures(self):
        for case, message in ((dict(missing=True), "missing pointer target"),
                              (dict(sticky=True), "after clearing"),
                              (dict(stale=True), "draft has no visible"),
                              (dict(obscured=True), "missed at"), (dict(move=5), "moved while entering")):
            with self.subTest(case=case):
                self.assertIn(message, " ".join(self.video_draft(**case)["errors"]))


class OriginalDesignTests(unittest.TestCase):
    def test_single_image_on_home_uses_card_or_menu_once(self):
        base = {"StudioHomeCard", "StudioHomeNew", "StudioHomeHistory"}
        card = {"StarterModule_hanhua-single-image"}
        menu = {"StudioSingleImage"}
        routes = design.action_route_errors
        self.assertEqual([], routes("hanhua", base | card, set()))
        self.assertEqual([], routes("hanhua", base, menu))
        self.assertTrue(routes("hanhua", base, set()))
        self.assertTrue(routes("hanhua", base | card, menu))

    def test_role_fonts_and_explicit_legacy_customization(self):
        for role, size, line in [('question',17,30.6),('reply',19,37.05)]:
            self.assertTrue(design.type_errors(14,24,role=role))
            self.assertEqual([],design.type_errors(size,line,role=role))
            self.assertEqual([],design.type_errors(14,24,role=role,custom=(14,24)))
        self.assertTrue(design.type_errors(17,33.2,role="reply"))
        self.assertEqual([],design.type_errors(15,29.25,role='reply',compact=True))

    def test_studio_titles_use_the_rendered_role_and_follow_ui_size(self):
        def measured(size, baseline=199, weight=600):
            return dict(baseline=baseline, typography=dict(size=size, weight=weight, family="Microsoft YaHei UI"))
        # The former preview title declared 17 but the status style rendered it at 13.
        self.assertTrue(design.studio_title_errors(measured(13), measured(18)))
        self.assertTrue(design.studio_title_errors(measured(13), measured(13)))
        self.assertTrue(design.studio_title_errors(measured(18), measured(18, 212)))
        self.assertTrue(design.studio_title_errors(measured(18, weight=400), measured(18)))
        self.assertFalse(design.studio_title_errors(measured(18), measured(18, 200)))
        self.assertFalse(design.studio_title_errors(measured(28.29), measured(28.29), ui_size=22))

    def test_theme_disclosure_follows_gallery_center(self):
        gallery = rect(638, 208, 899, 138)
        self.assertTrue(design.disclosure_errors(gallery, rect(638, 353, 135, 48)))
        self.assertTrue(design.disclosure_errors(gallery, rect(1022, 333, 131, 36)))
        self.assertFalse(design.disclosure_errors(gallery, rect(1022, 353, 131, 36)))
        self.assertFalse(design.disclosure_errors(rect(10, 10, 280, 290), rect(72, 308, 156, 36)))

    def test_ratio_is_measured_instead_of_assuming_button_state(self):
        self.assertTrue(design.aspect_errors(rect(0,0,544.67,408.67),864/480))
        self.assertTrue(design.aspect_errors(rect(0,0,520,292),9/16))
        self.assertEqual([],design.aspect_errors(rect(0,0,197.3,354.7),352/640))

    def test_consistent_home_and_real_editor_have_different_requirements(self):
        start = {k:{"bounds":{"WorkspaceLayoutHost":rect(0,0,1000,650),
                       "ChapterArtwork":rect(410,60,180,115),"ChapterTitle":rect(340,200,320,60),
                       design.CARDS[k]:rect(135,300,730,146),design.ACTIONS[k]:rect(640,375,185,40)}}
                 for k in design.CARDS}
        start["chat"]["bounds"]["MessageInput"] = rect(152,313,696,74)
        start["image"]["bounds"]["ImagePrompt"] = rect(152,313,696,74)
        for page in start:
            self.assertFalse(design.home_errors(start[page],page))
        self.assertFalse(design.compare_homes(start))
        # Identical outer cards used to pass with a short, centred image prompt.
        start["image"]["bounds"]["ImagePrompt"] = rect(152,329,696,42)
        self.assertTrue(design.compare_homes(start))
        start["image"]["bounds"]["ImagePrompt"] = rect(152,314,696,73)
        self.assertFalse(design.compare_homes(start))
        start["video"]["bounds"]["StudioHomeCard"]["y"]+=12
        self.assertTrue(design.compare_homes(start))
        start["hanhua"]["bounds"]["HanhuaPrimarySurface"]=rect(0,0,200,200)
        self.assertTrue(design.home_errors(start["hanhua"],"hanhua"))

    def test_wide_short_window_keeps_title_gap_when_art_is_fitted(self):
        for page, card in design.CARDS.items():
            intro = {"chat":"ChatEmptyState", "image":"ImageIntroduction"}.get(page, "StudioIntroduction")
            bounds = {"WorkspaceLayoutHost":rect(0,93,1440,623), intro:rect(300,105,840,239),
                      "ChapterArtwork":rect(572,111,296,148),"ChapterTitle":rect(548,267,344,55),
                      card:rect(300,366,840,146), design.ACTIONS[page]:rect(976,437,118,40)}
            self.assertFalse(design.home_errors({"bounds":bounds},page))
            bounds["ChapterTitle"]["y"] += 14
            self.assertTrue(design.home_errors({"bounds":bounds},page))

    def test_shared_recents_and_independent_image_shortcut(self):
        bounds = {"WorkspaceLayoutHost":rect(0,0,1440,840),
                  "ChapterArtwork":rect(600,70,240,150),"ChapterTitle":rect(540,230,360,55),
                  "ImageComposerSurface":rect(300,329,840,146),"ImageSubmit":rect(970,400,140,42)}
        def errors(**extra): return design.home_errors({"bounds":{**bounds, **extra}}, "image")
        # Original split: the left card hid the second entry on a wide window.
        self.assertTrue(errors(ImageInspiration=rect(300,560,507.33,120), RecentChatStrip=rect(829.33,560,310.67,120)))
        self.assertFalse(errors(ImageInspiration=rect(300,560,840,120)))
        bounds.update(RecentChatStrip=rect(300,560,840,120), BrowseRecentChats=rect(1040,560,100,32),
                      ImageContinueShortcut=rect(900,560,132,32), ResumeRecentChat=rect(300,600,408,60),
                      SecondRecentChat=rect(732,600,408,60))
        self.assertFalse(errors())
        self.assertTrue(errors(ImageInspiration=rect(300,550,200,110)))
        self.assertTrue(errors(RecentChatStrip=rect(300,560,310,120)))
        self.assertTrue(errors(SecondRecentChat=rect(700,600,410,60)))
        self.assertTrue(errors(SecondRecentChat=rect(732,604,404,60)))
        self.assertTrue(errors(SecondRecentChat=rect(732,600,408,80)))
        self.assertFalse(errors(ImageContinueLabel=rect(932,563,90,22)))
        self.assertTrue(errors(ImageContinueLabel=rect(932,563,115,22)))
        for width, clipped in ((70, True), (104, True), (118, False)):
            row = dict(WorkspaceContinueShortcut=rect(148,450,width,32),
                       WorkspaceContinueLabel=rect(156,452,95,26))
            self.assertEqual(bool(design.continuation_label_errors(row)), clipped)
        self.assertTrue(errors(ImageContinueShortcut=rect(933,560,132,32)))
        self.assertTrue(errors(ImageContinueShortcut=rect(900,573,132,32)))
        self.assertTrue(errors(ImageContinueShortcut=rect(240,560,132,32)))
        for page in design.CARDS:
            compact={"WorkspaceLayoutHost":rect(0,0,470,810), design.CARDS[page]:rect(25,260,420,130),
                     design.ACTIONS[page]:rect(315,325,100,40),
                     "RecentChatStrip":rect(25,465,420,110),"ResumeRecentChat":rect(25,510,420,60)}
            self.assertFalse(design.home_errors({"bounds":compact},page))
            compact["RecentChatStrip"]["w"] -= 6
            self.assertTrue(design.home_errors({"bounds":compact},page))

    def test_enlarged_studio_header_needs_room_for_both_actions(self):
        b = {"StudioDescriptionLabel":rect(699,315,112,26),
             "StudioInsertTemplate":rect(767,311,197,32), "StudioExpandPrompt":rect(968,311,32,32)}
        self.assertTrue(design.work_errors("video", b))
        b["StudioInsertTemplate"] = rect(829,311,135,32)
        self.assertFalse(design.work_errors("video", b))

    def test_compact_translation_must_show_the_first_sample_inside_its_parent(self):
        b = {"HanhuaPrimarySurface":rect(18,220,485,26), "HanhuaComposerSurface":rect(18,258,485,451),
             "HanhuaGameSegment":rect(35,343,223,41), "HanhuaLocalSegment":rect(35,527,223,41),
             "HanhuaGlossaryQuickButton":rect(31,603,459,43), "HanhuaPickFolderSurface":rect(31,431,459,52),
             "SourceSampleRow0":rect(99,355,141,30)}
        frame = {"width":521, "height":732, "bounds":b}
        self.assertTrue(design.compact_work_errors(frame, "hanhua"))
        b.update(HanhuaPrimarySurface=rect(18,220,485,178), HanhuaComposerSurface=rect(18,410,485,299),
                 HanhuaGameSegment=rect(35,420,223,41), HanhuaPickFolderSurface=rect(31,470,459,52))
        self.assertFalse(design.compact_work_errors(frame, "hanhua"))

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
        video["bounds"]["VideoStudioCompositionHost"] = rect(38,280,392,13)
        self.assertTrue(design.compact_work_errors(video,"video"))
        video["bounds"]["VideoStudioCompositionHost"] = rect(38,240,392,126)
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
        s["AppearanceOptionsPanel"]=rect(300,100,600,560)
        for key in ("AppearancePreviewComposer","AppearancePreviewSend","PreviewQuestion","AppearancePreviewReply"):
            s[key]=rect(32,160,180,35)
        self.assertFalse(design.work_errors("settings",s))
        s["AppearanceSettingsSectionItem"]=rect(302,115,84,24)
        self.assertTrue(design.work_errors("settings",s))

    def test_measured_card_width_and_message_column(self):
        v={"WorkspaceLayoutHost":rect(0,0,1440,910), "VideoPreviewSurface":rect(0,0,1034,818),
           "VideoComposerSurface":rect(1054,0,386,818),"StudioArtwork":rect(330,190,346,173)}
        self.assertFalse(design.work_errors("video",v))
        v["VideoComposerSurface"]["w"]-=20
        self.assertTrue(design.work_errors("video",v))
        v["VideoComposerSurface"]["w"]+=20
        v["StudioArtwork"]=rect(32,52,892,446)
        self.assertTrue(design.work_errors("video",v))
        chat={"WorkspaceSessionBar":rect(0,0,1440,50),"ChatComposerSurface":rect(200,580,1040,180),
              "SessionPicker":rect(200,4,295,40), "DeleteSessionButton":rect(505,4,40,40),
              "OpenClipsButton":rect(552,4,80,40), "NewSessionButton":rect(1128,4,112,40),
              "WorkspaceModelFooter":rect(200,764,1040,32), "WorkspaceModelsHost":rect(200,764,1040,32),
              "ComposerModelButton":rect(216,764,230,32), "TextModelSummaryText":rect(232,770,150,20),
              "ChatTaskStatusSurface":rect(200,50,1040,35),"ChatWorkspaceStatus":rect(200,56,800,22)}
        self.assertTrue(design.work_errors("chat",chat))
        chat["WorkspaceSessionBar"]=rect(200,0,1040,50)
        self.assertFalse(design.work_errors("chat",chat))
        for defect in (dict(ChatTaskStatusSurface=rect(0,50,1440,35)),
                       dict(ChatWorkspaceStatus=rect(204,56,800,22)),
                       dict(DeleteSessionButton=rect(535,4,40,40)),
                       dict(WorkspaceModelFooter=rect(0,764,1440,32)),
                       # .75's persistent lifecycle line must be rejected even
                       # when its geometry itself looks otherwise reasonable.
                       dict(QwenStatusText=rect(492,770,190,20)),
                       dict(ComposerModelName=rect(232,774,150,20)),
                       dict(ChatHomeModelStatus=rect(200,764,180,20))):
            self.assertTrue(design.work_errors("chat", chat | defect), defect)
        # Wide chat uses the exact same block in its input-card tool row;
        # compact chat moves it to the aligned footer above.
        wide = chat.copy()
        for key in ("WorkspaceModelFooter",):
            del wide[key]
        wide.update({"WorkspaceModelsHost":rect(216,724,980,32),
                     "ComposerModelButton":rect(216,724,230,32),
                     "TextModelSummaryText":rect(232,730,150,20)})
        self.assertFalse(design.work_errors("chat", wide))
        self.assertTrue(design.work_errors("chat", wide | {"WorkspaceModelsHost":rect(200,4,1040,40)}))

    def test_video_and_hanhua_keep_one_footer_model_block(self):
        for page, picker, remove, model in (
                ("video", "VideoSessionPicker", "VideoSessionMenuButton", "VideoModelSummaryText"),
                ("hanhua", "HanhuaSessionPicker", "DeleteHanhuaSessionButton", "TextModelSummaryText")):
            bounds = {"WorkspaceSessionBar":rect(200,0,1040,50), picker:rect(200,4,295,40),
                      remove:rect(505,4,40,40), "NewSessionButton":rect(1128,4,112,40),
                      "WorkspaceModelFooter":rect(200,764,1040,32), "WorkspaceModelsHost":rect(200,764,1040,32),
                      "ComposerModelButton":rect(216,764,230,32), model:rect(232,770,180,20)}
            self.assertFalse(design.session_header_errors(page, bounds), page)
            self.assertTrue(design.session_header_errors(page, bounds | {model:rect(440,774,180,20)}), page)
            old_status = "VideoModelStatusText" if page == "video" else "QwenStatusText"
            self.assertTrue(design.session_header_errors(page, bounds | {old_status:rect(492,770,190,20)}), page)
            obsolete_power = "StartVideoModelPageButton" if page == "video" else "StartTextModelPageButton"
            self.assertTrue(design.session_header_errors(page, bounds | {obsolete_power:rect(452,764,32,32)}), page)


class LandingContinuityLayoutTests(unittest.TestCase):
    def test_navigation_reaches_every_landing_probe(self):
        tests = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(tests))
        try:
            import verify_ui_surface_inventory as inventory
        finally:
            sys.path.pop(0)

        source = tests.parent / "src" / "QwenLocalChat.WinUI"
        entries = inventory.discover_workspace_navigation(source)
        self.assertCountEqual([row["item"] for row in entries],
                              [probe[0] for probe in landing.WORKSPACES.values()])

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
