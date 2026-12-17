"""Fast review distinguishes a relationship from an actor and requests from reports."""
import json
from unittest.mock import patch

import story_review as sr
from test_story_review import Fixture, speech
from test_story_session import Session


class Light(Session):
    brief_review=True


class Meaning(Fixture):
    def scenarios(self,lines):
        state=self.game([speech("ユナ",src) for src in lines],lines)
        report=sr.analyze(state)
        return state,report,{r["source"]:r for r in report["rows"]}

    def grade(self,row,proposal,approve=True):
        item=dict(verdict="change",reason="核对人物和动作。",proposal=proposal)
        with patch.object(sr,"_challenge",return_value=approve) as confirm:
            answer=sr._evaluate(row,item,Light())
        return answer,confirm.called

    def test_ellipses_and_optional_state_are_not_changed_by_a_style_preference(self):
        pairs=[
            ("彼の話を聞いてから、返事をした。","我听完他的话才回答。","听完他的话才回答。"),
            ("彼女の返事を聞いてから、駅へ向かった。","我听过她的回答才去了车站。","听过她的回答才去了车站。"),
            ("先に宿に戻っていてね。","你先回旅馆吧。","你先回旅馆待着吧。"),
            ("手を離さないでくれる？","能别松手吗？","能别松开手吗？")]
        _,_,rows=self.scenarios({s:t for s,t,_ in pairs})
        for s,_,proposal in pairs:
            with self.subTest(source=s):
                result,called=self.grade(rows[s],proposal)
                self.assertEqual((result["verdict"],result["proposal"],called),("keep","",False))

    def test_a_negative_request_cannot_turn_into_a_report_or_a_rush(self):
        lines={"兄さん、まだ帰らないで。":"哥哥，快回去吧。","まだ起こさないでね。":"把他叫醒吧。"}
        _,_,rows=self.scenarios(lines)
        for s,proposals in zip(lines,[["哥哥，还不快回去。","哥哥，还没回去。","哥哥，快点回去！","哥哥，不用回去。"],["他还没醒。","叫醒他吧。"]]):
            for proposed in proposals:
                with self.subTest(proposed=proposed):
                    result,_=self.grade(rows[s],proposed)
                    self.assertEqual((result["verdict"],result["proposal"],result["auto"]),("uncertain","",False))
        good="哥哥，先别回去。"
        result,called=self.grade(rows[next(iter(lines))],good)
        self.assertTrue(called)
        self.assertEqual((result["verdict"],result["proposal"],result["auto"]),("change",good,False))
        self.assertEqual(self.grade(rows[next(iter(lines))],good,False)[0]["verdict"],"uncertain")

    def test_reversed_actor_owner_or_polarity_must_still_face_independent_check(self):
        pairs=[("彼女が私の話を聞いてくれた。","我听了她的话。","她听了我的话。"),
               ("僕の話を聞いた。","我听了他的话。","听了我的话。"),
               ("先に店へ戻っていて。","先别回店里。","先回店里。"),
               ("姉さん、まだ帰らないで。","哥哥，别回去。","姐姐，别回去。"),
               ("明日は来なくてもいいよ。","明天不许来。","明天可以不来。"),
               ("窓を閉めてくれない？","别关窗。","能帮我关一下窗吗？")]
        _,_,rows=self.scenarios({s:t for s,t,_ in pairs})
        for s,_,proposal in pairs:
            with self.subTest(source=s):
                result,called=self.grade(rows[s],proposal)
                self.assertTrue(called)
                self.assertEqual((result["verdict"],result["proposal"]),("change",proposal))

    def test_only_obsolete_light_decisions_in_scope_become_pending(self):
        table={"姉さん、まだ帰らないで。":"姐姐，回去吧。","風が強いよ。":"风很大啊。",
               "彼女の話を聞いた。":"我听了她的话。"}
        state,report,rows=self.scenarios(table)
        old=[sr._answer(r,"keep","旧判断") for r in rows.values()]
        log=state.work/sr.ANSWERS
        log.write_text("\n".join(json.dumps(dict(identity=report["identity"],answers=old,model=m)) for m in ("light","original"))+"\n","utf8")
        self.assertEqual(len(sr.saved(state,report,model="original")),3)
        restored=sr.saved(state,report,model="light")
        self.assertEqual(set(restored),{rows["風が強いよ。"]["id"]})
        sr.save_results(state,report,[sr._answer(r,"uncertain","新判断") for r in rows.values()],model="light")
        self.assertEqual(len(sr.saved(state,report,model="light")),3)
        self.assertTrue(all(r["reason"]=="旧判断" for r in sr.saved(state,report,model="original").values()))

    def test_legacy_unattributed_light_reversal_cannot_return_from_disk(self):
        state,report,rows=self.scenarios({"もう着いたよ。":"她已经到了。","明日は晴れそう。":"明天好像是晴天。"})
        row=rows["もう着いたよ。"]
        entry=sr._answer(row,"change","人物指代","我已经到了。")
        fixed=sr._answer(rows["明日は晴れそう。"],"keep","可以保留")
        path=state.work/sr.ANSWERS
        path.write_text(json.dumps(dict(identity=report["identity"],model="light",answers=[entry,fixed])),"utf8")
        self.assertEqual(set(sr.saved(state,report,model="light")),{fixed["id"]})
        sr.save_results(state,report,[entry],model="light")
        self.assertNotIn(row["id"],sr.saved(state,report,model="light"))
        sr.save_results(state,report,[entry],model="original")
        self.assertEqual(sr.saved(state,report,model="original")[row["id"]]["proposal"],entry["proposal"])

    def test_ordinary_destination_does_not_trigger_a_temporal_reread(self):
        self.assertFalse(sr._needs_detail(dict(source="駅まで行って、切符を買った。",flags=[])))
        self.assertTrue(sr._needs_detail(dict(source="雨が止むまで進むな。",flags=[])))
        self.assertTrue(sr._needs_detail(dict(source="明け方まで歩いてはいけない。",flags=[])))
        self.assertTrue(sr._needs_detail(dict(source="駅まで走って、日が暮れるまで待つ。",flags=[])))

    def test_full_construction_beats_embedded_negative_markers(self):
        for source,intent in [
                ("「知らせないでくれませんか？」","stop"),("明日ここに来てくれませんか？","ask"),
                ("「急がなくてはいけませんよ」","must"),("今日は来なくていい。","optional"),
                ("今日は来てはいけません。","forbid"),("行きたくないわけじゃない。","scope"),
                ("食べる必要はないとは言えない。","scope"),("何も言わないで出た。","without"),
                ("先に学校まで歩いて行った。","destination"),("行かないこともない。","scope")]:
            with self.subTest(source=source):
                self.assertEqual(sr.meaning.focus(source).intent,intent)
        for neutral in ("駅に着いた。","手をつないで。","というわけで、また明日。"):
            self.assertIsNone(sr.meaning.focus(neutral))

    def test_actor_after_a_comma_and_unspoken_teaching_subject(self):
        for source in ("先生にそう言って、私は急いで教室を出た。","私は家を出た。","妹は笑った。",
                       "ママ、夕飯はいいから先に食べて。","やっぱり教えておいて。","みんなに伝えておいてね。"):
            with self.subTest(source=source):
                self.assertIsNotNone(sr.meaning.focus(source))
        for source in ("名前を教えていないのに。","まだ伝えていない。"):
            self.assertIsNotNone(sr.meaning.for_row(dict(source=source,global_text=True)))

    def test_explicit_first_person_must_not_be_assigned_to_a_relative(self):
        row={"source":"そう言って、私は図書館に向かった。","translation":"说完，姐姐走向图书馆。"}
        item=dict(verdict="keep",reason="含义准确。",proposal="")
        _,_,ref=self.scenarios({row["source"]:row["translation"]})
        for target,expected in (("说完，姐姐走向图书馆。","uncertain"),("说完，我走向图书馆。","keep"),
                                ("说完，我和姐姐走向图书馆。","keep"),("说完，便走向图书馆。","keep")):
            current=dict(ref[row["source"]],translation=target)
            self.assertEqual(sr._evaluate(current,item,Light())["verdict"],expected)
        self.assertIsNotNone(sr.meaning.focus("駅員は私を呼び止めた。"))
        self.assertIsNotNone(sr.meaning.focus("店主は笑顔で私を出迎えた。"))

    def test_shared_request_retries_a_copied_answer_without_leaking_the_draft(self):
        source="一緒に公園に行ってみませんか？"
        old="别和我去公园。"
        good="要不要一起去公园？"
        _,_,ref=self.scenarios({source:old})
        row=dict(ref[source],global_text=True,auto_allowed=False)
        class Retry(Light):
            def ask(self,prompt,image,**kw):
                self.calls.append((prompt,kw))
                if kw["scope"].endswith("-draft"):
                    return json.dumps({"proposal":good})
                if kw["stage"].endswith("独立复验"):
                    options=kw["schema"]["properties"]["quote"]["enum"]
                    return json.dumps({"best":("甲","乙")[options.index(good)],"quote":good,"reason":"一緒に表邀请。"})
                return json.dumps({"L1":dict(reason="原文是邀请。",verdict="change",proposal=old)})
        session=Retry()
        result=sr._review_batch([row],session)[0]
        self.assertEqual((result["verdict"],result["proposal"],result["auto"]),("change",good,False))
        self.assertEqual(len(session.calls),3)
        self.assertNotIn(old,session.calls[1][0])
        self.assertNotIn("原文是邀请",session.calls[2][0])
        with patch.object(sr,"_challenge",return_value=False):
            self.assertEqual(sr._review_batch([row],Retry())[0]["verdict"],"uncertain")

    def test_do_not_introduce_a_new_identity_or_rewrite_a_deadline(self):
        src="お母さん、遅くならないでね！"
        other="私の名前はハルカ。"
        _,_,ref=self.scenarios({src:"妈妈，晚点回来！",other:"我叫悠。"})
        with patch.object(sr,"_challenge",return_value=True):
            row=dict(ref[other],name_hints={"ハルカ":"春香"},name_check=True,auto_allowed=False)
            item=dict(reason="这里说的是角色名。",verdict="change",proposal="我叫小遥。")
            answer=sr._evaluate(row,item,Light())
            self.assertEqual((answer["verdict"],answer["proposal"]),("uncertain",""))
            item["proposal"]="我叫春香。"
            self.assertEqual(sr._evaluate(row,item,Light())["verdict"],"change")
        for proposal in ("妈妈，别让我等太久！","妈妈，不用着急！"):
            self.assertEqual(self.grade(ref[src],proposal)[0]["verdict"],"uncertain")
        self.assertEqual(self.grade(ref[src],"妈妈，别回来得太晚！")[0]["verdict"],"change")

    def test_omitted_subject_and_profession_are_not_invented_from_voice(self):
        lines={"もう帰ったよ。":"他已经回去了。","先生の所へ行った。":"我去找医生了。","僕が先に帰った。":"他先回去了。"}
        _,_,rows=self.scenarios(lines)
        omitted=dict(rows["もう帰ったよ。"],voice="常用自称僕")
        for row,proposal in ((omitted,"我已经回去了。"),(rows["先生の所へ行った。"],"我去找老师了。")):
            result,asked=self.grade(row,proposal)
            self.assertEqual((result["verdict"],asked),("uncertain",False))
        self.assertEqual(self.grade(rows["僕が先に帰った。"],"我先回去了。")[0]["verdict"],"change")
        known=dict(omitted,previous=[dict(source="君が先に帰ったの？",speaker="e",translation="你先回去了吗？")])
        self.assertTrue(self.grade(known,"我已经回去了。")[1])

    def test_same_prohibition_can_be_a_notice_but_dont_reverse_an_exemption(self):
        source="構内ではタバコを吸わないでください。"
        _,_,rows=self.scenarios({source:"站内禁止吸烟。"})
        row=rows[source]
        for p in ("站内请勿吸烟。","站内请不要吸烟。"):
            answer,_=self.grade(row,p)
            self.assertEqual(answer["verdict"],"keep")
        for p in ("室外请勿吸烟。","站内请勿拍照。"):
            self.assertTrue(self.grade(row,p)[1])
        for p in ("站内可以吸烟。","站内不必吸烟。"):
            self.assertEqual(self.grade(row,p)[0]["verdict"],"uncertain")

    def test_contrast_obligation_and_shared_secrets_have_opposite_controls(self):
        for src,target in [("今日は私ではなく、父が来ます。","alternative"),
                           ("運転したのは弟じゃなくて、妹だ。","alternative"),
                           ("この事情では説明しないわけにはいかない。","must"),
                           ("まだ話すわけにはいかない。","cannot"),
                           ("本人以外には秘密にしよう。","secret"),
                           ("鐘が鳴るまで動くな。","wait")]:
            with self.subTest(src=src):
                self.assertEqual(sr.meaning.focus(src).intent,target)
        meaning=sr.meaning.focus("会いに行かないわけにはいかない。")
        self.assertTrue(sr.meaning.conflict(meaning,"不能去见面。"))
        for z in ("非去见面不可。","不能不去见面。","不得不去见面。","必须去见面。"):
            self.assertFalse(sr.meaning.conflict(meaning,z))
        other=sr.meaning.focus("明日でなくてもいい。")
        self.assertEqual(other.intent,"optional")

    def test_supported_and_qualified_answers_to_other_peoples_questions(self):
        question={"source":"最後に門を閉めたのは部長？","speaker":"A","translation":"最后关门的是部长吗？"}
        row=dict(source="うん、帰る前に閉めてたよ。",previous=[question],speaker="B",translation="嗯，是我回去前关的。")
        self.assertIn("部長",str(sr.meaning.for_row(row).cues))
        changed=dict(row,source="いや、私が閉めた。")
        self.assertNotIn("部長",str(sr.meaning.for_row(changed).cues))
        self.assertIsNone(sr.meaning.for_row(dict(row,previous=[])))

    def test_disagreement_is_local_to_clause_and_never_enough_to_write(self):
        cases=[
            ("登録しないと、予約できないよ。","完成注册就没法预约。","注册后就能预约了。"),
            ("名前を書かないと入れないよ。","写了名字就不准入内。","不写名字就不能进去。"),
            ("今は立ち止まるわけにはいかない。","我们现在得停下来。","现在不能停下来。"),
            ("本を届けたのは僕じゃなくて妹だ。","是我送的书，不是妹妹送的。","是妹妹送的书，不是我送的。"),
            ("僕に水泳を教えたのは君のお兄さんだ。","教你游泳的是你哥哥。","教我游泳的是你哥哥。"),
            ("鍵は私が社長から預かった。","我托社长保管钥匙。","钥匙是社长托我保管的。")]
        _,_,rows=self.scenarios({s:z for s,z,_ in cases})
        for s,z,proposal in cases:
            with self.subTest(source=s):
                row=rows[s]
                self.assertTrue(sr.meaning.for_row(row))
                self.assertTrue(sr.meaning.mismatch(row,z))
                self.assertFalse(sr.meaning.mismatch(row,proposal))
                result,called=self.grade(row,proposal)
                self.assertTrue(called)
                self.assertEqual((result["verdict"],result["auto"]),("change",False))
                self.assertEqual(self.grade(row,proposal,False)[0]["verdict"],"uncertain")

    def test_context_requires_affirmation_and_preserves_inverted_forms(self):
        prev={"source":"そのセーター、お姉さんが編んだんですか？","speaker":"A","translation":"那毛衣是你姐姐织的吗？"}
        row=dict(source="うん、いつも編んでくれる。",previous=[prev],speaker="B",translation="嗯，我总是给姐姐织。")
        self.assertIn("お姉さん",str(sr.meaning.for_row(row).cues))
        self.assertTrue(sr.meaning.mismatch(row,row["translation"]))
        self.assertFalse(sr.meaning.mismatch(row,"嗯，一直是姐姐给我织的。"))
        self.assertTrue(sr.meaning.variant_conflict(row,"嗯，（某人）总给姐姐织。"))
        for source in ("いいえ、母だよ。","うん、でも私は編まない。","うん、兄が編んでくれる。"):
            self.assertNotIn("お姉さん",str(sr.meaning.for_row(dict(row,source=source))))
        other=dict(source="もう行った。",translation="她已经走了。",previous=[],following=[])
        self.assertTrue(sr.meaning.unresolved(other))
        self.assertFalse(sr.meaning.unresolved(dict(other,previous=[prev])))
        self.assertFalse(sr.meaning.unresolved(dict(other,source="彼女はもう行った。")))
        self.assertFalse(sr.meaning.unresolved(dict(other,translation="我已经走了。")))

    def test_single_transfer_preserves_dedicated_role_reader(self):
        row=dict(source="ユキが封筒をマリに渡した。",translation="玛丽把信封给了由纪。")
        self.assertIsNone(sr.meaning.for_row(row))
        self.assertTrue(sr.sc.fact(row["source"]))
        for good in ("早点出发，不然就赶不上了。","得早点出发，不然赶不上了。","如果不早点出发就赶不上。"):
            self.assertFalse(sr.meaning.mismatch(dict(source="早く出ないと、間に合わないよ。"),good))

    def test_focus_draft_preserves_objects_but_reads_a_contradictory_condition_independently(self):
        cases=[
            ("荷物は私が先輩から預かった。","那件行李是我托学长保管的。","那件行李是学长托我保管的。",True),
            ("暗証番号を入力しないと、手続きができません。","输了密码就没法办手续。","不输入密码就没法办手续。",False),
            ("このまま進むわけにはいかない。","我们必须这样前进。","我们不能这样前进。",False)]
        _,_,rows=self.scenarios({s:z for s,z,_,_ in cases})
        for src,zh,proposed,preserve in cases:
            with self.subTest(src=src):
                rows[src].update(previous=[],following=[])
                model=Light()
                with patch.object(model,"ask",return_value=json.dumps({"proposal":proposed})) as ask:
                    answer=sr._ask_focus([rows[src]],model)[0]
                self.assertEqual(ask.call_count,1)
                prompt=ask.call_args.args[0]
                self.assertEqual(zh in prompt,preserve)
                self.assertEqual(answer["proposal"],proposed)
                if src.startswith("このまま"):
                    self.assertIn("我们",prompt)
                    self.assertNotIn("我们",str(sr.meaning.for_row(rows[src]).cues))

    def test_dont_reassign_an_unrelated_answer_or_an_ordinary_complement(self):
        question=dict(source="その企画、部長が決めたの？",translation="那个企划，是部长定的吗？",speaker="D")
        for reply in ("うん、課長が手伝ったよ。","うん、私が決めたんじゃないよ。","うん、でも誰が決めたか知らない。"):
            row=dict(source=reply,translation="嗯，并不是我定的。",previous=[question])
            self.assertNotIn("部長",str(sr.meaning.for_row(row)))
        for src,z in [("黙っているわけにはいかない。","记得回来。"),
                      ("前へ行かないといけません。","我们必须前进。"),
                      ("君に教えてもらったのは僕だ。","你教会了我。"),
                      ("父から鍵を預かった。","我从爸爸那里接过了钥匙。")]:
            self.assertFalse(sr.meaning.mismatch(dict(source=src),z))

    def test_caller_is_not_the_person_being_called(self):
        for src,who in [("隊長、妹さんからお電話です。","妹さん"),
                        ("兄からの手紙が届いたんだ。","兄"),
                        ("店長からメールが来ました。","店長")]:
            with self.subTest(source=src):
                hint=sr.meaning.focus(src)
                self.assertIn(who,str(hint.cues))
                self.assertIn("发出",str(hint.cues))
        for src in ("明日から電話します。","こちらから電話しておくね。","今から連絡する。","そこから電話をかけて。"):
            self.assertNotIn("发出",str(sr.meaning.focus(src)))
        wrong=dict(source="先生、妹さんからお電話です。",translation="老师，有电话找您妹妹。")
        self.assertTrue(sr.meaning.unresolved(wrong))
        self.assertFalse(sr.meaning.unresolved(dict(wrong,translation="老师，您妹妹打电话来了。")))

    def test_temporal_negation_and_feasibility_keep_the_positive_reading(self):
        for s in ("暗くならないうちに村を出よう。","忘れないうちに記録した。","彼が来ないうちに帰ろう。"):
            self.assertEqual(sr.meaning.focus(s).intent,"before")
        for s in ("食べられない量ではないぞ。","一人で運べない重さじゃないよ。"):
            self.assertEqual(sr.meaning.focus(s).intent,"feasible")
        hint=sr.meaning.focus("読めない本には興味がない。")
        self.assertTrue(hint is None or hint.intent!="feasible")

    def test_keeps_explicit_helpers_and_avoids_a_parenthesized_guess(self):
        prev=dict(source="修理は二人にやってもらえた？",translation="那两个人帮你修了吗？",speaker="A")
        row=dict(source="はい、直してもらいました。",translation="是的，我帮他们修好了。",previous=[prev])
        self.assertIn("帮助",str(sr.meaning.for_row(row).cues))
        self.assertTrue(sr.meaning.variant_conflict(row,"是的，我让（他们）修好了。"))
        self.assertFalse(sr.meaning.variant_conflict(row,"是的，他们帮我修好了。"))
        self.assertFalse(sr.meaning.variant_conflict(dict(row,translation="是的，（他们）帮我修好了。"),"是的，（他们）替我修好了。"))

    def test_partial_negation_avoids_ambiguous_rhetorical_confirmation(self):
        row=dict(source="まだ全部終わったわけじゃないの。",translation="一件事都没做。")
        self.assertIn("部分否定",str(sr.meaning.for_row(row).cues))
        self.assertTrue(sr.meaning.variant_conflict(row,"我还不是全做完了嘛。"))
        self.assertFalse(sr.meaning.variant_conflict(row,"我还没全做完呢。"))
        self.assertFalse(sr.meaning.variant_conflict(dict(row,source="やっぱり全部終わっただろ。"),"我还不是全做完了嘛。"))
        prev=dict(source="友達に手伝ってもらえた？",translation="朋友帮忙了吗？",speaker="A")
        response=dict(source="はい、直してもらいました。",translation="是他帮我修好的。",previous=[prev])
        self.assertNotIn("他们",str(sr.meaning.for_row(response).cues))

    def test_waiting_for_return_must_not_start_after_or_replace_return_with_departure(self):
        rows=[
            ("私が帰るまで、ここで待っていて。","我回来后，在这里等着。","我离开前，在这里等着。","在这儿等我回来。"),
            ("兄が戻るまで駅で待ちます。","等哥哥回来后，我去车站等。","哥哥出发前，我在车站等。","我会在车站等到哥哥回来。"),
            ("彼女が戻るまでそこで待ってね。","她返回以后在那等吧。","在那等到她走吧。","在那等她回来吧。")]
        _,_,index=self.scenarios({s:z for s,z,_,_ in rows})
        for s,z,bad,good in rows:
            with self.subTest(source=s):
                row=index[s]
                self.assertTrue(sr.meaning.mismatch(row,z))
                wrong,asked=self.grade(row,bad)
                self.assertFalse(asked)
                self.assertEqual((wrong["verdict"],wrong["proposal"],wrong["auto"]),("uncertain","",False))
                right,asked=self.grade(row,good)
                self.assertTrue(asked)
                self.assertEqual((right["verdict"],right["auto"]),("change",False))
                for alt in ("他回来之前在这里等着。","等他回去为止。","等到她回来后再走。","这里等他回来，先别离开。"):
                    self.assertFalse(sr.meaning.mismatch(row,alt))
        for s in ("明日帰る前に駅で待って。","私が帰るまで待てない。","私が帰るまで、ここで待たないで。","家に戻るまでに待合室を出てね。"):
            self.assertFalse(sr.meaning.mismatch(dict(source=s),"我回来后，在这里等着。"))

    def test_people_do_not_share_an_unlabelled_context(self):
        src="彼女が私の話を聞いてくれた。"
        other="お姉ちゃん、まだ行かないで。"
        _,_,rows=self.scenarios({src:"她听了我的话。",other:"姐姐，先别走。"})
        session=Light()
        result=sr._review_batch(list(rows.values()),session)
        self.assertEqual([x["id"] for x in result],[x["id"] for x in rows.values()])
        self.assertEqual(len(session.calls),2)
        self.assertNotIn(other,session.calls[0][0])
        self.assertNotIn(src,session.calls[1][0])
        self.assertTrue(all(v["verdict"]=="keep" for v in result))
        regular=Session()
        sr._review_batch(list(rows.values()),regular)
        self.assertEqual(len(regular.calls),1)
        self.assertNotIn("句法提示",regular.calls[0][0])

    def test_do_not_discard_a_direction_or_an_unrelated_explicit_person(self):
        s="母の手を離さないで。"
        _,_,rows=self.scenarios({s:"别松开妈妈的手。"})
        for proposed in ("别松开爸爸的手。","别松开妈妈的右手。"):
            with self.subTest(proposed=proposed):
                self.assertTrue(self.grade(rows[s],proposed)[1])
        for intent,wrong in [("ここに入らなくていい。","这里禁止进入。"),("入らなくてはいけない。","不用进去。"),
                             ("ここに入ってはいけない。","不用进去。")]:
            self.assertTrue(sr.meaning.conflict(sr.meaning.focus(intent),wrong))
