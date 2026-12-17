"""Public regression for ambiguity, actual readback, model suggestions and protected edits."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import rm_embed
import rm_text_review
import review_quality


class TestAdvisor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.source, self.dest, self.work = (root / v for v in ('source', 'copy', 'work'))
        self.work.mkdir()
        self.data = self.source / 'data'
        self.data.mkdir(parents=True)
        self.bad, self.control = 'スペクタクル', 'ワーニングベル'
        self.rows = [None,
                     dict(id=1, name=self.bad, description='【装飾品】命中率を上げる装飾品。', etypeId=1,
                          iconIndex=17, traits=[dict(code=22, dataId=0, value=0.5)]),
                     dict(id=2, name=self.control, description='不意打ちを防ぐ装飾品。', etypeId=1,
                          iconIndex=20, traits=[])]
        self.put(self.data/'Armors.json', self.rows)
        self.put(self.data/'System.json', dict(gameTitle='Demo', equipTypes=['','装飾品']))
        shutil.copytree(self.source, self.dest)
        (self.dest/'来源.txt').write_text(str(self.source), 'utf8')
        (self.work/'source.txt').write_text(str(self.source), 'utf8')
        en = patch.dict(os.environ, HANHUA_GLOSSARY='')
        en.start()
        self.addCleanup(en.stop)
        items, loc = rm_embed.extract_game(self.data)
        self.trans = {self.bad:'壮观', self.control:'警铃', self.rows[1]['description']:'【饰品】提高命中率的饰品。',
                      self.rows[2]['description']:'防止偷袭的饰品。'}
        self.put(self.work/'ManualTransFile.json', self.trans)
        self.put(self.work/'locations.json', {'locations':loc})
        self.st = rm_text_review.load(self.source, self.dest, self.work)
        self.st.apply()

    @staticmethod
    def put(path, data):
        path.write_text(json.dumps(data, ensure_ascii=False),'utf8')

    def test_description_is_not_itself_an_abstract_label(self):
        import game_catalog
        self.assertFalse(game_catalog._looks_descriptive("风的祝福"))
        self.assertTrue(game_catalog._looks_descriptive("警告"))
        self.assertFalse(game_catalog._looks_descriptive("警告之铃"))

    def test_independent_read_without_an_icon_does_not_show_a_suspect_old_name(self):
        import game_advisor as ga
        entry = next(e for e in ga.entries(self.st) if e['source']==self.bad)
        class Session:
            def ask(me, prompt, image, **kwargs):
                self.assertNotIn('壮观',prompt)
                return json.dumps(dict(verdict='uncertain', name='', reason='用途未能确定物件'))
        self.assertEqual(ga.review_one(self.st,entry,Session())['proposal'],'')

    def test_term_in_dialogue_is_bounded_and_yields_to_a_user_term(self):
        import game_advisor as ga
        name='エリクサー'
        ctx={name:dict(term_candidate=True)}
        data={name:'灵药'}
        src='このエリクサーを使いますか？'
        self.assertIn('灵药',ga.batch_reference(data,ctx,[src],''))
        self.assertEqual('',ga.batch_reference(data,ctx,['スーパーエリクサーを得た'],''))
        self.assertEqual('エリクサー=万能药',ga.batch_reference(data,ctx,[src],'エリクサー=万能药'))

    def test_actual_name_conflict_reaches_review_and_readback(self):
        issues = review_quality.inspect_game(self.st)['issues']
        self.assertEqual([self.bad], [r['source'] for r in issues if r['kind']=='名称与用途待核'])
        self.assertEqual([self.bad], [r['source'] for r in self.st.rows(problems_only=True)
                                     if '名称与用途待核' in r['warnings']])
        self.st.set_translation(self.bad, '眼镜', scope='location')
        self.st.apply()
        self.assertFalse([r for r in review_quality.inspect_game(self.st)['issues']
                          if r['kind']=='名称与用途待核'])

    def test_retry_when_reason_understands_object_but_model_gives_english(self):
        import game_advisor as ga
        entry = next(e for e in ga.entries(self.st) if e['source']==self.bad)
        responses = iter(["Spectacle","眼镜"])
        class Session:
            def ask(me, prompt, image, **kwargs):
                return json.dumps(dict(verdict="change",name=next(responses),reason="用途与图标相符"))
        self.assertEqual(ga.review_one(self.st,entry,Session())["proposal"],"眼镜")
        self.assertEqual(self.st.translations[self.bad],"壮观")

    def test_existing_edits_are_not_candidates(self):
        import game_advisor as ga
        self.st.set_translation(self.bad,'星光之镜',scope='location',lock=False)
        self.st.keep(self.control)
        self.assertFalse([r for r in ga.entries(self.st) if r['editable']])

    def test_stale_model_reply_cannot_replace_anything(self):
        import game_advisor as ga
        entry = next(e for e in ga.entries(self.st) if e['source']==self.bad)
        candidate = dict(entry, proposal='眼镜')
        self.st.set_translation(self.bad,'猎手镜',scope='location')
        with self.assertRaises(ValueError):
            ga.accept(self.st,candidate)
        actual = next(r for r in self.st.rows() if r['source']==self.bad)
        self.assertEqual(actual['translation'],'猎手镜')

    def test_model_suggestion_requires_confirmation_and_is_local(self):
        import game_advisor as ga
        candidate = next(e for e in ga.entries(self.st) if e['source']==self.bad)
        original = (self.data/'Armors.json').read_bytes()
        class Session:
            def ask(me, prompt, image, **kwargs):
                self.assertIn('命中率',prompt)
                return json.dumps(dict(verdict='change',name='眼镜',reason='符合命中率饰品的用途'))
        result = ga.review_one(self.st,candidate,Session())
        self.assertEqual(result['proposal'],'眼镜')
        self.assertEqual(self.st.translations[self.bad],'壮观')
        ga.accept(self.st,result)
        self.st.apply()
        actual = json.loads((self.dest/'data/Armors.json').read_text('utf8'))
        self.assertEqual([o['name'] for o in actual[1:]],['眼镜','警铃'])
        self.assertEqual((self.data/'Armors.json').read_bytes(),original)
        self.st.revert(self.bad,scope='location',location=0)
        self.st.apply()
        self.assertEqual(json.loads((self.dest/'data/Armors.json').read_text('utf8'))[1]['name'],'壮观')

