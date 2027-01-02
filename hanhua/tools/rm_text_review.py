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
from contextlib import nullcontext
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

    def __init__(self, source: Path, dest: Path, work: Path, *, persist_baseline: bool = True):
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
        self._game_version = tm.fingerprint(self._source_revision)
        self._dialogue_cache = {"version": self._game_version}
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
        legacy_revisions = {}
        for key, edit in self.state["overrides"].items():
            source = edit.get("source")
            if source and edit.get("evidence"):
                rows = self._locations(source)
                candidates = [i for i, row in enumerate(rows)
                              if self._same_evidence(row, edit["evidence"])]
                if len(candidates) == 1:
                    ordinal = candidates[0]
                    loc = rows[ordinal]
                    if loc.get("kind") == "message" and not self._same_dialogue(edit, loc, ordinal, rows):
                        self._detach(key, edit, changed=True)
                        continue
                    key = _location_id(source, ordinal)
                    current = self._location_evidence(loc)
                    if ("example_origin" not in edit and not edit.get("inherited_version")
                            and current.get("speaker") != edit["evidence"].get("speaker")):
                        edit["example_origin"] = {"position": self._example_place(edit["evidence"])}
                    edit["evidence"] = current
                    if loc.get("kind") == "message" and "dialogue_context" not in edit:
                        # Keep the proof outside the legacy edit so batch undo and
                        # transfer receipts still see the original decision.
                        legacy_revisions[tm.fingerprint(edit)] = self._source_revision[loc["file"]]
                else:
                    slot = self._message_slot(edit["evidence"])
                    changed = slot and any(self._message_slot(row) == slot for row in rows)
                    self._detach(key, edit, changed=changed)
                    continue
            if key in restored:
                raise ValueError("两处旧改译指向同一位置，请先复核。")
            restored[key] = edit
        self.state["overrides"] = restored
        if legacy_revisions or "legacy_dialogue_revisions" in self.state:
            self.state["legacy_dialogue_revisions"] = legacy_revisions
        self.state.setdefault("dest_hashes", None)
        if self.state["dest_hashes"] is None:
            self.state["dest_hashes"] = self._destination_hashes()
            if persist_baseline:
                self.save()

    def _detach(self, key, edit, *, changed):
        unmatched = self.state.setdefault("unmatched", {})
        if key in unmatched and unmatched[key] != edit:
            key = tm.fingerprint([key, edit])
        unmatched[key] = dict(edit, changed_dialogue=True) if changed else edit

    @staticmethod
    def _dialogue_page(data, loc, cache):
        """Capture the original page before translated names or extra headers shift it."""
        from review_quality import _commands
        name, owner = tm.source_file(loc.get("file")), loc.get("owner")
        if not name.lower().endswith(".json") or not isinstance(owner, str):
            return [], {}
        path = data / name
        key = path, owner
        if key not in cache:
            try:
                if path.resolve().parent != data.resolve() or path.is_symlink():
                    return [], {}
                if path not in cache:
                    cache[path] = rm_embed.load_json(path)
                commands = _commands(cache[path], owner)
                cache[key] = commands, rm_choice_review._dialogue_branches(commands)
            except (KeyError, IndexError, ValueError, OSError, TypeError, AttributeError, StopIteration):
                return [], {}
        return cache[key]

    @staticmethod
    def _context_at(loc, commands, routes, source):
        from review_quality import _block
        i = loc.get("index")
        if not isinstance(i, int) or not 0 <= i < len(commands) or commands[i].get("code") != 101:
            return None
        name, face = rm_embed._voice(commands[i].get("parameters") or [])
        speaker = loc.get("speaker")
        if ("speaker" in loc and (speaker.strip() if isinstance(speaker, str) else "") != name
                or "face" in loc and loc["face"] != list(face or ())):
            return None
        try:
            if loc.get("kind") == "speaker":
                if name != source.strip():
                    return None
            elif "\n".join(_block(commands, i)[1]) != source:
                return None
        except (AttributeError, KeyError, IndexError, TypeError):
            return None
        return tm.fingerprint([name, face, routes.get(i)])

    def _dialogue_context(self, loc, source):
        if tm.source_file(loc.get("file")) not in self._source_revision:
            return None
        return self._context_at(loc, *self._dialogue_page(self.source_data, loc, self._dialogue_cache), source)

    def _bind_dialogue(self, edit, loc):
        if loc.get("kind") == "message":
            context = self._dialogue_context(loc, edit["source"])
            if context is None or edit.get("dialogue_context", context) != context:
                raise ValueError("原游戏事件已改变，请先重新提取并核对改译。")
            edit["dialogue_context"] = context
            # Also covers "keep original" and unlocked edits, which have no
            # example origin. Undo may leave the copy one decision behind.
            edit["dialogue_revision"] = self._source_revision[loc["file"]]
        return edit

    def make_edit(self, row, text, **options):
        return self._bind_dialogue(super().make_edit(row, text, **options), row["location"])

    @staticmethod
    def _prior_text(state, translations, locations):
        """Project the same position-specific names and text as the previous writer."""
        prior = {}
        if state.get("initial_context"):
            for src, rows in locations.items():
                if not isinstance(rows, list):
                    continue
                for loc in rows:
                    if not isinstance(loc, dict) or loc.get("kind") not in ("speaker", "message"):
                        continue
                    item = TextReview._saved_initial(src, loc, state, translations)
                    if (item.get("translation") and type(loc.get("index")) is int
                            and isinstance(loc.get("file"), str) and isinstance(loc.get("owner"), str)):
                        prior[loc["file"], loc["owner"], loc["index"], loc["kind"], src] = item["translation"]
        for edit in state["overrides"].values():
            if not isinstance(edit, dict) or not isinstance(edit.get("evidence"), dict):
                continue
            loc = edit["evidence"]
            if (loc.get("kind") in ("speaker", "message") and type(loc.get("index")) is int
                    and isinstance(loc.get("file"), str) and isinstance(loc.get("owner"), str)
                    and isinstance(edit.get("source"), str) and isinstance(edit.get("translation"), str)):
                prior[loc["file"], loc["owner"], loc["index"], loc["kind"], edit["source"]] = edit["translation"]
        return prior

    def _same_dialogue(self, edit, target, ordinal, rows, *, previous=None):
        source = edit["source"]
        context = self._dialogue_context(target, source)
        if context is None:
            return False
        if previous is None:
            previous = target, self.source_data, self.state, self.translations, self.locations, self.work, self._dialogue_cache
        loc, data, state, translations, locations, work, cache = previous
        renumbered = state["overrides"].get(_location_id(source, ordinal)) is not edit
        if "dialogue_context" in edit:
            if edit["dialogue_context"] != context:
                return False
            if (edit.get("dialogue_revision") == self._source_revision[target["file"]]
                    and self._same_evidence(target, edit["evidence"])):
                return True
            # Re-extraction can reuse the offset of an identical line. Check
            # the old version/copy if the ordinal changed or a twin remains.
            if not renumbered and not any(
                    i != ordinal and self._same_evidence(row, dict(edit["evidence"], index=row.get("index")))
                    and self._context_at(row, *self._dialogue_page(data, row, cache), source) == context
                    for i, row in enumerate(rows)):
                return True
        else:
            # A later saved draft on another line may not have been written
            # into the protected copy yet. Reuse only an already verified map.
            revisions = state.get("legacy_dialogue_revisions")
            if (isinstance(revisions, dict) and revisions.get(tm.fingerprint(edit)) == self._source_revision[target["file"]]
                    and self._same_evidence(target, edit["evidence"])):
                return True
        # Older decisions can prove the original version, or use that task's
        # protected copy. Never infer the old branch from the target copy.
        live, routes = self._dialogue_page(data, loc, cache)
        if self._context_at(loc, live, routes, source) != context:
            return False
        origin = edit.get("example_origin") or {}
        if not isinstance(origin, dict):
            return False
        if origin.get("version") and not edit.get("inherited_version"):
            if "version" not in cache:
                cache["version"] = tm.fingerprint({p.name: tm.file_revision(p) for p in data.glob("*.json")})
            if origin["version"] == cache["version"]:
                return True
        from review_quality import _block, _commands
        name, owner, index = loc["file"], loc["owner"], loc["index"]
        try:
            if ("prior", name) not in cache:
                dest = Path(state["dest"])
                if not dest.is_absolute() or not dest.is_dir() or dest.is_symlink():
                    return False
                prior = self._copy_file(dest, rm_embed.find_data_dir(dest), name)
                digest = (state.get("dest_hashes") or {}).get(name)
                if not digest or digest != tm.file_revision(prior):
                    return False
                cache["prior", name] = rm_embed.load_json(prior)
            before = _commands(cache["prior", name], owner)
            # Account for extra pages, per-character terms and translated speakers.
            if "prior_text" not in cache:
                cache["prior_text"] = self._prior_text(state, translations, locations)
            key = "expected", name, owner
            if key not in cache:
                expected, speakers = {}, {}

                def projected(i, kind, src):
                    if src in state.get("kept", ()):
                        return src
                    return cache["prior_text"].get((name, owner, i, kind, src)) or translations.get(src) or src

                for i, command in enumerate(live):
                    if command.get("code") == 101:
                        params = command.get("parameters") or []
                        speaker = params[4] if len(params) > 4 and isinstance(params[4], str) else ""
                        speakers[i] = projected(i, "speaker", speaker).strip()
                        expected[i] = projected(i, "message", "\n".join(_block(live, i)[1]))
                cache[key] = expected, speakers
            expected, speakers = cache[key]
            def original_map():
                # An older editor may have undone a name already printed in the
                # copy. Only the first, untouched map can prove that lost name.
                if renumbered or "dialogue_context" in edit:
                    return False
                if ("original", name) not in cache:
                    backups = work / "正文复核备份"
                    if not backups.is_dir() or backups.resolve() != backups:
                        return False
                    first = min((p for p in backups.iterdir() if re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9]{6}", p.name)),
                                default=None)
                    if not first or first.resolve() != first or not first.is_dir():
                        return False
                    saved = self._copy_file(work, first, name)
                    cache["original", name] = saved.is_file() and tm.file_revision(saved) == tm.file_revision(data / name)
                return cache["original", name]

            return rm_version_bridge.prior_dialogue_matches(
                live, before, index, index in routes, expected, renumbered=renumbered,
                speakers=speakers, translations=translations, original_map=original_map)
        except (KeyError, ValueError, TypeError, AttributeError, StopIteration, IndexError, OSError):
            return False

    @staticmethod
    def _message_slot(loc):
        if loc.get("kind") == "message":
            return loc.get("file"), loc.get("owner"), loc.get("index")

    def check_dialogue_edits(self):
        confirmed = {self._message_slot(e.get("evidence", {})) for e in self.state["overrides"].values()}
        for edit in self.state.get("unmatched", {}).values():
            if edit.get("changed_dialogue") and self._message_slot(edit["evidence"]) not in confirmed:
                raise ValueError("旧改译与当前对白的说话人、头像或分支无法核对，未写回。请核对原游戏版本或重新确认该处译文。")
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
        return self._copy_file(self.dest, self.dest_data, name)

    @staticmethod
    def _copy_file(dest: Path, data: Path | None, name: str) -> Path:
        if Path(name).name != name or not name.lower().endswith(".json"):
            raise ValueError("不安全的游戏数据文件名。")
        if (data is None or data.is_symlink() or getattr(data, "is_junction", lambda: False)()
                or not data.resolve().is_relative_to(dest)):
            raise ValueError("中文副本 data 目录是链接，拒绝写入。")
        candidate = data / name
        if (candidate.is_symlink() or not candidate.resolve().is_relative_to(data.resolve())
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

    def manually_covered(self, source: str) -> bool:
        """Use only edits rebound to the freshly extracted, unique occurrences."""
        rows = self._locations(source)
        for ordinal in range(len(rows)):
            edit = self.state["overrides"].get(_location_id(source, ordinal))
            if (not edit or not edit.get("evidence") or edit.get("automatic")
                    or not (edit.get("keep") or writable(source, edit.get("translation")))):
                return False
        return bool(rows)

    def _initial(self, source, loc):
        return self._saved_initial(source, loc, self.state, self.translations)

    @staticmethod
    def _saved_initial(source, loc, state, translations):
        saved = state.get("initial_context")
        if (not saved or source in state.get("global_locks", ())
                or source in state.get("global_previous", ()) or source in state.get("kept", ())):
            return {}
        result = saved.get(position_translation.game_key(source, loc), {})
        if loc.get("kind") != "message" and result.get("origin") not in (
                "rm_template", "character", "context_term", "rm_adjacent_choice_term", "rm_button_bound_choice",
                "rm_scene_deferred_action", "rm_choice_missing_action", "rm_name", "rm_review", "rm_second"):
            return {}
        if result.get("base") != translations.get(source):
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

    @staticmethod
    def _example_place(loc):
        # A compact immutable subset. The normal evidence still owns matching.
        position = {k: loc[k] for k in ("kind", "owner", "index", "choice", "field", "id",
                                        "eventId", "group", "key", "speaker")
                    if isinstance(loc.get(k), (str, int))}
        position["file"] = tm.source_file(loc.get("file"))
        return position

    def _capture_origin(self, row):
        return {"version": self._game_version, "position": self._example_place(row["location"])}

    def _read_origin(self, row, edit, saved, detached):
        inherited = bool(edit.get("inherited_version") or saved.get("inherited"))
        version = tm.revision_id(saved.get("version"))
        if row.get("global_example"):
            if not saved.get("text"):
                version = ""
            return dict(version=version, current_version=self._game_version, inherited=inherited,
                        position={}, verified=False)
        # Before this field existed, an inherited edit's evidence was replaced
        # with the new position. It cannot tell us where the old line was.
        prior = saved.get("position", {} if inherited else edit.get("evidence"))
        position = self._example_place(prior if isinstance(prior, dict) else {})
        current = self._example_place(row["location"]) if not detached else {}
        moved = bool(position["file"] and current and position != current)
        verified = bool(version == self._game_version and position["file"] in self._source_revision
                        and position == current and edit.get("evidence") and not detached)
        return dict(position=position, current=current, moved=moved, version=version, inherited=inherited,
                    verified=verified, current_version=self._game_version)

    def _invalid_example_ids(self, rows):
        """Verify the actual event or field, not just a possibly stale locations.json."""
        try:
            self.check_review_inputs()
        except (ValueError, OSError):
            return {row["id"] for row in rows}
        invalid, grouped = set(), {}
        for row in rows:
            name = tm.source_file(row["location"].get("file"))
            if not name or name not in self._source_revision:
                invalid.add(row["id"])
                continue
            grouped.setdefault(name, []).append(row)
        for name, group in grouped.items():
            path = self.source_data / name
            if path.is_symlink() or not path.resolve().is_relative_to(self.source_data.resolve()):
                invalid.update(row["id"] for row in group)
                continue
            locations = {}
            if name in rm_embed.DB_FIELDS:
                rm_embed.extract_db_array(path, rm_embed.DB_FIELDS[name], {}, locations)
            elif name == "System.json":
                rm_embed.extract_system(path, {}, locations)
            elif name == "CommonEvents.json" or re.fullmatch(r"Map\d+\.json", name):
                extract = rm_embed.extract_common if name == "CommonEvents.json" else rm_embed.extract_map
                extract(path, {}, locations)
                rm_choice_review.inspect_choices(self.source_data, locations)
            for row in group:
                expected = self._location_evidence(row["location"])
                if sum(self._same_evidence(loc, expected) for loc in locations.get(row["source"], [])) != 1:
                    invalid.add(row["id"])
        return invalid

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
        if self.state.get("characters") and lock and not keep:
            current = self._current_rows()[key]
            row.update(character_id=current.get("character_id"), character_name=current.get("character_name"))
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
        self._save_examples({key: edit})

    def keep_here(self, source, *, location=0):
        self._local_decision(source, location, source, keep=True)

    def set_translation(self, source: str, translation: str, *, scope: str = "all", location: int = 0, lock: bool = True, note: str = "") -> None:
        self.check_current()
        if source not in self.translations:
            raise ValueError("原文不在当前任务中。")
        validate_translation(source, translation)
        if scope == "location":
            return self._local_decision(source, location, translation, note=note, lock=lock)
        if scope != "all":
            raise ValueError("scope 只能是 all 或 location。")
        # A shared example lives in two files. Use the same recoverable pair
        # as version transfer so a failed save cannot attest to another text.
        updated = dict(self.state, global_locks=list(self.state["global_locks"]),
                       global_previous=self.state["global_previous"].copy(),
                       global_origins=self.state.get("global_origins", {}).copy())
        updated["forgotten_global"] = [v for v in self.state.get("forgotten_global", []) if v != source]
        updated["kept"] = [v for v in self.state["kept"] if v != source]
        if source not in updated["global_locks"]:
            updated["global_previous"][source] = self.translations[source]
            if lock:
                updated["global_locks"].append(source)
        if lock:
            updated["global_origins"][source] = {
                "version": self._game_version, "text": tm.fingerprint([source, translation])}
        else:
            updated["global_origins"].pop(source, None)
        rm_version_bridge.commit_work(self, {**self.translations, source: translation}, updated)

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
            self.state.get("global_origins", {}).pop(source, None)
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
        self.state.get("global_origins", {}).pop(source, None)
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
        # Anchor recovery to the original text table. The selected subset and
        # its staging file can change on each explicit retry in this window.
        position_options = {}
        lease = nullcontext()
        if engine == "mt" and "HANHUA_API_BATCH" in os.environ:
            from api_reply_recovery import managed_table
            from workspace_api_positions import source_version
            position_options["position_version"] = source_version(self.translations)
            lease = managed_table(self.work, self.source, self.dest, selected=staged)
        with lease:
            translate_direct.translate_mapping(
                staged, output, engine=engine, eligible_keys=set(staged), contexts=contexts,
                defer_control_errors=engine == "local", retry_controls=controls, game_locations=self.locations,
                **position_options,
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

    def _term_conflict(self, source, destinations, fallback, scoped):
        """Only compare positions the proposed import would actually replace."""
        for ordinal, loc in enumerate(self._locations(source)):
            target = destinations.get(ordinal, {}).get("translation", fallback)
            if target is None:
                continue
            rule = scoped.get(position_translation.game_key(source, loc)) if scoped else None
            rule = rule or self._initial(source, loc)
            if rule.get("origin") == "context_term" and rule.get("translation") != target:
                return True
        return False

    def _inheritance_plan(self, older_work: Path) -> dict[str, Any]:
        """Build a no-write upgrade plan. Every proposed transfer is explicit."""
        import context_terms
        from game_texture_files import linked
        from review_quality import glossary,missing_terms
        terms=glossary()
        raw_terms = os.environ.get("HANHUA_GLOSSARY", "")
        names = {r["source"] for r in context_terms.parse(raw_terms)}
        scoped, _ = context_terms.decisions(raw_terms, self.locations, names, self.translations)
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
        current_actions = {}
        old_data = None
        tables = {}
        if old_identity:
            old_data = rm_embed.find_data_dir(Path(old_source_text))
            if old_data:
                old_actions = rm_choice_review.inspect_choices(old_data, locations, include_dialogue_branches=True)
                current_actions = rm_choice_review.inspect_choices(self.source_data, self.locations,
                                                                   include_dialogue_branches=True)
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
            local = edited.get(source, [])
            if (any(local_qwen.matched_terms(source,terms)) or
                    any(not isinstance(v.get("translation"),str) or not isinstance(v.get("evidence"),dict)
                        or not v["evidence"] or not preserves_controls(source,v["translation"]) for v in local) or
                    source not in local_only and translation and not preserves_controls(source,translation)):
                review.append(source)
                continue
            if source not in self.translations:
                review.append(source)
                continue
            old_rows = locations.get(source, [])
            current_rows = self._locations(source)
            if not isinstance(old_rows, list) or not old_rows or any(not isinstance(row, dict) for row in old_rows):
                review.append(source)
                continue
            by_old = {}
            for edit in local:
                hits = [j for j, row in enumerate(old_rows) if self._same_evidence(row, edit["evidence"])]
                if len(hits) != 1 or hits[0] in by_old:
                    break
                by_old[hits[0]] = edit
            if len(by_old) != len(local):
                review.append(source)
                continue
            portraits = old_rows
            unique_contexts = False
            if source in local_only and all(e["evidence"].get("kind") == "message"
                                            and tm.revision_id(e.get("dialogue_context")) for e in local):
                # An in-place update can move even the old map's offsets.
                # Use the captured faces and only routes proved by a saved
                # context. The normal one-to-one match still owns the move.
                # A captured empty face is evidence too. The old offset can
                # now belong to a different character with a portrait.
                portraits = [r for j, r in enumerate(old_rows) if j not in by_old and not r.get("face")]
                routes = {}
                for row in current_rows:
                    if row.get("kind") == "message":
                        context = self._dialogue_context(row, source)
                        routes.setdefault(context, []).append(row)
                unique_contexts = None not in routes
                for j, edit in by_old.items():
                    matches = routes.get(edit["dialogue_context"], ())
                    if len(matches) == 1:
                        match = matches[0]
                        old_actions[id(old_rows[j])] = current_actions.get(id(match))
                        # A reconfirmed pre-portrait extraction still has the
                        # face in its saved context. Fill only this local copy.
                        if "face" not in old_rows[j] and match.get("face"):
                            old_rows[j]["face"] = list(match["face"])
                    else:
                        unique_contexts = False
            if not rm_version_bridge.check_portraits(old_data, self.source_data, portraits, current_rows, tables,
                                                     unique_contexts=unique_contexts):
                review.append(source)
                continue
            matched = rm_version_bridge.match_locations(source, old_rows, current_rows,
                                                        old_actions=old_actions, current_actions=current_actions)
            verified = [pair for pair in matched["safe"]
                        if self._same_database_record(old_data,old_rows[pair[0]],current_rows[pair[1]],tables)]
            if len(verified)!=len(matched["safe"]):
                review.append(source)
                continue
            # A character's voice anchor cannot use a pair that failed the
            # saved dialogue check. Other characters keep their own anchors.
            if by_old:
                verified = [(j, i, kind) for j, i, kind in verified
                            if j not in by_old or old_rows[j].get("kind") != "message"
                            or self._same_dialogue(by_old[j], current_rows[i], j, old_rows,
                                                   previous=(old_rows[j], old_data, decisions, translations, locations, old, tables))]
            mappings[source] = verified
            # The preview groups by source. Do not offer the whole row if
            # a local edit would be dropped, duplicated or sent elsewhere.
            destinations={}
            manually_moved=False
            for j, i, kind in verified:
                if j not in by_old:
                    continue
                edit = by_old[j]
                if "address_context" in edit:
                    if address_rows is None:
                        address_rows = self._current_rows()
                        player_address.exchanges(list(address_rows.values()))
                    here = address_rows.get(_location_id(source, i))
                    if not here or player_address.identity(here) != edit["address_context"]:
                        break
                destinations[i]=edit
                manually_moved |= kind=="moved"
            if len(destinations)!=len(local):
                review.append(source)
                continue
            exact = (not matched["review"] and len(matched["safe"]) == len(old_rows) == len(current_rows)
                     and all(kind == "exact" for _, _, kind in verified))
            fallback = (source if source in kept else translation) if exact and source not in local_only else None
            if (not exact and not manually_moved) or self._term_conflict(source, destinations, fallback, scoped):
                review.append(source)
                continue
            if destinations:
                assignments[source]=destinations
            (safe if exact else moved).append(source)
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
        for source, pairs in (mappings.items() if profiles else ()):
            old_rows, current_rows = locations.get(source, []), self._locations(source)
            for old_index, current_index, _ in pairs:
                prior, current = old_rows[old_index], current_rows[current_index]
                # A captured edit is not proof of a character's live anchor.
                if prior.get("kind") in ("message", "speaker"):
                    saved = self._context_at(prior, *self._dialogue_page(old_data, prior, tables), source)
                    if not saved or saved != self._dialogue_context(current, source):
                        continue
                before_face=rm_version_bridge.portrait(old_data,prior,tables)
                after_face=rm_version_bridge.portrait(self.source_data,current,self._dialogue_cache)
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
                                      self.translations,self.state,scoped]),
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
        result = dict(translations={s:table[s] for s in sources},
                    overrides={k:v for k,v in state["overrides"].items() if v.get("source") in sources},
                    global_previous={s:v for s,v in state["global_previous"].items() if s in sources},
                    kept=sorted(sources.intersection(state["kept"])),
                    global_locks=sorted(sources.intersection(state["global_locks"])),
                    forgotten_global=sorted(sources.intersection(state.get("forgotten_global",()))),
                    characters={k:v for k,v in state.get("characters",{}).items() if k in people})
        origins = {s:v for s,v in state.get("global_origins", {}).items() if s in sources}
        if origins:  # Preserve existing undo fingerprints for legacy decisions.
            result["global_origins"] = origins
        return result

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
                if source in decisions.get("global_locks", []):
                    prior = decisions.get("global_origins", {}).get(source)
                    updated.setdefault("global_origins", {})[source] = dict(
                        prior if isinstance(prior, dict) else {}, inherited=True)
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
                if "example_origin" not in edit and not edit.get("inherited_version"):
                    copy["example_origin"] = {"position": self._example_place(edit["evidence"])}
                copy.pop("story_batch",None)
                pending[key]=self._bind_dialogue(copy, self._locations(source)[i])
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
        for s in keys:
            updated.get("global_origins", {}).pop(s, None)
        if prior.get("global_origins"):
            updated.setdefault("global_origins", {}).update(prior["global_origins"])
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
            # On reopen the index and the edit can both predate a change to the MZ name.
            speaker = loc.get("speaker")
            saved_name = speaker.strip() if isinstance(speaker, str) else ""
            live_name, _ = rm_embed._voice(command.get("parameters") or [])
            if "speaker" in loc and saved_name != live_name:
                raise ValueError("原游戏对白的说话人已改变，未写回。请重新提取并核对改译。")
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
        self.check_dialogue_edits()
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
        # Check the body against the original 101 name before replacing that same name.
        for key, override, source, ordinal, location in sorted(
            overrides, key=lambda item: (str(item[4]["file"]), -int(item[4].get("index", 0)),
                                         item[4].get("kind") == "speaker")
        ):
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
        # Every changed slot has now been confirmed and written. Undoing
        # the new decision later must not reactivate the old warning.
        for detached in self.state.get("unmatched", {}).values():
            detached.pop("changed_dialogue", None)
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
    script = local_qwen.launcher_path(Path(__file__))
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
