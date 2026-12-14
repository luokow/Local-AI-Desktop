"""Private-desktop acceptance for Local AI's first working frame and draft merge."""
from pathlib import Path
import argparse, json, sys, time, uuid


def load_runner(source):
    sys.path.insert(0, str(source / "tests" / "WorkspaceWindowProbe"))
    import run
    return run


def request(case, action, value=None, timeout=5):
    reply, pending, request_file = case / "startup-reply.json", case / "startup-request.tmp", case / "startup-request.json"
    deadline = time.monotonic() + timeout
    while True:
        reply.unlink(missing_ok=True)
        pending.write_text(json.dumps({"action": action, "value": value}, ensure_ascii=False), encoding="utf-8")
        try:
            pending.replace(request_file)
            break
        except PermissionError:
            if time.monotonic() >= deadline: raise
            time.sleep(.01)
    until = deadline
    while time.monotonic() < until:
        if reply.exists():
            result = json.loads(reply.read_text(encoding="utf-8"))
            if "error" in result: raise RuntimeError(result["error"])
            return result
        time.sleep(.02)
    raise TimeoutError(f"startup hook did not reply to {action}")


def prepare(run, page, palette, conflict=False, empty_active=False):
    def configure(root):
        data = root / "local-chat" / "data"
        run.put(data / "appearance.json", {"PaletteId": palette, "ArtworkId": palette})
        settings = run.get(data / "settings.json")
        settings.update({"startup_model": "none", "startup_page": page})
        run.put(data / "settings.json", settings)
        if conflict:
            huge_history = [{"label": "你", "text": f"启动前历史 {index} " + "旧记录" * 300} for index in range(260)]
            sessions = [{
                "id": "restored-old", "title": "恢复的旧会话", "isDefaultTitle": False,
                "transcript": huge_history, "draftInput": "启动前草稿", "draftAttachmentPaths": []
            }]
            if empty_active:
                # This launch starts editing only after presentation. The old
                # draft may already have been restored by then. Keep it separate.
                sessions.insert(0, {"id": "first-chat", "title": "当前会话", "isDefaultTitle": False,
                                    "transcript": [], "draftInput": "", "draftAttachmentPaths": []})
            run.put(data / "sessions.json", {"version": 1, "activeId": sessions[0]["id"], "sessions": sessions})
    return configure


def start_fast(run, exe, case, hook, page, palette, history=False, conflict=False, preserve=False, inject_text=None, early_input=None, desktop=None):
    client = run.Client(exe, case, False, history=history, desktop=desktop)
    client.extra_env = {"DOTNET_STARTUP_HOOKS": str(hook), "LOCAL_AI_USER_ROOT": str(case), "LOCAL_AI_EXPECTED_STARTUP_PAGE": page,
                        "LOCAL_AI_STARTUP_INJECT_TEXT": inject_text or "", "LOCAL_AI_EARLY_INPUT": early_input or ""}
    environment = client.prepare_fixture(prepare(run, page, palette, conflict, bool(early_input)), preserve_settings=preserve)
    startup = run.proc.STARTUPINFO(); startup.lpDesktop = client.dname
    client.process, client.thread, process_id, _ = run.proc.CreateProcess(str(exe), f'"{exe}"', None, None, False,
        run.con.CREATE_UNICODE_ENVIRONMENT, environment, str(exe.parent), startup)
    until = time.monotonic() + 16
    while time.monotonic() < until:
        client.ensure_running()
        try: windows = client.desk.EnumDesktopWindows()
        except Exception: windows = []
        for window in windows:
            if run.proc.GetWindowThreadProcessId(window)[1] == process_id and run.gui.GetClassName(window) == "WinUIDesktopWin32WindowClass":
                client.hwnd, client.dpi = int(window), run.u.GetDpiForWindow(int(window))
                return client
        time.sleep(.005)
    client.stop()
    raise TimeoutError("test window did not open")


def trace(case, timeout=20):
    path, failure = case / "startup-timing.txt", case / "startup-timing-failure.txt"
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        if path.exists() or failure.exists(): break
        time.sleep(.03)
    if not path.exists(): return {}, [], failure.read_text(encoding="utf-8") if failure.exists() else "trace missing"
    lines, events = path.read_text(encoding="utf-8").splitlines(), {}
    for line in lines:
        stamp, event = line.split(" ", 1); events.setdefault(event.split(" ", 1)[0], float(stamp))
    return events, lines, None


def evaluate(events, page):
    visible, first, ready = events.get("window-presented"), events.get("workspace-first-rendered"), events.get("workspace-ready")
    if "startup-animation-present" in events: return False, "a full-window loading surface was rendered", {}
    if "partial-workspace" in events: return False, "the first chat frame was missing workspace controls", {}
    if "legacy-eager-content" in events: return False, "inactive content was created at chat startup", {}
    if visible is None or first is None or ready is None: return False, "missing visible, first workspace frame, or ready timestamp", {}
    if page == "chat" and "chat-input-focused" not in events: return False, "chat did not focus a writable input", {}
    # The workspace can render before Activate makes its native window visible.
    if ready < first: return False, "the workspace was not operable after its first frame", {}
    ready = max(ready, visible)  # Rendering may finish while the native window is still cloaked.
    return True, "accepted", {"firstRenderRelativeToShowMs": round(first-visible, 1), "visibleToReadyMs": round(ready-visible, 1),
                               "firstFocusedInputMs": events.get("chat-input-focused"),
                               "visibleFocusedInputMs": max(visible, first, events["chat-input-focused"]) if page == "chat" else None,
                               "workspaceReadyMs": ready,
                               "firstWorkspaceToReadyMs": round(ready-first, 1)}


def wait_snapshot(case, predicate, timeout=8):
    until = time.monotonic() + timeout
    latest = None
    while time.monotonic() < until:
        try: latest = request(case, "snapshot", timeout=.5)
        except (TimeoutError, RuntimeError): time.sleep(.02); continue
        if predicate(latest): return latest
        time.sleep(.01)
    raise TimeoutError(f"expected startup state not observed: {latest}")


def draft_conflict(run, exe, output, hook, palette, desktop):
    case = output / ("draft-conflict-" + uuid.uuid4().hex[:8])
    first = start_fast(run, exe, case, hook, "chat", palette, conflict=True, inject_text="启动后新输入", desktop=desktop)
    try:
        events, lines, error = trace(case)
        if error: raise RuntimeError(error)
        merged = request(case, "snapshot")
        before = {"trace": lines}
        injected = {"seen": "input-injected-during-restore" in events}
        request(case, "persist")
    finally:
        first.stop()
    disk = json.loads((case / "local-chat" / "data" / "sessions.json").read_text(encoding="utf-8"))
    old = next((session for session in disk["sessions"] if session["id"] == "restored-old"), None)
    new = next((session for session in disk["sessions"] if session["id"] != "restored-old" and session.get("draftInput") == "启动后新输入"), None)
    active, reopened = restart_and_reopen(run, exe, case, hook, palette, desktop)
    passed = (injected["seen"] and merged.get("input", {}).get("text") == "启动后新输入" and merged.get("input", {}).get("readOnly") is False
        and active.get("input", {}).get("text") == "启动后新输入"
        and old is not None and old.get("draftInput") == "启动前草稿" and len(old.get("transcript", [])) == 260
        and new is not None and reopened.get("input", {}).get("text") == "启动前草稿"
        and any(item.get("id") == "restored-old" and item.get("draft") == "启动前草稿" for item in reopened.get("sessions", []))
        and any(item.get("draft") == "启动后新输入" for item in reopened.get("sessions", [])))
    return {"passed": passed, "before": before, "injected": injected, "merged": merged, "afterRestart": active, "reopened": reopened,
            "oldSession": None if old is None else {"id": old.get("id"), "draft": old.get("draftInput"), "transcriptCount": len(old.get("transcript", []))},
            "newSession": None if new is None else {"id": new.get("id"), "draft": new.get("draftInput")}}


def restart_and_reopen(run, exe, case, hook, palette, desktop):
    # Require a second process to read the first process's persisted data.
    (case / "startup-timing.txt").rename(case / "before-restart.txt")
    second = start_fast(run, exe, case, hook, "chat", palette, preserve=True, desktop=desktop)
    try:
        restarted_events, _, error = trace(case)
        if error or not evaluate(restarted_events, "chat")[0]:
            raise RuntimeError(error or f"restart did not reach chat: {restarted_events}")
        active = request(case, "snapshot")
        reopened = request(case, "activate-session", "restored-old", timeout=12)
        return active, reopened
    finally:
        second.stop()


def early_input(run, exe, output, hook, palette, desktop):
    case = output / ("early-input-" + uuid.uuid4().hex[:8])
    text = "完整首屏首次输入"
    client = start_fast(run, exe, case, hook, "chat", palette, conflict=True, early_input=text, desktop=desktop)
    try:
        events, lines, error = trace(case)
        if error: raise RuntimeError(error)
        snapshot = request(case, "snapshot")
        request(case, "persist")
    finally:
        client.stop()
    disk = json.loads((case / "local-chat" / "data" / "sessions.json").read_text(encoding="utf-8"))
    old = next((session for session in disk["sessions"] if session["id"] == "restored-old"), None)
    new = next((session for session in disk["sessions"] if session["id"] != "restored-old" and session.get("draftInput") == text), None)
    active, reopened = restart_and_reopen(run, exe, case, hook, palette, desktop) if new else ({}, {})
    bounds = [line.split(" bounds=", 1)[1] for line in lines if " bounds=" in line
              and line.split(" ", 2)[1] in ("workspace-first-rendered", "workspace-ready")]
    passed = ("early-input-injected" in events and "early-input-preserved" in events
              and len(bounds) == 2 and bounds[0] == bounds[1]
              and snapshot.get("earlyInputInjected") and snapshot.get("earlyInputPreserved")
              and snapshot.get("startupChromePending") is False
              and snapshot.get("input", {}).get("text") == text and snapshot.get("input", {}).get("focused") is True
              and old is not None and old.get("draftInput") == "启动前草稿" and len(old.get("transcript", [])) == 260
              and new is not None and active.get("input", {}).get("text") == text
              and reopened.get("input", {}).get("text") == "启动前草稿"
              and any(item.get("id") == new["id"] and item.get("draft") == text for item in reopened.get("sessions", [])))
    return {"passed": passed, "text": text, "trace": lines, "snapshot": snapshot,
            "afterRestart": active, "reopened": reopened, "bounds": bounds,
            "oldSession": None if old is None else {"id": old.get("id"), "draft": old.get("draftInput"), "transcriptCount": len(old.get("transcript", []))},
            "newSession": None if new is None else {"id": new.get("id"), "draft": new.get("draftInput")}}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--exe", type=Path, required=True); parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=1); parser.add_argument("--palette", default="folio")
    parser.add_argument("--history", action="store_true"); parser.add_argument("--startup-page", choices=("chat", "video", "hanhua"), default="chat")
    parser.add_argument("--skip-draft-conflict", action="store_true")
    parser.add_argument("--early-input", action="store_true", help="Verify the first edit in the fully drawn workspace and reopen both drafts.")
    args = parser.parse_args(); args.exe, args.output = args.exe.resolve(), args.output.resolve()
    if args.runs < 1 or not args.exe.is_file(): parser.error("--runs must be positive and --exe must exist")
    if args.output.exists() and any(args.output.iterdir()): parser.error("--output must be empty or absent")
    hook = next((Path(__file__).parent / "bin" / "Release").glob("*/FirstFrameAcceptance.dll"), None)
    if hook is None: parser.error("Build tests/StartupWindowProbe first")
    args.output.mkdir(parents=True, exist_ok=True)
    run = load_runner(args.source)
    name = "LocalAIStartup" + uuid.uuid4().hex[:8]
    desktop = name, run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)
    try:
        check_runs(args, run, hook, desktop)
    finally:
        desktop[1].CloseDesktop()


def check_runs(args, run, hook, desktop):
    # Give the whole series one desktop owner, including both draft processes.
    # Each process still gets its own private workspace unless testing a restart.
    runs = []
    for _ in range(args.runs):
        case = args.output / ("case-" + uuid.uuid4().hex[:8]); client = start_fast(run, args.exe, case, hook, args.startup_page, args.palette, args.history, desktop=desktop)
        try:
            events, lines, error = trace(case); passed, reason, timing = evaluate(events, args.startup_page)
            runs.append({"case": case.name, "accepted": passed, "reason": reason, "error": error, "timing": timing, "trace": lines})
        finally: client.stop()
    conflict = draft_conflict(run, args.exe, args.output, hook, args.palette, desktop) if args.startup_page == "chat" and not args.skip_draft_conflict and all(row["accepted"] for row in runs) else None
    early = early_input(run, args.exe, args.output, hook, args.palette, desktop) if args.early_input and args.startup_page == "chat" and all(row["accepted"] for row in runs) else None
    report = {"status": "PASS" if all(row["accepted"] for row in runs) and (conflict is None or conflict["passed"]) and (early is None or early["passed"]) else "FAIL",
              "exe": str(args.exe), "palette": args.palette, "history": args.history, "startupPage": args.startup_page, "runs": runs, "draftConflict": conflict, "earlyInput": early}
    (args.output / "startup-acceptance.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False), flush=True)
    if report["status"] != "PASS": raise SystemExit(1)


if __name__ == "__main__": main()
