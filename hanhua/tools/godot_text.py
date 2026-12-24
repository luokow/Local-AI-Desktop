"""Read and write visible text from readable Godot source scenes only.

Released Godot PCK files and executables that embed them are recognized so the
caller can give an accurate result, but are never unpacked or modified here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from godot_catalog import scene_catalog

_SECTION = re.compile(r"\[(?P<kind>[A-Za-z_][\w-]*)(?P<body>[^\]]*)\][ \t]*(?:\r?\n|$)")
_PROPERTY = re.compile(r"[ \t]*(?P<name>[A-Za-z_][\w./-]*)[ \t]*=[ \t]*")
_TYPE = re.compile(r'\btype="(?P<type>[^"]+)"')
_IDENTIFIER = re.compile(r"^[A-Z0-9_]+$")
_ASCII_OR_KANA = re.compile(r"[A-Za-z\u3040-\u30ff가-힣]")
_PLACEHOLDER = re.compile(
    r"%(?:\d+\$)?[-+ #0]*\d*(?:\.\d+)?[A-Za-z]|\{[A-Za-z_][\w.]*\}|\[/?[A-Za-z][^\]]*\]"
)
_TEXT_CONTROLS = frozenset({
    "Label", "Button", "CheckBox", "CheckButton", "LinkButton", "LineEdit",
    "MenuButton", "OptionButton", "RichTextLabel", "SpinBox", "TabBar", "TextEdit",
})
_TEXT_PROPERTIES = frozenset({"text", "tooltip_text", "placeholder_text"})
_BOM = b"\xef\xbb\xbf"


@dataclass(frozen=True)
class SceneText:
    path: Path
    start: int
    end: int
    value: str
    ordinal: int
    literal_newlines: bool = False


def resolve_root(path: Path | str) -> Path | None:
    root = Path(path).expanduser().resolve()
    if root.is_file():
        root = root.parent
    if not root.is_dir():
        return None
    if (root / "project.godot").is_file() or _has_pck(root):
        return root
    candidates = [child for child in root.iterdir() if child.is_dir() and (child / "project.godot").is_file()]
    return candidates[0] if len(candidates) == 1 else None


def _has_pck(root: Path) -> bool:
    if any(root.glob("*.pck")):
        return True
    for executable in root.glob("*.exe"):
        try:
            with executable.open("rb") as handle:
                handle.seek(-4, 2)
                if handle.read(4) == b"GDPC":
                    return True
        except OSError:
            continue
    return False


def _scene_files(root: Path) -> list[Path]:
    return sorted(path for path in root.rglob("*.tscn") if ".godot" not in path.parts)


def _read_scene(path: Path) -> tuple[str, bytes] | None:
    try:
        raw = path.read_bytes()
        bom = _BOM if raw.startswith(_BOM) else b""
        return raw[len(bom):].decode("utf-8"), bom
    except (OSError, UnicodeDecodeError):
        return None


def _decode_godot_string(raw: str) -> str | None:
    """Decode Godot VariantParser escapes while retaining literal line breaks."""
    escaped = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "v": "\v", '"': '"', "\\": "\\"}
    result: list[str] = []
    index = 0
    while index < len(raw):
        char = raw[index]
        if char != "\\":
            result.append(char)
            index += 1
            continue
        if index + 1 >= len(raw):
            return None
        marker = raw[index + 1]
        if marker in escaped:
            result.append(escaped[marker])
            index += 2
            continue
        if marker in {"u", "U"}:
            width = 4 if marker == "u" else 8
            digits = raw[index + 2:index + 2 + width]
            if len(digits) != width or not all(digit in "0123456789abcdefABCDEF" for digit in digits):
                return None
            result.append(chr(int(digits, 16)))
            index += 2 + width
            continue
        return None
    return "".join(result)


def _parse_quoted(text: str, start: int) -> tuple[str, int, bool] | None:
    if start >= len(text) or text[start] != '"':
        return None
    index = start + 1
    while index < len(text):
        if text[index] == "\\":
            index += 2
        elif text[index] == '"':
            raw = text[start + 1:index]
            value = _decode_godot_string(raw)
            if value is None:
                return None
            return value, index + 1, "\n" in raw or "\r" in raw
        else:
            index += 1
    return None


def _is_visible_text(value: str) -> bool:
    stripped = value.strip()
    return bool(
        stripped
        and not stripped.startswith(("res://", "user://"))
        and not (_IDENTIFIER.fullmatch(stripped) and "_" in stripped)
        and _ASCII_OR_KANA.search(stripped)
    )


def _line_end(text: str, start: int) -> int:
    end = text.find("\n", start)
    return len(text) if end < 0 else end + 1


def _scene_text_from_content(
    path: Path,
    content: str,
    *,
    include_translated: bool = False,
    catalog: dict[str, str] | None = None,
) -> list[SceneText]:
    """Parse only direct properties of `[node ... type=...]` sections.

    Advancing past an entire string literal prevents section-looking lines inside a
    legal multiline field from being mistaken for a new scene section.
    """
    current_type: str | None = None
    ordinal = 0
    result: list[SceneText] = []
    position = 0
    while position < len(content):
        section = _SECTION.match(content, position)
        if section is not None:
            type_match = _TYPE.search(section.group("body")) if section.group("kind") == "node" else None
            current_type = type_match.group("type") if type_match is not None else None
            position = section.end()
            continue
        property_match = _PROPERTY.match(content, position)
        if property_match is None:
            position = _line_end(content, position)
            continue
        parsed = _parse_quoted(content, property_match.end())
        if parsed is None:
            position = _line_end(content, position)
            continue
        value, end, literal_newlines = parsed
        position = end
        if property_match.group("name") not in _TEXT_PROPERTIES or current_type not in _TEXT_CONTROLS:
            continue
        current_ordinal = ordinal
        ordinal += 1
        source = catalog.get(value, value) if catalog is not None else value
        if include_translated or _is_visible_text(source):
            result.append(SceneText(path, property_match.end(), end, source, current_ordinal, literal_newlines))
    return result


def _scene_text(
    path: Path,
    content: str | None = None,
    *,
    include_translated: bool = False,
    catalog: dict[str, str] | None = None,
) -> list[SceneText]:
    if content is None:
        read = _read_scene(path)
        if read is None:
            return []
        content = read[0]
    return _scene_text_from_content(path, content, include_translated=include_translated, catalog=catalog)


def _raw_scene_text(
    raw: bytes,
    *,
    include_translated: bool = False,
    catalog: dict[str, str] | None = None,
) -> list[SceneText]:
    try:
        content = raw[len(_BOM) if raw.startswith(_BOM) else 0:].decode("utf-8")
    except UnicodeDecodeError:
        return []
    return _scene_text_from_content(Path("<scene>"), content, include_translated=include_translated, catalog=catalog)


def _entries(root: Path, *, catalog: dict[str, str] | None = None) -> list[SceneText]:
    return [entry for scene in _scene_files(root) for entry in _scene_text(scene, catalog=catalog)]


def scene_sources(raw: bytes, catalog: dict[str, str] | None = None) -> list[str]:
    """Return distinct visible control text from one unpacked PCK scene payload."""
    return list(dict.fromkeys(entry.value for entry in _raw_scene_text(raw, catalog=catalog)))


def _placeholders(value: str) -> tuple[str, ...]:
    return tuple(match.group(0) for match in _PLACEHOLDER.finditer(value))


def _quote(value: str, *, literal_newlines: bool) -> str:
    quoted = value.replace("\\", "\\\\").replace('"', '\\"')
    if not literal_newlines:
        quoted = quoted.replace("\r", "\\r").replace("\n", "\\n")
    return '"' + quoted + '"'


def translated_scene(
    raw: bytes,
    mapping: dict[str, str],
    catalog: dict[str, str] | None = None,
) -> tuple[bytes, set[str]]:
    """Rewrite mapped visible fields in a scene payload without touching other bytes.

    A full game translation table may be supplied to each scene: entries absent
    from this payload are intentionally ignored.  No match returns the original
    bytes object so PCK callers can skip a write entirely.
    """
    if not mapping:
        return raw, set()
    bom = _BOM if raw.startswith(_BOM) else b""
    try:
        content = raw[len(bom):].decode("utf-8")
    except UnicodeDecodeError:
        return raw, set()
    entries = _scene_text_from_content(Path("<scene>"), content, catalog=catalog)
    chosen = [entry for entry in entries if entry.value in mapping]
    if not chosen:
        return raw, set()
    for entry in chosen:
        replacement = mapping[entry.value]
        if not isinstance(replacement, str) or not replacement.strip() or replacement == entry.value:
            raise ValueError("译表含空译文或原样译文。")
        if _placeholders(entry.value) != _placeholders(replacement):
            raise ValueError("译文改变了 Godot 格式化占位符或 BBCode 标记。")
    pieces: list[str] = []
    cursor = 0
    for entry in chosen:
        pieces.append(content[cursor:entry.start])
        pieces.append(_quote(mapping[entry.value], literal_newlines=entry.literal_newlines))
        cursor = entry.end
    pieces.append(content[cursor:])
    return bom + "".join(pieces).encode("utf-8"), {entry.value for entry in chosen}


def visible_sources(path: Path | str) -> list[str]:
    root = resolve_root(path)
    if root is None or not (root / "project.godot").is_file():
        return []
    return list(dict.fromkeys(entry.value for entry in _entries(root, catalog=scene_catalog(root))))


def inspect(path: Path | str) -> dict[str, object]:
    root = resolve_root(path)
    if root is None:
        return {"outcome": "unsupported", "source_count": 0, "message": "未识别到 Godot 游戏目录。"}
    sources = visible_sources(root)
    if sources:
        return {"outcome": "ready", "source_count": len(sources), "message": f"已从 Godot 明文场景读取 {len(sources)} 条可汉化控件文本。"}
    if _has_pck(root):
        return {"outcome": "unsupported", "source_count": 0, "message": "识别到 Godot PCK。当前适配器支持目录内独立的 .tscn 文件，此打包版本的写回尚未验证。"}
    return {"outcome": "unsupported", "source_count": 0, "message": "识别到 Godot 源项目，但未找到可汉化的明文控件文本。"}


def write_translation(path: Path | str, mapping: dict[str, str]) -> int:
    """Replace selected fields and verify exact rewritten bytes per scene."""
    root = resolve_root(path)
    if root is None or not (root / "project.godot").is_file():
        raise ValueError("需要 Godot 源项目目录。")
    catalog = scene_catalog(root)
    entries = _entries(root, catalog=catalog)
    allowed = {entry.value for entry in entries}
    if not mapping or mapping.keys() - allowed:
        raise ValueError("译表为空，或包含当前明文场景未识别的原文。")
    if any(not isinstance(value, str) or not value.strip() or value == key for key, value in mapping.items()):
        raise ValueError("译表含空译文或原样译文。")
    for scene in _scene_files(root):
        raw = scene.read_bytes()
        translated, matched = translated_scene(raw, mapping, catalog=catalog)
        if not matched:
            continue
        scene.write_bytes(translated)
        if scene.read_bytes() != translated:
            raise ValueError("Godot 场景写回核验失败。")
        actual = _raw_scene_text(translated, include_translated=True, catalog=catalog)
        expected_by_ordinal = {
            entry.ordinal: mapping[entry.value]
            for entry in _raw_scene_text(raw, catalog=catalog)
            if entry.value in matched
        }
        actual_by_ordinal = {entry.ordinal: entry.value for entry in actual}
        if any(actual_by_ordinal.get(ordinal) != expected for ordinal, expected in expected_by_ordinal.items()):
            raise ValueError("Godot 场景写回核验失败。")
    return len(mapping)
