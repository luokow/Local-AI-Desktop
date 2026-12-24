"""Read and localize the verified Hinano renderer's literal menu and scenario text."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
from pathlib import Path
from typing import Any, BinaryIO

PACKAGE = ("package.json",)
SCENARIO = ("app", "data", "scenarios", "index.json")
RENDERER = ("app", "assets", "index-BTllTh9B.js")
# Limit edits to literal labels on the title screen. Template expressions and
# program strings coinciding with dialogue are outside the translation scope.
MENU = {
    ("new", "NEW GAME"): "はじめから",
    ("ngplus", "NEW GAME+"): "はじめから（引き継ぎ周回）",
    ("continue", "LOAD"): "つづきから",
    ("settings", "CONFIG"): "設定",
}
LABEL = re.compile(r'\{key:"([a-z]+)",label:("(?:[^"\\]|\\.)*"),sub:"([^"]+)",onSelect:')


def _header(path: Path) -> tuple[dict[str, Any], int]:
    with path.open("rb") as stream:
        prefix = stream.read(16)
        if len(prefix) != 16:
            raise ValueError("ASAR 文件头不完整。")
        marker, size, pickle_size, json_size = struct.unpack("<4I", prefix)
        if marker != 4 or size != pickle_size + 4 or size != 8 + ((json_size + 3) // 4) * 4 or size > 16 * 1024 * 1024:
            raise ValueError("ASAR 文件头格式不支持。")
        data = stream.read(json_size)
    header = json.loads(data)
    if len(data) != json_size or not isinstance(header, dict) or not isinstance(header.get("files"), dict):
        raise ValueError("ASAR 文件目录不完整。")
    return header, 8 + size


def _entry(header: dict, parts: tuple[str, ...]) -> dict:
    node = header
    for part in parts:
        node = node["files"][part]
    if "offset" not in node or "size" not in node or node.get("unpacked"):
        raise ValueError("此文件没有保存在支持的 ASAR 位置。")
    return node


def _integrity(data: bytes, entry: dict) -> dict:
    info = entry["integrity"]
    block = info["blockSize"]
    if info.get("algorithm") != "SHA256" or not isinstance(block, int) or block <= 0:
        raise ValueError("不支持此版本的资源校验格式。")
    return dict(info, hash=hashlib.sha256(data).hexdigest(), blocks=[
        hashlib.sha256(data[pos:pos + block]).hexdigest() for pos in range(0, len(data), block)
    ])


def _read(path: Path, header: dict, start: int, parts: tuple[str, ...], *, legacy: bool = False) -> bytes:
    entry = _entry(header, parts)
    size, offset = entry["size"], int(entry["offset"])
    if not isinstance(size, int) or not 0 <= size <= 4 * 1024 * 1024 or offset < 0:
        raise ValueError("ASAR 文本资源大小或偏移异常。")
    with path.open("rb") as stream:
        stream.seek(start + offset)
        data = stream.read(size)
    if len(data) != size or (not legacy or "integrity" in entry) and _integrity(data, entry) != entry["integrity"]:
        raise ValueError("ASAR 文本资源完整性校验失败。")
    return data


def _content(archive: Path, header: dict, start: int) -> tuple[str, dict]:
    package = json.loads(_read(archive, header, start, PACKAGE))
    if package.get("name") != "hinano-game":
        raise ValueError("此 Electron 游戏的资源包暂不支持。")
    renderer = _read(archive, header, start, RENDERER).decode("utf-8")
    story = json.loads(_read(archive, header, start, SCENARIO))
    keys = [(m[1], m[3]) for m in LABEL.finditer(renderer) if (m[1], m[3]) in MENU]
    if sorted(keys) != sorted(MENU) or not isinstance(story, dict) or not isinstance(story.get("common_start"), list):
        raise ValueError("标题菜单或开场场景与已验证的版本不同。")
    return renderer, story


def _dialogue(story: dict):
    for commands in story.values():
        if isinstance(commands, list):
            for row in commands:
                if isinstance(row, dict) and row.get("cmd") == "text" and isinstance(row.get("text"), str) and row["text"].strip():
                    yield row


def _sources(renderer: str, story: dict) -> list[str]:
    menu = [json.loads(m[2]) for m in LABEL.finditer(renderer) if (m[1], m[3]) in MENU]
    if set(menu) != set(MENU.values()):
        raise ValueError("这个副本的菜单已经改动，请选择原游戏目录。")
    return list(dict.fromkeys(menu + [row["text"] for row in _dialogue(story)]))


def visible_sources(asar: Path) -> list[str]:
    return _sources(*_content(asar, *_header(asar)))


def inspect(asar: Path) -> dict:
    renderer, story = _content(asar, *_header(asar))
    return {"schema": 1, "outcome": "ready", "package_name": "hinano-game",
            "menu_slots": len(MENU), "dialogue_slots": sum(1 for _ in _dialogue(story)),
            "source_count": len(_sources(renderer, story)), "renderer_entry": "app/index.html"}


def _header_bytes(header: dict) -> bytes:
    raw = json.dumps(header, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    padded = raw + b"\0" * (-len(raw) % 4)
    return struct.pack("<4I", 4, len(padded) + 8, len(padded) + 4, len(raw)) + padded


def _payload_digest(stream: BinaryIO, length: int, dest: BinaryIO | None = None) -> bytes:
    digest = hashlib.sha256()
    while length:
        chunk = stream.read(min(length, 4 * 1024 * 1024))
        if not chunk:
            raise ValueError("ASAR 资源数据被截断。")
        if dest is not None:
            dest.write(chunk)
        digest.update(chunk)
        length -= len(chunk)
    return digest.digest()


def write_translated_copy(input_asar: Path, output_asar: Path, mapping: dict[str, str]) -> dict:
    header, start = _header(input_asar)
    renderer, story = _content(input_asar, header, start)
    if not mapping or mapping.keys() - set(_sources(renderer, story)):
        raise ValueError("译表含有未知原文，或没有可写回内容。")
    if any(not isinstance(s, str) or not s.strip() or s == k for k, s in mapping.items()):
        raise ValueError("译表中有空白或原样返回的译文。")

    changed = {}
    def replace_label(match: re.Match) -> str:
        source = json.loads(match[2])
        if (match[1], match[3]) not in MENU or source not in mapping:
            return match[0]
        offset = match.start(2) - match.start()
        literal = json.dumps(mapping[source], ensure_ascii=True)
        return match[0][:offset] + literal + match[0][offset + len(match[2]):]

    edited = LABEL.sub(replace_label, renderer)
    if edited != renderer:
        changed[RENDERER] = edited.encode("utf-8")
    lines = 0
    for row in _dialogue(story):
        if row["text"] in mapping:
            row["text"] = mapping[row["text"]]
            lines += 1
    if lines:
        changed[SCENARIO] = json.dumps(story, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    append_entries(input_asar, output_asar, header, start, changed)
    return {"outcome": "translated", "output": str(output_asar.resolve()),
            "source_count": len(mapping), "changed_dialogue": lines,
            "changed_entries": ["/".join(parts) for parts in changed]}


def append_entries(input_asar: Path, output_asar: Path, header: dict, start: int,
                   changed: dict[tuple[str, ...], bytes], *, legacy: bool = False) -> None:
    """Preserve the original payload and re-read each changed entry after appending."""
    length = input_asar.stat().st_size - start
    offset = length
    for parts, data in changed.items():
        entry = _entry(header, parts)
        if not legacy or "integrity" in entry:
            entry["integrity"] = _integrity(data, entry)
        entry.update(offset=str(offset), size=len(data))
        offset += len(data)
    out = output_asar.open("xb")
    try:
        with out, input_asar.open("rb") as src:
            out.write(_header_bytes(header))
            src.seek(start)
            expected = _payload_digest(src, length, out)
            for data in changed.values():
                out.write(data)
        actual, pos = _header(output_asar)
        with output_asar.open("rb") as check:
            check.seek(pos)
            if actual != header or _payload_digest(check, length) != expected:
                raise ValueError("副本的原始资源与输入不一致。")
        for parts, data in changed.items():
            if _read(output_asar, actual, pos, parts, legacy=legacy) != data:
                raise ValueError("译文写回后读回不一致。")
    except BaseException:
        output_asar.unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--asar", required=True, type=Path)
    parser.add_argument("--inspect-only", required=True, action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(inspect(args.asar), ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"{error}\n")
