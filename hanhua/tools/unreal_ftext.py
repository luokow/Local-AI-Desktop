"""Conservative UE4 FText Base-history extraction for unsigned Pak games.

This is deliberately not a general cooked-asset parser.  It recognizes only
the on-disk ``FTextHistory::Base`` form observed in UE4 UMG/Blueprint exports,
then emits a standard legacy LocRes overlay.  Anything else stays unsupported.
"""
from __future__ import annotations

import concurrent.futures
import re
import struct
import tempfile
import zlib
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

import unreal_text


_GUID = re.compile(rb"\x21\x00\x00\x00([A-F0-9]{32})\x00")
_ASCII = re.compile(rb"[\x20-\x7e]+\x00\Z")
_FOLDERS = ("blueprints", "ui", "widgets", "dialog", "dialogue", "narrative", "story", "levels", "maps")


def _string(raw: bytes, pos: int, end: int) -> tuple[str, int]:
    if pos + 4 > end:
        raise ValueError("FText 字符串长度被截断。")
    size = struct.unpack_from("<i", raw, pos)[0]
    if size == 0:
        return "", pos + 4
    width = 1 if size > 0 else 2
    length = abs(size) * width
    stop = pos + 4 + length
    if abs(size) > 8192 or stop > end:
        raise ValueError("FText 字符串长度超出资源范围。")
    data = raw[pos + 4:stop]
    if data[-width:] != bytes(width):
        raise ValueError("FText 字符串缺少终止符。")
    return data[:-width].decode("ascii" if width == 1 else "utf-16-le"), stop


def _items(raw: bytes, entry: str) -> list[tuple[str, str, str, str]]:
    """Extract strict Base histories: flags, byte history type, namespace, GUID, source."""
    values: list[tuple[str, str, str, str]] = []
    for found in _GUID.finditer(raw):
        key_start, after_key = found.start(), found.end()
        try:
            source, _ = _string(raw, after_key, len(raw))
        except (UnicodeDecodeError, ValueError):
            continue
        if not unreal_text._eligible(source):
            continue
        # The exact preceding prefix is uint32 flags, uint8 history (Base=0), FString namespace.
        # Scan only the bounded preceding FString field; accepting arbitrary binary is unsafe.
        lower = max(0, key_start - 260)
        for ns_start in range(lower, key_start):
            if ns_start < 5 or raw[ns_start - 1] != 0:
                continue
            flags = struct.unpack_from("<I", raw, ns_start - 5)[0]
            if flags not in (0, 8):
                continue
            try:
                namespace, stop = _string(raw, ns_start, key_start)
            except (UnicodeDecodeError, ValueError):
                continue
            if stop != key_start or (namespace and not _ASCII.fullmatch(raw[ns_start + 4:key_start])):
                continue
            values.append((namespace, found.group(1).decode("ascii"), source, entry))
            break
    return values


def _authored(entry: str, project: str) -> bool:
    parts = [part.casefold() for part in PurePosixPath(entry).parts]
    if len(parts) < 3 or parts[0] != project.casefold() or parts[1] != "content":
        return False
    return entry.casefold().endswith(".uexp") and any(part in _FOLDERS for part in parts[2:])


def _project_name(pak: Path, entries: list[str]) -> str:
    # Pak's on-disk location is authoritative.  Never infer project from the
    # first listed Content entry: Engine is usually listed first.
    if pak.parent.name.casefold() != "paks" or pak.parent.parent.name.casefold() != "content":
        raise ValueError("Pak 所在目录不符合 <project>/Content/Paks 结构。")
    project = pak.parent.parent.parent.name
    required = {"Engine/Config/BaseGame.ini", f"{project}/Config/DefaultGame.ini"}
    folded = {entry.casefold() for entry in entries}
    if not all(item.casefold() in folded for item in required):
        raise ValueError("Pak 缺少可核实的引擎或项目本地化配置。")
    return project


def _configured(base_game: str, default_game: str) -> bool:
    """Merge only localization-relevant UE INI sections, conservatively."""
    sections = {
        "internationalization", "internationalizationsettings",
        "/script/unrealed.projectpackagingsettings",
    }
    paths: list[str] = []
    cultures: list[str] = []
    default_culture = ""
    current = ""
    assignment = re.compile(r"^([+\-!]?)\s*(LocalizationPaths|CulturesToStage|DefaultCulture)\s*=\s*(.*?)\s*$", re.IGNORECASE)
    for document in (base_game, default_game):
        for line in document.splitlines():
            stripped = line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                current = stripped[1:-1].casefold()
                continue
            if current not in sections or not stripped or stripped.startswith((";", "#")):
                continue
            matched = assignment.match(stripped)
            if not matched:
                continue
            operation, field, value = matched.groups()
            field = field.casefold()
            value = value.strip().casefold()
            if field == "localizationpaths":
                values = paths
            elif field == "culturestostage":
                values = cultures
            else:
                # A scalar cannot be appended/removed meaningfully; any such
                # syntax is not a configuration we claim to understand.
                if operation:
                    return False
                default_culture = value
                continue
            if operation == "!":
                values.clear()
            elif operation == "+":
                if value and value not in values:
                    values.append(value)
            elif operation == "-":
                if value in values:
                    values.remove(value)
            elif not operation:
                values[:] = [value] if value else []
            else:
                return False
    required_path = "%gamedir%content/localization/game"
    return required_path in paths and ("en" in cultures or default_culture == "en")


def _records(root: Path) -> tuple[Path, str, str, str, list[tuple[str, str, str, str]]]:
    # Local import prevents the Pak adapter from importing us unless it needs fallback.
    import unreal_pak

    paks = unreal_pak._paks(root)
    if len(paks) != 1:
        raise ValueError("FText 回退仅支持单一、可确认加载顺序的 Pak。")
    pak = paks[0]
    folder = pak.parent
    if any(folder.glob("*.utoc")) or any(folder.glob("*.ucas")):
        raise ValueError("检测到 IoStore；FText Pak 回退不处理该格式。")
    mount, version = unreal_pak._pack_info(root, pak)
    # This narrow envelope is intentional: Marie's Room is a UE4.16 legacy V4 Pak.
    if mount != "../../../" or version != "V4":
        raise ValueError("FText 回退仅支持已验证的 UE4 V4、默认挂载 Pak。")
    entries = [unreal_pak._safe_entry(line.strip()) for line in unreal_pak._run(root, "list", str(pak)).decode("utf-8", "replace").splitlines()]
    project = _project_name(pak, entries)
    base_game = unreal_pak._run(root, "get", str(pak), "Engine/Config/BaseGame.ini").decode("utf-8", "replace")
    default_game = unreal_pak._run(root, "get", str(pak), f"{project}/Config/DefaultGame.ini").decode("utf-8", "replace")
    if not _configured(base_game, default_game):
        raise ValueError("Pak 未明确启用英语 Game LocalizationPaths，拒绝生成 FText 覆盖。")
    targets = [entry for entry in entries if _authored(entry, project)]

    def read(entry: str):
        return _items(unreal_pak._run(root, "get", str(pak), entry), entry)

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        rows = [row for part in pool.map(read, targets) for row in part]
    identities: dict[tuple[str, str], str] = {}
    for namespace, key, source, _ in rows:
        identity = (namespace, key)
        if identity in identities and identities[identity] != source:
            raise ValueError("FText 中同一命名空间和键对应了不同原文。")
        identities[identity] = source
    if not rows:
        raise ValueError("Pak 内未找到可核实的 UE4 Base FText。")
    return pak, mount, version, project, rows


def _crc32(source: str) -> int:
    """UE FCrc::StrCrc32: each UTF-16 code unit is widened to a uint32."""
    units = source.encode("utf-16-le", "surrogatepass")
    expanded = b"".join(struct.pack("<I", int.from_bytes(units[index:index + 2], "little"))
                        for index in range(0, len(units), 2))
    return zlib.crc32(expanded)


def _encode(value: str) -> bytes:
    if not value:
        return struct.pack("<i", 0)
    if value.isascii():
        data = value.encode("ascii") + b"\0"
        return struct.pack("<i", len(data)) + data
    data = value.encode("utf-16-le", "surrogatepass") + b"\0\0"
    return struct.pack("<i", -(len(data) // 2)) + data


def _legacy(rows: list[tuple[str, str, str, str]], mapping: dict[str, str]) -> bytes:
    grouped: dict[str, dict[str, tuple[str, str]]] = defaultdict(dict)
    for namespace, key, source, _ in rows:
        target = mapping.get(source)
        if not target:
            continue
        prior = grouped[namespace].get(key)
        candidate = (source, target)
        if prior and prior != candidate:
            raise ValueError("同一 FText 键的译文不一致。")
        grouped[namespace][key] = candidate
    raw = bytearray(struct.pack("<i", len(grouped)))
    for namespace, entries in grouped.items():
        raw.extend(_encode(namespace))
        raw.extend(struct.pack("<i", len(entries)))
        for key, (source, target) in entries.items():
            raw.extend(_encode(key))
            raw.extend(struct.pack("<I", _crc32(source)))
            raw.extend(_encode(target))
    return bytes(raw)


def visible_sources(root: Path) -> list[str]:
    _, _, _, _, rows = _records(root)
    return list(dict.fromkeys(source for _, _, source, _ in rows))


def inspect(root: Path) -> dict:
    try:
        values = visible_sources(root)
        return {"outcome": "ready", "source_count": len(values), "locale": "en",
                "message": f"从 Unreal Pak 的 UE4 Base FText 中读取到 {len(values)} 条可写回原文。"}
    except (OSError, ValueError, UnicodeError) as exc:
        return {"outcome": "unsupported", "source_count": 0, "message": str(exc)}


def write_translation(root: Path, mapping: dict[str, str]) -> int:
    import unreal_pak

    pak, mount, version, game, rows = _records(root)
    sources = set(source for _, _, source, _ in rows)
    if not mapping or set(mapping) - sources:
        raise ValueError("译表为空或含有未识别的 FText 原文。")
    for source, target in mapping.items():
        if (not isinstance(target, str) or not target.strip() or target == source or "\0" in target
                or Counter(unreal_text.PLACEHOLDER.findall(source)) != Counter(unreal_text.PLACEHOLDER.findall(target))):
            raise ValueError("译文未变化、为空、含空字符或改变了占位符。")
    payload = _legacy(rows, mapping)
    with tempfile.TemporaryDirectory(prefix="local-ai-ftext-") as temporary:
        staging = Path(temporary) / "overlay"
        locres = staging / game / "Content/Localization/Game/en/Game.locres"
        locres.parent.mkdir(parents=True)
        locres.write_bytes(payload)
        if unreal_text.Table.read(locres).version != 0:
            raise ValueError("生成的 FText LocRes 无法读回。")
        target = pak.parent / "local-ai-hanhua_999_P.pak"
        if target.exists():
            raise ValueError("汉化副本已包含同名 Pak，请选择新的输出目录。")
        unreal_pak._run(root, "pack", "--mount-point", mount, "--version", version, str(staging), str(target))
        written = unreal_pak._run(root, "get", str(target), f"{game}/Content/Localization/Game/en/Game.locres")
        if written != payload or unreal_text.Table.read(locres).raw != written:
            raise ValueError("FText 覆盖 Pak 读回不一致。")
    return len(mapping)
