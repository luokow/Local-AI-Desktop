"""Extract visible literal spans in TyranoScript scenarios, preserving the surrounding script."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

# A ] inside a quoted parameter does not end the command.
TAG = re.compile(r"""\[(?:[^\]"']|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')*\]""")
ATTRIBUTE = re.compile(r"""([^\s=]+)\s*=\s*(?:"((?:\\.|[^"\\])*)"|'((?:\\.|[^'\\])*)'|([^\s\]]+))""")
KANA = re.compile(r"[ぁ-ゖァ-ヺ]")
HAN = re.compile(r"[㐀-鿿]")
LATIN = re.compile(r"[A-Za-z]")
SKIP_BLOCK = {"iscript": "endscript", "html": "endhtml", "ignore": "endignore"}
DISPLAY_TAGS = {"glink", "ptext", "mtext", "button", "chara_ptext"}


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    source: str
    quote: str = ""


def scenario_dir(path: Path) -> Path | None:
    root = Path(path)
    candidates = (root / "data/scenario", root / "resources/app/data/scenario")
    found = [folder for folder in candidates if folder.is_dir() and any(folder.rglob("*.ks"))]
    return found[0] if len(found) == 1 else None


def _source(value: str) -> bool:
    return bool(KANA.search(value) or (LATIN.search(value) and not HAN.search(value)))


def _text(line: str, start: int, end: int):
    content = line[start:end]
    value = content.strip()
    if _source(value):
        first = start + len(content) - len(content.lstrip())
        yield Span(first, first + len(value), value)


def _command(line: str, start: int, end: int):
    match = re.match(r"[\w-]+", line[start:end])
    if not match:
        return "", []
    tag = match[0].lower()
    slots = []
    if tag in DISPLAY_TAGS:
        for attr in ATTRIBUTE.finditer(line, start + match.end(), end):
            if attr[1].lower() != "text":
                continue
            group = next(i for i in (2, 3, 4) if attr[i] is not None)
            value = attr[group]
            if value.startswith(("&", "%")) or not _source(value):
                continue
            slots.append(Span(*attr.span(group), value, ('"', "'", "bare")[group - 2]))
    return tag, slots


def _spans(content: str):
    blocked = ""
    offset = 0
    for original in content.splitlines(keepends=True):
        line = original.rstrip("\r\n")
        begin = len(line) - len(line.lstrip())
        body = line[begin:]
        segments = []
        if blocked == "*/":
            if "*/" in body:
                blocked = ""
        elif body.startswith("/*"):
            if "*/" not in body[2:]:
                blocked = "*/"
        elif body.startswith("@"):
            tag, attrs = _command(line, begin + 1, len(line))
            if tag == blocked:
                blocked = ""
            elif not blocked:
                blocked = SKIP_BLOCK.get(tag, "")
                segments.extend(attrs)
        elif body and not body.startswith((";", "//", "#", "*")):
            cursor = 0
            for match in TAG.finditer(line):
                if not blocked:
                    segments.extend(_text(line, cursor, match.start()))
                tag, attrs = _command(line, match.start() + 1, match.end() - 1)
                if blocked:
                    if tag == blocked:
                        blocked = ""
                else:
                    blocked = SKIP_BLOCK.get(tag, "")
                    segments.extend(attrs)
                cursor = match.end()
            if not blocked:
                segments.extend(_text(line, cursor, len(line)))
        for span in segments:
            yield Span(offset + span.start, offset + span.end, span.source, span.quote)
        offset += len(original)


def _files(path: Path):
    folder = scenario_dir(path)
    if folder is not None:
        yield from sorted(folder.rglob("*.ks"))


def visible_sources(path: Path) -> list[str]:
    sources = {}
    for script in _files(path):
        for span in _spans(script.read_bytes().decode("utf-8-sig")):
            sources[span.source] = None
    return list(sources)


def inspect(path: Path) -> dict:
    sources = visible_sources(path)
    message = f"已从 TyranoScript 对白和菜单中提取 {len(sources)} 条不同原文。" if sources else "未找到可写回的 TyranoScript 对白或菜单。"
    return {"outcome": "ready" if sources else "unsupported", "source_count": len(sources), "message": message}


def scenario_sources(data: bytes) -> list[str]:
    return [span.source for span in _spans(data.decode("utf-8-sig"))]


def validate_target(span: Span, target: str) -> None:
    if (not isinstance(target, str) or not target.strip() or target == span.source
            or any(c in target for c in "\n\r[]\x00") or target.lstrip().startswith(("@", "#", "*", ";", "//", "/*"))
            or (span.quote and (target.startswith(("&", "%")) or "\\" in target))
            or (span.quote in ("'", '"') and span.quote in target)
            or (span.quote == "bare" and re.search(r"""[\s'"=]""", target))):
        raise ValueError("译文为空、未变化或含有可改变 TyranoScript 指令的字符。")


def validate_saved(path: Path, mapping: dict[str, str]) -> None:
    for script in _files(path):
        for span in _spans(script.read_bytes().decode("utf-8-sig")):
            if span.source in mapping:
                validate_target(span, mapping[span.source])


def translated_scenario(raw: bytes, mapping: dict[str, str]) -> tuple[bytes, set[str]]:
    written = set()
    content = raw.decode("utf-8-sig")
    pieces = []
    cursor = 0
    for span in _spans(content):
        if span.source not in mapping:
            continue
        target = mapping[span.source]
        validate_target(span, target)
        pieces.extend((content[cursor:span.start], target))
        cursor = span.end
        written.add(span.source)
    if pieces:
        pieces.append(content[cursor:])
        payload = (b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b"") + "".join(pieces).encode("utf-8")
        return payload, written
    return raw, written


def write_translation(path: Path, mapping: dict[str, str]) -> int:
    if not mapping:
        raise ValueError("译表为空。")
    written = set()
    for file in _files(path):
        raw = file.read_bytes()
        payload, changed = translated_scenario(raw, mapping)
        if changed:
            file.write_bytes(payload)
            if file.read_bytes() != payload:
                raise ValueError("TyranoScript 副本读回不一致。")
            written.update(changed)
    if written != mapping.keys():
        raise ValueError("译表含有未识别的 TyranoScript 原文。")
    return len(written)
