"""Read and safely extend the translation table currently loaded by a WOLF RPG game.

WOLF data files are binary.  This module deliberately leaves them alone and only
uses the game's configured JSON translation table, which the installed MTool
runtime is already loading.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

KANA = re.compile(r"[\u3040-\u30ff]")
CJK = re.compile(r"[\u4e00-\u9fff]")
CONTROL = re.compile(r"[@\[\]<>={}\\/\\\\|]|[0-9０-９]|[A-Za-z]")


def _root(path: Path | str) -> Path:
    value = Path(path).resolve()
    return value if value.is_dir() else value.parent


def _table_path(root: Path) -> Path | None:
    marker = root / "lastLoadedTrsFile"
    try:
        name = marker.read_text(encoding="utf-8-sig").strip()
    except OSError:
        return None
    if not name or Path(name).name != name:
        return None
    candidate = root / name
    return candidate if candidate.is_file() and candidate.suffix.lower() == ".json" else None


def _load(root: Path) -> tuple[Path | None, dict[str, Any]]:
    table = _table_path(root)
    if table is None:
        return None, {}
    try:
        document = json.loads(table.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return table, {}
    if not isinstance(document, dict):
        return table, {}
    return table, document


def is_visible_source(value: str) -> bool:
    """Conservative filter for unfilled game-facing Japanese, never code fragments."""
    compact = value.strip()
    return (
        len(compact) >= 2
        and bool(KANA.search(compact))
        and not bool(CONTROL.search(compact))
        and any(character.isalpha() for character in compact)
    )


def visible_sources(path: Path | str) -> list[str]:
    _table, entries = _load(_root(path))
    return [source for source, target in entries.items() if isinstance(source, str) and (target == source or target == "") and is_visible_source(source)]


def inspect(path: Path | str) -> dict[str, Any]:
    root = _root(path)
    table, entries = _load(root)
    if table is None:
        return {"outcome": "unsupported", "source_count": 0, "message": "未找到游戏当前加载的 WOLF 译表。"}
    if not entries:
        return {"outcome": "unsupported", "source_count": 0, "message": "WOLF 译表不是有效的字符串映射。"}
    untranslated = visible_sources(root)
    translated = sum(1 for source, target in entries.items() if isinstance(source, str) and isinstance(target, str) and target.strip() and target != source and CJK.search(target))
    report: dict[str, Any] = {
        "table": str(table),
        "table_entries": len(entries),
        "translated_entries": translated,
        "source_count": len(untranslated),
        "untranslated_visible": len(untranslated),
    }
    if untranslated:
        return {"outcome": "ready", "message": f"已从当前 WOLF 译表识别出 {len(untranslated)} 条可汉化正文。", **report}
    if translated:
        return {"outcome": "already_zh", "message": "当前 WOLF 译表已覆盖可识别的正文，没有未翻译的可见日文。", **report}
    return {"outcome": "unsupported", "message": "译表中没有可确认写回的游戏正文。", **report}


def write_translation(path: Path | str, mapping: dict[str, str]) -> int:
    """Write approved translations only to an existing table in a copied game."""
    root = _root(path)
    table, entries = _load(root)
    if table is None or not entries:
        raise ValueError("未找到有效的 WOLF 译表。")
    allowed = set(visible_sources(root))
    if not isinstance(mapping, dict) or not mapping or set(mapping) - allowed:
        raise ValueError("译表含有未识别的原文。")
    updates: dict[str, str] = {}
    for source, target in mapping.items():
        if not isinstance(target, str) or not target.strip() or target == source:
            raise ValueError("译文不能为空或与原文相同。")
        updates[source] = target
    updated = dict(entries)
    updated.update(updates)
    table.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    readback = json.loads(table.read_text(encoding="utf-8"))
    if any(readback.get(source) != target for source, target in updates.items()):
        raise RuntimeError("译表写回校验失败。")
    return len(updates)
