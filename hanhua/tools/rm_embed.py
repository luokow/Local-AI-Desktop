# RPG Maker MV/MZ extract/inject matching Translator++ "MV/MZ Parser V2".
# Consecutive 401 lines after 101 are one cell joined by \n; writeback rebuilds 401 rows.
from __future__ import annotations

import argparse
import copy
import hashlib
import html
import json
import re
import shutil
import sys
import tempfile
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

KANA_RE = re.compile(r"[\u3040-\u30ff]")
JP_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")
MAX_DIALOG_LINE = 4
DISPLAY_TEXT = {"message", "choice", "scroll", "plugin_text"}
_require_kana = False
DB_FIELDS = {
    "Actors.json": ("name", "nickname", "profile"),
    "Classes.json": ("name",),
    "Skills.json": ("name", "description", "message1", "message2"),
    "Items.json": ("name", "description"),
    "Weapons.json": ("name", "description"),
    "Armors.json": ("name", "description"),
    "Enemies.json": ("name",),
    "States.json": ("name", "message1", "message2", "message3", "message4"),
    "Troops.json": ("name",),
    "MapInfos.json": ("name",),
}


def visible_kana(text: str) -> bool:
    # Style names, lookup arguments and plugin codes are not visible dialogue.
    visible = re.sub(r"\\[a-zA-Z]+\[[^\]\r\n]*\]", "", text)
    return bool(re.search(r"[ぁ-ゖァ-ヺ]", unicodedata.normalize("NFKC", visible)))


def is_jp(text: Any) -> bool:
    if not isinstance(text, str):
        return False
    if _require_kana:
        return bool(KANA_RE.search(text))
    return bool(JP_RE.search(text))


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def dump_json(path: Path, data: Any) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )


def add_item(items: dict[str, str], locations: dict[str, list[dict[str, Any]]], src: str, loc: dict[str, Any]) -> None:
    probe = src
    if loc.get("kind") == "plugin_text":
        # Detect half-width kana without changing the dictionary key, style
        # names or variable arguments. A style alone has no visible text.
        probe = unicodedata.normalize("NFKC", re.sub(r"\\[a-zA-Z]+\[[^\]\r\n]*\]", "", src))
    if not is_jp(probe) and not (loc.get("kind") in DISPLAY_TEXT and visible_kana(probe)):
        return
    items.setdefault(src, "")
    locations.setdefault(src, []).append(loc)


def _history_id(speaker, preceding):
    return hashlib.sha256(json.dumps([speaker, preceding], ensure_ascii=False).encode("utf8")).hexdigest()


def prior_record_matches(live, saved):
    """Migrate only a verifiable v1 history, without reusing it as model context."""
    if "following" in saved or not live.get("legacy_history") or "before" not in saved:
        return False
    return live["legacy_history"] == _history_id(saved.get("speaker"), saved["before"])


def _voice(params):
    name = params[4].strip() if len(params) > 4 and isinstance(params[4], str) else ""
    face = tuple(params[:2]) if len(params) >= 2 and params[0] else None
    return name, face


def _different_voice(left, right):
    # Explicit MZ names outrank portrait expressions. In MV use the complete
    # portrait reference when both commands identify one. Blank narration
    # without a name or portrait is not proof of a change of speaker.
    if left[0] and right[0]:
        return left[0] != right[0]
    return bool(left[1] and right[1] and left[1] != right[1])


# 357 stores [plugin, command, editor label, arguments]. These commands
# render args.text directly. A "text" key alone can also be a lookup key.
_PICTURE_COMMANDS = {("TextPicture", "set"), ("TextPictureEX", "set"), ("DTextPicture", "dText")}


def picture_text(params):
    if (isinstance(params, list) and len(params) >= 4
            and isinstance(params[0], str) and isinstance(params[1], str)
            and (params[0], params[1]) in _PICTURE_COMMANDS and isinstance(params[3], dict)):
        text = params[3].get("text")
        if isinstance(text, str):
            return text
    return None


def _extract_picture(params, items, locations, file_name, owner, index):
    text = picture_text(params)
    if text:
        add_item(items, locations, text, {
            "file": file_name, "kind": "plugin_text", "owner": owner, "index": index,
            "field": f"{params[0]}.{params[1]}.text",
        })


def extract_event_list(
    lst: list[Any],
    items: dict[str, str],
    locations: dict[str, list[dict[str, Any]]],
    file_name: str,
    owner: str,
) -> None:
    if not isinstance(lst, list):
        return
    i = 0
    prior_messages = []
    active_speaker: str | None = None
    prior_indent = None
    legacy_messages, legacy_speaker = [], None

    def history():
        values = {"speaker": active_speaker, "before": [text for _, text in prior_messages]}
        if legacy_messages != values["before"] or legacy_speaker != active_speaker:
            values["legacy_history"] = _history_id(legacy_speaker, legacy_messages)
        return values

    while i < len(lst):
        cmd = lst[i] or {}
        code = cmd.get("code")
        params = cmd.get("parameters") or []
        indent = cmd.get("indent", 0)
        # Adjacent dialogue only. Conditional jumps, choices and their
        # branches must not donate a previous line to a sibling branch.
        if indent != prior_indent or code not in (101, 102):
            prior_messages.clear()
            active_speaker = None
        prior_indent = indent
        if code == 101:
            voice = _voice(params)
            # Keep only the contiguous tail after the last known speaker
            # change, including when an unnamed text command intervened.
            for index in range(len(prior_messages) - 1, -1, -1):
                if _different_voice(prior_messages[index][0], voice):
                    del prior_messages[:index + 1]
                    break
            speaker = params[4] if len(params) >= 5 else None
            active_speaker = speaker if isinstance(speaker, str) else None
            legacy_speaker = active_speaker
            if is_jp(speaker):
                add_item(items, locations, speaker, {
                    "file": file_name, "kind": "speaker", "owner": owner, "index": i,
                })
            j = i + 1
            lines: list[str] = []
            while j < len(lst) and (lst[j] or {}).get("code") == 401:
                line = ((lst[j] or {}).get("parameters") or [""])[0]
                lines.append(line if isinstance(line, str) else str(line))
                j += 1
            if lines:
                following = (lst[j] or {}) if j < len(lst) else {}
                following_params = following.get("parameters") or []
                adjacent = following.get("indent", 0) == indent
                choices = following_params[0] if adjacent and following.get("code") == 102 and following_params and isinstance(following_params[0], list) else []
                next_lines = []
                if (adjacent and following.get("code") == 101
                        and not _different_voice(voice, _voice(following_params))):
                    k = j + 1
                    while k < len(lst) and (lst[k] or {}).get("code") == 401:
                        value = ((lst[k] or {}).get("parameters") or [""])[0]
                        next_lines.append(str(value))
                        k += 1
                add_item(items, locations, "\n".join(lines), {
                    "file": file_name, "kind": "message", "owner": owner,
                    "index": i, "count": len(lines), **history(), "after": choices,
                    **({"face":list(voice[1])} if voice[1] else {}),
                    "following": ["\n".join(next_lines)] if next_lines else [],
                })
                text = "\n".join(lines)
                prior_messages.append((voice, text))
                del prior_messages[:-2]
                legacy_messages = (legacy_messages + [text])[-2:]
            i = j
            continue
        if code == 105:
            j = i + 1
            lines = []
            while j < len(lst) and (lst[j] or {}).get("code") == 405:
                line = ((lst[j] or {}).get("parameters") or [""])[0]
                lines.append(line if isinstance(line, str) else str(line))
                j += 1
            if lines:
                add_item(items, locations, "\n".join(lines), {
                    "file": file_name, "kind": "scroll", "owner": owner,
                    "index": i, "count": len(lines),
                })
            i = j
            continue
        if code == 102 and params and isinstance(params[0], list):
            for ci, choice in enumerate(params[0]):
                if isinstance(choice, str) and (is_jp(choice) or visible_kana(choice)):
                    add_item(items, locations, choice, {
                        "file": file_name, "kind": "choice", "owner": owner,
                        "index": i, "choice": ci, **history(), "after": list(params[0]),
                    })
            prior_messages.clear()
            active_speaker = None
            i += 1
            continue
        if code == 357:
            _extract_picture(params, items, locations, file_name, owner, i)
        if code in (320, 324, 325) and len(params) >= 2 and is_jp(params[1]):
            add_item(items, locations, params[1], {
                "file": file_name, "kind": "actor_field", "owner": owner, "index": i,
            })
        i += 1


def extract_map(path: Path, items: dict[str, str], locations: dict[str, list[dict[str, Any]]]) -> None:
    data = load_json(path)
    name = path.name
    if is_jp(data.get("displayName")):
        add_item(items, locations, data["displayName"], {"file": name, "kind": "displayName"})
    events = data.get("events") or []
    for ev in events:
        if not ev:
            continue
        eid = ev.get("id")
        if is_jp(ev.get("name")):
            add_item(items, locations, ev["name"], {"file": name, "kind": "eventName", "eventId": eid})
        for pi, page in enumerate(ev.get("pages") or []):
            extract_event_list(
                page.get("list") or [], items, locations, name, f"event:{eid}:page:{pi}",
            )


def extract_common(path: Path, items: dict[str, str], locations: dict[str, list[dict[str, Any]]]) -> None:
    data = load_json(path)
    for ev in data or []:
        if not ev:
            continue
        eid = ev.get("id")
        if is_jp(ev.get("name")):
            add_item(items, locations, ev["name"], {"file": path.name, "kind": "ceName", "eventId": eid})
        extract_event_list(ev.get("list") or [], items, locations, path.name, f"common:{eid}")


def extract_db_array(path: Path, fields: tuple[str, ...], items: dict[str, str], locations: dict[str, list[dict[str, Any]]]) -> None:
    data = load_json(path)
    for obj in data or []:
        if not obj:
            continue
        oid = obj.get("id")
        if path.name == "Troops.json":
            for page, event in enumerate(obj.get("pages") or []):
                for index, cmd in enumerate(event.get("list") or []):
                    if cmd and cmd.get("code") == 357:
                        _extract_picture(cmd.get("parameters"), items, locations, path.name,
                                         f"troop:{oid}:page:{page}", index)
        for field in fields:
            val = obj.get(field)
            if is_jp(val):
                add_item(items, locations, val, {
                    "file": path.name, "kind": "db", "id": oid, "field": field,
                })


def extract_system(path: Path, items: dict[str, str], locations: dict[str, list[dict[str, Any]]]) -> None:
    data = load_json(path)
    for key in ("gameTitle", "currencyUnit"):
        if is_jp(data.get(key)):
            add_item(items, locations, data[key], {"file": path.name, "kind": "system", "field": key})
    terms = data.get("terms") or {}
    for group in ("basic", "commands", "params"):
        arr = terms.get(group) or []
        for i, val in enumerate(arr):
            if is_jp(val):
                add_item(items, locations, val, {
                    "file": path.name, "kind": "terms", "group": group, "index": i,
                })
    messages = terms.get("messages") or {}
    if isinstance(messages, dict):
        for k, val in messages.items():
            if is_jp(val):
                add_item(items, locations, val, {
                    "file": path.name, "kind": "termMessage", "key": k,
                })


def _window_title(data: bytes, manifest: bool, original: str, title: str) -> bytes | None:
    """Replace one plain RPG Maker title, preserving encodings, launch flags and save identity."""
    text = data.decode("utf-8-sig")
    if manifest:
        package = json.loads(text)
        window = package.get("window") if isinstance(package, dict) else None
        if not isinstance(window, dict) or window.get("title") != original:
            return None
        matches = list(re.finditer(r'"title"\s*:\s*("(?:[^"\\]|\\.)*")', text))
        if len(matches) != 1 or json.loads(matches[0][1]) != original:
            return None
        replacement = json.dumps(title, ensure_ascii=False)
    else:
        matches = list(re.finditer(r"<title>([^<]*)</title>", text, re.I))
        if len(matches) != 1 or html.unescape(matches[0][1]) != original:
            return None
        prefix = text[:matches[0].start()].lower()
        if "<head>" not in prefix or any(t in prefix for t in ("<script", "</head", "<!--", "<body")):
            return None
        replacement = html.escape(title, quote=False)
    if original == title:
        return data
    start, end = matches[0].span(1)
    updated = text[:start] + replacement + text[end:]
    if manifest:
        window["title"] = title
        if json.loads(updated) != package:
            return None
    return updated.encode("utf-8-sig" if data.startswith(b"\xef\xbb\xbf") else "utf8")


def sync_window_titles(source: Path, dest: Path, previous_data: Path | None = None) -> None:
    """Only touch a copy identical to the original or our exact previous title edit."""
    source, dest = source.resolve(), dest.resolve()
    if dest.is_relative_to(source) or source.is_relative_to(dest):
        return
    def read_title(folder):
        return json.loads((folder / "System.json").read_text(encoding="utf-8-sig")).get("gameTitle")
    try:
        src_data, dst_data = find_data_dir(source), find_data_dir(dest)
        if not src_data or not dst_data or not dst_data.resolve().is_relative_to(dest):
            return
        original, current = read_title(src_data), read_title(dst_data)
        previous = read_title(previous_data) if previous_data else original
        if not all(isinstance(v, str) and v.strip() and len(v) <= 512 and v.isprintable()
                   for v in (original, current, previous)):
            return
        index = src_data.parent.relative_to(source) / "index.html"
    except (OSError, ValueError, AttributeError):
        return
    for relative in (Path("package.json"), index):
        src, dst = source / relative, dest / relative
        try:
            if not all(p.is_file() and p.resolve() == p and p.stat().st_size <= 512 * 1024 for p in (src, dst)):
                continue
            raw, existing = src.read_bytes(), dst.read_bytes()
            manifest = relative.name == "package.json"
            if existing != raw and existing != _window_title(raw, manifest, original, previous):
                continue
            updated = _window_title(raw, manifest, original, current)
            if not updated or updated == existing:
                continue
            with tempfile.TemporaryDirectory(dir=dst.parent) as temp:
                pending = Path(temp) / dst.name
                pending.write_bytes(updated)
                if dst.resolve() == dst and dst.read_bytes() == existing:
                    pending.replace(dst)
        except (OSError, ValueError):
            # A customized or unreadable window caption never invalidates translated data.
            continue


def find_data_dir(game: Path) -> Path | None:
    game = game.resolve()
    if game.is_file():
        game = game.parent
    candidates = [game / "data", game / "www" / "data"]
    if game.name.lower() == "data":
        candidates.insert(0, game)
    if game.name.lower() == "www":
        candidates.insert(0, game / "data")
    for cand in candidates:
        if (cand / "System.json").is_file():
            return cand
    return None


def data_looks_encrypted(data_dir: Path) -> bool:
    path = data_dir / "System.json"
    if not path.is_file():
        return False
    raw = path.read_bytes()[:16].lstrip()
    if raw.startswith((b"{", b"[", b"\xef\xbb\xbf")):
        return False
    try:
        json.loads(path.read_text(encoding="utf-8-sig"))
        return False
    except (OSError, UnicodeError, json.JSONDecodeError):
        return True


def extract_game(
    data_dir: Path, *, require_kana: bool = False
) -> tuple[dict[str, str], dict[str, list[dict[str, Any]]]]:
    global _require_kana
    items: dict[str, str] = {}
    locations: dict[str, list[dict[str, Any]]] = {}
    prev = _require_kana
    _require_kana = require_kana
    try:
        return _extract_game(data_dir, items, locations)
    finally:
        _require_kana = prev


def _extract_game(
    data_dir: Path,
    items: dict[str, str],
    locations: dict[str, list[dict[str, Any]]],
) -> tuple[dict[str, str], dict[str, list[dict[str, Any]]]]:
    for path in sorted(data_dir.glob("Map*.json")):
        if path.name == "MapInfos.json":
            continue
        extract_map(path, items, locations)
    ce = data_dir / "CommonEvents.json"
    if ce.exists():
        extract_common(ce, items, locations)
    for fname, fields in DB_FIELDS.items():
        fpath = data_dir / fname
        if fpath.exists():
            extract_db_array(fpath, fields, items, locations)
    sys_path = data_dir / "System.json"
    if sys_path.exists():
        extract_system(sys_path, items, locations)
    # Existing per-source ordinals also identify review drafts and locked
    # edits. Append newly supported positions after all legacy occurrences.
    for rows in locations.values():
        if len(rows) > 1:
            rows.sort(key=lambda row: row["kind"] == "plugin_text")
    return items, locations


def rebuild_message(header: dict[str, Any], text: str) -> list[dict[str, Any]]:
    lines = str(text).replace("\r", "").split("\n")
    out: list[dict[str, Any]] = []
    indent = header.get("indent", 0)
    for n, line in enumerate(lines):
        if n % MAX_DIALOG_LINE == 0:
            out.append(copy.deepcopy(header))
        out.append({"code": 401, "indent": indent, "parameters": [line]})
    return out


def rebuild_scroll(header: dict[str, Any], text: str) -> list[dict[str, Any]]:
    lines = str(text).replace("\r", "").split("\n")
    out = [copy.deepcopy(header)]
    indent = header.get("indent", 0)
    for line in lines:
        out.append({"code": 405, "indent": indent, "parameters": [line]})
    return out


@dataclass
class InjectionReceipt:
    keys: set[str] = field(default_factory=set)
    locations: int = 0

    def record(self, source: str) -> None:
        self.keys.add(source)
        self.locations += 1


class _CheckedMapping(dict):
    """Filter raw tables once per game, not once per event."""
    picture_keys: set[str] | None = None


def _checked(trans):
    if isinstance(trans, _CheckedMapping):
        return trans
    from rm_text_review import writable
    return _CheckedMapping((k, v) for k, v in trans.items()
                           if isinstance(k, str) and k != v and writable(k, v))


def _inject_picture(params, trans, receipt):
    text = picture_text(params)
    if trans.picture_keys is not None and text not in trans.picture_keys:
        return
    if text is not None and (replacement := trans.get(text)) and replacement != text:
        params[3]["text"] = replacement
        if receipt is not None:
            receipt.record(text)


def inject_event_list(
    lst: list[Any], trans: dict[str, str], receipt: InjectionReceipt | None = None
) -> list[Any]:
    if not isinstance(lst, list):
        return lst
    trans = _checked(trans)
    out: list[Any] = []
    i = 0
    while i < len(lst):
        cmd = lst[i] or {}
        code = cmd.get("code")
        params = cmd.get("parameters") or []
        if code == 101:
            new_cmd = copy.deepcopy(cmd)
            if len(params) >= 5 and params[4] in trans and trans[params[4]]:
                source = params[4]
                replacement = trans[source]
                if replacement != source:
                    new_cmd["parameters"][4] = replacement
                    if receipt is not None:
                        receipt.record(source)
            j = i + 1
            lines: list[str] = []
            while j < len(lst) and (lst[j] or {}).get("code") == 401:
                line = ((lst[j] or {}).get("parameters") or [""])[0]
                lines.append(line if isinstance(line, str) else str(line))
                j += 1
            src = "\n".join(lines)
            dst = trans.get(src) if src in trans else None
            if dst:
                out.extend(rebuild_message(new_cmd, dst))
                if dst != src and receipt is not None:
                    receipt.record(src)
            else:
                out.append(new_cmd)
                out.extend(copy.deepcopy(lst[k]) for k in range(i + 1, j))
            i = j
            continue
        if code == 105:
            j = i + 1
            lines = []
            while j < len(lst) and (lst[j] or {}).get("code") == 405:
                line = ((lst[j] or {}).get("parameters") or [""])[0]
                lines.append(line if isinstance(line, str) else str(line))
                j += 1
            src = "\n".join(lines)
            dst = trans.get(src) if src in trans else None
            if dst:
                out.extend(rebuild_scroll(cmd, dst))
                if dst != src and receipt is not None:
                    receipt.record(src)
            else:
                out.append(copy.deepcopy(cmd))
                out.extend(copy.deepcopy(lst[k]) for k in range(i + 1, j))
            i = j
            continue
        if code == 102 and params and isinstance(params[0], list):
            new_cmd = copy.deepcopy(cmd)
            new_choices = []
            for choice in new_cmd["parameters"][0]:
                replacement = trans.get(choice) or choice
                new_choices.append(replacement)
                if replacement != choice and receipt is not None:
                    receipt.record(choice)
            new_cmd["parameters"][0] = new_choices
            out.append(new_cmd)
            i += 1
            continue
        if code in (320, 324, 325) and len(params) >= 2:
            new_cmd = copy.deepcopy(cmd)
            src = new_cmd["parameters"][1]
            if src in trans and trans[src]:
                replacement = trans[src]
                if replacement != src:
                    new_cmd["parameters"][1] = replacement
                    if receipt is not None:
                        receipt.record(src)
            out.append(new_cmd)
            i += 1
            continue
        out.append(copy.deepcopy(cmd))
        if code == 357:
            _inject_picture(out[-1].get("parameters"), trans, receipt)
        i += 1
    return out


def inject_map(path: Path, trans: dict[str, str], receipt: InjectionReceipt | None = None) -> None:
    data = load_json(path)
    dn = data.get("displayName")
    if dn in trans and trans[dn] and trans[dn] != dn:
        data["displayName"] = trans[dn]
        if receipt is not None:
            receipt.record(dn)
    events = data.get("events") or []
    for ev in events:
        if not ev:
            continue
        if ev.get("name") in trans and trans[ev["name"]] and trans[ev["name"]] != ev["name"]:
            source = ev["name"]
            ev["name"] = trans[source]
            if receipt is not None:
                receipt.record(source)
        for page in ev.get("pages") or []:
            page["list"] = inject_event_list(page.get("list") or [], trans, receipt)
    dump_json(path, data)


def inject_common(path: Path, trans: dict[str, str], receipt: InjectionReceipt | None = None) -> None:
    data = load_json(path)
    for ev in data or []:
        if not ev:
            continue
        if ev.get("name") in trans and trans[ev["name"]] and trans[ev["name"]] != ev["name"]:
            source = ev["name"]
            ev["name"] = trans[source]
            if receipt is not None:
                receipt.record(source)
        ev["list"] = inject_event_list(ev.get("list") or [], trans, receipt)
    dump_json(path, data)


def inject_db_array(
    path: Path, fields: tuple[str, ...], trans: dict[str, str], receipt: InjectionReceipt | None = None
) -> None:
    trans = _checked(trans)
    data = load_json(path)
    for obj in data or []:
        if not obj:
            continue
        if path.name == "Troops.json":
            for event in obj.get("pages") or []:
                for cmd in event.get("list") or []:
                    if cmd and cmd.get("code") == 357:
                        _inject_picture(cmd.get("parameters"), trans, receipt)
        for field in fields:
            val = obj.get(field)
            if val in trans and trans[val] and trans[val] != val:
                obj[field] = trans[val]
                if receipt is not None:
                    receipt.record(val)
    dump_json(path, data)


def inject_system(path: Path, trans: dict[str, str], receipt: InjectionReceipt | None = None) -> None:
    data = load_json(path)
    for key in ("gameTitle", "currencyUnit"):
        val = data.get(key)
        if val in trans and trans[val] and trans[val] != val:
            data[key] = trans[val]
            if receipt is not None:
                receipt.record(val)
    terms = data.get("terms") or {}
    for group in ("basic", "commands", "params"):
        arr = terms.get(group) or []
        translated = []
        for value in arr:
            replacement = trans.get(value) or value
            translated.append(replacement)
            if replacement != value and receipt is not None:
                receipt.record(value)
        terms[group] = translated
    messages = terms.get("messages") or {}
    if isinstance(messages, dict):
        for k, val in list(messages.items()):
            if val in trans and trans[val] and trans[val] != val:
                messages[k] = trans[val]
                if receipt is not None:
                    receipt.record(val)
    dump_json(path, data)


def inject_game(
    data_dir: Path, trans: dict[str, str], *, return_receipt: bool = False
) -> int | InjectionReceipt:
    filled = _checked(trans)
    receipt = InjectionReceipt()
    for path in sorted(data_dir.glob("Map*.json")):
        if path.name == "MapInfos.json":
            inject_db_array(path, ("name",), filled, receipt)
        else:
            inject_map(path, filled, receipt)
    ce = data_dir / "CommonEvents.json"
    if ce.exists():
        inject_common(ce, filled, receipt)
    for fname, fields in DB_FIELDS.items():
        fpath = data_dir / fname
        if fpath.exists() and fname != "MapInfos.json":
            inject_db_array(fpath, fields, filled, receipt)
    sys_path = data_dir / "System.json"
    if sys_path.exists():
        inject_system(sys_path, filled, receipt)
    return receipt if return_receipt else len(receipt.keys)


def cmd_extract(args: argparse.Namespace) -> int:
    data_dir = find_data_dir(Path(args.game))
    if data_dir is None:
        print("missing data dir", file=sys.stderr)
        return 1
    items, locations = extract_game(data_dir)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "ManualTransFile.json").write_text(
        json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out / "locations.json").write_text(
        json.dumps({"count": len(items), "locations": locations}, ensure_ascii=False),
        encoding="utf-8",
    )
    actors = data_dir / "Actors.json"
    if actors.exists():
        shutil.copy2(actors, out / "Actors.json")
    print(f"extracted {len(items)} unique strings -> {out / 'ManualTransFile.json'}")
    return 0


def cmd_inject(args: argparse.Namespace) -> int:
    trans_path = Path(args.trans)
    trans = json.loads(trans_path.read_text(encoding="utf-8-sig"))
    if not isinstance(trans, dict):
        print("translation file is not a JSON object", file=sys.stderr)
        return 1
    data_dir = find_data_dir(Path(args.game))
    if data_dir is None:
        print("missing data dir", file=sys.stderr)
        return 1
    checked = _checked(trans)
    filled = inject_game(data_dir, checked)
    empty = sum(1 for k, v in trans.items() if not v or v == k)
    print(f"injected {filled} translations, {empty} still empty/identity, "
          f"{len(trans)-empty-len(checked)} unsafe retained for review")
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    trans = json.loads(Path(args.trans).read_text(encoding="utf-8-sig"))
    total = len(trans)
    filled = sum(1 for k, v in trans.items() if v and v != k)
    jp_left = sum(1 for v in trans.values() if is_jp(v) and v)
    print(f"total={total} filled={filled} still_jp={jp_left}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract")
    e.add_argument("--game", required=True)
    e.add_argument("--out", required=True)
    i = sub.add_parser("inject")
    i.add_argument("--game", required=True)
    i.add_argument("--trans", required=True)
    s = sub.add_parser("stats")
    s.add_argument("--trans", required=True)
    args = p.parse_args()
    if args.cmd == "extract":
        return cmd_extract(args)
    if args.cmd == "inject":
        return cmd_inject(args)
    return cmd_stats(args)


if __name__ == "__main__":
    raise SystemExit(main())
