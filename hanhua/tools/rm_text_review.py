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
import threading
from datetime import datetime
from pathlib import Path
from typing import Any
from unicodedata import normalize

import rm_embed
import local_qwen
import rm_choice_review
import position_translation
import translation_memory as tm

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
    return (_controls(source) == _controls(translation)
            and sorted(_ENGINE_PLACEHOLDER_RE.findall(source)) == sorted(_ENGINE_PLACEHOLDER_RE.findall(translation)))


def validate_translation(source: str, translation: str) -> None:
    if not isinstance(translation, str) or not translation.strip():
        raise ValueError("译文不能为空。")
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


class TextReview(tm.WorkMemory):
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

    def check_screenshot_target(self, row):
        """Long-running screenshot reviews must still point at the original event."""
        self.check_current()
        if (tm.file_revision(self.locations_path) != self._locations_revision
                or _read_json(self.translation_path, {}) != self.translations):
            raise ValueError("正文位置或译表已有变化，请重新打开复核。")
        if self._source_revision != {p.name: tm.file_revision(p) for p in self.source_data.glob("*.json")}:
            raise ValueError("原游戏已有变化，请重新打开复核。")
        self.assert_destination_pristine()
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
        if loc.get("kind") != "message" and result.get("origin") != "rm_template":
            return {}
        if result.get("base") != self.translations.get(source):
            return {}
        return result

    def rows(self, *, problems_only: bool = False, terms=None) -> list[dict[str, Any]]:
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
                check_name = (effective and not keep and not override and source not in global_locks
                              and source not in self.state.get("global_previous", {}) and _catalog_name(location)
                              and not any(t["target"] in effective for t in local_qwen.matched_terms(source, terms)))
                if check_name and _latin_label(source, effective):
                    warnings.append("名称疑为英文")
                if initial.get("warning"):
                    warnings.append(initial["warning"])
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
        self.state["overrides"][key] = self.make_edit(row, text, note=note, lock=lock, keep=keep)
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
        output = self.work / _RETRY
        _atomic_json(output, {"version": 1, "eligible_keys": unique, "contexts": contexts})
        return output

    def run_retry(self, sources: list[str], *, engine: str, locations: dict[str, int] | None = None) -> Path:
        """Run only named items into a staging file; never replace accepted text."""
        request = _read_json(self.export_retry(sources, locations=locations), {})
        selected = request.get("eligible_keys", [])
        if not isinstance(selected, list):
            raise ValueError("待重译选择记录无效。")
        if engine == "local" and os.environ.get("HANHUA_REVIEW_PREPARE") == "1":
            print(json.dumps({"type": "prepare_model"}, ensure_ascii=False), flush=True)
            # This only runs in the worker thread used by the Tk window.  The
            # launcher owns model startup and may reply ready or busy on stdin.
            answer = sys.stdin.readline().strip().lower()
            if answer != "ready":
                raise RuntimeError("本地模型尚未就绪，未发起重译。")
        import translate_direct

        staged = {source: "" for source in selected}
        output = self.work / _RETRY_RESULTS
        translate_direct.translate_mapping(
            staged,
            output,
            engine=engine,
            eligible_keys=set(staged),
            contexts=request.get("contexts") if isinstance(request.get("contexts"), dict) else None,
        )
        return output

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

    def inheritance_candidates(self, older_work: Path) -> dict[str, list[str]]:
        """Compare a user-selected older task without copying a single translation."""
        old = Path(older_work).resolve()
        translations = _read_json(old / "ManualTransFile.json", {})
        locations = _read_json(old / "locations.json", {}).get("locations", {})
        if not isinstance(translations, dict) or not isinstance(locations, dict):
            raise ValueError("旧任务缺少可读取的译文或位置记录。")
        old_source_text = (old / "source.txt").read_text(encoding="utf-8-sig").strip() if (old / "source.txt").is_file() else ""
        old_marker = self._project_marker(Path(old_source_text)) if old_source_text else None
        if old_marker:
            old_data = rm_embed.find_data_dir(Path(old_source_text))
            if old_data:
                rm_choice_review.inspect_choices(old_data, locations)
        same_project = bool(old_marker and old_marker == self._project_marker(self.source))
        safe: list[str] = []
        review: list[str] = []
        old_sources: set[str] = set()
        for source, translation in translations.items():
            if not isinstance(source, str) or not isinstance(translation, str) or not translation or translation == source:
                continue
            old_sources.add(source)
            if not same_project:
                review.append(source)
                continue
            if source not in self.translations:
                review.append(source)
                continue
            old_rows = locations.get(source, [])
            current_rows = self._locations(source)
            if (isinstance(old_rows, list) and old_rows
                    and sorted(self._location_signature(row) for row in old_rows)
                    == sorted(self._location_signature(row) for row in current_rows)):
                safe.append(source)
            else:
                review.append(source)
        # These are report categories only.  Copying never happens until the
        # caller names candidates explicitly through accept_inheritance().
        protected = set(self.state["kept"]) | set(self.state["global_locks"])
        protected_candidates = sorted(set(safe).intersection(protected))
        safe = [source for source in safe if source not in protected]
        return {
            "safe": sorted(safe),
            "review": sorted(review),
            "new": sorted(set(self.translations) - old_sources),
            "removed": sorted(old_sources - set(self.translations)),
            "protected": protected_candidates,
        }

    def accept_inheritance(self, older_work: Path, sources: list[str]) -> None:
        """Explicitly accept only exact-source, exact-location candidates."""
        self.check_current()
        candidates = self.inheritance_candidates(older_work)
        requested = sorted(set(sources))
        protected = set(self.state["kept"]) | set(self.state["global_locks"])
        if protected.intersection(requested):
            raise ValueError("所选项含人工保留或全局锁定译文，未覆盖。")
        rejected = set(requested) - set(candidates["safe"])
        if rejected:
            raise ValueError("仅能接受位置未变化的候选译文。")
        old = _read_json(Path(older_work) / "ManualTransFile.json", {})
        decisions = _read_json(Path(older_work) / _REVIEW, {})
        pending = {}
        for source in requested:
            validate_translation(source, old[source])
            for edit in decisions.get("overrides", {}).values():
                if edit.get("source") != source or not edit.get("evidence"):
                    continue
                matches = [i for i, row in enumerate(self._locations(source))
                           if self._location_evidence(row) == edit["evidence"]]
                if len(matches) != 1:
                    continue
                key = _location_id(source, matches[0])
                if key not in self.state["overrides"]:
                    validate_translation(source, edit["translation"])
                    pending[key] = edit
        for source in requested:
            self.state["global_previous"][source] = self.translations[source]
            self.translations[source] = old[source]
            if source in decisions.get("kept", []):
                self.state["kept"].append(source)
            if source in decisions.get("global_locks", []):
                self.state["global_locks"].append(source)
        self.state["overrides"].update(pending)
        _atomic_json(self.translation_path, self.translations)
        self.save()

    def _put_sentinel(self, data: dict[str, Any], loc: dict[str, Any], source: str, sentinel: str) -> None:
        owner = str(loc.get("owner", ""))
        kind = loc.get("kind")
        # Event-command locations have a stable owner.  Everything else is
        # addressed by the ids/fields emitted by rm_embed.extract_game.
        if owner.startswith("event:"):
            _, event_id, _, page = owner.split(":")
            event = (data.get("events") or [])[int(event_id)]
            commands = event["pages"][int(page)]["list"]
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
            and preserves_controls(source, value)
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
            receipt = rm_embed.inject_game(self.dest_data, mapping, return_receipt=True)
        except Exception:
            for saved in backup.glob("*.json"):
                shutil.copy2(saved, self._safe_destination_file(saved.name))
            raise
        rm_embed.sync_window_titles(self.source, self.dest, backup)
        self.refresh_destination_baseline()
        originals = {_sentinel(key): source for key, _, source, _, _ in overrides}
        return {"changed_keys": len({originals.get(key, key) for key in receipt.keys}), "changed_locations": receipt.locations}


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
    parser.add_argument("--accept-inherit", nargs="*", help="显式接受 --inherit 中位置未变的原文")
    args = parser.parse_args(argv)
    source = _source_from_copy(Path(args.review))
    record = Path(args.work) / "source.txt"
    if not record.is_file() or _identity(Path(record.read_text(encoding="utf-8-sig").strip())) != _identity(source):
        parser.error("工作目录与游戏来源不匹配，未读取或改写译文。")
    state = TextReview(source, Path(args.review), Path(args.work))
    actions = any((args.translation is not None, args.keep, args.revert, args.unlock, args.apply, args.retry is not None, args.accept_retry is not None, args.inherit))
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
    if args.apply:
        print(json.dumps(state.apply(), ensure_ascii=False))
    if not actions:
        print(json.dumps(state.rows(problems_only=args.problems_only), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
