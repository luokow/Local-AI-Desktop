"""A single, local-only visual review. This module never launches a server or uses chat history."""
from __future__ import annotations

import base64
from contextlib import contextmanager, nullcontext
import hashlib
import json
import os
from pathlib import Path
import sys
import socket
import select
import threading
import time
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException


@dataclass(frozen=True)
class Endpoint:
    port: int
    model: str
    profile: str

    def __post_init__(self):
        if (type(self.port) is not int or not 0 < self.port < 65536
                or not all(isinstance(v,str) and v.strip() for v in (self.model,self.profile))):
            raise ValueError("本机看图档案不完整。")


class Cancelled(Exception):
    """No reply or partially received reply is a completed review."""


class IncompleteReply(ValueError):
    """The service stopped before a text reply was complete. No semantic decision."""


class PageInterrupted(ValueError):
    """Only a stopped page transcription can fall back to already detected crops."""


def page_loop(text):
    """Reject an unfinished, sustained cycle without collapsing ordinary repeated dialogue."""
    if len(text) < 96:
        return False
    for width in range(1, min(128, len(text) // 8) + 1):
        copies = max(8, (96 + width - 1) // width)
        if text.endswith(text[-width:] * copies):
            return True
    return False


class _Host:
    """The desktop process owns GPU arbitration. Keep its single-line protocol balanced."""
    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer
        self.lock = threading.Lock()
        self.preparing = False

    def send(self, kind):
        print(json.dumps({"type": kind}), file=self.writer, flush=True)

    def cancel(self):
        with self.lock:
            if self.preparing:
                self.preparing = False
                try:
                    self.send("cancel_vision")
                except OSError:
                    pass

    @contextmanager
    def acquire(self, session, *, story=False):
        with self.lock:
            session.checkpoint()
            self.send("prepare_story" if story else "prepare_vision")
            self.preparing = True
        try:
            reply = self.reader.readline().strip()
        finally:
            with self.lock:
                self.preparing = False
        if reply == "changed":
            raise ValueError("本机看图档案有变化，请重新打开复核。")
        if reply != "ready":
            raise ValueError("本机模型被占用或启动失败，请查看 Local AI 状态后重试。")
        try:
            session.checkpoint()
            yield
        finally:
            self.send("render_done")


def _older_desktop():
    """Do not send an unsupported request to a previous desktop client."""
    workspace = os.environ.get("QWEN_LOCAL_CHAT_ROOT", "").strip()
    if not workspace:
        base = Path(os.environ.get("LOCALAPPDATA",""))
        if not base.is_absolute():
            raise ValueError()
        workspace = (base/"Local AI/workspace.txt").read_text("utf-8-sig").strip()
    chat = Path(workspace)
    if not chat.is_absolute() or os.getenv("HANHUA_REVIEW_PREPARE") != "1":
        raise ValueError()
    settings = json.loads((chat/"data/settings.json").read_text("utf-8-sig"))
    pack = Path(settings["hanhua_pack_root"])
    if (not pack.is_absolute() or pack.resolve() != Path(__file__).resolve().parents[1]
            or settings["chat_attachments"]["allow_image"] is not True or not settings["selected_text_profile_id"]):
        raise ValueError()
    config = json.loads((chat.parent/"runtime/model-service.json").read_text("utf-8-sig"))
    if config["bind_host"] != "127.0.0.1" or "--mmproj" not in config["runtime_flags"]:
        raise ValueError()
    profile = hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()
    return Endpoint(config["port"],config["model_alias"],profile)


def for_review(cache, report, *, reader=None, writer=None):
    descriptor = os.getenv("HANHUA_REVIEW_VISION")
    try:
        if descriptor is None:
            session = Session(_older_desktop(),cache=cache,report=report)
            session.previous_client = True
            return session
        endpoint = Endpoint(**json.loads(descriptor))
    except (ValueError, OSError, TypeError, KeyError) as exc:
        raise ValueError("请在 Local AI 选择带视觉组件的本机看图模型并允许图片，再重新打开复核。") from exc
    return Session(endpoint,cache=cache,report=report,host=_Host(reader or sys.stdin, writer or sys.stdout))


class _ReviewSocket(socket.socket):
    """WinSock shutdown does not reliably wake a thread waiting for an HTTP status line."""
    def __init__(self, checkpoint):
        super().__init__(socket.AF_INET, socket.SOCK_STREAM)
        self.checkpoint = checkpoint

    def recv_into(self, *args):
        end = time.monotonic() + self.gettimeout()
        while True:
            self.checkpoint()
            if select.select([self], [], [], .12)[0]:
                return super().recv_into(*args)
            if time.monotonic() >= end:
                raise TimeoutError("等待看图服务超时")


class Session:
    def __init__(self, endpoint, *, cache=None, report=lambda message: None, host=None, unavailable=None, text_only=False):
        self.endpoint = endpoint
        self.unavailable = unavailable
        self.host = host
        self.text_only = text_only
        self.previous_client = False
        self.cache = cache if cache is not None else {}
        self.report = report
        self.stopped = threading.Event()
        self.gate = threading.Event()
        self.gate.set()
        self.connection = self.stream = None
        self.hits = 0
        self.last_key = None

    def pause(self):
        self.gate.clear()

    def resume(self):
        self.gate.set()

    def cancel(self):
        self.stopped.set()
        self.gate.set()
        if self.host:
            self.host.cancel()
        sock = self.stream
        if sock:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def checkpoint(self):
        if self.stopped.is_set():
            raise Cancelled()

    def wait(self):
        if not self.gate.is_set():
            self.report("已暂停")
        self.gate.wait()
        self.checkpoint()

    def _request(self, path, data=None):
        # Fixed host, no environment proxy, URLs or redirects from a document or server.
        conn = self.connection = HTTPConnection("127.0.0.1", self.endpoint.port, timeout=240 if data else 5)
        conn.sock = self.stream = _ReviewSocket(self.checkpoint)
        conn.sock.settimeout(4)
        conn.sock.connect((conn.host, conn.port))
        conn.sock.settimeout(conn.timeout)
        self.checkpoint()
        if data is None:
            conn.request("GET", path)
        else:
            conn.request("POST", path, json.dumps(data, ensure_ascii=False).encode(),
                         {"Content-Type": "application/json"})
        reply = conn.getresponse()
        if reply.status != 200:
            reply.close()
            raise ValueError(f"本机模型返回 {reply.status}，请检查服务或缩小图片后重试。")
        return reply

    def _get(self, path):
        try:
            with self._request(path) as response:
                return json.loads(response.read(2 * 1024 * 1024))
        finally:
            self._close()

    def _close(self):
        self.stream = None
        if self.connection:
            self.connection.close()
            self.connection = None

    def reject_last(self):
        """Do not repeat an unparseable or misaligned answer on retry."""
        if self.last_key is not None:
            self.cache.pop(self.last_key, None)
            self.last_key = None

    def ask(self, prompt, image=None, limit=640, *, schema=None, scope="", stage="复核",
            page=False, sparse=False):
        self.wait()
        if self.unavailable:
            raise ValueError(self.unavailable)
        if self.text_only and image is not None:
            raise ValueError("剧情审校的文字服务不接收图片。")
        # A cache is owned by just this work's review window, never by the chat service.
        key = hashlib.sha256(json.dumps([self.endpoint.model, self.endpoint.profile, scope, prompt,
            schema, limit, page, sparse, hashlib.sha256(image).hexdigest() if image else None],
            sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        self.last_key = key
        if key in self.cache:
            self.hits += 1
            self.report(stage + " · 已复用本次结果")
            return self.cache[key]
        try:
            self.report(stage + " · 正在核对本机模型")
            with self.host.acquire(self) if self.host else nullcontext():
                result = self._generate(prompt, image, limit, schema, stage, page=page, sparse=sparse)
            self.checkpoint()
        except (ValueError, OSError, HTTPException) as exc:
            self.checkpoint()
            if isinstance(exc, (OSError, HTTPException)):
                if self.previous_client:
                    raise ValueError("此版请先在对话页启动看图模型，再回来重试。") from exc
                raise ValueError("本机看图服务不可用，请检查模型状态后重试。") from exc
            raise
        finally:
            self._close()
        if len(self.cache) >= 256:
            del self.cache[next(iter(self.cache))]
        self.cache[key] = result
        return result

    def _generate(self, prompt, image, limit, schema, stage, *, page=False, sparse=False):
        if not self.text_only and self._get("/props").get("modalities", {}).get("vision") is not True:
            raise ValueError("当前服务未启用看图，请检查视觉组件。")
        models = self._get("/v1/models").get("data", [])
        if not any(m.get("id") == self.endpoint.model for m in models):
            raise ValueError("服务与所选模型不同，请核对文本模型。")
        content = prompt
        if image is not None:
            url = "data:image/png;base64," + base64.b64encode(image).decode("ascii")
            content = [{"type": "image_url", "image_url": {"url": url}}, {"type": "text", "text": prompt}]
        data = {"model": self.endpoint.model, "messages": [{"role": "user", "content": content}],
                "stream": True, "temperature": 0.0, "seed": 42, "max_tokens": limit,
                "chat_template_kwargs": {"enable_thinking": False}}
        if schema:
            data["response_format"] = {"type": "json_object", "schema": schema}
        if page and sparse:
            data.update(repeat_penalty=1.1,repeat_last_n=128)
        pieces, finish = [], None
        chars = 0
        self.report(stage + " · 等待首字")
        with self._request("/v1/chat/completions", data) as reply:
            for line in reply:
                self.checkpoint()
                if not line.startswith(b"data:"):
                    continue
                raw = line[5:].strip()
                if raw == b"[DONE]":
                    break
                event = json.loads(raw)
                if "error" in event:
                    if image is None:
                        raise IncompleteReply("本机回答中断，结果不完整，请重试。")
                    raise ValueError("模型中途报错，结果不完整。")
                for item in event.get("choices", []):
                    text = item.get("delta", {}).get("content")
                    if text:
                        if not pieces:
                            self.report(stage + " · 已收到首字")
                        pieces.append(text)
                        chars += len(text)
                        if len(pieces) % 48 == 0:
                            self.report(f"{stage} · 已接收 {chars} 字符")
                        if page and not item.get("finish_reason") and chars >= 96 and page_loop("".join(pieces)):
                            raise PageInterrupted("整页抄录出现长段重复，已提前停止。")
                    finish = item.get("finish_reason") or finish
        value = "".join(pieces).strip()
        if page and finish == "length":
            raise PageInterrupted("整页抄录达到长度上限，未采信截断内容。")
        if finish != "stop" or not value:
            if image is None:
                raise IncompleteReply("回答中断或截断，未作完整结果。请重试。")
            raise ValueError("回答中断或截断，未作完整结果。可选一个小框重试。")
        return value
