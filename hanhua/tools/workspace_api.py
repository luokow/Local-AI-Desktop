"""Read only the translation selection supplied to this task by Local AI."""
from __future__ import annotations

import ctypes
from dataclasses import dataclass
import json
from pathlib import Path
import re
import urllib.error
import urllib.request


class ApiFailure(RuntimeError):
    """A provider may already have processed the batch; never auto-resubmit it."""


def _catalog(path: Path) -> dict:
    if path.name != "hanhua-api.bin" or not path.is_absolute():
        raise ValueError()

    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]

    raw = path.read_bytes()
    if not raw:
        raise ValueError()
    buf = ctypes.create_string_buffer(raw)
    source = Blob(len(raw), ctypes.addressof(buf))
    clear = Blob()
    try:
        if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(source), None, None, None,
                                                      None, 1, ctypes.byref(clear)):
            raise ValueError()
        row = json.loads(ctypes.string_at(clear.data, clear.size))
        if row["Version"] != 2:
            raise ValueError()
        return row
    finally:
        if clear.data:
            ctypes.memset(clear.data, 0, clear.size)
            ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(clear.data))


def _selection(path: Path, scope: str):
    try:
        if not re.fullmatch(r"[a-f0-9]{32}", scope):
            raise ValueError()
        (service, model), = [(s, m) for s in _catalog(path)["Services"]
                             for m in s["Models"] if m["ScopeId"] == scope]
        protocol, url, name = service["Protocol"], service["Endpoint"], model["Model"]
        if protocol not in ("TranslationChat", "QwenMt") or not url.endswith("/chat/completions"):
            raise ValueError()
        return Selection(path, scope, url, name, protocol), service["ApiKey"]
    except (KeyError, ValueError, AttributeError, OSError, TypeError):
        raise ApiFailure("汉化 API 连接已变化或无法读取，请重新选择服务。") from None


def upstream(path: Path, scope: str):
    item, _ = _selection(path, scope)
    return item.endpoint, item, item.model


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@dataclass(frozen=True)
class Selection:
    path: Path
    scope: str
    endpoint: str
    model: str
    protocol: str

    def post(self, url: str, payload: dict, timeout: int) -> dict:
        current, secret = _selection(self.path, self.scope)
        if current != self or url != self.endpoint or payload.get("model") != self.model:
            raise ApiFailure("汉化 API 目标已变化，请重新选择。")
        if (self.protocol == "QwenMt") != ("translation_options" in payload):
            raise ApiFailure("汉化 API 协议与任务不符。")
        # Local grammar and chat-template switches are not part of Chat Completions.
        body = {k: v for k, v in payload.items() if k in ("messages", "model", "translation_options")}
        request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                         headers={"Authorization": "Bearer "+secret, "Content-Type": "application/json"},
                                         method="POST")
        try:
            opener = urllib.request.build_opener(_NoRedirect())
            with opener.open(request, timeout=timeout) as response:
                raw = response.read(8_388_609)
            data = json.loads(raw)
            if len(raw) > 8_388_608 or data.get("error") or secret in json.dumps(data, ensure_ascii=False):
                raise ValueError()
            choices = data["choices"]
            if len(choices) != 1 or choices[0].get("finish_reason") not in (None, "stop"):
                raise ValueError()
            if not isinstance(choices[0]["message"]["content"], str) or not choices[0]["message"]["content"].strip():
                raise ValueError()
            return data
        except urllib.error.HTTPError as exc:
            exc.close()
            raise ApiFailure(f"汉化 API 请求失败（HTTP {exc.code}），请核对服务和模型。") from None
        except Exception:
            raise ApiFailure("汉化 API 回执异常，已停止本次请求。请核对服务记录再决定是否重试。") from None
