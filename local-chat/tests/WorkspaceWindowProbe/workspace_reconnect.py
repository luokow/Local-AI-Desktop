"""Recover an installed workspace after moving it, using only disposable directories."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile
import time

import run
from installed_release import InstalledClient


def wait_for(client, identifier):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if identifier in client.req("rects")["bounds"]:
            return
        time.sleep(.1)
    raise AssertionError(f"{identifier} did not appear")


def check(exe, out):
    name = "LocalAIReconnect" + run.uuid.uuid4().hex[:8]
    desktop = (name, run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None))
    report = {"status": "FAIL", "checks": []}
    try:
        with tempfile.TemporaryDirectory(prefix="localai-relocate-workspace-", ignore_cleanup_errors=True) as temp:
            root = run.picker_root(temp)
            user = root / "installed-user"
            user.mkdir()
            control = root / "control"
            control.mkdir()
            pointer = user / "workspace.txt"
            previous = root / "old" / "local-chat"
            moved = root / "moved" / "local-chat"
            pointer.write_text(str(previous), encoding="utf-8")
            client = InstalledClient(exe, control, user, desktop)
            try:
                def open_recovery():
                    client.start()
                    wait_for(client, "LocateWorkspaceButton")
                    assert "MessageInput" not in client.req("rects")["bounds"]

                # Use a normal installed bootstrap to get real packaged defaults in a
                # different root, then simulate moving this entire project.
                seed_control = root / "setup-control"
                seed_control.mkdir()
                seed = InstalledClient(exe, seed_control, moved.parent, desktop)
                try:
                    seed.start()
                    wait_for(seed, "MessageInput")
                finally:
                    seed.stop()
                data = moved / "data"
                run.put(data / "sessions.json", {"version": 1, "activeId": "old-chat", "sessions": [
                    {"id": "old-chat", "title": "归档", "draftInput": "搬迁前写好的提问"}
                ]})
                open_recovery()
                client.click("RetryWorkspaceButton")
                run.wait_value(client, "WorkspaceRecoveryFeedback", "仍然无法打开原位置。请检查磁盘是否连接，或选择搬迁后的文件夹。")
                client.click("LocateWorkspaceButton")
                run.drive_native_folder_picker(client)
                client.click("LocateWorkspaceButton")
                run.drive_native_folder_picker(client, root / "control")
                run.wait_value(client, "WorkspaceRecoveryFeedback", "所选位置没有可识别的工作区。请选择搬迁后的项目目录或其中的 local-chat 文件夹。")
                client.click("UseInstalledDataButton")
                client.click("CancelInstalledDataButton")
                assert pointer.read_text(encoding="utf-8") == str(previous)
                report["checks"].append("picker cancellation, wrong directory and cancelled switch preserve the old selection")
                client.click("LocateWorkspaceButton")
                run.drive_native_folder_picker(client, moved.parent)
                run.wait_value(client, "MessageInput", "搬迁前写好的提问", seconds=12)
                assert Path(pointer.read_text(encoding="utf-8-sig").strip()) == moved
                # The connection changed after launch. The old recovery instance must
                # own the new path before a second launch can write to those stores.
                from task_windows import WindowsClient
                import os
                client.launch_environment = dict(os.environ, LOCAL_AI_USER_ROOT=str(user), LOCAL_AI_RELEASE_TEST="1")
                client.launch_environment.pop("QWEN_LOCAL_CHAT_ROOT", None)
                WindowsClient.relaunch(client)
                deadline = time.monotonic()+8
                while len(client.req("windows")["windows"]) != 2:
                    assert time.monotonic() < deadline, "recovered instance did not take ownership"
                    time.sleep(.1)
                report["checks"].append("the moved workspace accepts a second window in its original owning process")
                client.stop()
                client.start()
                run.wait_value(client, "MessageInput", "搬迁前写好的提问", seconds=10)
                report["checks"].append("choosing a moved project restores its original draft immediately and after restart")
                client.stop()

                pointer.write_text(str(previous), encoding="utf-8")
                open_recovery()
                shutil.copytree(moved.parent, previous.parent)
                client.click("RetryWorkspaceButton")
                run.wait_value(client, "MessageInput", "搬迁前写好的提问", seconds=12)
                assert pointer.read_text(encoding="utf-8") == str(previous)
                report["checks"].append("reconnecting the original drive resumes its workspace without replacing the pointer")
                client.stop()

                pointer.write_text(str(root / "unavailable"), encoding="utf-8")
                open_recovery()
                client.click("UseInstalledDataButton")
                client.click("ConfirmInstalledDataButton")
                wait_for(client, "MessageInput")
                assert not pointer.exists() and (user / "local-chat/data/settings.json").exists()
                assert any(p.read_text(encoding="utf-8-sig").strip() == str(root / "unavailable")
                           for p in user.glob("workspace.txt.*.previous"))
                assert json.loads((data / "sessions.json").read_text(encoding="utf-8-sig"))["sessions"][0]["draftInput"] == "搬迁前写好的提问"
                report["checks"].append("switching to installed data preserves the old workspace and its pointer backup")
            finally:
                client.stop()
        report["status"] = "PASS"
    finally:
        desktop[1].CloseDesktop()
        out.mkdir(parents=True, exist_ok=True)
        run.put(out / "receipt.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    check(args.exe, args.out)
