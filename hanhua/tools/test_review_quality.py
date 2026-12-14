"""Silent audits must inspect real outputs and leave files, decisions and local models alone."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image, ImageDraw

import image_text_review as images
import rm_text_review as games
import rm_embed
import translation_memory as tm


def snapshot(folder):
    return {p.relative_to(folder): (p.stat().st_mtime_ns, tm.file_revision(p))
            for p in folder.rglob("*") if p.is_file()}


def write(path, body):
    path.write_text(json.dumps(body, ensure_ascii=False), "utf8")


class Quality(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.folder = Path(d.name)

    def game(self):
        source, dest, work = (self.folder / name for name in ("original", "translated", "work"))
        work.mkdir()
        data = {"events": [None, {"id": 1, "name": "EV001", "pages": [{"list": [
            {"code": 101, "indent": 0, "parameters": ["", 0, 0, 2, "リナ"]},
            {"code": 401, "indent": 0, "parameters": ["待って。"]},
            {"code": 401, "indent": 0, "parameters": ["動けません。"]},
            {"code": 102, "indent": 0, "parameters": [["進む", "引き返す"], 0, 0, 2, 0]},
            {"code": 105, "indent": 0, "parameters": [2]},
            {"code": 405, "indent": 0, "parameters": [r"\C[3]青い石を2個"]},
            {"code": 320, "indent": 0, "parameters": [1, "リナ"]},
            {"code": 0, "indent": 0, "parameters": []},
        ]}]}]}
        for root in (source, dest):
            (root/"data").mkdir(parents=True)
            write(root/"data/Map001.json", data)
            write(root/"data/System.json", {"terms": {"commands": ["戦う"], "messages": {"gold": "所持金は%1"}}})
            write(root/"data/Skills.json", [None, {"id": 1, "name": "青い石", "description": "宝石を集める"}])
        _, loc = rm_embed.extract_game(source/"data")
        write(work/"locations.json", {"locations": loc})
        table = {"リナ": "莉娜", "待って。\n動けません。": "等一下，\n我\n现\n在\n动不了。", "進む": "前进",
                 "引き返す": "返回", r"\C[3]青い石を2個": r"\C[3]蓝石2个", "戦う": "战斗",
                 "所持金は%1": "持有%1", "青い石": "蓝石", "宝石を集める": "收集宝石"}
        write(work/"ManualTransFile.json", table)
        return games.TextReview(source, dest, work)

    def album(self):
        for sub in ("typeset_in", "out", "ocr_sidecars"):
            (self.folder/sub).mkdir()
        for i, stem in enumerate(("no_text", "missing", "unchanged", "blank", "good", "kept", "extra")):
            image = Image.new("RGB", (200, 80), (254-i, 255, 250))
            if stem != "no_text":
                ImageDraw.Draw(image).text((22, 18), "ABC", fill="black")
            image.save(self.folder/f"typeset_in/{stem}.png")
            if stem in {"blank", "good"}:
                ImageDraw.Draw(image).rectangle((13, 12, 158, 52), fill="white")
                if stem == "good":
                    ImageDraw.Draw(image).text((24, 18), "Done", fill="black")
            if stem != "missing":
                image.save(self.folder/f"out/{stem}.png")
            if stem not in {"no_text", "extra"}:
                (self.folder/f"ocr_sidecars/{stem}_translations.txt").write_text(
                    "[page.png]\n-- 1 --\ntext: はい\ntrans: \ncoords: [13,12,158,12,158,52,13,52]\n", "utf8")
        write(self.folder/"ocr_sidecars/extra_ocr.json", [{"id": 7, "text": "戻る"}])
        write(self.folder/"bubble_recall.json", {"extra": {"regions": [{"text": "次", "xyxy": [10, 10, 86, 55]}]}})
        write(self.folder/"translations.json", {"はい": "好"})
        state = images.ImageReview(self.folder)
        state.keep_here(next(r["id"] for r in state.rows() if r["file"]=="kept.png"))
        return state

    def readonly(self, state, inspect, **kwargs):
        prior = snapshot(self.folder)
        old = copy.deepcopy(state.state)
        with patch("local_qwen.translate_chat", side_effect=AssertionError("read-only")):
            result = inspect(state, **kwargs)
        self.assertEqual(snapshot(self.folder), prior)
        self.assertEqual(old, state.state)
        self.assertEqual(sum(result["counts"].values()), len(result["issues"]))
        return result

    def test_local_terms_match_sakura_notes_and_overrides(self):
        from review_quality import glossary, missing_terms
        entries=glossary("リナ=旧名\nリナ -> 莉娜 # 女主角\n#注释=说明\n石=石头\n青い石=蓝石 # 道具")
        self.assertEqual(missing_terms("リナと青い石","莉娜和蓝石",entries),[])
        self.assertEqual(missing_terms("リナと青い石","丽娜和蓝石",entries),[("リナ","莉娜")])
        self.assertEqual(missing_terms("青い石と石","蓝石和矿物",entries),[("石","石头")])
        self.assertEqual(missing_terms("青い石と石","蓝石和石头",entries),[])

    def test_task_name_in_confirmed_action_only(self):
        from review_quality import glossary, row_missing_terms
        from rm_choice_review import action_wording, check_action
        terms=glossary("スキル=技能\nスキルツリー=旧称\nスキルツリー -> 星纹盘 #本作菜单专名\n"
                       "メニュー=旅人手册\nセーブ=存档簿")
        action="打开技能树"
        label,pair=action_wording(action,["スキルツリーを開くよ。"],terms)
        self.assertEqual((label,pair),("打开星纹盘",("スキルツリー","星纹盘")))
        row=dict(source="はい",action=action,action_label=label,action_term=pair)
        self.assertEqual(row_missing_terms(row,"打开技能树",terms),[pair])
        self.assertEqual(row_missing_terms(row,"打开星纹盘",terms),[])
        self.assertEqual(row_missing_terms(row,"是",terms),[])
        self.assertEqual(check_action("选择角色",label,terms),["操作不符"])
        self.assertEqual(check_action(action,label,terms),[])
        self.assertEqual(check_action("选择角色",action,terms),["操作不符"])
        for other,question,target in [("打开菜单","メニューを開きますか？","打开旅人手册"),
                                      ("打开存档","セーブしますか？","打开存档簿")]:
            self.assertEqual(action_wording(other,[question],terms)[0],target)
        for name,near in [(action,[]),(action,["スキルツリー","行きますか？"]),(action,["スキルを見ますか？"]),
                          ("选择角色",["スキルツリーを開くよ。"]),("",["スキルツリーを開くよ。"])]:
            self.assertEqual(action_wording(name,near,terms),(name,None))
        english=glossary("Menu=旅行手册")
        self.assertEqual(action_wording("打开菜单",["Open Menu?"],english)[0],"打开旅行手册")
        self.assertEqual(action_wording("打开菜单",["Open SubMenu?"],english),("打开菜单",None))
        self.assertEqual(action_wording("打开菜单",["メニュー Menu"],glossary("メニュー=旅行手册\nMenu=书签")),
                         ("打开菜单",None))
        for other in ["スキル=天赋", r"スキルツリー=\C[3]技能表", "スキルツリー=菜单",
                      "スキルツリー=星纹盘\nスキルツリーを開く=打开星盘"]:
            self.assertEqual(action_wording(action,["スキルツリーを開くよ。"],glossary(other)),(action,None))

    def test_choice_term_uses_the_actual_copy_while_preserving_branch_and_lock(self):
        from review_quality import inspect_game
        source,dest,work=(self.folder/name for name in ("original","translated","work"))
        work.mkdir()
        def step(code,indent,*params):
            return {"code":code,"indent":indent,"parameters":list(params)}
        commands=[step(101,0,"",0,0,2,""),step(401,0,"メニューを開きますか？"),
                  step(102,0,["はい","いいえ"],1,0,2,0),step(402,0,0,"はい"),step(351,1),step(0,1),
                  step(402,0,1,"いいえ"),step(0,1),step(404,0),step(0,0)]
        for directory in (source,dest):
            (directory/"data").mkdir(parents=True)
            write(directory/"data/System.json",{"terms":{}})
            write(directory/"data/Map001.json",{"events":[None,{"id":1,"pages":[{"list":commands}]}]})
        _,loc=rm_embed.extract_game(source/"data")
        write(work/"locations.json",{"locations":loc})
        write(work/"ManualTransFile.json",{"メニューを開きますか？":"要打开旅人手册吗？","はい":"打开菜单","いいえ":"否"})
        state=games.TextReview(source,dest,work)
        state.apply()
        old=next(row for row in state.rows() if row["source"]=="はい")
        term="メニュー=旅人手册"
        with patch.dict("os.environ",HANHUA_GLOSSARY=term):
            named=next(row for row in state.rows() if row["id"]==old["id"])
            self.assertEqual(named["action_label"],"打开旅人手册")
            self.assertEqual(named["action"],old["action"])
            self.assertEqual(named["action_key"],old["action_key"])
            self.assertEqual(named["translation"],"打开菜单")
            self.assertEqual(self.readonly(state,inspect_game)["counts"]["术语待核"],1)
            state.set_translation("はい",named["action_label"],scope="location")
            before=self.readonly(state,inspect_game)
            self.assertTrue(any(x.get("actual")=="打开菜单" and x["kind"]=="术语待核" for x in before["issues"]))
            state.apply()
            self.assertNotIn("术语待核",self.readonly(state,inspect_game)["counts"])
            self.assertTrue(state._current_rows()[old["id"]]["locked"])
        self.assertEqual(state._current_rows()[old["id"]]["translation"],"打开旅人手册")
        self.assertEqual(state._current_rows()[old["id"]]["action_label"],"打开菜单")

    def test_ordered_controls_single_batch_and_actual_copy_check(self):
        import local_qwen
        import translate_direct as direct
        from review_quality import inspect_game
        cases = [
            (r"\C[6]門を開ける\C[0]。", r"\C[0]打开门\C[6]。"),
            (r"\c[6]\V[1]\c[0]", r"\V[1]\c[6]\c[0]"),
            (r"\V[3]から\V[2]へ", r"\V[2]到\V[3]"),
            (r"宝箱だ\.\|", r"有宝箱\|\."),
            (r"全部で 100\G", "总计 100"),
            (r"\FS[46]呼ぶ\FS[22]", r"\FS[22]呼叫\FS[46]"),
            (r"\{動け\}", "行动"),
            (r"名前は\P[1]です", r"名字是\P[2]"),
            (r"眠い\!", "我困了"),
            ("現在の装備は%1", "当前装备为1"),
        ]
        for src, wrong in cases:
            with self.subTest(source=src):
                with self.assertRaisesRegex(ValueError, "控制码"):
                    games.validate_translation(src, wrong)
                self.assertEqual(direct._quality_reason(src, wrong), "placeholder")
                self.assertFalse(local_qwen.translation_ok(src, wrong))
                masked, held = local_qwen.protect_batch([src])
                self.assertTrue(held[0])
                self.assertEqual(local_qwen.restore_batch(masked, held), [src])
        for src, correct in [
            (r"\C[6]門を開ける\C[0]。",r"\C[6]打开门\C[0]。"),
            ("{owner}の{thing}", "{thing}属于{owner}"),
            ("%1から%2を受け取った", "收到了%2，赠送者是%1"),
            (r"\V[3]\Gを使う\.", r"消耗\V[3]\G\."),
            ("ゲージ50%", "进度50%")
        ]:
            games.validate_translation(src, correct)
            self.assertIsNone(direct._quality_reason(src,correct))
        state=self.game()
        loc=state.source_data/"Map001.json"
        for path in [loc,state.dest_data/loc.name]:
            data=json.loads(path.read_text("utf8"))
            data["events"][1]["pages"][0]["list"][5]["parameters"][0]=cases[0][0]
            write(path,data)
        _,positions=rm_embed.extract_game(state.source_data)
        write(state.locations_path,{"locations":positions})
        write(state.translation_path,{cases[0][0]:cases[0][1]})
        state=games.TextReview(state.source,state.dest,state.work)
        state.refresh_destination_baseline()
        self.assertIn("控制码变化", self.readonly(state,inspect_game)["counts"])
        old=snapshot(state.dest)
        with self.assertRaisesRegex(ValueError,"控制码"):
            state.apply()
        self.assertEqual(old,snapshot(state.dest))
        state.set_translation(cases[0][0],r"\C[6]打开门\C[0]。",scope="location")
        state.apply()
        self.assertNotIn("控制码变化", self.readonly(state,inspect_game)["counts"])

    def test_game_reads_the_copy_even_after_splits_and_matches_terms(self):
        from review_quality import inspect_game
        s = self.game()
        before = self.readonly(s, inspect_game)
        self.assertIn("成品与译文不同", before["counts"])
        s.apply()
        out = self.readonly(s, inspect_game, terms="青い石 = 蓝石\nリナ -> 莉娜")
        self.assertEqual(out["positions"], len(s.rows()))
        self.assertEqual(out["verified"], len(s.rows()), out)
        self.assertNotIn("成品与译文不同", out["counts"])
        self.assertNotIn("位置待核", out["counts"])
        self.assertNotIn("术语待核", out["counts"])
        bad = self.readonly(s, inspect_game, terms="青い石 = 苍石\n青い = 不用这个")
        self.assertEqual(bad["counts"].get("术语待核"), 2)
        self.assertTrue(all(i["id"] for i in bad["issues"] if i["kind"]=="术语待核"))
        self.assertFalse(any("不用这个" in i["detail"] for i in bad["issues"]))
        s.keep_here("進む")
        s.apply()
        self.assertNotIn("待翻译", self.readonly(s, inspect_game)["counts"])

    def test_external_game_drift_is_reported_never_written(self):
        from review_quality import inspect_game
        s = self.game()
        s.apply()
        path = s.dest_data / "Map001.json"
        original = path.read_bytes()
        path.write_text(original.decode("utf8").replace("蓝石2个", "蓝石3个").replace(r"\\C[3]", ""), "utf8")
        result = self.readonly(s, inspect_game)
        for kind in ("成品有外部修改", "数字变化", "控制码变化", "成品与译文不同"):
            self.assertIn(kind, result["counts"], result)
        self.assertLess(result["verified"], result["positions"])
        path.write_bytes(b"{")
        (s.dest_data/"Skills.json").unlink()
        counts = self.readonly(s, inspect_game)["counts"]
        self.assertIn("成品无法读取", counts)
        self.assertIn("缺少成品文件", counts)

    def test_images_compare_actual_crops_without_automatic_adoption(self):
        from review_quality import inspect_images
        s = self.album()
        report = self.readonly(s, inspect_images)
        self.assertEqual(report["pages"], 7)
        by_page = {}
        for issue in report["issues"]:
            by_page.setdefault(issue["file"], set()).add(issue["kind"])
        self.assertIn("尚未出图", by_page["missing.png"])
        self.assertIn("译区与原图相同", by_page["unchanged.png"])
        self.assertIn("疑似空白", by_page["blank.png"])
        self.assertIn("缺少坐标", by_page["extra.png"])
        self.assertIn("补检待核", by_page["extra.png"])
        self.assertEqual(by_page["no_text.png"], {"无定位文字"})
        self.assertNotIn("good.png", by_page)
        self.assertNotIn("译区与原图相同", by_page.get("kept.png", set()))
        self.assertTrue(all(i["level"]=="info" for i in report["issues"] if i["file"]=="no_text.png"))
        stale = self.folder/"out/good.png"
        stale.write_bytes(b"changed")
        result = self.readonly(s, inspect_images)
        self.assertIn("成品有外部修改", result["counts"])
        self.assertIn("成品无法读取", result["counts"])

    def test_pending_manual_regions_never_report_an_unchanged_publication(self):
        from review_quality import inspect_images
        s = self.album()
        k=s.add_region("extra.png",[8,8,85,56],"戻る","返回",reference=s.region_options("extra.png")[0]["ref"])
        pending = self.readonly(s, inspect_images)
        self.assertIn("尚未写入",pending["counts"])
        self.assertNotIn("缺少坐标",pending["counts"])
        self.assertFalse(any(r["id"]==k and r["kind"]=="译区与原图相同" for r in pending["issues"]))


if __name__ == "__main__":
    unittest.main()
