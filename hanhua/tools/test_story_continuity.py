"""Evidence travels with a named person, never with the order of a dictionary."""
from unittest.mock import patch

import story_review as sr
import story_window as ui
import story_names as names
from test_story_review import Fixture,speech
from test_story_semantics import Light


def line(src,zh,owner="hill",**more):
    return dict(dict(source=src,translation=zh,format="rpy",speaker="n",kind="message",
                previous=[],following=[],label="n",flags=[],voice="",role_terms={},protected=False,
                file="game/story.rpy",place=owner,location=dict(owner=owner),ambiguous_voice=False,
                action_label="",action="",id=owner,signature="a"*64),**more)


class Continuity(Fixture):
    def test_branch_nickname_in_the_next_direct_address_is_not_a_global_transliteration(self):
        for src,zh,suffix in (("ナツ","小夏","南楼的夏原"),("ナツ","阿夏","北楼的夏川")):
            row=line(f"こちらの{src}は先生です。",f"这位{zh}是{suffix}。",
                     following=[dict(source=src+"と呼んでね。",translation="叫我"+zh+"吧。")])
            wrong=f"这位纳兹是{suffix}。"
            item=dict(verdict="change",reason="换译名",proposal=wrong)
            with patch.object(sr,"_challenge",return_value=True):
                self.assertEqual(sr._evaluate(row,item,Light())["verdict"],"keep")
            self.assertFalse(names.renpy_address_drift(row,wrong.replace(suffix,"别的楼")))
            self.assertFalse(names.renpy_address_drift(dict(row,following=[]),wrong))
            self.assertFalse(names.renpy_address_drift(dict(row,following=[
                dict(source="フユと呼んでね。",translation="叫我"+zh+"吧。")]),wrong))
            self.assertFalse(names.renpy_address_drift(dict(row,role_terms={src:"纳兹"}),wrong))

    def test_stylistic_honorific_and_two_party_voice_are_not_material_corrections(self):
        honor=line("そちらは山田さんです。","那位是山田。")
        self.assertTrue(names.same_address(honor,"那位是山田先生。"))
        self.assertFalse(names.same_address(honor,"那位是田中先生。"))
        self.assertFalse(names.same_address(dict(honor,source="山田先生です。"),"那位是山田先生。"))
        clues=[line(s+"は来た。",t+"来了。",s,name_hints={s:t},name_sources={s:["a","b"]})
               for s,t in (("ユミ","由美"),("レン","阿莲"))]
        active=line("ユミに声をかけられたレンは笑った。","由美喊了一声，阿莲笑了。")
        wrong=dict(active,translation="阿莲喊了一声，由美笑了。")
        names.renpy_references([*clues,active,wrong],[])
        self.assertTrue(names.same_address(active,"被由美叫到的阿莲笑了。"))
        self.assertFalse(names.same_address(wrong,"被由美叫到的阿莲笑了。"))
        self.assertFalse(names.same_address(active,"被由美叫到的阿莲哭了。"))

    def test_declared_alias_needs_matching_introduction_and_unique_owner(self):
        intro=line("ルナのことを皆「るーちゃん」と呼ぶ。","大家都管露娜叫“小露”。","intro",
                   name_hints={"ルナ":"露娜"},name_sources={"ルナ":["1","2"]})
        def review(*facts):
            row=line("るーちゃんが来ました。","小林来了。")
            good=line("るーちゃんは元気だ。","小露精神很好。")
            names.renpy_references([*facts,row,good],[])
            self.assertNotIn("reference_hint",good)
            return row
        bad=review(intro)
        self.assertIn("小露",bad["reference_hint"]["reason"])
        self.assertFalse(bad["auto_allowed"])
        self.assertNotIn("reference_hint",review(intro,dict(intro,source="マキのことを皆「るーちゃん」と呼ぶ。")))
        self.assertNotIn("reference_hint",review(dict(intro,branch_local=True)))
        self.assertNotIn("reference_hint",review(dict(intro,translation="大家都叫她小露。")))

    def test_named_reply_must_share_speaker_object_and_direct_route(self):
        question=line("花束を運んだのは誰ですか？","谁拿了花束？","q")
        answer=line("ルナです。","是露娜。","a",name_hints={"ルナ":"露娜"},name_sources={"ルナ":["1","2"]})
        other=line("ユミが笑った。","由美笑了。","b",name_hints={"ユミ":"由美"},name_sources={"ユミ":["3","4"]})
        def check(src="彼女は花束を渡した。",zh="由美把花束送人了。",speaker="n",paired=True):
            row=line(src,zh,speaker=speaker,previous=[{"id":"a"}])
            names.renpy_references([question,answer,other,row],[(question,answer)] if paired else [])
            return row
        row=check()
        self.assertEqual(row["reference_hint"]["proposal"],"露娜把花束送人了。")
        self.assertFalse(row["auto_allowed"])
        for example in (check(speaker="m"),check(paired=False),check(src="彼女は本を渡した。"),
                        check(zh="她把花束送人了。"),check(zh="露娜把花束送人了。")):
            self.assertNotIn("reference_hint",example)

    def test_conflicting_title_cannot_ride_an_otherwise_safe_polarity_change(self):
        src="隊長はユナを責めなかった。"
        state=self.game([speech("ユナ",src)],{src:"队长责备了尤娜。"})
        row=sr.analyze(state)["rows"][0]
        self.assertIn(names.CHECK_NAME,row["flags"])
        self.assertFalse(sr.auto_evidence(row,"队长没有责备尤娜。"))

    def test_named_actor_elsewhere_is_not_a_gender_guess_or_an_auto_edit(self):
        facts=line("ミオは僕の妹だ。","美绪是我妹妹。","intro")
        wrong=line("ミオは走った。","他跑了。")
        right=line("ミオが座った。","她坐下了。")
        none=line("もう帰った。","他已经回去了。")
        names.annotate([facts,right,wrong,none],{"m":"ミオ"})
        self.assertIn("妹",str(sr._evidence(wrong,current=False)))
        self.assertIn("intro",str(ui._context(wrong)))
        self.assertNotIn("他跑了",str(sr._evidence(wrong,current=False)))
        self.assertFalse(wrong["auto_allowed"])
        self.assertTrue(sr.meaning.unresolved(wrong))
        self.assertFalse(sr.meaning.unresolved(right))
        self.assertNotIn("continuity",none)
        keep=dict(verdict="keep",reason="一致",proposal="")
        self.assertEqual(sr._evaluate(wrong,keep,Light())["verdict"],"uncertain")
        with patch.object(sr,"_challenge",return_value=True) as check:
            item=dict(verdict="change",reason="妹妹",proposal="她跑了。")
            verified=sr._evaluate(wrong,item,Light())
            self.assertEqual((verified["verdict"],verified["auto"]),("change",False))
            check.assert_called_once()

    def test_conflicting_identity_and_duplicate_caption_never_choose_a_pronoun(self):
        for defs in ({"m":"ミオ"},{"m":"ミオ","other":"ミオ"}):
            rows=[line("ミオは僕の妹だ。","美绪是我妹妹。","a"),
                  line("ミオは私の弟です。","美绪是我弟弟。","b"),line("ミオは笑った。","他笑了。")]
            names.annotate(rows,defs)
            self.assertNotIn("pronoun",rows[-1])
            self.assertFalse(sr.auto_evidence(dict(rows[-1],protected=True),"她笑了。"))

    def test_other_people_and_non_assertions_are_not_identity_evidence(self):
        for bad in ("ミオは妹じゃない。","ミオは君の妹なの？","ミオは妹を探している。","ミオの妹は笑った。"):
            target=line("ミオは笑った。","他笑了。")
            names.annotate([line(bad,"与妹妹有关。","other"),target],{"m":"ミオ"})
            self.assertFalse(target.get("pronoun"))
        for src in ("ミオの妹が走った。","ミオとレイが来た。","レイは笑った。","ミオナは歩いた。"):
            target=line(src,"他来了。")
            names.annotate([line("ミオは私の妹だ。","美绪是我妹妹。","intro"),target],{"m":"ミオ","r":"レイ"})
            self.assertFalse(target.get("pronoun"))

    def test_rpg_character_label_conflict_is_visible_and_invalidates_only_related_rows(self):
        src="ユナは庭に出た。"
        own="ユナは僕の妹だ。"
        other="雨が降ってきた。"
        state=self.game([speech("レン",own),speech("レン",src),speech("レン",other)],
                         {own:"优娜是我妹妹。",src:"尤娜走到院子里。",other:"下雨了。"})
        report=sr.analyze(state)
        row=self.by_source(report,src)[0]
        self.assertIn(names.CHECK_NAME,row["flags"])
        self.assertIn("优娜",str(ui._context(row)))
        self.assertFalse(row["auto_allowed"])
        self.assertIn("优娜",sr.meaning.unresolved(row))
        sr.save_results(state,report,[sr._answer(x,"keep","旧") for x in report["rows"]],model="light")
        state.set_translation("ユナ","尤娜",lock=True)
        state.apply()
        fresh=sr.analyze(state)
        restored=sr.saved(state,fresh,model="light")
        self.assertNotIn(row["id"],restored)
        self.assertIn(self.by_source(report,other)[0]["id"],restored)

    def test_names_and_address_in_separate_scenes_have_a_visible_source(self):
        rows=[line("ユリさんは先に出た。","百合先出发了。","station"),
              line("ユリが鍵を拾った。","百合捡到了钥匙。","forest"),
              line("それから、ユリは手を振った。","之后，尤莉挥了挥手。","park")]
        names.annotate(rows,{"y":"ユリ"})
        row=rows[-1]
        self.assertTrue(row.get("name_check"))
        self.assertIn("百合",str(ui._context(row)))
        self.assertIn("station",str(ui._context(row)))
        self.assertNotIn("尤莉",str(sr._evidence(row,current=False)))
        self.assertFalse(rows[0].get("name_check"))

    def test_shared_predicate_is_not_a_name_and_first_person_can_have_a_named_object(self):
        rows=[line("マリは私の姉だ。","玛丽是我姐姐。","1"),
              line("マリが委員長だ。","玛丽是班长。","2"),
              line("マリを門で待つよ。","我在门口等麻里。","3"),
              line("マリは笑った。","她笑了。","4")]
        names.annotate(rows,{"s":"マリ"})
        self.assertEqual(rows[2]["name_hints"],{"マリ":"玛丽"})
        self.assertTrue(rows[2]["name_check"])
        self.assertFalse(rows[3].get("name_check"))

    def test_keep_explanation_does_not_call_an_explicit_relative_an_omitted_subject(self):
        row=line("サキの兄が来た。","纱希的哥哥来了。",name_hints={"サキ":"纱希"})
        wrong="日文省略了主语。"
        note=sr._answer(row,"keep",wrong)["reason"]
        self.assertIn("纱希的哥哥",note)
        self.assertNotIn("省略",note)
        self.assertEqual(sr._answer(row,"uncertain",wrong)["reason"],wrong)
        self.assertEqual(sr._answer(row,"keep","关系一致")["reason"],"关系一致")
        row["source"]="サキの兄を呼んだ。"
        self.assertEqual(sr._answer(row,"keep",wrong)["reason"],wrong)

    def test_unknown_gender_does_not_get_certified_by_a_model_explanation(self):
        row=line("ナギは町を出た。","他离开了城镇。")
        names.annotate([row],{"n":"ナギ"})
        answer=sr._evaluate(row,dict(verdict="keep",reason="人称正确",proposal=""),Light())
        self.assertEqual(answer["verdict"],"keep")
        self.assertIn("不足以确认",answer["reason"])

    def test_a_recent_speakers_possessive_survives_a_weak_common_word_prediction(self):
        row=line("はるの返事に驚いた。","春天的回答让人吃惊。",name_check=True,
                 name_hints={"はる":"小春"},previous=[dict(speaker="はる",source="はい。",translation="是的。")])
        with patch.object(sr,"_read_batch",return_value=[{}]) as check:
            from unittest.mock import Mock
            model=Mock()
            model.ask.return_value='{"用法":"普通词","span":""}'
            sr._check_name(row,model)
            self.assertIn("只定位日文人名",model.ask.call_args.args[0])
            self.assertIs(check.call_args.args[2],sr._ask_focus)
            row["previous"]=[]
            sr._check_name(row,model)
            self.assertIs(check.call_args.args[2],sr._ask)

    def test_confirmed_question_points_to_explicit_identity_across_scenes(self):
        origin=line("ユリは僕の姉だ。","百合是我姐姐。","lake")
        q=dict(source="荷物を届けたのはユリなの？",speaker="s",translation="是百合送来行李的吗？",place="town")
        for context in ({"previous":[q]},{"bridge":q}):
            reply=line("うん、持ってきてくれた。","对，他帮我拿过来的。",**context)
            denial=line("うん、でも違うよ。","对，他来过。",**context)
            names.annotate([origin,reply,denial],{"p":"ユリ"},answer_to=sr.meaning._answer_to)
            self.assertEqual(names.pronoun_draft(reply),"对，她帮我拿过来的。")
            self.assertNotIn("pronoun",denial)
            self.assertFalse(sr.auto_evidence(reply,"对，她帮我拿过来的。"))

    def test_conflicting_spellings_and_unanchored_report_cannot_be_rewritten(self):
        rows=[line("リリは歩いた。","莉莉走了。"),line("リリが笑った。","丽丽笑了。"),
              line("リリが座る。","莉莉坐下。"),line("リリは帰る。","丽丽回去。")]
        names.annotate(rows,{"s":"リリ"})
        self.assertTrue(all(r.get("spelling_conflict") for r in rows))
        self.assertTrue(all(not r["name_hints"]["リリ"] for r in rows))
        bare=line("さっき帰ったよ。","她刚才回去了。")
        with patch.object(sr,"_challenge",side_effect=AssertionError("unsupported")):
            item=dict(verdict="change",proposal="刚才走了。",reason="主语省略")
            self.assertEqual(sr._evaluate(bare,item,Light())["verdict"],"uncertain")
            self.assertEqual(sr._review_batch([bare],Light())[0]["verdict"],"uncertain")

    def test_bridge_is_a_separate_source_and_does_not_become_an_immediate_turn(self):
        row=line("うん、閉めたよ。","嗯，是我关的。",bridge=dict(
            source="最後に門を閉めたのは部長？",speaker="f",translation="最后关门的是部长吗？",place="entrance"))
        self.assertIn("部長",str(sr.meaning.for_row(row).cues))
        self.assertIn("entrance",str(ui._context(row)))
        self.assertIn("部長",str(sr._evidence(row,current=False)))
        self.assertNotIn("紧接的前句",sr._evidence(row))
        self.assertTrue(sr.meaning.mismatch(row,row["translation"]))
        self.assertFalse(sr.auto_evidence(row,"嗯，是部长关的。"))

