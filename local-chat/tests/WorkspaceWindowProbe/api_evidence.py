"""Isolated WinUI model checks. Pass --exe <staged exe> --out <fresh directory>.
Use only the private probe root, two synthetic keys and the loopback listener.
"""
import argparse
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading

from image_generation import pressed, run, until
from workspace_api_flow import active, arrange, dialog, opened, TARGETS
from footer_actions import MEDIA_FIXTURE


@contextmanager
def samples():
    events, errors = [], []
    keys = {"a": "fixture-only-chat-alpha-6107", "b": "fixture-only-chat-bravo-9207"}
    png = ("iVBORw0KGgoAAAANSUhEUgAAAQAAAAEAAQMAAABmvDolAAAAAXNSR0IArs4c6QAAAARnQU1BAACxjwv8"
           "YQUAAAAGUExURQAAAP///6XZn90AAAAJcEhZcwAADsMAAA7DAcdvqGQAAAAfSURBVGje7cEBDQAAAMKg"
           "909tDjegAAAAAAAAAAC+DSEAAAF/GZynAAAAAElFTkSuQmCC")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def dispatch(self):
            if self.path == "/clip":
                assert self.command == "GET" and "Authorization" not in self.headers
                events.append("download")
                return MEDIA_FIXTURE.read_bytes()
            _, site, kind, tail = self.path.split("/", 3)
            assert self.headers.get_all("Authorization") == ["Bearer " + keys[site]]
            if self.command == "GET" and tail == "models":
                events.append(kind + "-" + site + "-directory")
                return {"data": [{"id": "same", "context_length": 48000,
                                  "input_modalities": ["text", "image"],
                                  "output_modalities": [dict(image="image", video="video").get(kind, "text")]},
                                 {"id": "manual"}]}
            if self.command == "GET" and tail == "tasks/probe-job":
                assert kind == "video" and site == "a"
                events.append("query")
                return {"output": {"task_id": "probe-job", "task_status": "SUCCEEDED", "video_url": base + "/clip"},
                        "usage": {"cost": 0.123, "served_model": "wan3.0-video", "duration": 2.0,
                                  "input_video_duration": 0.0, "output_video_duration": 2.0}}
            assert self.command == "POST" and site == "a"
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            assert all(marker not in raw for marker in (b"private-draft", b"fixture-only-chat", b"river", b"Start now"))
            if tail == "images/edits":
                assert kind == "image" and b"reference-1.png" in raw and b"Add a blue circle." in raw
                events.append("edit")
                return {"data": [{"b64_json": png}]}
            body = json.loads(raw)
            assert body["model"] == "same"
            if kind == "image":
                assert tail == "images/generations" and body["n"] == 1
                assert body["prompt"] == "A blue circle on a white background."
                events.append("image")
                return {"data": [{"b64_json": png}]}
            if kind == "video":
                assert tail == "services/aigc/video-generation/video-synthesis"
                assert body["parameters"]["duration"] == 2 and not body["parameters"]["audio"]
                assert list(body["input"]) == ["prompt"]
                events.append("submitted")
                return {"output": {"task_id": "probe-job"}}
            assert tail == "chat/completions" and len(body["messages"]) == 1
            content = body["messages"][0]["content"]
            if kind == "chat":
                assert content[1]["image_url"]["url"] == "data:image/png;base64," + png
                events.append("chat-picture")
                answer = "black"
            else:
                assert kind == "hanhua" and "translation_options" in body and len(json.loads(content)) == 2
                events.append("translation")
                answer = '["早上好","晚安"]'
            return {"choices": [{"message": {"role": "assistant", "content": answer}, "finish_reason": "stop"}]}

        def do_GET(self):
            try:
                result = self.dispatch()
                code = 200
            except Exception as exc:
                errors.append(type(exc).__name__)
                result, code = {}, 400
            binary = isinstance(result, bytes)
            payload = result if binary else json.dumps(result).encode("ascii")
            self.send_response(code)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Content-Type", "video/mp4" if binary else "application/json")
            self.end_headers()
            self.wfile.write(payload)

        do_POST = do_GET

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        base = "http://127.0.0.1:" + str(server.server_port)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield base, events, errors
        finally:
            server.shutdown()
            thread.join()


def verify(exe, out, lang):
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="api-evidence-") as folder, samples() as (base, events, errors):
        root = Path(folder)
        data = root / "local-chat/data"
        result = dict(events=events, errors=errors, passed=False, language=lang, protected=[])
        expected = []

        def prepare(home, packaged):
            arrange(home, packaged)
            (data / "ui-language.txt").write_text(lang, encoding="utf-8")

        def ids():
            return c.req("interactive-rects")["bounds"]

        def text(name):
            return c.req("value", name)["value"]

        def inspect_details(prefix):
            panel, facts = prefix + "Evidence", prefix + "Facts"
            assert not c.info(panel)["expanded"], "details_should_start_closed"
            scope = text(prefix + "Scope")
            assert ("工作区" if lang == "zh-CN" else "workspace") in scope
            c.expand(panel)
            until(lambda: c.info(panel)["expanded"] and facts in ids())
            assert text(facts).strip()
            c.req("collapse", panel)
            until(lambda: not c.info(panel)["expanded"])
            assert text(prefix + "Scope") == scope
            c.expand(panel)
            until(lambda: c.info(panel)["expanded"] and facts in ids())
            check_wire()

        def open_form(kind):
            pressed(c, "SettingsButton")
            until(lambda: kind.title() + "ApiOpen" in ids())
            c.click(kind.title() + "ApiOpen")
            until(lambda: "WorkspaceApiAddress" in ids())
            inspect_details("WorkspaceApi")

        def close_form(choice="primary"):
            dialog(c, choice)
            until(lambda: "WorkspaceApiAddress" not in ids())
            c.click("CloseSettingsButton")
            until(lambda: "CloseSettingsButton" not in ids())

        def check_wire(*added):
            expected.extend(added)
            assert not errors and events == expected, (events, errors)

        def check_trials(kind, expected_count):
            result["stage"] = kind + "-bill"
            pressed(c, "WorkspaceModelMenu")
            until(lambda: "WorkspaceApiUsage" in ids())
            c.click("WorkspaceApiUsage")
            until(lambda: "ApiUsageTotal" in ids())
            assert "same" not in text("ApiUsageByModel"), "a trial was attributed to the open draft"
            c.select("ApiUsageRange", "model")
            until(lambda: "same" in text("ApiUsageByModel"))
            total = text("ApiUsageTotal")
            labels = text("ApiUsageByModel")
            assert total.startswith((f"尝试 {expected_count} 次", f"Attempts {expected_count} ")), total
            assert ("试发" if lang == "zh-CN" else "Test") in labels, labels
            if kind == "video":
                assert "0.123" in labels and "wan3.0-video" in labels, labels
                assert ("查单 1" if lang == "zh-CN" else "lookups 1") in total, total
                assert ("输出 2 秒" if lang == "zh-CN" else "output 2 s") in labels, labels
                c.shot(out / "video-usage.png")
            result.setdefault("trials", {})[kind] = {"total": total, "labels": labels}
            dialog(c, "cancel")
            check_wire()

        def check_orphan():
            # Simulate an order whose original local receipt predates tracking.
            # Only change the generated files in this disposable test directory.
            submission, = [f for f in (data / "api-usage").glob("*.json")
                           if (row := run.get(f)).get("Video") and not row["Query"]]
            held = root / "held.json"
            submission.rename(held)
            try:
                pressed(c, "WorkspaceModelMenu")
                until(lambda: "WorkspaceApiUsage" in ids())
                c.click("WorkspaceApiUsage")
                until(lambda: "ApiUsageTotal" in ids())
                c.select("ApiUsageRange", "model")
                cue = "未计入合计" if lang == "zh-CN" else "excluded from totals"
                until(lambda: cue in text("ApiUsageRequests"))
                detail = text("ApiUsageRequests")
                assert "0.123" in detail and "wan3.0-video" in detail, detail
                assert not text("ApiUsageByModel").strip(), text("ApiUsageByModel")
                total = text("ApiUsageTotal")
                assert total.startswith(("尝试 0 次", "Attempts 0 ")), total
                result["orphan"] = dict(total=total, detail=detail)
                dialog(c, "cancel")
                check_wire()
            finally:
                held.rename(submission)

        def sample(button, *added):
            c.click(button)
            until(lambda: "WorkspaceApiConfirmTrial" in ids())
            assert ("计费" if lang == "zh-CN" else "Charges") in text("WorkspaceApiTrialCaption")
            c.click("WorkspaceApiCancelTrial")
            check_wire()
            c.click(button)
            c.click("WorkspaceApiConfirmTrial")
            until(lambda: "WorkspaceApiStop" not in ids() and "WorkspaceApiConfirmTrial" not in ids(), 15)
            check_wire(*added)

        try:
            with opened(exe, root, out, True, prepare) as c:
                pressed(c, "SettingsButton")
                c.click("ChatApiOpen")
                inspect_details("ChatApi")
                c.select("ChatApiPresetBox", "1")
                c.set_value("ChatApiAddress", base + "/a/chat")
                c.set_value("ChatApiModel", "same")
                assert text("ChatApiAddress") == base + "/a/chat"
                assert c.req("fixture-chat-api-key", "ChatApiKey", "A")
                c.click("ChatApiPreflight")
                check_wire()
                c.click("ChatApiFetchButton")
                until(lambda: "ChatApiTryImage" in ids())
                assert "context_length" in text("ChatApiFacts")
                check_wire("chat-a-directory")
                c.click("ChatApiTryImage")
                c.click("ChatApiCancelTryButton")
                check_wire()
                c.click("ChatApiTryImage")
                c.click("ChatApiConfirmTryButton")
                until(lambda: ("带图文字回复已收到" if lang == "zh-CN" else "image request reply received") in text("ChatApiFacts"))
                check_wire("chat-picture")
                receipt = text("ChatApiFacts")
                c.set_value("ChatApiName", "Studio")
                assert text("ChatApiFacts") == receipt, "A name edit lost the image trial"
                c.click("ChatApiApply")
                until(lambda: "CloseSettingsButton" not in ids())
                for kind in ("image", "hanhua", "video"):
                    result["stage"] = kind
                    pressed(c, TARGETS[kind][0])
                    open_form(kind)
                    address = base + "/a/" + kind
                    c.set_value("WorkspaceApiAddress", address)
                    c.set_value("WorkspaceApiModel", "same")
                    assert text("WorkspaceApiAddress") == address
                    assert c.req("fixture-chat-api-key", "WorkspaceApiKey", "A")
                    c.click("WorkspaceApiCheck")
                    check_wire()
                    c.click("WorkspaceApiFetch")
                    until(lambda: "WorkspaceApiModels" in ids())
                    check_wire(kind + "-a-directory")
                    c.select("WorkspaceApiModels", "same")
                    assert "input_modalities" in text("WorkspaceApiFacts") or kind == "hanhua"
                    if kind == "image":
                        sample("WorkspaceApiTry", "image")
                        sample("WorkspaceApiTryEdit", "edit")
                    if kind == "hanhua":
                        sample("WorkspaceApiTry", "translation")
                    if kind != "video":
                        receipt = text("WorkspaceApiFacts")
                        seen = ("已收到" if lang == "zh-CN" else "received")
                        count = 2 if kind == "image" else 1
                        assert receipt.count(seen) == count, receipt
                        c.set_value("WorkspaceApiName", "Studio")
                        assert text("WorkspaceApiFacts") == receipt, "A name edit lost a completed trial"
                    close_form()
                    a = active(data, kind)["ApiScopeId" if kind == "hanhua" else "apiScopeId"]
                    open_form(kind)
                    scope = text("WorkspaceApiScope")
                    assert ("含当前稿" if lang == "zh-CN" else "including this draft") in scope, scope
                    assert text("WorkspaceApiAddress").startswith(address)
                    assert "目录" in text("WorkspaceApiFacts") or "list " in text("WorkspaceApiFacts")
                    if kind != "video":
                        assert text("WorkspaceApiFacts").count(seen) == count
                        sample("WorkspaceApiTry", "image" if kind == "image" else "translation")
                        if kind == "image":
                            sample("WorkspaceApiTryEdit", "edit")
                        close_form("cancel")
                        check_trials(kind, 2 if kind == "image" else 1)
                        open_form(kind)
                    c.click("WorkspaceApiNew")
                    c.set_value("WorkspaceApiAddress", base + "/b/" + kind)
                    c.set_value("WorkspaceApiModel", "same")
                    assert c.req("fixture-chat-api-key", "WorkspaceApiKey", "B")
                    close_form()
                    open_form(kind)
                    c.resize(560, 780)
                    c.click("WorkspaceApiNew")
                    assert c.info("WorkspaceApiDiscardEdits")["label"] == ("返回已存连接" if lang == "zh-CN" else "Return to saved connection")
                    c.set_value("WorkspaceApiModel", "temporary")
                    c.click("WorkspaceApiDiscardEdits")
                    assert text("WorkspaceApiModel") == "same"
                    c.click("WorkspaceApiAddModel")
                    assert c.info("WorkspaceApiDiscardEdits")["label"] == ("返回已存模型" if lang == "zh-CN" else "Return to saved model")
                    c.set_value("WorkspaceApiModel", "temporary")
                    c.click("WorkspaceApiDiscardEdits")
                    assert text("WorkspaceApiModel") == "same"
                    assert c.req("fixture-chat-api-key", "WorkspaceApiKey", "B")
                    c.set_value("WorkspaceApiAddress", address + "/changed")
                    c.set_value("WorkspaceApiModel", "private-draft")
                    c.click("WorkspaceApiCheck")
                    assert ("API Key" if lang == "zh-CN" else "API key") in text("WorkspaceApiMessage")
                    c.click("WorkspaceApiTry")
                    assert "WorkspaceApiConfirmTrial" not in ids()
                    assert c.req("fixture-chat-api-key", "WorkspaceApiKey", "A")
                    for action in ("Saved", "New", "AddModel", "Local", "RemoveService"):
                        if action == "Saved":
                            c.select("WorkspaceApiSaved", a)
                        else:
                            c.click("WorkspaceApi" + action)
                        assert text("WorkspaceApiModel") == "private-draft"
                        assert text("WorkspaceApiAddress") == address + "/changed"
                        assert "保留" in text("WorkspaceApiMessage") or "kept" in text("WorkspaceApiMessage")
                    result["protected"].append(kind)
                    c.click("WorkspaceApiDiscardEdits")
                    assert text("WorkspaceApiModel") == "same"
                    assert text("WorkspaceApiAddress").startswith(base + "/b/")
                    c.click("WorkspaceApiFetch")
                    until(lambda: "WorkspaceApiModels" in ids())
                    check_wire(kind + "-b-directory")
                    c.select("WorkspaceApiSaved", a)
                    assert text("WorkspaceApiAddress").startswith(address)
                    c.set_value("WorkspaceApiModel", "private-draft")
                    assert c.req("fixture-chat-api-key", "WorkspaceApiKey", "B")
                    close_form("cancel")
                    c.resize(1120, 820)
                    open_form(kind)
                    assert text("WorkspaceApiModel") == "same"
                    assert text("WorkspaceApiAddress").startswith(base + "/b/")
                    c.click("WorkspaceApiFetch")
                    until(lambda: "WorkspaceApiModels" in ids())
                    check_wire(kind + "-b-directory")
                    c.select("WorkspaceApiSaved", a)
                    assert text("WorkspaceApiAddress").startswith(address)
                    c.click("WorkspaceApiFetch")
                    until(lambda: "WorkspaceApiModels" in ids())
                    check_wire(kind + "-a-directory")
                    if kind == "video":
                        close_form()
                        open_form(kind)
                        sample("WorkspaceApiTry", "submitted")
                        assert "WorkspaceApiEndTrial" in ids()
                    close_form("cancel")
            result["stage"] = "reopen"
            with opened(exe, root, out, False) as c:
                pressed(c, "VideoModeItem")
                open_form("video")
                sample("WorkspaceApiTry", "query", "download")
                assert "MP4" in text("WorkspaceApiMessage")
                close_form("cancel")
                check_trials("video", 1)
                check_orphan()
                pressed(c, "ChatModeItem")
                pressed(c, "SettingsButton")
                c.click("ChatApiOpen")
                c.expand("ChatApiEvidence")
                until(lambda: "context_length" in text("ChatApiFacts"))
                assert ("带图文字回复已收到" if lang == "zh-CN" else "image request reply received") in text("ChatApiFacts")
                original = text("ChatApiModel")
                assert original == "same"
                zh = lang == "zh-CN"
                assert c.info("ChatApiApply")["label"] == ("保存并用于此对话" if zh else "Save and use in this chat")
                c.set_value("ChatApiModel", "private-draft")
                assert c.info("ChatApiResetDraft")["label"] == ("恢复已存内容" if zh else "Restore saved values")
                c.click("ChatApiResetDraft")
                assert text("ChatApiModel") == original
                c.click("ChatApiAddModel")
                c.set_value("ChatApiModel", "private-draft")
                assert c.info("ChatApiResetDraft")["label"] == ("重置表单" if zh else "Reset form")
                c.click("ChatApiResetDraft")
                assert text("ChatApiModel") == ""
                c.set_value("ChatApiModel", "private-draft")
                assert c.info("ChatApiCancel")["label"] == ("放弃并关闭" if zh else "Discard and close")
                c.click("ChatApiCancel")
                until(lambda: "CloseSettingsButton" not in ids())
                pressed(c, "SettingsButton")
                c.click("ChatApiOpen")
                assert text("ChatApiModel") == original and text("ChatApiAddress").startswith(base + "/a/chat")
                c.click("ChatApiCancel")
                result["chatResetAndDiscard"] = True
            check_wire()
            for path in data.rglob("*"):
                if path.is_file() and path.suffix in {".facts", ".bin", ".json", ".log", ".trial"}:
                    raw = path.read_bytes()
                    assert b"fixture-only-chat-" not in raw and b"private-draft" not in raw
            result["passed"] = True
        finally:
            run.put(out / "receipt.json", result)
        print("PASS", lang, events)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--language", choices=("zh-CN", "en-US", "all"), default="all")
    args = parser.parse_args()
    for lang in (["zh-CN", "en-US"] if args.language == "all" else [args.language]):
        verify(args.exe.resolve(strict=True), args.out / lang, lang)
