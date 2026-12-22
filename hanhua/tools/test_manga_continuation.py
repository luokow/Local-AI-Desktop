"""End-to-end source, position and mapping regression with the local LLM mocked."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from PIL import Image
import fill_ocr_local as fill


class SplitSentence(unittest.TestCase):
    def translate(self, *, gap=0, saved="", prefix=False, joined="请确认登录状态。登录前无法查看资料！"):
        with TemporaryDirectory() as td:
            work = Path(td)
            src = work / "typeset_in"
            src.mkdir()
            Image.new("RGB",(500,400),"white").save(src/"msg.png")
            head = "ログインを確認してください。ログインするまで資料を見ること"
            tail = "ができません！"
            blocks = [(head,20,20,405,107),("ctrl",330,3,404,19),(tail,23,104+gap,146,134+gap)]
            (src/"msg_translations.txt").write_text("".join(
                f"-- {n} --\ntext: {s}\ntrans:\ncoords: [{l},{t},{r},{t},{r},{b},{l},{b}]\n"
                for n,(s,l,t,r,b) in enumerate(blocks,1)),encoding="utf8")
            path = work/"translations.json"
            data = {head:"",tail:saved}
            if prefix:
                data["ログインを確認"]=""
            path.write_text(json.dumps(data),encoding="utf8")
            (work/"bubble_recall.json").write_text(json.dumps({"msg":{"regions":[
                {"text":head+tail,"xyxy":[18,17,407,135],"covered":True}]}}),encoding="utf8")
            def infer(batch, **kwargs):
                return [joined if s==head+tail else "请继续" if s==head else "办不到" for s in batch]
            with patch.object(fill.local_qwen,"probe",return_value=(True,"")),patch.object(fill,"_translate_batch",side_effect=infer):
                fill.translate_mapping(data,path)
            result=json.loads(path.read_text("utf8"))
            return tuple(result[k].replace("\n","") for k in (head,tail))

    def test_context_leaking_into_one_sentence_retries_only_the_affected_item(self):
        key = "マイクを取り付ける前にカメラを固定しよう"
        extra = "同じ本の別の説明"
        good = "装麦克风之前先固定相机。"
        leak = good + "\n另一个插座适合录制声音，也能补光。\n" + good
        with (patch.object(fill.local_qwen, "fill_local_model", return_value="sakura-galtransl"),
              patch.object(fill.local_qwen, "translate_texts",side_effect=[[leak],[good],[good]]) as ask):
            args = dict(engine="local", glossary="カメラ->相机", contexts=[{"previous":[extra]}],book_note="#"+extra)
            self.assertEqual(fill._translate_batch([key],**args),[good])
            self.assertEqual(ask.call_count,2)
            self.assertNotIn("contexts",ask.call_args.kwargs)
            self.assertEqual(ask.call_args.kwargs["glossary"],"カメラ->相机")
            self.assertEqual(fill._translate_batch([key],**args),[good])
            self.assertEqual(ask.call_count,3)

    def test_same_book_references_exclude_other_topics_and_user_terms(self):
        key = "マイクを取り付けます"
        title = "カメラの説明書"
        lines = [key, "録音機のマイクを挿す", "マイクとカメラを接続", title,
                 "このカメラはUSBで使う", "USBで接続しよう"]
        notes = fill._book_notes(lines, {key, title, "明日が楽しみ"}, "カメラ->相机")
        self.assertEqual(set(notes), {key})
        self.assertIn("録音機のマイクを挿す", notes[key])
        self.assertNotIn(key, notes[key])
        self.assertEqual(fill._book_notes(lines[:3], {key}), {})
        self.assertEqual(fill._book_notes([key]*8, {key}), {})

    def test_negative_tail_uses_one_translation_and_two_existing_positions(self):
        self.assertEqual(self.translate(),("请确认登录状态。登录前","无法查看资料！"))

    def test_separate_short_heading_cannot_overwrite_a_joined_negative(self):
        self.assertEqual(self.translate(prefix=True),("请确认登录状态。登录前","无法查看资料！"))

    def test_distant_different_bubble_unusable_reply_and_custom_translation(self):
        self.assertEqual(self.translate(gap=130),("请继续","办不到"))
        self.assertEqual(self.translate(joined="请继续"),("请继续","办不到"))
        self.assertEqual(self.translate(saved="保留手改")[1],"保留手改")

    def test_whole_local_sentence_gets_hint_and_terminology_before_column_wrap(self):
        src = "タイムマシンはどこですか"
        hint = {"previous":["過去に帰ろう"],"following":[],"speaker":""}
        with TemporaryDirectory() as td:
            work = Path(td)
            (work/"typeset_in").mkdir()
            path=work/"translations.json"
            path.write_text(json.dumps({src:""}),encoding="utf8")
            with (patch.object(fill.local_qwen,"probe",return_value=(True,"")),
                  patch.object(fill.local_qwen,"fill_local_model",return_value="sakura-galtransl"),
                  patch.object(fill.cjk_wrap,"load_line_sources",return_value={src:"タイムマ\nシンはどこ\nですか"}),
                  patch("image_text_review.initial_translation",return_value=({}, {src:hint}, {src:"comic.png"})),
                  patch.dict(fill.os.environ,{"HANHUA_GLOSSARY":"タイムマシン->时光机\n夕方->傍晚"}),
                  patch.object(fill.local_qwen,"translate_texts",return_value=["我们的时光机在哪里？"]) as call):
                fill.translate_mapping({src:""},path)
            self.assertEqual(call.call_args.args[0], [src])
            self.assertEqual(call.call_args.kwargs["contexts"],[hint])
            self.assertEqual(call.call_args.kwargs["glossary"],"タイムマシン->时光机")
            self.assertIn("\n",json.loads(path.read_text("utf8"))[src])
