"""Offline public cases for story checking. Independent assessment is kept outside this tree."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import shutil
import unittest
from unittest.mock import patch

import rm_embed
import rm_text_review as rr
import review_quality


def cmd(code, params=None, indent=0):
    return dict(code=code,parameters=params or [],indent=indent)


def speech(who,text,indent=0,face=""):
    return [cmd(101,[face,0,0,2,who],indent),*[cmd(401,[s],indent) for s in text.split("\n")]]


def selection(target):
    return [cmd(102,[["はい","いいえ"],1,0,2,0]),cmd(402,[0,"はい"]),
            cmd(target,[],1),cmd(0,[],1),cmd(402,[1,"いいえ"]),cmd(0,[],1),cmd(404)]


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.src=root/"原件"
        self.dest=root/"pack"/"游戏-cn"
        self.work=self.dest.parent/"work"/self.dest.name
        self.work.mkdir(parents=True)
        (self.src/"data").mkdir(parents=True)
        env=patch.dict(os.environ,HANHUA_GLOSSARY="")
        env.start()
        self.addCleanup(env.stop)

    @staticmethod
    def put(path, content):
        path.write_text(json.dumps(content,ensure_ascii=False),"utf8")

    def game(self, groups, translations):
        self.put(self.src/"data"/"System.json",dict(gameTitle="雲の街"))
        self.put(self.src/"data"/"Map001.json",dict(events=[None,*[
            dict(id=i+1,pages=[dict(list=seq+[cmd(0)])]) for i,seq in enumerate(groups)]]))
        self.put(self.src/"data"/"Actors.json",[None,dict(id=1,name="ユナ",profile="妹を探す剣士。"),dict(id=2,name="レン")])
        shutil.copytree(self.src,self.dest)
        (self.work/"source.txt").write_text(str(self.src),"utf8")
        (self.dest/"来源.txt").write_text(str(self.src),"utf8")
        items,loc=rm_embed.extract_game(self.src/"data")
        common={"ユナ":"优娜","レン":"莲","妹を探す剣士。":"寻找妹妹的剑士。","はい":"是","いいえ":"否"}
        table={k:translations.get(k,common.get(k,"")) for k in items}
        self.put(self.work/"ManualTransFile.json",table)
        self.put(self.work/"locations.json",dict(locations=loc))
        state=rr.load(self.src,self.dest,self.work)
        state.apply()
        return state

    def base(self):
        who="ユナ"
        return self.game([
          speech(who,"レン様、扉を開けてください。")+speech("レン","ここに入ってはいけません。")
          +speech(who,"レン様、私が戻ります。")+speech(who,"北へ進んでください。"),
          speech(who,"ここへ戻らなければならない。")+speech(who,"この店は安くない。"),
          speech(who,"セーブしますか？")+selection(352),speech(who,"メニューを開きますか？")+selection(351),
          speech(who,r"\V[2]個あげます。")
        ],{"レン様、扉を開けてください。":"莲大人，请打开门。","ここに入ってはいけません。":"可以进入这里。",
           "レン様、私が戻ります。":"莲大人，我会回来的。","北へ進んでください。":"请往南走。",
           "ここへ戻らなければならない。":"必须回来。","この店は安くない。":"这家店很贵。",
           "セーブしますか？":"要存档吗？","メニューを開きますか？":"要打开菜单吗？","はい":"打开菜单",
           r"\V[2]個あげます。":r"送你\V[2]个。"})

    @staticmethod
    def by_source(report, text):
        return [r for r in report["rows"] if r["source"]==text]


class SpeakerWritebackTests(Fixture):
    def test_reopen_rejects_reassigned_line_without_changing_copy_or_locks(self):
        text = "いいです。"
        state = self.game([speech("A", text) + speech("B", text)], {text: ""})
        state.set_translation(text, "可以。", scope="location", location=0)
        state.set_translation(text, "不用了。", scope="location", location=1)
        source = self.src / "data/Map001.json"
        original = json.loads(source.read_text("utf8"))
        original["events"][1]["pages"][0]["list"][2]["parameters"][4] = "D"
        self.put(source, original)

        files = [source, self.dest / "data/Map001.json", self.work / "正文复核.json",
                 self.work / "locations.json", self.work / "ManualTransFile.json"]
        before = [path.read_bytes() for path in files]
        with self.assertRaisesRegex(ValueError, "说话人"):
            rr.main(["--review", str(self.dest), "--work", str(self.work), "--apply"])
        self.assertEqual(before, [path.read_bytes() for path in files])

    def test_saved_caption_and_body_can_both_be_applied_to_the_same_message(self):
        text = "いいです。"
        state = self.game([speech("ユナ", text) + speech("レン", text)], {text: "可以。"})
        state.set_translation("レン", "小莲", scope="location")
        state.set_translation(text, "不用了。", scope="location", location=1)
        rr.load(self.src, self.dest, self.work).apply()
        data = json.loads((self.dest / "data/Map001.json").read_text("utf8"))
        self.assertEqual(data["events"][1]["pages"][0]["list"],
                         speech("优娜", "可以。") + speech("小莲", "不用了。") + [cmd(0)])

    def test_mv_and_unnamed_mz_keep_independent_location_edits(self):
        text = "いいです。"
        mv = [cmd(101, ["Actor1", 0, 0, 2]), cmd(401, [text])]
        state = self.game([mv, speech("", text)], {text: ""})
        state.set_translation(text, "可以。", scope="location", location=0)
        state.set_translation(text, "不用了。", scope="location", location=1)
        rr.load(self.src, self.dest, self.work).apply()
        events = json.loads((self.dest / "data/Map001.json").read_text("utf8"))["events"]
        self.assertEqual([e["pages"][0]["list"][1]["parameters"][0] for e in events[1:]],
                         ["可以。", "不用了。"])


class StoryContextTests(Fixture):
    def test_same_choice_distinct_effects_and_readback(self):
        import story_review as sr
        state=self.base()
        report=sr.analyze(state)
        first,second=self.by_source(report,"はい")
        self.assertIn("操作不符",first["flags"])
        self.assertNotIn("操作不符",second["flags"])
        self.assertEqual((first["action_label"],second["action_label"]),("打开存档","打开菜单"))
        self.assertNotEqual(first["id"],second["id"])
        self.assertEqual(len(report["rows"]),sum(r["kind"] in ("message","choice","scroll") for r in state.rows()))
        self.assertFalse([r for r in self.by_source(report,"いいえ") if r["flags"]])
        self.assertEqual(review_quality.inspect_game(state)["counts"]["剧情方向待核"],1)

    def test_first_pass_and_review_observe_real_speaker_boundaries(self):
        import story_review as sr
        import story_context as sc
        state=self.base()
        report=sr.analyze(state)
        row=self.by_source(report,"ここに入ってはいけません。")[0]
        self.assertEqual(row["previous"][0]["speaker"],"ユナ")
        self.assertEqual(row["following"][0]["speaker"],"ユナ")
        self.assertEqual(row["previous"][0]["translation"],"莲大人，请打开门。")
        self.assertIn("剧情否定待核",row["flags"])
        self.assertEqual(self.by_source(report,"ここへ戻らなければならない。")[0]["previous"],[])
        for src in ("ここへ戻らなければならない。","この店は安くない。"):
            self.assertFalse(self.by_source(report,src)[0]["flags"],src)
        self.assertTrue(any("レン様"==r["form"] and r["count"]==2 and r["speaker"]=="ユナ" for r in report["relations"]))
        contexts={src:{} for src in state.locations}
        sc.enrich(contexts,state.locations)
        self.assertIn("レン様",json.dumps(contexts["レン様、私が戻ります。"],ensure_ascii=False))
        self.assertNotIn("对话线索",contexts["はい"])

    def test_no_context_across_branch_jump_or_unnamed_sender(self):
        import story_review as sr
        state=self.game([speech("ユナ","待って。")+[cmd(111,[0,1,0])]+speech("レン","誰だ？",1)
                         +[cmd(411)]+speech("レン","あの人だ。",1)+[cmd(412)]+speech("","行こう。")],
                        {"待って。":"等等。","誰だ？":"谁？","あの人だ。":"是那个人。","行こう。":"走吧。"})
        report=sr.analyze(state)
        for r in report["rows"]:
            self.assertFalse(r["previous"] or r["following"])
        self.assertFalse([v for v in report["voices"] if not v["speaker"]])

    def test_locks_edits_and_explicit_terms_not_offered_to_model(self):
        import story_review as sr
        st=self.base()
        st.set_translation("北へ進んでください。","向南走。",scope="location",lock=False)
        st.keep_here("ここに入ってはいけません。")
        st.set_translation("この店は安くない。","这家不便宜。")
        with patch.dict(os.environ,HANHUA_GLOSSARY="セーブ=存档"):
            report=sr.analyze(st)
        for src in ("北へ進んでください。","ここに入ってはいけません。","この店は安くない。","セーブしますか？"):
            self.assertTrue(self.by_source(report,src)[0]["protected"],src)
        self.assertFalse(self.by_source(report,"メニューを開きますか？")[0]["protected"])

    def test_contradiction_or_direction_not_mere_literal_negative(self):
        import story_context as sc
        cases=[("みんなは来ませんでした。","大家都来了。","剧情否定待核"),
               ("薬を渡さないでください。","请把药交给他。","剧情否定待核"),
               ("橋を渡って左に曲がって。","过桥右转。","剧情方向待核"),
               ("彼女が持っているんだ。","在他手里。","指代待核"),
               ("兄さん、助けて！","妹妹，救救我！","称呼待核")]
        for source,translation,expected in cases:
            self.assertIn(expected,sc.flags(source,translation),source)
        for source,translation in [("出ていかないといけない。","我得出门了。"),
                                   ("来ないわけではない。","他也会来的。"),
                                   ("これでいいんじゃない？","这样就行吧？"),
                                   ("私の右手を見て。","看看我的右手。"),
                                   ("北でも南でもいいよ。","往北往南都行。"),
                                   ("きれいじゃありませんか？","真漂亮呀！"),
                                   ("何もない。","空空如也。"),("申し出を断る","拒绝提议"),
                                   ("申し出を断らない。","不会拒绝提议。"),
                                   ("今は受け入れられません。","现在不能接受。")]:
            self.assertEqual(sc.flags(source,translation),[],source)


if __name__=="__main__":
    unittest.main()

