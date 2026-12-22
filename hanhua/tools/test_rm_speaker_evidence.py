"""Independent MZ captions, repeated spellings and protected counterexamples."""
import unittest

import test_rm_speaker_mentions as fixture
from test_rm_second_pass import message, read
from test_rm_speaker_mentions import menu


class SpeakerEvidence(unittest.TestCase):
    setUp = fixture.CaptionMentions.setUp
    translate = fixture.CaptionMentions.translate
    events = fixture.CaptionMentions.events
    cast = fixture.CaptionMentions.cast
    run_scene = fixture.CaptionMentions.run_scene

    def messages(self, translations, retry=None, extra=()):
        commands = [c for src in translations for c in message(src)] + list(extra)
        result = self.run_scene(commands, translations, retry)
        return [c["parameters"][0] for c in result if c["code"] == 401]

    def test_hiragana_subjects_in_unrelated_sentences_and_a_choice_keep_all_other_words(self):
        self.cast(("みずき","美月"))
        first = {"みずきは手紙を折りたたんだ。":"青岚把信折好了。",
                 "みずきが祭りに遅刻した。":"青岚参加庆典迟到了。",
                 "みずきのコートは赤い。":"青岚的外套是红色的。",
                 "みずきは背が高い。":"美月个子很高。", "みずきがお茶をいれた。":"美月泡好了茶。",
                 "みずきは優しいね。":"你真温柔呢。"}
        choices = menu("みずきを探しに行く", "断る")
        self.events(self.lines + [c for src in first for c in message(src)] + choices)
        result = self.translate({**self.first, **first,"みずきを探しに行く":"去寻找青岚","断る":"拒绝"},
                                lambda *_:self.fail("unnecessary inference"))[len(self.lines):]
        self.assertEqual([s.replace("青岚","美月") for s in first.values()],
                         [c["parameters"][0] for c in result if c["code"]==401])
        self.assertEqual(["去寻找美月","拒绝"],result[-4]["parameters"][0])
        self.assertEqual(choices[1:],result[-3:])
        report=read(self.work/"second-pass.json")
        self.assertEqual((4,0),(report["verified"],report["requests"]))

    def test_model_expanded_the_placeholder_and_changed_words_keep_only_the_attested_name(self):
        self.cast(("まどか","圆香"))
        first={"まどかはピアノを弾いた。":"碧霞弹了钢琴。",
               "まどかがそっと息をついた。":"碧霞轻轻叹了口气。",
               "まどかは今日も当番だ。":"千寻今天也值日！",
               "まどかが忙しそうだ。":"圆香好像很忙。","まどかの本はここよ。":"圆香的书在这里。"}
        replies={"Aはピアノを弾いた。":"圆香弹奏了钢琴。",
                 "Aがそっと息をついた。":"A悄悄地叹了一口气。",
                 "Aは今日も当番だ。":"圆香今天也值日!"}
        actual=self.messages(first,lambda text,_:replies[text])
        self.assertEqual(["圆香弹了钢琴。","圆香轻轻叹了口气。","圆香今天也值日！",
                          "圆香好像很忙。","圆香的书在这里。"],actual)

    def test_similar_predicates_a_shared_noun_a_pronoun_and_two_people_never_become_names(self):
        self.cast(("すみれ","堇子"),("ひかる","光里"))
        first={"すみれは慌てて帽子を取った。":"急忙拿起了帽子。",
               "すみれは慌てて上着を脱いだ。":"急忙脱掉了外套。",
               "すみれは慌てて鍵を隠した。":"急忙藏起了钥匙。",
               "すみれを植える。":"种下紫罗兰。","すみれの花が咲いた。":"紫罗兰的花开了。",
               "すみれは可愛い。":"你真可爱。","すみれがひかるを誘った。":"雪音邀请了光里。",
               "すみれが眠った。":"堇子睡着了。","すみれに会いたい。":"想见堇子。"}
        actual=self.messages(first,lambda *_:"A说了声好。")
        self.assertEqual(list(first.values()),actual)
        self.assertFalse(read(self.work/"second-pass.json")["changes"])

    def test_no_role_leak_from_one_same_spelling_or_a_name_inside_a_word(self):
        self.cast(("ゆき","由纪"))
        first={"ゆきが到着した。":"千雪到了。","ゆきの靴を返した。":"归还了千雪的鞋子。",
               "ゆき、こんにちは！":"由纪，你好！","ゆきの手紙だ。":"由纪的信。",
               "別の村で千雪を発見した。":"在另一个村子发现了千雪。","みゆきは元気だ。":"美雪很健康。"}
        self.assertEqual(list(first.values()), self.messages(first,lambda *_:"？"))

    def test_repeated_object_name_in_different_recipes_is_not_a_person(self):
        self.cast(("ゆず","柚希"))
        first={"ゆずの皮をむく。":"柚子的皮要剥掉。","ゆずを絞る。":"柚子榨汁。",
               "ゆずに砂糖を加える。":"柚子加点糖。","ゆずが手を振る。":"柚希挥了挥手。",
               "ゆずさん、ありがとう！":"柚希小姐，谢谢！"}
        self.assertEqual(list(first.values()),self.messages(first,lambda *_:"A在做饭。"))

    def test_an_explicit_vocative_confirms_a_second_independent_mention(self):
        self.cast(("かおり","香织"))
        first={"かおり、戻って！":"彩云，回来！","かおりは花瓶を磨いていた。":"彩云在擦花瓶。",
               "かおりさんの傘だ。":"香织小姐的伞。","かおりが遅れた。":"香织迟到了。"}
        actual=self.messages(first,lambda *_:"？")
        self.assertEqual(["香织，回来！","香织在擦花瓶。","香织小姐的伞。","香织迟到了。"],actual)

    def test_the_model_cannot_erase_a_predicate_by_expanding_the_name_slot(self):
        self.cast(("さなえ","早苗"))
        first={"さなえは風鈴が好きだ。":"凉子喜欢风铃。","さなえが笑った。":"早苗笑了。",
               "さなえさんの鞄だ。":"早苗小姐的包。"}
        self.assertEqual(list(first.values()),self.messages(first,lambda *_:"A风铃。"))

    def test_two_questions_must_preserve_a_time_modifier_and_the_pause_boundary(self):
        import rm_second_pass as second
        src = r"北山港？\.もう六月？"
        row = {"source":src,"kind":"message"}
        self.assertTrue(second._valid(row,r"北山港？\.已经六月了？"))
        for bad in [r"北山港？\.六月？",r"北山港？\.已经七月了？",r"北山港\.？已经六月了？"]:
            self.assertFalse(second._valid(row,bad))

    def test_short_two_questions_can_reuse_the_unchanged_first_reply_without_relaxing_line_checks(self):
        self.cast()
        query="北山港で？\n六月か？"
        translated="在北山港？\n六月吗？"
        out=self.messages({"歩こう。":"走吧。",query:translated})
        self.assertEqual(["走吧。","在北山港？","六月吗？"],out)
        report=read(self.work/"second-pass.json")
        self.assertEqual((1,0),(report["verified"],report["requests"]))
        import rm_second_pass as second
        for bad in ["在北山港？五月吗？","在北山港？\n九月吗？","在北山港？六月吗？","六月吗？\n在北山港？"]:
            self.assertFalse(second._valid({"source":query,"kind":"message"},bad))
