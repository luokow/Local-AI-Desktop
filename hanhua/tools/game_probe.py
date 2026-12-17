"""Read-only evidence collection for an unknown game directory.

This module never launches a game, imports game code, extracts archives, or
writes inside the selected directory.  It is deliberately conservative: a
candidate engine is a clue for a later workflow, not permission to translate.
"""
from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path
from typing import Any, Iterable


_PRIVATE_DIRS = {"save", "saves", "savedata", "userdata", "user_data", "config", "logs", "log", "crash"}
_TEXT_SUFFIXES = {".json", ".txt", ".csv", ".ks", ".rpy", ".rpyc", ".js", ".ts", ".ini"}
_JA = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")
_RPG_CORE = {"actors.json", "mapinfos.json", "skills.json", "items.json", "weapons.json", "armors.json"}


def _relative(root: Path, value: Path) -> str:
    return value.relative_to(root).as_posix()


def _allowed_parts(path: Path) -> bool:
    return not any(part.casefold() in _PRIVATE_DIRS for part in path.parts)


def _is_reparse(path: Path) -> bool:
    """Do not follow junctions, symlinks, or other reparse points while probing."""
    try:
        attrs = os.lstat(path).st_file_attributes
    except (AttributeError, OSError):
        return path.is_symlink()
    return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _walk(root: Path, limit: int) -> tuple[list[Path], int]:
    files: list[Path] = []
    skipped = 0
    for current, dirs, names in os.walk(root, topdown=True, followlinks=False):
        base = Path(current)
        kept: list[str] = []
        for name in dirs:
            child = base / name
            relative = child.relative_to(root)
            if not _allowed_parts(relative) or _is_reparse(child):
                skipped += 1
            else:
                kept.append(name)
        dirs[:] = kept
        for name in names:
            item = base / name
            relative = item.relative_to(root)
            if not _allowed_parts(relative) or _is_reparse(item):
                skipped += 1
                continue
            try:
                is_file = item.is_file()
            except OSError:
                skipped += 1
                continue
            if is_file:
                files.append(item)
                if len(files) >= limit:
                    return files, skipped
    return files, skipped


def _has(files: Iterable[Path], predicate) -> bool:
    return any(predicate(path) for path in files)


def detect_engine(root: Path, files: Iterable[Path]) -> tuple[str, list[str], list[str]]:
    """Return one strongest candidate plus observable evidence and prerequisites."""
    files = tuple(files)
    names = {_relative(root, path).casefold() for path in files}
    by_name = {path.name.casefold() for path in files}
    has_file = lambda name: name.casefold() in by_name
    for prefix in ("data", "www/data"):
        system = f"{prefix}/system.json"
        core = any(f"{prefix}/{name}" in names for name in _RPG_CORE)
        if system in names and core:
            return "rpgmaker-mv-mz", [f"{prefix}/System.json", f"{prefix}/ 下至少一个核心数据库"], ["确认游戏未运行，再用中文副本流程"]
    if has_file("game.rpgproject") or has_file("game.rvproj2") or has_file("game.rgss3a"):
        return "rpgmaker-legacy", ["RPG Maker 工程或归档"], ["需先确认版本、加密状态和写回支持"]
    if has_file("unityplayer.dll") or has_file("gameassembly.dll") or _has(files, lambda p: p.relative_to(root).parts[0].casefold().endswith("_data") and len(p.relative_to(root).parts)>1 and p.name.casefold() in ("globalgamemanagers","resources.assets","boot.config")):
        return "unity", ["UnityPlayer.dll、GameAssembly.dll 或 *_Data"], ["需用 Unity 专用准备流程，运行时文本和贴图另验"]
    if has_file("project.godot") or _has(files, lambda p: p.suffix.casefold() == ".pck"):
        return "godot", ["project.godot 或 PCK 数据包"], ["确认包版本和可写回资源"]
    if any(path.startswith("game/") and path.endswith((".rpy",".rpyc",".rpa")) for path in names):
        return "renpy", ["game/ 下的 Ren’Py 脚本或归档"], ["编译或加密脚本需要先确认可提取性"]
    if has_file("data.wolf") or has_file("basicdata.wolf"):
        return "wolf-rpg", ["WOLF Data.wolf 或 BasicData.wolf"], ["先确认当前实际加载的译表或数据格式"]
    if _has(files, lambda p: p.name.casefold() == "app.asar") and _has(files, lambda p: "resources" in {part.casefold() for part in p.parts}):
        return "electron", ["resources/app.asar"], ["先只读检查 ASAR 结构和完整性约束"]
    if _has(files, lambda p: p.suffix.casefold() == ".ks"):
        return "tyrano-or-kirikiri", [".ks 场景脚本"], ["确认脚本方言和资源包完整性"]
    return "unknown", [], ["仅根据可见文件无法确认引擎，不执行写入或翻译"]


def _scalar_samples(value: Any, pointer: str = "") -> Iterable[tuple[str, str]]:
    if isinstance(value, str) and _JA.search(value):
        yield pointer or "/", value
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _scalar_samples(child, f"{pointer}/{index}")
    elif isinstance(value, dict):
        for key, child in value.items():
            if isinstance(key, str):
                yield from _scalar_samples(child, f"{pointer}/{key}")


def samples(root: Path, files: Iterable[Path], maximum: int = 12, *, byte_limit: int = 2 * 1024 * 1024) -> tuple[list[dict[str, str]], int]:
    """Return bounded Japanese samples with source paths, never contents from private folders."""
    result: list[dict[str, str]] = []
    read_bytes = 0
    for file in files:
        if len(result) >= maximum or file.suffix.casefold() not in _TEXT_SUFFIXES:
            continue
        try:
            size = file.stat().st_size
            if size > 512 * 1024 or read_bytes + size > byte_limit:
                continue
            raw = file.read_text(encoding="utf-8-sig")
            read_bytes += size
        except (OSError, UnicodeError):
            continue
        if file.suffix.casefold() == ".json":
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                data = None
            if data is not None:
                for pointer, text in _scalar_samples(data):
                    result.append({"file": _relative(root, file), "location": pointer, "text": text[:160]})
                    if len(result) >= maximum:
                        break
                continue
        for number, line in enumerate(raw.splitlines(), 1):
            if _JA.search(line):
                result.append({"file": _relative(root, file), "location": f"line:{number}", "text": line.strip()[:160]})
                break
    return result, read_bytes


def probe(root: str | Path, *, file_limit: int = 4000, sample_limit: int = 12,
          sample_byte_limit: int = 2 * 1024 * 1024) -> dict[str, Any]:
    """Inspect a directory without changing it and return JSON-safe evidence."""
    if isinstance(root, str) and not root.strip():
        raise ValueError("请选择一个存在的游戏目录。")
    if file_limit < 1 or sample_limit < 0 or sample_byte_limit < 0:
        raise ValueError("扫描限制必须为非负值，文件上限至少为 1。")
    selected = Path(root).resolve()
    if not selected.is_dir():
        raise ValueError("请选择一个存在的游戏目录。")
    files, skipped = _walk(selected, file_limit)
    engine, evidence, prerequisites = detect_engine(selected, files)
    extracted, read_bytes = samples(selected, files, sample_limit, byte_limit=sample_byte_limit)
    return {
        "mode": "read_only_probe",
        "root": str(selected),
        "engine": engine,
        "evidence": evidence,
        "prerequisites": prerequisites,
        "files_seen": len(files),
        "scan_limited": len(files) >= file_limit,
        "private_paths_skipped": skipped,
        "samples": extracted,
        "sample_bytes_read": read_bytes,
        "sample_byte_limit": sample_byte_limit,
        "writes": [],
        "launches_game": False,
    }
