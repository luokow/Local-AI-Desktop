"""Private HTTP receiver for workspace_api.py. No credential, prompt or body in logs."""
import base64
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import threading

from PIL import Image

from footer_actions import MEDIA_FIXTURE

TASK = "fixture-video-id"
VIDEO_PATH = "/api/v1/services/aigc/video-generation/video-synthesis"
IMAGE_MODEL, VIDEO_MODEL, HANHUA_MODEL = "image-fixture", "video-fixture", "translation-fixture"


@contextmanager
def receiver(*, frames=None, parameters=None, image_size=(1024, 1024)):
    events, errors = [], []
    ready = threading.Event()
    clip = MEDIA_FIXTURE.read_bytes()
    assert b"soun" not in clip
    frame = BytesIO()
    Image.new("RGB", image_size, "#425888").save(frame,"PNG")
    png = base64.b64encode(frame.getvalue()).decode("ascii")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, body, status=200):
            media = isinstance(body, bytes)
            payload = body if media else json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Content-Type", "video/mp4" if media else "application/json")
            self.end_headers()
            try:
                self.wfile.write(payload)
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                pass

        def dispatch(self):
            path = self.path
            key = self.headers.get("Authorization")
            if self.command == "GET" and path == "/asset.mp4":
                assert not key and not self.headers.get("Cookie")
                events.append("download")
                return self.reply(clip)
            assert key == "Bearer fixture-only-chat-alpha-6107"
            if self.command == "GET" and path == "/v1/models":
                events.append("directory")
                return self.reply({"data": [{"id": "text-only", "output_modalities": ["text"]},
                                            {"id": IMAGE_MODEL, "output_modalities": ["image"]}]})
            if self.command == "GET" and path == "/api/v1/tasks/" + TASK:
                events.append("query")
                row = dict(task_id=TASK, task_status="RUNNING")
                if ready.is_set():
                    row.update(task_status="SUCCEEDED", video_url=base+"/asset.mp4")
                return self.reply({"output":row})
            assert self.command == "POST"
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            if path == "/v1/images/edits":
                assert "multipart/form-data" in self.headers["Content-Type"] and IMAGE_MODEL.encode() in raw
                assert base64.b64decode(png) in raw and b"blue" in raw
                events.append("edit")
                return self.reply({"data": [{"b64_json":png}]})
            body = json.loads(raw)
            if path == "/v1/images/generations":
                assert body == dict(model=IMAGE_MODEL,prompt="blue paper",size="%dx%d" % image_size,n=1)
                events.append("image")
                return self.reply({"data": [{"b64_json":png}]})
            if path == VIDEO_PATH:
                assert body["model"] == VIDEO_MODEL and self.headers["X-DashScope-Async"] == "enable"
                assert "river" in body["input"]["prompt"]
                assert body["parameters"]["duration"] >= 2 and body["parameters"]["resolution"] in ("480P","720P","1080P")
                assert not body["parameters"]["prompt_extend"]
                if "media" in body["input"]:
                    assert body["parameters"]["resolution"] == "480P" and body["parameters"]["ratio"] == "16:9"
                    assert not {"steps","workflow","lora"} & set(body["parameters"])
                    picture, = body["input"]["media"]
                    assert picture["type"] == "first_frame"
                    header, encoded = picture["url"].split(",",1)
                    assert header == "data:image/jpeg;base64"
                    binary = base64.b64decode(encoded,validate=True)
                    with Image.open(BytesIO(binary)) as sent:
                        sent.load()
                        assert sent.size == (640,360) and sent.format == "JPEG" and sent.mode == "RGB"
                        assert not sent.getexif() and not sent.info.get("comment")
                        if frames is not None:
                            assert b"PRIVATE-COMMENT" not in binary
                            frames.append(dict(seed=body["parameters"]["seed"], format=sent.format,
                                               mode=sent.mode, size=list(sent.size),
                                               colors=[list(sent.getpixel((x,180))) for x in (80,305,530)]))
                        else:
                            assert body["parameters"]["seed"] == -1
                    events.append("first-frame")
                    # A server can accept the work but lose the receipt. Never submit automatically again.
                    return self.reply({"output":{"task_status":"PENDING"}})
                if parameters is not None:
                    parameters.append(dict(body["parameters"]))
                events.append("video")
                return self.reply({"output":dict(task_id=TASK,task_status="PENDING")})
            if path == "/v1/chat/completions":
                assert body["model"] == HANHUA_MODEL
                assert "Start now" in body["messages"][-1]["content"]
                assert body["translation_options"]["source_lang"] == "English"
                events.append("translation")
                return self.reply({"choices":[{"message":{"content":'["现在开始"]'},"finish_reason":"stop"}]})
            raise AssertionError("unexpected request")

        def do_GET(self):
            try:
                self.dispatch()
            except Exception as exc:
                errors.append((self.command,type(exc).__name__,exc.__traceback__.tb_next.tb_lineno))
                self.reply({"error":"unexpected"},400)

        do_POST = do_GET

    with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
        base = "http://127.0.0.1:" + str(server.server_port)
        thread = threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            yield base, events, errors, ready
        finally:
            server.shutdown()
            thread.join(timeout=3)
            assert not thread.is_alive()
