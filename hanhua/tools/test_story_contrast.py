"""Safety contracts for paired actions, antecedents and assignments."""
import json
import unittest
from unittest.mock import Mock
import story_context as sc
import story_review as sr
from test_story_review import Fixture, speech


class Contrasts(Fixture):
    def sample(self, triples):
        state=self.game([speech("ユナ",s) for s,_,_ in triples],{s:t for s,t,_ in triples})
        report=sr.analyze(state)
        return [self.by_source(report,s)[0] for s,_,_ in triples]

    def test_missing_followup_needs_separate_literal_evidence(self):
        pairs=[
            ("ナオは橋を渡らず川沿いを歩いた。","奈绪穿过桥走了。","奈绪没有过桥，沿着河走了。"),
            ("エマは弟の絵を破らず机にしまった。","艾玛撕碎弟弟的画。","艾玛没有撕碎弟弟的画，而是收进了桌子里。"),
            ("マヤは門を開けず川沿いを走った。","玛雅打开门跑了。","玛雅没有打开门，沿河跑了。"),
            ("リサは日記を捨てず箱にしまった。","莉莎扔掉日记。","莉莎没有扔掉日记，而是收进了箱子里。"),
        ]
        facts=[("ナオ","过桥","沿河走"),("エマ","撕弟弟的画","收进桌子里"),
               ("マヤ","开门","沿河跑"),("リサ","扔日记","收进箱子里")]
        for row,(src,old,new),(actor,denied,done) in zip(self.sample(pairs),pairs,facts):
            witness=dict(actor=actor,denied=denied,done=done)
            self.assertFalse(sr.auto_evidence(row,new))
            self.assertTrue(sr.auto_evidence(row,new,witness=witness),src)
            for bad in (dict(witness,actor="別人"),dict(witness,done="回家"),dict(witness,denied="送信"),{},None,
                        dict(witness,done=done+"然后回家"),dict(witness,extra="出错")):
                self.assertFalse(sr.auto_evidence(row,new,witness=bad),bad)
            for wrong in (new[1:],new+"而且很开心。",new.replace("河","海"),new.replace("弟弟","妹妹"),
                          new.replace("桌子","盒子"),new.replace("箱子","火炉"),new.replace("门","窗")):
                if wrong!=new:self.assertFalse(sr.auto_evidence(row,wrong,witness=witness),wrong)
            extended=dict(row,translation=old[:-1]+"并叫了哥哥。")
            self.assertFalse(sr.auto_evidence(extended,new,witness=witness))
            model=Mock()
            winner="甲" if int(row["signature"][-1],16)%2 else "乙"
            model.ask.side_effect=[json.dumps(dict(reason="与原句一致",best=winner,quote=new)),json.dumps(witness)]
            answer=sr._evaluate(row,dict(verdict="change",reason="漏掉后一个动作。",proposal=new),model)
            self.assertTrue(answer["auto"],answer)
            prompt=model.ask.call_args_list[-1].args[0]
            self.assertIn(src,prompt)
            self.assertNotIn(old,prompt)
            self.assertNotIn(new,prompt)
            model.ask.side_effect=[json.dumps(dict(reason="与原句一致",best=winner,quote=new)),"not json"]
            unsure=sr._evaluate(row,dict(verdict="change",reason="漏掉后一个动作。",proposal=new),model)
            self.assertFalse(unsure["auto"])
            self.assertEqual(unsure["proposal"],new)

    def test_source_grounded_wording_only_preserves_same_location_and_object(self):
        cases=[
            ("アヤは門を閉めず川沿いを歩いた。","绫关上门走了。","绫没有关上门，沿着河走了。"),
            ("ユリは手紙を破らず箱にしまった。","百合撕碎信。","百合没有撕碎信，而是收进盒子里。"),
            ("ミナはお金を捨てず店に戻った。","美娜丢掉钱。","美娜没有丢掉钱，而是回到店里。"),
        ]
        facts=[("アヤ","关门","沿川走"),("ユリ","撕坏信","收进盒子里"),("ミナ","扔掉钱","回到店里")]
        for row,(s,old,new),(actor,denied,done) in zip(self.sample(cases),cases,facts):
            w=dict(actor=actor,denied=denied,done=done)
            self.assertTrue(sr.auto_evidence(row,new,witness=w),s)
            for wrong in (dict(w,done=done.replace("川","海")),dict(w,denied=denied.replace("信","画")),
                          dict(w,done=done.replace("店","车站")),dict(w,denied=denied.replace("钱","伞"))):
                if wrong!=w:self.assertFalse(sr.auto_evidence(row,new,witness=wrong),wrong)
            for bad in (new.replace("河","海"),new.replace("撕碎","撕坏"),new.replace("钱","伞")):
                if bad!=new:self.assertFalse(sr.auto_evidence(row,bad,witness=w),bad)

    def test_guard_keeps_each_side_of_a_condition(self):
        valid=[
            ("地図がないので北へは向かわない。","因为没有地图，所以向北走。","因为没有地图，所以不往北走。"),
            ("お金がないから町に行きません。","因为没钱，所以去镇上。","因为没钱，所以不去镇上。"),
            ("雨が止むまで市場を出ない。","雨停前离开市场。","雨停前不出市场。"),
            ("先生が来るまで部屋を出ません。","老师来之前走出房间。","老师来之前不离开房间。"),
        ]
        for row,(source,old,good) in zip(self.sample(valid),valid):
            self.assertIn(sc.NEGATIVE,row["flags"],source)
            self.assertTrue(sr.auto_evidence(row,good),source)
            self.assertFalse(sc.flags(source,good),source)
            for bad in (old,good.replace("前不","不前"),good.replace("地图","食物"),good.replace("房间","旅店"),
                        good.replace("北","南"),good.replace("没钱","有钱"),good.replace("不去","不会卖掉")):
                if bad!=good:
                    self.assertFalse(sr.auto_evidence(row,bad),(source,bad))
        for s,t in (("雨が止むまで市場を出ない。","雨停前别出市场。"),
                    ("地図がないので北へ向かわない。","我没有地图，便没往北走。"),
                    ("雨が降るので今日は早く帰らなければならない。","因为下雨，所以今天得早点回家。")):
            self.assertNotIn(sc.NEGATIVE,sc.flags(s,t))

    def test_two_explicit_roles_swap_actions_without_swapping_dialogue_labels(self):
        cases=[
            ("船長『君たちは先に戻れ。私は残る。』","船长说：你们留下，我先回去。","船长说：你们先回去。我留下。"),
            ("店長「お前は待て。俺が先に行く。」","店长说：你先去，我等。","店长说：你等，我先去。"),
            ("あんたは残れ。僕が帰る。","你回去，我留下。","你留下，我回去。"),
        ]
        for row,(s,t,good) in zip(self.sample(cases),cases):
            self.assertTrue(sr.auto_evidence(row,good),s)
            for bad in (good.replace("先","再"),good.replace("说","喊"),good.replace("船长","店长"),good.replace("我","她"),
                        good.replace("你们","你"),good.replace("留","坐"),good.replace("等","回来"),good+"我去找他。"):
                if bad!=good:self.assertFalse(sr.auto_evidence(row,bad),bad)
            for src in (s.replace("先に","後で"),s.replace("私は","彼は"),s.replace("待て","待つな"),s.replace("残れ","来い")):
                if src!=s:self.assertFalse(sr.auto_evidence(dict(row,source=src),good),src)

    def test_sequence_changes_only_first_predicate(self):
        cases=[
            ("薬を飲まないで傷を洗う。","吃药后清洗伤口。","不吃药，清洗伤口。"),
            ("扉を開けずに地図を見る。","打开门后查看地图。","不打开门，查看地图。"),
            ("火を消してから進む","点燃火焰后前进","灭火后前进"),
            ("明かりをつけてから本を読む。","关灯后读书。","开灯后读书。"),
            ("窓を閉めてから寝る。","打开窗户后睡觉。","关上窗户后睡觉。"),
        ]
        for row,(src,old,new) in zip(self.sample(cases),cases):
            self.assertTrue(sr.auto_evidence(row,new),src)
            for bad in (new+"再去找他。",new.replace("伤口","头发"),new.replace("窗","门"),new.replace("读书","睡觉"),
                        new.replace("前进","回家"),new.replace("灯","火"),new.replace("不打开","不要打碎")):
                if bad!=new:self.assertFalse(sr.auto_evidence(row,bad),bad)
            self.assertFalse(sr.auto_evidence(dict(row,ambiguous_voice=True),new))
            self.assertFalse(sr.auto_evidence(dict(row,protected=True),new))
        for src,old,new in (("薬を飲んで傷を洗う。","吃药后清洗伤口。","不吃药，清洗伤口。"),
                            ("火を消さずに戻る","点燃火焰后回去","灭火后回去"),
                            ("火を消してから進まない","点燃火焰后前进","灭火后前进"),
                            ("窓を開けてから寝る。","打开窗户后睡觉。","关上窗户后睡觉。")):
            self.assertFalse(sr.auto_evidence(dict(row,source=src,translation=old,flags=sc.flags(src,old)),new),src)

