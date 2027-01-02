"""Isolated desktop suite used by verify-installed-release.ps1.

Only frozen staged builds can resume, either scoped or full. Installed checks default to a fresh suite.
Explicit local rechecks link a completed candidate but never issue a release PASS.
"""
import ast
import ctypes
import hashlib
from importlib import metadata, util
import json
import math
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import zipfile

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
SPECIALISTS = ("product_transfer", "product_starters", "product_search", "prototype_acceptance", "offline_preservation")


def probe_sections(script):
    # Read the dispatcher's literal registry without importing GUI code. Each
    # customization entry except navigation has a module of the same name.
    path = PROBE / (script + ".py")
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


def case_names(script):
    # Read the registry used by run_cases without importing any desktop clients.
    # chat_automatic also merges the two imported CASES dictionaries in order.
    path = PROBE / (script + ".py")
    names, imports = [], {}
    for node in ast.parse(path.read_bytes(), filename=str(path)).body:
        if isinstance(node, ast.ImportFrom):
            imports.update({a.asname or a.name: node.module for a in node.names if a.name == "CASES"})
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "CASES" for t in node.targets):
            value = node.value
            if isinstance(value, ast.Dict):
                names.extend(ast.literal_eval(k) for k in value.keys)
            elif isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "dict":
                names.extend(k.arg for k in value.keywords)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            call = node.value
            if ast.unparse(call.func) == "CASES.update":
                names.extend(case_names(imports[call.args[0].id]))
    if not names or len(set(names)) != len(names) or not all(isinstance(k, str) and k for k in names):
        raise ValueError(f"Missing or invalid cases in {path}")
    return names


CASE_GROUPS = {name: case_names(name) for name in (
    "chat_continuity", "chat_reference", "chat_sources", "chat_progress", "chat_revision",
    "chat_manuscript", "chat_automatic", "product_transfer")}
CASE_GROUPS["hanhua_submission"] = "draft update kind restore cancel reverse running_cancel".split()
# The dispatcher checks the observed steps independently of the desktop probe.
# Some parts share one window and therefore one close/reopen witness.
PRESERVATION_STEPS = {
    "quotes": "reselected-quotes reopened-quotes",
    "presets": "partial-preset trimmed-preset-cancel switched-preset stale-write closed-video reopened-video fresh-write",
    "reuse": "repeat-saved restored closed-video reopened-video",
    "profiles": "linked-profile unreadable-profile free-profile linked-before-save",
    "transfer": ("blocked-transfer closed-video closed-transfer reopened-transfer reopened-video "
                 "retried-transfer retry-reopened-transfer"),
    "selection": ("blocked-selection closed-selection reopened-selection retried-selection "
                  "returned-selection retry-reopened-selection"),
    "draft-exit": "history-during-edit exit-refused exit-reopened",
    "legacy-history": ("legacy-ambiguous legacy-media-limit legacy-defaults-21 legacy-reopened-limits "
                       "legacy-defaults-22"),
    "chat-target": ("chat-target-released chat-target-closed chat-target-reopened chat-target-retried "
                    "chat-target-retry-reopened chat-target-end"),
    "chat-studio": ("chat-studio-released chat-studio-closed chat-studio-reopened chat-studio-retried "
                    "chat-studio-retry-reopened chat-studio-end"),
    "history-read": "read-unlocked read-closed read-reopened",
    "history-identity": "identity-open identity-veto identity-reopened",
    "history-glossary": "glossary-open glossary-veto glossary-reopened",
    "history-transfer": "handoff-unlocked handoff-blocked handoff-retried handoff-reopened",
}
CASE_GROUPS["offline_preservation"] = tuple(PRESERVATION_STEPS)
# The same scripts can run alone. Full parents retain their original follow-ups
# (including both settings detail cases in a single window).
STARTER_CASES = ("old", "empty", "reordered")
COMPONENTS = {
    "customization": {"editing": "starter_editing",
                      **{"starters_" + k: "workspace_starters." + k for k in STARTER_CASES},
                      "shortcut_feedback": "workspace_feedback.shortcuts"},
    "window-layout": {"modules": "workspace_modules"},
    "chat_continuity": {"memory": "workspace_feedback.memory"},
    "settings-layout": {"layout": "settings_layout", "appearance": "workspace_details.appearance",
                        "feedback": "workspace_details.feedback", "order": "settings_order", "paths": "settings_paths"},
    "workspace_reconnect": {"move": "workspace_reconnect", "tasks": "task_windows", "ownership": "window_ownership"},
}
NATIVE_SECTIONS = {"customization": probe_sections("customization"), "window-layout": tuple(WINDOW_CHECKS),
                   **CASE_GROUPS, "prototype_acceptance": probe_sections("prototype_acceptance")}
SECTIONS = dict(NATIVE_SECTIONS)
for parent, parts in COMPONENTS.items():
    SECTIONS[parent] = (*NATIVE_SECTIONS.get(parent, ()), *parts)
LEDGER = TESTS.parent / "docs/ui-change-ledger.json"
PROBES = {}
for group, script in (GROUPS | {n: n for n in SPECIALISTS}).items():
    PROBES[group] = script
    for section in SECTIONS.get(group, ()):
        PROBES[f"{group}.{section}"] = COMPONENTS.get(group, {}).get(section, script).partition(".")[0]


# A choice describes the operation. Checkpoints and retries always use the
# original leaf names, even when one process supplies several receipts.
STARTERS = tuple("customization.starters_" + case for case in STARTER_CASES)
OPERATIONS = {
    "shortcut-save": ("customization.visual_shortcuts", "product_starters",
                      "customization.editing", *STARTERS, "customization.shortcut_feedback"),
    "shared-return": ("window-layout.landing", "prototype_acceptance.video",
                      "prototype_acceptance.hanhua", "prototype_acceptance.chat"),
    "history-edit": ("edit_regeneration", "chat_continuity.files", "chat_continuity.earlier",
                     "chat_reference.change"),
    "window-ownership": ("workspace_reconnect", "close-prompt", "window-layout.restore"),
    "video-history": ("offline_preservation.history-read", "offline_preservation.history-transfer",
                      "offline_preservation.history-identity",
                      "offline_preservation.draft-exit", "offline_preservation.legacy-history"),
    "draft-transfer": ("offline_preservation.selection", "offline_preservation.transfer",
                       "offline_preservation.chat-target", "offline_preservation.chat-studio",
                       "offline_preservation.history-transfer"),
}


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


# Only full parents run follow-ups. Keep their original order. Scripts with
# an all-cases default run once, whereas workspace_feedback requires --case.
FOLLOW_UPS = {
    group: tuple(dict.fromkeys(case if case.startswith("workspace_feedback.") else case.partition(".")[0]
                              for case in parts.values() if case != GROUPS[group]))
    for group, parts in COMPONENTS.items()
}


def follow_ups(group):
    return FOLLOW_UPS.get(group, ())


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
        todo.update(case.partition(".")[0] for case in follow_ups(group))
        if script == "customization":
            section = group.partition(".")[2]
            todo.update(set((section,) if section else NATIVE_SECTIONS[script]) - {"navigation"})
        while todo:
            name = todo.pop()
            seen.add(name)
            refs = dependencies(name)
            if name == "prototype_acceptance" and "." in group:
                # Local imports in verify_send, model startup and studio captures.
                section = group.partition(".")[2]
                if section not in ("chat", "model"):
                    refs = refs - {"model_start_feedback", "chat_continuity"}
                if section not in ("chat", "video", "hanhua"):
                    refs = refs - {"navigation_motion"}
                if section != "history":
                    refs = refs - {"image_generation", "window_layout"}
            if name == "window_layout" and group != "window-layout":
                # Other modules import normal_close only. The two walkthroughs
                # are imported on demand by _add_independent_check.
                refs = refs - {m for s, m in (("landing", "landing_continuity"), ("related", "related_controls"))
                               if group != f"window-layout.{s}"}
            todo.update(refs - seen)
        # Hash the whole closure in each consumer, including shared helpers.
        # Changing an import edge also changes that consumer's input set.
        per_group[group] = {modules[m] for m in seen}
        if "offline_preservation" in seen:
            assets = TESTS.parent / "src/QwenLocalChat.WinUI/Assets"
            per_group[group].update(require(assets / name) for name in ("BrandApricot.png", "BrandCoast.png"))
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
    for group in per_group:
        if modules["hanhua_queue"] in per_group[group]:
            per_group[group].add(require(fixtures / "service/TranslationFixture.cs"))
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


def validate_selection(names, choices=PROBES):
    if (not isinstance(names, list) or not names or any(not isinstance(g, str) or g not in choices for g in names)
            or len(names) != len(set(names))):
        raise ValueError("Choose unique Scope.Groups from the preflight list of operations, groups or sections")
    if any("." in name and name.partition(".")[0] in names for name in names):
        raise ValueError("Select a whole group or its sections, not both")


# Use the prior source already checked at the start of maintenance. A dedicated
# owner can be compared as a file. For mixed files compare only the relevant
# members so e.g. a new welcome title cannot schedule chat or model startup.
SOURCE_OWNERS = {
    "WinUI/MainPage.Dock.cs": ("window-layout.landing", ("bool HasLandingDraft(", "void PlaceNewCommand(")),
    "WinUI/MainPage.Images.cs": ("prototype_acceptance.history", ("IsImageDraftDetails", "RestoreImageView(", "void BindImageTask(")),
    "WinUI/MainPage.xaml.cs": ("prototype_acceptance.history", ("IsChatDraftDetails", "void ApplySessionToUi(", "void UpdateChatEmptyState(")),
    "WinUI/MainPage.Welcome.cs": ("shared-return", ("AnimateScene", "SceneLayoutUpdated")),
    "WinUI/StarterController.cs": ("shortcut-save", ()),
    "Core/ConversationSession.cs": ("history-edit", ("QuestionDraft", "PruneQuestionEdits", "KeepPreviousBranch")),
    "WinUI/Program.cs": ("window-ownership", ()),
    "Core/MemoryWriteQueue.cs": ("chat_continuity.memory", ()),
    "Core/VideoSessionStore.cs": ("video-history", ("HistoryReadPending", "ReadHistory(", "HasNewWork(", "LoadInto(",
                                                   "Save(VideoSessionWorkspace ", " ToDto(", " ToSession(")),
    "WinUI/VideoGenerationPanel.xaml.cs": ("video-history", ("bool TrySaveWindowDraft(", "bool SaveCurrentHistory(",
                                                           "void CaptureIntoSession(")),
    "WinUI/MainPage.Windows.cs": ("video-history", ("SaveWindowDraft(",)),
    "Core/ChatTurnInput.cs": ("offline_preservation.legacy-history", ("out bool partialLegacyFiles",)),
    "Core/CreativeStudio.cs": ("draft-transfer", ("RestoreRejectedLink(", "Save(CreativeStudio book", "ReadBook(")),
    "WinUI/VideoGenerationPanel.Transfer.cs": ("draft-transfer", ("SaveTransferredDraft(", "CreateTransferredDraft(",
                                                                  "FlushPendingTransferSource(", "CreateFirstFrameDraft(",
                                                                  "CreateChatDraft(")),
    "WinUI/MainPage.Transfer.cs": ("draft-transfer", ("bool AcceptVideoDraft(", "bool CreateVideoDraftFromChat(")),
    "WinUI/MainPage.StudioSend.cs": ("draft-transfer", ("Task DeliverAsync(", "Action<string, Action> DirectTransfer(")),
    "WinUI/VideoGenerationPanel.StudioSource.cs": ("draft-transfer", ("void NewStudioScript(",)),
    "Core/VideoSession.cs": ("draft-transfer", ("CreateTransferredDraft(",)),
    "WinUI/VideoGenerationPanel.BoardDraft.cs": ("draft-transfer", ("CreateBoardDraftAsync(",)),
    "WinUI/VideoGenerationPanel.StudioLayout.cs": ("offline_preservation.history-identity", ("bool HasStudioWork",)),
    "WinUI/HanhuaPanel.xaml.cs": ("offline_preservation.history-glossary", ("bool HasStudioWork",)),
    "Core/WorkspaceHistoryPolicy.cs": ("offline_preservation.history-glossary", ("bool HasHanhuaWork(", "bool HasHanhuaGlossary(")),
}


def source_operations(baseline, files):
    if not isinstance(baseline, dict) or not all(isinstance(baseline.get(key), str) for key in ("Archive", "Sha256")):
        raise ValueError("Provide the previous source baseline archive and SHA-256")
    path = Path(baseline["Archive"])
    if not path.is_absolute() or not path.is_file() or sha(path) != baseline["Sha256"].lower():
        raise ValueError("Wrong or missing source baseline")
    files.add(path)
    operations = set()

    def parts(raw, symbols):
        text = raw.decode("utf-8-sig").replace("\r\n", "\n")
        # A standalone line comment is irrelevant. Be conservative when the file
        # may contain a multiline string, where the same line is real data.
        if not re.search(r'@\$?"|"""', text):
            text = re.sub(r"(?m)^[ \t]*//[^\n]*(?:\n|$)", "", text)
        if not symbols:
            return text
        members = re.split(r"(?m)(?=^    (?:private|public|protected|internal) )", text)
        return [part.strip() for part in members if any(symbol in part for symbol in symbols)]

    with zipfile.ZipFile(path) as archive:
        for suffix, (operation, symbols) in SOURCE_OWNERS.items():
            name = "src/QwenLocalChat." + suffix
            current = require(TESTS.parent / name)
            files.add(current)
            if parts(archive.read("local-chat/" + name), symbols) != parts(current.read_bytes(), symbols):
                operations.add(operation)
    return operations


def candidate_scope(record, request, source_files=None, *, linked=None):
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
    validate_selection(names, PROBES | OPERATIONS)
    selected = set(names)
    if "Baseline" in record:
        selected.update(source_operations(record["Baseline"], source_files if source_files is not None else set()))
    else:
        # Legacy plans have no source reference. Keep linked checks when the
        # original plan already names both sides of a shared operation.
        covered = selected | {f"{g}.{s}" for g in selected for s in SECTIONS.get(g, ())}
        if {"customization.visual_shortcuts", "product_starters"} <= covered:
            selected.add("shortcut-save")
        if "window-layout.landing" in covered and len(covered.intersection(OPERATIONS["shared-return"][1:])) >= 2:
            selected.add("shared-return")
        if {"edit_regeneration", "chat_continuity.files"} <= covered:
            selected.add("history-edit")
        if {"workspace_reconnect.ownership", "close-prompt"} <= covered:
            selected.add("window-ownership")
    if linked is not None:
        linked.update(selected.difference(names))
    for key in selected.intersection(OPERATIONS):
        validate_selection(list(OPERATIONS[key]))
        selected.update(OPERATIONS[key])
    if selected - PROBES.keys() - OPERATIONS.keys():
        raise ValueError("Invalid operation in source coverage")
    names = [n for n in PROBES if n in selected and ("." not in n or n.partition(".")[0] not in selected)]
    if request["FirstChatModel"] and "first_question" not in names:
        raise ValueError("Include first_question in Scope.Groups to check a real model")
    return scope, names


def selection_summary(planned, linked):
    """Describe the resolved obligations. Never count a section as its parent."""
    return {"Planned": planned, "Linked": sorted(linked),
            "Counts": {"Groups": sum(n in GROUPS for n in planned),
                       "Sections": sum("." in n for n in planned),
                       "Specialists": sum(n in SPECIALISTS for n in planned)}}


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
        sources, linked = set(), set()
        self.scope, self.planned = candidate_scope(record, request, sources, linked=linked)
        self.selection = selection_summary(self.planned, linked) if self.scope else None
        if self.scope and not local:
            if linked:
                print("Linked by " + ("source changes" if "Baseline" in record else "legacy plan")
                      + ": " + ", ".join(sorted(linked)), flush=True)
            print("Selected checks: " + ", ".join(self.planned), flush=True)
        group = request["Group"]
        if ready and group and group not in self.planned:
            raise ValueError("Expand the candidate plan before retrying an unplanned group")
        names = [group] if group and not ready else self.planned
        common, per_group = probe_inputs(dict.fromkeys([*names, *rechecks]))
        common.update(sources)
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
               "hanhua": {"HomeGameKind", "BeginHanhuaStudio"},
               "image": {"ImagePrompt", "ImageSubmit"}}
    entry = result.get("videoEntry", {})
    if (entry.get("status") != "PASS" or entry.get("errors") != []
            or not all(entry.get(k) is True for k in ("editorReturn", "missing", "retained"))):
        raise ValueError("Missing video entry, draft or unavailable-clip controls")
    for action in ("cold", "history"):
        samples = entry.get("entries", {}).get(action, {}).get("samples", [])
        if (not any(s.get("phase") == "render" for s in samples)
                or any(s.get("editor") is not False or s.get("landing") is not False
                       or (s.get("play") and not s.get("clip")) for s in samples)
                or not samples[-1].get("clip") or not samples[-1].get("draft")
                or samples[-1].get("loading") is not False):
            raise ValueError(f"Invalid transition to Watch mode: {action}")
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
                if page != "hanhua":
                    draft = f"{dock['direction'].lower()}-{size['name']}-{page}-draft"
                    direct = size["workspaces"][page]["pointerTargets"].get(draft, [])
                    check_targets(draft, direct, {"NewSessionButton"})
                    state = size["workspaces"][page]
                    command = state.get("draftCommand", {})
                    offsets = state.get("draftAlignment", {})
                    card = {"chat": "ChatComposerSurface", "image": "ImageComposerSurface",
                            "video": "StudioHomeCard"}[page]
                    if (command.get("present") is not True or command.get("IsEnabled") is not True
                            or not (command.get("name") or "").strip() or card not in offsets):
                        raise ValueError(f"Missing usable draft command or card: {draft}")
                    if dock["direction"] in ("Top", "Bottom"):
                        measurements = state.get("draftMeasurements") or []
                        sample = measurements[-1] if measurements else {}
                        button, surface = sample.get("button") or {}, sample.get("card") or {}
                        hit = next(h for h in direct if h["target"] == "NewSessionButton")
                        if (not all(type(r.get(k)) in (int, float) and math.isfinite(r[k])
                                    for r, keys in ((surface, ("x", "w")), (button, "xywh"), (hit, "xy"))
                                    for k in keys)
                                or not 0 < button["w"] < surface["w"] or button["h"] <= 0
                                or abs(button["x"] + button["w"] - surface["x"] - surface["w"]) > 2
                                or not button["x"] <= hit["x"] <= button["x"] + button["w"]
                                or not button["y"] <= hit["y"] <= button["y"] + button["h"]):
                            raise ValueError(f"Missing right-aligned New or mismatched hit: {draft}")
                    for key, movement in offsets.items():
                        if (set(movement) != set("xywh")
                                or not all(type(n) in (int, float) and abs(n) <= 2 for n in movement.values())):
                            raise ValueError(f"Unexpected draft movement: {draft} {key}")


def check_interaction(data, section):
    # Read actual captured states. A section label, a menu invocation or a
    # correct final frame cannot substitute for the requested observations.
    selected = (section,) if section else SECTIONS["prototype_acceptance"]
    states = {
        "video": "cinema.home cinema.video cinema.portrait cinema.square cinema.landscape "
                 "cinema.video-compact cinema.portrait-compact disabled.home disabled.video",
        "hanhua": "pine.home pine.cancel pine.hanhua pine.hanhua-compact",
        "history": "pine.history pine.clip",
        "home": "folio.chat folio.video folio.hanhua folio.typed folio.imported",
        "settings": "orbit.settings", "large": "large.video large.video-compact large.hanhua large.hanhua-compact",
    }
    expected = [state for key in selected for state in states.get(key, "").split()]
    if data.get("observed") != expected or not data.get("exe") or not {
            "QwenLocalChat.WinUI.dll", "QwenLocalChat.Core.dll"} <= data.get("sha", {}).keys():
        raise ValueError("Missing or wrong interaction states or build identity")
    targets = data.get("pointerTargets", {})
    if "home" in selected:
        chat = {"MessageInput", "AttachChatFileButton", "ChatInstructionButton", "ComposerModelButton",
                "ChatInputInfoButton", "ExpandChatInputButton", "MoreActionsButton", "SendButton", "chat-lower-body"}
        for label, required in {
            "chat": chat, "chat-return": chat,
            "video": {"StudioHomePrompt", "ExpandHomeVideoPrompt", "ImportFirstFrame", "StudioHomeMore", "BeginVideoStudio"},
            "hanhua": {"HomeGameKind", "HomeImageKind", "StudioHomeMore", "BeginHanhuaStudio"},
        }.items():
            check_targets(label, targets.get(label, []), required)
        if (not all(data.get("keyboard", {}).get(k) for k in ("MessageInput", "StudioHomePrompt"))
                or data.get("folderCancelPreservedKind") is not True):
            raise ValueError("Missing typing or folder cancellation evidence")
    if "history" in selected:
        check_targets("chat-history", targets.get("chat-history", []), {"MessageInput", "SendButton", "chat-lower-body"})
        for area, controls in {
            "chat": "SessionPicker ChatDraftHeading ChatDraftBodyText MessageInput",
            "image": "ImageHistory ImageDraftHeading ImageDraftText ImagePrompt",
            "video": "VideoSessionPicker VideoPromptInput",
        }.items():
            draft = data.get("savedDrafts", {}).get(area, {})
            if not draft.get("id") or not draft.get("blank") or draft["id"] == draft["blank"]:
                raise ValueError(f"Missing separate {area} draft and new session")
            for stage in ("recent", "reopen"):
                state = draft.get(stage, {})
                visible = set(state.get("visible", []))
                new, toolbar = state.get("new", {}), state.get("toolbar", {})
                if (state.get("id") != draft["id"] or not set(controls.split()) <= visible
                        or visible & {"ChatEmptyState", "ImageIntroduction", "StudioIntroduction", "RecentChatStrip"}
                        or not all(type(r.get(k)) in (int,float) and math.isfinite(r[k]) for r in (new,toolbar) for k in ("x","w"))
                        or not 0 < new["w"] < toolbar["w"]
                        or abs(new["x"] + new["w"] - toolbar["x"] - toolbar["w"]) > 2):
                    raise ValueError(f"Missing matching {area} draft details at {stage}")
    if "model" in selected:
        model = data.get("modelStart", {})
        if (model.get("status") != "PASS" or not model.get("home", {}).get("history")
                or not all(model.get(case, {}).get("recovered") is True for case in ("cancel", "exit"))):
            raise ValueError("Missing visible model startup or recovery evidence")
    motion = data.get("motion", {})
    if "video" in selected and (not motion.get("True", {}).get("reveal") or not motion.get("False", {}).get("frames")):
        raise ValueError("Missing studio expansion or motion-off evidence")
    if "hanhua" in selected and len(motion.get("hanhua", {}).get("intermediate", [])) < 3:
        raise ValueError("Missing hanhua studio expansion")
    for page, modes in (("video", [True, False]), ("hanhua", [True])):
        if page not in selected:
            continue
        captures = data.get("returnMotion", {}).get(page, [])
        if len(captures) != len(modes):
            raise ValueError(f"Missing {page} return")
        # Reuse the capture's own frame and continuity criteria on receipt replay.
        sys.path.insert(0, str(PROBE))
        try:
            from navigation_motion import assert_studio_return
        finally:
            sys.path.pop(0)
        for capture, enabled in zip(captures, modes):
            if capture.get("page") != page or capture.get("enabled") is not enabled:
                raise ValueError(f"Wrong {page} return or motion preference")
            try:
                assert_studio_return(capture)
            except (AssertionError, IndexError, KeyError, TypeError) as exc:
                raise ValueError(f"Invalid {page} return: {exc}") from exc
    if "chat" not in selected:
        return
    chat_run = data.get("chat", {})
    if (not all(chat_run.get(k) is True for k in ("typingStayedHome", "receivedByLoopback", "committed"))
            or not chat_run.get("changedWhileWaiting") or not chat_run.get("waiting")
            or not chat_run.get("completion", "").startswith("本轮完成")):
        raise ValueError("Missing chat delivery, waiting, switch or completion evidence")
    interrupted = chat_run.get("interrupted", {})
    check_targets("interrupted chat", interrupted.get("pointerTargets", {}).get("returned", []),
                  {"MessageInput", "chat-lower-body", "SendButton", "StarterModule_organize", "BrowseRecentChats"})
    home, card = interrupted.get("home", {}), interrupted.get("returned", {})
    if (not 0 < interrupted.get("leaveMs", 0) < 340 or "y" not in interrupted.get("middle", {})
            or any(key not in home or key not in card or abs(card[key] - home[key]) > 2 for key in ("x","y","w","h"))
            or not home["y"] + 4 < interrupted["middle"]["y"] < interrupted.get("origin", {}).get("y", 0) - 4):
        raise ValueError("Missing interrupted return or displaced chat composer")
    cycle = chat_run.get("cycle", {})
    pages = [page for _, page in cycle.get("visited", [])]
    route = ["Video", "Hanhua", "Video", "Chat", "Hanhua", "Chat"]
    if (cycle.get("stable") is not True or len(cycle.get("rows", [])) < 10
            or pages not in (route, ["Chat", *route])
            or len(chat_run.get("entry", {}).get("intermediate", [])) < 3):
        raise ValueError("Missing stable tab switch or card movement")


def check_starters(data, expected):
    cases = data.get("cases", {})
    if set(cases) != set(expected) or any(
            row.get("case") != key or row.get("status") != "PASS" or row.get("errors") or row.get("skipped")
            or row.get("sha") != data.get("sha") or not row.get("wide") or not row.get("compactRecents")
            for key, row in cases.items()):
        raise ValueError("Missing or mismatched shortcut library evidence")


def check_clip_controls(group, data):
    if group == "video_relocation":
        views = data.get("compactClip")
        if (data.get("saveRollbackAndReplacedPrevious") != "pass" or not data.get("invalidRejected")
                or not data.get("reopened") or not isinstance(views, dict)
                or not {"afterRelocation", "short", "narrow", "restored"} <= views.keys()):
            raise ValueError("Missing clip relocation or compact editor evidence")
        for key in ("afterRelocation", "short", "narrow", "restored"):
            view = views[key]
            if (not isinstance(view, dict) or view.get("selected") != "new" or view.get("kept") is not True
                    or type(view.get("preview")) not in (float, int) or not view["preview"] > 0
                    or view.get("direct") is not (key in ("afterRelocation", "restored"))):
                raise ValueError(f"Unusable clip selection after relocation: {key}")
        if not abs(views["afterRelocation"]["preview"] - views["restored"]["preview"]) <= 2:
            raise ValueError("Clip preview only recovered after resizing")
    elif group == "video_versions":
        changes = data.get("shortEditor")
        if (not all(data.get(k) for k in ("reopened", "sameNames", "draftRestored", "switchedTwice"))
                or not isinstance(changes, list) or len(changes) != 2
                or any(not isinstance(step, dict) or step.get("version") != key or step.get("menu") is not True
                       or step.get("draftKept") is not True for step, key in zip(changes, ("a", "b")))):
            raise ValueError("Missing compact clip menu switches or preserved draft")


def check_coverage(name, data, *, batch=False):
    group, _, section = name.partition(".")
    # Existing --case scripts retain their own PASS + case identity contract.
    component = COMPONENTS.get(group, {}).get(section)
    partial = section and group not in CASE_GROUPS and not component
    if (data.get("status") != ("SECTION_PASS" if partial else "PASS")
            or data.get("section") != (section if partial else None) or data.get("errors") or data.get("skipped")):
        raise ValueError(f"Probe did not pass: {name}")
    check_clip_controls(group, data)
    for field in ("checks", "cases"):
        values = data.get(field)
        if group in SECTIONS and isinstance(values, dict) and any(
                isinstance(v, dict) and (v.get("skipped") or "failure" in v) for v in values.values()):
            raise ValueError(f"Skipped or failed {field} in {name}")
    if component:
        case = component.partition(".")[2]
        hashes = data.get("sha256", data.get("sha", {}))
        if (data.get("foreground") or not {"QwenLocalChat.WinUI.dll", "QwenLocalChat.Core.dll"} <= hashes.keys()
                or (section == "modules" and not all(data.get(key) for key in ("samples", "released", "labels", "compact")))
                or (section == "editing" and not all(data.get(key) for key in ("chatPrompt", "protectedDraft", "pinRetry")))
                or (section in ("memory", "shortcut_feedback") and (data.get("case") != case
                    or not data.get("warningAfterUnrelatedCancel" if case == "memory" else "afterRetry")))
                or (section == "layout" and not all(data.get("states", {}).get(key) for key in
                    ("ordinary", "systemMaximized", "restored", "wideStandard", "wideReading", "narrow")))
                or (section in ("appearance", "feedback") and data.get("case") != section)
                or (section == "appearance" and not data.get("rows"))
                or (section == "feedback" and ("removed" not in data or not data.get("TextSelect")))
                or (section == "order" and not (data.get("dropped") and data.get("reset")))
                or (section == "paths" and (not data.get("checked") or data["checked"] != data.get("reopened")))
                or (section == "move" and not data.get("checks"))
                or (section == "tasks" and not (data.get("lastDraftSaved") and data.get("singleReply")))
                or (section == "ownership" and len(data.get("runs", [])) != 2)):
            raise ValueError(f"Incomplete component evidence: {name}")
        if name in STARTERS:
            check_starters(data, STARTER_CASES if batch else (case,))
    elif group == "prototype_acceptance":
        check_interaction(data, section)
    elif group == "customization":
        checks = data.get("checks")
        expected = {section} if section else set(NATIVE_SECTIONS[group])
        if (not isinstance(checks, dict) or set(checks) != expected
                or any(not isinstance(v, dict) or not v for v in checks.values())):
            raise ValueError(f"Missing or invalid customization evidence: {name}")
    elif group == "window-layout":
        checks = data.get("checks", {})
        expected = set(WINDOW_CHECKS[section]) if section else set().union(*WINDOW_CHECKS.values())
        if set(checks) != expected or not all(checks.values()):
            raise ValueError(f"Missing or invalid window evidence: {name}")
        for key in ("normal", "transition", "wide", "wideShort", "maximized", "largeFontHeaders", "largeFontCompactActions"):
            if key in expected and set(checks[key]) != {"chat", "video", "hanhua", "image"}:
                raise ValueError(f"Incomplete four-workspace evidence: {name}/{key}")
        if "landing" in expected:
            check_landing_evidence(checks["landing"])
    elif group == "offline_preservation":
        check_preservation(name, section, data)
    elif group == "product_search":
        expected_owners = {
            "chat": ["A", "paper-b"],
            "video": ["video-other", "video-paper"],
            "hanhua": ["hanhua-other", "hanhua-paper"],
        }
        if (any(data.get(page) != owner[-1] for page, owner in expected_owners.items())
                or data.get("owners") != expected_owners):
            raise ValueError("Missing search owner handoff evidence")
        match = data.get("match")
        if (not isinstance(match, dict) or set(match) != {"y", "h", "top", "bottom"}
                or any(isinstance(value, bool) or not isinstance(value, (int, float))
                       for value in match.values())
                or not match["h"] > 0 or not match["top"] <= match["y"]
                or not match["y"] + match["h"] <= match["bottom"]):
            raise ValueError("Search hit was not observed inside the transcript")
    elif group in CASE_GROUPS:
        cases = data.get("cases")
        if group == "hanhua_submission" and section:
            if (data.get("case") != section
                    or (section != "running_cancel" and (not data.get("queue") or not data.get("reopened")))):
                raise ValueError(f"Wrong submission case: {name}")
            if section == "running_cancel":
                check_running_cancel(data)
        elif group == "hanhua_submission":
            if cases != CASE_GROUPS[group]:
                raise ValueError(f"Incomplete submission cases: {name}")
            check_running_cancel(data.get("running_cancel"))
        elif (not isinstance(cases, dict) or set(cases) != ({section} if section else set(CASE_GROUPS[group]))
              or not all(cases.values())):
            raise ValueError(f"Wrong cases: {name}")
        if group == "chat_continuity" and (not section or section == "stream_stop"):
            stream = cases.get("stream_stop") if isinstance(cases, dict) else None
            check_stream_stop(stream)


def check_draft_ownership(part, details):
    """Compare the original IDs before, during and after a rejected save."""
    first = details[0]
    rows = first.get("rows")
    if not isinstance(rows, dict) or set(rows) != {"video-history", "video-empty", "video-same-title"}:
        raise ValueError("Missing original video library")
    # An open manual draft keeps its duration. A blank editor after a
    # read failure uses the five seconds specified in the text.
    sent_at = {"history-read": len(details), "history-transfer": 2, "selection": 3}[part]
    for index, item in enumerate(details):
        current, trips = item.get("rows"), item.get("trips")
        if (not isinstance(current, dict) or any(current.get(k) != v for k, v in rows.items())
                or item.get("reference") != first.get("reference") or item.get("media") != first.get("media")):
            raise ValueError("Original video draft, reference or media changed")
        active = item.get("active")
        if index < sent_at:
            if current != rows or active != "video-history" or trips != []:
                raise ValueError("The rejected or absent handoff changed the library")
            continue
        target = details[sent_at].get("active")
        if (not isinstance(target, str) or not target or target in rows or active != target
                or set(current) != set(rows) | {target} or not isinstance(current[target], dict)
                or not isinstance(trips, list) or len(trips) != 1 or not isinstance(trips[0], dict)
                or trips != details[sent_at]["trips"]):
            raise ValueError("Retry must create and keep one new linked draft")
        draft, link = current[target], trips[0]
        source, pointer = link.get("source"), draft.get("draftChatSource")
        duration, automatic = (8, False) if part == "selection" else (5, True)
        if (link.get("targetSession") != target or link.get("destination") != "Video"
                or not isinstance(source, dict) or source.get("area") != "Chat" or source.get("session") != "A"
                or not isinstance(pointer, dict) or pointer.get("sessionId") != "A" or pointer.get("row") != 1
                or pointer.get("turnId") != "A" or source.get("passage") != pointer
                or not source.get("text") or source["text"] != draft.get("draftPrompt")
                or pointer.get("excerpt") != source["text"] or draft.get("durationSeconds") != duration
                or draft.get("automaticDuration") is not automatic):
            raise ValueError("Wrong source, target or duration after retry")
        if any(draft.get(k) for k in ("firstFramePath", "lastFramePath", "images", "referenceImagePath",
                                      "referenceVideoPaths", "referenceAudioPaths", "versions", "selectedVersionId",
                                      "lastOutputPath", "draftSourceId", "previousDraft")):
            raise ValueError("Text-only handoff inherited media or another draft")


def check_legacy_drafts(details):
    if details["legacy-reopened-limits"] != {"minimax-h3": 1, "alternate": 2}:
        raise ValueError("The reopened reference limits do not match the two saved profiles")
    for count in ("21", "22"):
        entry = details["legacy-defaults-" + count]
        if not isinstance(entry, dict) or entry.get("shown") != [count, "791", False]:
            raise ValueError("The old draft did not inherit the new step count")
        active, neighbor = entry.get("active"), entry.get("neighbor")
        if (not isinstance(active, dict) or active.get("id") != "video-same-title" or active.get("steps") is not None
                or active.get("seed") != 791 or not isinstance(neighbor, dict) or neighbor.get("id") != "video-history"
                or neighbor.get("steps") != 14 or neighbor.get("seed") != 149):
            raise ValueError("Wrong legacy draft or manual parameters")
        images = neighbor.get("referenceImagePaths")
        if (not isinstance(images, list) or len(images) != 2 or images[0] == images[1]
                or active.get("referenceImagePaths") != [images[1]] or active.get("referenceImagePath") != images[1]
                or images != details["legacy-defaults-21"]["neighbor"]["referenceImagePaths"]):
            raise ValueError("Lost or misbound legacy images")


def check_identity_assets(assets, glossary):
    def original(item, filename):
        return (isinstance(item, dict) and item.get("path") == filename
                and re.fullmatch("[0-9a-f]{64}", str(item.get("sha"))) is not None)

    if not isinstance(assets, dict):
        raise ValueError("Missing original files before history recovery")
    if glossary:
        references = [assets.get(key) for key in ("hanhua-history", "hanhua-same-title")]
    else:
        takes = assets.get("takes")
        if (assets.get("selected") != "b" or assets.get("seeds") != [149, 791]
                or not isinstance(takes, list) or len(takes) != 2
                or any(not original(item, key + "/same.mp4") or item.get("id") != key or item.get("seed") != seed
                       for item, (key, seed) in zip(takes, (("a", 37), ("b", 81))))
                or assets.get("last") != {"path": takes[1]["path"], "sha": takes[1]["sha"]}):
            raise ValueError("Original take, selected output or independent draft settings changed")
        references = assets.get("references")
    if (not isinstance(references, list) or len(references) != 2
            or any(not original(item, f"ref-{i}/same.png") for i, item in enumerate(references, 1))
            or references[0]["sha"] == references[1]["sha"]):
        raise ValueError("Missing or indistinguishable original images")


def check_history_identity(part, details):
    opened, veto, reopened = (details[key] for key in PRESERVATION_STEPS[part].split())
    if not all(isinstance(item, dict) for item in (opened, veto, reopened)):
        raise ValueError("Missing history conflict evidence")
    glossary = part == "history-glossary"
    filename = "hanhua-sessions.json" if glossary else "video-sessions.json"
    expected = {"hanhua-history", "hanhua-same-title"} if glossary else {"video-history", "video-empty", "video-same-title"}
    for step, required in ((opened, ("编号异常", "原记录已保留", "新稿尚未保存", filename)),
                           (veto, ("编号", "未保存", "修复", "取消"))):
        if not isinstance(step.get("notice"), str) or any(word not in step["notice"] for word in required):
            raise ValueError("Missing visible notice about a history conflict")
    if glossary and (opened.get("editor") != opened.get("notice") or reopened.get("source") != ""):
        raise ValueError("Missing glossary warning or a source was needed to reopen the glossary")
    assets = opened.get("assets")
    check_identity_assets(assets, glossary)
    if assets != reopened.get("savedAssets") or assets != reopened.get("assets"):
        raise ValueError("Original files changed on save or reopen")
    old, new = opened.get("drafts"), reopened.get("drafts")
    active, draft = reopened.get("active"), veto.get("draft")
    if (not isinstance(old, dict) or set(old) != expected
            or not re.fullmatch(r"[0-9a-f]{64}", str(opened.get("original"))) or opened["original"] != veto.get("original")
            or not isinstance(active, str) or not active or active in old
            or not isinstance(draft, str) or not draft or draft in old.values()
            or new != {**old, active: draft} or reopened.get("shown") != draft or reopened.get("stale") is not False):
        raise ValueError("Original or unsaved draft lost during conflict recovery")


def check_preservation(name, section, data):
    parts = [section] if section else list(PRESERVATION_STEPS)
    if (data.get("parts") != parts or not data.get("exe") or not data.get("ui") or not data.get("core")
            or data.get("foreground") or data.get("error") or not isinstance(data.get("steps"), list)):
        raise ValueError(f"Incomplete preservation receipt: {name}")
    observed = []
    for step in data["steps"]:
        if not isinstance(step, dict) or step.get("ok") is not True or not isinstance(step.get("key"), str):
            raise ValueError(f"Failed preservation step: {name}")
        observed.append(step["key"])
    required = [PRESERVATION_STEPS[part].split() for part in parts]
    if (len(observed) != len(set(observed)) or set(observed) != set().union(*required)
            or any([key for key in observed if key in keys] != keys for keys in required)):
        raise ValueError(f"Missing, extra or out-of-order preservation step: {name}")
    pids = data.get("pids")
    # Two launches per history library, plus draft-exit and legacy-history.
    launches = (2 + sum(key.startswith("history-") for key in parts)) * 2 + 4 * 3
    if section:
        launches = 3 if section in {"selection", "transfer", "chat-target", "chat-studio"} else 2
    if (not isinstance(pids, list) or len(pids) != launches or not all(type(pid) is int and pid > 0 for pid in pids)
            or any(left == right for left, right in zip(pids, pids[1:]))):
        raise ValueError(f"Missing client restart: {name}")
    details = {step["key"]: step.get("detail") for step in data["steps"]}
    for part in ("history-read", "history-transfer", "selection"):
        if part in parts:
            evidence = [details[key] for key in PRESERVATION_STEPS[part].split()]
            if not all(isinstance(item, dict) for item in evidence):
                raise ValueError(f"Missing draft evidence: {name}")
            check_draft_ownership(part, evidence)
    if "legacy-history" in parts:
        check_legacy_drafts(details)
    for part in ("history-identity", "history-glossary"):
        if part in parts:
            check_history_identity(part, details)


def check_stream_stop(evidence):
    if not isinstance(evidence, dict):
        raise ValueError("Missing stream-stop evidence")
    partial = evidence.get("partial")
    draft = evidence.get("newerDraft")
    before = evidence.get("backgroundStatusBefore")
    after = evidence.get("backgroundStatusAfter")
    if (not isinstance(partial, str) or "第 001 段流式内容" not in partial or "最终一段。" in partial
            or not isinstance(draft, str) or not draft
            or evidence.get("activeAfterRestart") != "B"
            or not isinstance(before, str) or "后台" not in before or "乙会话旧回答" not in before
            or not isinstance(after, str) or "生成" in after or "Generating" in after):
        raise ValueError("Incomplete stream-stop handoff evidence")


def check_running_cancel(evidence):
    if not isinstance(evidence, dict) or evidence.get("case") != "running_cancel":
        raise ValueError("Missing running-cancel case evidence")
    progress = evidence.get("duringAProgress")
    handoff = evidence.get("afterHandoff")
    reopened = evidence.get("reopened")
    calls = evidence.get("calls")
    jobs = evidence.get("jobs")
    expected_jobs = {"source-a": "cancelled", "source-b": "succeeded"}
    def valid_jobs(rows):
        return (isinstance(rows, list) and len(rows) == 2 and all(isinstance(row, list) and len(row) >= 2
                and isinstance(row[0], str) and isinstance(row[1], str) for row in rows)
                and {row[0]: row[1] for row in rows} == expected_jobs)
    if (not all(isinstance(value, dict) for value in (progress, handoff, reopened))
            or not all(isinstance(value, str) and value for value in
                       (progress.get("selected"), progress.get("source"), handoff.get("selected"), handoff.get("source")))
            or not progress["source"].endswith("source-b") or progress.get("engine") != "local"
            or progress.get("button") != "更新队列" or not handoff["source"].endswith("source-b")
            or handoff.get("engine") != "local" or "source-a" in handoff.get("status", "")
            or not isinstance(calls, list) or [row[0] for row in calls if isinstance(row, list) and row] != ["source-a", "source-b"]
            or not valid_jobs(jobs) or reopened.get("queue") != [] or not valid_jobs(reopened.get("jobs"))
            or evidence.get("events") != ["start source-a", "second-progress source-a", "A at B start: cancelled", "start source-b"]):
        raise ValueError("Incomplete running-cancel handoff evidence")


def receipt(root, name, item, inputs, *, source=None):
    # No paths from checkpoints outside their original group/output tree.
    run = item["Run"]
    if not re.fullmatch(r"installed-[0-9a-f]{32}", run):
        raise ValueError("Invalid receipt directory")
    batch = item.get("Batch", False)
    if batch and (batch is not True or name not in STARTERS):
        raise ValueError(f"Invalid shortcut batch: {name}")
    path = root / run / ("customization.starters" if batch else name) / "receipt.json"
    if path.resolve() != path or sha(path) != item["Sha256"]:
        raise ValueError(f"Invalid receipt: {path}")
    data = read(path)
    check_coverage(name, data, batch=batch)
    checks = item.get("FollowUps", {})
    if set(checks) != set(follow_ups(name)):
        raise ValueError(f"Missing or unexpected follow-up for {name}")
    for case, digest in checks.items():
        extra = path.parent / case / "receipt.json"
        if extra.resolve() != extra or sha(extra) != digest:
            raise ValueError(f"Invalid follow-up receipt: {extra}")
        result = read(extra)
        if case == "workspace_starters":
            check_starters(result, STARTER_CASES)
        hashes = result.get("sha", {})
        if (result.get("status") != "PASS" or result.get("errors") or result.get("foreground")
                or ("." in case and result.get("case") != case.partition(".")[2])
                or "QwenLocalChat.WinUI.dll" not in hashes or "QwenLocalChat.Core.dll" not in hashes
                or any(inputs.release.get(inputs.exe.parent / p) != h.lower() for p, h in hashes.items())):
            raise ValueError(f"Failed follow-up or wrong build: {case}")
    for field in ("executable", "exe", "app"):
        if field in data and Path(data[field]) != (source or inputs.exe):
            raise ValueError(f"Wrong executable in {path}")
    group, _, section = name.partition(".")
    use_sha = section in COMPONENTS.get(group, {}) or group in ("prototype_acceptance", "workspace_reconnect")
    hashes = data.get("sha256", data.get("sha", {}) if use_sha else {})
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


def run_probe(name, out, inputs, *, batch=None):
    # A checker fix of the same length within one second can otherwise load an
    # old .pyc. -B alone only suppresses writes, not reads.
    directory = out / ("customization.starters" if batch else name)
    args = [sys.executable, "-B", "-X", f"pycache_prefix={out / 'cache'}",
            str(PROBE / (PROBES[name] + ".py")),
            "--exe", str(inputs.exe), "--out", str(directory)]
    group, _, section = name.partition(".")
    if section in COMPONENTS.get(group, {}):
        case = COMPONENTS[group][section].partition(".")[2]
        if PROBES[name] == "workspace_modules":
            args.append("--suite-owns-desktop")
        if case and not batch:
            args.extend(["--case", case])
    elif section:
        args.extend(["--case" if group in CASE_GROUPS else "--section", section])
    if name == "window-layout.related" or (name == "window-layout" and inputs.scope):
        args.extend(["--change-ledger", str(LEDGER)])
    if name == "first-start":
        args.extend(["--icon-script", str(ICON)])
    if name == "first_question" and inputs.model:
        args.extend(["--model", str(inputs.model)])
    if not batch or name == batch:
        print(f"RUN {directory.name} -> {directory}")
        subprocess.run(args, cwd=PROBE, check=True)
    path = directory / "receipt.json"
    item = {"Run": out.name, "Sha256": sha(path), "Input": inputs.keys[name]}
    if batch:
        item["Batch"] = True
    for case in follow_ups(name):
        script, _, subcase = case.partition(".")
        folder = path.parent / case
        command = [sys.executable, "-B", "-X", f"pycache_prefix={out / 'cache'}",
                   str(PROBE / (script + ".py")), "--exe", str(inputs.exe), "--out", str(folder)]
        if script == "workspace_modules":
            command.append("--suite-owns-desktop")
        if subcase:
            command.extend(["--case", subcase])
        print(f"RUN {name} / {case} -> {folder}", flush=True)
        subprocess.run(command, cwd=PROBE, check=True)
        item.setdefault("FollowUps", {})[case] = sha(folder / "receipt.json")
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
        if (report["Scope"] != inputs.scope or report.get("Groups") != inputs.scope["Groups"]
                or report.get("FullSuite") is not False or report.get("Selection") != inputs.selection
                or set(expected) != set(planned)
                or any(report[key] != value for key, value in unverified(planned).items())):
            raise ValueError("Candidate scope or selected receipts changed")
    else:
        if set(report["TaskReceipts"]) != set(TASKS):
            raise ValueError("Incomplete candidate task receipts")
        expected = report["TaskReceipts"] | {g: report[key] for g, (_, key) in LEGACY.items()}
    if report.get("FollowUpSha256") != {n: state["Passed"][n]["FollowUps"] for n in planned if follow_ups(n)}:
        raise ValueError("Candidate follow-up hashes changed")
    for name, item in state["Passed"].items():
        if (item["Input"] != inputs.keys[name] or item["Sha256"] != report["ReceiptSha256"][name]
                or (name in report["Executed"]) != (item["Run"] == completed["Run"])
                or receipt(root, name, item, inputs, source=source) != expected[name]):
            raise ValueError(f"Recheck candidate group: {name}")
    result = {"Path": str(path), "Sha256": completed["Sha256"], "Status": report["Status"],
              "Executable": str(source), "Continuous": continuous, "Scope": inputs.scope}
    if inputs.scope:
        result["Selection"] = inputs.selection
    return result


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
                                     "Sections": SECTIONS, "Operations": OPERATIONS, "Display": inputs.display})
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
    batch = next((n for n in todo if n in STARTERS), None) if set(STARTERS) <= set(todo) else None
    for name in todo:
        inputs.check()
        if track:
            passed.pop(name, None)
            save(checkpoint, dict(progress, Pending=name))
        passed[name] = run_probe(name, out, inputs, batch=batch if name in STARTERS else None)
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
        "FollowUpSha256": {name: passed[name]["FollowUps"] for name in paths if follow_ups(name)},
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
        # The local upgrade reader checks the ordered request in Groups.
        # Selection.Planned, not that compatibility field, owns receipt coverage.
        report.update(unverified(planned), Status="SCOPED_PASS", Scope=inputs.scope,
                      FullSuite=False, Groups=inputs.scope["Groups"],
                      Selection=inputs.selection, GroupReceipts=paths)
        counts = inputs.selection["Counts"]
        label = (f"SCOPED_PASS (selected={len(planned)}, groups={counts['Groups']}, "
                 f"sections={counts['Sections']}, specialists={counts['Specialists']}, "
                 f"executed={len(todo)}, reused={len(reused)})")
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
