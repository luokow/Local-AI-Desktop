"""Read only the translation selection supplied to this task by Local AI."""
from __future__ import annotations

import ctypes
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import http.client
import json
import math
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.request
from workspace_api_ledger import BatchLedger, LedgerFailure, LimitReason


class ApiFailure(RuntimeError):
    """A provider may already have processed the batch; never auto-resubmit it."""
    def __init__(self, message: str, *, disposition: str = "unknown"):
        super().__init__(message)
        # A logical entry (e.g. a Unity sentence) can span multiple requests.
        # A later refusal or local limit cannot undo an earlier successful POST.
        self.disposition = "unknown" if _batch and _batch._group_open else disposition

    @property
    def not_sent(self):
        """Legacy 'no pending response' flag. Position writers must use disposition."""
        return self.disposition in ("unsent", "rejected")


_batch = None
_batch_config = None
_positions_checked = False


def _configured_batch(scope: str):
    global _batch, _batch_config
    raw = os.environ.get("HANHUA_API_BATCH")
    if raw is None:
        return None, None  # Existing unmanaged tools and old clients remain compatible.
    try:
        config = json.loads(raw)
        directory = Path(config["directory"])
        if not directory.is_absolute() or directory.name != "hanhua-api-batches" or config["scope_id"] != scope:
            raise ValueError()
        if _batch_config is not None and _batch_config != raw:
            raise ValueError()
        if _batch is None:
            pending = BatchLedger(directory, config["job_id"], config["session_id"], scope, config["limit"])
            pending.acquire_run()
            _batch = pending
            _batch_config = raw
        return _batch, config
    except (KeyError, ValueError, TypeError, LedgerFailure):
        raise ApiFailure("汉化 API 批次设置无效，未发送请求。", disposition="unsent") from None


def preserve_reply(positions, dest, batch, data, quality):
    from api_reply_recovery import preserve
    return preserve(_batch, positions, dest, batch, data, quality)


def saved_batch(valid: bool = True):
    """Call only after a translation owner's group is persisted."""
    if _batch is not None and _batch._group_open:
        if not valid:
            raise ApiFailure("汉化 API 返回的部分译文未能安全保存，请核对原文和服务记录。")
        try:
            _batch.saved()
        except (OSError, LedgerFailure):
            raise ApiFailure("汉化 API 批次落盘回执未确认，请核对译文和服务记录。") from None


def positions_for(folder: Path, scope: str, language: str, *, shared_unity: bool = False,
                  document: str = "", source_version: str = ""):
    global _positions_checked
    batch, config = _configured_batch(scope)
    if batch is None:
        return None
    if batch._group_open:
        # A new selection in the same review window (or live callback)
        # must not acquire an unknown position for the previous POST.
        raise ApiFailure("上次汉化 API 请求或保存状态待核，本次未发送。请先核对服务记录和译文。")
    from workspace_api_positions import Positions
    positions = Positions(folder, "unity-" + scope if shared_unity else config["job_id"], scope, language,
                          document=document, source_version=source_version, batch_job=config["job_id"])
    missing = not positions.path.exists()
    rpg = document == "ManualTransFile.json" and not shared_unity
    if rpg or ((missing or positions.legacy) and batch.path.exists()):
        try:
            if rpg and not batch.path.exists() and (positions.items or positions.groups or positions.decisions):
                raise ApiFailure("汉化 API 批次记录缺失，请先核对原任务。")
            previous = batch._read()
            if missing and (previous["unknown"] or previous["received"] != previous["saved"]
                            or (rpg and "rm_attempt" in previous)):
                raise ApiFailure("汉化 API 位置记录缺失，请先核对未确认请求。")
            if positions.legacy and previous["unknown"] == 1:
                positions.preserve_legacy_attempt(shared_unity)
            if rpg:
                positions.bind_worker(batch, previous)
        except (OSError, LedgerFailure):
            raise ApiFailure("汉化 API 批次记录不可用，请先核对原任务。") from None
    _positions_checked = True
    return positions


_LIMIT_CODES = {
    "credit_balance_exhausted": LimitReason.BALANCE,
    "project_spend_limit_exceeded": LimitReason.PROJECT,
    "api_key_spend_limit_exceeded": LimitReason.KEY,
    "organization_spend_limit_exceeded": LimitReason.ORGANIZATION,
    "organization_usage_limit_exceeded": LimitReason.USAGE,
    "insufficient_quota": LimitReason.QUOTA,
    "Throttling.AllocationQuota": LimitReason.QUOTA,
    **dict.fromkeys(("rate_limit_error", "rate_limit_exceeded", "slow_down", "requests", "tokens",
                     "Throttling", "Throttling.BurstRate", "Throttling.RateQuota", "Throttling.Concurrency",
                     "LimitRequests", "limit_requests", "limit_burst_rate"), LimitReason.RATE),
}


def _limit_reason(exc: urllib.error.HTTPError) -> LimitReason:
    """Never infer a reason from the provider's free text."""
    try:
        raw = exc.read(65537)
        data = json.loads(raw) if len(raw) <= 65536 else None
        if isinstance(data, dict):
            item = data["error"] if isinstance(data.get("error"), dict) else data
            for field in ("code", "type"):
                value = item.get(field)
                if isinstance(value, str) and value in _LIMIT_CODES:
                    return _LIMIT_CODES[value]
    except (ValueError, OSError, TypeError, RecursionError, http.client.HTTPException):
        pass
    return LimitReason.UNKNOWN


def _suggested_seconds(value) -> int | None:
    if not isinstance(value, str):
        return None
    if re.fullmatch(r"[0-9]{1,6}", value):
        seconds = int(value)
    else:
        try:
            when = parsedate_to_datetime(value)
            if when is None or when.tzinfo is None:
                return None
            seconds = math.ceil((when - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError, IndexError):
            return None
    return seconds if 0 < seconds <= 86400 else None


def _http_failure(exc: urllib.error.HTTPError, reason: LimitReason | None = None) -> str:
    if exc.code == 429:
        if reason is None:
            reason = _limit_reason(exc)
        if reason == LimitReason.RATE:
            seconds = _suggested_seconds(exc.headers.get("Retry-After")) if exc.headers else None
            wait = f" 服务建议至少等待 {seconds} 秒。" if seconds else ""
            return "汉化 API 请求过快，请核对服务记录后再决定是否继续。" + wait
        label = {
            LimitReason.BALANCE: "账户余额已用完",
            LimitReason.PROJECT: "已到项目支出上限",
            LimitReason.KEY: "已到密钥支出上限",
            LimitReason.ORGANIZATION: "已到组织支出上限",
            LimitReason.USAGE: "已到组织用量上限",
            LimitReason.QUOTA: "服务提示配额受限",
        }.get(reason)
        if label:
            return f"汉化 API {label}，请核对额度和服务商账单后再决定是否继续。"
        return "汉化 API 返回 429，可能是频率限制或额度不足。请核对服务商记录。"
    if exc.code in (401, 403):
        return "汉化 API 身份验证或访问权限失败；请核对所选服务和密钥。"
    if exc.code == 404:
        return "汉化 API 目标或模型不存在；请核对所选服务和模型。"
    if exc.code == 400:
        return "汉化 API 不接受本次请求；请核对服务、模型和参数。"
    if exc.code >= 500:
        return "汉化 API 服务暂时异常；本次结果未知，请核对服务记录后再决定是否继续。"
    return f"汉化 API 请求失败（HTTP {exc.code}）；请核对服务记录。"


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
        raise ApiFailure("汉化 API 连接已变化或无法读取，请重新选择服务。", disposition="unsent") from None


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
            raise ApiFailure("汉化 API 目标已变化，请重新选择。", disposition="unsent")
        if (self.protocol == "QwenMt") != ("translation_options" in payload):
            raise ApiFailure("汉化 API 协议与任务不符。", disposition="unsent")
        # Local grammar and chat-template switches are not part of Chat Completions.
        body = {k: v for k, v in payload.items() if k in ("messages", "model", "translation_options")}
        batch, config = _configured_batch(self.scope)
        if config and self.protocol == "QwenMt":
            options = dict(body["translation_options"])
            if config.get("domains"):
                options["domains"] = config["domains"]
            if config.get("tm_list"):
                options["tm_list"] = config["tm_list"]
            body["translation_options"] = options
        request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                         headers={"Authorization": "Bearer "+secret, "Content-Type": "application/json"},
                                         method="POST")
        try:
            sequence = batch.reserve(positions_checked=_positions_checked) if batch else None
        except (LedgerFailure, OSError) as exc:
            if not batch.unreserved():
                raise ApiFailure("汉化 API 预留状态待核，请先核对批次记录。") from None
            message = str(exc) if isinstance(exc, LedgerFailure) else "汉化 API 无法预留请求次数，未发送请求。"
            raise ApiFailure(message, disposition="unsent") from None
        try:
            if batch:
                print(f"汉化 API：已预留 {sequence}/{config['limit']} 次请求，本次结果尚未确认。", file=sys.stderr, flush=True)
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
            if batch:
                batch.received(sequence)
            return data
        except urllib.error.HTTPError as exc:
            disposition = "unknown"
            try:
                reason = _limit_reason(exc) if exc.code == 429 else None
                message = _http_failure(exc, reason)
                if exc.code in (400, 401, 403, 404, 429):
                    try:
                        if batch:
                            batch.rejected(sequence, reason)
                        disposition = "rejected"
                    except (OSError, LedgerFailure):
                        message = "汉化 API 拒绝请求，但批次记录未能更新；请核对记录。"
            finally:
                exc.close()
            raise ApiFailure(message, disposition=disposition) from None
        except Exception:
            raise ApiFailure("汉化 API 回执异常，已停止本次请求。请核对服务记录再决定是否重试。") from None
