"""Read the next visible, unambiguous RPG Maker action. Never execute game scripts."""
import json
from pathlib import Path
import re

import rm_embed
import local_qwen
from translation_memory import fingerprint
import position_translation

_LABELS = {351: "打开菜单", 352: "打开存档", 354: "返回标题", 201: "移动到另一地点",
           302: "进入商店", 303: "输入名字", 103: "输入数字", 104: "选择物品"}
_GENERIC = {"はい", "yes", "ok", "确定", "是", "はい。", "了解", "確認"}
_OPEN = re.compile(r"skt_open\(\s*\d+\s*\)\s*;?")
_UPGRADE = re.compile(r'''skt_migrationType\(\s*\d+\s*,\s*"[^"\\]+"\s*,\s*"[^"\\]+"\s*,\s*false\s*\)\s*;?''')


def _branch_fingerprint(commands, start, level):
    branch = []
    for position in range(start, len(commands)):
        step = commands[position]
        if step.get("indent", 0) <= level:
            break
        if step.get("code") not in (108, 408, 0):
            branch.append([step.get("code"), step.get("parameters", []), step["indent"] - level])
    return fingerprint(branch)


def _dialogue_branches(commands):
    """Match the enclosing choice(s), independent of command offsets or comments."""
    active, routes = [], {}
    for index, command in enumerate(commands):
        level, code = command.get("indent", 0), command.get("code")
        while active and active[-1][0] >= level:
            active.pop()
        if code in (402, 403):
            body = _branch_fingerprint(commands, index + 1, level)
            active.append((level, fingerprint([code, command.get("parameters"), body])))
        elif code == 101 and active:
            routes[index] = ("branch", fingerprint([key for _, key in active]))
    return routes


def _inspect(commands, loc, source):
    start, n = int(loc["index"]), int(loc["choice"])
    if min(start, n) < 0:
        return "", ""
    prompt = commands[start]
    if prompt["code"] != 102 or prompt["parameters"][0][n] != source:
        return "", ""
    level = prompt["indent"]
    for i in range(start + 1, len(commands)):
        command = commands[i]
        if command["indent"] < level or (command["indent"] == level and command["code"] == 404):
            break
        if command["code"] != 402 or command["indent"] != level or command["parameters"][0] != n:
            continue
        if len(command["parameters"]) > 1 and command["parameters"][1] != source:
            return "", ""
        i += 1
        loc["branch"] = _branch_fingerprint(commands, i, level)
        while commands[i]["indent"] == level + 1 and commands[i]["code"] in (108, 408):
            i += 1
        c = commands[i]
        if c["indent"] != level + 1:
            return "", ""
        code = c["code"]
        if code == 201:
            params = c.get("parameters", [])
            if (len(params) == 6 and params[0] == 0 and all(type(v) is int for v in params)
                    and params[1] > 0 and min(params[2:4]) >= 0):
                return _LABELS[201], "直接传送，按目的地和坐标核对"
            return "", ""
        if source.lower().strip() not in _GENERIC:
            return "", ""
        if code in _LABELS:
            return _LABELS[code], f"分支直接进入事件指令 {code}"
        if code == 101:
            i += 1
            lines = []
            while commands[i]["code"] == 401 and commands[i]["indent"] == level + 1:
                lines.append(commands[i]["parameters"][0])
                i += 1
            if commands[i]["code"] == 102 and commands[i]["indent"] == level + 1 and len(commands[i]["parameters"][0]) > 1:
                if re.search(r"だれ|誰|どのキャラ|哪位|哪个角色|选择角色", "".join(lines)):
                    return "选择角色", "下一句询问人物，接着还有一组选项"
                return "继续选择", "下一步仍需选择"
        if code == 355:
            scripts = [str(c["parameters"][0]).strip()]
            i += 1
            while i < len(commands) and commands[i]["code"] == 655:
                scripts.append(str(commands[i]["parameters"][0]).strip())
                i += 1
            if len(scripts) == 1 and _OPEN.fullmatch(scripts[0]):
                return "打开技能树", "技能树插件调用 skt_open"
            if (all(_UPGRADE.fullmatch(s) for s in scripts)
                    and re.search(r"強化|强化|升级", " ".join(loc.get("before", [])[-1:]))):
                return "确认强化", "上文询问强化，分支切换技能树类型"
        return "", ""
    return "", ""


def inspect_choices(data_dir, locations, *, include_dialogue_branches=False):
    """Read each relevant map once, including pre-upgrade tasks without action metadata."""
    by_file = {}
    result = {}
    for text, rows in locations.items():
        for row in rows:
            if row.get("kind") == "choice" or (include_dialogue_branches and row.get("kind") == "message"):
                by_file.setdefault(row.get("file", ""), []).append((text, row))
    for name, group in by_file.items():
        try:
            if not name or Path(name).name != name or not name.endswith(".json"):
                continue
            path = data_dir / name
            if not path.resolve().is_relative_to(data_dir.resolve()):
                continue
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            events = data.get("events", []) if isinstance(data, dict) else data
            events = {str(e.get("id")): e for e in events if isinstance(e, dict)}
        except (OSError, ValueError, TypeError):
            continue
        active, routes = {}, {}
        for text, row in group:
            try:
                owner = row["owner"].split(":")
                event = events[owner[1]]
                if owner[0] == "common":
                    commands = event["list"]
                elif owner[0] == "event":
                    commands = event["pages"][int(owner[3])]["list"]
                else:
                    continue
                if row.get("kind") == "message":
                    # Migration-only evidence. Do not change saved location IDs or review actions.
                    if row["owner"] not in routes:
                        routes[row["owner"]] = _dialogue_branches(commands)
                    route = routes[row["owner"]].get(row["index"])
                    if route:
                        result[id(row)] = route
                    continue
                if row["owner"] not in active:
                    current = {}
                    rm_embed.extract_event_list(commands, {}, current, name, row["owner"])
                    active[row["owner"]] = {(src, loc["index"], loc["choice"]): loc
                        for src, entries in current.items() for loc in entries if loc.get("kind") == "choice"}
                live = active[row["owner"]].get((text, row["index"], row["choice"]))
                if (not live or ("after" in row and live.get("after") != row["after"])
                        or (any(live.get(k) != row.get(k) for k in ("speaker","before") if k in row)
                            and not rm_embed.prior_record_matches(live, row))):
                    row["branch"] = "outdated"
                    continue
                result[id(row)] = _inspect(commands, row, text)
            except (KeyError, ValueError, IndexError, TypeError, AttributeError):
                continue
    return result


# Branch identity stays canonical for memory and inheritance. A task term may change
# the noun on a suggested button, only with matching evidence in the preceding question.
_OBJECTS = {
    "打开技能树": ("技能树", {"スキルツリー", "技能树", "技能樹", "Skill Tree"}),
    "打开菜单": ("菜单", {"メニュー", "菜单", "選單", "Menu"}),
    "打开存档": ("存档", {"セーブ", "セーブ画面", "存档", "存檔", "Save"}),
    "返回标题": ("标题", {"タイトル", "タイトル画面", "标题", "標題", "Title"}),
    "进入商店": ("商店", {"ショップ", "商店", "Shop"}),
    "选择角色": ("角色", {"キャラクター", "キャラ", "角色", "Character"}),
    "选择物品": ("物品", {"アイテム", "物品", "道具", "Item"}),
    "输入名字": ("名字", {"名前", "名字", "Name"}),
}
_TERM_ACTION = {name: (action, noun) for action, (noun, names) in _OBJECTS.items() for name in names}
_ACTIONS = set(_LABELS.values()) | {"选择角色", "继续选择", "打开技能树", "确认强化", "立即重置", "重置技能"}


_TERM_CHOICE = re.compile(r"^([\u3400-\u9fff]{2,})([？?！!。…]*)$")
_CJK = re.compile(r"[\u3400-\u9fff]")
_RPG_CONTROL = re.compile(r"\\[A-Za-z]+(?:\[[^]\r\n]*\])?")


def _automatic_term_row(row):
    """Whether an adjacent-term repair may touch this generated row.

    This deliberately treats a human/local decision and a glossary as a
    boundary, rather than trying to reconcile around it.
    """
    return not (row.get("locked") or row.get("global_locked") or row.get("global_kept")
                or row.get("pinned") or row.get("status") == "kept")


def _protected_by_terms(text, terms):
    return any(isinstance(term, dict) and isinstance(term.get("source"), str)
               and term["source"] and term["source"] in text for term in terms)


def _anchored_target(source_term, translation):
    """Extract a same-length Chinese term only when its final Han anchor is unique.

    Japanese and Chinese often share a final Han character for a proper/event
    term (for example, ``収穫祭`` / ``收获祭``).  We do not guess across kana,
    a changed length, choice controls, or multiple possible anchors.
    """
    if not isinstance(translation, str) or "<" in translation:
        return None
    # The body is read-only; controls are ignored solely while finding its
    # visible term.  The proposed choice has no controls and is written as a
    # separate per-location value.
    translation = _RPG_CONTROL.sub(" ", translation)
    anchor = source_term[-1]
    width = len(source_term)
    candidates = []
    for match in re.finditer(re.escape(anchor), translation):
        start = match.start() - width + 1
        value = translation[start:match.end()] if start >= 0 else ""
        before = translation[start - 1:start]
        after = translation[match.end():match.end() + 1]
        if (len(value) == width and all(_CJK.fullmatch(char) for char in value)
                and not (before and _CJK.fullmatch(before))
                and not (after and _CJK.fullmatch(after))):
            candidates.append(value)
    return candidates[0] if len(candidates) == 1 else None


def _event_prose_target(source_term, source, translation):
    """Read a festival/event noun from a tightly evidenced question pattern.

    This is deliberately not a general Chinese word splitter.  It accepts the
    RPG dialogue shape “...に TERM ができる/開催...” only when its Chinese
    rendering has an event verb plus measure word and immediately turns into a
    question/condition.  Both sides are needed to distinguish a real event
    name from arbitrary prose ending in the same Han character.
    """
    if not isinstance(source, str) or not isinstance(translation, str):
        return None
    match = re.search(re.escape(source_term) + r"(?=が(?:でき|開|始|行))", source)
    if not match or not source[:match.start()].endswith("に"):
        return None
    clean = _RPG_CONTROL.sub(" ", translation)
    anchor = source_term[-1]
    width = len(source_term)
    candidates = []
    for found in re.finditer(re.escape(anchor), clean):
        start = found.start() - width + 1
        value = clean[start:found.end()] if start >= 0 else ""
        before, after = clean[:start], clean[found.end():]
        if (len(value) == width and all(_CJK.fullmatch(char) for char in value)
                and re.search(r"(?:办|举行|举办)(?:了|个|一)?$", before)
                and re.match(r"(?:怎么样|的话|吗|呢|？)", after)):
            candidates.append(value)
    return candidates[0] if len(candidates) == 1 else None


def term_consistency_suggestions(rows, terms=()):
    """Return safe per-location choice repairs for an echoed preceding term.

    The caller writes these as contextual (not global) decisions.  A repair is
    offered only for a punctuation-only choice whose exact Japanese term occurs
    in its immediately preceding body text, with one independently recoverable
    Chinese term in that body.  This intentionally leaves semantic ambiguity,
    controls, glossary terms, and every human decision untouched.
    """
    body = {}
    for row in rows:
        source = row.get("source")
        if (row.get("kind") in ("message", "scroll") and isinstance(source, str)
                and _automatic_term_row(row) and not _protected_by_terms(source, terms)):
            body.setdefault(source, []).append(row)
    suggestions = {}
    for row in rows:
        source = row.get("source")
        translation = row.get("translation")
        if (row.get("kind") != "choice" or not isinstance(source, str)
                or not isinstance(translation, str) or not _automatic_term_row(row)
                or _protected_by_terms(source, terms) or "\\" in source or "<" in source):
            continue
        matched = _TERM_CHOICE.fullmatch(source)
        if not matched:
            continue
        term, punctuation = matched.groups()
        preceding = list(row.get("before") or [])
        if not preceding or preceding[-1] not in body:
            continue
        # A duplicate body source can be a different context; do not infer one.
        candidates = body[preceding[-1]]
        if len(candidates) != 1:
            continue
        parent = candidates[0]
        if parent["source"].count(term) != 1 or parent.get("contextual"):
            continue
        canonical = _anchored_target(term, parent.get("translation"))
        if not canonical:
            independent = {other.get("source") for other in rows
                           if other.get("kind") in ("message", "scroll")
                           and isinstance(other.get("source"), str) and term in other["source"]}
            if len(independent) >= 3:
                canonical = _event_prose_target(term, parent["source"], parent.get("translation"))
        choice_term = _anchored_target(term, translation)
        # A shared final Han character alone cannot identify a translated word:
        # e.g. 「夏祭」 in a sentence may otherwise be cut as 「好祭」.
        # Require another independently visible Chinese character shared by
        # the existing choice and the body candidate before proposing a write.
        if (not canonical or not choice_term or canonical == choice_term
                or len(set(canonical).intersection(choice_term)) < 2):
            continue
        suffix = translation[len(choice_term):]
        if suffix != punctuation:
            continue
        location = row.get("location")
        if not isinstance(location, dict):
            continue
        # Prefer the spelling already used by a second line in the same
        # event. Change one occurrence in the pair, never the global table.
        local = [other.get("translation") or "" for other in rows
                 if other is not parent and other.get("kind") == "message"
                 and term in (other.get("source") or "")
                 and other.get("translation") != other.get("source")
                 and all(other.get("location", {}).get(k) == location.get(k)
                         for k in ("file", "owner"))]
        if (any(choice_term in text for text in local) and not any(canonical in text for text in local)
                and parent["translation"].count(canonical) == 1):
            key = position_translation.game_key(parent["source"], parent["location"])
            suggestions[key] = parent["translation"].replace(canonical, choice_term, 1)
        else:
            suggestions[position_translation.game_key(source, location)] = canonical + suffix
    return suggestions


def _plugin_value(value):
    """Decode nested plugin JSON without treating arbitrary prose as data."""
    if isinstance(value, str) and value.lstrip().startswith(("{", "[")):
        try:
            return _plugin_value(json.loads(value))
        except (TypeError, ValueError):
            return value
    if isinstance(value, list):
        return [_plugin_value(child) for child in value]
    if isinstance(value, dict):
        return {key: _plugin_value(child) for key, child in value.items()}
    return value


def _plugin_object_keys(value):
    """Yield dictionary keys and structured `choices[].選択肢名` lookup values."""
    value = _plugin_value(value)
    if isinstance(value, dict):
        for key, child in value.items():
            if isinstance(key, str):
                yield key
            # Picture-choice plugins commonly persist each row as an encoded
            # JSON object in `choices`; this field, not a free-form parameter
            # value or image name, is the runtime text lookup key.
            if key == "choices" and isinstance(child, list):
                for entry in child:
                    if isinstance(entry, dict) and isinstance(entry.get("選択肢名"), str):
                        yield entry["選択肢名"]
            yield from _plugin_object_keys(child)
    elif isinstance(value, list):
        for child in value:
            yield from _plugin_object_keys(child)


def _owner_commands(data_dir, name, owner):
    """Return the event list named by an extracted choice location, or None."""
    try:
        path = Path(data_dir) / name
        root = Path(data_dir).resolve()
        if (Path(name).name != name or not name.endswith(".json")
                or not path.resolve().is_relative_to(root)):
            return None
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        parts = str(owner).split(":")
        if parts[0] == "common" and len(parts) == 2:
            event = next(event for event in data if isinstance(event, dict) and str(event.get("id")) == parts[1])
            return event.get("list")
        if parts[0] == "event" and len(parts) == 4 and parts[2] == "page":
            event = next(event for event in data.get("events", []) if isinstance(event, dict) and str(event.get("id")) == parts[1])
            return event.get("pages", [])[int(parts[3])].get("list")
    except (OSError, ValueError, TypeError, StopIteration, IndexError):
        return None
    return None


def button_bound_locations(data_dir, locations):
    """Return every 102 choice location whose list has a 357 lookup-key binding.

    MZ plugins may render choices from images keyed by the original text.  A
    structured 357 dictionary key equal to any member of a 102 list protects
    that entire list. Values and ordinary plugin prose are deliberately not
    treated as bindings. The caller retains these per-location originals rather
    than guessing how to rewrite private plugin configuration.
    """
    grouped = {}
    for source, rows in locations.items():
        for location in rows:
            if location.get("kind") == "choice":
                grouped.setdefault((location.get("file"), location.get("owner")), []).append((source, location))
    protected = set()
    for (name, owner), entries in grouped.items():
        commands = _owner_commands(data_dir, name, owner)
        if not isinstance(commands, list):
            continue
        keys = set()
        for command in commands:
            if isinstance(command, dict) and command.get("code") == 357:
                keys.update(_plugin_object_keys(command.get("parameters", [])))
        if not keys:
            continue
        by_index = {}
        for source, location in entries:
            by_index.setdefault(location.get("index"), []).append((source, location))
        for index, rows in by_index.items():
            try:
                command = commands[int(index)]
                choices = command.get("parameters", [])[0]
            except (IndexError, TypeError, ValueError):
                continue
            if command.get("code") != 102 or not isinstance(choices, list) or not set(choices).intersection(keys):
                continue
            protected.update(position_translation.game_key(source, location) for source, location in rows)
    return protected


def _named_actions(terms):
    for term in terms:
        name, word = term["source"], term["target"]
        if name not in _TERM_ACTION or not isinstance(word, str):
            continue
        canonical, noun = _TERM_ACTION[name]
        if (word == noun or word.startswith(("打开", "进入", "返回", "选择", "输入"))
                or not re.fullmatch(r"[^\W_][\w ·・-]{0,19}", word)):
            continue
        label = canonical.removesuffix(noun) + word
        if label not in _ACTIONS:
            yield canonical, label, (name, word)


def action_wording(action, before, terms):
    if not terms or action not in _OBJECTS or not before or not isinstance(before[-1], str):
        return action, None
    candidates = {(label, pair) for canonical, label, pair in _named_actions(terms) if canonical == action}
    if not candidates:
        return action, None
    matched = {v["source"] for v in local_qwen.matched_terms(before[-1], terms)}
    relevant = [(label, pair) for label, pair in candidates if pair[0] in matched and (
        not pair[0].isascii() or re.search(r"(?<![a-zA-Z0-9_])" + re.escape(pair[0]) + r"(?![a-zA-Z0-9_])", before[-1]))]
    return relevant[0] if len(relevant) == 1 else (action, None)


def check_action(action, text, terms=()):
    if not action:
        return []
    value = text.strip(" 。！!…")
    if value in _ACTIONS:
        wrong = value != action
    elif value.startswith(("打开", "输入", "进入", "选择", "返回")):
        matches = {canonical for canonical, named, _ in _named_actions(terms) if named == value}
        wrong = len(matches) == 1 and action not in matches
    else:
        wrong = False
    return ["操作不符"] if wrong else []
