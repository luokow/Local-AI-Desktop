"""Read-only visual inspection. Reuse no detector answers across images."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont
import numpy as np

import rm_ui_report
import texture_quality as tq


def tile(label="戻る", box=(64, 10, 144, 50), *, offset=0, alpha=False):
    im = Image.new("RGBA", (190, 60), (220, 218, 211, 0 if alpha else 255))
    draw = ImageDraw.Draw(im)
    draw.rounded_rectangle((2, 2, 36, 46), 8, "#56784e")
    if label:
        draw.text(((box[0]+box[2])//2+offset, 30), label,
                  font=ImageFont.truetype("C:/Windows/Fonts/msgothic.ttc", 26),
                  anchor="mm", fill="#172230")
    return im


def texture_row(**options):
    return dict(dict(text="戻る", target="返回", box=[64,10,144,50], ink_box=[70,13,139,48],
                     draw_box=[70,13,139,48], mode="surface", verified_readback=True,
                     reasons=[], confidence=.99, term_evidence=[dict(kind="glossary")], status="draft"), **options)


class TextureTests(unittest.TestCase):
    def test_reference_is_never_a_missing_translation(self):
        for text in ("BGM", "12/36", "→", "···"):
            q = tq.candidate(text, .98)
            self.assertTrue(q["reference"])
            self.assertFalse(q["priority"])

    def test_short_sound_complex_and_ordinary(self):
        self.assertTrue(tq.candidate("また会いましょう", .97)["priority"])
        self.assertFalse(tq.candidate("え", .96)["priority"])
        self.assertFalse(tq.candidate("戻る", .92, recheck="conflict")["priority"])
        self.assertTrue(tq.candidate("戻る", .97, recheck="agrees")["priority"])
        self.assertFalse(tq.candidate("そうですよ", .57)["priority"])
        for s in ("ドキドキ", "ガッ", "ドーン", "バタンッ", "どん", "ザッ", "ぽん"):
            q = tq.candidate(s,.98,recheck="agrees")
            self.assertFalse(q["priority"])
            self.assertIn("疑似拟声", q["tags"])
        self.assertNotIn("疑似拟声", tq.candidate("セーブ",.99)["tags"])
        self.assertNotIn("疑似拟声", tq.candidate("ありがとう",.99)["tags"])
        self.assertFalse(tq.candidate("また会いましょう",.99,complex_art=True)["priority"])
        self.assertTrue(tq.candidate("設定",.98,recheck="agrees")["priority"])
        self.assertFalse(tq.candidate("一",.99,recheck="agrees")["priority"])
        self.assertNotIn("疑似拟声",tq.candidate("いいえ",.99)["tags"])
        self.assertIn("混合读数",tq.candidate("Fキドキ",.97)["tags"])
        self.assertFalse(tq.candidate("Fキドキ",.97)["priority"])

    def test_one_kana_left_truncated_wrong_and_unchanged_han(self):
        import translation_memory as tm
        self.assertIn("同形短词",tm.warnings("保存","保存"))
        self.assertIn("待翻译",tm.warnings("保存",""))
        self.assertIn("待翻译",tm.warnings("もどる","もどる"))
        for word,kind in [("返回る","原文残留待核"), ("返","译字不全待核"), ("前进","成品读数不同")]:
            hit=tq.readback_issue("戻る","返回",word,.98,"agrees")
            self.assertEqual(hit["kind"],kind)
            self.assertFalse(tq.readback_issue("戻る","返回",word,.68,"agrees"))
        for word in ("返回","返回！","1","○"):
            self.assertFalse(tq.readback_issue("戻る","返回",word,.98,"agrees"))
        self.assertFalse(tq.readback_issue("戻る","返回","前进",.99,"conflict"))
        self.assertFalse(tq.readback_issue("戻る","返回","前进",.99,"agrees",parts=2))
        self.assertFalse(tq.readback_issue("戻る","返回る","返回る",.98,"agrees"))

    def test_montage_maps_each_crop_back_to_its_own_page_position(self):
        import vision_ocr
        src=Image.new("RGBA",(900,1250),"white")
        boxes=[[54,140,178,175],[702,701,826,736]]
        class Local(vision_ocr.BatchReader):
            def __call__(self,session,image):
                return [{"box":[19,19,143,54],"text":"甲"},{"box":[181,19,305,54],"text":"乙"},
                        {"box":[-1,0,3,7],"text":"x"}]
        found=Local().read_output(src,lambda:None,boxes)
        self.assertEqual([h["box"] for h in found],boxes)

    def test_complexity_is_measured_around_the_box_not_on_the_text(self):
        labels = tile()
        box = [64,10,144,50]
        self.assertFalse(tq.complex_background(labels,box))
        arr = np.asarray(labels).copy()
        noise = np.random.default_rng(11).integers(0,255,size=arr[:,:,:3].shape,dtype=np.uint8)
        noise[10:50,64:144,:]=arr[10:50,64:144,:3]
        arr[:,:,:3]=noise
        self.assertTrue(tq.complex_background(Image.fromarray(arr),box))
        arr[:,:,3]=0
        self.assertFalse(tq.complex_background(Image.fromarray(arr),box))

    def test_supplemental_read_never_changes_the_original_or_enters_composition(self):
        from rm_ui_redraw import editable
        from ui_text_layout import compose
        im=Image.new("RGBA",(350,120),"white")
        draw=ImageDraw.Draw(im)
        for x in range(-120,350,10):
            draw.line((x,0,x+120,120),fill="#608594",width=3)
        draw.text((175,60),"ドーン",font=ImageFont.truetype("C:/Windows/Fonts/msgothic.ttc",42),
                  anchor="mm",fill="#202225")
        original=np.array(im)
        rows=[]
        with patch("ui_panel_line.read_line",return_value=("ドーン",.99)):
            tq.contrast_hints(original,rows,lambda:None)
        self.assertEqual(len(rows),1)
        self.assertIn("contrast_hint",rows[0]["reasons"])
        self.assertFalse(editable(rows[0]))
        self.assertFalse(tq.inspect_texture(im,None,rows)["priority"])
        rendered,results=compose(original,rows)
        self.assertEqual(results[0]["status"],"review")
        self.assertEqual(rendered.tobytes(),im.tobytes())
        with patch("ui_panel_line.read_line",side_effect=[("ドーン",.99),("ボーン",.99)]):
            other=[]
            tq.contrast_hints(original,other,lambda:None)
            self.assertFalse(other)
        with patch("ui_panel_line.read_line",return_value=("ドーン",.87)):
            other=[]
            tq.contrast_hints(original,other,lambda:None)
            self.assertFalse(other)
            hit=[dict(text="ドン",box=rows[0]["box"],confidence=.75)]
            tq.contrast_hints(original,hit,lambda:None)
            self.assertEqual(hit[0]["text"],"ドン")
            self.assertEqual(hit[0]["contrast_reading"],"ドーン")

    def test_protect_icon_transparency_and_uniform_results(self):
        src=tile()
        dst=tile("返回")
        row=texture_row()
        clean=tq.inspect_texture(src,dst,[row])
        self.assertFalse(clean["priority"],clean)
        self.assertEqual(clean["verified"],1)
        self.assertFalse(clean["block"])
        for point,expected in [((12,22),"字区外改动"),((2,2),"字区外改动"),((74,30),"底图透明度变化")]:
            changed=dst.copy()
            changed.putpixel(point,(255,255,250,0))
            q=tq.inspect_texture(src,changed,[row])
            self.assertTrue(q["priority"])
            self.assertIn(expected,[i["kind"] for i in q["issues"]])
            self.assertTrue(q["block"])
        for target,reason in [(src.copy(),"译区与原图相同"),(tile(""),"疑似空白"),
                              (dst.crop((0,0,180,60)),"成品尺寸不符")]:
            q=tq.inspect_texture(src,target,[row])
            self.assertIn(reason,[i["kind"] for i in q["issues"]])
            self.assertTrue(q["block"])
        self.assertFalse(tq.inspect_texture(src,dst,[row],status="kept")["issues"])

    def test_alpha_letters_are_visible_on_dark_and_light_mattes(self):
        a=tile("",alpha=True)
        b=a.copy()
        ImageDraw.Draw(a).rectangle((78,15,91,44),fill="white")
        ImageDraw.Draw(b).rectangle((108,15,130,44),fill="white")
        b.putpixel((179,45),(9,17,101,0))
        q=tq.inspect_texture(a,b,[texture_row(mode="isolated_alpha")])
        self.assertFalse(q["block"],q)
        self.assertEqual(q["verified"],1)
        self.assertEqual(q["outside"],0)
        b.putpixel((183,57),(255,255,255,1))
        self.assertTrue(tq.inspect_texture(a,b,[texture_row(mode="isolated_alpha")])["block"])

    def test_defects_inside_a_large_ocr_box_and_at_the_edge(self):
        row=texture_row(box=[0,0,190,60])
        broken=tile("返回")
        broken.putpixel((6,16),(255,0,0,255))
        q=tq.inspect_texture(tile(),broken,[row])
        self.assertTrue(q["block"],q)
        row=texture_row(draw_box=[60,10,154,50],center_delta=[7,2],verified_readback=False,
                        readback=[["戻る", .97]],target="返回")
        q=tq.inspect_texture(tile(),tile("返回"),[row])
        kinds={i["kind"] for i in q["issues"]}
        self.assertTrue({"字形越界","文字偏移","原文残留待核"} <= kinds,q)

    def test_unrendered_and_rechecked_labels_are_not_successes(self):
        for s,priority in [("お待ちください",True),("ドキドキ",False),("X01",False),("一",False)]:
            row=texture_row(text=s,status="review",target="")
            q=tq.inspect_texture(tile(),None,[row])
            self.assertEqual(q["priority"],priority,q)
            self.assertEqual(q["verified"],0)
            self.assertFalse(q["block"])
        for status in ("applied","pending"):
            q=tq.inspect_texture(tile(),tile("返回"),[texture_row(target="戻る",status="same_text")],status=status)
            self.assertEqual(q["verified"],0)
            self.assertIn("译文仍有假名",[i["kind"] for i in q["issues"]])
        self.assertFalse(tq.inspect_texture(tile(),None,[])["issues"])

    def test_reading_can_disagree_or_be_unavailable_without_failure(self):
        rows = [texture_row(),texture_row(text="OFF"),texture_row(text="ガッ")]
        with patch("ui_panel_line.read_line", side_effect=[("戻る",.96),("ガス",.95)]):
            tq.check_readings(np.asarray(tile()),rows,object())
        self.assertEqual(rows[0]["recheck"],"agrees")
        self.assertEqual(rows[2]["recheck"],"conflict")
        self.assertNotIn("recheck",rows[1])
        with patch("ui_panel_line.read_line",side_effect=ValueError("bad crop")):
            tq.check_readings(np.asarray(tile()),rows,object())
        self.assertEqual(rows[0]["recheck"],"unknown")

    def test_report_priority_and_offline_links_escape_data(self):
        with tempfile.TemporaryDirectory() as d:
            item = dict(path="folder/<one>.png",rows=[texture_row()],original="images/source.png")
            item["quality"] = tq.inspect_texture(tile(),tile(""),item["rows"])
            item["quality"]["issues"][0]["detail"]="<private>"
            page=rm_ui_report.render(Path(d),[item],{}).read_text("utf8")
            self.assertIn("质检优先",page)
            self.assertIn("疑似空白",page)
            self.assertNotIn("<private>",page)
            self.assertIn("&lt;private&gt;",page)
            self.assertIn('href="#asset-1"',page)
            self.assertIn('id="asset-1"',page)
            self.assertEqual(page.count("id=\"asset-1\""),1)

    def test_faint_or_repeated_original_is_a_review_not_a_translation_score(self):
        box=[64,10,144,50]
        a=tile()
        b=tile("戻る")
        b.putpixel((66,20),(171,170,167,255))
        q=tq.region(a,b,box)
        self.assertIn("疑似漏嵌",[i["kind"] for i in q])
        c=tile("")
        for x in range(64,144):
            ImageDraw.Draw(c).line((x,10,x,49), fill=(185+x//6,186+x//6,188+x//6))
        self.assertIn("字迹过淡或缺失",[i["kind"] for i in tq.region(a,c,box)])
        self.assertFalse(tq.region(a,tile("返回"),box))
        self.assertTrue(tq.original_remains("行きます！","行きます",.97))
        self.assertFalse(tq.original_remains("行きます！","行きます",.48))
        self.assertFalse(tq.original_remains("行きます！","行動",.99))
        self.assertFalse(tq.original_remains("宿屋","宿屋",.99))


if __name__=="__main__":
    unittest.main()
