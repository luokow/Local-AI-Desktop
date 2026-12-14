"""Extract the player-facing fields of Dialogic 1 timeline JSON files."""
from __future__ import annotations

import json
import re

import godot_text


_FIELDS = {
    "dialogic_001": "text",
    "dialogic_010": "question",
    "dialogic_011": "choice",
}
_MARKERS = re.compile(r"\[/?[A-Za-z][^\]]*\]|\{[A-Za-z_][\w.]*\}|%(?:\d+\$)?[sd]|:[A-Za-z_][\w-]*:")


def _timeline(raw: bytes) -> tuple[dict, str, bool]:
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    value = json.loads(text)
    if not isinstance(value, dict) or not isinstance(value.get("events"), list):
        raise ValueError("Dialogic 1 时间线 JSON 格式未识别。")
    return value, "\r\n" if "\r\n" in text else "\n", bom


def _fields(value: dict):
    for event in value["events"]:
        if not isinstance(event, dict):
            raise ValueError("Dialogic 1 时间线事件格式未识别。")
        field = _FIELDS.get(event.get("event_id"))
        if (field and isinstance(event.get(field), str)
                and godot_text._is_visible_text(_MARKERS.sub("", event[field]))):
            yield event, field


def sources(raw: bytes) -> list[str]:
    value, _, _ = _timeline(raw)
    return [event[field] for event, field in _fields(value)]


def translate(raw: bytes, mapping: dict[str, str]) -> tuple[bytes, set[str]]:
    value, newline, bom = _timeline(raw)
    used: set[str] = set()
    for event, field in _fields(value):
        source = event[field]
        if source in mapping:
            if _MARKERS.findall(source) != _MARKERS.findall(mapping[source]):
                raise ValueError("Dialogic 1 译文改变了 BBCode 或角色变量标记。")
            event[field] = mapping[source]
            used.add(source)
    if not used:
        return raw, used
    result = json.dumps(value, ensure_ascii=False, indent="\t").replace("\n", newline) + newline
    return (("\ufeff" if bom else "") + result).encode("utf-8"), used


def character_sources(raw: bytes) -> list[str]:
    value, _, _ = _character(raw)
    if not isinstance(value.get("display_name_bool"), bool):
        return []
    field = "display_name" if value["display_name_bool"] else "name"
    name = value.get(field)
    return [name] if _character_name(name) else []


def translate_character(raw: bytes, mapping: dict[str, str]) -> tuple[bytes, set[str]]:
    value, newline, bom = _character(raw)
    if not isinstance(value.get("display_name_bool"), bool):
        return raw, set()
    field = "display_name" if value["display_name_bool"] else "name"
    source = value.get(field)
    if not _character_name(source) or source not in mapping:
        return raw, set()
    if _MARKERS.findall(source) != _MARKERS.findall(mapping[source]):
        raise ValueError("Dialogic 1 角色译文改变了 BBCode、变量或表情标记。")
    # Dialogic 1 uses name for lookups/references.  Its documented display-name
    # switch lets us localize what is rendered without breaking those references.
    value["display_name"] = mapping[source]
    value["display_name_bool"] = True
    result = json.dumps(value, ensure_ascii=False, indent="\t").replace("\n", newline) + newline
    return (("\ufeff" if bom else "") + result).encode("utf-8"), {source}


def _character_name(value: object) -> bool:
    return isinstance(value, str) and godot_text._is_visible_text(_MARKERS.sub("", value))


def _character(raw: bytes) -> tuple[dict, str, bool]:
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    value = json.loads(text)
    if not isinstance(value, dict) or "events" in value or not isinstance(value.get("id"), str):
        raise ValueError("Dialogic 1 角色 JSON 格式未识别。")
    return value, "\r\n" if "\r\n" in text else "\n", bom
