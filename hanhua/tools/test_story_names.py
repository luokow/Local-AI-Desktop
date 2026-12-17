"""Use actual static Japanese captions, not guessed gender or variable names."""
from pathlib import Path
import json
import tempfile
import unittest

import renpy_text as rp
import story_formats as fmt
import story_external as ext
import story_review as sr
import story_window as ui


class Captions(unittest.TestCase):
    def test_windows_newlines_and_duplicate_narrator_definition(self):
        import story_names as names
        definitions={}
        names.declaration("define note = Character(None, kind=nvl)\r\n",definitions)
        self.assertEqual("",definitions["note"])
        names.declaration("define note = Character(compute())\n",definitions)
        self.assertIsNone(definitions["note"])

    def test_narrative_name_split_is_advisory_and_ignores_different_predicates(self):
        import story_names as names
        def check(zh,*,ambiguous=False,speaker="",jp="高田さくら"):
            rows=[dict(kind="message",format="rpy",source="{cps=20}"+jp+"は"+action+"。{/cps}",
                       translation="{cps=20}"+line,ambiguous=ambiguous,speaker=speaker,place=str(n))
                  for n,(action,line) in enumerate(zip(("歩いた","笑った","振り返った","待った"),zh))]
            names.renpy_spelling_conflicts(rows)
            return [r for r in rows if r.get("spelling_conflict")]
        split=["高田樱走了。","高田樱笑了。","高田小樱回头了。","高田樱在等。"]
        found=check(split)
        self.assertEqual(4,len(found))
        self.assertTrue(all(not r["auto_allowed"] and not r["name_hints"]["高田さくら"] for r in found))
        self.assertFalse(check([s.replace("小樱","樱") for s in split]))
        self.assertFalse(check(["高田樱奔向远方。","高田樱静静微笑。","高田樱抬头。","她在等。"]))
        self.assertFalse(check(split,ambiguous=True))
        self.assertFalse(check(split[:2]))
        self.assertFalse(check(split,speaker="speaker"))
        self.assertFalse(check(split,jp="夕暮れ"))

    def sample(self,defs='',extra="",manual=False):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name).resolve()
        src,dst=base/'jp',base/'zh'
        pairs=[("エリカは階段を登った。","绘里香走上楼梯。"),
               ("エリカが窓を閉める。","绘里香关窗。"),
               ("そのとき、エリカの話が聞こえた。","这时传来了艾丽卡说话的声音。"),
               ("エリカはうなずいた。","她点了点头。"),
               ("今日はもう帰るね。","我今天先回去啦。"),
               ("ふわりと雲が流れた。","白云轻轻飘过。")]
        story="label s:\n"+''.join('    '+('e' if i==4 else 'n')+' '+rp._quote(x)+'\n' for i,(x,_) in enumerate(pairs))+"    return\n"
        for x in src,dst:
            (x/'game').mkdir(parents=True)
            (x/'game/cast.rpy').write_text(defs+'\n'+extra,'utf-8')
            (x/'game/scene.rpy').write_text(story,'utf-8')
        rp.write_translation(dst,dict(pairs))
        info=dict(schema_version=1,items=[dict(source=s,translation=z) for s,z in pairs],story=fmt.renpy_receipt(src,manual=manual))
        (dst/fmt.MANIFEST).write_text(json.dumps(info),'utf-8')
        state=ext.open_state('renpy',src,dst,work_root=base/'w')
        return sr.analyze(state,terms={})

    def test_declared_caption_cross_file_and_variant_remain_advisory(self):
        report=self.sample("define e = Character('エリカ', color='#555')\ndefine f = Character('ふわり')")
        a,b,c,d,e,f=report['rows']
        self.assertEqual((e['speaker'],e['label']),('e','エリカ'))
        self.assertIn('エリカ',str(ui.people(report,'エリカ')))
        self.assertIn('エリカ',str(sr._evidence(e)))
        self.assertNotIn('人名译法',sr._evidence(e))
        self.assertIn('エリカ',str(ui._context(c)))
        self.assertIn('绘里香',str(ui._context(c)))
        self.assertTrue(any("译名" in x for x in c['flags']))
        self.assertTrue(all(not any('译名' in x for x in r['flags']) for r in (a,b,d,e,f)))
        self.assertFalse(c['auto_allowed'])
        self.assertNotIn('name_hints',f)
        self.assertNotIn("艾丽卡",str(sr._evidence(c,current=False).get("角色名线索","")))
        self.assertIn("绘里香",str(sr._evidence(c,current=False)))
        self.assertIn("エリカ",str(d["following"]))
        self.assertNotIn('name_hints',e)

    def test_unresolved_person_is_not_silently_cleared_by_a_generic_keep(self):
        from test_story_semantics import Light
        from test_story_session import Session
        rows=self.sample("define e = Character('エリカ')")['rows']
        item=dict(verdict="keep",reason="含义相符。",proposal="")
        result=sr._evaluate(rows[2],item,Light())
        self.assertEqual((result["verdict"],result["auto"],result["proposal"]),("uncertain",False,""))
        self.assertIn("绘里香",result["reason"])
        self.assertEqual(sr._evaluate(rows[2],item,Session())["verdict"],"keep")
        self.assertEqual(sr._evaluate(rows[3],item,Light())["verdict"],"keep")

    def test_second_sentence_is_independent_support_but_not_a_different_clause(self):
        import story_names
        rows=[dict(source=s,translation=z,format="rpy",previous=[],following=[],kind="message",speaker="n")
              for s,z in [("雨が止んだ。カナは本を開いた。","雨停了。佳奈翻开书。"),
                          ("カナが笑った。","佳奈笑了。"),("私の名前はカナ。","我叫小花。"),
                          ("風が吹く。カナは帰った。","风起了，小花回家了。")]]
        story_names.annotate(rows,{"k":"カナ"})
        self.assertEqual(rows[2]["name_hints"],{"カナ":"佳奈"})
        self.assertTrue(rows[2]["name_check"])
        self.assertFalse(rows[0].get("name_check"))
        self.assertEqual(rows[0]["name_hints"],{"カナ":""})

    def test_no_inference_from_placeholder_dynamic_alias_or_ambiguous_caption(self):
        simple="define e = Character('エリカ')"
        for defs in ["define e = Character(name)", "define e = Character('[who]')",
                     "define e = Character('エリカ', dynamic=True)",
                     "define e = Character('???')", "define e = Character('')",
                     simple+"\ndefine e = Character('サクラ')",simple+"\ndefine e = someone",
                     simple+"\ndefine a = Character('エリカ')",
                     "define e = Character('エリカ', color=make_color())"]:
            with self.subTest(defs=defs):
                rows=self.sample(defs)["rows"]
                self.assertEqual(rows[4]["label"],"e")
                self.assertFalse(any(r.get("name_hints") for r in rows))

    def test_caption_evidence_never_overrides_a_manual_translation(self):
        report=self.sample("define e = Character('エリカ')",manual=True)
        self.assertTrue(all(r["protected"] and not r["auto_allowed"] for r in report["rows"]))
        self.assertEqual(report["counts"]["priority"],0)
