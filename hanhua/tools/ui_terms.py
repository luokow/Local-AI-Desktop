"""Evidence-based protection for short Japanese game UI translations.

This module does not translate text.  It only accepts terminology that the
caller supplied explicitly, or names that can be read from paired game data.
When evidence is insufficient it leaves the proposed translation unchanged and
returns a review reason, rather than guessing a correction.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from dataclasses import field as dc_field
from pathlib import Path
from typing import Any


def _read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def _as_mapping(path: Path | None) -> dict[str, str]:
    if path is None:
        return {}
    value = _read_json(path)
    if not isinstance(value, dict):
        raise TypeError(
            "glossary must be a JSON object mapping source text to target text"
        )
    result: dict[str, str] = {}
    for source, target in value.items():
        if isinstance(source, str) and isinstance(target, str) and source and target:
            result[source] = target
    return result


def _json_files(path: Path | None) -> dict[str, Path]:
    if path is None:
        return {}
    if path.is_file():
        return {path.name: path}
    if not path.is_dir():
        raise ValueError(f"data path does not exist: {path}")
    return {
        str(item.relative_to(path)).replace("\\", "/"): item
        for item in path.rglob("*.json")
        if item.is_file()
    }


def _name_records(value: Any) -> list[tuple[str, str, str]]:
    """Return (id, field, text) from conventional RPG Maker name records."""
    records: list[tuple[str, str, str]] = []
    if isinstance(value, list):
        for item in value:
            records.extend(_name_records(item))
    elif isinstance(value, dict):
        record_id = value.get("id")
        if isinstance(record_id, (int, str)):
            for field in ("name", "nickname"):
                text = value.get(field)
                if isinstance(text, str) and text:
                    records.append((str(record_id), field, text))
        for child in value.values():
            if isinstance(child, (dict, list)):
                records.extend(_name_records(child))
    return records


def _is_japanese_text(value: str) -> bool:
    return any(
        "\u3040" <= char <= "\u30ff" or "\u3400" <= char <= "\u9fff" for char in value
    )


def _edit_distance_at_most_one(left: str, right: str) -> bool:
    """A bounded comparison used only to flag a possible OCR variant."""
    if abs(len(left) - len(right)) > 1:
        return False
    if len(left) == len(right):
        return sum(a != b for a, b in zip(left, right)) <= 1
    if len(left) > len(right):
        left, right = right, left
    index_left = index_right = differences = 0
    while index_left < len(left) and index_right < len(right):
        if left[index_left] == right[index_right]:
            index_left += 1
        else:
            differences += 1
            index_right += 1
            if differences > 1:
                return False
    return True


@dataclass
class Terms:
    """Terms backed by explicit terminology and read-only game data."""

    confirmed: dict[str, str] = dc_field(default_factory=dict)
    candidates: dict[str, list[dict[str, str]]] = dc_field(default_factory=dict)
    evidence: dict[str, list[dict[str, str]]] = dc_field(default_factory=dict)
    _priority: dict[str, int] = dc_field(default_factory=dict)

    @classmethod
    def from_files(
        cls,
        glossary: str | Path | None = None,
        source_data: str | Path | None = None,
        target_data: str | Path | None = None,
    ) -> Terms:
        terms = cls()
        for source, target in _as_mapping(Path(glossary) if glossary else None).items():
            terms._add_confirmed(
                source, target, {"kind": "glossary", "path": str(glossary)}, priority=2
            )
        source_files = _json_files(Path(source_data) if source_data else None)
        target_files = _json_files(Path(target_data) if target_data else None)
        paired: dict[str, list[tuple[str, dict[str, str]]]] = {}
        for relative_path, source_path in source_files.items():
            source_records = _name_records(_read_json(source_path))
            for record_id, field, source_name in source_records:
                terms._add_candidate(
                    source_name,
                    {
                        "kind": "source_data_name",
                        "path": relative_path,
                        "id": record_id,
                        "field": field,
                    },
                )
            target_path = target_files.get(relative_path)
            if target_path is None:
                continue
            source_by_id_field: dict[tuple[str, str], list[str]] = {}
            target_by_id_field: dict[tuple[str, str], list[str]] = {}
            for record_id, field, text in source_records:
                source_by_id_field.setdefault((record_id, field), []).append(text)
            for record_id, field, text in _name_records(_read_json(target_path)):
                target_by_id_field.setdefault((record_id, field), []).append(text)
            for key, source_names in source_by_id_field.items():
                target_names = target_by_id_field.get(key, [])
                if len(source_names) != 1 or len(target_names) != 1:
                    continue
                source_name = source_names[0]
                target_name = target_names[0]
                record_id, field = key
                paired.setdefault(source_name, []).append(
                    (
                        target_name,
                        {
                            "kind": "paired_id",
                            "path": relative_path,
                            "id": record_id,
                            "field": field,
                        },
                    )
                )
        for source_name, choices in paired.items():
            targets = {target for target, _ in choices}
            if len(targets) == 1:
                target_name = next(iter(targets))
                for _, proof in choices:
                    terms._add_confirmed(source_name, target_name, proof, priority=1)
        return terms

    def add_game_labels(self, data: Path, translated: Path) -> None:
        """Trust exact display labels, never editor names or event scripts."""
        pairs = {}
        for p in sorted(data.glob("Map[0-9]*.json")):
            if not re.fullmatch(r"Map\d+\.json", p.name):
                continue
            target = translated / p.name
            try:
                original = _read_json(p)
                localized = _read_json(target) if target.exists() else {}
            except (OSError, ValueError):
                continue
            if not isinstance(original, dict) or not isinstance(localized, dict):
                continue
            src, dst = original.get("displayName"), localized.get("displayName")
            if not isinstance(src, str) or not _is_japanese_text(src) or len(src) > 32:
                continue
            proof = {"kind": "map_display_name", "path": p.name}
            self._add_candidate(src, proof)
            if (
                isinstance(dst, str)
                and dst != src
                and re.fullmatch(r"[一-鿿0-9·・ ]{1,32}", dst)
            ):
                pairs.setdefault(src, []).append((dst, proof))
        try:
            sys_src = _read_json(data / "System.json")["terms"]
            sys_dst = _read_json(translated / "System.json")["terms"]
        except (OSError, ValueError, TypeError, KeyError):
            sys_src = sys_dst = {}
        if isinstance(sys_src, dict) and isinstance(sys_dst, dict):
            for field in ("basic", "commands", "params"):
                a, b = sys_src.get(field), sys_dst.get(field)
                if (
                    not isinstance(a, list)
                    or not isinstance(b, list)
                    or len(a) != len(b)
                ):
                    continue
                for i, (s, t) in enumerate(zip(a, b)):
                    if (
                        isinstance(s, str)
                        and isinstance(t, str)
                        and _is_japanese_text(s)
                        and s != t
                        and re.fullmatch("[一-鿿0-9·・ ]{1,32}", t)
                    ):
                        pairs.setdefault(s, []).append(
                            (t, {"kind": "game_menu", "field": field, "id": str(i)})
                        )
        for src, labels in pairs.items():
            if len({t for t, _ in labels}) == 1:
                for target, proof in labels:
                    self._add_confirmed(src, target, proof, priority=1)

    def _add_confirmed(
        self, source: str, target: str, proof: dict[str, str], *, priority: int
    ) -> None:
        current_priority = self._priority.get(source, -1)
        if priority > current_priority:
            self.confirmed[source] = target
            self._priority[source] = priority
        elif priority == current_priority and self.confirmed.get(source) != target:
            self.confirmed.pop(source, None)
        self.evidence.setdefault(source, []).append(proof)

    def _add_candidate(self, source: str, proof: dict[str, str]) -> None:
        self.candidates.setdefault(source, []).append(proof)

    def check(
        self, src: str, dst: str, *, alternate: str | None = None
    ) -> dict[str, Any]:
        if not isinstance(src, str) or not isinstance(dst, str):
            raise TypeError("src and dst must be strings")
        expected = self.confirmed.get(src)
        if expected is not None and dst != expected:
            return {
                "target": expected,
                "reasons": ["protected_target_mismatch"],
                "evidence": self.evidence[src],
            }
        embedded_proofs: list[dict[str, str]] = []
        for source_name, target_name in self.confirmed.items():
            if source_name != src and source_name in src and target_name not in dst:
                embedded_proofs.extend(self.evidence[source_name])
        if embedded_proofs:
            return {
                "target": dst,
                "reasons": ["protected_name_missing_in_target"],
                "evidence": embedded_proofs,
            }
        if src in self.candidates and expected is None:
            return {
                "target": dst,
                "reasons": ["unconfirmed_proper_name"],
                "evidence": self.candidates[src],
            }
        if len(src) >= 2 and _is_japanese_text(src):
            prefix = src.split("の", 1)[0]
            for candidate, proofs in self.candidates.items():
                possible_variant = len(candidate) >= 2 and (
                    _edit_distance_at_most_one(src, candidate)
                    or (
                        len(prefix) >= 2
                        and _edit_distance_at_most_one(prefix, candidate)
                    )
                )
                if possible_variant:
                    known_target = self.confirmed.get(candidate)
                    if known_target is not None and known_target in dst:
                        continue
                    return {
                        "target": dst,
                        "reasons": ["possible_ocr_name_variant"],
                        "evidence": [
                            {"source": candidate, **proof} for proof in proofs
                        ],
                    }
            if (
                "の" in src
                and re.fullmatch(r"[ぁ-んァ-ヺー]{2,}", prefix)
                and expected is None
                and prefix not in self.confirmed
            ):
                return {
                    "target": dst,
                    "reasons": ["name_context_needed"],
                    "evidence": [],
                }
        if expected is None and src != dst:
            # A disagreement is a reason to inspect, never a dictionary rewrite.
            # A lexical polarity check catches even two agreeing wrong readings.
            source_negative = bool(
                re.search(
                    r"(?:ない|なく|ません|禁止|不可|無し|なし|無効|しないで|せず|禁止中|するな|しません|^非|^未|^不)",
                    src,
                )
            )
            target_negative = bool(
                re.search(
                    r"^(?:别|不要|莫|勿|不|禁止|无|未|没有|切勿|请勿|请别|禁用)|(?:不可|无效)$",
                    dst,
                )
            )
            reasons = []
            if source_negative != target_negative:
                reasons.append("negation_changed")
            if alternate is not None and dst != alternate:
                reasons.append("translation_conflict")
            if reasons:
                return {"target": dst, "reasons": reasons, "evidence": []}
        return {"target": dst, "reasons": [], "evidence": self.evidence.get(src, [])}
