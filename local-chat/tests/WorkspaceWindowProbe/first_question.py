"""Begin with an empty installed user root. Optionally import a real GGUF and finish a first chat."""
import argparse
import os
from pathlib import Path
import socket
import tempfile
import time

import close_prompt
import run
from footer_actions import enter_studio, wait_until
from installed_release import InstalledClient
from operations import wait_for_workspace
from workspace_reconnect import wait_for


def close_test_server(client):
    run.gui.PostMessage(client.hwnd, run.con.WM_CLOSE, 0, 0)
    close_prompt.wait_for_close_prompt(client)
    client.req("click", "CloseStopModelButton")
    if run.event.WaitForSingleObject(client.process, 25000) != 0:
        raise TimeoutError("The test client did not finish closing")


def normalize_newlines(value):
    return value.replace("\r\n", "\n").replace("\r", "\n")


def verify_reopened_reply(client, sessions_file, session_id, answer):
    document = run.get(sessions_file)
    assert document["activeId"] == session_id, "The first conversation did not reopen"
    saved = next(s for s in document["sessions"] if s["id"] == session_id)
    assert saved["history"][-1]["role"] == "assistant" and saved["history"][-1]["content"] == answer
    assert saved["transcript"][-1]["text"] == answer, "The displayed record lost part of the first reply"
    if client.req("contains", answer)["contains"]:
        return "displayed-text"
    if len(answer.splitlines()) == 1:
        raise AssertionError("The first reply is missing from the reopened chat")
    # 'contains' only sees an individual paragraph. A formatted or multiline
    # answer can span several, and reading view intentionally renders Markdown.
    # Verify the complete backing message through the visible edit action.
    wait_until(client, lambda: "ReviseAssistantMessage" in client.req("rects")["bounds"])
    client.click("ReviseAssistantMessage")
    try:
        draft = wait_until(client, lambda: client.req("value", "ChatRevisionDraft")["value"])
        assert normalize_newlines(draft) == normalize_newlines(answer), "The reopened message differs from the first reply"
    finally:
        client.req("dialog-choice", "cancel")
    wait_until(client, lambda: "ChatRevisionDraft" not in client.req("rects")["bounds"])
    return "complete-message-in-editor"


def check(exe, out, model=None, prompt="只回复这两个字：春天。", expected="春天"):
    report = {"status": "FAIL", "emptyUserRoot": True, "checks": []}
    name = "LocalAIFirstQuestion" + run.uuid.uuid4().hex[:8]
    desktop = (name, run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None))
    try:
        with tempfile.TemporaryDirectory(prefix="localai-first-question-", ignore_cleanup_errors=True) as temp:
            root = run.picker_root(temp)
            user = root / "Local AI"
            control = root / "control"
            control.mkdir()
            client = InstalledClient(exe, control, user, desktop)
            started_model = False
            try:
                client.start()
                wait_for_workspace(client)
                wait_for(client, "MessageInput")
                if "ChatWorkspaceStatus" in client.req("rects")["bounds"]:
                    assert "初始化失败" not in client.req("value", "ChatWorkspaceStatus")["value"]
                client.click("VideoModeItem")
                from overlay_theme import enter_video_studio
                enter_video_studio(client)
                wait_for(client, "VideoPromptInput")
                client.req("set", "VideoPromptInput", "第一次打开时的视频草稿")
                client.click("HanhuaModeItem")
                enter_studio(run, client, "hanhua")
                wait_for(client, "HanhuaPickFolderSurface")
                assert client.req("info", "HanhuaPickFolderSurface")["enabled"]
                client.click("VideoModeItem")
                run.wait_value(client, "VideoPromptInput", "第一次打开时的视频草稿")
                client.click("ChatModeItem")
                report["checks"].append("video and game translation remain reachable before configuring a text model")
                client.click("SettingsButton")
                wait_for(client, "TextModelDownloadHelpButton")
                assert client.req("settings-layout")["selectedTab"] == "TextSettingsSectionItem"
                report["checks"].append("opening settings from chat also exposes the first-use download and import path")
                client.click("GeneralSettingsSectionItem")
                client.req("select", "SessionSortModeSetting", "updated")
                client.click("HeaderSaveSettingsButton")
                if client.req("contains", "找不到模型文件")["contains"]:
                    raise AssertionError("Saving a General preference required a text model before first use")
                wait_until(client, lambda: "CloseSettingsButton" not in client.req("rects")["bounds"])
                assert run.get(user / "local-chat/data/settings.json")["session_sort_mode"] == "updated"
                client.stop()
                client.start()
                wait_for_workspace(client)
                wait_for(client, "MessageInput")
                client.click("SettingsButton")
                client.click("GeneralSettingsSectionItem")
                assert client.req("selected", "SessionSortModeSetting")["id"] == "updated"
                client.click("CloseSettingsButton")
                report["checks"].append("General preferences can be saved and reopened without a text model")
                client.req("set", "MessageInput", prompt)
                client.click("SendButton")
                wait_for(client, "TextImportButton")
                wait_for(client, "TextModelDownloadHelpButton")
                client.click("TextImportButton")
                run.drive_native_folder_picker(client)
                client.click("CloseSettingsButton")
                run.wait_value(client, "MessageInput", prompt)
                if "ChatWorkspaceStatus" in client.req("rects")["bounds"]:
                    status = client.req("value", "ChatWorkspaceStatus")["value"]
                    assert "正在打开" not in status and "Opening" not in status, status
                report["checks"].append("missing model opens the text setup action and cancellation preserves the first question")

                if model is not None:
                    if not model.is_file():
                        raise FileNotFoundError(model)
                    downloads = root / "Downloads"
                    downloads.mkdir()
                    (downloads / "another-model.gguf").touch()
                    try:
                        os.link(model, downloads / model.name)
                        selected_file = downloads / model.name
                    except OSError:
                        # A model on another volume can still be selected in place.
                        selected_file = model
                    # The installed default owns a fixed local port. Never send to or stop another server.
                    config = run.get(user / "runtime/model-service.json")
                    with socket.socket() as probe:
                        if probe.connect_ex(("127.0.0.1", config["port"])) == 0:
                            raise RuntimeError("Another application is using the first-run model port")
                    client.click("SendButton")
                    wait_for(client, "TextImportButton")
                    client.click("TextImportButton")
                    run.drive_native_folder_picker(client, selected_file)
                    deadline = time.monotonic() + 15
                    while time.monotonic() < deadline:
                        configured = run.get(user / "runtime/model-service.json")
                        if Path(configured["model_path"]) == selected_file:
                            break
                        time.sleep(.15)
                    else:
                        raise AssertionError("The selected model was not applied")
                    wait_until(client, lambda: "CloseSettingsButton" not in client.req("rects")["bounds"])
                    wait_until(client, lambda: client.req("focused")["id"] == "MessageInput")
                    run.wait_value(client, "MessageInput", prompt)
                    started_model = True
                    client.click("SendButton")
                    sessions_file = user / "local-chat/data/sessions.json"
                    deadline = time.monotonic() + 200
                    while time.monotonic() < deadline:
                        document = run.get(sessions_file)
                        session = next(s for s in document["sessions"] if s["id"] == document["activeId"])
                        history = session.get("history", [])
                        if history and history[-1]["role"] == "assistant" and history[-1]["content"].strip():
                            break
                        status = client.req("value", "ChatWorkspaceStatus")["value"]
                        if "失败" in status and client.req("value", "MessageInput")["value"] == prompt:
                            raise AssertionError(status)
                        time.sleep(.35)
                    else:
                        raise TimeoutError(status)
                    report.update(model=model.name, sameFolderHasAnotherModel=selected_file.parent == downloads,
                                  answer=history[-1]["content"], question=prompt,
                                  matchesRequestedText=history[-1]["content"].strip() == expected)
                    report["checks"].append("selected GGUF in the OS picker and received a real reply with the bundled engine")
                    assert history[-2]["role"] == "user" and prompt in history[-2]["content"]
                    close_test_server(client)
                    started_model = False
                    client.stop()
                    client.start()
                    wait_for_workspace(client)
                    wait_for(client, "MessageInput")
                    report["verifiedAfterRestart"] = verify_reopened_reply(
                        client, sessions_file, session["id"], report["answer"])
                    assert Path(run.get(user / "runtime/model-service.json")["model_path"]) == selected_file
                    report["checks"].append("the first chat and selected model remain available after reopening the app")
                    client.click("SettingsButton")
                    if "TextImportButton" not in client.req("rects")["bounds"]:
                        client.req("expand", "TextModelDetailsExpander")
                    wait_for(client, "TextImportButton")
                    assert "TextModelDownloadHelpButton" not in client.req("rects")["bounds"]
                    report["checks"].append("configured profiles keep file selection available and hide first-use download help")
            finally:
                try:
                    if started_model and client.process and run.proc.GetExitCodeProcess(client.process) == 259:
                        close_test_server(client)
                finally:
                    client.stop()
        report["status"] = "PASS"
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        desktop[1].CloseDesktop()
        out.mkdir(parents=True, exist_ok=True)
        run.put(out / "receipt.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", type=Path)
    args = parser.parse_args()
    check(args.exe, args.out, args.model.resolve() if args.model else None)
