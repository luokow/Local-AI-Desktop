"""Offline integration tests. Every writable path belongs to the temporary pack."""
import hashlib
import json
import os
from pathlib import Path
import py_compile
import re
import stat
import subprocess
import sys
import tempfile
import unittest


TOOLS = Path(__file__).resolve().parent
PROGRAM = TOOLS.parent / "link_local_ai_tools.py"
PYTHON = [sys.executable, "-B", "-X", "utf8"]
PROBE = '''import json, os, sys, local_qwen
def main(args):
    print(json.dumps(dict(
        version=VERSION, helper=local_qwen.VERSION, helper_file=local_qwen.__file__,
        file=__file__, name=__name__, origin=__spec__.origin if __spec__ else None,
        argv0=sys.argv[0], args=args, cwd=os.getcwd(),
        pack=os.getenv("HANHUA_PACK_ROOT"), work=os.getenv("LOCAL_AI_HANHUA_WORK_ROOT"),
        mit=os.getenv("HANHUA_MIT_ROOT"), vendor=os.getenv("HANHUA_UNITY_VENDOR"),
        glossary=os.getenv("HANHUA_GLOSSARY"), model=os.getenv("HANHUA_LOCAL_MODEL"))))
    return 23
if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
'''


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def inventory(root):
    return {p.relative_to(root).as_posix(): digest(p) for p in root.rglob("*") if p.is_file()}


class LinkTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="汉化 兼容 ", dir=TOOLS.parents[1])
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pack = self.root / "原工具 和作品"
        self.app = self.root / "应用 目录"
        self.old = self.pack / "tools"
        self.new = self.app / "Resources/hanhua/tools"
        self.game = self.root / "拖入的 游戏 % !"
        self.manifest = self.app / "release-manifest.json"
        self.comparison = self.root / "comparison.json"
        for folder in self.old, self.new, self.game:
            folder.mkdir(parents=True)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("HANHUA_", "LOCAL_AI_", "PYTHON", "QWEN_"))}
        for key in ("TMP", "TEMP", "TMPDIR", "HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA"):
            self.env[key] = str(self.root)
        self.env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1",
                        QWEN_LOCAL_CHAT_ROOT=str(self.root / "no settings"),
                        LOCALAI_MEMOS_HOME=str(self.root / "no memos"),
                        HANHUA_CLOUD_CONFIG=str(self.root / "no cloud configuration"))
        for folder, version in ((self.old, "old"), (self.new, "app")):
            for name in ("one_click_rm.py", "rm_text_review.py", "one_click_unity.py"):
                (folder / name).write_text(f"VERSION = {version!r}\n" + PROBE, encoding="utf-8")
            (folder / "local_qwen.py").write_text(f"VERSION = {version!r}\n", encoding="utf-8")
        (self.new / "api_reconcile.py").write_bytes(b"API = 1\n")
        (self.old / "switch_mtool_engine.py").write_bytes(b"print('MTool')\r\n")
        (self.old / "setup_lg_config.py").write_bytes(b"# LinguaGacha")
        (self.old / "test_local_qwen.py").write_bytes(b"# tests")
        (self.pack / "点我翻译游戏.bat").write_bytes(b"@echo off\r\n")
        (self.app / "QwenLocalChat.WinUI.exe").write_bytes(b"fixture only")
        self.publish()
        self.snapshot()

    def publish(self, version="1.0.14.186"):
        exe = self.app / "QwenLocalChat.WinUI.exe"
        files = [{"Path": str(p.relative_to(self.app)).replace("/", "\\"),
                  "Length": p.stat().st_size, "Sha256": digest(p)}
                 for p in sorted(self.app.rglob("*")) if p.is_file() and p != self.manifest]
        write_json(self.manifest, dict(Version=version, Executable=exe.name,
                                      ExecutableSha256=digest(exe), Files=files))

    def snapshot(self):
        old = {p.name: digest(p) for p in self.old.glob("*.py")}
        new = {p.name: digest(p) for p in self.new.glob("*.py")}
        entries = {}
        for name in sorted(old.keys() | new.keys()):
            status = ("bundled_only" if name not in old else "independent_only" if name not in new
                      else "same" if old[name] == new[name] else "different")
            entries[name] = dict(independent=old.get(name), bundled=new.get(name), status=status)
        write_json(self.comparison, dict(version="1.0.14.186", manifest=digest(self.manifest),
                   standalone=str(self.old), bundled=str(self.new), entries=entries,
                   standaloneBat={p.name: digest(p) for p in self.pack.glob("*.bat")}))

    def python(self, *args, code=0, cwd=None, **env):
        result = subprocess.run([*PYTHON, *args], cwd=cwd or self.game, env=self.env | env,
                                capture_output=True, encoding="utf-8", timeout=20)
        self.assertEqual(code, result.returncode, result.stderr + result.stdout)
        return result

    def control(self, action="link", *args, code=0):
        options = [] if action == "rollback" else ["--install-root", self.app]
        return self.python(PROGRAM, action, "--pack-root", self.pack, "--comparison",
                           self.comparison, *options, *args, code=code)

    def test_forward_old_rpg_command(self):
        self.control()
        args = ["--local", str(self.game), "第二部 & 中文"]
        result = self.python(self.old / "one_click_rm.py", *args, code=23,
                             HANHUA_PACK_ROOT="stale", HANHUA_GLOSSARY="こねこ=猫")
        got = json.loads(result.stdout)
        self.assertEqual(("app", "app"), (got["version"], got["helper"]))
        self.assertEqual(str(self.new / "local_qwen.py"), got["helper_file"])
        self.assertEqual(str(self.new / "one_click_rm.py"), got["file"])
        self.assertEqual(got["file"], got["argv0"])
        self.assertEqual("__main__", got["name"])
        self.assertEqual([*args, "--output-root", str(self.pack)], got["args"])
        self.assertEqual(str(self.game), got["cwd"])
        self.assertEqual(str(self.pack), got["pack"])
        self.assertEqual(str(self.pack / "work"), got["work"])
        self.assertEqual(str(self.root / "tools/manga-image-translator"), got["mit"])
        self.assertIsNone(got["vendor"])
        self.assertEqual("こねこ=猫", got["glossary"])

    def test_assistant_children_cannot_change_source_after_start(self):
        # Exercise two fresh interpreters through the real shims. Simulate
        # damage between translation and review, then repair between old jobs.
        probe = """import subprocess, sys
from pathlib import Path
entry, vendor, action = map(Path, sys.argv[1:])
def run():
    return subprocess.call([sys.executable, "-B", "-X", "utf8", str(entry)])
assert run() == 23
if action.name == 'damage':
    vendor.rename(vendor.with_suffix('.saved'))
elif action.name == 'repair':
    vendor.with_suffix('.saved').rename(vendor)
raise SystemExit(run())
"""
        for folder in (self.old, self.new):
            (folder / "game_assistant.py").write_text(probe, encoding="utf-8")
        vendor = self.new / "vendor/repak/repak.exe"
        vendor.parent.mkdir(parents=True)
        vendor.write_bytes(b"not executable")
        self.publish()
        self.snapshot()
        self.control()
        args = [self.old / "game_assistant.py", self.old / "rm_text_review.py", vendor]

        def versions(result):
            return [json.loads(s)["version"] for s in result.stdout.splitlines()]

        self.assertEqual(["app", "app"], versions(self.python(*args, "normal", code=23)))
        stopped = self.python(*args, "damage", code=1)
        self.assertIn("重新打开", stopped.stderr)
        self.assertEqual(["app"], versions(stopped))
        self.assertEqual(["old", "old"], versions(self.python(*args, "repair", code=23)))
        self.assertEqual(["app", "app"], versions(self.python(*args, "normal", code=23)))

    def test_old_entry_keeps_the_active_workspace_screenshot_interpreter(self):
        for folder in self.old, self.new:
            for name in ("vision_ocr.py", "local_qwen.py"):
                (folder / name).write_bytes((TOOLS / name).read_bytes())
        self.publish()
        self.snapshot()
        self.control()
        workspace = self.root / "Local AI"
        data = workspace / "data"
        data.mkdir(parents=True)
        (workspace / "workspace.txt").write_text(str(workspace), encoding="utf-8-sig")
        custom = self.root / "另选环境"
        default = self.root / "tools/manga-image-translator"

        def check(pack, setting, expected, **env):
            write_json(data / "settings.json", dict(hanhua_pack_root=str(pack), hanhua_mit_root=setting))
            result = self.python("-c", "import sys; sys.path.insert(0,sys.argv[1]);"
                                 "import vision_ocr; print(vision_ocr._paths()[0])", self.old, **env)
            self.assertEqual(expected / ".venv/Scripts/python.exe", Path(result.stdout.strip()))

        check(self.pack, str(custom), custom, QWEN_LOCAL_CHAT_ROOT=str(workspace))
        check(self.pack, str(custom), custom, QWEN_LOCAL_CHAT_ROOT="")
        check(self.pack, str(custom), self.root, QWEN_LOCAL_CHAT_ROOT=str(workspace), HANHUA_MIT_ROOT=str(self.root))
        check(self.game, str(custom), default, QWEN_LOCAL_CHAT_ROOT=str(workspace))
        check(self.pack, "relative", default, QWEN_LOCAL_CHAT_ROOT=str(workspace))
        check(self.pack, None, default, QWEN_LOCAL_CHAT_ROOT=str(workspace))

    def test_native_windows_pipe_can_read_chinese_report_paths(self):
        # A hidden PowerShell process can decode native pipes using the OEM code page.
        for action in ("check", "link", "rollback"):
            raw = self.control(action).stdout.encode("utf-8")
            for encoding in ("utf-8", "cp936"):
                report = json.loads(raw.decode(encoding))
                self.assertEqual(str(self.app), report["install"])
                self.assertEqual(str(self.pack / ".local-ai-tools/originals"), report["backup"])

    def test_preview_link_and_rollback_only_registered_py(self):
        vendor = self.old / "vendor/unity"
        vendor.mkdir(parents=True)
        (vendor / "user.zip").write_bytes(b"my plugin")
        (self.old / "untracked.py").write_bytes(b"my edit")
        (self.pack / "mit_pre_dict.txt").write_bytes(b"custom")
        (self.pack / "work").mkdir()
        (self.pack / "work/手改.json").write_bytes(b"old work")
        before, app = inventory(self.pack), inventory(self.app)
        managed = {"one_click_rm.py", "one_click_unity.py", "rm_text_review.py", "local_qwen.py"}
        check = json.loads(self.control("check").stdout)
        self.assertEqual(managed, set(check["managed"]))
        self.assertEqual(before, inventory(self.pack))
        receipt = json.loads(self.control().stdout)
        after = inventory(self.pack)
        self.assertEqual(4, receipt["changed"])
        self.assertEqual({"tools/" + n for n in managed},
                         {name for name in before if after.get(name) != before[name]})
        self.assertFalse((self.old / "api_reconcile.py").exists())
        for name in managed:
            self.assertEqual(before["tools/" + name], digest(Path(receipt["backup"]) / name))
        self.assertEqual(0, json.loads(self.control().stdout)["changed"])
        self.assertEqual(after, inventory(self.pack))
        self.assertEqual(app, inventory(self.app))
        self.app.rename(self.root / "removed")
        self.assertEqual(4, json.loads(self.control("rollback").stdout)["changed"])
        restored = inventory(self.pack)
        self.assertEqual(before, {k: restored[k] for k in before})
        self.assertEqual(0, json.loads(self.control("rollback").stdout)["changed"])
        result = self.python(self.old / "one_click_rm.py", "--local", code=23)
        got = json.loads(result.stdout)
        self.assertEqual(("old", "old", ["--local"]), (got["version"], got["helper"], got["args"]))

    def test_refuse_hand_edits_before_link_or_rollback(self):
        edited = self.old / "rm_text_review.py"
        original = edited.read_bytes()
        edited.write_bytes(original + b"# manual edit")
        before = inventory(self.pack)
        self.assertIn(edited.name, self.control(code=2).stderr)
        self.assertEqual(before, inventory(self.pack))
        edited.write_bytes(original)
        self.control()
        edited.write_bytes(b"# user changed this wrapper")
        linked = inventory(self.pack)
        for action in ("link", "rollback"):
            self.assertIn(edited.name, self.control(action, code=2).stderr)
            self.assertEqual(linked, inventory(self.pack))

    def test_rollback_refuses_damaged_backup_before_any_restore(self):
        self.control()
        bad = self.pack / ".local-ai-tools/originals/rm_text_review.py"
        bad.write_bytes(b"truncated")
        before = inventory(self.pack)
        self.assertIn(bad.name, self.control("rollback", code=2).stderr)
        self.assertEqual(before, inventory(self.pack))

    def test_missing_or_changed_release_falls_back_as_one_unit(self):
        self.control()
        entry = self.old / "one_click_rm.py"
        args = ["--local", str(self.game)]

        def fallback():
            result = self.python(entry, *args, code=23)
            self.assertIn("fallback", result.stderr.lower())
            got = json.loads(result.stdout)
            self.assertEqual(("old", "old"), (got["version"], got["helper"]))
            self.assertEqual(str(entry), got["file"])
            self.assertEqual(str(self.old / "local_qwen.py"), got["helper_file"])
            self.assertEqual(args, got["args"])

        for path in (self.new / "local_qwen.py", self.new / entry.name,
                     self.new / "api_reconcile.py", self.manifest, self.app):
            with self.subTest(path=path.name):
                moved = path.rename(self.root / "missing")
                try:
                    fallback()
                finally:
                    moved.rename(path)
        (self.new / "local_qwen.py").write_bytes(b"raise AssertionError('not verified')")
        fallback()

    def test_missing_or_modified_hanhua_resource_uses_complete_backup_before_any_worker_starts(self):
        reader = self.new / "vendor/repak/repak.exe"
        dictionary = self.new.parent / "mit_pre_dict.txt"
        reader.parent.mkdir(parents=True)
        reader.write_bytes(b"inert")
        dictionary.write_bytes(b"custom")
        self.publish()
        self.snapshot()
        self.control()
        for p in (reader, dictionary):
            original = p.read_bytes()
            for content in (None, b"x" * len(original), original):
                if content is None:
                    p.unlink()
                else:
                    p.write_bytes(content)
                result = self.python(self.old / "one_click_rm.py", "--dry-run", code=23)
                got = json.loads(result.stdout)
                expected = "app" if content == original else "old"
                self.assertEqual((got["version"], got["helper"]), (expected, expected))
                self.assertEqual("Local AI fallback" in result.stderr, expected == "old")

    def test_running_target_failure_is_never_retried_on_old_code(self):
        (self.new / "rm_text_review.py").write_bytes(b"raise RuntimeError('business failure')\n")
        self.publish()
        self.snapshot()
        self.control()
        result = self.python(self.old / "rm_text_review.py", code=1)
        self.assertIn("business failure", result.stderr)
        self.assertNotIn("fallback", result.stderr.lower())
        self.assertEqual("", result.stdout)

    def test_app_republishes_only_for_the_registered_pack_and_exact_entry(self):
        import shutil
        for script in TOOLS.glob("*.py"):
            if not script.name.startswith("test_"):
                (self.new / script.name).write_bytes(script.read_bytes())
        self.publish()
        self.snapshot()
        probe = """import sys,json,ast,os
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import local_qwen as q,unity_xuat as u
p=Path(sys.argv[1])
b=u.write_play_bridge(Path.cwd())
literal=next(n.value for n in ast.walk(ast.parse(b.read_text('ascii'))) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='tools' for t in n.targets))
print(json.dumps([str(q.launcher_path(p/'rm_text_review.py')),ast.literal_eval(literal)]))
"""
        def check(pack, rpg, unity):
            out = self.python("-I", "-c", probe, self.new, HANHUA_PACK_ROOT=str(pack))
            self.assertEqual(json.loads(out.stdout), [str(rpg / "rm_text_review.py"), str(unity)])

        check(self.pack, self.new, self.new)
        self.control()
        check(self.pack, self.old, self.old)
        foreign = self.root / "未接入目录"
        shutil.copytree(self.pack, foreign)
        check(foreign, self.new, self.new)
        launcher = self.old / "rm_text_review.py"
        previous = launcher.read_bytes()
        launcher.write_bytes(b"raise RuntimeError('untrusted')")
        check(self.pack, self.new, self.old)
        launcher.write_bytes(previous)
        self.control("rollback")
        check(self.pack, self.new, self.new)

    def test_rebuilt_launchers_follow_the_verified_old_entry_and_survive_app_removal(self):
        # Regenerate using the actual publishers, then start the generated
        # commands against an inert game and a fake GUI entry.
        for p in TOOLS.glob("*.py"):
            if not p.name.startswith("test_") and p.name != "one_click_unity.py":
                (self.new / p.name).write_bytes(p.read_bytes())
        with (self.new / "local_qwen.py").open("ab") as stream:
            stream.write(b"\nVERSION = 'app'\n")
        (self.old / "unity_xuat.py").write_bytes(b"# former implementation")
        (self.old / "rm_ui_session.py").write_bytes(b"# old shortcut target")
        self.publish()
        self.snapshot()
        self.control()
        self.python("-c", """import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import rm_text_review as review, unity_xuat as u
review.TextReview = lambda *args: type('State', (), {'refresh_destination_baseline': lambda self: None})()
review.publish(Path.cwd(), Path.cwd(), Path.cwd())
u.write_play_bridge(Path.cwd())
if sys.platform == "win32":
    import rm_ui_session as tex
    from types import SimpleNamespace
    state = Path.cwd() / "state"
    state.mkdir()
    tex._shortcut(SimpleNamespace(dest=Path.cwd(), state=state, work=Path.cwd()))
""", self.old)
        if sys.platform == "win32":
            import pythoncom
            from win32com.shell import shell
            link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
            link.QueryInterface(pythoncom.IID_IPersistFile).Load(str(self.game / "复核游戏贴图.lnk"))
            self.assertIn(str(self.old / "rm_ui_session.py"), link.GetArguments())
            self.assertEqual(self.old, Path(link.GetWorkingDirectory()))
        bat = self.game / "复核游戏正文.bat"
        self.assertIn(str(self.old / "rm_text_review.py"), bat.read_text("utf-8"))
        bridge = self.game / "BepInEx/config/hanhua_unity_play.py"
        for version in ("app", "old"):
            if version == "old":
                self.manifest.unlink()
            got = json.loads(self.python(bridge, "--play", ".", code=23).stdout)
            self.assertEqual(version, got["version"])
        recovered = self.python(self.old / "rm_text_review.py", "--review", ".", code=23)
        self.assertEqual("old", json.loads(recovered.stdout)["version"])

    def test_existing_unity_bridge_imports_current_then_backed_up_module(self):
        # Generate the actual play bridge before linking. Only its Python import
        # and main(args) run, against the harmless probe, never a game.
        self.python("-c", "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
                    "import unity_xuat as u; u.TOOLS=Path(sys.argv[2]); "
                    "u.write_play_bridge(Path.cwd(), local_model='旧版 模型', local_port='18136')",
                    TOOLS, self.old)
        bridge = self.game / "BepInEx/config/hanhua_unity_play.py"
        original = bridge.read_bytes()
        # Even outside the pack, Python also places the launcher folder on
        # sys.path. It must not supply bridge dependencies.
        (bridge.parent / "hashlib.py").write_bytes(b"raise RuntimeError('game folder searched')\n")
        self.control()
        for version, tools in (("app", self.new), ("old", self.old)):
            if version == "old":
                self.manifest.unlink()
            result = self.python(bridge, "--play", ".", code=23)
            got = json.loads(result.stdout)
            self.assertEqual((version, version), (got["version"], got["helper"]))
            self.assertEqual("one_click_unity", got["name"])
            self.assertEqual(str(tools / "one_click_unity.py"), got["file"])
            self.assertEqual(got["file"], got["origin"])
            self.assertEqual(str(bridge), got["argv0"])
            self.assertEqual(["--play", "."], got["args"])
            self.assertEqual(str(self.game), got["cwd"])
            self.assertEqual("旧版 模型", got["model"])
            self.assertEqual(original, bridge.read_bytes())

    def test_upgrade_in_place_and_explicit_paths(self):
        self.control()
        output = str(self.root / "另一个 输出")
        args = ["--output-root", output, "--dry-run", str(self.game)]
        for name in ("one_click_rm.py", "local_qwen.py"):
            path = self.new / name
            path.write_bytes(path.read_bytes().replace(b"'app'", b"'new'"))
        self.publish("1.0.14.187")
        before = inventory(self.app)
        result = self.python(self.old / "one_click_rm.py", *args, code=23,
                             HANHUA_MIT_ROOT="旧 MIT", HANHUA_UNITY_VENDOR="插件 目录",
                             LOCAL_AI_HANHUA_WORK_ROOT="已有 工作区")
        got = json.loads(result.stdout)
        self.assertEqual(("new", "new"), (got["version"], got["helper"]))
        self.assertEqual(args, got["args"])
        self.assertEqual(("旧 MIT", "插件 目录", "已有 工作区"),
                         (got["mit"], got["vendor"], got["work"]))
        self.assertEqual(before, inventory(self.app))

    def test_different_installation_requires_rollback_then_can_reuse_original_backup(self):
        receipt = json.loads(self.control().stdout)
        backup = Path(receipt["backup"])
        original = inventory(backup)
        self.app = self.app.rename(self.root / "迁移后 应用")
        linked = inventory(self.pack)
        self.control(code=2)
        self.assertEqual(linked, inventory(self.pack))
        self.control("rollback")
        restored = inventory(self.pack)
        self.control("check")
        self.assertEqual(restored, inventory(self.pack))
        self.control()
        result = self.python(self.old / "one_click_rm.py", code=23)
        self.assertEqual(str(self.app / "Resources/hanhua/tools/one_click_rm.py"),
                         json.loads(result.stdout)["file"])
        self.assertEqual(original, inventory(backup))
        self.control("rollback")
        self.assertEqual(original["one_click_rm.py"], digest(self.old / "one_click_rm.py"))

    def test_changed_batch_does_not_block_safe_rollback(self):
        entry = self.old / "one_click_rm.py"
        original = digest(entry)
        self.control()
        bat = self.pack / "点我翻译游戏.bat"
        bat.write_bytes(b"@rem hand changed\r\n")
        after = inventory(self.pack)
        self.control("check", code=2)
        self.assertEqual(after, inventory(self.pack))
        self.control("rollback")
        self.assertEqual(b"@rem hand changed\r\n", bat.read_bytes())
        self.assertEqual(original, digest(entry))

    def test_preloaded_foreign_module_cannot_mix_with_release(self):
        self.control()
        result = self.python("-c", "import sys, types; sys.path.insert(0, sys.argv[1]); "
                             "sys.modules['local_qwen']=types.ModuleType('local_qwen'); "
                             "import one_click_unity", self.old, code=1)
        self.assertIn("local_qwen", result.stderr)

    def test_check_rejects_bad_manifest_before_writes(self):
        self.publish("1.0.14.187")
        good = self.manifest.read_bytes()
        before = inventory(self.pack)
        for case in ("version", "executable", "exe-hash", "length", "digest", "collision",
                     "traversal", "missing-shared", "unlisted", "path-type", "duplicate-key"):
            with self.subTest(case=case):
                m = json.loads(good)
                rows = m["Files"]
                row = next(r for r in rows if r["Path"].endswith("local_qwen.py"))
                if case == "version":
                    m["Version"] = "unknown"
                elif case == "executable":
                    m["Executable"] = "some-other.exe"
                elif case == "exe-hash":
                    m["ExecutableSha256"] = "0" * 64
                elif case == "length":
                    row["Length"] += 1
                elif case == "digest":
                    row["Sha256"] = "0" * 64
                elif case == "collision":
                    rows.append(dict(row, Path=row["Path"].upper().replace("\\", "/")))
                elif case == "traversal":
                    rows.append(dict(row, Path="Resources/hanhua/tools/../../../extra.py"))
                elif case == "missing-shared":
                    rows.remove(row)
                elif case == "unlisted":
                    rows[:] = [r for r in rows if not r["Path"].endswith("api_reconcile.py")]
                elif case == "path-type":
                    row["Path"] = 1
                write_json(self.manifest, m)
                if case == "duplicate-key":
                    self.manifest.write_bytes(b'{"Version":"9.9.9",' + good[1:])
                error = self.control("check", code=2).stderr
                self.assertNotIn("Traceback", error)
                self.assertEqual(before, inventory(self.pack))
        self.manifest.write_bytes(good)
        (self.app / "QwenLocalChat.WinUI.exe").write_bytes(b"changed")
        self.control(code=2)
        self.assertEqual(before, inventory(self.pack))

    def test_checked_baseline_and_candidate_are_bound_to_inputs(self):
        good = self.comparison.read_bytes()
        before = inventory(self.pack)
        for case in ("wrong-root", "bad-status", "wrong-release-hash", "wrong-bundled",
                     "missing-entry", "unsafe-script", "bat-hash"):
            with self.subTest(case=case):
                c = json.loads(good)
                entry = c["entries"]["one_click_rm.py"]
                if case == "wrong-root":
                    c["standalone"] = str(self.game)
                elif case == "bad-status":
                    entry["status"] = "independent_only"
                elif case == "wrong-release-hash":
                    c["manifest"] = "f" * 64
                elif case == "wrong-bundled":
                    entry["bundled"] = "f" * 64
                elif case == "missing-entry":
                    del c["entries"]["one_click_unity.py"]
                elif case == "unsafe-script":
                    c["entries"]["../other.py"] = entry
                elif case == "bat-hash":
                    c["standaloneBat"]["点我翻译游戏.bat"] = "f" * 64
                write_json(self.comparison, c)
                self.control("check", code=2)
                self.assertEqual(before, inventory(self.pack))
        self.comparison.write_bytes(good)
        self.publish("1.0.14.187")
        self.control("link", "--manifest-sha256", "0" * 64, code=2)
        self.assertEqual(before, inventory(self.pack))
        report = json.loads(self.control("check", "--manifest-sha256", digest(self.manifest)).stdout)
        self.assertEqual(digest(self.manifest), report["manifest"])
        self.assertEqual("1.0.14.187", report["version"])

    def test_aliased_file_and_overlapping_installation_are_refused(self):
        file = self.old / "local_qwen.py"
        other = self.game / "手改.py"
        other.hardlink_to(file)
        before = inventory(self.pack)
        self.control(code=2)
        self.assertEqual(before, inventory(self.pack))
        self.assertEqual(before["tools/local_qwen.py"], digest(other))
        other.unlink()
        self.app = self.app.rename(self.pack / "nested")
        before = inventory(self.pack)
        self.control(code=2)
        self.assertEqual(before, inventory(self.pack))

    def test_unregistered_old_python_does_not_feed_new_code(self):
        for name in ("hashlib.py", "argparse.py", "local_extras.py"):
            (self.old / name).write_bytes(b"raise RuntimeError('old folder was searched')\n")
        (self.new / "local_qwen.py").write_bytes(
            b"import importlib.util\nassert importlib.util.find_spec('local_extras') is None\n"
            b"VERSION = 'app'\n")
        self.publish()
        self.snapshot()
        self.control()
        got = self.python(self.old / "one_click_rm.py", "--local", code=23,
                          PYTHONPATH=str(self.old).upper() if os.name == "nt" else str(self.old))
        self.assertEqual("app", json.loads(got.stdout)["helper"])

    def test_existing_store_cannot_nominate_its_own_executable_bridge(self):
        self.control()
        self.control("rollback")
        store = self.pack / ".local-ai-tools"
        helper = store / "bridge.py"
        receipt = store / "link.json"
        helper.write_bytes(b"raise RuntimeError('untrusted pre-existing code')\n")
        state = json.loads(receipt.read_bytes())
        state["bridge"] = digest(helper)
        write_json(receipt, state)
        before = inventory(self.pack)
        self.control(code=2)
        self.assertEqual(before, inventory(self.pack))

    def test_import_cannot_bypass_wrapper_via_package(self):
        entry = self.old / "one_click_unity.py"
        folder = entry.with_suffix("")
        folder.mkdir()
        init = folder / "__init__.py"
        init.write_bytes(b"VERSION = 'package'\n")
        before = inventory(self.pack)
        self.control("check", code=2)
        self.assertEqual(before, inventory(self.pack))

    def test_unchecked_cache_blocked_but_verified_cache_untouched(self):
        entry = self.old / "one_click_unity.py"
        cache = self.old / "__pycache__" / f"one_click_unity.{sys.implementation.cache_tag}.pyc"
        py_compile.compile(str(entry), cfile=str(cache), doraise=True,
                           invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
        before = inventory(self.pack)
        self.control("check", code=2)
        self.assertEqual(before, inventory(self.pack))
        other = cache.rename(cache.with_name("one_click_unity.unused-interpreter.pyc"))
        self.control("check")
        py_compile.compile(str(entry), cfile=str(cache), doraise=True,
                           invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH)
        trusted = digest(cache)
        self.control()
        result = self.python("-c", "import sys; sys.path.insert(0, sys.argv[1]); "
                             "import one_click_unity; print(one_click_unity.VERSION)", self.old)
        self.assertEqual("app", result.stdout.strip())
        self.assertEqual(trusted, digest(cache))
        self.assertTrue(other.is_file())

    def test_legacy_only_clients_keep_their_dependency_and_environment(self):
        clients = ("switch_mtool_engine.py", "setup_lg_config.py", "test_local_qwen.py")
        for name in clients:
            (self.old / name).write_text(
                "import local_qwen, os, json, sys\n"
                "print(json.dumps([local_qwen.VERSION, local_qwen.__file__, "
                "os.getenv('HANHUA_PACK_ROOT'), sys.path[0]]))\n", encoding="utf-8")
        self.snapshot()
        before = {name: self.python(self.old / name).stdout for name in clients}
        self.control()
        for name in clients:
            with self.subTest(name=name):
                self.assertEqual(before[name], self.python(self.old / name).stdout)
        # A generated Unity launcher is outside tools, even if the game is inside the pack.
        client = self.pack / "旧作品/BepInEx/config/hanhua_unity_play.py"
        client.parent.mkdir(parents=True)
        client.write_text("import sys\nsys.path.insert(0, sys.argv[1])\n"
                          "import one_click_unity as u\nprint(u.local_qwen.VERSION)\n",
                          encoding="utf-8")
        self.assertEqual("app", self.python(client, self.old).stdout.strip())

    def test_interrupted_switch_cannot_mix_original_and_app(self):
        one = self.old / "one_click_rm.py"
        original = one.read_bytes()
        self.control()
        one.write_bytes(original)  # interrupted rollback, original main, siblings still wrapped
        result = self.python(one, "--local", code=23)
        got = json.loads(result.stdout)
        self.assertEqual(("old", "old"), (got["version"], got["helper"]))
        result = self.python(self.old / "rm_text_review.py", code=23)
        got = json.loads(result.stdout)
        self.assertEqual(("old", "old"), (got["version"], got["helper"]))
        self.assertIn("fallback", result.stderr.lower())
        self.assertEqual(1, json.loads(self.control().stdout)["changed"])
        got = json.loads(self.python(one, code=23).stdout)
        self.assertEqual(("app", "app"), (got["version"], got["helper"]))

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    def test_locked_destination_reverses_already_written_scripts(self):
        before = inventory(self.old)
        with (self.old / "rm_text_review.py").open("rb"):
            error = self.control(code=2).stderr
        self.assertIn("rm_text_review.py", error)
        self.assertEqual(before, inventory(self.old))
        self.control()
        linked = inventory(self.old)
        with (self.old / "rm_text_review.py").open("rb"):
            self.control("rollback", code=2)
        self.assertEqual(linked, inventory(self.old))
        self.control("rollback")
        self.assertEqual(before, inventory(self.old))

    def test_offline_rpg_reopen_edit_and_undo_using_real_workers(self):
        # The old command is generated before linking, in a disposable .186
        # layout. Only use a prefilled table, with no model or cloud settings.
        for script in TOOLS.glob("*.py"):
            if script.name.startswith("test_") or script.name in ("switch_mtool_engine.py", "setup_lg_config.py"):
                continue
            for folder in self.old, self.new:
                (folder / script.name).write_bytes(script.read_bytes())
        (self.game / "data").mkdir()
        write_json(self.game / "data/System.json", {"gameTitle": "旅の朝"})
        source = "船は出た。"
        write_json(self.game / "data/CommonEvents.json", [None, {"id": 1, "list": [
            {"code": 101, "parameters": ["", 0, 0, 2, ""]}, {"code": 401, "parameters": [source]}]}])
        original = inventory(self.game)
        dest = self.pack / (self.game.name + "-cn")
        work = self.pack / "work" / dest.name
        work.mkdir(parents=True)
        (work / "source.txt").write_text(str(self.game), encoding="utf-8")
        write_json(work / "ManualTransFile.json", {"旅の朝": "旅途的早晨", source: "船出发了。"})
        entry = self.old / "one_click_rm.py"
        review = dest / "复核游戏正文.bat"

        def line():
            return json.loads((dest / "data/CommonEvents.json").read_bytes())[1]["list"][1]["parameters"][0]

        def resume(**env):
            result = self.python(entry, "--progress-jsonl", self.game, cwd=self.pack, **env)
            self.assertNotIn("Local AI fallback", result.stderr)
            done = json.loads(result.stdout.splitlines()[-1])
            self.assertEqual(("done", str(dest)), (done["type"], done["output"]))
            self.assertEqual(str(self.game), (work / "source.txt").read_text("utf-8"))
            self.assertEqual(str(self.game), (dest / "来源.txt").read_text("utf-8"))
            self.assertEqual(original, inventory(self.game))

        resume()
        self.assertEqual("船出发了。", line())
        batch = review.read_bytes()
        args = [s.replace("%%", "%") for s in re.findall('"([^"]*)"', batch.decode("utf-8"))]
        expected = [sys.executable, str(self.old / "rm_text_review.py"), "--review",
                    str(dest), "--work", str(work), "--engine", "mt"]
        self.assertEqual(expected, args)
        self.publish()
        self.snapshot()
        before = inventory(self.app)
        for p in self.app.rglob("*"):
            if p.is_file():
                self.addCleanup(p.chmod, p.stat().st_mode)
                p.chmod(stat.S_IREAD)
        self.control()
        check = self.python(entry, "--local", "--dry-run", self.game, cwd=self.pack)
        self.assertIn(str(dest), check.stdout)
        imported = self.python("-c", "import sys; sys.path.insert(0,sys.argv[1]); import one_click_rm as m;"
                               "assert m.main(['--dry-run','--output-root',sys.argv[3],sys.argv[2]]) == 0;"
                               "assert m.main(['--dry-run',sys.argv[2]]) == 0", self.old, self.game, self.root / "另选")
        outputs = [line.removeprefix("中文副本: ") for line in imported.stdout.splitlines()
                   if line.startswith("中文副本: ")]
        self.assertEqual([str(self.root / "另选" / dest.name), str(dest)], outputs)
        self.python(*args[1:], "--source", source, "--translation", "船已启航。", "--apply")
        self.assertEqual("船已启航。", line())
        self.assertEqual(batch, review.read_bytes())
        # Observe the executed module separately from the regenerated launcher.
        # A path in the batch alone cannot tell which worker actually ran.
        hook = self.root / "observer"
        hook.mkdir()
        (hook / "sitecustomize.py").write_text(
            "import sys, os\n"
            "def observe(event, args):\n"
            "    if event == 'exec' and args[0].co_filename == os.environ['OBSERVE_SCRIPT']:\n"
            "        with open(os.environ['TRACE_FILE'], 'w', encoding='utf8') as f:\n"
            "            f.write(args[0].co_filename)\n"
            "sys.addaudithook(observe)\n", encoding="utf-8")
        trace = hook / "received.txt"
        expected_script = str(self.new / "rm_text_review.py")
        resume(PYTHONPATH=str(hook), OBSERVE_SCRIPT=expected_script, TRACE_FILE=str(trace))
        self.assertEqual(expected_script, trace.read_text("utf-8"))
        self.assertEqual("船已启航。", line())
        self.assertEqual(batch, review.read_bytes())
        self.python(*args[1:], "--source", source, "--revert", "--apply")
        self.assertEqual("船出发了。", line())
        self.assertEqual(original, inventory(self.game))
        self.assertEqual(before, inventory(self.app))
        self.control("rollback")
        self.assertEqual("船出发了。", line())


if __name__ == "__main__":
    unittest.main()
