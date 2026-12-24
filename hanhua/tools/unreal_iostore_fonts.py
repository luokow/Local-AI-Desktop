"""Resolve the project fonts used by static and dynamic UMG TextBlocks."""
from __future__ import annotations

import struct
from pathlib import PurePosixPath
from typing import Mapping, NamedTuple

import unreal_ftext


_EXPORT_STRIDES = (96, 104)
_IMPORT_STRIDE = 32


class _Export(NamedTuple):
    name: str
    class_index: int
    serial_offset: int
    serial_size: int


def _i32(raw: bytes, at: int) -> int:
    return struct.unpack_from("<i", raw, at)[0]


def _i64(raw: bytes, at: int) -> int:
    return struct.unpack_from("<q", raw, at)[0]


def _name_map(raw: bytes) -> tuple[list[str], int]:
    """Find the serialized FName map (FString followed by four hash bytes)."""
    best: tuple[list[str], int] = ([], 0)
    for start in range(0, min(len(raw), 8192) - 8):
        # Avoid repeatedly parsing arbitrary header bytes.  A name-map entry
        # always begins with a short ASCII FString and ends in a terminator.
        length = _i32(raw, start)
        if not 1 <= length <= 512 or start + 4 + length + 4 > len(raw):
            continue
        if raw[start + 4 + length - 1] != 0:
            continue
        values: list[str] = []
        at = start
        while at + 8 <= len(raw) and len(values) < 1024:
            length = _i32(raw, at)
            if not 1 <= length <= 512 or at + 4 + length + 4 > len(raw):
                break
            body = raw[at + 4:at + 4 + length]
            if body[-1:] != b"\0" or not body[:-1].isascii() or any(byte < 32 or byte > 126 for byte in body[:-1]):
                break
            values.append(body[:-1].decode("ascii"))
            at += 4 + length + 4
        if len(values) > len(best[0]):
            best = (values, at)
            if len(values) >= 8 and "TextBlock" in values:
                return best
    return best


def _export_table(raw: bytes, names: list[str], uexp_size: int, import_start: int) -> tuple[int, list[_Export]]:
    """Locate legacy UE5 ExportMap using table boundaries and UEXP ranges."""
    best = (0, [])
    for stride in _EXPORT_STRIDES:
        visited = set()
        # The export table follows a whole number of 32-byte imports; its
        # absolute file offset can be unaligned.
        for start in range(import_start, len(raw) - stride * 2 + 1, _IMPORT_STRIDE):
            if start in visited:
                continue
            group: list[_Export] = []
            at = start
            while at + stride <= len(raw):
                name_index = _i32(raw, at + 16)
                size = _i64(raw, at + 28)
                offset = _i64(raw, at + 36) - len(raw)
                if not (0 <= name_index < len(names) and 0 < size <= uexp_size and 0 <= offset <= uexp_size - size):
                    break
                group.append(_Export(names[name_index], _i32(raw, at), offset, size))
                visited.add(at)
                at += stride
            if len(group) >= 2 and len(group) > len(best[1]):
                best = (start, group)
    return best


def _font_imports(raw: bytes, names: list[str], import_start: int, export_start: int) -> tuple[dict[int, str], set[int]]:
    """Resolve only ImportMap entries proven to be ``Font`` package objects."""
    if import_start < 0 or export_start < import_start or (export_start - import_start) % _IMPORT_STRIDE:
        return {}, set()
    records: dict[int, tuple[str, int, str]] = {}
    for number, at in enumerate(range(import_start, export_start, _IMPORT_STRIDE), 1):
        class_name = _i32(raw, at + 8)
        outer = _i32(raw, at + 16)
        object_name = _i32(raw, at + 20)
        if not (0 <= class_name < len(names) and 0 <= object_name < len(names)):
            return {}, set()
        records[-number] = (names[class_name], outer, names[object_name])

    def package_path(index: int, seen: set[int] | None = None) -> str | None:
        if seen is None:
            seen = set()
        if index in seen or index not in records:
            return None
        seen.add(index)
        class_name, outer, object_name = records[index]
        if class_name == "Package" and outer == 0 and object_name.startswith("/Game/"):
            return object_name
        return package_path(outer, seen)

    result: dict[int, str] = {}
    for index, (class_name, outer, object_name) in records.items():
        path = package_path(outer)
        if class_name == "Font" and path and path.rsplit("/", 1)[-1] == object_name:
            result[index] = path
    text_blocks = {index for index, (_class_name, _outer, object_name) in records.items() if object_name == "TextBlock"}
    return result, text_blocks


def widget_fonts(assets: Mapping[str, bytes]) -> tuple[dict[tuple[str, str], str], set[str]]:
    """Return static FText bindings and Font families used by dynamic widgets.

    ``assets`` contains paired converted ``.uasset``/``.uexp`` bytes from the
    same temporary legacy view.  A TextBlock that precisely references a Font
    but has no recoverable Base FText is returned in ``dynamic_families`` so
    callers can extend it for HUD/runtime strings without inventing an identity.
    """
    result: dict[tuple[str, str], str] = {}
    dynamic_families: set[str] = set()
    normalized = {PurePosixPath(path).as_posix(): value for path, value in assets.items()}
    for uasset_path, raw in normalized.items():
        if not uasset_path.casefold().endswith(".uasset"):
            continue
        # Most converted assets are not UMG text widgets.  Avoid probing their
        # variable package headers unless both prerequisite names are present.
        if b"Font\0" not in raw or b"TextBlock\0" not in raw:
            continue
        uexp_path = uasset_path[:-7] + ".uexp"
        uexp = normalized.get(uexp_path)
        names, import_start = _name_map(raw)
        export_start, exports = _export_table(raw, names, len(uexp) if uexp is not None else 0, import_start)
        fonts, text_blocks = _font_imports(raw, names, import_start, export_start)
        if uexp is None or not fonts:
            continue
        for export in exports:
            if export.class_index not in text_blocks:
                continue
            part = uexp[export.serial_offset:export.serial_offset + export.serial_size]
            font_indices = {index for index in fonts if struct.pack("<i", index) in part}
            if len(font_indices) != 1:
                continue
            family = fonts[next(iter(font_indices))]
            items = list(unreal_ftext._items(part, uexp_path))
            if len(items) == 1:
                namespace, key, _source, _asset = items[0]
                result[(namespace, key)] = family
            elif not items:
                dynamic_families.add(family)
    return result, dynamic_families


def font_bindings(assets: Mapping[str, bytes]) -> dict[tuple[str, str], str]:
    """Compatibility wrapper returning only exact Base-FText font bindings."""
    return widget_fonts(assets)[0]


