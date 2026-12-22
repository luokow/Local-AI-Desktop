"""Review and safely reapply RPG Maker MV/MZ body translations.

The normal one-click flow owns translation.  This module only records explicit
review decisions and rebuilds JSON data from the original game before applying
them.  It never treats an already translated copy as an authoritative source.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from copy import deepcopy
import threading
from datetime import datetime
from pathlib import Path
from typing import Any
from unicodedata import normalize

import rm_embed
import local_qwen
import rm_choice_review
import position_translation
import rm_version_bridge
import translation_memory as tm
import player_address

_CONTROL = re.compile(local_qwen._RPG_ORDERED_RE.pattern + r"|<[^>]+>")
_REVIEW = "正文复核.json"
_RETRY = "待重译正文.json"
_RETRY_RESULTS = "待重译正文结果.json"


def _catalog_name(location: dict[str, Any]) -> bool:
    return (location.get("kind") == "db" and location.get("field") == "name"
            and location.get("file") in {"Skills.json", "Items.json", "Weapons.json", "Armors.json"})


def _latin_label(source: str, text: str) -> bool:
    """Spot Japanese catalog names rendered entirely in Latin letters. Never auto-replace them."""
    if not re.fullmatch(r"[ァ-ヺー・]{3,}[Ⅰ-Ⅹ０-９0-9]*", source):
        return False
    value = normalize("NFKC", text or "").strip()
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9 .'-]*", value) and len(re.findall(r"[A-Za-z]", value)) >= 4)


_RANKS = {normalize("NFKC", c): n for n, c in enumerate("ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ", 1)}
_RANKS.update({str(n): n for n in range(1, 11)})


def _review_series(rows: list[dict[str, Any]]) -> None:
    """Only compare explicit ranks on otherwise identical names within one database."""
    groups = {}
    for row in rows:
        src = re.fullmatch(r"([ァ-ヺー・]{3,})\s*([Ⅰ-Ⅹ]|[１-９1-9]|１０|10)", row["source"])
        if not src:
            continue
        label = normalize("NFKC", row["translation"] or "").strip()
        dst = re.fullmatch(r"([\u3400-\u9fff·]+)\s*([IVX]+|[0-9]+)", label)
        if not dst or dst[2] not in _RANKS:
            continue
        rank = _RANKS[normalize("NFKC", src[2])]
        if rank != _RANKS[dst[2]]:
            row["warnings"].append("名称等级不符")
            row["status"] = "needs_review"
            continue
        groups.setdefault((row["file"], src[1]), []).append((row, rank, dst[1]))
    for group in groups.values():
        if len({rank for _, rank, _ in group}) > 1 and len({stem for _, _, stem in group}) > 1:
            for row, _, _ in group:
                row["warnings"].append("同系列译名不一致")
                row["status"] = "needs_review"


def _atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        handle.write(json.dumps(value, ensure_ascii=False, indent=2).encode("utf8"))
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _read_json(path: Path, fallback: Any) -> Any:
    if not path.is_file():
        return fallback
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    return value


def _identity(path: Path) -> str:
    return os.path.normcase(os.path.normpath(str(path.resolve())))


def _controls(text: str) -> list[str]:
    return _CONTROL.findall(text)


def preserves_controls(source: str, translation: str) -> bool:
    from translate_direct import _ENGINE_PLACEHOLDER_RE
    return (local_qwen.same_game_controls(source, translation) and _controls(source) == _controls(translation)
            and sorted(_ENGINE_PLACEHOLDER_RE.findall(source)) == sorted(_ENGINE_PLACEHOLDER_RE.findall(translation)))


_HIGHLIGHT = re.compile(r"\\[Cc]\[[1-9]\d*\]([^\\\r\n]+)\\[Cc]\[0\]")


def display_warnings(source, value):
    """Visible issues that control order alone cannot distinguish. Never reflow a saved turn."""
    if not value or value == source:
        return []
    warnings = []
    if not preserves_controls(source, value):
        warnings.append("控制码变化")
    else:
        from translate_direct import lost_uncoloured_text, runtime_ordinals
        if runtime_ordinals(source, value) != value:
            warnings.append("序数语序待核")
        if lost_uncoloured_text(source, value):
            warnings.append("强调之外的正文待核")
        for left, right in zip(_HIGHLIGHT.findall(source), _HIGHLIGHT.findall(value)):
            # A named span still appears verbatim, but outside the coloured part.
            if (re.fullmatch(r"[一-鿿]{2,}", left) and value.count(left) == 1 and left not in right
                    or re.search(r"[。！？!?]$", right) and not re.search(r"[。！？!?]$", left)):
                warnings.append("强调范围待核")
                break
    for before, after in zip(source.splitlines(), value.splitlines()):
        if (re.fullmatch(r"[，。！？、,.!?：；]+", after.strip())
                and re.search(r"[ぁ-ゖァ-ヺ一-鿿]", local_qwen._CODE_RE.sub("", before))):
            warnings.append("断行待核")
            break
    return warnings


def writable(source: str, translation: str) -> bool:
    return bool(isinstance(translation, str) and translation.strip()
                and preserves_controls(source, translation)
                and not local_qwen.payload_problem(source, translation))


def validate_translation(source: str, translation: str) -> None:
    if not isinstance(translation, str) or not translation.strip():
        raise ValueError("译文不能为空。")
    if problem := local_qwen.payload_problem(source, translation):
        raise ValueError(problem + "，未写入。")
    if not preserves_controls(source, translation):
        raise ValueError("译文改变了控制码，未写入。")


def _location_id(source: str, ordinal: int) -> str:
    digest = hashlib.sha256((source + "\0" + str(ordinal)).encode("utf8")).hexdigest()[:16]
    return f"{ordinal}-{digest}"


def _sentinel(location_id: str) -> str:
    return "__LOCALAI_REVIEW_" + location_id.replace("-", "_") + "__"


def _source_from_copy(dest: Path) -> Path:
    record = dest / "来源.txt"
    if not record.is_file():
        raise ValueError("中文副本缺少来源记录，无法安全复核正文。")
    source = Path(record.read_text(encoding="utf-8-sig").strip())
    if not source.is_dir() or rm_embed.find_data_dir(source) is None:
        raise ValueError("原游戏不在原位置，正文复核只读可查看，不能写回。")
    return source.resolve()


class TextReview(tm.WorkMemory, player_address.PlayerEdits):
    validate = staticmethod(validate_translation)

    def __init__(self, source: Path, dest: Path, work: Path):
        self.source = source.resolve()
        self.dest = dest.resolve()
        self.work = work.resolve()
        self.source_data = rm_embed.find_data_dir(self.source)
        self.dest_data = rm_embed.find_data_dir(self.dest)
        if self.source_data is None or self.dest_data is None:
            raise ValueError("找不到 RPG Maker data 目录。")
        if self.source == self.dest or self.dest.is_relative_to(self.source) or self.source.is_relative_to(self.dest):
            raise ValueError("原游戏和中文副本必须相互独立。")
        source_record = self.work / "source.txt"
        if source_record.is_file() and _identity(Path(source_record.read_text(encoding="utf-8-sig").strip())) != _identity(self.source):
            raise ValueError("工作记录属于另一份原游戏，未沿用。")
        self.translation_path = self.work / "ManualTransFile.json"
        self.locations_path = self.work / "locations.json"
        self._locations_revision = tm.file_revision(self.locations_path)
        self.review_path = self.work / _REVIEW
        if (self.work/rm_version_bridge.PENDING).exists():
            rm_version_bridge.recover_work(self)
        self._revision = tm.file_revision(self.review_path)
        self.translations = _read_json(self.translation_path, {})
        locations = _read_json(self.locations_path, {})
        if not isinstance(self.translations, dict) or not isinstance(locations, dict):
            raise ValueError("译文或位置记录格式错误。")
        self.locations = locations.get("locations", {})
        self.actions = rm_choice_review.inspect_choices(self.source_data, self.locations)
        self._source_revision = {p.name: tm.file_revision(p) for p in self.source_data.glob("*.json")}
        self.state = _read_json(
            self.review_path,
            {"version": 1, "source": str(self.source), "dest": str(self.dest), "overrides": {}, "kept": [], "global_locks": [], "global_previous": {}},
        )
        if self.state.get("source") != str(self.source) or self.state.get("dest") != str(self.dest):
            raise ValueError("正文复核记录属于另一份游戏副本。")
        if (self.work/"剧情修复写入中.json").exists():
            import story_changes
            story_changes.recover(self)
            if tm.file_revision(self.review_path)!=self._revision:
                raise ValueError("另一个窗口已完成剧情修复，请重新打开复核。")
        self.state.setdefault("overrides", {})
        self.state.setdefault("kept", [])
        self.state.setdefault("global_locks", [])
        self.state.setdefault("global_previous", {})
        # Inserting an earlier map can renumber equal lines. Only a unique
        # match of the original evidence may move a saved correction.
        restored = {}
        for key, edit in self.state["overrides"].items():
            source = edit.get("source")
            if source and edit.get("evidence"):
                candidates = [i for i, row in enumerate(self._locations(source))
                              if self._same_evidence(row, edit["evidence"])]
                if len(candidates) == 1:
                    key = _location_id(source, candidates[0])
                    edit["evidence"] = self._location_evidence(self._locations(source)[candidates[0]])
                else:
                    self.state.setdefault("unmatched", {})[key] = edit
                    continue
            if key in restored:
                raise ValueError("两处旧改译指向同一位置，请先复核。")
            restored[key] = edit
        self.state["overrides"] = restored
        self.state.setdefault("dest_hashes", None)
        if self.state["dest_hashes"] is None:
            self.state["dest_hashes"] = self._destination_hashes()
            self.save()

    def check_review_inputs(self):
        self.check_current()
        if (tm.file_revision(self.locations_path) != self._locations_revision
                or _read_json(self.translation_path, {}) != self.translations):
            raise ValueError("正文位置或译表已有变化，请重新打开复核。")
        if self._source_revision != {p.name: tm.file_revision(p) for p in self.source_data.glob("*.json")}:
            raise ValueError("原游戏已有变化，请重新打开复核。")
        self.assert_destination_pristine()

    def check_screenshot_target(self, row):
        """Long-running screenshot reviews must still point at the original event."""
        self.check_review_inputs()
        loc = row["location"]
        name = loc.get("file") or ""
        path = self.source_data / name
        if (name not in self._source_revision or not path.resolve().is_relative_to(self.source_data.resolve())
                or not (re.fullmatch(r"Map\d+\.json", name) or name == "CommonEvents.json")):
            raise ValueError("没有可核对的事件来源。")
        locations = {}
        extract = rm_embed.extract_common if name == "CommonEvents.json" else rm_embed.extract_map
        extract(path, {}, locations)
        rm_choice_review.inspect_choices(self.source_data, locations)
        known = self._location_evidence(loc)
        if not any(all(live.get(k) == v for k, v in known.items()) for live in locations.get(row["source"], [])):
            raise ValueError("原游戏的事件或分支已经变化，请重新提取。")

    def _safe_destination_file(self, name: str) -> Path:
        if Path(name).name != name or not name.lower().endswith(".json"):
            raise ValueError("不安全的游戏数据文件名。")
        if (self.dest_data.is_symlink() or getattr(self.dest_data, "is_junction", lambda: False)()
                or not self.dest_data.resolve().is_relative_to(self.dest)):
            raise ValueError("中文副本 data 目录是链接，拒绝写入。")
        candidate = self.dest_data / name
        if (candidate.is_symlink() or not candidate.resolve().is_relative_to(self.dest_data.resolve())
                or (candidate.exists() and candidate.stat().st_nlink > 1)):
            raise ValueError("中文副本数据文件指向目录外，拒绝写入。")
        return candidate

    def _destination_hashes(self) -> dict[str, str]:
        hashes: dict[str, str] = {}
        for path in self.dest_data.glob("*.json"):
            safe = self._safe_destination_file(path.name)
            if safe.is_file():
                hashes[path.name] = hashlib.sha256(safe.read_bytes()).hexdigest()
        return hashes

    def assert_destination_pristine(self) -> None:
        expected = self.state.get("dest_hashes")
        if not isinstance(expected, dict):
            raise ValueError("旧复核记录没有副本基线，拒绝覆盖可能的手动修改。")
        actual = self._destination_hashes()
        if actual != expected:
            raise ValueError("中文副本 JSON 已在工具外修改，拒绝覆盖；请先保留或合并手改。")

    def refresh_destination_baseline(self) -> None:
        self.state["dest_hashes"] = self._destination_hashes()
        self.save()

    def _backup_destination(self) -> Path:
        backup_root = self.work / "正文复核备份" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        backup_root.mkdir(parents=True, exist_ok=False)
        for path in self.dest_data.glob("*.json"):
            safe = self._safe_destination_file(path.name)
            if safe.is_file():
                shutil.copy2(safe, backup_root / path.name)
        return backup_root

    def _locations(self, source: str) -> list[dict[str, Any]]:
        rows = self.locations.get(source, [])
        return rows if isinstance(rows, list) else []

    def _initial(self, source, loc):
        saved = self.state.get("initial_context")
        if (not saved or source in self.state["global_locks"]
                or source in self.state["global_previous"] or source in self.state["kept"]):
            return {}
        result = saved.get(position_translation.game_key(source, loc), {})
        if loc.get("kind") != "message" and result.get("origin") not in (
                "rm_template", "character", "rm_adjacent_choice_term", "rm_button_bound_choice",
                "rm_scene_deferred_action", "rm_choice_missing_action", "rm_name", "rm_review", "rm_second"):
            return {}
        if result.get("base") != self.translations.get(source):
            return {}
        return result

    def rows(self, *, problems_only: bool = False, terms=None) -> list[dict[str, Any]]:
        import actor_names
        if terms is None:
            terms = local_qwen.local_terms(os.getenv("HANHUA_GLOSSARY", ""))
        result: list[dict[str, Any]] = []
        catalog = []
        global_locks = set(self.state["global_locks"])
        kept = set(self.state["kept"])
        for source in sorted(self.locations):
            translation = self.translations.get(source, "")
            for ordinal, location in enumerate(self._locations(source)):
                key = _location_id(source, ordinal)
                override = self.state["overrides"].get(key)
                keep = source in kept or bool(override and override.get("keep"))
                initial = {} if override or keep else self._initial(source, location)
                effective = source if keep else (override["translation"] if isinstance(override, dict)
                                                  else initial.get("translation", translation))
                status = "translated"
                action, reason = self.actions.get(id(location), ("", ""))
                label, term = rm_choice_review.action_wording(action, location.get("before"), terms)
                warnings = [] if keep else tm.warnings(source, effective) + rm_choice_review.check_action(action, effective or "", terms)
                if not keep and location.get("kind") in rm_embed.DISPLAY_TEXT:
                    warnings.extend(display_warnings(source, effective))
                if not keep and not override and source not in global_locks and location.get("kind") == "choice":
                    from translate_direct import missing_choice_action
                    if missing_choice_action(source, effective, terms):
                        warnings.append("选项只剩括注")
                check_name = (effective and not keep and not override and source not in global_locks
                              and source not in self.state.get("global_previous", {}) and _catalog_name(location)
                              and not any(t["target"] in effective for t in local_qwen.matched_terms(source, terms)))
                if check_name and _latin_label(source, effective):
                    warnings.append("名称疑为英文")
                if initial.get("warning"):
                    warnings.append(initial["warning"])
                if (not keep and not override and source not in global_locks
                        and source not in self.state["global_previous"]
                        and actor_names.runtime_actor_text_problem(source, effective)
                        and not any(local_qwen.matched_terms(source, terms))):
                    warnings.append("角色名与相邻称呼待核")
                if keep:
                    status = "kept"
                elif warnings:
                    status = "needs_review"
                result.append({
                    "note": (override or {}).get("note", ""), "warnings": warnings, "action": action,
                    "contextual": "translation" in initial, "following": location.get("following", []),
                    "pinned": bool(override and override.get("pinned")), "action_key": location.get("branch"),
                    "action_label": label, "action_term": term,
                    "action_reason": reason, "global_locked": source in global_locks, "global_kept": source in kept,
                    "id": key, "ordinal": ordinal, "source": source, "translation": effective, "global_translation": translation,
                    "locked": bool(isinstance(override, dict) and override.get("locked")), "status": status,
                    "file": location.get("file"), "kind": location.get("kind"), "speaker": location.get("speaker"),
                    "before": location.get("before", []), "after": location.get("after", []), "location": location,
                })
                if check_name:
                    catalog.append(result[-1])
        _review_series(catalog)
        import rm_name_consistency
        rm_name_consistency.annotate_plates(result, self.state["overrides"])
        import story_context
        story_context.annotate(result)
        if any(r["kind"] == "db" for r in result):
            import game_advisor
            game_advisor.annotate(self, result, terms)
        if self.state.get("characters"):
            from character_memory import annotate
            annotate(self, result, terms)
        player_address.annotate_title_conflicts(result)
        if any(edit.get("address") for edit in self.state["overrides"].values()):
            player_address.annotate(self.state, result, terms)
        return [row for row in result if not problems_only or row["status"] not in ("translated", "kept")]

    def _row(self, source: str, location: int) -> tuple[str, dict[str, Any]]:
        locations = self._locations(source)
        if location < 0 or location >= len(locations):
            raise ValueError("位置编号不存在。")
        return _location_id(source, location), locations[location]

    @staticmethod
    def _location_evidence(location: dict[str, Any]) -> dict[str, Any]:
        """Stable evidence required before an old position-specific edit moves."""
        return {
            key: location.get(key) for key in
            ("file", "kind", "owner", "index", "count", "choice", "field", "id", "eventId", "group", "key", "speaker", "before", "after", "following", "branch")
            if key in location
        }

    @classmethod
    def _same_evidence(cls, live, saved):
        actual = cls._location_evidence(live)
        if "following" not in saved:
            actual.pop("following", None)
        if rm_embed.prior_record_matches(live, saved):
            actual.update(before=saved["before"], speaker=saved.get("speaker"))
        return actual == saved

    def checks(self, row, text):
        terms = local_qwen.local_terms(os.getenv("HANHUA_GLOSSARY", ""))
        return tm.warnings(row["source"], text) + rm_choice_review.check_action(row["action"], text, terms)

    def _local_decision(self, source, location, text, *, lock=True, note="", keep=False):
        self.check_current()
        key, loc = self._row(source, location)
        if loc.get("branch") == "outdated":
            raise ValueError("原游戏提问或分支已经变化，请先重新提取。")
        previous = self.state["overrides"].get(key, self._initial(source, loc)).get("translation", self.translations.get(source, ""))
        row = {"source": source, "translation": previous, "location": loc}
        if source in self.state["kept"] and not keep:
            raise ValueError("这句已整句保留原文，请先撤回整句。")
        former = self.state["overrides"].get(key, {})
        edit = self.make_edit(row, text, note=note, lock=lock, keep=keep)
        if not keep and "address_context" in former:
            edit["address_context"] = former["address_context"]
            rule = former.get("address")
            if (rule and lock and player_address.replacement(dict(row, translation=text),
                                                            rule["new"], rule["old"])):
                edit["address"] = rule
        self.state["overrides"][key] = edit
        self.save()

    def keep_here(self, source, *, location=0):
        self._local_decision(source, location, source, keep=True)

    def set_translation(self, source: str, translation: str, *, scope: str = "all", location: int = 0, lock: bool = True, note: str = "") -> None:
        self.check_current()
        if source not in self.translations:
            raise ValueError("原文不在当前任务中。")
        validate_translation(source, translation)
        if scope == "all":
            self.state["forgotten_global"] = [v for v in self.state.get("forgotten_global", []) if v != source]
            if source not in self.state["global_locks"]:
                self.state["global_previous"][source] = self.translations.get(source, "")
            self.translations[source] = translation
            self.state["kept"] = [value for value in self.state["kept"] if value != source]
            if lock and source not in self.state["global_locks"]:
                self.state["global_locks"].append(source)
            _atomic_json(self.translation_path, self.translations)
        elif scope == "location":
            return self._local_decision(source, location, translation, note=note, lock=lock)
        else:
            raise ValueError("scope 只能是 all 或 location。")
        self.save()

    def keep(self, source: str) -> None:
        if source not in self.translations:
            raise ValueError("原文不在当前任务中。")
        if source not in self.state["kept"]:
            self.state["kept"].append(source)
        self.save()

    def revert(self, source: str, *, scope: str = "all", location: int = 0) -> None:
        self.check_current()
        if scope == "all":
            if source in self.state["global_previous"]:
                self.translations[source] = self.state["global_previous"].pop(source)
                _atomic_json(self.translation_path, self.translations)
            self.state["global_locks"] = [v for v in self.state["global_locks"] if v != source]
            for ordinal in range(len(self._locations(source))):
                self.state["overrides"].pop(_location_id(source, ordinal), None)
            self.state["kept"] = [value for value in self.state["kept"] if value != source]
        elif scope == "location":
            key, _ = self._row(source, location)
            self.state["overrides"].pop(key, None)
        else:
            raise ValueError("scope 只能是 all 或 location。")
        self.save()

    def unlock(self, source: str, *, location: int) -> None:
        key, _ = self._row(source, location)
        override = self.state["overrides"].get(key)
        if not isinstance(override, dict):
            raise ValueError("此处没有可解锁的单处译文。")
        override["locked"] = False
        self.save()

    def unlock_global(self, source: str) -> None:
        self.state["global_locks"] = [value for value in self.state["global_locks"] if value != source]
        self.save()

    def save(self) -> None:
        self.check_current()
        _atomic_json(self.review_path, self.state)
        self._revision = tm.file_revision(self.review_path)

    def export_retry(self, sources: list[str], *, locations: dict[str, int] | None = None) -> Path:
        request = self._retry_request(sources, locations)
        output = self.work / _RETRY
        _atomic_json(output, request)
        return output

    def _retry_request(self, sources, locations):
        unique = sorted(set(sources))
        missing = [source for source in unique if source not in self.translations]
        if missing:
            raise ValueError("选择项不属于当前任务。")
        contexts: dict[str, dict[str, Any]] = {}
        for source in unique:
            ordinal = (locations or {}).get(source, 0)
            loc = self._locations(source)[ordinal] if self._locations(source) and 0 <= ordinal < len(self._locations(source)) else {}
            contexts[source] = {
                "speaker": loc.get("speaker"), "previous": list(loc.get("before", []))[-2:],
                "following": list(loc.get("following", []))[:1],
                "choices": list(loc.get("after", []))[:4], "location": {key: loc[key] for key in ("file", "kind", "owner", "index") if key in loc},
            }
        import story_context
        story_context.enrich(contexts, self.locations,
                             suppressed={p.get("source") for p in self.state.get("characters",{}).values()})
        import game_advisor
        game_advisor.enrich(game_advisor.catalog(self), contexts, {
            src: [self._locations(src)[(locations or {}).get(src, 0)]]
            for src in unique if 0 <= (locations or {}).get(src, 0) < len(self._locations(src))
        })
        import actor_names
        actor_names.enrich_contexts(self.source_data, self.locations, contexts)
        return {"version": 1, "eligible_keys": unique, "contexts": contexts}

    @staticmethod
    def _prepare_retry(engine):
        if engine == "local" and os.environ.get("HANHUA_REVIEW_PREPARE") == "1":
            print(json.dumps({"type": "prepare_model"}, ensure_ascii=False), flush=True)
            # This only runs in the worker thread used by the Tk window.  The
            # launcher owns model startup and may reply ready or busy on stdin.
            answer = sys.stdin.readline().strip().lower()
            if answer != "ready":
                raise RuntimeError("本地模型尚未就绪，未发起重译。")

    def _translate_retry(self, request, engine, locations, *, controls=False):
        import translate_direct

        contexts = request["contexts"]
        if engine == "local" and self.state.get("characters"):
            from character_memory import Book
            self.check_review_inputs()
            book = Book(self)
            contexts = {src: book.context(_location_id(src, (locations or {}).get(src, 0)), ctx)
                        for src, ctx in contexts.items()}
        # translate_mapping writes its quality report next to the destination,
        # even before raising. Never give it the main translation directory.
        folder = self.work / "重译检查"
        folder.mkdir(exist_ok=True)
        if folder.resolve().parent != self.work.resolve():
            raise ValueError("重译检查目录不在当前任务下。")
        output = folder / _RETRY_RESULTS
        staged = {source: "" for source in request["eligible_keys"]}
        translate_direct.translate_mapping(
            staged, output, engine=engine, eligible_keys=set(staged), contexts=contexts,
            defer_control_errors=engine == "local", retry_controls=controls, game_locations=self.locations,
        )
        return staged

    def run_retry(self, sources: list[str], *, engine: str, locations: dict[str, int] | None = None) -> Path:
        """Run only named items into a staging file; never replace accepted text."""
        request = _read_json(self.export_retry(sources, locations=locations), {})
        if not isinstance(request.get("eligible_keys"), list):
            raise ValueError("待重译选择记录无效。")
        self._prepare_retry(engine)
        staged = self._translate_retry(request, engine, locations)
        output = self.work / _RETRY_RESULTS
        _atomic_json(output, staged)
        return output

    def run_control_retry(self, rows: list[dict[str, Any]]) -> dict[str, str]:
        """Each pass can represent one occurrence per source. Never publish by source."""
        groups = []
        seen = {}
        for row in rows:
            source = row["source"]
            index = seen.get(source, 0)
            if index == len(groups):
                groups.append([])
            groups[index].append(row)
            seen[source] = index + 1
        candidates = {}
        if groups:
            self._prepare_retry("local")
        for group in groups:
            locations = {row["source"]:row["ordinal"] for row in group}
            request = self._retry_request(list(locations), locations)
            values = self._translate_retry(request, "local", locations, controls=True)
            for row in group:
                if text := values.get(row["source"]):
                    candidates[row["id"]] = text
        return candidates

    def accept_retry(self, sources: list[str]) -> None:
        """Make selected staged results current only after a human confirms them."""
        staged = _read_json(self.work / _RETRY_RESULTS, {})
        requested = sorted(set(sources))
        protected = set(self.state["kept"]) | set(self.state["global_locks"])
        if protected.intersection(requested):
            raise ValueError("所选项含人工保留或全局锁定译文，未覆盖。")
        for source in requested:
            if source not in self.translations or not isinstance(staged.get(source), str):
                raise ValueError("选择项没有可确认的待重译结果。")
            self.set_translation(source, staged[source], scope="all")

    @staticmethod
    def _location_signature(location: dict[str, Any]) -> tuple[Any, ...]:
        return tuple(
            json.dumps(location.get(key), ensure_ascii=False, sort_keys=True)
            for key in ("file", "kind", "owner", "index", "count", "choice", "field", "id", "eventId", "group", "key", "speaker", "before", "after", "branch")
        )

    @staticmethod
    def _project_marker(source: Path) -> str | None:
        data = rm_embed.find_data_dir(source)
        if data is None:
            return None
        try:
            system = _read_json(data / "System.json", {})
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(system, dict):
            return None
        title = system.get("gameTitle")
        return str(title).strip() if isinstance(title, str) and title.strip() else None

    def _inheritance_plan(self, older_work: Path) -> dict[str, Any]:
        """Build a no-write upgrade plan. Every proposed transfer is explicit."""
        from game_texture_files import linked
        from review_quality import glossary,missing_terms
        terms=glossary()
        if linked(Path(older_work)):
            raise ValueError("旧工作目录不能是链接。")
        old = Path(older_work).resolve()
        if old==self.work or any(linked(old/name) for name in ("ManualTransFile.json","locations.json","source.txt",_REVIEW)):
            raise ValueError("请使用独立的旧版工作目录与记录。")
        translations = _read_json(old / "ManualTransFile.json", {})
        locations = _read_json(old / "locations.json", {}).get("locations", {})
        if not isinstance(translations, dict) or not isinstance(locations, dict):
            raise ValueError("旧任务缺少可读取的译文或位置记录。")
        old_source_text = (old / "source.txt").read_text(encoding="utf-8-sig").strip() if (old / "source.txt").is_file() else ""
        old_identity = rm_version_bridge.project_identity(Path(old_source_text)) if old_source_text else None
        old_actions = {}
        old_data = None
        tables = {}
        if old_identity:
            old_data = rm_embed.find_data_dir(Path(old_source_text))
            if old_data:
                old_actions = rm_choice_review.inspect_choices(old_data, locations)
        same_project = rm_version_bridge.same_project(old_identity, rm_version_bridge.project_identity(self.source))
        safe: list[str] = []
        moved: list[str] = []
        review: list[str] = []
        old_sources: set[str] = set()
        mappings: dict[str, list[tuple[int, int, str]]] = {}
        assignments = {}
        decisions = _read_json(old / _REVIEW, {})
        old_overrides = decisions.get("overrides", {}) if isinstance(decisions, dict) else {}
        if not isinstance(decisions,dict) or not isinstance(old_overrides,dict):
            raise ValueError("旧复核记录无效。")
        if decisions.get("source") and (not old_source_text or Path(decisions["source"]).resolve()!=Path(old_source_text).resolve()):
            same_project=False
        edited={}
        address_rows = None
        automatic=set()
        for edit in old_overrides.values():
            if isinstance(edit,dict) and isinstance(edit.get("source"),str):
                if edit.get("automatic"):
                    automatic.add(edit["source"])
                    continue
                edited.setdefault(edit["source"],[]).append(edit)
        kept=set(decisions.get("kept",[]))
        whole=kept | set(decisions.get("global_locks",[]))
        # Older imports also created global_previous for local-only edits.
        # With no explicit global lock, do not infer a second scope from that marker.
        whole.update(set(decisions.get("global_previous",{}))-set(edited)-automatic)
        local_only=set(edited)-whole
        for source, translation in translations.items():
            if not isinstance(source, str) or not isinstance(translation, str):
                continue
            if (not translation or translation==source) and source not in kept and source not in edited:
                continue
            old_sources.add(source)
            if not same_project or (source in automatic and source not in edited and source not in whole):
                review.append(source)
                continue
            if (any(local_qwen.matched_terms(source,terms)) or
                    any(not isinstance(v.get("translation"),str) or not v.get("evidence")
                        or not preserves_controls(source,v["translation"]) for v in edited.get(source,[])) or
                    source not in local_only and translation and not preserves_controls(source,translation)):
                review.append(source)
                continue
            if source not in self.translations:
                review.append(source)
                continue
            old_rows = locations.get(source, [])
            current_rows = self._locations(source)
            if not isinstance(old_rows, list) or not old_rows:
                review.append(source)
                continue
            if (any(not isinstance(point,dict) for point in old_rows) or
                    not rm_version_bridge.check_portraits(old_data,self.source_data,old_rows,current_rows,tables)):
                review.append(source)
                continue
            matched = rm_version_bridge.match_locations(source, old_rows, current_rows,
                                                        old_actions=old_actions, current_actions=self.actions)
            verified = [pair for pair in matched["safe"]
                        if self._same_database_record(old_data,old_rows[pair[0]],current_rows[pair[1]],tables)]
            if len(verified)!=len(matched["safe"]):
                review.append(source)
                continue
            mappings[source] = verified
            # The preview groups by source. Do not offer the whole row if
            # a local edit would be dropped, duplicated or sent elsewhere.
            destinations={}
            manually_moved=False
            for edit in edited.get(source,[]):
                hits=[(i,kind) for j,i,kind in verified if self._same_evidence(old_rows[j],edit["evidence"])]
                if len(hits)!=1 or hits[0][0] in destinations:
                    break
                i,kind=hits[0]
                if "address_context" in edit:
                    if address_rows is None:
                        address_rows = self._current_rows()
                        player_address.exchanges(list(address_rows.values()))
                    here = address_rows.get(_location_id(source, i))
                    if not here or player_address.identity(here) != edit["address_context"]:
                        break
                destinations[i]=edit
                manually_moved |= kind=="moved"
            if len(destinations)!=len(edited.get(source,[])):
                review.append(source)
                continue
            if destinations:
                assignments[source]=destinations
            if (not matched["review"] and len(matched["safe"]) == len(old_rows)
                    and len(old_rows) == len(current_rows)
                    and all(kind == "exact" for _, _, kind in verified)):
                safe.append(source)
                continue
            if manually_moved:
                moved.append(source)
            else:
                review.append(source)
        # These are report categories only.  Copying never happens until the
        # caller names candidates explicitly through accept_inheritance().
        protected = set(self.state["kept"]) | set(self.state["global_locks"]) | set(self.state.get("global_previous", {}))
        for source,targets in assignments.items():
            if any(_location_id(source,i) in self.state["overrides"] for i in targets):
                protected.add(source)
        protected_candidates = sorted((set(safe) | set(moved)).intersection(protected))
        safe = [source for source in safe if source not in protected]
        moved = [source for source in moved if source not in protected]
        profiles = decisions.get("characters", {}) if isinstance(decisions, dict) else {}
        anchors: dict[str, str] = {}
        faces={}
        for source, pairs in (mappings.items() if profiles else ()):
            old_rows, current_rows = locations.get(source, []), self._locations(source)
            for old_index, current_index, _ in pairs:
                before_face=rm_version_bridge.portrait(old_data,old_rows[old_index],faces)
                after_face=rm_version_bridge.portrait(self.source_data,current_rows[current_index],faces)
                if before_face is None or before_face!=after_face:continue
                anchors[tm.fingerprint([source, self._location_evidence(old_rows[old_index]), before_face])] = tm.fingerprint(
                    [source, self._location_evidence(current_rows[current_index]), after_face]
                )
        characters, character_review = rm_version_bridge.migrate_character_profiles(profiles if isinstance(profiles, dict) else {}, anchors)
        for pid,p in list(characters.items()):
            if (not same_project or pid in self.state.get("characters",{}) or
                    not isinstance(p.get("source"),str) or not isinstance(p.get("target"),str) or
                    missing_terms(p["source"],p["target"],terms)):
                character_review.append(pid)
                del characters[pid]
        return {
            "safe": sorted(safe),
            "moved": sorted(moved),
            "review": sorted(review),
            "new": sorted(set(self.translations) - old_sources),
            "removed": sorted(old_sources - set(self.translations)),
            "protected": protected_candidates,
            "characters": sorted(characters),
            "character_review": character_review,
            "_old": old,
            "_translations": translations,
            "_decisions": decisions if isinstance(decisions, dict) else {},
            "_mappings": mappings,
            "_edits":edited,
            "_assignments":assignments,
            "_whole":whole,
            "_characters": characters,
            "_stamp": tm.fingerprint([str(old),old_source_text,translations,locations,decisions,mappings,characters,terms,
                                      self.translations,self.state]),
            "_locations":locations,
        }

    def inheritance_candidates(self, older_work: Path) -> dict[str, list[str]]:
        """Compare an older task without copying anything into the current task."""
        plan = self._inheritance_plan(older_work)
        return {key: value for key, value in plan.items() if not key.startswith("_")}

    def _same_database_record(self, old_data: Path | None, old_location: dict[str, Any], current_location: dict[str, Any], tables) -> bool:
        """A same-ID database string is unsafe when its original record changed."""
        if old_location.get("kind") != "db":
            return True
        if old_data is None or current_location.get("kind") != "db":
            return False
        file, ident = old_location.get("file"), old_location.get("id")
        if not isinstance(file, str) or not isinstance(ident, int) or (file, ident) != (current_location.get("file"), current_location.get("id")):
            return False
        from rm_version_prefill import _same_database_evidence
        return _same_database_evidence(old_data,self.source_data,[old_location],[current_location],[(0,0,"exact")],tables)

    @staticmethod
    def _edition_slice(table,state,sources,people):
        # Scope the undo to the selected originals, not to a snapshot of the entire work.
        sources=set(sources)
        people=set(people)
        return dict(translations={s:table[s] for s in sources},
                    overrides={k:v for k,v in state["overrides"].items() if v.get("source") in sources},
                    global_previous={s:v for s,v in state["global_previous"].items() if s in sources},
                    kept=sorted(sources.intersection(state["kept"])),
                    global_locks=sorted(sources.intersection(state["global_locks"])),
                    forgotten_global=sorted(sources.intersection(state.get("forgotten_global",()))),
                    characters={k:v for k,v in state.get("characters",{}).items() if k in people})

    def accept_inheritance(self, older_work: Path, sources: list[str], *, character_ids=(),expected=None) -> None:
        """Validate the user selection against both works and stage just those decisions."""
        self.check_review_inputs()
        plan=self._inheritance_plan(older_work)
        if expected is not None and expected!=plan["_stamp"]:
            raise ValueError("旧版决定、原文或用词已有变化，请重新比较。")
        people=sorted(set(character_ids))
        requested=sorted(set(sources))
        if not requested and not people:
            return
        if set(people)-set(plan["characters"]):
            raise ValueError("角色标记尚未唯一定位，或本版已有档案，未迁移。")
        protected=set(self.state["kept"])|set(self.state["global_locks"])|set(self.state["global_previous"])
        if (protected|set(plan["protected"])).intersection(requested):
            raise ValueError("所选项含人工保留或全局锁定译文，未覆盖。")
        if set(requested)-set(plan["safe"])-set(plan["moved"]):
            raise ValueError("只可采用原文、位置、动作和用词都已核实的候选。")
        old,decisions=plan["_translations"],plan["_decisions"]
        updated=deepcopy(self.state)
        table=dict(self.translations)
        before=self._edition_slice(table,self.state,requested,people)
        exact=set(plan["safe"])
        pending={}
        for source in requested:
            destinations=plan["_assignments"].get(source,{})
            if source in exact and (source in plan["_whole"] or not destinations):
                if old[source]:
                    validate_translation(source,old[source])
                    table[source]=old[source]
                updated["global_previous"][source]=self.translations[source]
                for field in ("kept","global_locks","forgotten_global"):
                    if source in decisions.get(field,[]) and source not in updated.setdefault(field,[]):
                        updated[field].append(source)
            for i,edit in destinations.items():
                key=_location_id(source,i)
                if key in updated["overrides"] or key in pending:raise ValueError("所选位置已有其他改译。")
                validate_translation(source,edit["translation"])
                if edit.get("keep") and edit["translation"]!=source:
                    raise ValueError("旧版原文保留决定不一致。")
                copy=dict(edit,evidence=self._location_evidence(self._locations(source)[i]),
                          previous=self.translations[source],inherited_version=str(plan["_old"]))
                copy.pop("story_batch",None)
                pending[key]=copy
        updated["overrides"].update(pending)
        if people:
            updated.setdefault("characters",{}).update({key:plan["_characters"][key] for key in people})
        applied=self._edition_slice(table,updated,requested,people)
        updated["last_inheritance"]=dict(before=before,sources=requested,people=people,after=tm.fingerprint(applied),
                                          origin=str(plan["_old"]))
        rm_version_bridge.commit_work(self,table,updated)

    def inherit_characters(self, older_work: Path, ids: list[str]) -> None:
        self.accept_inheritance(older_work,[],character_ids=ids)

    def undo_inheritance(self) -> None:
        self.check_review_inputs()
        saved=self.state.get("last_inheritance")
        if not isinstance(saved,dict):
            raise ValueError("没有可撤回的旧版沿用。")
        if "after" not in saved:
            raise ValueError("这批来自旧工具，没有写入后的核对记录。请在正文中逐处撤回，以免覆盖后续修改。")
        keys=set(saved["sources"])
        people=set(saved["people"])
        actual=self._edition_slice(self.translations,self.state,keys,people)
        if tm.fingerprint(actual)!=saved["after"]:
            raise ValueError("这批内容已有后续修改，未覆盖。请在正文复核中逐处核对。")
        prior=saved["before"]
        if (set(prior["translations"])!=keys or not set(prior["characters"]).issubset(people)
                or any(e.get("source") not in keys for e in prior["overrides"].values())):
            raise ValueError("撤回记录不属于当前选择。")
        updated=deepcopy(self.state)
        table={**self.translations,**prior["translations"]}
        for field in ("overrides","characters","global_previous"):
            for k in actual[field]:updated[field].pop(k,None)
            if prior[field]:updated.setdefault(field,{}).update(prior[field])
        for field in ("global_locks","kept","forgotten_global"):
            if field in updated or prior[field]:
                updated[field]=[s for s in updated.get(field,()) if s not in keys]+prior[field]
        updated.pop("last_inheritance",None)
        rm_version_bridge.commit_work(self,table,updated)

    def _put_sentinel(self, data: dict[str, Any], loc: dict[str, Any], source: str, sentinel: str) -> None:
        owner = str(loc.get("owner", ""))
        kind = loc.get("kind")
        # Event-command locations have a stable owner.  Everything else is
        # addressed by the ids/fields emitted by rm_embed.extract_game.
        if owner.startswith("event:"):
            _, event_id, _, page = owner.split(":")
            event = (data.get("events") or [])[int(event_id)]
            commands = event["pages"][int(page)]["list"]
        elif owner.startswith("troop:"):
            _, troop_id, _, page = owner.split(":")
            troop = next(item for item in data if item and item.get("id") == int(troop_id))
            commands = troop["pages"][int(page)]["list"]
        elif owner.startswith("common:"):
            event_id = int(owner.split(":", 1)[1])
            event = next(item for item in data if item and item.get("id") == event_id)
            commands = event["list"]
        else:
            commands = None
        if commands is None:
            if kind in ("displayName", "system"):
                field = str(loc.get("field", "displayName"))
                if data.get(field) != source:
                    raise ValueError("原游戏字段已改变，停止按位置写回。")
                data[field] = sentinel
                return
            if kind == "eventName":
                event = next((item for item in (data.get("events") or []) if item and item.get("id") == loc.get("eventId")), None)
                if not isinstance(event, dict) or event.get("name") != source:
                    raise ValueError("原游戏事件名已改变，停止按位置写回。")
                event["name"] = sentinel
                return
            if kind == "ceName":
                event = next((item for item in data if item and item.get("id") == loc.get("eventId")), None)
                if not isinstance(event, dict) or event.get("name") != source:
                    raise ValueError("原游戏公共事件名已改变，停止按位置写回。")
                event["name"] = sentinel
                return
            if kind == "db":
                item = next((row for row in data if row and row.get("id") == loc.get("id")), None)
                field = str(loc.get("field", ""))
                if not isinstance(item, dict) or item.get(field) != source:
                    raise ValueError("原游戏数据库字段已改变，停止按位置写回。")
                item[field] = sentinel
                return
            if kind == "terms":
                terms = data.get("terms") or {}
                group = str(loc.get("group", "")); index = int(loc.get("index", -1))
                values = terms.get(group) if isinstance(terms, dict) else None
                if not isinstance(values, list) or not 0 <= index < len(values) or values[index] != source:
                    raise ValueError("原游戏术语已改变，停止按位置写回。")
                values[index] = sentinel
                return
            if kind == "termMessage":
                messages = (data.get("terms") or {}).get("messages") or {}
                key = str(loc.get("key", ""))
                if not isinstance(messages, dict) or messages.get(key) != source:
                    raise ValueError("原游戏术语消息已改变，停止按位置写回。")
                messages[key] = sentinel
                return
            raise ValueError("此类位置暂不支持只改一处。")
        index = int(loc["index"])
        command = commands[index]
        if kind == "plugin_text":
            params = command.get("parameters")
            if (command.get("code") != 357 or rm_embed.picture_text(params) != source
                    or loc.get("field") != f"{params[0]}.{params[1]}.text"):
                raise ValueError("原游戏插件指令或文字已改变，停止按位置写回。")
            params[3]["text"] = sentinel
            return
        if kind == "speaker":
            if command.get("code") != 101 or command["parameters"][4] != source:
                raise ValueError("原游戏事件已改变，停止按位置写回。")
            command["parameters"][4] = sentinel
            return
        if kind == "message":
            if command.get("code") != 101:
                raise ValueError("原游戏事件已改变，停止按位置写回。")
            count = int(loc.get("count", 0))
            lines = [commands[index + offset]["parameters"][0] for offset in range(1, count + 1)]
            if "\n".join(lines) != source:
                raise ValueError("原游戏对白已改变，停止按位置写回。")
            commands[index + 1 : index + 1 + count] = [{"code": 401, "indent": command.get("indent", 0), "parameters": [sentinel]}]
            return
        if kind == "scroll":
            if command.get("code") != 105:
                raise ValueError("原游戏卷动文本已改变，停止按位置写回。")
            count = int(loc.get("count", 0))
            lines = [commands[index + offset]["parameters"][0] for offset in range(1, count + 1)]
            if "\n".join(lines) != source:
                raise ValueError("原游戏卷动文本已改变，停止按位置写回。")
            commands[index + 1 : index + 1 + count] = [{"code": 405, "indent": command.get("indent", 0), "parameters": [sentinel]}]
            return
        if kind == "choice":
            choice = int(loc["choice"])
            if command.get("code") != 102 or command["parameters"][0][choice] != source:
                raise ValueError("原游戏选项已改变，停止按位置写回。")
            command["parameters"][0][choice] = sentinel
            return
        if kind == "actor_field":
            if command.get("code") not in (320, 324, 325) or len(command.get("parameters") or []) < 2 or command["parameters"][1] != source:
                raise ValueError("原游戏角色字段已改变，停止按位置写回。")
            command["parameters"][1] = sentinel
            return
        raise ValueError("此类位置暂不支持只改一处。")

    def apply(self) -> dict[str, int]:
        self.check_current()
        self.assert_destination_pristine()
        if self._source_revision != {p.name: tm.file_revision(p) for p in self.source_data.glob("*.json")}:
            raise ValueError("打开后原游戏数据有变化，未覆盖中文副本。请重新提取并核对修改。")
        # Older jobs can contain a control sequence that pre-dates validation.
        # Validate the effective entries before backing up or touching the copy.
        for row in self.rows():
            if row["status"] != "kept" and row["translation"] and row["translation"] != row["source"]:
                validate_translation(row["source"], row["translation"])
        kept = set(self.state.get("kept", []))
        mapping = {
            source: value for source, value in self.translations.items()
            if source not in kept and isinstance(value, str) and value and value != source
            and writable(source, value)
        }
        edits = self.state["overrides"].copy()
        if self.state.get("initial_context"):
            for source, rows in self.locations.items():
                for ordinal, loc in enumerate(rows):
                    initial = self._initial(source, loc)
                    if initial.get("translation") and initial["translation"] != self.translations.get(source):
                        validate_translation(source, initial["translation"])
                        edits.setdefault(_location_id(source, ordinal), {
                            "translation": initial["translation"], "evidence": self._location_evidence(loc)})
        indexes = {_location_id(source, ordinal): (source, ordinal)
                   for source, rows in self.locations.items() for ordinal in range(len(rows))} if edits else {}
        data_files: dict[Path, Any] = {}
        overrides: list[tuple[str, dict[str, Any], str, int, dict[str, Any]]] = []
        for key, override in edits.items():
            if not isinstance(override, dict):
                continue
            match = indexes.get(key)
            if match is None:
                raise ValueError("复核记录的位置已不属于当前任务，停止写回。")
            source, ordinal = match
            if source in kept:
                continue
            location = self._locations(source)[ordinal]
            if location.get("branch") == "outdated":
                raise ValueError("原游戏提问或分支已经变化，请先重新提取，未写回。")
            if override.get("evidence") != self._location_evidence(location):
                raise ValueError("旧版单处修改的位置证据不再匹配，留待人工复核。")
            self._safe_destination_file(str(location["file"]))
            overrides.append((key, override, source, ordinal, location))
        # Replacing a multi-line command shortens its command list.  Work from
        # the back so independent identical blocks retain their recorded range.
        for key, override, source, ordinal, location in sorted(overrides, key=lambda item: (str(item[4]["file"]), -int(item[4].get("index", 0)))):
            path = self.source_data / str(location["file"])
            if path not in data_files:
                data_files[path] = json.loads(path.read_text(encoding="utf-8-sig"))
            sentinel = _sentinel(key)
            self._put_sentinel(data_files[path], location, source, sentinel)
            mapping[sentinel] = str(override["translation"])
        backup = self._backup_destination()
        try:
            for source_file in self.source_data.glob("*.json"):
                destination = self._safe_destination_file(source_file.name)
                if source_file in data_files:
                    destination.write_text(json.dumps(data_files[source_file], ensure_ascii=False, separators=(",", ":")), encoding="utf8")
                else:
                    shutil.copy2(source_file, destination)
            # The temporary keys represent real originals validated above, not
            # the literal sentinel (which has no formatting or dialogue).
            checked = rm_embed._CheckedMapping(mapping)
            # Opening an old review must not apply a coincidentally matching
            # translation to a picture the user cannot yet see in the index.
            checked.picture_keys = {src for src, rows in self.locations.items()
                                    if any(loc.get("kind") == "plugin_text" for loc in rows)}
            checked.picture_keys.update(_sentinel(key) for key, _, _, _, loc in overrides
                                        if loc.get("kind") == "plugin_text")
            receipt = rm_embed.inject_game(self.dest_data, checked, return_receipt=True)
        except Exception:
            for saved in backup.glob("*.json"):
                shutil.copy2(saved, self._safe_destination_file(saved.name))
            raise
        rm_embed.sync_window_titles(self.source, self.dest, backup)
        self.refresh_destination_baseline()
        originals = {_sentinel(key): source for key, _, source, _, _ in overrides}
        # A sentinel restoring a plugin lookup key preserves the original
        # option. It is not an additional translated location.
        preserved = {key for key in receipt.keys if key in originals and mapping[key] == originals[key]}
        return {"changed_keys": len({originals.get(key, key) for key in receipt.keys - preserved}),
                "changed_locations": receipt.locations - len(preserved)}


def load(source: Path, dest: Path, work: Path | None = None) -> TextReview:
    destination = Path(dest)
    source_root = Path(source) if source else _source_from_copy(destination)
    if work is None:
        raise ValueError("需要当前任务的 work 目录。")
    return TextReview(source_root, destination, Path(work))


def publish(source: Path, dest: Path, work: Path, *, engine: str = "local") -> Path:
    state = TextReview(source, dest, work)
    state.refresh_destination_baseline()
    bat = dest / "复核游戏正文.bat"
    script = Path(__file__).resolve()
    # Start in UTF-8 before the first non-ASCII path and escape literal percent signs.
    args = [sys.executable, script, "--review", dest, "--work", work, "--engine", engine]
    command = " ".join('"' + str(arg).replace("%", "%%") + '"' for arg in args)
    text = "@echo off\r\nsetlocal DisableDelayedExpansion\r\nchcp 65001 >nul\r\n" + command + "\r\nif errorlevel 1 pause\r\n"
    bat.write_bytes(text.encode("utf-8"))
    return bat


def run_gui(state: TextReview, engine: str) -> None:
    import tkinter as tk
    from rm_text_window import ReviewWindow

    root = tk.Tk()
    window = ReviewWindow(root, state, engine)
    root.mainloop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RPG Maker 正文复核")
    parser.add_argument("--review", required=True, help="中文副本根目录")
    parser.add_argument("--work", required=True, help="该副本对应的工作目录")
    parser.add_argument("--problems-only", action="store_true")
    parser.add_argument("--source")
    parser.add_argument("--translation")
    parser.add_argument("--scope", choices=("all", "location"), default="all")
    parser.add_argument("--location", type=int, default=0)
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--revert", action="store_true")
    parser.add_argument("--unlock", action="store_true")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--retry", nargs="*")
    parser.add_argument("--engine", choices=("local", "mt"), help="显式执行所选重译；未给则仅保存选择项")
    parser.add_argument("--accept-retry", nargs="*", help="人工确认后采用待重译结果")
    parser.add_argument("--inherit", help="旧版任务 work 目录，只比较候选，不自动写入")
    parser.add_argument("--accept-inherit", nargs="*", help="显式接受 --inherit 中位置未变或唯一定位的人工改译")
    parser.add_argument("--undo-inherit", action="store_true", help="撤回上次旧版沿用")
    args = parser.parse_args(argv)
    source = _source_from_copy(Path(args.review))
    record = Path(args.work) / "source.txt"
    if not record.is_file() or _identity(Path(record.read_text(encoding="utf-8-sig").strip())) != _identity(source):
        parser.error("工作目录与游戏来源不匹配，未读取或改写译文。")
    state = TextReview(source, Path(args.review), Path(args.work))
    actions = any((args.translation is not None, args.keep, args.revert, args.unlock, args.apply, args.retry is not None, args.accept_retry is not None, args.inherit, args.undo_inherit))
    # WinUI opens this process with its current engine/configuration.  A plain
    # invocation therefore opens a real editor; scripted calls remain CLI.
    if args.engine and not actions:
        run_gui(state, args.engine)
        return 0
    if args.translation is not None:
        if args.source is None:
            parser.error("--translation 需要 --source")
        state.set_translation(args.source, args.translation, scope=args.scope, location=args.location)
    if args.keep:
        if args.source is None:
            parser.error("--keep 需要 --source")
        state.keep(args.source)
    if args.revert:
        if args.source is None:
            parser.error("--revert 需要 --source")
        state.revert(args.source, scope=args.scope, location=args.location)
    if args.unlock:
        if args.source is None:
            parser.error("--unlock 需要 --source")
        if args.scope == "all":
            state.unlock_global(args.source)
        else:
            state.unlock(args.source, location=args.location)
    if args.retry is not None:
        result = state.run_retry(args.retry, engine=args.engine) if args.engine else state.export_retry(args.retry)
        print(result)
    if args.accept_retry is not None:
        state.accept_retry(args.accept_retry)
    if args.inherit:
        candidates = state.inheritance_candidates(Path(args.inherit))
        print(json.dumps(candidates, ensure_ascii=False, indent=2))
        if args.accept_inherit is not None:
            state.accept_inheritance(Path(args.inherit), args.accept_inherit)
    if args.undo_inherit:
        state.undo_inheritance()
    if args.apply:
        print(json.dumps(state.apply(), ensure_ascii=False))
    if not actions:
        print(json.dumps(state.rows(problems_only=args.problems_only), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
