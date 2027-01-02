"""Private-root API recovery acceptance. No WinUI process is launched unless 'desktop' is explicit."""
from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import traceback
import uuid

sys.dont_write_bytecode = True
from api_recovery_checks import at_request, check_no_leaks
from api_recovery_hanhua import TOOLS, local_env, managed
from api_recovery_receiver import CASES, HERE, KEYS, MEDIA, digest, now, put, receiver, require

BASE = HERE.parents[2]
EVIDENCE = BASE / "evidence"
WINUI = BASE / "local-chat/src/QwenLocalChat.WinUI"
CORE = WINUI.with_name("QwenLocalChat.Core")
HOOK = HERE / "bin/Release/net10.0-windows10.0.26100.0/WorkspaceWindowProbe.dll"
SCRIPTS = ("one_click_rm.py", "workspace_api.py", "workspace_api_positions.py", "workspace_api_ledger.py",
           "translate_direct.py", "api_reconcile.py", "api_reply_recovery.py", "api_review_proof.py", "rm_text_review.py", "rm_embed.py",
           "local_qwen.py", "fill_ocr_local.py", "context_terms.py", "rm_version_bridge.py")
CONTROLS = """
SettingsButton CloseSettingsButton WorkspaceApiAddress WorkspaceApiName WorkspaceApiModel WorkspaceApiKey
ImageApiOpen VideoApiOpen HanhuaApiOpen CloseKeepModelButton
ImageDockButton ImagePrompt ImageParameters ImageNext ImageCompactParameters ImageCompactSettings ImageBatchCount ImageSubmit
ImageApiSend ImageStatus ImageOpen ImageActions ImageContinueUnsent ImageHistory ImageSibling_ ImageCompare
ImageCompactCompare ImageCompareChoice ImageComparePreview ImageCompareCaption ImageToVideo ImageCompactVideo
VideoModeItem VideoPromptInput VideoApiSend StartVideoButton VideoJobStatus VideoSessionPicker
HanhuaModeItem HanhuaComposerStartButton HanhuaApiSend HanhuaApiDomain HanhuaApiExamples HanhuaApiRequestLimit
HanhuaDuplicateContinueButton HanhuaJobStatus HanhuaStatusDetails HanhuaComposerMoreButton HanhuaMoreButton
HanhuaApiReconcileItem HanhuaApiReviewList HanhuaApiReconcileDialog HanhuaApiManualTranslation HanhuaApiReconcileConfirm
HanhuaApiReplyPreview HanhuaApiReplyDiscard HanhuaApiReplyConfirm HanhuaApiDraftRecovery HanhuaApiDiscardDrafts
""".split()
ACTIONS = ("rects", "interactive-rects", "click-point", "hit-test-point", "click", "info", "selected", "select",
           "dialog-surface", "dialog-choice", "fixture-chat-api-key", "capture-dialog", "settings-layout",
           "value", "set", "contains")


def sha(path):
    return digest(path.read_bytes())


def relative(path):
    return path.relative_to(BASE).as_posix()


def provenance():
    return {relative(p): sha(p) for p in sorted([*HERE.glob("api_recovery_*.py"), HERE / "StartupHook.cs",
                                                HERE / "workspace_api_flow.py", HERE / "window_layout.py",
                                                HERE / "image_generation.py", HERE / "workspace_actions.py",
                                                HERE / "run.py", HERE / "probe_payload.py", MEDIA,
                                                *(TOOLS / name for name in SCRIPTS)])}


def new_output(name, mode):
    name = name or (mode + "-" + uuid.uuid4().hex[:12])
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,55}", name) and not Path(name).is_reserved(),
            "out.use-new-ascii-leaf-under-evidence")
    EVIDENCE.mkdir(exist_ok=True)
    require(EVIDENCE.resolve() == EVIDENCE and not EVIDENCE.is_symlink()
            and not EVIDENCE.is_junction(), "out.link")
    path = EVIDENCE / name
    path.mkdir(exist_ok=False)
    return path


def static(out):
    """Parse, locate and bind source names only. Never import the UI modules here."""
    files = sorted(HERE.glob("api_recovery_*.py"))
    helpers = {"image_generation": ("pressed", "until"), "workspace_actions": ("press_summary",),
               "workspace_api_flow": ("dialog", "opened", "proof"), "window_layout": ("normal_close",),
               "run": ("Client", "prepare_fixture", "start", "req", "stop", "set_value", "select",
                       "info", "click", "shot"), "probe_payload": ("check_launch",)}
    targets = files + [HERE / (name + ".py") for name in helpers] + [TOOLS / name for name in SCRIPTS]
    trees = {p.stem: ast.parse(p.read_text("utf-8-sig"), filename=p.name) for p in targets}
    symbols = {name: {node.name for node in ast.walk(tree) if isinstance(node, (ast.ClassDef, ast.FunctionDef))}
               for name, tree in trees.items()}
    missing = [name + "." + member for name, members in helpers.items()
               for member in members if member not in symbols[name]]
    for path in files:
        for node in ast.walk(trees[path.stem]):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("api_recovery_"):
                require(node.module in symbols, "static.missing-module")
                exported = symbols[node.module] | {n.id for n in ast.walk(trees[node.module])
                                                   if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
                exported.update((n.asname or n.name) for n in ast.walk(trees[node.module]) if isinstance(n, ast.alias))
                missing.extend(node.module + "." + a.name for a in node.names if a.name not in exported)
    sources = {p: p.read_text("utf-8-sig") for extension in ("*.xaml", "*.cs") for p in WINUI.glob(extension)}
    hook = (HERE / "StartupHook.cs").read_text("utf-8-sig")
    found = {}
    for control in CONTROLS:
        matches = []
        for p, text in sources.items():
            token = '"' + control + '"'
            i = text.find(token)
            if i >= 0:
                matches.append(dict(file=p.name, line=text.count("\n", 0, i) + 1))
        found[control] = matches
    modules = ("win32file", "win32con", "pywintypes", "win32crypt", "win32process", "win32service", "win32event",
               "win32gui", "PIL")
    unresolved = [m for m in modules if importlib.util.find_spec(m) is None]
    missing_actions = [action for action in ACTIONS if '"' + action + '"' not in hook]
    missing_ids = [k for k, v in found.items() if not v]
    contracts = {
        "image generation": (CORE / "MediaApiClient.cs", ("n = 1", "attempt?.Received")),
        "image continuation": (CORE / "ImageSessionStore.cs", ("MaximumBatchSize = 4", "UnsentContinuationId")),
        "image dispatch": (WINUI / "MainPage.ImageApi.cs", ("ApiSubmissionStartedAt", "ApiResponseReceivedAt")),
        "video pending": (WINUI / "VideoGenerationPanel.Api.cs", ("LastCheckedAt", "AddHours(24)", "ApiPendingNotice")),
        "video endpoint": (CORE / "MediaApiClient.Video.cs", ('"/tasks/"', '"first_frame"', "prompt_extend = false")),
        "managed process": (CORE / "HanhuaCommand.cs", ("one_click_rm.py", "--output-root", "HANHUA_API_SCOPE")),
        "translation batches": (WINUI / "HanhuaPanel.ApiExecution.cs", ("HANHUA_API_BATCH", "hanhua-api-batches")),
        "worker": (TOOLS / "translate_direct.py", ("CHUNK = 20", "saved_batch")),
        "reconciliation": (TOOLS / "api_reconcile.py", ("not_accepted", "keep_manual")),
        "hook": (HERE / "StartupHook.cs", (*KEYS.values(), "SelectionKey", "IInvokeProvider")),
    }
    failed = [title for title, (path, tokens) in contracts.items()
              if not all(token in path.read_text("utf-8-sig") for token in tokens)]
    facts = dict(type="source contracts only", python=sys.version.split()[0], parsed=[relative(p) for p in targets],
                 controls=found, missingControls=missing_ids, hookActions=ACTIONS, missingHookActions=missing_actions,
                 missingHelpers=missing, missingModules=unresolved, missingContracts=failed,
                 checkedSources={relative(p):sha(p) for p, _ in contracts.values()},
                 defaultHookExists=HOOK.is_file(), desktopLaunched=False)
    put(out / "static.json", facts)
    require(not (missing or missing_actions or missing_ids or unresolved or failed), "static.see-static-json")
    return dict(parsed=len(trees), controls=len(found), hookActions=len(ACTIONS), helperModules=len(helpers),
                contracts=len(contracts), defaultHookExists=HOOK.is_file())


def preflight(args, out):
    """Only read local candidate files. Do not build, register or use a shell fallback."""
    from probe_payload import check_launch
    paths = [args.hook] + ([args.exe] if args.exe else [])
    require(all(p.is_absolute() and not p.drive.startswith("\\") for p in paths), "preflight.local-absolute-paths-only")
    hook = args.hook.resolve()
    exe = args.exe.resolve() if args.exe else None
    failures = []
    hashes = {}
    if not exe or exe.name.lower() != "qwenlocalchat.winui.exe":
        failures.append("pass --exe with a self-contained QwenLocalChat.WinUI.exe")
    if hook.name.lower() != "workspacewindowprobe.dll":
        failures.append("--hook must be WorkspaceWindowProbe.dll")
    required = [hook]
    if exe:
        required += [exe, exe.with_suffix(".dll"), exe.parent / "QwenLocalChat.Core.dll",
                     exe.with_suffix(".runtimeconfig.json"), exe.with_suffix(".deps.json")]
        try:
            check_launch(exe, packaged=False)
        except RuntimeError as exc:
            failures.append(str(exc))
        if args.case in ("all", "core", "hanhua", "hanhua-rejected", "hanhua-locked"):
            bundled = exe.parent / "Resources/hanhua"
            worker = bundled / "tools" if bundled.is_dir() else TOOLS
            if (exe.parent / "release-manifest.json").is_file() and worker == TOOLS:
                failures.append("release missing bundled translation worker")
            required += [worker / name for name in (*SCRIPTS, "one_click_unity.py")]
            for name in SCRIPTS:
                candidate, source = worker / name, TOOLS / name
                if (worker != TOOLS and candidate.is_file() and
                        candidate.read_text("utf-8-sig") != source.read_text("utf-8-sig")):
                    failures.append("different translation worker " + name)
    for path in required:
        if not path.is_file() or not path.stat().st_size:
            failures.append("missing " + path.name)
            continue
        if path.suffix.lower() in (".exe", ".dll"):
            with path.open("rb") as stream:
                if stream.read(2) != b"MZ":
                    failures.append("invalid binary " + path.name)
        hashes[path.name] = sha(path)
    facts = dict(candidate=str(exe) if exe else None, hook=str(hook), case=args.case,
                 checkedSha256=hashes, failures=failures, desktopLaunched=False)
    put(out / "preflight.json", facts)
    for failure in failures:
        print("Preflight", failure, file=sys.stderr)
    require(not failures, "preflight.see-preflight-json")
    return exe, hook


def play(exe, hook, case, folder, *, portable_video=False, two_speakers=False, rpg_input="game"):
    from api_recovery_desktop import Probe
    data = folder / "root/local-chat/data"
    with receiver(case, folder, lambda op, phase: at_request(data, op, phase)) as peer:
        with local_env(folder / "root", peer):
            run = Probe(exe, hook, folder, peer)
            run.portable_video = portable_video and case == 'video'
            run.two_speakers = two_speakers
            run.rpg_input = rpg_input
            result = run.execute()
    peer.clean()
    check_no_leaks(folder, peer)
    return dict(windows=len(result["windows"]), calls=peer.counts(), exit="normal")


def error_record(exc):
    # Avoid serializing raw API bodies or arbitrary startup logs.
    frames = [{"file":Path(f.filename).name, "line":f.lineno, "operation":f.name}
              for f in traceback.extract_tb(exc.__traceback__) if Path(f.filename).name.startswith("api_recovery_")]
    code = str(exc) if isinstance(exc, (KeyError, AssertionError)) else ""
    if not re.fullmatch(r"[a-zA-Z0-9_.\-'\[\], /一-鿿]{1,160}", code) or any(secret in code for secret in KEYS.values()):
        code = "see last step and private diagnostics"
    return dict(error=type(exc).__name__, check=code, frames=frames)


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    for name in ("static", "self-test", "managed", "preflight", "desktop"):
        command = modes.add_parser(name)
        command.add_argument("--out", help="new ASCII directory name directly below this checkout's evidence/")
        if name in ("desktop", "preflight"):
            command.add_argument("--exe", type=Path, required=name=="desktop", help="absolute self-contained candidate exe")
            command.add_argument("--hook", type=Path, default=HOOK, help="absolute matching WorkspaceWindowProbe.dll")
            command.add_argument("--case", choices=("core", "all", *CASES), default="core")
            if name == "desktop":
                command.add_argument("--rpg-input", choices=("game", "parent", "copy"), default="game",
                                     help="open the game, its shared output folder, or the matching translated copy")
                command.add_argument("--two-speakers", action="store_true",
                                     help="reconcile one shared line separately for each speaker")
                command.add_argument("--portable-video", action="store_true",
                                     help="package and restore the downloaded take in video runs")
        elif name == "managed":
            command.add_argument("--case", choices=("hanhua", "hanhua-rejected", "all"), default="hanhua")
    args = parser.parse_args()
    if getattr(args, "portable_video", False) and args.case not in ("video", "core", "all"):
        parser.error("--portable-video requires a video run")
    if getattr(args, "two_speakers", False) and args.case != "hanhua-locked":
        parser.error("--two-speakers requires --case hanhua-locked")
    if getattr(args, "rpg_input", "game") != "game" and args.case != "hanhua-locked":
        parser.error("--rpg-input requires --case hanhua-locked")
    return args


def main():
    args = arguments()
    if sys.flags.optimize or sys.version_info < (3, 12) or os.name != "nt":
        print("Use Windows Python 3.12+ without -O. Existing probe helpers rely on assertions.", file=sys.stderr)
        return 2
    try:
        out = new_output(args.out, args.mode)
    except (OSError, AssertionError) as exc:
        print(f"Refusing output ({type(exc).__name__}). Use a new leaf name under evidence/.", file=sys.stderr)
        return 2
    summary = dict(started=now(), mode=args.mode, results={}, status="RUNNING",
                   portableVideo=getattr(args, "portable_video", False), rpgInput=getattr(args, "rpg_input", "game"))
    print("Evidence", out, flush=True)
    def flush():
        put(out / "result.json", summary)
    try:
        summary["sha256"] = provenance()
        flush()
        if args.mode == "static":
            summary["results"]["static"] = static(out)
        elif args.mode == "self-test":
            from api_recovery_selftest import test_checkpoints, test_fixture, test_receiver
            http = test_receiver(out)
            summary["results"]["http"] = dict(cases=len(http["cases"]), blocked=len(http["refused"]))
            flush()
            check = test_checkpoints(out)
            summary["results"]["histories"] = dict(passed=len(check["passed"]), blocked=len(check["blocked"]))
            summary["results"]["startup"] = test_fixture(out)
        else:
            if args.mode != "managed":
                exe, hook = preflight(args, out)
                summary["results"]["preflight"] = "PASS"
            if args.mode != "preflight":
                cases = ("hanhua", "hanhua-rejected") if args.mode == "managed" else CASES
                if args.case == "core":
                    cases = cases[:3]
                elif args.case != "all":
                    cases = (args.case,)
                summary["requested"] = list(cases)
                for case in cases:
                    folder = out / case
                    folder.mkdir()
                    print("Running", case, flush=True)
                    try:
                        if args.mode == "managed":
                            result = managed(case, folder)
                            facts = dict(calls=result["counts"], blocked=len(result["blocked"]))
                        else:
                            facts = play(exe, hook, case, folder, portable_video=args.portable_video,
                                     two_speakers=args.two_speakers, rpg_input=args.rpg_input)
                        summary["results"][case] = dict(status="PASS", **facts)
                    except Exception as exc:
                        summary["results"][case] = dict(status="FAIL", **error_record(exc))
                        if args.mode == "desktop":
                            # Run independent checks after a post-exit mismatch, never after an uncertain close.
                            steps = folder / "steps.json"
                            track = json.loads(steps.read_bytes()) if steps.is_file() else {}
                            windows = track.get("windows", [])
                            last = track.get("steps", [{}])[-1].get("step", "")
                            if not windows or not all(w["normalExit"] for w in windows) or last.startswith("open-"):
                                summary["notRun"] = list(cases[cases.index(case) + 1:])
                                flush()
                                break
                    flush()
        require(summary["sha256"] == provenance(), "version.changed")
        summary["status"] = "FAIL" if any(isinstance(item, dict) and item.get("status") == "FAIL"
                                         for item in summary["results"].values()) else "PASS"
    except Exception as exc:
        summary.update(status="FAIL", **error_record(exc))
    summary["finished"] = now()
    flush()
    print(summary["status"], json.dumps(summary["results"], ensure_ascii=False))
    if summary.get("check"):
        print(summary["check"])
    return 0 if summary["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
