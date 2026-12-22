"""Read a player screenshot and offer dialogue rows for manual selection.

This module never changes a translation table.  It only returns ranked row IDs
so the caller can show the player plausible locations and require a choice.
"""
from __future__ import annotations

from difflib import SequenceMatcher
import re
from typing import Any

import vision_ocr


_CONTROL = re.compile(r"\\[A-Za-z]+(?:\[[^\]]*\])?")
_USEFUL = re.compile(r"[\u3400-\u9fffA-Za-z0-9]")
_MINIMUM_TEXT = 5
_MINIMUM_SCORE = 0.45


class _Checkpoint:
    """The OCR boundary only needs a cooperative cancellation checkpoint."""

    @staticmethod
    def checkpoint() -> None:
        return None


def _plain(value: Any) -> str:
    text = _CONTROL.sub("", str(value or ""))
    return "".join(_USEFUL.findall(text))


def _score(screen: str, candidate: str) -> float:
    if not screen or not candidate:
        return 0.0
    if candidate in screen:
        # A resolved speaker name may surround the entire visible line.  The
        # line itself is still an exact match, even though the screenshot has
        # extra OCR text outside it.
        return 1.0
    if screen in candidate:
        return len(screen) / len(candidate)
    return SequenceMatcher(None, screen, candidate, autojunk=False).ratio()


def _candidate(row: dict[str, Any]) -> str:
    # Translation is the player-facing value.  Some callers call it message,
    # so retain that second form without reading source-language text as a
    # possible Chinese match.
    return _plain(row.get("translation") or row.get("message"))


def locate(path, rows: list[dict[str, Any]]):
    """Return ``(shot, hits, ranked)`` for manual dialogue selection.

    ``ranked`` is ``[(row_id, score)]`` in descending confidence and contains
    no more than twenty rows.  Equal and nearby candidates deliberately remain
    in the result because screenshot text alone cannot choose their position.
    """
    shot = vision_ocr.read_screenshot(path)
    shot.check_current()
    raw_hits = vision_ocr._detect(_Checkpoint(), shot.image)
    if not isinstance(raw_hits, list):
        raise ValueError("本机 OCR 没有返回可核对的文字。")
    hits = []
    for hit in raw_hits:
        if not isinstance(hit, dict):
            continue
        text = hit.get("raw_text") or hit.get("text") or ""
        if not str(text).strip():
            continue
        hits.append({**hit, "text": str(text)})
    screen = _plain("".join(hit["text"] for hit in hits))
    if len(screen) < _MINIMUM_TEXT:
        shot.check_current()
        return shot, hits, []
    ranked = []
    for order, row in enumerate(rows):
        if not isinstance(row, dict) or row.get("id") is None:
            continue
        candidate = _candidate(row)
        if len(candidate) < _MINIMUM_TEXT:
            continue
        score = _score(screen, candidate)
        if score >= _MINIMUM_SCORE:
            ranked.append((str(row["id"]), round(min(1.0, max(0.0, score)), 4), order))
    ranked.sort(key=lambda item: (-item[1], item[2]))
    shot.check_current()
    return shot, hits, [(row_id, score) for row_id, score, _ in ranked[:20]]
