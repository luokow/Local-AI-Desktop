"""Isolated desktop suite used by verify-installed-release.ps1.

Only frozen staged builds can resume, either scoped or full. Installed checks default to a fresh suite.
Explicit local rechecks link a completed candidate but never issue a release PASS.
"""
import ast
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
# These independent probes use the same private root, --exe/--out and receipt
# contract. They are opt-in only and do not change the ordered release suite.
SPECIALISTS = ("product_transfer", "product_starters", "product_search", "prototype_acceptance")


def customization_sections():
    # Read the dispatcher's literal registry without importing GUI code. Each
    # non-navigation entry dynamically loads the module of the same name.
    path = PROBE / "customization.py"
    for node in ast.parse(path.read_bytes(), filename=str(path)).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "SECTIONS" for t in node.targets):
            names = ast.literal_eval(node.value)
            if (isinstance(names, tuple) and names and all(n.isidentifier() for n in names)
                    and len(set(names)) == len(names)):
                return names
    raise ValueError(f"Missing or invalid section registry in {path}")


WINDOW_CHECKS = {
    "responsive": "workArea initial dpi starterResize normal transition wide wideShort maximized".split(),
    "restore": ("workArea initial dpi moved reopened largeFontHeaders reopenedMaximized unmaximized "
                "largeFontCompactActions").split(),
    "landing": ["landing"], "related": ["related"],
}
CASE_GROUPS = {
    "hanhua_submission": "draft update kind restore cancel reverse".split(),
    "chat_continuity": "legacy cancel different files earlier queue".split(),
    "chat_reference": "direct edit_quote title missing rich change stop retry expanded".split(),
    "chat_sources": "mixed combined conflict correction retained".split(),
}
SECTIONS = {"customization": customization_sections(), "window-layout": tuple(WINDOW_CHECKS), **CASE_GROUPS}
LEDGER = TESTS.parent / "docs/ui-change-ledger.json"
PROBES = {key: script for group, script in GROUPS.items()
          for key in (group, *(f"{group}.{s}" for s in SECTIONS.get(group, ())))}
PROBES.update({name: name for name in SPECIALISTS})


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


def probe_inputs(names=GROUPS):
    """Discover transitive local imports, including cycles, without starting any probe."""
    modules = {p.stem: p for p in PROBE.glob("*.py")}
    modules["shortcut_frames"] = TESTS / "StartupWindowProbe/shortcut_frames.py"
    imports = {}

    def dependencies(name):
        if name not in imports:
            path = require(modules.get(name, PROBE / (name + ".py")))
            tree = ast.parse(path.read_bytes(), filename=str(path))
            # run.py is a library here. Its standalone CLI and history walkthrough
            # are never invoked by this suite. Their optional probes have their
            # own entry points and must not invalidate every consumer of Client.
            if name == "run":
                tree.body = [n for n in tree.body if not isinstance(n, ast.FunctionDef)
                             or n.name not in ("main", "inspect_history")]
            refs = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import)
                    for alias in node.names}
            refs.update(n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module)
            for ref in refs - modules.keys():
                if util.find_spec(ref) is None:
                    raise ValueError(f"Missing import {ref} in {path}")
            imports[name] = refs & modules.keys()
        return imports[name]

    per_group = {}
    for group in names:
        script = PROBES[group]
        seen, todo = set(), {script}
        if script == "customization":
            section = group.partition(".")[2]
            todo.update(set((section,) if section else SECTIONS[script]) - {"navigation"})
        while todo:
            name = todo.pop()
            seen.add(name)
            refs = dependencies(name)
            if name == "window_layout" and group != "window-layout":
                # Other modules import normal_close only. The two walkthroughs
                # are imported on demand by _add_independent_check.
                refs = refs - {m for s, m in (("landing", "landing_continuity"), ("related", "related_controls"))
                               if group != f"window-layout.{s}"}
            todo.update(refs - seen)
        # Hash the whole closure in each consumer, including shared helpers.
        # Changing an import edge also changes that consumer's input set.
        per_group[group] = {modules[m] for m in seen}
        if group == "window-layout.related":
            per_group[group].add(require(LEDGER))

    if "first-start" in per_group:
        per_group["first-start"].add(require(ICON))
    common = {Path(__file__).resolve(), TESTS / "verify-installed-release.ps1",
              PROBE / "run.py", PROBE / "StartupHook.cs", PROBE / "WorkspaceWindowProbe.csproj",
              PROBE / "test_interface_resources.py", PROBE / "test_reply.py",
              TESTS / "StartupWindowProbe/shortcut_frames.py",
              TESTS.parent / "src/QwenLocalChat.WinUI/Assets/AppIconMark.png",
              Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"}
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
    return common | configs, per_group


def release_inputs(exe, ready, installed_version=None):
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
    extras = {}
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
        if ready and (exe not in listed or manifest in listed or any(p.resolve() != p for p in files)):
            raise ValueError(f"Incomplete or redirected release: {manifest}")
        if installed_version is not None:
            reference = ready.parent / manifest.name
            if not installed_version or installed_version != info["Version"] or sha(reference) != hashes[manifest]:
                raise ValueError("Installed version or manifest differs from the retained candidate")
            # These are separate from the payload. Surface their hashes for review;
            # never silently exempt an extra DLL, resource or script in the app.
            for path in sorted(files - listed - {manifest}):
                rel = path.relative_to(root).as_posix()
                cache = re.fullmatch(r"Resources/hanhua/tools/__pycache__/(\w+)\.cpython-\d+\.pyc", rel)
                if not (re.fullmatch(r"unins\d{3}\.(exe|dat|msg)", rel) or rel.startswith("video-tools/")
                        or (cache and path.parent.parent / (cache[1] + ".py") in listed)):
                    raise ValueError(f"Unexpected installed file: {path}")
                extras[rel] = hashes[path]
        elif ready and listed != files - {manifest}:
            raise ValueError(f"Staged files differ from {manifest}")
    return hashes, extras


def stamps(files):
    result = {}
    for path in files:
        stat = path.stat()
        result[path] = (stat.st_size, stat.st_mtime_ns, stat.st_ino)
    return result


def validate_selection(names):
    if (not isinstance(names, list) or not names or any(not isinstance(g, str) or g not in PROBES for g in names)
            or len(names) != len(set(names))):
        raise ValueError(f"Choose unique Scope.Groups from {', '.join(PROBES)}")
    if any("." in name and name.partition(".")[0] in names for name in names):
        raise ValueError("Select a whole group or its sections, not both")


def candidate_scope(record, request):
    """Use the frozen plan on both sides of installation. Never infer a scope from passing groups."""
    scoped = request.get("Scoped")
    if scoped and (not request["Staged"] or request["Group"] or request["Continuous"]
                   or request["PreflightOnly"] or request.get("LocalUpdate")):
        raise ValueError("Invalid scoped candidate mode")
    if "Scope" not in record:
        if scoped:
            raise ValueError("Missing Scope in candidate.json")
        return None, list(GROUPS)
    if not (scoped or request.get("LocalUpdate") or request["Group"]):
        raise ValueError("This candidate has a Scope. Use -Scoped or prepare a full candidate.")
    scope = record["Scope"]
    if isinstance(scope, str):
        raise ValueError("Archived free-text Scope cannot be resumed. Keep this record and create a new candidate plan.")
    if not isinstance(scope, dict) or any(not isinstance(scope.get(k), str) or not scope[k].strip()
                                          for k in ("Reason", "Related")):
        raise ValueError("Record the impact and related checks in Scope.Reason and Scope.Related")
    names = scope.get("Groups")
    validate_selection(names)
    if request["FirstChatModel"] and "first_question" not in names:
        raise ValueError("Include first_question in Scope.Groups to check a real model")
    return scope, [name for name in PROBES if name in names]


class Inputs:
    """Pin exact inputs across calls and detect replacement between probes."""
    def __init__(self, request, ready, *, rechecks=()):
        self.exe = exe = Path(request["Executable"])
        self.ready = ready
        self.display = display()
        self.model = Path(request["FirstChatModel"]) if request["FirstChatModel"] else None
        local = request.get("LocalUpdate")
        ready_hash = sha(require(ready)) if ready else None
        record = read(ready) if ready else {}
        self.scope, self.planned = candidate_scope(record, request)
        group = request["Group"]
        if ready and group and group not in self.planned:
            raise ValueError("Expand the candidate plan before retrying an unplanned group")
        names = [group] if group and not ready else self.planned
        common, per_group = probe_inputs(dict.fromkeys([*names, *rechecks]))
        # Expanding .related to the whole group must retain the ledger check.
        # The original unscoped release suite still works without a change log.
        if self.scope and "window-layout" in per_group:
            per_group["window-layout"].add(require(LEDGER))
        self.release, self.extras = release_inputs(exe, ready, request["InstalledVersion"] if local else None)
        if self.model:
            require(self.model)
            # A local install may need the model hash to match candidate evidence.
            # Only an actual first-question run needs the service port.
            if not local or "first_question" in rechecks:
                port = read(exe.parent / "Resources/runtime/model-service.example.json")["port"]
                with socket.socket() as sock:
                    sock.settimeout(0.5)
                    if sock.connect_ex(("127.0.0.1", port)) == 0:
                        raise ValueError(f"First-run model port {port} already in use")
            common.add(self.model)
        if ready:
            common.add(ready)
        self.hashes = self.release | {p: sha(p) for p in common.union(*per_group.values())}
        if ready:
            manifest = exe.parent / "release-manifest.json"
            if (record.get("Status") != "READY" or ready_hash != self.hashes[ready]
                    or record.get("ManifestSha256", "").lower() != self.hashes[manifest]
                    or any(not isinstance(record.get(k), str) or not record[k].strip()
                           for k in ("Original", "Variant", "Control"))):
                raise ValueError(f"Confirm the final manifest and original, variant and control results in {ready}")
        self.unchanged = stamps(self.hashes)
        evidence_only = local and not rechecks
        # No window to prepare in a local evidence-only check. Still compare
        # the actual hook with the frozen candidate, rebuilding it if absent.
        if not evidence_only:
            for test in ("test_interface_resources.py", "test_reply.py"):
                subprocess.run([sys.executable, "-B", str(PROBE / test)], check=True)
        if not evidence_only or not HOOK.is_file():
            dotnet = shutil.which("dotnet")
            if not dotnet:
                raise ValueError("A .NET 10 SDK is required to build WorkspaceWindowProbe.")
            subprocess.run([dotnet, "build", str(PROBE / "WorkspaceWindowProbe.csproj"), "-c", "Release"], check=True)
        self.hashes[HOOK] = sha(require(HOOK))
        self.unchanged.update(stamps([HOOK]))
        self.check()
        common.add(HOOK)
        files = {str(p): self.hashes[p] for p in common}
        if ready:
            # Adding risks need not invalidate unrelated probes. Pin the exact
            # plan separately at completion and check the raw file during runs.
            files[str(ready)] = digest({k: v for k, v in record.items() if k != "Scope"})
        self.context = digest({
            "payload": {p.relative_to(exe.parent).as_posix(): h for p, h in self.release.items()
                        if p.relative_to(exe.parent).as_posix() not in self.extras},
            "files": files,
            "python": [sys.executable, sys.version, metadata.version("pywin32"), metadata.version("Pillow")],
            "windows": [list(sys.getwindowsversion()), self.display, tempfile.gettempdir()],
            "environment": {k: os.environ.get(k) for k in ("DOTNET_ROOT", "PATH", "PYTHONPATH", "PSModulePath",
                                                          "LOCAL_AI_VIDEO_TOOLS", "LOCAL_AI_CI_EXPORT_DESKTOP")},
        })
        self.key = self.key_for(exe)
        self.keys = {name: digest([self.context, name, {str(p): self.hashes[p] for p in paths}])
                     for name, paths in per_group.items()}

    def key_for(self, exe):
        # Resume stays path-specific. Only the installed comparison can substitute
        # the recorded stage path after independently checking the entire payload.
        return digest([self.context, str(exe)])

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


def check_targets(label, hits, required):
    observed = {h["target"] for h in hits}
    if (not required <= observed or len(hits) != len(observed)
            or any(h.get("ownsFirst") is not True or
                   (h["target"] != "chat-lower-body" and h.get("native") != 1) for h in hits)):
        raise ValueError(f"Missing or missed pointer target: {label}")


def check_landing_evidence(result):
    # The 1.0.14.57 regression still accepted named UI commands. Require the
    # actual first hit on each page after returning, including blank chat space.
    targets = {"chat": {"MessageInput", "SendButton", "chat-lower-body"},
               "video": {"StudioHomePrompt", "BeginVideoStudio"},
               "hanhua": {"HomeFolderPicker", "BeginHanhuaStudio"}}
    docks = result.get("dockStates", [])
    if (result.get("status") != "PASS" or result.get("errors") != []
            or [d["direction"] for d in docks] != ["Top", "Right", "Bottom", "Left"]):
        raise ValueError("Incomplete landing navigation evidence")
    for dock in docks:
        if [s["name"] for s in dock["sizes"]] != ["wide", "medium", "narrow"]:
            raise ValueError("Incomplete landing window sizes")
        for size in dock["sizes"]:
            for page, required in targets.items():
                label = f"{dock['direction'].lower()}-{size['name']}-{page}-return"
                hits = size.get("workspaces", {}).get(page, {}).get("pointerTargets", {}).get(label, [])
                check_targets(label, hits, required)


def check_interaction(data):
    chat = {"MessageInput", "AttachChatFileButton", "ChatInstructionButton", "ComposerModelButton",
            "ChatInputInfoButton", "ExpandChatInputButton", "MoreActionsButton", "SendButton", "chat-lower-body"}
    for label, required in {
        "chat": chat, "chat-return": chat, "chat-history": {"MessageInput", "SendButton", "chat-lower-body"},
        "video": {"StudioHomePrompt", "ImportFirstFrame", "StudioHomeMore", "BeginVideoStudio"},
        "hanhua": {"HomeFolderPicker", "HomeGameKind", "HomeImageKind", "StudioHomeMore", "BeginHanhuaStudio"},
    }.items():
        check_targets(label, data.get("pointerTargets", {}).get(label, []), required)
    if (not all(data.get("keyboard", {}).get(k) for k in ("MessageInput", "StudioHomePrompt"))
            or data.get("folderCancelPreservedKind") is not True
            or not all(data.get("chat", {}).get(k) is True for k in ("typingStayedHome", "receivedByLoopback", "committed"))):
        raise ValueError("Missing typing, folder cancellation or chat delivery evidence")


def check_coverage(name, data):
    group, _, section = name.partition(".")
    # Existing --case scripts retain their own PASS + case identity contract.
    partial = section and group not in CASE_GROUPS
    if (data.get("status") != ("SECTION_PASS" if partial else "PASS")
            or data.get("section") != (section if partial else None) or data.get("errors") or data.get("skipped")):
        raise ValueError(f"Probe did not pass: {name}")
    for field in ("checks", "cases"):
        values = data.get(field)
        if group in SECTIONS and isinstance(values, dict) and any(
                isinstance(v, dict) and (v.get("skipped") or "failure" in v) for v in values.values()):
            raise ValueError(f"Skipped or failed {field} in {name}")
    if group == "prototype_acceptance":
        check_interaction(data)
    elif group == "customization":
        checks = data.get("checks")
        expected = {section} if section else set(SECTIONS[group])
        if (not isinstance(checks, dict) or set(checks) != expected
                or any(not isinstance(v, dict) or not v for v in checks.values())):
            raise ValueError(f"Missing or invalid customization evidence: {name}")
    elif group == "window-layout":
        checks = data.get("checks", {})
        expected = set(WINDOW_CHECKS[section]) if section else set().union(*WINDOW_CHECKS.values())
        if set(checks) != expected or not all(checks.values()):
            raise ValueError(f"Missing or invalid window evidence: {name}")
        for key in ("normal", "transition", "wide", "wideShort", "maximized", "largeFontHeaders", "largeFontCompactActions"):
            if key in expected and set(checks[key]) != {"chat", "video", "hanhua"}:
                raise ValueError(f"Incomplete three-workspace evidence: {name}/{key}")
        if "landing" in expected:
            check_landing_evidence(checks["landing"])
    elif group in CASE_GROUPS:
        cases = data.get("cases")
        if group == "hanhua_submission" and section:
            if data.get("case") != section or not data.get("queue") or not data.get("reopened"):
                raise ValueError(f"Wrong submission case: {name}")
        elif group == "hanhua_submission":
            if cases != CASE_GROUPS[group]:
                raise ValueError(f"Incomplete submission cases: {name}")
        elif (not isinstance(cases, dict) or set(cases) != ({section} if section else set(CASE_GROUPS[group]))
              or not all(cases.values())):
            raise ValueError(f"Wrong cases: {name}")


def receipt(root, name, item, inputs, *, source=None):
    # No paths from checkpoints outside their original group/output tree.
    run = item["Run"]
    if not re.fullmatch(r"installed-[0-9a-f]{32}", run):
        raise ValueError("Invalid receipt directory")
    path = root / run / name / "receipt.json"
    if path.resolve() != path or sha(path) != item["Sha256"]:
        raise ValueError(f"Invalid receipt: {path}")
    data = read(path)
    check_coverage(name, data)
    for field in ("executable", "exe", "app"):
        if field in data and Path(data[field]) != (source or inputs.exe):
            raise ValueError(f"Wrong executable in {path}")
    hashes = data.get("sha256", data.get("sha", {}) if name == "prototype_acceptance" else {})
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
    if any(name not in inputs.planned and name.partition(".")[0] not in inputs.planned
           for name in state.get("Planned", GROUPS)):
        raise ValueError("Cannot narrow the candidate plan. Keep required checks or start a new assessment.")
    if state["Key"] != inputs.key:
        print("Build, common inputs or environment changed. No checkpoint reuse.")
        return None
    saved, failed = {}, state.get("Pending")
    if failed and failed not in inputs.planned:
        failed = failed.partition(".")[0]  # upgraded to the complete group
    for name, item in state["Passed"].items():
        if name == failed or name not in inputs.planned:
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
            str(PROBE / (PROBES[name] + ".py")),
            "--exe", str(inputs.exe), "--out", str(out / name)]
    group, _, section = name.partition(".")
    if section:
        args.extend(["--case" if group in CASE_GROUPS else "--section", section])
    if name == "window-layout.related" or (name == "window-layout" and inputs.scope):
        args.extend(["--change-ledger", str(LEDGER)])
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


def unverified(covered):
    return {
        "Unverified": [name for name in GROUPS if name not in covered],
        "UnverifiedSpecialists": [name for name in SPECIALISTS if name not in covered],
        "UnverifiedSections": {
            group: [s for s in sections if f"{group}.{s}" not in covered]
            for group, sections in SECTIONS.items()
            if group not in covered and any(f"{group}.{s}" in covered for s in sections)
        },
    }


def completed_candidate(checkpoint, inputs):
    """Only the current, successfully aggregated checkpoint can be transferred."""
    state = read(checkpoint)
    completed = state.get("Completed")
    planned = inputs.planned
    if (not completed or state["Pending"] is not None or state.get("Planned") != planned
            or set(state["Passed"]) != set(planned) or completed.get("ReadySha256") != inputs.hashes[inputs.ready]):
        raise ValueError("No completed candidate suite. Finish or re-aggregate the staged checks first.")
    root = checkpoint.parent
    if not re.fullmatch(r"installed-[0-9a-f]{32}", completed["Run"]):
        raise ValueError("Invalid candidate directory")
    continuous = completed["File"] == "receipt.json"
    if inputs.scope:
        filename, status = "scoped.json", "SCOPED_PASS"
    elif continuous:
        filename, status = "receipt.json", "PASS"
    else:
        filename, status = "grouped.json", "GROUPS_PASS"
    if completed["File"] != filename:
        raise ValueError("Candidate summary does not match the frozen scope")
    path = root / completed["Run"] / filename
    if path.resolve() != path or sha(path) != completed["Sha256"]:
        raise ValueError(f"Invalid candidate summary: {path}")
    report = read(path)
    source = Path(report["Executable"])
    manifest = inputs.exe.parent / "release-manifest.json"
    if (report["Staged"] is not True or report["ShellRegistration"] is not None
            or report["Status"] != status
            or report["Continuous"] is not continuous or report["ManifestSha256"] != inputs.release[manifest]
            or report["ExecutableSha256"] != inputs.release[inputs.exe] or source == inputs.exe
            or source.name != inputs.exe.name or state["Key"] != inputs.key_for(source)
            or sorted(report["Executed"] + report["Reused"]) != sorted(planned)
            or continuous != (not inputs.scope and report["Executed"] == list(GROUPS))
            or set(report["ReceiptSha256"]) != set(planned)):
        raise ValueError("Candidate build, environment or coverage mismatch")
    if inputs.scope:
        expected = report["GroupReceipts"]
        if (report["Scope"] != inputs.scope or set(expected) != set(planned)
                or any(report[key] != value for key, value in unverified(planned).items())):
            raise ValueError("Candidate scope or selected receipts changed")
    else:
        if set(report["TaskReceipts"]) != set(TASKS):
            raise ValueError("Incomplete candidate task receipts")
        expected = report["TaskReceipts"] | {g: report[key] for g, (_, key) in LEGACY.items()}
    for name, item in state["Passed"].items():
        if (item["Input"] != inputs.keys[name] or item["Sha256"] != report["ReceiptSha256"][name]
                or (name in report["Executed"]) != (item["Run"] == completed["Run"])
                or receipt(root, name, item, inputs, source=source) != expected[name]):
            raise ValueError(f"Recheck candidate group: {name}")
    return {"Path": str(path), "Sha256": completed["Sha256"], "Status": report["Status"],
            "Executable": str(source), "Continuous": continuous, "Scope": inputs.scope}


def run(request_path):
    request = read(request_path)
    out = request_path.parent
    group = request["Group"]
    if group and group not in PROBES:
        raise ValueError(f"Unknown group {group}. Choose from {', '.join(PROBES)}")
    staged = request["Staged"]
    local = request.get("LocalUpdate")
    selected = []
    if local:
        shell = request["ShellRegistration"]
        if (staged or group or request["PreflightOnly"] or request["Continuous"] or not shell
                or not request["InstalledVersion"] or Path(shell["StartMenuEntry"]) != Path(request["Executable"])):
            raise ValueError("Invalid local update target or mode")
        selected = [g.strip() for g in request["Recheck"].split(",")] if request["Recheck"] else []
        if set(selected) - PROBES.keys():
            raise ValueError(f"Unknown recheck group. Choose from {', '.join(PROBES)}")
        if selected:
            validate_selection(selected)
    if not staged and not request["ShellRegistration"]:
        raise ValueError("No installed Shell registration evidence")
    if not __debug__:
        raise ValueError("Run without PYTHONOPTIMIZE: probe assertions are required")
    checkpoint = out.parent / "candidate-progress.json"
    ready = out.parent / "candidate.json" if (staged or local) and not request["PreflightOnly"] else None
    if group and not (ready and ready.exists() and checkpoint.exists()):
        ready = None
    inputs = Inputs(request, ready, rechecks=selected)
    planned = inputs.planned
    if request["PreflightOnly"]:
        save(out / "preflight.json", {"Status": "PREFLIGHT_ONLY", "Executable": str(inputs.exe),
                                     "Groups": list(GROUPS), "Specialists": SPECIALISTS,
                                     "Sections": SECTIONS, "Display": inputs.display})
        print(f"PREFLIGHT ONLY (no app probes) {out / 'preflight.json'}")
        return

    previous = None
    if staged and ready and checkpoint.exists() and not request["Continuous"]:
        previous = resume(checkpoint, inputs)
    # A focused retry can amend a matching existing candidate but can never
    # create a new candidate or borrow an earlier success for the selected group.
    track = staged and ready and (not group or previous is not None)
    passed, failed = previous or ({}, None)
    reused = [] if group else [name for name in planned if name in passed]
    todo = [group] if group else [name for name in planned if name not in passed]
    if local:
        candidate = completed_candidate(checkpoint, inputs)
        todo = [name for name in PROBES if name in selected]
        reused = [name for name in planned if name not in selected and name.partition(".")[0] not in selected]
    if failed in todo and (reused or inputs.scope):
        todo.remove(failed)
        todo.insert(0, failed)
    if reused:
        print(f"REUSE {', '.join(reused)}")
    if track:
        retry = "Retry with -Scoped." if inputs.scope else "Retry without -Continuous to resume."
        print(f"Candidate progress: {checkpoint}. {retry}")
        progress = {"Key": inputs.key, "Planned": planned, "Passed": passed}
    for name in todo:
        inputs.check()
        if track:
            passed.pop(name, None)
            save(checkpoint, dict(progress, Pending=name))
        passed[name] = run_probe(name, out, inputs)
        inputs.check()
        if track:
            if failed == name:
                failed = None
            save(checkpoint, dict(progress, Pending=failed))

    inputs.check(final=True)
    paths = {name: receipt(out.parent, name, passed[name], inputs) for name in (todo if group or local else planned)}
    report = {
        "Executable": str(inputs.exe), "ExecutableSha256": inputs.hashes[inputs.exe],
        "ManifestSha256": inputs.release.get(inputs.exe.parent / "release-manifest.json"),
        "ReceiptSha256": {name: passed[name]["Sha256"] for name in paths},
        "ShellRegistration": request["ShellRegistration"], "Staged": staged,
        "Continuous": not local and not inputs.scope and todo == list(GROUPS), "Executed": todo, "Reused": reused,
        "Isolation": "All app state used temporary QWEN_LOCAL_CHAT_ROOT or LOCAL_AI_USER_ROOT directories.",
    }
    if local:
        if "first-start" in paths:
            launch = read(Path(paths["first-start"]))["checks"]["launchPath"]
            if launch["mode"] != "installed-path" or Path(launch["launchExecutable"]) != inputs.exe:
                raise ValueError("First start did not launch the installed executable")
        if candidate != completed_candidate(checkpoint, inputs):
            raise ValueError("Candidate evidence changed during local recheck")
        if not todo:
            report["Isolation"] = "No installed application was launched by this check."
        report.update(unverified(todo + reused), Status="LOCAL_REVIEW_REQUIRED",
                      PrivateProbes="PASS" if todo else "NOT_RUN", Candidate=candidate,
                      InstalledVersion=request["InstalledVersion"], InstalledReceipts=paths,
                      AdditionalFiles=inputs.extras, OutsideSuiteRequired=[
                          "Shortcut targets and working directories",
                          "Workspace pointer and saved data compared with the pre-install snapshot",
                          "Installation, environment and additional file differences"])
        save(out / "local-update.json", report)
        print(f"LOCAL_REVIEW_REQUIRED (PrivateProbes={report['PrivateProbes']}, executed={len(todo)}) "
              f"{out / 'local-update.json'}")
        return
    if group:
        save(out / "focused.json", dict(report, **unverified(todo), Status="FOCUSED_PASS", GroupReceipt=paths[group]))
        print(f"FOCUSED_PASS {group} {out / 'focused.json'}")
        if track:
            mode = "with -Scoped" if inputs.scope else "without -Group"
            print(f"Re-aggregate {mode} before reusing candidate evidence.")
        return
    if inputs.scope:
        summary = out / "scoped.json"
        report.update(unverified(planned), Status="SCOPED_PASS", Scope=inputs.scope, GroupReceipts=paths)
        label = f"SCOPED_PASS (selected={len(planned)}, unverified suite groups={len(report['Unverified'])})"
    else:
        report.update({key: paths[g] for g, (_, key) in LEGACY.items()})
        report["TaskReceipts"] = {name: paths[name] for name in TASKS}
        if report["Continuous"]:
            summary = out / "receipt.json"
            report["Status"] = "PASS"
            label = "PASS staged-release" if staged else "PASS installed-release"
        else:
            summary = out / "grouped.json"
            report["Status"] = "GROUPS_PASS"
            label = "GROUPS_PASS (not continuous)"
    save(summary, report)
    if track:
        save(checkpoint, dict(progress, Pending=None, Completed={
            "Run": out.name, "File": summary.name, "Sha256": sha(summary), "ReadySha256": inputs.hashes[ready]}))
    print(f"{label} {summary}")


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
