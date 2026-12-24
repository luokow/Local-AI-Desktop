"""Translate loose, unencrypted Unreal Pak LocRes resources through repak.

Unreal Pak files are deliberately treated as opaque containers.  This adapter
uses repak for its supported versions and creates a small high-priority overlay
Pak in the copied game instead of rebuilding the game's original archive.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from pathlib import PurePosixPath

import unreal_text


def _paks(root: Path) -> list[Path]:
    candidates = [
        *root.glob("Content/Paks/*.pak"),
        *root.glob("*/Content/Paks/*.pak"),
    ]
    paks = {item.resolve() for item in candidates if item.is_file()}
    if any(pak.name.casefold() == "local-ai-hanhua_999_p.pak" for pak in paks):
        raise ValueError("此副本已有 Local AI 中文补丁。要生成新版，请选择原游戏目录。")
    signed = [pak for pak in paks if pak.with_suffix(".sig").is_file()]
    if signed:
        raise ValueError(f"发现带签名的 Unreal Pak，当前不能安全生成覆盖包。{signed[0].name}")
    return sorted(paks)


def _priority(pak: Path) -> int:
    match = re.search(r"_(\d+)_p$", pak.stem, re.IGNORECASE)
    if match:
        return int(match.group(1)) + 2
    return int(pak.stem.lower().endswith("_p"))


def _repak() -> Path:
    names = ("repak.exe", "repak")
    here = Path(__file__).resolve().parent
    for base in (here / "vendor" / "repak", here):
        for name in names:
            candidate = base / name
            if candidate.is_file():
                return candidate
    discovered = shutil.which("repak")
    if discovered:
        return Path(discovered)
    raise ValueError("未找到 Pak 读取器 repak，无法安全检查打包资源。")


def _run(root: Path, *args: str, binary: bool = False) -> bytes:
    done = subprocess.run([str(_repak()), *args], cwd=root, capture_output=True, timeout=120)
    if done.returncode:
        detail = done.stderr.decode("utf-8", "replace").strip() or done.stdout.decode("utf-8", "replace").strip()
        raise ValueError(f"Pak 读取器未能读取该包。{detail}")
    return done.stdout


def _entries(root: Path) -> list[tuple[Path, str]]:
    candidates: dict[str, list[tuple[Path, str]]] = {}
    for pak in _paks(root):
        for line in _run(root, "list", str(pak)).decode("utf-8", "replace").splitlines():
            entry = _safe_entry(line.strip())
            parts = PurePosixPath(entry).parts
            folded = tuple(part.casefold() for part in parts)
            if (entry.lower().endswith(".locres") and len(parts) >= 5
                    and folded[-5:-3] == ("content", "localization") and "engine" not in folded):
                candidates.setdefault(entry.casefold(), []).append((pak, entry))
    result = []
    for entry in candidates.values():
        maximum = max(_priority(pak) for pak, _ in entry)
        selected = [(pak, path) for pak, path in entry if _priority(pak) == maximum]
        if len(selected) != 1:
            raise ValueError("多个 Pak 含有同一路径的本地化资源，且加载优先级无法确认。")
        result.append(selected[0])
    return result


def _safe_entry(value: str) -> str:
    entry = value.replace("\\", "/").strip()
    pure = PurePosixPath(entry)
    if (not entry or pure.is_absolute() or ":" in entry or any(part in ("", ".", "..") for part in pure.parts)):
        raise ValueError("Pak 含不安全的资源路径，未提取或写入。")
    return pure.as_posix()


def _pack_info(root: Path, pak: Path) -> tuple[str, str]:
    report = _run(root, "info", str(pak)).decode("utf-8", "replace")
    values = dict(
        line.split(":", 1) for line in report.splitlines()
        if ":" in line and line.split(":", 1)[0] in ("mount point", "version")
    )
    mount = values.get("mount point", "").strip()
    version = values.get("version", "").strip()
    if not mount or not version or not mount.endswith("/") or ".." not in mount:
        raise ValueError("Pak 挂载目录或版本无法确认。")
    return mount, version


def _stage_entry(entry: str, mount: str) -> Path:
    normalized_mount = mount.replace("\\", "/")
    prefix = "../../../"
    if not normalized_mount.startswith(prefix):
        raise ValueError("Pak 挂载目录不符合可验证的游戏资源路径格式。")
    mounted = normalized_mount[len(prefix):]
    clean_entry = _safe_entry(entry)
    if mounted and not clean_entry.casefold().startswith(mounted.casefold()):
        raise ValueError("Pak 列表路径与挂载目录不一致。")
    relative = clean_entry[len(mounted):] if mounted else clean_entry
    return PurePosixPath(_safe_entry(relative))


def _locres(root: Path, folder: Path) -> list[tuple[Path, str, Path]]:
    files = []
    for number, (pak, entry) in enumerate(_entries(root)):
        output = folder / f"{number}.locres"
        output.write_bytes(_run(root, "get", str(pak), entry))
        try:
            unreal_text.Table.read(output)
        except (ValueError, OSError):
            continue
        files.append((pak, entry, output))
    return files


def _source(files: list[tuple[Path, str, Path]]) -> tuple[str, list[tuple[Path, str, Path]], list[tuple[Path, str, Path]]]:
    grouped: dict[str, list[tuple[Path, str, Path]]] = {}
    for item in files:
        locale = Path(item[1]).parent.name.replace("_", "-").lower()
        grouped.setdefault(locale, []).append(item)
    slot = next((name for name in ("ja", "ja-jp", "en", "en-us", "en-gb") if name in grouped), "")
    chinese = [item for name, entries in grouped.items() if name in ("zh", "zh-cn", "zh-hans", "zh-hans-cn", "zh-sg") for item in entries]
    return slot, grouped.get(slot, []), chinese


def _read(root: Path) -> tuple[str, list[tuple[Path, str, Path]], list[tuple[Path, str, Path]], tempfile.TemporaryDirectory]:
    temporary = tempfile.TemporaryDirectory(prefix="local-ai-pak-")
    try:
        files = _locres(root, Path(temporary.name))
        slot, source, chinese = _source(files)
        return slot, source, chinese, temporary
    except BaseException:
        temporary.cleanup()
        raise


def _eligible(value: str) -> bool:
    return unreal_text._eligible(value)


def _overlay_layout(root: Path, files: list[tuple[Path, str, Path]]) -> tuple[Path, str, str]:
    paks = {pak for pak, _, _ in files}
    parents = {pak.parent for pak in paks}
    if len(parents) != 1:
        raise ValueError("待翻译资源分属多个 Pak 目录，未能确认补丁位置。")
    target = parents.pop() / "local-ai-hanhua_999_P.pak"
    if any(_priority(pak) >= _priority(target) for pak in paks):
        raise ValueError("源 Pak 的优先级已达到汉化补丁的优先级。")
    details = {_pack_info(root, pak) for pak in paks}
    if len(details) != 1:
        raise ValueError("待翻译 LocRes 来自不同 Pak 挂载目录或版本，无法合并覆盖包。")
    mount, version = details.pop()
    for _, entry, _ in files:
        _stage_entry(entry, mount)
    return target, mount, version


def inspect(root: Path) -> dict:
    try:
        if not _paks(root):
            return {"outcome": "unsupported", "source_count": 0, "message": "未找到 Unreal Pak。"}
        slot, files, chinese, temporary = _read(root)
        with temporary:
            if not files:
                # A narrow legacy-UE4 fallback: authored Base FText identities
                # can be overridden by a generated Game LocRes without editing
                # cooked assets.  The fallback rejects signed, IoStore,
                # non-V4 and ambiguous-Pak inputs itself.
                import unreal_ftext
                return unreal_ftext.inspect(root)
            if _fully_covered(files, chinese):
                return {"outcome": "already_zh", "source_count": 0, "message": "Pak 内已有中文语言槽覆盖识别到的原文键。"}
            if chinese:
                return {"outcome": "unsupported", "source_count": 0,
                        "message": "此 Pak 有简中语言资源，部分键的中文覆盖尚未确认。请先在游戏中选择中文。"}
            _overlay_layout(root, files)
            strings = _strings(files)
            return {"outcome": "ready" if strings else "unsupported", "source_count": len(strings), "locale": slot,
                    "message": f"从 Unreal Pak 的 {slot} LocRes 中读取到 {len(strings)} 条可写回原文。"}
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return {"outcome": "unsupported", "source_count": 0, "message": str(exc)}


def _keys(files: list[tuple[Path, str, Path]], *, player_only: bool = True) -> dict:
    values = {}
    for _, entry, path in files:
        table = unreal_text.Table.read(path)
        for identity, index in table.refs.items():
            value = table.pool[index][0]
            if not player_only or _eligible(value):
                parts = PurePosixPath(entry).parts
                if len(parts) < 4:
                    raise ValueError("Pak 内 LocRes 路径不符合游戏本地化目录结构。")
                key = (*parts[:-2], parts[-1], *identity)
                if key in values and values[key] != value:
                    raise ValueError("Pak 内相同 LocRes 键的内容不一致。")
                values[key] = value
    return values


def _strings(files: list[tuple[Path, str, Path]]) -> list[str]:
    return list(dict.fromkeys(
        value for _, _, path in files
        for value in unreal_text._strings(unreal_text.Table.read(path))
    ))


def _fully_covered(source: list[tuple[Path, str, Path]], chinese: list[tuple[Path, str, Path]]) -> bool:
    if not chinese:
        return False
    original = _keys(source)
    translated = _keys(chinese, player_only=False)
    return bool(original) and all(
        key in translated
        and translated[key] != value
        and unreal_text.HAN.search(translated[key])
        and not unreal_text.KANA.search(translated[key])
        for key, value in original.items()
    )


def visible_sources(root: Path) -> list[str]:
    slot, files, chinese, temporary = _read(root)
    with temporary:
        if not files:
            import unreal_ftext
            return unreal_ftext.visible_sources(root)
        return [] if chinese else _strings(files)


def _augmented_table(table, rows, mapping):
    """Serialize the existing identities and additional native FTexts as a legacy LocRes."""
    import struct
    import unreal_ftext

    values = {(ns, key, crc & 0xffffffff): mapping.get(table.pool[i][0], table.pool[i][0])
              for (ns, key, crc), i in table.refs.items()}
    for ns, key, source, _ in rows:
        if source in mapping:
            identity = (ns, key, unreal_ftext._crc32(source))
            if identity in values and values[identity] != mapping[source]:
                raise ValueError("IoStore 原文与现有语言表的文本键冲突。")
            values[identity] = mapping[source]
    grouped = {}
    for (ns, key, crc), value in values.items():
        grouped.setdefault(ns, []).append((key, crc, value))
    payload = bytearray(struct.pack("<i", len(grouped)))
    for ns, group in grouped.items():
        payload.extend(unreal_ftext._encode(ns) + struct.pack("<i", len(group)))
        for key, crc, value in group:
            payload.extend(unreal_ftext._encode(key) + struct.pack("<I", crc) + unreal_ftext._encode(value))
    return bytes(payload), values


def write_translation(root: Path, mapping: dict[str, str], *, extra_entry=None, extra_rows=(), extra_files=None) -> int:
    """Create one high-priority patch Pak in a copied game and read it back."""
    slot, files, chinese, temporary = _read(root)
    with temporary:
        if not files:
            import unreal_ftext
            return unreal_ftext.write_translation(root, mapping)
        extra_sources = {row[2] for row in extra_rows}
        if chinese or not mapping or set(mapping) - set(_strings(files)) - extra_sources:
            raise ValueError("译表为空、含未识别的原文，或该 Pak 已有简中语言槽。")
        for source, target in mapping.items():
            if (not isinstance(target, str) or not target.strip() or target == source or "\0" in target
                    or Counter(unreal_text.PLACEHOLDER.findall(source)) != Counter(unreal_text.PLACEHOLDER.findall(target))):
                raise ValueError("译文未变化、为空或改变了占位符。")
        staging = Path(temporary.name) / "overlay"
        overlay_pak, mount, version = _overlay_layout(root, files)
        written = set()
        paths = []
        for _, entry, file in files:
            table = unreal_text.Table.read(file)
            if entry == extra_entry and extra_sources.intersection(mapping):
                destination = staging / _stage_entry(entry, mount)
                destination.parent.mkdir(parents=True, exist_ok=True)
                payload, expected_values = _augmented_table(table, extra_rows, mapping)
                destination.write_bytes(payload)
                check = unreal_text.Table.read(destination)
                actual = {(ns, key, crc & 0xffffffff): check.pool[i][0] for (ns, key, crc), i in check.refs.items()}
                if actual != expected_values:
                    raise ValueError("合并 IoStore 文本后，语言表的键或译文读回不一致。")
                written.update(extra_sources.intersection(mapping))
                written.update(mapping.keys() & set(unreal_text._strings(table)))
                paths.append((entry, destination))
                continue
            raw = table.raw
            pieces, cursor = [], 0
            referenced = set(table.refs.values())
            expected = []
            for index, (value, start, end) in enumerate(table.pool):
                target = mapping.get(value) if index in referenced else None
                expected.append(target if target is not None else value)
                if target:
                    pieces.extend((raw[cursor:start], unreal_text._encode(target)))
                    cursor = end
                    written.add(value)
            if pieces:
                pieces.append(raw[cursor:])
                destination = staging / _stage_entry(entry, mount)
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(b"".join(pieces))
                changed = unreal_text.Table.read(destination)
                if changed.refs != table.refs or [value for value, _, _ in changed.pool] != expected:
                    raise ValueError("Pak 译文读回失败。")
                paths.append((entry, destination))
        if written != mapping.keys():
            raise ValueError("Pak 内译文写回数量不符。")
        for entry, payload in (extra_files or {}).items():
            destination = staging / _stage_entry(entry, mount)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("xb") as output:
                output.write(payload)
            paths.append((entry, destination))
        if overlay_pak.exists():
            raise ValueError("汉化副本已包含同名 Pak，请选择新的输出目录。")
        _run(root, "pack", "--mount-point", mount, "--version", version, str(staging), str(overlay_pak))
        for entry, file in paths:
            extracted = _run(root, "get", str(overlay_pak), entry)
            if extracted != file.read_bytes():
                raise ValueError("打包后的 LocRes 读回不一致。")
    return len(written)
