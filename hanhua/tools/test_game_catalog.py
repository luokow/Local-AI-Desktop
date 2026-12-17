from __future__ import annotations
import json
import tempfile
import unittest
from pathlib import Path
import game_catalog

class GameCatalogTests(unittest.TestCase):
    def test_binds_name_to_its_id_description_trait_and_icon(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); (root/'System.json').write_text(json.dumps({'equipTypes':['','装饰品'],'armorTypes':['','轻甲'],'terms':{'params':['','','命中率']}},ensure_ascii=False),encoding='utf8')
            (root/'Armors.json').write_text(json.dumps([None,{'id':1,'name':'カタログ名','description':'命中率を上げる装飾品。','etypeId':1,'atypeId':1,'iconIndex':7,'traits':[{'code':22,'dataId':0,'value':.5}]}],ensure_ascii=False),encoding='utf8')
            context=game_catalog.context_for(game_catalog.build_catalog(root),'カタログ名',[{'kind':'db','file':'Armors.json','id':1,'field':'name'}])
            self.assertEqual(context['evidence']['id'],1); self.assertIn('命中率を上げる装飾品。',context['context']); self.assertIn('附加 命中率 +0.5',context['context']); self.assertIn('iconIndex=7',context['context'])
            self.assertEqual(game_catalog.candidate_terms(game_catalog.build_catalog(root))[0]['source'],'カタログ名')
    def test_same_source_in_two_objects_is_not_merged(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); (root/'Items.json').write_text(json.dumps([None,{'id':1,'name':'同名','description':'A'},{'id':2,'name':'同名','description':'B'}],ensure_ascii=False),encoding='utf8')
            catalog=game_catalog.build_catalog(root); self.assertIsNone(game_catalog.context_for(catalog,'同名',[{'kind':'db','file':'Items.json','id':1,'field':'name'},{'kind':'db','file':'Items.json','id':2,'field':'name'}])); self.assertEqual(game_catalog.candidate_terms(catalog),[])
    def test_short_named_catalog_entry_is_review_candidate_not_verdict(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); (root/'Items.json').write_text(json.dumps([None,{'id':1,'name':'短名','description':'説明'}],ensure_ascii=False),encoding='utf8')
            issues=game_catalog.inspect_translations(game_catalog.build_catalog(root),{'短名':'候选'})
            self.assertIn('短名称需结合用途',issues[0]['tags']); self.assertNotIn('错误',' '.join(issues[0]['tags']))
    def test_term_mismatch_is_specific_but_not_automatic_replacement(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); (root/'Items.json').write_text(json.dumps([None,{'id':1,'name':'道具名','description':'説明'}],ensure_ascii=False),encoding='utf8')
            issues=game_catalog.inspect_translations(game_catalog.build_catalog(root),{'道具名':'甲'},terms={'道具名':'乙'})
            self.assertIn('未采用任务术语',issues[0]['tags']); self.assertEqual(issues[0]['translation'],'甲')
    def test_person_shaped_label_for_an_object_is_high_priority_without_a_fixed_answer(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); (root/'Armors.json').write_text(json.dumps([None,{'id':1,'name':'物品名','description':'説明','traits':[]}],ensure_ascii=False),encoding='utf8')
            issue=game_catalog.inspect_translations(game_catalog.build_catalog(root),{'物品名':'见证者'})[0]
            self.assertIn('名称与用途待核',issue['tags']); self.assertEqual(issue['priority'],'high')
    def test_descriptor_is_high_only_for_described_object_and_object_name_stays_control(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); (root/'Armors.json').write_text(json.dumps([None,{'id':1,'name':'甲名','description':'説明'},{'id':2,'name':'乙名','description':'説明'}],ensure_ascii=False),encoding='utf8')
            catalog=game_catalog.build_catalog(root)
            issues={x['source']:x for x in game_catalog.inspect_translations(catalog,{'甲名':'壮观','乙名':'精致的护符'})}
            self.assertEqual(issues['甲名']['priority'],'high'); self.assertNotIn('名称与用途待核',issues['乙名']['tags'])
    def test_trait_index_spaces_keep_zero_valid_and_separate(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); (root/'System.json').write_text(json.dumps({'terms':{'params':['最大HP']}},ensure_ascii=False),encoding='utf8')
            (root/'Armors.json').write_text(json.dumps([None,{'id':1,'name':'甲名','description':'説明','traits':[{'code':21,'dataId':0,'value':1.2},{'code':22,'dataId':0,'value':.5},{'code':23,'dataId':0,'value':.8}]}],ensure_ascii=False),encoding='utf8')
            context=game_catalog.context_for(game_catalog.build_catalog(root),'甲名',[{'kind':'db','file':'Armors.json','id':1,'field':'name'}])['context']
            self.assertIn('参数 最大HP ×1.2',context); self.assertIn('附加 命中率 +0.5',context); self.assertIn('特殊参数 目标率 ×0.8',context)
    def test_json_style_term_rows_are_accepted(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); (root/'Items.json').write_text(json.dumps([None,{'id':1,'name':'道具名','description':'説明'}],ensure_ascii=False),encoding='utf8')
            issue=game_catalog.inspect_translations(game_catalog.build_catalog(root),{'道具名':'甲'},terms=[{'source':'道具名','target':'乙'}])[0]
            self.assertIn('未采用任务术语',issue['tags'])
    def test_historical_armor_examples_are_candidates_without_fixed_replacement(self):
        sample=Path('D:/codex/artifacts/local-ai-delivery-20261207/game/SkillTreeDemo/data')
        if not sample.is_dir(): self.skipTest('historical fixture unavailable')
        catalog=game_catalog.build_catalog(sample)
        issues={x['source']:x for x in game_catalog.inspect_translations(catalog,{'スペクタクル':'壮观','ワーニングベル':'警铃','ガッツリング':'斗志戒指'})}
        self.assertEqual(issues['スペクタクル']['priority'],'high')
        self.assertNotIn('名称与用途待核',issues['ワーニングベル']['tags'])
        self.assertNotIn('名称与用途待核',issues['ガッツリング']['tags'])
        armors={r['name']:r for r in catalog['records'] if r['file']=='Armors.json'}
        self.assertIn('附加 命中率 +0.5',armors['スペクタクル']['traits'])

if __name__ == '__main__': unittest.main()
