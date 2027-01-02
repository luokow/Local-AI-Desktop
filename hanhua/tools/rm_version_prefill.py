"""Strict, memory-only first-pass reuse for an explicitly selected RPG Maker version."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

import local_qwen
import game_catalog
import rm_embed
import rm_choice_review
import rm_version_bridge
import rm_text_review


_REQUIRED = ("source.txt", "ManualTransFile.json", "locations.json")
_MANUAL_KEYS = ("overrides", "kept", "global_locks", "global_previous", "characters")


def _linked(path: Path) -> bool:
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def _regular_file(path: Path) -> bool:
    try:
        return path.is_file() and not _linked(path)
    except OSError:
        return False


def _source_from(work: Path) -> Path | None:
    record = work / "source.txt"
    if not _regular_file(record):
        return None
    try:
        source = Path(record.read_text(encoding="utf-8-sig").strip())
        if not source.is_absolute():
            return None
        data = rm_embed.find_data_dir(source)
        if not source.is_dir() or _linked(source) or data is None or _linked(data):
            return None
        return source.resolve()
    except (OSError, ValueError):
        return None


def _load(path: Path, expected: type) -> Any | None:
    if not _regular_file(path):
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, TypeError):
        return None
    return value if isinstance(value, expected) else None


def _read_old(source: Path, old: Path) -> tuple[Path, dict[str, str], dict[str, list[dict]], dict] | None:
    """Read only a complete, unlinked old task. Never treat partial state as reusable."""
    old = Path(old)
    if not old.is_dir() or _linked(old) or any(not _regular_file(old / name) for name in _REQUIRED):
        return None
    old_source = _source_from(old)
    if old_source is None or old_source == source or not rm_version_bridge.same_project(
            rm_version_bridge.project_identity(old_source), rm_version_bridge.project_identity(source)):
        return None
    translations = _load(old / "ManualTransFile.json", dict)
    location_book = _load(old / "locations.json", dict)
    if translations is None or location_book is None or not isinstance(location_book.get("locations"), dict):
        return None
    locations = location_book["locations"]
    if (not all(isinstance(key, str) and isinstance(value, str) for key, value in translations.items())
            or not all(isinstance(key, str) and isinstance(value, list) and all(isinstance(row, dict) for row in value)
                       for key, value in locations.items())):
        return None
    review_path = old / "正文复核.json"
    decisions = {} if not review_path.exists() else _load(review_path, dict)
    if decisions is None:
        return None
    return old_source, translations, locations, decisions


def discover(source: Path, work_root: Path) -> list[Path]:
    """List only direct old-task folders with independently verifiable same-project evidence."""
    source = Path(source).resolve()
    root = Path(work_root)
    if not source.is_dir() or _linked(source) or not root.is_dir() or _linked(root):
        return []
    found = []
    try:
        children = sorted(root.iterdir(), key=lambda item: item.name.casefold())
    except OSError:
        return []
    for child in children:
        if _read_old(source, child) is not None:
            found.append(child.resolve())
    return found


def _terms(value: Any) -> list[dict[str, str]]:
    if isinstance(value, str):
        return local_qwen.local_terms(value)
    if isinstance(value, Mapping):
        return [{"source": str(key), "target": str(target)} for key, target in value.items()
                if isinstance(key, str) and isinstance(target, str) and key and target]
    if isinstance(value, list):
        return [{"source": row["source"], "target": row["target"]} for row in value
                if isinstance(row, Mapping) and isinstance(row.get("source"), str)
                and isinstance(row.get("target"), str) and row["source"] and row["target"]]
    return []


def _manual_sources(decisions: Mapping[str, Any]) -> set[str]:
    result: set[str] = set()
    for source in decisions.get("kept", ()) if isinstance(decisions.get("kept"), list) else ():
        if isinstance(source, str): result.add(source)
    for source in decisions.get("global_locks", ()) if isinstance(decisions.get("global_locks"), list) else ():
        if isinstance(source, str): result.add(source)
    for source in (decisions.get("global_previous") or {}):
        if isinstance(source, str): result.add(source)
    for edit in (decisions.get("overrides") or {}).values():
        if isinstance(edit, Mapping) and isinstance(edit.get("source"), str): result.add(edit["source"])
    def scan(value: Any) -> None:
        if isinstance(value, Mapping):
            for key, item in value.items():
                if key in {"source", "target", "previous"} and isinstance(item, str): result.add(item)
                scan(item)
        elif isinstance(value, list):
            for item in value: scan(item)
    scan(decisions.get("characters", {}))
    return result


def _matched(source: str, old_rows: list[dict], current_rows: list[dict], *,
             old_actions: Mapping[int, tuple[str, str]], current_actions: Mapping[int, tuple[str, str]]) -> list[tuple[int, int, str]] | None:
    matched = rm_version_bridge.match_locations(source, old_rows, current_rows,
                                                 old_actions=old_actions, current_actions=current_actions)
    # A moved event is eligible only when bridge found exactly one full contextual
    # mapping.  This keeps insertion/renumbering usable without ordinal reuse.
    if matched["review"] or len(old_rows) != len(current_rows) or len(matched["safe"]) != len(old_rows):
        return None
    return matched["safe"]


def _record(data: Path, location: Mapping[str, Any], tables: dict) -> Any | None:
    """Snapshot the full database record, including its description and effects."""
    if location.get("kind") != "db":
        return ()
    name, ident = location.get("file"), location.get("id")
    if not isinstance(name, str) or Path(name).name != name or not name.endswith(".json") or type(ident)!=int:
        return None
    try:
        path = data / name
        if path not in tables:
            tables[path] = rm_embed.load_json(path) if _regular_file(path) else None
        value = tables[path]
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(value, list) or not 0 < ident < len(value) or not isinstance(value[ident], dict):
        return None
    row = value[ident]
    return row if row.get("id") == ident else None


def _same_database_evidence(old_data: Path, current_data: Path, old_rows: list[dict], current_rows: list[dict],
                            pairs: list[tuple[int, int, str]], tables=None) -> bool:
    tables = {} if tables is None else tables
    for old_index, current_index, _ in pairs:
        old, current = old_rows[old_index], current_rows[current_index]
        before, after = _record(old_data, old, tables), _record(current_data, current, tables)
        if before is None or after is None or before != after:
            return False
    return True


def prefill(state, old: Path, terms) -> int:
    """Fill only current empty mappings; this function deliberately never saves any file."""
    try:
        state.check_current()
        source = Path(state.source).resolve()
        current_data = rm_embed.find_data_dir(source)
    except (AttributeError, OSError, ValueError):
        return 0
    if current_data is None or _linked(source) or _linked(current_data):
        return 0
    parsed = _read_old(source, Path(old))
    if parsed is None:
        return 0
    old_source, old_translations, old_locations, decisions = parsed
    old_data = rm_embed.find_data_dir(old_source)
    if old_data is None:
        return 0
    excluded = _manual_sources(decisions)
    excluded.update(_manual_sources(state.state if isinstance(state.state, Mapping) else {}))
    glossary = _terms(terms)
    # Rows are the public state view; take one snapshot before any in-memory edits.
    current_rows = state.rows(terms=glossary)
    current_by_source: dict[str, list[dict]] = {}
    for row in current_rows:
        current_by_source.setdefault(row["source"], []).append(row)
    old_actions = rm_choice_review.inspect_choices(old_data, old_locations, include_dialogue_branches=True)
    current_actions = rm_choice_review.inspect_choices(current_data, state.locations, include_dialogue_branches=True)
    old_quality = game_catalog.inspect_translations(game_catalog.build_catalog(old_data), old_translations,
                                                     locations=old_locations, terms=glossary)
    excluded.update(issue["source"] for issue in old_quality if "名称与用途待核" in issue.get("tags", ()))
    changed = 0
    tables = {}
    for text, old_translation in old_translations.items():
        if (not old_translation or old_translation == text or text in excluded or text not in state.translations
                or state.translations.get(text) or any(local_qwen.matched_terms(text, glossary))):
            continue
        old_rows, locations = old_locations.get(text), state.locations.get(text)
        if not isinstance(old_rows, list) or not old_rows or not isinstance(locations, list) or not locations:
            continue
        if not rm_version_bridge.check_portraits(old_data,current_data,old_rows,locations,tables):
            continue
        pairs = _matched(text, old_rows, locations, old_actions=old_actions, current_actions=current_actions)
        if pairs is None:
            continue
        if not _same_database_evidence(old_data, current_data, old_rows, locations, pairs,tables):
            continue
        try:
            rows = current_by_source.get(text, [])
            if len(rows) != len(locations) or any(row["translation"] or state.checks(row, old_translation) for row in rows):
                continue
            rm_text_review.validate_translation(text, old_translation)
        except (AttributeError, TypeError, ValueError):
            continue
        state.translations[text] = old_translation
        changed += 1
    return changed
