"""Read-only RPG Maker MV/MZ database context for translation and review."""
from __future__ import annotations

from collections import defaultdict
import json
import re
from pathlib import Path
from typing import Any, Iterable


FILES = {"Actors.json": "角色", "Classes.json": "职业", "Skills.json": "技能", "Items.json": "道具", "Weapons.json": "武器", "Armors.json": "防具", "Enemies.json": "敌人", "States.json": "状态", "Troops.json": "敌群", "MapInfos.json": "地点"}
_CJK = re.compile(r"[\u3400-\u9fff]")
_JP = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")
_LATIN = re.compile(r"[A-Za-z]")
_RANK = re.compile(r"(?:[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]|(?:^|\s)\d{1,2})$")
_PERSON_LABEL = re.compile(r"(?:者|员|師|师|家|人|客|官|长|長)$")
_OBJECT_KINDS = {"道具", "武器", "防具"}
# This is a conservative common-Chinese descriptor list, not a game glossary.
# It only raises review priority when the database independently says the entry
# is an item/equipment with a description.  It never changes a translation.
_DESCRIPTORS = frozenset({"壮观", "美丽", "漂亮", "华丽", "精致", "巨大", "微小", "古老", "新鲜", "神秘", "简单", "复杂", "普通", "特别", "优秀", "糟糕", "强大", "弱小", "快速", "缓慢", "安静", "热闹", "明亮", "黑暗", "危险", "安全", "奇怪", "可爱", "优雅", "凶猛"})
_ABSTRACT = frozenset("攻击 防御 抵抗 警告 警惕 魅力 魔力 幸运 速度 力量 精神 恢复 保护 提示 逃跑 警戒 防护 命中 闪避".split())
# RPG Maker's trait code 22 is xparam, indexed from zero. It must not use
# System.terms.params, which has a different index space.
_XPARAM = ("命中率", "回避率", "暴击率", "暴击回避率", "魔法回避率", "魔法反射率", "反击率", "HP回复率", "MP回复率", "TP回复率")
_SPARAM = ("目标率", "防御效果率", "恢复效果率", "药理知识", "MP消耗率", "TP充能率", "物理伤害率", "魔法伤害率", "地形伤害率", "经验值获得率")


def _read(path: Path, fallback: Any) -> Any:
    try:
        if path.is_file() and path.resolve()==path.absolute():
            return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError,UnicodeError,ValueError,RecursionError):
        pass
    return fallback


def _s(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _terms(value: Any) -> dict[str, str]:
    """Accept the editor's mapping or its JSON-style source/target rows."""
    if isinstance(value, dict):
        return {_s(key): _s(target) for key, target in value.items() if _s(key) and _s(target)}
    if isinstance(value, list):
        return {_s(row.get("source")): _s(row.get("target")) for row in value
                if isinstance(row, dict) and _s(row.get("source")) and _s(row.get("target"))}
    return {}


def _looks_descriptive(value: str) -> bool:
    """Treat an adjective-like label as review evidence only when no object noun remains."""
    plain = value.strip()
    return plain in _ABSTRACT or plain.removesuffix("的") in _DESCRIPTORS


def _at(rows: Any, number: Any) -> dict[str, Any] | None:
    return rows[number] if isinstance(rows, list) and isinstance(number, int) and 0 < number < len(rows) and isinstance(rows[number], dict) else None


def _label(rows: Any, number: Any) -> str:
    return _s(rows[number]) if isinstance(rows, list) and isinstance(number, int) and 0 < number < len(rows) else ""


def _zero_label(rows: Any, number: Any) -> str:
    return _s(rows[number]) if isinstance(rows, list) and isinstance(number, int) and 0 <= number < len(rows) else ""


def _traits(item: dict[str, Any], system: dict[str, Any]) -> list[str]:
    params = ((system.get("terms") or {}).get("params") or []) if isinstance(system.get("terms"), dict) else []
    elements = system.get("elements") or []
    result = []
    for trait in item.get("traits") or []:
        if not isinstance(trait, dict): continue
        code, ident, value = trait.get("code"), trait.get("dataId"), trait.get("value")
        label = _zero_label(params, ident) if code == 21 else _XPARAM[ident] if code == 22 and isinstance(ident, int) and 0 <= ident < len(_XPARAM) else _SPARAM[ident] if code == 23 and isinstance(ident, int) and 0 <= ident < len(_SPARAM) else _label(elements, ident) if code == 11 else ""
        if label and isinstance(value, (int, float)):
            kind = "参数" if code == 21 else "附加" if code == 22 else "特殊参数" if code == 23 else "属性伤害"
            result.append(f"{kind} {label} {value:+g}" if code == 22 else f"{kind} {label} ×{value:g}")
        else:
            result.append(f"trait(code={code}, dataId={ident}, value={value})")
    return result[:8]


def _effects(item: dict[str, Any], states: Any) -> list[str]:
    result = []
    for effect in item.get("effects") or []:
        if not isinstance(effect, dict): continue
        code, ident = effect.get("code"), effect.get("dataId")
        state = _at(states, ident) if code in (21, 22) else None
        if state and _s(state.get("name")):
            result.append(("附加状态 " if code==21 else "解除状态 ") + _s(state["name"]))
        elif code in (11,12) and all(isinstance(effect.get(x),(int,float)) for x in ("value1","value2")):
            label = "HP" if code==11 else "MP"
            result.append(f"{label}恢复 {effect['value1']:.0%} {effect['value2']:+g}")
        else:
            result.append(f"effect(code={code}, dataId={ident}, value1={effect.get('value1')}, value2={effect.get('value2')})")
    return result[:8]


def _record(file: str, item: dict[str, Any], data: dict[str, Any], system: dict[str, Any]) -> dict[str, Any]:
    ident = item["id"]
    value = {"file": file, "id": ident, "kind": FILES[file], "name": _s(item.get("name")), "description": _s(item.get("description")), "icon": item.get("iconIndex") if isinstance(item.get("iconIndex"), int) else None, "evidence": {"file": file, "id": ident, "field": "name"}}
    if file == "Actors.json":
        value["class"] = _s((_at(data["Classes.json"], item.get("classId")) or {}).get("name"))
        value["profile"] = _s(item.get("profile"))
    elif file == "Skills.json":
        damage = item.get("damage") if isinstance(item.get("damage"),dict) else {}
        value["skill_type"] = _label(system.get("skillTypes"), item.get("stypeId"))
        value["damage_element"] = _label(system.get("elements"), damage.get("elementId"))
        value["effects"] = _effects(item, data["States.json"])
        effect = _zero_label(["","HP伤害","MP伤害","HP恢复","MP恢复","HP吸收","MP吸收"], damage.get("type"))
        if effect:
            value["effects"].insert(0,effect)
    elif file == "Items.json": value["itype"] = item.get("itypeId"); value["effects"] = _effects(item, data["States.json"])
    elif file == "Weapons.json": value["weapon_type"] = _label(system.get("weaponTypes"), item.get("wtypeId")); value["traits"] = _traits(item, system)
    elif file == "Armors.json": value["equip_type"] = _label(system.get("equipTypes"), item.get("etypeId")); value["armor_type"] = _label(system.get("armorTypes"), item.get("atypeId")); value["traits"] = _traits(item, system)
    elif file == "Enemies.json": value["actions"] = [x["skillId"] for x in item.get("actions") or [] if isinstance(x, dict) and isinstance(x.get("skillId"), int)][:8]
    elif file == "States.json": value["restriction"] = item.get("restriction")
    return value


def build_catalog(data_dir: Path) -> dict[str, Any]:
    """Build ID-addressed records. Does not mutate game files."""
    root = Path(data_dir); data = {name: _read(root / name, []) for name in FILES}; system = _read(root / "System.json", {})
    if not isinstance(system, dict): system = {}
    records, by_name, by_evidence = [], defaultdict(list), {}
    for file in FILES:
        for item in data[file] if isinstance(data[file], list) else []:
            if not isinstance(item, dict) or not isinstance(item.get("id"), int): continue
            record = _record(file, item, data, system); records.append(record)
            if record["name"]: by_name[record["name"]].append(record)
            by_evidence[f"{file}:{item['id']}:name"] = record
    return {"version": 1, "data_dir": str(root.resolve()), "records": records, "by_name": dict(by_name), "by_evidence": by_evidence}


def _summary(record: dict[str, Any]) -> list[str]:
    keys = ("kind", "class", "skill_type", "damage_element", "itype", "weapon_type", "equip_type", "armor_type", "description")
    result = [str(record[key]) for key in keys if record.get(key)]
    result += [str(x) for x in record.get("traits", [])[:3] + record.get("effects", [])[:3]]
    if record.get("icon") is not None: result.append(f"iconIndex={record['icon']}")
    return result[:8]


def context_for(catalog: dict[str, Any], source: str, locations: Iterable[dict[str, Any]]) -> dict[str, Any] | None:
    records = []
    for location in locations:
        if isinstance(location, dict) and location.get("kind") == "db" and location.get("field") == "name":
            record = catalog.get("by_evidence", {}).get(f"{location.get('file')}:{location.get('id')}:name")
            if record: records.append(record)
    if len({(r["file"], r["id"]) for r in records}) != 1 or not records or records[0]["name"] != source: return None
    return {"source": source, "evidence": records[0]["evidence"], "context": _summary(records[0])}


def candidate_terms(catalog: dict[str, Any], translations: dict[str, str] | None = None) -> list[dict[str, Any]]:
    translations = translations or {}; result = []
    for source, records in sorted(catalog.get("by_name", {}).items()):
        if len({(r["file"], r["id"]) for r in records}) != 1 or not _JP.search(source): continue
        record = records[0]
        if not (record.get("description") or record.get("traits") or record.get("effects") or record["kind"] in {"角色", "职业", "地点"}): continue
        result.append({"source": source, "translation": _s(translations.get(source)), "evidence": record["evidence"], "context": _summary(record), "status": "candidate"})
    return result


def inspect_translations(catalog: dict[str, Any], translations: dict[str, str], locations: dict[str, list[dict[str, Any]]] | None = None, terms: dict[str, str] | list[dict[str, str]] | None = None) -> list[dict[str, Any]]:
    """Return model/human review candidates; it never declares a semantic error."""
    locations, terms, issues = locations or {}, _terms(terms), []
    for candidate in candidate_terms(catalog, translations):
        source, translated = candidate["source"], candidate["translation"]
        if not translated or translated == source: continue
        record = catalog["by_evidence"][f"{candidate['evidence']['file']}:{candidate['evidence']['id']}:name"]
        tags = []
        if _LATIN.search(translated) and not _CJK.search(translated): tags.append("名称含拉丁字母")
        if source in terms and _s(terms[source]) != translated: tags.append("未采用任务术语")
        contextual = record.get("description") or record.get("traits") or record.get("effects")
        is_object = record["kind"] in _OBJECT_KINDS and bool(record.get("description"))
        if is_object and _PERSON_LABEL.search(translated):
            tags.append("名称与用途待核")
        elif is_object and _looks_descriptive(translated):
            tags.append("名称与用途待核")
        elif len(source.replace("・", "")) <= 8 and contextual:
            tags.append("短名称需结合用途")
        if _RANK.search(source) and not _RANK.search(translated): tags.append("等级标记待核")
        if tags: issues.append({**candidate, "translation": translated, "tags": tags, "priority": "high" if "名称与用途待核" in tags else "review", "review": "请核对名称是否符合说明、效果和类别；图标只作辅助证据。", "locations": list(locations.get(source, []))})
    return issues
