"""Tests for the local assistant and probe.  They only build temporary fixture trees."""
from __future__ import annotations

import contextlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import game_assistant
import game_probe


class GameAssistantTests(unittest.TestCase):
    def fixture(self, root: Path) -> Path:
        (root / "data").mkdir(parents=True)
        (root / "save").mkdir()
        (root / "data" / "System.json").write_text(json.dumps({"gameTitle": "Demo", "terms": "ショップ"}), encoding="utf-8")
        (root / "data" / "Actors.json").write_text(json.dumps([None, {"name": "ミシェル"}]), encoding="utf-8")
        (root / "save" / "private.json").write_text('{"note":"秘密です"}', encoding="utf-8")
        return root

    def test_story_review_separate_from_initial_translation_and_explicit_auto(self):
        with tempfile.TemporaryDirectory() as temp:
            root=self.fixture(Path(temp))
            for request in ("帮我检查剧情","对白里有翻反的吗","核对选项动作","检查一下人物称呼",
                            "检查整个游戏的剧情翻译","检查剧情不要写回","只看人物关系","看看游戏汉化以后对白对不对",
                            "游戏的剧情翻译怎么样","对白的翻译有错吗？","这游戏汉化的剧情译得如何"):
                plan=game_assistant.plan(request,root)
                self.assertEqual("review_story",plan["action"],request)
                self.assertEqual("rm_text_review.py",plan["handler"])
                self.assertNotEqual("auto",game_assistant.story_mode(request))
            for request in ("只看人物关系","剧情审校不调用模型","先别跑模型，打开剧情"):
                self.assertEqual("view",game_assistant.story_mode(request))
            for request in ("不要自动修复剧情","剧情不自动修复","不允许自动修复对白","审校剧情，禁用自动写回",
                            "检查剧情，自动修复先别执行","剧情自动修复吗？","审校剧情，自动修复改天再说",
                            "检查剧情，不用自动改","只检查剧情，自动修复的先给我看","检查剧情和选项，先别写回"):
                self.assertNotEqual("auto",game_assistant.story_mode(request),request)
            for request in ("帮我自动修复剧情里翻反的","审校对白，自动修复明确错误"):
                self.assertEqual("auto",game_assistant.story_mode(request))
                self.assertIn("自动",game_assistant.plan(request,root)["boundary"])
            plan=game_assistant.plan("把游戏汉化并审校剧情，自动修复明确错误，检查技能",root)
            self.assertEqual("translate_game_then_review_story",plan["action"])
            self.assertEqual("one_click_rm.py",plan["handler"])
            self.assertIn("词表",plan["boundary"])
            self.assertEqual("inherit",game_assistant.classify("更新了，沿用旧版，翻译新增剧情"))
            self.assertEqual("inspect",game_assistant.classify("新版本不要沿用旧版，先看看更新了什么"))
            self.assertEqual("rename",game_assistant.classify("把角色称呼改成队长"))
            self.assertEqual("inspect",game_assistant.classify("看看这个游戏能不能汉化剧情"))

    def test_probe_is_read_only_and_skips_private_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            root = self.fixture(Path(temp))
            report = game_probe.probe(root)
            self.assertEqual("rpgmaker-mv-mz", report["engine"])
            self.assertTrue(report["private_paths_skipped"])
            self.assertNotIn("秘密", json.dumps(report, ensure_ascii=False))
            self.assertEqual([], report["writes"])
            self.assertTrue(any(item["location"].startswith("/terms") for item in report["samples"]))

    def test_request_is_conservative_with_scope_and_intent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = self.fixture(Path(temp))
            self.assertIsNone(game_assistant.plan('帮我弄一下',root)['handler'])
            self.assertIsNone(game_assistant.plan('不想翻译，只想看看有没有中文',root)['handler'])
            self.assertEqual(game_assistant.plan('把整作汉化，角色名字自然点，检查装备和技能',root)['action'],
                             'translate_game_then_review_catalog')
            planned=game_assistant.plan('复查装备',root)
            with self.assertRaises(ValueError):
                game_assistant.execute(planned, review_dir=root,work_dir=root)

    def test_natural_requests_plan_but_do_not_execute(self):
        with tempfile.TemporaryDirectory() as temp:
            root = self.fixture(Path(temp))
            plan = game_assistant.plan("把整作汉化，装备和技能也检查一下", root)
            self.assertEqual("translate", plan["intent"])
            self.assertEqual("translate_game_then_review_catalog", plan["action"])
            self.assertEqual("one_click_rm.py", plan["handler"])
            self.assertTrue(plan["requires_confirmation"])
            self.assertEqual([], plan["writes"])
            review = game_assistant.plan("复查装备和技能的名字", root)
            self.assertEqual("review_catalog", review["intent"])
            self.assertEqual("rm_text_review.py", review["handler"])

    def test_questions_about_a_translation_do_not_rerun_the_game(self):
        with tempfile.TemporaryDirectory() as temp:
            root = self.fixture(Path(temp))
            for request in ("这个道具怎么叫壮观？帮我看看是不是翻译错了，顺便检查一下其他装备。",
                            "检查装备的中文译名","核对这个技能的汉化","复查这个物品的翻译"):
                planned=game_assistant.plan(request,root)
                self.assertEqual("review_catalog",planned["action"],request)
                self.assertEqual("rm_text_review.py",planned["handler"])
            for request in ("这游戏能翻译吗？","检查一下有没有中文","看看能不能汉化","检查翻译有没有问题"):
                self.assertIsNone(game_assistant.plan(request,root)["handler"],request)
            for request in ("帮我把整作汉化","把这个游戏汉化一下，人物名字自然一点，装备和技能结合实际效果翻译，检查一下有没有漏掉的图片。"):
                self.assertEqual("one_click_rm.py",game_assistant.plan(request,root)["handler"])

    def test_only_inspection_does_not_offer_a_writer(self):
        with tempfile.TemporaryDirectory() as temp:
            root = self.fixture(Path(temp))
            plan = game_assistant.plan("只查不改，看看装备和技能", root)
            self.assertEqual("inspect", plan["intent"])
            self.assertIsNone(plan["handler"])
            self.assertFalse(plan["requires_confirmation"])

    def test_unknown_directory_does_not_create_execution_plan(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            plan = game_assistant.plan("把这个游戏汉化", root)
            self.assertEqual("unknown", plan["engine"])
            self.assertIsNone(plan["handler"])
            self.assertEqual("needs_clarification", plan["status"])

    def test_version_and_rename_requests_stay_in_review(self):
        with tempfile.TemporaryDirectory() as temp:
            root = self.fixture(Path(temp))
            inherit = game_assistant.plan("游戏更新了，沿用旧版汉化", root)
            rename = game_assistant.plan("把米歇尔改名", root)
            self.assertEqual("inherit", inherit["intent"])
            self.assertEqual("rm_text_review.py", inherit["handler"])
            self.assertEqual("rename", rename["intent"])
            self.assertEqual("rm_text_review.py", rename["handler"])

    def test_execute_uses_host_session_and_argument_array(self):
        with tempfile.TemporaryDirectory() as temp:
            root = self.fixture(Path(temp))
            tools = Path(game_assistant.__file__).parent
            planned = game_assistant.plan("翻译这款游戏", root, tools_root=tools)
            events = []
            class Session:
                def __enter__(self): return {"HANHUA_LOCAL_PORT": "19135", "HANHUA_LOCAL_MODEL": "sakura-test"}
                def __exit__(self, *_): return False
            with mock.patch.object(game_assistant.subprocess, "Popen") as popen:
                child = popen.return_value
                child.stdout = []
                child.wait.return_value = 0
                execution = game_assistant.execute(planned, tools_root=tools, report=events.append,
                                                   sakura_session=lambda report: Session())
                self.assertTrue(execution.done.wait(2))
            command = popen.call_args.args[0]
            env = popen.call_args.kwargs["env"]
            self.assertIsInstance(command, list)
            self.assertIn("--local", command)
            self.assertIn(str(root.resolve()), command)
            self.assertEqual("19135", env["HANHUA_LOCAL_PORT"])
            self.assertEqual("翻译这款游戏", env["HANHUA_GAME_REQUEST"])
            self.assertTrue(any("已启动" in event for event in events))

    def test_discovers_only_pack_owned_complete_review_state(self):
        with tempfile.TemporaryDirectory() as temp:
            outer = Path(temp)
            source = self.fixture(outer / "source")
            tools = outer / "pack" / "tools"
            tools.mkdir(parents=True)
            output = tools.parent / "Demo-cn"
            work = tools.parent / "work" / output.name
            output.mkdir(); work.mkdir(parents=True)
            (output / "来源.txt").write_text(str(source.resolve()), encoding="utf-8")
            (work / "source.txt").write_text(str(source.resolve()), encoding="utf-8")
            (work / "locations.json").write_text("{}", encoding="utf-8")
            (work / "ManualTransFile.json").write_text("{}", encoding="utf-8")
            got = game_assistant.discover_review_paths(source, tools_root=tools)
            self.assertEqual([{"work": str(work), "review": str(output), "source": str(source.resolve())}], got)
            (work / "source.txt").write_text(str(outer / "another"), encoding="utf-8")
            self.assertEqual([], game_assistant.discover_review_paths(source, tools_root=tools))

    def review_pair(self, pack, source, name):
        output = pack / name
        work = pack / "work" / name
        output.mkdir(parents=True)
        work.mkdir(parents=True)
        (output / "来源.txt").write_text(str(source), encoding="utf-8")
        (work / "source.txt").write_text(str(source), encoding="utf-8")
        (work / "locations.json").write_text('{"locations": {}}', encoding="utf-8")
        (work / "ManualTransFile.json").write_text("{}", encoding="utf-8")
        return {"work": str(work), "review": str(output), "source": str(source)}

    def test_long_legacy_work_requires_the_same_owner_and_no_exact_state(self):
        with tempfile.TemporaryDirectory() as temp:
            outer = Path(temp).resolve()
            source = self.fixture(outer / "source")
            tools = outer / "pack/tools"
            tools.mkdir(parents=True)
            prefix = "春" * 80
            pair = self.review_pair(tools.parent, source, prefix + "第一部-cn")
            exact = Path(pair["work"])
            legacy = exact.with_name(prefix)
            exact.rename(legacy)
            pair["work"] = str(legacy)
            discover = lambda game: game_assistant.discover_review_paths(game, tools_root=tools)
            self.assertEqual([pair], discover(source))
            self.assertEqual([dict(pair, source=pair["review"])], discover(pair["review"]))
            other = self.fixture(outer / "another")
            collision = tools.parent / (prefix + "第二部-cn")
            collision.mkdir()
            (collision / "来源.txt").write_text(str(other), encoding="utf-8")
            self.assertEqual([], discover(other))
            exact.mkdir()
            self.assertEqual([], discover(source))

    def test_selected_pack_owns_review_pairs_even_when_program_has_a_matching_copy(self):
        with tempfile.TemporaryDirectory() as temp:
            outer = Path(temp).resolve()
            source = self.fixture(outer / "source")
            pack = outer / "原资料"
            tools = outer / "Resources/hanhua/tools"
            tools.mkdir(parents=True)
            (tools / "rm_text_review.py").touch()
            selected = self.review_pair(pack, source, "原稿-cn")
            other = self.review_pair(tools.parent, source, "程序下的另稿-cn")
            with mock.patch.object(game_assistant, "__file__", str(tools / "game_assistant.py")), \
                    mock.patch.dict(os.environ, HANHUA_PACK_ROOT=str(pack)):
                self.assertEqual([other], game_assistant.discover_review_paths(source, tools_root=tools))
                with self.subTest("original"):
                    self.assertEqual([selected], game_assistant.discover_review_paths(source))
                with self.subTest("copy"):
                    self.assertEqual([dict(selected, source=selected["review"])],
                                     game_assistant.discover_review_paths(selected["review"]))
                with self.subTest("plan"):
                    plan = game_assistant.plan("复查装备", source)
                    self.assertEqual([selected], plan["known_results"])
                    self.assertEqual(selected["review"], plan["output_hint"])

    def test_selected_pack_owns_previous_version_and_rpg_output(self):
        with tempfile.TemporaryDirectory() as temp:
            outer = Path(temp).resolve()
            source = self.fixture(outer / "新版")
            old = self.fixture(outer / "旧版")
            for folder in (source, old):
                (folder / "data/Items.json").write_text('[null, {"name": "ポーション"}]', encoding="utf-8")
            pack = outer / "原 资料"
            previous = self.review_pair(pack, old, "旧版-cn")
            self.review_pair(pack, self.fixture(outer / "同名其他作品"), "其他-cn")
            tools = outer / "Resources/hanhua/tools"
            tools.mkdir(parents=True)
            (tools / "one_click_rm.py").touch()
            with mock.patch.object(game_assistant, "__file__", str(tools / "game_assistant.py")), \
                    mock.patch.dict(os.environ, HANHUA_PACK_ROOT=str(pack),
                                    LOCAL_AI_HANHUA_WORK_ROOT=str(outer / "图片工作区")):
                with self.subTest("inherit"):
                    plan = game_assistant.plan("沿用旧版，翻译新增剧情", source)
                    self.assertEqual([previous["work"]], plan["previous"])
                    self.assertEqual("translate_then_inherit", plan["action"])
                    self.assertIn("--output-root", plan["arguments"])
                with self.subTest("translate"):
                    plan = game_assistant.plan("汉化游戏", source)
                    self.assertEqual(str(pack), plan["output_hint"])
                    args = plan["arguments"]
                    self.assertEqual(1, args.count("--output-root"))
                    self.assertEqual(str(pack), args[args.index("--output-root") + 1])
                direct = game_assistant.plan("汉化游戏", source, tools_root=tools)
                self.assertEqual(str(tools.parent), direct["output_hint"])
                self.assertNotIn("--output-root", direct["arguments"])

    def test_redirected_rpg_children_receive_the_selected_output_and_reopen_it(self):
        with tempfile.TemporaryDirectory() as temp:
            outer = Path(temp).resolve()
            source = self.fixture(outer / "游戏 A")
            pack = outer / "原资料 & 工作"
            pair = self.review_pair(pack, source, "旧稿-cn")
            tools = outer / "Resources/hanhua/tools"
            tools.mkdir(parents=True)
            (pack / "tools").mkdir()
            for name in ("one_click_rm.py", "rm_text_review.py"):
                (pack / "tools" / name).write_text("raise SystemExit('unverified')", encoding="utf-8")
            (tools / "one_click_rm.py").write_text(
                "import json, sys\nfrom pathlib import Path\n"
                "dest = Path(sys.argv[sys.argv.index('--output-root') + 1]) / '旧稿-cn'\n"
                "print(json.dumps(dict(output=str(dest), message=json.dumps(sys.argv))))\n", encoding="utf-8")
            (tools / "rm_text_review.py").write_text("import json, sys\nprint(json.dumps(sys.argv))\n", encoding="utf-8")

            def run(request, **kwargs):
                events = []
                job = game_assistant.execute(game_assistant.plan(request, source), report=events.append,
                                             sakura_session=lambda report: contextlib.nullcontext({}), **kwargs)
                self.assertTrue(job.done.wait(10), events)
                self.assertIsNone(job.error, events)
                self.assertEqual(0, job.returncode, events)
                return [json.loads(line) for line in events if line.startswith("[")]

            with mock.patch.object(game_assistant, "__file__", str(tools / "game_assistant.py")), \
                    mock.patch.object(game_assistant, "__loader__", None), \
                    mock.patch.dict(os.environ, HANHUA_PACK_ROOT=str(pack)):
                translated, reviewed = run("汉化游戏，检查装备")
                self.assertEqual(str(tools / "one_click_rm.py"), translated[0])
                self.assertEqual(1, translated.count("--output-root"))
                self.assertEqual(str(pack), translated[translated.index("--output-root") + 1])
                self.assertIn(str(source), translated)
                self.assertEqual([str(tools / "rm_text_review.py"), "--review", pair["review"],
                                  "--work", pair["work"], "--engine", "local"], reviewed)
                self.assertEqual([reviewed], run("复查装备", review_dir=pair["review"], work_dir=pair["work"]))

                # Only the bridge can supply standalone entry points. A plain
                # selected pack above must never be searched for scripts.
                launchers = {}
                verified = outer / "已核验的旧入口"
                verified.mkdir()
                for name in ("one_click_rm.py", "rm_text_review.py"):
                    launchers[name] = verified / name
                    launchers[name].write_bytes((tools / name).read_bytes())
                with mock.patch.object(game_assistant, "__loader__", mock.Mock(local_ai_launchers=launchers)):
                    rerun, reopened = run("汉化游戏，检查装备")
                    self.assertEqual([str(launchers["one_click_rm.py"]), *translated[1:]], rerun)
                    self.assertEqual([str(launchers["rm_text_review.py"]), *reviewed[1:]], reopened)
                    self.assertEqual([reopened], run("复查装备", review_dir=pair["review"], work_dir=pair["work"]))

    def test_translation_opens_catalog_review_after_model_session_ends(self):
        with tempfile.TemporaryDirectory() as temp:
            outer = Path(temp)
            source = self.fixture(outer / "source")
            tools = outer / "pack" / "tools"; tools.mkdir(parents=True)
            for name in ("one_click_rm.py", "rm_text_review.py"):
                (tools / name).write_text("# fixture", encoding="utf-8")
            planned = game_assistant.plan("翻译这款游戏，检查技能和道具", source, tools_root=tools)
            events, states = [], []
            class Session:
                def __enter__(self): states.append("opened"); return {"HANHUA_LOCAL_PORT": "19135"}
                def __exit__(self, *_): states.append("closed"); return False
            def popen(command, **kwargs):
                if len(states) == 1:
                    output = tools.parent / "source-cn"; work = tools.parent / "work" / output.name
                    output.mkdir(); work.mkdir(parents=True)
                    (output / "来源.txt").write_text(str(source.resolve()), encoding="utf-8")
                    (work / "source.txt").write_text(str(source.resolve()), encoding="utf-8")
                    (work / "locations.json").write_text("{}", encoding="utf-8")
                    (work / "ManualTransFile.json").write_text("{}", encoding="utf-8")
                child = mock.Mock(); child.stdout = []; child.wait.return_value = 0
                return child
            with mock.patch.object(game_assistant.subprocess, "Popen", side_effect=popen) as launched:
                execution = game_assistant.execute(planned, tools_root=tools, report=events.append,
                                                   sakura_session=lambda report: Session())
                self.assertTrue(execution.done.wait(2))
            self.assertEqual(2, launched.call_count)
            self.assertEqual("closed", states[-1])
            self.assertIn("rm_text_review.py", launched.call_args_list[1].args[0][4])
            self.assertTrue(any("正在打开装备和技能复核" in event for event in events))


if __name__ == "__main__":
    unittest.main()
