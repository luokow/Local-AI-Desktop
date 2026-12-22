"""RPG Maker actor-name controls: context and safe retry eligibility."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


_ACTOR_CONTROL = re.compile(r"\\[Nn]\[(\d+)\]")
_PRONOUN_NAME = re.compile(r"(?:[你我他她它祂咱俺妳您](?:们|們)?|吾)")
_HONORIFIC_AFTER_CONTROL = re.compile(r"\\[Nn]\[\d+\](?:君(?!子|主|王)|ちゃん|さん|様|くん)")
_MISSING_VOCATIVE_SEPARATOR = re.compile(r"\\[Nn]\[\d+\][你我他她它祂](?![也们們])")


def _actor_names(data_dir: Path) -> dict[int, str]:
    path = Path(data_dir) / "Actors.json"
    if not path.is_file():
        return {}
    try:
        values = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, json.JSONDecodeError):
        return {}
    result: dict[int, str] = {}
    for item in values if isinstance(values, list) else []:
        if not isinstance(item, dict):
            continue
        actor_id, name = item.get("id"), item.get("name")
        if isinstance(actor_id, int) and isinstance(name, str) and name.strip():
            result[actor_id] = name
    return result


def _is_actor_name(rows: list[dict[str, Any]] | Any) -> bool:
    return bool(rows) and all(
        isinstance(row, dict) and row.get("file") == "Actors.json"
        and row.get("kind") == "db" and row.get("field") == "name"
        for row in rows
    )


def enrich_contexts(
    data_dir: Path,
    locations: Mapping[str, list[dict[str, Any]]],
    contexts: dict[str, dict[str, Any]],
) -> None:
    """Add source-derived actor metadata; never infer a runtime value.

    ``\\N[id]`` expands only at runtime.  The model still receives the literal
    control code, while the advisory context tells it that it is a proper name,
    not a second-person pronoun or removable formatting.
    """
    names = _actor_names(data_dir)
    for source, rows in locations.items():
        context = contexts.get(source)
        if not isinstance(context, dict):
            continue
        if _is_actor_name(rows):
            context["actor_name"] = True
        runtime = []
        seen: set[int] = set()
        for match in _ACTOR_CONTROL.finditer(source):
            actor_id = int(match.group(1))
            if actor_id in seen or actor_id not in names:
                continue
            seen.add(actor_id)
            runtime.append({"control": match.group(0), "source_name": names[actor_id]})
        if runtime:
            context["runtime_actor_names"] = runtime


def reopen_ambiguous_actor_names(
    items: dict[str, str],
    locations: Mapping[str, list[dict[str, Any]]],
    *,
    protected: set[str] | None = None,
) -> set[str]:
    """Retry only automated actor names that became a bare Chinese pronoun."""
    protected = protected or set()
    reopened: set[str] = set()
    for source, rows in locations.items():
        value = items.get(source)
        if (source not in protected and _is_actor_name(rows) and isinstance(value, str)
                and _PRONOUN_NAME.fullmatch(value.strip())):
            items[source] = ""
            reopened.add(source)
    return reopened


def pronoun_name(translation: str) -> bool:
    return bool(_PRONOUN_NAME.fullmatch(str(translation or "").strip()))


def runtime_actor_text_problem(source: str, translation: str) -> bool:
    if not _ACTOR_CONTROL.search(str(source or "")):
        return False
    value = str(translation or "")
    return bool(_HONORIFIC_AFTER_CONTROL.search(value)
                or _MISSING_VOCATIVE_SEPARATOR.search(value))


def repair_runtime_actor_text(source: str, translation: str) -> str | None:
    """Return a mechanical runtime-name repair, or None when meaning is unsure.

    An RPG actor control has no fixed displayed name.  We may remove an
    immediately adjacent Japanese honorific when that same honorific is in the
    source, or restore the separator that the source explicitly supplied before
    a Chinese pronoun.  Other awkward joins require a model retry or review.
    """
    source, value = str(source or ""), str(translation or "")
    source_controls = list(_ACTOR_CONTROL.finditer(source))
    target_controls = list(_ACTOR_CONTROL.finditer(value))
    if [m[1] for m in source_controls] != [m[1] for m in target_controls]:
        return None
    # Work backwards so each offset still points at its original occurrence.
    repaired = value
    for src, dst in reversed(list(zip(source_controls, target_controls))):
        left = source[src.end():]
        right = repaired[dst.end():]
        title = re.match(r"(?:くん|ちゃん|さん|様|君(?![\u3400-\u9fff]))", left)
        if title:
            suffix = r"(?:くん|君(?!子|主|王))" if title[0] in ("くん", "君") else title[0]
            right = re.sub("^" + suffix, "", right, count=1)
        elif re.match(r"\s*[、，,]", left) and re.match(r"[你我他她它祂]", right):
            right = "，" + right
        else:
            # An explicit subject/object or a short, subjectless quote can
            # duplicate the name as a pronoun. Never infer an actor's gender.
            clause = re.split(r"[、。！？!?\n\\]", left, maxsplit=1)[0]
            if not re.search(r"彼|私|僕|俺|あなた|あんた|お前|きみ|君|貴方|あの人", clause):
                if (re.match(r"^が[ぁ-ん一-鿿]", clause) or re.match(r"^を[ぁ-ん一-鿿]", clause)
                        and re.match(r"^你[啦呢哦呀啊吧了。！？!?…」]", right)):
                    right = re.sub(r"^你(?![们們也的])", "", right)
                elif re.fullmatch(r"(?![はがをにへと])[ぁ-ん]{2,14}って", clause):
                    right = re.sub(r"^[他她](?=说)", "", right)
        repaired = repaired[:dst.end()] + right
    return repaired if repaired != value else None


def review_cached_actor_texts(
    items: dict[str, str],
    *,
    protected: set[str] | None = None,
) -> set[str]:
    """Repair evidence-backed joins, leaving uncertain saved text for review."""
    protected = protected or set()
    flagged = set()
    for source, value in items.items():
        if source in protected or not isinstance(value, str) or not _ACTOR_CONTROL.search(source):
            continue
        repaired = repair_runtime_actor_text(source, value)
        if repaired is not None:
            items[source] = value = repaired
        if runtime_actor_text_problem(source, value):
            flagged.add(source)
    return flagged
