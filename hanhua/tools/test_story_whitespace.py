"""Engine reads may trim a line before splitting its key."""
import unittest
import tempfile
from pathlib import Path

import story_external as ext
import story_review as sr
import unity_xuat as xu


class EngineReadback(unittest.TestCase):
    def test_read_only_dictionary_entries_are_checked_without_decoding_unrelated_values(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            top=Path(temp).resolve()
            source=top/"game"
            table=xu.text_dir(source)
            table.mkdir(parents=True)
            (source/"Day_Data").mkdir()
            (table/"01_filled.txt").write_text("またね=再见\n北へ行く=往北走\n南へ行く=往南走\n","utf8")
            (table/"07_variants.txt").write_text("北へ行く=向北走\n別の言葉=无关内容\n 南へ行く=这里有空白\n","utf8")
            st=ext.open_state("unity",source,work_root=top/"work")
            with patch.object(xu,"xuat_unescape",wraps=xu.xuat_unescape) as unescape:
                rows={r["source"]:r for r in sr.analyze(st,terms={})["rows"]}
                self.assertNotIn("无关内容",[c.args[0] for c in unescape.call_args_list])
            self.assertFalse(rows["またね"]["protected"])
            self.assertEqual("向北走",rows["北へ行く"]["translation"])
            self.assertTrue(rows["北へ行く"]["protected"])
            self.assertIn("空白",rows["南へ行く"]["protection"])

    def test_escaped_keys_and_literal_backslashes_in_fast_path(self):
        for key,value in [(r"秘密=場所",r"位置\A"),("名\\前=姓","中=文\n换行"),("ここにいて","等我回来"),
                          ("ここ=今=先","路径\\\\名\t"),("鍵\\=A","字=訳")]:
            parts=xu.xuat_split(xu.xuat_escape(key)+"="+xu.xuat_escape(value))
            self.assertEqual((key,value),tuple(map(xu.xuat_unescape,parts)))
        self.assertIsNone(xu.xuat_split(r"鍵\=A"))
        self.assertEqual(("","何"),xu.xuat_split("=何"))

    def test_protect_both_sides_of_whitespace_alias_even_from_read_only_files(self):
        with tempfile.TemporaryDirectory() as temp:
            top=Path(temp).resolve()
            source=top/'game'
            table=xu.text_dir(source)
            table.mkdir(parents=True)
            (source/'Title_Data').mkdir()
            (table/'01_filled.txt').write_text('お元気ですか=你好吗\n　お元気ですか=你还好吗\n さようなら=再见\n'
                '大丈夫だよ=没事的\n彼を助けて=帮帮他 \n大丈夫です=不用担心\nここで待つ　=在这里等\n','utf8')
            (table/'custom.txt').write_text('　大丈夫だよ=没事啦\n','utf8')
            st=ext.open_state('unity',source,work_root=top/'work')
            rows={r['source']:r for r in sr.analyze(st,terms={})['rows']}
            for src in ["お元気ですか","　お元気ですか"," さようなら","大丈夫だよ","彼を助けて"]:
                self.assertTrue(rows[src]["protected"],src)
                self.assertIn("空白",rows[src]["protection"])
            for src in ["大丈夫です","ここで待つ　"]:
                self.assertFalse(rows[src]["protected"],src)
