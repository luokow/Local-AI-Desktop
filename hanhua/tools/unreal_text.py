"""Read player strings in loose Unreal LocRes v2/v3 tables and preserve their lookup keys."""
from __future__ import annotations

import re
import struct
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

MAGIC = bytes.fromhex("0e147475674a03fc4a15909dc3377f1b")
PLACEHOLDER = re.compile(r"\{[^{}]+\}|%(?:\d+\$)?[-+#0-9.*]*[sdifuxX]|</?[^<>]+>")
KANA = re.compile(r"[ぁ-ゖァ-ヺ]")
HAN = re.compile(r"[㐀-鿿]")


def content_dir(path: Path) -> Path | None:
    root = Path(path)
    direct = root / "Content"
    if direct.is_dir():
        return direct
    if (root / "Engine").is_dir():
        matches = [item / "Content" for item in root.iterdir() if item.name.lower() != "engine" and (item / "Content").is_dir()]
        if len(matches) == 1:
            return matches[0]
    return None


class Reader:
    def __init__(self, data: bytes, start: int, end: int):
        self.data = data
        self.pos = start
        self.end = end

    def take(self, size: int) -> bytes:
        if size < 0 or size > self.end - self.pos:
            raise ValueError("LocRes 数据被截断。")
        start = self.pos
        self.pos += size
        return self.data[start:self.pos]

    def i32(self) -> int:
        return int.from_bytes(self.take(4), "little", signed=True)

    def count(self) -> int:
        count = self.i32()
        if count < 0 or count > (self.end - self.pos) // 4:
            raise ValueError("LocRes 计数超出文件范围。")
        return count

    def string(self) -> str:
        length = self.i32()
        if length == 0:
            return ""
        wide = length < 0
        width = 2 if wide else 1
        raw = self.take(abs(length) * width)
        if raw[-width:] != bytes(width):
            raise ValueError("LocRes 字符串缺少终止符。")
        return raw[:-width].decode("utf-16-le" if wide else "ascii")


def _encode(value: str) -> bytes:
    if value.isascii():
        raw = value.encode("ascii") + b"\0"
        return struct.pack("<i", len(raw)) + raw
    raw = value.encode("utf-16-le") + b"\0\0"
    return struct.pack("<i", -(len(raw) // 2)) + raw


@dataclass
class Table:
    raw: bytes
    pool: list[tuple[str, int, int]]  # value, start, end of serialized FString
    refs: dict[tuple[str, str, int], int]
    version: int

    @classmethod
    def read(cls, path: Path) -> Table:
        data = path.read_bytes()
        if len(data) < 4:
            raise ValueError("LocRes 版本或文件头不支持。")
        version = data[16] if len(data) >= 25 and data[:16] == MAGIC else 0
        if version not in (0, 1, 2, 3):
            raise ValueError("LocRes 版本或文件头不支持。")
        pool: list[tuple[str, int, int]] = []
        counts: list[int] = []
        if version:
            offset = int.from_bytes(data[17:25], "little", signed=True)
            if not 25 <= offset <= len(data) - 4:
                raise ValueError("LocRes 字符串表偏移无效。")
            tail = Reader(data, offset, len(data))
            for _ in range(tail.count()):
                start = tail.pos
                value = tail.string()
                pool.append((value, start, tail.pos))
                if version >= 2:
                    counts.append(tail.i32())
            if tail.pos != tail.end:
                raise ValueError("LocRes 尾部含未知数据。")
            head = Reader(data, 25, offset)
        else:
            head = Reader(data, 0, len(data))
        entries = head.i32() if version >= 2 else None
        refs = {}
        for _ in range(head.count()):
            if version >= 2:
                head.take(4)  # precomputed namespace hash
            namespace = head.string()
            for _ in range(head.count()):
                if version >= 2:
                    head.take(4)  # precomputed key hash
                key = head.string()
                source_hash = head.i32()
                if version:
                    index = head.i32()
                else:
                    start = head.pos
                    value = head.string()
                    index = len(pool)
                    pool.append((value, start, head.pos))
                identity = (namespace, key, source_hash)
                if not 0 <= index < len(pool) or identity in refs:
                    raise ValueError("LocRes 文本键或索引无效。")
                refs[identity] = index
        usage = Counter(refs.values())
        valid_end = head.pos == (offset if version else len(data))
        valid_count = entries is None or len(refs) == entries
        valid_usage = version < 2 or all(usage[i] == count for i, count in enumerate(counts))
        if not valid_end or not valid_count or not valid_usage:
            raise ValueError("LocRes 文本引用数不匹配。")
        return cls(data, pool, refs, version)


def _slot_files(root: Path) -> tuple[str, list[Path], list[Path]]:
    content = content_dir(root)
    files = sorted(content.glob("Localization/*/*/*.locres")) if content else []
    by_locale = {}
    for file in files:
        lang = file.parent.name.replace("_", "-").lower()
        by_locale.setdefault(lang, []).append(file)
    slot = next((lang for lang in ("ja", "ja-jp", "en", "en-us", "en-gb") if lang in by_locale), "")
    chinese = [f for lang, group in by_locale.items() if lang in ("zh-hans", "zh-cn", "zh-hans-cn", "zh", "zh-sg") for f in group]
    return slot, by_locale.get(slot, []), chinese


def _eligible(text: str) -> bool:
    value = PLACEHOLDER.sub("", text).strip()
    if not value or value.startswith(("/Game/", "/Engine/", "http://", "https://")):
        return False
    if re.fullmatch(r"\d+\s*[xX×]\s*\d+", value):
        return False
    return bool(KANA.search(value) or (not HAN.search(value) and re.search("[a-zA-Z]", value)))


def _strings(table: Table):
    return (table.pool[i][0] for i in dict.fromkeys(table.refs.values()) if _eligible(table.pool[i][0]))


def _by_key(files: list[Path]) -> dict:
    result = {}
    for file in files:
        table = Table.read(file)
        for identity, idx in table.refs.items():
            key = (file.parent.parent.name, file.name, *identity)
            if key in result and result[key] != table.pool[idx][0]:
                raise ValueError("中文语言槽存在不一致的文本。")
            result[key] = table.pool[idx][0]
    return result


def inspect(root: Path) -> dict:
    slot, files, chinese = _slot_files(root)
    if not files:
        return {"outcome": "unsupported", "source_count": 0, "message": "未找到松散的日语或英语 LocRes；仅打包的资源尚不支持。"}
    try:
        if chinese:
            src = {key: value for key, value in _by_key(files).items() if _eligible(value)}
            target = _by_key(chinese)
            if src and all(key in target and target[key] != value and HAN.search(target[key]) and not KANA.search(target[key]) for key, value in src.items()):
                return {"outcome": "already_zh", "source_count": 0, "message": "已有中文语言槽覆盖全部识别到的原文键。"}
            return {"outcome": "unsupported", "source_count": 0, "message": "已有中文语言槽，部分原文键的覆盖未能确认。"}
        sources = list(dict.fromkeys(value for file in files for value in _strings(Table.read(file))))
    except (ValueError, OSError) as exc:
        return {"outcome": "unsupported", "source_count": 0, "message": f"无法核实 LocRes 文本。{exc}"}
    return {"outcome": "ready" if sources else "unsupported", "source_count": len(sources), "locale": slot,
            "message": f"在 {slot} 语言槽中识别出 {len(sources)} 条可写回原文。"}


def visible_sources(root: Path) -> list[str]:
    _, files, chinese = _slot_files(root)
    if chinese:
        return []
    return list(dict.fromkeys(value for f in files for value in _strings(Table.read(f))))


def write_translation(root: Path, mapping: dict[str, str]) -> int:
    if not mapping or set(mapping) - set(visible_sources(root)):
        raise ValueError("译表为空或含有未识别的 LocRes 原文。")
    for source, dest in mapping.items():
        if (not isinstance(dest, str) or not dest.strip() or dest == source or "\0" in dest
                or Counter(PLACEHOLDER.findall(source)) != Counter(PLACEHOLDER.findall(dest))):
            raise ValueError("译文未变化、为空或改变了占位符。")
    _, files, _ = _slot_files(root)
    written = set()
    for file in files:
        table = Table.read(file)
        referenced = set(table.refs.values())
        segments, expected = [], []
        cursor = 0
        for i, (value, start, end) in enumerate(table.pool):
            dest = mapping.get(value) if i in referenced else None
            expected.append(dest or value)
            if dest:
                segments.extend((table.raw[cursor:start], _encode(dest)))
                cursor = end
                written.add(value)
        if segments:
            segments.append(table.raw[cursor:])
            file.write_bytes(b"".join(segments))
            check = Table.read(file)
            if check.refs != table.refs or [item[0] for item in check.pool] != expected:
                raise ValueError("LocRes 副本的原文键或译文读回不一致。")
    return len(written)
