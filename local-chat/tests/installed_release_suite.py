"""Private desktop suite used by verify-installed-release.ps1.

Only explicitly frozen staged builds can resume. The installed check and a
requested continuous run always start at group 1. No probe can promote its own
receipt to a release result.
"""
import ast
from collections import Counter
import ctypes
import hashlib
from importlib import metadata, util
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile

import win32api
import win32event
import win32service

TESTS = Path(__file__).resolve().parent
PROBE = TESTS / "WorkspaceWindowProbe"
HOOK = PROBE / "bin/Release/net10.0-windows10.0.26100.0/WorkspaceWindowProbe.dll"
ICON = TESTS / "verify-winui-shell-icon.ps1"
# Keep the original order, directory names and six legacy top-level fields.
LEGACY = {
    "customization": ("customization", "CustomizationReceipt"),
    "first-start": ("installed_release", "FirstStartReceipt"),
    "theme-icons": ("icons", "ThemeIconsReceipt"),
    "window-layout": ("window_layout", "WindowLayoutReceipt"),
    "settings-layout": ("settings_layout", "SettingsLayoutReceipt"),
    "close-prompt": ("close_prompt", "ClosePromptReceipt"),
}
TASKS = """theme_caption task_recovery hanhua_queue hanhua_submission video_relocation
video_versions first_question workspace_reconnect video_first_setup edit_regeneration
chat_continuity chat_reference chat_sources chat_progress chat_revision chat_manuscript
chat_automatic export_roundtrip chat_message_copy chat_stream_reading""".split()
GROUPS = {name: script for name, (script, _) in LEGACY.items()} | {name: name for name in TASKS}
# customization.py loads these at runtime. Other local imports are followed below.
DYNAMIC = {"customization": {"reading_scope", "chat_customization", "media_customization",
                            "glossary_customization", "workspace_copy", "artwork_picker",
                            "toggle_theme", "interface_language"}}


def read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (ValueError, OSError) as exc:
        raise ValueError(f"Cannot read {path}: {exc}") from exc


def save(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def require(path):
    if not path.is_file() or not path.stat().st_size:
        raise ValueError(f"Missing or empty input: {path}")
    return path


def display():
    # No screen grab and no switch of the user's desktop. A locked/noninteractive
    # session cannot be taken as evidence that native frame capture will work.
    desktop = win32service.OpenInputDesktop(0, False, 1)  # DESKTOP_READOBJECTS
    try:
        name = win32service.GetUserObjectInformation(desktop, 2)  # UOI_NAME
    finally:
        desktop.CloseDesktop()
    metrics = [win32api.GetSystemMetrics(i) for i in (0, 1, 80)]
    if name.lower() != "default" or min(metrics) <= 0:
        raise ValueError(f"No available interactive desktop: {name}, {metrics}")
    return [*metrics, ctypes.windll.user32.GetDpiForSystem(), win32api.GetUserDefaultLCID()]


def probe_inputs():
    """Discover transitive local imports, including cycles, without starting any probe."""
    modules = {p.stem: p for p in PROBE.glob("*.py")}
    modules["shortcut_frames"] = TESTS / "StartupWindowProbe/shortcut_frames.py"
    imports = {}

    def dependencies(name):
        if name not in imports:
            path = require(modules.get(name, PROBE / (name + ".py")))
            tree = ast.parse(path.read_bytes(), filename=str(path))
            refs = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import)
                    for alias in node.names}
            refs.update(n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module)
            for ref in refs - modules.keys():
                if util.find_spec(ref) is None:
                    raise ValueError(f"Missing import {ref} in {path}")
            imports[name] = refs & modules.keys() | DYNAMIC.get(name, set())
        return imports[name]

    callers = Counter()
    paths = {}
    for group, script in GROUPS.items():
        seen, todo = set(), {script}
        while todo:
            name = todo.pop()
            seen.add(name)
            todo.update(dependencies(name) - seen)
        callers.update(seen)
        paths[group] = modules[script]

    # Only an independent entry script or the first-start icon check may change
    # in isolation. Unknown helpers and shared logic conservatively invalidate all.
    independent = {g: {p} if callers[p.stem] == 1 else set() for g, p in paths.items()}
    independent["first-start"].add(require(ICON))
    common = {modules[m] for m in callers} - set().union(*independent.values())
    common.update([Path(__file__).resolve(), TESTS / "verify-installed-release.ps1",
                   PROBE / "StartupHook.cs", PROBE / "WorkspaceWindowProbe.csproj",
                   PROBE / "test_interface_resources.py", PROBE / "test_reply.py",
                   TESTS / "StartupWindowProbe/shortcut_frames.py",
                   TESTS.parent / "src/QwenLocalChat.WinUI/Assets/AppIconMark.png",
                   Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"])
    fixtures = PROBE / "fixtures"
    common.add(fixtures / "service/ModelFixture.cs")
    video = require(fixtures / "media/neutral-preview.mp4")
    if video.read_bytes()[4:8] != b"ftyp":
        raise ValueError(f"Invalid video fixture: {video}")
    common.add(video)
    configs = {fixtures / name for name in ("model-profiles.json", "model-service.json",
               "video-model-profiles.json", "history/sessions.json", "history/video-sessions.json",
               "history/hanhua-sessions.json")}
    configs.update([PROBE / "theme_pairs.json", *fixtures.glob("*.json"), *(fixtures / "history").glob("*.json")])
    for path in configs:
        data = read(path)
        key = ("sessions" if path.parent.name == "history" else
               "profiles" if path.name.endswith("-profiles.json") else
               "port" if path.name == "model-service.json" else None)
        if not data or (key and not data.get(key)):
            raise ValueError(f"Empty or incomplete configuration: {path}")
    for profile in read(fixtures / "video-model-profiles.json")["profiles"]:
        workflow = PROBE.parents[2] / profile["WorkflowPath"]
        if not read(workflow):
            raise ValueError(f"Empty workflow: {workflow}")
        configs.add(workflow)
    for path in common:
        require(path)
    return common | configs, independent


def release_inputs(exe, ready):
    root = exe.parent
    for relative in ("QwenLocalChat.WinUI.dll", "QwenLocalChat.Core.dll", "resources.pri",
                     "Assets/AppIcon.ico", "Resources/llama/llama-server.exe",
                     "Resources/runtime/model-service.example.json"):
        require(root / relative)
    manifest = root / "release-manifest.json"
    if ready:
        require(manifest)
        require(ready)
    files = {p for p in root.rglob("*") if p.is_file()}
    hashes = {p: sha(p) for p in files}
    if manifest in files:
        info = read(manifest)
        if info["Executable"] != exe.name or info["ExecutableSha256"].lower() != hashes[exe]:
            raise ValueError(f"Executable differs from {manifest}")
        listed = set()
        for entry in info["Files"]:
            path = root / entry["Path"]
            if path in listed or hashes.get(path) != entry["Sha256"].lower() or path.stat().st_size != entry["Length"]:
                raise ValueError(f"Missing, changed or duplicate release file: {path}")
            listed.add(path)
        if ready and listed != files - {manifest}:
            raise ValueError(f"Staged files differ from {manifest}")
    return hashes


def stamps(files):
    result = {}
    for path in files:
        stat = path.stat()
        result[path] = (stat.st_size, stat.st_mtime_ns, stat.st_ino)
    return result


class Inputs:
    """Pin exact inputs across calls and detect replacement between probes."""
    def __init__(self, request, ready):
        self.exe = exe = Path(request["Executable"])
        self.ready = ready
        self.display = display()
        self.model = Path(request["FirstChatModel"]) if request["FirstChatModel"] else None
        common, independent = probe_inputs()
        self.release = release_inputs(exe, ready if not request["Group"] else None)
        if self.model:
            require(self.model)
            port = read(exe.parent / "Resources/runtime/model-service.example.json")["port"]
            with socket.socket() as sock:
                sock.settimeout(0.5)
                if sock.connect_ex(("127.0.0.1", port)) == 0:
                    raise ValueError(f"First-run model port {port} already in use")
            common.add(self.model)
        if ready:
            common.add(ready)
        self.hashes = self.release | {p: sha(p) for p in common.union(*independent.values())}
        if ready and not request["Group"]:
            record = read(ready)
            manifest = exe.parent / "release-manifest.json"
            if (record.get("Status") != "READY" or sha(ready) != self.hashes[ready]
                    or record.get("ManifestSha256", "").lower() != self.hashes[manifest]
                    or any(not isinstance(record.get(k), str) or not record[k].strip()
                           for k in ("Original", "Variant", "Control"))):
                raise ValueError(f"Confirm the final manifest and original, variant and control results in {ready}")
        self.unchanged = stamps(self.hashes)
        for test in ("test_interface_resources.py", "test_reply.py"):
            subprocess.run([sys.executable, "-B", str(PROBE / test)], check=True)
        dotnet = shutil.which("dotnet")
        if not dotnet:
            raise ValueError("A .NET 10 SDK is required to build WorkspaceWindowProbe.")
        subprocess.run([dotnet, "build", str(PROBE / "WorkspaceWindowProbe.csproj"), "-c", "Release"], check=True)
        self.hashes[HOOK] = sha(require(HOOK))
        self.unchanged.update(stamps([HOOK]))
        self.check()
        common.update([*self.release, HOOK])
        self.key = digest({
            "files": {str(p): self.hashes[p] for p in common},
            "python": [sys.executable, sys.version, metadata.version("pywin32"), metadata.version("Pillow")],
            "windows": [list(sys.getwindowsversion()), self.display, tempfile.gettempdir()],
            "environment": {k: os.environ.get(k) for k in ("DOTNET_ROOT", "PATH", "PYTHONPATH", "PSModulePath")},
        })
        self.keys = {name: digest([self.key, name, {str(p): self.hashes[p] for p in paths}])
                     for name, paths in independent.items()}

    def check(self, *, final=False):
        if self.ready and sha(self.ready) != self.hashes[self.ready]:
            raise ValueError(f"Candidate withdrawn or replaced: {self.ready}")
        if self.display != display():
            raise ValueError("Display changed during the run")
        files = {p for p in self.exe.parent.rglob("*") if p.is_file()}
        if files != self.release.keys() or stamps(self.hashes) != self.unchanged:
            raise ValueError("Release or test inputs changed during the run")
        if final:
            for path, original in self.hashes.items():
                if sha(path) != original:
                    raise ValueError(f"Input changed during the run: {path}")


def receipt(root, name, item, inputs):
    # No paths from checkpoints outside their original group/output tree.
    run = item["Run"]
    if not re.fullmatch(r"installed-[0-9a-f]{32}", run):
        raise ValueError("Invalid receipt directory")
    path = root / run / name / "receipt.json"
    if path.resolve() != path or sha(path) != item["Sha256"]:
        raise ValueError(f"Invalid receipt: {path}")
    data = read(path)
    if data.get("status") != "PASS":
        raise ValueError(f"Probe did not pass: {path}")
    for field in ("executable", "exe", "app"):
        if field in data and Path(data[field]) != inputs.exe:
            raise ValueError(f"Wrong executable in {path}")
    hashes = data.get("sha256", {})
    if isinstance(hashes, str):
        hashes = {inputs.exe.name: hashes}
    for field, filename in (("ui", "QwenLocalChat.WinUI.dll"), ("core", "QwenLocalChat.Core.dll")):
        if field in data:
            hashes[filename] = data[field]
    if any(inputs.release.get(inputs.exe.parent / p) != h.lower() for p, h in hashes.items()):
        raise ValueError(f"Wrong build in {path}")
    return str(path)


def resume(checkpoint, inputs):
    state = read(checkpoint)
    if state["Key"] != inputs.key:
        print("Build, common inputs or environment changed. No checkpoint reuse.")
        return None
    saved, failed = {}, state.get("Pending")
    for name, item in state["Passed"].items():
        if name == failed or name not in GROUPS:
            continue
        try:
            if item["Input"] != inputs.keys[name]:
                continue
            receipt(checkpoint.parent, name, item, inputs)
        except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
            print(f"Recheck {name}: {exc}")
        else:
            saved[name] = item
    return saved, failed


def run_probe(name, out, inputs):
    # A checker fix of the same length within one second can otherwise load an
    # old .pyc. -B alone only suppresses writes, not reads.
    args = [sys.executable, "-B", "-X", f"pycache_prefix={out / 'cache'}",
            str(PROBE / (GROUPS[name] + ".py")),
            "--exe", str(inputs.exe), "--out", str(out / name)]
    if name == "first-start":
        args.extend(["--icon-script", str(ICON)])
    if name == "first_question" and inputs.model:
        args.extend(["--model", str(inputs.model)])
    print(f"RUN {name} -> {out / name}")
    subprocess.run(args, cwd=PROBE, check=True)
    path = out / name / "receipt.json"
    item = {"Run": out.name, "Sha256": sha(path), "Input": inputs.keys[name]}
    receipt(out.parent, name, item, inputs)
    return item


def run(request_path):
    request = read(request_path)
    out = request_path.parent
    group = request["Group"]
    if group and group not in GROUPS:
        raise ValueError(f"Unknown group {group}. Choose from {', '.join(GROUPS)}")
    staged = request["Staged"]
    if not staged and not request["ShellRegistration"]:
        raise ValueError("No installed Shell registration evidence")
    if not __debug__:
        raise ValueError("Run without PYTHONOPTIMIZE: probe assertions are required")
    checkpoint = out.parent / "candidate-progress.json"
    ready = out.parent / "candidate.json" if staged and not request["PreflightOnly"] else None
    if group and not (ready and ready.exists() and checkpoint.exists()):
        ready = None
    inputs = Inputs(request, ready)
    if request["PreflightOnly"]:
        save(out / "preflight.json", {"Status": "PREFLIGHT_ONLY", "Executable": str(inputs.exe),
                                     "Groups": list(GROUPS), "Display": inputs.display})
        print(f"PREFLIGHT ONLY (no app probes) {out / 'preflight.json'}")
        return

    previous = None
    if ready and checkpoint.exists() and not request["Continuous"]:
        previous = resume(checkpoint, inputs)
    # A focused retry can amend a matching existing candidate but can never
    # create a new candidate or borrow an earlier success for the selected group.
    track = ready and (not group or previous is not None)
    passed, failed = previous or ({}, None)
    reused = [] if group else [name for name in GROUPS if name in passed]
    todo = [group] if group else [name for name in GROUPS if name not in passed]
    if failed in todo and reused:
        todo.remove(failed)
        todo.insert(0, failed)
    if reused:
        print(f"REUSE {', '.join(reused)}")
    if track:
        print(f"Candidate progress: {checkpoint}. Retry without -Continuous to resume.")
    for name in todo:
        inputs.check()
        if track:
            passed.pop(name, None)
            save(checkpoint, {"Key": inputs.key, "Pending": name, "Passed": passed})
        passed[name] = run_probe(name, out, inputs)
        inputs.check()
        if track:
            if failed == name:
                failed = None
            save(checkpoint, {"Key": inputs.key, "Pending": failed, "Passed": passed})

    inputs.check(final=True)
    paths = {name: receipt(out.parent, name, passed[name], inputs) for name in ([group] if group else GROUPS)}
    report = {
        "Executable": str(inputs.exe), "ExecutableSha256": inputs.hashes[inputs.exe],
        "ManifestSha256": inputs.release.get(inputs.exe.parent / "release-manifest.json"),
        "ReceiptSha256": {name: passed[name]["Sha256"] for name in paths},
        "ShellRegistration": request["ShellRegistration"], "Staged": staged,
        "Continuous": todo == list(GROUPS), "Executed": todo, "Reused": reused,
        "Isolation": "All app state used temporary QWEN_LOCAL_CHAT_ROOT or LOCAL_AI_USER_ROOT directories.",
    }
    if group:
        save(out / "focused.json", dict(report, Status="FOCUSED_PASS", GroupReceipt=paths[group]))
        print(f"FOCUSED_PASS {group} {out / 'focused.json'}")
        return
    report.update({key: paths[g] for g, (_, key) in LEGACY.items()})
    report["TaskReceipts"] = {name: paths[name] for name in TASKS}
    if report["Continuous"]:
        save(out / "receipt.json", dict(report, Status="PASS"))
        kind = "staged-release" if staged else "installed-release"
        print(f"PASS {kind} {out / 'receipt.json'}")
    else:
        save(out / "grouped.json", dict(report, Status="GROUPS_PASS"))
        print(f"GROUPS_PASS (not continuous) {out / 'grouped.json'}")


def main():
    # One session-wide slot, even for different builds, worktrees and output
    # roots. The OS releases it on crash. Never queue an obsolete candidate.
    mutex = win32event.CreateMutex(None, False, r"Local\LocalAI-InstalledRelease-Probes")
    if win32event.WaitForSingleObject(mutex, 0) not in (win32event.WAIT_OBJECT_0, win32event.WAIT_ABANDONED):
        raise SystemExit("Local AI release checks already running in this desktop session.")
    try:
        run(Path(sys.argv[1]).resolve())
    finally:
        win32event.ReleaseMutex(mutex)
        mutex.Close()


if __name__ == "__main__":
    main()
