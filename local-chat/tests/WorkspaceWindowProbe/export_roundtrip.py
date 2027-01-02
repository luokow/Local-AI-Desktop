"""Export a real conversation through the Windows save picker and reopen its Markdown."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile
import time
import traceback

import run
import explorer_probe
from installed_release import InstalledClient
from operations import wait_for_workspace


USER_TEXT = "请整理交付清单，保留文件名和验收条件。"
REPLY_TEXT = """# 交付清单

- 需求 说明.md
- 验收 记录.txt

请在 **2026-12-07** 前确认。"""


def menu_item(client, opener, item, label):
    client.click(opener)
    if opener == "MoreActionsButton":
        client.expose_chat_menu_item(item)
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        try:
            details = client.req("info", item)
        except RuntimeError:
            time.sleep(.05)
            continue
        assert details["control"] == "MenuFlyoutItem", details
        assert details["enabled"], details
        assert details["label"] == label, details
        return details
    raise AssertionError(f"The {label!r} menu item did not open.")


def export_conversation(client, destination):
    before = explorer_probe.windows(client)
    menu_item(client, "MoreActionsButton", "ExportConversationButton", "导出对话")
    client.click("ExportConversationButton")
    try:
        picker = run.drive_native_folder_picker(client, destination)
        run.wait_value(client, "ChatWorkspaceStatus", f"已保存：{destination}", seconds=15)
        view = explorer_probe.finish(client, before, destination.parent, destination)
    except Exception as exc:
        raise explorer_probe.ExplorerError(f"Export to {destination} failed: {exc}") from exc
    return picker, view


def read_with_windows_text_reader(destination):
    powershell = Path(os.environ["SystemRoot"]) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    quoted_path = str(destination).replace("'", "''")
    result = subprocess.run(
        [str(powershell), "-NoProfile", "-Command",
         f"[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)\nGet-Content -Raw -LiteralPath '{quoted_path}' -Encoding utf8"],
        check=True,
        capture_output=True,
        encoding="utf-8",
    )
    return result.stdout


def check(executable, output):
    output.mkdir(parents=True, exist_ok=True)
    delivery = run.picker_root(output) / "中文 交付目录" / ("第 " + run.uuid.uuid4().hex[:8] + " 次交付")
    delivery.mkdir(parents=True)
    (delivery / "相邻 对话.md").write_text("neighbour", encoding="utf-8")
    conversation_destination = delivery / "完整 对话.md"
    reply_destination = delivery / "最新 回复.md"
    report = {"status": "FAIL", "executable": str(executable)}
    desktop_name = "LocalAIExport" + run.uuid.uuid4().hex[:8]
    desktop = explorer_probe.export_desktop(desktop_name)
    try:
        with tempfile.TemporaryDirectory(prefix="localai-export-roundtrip-", ignore_cleanup_errors=True) as temp:
            root = Path(temp)
            control = root / "control"
            control.mkdir()
            user = root / "Local AI"
            data = user / "local-chat" / "data"
            data.mkdir(parents=True)
            run.put(data / "sessions.json", {
                "version": 1,
                "activeId": "export",
                "sessions": [{
                    "id": "export",
                    "title": "交付验收",
                    "history": [
                        {"role": "user", "content": USER_TEXT},
                        {"role": "assistant", "content": REPLY_TEXT},
                    ],
                    "transcript": [
                        {"label": "你", "text": USER_TEXT},
                        {"label": "Qwen", "text": REPLY_TEXT},
                        {"label": "SYSTEM", "text": "这条系统说明不应导出。"},
                    ],
                }],
            })
            client = InstalledClient(executable, control, user, desktop)
            try:
                client.start()
                wait_for_workspace(client)
                report["conversationPicker"], report["reveal"] = export_conversation(client, conversation_destination)
                assert report["reveal"]["selectable"] >= 2, report["reveal"]
                conversation = conversation_destination.read_text(encoding="utf-8")
                assert conversation_destination.suffix == ".md"
                assert conversation.startswith("# Local AI 对话导出"), conversation
                assert USER_TEXT in conversation and REPLY_TEXT in conversation, conversation
                assert "这条系统说明不应导出。" in conversation, conversation

                menu_item(client, "MoreActionsButton", "SaveLatestReplyButton", "另存最新回复…")
                client.click("SaveLatestReplyButton")
                report["replyPicker"] = run.drive_native_folder_picker(client, reply_destination)
                run.wait_value(client, "ChatWorkspaceStatus", f"已保存：{reply_destination}", seconds=12)
                latest_reply = reply_destination.read_text(encoding="utf-8")
                assert reply_destination.suffix == ".md"
                assert latest_reply == REPLY_TEXT, latest_reply
                assert USER_TEXT not in latest_reply and "这条系统说明不应导出。" not in latest_reply

                report["conversationPath"] = str(conversation_destination)
                report["replyPath"] = str(reply_destination)
                report["conversationBytes"] = conversation_destination.stat().st_size
                report["replyBytes"] = reply_destination.stat().st_size
                assert read_with_windows_text_reader(conversation_destination).rstrip("\r\n") == conversation.rstrip("\r\n")
                assert read_with_windows_text_reader(reply_destination).rstrip("\r\n") == REPLY_TEXT
                report["reopenedWith"] = "Windows PowerShell UTF-8 text reader"
                report["status"] = "PASS"
            finally:
                client.stop()
    except Exception as error:
        report["error"] = str(error)
        report["trace"] = traceback.format_exc()
        raise
    finally:
        run.close_desktop(desktop[1])
        run.put(output / "receipt.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    check(args.exe, args.out)
