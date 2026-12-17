"""Local-only comic QA. All tests use fixed pixels or mock readers, never external models."""
import copy
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

from PIL import Image,ImageDraw

import image_text_review as im
import review_quality as quality
import quality_window


def marks(size=(220,140)):
    canvas=Image.new("RGBA",size,"white")
    draw=ImageDraw.Draw(canvas)
    for x in (18,48,78,108,138,168):
        for y in (13,50,89):
            draw.rectangle((x,y,x+17,y+18),outline="black",width=3)
            draw.line((x,y+9,x+17,y+9),fill="black",width=3)
    return canvas


class Comic(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work=Path(tmp.name)
        for name in ("typeset_in","ocr_sidecars","out"):
            (self.work/name).mkdir()
        self.page="page.png"
        self.image=self.work/"typeset_in"/self.page
        marks().save(self.image)
        marks().save(self.work/"out"/self.page)
        (self.work/"translations.json").write_text(json.dumps({"今行く":"马上来。"}),"utf8")
        data="[page.png]\n-- 7 --\ntext: 今行く\ntrans: \ncoords: [4,5,92,5,92,40,4,40]\n"
        (self.work/"ocr_sidecars/page_translations.txt").write_text(data,"utf8")
        self.state=im.ImageReview(self.work)

    def files(self):
        return {p:p.read_bytes() for p in self.work.rglob("*") if p.is_file()}

    def test_border_contact_is_not_duplicate_text_or_permission_to_erase_letters(self):
        whole=[90,5,192,40]
        results=[dict(box=whole,text="わかった",confidence=.97),
                 dict(box=[94,54,156,91],text="ちょっと",confidence=.94),
                 dict(box=[5,5,91,40],text="今行く",confidence=.99),
                 dict(box=[4,5,192,40],text="今行くよ",confidence=.99),
                 dict(box=[90,5,125,30],text="今",confidence=.97,recheck="agrees"),
                 dict(box=[90,8,128,35],text="ウ",confidence=.44)]
        before=self.files()
        raw=self.state.detect_regions(self.page,detector=lambda *_:results)
        self.assertEqual(["わかった","ちょっと"],[r["source"] for r in raw])
        self.assertIn("edge_text",raw[0]["reasons"])
        self.assertEqual(whole,raw[0]["box"])
        report=quality._inspect_images(self.state,None,None,lambda *_:results,lambda:None)
        edge,=[x for x in report["issues"] if x["kind"]=="边缘文字待核"]
        self.assertFalse(edge["priority"])
        self.assertEqual(whole,edge["box"])
        self.assertIn("调",edge["detail"])
        with self.assertRaises(ValueError):
            self.state.add_region(self.page,whole,"わかった")
        self.assertEqual(before,self.files())

    def test_new_comic_box_opens_as_an_empty_hint_and_cannot_overwrite_existing_text(self):
        import manga_detail as md
        extra=([101,44,208,86],"text_free",.86)
        detections=[extra,([104,46,206,82],"text_free",.80),([0,0,130,50],"bubble",.99),
                    ([8,6,89,41],"text_bubble",.94),([101,91,199,137],"text_bubble",.38)]
        rows=[dict(box=[4,5,92,40],text="今行く",confidence=.99)]
        original=copy.deepcopy(rows)
        before=self.files()
        md.add_positions(marks(),rows,[dict(xyxy=b,cls=t,score=p) for b,t,p in detections])
        self.assertEqual(rows[:1],original)
        self.assertEqual(len(rows),2)
        self.assertEqual((extra[0],""),(rows[1]["box"],rows[1]["text"]))
        report=quality._inspect_images(self.state,None,None,lambda *_:rows,lambda:None)
        hint,=[r for r in report["issues"] if r["kind"]=="漫画字位待核"]
        self.assertEqual("",hint["source"])
        self.assertFalse(hint["priority"])
        self.assertTrue(quality_window.QualityWindow.is_hint(SimpleNamespace(images=True),hint))
        self.assertEqual(before,self.files())

    def test_negative_inputs_do_not_start_the_reader(self):
        import manga_detail as md
        blank=Image.new("RGBA",(145,83),"white")
        line=blank.copy()
        ImageDraw.Draw(line).line((3,9,133,76),fill="black",width=2)
        frame=blank.copy()
        ImageDraw.Draw(frame).rectangle((4,4,138,78),outline="black",width=3)
        hidden=marks()
        hidden.putalpha(0)
        for img in (blank,Image.new("RGB",(57,81),"black"),line,frame,hidden):
            with self.subTest(case=img.size),patch("vision_ocr._detector") as loader:
                with md.MangaReader() as reader,self.assertRaisesRegex(ValueError,"笔画"):
                    reader.read(img,lambda:None)
                loader.assert_not_called()
        self.assertTrue(md.has_strokes(marks()))

    def test_three_sources_remain_distinct_and_model_only_answers_require_manual_input(self):
        import manga_detail as md
        conflict=md.compare("ぎや","ぎゃっ")
        self.assertEqual("分歧待核",conflict["status"])
        self.assertTrue(conflict["supported"])
        self.assertEqual(("ぎや","ぎゃっ"),(conflict["standard"],conflict["comic"]))
        self.assertEqual("字词相符",md.compare("ピンポーン！","ピンポーン")["status"])
        for first,other in [("","おはよう"),("文字","何だった"),("A","ぴ"),("",""),("は","は"*100)]:
            self.assertFalse(md.compare(first,other)["supported"])

    def test_selected_region_revalidates_input_and_does_not_write_a_user_decision(self):
        before=self.files()
        reader=Mock()
        reader.read.return_value=dict(standard="ぎや",comic="ぎゃっ",status="分歧待核",supported=True)
        result=self.state.read_comic(self.page,[80,6,194,120],reader)
        self.assertEqual((114,114),reader.read.call_args.args[0].size)
        self.assertEqual("ぎゃっ",result["comic"])
        self.assertEqual(before,self.files())
        with self.assertRaises(ValueError):
            self.state.read_comic(self.page,[-1,0,20,20],reader)
        def mutate(*_):
            Image.new("RGB",(220,140),"black").save(self.image)
            return result
        reader.read.side_effect=mutate
        with self.assertRaises(ValueError):
            self.state.read_comic(self.page,[80,6,194,120],reader)

    def test_missing_or_altered_detector_preserves_normal_ocr_without_network(self):
        import manga_detail as md
        path=self.work/"sample.onnx"
        for exists in (False,True):
            if exists:path.write_bytes(b"fake model")
            fake=Mock(MODEL_SHA256="expected")
            fake.default_model_path.return_value=path
            fake._sha256.return_value="not expected"
            rows=[{"box":[0,0,51,35],"text":"そうだよ"}]
            with patch.dict(sys.modules,{"bubble_recall_local":fake}):
                detector=md.ComicPositions()
                detector.supplement(marks(),rows)
                detector.supplement(marks(),rows)
            fake.default_model_path.assert_called_once()
            fake.ensure_model.assert_not_called()
            fake._session.assert_not_called()
            self.assertEqual(rows,[{"box":[0,0,51,35],"text":"そうだよ"}])

    def test_missing_reader_and_early_stop_do_not_overwrite_or_start_other_engines(self):
        import manga_detail as md
        with md.MangaReader() as reader:
            with patch("vision_ocr._detector") as loader:
                with self.assertRaises(InterruptedError):
                    reader.read(marks(),Mock(side_effect=InterruptedError))
                loader.assert_not_called()
            with patch.object(md.MangaReader,"__call__",return_value=[dict(error="unavailable")]):
                with self.assertRaisesRegex(ValueError,"普通识字"):
                    reader.read(marks(),lambda:None)
        fake=Mock()
        fake._ocr_engine.side_effect=OSError("not installed")
        with patch.dict(sys.modules,{"bubble_recall_local":fake,"torch":Mock()}):
            self.assertEqual(md.ComicWorker().compare_crop(marks(),[]),[{"error":"unavailable"}])

    def test_thin_contact_with_old_supplement_must_still_be_reviewed(self):
        import manga_detail as md
        existing=[dict(box=[3,4,36,50],source="よかった")]
        hit=dict(box=[35,5,116,45],confidence=.98,source="わかったよ",reasons=[])
        self.assertTrue(md.keep_candidate(hit,existing))
        self.assertTrue(md.keep_candidate(hit,existing))
        self.assertEqual(hit["reasons"],["edge_text"])
        for extra in (dict(source="よかったね"),dict(source="カナ"),dict(confidence=.91),
                      dict(recheck="conflict"),dict(reasons=["uncertain_read"]),dict(source="ABCD")):
            self.assertFalse(md.keep_candidate({**hit,**extra},existing))

    def test_alpha_and_bad_candidates_are_handled_without_saving_predictions(self):
        import manga_detail as md
        im=marks()
        alpha=im.convert("L").point(lambda v: 0 if v>127 else 255)
        white=Image.new("RGBA",im.size,"white")
        white.putalpha(alpha)
        self.assertTrue(md.has_strokes(white))
        rows=[]
        md.add_positions(white,rows,[
            dict(cls="text_free",xyxy=[-1,4,5,6],score=.9),
            dict(cls="text_free",xyxy=[1,4,105,62],score="nan"),
            dict(cls="text_free",xyxy=[1,4,105,62],score=1.01),
            dict(cls="text_free",xyxy=[1,4,105,62],score=None)])
        self.assertEqual(rows,[])

    def test_selection_checks_both_drafts_page_coords_and_link_after_read(self):
        from image_region_window import RegionWindow
        dialog=RegionWindow.__new__(RegionWindow)
        dialog.page=self.page
        dialog.owner=SimpleNamespace(page=Mock())
        dialog.owner.page.get.return_value=self.page
        dialog.state=self.state
        dialog.selected_option=dialog.option_before={"ref":"original"}
        area=dialog.box=[5,4,100,87]
        dialog.status=Mock()
        dialog.action=Mock()
        dialog.action.get.return_value="translate"
        dialog.read_box=Mock(return_value=area)
        dialog.source,dialog.target=Mock(),Mock()
        dialog.source_before=dialog.source.get.return_value="今行く"
        dialog.target_before=dialog.target.get.return_value="这就来"
        self.assertTrue(dialog.selection_current(area))
        for field,value in [(dialog.owner.page.get,"other"),(dialog.action.get,"restore"),
                            (dialog.read_box,[3,4,100,87]),(dialog.source.get,"追加"),
                            (dialog.target.get,"修改后的译文")]:
            old=field.return_value
            field.return_value=value
            self.assertFalse(dialog.selection_current(area))
            field.return_value=old
        dialog.selected_option={"ref":"other"}
        self.assertFalse(dialog.selection_current(area))
        dialog.source.delete.assert_not_called()
        dialog.target.delete.assert_not_called()

    def test_vertical_spans_need_independent_columns_and_keep_horizontal_and_ruby_unchanged(self):
        import manga_detail as md
        left={"text":"帰ろう","box":[4,2,59,182]}
        right={"text":"一緒に","box":[48,4,103,192]}
        rows=[left,right]
        self.assertEqual(("一緒に\n帰ろう", True),md.reading_order(rows))
        self.assertEqual(rows,[left,right])
        for control in ([dict(left,box=[5,10,90,34]),dict(right,box=[4,43,88,65])],
                        [dict(left,box=[0,0,30,100]),dict(right,box=[0,108,35,175])],
                        [left,dict(right,box=[62,7,74,97])],
                        [left,dict(right,text="OK")]):
            self.assertEqual(("\n".join(r["text"] for r in control),False),md.reading_order(control))

    def test_one_glyph_disagreement_retains_punctuation_and_marks_the_actual_display_indices(self):
        import manga_detail as md
        result=md.compare("「これで\n春から」","これで君から。")
        self.assertEqual(result["status"],"单字分歧")
        self.assertEqual(result["choice"],dict(standard=[5,"春"],comic=[3,"君"]))
        self.assertEqual(md.compare("先生は「犬」です。","先生は猫です。")["choice"]["comic"],[3,"猫"])
        for a,b in [("","あ"),("は","ほ"),("今来ます","来ます"),("明日？","明日。"),("あいうえ","あいえう")]:
            self.assertFalse(md.compare(a,b).get("choice"))

    def test_single_page_light_pass_only_marks_missing_positions_never_fills_text(self):
        import manga_detail as md
        from vision_ocr import BatchReader
        self.assertEqual("--batch",BatchReader.mode)
        self.assertEqual("--page",md.PageReader.mode)
        reader=Mock()
        mask=marks().convert("L").point(lambda n:255 if n==0 else 0)
        small=Image.new("RGB",mask.size,"#202043")
        small.paste("white",(0,0,mask.width,mask.height),mask)
        page=Image.new("RGB",(790,1000),"#313160")
        page.paste(small,(0,0))
        base=[dict(text="そうだ",box=[0,0,109,90],confidence=.98)]
        old=copy.deepcopy(base)
        reader.read.return_value=[dict(text="有",box=[5,4,107,89],confidence=.85),
                                  dict(text="誤",box=[119,6,200,133],confidence=.45),
                                  dict(text="A",box=[142,7,190,125],confidence=.39),
                                  dict(text="B",box=[331,50,400,139],confidence=.96)]
        md.light_positions(page,base,reader)
        self.assertEqual(base[:1],old)
        self.assertEqual(len(base),2)
        self.assertEqual(base[1]["text"],"")
        self.assertIn("light_position",base[1]["reasons"])
        reader.reset_mock()
        md.light_positions(Image.new("RGBA",page.size,"white"),[],reader)
        reader.read.assert_not_called()

    def test_review_hint_guidance_survives_dialog_initialization_and_mode_switches(self):
        from image_region_window import RegionWindow
        dialog=RegionWindow.__new__(RegionWindow)
        for selection,needle in [(dict(kind="漫画字位待核"),"漫画复读"),(dict(kind="边缘文字待核"),"边界"),
                                 (dict(reasons=["light_position"]),"浅色"),(None,"拖框")]:
            dialog.selected_option=selection
            self.assertIn(needle,dialog.selection_tip())

    def test_a_guess_cannot_be_applied_by_invoking_the_action_in_code(self):
        from image_region_window import ComicDialog
        dialog=ComicDialog.__new__(ComicDialog)
        dialog.result=dict(supported=False,comic="予測",standard="")
        dialog.region=Mock()
        dialog.close=Mock()
        for key in ("standard","comic"):
            dialog.use(key)
        dialog.close.assert_not_called()
        dialog.region.source.insert.assert_not_called()

    def test_isolated_highlights_remain_in_list_but_not_on_canvas_or_in_hit_testing(self):
        from image_region_window import RegionWindow
        view=RegionWindow.__new__(RegionWindow)
        view.choose=Mock()
        view.original_opts=[dict(kind="extra",index=1,source="旧框",box=[0,0,30,26])]
        view.selected_option=None
        found=[dict(kind="ocr",index=i,source="",reasons=["light_position"],box=b) for i,b in enumerate([
            [10,50,60,96],[68,55,110,100],[10,112,40,135],[130,135,172,180],[138,174,178,218],
            [380,3,470,40],[200,13,214,22],[225,6,290,56]],1)]
        found.append(dict(kind="ocr",index=9,source="声",reasons=[],box=[370,89,420,190]))
        original=copy.deepcopy(found)
        view.set_options(found)
        self.assertEqual(original,found)
        self.assertEqual(len(view.options),10)
        self.assertEqual({3,6,7,8},{r["index"] for r in view.options if r.get("list_only")})
        self.assertTrue(view.options[-1]["list_only"])
        view.canvas=Mock()
        view.owner=SimpleNamespace(displayed={})
        view.row=view.box=None
        view.ox=view.oy=0
        view.scale=1
        view.tips=Mock()
        view.mark()
        self.assertEqual(6,view.canvas.create_rectangle.call_count)
        view.drag=(395,15)
        view.point=Mock(return_value=view.drag)
        view.action=Mock()
        view.action.get.return_value="translate"
        view.pick_option=Mock()
        view.release(None)
        view.pick_option.assert_not_called()
        view.drag=(72,68)
        view.point.return_value=view.drag
        view.release(None)
        view.pick_option.assert_called_once()
