"""Read-only comparison of approved RPG Maker texture decisions across versions."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from game_texture_files import linked
from game_texture_local import safe_relative_path
import rm_version_bridge


def _read(path: Path):
    if path.is_symlink() or linked(path):
        raise ValueError("贴图决定记录指向目录外。")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _source(work: Path) -> Path:
    record = work / "source.txt"
    if not record.is_file() or record.is_symlink() or linked(record):
        raise ValueError("旧任务缺少可信的游戏来源记录。")
    recorded = Path(record.read_text(encoding="utf-8-sig").strip())
    if not recorded.is_absolute() or recorded.is_symlink() or linked(recorded):
        raise ValueError("游戏来源包含链接，未比较贴图决定。")
    source = recorded.resolve(strict=True)
    if source.is_symlink() or linked(source):
        raise ValueError("游戏来源包含链接，未比较贴图决定。")
    return source


def _book(work: Path, source: Path, dest: Path | None = None) -> dict:
    book = work / "ui-decisions" / "decisions.json"
    if not book.is_file():
        return {"choices": {}}
    value = _read(book)
    if not isinstance(value, dict) or value.get("source") != str(source):
        raise ValueError("贴图决定不属于所选游戏。")
    if dest is not None and value.get("dest") != str(dest):
        raise ValueError("当前贴图决定不属于中文副本。")
    choices = value.get("choices")
    if not isinstance(choices, dict):
        raise ValueError("贴图决定格式错误。")
    return value


def _asset(root: Path, name: str) -> Path:
    rel = safe_relative_path(name)
    if rel.as_posix() != name or not rel.parts or rel.suffix.lower() not in (".png", ".png_", ".rpgmvp"):
        raise ValueError("贴图相对路径无效。")
    candidate = root / rel
    cursor = root
    if cursor.is_symlink() or linked(cursor):
        raise ValueError("贴图目录包含链接。")
    for part in rel.parts:
        cursor /= part
        if cursor.is_symlink() or linked(cursor):
            raise ValueError("贴图目录包含链接。")
    path = candidate.resolve(strict=True)
    if not path.is_relative_to(root.resolve()) or path.is_symlink() or linked(path):
        raise ValueError("贴图不属于当前游戏。")
    return path


def compare(old_work: Path, current_work: Path, current_copy: Path) -> dict[str, list[str]]:
    """Classify old decisions. It never copies a decision or writes an image."""
    roots = (Path(old_work), Path(current_work), Path(current_copy))
    if any(root.is_symlink() or linked(root) for root in roots):
        raise ValueError("工作目录或中文副本包含链接，未比较贴图决定。")
    old_work, current_work, current_copy = (root.resolve(strict=True) for root in roots)
    if current_work.parent.name=="work" and (current_copy/"来源.txt").is_file():
        # UI review names are relative to img, not the game root. The legacy
        # catalogue below only classifies loose, root-relative manifests.
        from rm_texture_transfer import assess
        return assess(old_work,current_work,current_copy)["groups"]
    old_source, current_source = _source(old_work), _source(current_work)
    result = {key: [] for key in ("reuse", "changed", "copy_changed", "existing", "invalid", "different_project")}
    if not rm_version_bridge.same_project(rm_version_bridge.project_identity(old_source), rm_version_bridge.project_identity(current_source)):
        result["different_project"] = ["全部旧贴图决定"]
        return result
    old_choices = _book(old_work, old_source).get("choices", {})
    current_choices = _book(current_work, current_source, current_copy).get("choices", {})
    for name, decision in sorted(old_choices.items()):
        if not isinstance(name, str) or not isinstance(decision, dict) or decision.get("status") not in ("applied", "kept"):
            result["invalid"].append(str(name))
            continue
        try:
            old_asset = _asset(old_source, name)
            new_asset = _asset(current_source, name)
            copy_asset = _asset(current_copy, name)
        except (OSError, ValueError):
            result["changed"].append(name)
            continue
        raw_old, raw_new, raw_copy = _sha(old_asset), _sha(new_asset), _sha(copy_asset)
        # `sha256` names the decoded image in normal review records while
        # `source_raw` protects the exact on-disk source bytes.  The latter is
        # the cross-version gate, so encrypted games remain eligible.
        if raw_old != decision.get("source_raw") or not isinstance(decision.get("sha256"), str) or len(decision["sha256"]) != 64:
            result["invalid"].append(name)
        elif raw_new != raw_old:
            result["changed"].append(name)
        elif raw_copy != raw_new:
            result["copy_changed"].append(name)
        elif name in current_choices:
            result["existing"].append(name)
        else:
            result["reuse"].append(name)
    return result
