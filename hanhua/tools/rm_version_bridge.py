"""Conservative evidence matching for RPG Maker task upgrades.

This module never writes a game, translation table, or review record.  Callers
show its suggestions and must explicitly choose any migration.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import base64
import json
from pathlib import Path
from typing import Any, Mapping

import rm_embed


PENDING="旧版沿用写入中.json"


def _paths(work):
    from game_texture_files import linked
    path=work.work/PENDING
    for item in (work.translation_path,work.review_path,path):
        if linked(item) or item.resolve().parent!=work.work or item.exists() and (not item.is_file() or item.stat().st_nlink!=1):
            raise ValueError("沿用记录路径异常，未写回。")
    return path


def _recover(work,path):
    import translation_memory as tm
    from story_changes import _hash,_put
    info=json.loads(path.read_text("utf-8"))
    if info.get("owner")!=[str(work.source),str(work.dest),str(work.work)]:
        raise ValueError("上次沿用记录不属于当前任务。")
    now=tm.file_revision(work.review_path)
    table=tm.file_revision(work.translation_path)
    if now==info["committed"] and table==info["after"]:
        path.unlink()
        return
    if now!=info["initial"] or table not in (info["before"],info["after"]):
        raise ValueError("中断后记录出现新修改，保留新内容与备份。")
    if table!=info["before"]:
        data=base64.b64decode(info["original"],validate=True)
        if _hash(data)!=info["before"]:raise ValueError("译表备份校验失败。")
        _put(work.translation_path,data,table)
    path.unlink()


def recover_work(work):
    from game_texture_files import texture_access
    with texture_access(work.dest,inspect_only=True):
        path=_paths(work)
        if path.exists():_recover(work,path)


def commit_work(work,table,state):
    """A crash between the translation and review files must not apply half a decision."""
    from game_texture_files import texture_access
    from rm_text_review import _atomic_json
    from story_changes import _hash,_put
    import translation_memory as tm
    with texture_access(work.dest,inspect_only=True):
        path=_paths(work)
        if path.exists():raise ValueError("请重新打开复核，完成上次中断的沿用。")
        work.check_review_inputs()
        before=work.translation_path.read_bytes()
        if json.loads(before.decode("utf-8-sig"))!=work.translations:
            raise ValueError("本版译表变化，请重新核对。")
        after=before if table==work.translations else json.dumps(table,ensure_ascii=False,indent=2).encode("utf8")
        updated=json.dumps(state,ensure_ascii=False,indent=2).encode("utf8")
        if before!=after:
            _atomic_json(path,dict(owner=[str(work.source),str(work.dest),str(work.work)],
                initial=work._revision,committed=_hash(updated),before=_hash(before),after=_hash(after),
                original=base64.b64encode(before).decode("ascii")))
        try:
            if before!=after:_put(work.translation_path,after,_hash(before))
            if tm.file_revision(work.translation_path)!=_hash(after):
                raise ValueError("沿用期间译表发生变化。")
            _put(work.review_path,updated,work._revision)
            if tm.file_revision(work.review_path)!=_hash(updated):
                raise ValueError("沿用记录写后核对未通过。")
        except Exception:
            if path.exists():_recover(work,path)
            raise
        work._revision=_hash(updated)
        work.state=state
        work.translations=table
        if path.exists():path.unlink()


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _fingerprint(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def project_identity(source: Path) -> dict[str, Any] | None:
    """Return a cautious family marker for one readable RPG Maker source."""
    data = rm_embed.find_data_dir(Path(source))
    if data is None:
        return None
    try:
        system = rm_embed.load_json(data / "System.json")
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(system, dict) or not isinstance(system.get("gameTitle"), str) or not system["gameTitle"].strip():
        return None
    anchors: list[str] = []
    for name in ("Actors.json", "Classes.json", "Skills.json", "Items.json", "Weapons.json", "Armors.json"):
        try:
            rows = rm_embed.load_json(data / name)
        except (OSError, ValueError, TypeError):
            continue
        if not isinstance(rows, list):
            continue
        for row in rows:
            value = row.get("name") if isinstance(row, dict) else None
            if isinstance(value, str) and value.strip():
                anchors.append(value.strip())
                if len(anchors) >= 24:
                    break
        if len(anchors) >= 24:
            break
    return {"title": system["gameTitle"].strip(), "anchors": anchors}


def same_project(left: Mapping[str, Any] | None, right: Mapping[str, Any] | None) -> bool:
    """Require title plus a stable shared catalogue anchor, never title alone."""
    if not isinstance(left, Mapping) or not isinstance(right, Mapping):
        return False
    if not left.get("title") or left.get("title") != right.get("title"):
        return False
    lset = {str(v) for v in left.get("anchors", ()) if str(v).strip()}
    rset = {str(v) for v in right.get("anchors", ()) if str(v).strip()}
    # A one-name overlap is too easy for same-name unrelated games.  Two shared
    # raw names keep genuine update candidates usable when the catalogue grows.
    return len(lset.intersection(rset)) >= 2


def _dialogue_signature(location: Mapping[str, Any], action: tuple[str, str] | None) -> tuple[Any, ...] | None:
    if location.get("kind") not in ("message", "choice"):
        return None
    speaker = location.get("speaker")
    before = location.get("before")
    if not isinstance(speaker, str) or not speaker.strip() or not isinstance(before, list) or not before or not isinstance(before[-1], str):
        return None
    action = action or ("", "")
    # Choices require the inspected branch action.  Dialogue preserves any
    # following choice/line and branch fingerprint so a changed meaning stops.
    if location.get("kind") == "choice" and not action[0]:
        return None
    return (
        location.get("kind"), speaker.strip(), before[-1],_json(location.get("face")),
        tuple(location.get("after", ()) if isinstance(location.get("after"), list) else ()),
        location.get("following", [None])[0] if isinstance(location.get("following"), list) and location.get("following") else None,
        location.get("branch"), action[0], action[1], location.get("choice"),
    )


def _catalogue_signature(location: Mapping[str, Any]) -> tuple[Any, ...] | None:
    if location.get("kind") != "db":
        return None
    file, field, ident = location.get("file"), location.get("field"), location.get("id")
    if not isinstance(file, str) or not isinstance(field, str) or not isinstance(ident, int):
        return None
    return file, field, ident


def _exact_signature(location: Mapping[str, Any]) -> tuple[Any, ...]:
    return tuple(_json(location.get(key)) for key in (
        "file", "kind", "owner", "index", "count", "choice", "field", "id", "eventId", "group", "key", "speaker", "before", "after", "following", "branch","face",
    ))


def _exact_is_safe(old: Mapping[str, Any], current: Mapping[str, Any], old_actions, current_actions) -> bool:
    """An unchanged choice still needs the inspected action evidence to agree."""
    if _exact_signature(old) != _exact_signature(current):
        return False
    if old.get("kind") != "choice":
        return True
    old_action, current_action = old_actions.get(id(old)), current_actions.get(id(current))
    return bool(old_action and current_action and old_action[0] and current_action[0] and old_action == current_action)


def match_locations(source: str, old_rows: list[dict[str, Any]], current_rows: list[dict[str, Any]], *,
                    old_actions: Mapping[int, tuple[str, str]], current_actions: Mapping[int, tuple[str, str]]) -> dict[str, list[Any]]:
    """Return one-to-one exact or moved matches. Ambiguity is always review-only."""
    safe: list[tuple[int, int, str]] = []
    review: list[int] = []
    used: set[int] = set()
    for old_index, old in enumerate(old_rows):
        exact = [i for i, live in enumerate(current_rows)
                 if _exact_is_safe(old, live, old_actions, current_actions)]
        if len(exact) == 1 and exact[0] not in used:
            safe.append((old_index, exact[0], "exact"))
            used.add(exact[0])
            continue
        key = _catalogue_signature(old)
        if key is not None:
            candidates = [i for i, live in enumerate(current_rows) if _catalogue_signature(live) == key]
        else:
            key = _dialogue_signature(old, old_actions.get(id(old)))
            candidates = [] if key is None else [i for i, live in enumerate(current_rows)
                                                  if _dialogue_signature(live, current_actions.get(id(live))) == key]
        candidates = [i for i in candidates if i not in used]
        if len(candidates) == 1:
            safe.append((old_index, candidates[0], "moved"))
            used.add(candidates[0])
        else:
            review.append(old_index)
    return {"safe": safe, "review": review}


def portrait(data,loc,cache):
    if loc.get("kind") not in ("message","speaker"):
        return ()
    from review_quality import _commands
    try:
        path=data/loc["file"]
        if path.resolve().parent!=data.resolve() or path.is_symlink():return None
        if path not in cache:cache[path]=rm_embed.load_json(path)
        cmd=_commands(cache[path],loc["owner"])[loc["index"]]
        if cmd.get("code")!=101:return None
        params=cmd["parameters"]
        face=tuple(params[:2]) if params and params[0] else ()
        if "face" in loc and tuple(loc["face"])!=face:return None
        return face
    except (KeyError,IndexError,StopIteration,ValueError,AttributeError,TypeError,OSError):
        return None


def check_portraits(old_data,current_data,old_rows,current_rows,cache):
    """Upgrade only the private in-memory old extraction. Never invent a missing face."""
    if not any(isinstance(row,dict) and row.get("face") for row in old_rows+current_rows):
        return True
    for root,rows in ((old_data,old_rows),(current_data,current_rows)):
        for row in rows:
            if not isinstance(row,dict):return False
            if row.get("kind")!="message":continue
            face=portrait(root,row,cache)
            if face is None:return False
            if face and not row.get("face"):
                if rows is current_rows:return False
                row["face"]=list(face)
    return True


def migrate_character_profiles(profiles: Mapping[str, Mapping[str, Any]], anchors: Mapping[str, str]) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Map only every explicit old voice/mention anchor, preserving profile IDs."""
    migrated: dict[str, dict[str, Any]] = {}
    review: list[str] = []
    for pid, value in profiles.items():
        if not isinstance(value, Mapping):
            continue
        profile = deepcopy(dict(value))
        stamps = list(profile.get("voices", ())) + list(profile.get("mentions", ()))
        if any(stamp not in anchors for stamp in stamps):
            review.append(str(pid))
            continue
        profile["voices"] = sorted({anchors[stamp] for stamp in profile.get("voices", ())})
        profile["mentions"] = sorted({anchors[stamp] for stamp in profile.get("mentions", ())})
        migrated[str(pid)] = profile
    return migrated, sorted(review)
