"""Read and write only explicit Ren'Py source text.

This deliberately never imports game Python, unpickles .rpyc files, or opens
.rpa archives.  Games whose usable text only exists in compiled/archive files
are reported as unsupported instead of guessed at.
"""
from __future__ import annotations

import ast
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path


CJK = re.compile(r"[\u3400-\u9fff]")
TRANSLATE = re.compile(r"^\s*translate\s+chinese\s+\S+\s*:\s*$")
TRANSLATE_STRINGS = re.compile(r"^\s*translate\s+chinese\s+strings\s*:\s*$")
COMMENT_SOURCE = re.compile(r"^\s*#\s*(?:(?:[A-Za-z_]\w*)\s+)?(?P<literal>(?:[rRuU]{0,2})?(?:\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'))\s*$")
STRING_LINE = re.compile(
    r"^(?P<prefix>\s*(?:(?:[A-Za-z_]\w*|\$[A-Za-z_]\w*)\s+)?)"
    r"(?P<literal>(?:[rRuU]{0,2})?(?:\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'))"
    r"(?P<suffix>\s*(?::)?\s*(?:#.*)?(?:\r?\n)?)$"
)
LABEL = re.compile(r"^\s*label\s+[A-Za-z_]\w*\s*(?:\([^)]*\))?\s*:\s*(?:#.*)?$")
MENU = re.compile(r"^(?P<indent>\s*)menu\s*(?::|\([^)]*\)\s*:)")
OLD = re.compile(r"^\s*old\s+(?P<literal>.+?)\s*$")
NEW = re.compile(r"^\s*new\s+(?P<literal>.+?)\s*$")
ACTIVE_LANGUAGE = re.compile(r"preferences\.language\s*=\s*(['\"])chinese\1")
TAGS = re.compile(r"\[[^]\r\n]+\]|\{/?[A-Za-z][^}\r\n]*\}")
SOURCE_LANGUAGE = re.compile(r"[A-Za-z\u3040-\u30ff]")
PYTHON_BLOCK = re.compile(r"^(?P<indent>\s*)(?:init\s+)?python\s*:\s*(?:#.*)?$")
BANNED_PREFIXES = frozenset({"return", "jump", "call", "play", "queue", "stop", "scene", "show", "hide", "image", "define", "default", "style", "transform", "init", "python", "with", "pause", "voice"})


@dataclass(frozen=True)
class TextLocation:
    path: Path
    line: int
    source: str
    choice: bool = False


def resolve_game(path: Path | str) -> Path | None:
    root = Path(path).expanduser().resolve()
    game = root / "game"
    if game.is_dir():
        return game
    if root.name.lower() == "game" and root.is_dir():
        return root
    return None


def _literal(value: str) -> str | None:
    try:
        parsed = ast.literal_eval(value)
    except (SyntaxError, ValueError):
        return None
    return parsed if isinstance(parsed, str) else None


def _read_rpy(path: Path) -> tuple[str, bool]:
    raw = path.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    return raw[3 if bom else 0:].decode("utf-8"), bom


def _write_rpy(path: Path, text: str, bom: bool) -> None:
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"))


def _rpy_files(game: Path) -> list[Path]:
    return [path for path in sorted(game.rglob("*.rpy")) if "tl" not in {part.lower() for part in path.relative_to(game).parts}]


def _compiled_sources(game: Path, files: list[Path] | None = None) -> list[str]:
    """Read compiled language files only when no same-stem source is present.

    Distributions commonly retain editable screens/options while compiling the
    story.  A single source file must not suppress the compiled story, but its
    matching language bytecode must not yield duplicate candidates either.
    """
    import renpy_compiled
    source_files = files if files is not None else _rpy_files(game)
    return renpy_compiled.visible_sources(game, skip_stems={file.stem for file in source_files})


def _source_line(line: str) -> str | None:
    # Explicit say statements, bare menu labels, and text statements share a
    # line-literal form.  Assignments, Python blocks and resource paths do not.
    match = STRING_LINE.match(line)
    if match is None or "=" in match.group("prefix"):
        return None
    prefix = match.group("prefix").strip().split()
    if prefix and prefix[0] in BANNED_PREFIXES:
        return None
    value = _literal(match.group("literal"))
    if value is None or not value.strip() or not SOURCE_LANGUAGE.search(TAGS.sub("", value)):
        return None
    return value


def _translated_line(line: str) -> str | None:
    """Read the destination literal without applying source-language filters."""
    match = STRING_LINE.match(line)
    return _literal(match.group("literal")) if match is not None else None


def source_locations(game: Path | str) -> list[TextLocation]:
    root = resolve_game(game)
    if root is None:
        return []
    locations: list[TextLocation] = []
    for path in _rpy_files(root):
        try:
            source, _ = _read_rpy(path)
            lines = source.splitlines(keepends=True)
        except UnicodeError:
            continue
        locations.extend(script_locations(path, lines))
    return locations


def script_locations(path: Path, lines: list[str]) -> list[TextLocation]:
    """Parse one snapshot, using exactly the same grammar for export and review."""
    locations: list[TextLocation] = []
    label_indent: int | None = None
    python_indent: int | None = None
    for number, line in enumerate(lines, 1):
        indent = len(line[:len(line) - len(line.lstrip())].expandtabs(4))
        python = PYTHON_BLOCK.match(line)
        if python is not None:
            python_indent = len(python.group("indent").expandtabs(4))
            continue
        if python_indent is not None:
            if line.strip() and indent > python_indent:
                continue
            if line.strip():
                python_indent = None
        if LABEL.match(line):
            label_indent = indent
            continue
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if label_indent is None or indent <= label_indent:
            label_indent = None
            continue
        value = _source_line(line)
        if value is not None:
            match = STRING_LINE.match(line)
            choice = match.group("suffix").lstrip().startswith(":")
            locations.append(TextLocation(path, number, value, choice))
    return locations


def _covered_locations(game: Path, locations: list[TextLocation]) -> set[TextLocation]:
    by_source: dict[str, list[TextLocation]] = defaultdict(list)
    for location in locations:
        by_source[location.source].append(location)
    covered = set()
    translated_lines = Counter()
    folder = game / "tl/chinese"
    for path in folder.rglob("*.rpy"):
        try:
            text, _ = _read_rpy(path)
        except UnicodeError:
            continue
        mode = ""
        address = None
        source = None
        for line in text.splitlines():
            reference = re.fullmatch(r"# game/(.+?\.rpy):(\d+)\s*", line)
            if reference:
                address = (reference[1], int(reference[2]))
                mode = ""
            elif TRANSLATE_STRINGS.match(line):
                mode, source = "strings", None
            elif TRANSLATE.match(line):
                mode, source = "say", None
            elif line.strip() and not line.startswith((" ", "\t", "#")):
                mode = ""
            elif mode:
                old = (OLD if mode == "strings" else COMMENT_SOURCE).match(line)
                if old:
                    source = _literal(old["literal"])
                    continue
                new = NEW.match(line) if mode == "strings" else STRING_LINE.match(line)
                if not source or not new:
                    continue
                value = _literal(new["literal"])
                if value and value != source and CJK.search(value) and not re.search(r"[ぁ-ゖァ-ヺ]", value):
                    candidates = [loc for loc in by_source.get(source, []) if loc.choice == (mode == "strings")]
                    if mode == "strings" or len(candidates) == 1:
                        covered.update(candidates)
                    elif address:
                        scope = [loc for loc in candidates if loc.path.relative_to(game).as_posix() == address[0]]
                        translated_lines[(address[0], source)] += 1
                        covered.update(loc for loc in scope if loc.line == address[1])
                        if len(scope) == 1 or len(scope) == translated_lines[(address[0], source)]:
                            covered.update(scope)
                source = None
    return covered


def _chinese_is_active(game: Path) -> bool:
    folder = game / "tl" / "chinese"
    if not folder.is_dir():
        return False
    for path in folder.rglob("*.rpy"):
        try:
            text, _ = _read_rpy(path)
            if ACTIVE_LANGUAGE.search(text):
                return True
        except UnicodeError:
            continue
    return False


def inspect(path: Path | str) -> dict[str, object]:
    game = resolve_game(path)
    if game is None:
        return {"outcome": "unsupported", "source_count": 0, "message": "未识别到 Ren'Py 游戏目录。"}
    files = _rpy_files(game)
    sources = source_locations(game)
    distinct = list(dict.fromkeys(item.source for item in sources))
    compiled = len(list(game.rglob("*.rpyc")))
    archives = len(list(game.rglob("*.rpa")))
    if not files:
        # A released game may retain only bytecode while keeping an official
        # English layer.  That path has its own static reader and source overlay.
        import renpy_compiled
        compiled_report = renpy_compiled.inspect(game)
        # Preserve the compiled adapter's actionable outcome and diagnostic
        # (already_zh, ambiguous Chinese UI, damaged archive, etc.) instead of
        # replacing it with a generic source-code message.
        return compiled_report
    compiled_sources = _compiled_sources(game, files)
    covered_locations = _covered_locations(game, sources)
    missing = list(dict.fromkeys(loc.source for loc in sources if loc not in covered_locations))
    missing = list(dict.fromkeys([*missing, *compiled_sources]))
    covered = set(distinct) - set(missing)
    chinese_active = _chinese_is_active(game)
    outcome = "ready" if missing else "already_zh" if distinct else "unsupported"
    if outcome == "ready":
        message = f"提取到 {len(missing)} 条可汉化对白和选项。"
    elif outcome == "already_zh":
        message = "已有中文层覆盖全部识别到的原文。" + ("" if chinese_active else "可在游戏中选择中文。")
    else:
        message = "已识别 Ren’Py，当前脚本没有可确认的日语或英语对白和选项。"
    return {
        "outcome": outcome,
        "message": message,
        "game": str(game), "source_rpy_count": len(files), "compiled_rpy_count": compiled, "archive_count": archives,
        "source_count": len(missing), "recognized_source_count": len(distinct) + len(compiled_sources), "source_locations": len(sources),
        "compiled_source_count": len(compiled_sources),
        "translated_source_count": len(covered), "untranslated_source_count": len(missing),
        "translation_rpy_count": len(list((game / "tl" / "chinese").rglob("*.rpy"))) if (game / "tl" / "chinese").is_dir() else 0,
        "chinese_active": chinese_active,
    }


def visible_sources(path: Path | str) -> list[str]:
    game = resolve_game(path)
    if game is None:
        return []
    files = _rpy_files(game)
    if not files:
        import renpy_compiled
        return renpy_compiled.visible_sources(game)
    locations = source_locations(game)
    covered = _covered_locations(game, locations)
    return list(dict.fromkeys([*(loc.source for loc in locations if loc not in covered), *_compiled_sources(game, files)]))


def _quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def write_translation(path: Path | str, translations: dict[str, str]) -> dict[str, object]:
    """Rewrite only recognized source literals in a caller-created game copy."""
    game = resolve_game(path)
    if game is None:
        raise ValueError("未识别到 Ren'Py 游戏目录。")
    files = _rpy_files(game)
    if not files:
        import renpy_compiled
        return renpy_compiled.write_translation(game, translations)
    locations = source_locations(game)
    covered = _covered_locations(game, locations)
    plain_available = {loc.source for loc in locations if loc not in covered}
    compiled_available = set(_compiled_sources(game, files))
    available = plain_available | compiled_available
    if not translations or set(translations) - available:
        raise ValueError("译表为空，或含有未识别的 Ren'Py 原文。")
    valid = {source: target for source, target in translations.items()
             if isinstance(target, str) and target.strip() and target != source}
    if len(valid) != len(translations):
        raise ValueError("译表包含空译文或与原文相同的译文。")
    for source, target in valid.items():
        if Counter(TAGS.findall(source)) != Counter(TAGS.findall(target)):
            raise ValueError("译文改变了 Ren'Py 文本标签或插值。")
    by_path: dict[Path, list[TextLocation]] = defaultdict(list)
    for location in locations:
        if location.source in valid and location not in covered:
            by_path[location.path].append(location)
    changed = 0
    for file_path, locations in by_path.items():
        raw, bom = _read_rpy(file_path)
        lines = raw.splitlines(keepends=True)
        for location in locations:
            line = lines[location.line - 1]
            match = STRING_LINE.match(line)
            if match is None:
                raise ValueError("原文位置已改变，未写入。")
            lines[location.line - 1] = match.group("prefix") + _quote(valid[location.source]) + match.group("suffix")
            changed += 1
        _write_rpy(file_path, "".join(lines), bom)
        # Reparse each original location. A substring match could accept a
        # wrong occurrence or a target whose quoting was corrupted.
        verified, _ = _read_rpy(file_path)
        verified_lines = verified.splitlines(keepends=True)
        for location in locations:
            match = STRING_LINE.match(verified_lines[location.line - 1])
            if match is None or _literal(match.group("literal")) != valid[location.source]:
                raise ValueError("写回校验失败。")
    removed_cache = 0
    for source_path in by_path:
        compiled = source_path.with_suffix(".rpyc")
        if compiled.is_file():
            compiled.unlink()
            removed_cache += 1
    compiled_map = {source: target for source, target in valid.items() if source in compiled_available}
    compiled_receipt = None
    if compiled_map:
        import renpy_compiled
        compiled_receipt = renpy_compiled.write_translation(
            game, compiled_map, skip_stems={file.stem for file in files})
    return {"translated_count": len(valid), "written_locations": changed, "files": sorted(map(str, by_path)),
            "removed_compiled_cache": removed_cache, "compiled_overlay": compiled_receipt}
