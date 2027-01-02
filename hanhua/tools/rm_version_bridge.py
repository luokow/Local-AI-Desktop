"""Conservative evidence matching for RPG Maker task upgrades.

This module never writes a game, translation table, or review record.  Callers
show its suggestions and must explicitly choose any migration.
"""
from __future__ import annotations

from copy import deepcopy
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


def _dialogue_section(commands, first, level):
    """Keep both the selected marker and the end of its body, not its sibling."""
    stop = len(commands)
    if level is not None:
        stop = next(i for i in range(first + 1, stop) if commands[i].get("indent", 0) <= level)
        if commands[stop].get("indent", 0) != level or commands[stop].get("code") not in (402, 403, 404):
            raise ValueError("分支结束位置无法核对。")
    offsets = [i for i in range(first, stop) if commands[i].get("code") not in (108, 408)]
    body = [commands[i] for i in offsets]
    if level is not None:
        # The last action may follow the dialogue. Require _align to reach
        # the boundary on both sides, even if a whole action was removed.
        body.append({"code": 404, "indent": level})
    return body, offsets


def prior_dialogue_matches(live, before, index, branched, expected, *, renumbered=False,
                           speakers=None, translations=None, original_map=None):
    """Align only the relevant branch of an unchanged, possibly paginated copy."""
    from review_quality import _align, _block
    start = other = 0
    level = None
    if branched:
        depth = live[index].get("indent", 0)
        for i in range(index - 1, -1, -1):
            if live[i].get("indent", 0) < depth:
                depth = live[i].get("indent", 0)
                if live[i].get("code") in (402, 403):
                    start, level = i, depth
        if level is None:
            return False

        def markers(commands):
            return [i for i, c in enumerate(commands)
                    if c.get("code") in (402, 403) and c.get("indent", 0) == level]

        other = markers(before)[markers(live).index(start)]
    original, offsets = _dialogue_section(live, start, level)
    output, prior_offsets = _dialogue_section(before, other, level)
    positions = _align(original, output, {i: expected[k] for i, k in enumerate(offsets) if k in expected})
    slot = offsets.index(index)
    if slot not in positions or (level is not None and len(original) - 1 not in positions):
        return False
    # A matching prefix or the same number of headers cannot prove which
    # twin survived. Check its peers, including a possible displaced earlier
    # occurrence if the saved ordinal changed. The copy may still be untranslated.
    voice = rm_embed._voice(original[slot].get("parameters") or [])
    # The writer translates both speaker and body. Two distinct source
    # lines may print exactly the same Chinese. Such a peer cannot prove
    # the ordinal of a hand edit after its source has changed.
    projected = {}
    peers = []
    for i, command in enumerate(original):
        if command.get("code") != 101:
            continue
        params = command.get("parameters") or []
        who = rm_embed._voice(params)
        lines = _block(original, i)[1]
        source = "\n".join(lines)
        rendered = expected.get(offsets[i], source).replace("\r", "")
        name = speakers.get(offsets[i], who[0]) if speakers is not None else who[0]
        # A stored edit can be newer than the last write. Include the base
        # translation in the ambiguity check as well as the pending form.
        labels, values = {name, who[0]}, {source, rendered}
        if translations:
            raw = params[4] if len(params) > 4 and isinstance(params[4], str) else ""
            labels.add((translations.get(raw) or who[0]).strip())
            values.add((translations.get(source) or source).replace("\r", ""))
        for label in labels:
            for value in values:
                projected.setdefault((label, who[1], value), set()).add((who, source))
        if who == voice and i != slot and (lines == positions[slot][2] or renumbered and i < slot):
            peers.append((i, labels, values))
    for i, labels, values in peers:
        if i not in positions:
            return False
        shown = "\n".join(positions[i][3])
        prior_name = rm_embed._voice(positions[i][1].get("parameters") or [])[0] if speakers is not None else voice[0]
        if shown not in values or prior_name not in labels:
            if not original_map or not original_map():
                return False
        elif len(projected[prior_name, voice[1], shown]) != 1:
            return False
    # Comments may be reworded. Dropping their offsets as well lets a twin
    # take the recorded slot. Count only comments before the aligned headers,
    # so extra translated lines/pages and changes in other branches are harmless.
    header = positions[slot][1]
    prior = next(i for i, command in enumerate(output) if command is header)
    return index - start - slot == prior_offsets[prior] - other - prior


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
        location.get("kind"), speaker.strip(), before[-1], location.get("face"),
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


def _exact_signature(location, action):
    kind = location.get("kind")
    if kind == "choice" and (not action or not action[0]):
        return None
    # Even at the same offset, the enclosing branch or choice action can change.
    return [location.get(key) for key in (
        "file", "kind", "owner", "index", "count", "choice", "field", "id", "eventId",
        "group", "key", "speaker", "before", "after", "following", "branch", "face",
    )] + [action if kind in ("message", "choice") else None]


def _moved_signature(location, action):
    return _catalogue_signature(location) or _dialogue_signature(location, action)


def match_locations(source: str, old_rows: list[dict[str, Any]], current_rows: list[dict[str, Any]], *,
                    old_actions: Mapping[int, tuple[str, str]], current_actions: Mapping[int, tuple[str, str]]) -> dict[str, list[Any]]:
    """Reserve exact pairs before trying unique moves in both directions."""
    def groups(rows, actions, used, signature):
        found = {}
        for i, row in enumerate(rows):
            if i in used:
                continue
            key = signature(row, actions.get(id(row)))
            if key is not None:
                found.setdefault(_json(key), []).append(i)
        return found

    pairs = {}
    used = set()
    for kind, signature in (("exact", _exact_signature), ("moved", _moved_signature)):
        old = groups(old_rows, old_actions, pairs, signature)
        current = groups(current_rows, current_actions, used, signature)
        for key, indices in old.items():
            hits = current.get(key, ())
            if len(indices) == len(hits) == 1:
                pairs[indices[0]] = (indices[0], hits[0], kind)
                used.add(hits[0])
    return {"safe": sorted(pairs.values()), "review": [i for i in range(len(old_rows)) if i not in pairs]}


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


def check_portraits(old_data,current_data,old_rows,current_rows,cache, *, unique_contexts=False):
    """Upgrade only the private in-memory old extraction. Never invent a missing face."""
    if not any(isinstance(row,dict) and row.get("face") for row in old_rows+current_rows):
        return True
    for root,rows in ((old_data,old_rows),(current_data,current_rows)):
        for row in rows:
            if not isinstance(row,dict):return False
            if row.get("kind")!="message":continue
            face=portrait(root,row,cache)
            if face is None:
                # Only a uniquely confirmed local edit can survive a stale
                # old offset. The full rows still compete in match_locations.
                if rows is old_rows and unique_contexts:
                    continue
                return False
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
