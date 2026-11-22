import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import one_click_unity
import unity_auto_play
import unity_native_prepare as prepared
import unity_xuat


class NativePreparationTests(unittest.TestCase):
    def test_bracketed_choice_is_translated_without_sending_its_delimiters(self):
        def translate(batch):
            self.assertEqual(batch, ["Plot"])
            return ["剧情"]
        self.assertEqual(one_click_unity.translate_english_display_segments(
            "[Plot]", translate, safe=prepared.english_translation), "[剧情]")

    def test_visible_help_with_a_url_is_distinct_from_a_url_or_a_resource_path(self):
        self.assertTrue(prepared.english_prose("Read the credits here:\nhttps://example.org/about"))
        self.assertTrue(prepared.english_prose("HELP"))
        self.assertFalse(prepared.english_prose("https://example.org/about"))
        self.assertFalse(prepared.english_prose("Assets/Fonts/Default"))
        self.assertFalse(prepared.english_translation("Read https://example.org/help here.",
                                                     "请在 https://example.org/old 阅读。"))

    def test_fungus_directives_line_endings_and_placeholders_survive_translation(self):
        source = "\r\n{b} Wait! {/b}{w=0.5}\nMeet {player} here.\n"
        mapping = {"Wait!": "等等！", "Meet": "来见", "here.": "就在这里。"}
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            one_click_unity, "_translate_once", side_effect=lambda batch, *a, **kw: [mapping[s] for s in batch]
        ):
            root = Path(tmp)
            self.assertEqual(one_click_unity.fill_english_sources(root, [source], prepared.ENGLISH_DICTIONARY), 1)
            saved = unity_xuat.parse_xuat(unity_xuat.text_dir(root) / prepared.ENGLISH_DICTIONARY)
            self.assertEqual(saved[source], "\r\n{b} 等等！ {/b}{w=0.5}\n来见 {player} 就在这里。\n")
            self.assertFalse(prepared.english_translation(source, saved[source].replace("{w=0.5}", "{w=1}")))

    def test_live_english_is_retained_after_model_failure_and_reused_after_success(self):
        source = "Really?"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "BepInEx/config/AutoTranslatorConfig.ini"
            config.parent.mkdir(parents=True)
            config.write_text("[General]\nFromLanguage=en\n", encoding="utf-8")
            endpoint = unity_auto_play.RuntimeEndpoint(root, lambda _: [])
            self.addCleanup(endpoint.server.server_close)
            with patch.object(one_click_unity, "fill_english_sources", side_effect=RuntimeError("offline")):
                self.assertEqual(endpoint.translate_text(source), source)
            path = unity_xuat.text_dir(root) / prepared.ENGLISH_DICTIONARY
            self.assertEqual(unity_xuat.parse_xuat(path)[source], source)
            with patch.object(one_click_unity, "_translate_once", return_value=["真的？"]) as model:
                self.assertEqual(endpoint.translate_text(source), "真的？")
                self.assertEqual(endpoint.translate_text(source), "真的？")
                self.assertEqual(model.call_count, 1)
