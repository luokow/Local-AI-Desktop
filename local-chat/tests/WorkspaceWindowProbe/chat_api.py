"""Private WinUI chat API journey. Use --exe CANDIDATE --out NEW_DIR.

With --baseline-exe OLD_105, the old client saves a local turn and a separate draft.
--expect-unavailable is a separate negative control for 1.0.14.105 only.
No endpoints, credentials, workspace paths or external prompts are accepted.
"""
import argparse
from contextlib import contextmanager, ExitStack
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import socket
import socketserver
import subprocess
import tempfile
import threading
import time
import uuid

import win32api

import run
from operations import wait_for_workspace
from window_layout import normal_close


HOST = "127.0.0.1"
INPUT = "MessageInput"  # MainPage.xaml: InputBox
MODEL = "private-chat-probe"  # Same model name, different origins.
KEYS = {"A": "fixture-only-chat-alpha-6107", "B": "fixture-only-chat-bravo-9207"}
LOCAL_FIRST, LOCAL_LAST = "LOCAL-START-7105", "LOCAL-RETURN-7107"
FIRST, FOLLOW, OTHER = "请记录蓝线接左侧。", "刚才的蓝线接哪边？", "指示灯是什么颜色？"
A1, A2, B1 = "已记录蓝线。", "蓝线的接点是左侧。", "绿灯。"
OLD_FILE, OLD_BODY = "local-attachment-1705.txt", "LOCAL-FILE-1705"
OLD_REPLY, RULE = "LOCAL-HISTORY-2705", "LOCAL-RULE-3705"
SIBLING = "LOCAL-OTHER-DRAFT-4705"
MEMORY_ID, OLD_QUESTION = "LOCAL-MEM-ID-5705", "LOCAL-QUESTION-6705"
OLD_VERSION = "1.0.14.105"
MAX_BODY = 1024 * 1024
CHAT_PATH = "/v1/chat/completions"


class ProbeError(Exception):
    """Only fixed diagnostic labels may be written to the receipt."""


def require(ok, reason):
    if not ok:
        raise ProbeError(reason)


def wait(test, reason, seconds=8):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if test():
            return
        time.sleep(.07)
    raise ProbeError(reason)


def read_body(handler):
    # .NET JsonContent can send either a known length or chunked HTTP/1.1.
    lengths = handler.headers.get_all("Content-Length", [])
    encodings = handler.headers.get_all("Transfer-Encoding", [])
    if not encodings:
        require(len(lengths) == 1 and lengths[0].isdigit(), "content_length")
        size = int(lengths[0])
        require(0 < size <= MAX_BODY, "body_size")
        data = handler.rfile.read(size)
        require(len(data) == size, "short_body")
        return data
    require(not lengths and [v.lower() for v in encodings] == ["chunked"], "transfer_encoding")
    data = bytearray()
    while True:
        line = handler.rfile.readline(128)
        require(line.endswith(b"\r\n"), "chunk_header")
        size = int(line.split(b";", 1)[0], 16)
        require(0 <= size <= MAX_BODY - len(data), "chunk_size")
        chunk = handler.rfile.read(size)
        require(len(chunk) == size and handler.rfile.read(2) == b"\r\n", "chunk_end")
        if not size:
            return data
        data.extend(chunk)


def distinct_fields(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate_field")
    return result


def only_options(body):
    # No secondary text channels (metadata, files, remembered prompts, tool data).
    options = {"temperature", "top_p", "top_k", "max_tokens", "max_completion_tokens",
               "presence_penalty", "frequency_penalty", "stream", "seed", "n", "store"}
    for name, value in body.items():
        if name in ("model", "messages"):
            continue
        if name == "stream_options" and value == {"include_usage": True}:
            continue
        if name not in options or type(value) not in (float, int, bool):
            return False
    return True


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass  # Never echo a request target, header, error or body.

    def send_error(self, *args, **kwargs):
        self.close_connection = True  # The fail-closed row already exists.

    def do_POST(self):
        self.close_connection = True
        server = self.server
        row, expected = server.current
        auth = self.headers.get_all("Authorization", [])
        other_headers = [v for k, v in self.headers.items() if k.lower() != "authorization"]
        row.update(
            route=self.path == CHAT_PATH and self.headers.get_all("Host") == [server.authority],
            authorization=auth == ["Bearer " + KEYS[server.site]],
            noOtherKey=not any(key in v for v in auth for site, key in KEYS.items() if site != server.site),
            headers=not any(k in self.headers for k in ("api-key", "x-api-key", "proxy-authorization"))
                    and not any(token in v for v in other_headers for token in
                                (*KEYS.values(), OLD_FILE, OLD_BODY, OLD_REPLY, RULE, SIBLING,
                                 LOCAL_FIRST, MEMORY_ID, OLD_QUESTION)),
        )
        if not expected:
            return
        expected_messages, answer = expected
        payload = json.loads(read_body(self), object_pairs_hook=distinct_fields)
        row.update(model=payload.get("model") == MODEL,
                   messages=payload.get("messages") == expected_messages,
                   onlyOptions=only_options(payload))
        if not all(row.values()):
            self.send_response(400)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if payload.get("stream"):
            content_type = "text/event-stream"
            chunk = {"choices": [{"index": 0, "delta": {"role": "assistant", "content": answer},
                                  "finish_reason": "stop"}]}
            data = ("data: " + json.dumps(chunk) + "\n\ndata: [DONE]\n\n").encode()
        else:
            content_type = "application/json"
            data = json.dumps({"choices": [{"index": 0, "finish_reason": "stop",
                                            "message": {"role": "assistant", "content": answer}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)


class Endpoint(HTTPServer):
    """A single-use expectation is armed immediately before each real Send click."""
    allow_reuse_address = False

    def __init__(self, site, rows):
        self.site, self.rows, self.pending = site, rows, None
        super().__init__((HOST, 0), Handler)
        self.authority = f"{HOST}:{self.server_address[1]}"
        self.address = f"http://{self.authority}/v1"

    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        socketserver.TCPServer.server_bind(self)  # Avoid HTTPServer's FQDN lookup.

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(4)
        row = {"expected": self.pending is not None, "route": False, "messages": False}
        self.rows.append(row)
        self.current, self.pending = (row, self.pending), None
        return connection, address

    def handle_error(self, request, client_address):
        self.current[0]["handled"] = False  # No traceback containing wire data.

    def arm(self, turns, answer):
        require(self.pending is None, "overlapping_sends")
        messages = [dict(role=("user", "assistant")[i % 2], content=text)
                    for i, text in enumerate(turns)]
        self.pending = messages, answer


@contextmanager
def endpoint(site, rows):
    with Endpoint(site, rows) as service:
        worker = threading.Thread(target=service.serve_forever, args=(.08,), daemon=True)
        worker.start()
        try:
            yield service
        finally:
            service.shutdown()
            worker.join()


@contextmanager
def local_fixture(root, local_checks):
    """Use the project's ModelFixture.cs, never the packaged llama binary.

    The stock fixture drops headers and persists the entire request. Instrument only
    a private transient copy, before the same Framework compiler used by operations.
    Let the listener itself reserve its port. No bind/close/rebind hand-off.
    """
    source = (run.HERE / "fixtures/service/ModelFixture.cs").read_text(encoding="utf-8-sig")
    replacements = [
        ("listener.Start();",
         "listener.ExclusiveAddressUse = true; listener.Start(); port = ((IPEndPoint)listener.LocalEndpoint).Port;"),
        ("string line;", 'string line; bool clean = !request.Contains("fixture-only-chat-");'),
        ('if (line.StartsWith("Content-Length:",',
         '''if (line.StartsWith("Authorization:", StringComparison.OrdinalIgnoreCase)
                || line.StartsWith("Proxy-Authorization:", StringComparison.OrdinalIgnoreCase)
                || line.StartsWith("X-Api-Key:", StringComparison.OrdinalIgnoreCase)
                || line.StartsWith("Api-Key:", StringComparison.OrdinalIgnoreCase)
                || line.Contains("fixture-only-chat-")) clean = false;
            if (line.StartsWith("Content-Length:",'''),
        ("else body = Drain(reader, contentLength);",
         '''else body = Drain(reader, contentLength);
        bool chat = path == "/v1/chat/completions";
        bool work = chat || path == "/apply-template" || path == "/tokenize" || path.EndsWith("/input_tokens");
        File.AppendAllText(Path.Combine(root, "local-checks.txt"),
            (clean && !body.Contains("fixture-only-chat-") ? "1" : "0") + (work ? "1" : "0")
            + (chat ? "1" : "0") + (chat && body.Contains(alias) && body.Contains("LOCAL-START-7105") ? "1" : "0")
            + (chat && body.Contains(alias) && body.Contains("LOCAL-RETURN-7107") ? "1" : "0") + Environment.NewLine);'''),
        ('File.WriteAllText(Path.Combine(root, "chat-request-body.json"), body);', ""),
    ]
    for before, after in replacements:
        require(source.count(before) == 1, "unexpected_project_fixture")
        source = source.replace(before, after)
    fixture = root / "ModelFixture.cs"
    fixture.write_text(source, encoding="utf-8")
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    exe = root / "llama-server.exe"
    subprocess.run([str(compiler), "/nologo", "/target:exe", f"/out:{exe}", str(fixture)],
                   check=True, cwd=root, timeout=20, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    (root / "enable-model-fixture").touch()
    (root / "reply-to-chat").touch()
    runtime = root / "runtime"
    service = run.get(runtime / "model-service.json")
    profiles = run.get(runtime / "model-profiles.json")
    require(all(s["bind_host"] == HOST and Path(s["server_executable"]).resolve() == exe
                and Path(s["model_path"]).resolve().parent == root
                for s in [service, *(p["service"] for p in profiles["profiles"])]), "non_fixture_profile")
    require(service == profiles["profiles"][0]["service"], "fixture_profile_mismatch")
    process = subprocess.Popen([str(exe), "--port", "0", "--alias", service["model_alias"]],
                               env=dict(os.environ, LOCAL_AI_FRAME_TEST=str(root)),
                               cwd=root, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        def listening():
            require(process.poll() is None, "fixture_exited")
            return any(p.read_text().strip() == str(process.pid) for p in root.glob("listener-*.pid"))

        wait(listening, "fixture_listener")
        marker, = root.glob("listener-*.pid")
        port = int(marker.stem.split("-")[1])
        require(0 < port < 65536, "fixture_port")
        service["port"] = port
        profiles["profiles"][0]["service"] = service
        run.put(runtime / "model-service.json", service)
        run.put(runtime / "model-profiles.json", profiles)
        yield process
    finally:
        (root / "enable-model-fixture").unlink(missing_ok=True)
        try:
            process.wait(timeout=6)
        except subprocess.TimeoutExpired:
            process.terminate()  # Only the Popen handle owned above.
            process.wait(timeout=4)
            raise ProbeError("fixture_shutdown_timeout")
        require(process.returncode == 0, "fixture_shutdown_error")
        require(len(list(root.glob("listener-*.pid"))) == 1, "unexpected_fixture_process")
        local_checks.update(released=True)


class PrivateClient(run.Client):
    # run.Client.start normally reseeds the runtime even with preserve_settings=True.
    # Keep the original settings, services and session store across all processes.
    def prepare_fixture(self, *args, **kwargs):
        if not hasattr(self, "launch_env"):
            self.extra_env.update(LOCAL_AI_USER_ROOT=str(self.dir), LOCAL_AI_RELEASE_TEST="0", NO_PROXY=HOST)
            self.launch_env = super().prepare_fixture(*args, **kwargs)
            self.launch_env["MODEL_SERVICE_CONFIG_PATH"] = str(self.dir / "runtime/model-service.json")
            require(Path(self.launch_env["QWEN_LOCAL_CHAT_ROOT"]).resolve() == (self.dir / "local-chat").resolve(),
                    "workspace_environment_outside_fixture")
            for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
                self.launch_env.pop(key, None)
        return self.launch_env.copy()


def seed(root):
    data = root / "local-chat/data"
    path = root / OLD_FILE
    path.write_text(OLD_BODY, encoding="utf-8")
    pack = root / "inert-translation"
    (pack / "mit").mkdir(parents=True)
    settings = dict(startup_model="none", startup_page="chat", use_memos=False, save_chat_logs=False,
                    stream_responses=False, selected_text_profile_id="qwen-local",
                    hanhua_fill_profile_id="sakura-galtransl-7b-v3-7", hanhua_engine="local",
                    hanhua_pack_root=str(pack), hanhua_python_exe=str(pack / "unused.exe"),
                    hanhua_mit_root=str(pack / "mit"),
                    hanhua_default_kind="image", hanhua_cloud_config=str(root / "unused-cloud.json"))
    run.put(data / "settings.json", settings)
    old = dict(id="A", title="本机旧稿", isDefaultTitle=False, draftInput=LOCAL_FIRST,
               draftAttachmentPaths=[str(path)], memosSessionId=MEMORY_ID,
               history=[dict(role="user", content=OLD_QUESTION), dict(role="assistant", content=OLD_REPLY)],
               transcript=[dict(label="你", text=OLD_QUESTION), dict(label="AI", text=OLD_REPLY)])
    rule = dict(id="probe-rule", scope="global", project="", trigger="*", enabled=True, instruction=RULE,
                sourceSession="A", sourceTurn="old", createdAt="2026-01-01T00:00:00Z",
                updatedAt="2026-01-01T00:00:00Z")
    run.put(data / "sessions.json", dict(version=1, activeId="A", chatRules=[rule],
            sessions=[old, dict(id="untouched", title="本机旧稿", isDefaultTitle=False, draftInput=SIBLING)]))
    return settings


def identity(exe, legacy=False):
    require(exe.name == "QwenLocalChat.WinUI.exe" and exe.is_file(), "missing_executable")
    files = {}
    for name in ("QwenLocalChat.WinUI.dll", "QwenLocalChat.Core.dll"):
        path = exe.with_name(name)
        meta = win32api.GetFileVersionInfo(str(path), "\\")
        high, low = meta["FileVersionMS"], meta["FileVersionLS"]
        version = f"{high >> 16}.{high & 65535}.{low >> 16}.{low & 65535}"
        require(not legacy or version == OLD_VERSION, "expected_105_version")
        files[name] = dict(version=version, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    return dict(exe=str(exe), exeSha256=hashlib.sha256(exe.read_bytes()).hexdigest(), assemblies=files)


def bounds(client):
    return client.req("interactive-rects")["bounds"]


def selected(client):
    value = client.req("selected", "SessionPicker")["id"]
    require(value == "A", "unexpected_active_chat")
    return value


def value(client, identifier):
    require(identifier in (INPUT, "ChatApiAddress", "ChatApiModel", "ChatApiStatus"), "unreadable_field")
    return client.req("value", identifier)["value"]


def enter(client, identifier, text):
    require(identifier in (INPUT, "ChatApiAddress", "ChatApiModel"), "not_text_input")
    if identifier == INPUT:
        require(value(client, INPUT) in ("", text), "existing_draft_would_be_overwritten")
    client.set_value(identifier, text)
    wait(lambda: value(client, identifier) == text, "text_not_applied")


def click(client, identifier):
    wait(lambda: identifier in bounds(client) and client.info(identifier)["enabled"], "button_" + identifier)
    client.click(identifier)


def legacy_missing(client):
    click(client, "MoreActionsButton")
    neighbors = {"ChatRuleMenuButton", "ExportConversationButton", "ReferenceHistoryButton"}
    wait(lambda: neighbors <= bounds(client).keys(), "legacy_menu_not_open")
    for item in neighbors:
        info = client.info(item)
        require(info["control"] == "MenuFlyoutItem" and info["enabled"], "legacy_menu_incomplete")
    require("ChatApiMenu" not in bounds(client), "unexpected_api_menu")
    try:
        client.info("ChatApiMenu")
    except RuntimeError as error:
        # Only the exact FindInteractive miss is expected. Never turn a hook,
        # timeout, startup error or a disabled/zero-size item into a pass.
        expected = "info ChatApiMenu: System.InvalidOperationException: No interactive element has id ChatApiMenu."
        if str(error).splitlines()[0] != expected:
            raise
    else:
        raise ProbeError("unexpected_api_entry")
    ids = bounds(client)
    require(neighbors <= ids.keys() and "ChatApiMenu" not in ids, "legacy_menu_changed")
    client.req("close-flyout", "MoreActionsButton")
    wait(lambda: not neighbors.intersection(bounds(client)), "legacy_menu_remained_open")


def editor(client, via_settings=False):
    if via_settings:
        click(client, "SettingsButton")
        wait(lambda: "ChatApiOpen" in bounds(client), "missing_api_settings")
        click(client, "ChatApiOpen")
    else:
        click(client, "MoreActionsButton")
        client.expose_chat_menu_item("ChatApiMenu")
        click(client, "ChatApiMenu")
    fields = {"ChatApiAddress", "ChatApiModel", "ChatApiKey", "ChatApiApply", "ChatApiCancel"}
    wait(lambda: fields <= bounds(client).keys(), "api_editor_incomplete")


def saved_connection(client):
    # Only non-secret editor state. A no-op Confirm action must not pass simply
    # because a fresh editor always asks for a key when saving.
    return (value(client, "ChatApiAddress").rstrip("/"), value(client, "ChatApiModel"),
            "ChatApiForget" in bounds(client) and client.info("ChatApiForget")["enabled"])


def status(client):
    if "ChatApiStatus" not in bounds(client):
        return ""
    text = value(client, "ChatApiStatus").strip()
    require(not any(k in text for k in KEYS.values()), "credential_in_status")
    return text


def done(client, action):
    previous = status(client)
    click(client, action)
    # Some editors stay open to present the result. Dismiss them only after
    # the status has changed, then use the next real operation as proof.
    wait(lambda: "ChatApiAddress" not in bounds(client) or status(client) != previous,
         "editor_no_feedback_" + action)
    if "ChatApiAddress" in bounds(client) and "ChatApiCancel" in bounds(client):
        click(client, "ChatApiCancel")
    wait(lambda: "ChatApiAddress" not in bounds(client) and "CloseSettingsButton" not in bounds(client),
         "editor_did_not_close")


def address(client, endpoint):
    enter(client, "ChatApiAddress", endpoint.address)
    enter(client, "ChatApiModel", MODEL)


def save(client, endpoint):
    require(value(client, "ChatApiAddress") == endpoint.address
            and value(client, "ChatApiModel") == MODEL, "wrong_editor_target")
    require(client.req("fixture-chat-api-key", "ChatApiKey", endpoint.site) is True, "fixture_key_write")
    done(client, "ChatApiApply")


def reject_empty(client, endpoint, draft):
    owner = selected(client)
    require(value(client, INPUT) == draft, "draft_missing_before_rejection")
    address(client, endpoint)
    before = status(client)
    # Deliberately do not touch the password control, even to clear it. An
    # accidental prefill or silent reuse of A for B must fail this check.
    attempted = client.info("ChatApiApply")["enabled"]
    if attempted:
        client.click("ChatApiApply")

    def refused():
        require("ChatApiAddress" in bounds(client), "empty_key_accepted")
        message = status(client)
        blocked = message != before if attempted else not client.info("ChatApiApply")["enabled"]
        return (blocked and re.search(r"key|密钥|秘钥|令牌", message, re.I)
                and re.search(r"请|填|输入|需要|重新|未|缺|提供|不能为空|不能沿用|必须|enter|required|provide|missing|different|new key",
                              message, re.I))

    wait(refused, "missing_key_refusal")
    require(selected(client) == owner and value(client, INPUT) == draft
            and value(client, "ChatApiAddress") == endpoint.address and value(client, "ChatApiModel") == MODEL,
            "rejection_changed_draft_or_target")
    return owner


def sessions(root):
    return run.get(root / "local-chat/data/sessions.json")


def chat(doc, identifier):
    found = [s for s in doc["sessions"] if s["id"] == identifier]
    require(len(found) == 1, "session_identity")
    return found[0]


def recipient(client, endpoint):
    def owns_point():
        view = client.req("rects")
        box = view["bounds"].get("SendButton")
        if not box:
            return False
        x, y = box["x"] + box["w"] / 2, box["y"] + box["h"] / 2
        return 0 <= x < view["width"] and 0 <= y < view["height"] and client.req(
            "hit-test-point", "SendButton", f"{x:.3f},{y:.3f}")["ownsFirst"]
    wait(owns_point, "send_button_obscured")
    label = client.info("SendButton")["accessibleName"]
    require(("API" in label) == (endpoint is not None), "wrong_send_label")
    if endpoint:
        name = client.info("ComposerModelButton")["accessibleName"]
        require(endpoint.authority in name and MODEL in name, "wrong_recipient_display")


def send(client, text, answer, endpoint=None, prior=()):
    owner = selected(client)
    require(value(client, INPUT) == text, "unexpected_submission")
    wait(lambda: client.info("SendButton")["enabled"], "send_unavailable")
    recipient(client, endpoint)
    if endpoint:
        endpoint.arm((*prior, text), answer)
    client.click("SendButton")
    wait(lambda: client.req("contains", answer)["contains"] and value(client, INPUT) == "",
         "reply_not_displayed", seconds=20)
    require(selected(client) == owner, "reply_wrong_session")

    def saved():
        try:
            doc = sessions(client.dir)
        except (PermissionError, FileNotFoundError, json.JSONDecodeError):
            return False
        item = chat(doc, owner)
        history = item.get("history") or []
        if doc.get("activeId") != owner or len(history) < 2 or item.get("draftInput"):
            return False
        question, reply = history[-2:]
        return (question["role"] == "user" and reply["role"] == "assistant" and reply["content"] == answer
                and (question["content"] == text if text != LOCAL_FIRST else
                     text in question["content"] and OLD_BODY in question["content"]
                     and question["sources"]["files"][0]["name"] == OLD_FILE))
    wait(saved, "reply_not_committed")
    return owner


def local_counts(root, report):
    trace = root / "local-checks.txt"
    rows = trace.read_text(encoding="ascii").splitlines() if trace.exists() else []
    require(all(re.fullmatch("[01]{5}", r) for r in rows), "incomplete_local_observation")
    calls = [r for r in rows if r[2] == "1"]
    report.update(requests=len(rows), generations=len(calls),
                  noKey=all(r[0] == "1" for r in rows) if rows else None,
                  firstMatch=calls[0][3:] == "10" if calls else None,
                  returnMatch=calls[1][4] == "1" if len(calls) == 2 else None)
    require(report["noKey"] is not False, "credential_on_local_request")
    require(not calls or report["firstMatch"], "wrong_first_local_request")
    require(len(calls) <= 1 or report["returnMatch"], "wrong_return_request")
    return len(calls), sum(r[1] == "1" for r in rows)


def protected(root, settings, profiles, sent):
    data = root / "local-chat/data"
    current = run.get(data / "settings.json")
    require(all(current.get(k) == v for k, v in settings.items()), "local_or_translation_settings_changed")
    require(all(run.get(path) == snapshot for path, snapshot in profiles.items()), "model_profile_changed")
    doc = sessions(root)
    original = chat(doc, "A")
    history = original["history"]
    require(history[0]["content"] == OLD_QUESTION and history[1]["content"] == OLD_REPLY
            and original["memosSessionId"] == MEMORY_ID
            and chat(doc, "untouched").get("draftInput") == SIBLING
            and any(r.get("instruction") == RULE for r in doc["chatRules"]), "local_data_changed")
    if sent:
        require(LOCAL_FIRST in history[2]["content"] and OLD_BODY in history[2]["content"]
                and history[2]["sources"]["files"][0]["name"] == OLD_FILE
                and history[3]["content"] == "private-window-ok",
                "old_attachment_lost")
    else:
        require(original.get("draftInput") == LOCAL_FIRST
                and original.get("draftAttachmentPaths") == [str(root / OLD_FILE)], "legacy_draft_lost")
    known = json.dumps([current, doc, *profiles.values()])
    require(not any(k in known for k in KEYS.values()), "plaintext_in_workspace_data")


def journey(args, root, report):
    name = "LocalAIChatApi" + uuid.uuid4().hex
    with ExitStack() as stack:
        desktop = run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)
        stack.callback(run.close_desktop, desktop)
        client = PrivateClient(args.baseline_exe or args.exe, root, False, desktop=(name, desktop))
        client.prepare_fixture()
        settings = seed(root)
        local = stack.enter_context(local_fixture(root, report["local"]))
        profiles = {root / "runtime" / name: run.get(root / "runtime" / name)
                    for name in ("model-service.json", "model-profiles.json", "video-model-profiles.json")}
        a = stack.enter_context(endpoint("A", report["A"]))
        b = stack.enter_context(endpoint("B", report["B"]))
        stack.callback(client.stop)
        previous_work = 0

        def checkpoint(stage, local_turns, a_turns, b_turns, *, after_local_send=False):
            nonlocal previous_work
            require(local.poll() is None, "fixture_not_running")
            calls, work = local_counts(root, report["local"])
            require(calls == local_turns and (after_local_send or work == previous_work), "unexpected_local_work")
            previous_work = work
            for server, count in ((a, a_turns), (b, b_turns)):
                require(len(server.rows) == count and server.pending is None
                        and all(all(r.values()) for r in server.rows), "unexpected_api_" + server.site)
            protected(root, settings, profiles, local_turns)
            report["checks"].append(dict(stage=stage, local=calls, A=len(a.rows), B=len(b.rows),
                                         localWork=work, profilesAndOldDataIntact=True))
            run.put(root.parent / "receipt.json", report)

        def launch():
            require(local.poll() is None, "fixture_not_running")
            client.start()
            wait_for_workspace(client)
            client.resize(1110, 810)
            wait(lambda: INPUT in bounds(client) and client.req("selected", "SessionPicker")["id"],
                 "no_active_composer")
            report["launches"].append(dict(pid=run.proc.GetProcessId(client.process), hwnd=client.hwnd))

        def close():
            normal_close(client)  # WM_CLOSE, CloseKeepModelButton, wait for zero exit.
            report["launches"][-1]["normalExit"] = True

        report["stage"] = "initial-local-chat"
        launch()
        wait(lambda: selected(client) == "A" and value(client, INPUT) == LOCAL_FIRST
             and "ChatAttachmentsHost" in bounds(client), "legacy_fixture_not_loaded")
        if args.expect_unavailable or args.baseline_exe:
            report["stage"] = "legacy-entry"
            legacy_missing(client)
        if args.expect_unavailable:
            close()
            checkpoint("legacy-entry-absent", 0, 0, 0)
        else:
            report["stage"] = "local-before-api"
            send(client, LOCAL_FIRST, "private-window-ok")
            checkpoint("old-attachment-sent-locally", 1, 0, 0, after_local_send=True)
            if args.baseline_exe:
                close()
                checkpoint("legacy-closed", 1, 0, 0)
                client.exe = args.exe
                report["stage"] = "upgrade"
                launch()
                wait(lambda: selected(client) == "A" and client.req("contains", "private-window-ok")["contains"],
                     "legacy_chat_not_restored")
                checkpoint("candidate-restored-legacy", 1, 0, 0)

            report["stage"] = "save-A"
            editor(client)
            empty_state = saved_connection(client)
            address(client, a)
            save(client, a)
            checkpoint("A-saved-no-send", 1, 0, 0)
            report["stage"] = "ask-A"
            enter(client, INPUT, FIRST)
            first_owner = send(client, FIRST, A1, a)
            checkpoint("A-current-only", 1, 1, 0)
            report["stage"] = "reopen-A"
            close()
            checkpoint("A-closed", 1, 1, 0)
            launch()
            wait(lambda: selected(client) == first_owner and client.req("contains", A1)["contains"],
                 "A_not_restored")
            checkpoint("A-reopened", 1, 1, 0)
            editor(client)
            saved_a = saved_connection(client)
            require(saved_a[2] and saved_a[1] == MODEL and saved_a[0] == a.address + "/chat/completions",
                    "saved_A_target")
            enter(client, "ChatApiAddress", a.address + "/")
            done(client, "ChatApiApply")
            checkpoint("A-equivalent-prefix-keeps-key", 1, 1, 0)
            report["stage"] = "follow-A"
            enter(client, INPUT, FOLLOW)
            require(send(client, FOLLOW, A2, a, (FIRST, A1)) == first_owner, "A_owner_changed")
            checkpoint("A-exact-followup", 1, 2, 0)

            report["stage"] = "reject-B"
            enter(client, INPUT, OTHER)
            editor(client)
            draft_owner = reject_empty(client, b, OTHER)
            checkpoint("B-rejected-draft-retained", 1, 2, 0)
            click(client, "ChatApiCancel")
            wait(lambda: "ChatApiAddress" not in bounds(client) and "CloseSettingsButton" not in bounds(client),
                 "rejection_close_failed")
            require(selected(client) == draft_owner and value(client, INPUT) == OTHER, "rejection_lost_draft")
            recipient(client, a)
            editor(client, via_settings=True)
            require(saved_connection(client) == saved_a, "rejection_replaced_A")
            # A password typed for A must also be forgotten if the draft address changes before saving.
            address(client, a)
            enter(client, "ChatApiModel", "")
            require(client.req("fixture-chat-api-key", "ChatApiKey", "A") is True, "draft_key_write")
            before_wrong_model = status(client)
            click(client, "ChatApiApply")
            wait(lambda: status(client) != before_wrong_model and "ChatApiAddress" in bounds(client),
                 "incomplete_model_not_rejected")
            reject_empty(client, b, OTHER)
            checkpoint("B-not-given-A-draft-key", 1, 2, 0)
            report["stage"] = "save-B"
            save(client, b)
            checkpoint("B-saved-no-send", 1, 2, 0)
            report["stage"] = "ask-B"
            require(selected(client) == draft_owner and value(client, INPUT) == OTHER, "B_draft_lost")
            send(client, OTHER, B1, b)
            checkpoint("B-new-key-current-only", 1, 2, 1)

            report["stage"] = "return-local"
            editor(client, via_settings=True)
            done(client, "ChatApiLocal")
            checkpoint("local-restored", 1, 2, 1)
            answer = "private-window-return-ok"
            run.put(root / "private-advice-response.json",
                    dict(choices=[dict(message=dict(role="assistant", content=answer), finish_reason="stop")]))
            enter(client, INPUT, LOCAL_LAST)
            send(client, LOCAL_LAST, answer)
            checkpoint("local-no-authorization", 2, 2, 1, after_local_send=True)

            report["stage"] = "forget-B"
            editor(client)
            stored = saved_connection(client)
            require(stored[2], "nothing_to_forget")
            require("ChatApiConfirmForget" not in bounds(client), "premature_confirmation")
            click(client, "ChatApiForget")
            wait(lambda: "ChatApiConfirmForget" in bounds(client), "no_forget_confirmation")
            checkpoint("forget-confirmation", 2, 2, 1)
            done(client, "ChatApiConfirmForget")
            close()
            checkpoint("forgot-and-closed", 2, 2, 1)
            report["stage"] = "verify-forgotten"
            launch()
            draft = "此稿不发送。"
            enter(client, INPUT, draft)
            editor(client)
            cleared = saved_connection(client)
            require(not cleared[2] or (cleared[:2] == empty_state[:2] and stored[:2] != cleared[:2]),
                    "forget_has_no_persisted_effect")
            reject_empty(client, b, draft)
            click(client, "ChatApiCancel")
            wait(lambda: "ChatApiAddress" not in bounds(client) and value(client, INPUT) == draft,
                 "cancel_lost_draft")
            close()
            checkpoint("B-no-reuse-after-reopen", 2, 2, 1)

        report["stage"] = "shutdown"
    # Recheck after both loopback listeners have drained and the fixture has exited.
    expected = (0, 0, 0) if args.expect_unavailable else (2, 2, 1)
    require(local_counts(root, report["local"]) == (expected[0], previous_work)
            and (len(a.rows), len(b.rows)) == expected[1:]
            and all(all(row.values()) for row in a.rows + b.rows), "late_request")
    protected(root, settings, profiles, expected[0])
    if not args.expect_unavailable:
        doc = sessions(root)
        item = chat(doc, "A")
        history = item["history"]
        require(doc["activeId"] == "A" and len(doc["sessions"]) == 2 and len(history) == 12
                and [r["content"] for r in history[4:]] == [FIRST, A1, FOLLOW, A2, OTHER, B1, LOCAL_LAST, answer],
                "final_transcript_or_owner_changed")
        scopes = [r.get("apiScopeId") for r in history]
        require(scopes[:4] == [None]*4 and scopes[4] and scopes[4:8] == [scopes[4]]*4 and scopes[8]
                and scopes[8] != scopes[4] and scopes[9] == scopes[8] and scopes[10:] == [None, None]
                and item.get("apiScopeId") is None, "connection_history_changed")
        report["historyVerified"] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--expect-unavailable", action="store_true")
    mode.add_argument("--baseline-exe", type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    receipt = out / "receipt.json"
    report = dict(status="RUNNING", stage="preflight", apiJourneyVerified=False,
                  case="legacy-missing-entry" if args.expect_unavailable else "api-journey",
                  launches=[], checks=[], local={}, A=[], B=[])
    run.put(receipt, report)
    try:
        args.exe = args.exe.resolve(strict=True)
        report["target"] = identity(args.exe, args.expect_unavailable)
        if args.baseline_exe:
            args.baseline_exe = args.baseline_exe.resolve(strict=True)
            report["baseline"] = identity(args.baseline_exe, legacy=True)
        report["hookSha256"] = hashlib.sha256(run.HOOK.read_bytes()).hexdigest()
        report["probeSha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        report["stage"] = "setup"
        with tempfile.TemporaryDirectory(prefix="private-", dir=out) as directory:
            journey(args, Path(directory), report)
        require(identity(args.exe) == report["target"]
                and (not args.baseline_exe or identity(args.baseline_exe) == report["baseline"])
                and hashlib.sha256(run.HOOK.read_bytes()).hexdigest() == report["hookSha256"],
                "artifact_changed_during_probe")
        report.update(status="PASS", stage="complete", apiJourneyVerified=not args.expect_unavailable)
    except (Exception, KeyboardInterrupt) as error:
        # Raw exceptions from the hook/transport can contain user-interface or wire text.
        import traceback
        report.update(status="FAIL", reason=str(error) if isinstance(error, ProbeError) else type(error).__name__,
                      location=[(Path(frame.filename).name, frame.name, frame.lineno)
                                for frame in traceback.extract_tb(error.__traceback__)])
    run.put(receipt, report)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
