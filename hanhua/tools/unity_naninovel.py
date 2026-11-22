"""Structured readers for Naninovel localization TextAssets."""

from __future__ import annotations

import re
from dataclasses import dataclass


JP_RE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
NANINOVEL_HEADER = re.compile(
    r"^;\s*.+?<en>\s+to\s+.+?<ja(?:-JP)?>\s+localization\s+document\s+for\s+.+?\s+Naninovel\s+scenario\s+script\s*$",
    re.IGNORECASE,
)
NANINOVEL_RECORD = re.compile(
    r"^#\s*(?P<ids>(?:~[0-9a-f]{5,8}|[A-Za-z0-9_.:-]{1,80})(?:\|(?:~[0-9a-f]{5,8}|[A-Za-z0-9_.:-]{1,80}))*)\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class NaninovelLocalizationRecord:
    """One visible localized scenario line and its compiled source marker(s)."""

    record_ids: tuple[str, ...]
    text: str


@dataclass(frozen=True)
class NaninovelEnglishFallbackRecord:
    """A verified English source for an empty Japanese scenario statement."""

    record_ids: tuple[str, ...]
    text: str


def is_japanese_localization_document(payload: str) -> bool:
    """Recognize Naninovel's explicit English-to-Japanese scenario declaration."""
    first = payload.lstrip("\ufeff").splitlines()[0] if payload.splitlines() else ""
    return bool(NANINOVEL_HEADER.fullmatch(first))


def read_japanese_localization_records(payload: bytes | str) -> list[NaninovelLocalizationRecord]:
    """Return exact visible Japanese lines from a declared Naninovel document.

    The file format stores a compiled record marker, optional semicolon-prefixed
    source comments, then the translated scenario line.  Only a single,
    non-comment source line is accepted for each marker.  This preserves tags
    and Naninovel's literal ``\\n`` separator for XUnity's display-text key,
    while excluding source-English comments and script commands.
    """
    if isinstance(payload, bytes):
        payload = payload.decode("utf-8-sig")
    if not isinstance(payload, str) or not is_japanese_localization_document(payload):
        return []
    records: list[NaninovelLocalizationRecord] = []
    marker: re.Match[str] | None = None
    candidates: list[str] = []

    def commit() -> None:
        nonlocal marker, candidates
        if marker is None or len(candidates) != 1:
            return
        text = candidates[0]
        # Commands have no visible source text. A complete tagged line remains
        # intact; its renderer decides how ruby/format tags display at runtime.
        if text.startswith("@") or not JP_RE.search(text):
            return
        records.append(
            NaninovelLocalizationRecord(tuple(marker.group("ids").split("|")), text)
        )

    for line in payload.lstrip("\ufeff").splitlines()[1:]:
        matched = NANINOVEL_RECORD.fullmatch(line)
        if matched:
            commit()
            marker, candidates = matched, []
            continue
        if marker is None or not line or line.startswith(";"):
            continue
        candidates.append(line)
    commit()
    return records


def read_empty_japanese_english_fallback_records(payload: bytes | str) -> list[NaninovelEnglishFallbackRecord]:
    """Read only English comments paired with an empty declared Japanese row.

    Annotation comments (`; >`) are NaniScript metadata and never visible
    source text.  A block must have exactly one ordinary comment and no target
    body; this keeps arbitrary English developer comments out of the queue.
    """
    if isinstance(payload, bytes):
        payload = payload.decode("utf-8-sig")
    if not isinstance(payload, str) or not is_japanese_localization_document(payload):
        return []
    records: list[NaninovelEnglishFallbackRecord] = []
    marker: re.Match[str] | None = None
    comments: list[str] = []
    body: list[str] = []

    def commit() -> None:
        if marker is None or body or len(comments) != 1:
            return
        source = comments[0].strip()
        if not source or source.startswith("@") or not re.search(r"[A-Za-z]", source):
            return
        records.append(NaninovelEnglishFallbackRecord(tuple(marker.group("ids").split("|")), source))

    for line in payload.lstrip("\ufeff").splitlines()[1:]:
        matched = NANINOVEL_RECORD.fullmatch(line)
        if matched:
            commit()
            marker, comments, body = matched, [], []
            continue
        if marker is None or not line:
            continue
        if line.startswith(";"):
            comment = line[1:].strip()
            if not comment.startswith(">"):
                comments.append(comment)
            continue
        body.append(line)
    commit()
    return records
