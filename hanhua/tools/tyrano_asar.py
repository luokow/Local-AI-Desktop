"""Read TyranoScript scenarios in an Electron archive without executing or unpacking the game."""
from __future__ import annotations

import tempfile
from pathlib import Path

import hinano_asar_inspect as asar
import tyrano_text


def _directory(header: dict, parts: tuple[str, ...]) -> dict:
    node = header
    for part in parts:
        node = node.get("files", {}).get(part, {})
    return node.get("files", {})


def _prefix(header: dict) -> tuple[str, ...] | None:
    for prefix in ((), ("app",), ("www",)):
        if ("tyrano.js" in _directory(header, (*prefix, "tyrano"))
                and "index.html" in _directory(header, prefix)
                and _directory(header, (*prefix, "data", "scenario"))):
            return prefix
    return None


def recognizes(archive: Path) -> bool:
    header, _ = asar._header(archive)
    return _prefix(header) is not None


def _entries(files: dict, prefix: tuple[str, ...]):
    for name, entry in files.items():
        parts = (*prefix, name)
        if "files" in entry:
            yield from _entries(entry["files"], parts)
        else:
            yield parts, entry


def _scenarios(root: Path):
    archive = root / "resources/app.asar"
    header, offset = asar._header(archive)
    prefix = _prefix(header)
    if prefix is None:
        raise ValueError("包内未找到 TyranoScript 引擎及场景。")
    # Newer signed distributions can bind the ASAR header into the executable.
    # This writer handles the older archive format which predates ASAR integrity.
    if any("integrity" in entry for _, entry in _entries(header["files"], ())):
        raise ValueError("已识别打包的 TyranoScript；此版本的资源校验格式尚未适配写回。")
    folder = (*prefix, "data", "scenario")
    for parts, _ in _entries(_directory(header, folder), folder):
        if parts[-1].lower().endswith(".ks"):
            yield parts, asar._read(archive, header, offset, parts, legacy=True)


def visible_sources(root: Path) -> list[str]:
    return list(dict.fromkeys(value for _, raw in _scenarios(root) for value in tyrano_text.scenario_sources(raw)))


def inspect(root: Path) -> dict:
    sources = visible_sources(root)
    return {"outcome": "ready" if sources else "unsupported", "source_count": len(sources),
            "message": f"从 Electron 包内的 TyranoScript 场景提取到 {len(sources)} 条可写回对白和选项。"}


def write_translation(root: Path, mapping: dict[str, str]) -> int:
    archive = root / "resources/app.asar"
    changed = {}
    written = set()
    for parts, raw in _scenarios(root):
        updated, used = tyrano_text.translated_scenario(raw, mapping)
        if used:
            changed[parts] = updated
            written.update(used)
    if not written or written != mapping.keys():
        raise ValueError("译表为空或含有未识别的场景原文。")
    with tempfile.TemporaryDirectory(dir=archive.parent) as temporary:
        target = Path(temporary) / "app.asar"
        header, offset = asar._header(archive)
        asar.append_entries(archive, target, header, offset, changed, legacy=True)
        target.replace(archive)
    return len(written)
