"""Probe an unpackaged installed Local AI without borrowing a developer workspace."""
import argparse
import json
import os
from pathlib import Path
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


class InstalledClient:
    def __init__(self, executable, control_root, user_root, desktop):
        self.exe, self.dir, self.user_root = executable, control_root, user_root
        self.dname, self.desk = desktop
        self.process = self.thread = None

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
                if proc.GetWindowThreadProcessId(window)[1] == pid and gui.GetClassName(window) == "WinUIDesktopWin32WindowClass":
                    time.sleep(.8)
                    return
            time.sleep(.1)
        raise TimeoutError("Installed Local AI window did not open")

    def ensure_running(self):
        diagnostic = self.dir / "error.txt"
        if diagnostic.exists(): raise RuntimeError(diagnostic.read_text(encoding="utf-8"))
        if proc.GetExitCodeProcess(self.process) != 259:
            raise RuntimeError(f"Installed Local AI exited with code {proc.GetExitCodeProcess(self.process)}")

    def request(self, action, identifier="", value=None):
        reply, pending = self.dir / "reply.json", self.dir / "request.tmp"
        payload = {"action": action, "id": identifier}
        if value is not None: payload["value"] = value
        put(pending, payload)
        pending.replace(self.dir / "request.json")
        for _ in range(400):
            if reply.exists():
                try:
                    result = json.loads(reply.read_text(encoding="utf-8")); reply.unlink()
                except PermissionError as error:
                    if error.winerror not in (32, 33): raise
                    time.sleep(.035); continue
                if isinstance(result, dict) and "error" in result:
                    raise RuntimeError(f"{action} {identifier}: {result['error']}")
                return result
            self.ensure_running(); time.sleep(.035)
        raise TimeoutError(f"Timed out on {action} {identifier}")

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


def main(executable, output):
    receipt = {"status": "RUNNING", "executable": str(executable), "checks": {}}
    put(output / "receipt.json", receipt)
    application_root = executable.parent
    required = (application_root / "Resources" / "runtime", application_root / "Resources" / "llama" / "llama-server.exe")
    if not all(path.exists() for path in required): raise FileNotFoundError("Installed release lacks required resource payload")
    receipt["checks"]["installedPayload"] = [str(path.relative_to(application_root)) for path in required]
    with tempfile.TemporaryDirectory(prefix="localai-installed-release-") as temporary:
        root = Path(temporary); control_root = root / "control"; user_root = root / "Local AI"; control_root.mkdir()
        name = "LocalAIRelease" + uuid.uuid4().hex[:8]; desktop = svc.CreateDesktop(name, 0, con.MAXIMUM_ALLOWED, None)
        client = InstalledClient(executable, control_root, user_root, (name, desktop))
        try:
            client.start(); wait_for_workspace(client); client.click("SettingsButton")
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
    arguments = parser.parse_args(); arguments.out.mkdir(parents=True, exist_ok=True)
    main(arguments.exe, arguments.out)
