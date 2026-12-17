"""Performance is only useful if context and per-location decisions stay intact."""
import copy
import json
from unittest.mock import patch

import story_review as sr
from test_story_review import Fixture,speech
from test_story_session import Session


class RepeatedPassages(Fixture):
    def sample(self):
        a,b,c="雨が降ってきた。","宿へ戻りましょう。","そうですね。"
        scene=speech("ユナ",a)+speech("レン",b)+speech("ユナ",c)
        state=self.game([scene for _ in range(8)],{a:"下雨了。",b:"回旅店吧。",c:"是啊。"})
        return state,sr.analyze(state)

    def test_equivalent_negative_requests_are_not_factual_changes(self):
        # A real local first pass and an independent wording control.
        base=self.sample()[1]["rows"][0]
        for ja,old,new in (("兄さん、まだ行かないで。","哥哥，还不要走。","哥哥，还别走。"),
                           ("絶対に触らないでください！","请千万别碰！","请千万不要碰！")):
            row=dict(base,source=ja,translation=old)
            with patch.object(sr,"_challenge",side_effect=AssertionError("not a semantic edit")):
                answer=sr._evaluate(row,dict(verdict="change",reason="否定",proposal=new),Session())
            self.assertEqual(answer["verdict"],"keep")
        for ja,old,new in (("行かないで。","走吧。","别走。"),("まだ行かないで。","哥哥，不要走。","弟弟，别走。"),
                           ("何も言わないで。","这不一样。","这有区别。"),("離れてください。","请不要走。","请别走。")):
            self.assertFalse(sr.story_contrast.same_request(ja,old,new))

    def test_matching_turns_share_keep_only_within_current_run(self):
        state,report=self.sample()
        model=Session()
        progress=[]
        def save(group,n,t):
            sr.save_results(state,report,group)
            progress.append((n,t))
        results=sr.review(state,report,model,progress=save)
        self.assertLess(len(model.calls),3)
        self.assertEqual(progress[-1],(24,24))
        self.assertEqual([(r["id"],r["signature"]) for r in report["rows"]],
                         [(a["id"],a["signature"]) for a in results])
        self.assertEqual(len(sr.saved(state,report)),24)
        self.assertTrue(all(r["verdict"]=="keep" and not r["auto"] for r in results))
        second=Session()
        sr.review(state,report,second,ids=[results[-1]["id"]])
        self.assertEqual(len(second.calls),1)

    def test_never_substitute_when_a_clue_differs(self):
        state,report=self.sample()
        base=report['rows'][1]
        for field,value in [('translation','去客栈吧。'),('speaker','ユナ'),('kind','choice'),
                ('voice','语气生硬'),('ambiguous_voice',True),('role_terms',{'宿':'驿站'}),
                ('after',['はい','いいえ']),('flags',['称呼待确认']),('character_id','actor 2'),
                ('previous',[dict(base['previous'][0],translation='开始飘雪。')]),
                ('following',[dict(base['following'][0],source='行きたくない。')])]:
            with self.subTest(field=field):
                changed=copy.deepcopy(report)
                changed["rows"][-2][field]=value
                model=Session()
                sr.review(state,changed,model)
                self.assertEqual(len(model.calls),2)
        for field,values in [('previous',[]),('flags',['需核对']),('ambiguous_voice',True),('kind','choice')]:
            with self.subTest(disallow=field):
                modified=copy.deepcopy(report)
                for row in modified['rows']:
                    row[field]=values
                    row['following']=[]
                model=Session()
                sr.review(state,modified,model)
                self.assertEqual(len(model.calls),6)

    def test_uncertain_change_and_failure_are_never_copied(self):
        state,report=self.sample()
        for verdict in ('uncertain','error','change'):
            seen=[]
            def grade(rows,session):
                seen.extend(r['id'] for r in rows)
                return [sr._answer(row,verdict,'单独核对。','不同内容。' if verdict=='change' else '') for row in rows]
            with self.subTest(verdict=verdict),patch.object(sr,'_review_batch',side_effect=grade):
                sr.review(state,report,Session())
                self.assertEqual(seen,[r['id'] for r in report['rows']])

    def test_duplicate_keeps_are_interruptible_and_resumable(self):
        state,report=self.sample()
        saved=[]
        def progress(rows,n,total):
            sr.save_results(state,report,rows)
            saved.append(n)
        def check():
            if len(saved)>=2:raise InterruptedError
        with self.assertRaises(InterruptedError):
            sr.review(state,report,Session(),checkpoint=check,progress=progress)
        left=sr.pending(report,sr.saved(state,report))
        self.assertEqual(len(left),16)
        self.assertEqual([r["id"] for r in sr.review(state,report,Session(),ids=left)],left)

    def test_same_visible_prefix_is_not_an_identical_turn(self):
        state,report=self.sample()
        from story_context import TURN_LIMIT
        for row in report["rows"]:
            for turn in row["previous"]+row["following"]:
                turn["source"]="あ"*TURN_LIMIT
        model=Session()
        sr.review(state,report,model)
        self.assertEqual(len(model.calls),6)

    def test_mixed_first_judgments_do_not_seed_a_keep(self):
        state,report=self.sample()
        rows=[r for r in report["rows"] if r["source"]=="宿へ戻りましょう。"]
        calls=[]
        def grade(batch,session):
            calls.append(len(batch))
            return [sr._answer(row,"uncertain" if i==1 else "keep","复查。") for i,row in enumerate(batch)]
        with patch.object(sr,"_review_batch",side_effect=grade):
            sr.review(state,report,Session(),ids=[r["id"] for r in rows])
        self.assertEqual(calls,[4,4])

class BriefSession(Session):
    brief_review=True
    def __init__(self, *, override='', detailed=None):
        super().__init__()
        self.override=override
        self.detailed=detailed or {}
        self.followups=[]

    def ask(self,prompt,image,**kw):
        if kw["scope"].endswith("-brief"):
            self.calls.append((prompt,kw))
            return self.override or json.dumps({k:{"判断":"一致","改译":""} for k in kw["schema"]["properties"]})
        if kw["stage"]=="校对剧情":
            rows=json.loads(prompt.split('\n')[-1])
            self.followups.extend(r["日文"] for r in rows.values())
            return json.dumps({k:dict(reason="另看实际主语和动作。",verdict="change" if row["日文"] in self.detailed else "keep",
                      proposal=self.detailed.get(row["日文"],"")) for k,row in rows.items()})
        return super().ask(prompt,image,**kw)


class FastContent(Fixture):
    def test_cued_checks_share_one_read_but_a_disagreement_gets_a_full_pass(self):
        table={"今は急がなくていい。":"现在不用着急。","窓を開けないで。":"别开窗。",
               "無理をしなくてもいいよ。":"不必勉强自己。","ここで話してはいけない。":"这里禁止说话。"}
        state=self.game([speech("ユナ",s) for s in table],table)
        rows=sr.analyze(state)["rows"]
        model=BriefSession()
        answers=sr._review_batch(rows,model)
        self.assertEqual([r['id'] for r in rows],[r['id'] for r in answers])
        self.assertTrue(all(x["verdict"]=="keep" and not x["auto"] for x in answers))
        self.assertEqual(len(model.calls),1)
        evidence=json.loads(model.calls[0][0].split('\n')[-1])
        self.assertTrue(all(v.get('句法提示') for v in evidence.values()))
        reply={k:{"判断":"一致","改译":""} for k in evidence}
        reply["L2"]={"判断":"存疑","改译":""}
        second=BriefSession(override=json.dumps(reply))
        sr._review_batch(rows,second)
        self.assertEqual(second.followups,[rows[1]["source"]])

    def test_failed_fast_check_and_explicit_conflicts_cannot_hide_a_risky_row(self):
        table={"今日は無理しなくていい。":"今天不用勉强。","先に帰らないで。":"先别回去。",
               "謝らなくてもいいよ。":"你必须道歉。","ここで降りてはいけない。":"可以在这儿下车。"}
        state=self.game([speech("ユナ",s) for s in table],table)
        rows=sr.analyze(state)["rows"]
        good=BriefSession()
        sr._review_batch(rows,good)
        self.assertEqual(set(good.followups),set(list(table)[2:]))
        broken=BriefSession(override='{}')
        result=sr._review_batch(rows,broken)
        self.assertEqual(set(broken.followups),set(table))
        self.assertFalse(any(a["auto"] for a in result))

    def test_ordinary_rows_stay_brief_and_risky_keeps_get_a_separate_read(self):
        table={"彼は来ない。":"他会来。","君に手紙を送った。":"我给你寄了信。",
               "ミナ『先生、私が鍵を持ちます。』":"米娜说：老师会拿钥匙。",
               "カナは鍵をルナに渡した。":"露娜把钥匙交给了加奈。",
               "窓を開けてから眠った。":"先睡觉再开窗。","町を出る前に買った。":"出城后买的。"}
        state=self.game([speech('ユナ',s) for s in table],table)
        model=BriefSession()
        answers=sr.review(state,sr.analyze(state),model)
        self.assertEqual(set(model.followups),set(table)-{"君に手紙を送った。"})
        self.assertEqual(len(answers),len(table))
        self.assertFalse(any(r['auto'] for r in answers))

    def test_invalid_short_response_is_not_a_cached_keep(self):
        state=self.game([speech("レン","雨だよ。")],{"雨だよ。":"下雨啦。"})
        for raw in ['{}','{"L1":{"判断":"一致","改译":"改了"}}','{"L1":{"判断":"人物","改译":""}}',
                    '{"L1":{"判断":"一致","改译":""},"L1":{"判断":"一致","改译":""}}']:
            with self.subTest(raw=raw):
                model=BriefSession(override=raw)
                row,=sr.review(state,sr.analyze(state),model)
                self.assertEqual(row['verdict'],'error')
                self.assertFalse(row['auto'])

    def test_second_read_needs_independent_agreement_to_change_any_text(self):
        s="彼は来ない。"
        state=self.game([speech("レン",s)],{s:"他会来。"})
        model=BriefSession(detailed={s:"他不会来。"})
        row,=sr.review(state,sr.analyze(state),model)
        self.assertEqual(row['verdict'],'uncertain')
        self.assertFalse(row['auto'])
        self.assertEqual(row['proposal'],'')
        self.assertEqual(model.calls[-1][1]['stage'],'独立复验')
