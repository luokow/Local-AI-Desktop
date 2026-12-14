"""Time the production settings button on a private desktop.

The hook observes a real UIA invocation and reports the first usable render,
the immediate reopen, and UI-queue gaps before the first click. It never uses
the registered application's data directory or desktop.
"""
from pathlib import Path
import argparse, json, os, sys, tempfile, time, uuid

import psutil

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parent / "WorkspaceWindowProbe"
sys.path.insert(0, str(WORKSPACE))
import run as workspace  # noqa: E402


def parse_report(text):
    if "error " in text:
        raise RuntimeError(text)
    values = {}
    for line in text.splitlines():
        parts = line.split(maxsplit=1)
        if len(parts) == 2:
            values.setdefault(parts[1].split()[0], []).append(float(parts[0]))
    def time_of(name, index=0):
        try:
            return values[name][index]
        except (KeyError, IndexError) as error:
            raise RuntimeError(f"missing {name} in report\n{text}") from error
    pulse = next((line for line in text.splitlines() if "pulse-before-click" in line), "")
    fields = dict(item.split("=", 1) for item in pulse.split() if "=" in item)
    return {
        "shownToInvokeMs": round(time_of("invoke-1") - time_of("window-presented"), 1),
        "dispatchMs": round(time_of("on-ui") - time_of("dispatch"), 1),
        "requestToReadyMs": round(time_of("rendered-1") - time_of("dispatch"), 1),
        "firstHandlerMs": round(time_of("handler-end-1") - time_of("invoke-1"), 1),
        "firstReadyMs": round(time_of("rendered-1") - time_of("invoke-1"), 1),
        "secondHandlerMs": round(time_of("handler-end-2") - time_of("invoke-2"), 1),
        "secondReadyMs": round(time_of("rendered-2") - time_of("invoke-2"), 1),
        "preClickPulseCount": int(fields.get("count", "0")),
        "preClickMaxQueueMs": float(fields.get("maxQueueMs", "0")),
        "preClickMaxGapMs": float(fields.get("maxGapMs", "0")),
    }


def one(exe, hook, output, delay, history, desktop, typing):
    with tempfile.TemporaryDirectory(prefix="localai-settings-startup-") as temporary:
        root = Path(temporary)
        client = workspace.Client(exe, root, False, history=history, desktop=desktop)
        try:
            def configure(folder):
                data = folder / "local-chat/data"
                # A missing profile selection normally triggers an intentional
                # first-run migration. Start with valid selections so a settings
                # write here really is an unexpected side effect of opening.
                runtime = folder / "runtime"
                settings = workspace.get(data / "settings.json")
                settings.update(selected_text_profile_id=workspace.get(runtime / "model-profiles.json")["default_id"],
                                selected_video_profile_id=workspace.get(runtime / "video-model-profiles.json")["default_id"])
                workspace.put(data / "settings.json", settings)
                workspace.put(data / "appearance.json", dict(PaletteId="folio", ArtworkId="folio", IconId="folio"))
                workspace.put(data / "window-placement.json", dict(X=560, Y=209, Width=1440, Height=1110, Dpi=144, IsMaximized=False))
            client.extra_env = {
                "DOTNET_STARTUP_HOOKS": str(hook),
                "LOCAL_AI_USER_ROOT": str(root),
                "SETTINGS_PROBE_DELAY_MS": str(delay),
                "SETTINGS_PROBE_TYPING": "1" if typing else "0",
            }
            environment = client.prepare_fixture(configure)
            def preferences():
                data = root / "local-chat/data"
                return {p.name: (p.read_bytes(), p.stat().st_mtime_ns)
                        for name in ("settings.json", "ui-language.txt", "appearance.json", "reading-layout.json")
                        if (p := data / name).exists()}
            before = preferences()
            info = workspace.proc.STARTUPINFO()
            info.lpDesktop = client.dname
            psutil.cpu_percent()
            client.process, client.thread, _, _ = workspace.proc.CreateProcess(
                str(exe), f'"{exe}"', None, None, False,
                workspace.con.CREATE_UNICODE_ENVIRONMENT, environment, str(exe.parent), info)
            deadline = time.monotonic() + 35
            report = root / "report.txt"
            while time.monotonic() < deadline and not report.exists():
                client.ensure_running()
                time.sleep(.02)
            if not report.exists():
                raise TimeoutError("settings probe did not write report")
            text = report.read_text(encoding="utf-8")
            (output / f"delay-{delay}{'-history' if history else ''}.txt").write_text(text, encoding="utf-8")
            result = parse_report(text)
            after = preferences()
            if before != after:
                changed = [name for name in before.keys() | after.keys() if before.get(name) != after.get(name)]
                raise RuntimeError(f"Unexpected preference write during startup/open/close: {changed}")
            result.update(delayMs=delay, history=history, typing=typing, preferencesUnchanged=True,
                          cpuPercent=psutil.cpu_percent())
            return result
        finally:
            client.stop()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--delays", type=int, nargs="+", default=[0, 250, 1000, 4000])
    parser.add_argument("--history", action="store_true", help="also run each delay with restored conversation history")
    parser.add_argument("--typing", action="store_true", help="edit the focused input before opening and check text and selection")
    options = parser.parse_args()
    if min(options.delays) < (2500 if options.typing else 0):
        parser.error("delays must be nonnegative and at least 2500 ms with --typing")
    exe = options.exe.resolve()
    hook = HERE / "bin/Release/net10.0-windows10.0.26100.0/SettingsStartupProbe.dll"
    if not exe.is_file(): parser.error(f"missing executable: {exe}")
    if not hook.is_file(): parser.error(f"build this probe first: {hook}")
    options.out.mkdir(parents=True, exist_ok=True)
    name = "SettingsStartup" + uuid.uuid4().hex[:8]
    desktop = (name, workspace.svc.CreateDesktop(name, 0, workspace.con.MAXIMUM_ALLOWED, None))
    results = []
    try:
        for delay in options.delays:
            for history in ([False, True] if options.history else [False]):
                result = one(exe, hook, options.out, delay, history, desktop, options.typing)
                results.append(result)
                (options.out / "timings.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
                print(json.dumps(result, ensure_ascii=False), flush=True)
    finally:
        desktop[1].CloseDesktop()


if __name__ == "__main__":
    main()
