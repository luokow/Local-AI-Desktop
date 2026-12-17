"""Regression cases for continuation, explicit participant and choice evidence."""
import json
import unittest
from unittest.mock import patch

import story_context as sc
import story_review as sr
import rm_text_review as rr
from test_story_review import Fixture,speech


class Session:
    def __init__(self,question=None,prefer=None):
        self.question=question
        self.prefer=prefer
        self.calls=[]
    def ask(self,prompt,image,**kwargs):
        self.calls.append((prompt,kwargs))
        if kwargs["stage"].endswith("独立复验"):
            labels=kwargs["schema"]["properties"]["quote"]["enum"]
            return json.dumps({"reason":"对照两种译法更符合原文。","best":self.prefer or "待核",
                               "quote":labels[("甲","乙","待核").index(self.prefer or "待核")]})
        if self.question is not None:
            return self.question
        return json.dumps({name:dict(reason="原句和译意相符。",verdict="keep",proposal="")
                           for name in kwargs["schema"]["properties"]})


class ReviewSession(Fixture):
    def test_structural_reversals_change_only_the_contradiction(self):
        valid=[
            ("隊長はユナを責めなかった。","队长责备了尤娜。","队长没有责备尤娜。"),
            ("出口を確認するまで扉を開けない。","确认出口前打开门。","确认出口前不打开门。"),
            ("子供が帰るまで始めません。","孩子回来前开始。","孩子回来前不会开始。"),
            ("セラ『先生、私が地図を持ちます。』","塞拉说：老师拿着地图。","塞拉说：老师，地图由我来拿。"),
            ("案内人「隊長、僕が荷物を運びます。」","向导说：队长搬行李。","向导说：队长，我来搬行李。"),
            ("交換を断る","接受交换","拒绝交换"),
            ("申し出を受け入れる","拒绝提议","接受提议"),
            ("中止する","继续","中止"),
            ("宝箱を開ける","关闭宝箱","打开宝箱"),
            ("彼女が地図を持っている。","他拿着地图。","她拿着地图。"),
        ]
        # Isolate polarity. A conflicting actor title is tested separately.
        state=self.game([speech("ユナ",s) for s,_,_ in valid],{"ユナ":"尤娜",**{s:t for s,t,_ in valid}})
        report=sr.analyze(state)
        for src,old,new in valid:
            row=self.by_source(report,src)[0]
            self.assertTrue(sr.auto_evidence(row,new),src)
            for bad in (new+"明天再说。",new+"个",new+"2",new+r"\C[1]"):
                self.assertFalse(sr.auto_evidence(row,bad),(src,bad))
        for src,bad in ((valid[0][0],"队长不再责备王子。"),(valid[3][0],"塞拉说：老师，地图由哥哥拿。"),
                        (valid[3][0],"塞拉说：老师，宝箱由我来拿。"),("交換を断る","拒绝邀请"),
                        ("交換を断る","取消交换"),("宝箱を開ける","打开箱子")):
            self.assertFalse(sr.auto_evidence(self.by_source(report,src)[0],bad),(src,bad))
        for src,old,new in (("見ないわけではない。","看。","不看。"),("行かなければならない。","去。","不去。"),
                            ("来ませんか？","要来吗？","不要来吗？"),("考えずに進めない。","考虑后继续。","考虑后不继续。"),
                            ("申し出を断らない","接受提议","拒绝提议"),("閉じないで！","请打开！","请关闭！"),
                            ("旅を再開する。交換を断る。","接受交换。旅途继续。","拒绝交换。旅途继续。"),
                            ("交換を断る。","接受交换。请离开。","拒绝交换。请离开。"),
                            ("交換を断る。","接受交换并放弃旅程。","拒绝交换并放弃旅程。"),
                            ("彼女が来た。","他们来了。","她们来了。"),
                            ("彼女が来た。","他和他人来了。","她和他人来了。"),
                            ("彼が走らない。","他会跑。","他会不跑。"),
                            ("子供が帰るまで始めません。","孩子回来前开始。","孩子不回来前开始。")):
            row=dict(report["rows"][0],source=src,translation=old,flags=sc.flags(src,old))
            self.assertFalse(sr.auto_evidence(row,new),(src,new))

    def test_sakura_request_preserves_quantity_marker_or_leaves_unusable_result_blank(self):
        import local_qwen as q
        import translate_direct as td
        def request(src,reply):
            with patch.object(q,"post_chat",return_value={"choices":[{"message":{"content":reply}}]}) as post:
                result=q.translate_chat("http://127.0.0.1:7777/v1/chat/completions","","Sakura-GalTransl-7B",
                    [src],q.GAME_SYSTEM,contexts=[dict(speaker="案内",previous=[],following=[])])[0]
                return post.call_args.args[1]["messages"][-1]["content"].splitlines()[-1],result
        self.assertEqual(request(r"\V[2]個あげます。","给你X个。"),("X個あげます。",r"给你\V[2]个。"))
        self.assertEqual(request(r"薬を\V[8]個渡します。","给你X份药。"),("薬をX個渡します。",r"给你\V[8]份药。"))
        self.assertEqual(request(r"必要な紙は\V[7]枚です。","需要Ｘ张纸。")[1],r"需要\V[7]张纸。")
        for text in ("给你两个。","给你XY个。","我给你X个和X个。","给你X个5号。","给你X年。","X，我给你两个。"):
            self.assertTrue(td._quality_reason(r"\V[2]個あげます。",request(r"\V[2]個あげます。",text)[1]),text)
        self.assertEqual(request(r"\V[2]個と\V[7]枚","X个和Y张")[1],r"\V[2]个和\V[7]张")
        self.assertFalse(request(r"\V[2]個と\V[7]枚","Y张和X个")[1])
        self.assertIn("@@RPG0@@",request(r"Xを\V[2]個","X有@@RPG0@@个")[0])
        self.assertEqual(request(r"\C[4]装備\C[0]","@@RPG0@@装备@@RPG1@@")[1],r"\C[4]装备\C[0]")

    def test_different_dialogue_scenes_are_not_a_single_sakura_story(self):
        import translate_direct as td
        import local_qwen as q
        current=self.base()
        keys=["セーブしますか？","メニューを開きますか？",r"\V[2]個あげます。","妹を探す剣士。"]
        table={s:"" for s in keys}
        instead=["レン様、私が戻ります。","北へ進んでください。"]
        contexts={r["source"]:dict(location=r["location"],previous=r["location"].get("before",[]))
                  for r in current.rows() if r["source"] in keys+instead}
        calls=[]
        def answer(url,key,model,batch,**kw):
            calls.append(list(batch))
            return [current.translations[s] for s in batch]
        with patch.object(td,"load_local",return_value=(q.LOCAL_CHAT,"","Sakura-GalTransl-7B")),patch.object(
                q,"probe",return_value=(True,"ok")),patch.object(q,"fill_chunk",return_value=4),patch.object(
                td,"_call_with_retry",side_effect=answer):
            td.translate_mapping(table,current.work/"scene.json",engine="local",contexts=contexts)
            self.assertEqual(len(calls),4,calls)
            self.assertTrue(all(len(batch)==1 for batch in calls))
            calls.clear()
            td.translate_mapping(dict.fromkeys(instead,""),current.work/"same.json",engine="local",contexts=contexts)
            self.assertEqual(calls,[instead])

    def test_cancel_resume_saved_answers_never_authorize_automatic_repair(self):
        state=self.base()
        report=sr.analyze(state)
        model=Session()
        fired=[]
        def save(group,n,total):
            sr.save_results(state,report,group)
            fired.append(n)
        def check():
            if len(fired)>1:
                raise InterruptedError()
        with self.assertRaises(InterruptedError):
            sr.review(state,report,model,progress=save,checkpoint=check)
        self.assertEqual(len(model.calls),1)
        saved=sr.saved(state,report)
        self.assertEqual(len(saved),fired[-1])
        self.assertTrue(any(s["verdict"]=="change" for s in saved.values()))
        self.assertFalse(any(s["auto"] or s["proof"] for s in saved.values()))
        remaining=sr.pending(report,saved)
        self.assertFalse(set(remaining)&saved.keys())
        self.assertTrue(remaining)
        sr.review(state,report,model,ids=remaining,progress=save)
        latest=sr.saved(state,report)
        self.assertEqual(len(latest),report["counts"]["total"]-report["counts"]["protected"])
        self.assertFalse(sr.pending(report,latest))
        self.assertEqual({},sr.saved(state,dict(report,identity="another")))
        state.set_translation("北へ進んでください。","我要手动向南",scope="location")
        changed=sr.analyze(state)
        self.assertNotIn(self.by_source(changed,"北へ進んでください。")[0]["id"],sr.saved(state,changed))
        path=state.work/sr.ANSWERS
        path.write_text("{?","utf8")
        self.assertEqual({},sr.saved(state,changed))

    def test_no_other_occurrence_is_substituted_when_answer_invalid(self):
        state=self.base()
        report=sr.analyze(state)
        model=Session('{"L1":{},"L1":{}}')
        rows=sr.review(state,report,model)
        self.assertTrue(all(r["verdict"]=="error" or r["auto"] for r in rows))
        sr.save_results(state,report,rows)
        self.assertEqual(len(sr.pending(report,sr.saved(state,report))),sum(r["verdict"]=="error" for r in rows))
        row=self.by_source(report,r"\V[2]個あげます。")[0]
        for p in ("送你5个。",r"给你\V[1]个。",r"给你\V[2]个。<b>"):
            with self.assertRaises(ValueError):
                sr.checked_text(row,p)

    def test_address_style_is_observation_only_unique_faces_only(self):
        state=self.game([speech("ユナ","レン様、行きましょう。",face="A")+
                         speech("ユナ","レン様、気をつけて。",face="A")+
                         speech("ユナ","レン様、戻りました。",face="A")],
            {"レン様、行きましょう。":"莲大人，走吧。","レン様、気をつけて。":"莲妹妹，小心啊。",
             "レン様、戻りました。":"莲大人，我回来了。"})
        report=sr.analyze(state)
        row=self.by_source(report,"レン様、気をつけて。")[0]
        self.assertIn(sc.FORM,row["flags"])
        self.assertIn("莲大人",str(sr._evidence(row)))
        self.assertFalse(sr.auto_evidence(row,"莲大人，注意。"))
        self.assertEqual(report["relations"][0]["translations"],{"莲大人":2,"莲妹妹":1})
        voices={"声です。":[{"kind":"message","file":"x","owner":"m","index":0,"speaker":"同名","count":1,"face":["A",1]}],
                "出ます。":[{"kind":"message","file":"x","owner":"m","index":2,"speaker":"同名","count":1,"face":["B",1]}]}
        ctx={k:{} for k in voices}
        self.assertEqual(sc.enrich(ctx,voices)["voices"],[])
        self.assertFalse(any(ctx.values()))

    def test_opposite_new_cases_and_unchanged_nouns(self):
        state=self.game([speech("ユナ",s) for s in ("僕は走らない。","隊長、私が行きます。","薬を捨てずに持ち帰る。",
                                                    "ユナは本をレンに渡した。","東京に向かう。")],
            {"僕は走らない。":"我会跑。","隊長、私が行きます。":"队长要去。","薬を捨てずに持ち帰る。":"丢掉药。",
             "ユナは本をレンに渡した。":"莲把书交给了优娜。","東京に向かう。":"朝西京走。"})
        report=sr.analyze(state)
        for src,proper,bad in (("僕は走らない。","我不会跑。","你不会跑。"),
                              ("隊長、私が行きます。","队长，我要去。","老师，我要去。"),
                              ("薬を捨てずに持ち帰る。","把药带回去，不要丢掉。","把钱带回去，不要丢掉。"),
                              ("ユナは本をレンに渡した。","优娜把书交给了莲。","优娜把剑交给了莲。")):
            row=self.by_source(report,src)[0]
            self.assertTrue(row["flags"],src)
            self.assertTrue(sr.auto_evidence(row,proper),src)
            self.assertFalse(sr.auto_evidence(row,bad),src)
        row=self.by_source(report,"東京に向かう。")[0]
        self.assertFalse(sr.auto_evidence(row,"朝东京走。"))
        self.assertNotIn(sc.DIRECTION,row["flags"])
        self.assertNotIn(sc.PERSON,sc.flags("お姉ちゃん、僕が迎えに行く。","姐姐，我去接你。"))
        self.assertNotIn(sc.NEGATIVE,sc.flags("走らずに歩く。","慢慢走，不要跑。"))
        self.assertNotIn(sc.NEGATIVE,sc.flags("寝ずに働きます。","通宵工作。"))
        row=self.by_source(report,"隊長、私が行きます。")[0]
        self.assertTrue(sr.auto_evidence(row,"队长，我要去。"))
        self.assertFalse(sr.auto_evidence(row,"队长，我先去。"))
        self.assertFalse(sr.auto_evidence(row,"队长，你要去。"))

    def test_cannot_auto_adopt_an_unconfirmed_model_guess(self):
        state=self.base()
        report=sr.analyze(state)
        row=self.by_source(report,"北へ進んでください。")[0]
        reply={"L1":{"reason":"原文说北方。","verdict":"change","proposal":"请往北走。"}}
        result=sr.review(state,report,Session(json.dumps(reply)),ids=[row["id"]])
        self.assertEqual(result[0]["verdict"],"uncertain")
        self.assertFalse(result[0]["auto"])

    def test_first_label_is_always_first_and_exact_text_must_agree_with_the_vote(self):
        from unittest.mock import Mock
        from vision_service import IncompleteReply
        state=self.base()
        report=sr.analyze(state)
        original=self.by_source(report,"北へ進んでください。")[0]
        for digit,winner in (("0","乙"),("f","甲")):
            row=dict(original,signature="0"*63+digit)
            old=row["translation"]
            new="请往北走。"
            model=Mock()
            conflict=json.dumps(dict(best=winner,quote=old,reason="选项顺序不符。"))
            ok=json.dumps(dict(best=winner,quote=new,reason="北方正确。"))
            model.ask.side_effect=[conflict,ok]
            self.assertTrue(sr._challenge(row,new,model))
            self.assertEqual(model.ask.call_count,2)
            for call in model.ask.call_args_list:
                q=call.args[0]
                self.assertLess(q.index('"甲":'),q.index('"乙":'))
                self.assertIn('"'+winner+'":"'+new+'"',q)
            model.ask.side_effect=[conflict,conflict]
            with self.assertRaises(IncompleteReply):
                sr._challenge(row,new,model)
            other="乙" if winner=="甲" else "甲"
            model.ask.side_effect=[json.dumps(dict(best=other,quote=old,reason="保留。"))]
            self.assertFalse(sr._challenge(row,new,model))
            model.ask.side_effect=[json.dumps(dict(best="待核",quote="",reason="不能判断。"))]
            self.assertFalse(sr._challenge(row,new,model))
        for a,b in (("语"*200+"西","语"*200+"东"),("语"*200,"语"*200+"好"),("甲","甲"+"字"*1800)):
            samples=sr._contrast_quotes({"甲":a,"乙":b})
            self.assertNotEqual(samples["甲"],samples["乙"])
            for name,value in (("甲",a),("乙",b)):
                self.assertTrue(samples[name] and samples[name] in value)
                self.assertLessEqual(len(samples[name]),96)

    def test_truncated_contrast_retries_once_then_remains_pending(self):
        from unittest.mock import Mock
        import vision_service as vs
        state=self.base()
        report=sr.analyze(state)
        row=self.by_source(report,"北へ進んでください。")[0]
        key=row["id"]
        primary=json.dumps({"L1":dict(verdict="change",reason="方向错了",proposal="请往北走。")})
        winner="甲" if int(row["signature"][-1],16)%2 else "乙"
        valid=json.dumps(dict(reason="北方正确。",best=winner,quote="请往北走。"))
        truncated=getattr(vs,"IncompleteReply",ValueError)("回答中断或截断，未作完整结果。")
        for bad in (truncated,'{"best":"甲"','{"best":"甲","best":"乙","reason":"重复"}',json.dumps(dict(reason="",best=winner))):
            m=Mock()
            m.ask.side_effect=[primary,bad,valid]
            answer,=sr.review(state,report,m,ids=[key])
            self.assertTrue(answer["auto"],answer)
            self.assertEqual(len(m.ask.call_args_list),3)
            self.assertNotEqual(m.ask.call_args_list[1].args[0],m.ask.call_args_list[2].args[0])
            m.ask.side_effect=[primary,bad,truncated]
            answer,=sr.review(state,report,m,ids=[key])
            self.assertEqual(answer["verdict"],"error")
            self.assertFalse(answer["proposal"])
            sr.save_results(state,report,[answer])
            self.assertIn(key,sr.pending(report,sr.saved(state,report)))
        m=Mock()
        m.ask.side_effect=[primary,vs.Cancelled()]
        with self.assertRaises(vs.Cancelled):
            sr.review(state,report,m,ids=[key])
        self.assertEqual(m.ask.call_count,2)


if __name__=="__main__":
    unittest.main()

