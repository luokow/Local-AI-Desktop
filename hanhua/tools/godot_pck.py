"""Localize visible text from supported Godot 3 and Godot 4 PCK archives."""
from __future__ import annotations

import hashlib
import os
import re
import struct
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

import godot_text
import godot_dialogic
import godot_binary_scene
import godot3_dialogic


@dataclass(frozen=True)
class Entry:
    field_offset: int
    start: int
    size: int
    digest: bytes


@dataclass(frozen=True)
class Pack:
    start: int
    version: int
    base: int
    directory: int
    directory_end: int
    entries: dict[str, Entry]


def _embedded_start(path: Path) -> int | None:
    try:
        with path.open("rb") as stream:
            size = os.fstat(stream.fileno()).st_size
            if size < 12:
                return None
            stream.seek(-12, 2)
            packed_size, magic = struct.unpack("<Q4s", _take(stream, 12))
            start = size - packed_size - 12
            if magic != b"GDPC" or start < 0:
                return None
            stream.seek(start)
            return start if _take(stream, 4) == b"GDPC" else None
    except OSError:
        return None


def _archive(root: Path) -> tuple[Path, int, bool]:
    files = list(root.glob("*.pck"))
    embedded = [(path, start) for path in root.glob("*.exe") if (start := _embedded_start(path)) is not None]
    if len(files) == 1 and not embedded:
        return files[0], 0, False
    if files:
        raise ValueError("多个 Godot 资源包的加载顺序尚未核实。")
    if len(embedded) != 1:
        raise ValueError("未找到可确认的 Godot 独立或内嵌 PCK。")
    path, offset = embedded[0]
    with path.open("rb") as stream:
        # A signed Windows executable binds its resources to the publisher's signature.
        stream.seek(60)
        pe_offset, = struct.unpack("<I", _take(stream, 4))
        stream.seek(pe_offset)
        if stream.read(4) == b"PE\0\0":
            stream.seek(pe_offset + 24)
            kind, = struct.unpack("<H", _take(stream, 2))
            if kind not in (0x10B, 0x20B):
                raise ValueError("内嵌游戏的 Windows 程序头格式不支持。")
            stream.seek(pe_offset + 24 + (96 if kind == 0x10B else 112) + 8 * 4)
            if any(struct.unpack("<II", _take(stream, 8))):
                raise ValueError("该游戏的可执行文件带有数字签名，当前不写回内嵌包。")
    return path, offset, True


def _take(stream: BinaryIO, length: int) -> bytes:
    raw = stream.read(length)
    if len(raw) != length:
        raise ValueError("Godot PCK 数据不完整。")
    return raw


def _pe_pck_section(stream: BinaryIO, start: int) -> tuple[int, int] | None:
    """Locate the exporter's size field if this PE section owns the footer PCK."""
    stream.seek(60)
    header, = struct.unpack("<I", _take(stream, 4))
    stream.seek(header)
    if stream.read(4) != b"PE\0\0":
        return None
    coff = _take(stream, 20)
    count = struct.unpack_from("<H", coff, 2)[0]
    sections = header + 24 + struct.unpack_from("<H", coff, 16)[0]
    for index in range(count):
        pos = sections + 40 * index
        stream.seek(pos)
        record = _take(stream, 40)
        if record[:8].rstrip(b"\0") != b"pck":
            continue
        pointer = struct.unpack_from("<I", record, 20)[0]
        if 0 <= start - pointer < 8:
            return pos + 16, pointer
        stream.seek(pointer)
        if b"GDPC" in stream.read(11):
            raise ValueError("Windows 程序的 PCK 段指向另一个游戏资源包。")
    return None


def _index(stream: BinaryIO, start: int = 0) -> Pack:
    size = os.fstat(stream.fileno()).st_size
    if start:
        size -= 12  # The end marker is outside the package.
    stream.seek(start)
    magic, version, major, _, _ = struct.unpack("<4s4I", _take(stream, 20))
    if magic != b"GDPC":
        raise ValueError("Godot PCK 文件头无效。")
    if major == 3 and version == 1:
        # Godot 3's format has no flags or file base: entries store absolute
        # file positions (with the executable's PCK offset added at runtime).
        directory = start + 84
        stream.seek(directory)
        count, = struct.unpack("<I", _take(stream, 4))
        if count > (size - directory - 4) // 36:
            raise ValueError("Godot 3 PCK 的目录项数无效。")
        entries = {}
        for _ in range(count):
            length, = struct.unpack("<I", _take(stream, 4))
            if not 0 < length <= 65536:
                raise ValueError("Godot 3 PCK 内的路径长度无效。")
            name = _take(stream, length).rstrip(b"\0").decode("utf-8").removeprefix("res://")
            if not name or "\0" in name or name in entries:
                raise ValueError("Godot 3 PCK 中存在无效或重复的资源名。")
            field_offset = stream.tell()
            offset, length, digest = struct.unpack("<QQ16s", _take(stream, 32))
            entries[name] = Entry(field_offset, offset, length, digest)
        end = stream.tell()
        for entry in entries.values():
            if entry.size and (entry.start < end or entry.start + entry.size > size):
                raise ValueError("Godot 3 PCK 的资源偏移超出有效范围。")
        if "project.godot" not in entries and "project.binary" not in entries:
            raise ValueError("PCK 未包含可确认的游戏项目。")
        return Pack(start, version, 0, directory, end, entries)
    if major != 4 or version not in (2, 3):
        raise ValueError("需要 Godot 3 的 PCK v1 或 Godot 4 的 PCK v2/v3。")
    flags, base = struct.unpack("<IQ", _take(stream, 12))
    if flags & ~2:
        raise ValueError("此 PCK 使用加密目录、稀疏包或未支持的标志。")
    directory = start + struct.unpack("<Q", _take(stream, 8))[0] if version == 3 else start + 96
    if version == 3 or flags & 2:
        base += start
    if directory < start + (104 if version == 3 else 96) or directory >= size or base > size:
        raise ValueError("Godot PCK 的目录偏移无效。")
    stream.seek(directory)
    count, = struct.unpack("<I", _take(stream, 4))
    if count > (size - directory - 4) // 40:
        raise ValueError("Godot PCK 的目录项数无效。")
    entries = {}
    for _ in range(count):
        length, = struct.unpack("<I", _take(stream, 4))
        if not 0 < length <= 65536:
            raise ValueError("Godot PCK 内的路径长度无效。")
        name = _take(stream, length).rstrip(b"\0").decode("utf-8").removeprefix("res://")
        if not name or "\0" in name or name in entries:
            raise ValueError("Godot PCK 中存在无效或重复的资源名。")
        field_offset = stream.tell()
        offset, length, digest, file_flags = struct.unpack("<QQ16sI", _take(stream, 36))
        if file_flags:
            raise ValueError("此 PCK 含加密、删除或未支持的资源项。")
        entries[name] = Entry(field_offset, base + offset, length, digest)
    end = stream.tell()
    for entry in entries.values():
        lower, upper = (max(start + 104, base), directory) if version == 3 else (max(end, base), size)
        if entry.size and (entry.start < lower or entry.start + entry.size > upper):
            raise ValueError("Godot PCK 的资源偏移超出有效范围。")
    if "project.godot" not in entries and "project.binary" not in entries:
        raise ValueError("PCK 未包含可确认的游戏项目。")
    return Pack(start, version, base, directory, end, entries)


def _payload(stream: BinaryIO, entry: Entry) -> bytes:
    stream.seek(entry.start)
    raw = _take(stream, entry.size)
    if hashlib.md5(raw).digest() != entry.digest:
        raise ValueError("Godot PCK 的资源校验值与内容不符。")
    return raw


def _project_locales(stream: BinaryIO, pack: Pack) -> set[str]:
    """Read the registered translations property in the engine's project settings."""
    if "project.binary" in pack.entries:
        raw = _payload(stream, pack.entries["project.binary"])
        if raw[:4] != b"ECFG" or len(raw) < 8:
            raise ValueError("Godot 的项目设置格式未识别。")
        offset = 8
        entries = int.from_bytes(raw[4:8], "little")
        for _ in range(entries):
            if offset + 4 > len(raw):
                raise ValueError("Godot 项目属性不完整。")
            length = int.from_bytes(raw[offset:offset+4], "little")
            key = raw[offset+4:offset+4+length]
            offset += 4 + length
            length = int.from_bytes(raw[offset:offset+4], "little")
            offset += 4
            if offset + length > len(raw):
                raise ValueError("Godot 项目属性越界。")
            if key == b"internationalization/locale/translations":
                data = raw[offset:offset+length]
                return {m.decode("utf-8") for m in re.findall(rb"res://[^\x00\r\n]+?\.translation(?=\x00)", data)}
            offset += length
        return set()
    raw = _payload(stream, pack.entries["project.godot"]).decode("utf-8-sig")
    setting = re.search(r"(?m)^locale/translations\s*=\s*(.+)$", raw)
    if setting is None:
        locale = re.search(r"(?ms)^\[locale\]\s*$.*?(?=^\[|\Z)", raw)
        setting = re.search(r"(?m)^translations\s*=\s*(.+)$", locale.group(0)) if locale else None
    return set(re.findall(r'"(res://[^"]+\.translation)"', setting[1])) if setting else set()


def _check_language(stream: BinaryIO, pack: Pack) -> None:
    if pack.version == 1 and ".local_ai_hanhua/godot3_cjk_fallback.gd" in pack.entries:
        raise ValueError("此副本已经包含 Local AI 中文补丁，请选择原游戏生成新副本。")
    names = [uri.removeprefix("res://") for uri in _project_locales(stream, pack)]
    if any(name in pack.entries and re.search(r"\.(?:zh|cn|zh[-_](?:cn|hans|sg))\.translation$", name, re.I) for name in names):
        raise ValueError("游戏已注册中文语言资源。请先在游戏中选择中文；当前未能逐条核实覆盖范围，已跳过自动写回。")


def _resources(stream: BinaryIO, pack: Pack):
    scenes = set()
    for name, entry in pack.entries.items():
        # Tool plugins frequently export their entire editor, example UI and
        # test scenes alongside the game. Only consider project-owned sources.
        if name.casefold().startswith(("addons/", ".godot/")):
            continue
        if name.endswith(".tscn.remap") and not name.startswith(".godot/"):
            contents = _payload(stream, entry).decode("utf-8-sig")
            paths = re.findall(r'(?m)^path(?:\.[\w.-]+)?\s*=\s*"res://([^"\r\n]+)"\s*$', contents)
            if len(set(paths)) == 1 and paths[0].endswith(".scn") and paths[0] in pack.entries:
                scenes.add(paths[0])
            continue
        if (name.startswith(".godot/") or name + ".remap" in pack.entries
                or name + ".import" in pack.entries):
            continue
        if name.endswith(".tscn"):
            yield name, _payload(stream, entry), godot_text.scene_sources, godot_text.translated_scene
        elif name.endswith(".dtl"):
            yield name, _payload(stream, entry), godot_dialogic.sources, godot_dialogic.translate
        elif name.startswith("dialogic/timelines/") and name.endswith(".json"):
            yield name, _payload(stream, entry), godot3_dialogic.sources, godot3_dialogic.translate
        elif name.startswith("dialogic/characters/") and name.endswith(".json"):
            yield name, _payload(stream, entry), godot3_dialogic.character_sources, godot3_dialogic.translate_character
        elif name.endswith(".scn"):
            scenes.add(name)
    for name in sorted(scenes):
        yield name, _payload(stream, pack.entries[name]), godot_binary_scene.sources, godot_binary_scene.translate


def _sources(stream: BinaryIO, pack: Pack) -> list[str]:
    _check_language(stream, pack)
    return list(dict.fromkeys(value for _, raw, extract, _ in _resources(stream, pack) for value in extract(raw)))


def visible_sources(root: Path) -> list[str]:
    path, start, embedded = _archive(root)
    with path.open("rb") as stream:
        if embedded:
            _pe_pck_section(stream, start)
        return _sources(stream, _index(stream, start))


def inspect(root: Path) -> dict:
    try:
        sources = visible_sources(root)
    except (OSError, ValueError) as exc:
        return {"outcome": "unsupported", "source_count": 0, "message": str(exc)}
    message = (f"从 Godot PCK 的场景控件及 Dialogic 剧本中识别到 {len(sources)} 条可写回文本。"
               if sources else "已识别 Godot PCK，未找到可写回的场景控件或 Dialogic 对话文本。")
    return {"outcome": "ready" if sources else "unsupported", "source_count": len(sources), "message": message}


def write_translation(root: Path, mapping: dict[str, str]) -> int:
    """Update the unpublished game copy. Other resource bytes and offsets stay intact."""
    path, start, embedded = _archive(root)
    replacements = {}
    used = set()
    with path.open("rb") as stream:
        section = _pe_pck_section(stream, start) if embedded else None
        pack = _index(stream, start)
        _check_language(stream, pack)
        for name, raw, _, translate in _resources(stream, pack):
            payload, hits = translate(raw, mapping)
            if hits:
                replacements[name] = payload
                used.update(hits)
    if not used or used != mapping.keys():
        raise ValueError("译表为空或含有此 PCK 未识别的文本。")
    _write_payloads(path, pack, replacements, embedded, section)
    with path.open("rb") as stream:
        check = _index(stream, pack.start)
        for name, payload in replacements.items():
            entry = check.entries[name]
            stream.seek(entry.start)
            if _take(stream, entry.size) != payload or entry.digest != hashlib.md5(payload).digest():
                raise ValueError("译文与 PCK 中读回的资源不一致。")
    if pack.version == 1:
        import godot3_font
        godot3_font.install_fallback(root)
    return len(used)


def add_v1_resources(root: Path, additions: dict[str, bytes]) -> None:
    """Stream-rebuild a v1 PCK at its original offset with additional resources."""
    path, start, embedded = _archive(root)
    with path.open("rb") as stream:
        section = _pe_pck_section(stream, start) if embedded else None
        pack = _index(stream, start)
        if pack.version != 1:
            raise ValueError("新增字体资源目前仅支持 Godot 3 PCK v1。")
        if not additions or set(additions) & set(pack.entries):
            raise ValueError("新增 PCK 资源为空或与作者资源重名。")
        if any(not name or name.startswith(("/", "res://")) or "\\" in name or not payload
               for name, payload in additions.items()):
            raise ValueError("新增 PCK 资源路径或内容无效。")
        stream.seek(start)
        header = _take(stream, 20)
        reserved = _take(stream, 64)
    directory = bytearray(struct.pack("<I", len(pack.entries) + len(additions)))
    names: list[tuple[str, bytes]] = []
    for name in list(pack.entries) + list(additions):
        encoded = b"res://" + name.encode("utf-8")
        encoded += bytes(-len(encoded) % 4)
        names.append((name, encoded))
        directory.extend(struct.pack("<I", len(encoded)) + encoded + bytes(32))
    cursor = start + 84 + len(directory)
    position = 4
    for name, encoded in names:
        entry = pack.entries.get(name)
        length = entry.size if entry else len(additions[name])
        position += 4 + len(encoded)
        digest = entry.digest if entry else hashlib.md5(additions[name]).digest()
        struct.pack_into("<QQ16s", directory, position, cursor, length, digest)
        position += 32
        cursor += length
    if embedded and cursor + 12 >= 2**32:
        raise ValueError("汉化后的 Windows 内嵌游戏超过 Godot 的 4 GiB 大小限制。")
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".local-ai-pck-") as work:
        rebuilt = Path(work) / "rebuilt.pck.tmp"
        with path.open("rb") as source, rebuilt.open("wb") as target:
            def copy_bytes(count: int) -> None:
                while count:
                    block = _take(source, min(count, 1024 * 1024))
                    target.write(block)
                    count -= len(block)

            copy_bytes(start)
            target.write(header + reserved + directory)
            for name, _ in names:
                entry = pack.entries.get(name)
                if entry:
                    source.seek(entry.start)
                    copy_bytes(entry.size)
                else:
                    target.write(additions[name])
            if embedded:
                target.write(struct.pack("<Q4s", target.tell() - start, b"GDPC"))
                if section is not None:
                    size_field, pointer = section
                    length = target.tell() - pointer
                    target.seek(size_field)
                    target.write(struct.pack("<I", length))
        with rebuilt.open("rb") as stream:
            check = _index(stream, start)
            for name, payload in additions.items():
                if _payload(stream, check.entries[name]) != payload:
                    raise ValueError("新增 PCK 资源读回不一致。")
        # Windows may briefly retain a handle when an embedded executable has
        # just been written. Keep the verified rebuild intact during retries.
        for delay in (0.05, 0.15, 0.35, 0.75, 1.5, 0):
            try:
                os.replace(rebuilt, path)
                break
            except PermissionError as error:
                if getattr(error, "winerror", None) not in (5, 32, 33) or not delay:
                    raise
                time.sleep(delay)


def _write_payloads(path: Path, pack: Pack, replacements: dict[str, bytes], embedded: bool, section: tuple[int, int] | None) -> None:
    """Append replacement payloads and redirect existing directory entries."""
    with path.open("r+b") as target:
        target.seek(0, 2)
        fields = {}
        for name, payload in replacements.items():
            target.write(bytes(-target.tell() % 16))
            start = target.tell()
            target.write(payload)
            fields[name] = struct.pack("<QQ16s", start - pack.base, len(payload), hashlib.md5(payload).digest())
        directory = pack.directory
        if pack.version == 3:
            # The v3 index follows the file data. Relocate it without rewriting media.
            target.write(bytes(-target.tell() % 16))
            directory = target.tell()
            with path.open("rb") as original:
                original.seek(pack.directory)
                left = pack.directory_end - pack.directory
                while left:
                    block = _take(original, min(left, 1024 * 1024))
                    target.write(block)
                    left -= len(block)
            target.seek(pack.start + 32)
            target.write(struct.pack("<Q", directory - pack.start))
        for name, field in fields.items():
            target.seek(directory + pack.entries[name].field_offset - pack.directory)
            target.write(field)
        if embedded:
            target.seek(0, 2)
            final_size = target.tell() + 12
            if final_size >= 2**32:
                raise ValueError("汉化后的 Windows 内嵌游戏超过 Godot 的 4 GiB 大小限制。")
            target.write(struct.pack("<Q4s", final_size - pack.start - 12, b"GDPC"))
            if section is not None:
                field, pointer = section
                target.seek(field)
                target.write(struct.pack("<I", final_size - pointer))
