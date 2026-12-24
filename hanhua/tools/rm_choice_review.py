"""Read the next visible, unambiguous RPG Maker action. Never execute game scripts."""
import json
from pathlib import Path
import re

import rm_embed
from translation_memory import fingerprint

_LABELS = {351: "打开菜单", 352: "打开存档", 354: "返回标题", 201: "移动到另一地点",
           302: "进入商店", 303: "输入名字", 103: "输入数字", 104: "选择物品"}
_GENERIC = {"はい", "yes", "ok", "确定", "是", "はい。", "了解", "確認"}
_OPEN = re.compile(r"skt_open\(\s*\d+\s*\)\s*;?")
_UPGRADE = re.compile(r'''skt_migrationType\(\s*\d+\s*,\s*"[^"\\]+"\s*,\s*"[^"\\]+"\s*,\s*false\s*\)\s*;?''')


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
        branch = []
        for position in range(i, len(commands)):
            step = commands[position]
            if step.get("indent", 0) <= level:
                break
            if step.get("code") not in (108, 408, 0):
                branch.append([step.get("code"), step.get("parameters", []), step["indent"] - level])
        loc["branch"] = fingerprint(branch)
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


def inspect_choices(data_dir, locations):
    """Read each relevant map once, including pre-upgrade tasks without action metadata."""
    by_file = {}
    result = {}
    for text, rows in locations.items():
        for row in rows:
            if row.get("kind") == "choice":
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
        active = {}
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


def check_action(action, text):
    labels = set(_LABELS.values()) | {"选择角色", "继续选择", "打开技能树", "确认强化", "立即重置", "重置技能"}
    return ["操作不符"] if action and text.strip(" 。！!…") in labels - {action} else []
