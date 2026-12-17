"""Small, local-only evidence hints for a single RPG Maker game's term review."""
from __future__ import annotations

import json
import re
from pathlib import Path


_MAX_CLASSES = 256
_MAX_LEARNINGS = 64
_MAX_TERMS = 32
_MAX_EXAMPLES = 2
_MAX_SPEAKERS = 24
_TERM_KINDS = frozenset({"技能", "职业", "地点", "道具", "武器", "防具", "状态", "敌人", "敌群"})


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _read_classes(book: dict) -> list:
    """Read only the bounded class table named by this catalog, or nothing."""
    try:
        root = Path(book.get("data_dir", ""))
        if not root.is_absolute() or not root.is_dir() or (root/"Classes.json").resolve()!=root/"Classes.json":
            return []
        value = json.loads((root / "Classes.json").read_text(encoding="utf-8-sig"))
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return []
    return value[:_MAX_CLASSES] if isinstance(value, list) else []


def _learning(book: dict) -> list[dict]:
    """Attach only explicit Class.learnings -> Skills references to skill records."""
    by_evidence = book.get("by_evidence", {}) if isinstance(book, dict) else {}
    if not isinstance(by_evidence, dict):
        return []
    found: dict[str, list[str]] = {}
    for klass in _read_classes(book):
        if not isinstance(klass, dict):
            continue
        class_name = _text(klass.get("name"))
        if not class_name:
            continue
        learnings = klass.get("learnings")
        if not isinstance(learnings, list):
            continue
        for learn in learnings[:_MAX_LEARNINGS]:
            if not isinstance(learn, dict):
                continue
            level, skill_id = learn.get("level"), learn.get("skillId")
            if not isinstance(level, int) or level < 1 or not isinstance(skill_id, int) or skill_id < 1:
                continue
            record = by_evidence.get(f"Skills.json:{skill_id}:name")
            if not isinstance(record, dict) or not _text(record.get("name")):
                continue
            text = f"职业「{class_name}」Lv {level} 学会"
            found.setdefault(_text(record["name"]), []).append(text)
    result = []
    for source, values in sorted(found.items()):
        text = "；".join(dict.fromkeys(values))[:240]
        record = next((value for value in by_evidence.values()
                       if isinstance(value, dict) and value.get("file") == "Skills.json" and value.get("name") == source), None)
        if record is not None:
            record["learning"] = text
            result.append({"source": source, "text": text})
    return result


def _strings(source: str, context) -> list[str]:
    result = [source]
    if not isinstance(context, dict):
        return result
    for value in context.values():
        if isinstance(value, str):
            result.append(value)
        elif isinstance(value, list):
            result.extend(item for item in value[:8] if isinstance(item, str))
    return result


def _known_terms(book: dict) -> dict[str, dict]:
    result = {}
    by_name = book.get("by_name", {}) if isinstance(book, dict) else {}
    if not isinstance(by_name, dict):
        return result
    for name, records in by_name.items():
        if not isinstance(name, str) or len(name.strip()) < 2 or not isinstance(records, list):
            continue
        unique = {(record.get("file"), record.get("id")) for record in records if isinstance(record, dict)}
        if len(unique) != 1 or len(records) != 1:
            continue
        record = records[0]
        if record.get("kind") in _TERM_KINDS:
            result[name] = record
    return result


def _scene_terms(book: dict, contexts: dict, locations: dict) -> list[dict]:
    known, result = _known_terms(book), []
    occurrences: dict[str, list[str]] = {name: [] for name in known}
    for source, context in list(contexts.items())[:512] if isinstance(contexts, dict) else []:
        if not isinstance(source, str) or not isinstance(locations.get(source), list):
            continue
        sample = "\n".join(_strings(source, context))[:1600]
        for name in known:
            if name in sample:
                occurrences[name].append(source)
    for name, sources in sorted(occurrences.items()):
        unique = list(dict.fromkeys(sources))
        if len(unique) < 2:
            continue
        record = known[name]
        result.append({"source": name, "kind": record["kind"], "count": len(unique),
                       "examples": unique[:_MAX_EXAMPLES], "evidence": dict(record["evidence"])})
        if len(result) >= _MAX_TERMS:
            break
    return result


def _speakers(book: dict, contexts: dict, locations: dict) -> list[dict]:
    actors = {name for name, rows in (book.get("by_name", {}) or {}).items()
              if isinstance(name, str) and isinstance(rows, list) and len(rows) == 1
              and isinstance(rows[0], dict) and rows[0].get("kind") == "角色"}
    found: dict[str, list[tuple[str, dict]]] = {}
    for source, places in list(locations.items())[:512] if isinstance(locations, dict) else []:
        if not isinstance(source, str) or not isinstance(places, list) or source not in contexts:
            continue
        for point in places[:16]:
            if not isinstance(point, dict):
                continue
            speaker = _text(point.get("speaker"))
            if speaker in actors and point.get("kind") == "message":
                found.setdefault(speaker, []).append((source, point))
    result = []
    for speaker, uses in sorted(found.items()):
        if len(uses) < 2:
            continue
        examples = list(dict.fromkeys(source for source, _ in uses))[:_MAX_EXAMPLES]
        points = []
        for _, point in uses:
            trace = {key: point[key] for key in ("file", "owner", "index") if key in point}
            if trace and trace not in points:
                points.append(trace)
            if len(points) >= _MAX_EXAMPLES:
                break
        result.append({"source": speaker, "count": len(uses), "examples": examples, "locations": points})
        if len(result) >= _MAX_SPEAKERS:
            break
    return result


def enrich(book: dict, contexts: dict, locations: dict) -> dict:
    """Return serializable hints and add only verified explicit skill learning text.

    It reads at most Classes.json for the current catalog and examines at most
    512 caller-supplied scene entries.  It never consults user memory, remote
    data, or game files outside the catalog's data directory.
    """
    if not isinstance(book, dict):
        return {"version": 1, "learning": [], "terms": [], "speakers": []}
    contexts = contexts if isinstance(contexts, dict) else {}
    locations = locations if isinstance(locations, dict) else {}
    # Exclude bulk DB rows from the scene budget. A large item list often
    # precedes the first map, so taking the first N keys would hide dialogue.
    scenes = {}
    points = {}
    mentions = {}
    for src, places in locations.items():
        if not isinstance(src,str) or not isinstance(places,list):
            continue
        sample = [p for p in places[:16] if isinstance(p,dict) and p.get("kind")=="message"]
        if not sample:
            continue
        scenes[src]=contexts.get(src,{})
        points[src]=sample
        for match in re.finditer(r"([ァ-ヺー一-鿿]{2,12}(?:王国|帝国|騎士団|教団|商会|同盟|学院|ギルド))|(?:『([^『』\n]{2,14})』)",src[:600]):
            term=match[1] or match[2]
            if term in book.get("by_name",{}) or re.search(r"[\\\[\]{}<>]",term):
                continue
            key=(term,"组织或地区" if match[1] else "反复引用的称呼")
            mentions.setdefault(key,{})[src]={k:sample[0][k] for k in ("file","owner","index","speaker") if k in sample[0]}
        if len(scenes)>=512:
            break
    info = {"version": 1, "learning": _learning(book), "terms": _scene_terms(book,scenes,points),
            "speakers": _speakers(book,scenes,points)}
    for (term,kind),examples in mentions.items():
        if len(examples)>=2 and len(info["terms"])<_MAX_TERMS:
            info["terms"].append(dict(source=term,kind=kind,count=len(examples),
                examples=list(examples)[:2],locations=list(examples.values())[:2]))
    return info
