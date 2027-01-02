"""Language in the main review windows is independent of the translation data."""
import os
import tkinter as tk
import unittest
from unittest.mock import MagicMock, patch

import image_text_window as image
import memory_window as common
import rm_text_window as game


class ReviewLanguages(unittest.TestCase):
    def test_filter_choices_roundtrip_keys_and_external_resets(self):
        # Variable traces also run when the version, proof, or story window jumps
        # back to the parent. A translated value must never become a storage key.
        root = tk.Tcl()
        for language in ("zh", "en"):
            with self.subTest(language=language), patch.dict(os.environ, LOCALAI_REVIEW_LANGUAGE=language):
                for choices, count in ((game.MODE_LABELS, 9), (image.PAGE_FILTERS, 4)):
                    mode = common.ReviewFilter(root, choices)
                    expected = "All" if language == "en" else "全部"
                    self.assertEqual(count, len(set(mode.values)))
                    self.assertEqual(("全部", expected), (mode.get(), mode.display.get()))
                    observed = []
                    mode.display.trace_add("write", lambda *_: observed.append(mode.get()))
                    for key, label in choices:
                        mode.display.set(label if language == "en" else key)
                        self.assertEqual(key, mode.get())
                        mode.set("全部")
                        self.assertEqual(("全部", expected), (mode.get(), mode.display.get()))
                        mode.set(key)
                        self.assertEqual(label if language == "en" else key, mode.display.get())
                    self.assertEqual([v for key, _ in choices for v in [key, "全部", key]], observed)

    def test_pinned_image_keeps_warning_and_preview_explains_external_change(self):
        notice = "自动底稿用字未确认，译文待核"
        error = "译图有外部修改，未覆盖。请保留手改后再处理。"
        for language in ("zh", "en"):
            with self.subTest(language=language), patch.dict(os.environ, LOCALAI_REVIEW_LANGUAGE=language):
                window = MagicMock(busy=False, exports=None, drafts={})
                window.page.get.return_value = "b.png"
                window.tree.get_children.return_value = []
                window.state.pages = {"b.png": {}}
                item = dict(status="needs_review", pinned=True, locked=True, source="はい",
                            translation="好", box_number=1, warnings=[notice], id="a")
                window.groups = {"b.png": [item, dict(item, id="b", warnings=[], status="translated")]}
                image.ImageWindow.switch(window)
                labels = [c.kwargs["values"][-1] for c in window.tree.insert.call_args_list]
                self.assertEqual(labels, [image.review_notice(notice), common.tr("保留现译", "Translation kept")])
                window.results.get_nowait.return_value = error
                image.ImageWindow.poll(window)
                window.status.set.assert_called_once_with(
                    "Output changed externally. Keep your edits before trying again. Nothing was overwritten."
                    if language == "en" else error)
                self.assertIsNone(window.preview)

    def test_status_messages_preserve_unknown_content(self):
        samples = ((common.memory_text, "已翻译", "Translated"),
                   (common.memory_text, "待翻译", "Untranslated"),
                   (common.memory_text, "控制码变化", "Control codes changed"),
                   (image.review_notice, "同形短词", "Same short form"),
                   (image.review_notice, "原图已改变", "Original changed"),
                   (image.review_notice, "多种语境，沿用通用译文待核", "Multiple contexts. Check the default translation."),
                   (common.memory_text, "语境初译未通过检查，已沿用通用译文", "Context draft failed checks. Default translation used."),
                   (image.review_notice, "原图已改变，请重新核对。", "Original changed. Check the page again."),
                   (common.memory_text, "原游戏事件已改变，请先重新提取并核对改译。", "The game event has changed. Extract the text again and check your edits."),
                   (common.memory_text, "旧改译与当前对白的说话人、头像或分支无法核对，未写回。请核对原游戏版本或重新确认该处译文。", "Could not verify the speaker, portrait or branch for an earlier edit. Nothing was written. Check the game version or confirm the translation here again."),
                   (image.review_notice, "自动底稿与出图记录不符，译文待核", "Base image changed. Check translation."),
                   (image.review_notice, "气泡与出图时的位置不符，译文待核", "Box moved since rendering. Check translation."),
                   (image.review_notice, "自动底稿用字未确认，译文待核", "Original lettering unverified. Check translation."),
                   (image.review_notice, "气泡与原记录的位置不符，译文待核", "Recorded position changed. Check translation."),
                   (image.review_notice, "补检待核 12 处", "Extra boxes to check: 12"))
        for language in ("zh", "en"):
            with self.subTest(language=language), patch.dict(os.environ, LOCALAI_REVIEW_LANGUAGE=language):
                for localize, zh, en in samples:
                    with self.subTest(notice=zh):
                        self.assertEqual(en if language == "en" else zh, localize(zh))
                    untouched = "手写备注，保留原文。ミルノア、待って。"
                    self.assertEqual(untouched, localize(untouched))
