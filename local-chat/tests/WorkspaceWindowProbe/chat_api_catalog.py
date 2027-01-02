"""Exercise supported consecutive chat upgrades on a private WinUI desktop.

Run next to the project's chat_api.py and run.py, or pass --probe-dir pointing
at that WorkspaceWindowProbe directory (with its Release hook and fixtures).

  python -B chat_api_catalog.py --baseline-exe OLD107 --exe NEW108 --out NEW_DIR
  python -B chat_api_catalog.py --candidate-version 1.0.14.109 --baseline-exe OLD108 --exe NEW109 --out NEW_DIR
  python -B chat_api_catalog.py --candidate-version 1.0.14.110 --baseline-exe OLD109 --exe NEW110 --out NEW_DIR
  python -B chat_api_catalog.py --candidate-version 1.0.14.111 --baseline-exe OLD110 --exe NEW111 --out NEW_DIR
  python -B chat_api_catalog.py --candidate-version 1.0.14.113 --baseline-exe OLD112 --exe NEW113 --out NEW_DIR

Pass full QwenLocalChat.WinUI.exe paths from separate candidate builds. No
installed client, workspace, prompt, model, network URL or key is an input.
Only synthetic A/B credentials and loopback listeners are used. The original
ModelFixture.cs helper compiles a private stand-in. No inference is performed.
Read NEW_DIR/receipt.json. Only exit 0 plus PASS and apiCatalogVerified=true
cover the journey. Failures include the last stage, operation and failed check.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
import hashlib
import json
import os
import re
from pathlib import Path
import socketserver
import sys
import tempfile
import threading
import time
import traceback
import uuid


class CheckError(Exception):
    """Fixed diagnostic identifiers only. Wire and UI data must never reach a receipt."""


def require(ok, reason):
    if not ok:
        raise CheckError(reason)


@dataclass(frozen=True)
class Profile:
    site: str
    model: str
    max_tokens: int | None = None
    temperature: float | None = None
    stream: bool | None = None


@dataclass(frozen=True)
class Request:
    profile: Profile
    turns: tuple[str, ...]  # Explicit expected history, followed by this question.
    answer: str
    finish: str = "stop"


A = Profile("A", "private-chat-probe")
ALT = Profile("A", "catalog-secondary", 321, 0.25, True)
B = Profile("B", A.model, 192, None, False)
HOST = "127.0.0.1"
CHAT_PATH = "/v1/chat/completions"
# Each candidate has exactly one permitted predecessor. Never infer intent from the files.
BASELINES = {"1.0.14.108": "1.0.14.107", "1.0.14.109": "1.0.14.108",
             "1.0.14.110": "1.0.14.109", "1.0.14.111": "1.0.14.110",
             "1.0.14.113": "1.0.14.112"}
DISCOVERY_VERSIONS = ("1.0.14.109", "1.0.14.110", "1.0.14.111", "1.0.14.113")
ASSEMBLIES = {"QwenLocalChat.WinUI.dll", "QwenLocalChat.Core.dll"}


def parse_probe_args(parser, argv=None):
    parser.add_argument("--candidate-version", choices=tuple(BASELINES), default="1.0.14.108",
                        help="Exact version required for both candidate DLLs (default: %(default)s)")
    args = parser.parse_args(argv)
    if getattr(args, "expect_duplicate", False) and args.candidate_version != "1.0.14.108":
        parser.error("--expect-duplicate is only for the pre-fix 1.0.14.108 build")
    return args


def matches_version(identity, version):
    files = identity["assemblies"]
    return set(files) == ASSEMBLIES and all(entry["version"] == version for entry in files.values())


def verify_launches(launches, candidate):
    require([row["version"] for row in launches] == [BASELINES[candidate], candidate, candidate, candidate]
            and all(row["normalExit"] for row in launches), "incomplete_restart_journey")


def validate_paths(old, new, out, appdata):
    # Compare actual roots, never a substring such as "client", "local-chat" or "Local AI".
    require(old != new, "same_client")
    for exe in (old, new):
        validate_candidate_path(exe, out, appdata)


def validate_private_path(path, appdata):
    require(path.is_absolute() and not path.drive.startswith("\\\\"), "local_drive_required")
    reserved = (appdata / "Local AI", appdata / "Programs/Local AI", type(path)(path.anchor) / "Local AI")
    require(not any(path.is_relative_to(root) for root in reserved), "production_root")


def validate_output_path(exe, out, appdata):
    validate_private_path(out, appdata)
    require(not out.is_relative_to(exe.parent), "output_inside_payload")


def validate_candidate_path(exe, out, appdata):
    validate_private_path(exe, appdata)
    require(exe.name == "QwenLocalChat.WinUI.exe", "wrong_payload_executable")
    validate_output_path(exe, out, appdata)


def reject_installed(exe):
    require(not any(p.with_suffix(".dat").is_file() for p in exe.parent.glob("unins[0-9][0-9][0-9].exe")),
            "installed_payload_not_candidate")


def single_output(parser, args):
    # Refuse unsafe output before mkdir. Keep candidate failures in the quick/layout receipt.
    out = args.out.resolve()
    try:
        validate_output_path(args.exe.resolve(), out, Path(os.environ["LOCALAPPDATA"]).resolve())
    except CheckError as error:
        parser.error(str(error))
    return out


def single_candidate(path, out):
    exe = path.resolve(strict=True)
    validate_candidate_path(exe, out, Path(os.environ["LOCALAPPDATA"]).resolve())
    reject_installed(exe)
    return exe


def _unique(pairs):
    doc = dict(pairs)
    require(len(doc) == len(pairs), "duplicate_json_key")
    return doc


def verify_request(expected, site, authority, method, path, headers, raw, keys, forbidden):
    """Check what the receiver actually saw, including all duplicate header instances."""
    profile = expected.profile
    require(site == profile.site, "wrong_listener")
    require(method == "POST", "wrong_method")
    require(path == CHAT_PATH, "wrong_path")
    pairs = [(name.lower(), value) for name, value in headers]
    require([v for k, v in pairs if k == "host"] == [authority], "wrong_host")
    names = {"authorization", "x-api-key", "api-key", "proxy-authorization", "x-goog-api-key", "cookie"}
    wanted = ("authorization", "Bearer " + keys["A"]) if site == "A" else ("x-api-key", keys["B"])
    require([(k, v) for k, v in pairs if k in names] == [wanted], "wrong_auth")
    sensitive = (*keys.values(), *forbidden, *expected.turns)
    require(not any(token and token in value for k, v in pairs if k not in names
                    for value in (k, v) for token in sensitive), "header_leak")
    require([v.split(";", 1)[0].strip().lower() for k, v in pairs if k == "content-type"]
            == ["application/json"], "wrong_content_type")
    try:
        body = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except (ValueError, UnicodeError):
        raise CheckError("invalid_json") from None
    require(type(body) is dict, "body_shape")
    require(body.get("model") == profile.model, "wrong_model")
    messages = [dict(role=("user", "assistant")[i % 2], content=text)
                for i, text in enumerate(expected.turns)]
    require(body.get("messages") == messages, "wrong_history")
    # seed() sets stream_responses=false. ALT explicitly overrides that setting.
    require(body.get("stream") is (profile.stream is True), "wrong_stream")
    allowed = {"model", "messages", "stream"}
    if profile.max_tokens is not None:
        allowed.add("max_tokens")
        require(type(body.get("max_tokens")) is int and body["max_tokens"] == profile.max_tokens,
                "wrong_max_tokens")
    if profile.temperature is not None:
        allowed.add("temperature")
        require(type(body.get("temperature")) in (int, float) and body["temperature"] == profile.temperature,
                "wrong_temperature")
    require(set(body) == allowed, "unexpected_fields")


def hook_target(action, identifier, value):
    if action == "fixture-chat-api-key" or identifier == "ChatApiKey":
        require(action == "fixture-chat-api-key" and identifier == "ChatApiKey" and value in ("A", "B"),
                "forbidden_password_operation")
    if action == "contains" or not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", identifier):
        return None
    return identifier


def verify_owners(doc, active, owners):
    require(doc["activeId"] == active, "wrong_persisted_owner")
    require(len(doc["sessions"]) == len(owners) + 1
            and {s["id"] for s in doc["sessions"]} == {*owners, "untouched"}, "session_set_changed")


def bind_scope(scopes, tag, value):
    require(isinstance(value, str) and value.strip(), "scope_missing_" + tag)
    if tag in scopes:
        require(scopes[tag] == value, "scope_changed_" + tag)
    else:
        require(value not in scopes.values(), "scope_reused_" + tag)
        scopes[tag] = value


def verify_turns(item, expected, prefix=None):
    """Check every saved pair and its visible transcript counterpart, in order."""
    history = item.get("history") or []
    transcript = [t for t in item.get("transcript") or [] if t.get("label") in ("你", "AI")]
    if prefix is not None:
        old_history, old_transcript = prefix
        require(history[:len(old_history)] == old_history, "local_history_changed")
        require(transcript[:len(old_transcript)] == old_transcript, "local_transcript_changed")
        history, transcript = history[len(old_history):], transcript[len(old_transcript):]
    require(len(history) == 2 * len(expected), "history_count")
    require(len(transcript) == len(history), "transcript_count")
    ids = []
    for i, (scope, question, answer) in enumerate(expected):
        user, reply = history[2*i:2*i+2]
        visible_user, visible_reply = transcript[2*i:2*i+2]
        require([user.get("role"), reply.get("role")] == ["user", "assistant"], "history_role")
        require([user.get("content"), reply.get("content")] == [question, answer], "history_text")
        require(user.get("apiScopeId") == reply.get("apiScopeId") == scope, "history_scope")
        require(scope is None or not (user.get("sources") or reply.get("sources")), "unexpected_sources")
        tid = user.get("turnId")
        require(isinstance(tid, str) and tid.strip() and tid == reply.get("turnId") and tid not in ids,
                "turn_identity")
        require([visible_user.get("label"), visible_reply.get("label")] == ["你", "AI"]
                and [visible_user.get("text"), visible_reply.get("text")] == [question, answer],
                "transcript_text")
        require(visible_user.get("turnId") == visible_reply.get("turnId") == tid, "transcript_identity")
        ids.append(tid)
    return ids


def verify_local(previous, current, expected):
    prior_chats, prior_work = previous
    chats, work = current
    require(chats == expected and expected - prior_chats in (0, 1), "unexpected_local_generation")
    if chats == prior_chats:
        require(work == prior_work, "unexpected_local_prefill")
    else:
        require(work > prior_work, "missing_local_work")


def in_transcript(marker, viewport):
    # A RichTextRun marker can be a zero-width caret. Ignore sidebar and picker previews.
    return bool(marker.get("found") and viewport
                and viewport["x"] <= marker["x"] < viewport["x"] + viewport["w"]
                and marker["y"] < viewport["y"] + viewport["h"]
                and marker["y"] + marker["h"] > viewport["y"])


def stale_notice(message):
    # A repeated warning is legitimate if it was already visible on reactivation.
    return bool(re.search(r"API|连接|服务|模型|connection|service|model", message, re.I)
                and re.search(r"重选|选择|失效|不可用|已更改|已删除|已清除|已移除|不存在|"
                              r"select|choose|unavailable|removed|changed|expired|deleted|cleared", message, re.I))


class Ticket:
    def __init__(self, stage, request, hold):
        self.stage = stage
        self.request = request
        self.gate = threading.Event()
        if not hold:
            self.gate.set()
        self.row = None
        self.valid = threading.Event()
        self.sent = threading.Event()


class WireLog:
    """One shared single-use expectation for both listeners. An unexpected attempt stays fatal."""

    def __init__(self):
        self.lock = threading.RLock()
        self.pending = None
        self.rows = []
        self.failure = None

    def arm(self, stage, request, *, hold=False):
        with self.lock:
            self.healthy()
            require(self.pending is None, "overlapping_expectations")
            self.pending = Ticket(stage, request, hold)
            return self.pending

    def accept(self, site):
        with self.lock:
            ticket, self.pending = self.pending, None
            row = dict(site=site, stage=ticket.stage if ticket else "unarmed", verified=False, replied=False)
            self.rows.append(row)
            if not ticket:
                self.fail(None, "unarmed_request_" + site)
                return None
            ticket.row = row
            if ticket.request.profile.site != site:
                self.fail(ticket, "wrong_listener_" + site)
                return None
            return ticket

    def received(self, ticket):
        with self.lock:
            profile = ticket.request.profile
            ticket.row.update(verified=True, model=profile.model, auth="Bearer" if profile.site == "A" else "x-api-key",
                              messages=len(ticket.request.turns), stream=profile.stream is True,
                              max_tokens=profile.max_tokens, temperature=profile.temperature)
            ticket.valid.set()

    def responded(self, ticket):
        with self.lock:
            ticket.row["replied"] = True
            ticket.sent.set()

    def release(self, held, stage, queued):
        with self.lock:
            require(held.valid.is_set() and not held.gate.is_set(), "hold_not_active")
            follower = self.arm(stage, queued)
            held.gate.set()
            return follower

    def fail(self, ticket, reason):
        with self.lock:
            if ticket is not None and ticket.row is not None:
                ticket.row.setdefault("failure", reason)
            self.failure = self.failure or reason

    def healthy(self):
        with self.lock:
            if self.failure:
                raise CheckError(self.failure)

    def check(self, count, *, holding=False):
        with self.lock:
            self.healthy()
            require(self.pending is None and len(self.rows) == count, "missing_request_or_wrong_count")
            for index, row in enumerate(self.rows):
                require(row["verified"], "request_not_verified")
                if holding and index == count - 1:
                    require(not row["replied"], "held_reply_escaped")
                else:
                    require(row["replied"], "reply_not_sent")

    def snapshot(self):
        with self.lock:
            return [dict(row) for row in self.rows]


@contextmanager
def listener(legacy, wire, site, forbidden):
    """Reuse .107's exclusive IPv4 loopback bind, bounded body reader and silent HTTP errors."""
    stopping = threading.Event()

    class Handler(legacy.Handler):
        def __init__(self, connection, address, server, ticket):
            self.ticket = ticket
            super().__init__(connection, address, server)

        def do_POST(self):
            self.close_connection = True
            ticket = self.ticket
            verify_request(ticket.request, site, self.server.authority, self.command, self.path,
                           self.headers.items(), legacy.read_body(self), legacy.KEYS, forbidden)
            wire.received(ticket)
            # A stays open through two real settings submissions, withdrawal and requeue.
            # Release is signalled by the test, or aborted at shutdown or this hard limit.
            deadline = time.monotonic() + 120
            while not ticket.gate.wait(.1):
                if stopping.is_set():
                    return
                require(time.monotonic() < deadline, "held_reply_deadline")
            choice = dict(index=0, finish_reason=ticket.request.finish)
            message = dict(role="assistant", content=ticket.request.answer)
            if ticket.request.profile.stream:
                choice["delta"] = message
                data = ("data: " + json.dumps(dict(choices=[choice])) + "\n\ndata: [DONE]\n\n").encode()
                mime = "text/event-stream"
            else:
                choice["message"] = message
                data = json.dumps(dict(choices=[choice])).encode()
                mime = "application/json"
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)
            wire.responded(ticket)

    class Server(socketserver.ThreadingMixIn, legacy.Endpoint):
        # .107's single-threaded endpoint has one shared "current" row. Reserve a ticket
        # at accept time instead, so even a duplicate on the held port cannot hide.
        get_request = socketserver.TCPServer.get_request
        daemon_threads = False

        def process_request(self, connection, address):
            ticket = wire.accept(site)
            if ticket is None:
                self.shutdown_request(connection)
                return
            connection.settimeout(4)
            self.tickets[connection] = ticket
            super().process_request(connection, address)

        def finish_request(self, connection, address):
            ticket = self.tickets.pop(connection)
            try:
                Handler(connection, address, self, ticket)
                if not stopping.is_set():
                    require(ticket.sent.is_set(), "invalid_http_or_non_post")
            except (CheckError, legacy.ProbeError) as error:
                wire.fail(ticket, str(error))
            except Exception as error:
                wire.fail(ticket, "http_" + type(error).__name__)

        def handle_error(self, request, client_address):
            wire.fail(None, "receiver_error")

    with Server(site, []) as server:
        server.tickets = {}
        thread = threading.Thread(target=server.serve_forever, args=(.05,), daemon=True)
        thread.start()
        try:
            yield server
        finally:
            stopping.set()
            server.shutdown()
            thread.join()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def artifact(legacy, exe, version):
    identity = legacy.identity(exe)
    require(matches_version(identity, version), "expected_both_assemblies_" + version)
    return identity


def load_helpers(directory):
    # Delay all Windows-specific imports until after parsing --help.
    required = ("run.py", "chat_api.py", "operations.py", "window_layout.py",
                "fixtures/service/ModelFixture.cs", "fixtures/video-model-profiles.json")
    require(all((directory / name).is_file() for name in required), "missing_probe_helpers")
    sys.path.insert(0, str(directory))
    import chat_api as legacy
    run = legacy.run
    require(Path(legacy.__file__).resolve() == directory / "chat_api.py"
            and Path(run.__file__).resolve() == directory / "run.py" and run.HERE == directory,
            "wrong_helper_directory")
    require(run.HOOK.is_file(), "missing_release_startup_hook")
    require(legacy.HOST == HOST and legacy.CHAT_PATH == CHAT_PATH and legacy.MODEL == A.model
            and set(legacy.KEYS) == {"A", "B"} and legacy.KEYS["A"] != legacy.KEYS["B"],
            "incompatible_107_contract")
    for profile in run.get(directory / "fixtures/video-model-profiles.json")["profiles"]:
        workflow = Path(profile["WorkflowPath"])
        require(not workflow.is_absolute() and ".." not in workflow.parts
                and (directory.parents[2] / workflow).is_file(), "missing_project_workflow_for_run_py")
    return legacy


def validate_fixture(client, root, run):
    env = client.launch_env
    for key, path in (("LOCAL_AI_FRAME_TEST", root), ("LOCAL_AI_USER_ROOT", root),
                      ("QWEN_LOCAL_CHAT_ROOT", root / "local-chat"),
                      ("MODEL_SERVICE_CONFIG_PATH", root / "runtime/model-service.json"),
                      ("DOTNET_STARTUP_HOOKS", run.HOOK)):
        require(Path(env[key]).resolve() == path, "incorrect_fixture_" + key)
    require(env["LOCAL_AI_RELEASE_TEST"] == "0" and env["NO_PROXY"] == HOST, "release_or_proxy_override")
    require(not any(name.upper() in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY") for name in env),
            "proxy_in_fixture")
    profiles = run.get(root / "runtime/model-profiles.json")
    require(profiles["default_id"] == "qwen-local"
            and profiles["profiles"][0]["service"]["parallel_slots"] == 1, "expected_one_fixture_slot")
    for folder in (root / "local-chat/data", root / "runtime"):
        require(folder.resolve() == folder and folder.is_relative_to(root), "fixture_redirected")


def fingerprint_scope(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16] if value else None


def read_cipher(root, keys):
    # The store is owned by the real clients. Never decrypt or rewrite it from Python.
    path = root / "local-chat/data/chat-api.bin"
    require(path.is_file() and path.resolve() == path, "missing_private_api_store")
    data = path.read_bytes()
    require(data and not any(k.encode(enc) in data for k in keys for enc in ("utf-8", "utf-16-le")),
            "private_store_empty_or_plaintext")
    return hashlib.sha256(data).hexdigest()


# Distinct answers let the UI, HTTP and saved-history checks disagree independently.
ORIGINAL = ("把蓝线留在左边。", "蓝线留在左边。")
FOLLOW = ("刚才说的是哪边？", "刚才说的是左边。")
SIBLING = ("请标好橙色插头。", "橙色插头已标好。")
RETURN = ("把白线接到底部。", "白线已接到底部。")
OTHER = ("记录绿色指示灯。", "已记录绿灯。")
HELD = ("白线放在哪里？", "白线在底部。")
CANCELLED = "这条排队的消息要撤回。"
QUEUED = ("刚记录了哪种灯？", "刚记录的是绿灯。")
RESTORED = ("再说一次灯的颜色。", "重开后仍是绿色。")
SHARED = ("记录灰色卡片。", "灰卡已记下。")
REPLACEMENT = ("记录红色标签。", "红色标签已登记。")
STALE = ("检验旧连接的草稿。", "已明确选用新连接。")
LAST = ("只检查橙色插头。", "橙色插头复查完毕。")
PROFILES = {"A": A, "A2": ALT, "B": B, "new-B": B}
INPUT = "MessageInput"
SERVICE, MODEL, PRESET, STREAM = ("ChatApiServicePicker", "ChatApiModelPicker",
                                  "ChatApiPresetBox", "ChatApiStream")
TEXT = {"ChatApiName", "ChatApiAddress", "ChatApiModel", "ChatApiMaxTokens", "ChatApiTemperature", INPUT}
B_NAME = "Catalog B"


class Journey:
    def __init__(self, legacy, client, local, services, settings, wire, report, candidate):
        self.baseline_version, self.candidate_version = BASELINES[candidate], candidate
        self.old_tag = self.baseline_version.rsplit(".", 1)[-1]
        self.new_tag = self.candidate_version.rsplit(".", 1)[-1]
        self.api, self.run, self.c = legacy, legacy.run, client
        self.root, self.local, self.services = client.dir, local, services
        self.settings, self.wire, self.report = settings, wire, report
        self.profiles = {path: self.run.get(path) for path in
                         (self.root / "runtime" / name for name in
                          ("model-service.json", "model-profiles.json", "video-model-profiles.json"))}
        self.active = "A"
        self.second = None
        self.stale_draft = False
        self.scopes = {}
        self.selected = {"A": None}
        self.history = {"A": []}
        self.turn_ids = {}
        self.prefix = None
        self.local_work = (0, 0)
        self.local_expected = self.sent = 0

    def stage(self, name):
        self.report.update(stage=name, operation="enter")
        self.write()

    def write(self):
        self.report["requests"] = self.wire.snapshot()
        self.run.put(self.root.parent / "receipt.json", self.report)

    def wait(self, test, reason, seconds=8):
        self.report["operation"] = reason
        progress_at = time.monotonic() + 1

        def guarded():
            nonlocal progress_at
            if time.monotonic() >= progress_at:
                self.write()  # Preserve the exact unmet condition if a supervisor stops a hung run.
                progress_at = float("inf")
            self.wire.healthy()
            require(self.local.poll() is None, "fixture_exited")
            return test()
        self.api.wait(guarded, reason, seconds)

    def owner(self):
        return self.c.req("selected", "SessionPicker")["id"]

    def item(self, owner):
        return self.api.chat(self.api.sessions(self.root), owner)

    def checkpoint(self, name, *, holding=False, closed=False, drained=False, draft=""):
        self.report["operation"] = "checkpoint_" + name
        self.wire.check(self.sent, holding=holding)
        if not drained:
            require(self.local.poll() is None, "fixture_exited")
        counts = self.api.local_counts(self.root, self.report["local"])
        verify_local(self.local_work, counts, self.local_expected)
        self.local_work = counts
        self.api.protected(self.root, self.settings, self.profiles, self.local_expected)
        require((self.root / self.api.OLD_FILE).read_text(encoding="utf-8") == self.api.OLD_BODY,
                "local_file_changed")
        doc = self.api.sessions(self.root)
        verify_owners(doc, self.active, self.history)
        if not closed:
            require(self.owner() == self.active, "wrong_visible_owner")
            require(self.text(INPUT) == draft, "wrong_visible_draft")
        by_owner = {}
        for owner, turns in self.history.items():
            item = self.api.chat(doc, owner)
            tag = self.selected[owner]
            require(item.get("apiScopeId") == self.scopes.get(tag), "wrong_session_scope")
            ids = verify_turns(item, turns, self.prefix if owner == "A" else None)
            old = self.turn_ids.get(owner, [])
            require(ids[:len(old)] == old, "committed_turn_id_changed")
            self.turn_ids[owner] = ids
            require((item.get("draftInput") or "") == (draft if owner == self.active else self.saved_draft(owner)),
                    "wrong_persisted_draft")
            require(not item.get("pendingRecoveries"), "unexpected_recovered_submission")
            by_owner["first" if owner == "A" else "second"] = dict(
                scope=tag, pairs=len(turns), hasDraft=bool(item.get("draftInput")))
        require(not self.api.chat(doc, "untouched").get("history"), "untouched_chat_received_reply")
        self.report["scopes"] = {tag: fingerprint_scope(value) for tag, value in self.scopes.items()}
        self.report["checks"].append(dict(stage=name, active="first" if self.active == "A" else "second",
                                          sessions=by_owner, apiRequests=self.sent, localChats=counts[0],
                                          localWork=counts[1], held=holding))
        self.write()

    def saved_draft(self, owner):
        return STALE[0] if owner == self.second and self.stale_draft else ""

    def launch(self, exe, version, *, draft="", answer=None):
        self.report["operation"] = "private_start_" + version
        self.c.exe = exe
        validate_fixture(self.c, self.root, self.run)
        for filename in ("request.json", "req.tmp", "reply.json", "reply.tmp", "error.txt"):
            require(not (self.root / filename).exists(), "leftover_hook_exchange")
        self.c.start()
        pid = self.run.proc.GetProcessId(self.c.process)
        hwnd = self.c.hwnd
        require(Path(self.run.proc.GetModuleFileNameEx(self.c.process, 0)).resolve() == exe,
                "wrong_process_image")
        require(hwnd in self.c.desk.EnumDesktopWindows()
                and self.run.proc.GetWindowThreadProcessId(hwnd)[1] == pid
                and self.run.gui.GetClassName(hwnd) == "WinUIDesktopWin32WindowClass",
                "wrong_private_window")
        self.report["launches"].append(dict(version=version, pid=pid, hwnd=hwnd, normalExit=False))
        self.report["operation"] = "workspace_ready"
        self.api.wait_for_workspace(self.c)
        self.c.resize(1110, 810)
        self.wait(lambda: INPUT in self.api.bounds(self.c) and self.owner() == self.active
                  and self.text(INPUT) == draft and (not answer or self.contains(answer)),
                  "restored_owner_draft_or_answer", 15)
        require(self.c.req("foreground-test-window")["hwnd"] == hwnd, "hook_not_on_launched_window")

    def close(self):
        self.report["operation"] = "normal_close_keep_fixture"
        self.c.ensure_running()
        require(self.c.hwnd in self.c.desk.EnumDesktopWindows()
                and self.run.proc.GetWindowThreadProcessId(self.c.hwnd)[1] == self.run.proc.GetProcessId(self.c.process),
                "close_window_owner_changed")
        self.api.normal_close(self.c)
        self.report["launches"][-1]["normalExit"] = True

    def contains(self, answer):
        return self.c.req("contains", answer)["contains"]

    def visible_reply(self, answer):
        marker = self.c.req("text-bounds", "", answer)
        viewport = self.c.req("rects")["bounds"].get("TranscriptList")
        require(viewport, "missing_transcript_view")
        return in_transcript(marker, viewport)

    def text(self, identifier):
        require(identifier in TEXT, "unsupported_text_read")
        return self.c.req("value", identifier)["value"]

    def verify_visible_owner(self, expected, other):
        if not self.visible_reply(expected):
            self.c.req("scroll-transcript-bottom")
            self.wait(lambda: self.visible_reply(expected), "owner_reply_not_in_transcript")
        require(not self.visible_reply(other), "other_chat_reply_in_transcript")

    def enter(self, identifier, value, *, replace=""):
        require(identifier in TEXT, "unsupported_text_write")
        self.report["operation"] = "set_" + identifier
        if identifier == INPUT:
            require(self.text(INPUT) in (replace, value), "unrelated_draft")
        else:
            info = self.c.info(identifier)
            require(info["control"] == "TextBox" and info["enabled"] and not info["readOnly"],
                    "not_editable_" + identifier)
        self.c.set_value(identifier, value)
        self.wait(lambda: self.text(identifier) == value, "not_applied_" + identifier)

    def click(self, identifier):
        self.report["operation"] = "click_" + identifier
        self.api.click(self.c, identifier)

    def switch(self, owner, draft="", answer=None):
        self.report["operation"] = "switch_session"
        self.c.select("SessionPicker", owner)
        self.wait(lambda: self.owner() == owner and self.text(INPUT) == draft
                  and (not answer or self.contains(answer)), "selected_session_draft_or_answer")
        self.active = owner

    def open(self, *, settings=False):
        self.report["operation"] = "open_settings" if settings else "open_menu"
        if settings:
            self.click("SettingsButton")
            self.click("ChatApiOpen")
        else:
            self.click("MoreActionsButton")
            self.c.expose_chat_menu_item("ChatApiMenu")
            self.click("ChatApiMenu")
        self.wait(lambda: {"ChatApiEditor", "ChatApiCancel", "ChatApiNewService"}
                  <= self.api.bounds(self.c).keys(), "catalog_editor_missing")
        self.api.status(self.c)

    def pick(self, identifier, index):
        self.report["operation"] = f"select_{identifier}_{index}"
        tag = str(index)
        if self.c.req("selected", identifier)["id"] != tag:
            info = self.c.info(identifier)
            require(info["control"] == "ComboBox" and info["enabled"], "picker_disabled_" + identifier)
            self.c.select(identifier, tag)
            self.wait(lambda: self.c.req("selected", identifier)["id"] == tag,
                      f"picker_not_selected_{identifier}_{index}")

    def fields(self, profile):
        """Read back without changing the selection. A reopened editor must choose the right scope itself."""
        server = self.services[profile.site]
        self.report["operation"] = "read_saved_target_" + profile.site
        for identifier, expected in ((SERVICE, int(profile.site == "B")), (MODEL, int(profile == ALT)),
                                     (PRESET, 6 if profile.site == "B" else 0),
                                     (STREAM, {None: 0, True: 1, False: 2}[profile.stream])):
            require(self.c.req("selected", identifier)["id"] == str(expected), "wrong_selection_" + identifier)
        require(self.text("ChatApiAddress").rstrip("/") == server.address + "/chat/completions",
                "wrong_editor_address")
        require(self.text("ChatApiModel") == profile.model, "wrong_editor_model")
        require(self.text("ChatApiMaxTokens").strip() == (str(profile.max_tokens) if profile.max_tokens else ""),
                "wrong_editor_max_tokens")
        temperature = self.text("ChatApiTemperature").strip()
        require((not temperature if profile.temperature is None else
                 bool(temperature) and float(temperature) == profile.temperature), "wrong_editor_temperature")
        if profile.site == "B":
            require(self.text("ChatApiName") == B_NAME, "wrong_service_name")
        self.api.status(self.c)

    def choose(self, profile):
        self.pick(SERVICE, int(profile.site == "B"))
        self.pick(MODEL, int(profile == ALT))
        self.fields(profile)

    def finish(self, tag, button="ChatApiApply"):
        self.report["operation"] = "finish_" + button
        self.api.done(self.c, button)
        require(self.owner() == self.active, "editor_switched_owner")
        value = self.item(self.active).get("apiScopeId")
        if tag is None:
            require(value is None, "local_switch_not_persisted")
        else:
            bind_scope(self.scopes, tag, value)
        self.selected[self.active] = tag

    def cancel(self):
        self.click("ChatApiCancel")
        self.wait(lambda: not {"ChatApiAddress", "ChatApiEditor", "CloseSettingsButton"}
                  .intersection(self.api.bounds(self.c)), "editor_not_dismissed")

    def options(self, profile):
        self.enter("ChatApiMaxTokens", str(profile.max_tokens))
        self.enter("ChatApiTemperature", "" if profile.temperature is None else str(profile.temperature))
        self.pick(STREAM, 1 if profile.stream else 2)

    def cipher(self):
        return read_cipher(self.root, self.api.KEYS.values())


    def label(self):
        return self.c.info("SendButton")["accessibleName"] or ""

    def ready(self, profile, question):
        self.report["operation"] = "check_recipient_before_send"
        require(self.owner() == self.active and self.text(INPUT) == question, "wrong_submission_owner_or_draft")

        def hit():
            view = self.c.req("rects")
            box = view["bounds"].get("SendButton")
            if not box or not self.c.info("SendButton")["enabled"]:
                return False
            x, y = box["x"] + box["w"] / 2, box["y"] + box["h"] / 2
            return (0 <= x < view["width"] and 0 <= y < view["height"]
                    and self.c.req("hit-test-point", "SendButton", f"{x:.3f},{y:.3f}")["ownsFirst"])
        self.wait(hit, "send_obscured_or_disabled")
        require(("API" in self.label()) == (profile is not None), "wrong_send_label")
        if profile is not None:
            shown = self.c.info("ComposerModelButton")
            caption = " ".join(shown.get(field) or "" for field in ("accessibleName", "tooltip", "itemStatus"))
            require(profile.model in caption and (self.services[profile.site].authority in caption
                    or profile.site == "B" and B_NAME in caption), "wrong_displayed_recipient")

    def complete(self, answer, *, api=True):
        def finished():
            label = self.label()
            return (label and label not in ("停止生成", "Stop generating", "取消排队", "Cancel queue")
                    and ("API" in label) == api and self.owner() == self.active
                    and self.text(INPUT) == "" and self.contains(answer))
        self.wait(finished, "answer_or_idle_state_missing", 20)

    def record(self, owner, pair):
        tag = self.selected[owner]
        self.history[owner].append((self.scopes[tag] if tag else None, *pair))

    def ask(self, name, tag, pair, prior=()):
        self.stage(name)
        require(self.selected[self.active] == tag, "unexpected_selected_profile")
        profile = PROFILES[tag]
        self.enter(INPUT, pair[0])
        self.ready(profile, pair[0])
        ticket = self.wire.arm(name, Request(profile, (*prior, pair[0]), pair[1]))
        self.c.click("SendButton")
        self.wait(ticket.valid.is_set, "no_matching_api_request", 15)
        self.wait(ticket.sent.is_set, "response_not_written")
        self.sent += 1
        self.complete(pair[1])
        self.record(self.active, pair)
        self.checkpoint(name)

    def baseline(self, exe):
        self.stage(f"{self.old_tag}-local-control")
        self.launch(exe, self.baseline_version, draft=self.api.LOCAL_FIRST)
        require("ChatAttachmentsHost" in self.api.bounds(self.c), "missing_legacy_attachment")
        self.api.send(self.c, self.api.LOCAL_FIRST, "private-window-ok")
        self.local_expected = 1
        item = self.item("A")
        old_history = item["history"]
        old_transcript = [t for t in item["transcript"] if t["label"] in ("你", "AI")]
        require(len(old_history) == len(old_transcript) == 4
                and not any(m.get("apiScopeId") for m in old_history), "legacy_local_prefix")
        self.prefix = (old_history, old_transcript)
        self.checkpoint(f"{self.old_tag}-local-file-and-history")

        self.stage(f"{self.old_tag}-save-A")
        self.api.editor(self.c)
        endpoint = self.services["A"]
        self.api.address(self.c, endpoint)
        self.api.save(self.c, endpoint)  # The original hook accepts only fixture A or B.
        bind_scope(self.scopes, "A", self.item("A").get("apiScopeId"))
        self.selected["A"] = "A"
        self.checkpoint(f"{self.old_tag}-saved-A-without-request")
        self.ask(f"{self.old_tag}-first-A", "A", ORIGINAL)
        self.close()
        self.checkpoint(f"{self.old_tag}-normal-exit", closed=True)
        self.report["legacyCipherSha256"] = self.cipher()

    def upgrade(self, exe):
        self.stage(f"{self.new_tag}-restore-{self.old_tag}")
        self.launch(exe, self.candidate_version, answer=ORIGINAL[1])
        self.checkpoint(f"{self.new_tag}-original-owner-and-scope")
        self.open()
        self.fields(A)
        self.cancel()
        # Do not reapply, re-enter the key or generate a new scope before this request.
        self.ask(f"{self.new_tag}-follow-{self.old_tag}-A", "A", FOLLOW, ORIGINAL)
        require(self.cipher() == self.report["legacyCipherSha256"], "legacy_store_rewritten_on_read")
        self.report["legacyCipherUnchangedThroughFollowup"] = True

        self.stage(f"{self.new_tag}-add-sibling")
        self.open()
        self.fields(A)
        self.click("ChatApiAddModel")
        self.enter("ChatApiModel", ALT.model)
        self.options(ALT)
        self.finish("A2")
        require(self.cipher() != self.report["legacyCipherSha256"], "catalog_add_not_persisted")
        self.checkpoint(f"{self.new_tag}-add-sibling-no-send")
        self.ask(f"{self.new_tag}-first-A2", "A2", SIBLING)
        self.stage(f"{self.new_tag}-select-original")
        self.open()
        self.fields(ALT)
        self.choose(A)
        self.finish("A")
        self.ask(f"{self.new_tag}-A-after-scope-gap", "A", RETURN)

    def new_chat(self):
        self.stage(f"{self.new_tag}-new-chat-local")
        self.c.click("NewSessionButton")
        self.wait(lambda: self.owner() not in (None, "", "A", "untouched")
                  and self.text(INPUT) == "", "new_session_identity")
        self.second = self.active = self.owner()
        self.history[self.second] = []
        self.selected[self.second] = None
        self.checkpoint(f"{self.new_tag}-new-chat-default-local")
        pair = (self.api.LOCAL_LAST, "private-window-return-ok")
        self.run.put(self.root / "private-advice-response.json",
                     dict(choices=[dict(message=dict(role="assistant", content=pair[1]), finish_reason="stop")]))
        self.enter(INPUT, pair[0])
        self.ready(None, pair[0])
        self.local_label = self.label()
        require(self.local_label, "missing_local_send_label")
        self.c.click("SendButton")
        self.complete(pair[1], api=False)
        self.local_expected += 1
        self.record(self.second, pair)
        self.checkpoint(f"{self.new_tag}-local-only-request")

    def add_b(self, tag, pair, *, reject_missing=False):
        self.stage(f"{self.new_tag}-create-{tag}")
        self.enter(INPUT, pair[0])
        self.open(settings=reject_missing)
        self.click("ChatApiNewService")
        self.wait(lambda: {"ChatApiKey", PRESET, STREAM, "ChatApiApply"} <= self.api.bounds(self.c).keys(),
                  "missing_new_service_form")
        self.pick(PRESET, 6)
        self.enter("ChatApiName", B_NAME)
        self.enter("ChatApiAddress", self.services["B"].address)
        self.enter("ChatApiModel", B.model)
        self.options(B)
        if reject_missing:
            before = self.cipher()
            status = self.api.status(self.c)
            self.click("ChatApiApply")

            def needs_key():
                if "ChatApiKey" not in self.api.bounds(self.c):
                    return False
                message = self.api.status(self.c)
                return (message != status and re.search(r"API\s*key|密钥|秘钥", message, re.I)
                        and re.search(r"请.*[填输]|需要|必须|提供|enter|provide|required|missing", message, re.I))

            self.wait(needs_key, "missing_key_not_rejected")
            require(self.item(self.active).get("apiScopeId") is None and self.cipher() == before
                    and self.text(INPUT) == pair[0], "empty_key_replaced_connection_or_draft")
            self.wire.check(self.sent)
            self.report["rejectedMissingBKey"] = True
        require(self.text("ChatApiAddress") == self.services["B"].address
                and self.text("ChatApiModel") == B.model and self.c.req("selected", PRESET)["id"] == "6",
                "unsafe_B_form_target")
        require(self.c.req("fixture-chat-api-key", "ChatApiKey", "B") is True, "fixture_B_write")
        self.finish(tag)
        self.checkpoint(f"{self.new_tag}-saved-{tag}-no-send", draft=pair[0])
        self.ask(f"{self.new_tag}-first-{tag}", tag, pair)

    def reject_queued_change(self, before, *, remove):
        stage = f"{self.new_tag}-queued-B-delete-refused" if remove else f"{self.new_tag}-queued-B-switch-to-A2-refused"
        self.stage(stage)
        require(self.active == self.second and self.selected[self.active] == "B", "wrong_queued_target")
        self.open()
        self.fields(B)
        if remove:
            self.click("ChatApiForget")
            self.wait(lambda: {"ChatApiConfirmText", "ChatApiConfirmForget", "ChatApiKeep"}
                      <= self.api.bounds(self.c).keys(), "missing_queued_delete_confirmation")
            confirm = self.c.req("value", "ChatApiConfirmText")["value"]
            require(B_NAME in confirm and self.services["B"].authority in confirm, "wrong_queued_delete_target")
        else:
            self.choose(ALT)
        previous = self.api.status(self.c)
        # Submit through the actual action. Do not use done(), which dismisses the
        # editor on a status change and could conceal a rejection for another reason.
        self.click("ChatApiConfirmForget" if remove else "ChatApiApply")

        def blocked():
            ids = self.api.bounds(self.c)
            if "ChatApiEditor" not in ids or "ChatApiConfirmForget" in ids:
                return False
            message = self.api.status(self.c)
            return (message != previous and re.search(r"请求|排队|request|queue", message, re.I)
                    and re.search(r"请等|等待|停止|完成|wait|stop|finish", message, re.I))

        self.wait(blocked, "queued_change_not_refused")
        require(self.cipher() == before and self.item(self.second).get("apiScopeId") == self.scopes["B"],
                "queued_change_modified_connection")
        self.cancel()
        self.wait(lambda: self.label() in ("取消排队", "Cancel queue") and not self.text(INPUT),
                  "queued_turn_lost_after_rejection")
        require(self.cipher() == before, "catalog_changed_on_dismiss")
        self.checkpoint(stage, holding=True)

    def queues(self):
        self.stage(f"{self.new_tag}-hold-A")
        self.switch("A", answer=RETURN[1])
        self.enter(INPUT, HELD[0])
        self.ready(A, HELD[0])
        held = self.wire.arm(f"{self.new_tag}-hold-A", Request(A, (*RETURN, HELD[0]), HELD[1]), hold=True)
        self.c.click("SendButton")
        self.wait(held.valid.is_set, "held_A_request_never_arrived", 15)
        self.sent += 1
        self.wait(lambda: self.label() in ("停止生成", "Stop generating"), "held_A_not_running")
        self.stage(f"{self.new_tag}-queue-B-cancel")
        self.switch(self.second, answer=OTHER[1])

        def enqueue(text):
            self.enter(INPUT, text)
            self.ready(B, text)
            self.c.click("SendButton")
            self.wait(lambda: self.text(INPUT) == "" and self.label() in ("取消排队", "Cancel queue"),
                      "second_chat_not_queued")
            self.checkpoint(self.report["stage"], holding=True)

        before = self.cipher()
        enqueue(CANCELLED)
        self.reject_queued_change(before, remove=False)
        self.stage(f"{self.new_tag}-withdraw-B-after-refused-switch")
        self.c.click("SendButton")
        self.wait(lambda: self.text(INPUT) == CANCELLED and "API" in self.label(),
                  "cancel_did_not_restore_B_draft")
        self.checkpoint(f"{self.new_tag}-cancelled-B-no-call", holding=True, draft=CANCELLED)
        self.enter(INPUT, "", replace=CANCELLED)
        self.stage(f"{self.new_tag}-requeue-different-B-prompt")
        enqueue(QUEUED[0])
        self.reject_queued_change(before, remove=True)
        self.switch("A")
        self.wait(lambda: self.label() in ("停止生成", "Stop generating"), "cancel_stopped_wrong_owner")
        self.checkpoint(f"{self.new_tag}-A-still-running-B-still-queued", holding=True)
        self.stage(f"{self.new_tag}-B-dequeues-while-A-selected")
        follower = self.wire.release(held, f"{self.new_tag}-dequeued-B", Request(B, (*OTHER, QUEUED[0]), QUEUED[1]))
        self.wait(held.sent.is_set, "held_A_reply_not_sent")
        self.wait(follower.sent.is_set, "queued_B_missing_or_not_answered", 15)
        self.sent += 1
        self.complete(HELD[1])
        self.verify_visible_owner(HELD[1], QUEUED[1])
        self.record("A", HELD)
        self.switch(self.second, answer=QUEUED[1])
        self.complete(QUEUED[1])
        self.verify_visible_owner(QUEUED[1], HELD[1])
        self.record(self.second, QUEUED)
        require(self.cipher() == before, "queued_changes_reached_catalog")
        self.checkpoint(f"{self.new_tag}-queue-owners-and-exact-history")
        self.close()
        self.checkpoint(f"{self.new_tag}-queue-normal-exit", closed=True)

    def replace_service(self, exe):
        self.stage(f"{self.new_tag}-reopen-two-services")
        self.launch(exe, self.candidate_version, answer=QUEUED[1])
        self.checkpoint(f"{self.new_tag}-restored-two-scopes")
        self.open()
        self.fields(B)
        self.cancel()
        self.ask(f"{self.new_tag}-reopened-B-history", "B", RESTORED, OTHER + QUEUED)
        self.enter(INPUT, STALE[0])
        self.stale_draft = True
        self.switch("A", answer=HELD[1])
        self.checkpoint(f"{self.new_tag}-kept-other-draft")
        self.open()
        self.fields(A)
        self.choose(B)
        self.finish("B")
        # Same B scope as the other chat, but none of that chat's history.
        self.ask(f"{self.new_tag}-same-B-other-chat", "B", SHARED)

        self.stage(f"{self.new_tag}-keep-B")
        before = self.cipher()
        self.open()
        self.fields(B)
        require("ChatApiConfirmForget" not in self.api.bounds(self.c), "stale_delete_confirmation")
        self.click("ChatApiForget")
        self.wait(lambda: {"ChatApiConfirmForget", "ChatApiKeep"} <= self.api.bounds(self.c).keys(),
                  "missing_delete_confirmation")
        self.click("ChatApiKeep")
        self.wait(lambda: "ChatApiConfirmForget" not in self.api.bounds(self.c), "keep_did_not_cancel")
        self.fields(B)
        self.cancel()
        require(self.cipher() == before, "cancel_changed_catalog")
        self.checkpoint(f"{self.new_tag}-keep-B-no-change")

        self.stage(f"{self.new_tag}-delete-B")
        self.open()
        self.fields(B)
        self.click("ChatApiForget")
        self.api.done(self.c, "ChatApiConfirmForget")
        require(self.cipher() != before, "delete_did_not_change_catalog")
        # Only the initiating chat returns to local. The other chat retains the
        # invalid scope, even when B is recreated with identical settings and key.
        require(self.item("A").get("apiScopeId") is None, "initiator_not_local_after_delete")
        self.wait(lambda: self.label() == self.local_label, "local_send_label_missing_after_delete")
        self.selected["A"] = None
        self.checkpoint(f"{self.new_tag}-B-removed-other-chat-unresolved")
        self.add_b("new-B", REPLACEMENT)
        self.stage(f"{self.new_tag}-explicit-local")
        self.open()
        self.fields(B)
        self.finish(None, "ChatApiLocal")
        require("API" not in self.label(), "local_label_not_restored")
        self.checkpoint(f"{self.new_tag}-first-back-to-local")
        self.switch(self.second, draft=STALE[0], answer=RESTORED[1])
        self.refuse_stale(f"{self.new_tag}-old-B-same-name-must-not-send")
        self.close()
        self.checkpoint(f"{self.new_tag}-stale-draft-saved", closed=True, draft=STALE[0])

    def refuse_stale(self, name):
        self.stage(name)
        self.checkpoint(name + "-before", draft=STALE[0])
        require(self.scopes["B"] != self.scopes["new-B"], "replaced_scope_reused")
        if self.c.info("SendButton")["enabled"]:
            # No listener is armed. Even an attempted request will fail this or a later checkpoint.
            self.c.click("SendButton")

            def refused():
                ids = self.api.bounds(self.c)
                if "ChatApiEditor" in ids:
                    return True
                if "ChatWorkspaceStatus" not in ids:
                    return False
                message = self.c.req("value", "ChatWorkspaceStatus")["value"]
                require(not any(key in message for key in self.api.KEYS.values()), "credential_in_notice")
                return stale_notice(message)
            self.wait(refused, "no_feedback_for_expired_scope")
            if "ChatApiEditor" in self.api.bounds(self.c):
                self.cancel()
        self.checkpoint(name + "-after", draft=STALE[0])

    def reopen(self, exe):
        self.stage(f"{self.new_tag}-reopen-expired-B")
        self.launch(exe, self.candidate_version, draft=STALE[0], answer=RESTORED[1])
        self.refuse_stale(f"{self.new_tag}-expired-scope-still-blocked")
        self.open()
        self.choose(B)
        self.finish("new-B")
        self.checkpoint(f"{self.new_tag}-reselected-B-draft-intact", draft=STALE[0])
        self.stale_draft = False
        self.ask(f"{self.new_tag}-explicit-new-B-only", "new-B", STALE)
        self.stage(f"{self.new_tag}-reopen-local-and-sibling")
        self.switch("A", answer=REPLACEMENT[1])
        require("API" not in self.label(), "explicit_local_lost_on_restart")
        self.checkpoint(f"{self.new_tag}-confirm-local-after-restart")
        self.open()
        self.choose(ALT)
        self.click("ChatApiRemoveModel")
        self.wait(lambda: "ChatApiConfirmForget" in self.api.bounds(self.c), "missing_remove_model_confirmation")
        self.click("ChatApiKeep")
        self.wait(lambda: "ChatApiConfirmForget" not in self.api.bounds(self.c), "model_keep_failed")
        self.fields(ALT)
        self.finish("A2")
        self.ask(f"{self.new_tag}-unchanged-A2-after-B-replacement", "A2", LAST)
        self.close()
        self.checkpoint(f"{self.new_tag}-final-normal-exit", closed=True)


def exercise(args, root, legacy, wire, report):
    run = legacy.run
    name = "PrivateCatalog" + uuid.uuid4().hex

    class CatalogClient(legacy.PrivateClient):
        def req(self, action, id="", value=None):
            target = hook_target(action, id, value)
            try:
                return super().req(action, id, value)
            except Exception:
                report["hookFailure"] = dict(action=action, control=target)
                raise

    with ExitStack() as stack:
        desktop = run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)
        stack.callback(run.close_desktop, desktop)
        client = CatalogClient(args.baseline_exe, root, False, desktop=(name, desktop))
        client.prepare_fixture()
        validate_fixture(client, root, run)
        settings = legacy.seed(root)
        require(not settings["stream_responses"], "expected_non_streaming_global_default")
        local = stack.enter_context(legacy.local_fixture(root, report["local"]))
        forbidden = (legacy.LOCAL_FIRST, legacy.LOCAL_LAST, legacy.OLD_FILE, legacy.OLD_BODY, legacy.OLD_REPLY,
                     legacy.OLD_QUESTION, legacy.SIBLING, legacy.RULE, legacy.MEMORY_ID, CANCELLED)
        services = {site: stack.enter_context(listener(legacy, wire, site, forbidden)) for site in ("A", "B")}
        require(len({s.server_address[1] for s in services.values()} | {
            run.get(root / "runtime/model-service.json")["port"]}) == 3, "listener_collision")
        report["listeners"] = {site: server.authority for site, server in services.items()}
        stack.callback(client.stop)
        check = Journey(legacy, client, local, services, settings, wire, report, args.candidate_version)
        check.baseline(args.baseline_exe)
        check.upgrade(args.exe)
        check.new_chat()
        check.add_b("B", OTHER, reject_missing=True)
        check.queues()
        check.replace_service(args.exe)
        check.reopen(args.exe)
        check.stage("drain-listeners-and-fixture")
    check.checkpoint("drained", closed=True, drained=True)
    require([row["site"] for row in wire.snapshot()] == list("AAAABABBBBBA"), "final_request_order")
    require(report["local"]["released"] and report["local"]["generations"] == 2
            and report["local"]["noKey"] is True, "local_fixture_or_identity")
    verify_launches(report["launches"], args.candidate_version)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--baseline-exe", required=True, type=Path,
                        help="isolated predecessor for --candidate-version (e.g. .110 for .111)")
    parser.add_argument("--exe", required=True, type=Path, help="isolated candidate matching --candidate-version")
    parser.add_argument("--out", required=True, type=Path, help="new isolated evidence directory, must not exist")
    parser.add_argument("--probe-dir", type=Path, default=Path(__file__).resolve().parent,
                        help="WorkspaceWindowProbe with .107 helpers and a built hook (default: script directory)")
    args = parse_probe_args(parser)
    candidate = args.candidate_version
    baseline = BASELINES[candidate]
    old_tag, new_tag = baseline.rsplit(".", 1)[-1], candidate.rsplit(".", 1)[-1]
    wire = WireLog()
    report = dict(status="RUNNING", apiCatalogVerified=False, stage="preflight",
                  expectedBaselineVersion=baseline, expectedCandidateVersion=candidate,
                  operation="paths", launches=[], local={}, checks=[], requests=[])
    receipt = legacy = None
    try:
        report["operation"] = f"locate_baseline_{old_tag}"
        args.baseline_exe = args.baseline_exe.resolve(strict=True)
        report["operation"] = f"locate_candidate_{new_tag}"
        args.exe = args.exe.resolve(strict=True)
        report["operation"] = "validate_private_paths"
        args.out = args.out.resolve()
        validate_paths(args.baseline_exe, args.exe, args.out, Path(os.environ["LOCALAPPDATA"]).resolve())
        for exe in (args.baseline_exe, args.exe):
            reject_installed(exe)
        report["operation"] = "create_unused_output_path"
        args.out.mkdir(parents=True, exist_ok=False)
        receipt = args.out / "receipt.json"
        report["operation"] = "load_probe_helpers"
        legacy = load_helpers(args.probe_dir.resolve(strict=True))
        report["operation"] = f"verify_baseline_{old_tag}"
        report["baseline"] = artifact(legacy, args.baseline_exe, baseline)
        report["operation"] = f"verify_candidate_{new_tag}"
        report["target"] = artifact(legacy, args.exe, candidate)
        files = [Path(__file__).resolve(), legacy.run.HOOK, Path(legacy.__file__), Path(legacy.run.__file__),
                 legacy.run.HERE / "fixtures/service/ModelFixture.cs"]
        report["probes"] = {path.name: digest(path) for path in files}
        report.update(stage="private-fixture", operation="create")
        legacy.run.put(receipt, report)
        with tempfile.TemporaryDirectory(prefix="private-", dir=args.out) as folder:
            root = Path(folder).resolve(strict=True)
            require(root.parent == args.out, "unsafe_private_root")
            exercise(args, root, legacy, wire, report)
        report.update(stage="artifact-recheck", operation="hashes")
        require(artifact(legacy, args.baseline_exe, baseline) == report["baseline"]
                and artifact(legacy, args.exe, candidate) == report["target"]
                and {path.name: digest(path) for path in files} == report["probes"], "inputs_changed_during_run")
        report.update(status="PASS", stage="complete", operation="complete", apiCatalogVerified=True)
    except (Exception, KeyboardInterrupt) as error:
        safe = isinstance(error, CheckError) or (legacy is not None and isinstance(error, legacy.ProbeError))
        report.update(status="FAIL", reason=wire.failure or (str(error) if safe else type(error).__name__),
                      location=[(Path(frame.filename).name, frame.name, frame.lineno)
                                for frame in traceback.extract_tb(error.__traceback__)])
    report["requests"] = wire.snapshot()
    if receipt is not None:
        receipt.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(report["status"], report["stage"], report["operation"], report.get("reason", ""))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
