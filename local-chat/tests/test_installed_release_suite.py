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
import zipfile
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
# The published order before introducing continuations. Independent of the runner.
ORDER = """customization first-start theme-icons window-layout settings-layout close-prompt
theme_caption task_recovery hanhua_queue hanhua_submission video_relocation video_versions
first_question workspace_reconnect video_first_setup edit_regeneration chat_continuity
chat_reference chat_sources chat_progress chat_revision chat_manuscript chat_automatic
export_roundtrip chat_message_copy chat_stream_reading""".split()
SCRIPTS = dict(zip(ORDER, ["customization", "installed_release", "icons", "window_layout",
                          "settings_layout", "close_prompt"] + ORDER[6:]))
SPECIALISTS = ["product_transfer", "product_starters", "product_search", "prototype_acceptance", "offline_preservation"]
CUSTOM = """navigation reading_scope chat_customization media_customization glossary_customization
workspace_copy artwork_picker toggle_theme interface_language visual_shortcuts visual_writing
visual_translation visual_homes visual_reading visual_video""".split()

PRESERVATION_SOURCES = {
    "Core/VideoSessionStore.cs": "    public void Save() { if (HistoryReadPending) ReadHistory(); }",
    "Core/CreativeStudio.cs": "    private void RestoreRejectedLink() { Restore(); }",
    "WinUI/VideoGenerationPanel.Transfer.cs": "    private void SaveTransferredDraft()\n    {\n        Save();\n    }",
    "WinUI/MainPage.Windows.cs": "    private string SaveWindowDraft() { Save(); }",
    "WinUI/MainPage.Transfer.cs": "    private bool AcceptVideoDraft() { Commit(); }",
    "WinUI/MainPage.StudioSend.cs": "    private async Task DeliverAsync() { Commit(); }",
    "WinUI/VideoGenerationPanel.StudioSource.cs": "    internal void NewStudioScript() { Commit(); }",
    "WinUI/VideoGenerationPanel.xaml.cs": "    private void CaptureIntoSession() { Save(); }",
    "Core/ChatTurnInput.cs": "    static object Restore(out bool partialLegacyFiles) { Read(); }",
    "Core/VideoSession.cs": "    public VideoSession CreateTransferredDraft() { Save(); }",
    "WinUI/VideoGenerationPanel.BoardDraft.cs": "    internal Task<string> CreateBoardDraftAsync() { Save(); }",
    "WinUI/VideoGenerationPanel.StudioLayout.cs": "    internal bool HasStudioWork => AlreadyEditing();",
    "WinUI/HanhuaPanel.xaml.cs": "    internal bool HasStudioWork => HasCurrentTask();",
    "Core/WorkspaceHistoryPolicy.cs": "    public static bool HasHanhuaWork() => HasTerms();",
    "WinUI/MainPage.Dock.cs": "    private void PlaceNewCommand() { Position(); }",
    "WinUI/MainPage.Images.cs": "    private void RestoreImageView() { Restore(); }",
    "WinUI/MainPage.xaml.cs": "    private void UpdateChatEmptyState() { Restore(); }",
}

PROBE = r'''
import json, sys
from pathlib import Path
root = Path(__file__).resolve().parents[1]
out = Path(sys.argv[sys.argv.index("--out") + 1])
name = out.name
with (root / ("followups" if not out.parent.name.startswith("installed-") else "calls")).open("a") as f:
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
    if not out.parent.name.startswith("installed-"):
        import hashlib
        stage = Path(sys.argv[sys.argv.index("--exe") + 1]).parent
        evidence["sha"] = {p: hashlib.sha256((stage / p).read_bytes()).hexdigest()
                           for p in ["QwenLocalChat.WinUI.dll", "QwenLocalChat.Core.dll"]}
        if "--case" in sys.argv:
            evidence["case"] = sys.argv[sys.argv.index("--case")+1]
    parent, _, section = name.partition(".")
    if name == "video_relocation":
        evidence.update(invalidRejected=True, saveRollbackAndReplacedPrevious="pass", reopened=True,
                        compactClip={key:dict(preview=h, selected="new", kept=True, direct=h > 200)
                                     for key,h in (("afterRelocation",243), ("short",148), ("narrow",140), ("restored",243))})
    if name == "video_versions":
        evidence.update(sameNames=True, draftRestored=True, reopened=True, switchedTwice=True,
                        shortEditor=[dict(version=k, menu=True, draftKept=True) for k in ("a","b")])
    if name == "workspace_starters":
        evidence["cases"] = {k:dict(case=k, status="PASS", sha=evidence["sha"], wide={"chat":1},
                                    compactRecents={"chat":1}) for k in ("old","empty","reordered")}
        if action == "missing-empty": del evidence["cases"]["empty"]
    cases = {"hanhua_submission": "draft update kind restore cancel reverse running_cancel",
             "chat_continuity": "legacy cancel different files earlier queue stream_stop",
             "chat_reference": "direct edit_quote title missing rich change stop retry expanded",
             "chat_sources": "mixed combined conflict correction retained"}
    if "CASES" in globals():
        cases[parent] = " ".join(CASES)
    stream_stop = {"partial": "第 001 段流式内容，已停止。", "newerDraft": "乙会话的新草稿",
                   "activeAfterRestart": "B", "backgroundStatusBefore": "后台：乙会话旧回答",
                   "backgroundStatusAfter": ""}
    running_cancel = {"case": "running_cancel", "status": "PASS",
                      "duringAProgress": {"selected": "b", "source": "D:/fixture/source-b", "engine": "local",
                                          "button": "更新队列", "status": "排队中 source-b"},
                      "afterHandoff": {"selected": "b", "source": "D:/fixture/source-b", "engine": "local",
                                       "status": "本机正在翻译"},
                      "calls": [["source-a", False, ""], ["source-b", True, "港町 = 潮音港"]],
                      "events": ["start source-a", "second-progress source-a", "A at B start: cancelled", "start source-b"],
                      "jobs": [["source-b", "succeeded"], ["source-a", "cancelled"]],
                      "reopened": {"queue": [], "jobs": [["source-b", "succeeded"], ["source-a", "cancelled"]]}}
    if action == "stream-missing-background": stream_stop.pop("backgroundStatusBefore")
    if action == "stream-wrong-active": stream_stop["activeAfterRestart"] = "A"
    if action == "running-missing-handoff": running_cancel.pop("afterHandoff")
    if action == "running-wrong-order": running_cancel["events"][2] = "start source-b"
    if action == "running-queued-a": running_cancel["jobs"] = [["source-b", "succeeded"], ["source-a", "queued"]]
    if action == "search-missing-owner": evidence["owners"] = {"chat": ["A", "paper-b"]}
    if action == "search-outside": evidence["match"] = {"y": 500, "h": 20, "top": 100, "bottom": 400}
    if not section and parent in cases:
        keys = cases[parent].split()
        evidence["cases"] = keys if parent == "hanhua_submission" else {k: {"tested": True} for k in keys}
        if parent == "chat_continuity": evidence["cases"]["stream_stop"] = stream_stop
        if parent == "hanhua_submission": evidence["running_cancel"] = running_cancel
    if parent == "product_search":
        evidence.setdefault("chat", "paper-b")
        evidence.setdefault("video", "video-paper")
        evidence.setdefault("hanhua", "hanhua-paper")
        evidence.setdefault("owners", {"chat": ["A", "paper-b"], "video": ["video-other", "video-paper"],
                                         "hanhua": ["hanhua-other", "hanhua-paper"]})
        evidence.setdefault("match", {"y": 240, "h": 32, "top": 120, "bottom": 620})
    if name in ("window-layout.modules","chat_continuity.memory","customization.editing","customization.shortcut_feedback") or section.startswith("starters_") or section=="starters":
        import hashlib
        assert "--section" not in sys.argv
        app = Path(sys.argv[sys.argv.index("--exe")+1])
        evidence["sha"] = {p: hashlib.sha256((app.parent/p).read_bytes()).hexdigest()
                           for p in ("QwenLocalChat.WinUI.dll","QwenLocalChat.Core.dll")}
        script = Path(__file__).stem
        if section == "modules":
            assert script == "workspace_modules" and "--suite-owns-desktop" in sys.argv
            evidence.update(released=True, samples=120, labels=["default"], compact=["side"], foreground=action=="foreground")
        elif section == "editing":
            assert script == "starter_editing"
            evidence.update(chatPrompt=True,protectedDraft=True,pinRetry=True)
        elif section == "starters" or section.startswith("starters_"):
            assert script == "workspace_starters"
            case = sys.argv[sys.argv.index("--case")+1] if "--case" in sys.argv else "all"
            assert case == ("all" if section == "starters" else section.removeprefix("starters_"))
            keys = ("old","empty","reordered") if case == "all" else (case,)
            evidence["cases"] = {k:dict(case=k, status="PASS", sha=evidence["sha"], wide={"chat":1},
                                        compactRecents={"chat":1}) for k in keys}
            if action == "missing-empty": del evidence["cases"]["empty"]
            if action == "wrong-owner": evidence["cases"]["old"]["case"] = "reordered"
            if action == "wrong-build": evidence["cases"]["reordered"]["sha"] = {}
        else:
            assert script == "workspace_feedback"
            case = sys.argv[sys.argv.index("--case")+1]
            assert case == ("memory" if section=="memory" else "shortcuts")
            evidence.update(case="other" if action=="misplaced" else case)
            evidence["warningAfterUnrelatedCancel" if case=="memory" else "afterRetry"] = {"tested":True}
    elif parent in ("settings-layout", "workspace_reconnect") and section:
        script = Path(__file__).stem
        assert "--section" not in sys.argv
        assert script == {"layout":"settings_layout","order":"settings_order","paths":"settings_paths",
                          "appearance":"workspace_details","feedback":"workspace_details","move":"workspace_reconnect",
                          "tasks":"task_windows","ownership":"window_ownership"}[section]
        import hashlib
        app = Path(sys.argv[sys.argv.index("--exe")+1])
        evidence["sha256" if section == "layout" else "sha"] = {
            p: hashlib.sha256((app.parent / p).read_bytes()).hexdigest()
            for p in ("QwenLocalChat.WinUI.dll", "QwenLocalChat.Core.dll")}
        if script == "workspace_details":
            assert sys.argv[sys.argv.index("--case")+1] == section
            evidence["case"] = section
        evidence.update({"layout":dict(states={"ordinary":1,"systemMaximized":1,"restored":1,"wideStandard":1,"wideReading":1,"narrow":1}),
                         "appearance":dict(rows=[1]), "feedback":dict(TextSelect={"result":1},removed=""),
                         "order":dict(dropped={"order":[1]},reset={"order":[2]}),
                         "paths":dict(checked=["field"],reopened=["field"]), "move":dict(checks=["moved"]),
                         "tasks":dict(singleReply=True,lastDraftSaved=True), "ownership":dict(runs=[1,2])}[section])
        if action == "lost-reopen":
            evidence.pop("reopened")
    elif section:
        assert Path(__file__).stem == parent.replace("-", "_")
        flag = "--section" if parent in ("customization", "window-layout", "prototype_acceptance") else "--case"
        assert sys.argv[sys.argv.index(flag)+1] == section
        if flag == "--section" and action != "fail":
            evidence.update(status="SECTION_PASS", section=section)
        if flag == "--case":
            if parent == "hanhua_submission":
                if section == "running_cancel": evidence.update(running_cancel)
                else: evidence.update(case=section, queue=[{"SessionId": "b"}], reopened=[["b", "source-b"]])
            else:
                evidence["cases"] = {section: {"checked": True}}
                if parent == "chat_continuity" and section == "stream_stop": evidence["cases"][section] = stream_stop
    if parent == "customization" and Path(__file__).stem == "customization":
        evidence["checks"] = {key: {"checked": True} for key in ([section] if section else SECTIONS)}
    if parent == "window-layout" and section != "modules":
        fields = {
            "responsive": "workArea initial dpi starterResize normal transition wide wideShort maximized",
            "restore": "workArea initial dpi moved reopened largeFontHeaders reopenedMaximized unmaximized largeFontCompactActions",
            "related": "related", "landing": "landing"}
        evidence["checks"] = checks = {key: {"tested": True} for s, keys in fields.items()
                                       if not section or section == s for key in keys.split()}
        for key in ("normal", "transition", "wide", "wideShort", "maximized", "largeFontHeaders", "largeFontCompactActions"):
            if key in checks:
                checks[key] = {name: {"tested": True} for name in ("chat", "video", "hanhua", "image")}
        if action == "missing-page":
            del checks["largeFontCompactActions"]["hanhua"]
        if "landing" in checks:
            docks = []
            ready = dict(phase="render", editor=False, landing=False, clip=True, draft=True, play=True, loading=False)
            opening = dict(phase="layout", editor=False, landing=False, clip=False, draft=True, play=False, loading=True)
            video = dict(status="PASS", errors=[], retained=True, missing=True, editorReturn=True,
                         entries={key: dict(samples=[dict(opening), dict(ready)]) for key in ("cold", "history")})
            if action == "flash-editor":
                video["entries"]["cold"]["samples"][0]["editor"] = True
            if action == "final-only":
                video["entries"]["history"]["samples"] = [dict(ready, phase="final")]
            if action == "lost-video-draft":
                video["retained"] = False
            checks["landing"] = {"status": "PASS", "errors": [], "dockStates": docks, "videoEntry": video}
            for direction in ("Top", "Right", "Bottom", "Left"):
                sizes = []
                docks.append(dict(direction=direction, sizes=sizes))
                for size in ("wide", "medium", "narrow"):
                    pages = {}
                    sizes.append(dict(name=size, workspaces=pages))
                    for page, keys in (("chat", ["MessageInput", "SendButton", "chat-lower-body"]),
                                       ("image", ["ImagePrompt", "ImageSubmit"]),
                                       ("video", ["StudioHomePrompt", "BeginVideoStudio"]),
                                       ("hanhua", ["HomeGameKind", "BeginHanhuaStudio"])):
                        hits = [dict(target=k, native=1, ownsFirst=True) for k in keys]
                        pages[page] = {"pointerTargets": {f"{direction.lower()}-{size}-{page}-return": hits}}
                        if page != "hanhua":
                            card = {"chat": "ChatComposerSurface", "video": "StudioHomeCard", "image": "ImageComposerSurface"}[page]
                            hidden = action == "hidden-draft" and page == "chat"
                            pages[page]["draftCommand"] = dict(present=not hidden, IsEnabled=True, name="New")
                            left = action == "wrong-side" and page == "image" and direction == "Top" and size == "medium"
                            if action != "no-draft-position" or page != "video":
                                pages[page]["draftMeasurements"] = [dict(
                                    button=dict(x=100 if left else 708, y=110, w=112, h=36),
                                    card=dict(x=100, y=330, w=720, h=146))]
                            shift = 36 if action == "shift-title" and page == "video" else 0
                            pages[page]["draftAlignment"] = {
                                card: dict(x=0,y=0,w=0,h=0), "ChapterTitle": dict(x=0,y=shift,w=0,h=0)}
                            fallback = action == "menu-only" and page == "image" and direction == "Bottom" and size == "narrow"
                            pages[page]["pointerTargets"][f"{direction.lower()}-{size}-{page}-draft"] = [
                                dict(target="StudioHomeNew" if fallback else "NewSessionButton", native=1,
                                     x=156 if left else 764, y=128, ownsFirst=True)]
            if action == "point-miss":
                hits[0]["ownsFirst"] = False
            if action == "point-missing":
                hits.pop()
            if action == "missing-image-home":
                del pages["image"]
            if action == "legacy-landing":
                del pages["hanhua"]["pointerTargets"]
        if section == "related" or action == "ledger-required":
            assert Path(sys.argv[sys.argv.index("--change-ledger")+1]).is_file()
    if action == "wrong-case":
        evidence.update(case="other", cases={"other": {"tested": True}})
    if parent == "prototype_acceptance":
        import hashlib
        app = Path(sys.argv[sys.argv.index("--exe")+1])
        evidence.update(exe=str(app), sha={p: hashlib.sha256((app.parent / p).read_bytes()).hexdigest()
                                         for p in ("QwenLocalChat.WinUI.dll", "QwenLocalChat.Core.dll")})
        if action == "missing-build":
            del evidence["sha"]
        if action == "wrong-build":
            evidence["sha"]["QwenLocalChat.Core.dll"] = "0"*64
        states = {"video": "cinema.home cinema.video cinema.portrait cinema.square cinema.landscape cinema.video-compact cinema.portrait-compact disabled.home disabled.video",
                  "hanhua": "pine.home pine.cancel pine.hanhua pine.hanhua-compact", "history": "pine.history pine.clip",
                  "home": "folio.chat folio.video folio.hanhua folio.typed folio.imported",
                  "settings": "orbit.settings", "large": "large.video large.video-compact large.hanhua large.hanhua-compact"}
        evidence["observed"] = [k for key, values in states.items() if not section or key == section for k in values.split()]
        if action == "missing-state":
            evidence["observed"].pop()
        evidence["chat"] = dict(typingStayedHome=True, receivedByLoopback=True, committed=True)
        evidence["savedDrafts"] = {
            kind: dict(id=kind, blank=kind+"-blank", **{
                stage: dict(id=kind, visible=controls.split(), new=dict(x=400,w=100), toolbar=dict(x=0,w=500))
                for stage in ("recent", "reopen")})
            for kind,controls in [("chat","SessionPicker ChatDraftHeading ChatDraftBodyText MessageInput"),
                                  ("image","ImageHistory ImageDraftHeading ImageDraftText ImagePrompt"),
                                  ("video","VideoSessionPicker VideoPromptInput")]}
        if action == "draft-still-home":
            evidence["savedDrafts"]["image"]["recent"]["visible"] = ["ImageIntroduction","ImagePrompt"]
        if action == "wrong-draft":
            evidence["savedDrafts"]["chat"]["reopen"]["id"] = "other"
        home = "MessageInput AttachChatFileButton ChatInstructionButton ComposerModelButton ChatInputInfoButton ExpandChatInputButton MoreActionsButton SendButton chat-lower-body"
        targets = {"chat": home, "chat-return": home, "chat-history": "MessageInput SendButton chat-lower-body",
                   "video": "StudioHomePrompt ExpandHomeVideoPrompt ImportFirstFrame StudioHomeMore BeginVideoStudio",
                   "hanhua": "HomeGameKind HomeImageKind StudioHomeMore BeginHanhuaStudio"}
        evidence["pointerTargets"] = {key: [dict(target=t, native=1, ownsFirst=True) for t in keys.split()]
                                      for key, keys in targets.items()}
        evidence["keyboard"] = {"MessageInput": "typed", "StudioHomePrompt": "typed"}
        evidence["folderCancelPreservedKind"] = True
        evidence["modelStart"] = dict(status="PASS", home=dict(history=True),
                                      cancel=dict(recovered=True), exit=dict(recovered=True))
        evidence["chat"].update(waiting=True, changedWhileWaiting=True, completion="本轮完成。", cycle=dict(stable=True, rows=list(range(10))),
                                entry=dict(intermediate=[90, 130, 170]))
        evidence["chat"]["cycle"]["visited"] = list(enumerate(("Video","Hanhua","Video","Chat","Hanhua","Chat")))
        evidence["motion"] = {"True":{"reveal":[[120, .08, .95]]}, "False":{"frames":[[10, 0, 20]]},
                              "hanhua":{"intermediate":[100, 140, 180]}}
        evidence["chat"]["interrupted"] = dict(home=dict(x=100,y=340,w=840,h=145), returned=dict(x=100,y=340,w=840,h=145),
            origin=dict(y=540), middle=dict(y=426), leaveMs=118, pointerTargets=dict(returned=[dict(target=t,native=1,ownsFirst=True)
            for t in ("MessageInput","SendButton","chat-lower-body","StarterModule_organize","BrowseRecentChats")]))
        def capture(page, enabled):
            top = [None,None,554,508,441,404,391,382] + [380]*8 if enabled else [None]*3 + [380]*12
            return dict(page=page,enabled=enabled,control="NewSessionButton",settled=True,
                        positions=[[i*40,y,y+40 if y else None] for i,y in enumerate(top)],
                        intermediate=[80,120,160,200,240] if enabled else [], difference=20,
                        frames=[[40*i,20,0] if y else [40*i,0,20] for i,y in enumerate(top)])
        evidence["returnMotion"] = {
            page: [capture(page,enabled) for enabled in flags]
            for page,flags in (("video",[True,False]),("hanhua",[True])) if not section or section == page}
        if action == "no-return":
            evidence["returnMotion"].clear()
        if action == "wrong-return":
            evidence["returnMotion"]["video"][1]["enabled"] = True
        if action == "return-frozen":
            for point in evidence["returnMotion"]["video"][0]["positions"][2:7]:
                point[1:] = [500,540]
        if action == "return-jump":
            evidence["returnMotion"]["hanhua"][0]["intermediate"] = []
        if action == "stale-completion":
            evidence["chat"]["completion"] = "已回到生成中的会话"
        if action == "missed-tab":
            del evidence["chat"]["cycle"]["visited"][2]
        if action == "interrupted-card":
            evidence["chat"]["interrupted"]["returned"]["y"] += 92
        if action == "missing-shortcuts":
            del evidence["chat"]["interrupted"]["pointerTargets"]["returned"][-2]
        if action == "no-model-wait":
            del evidence["modelStart"]["home"]
        if action == "page-faded":
            evidence["chat"]["cycle"]["stable"] = False
        if action == "only-final-frames":
            del evidence["motion"]["hanhua"]
        if action == "point-miss":
            evidence["pointerTargets"]["chat-history"][0]["ownsFirst"] = False
        if action == "missing-keyboard":
            del evidence["keyboard"]["StudioHomePrompt"]
        if section:
            if section != "model": del evidence["modelStart"]
            if section != "chat": del evidence["chat"]
            if section != "home":
                del evidence["keyboard"], evidence["folderCancelPreservedKind"]
            targets = {"home": ("chat","chat-return","video","hanhua"), "history": ("chat-history",)}
            evidence["pointerTargets"] = {k:v for k,v in evidence["pointerTargets"].items() if k in targets.get(section, ())}
            motion = {"video": ("True","False"), "hanhua": ("hanhua",)}
            evidence["motion"] = {k:v for k,v in evidence["motion"].items() if k in motion.get(section, ())}
    if action == "wrong-section":
        evidence["section"] = "navigation"
    if action == "empty":
        evidence["checks"] = {}
    if action == "skipped":
        evidence["checks"][section] = {"skipped": True}
    if action == "whole":
        evidence["status"] = "PASS"
    if name == "first-start":
        exe = sys.argv[sys.argv.index("--exe")+1]
        evidence["executable"] = exe
        evidence["checks"] = {"launchPath": {"mode": "installed-path", "launchExecutable": exe}}
        if action == "copy":
            evidence["checks"]["launchPath"]["launchExecutable"] = "C:/copy/" + Path(exe).name
    if parent == "offline_preservation":
        import hashlib
        exe = Path(sys.argv[sys.argv.index("--exe") + 1])
        assert section == "history-read" and "--case" in sys.argv
        rows = {"video-history": {"seed": 149}, "video-empty": {}, "video-same-title": {"seed": 791}}
        steps = [dict(key=k, ok=True, detail=dict(rows=rows.copy(), active="video-history", trips=[]))
                 for k in ("read-unlocked", "read-closed", "read-reopened")]
        if action == "lost-sibling": del steps[-1]["detail"]["rows"]["video-same-title"]
        evidence.update(parts=[section], steps=steps, pids=[31, 32], exe=str(exe),
                        core=hashlib.sha256((exe.parent/"QwenLocalChat.Core.dll").read_bytes()).hexdigest(),
                        ui=hashlib.sha256((exe.parent/"QwenLocalChat.WinUI.dll").read_bytes()).hexdigest())
        if action == "no-reopen": steps.pop()
        if action == "wrong-ui": evidence["ui"] = "f" * 64
        if action == "wrong-part": evidence["parts"] = ["selection"]
        if action == "missed-step": steps[1]["ok"] = False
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
        write(self.root.parent / "docs/ui-change-ledger.json", '{"fixture":true}')
        write(self.root.parent.parent / "runtime/workflows/minimax-h3-api.json", '{"workflow":1}')
        ui = self.root.parent / "src/QwenLocalChat.WinUI"
        for file in ["Assets/AppIconMark.png", "Assets/BrandApricot.png", "Assets/BrandCoast.png",
                     "MainWindow.xaml", "Strings/zh-CN/Resources.resw",
                     "Strings/en-US/Resources.resw"]:
            write(ui / file, "fixture")
        for name in [*SCRIPTS.values(), *SPECIALISTS, "starter_editing", "workspace_starters",
                     "workspace_feedback", "workspace_details", "settings_order", "settings_paths", "workspace_modules",
                     "task_windows", "window_ownership"]:
            write(self.probe / (name + ".py"), "import run\n" + PROBE)
        # Use the real motion judge. Never invoke the native capture in this fixture.
        shutil.copyfile(source/"navigation_motion.py", self.probe/"navigation_motion.py")
        write(self.probe / "theme_caption.py", "native_frame = None\nif __name__=='__main__': exec(" + repr(PROBE) + ")\n")
        # Mirror the shared settings helpers, including the import by both detail cases.
        write(self.probe / "workspace_details.py", "import settings_paths, settings_layout\n" + PROBE)
        for name in ("settings_paths", "settings_layout"):
            write(self.probe / (name+".py"), "if __name__=='__main__': exec(" + repr(PROBE) + ")\n")
        write(self.probe / "customization.py", f"import run\nSECTIONS = {tuple(CUSTOM)!r}\n" + PROBE)
        write(self.probe / "prototype_acceptance.py",
              'SECTIONS = ("video","hanhua","history","home","settings","large","chat","model")\n' + PROBE)
        for script, names in {"chat_sources":"mixed combined conflict correction retained",
                              "chat_continuity":"legacy cancel different files earlier queue stream_stop",
                              "chat_reference":"direct edit_quote title missing rich change stop retry expanded",
                              "chat_progress":"long_resume later", "chat_revision":"selection general",
                              "chat_manuscript":"schedule preparation", "product_transfer":"selection manual-duration",
                              "chat_automatic":"plain local_links", "chat_general":"general_normal general_effort",
                              "chat_everyday":"competitors direct_undo"}.items():
            extra = ("from chat_everyday import CASES as A\nCASES.update(A)\n"
                     "from chat_general import CASES as B\nCASES.update(B)\n") if script == "chat_automatic" else ""
            write(self.probe / (script+".py"), f"CASES = {dict.fromkeys(names.split(), True)!r}\n" + extra
                  + ("" if script in ("chat_everyday", "chat_general") else PROBE))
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

    def test_relaunch_and_independent_roots_are_required_for_reconnect(self):
        self.scope("workspace_reconnect")
        self.assertEqual(self.check("-Scoped", actions={"task_windows": "fail"}, ok=False), ["workspace_reconnect"])
        self.assertEqual(self.check("-Scoped", actions={"window_ownership": "fail"}, ok=False), ["workspace_reconnect"])
        self.assertEqual(self.check("-Scoped"), ["workspace_reconnect"])
        self.assertEqual((self.root / "followups").read_text().splitlines(),
                         ["task_windows", "window_ownership"] * 3)

    def test_followup_failure_and_replaced_evidence_stop_the_parent(self):
        self.scope("chat_continuity")
        case = "workspace_feedback.memory"
        self.assertEqual(self.check("-Scoped", actions={case: "fail"}, ok=False), ["chat_continuity"])
        self.assertEqual(self.check("-Scoped"), ["chat_continuity"])
        self.assertEqual((self.root / "followups").read_text().splitlines(), [case, case])
        evidence = next(p for p in self.results.glob("installed-*/chat_continuity/*/receipt.json")
                        if json.loads(p.read_text())["status"] == "PASS")
        evidence.write_text("{}")
        # The runner rejects the stale receipt and has to repeat the owning group.
        self.assertEqual(self.check("-Scoped"), ["chat_continuity"])
        self.assertIn("Invalid follow-up receipt", self.output)
        self.assertEqual((self.root / "followups").read_text().splitlines(), [case] * 3)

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

    def test_section_scope_reuses_only_matching_evidence(self):
        selected = ["customization.navigation", "customization.visual_writing", "settings-layout"]
        self.scope(*reversed(selected))
        self.assertEqual(self.check("-Scoped"), selected)
        report = json.loads(next(self.results.glob("installed-*/scoped.json")).read_text())
        self.assertEqual(report["Status"], "SCOPED_PASS")
        self.assertEqual(list(report["GroupReceipts"]), selected)
        self.assertIn("customization", report["Unverified"])
        self.assertNotIn("settings-layout", report["Unverified"])
        self.assertEqual(report["UnverifiedSections"]["customization"],
                         [key for key in CUSTOM if key not in ("navigation", "visual_writing")] +
                         ["editing", "starters_old", "starters_empty", "starters_reordered", "shortcut_feedback"])
        write(self.probe / "visual_video.py", "# unrelated\n")
        self.assertEqual(self.check("-Scoped"), [])
        write(self.probe / "visual_writing.py", "# corrected\n")
        self.assertEqual(self.check("-Scoped"), ["customization.visual_writing"])
        self.install_copy()
        self.assertEqual(self.check(installed=dict(LocalUpdate=True)), [])
        review = json.loads(next(self.results.glob("installed-*/local-update.json")).read_text())
        self.assertEqual(review["Reused"], selected)
        self.assertEqual(review["UnverifiedSections"], report["UnverifiedSections"])
        self.assertEqual(review["PrivateProbes"], "NOT_RUN")

    def test_window_sections_and_case_selection_reach_the_actual_probe(self):
        names = ["window-layout.restore", "window-layout.landing", "window-layout.related",
                 "hanhua_submission.cancel", "chat_continuity.files", "chat_reference.expanded", "chat_sources.conflict"]
        self.scope(*reversed(names))
        self.assertEqual(self.check("-Scoped"), names)
        self.assertEqual(self.check("-Group", "window-layout.restore"), ["window-layout.restore"])
        self.assertEqual(self.check("-Scoped"), [])
        report = json.loads(next(self.results.glob("installed-*/scoped.json")).read_text())
        self.assertEqual(report["Unverified"], ORDER)
        self.assertEqual(report["UnverifiedSections"]["window-layout"], ["responsive", "modules"])
        self.assertIn("mixed", report["UnverifiedSections"]["chat_sources"])
        write(self.root.parent / "docs/ui-change-ledger.json", '{"fixture":"new-pair"}')
        self.assertEqual(self.check("-Scoped"), ["window-layout.related"])
        self.scope("window-layout", *names[3:])
        self.assertEqual(self.check("-Scoped", actions={"window-layout": "ledger-required"}), ["window-layout"])
        write(self.root.parent / "docs/ui-change-ledger.json", '{"fixture":"expanded-again"}')
        self.assertEqual(self.check("-Scoped"), ["window-layout"])

    def test_incomplete_or_wrong_section_is_never_a_pass(self):
        for name, action in (("customization.visual_homes", "wrong-section"),
                             ("customization.visual_writing", "empty"),
                             ("window-layout.restore", "whole"),
                             ("window-layout.restore", "missing-page"),
                             ("window-layout.landing", "point-missing"),
                             ("window-layout.landing", "legacy-landing"),
                             ("window-layout.landing", "flash-editor"),
                             ("window-layout.landing", "final-only"),
                             ("window-layout.landing", "lost-video-draft"),
                             ("window-layout.landing", "menu-only"),
                             ("window-layout.landing", "shift-title"),
                             ("window-layout.landing", "hidden-draft"),
                             ("window-layout.landing", "wrong-side"),
                             ("window-layout.landing", "no-draft-position"),
                             ("window-layout.landing", "missing-image-home"),
                             ("window-layout.landing", "point-miss"),
                             ("window-layout", "point-miss"),
                             ("chat_sources.mixed", "wrong-case"), ("hanhua_submission.kind", "wrong-case")):
            with self.subTest(name=name, action=action):
                self.assertEqual(self.check("-Group", name, actions={name: action}, ok=False), [name])
        self.assertFalse(list(self.results.glob("installed-*/focused.json")))

    def test_process_receipts_require_actual_handoffs_and_visible_search_hit(self):
        # These receipts used to be accepted because the suite only checked
        # PASS/case presence.  Keep a valid neighbouring control for each
        # process path so the failure is attributable to the missing evidence.
        for name, action in (("chat_continuity.stream_stop", "stream-missing-background"),
                             ("chat_continuity.stream_stop", "stream-wrong-active"),
                             ("hanhua_submission.running_cancel", "running-missing-handoff"),
                             ("hanhua_submission.running_cancel", "running-wrong-order"),
                             ("hanhua_submission", "running-queued-a"),
                             ("product_search", "search-missing-owner"),
                             ("product_search", "search-outside")):
            with self.subTest(name=name, action=action):
                self.assertEqual(self.check("-Group", name, actions={name: action}, ok=False), [name])
                self.assertEqual(self.check("-Group", name), [name])

    def test_skipped_checks_cannot_fill_a_scoped_plan(self):
        name = "customization.visual_homes"
        self.scope(name)
        self.assertEqual(self.check("-Scoped", actions={name: "skipped"}, ok=False), [name])
        self.assertEqual(self.check("-Scoped"), [name])

    def test_archived_free_text_scope_cannot_become_a_frozen_plan(self):
        write(self.record, json.dumps({"Status": "PASS", "Scope": "Focused pre-install checks",
                                        "Reason": "input positions", "FullSuite": False}))
        self.assertEqual(self.check("-Scoped", ok=False), [])
        self.assertIn("new candidate", self.output)
        self.assertFalse((self.results / "candidate-progress.json").exists())

    def test_all_separate_cases_still_leave_the_parent_group_unverified(self):
        names = ["chat_sources." + key for key in ("mixed", "combined", "conflict", "correction", "retained")]
        self.scope(*names)
        self.assertEqual(self.check("-Scoped"), names)
        report = json.loads(next(self.results.glob("installed-*/scoped.json")).read_text())
        self.assertEqual(report["Status"], "SCOPED_PASS")
        self.assertIn("chat_sources", report["Unverified"])
        self.assertEqual(report["UnverifiedSections"]["chat_sources"], [])
        self.assertFalse(report["Continuous"])

    def test_interaction_requires_actual_target_and_operation_evidence(self):
        names = ["window-layout.landing", "prototype_acceptance"]
        self.scope(*names)
        for i, action in enumerate(("point-miss", "missing-keyboard", "no-model-wait", "page-faded", "only-final-frames",
                                    "interrupted-card", "missing-shortcuts", "missed-tab", "stale-completion")):
            self.assertEqual(self.check("-Scoped", actions={names[1]: action}, ok=False), names if i == 0 else names[1:])
        self.assertEqual(self.check("-Scoped"), [names[1]])
        self.install_copy()
        self.assertEqual(self.check(installed=dict(LocalUpdate=True)), [])

    def test_interaction_selection_keeps_only_observed_sections(self):
        prefix = "prototype_acceptance."
        self.assertEqual(self.check("-Group", prefix+"settings"), [prefix+"settings"])
        self.scope(prefix+"home", prefix+"chat")
        self.assertEqual(self.check("-Scoped"), [prefix+"home", prefix+"chat"])
        report = json.loads(next(self.results.glob("installed-*/scoped.json")).read_text())
        self.assertEqual(report["Unverified"], ORDER)
        self.assertEqual(report["UnverifiedSpecialists"], SPECIALISTS)
        self.assertEqual(report["UnverifiedSections"]["prototype_acceptance"],
                         ["video", "hanhua", "history", "settings", "large", "model"])
        self.install_copy()
        self.assertEqual(self.check(installed=dict(LocalUpdate=True)), [])
        self.scope(prefix+"home", prefix+"chat", prefix+"model")
        self.assertEqual(self.check("-Scoped"), [prefix+"model"])
        self.assertEqual(self.check("-Scoped"), [])
        self.scope("prototype_acceptance")
        self.assertEqual(self.check("-Scoped", actions={"prototype_acceptance":"missing-state"}, ok=False),
                         ["prototype_acceptance"])
        self.assertEqual(self.check("-Scoped"), ["prototype_acceptance"])

    def test_interaction_incomplete_or_misattributed_evidence_fails(self):
        for key, fault in (("", "missing-build"), ("","no-return"), ("video","wrong-return"), ("video","return-frozen"), ("hanhua","return-jump"), ("settings","missing-state"), ("large","wrong-build"),
                           ("home","missing-keyboard"), ("history","point-miss"), ("history","draft-still-home"),
                           ("history","wrong-draft"), ("video","missing-state"),
                           ("hanhua","only-final-frames"), ("chat","interrupted-card"), ("model","no-model-wait")):
            name = "prototype_acceptance" + ("."+key if key else "")
            with self.subTest(fault=fault, name=name):
                self.assertEqual(self.check("-Group", name, actions={name:fault}, ok=False), [name])

    def test_selects_existing_run_cases_including_imported_chat_cases(self):
        names = ["chat_progress.later","chat_revision.selection","chat_manuscript.preparation",
                 "chat_automatic.local_links","chat_automatic.general_normal","product_transfer.manual-duration"]
        self.scope(*names)
        self.assertEqual(self.check("-Scoped"), names)
        report = json.loads(next(self.results.glob("installed-*/scoped.json")).read_text())
        self.assertEqual(report["UnverifiedSections"]["chat_automatic"], ["plain","competitors","direct_undo","general_effort"])
        self.assertEqual(self.check("-Group", names[-1], actions={names[-1]:"wrong-case"}, ok=False), [names[-1]])
        self.assertEqual(self.check("-Scoped"), names[-1:])

    def test_independent_settings_and_window_scripts_are_selectable(self):
        names = ["settings-layout."+k for k in ("layout","appearance","feedback","order","paths")]
        names.extend("workspace_reconnect."+k for k in ("move","tasks","ownership"))
        self.scope(*names)
        self.assertEqual(self.check("-Scoped", actions={names[4]:"lost-reopen"}, ok=False), names[:5])
        self.assertEqual(self.check("-Scoped"), names[4:])
        self.assertFalse((self.root/"followups").exists())
        self.assertEqual(self.check("-Scoped"), [])
        with (self.probe / "settings_paths.py").open("a") as file:
            file.write("# changed picker")
        self.assertEqual(self.check("-Scoped"), [names[1], names[2], names[4]])
        self.install_copy()
        self.assertEqual(self.check(installed=dict(LocalUpdate=True)), [])
        self.scope("settings-layout", "workspace_reconnect")
        self.assertEqual(self.check("-Scoped"), ["settings-layout", "workspace_reconnect"])
        self.assertEqual((self.root/"followups").read_text().splitlines(),
                         ["workspace_details","settings_order","settings_paths","task_windows","window_ownership"])

    def test_independent_shortcuts_and_memory_are_retained_in_whole_groups(self):
        original = ["customization.chat_customization", "customization.media_customization", "chat_continuity.files"]
        self.scope(*original)
        self.assertEqual(self.check("-Scoped"), original)
        self.assertFalse((self.root / "followups").exists())
        separate = ["customization."+s for s in ("editing","starters_old","starters_empty","starters_reordered","shortcut_feedback")]
        separate.append("chat_continuity.memory")
        self.scope(*original, *separate)
        self.assertEqual(self.check("-Scoped", actions={separate[-1]:"misplaced"}, ok=False),
                         [separate[0], "customization.starters", *separate[4:]])
        self.assertEqual(self.check("-Scoped"), separate[-1:])
        self.assertEqual(self.check("-Scoped"), [])
        self.install_copy()
        self.assertEqual(self.check(installed=dict(LocalUpdate=True)), [])
        self.scope("customization", "chat_continuity")
        self.assertEqual(self.check("-Scoped"), ["customization", "chat_continuity"])
        self.assertEqual((self.root / "followups").read_text().splitlines(),
                         ["starter_editing","workspace_starters","workspace_feedback.shortcuts","workspace_feedback.memory"])

    def test_starter_batch_preserves_case_evidence_and_focused_retry(self):
        names = ["customization.starters_" + c for c in ("old", "empty", "reordered")]
        batch = "customization.starters"
        self.scope(*names)
        for fault in ("missing-empty", "wrong-owner", "wrong-build"):
            self.assertEqual(self.check("-Scoped", actions={batch:fault}, ok=False), [batch])
        self.assertEqual(self.check("-Scoped"), [batch])
        self.assertEqual(self.check("-Scoped"), [])
        progress = json.loads((self.results / "candidate-progress.json").read_text())
        self.assertEqual(set(progress["Passed"]), set(names))
        self.assertEqual(self.check("-Group", names[1]), [names[1]])
        self.assertEqual(self.check("-Scoped"), [])
        self.install_copy()
        self.assertEqual(self.check(installed=dict(LocalUpdate=True)), [])
        batch_file = self.results / progress["Passed"][names[0]]["Run"] / batch / "receipt.json"
        batch_file.write_text("{}")
        self.assertEqual(self.check(installed=dict(LocalUpdate=True), ok=False), [])
        self.assertEqual(self.check("-Scoped"), [names[0], names[2]])

    def test_scoped_delivery_reports_expansion_and_checks_the_report_before_install_reuse(self):
        # One operation, one overlapping section, one whole group and one specialist.
        # Keep the entered plan distinct from the six required receipts.
        requested = ["shared-return", "prototype_acceptance.chat", "product_search", "task_recovery"]
        required = ["window-layout.landing", "task_recovery", "product_search",
                    "prototype_acceptance.video", "prototype_acceptance.hanhua", "prototype_acceptance.chat"]
        self.scope(*requested)
        self.assertEqual(self.check("-Scoped"), required)
        summary = next(self.results.glob("installed-*/scoped.json"))
        report = json.loads(summary.read_text())
        self.assertEqual(report["Scope"]["Groups"], requested)
        selection = {"Planned": required, "Linked": [],
                     "Counts": {"Groups": 1, "Sections": 4, "Specialists": 1}}
        self.assertEqual(report.get("Selection"), selection)
        self.assertEqual(list(report["GroupReceipts"]), required)
        self.install_copy()
        self.assertEqual(self.check(installed=dict(LocalUpdate=True)), [])
        local = json.loads(next(self.results.glob("installed-*/local-update.json")).read_text())
        self.assertEqual(local["Candidate"]["Selection"], selection)
        self.assertEqual(local["Reused"], required)
        self.assertEqual(local["PrivateProbes"], "NOT_RUN")
        # A valid summary hash cannot excuse a changed breakdown.
        report["Selection"]["Counts"]["Groups"] = 6
        write(summary, json.dumps(report))
        checkpoint = self.results / "candidate-progress.json"
        state = json.loads(checkpoint.read_text())
        state["Completed"]["Sha256"] = sha(summary)
        write(checkpoint, json.dumps(state))
        self.assertEqual(self.check(installed=dict(LocalUpdate=True), ok=False), [])
        self.assertIn("Candidate scope", self.output)

    def test_return_plan_closes_missing_page_before_first_attempt(self):
        names = ["window-layout.landing", "prototype_acceptance.video",
                 "prototype_acceptance.hanhua", "prototype_acceptance.chat"]
        self.scope(names[0], names[1], names[3])
        self.assertEqual(self.check("-Scoped", actions={names[2]:"return-jump"}, ok=False), names[:3])
        self.scope("shared-return")
        self.assertEqual(self.check("-Scoped"), names[2:])
        self.assertEqual(self.check("-Scoped"), [])
        self.scope("prototype_acceptance.video")
        self.assertEqual(self.check("-Scoped", ok=False), [])
        self.assertIn("Cannot narrow", self.output)

    def test_scoped_receipt_is_usable_by_the_upgrade_reader_after_resume(self):
        # The local upgrade reader pins the entered order, even if the legacy
        # plan infers shared-return. One recovered section runs in a later call.
        requested = ["prototype_acceptance.chat", "window-layout.landing", "prototype_acceptance.video"]
        expected = ["window-layout.landing", "prototype_acceptance.video",
                    "prototype_acceptance.hanhua", "prototype_acceptance.chat"]
        self.scope(*requested)
        self.assertEqual(self.check("-Scoped", actions={expected[2]: "return-jump"}, ok=False), expected[:3])
        self.assertEqual(self.check("-Scoped"), expected[2:])
        summary = next(self.results.glob("installed-*/scoped.json"))
        report = json.loads(summary.read_text())
        self.assertIs(report.get("FullSuite"), False)
        self.assertEqual(report.get("Groups"), requested)
        self.assertEqual(report["Selection"]["Linked"], ["shared-return"])
        self.assertEqual(report["Selection"]["Planned"], expected)
        self.assertEqual(report["Reused"], expected[:2])
        self.assertEqual(report["Executed"], expected[2:])
        self.install_copy()
        self.assertEqual(self.check(installed=dict(LocalUpdate=True)), [])
        # Reject an adapter which rewrote the requested plan to match the receipts.
        report["Groups"] = expected
        write(summary, json.dumps(report))
        checkpoint = self.results / "candidate-progress.json"
        state = json.loads(checkpoint.read_text())
        state["Completed"]["Sha256"] = sha(summary)
        write(checkpoint, json.dumps(state))
        self.assertEqual(self.check(installed=dict(LocalUpdate=True), ok=False), [])
        self.assertIn("Candidate scope", self.output)

    def test_shortcut_save_defaults_and_original_plan_do_not_skip_hidden_checks(self):
        self.scope("customization.visual_shortcuts", "product_starters")
        expected = ["customization.visual_shortcuts", "customization.editing", "customization.starters",
                    "customization.shortcut_feedback", "product_starters"]
        self.assertEqual(self.check("-Scoped", actions={expected[-2]:"misplaced"}, ok=False),expected[:-1])
        self.scope("shortcut-save", "customization.editing")
        self.assertEqual(self.check("-Scoped"),expected[-2:])
        report = json.loads(next(self.results.glob("installed-*/scoped.json")).read_text())
        self.assertEqual(report["Scope"]["Groups"], ["shortcut-save","customization.editing"])
        self.assertEqual(len(report["GroupReceipts"]),7)
        self.assertNotIn("starters_empty",report["UnverifiedSections"]["customization"])
        self.install_copy()
        self.assertEqual(self.check(installed=dict(LocalUpdate=True)), [])

    def test_business_operations_preserve_whole_groups_and_simple_independent_cases(self):
        import installed_release_suite as suite
        def plan(*names):
            self.scope(*names, reason="Quoted old shared-return and shortcut-save checks do not apply")
            return suite.candidate_scope(json.loads(self.record.read_text()), dict(
                Scoped=True, Staged=True, Group=None, Continuous=False, PreflightOnly=False, FirstChatModel=None))[1]
        self.assertEqual(plan("history-edit"), ["edit_regeneration", "chat_continuity.files",
                         "chat_continuity.earlier", "chat_reference.change"])
        self.assertEqual(plan("window-ownership"), ["window-layout.restore","close-prompt","workspace_reconnect"])
        self.assertEqual(plan("history-edit", "chat_reference","chat_continuity"),
                         ["edit_regeneration","chat_continuity","chat_reference"])
        self.assertEqual(plan("window-ownership","window-layout"),
                         ["window-layout","close-prompt","workspace_reconnect"])
        for name in ("prototype_acceptance.video", "window-layout.landing", "customization.visual_shortcuts",
                     "chat_continuity.memory","workspace_reconnect.ownership","customization.starters_empty"):
            self.assertEqual(plan(name),[name])
        self.assertEqual(plan("prototype_acceptance.video","prototype_acceptance.hanhua"),
                         ["prototype_acceptance.video","prototype_acceptance.hanhua"])
        self.assertEqual(plan("shared-return", "prototype_acceptance", "window-layout"),
                         ["window-layout","prototype_acceptance"])

    def test_first_plan_uses_source_even_if_all_related_names_were_omitted(self):
        old = self.root / "previous.zip"
        src = self.root.parent / "src"
        samples = {
            "WinUI/MainPage.Welcome.cs": "    private void SceneLayoutUpdated(object s)\n    {\n        Move(card);\n    }\n",
            "WinUI/StarterController.cs": "Save();",
            "WinUI/Program.cs": "    private static void HandleInstanceStartup()\n    {\n        Restore();\n    }\n",
            "Core/ConversationSession.cs": "public string QuestionDraft { get; set; }",
            "Core/MemoryWriteQueue.cs": "Write();",
            **PRESERVATION_SOURCES,
        }
        with zipfile.ZipFile(old,"w") as z:
            for part,text in samples.items():
                path = "src/QwenLocalChat." + part
                z.writestr("local-chat/" + path, text)
                write(src.parent/path, text)
        self.scope("window-layout.landing","prototype_acceptance.video","prototype_acceptance.hanhua")
        record = json.loads(self.record.read_text())
        record["Baseline"] = {"Archive":str(old), "Sha256":sha(old)}
        write(self.record,json.dumps(record))
        window = src / "QwenLocalChat.WinUI/MainPage.Welcome.cs"
        # Same file, local title only. Neither prose nor page count should add chat.
        write(window, window.read_text()+"    private void Title() { Rename(); }\n")
        self.assertEqual(self.check("-Scoped"), record["Scope"]["Groups"])
        write(window, window.read_text().replace("Move(card)", "Slide(card)"))
        # A genuinely fresh plan, with no task-page names at all.
        self.results = self.root / "fresh"
        self.results.mkdir()
        self.record = self.results / "candidate.json"
        record["Scope"]["Groups"] = ["settings-layout.order"]
        write(self.record,json.dumps(record))
        expected = ["window-layout.landing","settings-layout.order","prototype_acceptance.video",
                    "prototype_acceptance.hanhua","prototype_acceptance.chat"]
        self.assertEqual(self.check("-Scoped"),expected)
        summary = json.loads(next(self.results.glob("installed-*/scoped.json")).read_text())
        self.assertEqual(summary.get("Selection"), {
            "Planned": expected, "Linked": ["shared-return"],
            "Counts": {"Groups": 0, "Sections": 5, "Specialists": 0}})
        self.install_copy()
        self.assertEqual(self.check(installed=dict(LocalUpdate=True)),[])
        record["Baseline"]["Sha256"] = "a"*64
        write(self.record,json.dumps(record))
        self.assertEqual(self.check("-Scoped",ok=False),[])
        self.assertIn("baseline",self.output.lower())

    def test_operation_links_cannot_disappear_and_old_mixed_plans_stay_complete(self):
        import installed_release_suite as suite
        def plan(*names):
            self.scope(*names)
            return suite.candidate_scope(json.loads(self.record.read_text()),dict(
                Scoped=True, Staged=True, Group=None, Continuous=False, PreflightOnly=False, FirstChatModel=None))[1]
        with patch.dict(suite.OPERATIONS,{"history-edit": ("edit_regeneration","chat_reference.retired")}):
            with self.assertRaises(ValueError):
                plan("history-edit")
        self.assertIn("chat_continuity.earlier",plan("edit_regeneration","chat_continuity.files","chat_reference.change"))
        self.assertIn("window-layout.restore",plan("workspace_reconnect.tasks","workspace_reconnect.ownership","close-prompt"))

    def test_parent_upgrade_keeps_cross_group_requirements_and_all_libraries(self):
        import installed_release_suite as suite
        def plan(*names):
            self.scope(*names)
            return suite.candidate_scope(json.loads(self.record.read_text()),dict(
                Scoped=True, Staged=True, Group=None, Continuous=False, PreflightOnly=False, FirstChatModel=None))[1]
        with self.subTest("history"):
            self.assertIn("chat_reference.change",plan("edit_regeneration","chat_continuity"))
        with self.subTest("ownership"):
            self.assertIn("window-layout.restore",plan("workspace_reconnect","close-prompt"))
        with self.subTest("all cases"):
            self.scope("customization")
            self.assertEqual(self.check("-Scoped",actions={"workspace_starters":"missing-empty"},ok=False),["customization"])
            self.assertEqual(self.check("-Scoped"),["customization"])

    def test_independent_sources_cover_redirect_and_history_branch_but_not_a_title(self):
        import installed_release_suite as suite
        prev = self.root / "before.zip"
        src = self.root.parent / "src"
        members = {
            "WinUI/MainPage.Welcome.cs": "    private void ArrangeWelcome() { Align(); }",
            "WinUI/StarterController.cs": "Save();",
            "WinUI/Program.cs": "    private bool RedirectActivationAndWait() { return true; }",
            "Core/ConversationSession.cs": "    public void KeepPreviousBranch() { Copy(); }",
            "Core/MemoryWriteQueue.cs": "Write();",
            **PRESERVATION_SOURCES,
        }
        with zipfile.ZipFile(prev, "w") as z:
            for suffix, text in members.items():
                path = "src/QwenLocalChat." + suffix
                z.writestr("local-chat/" + path, text)
                write(src.parent/path, text)
        with patch.object(suite, "TESTS", self.root):
            baseline = {"Archive": str(prev), "Sha256": sha(prev)}
            transfer = src / "QwenLocalChat.WinUI/VideoGenerationPanel.Transfer.cs"
            original = transfer.read_text()
            write(transfer, original.replace("Save();", "// Commit the pending edit.\n        Save();"))
            self.assertEqual(suite.source_operations(baseline, set()), set())
            write(transfer, original + "\n    internal void CreateFirstFrameDraft() { frame = source; }")
            self.assertIn("draft-transfer", suite.source_operations(baseline, set()))
            write(transfer, original)
            # A line in a C# multiline string can be payload even if it looks like a comment.
            starter = src / "QwenLocalChat.WinUI/StarterController.cs"
            payload = 'var text = """\n// example\n""";'
            with zipfile.ZipFile(self.root / "literal.zip", "w") as archive:
                for suffix, text in members.items():
                    archive.writestr("local-chat/src/QwenLocalChat." + suffix,
                                     payload if suffix == "WinUI/StarterController.cs" else text)
            literal = self.root / "literal.zip"
            write(starter, payload.replace("example", "other"))
            self.assertEqual(suite.source_operations({"Archive": str(literal), "Sha256": sha(literal)}, set()),
                             {"shortcut-save"})
            write(starter, members["WinUI/StarterController.cs"])
            for part, expected in zip(members, [set(), {"shortcut-save"}, {"window-ownership"},
                                               {"history-edit"}, {"chat_continuity.memory"}, {"video-history"},
                                               {"draft-transfer"}, {"draft-transfer"}, {"video-history"},
                                               {"draft-transfer"}, {"draft-transfer"}, {"draft-transfer"},
                                               {"video-history"}, {"offline_preservation.legacy-history"},
                                               {"draft-transfer"}, {"draft-transfer"},
                                               {"offline_preservation.history-identity"},
                                               {"offline_preservation.history-glossary"},
                                               {"offline_preservation.history-glossary"}, {"window-layout.landing"},
                                               {"prototype_acceptance.history"}, {"prototype_acceptance.history"}], strict=True):
                with self.subTest(part=part):
                    file = src / ("QwenLocalChat." + part)
                    write(file, members[part].replace("true;", "false;").replace("();", "(changed);"))
                    try:
                        self.assertEqual(suite.source_operations(baseline,set()), expected)
                    finally:
                        write(file, members[part])

    def test_motion_receipt_does_not_import_dpi_changing_probe_in_runner(self):
        write(self.probe/"run.py", "import sys\nif sys.argv[0].endswith('installed_release_suite.py'): raise RuntimeError('DPI changed')\n")
        self.scope("prototype_acceptance.video")
        self.assertEqual(self.check("-Scoped"), ["prototype_acceptance.video"])
        self.install_copy()
        self.assertEqual(self.check(installed=dict(LocalUpdate=True)), [])

    def test_landing_does_not_run_module_edits_but_whole_group_still_does(self):
        self.scope("window-layout.landing")
        self.assertEqual(self.check("-Scoped"), ["window-layout.landing"])
        self.assertFalse((self.root/"followups").exists())
        self.scope("window-layout.landing","window-layout.modules")
        name = "window-layout.modules"
        self.assertEqual(self.check("-Scoped", actions={name:"foreground"}, ok=False), [name])
        self.assertEqual(self.check("-Scoped"), [name])
        self.install_copy()
        self.assertEqual(self.check(installed=dict(LocalUpdate=True)), [])
        self.scope("window-layout")
        self.assertEqual(self.check("-Scoped"), ["window-layout"])
        self.assertEqual((self.root/"followups").read_text().splitlines(),["workspace_modules"])

    def test_real_section_dependencies_follow_the_selected_checks(self):
        import installed_release_suite as suite
        _, interactions = suite.probe_inputs(["prototype_acceptance."+part for part in
            ("settings","chat","model","home","video","hanhua","history","large")])
        for dep, users in (("model_start_feedback.py", ["chat", "model"]),
                           ("navigation_motion.py", ["chat", "video", "hanhua"])):
            self.assertEqual([key.split(".")[1] for key, paths in interactions.items()
                              if suite.PROBE/dep in paths], users)
        names = ["window-layout.responsive", "window-layout.restore", "window-layout.landing",
                 "window-layout.related", "customization.visual_homes", "customization.navigation",
                 "prototype_acceptance", "first_question"]
        _, files = suite.probe_inputs(names)
        for file, users in (("landing_continuity.py", [names[2], names[6]]),
                            ("related_controls.py", [names[3]]), ("ui-change-ledger.json", [names[3]]),
                            ("visual_homes.py", [names[4]]), ("visual_video.py", [])):
            self.assertEqual([key for key, paths in files.items() if file in {p.name for p in paths}], users)

    def test_sections_can_expand_to_the_whole_group_without_hiding_a_failure(self):
        name = "window-layout.landing"
        for invalid in (("window-layout", name), ("window-layout.typo",), (name, name)):
            self.scope(*invalid)
            self.assertEqual(self.check("-Scoped", ok=False), [])
        self.scope("customization.visual_homes", name)
        self.assertEqual(self.check("-Scoped", actions={name: "point-miss"}, ok=False),
                         ["customization.visual_homes", name])
        self.scope("customization.visual_homes", "window-layout.responsive")
        self.assertEqual(self.check("-Scoped", ok=False), [])
        self.scope("customization.visual_homes", "window-layout")
        self.assertEqual(self.check("-Scoped"), ["window-layout"])
        self.scope("customization.visual_homes", name)
        self.assertEqual(self.check("-Scoped", ok=False), [])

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

    def test_offline_history_requires_reopen_and_the_right_client(self):
        # A sealed summary must not carry a green status from just the first window.
        name = "offline_preservation.history-read"
        self.scope(name)
        for problem in ("no-reopen", "wrong-ui", "wrong-part", "missed-step", "lost-sibling"):
            with self.subTest(problem=problem):
                self.assertEqual(self.check("-Scoped", actions={name: problem}, ok=False), [name])
        self.assertEqual(self.check("-Scoped"), [name])
        self.assertEqual(self.check("-Scoped"), [])
        self.install_copy()
        self.assertEqual(self.check(installed=dict(LocalUpdate=True)), [])
        review = json.loads(next(self.results.glob("installed-*/local-update.json")).read_text())
        self.assertEqual(review["Reused"], [name])
        self.assertIn("history-transfer", review["UnverifiedSections"]["offline_preservation"])
        # An input file read by the draft fixture must invalidate this receipt.
        write(self.root.parent / "src/QwenLocalChat.WinUI/Assets/BrandCoast.png", "new sibling")
        self.assertEqual(self.check("-Scoped"), [name])

    def test_history_receipt_must_preserve_originals_and_the_retry_link(self):
        import copy
        import installed_release_suite as suite

        base = {"video-history": {"seed": 149}, "video-empty": {}, "video-same-title": {"seed": 791}}
        pointer = dict(sessionId="A", row=1, turnId="A", excerpt="五秒")
        source = dict(area="Chat", session="A", text="五秒", passage=dict(pointer))
        for part, seconds, automatic, count in (("history-transfer", 5, True, 2), ("selection", 8, False, 3)):
            name = "offline_preservation." + part
            draft = dict(durationSeconds=seconds, automaticDuration=automatic, draftPrompt="五秒",
                         draftChatSource=pointer)
            sent = dict(active="fresh", rows=dict(base, fresh=draft),
                        trips=[dict(destination="Video", targetSession="fresh", source=source)])
            before = dict(active="video-history", rows=base, trips=[])
            steps = [dict(key=k, ok=True, detail=copy.deepcopy(sent if i >= count else before))
                     for i, k in enumerate(suite.PRESERVATION_STEPS[part].split())]
            data = dict(status="PASS", exe="client", ui="ui", core="core", parts=[part],
                        pids=list(range(10, 10 + count)), steps=steps)
            suite.check_coverage(name, data)
            for error in ("swapped", "stale", "seconds", "link", "reopen", "first-frame", "passage"):
                broken = copy.deepcopy(data)
                last = broken["steps"][-1]["detail"]
                if error == "swapped":
                    last["rows"]["video-same-title"]["seed"] = 149
                elif error == "stale":
                    broken["steps"][1]["detail"]["trips"] = sent["trips"]
                elif error == "seconds":
                    last["rows"]["fresh"]["durationSeconds"] = 8 if automatic else 5
                elif error == "link":
                    last["trips"][0]["targetSession"] = "video-history"
                elif error == "first-frame":
                    last["rows"]["fresh"]["firstFramePath"] = "second/same.png"
                elif error == "passage":
                    for step in broken["steps"][count:]:
                        step["detail"]["trips"][0]["source"]["passage"]["sessionId"] = "B"
                else:
                    broken["pids"].pop()
                with self.subTest(part=part, error=error), self.assertRaises(ValueError):
                    suite.check_coverage(name, broken)

    def test_video_controls_need_real_switches_and_return_with_the_draft(self):
        import copy
        import installed_release_suite as suite

        checks = dict(status="PASS", reopened=True, invalidRejected=True, saveRollbackAndReplacedPrevious="pass",
                      compactClip={name: dict(selected="new", kept=True, preview=height, direct=height > 200)
                                   for name, height in (("afterRelocation", 243), ("short", 148),
                                                        ("narrow", 140), ("restored", 242))})
        changes = dict(status="PASS", reopened=True, sameNames=True, draftRestored=True, switchedTwice=True,
                       shortEditor=[dict(version=k, menu=True, draftKept=True) for k in ("a", "b")])
        for name, data in (("video_relocation", checks), ("video_versions", changes)):
            suite.check_coverage(name, data)
            with self.assertRaises(ValueError):
                suite.check_coverage(name, {"status": "PASS", "reopened": True})
        for slot, field, value in (("afterRelocation", "preview", 106), ("narrow", "kept", False),
                                   ("short", "selected", "old"), ("restored", "direct", False)):
            broken = copy.deepcopy(checks)
            broken["compactClip"][slot][field] = value
            with self.subTest(slot=slot), self.assertRaises(ValueError):
                suite.check_coverage("video_relocation", broken)
        for index, field, value in ((0, "version", "b"), (1, "draftKept", False), (1, "menu", False)):
            broken = copy.deepcopy(changes)
            broken["shortEditor"][index][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                suite.check_coverage("video_versions", broken)

    def test_identity_warning_requires_a_real_warning_and_intact_originals(self):
        import copy
        import installed_release_suite as suite
        part = "history-identity"
        name = "offline_preservation." + part
        old = {"video-history": "灯塔", "video-empty": "", "video-same-title": "岸灯"}
        new = dict(old, recovered="临时改稿")
        assets = dict(selected="b", last=dict(path="b/same.mp4", sha="c"*64), seeds=[149, 791],
                      takes=[dict(id=k, seed=seed, path=k+"/same.mp4", sha="c"*64)
                             for k, seed in (("a",37), ("b",81))],
                      references=[dict(path=f"ref-{i}/same.png",sha=s*64) for i,s in ((1,"a"),(2,"b"))])
        data = dict(parts=[part], exe="app", ui="gui", core="core", pids=[101, 102], steps=[
            dict(key="identity-open", ok=True, detail=dict(
                notice="视频会话编号异常，原记录已保留。新稿尚未保存，请修复 video-sessions.json。",
                original="a" * 64, drafts=old, assets=assets)),
            dict(key="identity-veto", ok=True, detail=dict(
                notice="视频草稿未保存，编号异常，请取消后修复。", original="a" * 64, draft="临时改稿")),
            dict(key="identity-reopened", ok=True, detail=dict(active="recovered", drafts=new, assets=assets, savedAssets=assets,
                                                              shown="临时改稿", stale=False))])
        suite.check_preservation(name, part, data)
        for index, field, value in [(0, "notice", ""), (1, "original", "b" * 64),
                                    (0, "assets", None), (2, "savedAssets", dict(assets, selected="a")),
                                    (2, "assets", dict(assets, references=assets["references"][::-1])),
                                    (2, "assets", dict(assets, takes=assets["takes"][:1])),
                                    (1, "notice", "可以退出"), (2, "active", "video-history"),
                                    (2, "drafts", dict(new, **{"video-history": "改了原稿"})),
                                    (2, "drafts", dict(new, again="临时改稿")), (2, "stale", True)]:
            wrong = copy.deepcopy(data)
            wrong["steps"][index]["detail"][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                suite.check_preservation(name, part, wrong)
        data["steps"][2]["detail"]["drafts"] = dict(reversed(list(new.items())))
        suite.check_preservation(name, part, data)
        for field, value in (("selected","a"), ("takes",[]), ("references",[]), ("seeds",[149,149]),
                             ("last",dict(path="a/same.mp4",sha="c"*64))):
            broken = copy.deepcopy(data)
            # The evidence agrees at all three steps, but the fixture itself is incomplete.
            broken["steps"][0]["detail"]["assets"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                suite.check_preservation(name, part, broken)

    def test_glossary_recovery_needs_a_real_glossary_after_reopening(self):
        import copy
        import installed_release_suite as suite
        part = "history-glossary"
        name = "offline_preservation." + part
        old = {"hanhua-history": "王 = 国王", "hanhua-same-title": "剣 = 圣剑"}
        assets = {"hanhua-history": dict(path="ref-1/same.png",sha="a"*64),
                  "hanhua-same-title": dict(path="ref-2/same.png",sha="b"*64)}
        draft = "lighthouse = 灯塔"
        notice = "汉化会话编号异常，原记录已保留。新稿尚未保存，请修复 hanhua-sessions.json。"
        data = dict(parts=[part], exe="exe", ui="gui", core="core", pids=[111, 222], steps=[
            dict(key="glossary-open", ok=True, detail=dict(notice=notice, editor=notice,
                                                          original="f" * 64, drafts=old, assets=assets)),
            dict(key="glossary-veto", ok=True, detail=dict(
                notice="编号异常，未保存，请修复后退出或取消。", original="f" * 64, draft=draft)),
            dict(key="glossary-reopened", ok=True, detail=dict(active="new", drafts=dict(old, new=draft),
                                                              shown=draft, stale=False, source="", assets=assets, savedAssets=assets))])
        suite.check_preservation(name, part, data)
        for i, field, value in ((0, "editor", ""), (0, "drafts", {}), (1, "original", "b" * 64),
                                (2, "assets", {}), (2, "savedAssets", {**assets,"hanhua-same-title":assets["hanhua-history"]}),
                                (2, "shown", ""), (2, "active", "hanhua-history"),
                                (2, "source", "picked.png"), (2, "stale", True)):
            broken = copy.deepcopy(data)
            broken["steps"][i]["detail"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                suite.check_preservation(name, part, broken)

    def test_history_and_transfer_plan_preserves_both_individual_and_combined_cases(self):
        import installed_release_suite as suite
        self.scope("video-history", "draft-transfer")
        request = dict(Scoped=True, Staged=True, Group=None, Continuous=False, PreflightOnly=False,
                       FirstChatModel=None)
        plan = suite.candidate_scope(json.loads(self.record.read_text()), request)[1]
        expected = {"transfer", "selection", "chat-target", "chat-studio", "draft-exit", "legacy-history",
                    "history-read", "history-transfer", "history-identity"}
        self.assertCountEqual(plan, ["offline_preservation." + part for part in expected])
        self.scope("offline_preservation", "draft-transfer")
        self.assertEqual(suite.candidate_scope(json.loads(self.record.read_text()), request)[1],
                         ["offline_preservation"])
        self.assertEqual(len(suite.GROUPS), 26)
        self.assertNotIn("offline_preservation", suite.GROUPS)

    def test_scoped_specialists_need_no_unrelated_suite_group(self):
        self.scope("product_transfer", "product_starters", reason="Old starter defaults and draft sources")
        self.assertEqual(self.check("-Scoped"), ["product_transfer", "product_starters"])
        report = json.loads(next(self.results.glob("installed-*/scoped.json")).read_text())
        self.assertEqual(report["Unverified"], ORDER)
        self.assertEqual(report["UnverifiedSpecialists"], ["product_search", "prototype_acceptance", "offline_preservation"])
        self.install_copy()
        self.assertEqual(self.check(installed=dict(LocalUpdate=True, Recheck="product_starters")),
                         ["product_starters"])
        review = json.loads(next(self.results.glob("installed-*/local-update.json")).read_text())
        self.assertEqual(review["Reused"], ["product_transfer"])
        self.assertEqual(review["Unverified"], ORDER)
        self.assertEqual(review["UnverifiedSpecialists"], ["product_search", "prototype_acceptance", "offline_preservation"])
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
        self.assertEqual(review["UnverifiedSpecialists"], ["product_transfer", "product_starters", "prototype_acceptance", "offline_preservation"])
        self.assertEqual(review["Reused"], ORDER)
        self.assertEqual(review["Candidate"]["Scope"], report["Scope"])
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
        with (self.probe / "chat_sources.py").open("a") as file:
            file.write("# changed\n")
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
