import unittest
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import position_translation
import rm_choice_review as choices


class AdjacentChoiceTermTests(unittest.TestCase):
    def _row(self, source, translation, *, kind, before=(), index=0, **state):
        location = {"file": "Map003.json", "kind": kind, "owner": "event:2:page:0", "index": index}
        return {"source": source, "translation": translation, "kind": kind,
                "before": list(before), "location": location, **state}

    def test_echoed_body_term_repairs_only_the_adjacent_choice_location(self):
        body = self._row("今年は収穫祭を開こう。", "今年办个「收获祭」吧。", kind="message", index=11)
        choice = self._row("収穫祭？", "丰收祭？", kind="choice", before=[body["source"]], index=12)
        result = choices.term_consistency_suggestions([body, choice])

        self.assertEqual(result, {
            position_translation.game_key(choice["source"], choice["location"]): "收获祭？"
        })

    def test_actual_event_question_uses_independent_same_work_evidence(self):
        source = "\\c[2]【\\N[1]】\\c[0]\n\\msgev[2]ね、お父さん。今ぐらい立派な牧場なら\n久しぶりに収穫祭ができるでしょっ？"
        body = self._row(source, "\\c[2]【\\N[1]】\\c[0]\n\\msgev[2]呐，爸爸。现在这么大的牧场\n久违地办个收获祭怎么样？", kind="message", index=16)
        choice = self._row("収穫祭？", "丰收祭？", kind="choice", before=[source], index=17)

        evidence = [self._row("10:収穫祭", "10：丰收节", kind="message", index=19),
                    self._row("収穫祭を開催する。", "举办丰收节。", kind="message", index=20)]
        result = choices.term_consistency_suggestions([body, choice, *evidence])

        self.assertEqual(result, {position_translation.game_key(choice["source"], choice["location"]): "收获祭？"})

    def test_does_not_auto_repair_ambiguous_or_protected_neighbours(self):
        body = self._row("収穫祭と花祭の準備。", "准备收获祭和花祭。", kind="message", index=11)
        choice = self._row("収穫祭？", "丰收祭？", kind="choice", before=[body["source"]], index=12)
        self.assertEqual(choices.term_consistency_suggestions([body, choice]), {})

        clear = self._row("今年は収穫祭を開こう。", "今年办个收获祭吧。", kind="message", index=21)
        protected = self._row("収穫祭？", "丰收祭？", kind="choice", before=[clear["source"]], index=22, locked=True)
        self.assertEqual(choices.term_consistency_suggestions([clear, protected]), {})
        glossary_choice = self._row("収穫祭？", "丰收祭？", kind="choice", before=[clear["source"]], index=23)
        self.assertEqual(choices.term_consistency_suggestions([clear, glossary_choice], [{"source": "収穫祭"}]), {})

    def test_another_line_of_the_same_event_supports_choice_not_body(self):
        body = self._row("明日は星空祭。", "明天办「星夜祭」。", kind="message", index=12)
        choice = self._row("星空祭？", "星空祭？", kind="choice", before=[body["source"]], index=14)
        follow = self._row("星空祭は楽しい。", "星空祭很有趣。", kind="message", index=17)
        result = choices.term_consistency_suggestions([body, choice, follow])
        self.assertEqual(result, {position_translation.game_key(body["source"],body["location"]): "明天办「星空祭」。"})
        follow["location"]["owner"] = "event:3:page:0"
        self.assertEqual(choices.term_consistency_suggestions([body, choice, follow]),
                         {position_translation.game_key(choice["source"],choice["location"]): "星夜祭？"})
        body["locked"] = True
        self.assertFalse(choices.term_consistency_suggestions([body, choice, follow]))

    def test_repairs_a_different_game_event_term_but_not_a_changed_anchor(self):
        body = self._row("月読祭の準備を始めよう。", "开始准备「月读祭」吧。", kind="message", index=31)
        choice = self._row("月読祭？", "月神祭？", kind="choice", before=[body["source"]], index=32)
        key = position_translation.game_key(choice["source"], choice["location"])
        self.assertEqual(choices.term_consistency_suggestions([body, choice]), {key: "月读祭？"})

        uncertain = self._row("月読祭？", "月神节？", kind="choice", before=[body["source"]], index=33)
        self.assertEqual(choices.term_consistency_suggestions([body, uncertain]), {})

    def test_does_not_cut_a_sentence_tail_from_a_single_shared_han_character(self):
        body = self._row("夏祭の支度ができた。", "已经准备好祭典了。", kind="message", index=41)
        choice = self._row("夏祭？", "夏日祭？", kind="choice", before=[body["source"]], index=42)
        self.assertEqual(choices.term_consistency_suggestions([body, choice]), {})

    def test_does_not_treat_a_longer_prose_tail_as_a_library_name(self):
        body = self._row("石造図書館へ案内する。", "带你去新建图书馆。", kind="message", index=51)
        choice = self._row("石造図書館？", "石造图书馆？", kind="choice", before=[body["source"]], index=52)
        self.assertEqual(choices.term_consistency_suggestions([body, choice]), {})


class PictureChoiceBindingTests(unittest.TestCase):
    def test_plugin_picture_lookup_keys_protect_every_choice_in_that_list(self):
        with TemporaryDirectory() as folder:
            data = Path(folder)
            commands = [
                {"code": 102, "indent": 0, "parameters": [["はい", "いいえ"], 0, 0, 2, 0]},
                {"code": 357, "indent": 0, "parameters": ["PictureButtons", "show", "", json.dumps({"buttons": {"はい": "yes.png"}}, ensure_ascii=False)]},
                {"code": 402, "indent": 0, "parameters": [0, "はい"]},
                {"code": 402, "indent": 0, "parameters": [1, "いいえ"]},
            ]
            (data / "Map001.json").write_text(json.dumps({"events": [None, {"id": 1, "pages": [{"list": commands}]}]}, ensure_ascii=False), "utf8")
            locations = {text: [{"file": "Map001.json", "kind": "choice", "owner": "event:1:page:0", "index": 0, "choice": number}]
                         for number, text in enumerate(("はい", "いいえ"))}

            result = choices.button_bound_locations(data, locations)

            self.assertEqual(result, {position_translation.game_key(text, locations[text][0]) for text in locations})

    def test_nested_image_choice_schema_uses_only_the_runtime_choice_name(self):
        with TemporaryDirectory() as folder:
            data = Path(folder)
            commands = [
                {"code": 102, "indent": 0, "parameters": [["初め", "続きから"], 0, 0, 2, 0]},
                {"code": 357, "indent": 0, "parameters": ["Plugin", "setImageChoices", "画像選択肢設定", {
                    "choices": json.dumps([json.dumps({"画像": "【タイトル】初めから", "選択肢名": "初め", "X座標": "980"}, ensure_ascii=False)], ensure_ascii=False)
                }]},
            ]
            (data / "Map001.json").write_text(json.dumps({"events": [None, {"id": 1, "pages": [{"list": commands}]}]}, ensure_ascii=False), "utf8")
            locations = {text: [{"file": "Map001.json", "kind": "choice", "owner": "event:1:page:0", "index": 0, "choice": number}]
                         for number, text in enumerate(("初め", "続きから"))}

            self.assertEqual(choices.button_bound_locations(data, locations),
                             {position_translation.game_key(text, locations[text][0]) for text in locations})

    def test_non_key_mentions_and_another_choice_list_do_not_block_writeback(self):
        with TemporaryDirectory() as folder:
            data = Path(folder)
            commands = [
                {"code": 102, "indent": 0, "parameters": [["はい", "いいえ"], 0, 0, 2, 0]},
                {"code": 357, "indent": 0, "parameters": ["PictureButtons", "show", "", {"caption": "はい"}]},
                {"code": 102, "indent": 0, "parameters": [["進む", "戻る"], 0, 0, 2, 0]},
            ]
            (data / "Map001.json").write_text(json.dumps({"events": [None, {"id": 1, "pages": [{"list": commands}]}]}, ensure_ascii=False), "utf8")
            locations = {text: [{"file": "Map001.json", "kind": "choice", "owner": "event:1:page:0", "index": index, "choice": number}]
                         for index, values in ((0, ("はい", "いいえ")), (2, ("進む", "戻る"))) for number, text in enumerate(values)}

            self.assertEqual(choices.button_bound_locations(data, locations), set())

    def test_plugin_binding_in_another_event_cannot_protect_this_events_choices(self):
        with TemporaryDirectory() as folder:
            data = Path(folder)
            first = [{"code": 102, "indent": 0, "parameters": [["はい", "いいえ"], 0, 0, 2, 0]}]
            second = [{"code": 102, "indent": 0, "parameters": [["はい", "いいえ"], 0, 0, 2, 0]},
                      {"code": 357, "indent": 0, "parameters": ["Plugin", "setImageChoices", "", {"choices": json.dumps([json.dumps({"選択肢名": "はい"}, ensure_ascii=False)], ensure_ascii=False)}]}]
            (data / "Map001.json").write_text(json.dumps({"events": [None, {"id": 1, "pages": [{"list": first}]}, {"id": 2, "pages": [{"list": second}]}]}, ensure_ascii=False), "utf8")
            locations = {text: [{"file": "Map001.json", "kind": "choice", "owner": "event:1:page:0", "index": 0, "choice": number}]
                         for number, text in enumerate(("はい", "いいえ"))}

            self.assertEqual(choices.button_bound_locations(data, locations), set())
