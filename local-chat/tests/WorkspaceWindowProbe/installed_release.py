"""Probe an unpackaged installed Local AI without borrowing a developer workspace."""
import argparse
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
import traceback
import uuid

import pywintypes
import win32con as con
import win32event as event
import win32gui as gui
import win32process as proc
import win32service as svc

import run
from operations import wait_for_workspace


def put(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def find_legacy_workspace_ancestor(executable):
    """Return the source workspace an older client would prefer, if any.

    Older builds look only for a ``local-chat`` ancestor beside ``llama``.
    A staged release below this repository therefore used to reach the real
    developer workspace despite LOCAL_AI_USER_ROOT.  Mirror that predicate
    here so the probe can move only that ambiguous input into a disposable
    lookalike before it is ever started.
    """
    for current in (executable.parent, *executable.parents):
        if current.name.lower() == "local-chat" and (current.parent / "llama").is_dir():
            return current
    return None


def prepare_launch_executable(executable, temporary_root):
    """Choose a launch path which cannot make an old build touch the source tree."""
    legacy_workspace = find_legacy_workspace_ancestor(executable)
    if legacy_workspace is None:
        return executable, {
            "mode": "installed-path",
            "sourceExecutable": str(executable),
            "launchExecutable": str(executable),
        }

    fake_project = temporary_root / "fake-project"
    fake_workspace = fake_project / "local-chat"
    staged_application = fake_workspace / "published"
    # Copy the complete release, rather than only its executable: the current
    # app must still prove its real packaged Resources payload works.  The
    # empty siblings intentionally satisfy the legacy discovery heuristic in
    # this temporary tree only.
    shutil.copytree(executable.parent, staged_application)
    (fake_project / "llama").mkdir()
    (fake_workspace / "data").mkdir()
    launch_executable = staged_application / executable.name
    if not launch_executable.is_file():
        raise FileNotFoundError(f"Copied release is missing its executable: {launch_executable}")
    return launch_executable, {
        "mode": "temporary-legacy-workspace-copy",
        "sourceExecutable": str(executable),
        "launchExecutable": str(launch_executable),
        "sourceLegacyWorkspace": str(legacy_workspace),
        "temporaryProject": str(fake_project),
    }


class InstalledClient:
    # Both clients use req() for visible flyout controls. Keep one menu map.
    expand = run.Client.expand
    expose_chat_menu_item = run.Client.expose_chat_menu_item

    def __init__(self, executable, control_root, user_root, desktop):
        self.exe, self.dir, self.user_root = executable, control_root, user_root
        self.dname, self.desk = desktop
        self.process = self.thread = None
        self.hwnd = None

    def start(self):
        environment = dict(os.environ, LOCAL_AI_FRAME_TEST=str(self.dir),
            LOCAL_AI_RELEASE_TEST="1", LOCAL_AI_USER_ROOT=str(self.user_root),
            DOTNET_STARTUP_HOOKS=str(run.HOOK))
        environment.pop("QWEN_LOCAL_CHAT_ROOT", None)
        startup = proc.STARTUPINFO()
        startup.lpDesktop = self.dname
        self.process, self.thread, pid, _ = proc.CreateProcess(
            str(self.exe), f'"{self.exe}"', None, None, False,
            con.CREATE_UNICODE_ENVIRONMENT, environment, str(self.exe.parent), startup)
        for _ in range(160):
            self.ensure_running()
            try: windows = self.desk.EnumDesktopWindows()
            except pywintypes.error: windows = []
            for window in windows:
                # WinUI can create an HWND well before the root is attached.
                if (proc.GetWindowThreadProcessId(window)[1] == pid
                        and gui.GetClassName(window) == "WinUIDesktopWin32WindowClass"
                        and gui.IsWindowVisible(window)):
                    self.hwnd = int(window)
                    time.sleep(.8)
                    return
            time.sleep(.1)
        raise TimeoutError("Installed Local AI window did not open")

    def ensure_running(self):
        diagnostic = self.dir / "error.txt"
        if diagnostic.exists(): raise RuntimeError(diagnostic.read_text(encoding="utf-8"))
        exit_code = proc.GetExitCodeProcess(self.process)
        if exit_code != 259:
            trace = self.dir / "initialization-exceptions.jsonl"
            errors = trace.read_text(encoding="utf-8-sig").splitlines()[-3:] if trace.exists() else []
            raise RuntimeError(f"Installed Local AI exited with code {exit_code}" +
                               ("\n" + "\n".join(errors) if errors else ""))

    def request(self, action, identifier="", value=None):
        reply, pending = self.dir / "reply.json", self.dir / "request.tmp"
        payload = {"action": action, "id": identifier}
        if value is not None: payload["value"] = value
        put(pending, payload)
        pending.replace(self.dir / "request.json")
        result = run.await_reply(reply, self.ensure_running, context=f"{action} {identifier}")
        if isinstance(result, dict) and "error" in result:
            raise RuntimeError(f"{action} {identifier}: {result['error']}")
        return result

    # Reuse the fixture helpers without giving the installed probe a workspace override.
    def req(self, action, identifier="", value=None):
        return self.request(action, identifier, value)

    def click(self, identifier):
        result = self.request("click", identifier); time.sleep(.2); return result

    def stop(self):
        if self.process is None: return
        if proc.GetExitCodeProcess(self.process) == 259:
            proc.TerminateProcess(self.process, 0); event.WaitForSingleObject(self.process, 5000)
        self.thread.Close(); self.process.Close(); self.thread = self.process = None


def powershell_literal(value):
    return "'" + str(value).replace("'", "''") + "'"


def verify_window_icon(icon_script, executable, client):
    if icon_script is None:
        return None
    result_path = client.dir / "window-icon.json"
    error_path = client.dir / "window-icon-error.txt"
    wrapper = client.dir / "verify-window-icon.ps1"
    wrapper.write_text(
        "$ErrorActionPreference = 'Stop'\n"
        "try {\n"
        f"  & {powershell_literal(icon_script)} -Target {powershell_literal(executable)} -WindowHandle {client.hwnd} | "
        f"Set-Content -LiteralPath {powershell_literal(result_path)} -Encoding UTF8\n"
        "} catch {\n"
        f"  $_ | Out-String | Set-Content -LiteralPath {powershell_literal(error_path)} -Encoding UTF8\n"
        "  exit 1\n"
        "}\n",
        encoding="utf-8-sig")  # Windows PowerShell 5 reads scripts without a BOM in the system code page.
    startup = proc.STARTUPINFO()
    startup.lpDesktop = client.dname
    powershell = Path(os.environ["SystemRoot"]) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if not powershell.is_file():
        raise FileNotFoundError(f"Windows PowerShell is unavailable: {powershell}")
    command = f'"{powershell}" -NoProfile -ExecutionPolicy Bypass -File "{wrapper}"'
    process, thread, _, _ = proc.CreateProcess(
        str(powershell), command, None, None, False, con.CREATE_UNICODE_ENVIRONMENT,
        dict(os.environ), str(executable.parent), startup)
    try:
        if event.WaitForSingleObject(process, 30_000) == con.WAIT_TIMEOUT:
            proc.TerminateProcess(process, 1)
            raise TimeoutError("Installed window icon verification timed out")
        exit_code = proc.GetExitCodeProcess(process)
    finally:
        thread.Close()
        process.Close()
    if exit_code:
        message = error_path.read_text(encoding="utf-8-sig") if error_path.exists() else f"exit code {exit_code}"
        raise RuntimeError(f"Installed window icon verification failed: {message.strip()}")
    result = json.loads(result_path.read_text(encoding="utf-8-sig"))
    window = result.get("Window") or {}
    if not window.get("Small") or not window.get("Large"):
        raise AssertionError("Installed window did not expose small and large icons")
    return window


def main(executable, output, icon_script=None):
    receipt = {"status": "RUNNING", "executable": str(executable), "checks": {}}
    put(output / "receipt.json", receipt)
    application_root = executable.parent
    required = (application_root / "Resources" / "runtime", application_root / "Resources" / "llama" / "llama-server.exe")
    if not all(path.exists() for path in required): raise FileNotFoundError("Installed release lacks required resource payload")
    receipt["checks"]["installedPayload"] = [str(path.relative_to(application_root)) for path in required]
    with tempfile.TemporaryDirectory(prefix="localai-installed-release-") as temporary:
        root = Path(temporary); control_root = root / "control"; user_root = root / "Local AI"; control_root.mkdir()
        launch_executable, launch_path = prepare_launch_executable(executable, root)
        receipt["checks"]["launchPath"] = launch_path
        name = "LocalAIRelease" + uuid.uuid4().hex[:8]; desktop = svc.CreateDesktop(name, 0, con.MAXIMUM_ALLOWED, None)
        client = InstalledClient(launch_executable, control_root, user_root, (name, desktop))
        try:
            client.start(); wait_for_workspace(client)
            receipt["checks"]["windowIcon"] = verify_window_icon(icon_script, launch_executable, client)
            client.click("SettingsButton")
            if not client.request("info", "CloseSettingsButton")["enabled"]: raise AssertionError("Fresh installed user could not open settings")
            expected = (user_root / "local-chat" / "data" / "settings.json", user_root / "runtime" / "model-service.json", user_root / "runtime" / "model-profiles.json", user_root / "runtime" / "video-model-profiles.json")
            missing = [str(path.relative_to(user_root)) for path in expected if not path.exists()]
            if missing: raise AssertionError(f"Installed first start did not seed user files: {missing}")
            receipt["checks"]["firstStart"] = {"openedSettings": True, "userRoot": str(user_root), "seeded": [str(path.relative_to(user_root)) for path in expected], "noWorkspaceOverride": True}
        except Exception: receipt["checks"]["firstStart"] = {"failure": traceback.format_exc()}
        finally: client.stop(); desktop.CloseDesktop()
    receipt["status"] = "FAIL" if "failure" in receipt["checks"].get("firstStart", {}) else "PASS"
    put(output / "receipt.json", receipt)
    if receipt["status"] != "PASS": raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path); parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--icon-script", type=Path)
    arguments = parser.parse_args(); arguments.out.mkdir(parents=True, exist_ok=True)
    main(arguments.exe, arguments.out, arguments.icon_script)
