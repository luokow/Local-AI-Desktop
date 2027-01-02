"""Loopback-only API peer. Record a complete request BEFORE losing the response."""
from __future__ import annotations

import base64
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import socket
import struct
import threading
import uuid

from PIL import Image, ImageChops

HERE = Path(__file__).resolve().parent
MEDIA = HERE / "fixtures/media/neutral-preview.mp4"
IMAGE = "/v1/images/generations"
VIDEO = "/api/v1/services/aigc/video-generation/video-synthesis"
TRANSLATE = "/v1/chat/completions"
MODELS = {"image": "image-fixture", "video": "video-fixture", "hanhua": "translation-fixture"}
# Fixed IDs and keys understood by StartupHook's private fixture-chat-api-key action.
KEYS = {"A": "fixture-only-chat-alpha-6107", "B": "fixture-only-chat-bravo-9207"}
PALETTE = ((200, 42, 51), (35, 80, 202), (29, 163, 89), (232, 165, 27))
IMAGE_PROMPT = "four paper boats"
VIDEO_PROMPT = "a still camera on the river"
BATCH = 20  # Real translate_direct.CHUNK, not a one-line mock.
SOURCES = tuple(f"風の合図を待つ第{n:03}班です。" for n in range(1, 201))
TARGETS = tuple(f"第{n:03}组正在等风。" for n in range(1, 201))
CASES = ("image", "video", "hanhua", "image-rejected", "hanhua-rejected", "hanhua-locked")


def require(condition, code):
    if not condition:
        raise AssertionError(code)


def digest(data):
    return sha256(data).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def put(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def source_batch(number):
    return list(SOURCES[(number - 1) * BATCH:number * BATCH])


def png(number):
    """Four different asymmetric pictures. A comparison image cannot pass as #3."""
    frame = Image.new("RGB", (1024, 1024), PALETTE[number - 1])
    frame.paste(PALETTE[number % 4], (0, 0, 128 * number, 256))
    frame.paste((238, 234, 215), (640, 576, 1024, 960))
    out = BytesIO()
    frame.save(out, "PNG")
    return out.getvalue()


def check_first_frame(body, expected):
    require(set(body) == {"model", "input", "parameters"} and body["model"] == MODELS["video"], "video.model")
    inputs, params = body["input"], body["parameters"]
    prompt = inputs.get("prompt", "")
    require(set(inputs) == {"prompt", "media"} and isinstance(prompt, str) and VIDEO_PROMPT in prompt
            and not any(term in prompt.lower() for term in ("data:image", ".png", "file:", "base64,")),
            "video.input")
    require(len(inputs["media"]) == 1, "video.media.count")
    frame = inputs["media"][0]
    require(set(frame) == {"type", "url"} and frame["type"] == "first_frame", "video.media.role")
    header, encoded = frame["url"].split(",", 1)
    require(header == "data:image/jpeg;base64", "video.media.mime")
    binary = base64.b64decode(encoded, validate=True)
    require(binary.endswith(b"\xff\xd9") and binary.find(b"\xff\xd9") == len(binary) - 2,
            "video.media.trailing")
    with Image.open(BytesIO(binary)) as sent, Image.open(BytesIO(expected)) as source:
        require(sent.format == "JPEG" and sent.mode == "RGB" and sent.size == source.size, "video.media.format")
        require(not sent.getexif() and not sent.info.get("comment"), "video.media.metadata")
        # Chroma subsampling blends pixels along the borders even on a block boundary.
        # Check all pixels, plus a dense grid strictly inside the color rectangles.
        difference = ImageChops.difference(sent, source)
        histograms = [channel.histogram() for channel in difference.split()]
        pixels = sent.width * sent.height
        errors = [round(sum(i * n for i, n in enumerate(h)) / pixels, 4) for h in histograms]
        edge = max(sum(h[13:]) for h in histograms)
        grid = max(max(difference.getpixel((x, y))) for x in range(32, 1024, 64) for y in range(32, 1024, 64))
        require(max(errors) <= 3 and edge <= pixels * .005 and grid <= 6, "video.media.not-third")
    require(set(params) == {"resolution", "ratio", "duration", "audio", "seed", "prompt_extend"}
            and params["prompt_extend"] is False and params["resolution"] in ("480P", "720P", "1080P")
            and 2 <= params["duration"] <= 30, "video.plan")
    return dict(firstFrameSha256=digest(binary), sourceSha256=digest(expected), promptSha256=digest(prompt.encode()),
                meanChannelError=errors,
                worstGridError=grid, maxEdgePixels=edge,
                mediaCount=1, role="first_frame", parameters=params)


class Receiver:
    """The journal contains no bodies, headers, prompts, signed URLs or untrusted IDs."""

    def __init__(self, case, out, observe=None):
        require(case in CASES, "case")
        self.case, self.out, self.observe = case, out, observe
        self.phase = "idle"
        self.lock_table = self.held_table = None
        self.events = []
        self.lock = threading.RLock()
        self.task_id = "qa-" + uuid.uuid4().hex
        self.query_path = "/api/v1/tasks/" + self.task_id
        self.ticket = "synthetic-" + uuid.uuid4().hex
        self.download_path = "/clip.mp4?token=" + self.ticket
        self.images = [png(i) for i in range(1, 5)] if not case.startswith("hanhua") else []
        self.clip = b""
        if case == "video":
            raw = MEDIA.read_bytes()
            require(b"soun" not in raw and raw[4:8] == b"ftyp", "video.fixture")
            # Uniquely bind the saved bytes to this test via an ignorable ISO BMFF box.
            marker = self.task_id.encode("ascii")
            self.clip = raw + struct.pack(">I4s", len(marker) + 8, b"free") + marker

    def set_phase(self, phase):
        with self.lock:
            self.phase = phase

    def records(self, operation=None):
        with self.lock:
            return [r.copy() for r in self.events if operation is None or r["op"] == operation]

    def counts(self):
        return dict(Counter(row["op"] for row in self.records()))

    def clean(self):
        errors = [r.get("reason") for r in self.records("unexpected")]
        require(not errors, "receiver.unexpected " + str(errors))

    def record(self, method, op, **fields):
        row = dict(seq=len(self.events) + 1, utc=now(), phase=self.phase, method=method, op=op, **fields)
        if self.out:
            with (self.out / "receiver.jsonl").open("a", encoding="utf-8") as journal:
                journal.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.events.append(row)

    def handle(self, method, path, headers, raw):
        with self.lock:
            require(headers.get("Host") == self.address and not headers.get("Cookie"), "http.host-or-cookie")
            if method == "GET" and path == self.download_path:
                require(self.phase == "resume" and self.records("query")[-1]["reply"] == "SUCCEEDED"
                        and not self.records("download"), "video.unexpected-download")
                require("Authorization" not in headers, "video.download.auth")
                self.record(method, "download", taskId=self.task_id, sha256=digest(self.clip), authenticated=False)
                return 200, self.clip
            video = path == VIDEO or path.startswith("/api/v1/tasks/")
            require(headers.get("Authorization") == "Bearer " + KEYS["B" if video else "A"], "http.wrong-key")
            if method == "GET":
                require(self.case == "video" and path == self.query_path and len(self.records("video")) == 1,
                        "video.wrong-task")
                require(self.phase in ("submit", "resume"), "video.unapproved-query")
                row = dict(task_id=self.task_id, task_status="RUNNING")
                if self.phase == "resume":
                    require(not any(r["phase"] == "resume" for r in self.records("query")), "video.extra-query")
                    row.update(task_status="SUCCEEDED", video_url=self.base + self.download_path)
                self._accepted(method, "query", taskId=self.task_id, reply=row["task_status"])
                return 200, {"output": row}
            require(method == "POST" and headers.get_content_type() == "application/json", "http.method-or-type")
            body = json.loads(raw)
            if path == IMAGE and self.images:
                number = len(self.records("image")) + 1
                require(number <= 4 and self.phase == ("resume" if number == 4 and self.case == "image" else "initial"),
                        "image.unapproved-request")
                require(body == dict(model=MODELS["image"], prompt=IMAGE_PROMPT, size="1024x1024", n=1), "image.body")
                if self.case.startswith("image") and number == 3:
                    return self._interrupt("image", number)
                require(self.case != "image-rejected" or number < 3, "image.after-rejection")
                picture = self.images[number - 1]
                self._accepted(method, "image", slot=number, reply="png", sha256=digest(picture))
                return 200, {"data": [{"b64_json": base64.b64encode(picture).decode("ascii")}]}
            if path == VIDEO and self.case == "video":
                require(self.phase == "submit" and len(self.records("image")) == 4 and not self.records("video"),
                        "video.duplicate-or-unapproved")
                require(headers.get("X-DashScope-Async") == "enable", "video.async")
                facts = check_first_frame(body, self.images[2])
                self._accepted(method, "video", taskId=self.task_id, reply="PENDING", **facts)
                return 200, {"output": {"task_id": self.task_id, "task_status": "PENDING"}}
            if path == TRANSLATE and self.case.startswith("hanhua"):
                number = len(self.records("translation")) + 1
                require(number <= 10 and self.phase == ("initial" if number <= 7 else "resume"),
                        "translation.unapproved-request")
                require(set(body) == {"model", "messages", "translation_options"} and body["model"] == MODELS["hanhua"]
                        and body["translation_options"] == {"source_lang": "Japanese", "target_lang": "Chinese"},
                        "translation.options")
                message, = body["messages"]
                require(set(message) == {"role", "content"} and message["role"] == "user", "translation.role")
                inputs = json.loads(message["content"])
                require(inputs == source_batch(number), "translation.wrong-items")
                facts = dict(first=(number - 1) * BATCH + 1, last=number * BATCH,
                             itemsSha256=digest("\0".join(inputs).encode()))
                if number == 7:
                    if self.case == "hanhua-locked":
                        self.held_table = self.lock_table.open("rb")
                    else:
                        return self._interrupt("translation", number, **facts)
                require(self.case != "hanhua-rejected" or number < 7, "translation.after-rejection")
                result = json.dumps(TARGETS[facts["first"] - 1:facts["last"]], ensure_ascii=False)
                self._accepted(method, "translation", slot=number, reply="translated", **facts)
                return 200, {"choices": [{"message": {"content": result}, "finish_reason": "stop"}]}
            raise AssertionError("http.unexpected-route")

    def _accepted(self, method, op, **values):
        if self.observe is not None:
            values["owner"] = self.observe(op, self.phase)
        self.record(method, op, **values)

    def _interrupt(self, op, slot, **fields):
        deny = self.case.endswith("-rejected")
        self._accepted("POST", op, slot=slot, reply="403" if deny else "drop-after-read", **fields)
        if deny:
            return 403, {"error": {"code": "permission_denied", "message": "PRIVATE-REJECTION-CANARY"}}
        return None, None


@contextmanager
def receiver(case, out=None, observe=None):
    service = Receiver(case, out, observe)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(6)

        def send_error(self, code, message=None, explain=None):
            with service.lock:
                service.record("HTTP", "unexpected", reason="http.invalid-or-unsupported")
            self.close_connection = True
            self.send_response(code)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def dispatch(self):
            self.close_connection = True
            try:
                size = int(self.headers.get("Content-Length", 0))
                require(0 <= size <= 4_194_304 and "Transfer-Encoding" not in self.headers, "http.length")
                raw = self.rfile.read(size)
                require(len(raw) == size and (self.command == "POST" or not raw), "http.incomplete")
                code, body = service.handle(self.command, self.path, self.headers, raw)
            except Exception as exc:
                reason = str(exc) if isinstance(exc, AssertionError) else type(exc).__name__
                with service.lock:
                    service.record(self.command, "unexpected", reason=reason)
                code, body = 400, {"error": "fixture rejected request"}
            if code is None:
                # No status line, headers or bytes. This is not an HTTP rejection.
                self.connection.shutdown(socket.SHUT_RDWR)
                return
            media = isinstance(body, bytes)
            payload = body if media else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "video/mp4" if media else "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(payload)

        do_GET = do_POST = do_HEAD = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_CONNECT = dispatch
        do_TRACE = dispatch

    class Server(ThreadingHTTPServer):
        daemon_threads = False
        allow_reuse_address = False

        def handle_error(self, request, client_address):
            with service.lock:
                service.record("HTTP", "unexpected", reason="http.transport")

    with Server(("127.0.0.1", 0), Handler) as server:
        service.address = f"127.0.0.1:{server.server_port}"
        service.base = "http://" + service.address
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), name="recovery-loopback")
        thread.start()
        try:
            yield service
        finally:
            if service.held_table:
                service.held_table.close()
            server.shutdown()
            thread.join(timeout=3)
            require(not thread.is_alive(), "http.stop")
