"""Task-local source identities, separate from the non-content billing ledger."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile


def source_version(keys) -> str:
    digest = hashlib.sha256()
    for key in sorted(keys):
        raw = key.encode("utf-8")
        digest.update(len(raw).to_bytes(8, "big"))
        digest.update(raw)
    return digest.hexdigest()


def item_key(language, text):
    return hashlib.sha256((language + "\0" + text).encode("utf-8")).hexdigest()


class Positions:
    def __init__(self, folder: Path, job: str, scope: str, language: str, *, document: str = "", source_version: str = "",
                 batch_job: str = ""):
        suffix = "-" + hashlib.sha256(document.encode("utf-8")).hexdigest()[:16] if document else ""
        self.path = folder / (".api-positions-" + job + suffix + ".json")
        self.scope = scope
        self.language = language
        self.source_version = source_version
        self.batch_job = batch_job or job
        self.groups = []
        self.legacy = False
        self._active_group = None
        self._before_group = {}
        self._ledger = None
        self._closed = None
        self.repaired = False
        self.input_revision = None
        try:
            if self.path.exists():
                raw = self.path.read_bytes()
                self.input_revision = hashlib.sha256(raw).digest()
                row = json.loads(raw.decode("utf-8"))
                if (not isinstance(row, dict) or row.get("version") != 1
                        or row.get("scope") != scope or not isinstance(row.get("items"), dict)):
                    raise ValueError()
                self.items = row["items"]
                self._closed = row.get("rm_closed")
                self.decisions = row.get("decisions", [])
                self.evidence = row.get("evidence", {})
                self.legacy = "groups" not in row
                self.groups = row.get("groups", [])
                if not isinstance(self.groups, list):
                    raise ValueError()
                if not isinstance(self.decisions, list):
                    raise ValueError()
                if not isinstance(self.evidence, dict):
                    raise ValueError()
                if any(not isinstance(k, str) or v not in ("unknown", "saved", "released", "rejected") for k, v in self.items.items()):
                    raise ValueError()
                if row.get("source_version", "") != source_version:
                    # A release permits retrying that RPG position only. Treating
                    # it as a fresh key would also discard the original decision.
                    if ("unknown" in self.items.values()
                            or document == "ManualTransFile.json" and "released" in self.items.values()):
                        raise RuntimeError("原文已变化，未确认的汉化 API 位置需先核对。")
                    # Adding another OCR line does not authorize replaying a
                    # refusal for an unchanged language/text in this job.
                    keep = {"rejected"}
                    if folder.name == "重译检查":
                        # A selection can change between retries in the same
                        # window. Recheck a released line if selected again.
                        from rm_text_review import _RETRY_RESULTS
                        if document == _RETRY_RESULTS:
                            keep.add("released")
                    self.items = {key: state for key, state in self.items.items() if state in keep}
            else:
                self.items = {}
                self.decisions = []
                self.evidence = {}
        except (OSError, ValueError, TypeError):
            raise RuntimeError("汉化 API 位置记录不可用，请先核对原任务。") from None

    def key(self, text: str) -> str:
        return item_key(self.language, text)

    def pending(self, keys):
        return [key for key in keys if self.items.get(self.key(key)) in (None, "released")]

    def preserve_legacy_attempt(self, shared_unity):
        # Only used when the matching ledger proves exactly one old unknown.
        # Subsequent writes must not lose its remaining entries or decisions.
        def belongs(key):
            return not shared_unity or self.evidence.get(key, {}).get("job") == self.batch_job
        start = len(self.decisions)
        entries = [key for key, state in self.items.items() if state == "unknown" and belongs(key)]
        if not entries:
            start = 0
            entries = [d["item"] for d in self.decisions if isinstance(d, dict) and d.get("item") and belongs(d["item"])]
        if entries:
            self.groups.append(dict(job=self.batch_job, start=start, entries=entries))

    def _membership(self, group):
        # Keep source-dependent evidence in this document, never in the billing ledger.
        data = [self.scope, self.source_version, self.path.name, group["job"], group.get("start"),
                group.get("entries"), group.get("released"), group.get("attempt")]
        return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def _check_tail(self, ledger, row, groups):
        last = row.get("rm_attempt")
        attempt = groups[-1].get("attempt") if groups else None
        if last and last["state"] in ("unknown", "received"):
            if ledger.attempt_state(row, attempt) == last["state"]:
                return
        elif self._closed == last and (not attempt or (last and attempt["sequence"] < row["sent"])):
            # A fully closed file has no remaining group to prove its identity.
            # In v1 without attempt tags both sides are absent.
            return
        raise RuntimeError("汉化 API 位置记录不符，请先核对原任务。")

    def has_attempt_evidence(self):
        return self._closed is not None or any(isinstance(g, dict) and ("attempt" in g or "membership" in g)
                                               for g in self.groups)

    def reconcile_attempt(self, ledger, row):
        """Resolve a trailing RPG interruption in memory. Only the worker commits the repair."""
        if row["job_id"] != self.batch_job or row["scope_id"] != self.scope:
            raise RuntimeError("汉化 API 位置记录不符，请先核对原任务。")
        expected = row["unknown"] + row["received"] - row["saved"]
        sequence = 0
        for group in self.groups:
            if not isinstance(group, dict) or group.get("job") != self.batch_job:
                raise RuntimeError("汉化 API 位置记录不符，请先核对原任务。")
            if "attempt" not in group and "membership" not in group and not sequence:
                continue  # Untagged v1 groups may precede new reservations.
            attempt = group.get("attempt")
            if (not isinstance(attempt, dict) or type(attempt.get("sequence")) is not int
                    or attempt["sequence"] <= sequence or group.get("membership") != self._membership(group)):
                raise RuntimeError("汉化 API 位置记录不符，请先核对原任务。")
            sequence = attempt["sequence"]
        if len(self.groups) == expected:
            self._check_tail(ledger, row, self.groups)
            return False
        # An old group without an attempt ID may be either a lost POST or an
        # uncommitted position update. A count difference alone cannot decide.
        if len(self.groups) != expected + 1 or "attempt" not in self.groups[-1]:
            raise RuntimeError("汉化 API 批次与位置数量不符，请先核对原任务。")
        group = self.groups[-1]
        state = ledger.attempt_state(row, group["attempt"])
        entries = group.get("entries")
        released = group.get("released", [])
        if (state not in ("unsent", "saved", "rejected") or group.get("start") != len(self.decisions)
                or not isinstance(entries, list) or not entries or not isinstance(released, list)
                or any(not isinstance(k, str) or self.items.get(k) != "unknown" for k in entries)
                or len(entries) != len(set(entries)) or not all(k in entries for k in released)):
            raise RuntimeError("汉化 API 批次归属待核，未发送请求。")
        if state == "unsent":
            self._check_tail(ledger, row, self.groups[:-1])
        else:
            self._closed = row["rm_attempt"]
        for key in entries:
            if state != "unsent":
                self.items[key] = state
            elif key in released:
                self.items[key] = "released"
            else:
                del self.items[key]
                self.evidence.pop(key, None)
        self.groups.pop()
        self.repaired = True
        return True

    def reviewed_record(self):
        """Use the same verified preview when the disk still has a trailing group."""
        raw = self.path.read_bytes()
        record = json.loads(raw.decode("utf-8-sig"))
        if self.repaired:
            if hashlib.sha256(raw).digest() != self.input_revision:
                raise RuntimeError("位置记录已变化，请重新打开核对。")
            record.update(items=self.items, groups=self.groups)
            if "evidence" in record:
                record["evidence"] = self.evidence
            if self._closed is not None:
                record["rm_closed"] = self._closed
        return record

    def bind_worker(self, ledger, row):
        if ledger._run_handle is None:
            raise RuntimeError("汉化 API 批次状态待核，未发送请求。")
        if self.reconcile_attempt(ledger, row):
            self._write(self.reviewed_record())
            self.repaired = False
        self._ledger = ledger

    def failed(self, keys, exc):
        # Before dispatch we already persisted 'unknown'. Retain it on any
        # unexpected interruption, including a failure to persist the receipt.
        disposition = getattr(exc, "disposition", "unknown")
        if disposition == "rejected":
            self.change(keys, "rejected")
        elif disposition == "unsent":
            self.change(keys, None)

    def change(self, keys, state, *, evidence=None):
        # A single POST may cover many entries. Keep its membership until we
        # know it succeeded or was rejected. Manual decisions remain append-only.
        keys = list(keys)
        entries = [self.key(key) for key in keys]
        restore = {}
        if state == "unknown" and keys:
            if self._ledger is not None and (self._active_group or len(set(entries)) != len(entries)
                    or any(self.items.get(k) not in (None, "released") for k in entries)):
                raise RuntimeError("汉化 API 已有请求记录，请先核对原任务。")
            if self._ledger is not None and evidence is None:
                # A direct RPG table submission has no in-memory extraction.
                # Capture its actual position list before the reservation too.
                path = self.path.with_name("locations.json")
                if path.is_file():
                    from api_reply_recovery import recorded_locations
                    from translation_memory import fingerprint
                    locations = recorded_locations(path.parent, submitting=keys)
                    evidence = {text: fingerprint(locations[text]) for text in keys if locations.get(text)}
            self._before_group = {digest: (self.items.get(digest), self.evidence.get(digest)) for digest in entries}
            self._active_group = dict(job=self.batch_job, start=len(self.decisions), entries=entries)
            if self._ledger is not None:
                self._active_group["attempt"] = self._ledger.prepare_attempt()
                released = [k for k, (value, _) in self._before_group.items() if value == "released"]
                if released:
                    self._active_group["released"] = released
                self._active_group["membership"] = self._membership(self._active_group)
            self.groups.append(self._active_group)
        elif self._active_group and self._active_group["entries"] == entries:
            if self._ledger is not None:
                self._ledger.finish_attempt(self._active_group["attempt"], state)
                if state is not None:
                    self._closed = dict(id=self._active_group["attempt"]["id"], state=state)
            if state is None:
                restore = self._before_group
            self._before_group = {}
            self.groups.pop()
            self._active_group = None
        elif state is None:
            return  # Cannot prove that these entries belong to the unsubmitted group.
        elif self._ledger is not None:
            if all(self.items.get(key) == state for key in entries):
                return  # Replaying the owner's completed callback must not pop a different group.
            raise RuntimeError("汉化 API 落盘回执与位置不符，请先核对原任务。")
        for key, digest in zip(keys, entries):
            if state is None:
                previous, prior_evidence = restore[digest]
                if previous is None:
                    self.items.pop(digest, None)
                else:
                    self.items[digest] = previous
                if prior_evidence is None:
                    self.evidence.pop(digest, None)
                else:
                    self.evidence[digest] = prior_evidence
            else:
                self.items[digest] = state
            if evidence is not None and key in evidence:
                self.evidence[digest] = evidence[key]
        try:
            self._write()
        except OSError:
            if self._ledger is None:
                raise
            raise RuntimeError("汉化 API 位置记录写入失败，请检查文件占用和写入权限后重新核对。") from None

    def _write(self, record=None):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.path.parent,
                                             prefix=".api-positions-", delete=False) as handle:
                temporary = handle.name
                if record is None:
                    record = dict(version=1, scope=self.scope, source_version=self.source_version, items=self.items,
                                  decisions=self.decisions, evidence=self.evidence, groups=self.groups)
                if self._closed is not None:
                    record["rm_closed"] = self._closed
                json.dump(record, handle, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)
