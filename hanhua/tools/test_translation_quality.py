"""Focused translation quality contracts. All model transport is replaced."""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import local_qwen
import translate_direct


class TranslationQualityTests(unittest.TestCase):
    def test_short_names_from_game_data_are_not_treated_as_ocr_noise(self):
        from translate_direct import _quality_reason
        import local_qwen
        for src,dst in [("%1の吸血攻撃！","%1的吸血攻击！"),("-----基本の魔法","-----基本魔法"),
                        ("二段突き","二段突"),("痛恨の一撃！！","痛恨一击！！"),("暗黒の魔法","暗黑魔法")]:
            with self.subTest(src=src):
                self.assertIsNone(_quality_reason(src,dst,structured_game_text=True))
        self.assertIsNotNone(_quality_reason("二段突き","二段突"))
        for source,dest in [("%1の吸血攻撃！","吸血攻击！"),("二段突き","二段突き"),("二段突き","二段突きです"),
                            ("門の鍵","<|assistant|>门钥匙"),("推済時、子たち","推济时，孩子们")]:
            self.assertIsNotNone(_quality_reason(source,dest,structured_game_text=True))
        self.assertEqual(_quality_reason("推済時","推济时"),_quality_reason("推済時","推济时",structured_game_text=True))
        self.assertFalse(local_qwen.translation_ok("推済時、子たち","推济时，孩子们"))

    def translate_locally(self, folder, table, replies, language="Japanese"):
        with patch.object(translate_direct, "load_local", return_value=("http://local", "", "local")), \
                patch.object(local_qwen, "probe", return_value=(True, "test")), \
                patch.object(local_qwen, "fill_chunk", return_value=2), \
                patch.object(translate_direct, "_call_with_retry", side_effect=replies):
            translate_direct.translate_mapping(table, Path(folder)/"table.json", engine="local", source_language=language)
        return json.loads((Path(folder)/"translation-quality.json").read_text(encoding="utf-8"))

    def test_label_only_batches_do_not_discard_a_real_translation(self):
        labels = ["防御", "地震", "HP再生", "-----特殊系", "BGM 音量", "回避率"]
        rows = dict.fromkeys(["扉を開く", "戻る", *labels, "続ける"], "")
        with tempfile.TemporaryDirectory() as folder:
            report = self.translate_locally(folder, rows, [["开门", "返回"], labels[:2], labels[2:4], labels[4:], ["继续"]])
        self.assertEqual("开门", rows["扉を開く"])
        self.assertEqual("继续", rows["続ける"])
        self.assertEqual({"total": 9, "valid": 3, "attention": 6}, report["summary"])
        self.assertEqual(labels, [item["source"] for item in report["items"] if item["reason"]=="echo"])
        self.assertTrue(all(rows[key]=="" for key in labels))

    def test_resumed_game_with_only_ambiguous_labels_keeps_prior_work(self):
        rows = {"守る":"守护", "魔法力":"", "命中率":""}
        with tempfile.TemporaryDirectory() as folder:
            report = self.translate_locally(folder, rows, [["魔法力", "命中率"]])
        self.assertEqual({"守る":"守护", "魔法力":"", "命中率":""}, rows)
        self.assertEqual(0, report["summary"]["valid"])

    def test_ambiguous_labels_do_not_mask_model_failures(self):
        for bad in [["魔法力", ""], ["行こう", "待って"], ["防御", "まほう"], ["命中率", r"\V[1]防御"]]:
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as folder:
                rows = dict.fromkeys(["地震", "吸血", bad[0], bad[1] or "武器"], "")
                with self.assertRaisesRegex(RuntimeError, "首批"):
                    self.translate_locally(folder, rows, [["地震","吸血"],bad])
                self.assertEqual(4, len(json.loads((Path(folder)/"translation-quality.json").read_text("utf-8"))["items"]))
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(RuntimeError):
                self.translate_locally(folder, {"防御":"", "地震":""}, [["防御", "地震"]])
            with self.assertRaisesRegex(RuntimeError, "首批"):
                self.translate_locally(folder, {"防御":"", "地震":"", "后续":"之前"}, [["防御", "地震"]], language="English")

    def test_template_residue_is_not_written_as_a_translation(self) -> None:
        self.assertFalse(local_qwen.translation_ok("こんにちは", "你好<|im_end|><|im_start|>"))

    def test_local_context_is_sent_without_changing_translation_keys(self) -> None:
        """Speaker and neighbour text influence the local prompt only."""
        captured: list[dict] = []

        def post(_url, payload, _key, **_kwargs):
            captured.append(payload)
            return {"choices": [{"message": {"content": '["当然可以"]'}}]}

        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct, "load_local", return_value=("http://local", "", "local")
        ), patch.object(translate_direct.local_qwen, "probe", return_value=(True, "test")), patch.object(
            translate_direct.local_qwen, "post_chat", side_effect=post
        ):
            data = {"いいですか": ""}
            result = translate_direct.translate_mapping(
                data,
                Path(temp) / "table.json",
                engine="local",
                contexts={"いいですか": {"speaker": "美咲", "previous": "一緒に帰りましょう"}},
            )
        self.assertEqual({"いいですか": "当然可以"}, result)
        body = captured[0]["messages"][1]["content"]
        self.assertIn("美咲", body)
        self.assertIn("一緒に帰りましょう", body)
        self.assertIn("いいですか", body)
        self.assertEqual(1, captured[0]["json_schema"]["maxItems"])

    def test_sakura_translates_only_lines_after_instruction(self) -> None:
        lines = ["待ってくれ！", "今日はいい天気だね。", "もう一度見せてくれ。"]
        body = local_qwen.galtransl_user_content(lines, contexts=[
            {"speaker": "門番", "previous": ["城に入るな！"], "choices": ["戻る", "進む"]}, None, None,
        ])
        self.assertIn("門番", body)
        self.assertEqual("\n".join(lines), body.split("翻译成简体中文：\n", 1)[1])
        self.assertFalse(local_qwen.translation_ok(lines[0], """{'index': 1, 'context': '守卫'}"""))

    def test_sakura_converts_editor_format_and_rechecks_only_the_missed_name(self):
        import os
        with patch.dict(os.environ, {"HANHUA_GLOSSARY": "ミルノア = 米尔诺雅"}), patch.object(
            local_qwen, "post_chat", side_effect=[
                {"choices":[{"message":{"content":"米露诺雅去了城里。\n早上好。"}}]},
                {"choices":[{"message":{"content":"@@RPG0@@去了城里。"}}]},
            ]
        ) as post:
            result = local_qwen.translate_chat("", "", local_qwen.HANHUA_FILL_MODEL,
                ["ミルノアは街へ行った。", "おはよう。"], local_qwen.GALTRANSL_SYSTEM,
                glossary="ミルノア->米露诺娅\nミルノア = 米尔诺雅")
        self.assertEqual(result, ["米尔诺雅去了城里。", "早上好。"])
        first, second = [c.args[1]["messages"][1]["content"] for c in post.call_args_list]
        self.assertIn("ミルノア->米尔诺雅", first)
        self.assertNotIn("米露诺娅", first)
        self.assertIn("@@RPG0@@は街へ行った。", second)
        self.assertNotIn("おはよう", second)

    def test_mt_context_stays_out_of_official_translation_request(self) -> None:
        """The Qwen-MT request remains a plain source-array and term request."""
        captured: list[dict] = []

        def post(_url, payload, _key, **_kwargs):
            captured.append(payload)
            return {"choices": [{"message": {"content": '["可以"]'}}]}

        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct, "load_upstream", return_value=("http://mt", "", "qwen-mt-plus")
        ), patch.object(translate_direct.local_qwen, "post_chat", side_effect=post):
            translate_direct.translate_mapping(
                {"いいですか": ""},
                Path(temp) / "table.json",
                engine="mt",
                contexts={"いいですか": {"speaker": "美咲"}},
            )
        self.assertEqual('["いいですか"]', captured[0]["messages"][0]["content"])
        self.assertNotIn("美咲", json.dumps(captured[0], ensure_ascii=False))

    def test_first_empty_or_echo_batch_stops_and_leaves_a_reviewable_report(self) -> None:
        """A misconfigured endpoint cannot silently consume the remaining game."""
        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct, "load_local", return_value=("http://local", "", "local")
        ), patch.object(translate_direct.local_qwen, "probe", return_value=(True, "test")), patch.object(
            translate_direct, "_call_with_retry", return_value=["こんにちは", "さようなら"]
        ):
            dest = Path(temp) / "table.json"
            with self.assertRaisesRegex(RuntimeError, "首批"):
                translate_direct.translate_mapping(
                    {"こんにちは": "", "さようなら": ""}, dest, engine="local"
                )
            report = json.loads(dest.with_name("translation-quality.json").read_text(encoding="utf-8"))
        self.assertEqual(2, report["summary"]["attention"])
        self.assertEqual({"echo"}, {row["reason"] for row in report["items"]})

    def test_local_game_rejects_lost_codes_before_a_good_line(self):
        source = r"\I[3]切符を\V[4]枚ください。"
        moved = "%1に%2を渡して。"
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(translate_direct, "load_local", return_value=("http://local", "", "local-json")),
            patch.object(local_qwen, "probe", return_value=(True, "")),
            patch.object(local_qwen, "fill_chunk", return_value=1),
            patch.object(local_qwen, "post_chat", side_effect=[
                {"choices": [{"message": {"content": json.dumps([text])}}]}
                for text in ("请给我车票。", "请将%2交给%1。", "请打开门。")
            ]) as request,
        ):
            data = {source: "", moved: "", "扉を開けてください。": ""}
            dest = Path(folder) / "ManualTransFile.json"
            translate_direct.translate_mapping(data, dest, engine="local", contexts={}, defer_control_errors=True)
            report = json.loads((dest.parent / "translation-quality.json").read_text("utf8"))
        self.assertEqual(3, request.call_count)
        self.assertEqual(["", "请将%2交给%1。", "请打开门。"], list(data.values()))
        self.assertEqual("control", report["items"][0]["reason"])
        self.assertEqual({"total": 3, "valid": 2, "attention": 1}, report["summary"])

    def test_control_only_batches_stay_reviewable(self):
        protected = [fr"\I[{n}]鍵をくれ。" for n in range(4)]
        for tail, prior in ((["扉を開けて。"], {}), ([], {}), ([], {"帰ろう。": "回去吧。"})):
            with (
                self.subTest(tail=tail, prior=prior),
                tempfile.TemporaryDirectory() as folder,
                patch.object(translate_direct, "load_local", return_value=("http://local", "", "local-json")),
                patch.object(local_qwen, "probe", return_value=(True, "")),
                patch.object(local_qwen, "fill_chunk", return_value=1),
                patch.object(local_qwen, "post_chat", side_effect=[
                    {"choices": [{"message": {"content": json.dumps([text])}}]}
                    for text in ["把钥匙给我。"] * 4 + ["请开门。"]
                ]) as request,
            ):
                dest = Path(folder) / "table.json"
                data = {**prior, **dict.fromkeys(protected + tail, "")}
                translate_direct.translate_mapping(data, dest, engine="local", contexts={}, defer_control_errors=True)
                saved = json.loads(dest.read_text("utf8"))
                report = json.loads((dest.parent / "translation-quality.json").read_text("utf8"))
                self.assertEqual(4 + len(tail), request.call_count)
                self.assertEqual({**prior, **dict.fromkeys(protected, ""), **({tail[0]: "请开门。"} if tail else {})}, saved)
                self.assertEqual(protected, [r["source"] for r in report["items"] if r["reason"] == "control"])
                self.assertEqual({"total": 4 + len(tail), "valid": len(tail), "attention": 4}, report["summary"])

    def test_control_batches_do_not_reset_unrelated_failures(self):
        lines = ["進め。", "最初。", r"\I[3]鍵をくれ。", "次へ。", "最後。", "後続。"]
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(translate_direct, "load_local", return_value=("http://local", "", "test")),
            patch.object(local_qwen, "probe", return_value=(True, "")),
            patch.object(local_qwen, "fill_chunk", return_value=1),
            patch.object(translate_direct, "_call_with_retry", side_effect=[
                ["前进。"], [""], ["给我钥匙。"], ["次へ。"], [""], ["继续。"]
            ]) as request,
        ):
            dest = Path(folder) / "table.json"
            with self.assertRaisesRegex(RuntimeError, "连续 3 批"):
                translate_direct.translate_mapping(dict.fromkeys(lines, ""), dest, engine="local", defer_control_errors=True)
            self.assertEqual(5, request.call_count)
            quality = json.loads((dest.parent / "translation-quality.json").read_text("utf8"))
            self.assertEqual(["", "empty", "control", "echo", "empty"], [r["reason"] for r in quality["items"]])

    def test_control_and_empty_in_same_batch_still_stop(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(translate_direct, "load_local", return_value=("http://local", "", "test")),
            patch.object(local_qwen, "probe", return_value=(True, "")),
            patch.object(local_qwen, "fill_chunk", return_value=2),
            patch.object(translate_direct, "_call_with_retry", return_value=["给我钥匙。", ""]) as request,
        ):
            dest = Path(folder) / "table.json"
            with self.assertRaisesRegex(RuntimeError, "首批"):
                translate_direct.translate_mapping(
                    {r"\I[4]鍵をくれ。": "", "戸を開けて。": "", "後続。": ""},
                    dest, engine="local", defer_control_errors=True,
                )
            self.assertEqual(1, request.call_count)
            report = json.loads((dest.parent / "translation-quality.json").read_text("utf8"))
            self.assertEqual(["control", "empty"], [r["reason"] for r in report["items"]])

    def test_control_deferral_keeps_failure_guards(self):
        sources = [fr"\I[{n}]鍵をくれ。" for n in range(4)]
        for lines, reply, expected, count in (
            (sources, [""], "首批", 1),
            (sources, [sources[0]], "首批", 1),
            (sources, ConnectionError(), "首批", 2),
            (["{name}を呼ぶ。", "次へ進む。"], ["叫人过来。"], "首批", 1),
            (["進め。", "次へ進む。"], [r"前进\N[1]。"], "首批", 1),
            ([r"\I[2]{name}を呼ぶ。"], ["叫人过来。"], "首批", 1),
            (sources, ["<|assistant|>给我钥匙。"], "首批", 1),
        ):
            with (
                self.subTest(reply=reply, first=lines[0], expected=expected),
                tempfile.TemporaryDirectory() as folder,
                patch.object(translate_direct, "load_local", return_value=("http://local", "", "test")),
                patch.object(local_qwen, "probe", return_value=(True, "")),
                patch.object(local_qwen, "fill_chunk", return_value=1),
                patch.object(translate_direct, "_call_with_retry", return_value=reply,
                             side_effect=reply if isinstance(reply, Exception) else None) as call,
            ):
                with self.assertRaisesRegex(RuntimeError, expected):
                    translate_direct.translate_mapping(
                        dict.fromkeys(lines, ""), Path(folder) / "table.json",
                        engine="local", contexts={}, defer_control_errors=True,
                    )
                self.assertEqual(count, call.call_count)

    def test_three_failed_batches_stop_after_a_valid_first_batch(self) -> None:
        replies = iter([["你好"], ["こんばんは"], ["またね"], ["さようなら"], ["不应请求"]])
        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct, "load_local", return_value=("http://local", "", "local")
        ), patch.object(translate_direct.local_qwen, "probe", return_value=(True, "test")), patch.object(
            translate_direct.local_qwen, "fill_chunk", return_value=1
        ), patch.object(translate_direct, "_call_with_retry", side_effect=lambda *_args, **_kwargs: next(replies)) as call:
            dest = Path(temp) / "table.json"
            with self.assertRaisesRegex(RuntimeError, "连续 3 批"):
                translate_direct.translate_mapping(
                    {"こんにちは": "", "こんばんは": "", "またね": "", "さようなら": "", "後": ""}, dest, engine="local"
                )
            report = json.loads(dest.with_name("translation-quality.json").read_text(encoding="utf-8"))
        self.assertEqual(4, call.call_count)
        self.assertEqual({"valid", "attention"}, {row["state"] for row in report["items"]})

    def test_content_rejections_after_progress_do_not_stop_a_resumed_game(self) -> None:
        """A live model can reject several entries while later entries remain usable."""
        replies = iter([["你好"], ["進みましょう。"], ["進みましょう。"], ["進みましょう。"], ["继续。"]])
        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct, "load_local", return_value=("http://local", "", "local")
        ), patch.object(translate_direct.local_qwen, "probe", return_value=(True, "test")), patch.object(
            translate_direct.local_qwen, "fill_chunk", return_value=1
        ), patch.object(translate_direct, "_call_with_retry", side_effect=lambda *_args, **_kwargs: next(replies)) as call:
            dest = Path(temp) / "table.json"
            data = {"こんにちは": "", "進め。": "", "先へ進め。": "", "急げ。": "", "続ける": ""}
            translate_direct.translate_mapping(data, dest, engine="local", contexts={})
            report = json.loads(dest.with_name("translation-quality.json").read_text(encoding="utf-8"))
        self.assertEqual(5, call.call_count)
        self.assertEqual("继续。", data["続ける"])
        self.assertEqual(["", "invalid", "invalid", "invalid", ""],
                         [row["reason"] for row in report["items"]])

    def test_resumed_content_rejection_and_unchanged_event_names_can_precede_first_success(self):
        names = ["【店員】顔1", "【店員】顔2", "【店員】顔3"]
        table = {"戻る": "回去", "入口を探す": "", **dict.fromkeys(names, ""), "続ける": ""}
        contexts = {s: {"location": {"kind": "ceName"}} for s in names}
        with (tempfile.TemporaryDirectory() as folder, patch.object(local_qwen, "probe", return_value=(True, "")),
              patch.object(local_qwen, "fill_chunk", return_value=1),
              patch.object(translate_direct, "_call_with_retry",
                           side_effect=[["入口を寻找"], *[[s] for s in names], ["继续"]]) as request):
            path = Path(folder) / "table.json"
            translate_direct.translate_mapping(table, path, engine="local", contexts=contexts)
            report = json.loads(path.with_name("translation-quality.json").read_text("utf8"))
            self.assertEqual(5, request.call_count)
            self.assertEqual({"total": 5, "valid": 1, "attention": 4}, report["summary"])
            self.assertEqual(["回去", "", "", "", "", "继续"], list(table.values()))

    def test_template_leak_or_lost_service_after_success_still_stops(self):
        for reply in (["<|assistant|>坏译"], [""], ConnectionError("offline")):
            with (self.subTest(reply=reply), tempfile.TemporaryDirectory() as folder,
                  patch.object(local_qwen, "probe", return_value=(True, "")),
                  patch.object(local_qwen, "fill_chunk", return_value=1),
                  patch.object(translate_direct, "_call_with_retry",
                               side_effect=[["你好"], *[reply]*6, ["不应请求"]]) as request):
                table = dict.fromkeys(["こんにちは", "甲へ", "乙へ", "丙へ", "続ける"], "")
                with self.assertRaisesRegex(RuntimeError, "连续 3 批"):
                    translate_direct.translate_mapping(table, Path(folder)/"table.json", engine="local", contexts={})
                self.assertEqual(7 if isinstance(reply, Exception) else 4, request.call_count)
                self.assertEqual(["你好", "", "", "", ""], list(table.values()))

    def test_same_labels_then_moved_or_missing_actor_marker_allow_later_dialogue(self):
        source = "\\N[8]が帰った。\n門を閉じた。"
        for retry in (r"回来了。 \n RPG0关上了大门。", r"回来了。 \n 关上了大门。"):
            replies = ["睡眠", "回来了。\nRPG0关上了\n大门。", retry, "继续。"]
            with (self.subTest(retry=retry), tempfile.TemporaryDirectory() as folder,
                  patch.object(translate_direct, "load_local", return_value=("http://127.0.0.1", "", "sakura-galtransl")),
                  patch.object(local_qwen, "probe", return_value=(True, "")),
                  patch.object(local_qwen, "fill_chunk", return_value=1),
                  patch.object(local_qwen, "post_chat", side_effect=[
                      {"choices": [{"message": {"content": text}}]} for text in replies]) as request):
                table = {"戻る": "返回", "睡眠": "", source: "", "続ける。": ""}
                dest = Path(folder) / "table.json"
                translate_direct.translate_mapping(table, dest, engine="local", contexts={}, defer_control_errors=True)
                report = json.loads(dest.with_name("translation-quality.json").read_text("utf8"))
                self.assertEqual(4, request.call_count)
                self.assertEqual(["echo", "control", ""], [row["reason"] for row in report["items"]])
                self.assertEqual(["返回", "", "", "继续。"], list(table.values()))
                self.assertEqual("", report["items"][1]["translation"])

    def test_bad_multiline_retry_is_not_evidence_of_a_usable_model(self):
        source = "\\N[8]が帰った。\n門を閉じた。"
        for retry in ("", "回来了。", r"回来了。 \n ", r"<|assistant|>回来了。 \n 关上门了。",
                      r"??? \n !!!", r"回来了。 \n {bad}关门了。", r"が帰った。 \n 門を閉じた。"):
            with (self.subTest(retry=retry), tempfile.TemporaryDirectory() as folder,
                  patch.object(local_qwen, "probe", return_value=(True, "")),
                  patch.object(local_qwen, "fill_chunk", return_value=1),
                  patch.object(translate_direct, "_call_with_retry", return_value=[
                      translate_direct._restore_game_lines(source, "回来了。", lambda _: retry)]) as request):
                table = {"戻る": "返回", source: "", "続ける。": ""}
                with self.assertRaisesRegex(RuntimeError, "首批"):
                    translate_direct.translate_mapping(table, Path(folder)/"table.json", engine="local",
                                                       contexts={}, defer_control_errors=True)
                self.assertEqual(1, request.call_count)
                self.assertEqual(["返回", "", ""], list(table.values()))

    def test_near_source_repetition_is_review_only_but_runaway_or_template_still_stops(self):
        source = "逃げろ！\n" + "あ" * 11
        for text, stop in (("快逃！\n" + "啊" * 12, False), ("快逃！\n" + "啊" * 60, True),
                           ("快逃！" + "啊" * 12 + "\n快点", True),
                           ("<|assistant|>快逃！\n" + "啊" * 12, True)):
            with (self.subTest(text=text), tempfile.TemporaryDirectory() as folder,
                  patch.object(local_qwen, "probe", return_value=(True, "")),
                  patch.object(local_qwen, "fill_chunk", return_value=1),
                  patch.object(translate_direct, "_call_with_retry", side_effect=[[text], ["继续。"]]) as request):
                table = {"戻る": "返回", source: "", "続ける。": ""}
                dest = Path(folder)/"table.json"
                with self.assertRaisesRegex(RuntimeError, "首批") if stop else contextlib.nullcontext():
                    translate_direct.translate_mapping(table, dest, engine="local", contexts={})
                self.assertEqual(1 if stop else 2, request.call_count)
                self.assertEqual(["返回", "", "" if stop else "继续。"], list(table.values()))
                report = json.loads(dest.with_name("translation-quality.json").read_text("utf8"))
                self.assertEqual("invalid", report["items"][0]["reason"])

    def test_unalignable_multiline_reply_is_reported_as_malformed(self) -> None:
        source = "一行目。\n二行目。"
        reply = translate_direct._restore_game_lines(source, "只有一行。", lambda _entry: "仍是一行。")
        self.assertIsInstance(reply, translate_direct.MalformedGameReply)
        self.assertEqual("malformed", translate_direct._quality_reason(source, reply))

    def test_first_batch_covers_menu_dialogue_placeholders_and_newlines(self) -> None:
        """A diverse first request catches bad model setup before a long run."""
        keys = [
            "old-a", "old-b", "はい", "这是足够长的普通对白，需要保持原序。",
            "filler", r"\\V[1] を渡す", "第一行\n第二行", "tail",
        ]
        batches: list[list[str]] = []

        def translate(*args, **_kwargs):
            batch = args[3]
            batches.append(batch)
            return ["译" + str(index) + (r"\\V[1]" if r"\\V[1]" in source else "") for index, source in enumerate(batch)]

        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct, "load_local", return_value=("http://local", "", "local")
        ), patch.object(translate_direct.local_qwen, "probe", return_value=(True, "test")), patch.object(
            translate_direct.local_qwen, "fill_chunk", return_value=4
        ), patch.object(translate_direct, "_call_with_retry", side_effect=translate):
            translate_direct.translate_mapping({key: "" for key in keys}, Path(temp) / "table.json", engine="local")
        self.assertEqual(["old-a", "这是足够长的普通对白，需要保持原序。", r"\\V[1] を渡す", "第一行\n第二行"], batches[0])
        self.assertEqual(["old-b", "はい", "filler", "tail"], batches[1])

    def test_missing_engine_placeholder_stays_blank_and_is_reported(self) -> None:
        source = r"\\V[1]：{{name}} <b>こんにちは</b>"
        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct, "load_local", return_value=("http://local", "", "local")
        ), patch.object(translate_direct.local_qwen, "probe", return_value=(True, "test")), patch.object(
            translate_direct, "_call_with_retry", return_value=["你好"]
        ):
            dest = Path(temp) / "table.json"
            data = {source: ""}
            with self.assertRaisesRegex(RuntimeError, "首批"):
                translate_direct.translate_mapping(data, dest, engine="local")
            report = json.loads(dest.with_name("translation-quality.json").read_text(encoding="utf-8"))
        self.assertEqual("", data[source])
        self.assertEqual("placeholder", report["items"][0]["reason"])

    def test_progress_distinguishes_valid_from_attention_and_includes_eta(self) -> None:
        """The normal progress stream exposes useful work and remaining review."""
        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct, "load_local", return_value=("http://local", "", "local")
        ), patch.object(translate_direct.local_qwen, "probe", return_value=(True, "test")), patch.object(
            translate_direct, "_call_with_retry", return_value=["你好", "こんばんは"]
        ):
            local_qwen.enable_progress(True)
            try:
                stream = io.StringIO()
                with contextlib.redirect_stdout(stream):
                    result = translate_direct.translate_mapping(
                        {"こんにちは": "", "こんばんは": ""}, Path(temp) / "table.json", engine="local"
                    )
            finally:
                local_qwen.enable_progress(False)
        self.assertEqual("你好", result["こんにちは"])
        self.assertEqual("", result["こんばんは"])
        progress = [json.loads(line) for line in stream.getvalue().splitlines() if line.startswith("{")]
        self.assertIn("有效 1，待复核 1", progress[-1]["message"])
        self.assertIn("预计剩余", progress[-1]["message"])
        self.assertEqual(0, progress[-1]["empty"], "回显需要复核，但不是缺失响应")

    def test_picture_style_only_header_stays_local_but_inline_variables_still_checked(self):
        source = "\\PS[2]\r\n　\\c[21]主人公の名前\\C[0]を決めてください。"
        contexts = [{"location": {"kind": "plugin_text"}}]
        replies = ["@@RPG0@@主角的名字@@RPG1@@请自行决定。", "@@RPG0@@坏标记。"]
        with patch.object(local_qwen, "post_chat", side_effect=[
                {"choices": [{"message": {"content": t}}]} for t in replies]) as post:
            def call():
                return translate_direct.call("http://127.0.0.1", "", "sakura-galtransl", [source],
                                             engine="local", contexts=contexts)[0]
            self.assertEqual("\\PS[2]\r\n　\\c[21]主角的名字\\C[0]请自行决定。", call())
            block = post.call_args.args[1]["messages"][-1]["content"].split("日文翻译成简体中文：\n")[-1]
            self.assertEqual("@@RPG0@@主人公の名前@@RPG1@@を決めてください。", block)
            self.assertIsInstance(call(), local_qwen.RejectedGameControls)
            self.assertEqual(2, post.call_count)

    def test_sakura_multiline_rows_keep_neighbours_breaks_context_and_controls_without_waits(self):
        import re
        multi = "前の行です。\r\n　次の行です。\r\n\r\n\\C[3]星を見て。\\C[0]"
        texts = ["ここから出発。",multi,"夕方だ。\n家に帰ろう。","町に着いた！"]
        contexts = {s:{"speaker":name,"location":{"kind":"message","file":"Map001.json"}}
                    for s,name in zip(texts,["向导","星星","夕阳","邻居"])}
        phrases = {"ここから出発。":"从这里出发。","前の行です。":"这是上行。","次の行です。":"这是下行。",
                   "星を見て。":"看看星星。","夕方だ。":"傍晚了。","家に帰ろう。":"回家吧。","町に着いた！":"到镇上了！"}
        requests = []
        def post(_url,payload,_key,**kwargs):
            prompt=payload["messages"][-1]["content"]
            block=prompt.split("日文翻译成简体中文：\n")[-1]
            requests.append((prompt,block))
            lines=[]
            for line in block.splitlines():
                bare=re.sub(r"@@RPG\d+@@","",line).strip()
                if not bare:
                    continue
                rendered=line.strip().replace(bare,phrases[bare])
                lines.append(rendered)
            return {"choices":[{"message":{"content":"\n".join(lines)}}]}
        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct,"load_local",return_value=("http://127.0.0.1:18135/v1/chat/completions","","sakura-galtransl")
        ), patch.object(local_qwen,"probe",return_value=(True,"ok")), patch.object(
            local_qwen,"fill_chunk",return_value=8
        ), patch.object(local_qwen,"post_chat",side_effect=post), patch.object(translate_direct.time,"sleep") as sleeper:
            result=translate_direct.translate_mapping(dict.fromkeys(texts,""),Path(temp)/"table.json",engine="local",contexts=contexts)
            items=json.loads((Path(temp)/"translation-quality.json").read_text("utf8"))["items"]
        self.assertFalse(sleeper.called)
        self.assertLessEqual(len(requests),4)
        self.assertEqual(texts,[d["source"] for d in items])
        self.assertEqual(["从这里出发。","这是上行。\r\n　这是下行。\r\n\r\n\\C[3]看看星星。\\C[0]",
                          "傍晚了。\n回家吧。","到镇上了！"],list(result.values()))
        for prompt,block in requests:
            for s,context in contexts.items():
                included=any(re.sub(r"\\C\[\d+\]","",part).strip() in block for part in s.splitlines() if part.strip())
                self.assertEqual(included,context["speaker"] in prompt)

    def test_merged_lines_keep_the_whole_sentence_and_only_retry_the_affected_entry(self):
        original = ["町へ。", "強くなる。\n\n　２回まで。", "眠る。\r目覚める。", "次へ。"]
        calls = []
        translations = {"町へ。":"前往城镇。","次へ。":"下一步。",
                        r"強くなる。 \n ２回まで。":r"变强。 \n 最多两次。",r"眠る。 \n 目覚める。":"睡去。"}
        def request(lines,indices):
            calls.append((lines,indices))
            return [translations.get(line,"只有一行。") for line in lines]
        got=translate_direct._sakura_game_batch(original,request)
        self.assertEqual(["前往城镇。","变强。\n\n　最多两次。","","下一步。"],got)
        self.assertEqual((["町へ。","次へ。"],[0,3]),calls[0])
        self.assertEqual([[1],[1],[2],[2]],[idx for lines,idx in calls[1:]])
        self.assertEqual([r"強くなる。 \n ２回まで。"],calls[2][0])

    def test_a_wrapped_condition_is_never_translated_as_a_detached_fragment(self):
        for first,last in [("睡眠・沈黙に","かかりにくくなる指輪。"),("火炎攻撃を","半減する盾。")]:
            entry=first+"\n"+last
            received=[]
            def request(lines,indices):
                received.extend(lines)
                if len(lines)>1:return ["开门。","关门。"]
                if lines[0]==entry:return ["合成了一行。"]
                if lines[0]==first+r" \n "+last:return ["保留条件，\n说明效果。"]
                return ["难以套上的戒指。"]
            actual=translate_direct._sakura_game_batch(["開く。",entry,"閉じる。"],request)
            self.assertEqual(["开门。","保留条件，\n说明效果。","关门。"],actual)
            self.assertNotIn(first,received)
            self.assertNotIn(last,received)
        for wrong in ("只回一行。",r"首行\\n次行",r"首行\n第二行\n多余行",r"首行\n",r"首行\n次行\C[1]"):
            self.assertEqual("",translate_direct._restore_game_lines("星よ。\n輝け。","星光闪耀。",lambda s:wrong))
        # A literal game escape is never reinterpreted as our line delimiter.
        self.assertEqual("",translate_direct._restore_game_lines("記号\\nです。\n次へ。","合并。",lambda s:self.fail(s)))

    def test_a_missing_multiline_row_does_not_retranslate_its_neighbours_or_accept_moved_codes(self):
        original = ["朝だ。", "\\C[2]東へ。\n西へ。", "海を\n渡る。", "夜だ。"]
        def request(lines,indices):
            if indices==[0,3]:
                return ["早上了。","晚上了。"]
            if indices==[2]:
                raise local_qwen.GaltranslLineCountError("empty reply")
            return ["向东走。\n\\C[2]向西走。"] if "\n" in lines[0] else [""]
        self.assertEqual(["早上了。","","","晚上了。"],translate_direct._sakura_game_batch(original,request))

    def test_local_sakura_line_count_mismatch_has_no_network_backoff_or_misaligned_adoption(self):
        names={"赤い木":"红树","青い空":"蓝天","白い雲":"白云"}
        def post(_url,payload,_key,**kwargs):
            block=payload["messages"][-1]["content"].split("日文翻译成简体中文：\n")[-1]
            return {"choices":[{"message":{"content":names.get(block,"错位甲\n错位乙")}}]}
        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct,"load_local",return_value=("http://127.0.0.1:18135/v1/chat/completions","","sakura-galtransl")
        ), patch.object(local_qwen,"probe",return_value=(True,"ok")), patch.object(local_qwen,"fill_chunk",return_value=8), \
                patch.object(local_qwen,"post_chat",side_effect=post) as network, patch.object(translate_direct.time,"sleep") as sleeper:
            result=translate_direct.translate_mapping(dict.fromkeys(names,""),Path(temp)/"table.json",engine="local")
        self.assertFalse(sleeper.called)
        self.assertEqual(4,network.call_count)
        self.assertEqual(names,result)

    def test_actual_transport_error_still_retries_and_success_needs_no_more_delay(self):
        with patch.object(translate_direct,"call",side_effect=[TimeoutError("busy"),["开始"]]) as request, \
                patch.object(translate_direct.time,"sleep") as sleeper:
            self.assertEqual(["开始"],translate_direct._call_with_retry("http://127.0.0.1","","sakura-galtransl",["始める"],engine="local"))
        self.assertEqual(2,request.call_count)
        sleeper.assert_called_once_with(1)
        with patch.object(translate_direct,"call",side_effect=TimeoutError("busy")) as request, \
                patch.object(translate_direct.time,"sleep") as sleeper:
            with self.assertRaisesRegex(TimeoutError,"busy"):
                translate_direct._call_with_retry("http://127.0.0.1","","sakura-galtransl",["始める"],engine="local")
        self.assertEqual(4,request.call_count)
        self.assertEqual([1,2,4],[c.args[0] for c in sleeper.call_args_list])

    def test_structured_model_keeps_a_multiline_key_inside_the_json_request(self):
        keys=["東京へ\nようこそ。","またね。"]
        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct,"load_local",return_value=("http://127.0.0.1","","qwen3")
        ), patch.object(local_qwen,"probe",return_value=(True,"ok")), patch.object(
            local_qwen,"post_chat",return_value={"choices":[{"message":{"content":json.dumps(["欢迎来到\n东京。","再见。"])}}]}
        ) as network:
            result=translate_direct.translate_mapping(dict.fromkeys(keys,""),Path(temp)/"table.json",engine="local")
        self.assertEqual(1,network.call_count)
        self.assertEqual(["欢迎来到\n东京。","再见。"],list(result.values()))

    def test_early_or_unstable_translation_progress_does_not_project_a_misleading_wait(self):
        samples = []
        for n, seconds in enumerate([25.5,26.7,51.3,52.4,53.0,76.4], 1):
            with patch.object(translate_direct.time,"monotonic",return_value=seconds):
                text = translate_direct._eta_message(n*8,689,n*8,0,0, samples=samples)
                self.assertIn(f"已处理 {n*8}/689",text)
                self.assertNotIn("预计剩余",text)
        samples = []
        for n in range(1,8):
            with patch.object(translate_direct.time,"monotonic",return_value=n*4.0):
                text = translate_direct._eta_message(n*8,160,n*8,0,0, samples=samples)
                if n>4:
                    self.assertIn("预计剩余",text)
                if n<2:
                    self.assertNotIn("预计剩余",text)
        with patch.object(translate_direct.time,"monotonic",return_value=131):
            stalled = translate_direct._eta_message(64,160,64,0,0,samples=samples)
            self.assertNotIn("预计剩余",stalled)

    def test_game_progress_distinguishes_unchanged_han_labels_from_missing_dialogue(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct, "load_local", return_value=("http://local", "", "local")
        ), patch.object(local_qwen, "probe", return_value=(True, "test")), patch.object(
            translate_direct, "_call_with_retry", return_value=["战斗", "防御", ""]
        ), patch.object(local_qwen, "emit") as emit:
            result = translate_direct.translate_mapping(
                {"戦う":"", "防御":"", "どこにいる？":""},Path(temp)/"table.json",engine="local",
                contexts={"防御":{"location":{"kind":"terms","file":"System.json"}}})
        self.assertEqual({"戦う":"战斗","防御":"","どこにいる？":""},result)
        self.assertIn("有效 1，待复核 1，同形短词 1",emit.call_args.kwargs["message"])
        self.assertEqual(1,emit.call_args.kwargs["empty"])

    def test_short_model_reply_marks_unreturned_item_as_missing(self) -> None:
        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct, "load_local", return_value=("http://local", "", "local")
        ), patch.object(translate_direct.local_qwen, "probe", return_value=(True, "test")), patch.object(
            translate_direct, "_call_with_retry", return_value=["你好"]
        ):
            dest = Path(temp) / "table.json"
            result = translate_direct.translate_mapping(
                {"こんにちは": "", "さようなら": ""}, dest, engine="local"
            )
            report = json.loads(dest.with_name("translation-quality.json").read_text(encoding="utf-8"))
        self.assertEqual("你好", result["こんにちは"])
        self.assertEqual("", result["さようなら"])
        self.assertEqual("malformed", report["items"][-1]["reason"])


if __name__ == "__main__":
    unittest.main()
