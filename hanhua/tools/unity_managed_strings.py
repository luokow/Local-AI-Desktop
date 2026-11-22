"""Read Mono game-script literals from the ECMA-335 #US heap without loading the DLL."""
from __future__ import annotations

import mmap
import struct
from collections.abc import Iterator
from pathlib import Path


def _checked(offset: int, size: int, limit: int) -> int:
    if offset < 0 or size < 0 or offset + size > limit:
        raise ValueError("Managed metadata points outside its declared region")
    return offset


def _metadata_root(data: mmap.mmap) -> tuple[int, int]:
    limit = len(data)
    if limit < 64 or data[:2] != b"MZ":
        raise ValueError("Not a PE image")
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    _checked(pe, 24, limit)
    if data[pe:pe + 4] != b"PE\0\0":
        raise ValueError("Invalid PE signature")
    sections = struct.unpack_from("<H", data, pe + 6)[0]
    opt_size = struct.unpack_from("<H", data, pe + 20)[0]
    opt = pe + 24
    _checked(opt, max(2, opt_size), limit)
    magic = struct.unpack_from("<H", data, opt)[0]
    dirs = {0x10B: 96, 0x20B: 112}.get(magic)
    if dirs is None or dirs + 15 * 8 > opt_size:
        raise ValueError("PE has no CLI data directory")
    if struct.unpack_from("<I", data, opt + dirs - 4)[0] < 15:
        raise ValueError("Missing CLI directory")
    table = opt + opt_size
    _checked(table, sections * 40, limit)

    def locate(rva: int, size: int) -> int:
        for section in range(table, table + sections * 40, 40):
            vsize, address, raw_size, raw = struct.unpack_from("<IIII", data, section + 8)
            relative = rva - address
            if 0 <= relative < max(vsize, raw_size) and relative + size <= raw_size:
                return _checked(raw + relative, size, limit)
        raise ValueError("CLI metadata is outside mapped file sections")

    cli_rva, cli_size = struct.unpack_from("<II", data, opt + dirs + 14 * 8)
    if not cli_rva or cli_size < 16:
        raise ValueError("Invalid CLI directory")
    cli = locate(cli_rva, 16)
    meta_rva, meta_size = struct.unpack_from("<II", data, cli + 8)
    if meta_size < 20:
        raise ValueError("Invalid metadata header size")
    return locate(meta_rva, meta_size), meta_size


def _user_heap(data: mmap.mmap) -> tuple[int, int] | None:
    root, size = _metadata_root(data)
    end = root + size
    if data[root:root + 4] != b"BSJB":
        raise ValueError("Invalid CLI metadata signature")
    version_bytes = struct.unpack_from("<I", data, root + 12)[0]
    cursor = root + 16 + ((version_bytes + 3) & ~3)
    _checked(cursor, 4, end)
    streams = struct.unpack_from("<H", data, cursor + 2)[0]
    cursor += 4
    for _ in range(streams):
        _checked(cursor, 9, end)
        stream_offset, stream_size = struct.unpack_from("<II", data, cursor)
        name = cursor + 8
        stop = data.find(b"\0", name, min(name + 32, end))
        if stop < 0:
            raise ValueError("Invalid CLI stream name")
        if data[name:stop] == b"#US":
            return _checked(root + stream_offset, stream_size, end), stream_size
        cursor = name + ((stop - name + 4) & ~3)
    return None


def managed_literal_strings(path: Path) -> Iterator[tuple[int, str]]:
    """Yield (#US heap offset, text). Corrupt or unsupported metadata raises ValueError."""
    with path.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
        heap = _user_heap(data)
        if heap is None:
            return
        start, size = heap
        end = start + size
        pos = start + 1  # Offset zero is the reserved empty string.
        while pos < end:
            offset = pos - start
            first = data[pos]
            pos += 1
            if first == 0:
                continue
            if first < 0x80:
                count = first
            elif first < 0xC0:
                _checked(pos, 1, end)
                count = ((first & 0x3F) << 8) | data[pos]
                pos += 1
            elif first < 0xE0:
                _checked(pos, 3, end)
                count = ((first & 0x1F) << 24) | int.from_bytes(data[pos:pos + 3], "big")
                pos += 3
            else:
                raise ValueError("Invalid compressed user-string length")
            _checked(pos, count, end)
            if not count % 2:
                raise ValueError("Invalid UTF-16 user-string length")
            # The last byte is a CLI flag, outside the UTF-16 payload.
            try:
                value = data[pos:pos + count - 1].decode("utf-16-le")
            except UnicodeDecodeError:
                value = ""  # An isolated surrogate has no displayable character.
            pos += count
            if value:
                yield offset, value
