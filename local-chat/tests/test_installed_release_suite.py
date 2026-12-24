"""Exercise the PowerShell entry, subprocess ordering and saved receipts on Windows.

App probes, .NET build and registration use fixtures with a private test mutex.
In particular a regression
that restarts customization after a late failure changes the external call log,
even if the summary still reports exactly 26 passes.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest

TESTS = Path(__file__).resolve().parent
# The published order before introducing continuations. Independent of the runner.
ORDER = """customization first-start theme-icons window-layout settings-layout close-prompt
theme_caption task_recovery hanhua_queue hanhua_submission video_relocation video_versions
first_question workspace_reconnect video_first_setup edit_regeneration chat_continuity
chat_reference chat_sources chat_progress chat_revision chat_manuscript chat_automatic
export_roundtrip chat_message_copy chat_stream_reading""".split()
SCRIPTS = dict(zip(ORDER, ["customization", "installed_release", "icons", "window_layout",
                          "settings_layout", "close_prompt"] + ORDER[6:]))
SPECIALISTS = ["product_transfer", "product_starters", "product_search"]

PROBE = r'''
import json, sys
from pathlib import Path
root = Path(__file__).resolve().parents[1]
out = Path(sys.argv[sys.argv.index("--out") + 1])
name = out.name
with (root / "calls").open("a") as f:
    print(name, file=f)
if name == "first-start":
    assert Path(sys.argv[sys.argv.index("--icon-script")+1]).is_file()
if name == "video_relocation":
    assert (root / "WorkspaceWindowProbe/fixtures/media/neutral-preview.mp4").is_file()
if name == "first_question" and (root / "model").exists():
    assert Path(sys.argv[sys.argv.index("--model")+1]).read_bytes() == b"GGUF"
actions = json.loads((root / "actions.json").read_text())
action = actions.get(name)
if action == "retire":
    (root / "results/candidate.json").write_text('{"Status":"RETIRED"}')
if action == "mutate":
    (root / "stage/QwenLocalChat.Core.dll").write_bytes(b"replaced")
if action == "edit":
    (root / "WorkspaceWindowProbe/chat_stream_reading.py").open("a").write("# changed\n")
out.mkdir(parents=True, exist_ok=True)
if action != "missing":
    evidence = {"status": "FAIL" if action == "fail" else "PASS"}
    if name == "first-start":
        exe = sys.argv[sys.argv.index("--exe")+1]
        evidence["executable"] = exe
        evidence["checks"] = {"launchPath": {"mode": "installed-path", "launchExecutable": exe}}
        if action == "copy":
            evidence["checks"]["launchPath"]["launchExecutable"] = "C:/copy/" + Path(exe).name
    if action == "other":
        evidence["executable"] = "C:/other/QwenLocalChat.WinUI.exe"
    if action == "stale":
        evidence["sha256"] = {"QwenLocalChat.Core.dll": "0"*64}
    (out / "receipt.json").write_text(json.dumps(evidence))
if action == "exit":
    sys.exit(17)
'''


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data, encoding="utf-8")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@unittest.skipUnless(sys.platform == "win32", "Windows PowerShell and Win32 desktop required")
class InstalledRelease(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory(prefix="local ai suite ")
        self.addCleanup(sandbox.cleanup)
        self.root = Path(sandbox.name) / "local-chat/tests"
        self.probe = self.root / "WorkspaceWindowProbe"
        self.stage = self.root / "stage"
        self.results = self.root / "results"
        self.entry = self.root / "verify-installed-release.ps1"
        self.record = self.results / "candidate.json"
        self.log = self.root / "calls"
        self.probe.mkdir(parents=True)
        self.results.mkdir()
        for name in [self.entry.name, "verify-winui-shell-icon.ps1"]:
            if (TESTS / name).exists():
                shutil.copyfile(TESTS / name, self.root / name)
        # The real desktop slot must stay available to the user. Exercise the
        # same contention guard between child processes of this fixture only.
        runner = "installed_release_suite.py"
        source_text = (TESTS / runner).read_text(encoding="utf-8")
        slot = r"Local\LocalAI-InstalledRelease-Probes"
        self.assertEqual(source_text.count(slot), 1)
        self.test_slot = f"{slot}-test-{os.getpid()}"
        write(self.root / runner, source_text.replace(slot, self.test_slot))
        source = TESTS / self.probe.name
        for name in ["fixtures", "theme_pairs.json", "WorkspaceWindowProbe.csproj", "StartupHook.cs"]:
            (shutil.copytree if (source/name).is_dir() else shutil.copyfile)(source/name, self.probe/name)
        for name in ["run", "operations", "geometry", "test_interface_resources", "test_reply",
                     "chat_customization", "media_customization", "glossary_customization",
                     "workspace_copy", "artwork_picker", "toggle_theme", "interface_language", "reading_scope",
                     "visual_shortcuts", "visual_writing", "visual_translation", "visual_homes", "visual_reading",
                     "visual_video"]:
            write(self.probe / (name + ".py"), "# isolated dependency\n")
        write(self.root / "StartupWindowProbe/shortcut_frames.py", "# frames\n")
        write(self.root.parent.parent / "runtime/workflows/minimax-h3-api.json", '{"workflow":1}')
        ui = self.root.parent / "src/QwenLocalChat.WinUI"
        for file in ["Assets/AppIconMark.png", "MainWindow.xaml", "Strings/zh-CN/Resources.resw",
                     "Strings/en-US/Resources.resw"]:
            write(ui / file, "fixture")
        for name in [*SCRIPTS.values(), *SPECIALISTS]:
            write(self.probe / (name + ".py"), "import run\n" + PROBE)
        write(self.probe / "customization.py", "import run, chat_customization, visual_writing\n" + PROBE)
        # A real transitive dependency of the submission probe.
        write(self.probe / "hanhua_submission.py", "if __name__ != '__main__': import hanhua_queue\n" + PROBE)
        for file in ["QwenLocalChat.WinUI.exe", "QwenLocalChat.WinUI.dll", "QwenLocalChat.Core.dll",
                     "resources.pri", "Assets/AppIcon.ico", "Resources/llama/llama-server.exe",
                     "Resources/runtime/model-service.example.json"]:
            write(self.stage / file, '{"port":18135}' if file.endswith(".json") else file)
        self.manifest = self.stage / "release-manifest.json"
        self.seal()
        write(self.root / "actions.json", "{}")
        write(self.root / "dotnet.cmd", r"""@echo off
if /i "%1" == "build" (
  echo build>>"%~dp0builds"
  set "dest=%~dp0WorkspaceWindowProbe\bin\Release\net10.0-windows10.0.26100.0"
) else (
  echo 10.0.404
  exit /b 0
)
if not exist "%dest%" mkdir "%dest%"
echo hook>"%dest%\WorkspaceWindowProbe.dll"
""")

    def seal(self):
        files = [{"Path": p.relative_to(self.stage).as_posix(), "Length": p.stat().st_size,
                  "Sha256": sha(p)} for p in self.stage.rglob("*") if p.is_file() and p != self.manifest]
        write(self.manifest, json.dumps({"Version": "1.0.12.76", "Files": files,
              "Executable": "QwenLocalChat.WinUI.exe", "ExecutableSha256": sha(self.stage / "QwenLocalChat.WinUI.exe")}))
        write(self.record, json.dumps({"Status": "READY", "ManifestSha256": sha(self.manifest),
              "Original": "old manuscript accepted", "Variant": "new topic accepted", "Control": "cancel preserved"}))

    def scope(self, *names, reason="Draft recovery and reopened versions",
              related="Checked data owners and adjacent controls. Other stores unchanged."):
        record = json.loads(self.record.read_text())
        record["Scope"] = dict(Groups=list(names), Reason=reason, Related=related)
        write(self.record, json.dumps(record))

    def install_copy(self):
        # Stub only Windows registration and shortcut lookups in the child shell.
        # Exercise the real PS argument checks, invocation, preflight and aggregation.
        self.installed = self.root / "ordinary install"
        shutil.copytree(self.stage, self.installed)
        shutil.copyfile(self.manifest, self.results / self.manifest.name)
        write(self.root.parent / "tools/get-installed-release.ps1", r"""
function Get-LocalAiInstalledRelease {
    [pscustomobject]@{Source='InnoUninstallKey'; Executable=$target; Version='1.0.12.76'}
}
""")
        write(self.root / "installed.ps1", r"""
$ErrorActionPreference = 'Stop'
$target = Join-Path $PSScriptRoot 'ordinary install\QwenLocalChat.WinUI.exe'
function Get-StartApps { [pscustomobject]@{Name='Local AI'; AppID=$target} }
function Test-Path($LiteralPath, $PathType) {
    if ($LiteralPath -like '*.lnk') { return $true }
    Microsoft.PowerShell.Management\Test-Path -LiteralPath $LiteralPath -PathType $PathType
}
function New-Object($ComObject) {
    if ($ComObject -ne 'Shell.Application') { throw 'Unexpected COM lookup' }
    $s = [pscustomobject]@{GetLink=[pscustomobject]@{Path=$target; Arguments=''; WorkingDirectory=(Split-Path $target)}}
    $s | Add-Member ScriptMethod NameSpace { $this }
    $s | Add-Member ScriptMethod ParseName { $this }
    return $s
}
$parameters = @{}
(Get-Content -Raw -Encoding UTF8 .\params.json | ConvertFrom-Json).PSObject.Properties |
    ForEach-Object { $parameters[$_.Name] = $_.Value }
& .\verify-installed-release.ps1 @parameters
""")

    def check(self, *options, actions=None, ok=True, installed=None):
        write(self.root / "actions.json", json.dumps(actions or {}))
        write(self.log, "")
        env = os.environ.copy()
        env.pop("PSModulePath", None)
        env["PATH"] = str(self.root) + os.pathsep + env["PATH"]
        command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                   "-File", str(self.entry), "-ReleaseDirectory", str(self.stage),
                   "-OutputDirectory", str(self.results), "-Python", sys.executable,
                   "-SkipShellRegistration", *map(str, options)]
        if installed is not None:
            write(self.root / "params.json", json.dumps(dict(
                ReleaseDirectory=str(self.installed), OutputDirectory=str(self.results),
                Python=sys.executable, **installed)))
            command = command[:command.index("-File")+1] + [str(self.root / "installed.ps1")]
        result = subprocess.run(command, capture_output=True, cwd=self.root, env=env, timeout=60)
        self.output = (result.stdout + result.stderr).decode("utf-8", errors="replace")
        self.assertEqual(result.returncode == 0, ok, self.output)
        return self.log.read_text().splitlines()

    def test_missing_icon_and_media_stop_before_build_or_first_window(self):
        for path in [self.root / "verify-winui-shell-icon.ps1",
                     self.probe / "fixtures/media/neutral-preview.mp4"]:
            with self.subTest(file=path.name):
                saved = path.read_bytes()
                path.unlink()
                try:
                    self.assertEqual(self.check(ok=False), [])
                    self.assertFalse((self.root / "builds").exists())
                    self.assertIn(path.name, self.output)
                finally:
                    path.write_bytes(saved)

    def test_unconfirmed_candidate_never_starts_the_suite(self):
        self.record.unlink()
        self.assertEqual(self.check(ok=False), [])
        self.assertIn("candidate.json", self.output)

    def test_same_build_retry_after_two_historical_failures(self):
        self.assertEqual(self.check(actions={"hanhua_submission": "fail"}, ok=False), ORDER[:10])
        self.assertEqual(self.check(actions={"chat_manuscript": "exit"}, ok=False), ORDER[9:22])
        with (self.probe / "chat_manuscript.py").open("a") as file:
            file.write("# corrected dialog wait\n")
        self.assertEqual(self.check(), ORDER[21:])
        self.assertFalse(list(self.results.glob("installed-*/receipt.json")))
        report = json.loads(next(self.results.glob("installed-*/grouped.json")).read_text())
        self.assertEqual(report["Status"], "GROUPS_PASS")
        self.assertFalse(report["Continuous"])
        self.assertEqual(report["Reused"], ORDER[:21])
        self.assertEqual(list(report["TaskReceipts"]), ORDER[6:])

    def test_replacement_stops_at_a_group_boundary(self):
        self.assertEqual(self.check(actions={"task_recovery": "retire"}, ok=False), ORDER[:8])
        self.assertFalse(list(self.results.glob("installed-*/receipt.json")))


    def test_only_group_before_freeze_and_consecutive_acceptance_afterwards(self):
        self.record.unlink()
        self.assertEqual(self.check("-PreflightOnly"), [])
        self.assertEqual(self.check("-Group", "chat_manuscript"), ["chat_manuscript"])
        self.assertFalse(list(self.results.glob("installed-*/receipt.json")))
        self.assertFalse((self.results / "candidate-progress.json").exists())
        self.seal()
        self.assertEqual(self.check(), ORDER)
        report = json.loads(next(self.results.glob("installed-*/receipt.json")).read_text())
        self.assertEqual(report["Status"], "PASS")
        self.assertTrue(report["Continuous"])
        self.assertIsNone(report["ShellRegistration"])
        self.assertEqual(report["ExecutableSha256"], sha(self.stage / "QwenLocalChat.WinUI.exe"))
        self.assertEqual(list(report["TaskReceipts"]), ORDER[6:])
        for key, group in zip(["Customization", "FirstStart", "ThemeIcons", "WindowLayout",
                               "SettingsLayout", "ClosePrompt"], ORDER):
            self.assertEqual(Path(report[key+"Receipt"]).parent.name, group)
        self.assertEqual(self.check("-Continuous", actions={"chat_message_copy": "fail"}, ok=False),
                         ORDER[:25])
        self.assertEqual(len(list(self.results.glob("installed-*/receipt.json"))), 1)

    def test_nonzero_exit_and_invalid_receipts_cannot_be_reused(self):
        self.assertEqual(self.check(actions={"theme_caption": "exit"}, ok=False), ORDER[:7])
        # Replace a passed receipt with another valid-looking success.
        changed = next(self.results.glob("installed-*/window-layout/receipt.json"))
        write(changed, '{"status":"PASS","other":"artifact"}')
        self.assertEqual(self.check(actions={"theme_caption": "missing"}, ok=False), ["theme_caption"])
        self.assertEqual(self.check(actions={"task_recovery": "fail"}, ok=False),
                         ["theme_caption", "window-layout", "task_recovery"])
        self.assertEqual(self.check(), ORDER[7:])

    def test_real_late_checker_fixes_do_not_restart_customization(self):
        import installed_release_suite as suite
        common, groups = suite.probe_inputs()
        for script, expected in [("style_library", ["theme-icons"]), ("visual_writing", ["customization"]),
                                 ("chat_sources", ["chat_sources"]), ("video_relocation", ["video_relocation"])]:
            with self.subTest(script=script):
                path = suite.PROBE / (script + ".py")
                self.assertNotIn(path, common)
                self.assertEqual([g for g, files in groups.items() if path in files], expected)

    def test_retry_keeps_unrelated_groups_but_rechecks_every_importer(self):
        # The submission group imports queue, which imports the changed helper.
        write(self.probe / "shared_picker.py", "# picker\n")
        write(self.probe / "hanhua_queue.py", "import shared_picker\n" + PROBE)
        self.assertEqual(self.check(actions={"video_versions": "fail"}, ok=False), ORDER[:12])
        write(self.probe / "shared_picker.py", "# corrected picker\n")
        self.assertEqual(self.check("-Group", "video_versions"), ["video_versions"])
        self.assertEqual(self.check(), ["hanhua_queue", "hanhua_submission"] + ORDER[12:])
        write(self.probe / "visual_writing.py", "# loaded by customization\n")
        self.assertEqual(self.check(), ["customization"])

    def test_changed_shared_inputs_or_new_build_force_all(self):
        self.assertEqual(self.check(actions={"video_versions": "fail"}, ok=False), ORDER[:12])
        write(self.probe / "run.py", "# new shared helper\n")
        self.assertEqual(self.check(actions={"theme_caption": "fail"}, ok=False), ORDER[:7])
        write(self.stage / "QwenLocalChat.Core.dll", "new product")
        self.assertEqual(self.check(ok=False), [])
        self.seal()
        self.assertEqual(self.check(), ORDER)

    def test_focused_retry_updates_only_the_same_open_candidate(self):
        self.assertEqual(self.check(actions={"theme_caption": "fail"}, ok=False), ORDER[:7])
        self.assertEqual(self.check("-Group", "theme_caption"), ["theme_caption"])
        self.assertEqual(self.check("-Group", "close-prompt", actions={"close-prompt": "fail"},
                                    ok=False), ["close-prompt"])
        self.assertEqual(self.check(), ["close-prompt"] + ORDER[7:])
        self.assertFalse(list(self.results.glob("installed-*/receipt.json")))

    def test_bad_receipt_identity_cannot_pass_even_with_zero_exit(self):
        for action in ["other", "stale"]:
            with self.subTest(action=action):
                self.assertEqual(self.check("-Group", "theme_caption", actions={"theme_caption": action},
                                            ok=False), ["theme_caption"])
        self.assertFalse(list(self.results.glob("installed-*/focused.json")))

    def test_recheck_only_changed_independent_script_and_unfinished_groups(self):
        self.assertEqual(self.check(actions={"video_versions": "fail"}, ok=False), ORDER[:12])
        with (self.probe / "theme_caption.py").open("a") as file:
            file.write("# new caption checker\n")
        self.assertEqual(self.check(), ["video_versions", "theme_caption"] + ORDER[12:])

    def test_other_preflight_dependencies_and_invalid_mode_combinations(self):
        for path in [self.probe / "chat_customization.py", self.root / "StartupWindowProbe/shortcut_frames.py",
                     self.probe / "fixtures/model-service.json",
                     self.root.parent.parent / "runtime/workflows/minimax-h3-api.json"]:
            with self.subTest(path=path.name):
                saved = path.read_bytes()
                path.write_bytes(b"{" if path.suffix == ".json" else b"")
                try:
                    self.assertEqual(self.check(ok=False), [])
                    self.assertIn(path.name, self.output)
                finally:
                    path.write_bytes(saved)
        for options in [("-Group", "typo"), ("-Group", "icons", "-Continuous"),
                        ("-RequireDesktopShortcut",), ("-ShellOnly",)]:
            self.assertEqual(self.check(*options, ok=False), [])
        self.assertFalse((self.root / "builds").exists())

    def test_valid_json_with_missing_profiles_is_not_ready(self):
        path = self.probe / "fixtures/video-model-profiles.json"
        write(path, '{"profiles":[]}')
        self.assertEqual(self.check(ok=False), [])
        self.assertIn(path.name, self.output)
        self.assertFalse((self.root / "builds").exists())

    def test_runtime_display_guard_releases_the_desktop_on_failure(self):
        from unittest.mock import patch
        import installed_release_suite as suite
        with patch.object(suite.win32service, "OpenInputDesktop") as opened, \
                patch.object(suite.win32service, "GetUserObjectInformation", return_value="Winlogon"):
            with self.assertRaisesRegex(ValueError, "desktop"):
                suite.display()
            opened.return_value.CloseDesktop.assert_called_once()

    def test_unchanged_complete_results_do_not_repeat_the_windows(self):
        self.assertEqual(self.check(), ORDER)
        self.assertEqual(self.check(), [])
        report = json.loads(next(self.results.glob("installed-*/grouped.json")).read_text())
        self.assertEqual(report["Reused"], ORDER)
        self.assertFalse(report["Continuous"])
        self.assertEqual(report["ManifestSha256"], sha(self.manifest))
        self.assertEqual(len(list(self.results.glob("installed-*/receipt.json"))), 1)

    def test_incomplete_or_stale_readiness_is_rejected(self):
        baseline = json.loads(self.record.read_text())
        for changes in [{"Control": " "}, {"ManifestSha256": "a"*64}, {"Status": "RETIRED"}]:
            with self.subTest(changes=changes):
                write(self.record, json.dumps(baseline | changes))
                self.assertEqual(self.check(ok=False), [])
        self.assertFalse((self.root / "builds").exists())

    def test_checker_and_application_cannot_change_mid_run(self):
        for action in ["mutate", "edit"]:
            with self.subTest(action=action):
                self.seal()
                self.assertEqual(self.check(actions={"first-start": action}, ok=False), ORDER[:2])
                self.assertFalse(list(self.results.glob("installed-*/receipt.json")))

    def test_single_launch_across_separate_candidate_directories(self):
        import win32event
        lock = win32event.CreateMutex(None, True, self.test_slot)
        try:
            self.assertEqual(self.check(ok=False), [])
            self.assertIn("already running", self.output)
            self.assertFalse((self.root / "builds").exists())
        finally:
            win32event.ReleaseMutex(lock)
            lock.Close()

    def test_scoped_candidate_and_install_only_claim_actual_coverage(self):
        groups = ["task_recovery", "video_versions"]
        self.scope(*reversed(groups))
        self.assertEqual(self.check("-Scoped"), groups)
        report = json.loads(next(self.results.glob("installed-*/scoped.json")).read_text())
        self.assertEqual(report["Status"], "SCOPED_PASS")
        self.assertFalse(report["Continuous"])
        self.assertEqual(report["Scope"], json.loads(self.record.read_text())["Scope"])
        self.assertEqual(report["Executed"], groups)
        self.assertEqual(report["Reused"], [])
        self.assertEqual(report["Unverified"], [g for g in ORDER if g not in groups])
        self.assertEqual(report["UnverifiedSpecialists"], SPECIALISTS)
        self.assertEqual(list(report["GroupReceipts"]), groups)
        self.assertEqual(list(report["ReceiptSha256"]), groups)
        self.install_copy()
        local = dict(LocalUpdate=True)
        self.assertEqual(self.check(installed=local), [])
        initial = next(self.results.glob("installed-*/local-update.json"))
        review = json.loads(initial.read_text())
        self.assertEqual(review["Reused"], groups)
        self.assertEqual(review["Unverified"], report["Unverified"])
        self.assertEqual(review["Candidate"]["Status"], "SCOPED_PASS")
        self.assertEqual(review["Candidate"]["Scope"], report["Scope"])
        self.assertEqual(review["PrivateProbes"], "NOT_RUN")
        self.assertEqual(self.check(installed=dict(local, Recheck="video_versions,workspace_reconnect")),
                         ["video_versions", "workspace_reconnect"])
        review = json.loads(next(p for p in self.results.glob("installed-*/local-update.json")
                                 if p != initial).read_text())
        self.assertEqual(review["Reused"], ["task_recovery"])
        self.assertEqual(review["Unverified"], [n for n in report["Unverified"] if n != "workspace_reconnect"])
        self.assertEqual(review["Status"], "LOCAL_REVIEW_REQUIRED")
        self.assertFalse(list(self.results.glob("installed-*/receipt.json")))
        self.assertFalse(list(self.results.glob("installed-*/grouped.json")))

    def test_scoped_specialists_need_no_unrelated_suite_group(self):
        self.scope("product_transfer", "product_starters", reason="Old starter defaults and draft sources")
        self.assertEqual(self.check("-Scoped"), ["product_transfer", "product_starters"])
        report = json.loads(next(self.results.glob("installed-*/scoped.json")).read_text())
        self.assertEqual(report["Unverified"], ORDER)
        self.assertEqual(report["UnverifiedSpecialists"], ["product_search"])
        self.install_copy()
        self.assertEqual(self.check(installed=dict(LocalUpdate=True, Recheck="product_starters")),
                         ["product_starters"])
        review = json.loads(next(self.results.glob("installed-*/local-update.json")).read_text())
        self.assertEqual(review["Reused"], ["product_transfer"])
        self.assertEqual(review["Unverified"], ORDER)
        self.assertEqual(review["UnverifiedSpecialists"], ["product_search"])
        self.assertEqual(self.check("-Group", "product_transfer", actions={"product_transfer": "fail"},
                                    ok=False), ["product_transfer"])
        self.assertEqual(self.check(installed=dict(LocalUpdate=True), ok=False), [])
        self.assertEqual(self.check("-Group", "product_transfer"), ["product_transfer"])
        self.assertIn("Re-aggregate with -Scoped", self.output)
        self.assertEqual(self.check(installed=dict(LocalUpdate=True), ok=False), [])
        self.assertEqual(self.check("-Scoped"), [])
        self.assertEqual(self.check(installed=dict(LocalUpdate=True)), [])

    def test_scoped_all_groups_are_not_a_continuous_release(self):
        self.scope(*ORDER, reason="All workspaces independently checked")
        self.assertEqual(self.check("-Scoped"), ORDER)
        report = json.loads(next(self.results.glob("installed-*/scoped.json")).read_text())
        self.assertFalse(report["Continuous"] or report["Unverified"])
        self.assertEqual(report["Status"], "SCOPED_PASS")
        self.assertFalse(list(self.results.glob("installed-*/receipt.json")))
        self.install_copy()
        self.assertEqual(self.check(installed=dict(LocalUpdate=True, Recheck="product_search")), ["product_search"])
        review = json.loads(next(self.results.glob("installed-*/local-update.json")).read_text())
        self.assertEqual(review["UnverifiedSpecialists"], ["product_transfer", "product_starters"])
        self.assertEqual(review["Reused"], ORDER)
        self.assertFalse(review["Continuous"] or review["Candidate"]["Continuous"])

    def test_scoped_retry_can_expand_but_cannot_drop_a_failed_check(self):
        self.scope("settings-layout", "chat_sources")
        self.assertEqual(self.check("-Scoped", actions={"chat_sources": "fail"}, ok=False),
                         ["settings-layout", "chat_sources"])
        self.assertFalse(list(self.results.glob("installed-*/scoped.json")))
        self.scope("settings-layout")
        self.assertEqual(self.check("-Scoped", ok=False), [])
        self.assertIn("narrow", self.output)
        self.scope("settings-layout", "chat_sources", "theme_caption", related="Also check title bar")
        self.assertEqual(self.check("-Scoped"), ["chat_sources", "theme_caption"])
        write(self.probe / "chat_sources.py", "import run\n# changed\n" + PROBE)
        self.assertEqual(self.check("-Scoped"), ["chat_sources"])
        self.assertEqual(self.check("-Scoped"), [])
        self.scope("settings-layout", "chat_sources", "theme_caption", "product_search")
        self.assertEqual(self.check("-Scoped"), ["product_search"])
        self.install_copy()
        self.assertEqual(self.check(installed=dict(LocalUpdate=True)), [])

    def test_scoped_plan_rejects_invalid_modes_and_empty_or_unknown_selections(self):
        self.assertEqual(self.check("-Scoped", ok=False), [])
        for names in [(), ("not_a_group",), ("chat_sources", "chat_sources"), ("",), ("../run",)]:
            self.scope(*names)
            self.assertEqual(self.check("-Scoped", ok=False), [])
        for bad in (dict(reason=" "), dict(related="")):
            self.scope("task_recovery", **bad)
            self.assertEqual(self.check("-Scoped", ok=False), [])
        self.scope("task_recovery")
        for args in [(), ("-Scoped", "-Continuous"), ("-Scoped", "-Group", "task_recovery"),
                     ("-Scoped", "-PreflightOnly"), ("-Scoped", "-FirstChatModel", self.root / "x.gguf")]:
            self.assertEqual(self.check(*args, ok=False), [])
        self.install_copy()
        self.assertEqual(self.check(installed=dict(Scoped=True), ok=False), [])
        self.assertFalse((self.root / "builds").exists())
        self.assertFalse((self.results / "candidate-progress.json").exists())

    def test_scoped_install_requires_exact_current_plan_inputs_and_original_receipts(self):
        self.scope("close-prompt", "product_search")
        self.assertEqual(self.check("-Scoped"), ["close-prompt", "product_search"])
        self.install_copy()
        local = dict(LocalUpdate=True)
        original = self.record.read_bytes()
        self.scope("close-prompt")
        self.assertEqual(self.check(installed=local, ok=False), [])
        self.scope("close-prompt", "product_search", reason="Changed rationale")
        self.assertEqual(self.check(installed=local, ok=False), [])
        self.record.write_bytes(original)
        summary = next(self.results.glob("installed-*/scoped.json"))
        checkpoint = self.results / "candidate-progress.json"
        for path in (summary, next(self.results.glob("installed-*/product_search/receipt.json")),
                     self.probe / "product_search.py"):
            data = path.read_bytes()
            path.write_bytes(data + b" ")
            self.assertEqual(self.check(installed=local, ok=False), [])
            path.write_bytes(data)
        # Even with a freshly computed summary hash, one selected item is missing.
        old_summary, old_state = summary.read_bytes(), checkpoint.read_bytes()
        report, state = json.loads(old_summary), json.loads(old_state)
        report["Executed"].remove("product_search")
        report["ReceiptSha256"].pop("product_search")
        report["GroupReceipts"].pop("product_search")
        state["Passed"].pop("product_search")
        write(summary, json.dumps(report))
        state["Completed"]["Sha256"] = sha(summary)
        write(checkpoint, json.dumps(state))
        self.assertEqual(self.check(installed=local, ok=False), [])
        self.assertFalse(list(self.results.glob("installed-*/local-update.json")))
        summary.write_bytes(old_summary)
        checkpoint.write_bytes(old_state)
        write(self.probe / "video_versions.py", "# unrelated checker\n" + PROBE)
        self.assertEqual(self.check(installed=local), [])

    def test_local_update_without_selected_risks_checks_evidence_only(self):
        self.assertEqual(self.check(), ORDER)
        self.install_copy()
        builds = (self.root / "builds").read_text()
        self.assertEqual(self.check(installed=dict(LocalUpdate=True)), [])
        self.assertEqual((self.root / "builds").read_text(), builds)
        self.assertIn("PrivateProbes=NOT_RUN, executed=0", self.output)
        report = json.loads(next(self.results.glob("installed-*/local-update.json")).read_text())
        self.assertEqual(report["Status"], "LOCAL_REVIEW_REQUIRED")
        self.assertEqual(report["PrivateProbes"], "NOT_RUN")
        self.assertEqual(report["Executed"], [])
        self.assertEqual(report["InstalledReceipts"], {})
        self.assertEqual(report["ReceiptSha256"], {})
        self.assertEqual(report["Reused"], ORDER)
        self.assertEqual(report["UnverifiedSpecialists"], SPECIALISTS)
        self.assertFalse(report["Continuous"] or report["Staged"])
        self.assertEqual(report["ShellRegistration"]["StartMenuEntry"], str(self.installed / "QwenLocalChat.WinUI.exe"))
        self.assertEqual(report["ManifestSha256"], sha(self.manifest))
        self.assertTrue(report["OutsideSuiteRequired"])
        self.assertNotIn("daily launch", " ".join(report["OutsideSuiteRequired"]))
        self.assertNotIn("Changed operations", " ".join(report["OutsideSuiteRequired"]))
        self.assertEqual(len(list(self.results.glob("installed-*/receipt.json"))), 1)

    def test_local_update_rechecks_installed_paths_and_requested_operations(self):
        self.assertEqual(self.check(), ORDER)
        self.install_copy()
        write(self.installed / "unins000.exe", "inno")
        write(self.installed / "video-tools/mandarin/files.json", "{}")
        options = dict(LocalUpdate=True, Recheck="task_recovery,video_versions")
        ran = ["task_recovery", "video_versions"]
        self.assertEqual(self.check(installed=options), ran)
        report = json.loads(next(self.results.glob("installed-*/local-update.json")).read_text())
        self.assertEqual(report["Status"], "LOCAL_REVIEW_REQUIRED")
        self.assertEqual(report["PrivateProbes"], "PASS")
        self.assertFalse(report["Continuous"] or report["Staged"])
        self.assertEqual(report["Executed"], ran)
        self.assertEqual(report["Reused"], [g for g in ORDER if g not in ran])
        self.assertEqual(report["Candidate"]["Status"], "PASS")
        self.assertEqual(report["ShellRegistration"]["StartMenuEntry"], str(self.installed / "QwenLocalChat.WinUI.exe"))
        self.assertEqual(report["ShellRegistration"]["StartMenuWorkingDirectory"], str(self.installed))
        self.assertEqual(report["ShellRegistration"]["DesktopWorkingDirectory"], str(self.installed))
        self.assertEqual(set(report["InstalledReceipts"]), set(ran))
        self.assertIn("video-tools/mandarin/files.json", report["AdditionalFiles"])
        self.assertTrue(report["OutsideSuiteRequired"])
        self.assertEqual(len(list(self.results.glob("installed-*/receipt.json"))), 1)

    def test_installed_default_is_still_a_fresh_suite(self):
        self.assertEqual(self.check(), ORDER)
        self.install_copy()
        self.assertEqual(self.check(installed=dict(RequireDesktopShortcut=True)), ORDER)
        self.assertEqual(len(list(self.results.glob("installed-*/receipt.json"))), 2)
        for option in ("Continuous", "PreflightOnly", "SkipShellRegistration", "ShellOnly", "Group"):
            self.assertEqual(self.check(installed={"LocalUpdate": True, option: "first-start" if option == "Group"
                                                   else True}, ok=False), [])
        self.assertEqual(self.check(installed={"Recheck": "video_versions"}, ok=False), [])
        self.assertEqual(self.check(installed={"LocalUpdate": True, "Recheck": "typo"}, ok=False), [])
        self.assertIn("Unknown recheck group", self.output)

    def test_grouped_candidate_needs_current_evidence_and_real_installed_runs(self):
        self.assertEqual(self.check(actions={"chat_sources": "fail"}, ok=False), ORDER[:19])
        self.install_copy()
        local = dict(LocalUpdate=True)
        self.assertEqual(self.check(installed=local, ok=False), [])
        self.assertIn("No completed candidate", self.output)
        self.assertEqual(self.check("-Group", "chat_sources"), ["chat_sources"])
        self.assertEqual(self.check(installed=local, ok=False), [])
        self.assertIn("No completed candidate", self.output)
        self.assertEqual(self.check(), ORDER[19:])
        startup = dict(local, Recheck="first-start")
        reconnect = dict(local, Recheck="workspace_reconnect")
        self.assertEqual(self.check(installed=startup, actions={"first-start": "copy"}, ok=False),
                         ["first-start"])
        self.assertIn("did not launch the installed executable", self.output)
        self.assertEqual(self.check(installed=reconnect, actions={"workspace_reconnect": "exit"}, ok=False),
                         ["workspace_reconnect"])
        self.assertFalse(list(self.results.glob("installed-*/local-update.json")))
        self.assertEqual(self.check(installed=dict(local, Recheck="workspace_reconnect,first-start")),
                         ["first-start", "workspace_reconnect"])
        report = json.loads(next(self.results.glob("installed-*/local-update.json")).read_text())
        self.assertEqual(report["Candidate"]["Status"], "GROUPS_PASS")
        self.assertFalse(report["Candidate"]["Continuous"] or report["Continuous"])
        self.assertEqual(self.check("-Group", "chat_sources", actions={"chat_sources": "fail"}, ok=False),
                         ["chat_sources"])
        self.assertEqual(self.check(installed=local, ok=False), [])
        self.assertIn("No completed candidate", self.output)

    def test_local_update_rejects_changed_build_evidence_and_test_inputs(self):
        self.assertEqual(self.check(), ORDER)
        self.install_copy()
        local = dict(LocalUpdate=True)
        additional = self.installed / "stale.dll"
        write(additional, "older release")
        self.assertEqual(self.check(installed=local, ok=False), [])
        self.assertIn("Unexpected installed file", self.output)
        additional.unlink()
        for path, message in [
                (self.installed / "QwenLocalChat.Core.dll", "changed or duplicate release file"),
                (self.installed / "resources.pri", "changed or duplicate release file"),
                (self.installed / self.manifest.name, "differs from the retained candidate"),
                (self.results / self.manifest.name, "differs from the retained candidate"),
                (next(self.results.glob("installed-*/receipt.json")), "Invalid candidate summary"),
                (next(self.results.glob("installed-*/task_recovery/receipt.json")), "Invalid receipt"),
                (self.probe / "chat_sources.py", "Recheck candidate group: chat_sources"),
                (next(self.probe.glob("bin/Release/*/WorkspaceWindowProbe.dll")), "environment or coverage mismatch"),
                (self.probe / "run.py", "environment or coverage mismatch")]:
            with self.subTest(path=path):
                original = path.read_bytes()
                try:
                    path.write_bytes(original + b" ")
                    self.assertEqual(self.check(installed=local, ok=False), [])
                    self.assertIn(message, self.output)
                finally:
                    path.write_bytes(original)
        ready = json.loads(self.record.read_text())
        write(self.record, json.dumps(ready | {"Status": "RETIRED"}))
        self.assertEqual(self.check(installed=local, ok=False), [])
        self.assertIn("Confirm the final manifest", self.output)
        self.assertFalse(list(self.results.glob("installed-*/local-update.json")))

    def test_first_chat_model_is_checked_and_forwarded(self):
        model = self.root / "real model.gguf"
        self.assertEqual(self.check("-FirstChatModel", model, ok=False), [])
        write(model, "GGUF")
        write(self.root / "model", "expected")
        # Exercise the port guard without relying on or stopping a daily service.
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            write(self.stage / "Resources/runtime/model-service.example.json", json.dumps({"port": port}))
            self.seal()
            self.assertEqual(self.check("-FirstChatModel", model, "-Group", "first_question", ok=False), [])
            self.assertIn(f"First-run model port {port} already in use", self.output)
        self.assertEqual(self.check("-FirstChatModel", model, "-Group", "first_question"), ["first_question"])
        self.assertEqual(self.check("-FirstChatModel", model), ORDER)
        self.install_copy()
        # Reusing a candidate with a model must not run inference after install,
        # even if another process now owns the service port.
        local = dict(LocalUpdate=True, FirstChatModel=str(model))
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", port))
            listener.listen()
            self.assertEqual(self.check(installed=local), [])
        self.assertIn("PrivateProbes=NOT_RUN, executed=0", self.output)
        self.assertEqual(self.check(installed=local), [])
        self.assertEqual(self.check(installed=dict(local, Recheck="first_question")), ["first_question"])
        write(model, "different")
        self.assertEqual(self.check(installed=local, ok=False), [])


if __name__ == "__main__":
    unittest.main()
