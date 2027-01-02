"""Private-desktop local setup check. Only a synthetic localhost server, no generation."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import tempfile
import threading
import time

import run
from chat_api import PrivateClient
from operations import wait_for_workspace
from overlay_theme import check_dialog_surface


def until(check, seconds=8):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(.08)
    raise AssertionError("Local check did not reach its expected state")


def check(exe, out, root, record, english, width, size, theme):
    local_alias = "private-local-setup"
    requests = record["requests"] = []
    release = threading.Event()
    slow = threading.Event()
    entered = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            requests.append(dict(path=self.path, method=self.command, hasAuth=bool(self.headers.get("Authorization")),
                                 cookie=bool(self.headers.get("Cookie")), body=bool(self.headers.get("Content-Length"))))
            if self.path == "/health" and slow.is_set():
                entered.set()
                release.wait(6)
            body = dict(status="ok") if self.path == "/health" else dict(data=[dict(id=local_alias)])
            payload = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            try:
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

        def do_POST(self):
            requests.append(dict(method="POST", path=self.path))
            self.send_error(405)

    def seed(directory):
        data = directory / "local-chat/data"
        (data / "ui-language.txt").write_text("en-US" if english else "zh-CN", encoding="utf-8")
        run.put(data / "reading-layout.json", dict(UiFontSize=size, InterfaceMotion=False))
        run.put(data / "appearance.json", dict(PaletteId=theme, ArtworkId="pine",
                CustomColors=dict(Rail="#2F2738", Canvas="#F7F1E6", Accent="#B34279")))
        run.put(data / "settings.json", dict(startup_model="none", startup_page="chat", use_memos=False,
                save_chat_logs=False, hanhua_default_kind="game", hanhua_pack_root=str(root / "pack"),
                hanhua_python_exe=str(root / "sandbox.exe"), hanhua_mit_root=str(root / "mit"),
                selected_text_profile_id="qwen-local", hanhua_fill_profile_id="sakura-galtransl-7b-v3-7"))
        (directory / "generate.py").write_text("raise AssertionError('never run this')", encoding="utf-8")
        (directory / "中文 样例-00002-of-00002.gguf").write_bytes(b"inert")

    section = "Check model environment" if english else "检查模型环境"
    client = PrivateClient(exe, root, False)
    client.extra_env["LOCAL_AI_IMAGE_FIXTURE"] = "1"
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            client.start(seed)
            wait_for_workspace(client)
            client.resize(width, 740)
            client.click("SettingsButton")
            baseline = {p: p.read_bytes() for p in [root / "runtime/model-profiles.json",
                        root / "runtime/video-model-profiles.json", root / "local-chat/data/settings.json"]}

            def page(name):
                key = name + "SettingsSectionItem"
                if "CompactSettingsPagePicker" in client.req("rects")["bounds"]:
                    client.popup_select("CompactSettingsPagePicker", key)
                else:
                    client.click(key)
                opener = name + "LocalSetup"
                client.req("scroll-into-view", opener, "center")
                until(lambda: opener in client.req("rects")["bounds"])
                assert client.info(opener)["label"] == section
                assert client.info(("Chat" if name == "Text" else name) + "ApiOpen")["isTabStop"]

            def text(key):
                return client.info("LocalSetup" + key)["text"]

            def ready():
                until(lambda: "LocalSetupGuide" in client.req("interactive-rects")["bounds"])
                assert ("No trial run" if english else "未试用") in text("Summary")
                assert "RAM" in text("Resources")

            def close():
                assert client.req("dialog-choice", "cancel")["result"] == "None"
                until(lambda: not client.req("dialog-surface", "count")["count"])

            page("Text")
            client.click("TextModelPathEditButton")
            client.set_value("ModelPathSetting", "中文 样例-00002-of-00002.gguf")
            client.set_value("ModelAliasSetting", local_alias)
            client.set_value("PortSetting", str(server.server_port))
            client.set_value("ContextSizeSetting", "8192")
            client.set_value("ParallelSlotsSetting", "4")
            client.click("TextLocalSetup")
            ready()
            assert "00001-of-00002" in text("Files") and "00002-of-00002" in text("Files")
            assert "2048 token" in text("Budget")
            assert str(server.server_port) in text("Endpoint") and local_alias in text("Endpoint")
            assert not requests
            record.update(missing=text("Summary"), budget=text("Budget"), localProfileOnly=True)
            client.req("capture-dialog")
            shutil.copyfile(root / "frame.png", out / (theme + "-dialog.png"))
            (root / "中文 样例-00001-of-00002.gguf").write_bytes(b"inert")
            client.click("LocalSetupRefresh")
            ready()
            record["complete"] = text("Summary")
            assert record["complete"] != record["missing"]
            client.click("LocalSetupProbe")
            until(lambda: ("Health OK" if english else "健康检查正常") in text("Response"))
            record["health"] = text("Response")
            assert [r["path"] for r in requests] == ["/health", "/v1/models"]
            client.popup_select("LocalSetupTask", "Use chat in another app" if english else "其他软件接入本机对话")
            ready()
            assert "POST /v1/chat/completions" in text("Guide")
            slow.set()
            client.click("LocalSetupProbe")
            assert entered.wait(2)
            client.select("LocalSetupTask", "Optional memory" if english else "可选长期记忆")
            release.set()
            ready()
            assert "MemOS" in text("Files")
            assert "LocalSetupResponse" not in client.req("interactive-rects")["bounds"]
            record["dismiss"] = check_dialog_surface(client, preview=True)
            client.set_value("ContextSizeSetting", "4096")
            client.click("LocalSetupEstimate")
            ready()
            assert "1024 token" in text("Budget")
            record["changedBudget"] = text("Budget")
            close()
            assert client.req("value", "ModelPathSetting")["value"] == "中文 样例-00002-of-00002.gguf"
            for name, expected in [("Image", "generate.py"), ("Video", "main.py"), ("Hanhua", "one_click_rm.py")]:
                page(name)
                client.click(name + "LocalSetup")
                ready()
                assert expected in text("Files")
                if name == "Hanhua":
                    client.select("LocalSetupTask", "Local image translation" if english else "本机图片汉化")
                    ready()
                    assert "msyh.ttc" in text("Files")
                record[name] = text("Summary")
                close()
            page("Text")
            client.click("TextLocalSetup")
            ready()
            assert "1024 token" in text("Budget") and local_alias in text("Endpoint")
            close()
            assert [r["path"] for r in requests] == ["/health", "/v1/models", "/health"]
            assert all(r["method"] == "GET" and not any(r[k] for k in ("body", "hasAuth", "cookie")) for r in requests)
            assert all(path.read_bytes() == original for path, original in baseline.items())
            record["draftAndFilesPreserved"] = True
        finally:
            release.set()
            try:
                client.stop()
            finally:
                server.shutdown()
                worker.join(3)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    receipt = {"sha": run.sha(args.exe), "status": "FAIL", "cases": []}
    try:
        for lang, width, font, theme in [(False, 1050, 14, "pine"), (True, 540, 22, "orbit"), (False, 540, 22, "custom")]:
            case = dict(english=lang, width=width, font=font, theme=theme)
            receipt["cases"].append(case)
            with tempfile.TemporaryDirectory(dir=args.out) as private:
                check(args.exe.resolve(), args.out, Path(private).resolve(), case, lang, width, font, theme)
        receipt["status"] = "PASS"
    finally:
        run.put(args.out / "receipt.json", receipt)
