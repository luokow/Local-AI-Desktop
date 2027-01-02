"""Non-content batch counters. Callers must acknowledge durable output explicitly."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from enum import IntEnum
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import uuid


class LimitReason(IntEnum):
    """Positions in rejected_429 match ApiLimitReason in the desktop reader."""
    UNKNOWN = 0
    RATE = 1
    BALANCE = 2
    PROJECT = 3
    KEY = 4
    ORGANIZATION = 5
    USAGE = 6
    QUOTA = 7


class LedgerFailure(RuntimeError):
    pass


@contextmanager
def _locked(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            if not handle.read(1):
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def valid_session_id(value) -> bool:
    # HistoryIdentity preserves legacy and recovered IDs verbatim. This value
    # is only compared as data. The separate, constrained job ID names files.
    return isinstance(value, str) and bool(value.strip())


def unsaved_slots(row):
    """Zero-based receipt ordinals among the requests still in the position journal."""
    gap = row["received"] - row["saved"]
    if "unsaved_slots" not in row:
        # Old mixed records did not say which requests got replies.
        return () if row["unknown"] else range(gap)
    slots = row["unsaved_slots"]
    if (not isinstance(slots, list) or len(slots) != gap
            or any(type(i) is not int or not 0 <= i < gap + row["unknown"] for i in slots)
            or slots != sorted(set(slots))):
        raise LedgerFailure("批次回执顺序无法核实，未发送请求。")
    return slots


def _revision(row):
    return hashlib.sha256(json.dumps(row, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


# Changes to (received, saved, unknown) attributable to one RPG POST.
_RM_DELTA = {"unknown": (0, 0, 1), "received": (1, 0, 0), "saved": (1, 1, 0), "rejected": (0, 0, 0)}


def _counts(row):
    return [row["received"], row["saved"], row["unknown"]]


class BatchLedger:
    def __init__(self, directory: Path, job_id: str, session_id: str, scope_id: str, limit: int):
        if (not re.fullmatch(r"[a-f0-9]{12,32}", job_id)
                or not valid_session_id(session_id)
                or not re.fullmatch(r"[a-f0-9]{32}", scope_id)
                or isinstance(limit, bool) or not isinstance(limit, int) or limit < 1):
            raise LedgerFailure("批次记录参数无效，未发送请求。")
        self.path = Path(directory) / (job_id + ".json")
        self.lock_path = Path(directory) / (job_id + ".lock")
        self.identity = dict(version=1, job_id=job_id, session_id=session_id, scope_id=scope_id, limit=limit)
        self._group_open = False
        self._group_received = 0
        self._inflight = None
        self._run_handle = None
        self._attempt = None

    def acquire_run(self):
        """Hold the job lease for this process, including between network calls."""
        if self._run_handle is not None:
            return
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        handle = (self.lock_path.parent / (self.identity["job_id"] + ".run.lock")).open("a+b")
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                if not handle.read(1):
                    handle.write(b"\0")
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            raise LedgerFailure("同一汉化任务正在处理，请先等待或停止它。") from None
        self._run_handle = handle

    def close(self):
        if getattr(self, "_run_handle", None) is not None:
            self._run_handle.close()
            self._run_handle = None
        self._inflight = None
        self._group_open = False
        self._group_received = 0
        self._attempt = None

    def __del__(self):
        self.close()

    def _read(self):
        if not self.path.exists():
            return dict(self.identity, sent=0, received=0, saved=0, unknown=0)
        try:
            row = json.loads(self.path.read_text(encoding="utf-8"))
            if (not isinstance(row, dict) or type(row.get("version")) is not int
                    or any(row.get(k) != v for k, v in self.identity.items() if k != "limit")):
                raise ValueError()
            if type(row.get("limit")) is not int or row["limit"] < 1:
                raise ValueError()
            values = [row[k] for k in ("sent", "received", "saved", "unknown")]
            if any(type(x) is not int or x < 0 for x in values):
                raise ValueError()
            sent, received, saved, unknown = values
            if sent > row["limit"] or saved > received or received + unknown > sent:
                raise ValueError()
            slots = unsaved_slots(row)
            if "rm_attempt" in row:
                last = row["rm_attempt"]
                remaining = received - saved + unknown
                if (not isinstance(last, dict) or not isinstance(last.get("id"), str)
                        or not re.fullmatch("[a-f0-9]{32}", last["id"])
                        or not {"unknown": unknown > 0 and remaining - 1 not in slots,
                                "received": remaining - 1 in slots,
                                "saved": saved > 0,
                                "rejected": sent > received + unknown}.get(last.get("state"))):
                    raise ValueError()
            return row
        except (OSError, ValueError, KeyError, TypeError):
            raise LedgerFailure("批次记录不可用或与任务不符，未发送请求。") from None

    def _write(self, row):
        if not row["unknown"] or row["received"] == row["saved"]:
            row.pop("unsaved_slots", None)
        row["updated_utc"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        temporary = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.path.parent,
                                             prefix=".hanhua-batch-", delete=False) as handle:
                temporary = handle.name
                json.dump(row, handle, ensure_ascii=False, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)

    def _saved_review_matches(self, row):
        if self._run_handle is None:
            return False
        # Only a managed worker holds the job lease and prepares a selection.
        # A boolean or a previous "unknown" stamp alone is not a save receipt.
        from api_reconcile import saved_review_matches
        try:
            return saved_review_matches(self, row)
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            return False

    def prepare_attempt(self):
        """One RPG table group is one POST. Bind it before reserving any budget."""
        if self._run_handle is None or self._group_open:
            raise LedgerFailure("汉化 API 批次状态待核，未发送请求。")
        try:
            with _locked(self.lock_path):
                row = self._read()
                if not self.path.exists():
                    # A missing ledger after a POST must not look like an unreserved first group.
                    self._write(row)
        except OSError:
            raise LedgerFailure("汉化 API 无法预留请求次数，未发送请求。") from None
        self._attempt = dict(id=uuid.uuid4().hex, sequence=row["sent"] + 1, before=_revision(row), counts=_counts(row))
        return self._attempt

    @staticmethod
    def attempt_state(row, attempt):
        """Only the same reservation, or its exact unmodified predecessor, is evidence."""
        if (isinstance(attempt, dict) and type(attempt.get("sequence")) is int
                and isinstance(attempt.get("counts"), list) and len(attempt["counts"]) == 3
                and all(type(n) is int and n >= 0 for n in attempt["counts"])
                and isinstance(attempt.get("id"), str) and re.fullmatch("[a-f0-9]{32}", attempt["id"])):
            if (attempt["sequence"] == row["sent"] + 1 and attempt.get("before") == _revision(row)
                    and attempt["counts"] == _counts(row)):
                return "unsent"
            last = row.get("rm_attempt")
            if (attempt["sequence"] == row["sent"] and isinstance(last, dict)
                    and last.get("id") == attempt["id"] and last.get("state") in _RM_DELTA
                    and tuple(new - old for new, old in zip(_counts(row), attempt["counts"])) == _RM_DELTA[last["state"]]):
                return last["state"]
        raise LedgerFailure("汉化 API 请求与位置记录不符，请先核对原任务。")

    def _record_attempt(self, row, previous, state):
        if self._attempt is not None:
            if self.attempt_state(row, self._attempt) != previous:
                raise LedgerFailure("汉化 API 回执与位置记录不符，请先核对原任务。")
            row["rm_attempt"] = dict(id=self._attempt["id"], state=state)

    def finish_attempt(self, attempt, state):
        """Only a proved preflight failure or matching terminal receipt closes a position."""
        try:
            result = self.attempt_state(self._read(), attempt)
        except (LedgerFailure, OSError):
            result = None
        if (self._run_handle is None or state not in (None, "saved", "rejected")
                or self._attempt != attempt or result != (state or "unsent")):
            raise LedgerFailure("汉化 API 回执与位置记录不符，请先核对原任务。")
        self._attempt = None

    def unreserved(self):
        if self._attempt is None:
            return True
        try:
            return self.attempt_state(self._read(), self._attempt) == "unsent"
        except (LedgerFailure, OSError):
            return False

    def reserve(self, *, positions_checked=False):
        with _locked(self.lock_path):
            row = self._read()
            if self._inflight:
                raise LedgerFailure("同一批次已有请求进行中。")
            if ((not positions_checked and row["unknown"])
                    or (not self._group_open and row["received"] != row["saved"]
                        and not (positions_checked and self._saved_review_matches(row)))):
                raise LedgerFailure("上次请求结果或落盘状态未确认，请先核对服务记录和译文。")
            if self._attempt is not None:
                self._record_attempt(row, "unsent", "unknown")
            else:
                row.pop("rm_attempt", None)
            if row["limit"] != self.identity["limit"]:
                if self._group_open or self.identity["limit"] < row["sent"]:
                    raise LedgerFailure("请求上限与已有批次不符，未发送请求。")
                row["limit"] = self.identity["limit"]
            if row["sent"] >= row["limit"]:
                raise LedgerFailure("已达到本任务请求次数上限；已完成的结果仍保留。")
            if row["received"] != row["saved"]:
                row["unsaved_slots"] = list(unsaved_slots(row))
            row["sent"] += 1
            row["unknown"] += 1
            self._write(row)
            self._group_open = True
            self._inflight = row["sent"]
            return row["sent"]

    def received(self, sequence: int):
        with _locked(self.lock_path):
            row = self._read()
            if type(sequence) is not int or self._inflight != sequence or row["sent"] != sequence or row["unknown"] < 1:
                raise LedgerFailure("批次回执与请求不符，请核对记录。")
            self._record_attempt(row, "unknown", "received")
            row["unknown"] -= 1
            if row["unknown"]:
                row.setdefault("unsaved_slots", []).append(row["received"] - row["saved"] + row["unknown"])
            row["received"] += 1
            self._write(row)
            self._group_received += 1
            self._inflight = None

    def rejected(self, sequence: int, reason: LimitReason | None = None):
        """A provider response confirms this request was rejected before producing a result."""
        with _locked(self.lock_path):
            row = self._read()
            if type(sequence) is not int or self._inflight != sequence or row["sent"] != sequence or row["unknown"] < 1:
                raise LedgerFailure("批次拒绝回执与请求不符，请核对记录。")
            self._record_attempt(row, "unknown", "rejected")
            if isinstance(reason, LimitReason):
                # Classify only this confirmed refusal. Older refusals have no recoverable cause.
                prior = row["sent"] - row["received"] - row["unknown"]
                counts = row.get("rejected_429")
                if not (isinstance(counts, list) and len(counts) == len(LimitReason)
                        and all(type(n) is int and n >= 0 for n in counts) and sum(counts) <= prior):
                    counts = [0] * len(LimitReason)
                counts[reason] += 1
                row["rejected_429"] = counts
            row["unknown"] -= 1
            self._write(row)
            self._inflight = None
            if self._group_received == 0:
                self._group_open = False

    def saved(self):
        """Only call after the whole group's results have been durably accounted for."""
        with _locked(self.lock_path):
            row = self._read()
            if (self._inflight or not self._group_open or self._group_received < 1
                    or row["saved"] + self._group_received > row["received"]):
                raise LedgerFailure("批次落盘确认与请求不符，请核对记录。")
            self._record_attempt(row, "received", "saved")
            row["saved"] += self._group_received
            if "unsaved_slots" in row:
                del row["unsaved_slots"][-self._group_received:]
            self._write(row)
            self._group_open = False
            self._group_received = 0
