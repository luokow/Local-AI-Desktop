"""Conservative Godot 4 binary ``PackedScene`` menu text adapter.

This deliberately recognizes the PackedScene ``_bundled`` schema rather than
searching a binary blob for strings.  It accepts ordinary, uncompressed RSRC
scenes where the final internal resource is the main PackedScene.  Rewriting
the final resource can grow UTF-8 strings without invalidating any later
absolute resource offsets.  Everything else is left untouched.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

import godot_text


class _Unsupported(ValueError):
    pass


@dataclass
class _Value:
    start: int
    end: int
    kind: int
    value: object = None


class _Reader:
    def __init__(self, raw: bytes):
        self.raw, self.pos = raw, 0
        self.real64 = False
        self.format_version = 0

    def take(self, count: int) -> bytes:
        if count < 0 or self.pos + count > len(self.raw):
            raise _Unsupported("truncated")
        result = self.raw[self.pos:self.pos + count]
        self.pos += count
        return result

    def u32(self) -> int:
        return struct.unpack("<I", self.take(4))[0]

    def u64(self) -> int:
        return struct.unpack("<Q", self.take(8))[0]

    def text(self) -> str:
        length = self.u32()
        data = self.take(length)
        if data.endswith(b"\0"):
            data = data[:-1]
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise _Unsupported("invalid utf8") from exc

    def _string_ref(self, strings: list[str]) -> None:
        index = self.u32()
        if index & 0x80000000:
            self.take(index & 0x7fffffff)
        elif index >= len(strings):
            raise _Unsupported("string table index")

    def variant(self, strings: list[str]) -> _Value:
        start = self.pos
        kind = self.u32()
        fixed = {
            1: 0, 2: 4, 3: 4, 4: 4, 23: 4, 40: 8, 41: 8,
            45: 8, 46: 16, 47: 12, 50: 16, 51: 16,
        }
        real = 8 if self.real64 else 4
        real_fixed = {10: 2, 11: 4, 12: 3, 13: 4, 14: 4, 15: 6,
                      16: 9, 17: 12, 18: 6, 52: 16}
        if kind in fixed:
            self.take(fixed[kind])
            return _Value(start, self.pos, kind)
        if kind in real_fixed:
            self.take(real * real_fixed[kind])
            return _Value(start, self.pos, kind)
        if kind == 20:  # Color is always four float32s.
            self.take(16)
            return _Value(start, self.pos, kind)
        if kind in (5, 44):
            value = self.text()
            return _Value(start, self.pos, kind, value)
        if kind == 22:  # NodePath.
            names = struct.unpack("<H", self.take(2))[0]
            subs = struct.unpack("<H", self.take(2))[0]
            subs &= 0x7fff
            if self.format_version < 3:
                subs += 1
            for _ in range(names + subs):
                self._string_ref(strings)
            return _Value(start, self.pos, kind)
        if kind == 24:
            object_type = self.u32()
            if object_type in (0, 1, 2, 3):
                if object_type in (2, 3):
                    self.take(4)
                elif object_type == 1:
                    self.text(); self.text()
                return _Value(start, self.pos, kind)
            raise _Unsupported("object kind")
        if kind in (42, 43):
            return _Value(start, self.pos, kind)
        if kind in (26, 30):
            count = self.u32() & 0x7fffffff
            if count > 100000:
                raise _Unsupported("container too large")
            if kind == 26:
                pairs = [(self.variant(strings), self.variant(strings)) for _ in range(count)]
                return _Value(start, self.pos, kind, pairs)
            return _Value(start, self.pos, kind, [self.variant(strings) for _ in range(count)])
        if kind in (31, 32, 33, 35, 36, 37, 48, 49, 53):
            count = self.u32()
            widths = {31: 1, 32: 4, 33: 4, 35: real * 3, 36: 16,
                      37: real * 2, 48: 8, 49: 8, 53: real * 4}
            if count > 10_000_000:
                raise _Unsupported("packed array too large")
            payload = self.take(count * widths[kind])
            if kind == 31:
                self.take((-count) % 4)
                value: object = payload
            elif kind == 32:
                value = list(struct.unpack("<" + "i" * count, payload))
            else:
                value = None
            return _Value(start, self.pos, kind, value)
        if kind == 34:
            count = self.u32()
            if count > 100000:
                raise _Unsupported("string array too large")
            return _Value(start, self.pos, kind, [self.text() for _ in range(count)])
        raise _Unsupported(f"unknown variant {kind}")


def _parse(raw: bytes) -> tuple[_Reader, int, int, list[str], list[tuple[int, _Value]]]:
    if len(raw) < 8 or raw[:4] != b"RSRC" or raw[-4:] != b"RSRC":
        raise _Unsupported("not uncompressed RSRC")
    reader = _Reader(raw)
    reader.take(4)
    endian, real64, major, _minor, reader.format_version = (reader.u32() for _ in range(5))
    if endian != 0 or real64 != 0 or major != 4 or reader.format_version > 6:
        raise _Unsupported("unsupported header")
    if reader.text() != "PackedScene":
        raise _Unsupported("not PackedScene")
    reader.take(8)  # import metadata offset
    flags = reader.u32()
    reader.real64 = bool(flags & 4)
    reader.take(8)  # UID field is always present
    if flags & 8:
        reader.text()
    reader.take(44)  # Godot 4.5 saver RESERVED_FIELDS (eleven uint32s)
    strings = [reader.text() for _ in range(reader.u32())]
    external = reader.u32()
    for _ in range(external):
        reader.text()
        reader.text()
        if flags & 2:  # FORMAT_FLAG_UIDS
            reader.take(8)
    internal = reader.u32()
    if not internal or internal > 100000:
        raise _Unsupported("internal resources")
    internal_resources = [(reader.text(), reader.u64()) for _ in range(internal)]
    body_start = internal_resources[-1][1]
    if (body_start < reader.pos or body_start >= len(raw) - 4
            or any(offset >= len(raw) - 4 for _path, offset in internal_resources)
            or any(left >= right for (_a, left), (_b, right) in zip(internal_resources, internal_resources[1:]))):
        raise _Unsupported("resource offsets")
    reader.pos = body_start
    if reader.text() != "PackedScene":
        raise _Unsupported("resource type")
    properties: list[tuple[int, _Value]] = []
    for _ in range(reader.u32()):
        name_index = reader.u32()
        if name_index >= len(strings):
            raise _Unsupported("property name")
        properties.append((name_index, reader.variant(strings)))
    body_end = reader.pos
    if raw[body_end:] != b"RSRC":
        raise _Unsupported("trailing bytes")
    return reader, body_start, body_end, strings, properties


def _bundled(properties: list[tuple[int, _Value]], names: list[str]) -> dict[str, _Value]:
    bundled = [value for index, value in properties if names[index] == "_bundled"]
    if len(bundled) != 1 or bundled[0].kind != 26:
        raise _Unsupported("missing bundled scene")
    result: dict[str, _Value] = {}
    for key, value in bundled[0].value:  # type: ignore[union-attr]
        if key.kind != 5 or not isinstance(key.value, str) or key.value in result:
            raise _Unsupported("bundled dictionary")
        result[key.value] = value
    return result


def _visible_values(raw: bytes, *, include_noneligible: bool = False) -> tuple[dict[int, str], dict[int, _Value]]:
    _reader, _start, _end, strings, properties = _parse(raw)
    data = _bundled(properties, strings)
    names = data.get("names")
    variants = data.get("variants")
    nodes = data.get("nodes")
    count = data.get("node_count")
    if (names is None or names.kind != 34 or variants is None or variants.kind != 30
            or nodes is None or nodes.kind != 32 or count is None or count.kind != 3):
        raise _Unsupported("bundled layout")
    name_list = names.value
    variant_list = variants.value
    node_words = nodes.value
    if not isinstance(name_list, list) or not isinstance(variant_list, list) or not isinstance(node_words, list):
        raise _Unsupported("bundled types")
    # Integer values are encoded after the variant tag in little endian.
    node_count = struct.unpack("<i", raw[count.start + 4:count.end])[0]
    if node_count < 0 or node_count > 100000:
        raise _Unsupported("node count")
    cursor, selected, blocked = 0, {}, set()
    for _ in range(node_count):
        if cursor + 7 > len(node_words):
            raise _Unsupported("node records")
        _parent, _owner, type_index, _node_name, instance, prop_count = node_words[cursor:cursor + 6]
        cursor += 6
        if prop_count < 0 or cursor + prop_count * 2 + 1 > len(node_words):
            raise _Unsupported("node properties")
        pairs = [tuple(node_words[cursor + step:cursor + step + 2]) for step in range(0, prop_count * 2, 2)]
        cursor += prop_count * 2
        group_count = node_words[cursor]
        cursor += 1
        if group_count < 0 or cursor + group_count > len(node_words):
            raise _Unsupported("node groups")
        cursor += group_count
        if 0 <= instance < len(variant_list):
            blocked.add(instance)
        is_visible_control = 0 <= type_index < len(name_list) and name_list[type_index] in {"Button", "Label"}
        for property_index, value_index in pairs:
            if not (0 <= property_index < len(name_list) and 0 <= value_index < len(variant_list)):
                raise _Unsupported("node indexes")
            value = variant_list[value_index]
            if (is_visible_control and name_list[property_index] == "text"
                    and value.kind == 5 and isinstance(value.value, str)):
                selected[value_index] = value.value
            else:
                blocked.add(value_index)
    if cursor != len(node_words):
        raise _Unsupported("node array tail")
    conns = data.get("conns")
    conn_count = data.get("conn_count")
    if conns is None or conns.kind != 32 or conn_count is None or conn_count.kind != 3 or not isinstance(conns.value, list):
        raise _Unsupported("connections")
    connection_count = struct.unpack("<i", raw[conn_count.start + 4:conn_count.end])[0]
    if connection_count < 0 or connection_count > 100000:
        raise _Unsupported("connection count")
    cursor = 0
    for _ in range(connection_count):
        if cursor + 7 > len(conns.value):
            raise _Unsupported("connection records")
        bind_count = conns.value[cursor + 5]
        cursor += 6
        if bind_count < 0 or cursor + bind_count + 1 > len(conns.value):
            raise _Unsupported("connection binds")
        for value_index in conns.value[cursor:cursor + bind_count]:
            if not 0 <= value_index < len(variant_list):
                raise _Unsupported("connection variant")
            blocked.add(value_index)
        cursor += bind_count + 1  # binds, then unbind count (scene version >= 3)
    if cursor != len(conns.value):
        raise _Unsupported("connection array tail")
    return ({variant_list[index].start: text for index, text in selected.items()
             if index not in blocked and (include_noneligible or godot_text._is_visible_text(text))},
            {value.start: value for value in variant_list if value.kind == 5})


def sources(raw: bytes) -> list[str]:
    """Return distinct direct Button/Label text from a supported binary scene."""
    try:
        selected, _values = _visible_values(raw)
        return list(dict.fromkeys(selected.values()))
    except (struct.error, _Unsupported, UnicodeDecodeError):
        return []


def _string_variant(value: str) -> bytes:
    encoded = value.encode("utf-8")
    return struct.pack("<II", 5, len(encoded) + 1) + encoded + b"\0"


def translate(raw: bytes, mapping: dict[str, str]) -> tuple[bytes, set[str]]:
    """Rewrite mapped direct Button/Label texts, or safely leave the bytes alone."""
    if not mapping:
        return raw, set()
    try:
        selected, values = _visible_values(raw)
        replacements: dict[int, bytes] = {}
        used: set[str] = set()
        for start, source in selected.items():
            target = mapping.get(source)
            if target is None:
                continue
            if (not isinstance(target, str) or not target.strip() or target == source or "\0" in target
                    or godot_text._placeholders(source) != godot_text._placeholders(target)):
                raise ValueError("译文为空、未改变、含空字符或改变了 Godot 控件占位符。")
            replacements[start] = _string_variant(target)
            used.add(source)
        if not replacements:
            return raw, set()
        pieces: list[bytes] = []
        cursor = 0
        for start in sorted(replacements):
            value = values.get(start)
            if value is None:
                raise _Unsupported("missing string value")
            pieces.extend((raw[cursor:start], replacements[start]))
            cursor = value.end
        pieces.append(raw[cursor:])
        output = b"".join(pieces)
        # Parse again and verify that every intended visible field survived intact.
        after, _ = _visible_values(output, include_noneligible=True)
        if any(target not in after.values() for target in (mapping[source] for source in used)):
            raise _Unsupported("post-write verification")
        return output, used
    except (struct.error, _Unsupported, UnicodeDecodeError):
        return raw, set()
